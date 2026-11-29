#!/usr/bin/env python3
"""Eternal GLoc Challenge, Track A -- one command from scenarios + map to a submission file.

    python3 run.py                # dev set:  scenarios/dev/A + map/prior_map.pcd -> submission.txt
    python3 run.py --eval         # eval set: scenarios/eval  + map/prior_map.pcd -> submission.txt
    python3 run.py --scenarios DIR --map FILE --out OUT.txt [--pipeline gicp|p2plane] [--workers N|auto]

Steps (all logged to <out>.log, timings and settings in <out>.meta.json):

  1. Map profile (tools/map_precompute.py, ~10 s once per map, keyed by the
     map's md5): floor/ceiling height, height bands, band weights. The
     pipeline slices with the profile's histogram-derived bands
     (--profile-bands auto), so zoned rack heights are followed.
  2. Localisation: tools/final_gicp_pipeline.py (default) or
     tools/final_p2plane_pipeline.py (--pipeline p2plane). Their one-off
     per-map caches (memory-mapped map, whole-map covariances/normals,
     ~25 s) are built under out/ on the first run.
  3. Sensor self-calibration (tools/sensor_selfcal.py): the signed
     scan-to-map residual along each ray, pooled over the confident scans,
     is the lidar's range bias; no ground truth needed.
  4. If that bias is significant (|b| > 5 mm on >= 30 scans) the scans are
     re-written with it removed into a temporary tree and step 2 runs again
     (at most twice, cumulative; ICP absorbs part of a range bias so one
     estimate recovers ~2/3). On the dev rig the bias is ~0.2 mm and no
     extra pass runs.

No per-map constants: the pipeline output is used as is.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

PIPELINES = {
    "gicp": ("tools/final_gicp_pipeline.py",
             ["--gicp-cov", "raw", "--gicp-knn", "10", "--map-cov", "global",
              "--cov-cache", "out/cov_cache"]),
    "p2plane": ("tools/final_p2plane_pipeline.py",
                ["--normal-max-nn", "10", "--robust-kernel", "gm", "--kernel-scale", "0.02",
                 "--map-normals", "global", "--normals-cache", "out/normals_cache"]),
}
COMMON = ["--band-z-shift", "--profile-bands", "auto", "--band-weights", "profile",
          "--auto-sensor-height", "--z-source", "floor", "--range-from-calib",
          "--rig-calib", "--gravity-align", "--crop-radius-m", "25",
          "--match-dist-m", "0.3,0.1", "--batch-bands", "--crop-index",
          "--preslice-bands", "--map-cache", "out/map_cache"]

RANGE_BIAS_MIN_M = 0.005
RANGE_BIAS_MIN_SCANS = 30
MAX_CORRECTIONS = 2


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run(cmd, log, label):
    t0 = time.time()
    with open(log, "a") as f:
        f.write(f"\n== {label}: {' '.join(cmd)}\n")
        f.flush()
        rc = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=HERE)
    if rc != 0:
        raise SystemExit(f"{label} failed (exit {rc}); see {log}")
    return time.time() - t0


def rewrite_scans(scenarios, bias_m, dest):
    """Copy the scenario tree with every return moved by +bias_m along its ray."""
    import numpy as np
    import open3d as o3d
    for sid in sorted(os.listdir(scenarios)):
        src = os.path.join(scenarios, sid)
        if not os.path.isdir(src):
            continue
        dst = os.path.join(dest, sid)
        os.makedirs(dst, exist_ok=True)
        for name in os.listdir(src):
            if name == "lidar.pcd":
                pts = np.asarray(o3d.io.read_point_cloud(os.path.join(src, name)).points)
                r = np.linalg.norm(pts, axis=1)
                ok = r > 1e-6
                pts = pts.copy()
                pts[ok] *= ((r[ok] + bias_m) / r[ok])[:, None]
                pcd = o3d.geometry.PointCloud()
                pcd.points = o3d.utility.Vector3dVector(pts.astype(np.float64))
                o3d.io.write_point_cloud(os.path.join(dst, name), pcd, write_ascii=False)
            else:
                shutil.copy2(os.path.join(src, name), os.path.join(dst, name))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenarios", default=None,
                    help="directory holding 000000/, 000001/, ... (default: scenarios/dev/A)")
    ap.add_argument("--eval", action="store_true", help="use scenarios/eval (same as --scenarios scenarios/eval)")
    ap.add_argument("--map", default=os.path.join(HERE, "map", "prior_map.pcd"), help="prior map .pcd (default: map/prior_map.pcd)")
    ap.add_argument("--out", default=os.path.join(HERE, "submission.txt"), help="default: submission.txt")
    ap.add_argument("--workers", default="auto")
    ap.add_argument("--pipeline", choices=sorted(PIPELINES), default="gicp")
    ap.add_argument("--no-selfcal", action="store_true", help="skip steps 3-4")
    args = ap.parse_args()
    if args.scenarios is None:
        args.scenarios = os.path.join(HERE, "scenarios", "eval" if args.eval else os.path.join("dev", "A"))
    args.scenarios = os.path.abspath(args.scenarios)     # relative paths are taken from the caller's cwd
    args.map = os.path.abspath(args.map)

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    if not os.path.isfile(args.map):
        raise SystemExit(f"map not found: {args.map}  (run tools/fetch_map.sh to download the default map, or pass --map)")
    scenario_ids = sorted(d for d in os.listdir(args.scenarios)
                          if os.path.isfile(os.path.join(args.scenarios, d, "lidar.pcd"))) \
        if os.path.isdir(args.scenarios) else []
    if not scenario_ids:
        raise SystemExit(f"no scenarios in {args.scenarios}: expected folders like 000000/ each holding "
                         f"lidar.pcd and calib.json (see README.md)")
    print(f"{len(scenario_ids)} scenarios in {args.scenarios}; map {args.map}")
    log = out + ".log"
    open(log, "w").close()
    t_all = time.time()
    steps = {}

    # 1. profile
    mhash = md5(args.map)
    profile = os.path.join(os.path.dirname(os.path.abspath(args.map)) or ".",
                           os.path.splitext(os.path.basename(args.map))[0] + ".profile.json")
    if not (os.path.exists(profile) and json.load(open(profile)).get("md5") == mhash):
        calib = None
        for sid in sorted(os.listdir(args.scenarios)):
            c = os.path.join(args.scenarios, sid, "calib.json")
            if os.path.exists(c):
                calib = c
                break
        cmd = [PY, "tools/map_precompute.py", "--map", args.map, "--out", profile] + (["--calib", calib] if calib else [])
        steps["profile_sec"] = round(run(cmd, log, "map profile"), 1)
    else:
        steps["profile_sec"] = 0.0

    # 2. pass 1
    pipe, extra = PIPELINES[args.pipeline]
    base = [PY, pipe, "--map", args.map, "--workers", str(args.workers), "--profile", profile] + COMMON + extra
    pass1 = out + ".pass1.txt"
    steps["pass1_sec"] = round(run(base + ["--scenarios", args.scenarios, "--out", pass1], log, "pass 1"), 1)
    final = pass1

    # 3-4. self-calibration and, if needed, further passes on range-corrected
    # scans. ICP absorbs part of a range bias into the pose, so one estimate
    # recovers ~2/3 of it (measured: 19 of 30 mm); the correction is applied
    # cumulatively and re-estimated, at most MAX_CORRECTIONS times.
    selfcal, corrections, cum_bias, tmp = None, [], 0.0, None
    if not args.no_selfcal:
        cur_scenarios, cur_out = args.scenarios, pass1
        for k in range(MAX_CORRECTIONS + 1):
            sc_path = out + f".selfcal{k}.json"
            steps[f"selfcal{k}_sec"] = round(run([PY, "tools/sensor_selfcal.py", "--submission", cur_out,
                                                  "--scenarios", cur_scenarios, "--map", args.map,
                                                  "--out", sc_path, "--log", log], log, f"self-calibration {k}"), 1)
            selfcal = json.load(open(sc_path))
            b = selfcal.get("range_bias_m")
            n = selfcal.get("n_scans_used", 0)
            if k == MAX_CORRECTIONS or b is None or abs(b) <= RANGE_BIAS_MIN_M or n < RANGE_BIAS_MIN_SCANS:
                break
            cum_bias += b
            corrections.append(b)
            new_tmp = tempfile.mkdtemp(prefix="submit_rangecorr_", dir=os.path.dirname(out))
            t0 = time.time()
            rewrite_scans(args.scenarios, cum_bias, new_tmp)      # always from the ORIGINAL scans
            steps[f"rewrite{k}_sec"] = round(time.time() - t0, 1)
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
            tmp = new_tmp
            cur_out = out + f".pass{k + 2}.txt"
            steps[f"pass{k + 2}_sec"] = round(run(base + ["--scenarios", tmp, "--out", cur_out], log,
                                                  f"pass {k + 2} (range-corrected by {cum_bias:+.4f} m)"), 1)
            cur_scenarios, final = tmp, cur_out
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        steps["range_corrections_m"] = corrections
        steps["range_correction_total_m"] = round(cum_bias, 5)

    shutil.copyfile(final, out)
    meta_src = final + ".meta.json"
    meta = json.load(open(meta_src)) if os.path.exists(meta_src) else {}
    # the sidecar's compute KPI covers the whole of run.py (profile, passes,
    # self-calibration), not just the localisation pass
    total = round(time.time() - t_all, 1)
    meta["submit"] = {"pipeline": pipe, "map_md5": mhash,
                      "pipeline_runtime_sec_total": meta.get("runtime_sec_total"),
                      "selfcal": ({k: v for k, v in selfcal.items() if k != "per_scan"} if selfcal else None),
                      "steps_sec": steps, "total_sec": total,
                      "final_from": os.path.basename(final)}
    meta["runtime_sec_total"] = total
    meta["runtime_sec_per_scenario"] = round(total / len(scenario_ids), 4)
    with open(out + ".meta.json", "w") as f:
        json.dump(meta, f, indent=1)
    print(f"wrote {out}  ({meta['submit']['total_sec']} s total; steps {steps}; "
          f"selfcal {meta['submit']['selfcal']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
