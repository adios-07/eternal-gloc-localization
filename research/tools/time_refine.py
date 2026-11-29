#!/usr/bin/env python3
"""Per-stage timing of the two refinements, precompute excluded.

The sidecar's runtime_sec_per_scenario folds each worker's one-off precompute
(map load, 5-band rasterisation, FFTs -- ~30-60 s) into the scenarios it
happens to serve, which for a 40-scenario run over 6 workers is a large,
noisy share. This harness measures what production actually pays per scan:

    search   the FFT sweep (byte-identical in gloc_pipeline_v2 and _gicp,
             so measured once and shared)
    p2plane  gloc_pipeline_v2's refine_pose at the H14 champion flags
             (match 0.1, max_nn 10, GM 0.02), 5 candidates
    gicp     gloc_pipeline_gicp's refinement at the H25 flags
             (raw covariances, knn 10, schedule 0.3,0.1), 5 candidates

Precompute is timed once per worker and reported separately. Threads are
pinned to one per worker by the caller (OMP_NUM_THREADS=1 etc.); the search
is single-threaded scipy.fft either way.

    OMP_NUM_THREADS=1 python tools/time_refine.py --workers 6 --out out/gicp/bench/time_refine.json
"""

import argparse
import json
import multiprocessing
import os
import sys
import time

import numpy as np
import open3d as o3d

THIS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, THIS)
sys.path.insert(0, os.path.join(THIS, "..", "baselines"))
import gloc_pipeline_v2 as V2      # noqa: E402
import gloc_pipeline_gicp as G     # noqa: E402
from common.bev import build_slice_bands  # noqa: E402
from common.icp import crop_map_near      # noqa: E402

_C = {}


def _init(map_path, scenarios):
    t0 = time.time()
    mp = np.asarray(o3d.io.read_point_cloud(map_path).points)
    x_min, y_min = mp[:, 0].min(), mp[:, 1].min()
    length, width = mp[:, 0].max() - x_min, mp[:, 1].max() - y_min
    bands, _ = build_slice_bands(mp[:, 2].min(), mp[:, 2].max())
    ms = mp - np.array([x_min, y_min, 0.0])
    grids = [G.rasterize_slice(ms, 0.0, 0.0, length, width, G.RESOLUTION_M, lo, hi) for lo, hi in bands]
    nx, ny = grids[0].shape
    qh = min(75.0, min(length, width) / 2.5)
    ref_px = int(round(qh / G.RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * qh / G.RESOLUTION_M)))
    ffts = [G.precompute_map_fft(g, qn, qn) for g in grids]
    _C.update(ms=ms, bands=bands, ffts=ffts, nx=nx, ny=ny, ref_px=ref_px, qh=qh,
              scenarios=scenarios, sp=G.cov_search_param(10, 0.0),
              min_sep=max(1, int(round(G.NMS_RADIUS_M / G.RESOLUTION_M))),
              precompute_sec=time.time() - t0, pid=os.getpid())


def _one(sid):
    c = _C
    scan = np.asarray(o3d.io.read_point_cloud(os.path.join(c["scenarios"], sid, "lidar.pcd")).points)

    t0 = time.time()
    peaks, yaw = G.search_topk(scan, c["ffts"], c["nx"], c["ny"], c["ref_px"], c["bands"],
                               G.BAND_WEIGHTS_NEW, c["qh"], 5, c["min_sep"], True, True)
    t_search = time.time() - t0

    # point-to-plane, H14 champion flags (gloc_pipeline_v2.refine_pose)
    t0 = time.time()
    for i, j, _ in peaks:
        gx, gy = i * G.RESOLUTION_M, j * G.RESOLUTION_M
        loc = crop_map_near(c["ms"], gx, gy, 25.0)
        if loc.shape[0] > G.MIN_CROP_POINTS:
            V2.refine_pose(scan, loc, gx, gy, yaw, init_z=G.SENSOR_HEIGHT_M,
                           max_correspondence_dist=0.1, max_iterations=30,
                           normal_radius=0.5, normal_max_nn=10,
                           robust_kernel="gm", kernel_scale=0.02)
    t_p2p = time.time() - t0

    # GICP, H25 flags (gloc_pipeline_gicp)
    t0 = time.time()
    spcd = G.make_scan_pcd(scan, "raw", c["sp"])
    for i, j, _ in peaks:
        gx, gy = i * G.RESOLUTION_M, j * G.RESOLUTION_M
        mpcd, n = G.crop_map_pcd(c["ms"], gx, gy, 25.0, "raw", c["sp"], "crop", None)
        if n > G.MIN_CROP_POINTS:
            G.refine_pose_gicp(spcd, mpcd, gx, gy, yaw, G.SENSOR_HEIGHT_M, [0.3, 0.1], 30, 1e-3)
    t_gicp = time.time() - t0

    return {"id": sid, "search": t_search, "p2plane": t_p2p, "gicp": t_gicp,
            "precompute": c["precompute_sec"], "pid": c["pid"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", default="scenarios/dev/A")
    ap.add_argument("--map", default="map/prior_map.pcd")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    sids = sorted(d for d in os.listdir(args.scenarios) if os.path.isdir(os.path.join(args.scenarios, d)))
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(args.workers, initializer=_init, initargs=(args.map, args.scenarios)) as pool:
        rows = pool.map(_one, sids)

    pre = {r["pid"]: r["precompute"] for r in rows}
    summ = {k: float(np.mean([r[k] for r in rows])) for k in ("search", "p2plane", "gicp")}
    summ["precompute_per_worker"] = float(np.mean(list(pre.values())))
    summ["n"] = len(rows)
    summ["workers"] = args.workers
    print(f"{len(rows)} scenarios, {args.workers} workers, one core each\n"
          f"  precompute per worker   {summ['precompute_per_worker']:6.1f} s  (once)\n"
          f"  search per scenario     {summ['search']:6.1f} s\n"
          f"  p2plane refine (K=5)    {summ['p2plane']:6.1f} s   -> scan total {summ['search']+summ['p2plane']:.1f} s\n"
          f"  gicp refine (K=5)       {summ['gicp']:6.1f} s   -> scan total {summ['search']+summ['gicp']:.1f} s\n"
          f"  refine delta            {summ['gicp']-summ['p2plane']:+6.1f} s per scan, "
          f"x{summ['gicp']/summ['p2plane']:.2f}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump({"summary": summ, "rows": rows}, f, indent=1)


if __name__ == "__main__":
    main()
