# Map-agnostic pipeline: audit, precompute design, and validation plan

Written 2026-09-17 after (a) discovering that our band weights were
compensating for a frame bug in the stock baseline (H24) and (b) being told
the evaluation may use a different building and rig. Two research agents
contributed (a hardcoded-assumption audit of both our repo and the
co-worker's, and a survey of precompute strategies); everything below was
filtered against direct measurements on our map and scans, reported inline.
Implementation status is tracked in `docs/EXPERIMENTS.md` (H25 onward).

## 0. Two corrections to the record first

1. **`scenarios/latest_scenarios` is synthetic and unrepresentative** (team's
   statement). Consequences: H23/H24 must be re-qualified. The **z-frame band
   fix stands** — it is a real bug in the stock code, visible on dev (+1.75
   with the stock weights) and confirmed by a second team independently. The
   **match-distance 0.3 recommendation does not stand**: it was justified by
   that set's artificial −50 mm range bias. Revert the production
   recommendation to match 0.1 pending real evidence, and mark the set in
   `README_SOLUTION.md`, H23/H24 and memory as *synthetic — smoke test only*.
2. **The eval may be a different building and a different rig.** `RULES.md`:
   "would this still work if the eval set were regenerated from a fresh seed
   tomorrow?" Every constant below has to answer that.

## 1. What is hardcoded, and how bad it would be on a new map

Only the major items. "Derive" = can be computed at runtime from the map file,
the scan, or `calib.json`, without ground truth.

| # | constant | value | assumes | on a new map / rig | derive at runtime? |
| --- | --- | --- | --- | --- | --- |
| 1 | `SENSOR_HEIGHT_M` | 1.0 | rig is 1.0 m above the floor; not in `calib.json` (`T_base_lidar` is identity) | **FATAL** if the rig differs: the z-frame band shift and ICP `init_z` are both wrong | **Yes, from the scan.** RANSAC floor plane on the downward beams: measured **0.995 ± 0.001 m** on 4 dev scans, tilt 0.01°. Also gives rig tilt for free |
| 2 | band edges | fixed fractions of z-extent (1/12, 3.5/12, 6.5/12, 9.5/12) | five-layer warehouse | **DEGRADES**: a hall with a 4 m ceiling gets bands that mean nothing | **Yes, from the map z-histogram.** Ours shows the structure unmistakably: floor spike 0–0.25 (1.2M pts), shelf levels at 1.6 / 3.1 / 4.6 / 6.1 m, ceiling structure 11.0–11.5, roof deck 11.75–12.0 holding **34 %** of all points |
| 3 | band weights | `[1,1,1,2,2]` | hand-set | **DEGRADES** | **Yes, from per-band BEV statistics** (§2.2) |
| 4 | `BIAS_X_M` | 0.002999 | dev map's frame is 3 mm off GT | **WRONG on any other map** — and there is no GT to re-fit it | **No.** Set 0 on an unknown map. Keep as a dev-only flag |
| 5 | query extent cap | `min(75, min(L,W)/2.5)` | 70 m lidar | breaks with a different range; the `/2.5` shrinks search on small maps | **Yes**: `calib.json` carries `lidar.range_max_m` |
| 6 | `NMS_RADIUS_M` | 2.5 | "half a 5 m rack pitch" | DEGRADES (agent said fatal — no: too small wastes K slots on one bump, too large can suppress the truth next to a strong alias) | **Yes, from the BEV autocorrelation** (§2.3) |
| 7 | `CROP_RADIUS_M`, `MATCH_DIST_M`, `max_nn`, GM scale | 25 / 0.1 / 10 / 0.02 | dev residual ≈ 40 mm, dev density | DEGRADES; match distance must exceed the scan-to-map residual, which is a property of the *pair* | crop: scale with detected period; match: **from the first ICP pass's residual** (§3.2); nn / GM: leave |
| 8 | whole-map FFT | one map-sized grid per band per heading | map fits and is fast | **DEGRADES badly on a big map**: at 0.25 m a 1 × 1 km map is 4000² cells; the 5 map FFTs fit (~0.9 GB) but each heading costs ~1.5 s of inverse FFTs → **~3 min per scenario** | **Yes: coarse-to-fine + batching** (§4). (Agent's "38 GB" was wrong — nothing holds all headings at once.) |
| 9 | floor at map z ≈ 0 | implicit in the z-shift | map frame's origin is the floor | DEGRADES if the map's z origin is elsewhere | **Yes**: floor plane from the map's z-histogram / RANSAC gives the map floor height; shift = sensor height − map floor height |
| 10 | full 360° sweep, this beam grid | implicit | 32 × 1800 grid | fine for point count (read from file); the degrade tools assume the grid, the pipeline does not | flag if azimuth coverage is partial |

Not on the list because they are portable: `RESOLUTION_M`, `YAW_STEP_DEG`,
`ICP_ITERS`, the x/y origin shift (tracked and reversed), λ / K.

## 2. The precompute: one pass over the map, once per map

A new tool, `tools/map_precompute.py`, run once per map (minutes are fine),
producing `map/<name>.profile.json` plus caches keyed by the map file's MD5 —
the same guard Rohit uses for his normals cache. The pipeline reads the
profile; every constant in §1 that says "yes" becomes a profile field with the
old constant as a fallback. Contents, in the order they matter:

### 2.1 Vertical structure → band edges
- z-histogram at 5 cm; floor = lowest strong plane (RANSAC on the bottom
  decile, normal ≈ +z), ceiling = highest; `map_floor_z` and `map_ceiling_z`
  stored.
- Band edges from the histogram's peaks and troughs between floor and
  ceiling, not from fixed fractions. On our map the troughs are obvious
  (2.75–3.0, 3.75–4.0, 5.25–6.0, 6.5–10 m). Guard: minimum band height
  0.5 m, merge tiny bands, always keep a floor band and a roof band.

### 2.2 Per-band discriminativeness → band weights
Measured today on the five current bands at 0.25 m:

| band | occ | block-CV (5 m blocks) | ACF peak/sidelobe |
| --- | --- | --- | --- |
| floor | 97.3 % | 0.02 | 2.63 |
| low rack | 19.5 % | 0.40 | 1.42 |
| high rack | 10.3 % | 0.66 | 1.31 |
| lower ceiling | 3.3 % | **1.50** | 1.55 |
| roof deck | 99.5 % | 0.02 | 1.65 |

Two facts fall out. Floor and roof are **spatially uniform** (block-CV 0.02):
their BEV is essentially the building footprint, so their weight barely
matters for translation — which is why `[1,1,1,2,2]` and `[1,2,2,1,1]` both
"work" once the frame is right. The information is in the three middle bands,
and the sparse structure above the racks (`BASELINES.md` said so from the
start) has the highest spatial variation. Candidate rule, to be *tested*, not
assumed: `w ∝ block-CV`, clipped to [0.25, 2], normalised so the sum matches
the current total. Risk: high CV also means sparse, and sparse means noisy
under dropout — the H16/H18 stress suite is exactly the check. The agent's
entropy formula is a variant of the same thing; block-CV is simpler and
already measured.

### 2.3 Structural periods → NMS radius, K, crop, alias prediction
BEV autocorrelation of the high-rack band, measured today: dominant periods
**22.2 m and 10.2 m along x**, **1.3 m along y** (upright spacing). Note the
"5 m rack pitch" of earlier notes is *not* the strongest period — the
self-repetition that produces our aliases is ~22 m. Uses:
- `NMS radius = clip(0.3 × smallest strong period, 0.5, 5)`;
- **K from the number of strong ACF peaks within the query extent** — a map
  with more self-similarity needs more candidates;
- crop radius ≥ the smallest period that separates aliases;
- **alias prediction**: when the top-2 candidates differ by ≈ a detected
  period, that is the known failure mode — flag it, and let the blend weigh
  fitness harder for that pair only.

### 2.4 Distinctiveness map (the honest version of a "search database")
Per 5 m block, store how unique that block's BEV is against the rest of the
map (normalised cross-correlation of the block against the whole band grid,
second-best-match ratio). Cheap (one FFT per block per band, minutes for the
map). Uses: a **prior on aliasing risk per candidate** (a peak in a
low-distinctiveness region deserves a wider K and a heavier fitness weight),
and a diagnostic that says where the building is genuinely ambiguous. This
gives most of what a landmark database promises without descriptors that
collapse under repetition.

### 2.5 Multi-resolution BEV grids and FFTs (for §4)
Rasterise each band at 1.0 m and 0.25 m once, FFT both, cache. This is
Rohit's change 9 (per-worker precompute) extended to two scales and to disk.

### 2.6 Normals cache
Rohit's change 10 as-is: whole-map normals with the same estimator ICP uses,
MD5-guarded, ~16 s, byte-identical, 2.7× faster refinement. Port directly.

## 3. Per-scan self-calibration (no constants about the rig)

### 3.1 Sensor height and tilt — verified
Floor-plane RANSAC on returns below the sensor within 12 m: 0.995 ± 0.001 m,
tilt 0.01°, on four dev scans in ~50 ms each. Then
`band_shift = sensor_height − map_floor_z` — both measured, nothing assumed.
Guards: accept only if the plane has ≥ 30 % inliers and |n_z| > 0.98; fall
back to the profile's last good value; flag tilt > 1°.

### 3.2 Range bias and match distance — from the first ICP pass
After the first refinement, the **median signed along-ray residual** is a
range-bias estimate; the residual's spread sets the match distance
(`match = clip(3 × MAD, 0.1, 0.5)`) for a second pass. Guard: apply only when
the first pass's fitness is high (the pose is right), never on aliases. This
is what would have handled the synthetic set's −50 mm shrink automatically —
and it is the right mechanism even though that set was fake.

## 4. Map-size adaptivity: coarse-to-fine, not brute force

The whole-map FFT is the one thing that does not scale. Numbers for a
1 × 1 km map at 0.25 m: per heading, five inverse FFTs on ~4600² → ~1.5 s;
× 120 headings ≈ 3 min per scenario; RAM ~1 GB for the map FFTs (fine).

- **Coarse pass** at 1.0 m cells (1000² grid): all 120 headings, ~0.1 s per
  heading; keep the top N regions (N from §2.3, e.g. 10–20) per heading.
- **Fine pass** at 0.25 m only inside those regions (256² windows): ~20×
  fewer cells than the full map.
- **Batch the bands in the Fourier domain** (Rohit's change 8): weighted sum
  of the five band products *before* the single inverse FFT — 5× fewer
  inverse transforms, byte-identical output. Port regardless of map size.
- Tiling with overlap only if a map is so large the coarse grid itself is
  slow (> 4 km side). Not needed first.
- Risk to measure: the coarse pass can smear a narrow true peak below a
  smooth alias. Mitigation is generous N plus the distinctiveness prior;
  validation is the dev set (recall of the truth in the coarse top-N must be
  40/40) and the tiled-map test in §6.

## 5. What not to do, and why

- **FPFH / ISS / SHOT keypoint retrieval**: every rack bracket has the same
  local shape; descriptors encode shape, not place. Fails by construction in
  a deliberately self-similar building.
- **Warehouse-specific landmark detectors** (columns, dock doors): not
  portable across buildings, which is the whole point of this exercise.
- **Scan Context / M2DP** as the primary search: place descriptors from a 5 m
  repeating layout alias exactly like the FFT does, with less recourse. Keep
  as a *possible* pre-filter for a > 5 km² map only, after coarse-to-fine.
- **Re-fitting `BIAS_X_M` without GT**: impossible; ship 0.
- **Multi-resolution ICP for accuracy**: H14 showed voxel downsampling costs
  precision once systematic offsets are handled. As a speed aid it is
  unnecessary — ICP already starts from the FFT peak.

## 6. How to validate map-agnosticism without a second real map

We cannot get a new building, but we can break every hardcoded assumption on
purpose while keeping ground truth exact:

- **Transformed-map test**: rotate the dev map 90°, translate it by
  (+300, +200, **+0.7 m**), apply the same rigid transform to the GT. Every
  frame assumption (x/y origin, floor at z=0, sensor height vs map floor)
  is exercised; the output must be identical up to the transform. Today's
  pipeline would fail the +0.7 m z part outright — that is the test's value.
- **Enlarged-map test**: tile the dev map 2 × 2 (with the GT of the 40
  scenarios in one tile) → four times the search space and three exact
  copies of every scenario's surroundings. Measures the coarse-to-fine
  pipeline's speed *and* its aliasing behaviour on a genuinely larger,
  genuinely repetitive map. Cheap, GT exact.
- **Rig test**: shift every scan by −0.3 m in z (as if the lidar sat at
  0.7 m); GT unchanged. Self-calibration (§3.1) must recover 0.7 and the
  score must not move.
- Dev stays the byte-identity regression anchor; the H16/H18 stress suite
  stays the robustness gate; the synthetic 300 is a smoke test only.


## 7. Status (2026-09-17) — implemented as add-ons

Files: `tools/map_precompute.py`, `tools/gloc_pipeline_v3.py`,
`tools/make_variant_map.py`. Commands in `cmds.md` §17; full results table in
`docs/EXPERIMENTS.md` H26. `gloc_pipeline.py`, `gloc_pipeline_v2.py` and
`baselines/` untouched; v3 with every flag off is byte-identical to v2 on dev.

| §1 item | mechanism | verified |
| --- | --- | --- |
| 1 sensor height | `--auto-sensor-height --z-source floor` (per-scan floor plane + profile `floor_z`) | rig −0.3 m: 89.49 → 99.77 (= dev same-config); dev z residual 0.6 mm |
| 2 band edges | `--profile` (`--profile-bands auto`: histogram troughs → 7 bands on dev) | neutral on dev (99.8809 with the schedule) |
| 3 band weights | `--band-weights profile` (block-CV, clip [0.25, 2], Σ 7) | neutral on dev (99.8817 on stock bands) |
| 4 `BIAS_X_M` | not derivable; default 0 | — |
| 5 query extent | `--range-from-calib` | no-op on the 70 m rig; the `min(L,W)/2.5` cap binds on this map (39.4 m) |
| 6 NMS radius / K | profile `nms_radius_m` 1.5, `k_suggested` 10 via `--profile-nms` / `--profile-k` | **not evaluated** |
| 7 match window | `--match-dist-m 0.3,0.1` schedule | removes the one-cell-off ICP slip (3 cases seen); post-ICP residual → window (§3.2) not built |
| 8 whole-map FFT | `--batch-bands` (6.4 → 4.6 s search), `--coarse-to-fine 60` (→ 2.3 s, exact local re-scoring, byte-identical on dev) | 2×2 tiled map not run |
| 9 map floor at z ≈ 0 | profile `floor_z` feeds the band shift and output z | rot90 +0.7 m: 75.46 / 0 of 40 → 99.88 / 40 of 40 (= dev) |

Lesson worth keeping: once anything moves the search grid (a rotated map, a
different band split), a peak one BEV cell off is normal, and a 0.1 m ICP
window cannot recover from it — the `0.3,0.1` schedule is part of the
map-agnostic configuration, not an option.

### 7.1 The dev-map profile (`tools/map_precompute.py`, 31 s)

`md5 4ae0ed5c…`, 8,803,272 points, x −0.02…161.22, y −0.39…98.02,
z −0.06…12.19. **floor_z = +0.005 m** (RANSAC, 98 % inliers, |n_z| = 1.0000),
ceiling_z = 11.911 (95 %). The floor surface sits 5 mm above the frame's z = 0
in the map *and* in the scans (scan floor returns at −0.993 from a 1.0 m
sensor), so `sensor_z = fit + floor_z` is the consistent estimate.

Stock bands (fixed fractions) vs the histogram-derived bands, 0.25 m BEV,
5 m blocks:

| band | z range | occupancy | block-CV | ACF ratio | points | CV weight |
| --- | --- | --- | --- | --- | --- | --- |
| stock floor | −0.06–0.96 | 97.3 % | 0.022 | 2.63 | 2.12 M | 0.573 |
| stock low rack | 0.96–3.51 | 19.5 % | 0.396 | 1.42 | 1.70 M | 0.908 |
| stock high rack | 3.51–6.57 | 10.3 % | 0.659 | 1.35 | 0.69 M | 1.510 |
| stock lower ceiling | 6.57–9.63 | 3.3 % | 1.498 | 1.55 | 0.28 M | 3.436 |
| stock roof deck | 9.63–12.19 | 99.5 % | 0.019 | 2.08 | 4.02 M | 0.573 |
| derived 1 | −0.06–1.06 | 97.3 % | 0.022 | 2.63 | 2.15 M | 0.450 |
| derived 2 | 1.06–2.76 | 18.9 % | 0.381 | 1.41 | 1.29 M | 0.686 |
| derived 3 | 2.76–4.36 | 13.6 % | 0.463 | 1.34 | 0.57 M | 0.832 |
| derived 4 | 4.36–8.11 | 9.8 % | 0.650 | 1.31 | 0.64 M | 1.169 |
| derived 5 | 8.11–10.76 | 5.7 % | 1.393 | 1.24 | 0.33 M | 2.508 |
| derived 6 | 10.76–11.66 | 17.1 % | 0.503 | 1.10 | 0.81 M | 0.905 |
| derived 7 | 11.66–12.19 | 99.5 % | 0.020 | 2.20 | 3.03 M | 0.450 |

Troughs used (5 cm histogram, 0.25 m smoothing; value / lower neighbouring
peak): 1.06 (18.3k / 69.9k), 2.76 (9.8k / 58.9k), 4.36 (8.3k / 36.2k, plateau
centre of 3.46–4.51), 5.49 (6.8k / 17.3k), 8.11 (3.5k / 9.6k), 9.99 (3.7k /
9.6k), 10.76 (7.5k / 17.9k), 11.66 (3.8k / 93.8k) — 9 bands before the 7-band
cap merges the two sparsest neighbours (8.11–9.99 + 9.99–10.76).

Periods, 1-D marginal ACF of the high-rack band (overlap-normalised, lags ≤
half the profile): x 19.25 / 24.0 / 43.25 m, y 5.0 / 10.25 / 15.25 m →
`nms_radius_m` = 0.3 × 5.0 = 1.5, raw strong-peak count 80 → `k_suggested`
10 (clip). These differ from the 2-D ACF read in §2.3 (22.2 / 10.2 m along
x, 1.3 m along y): the 1-D marginal sums the whole profile along the other
axis and loses axis locality, and neither flag has been evaluated in the
pipeline yet. Treat the periods as order-of-magnitude until a 2-D peak read
replaces the marginal one.

### 7.2 Sensor-height fits (`--auto-sensor-height`)

| set | n | mean | min | median | max | tilt max | inlier frac | fallbacks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dev | 40 | 0.9945 m | 0.992 | 0.995 | 0.995 | 0.04° | 0.31–0.62 | 0 |
| rig −0.3 m | 40 | 1.2946 m | 1.293 | — | 1.295 | 0.03° | 0.20–0.52 | 0 (9 with the rejected fraction guard) |

Fit is ~50 ms per scan, deterministic. With `floor_z` from the profile the
dev output z is 0.9997 ± 0.001 → 0.6 mm of the 3.29 mm mean e_t (vs 5.5 mm
of z error without the profile, and ~2 mm when ICP's own z is used).

### 7.3 Search timing (one dev scan, single process, quiet machine)

| search | time | note |
| --- | --- | --- |
| full per-band FFT (v2 path) | 6.4 s | 645 × 394 fine grid, 5 bands × 120 headings |
| `--batch-bands` | 4.6 s | one inverse FFT per heading |
| `--coarse-to-fine 60` | 2.3 s | 162 × 99 coarse grid; 60 exact re-scores × 17² window, 32 ms each |

Worker init: 4.5 s (fine FFTs) vs 5.9 s (coarse FFTs + uint8 fine grids). All
three return the same top peak and yaw here; the gap widens with map area
(the coarse pass scales 16× better) — the 2×2 tile is the next measurement.

### 7.4 Run ledger

Every number in EXPERIMENTS.md H26 comes from `out/v3/<name>.txt` (+ `.log`,
`.meta.json`); flags common to all: `--band-z-shift --k 5 --lambda 0
--crop-radius-m 25 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02`,
bias 0. Reference: `out/h2h/z_dev_f1.txt` (v2, same flags, 99.8811).

| name | set | extra flags | score |
| --- | --- | --- | --- |
| ident_off, ident2 | dev | `--band-weights legacy --match-dist-m 0.1` | 99.8811 (byte-identical to reference) |
| batch | dev | + `--batch-bands` | 99.8811 (byte-identical) |
| c2f60 | dev | + `--coarse-to-fine 60` | 99.8811 (byte-identical) |
| sched | dev | `--match-dist-m 0.3,0.1` | 99.8805 |
| ash_floor / ash_icp | dev | `--auto-sensor-height --z-source floor` / `icp` | 99.7663 / 99.8590 |
| prof_stock | dev | `--profile --profile-bands stock --band-weights profile` | 99.8817 |
| prof_auto | dev | `--profile --band-weights profile` (7 bands) | 99.6550 |
| prof_auto_sched | dev | same + `--match-dist-m 0.3,0.1` | 99.8809 |
| prof_ash | dev | prof_stock + `--auto-sensor-height --z-source floor` | 99.8795 |
| full | dev | prof_ash + `--batch-bands --coarse-to-fine 60 --range-from-calib --match-dist-m 0.3,0.1` | 99.8789 |
| rig_off / rig_ash2 | `out/variants/rig` | legacy 0.1 / + `--auto-sensor-height --z-source floor` | 89.4941 / 99.7679 |
| rot_off | `out/variants/rot90` | legacy 0.1 | 75.4574 (0/40) |
| rot_v3 / rot_v3_sched | `out/variants/rot90` | rot90 profile (stock bands, CV weights) + auto height, window 0.1 / `0.3,0.1` | 99.4792 / 99.8792 |

(`rig_ash`, 97.45 with 9 fallbacks, is the rejected inlier-fraction guard.)

## 8. GICP edition (H27) — `tools/gloc_pipeline_gicp_v2.py`

The H25 GICP pipeline shares v2's search verbatim, so every §7 add-on drops in
with the same flags and semantics. Verified with the fast flags on
(`--lazy-k --map-cov global --cov-cache out/cov_cache --coarse-to-fine 60
--batch-bands`), bias 0:

| set | gicp_v2 flags off (z-shift, legacy) | gicp_v2 agnostic stack | v3 agnostic stack (same flags) |
| --- | --- | --- | --- |
| dev | 99.9082 | 99.9053 | 99.8789 |
| rig −0.3 m | 89.4934 | 99.9052 | 99.8789 |
| rot90 +0.7 m | 75.4937 (0/40) | 99.9058 | 99.8792 |
| dev + dev bias, K 3 / λ 0.3 | — | **99.9474** (2.0 s/scan) | **99.9421** (4.1 s/scan) |

Both refiners run the identical stack; GICP keeps its accuracy lead and is
twice as fast with the cached covariances. `--lazy-k` exists in v3 too (H27
addendum), exact.

New profile field `nn_spacing_m` (median 1-NN distance, 0.056 m on the dev
map). Its first use — a Hybrid covariance neighbourhood of radius
3 × spacing capped at 10 neighbours — was **rejected** (99.65, 3 gross misses,
0/600): a radius cap starves sparse regions and the degenerate covariances
derail GICP's wide stage. Density adaptation, if ever needed, must scale the
neighbour *count*; the raw KNN-10 stays.

Time: the map-agnostic stack costs nothing measurable on top of the fast
flags (2.0–3.4 s/scan at 3 workers, dominated by worker init on 40 scans).
