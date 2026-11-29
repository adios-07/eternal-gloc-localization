#!/usr/bin/env python3
"""Phase 3 validation harness for the ray-casting renderer (docs/SYNTHETIC_DATA_V2_PLAN.md).

Pairs real and synthetic scans at the same 40 dev poses and measures the four
pre-registered tiers:

  tier 1  per-beam: exact (ring, azimuth) pairing -> median |dr|, RMSE, p90,
          frac |dr| > 0.5 m, hit/miss disagreement, by range band and ring group
  tier 2  per-scan: points, frac(r<5.3), range-histogram JSD, Chamfer (both
          directions), F-score @ 5 cm
  tier 3  ICP at GT (production params: crop 25 / match 0.1 / max_nn 10 / GM 0.02):
          e_t, e_r, fitness, inlier RMSE; real raw + x-bias-corrected; synth
          fitted x-bias (diagnostic control, expect ~0)
  tier 4  end-to-end from existing submissions (--real-sub / --synth-sub):
          SR@fine, e_t, |dx|/|dy| split, paired one-sided test that synthetic
          is NOT better than real

Split (pre-registered): default_rng(20260917).permutation(40) -> 20 calibration /
20 held-out. --half heldout refuses to run unless docs/SYNTHETIC_DATA_V2.md still
contains the frozen threshold table (mechanical guard against tuning on held-out).

Usage:
  python tools/synth_validate.py --real scenarios/dev/A --synth /tmp/synth40/A \
      --gt scenarios/dev/gt/A.txt --map map/prior_map.pcd \
      --real-sub /tmp/icp_real40 --synth-sub /tmp/icp_synth40 \
      --half calib [--old-synth out/synth_k5/A]
"""

import argparse
import json
import os
import sys
import time

import numpy as np
from scipy.spatial import cKDTree
from scipy.stats import wilcoxon

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "baselines"))
sys.path.insert(0, os.path.join(ROOT, "eval"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from common.icp import crop_map_near                       # noqa: E402
from gloc_pipeline_v2 import refine_pose, SENSOR_HEIGHT_M  # noqa: E402
from io_formats import load_gt                             # noqa: E402
from icp_metrics import measure as icp_measure             # noqa: E402

N_RING = 32
EL_MIN, EL_MAX = -15.0, 45.0
EL_STEP = (EL_MAX - EL_MIN) / (N_RING - 1)
N_AZ = 1800
AZ_STEP = 360.0 / (N_AZ - 1)          # dev grid: endpoint-inclusive linspace
N_BEAMS_DISTINCT = N_RING * (N_AZ - 1)  # slot 0 never fires on dev (57,568)

SPLIT_SEED = 20260917
SPLIT_N = 40

# tier-3 production ICP params (identical to docs/SYNTHETIC_DATA_V2.md §4.1)
ICP_CROP_M = 25.0
ICP_MATCH_M = 0.1
ICP_MAX_NN = 10
ICP_KERNEL = "gm"
ICP_KERNEL_SCALE = 0.02
ICP_ITERS = 30
ICP_NORMAL_RADIUS = 0.5

# frozen thresholds (docs/SYNTHETIC_DATA_V2.md §4 table)
GATE = {
    "t1_median_dr": 0.03,        # 1.5 x noise floor (sigma 0.02)
    "t1_frac_gt_0p5": 0.03,
    "t1_disagree": 0.02,         # of 57,600
    "t2_frac_near": 0.02,        # +-0.02 for >= 18/20
    "t2_points": 0.015,          # +-1.5 %
    "t2_fscore": 0.85,
    "t3_ratio": (0.5, 2.0),
    "t3_fitness_mean": 0.02,
    "t3_fitness_frac": 0.03,     # <= 0.03 on >= 18/20
    "t4_mean_ratio": 1.5,
}
FROZEN_MARKER = "within ±0.02 for ≥ 18/20"


def read_pcd(path):
    with open(path, "rb") as f:
        n = None
        fields = None
        while True:
            ln = f.readline()
            if not ln:
                break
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
    return np.frombuffer(raw, dtype="<f4").reshape(-1, nf)[:, :3].astype(np.float64, copy=True)


def el_az_ray(local):
    r = np.linalg.norm(local, axis=-1)
    el = np.degrees(np.arcsin(np.clip(local[..., 2] / np.maximum(r, 1e-12), -1.0, 1.0)))
    az = np.degrees(np.arctan2(local[..., 1], local[..., 0]))
    return r, el, az


def ring_index(el):
    return np.clip(np.round((el - EL_MIN) / EL_STEP), 0, N_RING - 1).astype(np.int64)


def az_slot(az):
    return np.clip(np.round((az + 180.0) / AZ_STEP), 0, N_AZ - 1).astype(np.int64)


def slot_key(ring, az):
    return ring * N_AZ + az


def wrap_deg(a):
    return (a + 180.0) % 360.0 - 180.0


def jsd(p, q):
    p = np.asarray(p, dtype=float)
    q = np.asarray(q, dtype=float)
    p = p / p.sum()
    q = q / q.sum()
    m = 0.5 * (p + q)
    eps = 1e-12
    kl = lambda a, b: float(np.sum(a * np.log((a + eps) / (b + eps))))
    return float(np.sqrt(0.5 * (kl(p, m) + kl(q, m))))


def range_hist(r, edges):
    h, _ = np.histogram(r, bins=edges)
    return h.astype(float)


# ---------------------------------------------------------------------------
# tier 1: per-beam pairing
# ---------------------------------------------------------------------------

def pair_scan(real_pts, synth_pts):
    """Pair real/synth points by (ring, azimuth) slot. Returns per-slot dicts."""
    out = {}
    for tag, pts in (("real", real_pts), ("synth", synth_pts)):
        r, el, az = el_az_ray(pts)
        ring = ring_index(el)
        k = az_slot(az)
        # drop slot 0 (never fires on dev; the seam lives at slot 1799)
        keep = k != 0
        r, ring, k = r[keep], ring[keep], k[keep]
        keys = slot_key(ring, k)
        # duplicate keys (seam pair at +180) -> keep the first (same ray anyway)
        _, idx = np.unique(keys, return_index=True)
        out[tag] = dict(zip(keys[idx].tolist(), r[idx].tolist()))
    return out


def tier1(real_pts, synth_pts):
    """Per-scenario tier-1 metrics."""
    d = pair_scan(real_pts, synth_pts)
    rk, sk = d["real"], d["synth"]
    common = set(rk) & set(sk)
    ro = [rk[k] for k in rk if k not in sk]
    so = [sk[k] for k in sk if k not in rk]
    dr = np.array([sk[k] - rk[k] for k in common])
    r_common = np.array([rk[k] for k in common])
    ring_common = np.array([k // N_AZ for k in common])
    return {
        "n_hh": len(dr),
        "n_real_only": len(ro),
        "n_synth_only": len(so),
        "dr": dr,
        "r_hh": r_common,
        "ring_hh": ring_common,
    }


def agg_tier1(rows, n_scans):
    dr = np.concatenate([r["dr"] for r in rows])
    n_hh = sum(r["n_hh"] for r in rows)
    n_ro = sum(r["n_real_only"] for r in rows)
    n_so = sum(r["n_synth_only"] for r in rows)
    n_slots = n_scans * N_BEAMS_DISTINCT
    band_edges = [0.0, 5.0, 15.0, 40.0, 1e9]
    ring_groups = [(0, 8), (8, 16), (16, 24), (24, 32)]
    band_names = ["<5", "5-15", "15-40", ">40"]
    ring_names = ["r0-7", "r8-15", "r16-23", "r24-31"]
    out = {
        "n_hh": n_hh,
        "n_real_only": n_ro,
        "n_synth_only": n_so,
        "median_abs_dr": float(np.median(np.abs(dr))) if len(dr) else float("nan"),
        "rmse": float(np.sqrt(np.mean(dr ** 2))) if len(dr) else float("nan"),
        "p90_abs_dr": float(np.quantile(np.abs(dr), 0.90)) if len(dr) else float("nan"),
        "frac_abs_dr_gt_0p5": float(np.mean(np.abs(dr) > 0.5)) if len(dr) else float("nan"),
        "disagree_frac_57600": float((n_ro + n_so) / (n_scans * 57600)),
        "disagree_frac_distinct": float((n_ro + n_so) / n_slots),
        "by_range_band": {},
        "by_ring_group": {},
    }
    r_all = np.concatenate([r["r_hh"] for r in rows])
    ring_all = np.concatenate([r["ring_hh"] for r in rows])
    for i, (lo, hi) in enumerate(zip(band_edges[:-1], band_edges[1:])):
        m = (r_all >= lo) & (r_all < hi)
        out["by_range_band"][band_names[i]] = (
            float(np.median(np.abs(dr[m]))) if m.any() else float("nan"))
    for i, (lo, hi) in enumerate(ring_groups):
        m = (ring_all >= lo) & (ring_all < hi)
        out["by_ring_group"][ring_names[i]] = (
            float(np.median(np.abs(dr[m]))) if m.any() else float("nan"))
    return out


# ---------------------------------------------------------------------------
# tier 2: per-scan statistics
# ---------------------------------------------------------------------------

def fscore_precision_recall(real_pts, synth_pts, thresh=0.05):
    tr = cKDTree(real_pts)
    ts = cKDTree(synth_pts)
    d1, _ = tr.query(synth_pts, k=1, distance_upper_bound=thresh)
    d2, _ = ts.query(real_pts, k=1, distance_upper_bound=thresh)
    p = float(np.count_nonzero(np.isfinite(d1)) / len(synth_pts))
    r = float(np.count_nonzero(np.isfinite(d2)) / len(real_pts))
    f = 2 * p * r / (p + r) if (p + r) > 0 else 0.0
    return p, r, f


def chamfer(real_pts, synth_pts):
    tr = cKDTree(real_pts)
    ts = cKDTree(synth_pts)
    d1, _ = tr.query(synth_pts, k=1)
    d2, _ = ts.query(real_pts, k=1)
    return float(np.mean(d1)), float(np.mean(d2))


def tier2(real_pts, synth_pts):
    r_real = np.linalg.norm(real_pts, axis=-1)
    r_synth = np.linalg.norm(synth_pts, axis=-1)
    edges = np.arange(0.0, 70.5, 0.5)
    p, rec, f = fscore_precision_recall(real_pts, synth_pts)
    c_rs, c_sr = chamfer(real_pts, synth_pts)
    return {
        "n_real": len(real_pts),
        "n_synth": len(synth_pts),
        "frac_near_real": float(np.mean(r_real < 5.3)),
        "frac_near_synth": float(np.mean(r_synth < 5.3)),
        "jsd": jsd(range_hist(r_real, edges), range_hist(r_synth, edges)),
        "chamfer_real_to_synth": c_rs,
        "chamfer_synth_to_real": c_sr,
        "fscore_p": p,
        "fscore_r": rec,
        "fscore": f,
    }


# ---------------------------------------------------------------------------
# tier 3: ICP at GT
# ---------------------------------------------------------------------------

def tier3_at_gt(scan_pts, map_shifted, gt_x, gt_y, gt_yaw):
    local_map = crop_map_near(map_shifted, gt_x, gt_y, ICP_CROP_M)
    if local_map.shape[0] < 100:
        return None
    rx, ry, ryaw, fitness = refine_pose(
        scan_pts, local_map, gt_x, gt_y, gt_yaw, init_z=SENSOR_HEIGHT_M,
        max_correspondence_dist=ICP_MATCH_M, max_iterations=ICP_ITERS,
        normal_radius=ICP_NORMAL_RADIUS, normal_max_nn=ICP_MAX_NN,
        robust_kernel=ICP_KERNEL, kernel_scale=ICP_KERNEL_SCALE)
    # inlier RMSE: transform scan by the result, count pairs within match dist
    c, s = np.cos(ryaw), np.sin(ryaw)
    T = np.eye(4)
    T[0, 0], T[0, 1] = c, -s
    T[1, 0], T[1, 1] = s, c
    T[0, 3], T[1, 3], T[2, 3] = rx, ry, SENSOR_HEIGHT_M
    world = scan_pts @ T[:3, :3].T + T[:3, 3]
    tree = cKDTree(local_map)
    dd, _ = tree.query(world, k=1, distance_upper_bound=ICP_MATCH_M)
    inl = np.isfinite(dd)
    inlier_rmse = float(np.sqrt(np.mean(dd[inl] ** 2))) if inl.any() else float("nan")
    return {
        "x": rx, "y": ry, "yaw": ryaw, "fitness": float(fitness),
        "inlier_rmse": inlier_rmse,
        "e_t": float(np.hypot(rx - gt_x, ry - gt_y)),
        "e_r": float(abs(wrap_deg(np.degrees(ryaw - gt_yaw)))),
        "dx": float(rx - gt_x), "dy": float(ry - gt_y),
    }


def loo_bias_correct(rows):
    """Leave-one-out x-bias correction: fit on n-1, apply to the held-out one."""
    dx = np.array([r["dx"] for r in rows])
    dy = np.array([r["dy"] for r in rows])
    n = len(dx)
    fitted = float(dx.mean())
    corr = []
    for i in range(n):
        b = (dx.sum() - dx[i]) / (n - 1) if n > 1 else 0.0
        corr.append(np.hypot(dx[i] - b, dy[i]))
    return fitted, np.array(corr)


# ---------------------------------------------------------------------------
# tier 4: end-to-end from existing submissions
# ---------------------------------------------------------------------------

def tier4(real_sub, synth_sub, gt_path, half_ids):
    rows_r, s_r = icp_measure(real_sub, gt_path)
    rows_s, s_s = icp_measure(synth_sub, gt_path)
    by_id_r = {r["id"]: r for r in rows_r}
    by_id_s = {r["id"]: r for r in rows_s}
    ids = sorted(half_ids)
    e_r = np.array([by_id_r[i]["e_t"] for i in ids])
    e_s = np.array([by_id_s[i]["e_t"] for i in ids])
    sr_r = float(np.mean([by_id_r[i]["sr_fine"] for i in ids]))
    sr_s = float(np.mean([by_id_s[i]["sr_fine"] for i in ids]))
    # one-sided: is synth significantly WORSE than real? (safe direction)
    try:
        p_worse = float(wilcoxon(e_s, e_r, alternative="greater").pvalue)
    except ValueError:
        p_worse = float("nan")
    return {
        "n": len(ids),
        "sr_real": sr_r, "sr_synth": sr_s,
        "e_t_real_med": float(np.median(e_r)), "e_t_synth_med": float(np.median(e_s)),
        "e_t_real_mean": float(np.mean(e_r)), "e_t_synth_mean": float(np.mean(e_s)),
        "mean_ratio": float(np.mean(e_s) / np.mean(e_r)) if np.mean(e_r) else float("nan"),
        "med_ratio": float(np.median(e_s) / np.median(e_r)) if np.median(e_r) else float("nan"),
        "p_synth_worse": p_worse,
        "n_synth_le_real": int(np.sum(e_s <= e_r)),
        "dx_real_mean": float(np.mean([abs(by_id_r[i]["dx"]) for i in ids])),
        "dy_real_mean": float(np.mean([abs(by_id_r[i]["dy"]) for i in ids])),
        "dx_synth_mean": float(np.mean([abs(by_id_s[i]["dx"]) for i in ids])),
        "dy_synth_mean": float(np.mean([abs(by_id_s[i]["dy"]) for i in ids])),
    }


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--real", required=True, help="real scans dir (scenarios/dev/A)")
    ap.add_argument("--synth", required=True, help="v2 synth scans dir (/tmp/synth40/A)")
    ap.add_argument("--gt", required=True, help="GT poses file")
    ap.add_argument("--map", required=True, help="map/prior_map.pcd")
    ap.add_argument("--real-sub", required=True, help="existing end-to-end submission (real)")
    ap.add_argument("--synth-sub", required=True, help="existing end-to-end submission (synth)")
    ap.add_argument("--old-synth", default=None, help="old renderer dir (out/synth_k5/A), optional")
    ap.add_argument("--half", choices=["calib", "heldout", "all"], default="calib")
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "out", "synth_v2", "dev"))
    ap.add_argument("--seed", type=int, default=SPLIT_SEED)
    return ap.parse_args()


def main():
    t0 = time.time()
    args = parse_args()

    # ---- split ------------------------------------------------------------
    perm = np.random.default_rng(args.seed).permutation(SPLIT_N)
    calib = sorted(perm[: SPLIT_N // 2].tolist())
    heldout = sorted(perm[SPLIT_N // 2:].tolist())
    split = {"seed": args.seed, "calib": calib, "heldout": heldout}
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "split.json"), "w") as f:
        json.dump(split, f, indent=1)

    if args.half == "calib":
        half_ids = [f"{i:06d}" for i in calib]
    elif args.half == "heldout":
        doc = os.path.join(ROOT, "docs", "SYNTHETIC_DATA_V2.md")
        with open(doc) as f:
            if FROZEN_MARKER not in f.read():
                raise SystemExit("refusing heldout: frozen threshold table missing from %s" % doc)
        half_ids = [f"{i:06d}" for i in heldout]
    else:
        half_ids = [f"{i:06d}" for i in range(SPLIT_N)]
    print("half=%s n=%d split.seed=%d" % (args.half, len(half_ids), args.seed))

    # ---- load GT + map ------------------------------------------------------
    gt = load_gt(args.gt)
    map_pts = read_pcd(args.map)
    x_min, y_min = map_pts[:, 0].min(), map_pts[:, 1].min()
    map_shifted = map_pts - np.array([x_min, y_min, 0.0])
    print("map %s shifted by (%.4f, %.4f) %.1fs" % (map_pts.shape, x_min, y_min, time.time() - t0))

    def load_scans(d):
        out = {}
        for sid in half_ids:
            p = os.path.join(d, sid, "lidar.pcd")
            if os.path.exists(p):
                out[sid] = read_pcd(p)
        return out

    real_scans = load_scans(args.real)
    synth_scans = load_scans(args.synth)
    old_scans = load_scans(args.old_synth) if args.old_synth else {}
    print("loaded real %d synth %d old %d scans" % (len(real_scans), len(synth_scans), len(old_scans)))

    # ---- tier 1 -------------------------------------------------------------
    t1_rows = []
    for sid in half_ids:
        if sid in real_scans and sid in synth_scans:
            t1_rows.append(tier1(real_scans[sid], synth_scans[sid]))
    t1 = agg_tier1(t1_rows, len(half_ids))
    print("tier1: median|dr| %.4f rmse %.4f p90 %.4f frac>0.5m %.4f disagree %.4f"
          % (t1["median_abs_dr"], t1["rmse"], t1["p90_abs_dr"],
             t1["frac_abs_dr_gt_0p5"], t1["disagree_frac_57600"]))

    # ---- tier 2 -------------------------------------------------------------
    t2_rows = []
    for sid in half_ids:
        if sid in real_scans and sid in synth_scans:
            t2_rows.append((sid, tier2(real_scans[sid], synth_scans[sid])))
    t2 = {
        "points_real_mean": float(np.mean([r["n_real"] for _, r in t2_rows])),
        "points_synth_mean": float(np.mean([r["n_synth"] for _, r in t2_rows])),
        "points_pct_diff": float(np.mean([(r["n_synth"] - r["n_real"]) / r["n_real"] for _, r in t2_rows])),
        "frac_near_real_mean": float(np.mean([r["frac_near_real"] for _, r in t2_rows])),
        "frac_near_synth_mean": float(np.mean([r["frac_near_synth"] for _, r in t2_rows])),
        "frac_near_diff_mean": float(np.mean([r["frac_near_synth"] - r["frac_near_real"] for _, r in t2_rows])),
        "n_frac_near_within_0p02": int(sum(abs(r["frac_near_synth"] - r["frac_near_real"]) <= 0.02 for _, r in t2_rows)),
        "jsd_mean": float(np.mean([r["jsd"] for _, r in t2_rows])),
        "chamfer_rs_mean": float(np.mean([r["chamfer_real_to_synth"] for _, r in t2_rows])),
        "chamfer_sr_mean": float(np.mean([r["chamfer_synth_to_real"] for _, r in t2_rows])),
        "fscore_mean": float(np.mean([r["fscore"] for _, r in t2_rows])),
        "fscore_p_mean": float(np.mean([r["fscore_p"] for _, r in t2_rows])),
        "fscore_r_mean": float(np.mean([r["fscore_r"] for _, r in t2_rows])),
    }
    print("tier2: pts %.1f%% frac_near %+.4f jsd %.4f fscore %.3f"
          % (100 * t2["points_pct_diff"], t2["frac_near_diff_mean"], t2["jsd_mean"], t2["fscore_mean"]))

    # ---- tier 3 -------------------------------------------------------------
    t3 = {"real": [], "synth": []}
    for sid in half_ids:
        if sid not in real_scans or sid not in synth_scans:
            continue
        T = gt[sid]
        gx, gy = T[0, 3] - x_min, T[1, 3] - y_min
        gyaw = float(np.arctan2(T[1, 0], T[0, 0]))
        for tag, scans in (("real", real_scans), ("synth", synth_scans)):
            if sid in scans:
                r = tier3_at_gt(scans[sid], map_shifted, gx, gy, gyaw)
                if r is not None:
                    t3[tag].append(r)
    t3_out = {}
    for tag in ("real", "synth"):
        rows = t3[tag]
        e_t = np.array([r["e_t"] for r in rows])
        e_r = np.array([r["e_r"] for r in rows])
        fit = np.array([r["fitness"] for r in rows])
        rmse = np.array([r["inlier_rmse"] for r in rows])
        bias, e_t_corr = loo_bias_correct(rows)
        t3_out[tag] = {
            "n": len(rows),
            "e_t_med": float(np.median(e_t)) if len(e_t) else float("nan"),
            "e_t_corr_med": float(np.median(e_t_corr)) if len(e_t_corr) else float("nan"),
            "e_r_med": float(np.median(e_r)) if len(e_r) else float("nan"),
            "fitness_med": float(np.median(fit)) if len(fit) else float("nan"),
            "inlier_rmse_med": float(np.median(rmse)) if len(rmse) else float("nan"),
            "x_bias_fitted_m": bias,
        }
    ratio = (t3_out["real"]["e_t_corr_med"] / t3_out["synth"]["e_t_corr_med"]
             if t3_out["synth"]["e_t_corr_med"] else float("nan"))
    # fitness paired |d|
    fit_d = np.abs(np.array([r["fitness"] for r in t3["real"]]) -
                   np.array([r["fitness"] for r in t3["synth"]]))
    t3_out["ratio_real_corr_over_synth"] = ratio
    t3_out["fitness_paired_abs_mean"] = float(np.mean(fit_d)) if len(fit_d) else float("nan")
    t3_out["fitness_paired_abs_frac_le_0p03"] = float(np.mean(fit_d <= 0.03)) if len(fit_d) else float("nan")
    print("tier3: real e_t %.4f (corr %.4f, bias %+.4f) synth e_t %.4f (bias %+.4f) ratio %.3f"
          % (t3_out["real"]["e_t_med"], t3_out["real"]["e_t_corr_med"],
             t3_out["real"]["x_bias_fitted_m"], t3_out["synth"]["e_t_med"],
             t3_out["synth"]["x_bias_fitted_m"], ratio))

    # ---- tier 4 -------------------------------------------------------------
    t4 = tier4(args.real_sub, args.synth_sub, args.gt, half_ids)
    print("tier4: SR real %.3f synth %.3f | e_t med %.4f/%.4f | mean ratio %.3f | p_worse %.4f"
          % (t4["sr_real"], t4["sr_synth"], t4["e_t_real_med"], t4["e_t_synth_med"],
             t4["mean_ratio"], t4["p_synth_worse"]))

    # ---- old renderer (tiers 1-2 only) ---------------------------------------
    old = None
    if old_scans:
        t1o = agg_tier1([tier1(real_scans[sid], old_scans[sid]) for sid in half_ids
                         if sid in real_scans and sid in old_scans], len(half_ids))
        t2o_rows = [tier2(real_scans[sid], old_scans[sid]) for sid in half_ids
                    if sid in real_scans and sid in old_scans]
        old = {
            "t1": t1o,
            "t2": {
                "points_pct_diff": float(np.mean([(r["n_synth"] - r["n_real"]) / r["n_real"] for r in t2o_rows])),
                "frac_near_diff_mean": float(np.mean([r["frac_near_synth"] - r["frac_near_real"] for r in t2o_rows])),
                "jsd_mean": float(np.mean([r["jsd"] for r in t2o_rows])),
                "fscore_mean": float(np.mean([r["fscore"] for r in t2o_rows])),
            },
        }

    # ---- verdicts vs frozen gates ---------------------------------------------
    v = {}
    v["t1_median_dr"] = t1["median_abs_dr"] <= GATE["t1_median_dr"]
    v["t1_frac_gt_0p5"] = t1["frac_abs_dr_gt_0p5"] <= GATE["t1_frac_gt_0p5"]
    v["t1_disagree"] = t1["disagree_frac_57600"] <= GATE["t1_disagree"]
    v["t2_frac_near"] = t2["n_frac_near_within_0p02"] >= 18
    v["t2_points"] = abs(t2["points_pct_diff"]) <= GATE["t2_points"]
    v["t2_fscore"] = t2["fscore_mean"] >= GATE["t2_fscore"]
    v["t3_ratio"] = GATE["t3_ratio"][0] <= ratio <= GATE["t3_ratio"][1]
    v["t3_fitness_mean"] = t3_out["fitness_paired_abs_mean"] <= GATE["t3_fitness_mean"]
    v["t3_fitness_frac"] = t3_out["fitness_paired_abs_frac_le_0p03"] >= 18 / 20
    v["t4_sr"] = t4["sr_synth"] == t4["sr_real"]
    v["t4_not_better"] = (t4["p_synth_worse"] < 0.05) or (t4["mean_ratio"] >= 1.0)
    v["t4_mean_ratio"] = t4["mean_ratio"] <= GATE["t4_mean_ratio"]

    # ---- write outputs --------------------------------------------------------
    out = {
        "half": args.half, "seed": args.seed, "n": len(half_ids),
        "split": split,
        "tier1": t1, "tier2": t2, "tier3": t3_out, "tier4": t4,
        "old_renderer": old,
        "verdicts": v,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    tag_dir = os.path.join(args.out_dir, args.half)
    os.makedirs(tag_dir, exist_ok=True)
    with open(os.path.join(tag_dir, "validation.json"), "w") as f:
        json.dump(out, f, indent=1)

    L = []
    L.append("## synthetic validation — dev-40, half=%s (n=%d, seed=%d)" % (args.half, len(half_ids), args.seed))
    L.append("")
    L.append("### tier 1 — per beam (real vs v2)")
    L.append("")
    L.append("| metric | value | gate | verdict |")
    L.append("|---|---|---|---|")
    L.append("| median \\|Δr\\| (m) | %.4f | ≤ 0.03 | %s |" % (t1["median_abs_dr"], "PASS" if v["t1_median_dr"] else "FAIL"))
    L.append("| RMSE (m) | %.4f | — | |" % t1["rmse"])
    L.append("| p90 \\|Δr\\| (m) | %.4f | — | |" % t1["p90_abs_dr"])
    L.append("| frac \\|Δr\\| > 0.5 m | %.4f | ≤ 3 %% | %s |" % (t1["frac_abs_dr_gt_0p5"], "PASS" if v["t1_frac_gt_0p5"] else "FAIL"))
    L.append("| hit/miss disagree (of 57,600) | %.4f | ≤ 2 %% | %s |" % (t1["disagree_frac_57600"], "PASS" if v["t1_disagree"] else "FAIL"))
    L.append("| hit/hit pairs | %d | | |" % t1["n_hh"])
    L.append("| real-only / synth-only | %d / %d | | |" % (t1["n_real_only"], t1["n_synth_only"]))
    L.append("| median \\|Δr\\| by range | " + " ; ".join("%s %.4f" % (k, vv) for k, vv in t1["by_range_band"].items()) + " | | |")
    L.append("| median \\|Δr\\| by ring | " + " ; ".join("%s %.4f" % (k, vv) for k, vv in t1["by_ring_group"].items()) + " | | |")
    L.append("")
    L.append("### tier 2 — per scan")
    L.append("")
    L.append("| metric | value | gate | verdict |")
    L.append("|---|---|---|---|")
    L.append("| points/scan real vs synth | %.1f vs %.1f (%+.2f %%) | ±1.5 %% | %s |"
             % (t2["points_real_mean"], t2["points_synth_mean"], 100 * t2["points_pct_diff"], "PASS" if v["t2_points"] else "FAIL"))
    L.append("| frac(r<5.3) real vs synth | %.4f vs %.4f (diff %+.4f) | ±0.02 for ≥18/20 | %s |"
             % (t2["frac_near_real_mean"], t2["frac_near_synth_mean"], t2["frac_near_diff_mean"], "PASS" if v["t2_frac_near"] else "FAIL"))
    L.append("| n within ±0.02 | %d/20 | ≥18/20 | |" % t2["n_frac_near_within_0p02"])
    L.append("| F-score@5cm | %.3f | ≥ 0.85 | %s |" % (t2["fscore_mean"], "PASS" if v["t2_fscore"] else "FAIL"))
    L.append("| range JSD | %.4f | — | |" % t2["jsd_mean"])
    L.append("| Chamfer real→synth / synth→real (m) | %.3f / %.3f | — | |" % (t2["chamfer_rs_mean"], t2["chamfer_sr_mean"]))
    L.append("")
    L.append("### tier 3 — ICP at GT (production params)")
    L.append("")
    L.append("| metric | real | synth | gate | verdict |")
    L.append("|---|---|---|---|---|")
    L.append("| e_t@GT median (m) | %.4f | %.4f | — | |" % (t3_out["real"]["e_t_med"], t3_out["synth"]["e_t_med"]))
    L.append("| e_t@GT median bias-corr (m) | %.4f | %.4f | — | |" % (t3_out["real"]["e_t_corr_med"], t3_out["synth"]["e_t_corr_med"]))
    L.append("| ratio real(corr)/synth | %.3f | | [0.5, 2.0] | %s |" % (ratio, "PASS" if v["t3_ratio"] else "FAIL"))
    L.append("| fitted x-bias (m) | %+.4f | %+.4f | control (synth ≈ 0) | |" % (t3_out["real"]["x_bias_fitted_m"], t3_out["synth"]["x_bias_fitted_m"]))
    L.append("| fitness median | %.4f | %.4f | — | |" % (t3_out["real"]["fitness_med"], t3_out["synth"]["fitness_med"]))
    L.append("| fitness paired \\|Δ\\| mean | %.4f | | ≤ 0.02 | %s |" % (t3_out["fitness_paired_abs_mean"], "PASS" if v["t3_fitness_mean"] else "FAIL"))
    L.append("| fitness paired \\|Δ\\| ≤ 0.03 | %.3f | | ≥ 18/20 | %s |" % (t3_out["fitness_paired_abs_frac_le_0p03"], "PASS" if v["t3_fitness_frac"] else "FAIL"))
    L.append("| inlier RMSE median (m) | %.4f | %.4f | — | |" % (t3_out["real"]["inlier_rmse_med"], t3_out["synth"]["inlier_rmse_med"]))
    L.append("")
    L.append("### tier 4 — end to end (existing submissions)")
    L.append("")
    L.append("| metric | real | synth | gate | verdict |")
    L.append("|---|---|---|---|---|")
    L.append("| SR@fine | %.3f | %.3f | equal | %s |" % (t4["sr_real"], t4["sr_synth"], "PASS" if v["t4_sr"] else "FAIL"))
    L.append("| e_t median (m) | %.4f | %.4f | — | |" % (t4["e_t_real_med"], t4["e_t_synth_med"]))
    L.append("| e_t mean (m) | %.4f | %.4f | — | |" % (t4["e_t_real_mean"], t4["e_t_synth_mean"]))
    L.append("| mean ratio synth/real | %.3f | | ≤ 1.5 | %s |" % (t4["mean_ratio"], "PASS" if v["t4_mean_ratio"] else "FAIL"))
    L.append("| p (synth worse, one-sided) | %.4f | | < 0.05 | %s |" % (t4["p_synth_worse"], "PASS" if v["t4_not_better"] else "FAIL"))
    L.append("| |dx|/|dy| mean (m) | %.4f/%.4f | %.4f/%.4f | — | |" % (t4["dx_real_mean"], t4["dy_real_mean"], t4["dx_synth_mean"], t4["dy_synth_mean"]))
    L.append("")
    if old:
        L.append("### old renderer (tiers 1-2, for comparison)")
        L.append("")
        L.append("| metric | old renderer |")
        L.append("|---|---|")
        L.append("| median \\|Δr\\| (m) | %.4f |" % old["t1"]["median_abs_dr"])
        L.append("| frac \\|Δr\\| > 0.5 m | %.4f |" % old["t1"]["frac_abs_dr_gt_0p5"])
        L.append("| hit/miss disagree (of 57,600) | %.4f |" % old["t1"]["disagree_frac_57600"])
        L.append("| points diff | %+.2f %% |" % (100 * old["t2"]["points_pct_diff"]))
        L.append("| frac(r<5.3) diff | %+.4f |" % old["t2"]["frac_near_diff_mean"])
        L.append("| F-score@5cm | %.3f |" % old["t2"]["fscore_mean"])
        L.append("")
    with open(os.path.join(tag_dir, "validation.md"), "w") as f:
        f.write("\n".join(L))
    print("wrote %s" % os.path.join(tag_dir, "validation.md"))
    print("elapsed %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()