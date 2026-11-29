#!/usr/bin/env python3
"""Build the world-fixed item catalog from the dev set (needs ground truth).

For every dev frame: detect saturated colour blobs (tools/item_vision.py),
take the lidar returns that land on each blob to get its 3-D position in the
rig frame, move that into the map frame with the GT pose, and cluster the
positions across frames. Writes:

    <out>/catalog.json      items: id, cls, map_xyz, observations[...]
    <out>/detections.png    contact sheet of every accepted blob (eyeball check)
    <out>/item_map.png      top-down map: items + the rig poses that saw them

and prints the table that matters for the leave-one-out benchmark: how many
items are seen from >= 2 frames.

    python tools/item_catalog.py --scenarios scenarios/dev/A \\
        --gt scenarios/dev/gt/A.txt --out out/items
"""

import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from item_vision import (  # noqa: E402
    load_scenario, detect_items, blob_position_base, base_to_map, parse_gt, project_to_image,
)

CLUSTER_RADIUS_M = 1.5


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--map", default=None, help="optional prior map for the top-down figure")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)

    gt = parse_gt(args.gt)
    sids = sorted(d for d in os.listdir(args.scenarios)
                  if os.path.isdir(os.path.join(args.scenarios, d)))

    observations, tiles = [], []
    for sid in sids:
        img, pts, K, Tbc = load_scenario(os.path.join(args.scenarios, sid))
        for det in detect_items(img):
            p_base, n, r_cam = blob_position_base(det, pts, K, Tbc)
            if p_base is None:
                print(f"{sid}: {det['cls']} blob at ({det['cx']:.0f},{det['cy']:.0f}) has no lidar return, skipped")
                continue
            p_map = base_to_map(p_base, gt[sid])
            observations.append({
                "scenario_id": sid, "cls": det["cls"], "bbox": det["bbox"], "area": det["area"],
                "cx": det["cx"], "cy": det["cy"], "n_lidar": n,
                # physical height from pixel height + lidar range: what the
                # photo-only range estimate in vision_loc.py needs
                "height_m": float(det["bbox"][3] * r_cam / K[1, 1]),
                "range_m": float(np.hypot(p_base[0], p_base[1])),
                "bearing_deg": float(np.degrees(np.arctan2(p_base[1], p_base[0]))),
                "base_xyz": p_base.tolist(), "map_xyz": p_map.tolist(),
            })
            x, y, w, h = det["bbox"]
            crop = img[max(0, y - 40):y + h + 40, max(0, x - 40):x + w + 40]
            t = cv2.resize(crop, (240, 180))
            cv2.putText(t, f"{sid} {det['cls']} r={observations[-1]['range_m']:.1f}m",
                        (2, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
            tiles.append(t)

    # greedy clustering, per class, within CLUSTER_RADIUS_M in the map plane
    items = []
    for ob in observations:
        for it in items:
            if it["cls"] == ob["cls"] and np.hypot(*(np.array(it["map_xyz"][:2]) - np.array(ob["map_xyz"][:2]))) <= CLUSTER_RADIUS_M:
                it["observations"].append(ob)
                it["map_xyz"] = np.mean([o["map_xyz"] for o in it["observations"]], axis=0).tolist()
                break
        else:
            items.append({"id": f"{ob['cls']}_{len(items):02d}", "cls": ob["cls"],
                          "map_xyz": list(ob["map_xyz"]), "observations": [ob]})

    # reprojection check: the clustered position, seen from each observing
    # frame, should land on the detected blob
    for it in items:
        for ob in it["observations"]:
            T = gt[ob["scenario_id"]]
            p_base = T[:, :3].T @ (np.array(it["map_xyz"]) - T[:, 3])
            _, _, K, Tbc = load_scenario(os.path.join(args.scenarios, ob["scenario_id"]))
            u, v, _, ok = project_to_image(p_base[None, :], K, Tbc)
            ob["reproj_err_px"] = float(np.hypot(u[0] - ob["cx"], v[0] - ob["cy"])) if ok[0] else None

    json.dump({"cluster_radius_m": CLUSTER_RADIUS_M, "items": items},
              open(os.path.join(args.out, "catalog.json"), "w"), indent=1)

    if tiles:
        while len(tiles) % 4:
            tiles.append(np.zeros_like(tiles[0]))
        sheet = np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)])
        cv2.imwrite(os.path.join(args.out, "detections.png"), sheet)

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(12, 7.5))
        if args.map:
            import open3d as o3d
            mp = np.asarray(o3d.io.read_point_cloud(args.map).points)
            mp = mp[::50]
            ax.scatter(mp[:, 0], mp[:, 1], s=0.2, c="0.8")
        rig = np.array([[gt[s][0, 3], gt[s][1, 3]] for s in sids])
        ax.scatter(rig[:, 0], rig[:, 1], s=10, c="k", label="dev rig poses")
        colours = {"blue": "tab:blue", "yellow_big": "gold"}
        for it in items:
            x, y = it["map_xyz"][:2]
            ax.scatter([x], [y], s=120, c=colours.get(it["cls"], "r"), edgecolors="k", zorder=5)
            ax.annotate(f"{it['id']} (n={len(it['observations'])})", (x, y), fontsize=8,
                        xytext=(4, 4), textcoords="offset points")
            for ob in it["observations"]:
                T = gt[ob["scenario_id"]]
                ax.plot([T[0, 3], x], [T[1, 3], y], c=colours.get(it["cls"], "r"), lw=0.8)
        ax.set_aspect("equal"); ax.legend(); ax.set_title("item catalog (dev, GT poses)")
        fig.savefig(os.path.join(args.out, "item_map.png"), dpi=130, bbox_inches="tight")
    except Exception as e:  # figure is a convenience, never a failure
        print(f"(item_map.png skipped: {e})")

    print(f"\n{len(observations)} observations in {len(sids)} frames -> {len(items)} items")
    print(f"{'item':<14}{'n_obs':>6}{'map_x':>9}{'map_y':>9}{'map_z':>7}  seen_in (range m, reproj px)")
    for it in items:
        seen = ", ".join(f"{o['scenario_id']} ({o['range_m']:.1f}, "
                         f"{o['reproj_err_px']:.0f})" for o in it["observations"])
        x, y, z = it["map_xyz"]
        print(f"{it['id']:<14}{len(it['observations']):>6}{x:>9.2f}{y:>9.2f}{z:>7.2f}  {seen}")
    n_multi = sum(len(it["observations"]) >= 2 for it in items)
    covered = {o["scenario_id"] for o in observations}
    loo_covered = {o["scenario_id"] for it in items if len(it["observations"]) >= 2
                   for o in it["observations"]}
    print(f"\nitems seen from >=2 frames (leave-one-out usable): {n_multi}/{len(items)}")
    print(f"frames with any item: {len(covered)}/{len(sids)}  "
          f"({', '.join(sorted(covered))})")
    print(f"frames localizable under leave-one-out: {len(loo_covered)}/{len(sids)}")
    print(f"wrote {args.out}/catalog.json")


if __name__ == "__main__":
    main()
