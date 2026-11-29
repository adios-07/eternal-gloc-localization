#!/usr/bin/env python3
"""Sweep one pipeline parameter across two fixed arms and print a comparison table.

The two arms are the reference methods everything in this project is measured
against, pinned to their validated flag sets:

    baseline  bl_bbs numerics       k=1, lambda=0, legacy bands, match 0.3, max_nn 30
    blend     the FFT/ICP blend     k=5, nms 2.5, lambda=1.37, otherwise as above

Both run through tools/gloc_pipeline.py rather than baselines/bl_bbs/run.py,
because the baseline's ICP crop radius is a module constant and baselines/ is
never modified. The --guard check below is what makes that substitution
legitimate: in this configuration the pipeline reproduces the real baseline's
submission byte-for-byte.

--fast-fft and --floor-index stay on for both arms. Both were proven
byte-identical to the legacy paths, so poses are unaffected and runs are ~5x
faster -- but it does mean the sec/scenario column sits about 3.4 s below the
stock baseline's own timing. Constant across every row, so comparisons within a
sweep are unaffected.

Usage:
    python tools/bench_param.py --param crop-radius-m --values 5,8,10,12,15,20,25,30,50
    python tools/bench_param.py --param match-dist-m --values 0.05,0.1,0.15,0.3 --arms blend

Runs are skipped when their submission already exists, so an interrupted sweep
resumes and a finished one only rebuilds the table.
"""

import argparse
import json
import os
import subprocess
import sys
import time

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(THIS_DIR)
sys.path.insert(0, THIS_DIR)
from icp_metrics import measure  # noqa: E402  (the single source of metric truth)

PYTHON = os.path.join(REPO, ".venv/bin/python")
# v1 is the production pipeline; v2 adds --icp-solver gicp, --icp-voxel-m and a
# comma-vector --band-weights, and is byte-identical to v1 with those at their
# defaults -- so a sweep of a v2-only parameter still shares every other number
# with the rest of the series.
PIPELINES = {"v1": os.path.join(THIS_DIR, "gloc_pipeline.py"),
             "v2": os.path.join(THIS_DIR, "gloc_pipeline_v2.py")}

# Flags shared by both arms: the baseline's ICP and search settings. Anything the
# sweep overrides is applied after these, so --param match-dist-m works too.
COMMON = ["--band-weights", "legacy", "--match-dist-m", "0.3",
          "--normal-max-nn", "30", "--crop-radius-m", "5"]

ARMS = {
    "baseline": ["--k", "1", "--lambda", "0"],
    "blend":    ["--k", "5", "--nms-radius-m", "2.5", "--lambda", "1.37"],
}

# score each arm must hit at the reference point (crop 5), from docs/EXPERIMENTS.md
ANCHORS = {"baseline": 97.7411, "blend": 99.4922}


def run_one(arm, param, value, scenarios, map_path, workers, out_path, pipeline):
    """Returns seconds/scenario, from the pipeline's own meta sidecar."""
    if not os.path.exists(out_path):
        cmd = [PYTHON, pipeline, "--scenarios", scenarios, "--map", map_path,
               "--out", out_path, "--workers", str(workers)]
        cmd += COMMON + ARMS[arm] + [f"--{param}", str(value)]
        t0 = time.time()
        with open(out_path + ".log", "w") as log:
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
        print(f"  ran {arm} {param}={value} in {time.time() - t0:.0f}s", flush=True)
    else:
        print(f"  skip {arm} {param}={value} (exists)", flush=True)

    with open(out_path + ".meta.json") as f:
        return json.load(f)["runtime_sec_per_scenario"]


def table(rows, param, arm):
    head = (f"**{arm}**\n\n"
            f"| {param} | score | SR@fine | sec/scene | mean e_t | median e_t | "
            f"mean e_r | \\|dx\\| | \\|dy\\| |\n"
            f"| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    best = max(r["score"] for r in rows)
    lines = []
    for r in rows:
        sc = f"**{r['score']:.4f}**" if r["score"] == best else f"{r['score']:.4f}"
        lines.append(
            f"| {r['value']} | {sc} | {r['sr_fine']:.3f} ({r['n'] - r['n_fail']}/{r['n']}) | "
            f"{r['sec']:.2f} | {r['mean_e_t']*1000:.3f} mm | {r['median_e_t']*1000:.3f} mm | "
            f"{r['mean_e_r']:.5f} | {r['mean_dx']*1000:.3f} | {r['mean_dy']*1000:.3f} |")
    return head + "\n" + "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--param", required=True,
                    help="pipeline flag to sweep, without the leading -- (e.g. crop-radius-m)")
    ap.add_argument("--values", required=True, help="values, separated by --sep")
    ap.add_argument("--sep", default=",",
                    help="separator between values (default ','). Use ';' when the "
                         "values themselves contain commas, e.g. --param band-weights "
                         "--values '1,2,2,1,1;1,1,1,2,2' --sep ';'")
    ap.add_argument("--pipeline", choices=["v1", "v2"], default="v1",
                    help="which pipeline to call. v2 is required for parameters only "
                         "it exposes: a comma-vector --band-weights, --icp-voxel-m, "
                         "--icp-solver gicp (default v1)")
    ap.add_argument("--arms", default="baseline,blend")
    ap.add_argument("--scenarios", default="scenarios/dev/A")
    ap.add_argument("--map", default="map/prior_map.pcd")
    ap.add_argument("--gt", default="scenarios/dev/gt/A.txt")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--guard", default="out/sub_bbs.txt",
                    help="baseline arm at the reference value must match this file "
                         "byte-for-byte; '' disables")
    ap.add_argument("--guard-value", default="5",
                    help="the swept value at which the guard applies (default 5, the "
                         "baseline's own ICP_CROP_RADIUS_M)")
    args = ap.parse_args()

    values = [v.strip() for v in args.values.split(args.sep)]
    arms = [a.strip() for a in args.arms.split(",")]
    out_dir = args.out_dir or os.path.join("out/bench", args.param)
    os.makedirs(out_dir, exist_ok=True)

    results = {}
    for arm in arms:
        results[arm] = []
        for value in values:
            # a value like "1,2,2,1,1" would make an awkward filename
            safe = value.replace(",", "-").replace(" ", "")
            out_path = os.path.join(out_dir, f"{arm}_{safe}.txt")
            sec = run_one(arm, args.param, value, args.scenarios, args.map,
                          args.workers, out_path, PIPELINES[args.pipeline])
            _rows, s = measure(out_path, args.gt)
            s["value"], s["sec"] = value, sec
            results[arm].append(s)

            if (arm == "baseline" and value == args.guard_value and args.guard
                    and os.path.exists(args.guard)):
                same = (open(out_path).read() == open(args.guard).read())
                print(f"  GUARD {'PASS' if same else 'FAIL'}: baseline at "
                      f"{args.param}={value} vs {args.guard}", flush=True)
            if value == args.guard_value and arm in ANCHORS:
                d = s["score"] - ANCHORS[arm]
                print(f"  ANCHOR {arm}: {s['score']:.4f} vs expected "
                      f"{ANCHORS[arm]:.4f} ({d:+.4f})", flush=True)

    out = "\n\n".join(table(results[a], args.param, a) for a in arms)
    caption = (f"\n\nAll on {args.scenarios}, {args.workers} workers, fast FFT on "
               f"(byte-identical to legacy, ~3.4 s/scenario faster than the stock "
               f"baseline's timing). Blend arm is lambda = 1.37.")
    print("\n" + out + caption)
    with open(os.path.join(out_dir, "table.md"), "w") as f:
        f.write(out + caption + "\n")
    print(f"\nwrote {os.path.join(out_dir, 'table.md')}")


if __name__ == "__main__":
    raise SystemExit(main())
