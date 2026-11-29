#!/usr/bin/env python3
"""Experiment: bl_bbs search, but pick the answer by ICP fitness among the top-K
correlation peaks instead of trusting the single correlation argmax.

Per scenario: sweep headings (real bl_bbs search), take the top-K peaks of the
winning heading's correlation grid (non-max suppressed), ICP-refine each, and
submit the ONE with the highest ICP fitness as a single hypothesis (weight 1.0).
No hedging. Motivation: on 000014 the true pose is peak #2 by correlation but #1
by ICP fitness (tools/bbs_topk_icp.py), so fitness-selection should recover it
without diluting the scenarios bl_bbs already gets right.

Standalone; does not touch baselines/. Drives common/bev.py + common/icp.py
directly, mirroring bl_bbs/run.py's framing (map shift, query_half_extent,
spawn workers that reload the map).

    python tools/bbs_fitness_select.py --scenarios scenarios/dev/A \
        --map map/prior_map.pcd --out out/sub_bbs_fit.txt --workers 8
"""

import argparse
import multiprocessing
import os
import sys
import time

import numpy as np
import open3d as o3d

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "baselines"))

from common.bev import (  # noqa: E402
    build_slice_bands, rasterize_slice, rotate_points_2d,
    precompute_map_fft, correlate_translation_full_precomputed, reference_point_scores,
)
from common.icp import refine_pose, crop_map_near  # noqa: E402
from common.submission_writer import (  # noqa: E402
    SubmissionWriter, write_submission_meta, pose_matrix_from_xy_yaw,
)

RESOLUTION_M = 0.25
YAW_STEP_DEG = 3.0
SENSOR_HEIGHT_M = 1.0
ICP_CROP_RADIUS_M = 5.0
K_PEAKS = 3
NMS_RADIUS_M = 5.0   # one rack pitch: the top peaks are distinct bays


def nms_peaks(grid, n, min_sep_cells):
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


def search_topk(scan, map_grids, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                query_half_extent_m, k, min_sep_cells):
    """Returns the winning heading's top-k peaks as (i, j, bev_score), plus the
    winning yaw. Same loop as bl_bbs, keeping the best heading's grid."""
    yaws = np.arange(0.0, 2 * np.pi, np.radians(YAW_STEP_DEG))
    best_score, best_yaw, best_combined = -np.inf, 0.0, None
    for yaw in yaws:
        rotated = rotate_points_2d(scan, yaw)
        combined = np.zeros((nx, ny), dtype=np.float32)
        for (z_lo, z_hi), (map_f, map_shape), w in zip(slice_bands, map_ffts, slice_weights):
            query_grid = rasterize_slice(rotated, -query_half_extent_m, -query_half_extent_m,
                                          2 * query_half_extent_m, 2 * query_half_extent_m,
                                          RESOLUTION_M, z_lo, z_hi).grid
            full_corr, (qnx, qny) = correlate_translation_full_precomputed(query_grid, map_f, map_shape)
            combined += w * reference_point_scores(full_corr, qnx, qny, ref_px, ref_px, nx, ny)
        s = float(combined.max())
        if s > best_score:
            best_score, best_yaw, best_combined = s, float(yaw), combined.copy()

    peaks = [(i, j, float(best_combined[i, j])) for i, j in nms_peaks(best_combined, k, min_sep_cells)]
    return peaks, best_yaw


_CTX = {}


def _init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                  query_half_extent_m, scenarios, k, nms_radius_m):
    map_shifted = np.asarray(o3d.io.read_point_cloud(map_path).points) - np.array([x_min, y_min, 0.0])
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M, z_lo, z_hi).grid
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    map_ffts = [precompute_map_fft(g, qn, qn) for g in map_grids]
    _CTX.update(scenarios=scenarios, map_shifted=map_shifted, x_min=x_min, y_min=y_min,
                slice_bands=slice_bands, slice_weights=slice_weights, nx=nx, ny=ny, ref_px=ref_px,
                map_ffts=map_ffts, query_half_extent_m=query_half_extent_m, k=k,
                min_sep_cells=max(1, int(round(nms_radius_m / RESOLUTION_M))))


def _run_one(scenario_id):
    t0 = time.time()
    c = _CTX
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(c["scenarios"], scenario_id, "lidar.pcd")).points)

    peaks, yaw = search_topk(scan, None, c["map_ffts"], c["nx"], c["ny"], c["ref_px"],
                             c["slice_bands"], c["slice_weights"], c["query_half_extent_m"],
                             c["k"], c["min_sep_cells"])

    # ICP-refine each peak; pick the one with the best ICP fitness
    best = None  # (fitness, x, y, yaw, bev_score, rank)
    for rank, (i, j, score) in enumerate(peaks):
        local_map = crop_map_near(c["map_shifted"], i * RESOLUTION_M, j * RESOLUTION_M, ICP_CROP_RADIUS_M)
        if local_map.shape[0] > 100:
            rx, ry, ryaw, fit = refine_pose(scan, local_map, i * RESOLUTION_M, j * RESOLUTION_M,
                                            yaw, init_z=SENSOR_HEIGHT_M)
        else:
            rx, ry, ryaw, fit = i * RESOLUTION_M, j * RESOLUTION_M, yaw, 0.0
        if best is None or fit > best[0]:
            best = (fit, rx, ry, ryaw, score, rank)

    fit, rx, ry, ryaw, score, rank = best
    return (scenario_id, rx + c["x_min"], ry + c["y_min"], ryaw, score, fit, rank,
            len(peaks), time.time() - t0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=0, help="0 = all cores, 1 = sequential")
    ap.add_argument("--k", type=int, default=K_PEAKS)
    ap.add_argument("--nms-radius-m", type=float, default=NMS_RADIUS_M)
    args = ap.parse_args()

    map_points = np.asarray(o3d.io.read_point_cloud(args.map).points)
    x_min, y_min = map_points[:, 0].min(), map_points[:, 1].min()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length = map_points[:, 0].max() - x_min
    width = map_points[:, 1].max() - y_min
    slice_bands, slice_weights = build_slice_bands(z_min, z_max)
    query_half_extent_m = min(75.0, min(length, width) / 2.5)

    scenario_ids = sorted(d for d in os.listdir(args.scenarios)
                           if os.path.isdir(os.path.join(args.scenarios, d)))
    workers = args.workers if args.workers > 0 else (os.cpu_count() or 1)
    workers = max(1, min(workers, len(scenario_ids)))
    init_args = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
                 query_half_extent_m, args.scenarios, args.k, args.nms_radius_m)

    t_start = time.time()
    if workers == 1:
        _init_worker(*init_args)
        results = [_run_one(sid) for sid in scenario_ids]
    else:
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(workers, initializer=_init_worker, initargs=init_args) as pool:
            results = pool.map(_run_one, scenario_ids)

    writer = SubmissionWriter(args.out)
    n_nonzero_rank = 0
    for scenario_id, x, y, yaw, score, fit, rank, npk, elapsed in results:
        writer.add(scenario_id, pose_matrix_from_xy_yaw(x, y, yaw, z=SENSOR_HEIGHT_M), weight=1.0, k=0)
        if rank != 0:
            n_nonzero_rank += 1
        print(f"{scenario_id}: pose=({x:.2f}, {y:.2f}, yaw={np.degrees(yaw):.1f}deg) "
              f"bev_score={score:.1f} icp_fitness={fit:.3f} chose_peak={rank}/{npk} ({elapsed:.1f}s)")
    writer.write()
    write_submission_meta(args.out + ".meta.json", "bl_bbs_fitsel", time.time() - t_start,
                          {"k": args.k, "nms_radius_m": args.nms_radius_m, "workers": workers,
                           "select": "max_icp_fitness"}, n_scenarios=len(scenario_ids))
    print(f"wrote {args.out} ({len(scenario_ids)} scenarios; "
          f"fitness picked a non-argmax peak in {n_nonzero_rank})")


if __name__ == "__main__":
    main()
