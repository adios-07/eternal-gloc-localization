#!/usr/bin/env python3
"""Runtime hook: run the shipped bl_bbs baseline with a different ICP crop radius.

baselines/bl_bbs/run.py hard-codes ICP_CROP_RADIUS_M = 5.0 and must never be
edited. This module monkey-patches its worker initializer so each spawned worker
overrides the constant (from BL_BBS_ICP_CROP_RADIUS_M) before any scenario runs.

The hook lives in this stable-named module so multiprocessing "spawn" can pickle
it by reference in pool children, which re-import this module and apply the same
override themselves.
"""

import os

import baselines.bl_bbs.run as _shipped

_orig_init = _shipped._init_worker


def init_worker(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
                query_half_extent_m, scenarios):
    _shipped.ICP_CROP_RADIUS_M = float(os.environ["BL_BBS_ICP_CROP_RADIUS_M"])
    _orig_init(map_path, x_min, y_min, length, width, slice_bands, slice_weights,
               query_half_extent_m, scenarios)