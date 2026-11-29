#!/usr/bin/env python3
"""Self-contained global-localization pipeline, v3: scan -> submission.

FALLBACK SUBMISSION (anonymous evaluation set): this is the robustness
fallback to tools/gloc_pipeline_gicp_v2.py (the primary). Same contract:
map and scenarios are pure arguments (no dev-specific paths), the company
replaces the map, runs the code, and generates the CSV. Exact command:

    python tools/gloc_pipeline_v3.py \
        --scenarios <TEST_SCENARIOS>/A --map <TEST_MAP>.pcd \
        --out <SUBMISSION>.csv --workers 8 \
        --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.1 \
        --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 \
        --icp-solver open3d --band-z-shift --band-weights legacy --bias-x-m 0

Output is the same 14-token CSV (<scenario_id> <k> <weight> <12 pose values,
row-major 3x4 T_map_base>). Rationale for the pairing, and the map-size
adaptation note (--extent-cap min), are in gloc_pipeline_gicp_v2.py's
SUBMISSION CONTRACT and reports/GREAT_TEST_REPORT.md.

v3 = tools/gloc_pipeline_v2.py plus the map-agnostic add-ons of
docs/MAP_AGNOSTIC.md. Every one of them is OFF by default, and with all of
them off this file reproduces v2 byte-for-byte (the acceptance test):

    --profile map/<stem>.profile.json   bands (and, with --band-weights profile,
                                        weights; with --profile-nms / --profile-k,
                                        the NMS radius and K) come from the
                                        map's precomputed profile
                                        (tools/map_precompute.py) instead of
                                        fixed fractions and hand-set constants
    --auto-sensor-height                per scan: fit the floor plane in the scan
                                        and use the measured sensor height for
                                        the band shift, ICP's init z and the
                                        output z, instead of SENSOR_HEIGHT_M
    --range-from-calib                  query extent from calib.json's
                                        lidar.range_max_m instead of the literal 75
    --batch-bands                       one inverse FFT per heading (weighted sum
                                        of the band products in the Fourier
                                        domain) instead of one per band
    --coarse-to-fine N                  1.0 m coarse FFT search over every
                                        heading, then exact re-scoring of the top
                                        N candidates at 0.25 m in a local window
                                        (no fine whole-map FFT at all)

Generalisation / efficiency fixes (docs/SUBMISSION_PLAN.md section 2), also
all off by default and byte-identical to off on the dev rig where noted:
    --rig-calib            apply calib.json T_base_lidar; output T_map_base (identity on dev)
    --gravity-align        rotate so calib.json gravity_in_base is -z (identity on dev)
    --extent-cap min|max|none   the query half-extent cap (stock 'min' = 39.4 m on dev)
    --map-cache DIR        memory-mapped shared map instead of a copy per worker (identical)
    --crop-index           bucket index for the ICP crop (same points, same order; identical)
    --preslice-bands       slice bands once per scan, not once per heading (identical)
    --map-normals global --normals-cache DIR   whole-map normals once, sliced per crop
                           (cache hit == miss; a numerical tie with per-crop, not identity)
    --workers auto         workers from cores (60 %) and available RAM
    peak RSS (worker max, parent, total estimate) is written to the meta sidecar

v2 = tools/gloc_pipeline.py (the validated 99.9381 pipeline) plus the three
ideas from docs/slight_refinement.md that had never been tested here:

    --icp-solver gicp     generalized ICP with KNN(20) covariances
    --icp-voxel-m 0.12    voxel-downsample the scan for ICP only
    --band-weights 1,1,2,2,1   an arbitrary band-weight vector

tools/gloc_pipeline.py and tools/gloc_pipeline_v2.py are deliberately left
untouched; with everything at its defaults this file reproduces them
byte-for-byte, which is the acceptance test for every experiment run through it.

Combines the fixes from docs/GLoc-Report-10-9-26.docx (floor()-based BEV
rasterization instead of truncation-toward-zero, a faster real-FFT
correlation path, and re-weighted height bands that favour the mid-height
rack/HVAC bands over floor/ceiling) with the existing top-K / ICP / blended
peak-selection method (see tools/bbs_blend.py, read for structure only --
this file imports nothing from it).

Two "legacy" flags reproduce the exact numerics of the original bl_bbs
baseline (baselines/bl_bbs/run.py + baselines/common/bev.py) bit-for-bit,
which is the acceptance test for this file:

    python tools/gloc_pipeline_v3.py --scenarios scenarios/dev/A \\
        --map map/prior_map.pcd --out /tmp/rung0.txt --workers 8 \\
        --no-fast-fft --no-floor-index --crop-radius-m 5 --match-dist-m 0.3 \\
        --band-weights legacy --lambda 0 --k 1
    diff /tmp/rung0.txt out/sub_bbs.txt && echo "RUNG 0 BYTE-IDENTICAL"

The default flags (fast FFT on, floor-indexed rasterization on, new band
weights, k=5 blended peak selection) are the improved pipeline:

    python tools/gloc_pipeline_v3.py --scenarios scenarios/dev/A \\
        --map map/prior_map.pcd --out submission.txt

Only imports from the stdlib, numpy, scipy, open3d, and baselines/common/*
-- see the module docstring constraints in the task this file was written
against; nothing else in tools/ is touched.
"""

import argparse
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
COARSE_RESOLUTION_M = 1.0  # --coarse-to-fine: cell size of the coarse pass
FINE_WINDOW_CELLS = 8      # --coarse-to-fine: +/- fine cells re-scored around a coarse peak
FLOOR_FIT_MAX_RANGE_M = 12.0   # --auto-sensor-height: floor points are taken within this range
FLOOR_FIT_MIN_INLIERS = 300      # absolute count; a fraction would depend on the rig height
FLOOR_FIT_MIN_NZ = 0.98


def refine_pose(scan_local, map_points, init_x, init_y, init_yaw, init_z=0.0,
                 max_correspondence_dist=0.3, max_iterations=30,
                 normal_radius=NORMAL_RADIUS_M, normal_max_nn=NORMAL_MAX_NN,
                 robust_kernel="none", kernel_scale=0.05, gicp=False, want_z=False,
                 map_normals=None):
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
    elif map_normals is not None:
        # --map-normals global: the whole-map estimate sliced to this crop
        # (every point keeps its real neighbourhood, including at the crop edge)
        map_pcd.normals = o3d.utility.Vector3dVector(np.array(map_normals, dtype=np.float64))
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
        if want_z:
            return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness, T[2, 3]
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
    if want_z:
        return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness, T[2, 3]
    return T[0, 3], T[1, 3], float(np.arctan2(T[1, 0], T[0, 0])), result.fitness

# build_slice_bands(z_min, z_max) returns 5 bands and, as a side effect of
# its own default, the legacy weighting below -- we always override its
# returned weights with one of these two, chosen by --band-weights, rather
# than editing common/bev.py.
BAND_WEIGHTS_NEW = [1.0, 2.0, 2.0, 1.0, 1.0]
BAND_WEIGHTS_LEGACY = [1.0, 1.0, 1.0, 2.0, 2.0]   # what build_slice_bands returns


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
# Map-agnostic add-ons (docs/MAP_AGNOSTIC.md). Nothing here runs unless its
# flag is on.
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
                          yaw_step_coarse_deg=YAW_STEP_DEG):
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
    for yaw in yaws:
        rotated = rotate_points_2d(scan, yaw) if subsets is None else None
        combined = np.zeros((cnx, cny), dtype=np.float32)
        for b, ((z_lo, z_hi), (map_f, map_shape), w) in enumerate(zip(slice_bands, coarse_ffts, slice_weights)):
            pts = rotated if subsets is None else rotate_points_2d(subsets[b], yaw)
            query_grid = rasterize_slice(pts, -query_half_extent_m, -query_half_extent_m,
                                          2 * query_half_extent_m, 2 * query_half_extent_m,
                                          coarse_res, z_lo, z_hi, floor_index=floor_index)
            full_corr, (qnx, qny) = correlate_translation_full_precomputed(
                query_grid, map_f, map_shape, fast_fft=fast_fft)
            combined += w * reference_point_scores(full_corr, qnx, qny, cref_px, cref_px, cnx, cny)
        for ci, cj in nms_peaks(combined, per_heading, coarse_sep):
            coarse.append((float(combined[ci, cj]), ci, cj, float(yaw)))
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
# Per-scenario pipeline
# --------------------------------------------------------------------------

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


def run_scenario(scan, map_shifted, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                  query_half_extent_m, k, min_sep_cells, lam, crop_radius_m, match_dist_m,
                  normal_radius, normal_max_nn, icp_iters, robust_kernel, kernel_scale,
                  floor_index, fast_fft, icp_solver, icp_voxel_m, band_z_shift,
                  sensor_z=SENSOR_HEIGHT_M, batch_bands=False, c2f=None, z_source="fixed",
                  lazy_k=False, extras=None):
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
    # v3: sensor_z is the sensor's map-frame height -- SENSOR_HEIGHT_M unless
    # --auto-sensor-height measured it (plus the profile's floor_z). It is the
    # band shift, ICP's init z and the output z alike.
    extras = extras or {}
    preslice = bool(extras.get("preslice"))
    crop_index = extras.get("crop_index")
    map_normals = extras.get("map_normals")
    scan_bands = scan
    if band_z_shift:
        scan_bands = scan.copy()
        scan_bands[:, 2] += sensor_z
    info = {}
    # --band-reweight scan (docs/SUBMISSION_PLAN.md section 6, item 5): a band
    # nearly empty in THIS scan votes with noise; scale its weight by its share
    # of the scan relative to the map's share (profile), clipped to [0.1, 1]
    if extras.get("band_reweight") and extras.get("band_expected_frac") is not None:
        z = scan_bands[:, 2]
        counts = np.array([np.sum((z >= lo) & (z < hi)) for lo, hi in slice_bands], dtype=float)
        frac = counts / max(1.0, counts.sum())
        ratio = frac / np.maximum(np.asarray(extras["band_expected_frac"]), 1e-6)
        ratio = ratio / max(1e-6, float(np.median(ratio)))
        mult = np.clip(ratio, 0.1, 1.0)
        slice_weights = [w * m for w, m in zip(slice_weights, mult)]
        info["band_mult"] = [round(float(m), 3) for m in mult]
    if c2f is not None:
        peaks, yaw = search_coarse_to_fine(
            scan_bands, c2f["coarse_ffts"], c2f["cnx"], c2f["cny"], c2f["cref_px"],
            c2f["fine_grids"], c2f["fine_means"], nx, ny, ref_px, slice_bands, slice_weights,
            query_half_extent_m, k, min_sep_cells, floor_index, fast_fft,
            c2f["n_candidates"], c2f["per_heading"], preslice=preslice,
            coarse_res=c2f.get("coarse_res", COARSE_RESOLUTION_M),
            yaw_step_coarse_deg=c2f.get("yaw_step_coarse_deg", YAW_STEP_DEG))
    else:
        peaks, yaw = search_topk(scan_bands, map_ffts, nx, ny, ref_px, slice_bands, slice_weights,
                                  query_half_extent_m, k, min_sep_cells, floor_index, fast_fft,
                                  batch_bands=batch_bands, preslice=preslice)
        peaks = [(i, j, sc, yaw) for i, j, sc in peaks]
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
    best_blended = -np.inf
    for rank, (i, j, fft_score, yaw) in enumerate(peaks):
        gx, gy = i * RESOLUTION_M, j * RESOLUTION_M
        fft_pct = fft_score / peak0_score if peak0_score else 0.0
        # --lazy-k (H27): fitness is at most 1, so a candidate whose ceiling
        # fft_pct + lambda cannot beat the best blended score so far can never
        # be selected -- skip its refinement. Exact; at lambda 0 only rank 0.
        if lazy_k and fft_pct + lam <= best_blended:
            candidates.append({
                "peak_rank": rank, "x": gx, "y": gy, "yaw": yaw, "fft_score": fft_score,
                "fft_pct": fft_pct, "icp_fitness": 0.0, "blended": -np.inf,
                "z": sensor_z if z_source == "floor" else SENSOR_HEIGHT_M, "skipped": True,
            })
            continue
        if crop_index is not None:
            local_map, local_idx = crop_with_index(map_shifted, gx, gy, crop_radius_m, crop_index)
        else:
            local_map, local_idx = crop_map_near(map_shifted, gx, gy, crop_radius_m), None
        local_normals = None
        if map_normals is not None:
            if local_idx is None:
                d2 = (map_shifted[:, 0] - gx) ** 2 + (map_shifted[:, 1] - gy) ** 2
                local_idx = np.nonzero(d2 <= crop_radius_m ** 2)[0]
            local_normals = map_normals[local_idx]
        if local_map.shape[0] > MIN_CROP_POINTS:
            out_z = sensor_z if z_source == "floor" else SENSOR_HEIGHT_M
            if icp_solver in ("open3d", "gicp"):
                # (the H10/H11 hand-written solver variants -- 3-DoF, normal-space
                # and band weights, symmetric objective, IRLS kernels -- were all
                # measured null or worse and live on in tools/gloc_pipeline.py only)
                # match_dist_m may be a schedule (e.g. [0.3, 0.1]): each window
                # starts from the previous window's pose. A one-element schedule
                # is the plain single call. Schedules absorb a search peak that
                # sits one BEV cell (0.25 m) off, which a 0.1 m window cannot.
                rx, ry, ryaw, icp_z = gx, gy, yaw, sensor_z
                for md in match_dist_m:
                    rx, ry, ryaw, fitness, icp_z = refine_pose(scan_icp, local_map, rx, ry, ryaw,
                                                         init_z=icp_z, want_z=True,
                                                         max_correspondence_dist=md,
                                                         max_iterations=icp_iters,
                                                         normal_radius=normal_radius,
                                                         normal_max_nn=normal_max_nn,
                                                         robust_kernel=robust_kernel,
                                                         kernel_scale=kernel_scale,
                                                         gicp=(icp_solver == "gicp"),
                                                         map_normals=local_normals)
                if z_source == "icp":
                    out_z = float(icp_z)
            else:
                raise ValueError(f"unknown --icp-solver {icp_solver!r}")
        else:
            # too little local geometry to refine against; keep the grid
            # pose and score it as an unmatched candidate
            rx, ry, ryaw, fitness = gx, gy, yaw, 0.0
            out_z = sensor_z if z_source == "floor" else SENSOR_HEIGHT_M

        blended = fft_pct + lam * fitness
        best_blended = max(best_blended, blended)
        candidates.append({
            "peak_rank": rank,
            "x": rx,
            "y": ry,
            "yaw": ryaw,
            "fft_score": fft_score,
            "fft_pct": fft_pct,
            "icp_fitness": fitness,
            "blended": blended,
            "z": out_z,
            "skipped": False,
        })

    candidates.sort(key=lambda c: c["blended"], reverse=True)
    candidates[0]["info"] = info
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
                  icp_iters, robust_kernel, kernel_scale, icp_solver, icp_voxel_m, band_z_shift,
                  auto_sensor_height=False, floor_z=0.0, batch_bands=False,
                  c2f_n=0, c2f_per_heading=10, z_source="fixed", lazy_k=False, extras=None):
    extras = dict(extras or {})
    global YAW_STEP_DEG
    YAW_STEP_DEG = extras.get("yaw_step_deg", YAW_STEP_DEG)
    if extras.get("map_cache_file"):
        # --map-cache: the parent wrote the shifted float64 map once; workers
        # map the same file read-only and share its pages instead of each
        # parsing the PCD and holding a private copy
        map_shifted = np.load(extras["map_cache_file"], mmap_mode="r")
    else:
        map_shifted = np.asarray(o3d.io.read_point_cloud(map_path).points) - np.array([x_min, y_min, 0.0])
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M, z_lo, z_hi,
                                  floor_index=floor_index)
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    c2f = None
    if c2f_n > 0:
        # coarse-to-fine keeps the fine grids (for exact local re-scoring) and
        # FFTs only the coarse ones; the fine whole-map FFTs are never built
        coarse_res = extras.get("coarse_res", COARSE_RESOLUTION_M)
        coarse_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, coarse_res,
                                         z_lo, z_hi, floor_index=floor_index)
                        for z_lo, z_hi in slice_bands]
        cnx, cny = coarse_grids[0].shape
        cqn = max(1, int(np.ceil(2 * query_half_extent_m / coarse_res)))
        c2f = dict(coarse_ffts=[precompute_map_fft(g, cqn, cqn, fast_fft=fast_fft)
                                for g in coarse_grids],
                   cnx=cnx, cny=cny, cref_px=int(round(query_half_extent_m / coarse_res)),
                   coarse_res=coarse_res, yaw_step_coarse_deg=extras.get("yaw_step_coarse_deg", YAW_STEP_DEG),
                   fine_grids=[g.astype(np.uint8) for g in map_grids],
                   fine_means=[float(g.mean(dtype=np.float32)) for g in map_grids],
                   n_candidates=c2f_n, per_heading=c2f_per_heading)
        map_ffts = None
    else:
        map_ffts = [precompute_map_fft(g, qn, qn, fast_fft=fast_fft) for g in map_grids]
    if extras.get("crop_index"):
        extras["crop_index"] = build_crop_index(map_shifted)
    else:
        extras["crop_index"] = None
    extras["map_normals"] = None
    extras["normals_cache_hit"] = None
    if extras.get("map_normals_global"):
        # --map-normals global: one estimate over the whole map per worker (or a
        # cache hit), sliced per crop. Same estimator and parameters as the
        # per-crop path; float64 so a cache hit equals the in-memory estimate.
        cache = extras.get("normals_cache_file")
        if cache and os.path.exists(cache):
            extras["map_normals"] = np.load(cache, mmap_mode="r")
            extras["normals_cache_hit"] = True
        else:
            full = o3d.geometry.PointCloud()
            full.points = o3d.utility.Vector3dVector(np.array(map_shifted, dtype=np.float64))  # copy: memmap is read-only
            full.estimate_normals(search_param=o3d.geometry.KDTreeSearchParamHybrid(
                radius=normal_radius, max_nn=normal_max_nn))
            normals = np.asarray(full.normals)
            if cache:
                os.makedirs(os.path.dirname(cache), exist_ok=True)
                tmp = cache + f".{os.getpid()}.tmp.npy"
                np.save(tmp, normals)
                os.replace(tmp, cache)
                normals = np.load(cache, mmap_mode="r")
            extras["map_normals"] = normals
            extras["normals_cache_hit"] = False
    _CTX.update(auto_sensor_height=auto_sensor_height, floor_z=floor_z,
                batch_bands=batch_bands, c2f=c2f, z_source=z_source, lazy_k=lazy_k,
                extras=extras)
    _CTX.update(scenarios=scenarios, map_shifted=map_shifted, x_min=x_min, y_min=y_min,
                slice_bands=slice_bands, slice_weights=slice_weights, nx=nx, ny=ny,
                ref_px=ref_px, map_ffts=map_ffts, query_half_extent_m=query_half_extent_m,
                k=k, min_sep_cells=max(1, int(round(nms_radius_m / RESOLUTION_M))), lam=lam,
                crop_radius_m=crop_radius_m, match_dist_m=match_dist_m,
                normal_radius=normal_radius, normal_max_nn=normal_max_nn, icp_iters=icp_iters,
                robust_kernel=robust_kernel, kernel_scale=kernel_scale,
                floor_index=floor_index, fast_fft=fast_fft,
                icp_solver=icp_solver, icp_voxel_m=icp_voxel_m,
                band_z_shift=band_z_shift)


def _run_one(scenario_id):
    c = _CTX
    t0 = time.time()
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(c["scenarios"], scenario_id, "lidar.pcd")).points)
    ex = c["extras"]
    Rg = np.eye(4)
    if ex.get("rig_calib") or ex.get("gravity_align"):
        T_bl, g = load_calib(os.path.join(c["scenarios"], scenario_id, "calib.json"))
        scan, Rg = rig_align(scan, T_bl, g, ex.get("rig_calib", False), ex.get("gravity_align", False))
    sensor_z, height_info = SENSOR_HEIGHT_M, None
    if c["auto_sensor_height"]:
        h, tilt, frac, ok = estimate_sensor_height(scan)
        height_info = {"height_m": h, "tilt_deg": tilt, "inlier_frac": frac, "ok": ok}
        sensor_z = (h if ok else SENSOR_HEIGHT_M) + c["floor_z"]
    candidates = run_scenario(scan, c["map_shifted"], c["map_ffts"], c["nx"], c["ny"],
                               c["ref_px"], c["slice_bands"], c["slice_weights"],
                               c["query_half_extent_m"], c["k"], c["min_sep_cells"],
                               c["lam"], c["crop_radius_m"], c["match_dist_m"],
                               c["normal_radius"], c["normal_max_nn"], c["icp_iters"],
                               c["robust_kernel"], c["kernel_scale"],
                               c["floor_index"], c["fast_fft"],
                               c["icp_solver"], c["icp_voxel_m"], c["band_z_shift"],
                               sensor_z=sensor_z, batch_bands=c["batch_bands"], c2f=c["c2f"],
                               z_source=c["z_source"], lazy_k=c["lazy_k"], extras=ex)
    if height_info is not None:
        candidates[0]["height_fit"] = height_info
    candidates[0]["n_skipped"] = sum(1 for cand in candidates if cand.get("skipped"))
    candidates[0]["Rg"] = Rg
    candidates[0]["rss_mb"] = peak_rss_mb()
    if ex.get("dump_candidates"):
        candidates[0]["dump"] = [
            {"rank": cand["peak_rank"], "x": round(float(cand["x"]), 4), "y": round(float(cand["y"]), 4),
             "yaw": round(float(cand["yaw"]), 6), "fft_pct": round(float(cand["fft_pct"]), 5),
             "fitness": round(float(cand["icp_fitness"]), 4),
             "blended": (None if not np.isfinite(cand["blended"]) else round(float(cand["blended"]), 5)),
             "skipped": bool(cand.get("skipped"))}
            for cand in candidates]
    candidates[0]["normals_cache_hit"] = ex.get("normals_cache_hit")
    return scenario_id, candidates, time.time() - t0


def main():
    ap = argparse.ArgumentParser(
        description="Global localization pipeline: scan -> submission "
                    "(fixed rasterization/FFT + blended top-K ICP selection, "
                    "with a legacy mode bit-exact to the original bl_bbs baseline).")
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
    ap.add_argument("--icp-solver", choices=["open3d", "gicp"], default="open3d",
                    help="refinement: open3d point-to-plane ICP (default; the production "
                         "refiner with --robust-kernel gm) or open3d generalized ICP with "
                         "raw KNN(20) covariances (H14 form; the tuned GICP lives in "
                         "tools/gloc_pipeline_gicp_v2.py). The H10/H11 custom solver "
                         "variants were removed from this file (all measured null or worse)")
    ap.add_argument("--band-z-shift", action=argparse.BooleanOptionalAction, default=False,
                    help="shift the scan by +SENSOR_HEIGHT_M before height-band slicing so "
                         "the sensor-frame scan is banded in the map frame (the stock bl_bbs "
                         "bug; bl_ga already does this). Correct setting is ON; default off "
                         "only to preserve byte-identity with earlier runs")
    ap.add_argument("--icp-voxel-m", type=float, default=0.0,
                    help="voxel size for downsampling the scan BEFORE refinement only; "
                         "the FFT search always uses the full scan. 0 = off (default); "
                         "docs/slight_refinement.md uses 0.12")
    ap.add_argument("--bias-x-m", type=float, default=0.0,
                    help="constant offset subtracted from the output x, in metres. "
                         "Every refinement variant tested lands ~+2.7 mm in world x on "
                         "all 40 dev scenarios (sign consistent 40/40), i.e. the map "
                         "frame is offset from the ground-truth frame. 0.002659 removes "
                         "it; default 0.0 leaves the output uncorrected")
    ap.add_argument("--bias-y-m", type=float, default=0.0,
                    help="same for y; no significant y bias was measured (default 0.0)")
    ap.add_argument("--match-dist-m", default=str(MATCH_DIST_M),
                     help=f"ICP max correspondence distance (default {MATCH_DIST_M}). v3: a "
                          "comma list is a coarse-to-fine schedule, e.g. 0.3,0.1 -- each "
                          "window starts from the previous one's pose (open3d/gicp "
                          "solvers; the custom solver uses the last value)")
    ap.add_argument("--band-weights", default="new",
                     help="height-band weighting: 'new' = [1,2,2,1,1] (default), "
                          "'legacy' = [1,1,1,2,2] (what build_slice_bands returns), "
                          "or 5 comma-separated numbers, e.g. 1,1,2,2,1")
    ap.add_argument("--fast-fft", action=argparse.BooleanOptionalAction, default=True,
                     help="use the real-FFT fast correlation path (default on)")
    ap.add_argument("--floor-index", action=argparse.BooleanOptionalAction, default=True,
                     help="use floor() for BEV cell indexing instead of legacy "
                          "truncation-toward-zero (default on)")
    # ---- v3 map-agnostic add-ons (docs/MAP_AGNOSTIC.md); all off by default
    ap.add_argument("--profile", default=None,
                    help="map profile JSON from tools/map_precompute.py. Supplies the "
                         "height bands (--profile-bands) and floor_z; with "
                         "--band-weights profile also the weights; with --profile-nms / "
                         "--profile-k also the NMS radius and K. Refused if its md5 "
                         "does not match --map")
    ap.add_argument("--profile-bands", choices=["auto", "stock"], default="auto",
                    help="which band set to take from the profile: 'auto' = the "
                         "histogram-derived bands, 'stock' = the five fixed-fraction "
                         "bands (default auto)")
    ap.add_argument("--profile-nms", action="store_true",
                    help="take --nms-radius-m from the profile's nms_radius_m")
    ap.add_argument("--profile-k", action="store_true",
                    help="take --k from the profile's k_suggested")
    ap.add_argument("--auto-sensor-height", action=argparse.BooleanOptionalAction, default=False,
                    help="fit the floor plane in each scan and use the measured sensor "
                         "height (+ the profile's floor_z) for the band shift, ICP init z "
                         "and the output z; falls back to SENSOR_HEIGHT_M per scan when the "
                         "fit fails and records the fits in the meta sidecar")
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
                    help="write the shifted float64 map once to DIR/<md5>.map.npy and let "
                         "every worker memory-map it (shared pages) instead of parsing the "
                         "PCD and holding a private copy")
    ap.add_argument("--crop-index", action=argparse.BooleanOptionalAction, default=False,
                    help="5 m bucket index for the ICP crop (same points, same order; the "
                         "linear pass over every map point per candidate grows with the map)")
    ap.add_argument("--preslice-bands", action=argparse.BooleanOptionalAction, default=False,
                    help="slice the scan into height bands once per scan instead of once per "
                         "heading (identical grids)")
    ap.add_argument("--map-normals", choices=["crop", "global"], default="crop",
                    help="estimate map normals on each ICP crop (default, v2 numerics) or once "
                         "on the whole map and slice per crop (rohit-vr C10: 2.92 -> 1.86 "
                         "s/scene, score +0.00009)")
    ap.add_argument("--normals-cache", default=None, metavar="DIR",
                    help="with --map-normals global: store/load the whole-map normals under "
                         "DIR keyed by map md5 + radius + max_nn (float64, ~24 B/point)")
    ap.add_argument("--lazy-k", action=argparse.BooleanOptionalAction, default=True,
                    help="refine candidates in FFT-rank order and skip any candidate whose "
                         "fft_pct + lambda cannot beat the best blended score so far "
                         "(exact; at lambda 0 only rank 0 is refined) (H27)")
    ap.add_argument("--z-source", choices=["fixed", "floor", "icp"], default="fixed",
                    help="output z: 'fixed' = SENSOR_HEIGHT_M (default; byte-identical to v2), "
                         "'floor' = the per-scan floor-fit height + profile floor_z "
                         "(needs --auto-sensor-height), 'icp' = the refined pose's own z "
                         "(open3d/gicp solvers)")
    ap.add_argument("--range-from-calib", action=argparse.BooleanOptionalAction, default=False,
                    help="query extent = lidar.range_max_m + 5 from the first scenario's "
                         "calib.json instead of the literal 75 (identical for the 70 m dev rig)")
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
                         "0.25 m (default 1.0 = the H26 setting)")
    ap.add_argument("--yaw-step-deg", type=float, default=YAW_STEP_DEG,
                    help=f"heading step of the search in degrees (default {YAW_STEP_DEG}); "
                         "rohit-vr's final uses 1.5")
    ap.add_argument("--yaw-coarse-deg", type=float, default=None,
                    help="--coarse-to-fine: heading step of the coarse pass (default 3). "
                         "6 halves the coarse pass; the fine pass re-scores at yaw +/- 3 deg")
    ap.add_argument("--band-reweight", choices=["none", "scan"], default="none",
                    help="'scan': per scan, scale each band's weight by its share of the scan "
                         "relative to the map's share (profile), clipped to [0.1, 1]")
    ap.add_argument("--dump-candidates", action="store_true",
                    help="write every candidate (pose, fft_pct, fitness, blended, skipped) "
                         "per scan into the meta sidecar")
    ap.add_argument("--coarse-per-heading", type=int, default=10,
                    help="--coarse-to-fine: NMS peaks kept per heading in the coarse pass "
                         "before the global top-N cut (default 10)")
    args = ap.parse_args()
    if args.yaw_coarse_deg is None:
        args.yaw_coarse_deg = args.yaw_step_deg
    if args.yaw_coarse_deg < args.yaw_step_deg:
        ap.error("--yaw-coarse-deg must be >= --yaw-step-deg")
    args.match_dist_m = [float(v) for v in str(args.match_dist_m).split(",")]

    map_pcd = o3d.io.read_point_cloud(args.map)
    map_points = np.asarray(map_pcd.points)
    x_min, x_max = map_points[:, 0].min(), map_points[:, 0].max()
    y_min, y_max = map_points[:, 1].min(), map_points[:, 1].max()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length, width = x_max - x_min, y_max - y_min
    # match_scan_to_map assumes map origin (0, 0); shift points so the map's min corner sits there
    map_points = map_points - np.array([x_min, y_min, 0.0])

    # the map's md5 once, in the parent: profile guard and cache keys
    md5 = None
    if args.profile or args.map_cache or args.normals_cache:
        import hashlib
        with open(args.map, "rb") as f:
            md5 = hashlib.md5(f.read()).hexdigest()

    slice_bands, _default_weights = build_slice_bands(z_min, z_max)
    profile, floor_z, profile_weights = None, 0.0, None
    if args.profile:
        profile = load_profile(args.profile)
        if profile.get("md5") and profile["md5"] != md5:
            ap.error(f"--profile {args.profile} was computed for another map "
                     f"(md5 {profile['md5'][:8]} vs {md5[:8]})")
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
            ap.error("--band-weights profile needs --profile with weights_blockcv")
        slice_weights = [float(w) for w in profile_weights]
    else:
        slice_weights = [float(v) for v in args.band_weights.split(",")]
    if len(slice_weights) != len(slice_bands):
        ap.error(f"--band-weights needs {len(slice_bands)} values, "
                  f"got {len(slice_weights)}")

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

    # --map-cache / --normals-cache files (parent writes the map once)
    if args.coarse_cell == "auto":
        coarse_res = max(COARSE_RESOLUTION_M, max(length, width) / 256.0)
        coarse_res = float(np.ceil(coarse_res / RESOLUTION_M) * RESOLUTION_M)
    else:
        coarse_res = float(args.coarse_cell)
        if abs(coarse_res / RESOLUTION_M - round(coarse_res / RESOLUTION_M)) > 1e-9:
            ap.error("--coarse-cell must be a multiple of 0.25 m")
    band_expected_frac = None
    if args.band_reweight == "scan":
        if profile is None:
            ap.error("--band-reweight scan needs --profile")
        stats = profile["band_stats_adaptive" if args.profile_bands == "auto" else "band_stats_stock"]
        n = np.array([float(b["n_points"]) for b in stats])
        band_expected_frac = (n / n.sum()).tolist()
    extras = dict(rig_calib=args.rig_calib, gravity_align=args.gravity_align,
                  coarse_res=coarse_res, yaw_step_coarse_deg=args.yaw_coarse_deg,
                  yaw_step_deg=args.yaw_step_deg,
                  band_reweight=(args.band_reweight == "scan"), band_expected_frac=band_expected_frac,
                  dump_candidates=args.dump_candidates,
                  crop_index=args.crop_index, preslice=args.preslice_bands,
                  map_normals_global=(args.map_normals == "global"),
                  map_cache_file=None, normals_cache_file=None)
    if args.map_cache:
        os.makedirs(args.map_cache, exist_ok=True)
        extras["map_cache_file"] = os.path.join(args.map_cache, f"{md5}.shifted.f64.npy")
        if not os.path.exists(extras["map_cache_file"]):
            tmp = extras["map_cache_file"] + f".{os.getpid()}.tmp.npy"
            np.save(tmp, np.ascontiguousarray(map_points, dtype=np.float64))
            os.replace(tmp, extras["map_cache_file"])
    if args.normals_cache:
        if args.map_normals != "global":
            ap.error("--normals-cache needs --map-normals global")
        extras["normals_cache_file"] = os.path.join(
            args.normals_cache, f"{md5}.normals_r{args.normal_radius:g}_nn{args.normal_max_nn}.f64.npy")

    # --normals-cache: build the whole-map normals ONCE here, in the parent,
    # before any worker exists (otherwise every worker repeats the estimate on
    # a cold start; H31). Same estimator on the same float64 points -> the file
    # is identical to a worker-built one.
    precompute_sec = 0.0
    nf = extras["normals_cache_file"]
    if nf and not os.path.exists(nf):
        t0 = time.time()
        full = o3d.geometry.PointCloud()
        full.points = o3d.utility.Vector3dVector(np.ascontiguousarray(map_points, dtype=np.float64))
        full.estimate_normals(search_param=o3d.geometry.KDTreeSearchParamHybrid(
            radius=args.normal_radius, max_nn=args.normal_max_nn))
        os.makedirs(os.path.dirname(nf), exist_ok=True)
        tmp = nf + f".{os.getpid()}.tmp.npy"
        np.save(tmp, np.asarray(full.normals))
        os.replace(tmp, nf)
        del full
        precompute_sec = time.time() - t0
        print(f"precompute: whole-map normals (max_nn {args.normal_max_nn}) -> {nf} "
              f"in {precompute_sec:.1f}s (once per map)")

    n_points = map_points.shape[0]
    nx_est = int(np.ceil(length / RESOLUTION_M)) * int(np.ceil(width / RESOLUTION_M))
    if args.workers == "auto":
        # per-worker footprint: private map copy unless memory-mapped, band
        # grids + padded FFTs (~4x the grid), normals if global and not cached,
        # plus ~0.4 GB of interpreter/open3d; capped at 60 % of the cores
        per_worker_gb = 0.4 + (0.0 if extras["map_cache_file"] else 24 * n_points / 1e9) \
            + 4 * 4 * 5 * nx_est / 1e9 \
            + (0.0 if (not extras["map_normals_global"] or extras["normals_cache_file"]) else 24 * n_points / 1e9) \
            + ((64 * n_points / 1e9) if (extras["map_normals_global"] and not (extras["normals_cache_file"]
                                         and os.path.exists(extras["normals_cache_file"]))) else 0.0)  # KD-tree transient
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
    init_args = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
                 query_half_extent_m, args.scenarios, args.k, args.nms_radius_m, args.lam,
                 args.crop_radius_m, args.match_dist_m, args.floor_index, args.fast_fft,
                 args.normal_radius, args.normal_max_nn, args.icp_iters,
                 args.robust_kernel, args.kernel_scale,
                 args.icp_solver, args.icp_voxel_m, args.band_z_shift,
                 args.auto_sensor_height, floor_z, args.batch_bands,
                 args.coarse_to_fine, args.coarse_per_heading, args.z_source, args.lazy_k,
                 extras)

    print(f"{len(scenario_ids)} scenarios, k={args.k}, nms={args.nms_radius_m} m, "
          f"lambda={args.lam}, band_weights={args.band_weights}, fast_fft={args.fast_fft}, "
          f"floor_index={args.floor_index}, {workers} workers")
    if profile is not None or args.auto_sensor_height or args.batch_bands or args.coarse_to_fine:
        print(f"v3: profile={args.profile} bands={[(round(a, 2), round(b, 2)) for a, b in slice_bands]} "
              f"weights={slice_weights} floor_z={floor_z} auto_sensor_height={args.auto_sensor_height} "
              f"range={query_half_extent_m} batch_bands={args.batch_bands} "
              f"coarse_to_fine={args.coarse_to_fine}")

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
    height_fits = {}
    n_skipped_total = 0
    rss_worker_max, normals_cache_hit = 0.0, None
    per_scan_info, dumps = {}, {}
    for scenario_id, candidates, elapsed in results:
        cpu_sec_total += elapsed
        best = candidates[0]
        # constant map-frame correction (see --bias-x-m): subtracted at output
        # only, so it cannot influence search, refinement, or candidate ranking
        T = pose_matrix_from_xy_yaw(best["x"] + x_min - args.bias_x_m,
                                     best["y"] + y_min - args.bias_y_m, best["yaw"],
                                     z=best.get("z", SENSOR_HEIGHT_M))
        # --rig-calib / --gravity-align: the pose was estimated for the
        # aligned base frame; T_map_base = T_map_aligned . R_g (identity on dev)
        T = T @ best.get("Rg", np.eye(4))
        writer.add(scenario_id, T, weight=1.0, k=0)
        rss_worker_max = max(rss_worker_max, best.get("rss_mb", 0.0))
        if (best.get("info") or {}).get("band_mult"):
            per_scan_info[scenario_id] = best["info"]
        if best.get("dump") is not None:
            dumps[scenario_id] = best["dump"]
        if best.get("normals_cache_hit") is not None:
            normals_cache_hit = best["normals_cache_hit"]
        overrode = best["peak_rank"] != 0
        n_overridden += overrode
        note = f"  <- OVERRODE fft argmax (peak {best['peak_rank']})" if overrode else ""
        n_skipped_total += best.get("n_skipped", 0)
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
        args.out + ".meta.json", method_name="gloc_pipeline_v3",
        runtime_sec_total=time.time() - t_start,
        params={"k": args.k, "nms_radius_m": args.nms_radius_m, "lambda": args.lam,
                "crop_radius_m": args.crop_radius_m,
                "match_dist_m": args.match_dist_m[0] if len(args.match_dist_m) == 1 else args.match_dist_m,
                "normal_radius": args.normal_radius, "normal_max_nn": args.normal_max_nn,
                "icp_iters": args.icp_iters, "robust_kernel": args.robust_kernel,
                "kernel_scale": args.kernel_scale,
                "icp_solver": args.icp_solver,
                "icp_voxel_m": args.icp_voxel_m,
                "band_z_shift": args.band_z_shift,
                "profile": args.profile, "profile_bands": args.profile_bands if args.profile else None,
                "slice_bands": [[float(a), float(b)] for a, b in slice_bands],
                "floor_z": floor_z, "auto_sensor_height": args.auto_sensor_height,
                "height_fits": height_fits or None,
                "height_fallbacks": sorted(k for k, v in height_fits.items() if not v["ok"]) or None,
                "range_from_calib": args.range_from_calib,
                "query_half_extent_m": query_half_extent_m,
                "z_source": args.z_source,
                "lazy_k": args.lazy_k, "lazy_k_skipped_total": n_skipped_total,
                "rig_calib": args.rig_calib, "gravity_align": args.gravity_align,
                "extent_cap": args.extent_cap, "map_cache": args.map_cache,
                "crop_index": args.crop_index, "preslice_bands": args.preslice_bands,
                "map_normals": args.map_normals, "normals_cache": args.normals_cache,
                "normals_cache_hit": normals_cache_hit, "map_md5": md5,
                "precompute_sec_parent": round(precompute_sec, 1),
                "peak_rss_mb_worker_max": round(rss_worker_max, 1),
                "peak_rss_mb_parent": round(peak_rss_mb(), 1),
                "peak_rss_mb_total_est": round(peak_rss_mb() + workers * rss_worker_max, 1),
                "batch_bands": args.batch_bands, "coarse_to_fine": args.coarse_to_fine,
                "coarse_per_heading": args.coarse_per_heading,
                "coarse_cell": args.coarse_cell, "coarse_res_m": coarse_res,
                "yaw_coarse_deg": args.yaw_coarse_deg, "band_reweight": args.band_reweight,
                "band_expected_frac": band_expected_frac,
                "per_scan_info": per_scan_info or None, "candidates": dumps or None,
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
