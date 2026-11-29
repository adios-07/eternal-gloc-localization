# 3D-BBS vs our pipeline, 40 dev scans

3D-BBS (Aoki et al., ICRA 2024, https://github.com/KOKIAOKI/3d_bbs), CPU build, 8 threads,
authors' default parameters with the recommended indoor resolution (`min_level_res: 0.5`).
Config: `bbs3d_config.yaml` (target = `prior_map.pcd`, source = the 40 `lidar.pcd` scans).
The only change to the authors' test program was printing each estimated pose and using 8 threads
instead of 4. The CUDA build was not possible (nvcc 12.0 needs gcc <= 12; this machine has gcc 13).

| | score | within 0.5 m / 5 deg | within 2 m / 0.05 rad | median e_t | time / scan |
| --- | --- | --- | --- | --- | --- |
| 3D-BBS raw (`bbs3d_raw.txt`) | 77.74 | 2/40 | 40/40 | 0.62 m | 19.9 s mean, 99.4 s max |
| 3D-BBS + our ICP (`bbs3d_plus_our_icp.txt`) | 99.88 | 40/40 | 40/40 | 3.4 mm | ~21.7 s |
| ours, GICP (`../final/gicp_v2_dev.txt`) | 99.91 | 40/40 | 40/40 | 2.4 mm | 0.6-1.0 s |

"Our ICP" = `tools/bbs3d_refine.py`: crop 25 m, point-to-plane window 0.3 m then 0.1 m, normals from
10 neighbours, Geman-McClure 0.02, start height 1.0 m (the same rig-height prior our pipeline uses).
Scores: organiser's `eval/score.py`, unmodified.
