#!/usr/bin/env python3
"""Build a degraded copy of a scenario set by removing lidar returns, for the
H16 robustness sweep (docs/H16_ROBUSTNESS_PLAN.md).

Real scans, real ground truth: only the input scan is damaged, so there is no
"does synthetic match real" gap to defend. One mode per call, one new scenario
tree per call, so every parameter change gets its own folder.

The scan's beam grid is exact and recovered without interpolation:

    ring  = clip(round((el_deg + 15) / (60/31)), 0, 31)      # 32 measured rings
    azbin = clip(floor((az_deg + 180) / 0.2), 0, 1799)       # 1800 at 0.2 deg

Every mode is then a mask over the 32 x 1800 cells -- "remove points" removes
exactly the points in the masked cells and invents nothing in their place.
`meta.json`, `calib.json` and `camera_info.json` are copied verbatim
(`camera.png` is not -- see _NON_LIDAR); the ground-truth file is never touched (it lives with the clean set
and is shared by every degraded level).

Standalone by design: it imports nothing from tools/ or baselines/, mirroring
tools/synth_scan.py's hygiene rule, so the generator and the localiser stay
independent.

Usage:
    python tools/degrade_scan.py --input scenarios/dev/A \
        --output degraded/random-dropout/f20/A --mode random-dropout \
        --fraction 0.2 --seed 0
    python tools/degrade_scan.py --input scenarios/dev/A \
        --output degraded/sector-occlusion/w90/A --mode sector-occlusion \
        --width-deg 90 --start-deg 0
    # level 0 (no-op params) is copied byte-for-byte, so clean anchors are exact
"""

import argparse
import json
import os
import shutil

import numpy as np
import open3d as o3d

# --- measured sensor model (docs/SENSORS.md; do not re-derive or round) ------
BEAMS = 32
AZIMUTHS = 1800                      # 0.2 deg steps
EL_MIN_DEG, EL_MAX_DEG = -15.0, 45.0
EL_RING_SPACING_DEG = (EL_MAX_DEG - EL_MIN_DEG) / (BEAMS - 1)   # = 60/31
RANGE_MIN_M, RANGE_MAX_M = 0.5, 70.0
SENSOR_HEIGHT_M = 1.0
AZ_BIN_DEG = 360.0 / AZIMUTHS        # = 0.2
N_CELLS = BEAMS * AZIMUTHS           # = 57600

MODES = ("random-dropout", "sector-occlusion", "range-clip", "range-clip-near",
         "ring-drop-top", "ring-drop-bottom", "ring-drop-random",
         "ring-decimate", "az-decimate", "range-noise", "compound")

_SEEDED_MODES = {"random-dropout", "ring-drop-random", "range-noise", "compound"}
# range-noise is the ONE mode that moves points instead of removing them
# (r += N(0, sigma) along the ray; direction unchanged, pose unchanged). GT
# stays exact, but it is not "removal only" and every table must say so.
_DISPLACING_MODES = {"range-noise"}
# camera.png is deliberately NOT copied: the localiser never reads it, and each
# degraded set would otherwise carry 40 identical ~70 KB images (360 copies of
# it were committed by accident once). Anything camera-based must read the
# image from the clean scenario dir.
_NON_LIDAR = ("meta.json", "calib.json", "camera_info.json")


# --------------------------------------------------------------------- grid map

def beam_indices(points):
    """(r, ring, azbin) for an (N, 3) sensor-local cloud. No resampling: every
    point is assigned to the cell it already occupies."""
    r = np.linalg.norm(points, axis=1)
    el_deg = np.degrees(np.arcsin(np.clip(points[:, 2] / np.maximum(r, 1e-9), -1.0, 1.0)))
    ring = np.clip(np.rint((el_deg - EL_MIN_DEG) / EL_RING_SPACING_DEG).astype(np.int64),
                   0, BEAMS - 1)
    az_deg = np.degrees(np.arctan2(points[:, 1], points[:, 0]))          # [-180, 180)
    azbin = np.clip(np.floor((az_deg + 180.0) / AZ_BIN_DEG).astype(np.int64),
                    0, AZIMUTHS - 1)
    return r, ring, azbin


def _azbin_centers_360():
    """Actual azimuth (deg, [0, 360)) of every azimuth bin's centre.
    Bin i covers azimuth (i*0.2 - 180) to ((i+1)*0.2 - 180), so its centre is
    (i + 0.5)*0.2 - 180 -- NOT (i + 0.5)*0.2, which is a 180 deg offset."""
    return ((np.arange(AZIMUTHS) + 0.5) * AZ_BIN_DEG - 180.0) % 360.0


# ----------------------------------------------------------------------- masks

def _dropout_cells(rng, fraction):
    """The first round(fraction * N_CELLS) cells of ONE seeded permutation.

    Levels drawn from the same seed are then nested by construction: the 10 %
    set is a strict superset of the 5 % set. Doing it via rng.choice(size=k)
    only *happens* to be nested on numpy's permutation path and silently is
    not on its Floyd-sampling path (small k / N), so the property is made
    explicit here instead of inherited from library internals."""
    k = int(round(fraction * N_CELLS))
    return rng.permutation(N_CELLS)[:k]


def _keep_mask(mode, points, params, rng):
    r, ring, azbin = beam_indices(points)
    drop = np.zeros(len(points), dtype=bool)

    if mode == "random-dropout":
        cells = _dropout_cells(rng, params["fraction"])
        cell_drop = np.zeros(N_CELLS, dtype=bool)
        cell_drop[cells] = True
        drop = cell_drop[ring * AZIMUTHS + azbin]

    elif mode == "sector-occlusion":
        width = float(params["width_deg"]) % 360.0
        start = params["start_deg"]
        if start is None:
            start = float(rng.uniform(0.0, 360.0))
        start = start % 360.0
        centers = _azbin_centers_360()
        off = (centers - start) % 360.0
        cell_drop = off < width
        drop = cell_drop[azbin]

    elif mode == "range-clip":
        drop = r > float(params["max_range_m"])

    elif mode == "range-clip-near":
        # the robot boxed in by close objects that are NOT in the map: their
        # returns are removed rather than invented, so GT stays exact
        drop = r < float(params["min_range_m"])

    elif mode == "ring-decimate":
        # keep every k-th ring -> a 16-beam (k=2) or 8-beam (k=4) sensor
        k = int(params["keep_every"])
        drop = (ring % k) != 0

    elif mode == "az-decimate":
        # keep every k-th azimuth bin -> 0.4 / 0.8 / 1.6 deg resolution
        k = int(params["keep_every"])
        drop = (azbin % k) != 0

    elif mode == "ring-drop-top":
        k = int(params["num_rings"])
        drop = ring >= (BEAMS - k)

    elif mode == "ring-drop-bottom":
        k = int(params["num_rings"])
        drop = ring < k

    elif mode == "ring-drop-random":
        k = int(params["num_rings"])
        chosen = rng.choice(np.arange(BEAMS), size=min(k, BEAMS), replace=False)
        drop = np.isin(ring, chosen)

    elif mode == "compound":
        cells = _dropout_cells(rng, params["fraction"])
        cell_drop = np.zeros(N_CELLS, dtype=bool)
        cell_drop[cells] = True
        drop_d = cell_drop[ring * AZIMUTHS + azbin]

        width = float(params["width_deg"]) % 360.0
        start = params["start_deg"]
        if start is None:
            start = float(rng.uniform(0.0, 360.0))
        off = (_azbin_centers_360() - (start % 360.0)) % 360.0
        drop_s = (off < width)[azbin]

        drop = drop_d | drop_s

    else:
        raise ValueError(f"unknown mode: {mode}")

    return ~drop


# ------------------------------------------------------------------- I/O + run

def _copy_verbatim(src, dst):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def _write_degraded(src, dst, points, keep):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)

    kept = np.ascontiguousarray(points[keep], dtype=np.float64)
    pc = o3d.geometry.PointCloud()
    pc.points = o3d.utility.Vector3dVector(kept)
    o3d.io.write_point_cloud(os.path.join(dst, "lidar.pcd"), pc)

    for name in _NON_LIDAR:
        s = os.path.join(src, name)
        if os.path.exists(s):
            shutil.copyfile(s, os.path.join(dst, name))
    return len(kept)


def _verify(dst, expected_n):
    """Round-trip the exact loader the pipeline uses (open3d) immediately after
    writing, so a format bug surfaces here and not hours later as a mystery
    score collapse."""
    pts = np.asarray(o3d.io.read_point_cloud(os.path.join(dst, "lidar.pcd")).points)
    if pts.ndim != 2 or pts.shape[1] != 3:
        raise SystemExit(f"verify failed: {dst} shape {pts.shape}")
    if not np.all(np.isfinite(pts)):
        raise SystemExit(f"verify failed: {dst} has non-finite points")
    if len(pts) != expected_n:
        raise SystemExit(f"verify failed: {dst} wrote {len(pts)}, expected {expected_n}")
    return len(pts)


def _scenario_seed(base_seed, scenario_id):
    return np.random.SeedSequence([int(base_seed), int(scenario_id)])


def degrade_tree(args):
    in_root = args.input
    ids = sorted(d for d in os.listdir(in_root)
                 if os.path.isdir(os.path.join(in_root, d)))
    if args.limit:
        ids = ids[:args.limit]
    if not ids:
        raise SystemExit(f"no scenario dirs under {in_root}")

    params = {
        "fraction": args.fraction,
        "width_deg": args.width_deg,
        "start_deg": args.start_deg,
        "max_range_m": args.max_range_m,
        "min_range_m": args.min_range_m,
        "num_rings": args.num_rings,
        "keep_every": args.keep_every,
        "sigma_m": args.sigma_m,
    }

    rows = []
    for sid in ids:
        src = os.path.join(in_root, sid)
        dst = os.path.join(args.output, sid)
        points = np.asarray(o3d.io.read_point_cloud(os.path.join(src, "lidar.pcd")).points)

        rng = np.random.default_rng(_scenario_seed(args.seed, sid))
        if args.mode == "range-noise":
            sigma = float(params["sigma_m"])
            if sigma <= 0.0:
                _copy_verbatim(src, dst)
                rows.append((sid, len(points), len(points)))
                print(f"  {sid}: {len(points)} pts, sigma 0 -> byte copy")
                continue
            r = np.linalg.norm(points, axis=1)
            u = points / np.maximum(r, 1e-9)[:, None]
            r_new = np.maximum(r + rng.normal(0.0, sigma, len(points)), RANGE_MIN_M)
            moved = u * r_new[:, None]
            act = _write_degraded(src, dst, moved, np.ones(len(points), dtype=bool))
            if args.verify:
                act = _verify(dst, len(points))
            rows.append((sid, len(points), act))
            print(f"  {sid}: {len(points)} pts, range noise sigma {sigma*1000:.0f} mm")
            continue

        keep = _keep_mask(args.mode, points, params, rng)
        n_kept = int(keep.sum())

        if n_kept == len(points):
            # no-op (level 0): byte-for-byte copy so clean anchors stay exact
            _copy_verbatim(src, dst)
            act = len(points)
        else:
            act = _write_degraded(src, dst, points, keep)
            if args.verify:
                act = _verify(dst, n_kept)

        rows.append((sid, len(points), act))
        print(f"  {sid}: {len(points)} -> {act} pts "
              f"(-{len(points) - act}, {100.0 * (len(points) - act) / max(1, len(points)):.1f}%)")

    return rows, params


def main():
    ap = argparse.ArgumentParser(
        description="Degrade a scenario set's lidar scans for the H16 robustness sweep.")
    ap.add_argument("--input", required=True, help="scenario root (e.g. scenarios/dev/A)")
    ap.add_argument("--output", required=True, help="new scenario root to write")
    ap.add_argument("--mode", required=True, choices=MODES)
    ap.add_argument("--fraction", type=float, default=0.0,
                    help="random-dropout/compound: fraction of the 57600 beams to remove")
    ap.add_argument("--width-deg", type=float, default=0.0,
                    help="sector-occlusion/compound: azimuth wedge width in degrees")
    ap.add_argument("--start-deg", type=float, default=None,
                    help="sector-occlusion/compound: wedge start (deg). Omit to draw "
                         "a random start per scenario from --seed")
    ap.add_argument("--max-range-m", type=float, default=RANGE_MAX_M,
                    help="range-clip: discard returns beyond this range")
    ap.add_argument("--min-range-m", type=float, default=0.0,
                    help="range-clip-near: discard returns closer than this range")
    ap.add_argument("--num-rings", type=int, default=0,
                    help="ring-drop-*: number of rings to remove")
    ap.add_argument("--keep-every", type=int, default=1,
                    help="ring-decimate / az-decimate: keep every k-th ring or azimuth "
                         "bin (1 = no-op)")
    ap.add_argument("--sigma-m", type=float, default=0.0,
                    help="range-noise: sd of the along-ray range perturbation in metres "
                         "(0 = no-op). The only mode that MOVES points")
    ap.add_argument("--seed", type=int, default=0,
                    help="seed for the stochastic modes (random per scenario but reproducible)")
    ap.add_argument("--limit", type=int, default=None, help="only first N scenarios (debug)")
    ap.add_argument("--verify", dest="verify", action="store_true", default=True)
    ap.add_argument("--no-verify", dest="verify", action="store_false")
    args = ap.parse_args()

    if not os.path.isdir(args.input):
        raise SystemExit(f"--input not a directory: {args.input}")
    os.makedirs(args.output, exist_ok=True)

    print(f"degrading {args.mode} -> {args.output}")
    rows, params = degrade_tree(args)

    n_in = sum(r[1] for r in rows)
    n_out = sum(r[2] for r in rows)
    # cell_sampler: "permutation" since the nestedness fix; runs recorded
    # before it (random-dropout-scan in out/robustness) used rng.choice and
    # drew different cells for the same seed -- same conclusions, not the
    # same files.
    prov = {"mode": args.mode, "seed": args.seed, "params": params,
            "cell_sampler": "permutation",
            "displaces_points": args.mode in _DISPLACING_MODES,
            "input": os.path.abspath(args.input), "output": os.path.abspath(args.output),
            "n_scenarios": len(rows), "points_in": n_in, "points_out": n_out}
    with open(os.path.join(args.output, "..", "degrade_run.json"), "w") as f:
        json.dump(prov, f, indent=2)
        f.write("\n")

    print(f"\nwrote {len(rows)} scenarios to {args.output}")
    print(f"total points {n_in} -> {n_out} "
          f"({100.0 * (n_in - n_out) / max(1, n_in):.2f}% removed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
