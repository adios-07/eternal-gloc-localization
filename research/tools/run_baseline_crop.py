#!/usr/bin/env python3
"""Run the shipped bl_bbs baseline with a different ICP crop radius.

baselines/ is never modified: the crop radius override is applied at runtime via
tools/baseline_crop_patch.py, which the spawned workers re-import and apply
themselves. Everything else is the shipped code path end to end.

Usage:
    python tools/run_baseline_crop.py --crop-radius-m 20 \
        --scenarios scenarios/dev/A --map map/prior_map.pcd \
        --out out/bench/crop-shipped/baseline_20.txt --workers 8
"""

import argparse
import importlib
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(THIS_DIR)
for p in (THIS_DIR, REPO):
    if p not in sys.path:
        sys.path.insert(0, p)

from baseline_crop_patch import init_worker  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--crop-radius-m", type=float, required=True)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=0)
    a = ap.parse_args()

    bl_bbs = importlib.import_module("baselines.bl_bbs.run")
    bl_bbs.ICP_CROP_RADIUS_M = a.crop_radius_m
    bl_bbs._init_worker = init_worker
    os.environ["BL_BBS_ICP_CROP_RADIUS_M"] = str(a.crop_radius_m)

    sys.argv = ["run.py", "--scenarios", a.scenarios, "--map", a.map,
                "--out", a.out, "--workers", str(a.workers)]
    bl_bbs.main()


if __name__ == "__main__":
    main()