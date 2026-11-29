"""Refine 3D-BBS coarse poses with the same local ICP our point-to-plane pipeline uses
(crop 25 m, window 0.3 m then 0.1 m, normals from 10 neighbours, Geman-McClure 0.02)."""
import sys, os
import numpy as np, open3d as o3d
sys.path.insert(0, sys.argv[1])                      # research/tools
import gloc_pipeline_v2 as gp
sub, scen, mapf, out = sys.argv[2:6]
use_sub_z = len(sys.argv) > 6  # start height from the input pose instead of the 1.0 m rig prior
P = np.asarray(o3d.io.read_point_cloud(mapf).points)
with open(out, "w") as f:
    for line in open(sub):
        t = line.split(); sid = t[0]; v = np.array(t[3:], float).reshape(3, 4)
        x, y, yaw = v[0, 3], v[1, 3], np.arctan2(v[1, 0], v[0, 0])
        z0 = v[2, 3] if use_sub_z else 1.0
        scan = np.asarray(o3d.io.read_point_cloud(os.path.join(scen, sid, "lidar.pcd")).points)
        local = P[np.hypot(P[:, 0] - x, P[:, 1] - y) <= 25.0]
        for md in (0.3, 0.1):
            x, y, yaw, fit = gp.refine_pose(scan, local, x, y, yaw, init_z=z0, max_correspondence_dist=md,
                                            normal_max_nn=10, robust_kernel="gm", kernel_scale=0.02)
        c, s = np.cos(yaw), np.sin(yaw)
        f.write(f"{sid} 0 1.0000 {c} {-s} 0 {x} {s} {c} 0 {y} 0 0 1 {z0}\n")
        print(sid, round(fit, 3), flush=True)
