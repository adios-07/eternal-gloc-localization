#!/usr/bin/env python3
"""Phase 1 sensor-model measurements over real scan sets (docs/SYNTHETIC_DATA_V2_PLAN.md).

Mechanical, standalone, CPU-only, deterministic. Imports: stdlib + numpy + scipy only.

CLI:
  python tools/synth_measure.py --scenarios <dir> --gt <file> --map <path> --tag <dev|latest>
      [--max-noise-hits 3000] [--max-miss-cause 2000] [--scan-stride 1]

Writes out/synth_v2/sensor_model_<tag>.json and prints a markdown summary to stdout.
"""

import argparse
import json
import os
import sys
import time

import numpy as np
from scipy.spatial import cKDTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RNG_SEED = 0
N_AZ = 1800
N_RING = 32
EL_MIN, EL_MAX = -15.0, 45.0
EL_STEP = (EL_MAX - EL_MIN) / (N_RING - 1)
RING_GRID = np.linspace(EL_MIN, EL_MAX, N_RING)

DEG3 = 0.3

MAD_FACTOR = 1.4826

CONE_MARGIN_M = 0.05          # lateral looseness vs map NN spacing for coarse cone test


def read_pcd(path):
    """Read a plain-binary FIELDS x y z (...) PCD; return the xyz columns as float64."""
    with open(path, "rb") as f:
        n = None
        fields = None
        while True:
            ln = f.readline()
            if not ln:
                break
            if ln.startswith(b"#"):
                continue
            parts = ln.split()
            if not parts:
                continue
            if parts[0] == b"FIELDS":
                fields = [x.decode() for x in parts[1:]]
            elif parts[0] == b"POINTS":
                n = int(parts[1])
            elif parts[0] == b"DATA":
                if parts[1] != b"binary":
                    raise RuntimeError("only plain-binary PCD supported: %s" % path)
                break
        if fields is None or n is None:
            raise RuntimeError("bad PCD header: %s" % path)
        nf = len(fields)
        raw = f.read(n * nf * 4)
    pts = np.frombuffer(raw, dtype="<f4").reshape(-1, nf)
    return pts[:, :3].astype(np.float64, copy=True)


def load_gt(path):
    """Return ordered list of (scenario_id, 3x4 pose array) from the GT text file."""
    out = []
    with open(path) as f:
        for line in f:
            t = line.split()
            if len(t) < 13:
                continue
            arr = np.array([float(x) for x in t[1:13]])
            out.append((t[0], arr.reshape(3, 4)))
    return out


def apply_pose(T, pts):
    """pts (n,3) sensor-local -> world: T @ [x,y,z,1]."""
    return pts @ T[:, :3].T + T[:, 3]


def wrap_deg(a):
    return (a + 180.0) % 360.0 - 180.0


def el_az_ray(local):
    """Elevation(deg), azimuth(deg), unit ray of a sensor-frame point."""
    r = np.linalg.norm(local, axis=-1)
    el = np.degrees(np.arcsin(np.clip(local[..., 2] / np.maximum(r, 1e-12), -1.0, 1.0)))
    az = np.degrees(np.arctan2(local[..., 1], local[..., 0]))
    elr = np.radians(el)
    azr = np.radians(az)
    ray = np.stack([np.cos(elr) * np.cos(azr), np.cos(elr) * np.sin(azr), np.sin(elr)], axis=-1)
    return r, el, az, ray


def ring_index(el):
    return np.clip(np.round((el - EL_MIN) / EL_STEP), 0, N_RING - 1).astype(np.int64)


def mad_sigma(x):
    if len(x) == 0:
        return float("nan")
    med = np.median(x)
    return float(MAD_FACTOR * np.median(np.abs(x - med)))


def pooled_stats(vals, groups, n):
    cnt = np.bincount(groups, minlength=n)
    med = np.full(n, np.nan)
    sig = np.full(n, np.nan)
    for g in range(n):
        v = vals[groups == g]
        if len(v) == 0:
            continue
        med[g] = np.median(v)
        sig[g] = MAD_FACTOR * np.median(np.abs(v - med[g]))
    return cnt, med, sig


def round_frac_num(x):
    return float(round(x, 6))


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--tag", required=True, choices=["dev", "latest"])
    ap.add_argument("--max-noise-hits", type=int, default=3000)
    ap.add_argument("--max-miss-cause", type=int, default=2000)
    ap.add_argument("--scan-stride", type=int, default=1)
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "out", "synth_v2"))
    return ap.parse_args()


def main():
    t0 = time.time()
    args = parse_args()
    rng_small = np.random.default_rng(RNG_SEED)
    rng_map = np.random.default_rng(RNG_SEED)

    report = {"tag": args.tag, "caps": {"max_noise_hits": args.max_noise_hits,
                                        "max_miss_cause": args.max_miss_cause,
                                        "scan_stride": args.scan_stride}}

    # ---- data loading -----------------------------------------------------
    gt = load_gt(args.gt)
    poses = {sid: T for sid, T in gt}
    dir_ids = sorted(d for d in os.listdir(args.scenarios)
                     if os.path.isdir(os.path.join(args.scenarios, d))
                     and os.path.exists(os.path.join(args.scenarios, d, "lidar.pcd")))
    scan_ids = [d for d in dir_ids if d in poses]
    if not scan_ids:
        raise SystemExit("no scenario dirs matched GT ids in %s" % args.scenarios)
    scans = []
    for sid in scan_ids:
        scans.append((sid, poses[sid], read_pcd(os.path.join(args.scenarios, sid, "lidar.pcd"))))
    n_scans = len(scans)
    report["n_scans"] = n_scans
    print("loaded %d scans in %.1fs" % (n_scans, time.time() - t0))

    print("loading map...")
    tm = time.time()
    map_xyz = read_pcd(args.map)
    report["map"] = {"n_points": int(map_xyz.shape[0])}
    print("map %s in %.1fs" % (map_xyz.shape, time.time() - tm))
    tree_full = cKDTree(map_xyz)

    # ---- ring / azimuth stats ----------------------------------------------
    el_sum = np.zeros(N_RING)
    el_sq = np.zeros(N_RING)
    el_cnt = np.zeros(N_RING, dtype=np.int64)
    az2_sum = np.zeros(N_RING)          # circular residual vs endpoint-inclusive grid
    az2_sq = np.zeros(N_RING)
    az2_cnt = np.zeros(N_RING, dtype=np.int64)

    grid1 = -180.0 + 0.2 * np.arange(N_AZ)                      # uniform 0.2 step
    grid2 = np.linspace(-180.0, 180.0, N_AZ)                    # endpoint inclusive

    az15_all = []                                                # ring-15 azimuths per scan
    per_scan_minr, per_scan_maxr = [], []
    n_below = 0
    n_scans_below = 0
    slot0_fired = False
    first_rings, last_rings = None, None
    ring_nd_fracs, az15_asc_fracs = [], []
    dup_per_scan = []

    class MaskBuf:
        pass

    for si, (sid, T, pts) in enumerate(scans):
        r, el, az, _ = el_az_ray(pts)
        ring = ring_index(el)
        per_scan_minr.append(float(r.min()))
        per_scan_maxr.append(float(r.max()))
        n_below += int(np.count_nonzero(r < 0.51))
        if np.any(r < 0.51):
            n_scans_below += 1

        cnt = np.bincount(ring, minlength=N_RING)
        el_sum += np.bincount(ring, weights=el, minlength=N_RING)
        el_sq += np.bincount(ring, weights=el * el, minlength=N_RING)
        el_cnt += cnt

        # slot vs endpoint-inclusive grid -- used only for per-ring az residual stats
        # seam fold: az ~ +180 is the same physical ray as slot 0 (az ~ -180)
        k2 = np.mod(np.round((az + 180.0) / (360.0 / (N_AZ - 1))).astype(np.int64), N_AZ)
        res2 = wrap_deg(az - grid2[k2])
        az2_cnt += cnt
        az2_sum += np.bincount(ring, weights=res2, minlength=N_RING)
        az2_sq += np.bincount(ring, weights=res2 * res2, minlength=N_RING)
        # slot0-of-a-360-window fires only for points actually AT az -180 (not the +180 seam)
        if np.count_nonzero(np.abs(az + 180.0) < 0.05):
            slot0_fired = True

        m15 = ring == 15
        if np.count_nonzero(m15):
            az15_all.append(az[m15])

        if si == 0:
            first_rings = ring[:8].astype(int).tolist()
            last_rings = ring[-8:].astype(int).tolist()
        ring_nd_fracs.append(float(np.mean(np.diff(ring) >= 0)))
        az15 = az[m15]
        if len(az15) > 1:
            az15_asc_fracs.append(float(np.mean(np.diff(az15) > 0)))

        # duplicate slots: beams 0 (az=-180) and 1799 (az=+180) coincide when the grid is
        # endpoint-inclusive; both return as a pair of points near the seam in one ring.
        seam_mask = np.abs(wrap_deg(az - 180.0)) < 0.1
        seam_per_ring = np.bincount(ring[seam_mask], minlength=N_RING)
        dup_per_scan.append(int(np.count_nonzero(seam_per_ring >= 2)))

    ring_el_mean = el_sum / np.maximum(el_cnt, 1)
    ring_el_sd = np.sqrt(np.maximum(el_sq / np.maximum(el_cnt, 1) - (el_sum / np.maximum(el_cnt, 1)) ** 2, 0))
    az2_sd = np.sqrt(np.maximum(az2_sq / np.maximum(az2_cnt, 1) - (az2_sum / np.maximum(az2_cnt, 1)) ** 2, 0))
    ring_el_mean = np.where(el_cnt > 0, ring_el_mean, np.nan)

    n_pts = np.array([len(s[2]) for s in scans])

    report["points_per_scan"] = {
        "min": int(n_pts.min()), "max": int(n_pts.max()),
        "mean": round_frac_num(float(n_pts.mean()))}

    # ---- azimuth grid hypothesis fit ---------------------------------------
    az15_all = np.concatenate(az15_all)

    def slot_resid(step, phase, az):
        k = np.mod(np.round((az - phase) / step).astype(np.int64), N_AZ)
        return wrap_deg(az - (phase + step * k))

    res1 = slot_resid(0.2, -180.0, az15_all)
    res2_15 = slot_resid(360.0 / (N_AZ - 1), -180.0, az15_all)

    # Free fit: grid-search step (uniform 0.2-ish), phase = circular mean of the residual
    # against a -180-anchored grid of that step. Anchored so the reported phase is the
    # grid's offset from the symmetric [-180,180) frame.
    best = (0.2, -180.0, np.inf)
    for s in np.linspace(0.19980, 0.20045, 651):
        k = np.mod(np.round((az15_all + 180.0) / s).astype(np.int64), N_AZ)
        r_deg = wrap_deg(az15_all - (-180.0 + s * k))
        p = float(np.degrees(np.arctan2(np.mean(np.sin(np.radians(r_deg))),
                                        np.mean(np.cos(np.radians(r_deg))))))
        rr = wrap_deg(az15_all - ((-180.0 + p) + s * k))
        mx = float(np.max(np.abs(rr)))
        if mx < best[2]:
            best = (float(s), -180.0 + p, mx)
    step, phase, _ = best
    res_fit = slot_resid(step, phase, az15_all)
    step = float(step)
    phase = float(phase)
    az_fit_sd = float(np.std(res_fit))
    az_fit_max = float(np.max(np.abs(res_fit)))

    beams = {
        "ring_elevations": [round_frac_num(x) for x in ring_el_mean],
        "ring_el_sd_deg_max": round_frac_num(float(np.nanmax(ring_el_sd))),
        "ring_az_sd_deg_max": round_frac_num(az_fit_sd),
        "az_hypotheses": {
            "uniform_0p2_max_res": round_frac_num(float(np.max(np.abs(res1)))),
            "inclusive_linspace_max_res": round_frac_num(float(np.max(np.abs(res2_15)))),
            "fitted": {
                "step": round_frac_num(step),
                "phase": round_frac_num(phase),
                "resid_max": round_frac_num(float(np.max(np.abs(res_fit)))),
                "resid_mean": round_frac_num(float(np.mean(np.abs(res_fit)))),
                "resid_sd": round_frac_num(float(np.std(res_fit))),
            },
        },
        "dup_slots_per_scan": {
            "mean": round_frac_num(float(np.mean(dup_per_scan))),
            "max": int(np.max(dup_per_scan)),
        },
        "file_order": {
            "ring_major_mean_frac": round_frac_num(float(np.mean(ring_nd_fracs))),
            "ring_major_min_frac": round_frac_num(float(np.min(ring_nd_fracs))),
            "first_rings": first_rings,
            "last_rings": last_rings,
            "az_mono_frac_ring15_mean": round_frac_num(float(np.mean(az15_asc_fracs))) if az15_asc_fracs else None,
            "az_mono_frac_ring15_min": round_frac_num(float(np.min(az15_asc_fracs))) if az15_asc_fracs else None,
        },
    }
    # step spacing -> verdict (whichever hypothesis has ~1e-3 vs ~0.1 max residual wins)
    res_U = float(np.max(np.abs(res1)))
    res_I = float(np.max(np.abs(res2_15)))
    if res_U < res_I / 10.0:
        az_verdict = "uniform 0.2-deg step grid, phase -180 (drift-free; seam pair at +/-180)"
    elif res_I < res_U / 10.0:
        az_verdict = "endpoint-inclusive linspace(-180,180,1800): step 0.200111"
    else:
        az_verdict = "neither (fitted step %.6f phase %+.6f, maxres U %.4f / I %.4f)" % (step, phase, res_U, res_I)
    if slot0_fired:
        az_verdict += " ; slot0 (az=-180) fires"
    else:
        az_verdict += " ; slot0 (az=-180) never fires, seam pair all at +180"
    beams["az_verdict"] = az_verdict
    report["beams"] = beams
    print("beam grid done (fitted step %.6f phase %+.6f) %.1fs" % (step, phase, time.time() - t0))

    # ---- C. missing beams ---------------------------------------------------
    missing_per_ring = np.zeros(N_RING, dtype=np.int64)
    missing_pool = []
    az_grid = phase + step * np.arange(N_AZ)          # set azimuth grid (fitted)
    endpoint_inclusive = abs(step - 360.0 / (N_AZ - 1)) < 2e-5
    n_distinct = N_AZ - 1 if endpoint_inclusive else N_AZ
    for si, (sid, T, pts) in enumerate(scans):
        r, el, az, _ = el_az_ray(pts)
        ring = ring_index(el)
        k = np.clip(np.round((az - phase) / step), 0, N_AZ - 1).astype(np.int64)
        occ = np.zeros((N_RING, N_AZ), dtype=bool)
        occ[ring, k] = True
        # merged occupancy: beam 0 and beam 1799 are the same physical ray on the
        # endpoint-inclusive grid (both measure az ~ +180), so count them once
        if endpoint_inclusive:
            occ[:, 0] |= occ[:, N_AZ - 1]
        miss = ~occ[:, 1 if endpoint_inclusive else 0:]
        per_ring = miss.sum(axis=1)
        missing_per_ring += per_ring
        for rr in range(N_RING):
            slots = np.flatnonzero(miss[rr])
            for kk in slots:
                missing_pool.append((si, int(rr), int(kk + (1 if endpoint_inclusive else 0))))

    missing = {"per_ring": [int(x) for x in missing_per_ring],
               "per_ring_avg_per_scan": [round_frac_num(x / n_scans) for x in missing_per_ring],
               "n_distinct_beams_per_ring": n_distinct}
    print("missing beams: total %d (%.1f/scan)" % (len(missing_pool), len(missing_pool) / n_scans))

    # cause test on a sample
    n_sample = min(args.max_miss_cause, len(missing_pool))
    sel_idx = rng_small.choice(len(missing_pool), size=n_sample, replace=False)
    sel = [missing_pool[i] for i in sel_idx]

    ring_el_sensor = np.where(np.isfinite(ring_el_mean), ring_el_mean, RING_GRID)
    rays_local = np.empty((len(sel), 3))
    origins = np.empty((len(sel), 3))
    rays_world = np.empty((len(sel), 3))
    for j, (si, rr, kk) in enumerate(sel):
        sid, T, _ = scans[si]
        elr = np.radians(ring_el_sensor[rr])
        azr = np.radians(az_grid[kk])
        d = np.array([np.cos(elr) * np.cos(azr), np.cos(elr) * np.sin(azr), np.sin(elr)])
        rays_local[j] = d
        origins[j] = T[:, 3]
        rays_world[j] = d @ T[:, :3].T

    D = np.linspace(0.5, 200.0, 400)
    cone_r = D * np.tan(np.radians(DEG3)) + CONE_MARGIN_M
    samples = origins[:, None, :] + rays_world[:, None, :] * D[None, :, None]
    sflat = samples.reshape(-1, 3)
    nn_d, nn_i = tree_full.query(sflat, k=1)
    nn_d = nn_d.reshape(len(sel), -1)
    nn_i = nn_i.reshape(len(sel), -1)
    # plan-faithful angular cone test: dot(ray, (p-pos)/|p-pos|) > cos(0.3 deg)
    pnear = map_xyz[nn_i]
    rel = pnear - origins[:, None, :]
    rn = np.linalg.norm(rel, axis=-1)
    dot = np.sum((rel / np.maximum(rn[:, :, None], 1e-12)) * rays_world[:, None, :], axis=-1)
    covered_strict = (dot > np.cos(np.radians(DEG3))) & (rn > 0.5) & (rn < 200.0)
    # loose surrogate: nearest map point within the cone cross-section (+sampling margin)
    covered_loose = nn_d <= cone_r[None, :]

    def classify(covered):
        under = covered & (D[None, :] < 70.0)
        beyond = covered & (D[None, :] >= 70.0)
        cause = np.array(["unexplained"] * len(sel))
        cause[(~under.any(axis=1)) & beyond.any(axis=1)] = "beyond70"
        cause[(~under.any(axis=1)) & (~beyond.any(axis=1))] = "no_geometry"
        return {k: int(np.count_nonzero(cause == k)) for k in ("beyond70", "no_geometry", "unexplained")}

    c = classify(covered_strict)
    n_sam = len(sel)
    missing["cause"] = {
        "beyond70": round_frac_num(c["beyond70"] / max(n_sam, 1)),
        "no_geometry": round_frac_num(c["no_geometry"] / max(n_sam, 1)),
        "unexplained": round_frac_num(c["unexplained"] / max(n_sam, 1)),
        "beyond70_n": c["beyond70"], "no_geometry_n": c["no_geometry"], "unexplained_n": c["unexplained"],
        "n_sampled": n_sam, "cone_halfangle_deg": DEG3,
        "cone_test": "dot(ray,(p-pos)/norm) > cos(0.3deg), p in [0.5,200)m over ray samples every 0.5 m"}
    missing["cause_margin"] = {k: round_frac_num(v / max(n_sam, 1))
                               for k, v in classify(covered_loose).items()}
    missing["cause_margin"]["n_sampled"] = n_sam
    report["missing"] = missing
    print("missing cause (strict cone): beyond70=%d no_geom=%d unexplained=%d (sampled %d) %.1fs"
          % (c["beyond70"], c["no_geometry"], c["unexplained"], n_sam, time.time() - t0))

    # ---- D. range limits -----------------------------------------------------
    minr = np.array(per_scan_minr)
    maxr = np.array(per_scan_maxr)
    n_at_70 = 0
    below_pts = []
    n_exact = 0
    for (sid, T, pts) in scans:
        r, el, az, ray = el_az_ray(pts)
        n_at_70 += int(np.count_nonzero(r >= 69.99))
        n_exact += int(np.count_nonzero(np.abs(r - 0.5) < 1e-4))
        m = r < 0.51
        if np.count_nonzero(m):
            below_pts.append((T, pts[m], el[m], az[m], r[m]))
    below = {"verdict": None, "n_clamp": 0, "n_drop": 0, "n_clamp_margin": 0, "n_total": n_below,
             "n_exact_0p5": int(n_exact)}
    c3 = np.cos(np.radians(DEG3))
    n_clamp = 0
    n_drop = 0
    n_clamp_margin = 0
    for T, psub, el, az, rsub in below_pts:
        o = T[:, 3]
        for j in range(len(psub)):
            h = psub[j]
            r0 = rsub[j]
            elr = np.radians(el[j])
            azr = np.radians(az[j])
            d = np.array([np.cos(elr) * np.cos(azr), np.cos(elr) * np.sin(azr), np.sin(elr)])
            dw = d @ T[:, :3].T
            idx = tree_full.query_ball_point(o, 2.0)
            if len(idx) == 0:
                n_drop += 1
                continue
            rel = map_xyz[idx] - o
            R = np.linalg.norm(rel, axis=1)
            m = R < 0.6
            rel = rel[m]
            R = R[m]
            if len(R) == 0:
                n_drop += 1
                continue
            along = rel @ dw
            dot = (rel / R[:, None]) @ dw
            in_cone = dot > c3
            along_ok = (along > 0) & (along < 0.5)
            perp = np.linalg.norm(rel - along[:, None] * dw[None, :], axis=1)
            if np.any(in_cone & (R < 0.5)):
                n_clamp += 1
                n_clamp_margin += 1
            elif np.any((perp < 0.06) & along_ok):
                n_clamp_margin += 1
                n_drop += 1
            else:
                n_drop += 1
    below["n_clamp"] = n_clamp
    below["n_drop"] = n_drop
    below["n_clamp_margin"] = n_clamp_margin
    if n_below > 0:
        frac_margin = n_clamp_margin / n_below
        below["verdict"] = "clamp" if frac_margin >= 0.8 else ("drop" if frac_margin <= 0.2 else "mixed")
    else:
        below["verdict"] = "none"

    range_out = {
        "min_r": round_frac_num(float(minr.min())),
        "n_below_0p51": int(n_below),
        "n_scans_below_0p51": int(n_scans_below),
        "min_per_scan_p50": round_frac_num(float(np.median(minr))),
        "clamp_or_drop": below,
        "max_r_global": round_frac_num(float(maxr.max())),
        "max_r_dist": {
            "p50": round_frac_num(float(np.median(maxr))),
            "p99": round_frac_num(float(np.quantile(maxr, 0.99))),
            "max": round_frac_num(float(maxr.max())),
        },
        "n_at_70_cap": int(n_at_70),
    }
    report["range"] = range_out
    print("range: min %.4f max %.4f below0.51=%d %.1fs" % (minr.min(), maxr.max(), n_below, time.time() - t0))

    # ---- E. noise + perpendicular offset ------------------------------------
    stride = args.scan_stride
    noise_scans = scans[::stride]
    print("noise block: %d scans (stride %d), cap %d hits/scan" % (len(noise_scans), stride, args.max_noise_hits))

    Aw, Dw, Rh, Rg, Co = [], [], [], [], []
    for (sid, T, pts) in noise_scans:
        n_sel = min(args.max_noise_hits, len(pts))
        idx = np.sort(rng_small.choice(len(pts), size=n_sel, replace=False))
        sub = pts[idx]
        r, el, az, ray = el_az_ray(sub)
        origin = T[:, 3]
        Aw.append(apply_pose(T, sub))
        Dw.append(ray @ T[:, :3].T)
        Rh.append(r)
        Rg.append(ring_index(el))
        Co.append(np.tile(origin, (n_sel, 1)))

    Aw = np.concatenate(Aw)
    Dw = np.concatenate(Dw)
    Rh = np.concatenate(Rh)
    Rg = np.concatenate(Rg)
    Co = np.concatenate(Co)
    n_hit = Aw.shape[0]
    print("noise hits: %d" % n_hit)

    tq = time.time()
    kdist, kidx = tree_full.query(Aw, k=30)
    print("kNN %.1fs" % (time.time() - tq))

    neigh = map_xyz[kidx]                       # (n,30,3)
    cntr = neigh.mean(axis=1)
    cen = neigh - cntr[:, None, :]
    cov = np.einsum("nki,nkj->nij", cen, cen) / 30.0
    ev = np.linalg.eigh(cov)                    # (w (n,3), v (n,3,3))
    w, v = ev[0], ev[1]
    resid = np.sqrt(np.clip(w[:, 0], 0, None))
    planarity = w[:, 2] / np.maximum(w[:, 1], 1e-12)
    ok16 = kdist[:, 15] < 0.30
    # planar gate: low normal residual AND not line-like (the in-plane eigenvalues are
    # comparable instead of strongly anisotropic; w[2]/w[1] < 5 rejects thin bars/edges)
    planar = (resid < 0.05) & (planarity < 5.0) & ok16

    nvec = v[:, :, 0]
    flip = np.einsum("ni,ni->n", Dw, nvec) < 0
    nvec[flip] = -nvec[flip]
    cos_inc = np.einsum("ni,ni->n", Dw, nvec)
    usable = planar & (cos_inc > 0.15)

    # perpendicular offset
    hworld = Co + Rh[:, None] * Dw
    dn = np.einsum("ni,ni->n", Dw, nvec)
    t_plane = np.einsum("ni,ni->n", cntr - Co, nvec) / np.maximum(np.abs(dn), 1e-12)
    off = np.einsum("ni,ni->n", hworld - cntr, nvec)
    along = Rh - t_plane

    use = usable
    n_use = int(np.count_nonzero(use))
    print("gated/usable hits: %d / %d (%.1fs)" % (n_use, n_hit, time.time() - t0))

    inc_edges = np.array([0.15, 0.40, 0.70, 0.90, 1.000001])
    up_edges = np.array([0.0, 5.0, 15.0, 40.0, 1e9])
    rg_edges = np.array([0, 8, 16, 24, 32])

    def bin_idx(x, edges):
        return np.searchsorted(edges[:-1], x, side="right") - 1

    if n_use:
        inc = bin_idx(cos_inc[use], inc_edges)
        rngb = bin_idx(Rh[use], up_edges)
        rgrp = bin_idx(Rg[use].astype(np.float64), rg_edges)
        wz = hworld[use, 2]
        cls = np.full(np.count_nonzero(use), "wall", dtype="U8")
        cls[wz < 0.30] = "floor"
        cls[(wz >= 1.0) & (wz <= 7.0)] = "rack"
        cls[wz > 10.0] = "roof"

        def per_bin(vals, groups):
            cnt, med, sig = pooled_stats(vals, groups, 4)
            return [{"count": int(cnt[i]), "med": round_frac_num(med[i]),
                     "mad_sigma": round_frac_num(sig[i])} for i in range(4)]

        off_inc = per_bin(off[use], inc)
        along_inc = per_bin(along[use], inc)
        off_rng = per_bin(off[use], rngb)
        along_rng = per_bin(along[use], rngb)

        off_class = {}
        for cname in ("floor", "wall", "roof", "rack"):
            m = cls == cname
            off_class[cname] = {"count": int(np.count_nonzero(m)),
                                "med": round_frac_num(float(np.median(off[use][m]))) if np.any(m) else None}
        by_ir = []
        for i in range(4):
            row = []
            for j in range(4):
                m = (inc == i) & (rngb == j)
                v = off[use][m]
                if len(v):
                    row.append({"inc": inc_edges[i], "range": j, "count": int(len(v)),
                                        "off_med": round_frac_num(float(np.median(v))),
                                        "off_sig": round_frac_num(mad_sigma(v)),
                                        "along_med": round_frac_num(float(np.median(along[use][m]))),
                                        "along_sig": round_frac_num(mad_sigma(along[use][m]))})
                else:
                    row.append({"inc": inc_edges[i], "range": j, "count": 0,
                                "off_med": None, "off_sig": None, "along_med": None, "along_sig": None})
            by_ir.append(row)

        bedges = [(0.15, 0.40), (0.40, 0.70), (0.70, 0.90), (0.90, 1.00)]
        sig_off = np.array([round_frac_num(x["mad_sigma"]) if x["mad_sigma"] == x["mad_sigma"] else np.nan for x in off_inc])
        sig_along = np.array([round_frac_num(x["mad_sigma"]) if x["mad_sigma"] == x["mad_sigma"] else np.nan for x in along_inc])
        ratio = [round_frac_num(si / so) if (so == so and si == si and so > 0) else None
                 for si, so in zip(sig_along, sig_off)]

        # additive/multiplicative tag: compare sigma vs mean |cos(incidence)| per band.
        # along-ray additive noise -> sigma_off ~ |cos|*sigma_along (high corr off~cos, along flat)
        # perpendicular-normal noise -> sigma_off flat.
        cmean = np.array([0.275, 0.55, 0.80, 0.95])
        fin = np.isfinite(sig_off) & np.isfinite(sig_along)
        corr_off = float(np.corrcoef(cmean[fin], sig_off[fin])[0, 1]) if fin.sum() > 1 else np.nan
        corr_along = float(np.corrcoef(cmean[fin], sig_along[fin])[0, 1]) if fin.sum() > 1 else np.nan
        if corr_off == corr_off and corr_off > 0.6 and corr_along < corr_off:
            noise_tag = "along-ray-additive"
        elif corr_off == corr_off and abs(corr_off) < 0.4:
            noise_tag = "perpendicular-normal-additive"
        else:
            noise_tag = "mixed"
        # multiplicative (range-dependent) check from the range-band along-residual sigma
        along_rng_sig = np.array([x["mad_sigma"] if x["mad_sigma"] == x["mad_sigma"] else np.nan
                                  for x in along_rng])
        along_rng_cnt = np.array([x["count"] for x in along_rng])
        if np.all(np.isfinite(along_rng_sig)) and along_rng_sig[1] > 0 \
                and along_rng_cnt[3] >= 4000 and along_rng_sig[3] / along_rng_sig[1] > 1.6:
            noise_tag += "-multiplicative-by-range"
        offmed = np.array([round_frac_num(x["med"]) if x["med"] == x["med"] else np.nan for x in off_inc])
        if np.all(np.isfinite(offmed[1:])):
            span = float(np.nanmax(np.abs(np.diff(offmed))))
            off_tag = "constant-normal-offset" if span < 0.05 else "incidence-varying"
        else:
            off_tag = "unknown"
    else:
        off_inc = along_inc = off_rng = along_rng = [{"count": 0, "med": None, "mad_sigma": None}] * 4
        off_class = {c: {"count": 0, "med": None} for c in ("floor", "wall", "roof", "rack")}
        by_ir = []
        ratio = [None] * 4
        noise_tag = "no-hits"
        off_tag = "no-hits"
        sig_off = sig_along = np.full(4, np.nan)
        offmed = np.full(4, np.nan)

    noise = {
        "gates": {"occurrence": "k=30 NN, >=16 within 0.30 m",
                  "planar": "residual_sd < 0.05 m and w2/w1 < 5 (not line-like); w=ascending PCA eigenvalues",
                  "incidence": "|cos(incidence)| > 0.15 (normal oriented toward sensor)"},
        "n_scans_used": len(noise_scans),
        "n_hits_total": int(n_hit),
        "n_hits_gated": n_use,
        "off": {"by_incidence": off_inc, "median_by_class": off_class,
                "by_range": off_rng, "overall": {"med": round_frac_num(float(np.median(off[use]))) if n_use else None,
                                                 "mad_sigma": round_frac_num(mad_sigma(off[use])) if n_use else None}},
        "along": {"by_incidence": along_inc, "by_range": along_rng,
                  "overall": {"med": round_frac_num(float(np.median(along[use]))) if n_use else None,
                              "mad_sigma": round_frac_num(mad_sigma(along[use])) if n_use else None}},
        "ratio_along_over_off_by_incidence": ratio,
        "by_incidence_range": by_ir,
        "tags": {"noise": noise_tag, "offset": off_tag, "offset_med_span_m": None},
    }
    report["noise"] = noise
    print("noise: off_med_inc=%s off_sig_inc=%s tag=%s" % (offmed.tolist(), sig_off.tolist(), noise_tag))

    # ---- F. map noise ---------------------------------------------------------
    map_out = {"plane_resid_sd": None, "nn_spacing": {"median": None, "p90": None, "max": None},
               "by_class": {}}
    dt = time.time()
    n_map = map_xyz.shape[0]
    msel = rng_map.choice(n_map, size=min(200000, n_map), replace=False)
    msel = np.sort(msel)
    md, mi = tree_full.query(map_xyz[msel], k=24)
    mphase = md[:, -1] < 0.30
    msel_g = msel[mphase]
    g = map_xyz[mi[mphase]]
    cg = g.mean(axis=1)
    gc = g - cg[:, None, :]
    cov = np.einsum("nki,nkj->nij", gc, gc) / 24.0
    ev = np.linalg.eigh(cov)
    w, v = ev[0], ev[1]
    planet = np.sqrt(np.clip(w[:, 0], 0, None))
    nz = v[:, 2, 0]
    wz = map_xyz[msel_g][:, 2]
    cls = np.full(len(planet), "wall", dtype="U8")
    horiz = np.abs(nz) > 0.9
    cls[horiz & (wz < 1.0)] = "floor"
    cls[horiz & (wz > 9.0)] = "roof"
    cls[horiz & (wz >= 1.0) & (wz <= 9.0)] = "rack"

    sp_d, _ = tree_full.query(map_xyz[rng_map.choice(n_map, size=min(100000, n_map), replace=False)], k=2)
    sp = sp_d[:, 1]
    map_out["plane_resid_sd"] = round_frac_num(float(np.mean(planet)))
    map_out["nn_spacing"] = {"median": round_frac_num(float(np.median(sp))),
                             "p90": round_frac_num(float(np.quantile(sp, 0.90))),
                             "max": round_frac_num(float(sp.max()))}
    for cname in ("floor", "wall", "roof", "rack"):
        m = cls == cname
        if np.any(m):
            map_out["by_class"][cname] = {
                "count": int(np.count_nonzero(m)),
                "plane_resid_sd": round_frac_num(float(np.mean(planet[m]))),
                "z_p05": round_frac_num(float(np.quantile(wz[m], 0.05))),
                "z_p95": round_frac_num(float(np.quantile(wz[m], 0.95))),
            }
    report["map"] = {"n_points": int(n_map), **map_out}
    report["map"]["float32_note"] = "map points stored as float32; all analysis in float64"
    print("map noise done %.1fs" % (time.time() - dt))

    # ---- write + markdown ---------------------------------------------------
    out = dict(report)
    out["generated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    os.makedirs(args.out_dir, exist_ok=True)
    path = os.path.join(args.out_dir, "sensor_model_%s.json" % args.tag)
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print("wrote %s" % path)

    print("elapsed %.1fs" % (time.time() - t0))
    print_markdown(out)


def print_markdown(out):
    nb = out["beams"]
    rn = out["range"]
    ms = out["missing"]
    ns = out["noise"]
    mp = out["map"]
    x = nb["az_hypotheses"]["fitted"]
    oi = ns["off"]["by_incidence"]
    ai = ns["along"]["by_incidence"]
    bands = ["0.15-0.40", "0.40-0.70", "0.70-0.90", "0.90-1.00"]
    pp = out["points_per_scan"]

    L = []
    L.append("### sensor model — %s (%d scans)" % (out["tag"], out["n_scans"]))
    L.append("")
    L.append("| metric | value |")
    L.append("|---|---|")
    L.append("| scans | %d |" % out["n_scans"])
    L.append("| points/scan | min %d / max %d / mean %.1f |" % (pp["min"], pp["max"], pp["mean"]))
    L.append("| range r | min %.4f m / max %.2f m / p50 of per-scan max %.2f / max %.2f |"
             % (rn["min_r"], rn["max_r_global"], rn["max_r_dist"]["p50"], rn["max_r_dist"]["max"]))
    L.append("| rings | %d elev %+.2f..%+.2f, ring-el sd max %.2e deg |"
             % (len(nb["ring_elevations"]), nb["ring_elevations"][0], nb["ring_elevations"][-1],
                nb["ring_el_sd_deg_max"]))
    L.append("| az grid | %s (fitted step %.6f phase %+.5f; resid max %.2e deg; az sd %.2e) |"
             % (nb["az_verdict"], x["step"], x["phase"], x["resid_max"], nb["ring_az_sd_deg_max"]))
    L.append("| az worst 0.2-grid | uniform_0p2 resid max %.3f deg / inclusive-linspace max %.2e deg |"
             % (nb["az_hypotheses"]["uniform_0p2_max_res"], nb["az_hypotheses"]["inclusive_linspace_max_res"]))
    L.append("| dup slots/scan | mean %.1f |" % nb["dup_slots_per_scan"]["mean"])
    fo = nb["file_order"]
    L.append("| file order | ring-major monotone %.3f ; first rings %s last rings %s ; ring15 az ascending %.4f |"
             % (fo["ring_major_mean_frac"], fo["first_rings"], fo["last_rings"], fo["az_mono_frac_ring15_mean"]))
    per_ring = ms["per_ring"]
    L.append("| missing/scan | total %.1f ; rings 0-7 %d 8-12 %d 13-31 %d |"
             % (sum(per_ring) / out["n_scans"], sum(per_ring[0:8]), sum(per_ring[8:13]), sum(per_ring[13:])))
    c = ms["cause"]
    L.append("| missing cause | beyond70 %.3f / no_geometry %.3f / unexplained %.3f (sampled %d) |"
             % (c["beyond70"], c["no_geometry"], c["unexplained"], c["n_sampled"]))
    if "cause_margin" in ms:
        cm = ms["cause_margin"]
        L.append("| missing cause (loose cone) | beyond70 %.3f / no_geometry %.3f / unexplained %.3f |"
                 % (cm["beyond70"], cm["no_geometry"], cm["unexplained"]))
    rb = rn["clamp_or_drop"]
    L.append("| r<0.51 | n=%d ; clamp %d / drop %d / clamp-margin %d -> verdict %s |"
             % (rb["n_total"], rb["n_clamp"], rb["n_drop"], rb["n_clamp_margin"], rb["verdict"]))
    L.append("| r>=69.99 | %d points ; per-scan max p50 %.3f p99 %.3f |"
             % (rn["n_at_70_cap"], rn["max_r_dist"]["p50"], rn["max_r_dist"]["p99"]))
    L.append("| off per incidence | " + " ; ".join(
        "%s med %s sig %s" % (b, oi[i]["med"], oi[i]["mad_sigma"]) for i, b in enumerate(bands)) + " |")
    L.append("| r_along per incidence | " + " ; ".join(
        "%s med %s sig %s" % (b, ai[i]["med"], ai[i]["mad_sigma"]) for i, b in enumerate(bands)) + " |")
    L.append("| off median by class | " + " ; ".join(
        "%s %s" % (k, v["med"]) for k, v in ns["off"]["median_by_class"].items()) + " |")
    L.append("| noise tag | %s ; offset %s ; ratio along/off %s |"
             % (ns["tags"]["noise"], ns["tags"]["offset"], ns["ratio_along_over_off_by_incidence"]))
    L.append("| map | plane-residual sd %.4f ; nn spacing med %.3f / p90 %.3f / max %.3f %s |"
             % (mp["plane_resid_sd"], mp["nn_spacing"]["median"], mp["nn_spacing"]["p90"],
                mp["nn_spacing"]["max"], mp.get("float32_note", "")))
    if "by_class" in mp:
        bc = mp["by_class"]
        L.append("| map by class | " + " ; ".join(
            "%s n=%d res-sd %.4f%s" % (k, v.get("count", 0), v.get("plane_resid_sd", 0),
                                       "" if "z_p05" not in v else " z[.05..95]=%.2f..%.2f" % (v["z_p05"], v["z_p95"]))
            for k, v in bc.items()) + " |")
    L.append("| caps | max_noise_hits %d, max_miss_cause %d, scan_stride %d (noise hits/scan) |"
             % (out["caps"]["max_noise_hits"], out["caps"]["max_miss_cause"], out["caps"]["scan_stride"]))
    print("\n".join(L))


if __name__ == "__main__":
    main()