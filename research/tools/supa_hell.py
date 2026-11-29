#!/usr/bin/env python3
"""Build the dev-supa-hell torture set: three EXTREMELY crazy, mutually
DISTINCT multi-degradation mixes, each chaining several degrade_scan.py passes
on the same scan tree.

Why a driver: degrade_scan.py applies exactly one mode per call (its `compound`
mode stacks only dropout + sector). A "crazy mix" of three degradations needs
the passes chained -- pass N reads pass N-1's output -- and the chain must be
recorded, because each pass overwrites the per-scenario degrade_run.json
provenance. This driver runs the chain and writes one manifest for the whole
set (git head, per-case step list, seeds, params).

The three cases are chosen as distinct failure families, not three flavours of
the same knob (the team's explicit requirement: "not just far-clip 14 in all
3"):

  STARVED   structure starvation  -- the scan keeps only a thin mid-range band
            at half the ring count: far-clip 12 m -> near-clip 6 m ->
            ring-decimate 2. Little structure survives, and what does is
            coarse in elevation.
  MIRRORED  geometric ambiguity   -- more than half the scan is gone, azimuth
            is halved, and random holes remain: sector-occlusion 200 deg ->
            az-decimate 2 -> random-dropout 0.25. The surviving arc is sparse
            and coarse, the regime where a wrong (mirror/alias) peak can tie
            the true one.
  CORRUPTED signal corruption     -- beyond-tested range noise plus missing
            rings plus random dropout: range-noise 40 mm -> ring-drop-random
            10 -> random-dropout 0.4. Tests precision collapse, not gross
            mis-localisation.

All levels sit at or beyond the dev-hell envelope (dev-hell max: far-clip
12 m, sector 180 deg, noise 30 mm, dropout 60 %), but each case is a
different physical family, so the set discriminates instead of nuking every
method to zero.

Usage:
    python tools/supa_hell.py --input scenarios/dev/A \\
        --out-root scenarios/degraded/supa-hell \\
        --manifest out/degraded-benchmark/supa-hell/manifest.json
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEGRADE = os.path.join(REPO_ROOT, "tools", "degrade_scan.py")

# case -> ordered list of degrade_scan.py steps. Each step is (mode, params).
# Params use the CLI flag names (underscores), passed straight through.
CASES = {
    "STARVED": [
        ("range-clip",       {"max_range_m": 12.0}),
        ("range-clip-near",  {"min_range_m": 6.0}),
        ("ring-decimate",    {"keep_every": 2}),
    ],
    "MIRRORED": [
        ("sector-occlusion", {"width_deg": 200.0, "start_deg": 0.0}),
        ("az-decimate",      {"keep_every": 2}),
        ("random-dropout",   {"fraction": 0.25, "seed": 0}),
    ],
    "CORRUPTED": [
        ("range-noise",      {"sigma_m": 0.040, "seed": 0}),
        ("ring-drop-random", {"num_rings": 10, "seed": 0}),
        ("random-dropout",   {"fraction": 0.40, "seed": 0}),
    ],
}

# human-readable family label for the manifest / report
FAMILY = {
    "STARVED": "structure starvation (thin mid-range band, half the rings)",
    "MIRRORED": "geometric ambiguity (sparse coarse arc, mirror/alias regime)",
    "CORRUPTED": "signal corruption (beyond-tested noise + missing rings)",
}


def git_head():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"],
                                       cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def run_step(mode, params, in_root, out_root):
    cmd = [sys.executable, DEGRADE, "--input", in_root, "--output", out_root,
           "--mode", mode]
    for k, v in params.items():
        cmd += [f"--{k.replace('_', '-')}", str(v)]
    print(f"    $ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True)


def build_case(case, steps, in_root, out_root, work_root):
    print(f"[{case}] {FAMILY[case]}", flush=True)
    tmp = os.path.join(work_root, case)
    os.makedirs(tmp, exist_ok=True)
    cur = in_root
    for i, (mode, params) in enumerate(steps):
        last = (i == len(steps) - 1)
        nxt = out_root if last else os.path.join(tmp, f"pass{i}")
        if os.path.isdir(nxt):
            shutil.rmtree(nxt)
        run_step(mode, params, cur, nxt)
        cur = nxt
    return cur


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default="scenarios/dev/A",
                    help="clean scenario root (default scenarios/dev/A)")
    ap.add_argument("--out-root", default="scenarios/degraded/supa-hell",
                    help="where the three case trees are written")
    ap.add_argument("--manifest", default="out/degraded-benchmark/supa-hell/manifest.json")
    ap.add_argument("--only", default=None, choices=sorted(CASES),
                    help="build a single case (default: all three)")
    args = ap.parse_args()

    in_root = os.path.join(REPO_ROOT, args.input) if not os.path.isabs(args.input) else args.input
    out_root = os.path.join(REPO_ROOT, args.out_root) if not os.path.isabs(args.out_root) else args.out_root
    manifest_path = os.path.join(REPO_ROOT, args.manifest) if not os.path.isabs(args.manifest) else args.manifest

    cases = [args.only] if args.only else list(CASES)
    work_root = tempfile.mkdtemp(prefix="supa_hell_", dir="/tmp/opencode")
    print(f"work dir: {work_root}", flush=True)

    manifest = {
        "generator": "tools/supa_hell.py",
        "git_head": git_head(),
        "input": os.path.relpath(in_root, REPO_ROOT),
        "out_root": os.path.relpath(out_root, REPO_ROOT),
        "cases": {},
    }
    for case in cases:
        case_out = os.path.join(out_root, case, "A")
        os.makedirs(os.path.dirname(case_out), exist_ok=True)
        build_case(case, CASES[case], in_root, case_out, work_root)
        n = len([d for d in os.listdir(case_out)
                 if os.path.isdir(os.path.join(case_out, d))])
        manifest["cases"][case] = {
            "family": FAMILY[case],
            "out": os.path.relpath(case_out, REPO_ROOT),
            "n_scenarios": n,
            "steps": [{"mode": m, "params": p} for m, p in CASES[case]],
        }
        print(f"[{case}] wrote {n} scenarios to {case_out}", flush=True)

    os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"manifest -> {manifest_path}", flush=True)
    shutil.rmtree(work_root, ignore_errors=True)


if __name__ == "__main__":
    main()
