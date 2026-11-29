#!/usr/bin/env python3
"""Turn a KITTI odometry sequence into a GLoc-style benchmark: prior map + kidnapped scans + GT.

The map is accumulated from the scans of frames [0, map_end) placed at their ground-truth poses.
Query scenarios are frames >= query_start that revisit the mapped area (within --revisit-m of a
mapped frame), so every query is a second, independent pass over a place the map saw earlier;
no query scan (or any scan within --exclude-frames of it) is part of the map.

World frame = the Velodyne frame at frame 0, z up, shifted so the road is at z ~ 0 (the
Velodyne is mounted 1.73 m above the ground). Poses are T_world_velodyne, written in the
challenge's ground-truth format (<id> + 12 numbers, row-major 3x4).

    python tools/kitti_to_scenarios.py --velodyne <raw>/velodyne_points/data \
        --poses poses/07.txt --calib sequences/07/calib.txt --out kitti07 \
        --map-end 1000 --query-start 1000
"""

import argparse
import glob
import json
import os

import numpy as np
import open3d as o3d

VELO_HEIGHT_M = 1.73  # KITTI rig: Velodyne HDL-64E above the road


def load_poses(poses_path, calib_path):
    P = np.loadtxt(poses_path).reshape(-1, 3, 4)
    text = open(calib_path).read()
    Tr = np.eye(4)
    Tr[:3] = np.array(text.split("Tr:")[1].split()[:12], float).reshape(3, 4)
    T = np.array([np.vstack([p, [0, 0, 0, 1]]) @ Tr for p in P])   # T_cam0world_velo
    T = np.linalg.inv(T[0]) @ T                                    # world = velo frame 0
    T[:, 2, 3] += VELO_HEIGHT_M
    return T


def load_scan(path):
    return np.fromfile(path, dtype=np.float32).reshape(-1, 4)[:, :3].astype(np.float64)


def calib_json():
    return {
        "T_base_lidar": np.eye(4).tolist(),
        "gravity_in_base": [0.0, 0.0, -9.81],
        "lidar": {"beams": 64, "horizontal_samples": 2000, "vertical_min_deg": -24.9,
                  "vertical_max_deg": 2.0, "range_min_m": 2.0, "range_max_m": 120.0},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--velodyne", required=True)
    ap.add_argument("--poses", required=True)
    ap.add_argument("--calib", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--map-end", type=int, required=True)
    ap.add_argument("--query-start", type=int, required=True)
    ap.add_argument("--query-step", type=int, default=2)
    ap.add_argument("--revisit-m", type=float, default=5.0)
    ap.add_argument("--exclude-frames", type=int, default=100)
    ap.add_argument("--map-voxel-m", type=float, default=0.1)
    ap.add_argument("--map-range-m", type=float, default=60.0)
    a = ap.parse_args()

    T = load_poses(a.poses, a.calib)
    files = sorted(glob.glob(os.path.join(a.velodyne, "*.bin")))[:len(T)]
    assert len(files) == len(T), (len(files), len(T))
    xy = T[:, :2, 3]

    map_ids = np.arange(0, a.map_end)
    queries = []
    for q in range(a.query_start, len(T), a.query_step):
        ok = map_ids[np.abs(map_ids - q) > a.exclude_frames]
        if len(ok) and np.min(np.linalg.norm(xy[ok] - xy[q], axis=1)) < a.revisit_m:
            queries.append(q)
    print(f"{len(queries)} query frames: {queries[0]}..{queries[-1]}")
    used = map_ids[np.min(np.abs(map_ids[:, None] - np.array(queries)[None, :]), axis=1) > a.exclude_frames]

    os.makedirs(os.path.join(a.out, "A"), exist_ok=True)
    os.makedirs(os.path.join(a.out, "gt"), exist_ok=True)

    acc = o3d.geometry.PointCloud()
    for k, i in enumerate(used):
        s = load_scan(files[i])
        s = s[np.linalg.norm(s[:, :2], axis=1) < a.map_range_m]
        pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(s @ T[i, :3, :3].T + T[i, :3, 3]))
        acc += pc.voxel_down_sample(a.map_voxel_m)
        if k % 50 == 49:
            acc = acc.voxel_down_sample(a.map_voxel_m)
    acc = acc.voxel_down_sample(a.map_voxel_m)
    o3d.io.write_point_cloud(os.path.join(a.out, "prior_map.pcd"), acc)
    print(f"map: {len(acc.points)} points from {len(used)} scans")

    with open(os.path.join(a.out, "gt", "A.txt"), "w") as gt:
        for n, q in enumerate(queries):
            sid = f"{n:06d}"
            d = os.path.join(a.out, "A", sid)
            os.makedirs(d, exist_ok=True)
            o3d.io.write_point_cloud(os.path.join(d, "lidar.pcd"),
                                     o3d.geometry.PointCloud(o3d.utility.Vector3dVector(load_scan(files[q]))))
            json.dump(calib_json(), open(os.path.join(d, "calib.json"), "w"), indent=1)
            json.dump({"scenario_id": sid, "track": "A", "world_id": "kitti", "kitti_frame": int(q)},
                      open(os.path.join(d, "meta.json"), "w"))
            gt.write(sid + " " + " ".join(f"{v:.9e}" for v in T[q, :3, :].ravel()) + "\n")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
