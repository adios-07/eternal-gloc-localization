# `tools/gloc_pipeline_gicp_v2.py` — the GICP pipeline, explained end to end

*Companion to `PIPELINE_V3_POINT_TO_PLANE.md` (same search half; this file
differs in the refinement). Written 2026-09-17 from a full read of the file
(~1,050 lines) and `docs/EXPERIMENTS.md` H14, H25, H27–H31. Every number
names the experiment it comes from. This is the refiner chosen for the
submission (H30 decision run).*

## 0. What it is, in one paragraph

*Final file: `tools/final_gicp_pipeline.py` is a byte-identical copy of this pipeline, frozen 2026-09-18 (H33); cold-start cost on a new map ≈ 36 s once (profile + caches), then 0.97 s/scan warm at 8 workers.*

Same front half as v3: the scan and the whole map become top-down occupancy
pictures per height band, a Fast-Fourier-Transform correlation at 120
headings finds where the scan fits best, and the three best well-separated
places are kept. The back half differs: instead of point-to-plane ICP with a
single surface normal per map point, it runs **Generalized ICP (GICP)** —
every scan point *and* every map point carries a small 3×3 **covariance**
(the shape of its neighbourhood: flat like a shelf face, thin like a post,
blob-like on a pallet), and the alignment weighs each pair by both shapes.
It converges closer to the rack faces than point-to-plane (cross-aisle error
0.67 vs 0.94 mm on dev) at the price of needing a two-stage window schedule
(0.3 m then 0.1 m) to reach its basin. The H27 speed-ups made it the faster
of our two refiners (0.62 s/scan warm, 8 workers) with identical poses, and
the H30 map-agnostic flags make it independent of the rig and the map frame.
With every add-on off, the file is byte-identical to `gloc_pipeline_gicp.py`
(the H25 dev best).

**Production command (fast stack + map-agnostic flags, bias 0):**

```bash
.venv/bin/python tools/map_precompute.py --map map/prior_map.pcd \
    --calib scenarios/dev/A/000000/calib.json --out map/prior_map.profile.json   # once per map
.venv/bin/python tools/gloc_pipeline_gicp_v2.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/sub.txt --workers 8 \
    --band-z-shift --profile map/prior_map.profile.json --profile-bands stock --band-weights profile \
    --auto-sensor-height --z-source floor --range-from-calib --rig-calib --gravity-align \
    --crop-radius-m 25 --match-dist-m 0.3,0.1 --gicp-cov raw --gicp-knn 10 \
    --map-cov global --cov-cache out/cov_cache --batch-bands \
    --crop-index --preslice-bands --map-cache out/map_cache
```
(K = 3, λ = 0.3, lazy-K are defaults since H28.) **FROZEN 2026-09-18 (H33):**
this is the final submission configuration; file hash in
`out/final/FROZEN_MD5.txt`, guard `out/final/gicp_v2_dev.txt` (99.9053,
40/40, 0.96 s/scan). `--coarse-to-fine` was removed from the command after
H33 showed it loses weak peaks on far-clipped scans (3/5 vs 4/5 found on the
far-clip sets); the full 0.25 m search costs 0.95 vs 0.62 s/scan on dev.

| where | score | SR@fine | mean e_t | s/scan (8 w, idle box) | source |
| --- | --- | --- | --- | --- | --- |
| dev 40, bias 0, fast stack (z-shift, stock weights) | 99.9082 | 40/40 | 2.45 mm | **0.62** warm / 1.27 cold | H31 |
| dev 40, agnostic stack, bias 0 | 99.9053 | 40/40 | 2.53 mm | ~2.0 (3 w) | H27 addendum |
| dev 40, agnostic stack + dev bias 0.002237 | **99.9474** | 40/40 | 1.33 mm | 2.0 | H27 addendum |
| dev 40, H25 headline (old band hack search) + bias | 99.9535 | 40/40 | 1.16 mm | — | H25 |
| dev-hell 600 (15 degraded sets), bias 0 | **93.06** mean | 0.917 | — | 1.00 (8 w, shared box) | H30 |
| rig raised 0.3 m (GT-exact variant) | 99.9052 | 40/40 | 2.53 mm | — | H27 addendum |
| map rotated 90° and lifted 0.7 m | 99.9058 | 40/40 | 2.52 mm | — | H27 addendum |
| dev-hell, 15 scans × 15 sets, frozen command (H34) | **95.29** | 212/225 | 2.2–6.9 mm on found | 3.2 (4 w, shared box) | H34 |
| 100 fresh **synthetic** poses, our renderer (H35) | 95.35 | 94/100 | 12.1 mm median (renderer floor) | 4.4 (4 w, shared box) | H35 |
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
 │ prior_map.pcd│──────────▶  │ tools/map_precompute.py → <map>.profile.json               │  ~10-30 s
 │  8.8 M points│             │ --map-cache  → <md5>.shifted.f64.npy (memory-mapped map)    │  ~5 s
 └──────────────┘             │ --cov-cache  → <md5>.raw_knn10.f32.npy: one 3x3 covariance │  ~25-47 s
                              │   per map point from its 10 nearest neighbours, stored as  │
                              │   6 float32 (the symmetric upper triangle), 211 MB          │
                              └───────────────────────────────────────────────────────────┘
                                                        │
 PER WORKER (_init_worker, once)                                                   ~6 s
 ┌───────────────────────────────────────────────────────────────────────────────────────┐
 │ map ← memmap of the cache (shared) or PCD parse (private)                             │
 │ five 0.25 m band grids (uint8) for exact re-scoring; five 1.0 m grids → demeaned FFTs │
 │ crop index (5 m buckets); covariances ← memmap of the cache (or estimate once, save)   │
 └───────────────────────────────────────────────────────────────────────────────────────┘
                                                        │
 PER SCAN (_run_one → run_scenario)
 ┌──────────────┐  --rig-calib      ┌──────────────────┐  --auto-sensor-height    ┌─────────────────────┐
 │ lidar.pcd    │──T_base_lidar───▶ │ scan in base     │──floor-plane fit───────▶ │ h = 0.995 m (dev)    │
 │ calib.json   │  --gravity-align  │ frame, gravity -z│                          │ sensor_z = h+floor_z │
 └──────────────┘                   └──────────────────┘                          └─────────────────────┘
        │  --band-z-shift: banding copy gets z += sensor_z
 ┌────────────────────────────── SEARCH (identical to v3) ──────────────────────────────────────────┐
 │ 120 headings × 5 bands at 1.0 m → FFT correlation (one inverse FFT per heading, --batch-bands)   │
 │ 10 NMS peaks per heading → 60 strongest overall → exact 0.25 m re-score in ±8 cells       ~2.3 s │
 │ → greedy NMS 2.5 m → top-K = 3 candidates (x, y, yaw, fft_score)                                 │
 └─────────────────────────────────────────────────────────────────────────────────────────────────┘
        │
 ┌────────────── scan covariances once per scan (make_scan_pcd, KNN 10, ~0.07 s) ─────────────────┐
 │                                                                                                │
 │ SELECTION + REFINEMENT (lazy-K loop, rank 0 first):                                            │
 │   crop the map to a 25 m disc (crop_with_index)  →  slice its covariances from the cache       │
 │   (crop_map_pcd; unpack 6 float32 → 3x3 float64)                                               │
 │   GICP stage 1: window 0.3 m, ≤30 iterations, from (x, y, yaw, sensor_z)   ─┐ refine_pose_gicp │
 │   GICP stage 2: window 0.1 m, ≤30 iterations, from stage 1's pose          ─┘  ~0.6-0.9 s      │
 │   blended = fft_pct + 0.3 · fitness                                                            │
 │   next candidate only if fft_pct_next + 0.3 > best blend so far (exact)                        │
 └────────────────────────────────────────────────────────────────────────────────────────────────┘
        │
 ┌──────────────────────────── OUTPUT ───────────────────────────────┐
 │ x + x_min − bias_x, y + y_min − bias_y, yaw, z = sensor_z          │
 │ T_map_base = T · R_g  (gravity rotation; identity on dev)          │
 │ submission line + sidecar (flags, times, RSS, cache hit, fits)     │
 └───────────────────────────────────────────────────────────────────┘
```

---

## 2. Glossary

Shared terms (BEV, band, FFT correlation, demeaned, NMS, top-K, blend,
lazy-K, coarse-to-fine, profile, cache/cold/warm, memmap, RSS,
byte-identical, `T_base_lidar`, fitness) are defined in
`PIPELINE_V3_POINT_TO_PLANE.md` §2. The ones specific to this file:

- **ICP** — iterative closest point: from a starting pose, pair each scan
  point with its nearest map point (within a window), solve the small
  motion that best aligns the pairs, move, repeat.
- **Covariance (of a point's neighbourhood)** — take a point's k nearest
  neighbours, subtract their mean, and form the 3×3 matrix of how they
  spread in x, y, z and jointly. Its three eigenvalues say how the
  neighbourhood is shaped: two large and one tiny = a flat surface (the
  tiny direction is the normal); one large = a line or edge; three similar
  = a blob. It is a normal *plus* how much to trust it in every direction.
- **KNN 10 covariance** — that matrix from the 10 nearest neighbours
  (`--gicp-knn 10`). On the dev map 10 neighbours span about 0.10 m
  (median point spacing 0.056 m), so the covariance describes a ~10 cm patch.
- **GICP (Generalized ICP, Segal et al. 2009)** — ICP where the error of a
  pair is measured in the metric `(C_map + R·C_scan·Rᵀ)⁻¹` built from both
  points' covariances. A pair of two flat patches is only penalised
  *across* the surface, not along it — "plane-to-plane". Point-to-plane is
  the special case where the scan covariance is ignored.
- **Raw vs plane covariance model** — `--gicp-cov raw` feeds the empirical
  KNN covariances to open3d as they are (what we ship). `plane` estimates
  normals instead and lets open3d build each covariance as
  `R·diag(ε,1,1)·Rᵀ` (the textbook model). With raw covariances open3d
  never applies ε — `--gicp-epsilon` is inert there (measured bit-identical
  for 1e-4…1e-1, H25).
- **Mahalanobis residual** — GICP's per-pair error is scaled by the
  covariances, so it is not in metres. That is why a robust kernel tuned in
  metres (GM 0.02) does not transfer, and why every kernel tried was dead
  (H25).
- **Window schedule `0.3,0.1`** — GICP is run twice per candidate: a 0.3 m
  correspondence window to *reach* the basin (the search peak can sit a
  full 0.25 m cell away along the aisle), then 0.1 m to *settle*. With a
  single 0.1 m window three to four dev scans never leave their starting
  cell (H25: 99.29).
- **`--map-cov crop | global`** — estimate map covariances on each 25 m crop
  (a point at the crop edge sees a one-sided neighbourhood) or once on the
  whole map and slice per crop. Measured a numerical tie (99.9083 vs
  99.9094, 248/600 paired splits); `global` is what makes the cache possible.
- **Packed cache** — a 3×3 symmetric matrix has 6 distinct numbers; the
  cache stores those as float32 (24 B/point, 211 MB) and expands to 3×3
  float64 only for the crop being refined. Checked: cache hit ≡ cache miss
  ≡ in-memory estimate, byte for byte (H27).

---

## 3. Inputs and frames

Identical to v3 §3: scan in the sensor frame (~57k points), map 8.8 M
points with floor at +0.005 m, `calib.json` with `T_base_lidar` (identity on
dev) and gravity. The z-frame band bug (H24) and its fix `--band-z-shift`
apply unchanged: the *banding copy* of the scan is lifted by the sensor
height; GICP gets the raw scan with the sensor height as its initial z.

---

## 4. Stage by stage

### 4.1–4.5 Frames, sensor height, bands, search, selection

Same code and same evidence as v3 §4.1–4.5 (`load_calib`, `rig_align`,
`estimate_sensor_height`, `rasterize_slice`, `search_coarse_to_fine` /
`search_topk`, `nms_peaks`, the blend with K = 3, λ = 0.3, lazy-K). Two
GICP-specific facts about selection:

- Lazy-K at λ = 0.3 skips 153 of 160 refinements on dev (36 scans refine
  only rank 0; 5 alias-prone scans refine 2–5), byte-identical to refining
  all K (H27). At λ = 0 it skips all 160.
- The H30 decision run showed the search decides *who is found* for both
  refiners identically (same 33 misses out of 400 on the degraded sets); the
  refiner only decides *how accurately*.

### 4.6 Refinement: Generalized ICP (`make_scan_pcd`, `crop_map_pcd`, `refine_pose_gicp`)

**Scan side, once per scan.** The scan's 57k points get their KNN-10
covariances (`estimate_covariances`, ~0.07 s). They are pose-independent
(open3d rotates them with the current transform), so this is done once, not
per candidate.

**Map side, per candidate.** The 25 m disc around the candidate (0.8–1.0 M
points on the dev map) is taken through the 5 m bucket index
(`crop_with_index`, identical point set and order to the plain radius mask),
and its covariances are sliced from the memory-mapped cache and unpacked
(6 float32 → 3×3 float64). Without the cache each crop would re-estimate
0.8–1.0 M covariances at ~1.25 s (idle) to 4.4 s (loaded) — 45 % of the
whole scan's time in H27's profile, repeated for the same map points on
every candidate of every scan.

**Solve.** `registration_generalized_icp` from open3d with
`TransformationEstimationForGeneralizedICP`, 30 iterations max per stage
(stage 1 converges by iteration 10 — poses at 10/20/30 are identical, H27),
window 0.3 m then 0.1 m, no robust kernel. Returns x, y, yaw, fitness and
the refined z (used only with `--z-source icp`).

**Why these choices (H14 → H25):**

| choice | measured | verdict |
| --- | --- | --- |
| H14's first GICP port (KNN 20, single 0.1 m window) | 99.6555 — 3 scans parked at their starting cell | rejected then; the *window*, not GICP, was the problem |
| single window 0.3 | 99.8518 | reaches the basin, does not settle |
| **schedule 0.3 → 0.1, raw KNN 10** | **99.9094** bias 0; **99.9535** with bias 0.002237; LOO-corrected 1.171 mm; 593/600 paired split-half wins vs the p2plane champion | adopted |
| KNN 20 / 30 / 50 | 2.415 mm → worse with more neighbours (KNN 10 best after bias correction) | 10 |
| plane model, ε 1e-3 | raw score 99.9143 (higher) but worse corrected error 1.251 mm and 495/600 | rejected: it absorbs the map offset instead of measuring it |
| robust kernels (GM 0.02; 0.5, 1, 2) | 2–9 gross misses at every scale | dead — the kernel down-weights exactly the large along-aisle residuals the wide stage exists to use |
| voxel down-sample 0.06 / 0.12 | 449/600, 132/600 | on the shelf: raw score up, corrected error down/up, below the bar |
| three-stage schedules 0.5,0.2,0.1 / 0.3,0.15,0.1 | paired ties (333–361/600) | any ≥ 0.3 m first stage is enough |
| `--map-cov global` | tie, 248/600; halves refinement time | adopted for the cache |
| `--gicp-cov-radius profile` (Hybrid, radius 3 × point spacing = 0.169 m) | 99.6504, 3 gross misses, 0/600 | rejected: a radius cap starves sparse regions of neighbours |

**Where GICP's gain comes from (H25 final):** both refiners are
bias-corrected, so the along-aisle component is the same (0.76 vs 0.80 mm);
GICP's entire improvement is **cross-aisle, |dy| 0.941 → 0.673 mm**: the
scan side carries its own plane, so a scan point's own local surface, not
just the map's, decides the residual, and the scan's rack faces are exactly
what a single map normal fits worst.

### 4.7 Output

As v3 §4.7. The dev bias for this refiner is **0.002237 m** (smaller than
p2plane's 0.002999 because GICP's own minimum sits closer to the truth);
0 on any other map.

---

## 5. What is precomputed, where, and what it costs

| item | when | what | size | cost | exactness |
| --- | --- | --- | --- | --- | --- |
| map profile | once per map | floor/ceiling, bands, weights, periods, nn spacing (0.056 m) | 30 KB JSON, md5-guarded | 8–31 s | analysis |
| map cache `--map-cache` | once per map (parent) | shifted float64 map, memory-mapped | 211 MB | ~5 s | byte-identical |
| covariance cache `--cov-cache` | once per map (workers, first run) | KNN-10 covariance per map point, packed float32 | 211 MB | ~25–47 s | hit ≡ miss ≡ in-memory; tie vs per-crop |
| band grids + coarse FFTs | once per worker | five uint8 0.25 m grids, five 1.0 m demeaned FFTs | ~10 MB | ~1.2 s (+4 s PCD parse without the map cache) | byte-identical |
| crop index | once per worker | 5 m buckets | ~70 MB | ~1 s | identical |
| scan covariances | once per scan | KNN-10 on 57k points | — | ~0.07 s | — |

**Cold vs warm (H31, idle box, 8 workers, dev 40):** cold 1.27 s/scan, warm
0.62 s/scan; the 0.65 s × 40 ≈ 26 s gap is the one-off covariance estimate
plus the map-cache write. On a cold start every one of the 8 workers runs the
whole-map estimate at once (the file is only shareable once written): the
single-process peak is 2.03 GB (the estimate's KD-tree) vs 1.18 GB warm and
the CPU is duplicated 8×. A parent-side precompute step fixes that (planned,
`docs/SUBMISSION_PLAN.md`). Per map, not per scan: on a large eval set the
cold delta disappears; on a large map it grows linearly with the point count
and is paid once.

---

## 6. Map-agnostic behaviour

Same table as v3 §6 (sensor height, band edges, weights, floor_z, query
extent, `T_base_lidar` / gravity, bias, workers, thread pinning). Verified
GT-exact variants with the agnostic stack (H27 addendum): rig raised 0.3 m →
99.9052 (flags off: 89.49, every scan 300 mm high); map rotated 90° and
lifted 0.7 m → 99.9058 (flags off: 75.49, 0/40); dev with the same flags
99.9053. Floor fit 0.9945 m on dev, 1.2946 m on the raised rig, tilt ≤
0.04°, zero fallbacks. Pending runs: `rigT`, `roll3`, `room`, `strip`.

One GICP-specific portability note: KNN 10 is a *count*, so on a map of
different density it describes a different-sized patch (0.10 m here). The
radius-capped alternative was tried and rejected (99.65); if density
adaptation is ever needed it must scale the count, never cap the radius.

---

## 7. Numbers

**Dev-hell, identical corrected search, bias 0 (H30)** — the run that chose
this refiner. SR@fine identical on all 15 sets; GICP more accurate on 14/15.

| set | gicp_v2 | SR | e_t | v3 (p2plane) | SR | e_t | Δ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01 dropout60 | 99.8959 | 1.000 | 2.8 mm | 99.8814 | 1.000 | 3.2 mm | +0.014 |
| 02 sector180 | 99.6984 | 1.000 | 8.3 | 99.4499 | 1.000 | 15.5 | +0.249 |
| 03 ceiling16 | 98.1458 | 0.975 | 113 | 97.9477 | 0.975 | 118 | +0.198 |
| 04 floor8 | 99.8959 | 1.000 | 2.8 | 99.6346 | 1.000 | 10.3 | +0.261 |
| 05 far12m | 56.7351 | 0.475 | 7163 | 56.7234 | 0.475 | 7163 | +0.012 |
| 06 near8m | 99.8961 | 1.000 | 2.8 | 99.6602 | 1.000 | 9.5 | +0.236 |
| 07 ring_decimate4 | 98.1362 | 0.975 | 113 | 97.9826 | 0.975 | 117 | +0.154 |
| 08 az_decimate4 | 99.8977 | 1.000 | 2.6 | 99.6509 | 1.000 | 9.8 | +0.247 |
| 09 noise30mm | 99.8842 | 1.000 | 3.1 | 99.8607 | 1.000 | 3.8 | +0.024 |
| 10 dropout30+sector135 | 99.8666 | 1.000 | 3.5 | 99.3491 | 1.000 | 18.2 | +0.517 |
| 11 dropout40+sector180 | 95.6086 | 0.950 | 2571 | 95.3290 | 0.950 | 2577 | +0.280 |
| 12 ring4+noise30 | 98.0883 | 0.975 | 114 | 98.1202 | 0.975 | 114 | −0.032 |
| 13 far12+sector135 | 54.6852 | 0.450 | 11819 | 54.6680 | 0.450 | 11816 | +0.017 |
| 14 dropout30+sector135+ceiling12 | 99.8658 | 1.000 | 3.5 | 99.1951 | 1.000 | 21.4 | +0.671 |
| 15 dropout40+sector180+floor8 | 95.5597 | 0.950 | 2572 | 94.9169 | 0.950 | 2587 | +0.643 |
| **mean** | **93.0573** | 0.917 | | 92.8246 | 0.917 | | GICP 14/15 |

An earlier dev-hell table (`DEGRADED_DATA_REPORT.md`, "v2 wins 13/15, GICP
collapses on sector occlusion") had this file's predecessor running with
the retired band hack and no z-shift; its SR gaps were search failures, not
GICP's. That table is superseded by the one above.

**Equal conditions (H31, idle box, 8 workers each, one at a time, dev 40, bias 0):**

| method | score | SR | s/scan | CPU-s/scan | peak RSS 1 process | tree (8 w + parent) |
| --- | --- | --- | --- | --- | --- | --- |
| shipped `bl_bbs`, as shipped (unpinned) | 97.7411 | 0.975 | 3.89 | 26.1 | 907 MB | 6.3 GB |
| shipped `bl_bbs`, pinned | 97.7411 | 0.975 | 4.45 | 30.3 | 1034 MB | 7.0 GB |
| **gicp_v2 fast, warm** | **99.9082** | **1.000** | **0.62** | **3.6** | 1177 MB | 8.8 GB |
| gicp_v2 fast, cold | 99.9082 | 1.000 | 1.27 | 3.6 | 2033 MB | 15.4 GB |
| v3 fast, warm | 99.8814 | 1.000 | 0.45 | 2.5 | 970 MB | 8.0 GB |
| this file, all flags off (= H25 file), 4 w alone | 99.9094 | 1.000 | 6.67 | 23.1 | 1111 MB | — |

6× less wall and 7× less CPU per scan than the shipped baseline at +2.17
points; the H27 speed-ups alone are 6.67 → 0.96 s/scan (23.1 → 3.0 CPU-s) on
the same poses. Memory: the ~1 GB per process is the map + KD-tree floor
every method pays; this file adds the 211 MB packed cache (shared pages).

**Byte-identity guards on record:** flags off ≡ `gloc_pipeline_gicp.py`
(`out/gicp/sch_raw_k10.txt`, checked three times); lazy-K at λ 0 and λ 0.3 ≡
full K; cache miss ≡ hit ≡ in-memory `global`; `--batch-bands`,
`--coarse-to-fine 60`, `--rig-calib`, `--gravity-align`, `--map-cache`,
`--crop-index`, `--preslice-bands` each ≡ off (with `--map-cov crop`).

---

## 8. Design decisions register

Rows shared with v3 (raster/FFT fixes, frame fix over band weights, the
blend, K 3 / λ 0.3, lazy-K, coarse-to-fine, crop 25 m, bias, no hedging, no
camera) are in `PIPELINE_V3_POINT_TO_PLANE.md` §8. GICP-specific:

| decision | alternative tried | evidence | verdict |
| --- | --- | --- | --- |
| GICP as the refiner | point-to-plane + GM (v3) | dev +0.03 (99.9535 vs 99.9465 with bias, 593/600); dev-hell same search: 14/15 sets, identical SR (H25, H30) | adopted |
| raw KNN-10 covariances | plane model ε 1e-3; KNN 20/30/50 | best LOO-corrected error 1.171 mm; plane absorbs the map offset (H25) | adopted |
| schedule 0.3 → 0.1 | single 0.1; single 0.3; 3-stage | single 0.1 parks 3–4 scans (99.29); 3-stage ties (H25) | adopted, both stages load-bearing |
| no robust kernel | GM/Tukey at 0.02, 0.5, 1, 2 | 2–9 gross misses every time (H25) | none |
| `--map-cov global` + packed float32 cache | per-crop estimate; float64 cache | tie 248/600; hit ≡ miss; 211 MB (H25, H27) | adopted |
| no voxel down-sampling | 0.03 / 0.06 / 0.12 | below the split-half bar (H14, H25) | off |
| KNN count, not radius | Hybrid radius 3 × spacing | 99.65, 3 misses, 0/600 (H27) | count |

---

## 9. Known limits and what is not yet verified

Same list as v3 §9 (extent cap, coarse cell size on a kilometre map,
profile NMS/K and derived bands under damage, cold-start duplication,
far-clip fallback, hedging). GICP-specific: the covariance cache is
24 B/point per map — 2.4 GB for a 100 M-point map, written once; the
`--workers auto` footprint model accounts for it, the disk does not (checked
before a large map).

---

## 10. Running and verifying

```bash
# guard: flags off == gloc_pipeline_gicp.py (H25)
.venv/bin/python tools/gloc_pipeline_gicp_v2.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/g_off.txt --workers 8 --k 5 --lambda 0 --no-lazy-k --crop-radius-m 25 --match-dist-m 0.3,0.1 \
    --band-weights new --gicp-cov raw --gicp-knn 10
cmp out/g_off.txt out/gicp/sch_raw_k10.txt && echo IDENTICAL                 # 99.9094
# fast stack (same poses as --map-cov global)
.venv/bin/python tools/gloc_pipeline_gicp_v2.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/g_fast.txt --workers 8 --crop-radius-m 25 --match-dist-m 0.3,0.1 --band-z-shift --band-weights legacy \
    --gicp-cov raw --gicp-knn 10 --map-cov global --cov-cache out/cov_cache --coarse-to-fine 60 --batch-bands \
    --crop-index --preslice-bands --map-cache out/map_cache                    # 99.9082, 0.62 s/scan warm
.venv/bin/python tools/icp_metrics.py --submission out/g_fast.txt --gt scenarios/dev/gt/A.txt
```
Full command set: `cmds.md` §16–§20. Log: `docs/EXPERIMENTS.md` H25, H27,
H30, H31. Registry: `docs/PIPELINES.md`.
