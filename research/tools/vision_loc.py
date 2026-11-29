#!/usr/bin/env python3
"""Vision-only localizer + benchmark: camera -> top-M pose candidates -> ICP.

This is the viability test for the camera pipeline, NOT a submission
method. It never runs the FFT search; every candidate comes from the photo
(plus, by default, the lidar range to the detected object), and the same ICP
as tools/gloc_pipeline.py polishes each one. Scoring the output with
eval/score.py says how far the camera alone can carry us.

Two modes:

  --mode items (default)
      Detect the catalogued colour items (tools/item_vision.py). A detection
      gives a bearing and a range, the catalog gives the item's map position,
      so the rig lies on a circle around the item with its heading fixed by
      the bearing: M poses are sampled on that arc, ICP-refined, and ranked by
      ICP fitness. Range comes from the lidar returns on the blob
      (--range-source lidar) or from the blob's pixel height and the item's
      catalogued physical height (--range-source photo, the strictly
      photo-only variant).

  --mode cnn
      The "should we use a pretrained ANN?" ablation. A MobileNetV2 ONNX
      global-average-pooled embedding of every frame; the query's nearest
      OTHER dev frame (cosine) donates its GT pose as the single candidate,
      which ICP then refines. This can only work if a dev frame was taken
      within ICP's basin (~1-2 m) of the query -- the catalog tool reports the
      median nearest-dev-pose distance is 8.7 m, so the expected result is a
      measured negative.

Overfitting control: --loo (default on) rebuilds the catalog / reference set
without the query scenario. Items seen from one frame only therefore give no
candidate for that frame, and the scenario is left out of the submission
(eval/score.py counts it as L = 1). --no-loo is the in-sample upper bound.

    python tools/vision_loc.py --scenarios scenarios/dev/A --map map/prior_map.pcd \\
        --catalog out/items/catalog.json --gt scenarios/dev/gt/A.txt --out out/sub_vis_items.txt
    python eval/score.py --submission out/sub_vis_items.txt --gt scenarios/dev/gt/A.txt \\
        --track A --split dev --method vis_items --out-dir out/results --no-plots
"""

import argparse
import os
import sys
import time

import numpy as np
import open3d as o3d

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "baselines"))

from item_vision import (  # noqa: E402
    load_scenario, detect_items, blob_bearing_range, photo_range, parse_gt, pose_arc,
    load_catalog, catalog_for_query,
)
from gloc_pipeline import (  # noqa: E402
    refine_pose, SENSOR_HEIGHT_M, CROP_RADIUS_M, MATCH_DIST_M, ICP_ITERS, MIN_CROP_POINTS,
)
from common.icp import crop_map_near  # noqa: E402
from common.submission_writer import SubmissionWriter, pose_matrix_from_xy_yaw  # noqa: E402


def icp_candidates(scan, map_points, inits, crop_radius_m, match_dist_m):
    """ICP-refine every (x, y, yaw) init; returns dicts sorted by fitness."""
    out = []
    for (x, y, yaw) in inits:
        local = crop_map_near(map_points, x, y, crop_radius_m)
        if local.shape[0] <= MIN_CROP_POINTS:
            continue
        rx, ry, ryaw, fit = refine_pose(scan, local, x, y, yaw, init_z=SENSOR_HEIGHT_M,
                                        max_correspondence_dist=match_dist_m,
                                        max_iterations=ICP_ITERS)
        out.append({"x": rx, "y": ry, "yaw": ryaw, "fitness": fit, "init": (x, y, yaw)})
    out.sort(key=lambda c: c["fitness"], reverse=True)
    return out


def item_inits(scenario_dir, catalog, sid, loo, m, range_source):
    """Arc samples for every (detection, catalogued item of that class) pair."""
    img, pts, K, Tbc = load_scenario(scenario_dir)
    dets = detect_items(img)
    usable = catalog_for_query(catalog, sid, loo)
    inits, notes = [], []
    for det in dets:
        for item in usable:
            if item["cls"] != det["cls"]:
                continue
            if range_source == "lidar":
                bearing, r, n = blob_bearing_range(det, pts, K, Tbc)
                if bearing is None:
                    continue
            else:
                bearing, r = photo_range(det, item["height_m"], K, Tbc)
            inits += pose_arc(item["map_xyz"][:2], r, bearing, m)
            notes.append(f"{det['cls']}@({det['cx']:.0f},{det['cy']:.0f}) -> {item['id']} "
                         f"r={r:.1f}m bearing={np.degrees(bearing):.0f}deg")
    return inits, notes, len(dets)


def cnn_embeddings(scenario_dirs, onnx_path):
    import cv2
    import onnxruntime as ort
    sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    outs = [o.name for o in sess.get_outputs()]
    feat_name = outs[-1]   # the pooled feature exposed by out/models/*-feat.onnx
    mean = np.array([0.485, 0.456, 0.406], np.float32)
    std = np.array([0.229, 0.224, 0.225], np.float32)
    embs = {}
    for sid, d in scenario_dirs.items():
        im = cv2.cvtColor(cv2.imread(os.path.join(d, "camera.png")), cv2.COLOR_BGR2RGB)
        im = cv2.resize(im, (224, 224)).astype(np.float32) / 255.0
        x = ((im - mean) / std).transpose(2, 0, 1)[None]
        f = sess.run([feat_name], {inp: x})[0].reshape(-1)
        embs[sid] = f / (np.linalg.norm(f) + 1e-9)
    return embs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gt", required=True, help="needed for leave-one-out and the report")
    ap.add_argument("--mode", choices=["items", "cnn"], default="items")
    ap.add_argument("--catalog", default="out/items/catalog.json")
    ap.add_argument("--onnx", default="out/models/mobilenetv2-12-feat.onnx")
    ap.add_argument("--M", type=int, default=72, help="arc samples per (detection, item)")
    ap.add_argument("--range-source", choices=["lidar", "photo"], default="lidar")
    ap.add_argument("--loo", action=argparse.BooleanOptionalAction, default=True,
                    help="leave-one-out: never use the query frame's own observations")
    ap.add_argument("--crop-radius-m", type=float, default=CROP_RADIUS_M)
    ap.add_argument("--match-dist-m", type=float, default=MATCH_DIST_M)
    args = ap.parse_args(argv)

    gt = parse_gt(args.gt)
    map_points = np.asarray(o3d.io.read_point_cloud(args.map).points)
    sids = sorted(d for d in os.listdir(args.scenarios)
                  if os.path.isdir(os.path.join(args.scenarios, d)))
    dirs = {s: os.path.join(args.scenarios, s) for s in sids}
    catalog = load_catalog(args.catalog) if args.mode == "items" else None
    embs = cnn_embeddings(dirs, args.onnx) if args.mode == "cnn" else None

    writer = SubmissionWriter(args.out)
    rows = []
    t0 = time.time()
    for sid in sids:
        scan = np.asarray(o3d.io.read_point_cloud(os.path.join(dirs[sid], "lidar.pcd")).points)
        if args.mode == "items":
            inits, notes, n_det = item_inits(dirs[sid], catalog, sid, args.loo, args.M,
                                             args.range_source)
        else:
            others = [s for s in sids if s != sid] if args.loo else sids
            sims = {s: float(embs[sid] @ embs[s]) for s in others}
            nn = max(sims, key=sims.get)
            T = gt[nn]
            inits = [(T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])))]
            notes = [f"nn={nn} cos={sims[nn]:.3f} "
                     f"dist={np.hypot(T[0, 3] - gt[sid][0, 3], T[1, 3] - gt[sid][1, 3]):.1f}m"]
            n_det = 1
        cands = icp_candidates(scan, map_points, inits, args.crop_radius_m, args.match_dist_m)
        gx, gy = gt[sid][0, 3], gt[sid][1, 3]
        gyaw = float(np.arctan2(gt[sid][1, 0], gt[sid][0, 0]))
        if cands:
            b = cands[0]
            writer.add(sid, pose_matrix_from_xy_yaw(b["x"], b["y"], b["yaw"], z=SENSOR_HEIGHT_M),
                       weight=1.0, k=0)
            e_t = float(np.hypot(b["x"] - gx, b["y"] - gy))
            e_r = float(np.degrees(abs((b["yaw"] - gyaw + np.pi) % (2 * np.pi) - np.pi)))
            near = [c for c in cands if np.hypot(c["x"] - gx, c["y"] - gy) < 0.5]
            rows.append((sid, n_det, len(inits), e_t, e_r, b["fitness"], len(near), notes))
            print(f"{sid}: {len(inits)} inits -> best fit={b['fitness']:.3f} e_t={e_t:.3f} m "
                  f"e_r={e_r:.2f} deg; {len(near)} candidates within 0.5 m of GT | {'; '.join(notes)}")
        else:
            rows.append((sid, n_det, len(inits), None, None, None, 0, notes))
            print(f"{sid}: no candidate ({n_det} detections, {len(inits)} inits)")
    writer.write()

    covered = [r for r in rows if r[3] is not None]
    hits = [r for r in covered if r[3] <= 0.5 and r[4] <= 5.0]
    print(f"\nmode={args.mode} loo={args.loo} range={args.range_source} M={args.M} "
          f"({time.time() - t0:.0f}s)")
    print(f"coverage: {len(covered)}/{len(sids)} scenarios got a candidate")
    print(f"SR@fine among covered: {len(hits)}/{len(covered)}"
          + (f"  median e_t {np.median([r[3] for r in hits]) * 1000:.1f} mm" if hits else ""))
    print(f"false candidates (best > 2 m from GT): {sum(r[3] > 2.0 for r in covered)}")
    print(f"wrote {args.out} ({len(covered)} lines; the other {len(sids) - len(covered)} "
          f"score L = 1 in eval/score.py)")


if __name__ == "__main__":
    main()
