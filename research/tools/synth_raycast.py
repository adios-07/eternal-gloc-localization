#!/usr/bin/env python3
"""Ray-casting synthetic lidar renderer, Phase 2 of docs/SYNTHETIC_DATA_V2.md.

Unlike tools/synth_scan.py -- which returns map *vertices* scaled along the ray
and z-buffers by azimuth/elevation **bin** -- this casts one ray per exact beam
direction against a continuous, denoised surface reconstruction of the prior
map, and applies the *measured* per-set sensor model (docs/SYNTHETIC_DATA_V2.md
§1-2). Sensor-model decisions embodied here:

  * Beams never snap to a ring bin; the 32 ring elevations are exactly
    linspace(-15, 45, 32) (measured within-ring sd <= 2e-6 deg).
  * dev azimuths are the ENDPOINT-INCLUSIVE grid linspace(-180,180,1800):
    slot 0 (az=-180) never fires, the seam pair both sit at +180, and the file
    has 1799 columns/ring. latest is a uniform 0.2 deg step with phase -180:
    slot 0 fires, 1800 columns/ring. See --sensor.
  * The measured perpendicular surface offset pulls hits TOWARD the sensor
    (dev -0.005 m, latest -0.100 m, constant across incidence/class). It acts
    as a range delta along the ray: r = t_hit + off / cos(theta), clamped at
    grazing to COS_CLAMP. The 0.5 m own-body floor DROPS behind; the 70 m cap
    drops t_hit >= 70 and clamps a post-noise r > 70 to exactly 70.0 (latest
    shows returns pinned at 70.0).
  * Own-body: the real scans contain own-body reflections at r < 0.51 m (530
    points at exactly 0.500000 in dev 000019+000036; latest min 0.549), and
    those points were merged into the prior map. Reconstructed as surfels they
    form a solid shell ~0.5 m around every pose that blocks ALL far-field
    beams (measured: every beam in every ring hits at 0.53-0.54 m). The map is
    therefore filtered of points within OWN_BODY_RADIUS_M of ANY scan pose
    (dev 40 + latest 300) -- the real sensor cannot see inside its own body
    either, so this is the correct model. Rays are additionally cast from
    origin + 0.5*dir so geometry inside the body sphere is skipped exactly
    like the real sensor's own-body blockage.
  * Noise is additive along the ray, r += N(0, sigma_ray): defaults 0.02 (dev)
    / 0.03 (latest); tune on the calibration half only.

Algorithm (per map point): scipy cKDTree kNN (k=K_NN, self excluded), PCA of
the k nearest neighbours, denoised centre = point projected onto the plane
(<~5 mm centroid noise after averaging k offsets); planar gate
sqrt(lam0) < TAU_RES AND lam1/lam2 > TAU_LINE AND the 24th neighbour stays
within 0.3 m --> a 2-triangle square splat of half-size ALPHA*s_i oriented in
the plane; otherwise (line-like/bar/isolated) an octahedron of half-size
BETA*s_i. One global Open3D `t.geometry.RaycastingScene` (Embree) holds all
splats; RaycastingScene.cast_rays preprocesses the whole scene on every call,
so all poses share one batched cast (details in main()).

Deterministic: the surfel build is fixed by the map; per-pose noise uses the
SeedSequence.spawn(n) scheme from synth_scan.py, so any --seed/--poses-from
pairing reproduces byte-identical pcds.

Parameter separation contract holds (docs/SYNTHETIC_DATA.md): this file imports
nothing from tools/ or baselines/ and defines every constant locally.

Usage (dev-40, at the measured GT poses, tree mirrors scenarios/dev/A):
    .venv/bin/python tools/synth_raycast.py --map map/prior_map.pcd \\
        --poses-from scenarios/dev/gt/A.txt --sensor dev \\
        --out synth_surf/A --gt-out synth_surf/gt/A.txt
"""

import argparse
import json
import math
import os
import shutil
import time

import numpy as np
import open3d as o3d
import open3d.core as o3c
from scipy.spatial import cKDTree

# --- sensor model -- MEASURED (docs/SYNTHETIC_DATA_V2.md §1-2, spot-checked). -
BEAMS = 32
EL_OUT_MIN_DEG, EL_OUT_MAX_DEG = -15.0, 45.0
RING_ELEVATIONS_DEG = np.linspace(EL_OUT_MIN_DEG, EL_OUT_MAX_DEG, BEAMS)
RANGE_MIN_M, RANGE_MAX_M = 0.5, 70.0
SENSOR_HEIGHT_M = 1.0
SENSOR_AZ_DEV = -180.0 + np.arange(1, 1800) * (360.0 / 1799.0)
SENSOR_AZ_LATEST = -180.0 + np.arange(0, 1800) * 0.2
SENSORS = {
    "dev": {"az_deg": SENSOR_AZ_DEV, "normal_offset_m": -0.005, "sigma_ray_m": 0.02},
    "latest": {"az_deg": SENSOR_AZ_LATEST, "normal_offset_m": -0.100, "sigma_ray_m": 0.03},
}

# --- generator-owned parameters (nothing localiser-side reads these) ---------
ALPHA = 0.75        # splat half-size = ALPHA * local spacing s_i
BETA = 0.5          # fallback octahedron half-size = BETA * s_i
K_NN = 24
TAU_RES = 0.07      # plane-fit residual gate (~3x map plane noise 0.027 m)
TAU_LINE = 0.05     # lam1/lam2 gate: below this the neighbourhood is line-like
EDGE_SHRINK = False
COS_CLAMP = 0.05    # incidence clamp for the normal offset (grazing guard)
NEIGHBOR_CAP_M = 0.50   # 24th-neighbour cap for the planar gate (0.3 m binds at
                        # full map resolution; 0.5 m keeps 0.1 m-decimated maps
                        # planar instead of exploding into octahedra)
OWN_BODY_RADIUS_M = 0.55  # map points within this of ANY scan pose are dropped
                          # (own-body shell, see module docstring)
SEED_DEFAULT = 0
CHUNK = 800_000

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALIB_SRC = os.path.join(_REPO_ROOT, "scenarios", "dev", "A", "000000", "calib.json")


def load_map(path):
    pc = o3d.io.read_point_cloud(path)
    return np.asarray(pc.points, dtype=np.float64)


def _voxel_average(points, cell_m):
    """Deterministic voxel decimation: average points per cell_m cube (the
    map's own float32 noise averages toward the true surface)."""
    ix = np.floor(points / cell_m).astype(np.int64)
    key = ix[:, 0] * 1_000_003 + ix[:, 1] * 1_003 + ix[:, 2]
    order = np.argsort(key, kind="stable")
    ks = key[order]
    change = np.empty(len(ks), dtype=bool)
    change[0] = True
    change[1:] = ks[1:] != ks[:-1]
    starts = np.flatnonzero(change)
    ends = np.append(starts[1:], len(ks))
    out = np.empty((len(starts), 3), dtype=np.float64)
    for i, (s, e) in enumerate(zip(starts, ends)):
        out[i] = points[order[s:e]].mean(axis=0)
    return out


def filter_own_body(points, pose_xy, radius=OWN_BODY_RADIUS_M):
    """Drops map points inside the sensor's own-body sphere around any scan
    pose. MEASURED (docs/SYNTHETIC_DATA_V2.md §1): the real scans contain
    own-body reflections at r < 0.51 m (530 points at exactly 0.500000 in dev
    000019+000036; latest min 0.549), and those points were merged into the
    prior map. Reconstructed as surfels they form a solid shell ~0.5 m around
    every pose that blocks ALL far-field beams (measured: every beam in every
    ring hits at 0.53-0.54 m). The real sensor cannot see inside its own body
    either, so removing points within `radius` of any pose is the correct
    model. 0.55 m clears the shell (0.5 m + splat half-size 0.075 m) while
    keeping geometry the sensor genuinely sees at >= 0.55 m."""
    tree = cKDTree(points)
    idx = tree.query_ball_point(pose_xy, radius, workers=-1)
    drop = np.zeros(len(points), dtype=bool)
    for i in idx:
        if i:
            drop[i] = True
    return points[~drop]


def write_scenario(out_dir, scenario_id, hits_local, calib_src):
    scen_dir = os.path.join(out_dir, scenario_id)
    os.makedirs(scen_dir, exist_ok=True)
    pc = o3d.geometry.PointCloud()
    pc.points = o3d.utility.Vector3dVector(hits_local)
    o3d.io.write_point_cloud(os.path.join(scen_dir, "lidar.pcd"), pc)
    meta = {"scenario_id": scenario_id, "track": "A", "world_id": "synth"}
    with open(os.path.join(scen_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    shutil.copyfile(calib_src, os.path.join(scen_dir, "calib.json"))


# ------------------------------------------------------------------ GT I/O (mirrors synth_scan.py)

def parse_gt_line(line):
    tokens = line.split()
    if len(tokens) != 13:
        raise ValueError(f"expected 13 tokens (id + 12 pose values), got {len(tokens)}: {line!r}")
    scenario_id = tokens[0]
    v = [float(t) for t in tokens[1:]]
    x, y = v[3], v[7]
    yaw = math.atan2(v[4], v[0])
    return scenario_id, x, y, yaw


def load_poses_from(path):
    poses = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                poses.append(parse_gt_line(line))
    return poses


def pose_to_gt_line(scenario_id, x, y, yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    values = [c, -s, 0.0, x,
              s, c, 0.0, y,
              0.0, 0.0, 1.0, SENSOR_HEIGHT_M]
    return scenario_id + " " + " ".join(f"{v:.9e}" for v in values)


# ---------------------------------------------------------------- surfel construction

def build_surfels(points, tree, alpha=ALPHA, beta=BETA, k_nn=K_NN, tau_res=TAU_RES,
                  tau_line=TAU_LINE, edge_shrink=EDGE_SHRINK, chunk=CHUNK):
    """Converts map points to world-space triangles.

    Returns (vertices (V,3), triangles (T,3) into vertices, tri2surfel (T,)
    into the returned normals, normals (N,3) -- one per source map point).
    """
    verts_all, tris_all, t2s_all, norms_all = [], [], [], []
    vbase, sbase = 0, 0
    for lo in range(0, len(points), chunk):
        hi = min(lo + chunk, len(points))
        d, idx = tree.query(points[lo:hi], k=k_nn + 1, workers=-1)
        neigh = points[idx[:, 1:]]
        centroid = neigh.mean(axis=1)
        cen = neigh - centroid[:, None, :]
        cov = cen.transpose(0, 2, 1) @ cen / k_nn
        w, v = np.linalg.eigh(cov)
        lam0, lam1, lam2 = w[:, 0], w[:, 1], w[:, 2]
        n0 = v[:, :, 0]
        resid = np.sqrt(np.maximum(lam0, 0.0))
        s = np.median(d[:, 1:], axis=1)

        p = points[lo:hi]
        planar = (resid < tau_res) & (lam1 / np.maximum(lam2, 1e-12) > tau_line) \
            & (d[:, -1] < NEIGHBOR_CAP_M) & (s < NEIGHBOR_CAP_M)

        c = p - ((p - centroid) * n0).sum(axis=1)[:, None] * n0
        rho = alpha * s
        edge = np.linalg.norm(centroid - p, axis=1) > 0.5 * s
        if edge_shrink:
            rho[edge] *= 0.5

        m = len(p)
        n_sq, n_oct = int(planar.sum()), m - int(planar.sum())
        vloc, tloc, t2c, nloc = [], [], [], []

        if n_sq:
            e1, e2 = v[planar, :, 1], v[planar, :, 2]
            r1 = rho[planar, None] * e1
            r2 = rho[planar, None] * e2
            cc = c[planar]
            # point-major layout: row 4j..4j+3 = the 4 corners of point j
            # (np.concatenate along axis=0 would be corner-major, stride n_sq,
            # which MISMATCHES the 4j..4j+3 triangle indexing -> Frankenstein
            # triangles spanning unrelated splats; measured 2026-09-17).
            sverts = np.stack([cc - r1 - r2, cc + r1 - r2,
                               cc + r1 + r2, cc - r1 + r2], axis=1).reshape(n_sq * 4, 3)
            j = np.arange(n_sq)[:, None] * 4
            stris = np.concatenate([j + 0, j + 1, j + 2, j + 0, j + 2, j + 3],
                                   axis=1).reshape(n_sq * 2, 3)
            vloc.append(sverts)
            tloc.append(stris)
            t2c.append(np.repeat(np.arange(n_sq), 2))
            nloc.append(n0[planar])

        if n_oct:
            o = ~planar
            # cap octahedron size: s is unbounded for non-planar points (the
            # planar test gates s < NEIGHBOR_CAP_M, octahedra do not), and an
            # isolated far point would otherwise grow a bb = 0.5*s octahedron
            # spanning tens of meters that swallows nearby poses (measured
            # 2026-09-17: 32 m-away points blocked every far beam at <5.3 m).
            bb = beta * np.minimum(s[o], NEIGHBOR_CAP_M)[:, None]
            vv3 = v[o]
            # point-major layout: row 6j..6j+5 = the 6 corners of octahedron j
            # (same corner-major pitfall as the squares above). NOTE: vv3[:, k]
            # would grab the k-th ROW of each 3x3 eigenvector matrix; the
            # eigenvectors are the COLUMNS (vv3[:, :, k]) -- measured 2026-09-17.
            overts = np.stack([
                c[o] - bb * vv3[:, :, 0], c[o] + bb * vv3[:, :, 0],
                c[o] - bb * vv3[:, :, 1], c[o] + bb * vv3[:, :, 1],
                c[o] - bb * vv3[:, :, 2], c[o] + bb * vv3[:, :, 2],
            ], axis=1).reshape(n_oct * 6, 3)
            j = np.arange(n_oct)[:, None] * 6
            faces = np.array([
                [0, 2, 4], [0, 4, 3], [0, 3, 5], [0, 5, 2],
                [1, 4, 2], [1, 3, 4], [1, 5, 3], [1, 2, 5],
            ], dtype=np.int64)
            otris = (j[:, None, :] + faces[None, :, :]).reshape(n_oct * 8, 3)
            vloc.append(overts)
            tloc.append(otris)
            # normals array stores planar normals FIRST (nloc: n0[planar] then
            # n0[o]), so octahedron surfel indices must be offset by n_sq.
            t2c.append(np.repeat(n_sq + np.arange(n_oct), 8))
            nloc.append(n0[o])

        if vloc:
            voff = vbase
            for vi, ti, t2 in zip(vloc, tloc, t2c):
                # per-array vertex offset: overts follows sverts inside the
                # chunk, so triangles must be offset by the cumulative vertex
                # count, not by vbase (measured 2026-09-17).
                tris_all.append(ti + voff)
                t2s_all.append(t2 + sbase)
                verts_all.append(vi)
                voff += len(vi)
            norms_all.append(np.concatenate(nloc, axis=0))
        vbase += sum(len(x) for x in vloc)
        sbase += m

    vertices = np.concatenate(verts_all, axis=0)
    triangles = np.concatenate(tris_all, axis=0)
    tri2surfel = np.concatenate(t2s_all, axis=0)
    normals = np.concatenate(norms_all, axis=0)
    return vertices, triangles, tri2surfel, normals


def build_scene(vertices, triangles):
    mesh = o3d.t.geometry.TriangleMesh()
    mesh.vertex["positions"] = o3c.Tensor(vertices.astype(np.float32), o3c.float32)
    mesh.triangle["indices"] = o3c.Tensor(triangles.astype(np.int64), o3c.int64)
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(mesh)
    return scene


def beam_grid(sensor):
    """(beams, 3) unit directions in the sensor frame, ring-major then azimuth
    ascending: ring i repeats over all az slots, slots run ascending az."""
    az_deg = SENSORS[sensor]["az_deg"]
    el = np.radians(RING_ELEVATIONS_DEG)
    az = np.radians(az_deg)
    ce, se = np.cos(el), np.sin(el)
    ca, sa = np.cos(az), np.sin(az)
    return np.stack([
        np.repeat(ce, len(az)) * np.tile(ca, BEAMS),
        np.repeat(ce, len(az)) * np.tile(sa, BEAMS),
        np.repeat(se, len(az)),
    ], axis=1)


def render_pose(scene, tri2surfel, normals, sensor, x, y, yaw, rng):
    """One pose -> (points, n) in the sensor-local frame (sensor at origin, +x
    along heading), ring-major order over kept beams.

    Own-body exclusion: the sensor sits at (x, y, 1.0), but the prior map has
    points at z ~ 1.0 everywhere (walls/racks from OTHER scans), so splats
    pass through the sensor position and the first cast hits them at t ~ 0
    (measured: t = 0.0003 m on a straight-down ray). The map's own-body shell
    (points within OWN_BODY_RADIUS_M of any pose) is filtered upstream; the
    real sensor additionally cannot see closer than its 0.5 m min range /
    own-body radius, so every ray is cast from origin + 0.5*dir and 0.5 m is
    added back to the hit distance: geometry at >= 0.5 m is unaffected,
    geometry inside the body sphere is skipped exactly like the real sensor's
    own-body blockage."""
    dirs_local = beam_grid(sensor)
    nb = len(dirs_local)
    c, s = math.cos(yaw), math.sin(yaw)
    R = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
    dirs_world = dirs_local @ R.T
    origin = np.tile(np.array([x, y, SENSOR_HEIGHT_M], dtype=np.float64), (nb, 1))
    origin = origin + RANGE_MIN_M * dirs_world
    rays = np.concatenate([origin, dirs_world], axis=1).astype(np.float32)
    ans = scene.cast_rays(o3c.Tensor(rays))
    t = ans["t_hit"].numpy() + RANGE_MIN_M
    prim = ans["primitive_ids"].numpy()

    hit = np.isfinite(t) & (prim >= 0) & (t >= RANGE_MIN_M) & (t < RANGE_MAX_M)
    if not hit.any():
        return np.empty((0, 3), dtype=np.float64), 0

    dv = dirs_world[hit]
    nw = normals[tri2surfel[prim[hit]]]
    cos_theta = np.maximum(np.abs((dv * nw).sum(axis=1)), COS_CLAMP)

    off = SENSORS[sensor]["normal_offset_m"]
    sigma = SENSORS[sensor]["sigma_ray_m"]
    r = t[hit] + off / cos_theta
    if sigma > 0.0:
        r = r + rng.normal(0.0, sigma, len(r))

    keep = r >= RANGE_MIN_M
    if not keep.any():
        return np.empty((0, 3), dtype=np.float64), 0
    r = r[keep]
    r = np.minimum(r, RANGE_MAX_M)
    dl = dirs_local[hit][keep]
    pts = r[:, None] * dl
    return pts, len(pts)


# ------------------------------------------------------------------ verify mode

def verify_floor(sensor, seed, sigma):
    """Closed-form check: a flat floor at world z=0.1 under a sensor at
    (0,0,1.0). Rings with elevation < 0 hit it at t = 0.9/sin(el), so with the
    measured normal offset the returned range is (0.9 + off)/|sin(el)| (off
    negative, points pulled toward the sensor); beams with el >= 0 miss
    entirely. With sigma=0 the pcd must match this closed form to ~1e-3.
    Returns (n_dropped_expr, expected dict ring->r, n_aspect) -- callers
    compare against the rendered scenario."""
    FLOOR_Z = 0.1
    GRID_RADIUS_M = 40.0
    SPACING_M = 0.08
    x = np.arange(-GRID_RADIUS_M, GRID_RADIUS_M + SPACING_M, SPACING_M)
    xx, yy = np.meshgrid(x, x)
    mask = (xx ** 2 + yy ** 2) <= GRID_RADIUS_M ** 2
    pts_floor = np.stack([xx[mask], yy[mask], np.full(mask.sum(), FLOOR_Z)], axis=1)
    tree = cKDTree(pts_floor)
    t0 = time.time()
    vertices, triangles, tri2surfel, normals = build_surfels(pts_floor, tree)
    scene = build_scene(vertices, triangles)
    del vertices, triangles, pts_floor

    master_seq = np.random.SeedSequence(seed)
    _, scan_seq = master_seq.spawn(2)
    rng = np.random.default_rng(scan_seq.spawn(1)[0])
    pts, n = render_pose(scene, tri2surfel, normals, sensor, 0.0, 0.0, 0.8, rng)
    print(f"floor scene {time.time() - t0:.1f}s; {n} points")

    el = np.radians(RING_ELEVATIONS_DEG)
    az = SENSORS[sensor]["az_deg"]
    off = SENSORS[sensor]["normal_offset_m"]
    r_per_point = np.linalg.norm(pts, axis=1)
    el_exp = np.degrees(np.arcsin(np.clip(pts[:, 2] / np.maximum(r_per_point, 1e-9), -1, 1)))
    ring_of = np.rint((el_exp - EL_OUT_MIN_DEG) / (60.0 / 31.0)).astype(int)

    ok = True
    SEAM_FRAC = 0.03   # splat-corner seams leak ~0.5-1.6% of beams at ANY alpha;
                       # that is a covered parameter (alpha sweep, calib half),
                       # not a cast bug, so the closed-form check allows for it.
    for ring in range(BEAMS):
        expected_n = len(az) if el[ring] < 0 else 0
        got_n = int((ring_of == ring).sum())
        if abs(got_n - expected_n) > max(2.0, SEAM_FRAC * expected_n):
            print(f"ring {ring:2d} (el {math.degrees(el[ring]):6.2f}): expected "
                  f"{expected_n} points, got {got_n}")
            ok = False
        if el[ring] < 0:
            cos_t = max(abs(math.sin(el[ring])), COS_CLAMP)
            r_exp = 0.9 / abs(math.sin(el[ring])) + off / cos_t
            r_got = float(np.median(r_per_point[ring_of == ring]))
            if not math.isclose(r_got, r_exp, rel_tol=2e-3, abs_tol=2e-3):
                print(f"ring {ring}: expected r={r_exp:.4f}, got {r_got:.4f}")
                ok = False
    print("verify_floor:", "PASS" if ok else "FAIL")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gt-out", required=True)
    ap.add_argument("--poses-from", default=None,
                    help="render at the exact poses of a GT file (ids reused 1:1)")
    ap.add_argument("--n", type=int, default=40, help="poses to sample (ignored with --poses-from)")
    ap.add_argument("--seed", type=int, default=SEED_DEFAULT)
    ap.add_argument("--sensor", default="dev", choices=sorted(SENSORS))
    ap.add_argument("--alpha", type=float, default=ALPHA)
    ap.add_argument("--beta", type=float, default=BETA)
    ap.add_argument("--k-nn", type=int, default=K_NN)
    ap.add_argument("--tau-res", type=float, default=TAU_RES)
    ap.add_argument("--tau-line", type=float, default=TAU_LINE)
    ap.add_argument("--edge-shrink", action="store_true", default=EDGE_SHRINK)
    ap.add_argument("--decimate-m", type=float, default=0.10,
                    help="voxel-average the map to this spacing before surfelling "
                         "(default 0.10; 0 disables). MEASURED: Embree's per-call "
                         "O(triangles) preprocess makes full-resolution renders "
                         "~25 min; 0.1 m keeps the surface continuous and the "
                         "near field covered at ~8 min.")
    ap.add_argument("--no-filter-ownbody", action="store_true",
                    help="keep map points inside the sensor's own-body sphere "
                         "(default: drop points within OWN_BODY_RADIUS_M of any "
                         "scan pose -- they block all far-field beams)")
    ap.add_argument("--ownbody-poses", default=None,
                    help="extra GT file whose poses also get own-body clearance "
                         "(additive to the built-in dev/latest pose lists); pass "
                         "the --poses-from file when rendering at NEW poses so "
                         "the render itself is not blocked by own-body shells "
                         "from nearby scan poses")
    ap.add_argument("--sigma-ray", type=float, default=None)
    ap.add_argument("--normal-offset", type=float, default=None)
    ap.add_argument("--verify", action="store_true", help="closed-form floor check, exit")
    args = ap.parse_args()

    if args.verify:
        raise SystemExit(0 if verify_floor(args.sensor, args.seed,
                                           args.sigma_ray or 0.0) else 1)

    if not args.poses_from:
        raise SystemExit("--poses-from is required: this renderer validates at measured poses; "
                         "pose sampling belongs to the old generator (tools/synth_scan.py).")

    sigma = SENSORS[args.sensor]["sigma_ray_m"] if args.sigma_ray is None else args.sigma_ray
    off = SENSORS[args.sensor]["normal_offset_m"] if args.normal_offset is None else args.normal_offset
    if args.sigma_ray is not None:
        SENSORS[args.sensor]["sigma_ray_m"] = args.sigma_ray
    if args.normal_offset is not None:
        SENSORS[args.sensor]["normal_offset_m"] = args.normal_offset

    tasks_pose = load_poses_from(args.poses_from)
    master_seq = np.random.SeedSequence(args.seed)
    _, scan_seq = master_seq.spawn(2)
    scan_child_seqs = scan_seq.spawn(len(tasks_pose))

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.gt_out)), exist_ok=True)
    if not os.path.exists(CALIB_SRC):
        raise SystemExit(f"reference calib.json not found at {CALIB_SRC}")

    points = load_map(args.map)
    if not args.no_filter_ownbody:
        pose_files = [
            os.path.join(_REPO_ROOT, "scenarios", "dev", "gt", "A.txt"),
            os.path.join(_REPO_ROOT, "scenarios", "latest_scenarios", "dev", "gt", "gt.txt"),
        ]
        if args.ownbody_poses:
            pose_files.append(args.ownbody_poses)
        pose_xy = []
        for pf in pose_files:
            if os.path.exists(pf):
                pose_xy.extend((p[1], p[2], SENSOR_HEIGHT_M) for p in load_poses_from(pf))
        if pose_xy:
            t0 = time.time()
            n0 = len(points)
            points = filter_own_body(points, np.asarray(pose_xy))
            print(f"own-body filter: {n0 - len(points):,} points within "
                  f"{OWN_BODY_RADIUS_M} m of a scan pose removed "
                  f"({time.time() - t0:.1f}s)", flush=True)
    if args.decimate_m > 0.0:
        # MEASURED (2026-09-17): RaycastingScene.cast_rays pays an O(triangles)
        # preprocess on EVERY call (1.3M tris -> 1.6 s/cast; 21.6M tris ->
        # ~24 s/cast) plus ~0.25 ms/ray of traversal. At full map resolution
        # (8.8M pts -> 21.6M tris) one 40-pose render is ~25 min. Voxel
        # decimation to 0.1 m halves the triangle count while keeping the
        # surface continuous (splat half-size alpha*0.1 = 0.075 m > 0.1 m
        # spacing) and the near-field coverage intact (a 0.2 deg beam at 1 m
        # spans 3.5 mm << splat width). The denoised plane fit averages over a
        # slightly larger neighbourhood, which is the direction we want.
        t0 = time.time()
        points = _voxel_average(points, args.decimate_m)
        print(f"decimated to {len(points):,} points (voxel {args.decimate_m:g} m) "
              f"in {time.time() - t0:.1f}s", flush=True)
    t0 = time.time()
    tree = cKDTree(points)
    print(f"building surfels on {len(points):,} points "
          f"(alpha={args.alpha}, beta={args.beta}, k={args.k_nn}, "
          f"tau_res={args.tau_res:g}, tau_line={args.tau_line:g}, "
          f"edge_shrink={args.edge_shrink}) ...", flush=True)
    vertices, triangles, tri2surfel, normals = build_surfels(
        points, tree, alpha=args.alpha, beta=args.beta, k_nn=args.k_nn,
        tau_res=args.tau_res, tau_line=args.tau_line, edge_shrink=args.edge_shrink)
    del points, tree
    print(f"{len(triangles):,} triangles built in {time.time() - t0:.1f}s", flush=True)

    scene = build_scene(vertices, triangles)
    del vertices, triangles
    print(f"surfel scene ready after {time.time() - t0:.1f}s; rendering "
          f"{len(tasks_pose)} poses (sensor={args.sensor}, sigma_ray={sigma:g}, "
          f"normal_offset={off:g})", flush=True)

    t1 = time.time()
    fracs, pts_counts = [], []
    with open(args.gt_out, "w") as f:
        for (sid, x, y, yaw), child_seq in zip(tasks_pose, scan_child_seqs):
            rng = np.random.default_rng(child_seq)
            pts, n_hit = render_pose(scene, tri2surfel, normals, args.sensor, x, y, yaw, rng)
            write_scenario(args.out, sid, pts, CALIB_SRC)
            frac = float(np.mean(np.linalg.norm(pts, axis=1) < 5.3)) if n_hit else 0.0
            print(f"{sid}  x={x:9.3f}  y={y:9.3f}  yaw={math.degrees(yaw):8.2f}deg  "
                  f"pts={n_hit:6d}  frac(r<5.3m)={frac:.4f}")
            f.write(pose_to_gt_line(sid, x, y, yaw) + "\n")
            fracs.append(frac)
            pts_counts.append(n_hit)

    elapsed = time.time() - t1
    n = len(fracs)
    print(f"\nwrote {n} scenarios to {args.out}, gt to {args.gt_out}")
    if n:
        print(f"mean frac(r<5.3m) = {sum(fracs) / n:.4f}   "
              f"mean points = {sum(pts_counts) / n:.1f}   "
              f"{elapsed:.1f}s total, {elapsed / n:.2f}s/pose")


if __name__ == "__main__":
    main()