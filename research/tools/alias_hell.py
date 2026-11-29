#!/usr/bin/env python3
"""Build the aliasing-HELL torture set: 300 scenarios in three families of
100, all at 2-D alias-lattice poses, differing only in scan quality.

Why a dedicated set: the Great Test showed gicp_v2 resists aliasing best on
tough300 (alias-family SR 0.960 vs v3 0.920) but collapses harder than v3
under structure starvation (supa STARVED 57.99 vs 66.94). This set isolates
the aliasing regime and pushes it to the extreme, then degrades the evidence
to find where (if anywhere) the alias advantage breaks.

Poses (100, seed 7): a random dev pose plus a 2-D lattice offset built from
the periods MEASURED on the dev map (docs/EXPERIMENTS.md H26):

    x offsets  { -44.4, -22.2, -10.2, +10.2, +22.2, +44.4 }  m  (rack period
                and its half/double harmonics along the aisles)
    y offsets  { -1.3, 0.0, +1.3 }                            m  (cross-aisle
                rack spacing)

18 offsets total. Same yaw as the base pose (the FFT heading sweep finds the
same heading at the offset location -- the strongest ambiguity). Each offset
pose is validated against the eroded free grid and rejected if it lands in a
rack, outside the map, within 2 m of a real dev pose, or duplicates an
already-drawn pose. The lattice creates MULTIPLE near-equal FFT peaks per
pose (e.g. a pose at +22.2 m x has sibling peaks at +10.2, +44.4 and +1.3
wherever those cells are free) -- the blend must pick the true peak.

Families (identical poses, scan quality is the only variable):
    clean    rendered from the map with synth_raycast (defaults, same as the
             tough300 render)
    far12    far-clip 12 m -- removes the far field that breaks the rack
             symmetry, the strongest alias amplifier
    starved  far-clip 12 -> near-clip 6 -> ring-decimate 2 (the supa-hell
             STARVED recipe): thin mid-range band at half the ring count

Usage:
    .venv/bin/python tools/alias_hell.py \
        --map map/prior_map.pcd \
        --gt-from scenarios/dev/gt/A.txt \
        --out-root out/alias_hell \
        --manifest out/alias_hell/manifest.json
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
from synth_scan import (  # noqa: E402
    POSE_GRID_M,
    build_pose_grid,
    load_poses_from,
    pose_to_gt_line,
)

RAYCAST = os.path.join(REPO_ROOT, "tools", "synth_raycast.py")
DEGRADE = os.path.join(REPO_ROOT, "tools", "degrade_scan.py")
PYTHON = os.path.join(REPO_ROOT, ".venv/bin/python")

# Measured structural periods of the dev map (docs/EXPERIMENTS.md H26).
X_OFFSETS_M = (-44.4, -22.2, -10.2, 10.2, 22.2, 44.4)
Y_OFFSETS_M = (-1.3, 0.0, 1.3)
ALIAS_MIN_DEV_DIST_M = 2.0   # reject offset poses that land on a real dev pose
N_POSES = 100
SEED = 7

# family -> ordered degrade_scan.py steps (mode, params). "clean" has none.
FAMILIES = {
    "clean": [],
    "far12": [
        ("range-clip", {"max_range_m": 12.0}),
    ],
    "starved": [
        ("range-clip", {"max_range_m": 12.0}),
        ("range-clip-near", {"min_range_m": 6.0}),
        ("ring-decimate", {"keep_every": 2}),
    ],
}


def git_head():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"],
                                       cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def sample_lattice_poses(grid, base_poses, n, rng):
    """n poses at 2-D lattice offsets of random base poses, same yaw.

    Rejects offset cells that are occupied/off-grid, within
    ALIAS_MIN_DEV_DIST_M of a real dev pose, or already drawn.
    """
    vi, vj = grid["vi"], grid["vj"]
    x_min, y_min = grid["x_min"], grid["y_min"]
    free = set(zip(vi.tolist(), vj.tolist()))
    base_xy = np.array([(p[1], p[2]) for p in base_poses])
    out, seen = [], set()
    attempts = 0
    while len(out) < n and attempts < n * 300:
        attempts += 1
        _, bx, by, byaw = base_poses[rng.integers(0, len(base_poses))]
        dx = X_OFFSETS_M[rng.integers(0, len(X_OFFSETS_M))]
        dy = Y_OFFSETS_M[rng.integers(0, len(Y_OFFSETS_M))]
        nx, ny = bx + dx, by + dy
        ci = int((nx - x_min) / POSE_GRID_M)
        cj = int((ny - y_min) / POSE_GRID_M)
        if (ci, cj) not in free:
            continue
        if np.min(np.hypot(base_xy[:, 0] - nx, base_xy[:, 1] - ny)) < ALIAS_MIN_DEV_DIST_M:
            continue
        key = (int(round(nx / POSE_GRID_M)), int(round(ny / POSE_GRID_M)))
        if key in seen:
            continue
        seen.add(key)
        out.append((nx, ny, byaw))
    if len(out) < n:
        raise SystemExit(f"lattice sampling: only {len(out)}/{n} offset poses valid; "
                         "check the map bounds / rack periods")
    return out


def run(cmd, cwd=REPO_ROOT):
    print(f"    $ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", default="map/prior_map.pcd")
    ap.add_argument("--gt-from", default="scenarios/dev/gt/A.txt")
    ap.add_argument("--out-root", default="out/alias_hell")
    ap.add_argument("--manifest", default="out/alias_hell/manifest.json")
    ap.add_argument("--n", type=int, default=N_POSES)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--skip-render", action="store_true",
                    help="skip the raycast render (reuse existing clean tree)")
    args = ap.parse_args()

    map_path = args.map if os.path.isabs(args.map) else os.path.join(REPO_ROOT, args.map)
    gt_from = args.gt_from if os.path.isabs(args.gt_from) else os.path.join(REPO_ROOT, args.gt_from)
    out_root = args.out_root if os.path.isabs(args.out_root) else os.path.join(REPO_ROOT, args.out_root)
    manifest_path = args.manifest if os.path.isabs(args.manifest) else os.path.join(REPO_ROOT, args.manifest)

    # 1. sample the lattice poses and write the GT
    import open3d as o3d
    pc = o3d.io.read_point_cloud(map_path)
    pts = np.asarray(pc.points, dtype=np.float64)
    grid = build_pose_grid(pts)
    base = load_poses_from(gt_from)
    rng = np.random.default_rng(args.seed)
    poses = sample_lattice_poses(grid, base, args.n, rng)

    gt_dir = os.path.join(out_root, "gt")
    os.makedirs(gt_dir, exist_ok=True)
    gt_path = os.path.join(gt_dir, "A.txt")
    with open(gt_path, "w") as f:
        for i, (x, y, yaw) in enumerate(poses):
            f.write(pose_to_gt_line(f"{i:06d}", x, y, yaw) + "\n")
    print(f"[poses] wrote {len(poses)} lattice-alias poses to {gt_path}", flush=True)

    # 2. render the clean tree
    clean_tree = os.path.join(out_root, "A")
    if not args.skip_render:
        if os.path.isdir(clean_tree):
            shutil.rmtree(clean_tree)
        run([PYTHON, RAYCAST, "--map", map_path, "--poses-from", gt_path,
             "--sensor", "dev", "--out", clean_tree, "--gt-out", gt_path])
    else:
        print(f"[render] skipped (--skip-render); using {clean_tree}", flush=True)

    # 3. degrade chains
    work_root = tempfile.mkdtemp(prefix="alias_hell_", dir="/tmp/opencode")
    manifest = {
        "generator": "tools/alias_hell.py",
        "git_head": git_head(),
        "map": os.path.relpath(map_path, REPO_ROOT),
        "gt_from": os.path.relpath(gt_from, REPO_ROOT),
        "gt": os.path.relpath(gt_path, REPO_ROOT),
        "n_poses": len(poses),
        "seed": args.seed,
        "x_offsets_m": list(X_OFFSETS_M),
        "y_offsets_m": list(Y_OFFSETS_M),
        "families": {},
    }
    for fam, steps in FAMILIES.items():
        if fam == "clean":
            fam_tree = clean_tree
        else:
            fam_tree = os.path.join(out_root, f"A_{fam}")
            if os.path.isdir(fam_tree):
                shutil.rmtree(fam_tree)
            cur = clean_tree
            for i, (mode, params) in enumerate(steps):
                last = (i == len(steps) - 1)
                nxt = fam_tree if last else os.path.join(work_root, f"{fam}_pass{i}")
                if os.path.isdir(nxt):
                    shutil.rmtree(nxt)
                cmd = [PYTHON, DEGRADE, "--input", cur, "--output", nxt,
                       "--mode", mode]
                for k, v in params.items():
                    cmd += [f"--{k.replace('_', '-')}", str(v)]
                run(cmd)
                cur = nxt
        n = len([d for d in os.listdir(fam_tree)
                 if os.path.isdir(os.path.join(fam_tree, d))])
        manifest["families"][fam] = {
            "out": os.path.relpath(fam_tree, REPO_ROOT),
            "n_scenarios": n,
            "steps": [{"mode": m, "params": p} for m, p in steps],
        }
        print(f"[{fam}] wrote {n} scenarios to {fam_tree}", flush=True)

    os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"manifest -> {manifest_path}", flush=True)
    shutil.rmtree(work_root, ignore_errors=True)


if __name__ == "__main__":
    main()