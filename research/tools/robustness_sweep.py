#!/usr/bin/env python3
"""Sweep a degradation mode across levels and score ANY localisation method on
the result, for the H16 robustness study (docs/H16_ROBUSTNESS_PLAN.md).

Method-agnostic by design: `--methods` takes named presets (shipped_bbs, bl_ga,
bl_retrieval_gicp, gloc_v1, gloc_v1_production, gloc_v2, gloc_gicp, blend) or arbitrary
command templates, so a new pipeline version can be pointed at a degraded set
without editing this file.

For each (mode, level, seed) it builds the degraded scenario tree with
tools/degrade_scan.py, runs each method as a subprocess, and scores the
submission with tools/icp_metrics.measure (the same scorer the rest of the
series uses). GT is shared with the clean set and never modified.

Pre-registered break rule (docs/H16_ROBUSTNESS_PLAN.md section 0): a level
holds while SR@fine == 1.000 AND score >= 99.5; the breakpoint is the first
fine-regridded level where either fails. This tool reports the numbers -- it
does not pick or soften the bar.

No sweep is run by default: `--dry-run` prints the exact command matrix.

Usage:
    # any method against a degraded set
    python tools/robustness_sweep.py --mode ring-drop-top \
        --levels 0,2,4,8,12,16,20,24,28 --methods shipped_bbs,gloc_v1_production \
        --scenarios scenarios/dev/A --map map/prior_map.pcd \
        --gt scenarios/dev/gt/A.txt --out-dir out/robustness/ring-drop-top --dry-run

    # custom template (placeholders: {scenarios} {map} {out} {workers})
    python tools/robustness_sweep.py --mode sector-occlusion --levels 0,90,180 \
        --method "myv3::.venv/bin/python tools/gloc_pipeline_v2.py --scenarios {scenarios} \
                  --map {map} --out {out} --workers {workers} --icp-solver gicp"
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import time

import numpy as np

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(THIS_DIR)
sys.path.insert(0, THIS_DIR)
from icp_metrics import measure  # noqa: E402  (single source of metric truth)

PYTHON = os.path.join(REPO, ".venv/bin/python")

# --- method presets ---------------------------------------------------------
# Flags reused verbatim from H15/H14 (guarded, byte-identical-verified sets).
# H28: K 3 / lambda 0.3 are the adopted selection values (byte-identical on
# clean dev to the old K 5 / lambda 0, +5/-0 under damage, H19/H20).
_PRODUCTION = ["--k", "3", "--lambda", "0.3", "--crop-radius-m", "25",
               "--match-dist-m", "0.1", "--normal-max-nn", "10",
               "--robust-kernel", "gm", "--kernel-scale", "0.02",
               "--bias-x-m", "0.002998"]
_LEGACY = ["--k", "1", "--lambda", "0", "--band-weights", "legacy",
           "--match-dist-m", "0.3", "--normal-max-nn", "30", "--crop-radius-m", "5"]
_BLEND = ["--k", "5", "--nms-radius-m", "2.5", "--lambda", "1.37",
          "--band-weights", "legacy", "--match-dist-m", "0.3",
          "--normal-max-nn", "30", "--crop-radius-m", "5"]
# H25: GICP refinement, dev best 99.9535 (docs/EXPERIMENTS.md H25); same search
# flags as _PRODUCTION, refinement = raw covariances, knn 10, window 0.3 -> 0.1
_GICP = ["--k", "3", "--lambda", "0.3", "--crop-radius-m", "25",
         "--match-dist-m", "0.3,0.1", "--band-weights", "new",
         "--gicp-cov", "raw", "--gicp-knn", "10", "--bias-x-m", "0.002237"]


def _g(script, extra=None):
    base = [PYTHON, os.path.join(REPO, script), "--scenarios", "{scenarios}",
            "--map", "{map}", "--out", "{out}"]
    return base + (extra or []) + ["--workers", "{workers}"]


PRESETS = {
    "shipped_bbs": _g("baselines/bl_bbs/run.py"),
    "bl_ga": [PYTHON, os.path.join(REPO, "baselines/bl_ga/run.py"),
              "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}",
              "--seed", "0"],
    "bl_retrieval_gicp": [PYTHON, os.path.join(REPO, "baselines/bl_retrieval_gicp/run.py"),
                          "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}"],
    "gloc_v1": _g("tools/gloc_pipeline.py", _LEGACY),
    "gloc_v1_production": _g("tools/gloc_pipeline.py", _PRODUCTION),
    "gloc_v2": _g("tools/gloc_pipeline_v2.py", _PRODUCTION),
    "blend": _g("tools/gloc_pipeline.py", _BLEND),
    "gloc_gicp": _g("tools/gloc_pipeline_gicp.py", _GICP),
}

# clean-data anchors, for the level-0 guard (docs/EXPERIMENTS.md)
ANCHORS = {
    "shipped_bbs": 97.7411,
    "gloc_v1": 97.7411,
    "gloc_v1_production": 99.9465,
    "gloc_v2": 99.9465,
    "blend": 99.4922,
    "gloc_gicp": 99.9535,
    "bl_ga": 27.9504,
    "bl_retrieval_gicp": 7.6261,
}

# how each mode takes its sweep level on the degrade_scan CLI
MODE_FLAG = {
    "random-dropout": "--fraction",
    "sector-occlusion": "--width-deg",
    "range-clip": "--max-range-m",
    "range-clip-near": "--min-range-m",
    "ring-drop-top": "--num-rings",
    "ring-drop-bottom": "--num-rings",
    "ring-drop-random": "--num-rings",
    "ring-decimate": "--keep-every",
    "az-decimate": "--keep-every",
    "range-noise": "--sigma-m",
    "compound": "--fraction",
}
SEEDED_MODES = {"random-dropout", "ring-drop-random", "compound", "sector-occlusion",
                "range-noise"}

GUARD_TOL = 1e-3
MAX_OUT_TOP5 = 5


def resolve_methods(spec):
    """spec: comma-separated preset names or 'name::cmd template' entries.
    Returns list of (name, argv template list). Shell templates are split on
    whitespace (no quoting games); use presets for anything long."""
    out = []
    # ';' separates entries when a template itself contains commas (e.g. a
    # --band-weights 1,2,2,1,1 vector); otherwise ',' as before
    sep = ";" if ";" in spec else ","
    for tok in spec.split(sep):
        tok = tok.strip()
        if not tok:
            continue
        if "::" in tok:
            name, tmpl = tok.split("::", 1)
            out.append((name.strip(), tmpl.split()))
        else:
            if tok not in PRESETS:
                raise SystemExit(f"unknown method '{tok}'; presets: {', '.join(PRESETS)}")
            out.append((tok, list(PRESETS[tok])))
    return out


def fill(tmpl, scenarios, map_path, out_path, workers):
    return [t.replace("{scenarios}", scenarios).replace("{map}", map_path)
             .replace("{out}", out_path).replace("{workers}", str(workers)) for t in tmpl]


def degrade_cmd(mode, level, seed, clean, degraded_root):
    cmd = [PYTHON, os.path.join(THIS_DIR, "degrade_scan.py"),
           "--input", clean, "--output", degraded_root, "--mode", mode]
    if mode == "compound":
        # compound levels are "fraction:width_deg"; a bare number is dropout-only,
        # which is what the H16 runs before this fix silently were
        frac, _, width = str(level).partition(":")
        cmd += ["--fraction", frac, "--width-deg", width or "0"]
    else:
        cmd += [MODE_FLAG[mode], str(level)]
    if mode == "sector-occlusion" and seed is None:
        cmd += ["--start-deg", "0"]
    if seed is not None:
        cmd += ["--seed", str(seed)]
    return cmd


def run(cmd, log_path):
    with open(log_path, "w") as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)


def _scenario_ids(scenarios_root):
    return sorted(d for d in os.listdir(scenarios_root)
                  if os.path.isdir(os.path.join(scenarios_root, d)))


def track_rank(degraded_root, map_path, gt_path, workers, cache_dir):
    """Rank of the true pose among the K=5 NMS peaks, via the existing
    tools/topk_peak_dump.py. Returns (mean_rank, out_of_top5, crop_starved).
    Rank is NaN-free: an out-of-top5 truth contributes MAX_OUT_TOP5 (worst)."""
    os.makedirs(cache_dir, exist_ok=True)
    csv_dir = os.path.join(cache_dir, "topk")
    cmd = [PYTHON, os.path.join(THIS_DIR, "topk_peak_dump.py"),
           "--scenarios", degraded_root, "--map", map_path, "--gt", gt_path,
           "--workers", str(workers), "--out-dir", csv_dir]
    run(cmd, os.path.join(cache_dir, "topk.log"))
    csv_path = os.path.join(csv_dir, "topk_peaks.csv")

    ranks, starved = [], 0
    with open(csv_path) as f:
        rows = list(csv.DictReader(f))
    by_scen = {}
    for r in rows:
        by_scen.setdefault(r["scenario_id"], []).append(r)
    for sid, rs in by_scen.items():
        rs.sort(key=lambda r: int(r["peak_rank"]))
        if rs and rs[0]["icp_ran"] == "False":
            starved += 1
        true_ranks = [int(r["peak_rank"]) for r in rs if r["is_true"] == "True"]
        ranks.append(min(true_ranks) if true_ranks else MAX_OUT_TOP5)
    mean_rank = float(np.mean(ranks)) if ranks else float("nan")
    out_top5 = int(sum(1 for r in ranks if r >= MAX_OUT_TOP5))
    return mean_rank, out_top5, starved


def write_outputs(out_dir, mode, rows, methods):
    os.makedirs(out_dir, exist_ok=True)
    _write_rows(out_dir, mode, rows, methods)
    return os.path.join(out_dir, "results.csv")


def _write_rows(out_dir, mode, rows, methods):
    """(re)write results.csv + table.md from the current row list."""
    fields = ["level", "seed", "method", "score", "sr_fine", "n_fail",
              "mean_e_t_mm", "median_e_t_mm", "mean_e_r_deg",
              "rank_of_truth", "truth_out_of_top5", "crop_starved",
              "scenarios_lost", "fitted_x_bias", "blend_recovered", "sec_per_scene"]
    csv_path = os.path.join(out_dir, "results.csv")
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    lines = [f"# H16 robustness sweep — mode `{mode}`\n"]
    for m in methods:
        mrows = [r for r in rows if r["method"] == m[0]]
        if not mrows:
            continue
        lines.append(f"**{m[0]}**\n")
        lines.append("| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for r in mrows:
            sc = f"{r['score']:.4f}"
            broke = (r["sr_fine"] < 1.0) or (r["score"] < 99.5)
            if broke:
                sc = f"**{sc}**"
            rank = f"{r['rank_of_truth']:.2f}" if r["rank_of_truth"] != "" else "-"
            oot = r["truth_out_of_top5"] if r["truth_out_of_top5"] != "" else "-"
            lines.append(
                f"| {r['level']} | {r['seed'] if r['seed'] is not None else '-'} | {sc} | "
                f"{r['sr_fine']:.3f} | {r['mean_e_t_mm']:.3f} mm | "
                f"{r['median_e_t_mm']:.3f} mm | {r['mean_e_r_deg']:.5f} | "
                f"{rank} | {oot} | {r['scenarios_lost'] or '-'} |")
        lines.append("")
    lines.append("Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). "
                 "raw submissions under subs/, degrade provenance under degraded/.\n")
    with open(os.path.join(out_dir, "table.md"), "w") as f:
        f.write("\n".join(lines))
    return csv_path


def main():
    ap = argparse.ArgumentParser(description="H16 degradation robustness sweep (method-agnostic).")
    ap.add_argument("--scenarios", default="scenarios/dev/A", help="clean scenario root (input)")
    ap.add_argument("--map", default="map/prior_map.pcd")
    ap.add_argument("--gt", default="scenarios/dev/gt/A.txt")
    ap.add_argument("--mode", required=True, choices=sorted(MODE_FLAG))
    ap.add_argument("--levels", required=True, help="comma-separated level values")
    ap.add_argument("--seeds", default="", help="comma-separated seeds (stochastic modes)")
    ap.add_argument("--methods", default="shipped_bbs,gloc_v1_production",
                    help="preset names or name::cmd entries")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--track-rank", action="store_true")
    ap.add_argument("--refit-bias", action="store_true",
                    help="estimate the residual x-bias per level (LOO mean/std) from "
                         "the production arm's per-scenario dx")
    ap.add_argument("--recover-with-blend", action="store_true",
                    help="re-score production SR@fine failures with the blend preset")
    ap.add_argument("--base-bias-x-m", type=float, default=0.002998)
    ap.add_argument("--rebuild", action="store_true", help="re-run degrade even if output exists")
    ap.add_argument("--resume", action="store_true",
                    help="adopt rows already persisted in out-dir/results.csv and skip "
                         "completed (level, seed) iterations")
    ap.add_argument("--dry-run", action="store_true", help="print the command matrix and exit")
    args = ap.parse_args()

    levels = [v.strip() for v in args.levels.split(",") if v.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    methods = resolve_methods(args.methods)
    out_dir = args.out_dir or os.path.join("out/robustness", args.mode)

    # build the iteration matrix: (level, seed or None)
    iters = []
    for level in levels:
        if args.mode in SEEDED_MODES and seeds:
            for s in seeds:
                iters.append((level, s))
        else:
            iters.append((level, None))

    if args.dry_run:
        print(f"mode={args.mode}  methods={[m[0] for m in methods]}  iters={len(iters)}")
        for level, seed in iters:
            tag = f"{level}".replace(":", "x") + (f"_seed{seed}" if seed is not None else "")
            droot = os.path.join(out_dir, "degraded", args.mode, tag, "A")
            print(f"\n[{args.mode} level={level} seed={seed}]")
            print("  degrade:", " ".join(degrade_cmd(args.mode, level, seed, args.scenarios, droot)))
            for name, tmpl in methods:
                sub = os.path.join(out_dir, "subs", args.mode, tag, f"{name}.txt")
                print(f"  {name}:", " ".join(fill(tmpl, droot, args.map, sub, args.workers)))
        return 0

    bleed_methods = list(methods)
    if args.recover_with_blend and all(m[0] != "blend" for m in methods):
        bleed_methods.append(("blend", list(PRESETS["blend"])))


    # resume: adopt previously-persisted rows so finished levels aren't re-run
    rows, row_order = {}, []
    csv_prev = os.path.join(out_dir, "results.csv")
    if args.resume and os.path.exists(csv_prev):
        with open(csv_prev) as f:
            for r in csv.DictReader(f):
                if not r.get("score"):
                    continue
                key = (r["level"],
                       int(r["seed"]) if r["seed"] not in ("", None) else None,
                       r["method"])
                # rows of methods not in this run are kept verbatim: a
                # single-method --resume must not erase the other methods'
                # results from results.csv (it did, before H25's benchmark)
                for num in ("score", "sr_fine", "n_fail", "mean_e_t_mm",
                            "median_e_t_mm", "mean_e_r_deg", "sec_per_scene"):
                    r[num] = float(r[num])
                for opt in ("rank_of_truth", "truth_out_of_top5", "crop_starved"):
                    if r[opt] not in ("", None):
                        r[opt] = float(r[opt])
                rows[key] = r
                row_order.append(key)
        print(f"[resume] adopted {len(rows)} persisted rows from {csv_prev}")

    # read-only guard on any persisted level-0 rows (no re-run needed)
    for key, r in rows.items():
        if key[0] in ("0", "0.0", "0.00") and r["method"] in ANCHORS:
            d = abs(float(r["score"]) - ANCHORS[r["method"]])
            ok = d <= GUARD_TOL
            print(f"    GUARD {'PASS' if ok else 'FAIL'}: {r['method']} level 0 "
                  f"(persisted) {r['score']} vs anchor {ANCHORS[r['method']]:.4f} ({d:+.4f})")

    for level, seed in iters:
        tag = f"{level}".replace(":", "x") + (f"_seed{seed}" if seed is not None else "")
        if args.resume:
            keys = [tuple([level, seed, name]) for name, _ in bleed_methods]
            if all(k in rows for k in keys):
                print(f"[skip] {args.mode} level={level} seed={seed}: all methods persisted")
                continue
        droot = os.path.join(out_dir, "degraded", args.mode, tag, "A")
        if args.rebuild or not os.path.isdir(droot):
            os.makedirs(os.path.dirname(droot), exist_ok=True)
            t0 = time.time()
            run(degrade_cmd(args.mode, level, seed, args.scenarios, droot),
                os.path.join(os.path.dirname(droot), "degrade.log"))
            print(f"[{args.mode} level={level} seed={seed}] degraded in {time.time()-t0:.0f}s")

        per_method = {}
        for name, tmpl in bleed_methods:
            sub = os.path.join(out_dir, "subs", args.mode, tag, f"{name}.txt")
            os.makedirs(os.path.dirname(sub), exist_ok=True)
            t0 = time.time()
            run(fill(tmpl, droot, args.map, sub, args.workers), sub + ".log")
            rrows, s = measure(sub, args.gt)
            per_method[name] = (rrows, s, time.time() - t0)
            print(f"  {name:22s} score={s['score']:.4f} SR@fine={s['sr_fine']:.3f} "
                  f"({time.time()-t0:.0f}s)")

            # level-0 guard
            if level in ("0", "0.0", "0.00") and name in ANCHORS:
                d = abs(s["score"] - ANCHORS[name])
                ok = d <= GUARD_TOL
                print(f"    GUARD {'PASS' if ok else 'FAIL'}: {name} level 0 "
                      f"{s['score']:.4f} vs anchor {ANCHORS[name]:.4f} ({d:+.4f})")

        rank_stats = (float("nan"), -1, -1)
        if args.track_rank:
            rank_stats = track_rank(droot, args.map, args.gt, args.workers,
                                    os.path.join(out_dir, "_rank", tag))

        prod = per_method.get("gloc_v1_production")
        fitted_bias = ""
        if args.refit_bias and prod:
            # Fit on S-fine hits only. An aliased scenario contributes a dx of
            # metres, which turns the mean into nonsense (1.97 m with a 271 mm
            # LOO sd was observed at ring-drop 12) -- the constant offset is a
            # property of the map frame and is only measurable where the pose
            # is right. Blank the column entirely if anything was lost, so the
            # table cannot be misread as a valid re-fit.
            hits = [r for r in prod[0] if np.isfinite(r["dx"]) and r["sr_fine"]]
            if len(hits) == len(prod[0]):
                dx = np.array([r["dx"] for r in hits])
                loo = [(dx.sum() - x) / (len(dx) - 1) for x in dx] if len(dx) > 1 else []
                fitted_bias = (f"{args.base_bias_x_m - float(dx.mean()):.6f}"
                               + (f" (LOO sd {np.std(loo)*1000:.3f} mm)" if loo else ""))
            else:
                fitted_bias = f"n/a ({len(prod[0]) - len(hits)} lost)"

        for name, (rrows, s, sec) in per_method.items():
            lost = ",".join(r["id"] for r in rrows if not r["sr_fine"])
            recovered = ""
            if args.recover_with_blend and name == "gloc_v1_production" and "blend" in per_method:
                failed = {r["id"] for r in rrows if not r["sr_fine"]}
                blend_rows = per_method["blend"][0]
                recovered = ",".join(r["id"] for r in blend_rows
                                     if r["id"] in failed and r["sr_fine"]) or "none"
            key = tuple([level, seed, name])
            rows[key] = {
                "level": level, "seed": seed, "method": name,
                "score": round(s["score"], 4), "sr_fine": round(s["sr_fine"], 3),
                "n_fail": s["n_fail"], "mean_e_t_mm": round(s["mean_e_t"] * 1000, 3),
                "median_e_t_mm": round(s["median_e_t"] * 1000, 3),
                "mean_e_r_deg": round(s["mean_e_r"], 5),
                "rank_of_truth": round(rank_stats[0], 3) if np.isfinite(rank_stats[0]) else "",
                "truth_out_of_top5": rank_stats[1] if rank_stats[1] >= 0 else "",
                "crop_starved": rank_stats[2] if rank_stats[2] >= 0 else "",
                "scenarios_lost": lost, "fitted_x_bias": fitted_bias,
                "blend_recovered": recovered, "sec_per_scene": round(sec / max(1, s["n"]), 2),
            }
            if key not in row_order:
                row_order.append(key)

        ordered_rows = [rows[k] for k in row_order if k in rows]
        _write_rows(out_dir, args.mode, ordered_rows, bleed_methods)

    csv_path = write_outputs(out_dir, args.mode, [rows[k] for k in row_order if k in rows],
                             bleed_methods)
    print(f"\nwrote {csv_path}")
    print(f"wrote {os.path.join(out_dir, 'table.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
