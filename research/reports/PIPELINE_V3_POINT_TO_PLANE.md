# `tools/gloc_pipeline_v3.py` — the point-to-plane pipeline, explained end to end

*Companion to `PIPELINE_GICP_V2.md` (same search half, different refinement).
Written 2026-09-17 from a full read of the file (1,249 lines) and the
experiment log (`docs/EXPERIMENTS.md` H7–H31). Every number names the
experiment it comes from.*

## 0. What it is, in one paragraph

*Final file: `tools/final_p2plane_pipeline.py` is a byte-identical copy of this pipeline, frozen 2026-09-18 (H33); cold-start cost on a new map ≈ 36 s once (profile + caches), then 0.83 s/scan warm at 8 workers.*

One lidar scan comes in with no idea where it was taken. The pipeline turns
the whole prior map and the scan into flat top-down "occupancy pictures",
slides the scan picture over the map picture at 120 headings using the Fast
Fourier Transform to find where they overlap best (the **search**), keeps the
three best places, and then in each of them slides the raw 3-D points onto the
map's surfaces millimetre by millimetre (the **refinement**, point-to-plane
ICP). It picks the candidate with the best blend of "how strong the picture
match was" and "how well the 3-D points fit", and writes the pose. Everything
that used to be a hard-coded assumption about *this* warehouse and *this*
robot — sensor height, the height bands, the map's floor level, the lidar's
range, the rig calibration — is now measured from the map and the scan, so the
same file can be pointed at a different building. With every add-on switched
off, the file reproduces the production `gloc_pipeline_v2.py` byte for byte;
that identity is re-checked after every change.

**Production command (fast stack + map-agnostic flags, bias 0):**

```bash
.venv/bin/python tools/map_precompute.py --map map/prior_map.pcd \
    --calib scenarios/dev/A/000000/calib.json --out map/prior_map.profile.json   # once per map, ~10-30 s
.venv/bin/python tools/gloc_pipeline_v3.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/sub.txt --workers 8 \
    --band-z-shift --profile map/prior_map.profile.json --profile-bands stock --band-weights profile \
    --auto-sensor-height --z-source floor --range-from-calib --rig-calib --gravity-align \
    --crop-radius-m 25 --match-dist-m 0.3,0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 \
    --batch-bands --map-normals global --normals-cache out/normals_cache \
    --crop-index --preslice-bands --map-cache out/map_cache
```
(K = 3, λ = 0.3, lazy-K are the file's defaults since H28.) **FROZEN
2026-09-18 (H33)** as the fallback: guard `out/final/v3_dev.txt` (99.8787,
40/40, 0.78 s/scan); `--coarse-to-fine` dropped (H33: not exact on damaged
scans).

| where | score | SR@fine | mean e_t | s/scan (8 w, idle box) | source |
| --- | --- | --- | --- | --- | --- |
| dev 40, bias 0, fast stack (no agnostic flags) | 99.8814 | 40/40 | 3.24 mm | **0.45** warm / 1.08 cold | H31 |
| dev 40, agnostic stack, bias 0 | 99.8789 | 40/40 | 3.31 mm | ~0.9 | H26/H27 addendum |
| dev 40, agnostic stack + dev bias 0.002999 | 99.9421 | 40/40 | 1.51 mm | — | H27 addendum |
| dev 40, plain production (v2 flags) + bias | 99.9464 | 40/40 | 1.38 mm | — | H24 |
| dev-hell 600 (15 degraded sets), bias 0 | 92.82 mean | 0.917 | — | 1.24 (8 w, shared box) | H30 |
| rig moved up 0.3 m (GT-exact variant) | 99.8789 | 40/40 | 3.31 mm | — | H27 addendum |
| map rotated 90° and lifted 0.7 m | 99.8792 | 40/40 | 3.31 mm | — | H27 addendum |
| dev-hell, 15 scans × 15 sets, frozen command (H34) | 95.28 | 212/225 | 2.6–7.4 mm on found | 3.5 (3 w, shared box) | H34 |
| 100 fresh **synthetic** poses, our renderer (H35) | 95.36 | 94/100 | 12.2 mm median (renderer floor) | 4.2 (3 w, shared box) | H35 |
| shipped baseline, same 100 synthetic poses (H35) | 87.47 | 84/100 | 11.4 mm | 12.5 (5 w) | H35 |
| shipped baseline, same 225 dev-hell scans (H34) | 87.13 | 187/225 | 4.5–146 mm | 11.9 (5 w) | H34 |
| shipped baseline `bl_bbs`, same conditions | 97.7411 | 39/40 | — | 3.89 | H31 |

---

## 1. Block diagram

*The diagram shows the search as coarse-to-fine (the H26 speed option). The
frozen command runs the **full 0.25 m FFT search** at every heading instead
(with `--batch-bands`): H33 found the coarse pass drops weak peaks on
far-clipped scans. Everything after "top-K = 3 candidates" is unchanged.*

```
 INPUTS                       ONCE PER MAP (cached on disk, keyed by the map file's md5)
 ┌──────────────┐             ┌───────────────────────────────────────────────────────────┐
 │ prior_map.pcd│──────────▶  │ tools/map_precompute.py  → <map>.profile.json             │
 │  8.8 M points│             │   floor / ceiling planes, z-histogram → height bands,       │
 └──────────────┘             │   per-band block-CV → band weights, periods → NMS/K hints   │  ~10-30 s
                              │ --map-cache   → <md5>.shifted.f64.npy (map minus its min    │
                              │                 x/y corner, float64, memory-mapped)         │  ~5 s
                              │ --normals-cache → <md5>.normals_r0.5_nn10.f64.npy           │  ~16-25 s
                              │                 (one normal per map point, KNN 10)          │
                              └───────────────────────────────────────────────────────────┘
                                                        │
 PER WORKER (N = --workers, "spawn"; each runs _init_worker once)                ~6 s
 ┌───────────────────────────────────────────────────────────────────────────────────────┐
 │ map ← memmap of the cache (shared pages) or PCD parse (private copy)                  │
 │ 5 band grids at 0.25 m (rasterize_slice)  ──▶ kept as uint8 for exact local re-scoring│
 │ 5 band grids at 1.0 m  ──▶ demeaned real FFTs (precompute_map_fft) for the coarse pass │
 │ crop index: 5 m buckets over map x/y (build_crop_index)                               │
 │ normals ← memmap of the cache (or estimate once, save)                                │
 └───────────────────────────────────────────────────────────────────────────────────────┘
                                                        │
 PER SCAN (_run_one → run_scenario)
 ┌──────────────┐  --rig-calib      ┌──────────────────┐  --auto-sensor-height   ┌─────────────────────┐
 │ lidar.pcd    │──T_base_lidar───▶ │ scan in base     │──floor-plane fit──────▶ │ h = 0.995 m (dev)    │
 │ calib.json   │  --gravity-align  │ frame, gravity -z│  (estimate_sensor_height)│ sensor_z = h+floor_z │
 └──────────────┘                   └──────────────────┘                          └─────────────────────┘
        │                                                                                  │
        ▼   --band-z-shift: scan z += sensor_z  (the H24 frame fix)                        │
 ┌────────────────────────────── SEARCH (search_coarse_to_fine) ────────────────────────────────────┐
 │ for each of 120 headings (3° steps):                                                   ~2.3 s   │
 │   rotate scan → slice 5 height bands → rasterise at 1.0 m → correlate with the map's coarse FFTs │
 │   (--batch-bands: weighted sum in the Fourier domain, ONE inverse FFT per heading)              │
 │   keep the 10 strongest well-separated cells of that heading (nms_peaks)                        │
 │ keep the 60 strongest (heading, cell) pairs overall                                             │
 │ for each: exact re-score at 0.25 m in a ±8-cell window against the uint8 grids (direct_scores) │
 │ sort, greedy NMS at 2.5 m  →  top-K = 3 candidates (x, y, yaw, fft_score)                       │
 └─────────────────────────────────────────────────────────────────────────────────────────────────┘
        │
 ┌────────────────────────────── SELECTION + REFINEMENT (lazy-K loop) ──────────────────────────────┐
 │ rank 0 first. For a candidate:                                                                  │
 │   crop the map to a 25 m disc around it (crop_with_index)              ~0.02 s                  │
 │   slice its normals from the cache (or estimate on the crop)                                    │
 │   point-to-plane ICP, Geman-McClure kernel 0.02, window 0.3 m then 0.1 m (refine_pose) ~0.6 s   │
 │   blended = fft_pct + 0.3 · fitness                                                             │
 │ next candidate only if fft_pct_next + 0.3 > best blended so far  (exact; usually 1 refinement)  │
 └─────────────────────────────────────────────────────────────────────────────────────────────────┘
        │
 ┌──────────────────────────── OUTPUT ───────────────────────────────┐
 │ x + x_min − bias_x, y + y_min − bias_y, yaw, z = sensor_z          │
 │ T_map_base = T · R_g  (R_g = the gravity rotation, identity on dev) │
 │ submission line + sidecar (flags, per-scan time, peak RSS, fits)   │
 └───────────────────────────────────────────────────────────────────┘
```

---

## 2. Glossary (terms in the order they appear)

- **Pose** — where the robot is: x, y, z position and heading (yaw), written
  as a 3×4 matrix. The scorer uses the full 3-D position error (so z counts).
- **Scan / sensor frame** — the lidar's own coordinate system: origin at the
  lidar, z up, before anyone knows where the lidar is in the map.
- **Map frame** — the coordinate system the prior map is stored in and the
  answer must be given in.
- **`T_base_lidar`** — from `calib.json`: the fixed transform from the lidar
  to the robot's base. The answer wanted is the *base* pose. On the dev rig
  it is the identity (lidar = base).
- **BEV (bird's-eye view)** — a top-down image of a point cloud: divide the
  floor plan into square cells (0.25 m here); a cell is 1 if any point falls
  in it, else 0 ("occupancy grid").
- **Height band** — a horizontal slab of z (e.g. 0.96–3.51 m). Each band
  gets its own BEV, so floor, rack levels and ceiling are matched
  separately and then summed with weights.
- **Cross-correlation** — slide one image over another and, at every offset,
  add up where both are 1. High sum = good overlap. Doing this for every
  offset directly is slow; the **FFT** (Fast Fourier Transform) does all
  offsets at once in `O(N log N)`.
- **Demeaned** — the map grid has its mean subtracted before correlating so
  that empty regions do not score.
- **NMS (non-maximum suppression)** — when taking the best cells of a score
  surface, skip any cell within 2.5 m of one already taken, so the K
  candidates are different places, not the same bump three times.
- **Top-K** — the K best candidates kept for refinement (K = 3).
- **ICP (iterative closest point)** — start from a guess pose, pair each scan
  point with its nearest map point, solve for the small motion that best
  aligns the pairs, move, repeat (30 iterations max).
- **Point-to-plane** — the ICP variant that measures each pair's error as the
  distance from the scan point to the *plane* through the map point (using
  the map point's **normal**), not to the point itself. Converges far better
  on flat surfaces (racks, floor, walls).
- **Normal** — the unit vector perpendicular to the surface at a point,
  estimated from that point's neighbours.
- **KNN (k nearest neighbours)** — "the 10 map points closest to this one".
  `--normal-max-nn 10` fits each normal from its 10 nearest neighbours. The
  companion radius (0.5 m) is inert: 10 neighbours are always found well
  inside it.
- **Correspondence window / match distance** — the largest scan-to-map
  distance a pair may have to count in ICP (0.1 m). A **schedule** `0.3,0.1`
  runs ICP once with a 0.3 m window, then again from that pose with 0.1 m.
- **Robust kernel (Geman-McClure, GM)** — instead of "a pair counts fully
  or not at all", weight each pair by `1/(1 + (r/k)²)²`-style falloff of its
  residual r, with scale k = 0.02 m; large residuals fade out smoothly.
- **Fitness** — open3d's number for "fraction of scan points that found a
  map partner inside the window" (0–1).
- **Blend** — the selection score `fft_pct + λ·fitness`, where `fft_pct` is
  the candidate's search score divided by the best candidate's (1.0 for rank
  0) and λ = 0.3.
- **Lazy-K** — skip refining a candidate that cannot win: its best possible
  blend is `fft_pct + λ·1`, so if that is ≤ the best blend already seen, it is
  dropped without running ICP. Exact: the chosen answer is identical to
  refining all K.
- **Coarse-to-fine** — search at 1.0 m cells over the whole map, then
  re-score only the promising cells at 0.25 m. Exact because the fine step
  is a direct sum, not another FFT.
- **Profile** — `map_precompute.py`'s JSON of measured map facts (floor
  height, bands, weights, periods), keyed by the map file's md5 so it can
  never be used with the wrong map.
- **Cache / cold / warm** — results computed once per map and saved to disk.
  **Cold** = first run on a map (the computation happens inside the timing);
  **warm** = every later run (loaded from disk in ~1 s).
- **Memmap (memory-mapped file)** — the OS maps a file into memory on
  demand; several worker processes reading the same file share one physical
  copy instead of each holding 211 MB.
- **RSS** — resident set size, the physical memory a process is using.
- **Byte-identical** — the output file is identical to the last byte. The
  guard used throughout: a change that claims to be "exact" must pass it.

---

## 3. Inputs and frames

- **Scan** `lidar.pcd`: ~57k points (32 beams × 1800 azimuths, 70 m range),
  in the sensor frame, sensor 1.0 m above the floor on the dev rig.
- **Map** `prior_map.pcd`: 8,803,272 points, xyz + normals (normals are
  ignored; we estimate our own), 161 × 98 m, z −0.06 … 12.19 m; floor
  surface at +0.005 m, roof deck 11.75–12.0 m holding 34 % of all points.
- **Calib** `calib.json`: `T_base_lidar` (identity on dev), `gravity_in_base`
  (0, 0, −9.81), lidar range 70 m.
- **The z-frame band bug (H24).** The stock baseline slices the scan into
  height bands using the *map's* band edges, but the scan's z is measured
  from the sensor, 1 m above the floor: every band boundary was applied 1 m
  too low. Our earlier "better" band weights `[1,2,2,1,1]` were only
  compensating for that. `--band-z-shift` adds the sensor height before
  banding; with the stock weights `[1,1,1,2,2]` that alone is worth +1.75
  points on dev (99.8535 → the alias 000014 is fixed). ICP is not shifted —
  it gets the raw scan and an initial z equal to the sensor height.

---

## 4. Stage by stage

### 4.1 Frames first: `--rig-calib`, `--gravity-align` (H30, `load_calib`, `rig_align`)

The scan is moved into the base frame (`p_base = R·p + t` from
`T_base_lidar`) and rotated so gravity points straight down. The rotation
`R_g` is remembered and multiplied back into the answer:
`T_map_base = T_map_aligned · R_g`. On the dev rig both are identities, so
the output is byte-identical with the flags on or off (checked on all 40
scans). Without them, a different rig would return the *lidar* pose and a
tilted rig would break the planar search. GT-exact variants (`rigT`: a 90°,
0.5 m offset lidar; `roll3`: a 3° roll) exist under `out/variants/` and are
the pending test.

### 4.2 Sensor height from the scan: `--auto-sensor-height` (H26, `estimate_sensor_height`)

Among returns below the sensor and within 12 m, take the lowest 2 cm z-slab
that holds ≥ 20 % of the densest slab's count (the floor is the *lowest*
dense slab; a loaded shelf can be denser but nothing lies below the floor),
fit a plane by least squares to the points within 5 cm of it, refit within
3 cm. Accept if the plane is horizontal (|n_z| ≥ 0.98) and has ≥ 300
inliers — an absolute count, because the *fraction* of below-sensor returns
that are floor depends on the rig height itself (an earlier fraction guard
wrongly rejected 9/40 scans of a raised rig). ~50 ms, deterministic.

Measured: dev 0.9945 m mean (0.992–0.995), tilt ≤ 0.04°; the same scans
shifted down 0.3 m → 1.2946 m; zero fallbacks. The map's own floor sits at
+0.005 m (profile `floor_z`), so `sensor_z = h + floor_z = 0.9997`. That
value is the band shift, ICP's starting z and (`--z-source floor`) the
output z. Why not ICP's own z? Measured 2 mm off on dev vs 0.6 mm for the
floor fit; and why floor + profile rather than the floor fit alone: without
`floor_z` the 5 mm map-floor offset costs 0.11 points (99.7663 vs 99.8795).

### 4.3 Rasterisation and bands (`rasterize_slice`, `build_slice_bands`, profile)

Each band's BEV is a float32 grid of 0/1 at 0.25 m. Two fixes over the
stock code: cell index by `floor()` instead of truncation toward zero (the
stock version put −0.1 m and +0.1 m in the same cell; H7), and a real-valued
FFT with padding to a fast length (H7; byte-identical poses, ~5× faster).

**Bands.** Stock: five fixed fractions of the map's z-extent (0–1/12,
1/12–3.5/12, 3.5/12–6.5/12, 6.5/12–9.5/12, 9.5/12–1). With `--profile` they
can instead be read off the map's z-histogram (`--profile-bands auto`: 7
bands cut at density troughs). **Weights.** Stock `[1,1,1,2,2]`; with
`--band-weights profile` they are proportional to each band's *block
coefficient of variation* (how much the band's occupancy varies between 5 m
blocks — floor and roof deck are almost uniform, CV 0.02, and carry little
position information; the sparse structure above the racks has CV 1.5). On
dev the profile weights `[0.573, 0.908, 1.51, 3.436, 0.573]` score 99.8817
vs 99.8811 stock and the 7 derived bands 99.8809 — neutral here, but they
exist without hand-tuning on a new map. `--preslice-bands` slices the scan
into bands once per scan instead of once per heading (identical grids).

### 4.4 The search (`search_coarse_to_fine`, or `search_topk` when off)

For each of 120 headings (3° apart) the scan is rotated, rasterised per
band, and correlated with the map's precomputed, demeaned FFT per band; the
five band scores are summed with the band weights. The heading whose best
cell scores highest wins, and the K best well-separated cells of its surface
are the candidates. The query grid covers the lidar range (± 75 m by
default, capped by the map size: 39.4 m on dev — `--extent-cap` exposes
this; see §9).

**Coarse-to-fine (H26, exact).** The full 0.25 m map correlation at 120
headings costs ~6 s per scan on this small map and grows with map area. The
coarse pass rasterises at 1.0 m (16× fewer cells), keeps 10 NMS peaks per
heading, then the 60 strongest (heading, cell) pairs overall, and re-scores
each *exactly* at 0.25 m in a ±8-cell window: `direct_scores` sums
`grid[cell] − mean` over the query's occupied cells — the same quantity the
FFT computes, without the FFT (max |difference| 1.2e-4 vs the FFT surface).
Result: byte-identical poses on dev, 6.4 → 2.3 s per search. Each candidate
keeps its own yaw. **Batch bands (H26):** the inverse FFT is linear, so the
five band products are summed in the Fourier domain and inverted once —
byte-identical, 6.4 → 4.6 s alone.

**NMS radius 2.5 m, K = 3.** The radius keeps candidates in different bays;
K = 3 was the stress-suite optimum (H20: +1 scenario over K = 5 under
damage, and 40 % cheaper). The profile offers `nms_radius_m` (1.5) and
`k_suggested` (10) from the map's self-similarity periods — built, not yet
evaluated.

### 4.5 Selection: the blend, λ = 0.3, lazy-K

The search alone misses exactly one dev scenario (000014): its true bay is
the *second* peak, 0.53 % below an identical-looking bay 110 m down the aisle
(H0 diagnosis: "selection, not search"). Refining the top-K with ICP and
ranking by fitness alone fails (H3, fitness is not a ranker); a *blend*
`fft_pct + λ·fitness` works (H5: 99.49 at λ = 1.37 on the old refiner).
After the z-frame fix dev has no aliases left and every λ in [0, 10] gives the
byte-identical answer (H17/H20); λ matters under damage: on the ten-test
stress suite λ = 0.3 recovers +5 scenarios and loses none (H19), λ = 3
recovers more but starts losing compound sets (H22). Adopted: **K = 3,
λ = 0.3** (H28).

**Lazy-K (H27, exact).** Fitness ≤ 1, so a candidate whose `fft_pct + 0.3`
cannot beat the best blend so far is skipped before its crop and ICP. On
dev-hell 153 of 160 refinements are skipped at λ = 0.3; at λ = 0 all 160
(the answer is then always rank 0). Output byte-identical to refining all K.

### 4.6 Refinement: point-to-plane ICP (`refine_pose`)

- **Crop 25 m** (H8/H15): the map disc handed to ICP. 5 → 10 → 25 m each
  helped; 50 m gave +0.011 for 2.5× the time. `--crop-index` (H30) finds the
  disc through 5 m buckets instead of a pass over all 8.8 M points — same
  points, same order, identical output.
- **Normals from 10 neighbours** (H14): `max_nn 10` beat 30 and 100 after
  bias correction (a smaller neighbourhood follows the rack faces more
  closely); the radius parameter never binds. `--map-normals global` (H30)
  estimates the normals once for the whole map (every point sees its true
  neighbourhood, including at what would be a crop edge) and slices them per
  crop from a float64 cache. It is a numerical tie with per-crop estimation
  (99.8814 vs 99.8811; cache hit ≡ miss byte-for-byte), and removes ~36–45 %
  of refinement time.
- **Geman-McClure kernel, scale 0.02 m** (H9): replaces the hard in/out cut
  with a graded weight; found while explaining the "cliff" below match 0.1.
  +0.005 on dev and the kernel that survived the stress suite.
- **Match window 0.1 m, schedule 0.3,0.1** (H8, H26): 0.1 is the dev
  optimum (dev scans sit ~40 mm from the map). When the search grid moves
  (rotated map, a different band split) the peak can be one 0.25 m cell off,
  and a 0.1 m window then strands ICP (fitness 0.39, 263 mm error, seen three
  times in H26). The `0.3,0.1` schedule absorbs it at −0.0006 on dev; it is
  part of the agnostic configuration.
- Rejected refinement ideas, all measured (H10/H11/H14): a hand-written
  solver with 3-DoF, normal-space or band weights, symmetric objective,
  IRLS kernels (null or worse; removed from this file in H30), voxel
  down-sampling (better raw score, worse after bias correction, 488/600
  split-half — below the bar).

### 4.7 Output

`x + x_min − bias_x`, `y + y_min − bias_y`, yaw, `z = sensor_z`, composed
with `R_g`. **Bias**: every refiner lands ~+3.0 mm in map x on all 40 dev
scenarios (sign consistent 40/40) — the map's frame is offset from the
ground-truth frame (H12; the co-worker measured 0.002998 independently).
`--bias-x-m 0.002999` is worth +0.06 on dev and **must be 0 on any other
map** (it cannot be re-fitted without ground truth). The sidecar
`<out>.meta.json` records every flag, per-scan times, the floor fits, lazy-K
skips, cache hits and peak RSS.

---

## 5. What is precomputed, where, and what it costs

| item | when | what | size | cost | exactness |
| --- | --- | --- | --- | --- | --- |
| map profile | once per map (`map_precompute.py`) | floor/ceiling planes, z-histogram + bands, block-CV weights, periods, NMS/K hints, nn spacing | 30 KB JSON, md5-guarded | 8–31 s | analysis only |
| map cache `--map-cache` | once per map, by the parent | shifted float64 map as `.npy`, memory-mapped by every worker | 211 MB (24 B/pt) | ~5 s | byte-identical |
| normals cache `--normals-cache` | once per map, by the workers (first run) | one float64 normal per map point, KNN 10 | 211 MB | ~16–25 s | hit ≡ miss; tie vs per-crop |
| band grids + coarse FFTs | once per worker (`_init_worker`) | five 0.25 m uint8 grids (645 × 394), five 1.0 m demeaned FFTs | ~10 MB | ~1.2 s (+ 4 s map parse without the cache) | byte-identical |
| crop index | once per worker | 5 m buckets over map x/y | ~70 MB (index arrays) | ~1 s | identical |

**Cold vs warm (H31, idle box, 8 workers, dev 40):** cold 1.08 s/scan, warm
0.45 s/scan. The 0.63 s difference × 40 scans ≈ 25 s is the one-off normals
estimate plus the cache write. Today all 8 workers compute the normals at the
same time on a cold start (the file is only shareable once written), which is
why the cold single-process peak is 1.74 GB (the estimate's KD-tree) against
0.97 GB warm; the CPU cost is duplicated 8×. A parent-side pre-compute step
would remove that (listed in §9). On a large eval set the cold delta vanishes
(it is per map, not per scan).

---

## 6. Map-agnostic behaviour: what was hardcoded and what replaces it

| constant | old value | what breaks | now |
| --- | --- | --- | --- |
| sensor height | 1.0 m literal | any other rig: band shift, ICP z and output z wrong (300 mm on every scan = 89.49) | floor fit per scan + profile floor_z (99.77 on the raised rig; = dev) |
| band edges | fixed fractions of z-extent | a 4 m hall gets meaningless bands | profile bands (histogram troughs) |
| band weights | `[1,1,1,2,2]` | hand-set | profile block-CV weights |
| map floor at z ≈ 0 | implicit | a map with another z origin | profile floor_z (rotated + 0.7 m map: 75.46 with 0/40 → 99.88) |
| query extent 75 m | literal | another lidar | `--range-from-calib` (calib range + 5) |
| `T_base_lidar`, gravity | ignored | another rig returns the wrong frame | `--rig-calib`, `--gravity-align` |
| map-frame bias | 0.002999 | wrong on any other map | 0 by default |
| worker count | 8 | OOM on a big map | `--workers auto` (60 % of cores, bounded by RAM / per-worker footprint) |
| threads | whatever the host does | 3× oversubscription | pinned to 1 per worker inside the file |

Verified GT-exact variants (H26/H27 addendum): rig raised 0.3 m → 99.8789;
map rotated 90° and lifted 0.7 m → 99.8792; both equal dev's 99.8789 with
the same flags. Built, not yet run: `rigT`, `roll3`, `room` (20 m box, 5
scenarios, 0.2 M points), `strip` (1×8 tile, 780 × 98 m, 70 M points).

---

## 7. Numbers

**Dev-hell, identical corrected search, bias 0 (H30):** p2plane (this file)
vs GICP per set — SR@fine is identical on all 15 sets (every miss is a
search miss); GICP is more accurate on 14/15.

| set | v3 | SR | e_t | gicp_v2 | SR | e_t |
| --- | --- | --- | --- | --- | --- | --- |
| 01 dropout60 | 99.8814 | 1.000 | 3.2 mm | 99.8959 | 1.000 | 2.8 mm |
| 02 sector180 | 99.4499 | 1.000 | 15.5 | 99.6984 | 1.000 | 8.3 |
| 03 ceiling16 | 97.9477 | 0.975 | 118 | 98.1458 | 0.975 | 113 |
| 04 floor8 | 99.6346 | 1.000 | 10.3 | 99.8959 | 1.000 | 2.8 |
| 05 far12m | 56.7234 | 0.475 | 7163 | 56.7351 | 0.475 | 7163 |
| 06 near8m | 99.6602 | 1.000 | 9.5 | 99.8961 | 1.000 | 2.8 |
| 07 ring_decimate4 | 97.9826 | 0.975 | 117 | 98.1362 | 0.975 | 113 |
| 08 az_decimate4 | 99.6509 | 1.000 | 9.8 | 99.8977 | 1.000 | 2.6 |
| 09 noise30mm | 99.8607 | 1.000 | 3.8 | 99.8842 | 1.000 | 3.1 |
| 10 dropout30+sector135 | 99.3491 | 1.000 | 18.2 | 99.8666 | 1.000 | 3.5 |
| 11 dropout40+sector180 | 95.3290 | 0.950 | 2577 | 95.6086 | 0.950 | 2571 |
| 12 ring4+noise30 | 98.1202 | 0.975 | 114 | 98.0883 | 0.975 | 114 |
| 13 far12+sector135 | 54.6680 | 0.450 | 11816 | 54.6852 | 0.450 | 11819 |
| 14 dropout30+sector135+ceiling12 | 99.1951 | 1.000 | 21.4 | 99.8658 | 1.000 | 3.5 |
| 15 dropout40+sector180+floor8 | 94.9169 | 0.950 | 2587 | 95.5597 | 0.950 | 2572 |
| **mean** | **92.8246** | 0.917 | | **93.0573** | 0.917 | |

The 18–21 mm on found scans in the compound sets is the 0.1 m single window
(the H30 lanes ran v3 at match 0.1); the `0.3,0.1` schedule is expected to
close part of it — not yet measured on dev-hell.

**Equal conditions (H31, idle box, 8 workers each, one at a time, dev 40, bias 0):**

| method | score | SR | s/scan | CPU-s/scan | peak RSS 1 process | tree |
| --- | --- | --- | --- | --- | --- | --- |
| shipped `bl_bbs` (as shipped) | 97.7411 | 0.975 | 3.89 | 26.1 | 907 MB | 6.3 GB |
| **v3 fast, warm** | 99.8814 | 1.000 | **0.45** | **2.5** | 970 MB | 8.0 GB |
| v3 fast, cold | 99.8814 | 1.000 | 1.08 | 2.5 | 1744 MB | 14.7 GB |
| gicp_v2 fast, warm | 99.9082 | 1.000 | 0.62 | 3.6 | 1177 MB | 8.8 GB |

**Byte-identity guards on record:** flags-off ≡ `gloc_pipeline_v2.py`
(twice, H26; again after the H30 pruning); `--batch-bands`,
`--coarse-to-fine 60`, `--rig-calib`, `--gravity-align`, `--map-cache`,
`--crop-index`, `--preslice-bands`, lazy-K: each ≡ off on all 40 dev scans.

---

## 8. Design decisions register

| decision | alternative tried | evidence | verdict |
| --- | --- | --- | --- |
| floor-index rasterisation + real FFT | stock truncation / complex FFT | byte-identical poses, ~5× faster (H7) | adopted |
| fix the frame (`--band-z-shift`), keep stock weights | compensating weights `[1,2,2,1,1]` | same dev score by the wrong mechanism; collapses when the frame changes (H24) | frame fix adopted, weights retired |
| blend `fft_pct + λ·fitness` | fitness as ranker; gated override; hedging | fitness alone fails (H3), gated override brittle (H4), hedging 79.00 (H1) | blend adopted |
| K = 3, λ = 0.3 | K 1/5/7/10; λ 0…30 | stress suite: λ 0.3 = +5/−0, K 3 = +1; K 1 = +0/−5 (H19–H22) | adopted (H28) |
| lazy-K | refine all K | byte-identical, 153–160/160 skipped (H27) | adopted |
| coarse-to-fine + batch bands | full 0.25 m FFT | byte-identical, 6.4 → 2.3 s (H26) | adopted |
| crop 25 m | 5…50 m | 97 % of the 5 → 50 gain at 2.7× the time (H15) | adopted |
| KNN 10 normals | 30, 100 | best bias-corrected error (H14) | adopted |
| GM kernel 0.02 | none, Tukey, Huber, Cauchy | +0.005 dev, survives damage (H9, H16–H22) | adopted |
| match 0.1 (+ 0.3,0.1 schedule when the grid moves) | 0.05…1.0, 0.3 alone | cliff below 0.075; 0.3 only helped on the synthetic set (H8, H15, H26) | 0.1; schedule in the agnostic stack |
| global normals cache | per-crop estimate | tie (99.8814 vs 99.8811), −36–45 % refinement time (H30, co-worker C10) | adopted |
| bias 0.002999 on dev, 0 elsewhere | fit y too; drop it | 40/40 sign-consistent, +0.06; y insignificant (H12) | dev-only calibration constant |
| no hedging (weight 1 on rank 0) | 3 hypotheses | 79.00 with an untuned gate; nothing to tune on after the frame fix (H1) | off; evaluator planned |
| no camera | edge re-ranking, item catalogue | no gain on dev (H2, H13) | off |
| refiner: GICP over p2plane | this file | dev-hell same search: GICP 14/15 sets, identical SR (H30) | this file is the fallback |

---

## 9. Known limits and what is not yet verified

- The query extent is still capped at `min(L, W)/2.5` (39.4 m of the 70 m
  scan on dev; 16 m on a 1000 × 40 m greenhouse row) — `--extent-cap
  max|none` exists, effect unmeasured.
- The coarse cell is fixed at 1.0 m; on a kilometre map the coarse grid
  should be chosen from the map extent (planned: `cell = max(1 m,
  extent/256)`).
- `--profile-nms`, `--profile-k`, the 7 derived bands and the CV weights
  are neutral on dev and untested under damage.
- Cold start duplicates the normals estimate in every worker (parent-side
  precompute planned).
- Far-clip scans (fog, short-range sensor) are the dominant failure family
  for every method (~70 % fundamental ambiguity, H29); a detected-far-clip
  fallback is prototyped, not integrated.
- Hedging (up to three weighted hypotheses) is off; an offline evaluator on
  the degraded packs is planned before any rule is adopted.

---

## 10. Running and verifying

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1  # the file also does this itself
# identity guard: flags off == production v2 (bias 0)
.venv/bin/python tools/gloc_pipeline_v3.py --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/v3_off.txt --workers 8 \
    --band-z-shift --band-weights legacy --match-dist-m 0.1 --crop-radius-m 25 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02
cmp out/v3_off.txt out/h30/dev/off.txt && echo IDENTICAL           # 99.8811
# fast stack (same poses except the normals tie)
... same + --lazy-k --coarse-to-fine 60 --batch-bands --crop-index --preslice-bands --map-cache out/map_cache \
    --map-normals global --normals-cache out/normals_cache            # 99.8814, 0.45 s/scan warm
# score
.venv/bin/python tools/icp_metrics.py --submission out/v3_off.txt --gt scenarios/dev/gt/A.txt
```
Full command set: `cmds.md` §15–§20. Experiment log: `docs/EXPERIMENTS.md`
H24–H31. Design of the agnostic layer: `docs/MAP_AGNOSTIC.md`.
