#!/usr/bin/env python3
"""Build GT-exact map/scan variants for testing map-agnosticism, per
docs/MAP_AGNOSTIC.md section 6 ("How to validate map-agnosticism without a
second real map"). We cannot get a second real building, so instead we break
every hardcoded frame/rig assumption on purpose while keeping ground truth
exact, by applying a known rigid transform (and/or tiling, and/or a rig
height change) to the map and propagating the same transform analytically to
the ground truth.

Output layout under out/variants/<name>/ mirrors scenarios/dev exactly:
    out/variants/<name>/map.pcd
    out/variants/<name>/A/<id>/lidar.pcd   (+ calib.json, meta.json)
    out/variants/<name>/A/<id>/camera.png            (symlink to the original)
    out/variants/<name>/A/<id>/camera_info.json      (symlink to the original)
    out/variants/<name>/gt/A.txt

Transforms:
  --rotate-deg D --translate tx,ty,tz
    Build T_v = [Rz(D) | t] (rotation about the map's own origin -- no need
    to recentre first). Map points: p' = R @ p + t (normals dropped, points
    only). Ground truth: T_gt' = T_v @ T_gt (4x4 composition, written back
    as the row-major 3x4 the GT/submission format uses). Scans are
    untouched -- lidar.pcd is symlinked, not copied, to save disk.

  --tile RxC
    Tile the (possibly transformed) map R times along x and C times along y,
    with spacing equal to the transformed map's own x/y extent, so copies
    abut with no gap. Ground truth stays at tile (0, 0) -- i.e. unchanged by
    tiling, since that is exactly the transformed (untiled) position. Point
    count multiplies by R*C; refuses (prints the estimated size and exits
    nonzero without writing anything) if the resulting map.pcd would exceed
    1 GB as xyz float32.

  --rig-dz DZ
    Simulate a lidar mounted DZ metres higher (or lower, if negative -- the
    name mirrors "raise the rig") than the dev rig's nominal 1.0 m, by
    writing new lidar.pcd files with z += DZ. Ground truth is untouched in
    x, y and rotation, but tz changes to stay physically consistent: the
    scorer's translation error is full 3-D (eval/metrics.py), so a fixed
    tz would silently make this variant's answer wrong by construction.
    Work it through from the sensor's point of view: the floor return that
    used to appear at scan z = -1.0 (a rig 1.0 m above the floor) now
    appears at scan z = -1.0 + DZ. A pipeline that estimates its own height
    by measuring the floor return (docs/MAP_AGNOSTIC.md 3.1) will correctly
    recover sensor_height = 1.0 - DZ from the shifted scan -- so the correct
    GT for this variant is tz' = tz - DZ (1.3 m for DZ = -0.3). We write
    that. The entire point of this variant is that a pipeline hardcoding
    SENSOR_HEIGHT_M = 1.0 (docs/MAP_AGNOSTIC.md item 1) will then be wrong
    in z by exactly |DZ|, while a pipeline that measures its own height is
    unaffected.

  --rig-T rx,ry,rz,tx,ty,tz  (degrees, metres)
    A rig whose base frame is NOT the lidar frame: calib.json gets
    T_base_lidar = T (Rz(rz) Ry(ry) Rx(rx), t) and every scan is rewritten in
    that lidar frame, scan_lidar = T^-1 . scan_base. Ground truth (the base
    pose) is unchanged. A pipeline that ignores calib.json returns the lidar
    pose and is wrong by exactly T; one that applies T_base_lidar
    (gloc_pipeline_v3 / gicp_v2 --rig-calib) is unaffected.

  --roll-deg R
    A tilted rig: the base frame is rolled by R about its x axis relative to
    gravity. Scans become scan_base = Rx(R)^-1 . scan_level, calib.json's
    gravity_in_base becomes Rx(R)^-1 . (0,0,-9.81), and the GT base pose is
    T_gt . Rx(R) (the base frame itself is tilted). A planar search without
    --gravity-align sees a tilted world.

  --room CX,CY,SIZE
    A small room: the map is cropped to the SIZE x SIZE m box centred on
    (CX, CY) in the original map frame, only scenarios whose GT lies at least
    1 m inside the box are kept, and their scans are cropped to the returns
    that fall inside the box (walls block what a real room would block).
    'auto' picks the 20 m box holding the most scenarios.

  --range-bias B
    Every return moved B metres along its own ray (a sensor that reads long
    for B > 0). Ground truth unchanged. The fixed 0.1 m ICP window starves on
    this; --match-from-residual is the pipeline-side answer.

  All are combinable. Order per scan: range-bias, rig-dz, then roll, then rig-T; the
  room crop happens first; T_v last. When combined, rig-dz is applied to the scans
  and to GT tz in the ORIGINAL frame first (it is a property of the rig,
  independent of where the map sits), and T_v is then applied to that
  already-height-adjusted GT pose, exactly as it is applied to the
  unadjusted case. Tiling never moves GT (see above), regardless of what
  else is combined with it.

Usage:
    .venv/bin/python tools/make_variant_map.py \\
        --scenarios scenarios/dev/A --gt scenarios/dev/gt/A.txt \\
        --map map/prior_map.pcd --name rot90 \\
        --rotate-deg 90 --translate 300,200,0.7

    .venv/bin/python tools/make_variant_map.py \\
        --scenarios scenarios/dev/A --gt scenarios/dev/gt/A.txt \\
        --map map/prior_map.pcd --name rig --rig-dz -0.3

    .venv/bin/python tools/make_variant_map.py ... --dry-run   # preview only

This tool never runs a localisation pipeline; it only builds inputs.
"""

import argparse
import os
import shutil
import sys

import json
import numpy as np
import open3d as o3d

MAX_MAP_BYTES = 1 << 30  # 1 GB cap on the written map.pcd (xyz float32)
BYTES_PER_POINT = 12  # 3 x float32


# --------------------------------------------------------------------------
# GT file I/O -- same 3x4 row-major KITTI-style format as scenarios/dev/gt/A.txt
# --------------------------------------------------------------------------

def load_gt(path):
    """Return an ordered list of (scenario_id, 3x4 float64 ndarray)."""
    out = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) < 13:
                continue
            arr = np.array([float(x) for x in parts[1:13]], dtype=np.float64).reshape(3, 4)
            out.append((parts[0], arr))
    return out


def write_gt(path, entries):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        for scenario_id, arr in entries:
            values = " ".join("%.9e" % v for v in arr.ravel())
            f.write(f"{scenario_id} {values}\n")


def mat4_from_3x4(arr):
    T = np.eye(4)
    T[:3, :] = arr
    return T


# --------------------------------------------------------------------------
# Transform construction
# --------------------------------------------------------------------------

def build_transform(rotate_deg: float, translate):
    """T_v = [Rz(rotate_deg) | translate], rotation about the map's own
    origin (no recentring needed)."""
    yaw = np.radians(rotate_deg)
    c, s = np.cos(yaw), np.sin(yaw)
    T = np.eye(4)
    T[0, 0], T[0, 1] = c, -s
    T[1, 0], T[1, 1] = s, c
    T[:3, 3] = translate
    return T


def parse_translate(s):
    if s is None:
        return np.zeros(3)
    parts = [float(x) for x in s.split(",")]
    if len(parts) != 3:
        raise ValueError(f"--translate expects tx,ty,tz, got: {s!r}")
    return np.array(parts, dtype=np.float64)


def parse_tile(s):
    if s is None:
        return None
    r, c = s.lower().split("x")
    return int(r), int(c)


# --------------------------------------------------------------------------
# Map transform + tiling
# --------------------------------------------------------------------------

def load_map_xyz(path):
    pcd = o3d.io.read_point_cloud(path)
    return np.asarray(pcd.points, dtype=np.float64)


def transform_points(points, T):
    return (T[:3, :3] @ points.T).T + T[:3, 3]


def tile_points(points, rows, cols):
    """Tile `points` rows times along x and cols times along y, spacing
    equal to the point set's own x/y extent, so copies abut with no gap.
    Tile (0, 0) is the untouched input -- this is what keeps GT valid."""
    x_min, x_max = points[:, 0].min(), points[:, 0].max()
    y_min, y_max = points[:, 1].min(), points[:, 1].max()
    length, width = x_max - x_min, y_max - y_min
    chunks = []
    for i in range(rows):
        for j in range(cols):
            if i == 0 and j == 0:
                chunks.append(points)
            else:
                offset = np.array([i * length, j * width, 0.0])
                chunks.append(points + offset)
    return np.concatenate(chunks, axis=0)


def write_map_pcd(path, points):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(points)
    o3d.io.write_point_cloud(path, pcd, write_ascii=False)


# --------------------------------------------------------------------------
# Scan handling
# --------------------------------------------------------------------------

def rot_xyz(rx_deg, ry_deg, rz_deg):
    rx, ry, rz = np.radians([rx_deg, ry_deg, rz_deg])
    cx, sx, cy, sy, cz, sz = np.cos(rx), np.sin(rx), np.cos(ry), np.sin(ry), np.cos(rz), np.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def parse_rig_T(s):
    if s is None:
        return None
    v = [float(x) for x in s.split(",")]
    if len(v) != 6:
        raise SystemExit("--rig-T needs rx,ry,rz,tx,ty,tz")
    T = np.eye(4)
    T[:3, :3] = rot_xyz(*v[:3])
    T[:3, 3] = v[3:]
    return T


def parse_room(s, gt_entries):
    """(cx, cy, size) in the original map frame; 'auto' = the 20 m box with
    the most scenarios inside (grid search over GT positions)."""
    if s is None:
        return None
    if s != "auto":
        cx, cy, size = [float(x) for x in s.split(",")]
        return cx, cy, size
    size = 20.0
    xy = np.array([[a[0, 3], a[1, 3]] for _, a in gt_entries])
    best = None
    for cx, cy in xy:
        inside = np.sum((np.abs(xy[:, 0] - cx) < size / 2 - 1.0) & (np.abs(xy[:, 1] - cy) < size / 2 - 1.0))
        if best is None or inside > best[0]:
            best = (inside, cx, cy)
    return float(best[1]), float(best[2]), size


def write_scan(dst_path, pts):
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(pts.astype(np.float64))
    o3d.io.write_point_cloud(dst_path, pcd, write_ascii=False)


def write_shifted_scan(src_path, dst_path, dz):
    pcd = o3d.io.read_point_cloud(src_path)
    pts = np.asarray(pcd.points, dtype=np.float64)
    pts[:, 2] += dz
    out = o3d.geometry.PointCloud()
    out.points = o3d.utility.Vector3dVector(pts)
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    o3d.io.write_point_cloud(dst_path, out, write_ascii=False)


def force_symlink(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.lexists(dst):
        os.remove(dst)
    os.symlink(os.path.abspath(src), dst)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenarios", required=True, help="scenarios/dev/A-style directory")
    ap.add_argument("--gt", required=True, help="ground-truth file, e.g. scenarios/dev/gt/A.txt")
    ap.add_argument("--map", required=True, help="prior map .pcd")
    ap.add_argument("--name", required=True, help="variant name; output goes to out/variants/<name>/")
    ap.add_argument("--rotate-deg", type=float, default=0.0)
    ap.add_argument("--translate", default=None, help="tx,ty,tz")
    ap.add_argument("--tile", default=None, help="RxC, e.g. 2x2")
    ap.add_argument("--rig-dz", type=float, default=None, dest="rig_dz")
    ap.add_argument("--rig-T", default=None, dest="rig_T", help="rx,ry,rz (deg),tx,ty,tz (m): non-identity T_base_lidar")
    ap.add_argument("--roll-deg", type=float, default=None, help="tilt the base frame about x by this roll")
    ap.add_argument("--room", default=None, help="CX,CY,SIZE in the original map frame, or 'auto'")
    ap.add_argument("--range-bias", type=float, default=None,
                    help="add this many metres to every return's range (a sensor that reads long/short); "
                         "GT unchanged. Tests --match-from-residual")
    ap.add_argument("--out-root", default="out/variants", help="parent directory for the variant")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    translate = parse_translate(args.translate)
    tile = parse_tile(args.tile)
    T_v = build_transform(args.rotate_deg, translate)
    out_dir = os.path.join(args.out_root, args.name)
    T_rig = parse_rig_T(args.rig_T)
    R_roll = None
    if args.roll_deg is not None:
        R_roll = np.eye(4)
        R_roll[:3, :3] = rot_xyz(args.roll_deg, 0.0, 0.0)

    print(f"[make_variant_map] name={args.name}  out_dir={out_dir}")
    print(f"[make_variant_map] rotate_deg={args.rotate_deg}  translate={translate.tolist()}  "
          f"tile={tile}  rig_dz={args.rig_dz}")
    print("[make_variant_map] T_v =")
    for row in T_v:
        print("  " + " ".join(f"{v:10.4f}" for v in row))

    gt_entries = load_gt(args.gt)
    print(f"[make_variant_map] {len(gt_entries)} GT entries loaded from {args.gt}")
    room = parse_room(args.room, gt_entries)
    if room is not None:
        cx, cy, size = room
        half = size / 2
        keep = [(sid, a) for sid, a in gt_entries
                if abs(a[0, 3] - cx) < half - 1.0 and abs(a[1, 3] - cy) < half - 1.0]
        print(f"[make_variant_map] room {size:.0f} m box at ({cx:.1f}, {cy:.1f}): "
              f"{len(keep)} of {len(gt_entries)} scenarios inside")
        gt_entries = keep
    if T_rig is not None:
        print("[make_variant_map] T_base_lidar (rig-T) =")
        for row in T_rig:
            print("  " + " ".join(f"{v:10.4f}" for v in row))
    if R_roll is not None:
        print(f"[make_variant_map] roll {args.roll_deg} deg: gravity_in_base = "
              f"{(R_roll[:3, :3].T @ np.array([0, 0, -9.81])).round(4).tolist()}")

    # ---- map: size estimate, refuse if too large ----
    n_map_points = len(load_map_xyz(args.map)) if os.path.exists(args.map) else 0
    rows, cols = tile if tile else (1, 1)
    n_tiled_points = n_map_points * rows * cols
    est_bytes = n_tiled_points * BYTES_PER_POINT
    print(f"[make_variant_map] map points: {n_map_points} -> tiled ({rows}x{cols}): "
          f"{n_tiled_points}  (~{est_bytes / 1e6:.1f} MB as xyz float32)")
    refused = est_bytes > MAX_MAP_BYTES
    if refused:
        print(f"[make_variant_map] REFUSED: estimated map.pcd size {est_bytes/1e9:.2f} GB "
              f"exceeds the 1 GB cap")
        if not args.dry_run:
            sys.exit(1)

    # ---- GT: rig-dz tz adjustment (in the original frame), then T_v ----
    new_gt_entries = []
    gt_orig = {}
    for scenario_id, arr in gt_entries:
        T_gt = mat4_from_3x4(arr)
        gt_orig[scenario_id] = T_gt.copy()
        if args.rig_dz is not None:
            T_gt[2, 3] -= args.rig_dz  # new sensor height = old - DZ (see docstring)
        if R_roll is not None:
            T_gt = T_gt @ R_roll        # the base frame is tilted (see docstring)
        T_gt_new = T_v @ T_gt
        new_gt_entries.append((scenario_id, T_gt_new[:3, :]))

    scenario_ids = sorted(os.listdir(args.scenarios))
    if room is not None:
        scenario_ids = [sid for sid in scenario_ids if sid in gt_orig]
    print(f"[make_variant_map] {len(scenario_ids)} scenario directories under {args.scenarios}")

    planned_files = [os.path.join(out_dir, "map.pcd"), os.path.join(out_dir, "gt", "A.txt")]
    for sid in scenario_ids:
        d = os.path.join(out_dir, "A", sid)
        planned_files += [os.path.join(d, "lidar.pcd"), os.path.join(d, "calib.json"),
                           os.path.join(d, "meta.json"), os.path.join(d, "camera.png"),
                           os.path.join(d, "camera_info.json")]

    if args.dry_run:
        print(f"[make_variant_map] DRY RUN -- would write {len(planned_files)} files:")
        for p in planned_files[:8]:
            print(f"  {p}")
        if len(planned_files) > 8:
            print(f"  ... and {len(planned_files) - 8} more")
        print("[make_variant_map] dry run complete, nothing written")
        return

    if refused:
        return  # already exited above for a real run; guard for safety

    # ---- write map ----
    print("[make_variant_map] loading + transforming map ...")
    map_points = load_map_xyz(args.map)
    if room is not None:
        cx, cy, size = room
        m = (np.abs(map_points[:, 0] - cx) <= size / 2) & (np.abs(map_points[:, 1] - cy) <= size / 2)
        map_points = map_points[m]
        print(f"[make_variant_map] room crop keeps {len(map_points)} map points")
    map_points = transform_points(map_points, T_v)
    if tile:
        map_points = tile_points(map_points, rows, cols)
    map_out = os.path.join(out_dir, "map.pcd")
    write_map_pcd(map_out, map_points)
    map_size = os.path.getsize(map_out)
    print(f"[make_variant_map] wrote {map_out}  ({len(map_points)} points, {map_size/1e6:.1f} MB)")

    # ---- write GT ----
    gt_out = os.path.join(out_dir, "gt", "A.txt")
    write_gt(gt_out, new_gt_entries)
    print(f"[make_variant_map] wrote {gt_out}  ({len(new_gt_entries)} lines)")

    # ---- per-scenario files ----
    for sid in scenario_ids:
        src_dir = os.path.join(args.scenarios, sid)
        dst_dir = os.path.join(out_dir, "A", sid)
        os.makedirs(dst_dir, exist_ok=True)

        src_lidar = os.path.join(src_dir, "lidar.pcd")
        dst_lidar = os.path.join(dst_dir, "lidar.pcd")
        rewrite = (args.rig_dz is not None or R_roll is not None or T_rig is not None
                   or room is not None or args.range_bias is not None)
        if rewrite:
            pts = np.asarray(o3d.io.read_point_cloud(src_lidar).points)
            if room is not None:
                # keep the returns that fall inside the room, in the map frame
                Tg = gt_orig[sid]
                pm = pts @ Tg[:3, :3].T + Tg[:3, 3]
                inside = (np.abs(pm[:, 0] - room[0]) <= room[2] / 2) & (np.abs(pm[:, 1] - room[1]) <= room[2] / 2)
                pts = pts[inside]
            if args.range_bias is not None:
                rng = np.linalg.norm(pts, axis=1)
                ok = rng > 1e-6
                pts = pts.copy()
                pts[ok] *= ((rng[ok] + args.range_bias) / rng[ok])[:, None]
            if args.rig_dz is not None:
                pts = pts + np.array([0.0, 0.0, args.rig_dz])
            if R_roll is not None:
                pts = pts @ R_roll[:3, :3]             # R^-1 . p  (R orthonormal)
            if T_rig is not None:
                Ti = np.linalg.inv(T_rig)
                pts = pts @ Ti[:3, :3].T + Ti[:3, 3]
            write_scan(dst_lidar, pts.astype(np.float32))
        else:
            force_symlink(src_lidar, dst_lidar)

        with open(os.path.join(src_dir, "calib.json")) as f:
            calib = json.load(f)
        if T_rig is not None:
            calib["T_base_lidar"] = T_rig.tolist()
        if R_roll is not None:
            g = np.asarray(calib.get("gravity_in_base", [0.0, 0.0, -9.81]), dtype=np.float64)
            calib["gravity_in_base"] = (R_roll[:3, :3].T @ g).tolist()
        with open(os.path.join(dst_dir, "calib.json"), "w") as f:
            json.dump(calib, f, indent=2)
        shutil.copy2(os.path.join(src_dir, "meta.json"), os.path.join(dst_dir, "meta.json"))
        force_symlink(os.path.join(src_dir, "camera.png"), os.path.join(dst_dir, "camera.png"))
        force_symlink(os.path.join(src_dir, "camera_info.json"), os.path.join(dst_dir, "camera_info.json"))

    print(f"[make_variant_map] wrote {len(scenario_ids)} scenario directories under {out_dir}/A")
    print(f"[make_variant_map] done: {out_dir}")


if __name__ == "__main__":
    main()
