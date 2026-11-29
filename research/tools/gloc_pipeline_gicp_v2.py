#!/usr/bin/env python3
"""Self-contained global-localization pipeline, GICP edition v2: scan -> submission.

SUBMISSION CONTRACT (anonymous evaluation set -- READ FIRST)
-----------------------------------------------------------
This is the PRIMARY submission. The pipeline is fully map-agnostic: the map
and the scenarios are passed as arguments; nothing in the code references the
dev map or the dev scenarios by path. The company replaces the map file with
the anonymous test map, runs the code, and generates the submission CSV
(teams do not submit a CSV). The exact command:

    python tools/gloc_pipeline_gicp_v2.py \
        --scenarios <TEST_SCENARIOS>/A \
        --map <TEST_MAP>.pcd \
        --out <SUBMISSION>.csv \
        --workers 8 \
        --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.3,0.1 \
        --gicp-cov raw --gicp-knn 10 --map-cov global \
        --cov-cache out/cov_cache --lazy-k --batch-bands \
        --band-z-shift --band-weights legacy --bias-x-m 0

NOTE: --coarse-to-fine is deliberately NOT used. The coarse search pass
loses weak peaks on degraded / alias-dense scans (measured: -1.4 to -4.7
points on the aliasing-HELL set, -8.96 points on the structure-starved set;
reports/ALIAS_HELL_REPORT.md). The full 0.25 m search is ~1.5x slower and
strictly more accurate in the eval regime.

Contract:
  * Map: a .pcd point cloud in the map frame (metres). Replaced by the
    company; nothing else changes. No dev-specific paths anywhere.
  * Scenarios: a directory of per-scenario subdirectories, each containing
    lidar.pcd (sensor-frame returns) and calib.json (extrinsics). The
    pipeline reads only these two files per scenario.
  * Output: a 14-token CSV, one line per scenario:
    <scenario_id> <k> <weight> <12 pose values, row-major 3x4 T_map_base>.
  * Sensor model: fixed rig height z = 1.0 m (SENSOR_HEIGHT_M), dev sensor
    geometry; --z-source fixed is the validated default.
  * Map-size adaptation: --extent-cap min (default) caps the query crop at
    min(L,W)/2.5 -- 39 m on the dev map, 16 m on a 1000x40 m corridor, 2 m
    on a 5x5 m room. Corridor-scale maps are the company's real deployment
    regime (periodic structure along the axis -- the alias family this
    pipeline was built to win; see reports/GREAT_TEST_REPORT.md).

gicp_v2 = tools/gloc_pipeline_gicp.py (the H25 dev best) plus two groups of
flags, every one of them OFF by default; with all of them off this file
reproduces gloc_pipeline_gicp.py byte-for-byte (the acceptance test).

Exact speed-ups (poses identical; docs/EXPERIMENTS.md H27 for the profile):
    --lazy-k                 refine candidates in FFT-rank order and stop as
                             soon as no remaining candidate can out-blend the
                             best so far (fft_pct_j + lambda <= best). At
                             lambda 0 that is one refinement per scan instead
                             of K -- refinement was ~75 % of the budget
    --map-cov global --cov-cache DIR
                             the whole-map covariance estimate (47 s per
                             worker) is stored once per map under DIR, keyed
                             by the map's md5, and loaded in ~1 s afterwards
    --batch-bands            one inverse FFT per heading (H26)
    --coarse-to-fine N       1.0 m coarse FFT search + exact 0.25 m local
                             re-scoring of the N strongest candidates (H26)

Map-agnostic add-ons (docs/MAP_AGNOSTIC.md; same semantics as gloc_pipeline_v3.py):
    --profile PATH [--profile-bands auto|stock] [--band-weights profile]
                   [--profile-nms] [--profile-k]
    --auto-sensor-height --z-source fixed|floor|icp
    --range-from-calib
    --gicp-cov-radius profile   Hybrid neighbourhood = 3 x the profile's
                                nn_spacing_m (CHANGES NUMERICS; report only)

The rest of this docstring is gloc_pipeline_gicp.py's.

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
import hashlib
import json
import multiprocessing
import os
import sys
import time

# One worker = one core. open3d / BLAS / scipy otherwise spawn threads per
# process and N workers oversubscribe the machine ~3x (H16: load 66 on 32
# cores). Set before numpy imports; an explicit environment value wins.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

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
COARSE_RESOLUTION_M = 1.0  # --coarse-to-fine: cell size of the coarse pass
FINE_WINDOW_CELLS = 8      # --coarse-to-fine: +/- fine cells re-scored around a coarse peak
FLOOR_FIT_MAX_RANGE_M = 12.0   # --auto-sensor-height: floor points are taken within this range
FLOOR_FIT_MIN_INLIERS = 300      # absolute count; a fraction would depend on the rig height
FLOOR_FIT_MIN_NZ = 0.98
FARCLIP_RANGE_M = 15.0     # --farclip-fallback: H29 detector -- far-clipped iff
FARCLIP_MIN_FRAC = 0.05    #   fraction of returns beyond 15 m < 0.05 ...
FARCLIP_MAX_RANGE_M = 25.0 #   ... or the scan's max range < 25 m (no false positive on dev)
FARCLIP_K = 10             #   then K = 10 for that scan (fb_v1: +1-2 scans/set)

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


def pack_cov(cov):
    """(N, 3, 3) float64 -> (N, 6) float32 upper triangle, for the disk cache."""
    return np.stack([cov[:, 0, 0], cov[:, 0, 1], cov[:, 0, 2],
                     cov[:, 1, 1], cov[:, 1, 2], cov[:, 2, 2]], axis=1).astype(np.float32)


def unpack_cov(packed):
    """(n, 6) -> (n, 3, 3) float64, the layout o3d.utility.Matrix3dVector takes."""
    out = np.empty((packed.shape[0], 3, 3), dtype=np.float64)
    out[:, 0, 0] = packed[:, 0]
    out[:, 0, 1] = out[:, 1, 0] = packed[:, 1]
    out[:, 0, 2] = out[:, 2, 0] = packed[:, 2]
    out[:, 1, 1] = packed[:, 3]
    out[:, 1, 2] = out[:, 2, 1] = packed[:, 4]
    out[:, 2, 2] = packed[:, 5]
    return out


def cov_cache_path(cache_dir, map_md5, cov_model, knn, cov_radius, dtype_tag):
    tag = f"{cov_model}_knn{knn}" + (f"_r{cov_radius:g}" if cov_radius > 0 else "")
    return os.path.join(cache_dir, f"{map_md5}.{tag}.{dtype_tag}.npy")


def crop_map_pcd(map_shifted, gx, gy, radius, cov_model, search_param,
                 map_cov, global_attr, crop_index=None):
    """Map crop for one candidate as a PointCloud, with the covariance model.

    map_cov="crop"   -- estimate on the cropped points alone (v2 numerics; the
                        crop edge sees a one-sided neighbourhood).
    map_cov="global" -- slice the per-point attribute that _init_worker
                        estimated once on the whole map, using the same mask
                        crop_map_near (baselines/common/icp.py) would use.
    """
    if crop_index is not None:
        pts, mask = crop_with_index(map_shifted, gx, gy, radius, crop_index)   # mask = sorted indices
    else:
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
        attr = global_attr[mask]
        if attr.ndim == 2:                      # packed cache layout (n, 6)
            attr = unpack_cov(attr)
        pcd.covariances = o3d.utility.Matrix3dVector(attr)
    else:
        pcd.normals = o3d.utility.Vector3dVector(global_attr[mask])
    return pcd, pts.shape[0]


def refine_pose_gicp(scan_pcd, map_pcd, init_x, init_y, init_yaw, init_z,
                     match_schedule, max_iterations, epsilon,
                     robust_kernel="none", kernel_scale=0.05, want_z=False,
                     residual_window=None):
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
    result = None
    window_used = list(match_schedule)
    for stage, max_correspondence_dist in enumerate(match_schedule):
        if stage == 1 and residual_window and result is not None and result.fitness >= residual_window[0]:
            # --match-from-residual (MAP_AGNOSTIC 3.2): after the wide stage, the
            # scan-to-map nearest-neighbour residual sets the tight stage's
            # window -- clip(median + 3 * MAD, lo, hi) -- so a sensor with a
            # range bias is not starved by a fixed 0.1 m. Only when the wide
            # stage has a confident fit (fitness >= threshold); never on aliases.
            from scipy.spatial import cKDTree
            pts = np.asarray(scan_pcd.points) @ T[:3, :3].T + T[:3, 3]
            d, _ = cKDTree(np.asarray(map_pcd.points)).query(pts, k=1,
                                                             distance_upper_bound=match_schedule[0])
            d = d[np.isfinite(d)]
            if d.size > 100:
                med = float(np.median(d))
                mad = float(np.median(np.abs(d - med)))
                max_correspondence_dist = float(np.clip(med + 3.0 * mad,
                                                        residual_window[1], residual_window[2]))
                window_used[stage] = max_correspondence_dist
        result = reg.registration_generalized_icp(
            scan_pcd, map_pcd, max_correspondence_dist, T, est,
            reg.ICPConvergenceCriteria(max_iteration=max_iterations),
        )
        T = result.transformation
    if want_z:
        return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness, T[2, 3], window_used
    return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness


# --------------------------------------------------------------------------
# Map-agnostic add-ons and coarse-to-fine search, copied from
# tools/gloc_pipeline_v3.py (H26). Nothing here runs unless its flag is on.
# --------------------------------------------------------------------------

def estimate_sensor_height(scan, max_range_m=FLOOR_FIT_MAX_RANGE_M,
                           min_inliers=FLOOR_FIT_MIN_INLIERS, min_nz=FLOOR_FIT_MIN_NZ):
    """Sensor height above the floor, from the scan alone (MAP_AGNOSTIC.md 3.1).

    Deterministic, no RANSAC: among returns below the sensor and within
    max_range_m, the floor is the LOWEST 2 cm z-slab holding at least 20 % of
    the densest slab's count (lowest, not densest: a loaded shelf can out-count
    the floor, but nothing sits below the floor). A least-squares plane is
    fitted to the points within 5 cm of that slab, then refitted within 3 cm of
    the plane. Returns (height_m, tilt_deg, inlier_frac, ok). ok is False when
    the plane is not horizontal (|n_z| < min_nz) or holds fewer than
    min_inliers points -- an absolute count, because the fraction of
    below-sensor returns that are floor depends on the rig height itself. The
    caller falls back to SENSOR_HEIGHT_M. Measured on dev: 0.995 +/- 0.001 m,
    tilt 0.01 deg; 1.294 m on the same scans shifted by -0.3 m."""
    r2 = scan[:, 0] ** 2 + scan[:, 1] ** 2
    cand = scan[(scan[:, 2] < -0.3) & (r2 < max_range_m ** 2)]
    if cand.shape[0] < min_inliers:
        # boxed in, or a very low rig: fall back to every below-sensor return
        cand = scan[scan[:, 2] < -0.3]
    if cand.shape[0] < min_inliers:
        return SENSOR_HEIGHT_M, 0.0, 0.0, False
    z = cand[:, 2]
    edges = np.arange(z.min(), z.max() + 0.02, 0.02)
    counts, _ = np.histogram(z, bins=edges)
    strong = np.where(counts >= 0.2 * counts.max())[0]
    b = int(strong[0])
    z0 = 0.5 * (edges[b] + edges[b + 1])
    sel = np.abs(z - z0) < 0.05
    n, d = None, None
    for tol in (0.05, 0.03):
        if sel.sum() < 50:
            return SENSOR_HEIGHT_M, 0.0, 0.0, False
        pts = cand[sel]
        c = pts.mean(axis=0)
        _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
        n = vt[2]
        if n[2] < 0:
            n = -n
        d = -float(n @ c)                      # plane: n . p + d = 0
        sel = np.abs(cand @ n + d) < tol
    n_in = int(sel.sum())
    inlier_frac = float(n_in / cand.shape[0])
    height = float(abs(d))                     # distance from the sensor origin to the plane
    tilt = float(np.degrees(np.arccos(min(1.0, n[2]))))
    ok = (n[2] >= min_nz) and (n_in >= min_inliers)
    return height, tilt, inlier_frac, ok


def load_calib(path):
    """T_base_lidar (4x4) and the gravity direction in the base frame from a
    scenario's calib.json. Both are identity / (0,0,-1) on the dev rig."""
    with open(path) as f:
        c = json.load(f)
    T = np.asarray(c.get("T_base_lidar", np.eye(4)), dtype=np.float64).reshape(4, 4)
    g = np.asarray(c.get("gravity_in_base", [0.0, 0.0, -9.81]), dtype=np.float64)
    return T, g


def rig_align(scan, T_base_lidar, gravity, apply_rig, gravity_align):
    """Bring the scan into the frame the search assumes: the base frame
    (--rig-calib: p_base = T_base_lidar . p_lidar) with gravity pointing -z
    (--gravity-align: R_g maps gravity/|gravity| onto (0,0,-1)). Returns the
    aligned scan and the 4x4 R_g the output pose must be composed with:
    T_map_base = T_map_aligned . R_g. Identity on the dev rig, so with the
    flags off (or on, on dev) nothing changes."""
    out = scan
    if apply_rig:
        out = out @ T_base_lidar[:3, :3].T + T_base_lidar[:3, 3]
    Rg = np.eye(4)
    if gravity_align:
        g = gravity / np.linalg.norm(gravity)
        target = np.array([0.0, 0.0, -1.0])
        v = np.cross(g, target)
        s_, c_ = np.linalg.norm(v), float(g @ target)
        if s_ > 1e-12:
            vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
            R = np.eye(3) + vx + vx @ vx * ((1 - c_) / s_ ** 2)
            Rg[:3, :3] = R
            out = out @ R.T
        elif c_ < 0:                       # gravity exactly +z: half turn about x
            Rg[:3, :3] = np.diag([1.0, -1.0, -1.0])
            out = out @ Rg[:3, :3].T
    return out, Rg


CROP_INDEX_CELL_M = 5.0


def build_crop_index(map_shifted, cell_m=CROP_INDEX_CELL_M):
    """2-D bucket index over the map so a crop touches only nearby cells
    instead of every point. crop_with_index returns exactly the point set and
    order crop_map_near returns (same mask, indices restored to ascending)."""
    ci = np.floor(map_shifted[:, 0] / cell_m).astype(np.int64)
    cj = np.floor(map_shifted[:, 1] / cell_m).astype(np.int64)
    ncj = int(cj.max()) + 1 if cj.size else 1
    key = ci * ncj + cj
    order = np.argsort(key, kind="stable")
    sorted_key = key[order]
    uniq, start = np.unique(sorted_key, return_index=True)
    return dict(cell_m=cell_m, ncj=ncj, order=order, uniq=uniq, start=start,
                end=np.append(start[1:], sorted_key.size))


def crop_with_index(map_shifted, gx, gy, radius, idx):
    cell = idx["cell_m"]
    i0, i1 = int(np.floor((gx - radius) / cell)), int(np.floor((gx + radius) / cell))
    j0, j1 = int(np.floor((gy - radius) / cell)), int(np.floor((gy + radius) / cell))
    keys = (np.arange(i0, i1 + 1)[:, None] * idx["ncj"] + np.arange(j0, j1 + 1)[None, :]).ravel()
    pos = np.searchsorted(idx["uniq"], keys)
    valid = pos < idx["uniq"].size
    pos, keys = pos[valid], keys[valid]
    hit = pos[idx["uniq"][pos] == keys]
    if hit.size == 0:
        return np.zeros((0, 3), dtype=map_shifted.dtype), np.zeros(0, dtype=np.int64)
    cand = np.concatenate([idx["order"][idx["start"][h]:idx["end"][h]] for h in hit])
    pts = map_shifted[cand]
    d2 = (pts[:, 0] - gx) ** 2 + (pts[:, 1] - gy) ** 2
    sel = np.sort(cand[d2 <= radius ** 2])
    return map_shifted[sel], sel


def mem_available_gb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1e6
    except OSError:
        pass
    return None


def peak_rss_mb():
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def load_profile(path):
    """tools/map_precompute.py output; only the fields this file reads."""
    with open(path) as f:
        prof = json.load(f)
    return prof


def occupied_query_cells(rotated, z_lo, z_hi, half_extent_m, floor_index):
    """The unique occupied (i, j) cells of the query grid one band would
    rasterise to -- the same cells rasterize_slice would set to 1."""
    qn = max(1, int(np.ceil(2 * half_extent_m / RESOLUTION_M)))
    mask = (rotated[:, 2] >= z_lo) & (rotated[:, 2] < z_hi)
    pts = rotated[mask]
    if pts.shape[0] == 0:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    if floor_index:
        ix = np.floor((pts[:, 0] + half_extent_m) / RESOLUTION_M).astype(np.int64)
        iy = np.floor((pts[:, 1] + half_extent_m) / RESOLUTION_M).astype(np.int64)
    else:
        ix = ((pts[:, 0] + half_extent_m) / RESOLUTION_M).astype(np.int64)
        iy = ((pts[:, 1] + half_extent_m) / RESOLUTION_M).astype(np.int64)
    valid = (ix >= 0) & (ix < qn) & (iy >= 0) & (iy < qn)
    flat = np.unique(ix[valid] * qn + iy[valid])
    return flat // qn, flat % qn


def direct_scores(map_grids, map_means, nx, ny, ref_px, cells_per_band, slice_weights,
                  ci, cj, window):
    """Exact (non-FFT) evaluation of the demeaned correlation the FFT search
    computes, for every sensor cell in [ci-window, ci+window] x [cj-window,
    cj+window]: for band b, sum over the query's occupied cells q of
    (map_b[c + q - ref] - mean_b) where the map cell exists, 0 where it does
    not -- which is what zero-padding the demeaned map gives the FFT path.
    Returns a (2w+1, 2w+1) float32 grid indexed [di + w, dj + w]."""
    w = window
    offs = np.arange(-w, w + 1)
    out = np.zeros((2 * w + 1, 2 * w + 1), dtype=np.float32)
    for grid, mean, (qi, qj), wt in zip(map_grids, map_means, cells_per_band, slice_weights):
        if qi.shape[0] == 0:
            continue
        # map rows for every (di, q): shape (2w+1, nq)
        mi = (ci + offs)[:, None] + (qi - ref_px)[None, :]
        mj = (cj + offs)[:, None] + (qj - ref_px)[None, :]
        vi = (mi >= 0) & (mi < nx)
        vj = (mj >= 0) & (mj < ny)
        mi = np.clip(mi, 0, nx - 1)
        mj = np.clip(mj, 0, ny - 1)
        # band score for (di, dj) = sum_q valid_i[di,q] * valid_j[dj,q] * (grid[mi[di,q], mj[dj,q]] - mean)
        band = np.empty((2 * w + 1, 2 * w + 1), dtype=np.float64)
        for a in range(2 * w + 1):
            rows = grid[mi[a][None, :], mj]            # (2w+1, nq)
            valid = vi[a][None, :] & vj
            band[a] = ((rows - mean) * valid).sum(axis=1)
        out += np.float32(wt) * band.astype(np.float32)
    return out


def search_coarse_to_fine(scan, coarse_ffts, cnx, cny, cref_px, fine_grids, fine_means,
                          nx, ny, ref_px, slice_bands, slice_weights, query_half_extent_m,
                          k, min_sep_cells, floor_index, fast_fft, n_candidates,
                          per_heading, preslice=False, coarse_res=COARSE_RESOLUTION_M,
                          yaw_step_coarse_deg=YAW_STEP_DEG, tiles=None):
    """MAP_AGNOSTIC.md section 4. Coarse pass: the usual FFT search, but on
    coarse grids (1.0 m by default; --coarse-cell auto picks the cell from the
    map extent), keeping the top `per_heading` NMS peaks of EVERY heading (not
    just the best heading's grid). The `n_candidates` strongest of those
    overall are re-scored exactly at 0.25 m in a local window around the
    coarse cell (direct_scores; window = max(FINE_WINDOW_CELLS, ratio//2 + 4)
    fine cells so a coarser cell is still covered). The fine maxima are NMS'd
    to k. Each candidate carries its own yaw.

    --yaw-coarse-deg > YAW_STEP_DEG: the coarse pass runs on the coarser
    heading grid and the fine pass also re-scores each candidate at
    yaw +/- YAW_STEP_DEG steps inside the coarse step (exact direct sums), so
    the answer keeps the 3 deg heading resolution.

    Returns (peaks, best_yaw) with peaks as (i, j, score, yaw)."""
    yaws = np.arange(0.0, 2 * np.pi, np.radians(yaw_step_coarse_deg))
    ratio = int(round(coarse_res / RESOLUTION_M))
    window = max(FINE_WINDOW_CELLS, ratio // 2 + 4)
    coarse_sep = max(1, int(round(min_sep_cells / ratio)))
    coarse = []                                             # (score, ci, cj, yaw)
    # --preslice-bands: the band masks do not depend on yaw, so slice once and
    # rotate each band's subset (same coordinates per point -> same grids)
    subsets = ([scan[(scan[:, 2] >= lo) & (scan[:, 2] < hi)] for lo, hi in slice_bands]
               if preslice else None)
    # --coarse-tile-m: the coarse pass runs per map tile (each tile carries a
    # margin of one query extent, so a sensor anywhere in the tile's core sees
    # its whole query inside the tile); peaks are kept from the core only
    tile_list = tiles if tiles else [dict(i0=0, j0=0, core=(0, cnx, 0, cny), ffts=coarse_ffts,
                                          cnx=cnx, cny=cny)]
    for yaw in yaws:
        rotated = rotate_points_2d(scan, yaw) if subsets is None else None
        query_grids = []
        for b, (z_lo, z_hi) in enumerate(slice_bands):
            pts = rotated if subsets is None else rotate_points_2d(subsets[b], yaw)
            query_grids.append(rasterize_slice(pts, -query_half_extent_m, -query_half_extent_m,
                                               2 * query_half_extent_m, 2 * query_half_extent_m,
                                               coarse_res, z_lo, z_hi, floor_index=floor_index))
        for t in tile_list:
            combined = np.zeros((t["cnx"], t["cny"]), dtype=np.float32)
            for query_grid, (map_f, map_shape), w in zip(query_grids, t["ffts"], slice_weights):
                full_corr, (qnx, qny) = correlate_translation_full_precomputed(
                    query_grid, map_f, map_shape, fast_fft=fast_fft)
                combined += w * reference_point_scores(full_corr, qnx, qny, cref_px, cref_px,
                                                       t["cnx"], t["cny"])
            a0, a1, b0, b1 = t["core"]
            core = combined[a0:a1, b0:b1]
            for ci, cj in nms_peaks(core, per_heading, coarse_sep):
                coarse.append((float(core[ci, cj]), ci + a0 + t["i0"], cj + b0 + t["j0"], float(yaw)))
    coarse.sort(key=lambda t: t[0], reverse=True)
    coarse = coarse[:n_candidates]

    # fine yaws to try per candidate: the coarse yaw, plus the 3 deg steps
    # inside a coarser heading step
    fine_step = np.radians(YAW_STEP_DEG)
    n_sub = max(1, int(round(yaw_step_coarse_deg / YAW_STEP_DEG)))
    sub_offsets = [0.0] if n_sub == 1 else [d * fine_step for d in range(-(n_sub // 2), n_sub // 2 + 1)]

    fine = []                                               # (score, i, j, yaw)
    cells_cache = {}
    for _, ci, cj, yaw0 in coarse:
        fi = ci * ratio + ratio // 2
        fj = cj * ratio + ratio // 2
        for off in sub_offsets:
            yaw = float((yaw0 + off) % (2 * np.pi))
            if yaw not in cells_cache:
                if subsets is None:
                    rotated = rotate_points_2d(scan, yaw)
                    cells_cache[yaw] = [occupied_query_cells(rotated, z_lo, z_hi, query_half_extent_m,
                                                             floor_index)
                                        for z_lo, z_hi in slice_bands]
                else:
                    cells_cache[yaw] = [occupied_query_cells(rotate_points_2d(subsets[b], yaw), z_lo, z_hi,
                                                             query_half_extent_m, floor_index)
                                        for b, (z_lo, z_hi) in enumerate(slice_bands)]
            win = direct_scores(fine_grids, fine_means, nx, ny, ref_px, cells_cache[yaw],
                                slice_weights, fi, fj, window)
            a, b = np.unravel_index(int(np.argmax(win)), win.shape)
            i, j = fi + a - window, fj + b - window
            if 0 <= i < nx and 0 <= j < ny:
                fine.append((float(win[a, b]), int(i), int(j), yaw))
    fine.sort(key=lambda t: t[0], reverse=True)
    peaks = []
    for sc, i, j, yaw in fine:
        if any((i - pi) ** 2 + (j - pj) ** 2 < min_sep_cells ** 2 for pi, pj, _, _ in peaks):
            continue
        peaks.append((i, j, sc, yaw))
        if len(peaks) == k:
            break
    return peaks, peaks[0][3]


# --------------------------------------------------------------------------
# Search: unchanged from tools/gloc_pipeline_v2.py (+ v3's --batch-bands path)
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
                 query_half_extent_m, k, min_sep_cells, floor_index, fast_fft,
                 batch_bands=False, preslice=False):
    """Sweep 120 headings; for each, rasterize the rotated scan per band and
    correlate against the precomputed per-band map FFTs, accumulating
    combined += weight * reference_point_scores(...). Keep the grid from the
    heading whose combined.max() is highest, then take its top-k NMS peaks.
    Returns (peaks, best_yaw) with peaks as (i, j, fft_score).

    batch_bands (MAP_AGNOSTIC.md 2.5 / rohit-vr change 8): the inverse FFT is
    linear, so sum_b w_b * irfft2(M_b * Q_b) == irfft2(sum_b w_b * M_b * Q_b);
    one inverse transform per heading instead of five. Same poses, not the
    same float32 bits in `combined` (different rounding order), which is why
    it is a flag and not the default. Fast-FFT path only."""
    yaws = np.arange(0.0, 2 * np.pi, np.radians(YAW_STEP_DEG))
    best_score, best_yaw, best_combined = -np.inf, 0.0, None
    subsets = ([scan[(scan[:, 2] >= lo) & (scan[:, 2] < hi)] for lo, hi in slice_bands]
               if preslice else None)
    for yaw in yaws:
        rotated = rotate_points_2d(scan, yaw) if subsets is None else None
        combined = np.zeros((nx, ny), dtype=np.float32)
        if batch_bands and fast_fft:
            acc, padded, qshape = None, None, None
            mnx, mny = map_ffts[0][1]
            for b, ((z_lo, z_hi), (map_f, map_shape), w) in enumerate(zip(slice_bands, map_ffts, slice_weights)):
                pts = rotated if subsets is None else rotate_points_2d(subsets[b], yaw)
                query_grid = rasterize_slice(pts, -query_half_extent_m, -query_half_extent_m,
                                              2 * query_half_extent_m, 2 * query_half_extent_m,
                                              RESOLUTION_M, z_lo, z_hi, floor_index=floor_index)
                qnx, qny = query_grid.shape
                padded = (scipy.fft.next_fast_len(mnx + qnx), scipy.fft.next_fast_len(mny + qny))
                query_f = scipy.fft.rfft2(query_grid[::-1, ::-1].astype(np.float32), s=padded)
                term = map_f * query_f
                acc = term * np.float32(w) if acc is None else acc + term * np.float32(w)
                qshape = (qnx, qny)
            corr = scipy.fft.irfft2(acc, s=padded)[:mnx + qshape[0] - 1, :mny + qshape[1] - 1]
            combined = reference_point_scores(corr, qshape[0], qshape[1], ref_px, ref_px, nx, ny)
        else:
            for b, ((z_lo, z_hi), (map_f, map_shape), w) in enumerate(zip(slice_bands, map_ffts, slice_weights)):
                pts = rotated if subsets is None else rotate_points_2d(subsets[b], yaw)
                query_grid = rasterize_slice(pts, -query_half_extent_m, -query_half_extent_m,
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


def run_scenario(scan, c, sensor_z=SENSOR_HEIGHT_M):
    """Returns every candidate as a dict (local map frame, pre x_min/y_min
    shift), ranked by blended score, best first.

    sensor_z is the sensor's map-frame height: SENSOR_HEIGHT_M unless
    --auto-sensor-height measured it (plus the profile's floor_z). It is the
    band shift, GICP's init z and (with --z-source floor) the output z."""
    scan_bands = scan
    if c["band_z_shift"]:
        scan_bands = scan.copy()
        scan_bands[:, 2] += sensor_z
    info = {}
    k, lam = c["k"], c["lam"]
    slice_weights = c["slice_weights"]

    # --farclip-fallback (H29): a scan with almost no far returns is the one
    # failure family every method shares; give it more candidates to choose from
    if c.get("farclip_fallback"):
        r = np.hypot(scan[:, 0], scan[:, 1])
        far_frac = float((r > FARCLIP_RANGE_M).mean()) if r.size else 0.0
        info["far_frac"] = far_frac
        if far_frac < FARCLIP_MIN_FRAC or float(r.max() if r.size else 0.0) < FARCLIP_MAX_RANGE_M:
            k = max(k, FARCLIP_K)
            info["farclip"] = True

    # --band-reweight scan: a band that is nearly empty in THIS scan (ceiling
    # gone, near-clipped, occluded wedge) votes with noise; scale its weight by
    # how much of its expected share of the scan it actually holds. The
    # expectation is the map's per-band point fraction (profile), so a scan
    # that matches the map's vertical make-up leaves the weights untouched.
    if c.get("band_reweight") and c.get("band_expected_frac") is not None:
        z = scan_bands[:, 2]
        counts = np.array([np.sum((z >= lo) & (z < hi)) for lo, hi in c["slice_bands"]], dtype=float)
        frac = counts / max(1.0, counts.sum())
        ratio = frac / np.maximum(np.asarray(c["band_expected_frac"]), 1e-6)
        ratio = ratio / max(1e-6, float(np.median(ratio)))
        mult = np.clip(ratio, 0.1, 1.0)
        slice_weights = [w * m for w, m in zip(slice_weights, mult)]
        info["band_mult"] = [round(float(m), 3) for m in mult]

    c2f = c.get("c2f")
    if c2f is not None:
        peaks, yaw = search_coarse_to_fine(
            scan_bands, c2f["coarse_ffts"], c2f["cnx"], c2f["cny"], c2f["cref_px"],
            c2f["fine_grids"], c2f["fine_means"], c["nx"], c["ny"], c["ref_px"],
            c["slice_bands"], slice_weights, c["query_half_extent_m"],
            k, c["min_sep_cells"], c["floor_index"], c["fast_fft"],
            c2f["n_candidates"], c2f["per_heading"], preslice=c.get("preslice", False),
            coarse_res=c2f["coarse_res"], yaw_step_coarse_deg=c2f["yaw_step_coarse_deg"],
            tiles=c2f.get("tiles"))
    else:
        peaks, yaw = search_topk(scan_bands, c["map_ffts"], c["nx"], c["ny"], c["ref_px"],
                                  c["slice_bands"], slice_weights, c["query_half_extent_m"],
                                  k, c["min_sep_cells"], c["floor_index"], c["fast_fft"],
                                  batch_bands=c.get("batch_bands", False),
                                  preslice=c.get("preslice", False))
        peaks = [(i, j, sc, yaw) for i, j, sc in peaks]
    peak0_score = peaks[0][2]

    # --alias-lambda: if a runner-up sits about one structural period of the
    # map away from rank 0 (profile periods), this scan is in the known alias
    # mode -- weigh the refiner's fitness harder for this scan only (H22: a
    # global lambda 3 recovers aliases but costs compound sets).
    if c.get("alias_lambda") is not None and c.get("alias_periods"):
        i0, j0 = peaks[0][0], peaks[0][1]
        for i, j, sc, _ in peaks[1:]:
            d = np.hypot(i - i0, j - j0) * RESOLUTION_M
            # a genuine near-tie one period away; K = 3 candidates in a
            # repetitive building are often a period apart without being close
            if sc / peak0_score >= c.get("alias_min_pct", 0.9) and any(abs(d - p) <= 1.5 for p in c["alias_periods"]):
                lam = c["alias_lambda"]
                info["alias"] = round(float(d), 2)
                break
    # --distinct-lambda: the profile's distinctiveness grid says how unique the
    # 20 m block around rank 0 is against the rest of the map (1 = unique, 0 =
    # a copy exists elsewhere); in an ambiguous block weigh the refiner harder
    if c.get("distinct_lambda") is not None and c.get("distinct_grid") is not None:
        dg = c["distinct_grid"]
        bi = min(dg.shape[0] - 1, int(peaks[0][0] * RESOLUTION_M / c["distinct_block_m"]))
        bj = min(dg.shape[1] - 1, int(peaks[0][1] * RESOLUTION_M / c["distinct_block_m"]))
        info["distinct"] = round(float(dg[bi, bj]), 3)
        if dg[bi, bj] < c["distinct_thresh"]:
            lam = max(lam, c["distinct_lambda"])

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
    best_blended = -np.inf
    z_source = c.get("z_source", "fixed")
    for rank, (i, j, fft_score, yaw) in enumerate(peaks):
        gx, gy = i * RESOLUTION_M, j * RESOLUTION_M
        fft_pct = fft_score / peak0_score if peak0_score else 0.0
        out_z = sensor_z if z_source == "floor" else SENSOR_HEIGHT_M
        # --lazy-k: fitness is at most 1, so a candidate whose ceiling
        # fft_pct + lambda cannot beat the best blended score so far can never
        # be selected -- skip its refinement. Exact: the same argmax as
        # refining every candidate. At lambda 0 only rank 0 is refined.
        if c.get("lazy_k") and fft_pct + lam <= best_blended:
            candidates.append({
                "peak_rank": rank, "x": gx, "y": gy, "yaw": yaw, "z": out_z,
                "fft_score": fft_score, "fft_pct": fft_pct, "icp_fitness": 0.0,
                "blended": -np.inf, "skipped": True,
            })
            continue
        map_pcd, n_pts = crop_map_pcd(c["map_shifted"], gx, gy, c["crop_radius_m"],
                                      c["gicp_cov"], c["search_param"],
                                      c["map_cov"], c["map_attr"], c.get("crop_index_obj"))
        if n_pts > MIN_CROP_POINTS:
            if c.get("refine") == "hybrid":
                # --refine hybrid: point-to-plane ICP with the GM kernel first
                # (v3's refiner, normals estimated on the crop), then, only when
                # it is confident (fitness >= tau), a GICP polish with the tight
                # window from that pose. Aims to combine p2plane's robust kernel
                # with GICP's cross-aisle precision.
                reg = o3d.pipelines.registration
                p2 = o3d.geometry.PointCloud()
                p2.points = o3d.utility.Vector3dVector(np.asarray(map_pcd.points))
                p2.estimate_normals(search_param=o3d.geometry.KDTreeSearchParamHybrid(
                    radius=0.5, max_nn=c["hybrid_nn"]))
                s_p = o3d.geometry.PointCloud()
                s_p.points = o3d.utility.Vector3dVector(scan_icp.astype(np.float64))
                cy, sy = np.cos(yaw), np.sin(yaw)
                T = np.eye(4)
                T[0, 0], T[0, 1], T[1, 0], T[1, 1] = cy, -sy, sy, cy
                T[0, 3], T[1, 3], T[2, 3] = gx, gy, sensor_z
                est = reg.TransformationEstimationPointToPlane(reg.GMLoss(k=c["hybrid_gm"]))
                for md in c["match_schedule"]:
                    res = reg.registration_icp(s_p, p2, md, T, est,
                                               reg.ICPConvergenceCriteria(max_iteration=c["icp_iters"]))
                    T = res.transformation
                fitness = res.fitness
                windows = list(c["match_schedule"])
                if fitness >= c["hybrid_tau"]:
                    rx, ry, ryaw, fitness, icp_z, _ = refine_pose_gicp(
                        scan_pcd, map_pcd, T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), T[2, 3],
                        [c["match_schedule"][-1]], c["icp_iters"], c["gicp_epsilon"],
                        c["robust_kernel"], c["kernel_scale"], want_z=True)
                    info.setdefault("hybrid_polished", 0)
                    info["hybrid_polished"] += 1
                else:
                    rx, ry, ryaw, icp_z = T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), T[2, 3]
            else:
                rx, ry, ryaw, fitness, icp_z, windows = refine_pose_gicp(
                    scan_pcd, map_pcd, gx, gy, yaw, sensor_z,
                    c["match_schedule"], c["icp_iters"], c["gicp_epsilon"],
                    c["robust_kernel"], c["kernel_scale"], want_z=True,
                    residual_window=c.get("residual_window"))
            if z_source == "icp":
                out_z = float(icp_z)
            if c.get("residual_window") and rank == 0:
                info["windows"] = [round(float(w), 3) for w in windows]
        else:
            # too little local geometry to refine against; keep the grid
            # pose and score it as an unmatched candidate
            rx, ry, ryaw, fitness = gx, gy, yaw, 0.0

        blended = fft_pct + lam * fitness
        best_blended = max(best_blended, blended)
        candidates.append({
            "peak_rank": rank,
            "x": rx,
            "y": ry,
            "yaw": ryaw,
            "z": out_z,
            "fft_score": fft_score,
            "fft_pct": fft_pct,
            "icp_fitness": fitness,
            "blended": blended,
            "skipped": False,
        })

    candidates.sort(key=lambda cand: cand["blended"], reverse=True)
    candidates[0]["info"] = info
    return candidates


# --------------------------------------------------------------------------
# Parallel worker pool ("spawn", each worker loads the map itself -- see
# tools/gloc_pipeline_v2.py for why fork is unsafe after Open3D has run).
# --------------------------------------------------------------------------

_CTX = {}


def _init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                  query_half_extent_m, scenarios, opts):
    global YAW_STEP_DEG
    YAW_STEP_DEG = opts.get("yaw_step_deg", YAW_STEP_DEG)
    if opts.get("map_cache_file"):
        # --map-cache: the parent wrote the shifted float64 map once; workers
        # map the same file read-only and share its pages
        map_shifted = np.load(opts["map_cache_file"], mmap_mode="r")
    else:
        map_shifted = np.asarray(o3d.io.read_point_cloud(map_path).points) - np.array([x_min, y_min, 0.0])
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M, z_lo, z_hi,
                                  floor_index=opts["floor_index"])
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    map_ffts = None
    if opts.get("coarse_to_fine", 0) <= 0:
        map_ffts = [precompute_map_fft(g, qn, qn, fast_fft=opts["fast_fft"]) for g in map_grids]

    search_param = cov_search_param(opts["gicp_knn"], opts["gicp_cov_radius"])
    map_attr = None
    cache_hit = None
    if opts["map_cov"] == "global":
        # one estimate over the whole map, sliced per candidate: every point's
        # neighbourhood is the real one, including at the crop edge
        cache = None
        if opts.get("cov_cache"):
            dtype_tag = "f64" if opts.get("cov_cache_f64") else "f32"
            cache = cov_cache_path(opts["cov_cache"], opts["map_md5"], opts["gicp_cov"],
                                   opts["gicp_knn"], opts["gicp_cov_radius"], dtype_tag)
        if cache and os.path.exists(cache):
            map_attr = np.load(cache, mmap_mode=None)
            cache_hit = True
        else:
            full = o3d.geometry.PointCloud()
            full.points = o3d.utility.Vector3dVector(map_shifted.astype(np.float64))
            attach_cov_model(full, opts["gicp_cov"], search_param)
            map_attr = (np.asarray(full.covariances) if opts["gicp_cov"] == "raw"
                        else np.asarray(full.normals))
            if cache:
                os.makedirs(opts["cov_cache"], exist_ok=True)
                to_save = map_attr
                if opts["gicp_cov"] == "raw" and not opts.get("cov_cache_f64"):
                    to_save = pack_cov(map_attr)
                # write-then-rename so a second worker never reads a partial file
                tmp = cache + f".{os.getpid()}.tmp.npy"
                np.save(tmp, to_save)
                os.replace(tmp, cache)
                # use exactly what a cache hit would use, so hit and miss agree
                map_attr = to_save
                cache_hit = False

    c2f = None
    if opts.get("coarse_to_fine", 0) > 0:
        # coarse-to-fine keeps the fine grids (for exact local re-scoring) and
        # FFTs only the coarse ones; the fine whole-map FFTs are never used
        coarse_res = opts.get("coarse_res", COARSE_RESOLUTION_M)
        coarse_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, coarse_res,
                                         z_lo, z_hi, floor_index=opts["floor_index"])
                        for z_lo, z_hi in slice_bands]
        cnx, cny = coarse_grids[0].shape
        cqn = max(1, int(np.ceil(2 * query_half_extent_m / coarse_res)))
        tiles = None
        tile_m = opts.get("coarse_tile_m", 0.0) or 0.0
        if tile_m > 0 and (cnx * coarse_res > tile_m or cny * coarse_res > tile_m):
            # tiles of tile_m with a margin of one query half-extent each side
            tc = max(1, int(round(tile_m / coarse_res)))
            margin = int(np.ceil(query_half_extent_m / coarse_res))
            tiles = []
            for a in range(0, cnx, tc):
                for b in range(0, cny, tc):
                    i0, i1 = max(0, a - margin), min(cnx, a + tc + margin)
                    j0, j1 = max(0, b - margin), min(cny, b + tc + margin)
                    sub = [g[i0:i1, j0:j1] for g in coarse_grids]
                    tiles.append(dict(i0=i0, j0=j0, cnx=i1 - i0, cny=j1 - j0,
                                      core=(a - i0, min(cnx, a + tc) - i0, b - j0, min(cny, b + tc) - j0),
                                      ffts=[precompute_map_fft(g, cqn, cqn, fast_fft=opts["fast_fft"])
                                            for g in sub]))
        c2f = dict(coarse_ffts=(None if tiles else [precompute_map_fft(g, cqn, cqn, fast_fft=opts["fast_fft"])
                                                     for g in coarse_grids]),
                   tiles=tiles,
                   cnx=cnx, cny=cny, cref_px=int(round(query_half_extent_m / coarse_res)),
                   coarse_res=coarse_res, yaw_step_coarse_deg=opts.get("yaw_step_coarse_deg", YAW_STEP_DEG),
                   fine_grids=[g.astype(np.uint8) for g in map_grids],
                   fine_means=[float(g.mean(dtype=np.float32)) for g in map_grids],
                   n_candidates=opts["coarse_to_fine"], per_heading=opts["coarse_per_heading"])
        map_ffts = None

    _CTX.update(opts)
    _CTX.update(c2f=c2f, cache_hit=cache_hit,
                crop_index_obj=build_crop_index(map_shifted) if opts.get("crop_index") else None)
    _CTX.update(scenarios=scenarios, map_shifted=map_shifted, slice_bands=slice_bands,
                slice_weights=slice_weights, nx=nx, ny=ny, ref_px=ref_px, map_ffts=map_ffts,
                query_half_extent_m=query_half_extent_m,
                min_sep_cells=max(1, int(round(opts["nms_radius_m"] / RESOLUTION_M))),
                search_param=search_param, map_attr=map_attr)


def _run_one(scenario_id):
    t0 = time.time()
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(_CTX["scenarios"], scenario_id, "lidar.pcd")).points)
    Rg = np.eye(4)
    if _CTX.get("rig_calib") or _CTX.get("gravity_align"):
        T_bl, g = load_calib(os.path.join(_CTX["scenarios"], scenario_id, "calib.json"))
        scan, Rg = rig_align(scan, T_bl, g, _CTX.get("rig_calib", False), _CTX.get("gravity_align", False))
    sensor_z, height_info = SENSOR_HEIGHT_M, None
    if _CTX.get("auto_sensor_height"):
        h, tilt, frac, ok = estimate_sensor_height(scan)
        height_info = {"height_m": h, "tilt_deg": tilt, "inlier_frac": frac, "ok": ok}
        sensor_z = (h if ok else SENSOR_HEIGHT_M) + _CTX.get("floor_z", 0.0)
    candidates = run_scenario(scan, _CTX, sensor_z=sensor_z)
    if height_info is not None:
        candidates[0]["height_fit"] = height_info
    candidates[0]["n_skipped"] = sum(1 for cand in candidates if cand.get("skipped"))
    candidates[0]["cache_hit"] = _CTX.get("cache_hit")
    candidates[0]["Rg"] = Rg
    candidates[0]["rss_mb"] = peak_rss_mb()
    if _CTX.get("dump_candidates"):
        candidates[0]["dump"] = [
            {"rank": cand["peak_rank"], "x": round(float(cand["x"]), 4), "y": round(float(cand["y"]), 4),
             "yaw": round(float(cand["yaw"]), 6), "fft_pct": round(float(cand["fft_pct"]), 5),
             "fitness": round(float(cand["icp_fitness"]), 4),
             "blended": (None if not np.isfinite(cand["blended"]) else round(float(cand["blended"]), 5)),
             "skipped": bool(cand.get("skipped"))}
            for cand in candidates]
    return scenario_id, candidates, time.time() - t0


def main():
    ap = argparse.ArgumentParser(
        description="Global localization pipeline, GICP refinement: scan -> submission.")
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", default="8",
                     help="parallel scenario workers (0 = all cores, 1 = sequential, "
                          "'auto' = 60 %% of the cores bounded by available RAM and "
                          "the per-worker footprint; default 8)")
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
    ap.add_argument("--gicp-cov-radius", default="0",
                    help="if > 0, use a Hybrid search (radius, max_nn=--gicp-knn) "
                         "instead of pure KNN (default 0 = pure KNN). 'profile' = "
                         "3 x the profile's nn_spacing_m (needs --profile; changes "
                         "numerics -- report only)")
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
    # ---- gicp_v2: exact speed-ups (all off by default)
    # ---- generalisation / efficiency fixes (docs/SUBMISSION_PLAN.md section 2); all off
    ap.add_argument("--rig-calib", action=argparse.BooleanOptionalAction, default=False,
                    help="apply calib.json T_base_lidar to the scan and report T_map_base "
                         "(identity on the dev rig; without it the answer is the lidar pose)")
    ap.add_argument("--gravity-align", action=argparse.BooleanOptionalAction, default=False,
                    help="rotate the scan so calib.json gravity_in_base points -z before the "
                         "planar search (identity on the dev rig)")
    ap.add_argument("--extent-cap", choices=["min", "max", "none"], default="min",
                    help="how the query half-extent is capped by the map: 'min' = "
                         "min(L,W)/2.5 (stock; 39.4 m on dev, 16 m on a 1000x40 m strip), "
                         "'max' = max(L,W)/2.5, 'none' = lidar range + 5 m")
    ap.add_argument("--map-cache", default=None, metavar="DIR",
                    help="write the shifted float64 map once to DIR/<md5>.shifted.f64.npy and "
                         "let every worker memory-map it (shared pages)")
    ap.add_argument("--crop-index", action=argparse.BooleanOptionalAction, default=False,
                    help="5 m bucket index for the crop (same points, same order)")
    ap.add_argument("--preslice-bands", action=argparse.BooleanOptionalAction, default=False,
                    help="slice the scan into height bands once per scan instead of once per "
                         "heading (identical grids)")
    ap.add_argument("--lazy-k", action=argparse.BooleanOptionalAction, default=True,
                    help="refine candidates in FFT-rank order and skip any candidate whose "
                         "fft_pct + lambda cannot beat the best blended score so far. "
                         "Exact (same selection); at lambda 0 only rank 0 is refined")
    ap.add_argument("--cov-cache", default=None, metavar="DIR",
                    help="with --map-cov global: store/load the whole-map covariance "
                         "estimate under DIR, keyed by the map md5 + model + knn "
                         "(e.g. out/cov_cache). Packed float32 upper triangle unless "
                         "--cov-cache-f64")
    ap.add_argument("--cov-cache-f64", action="store_true",
                    help="store the cache as full float64 3x3 (2x the size) so a cache hit "
                         "is bit-identical to the in-memory estimate")
    ap.add_argument("--batch-bands", action=argparse.BooleanOptionalAction, default=False,
                    help="sum the band products in the Fourier domain and run one inverse "
                         "FFT per heading (fast-FFT path only)")
    ap.add_argument("--coarse-to-fine", type=int, default=0, metavar="N",
                    help="coarse 1.0 m FFT search over all headings, then exact 0.25 m "
                         "re-scoring of the N strongest coarse candidates in a local "
                         "window; no fine whole-map FFT (default 0 = off)")
    ap.add_argument("--coarse-cell", default="1.0",
                    help="--coarse-to-fine cell size in metres, or 'auto' = "
                         "max(1.0, longest map extent / 256) rounded up to a multiple of "
                         "0.25 m, so the coarse grid stays ~256 cells on a side on any map "
                         "(default 1.0 = the H26 setting)")
    ap.add_argument("--yaw-step-deg", type=float, default=YAW_STEP_DEG,
                    help=f"heading step of the search in degrees (default {YAW_STEP_DEG}); "
                         "rohit-vr's final uses 1.5")
    ap.add_argument("--yaw-coarse-deg", type=float, default=None,
                    help="--coarse-to-fine: heading step of the coarse pass (default 3 = "
                         "every heading). 6 halves the coarse pass; the fine pass then "
                         "re-scores each candidate at yaw +/- 3 deg exactly")
    ap.add_argument("--band-reweight", choices=["none", "scan"], default="none",
                    help="'scan': per scan, scale each band's weight by the share of the "
                         "scan it holds relative to the map's share (profile), clipped to "
                         "[0.1, 1] -- a band missing from the scan stops voting (needs --profile)")
    ap.add_argument("--farclip-fallback", action=argparse.BooleanOptionalAction, default=False,
                    help="H29 detector: a scan with < 5 %% of returns beyond 15 m or a max "
                         "range < 25 m gets K = 10 (never fires on clean dev)")
    ap.add_argument("--alias-lambda", type=float, default=None,
                    help="lambda to use for a scan whose runner-up candidate sits one "
                         "structural period of the map (profile periods_x/y_m, +/- 1.5 m) "
                         "from rank 0 (needs --profile). Default off")
    ap.add_argument("--alias-min-pct", type=float, default=0.9,
                    help="--alias-lambda fires only if the runner-up's fft_pct is at least this "
                         "(a genuine near-tie), default 0.9")
    ap.add_argument("--match-from-residual", default=None, metavar="FIT,LO,HI",
                    help="second-stage window from the first stage's nearest-neighbour "
                         "residual (clip(median + 3 MAD, LO, HI)) when the first stage's "
                         "fitness >= FIT, e.g. 0.8,0.1,0.5. Default off (fixed schedule)")
    ap.add_argument("--distinct-lambda", type=float, default=None,
                    help="lambda to use when rank 0 lies in a map block whose profile "
                         "distinctiveness is below --distinct-thresh (needs --profile with "
                         "distinct_grid). Default off")
    ap.add_argument("--distinct-thresh", type=float, default=0.15)
    ap.add_argument("--refine", choices=["gicp", "hybrid"], default="gicp",
                    help="'hybrid': point-to-plane (GM kernel, --hybrid-nn normals on the crop) "
                         "over the schedule first, then a GICP polish with the tight window if "
                         "p2plane's fitness >= --hybrid-tau (default gicp)")
    ap.add_argument("--hybrid-tau", type=float, default=0.8)
    ap.add_argument("--hybrid-nn", type=int, default=10)
    ap.add_argument("--hybrid-gm", type=float, default=0.02)
    ap.add_argument("--dump-candidates", action="store_true",
                    help="write every candidate (pose, fft_pct, fitness, blended, skipped) "
                         "per scan into the meta sidecar, for the hedging evaluator")
    ap.add_argument("--coarse-tile-m", type=float, default=0.0,
                    help="--coarse-to-fine: run the coarse pass per map tile of this size "
                         "(metres, with a one-query-extent margin) instead of one whole-map "
                         "FFT, bounding the FFT memory on very large maps (default 0 = off)")
    ap.add_argument("--coarse-per-heading", type=int, default=10,
                    help="--coarse-to-fine: NMS peaks kept per heading in the coarse pass "
                         "before the global top-N cut (default 10)")
    # ---- gicp_v2: map-agnostic add-ons (docs/MAP_AGNOSTIC.md), all off by default
    ap.add_argument("--profile", default=None,
                    help="map profile JSON from tools/map_precompute.py: bands "
                         "(--profile-bands), floor_z, and with --band-weights profile the "
                         "weights; --profile-nms / --profile-k take the NMS radius and K. "
                         "Refused if its md5 does not match --map")
    ap.add_argument("--profile-bands", choices=["auto", "stock"], default="auto",
                    help="'auto' = the histogram-derived bands, 'stock' = the five "
                         "fixed-fraction bands (default auto)")
    ap.add_argument("--profile-nms", action="store_true",
                    help="take --nms-radius-m from the profile's nms_radius_m")
    ap.add_argument("--profile-k", action="store_true",
                    help="take --k from the profile's k_suggested")
    ap.add_argument("--auto-sensor-height", action=argparse.BooleanOptionalAction, default=False,
                    help="fit the floor plane in each scan and use the measured sensor "
                         "height (+ the profile's floor_z) for the band shift, GICP init z "
                         "and (with --z-source floor) the output z; per-scan fallback to "
                         "SENSOR_HEIGHT_M, recorded in the meta sidecar")
    ap.add_argument("--z-source", choices=["fixed", "floor", "icp"], default="fixed",
                    help="output z: 'fixed' = SENSOR_HEIGHT_M (default), 'floor' = the "
                         "floor-fit height + floor_z, 'icp' = the refined pose's own z")
    ap.add_argument("--range-from-calib", action=argparse.BooleanOptionalAction, default=False,
                    help="query extent = lidar.range_max_m + 5 from the first scenario's "
                         "calib.json instead of the literal 75")
    args = ap.parse_args()
    if args.yaw_coarse_deg is None:
        args.yaw_coarse_deg = args.yaw_step_deg
    if args.yaw_coarse_deg < args.yaw_step_deg:
        ap.error("--yaw-coarse-deg must be >= --yaw-step-deg")
    match_schedule = [float(v) for v in args.match_dist_m.split(",")]
    if not match_schedule or any(v <= 0 for v in match_schedule):
        ap.error("--match-dist-m needs one or more positive distances")
    if args.cov_cache and args.map_cov != "global":
        ap.error("--cov-cache needs --map-cov global")

    map_pcd = o3d.io.read_point_cloud(args.map)
    map_points = np.asarray(map_pcd.points)
    x_min, x_max = map_points[:, 0].min(), map_points[:, 0].max()
    y_min, y_max = map_points[:, 1].min(), map_points[:, 1].max()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length, width = x_max - x_min, y_max - y_min

    # the map's md5 once, in the parent: the covariance cache key and the
    # profile guard both need it, and workers must not each hash 200 MB
    map_md5 = None
    if args.profile or args.cov_cache or args.map_cache:
        with open(args.map, "rb") as f:
            map_md5 = hashlib.md5(f.read()).hexdigest()

    slice_bands, _default_weights = build_slice_bands(z_min, z_max)
    profile, floor_z, profile_weights = None, 0.0, None
    if args.profile:
        profile = load_profile(args.profile)
        if profile.get("md5") and profile["md5"] != map_md5:
            ap.error(f"--profile {args.profile} was computed for another map "
                     f"(md5 {profile['md5'][:8]} vs {map_md5[:8]})")
        key = "bands" if args.profile_bands == "auto" else "bands_stock"
        slice_bands = [(float(lo), float(hi)) for lo, hi in profile[key]]
        profile_weights = profile.get(
            "weights_blockcv_adaptive" if args.profile_bands == "auto" else "weights_blockcv_stock")
        floor_z = float(profile.get("floor_z", 0.0) or 0.0)
        if args.profile_nms:
            args.nms_radius_m = float(profile["nms_radius_m"])
        if args.profile_k:
            args.k = int(profile["k_suggested"])
    if args.band_weights == "legacy":
        slice_weights = BAND_WEIGHTS_LEGACY
    elif args.band_weights == "new":
        slice_weights = BAND_WEIGHTS_NEW
    elif args.band_weights == "profile":
        if profile_weights is None:
            ap.error("--band-weights profile needs --profile with weights_blockcv_*")
        slice_weights = [float(w) for w in profile_weights]
    else:
        slice_weights = [float(v) for v in args.band_weights.split(",")]
    if len(slice_weights) != len(slice_bands):
        ap.error(f"--band-weights needs {len(slice_bands)} values, "
                  f"got {len(slice_weights)}")
    if args.gicp_cov_radius == "profile":
        if profile is None or not profile.get("nn_spacing_m"):
            ap.error("--gicp-cov-radius profile needs --profile with nn_spacing_m")
        gicp_cov_radius = 3.0 * float(profile["nn_spacing_m"])
    else:
        gicp_cov_radius = float(args.gicp_cov_radius)

    scenario_ids = sorted(d for d in os.listdir(args.scenarios)
                           if os.path.isdir(os.path.join(args.scenarios, d)))

    # cap the 70 m lidar range so small maps still leave room for the correlation search
    lidar_range_m = 70.0
    if args.range_from_calib:
        with open(os.path.join(args.scenarios, scenario_ids[0], "calib.json")) as f:
            lidar_range_m = float(json.load(f)["lidar"]["range_max_m"])
    # --extent-cap: the stock cap (min(L,W)/2.5) truncates the 70 m scan to
    # 39.4 m on the dev map and to 16 m on a 1000 x 40 m strip
    if args.extent_cap == "min":
        query_half_extent_m = min(lidar_range_m + 5.0, min(length, width) / 2.5)
    elif args.extent_cap == "max":
        query_half_extent_m = min(lidar_range_m + 5.0, max(length, width) / 2.5)
    else:
        query_half_extent_m = lidar_range_m + 5.0

    # --coarse-cell
    if args.coarse_cell == "auto":
        coarse_res = max(COARSE_RESOLUTION_M, max(length, width) / 256.0)
        coarse_res = float(np.ceil(coarse_res / RESOLUTION_M) * RESOLUTION_M)
    else:
        coarse_res = float(args.coarse_cell)
        if abs(coarse_res / RESOLUTION_M - round(coarse_res / RESOLUTION_M)) > 1e-9:
            ap.error("--coarse-cell must be a multiple of 0.25 m")
    # --band-reweight needs the map's per-band point fractions from the profile
    band_expected_frac = None
    if args.band_reweight == "scan":
        if profile is None:
            ap.error("--band-reweight scan needs --profile")
        stats = profile["band_stats_adaptive" if args.profile_bands == "auto" else "band_stats_stock"]
        n = np.array([float(b["n_points"]) for b in stats])
        band_expected_frac = (n / n.sum()).tolist()
    alias_periods = None
    if args.alias_lambda is not None:
        if profile is None:
            ap.error("--alias-lambda needs --profile")
        alias_periods = [float(p) for p in profile.get("periods_x_m", []) + profile.get("periods_y_m", [])
                         if float(p) >= 3.0]
    distinct_grid = None
    if args.distinct_lambda is not None:
        if profile is None or not profile.get("distinct_grid"):
            ap.error("--distinct-lambda needs --profile with distinct_grid (re-run map_precompute)")
        distinct_grid = np.asarray(profile["distinct_grid"], dtype=np.float32)
    residual_window = None
    if args.match_from_residual:
        residual_window = [float(v) for v in args.match_from_residual.split(",")]
        if len(residual_window) != 3:
            ap.error("--match-from-residual needs FIT,LO,HI")

    map_cache_file = None
    if args.map_cache:
        os.makedirs(args.map_cache, exist_ok=True)
        map_cache_file = os.path.join(args.map_cache, f"{map_md5}.shifted.f64.npy")
        if not os.path.exists(map_cache_file):
            tmp = map_cache_file + f".{os.getpid()}.tmp.npy"
            np.save(tmp, np.ascontiguousarray(map_points - np.array([x_min, y_min, 0.0]),
                                              dtype=np.float64))
            os.replace(tmp, map_cache_file)

    # --cov-cache: build the whole-map covariances ONCE here, in the parent,
    # before any worker exists. Otherwise every worker computes the same 47 s
    # estimate on a cold start (8x the CPU, one KD-tree transient per worker;
    # H31). Same estimator on the same float64 points, so the file is identical
    # to the one a worker would have written.
    precompute_sec = 0.0
    if args.cov_cache and args.map_cov == "global":
        cov_file = cov_cache_path(args.cov_cache, map_md5, args.gicp_cov, args.gicp_knn,
                                  gicp_cov_radius, "f64" if args.cov_cache_f64 else "f32")
        if not os.path.exists(cov_file):
            t0 = time.time()
            full = o3d.geometry.PointCloud()
            full.points = o3d.utility.Vector3dVector(
                np.ascontiguousarray(map_points - np.array([x_min, y_min, 0.0]), dtype=np.float64))
            attach_cov_model(full, args.gicp_cov, cov_search_param(args.gicp_knn, gicp_cov_radius))
            attr = (np.asarray(full.covariances) if args.gicp_cov == "raw" else np.asarray(full.normals))
            if args.gicp_cov == "raw" and not args.cov_cache_f64:
                attr = pack_cov(attr)
            os.makedirs(args.cov_cache, exist_ok=True)
            tmp = cov_file + f".{os.getpid()}.tmp.npy"
            np.save(tmp, attr)
            os.replace(tmp, cov_file)
            del full, attr
            precompute_sec = time.time() - t0
            print(f"precompute: whole-map {args.gicp_cov} covariances (knn {args.gicp_knn}) -> "
                  f"{cov_file} in {precompute_sec:.1f}s (once per map)")

    n_points = map_points.shape[0]
    nx_est = int(np.ceil(length / RESOLUTION_M)) * int(np.ceil(width / RESOLUTION_M))
    if args.workers == "auto":
        # per-worker footprint: private map copy unless memory-mapped, band
        # grids + padded FFTs (~4x the grid), covariances if global and not
        # cached (24 B/point packed), plus ~0.4 GB of interpreter/open3d
        cov_gb = 0.0
        if args.map_cov == "global":
            cov_gb = (72 if not args.cov_cache else 24) * n_points / 1e9
        cache_hit_expected = bool(args.cov_cache) and os.path.exists(cov_cache_path(
            args.cov_cache, map_md5, args.gicp_cov, args.gicp_knn, gicp_cov_radius,
            "f64" if args.cov_cache_f64 else "f32"))
        per_worker_gb = 0.4 + (0.0 if map_cache_file else 24 * n_points / 1e9) \
            + 4 * 4 * 5 * nx_est / 1e9 + cov_gb \
            + ((64 * n_points / 1e9) if (args.map_cov == "global" and not cache_hit_expected) else 0.0)  # KD-tree transient
        avail = mem_available_gb() or 8.0
        by_ram = max(1, int(avail / per_worker_gb))
        by_cpu = max(1, int(0.6 * (os.cpu_count() or 1)))
        workers = min(by_ram, by_cpu)
        print(f"workers auto: {workers} (cpu cap {by_cpu}, ram {avail:.1f} GB / "
              f"{per_worker_gb:.2f} GB per worker -> {by_ram})")
    else:
        w = int(args.workers)
        workers = w if w > 0 else (os.cpu_count() or 1)
    workers = max(1, min(workers, len(scenario_ids)))

    opts = dict(k=args.k, nms_radius_m=args.nms_radius_m, lam=args.lam,
                crop_radius_m=args.crop_radius_m, match_schedule=match_schedule,
                icp_iters=args.icp_iters, gicp_cov=args.gicp_cov, gicp_knn=args.gicp_knn,
                gicp_cov_radius=gicp_cov_radius, gicp_epsilon=args.gicp_epsilon,
                map_cov=args.map_cov, icp_voxel_m=args.icp_voxel_m,
                robust_kernel=args.robust_kernel, kernel_scale=args.kernel_scale,
                band_z_shift=args.band_z_shift, floor_index=args.floor_index,
                fast_fft=args.fast_fft,
                # gicp_v2
                lazy_k=args.lazy_k, cov_cache=args.cov_cache, cov_cache_f64=args.cov_cache_f64,
                map_md5=map_md5, batch_bands=args.batch_bands,
                coarse_to_fine=args.coarse_to_fine, coarse_per_heading=args.coarse_per_heading,
                auto_sensor_height=args.auto_sensor_height, floor_z=floor_z,
                z_source=args.z_source,
                rig_calib=args.rig_calib, gravity_align=args.gravity_align,
                map_cache_file=map_cache_file, crop_index=args.crop_index,
                preslice=args.preslice_bands,
                coarse_res=coarse_res, yaw_step_coarse_deg=args.yaw_coarse_deg,
                yaw_step_deg=args.yaw_step_deg,
                coarse_tile_m=args.coarse_tile_m,
                band_reweight=(args.band_reweight == "scan"), band_expected_frac=band_expected_frac,
                farclip_fallback=args.farclip_fallback, alias_lambda=args.alias_lambda,
                alias_periods=alias_periods, alias_min_pct=args.alias_min_pct,
                residual_window=residual_window,
                distinct_lambda=args.distinct_lambda, distinct_thresh=args.distinct_thresh,
                distinct_grid=distinct_grid,
                distinct_block_m=float((profile or {}).get("distinct_block_m", 20.0) or 20.0),
                refine=args.refine, hybrid_tau=args.hybrid_tau, hybrid_nn=args.hybrid_nn,
                hybrid_gm=args.hybrid_gm,
                dump_candidates=args.dump_candidates)
    init_args = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
                 query_half_extent_m, args.scenarios, opts)

    print(f"{len(scenario_ids)} scenarios, k={args.k}, nms={args.nms_radius_m} m, "
          f"lambda={args.lam}, band_weights={args.band_weights}, gicp_cov={args.gicp_cov}, "
          f"knn={args.gicp_knn}, eps={args.gicp_epsilon}, map_cov={args.map_cov}, "
          f"match={match_schedule}, "
          f"voxel={args.icp_voxel_m}, {workers} workers")
    if any([profile, args.lazy_k, args.cov_cache, args.batch_bands, args.coarse_to_fine,
            args.auto_sensor_height, args.range_from_calib]):
        print(f"gicp_v2: lazy_k={args.lazy_k} cov_cache={args.cov_cache} "
              f"batch_bands={args.batch_bands} coarse_to_fine={args.coarse_to_fine} "
              f"profile={args.profile} bands={[(round(a, 2), round(b, 2)) for a, b in slice_bands]} "
              f"weights={slice_weights} floor_z={floor_z} cov_radius={gicp_cov_radius} "
              f"auto_sensor_height={args.auto_sensor_height} z_source={args.z_source} "
              f"range={query_half_extent_m}")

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
    n_skipped_total = 0
    height_fits = {}
    cache_hit = None
    rss_worker_max = 0.0
    n_farclip, n_alias, per_scan_info, dumps = 0, 0, {}, {}
    for scenario_id, candidates, elapsed in results:
        cpu_sec_total += elapsed
        best = candidates[0]
        # constant map-frame correction: subtracted at output only, so it
        # cannot influence search, refinement, or candidate ranking
        T = pose_matrix_from_xy_yaw(best["x"] + x_min - args.bias_x_m,
                                     best["y"] + y_min - args.bias_y_m, best["yaw"],
                                     z=best.get("z", SENSOR_HEIGHT_M))
        # --rig-calib / --gravity-align: the pose was estimated for the
        # aligned base frame; T_map_base = T_map_aligned . R_g (identity on dev)
        T = T @ best.get("Rg", np.eye(4))
        writer.add(scenario_id, T, weight=1.0, k=0)
        rss_worker_max = max(rss_worker_max, best.get("rss_mb", 0.0))
        overrode = best["peak_rank"] != 0
        n_overridden += overrode
        note = f"  <- OVERRODE fft argmax (peak {best['peak_rank']})" if overrode else ""
        inf = best.get("info") or {}
        if inf.get("farclip"):
            n_farclip += 1
            note += "  farclip->K10"
        if "alias" in inf:
            n_alias += 1
            note += f"  alias@{inf['alias']}m->lambda{args.alias_lambda}"
        if any(k in inf for k in ("band_mult", "windows", "far_frac", "alias", "distinct", "hybrid_polished")):
            per_scan_info[scenario_id] = inf
        if best.get("dump") is not None:
            dumps[scenario_id] = best["dump"]
        n_skipped_total += best.get("n_skipped", 0)
        if best.get("n_skipped"):
            note += f"  skipped {best['n_skipped']}"
        if best.get("cache_hit") is not None:
            cache_hit = best["cache_hit"]
        if "height_fit" in best:
            hf = best["height_fit"]
            height_fits[scenario_id] = hf
            note += (f"  h={hf['height_m']:.3f} tilt={hf['tilt_deg']:.2f} "
                     f"inl={hf['inlier_frac']:.2f}" + ("" if hf["ok"] else " FALLBACK"))
        print(f"{scenario_id}: pose=({best['x'] + x_min:.2f}, {best['y'] + y_min:.2f}, "
              f"yaw={np.degrees(best['yaw']):.1f}deg) fft_pct={best['fft_pct']:.4f} "
              f"icp_fitness={best['icp_fitness']:.3f} blended={best['blended']:.3f} "
              f"({elapsed:.1f}s){note}")

    writer.write()
    write_submission_meta(
        args.out + ".meta.json", method_name="gloc_pipeline_gicp_v2",
        runtime_sec_total=time.time() - t_start,
        params={"k": args.k, "nms_radius_m": args.nms_radius_m, "lambda": args.lam,
                "crop_radius_m": args.crop_radius_m,
                "match_dist_m": match_schedule[-1], "match_schedule": match_schedule,
                "icp_iters": args.icp_iters, "icp_solver": "gicp",
                "gicp_cov": args.gicp_cov, "gicp_knn": args.gicp_knn,
                "gicp_cov_radius": gicp_cov_radius, "gicp_epsilon": args.gicp_epsilon,
                "map_cov": args.map_cov, "icp_voxel_m": args.icp_voxel_m,
                "robust_kernel": args.robust_kernel, "kernel_scale": args.kernel_scale,
                "band_z_shift": args.band_z_shift,
                "lazy_k": args.lazy_k, "lazy_k_skipped_total": n_skipped_total,
                "rig_calib": args.rig_calib, "gravity_align": args.gravity_align,
                "extent_cap": args.extent_cap, "map_cache": args.map_cache,
                "crop_index": args.crop_index, "preslice_bands": args.preslice_bands,
                "coarse_cell": args.coarse_cell, "coarse_res_m": coarse_res,
                "yaw_coarse_deg": args.yaw_coarse_deg, "coarse_tile_m": args.coarse_tile_m,
                "band_reweight": args.band_reweight, "band_expected_frac": band_expected_frac,
                "farclip_fallback": args.farclip_fallback, "n_farclip": n_farclip,
                "alias_lambda": args.alias_lambda, "alias_periods": alias_periods, "n_alias": n_alias,
                "match_from_residual": args.match_from_residual,
                "distinct_lambda": args.distinct_lambda, "distinct_thresh": args.distinct_thresh,
                "refine": args.refine, "hybrid_tau": args.hybrid_tau,
                "per_scan_info": per_scan_info or None,
                "candidates": dumps or None,
                "peak_rss_mb_worker_max": round(rss_worker_max, 1),
                "peak_rss_mb_parent": round(peak_rss_mb(), 1),
                "peak_rss_mb_total_est": round(peak_rss_mb() + workers * rss_worker_max, 1),
                "cov_cache": args.cov_cache, "cov_cache_f64": args.cov_cache_f64,
                "cov_cache_hit": cache_hit, "map_md5": map_md5,
                "precompute_sec_parent": round(precompute_sec, 1),
                "batch_bands": args.batch_bands, "coarse_to_fine": args.coarse_to_fine,
                "coarse_per_heading": args.coarse_per_heading,
                "profile": args.profile, "profile_bands": args.profile_bands if args.profile else None,
                "slice_bands": [[float(a), float(b)] for a, b in slice_bands],
                "floor_z": floor_z, "auto_sensor_height": args.auto_sensor_height,
                "z_source": args.z_source, "height_fits": height_fits or None,
                "height_fallbacks": sorted(k for k, v in height_fits.items() if not v["ok"]) or None,
                "range_from_calib": args.range_from_calib,
                "query_half_extent_m": query_half_extent_m,
                "bias_x_m": args.bias_x_m, "bias_y_m": args.bias_y_m,
                "x_min": float(x_min), "y_min": float(y_min),
                "band_weights": args.band_weights, "slice_weights": slice_weights,
                "fast_fft": args.fast_fft, "floor_index": args.floor_index,
                "select": "fft_pct + lambda*icp_fitness",
                "resolution_m": RESOLUTION_M, "yaw_step_deg": args.yaw_step_deg,
                "workers": workers, "cpu_sec_total": cpu_sec_total},
        n_scenarios=len(scenario_ids),
    )
    print(f"wrote {args.out} ({len(scenario_ids)} scenarios; "
          f"the blend overrode the FFT argmax in {n_overridden}; "
          f"lazy-k skipped {n_skipped_total} refinements)")


if __name__ == "__main__":
    main()
