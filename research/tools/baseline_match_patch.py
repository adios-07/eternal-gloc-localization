#!/usr/bin/env python3
"""Runtime hook: run the shipped bl_bbs baseline with a different ICP match distance.

baselines/bl_bbs/run.py calls refine_pose() without passing
max_correspondence_dist, so its default (0.3 in baselines/common/icp.py) applies.
This module monkey-patches the worker initializer so each spawned worker rebinds
refine_pose to a wrapper that injects max_correspondence_dist from
BL_BBS_MATCH_DIST_M before any scenario runs.

The hook lives in this stable-named module so multiprocessing "spawn" can pickle
it by reference in pool children, which re-import this module and apply the same
override themselves.
"""

import os

import baselines.bl_bbs.run as _shipped

_orig_init = _shipped._init_worker
_orig_refine = _shipped.refine_pose


def _refine_with_dist(scan_local, map_points, init_x, init_y, init_yaw,
                      init_z=0.0, max_correspondence_dist=0.3, max_iterations=30):
    return _orig_refine(scan_local, map_points, init_x, init_y, init_yaw,
                        init_z=init_z,
                        max_correspondence_dist=float(os.environ["BL_BBS_MATCH_DIST_M"]),
                        max_iterations=max_iterations)


def init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                query_half_extent_m, scenarios):
    _shipped.refine_pose = _refine_with_dist
    _orig_init(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
               query_half_extent_m, scenarios)