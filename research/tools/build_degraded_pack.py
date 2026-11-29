#!/usr/bin/env python3
"""Build a manifest-defined, pipeline-neutral degraded scenario pack."""

import argparse
import json
import os
import subprocess
import sys


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEGRADE = os.path.join(REPO, "tools", "degrade_scan.py")
PYTHON = os.path.join(REPO, ".venv", "bin", "python")


def command(entry, source, output):
    mode = entry["mode"]
    cmd = [PYTHON, DEGRADE, "--input", source, "--output", output, "--mode", mode]
    flags = {
        "fraction": "--fraction",
        "width_deg": "--width-deg",
        "max_range_m": "--max-range-m",
        "min_range_m": "--min-range-m",
        "num_rings": "--num-rings",
        "keep_every": "--keep-every",
        "sigma_m": "--sigma-m",
    }
    for key, flag in flags.items():
        if key in entry:
            cmd += [flag, str(entry[key])]
    if "seed" in entry:
        cmd += ["--seed", str(entry["seed"])]
    # Omitted start means deterministic, per-scenario random start from seed.
    return cmd


def build_entry(entry, source, root, rebuild):
    """Build one entry, optionally through sequential degradation stages."""
    stages = entry.get("stages") or [entry]
    current = source
    temporary = []
    for i, stage in enumerate(stages):
        final = i == len(stages) - 1
        name = entry["name"] if final else f"_{entry['name']}_stage{i+1}"
        output = os.path.join(root, name, "A")
        cmd = command(stage, current, output)
        print(" ".join(cmd), flush=True)
        if not os.path.isdir(output) or rebuild:
            subprocess.run(cmd, cwd=REPO, check=True)
        else:
            print(f"SKIP existing {output}", flush=True)
        if not final:
            temporary.append(os.path.dirname(output))
        current = output
    # Keep only final scenario trees. Intermediate trees are implementation
    # detail, not benchmark data.
    for path in temporary:
        import shutil
        shutil.rmtree(path, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    manifest_path = os.path.abspath(args.manifest)
    with open(manifest_path) as f:
        manifest = json.load(f)
    source = os.path.join(REPO, manifest["source_scenarios"])
    root = os.path.dirname(manifest_path)
    entries = manifest["sets"]

    for entry in entries:
        if args.dry_run:
            current = source
            for i, stage in enumerate(entry.get("stages") or [entry]):
                final = i == len(entry.get("stages") or [entry]) - 1
                name = entry["name"] if final else f"_{entry['name']}_stage{i+1}"
                output = os.path.join(root, name, "A")
                print(" ".join(command(stage, current, output)), flush=True)
                current = output
        else:
            build_entry(entry, source, root, args.rebuild)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
