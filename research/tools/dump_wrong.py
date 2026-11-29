#!/usr/bin/env python3
"""Dump a debug folder for every scenario a submission gets WRONG.

"Wrong" defaults to failing the scorer's S-fine success criterion (the same
bar SR@fine reports): e_t > 0.5 m or e_r > 5 deg. Pass --coarse to use the
S-coarse bar (2.0 m / 10 deg) instead.

For each wrong scenario it makes <out>/<scenario_id>/ and drops in:
  - camera.png and lidar.pcd, copied from the scenario source
  - pose.txt: the submitted pose vs the ground-truth pose, side by side,
    with x/y/yaw, the full 3x4 matrices, and the e_t / e_r errors.

Reuses the exact scorer parsing and pose math (eval/io_formats, eval/metrics),
so a scenario flagged here is a scenario the official scorer also counts as a
miss. Reads only text + copies files, so it needs numpy but not open3d.

    python tools/dump_wrong.py --submission out/sub_bbs.txt \
        --gt scenarios/dev/gt/A.txt --scenarios scenarios/dev/A \
        --out out/bbs_wrong
"""

import argparse
import math
import os
import shutil
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eval"))
from metrics import (  # noqa: E402
    pose_error, is_success,
    S_FINE_TRANS_M, S_FINE_ROT_DEG, S_COARSE_TRANS_M, S_COARSE_ROT_DEG,
)
from io_formats import load_gt, load_submission  # noqa: E402

COPY_FILES = ["camera.png", "lidar.pcd"]


def xy_yaw(T):
    return float(T[0, 3]), float(T[1, 3]), math.degrees(math.atan2(float(T[1, 0]), float(T[0, 0])))


def fmt_matrix(T):
    return "\n".join("  " + "  ".join(f"{v: .6f}" for v in row) for row in T[:3, :])


def write_pose_txt(path, scenario_id, T_hat, T_gt, e_t, e_r, trans_thresh, rot_thresh):
    hx, hy, hyaw = xy_yaw(T_hat)
    gx, gy, gyaw = xy_yaw(T_gt)
    with open(path, "w") as f:
        f.write(f"scenario: {scenario_id}\n")
        f.write(f"verdict:  WRONG (fails e_t<={trans_thresh} m and e_r<={rot_thresh} deg)\n\n")
        f.write(f"e_t (translation error): {e_t:.4f} m\n")
        f.write(f"e_r (rotation error):    {e_r:.4f} deg\n\n")
        f.write("                     x [m]        y [m]      yaw [deg]\n")
        f.write(f"submitted pose:  {hx:11.4f}  {hy:11.4f}  {hyaw:11.4f}\n")
        f.write(f"ground truth:    {gx:11.4f}  {gy:11.4f}  {gyaw:11.4f}\n")
        f.write(f"delta:           {hx - gx:11.4f}  {hy - gy:11.4f}  {hyaw - gyaw:11.4f}\n\n")
        f.write("submitted pose T_map_base (3x4):\n")
        f.write(fmt_matrix(T_hat) + "\n\n")
        f.write("ground-truth pose T_map_base (3x4):\n")
        f.write(fmt_matrix(T_gt) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--submission", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--scenarios", required=True, help="scenario source dir, e.g. scenarios/dev/A")
    ap.add_argument("--out", required=True, help="dir to create per-scenario wrong folders under")
    ap.add_argument("--track", default="A", choices=["A", "B"])
    ap.add_argument("--coarse", action="store_true",
                    help="use the S-coarse bar (2.0 m / 10 deg) instead of S-fine (0.5 m / 5 deg)")
    args = ap.parse_args(argv)

    trans_thresh = S_COARSE_TRANS_M if args.coarse else S_FINE_TRANS_M
    rot_thresh = S_COARSE_ROT_DEG if args.coarse else S_FINE_ROT_DEG

    gt = load_gt(args.gt)
    submissions = load_submission(args.submission, args.track)
    os.makedirs(args.out, exist_ok=True)

    wrong = []
    for scenario_id, T_gt in sorted(gt.items()):
        hyps = submissions.get(scenario_id, [])
        if not hyps:
            wrong.append((scenario_id, None, float("nan"), float("nan")))
            continue

        primary = min(hyps, key=lambda h: h.k)  # highest-confidence hypothesis
        e_t, e_r = pose_error(T_gt, primary.T)
        if is_success(e_t, e_r, trans_thresh, rot_thresh):
            continue

        scenario_dir = os.path.join(args.out, scenario_id)
        os.makedirs(scenario_dir, exist_ok=True)
        src = os.path.join(args.scenarios, scenario_id)
        for name in COPY_FILES:
            s = os.path.join(src, name)
            if os.path.exists(s):
                shutil.copy2(s, os.path.join(scenario_dir, name))
        write_pose_txt(os.path.join(scenario_dir, "pose.txt"), scenario_id,
                       primary.T, T_gt, e_t, e_r, trans_thresh, rot_thresh)
        wrong.append((scenario_id, scenario_dir, e_t, e_r))

    bar = "S-coarse" if args.coarse else "S-fine"
    print(f"checked {len(gt)} scenarios against {bar} "
          f"({trans_thresh} m / {rot_thresh} deg); {len(wrong)} wrong")
    for scenario_id, folder, e_t, e_r in wrong:
        if folder is None:
            print(f"  {scenario_id}: MISSING from submission")
        else:
            print(f"  {scenario_id}: e_t={e_t:.2f} m  e_r={e_r:.2f} deg  -> {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
