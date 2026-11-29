# Plan — Synthetic LiDAR v2: diagnose, ray-cast renderer, validation, procedural buildings

> Status: PLAN, written 2026-09-17, not yet executed. Measured numbers below come from read-only
> checks run while planning; everything else is the spec to build against.

## Context

The organisers announced a tie-breaker on a **new map + new scans**. Everything fitted to the dev
map (x-bias +2.998 mm, height-band fractions, `[1,2,2,1,1]` weights) may not transfer. The old
synthetic generator (`tools/synth_scan.py`, H6) was parked because its scans were not close enough
to real ones to count as evidence (ICP 8.6× tighter, near-field fraction off by up to 0.17,
FFT +11.4%). The team now wants (a) a root-cause diagnosis of that failure, (b) a ray-casting
renderer whose fidelity is *measured* against the 40 real scans with pre-registered pass/fail
thresholds on a held-out half, and (c) if that passes, procedural buildings to test whether the
band structure/weights transfer. This supersedes the earlier "synth parked / degraded data is
primary" decision (memory notes `degraded-data-primary`, `vision-direction-constraints`) — update
those memory files once the work starts.

All required read-first files exist (`docs/SYNTHETIC_DATA.md`, `docs/EXPERIMENTS.md` H6/H6b,
`tools/synth_scan.py`, `tools/render_search_animation.py`, `docs/SENSORS.md`, `docs/RULES.md`,
`docs/BASELINES.md`, `README_SOLUTION.md`, `tools/gloc_pipeline.py`, `tools/icp_metrics.py`,
`eval/score.py`). Nothing is missing.

**New since the prompt was written (found during planning):** a second real set exists —
`scenarios/latest_scenarios/dev/A`, **300 scans with GT** (`dev/gt/gt.txt`), logged as H23 in
`docs/EXPERIMENTS.md:1992` by a parallel session today. It is real organiser data on the same map
with a different sensor behaviour and 16 % aliasing, and it is exactly the "does dev tuning
transfer" evidence this task wants. The plan below validates the renderer against **both** sets
(40 clean + 300 harder); the 300 becomes the strongest judge-facing number. Next free
experiment number is **H24**. `docs/EXPERIMENTS.md`, `cmds.md` and the memory dir are being
edited by another session: re-read before every edit, append-only, never rewrite others' text.

**Side finding that changes H23's sensor model (2 scans measured, to be confirmed on all 300 in
Phase 1):** H23 describes the latest set as a −50 mm along-ray shrink + 35 mm noise. Ray–plane
intersection against local map planes, binned by incidence angle, says otherwise:

| cos(incidence) | latest along-ray residual | predicted by 100 mm **normal** offset (100/cosθ) | perpendicular residual |
| --- | --- | --- | --- |
| 0.15–0.40 | +378 mm | 378 | −99 mm |
| 0.40–0.70 | +167 mm | 175 | −99 mm |
| 0.70–0.90 | +127 mm | 126 | −100 mm |
| 0.90–1.00 | +106 mm | 105 | −100 mm |

A constant 50 mm along-ray shrink would give a perpendicular residual of 13–48 mm, not a flat
−100 mm. So the latest scans see every surface **0.10 m closer along its normal** than the map
(walls, floor and roof alike; dev shows −8 to −18 mm at normal incidence), with noise MAD
21–32 mm at near-normal incidence — about the same as dev. This matters for the renderer (a
`--normal-offset-m` knob, not a range-bias knob) and for the pipeline work in the other session
(a "+50 mm along every ray" pre-correction would be the wrong model; a 10 cm normal offset
explains why match 0.1 drops a third of the points). Report to the team; not this task's fix.

## Facts already measured during planning (read-only, reused in Phase 0/1)

Over all 40 real dev scans (`scenarios/dev/A`) and the map (plus a 30-scan spot check of the 300):

| quantity | measured | implication |
| --- | --- | --- |
| points/scan | min 53,674 / max **57,499** / mean 57,209; **0 scans > 57,600** | single return per beam. `README_SOLUTION.md:339` ("~50–90k") is wrong → fix |
| elevation | 32 rings exactly `linspace(-15, 45, 32)`; within-ring sd **0.00001°** | zero angular noise; noise is along-ray only |
| azimuth | exactly `linspace(-180°, 180°, 1800)` **endpoint-inclusive** (step 360/1799 = 0.20011°); residual sd 0.00014° (float32); beams 0 and 1799 coincide → the 29–32 "duplicate cells"/scan | a numpy idiom, not a physical sensor. `degrade_scan.py`/`synth_scan.py` assume a 0.2° grid — off by one bin at the seam (note, not fix) |
| file order | ring-major, azimuth ascending from −180° | replicate in the renderer |
| missing beams | ≈0 except rings 8–12 (el 0.5°–8.2°): 1,000–4,300 over 40 scans | beams > 70 m dropped; nothing else dropped (no sky holes) |
| range | min **exactly 0.5 m** (530 pts in 2 scans, spread over rings) / max 69.5 m | min range is a **clamp**, not a drop; verify in Phase 1 |
| GT | `tz = 1.0`, third row `[0,0,1]` exactly, all 40 | planar, simulated |
| map | 8,803,272 pts, all float32-exact; floor plane residual sd **0.0235 m**; roof deck z 11.83–11.99 (p1–p99); NN spacing: floor 0.071 m, rack band 0.059 m (p90 0.087) | map = noisy (σ≈2.3 cm) sampling of the true surfaces — surfels must **denoise**, and 2–4 cm voxels hold < 1 point |
| real floor ring 0 | horizontal dist median 3.7135 m vs 3.7321 expected; spread p5–p95 3.668–3.752 | along-ray noise looks ≥ 0.02 m, floor has low clutter (map floor z p99 = 0.136); Phase 1 measures properly |
| latest-300 (30 sampled) | 57,047–57,539 pts; same ring grid (sd 0.00003°); **azimuth grid differs** (max residual to the 360/1799 grid = 0.100°, i.e. a 0.2° step with a phase — fit in Phase 1); r min 0.549, **max exactly 70.0** (cap is a clamp here); floor ring 0 at 3.342 m horizontal (vs 3.732) = the 10 cm normal offset | sensor model must be parameterised per set: azimuth convention, cap/clamp order, normal offset, σ |
| old set | `out/synth_k5/` = `synth_scan.py` at the 40 dev GT poses (k_max 5) | ready-made "before" row |
| Open3D | 0.19, `o3d.t.geometry.RaycastingScene` works; 4 M triangles → 57,600 rays in 1.7 s, 1.1 GB | global 17.6 M-triangle scene ≈ 4–5 GB, fits (14 GB free); fallback = per-pose 70 m crop |

## Phase 0 — Diagnosis (`docs/SYNTHETIC_DATA_V2.md` §1)

Root-cause table, one row per hypothesis, each with file:line + number. Expected verdicts from
what is already known (to be re-confirmed by measurement, not asserted):

| hyp | mechanism | evidence to cite | expected verdict |
| --- | --- | --- | --- |
| H1 self-matching | `synth_scan.py:201-207` returns `rel[orig_idx]` = a map vertex × along-ray scale; `render_search_animation.py:347-348` same | re-measure e_t@GT with **production** ICP on real (bias-corrected) vs `out/synth_k5`; old 8.6× was with crop 5 / match 0.3 and **before** the +2.7 mm x-bias was known — most of real's 4.3 mm is that constant. Report the ratio raw and bias-corrected | **partly refuted**: vertex coincidence is not the mechanism (Phase A in `SYNTHETIC_DATA.md` showed iso-noise up to 56 mm does not close it); the ratio is dominated by the map-frame offset that synthetic scans cannot have. Confirm with the diagnostic control (fitted x-bias on synth ≈ 0) |
| H2 elevation smearing | `synth_scan.py:168-169` nearest-ring by `rint` → ±0.97° slab; z-buffer keeps the *nearest* point in the slab → floor/ceiling hits biased to the slab's near edge (floor ring 0: 3.49 m vs 3.73 m; roof at 45°: ≈0.36 m short). `render_search_animation.py:335-337` uses 1.875° uniform bins (worse) | measure ring-0 floor radius and ring-31 roof radius on `out/synth_k5` vs real | **confirmed** (systematic near-bias on grazing surfaces, not an annulus per se) |
| H3 near-field holes | at 5 m an azimuth bin is 1.75 cm vs 5.9 cm spacing → most near bins empty without splat; `synth_scan.py:176-179` splat is a global-constant patch; `SYNTHETIC_DATA.md` Phase 2: \|Δfrac(r<5.3)\| floor 0.041, max 0.17 at every k_max | per-beam hit/miss disagreement of `synth_k5` vs real by range band | **confirmed, structural** — fixed only by a continuous surface |
| H4 point count | 57,499 max, none > 57,600 | table above | **refuted** (single return); doc line wrong |
| H5 dev is simulated | exact ring/azimuth grids, zero angular noise, endpoint-inclusive linspace, tz=1.0, float32 map with Gaussian plane noise, no clutter | table above | **confirmed**; target = organisers' ray-caster + along-ray noise |

Also record: the H6b `test_v2_output` set (organiser-supplied? unknown provenance) is unrelated to
this work and stays rejected.

## Phase 1 — Sensor model from the real scans (`tools/synth_measure.py`, sub-agent (b))

Mechanical script over the 40 dev scans **and the 300 latest scans** + map, one JSON per set
(`out/synth_v2/sensor_model_{dev,latest}.json`) + a markdown table for the doc. Items:
- ring elevations (per-ring mean/sd, spacing), azimuth grid (fit `linspace(-π, π, 1800)`, seam
  duplicate), file order, points/scan, beams missing per ring and their cause (cast the exact
  beam at GT against the map with a coarse test: is the geometry beyond 70 m?).
- range limits: the 0.5 m clamp (for the 530 pts: does the beam hit map geometry closer than
  0.5 m at GT? → clamp vs drop), 70 m cap applied before or after noise (max observed 69.5).
- **noise and offset**: at each GT pose, ray–plane intersection of each real beam against a
  robust local plane fitted to map points around the nearest map point (k=30, MAD gate,
  planar patches only, |cos incidence| > 0.15). Report the **perpendicular offset** (expect
  ≈−0.10 m latest / ≈−0.01 m dev, flat in incidence) and the along-ray residual after removing
  it: σ (MAD-based) overall, vs range band, vs incidence, vs surface class (floor / wall / roof /
  rack). Decide additive vs multiplicative, and whether the offset is a constant along the
  normal (the working model) or something else.
- **azimuth convention per set**: dev = `linspace(-π, π, 1800)` inclusive; latest = fit step and
  phase (spot check says 0.2° with a 0.1° phase); whether the phase is per-scan random.
- **map noise**: plane-fit residual on floor/roof/wall patches (expect ≈0.0235 m), NN spacing
  per surface class, float32 quantisation.
- expected real-vs-synth noise floor for Tier 1: if both have σ, paired |Δr| median = 0.674·σ·√2.
Spot-check the sub-agent's script on 2 scans by hand before trusting its 40-scan output.

## Phase 2 — Ray-casting renderer `tools/synth_raycast.py`

Standalone (stdlib + numpy + scipy + open3d; no imports from `tools/` or `baselines/`),
CPU-only, deterministic (`SeedSequence(seed).spawn(n)` per pose), never touches `baselines/` or
`gloc_pipeline.py`. Output tree identical to `scenarios/dev/A/<id>/{lidar.pcd,meta.json,calib.json}`
+ `gt/A.txt`; `--poses-from` and pose sampling reused from `synth_scan.py` (copy, don't import).

Surfel construction (the map is 6 cm-spaced with 2.3 cm noise, so per-point surfels with a
kNN plane, not 2–4 cm voxels — a 3 cm voxel holds < 1 point):
1. kNN (k=24, cap radius 0.3 m) per map point via `cKDTree`; PCA → normal, centroid, eigenvalues,
   residual sd `√λ0`, local spacing `s_i` (median 1-NN distance in the neighbourhood).
2. Surfel centre = point **projected onto the fitted plane** (denoise ≈ 2.3/√24 ≈ 0.5 cm).
3. Square splat, half-size `ρ_i = α · s_i` (2 triangles), oriented in-plane. **α is knob 1**
   (gap-fill threshold ≈ 2α·s_i; start α = 0.75, sweep 0.5–1.0 on the calibration half).
4. Fit gate: `√λ0 > τ_res` (start 3× map noise = 0.07 m) or `λ1/λ2 < τ_line` (line-like) → not a
   plane → **fallback blob** (octahedron of half-size `β·s_i`, β knob 2, default 0.5) so thin bars
   still occlude; `--no-fallback` to measure its effect. Never enlarge past `ρ_i`; no plane is
   extrapolated beyond its own point's footprint, so rays through real gaps (> 2α·s) pass.
5. Optional edge shrink: if neighbourhood centroid is offset > 0.5·s_i from the point (one-sided
   = edge), scale ρ_i by 0.5 (knob 3, on/off). Judged by hit/miss agreement on edge beams.
6. One global `RaycastingScene` over the whole map (≈17.6 M tris, est. 4–5 GB); `--crop-m 70`
   fallback builds per pose. Cast all 57,600 exact beams: elevations `linspace(-15,45,32)`,
   azimuths per `--az-grid {dev,latest}` (dev = `linspace(-π, π, 1800)` endpoint-inclusive;
   latest = the Phase 1 fit), ring-major order, origin `(x, y, 1.0)`, rotated by yaw. Hit →
   range = `t_hit` **+ `--normal-offset-m`/cos(incidence)** (the surface-inflation term Phase 1
   measures: ≈−0.10 latest, ≈−0.01 dev; 0 = off) + N(0, σ) along the ray; apply the 70 m
   cap/clamp and 0.5 m clamp in the order Phase 1 determines per set; miss → no point.
   Sensor presets `--sensor dev|latest` bundle (az grid, σ, offset, cap behaviour) so a set is
   rendered with one flag and the values are quoted from `sensor_model_*.json`.
7. `--surface-half {A,B} --half-seed` builds surfels from a random half of the map so the
   localiser can run against the other half (residual self-consistency control); `--map-out`
   writes the other half as a `.pcd`.
8. Alternative `--mode cone` (only if time permits): per beam, points within a cone (half-angle
   0.2° + lateral floor `s`), nearest depth cluster, plane fit, ray–plane intersection
   (PCGen-style first-peak). Same CLI, same outputs, compared on the same metrics.
9. Speed target: < 5 s/pose after scene build (2.3 M rays total for 40 poses).

## Phase 3 — Validation `tools/synth_validate.py` (the deliverable that matters)

Imports allowed: `tools/gloc_pipeline.py` functions (`rasterize_slice`, `refine_pose`,
`search_topk`, `precompute_map_fft`), `tools/icp_metrics.measure`, `eval/io_formats`,
`eval/metrics` (analysis tools already import each other; only the pipeline must stay
self-contained). Runs on `--real scenarios/dev/A --synth <dir> --gt scenarios/dev/gt/A.txt`.

Two real targets, each with its own split, both written to `out/synth_v2/split.json`:
- **dev-40**: `default_rng(20260917).permutation(40)` → 20 calibration / 20 held-out.
- **latest-300**: same seed → 100 calibration / 200 held-out (renderer knobs α/β/edge are shared
  across sets; only the sensor preset differs, so the 300 mostly tests the sensor model).
`--half calib` is the default;
`--half heldout` refuses to run unless `docs/SYNTHETIC_DATA_V2.md` contains the frozen
`## Pre-registered thresholds` section (checked by grep) — the mechanical guard against tuning
on held-out.

Tiers (all paired per scenario; report mean ± sd, median, Wilcoxon signed-rank p where a
direction is claimed):
1. **Per beam** — exact (ring, azimuth) indexing (verified residual < 0.0006°), pair real/synth
   slots: median |Δr|, RMSE, p90, frac |Δr| > 0.5 m, hit/miss disagreement (real-only, synth-only),
   broken down by range band (<5, 5–15, 15–40, >40 m) and ring group (0–7 floor-ish, 8–15,
   16–23, 24–31 ceiling).
2. **Per scan** — points, range histogram (JSD), frac(r<5.3), elevation histogram (identical by
   construction — say so), Chamfer both directions, density-aware Chamfer (Wu et al. 2021),
   F-score@5 cm.
3. **Pipeline internals** — ICP at GT with production params (crop 25, match 0.1, max_nn 10,
   GM 0.02): e_t, e_r, fitness, inlier RMSE; real reported raw **and** x-bias-corrected; on synth
   fit the x-bias LOO exactly as `robustness_sweep.py:372-388` does (**diagnostic control**:
   expect ≈0 on synth, +2.7 mm on real). Per-band BEV occupancy of the scan window + floor
   coverage (compare with `BASELINES.md` numbers). FFT: `search_topk` K=5 → runner-up
   `fft_pct`, truth/alias ratio, rank of truth.
4. **End to end** — `tools/gloc_pipeline.py` on real and synthetic at the same poses →
   `icp_metrics.measure`: SR@fine, e_t, |dx|/|dy| split, paired one-sided test that synthetic is
   **not better** than real. Dev-40: production flags (`--bias-x-m 0` on synth, 0.002998 on
   real). Latest-300: the H23 base (legacy bands, match 0.3, crop 25, max_nn 10, GM 0.02, K 5,
   λ 0, bias 0 — real = 86.79 / 252 of 300, hits 28 mm) **and** production (real = 75.31 /
   216): synthetic must reproduce the 16 % aliasing rate, the per-scenario miss set overlap,
   and the band-weight reversal. This is the headline evidence for judges.

Rows per set: `real`, `old renderer` (`out/synth_k5` for dev; re-render `synth_scan.py
--poses-from` for the 300), `raycast v2 (calib)`, `raycast v2 (held-out)`, optional `cone`,
optional `half-map`. Output `out/synth_v2/<set>/<tag>/validation.md` + CSV.

**Proposed pre-registered thresholds** (frozen into the doc *before* any held-out run; adjust
only using calibration-half evidence and the Phase 1 noise floor, then never again):

| tier | metric | pass |
| --- | --- | --- |
| 1 | median \|Δr\| on hit/hit beams | ≤ 1.5 × noise floor (≈0.03 m if σ = 0.02) |
| 1 | frac \|Δr\| > 0.5 m | ≤ 3 % |
| 1 | hit/miss disagreement | ≤ 2 % of 57,600 |
| 2 | frac(r<5.3) per scenario | within ±0.02 for ≥ 18/20 (the gate the old renderer failed 29/40) |
| 2 | points/scan | within ±1.5 % |
| 2 | F-score@5 cm | ≥ 0.85 |
| 3 | e_t@GT ratio real(bias-corrected)/synth, median | in [0.5, 2.0] (headline: 8.6× → ~1×) |
| 3 | fitness@GT paired \|Δ\| | mean ≤ 0.02, ≤ 0.03 on ≥ 18/20 |
| 3 | fitted x-bias on synth | reported, not gated (control) |
| 4 | SR@fine (dev) | equal to real on the same scenarios |
| 4 | e_t paired | synth not better than real at p < 0.05 (one-sided); mean within 1.5× |
| 4 | SR@fine (latest-300 held-out, H23 base) | within ±4 percentage points of real's 84 % (binomial 95 % CI on n=200 is ≈±5) |
| 4 | miss-set overlap (latest) | Jaccard ≥ 0.5 between real and synthetic miss sets |
| 4 | band-weight reversal (latest) | synthetic also ranks legacy bands above `[1,2,2,1,1]` |

Thresholds are the same for dev-40 and latest-300 except the last three rows. Failing held-out
is reported as failing. No re-tuning after.

## Phase 4 — Procedural buildings `tools/synth_building.py` (only after Phase 3 passes)

Note: H23 already shows on real data that `[1,2,2,1,1]` and match 0.1 do not transfer across
*sensor* conditions on the same map. Phase 4 is the only route to the *new-geometry* question
(different heights / rack levels), which the 300 cannot answer. Scope unchanged.

- Extend `render_search_animation.py:build_warehouse()` (copy the layout constants) into a
  triangle-mesh generator: floor, walls, rack uprights/beams as boxes, columns, trusses, roof
  deck with skylight holes, HVAC, mezzanine, silos. Parameters: `--height-m`, `--rack-levels`,
  `--rack-pitch-m`, `--bay-pitch-m`, `--aisle-layout` (block breaks), `--seed`.
- Scans: the Phase 2 caster core on the exact mesh (import `synth_raycast` — analysis tool).
- Map: **independent** surface sampling at the Phase 1 density per surface class + N(0, σ_map)
  + float32 cast → self-matching impossible by construction.
- Validate a dev-like building against dev statistics (Tier 2/3 distributions, unpaired: KS on
  points/scan, frac(r<5.3), per-band occupancy, fitness@GT).
- Band test: for height ∈ {8, 12, 16} m × rack levels ∈ {3, 4, 6} × pitch ∈ {4, 5, 6} m, 60
  poses each: pipeline with `--band-weights new` vs `legacy` vs candidate vectors
  (`gloc_pipeline_v2.py` accepts vectors); report SR@fine, rank of truth, and which band is the
  sparse discriminative one (occupancy per band, per `BASELINES.md`'s mechanism).

## Sub-agents (≤ 2, Haiku, bounded)

- (a) literature scan with citations: LiDARsim (Manivasagam 2020, surfels + Embree),
  PCGen (first-peak averaging), splat/surfel rendering, sim-to-real fidelity metrics
  (per-ray range error, drop-rate, Chamfer/DCD/F-score, BEV JSD). Output: a cited list for the
  doc's related-work paragraph. No design decisions.
- (b) Phase 1 measurement script (`tools/synth_measure.py`) per the spec above. I spot-check on 2
  scans before using its numbers; thresholds and verdicts stay with me.

## Files

| file | action |
| --- | --- |
| `tools/synth_measure.py` | new (Phase 1) |
| `tools/synth_raycast.py` | new (Phase 2) |
| `tools/synth_validate.py` | new (Phase 3) |
| `tools/synth_building.py` | new (Phase 4, conditional) |
| `docs/SYNTHETIC_DATA_V2.md` | new: root-cause table, sensor model, renderer design/knobs, pre-registered thresholds, before/after tables (calib + held-out), what synthetic is/isn't for, judge Q&A, open risks |
| `docs/EXPERIMENTS.md` | **H24** entry (H23 is taken); append-only, re-read before editing (parallel session) |
| `cmds.md` | §15 with copy-pasteable commands |
| `README_SOLUTION.md:339` | fix "~50–90k" → "53,674–57,499 (one return per beam, 32×1800)"; `:224` update the synthetic row after results |
| `.gitignore` | `synth_v2/` rendered scans (regenerable), keep `out/synth_v2/*.md|csv|json` |
| memory | update `degraded-data-primary`, `vision-direction-constraints` (synth un-parked by explicit request, 2026-09-17) |

Parallelism: ≤ 19 workers total, `OMP_NUM_THREADS=1` for pipeline lanes (memory rule).

## Verification

1. Phase 2 unit checks: render at a dev pose against a synthetic box mesh with known geometry →
   ranges exact to float32; seed reproducibility (byte-identical `.pcd` on rerun); round-trip via
   `o3d.io.read_point_cloud` + `eval/io_formats.load_gt`; ring/azimuth indices recovered exactly.
2. Phase 3 calibration half → tune α/β/edge-shrink → freeze thresholds in the doc → held-out run
   → both tables in the doc, pass or fail.
3. `--lambda 0 --k 1 --band-weights legacy ...` on real must still equal `out/sub_bbs.txt`
   (nothing in the pipeline changes; guard that it didn't).
4. Phase 4: dev-like building statistics vs dev; band-weight table across buildings.
5. Deliverable 3 (≤120-word answer + follow-ups) written from the held-out numbers only.

## Order of work and rough cost

1. Phase 0 table + Phase 1 (sub-agent (b) script, my spot-check, both sets) — ~half a day;
   sub-agent (a) literature scan runs in parallel.
2. Phase 2 renderer + unit checks — ~1 day. Scene build once; 340 poses ≈ minutes.
3. Phase 3: calibration halves → freeze thresholds in the doc → held-out. Compute: pipeline on
   40 + 300 scenes × {real, old, v2} × {production, H23 base} ≈ 2,000 scenario-runs ≈ 2–3 h at
   8 workers (≤ 19 total, `OMP_NUM_THREADS=1`).
4. Doc, H24, cmds §15, README fixes, memory updates, judge Q&A.
5. Phase 4 only if Phase 3 passes on held-out of at least dev-40.

## Open risks (to carry into the doc)

- Thin structure (trusses, rack beams) with 6 cm sampling + 2.3 cm noise: surfel normals degrade;
  the blob fallback may over-occlude. Judged by ring-group hit agreement, not by eye.
- Edge overhang of up to α·s ≈ 5 cm per splat can close real gaps narrower than ~10 cm.
- Global scene memory (est. 4–5 GB); fallback crop.
- The +2.7 mm x-bias's origin: if it is an organiser-simulator artefact rather than a map-frame
  offset, a faithful renderer will *not* reproduce it either way — the control disambiguates
  only partially.
- Even a passing renderer proves fidelity to *this* simulator on *this* map; new-map transfer
  is inferred, not measured, until the tie-breaker data exists.
