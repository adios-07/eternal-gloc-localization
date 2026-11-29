#!/usr/bin/env python3
"""Benchmark isolated localisation methods against a degraded scenario pack.

Inputs stay read-only. Every method gets its own output lane containing the
submission, pipeline log, method metadata, and scorer rows. This tool does not
edit pipeline files or degraded scenarios.
"""

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(THIS_DIR)
PYTHON = os.path.join(REPO, ".venv/bin/python")
sys.path.insert(0, THIS_DIR)
from icp_metrics import measure  # noqa: E402


METHODS = {
    "shipped_bbs": [PYTHON, os.path.join(REPO, "baselines/bl_bbs/run.py"),
                    "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}",
                    "--workers", "{workers}"],
    "gloc_production_v2": [PYTHON, os.path.join(REPO, "tools/gloc_pipeline_v2.py"),
                            "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}",
                            "--workers", "{workers}", "--band-z-shift", "--band-weights", "legacy",
                            "--k", "5", "--lambda", "0", "--crop-radius-m", "25",
                            "--match-dist-m", "0.1", "--normal-max-nn", "10",
                            "--robust-kernel", "gm", "--kernel-scale", "0.02",
                            "--bias-x-m", "0.002999"],
    "gloc_lambda03": [PYTHON, os.path.join(REPO, "tools/gloc_pipeline_v2.py"),
                       "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}",
                       "--workers", "{workers}", "--band-z-shift", "--band-weights", "legacy",
                       "--k", "5", "--lambda", "0.3", "--crop-radius-m", "25",
                       "--match-dist-m", "0.1", "--normal-max-nn", "10",
                       "--robust-kernel", "gm", "--kernel-scale", "0.02",
                       "--bias-x-m", "0.002999"],
    "gloc_match03": [PYTHON, os.path.join(REPO, "tools/gloc_pipeline_v2.py"),
                      "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}",
                      "--workers", "{workers}", "--band-z-shift", "--band-weights", "legacy",
                      "--k", "5", "--lambda", "0", "--crop-radius-m", "25",
                      "--match-dist-m", "0.3", "--normal-max-nn", "10",
                      "--robust-kernel", "gm", "--kernel-scale", "0.02",
                      "--bias-x-m", "0.002999"],
    "gicp_h25": [PYTHON, os.path.join(REPO, "tools/gloc_pipeline_gicp.py"),
                  "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}",
                  "--workers", "{workers}", "--band-z-shift", "--band-weights", "legacy",
                  "--k", "5", "--lambda", "0", "--crop-radius-m", "25",
                  "--match-dist-m", "0.3,0.1", "--gicp-cov", "raw", "--gicp-knn", "10",
                  "--bias-x-m", "0"],
    # Exact documented H25 preset / robustness_sweep preset. Kept separate
    # from gicp_h25 above because this is the historical dev-best search setup.
    "gloc_gicp": [PYTHON, os.path.join(REPO, "tools/gloc_pipeline_gicp.py"),
                  "--scenarios", "{scenarios}", "--map", "{map}", "--out", "{out}",
                  "--workers", "{workers}", "--k", "5", "--lambda", "0",
                  "--crop-radius-m", "25", "--match-dist-m", "0.3,0.1",
                  "--band-weights", "new", "--gicp-cov", "raw", "--gicp-knn", "10",
                  "--bias-x-m", "0.002237"],
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fill(template, scenarios, map_path, out_path, workers):
    vals = {"scenarios": scenarios, "map": map_path, "out": out_path,
            "workers": str(workers)}
    return [x.format(**vals) for x in template]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", default="scenarios/degraded/dev-stress")
    ap.add_argument("--map", default="map/prior_map.pcd")
    ap.add_argument("--gt", default="scenarios/dev/gt/A.txt")
    ap.add_argument("--out", default="out/degraded-benchmark/dev-stress")
    ap.add_argument("--methods", default="shipped_bbs,gloc_production_v2")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--sets", default=None, help="comma-separated pack set names")
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()

    pack = os.path.abspath(args.pack)
    out_root = os.path.abspath(args.out)
    with open(os.path.join(pack, "manifest.json")) as f:
        pack_manifest = json.load(f)
    selected = set(args.sets.split(",")) if args.sets else None
    methods = [x.strip() for x in args.methods.split(",") if x.strip()]
    unknown = [x for x in methods if x not in METHODS]
    if unknown:
        raise SystemExit(f"unknown methods {unknown}; choose: {', '.join(METHODS)}")

    run_meta = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "pack": pack,
        "pack_manifest_sha256": sha256(os.path.join(pack, "manifest.json")),
        "map": os.path.abspath(args.map),
        "gt": os.path.abspath(args.gt),
        "methods": methods,
        "workers": args.workers,
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
    }
    os.makedirs(out_root, exist_ok=True)
    with open(os.path.join(out_root, "benchmark_manifest.json"), "w") as f:
        json.dump(run_meta, f, indent=2); f.write("\n")

    rows = []
    for entry in pack_manifest["sets"]:
        name = entry["name"]
        if selected and name not in selected:
            continue
        scenarios = os.path.join(pack, name, "A")
        for method in methods:
            lane = os.path.join(out_root, name, method)
            sub = os.path.join(lane, "submission.txt")
            log = os.path.join(lane, "pipeline.log")
            score_json = os.path.join(lane, "score.json")
            os.makedirs(lane, exist_ok=True)
            if os.path.exists(score_json) and not args.rebuild:
                print(f"SKIP {name}/{method}", flush=True)
                with open(score_json) as f: rows.append(json.load(f))
                continue
            cmd = fill(METHODS[method], scenarios, args.map, sub, args.workers)
            with open(os.path.join(lane, "method.json"), "w") as f:
                json.dump({"method": method, "command": cmd, "set": entry}, f, indent=2); f.write("\n")
            print(f"RUN {name}/{method}", flush=True)
            env = os.environ.copy()
            env.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
                        "MKL_NUM_THREADS": "1", "NUMEXPR_NUM_THREADS": "1"})
            with open(log, "w") as lf:
                subprocess.run(cmd, cwd=REPO, env=env, stdout=lf, stderr=subprocess.STDOUT, check=True)
            per_scene, summary = measure(sub, args.gt)
            record = {"set": name, "method": method, **summary,
                      "submission": os.path.relpath(sub, REPO),
                      "scenario_manifest": entry}
            with open(score_json, "w") as f:
                json.dump(record, f, indent=2); f.write("\n")
            rows.append(record)

    fields = ["set", "method", "score", "sr_fine", "n_fail", "mean_e_t",
              "median_e_t", "mean_e_r", "submission"]
    with open(os.path.join(out_root, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for r in rows: w.writerow({k: r.get(k, "") for k in fields})
    print(f"wrote {len(rows)} method/set rows to {out_root}/results.csv")


if __name__ == "__main__":
    main()
