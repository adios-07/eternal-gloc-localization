#!/usr/bin/env python3
"""Global localization by FFT correlative search with ICP-blended peak selection.

This is the full pipeline for the best-known method on the dev split:
**score 99.49, SR@fine 1.000 (40/40)**, against the `bl_bbs` baseline's
97.74 / 0.975.

Per scenario:

  1. Exhaustive BEV/FFT correlative search over every (x, y) at 120 headings.
     Identical to the `bl_bbs` baseline.
  2. Keep the top K peaks of the winning heading's score grid, non-max
     suppressed so they are distinct places rather than several cells of one
     bump.
  3. ICP-refine each of the K peaks independently on its own local crop.
  4. Choose between them with a blend of the two signals:

         score = fft_score / peak0_fft_score  +  lambda * icp_fitness

  5. Submit the argmax as a single hypothesis at weight 1.0.

Why blend rather than choose one signal. The baseline takes the single highest
correlation peak, which is right on 39 of 40 dev scenarios; the one it misses it
misses by 110 m, because an aliased warehouse bay out-scores the true one by
0.53%. ICP fitness is a genuinely independent view (full 3D scan against local
map surfaces, rather than a coarse 2D occupancy overlap) but is useless alone --
selecting purely by it scores 82.07, because fitness differences between
near-identical bays are ~0.001-0.004, i.e. noise. Blending makes the decision a
ratio test: an alias wins only if its fitness lead exceeds (1/lambda) times its
correlation deficit, which noise cannot supply but a genuine near-tie can.

lambda is a free parameter. The optimum measured on the dev split is the open
interval (0.06926, 27.19) -- 392x wide, so the choice is not delicate. The
default below is its geometric centre.

Self-contained by design: this file is submission-bound and imports nothing from
the other tools in this directory, only the challenge's shared `baselines/common`
library, numpy and open3d.

Structured so that emitting multiple weighted hypotheses later changes only the
output step: `run_scenario` returns the full ranked candidate list, and `main`
currently writes just the best one.

    python tools/bbs_blend.py --scenarios scenarios/dev/A \
        --map map/prior_map.pcd --out submission.txt
"""

import argparse
import multiprocessing
import os
import sys
import time

import numpy as np
import open3d as o3d

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "baselines"))

from common.bev import (  # noqa: E402
    build_slice_bands, rasterize_slice, rotate_points_2d,
    precompute_map_fft, correlate_translation_full_precomputed, reference_point_scores,
)
from common.icp import refine_pose, crop_map_near  # noqa: E402
from common.submission_writer import (  # noqa: E402
    SubmissionWriter, write_submission_meta, pose_matrix_from_xy_yaw,
)

# Search parameters, matching the bl_bbs baseline exactly.
RESOLUTION_M = 0.25
YAW_STEP_DEG = 3.0
SENSOR_HEIGHT_M = 1.0      # fixed rig height (docs/SENSORS.md); ICP's initial Z
ICP_CROP_RADIUS_M = 5.0
MIN_CROP_POINTS = 100      # below this refine_pose has nothing to fit

# Selection parameters.
K_PEAKS = 5
NMS_RADIUS_M = 2.5         # half a rack pitch, so the K peaks are distinct bays
LAMBDA = 1.37              # geometric centre of the measured optimal interval
LAMBDA_OPTIMAL_RANGE = (0.06926, 27.19)   # measured on the 40-scenario dev split


def nms_peaks(grid, n, min_sep_cells):
    """The n highest cells of `grid` kept at least min_sep_cells apart (greedy
    non-max suppression). A raw top-n off a correlation surface is usually n
    cells of one bump; NMS makes each returned peak a distinct place."""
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


def search_topk(scan, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                query_half_extent_m, k, min_sep_cells):
    """Exhaustive SE(2) correlative search. Returns the winning heading's top-k
    peaks as (i, j, fft_score), plus the winning yaw.

    This is the bl_bbs search loop; the only difference from the baseline is
    that it keeps the winning heading's whole score grid so more than one peak
    can be read off it, instead of returning the single argmax.
    """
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


def run_scenario(scan, map_shifted, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                  query_half_extent_m, k, min_sep_cells, lam, x_min, y_min):
    """Returns every candidate as a dict, ranked by blended score, best first.

    The caller currently submits only `candidates[0]`. Returning the whole
    ranked list is deliberate: emitting several weighted hypotheses later is
    then a change to the output step alone, not to this pipeline.
    """
    peaks, yaw = search_topk(scan, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                             query_half_extent_m, k, min_sep_cells)
    peak0_score = peaks[0][2]

    candidates = []
    for rank, (i, j, fft_score) in enumerate(peaks):
        gx, gy = i * RESOLUTION_M, j * RESOLUTION_M
        local_map = crop_map_near(map_shifted, gx, gy, ICP_CROP_RADIUS_M)
        if local_map.shape[0] > MIN_CROP_POINTS:
            rx, ry, ryaw, fitness = refine_pose(scan, local_map, gx, gy, yaw,
                                                init_z=SENSOR_HEIGHT_M)
        else:
            # too little local geometry to refine against; keep the grid pose
            # and score it as an unmatched candidate
            rx, ry, ryaw, fitness = gx, gy, yaw, 0.0

        fft_pct = fft_score / peak0_score if peak0_score else 0.0
        candidates.append({
            "peak_rank": rank,
            "x": rx + x_min,          # back to the original map frame
            "y": ry + y_min,
            "yaw": ryaw,
            "fft_score": fft_score,
            "fft_pct": fft_pct,
            "icp_fitness": fitness,
            "blended": fft_pct + lam * fitness,
        })

    candidates.sort(key=lambda c: c["blended"], reverse=True)
    return candidates


# Scenarios are independent and numpy's FFT is single-threaded, so a sequential
# run leaves every core but one idle. Workers start via "spawn" and load the map
# themselves rather than inheriting it through fork: the parent has already used
# Open3D by then, and forking a process with live thread pools gives the child
# locks whose owning threads do not exist in it (see baselines/bl_bbs/run.py).
_CTX = {}


def _init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                  query_half_extent_m, scenarios, k, nms_radius_m, lam):
    map_shifted = np.asarray(o3d.io.read_point_cloud(map_path).points) - np.array([x_min, y_min, 0.0])
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M, z_lo, z_hi).grid
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    map_ffts = [precompute_map_fft(g, qn, qn) for g in map_grids]
    _CTX.update(scenarios=scenarios, map_shifted=map_shifted, x_min=x_min, y_min=y_min,
                slice_bands=slice_bands, slice_weights=slice_weights, nx=nx, ny=ny,
                ref_px=ref_px, map_ffts=map_ffts, query_half_extent_m=query_half_extent_m,
                k=k, min_sep_cells=max(1, int(round(nms_radius_m / RESOLUTION_M))), lam=lam)


def _run_one(scenario_id):
    c = _CTX
    t0 = time.time()
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(c["scenarios"], scenario_id, "lidar.pcd")).points)
    candidates = run_scenario(scan, c["map_shifted"], c["map_ffts"], c["nx"], c["ny"],
                              c["ref_px"], c["slice_bands"], c["slice_weights"],
                              c["query_half_extent_m"], c["k"], c["min_sep_cells"],
                              c["lam"], c["x_min"], c["y_min"])
    return scenario_id, candidates, time.time() - t0


def main():
    ap = argparse.ArgumentParser(
        description="FFT correlative search with ICP-blended peak selection.")
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--k", type=int, default=K_PEAKS,
                    help=f"peaks to consider and ICP-refine (default {K_PEAKS})")
    ap.add_argument("--nms-radius-m", type=float, default=NMS_RADIUS_M,
                    help=f"minimum spacing between candidates (default {NMS_RADIUS_M}, "
                         "half a rack pitch)")
    ap.add_argument("--lambda", dest="lam", type=float, default=LAMBDA,
                    help=f"weight on ICP fitness in the blend (default {LAMBDA}). "
                         f"Any value in {LAMBDA_OPTIMAL_RANGE} selects identically on the "
                         "dev split; 0 reproduces the bl_bbs baseline exactly")
    ap.add_argument("--workers", type=int, default=8,
                    help="parallel scenario workers (0 = all cores, 1 = sequential)")
    args = ap.parse_args()

    map_points = np.asarray(o3d.io.read_point_cloud(args.map).points)
    x_min, y_min = map_points[:, 0].min(), map_points[:, 1].min()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length = map_points[:, 0].max() - x_min
    width = map_points[:, 1].max() - y_min
    slice_bands, slice_weights = build_slice_bands(z_min, z_max)
    # cap the 70 m lidar range so small maps still leave room for the search
    query_half_extent_m = min(75.0, min(length, width) / 2.5)

    scenario_ids = sorted(d for d in os.listdir(args.scenarios)
                           if os.path.isdir(os.path.join(args.scenarios, d)))
    workers = args.workers if args.workers > 0 else (os.cpu_count() or 1)
    workers = max(1, min(workers, len(scenario_ids)))
    init_args = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
                 query_half_extent_m, args.scenarios, args.k, args.nms_radius_m, args.lam)

    print(f"{len(scenario_ids)} scenarios, k={args.k}, nms={args.nms_radius_m} m, "
          f"lambda={args.lam}, {workers} workers")

    t_start = time.time()
    if workers == 1:
        _init_worker(*init_args)
        results = [_run_one(sid) for sid in scenario_ids]
    else:
        # map() keeps results in scenario order, so the submission is identical
        # to the sequential one regardless of worker count
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(workers, initializer=_init_worker, initargs=init_args) as pool:
            results = pool.map(_run_one, scenario_ids)

    writer = SubmissionWriter(args.out)
    cpu_sec_total = 0.0
    n_overridden = 0
    for scenario_id, candidates, elapsed in results:
        cpu_sec_total += elapsed
        best = candidates[0]
        writer.add(scenario_id, pose_matrix_from_xy_yaw(best["x"], best["y"], best["yaw"],
                                                        z=SENSOR_HEIGHT_M),
                   weight=1.0, k=0)
        overrode = best["peak_rank"] != 0
        n_overridden += overrode
        note = f"  <- OVERRODE fft argmax (peak {best['peak_rank']})" if overrode else ""
        print(f"{scenario_id}: pose=({best['x']:.2f}, {best['y']:.2f}, "
              f"yaw={np.degrees(best['yaw']):.1f}deg) fft_pct={best['fft_pct']:.4f} "
              f"icp_fitness={best['icp_fitness']:.3f} blended={best['blended']:.3f} "
              f"({elapsed:.1f}s){note}")

    writer.write()
    write_submission_meta(
        args.out + ".meta.json", method_name="bbs_blend",
        runtime_sec_total=time.time() - t_start,
        params={"k": args.k, "nms_radius_m": args.nms_radius_m, "lambda": args.lam,
                "lambda_optimal_range": list(LAMBDA_OPTIMAL_RANGE),
                "select": "fft_pct + lambda*icp_fitness",
                "resolution_m": RESOLUTION_M, "yaw_step_deg": YAW_STEP_DEG,
                "icp_crop_radius_m": ICP_CROP_RADIUS_M, "slice_weights": slice_weights,
                "workers": workers, "cpu_sec_total": cpu_sec_total},
        n_scenarios=len(scenario_ids),
    )
    print(f"wrote {args.out} ({len(scenario_ids)} scenarios; "
          f"the blend overrode the FFT argmax in {n_overridden})")


if __name__ == "__main__":
    main()
