#!/usr/bin/env python3
"""Method-vs-method benchmark table over one or more scenario sets.

One row per (set, method) from existing submissions -- nothing is run here.
Metrics come from tools/icp_metrics.py:measure (the shipped scorer for score /
SR@fine, plus the translation-error breakdown) so they cannot drift from the
rest of the series; runtime is what the submission's own .meta.json sidecar
declares (wall seconds per scenario, workers as recorded there).

    python tools/bench_methods.py \\
        --set "dev 40::scenarios/dev/gt/A.txt" \\
        --set "latest 300::scenarios/latest_scenarios/dev/gt/gt.txt" \\
        --method "shipped bl_bbs::out/sub_bbs.txt::out/latest/sub_bbs.txt" \\
        --method "gloc H24::out/h2h/z_dev_md03_bias.txt::out/h2h/z_300_md0.3.txt" \\
        --method "gloc_gicp H25::out/gicp/bench/gicp_dev_bias.txt::out/gicp/bench/gicp_300_sch0301.txt"

A --method takes one submission per --set, in order; '-' skips a cell.
Columns: score, SR@fine (n/N), mean / median e_t over all scenarios, median
e_t over the hits only (SR@fine scenarios -- how good a correct localisation
is, independent of how many there were), mean e_r, worst e_t, sec/scene.
"""

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from icp_metrics import measure  # noqa: E402


def row(label, sub, gt):
    rows, s = measure(sub, gt)
    hits = [r["e_t"] for r in rows if r["sr_fine"]]
    sec, workers = float("nan"), "?"
    meta = sub + ".meta.json"
    if os.path.exists(meta):
        m = json.load(open(meta))
        sec = m.get("runtime_sec_per_scenario") or float("nan")
        workers = m.get("params", {}).get("workers", "?")
    w = s["worst"]
    return (f"| {label} | {s['score']:.4f} | {s['sr_fine']:.3f} ({s['n'] - s['n_fail']}/{s['n']}) | "
            f"{s['mean_e_t']*1000:.2f} | {s['median_e_t']*1000:.2f} | "
            f"{np.median(hits)*1000 if hits else float('nan'):.2f} | {s['mean_e_r']:.4f} | "
            f"{w['id']} {w['e_t']*1000:.0f} | {sec:.1f} ({workers}) |")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", action="append", required=True,
                    help="'label::gt_path'; repeatable, order matters")
    ap.add_argument("--method", action="append", required=True,
                    help="'label::sub_for_set1::sub_for_set2...'; '-' skips a set")
    ap.add_argument("--out", help="also write the markdown here")
    args = ap.parse_args(argv)

    sets = [x.split("::", 1) for x in args.set]
    methods = [x.split("::") for x in args.method]
    head = ("| method | score | SR@fine | mean e_t (mm) | median e_t (mm) | "
            "median e_t, hits (mm) | mean e_r (deg) | worst (id, mm) | sec/scene (workers) |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    out = []
    for si, (slabel, gt) in enumerate(sets):
        out.append(f"**{slabel}**\n\n{head}")
        for m in methods:
            label, subs = m[0], m[1:]
            if si >= len(subs) or subs[si] == "-":
                continue
            if not os.path.exists(subs[si]):
                out.append(f"| {label} | (missing: {subs[si]}) |")
                continue
            out.append(row(label, subs[si], gt))
        out.append("")
    text = "\n".join(out)
    print(text)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
