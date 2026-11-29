#!/usr/bin/env python3
"""Renders synthetic lidar scans from the prior 3D point-cloud map, producing
scenario directories that mirror scenarios/dev/A/<id>/ exactly (minus
camera.png -- the map is textureless, so there is nothing to render a camera
frame from).

This is Phase 1 of docs/SYNTHETIC_DATA.md. Two problems with a naive
occlusion-only renderer, measured there against the real dev set:

  1. Elevation must snap to the 32 *measured* ring elevations
     (linspace(-15, 45, 32), spacing 1.935 deg), not 32 uniform bins across
     the vertical span (spacing 1.875 deg) -- a small but real difference.
  2. Azimuth "splatting" is the fix that actually matters: near the sensor an
     azimuth bin (0.2 deg) is far narrower than the map's own point spacing
     (median 0.056 m), so a beam aimed at near geometry slips between map
     samples and registers on the far wall behind it -- points relocated, not
     lost. Giving each point the angular footprint its spacing deserves
     before the z-buffer runs fixes this; see simulate_scan() below.

Generator parameters (this file) and localiser parameters (tools/bbs_blend.py
etc.) are intentionally not shared -- see docs/SYNTHETIC_DATA.md's "parameter
separation contract". This file imports nothing from tools/ or baselines/ and
defines every constant it needs locally.

Usage:
    .venv/bin/python tools/synth_scan.py --map map/prior_map.pcd \\
        --out synth/A --gt-out synth/gt/A.txt --n 500 --workers 8

    # render at an existing GT file's exact poses (ids reused verbatim), so
    # results line up 1:1 with a real split:
    .venv/bin/python tools/synth_scan.py --map map/prior_map.pcd \\
        --out /tmp/synthtest/A --gt-out /tmp/synthtest/gt/A.txt \\
        --poses-from scenarios/dev/gt/A.txt --workers 4
"""

import argparse
import json
import math
import multiprocessing
import os
import shutil
import time

import numpy as np
import open3d as o3d
from scipy.ndimage import binary_erosion

# --- sensor model -- MEASURED from the real data (docs/SENSORS.md, Phase 0
# of docs/SYNTHETIC_DATA.md); use exactly, never re-derive or round. ---------
BEAMS = 32
AZIMUTHS = 1800                      # 0.2 deg steps
EL_MIN_DEG, EL_MAX_DEG = -15.0, 45.0
RING_ELEVATIONS_DEG = np.linspace(-15.0, 45.0, 32)   # spacing 1.935 deg. NOT 32 uniform bins across the span.
RANGE_MIN_M, RANGE_MAX_M = 0.5, 70.0
RANGE_NOISE_M = 0.02                 # gaussian, applied along the ray
SENSOR_HEIGHT_M = 1.0                # rig height; sensor sits at (x, y, 1.0)
MAP_POINT_SPACING_M = 0.056          # measured median NN spacing of the map
AZ_BIN_RAD = 2 * np.pi / 1800        # = 0.003491
# Ring spacing in closed form: (EL_MAX_DEG - EL_MIN_DEG) / (BEAMS - 1) = 60/31,
# bit-identical to 60.0/31.0 (45.0 and -15.0 are exact in binary float, so the
# subtraction is exact too). Nearest-ring assignment via this arithmetic is
# equivalent to a nearest-neighbour search against RING_ELEVATIONS_DEG for an
# evenly spaced table, without the (N, 32) distance matrix that would cost
# gigabytes at map scale.
EL_RING_SPACING_DEG = (EL_MAX_DEG - EL_MIN_DEG) / (BEAMS - 1)

# --- generator-owned parameters (not shared with any localiser) -------------
K_MAX_DEFAULT = 9
N_POSES_DEFAULT = 40
SEED_DEFAULT = 0
WORKERS_DEFAULT = 8
LATERAL_SIGMA_DEFAULT = 0.0        # measured dead end: lateral jitter raises the FFT
                                   # score instead of lowering it, because BEV occupancy is
                                   # binary -- see docs/SYNTHETIC_DATA.md. Kept as a flag only.
MIN_POINTS_DEFAULT = 53000           # real scans span 53674-57499 pts; a
                                      # sampled pose rendering fewer than this
                                      # is rejected and re-sampled
MAX_POSE_RETRIES = 20                # cap on re-sampling attempts per pose
PLAN_CELL_M = 5.0                    # map prefilter bucket size
POSE_GRID_M = 0.25                   # plan-view occupancy grid for pose sampling
RACK_Z_MIN_M, RACK_Z_MAX_M = 0.6, 6.0   # rack band used to build the occupancy mask
ROBOT_FOOTPRINT_M = 0.5              # erosion radius so a valid cell has clearance
EROSION_RADIUS_CELLS = int(round(ROBOT_FOOTPRINT_M / POSE_GRID_M))  # = 2
FRAC_R_THRESH_M = 5.3                # the project's key validation statistic

# calib.json is copied verbatim from the real dev set; resolved relative to
# this file so invocation from any CWD still finds it.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALIB_SRC = os.path.join(_REPO_ROOT, "scenarios", "dev", "A", "000000", "calib.json")


# --------------------------------------------------------------------------- map I/O + prefilter

def load_map(path):
    """The map as float32 XYZ (Performance: halves resident memory vs the
    float64 the file stores; per-pose math below still runs in float64 on the
    much smaller per-pose subset, so this costs no precision that matters at
    a 70 m sensor range with 0.02 m noise)."""
    pc = o3d.io.read_point_cloud(path)
    return np.asarray(pc.points, dtype=np.float32)


def build_cell_index(map_points):
    """Buckets point INDICES into PLAN_CELL_M x PLAN_CELL_M plan-view cells,
    once at load. Returns {(ix, iy): int64 index array into map_points}."""
    ix = np.floor(map_points[:, 0] / PLAN_CELL_M).astype(np.int64)
    iy = np.floor(map_points[:, 1] / PLAN_CELL_M).astype(np.int64)
    order = np.lexsort((iy, ix))
    ix_o, iy_o = ix[order], iy[order]
    change = np.empty(len(order), dtype=bool)
    change[0] = True
    change[1:] = (ix_o[1:] != ix_o[:-1]) | (iy_o[1:] != iy_o[:-1])
    starts = np.flatnonzero(change)
    ends = np.append(starts[1:], len(order))
    return {(int(ix_o[s]), int(iy_o[s])): order[s:e] for s, e in zip(starts, ends)}


def gather_near(cell_index, x, y, range_m):
    """Index array into map_points for every point in a cell whose nearest
    corner is within range_m of (x, y). A cheap prefilter only -- the exact
    range/elevation gate still runs in simulate_scan, so a cell admitted here
    that turns out empty of in-range points is harmless."""
    cx = int(math.floor(x / PLAN_CELL_M))
    cy = int(math.floor(y / PLAN_CELL_M))
    reach = int(math.ceil(range_m / PLAN_CELL_M)) + 1
    parts = []
    for dxc in range(-reach, reach + 1):
        for dyc in range(-reach, reach + 1):
            key = (cx + dxc, cy + dyc)
            arr = cell_index.get(key)
            if arr is None:
                continue
            x0, y0 = key[0] * PLAN_CELL_M, key[1] * PLAN_CELL_M
            corner_dx = min(abs(x - x0), abs(x - (x0 + PLAN_CELL_M)))
            corner_dy = min(abs(y - y0), abs(y - (y0 + PLAN_CELL_M)))
            if math.hypot(corner_dx, corner_dy) <= range_m:
                parts.append(arr)
    if not parts:
        return np.empty(0, dtype=np.int64)
    return np.concatenate(parts)


# --------------------------------------------------------------------------- core algorithm

def simulate_scan(map_points, x, y, yaw, rng, k_max, lateral_sigma):
    """The scan a spec-conformant lidar at (x, y, SENSOR_HEIGHT_M) with
    heading yaw would return against map_points, as an (N, 3) float64 array
    of hit points in the SENSOR-LOCAL frame (sensor at origin, z measured
    from the sensor, frame rotated so the robot's heading is +x).

    map_points should already be a near-pose subset (see gather_near) for
    speed; passing the whole map is correct too, just slower.
    """
    rel = map_points.astype(np.float64) - np.array([x, y, SENSOR_HEIGHT_M])
    r = np.linalg.norm(rel, axis=1)
    el_deg = np.degrees(np.arcsin(np.clip(rel[:, 2] / np.maximum(r, 1e-9), -1.0, 1.0)))

    valid = ((r >= RANGE_MIN_M) & (r <= RANGE_MAX_M)
             & (el_deg >= EL_MIN_DEG) & (el_deg <= EL_MAX_DEG))
    rel, r, el_deg = rel[valid], r[valid], el_deg[valid]
    if len(r) == 0:
        return np.empty((0, 3), dtype=np.float64)

    az = np.arctan2(rel[:, 1], rel[:, 0])
    i_az = np.clip(((az + np.pi) / (2 * np.pi) * AZIMUTHS).astype(np.int64), 0, AZIMUTHS - 1)
    # Nearest of the 32 measured ring elevations, in closed form (see
    # EL_RING_SPACING_DEG) -- NOT 32 uniform bins across the vertical span.
    i_el = np.clip(np.rint((el_deg - EL_MIN_DEG) / EL_RING_SPACING_DEG).astype(np.int64),
                    0, BEAMS - 1)

    # --- azimuth splatting: the fix that matters (module docstring). Give
    # each point the angular footprint its physical spacing deserves, so
    # beams don't slip between map points and register on the far wall
    # behind. Splatting changes only which BINS a point competes in -- its
    # own r, and the xyz it contributes if it wins, are unchanged below.
    k = np.ceil(MAP_POINT_SPACING_M / (r * AZ_BIN_RAD)).astype(np.int64)
    k = np.clip(k, 1, k_max)
    k = k + (1 - k % 2)          # force odd, so the splat is symmetric about i_az
    k = np.clip(k, 1, k_max)     # re-clip: forcing odd may have pushed k_max over

    src_parts, off_parts = [], []
    for kk in np.unique(k):
        sel = np.flatnonzero(k == kk)
        half = int(kk) // 2
        offs = np.arange(-half, half + 1, dtype=np.int64)
        src_parts.append(np.repeat(sel, kk))
        off_parts.append(np.tile(offs, len(sel)))
    src_idx = np.concatenate(src_parts)
    az_offset = np.concatenate(off_parts)

    i_az_s = (i_az[src_idx] + az_offset) % AZIMUTHS
    i_el_s = i_el[src_idx]
    r_s = r[src_idx]

    # --- z-buffer: nearest splatted point wins each (azimuth, elevation) beam
    beam = i_az_s * BEAMS + i_el_s
    order = np.lexsort((r_s, beam))          # r_s = splatted r array
    _, first = np.unique(beam[order], return_index=True)
    keep_idx = order[first]

    orig_idx = src_idx[keep_idx]             # map back to the point's own (pre-splat) r/xyz
    hit_r = r[orig_idx]
    hits = rel[orig_idx]

    # --- range noise, along the ray, right metric magnitude
    scale = 1.0 + rng.normal(0.0, RANGE_NOISE_M, len(orig_idx)) / hit_r
    hits = hits * scale[:, None]

    # --- lateral jitter, perpendicular to each ray. MEASURED: a real point's
    # residual to the nearest map point is range-independent (median ~0.04 m
    # across the 0-5/5-10/10-20/20-40/40-70 m bands), so this is a
    # fixed-sigma displacement -- NOT beam divergence, which would scale with
    # range. Orthogonal to the along-ray range noise above; order between the
    # two does not matter.
    if lateral_sigma > 0.0 and len(hits):
        u = hits / np.maximum(np.linalg.norm(hits, axis=1), 1e-9)[:, None]
        # per-point seed vector: world z-axis, except where u is nearly
        # parallel to z (|u_z| > 0.9), use the x-axis instead -- a single
        # fixed seed degenerates wherever u is parallel to it.
        seed = np.tile(np.array([0.0, 0.0, 1.0]), (len(u), 1))
        near_z = np.abs(u[:, 2]) > 0.9
        seed[near_z] = np.array([1.0, 0.0, 0.0])
        e1 = seed - (np.sum(seed * u, axis=1))[:, None] * u
        e1 = e1 / np.maximum(np.linalg.norm(e1, axis=1), 1e-9)[:, None]
        e2 = np.cross(u, e1)
        assert np.all(np.isfinite(e1)) and np.all(np.isfinite(e2))
        assert np.allclose(np.linalg.norm(e1, axis=1), 1.0, atol=1e-6)
        assert np.allclose(np.linalg.norm(e2, axis=1), 1.0, atol=1e-6)
        hits = (hits + e1 * rng.normal(0.0, lateral_sigma, (len(hits), 1))
                     + e2 * rng.normal(0.0, lateral_sigma, (len(hits), 1)))

    # --- world -> sensor frame: rotate by -yaw about z
    c, s = np.cos(-yaw), np.sin(-yaw)
    xs = c * hits[:, 0] - s * hits[:, 1]
    ys = s * hits[:, 0] + c * hits[:, 1]
    return np.stack([xs, ys, hits[:, 2]], axis=1)


# --------------------------------------------------------------------------- pose sampling

def _disc_structure(radius_cells):
    rr = np.arange(-radius_cells, radius_cells + 1)
    yy, xx = np.meshgrid(rr, rr, indexing="ij")
    return (xx * xx + yy * yy) <= radius_cells * radius_cells


def build_pose_grid(map_points):
    """Precomputes the free plan-view cells poses may be drawn from: no
    rack-band (0.6 <= z < 6.0) point in the cell, eroded so every cell within
    ROBOT_FOOTPRINT_M is also free. Returns a small dict of arrays cheap
    enough to hand to each worker process (see _init_worker), so a rejected
    pose can be re-drawn in-process without re-loading or re-eroding the map.
    """
    x_min, x_max = float(map_points[:, 0].min()), float(map_points[:, 0].max())
    y_min, y_max = float(map_points[:, 1].min()), float(map_points[:, 1].max())

    nx = int(np.ceil((x_max - x_min) / POSE_GRID_M)) + 1
    ny = int(np.ceil((y_max - y_min) / POSE_GRID_M)) + 1

    z = map_points[:, 2]
    band = map_points[(z >= RACK_Z_MIN_M) & (z < RACK_Z_MAX_M)]
    ix = np.clip(((band[:, 0] - x_min) / POSE_GRID_M).astype(np.int64), 0, nx - 1)
    iy = np.clip(((band[:, 1] - y_min) / POSE_GRID_M).astype(np.int64), 0, ny - 1)
    occ = np.zeros((nx, ny), dtype=bool)
    occ[ix, iy] = True

    struct = _disc_structure(EROSION_RADIUS_CELLS)
    valid = binary_erosion(~occ, structure=struct, border_value=0)

    vi, vj = np.nonzero(valid)
    if len(vi) == 0:
        raise SystemExit("build_pose_grid: no free space survives erosion; check the map/rack band")

    return {"x_min": x_min, "y_min": y_min, "vi": vi, "vj": vj}


def sample_poses_from_grid(grid, n, rng):
    """n continuous (x, y, yaw) poses drawn uniformly from the free cells in
    `grid` (see build_pose_grid). x, y get uniform within-cell jitter and
    yaw ~ Uniform(-pi, pi): all three stay continuous, never snapped to the
    sampling grid. Uses the map's own bounds (x starts at -0.02, not 0).
    """
    vi, vj = grid["vi"], grid["vj"]
    x_min, y_min = grid["x_min"], grid["y_min"]

    chosen = rng.integers(0, len(vi), size=n)
    jitter_x = rng.uniform(0.0, POSE_GRID_M, size=n)
    jitter_y = rng.uniform(0.0, POSE_GRID_M, size=n)
    xs = x_min + vi[chosen] * POSE_GRID_M + jitter_x
    ys = y_min + vj[chosen] * POSE_GRID_M + jitter_y
    yaws = rng.uniform(-np.pi, np.pi, size=n)
    return xs, ys, yaws


def sample_poses(map_points, n, rng):
    """Convenience wrapper: build_pose_grid + sample_poses_from_grid in one
    call, kept for callers that don't need to re-draw individual poses."""
    return sample_poses_from_grid(build_pose_grid(map_points), n, rng)


# --------------------------------------------------------------------------- GT + output I/O

def parse_gt_line(line):
    """One GT line -> (scenario_id, x, y, yaw); inverse of pose_to_gt_line."""
    tokens = line.split()
    if len(tokens) != 13:
        raise ValueError(f"expected 13 tokens (id + 12 pose values), got {len(tokens)}: {line!r}")
    scenario_id = tokens[0]
    v = [float(t) for t in tokens[1:]]
    x, y = v[3], v[7]
    yaw = math.atan2(v[4], v[0])          # r21, r11 = sin(yaw), cos(yaw)
    return scenario_id, x, y, yaw


def load_poses_from(path):
    """Poses from an existing GT file, in file order, ids reused verbatim so
    a rendered set lines up 1:1 with the file it was rendered from."""
    poses = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                poses.append(parse_gt_line(line))
    return poses


def pose_to_gt_line(scenario_id, x, y, yaw):
    """T_map_base as a 3x4 KITTI-style line: rotation is yaw about z,
    translation is (x, y, SENSOR_HEIGHT_M)."""
    c, s = math.cos(yaw), math.sin(yaw)
    values = [c, -s, 0.0, x,
              s, c, 0.0, y,
              0.0, 0.0, 1.0, SENSOR_HEIGHT_M]
    return scenario_id + " " + " ".join(f"{v:.9e}" for v in values)


def write_scenario(out_dir, scenario_id, hits_local, calib_src):
    scen_dir = os.path.join(out_dir, scenario_id)
    os.makedirs(scen_dir, exist_ok=True)

    pc = o3d.geometry.PointCloud()
    pc.points = o3d.utility.Vector3dVector(hits_local)
    o3d.io.write_point_cloud(os.path.join(scen_dir, "lidar.pcd"), pc)

    meta = {"scenario_id": scenario_id, "track": "A", "world_id": "synth"}
    with open(os.path.join(scen_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")

    shutil.copyfile(calib_src, os.path.join(scen_dir, "calib.json"))


# --------------------------------------------------------------------------- parallel driver
#
# Workers start via "spawn" and reload the map themselves rather than
# inheriting it through fork: the parent has already used Open3D by the time
# a pool would be created (to sample poses / resolve bounds), and forking a
# process with Open3D's live thread pools gives the child locks whose owning
# threads do not exist in it -- a known deadlock in this repo, see
# tools/bbs_blend.py. _CTX is per-process state, populated once by the pool
# initializer.

_CTX = {}


def _init_worker(map_path, out_dir, k_max, calib_src, lateral_sigma, pose_grid, min_points):
    map_points = load_map(map_path)
    cell_index = build_cell_index(map_points)
    _CTX.update(map_points=map_points, cell_index=cell_index, out_dir=out_dir,
                k_max=k_max, calib_src=calib_src, lateral_sigma=lateral_sigma,
                pose_grid=pose_grid, min_points=min_points)


def _render_at(x, y, yaw, rng):
    """Render one pose against the loaded map; returns (hits, n_pts)."""
    idx = gather_near(_CTX["cell_index"], x, y, RANGE_MAX_M)
    pts_near = _CTX["map_points"][idx]
    hits = simulate_scan(pts_near, x, y, yaw, rng, _CTX["k_max"], _CTX["lateral_sigma"])
    return hits, len(hits)


def _render_one(task):
    scenario_id, x, y, yaw, seed_seq = task
    rng = np.random.default_rng(seed_seq)
    n_rejected = 0

    if x is None:
        # Sampling mode (no --poses-from): draw a pose, render it, and
        # re-draw if the scan is too sparse (see min_points, module CLI help).
        # Real scans span 53674-57499 points; a pose whose scan falls short
        # is discarded and a fresh pose is drawn in its place.
        grid, min_points = _CTX["pose_grid"], _CTX["min_points"]
        best = None
        attempts = 0
        for attempts in range(1, MAX_POSE_RETRIES + 1):
            xs, ys, yaws = sample_poses_from_grid(grid, 1, rng)
            xx, yy, yy_yaw = float(xs[0]), float(ys[0]), float(yaws[0])
            hits, n_pts = _render_at(xx, yy, yy_yaw, rng)
            if best is None or n_pts > best[0]:
                best = (n_pts, xx, yy, yy_yaw, hits)
            if n_pts >= min_points:
                break
        else:
            print(f"WARNING: scenario {scenario_id}: {MAX_POSE_RETRIES} pose draws all scored "
                  f"below --min-points={min_points}; keeping the best of them "
                  f"({best[0]} points)", flush=True)
        n_rejected = attempts - 1
        n_pts, x, y, yaw, hits = best
    else:
        hits, n_pts = _render_at(x, y, yaw, rng)

    write_scenario(_CTX["out_dir"], scenario_id, hits, _CTX["calib_src"])

    if n_pts:
        frac = float(np.mean(np.linalg.norm(hits, axis=1) < FRAC_R_THRESH_M))
    else:
        frac = 0.0
    return scenario_id, x, y, yaw, n_pts, frac, n_rejected


# --------------------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser(
        description="Render synthetic lidar scans from the prior map into "
                     "scenario directories that mirror the real dataset layout.")
    ap.add_argument("--map", required=True, help="prior map .pcd")
    ap.add_argument("--out", required=True, help="scenario directories go here (e.g. synth/A)")
    ap.add_argument("--gt-out", required=True, help="ground-truth file to write (e.g. synth/gt/A.txt)")
    ap.add_argument("--poses-from", default=None,
                     help="render at the poses in an existing GT file instead of sampling; "
                          "reuses that file's scenario ids so results line up 1:1 with it")
    ap.add_argument("--n", type=int, default=N_POSES_DEFAULT,
                     help=f"poses to sample (default {N_POSES_DEFAULT}); ignored if --poses-from is given")
    ap.add_argument("--seed", type=int, default=SEED_DEFAULT, help=f"default {SEED_DEFAULT}")
    ap.add_argument("--k-max", type=int, default=K_MAX_DEFAULT,
                     help=f"max azimuth-splat width, forced odd (default {K_MAX_DEFAULT})")
    ap.add_argument("--lateral-sigma", type=float, default=LATERAL_SIGMA_DEFAULT,
                     help="stddev (m) of the fixed-sigma lateral displacement applied to each "
                          f"return, perpendicular to its ray (default {LATERAL_SIGMA_DEFAULT}); "
                          "0.0 reproduces the pre-jitter behaviour")
    ap.add_argument("--min-points", type=int, default=MIN_POINTS_DEFAULT,
                     help="reject and re-sample a pose whose rendered scan has fewer than this "
                          f"many points (default {MIN_POINTS_DEFAULT}); ignored if --poses-from "
                          "is given")
    ap.add_argument("--workers", type=int, default=WORKERS_DEFAULT,
                     help=f"parallel pose workers, 1 = sequential in-process (default {WORKERS_DEFAULT})")
    args = ap.parse_args()

    if not os.path.exists(CALIB_SRC):
        raise SystemExit(f"reference calib.json not found at {CALIB_SRC}")

    master_seq = np.random.SeedSequence(args.seed)
    pose_seq, scan_seq = master_seq.spawn(2)

    pose_grid = None
    if args.poses_from:
        tasks_pose = load_poses_from(args.poses_from)
        print(f"loaded {len(tasks_pose)} poses from {args.poses_from}")
    else:
        map_points = load_map(args.map)
        pose_grid = build_pose_grid(map_points)
        # (x, y, yaw) are drawn per-task inside the worker (see _render_one),
        # not here, so a too-sparse scan can be discarded and re-drawn
        # in-process without a round trip through the main process.
        tasks_pose = [(f"{i:06d}", None, None, None) for i in range(args.n)]
        print(f"sampling {len(tasks_pose)} poses (seed {args.seed}), "
              f"rejecting scans under --min-points={args.min_points}")

    n = len(tasks_pose)
    if n == 0:
        raise SystemExit("no poses to render")
    scan_child_seqs = scan_seq.spawn(n)          # independent noise stream per pose
    tasks = [(sid, x, y, yaw, child)
             for (sid, x, y, yaw), child in zip(tasks_pose, scan_child_seqs)]

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.gt_out)), exist_ok=True)

    workers = max(1, min(args.workers, n))
    init_args = (args.map, args.out, args.k_max, CALIB_SRC, args.lateral_sigma,
                 pose_grid, args.min_points)

    print(f"rendering {n} scenarios into {args.out} "
          f"(k_max={args.k_max}, lateral_sigma={args.lateral_sigma}, "
          f"min_points={args.min_points}, {workers} workers)")
    t0 = time.time()
    if workers == 1:
        _init_worker(*init_args)
        results = [_render_one(t) for t in tasks]
    else:
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(workers, initializer=_init_worker, initargs=init_args) as pool:
            results = pool.map(_render_one, tasks)
    elapsed = time.time() - t0

    fracs, pts_counts, total_rejected = [], [], 0
    with open(args.gt_out, "w") as f:
        for sid, x, y, yaw, n_pts, frac, n_rejected in results:
            print(f"{sid}  x={x:9.3f}  y={y:9.3f}  yaw={math.degrees(yaw):8.2f}deg  "
                  f"pts={n_pts:6d}  frac(r<{FRAC_R_THRESH_M:g}m)={frac:.4f}"
                  + (f"  rejected={n_rejected}" if n_rejected else ""))
            f.write(pose_to_gt_line(sid, x, y, yaw) + "\n")
            fracs.append(frac)
            pts_counts.append(n_pts)
            total_rejected += n_rejected

    print(f"\nwrote {n} scenarios to {args.out}, gt to {args.gt_out}")
    print(f"mean frac(r<{FRAC_R_THRESH_M:g}m) = {sum(fracs) / n:.4f}   "
          f"mean points = {sum(pts_counts) / n:.1f}   "
          f"{elapsed:.1f}s total, {elapsed / n:.2f}s/pose ({workers} workers)")
    if pose_grid is not None:
        print(f"poses rejected for being too sparse (< {args.min_points} pts): {total_rejected}")


if __name__ == "__main__":
    main()
