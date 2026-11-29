#!/usr/bin/env python3
"""Open the prior map with two oriented boxes: the submitted pose (blue) and
the ground-truth pose (green), for one scenario.

Each box is a non-cubic cuboid centered on the pose's (x, y, z) and rotated by
the pose's yaw, so a glance shows both where the pose landed and which way it
faces. Blue = the submission's primary hypothesis, green = ground truth.

Poses come from eval/io_formats (the scorer's own parser) and the error is
eval/metrics.pose_error, so what you see matches what the scorer counts.

    python tools/pose_boxes.py --map map/prior_map.pcd \
        --submission out/sub_bbs.txt --gt scenarios/dev/gt/A.txt \
        --scenario 000014
"""

import argparse
import math
import os
import sys

import numpy as np
import open3d as o3d

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eval"))
from metrics import pose_error  # noqa: E402
from io_formats import load_gt, load_submission  # noqa: E402

PRED_COLOR = [0.1, 0.6, 1.0]   # bright azure-blue: submitted pose
GT_COLOR = [0.1, 1.0, 0.1]     # bright lime-green: ground truth
MAP_COLOR = [0.55, 0.55, 0.55]


def xy_yaw(T):
    return float(T[0, 3]), float(T[1, 3]), math.degrees(math.atan2(float(T[1, 0]), float(T[0, 0])))


def pose_box(T, extent, color):
    """Oriented box centered on the pose translation, rotated by the pose's own
    rotation, sized `extent` = (length, width, height)."""
    center = T[:3, 3].astype(np.float64)
    R = T[:3, :3].astype(np.float64)
    box = o3d.geometry.OrientedBoundingBox(center, R, np.asarray(extent, dtype=np.float64))
    box.color = color
    return box


def pose_rod(T, radius, height, color):
    """Tall thin vertical rod rising in +Z from the pose center, like a
    flagpole: the box wireframe reads thin against a big map, so a rod that
    towers well above the roof makes each pose findable from any angle."""
    rod = o3d.geometry.TriangleMesh.create_cylinder(radius=radius, height=height)
    # create_cylinder is centered on the origin along Z; lift it so the base
    # sits at the pose and the rod rises upward from there
    center = T[:3, 3].astype(np.float64)
    rod.translate(center + np.array([0.0, 0.0, height / 2.0]))
    rod.paint_uniform_color(color)
    rod.compute_vertex_normals()
    return rod


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--submission", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--scenario", required=True, help="scenario id, e.g. 000014")
    ap.add_argument("--track", default="A", choices=["A", "B"])
    ap.add_argument("--length", type=float, default=1.0, help="box extent along heading (m)")
    ap.add_argument("--width", type=float, default=1.0, help="box extent across heading (m)")
    ap.add_argument("--height", type=float, default=10.0,
                    help="box vertical extent (m); default overshoots the ~12 m map so the box "
                         "pokes above the roof and is easy to spot")
    ap.add_argument("--rod-height", type=float, default=60.0,
                    help="height of the vertical marker rod rising from each pose (m)")
    ap.add_argument("--rod-radius", type=float, default=0.1, help="rod radius (m)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the poses and error, skip opening the window")
    args = ap.parse_args(argv)

    gt = load_gt(args.gt)
    submissions = load_submission(args.submission, args.track)

    if args.scenario not in gt:
        print(f"error: scenario {args.scenario} not in {args.gt}", file=sys.stderr)
        return 1
    hyps = submissions.get(args.scenario)
    if not hyps:
        print(f"error: scenario {args.scenario} not in {args.submission}", file=sys.stderr)
        return 1

    T_gt = gt[args.scenario]
    T_hat = min(hyps, key=lambda h: h.k).T   # primary (most-confident) hypothesis
    e_t, e_r = pose_error(T_gt, T_hat)

    hx, hy, hyaw = xy_yaw(T_hat)
    gx, gy, gyaw = xy_yaw(T_gt)
    extent = (args.length, args.width, args.height)
    print(f"scenario {args.scenario}")
    print(f"  submitted (blue):  x={hx:.4f}  y={hy:.4f}  yaw={hyaw:.4f} deg")
    print(f"  ground truth (green): x={gx:.4f}  y={gy:.4f}  yaw={gyaw:.4f} deg")
    print(f"  e_t={e_t:.4f} m   e_r={e_r:.4f} deg")
    print(f"  box extent (length x width x height): {extent[0]} x {extent[1]} x {extent[2]} m")

    geoms_pred = [pose_box(T_hat, extent, PRED_COLOR),
                  pose_rod(T_hat, args.rod_radius, args.rod_height, PRED_COLOR)]
    geoms_gt = [pose_box(T_gt, extent, GT_COLOR),
                pose_rod(T_gt, args.rod_radius, args.rod_height, GT_COLOR)]

    if args.dry_run:
        print("dry run: skipping window display")
        return 0

    map_pcd = o3d.io.read_point_cloud(args.map)
    map_pcd.paint_uniform_color(MAP_COLOR)
    o3d.visualization.draw_geometries(
        [map_pcd, *geoms_pred, *geoms_gt],
        window_name=f"pose boxes {args.scenario}  (blue=submitted, green=ground truth)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
