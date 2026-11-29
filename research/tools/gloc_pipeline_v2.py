#!/usr/bin/env python3
"""Self-contained global-localization pipeline, v2: scan -> submission.

v2 = tools/gloc_pipeline.py (the validated 99.9381 pipeline) plus the three
ideas from docs/slight_refinement.md that had never been tested here:

    --icp-solver gicp     generalized ICP with KNN(20) covariances
    --icp-voxel-m 0.12    voxel-downsample the scan for ICP only
    --band-weights 1,1,2,2,1   an arbitrary band-weight vector

tools/gloc_pipeline.py is deliberately left untouched; with all three of the
above at their defaults this file reproduces it byte-for-byte, which is the
acceptance test for every experiment run through it.

Combines the fixes from docs/GLoc-Report-10-9-26.docx (floor()-based BEV
rasterization instead of truncation-toward-zero, a faster real-FFT
correlation path, and re-weighted height bands that favour the mid-height
rack/HVAC bands over floor/ceiling) with the existing top-K / ICP / blended
peak-selection method (see tools/bbs_blend.py, read for structure only --
this file imports nothing from it).

Two "legacy" flags reproduce the exact numerics of the original bl_bbs
baseline (baselines/bl_bbs/run.py + baselines/common/bev.py) bit-for-bit,
which is the acceptance test for this file:

    python tools/gloc_pipeline_v2.py --scenarios scenarios/dev/A \\
        --map map/prior_map.pcd --out /tmp/rung0.txt --workers 8 \\
        --no-fast-fft --no-floor-index --crop-radius-m 5 --match-dist-m 0.3 \\
        --band-weights legacy --lambda 0 --k 1
    diff /tmp/rung0.txt out/sub_bbs.txt && echo "RUNG 0 BYTE-IDENTICAL"

The default flags (fast FFT on, floor-indexed rasterization on, new band
weights, k=5 blended peak selection) are the improved pipeline:

    python tools/gloc_pipeline_v2.py --scenarios scenarios/dev/A \\
        --map map/prior_map.pcd --out submission.txt

Only imports from the stdlib, numpy, scipy, open3d, and baselines/common/*
-- see the module docstring constraints in the task this file was written
against; nothing else in tools/ is touched.
"""

import argparse
import multiprocessing
import os
import sys
import time

import numpy as np
import scipy.fft
import open3d as o3d
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "baselines"))

from common.bev import build_slice_bands, rotate_points_2d, reference_point_scores  # noqa: E402
from common.icp import crop_map_near  # noqa: E402   (refine_pose is local, see below)
from common.submission_writer import (  # noqa: E402
    SubmissionWriter, write_submission_meta, pose_matrix_from_xy_yaw,
)

RESOLUTION_M = 0.25
YAW_STEP_DEG = 3.0
SENSOR_HEIGHT_M = 1.0      # fixed rig height (docs/SENSORS.md); ICP's initial Z
MIN_CROP_POINTS = 100      # below this refine_pose has nothing to fit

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
CROP_RADIUS_M = 10.0
MATCH_DIST_M = 0.15
NORMAL_RADIUS_M = 0.5      # MEASURED INERT on this map: with max_nn=30 the
NORMAL_MAX_NN = 30         # effective neighbourhood is ~0.24 m, so max_nn is
ICP_ITERS = 30             # the parameter that actually controls normal quality
NORMAL_SPACE_BINS = 8      # quantisation bins/axis for refine_pose_custom's
                           # "normal-space" rarity-weighting histogram


def refine_pose(scan_local, map_points, init_x, init_y, init_yaw, init_z=0.0,
                 max_correspondence_dist=0.3, max_iterations=30,
                 normal_radius=NORMAL_RADIUS_M, normal_max_nn=NORMAL_MAX_NN,
                 robust_kernel="none", kernel_scale=0.05, gicp=False):
    """Local copy of baselines/common/icp.py:refine_pose, identical except that
    the normal-estimation parameters are exposed instead of hard-coded at
    (radius=0.5, max_nn=30). Point-to-plane ICP minimises scan-point-to-PLANE
    distance, so those two decide the planes being fitted and therefore where
    ICP converges -- they are cost parameters, not optimiser parameters.

    baselines/ is left untouched; this is the same approach already used for the
    rasterise and FFT functions above."""
    reg = o3d.pipelines.registration

    scan_pcd = o3d.geometry.PointCloud()
    scan_pcd.points = o3d.utility.Vector3dVector(scan_local.astype(np.float64))

    map_pcd = o3d.geometry.PointCloud()
    map_pcd.points = o3d.utility.Vector3dVector(map_points.astype(np.float64))

    if gicp:
        # Generalized ICP: plane-to-plane. Each point carries a local covariance
        # (KNN(20), per docs/slight_refinement.md) instead of a single normal, so
        # the cost knows how anisotropic the surface around each point is rather
        # than assuming a locally perfect plane. Normals are not used at all,
        # which is why --normal-radius / --normal-max-nn are inert under GICP.
        knn = o3d.geometry.KDTreeSearchParamKNN(20)
        scan_pcd.estimate_covariances(search_param=knn)
        map_pcd.estimate_covariances(search_param=knn)
    else:
        map_pcd.estimate_normals(search_param=o3d.geometry.KDTreeSearchParamHybrid(
            radius=normal_radius, max_nn=normal_max_nn))

    c, s_ = np.cos(init_yaw), np.sin(init_yaw)
    T_init = np.eye(4)
    T_init[0, 0], T_init[0, 1] = c, -s_
    T_init[1, 0], T_init[1, 1] = s_, c
    T_init[0, 3], T_init[1, 3], T_init[2, 3] = init_x, init_y, init_z

    if gicp:
        result = reg.registration_generalized_icp(
            scan_pcd, map_pcd, max_correspondence_dist, T_init,
            reg.TransformationEstimationForGeneralizedICP(),
            reg.ICPConvergenceCriteria(max_iteration=max_iterations),
        )
        T = result.transformation
        return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness

    # Test 2: a robust kernel replaces the hard in/out correspondence cutoff with
    # a graded downweight. Motivated by the measured CLIFF below match 0.1 --
    # the signature of a hard threshold discarding still-useful points.
    if robust_kernel == "none":
        est = reg.TransformationEstimationPointToPlane()
    else:
        loss = {"tukey": reg.TukeyLoss, "gm": reg.GMLoss,
                "huber": reg.HuberLoss, "cauchy": reg.CauchyLoss}[robust_kernel](k=kernel_scale)
        est = reg.TransformationEstimationPointToPlane(loss)

    result = reg.registration_icp(
        scan_pcd, map_pcd, max_correspondence_dist, T_init, est,
        reg.ICPConvergenceCriteria(max_iteration=max_iterations),
    )
    T = result.transformation
    return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness

# build_slice_bands(z_min, z_max) returns 5 bands and, as a side effect of
# its own default, the legacy weighting below -- we always override its
# returned weights with one of these two, chosen by --band-weights, rather
# than editing common/bev.py.
BAND_WEIGHTS_NEW = [1.0, 2.0, 2.0, 1.0, 1.0]
BAND_WEIGHTS_LEGACY = [1.0, 1.0, 1.0, 2.0, 2.0]   # what build_slice_bands returns


def refine_pose_custom(scan_local, map_points, init_x, init_y, init_yaw, init_z=0.0,
                        max_correspondence_dist=0.1, max_iterations=30,
                        normal_radius=NORMAL_RADIUS_M, normal_max_nn=NORMAL_MAX_NN,
                        dof=6, weight_mode="none", bands=None, objective="p2plane",
                        robust="none", robust_k=0.02):
    """Explicit linearised (Gauss-Newton) weighted point-to-plane ICP, written
    out by hand instead of going through open3d's registration_icp because
    that call has no per-correspondence weighting hook -- weighting the
    normal equations directly is the only way to try "normal-space" and
    "band" weighting below. Same (x, y, yaw, fitness) return signature as
    refine_pose, and the same fitness definition (inlier_count / source point
    count), since the blend's lambda term consumes whichever solver ran
    without caring which one it was.

    dof=6 solves the full SE(3) update each iteration; dof=3 constrains the
    solve (and the pose, every iteration) to yaw + planar (x, y), which is
    the physically correct model for a ground vehicle and removes 3 degrees
    of freedom the sensor geometry cannot actually observe well."""
    map_pts = map_points.astype(np.float64)
    scan_pts = scan_local.astype(np.float64)

    map_pcd = o3d.geometry.PointCloud()
    map_pcd.points = o3d.utility.Vector3dVector(map_pts)
    map_pcd.estimate_normals(search_param=o3d.geometry.KDTreeSearchParamHybrid(
        radius=normal_radius, max_nn=normal_max_nn))
    N = np.asarray(map_pcd.normals)

    tree = cKDTree(map_pts)

    # Symmetric ICP (Rusinkiewicz 2019) needs a normal on the SCAN side too.
    # Point-to-plane is asymmetric -- it penalises motion along the map's
    # surface normal only -- and that asymmetry is a systematic bias, not
    # noise, which is exactly what the measured residual looks like (six ICP
    # variants agree to within 0.13 mm of each other, so averaging them buys
    # nothing). Estimated once in the sensor frame; rotated with the pose.
    if objective == "symmetric":
        scan_pcd = o3d.geometry.PointCloud()
        scan_pcd.points = o3d.utility.Vector3dVector(scan_pts)
        scan_pcd.estimate_normals(search_param=o3d.geometry.KDTreeSearchParamHybrid(
            radius=normal_radius, max_nn=normal_max_nn))
        N_scan = np.asarray(scan_pcd.normals)
    elif objective != "p2plane":
        raise ValueError(f"unknown objective {objective!r}")

    c, s_ = np.cos(init_yaw), np.sin(init_yaw)
    T = np.eye(4)
    T[0, 0], T[0, 1] = c, -s_
    T[1, 0], T[1, 1] = s_, c
    T[0, 3], T[1, 3], T[2, 3] = init_x, init_y, init_z

    # band edges must be the ones the FFT search used, which are derived from
    # the FULL map's z range -- deriving them here from the 25 m crop would
    # give every candidate its own band edges and silently decouple this
    # weighting from BAND_WEIGHTS_NEW
    if weight_mode == "band" and bands is None:
        raise ValueError("weight_mode='band' requires the search's slice_bands")

    m = np.zeros(len(scan_pts), dtype=bool)
    for _ in range(max_iterations):
        P = (T[:3, :3] @ scan_pts.T).T + T[:3, 3]
        d, idx = tree.query(P, k=1, workers=-1)
        m = d < max_correspondence_dist
        if m.sum() < 10:
            break

        p = P[m]
        q = map_pts[idx[m]]
        n = N[idx[m]]
        if objective == "symmetric":
            # n_sum = n_scan + n_map, with the scan normal sign-aligned to the
            # map's (normals are sign-ambiguous). The linearised residual and
            # Jacobian are the point-to-plane ones with n replaced by n_sum
            # and the moment arm taken about the midpoint (p + q), which is
            # what makes the objective symmetric in the two clouds.
            n_s = (T[:3, :3] @ N_scan[m].T).T
            n_s = np.where((np.sum(n_s * n, axis=1) < 0)[:, None], -n_s, n_s)
            n_eff = n_s + n
            # solve in a frame centred on the correspondences: the moment arm
            # (p + q) is ~2x a world coordinate (~130 m here), so leaving it
            # uncentred makes the rotation block of the normal equations
            # enormously worse conditioned than the translation block
            centre = q.mean(axis=0)
            arm = (p - centre) + (q - centre)
        else:
            centre = None
            n_eff = n
            arm = p
        r = np.sum((p - q) * n_eff, axis=1)

        if weight_mode == "none":
            w = np.ones(len(p))
        elif weight_mode == "normal-space":
            # Rarity weighting: a correspondence whose map normal points in a
            # sparsely-represented direction gets influence proportional to
            # how little redundant information that direction has, instead
            # of being outvoted by a big flat wall's thousands of co-planar
            # points. Normals are sign-ambiguous, so bin on the absolute
            # value; np.unique's inverse index maps each point back to its
            # bin's count in one pass.
            key = np.floor(np.abs(n) * NORMAL_SPACE_BINS).astype(np.int64)
            base = NORMAL_SPACE_BINS + 1
            flat_key = (key[:, 0] * base + key[:, 1]) * base + key[:, 2]
            _, inverse, counts = np.unique(flat_key, return_inverse=True, return_counts=True)
            w = 1.0 / counts[inverse]
            w = w / w.mean()
        elif weight_mode == "band":
            # Height-band weighting: make ICP's own cost agree with the FFT
            # search about which height range (rack/HVAC, BAND_WEIGHTS_NEW)
            # is most informative, using the SCAN point's world-frame z since
            # that's the geometry actually being fit. Points outside every
            # band (above the top / below the bottom) keep the default 1.0.
            w = np.ones(len(p))
            for (z_lo, z_hi), bw in zip(bands, BAND_WEIGHTS_NEW):
                w[(p[:, 2] >= z_lo) & (p[:, 2] < z_hi)] = bw
        else:
            raise ValueError(f"unknown weight_mode {weight_mode!r}")

        # IRLS robust weight, multiplied into whatever the weight mode gave.
        # Formulas match open3d's GMLoss/TukeyLoss exactly, so p2plane + gm
        # here is comparable with --robust-kernel gm on the open3d path.
        if robust == "gm":
            w = w * (robust_k / (robust_k + r * r) ** 2)
        elif robust == "tukey":
            u = np.clip(r / robust_k, -1.0, 1.0)
            w = w * (1.0 - u * u) ** 2
        elif robust != "none":
            raise ValueError(f"unknown robust {robust!r}")

        # point-to-plane Jacobian row: [ (p x n), n ] -- rotation part first,
        # translation part second, for a left-multiplied (world-frame) update
        J = np.concatenate([np.cross(arm, n_eff), n_eff], axis=1)
        Jc = J[:, [2, 3, 4]] if dof == 3 else J

        A = Jc.T @ (w[:, None] * Jc)
        b = -Jc.T @ (w * r)
        # tiny Levenberg damping: guards the solve near-singular geometry
        # (e.g. a corridor with almost no wall facing one direction)
        A = A + 1e-9 * np.eye(A.shape[0]) * np.trace(A) / A.shape[0]
        try:
            xi_c = np.linalg.solve(A, b)
        except np.linalg.LinAlgError:
            break

        xi = np.zeros(6)
        if dof == 3:
            xi[[2, 3, 4]] = xi_c
        else:
            xi = xi_c

        T_delta = np.eye(4)
        if objective == "symmetric":
            # the symmetric residual rotates the SOURCE by +a and the TARGET by
            # -a, so the relative rotation is twice a, and a is a tangent of the
            # half angle rather than the angle itself (Rusinkiewicz 2019)
            a = xi[:3]
            na = np.linalg.norm(a)
            rotvec = (a / na) * (2.0 * np.arctan(na)) if na > 1e-12 else a
            R_delta = Rotation.from_rotvec(rotvec).as_matrix()
            T_delta[:3, :3] = R_delta
            # the solve happened in the centred frame: x -> R(x - c) + c + t
            T_delta[:3, 3] = centre + xi[3:] - R_delta @ centre
        else:
            T_delta[:3, :3] = Rotation.from_rotvec(xi[:3]).as_matrix()
            T_delta[:3, 3] = xi[3:]
        T = T_delta @ T

        if dof == 3:
            # re-project onto the planar/yaw manifold every iteration so the
            # NEXT iteration's correspondences already come from a pose the
            # vehicle could actually be at, rather than drifting in the
            # unconstrained directions between projections
            T[2, 3] = init_z
            yaw = np.arctan2(T[1, 0], T[0, 0])
            cy, sy = np.cos(yaw), np.sin(yaw)
            T[:3, :3] = np.array([[cy, -sy, 0.0], [sy, cy, 0.0], [0.0, 0.0, 1.0]])

        if np.linalg.norm(xi[3:]) < 1e-7 and np.linalg.norm(xi[:3]) < 1e-8:
            break

    P = (T[:3, :3] @ scan_pts.T).T + T[:3, 3]
    d, idx = tree.query(P, k=1, workers=-1)
    m = d < max_correspondence_dist
    fitness = float(m.sum()) / len(scan_pts)

    return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), fitness


# --------------------------------------------------------------------------
# Local reimplementations of common/bev.py's rasterize_slice and FFT
# correlation, each with a legacy/fast toggle. Everything else (band edges,
# point rotation, and re-indexing a correlation surface by reference point)
# is imported unmodified from common.bev.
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
    """The map's demeaned FFT, loop-invariant across yaw hypotheses (see
    common.bev.precompute_map_fft) -- computed once per band, not once per
    (yaw, band). Returns (map_f, map_shape) for correlate_translation_full_precomputed;
    map_shape (not the padded FFT shape) is what the per-yaw fast path needs
    to recompute its own padding, so the return signature stays the same
    shape as the legacy path's."""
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
    """correlate_translation_full against an already-transformed map. The
    fast path uses real FFTs (both inputs are real, so the full complex
    transform the legacy path uses does double work) over scipy.fft's
    next_fast_len-padded shape, recomputed here from map_shape and the
    query's own shape -- not threaded through as an extra return value,
    since it is cheap to recompute and only needed inside this function
    and irfft2's `s=`."""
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
    (greedy non-max suppression), same idiom as tools/bbs_blend.py: iterate
    cells in descending score, keep a cell only if it's far enough from
    every already-kept one, stop at n."""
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


# --------------------------------------------------------------------------
# Per-scenario pipeline
# --------------------------------------------------------------------------

def search_topk(scan, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                 query_half_extent_m, k, min_sep_cells, floor_index, fast_fft):
    """Sweep 120 headings; for each, rasterize the rotated scan per band and
    correlate against the precomputed per-band map FFTs, accumulating
    combined += weight * reference_point_scores(...). Keep the grid from the
    heading whose combined.max() is highest, then take its top-k NMS peaks.
    Returns (peaks, best_yaw) with peaks as (i, j, fft_score)."""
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


def run_scenario(scan, map_shifted, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                  query_half_extent_m, k, min_sep_cells, lam, crop_radius_m, match_dist_m,
                  normal_radius, normal_max_nn, icp_iters, robust_kernel, kernel_scale,
                  floor_index, fast_fft, icp_solver, icp_dof, icp_weights, icp_objective,
                  icp_robust, icp_robust_k, icp_voxel_m, band_z_shift):
    """Returns every candidate as a dict (local map frame, pre x_min/y_min
    shift), ranked by blended score, best first: {peak_rank, x, y, yaw,
    fft_score, fft_pct, icp_fitness, blended}. The caller currently submits
    only candidates[0]; returning the full ranked list is deliberate --
    emitting several weighted hypotheses later is then a change to the
    output step alone."""
    # z-frame band alignment (ported from rohit-vr, their change 3). The scan is
    # in the SENSOR frame (origin SENSOR_HEIGHT_M above the floor) but the height
    # bands come from the MAP's z-extent (floor ~ 0), so slicing the unshifted
    # scan puts every band boundary 1 m too low. bl_ga shifts; bl_bbs never did.
    # Our [1,2,2,1,1] band weights were compensating for exactly this (H24).
    # Only the band match is shifted; ICP still gets the sensor-frame scan with
    # init_z=SENSOR_HEIGHT_M. Default off so every byte-identity guard holds.
    scan_bands = scan
    if band_z_shift:
        scan_bands = scan.copy()
        scan_bands[:, 2] += SENSOR_HEIGHT_M
    peaks, yaw = search_topk(scan_bands, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                              query_half_extent_m, k, min_sep_cells, floor_index, fast_fft)
    peak0_score = peaks[0][2]

    # Voxel-downsample the scan for REFINEMENT ONLY (docs/slight_refinement.md).
    # The search above still rasterises the full scan, so the candidate set is
    # unchanged. Done once per scenario rather than once per candidate.
    # Caveat for the log: ICP fitness is inlier_count / source_count, so its
    # denominator changes with the voxel size and fitness is not comparable
    # across settings -- harmless at --lambda 0, which ignores fitness.
    if icp_voxel_m > 0.0:
        _pcd = o3d.geometry.PointCloud()
        _pcd.points = o3d.utility.Vector3dVector(scan.astype(np.float64))
        scan_icp = np.asarray(_pcd.voxel_down_sample(icp_voxel_m).points)
    else:
        scan_icp = scan

    candidates = []
    for rank, (i, j, fft_score) in enumerate(peaks):
        gx, gy = i * RESOLUTION_M, j * RESOLUTION_M
        local_map = crop_map_near(map_shifted, gx, gy, crop_radius_m)
        if local_map.shape[0] > MIN_CROP_POINTS:
            if icp_solver in ("open3d", "gicp"):
                rx, ry, ryaw, fitness = refine_pose(scan_icp, local_map, gx, gy, yaw,
                                                     init_z=SENSOR_HEIGHT_M,
                                                     max_correspondence_dist=match_dist_m,
                                                     max_iterations=icp_iters,
                                                     normal_radius=normal_radius,
                                                     normal_max_nn=normal_max_nn,
                                                     robust_kernel=robust_kernel,
                                                     kernel_scale=kernel_scale,
                                                     gicp=(icp_solver == "gicp"))
            else:
                rx, ry, ryaw, fitness = refine_pose_custom(scan_icp, local_map, gx, gy, yaw,
                                                            init_z=SENSOR_HEIGHT_M,
                                                            max_correspondence_dist=match_dist_m,
                                                            max_iterations=icp_iters,
                                                            normal_radius=normal_radius,
                                                            normal_max_nn=normal_max_nn,
                                                            dof=icp_dof,
                                                            weight_mode=icp_weights,
                                                            bands=slice_bands,
                                                            objective=icp_objective,
                                                            robust=icp_robust,
                                                            robust_k=icp_robust_k)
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
            "blended": fft_pct + lam * fitness,
        })

    candidates.sort(key=lambda c: c["blended"], reverse=True)
    return candidates


# --------------------------------------------------------------------------
# Parallel worker pool. Scenarios are independent and numpy's/scipy's FFT is
# single-threaded, so a sequential run leaves every core but one idle.
# Workers start via "spawn" and load the map themselves rather than
# inheriting it through fork: the parent has already used Open3D by then,
# and forking a process with live thread pools gives the child locks whose
# owning threads do not exist in it -- confirmed in baselines/bl_bbs/run.py,
# where every fork worker completed its scenario then hung forever at pool
# teardown. Re-reading the map costs a few seconds per worker and cannot
# deadlock. Same shape as generate_dataset._init_worker in the datagen
# package.
# --------------------------------------------------------------------------

_CTX = {}


def _init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                  query_half_extent_m, scenarios, k, nms_radius_m, lam, crop_radius_m,
                  match_dist_m, floor_index, fast_fft, normal_radius, normal_max_nn,
                  icp_iters, robust_kernel, kernel_scale, icp_solver, icp_dof, icp_weights,
                  icp_objective, icp_robust, icp_robust_k, icp_voxel_m, band_z_shift):
    map_shifted = np.asarray(o3d.io.read_point_cloud(map_path).points) - np.array([x_min, y_min, 0.0])
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M, z_lo, z_hi,
                                  floor_index=floor_index)
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    map_ffts = [precompute_map_fft(g, qn, qn, fast_fft=fast_fft) for g in map_grids]
    _CTX.update(scenarios=scenarios, map_shifted=map_shifted, x_min=x_min, y_min=y_min,
                slice_bands=slice_bands, slice_weights=slice_weights, nx=nx, ny=ny,
                ref_px=ref_px, map_ffts=map_ffts, query_half_extent_m=query_half_extent_m,
                k=k, min_sep_cells=max(1, int(round(nms_radius_m / RESOLUTION_M))), lam=lam,
                crop_radius_m=crop_radius_m, match_dist_m=match_dist_m,
                normal_radius=normal_radius, normal_max_nn=normal_max_nn, icp_iters=icp_iters,
                robust_kernel=robust_kernel, kernel_scale=kernel_scale,
                floor_index=floor_index, fast_fft=fast_fft,
                icp_solver=icp_solver, icp_dof=icp_dof, icp_weights=icp_weights,
                icp_objective=icp_objective, icp_robust=icp_robust,
                icp_robust_k=icp_robust_k, icp_voxel_m=icp_voxel_m,
                band_z_shift=band_z_shift)


def _run_one(scenario_id):
    c = _CTX
    t0 = time.time()
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(c["scenarios"], scenario_id, "lidar.pcd")).points)
    candidates = run_scenario(scan, c["map_shifted"], c["map_ffts"], c["nx"], c["ny"],
                               c["ref_px"], c["slice_bands"], c["slice_weights"],
                               c["query_half_extent_m"], c["k"], c["min_sep_cells"],
                               c["lam"], c["crop_radius_m"], c["match_dist_m"],
                               c["normal_radius"], c["normal_max_nn"], c["icp_iters"],
                               c["robust_kernel"], c["kernel_scale"],
                               c["floor_index"], c["fast_fft"],
                               c["icp_solver"], c["icp_dof"], c["icp_weights"],
                               c["icp_objective"], c["icp_robust"], c["icp_robust_k"],
                               c["icp_voxel_m"], c["band_z_shift"])
    return scenario_id, candidates, time.time() - t0


def main():
    ap = argparse.ArgumentParser(
        description="Global localization pipeline: scan -> submission "
                    "(fixed rasterization/FFT + blended top-K ICP selection, "
                    "with a legacy mode bit-exact to the original bl_bbs baseline).")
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
                     help=f"weight on ICP fitness in the blend (default {LAMBDA}, adopted H19/H28: "
                          "byte-identical to 0 on clean dev, +5/-0 scenarios under damage). "
                          "0 = pure-FFT argmax; pass it only to reproduce a pre-H28 guard file")
    ap.add_argument("--crop-radius-m", type=float, default=CROP_RADIUS_M,
                     help=f"local map crop radius for ICP (default {CROP_RADIUS_M})")
    ap.add_argument("--normal-radius", type=float, default=NORMAL_RADIUS_M,
                    help=f"normal-estimation search radius (default {NORMAL_RADIUS_M}). "
                         "MEASURED INERT on this map: max_nn binds first")
    ap.add_argument("--normal-max-nn", type=int, default=NORMAL_MAX_NN,
                    help=f"max neighbours for normal estimation (default {NORMAL_MAX_NN}); "
                         "this is the parameter that actually sets neighbourhood size "
                         "(~0.24 m at 30)")
    ap.add_argument("--icp-iters", type=int, default=ICP_ITERS,
                    help=f"ICP max iterations (default {ICP_ITERS})")
    ap.add_argument("--robust-kernel", choices=["none","tukey","gm","huber","cauchy"],
                    default="none", help="Test 2: graded downweight instead of a hard cutoff")
    ap.add_argument("--kernel-scale", type=float, default=0.05,
                    help="robust kernel scale k (metres)")
    ap.add_argument("--icp-solver", choices=["open3d", "custom", "gicp"], default="open3d",
                    help="ICP implementation: open3d's registration_icp (default, "
                         "unchanged numerics) or the hand-written weighted "
                         "point-to-plane solver (refine_pose_custom) below), or "
                         "gicp = generalized ICP with KNN(20) covariances "
                         "(docs/slight_refinement.md); gicp ignores --robust-kernel "
                         "and the normal parameters")
    ap.add_argument("--band-z-shift", action=argparse.BooleanOptionalAction, default=False,
                    help="shift the scan by +SENSOR_HEIGHT_M before height-band slicing so "
                         "the sensor-frame scan is banded in the map frame (the stock bl_bbs "
                         "bug; bl_ga already does this). Correct setting is ON; default off "
                         "only to preserve byte-identity with earlier runs")
    ap.add_argument("--icp-voxel-m", type=float, default=0.0,
                    help="voxel size for downsampling the scan BEFORE refinement only; "
                         "the FFT search always uses the full scan. 0 = off (default); "
                         "docs/slight_refinement.md uses 0.12")
    ap.add_argument("--icp-dof", type=int, choices=[6, 3], default=6,
                    help="--icp-solver custom only: 6 = full SE(3) update per "
                         "iteration, 3 = constrain to yaw + planar (x, y) (default 6)")
    ap.add_argument("--icp-weights", choices=["none", "normal-space", "band"], default="none",
                    help="--icp-solver custom only: per-correspondence weighting in "
                         "the normal equations (default none)")
    ap.add_argument("--icp-objective", choices=["p2plane", "symmetric"], default="p2plane",
                    help="--icp-solver custom only: symmetric ICP uses the sum of the "
                         "scan and map normals, removing point-to-plane's source/target "
                         "asymmetry (a systematic bias, not noise) (default p2plane)")
    ap.add_argument("--icp-robust", choices=["none", "gm", "tukey"], default="none",
                    help="--icp-solver custom only: IRLS robust weight multiplied into "
                         "the correspondence weights (default none)")
    ap.add_argument("--icp-robust-k", type=float, default=0.02,
                    help="scale for --icp-robust (default 0.02, the measured optimum)")
    ap.add_argument("--bias-x-m", type=float, default=0.0,
                    help="constant offset subtracted from the output x, in metres. "
                         "Every refinement variant tested lands ~+2.7 mm in world x on "
                         "all 40 dev scenarios (sign consistent 40/40), i.e. the map "
                         "frame is offset from the ground-truth frame. 0.002659 removes "
                         "it; default 0.0 leaves the output uncorrected")
    ap.add_argument("--bias-y-m", type=float, default=0.0,
                    help="same for y; no significant y bias was measured (default 0.0)")
    ap.add_argument("--match-dist-m", type=float, default=MATCH_DIST_M,
                     help=f"ICP max correspondence distance (default {MATCH_DIST_M})")
    ap.add_argument("--band-weights", default="new",
                     help="height-band weighting: 'new' = [1,2,2,1,1] (default), "
                          "'legacy' = [1,1,1,2,2] (what build_slice_bands returns), "
                          "or 5 comma-separated numbers, e.g. 1,1,2,2,1")
    ap.add_argument("--fast-fft", action=argparse.BooleanOptionalAction, default=True,
                     help="use the real-FFT fast correlation path (default on)")
    ap.add_argument("--floor-index", action=argparse.BooleanOptionalAction, default=True,
                     help="use floor() for BEV cell indexing instead of legacy "
                          "truncation-toward-zero (default on)")
    args = ap.parse_args()

    map_pcd = o3d.io.read_point_cloud(args.map)
    map_points = np.asarray(map_pcd.points)
    x_min, x_max = map_points[:, 0].min(), map_points[:, 0].max()
    y_min, y_max = map_points[:, 1].min(), map_points[:, 1].max()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length, width = x_max - x_min, y_max - y_min
    # match_scan_to_map assumes map origin (0, 0); shift points so the map's min corner sits there
    map_points = map_points - np.array([x_min, y_min, 0.0])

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
    init_args = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
                 query_half_extent_m, args.scenarios, args.k, args.nms_radius_m, args.lam,
                 args.crop_radius_m, args.match_dist_m, args.floor_index, args.fast_fft,
                 args.normal_radius, args.normal_max_nn, args.icp_iters,
                 args.robust_kernel, args.kernel_scale,
                 args.icp_solver, args.icp_dof, args.icp_weights, args.icp_objective,
                 args.icp_robust, args.icp_robust_k, args.icp_voxel_m, args.band_z_shift)

    print(f"{len(scenario_ids)} scenarios, k={args.k}, nms={args.nms_radius_m} m, "
          f"lambda={args.lam}, band_weights={args.band_weights}, fast_fft={args.fast_fft}, "
          f"floor_index={args.floor_index}, {workers} workers")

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
        # constant map-frame correction (see --bias-x-m): subtracted at output
        # only, so it cannot influence search, refinement, or candidate ranking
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
        args.out + ".meta.json", method_name="gloc_pipeline",
        runtime_sec_total=time.time() - t_start,
        params={"k": args.k, "nms_radius_m": args.nms_radius_m, "lambda": args.lam,
                "crop_radius_m": args.crop_radius_m, "match_dist_m": args.match_dist_m,
                "normal_radius": args.normal_radius, "normal_max_nn": args.normal_max_nn,
                "icp_iters": args.icp_iters, "robust_kernel": args.robust_kernel,
                "kernel_scale": args.kernel_scale,
                "icp_solver": args.icp_solver, "icp_dof": args.icp_dof,
                "icp_weights": args.icp_weights,
                "icp_objective": args.icp_objective,
                "icp_robust": args.icp_robust,
                "icp_robust_k": args.icp_robust_k,
                "icp_voxel_m": args.icp_voxel_m,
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
