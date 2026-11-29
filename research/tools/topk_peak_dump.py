#!/usr/bin/env python3
"""Dump bl_bbs's top-K correlation peaks with FFT score + ICP fitness + GT error,
for every dev scenario, then derive gate thresholds from that data.

Why: selecting bl_bbs's answer by ICP fitness instead of the FFT argmax fixed
scenario 000014 but broke 10 others (97.74 -> 82.07). In those 10 the true pose
was peak 0 and the alias that stole the pick led on fitness by only 0.001-0.004,
while 000014's true peak led by 0.077. A *gated* override might work, but the
thresholds have to come from all 40 scenarios rather than a few hand-read cases.
This tool measures the alias-fitness noise band and checks whether any gate
actually separates the real signal from it.

Diagnostic only; nothing under baselines/ is touched. The search and ICP are
both deterministic, so the CSV and any threshold derived from it are reproducible.

    python tools/topk_peak_dump.py --scenarios scenarios/dev/A \
        --map map/prior_map.pcd --gt scenarios/dev/gt/A.txt --workers 8
    python tools/topk_peak_dump.py --analyze-only <topk_peaks.csv>
"""

import argparse
import csv
import math
import multiprocessing
import os
import sys

import numpy as np
import open3d as o3d

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "..", "baselines"))
sys.path.insert(0, os.path.join(_HERE, "..", "eval"))

# Reused wholesale so the two tools cannot drift apart: same search, same
# constants as the shipped bl_bbs. Importing is side-effect-free (its main() is
# __main__-guarded) and spawn-safe, since the child re-imports this module and
# re-runs the sys.path setup above.
from bbs_fitness_select import (  # noqa: E402
    search_topk, RESOLUTION_M, SENSOR_HEIGHT_M, ICP_CROP_RADIUS_M,
)
from common.bev import build_slice_bands, rasterize_slice, precompute_map_fft  # noqa: E402
from common.icp import refine_pose, crop_map_near  # noqa: E402
from common.submission_writer import pose_matrix_from_xy_yaw  # noqa: E402
from metrics import (  # noqa: E402
    pose_error, is_success, bounded_loss, S_FINE_TRANS_M, S_FINE_ROT_DEG,
)
from io_formats import load_gt  # noqa: E402

K_PEAKS = 5
NMS_RADIUS_M = 2.5      # half a rack pitch, so the K peaks are distinct bays
SAME_BAY_M = 5.0        # one rack pitch: peaks closer than this may be one place
MIN_CROP_POINTS = 100   # below this refine_pose has nothing to fit

FIELDS = ["scenario_id", "peak_rank", "fft_score", "fft_pct_of_peak0", "icp_fitness",
          "e_t", "e_r", "is_true", "icp_ran", "post_x", "post_y", "post_yaw_deg"]

DEFAULT_OUT_DIR = "out/topk_peaks"


# --------------------------------------------------------------------------- dump

_CTX = {}


def _init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                  query_half_extent_m, scenarios, k, nms_radius_m, gt):
    map_shifted = np.asarray(o3d.io.read_point_cloud(map_path).points) - np.array([x_min, y_min, 0.0])
    map_grids = [rasterize_slice(map_shifted, 0.0, 0.0, length, width, RESOLUTION_M, z_lo, z_hi).grid
                 for z_lo, z_hi in slice_bands]
    nx, ny = map_grids[0].shape
    ref_px = int(round(query_half_extent_m / RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * query_half_extent_m / RESOLUTION_M)))
    map_ffts = [precompute_map_fft(g, qn, qn) for g in map_grids]
    _CTX.update(scenarios=scenarios, map_shifted=map_shifted, x_min=x_min, y_min=y_min,
                slice_bands=slice_bands, slice_weights=slice_weights, nx=nx, ny=ny,
                ref_px=ref_px, map_ffts=map_ffts, query_half_extent_m=query_half_extent_m,
                k=k, min_sep_cells=max(1, int(round(nms_radius_m / RESOLUTION_M))), gt=gt)


def _run_one(scenario_id):
    c = _CTX
    T_gt = c["gt"][scenario_id]
    scan = np.asarray(o3d.io.read_point_cloud(
        os.path.join(c["scenarios"], scenario_id, "lidar.pcd")).points)

    peaks, yaw = search_topk(scan, None, c["map_ffts"], c["nx"], c["ny"], c["ref_px"],
                             c["slice_bands"], c["slice_weights"], c["query_half_extent_m"],
                             c["k"], c["min_sep_cells"])
    peak0_score = peaks[0][2]

    rows = []
    for rank, (i, j, score) in enumerate(peaks):
        gx, gy = i * RESOLUTION_M, j * RESOLUTION_M
        local_map = crop_map_near(c["map_shifted"], gx, gy, ICP_CROP_RADIUS_M)
        icp_ran = local_map.shape[0] > MIN_CROP_POINTS
        if icp_ran:
            rx, ry, ryaw, fit = refine_pose(scan, local_map, gx, gy, yaw, init_z=SENSOR_HEIGHT_M)
        else:
            # fitness here is a placeholder, not a measurement: icp_ran=False
            # keeps it out of every statistic downstream
            rx, ry, ryaw, fit = gx, gy, yaw, 0.0

        x, y = rx + c["x_min"], ry + c["y_min"]
        T = pose_matrix_from_xy_yaw(x, y, ryaw, z=SENSOR_HEIGHT_M)
        e_t, e_r = pose_error(T_gt, T)
        rows.append({
            "scenario_id": scenario_id, "peak_rank": rank, "fft_score": score,
            "fft_pct_of_peak0": score / peak0_score if peak0_score else float("nan"),
            "icp_fitness": fit, "e_t": e_t, "e_r": e_r,
            "is_true": is_success(e_t, e_r, S_FINE_TRANS_M, S_FINE_ROT_DEG),
            "icp_ran": icp_ran, "post_x": x, "post_y": y, "post_yaw_deg": math.degrees(ryaw),
        })
    return rows


def dump(args):
    gt = load_gt(args.gt)
    map_points = np.asarray(o3d.io.read_point_cloud(args.map).points)
    x_min, y_min = map_points[:, 0].min(), map_points[:, 1].min()
    z_min, z_max = map_points[:, 2].min(), map_points[:, 2].max()
    length = map_points[:, 0].max() - x_min
    width = map_points[:, 1].max() - y_min
    slice_bands, slice_weights = build_slice_bands(z_min, z_max)
    query_half_extent_m = min(75.0, min(length, width) / 2.5)

    scenario_ids = sorted(d for d in os.listdir(args.scenarios)
                           if os.path.isdir(os.path.join(args.scenarios, d)) and d in gt)
    workers = max(1, min(args.workers if args.workers > 0 else (os.cpu_count() or 1),
                         len(scenario_ids)))
    init_args = (args.map, x_min, y_min, length, width, slice_bands, slice_weights,
                 query_half_extent_m, args.scenarios, args.k, args.nms_radius_m, gt)

    print(f"dumping top-{args.k} peaks for {len(scenario_ids)} scenarios "
          f"(nms {args.nms_radius_m} m, {workers} workers)...")
    if workers == 1:
        _init_worker(*init_args)
        per_scenario = [_run_one(sid) for sid in scenario_ids]
    else:
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(workers, initializer=_init_worker, initargs=init_args) as pool:
            per_scenario = pool.map(_run_one, scenario_ids)

    rows = [r for group in per_scenario for r in group]
    os.makedirs(args.out_dir, exist_ok=True)
    csv_path = os.path.join(args.out_dir, "topk_peaks.csv")
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {csv_path} ({len(rows)} rows)\n")
    return csv_path


# ----------------------------------------------------------------------- analysis

def _read(csv_path):
    by_scenario = {}
    with open(csv_path) as f:
        for r in csv.DictReader(f):
            row = {
                "scenario_id": r["scenario_id"], "peak_rank": int(r["peak_rank"]),
                "fft_score": float(r["fft_score"]), "fft_pct_of_peak0": float(r["fft_pct_of_peak0"]),
                "icp_fitness": float(r["icp_fitness"]), "e_t": float(r["e_t"]), "e_r": float(r["e_r"]),
                "is_true": r["is_true"] == "True", "icp_ran": r["icp_ran"] == "True",
                "post_x": float(r["post_x"]), "post_y": float(r["post_y"]),
            }
            by_scenario.setdefault(row["scenario_id"], []).append(row)
    for rows in by_scenario.values():
        rows.sort(key=lambda r: r["peak_rank"])
    return by_scenario


def _stats(name, values):
    if not values:
        print(f"  {name:<26} (no samples)")
        return
    v = np.asarray(values, dtype=np.float64)
    print(f"  {name:<26} n={len(v):<4d} mean={v.mean():+.4f}  p95={np.percentile(v, 95):+.4f}  "
          f"p99={np.percentile(v, 99):+.4f}  max={v.max():+.4f}")


def analyze(csv_path, out_dir):
    by_scenario = _read(csv_path)
    print(f"=== analysis of {len(by_scenario)} scenarios ===\n")

    per = {}
    for sid, rows in by_scenario.items():
        peak0 = rows[0]
        aliases = [r for r in rows[1:] if r["icp_ran"]]
        best_alias = max(aliases, key=lambda r: r["icp_fitness"]) if aliases else None
        rank1 = next((r for r in rows if r["peak_rank"] == 1 and r["icp_ran"]), None)
        true_rows = [r for r in rows if r["is_true"]]
        per[sid] = {
            "rows": rows, "peak0": peak0, "aliases": aliases, "best_alias": best_alias,
            "gap_rank1": (rank1["icp_fitness"] - peak0["icp_fitness"]
                          if rank1 and peak0["icp_ran"] else None),
            "gap_best_alias": (best_alias["icp_fitness"] - peak0["icp_fitness"]
                               if best_alias and peak0["icp_ran"] else None),
            "true_rows": true_rows,
            "true_row": true_rows[0] if true_rows else None,
        }

    multi = [s for s, d in per.items() if len(d["true_rows"]) > 1]
    if multi:
        print(f"WARNING: >1 is_true peak in {multi} (expected impossible at "
              f"{NMS_RADIUS_M} m suppression)\n")

    peak0_true = {s: d for s, d in per.items() if d["peak0"]["is_true"]}
    overrides = {s: d for s, d in per.items()
                 if d["true_row"] is not None and d["true_row"]["peak_rank"] != 0}
    none_true = sorted(s for s, d in per.items() if d["true_row"] is None)

    # 1 -------------------------------------------------------------- noise band
    print("1. ALIAS-FITNESS NOISE BAND  (icp_fitness gap vs peak 0; + means an alias led)")
    print(" over all scenarios:")
    _stats("gap_rank1", [d["gap_rank1"] for d in per.values() if d["gap_rank1"] is not None])
    _stats("gap_best_alias", [d["gap_best_alias"] for d in per.values() if d["gap_best_alias"] is not None])
    print(f" over the {len(peak0_true)} scenarios where peak 0 IS the true pose"
          f"  <-- the threshold-setter (every positive gap here is noise by construction):")
    _stats("gap_rank1", [d["gap_rank1"] for d in peak0_true.values() if d["gap_rank1"] is not None])
    _stats("gap_best_alias", [d["gap_best_alias"] for d in peak0_true.values() if d["gap_best_alias"] is not None])

    noise_gaps = [d["gap_best_alias"] for d in peak0_true.values() if d["gap_best_alias"] is not None]
    n_flip = sum(1 for g in noise_gaps if g > 0)
    print(f"  an alias out-scores the true peak 0 on fitness in {n_flip}/{len(noise_gaps)} "
          f"of these scenarios -> ungated max-fitness selection breaks them\n")

    # 2 ------------------------------------------------------------ true margins
    print("2. TRUE-MARGIN CASES  (scenarios where a non-peak-0 peak is the true one)")
    if not overrides:
        print("  none\n")
    for sid, d in sorted(overrides.items()):
        t, p0 = d["true_row"], d["peak0"]
        gap = t["icp_fitness"] - p0["icp_fitness"]
        print(f"  {sid}: true peak is rank {t['peak_rank']}  fft_pct={t['fft_pct_of_peak0']:.4f}  "
              f"fitness gap vs peak0 = {gap:+.4f}  (peak0 e_t={p0['e_t']:.1f} m)")
    print()

    if none_true:
        print(f"   scenarios with NO true peak in the top-{K_PEAKS} "
              f"(re-ranking these candidates can never fix them): {none_true}\n")

    # 3 ------------------------------------------------------- threshold derivation
    print("3. THRESHOLD DERIVATION")
    true_pts = [(d["true_row"]["fft_pct_of_peak0"],
                 d["true_row"]["icp_fitness"] - d["peak0"]["icp_fitness"], s)
                for s, d in sorted(overrides.items())]
    noise_pts = [(d["best_alias"]["fft_pct_of_peak0"], d["gap_best_alias"], s)
                 for s, d in sorted(peak0_true.items())
                 if d["best_alias"] is not None and d["gap_best_alias"] is not None]

    if not true_pts:
        print("  no true-override case to separate; nothing to derive.\n")
    else:
        b_need = min(g for _, g, _ in true_pts)          # gate must fire at/below this
        noise_max = max((g for _, g, _ in noise_pts), default=float("-inf"))
        print(f"  1D (fitness gap alone): needs b <= {b_need:+.4f} to fire on every true case;")
        print(f"                           noise reaches {noise_max:+.4f}")
        if b_need > noise_max:
            b = 0.5 * (b_need + noise_max)
            print(f"  -> SEPARABLE in 1D. Any b in ({noise_max:+.4f}, {b_need:+.4f}] works; "
                  f"midpoint b = {b:+.4f}, margin {b_need - noise_max:.4f}")
        else:
            print("  -> NOT separable in 1D: noise gaps reach into the true-case range.")
            a_need = min(p for p, _, _ in true_pts)
            surviving = [(p, g, s) for p, g, s in noise_pts if g >= b_need and p >= a_need]
            print(f"  2D (fft_pct >= a AND gap >= b): a <= {a_need:.4f}, b <= {b_need:+.4f}")
            if not surviving:
                print("  -> SEPARABLE in 2D with those bounds: no noise case satisfies both.")
            else:
                print(f"  -> NOT separable in 2D either: {len(surviving)} noise case(s) satisfy both:")
                for p, g, s in sorted(surviving, key=lambda t: -t[1])[:8]:
                    print(f"       {s}: fft_pct={p:.4f}  gap={g:+.4f}")
                print("  -> a gated fitness override cannot be made safe on this data.")
        print("  closest noise cases (highest gaps):")
        for p, g, s in sorted(noise_pts, key=lambda t: -t[1])[:5]:
            print(f"       {s}: fft_pct={p:.4f}  gap={g:+.4f}")
        print("  NOTE: separability above only compares the TRUE peak's gap against noise.")
        print("        That is necessary but NOT sufficient: the actual rule picks the")
        print("        BEST-FITNESS alias, which need not be the true peak. Section 4 simulates it.\n")

    # 4 ------------------------------------------------------- operational simulation
    print("4. GATE SIMULATION  (the rule as it would actually run)")
    argmax_true = sum(1 for d in per.values()
                      if max(d["rows"], key=lambda r: r["icp_fitness"])["is_true"])
    print(f"  ceiling of ANY max-fitness rule: the fitness argmax over all {K_PEAKS} peaks is the "
          f"true pose in {argmax_true}/{len(per)} scenarios")
    baseline_sr = sum(1 for d in per.values() if d["peak0"]["is_true"])
    print(f"  baseline (always peak 0): {baseline_sr}/{len(per)} = {baseline_sr/len(per):.3f}\n")
    print(f"  {'b':>7} {'fires':>6} {'fixed':>6} {'broke':>6} {'SR@fine':>9}   scenarios fired on")
    for b in (0.0, 0.005, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07):
        fires, fixed, broke, hits = [], 0, 0, 0
        for sid, d in sorted(per.items()):
            p0, best = d["peak0"], d["best_alias"]
            gap = d["gap_best_alias"]
            take_alias = best is not None and gap is not None and gap > b
            chosen = best if take_alias else p0
            if take_alias:
                fires.append(sid)
                if chosen["is_true"] and not p0["is_true"]:
                    fixed += 1
                if not chosen["is_true"] and p0["is_true"]:
                    broke += 1
            hits += bool(chosen["is_true"])
        shown = ",".join(fires[:6]) + ("..." if len(fires) > 6 else "")
        print(f"  {b:7.3f} {len(fires):6d} {fixed:6d} {broke:6d} {hits:4d}/{len(per)}={hits/len(per):.3f}   {shown}")
    print()

    # 5 ------------------------------------------------------------ lambda sweep
    _lambda_sweep(per)

    # same-bay check ---------------------------------------------------------
    close_pairs = 0
    for d in per.values():
        rows = d["rows"]
        for a in range(len(rows)):
            for b in range(a + 1, len(rows)):
                if math.hypot(rows[a]["post_x"] - rows[b]["post_x"],
                              rows[a]["post_y"] - rows[b]["post_y"]) < SAME_BAY_M:
                    close_pairs += 1
    print(f"   peak pairs closer than one rack pitch ({SAME_BAY_M} m): {close_pairs} "
          f"(at {NMS_RADIUS_M} m suppression these may be the same bay counted twice)\n")

    plot_path = _plot(by_scenario, per, out_dir)
    return plot_path


LAMBDA_GRID = [0.0, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0, float("inf")]


def _winner(a, b, lam):
    """Index of argmax of a + lam*b. At lam=inf the ranking is by b alone, with
    a as the tie-break. Ties resolve to the lowest peak_rank (highest FFT),
    which is the conservative choice."""
    if math.isinf(lam):
        return int(max(range(len(a)), key=lambda i: (b[i], a[i], -i)))
    s = a + lam * b
    return int(np.argmax(s))


def _lambda_sweep(per):
    """score = fft_pct_of_peak0 + lambda * icp_fitness, argmax per scenario.

    Both endpoints are already-known rules: lambda=0 is the FFT argmax (the
    shipped baseline) and lambda=inf is pure max-fitness selection. The sweep
    asks whether any blend beats both.

    The grid is reported as asked, but the exact answer comes from the
    breakpoints: the winner of a scenario only changes at a lambda where two
    peaks' score lines cross, so SR@fine is a step function of lambda and its
    optimal set is an exact union of intervals rather than something to be
    inferred from samples.
    """
    scen = []
    for sid, d in sorted(per.items()):
        rows = d["rows"]
        scen.append((sid,
                     np.array([r["fft_pct_of_peak0"] for r in rows], dtype=np.float64),
                     np.array([r["icp_fitness"] for r in rows], dtype=np.float64),
                     np.array([r["is_true"] for r in rows], dtype=bool),
                     np.array([r["e_t"] for r in rows], dtype=np.float64),
                     np.array([r["e_r"] for r in rows], dtype=np.float64)))
    n = len(scen)

    def sr_at(lam):
        return sum(1 for _, a, b, t, _, _ in scen if t[_winner(a, b, lam)])

    def score_at(lam):
        """Headline score for this rule, from the per-peak errors already in the
        CSV: single hypothesis at weight 1.0, so L is just the bounded loss."""
        losses = []
        for _, a, b, _, et, er in scen:
            w = _winner(a, b, lam)
            losses.append(bounded_loss(et[w], er[w]))
        return 100.0 * (1.0 - sum(losses) / len(losses))

    base_win = {sid: _winner(a, b, 0.0) for sid, a, b, _, _, _ in scen}

    print("5. LAMBDA SWEEP  (score = fft_pct_of_peak0 + lambda * icp_fitness, argmax per scenario)")
    print(f"  {'lambda':>8} {'SR@fine':>12} {'score':>8}   flips vs lambda=0 (scenario: rank->rank, effect)")
    for lam in LAMBDA_GRID:
        hits = sr_at(lam)
        flips = []
        for sid, a, b, t, et, er in scen:
            w = _winner(a, b, lam)
            if w != base_win[sid]:
                was, now = t[base_win[sid]], t[w]
                effect = "FIXED" if now and not was else ("BROKE" if was and not now else "neutral")
                flips.append(f"{sid}: {base_win[sid]}->{w} {effect}")
        label = "inf" if math.isinf(lam) else f"{lam:g}"
        shown = "; ".join(flips) if flips else "-"
        if len(shown) > 96:
            shown = "; ".join(flips[:3]) + f"; ...(+{len(flips) - 3} more)"
        print(f"  {label:>8} {hits:4d}/{n}={hits/n:.3f} {score_at(lam):8.2f}   {shown}")

    # exact breakpoints: every lambda where two peaks in one scenario swap order
    crit = set()
    for _, a, b, _, _, _ in scen:
        for i in range(len(a)):
            for j in range(i + 1, len(a)):
                db = b[j] - b[i]
                if abs(db) < 1e-15:
                    continue
                lam = (a[i] - a[j]) / db
                if math.isfinite(lam) and lam > 0:
                    crit.add(lam)
    crit = sorted(crit)

    # SR is constant on each open interval between consecutive breakpoints
    edges = [0.0] + crit + [float("inf")]
    intervals = []
    for k in range(len(edges) - 1):
        lo, hi = edges[k], edges[k + 1]
        probe = (lo + hi) / 2.0 if math.isfinite(hi) else max(lo * 10.0, lo + 1.0)
        intervals.append((lo, hi, sr_at(probe)))

    best = max(s for _, _, s in intervals)
    merged = []
    for lo, hi, s in intervals:
        if s != best:
            continue
        if merged and abs(merged[-1][1] - lo) < 1e-12:
            merged[-1][1] = hi
        else:
            merged.append([lo, hi])

    print(f"\n  exact optimum over continuous lambda: SR@fine = {best}/{n} = {best/n:.3f}")
    print(f"  achieved on {len(merged)} interval(s) (open, since the endpoints are ties):")
    for lo, hi in merged:
        hi_s = "inf" if math.isinf(hi) else f"{hi:.4g}"
        width = "inf" if math.isinf(hi) else f"{hi/lo:.1f}x" if lo > 0 else "inf"
        print(f"    lambda in ({lo:.4g}, {hi_s})   width {width}")
    base = sr_at(0.0)
    if best > base:
        lo, hi = merged[0]
        mid = math.sqrt(lo * hi) if math.isfinite(hi) and lo > 0 else max(1.0, lo * 3)
        print(f"  -> beats lambda=0 (the shipped baseline, {base}/{n}) by {best - base} scenario(s); "
              f"geometric-centre choice lambda = {mid:.3g}")
        for sid, a, b, t, et, er in scen:
            w0, w = base_win[sid], _winner(a, b, mid)
            if w != w0:
                print(f"     {sid}: rank {w0} (e_t={et[w0]:.2f} m) -> rank {w} (e_t={et[w]:.2f} m)")
    else:
        print(f"  -> does NOT beat lambda=0 (the shipped baseline, {base}/{n})")
    print()


def _plot(by_scenario, per, out_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = [r for rs in by_scenario.values() for r in rs]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))

    def split(rs, pred):
        return [r for r in rs if pred(r)], [r for r in rs if not pred(r)]

    # left: every peak, fft_pct vs raw fitness
    t_rows, f_rows = split(rows, lambda r: r["is_true"])
    for rs, color, label in ((f_rows, "#B0B0B0", "alias"), (t_rows, "#009E73", "true pose")):
        p0 = [r for r in rs if r["peak_rank"] == 0]
        pk = [r for r in rs if r["peak_rank"] != 0]
        if pk:
            ax1.scatter([r["fft_pct_of_peak0"] for r in pk], [r["icp_fitness"] for r in pk],
                        s=34, c=color, alpha=0.75, linewidths=0, label=f"{label} (rank>0)")
        if p0:
            ax1.scatter([r["fft_pct_of_peak0"] for r in p0], [r["icp_fitness"] for r in p0],
                        s=90, marker="D", c=color, edgecolors="black", linewidths=0.9,
                        label=f"{label} (peak 0)")
    ax1.set_xlabel("fft_pct_of_peak0")
    ax1.set_ylabel("icp_fitness")
    ax1.set_title("Every peak: FFT score vs ICP fitness")
    ax1.grid(True, alpha=0.3)
    ax1.legend(fontsize=8)

    # right: the gate's decision space, non-peak-0 peaks only
    for sid, d in per.items():
        p0 = d["peak0"]
        if not p0["icp_ran"]:
            continue
        for r in d["rows"][1:]:
            if not r["icp_ran"]:
                continue
            gap = r["icp_fitness"] - p0["icp_fitness"]
            true = r["is_true"]
            ax2.scatter(r["fft_pct_of_peak0"], gap, s=60 if true else 30,
                        c="#009E73" if true else "#D55E00", alpha=0.9 if true else 0.6,
                        marker="*" if true else "o",
                        edgecolors="black" if true else "none", linewidths=0.7 if true else 0,
                        zorder=5 if true else 3)
    ax2.axhline(0.0, color="black", linewidth=0.8)
    overrides = [d for d in per.values() if d["true_row"] is not None and d["true_row"]["peak_rank"] != 0]
    if overrides:
        b_need = min(d["true_row"]["icp_fitness"] - d["peak0"]["icp_fitness"] for d in overrides)
        ax2.axhline(b_need, color="#009E73", linestyle="--", linewidth=1.2,
                    label=f"gap needed to fire on truth ({b_need:+.3f})")
        ax2.legend(fontsize=8)
    ax2.set_xlabel("fft_pct_of_peak0")
    ax2.set_ylabel("icp_fitness gap vs peak 0")
    ax2.set_title("Gate decision space (non-peak-0 peaks)\ngreen star = the true pose")
    ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    path = os.path.join(out_dir, "fft_vs_fitness.png")
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", default="scenarios/dev/A")
    ap.add_argument("--map")
    ap.add_argument("--gt", default="scenarios/dev/gt/A.txt")
    ap.add_argument("--k", type=int, default=K_PEAKS)
    ap.add_argument("--nms-radius-m", type=float, default=NMS_RADIUS_M)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    ap.add_argument("--analyze-only", metavar="CSV",
                    help="skip the search and re-derive thresholds from an existing CSV")
    args = ap.parse_args()

    if args.analyze_only:
        csv_path = os.path.abspath(args.analyze_only)
        out_dir = args.out_dir
    else:
        if not args.map:
            ap.error("--map is required unless --analyze-only is given")
        csv_path = dump(args)
        out_dir = args.out_dir

    os.makedirs(out_dir, exist_ok=True)
    plot_path = analyze(csv_path, out_dir)
    print(f"CSV : {os.path.abspath(csv_path)}")
    print(f"PLOT: {os.path.abspath(plot_path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
