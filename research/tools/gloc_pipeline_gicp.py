#!/usr/bin/env python3
"""Self-contained global-localization pipeline, GICP edition: scan -> submission.

The search half (floor-indexed BEV rasterisation, real-FFT correlation over 120
headings, top-K NMS peaks, blended selection) is tools/gloc_pipeline_v2.py's,
unchanged. The refinement half is generalized ICP only -- point-to-plane ICP,
the custom solver and the normal-estimation flags are gone.

Why a separate file. H14 ported GICP into gloc_pipeline_v2.py as
`--icp-solver gicp` and measured it worse than point-to-plane. That port feeds
open3d RAW empirical KNN(20) covariances, and open3d applies the paper's plane
regularisation (eps, 1, 1) only to covariances it builds itself from normals,
so v2's GICP was never the Segal-style algorithm and its `epsilon` was inert.
This file exposes both covariance models and the knobs around them:

    --gicp-cov raw        estimate_covariances fed as-is (v2's numerics; the
                          H25 winner at knn 10)
    --gicp-cov plane      estimate NORMALS; open3d builds (eps,1,1) covariances
    --gicp-knn N          neighbours for the covariance / normal estimate
    --gicp-cov-radius R   >0: Hybrid(radius=R, max_nn=knn) instead of pure KNN
    --gicp-epsilon E      plane-model regularisation (plane only; inert for raw)
    --map-cov crop|global estimate on each ICP crop (v2) or once on the map
    --icp-voxel-m V       voxel-downsample the scan for refinement only
    --robust-kernel K     open3d robust kernel inside the GICP estimator
    --match-dist-m S      one distance, or a coarse-to-fine schedule "0.3,0.1"
                          (the FFT peak can sit ~0.28 m off along the aisle;
                          a 0.1 m window alone cannot pull GICP back from it)

Defaults are the H25 dev optimum (raw covariances, knn 10, schedule 0.3,0.1:
99.9535 with --bias-x-m 0.002237). Guard, with every refinement flag set
explicitly (byte-identical to v2's `--icp-solver gicp` at the same search flags):

    python tools/gloc_pipeline_gicp.py --scenarios scenarios/dev/A \\
        --map map/prior_map.pcd --out out/gicp/guard.txt --workers 6 \\
        --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.3 \\
        --band-weights new --gicp-cov raw --gicp-knn 20 --map-cov crop
    diff out/gicp/guard.txt out/v2/a_gicp_md03.txt && echo GUARD BYTE-IDENTICAL

Only imports from the stdlib, numpy, scipy, open3d, and baselines/common/*.
"""

import argparse
import multiprocessing
import os
import sys
import time

import numpy as np
import scipy.fft
import open3d as o3d

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "baselines"))

from common.bev import build_slice_bands, rotate_points_2d, reference_point_scores  # noqa: E402
from common.submission_writer import (  # noqa: E402
    SubmissionWriter, write_submission_meta, pose_matrix_from_xy_yaw,
)

RESOLUTION_M = 0.25
YAW_STEP_DEG = 3.0
SENSOR_HEIGHT_M = 1.0      # fixed rig height (docs/SENSORS.md); ICP's initial Z
MIN_CROP_POINTS = 100      # below this refinement has nothing to fit

# --- SELECTION DEFAULTS: DO NOT SET LAMBDA BACK TO 0 -------------------------
# K = 3, lambda = 0.3 are the adopted values (docs/EXPERIMENTS.md H19/H20, H28;
# docs/PIPELINES.md). On clean dev every lambda in [0, 10] with K >= 3 gives the
# byte-identical answer (H7, H17, H20), so lambda = 0 buys nothing there; under
# damaged scans lambda = 0.3 recovers +5 scenarios and loses none, and K = 3 is
# one scenario better than 5 (H19/H20). lambda = 0 with K = 5 was the old
# production setting and is the worst of both: five refinements per scan,
# four of them discarded unread (H28). Pass --k 5 --lambda 0 explicitly only
# to reproduce a pre-H28 guard file.
K_PEAKS = 3
NMS_RADIUS_M = 2.5
LAMBDA = 0.3
CROP_RADIUS_M = 25.0       # the ICP-tuned value (H8/H15), held fixed here
MATCH_SCHEDULE = "0.3,0.1" # coarse-to-fine window schedule (H25); a lone 0.1
                           # parks GICP at the FFT-peak init on 3-4 scenarios
ICP_ITERS = 30
GICP_KNN = 10              # H25 optimum; v2 / docs/slight_refinement.md used 20
GICP_EPSILON = 1e-3        # open3d's default

BAND_WEIGHTS_NEW = [1.0, 2.0, 2.0, 1.0, 1.0]
BAND_WEIGHTS_LEGACY = [1.0, 1.0, 1.0, 2.0, 2.0]   # what build_slice_bands returns


# --------------------------------------------------------------------------
# GICP refinement
# --------------------------------------------------------------------------

def cov_search_param(knn, cov_radius):
    """Pure KNN by default; a Hybrid (radius-capped) search when a radius is
    given. Same param object serves both estimate_covariances (raw model) and
    estimate_normals (plane model), so the two models see the same
    neighbourhoods and differ only in how the neighbourhood becomes a
    covariance."""
    if cov_radius > 0.0:
        return o3d.geometry.KDTreeSearchParamHybrid(radius=cov_radius, max_nn=knn)
    return o3d.geometry.KDTreeSearchParamKNN(knn)


def attach_cov_model(pcd, cov_model, search_param):
    """Give `pcd` whatever open3d's GICP needs for the chosen covariance model.

    raw   -- estimate_covariances: the empirical 3x3 scatter of the
             neighbourhood, used by GICP exactly as computed. This is what
             gloc_pipeline_v2.py's --icp-solver gicp does.
    plane -- estimate_normals only. registration_generalized_icp then builds
             each covariance from the normal as R diag(eps, 1, 1) R^T (open3d
             GeneralizedICP.cpp, GetCovarianceFromNormal), which is the Segal
             et al. plane-to-plane model. --gicp-epsilon is only live here.
    """
    if cov_model == "raw":
        pcd.estimate_covariances(search_param=search_param)
    elif cov_model == "plane":
        pcd.estimate_normals(search_param=search_param)
    else:
        raise ValueError(f"unknown cov model {cov_model!r}")


def make_scan_pcd(scan_local, cov_model, search_param):
    """The scan-side cloud with its covariance model attached. The estimate is
    pose-independent (open3d rotates source covariances/normals with T), so it
    is done once per scenario, not once per candidate."""
    scan_pcd = o3d.geometry.PointCloud()
    scan_pcd.points = o3d.utility.Vector3dVector(scan_local.astype(np.float64))
    attach_cov_model(scan_pcd, cov_model, search_param)
    return scan_pcd


def crop_map_pcd(map_shifted, gx, gy, radius, cov_model, search_param,
                 map_cov, global_attr):
    """Map crop for one candidate as a PointCloud, with the covariance model.

    map_cov="crop"   -- estimate on the cropped points alone (v2 numerics; the
                        crop edge sees a one-sided neighbourhood).
    map_cov="global" -- slice the per-point attribute that _init_worker
                        estimated once on the whole map, using the same mask
                        crop_map_near (baselines/common/icp.py) would use.
    """
    dist2 = (map_shifted[:, 0] - gx) ** 2 + (map_shifted[:, 1] - gy) ** 2
    mask = dist2 <= radius ** 2
    pts = map_shifted[mask]
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(pts.astype(np.float64))
    if pts.shape[0] <= MIN_CROP_POINTS:
        return pcd, pts.shape[0]
    if map_cov == "crop":
        attach_cov_model(pcd, cov_model, search_param)
    elif cov_model == "raw":
        pcd.covariances = o3d.utility.Matrix3dVector(global_attr[mask])
    else:
        pcd.normals = o3d.utility.Vector3dVector(global_attr[mask])
    return pcd, pts.shape[0]


def refine_pose_gicp(scan_pcd, map_pcd, init_x, init_y, init_yaw, init_z,
                     match_schedule, max_iterations, epsilon,
                     robust_kernel="none", kernel_scale=0.05):
    """Generalized ICP from a planar initial pose. Returns (x, y, yaw, fitness)
    with open3d's fitness (inlier_count / source point count), the same
    definition the point-to-plane pipelines feed the blend's lambda term.

    match_schedule is a coarse-to-fine list of correspondence distances, each
    stage run to max_iterations from the previous stage's pose. Why: the FFT
    peak is a 0.25 m grid cell, so the init can sit ~0.28 m off along the
    aisle, and at a 0.1 m window GICP has no along-aisle correspondences left
    to pull it back -- three dev scenarios (000019/27/36) slid by exactly
    their init offset. Point-to-plane happens to recover from the same inits;
    GICP needs the wide stage first. A single-element schedule is the plain
    call (byte-identical to gloc_pipeline_v2.py --icp-solver gicp)."""
    reg = o3d.pipelines.registration

    c, s_ = np.cos(init_yaw), np.sin(init_yaw)
    T_init = np.eye(4)
    T_init[0, 0], T_init[0, 1] = c, -s_
    T_init[1, 0], T_init[1, 1] = s_, c
    T_init[0, 3], T_init[1, 3], T_init[2, 3] = init_x, init_y, init_z

    # Note the residual GICP weights is Mahalanobis-scaled, not metres, so a
    # kernel scale tuned for point-to-plane (H9's GM 0.02) does not transfer.
    if robust_kernel == "none":
        est = reg.TransformationEstimationForGeneralizedICP(epsilon)
    else:
        loss = {"tukey": reg.TukeyLoss, "gm": reg.GMLoss,
                "huber": reg.HuberLoss, "cauchy": reg.CauchyLoss}[robust_kernel](k=kernel_scale)
        est = reg.TransformationEstimationForGeneralizedICP(epsilon, loss)

    T = T_init
    for max_correspondence_dist in match_schedule:
        result = reg.registration_generalized_icp(
            scan_pcd, map_pcd, max_correspondence_dist, T, est,
            reg.ICPConvergenceCriteria(max_iteration=max_iterations),
        )
        T = result.transformation
    return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness


# --------------------------------------------------------------------------
# Search: unchanged from tools/gloc_pipeline_v2.py
# --------------------------------------------------------------------------

def rasterize_slice(points: np.ndarray, origin_x: float, origin_y: float,
                     length: float, width: float, resolution: float,
                     z_lo: float, z_hi: float, floor_index: bool = True) -> np.ndarray:
    """Occupancy grid for one height band. floor_index=True uses np.floor()
    for the cell index (correct: -0.1 m and 0.1 m fall in different cells);
    floor_index=False truncates toward zero, matching the original bl_bbs
    baseline bit-for-bit (its bug: [-1, 1) all maps to cell 0)."""
    nx = max(1, int(np.ceil(length / resolution)))
    ny = max(1, int(np.ceil(width / resolution)))
    grid = np.zeros((nx, ny), dtype=np.float32)

    if points.shape[0] == 0:
        return grid

    mask = (points[:, 2] >= z_lo) & (points[:, 2] < z_hi)
    pts = points[mask]
    if pts.shape[0] == 0:
        return grid

    if floor_index:
        ix = np.floor((pts[:, 0] - origin_x) / resolution).astype(np.int64)
        iy = np.floor((pts[:, 1] - origin_y) / resolution).astype(np.int64)
    else:                       # legacy: truncation toward zero
        ix = ((pts[:, 0] - origin_x) / resolution).astype(np.int64)
        iy = ((pts[:, 1] - origin_y) / resolution).astype(np.int64)

    valid = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
    np.add.at(grid, (ix[valid], iy[valid]), 1.0)
    return np.minimum(grid, 1.0)


def precompute_map_fft(map_grid: np.ndarray, qnx: int, qny: int, fast_fft: bool = True):
    """The map's demeaned FFT, loop-invariant across yaw hypotheses -- computed
    once per band. Returns (map_f, map_shape)."""
    mnx, mny = map_grid.shape
    if fast_fft:
        demeaned = (map_grid.astype(np.float32) - map_grid.mean(dtype=np.float32))
        padded = (scipy.fft.next_fast_len(mnx + qnx), scipy.fft.next_fast_len(mny + qny))
        map_f = scipy.fft.rfft2(demeaned, s=padded)
    else:
        # legacy: byte-for-byte the original common/bev.py
        map_f = np.fft.fft2(map_grid - map_grid.mean(), s=(mnx + qnx, mny + qny))
    return map_f, (mnx, mny)


def correlate_translation_full_precomputed(query_grid: np.ndarray, map_f: np.ndarray,
                                            map_shape, fast_fft: bool = True):
    """correlate_translation_full against an already-transformed map."""
    mnx, mny = map_shape
    qnx, qny = query_grid.shape
    if fast_fft:
        padded = (scipy.fft.next_fast_len(mnx + qnx), scipy.fft.next_fast_len(mny + qny))
        query_f = scipy.fft.rfft2(query_grid[::-1, ::-1].astype(np.float32), s=padded)
        corr = scipy.fft.irfft2(map_f * query_f, s=padded)
    else:
        # legacy: byte-for-byte the original common/bev.py
        query_f = np.fft.fft2(query_grid[::-1, ::-1], s=(mnx + qnx, mny + qny))
        corr = np.fft.ifft2(map_f * query_f).real
    corr = corr[:mnx + qnx - 1, :mny + qny - 1]
    return corr, (qnx, qny)


def nms_peaks(grid, n, min_sep_cells):
    """The n highest cells of `grid` kept at least min_sep_cells apart
    (greedy non-max suppression)."""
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
                 query_half_extent_m, k, min_sep_cells, floor_index, fast_fft):
    """Sweep 120 headings; keep the grid from the heading whose combined.max()
    is highest, then take its top-k NMS peaks. Returns (peaks, best_yaw) with
    peaks as (i, j, fft_score)."""
    yaws = np.arange(0.0, 2 * np.pi, np.radians(YAW_STEP_DEG))
    best_score, best_yaw, best_combined = -np.inf, 0.0, None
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
        s = float(combined.max())
        if s > best_score:
            best_score, best_yaw, best_combined = s, float(yaw), combined.copy()

    peaks = [(i, j, float(best_combined[i, j])) for i, j in nms_peaks(best_combined, k, min_sep_cells)]
    return peaks, best_yaw


# --------------------------------------------------------------------------
# Per-scenario pipeline
# --------------------------------------------------------------------------

def run_scenario(scan, c):
    """Returns every candidate as a dict (local map frame, pre x_min/y_min
    shift), ranked by blended score, best first."""
    scan_bands = scan
    if c["band_z_shift"]:
        scan_bands = scan.copy()
        scan_bands[:, 2] += SENSOR_HEIGHT_M
    peaks, yaw = search_topk(scan_bands, c["map_ffts"], c["nx"], c["ny"], c["ref_px"],
                              c["slice_bands"], c["slice_weights"], c["query_half_extent_m"],
                              c["k"], c["min_sep_cells"], c["floor_index"], c["fast_fft"])
    peak0_score = peaks[0][2]

    # Voxel-downsample the scan for REFINEMENT ONLY; the search above already
    # rasterised the full scan, so the candidate set is unchanged. Fitness's
    # denominator changes with the voxel size (harmless at --lambda 0).
    if c["icp_voxel_m"] > 0.0:
        _pcd = o3d.geometry.PointCloud()
        _pcd.points = o3d.utility.Vector3dVector(scan.astype(np.float64))
        scan_icp = np.asarray(_pcd.voxel_down_sample(c["icp_voxel_m"]).points)
    else:
        scan_icp = scan
    scan_pcd = make_scan_pcd(scan_icp, c["gicp_cov"], c["search_param"])

    candidates = []
    for rank, (i, j, fft_score) in enumerate(peaks):
        gx, gy = i * RESOLUTION_M, j * RESOLUTION_M
        map_pcd, n_pts = crop_map_pcd(c["map_shifted"], gx, gy, c["crop_radius_m"],
                                      c["gicp_cov"], c["search_param"],
                                      c["map_cov"], c["map_attr"])
        if n_pts > MIN_CROP_POINTS:
            rx, ry, ryaw, fitness = refine_pose_gicp(
                scan_pcd, map_pcd, gx, gy, yaw, SENSOR_HEIGHT_M,
                c["match_schedule"], c["icp_iters"], c["gicp_epsilon"],
                c["robust_kernel"], c["kernel_scale"])
        else:
            # too little local geometry to refine against; keep the grid
            # pose and score it as an unmatched candidate
            rx, ry, ryaw, fitness = gx, gy, yaw, 0.0

        fft_pct = fft_score / peak0_score if peak0_score else 0.0
        candidates.append({
            "peak_rank": rank,
            "x": rx,
            "y": ry,
            "yaw": ryaw,
            "fft_score": fft_score,
            "fft_pct": fft_pct,
            "icp_fitness": fitness,
            "blended": fft_pct + c["lam"] * fitness,
        })

    candidates.sort(key=lambda cand: cand["blended"], reverse=True)
    return candidates


# --------------------------------------------------------------------------
# Parallel worker pool ("spawn", each worker loads the map itself -- see
# tools/gloc_pipeline_v2.py for why fork is unsafe after Open3D has run).
# --------------------------------------------------------------------------

_CTX = {}


def _init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                  query_half_extent_m, scenarios, opts):
    map_shifted = np.asarray(o3d.io.read_point_cloud(map_path).points) - np.array([x_min, y_min, 0.0])
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M, z_lo, z_hi,
                                  floor_index=opts["floor_index"])
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    map_ffts = [precompute_map_fft(g, qn, qn, fast_fft=opts["fast_fft"]) for g in map_grids]

    search_param = cov_search_param(opts["gicp_knn"], opts["gicp_cov_radius"])
    map_attr = None
    if opts["map_cov"] == "global":
        # one estimate over the whole map, sliced per candidate: every point's
        # neighbourhood is the real one, including at the crop edge
        full = o3d.geometry.PointCloud()
        full.points = o3d.utility.Vector3dVector(map_shifted.astype(np.float64))
        attach_cov_model(full, opts["gicp_cov"], search_param)
        map_attr = (np.asarray(full.covariances) if opts["gicp_cov"] == "raw"
                    else np.asarray(full.normals))

    _CTX.update(opts)
    _CTX.update(scenarios=scenarios, map_shifted=map_shifted, slice_bands=slice_bands,
                slice_weights=slice_weights, nx=nx, ny=ny, ref_px=ref_px, map_ffts=map_ffts,
                query_half_extent_m=query_half_extent_m,
                min_sep_cells=max(1, int(round(opts["nms_radius_m"] / RESOLUTION_M))),
                search_param=search_param, map_attr=map_attr)


def _run_one(scenario_id):
    t0 = time.time()
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(_CTX["scenarios"], scenario_id, "lidar.pcd")).points)
    candidates = run_scenario(scan, _CTX)
    return scenario_id, candidates, time.time() - t0


def main():
    ap = argparse.ArgumentParser(
        description="Global localization pipeline, GICP refinement: scan -> submission.")
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=8,
                     help="parallel scenario workers (0 = all cores, 1 = sequential)")
    ap.add_argument("--k", type=int, default=K_PEAKS,
                     help=f"peaks to consider and refine (default {K_PEAKS}, adopted H20/H28: "
                          "K=3 is +1 scenario over K=5 under damage and 40 %% cheaper; "
                          "K=1 throws the blend away)")
    ap.add_argument("--nms-radius-m", type=float, default=NMS_RADIUS_M,
                     help=f"minimum spacing between candidate peaks (default {NMS_RADIUS_M})")
    ap.add_argument("--lambda", dest="lam", type=float, default=LAMBDA,
                     help=f"weight on GICP fitness in the blend (default {LAMBDA}, adopted H19/H28: "
                          "byte-identical to 0 on clean dev, +5/-0 scenarios under damage). "
                          "0 = pure-FFT argmax; pass it only to reproduce a pre-H28 guard file")
    ap.add_argument("--crop-radius-m", type=float, default=CROP_RADIUS_M,
                     help=f"local map crop radius for refinement (default {CROP_RADIUS_M})")
    ap.add_argument("--match-dist-m", default=MATCH_SCHEDULE,
                     help="GICP max correspondence distance, or a comma-separated "
                          f"coarse-to-fine schedule (default {MATCH_SCHEDULE}): each stage "
                          "runs --icp-iters from the previous stage's pose. A single 0.1 "
                          "leaves GICP parked at the FFT-peak init on some scenarios (H25)")
    ap.add_argument("--icp-iters", type=int, default=ICP_ITERS,
                    help=f"GICP max iterations (default {ICP_ITERS})")
    ap.add_argument("--gicp-cov", choices=["raw", "plane"], default="raw",
                    help="covariance model: raw = empirical neighbourhood covariance "
                         "used as-is (v2's numerics, default); plane = normals only, "
                         "open3d builds diag(eps,1,1) plane covariances (Segal GICP)")
    ap.add_argument("--gicp-knn", type=int, default=GICP_KNN,
                    help=f"neighbours for the covariance/normal estimate (default {GICP_KNN})")
    ap.add_argument("--gicp-cov-radius", type=float, default=0.0,
                    help="if > 0, use a Hybrid search (radius, max_nn=--gicp-knn) "
                         "instead of pure KNN (default 0 = pure KNN)")
    ap.add_argument("--gicp-epsilon", type=float, default=GICP_EPSILON,
                    help=f"plane-model regularisation (default {GICP_EPSILON}). Live only "
                         "with --gicp-cov plane; with raw covariances open3d never "
                         "applies it (measured inert)")
    ap.add_argument("--map-cov", choices=["crop", "global"], default="crop",
                    help="estimate the map-side model on each crop (default, v2 "
                         "numerics) or once on the whole map and slice it per crop")
    ap.add_argument("--icp-voxel-m", type=float, default=0.0,
                    help="voxel size for downsampling the scan BEFORE refinement only; "
                         "the FFT search always uses the full scan. 0 = off (default)")
    ap.add_argument("--robust-kernel", choices=["none", "tukey", "gm", "huber", "cauchy"],
                    default="none", help="robust kernel inside the GICP estimator (default none)")
    ap.add_argument("--kernel-scale", type=float, default=0.05,
                    help="robust kernel scale k; GICP residuals are Mahalanobis-scaled, "
                         "so metres-tuned values do not transfer")
    ap.add_argument("--band-z-shift", action=argparse.BooleanOptionalAction, default=False,
                    help="shift the scan by +SENSOR_HEIGHT_M before height-band slicing "
                         "(default off, preserving byte-identity with earlier runs)")
    ap.add_argument("--bias-x-m", type=float, default=0.0,
                    help="constant offset subtracted from the output x, in metres "
                         "(H12 map-frame correction; default 0.0)")
    ap.add_argument("--bias-y-m", type=float, default=0.0, help="same for y (default 0.0)")
    ap.add_argument("--band-weights", default="new",
                     help="height-band weighting: 'new' = [1,2,2,1,1] (default), "
                          "'legacy' = [1,1,1,2,2], or 5 comma-separated numbers")
    ap.add_argument("--fast-fft", action=argparse.BooleanOptionalAction, default=True,
                     help="use the real-FFT fast correlation path (default on)")
    ap.add_argument("--floor-index", action=argparse.BooleanOptionalAction, default=True,
                     help="use floor() for BEV cell indexing (default on)")
    args = ap.parse_args()
    match_schedule = [float(v) for v in args.match_dist_m.split(",")]
    if not match_schedule or any(v <= 0 for v in match_schedule):
        ap.error("--match-dist-m needs one or more positive distances")

    map_pcd = o3d.io.read_point_cloud(args.map)
    map_points = np.asarray(map_pcd.points)
    x_min, x_max = map_points[:, 0].min(), map_points[:, 0].max()
    y_min, y_max = map_points[:, 1].min(), map_points[:, 1].max()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length, width = x_max - x_min, y_max - y_min

    slice_bands, _default_weights = build_slice_bands(z_min, z_max)
    if args.band_weights == "legacy":
        slice_weights = BAND_WEIGHTS_LEGACY
    elif args.band_weights == "new":
        slice_weights = BAND_WEIGHTS_NEW
    else:
        slice_weights = [float(v) for v in args.band_weights.split(",")]
        if len(slice_weights) != len(slice_bands):
            ap.error(f"--band-weights needs {len(slice_bands)} values, "
                      f"got {len(slice_weights)}")
    # cap the 70 m lidar range so small maps still leave room for the correlation search
    query_half_extent_m = min(75.0, min(length, width) / 2.5)

    scenario_ids = sorted(d for d in os.listdir(args.scenarios)
                           if os.path.isdir(os.path.join(args.scenarios, d)))
    workers = args.workers if args.workers > 0 else (os.cpu_count() or 1)
    workers = max(1, min(workers, len(scenario_ids)))

    opts = dict(k=args.k, nms_radius_m=args.nms_radius_m, lam=args.lam,
                crop_radius_m=args.crop_radius_m, match_schedule=match_schedule,
                icp_iters=args.icp_iters, gicp_cov=args.gicp_cov, gicp_knn=args.gicp_knn,
                gicp_cov_radius=args.gicp_cov_radius, gicp_epsilon=args.gicp_epsilon,
                map_cov=args.map_cov, icp_voxel_m=args.icp_voxel_m,
                robust_kernel=args.robust_kernel, kernel_scale=args.kernel_scale,
                band_z_shift=args.band_z_shift, floor_index=args.floor_index,
                fast_fft=args.fast_fft)
    init_args = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
                 query_half_extent_m, args.scenarios, opts)

    print(f"{len(scenario_ids)} scenarios, k={args.k}, nms={args.nms_radius_m} m, "
          f"lambda={args.lam}, band_weights={args.band_weights}, gicp_cov={args.gicp_cov}, "
          f"knn={args.gicp_knn}, eps={args.gicp_epsilon}, map_cov={args.map_cov}, "
          f"match={match_schedule}, "
          f"voxel={args.icp_voxel_m}, {workers} workers")

    t_start = time.time()
    if workers == 1:
        _init_worker(*init_args)
        results = [_run_one(sid) for sid in scenario_ids]
    else:
        # map() keeps results in scenario order, so the submission is
        # identical to the sequential one regardless of worker count
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(workers, initializer=_init_worker, initargs=init_args) as pool:
            results = pool.map(_run_one, scenario_ids)

    writer = SubmissionWriter(args.out)
    cpu_sec_total = 0.0
    n_overridden = 0
    for scenario_id, candidates, elapsed in results:
        cpu_sec_total += elapsed
        best = candidates[0]
        # constant map-frame correction: subtracted at output only, so it
        # cannot influence search, refinement, or candidate ranking
        T = pose_matrix_from_xy_yaw(best["x"] + x_min - args.bias_x_m,
                                     best["y"] + y_min - args.bias_y_m, best["yaw"],
                                     z=SENSOR_HEIGHT_M)
        writer.add(scenario_id, T, weight=1.0, k=0)
        overrode = best["peak_rank"] != 0
        n_overridden += overrode
        note = f"  <- OVERRODE fft argmax (peak {best['peak_rank']})" if overrode else ""
        print(f"{scenario_id}: pose=({best['x'] + x_min:.2f}, {best['y'] + y_min:.2f}, "
              f"yaw={np.degrees(best['yaw']):.1f}deg) fft_pct={best['fft_pct']:.4f} "
              f"icp_fitness={best['icp_fitness']:.3f} blended={best['blended']:.3f} "
              f"({elapsed:.1f}s){note}")

    writer.write()
    write_submission_meta(
        args.out + ".meta.json", method_name="gloc_pipeline_gicp",
        runtime_sec_total=time.time() - t_start,
        params={"k": args.k, "nms_radius_m": args.nms_radius_m, "lambda": args.lam,
                "crop_radius_m": args.crop_radius_m,
                "match_dist_m": match_schedule[-1], "match_schedule": match_schedule,
                "icp_iters": args.icp_iters, "icp_solver": "gicp",
                "gicp_cov": args.gicp_cov, "gicp_knn": args.gicp_knn,
                "gicp_cov_radius": args.gicp_cov_radius, "gicp_epsilon": args.gicp_epsilon,
                "map_cov": args.map_cov, "icp_voxel_m": args.icp_voxel_m,
                "robust_kernel": args.robust_kernel, "kernel_scale": args.kernel_scale,
                "band_z_shift": args.band_z_shift,
                "bias_x_m": args.bias_x_m, "bias_y_m": args.bias_y_m,
                "band_weights": args.band_weights, "slice_weights": slice_weights,
                "fast_fft": args.fast_fft, "floor_index": args.floor_index,
                "select": "fft_pct + lambda*icp_fitness",
                "resolution_m": RESOLUTION_M, "yaw_step_deg": YAW_STEP_DEG,
                "workers": workers, "cpu_sec_total": cpu_sec_total},
        n_scenarios=len(scenario_ids),
    )
    print(f"wrote {args.out} ({len(scenario_ids)} scenarios; "
          f"the blend overrode the FFT argmax in {n_overridden})")


if __name__ == "__main__":
    main()
