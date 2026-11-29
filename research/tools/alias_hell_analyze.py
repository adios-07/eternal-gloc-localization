#!/usr/bin/env python3
"""Failure-mode analysis for the aliasing-HELL set.

For every run in out/alias_hell_runs/, load the estimated poses and the GT,
compute per-pose error, and classify each pose:

    success   within SR@fine (0.5 m / 5 deg)
    alias     the error vector lands within 1.5 m of one of the 18 lattice
              offsets (x in {+-44.4, +-22.2, +-10.2}, y in {0, +-1.3}) --
              the pipeline picked a wrong self-similar peak
    other     anything else (divergence, wrong heading, off-lattice)

Prints a per-run table: score, SR@fine, n_miss, and the miss breakdown
(alias vs other, plus which offsets dominate).

Usage:
    .venv/bin/python tools/alias_hell_analyze.py [--runs out/alias_hell_runs]
"""

import argparse
import glob
import math
import os
import sys
from collections import Counter

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "eval"))
from metrics import S_FINE_TRANS_M, S_FINE_ROT_DEG, kitti_line_to_matrix, pose_error, is_success  # noqa: E402

X_OFFSETS_M = (-44.4, -22.2, -10.2, 10.2, 22.2, 44.4)
Y_OFFSETS_M = (-1.3, 0.0, 1.3)
OFFSETS = np.array([(dx, dy) for dx in X_OFFSETS_M for dy in Y_OFFSETS_M])
ALIAS_TOL_M = 1.5


def load_matrices(path):
    """path -> {scenario_id: 4x4 T}. Accepts 13-token GT lines and
    14-token submission lines (id + k + weight + 12 pose values)."""
    out = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            tokens = line.split()
            vals = tokens[3:] if len(tokens) == 15 else tokens[1:]
            out[tokens[0]] = kitti_line_to_matrix([float(t) for t in vals])
    return out


def classify(e_t, e_r, err_xy):
    if is_success(e_t, e_r, S_FINE_TRANS_M, S_FINE_ROT_DEG):
        return "success"
    d = np.hypot(OFFSETS[:, 0] - err_xy[0], OFFSETS[:, 1] - err_xy[1])
    i = int(np.argmin(d))
    if d[i] <= ALIAS_TOL_M:
        return f"alias@{OFFSETS[i, 0]:+.1f},{OFFSETS[i, 1]:+.1f}"
    return "other"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", default=os.path.join(REPO_ROOT, "out/alias_hell_runs"))
    ap.add_argument("--gt", default=os.path.join(REPO_ROOT, "out/alias_hell/gt/A.txt"))
    args = ap.parse_args()

    gt = load_matrices(args.gt)
    runs = sorted(glob.glob(os.path.join(args.runs, "*", "poses.csv")))
    if not runs:
        raise SystemExit(f"no runs found under {args.runs}")

    print(f"{'run':<30} {'SR@fine':>8} {'miss':>5}  miss breakdown")
    print("-" * 96)
    for path in runs:
        fam, method = os.path.basename(os.path.dirname(path)).split("_", 1)
        est = load_matrices(path)
        classes = {}
        for sid, T_gt in gt.items():
            if sid not in est:
                classes[sid] = "other"
                continue
            e_t, e_r = pose_error(T_gt, est[sid])
            err_xy = (est[sid][0, 3] - T_gt[0, 3], est[sid][1, 3] - T_gt[1, 3])
            classes[sid] = classify(e_t, e_r, err_xy)

        n_miss = sum(1 for c in classes.values() if c != "success")
        sr = 1.0 - n_miss / len(classes)
        alias = [c for c in classes.values() if c.startswith("alias")]
        other = [c for c in classes.values() if c == "other"]
        hist = Counter(c for c in classes.values() if c.startswith("alias"))
        top = ", ".join(f"{k[6:]}:{v}" for k, v in hist.most_common(6))
        print(f"{fam + '/' + method:<30} {sr:8.3f} {n_miss:5d}  "
              f"alias={len(alias)} other={len(other)}  [{top}]")


if __name__ == "__main__":
    main()