#!/usr/bin/env python3
"""Test harness: the vision map-crop heuristic in front of tools/gloc_pipeline.py.

gloc_pipeline.py is imported, never modified. Per scenario:

  1. Detect catalogued colour items in camera.png (tools/item_vision.py). A
     detection + the lidar range to it + the item's catalogued map position
     bound the rig to a circle of that radius around the item, so the map is
     cropped to that circle's bounding box (+ --crop-margin-m) BEFORE the FFT
     search. With two catalogued items of the same colour the crop is the
     union box of both circles -- the search, not the detector, picks.
  2. The unchanged gloc_pipeline.run_scenario (120-heading FFT, top-K, ICP,
     blend) runs on the cropped grids; peaks are mapped back to full-map
     coordinates.
  3. Fallback: no detection, or the best crop candidate's ICP fitness below
     --fallback-fitness, reruns the full-map search. Nothing is ever decided
     by the camera alone.

--no-vision-crop routes every scenario through gloc_pipeline's own worker
function, so the output is byte-identical to gloc_pipeline.py at the same
flags -- that is the regression check for this file.

    python tools/gloc_vision_crop.py --scenarios scenarios/dev/A --map map/prior_map.pcd \\
        --catalog out/items/catalog.json --out out/sub_vcrop.txt --workers 8
"""

import argparse
import multiprocessing
import os
import sys
import time

import numpy as np
import open3d as o3d

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "baselines"))

import gloc_pipeline as gp  # noqa: E402
from item_vision import (  # noqa: E402
    load_scenario, detect_items, blob_bearing_range, load_catalog, catalog_for_query,
)
from common.bev import build_slice_bands  # noqa: E402
from common.submission_writer import (  # noqa: E402
    SubmissionWriter, write_submission_meta, pose_matrix_from_xy_yaw,
)

_VCTX = {}


def vision_region(scenario_dir, catalog, sid, loo, margin_m):
    """Union bounding box (map frame, metres) of every rig circle implied by a
    (detection, catalogued item) pair, or None when nothing is detected."""
    img, pts, K, Tbc = load_scenario(scenario_dir)
    dets = detect_items(img)
    usable = catalog_for_query(catalog, sid, loo)
    boxes, notes = [], []
    for det in dets:
        for item in usable:
            if item["cls"] != det["cls"]:
                continue
            bearing, r, _ = blob_bearing_range(det, pts, K, Tbc)
            if bearing is None:
                continue
            x, y = item["map_xyz"][:2]
            boxes.append((x - r - margin_m, x + r + margin_m, y - r - margin_m, y + r + margin_m))
            notes.append(f"{det['cls']}->{item['id']} r={r:.1f}m")
    if not boxes:
        return None, notes
    b = np.array(boxes)
    return (b[:, 0].min(), b[:, 1].max(), b[:, 2].min(), b[:, 3].max()), notes


def _init_worker(gp_init_args, scenarios, catalog_path, loo, margin_m, fallback_fitness):
    gp._init_worker(*gp_init_args)
    c = gp._CTX
    # gloc_pipeline keeps only the map FFTs; the crop needs the grids themselves
    length, width = c["nx"] * gp.RESOLUTION_M, c["ny"] * gp.RESOLUTION_M
    grids = [gp.rasterize_slice(c["map_shifted"], 0.0, 0.0, length, width, gp.RESOLUTION_M,
                                z_lo, z_hi, floor_index=c["floor_index"])
             for z_lo, z_hi in c["slice_bands"]]
    _VCTX.update(grids=grids, scenarios=scenarios, catalog=load_catalog(catalog_path),
                 loo=loo, margin_m=margin_m, fallback_fitness=fallback_fitness,
                 qn=max(1, int(np.ceil(2 * c["query_half_extent_m"] / gp.RESOLUTION_M))))


def _run_one(scenario_id):
    c, v = gp._CTX, _VCTX
    t0 = time.time()
    region, notes = vision_region(os.path.join(v["scenarios"], scenario_id), v["catalog"],
                                  scenario_id, v["loo"], v["margin_m"])
    if region is None:
        sid, cands, el = gp._run_one(scenario_id)
        return sid, cands, el, "full", notes, 1.0

    # region -> cell window in the shifted map frame, clamped to the map
    x0, x1, y0, y1 = region
    i0 = max(0, int(np.floor((x0 - c["x_min"]) / gp.RESOLUTION_M)))
    i1 = min(c["nx"], int(np.ceil((x1 - c["x_min"]) / gp.RESOLUTION_M)))
    j0 = max(0, int(np.floor((y0 - c["y_min"]) / gp.RESOLUTION_M)))
    j1 = min(c["ny"], int(np.ceil((y1 - c["y_min"]) / gp.RESOLUTION_M)))
    frac = (i1 - i0) * (j1 - j0) / float(c["nx"] * c["ny"])
    off = np.array([i0 * gp.RESOLUTION_M, j0 * gp.RESOLUTION_M, 0.0])

    crop_ffts = [gp.precompute_map_fft(g[i0:i1, j0:j1], v["qn"], v["qn"], fast_fft=c["fast_fft"])
                 for g in v["grids"]]
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(v["scenarios"], scenario_id, "lidar.pcd")).points)
    # run_scenario is unchanged: it sees a smaller map whose origin is the
    # crop corner, so the map points are shifted by the same corner
    cands = gp.run_scenario(scan, c["map_shifted"] - off, crop_ffts, i1 - i0, j1 - j0,
                            c["ref_px"], c["slice_bands"], c["slice_weights"],
                            c["query_half_extent_m"], c["k"], c["min_sep_cells"],
                            c["lam"], c["crop_radius_m"], c["match_dist_m"],
                            c["normal_radius"], c["normal_max_nn"], c["icp_iters"],
                            c["robust_kernel"], c["kernel_scale"],
                            c["floor_index"], c["fast_fft"],
                            c["icp_solver"], c["icp_dof"], c["icp_weights"],
                            c["icp_objective"], c["icp_robust"], c["icp_robust_k"])
    for cd in cands:
        cd["x"] += off[0]
        cd["y"] += off[1]

    if not cands or cands[0]["icp_fitness"] < v["fallback_fitness"]:
        sid, cands, _ = gp._run_one(scenario_id)
        return sid, cands, time.time() - t0, "fallback", notes, frac
    return scenario_id, cands, time.time() - t0, "crop", notes, frac


def main():
    ap = argparse.ArgumentParser(
        description="vision map-crop heuristic wrapped around gloc_pipeline (unmodified)")
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--catalog", default="out/items/catalog.json")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--vision-crop", action=argparse.BooleanOptionalAction, default=True,
                    help="off = every scenario through gloc_pipeline's worker unchanged")
    ap.add_argument("--crop-margin-m", type=float, default=10.0,
                    help="padding around the rig circle(s) before cropping the map")
    ap.add_argument("--fallback-fitness", type=float, default=0.35,
                    help="rerun the full search when the crop's best ICP fitness is below "
                         "this. Measured on dev: correct answers have fitness 0.409-0.716; "
                         "the one wrong crop produced under leave-one-out scored 0.202, and "
                         "a 0.2 threshold let it through (98.11). 0.35 sits in the gap")
    ap.add_argument("--loo", action="store_true",
                    help="leave-one-out catalog (needs the query's own frame excluded; "
                         "dev-only honesty check)")
    # the gloc_pipeline knobs this harness exposes; everything else runs at
    # gloc_pipeline's defaults (see its argparse)
    ap.add_argument("--k", type=int, default=gp.K_PEAKS)
    ap.add_argument("--nms-radius-m", type=float, default=gp.NMS_RADIUS_M)
    ap.add_argument("--lambda", dest="lam", type=float, default=gp.LAMBDA)
    ap.add_argument("--bias-x-m", type=float, default=0.0)
    ap.add_argument("--bias-y-m", type=float, default=0.0)
    args = ap.parse_args()

    map_points = np.asarray(o3d.io.read_point_cloud(args.map).points)
    x_min, x_max = map_points[:, 0].min(), map_points[:, 0].max()
    y_min, y_max = map_points[:, 1].min(), map_points[:, 1].max()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length, width = x_max - x_min, y_max - y_min
    slice_bands, _ = build_slice_bands(z_min, z_max)
    slice_weights = gp.BAND_WEIGHTS_NEW
    query_half_extent_m = min(75.0, min(length, width) / 2.5)

    scenario_ids = sorted(d for d in os.listdir(args.scenarios)
                          if os.path.isdir(os.path.join(args.scenarios, d)))
    workers = max(1, min(args.workers if args.workers > 0 else (os.cpu_count() or 1),
                         len(scenario_ids)))
    # positional order of gloc_pipeline._init_worker, at its CLI defaults
    gp_init = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
               query_half_extent_m, args.scenarios, args.k, args.nms_radius_m, args.lam,
               gp.CROP_RADIUS_M, gp.MATCH_DIST_M, True, True,
               gp.NORMAL_RADIUS_M, gp.NORMAL_MAX_NN, gp.ICP_ITERS, "none", 0.05,
               "open3d", 6, "none", "p2plane", "none", 0.02)
    if args.vision_crop:
        init, initargs, run = _init_worker, (gp_init, args.scenarios, args.catalog, args.loo,
                                             args.crop_margin_m, args.fallback_fitness), _run_one
    else:
        init, initargs, run = gp._init_worker, gp_init, gp._run_one

    print(f"{len(scenario_ids)} scenarios, vision_crop={args.vision_crop}, "
          f"margin={args.crop_margin_m} m, fallback_fitness={args.fallback_fitness}, "
          f"loo={args.loo}, {workers} workers")
    t_start = time.time()
    if workers == 1:
        init(*initargs)
        results = [run(s) for s in scenario_ids]
    else:
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(workers, initializer=init, initargs=initargs) as pool:
            results = pool.map(run, scenario_ids)

    writer = SubmissionWriter(args.out)
    cpu_sec_total, paths = 0.0, {"full": 0, "crop": 0, "fallback": 0}
    for res in results:
        scenario_id, candidates, elapsed = res[0], res[1], res[2]
        path, notes, frac = (res[3], res[4], res[5]) if len(res) > 3 else ("full", [], 1.0)
        cpu_sec_total += elapsed
        paths[path] += 1
        best = candidates[0]
        T = pose_matrix_from_xy_yaw(best["x"] + x_min - args.bias_x_m,
                                    best["y"] + y_min - args.bias_y_m, best["yaw"],
                                    z=gp.SENSOR_HEIGHT_M)
        writer.add(scenario_id, T, weight=1.0, k=0)
        print(f"{scenario_id}: [{path:8s} map={frac:4.0%}] pose=({best['x'] + x_min:.2f}, "
              f"{best['y'] + y_min:.2f}, yaw={np.degrees(best['yaw']):.1f}deg) "
              f"fft_pct={best['fft_pct']:.4f} icp_fitness={best['icp_fitness']:.3f} "
              f"({elapsed:.1f}s) {'; '.join(notes)}")
    writer.write()
    write_submission_meta(
        args.out + ".meta.json", method_name="gloc_vision_crop",
        runtime_sec_total=time.time() - t_start,
        params={"vision_crop": args.vision_crop, "crop_margin_m": args.crop_margin_m,
                "fallback_fitness": args.fallback_fitness, "loo": args.loo,
                "k": args.k, "nms_radius_m": args.nms_radius_m, "lambda": args.lam,
                "bias_x_m": args.bias_x_m, "bias_y_m": args.bias_y_m,
                "paths": paths, "workers": workers, "cpu_sec_total": cpu_sec_total},
        n_scenarios=len(scenario_ids),
    )
    print(f"wrote {args.out}; search path counts: {paths}; "
          f"wall {time.time() - t_start:.1f}s, cpu {cpu_sec_total:.1f}s")


if __name__ == "__main__":
    main()
