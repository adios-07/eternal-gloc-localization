#!/usr/bin/env python3
"""Far-clip fallback v2: top-N-yaw FFT search (isolated lane, no pipeline edits).

Diagnosis (past data): far12m failures split into
  - yaw-flips (e_r ~= 180 deg): FFT search keeps ONE yaw; the flipped yaw wins
    the FFT stage, the true yaw is never refined. GT-init ICP fitness 0.68-0.96
    -> fixable if the true yaw becomes a candidate.
  - translation aliasing: true pose not in top-k peaks at the best yaw; GT-init
    fitness 0.89-0.98 -> fixable with more peaks + stronger lambda blend.
  - genuinely ambiguous (GT-init fitness 0.19-0.29): no search can fix.

Fallback = keep top-N yaws by FFT score (plus the 180 deg complement), refine
k peaks per yaw with ICP, rank ALL candidates by blended = fft_pct + lam*fitness.

Usage:
  python tools/proto_farclip_topnyaw.py --set-dir <A dir> --out <dir> \
      --gt scenarios/dev/gt/A.txt --n-yaws 2 --k 8 --lambda 1.0 --workers 4
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import open3d as o3d

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "eval"))

from gloc_pipeline_v2 import (  # noqa: E402
    rasterize_slice, precompute_map_fft, correlate_translation_full_precomputed,
    nms_peaks, refine_pose, SENSOR_HEIGHT_M, RESOLUTION_M, YAW_STEP_DEG,
    BAND_WEIGHTS_LEGACY, MIN_CROP_POINTS)
from common.bev import build_slice_bands, rotate_points_2d, reference_point_scores  # noqa: E402
from common.icp import crop_map_near  # noqa: E402
from io_formats import load_gt  # noqa: E402
from metrics import score_scenario, kitti_line_to_matrix  # noqa: E402

MAP = os.path.join(REPO, "map/prior_map.pcd")


def search_topk_n(scan, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                  query_half_extent_m, k, min_sep_cells, floor_index, fast_fft,
                  n_yaws):
    """Like search_topk but returns the top-n_yaws headings (by combined.max),
    each with its top-k NMS peaks. Also always includes the 180 deg complement
    of the best yaw if not already in the top set (yaw-flip recovery)."""
    yaws = np.arange(0.0, 2 * np.pi, np.radians(YAW_STEP_DEG))
    scores = []
    for yaw in yaws:
        rotated = rotate_points_2d(scan, yaw)
        combined = np.zeros((nx, ny), dtype=np.float32)
        for (z_lo, z_hi), (map_f, map_shape), w in zip(slice_bands, map_ffts, slice_weights):
            query_grid = rasterize_slice(rotated, -query_half_extent_m, -query_half_extent_m,
                                         2 * query_half_extent_m, 2 * query_half_extent_m,
                                         RESOLUTION_M, z_lo, z_hi, floor_index=floor_index)
            full_corr, (qnx, qny) = correlate_translation_full_precomputed(
                query_grid, map_f, map_shape, fast_fft=fast_fft)
            combined += w * reference_point_scores(full_corr, qnx, qny, ref_px, ref_px, nx, ny)
        scores.append((float(combined.max()), yaw, combined))
    scores.sort(key=lambda t: -t[0])

    keep = [scores[0]]
    for _, yaw, _ in scores[1:]:
        if len(keep) >= n_yaws:
            break
        keep.append((scores[0][0], yaw, None))
    # 180 deg complement of best yaw
    comp = (scores[0][1] + np.pi) % (2 * np.pi)
    if not any(abs(y - comp) < 1e-6 for _, y, _ in keep):
        keep.append((scores[0][0], comp, None))

    out = []
    for best_score, yaw, combined in keep:
        if combined is None:
            # recompute combined for the complement yaw
            rotated = rotate_points_2d(scan, yaw)
            combined = np.zeros((nx, ny), dtype=np.float32)
            for (z_lo, z_hi), (map_f, map_shape), w in zip(slice_bands, map_ffts, slice_weights):
                query_grid = rasterize_slice(rotated, -query_half_extent_m, -query_half_extent_m,
                                             2 * query_half_extent_m, 2 * query_half_extent_m,
                                             RESOLUTION_M, z_lo, z_hi, floor_index=floor_index)
                full_corr, (qnx, qny) = correlate_translation_full_precomputed(
                    query_grid, map_f, map_shape, fast_fft=fast_fft)
                combined += w * reference_point_scores(full_corr, qnx, qny, ref_px, ref_px, nx, ny)
        peaks = [(i, j, float(combined[i, j])) for i, j in nms_peaks(combined, k, min_sep_cells)]
        out.append((yaw, peaks, best_score))
    return out


def run_scenario_n(scan, map_shifted, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                   query_half_extent_m, k, min_sep_cells, lam, crop_radius_m, match_dist_m,
                   normal_radius, normal_max_nn, icp_iters, robust_kernel, kernel_scale,
                   floor_index, fast_fft, n_yaws):
    yaw_results = search_topk_n(scan, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                                query_half_extent_m, k, min_sep_cells, floor_index, fast_fft,
                                n_yaws)
    peak0_score = yaw_results[0][1][0][2] if yaw_results[0][1] else 1.0
    candidates = []
    for yaw, peaks, _best_score in yaw_results:
        for rank, (i, j, fft_score) in enumerate(peaks):
            gx, gy = i * RESOLUTION_M, j * RESOLUTION_M
            local_map = crop_map_near(map_shifted, gx, gy, crop_radius_m)
            if local_map.shape[0] > MIN_CROP_POINTS:
                rx, ry, ryaw, fitness = refine_pose(
                    scan, local_map, gx, gy, yaw, init_z=SENSOR_HEIGHT_M,
                    max_correspondence_dist=match_dist_m, max_iterations=icp_iters,
                    normal_radius=normal_radius, normal_max_nn=normal_max_nn,
                    robust_kernel=robust_kernel, kernel_scale=kernel_scale, gicp=False)
            else:
                rx, ry, ryaw, fitness = gx, gy, yaw, 0.0
            fft_pct = fft_score / peak0_score if peak0_score else 0.0
            candidates.append({"x": rx, "y": ry, "yaw": ryaw, "fft_score": fft_score,
                               "fft_pct": fft_pct, "icp_fitness": fitness,
                               "blended": fft_pct + lam * fitness})
    candidates.sort(key=lambda c: c["blended"], reverse=True)
    return candidates


_CTX = {}


def _run_one(sid):
    c = _CTX
    t0 = time.time()
    scan = np.asarray(o3d.io.read_point_cloud(os.path.join(c["set_dir"], sid, "lidar.pcd")).points)
    if c["band_z_shift"]:
        scan_b = scan.copy()
        scan_b[:, 2] += SENSOR_HEIGHT_M
    else:
        scan_b = scan
    cands = run_scenario_n(scan_b, c["map_shifted"], c["map_ffts"], c["nx"], c["ny"],
                           c["ref_px"], c["slice_bands"], c["slice_weights"],
                           c["query_half_extent_m"], c["k"], c["min_sep_cells"],
                           c["lam"], c["crop_radius_m"], c["match_dist_m"],
                           0.5, 10, 50, "gm", 0.02, True, True, c["n_yaws"])
    best = cands[0]
    return sid, best, time.time() - t0


def _init_worker(set_dir, map_shifted, map_ffts, nx, ny, ref_px, slice_bands,
                 slice_weights, query_half_extent_m, k, min_sep_cells, lam,
                 crop_radius_m, match_dist_m, n_yaws, band_z_shift):
    _CTX.update(set_dir=set_dir, map_shifted=map_shifted, map_ffts=map_ffts,
                nx=nx, ny=ny, ref_px=ref_px, slice_bands=slice_bands,
                slice_weights=slice_weights, query_half_extent_m=query_half_extent_m,
                k=k, min_sep_cells=min_sep_cells, lam=lam, crop_radius_m=crop_radius_m,
                match_dist_m=match_dist_m, n_yaws=n_yaws, band_z_shift=band_z_shift)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gt", default=os.path.join(REPO, "scenarios/dev/gt/A.txt"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--n-yaws", type=int, default=2)
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--lambda", dest="lam", type=float, default=1.0)
    ap.add_argument("--crop-radius-m", type=float, default=25.0)
    ap.add_argument("--match-dist-m", type=float, default=0.1)
    ap.add_argument("--band-z-shift", action="store_true", default=True)
    args = ap.parse_args()

    set_dir = os.path.abspath(args.set_dir)
    os.makedirs(args.out, exist_ok=True)

    map_pcd = o3d.io.read_point_cloud(MAP)
    map_points = np.asarray(map_pcd.points)
    x_min, x_max = map_points[:, 0].min(), map_points[:, 0].max()
    y_min, y_max = map_points[:, 1].min(), map_points[:, 1].max()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length, width = x_max - x_min, y_max - y_min
    map_shifted = map_points - np.array([x_min, y_min, 0.0])

    slice_bands, _ = build_slice_bands(z_min, z_max)
    slice_weights = BAND_WEIGHTS_LEGACY
    query_half_extent_m = min(75.0, min(length, width) / 2.5)
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M,
                                 z_lo, z_hi, floor_index=True) for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    map_ffts = [precompute_map_fft(g, qn, qn, fast_fft=True) for g in map_grids]
    min_sep_cells = max(1, int(round(2.5 / RESOLUTION_M)))

    scenario_ids = sorted(d for d in os.listdir(set_dir)
                          if os.path.isdir(os.path.join(set_dir, d)))
    gt = load_gt(args.gt)
    print(f"{len(scenario_ids)} scenarios, n_yaws={args.n_yaws}, k={args.k}, "
          f"lambda={args.lam}, {args.workers} workers")

    results = []
    if args.workers > 1:
        import multiprocessing
        ctx = multiprocessing.get_context("spawn")
        init_args = (set_dir, map_shifted, map_ffts, nx, ny, ref_px, slice_bands,
                     slice_weights, query_half_extent_m, args.k, min_sep_cells,
                     args.lam, args.crop_radius_m, args.match_dist_m, args.n_yaws,
                     args.band_z_shift)
        with ctx.Pool(min(args.workers, len(scenario_ids)), initializer=_init_worker,
                      initargs=init_args) as pool:
            results = pool.map(_run_one, scenario_ids)
    else:
        _init_worker(set_dir, map_shifted, map_ffts, nx, ny, ref_px, slice_bands,
                     slice_weights, query_half_extent_m, args.k, min_sep_cells,
                     args.lam, args.crop_radius_m, args.match_dist_m, args.n_yaws,
                     args.band_z_shift)
        results = [_run_one(s) for s in scenario_ids]

    # write submission (track A: sid k w + 12 KITTI pose values, interleaved)
    lines = []
    for sid, best, _ in results:
        c, s_ = np.cos(best["yaw"]), np.sin(best["yaw"])
        R = np.array([[c, -s_, 0.0], [s_, c, 0.0], [0.0, 0.0, 1.0]])
        t = np.array([best["x"] + x_min - 0.002999, best["y"] + y_min, SENSOR_HEIGHT_M])
        vals = [R[0, 0], R[0, 1], R[0, 2], t[0],
                R[1, 0], R[1, 1], R[1, 2], t[1],
                R[2, 0], R[2, 1], R[2, 2], t[2]]
        lines.append(f"{sid} 0 1.0000 " + " ".join(f"{v:.12e}" for v in vals))
    sub_path = os.path.join(args.out, "submission.txt")
    with open(sub_path, "w") as f:
        f.write("\n".join(lines) + "\n")

    # score
    rows = []
    for sid in sorted(gt):
        hyps = []
        for line in open(sub_path):
            if line.startswith(sid + " "):
                vals = line.split()
                T = kitti_line_to_matrix([float(v) for v in vals[3:]])
                hyps.append(type("H", (), {"T": T, "weight": 1.0})())
                break
        s = score_scenario(sid, gt[sid], hyps, "A")
        d = hyps[0].T[:3, 3] - gt[sid][:3, 3] if hyps else np.full(3, np.nan)
        rows.append({"id": sid, "loss": s.loss, "e_t": s.e_t, "e_r": s.e_r,
                     "sr_fine": s.sr_fine, "dx": float(d[0]), "dy": float(d[1])})
    loss = np.array([r["loss"] for r in rows])
    e_t = np.array([r["e_t"] for r in rows])
    summary = {"n": len(rows), "score": 100.0 * (1.0 - float(np.mean(loss))),
               "sr_fine": float(np.mean([r["sr_fine"] for r in rows])),
               "n_fail": int(sum(1 for r in rows if not r["sr_fine"])),
               "mean_e_t": float(np.nanmean(e_t)),
               "median_e_t": float(np.nanmedian(e_t)),
               "worst": max(rows, key=lambda r: r["e_t"])}
    json.dump({"set": os.path.basename(set_dir), "params": {"n_yaws": args.n_yaws,
               "k": args.k, "lambda": args.lam}, "summary": summary},
              open(os.path.join(args.out, "proto.json"), "w"), indent=1)
    print(f"score={summary['score']:.3f} SR={summary['sr_fine']:.3f} "
          f"fail={summary['n_fail']} med_e_t={summary['median_e_t']*1000:.1f}mm")
    print("wrote", sub_path, "and proto.json")


if __name__ == "__main__":
    main()