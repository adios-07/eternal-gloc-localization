#!/usr/bin/env python3
"""Sample poses for the v2 ray-casting renderer (tools/synth_raycast.py) and
write them as a GT file. The v2 renderer requires --poses-from (it does not
sample poses itself -- see its docstring); pose sampling lives here.

Draws two halves of a --count total:
  * "fresh": uniform (x, y, yaw) over the eroded free cells of the prior map
    (synth_scan.build_pose_grid -- rack-band occupancy, robot-footprint
    erosion, 0.25 m grid), ids 000000..   -- unseen poses, the "would this
    still work if the eval set were regenerated from a fresh seed" probe.
  * "jitter": small plan-view moves and yaw twists around the poses of an
    existing GT file (dev by default), ids continuing from the fresh half --
    poses near real scan locations, in their surrounding free space.

Reuses synth_scan.py's grid/sampling/GT IO so pose drawing stays in one place
(parameter-separation contract is generator-vs-localiser; both files are the
generator side). Writes one 13-token KITTI GT file that synth_raycast.py
consumes 1:1.

Usage:
    .venv/bin/python tools/synth_poses.py --map map/prior_map.pcd \\
        --count 40 --gt-from scenarios/dev/gt/A.txt \\
        --fresh-seed 1 --jitter-seed 2 \\
        --out out/synth_fresh/gt/A.txt
"""

import argparse
import os
import sys

import numpy as np
import open3d as o3d
from scipy.ndimage import uniform_filter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from synth_scan import (  # noqa: E402 -- generator-side reuse, single source of truth
    POSE_GRID_M,
    build_pose_grid,
    load_poses_from,
    pose_to_gt_line,
    sample_poses_from_grid,
)

JITTER_XY_M = 1.0            # uniform plan-view move around a base pose
JITTER_YAW_DEG = 45.0        # uniform yaw twist around a base pose

# --tough mode: three adversarial pose families, all pose-side only (the
# renderer's sensor/geometry params stay fixed). Each targets a measured
# failure family rather than adding renderer noise.
ALIAS_PERIOD_M = 22.2        # structural rack period (the measured alias family)
ALIAS_OFFSETS = [(ALIAS_PERIOD_M, 0.0), (0.0, ALIAS_PERIOD_M),
                 (ALIAS_PERIOD_M, ALIAS_PERIOD_M), (-ALIAS_PERIOD_M, 0.0),
                 (0.0, -ALIAS_PERIOD_M)]
ALIAS_MIN_DEV_DIST_M = 2.0   # reject alias poses that land on a real dev pose (easy)
EDGE_MARGIN_M = 5.0          # "edge" = free cell within this of the map boundary
TIGHT_WINDOW_CELLS = 5       # free-neighbour counting window (5x5 cells)
TIGHT_FRACTION = 0.15        # keep the 15% most-constrained free cells


def sample_alias_poses(grid, base_poses, n, rng):
    """n poses at the structural alias offsets of random base poses: base +
    k*22.2 m in x/y, same yaw. At exactly one rack period the local geometry
    repeats, so a scan at the offset pose is the strongest adversarial case
    the map offers (the family that defeated bl_bbs/v2 on synthetic sets).
    Candidates are validated against the eroded free grid and re-drawn if the
    offset cell is occupied or outside the map.
    """
    vi, vj = grid["vi"], grid["vj"]
    x_min, y_min = grid["x_min"], grid["y_min"]
    free = set(zip(vi.tolist(), vj.tolist()))
    base_xy = np.array([(p[1], p[2]) for p in base_poses])
    out = []
    attempts = 0
    while len(out) < n and attempts < n * 100:
        attempts += 1
        _, bx, by, byaw = base_poses[rng.integers(0, len(base_poses))]
        dx, dy = ALIAS_OFFSETS[rng.integers(0, len(ALIAS_OFFSETS))]
        nx, ny = bx + dx, by + dy
        ci = int((nx - x_min) / POSE_GRID_M)
        cj = int((ny - y_min) / POSE_GRID_M)
        if (ci, cj) not in free:
            continue
        # reject near-duplicates of a real dev pose: those are easy, not adversarial
        if np.min(np.hypot(base_xy[:, 0] - nx, base_xy[:, 1] - ny)) < ALIAS_MIN_DEV_DIST_M:
            continue
        out.append((nx, ny, byaw))
    if len(out) < n:
        raise SystemExit(f"alias sampling: only {len(out)}/{n} offset poses valid; "
                         "check the map bounds / rack period")
    return out


def sample_edge_poses(grid, n, rng):
    """n poses in free cells within EDGE_MARGIN_M of the map boundary. A scan
    there sees structure mostly on one side (the map does not extend past the
    edge), the natural one-sided-view / far-clip family.
    """
    vi, vj = grid["vi"], grid["vj"]
    x_min, y_min = grid["x_min"], grid["y_min"]
    x_max = x_min + (int(vi.max()) + 1) * POSE_GRID_M
    y_max = y_min + (int(vj.max()) + 1) * POSE_GRID_M
    ex = x_min + vi * POSE_GRID_M
    ey = y_min + vj * POSE_GRID_M
    near = (((ex - x_min) < EDGE_MARGIN_M) | ((x_max - ex) < EDGE_MARGIN_M) |
            ((ey - y_min) < EDGE_MARGIN_M) | ((y_max - ey) < EDGE_MARGIN_M))
    ei, ej = vi[near], vj[near]
    if len(ei) == 0:
        raise SystemExit("edge sampling: no free cells within the boundary margin")
    chosen = rng.integers(0, len(ei), size=n)
    xs = x_min + ei[chosen] * POSE_GRID_M + rng.uniform(0.0, POSE_GRID_M, n)
    ys = y_min + ej[chosen] * POSE_GRID_M + rng.uniform(0.0, POSE_GRID_M, n)
    yaws = rng.uniform(-np.pi, np.pi, n)
    return xs, ys, yaws


def sample_tight_poses(grid, n, rng):
    """n poses in the most-constrained free cells (fewest free neighbours in a
    TIGHT_WINDOW_CELLS window): narrow aisles where racks crowd both sides and
    the scan sees mostly near-field structure -- the occlusion family.
    """
    vi, vj = grid["vi"], grid["vj"]
    x_min, y_min = grid["x_min"], grid["y_min"]
    nx = int(vi.max()) + 1
    ny = int(vj.max()) + 1
    free_cells = np.zeros((nx, ny), dtype=bool)
    free_cells[vi, vj] = True
    density = uniform_filter(free_cells.astype(np.float64),
                             size=TIGHT_WINDOW_CELLS, mode="constant")
    dens = density[vi, vj]
    thr = np.quantile(dens, TIGHT_FRACTION)
    sel = np.nonzero(dens <= thr)[0]
    if len(sel) == 0:
        raise SystemExit("tight sampling: no constrained free cells found")
    chosen = rng.integers(0, len(sel), size=n)
    si, sj = vi[sel[chosen]], vj[sel[chosen]]
    xs = x_min + si * POSE_GRID_M + rng.uniform(0.0, POSE_GRID_M, n)
    ys = y_min + sj * POSE_GRID_M + rng.uniform(0.0, POSE_GRID_M, n)
    yaws = rng.uniform(-np.pi, np.pi, n)
    return xs, ys, yaws


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", required=True, help="prior map .pcd (free-space grid source)")
    ap.add_argument("--out", required=True, help="GT file to write")
    ap.add_argument("--count", type=int, default=40, help="total poses (default 40)")
    ap.add_argument("--n-fresh", type=int, default=None,
                    help="fresh poses (default count//2); remainder is jitter")
    ap.add_argument("--n-jitter", type=int, default=None,
                    help="jitter poses (default count - n_fresh)")
    ap.add_argument("--gt-from", default="scenarios/dev/gt/A.txt",
                    help="GT file whose poses are jittered (default dev A)")
    ap.add_argument("--fresh-seed", type=int, default=1)
    ap.add_argument("--jitter-seed", type=int, default=2)
    ap.add_argument("--tough", action="store_true",
                    help="adversarial pose families instead of fresh/jitter: "
                         "alias-offset + edge + tight-space (see module docstring)")
    ap.add_argument("--n-alias", type=int, default=None,
                    help="--tough alias-offset poses (default count//3)")
    ap.add_argument("--n-edge", type=int, default=None,
                    help="--tough edge poses (default count//3)")
    ap.add_argument("--n-tight", type=int, default=None,
                    help="--tough tight-space poses (default count - n_alias - n_edge)")
    ap.add_argument("--tough-seed", type=int, default=3)
    args = ap.parse_args()

    if args.tough:
        n_alias = args.n_alias if args.n_alias is not None else args.count // 3
        n_edge = args.n_edge if args.n_edge is not None else args.count // 3
        n_tight = args.n_tight if args.n_tight is not None else args.count - n_alias - n_edge
        if min(n_alias, n_edge, n_tight) < 0 or n_alias + n_edge + n_tight != args.count:
            raise SystemExit(f"--tough split {n_alias}+{n_edge}+{n_tight} != --count {args.count}")

        pc = o3d.io.read_point_cloud(args.map)
        pts = np.asarray(pc.points, dtype=np.float64)
        grid = build_pose_grid(pts)
        base = load_poses_from(args.gt_from)
        rng = np.random.default_rng(args.tough_seed)

        lines = []
        alias = sample_alias_poses(grid, base, n_alias, rng)
        for i, (x, y, yaw) in enumerate(alias):
            lines.append((f"{i:06d}", float(x), float(y), float(yaw)))
        print(f"alias: {n_alias} poses at +-{ALIAS_PERIOD_M:g} m offsets of "
              f"{os.path.basename(args.gt_from)} (seed {args.tough_seed})")

        ex, ey, eyaw = sample_edge_poses(grid, n_edge, rng)
        for i, (x, y, yaw) in enumerate(zip(ex, ey, eyaw)):
            lines.append((f"{n_alias + i:06d}", float(x), float(y), float(yaw)))
        print(f"edge: {n_edge} poses within {EDGE_MARGIN_M:g} m of the map boundary")

        tx, ty, tyaw = sample_tight_poses(grid, n_tight, rng)
        for i, (x, y, yaw) in enumerate(zip(tx, ty, tyaw)):
            lines.append((f"{n_alias + n_edge + i:06d}", float(x), float(y), float(yaw)))
        print(f"tight: {n_tight} poses in the {TIGHT_FRACTION:.0%} most-constrained free cells")

        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w") as f:
            for sid, x, y, yaw in lines:
                f.write(pose_to_gt_line(sid, x, y, yaw) + "\n")
        print(f"wrote {len(lines)} poses to {args.out}")
        return

    n_fresh = args.n_fresh if args.n_fresh is not None else args.count // 2
    n_jitter = args.n_jitter if args.n_jitter is not None else args.count - n_fresh
    if n_fresh < 0 or n_jitter < 0:
        raise SystemExit("--n-fresh/--n-jitter must be >= 0")
    if n_fresh + n_jitter != args.count:
        raise SystemExit(f"n_fresh + n_jitter ({n_fresh}+{n_jitter}) != --count {args.count}")

    lines = []
    if n_fresh:
        pc = o3d.io.read_point_cloud(args.map)
        pts = np.asarray(pc.points, dtype=np.float64)
        grid = build_pose_grid(pts)
        rng = np.random.default_rng(args.fresh_seed)
        xs, ys, yaws = sample_poses_from_grid(grid, n_fresh, rng)
        for i, (x, y, yaw) in enumerate(zip(xs, ys, yaws)):
            lines.append((f"{i:06d}", float(x), float(y), float(yaw)))
        print(f"fresh: {n_fresh} poses from free-space grid (seed {args.fresh_seed})")

    if n_jitter:
        base = load_poses_from(args.gt_from)
        if len(base) < n_jitter:
            raise SystemExit(f"--gt-from has {len(base)} poses, need {n_jitter} to jitter")
        rng = np.random.default_rng(args.jitter_seed)
        twist = np.radians(JITTER_YAW_DEG)
        rows = []
        for (sid, x, y, yaw) in base[:n_jitter]:
            nx = x + rng.uniform(-JITTER_XY_M, JITTER_XY_M)
            ny = y + rng.uniform(-JITTER_XY_M, JITTER_XY_M)
            nyaw = yaw + rng.uniform(-twist, twist)
            rows.append((nx, ny, nyaw))
        for i, (x, y, yaw) in enumerate(rows):
            lines.append((f"{n_fresh + i:06d}", x, y, yaw))
        print(f"jitter: {n_jitter} poses around {os.path.basename(args.gt_from)} "
              f"(seed {args.jitter_seed}, xy ~ U(-{JITTER_XY_M:g},{JITTER_XY_M:g}) m, "
              f"yaw ~ U(-{JITTER_YAW_DEG:g},{JITTER_YAW_DEG:g}) deg)")

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        for sid, x, y, yaw in lines:
            f.write(pose_to_gt_line(sid, x, y, yaw) + "\n")
    print(f"wrote {len(lines)} poses to {args.out}")


if __name__ == "__main__":
    main()