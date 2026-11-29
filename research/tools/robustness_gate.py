#!/usr/bin/env python3
"""The standing robustness gate: score one method on clean dev plus three fixed
degraded sets and print a four-row table.

Every future pipeline change should report these four numbers, not one. The
sets are fixed so rows are comparable across time:

    clean            scenarios/dev/A                         gated: SR@fine 1.000, score >= 99.5
    mild loss        random-dropout 0.30, seed 0             gated
    structured loss  ring-drop-top 8                         gated
    severe           sector-occlusion 180 (start 0)          tracked only -- everything fails it

Thin wrapper over tools/robustness_sweep.py (one mode per call, --resume so the
degraded trees and any finished rows are reused), so the metrics, the level-0
guard and the output layout are exactly the sweep's. Nothing is scored here.

Usage:
    python tools/robustness_gate.py --method gloc_v2
    python tools/robustness_gate.py --method "cand::.venv/bin/python tools/gloc_pipeline.py \
        --scenarios {scenarios} --map {map} --out {out} --workers {workers} ... --lambda 1.37"
"""

import argparse
import csv
import os
import subprocess
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(THIS_DIR)
PYTHON = os.path.join(REPO, ".venv/bin/python")
SWEEP = os.path.join(THIS_DIR, "robustness_sweep.py")

# (row label, mode, level, seed, gated)
GATE = [
    ("clean",           "random-dropout",   "0",   "0",  True),
    ("mild loss",       "random-dropout",   "0.30", "0", True),
    ("structured loss", "ring-drop-top",    "8",   None, True),
    ("severe",          "sector-occlusion", "180", None, False),
]
BAR_SR, BAR_SCORE = 1.000, 99.5


def run_mode(mode, level, seed, method, out_dir, workers):
    cmd = [PYTHON, SWEEP, "--mode", mode, "--levels", level, "--methods", method,
           "--out-dir", os.path.join(out_dir, mode), "--workers", str(workers), "--resume"]
    if seed is not None:
        cmd += ["--seeds", seed]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def read_row(out_dir, mode, level, seed, name):
    with open(os.path.join(out_dir, mode, "results.csv")) as f:
        for r in csv.DictReader(f):
            if r["method"] == name and r["level"] == level and \
               (r["seed"] in ("", None) if seed is None else r["seed"] == seed):
                return r
    raise SystemExit(f"no row for {name} {mode} {level} seed={seed}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--method", required=True, help="one preset name or one name::cmd template")
    ap.add_argument("--out-dir", default="out/robustness/gate")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    name = args.method.split("::", 1)[0]

    for label, mode, level, seed, _ in GATE:
        print(f"[{label}] {mode} {level}" + (f" seed {seed}" if seed else ""), flush=True)
        run_mode(mode, level, seed, args.method, args.out_dir, args.workers)

    print(f"\n**gate: {name}**\n")
    print("| set | score | SR@fine | mean e_t | median e_t | lost | bar |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    all_ok = True
    for label, mode, level, seed, gated in GATE:
        r = read_row(args.out_dir, mode, level, seed, name)
        score, sr = float(r["score"]), float(r["sr_fine"])
        if gated:
            ok = sr >= BAR_SR and score >= BAR_SCORE
            all_ok &= ok
            bar = "PASS" if ok else "**FAIL**"
        else:
            bar = "tracked"
        print(f"| {label} | {score:.4f} | {sr:.3f} | {r['mean_e_t_mm']} mm | "
              f"{r['median_e_t_mm']} mm | {r['scenarios_lost'] or '-'} | {bar} |")
    print(f"\ngate {'PASSED' if all_ok else 'FAILED'} for {name}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
