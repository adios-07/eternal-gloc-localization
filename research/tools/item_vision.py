#!/usr/bin/env python3
"""Shared camera-side helpers for the item-based vision experiments
(tools/item_catalog.py, tools/vision_loc.py, tools/gloc_vision_crop.py).

The prior map is geometry-only, so the only thing the camera can add is
COLOUR: a handful of world-fixed, saturated objects (blue boxes, a yellow
"bed") that lidar geometry cannot tell apart from any other box. Everything
here is classical -- HSV thresholds, connected components, pinhole
projection -- deliberately no learned model: the renders are flat-shaded and
low-contrast, and there are 40 frames, which is not a training set.

Frame conventions (docs/SENSORS.md, calib.json): the rig "base" frame is the
lidar frame, x forward / y left / z up.  T_base_camera is a pure +10 deg
pitch, so the camera frame here is also x-forward (NOT the optical z-forward
convention); pixel u grows to the right (-y) and v grows downward (-z).
"""

import json
import os

import cv2
import numpy as np
import open3d as o3d

# --- detection classes --------------------------------------------------
# hue is OpenCV's 0..179 scale. "orange" (racks, cardboard boxes, H ~ 10-20)
# is the dominant colour of the whole warehouse and the yellow ceiling
# stripes (H ~ 25-35, thin, high aspect) are everywhere -- neither is an item.
MIN_SAT = 100
ITEM_CLASSES = {
    # name: (h_lo, h_hi, min_area_px, min_fill)  -- fill = area / bbox area
    "blue":       (90, 135, 150, 0.4),
    # the yellow bed is a single huge flat blob; the stripes never reach this
    # area, and a stripe's bbox is mostly empty (fill << 0.5)
    "yellow_big": (20, 38, 30000, 0.5),
}


def load_scenario(scenario_dir):
    img = cv2.imread(os.path.join(scenario_dir, "camera.png"))
    pts = np.asarray(o3d.io.read_point_cloud(os.path.join(scenario_dir, "lidar.pcd")).points)
    cam = json.load(open(os.path.join(scenario_dir, "camera_info.json")))
    cal = json.load(open(os.path.join(scenario_dir, "calib.json")))
    K = np.array(cam["K"], dtype=float).reshape(3, 3)
    T_base_camera = np.array(cal["T_base_camera"], dtype=float)
    return img, pts, K, T_base_camera


def detect_items(img):
    """Saturated colour blobs matching ITEM_CLASSES. Returns a list of dicts
    {cls, bbox (x, y, w, h), area, fill, cx, cy, hue, sat, val}."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    out = []
    for cls, (h_lo, h_hi, min_area, min_fill) in ITEM_CLASSES.items():
        mask = ((S > MIN_SAT) & (H >= h_lo) & (H <= h_hi)).astype(np.uint8)
        n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[i])
            fill = area / float(w * h)
            if area < min_area or fill < min_fill:
                continue
            sel = lab == i
            out.append({"cls": cls, "bbox": (x, y, w, h), "area": area, "fill": round(fill, 3),
                        "cx": float(cent[i][0]), "cy": float(cent[i][1]),
                        "hue": int(np.median(H[sel])), "sat": int(np.median(S[sel])),
                        "val": int(np.median(V[sel]))})
    return out


def project_to_image(pts_base, K, T_base_camera):
    """Lidar points (base frame) -> pixel (u, v) and forward range x_cam.
    Returns u, v, x_cam, and a boolean mask of points in front of the camera
    and inside the image."""
    T_cam_base = np.linalg.inv(T_base_camera)
    pc = (T_cam_base[:3, :3] @ pts_base.T).T + T_cam_base[:3, 3]
    x, y, z = pc[:, 0], pc[:, 1], pc[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        u = K[0, 0] * (-y / x) + K[0, 2]
        v = K[1, 1] * (-z / x) + K[1, 2]
    ok = (x > 0.5) & (u >= 0) & (u < 2 * K[0, 2]) & (v >= 0) & (v < 2 * K[1, 2])
    return u, v, x, ok


def pixel_ray_base(u, v, K, T_base_camera):
    """Unit direction in the BASE frame of the ray through pixel (u, v)."""
    d_cam = np.array([1.0, -(u - K[0, 2]) / K[0, 0], -(v - K[1, 2]) / K[1, 1]])
    d = T_base_camera[:3, :3] @ d_cam
    return d / np.linalg.norm(d)


def blob_position_base(det, pts_base, K, T_base_camera, shrink=0.2):
    """3-D position of a detected blob in the base frame, using the lidar
    points that project inside its (slightly shrunken) bbox. Returns
    (p_base, n_points, r_cam) -- r_cam is the forward range in the camera
    frame, which is what turns a pixel height into metres -- or (None, 0, None)
    when no lidar return lands on it."""
    x, y, w, h = det["bbox"]
    u, v, xc, ok = project_to_image(pts_base, K, T_base_camera)
    dx, dy = shrink * w, shrink * h
    inside = ok & (u >= x + dx) & (u < x + w - dx) & (v >= y + dy) & (v < y + h - dy)
    if inside.sum() == 0:
        return None, 0, None
    # median range along the blob's centroid ray -- robust to the few returns
    # that hit whatever is behind the object's silhouette
    r = float(np.median(xc[inside]))
    ray = pixel_ray_base(det["cx"], det["cy"], K, T_base_camera)
    # the ray's forward component is x_cam-ish; scale so the point sits at
    # forward range r in the camera frame
    T_cam_base = np.linalg.inv(T_base_camera)
    ray_cam = T_cam_base[:3, :3] @ ray
    p_cam = ray_cam * (r / ray_cam[0])
    p_base = T_base_camera[:3, :3] @ p_cam + T_base_camera[:3, 3]
    return p_base, int(inside.sum()), r


def blob_bearing_range(det, pts_base, K, T_base_camera):
    """Horizontal bearing (rad, +left) and horizontal range (m) of a blob from
    the rig, from its lidar-measured 3-D position."""
    p, n, _ = blob_position_base(det, pts_base, K, T_base_camera)
    if p is None:
        return None, None, 0
    return float(np.arctan2(p[1], p[0])), float(np.hypot(p[0], p[1])), n


def photo_range(det, height_m, K, T_base_camera):
    """Photo-only range to a blob of known physical height: pinhole
    r_cam = f * H / h_px, then converted to the horizontal range in the base
    frame along the centroid ray."""
    h_px = det["bbox"][3]
    r_cam = K[1, 1] * height_m / h_px
    T_cam_base = np.linalg.inv(T_base_camera)
    ray_cam = T_cam_base[:3, :3] @ pixel_ray_base(det["cx"], det["cy"], K, T_base_camera)
    p_cam = ray_cam * (r_cam / ray_cam[0])
    p_base = T_base_camera[:3, :3] @ p_cam + T_base_camera[:3, 3]
    return float(np.arctan2(p_base[1], p_base[0])), float(np.hypot(p_base[0], p_base[1]))


def parse_gt(path):
    """scenario_id -> 3x4 KITTI pose (same file format tools/dump_wrong.py reads)."""
    gt = {}
    for line in open(path):
        p = line.split()
        if len(p) < 13:
            continue
        gt[p[0]] = np.array(p[1:13], dtype=float).reshape(3, 4)
    return gt


def base_to_map(p_base, T_map_base_3x4):
    return T_map_base_3x4[:, :3] @ p_base + T_map_base_3x4[:, 3]


def pose_arc(item_xy, r, bearing, m):
    """The 1-dof family of rig poses consistent with seeing an item at
    (bearing, r): rig at distance r from the item, heading such that the item
    sits at `bearing` in the rig frame. Returns m (x, y, yaw) samples."""
    out = []
    for phi in np.linspace(0.0, 2 * np.pi, m, endpoint=False):
        # phi = world direction from the rig TO the item
        x = item_xy[0] - r * np.cos(phi)
        y = item_xy[1] - r * np.sin(phi)
        yaw = (phi - bearing + np.pi) % (2 * np.pi) - np.pi
        out.append((float(x), float(y), float(yaw)))
    return out


def load_catalog(path):
    return json.load(open(path))


def catalog_for_query(catalog, scenario_id, leave_one_out):
    """Items usable for `scenario_id`. With leave_one_out, an item's position
    is re-estimated from the OTHER frames only; items seen in no other frame
    are dropped (that is what makes the benchmark honest)."""
    usable = []
    for item in catalog["items"]:
        obs = item["observations"]
        if leave_one_out:
            obs = [o for o in obs if o["scenario_id"] != scenario_id]
        if not obs:
            continue
        xyz = np.mean([o["map_xyz"] for o in obs], axis=0)
        usable.append({"id": item["id"], "cls": item["cls"], "map_xyz": xyz.tolist(),
                       "height_m": float(np.mean([o["height_m"] for o in obs])),
                       "n_obs": len(obs)})
    return usable
