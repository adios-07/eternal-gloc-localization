#!/usr/bin/env python3
"""Map precompute: derive height-band edges, band weights, structural periods,
NMS radius and a candidate-count hint from the prior map alone -- no ground
truth, no scenario scans, nothing about this particular rig.

Why: docs/MAP_AGNOSTIC.md section 1 lists a table of constants the current
pipeline hardcodes for "a five-layer warehouse" (fixed z-fraction bands,
fixed [1,1,1,2,2] weights, a fixed 2.5 m NMS radius). Every one of those is
computable from the map file alone. This tool is that one pass: run it once
per map, read the JSON profile at pipeline time. It is read-only -- it never
imports or modifies tools/gloc_pipeline*.py or anything under baselines/; it
only *reads* baselines/common/bev.py's build_slice_bands() so the "stock"
5-band numbers reported here are computed the exact same way the pipeline
computes them today, for direct comparison against the adaptive bands this
tool derives.

Method, following docs/MAP_AGNOSTIC.md section 2:
  - z-histogram at 5 cm; floor/ceiling z from RANSAC planes fit to the
    lowest/highest 15% of points (normal within 2% of vertical), evaluated
    at the map's (x, y) centroid.
  - Band edges from smoothing that histogram and cutting at troughs that
    sit below 30% of their neighbouring peaks, with a 0.5 m minimum band
    height and a 7-band cap.
  - Per band (both the stock 5-band set and the derived set): occupancy,
    block-CV (coefficient of variation of occupied-cell counts over 5 m x
    5 m blocks -- the "how spatially uniform is this band" signal) and a
    2-D autocorrelation peak/sidelobe ratio, all on a 0.25 m floor-indexed
    BEV grid built the same way tools/gloc_pipeline_v2.py rasterises bands
    (see its rasterize_slice, floor_index=True path).
  - Weights proportional to block-CV, clipped to [0.25, 2.0] and rescaled
    to sum to 7.0 (today's [1,1,1,2,2] total), for both band sets.
  - Structural periods (rack pitch, aisle repeat) from 1-D autocorrelation
    of the most spatially-varying band's BEV profile along x and y; from
    those, an NMS radius and a suggested top-K candidate count.

Usage:
    .venv/bin/python tools/map_precompute.py --map map/prior_map.pcd \\
        --calib scenarios/dev/A/000000/calib.json \\
        --out map/prior_map.profile.json

Runtime target: a few minutes, single process, on the ~8.8M-point dev map.
The z-histogram and BEV rasters run over every point with numpy (fast);
RANSAC plane fits run on a fixed-size random subsample so they stay under a
few seconds regardless of map size.
"""

import argparse
import hashlib
import json
import os
import sys
import time

import numpy as np
import open3d as o3d
import scipy.fft
from scipy import ndimage
from scipy.signal import find_peaks

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "baselines"))
from common.bev import build_slice_bands  # noqa: E402  (read-only reference, not modified)

RANSAC_SUBSAMPLE = 300_000
RANSAC_ITERS = 1000
RANSAC_DIST_M = 0.05
RANSAC_SEED = 42
STOCK_BAND_NAMES = ["floor", "low_rack", "high_rack", "lower_ceiling", "roof_deck"]
NN_SUBSAMPLE = 200_000       # points sampled for the nearest-neighbour spacing
NN_SEED = 7
MIN_OCC_FOR_PERIODS = 0.05  # bands sparser than this give a noisy 1-D/2-D ACF


# --------------------------------------------------------------------------
# Map loading and basic geometry
# --------------------------------------------------------------------------

def file_md5(path: str, chunk_size: int = 1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def load_map_xyz(path: str) -> np.ndarray:
    """xyz only -- open3d's PointCloud.points drops any extra PCD fields
    (normal_x/y/z here), which is what we want: this tool never touches
    normals."""
    pcd = o3d.io.read_point_cloud(path)
    return np.asarray(pcd.points, dtype=np.float64)


def ransac_plane_z(points: np.ndarray, at_xy, distance_threshold=RANSAC_DIST_M,
                    iterations=RANSAC_ITERS, subsample=RANSAC_SUBSAMPLE, seed=RANSAC_SEED):
    """RANSAC-fit a plane to `points`; report its z at `at_xy` (the map
    centroid) plus the inlier fraction and |normal_z|, so a caller can apply
    the >=30% inliers / |n_z|>0.98 guard from docs/MAP_AGNOSTIC.md 3.1."""
    n = points.shape[0]
    if n > subsample:
        rng = np.random.default_rng(seed)
        idx = rng.choice(n, size=subsample, replace=False)
        pts = points[idx]
    else:
        pts = points
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(pts)
    o3d.utility.random.seed(seed)
    (a, b, c, d), inliers = pcd.segment_plane(distance_threshold, 3, iterations)
    norm = float(np.linalg.norm([a, b, c]))
    a, b, c, d = a / norm, b / norm, c / norm, d / norm
    x0, y0 = at_xy
    z0 = -(a * x0 + b * y0 + d) / c if abs(c) > 1e-9 else float("nan")
    return {
        "z": float(z0),
        "inlier_fraction": len(inliers) / len(pts),
        "normal_z": float(abs(c)),
        "n_fit_points": int(len(pts)),
    }


# --------------------------------------------------------------------------
# z-histogram and band-edge derivation
# --------------------------------------------------------------------------

def nn_spacing(points: np.ndarray, n_sample: int = NN_SUBSAMPLE, seed: int = NN_SEED) -> float:
    """Median distance from a sampled point to its nearest *other* map point
    (k=2 on the full-map tree, the first hit being the point itself)."""
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(seed)
    idx = rng.choice(points.shape[0], size=min(n_sample, points.shape[0]), replace=False)
    tree = cKDTree(points)
    d, _ = tree.query(points[idx], k=2)
    return float(np.median(d[:, 1]))


def z_histogram(points: np.ndarray, z_min: float, z_max: float, bin_m: float = 0.05):
    n_bins = max(1, int(np.ceil((z_max - z_min) / bin_m)))
    edges = z_min + np.arange(n_bins + 1) * bin_m
    counts, _ = np.histogram(points[:, 2], bins=edges)
    return edges, counts


def moving_average(x: np.ndarray, window: int = 5) -> np.ndarray:
    if window <= 1:
        return x.astype(float)
    kernel = np.ones(window, dtype=float) / window
    return np.convolve(x.astype(float), kernel, mode="same")


def find_band_troughs(edges, counts, floor_z, ceiling_z, smooth_window=5, trough_ratio=0.5,
                      peak_min_sep_m=0.25, peak_rel_prominence=0.5, plateau_tol=1.15):
    """Troughs of the smoothed z-histogram, restricted to strictly between
    floor_z and ceiling_z.

    Peaks first: local maxima at least peak_min_sep_m apart whose prominence
    is at least peak_rel_prominence of their height (a rack level, the floor,
    the ceiling -- not bin wiggle). Between each pair of consecutive peaks the
    minimum is a trough if it lies below trough_ratio times the lower of the
    two peaks (the dips between rack levels are ~0.25-0.35 of the neighbouring
    level's density on the dev map). A flat trough (a plateau, e.g. the empty
    air between two rack levels) is cut at the centre of the run of bins
    within plateau_tol of its minimum, not at whichever bin happens to be
    lowest. Returns a list of dicts, used both to cut bands and to print which
    troughs were used."""
    smoothed = moving_average(counts, smooth_window)
    bin_m = float(edges[1] - edges[0])
    bin_centers = 0.5 * (edges[:-1] + edges[1:])
    dist = max(1, int(round(peak_min_sep_m / bin_m)))
    # zero-pad so a peak in the first/last bins (the floor spike, the roof
    # deck) gets its full prominence instead of being measured against the
    # edge bin
    padded = np.concatenate([[0.0], smoothed, [0.0]])
    peak_idx, props = find_peaks(padded, distance=dist, prominence=0)
    keep = props["prominences"] >= peak_rel_prominence * padded[peak_idx]
    peak_idx = peak_idx[keep] - 1

    found = []
    for a, b in zip(peak_idx[:-1], peak_idx[1:]):
        seg = smoothed[a + 1:b]
        if seg.size == 0:
            continue
        m = float(seg.min())
        neighbour_peak = float(min(smoothed[a], smoothed[b]))
        low = np.where(seg <= plateau_tol * max(m, 1.0))[0] + a + 1
        # contiguous run of low bins around the argmin
        t = int(np.argmin(seg)) + a + 1
        lo = t
        while lo - 1 in low:
            lo -= 1
        hi = t
        while hi + 1 in low:
            hi += 1
        zt = float(0.5 * (bin_centers[lo] + bin_centers[hi]))
        in_range = floor_z < zt < ceiling_z
        deep = neighbour_peak > 0 and m < trough_ratio * neighbour_peak
        found.append({
            "z": zt, "trough_value": m, "neighbour_peak": neighbour_peak,
            "plateau_m": float(bin_centers[hi] - bin_centers[lo]),
            "in_range": bool(in_range), "used": bool(in_range and deep),
        })
    return found


def bands_from_cuts(z_min, z_max, cut_zs):
    edges = [z_min] + sorted(cut_zs) + [z_max]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]


def band_point_count(edges, counts, z_lo, z_hi):
    bin_centers = 0.5 * (edges[:-1] + edges[1:])
    mask = (bin_centers >= z_lo) & (bin_centers < z_hi)
    return int(counts[mask].sum())


def merge_short_bands(bands, edges, counts, min_h=0.5):
    """Merge any band shorter than min_h into whichever neighbour currently
    holds fewer points (so a thin, sparse trough band joins the sparser
    side rather than diluting the denser one)."""
    bands = list(bands)
    pts = [band_point_count(edges, counts, lo, hi) for lo, hi in bands]
    changed = True
    while changed and len(bands) > 1:
        changed = False
        for i, (lo, hi) in enumerate(bands):
            if hi - lo >= min_h:
                continue
            if i == 0:
                j = 1
            elif i == len(bands) - 1:
                j = i - 1
            else:
                j = i - 1 if pts[i - 1] <= pts[i + 1] else i + 1
            lo2, hi2 = bands[j]
            k = min(i, j)
            bands[k] = (min(lo, lo2), max(hi, hi2))
            pts[k] = pts[i] + pts[j]
            drop = max(i, j)
            del bands[drop]
            del pts[drop]
            changed = True
            break
    return bands


def cap_bands(bands, edges, counts, max_n=7):
    """Repeatedly merge the adjacent pair with the smallest combined point
    count until at most max_n bands remain."""
    bands = list(bands)
    pts = [band_point_count(edges, counts, lo, hi) for lo, hi in bands]
    while len(bands) > max_n:
        combined = [pts[i] + pts[i + 1] for i in range(len(bands) - 1)]
        i = int(np.argmin(combined))
        lo, _ = bands[i]
        _, hi2 = bands[i + 1]
        bands[i] = (lo, hi2)
        pts[i] = combined[i]
        del bands[i + 1]
        del pts[i + 1]
    return bands


# --------------------------------------------------------------------------
# BEV rasterisation and per-band statistics
# --------------------------------------------------------------------------

def rasterize_band(points_shifted: np.ndarray, length: float, width: float,
                    resolution: float, z_lo: float, z_hi: float) -> np.ndarray:
    """Same floor-indexed occupancy rasterisation as
    tools/gloc_pipeline_v2.py:rasterize_slice(floor_index=True), on points
    already shifted so the map's min corner sits at (0, 0)."""
    nx = max(1, int(np.ceil(length / resolution)))
    ny = max(1, int(np.ceil(width / resolution)))
    grid = np.zeros((nx, ny), dtype=np.float32)
    mask = (points_shifted[:, 2] >= z_lo) & (points_shifted[:, 2] < z_hi)
    pts = points_shifted[mask]
    if pts.shape[0] == 0:
        return grid
    ix = np.floor(pts[:, 0] / resolution).astype(np.int64)
    iy = np.floor(pts[:, 1] / resolution).astype(np.int64)
    valid = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
    np.add.at(grid, (ix[valid], iy[valid]), 1.0)
    return np.minimum(grid, 1.0)


def block_cv(grid: np.ndarray, resolution: float, block_m: float) -> float:
    """Coefficient of variation of occupied-cell counts over block_m x
    block_m blocks, counting only blocks that fit entirely inside the
    grid (i.e. inside the map's bounding box -- no partial edge blocks)."""
    bs = max(1, int(round(block_m / resolution)))
    nx, ny = grid.shape
    nbx, nby = nx // bs, ny // bs
    if nbx == 0 or nby == 0:
        return 0.0
    trimmed = grid[:nbx * bs, :nby * bs]
    blocks = trimmed.reshape(nbx, bs, nby, bs).sum(axis=(1, 3))
    mean = float(blocks.mean())
    if mean <= 0:
        return 0.0
    return float(blocks.std() / mean)


def autocorr2d(grid: np.ndarray) -> np.ndarray:
    """Zero-padded (linear, not circular) 2-D autocorrelation of the
    demeaned grid via FFT. Returned array has shape (2*nx-1, 2*ny-1) with
    zero-lag at the centre index (nx-1, ny-1)."""
    nx, ny = grid.shape
    demeaned = grid.astype(np.float64) - grid.mean(dtype=np.float64)
    sx = scipy.fft.next_fast_len(2 * nx - 1)
    sy = scipy.fft.next_fast_len(2 * ny - 1)
    F = scipy.fft.rfft2(demeaned, s=(sx, sy))
    raw = scipy.fft.irfft2(F * np.conj(F), s=(sx, sy))
    pos_x, neg_x = raw[:nx, :], raw[sx - nx + 1:, :]
    full_x = np.concatenate([neg_x, pos_x], axis=0)
    pos_y, neg_y = full_x[:, :ny], full_x[:, sy - ny + 1:]
    return np.concatenate([neg_y, pos_y], axis=1)


def acf2d_center(acf: np.ndarray):
    cx = (acf.shape[0] - 1) // 2
    cy = (acf.shape[1] - 1) // 2
    return cx, cy


def local_maxima_mask(a: np.ndarray, size: int = 5) -> np.ndarray:
    mx = ndimage.maximum_filter(a, size=size, mode="nearest")
    return a == mx


def acf_peak_ratio(acf: np.ndarray, min_cell_dist: int = 2):
    """Ratio of the central peak to the largest local-maximum peak found
    more than min_cell_dist cells from the centre ("the largest sidelobe")."""
    cx, cy = acf2d_center(acf)
    central = float(acf[cx, cy])
    ii, jj = np.indices(acf.shape)
    dist = np.hypot(ii - cx, jj - cy)
    peak_mask = local_maxima_mask(acf) & (dist > min_cell_dist)
    if not np.any(peak_mask):
        return float("inf"), None, central
    secondary = float(acf[peak_mask].max())
    ratio = float(central / secondary) if secondary > 0 else float("inf")
    return ratio, secondary, central


def count_strong_peaks(acf: np.ndarray, central: float, radius_cells: float,
                        min_cell_dist: int = 2, ratio: float = 0.30) -> int:
    cx, cy = acf2d_center(acf)
    ii, jj = np.indices(acf.shape)
    dist = np.hypot(ii - cx, jj - cy)
    peak_mask = local_maxima_mask(acf)
    strong = peak_mask & (dist > min_cell_dist) & (dist <= radius_cells) & (acf > ratio * central)
    return int(strong.sum())


def compute_band_stats(points_shifted, length, width, resolution, block_m, bands):
    stats, grids = [], []
    for (z_lo, z_hi) in bands:
        grid = rasterize_band(points_shifted, length, width, resolution, z_lo, z_hi)
        n_pts = int(((points_shifted[:, 2] >= z_lo) & (points_shifted[:, 2] < z_hi)).sum())
        occ = float(grid.mean())
        cv = block_cv(grid, resolution, block_m)
        acf = autocorr2d(grid)
        ratio, secondary, central = acf_peak_ratio(acf)
        stats.append({
            "z_lo": float(z_lo), "z_hi": float(z_hi), "occupancy": occ,
            "block_cv": cv, "acf_peak_ratio": ratio, "n_points": n_pts,
        })
        grids.append(grid)
    return stats, grids


def distinctiveness_grid(grids, weights, resolution, block_m, exclude_m=2.5):
    """MAP_AGNOSTIC.md 2.4: per block_m x block_m block, how unique its BEV is
    against the whole map. The block (all bands, weighted) is correlated with
    the full band grids by FFT; distinctiveness = 1 - (best match elsewhere /
    match at its own place), so 1 = unique, 0 = an exact copy exists elsewhere.
    "Elsewhere" = further than exclude_m from the block's own position.
    Returns (grid[rows, cols], block_m); rows/cols follow the map grid axes."""
    bc = max(1, int(round(block_m / resolution)))
    ex = max(1, int(round(exclude_m / resolution)))
    nx, ny = grids[0].shape
    rows, cols = nx // bc, ny // bc
    out = np.zeros((rows, cols), dtype=np.float32)
    # whole-map FFTs once per band (demeaned map, zero-padded so the block can slide over it)
    pad = (scipy.fft.next_fast_len(nx + bc), scipy.fft.next_fast_len(ny + bc))
    map_f = [scipy.fft.rfft2(g.astype(np.float32) - np.float32(g.mean()), s=pad) for g in grids]
    for r in range(rows):
        for c in range(cols):
            i0, j0 = r * bc, c * bc
            corr = None
            occ = 0.0
            for g, mf, w in zip(grids, map_f, weights):
                blk = g[i0:i0 + bc, j0:j0 + bc].astype(np.float32)
                occ += float(blk.sum())
                if blk.sum() == 0:
                    continue
                qf = scipy.fft.rfft2(blk[::-1, ::-1], s=pad)
                cc = scipy.fft.irfft2(mf * qf, s=pad)[:nx + bc - 1, :ny + bc - 1]
                corr = w * cc if corr is None else corr + w * cc
            if corr is None or occ < 4:
                out[r, c] = 0.0          # empty block: no information, treat as ambiguous
                continue
            # the block's own position in the correlation surface
            pi, pj = i0 + bc - 1, j0 + bc - 1
            own = float(corr[pi, pj])
            lo_i, hi_i = max(0, pi - ex), min(corr.shape[0], pi + ex + 1)
            lo_j, hi_j = max(0, pj - ex), min(corr.shape[1], pj + ex + 1)
            saved = corr[lo_i:hi_i, lo_j:hi_j].copy()
            corr[lo_i:hi_i, lo_j:hi_j] = -np.inf
            best_else = float(corr.max())
            corr[lo_i:hi_i, lo_j:hi_j] = saved
            out[r, c] = float(np.clip(1.0 - best_else / own, 0.0, 1.0)) if own > 0 else 0.0
    return out, block_m


def rescale_weights(stats, target_sum=7.0, lo=0.25, hi=2.0):
    raw = [float(np.clip(s["block_cv"], lo, hi)) for s in stats]
    total = sum(raw)
    if total <= 0:
        scaled = [target_sum / len(raw)] * len(raw)
    else:
        scaled = [w * target_sum / total for w in raw]
    return [round(w, 3) for w in scaled]


# --------------------------------------------------------------------------
# Structural periods -> NMS radius, K
# --------------------------------------------------------------------------

def autocorr1d(profile: np.ndarray) -> np.ndarray:
    n = len(profile)
    demeaned = profile.astype(np.float64) - profile.mean()
    s = scipy.fft.next_fast_len(2 * n - 1)
    F = scipy.fft.rfft(demeaned, n=s)
    raw = scipy.fft.irfft(F * np.conj(F), n=s)
    pos, neg = raw[:n], raw[s - n + 1:]
    return np.concatenate([neg, pos])  # length 2n-1, centre index n-1 = lag 0


def top_periods(acf1d: np.ndarray, resolution: float, n_profile: int, n: int = 3,
                 min_lag_cells: int = 2, max_lag_frac: float = 0.5):
    """Top-n peaks of the 1-D ACF (positive-lag half, excluding lag 0),
    sorted by strength, as (period_m, strength) pairs.

    Two corrections on top of the raw FFT autocorrelation, both standard for
    this kind of estimate and both verified empirically on this map (without
    them the top-ranked "period" was a 156 m near-full-length lag, an edge
    artifact of linear autocorrelation: at large lag only a few samples
    overlap, so a couple of large end values can coincidentally dominate):
      - bias correction: divide the raw lag-k sum by (n_profile - k), the
        number of overlapping samples at that lag, so lags with few
        overlapping samples are not over-weighted, and lags near zero
        (n_profile samples) are not under-weighted;
      - a max-lag cutoff at max_lag_frac * n_profile, since beyond that the
        overlap is under half the profile and the estimate is unreliable
        regardless of the correction above.
    """
    center = (len(acf1d) - 1) // 2
    pos = acf1d[center:]
    lags = np.arange(len(pos))
    overlap = np.maximum(n_profile - lags, 1)
    unbiased = pos / overlap
    max_lag = max(min_lag_cells + 1, int(n_profile * max_lag_frac))
    unbiased = unbiased[:max_lag]
    peak_idx, _ = find_peaks(unbiased)
    peak_idx = peak_idx[peak_idx >= min_lag_cells]
    if peak_idx.size == 0:
        return []
    vals = unbiased[peak_idx]
    order = np.argsort(-vals)[:n]
    out = [(float(peak_idx[i] * resolution), float(vals[i])) for i in order]
    out.sort(key=lambda p: -p[1])
    return out


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------

def band_label(i, n, names=None):
    if names and i < len(names):
        return names[i]
    if i == 0:
        return "floor"
    if i == n - 1:
        return "roof"
    return f"band{i}"


def print_band_table(title, bands, stats, weights):
    print(f"\n{title}")
    print(f"{'band':<14}{'z_lo':>8}{'z_hi':>8}{'occ%':>8}{'blockCV':>9}{'acfRatio':>10}{'n_pts':>12}{'weight':>8}")
    for i, ((z_lo, z_hi), s, w) in enumerate(zip(bands, stats, weights)):
        name = band_label(i, len(bands), STOCK_BAND_NAMES if len(bands) == 5 else None)
        ratio_str = "inf" if s["acf_peak_ratio"] == float("inf") else f"{s['acf_peak_ratio']:.2f}"
        print(f"{name:<14}{z_lo:>8.2f}{z_hi:>8.2f}{s['occupancy']*100:>7.1f}%"
              f"{s['block_cv']:>9.3f}{ratio_str:>10}{s['n_points']:>12d}{w:>8.3f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", required=True, help="prior map .pcd")
    ap.add_argument("--calib", default=None, help="a scenario calib.json, for lidar.range_max_m")
    ap.add_argument("--out", default=None, help="output profile JSON (default: <map>.profile.json)")
    ap.add_argument("--resolution-m", type=float, default=0.25)
    ap.add_argument("--distinct-block-m", type=float, default=20.0,
                    help="block size for the distinctiveness grid (a scan sees tens of metres, so "
                         "20 m blocks predict alias risk better than the 5 m CV blocks)")
    ap.add_argument("--block-m", type=float, default=5.0)
    args = ap.parse_args()

    out_path = args.out or (os.path.splitext(args.map)[0] + ".profile.json")

    t0 = time.time()
    print(f"[map_precompute] hashing {args.map} ...")
    md5 = file_md5(args.map)

    print(f"[map_precompute] loading points ...")
    points = load_map_xyz(args.map)
    n_points = len(points)
    x_min, x_max = float(points[:, 0].min()), float(points[:, 0].max())
    y_min, y_max = float(points[:, 1].min()), float(points[:, 1].max())
    z_min, z_max = float(points[:, 2].min()), float(points[:, 2].max())
    length, width = x_max - x_min, y_max - y_min
    print(f"[map_precompute] n_points={n_points} x=[{x_min:.2f},{x_max:.2f}] "
          f"y=[{y_min:.2f},{y_max:.2f}] z=[{z_min:.2f},{z_max:.2f}] ({time.time()-t0:.1f}s)")

    x_mean, y_mean = float(points[:, 0].mean()), float(points[:, 1].mean())
    z_lo_thresh = float(np.quantile(points[:, 2], 0.15))
    z_hi_thresh = float(np.quantile(points[:, 2], 0.85))
    floor = ransac_plane_z(points[points[:, 2] <= z_lo_thresh], (x_mean, y_mean))
    ceiling = ransac_plane_z(points[points[:, 2] >= z_hi_thresh], (x_mean, y_mean))
    floor_z, ceiling_z = floor["z"], ceiling["z"]
    print(f"[map_precompute] floor_z={floor_z:.3f} (inliers {floor['inlier_fraction']*100:.1f}%, "
          f"|n_z|={floor['normal_z']:.4f})  ceiling_z={ceiling_z:.3f} "
          f"(inliers {ceiling['inlier_fraction']*100:.1f}%, |n_z|={ceiling['normal_z']:.4f}) "
          f"({time.time()-t0:.1f}s)")
    if floor["inlier_fraction"] < 0.30 or floor["normal_z"] < 0.98:
        print("[map_precompute] WARNING: floor plane fails the >=30% inlier / |n_z|>0.98 guard")
    if ceiling["inlier_fraction"] < 0.30 or ceiling["normal_z"] < 0.98:
        print("[map_precompute] WARNING: ceiling plane fails the >=30% inlier / |n_z|>0.98 guard")

    edges, counts = z_histogram(points, z_min, z_max, bin_m=0.05)

    bands_stock, weights_stock_fixed = build_slice_bands(z_min, z_max)

    troughs = find_band_troughs(edges, counts, floor_z, ceiling_z)
    print("\n[map_precompute] z-histogram troughs (smoothed; used if < 0.5 x the lower neighbouring peak):")
    for tr in troughs:
        mark = "USED" if tr["used"] else ("out-of-range" if not tr["in_range"] else "rejected")
        print(f"  z={tr['z']:6.2f} m  trough={tr['trough_value']:8.1f}  "
              f"neighbour_peak={tr['neighbour_peak']:8.1f}  [{mark}]")
    cut_zs = [tr["z"] for tr in troughs if tr["used"]]

    bands_adaptive_raw = bands_from_cuts(z_min, z_max, cut_zs)
    bands_adaptive_merged = merge_short_bands(bands_adaptive_raw, edges, counts, min_h=0.5)
    bands_adaptive = cap_bands(bands_adaptive_merged, edges, counts, max_n=7)
    print(f"[map_precompute] adaptive bands: {len(bands_adaptive_raw)} raw cuts -> "
          f"{len(bands_adaptive_merged)} after min-height merge -> {len(bands_adaptive)} after 7-band cap")

    shifted = points - np.array([x_min, y_min, 0.0])

    print(f"\n[map_precompute] rasterising + autocorrelating stock bands ({time.time()-t0:.1f}s)")
    stats_stock, grids_stock = compute_band_stats(
        shifted, length, width, args.resolution_m, args.block_m, bands_stock)
    weights_stock_cv = rescale_weights(stats_stock)

    print(f"[map_precompute] rasterising + autocorrelating adaptive bands ({time.time()-t0:.1f}s)")
    stats_adaptive, grids_adaptive = compute_band_stats(
        shifted, length, width, args.resolution_m, args.block_m, bands_adaptive)
    weights_adaptive_cv = rescale_weights(stats_adaptive)

    # Structural periods: highest block-CV band among the stock middle
    # three (indices 1..3 -- excludes floor/roof, which are near-uniform by
    # construction: block_cv ~0.02 vs 0.4-1.5 for the middle bands, so they
    # would never win anyway), restricted to bands with enough occupancy to
    # give a low-noise autocorrelation (MIN_OCC_FOR_PERIODS). On this map
    # the plain highest-CV pick lands on "lower_ceiling" (block_cv 1.50,
    # occupancy 3.3%): its ACF is dominated by large, noisy, near-full-map
    # lags because so few points populate the grid. Requiring occupancy
    # above the floor first excludes it and lands on "high_rack" instead,
    # which is also the band docs/MAP_AGNOSTIC.md 2.3 measured periods on.
    # Falls back to the plain highest-CV band (with a warning) if every
    # middle band is below the floor.
    middle_idx = list(range(1, len(stats_stock) - 1))
    reliable_idx = [i for i in middle_idx if stats_stock[i]["occupancy"] >= MIN_OCC_FOR_PERIODS]
    pool = reliable_idx or middle_idx
    if not reliable_idx:
        print(f"[map_precompute] WARNING: no stock middle band reaches "
              f"{MIN_OCC_FOR_PERIODS*100:.0f}% occupancy; using plain highest-CV pick")
    periods_band_idx = pool[int(np.argmax([stats_stock[i]["block_cv"] for i in pool]))]
    periods_band_name = band_label(periods_band_idx, len(stats_stock), STOCK_BAND_NAMES)
    print(f"\n[map_precompute] periods band: stock[{periods_band_idx}] ({periods_band_name}), "
          f"block_cv={stats_stock[periods_band_idx]['block_cv']:.3f}, "
          f"occupancy={stats_stock[periods_band_idx]['occupancy']*100:.1f}% "
          f"(highest CV among stock middle bands {middle_idx} with occupancy >= "
          f"{MIN_OCC_FOR_PERIODS*100:.0f}%)")
    chosen_grid = grids_stock[periods_band_idx]

    profile_x = chosen_grid.sum(axis=1)
    profile_y = chosen_grid.sum(axis=0)
    periods_x = top_periods(autocorr1d(profile_x), args.resolution_m, n_profile=len(profile_x))
    periods_y = top_periods(autocorr1d(profile_y), args.resolution_m, n_profile=len(profile_y))
    print(f"[map_precompute] periods_x_m = {[round(p, 2) for p, _ in periods_x]}")
    print(f"[map_precompute] periods_y_m = {[round(p, 2) for p, _ in periods_y]}")

    t_d = time.time()
    distinct, distinct_block_m = distinctiveness_grid(grids_stock, weights_stock_fixed,
                                                      args.resolution_m, args.distinct_block_m)
    print(f"[map_precompute] distinctiveness grid {distinct.shape} (block {distinct_block_m} m): "
          f"median {np.median(distinct):.2f}, 10th pct {np.percentile(distinct, 10):.2f}, "
          f"fraction < 0.2: {(distinct < 0.2).mean():.2f}  ({time.time()-t_d:.1f}s)")

    all_periods = [p for p, _ in periods_x] + [p for p, _ in periods_y]
    candidates = [p for p in all_periods if p >= 1.0]
    if candidates:
        nms_radius_m = float(np.clip(0.3 * min(candidates), 0.5, 5.0))
    else:
        nms_radius_m = 2.5  # fallback: no strong period >=1m found, keep today's constant
        print("[map_precompute] WARNING: no period >=1.0m found, falling back to nms_radius_m=2.5")

    chosen_acf2d = autocorr2d(chosen_grid)
    cx, cy = acf2d_center(chosen_acf2d)
    central = float(chosen_acf2d[cx, cy])
    radius_cells = 75.0 / args.resolution_m
    k_count = count_strong_peaks(chosen_acf2d, central, radius_cells)
    k_suggested = int(np.clip(k_count, 3, 10))
    print(f"[map_precompute] nms_radius_m={nms_radius_m:.3f}  "
          f"k_count(raw)={k_count} -> k_suggested={k_suggested}")

    # point density: median nearest-neighbour spacing on a subsample. A KNN
    # covariance neighbourhood (GICP knn 10) is a *distance* on a given map;
    # this is the number that lets another map use the same distance.
    nn_spacing_m = nn_spacing(points)
    print(f"[map_precompute] nn_spacing_m={nn_spacing_m:.4f} (median 1-NN distance, "
          f"{NN_SUBSAMPLE} sampled points against the full map)")

    lidar_range_m = None
    if args.calib:
        with open(args.calib) as f:
            calib = json.load(f)
        lidar_range_m = calib.get("lidar", {}).get("range_max_m")

    profile = {
        "md5": md5,
        "map_path": os.path.abspath(args.map),
        "n_points": n_points,
        "x_min": x_min, "x_max": x_max, "y_min": y_min, "y_max": y_max,
        "z_min": z_min, "z_max": z_max,
        "resolution_m": args.resolution_m,
        "block_m": args.block_m,
        "floor_z": floor_z, "floor_fraction": floor["inlier_fraction"],
        "ceiling_z": ceiling_z, "ceiling_fraction": ceiling["inlier_fraction"],
        "z_hist": {"bin_m": 0.05, "counts": [int(c) for c in counts]},
        "bands_stock": [[float(a), float(b)] for a, b in bands_stock],
        "weights_stock_fixed": weights_stock_fixed,
        "band_stats_stock": stats_stock,
        "weights_blockcv_stock": weights_stock_cv,
        "bands": [[float(a), float(b)] for a, b in bands_adaptive],
        "band_stats_adaptive": stats_adaptive,
        "weights_blockcv_adaptive": weights_adaptive_cv,
        "periods_band": f"stock[{periods_band_idx}] ({periods_band_name})",
        "periods_x_m": [p for p, _ in periods_x],
        "periods_x_strength": [s for _, s in periods_x],
        "periods_y_m": [p for p, _ in periods_y],
        "periods_y_strength": [s for _, s in periods_y],
        "nms_radius_m": nms_radius_m,
        "k_suggested": k_suggested,
        "lidar_range_m": lidar_range_m,
        "nn_spacing_m": nn_spacing_m,
        "distinct_block_m": float(distinct_block_m),
        "distinct_grid": [[round(float(v), 3) for v in row] for row in distinct],
        "sensor_height_hint_m": None,
    }

    with open(out_path, "w") as f:
        json.dump(profile, f, indent=2)
    print(f"\n[map_precompute] wrote {out_path}  ({time.time()-t0:.1f}s total)")

    # ---- summary ----
    print("\n" + "=" * 78)
    print("MAP PRECOMPUTE SUMMARY")
    print("=" * 78)
    print(f"map: {args.map}  md5={md5}")
    print(f"n_points={n_points}  x=[{x_min:.2f},{x_max:.2f}]  y=[{y_min:.2f},{y_max:.2f}]  "
          f"z=[{z_min:.2f},{z_max:.2f}]")
    print(f"floor_z={floor_z:.3f} m (inliers {floor['inlier_fraction']*100:.1f}%)   "
          f"ceiling_z={ceiling_z:.3f} m (inliers {ceiling['inlier_fraction']*100:.1f}%)")
    print_band_table("Stock bands (fixed z-fractions, weights [1,1,1,2,2]):",
                      bands_stock, stats_stock, weights_stock_cv)
    print_band_table(f"Adaptive bands (from histogram troughs, {len(bands_adaptive)} bands):",
                      bands_adaptive, stats_adaptive, weights_adaptive_cv)
    print(f"\nperiods_band = {profile['periods_band']}")
    print(f"periods_x_m  = {[round(p, 2) for p in profile['periods_x_m']]}")
    print(f"periods_y_m  = {[round(p, 2) for p in profile['periods_y_m']]}")
    print(f"nms_radius_m = {nms_radius_m:.3f}")
    print(f"k_suggested  = {k_suggested}")
    print(f"lidar_range_m = {lidar_range_m}")
    print(f"nn_spacing_m = {nn_spacing_m:.4f}")
    print("=" * 78)


if __name__ == "__main__":
    main()
