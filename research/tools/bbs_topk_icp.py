#!/usr/bin/env python3
"""Standalone probe: bl_bbs's search with top-K peaks instead of a single argmax,
each ICP-refined, for one scenario. Shows the K poses, their correlation scores,
and how close each lands to ground truth.

Purpose is diagnosis, not a submission. It does NOT touch the baseline: it drives
the read-only `baselines/common/bev.py` primitives directly and refines with
`baselines/common/icp.py`, exactly as the shipped bl_bbs would, but keeps the top
K peaks of the winning heading's correlation surface rather than only the best.

For scenario 000014 the question is: is the true pose among the top 3 peaks, how
close does it land after ICP, and how does its correlation score compare to the
alias that wins?

    python tools/bbs_topk_icp.py --scenario 000014 --scenarios scenarios/dev/A \
        --map map/prior_map.pcd --gt scenarios/dev/gt/A.txt
"""

import argparse
import csv
import math
import os
import sys

import numpy as np
import open3d as o3d

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "baselines"))
sys.path.insert(0, os.path.join(_HERE, "..", "eval"))

from common.bev import (  # noqa: E402
    build_slice_bands, rasterize_slice, rotate_points_2d,
    precompute_map_fft, correlate_translation_full_precomputed, reference_point_scores,
)
from common.icp import refine_pose, crop_map_near  # noqa: E402
from common.submission_writer import pose_matrix_from_xy_yaw  # noqa: E402
from metrics import (  # noqa: E402
    pose_error, S_FINE_TRANS_M, S_FINE_ROT_DEG, S_COARSE_TRANS_M, S_COARSE_ROT_DEG,
)
from io_formats import load_gt  # noqa: E402

# same values the shipped bl_bbs uses
RESOLUTION_M = 0.25
YAW_STEP_DEG = 3.0
SENSOR_HEIGHT_M = 1.0
ICP_CROP_RADIUS_M = 5.0


def yaw_of(T):
    return math.degrees(math.atan2(float(T[1, 0]), float(T[0, 0])))


def nms_peaks(grid, n, min_sep_cells):
    """The n highest cells of grid kept >= min_sep_cells apart (greedy non-max
    suppression), so each peak is a genuinely distinct place, not the same bump."""
    order = np.argsort(grid, axis=None)[::-1]
    ny = grid.shape[1]
    peaks = []
    for idx in order:
        i, j = divmod(int(idx), ny)
        if any((i - pi) ** 2 + (j - pj) ** 2 < min_sep_cells ** 2 for pi, pj in peaks):
            continue
        peaks.append((i, j))
        if len(peaks) == n:
            break
    return peaks


def verdict(e_t, e_r):
    if e_t <= S_FINE_TRANS_M and e_r <= S_FINE_ROT_DEG:
        return "S-fine (close)"
    if e_t <= S_COARSE_TRANS_M and e_r <= S_COARSE_ROT_DEG:
        return "S-coarse (near)"
    return "far"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="000014")
    ap.add_argument("--scenarios", default="scenarios/dev/A")
    ap.add_argument("--map", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--k", type=int, default=3, help="number of peaks to keep and ICP-refine")
    ap.add_argument("--nms-radius-m", type=float, default=5.0,
                    help="peaks closer than this are one place (default one rack pitch)")
    ap.add_argument("--out", help="dir to write a small CSV of the K hypotheses")
    args = ap.parse_args(argv)

    gt = load_gt(args.gt)
    if args.scenario not in gt:
        print(f"error: scenario {args.scenario} not in {args.gt}", file=sys.stderr)
        return 1
    T_gt = gt[args.scenario]

    scan_path = os.path.join(args.scenarios, args.scenario, "lidar.pcd")
    scan = np.asarray(o3d.io.read_point_cloud(scan_path).points)

    map_points = np.asarray(o3d.io.read_point_cloud(args.map).points)
    x_min = map_points[:, 0].min()
    y_min = map_points[:, 1].min()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length = map_points[:, 0].max() - x_min
    width = map_points[:, 1].max() - y_min
    map_shifted = map_points - np.array([x_min, y_min, 0.0])

    slice_bands, slice_weights = build_slice_bands(z_min, z_max)
    query_half_extent_m = min(75.0, min(length, width) / 2.5)
    res = RESOLUTION_M

    # --- run the exact search, keep the winning heading's correlation grid ----
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, res, z_lo, z_hi).grid
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / res))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / res)))
    map_ffts = [precompute_map_fft(g, qn, qn) for g in map_grids]
    yaws = np.arange(0.0, 2 * np.pi, np.radians(YAW_STEP_DEG))

    best_score, best_yaw, best_combined = -np.inf, 0.0, None
    for yaw in yaws:
        rotated = rotate_points_2d(scan, yaw)
        combined = np.zeros((nx, ny), dtype=np.float32)
        for (z_lo, z_hi), (map_f, map_shape), w in zip(slice_bands, map_ffts, slice_weights):
            query_grid = rasterize_slice(rotated, -query_half_extent_m, -query_half_extent_m,
                                          2 * query_half_extent_m, 2 * query_half_extent_m,
                                          res, z_lo, z_hi).grid
            full_corr, (qnx, qny) = correlate_translation_full_precomputed(query_grid, map_f, map_shape)
            combined += w * reference_point_scores(full_corr, qnx, qny, ref_px, ref_px, nx, ny)
        s = float(combined.max())
        if s > best_score:
            best_score, best_yaw, best_combined = s, float(yaw), combined.copy()

    # --- top-K peaks on the winning grid, ICP-refine each ---------------------
    min_sep = max(1, int(round(args.nms_radius_m / res)))
    peaks = nms_peaks(best_combined, args.k, min_sep)

    print(f"scenario {args.scenario}")
    print(f"  ground truth: x={T_gt[0,3]:.3f}  y={T_gt[1,3]:.3f}  yaw={yaw_of(T_gt):.3f} deg")
    print(f"  winning heading {math.degrees(best_yaw):.1f} deg, top-{args.k} peaks (of a {nx}x{ny} grid):\n")

    rows = []
    for rank, (i, j) in enumerate(peaks):
        px, py, score = i * res + x_min, j * res + y_min, float(best_combined[i, j])

        local_map = crop_map_near(map_shifted, i * res, j * res, ICP_CROP_RADIUS_M)
        if local_map.shape[0] > 100:
            rx, ry, ryaw, fit = refine_pose(scan, local_map, i * res, j * res, best_yaw,
                                            init_z=SENSOR_HEIGHT_M)
            rx, ry = rx + x_min, ry + y_min
        else:
            rx, ry, ryaw, fit = px, py, best_yaw, 0.0

        T = pose_matrix_from_xy_yaw(rx, ry, ryaw, z=SENSOR_HEIGHT_M)
        e_t, e_r = pose_error(T_gt, T)
        v = verdict(e_t, e_r)

        print(f"  peak {rank}:  bev_score={score:8.1f}   ({100*score/best_score:5.1f}% of winner)")
        print(f"    pre-ICP  x={px:9.2f} y={py:9.2f}")
        print(f"    post-ICP x={rx:9.2f} y={ry:9.2f} yaw={math.degrees(ryaw):8.3f} deg  icp_fitness={fit:.3f}")
        print(f"    vs GT:   e_t={e_t:8.2f} m   e_r={e_r:7.3f} deg   -> {v}\n")
        rows.append({"rank": rank, "bev_score": score, "pct_of_winner": 100 * score / best_score,
                     "pre_x": px, "pre_y": py, "post_x": rx, "post_y": ry,
                     "post_yaw_deg": math.degrees(ryaw), "icp_fitness": fit,
                     "e_t": e_t, "e_r": e_r, "verdict": v})

    # fitness-select (tools/bbs_fitness_select.py) submits the max-ICP-fitness peak
    submitted = max(rows, key=lambda r: r["icp_fitness"])
    print(f"submitted by fitness-select: peak {submitted['rank']} "
          f"(icp_fitness={submitted['icp_fitness']:.3f}, e_t={submitted['e_t']:.2f} m, {submitted['verdict']})")

    close = [r for r in rows if r["verdict"].startswith("S-")]
    if close:
        r = min(close, key=lambda r: r["e_t"])
        note = "== the submitted peak" if r["rank"] == submitted["rank"] else "NOT the submitted peak"
        print(f"summary: peak {r['rank']} is close (e_t={r['e_t']:.2f} m, {r['verdict']}) but "
              f"is {note}; it scored {r['pct_of_winner']:.1f}% of the winner "
              f"and icp_fitness={r['icp_fitness']:.3f}.")
    else:
        print("summary: none of the top-K peaks is close to ground truth.")

    if args.out:
        os.makedirs(args.out, exist_ok=True)
        p = os.path.join(args.out, f"bbs_topk_icp_{args.scenario}.csv")
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
