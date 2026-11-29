#!/usr/bin/env python3
"""Far-clip fallback prototype (isolated lane, no pipeline edits).

Council decision B: far-clip is a shared coarse-stage (FFT init) failure.
Fallback = when a scan is detected as far-clipped, run the pipeline with
more FFT candidates (--k 10) and ICP-fitness disambiguation (--lambda 0.3)
so the true pose, even if it is not the top FFT peak, can win via ICP
fitness. Otherwise run production flags (--k 5 --lambda 0).

Detection (validated on past data):
  far-clipped if fraction of points with range > 15 m is < 0.05
  OR max range < 25 m (soft case, e.g. far20m).
  Clean scans: 33% of points beyond 15 m, max range ~69 m -> never flagged.

Usage:
  python tools/proto_farclip_fallback.py --set-dir scenarios/degraded/dev-hell/05_far12m/A \
      --out out/proto-farclip/05_far12m --gt scenarios/dev/gt/A.txt --workers 4
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np
import open3d as o3d

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHON = os.path.join(REPO, ".venv/bin/python")
PIPELINE = os.path.join(REPO, "tools/gloc_pipeline_v2.py")
MAP = os.path.join(REPO, "map/prior_map.pcd")
sys.path.insert(0, os.path.join(REPO, "tools"))
from icp_metrics import measure  # noqa: E402

FAR_THRESH_M = 15.0
OCC_THRESH = 0.05
MAXRANGE_SOFT_M = 25.0

PROD_FLAGS = ["--band-z-shift", "--band-weights", "legacy", "--k", "5",
              "--lambda", "0", "--crop-radius-m", "25", "--match-dist-m", "0.1",
              "--normal-max-nn", "10", "--robust-kernel", "gm",
              "--kernel-scale", "0.02", "--bias-x-m", "0.002999"]
FALLBACK_FLAGS = ["--band-z-shift", "--band-weights", "legacy", "--k", "10",
                  "--lambda", "0.3", "--crop-radius-m", "25", "--match-dist-m", "0.1",
                  "--normal-max-nn", "10", "--robust-kernel", "gm",
                  "--kernel-scale", "0.02", "--bias-x-m", "0.002999"]


def scan_far_stats(scan_dir):
    occs, maxrs = [], []
    for sid in sorted(os.listdir(scan_dir)):
        p = os.path.join(scan_dir, sid, "lidar.pcd")
        pts = np.asarray(o3d.io.read_point_cloud(p).points)
        r = np.linalg.norm(pts, axis=1)
        occs.append(float((r > FAR_THRESH_M).mean()))
        maxrs.append(float(r.max()))
    return np.array(occs), np.array(maxrs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gt", default=os.path.join(REPO, "scenarios/dev/gt/A.txt"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--force-fallback", action="store_true",
                    help="skip detection, always use fallback flags")
    ap.add_argument("--force-prod", action="store_true",
                    help="skip detection, always use production flags")
    ap.add_argument("--k", type=int, default=None, help="override k")
    ap.add_argument("--lambda", dest="lam", type=float, default=None,
                    help="override lambda")
    args = ap.parse_args()

    set_dir = os.path.abspath(args.set_dir)
    os.makedirs(args.out, exist_ok=True)

    occs, maxrs = scan_far_stats(set_dir)
    n_far = int((occs < OCC_THRESH).sum() + (maxrs < MAXRANGE_SOFT_M).sum())
    detected = (occs < OCC_THRESH) | (maxrs < MAXRANGE_SOFT_M)
    n_det = int(detected.sum())
    print(f"scans={len(occs)} occ>15m mean={occs.mean():.4f} "
          f"max_range mean={maxrs.mean():.2f} detected_far_clip={n_det}/{len(occs)}")

    if args.force_fallback:
        flags = FALLBACK_FLAGS
    elif args.force_prod:
        flags = PROD_FLAGS
    else:
        flags = FALLBACK_FLAGS if n_det > len(occs) // 2 else PROD_FLAGS
    if args.k is not None or args.lam is not None:
        out, i = [], 0
        while i < len(flags):
            f = flags[i]
            if f == "--k" and args.k is not None:
                out += ["--k", str(args.k)]; i += 2; continue
            if f == "--lambda" and args.lam is not None:
                out += ["--lambda", str(args.lam)]; i += 2; continue
            out.append(f); i += 1
        flags = out
    print("flags:", " ".join(flags))

    cmd = [PYTHON, PIPELINE, "--scenarios", set_dir, "--map", MAP,
           "--out", os.path.join(args.out, "submission.txt"),
           "--workers", str(args.workers)] + flags
    subprocess.run(cmd, check=True)

    res = measure(os.path.join(args.out, "submission.txt"), args.gt)
    rows = res["rows"] if isinstance(res, dict) and "rows" in res else res
    # measure() returns (rows, summary) tuple in some versions; handle both
    if isinstance(res, tuple):
        rows, summary = res
    else:
        summary = res.get("summary", {}) if isinstance(res, dict) else {}

    json.dump({"set": os.path.basename(set_dir), "flags": flags,
               "detected_far_clip": n_det, "n_scans": len(occs),
               "occ_mean": float(occs.mean()), "max_range_mean": float(maxrs.mean()),
               "summary": summary},
              open(os.path.join(args.out, "proto.json"), "w"), indent=1)
    print(json.dumps(summary, indent=1))
    print("wrote", os.path.join(args.out, "proto.json"))


if __name__ == "__main__":
    main()