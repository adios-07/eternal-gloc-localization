#!/usr/bin/env python3
"""Active debugger for bl_bbs's SE(2) search, for one scenario.

bl_bbs (baselines/common/bev.py:match_scan_to_map) is NOT a BFS / branch-and-
bound tree. It is an exhaustive FFT correlative search: it sweeps ~120 headings
(0..360 deg at YAW_STEP_DEG), and for each heading scores the ENTIRE translation
grid in one FFT, takes that heading's argmax, and updates a running "best" pose
whenever the score strictly improves. That running-best sequence is the
"provisional pose estimate that keeps getting better".

This tool mirrors that exact loop (calling the real bev primitives) and records,
per heading:
  - the argmax pose the search would take at that heading, and its distance to
    ground truth (e_t / e_r),
  - the correlation score AT THE TRUE POSE CELL, so we can see the true pose
    lose to an alias by a hair,
  - whether that heading updated the running best.

From that it answers: was the provisional best ever closer to truth than the
final answer, and where did it deviate. A fidelity check asserts the mirror's
final pose equals what match_scan_to_map returns, so the trace matches the
shipped baseline.

    python tools/bbs_debug.py --scenario 000014 --scenarios scenarios/dev/A \
        --map map/prior_map.pcd --gt scenarios/dev/gt/A.txt --last 20 --topk 5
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
    precompute_map_fft, correlate_translation_full_precomputed,
    reference_point_scores, match_scan_to_map,
)
from common.submission_writer import pose_matrix_from_xy_yaw  # noqa: E402
from metrics import pose_error  # noqa: E402
from io_formats import load_gt  # noqa: E402

# mirror bl_bbs/run.py exactly
RESOLUTION_M = 0.25
YAW_STEP_DEG = 3.0
SENSOR_HEIGHT_M = 1.0
RACK_PITCH_M = 5.0   # peak-suppression radius for the top-K report


def yaw_of(T):
    return math.degrees(math.atan2(float(T[1, 0]), float(T[0, 0])))


def err_to_gt(x, y, yaw, T_gt):
    """x, y in the ORIGINAL map frame; yaw in radians."""
    T = pose_matrix_from_xy_yaw(x, y, yaw, z=SENSOR_HEIGHT_M)
    return pose_error(T_gt, T)


def topk_peaks(combined, yaw, x_min, y_min, T_gt, k, res, min_sep_cells):
    """K highest local maxima of one heading's correlation grid, greedily kept
    at least min_sep_cells apart, each converted to the original map frame."""
    flat = np.argsort(combined, axis=None)[::-1]
    nx, ny = combined.shape
    peaks = []
    for idx in flat:
        i, j = divmod(int(idx), ny)
        if any(math.hypot(i - pi, j - pj) < min_sep_cells for pi, pj, _ in peaks):
            continue
        peaks.append((i, j, float(combined[i, j])))
        if len(peaks) == k:
            break
    rows = []
    for i, j, score in peaks:
        x, y = i * res + x_min, j * res + y_min
        e_t, e_r = err_to_gt(x, y, yaw, T_gt)
        rows.append((x, y, score, e_t, e_r))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True, help="scenario id, e.g. 000014")
    ap.add_argument("--scenarios", required=True, help="dir with <id>/lidar.pcd")
    ap.add_argument("--map", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--last", type=int, default=20, help="print the last N running-best updates")
    ap.add_argument("--topk", type=int, default=5, help="peaks to report at the winning heading")
    ap.add_argument("--out", help="dir to write bbs_debug_<scenario>.csv (all per-heading rows)")
    args = ap.parse_args(argv)

    gt = load_gt(args.gt)
    if args.scenario not in gt:
        print(f"error: scenario {args.scenario} not in {args.gt}", file=sys.stderr)
        return 1
    T_gt = gt[args.scenario]

    scan_path = os.path.join(args.scenarios, args.scenario, "lidar.pcd")
    if not os.path.exists(scan_path):
        print(f"error: no scan at {scan_path}", file=sys.stderr)
        return 1
    scan = np.asarray(o3d.io.read_point_cloud(scan_path).points)

    map_points = np.asarray(o3d.io.read_point_cloud(args.map).points)
    x_min, x_max = map_points[:, 0].min(), map_points[:, 0].max()
    y_min, y_max = map_points[:, 1].min(), map_points[:, 1].max()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length, width = x_max - x_min, y_max - y_min
    map_shifted = map_points - np.array([x_min, y_min, 0.0])

    slice_bands, slice_weights = build_slice_bands(z_min, z_max)
    query_half_extent_m = min(75.0, min(length, width) / 2.5)
    res = RESOLUTION_M

    # --- set up exactly like match_scan_to_map -------------------------------
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, res, z_lo, z_hi).grid
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / res))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / res)))
    map_ffts = [precompute_map_fft(g, qn, qn) for g in map_grids]
    yaws = np.arange(0.0, 2 * np.pi, np.radians(YAW_STEP_DEG))

    # the true pose's cell in the shifted search grid, so we can read its score
    gt_i = int(np.clip(round((T_gt[0, 3] - x_min) / res), 0, nx - 1))
    gt_j = int(np.clip(round((T_gt[1, 3] - y_min) / res), 0, ny - 1))

    print(f"scenario {args.scenario}")
    print(f"  ground truth: x={T_gt[0,3]:.3f}  y={T_gt[1,3]:.3f}  yaw={yaw_of(T_gt):.3f} deg")
    print(f"  map {length:.1f}x{width:.1f} m, grid {nx}x{ny} @ {res} m, "
          f"{len(yaws)} headings @ {YAW_STEP_DEG} deg, query_half_extent={query_half_extent_m:.1f} m")
    print(f"  true-pose cell: ({gt_i}, {gt_j})\n")

    rows = []                       # per-heading rows
    best = (0.0, 0.0, 0.0, -np.inf) # x, y, yaw (shifted frame / rad)
    best_combined = None            # winning heading's grid, for top-K
    best_yaw = 0.0

    for yaw in yaws:
        rotated = rotate_points_2d(scan, yaw)
        combined = np.zeros((nx, ny), dtype=np.float32)
        for (z_lo, z_hi), (map_f, map_shape), w in zip(slice_bands, map_ffts, slice_weights):
            query_grid = rasterize_slice(rotated, -query_half_extent_m, -query_half_extent_m,
                                          2 * query_half_extent_m, 2 * query_half_extent_m,
                                          res, z_lo, z_hi).grid
            full_corr, (qnx, qny) = correlate_translation_full_precomputed(query_grid, map_f, map_shape)
            combined += w * reference_point_scores(full_corr, qnx, qny, ref_px, ref_px, nx, ny)

        i, j = np.unravel_index(np.argmax(combined), combined.shape)
        score = float(combined[i, j])
        score_at_truth = float(combined[gt_i, gt_j])

        x_orig, y_orig = i * res + x_min, j * res + y_min
        e_t, e_r = err_to_gt(x_orig, y_orig, float(yaw), T_gt)

        improved = score > best[3]
        if improved:
            best = (i * res, j * res, float(yaw), score)
            best_combined, best_yaw = combined.copy(), float(yaw)

        rows.append({
            "yaw_deg": math.degrees(float(yaw)), "x": x_orig, "y": y_orig,
            "score": score, "score_at_truth": score_at_truth,
            "e_t": e_t, "e_r": e_r, "improved": improved,
        })

    # --- fidelity: the mirror must equal the shipped search ------------------
    bx, by, byaw, bscore, _ = match_scan_to_map(
        scan, map_shifted, length, width, slice_bands, slice_weights,
        resolution=res, yaw_step_deg=YAW_STEP_DEG, query_half_extent_m=query_half_extent_m)
    assert (abs(bx - best[0]) < 1e-6 and abs(by - best[1]) < 1e-6
            and abs(byaw - best[2]) < 1e-9 and abs(bscore - best[3]) < 1e-3), \
        f"mirror drifted from match_scan_to_map: {best} vs {(bx, by, byaw, bscore)}"

    improved_rows = [r for r in rows if r["improved"]]
    final = improved_rows[-1]
    closest = min(improved_rows, key=lambda r: r["e_t"])

    # --- report --------------------------------------------------------------
    print(f"running-best updates: {len(improved_rows)}  (showing last {min(args.last, len(improved_rows))})")
    print(f"  {'yaw':>7} {'x':>9} {'y':>9} {'score':>9} {'@truth':>9} {'e_t[m]':>9} {'e_r[deg]':>9}")
    for r in improved_rows[-args.last:]:
        print(f"  {r['yaw_deg']:7.1f} {r['x']:9.2f} {r['y']:9.2f} {r['score']:9.1f} "
              f"{r['score_at_truth']:9.1f} {r['e_t']:9.2f} {r['e_r']:9.3f}")

    print("\ndeviation analysis")
    print(f"  final best:   yaw={final['yaw_deg']:.1f}  e_t={final['e_t']:.2f} m  e_r={final['e_r']:.3f} deg  score={final['score']:.1f}")
    print(f"  closest best: yaw={closest['yaw_deg']:.1f}  e_t={closest['e_t']:.2f} m  score={closest['score']:.1f}")
    if closest["e_t"] < final["e_t"] - 1e-6:
        print(f"  -> the provisional best WAS closer earlier (e_t {closest['e_t']:.2f} m at "
              f"yaw {closest['yaw_deg']:.1f}) and then deviated to the higher-scoring alias.")
    else:
        print("  -> the provisional best was never closer than the final: it went to the "
              "alias as soon as the winning heading was reached (exhaustive search never "
              "sits near truth first).")

    # min argmax e_t over ALL headings (did truth ever win a heading outright?)
    min_any = min(rows, key=lambda r: r["e_t"])
    print(f"  best argmax over all headings: e_t={min_any['e_t']:.2f} m at yaw {min_any['yaw_deg']:.1f} "
          f"(if > ~2 m, no heading's global max ever landed on the true pose)")

    print(f"\ntop-{args.topk} peaks at the winning heading (yaw {math.degrees(best_yaw):.1f} deg)")
    print(f"  {'x':>9} {'y':>9} {'score':>9} {'e_t[m]':>9} {'e_r[deg]':>9}")
    peaks = topk_peaks(best_combined, best_yaw, x_min, y_min, T_gt,
                       args.topk, res, int(round(RACK_PITCH_M / res)))
    for x, y, score, e_t, e_r in peaks:
        tag = "  <- TRUE POSE" if e_t < 2.0 else ""
        print(f"  {x:9.2f} {y:9.2f} {score:9.1f} {e_t:9.2f} {e_r:9.3f}{tag}")
    truth_peaks = [p for p in peaks if p[3] < 2.0]
    if truth_peaks and peaks[0][3] >= 2.0:
        margin = peaks[0][2] - truth_peaks[0][2]
        print(f"  the true pose is a peak but the winner out-scores it by {margin:.1f} "
              f"({100*margin/peaks[0][2]:.2f}% of the winning score): a near-tie alias.")

    if args.out:
        os.makedirs(args.out, exist_ok=True)
        csv_path = os.path.join(args.out, f"bbs_debug_{args.scenario}.csv")
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"\nwrote {csv_path} ({len(rows)} per-heading rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
