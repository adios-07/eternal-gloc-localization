#!/usr/bin/env python3
"""Unsupervised sensor self-calibration from a finished localisation run.

Ground truth is never available on the eval set, but the sensor model IS
observable there and it is the same for every scan (one rig, one lidar):

  * range bias  -- a lidar that reads long or short shows up as a signed
                   scan-to-map residual ALONG EACH RAY that has the same sign
                   in every scan. Pooled over hundreds of scans its median is
                   a sub-millimetre estimate, and a fixed 0.1 m ICP window is
                   exactly what a few-cm range bias starves.
  * range noise -- the spread (MAD) of that residual.
  * sensor height -- the median of the per-scan floor fits the pipeline
                   already writes to its sidecar (`height_fits`).

The map-frame-vs-ground-truth offset (the dev "bias") is NOT observable this
way: registration absorbs it completely. This tool only measures what the
scans themselves can tell.

Usage (after a pipeline run that wrote <out>.txt and <out>.txt.meta.json):

    python tools/sensor_selfcal.py --submission out/run.txt --scenarios DIR \
        --map map/prior_map.pcd --out out/run.selfcal.json

Per scan: transform the scan by its output pose, pair each point with its
nearest map point within `--pair-dist` (0.3 m, the wide ICP window), keep the
take the along-ray gap to the local map plane (map normal at the nearest
point; grazing pairs dropped). Scans with fitness < `--min-fitness`
(from the sidecar) are skipped: an alias would poison the pool.
"""

import argparse
import json
import os
import sys

import hashlib

import numpy as np
import open3d as o3d
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def file_md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_submission(path):
    poses = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#"):
                continue
            p = line.split()
            if len(p) < 15:
                continue
            T = np.eye(4)
            T[:3, :] = np.array([float(v) for v in p[3:15]]).reshape(3, 4)
            poses[p[0]] = T
    return poses


def scan_residual(scan, T, map_tree, map_pts, map_normals, pair_dist, min_range, min_cos=0.3):
    """Signed along-ray gap between each scan return and the map SURFACE it
    hit, in metres, positive when the map surface lies beyond the return.

    The nearest map point alone under-estimates the gap by cos^2(incidence)
    (it is the foot of the perpendicular, not the ray's intersection), so the
    gap is taken along the ray to the local map plane: (n . (m - s)) / (n . ray)
    with n the map normal at the nearest point. Pairs at grazing incidence
    (|n . ray| < min_cos) are dropped."""
    r = np.linalg.norm(scan, axis=1)
    keep = r > min_range
    s = scan[keep]
    r = r[keep]
    world = s @ T[:3, :3].T + T[:3, 3]
    d, idx = map_tree.query(world, k=1, distance_upper_bound=pair_dist)
    ok = np.isfinite(d)
    if ok.sum() < 100:
        return np.zeros(0)
    m_sensor = (map_pts[idx[ok]] - T[:3, 3]) @ T[:3, :3]        # map point in the sensor frame
    n_sensor = map_normals[idx[ok]] @ T[:3, :3]                  # map normal in the sensor frame
    ray = s[ok] / r[ok][:, None]
    cosang = np.einsum("ij,ij->i", n_sensor, ray)
    good = np.abs(cosang) >= min_cos
    if good.sum() < 100:
        return np.zeros(0)
    gap = np.einsum("ij,ij->i", n_sensor[good], m_sensor[good] - s[ok][good]) / cosang[good]
    return gap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--submission", required=True)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pair-dist", type=float, default=0.3)
    ap.add_argument("--min-range", type=float, default=1.0)
    ap.add_argument("--min-fitness", type=float, default=0.8)
    ap.add_argument("--max-scans", type=int, default=200,
                    help="pool at most this many scans (evenly spaced over the ids; 0 = all). "
                         "200 scans give a pooled median with ~0.1 mm uncertainty")
    ap.add_argument("--subsample", type=int, default=4, help="use every k-th scan point (default 4)")
    ap.add_argument("--log", default=None,
                    help="the pipeline's stdout log; per-scan icp_fitness is read from its "
                         "'<id>: pose=... icp_fitness=X' lines (default <submission>.log if present)")
    args = ap.parse_args()

    poses = load_submission(args.submission)
    meta = {}
    mp = args.submission + ".meta.json"
    if os.path.exists(mp):
        meta = json.load(open(mp)).get("params", {})
    fits = meta.get("height_fits") or {}
    per_scan_fit = {}
    log = args.log or (args.submission[:-4] + ".log" if args.submission.endswith(".txt") else None)
    if log and os.path.exists(log):
        import re
        pat = re.compile(r"^(\d{6}): .*icp_fitness=([0-9.]+)")
        for line in open(log):
            m = pat.match(line)
            if m:
                per_scan_fit[m.group(1)] = float(m.group(2))

    map_pts = np.asarray(o3d.io.read_point_cloud(args.map).points)
    map_tree = cKDTree(map_pts)             # one global tree (~5 s), queried per scan
    # map normals: the pipeline's cache if it exists for this map (same
    # estimator, KNN 10), else estimated here per crop
    map_normals = None
    cache = os.path.join(HERE, "out", "normals_cache", f"{file_md5(args.map)}.normals_r0.5_nn10.f64.npy")
    if os.path.exists(cache):
        map_normals = np.load(cache, mmap_mode="r")
    ids = sorted(poses)
    if args.max_scans and len(ids) > args.max_scans:
        ids = [ids[i] for i in np.linspace(0, len(ids) - 1, args.max_scans).astype(int)]
    if map_normals is None:
        # no cache for this map: estimate once for the whole map (~16 s) rather than per crop
        pc = o3d.geometry.PointCloud()
        pc.points = o3d.utility.Vector3dVector(map_pts)
        pc.estimate_normals(search_param=o3d.geometry.KDTreeSearchParamKNN(10))
        map_normals = np.asarray(pc.normals)

    pooled, per_scan, heights, used = [], {}, [], 0
    for sid in ids:
        fit = per_scan_fit.get(sid)
        if fit is not None and fit < args.min_fitness:
            per_scan[sid] = {"skipped": "fitness", "fitness": fit}
            continue
        T = poses[sid]
        pcd = os.path.join(args.scenarios, sid, "lidar.pcd")
        if not os.path.exists(pcd):
            continue
        scan = np.asarray(o3d.io.read_point_cloud(pcd).points)[::max(1, args.subsample)]
        along = scan_residual(scan, T, map_tree, map_pts, map_normals, args.pair_dist, args.min_range)
        if along.size < 100:
            per_scan[sid] = {"skipped": "too few pairs"}
            continue
        med = float(np.median(along))
        per_scan[sid] = {"range_bias_m": round(med, 5), "mad_m": round(float(np.median(np.abs(along - med))), 5),
                         "n_pairs": int(along.size)}
        pooled.append(med)
        used += 1
        if sid in fits and fits[sid].get("ok"):
            heights.append(float(fits[sid]["height_m"]))

    pooled = np.asarray(pooled)
    rec = {
        "n_scans_used": used,
        "range_bias_m": (round(float(np.median(pooled)), 5) if used else None),
        "range_bias_mad_m": (round(float(np.median(np.abs(pooled - np.median(pooled)))), 5) if used else None),
        "range_bias_p10_p90_m": ([round(float(v), 5) for v in np.percentile(pooled, [10, 90])] if used else None),
        "sensor_height_m": (round(float(np.median(heights)), 4) if heights else None),
        "sensor_height_n": len(heights),
        "per_scan": per_scan,
    }
    with open(args.out, "w") as f:
        json.dump(rec, f, indent=1)
    print(f"selfcal: {used} scans; range bias {rec['range_bias_m']} m (MAD {rec['range_bias_mad_m']}, "
          f"p10/p90 {rec['range_bias_p10_p90_m']}); sensor height {rec['sensor_height_m']} m "
          f"from {rec['sensor_height_n']} fits -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
