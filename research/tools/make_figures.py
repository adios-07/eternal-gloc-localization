#!/usr/bin/env python3
"""Figures for the README and technical essay, rendered from the real data.

Reuses the pipeline's own search primitives (tools/gloc_pipeline_v2.py and
baselines/common/bev.py), so the correlation surfaces are the ones the
localiser actually scores. Writes PNGs into --out-dir:

  map_3d.png            prior map, perspective, coloured by height
  map_bands.png         the five height bands as top-down occupancy grids
  scan_vs_map.png       one scan in its own frame vs snapped onto the map
  alias_000014.png      correlation surface for scenario 000014, stock banding vs z-shift fix
  dev_poses.png         all 40 dev poses on the map, baseline's 110 m miss marked
  camera_samples.png    four dev camera frames

    python tools/make_figures.py --map ../submission/map/prior_map.pcd \
        --scenarios scenarios/dev/A --gt scenarios/dev/gt/A.txt \
        --baseline-sub results/final/... --out-dir ../docs/images
"""

import argparse
import os
import sys

import numpy as np
import open3d as o3d
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gloc_pipeline_v2 as gp  # noqa: E402
from baselines.common.bev import build_slice_bands, rotate_points_2d, reference_point_scores  # noqa: E402

INK, MUTED = "#222222", "#777777"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
BAND_NAMES = ["floor", "low rack", "high rack", "lower ceiling", "roof deck"]


def load_poses(path):
    """{id: (x, y, yaw)} from a gt file (13 tokens) or a submission (15 tokens, k=0 rows)."""
    out = {}
    for line in open(path):
        t = line.split()
        if len(t) == 15:
            if t[1] != "0":
                continue
            t = [t[0]] + t[3:]
        v = np.array(t[1:], float).reshape(3, 4)
        out[t[0]] = (v[0, 3], v[1, 3], np.arctan2(v[1, 0], v[0, 0]))
    return out


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=MUTED, labelsize=7)


def best_surface(scan, map_ffts, nx, ny, ref_px, bands, weights, half, z_shift):
    """The combined correlation grid at the winning heading, exactly as search_topk scores it."""
    pts = scan.copy()
    if z_shift:
        pts[:, 2] += gp.SENSOR_HEIGHT_M
    best = (-np.inf, 0.0, None)
    for yaw in np.arange(0.0, 2 * np.pi, np.radians(gp.YAW_STEP_DEG)):
        rot = rotate_points_2d(pts, yaw)
        comb = np.zeros((nx, ny), np.float32)
        for (lo, hi), (mf, ms), w in zip(bands, map_ffts, weights):
            q = gp.rasterize_slice(rot, -half, -half, 2 * half, 2 * half, gp.RESOLUTION_M, lo, hi)
            c, (qnx, qny) = gp.correlate_translation_full_precomputed(q, mf, ms)
            comb += w * reference_point_scores(c, qnx, qny, ref_px, ref_px, nx, ny)
        if comb.max() > best[0]:
            best = (float(comb.max()), float(yaw), comb)
    return best[2], best[1]


def scatter3d(ax, pts, colours, size, elev, azim):
    """Matplotlib 3D point view (Open3D's offscreen renderer gave intermittent black frames)."""
    ax.scatter(pts[:, 0], pts[:, 1], pts[:, 2], c=colours, s=size, linewidths=0, depthshade=False)
    ax.view_init(elev=elev, azim=azim)
    ax.set_box_aspect(np.ptp(pts, axis=0))
    ax.set_axis_off()


def height_colours(z, cmap="viridis"):
    t = (z - z.min()) / max(1e-9, np.ptp(z))
    return plt.get_cmap(cmap)(t)[:, :3]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--baseline-sub", required=True)
    ap.add_argument("--ours-sub", required=True)
    ap.add_argument("--scenario", default="000014")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    out = lambda n: os.path.join(a.out_dir, n)  # noqa: E731

    map_pcd = o3d.io.read_point_cloud(a.map)
    P = np.asarray(map_pcd.points)
    x_min, y_min = P[:, 0].min(), P[:, 1].min()
    length, width = P[:, 0].max() - x_min, P[:, 1].max() - y_min
    Ps = P - [x_min, y_min, 0.0]
    bands, weights = build_slice_bands(P[:, 2].min(), P[:, 2].max())
    gt = load_poses(a.gt)
    base = load_poses(a.baseline_sub)
    ours = load_poses(a.ours_sub)
    extent = [0, length, 0, width]

    # --- map_bands.png ---------------------------------------------------
    grids = [gp.rasterize_slice(Ps, 0, 0, length, width, gp.RESOLUTION_M, lo, hi) for lo, hi in bands]
    fig, axes = plt.subplots(1, 5, figsize=(16, 3.4), dpi=150)
    for ax, g, (lo, hi), name, w in zip(axes, grids, bands, BAND_NAMES, weights):
        ax.imshow(g.T, origin="lower", cmap="Greys", extent=extent, interpolation="nearest")
        ax.set_title(f"{name}\n{lo:.1f}–{hi:.1f} m, weight {w:g}", fontsize=9, color=INK)
        ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle("The five height bands, 0.25 m top-down occupancy", fontsize=11, x=0.01, ha="left", color=INK)
    fig.tight_layout(); fig.savefig(out("map_bands.png")); plt.close(fig)
    print("map_bands.png")

    # --- dev_poses.png ---------------------------------------------------
    occ = np.clip(grids[1] + grids[2], 0, 1)  # racks only; ceiling bands cover the whole roof
    fig, ax = plt.subplots(figsize=(11, 7), dpi=150)
    ax.imshow(occ.T, origin="lower", cmap="Greys", extent=extent, interpolation="nearest", alpha=0.55)
    for sid, (x, y, yaw) in gt.items():
        x, y = x - x_min, y - y_min
        ax.annotate("", (x + 2.5 * np.cos(yaw), y + 2.5 * np.sin(yaw)), (x, y),
                    arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.2))
        ax.plot(x, y, "o", ms=4, color=INK)
    s = a.scenario
    gx, gy = gt[s][0] - x_min, gt[s][1] - y_min
    bx, by = base[s][0] - x_min, base[s][1] - y_min
    ax.plot([gx, bx], [gy, by], "--", color=ORANGE, lw=1.5)
    ax.plot(bx, by, "X", ms=11, color=ORANGE, mec="white", mew=1.2)
    ax.annotate(f"baseline answer for {s}\n{np.hypot(gx - bx, gy - by):.1f} m from the truth",
                (bx, by), xytext=(0, 16), textcoords="offset points", ha="center", fontsize=8, color=INK)
    ox, oy = ours[s][0] - x_min, ours[s][1] - y_min
    ax.plot(ox, oy, "o", ms=12, mfc="none", mec=AQUA, mew=2)
    ax.annotate(f"truth and our answer for {s}\n(error {1000 * np.hypot(gx - ox, gy - oy):.1f} mm)",
                (gx, gy), xytext=(0, -26), textcoords="offset points", ha="center", fontsize=8, color=INK)
    ax.set_xlabel("x (m)", fontsize=8, color=MUTED); ax.set_ylabel("y (m)", fontsize=8, color=MUTED)
    ax.set_title("The 40 dev poses (arrows) on the prior map", fontsize=11, loc="left", color=INK)
    style(ax); fig.tight_layout(); fig.savefig(out("dev_poses.png")); plt.close(fig)
    print("dev_poses.png")

    # --- alias_000014.png ------------------------------------------------
    half = min(75.0, min(length, width) / 2.5)
    ref_px = int(round(half / gp.RESOLUTION_M))
    qn = max(1, int(np.ceil(2 * half / gp.RESOLUTION_M)))
    map_ffts = [gp.precompute_map_fft(g, qn, qn) for g in grids]
    nx, ny = grids[0].shape
    scan = np.asarray(o3d.io.read_point_cloud(os.path.join(a.scenarios, s, "lidar.pcd")).points)
    fig, axes = plt.subplots(1, 2, figsize=(15, 4.8), dpi=150)
    for ax, shift, title in zip(axes, (False, True),
                                ("Stock banding (scan 1 m too low)", "With the z-shift fix")):
        surf, yaw = best_surface(scan, map_ffts, nx, ny, ref_px, bands, weights, half, shift)
        top = np.unravel_index(np.argmax(surf), surf.shape)
        ti, tj = int(gx / gp.RESOLUTION_M), int(gy / gp.RESOLUTION_M)
        win = surf[max(0, ti - 2):ti + 3, max(0, tj - 2):tj + 3].max()
        ax.imshow(np.clip(surf / surf.max(), 0, None).T, origin="lower", extent=extent, cmap="magma",
                  interpolation="nearest")
        ax.plot(gx, gy, "o", ms=13, mfc="none", mec=AQUA, mew=2.2)
        ax.plot(top[0] * gp.RESOLUTION_M, top[1] * gp.RESOLUTION_M, "X", ms=11, color=ORANGE,
                mec="white", mew=1.2)
        verdict = "truth wins" if np.hypot(top[0] * 0.25 - gx, top[1] * 0.25 - gy) < 2 else \
            f"alias wins by {100 * (surf.max() / win - 1):.2f}%"
        ax.set_title(f"{title}: {verdict}", fontsize=10, loc="left", color=INK)
        ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle(f"Correlation surface for scenario {s} at the winning heading "
                 "(circle = true pose, X = highest peak)", fontsize=11, x=0.01, ha="left", color=INK)
    fig.tight_layout(); fig.savefig(out("alias_000014.png")); plt.close(fig)
    print("alias_000014.png")

    # --- search_sweep.gif ------------------------------------------------
    pts = scan.copy(); pts[:, 2] += gp.SENSOR_HEIGHT_M
    frames, best_val, best_xy = [], -np.inf, None
    for yaw in np.arange(0.0, 2 * np.pi, np.radians(9.0)):
        rot = rotate_points_2d(pts, yaw)
        comb = np.zeros((nx, ny), np.float32)
        for (lo, hi), (mf, ms), w in zip(bands, map_ffts, weights):
            q = gp.rasterize_slice(rot, -half, -half, 2 * half, 2 * half, gp.RESOLUTION_M, lo, hi)
            cc, (qnx, qny) = gp.correlate_translation_full_precomputed(q, mf, ms)
            comb += w * reference_point_scores(cc, qnx, qny, ref_px, ref_px, nx, ny)
        if comb.max() > best_val:
            best_val = float(comb.max())
            best_xy = np.array(np.unravel_index(np.argmax(comb), comb.shape)) * gp.RESOLUTION_M
        fig, ax = plt.subplots(figsize=(8, 5.2), dpi=90)
        ax.imshow(np.clip(comb, 0, None).T, origin="lower", extent=extent, cmap="magma",
                  vmin=0, vmax=surf.max(), interpolation="nearest")
        ax.plot(*best_xy, "X", ms=11, color=ORANGE, mec="white", mew=1.2)
        ax.plot(gx, gy, "o", ms=13, mfc="none", mec=AQUA, mew=2)
        ax.set_title(f"Trying heading {np.degrees(yaw):5.0f}°   (X = best match so far, circle = truth)",
                     fontsize=10, loc="left", color=INK)
        ax.set_xticks([]); ax.set_yticks([])
        fig.tight_layout(); fig.canvas.draw()
        frames.append(Image.fromarray(np.asarray(fig.canvas.buffer_rgba())[..., :3]))
        plt.close(fig)
    frames[0].save(out("search_sweep.gif"), save_all=True, append_images=frames[1:] + [frames[-1]] * 8,
                   duration=180, loop=0, optimize=True)
    print("search_sweep.gif")

    # --- 3D views -----------------------------------------------------------
    # roof deck hides the inside from above, so drop it for the overview
    V = np.asarray(map_pcd.select_by_index(np.where(P[:, 2] < 8.0)[0]).voxel_down_sample(0.3).points)
    V = V[np.random.default_rng(0).permutation(len(V))[:250000]]
    fig = plt.figure(figsize=(12, 7), dpi=150)
    ax = fig.add_subplot(projection="3d")
    scatter3d(ax, V, height_colours(V[:, 2]), 0.15, 35, -60)
    ax.set_title("Prior map (8.8 M points; roof removed, coloured by height)", fontsize=11, loc="left", color=INK)
    fig.tight_layout(); fig.savefig(out("map_3d.png"), bbox_inches="tight"); plt.close(fig)
    print("map_3d.png")

    S = np.asarray(o3d.io.read_point_cloud(os.path.join(a.scenarios, s, "lidar.pcd")).points)
    x, y, yaw = gt[s]
    R = np.array([[np.cos(yaw), -np.sin(yaw)], [np.sin(yaw), np.cos(yaw)]])
    Sw = np.c_[S[:, :2] @ R.T + [x, y], S[:, 2] + 1.0]
    near = (np.hypot(P[:, 0] - x, P[:, 1] - y) < 30) & (P[:, 2] < 8.0)
    C = np.asarray(map_pcd.select_by_index(np.where(near)[0]).voxel_down_sample(0.15).points)
    Sw = Sw[np.hypot(Sw[:, 0] - x, Sw[:, 1] - y) < 30]
    fig = plt.figure(figsize=(15, 6.5), dpi=150)
    ax = fig.add_subplot(1, 2, 1, projection="3d")
    S30 = S[np.hypot(S[:, 0], S[:, 1]) < 30]
    scatter3d(ax, S30, height_colours(S30[:, 2], "plasma"), 0.4, 30, -60)
    ax.set_title(f"What the robot sees: scan {s}, no idea where it is", fontsize=10, loc="left", color=INK)
    ax = fig.add_subplot(1, 2, 2, projection="3d")
    pts = np.r_[C, Sw]
    col = np.r_[np.tile([[0.72, 0.72, 0.72]], (len(C), 1)), np.tile([[0.96, 0.45, 0.19]], (len(Sw), 1))]
    scatter3d(ax, pts, col, 0.3, 30, -60)
    ax.set_title("Found: scan (orange) locked onto the map (grey)", fontsize=10, loc="left", color=INK)
    fig.tight_layout(); fig.savefig(out("scan_vs_map.png"), bbox_inches="tight"); plt.close(fig)
    print("scan_vs_map.png")

    # --- camera_samples.png ----------------------------------------------
    ids = sorted(gt)[::10][:4]
    fig, axes = plt.subplots(1, 4, figsize=(16, 3.4), dpi=150)
    for ax, sid in zip(axes, ids):
        ax.imshow(Image.open(os.path.join(a.scenarios, sid, "camera.png"))); ax.axis("off")
        ax.set_title(sid, fontsize=9, color=INK)
    fig.suptitle("Camera frames (not used by the final pipeline: low contrast, repeated bays)",
                 fontsize=11, x=0.01, ha="left", color=INK)
    fig.tight_layout(); fig.savefig(out("camera_samples.png")); plt.close(fig)
    print("camera_samples.png")


if __name__ == "__main__":
    main()
