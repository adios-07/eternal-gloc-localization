# KITTI odometry sequence 07: out-of-domain check

**Data.** KITTI raw drive `2011_09_30_drive_0027` (= odometry sequence 07), Velodyne HDL-64E, with
the public odometry ground-truth poses. The scans themselves are not redistributed here (KITTI
licence); rebuild the set with `tools/kitti_to_scenarios.py`:

    python tools/kitti_to_scenarios.py --velodyne <raw>/velodyne_points/data \
        --poses poses/07.txt --calib sequences/07/calib.txt --out kitti07 \
        --map-end 1000 --query-start 1000

**Protocol.**
- **Map:** 946 scans from frames 0–945, placed at their ground-truth poses and voxelised to 0.1 m (6.2 M points).
- **Queries:** 28 frames (1046–1100, every 2nd) where the car drives back past its start. Each one is a second, independent pass over mapped ground, and no frame within 100 frames of a query is in the map.
- **Ground-truth check:** at the true pose, 85–95% of each query's points lie within 0.3 m of the map.

**Runs.**
- **Ours:** `submission/run.py`, frozen, nothing changed for KITTI.
- **3D-BBS:** CPU build, 8 threads, authors' defaults with their outdoor grid (`min_level_res: 1.0`).
- **3D-BBS + our ICP:** `tools/bbs3d_refine.py`, starting from 3D-BBS's own height estimate.

**Ground-plane results** (x, y and heading; `tools/kitti_ground_plane_eval.py`):

| Method | Correct within 2 m and 5° | Correct within 0.5 m and 5° | Median xy error | Time per scan |
| --- | --- | --- | --- | --- |
| Ours, GICP | 4/28 | 4/28 | 194.5 m | 3.7 s |
| Ours, point-to-plane | 4/28 | 4/28 | 194.5 m | 5.7 s |
| 3D-BBS | 24/28 (2 returned no pose) | 1/28 | 0.79 m | 71 s median, 167 s max |
| 3D-BBS + our ICP | 24/28 | 14/28 | 0.38 m | ~73 s |

**Official scorer (3D error, height included):**

| Method | Score | SR@fine | SR@coarse |
| --- | --- | --- | --- |
| Ours, GICP | 4.59 | 0 | 0.14 |
| Ours, point-to-plane | 4.67 | 0 | 0.14 |
| 3D-BBS | 47.77 | 0 | 0.86 |
| 3D-BBS + our ICP | 51.84 | 0 | 0.86 |

Nobody reaches SR@fine. The submission's height comes from a single map floor plus the sensor's height, which is wrong by up to 2 m on a road that climbs about 3 m.

**Reading.** Our search is built around the warehouse. It slices both clouds into height layers and trusts the overhead structure (roof beams, lamps) most. The HDL-64E looks no higher than +2°, so outdoors there is no overhead structure, and the raw occupancy overlap favours the most densely mapped area. All 24 wrong answers land 183–200 m from the truth, in the same part of the map. 3D-BBS, which scores voxel hits in full 3D, transfers far better. We did not retune anything on this set.
