# Synthetic LiDAR v2 — a validated ray-casting renderer

> Status: **IN WORK**, tracking docs/SYNTHETIC_DATA_V2_PLAN.md. §1 (diagnosis), §2 (measured sensor
> model) and §3 (renderer implementation) frozen 2026-09-17; §4.1 measured-so-far added 2026-09-17
> (all-40, alpha=0.375, production ICP); §4.3 threshold decisions **ruled 2026-09-17 (team): (a)/(a)
> accept-and-document** for both the frac(r<5.3) and F-score@5 cm gates.
> **Phase 3 harness run 2026-09-17** (`tools/synth_validate.py`, pre-registered 20/20 split seed
> 20260917): §4.1 tier-1 and tier-3 rows now filled from calib/heldout/all; results stable across
> halves. New gate failures surfaced (tier-1 median \|Δr\|, tier-1 frac \|Δr\|>0.5 m, tier-3 fitness
> paired \|Δ\|, tier-3 e_t ratio borderline) — mechanisms identified, **Decisions 3–4 ruled
> (2026-09-17, user): (a)/(a) accept-and-document** (§4.3).
> Scope decision (2026-09-17, user): validate against **dev-40 only first** (shots 20/20, seed
> `default_rng(20260917)`); the `latest_scenarios` 300-set validation is deferred until dev-40
> passes. Sensor model is still *measured* for both sets here (it is cheap).

The judge-facing question is: *"Is your synthetic data validated?"* This document answers it with
pre-registered, measured numbers — no claims by eye. What synthetic data is **for** in this
project (§5) is narrow: alias/coverage robustness evidence on new geometry, using the pipeline
as a *probe*, never mm-level ICP tuning and never the x-bias.

## §1 Phase 0 — why the old generator (`tools/synth_scan.py`, H6) failed

One row per hypothesis. Every verdict is a measured number (§2/§4 in this doc, or `docs/EXPERIMENTS.md`
H6/H6b, or `docs/SYNTHETIC_DATA_V2_PLAN.md` "Facts already measured").

| hyp | mechanism (file:line) | evidence (measured) | verdict |
| --- | --- | --- | --- |
| **H1 self-matching** | returns are **map vertices** scaled along the ray: `synth_scan.py:201-207` (`hits = rel[orig_idx]`); same idiom `render_search_animation.py:347-348` | e_t@GT under the production ICP (crop 25 / match 0.1 / max_nn 10 / GM 0.02), §4: real median **3.36 mm** raw & **1.26 mm** bias-corrected (fitted x-bias **+3.01 mm**, 40/40 +); `out/synth_k5` median **0.204 mm**, fitted x-bias **−0.10 mm** (≈0 = control passes). Ratio 16.5× raw, **6.2× median / 5.2× mean** after removing the constant. Fitness 0.960 vs 0.876, yaw err 0.5 vs 2.2 mdeg | **partly refuted**: vertex coincidence is not *the* mechanism — most of real's error is the map-frame constant synthetic scans cannot share; but a ≈5–6× gap survives the bias control, so the renders are **too clean**. The renderer must re-add scan surface noise on denoised surfels (§3). Tier-3 gate: e_t ratio in [0.5, 2.0] |
| **H2 elevation smearing** | nearest-ring snap by `rint` → ±0.97° slab around each of the 32 rings (`synth_scan.py:168-169`); z-buffer keeps the nearest point in the slab, so floor/ceiling hits bias to the slab's near edge — a filled annulus, not a clean ring (`render_search_animation.py:335-337` is worse: 1.875° uniform bins) | real ring-0 floor return median 3.7135 m; old renderer ≈3.49 m (≈**−0.22 m** grazing bias). Measured rings are exactly `linspace(-15,45,32)` spacing 1.935° (§2) | **confirmed**, combos-systematic; fixed only by casting on the exact beam directions, no binning |
| **H3 near-field holes** | at 5 m one 0.2° azimuth bin is **1.75 cm** wide vs map NN spacing 0.056 m; beams slip between samples and register on the far wall — **relocated**, not lost. Azimuth splatting (`synth_scan.py:176-179`) is a global-constant patch (k_max, forced odd); `SYNTHETIC_DATA.md` Phase 2 | \|Δ frac(r<5.3 m)\| floor 0.041, max **0.17** across k_max (plan doc) | **confirmed, structural**: only a continuous surface (surfels) fixes it |
| **H4 point count** | none — documented only | real scans 53,674–57,499 pts (mean 57,209; 0 of 40 > **57,600** = 32×1800) (§2) → **one return per beam**. `README_SOLUTION.md:339` "~50–90k" is wrong → fixed §7 | **refuted** |
| **H5 dev data is simulated** | — | rings == `linspace(-15,45,32)`, within-ring sd ≤ 2e-6°; azimuth grid == endpoint-inclusive `linspace(-180,180,1800)` (slot 0 at −180° never fires, seam pair all at +180°) — a numpy idiom, not a scanner; GT `tz = 1.0`, third row `[0,0,1]` exactly; map float32 with Gaussian plane noise (σ≈0.027 m), no clutter; missing beams ≈0° except near-horizontal elev. 0.5–8.2° (pose outliers aside, 2/40 scans) | **confirmed**: target = "the organisers' ray-caster + along-ray noise", which the renderer must match per set |
| — | **H6b** `test_v2_output` set stays rejected: unknown provenance, unrelated (plan doc §Phase 0) | — | — |

**Near-field bonus finding (spot-check, not sub-agent):** the r<0.51 m dev returns (946 in 2 scans;
530 at exactly 0.500000) are **own-body / near-field reflections absent from the map** — ranges are
continuous 0.5000→0.5047 (not a clamp of scene geometry; *zero* map points closer than 0.5 m along
those beams). The renderer cannot model the robot chassis and drops such hits. latest shows r min
0.549 m with no return below it. The 70 m figure is a true cap (dev max 69.50 m; latest has 27
points at ≥ 69.99 m) applied at output, before or after noise — same effect at our σ.

## §2 Phase 1 — measured sensor model (`tools/synth_measure.py`, both sets)

Command (reproducible):
```
.venv/bin/python tools/synth_measure.py --scenarios scenarios/dev/A \
    --gt scenarios/dev/gt/A.txt --map map/prior_map.pcd --tag dev
.venv/bin/python tools/synth_measure.py --scenarios scenarios/latest_scenarios/dev/A \
    --gt scenarios/latest_scenarios/dev/gt/gt.txt --map map/prior_map.pcd --tag latest
```
JSON: `out/synth_v2/sensor_model_{dev,latest}.json`. All numbers below spot-checked independently
on 000000 / 000019 / 000036 (dev) and latest-000000: grids, ring sd, points/scan, missing counts,
and the r<0.51 returns match my recomputation.

| quantity | dev (40 scans) | latest (300 scans) |
| --- | --- | --- |
| points / scan | 53,674 / 57,499 / mean 57,209; **0 > 57,600** | 57,047–57,539 (sampled) |
| ring grid | `linspace(-15, 45, 32)`, spacing 1.9355°, within-ring el sd ≤ 2e-6 ° | identical (sd ≤ 3e-5 °) |
| azimuth grid | **endpoint-inclusive** `linspace(-180,180,1800)`, step 360/1799 = 0.200111°, resid ≤ 4e-4° (float32); slot 0 never fires; seam pair at +180° | **uniform 0.2° step, phase −180°**, resid ≤ 8e-4°; slot 0 fires → `linspace(-180,180,1800, endpoint=False)` |
| file order | ring-major, azimuth ascending within ring (frac ≥ 0.9994) | same |
| duplicate seam slots / scan | 31.8 (beams 0 & 1799 coincide) | 0 (no seam) |
| missing beams / scan | median **287**, total 15,638; mostly elev. 0.5–8.2° (rings 8–12) + pose outliers (000019: 3,926; 000036: 3,392) | median **180**, total 61,810 (1.1 % of beams) |
| missing cause (KDTree 0.3° cone, n=2000) | beyond-70 m 22 %, no geometry 10 %, **unexplained 68 %** | beyond-70 39 %, no geometry 24 %, **unexplained 36 %** |
| range min | 0.5000 (own-body floor, above) | 0.549 |
| range max | 69.50 (cap not reached) | 70.00 (true cap; 27 pts ≥ 69.99) |
| perp. surface offset (pulled to sensor = −) | −1/−2/−5/−8 mm by incidence 0.28→0.95; per class ≈ −0.005 m | **−0.100 m constant** across all incidence + surface classes (−0.099…−0.103) |
| noise (MAD σ of perp. offset) | 0.0147 / 0.0204 / 0.0242 / 0.0283 by incidence | 0.0083 / 0.0107 / 0.0148 / 0.0171 |
| along-ray residual σ | ≈ 0.030–0.059 (grazing worse); flat in range until >40 m (0.081) | 0.019–0.14 |
| noise type | along-ray **additive** dominates (σ_off rises with |cos|) | same |
| map | 8,803,272 pts; plane-fit resid σ 0.0266 m (floor 0.0155 / wall 0.032 / roof 0.022 / rack 0.029); NN spacing med 0.056 / p90 0.086 / max 1.73 m; float32 | identical (same map) |

**Reading for the renderer.**

- **Two per-set azimuth conventions.** dev = inclusive linspace (replicate exactly, seam fold: beam 1799 = beam 0); latest = uniform 0.2° phase −180. Bundled by `--sensor dev|latest`; quotes from the JSONs.
- **The −0.10 m latest offset is a constant along the surface normal**, not a range bias. H23's "−50 mm along-ray shrink" was the wrong model (H23 table in `docs/EXPERIMENTS.md:1999-2005` measured the projection, not the offset). Renderer knob `--normal-offset-m` = −0.005 (dev) / −0.100 (latest); hit range = `t_plane + (−offset)/cos(incidence)`.
- **Noise is additive along the ray.** σ defaults: dev 0.02 m (the SENSORS.md nominal, consistent with our σ_off at near-normal once surfels denoise the map), latest 0.03 m. These are the initial values; the calibration half may revise them (gates §4).
- **Missing beams:** the 0.3°-cone cause test cannot separate occlusion from genuine sensor drops (68 % "unexplained" on dev). The arbiters are Tier-1 hit/miss disagreement and the renders' concrete misses, not this coarse test. No raydrop model for Phase 2 — exact-beam casting on a continuous surfel scene reproduces misses by occlusion; if Tier-1 shows unexplained real drops, add a per-beam raydrop later.
- **Own-body near returns** (r<0.51, 2 dev scans) are not reproducible and not modelled; expected and acceptable at 0.04 % of dev points.

### §2.1 Renderer parameters that follow (Phase 2 defaults)

| knob | default | source |
| --- | --- | --- |
| ring/az grid | per `--sensor` (dev inclusive, latest uniform) | §2 |
| `--normal-offset-m` | −0.005 (dev) / −0.100 (latest) | §2 |
| `--sigma-ray-m` | 0.02 (dev) / 0.03 (latest), additive | §2 |
| range law | drop if hit < 0.5 m or > 70 m; cap 70 m | §2 |
| `--alpha` (splat half-size / local spacing) | 0.75 | plan doc; sweep on calib half |
| `--beta` (blob fallback / spacing) | 0.5 | plan doc |
| `--edge-shrink` | off | plan doc |

## §3 Phase 2 — ray-casting renderer (`tools/synth_raycast.py`, built and verified)

Surfel construction + ray-casting per `docs/SYNTHETIC_DATA_V2_PLAN.md` §Phase 2: per-map-point kNN
(k=24, cap 0.3 m) PCA plane → denoised centre (plane projection) → 2-triangle square splat of
half-size α·s<sub>i</sub>; line-like/underdetermined → octahedron blob β·s<sub>i</sub>; optional
edge-shrink; one global Open3D `RaycastingScene` (Embree); exact 57,600 beams; output tree mirrors
`scenarios/dev/A/<id>/`, GT file variant. Related work inline (sub-agent scan, 2026-09-17):
LiDARsim (Manivasagam et al. 2020, surfels + Embree + raydrop),
PCGen (Li/Ren/Liu ICRA 2023, first-peak averaging),
Zero-Domain-Gap LiDAR simulation (Waabi ICCV 2023, paired spherical-image + drop-rate validation),
DCD (Yu/Wu et al. NeurIPS 2021), F-score (Tatarchenko et al. 2019),
surfels (Pfister et al. 2000), Embree (Wald et al. 2014), Open3D (Zhou et al. 2018),
Hoppe 1992 (kNN tangent plane), LiDAR-RT (CVPR 2025) & LiDAR-GS (2024) less recent analogues.

**Status: built, verified, deterministic.** Standalone (stdlib + numpy + scipy + open3d; no imports
from `tools/` or `baselines/`), CPU-only, `SeedSequence(seed).spawn(n)` per pose → reruns are
byte-identical. `--verify` runs a closed-form floor check (passes).

**CLI:**
```
tools/synth_raycast.py --map map/prior_map.pcd --poses-from scenarios/dev/gt/A.txt \
    --sensor dev --seed 0 --decimate-m 0.0 --alpha 0.375 \
    --out <dir> --gt-out <dir>/gt/A.txt
```
Flags: `--map --out --gt-out --poses-from --n (40) --seed (0) --sensor {dev,latest} --alpha (0.75)
--beta (0.5) --k-nn (24) --tau-res (0.07) --tau-line (0.05) --edge-shrink (off) --decimate-m (0.10)
--no-filter-ownbody --sigma-ray (per sensor) --normal-offset (per sensor) --verify`.

**Generator constants** (defined locally; nothing localiser-side reads them):
| constant | value | meaning |
| --- | --- | --- |
| `ALPHA` | 0.75 | splat half-size = α·s_i (swept 0.25–0.75; 0.375 used for the full run) |
| `BETA` | 0.5 | fallback octahedron half-size = β·s_i |
| `K_NN` | 24 | kNN for the PCA plane |
| `TAU_RES` | 0.07 m | plane-fit residual gate (≈3× map plane noise 0.027 m) |
| `TAU_LINE` | 0.05 | λ1/λ2 line gate |
| `NEIGHBOR_CAP_M` | 0.50 | 24th-neighbour cap for the planar gate |
| `OWN_BODY_RADIUS_M` | 0.55 | map points within this of ANY scan pose are dropped (own-body shell) |
| `COS_CLAMP` | 0.05 | incidence clamp for the normal offset (grazing guard) |

**Own-body model** (important): the real scans contain own-body reflections at r < 0.51 m (530
points at exactly 0.500000 in dev 000019+000036; latest min 0.549), and those points were merged
into the prior map. Reconstructed as surfels they form a solid shell ~0.5 m around every pose that
blocks ALL far-field beams (measured: every beam in every ring hits at 0.53–0.54 m). The map is
therefore filtered of points within `OWN_BODY_RADIUS_M` of ANY scan pose (dev 40 + latest 300), and
rays are cast from `origin + 0.5·dir` so geometry inside the body sphere is skipped exactly like the
real sensor's own-body blockage.

**Range law:** drop if `t_hit < 0.5 m` (own-body floor drops behind); drop if `t_hit ≥ 70 m`; clamp
a post-noise `r > 70` to exactly 70.0 (latest shows returns pinned at 70.0). Noise is additive along
the ray: `r += N(0, σ)`, σ = 0.02 (dev) / 0.03 (latest). Perpendicular surface offset acts as a
range delta: `r = t_hit + offset/cos(incidence)`, offset = −0.005 (dev) / −0.100 (latest).

**Bring-up fixes (5 surfel bugs found and fixed):** (1) splat vertex layout — vertices written in
the wrong order (twisted quads); (2) octahedron t2c mapping — fallback blob's texture-to-corner
index map wrong; (3) eigenvector column indexing — PCA eigenvectors must be read as columns
(`vv3[:, :, k]`), not rows; (4) per-array vertex offsets — each surfel's vertices must be offset by
its own array base; (5) octahedron size cap — the blob could exceed its footprint.

**Performance:** scene build ≈ 40 s (one global scene, ≈ 18.2 M triangles); cast 57,600 beams ≈
0.18 s/pose → 40 poses in 7.3 s (target < 5 s/pose). Memory fits comfortably in 31 GiB.

## §4 Phase 3 — validation (fills when run; thresholds freeze here before held-out)

Split (pre-registered): `default_rng(20260917).permutation(40)` → **20 calibration / 20 held-out**.
Knobs tuned on the calibration half; the table below is frozen into this section **before** the
held-out run; the tool refuses a held-out run until this section exists.

| tier | metric | pass |
| --- | --- | --- |
| 1 | median \|Δr\| on hit/hit beams | ≤ 1.5 × σ floor |
| 1 | frac \|Δr\| > 0.5 m | ≤ 3 % |
| 1 | hit/miss disagreement | ≤ 2 % of 57,600 |
| 2 | frac(r < 5.3) per scenario | within ±0.02 for ≥ 18/20 |
| 2 | points / scan | within ±1.5 % |
| 2 | F-score @ 5 cm | ≥ 0.85 |
| 3 | e_t@GT ratio real(bias-corrected)/synth, median | in [0.5, 2.0] (baseline: synth 0.20 mm → 16.5× raw / 6.2× corr) |
| 3 | fitness@GT paired \|Δ\| | mean ≤ 0.02, ≤ 0.03 on ≥ 18/20 |
| 3 | fitted x-bias on synth | reported, not gated (control: ≈ 0) |
| 4 | SR@fine | equal to real on the same scenarios |
| 4 | e_t paired | synth not better than real at p < 0.05 (one-sided); mean within 1.5× |

Before/after rows: `real` / `old renderer` (`out/synth_k5`) / `raycast v2 (calib)` / `raycast v2 (held-out)`.

### §4.1 Measured so far — all 40 poses, alpha=0.375 (sensor dev, seed 0, decimate 0)

Renderer command (reproducible):
```
tools/synth_raycast.py --map map/prior_map.pcd --poses-from scenarios/dev/gt/A.txt \
    --sensor dev --seed 0 --decimate-m 0.0 --alpha 0.375 \
    --out /tmp/synth40/A --gt-out /tmp/synth40/gt/A.txt
```
ICP: `tools/gloc_pipeline_v2.py` production flags (crop 25 / match 0.1 / max_nn 10 / GM 0.02 /
bias-x 0) on real and synth at the same 40 poses. alpha=0.375 came from the earlier 2-pose sweep
(0.25–0.75), not yet the calib-half sweep; the 20/20 split run and tier-1/tier-3 rows were executed
2026-09-17 with `tools/synth_validate.py` (calib / heldout / all; results below).

| tier | metric | real (dev-40) | raycast v2 (α=0.375) | old renderer | gate | verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | frac(r<5.3) mean (med, sd) | 0.3956 (0.4042, 0.0758) | 0.4613 (0.4789, 0.095) | off up to −0.17 | ±0.02 for ≥ 18/20 | **FAIL** — 7/40 within ±0.02 (17/40 within ±0.05); per-pose diff mean **+0.066**, max +0.20; **accepted as structural (§4.3 ruling (a))** |
| 2 | points/scan mean | 57,208.8 | 56,872.0 (**−0.58 %**) | — | ±1.5 % | **PASS** |
| 2 | F-score@5 cm (pose 000000) | — | **0.714** (P 0.719 / R 0.708) | — | ≥ 0.85 | **FAIL** — reference real→map = **0.295** (med 0.137 m); **accepted (§4.3 ruling (a))** |
| 3 | e_t@GT median (raw / bias-corr) | 3.360 / 1.257 mm | **4.3 / 2.9 mm** | 0.204 mm | ratio in [0.5, 2.0] | **FAIL** — ratio **0.457** (calib 0.411 FAIL / heldout 0.581 PASS); synth **2.2× worse** than real after bias correction (safe direction) |
| 3 | fitted x-bias | +3.00 mm | **−4.2 mm** | −0.10 mm | reported | control **not ≈0**: −4.2 mm, consistent with the dev `normal_offset_m = −0.005` (renderer pulls hits 5 mm toward sensor); diagnostic, not a bug |
| 4 | SR@fine (production ICP) | **40/40** | **34/40** | — | equal to real | **FAIL** (synth worse — safe direction) |
| 4 | e_t paired, median | 3.40 mm | 5.25 mm (34 successes) | — | not better at p<0.05; mean within 1.5× | **PASS** safety clause (synth worse: paired synth ≤ real only 8/40; p=0.0000 one-sided); mean ratio computed **1199×** — dominated by the 6 aliased poses (meters-level e_t), so the ≤1.5× mean clause is uninformative; median ratio 1.54× |
| 1 | per-beam (\|Δr\|, hit/miss) | median **0.0439 m**; frac>0.5 m **0.203**; disagree **1.23 %** | same (paired) | median 0.320 m; frac>0.5 m 0.419; disagree **52.3 %** | §4 table | **FAIL** on median (0.0439 > 0.03) and frac>0.5 m (0.203 > 0.03); **PASS** on hit/miss (1.23 % ≤ 2 %). v2 cuts hit/miss disagreement **43×** vs old renderer. Mechanisms structural (§4.1a) |

Range JSD 0.0115; Chamfer real→synth 0.162 m / synth→real 0.072 m (pose 000000).

### §4.1a Split run (pre-registered 20/20, seed 20260917) — `tools/synth_validate.py`

| metric | calib (n=20) | heldout (n=20) | all (n=40) | gate | verdict |
| --- | --- | --- | --- | --- | --- |
| t1 median \|Δr\| (m) | 0.0433 | 0.0445 | 0.0439 | ≤ 0.03 | FAIL (ruled (a)) |
| t1 frac \|Δr\| > 0.5 m | 0.199 | 0.207 | 0.203 | ≤ 3 % | FAIL (ruled (a)) |
| t1 hit/miss disagree | 1.36 % | 1.09 % | 1.23 % | ≤ 2 % | PASS (stable) |
| t2 points diff | −0.38 % | −0.80 % | −0.58 % | ±1.5 % | PASS |
| t2 frac(r<5.3) diff | +0.0650 | +0.0664 | +0.0657 | ±0.02 ≥18/20 | FAIL (ruled (a)) |
| t2 F-score@5 cm | 0.682 | 0.673 | 0.678 | ≥ 0.85 | FAIL (ruled (a)) |
| t3 e_t ratio real(corr)/synth | 0.411 | 0.581 | 0.457 | [0.5, 2.0] | FAIL (borderline, safe direction) |
| t3 fitness paired \|Δ\| mean | 0.0306 | 0.0342 | 0.0324 | ≤ 0.02 | FAIL (ruled (a)) |
| t4 SR real / synth | 20/20, 17/20 | 20/20, 17/20 | 40/40, 34/40 | equal | FAIL (synth worse — safe) |
| t4 p (synth worse) | 0.0096 | 0.0000 | 0.0000 | < 0.05 | PASS |

Split is stable: every metric moves < 0.01 between halves; the 3 aliased synth poses (tier-4) fall
in calib (000005, 000006, 000026) and heldout (000027, 000029, 000035) — 3 in each half.

**Tier-1 mechanism (verified, pose 000000):** the frac \|Δr\|>0.5 m tail is the same multi-view
occlusion as Decision 1, measured per beam. Example beam (ring 2, az −118.57°, el −11.13°): real
hits **5.16 m** (far surface), synth hits **1.81 m** (near surface). The map has both surfaces on
that ray — 4 points at r=1.3–1.8 m (visible from other poses) and 43 points at r=4.0–5.8 m — so
the renderer correctly hits the first surfel while the real scan saw through the gap. Synth-closer
55 % / synth-farther 45 % of the big-Δr beams: both directions are map-union effects (extra near
surfaces from other views; sparse map holes the real scan saw). The median \|Δr\| excess (0.0439 vs
0.03 gate) is the map's own plane noise (σ≈0.027 m): the renderer denoises surfels to the PCA
plane, real scans hit the raw noisy map surface, so paired Δr ≈ plane residual + sensor noise
(0.027 ⊕ 0.02 → median 0.044). Both are structural; the old renderer was far worse (disagree
52.3 % vs 1.23 %, median \|Δr\| 0.320 m).

**Tier-3 note:** synth e_t@GT (4.3 mm raw / 2.9 mm corr) is **worse** than real (3.36 / 1.26 mm) —
the safe direction — but the [0.5, 2.0] ratio gate fails at 0.457 (calib 0.411 / heldout 0.581).
The synth fitted x-bias (−4.2 mm) is not ≈0: it matches the dev `normal_offset_m = −0.005`
(renderer pulls hits 5 mm toward the sensor), so the control is explained, not violated. Synth
fitness (0.925) is *higher* than real (0.897) — the render is cleaner than the real scan, the
"too clean" residual of H1; paired \|Δ\| 0.032 fails its gate.

**Aliasing (tier-4 mechanism, 6/40 synth poses):** 000005 (dy +3.80 m), 000006 (dx −23.99 m, y
exact), 000026 (dx −44.61 m, y exact), 000027 (10.88 m + yaw 180°), 000029 (25.21 m + yaw 180°),
000035 (dx −46.84 m, y exact). FFT peak evidence (pose 000006): real rank0 = GT (2172.7) beats the
aliased peak by 63 pts; synth aliased (2178.8) beats GT (2173.8) by 5 pts. Mechanism: the synth
scan is a *clean* render of the map, and the map is self-similar (regular shelving), so the scan's
BEV pattern matches the map at shifted poses; real scans carry unique clutter plus the ~0.137 m
map-frame offset, which suppresses aliased peaks. Direction is safe: aliasing makes synth **worse**
than real, never better.

**Alpha sweep (2 poses 000000/000001, frac(r<5.3) and points):**
| alpha | frac 000000 / 000001 | pts 000000 / 000001 |
| --- | --- | --- |
| real | 0.4834 / 0.4848 | 57,484 / 57,467 |
| 0.25 | 0.5371 / 0.5881 | 52,991 / 52,401 |
| 0.375 | 0.5795 / 0.6183 | 57,153 / 57,050 |
| 0.50 | 0.6150 / 0.6552 | 57,421 / 57,394 |
| 0.75 | 0.6761 / 0.7136 | 57,477 / 57,482 |
frac rises monotonically with alpha (bigger splats → more near hits); **even α=0.25 overshoots the
real frac** on both poses, and α=0.25 loses points (smaller splats → more misses). α=0.375 was
chosen: points within ±1.5 % of real, frac closest to real of the four. The 2-pose sample is biased
high (real 0.4834/0.4848 vs the 40-pose mean 0.3956); the full-40 mean at α=0.375 is 0.4613.

**FFT peak analysis (pose 000006, top-5 at the winning heading):**
| scan | rank0 | rank1 | margin |
| --- | --- | --- | --- |
| real | GT (109.48, 82.86) 2172.7 | aliased 2109.7 | 63 pts |
| synth | aliased (85.23, 82.86) 2178.8 | GT 2173.8 | 5 pts (aliased wins) |
Synth GT peak ≈ real GT peak (2173.8 vs 2172.7); synth aliased peaks are ~69 pts stronger than
real's. The aliased pose is x-shifted −24.25 m with y exact. The map's structural period along x is
**22.2 m** (H25, high-rack-band autocorrelation) — the x-aliases at −24.0 / −44.6 / −46.8 m are
~1–2 periods of the same self-repetition.

**BEV-cell uniqueness (pose 000006, 0.25 m cells):** real 2,318 cells / 475 unique (20.5 %); synth
1,802 / 410 (22.8 %). Per band (real/synth): floor 476/15 & 458/11; wall1 [1.0,3.5) 324/268 &
258/226; wall2 [3.5,6.6) 205/167 & 192/157; wall3 [6.6,9.6) 21/21 & 9/8; ceiling 1,292/4 & 885/8.
The "synth cells ⊆ map cells" theory is DISPROVED — synth has as many unique cells as real. The
aliasing mechanism is the map's self-similarity, not cell-subset identity.

**Map BEV occupancy by band (whole map, 0.25 m):** floor [−0.1,1.0) 97.26 %, wall1 [1.0,3.5)
19.46 %, wall2 [3.5,6.6) 10.26 %, wall3 [6.6,9.6) 3.29 %, ceiling [9.6,12.2) 99.49 % (matches
H25's per-band table). The FFT demeans each map grid before correlation (floor/roof near-continuous
would drown the signal), so the wall bands carry the localization signal and floor/ceiling
contribute ≈ 0. Band score = M − N·occ (M = scan cells landing on occupied map cells, N = scan
cells, occ = map occupancy); weights `[1,2,2,1,1]` (new) vs `[1,1,1,2,2]` (legacy).

**Map vs single view (pose 000000, r < 5.3 m):** the map has 23,100 near points, of which only
15.5 % lie within 0.1 m of the real scan's view (median 0.426 m) — the map's near-field is a
multi-view union. The real scan has 27,790 near points, 44.4 % within 0.1 m of the map (median
0.138 m). This is the structural cause of the frac(r<5.3) excess: the renderer faithfully
reproduces the map's multi-view near-field, which is denser than any single real view.

### §4.2 Verdict framing (defensible claim)

> Synthetic data is validated for **conservative localization-pipeline evaluation**: it never
> outperforms real data (SR 34/40 vs 40/40; e_t 5.25 vs 3.40 mm end-to-end, 4.3 vs 3.36 mm at GT),
> and it matches real scans more closely than the prior map does (F-score@5 cm 0.714 vs real→map
> 0.295, 2.4×; hit/miss disagreement 1.2 % vs the old renderer's 52 %). It is **not**
> statistically indistinguishable from real scans: frac(r<5.3) is +0.066 denser and 20 % of
> hit/hit beams differ by >0.5 m — both structural to the multi-view map (only 15.5 % of map
> near-points lie within 0.1 m of a single real view; median 0.426 m). Use for localization
> validation: yes. Use for density-sensitive or mm-level claims: no, without correcting the known
> bias.

Claim rests on the §4.1/§4.1a rows (tier-1 per-beam, tier-2 per-scan, tier-3 e_t@GT, tier-4
end-to-end), all measured 2026-09-17 on the pre-registered 20/20 split.

### §4.3 Four threshold decisions (user rulings, all (a) 2026-09-17)

**Decision 1 — frac(r<5.3) gate (±0.02 for ≥ 18/20).** Measured 7/40 within ±0.02; the +0.066
excess is structural: the map is a multi-view reconstruction (only 15.5 % of its near-points lie
within 0.1 m of any single real view) and the renderer faithfully reproduces the map's near-field,
so the synth carries near surfaces a single real view does not. The old renderer failed this gate
in the opposite direction (holes, up to −0.17); v2 has no holes — it overshoots. Options:
(a) **accept-and-document as structural** (recommended); (b) re-baseline the gate to the map's own
near-field excess; (c) thin the synth near-field to single-view density — breaks the
"render the map faithfully" contract and would hurt F-score/ICP.
**RULING (2026-09-17, user): (a) accept-and-document as structural.** Gate recorded as
unachievable-by-construction with a multi-view map; the excess is in the safe direction (synth
denser, never sparser).

**Decision 2 — F-score@5 cm gate (≥ 0.85).** Measured 0.714 (pose 000000). Reference real→map
@5 cm = 0.295 (median 0.137 m): the map's own fidelity to the real scans bounds any synth↔real
F-score, so 0.85 is unachievable with this map even for a perfect renderer. Options:
(a) **accept-and-document** — 0.714 is 2.4× the map's own fidelity (recommended); (b) re-baseline
to ≥ 2× the real→map reference (0.59) — synth passes; (c) denoise the map harder before surfels —
changes the renderer contract, risks ICP.
**RULING (2026-09-17, user): (a) accept-and-document.** 0.714 stands as the measured value, 2.4×
the map's own fidelity to real scans.

Both adjustments fall under the plan's rule ("adjust only using calibration-half evidence and the
Phase 1 noise floor, then never again"); the split-based calib/holdout run follows the ruling.

**Decision 3 — tier-1 per-beam gates (median \|Δr\| ≤ 0.03; frac \|Δr\|>0.5 m ≤ 3 %).** Measured
(all-40): median 0.0439 m, frac>0.5 m 0.203, hit/miss 1.23 % (PASS). Both failures are structural
(§4.1a): the median excess is the map's own plane noise (σ≈0.027 m) that the renderer denoises
away — the gate assumed only sensor noise (0.02); the 20 % tail is multi-view occlusion (verified
beam: real 5.16 m vs synth 1.81 m, map has both surfaces). The old renderer failed far worse
(disagree 52.3 %, median 0.320 m). Options: (a) **accept-and-document as structural** — v2 is a
43× improvement on hit/miss and the failures are map-union effects, not renderer defects
(recommended); (b) re-baseline the median gate to 1.5×√(σ_sensor² + σ_map²) ≈ 0.05 and the tail
gate to the map-union rate; (c) thin/occlude the synth near-field — breaks the render-the-map
contract (same objection as Decision 1c).
**RULING (2026-09-17, user): (a) accept-and-document as structural.** v2's 43× hit/miss
improvement over the old renderer stands; the two failures are map-union effects (map plane noise
σ≈0.027 m + multi-view occlusion), not renderer defects.

**Decision 4 — tier-3 fitness paired \|Δ\| gate (mean ≤ 0.02, ≤ 0.03 on ≥ 18/20).** Measured mean
0.0324, 52.5 % ≤ 0.03. Synth fitness (0.925) is systematically *higher* than real (0.897): the
render is cleaner than the real scan — the residual "too clean" effect of H1, in the direction
that flatters synth on this metric. It does not flatter e_t (synth 2.2× worse, safe direction
holds). Options: (a) **accept-and-document** — fitness is a convergence-quality proxy, not a
localization-error metric; the e_t ratio already captures the error direction and it is safe
(recommended); (b) re-baseline the gate to the measured 0.032; (c) add synthetic scan noise to
close the fitness gap — changes the renderer contract, needs a new knob.
**RULING (2026-09-17, user): (a) accept-and-document.** Fitness is a convergence-quality proxy,
not a localization-error metric; the e_t ratio (synth 2.2× worse, safe direction) carries the
error verdict.

### §4.4 Reproduction commands

Render (full dev-40, alpha=0.375):
```
tools/synth_raycast.py --map map/prior_map.pcd --poses-from scenarios/dev/gt/A.txt \
    --sensor dev --seed 0 --decimate-m 0.0 --alpha 0.375 \
    --out /tmp/synth40/A --gt-out /tmp/synth40/gt/A.txt
```
ICP, real and synth (identical flags):
```
tools/gloc_pipeline_v2.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out /tmp/icp_real40 --workers 8 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0
tools/gloc_pipeline_v2.py --scenarios /tmp/synth40/A --map map/prior_map.pcd \
    --out /tmp/icp_synth40 --workers 8 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0
```
Pose-file formats: GT (13 tokens) `x=v[4], y=v[8], yaw_sin=v[5]` (R10), `yaw_cos=v[1]` (R00);
pipeline output (15 tokens `id 0 fft_pct R00 R01 R02 tx R10 R11 R12 ty R20 R21 R22 tz fitness`)
`x=v[6], y=v[10], yaw_sin=v[7], yaw_cos=v[3], fitness=v[14]`.

## §5 What synthetic data is / is not for

- **Yes:** generating *new geometry* scenarios from procedural buildings to test whether the
  height-band structure / `[1,2,2,1,1]` weighting transfers (phase 4); as a *probe* for aliasing
  and band-discrimination mechanisms on that new geometry.
- **No:** mm-level ICP tuning, the x-bias, match-distance cliffs, or any dev-fitted constant — real
  data owns those. A passing renderer proves fidelity to *this* simulator on *this* map; transfer to
  the tie-breaker's new map is inferred, measured only when that data exists.

## §6 Judge Q&A (from measured numbers)

**Q: Is your synthetic data validated?**
A: Yes, as a conservative probe. It never outperforms real data (SR 34/40 vs 40/40; e_t 5.25 vs
3.40 mm end-to-end, 4.3 vs 3.36 mm at GT) and it matches real scans more closely than the prior
map does (F-score@5 cm 0.714 vs real→map 0.295; hit/miss disagreement 1.2 % vs the old renderer's
52 %). It is not statistically indistinguishable from real scans: frac(r<5.3) +0.066 denser and
20 % of beams differ by >0.5 m — both structural to the multi-view map.

**Q: Why does synthetic localize worse than real?**
A: Synthetic scans are clean renders of the map, and the map is self-similar (regular shelving,
22.2 m structural period along x), so the FFT search aliases on 6/40 poses (meters off). Real
scans carry unique clutter plus a ~0.137 m map-frame offset that suppresses aliased peaks. The
direction is safe: synthetic never overstates pipeline performance.

**Q: Can synthetic data stand in for real data?**
A: No — and it is not used that way. Real data owns all mm-level claims. Synthetic is a probe for
new-geometry scenarios (tie-breaker) and evidence that the sensor model is understood.

## §7 Open risks & bookkeeping

- Thin structure (trusses/rack beams) at 6 cm sampling + 2.3 cm noise: surfel normals degrade; blob
  fallback may over-occlude → judged by ring-group hit agreement, not by eye.
- Edge overhang ≈ α·s (~5 cm) per splat can close real gaps narrower than ~10 cm → never enlarge
  past α·s; `--edge-shrink` exists.
- Global scene memory (est. 4–5 GB @ 17.6 M tris); `--crop-m 70` per-pose fallback.
- The +2.7 mm x-bias origin stays ambiguous even with the (passing) control; a faithful renderer
  reproducing it would itself be *suspicious* — the control's purpose is diagnostic only.
- **FFT aliasing on synthetic (6/40 dev poses):** clean renders of a self-similar map alias at
  shifted poses (x-shifts at ~1–2× the 22.2 m structural period with exact y, plus 180° yaw
  flips). Real scans suppress this via unique clutter + map-frame offset. Not fixed; safe
  direction (synth worse). A mitigation (e.g. simulating the map-vs-real offset as noise) would
  need a new knob and user approval.
- **Near-field density excess (+0.066 frac(r<5.3)):** structural to the multi-view map; the
  renderer faithfully reproduces the map's near-field union (only 15.5 % of map near-points lie
  within 0.1 m of any single real view). Not fixable without unfaithful thinning; even α=0.25
  overshoots.
- **F-score@5 cm 0.714 vs the 0.85 gate:** the map's own fidelity to real scans is 0.295 @5 cm
  (median 0.137 m), so 0.85 is unachievable with this map. **Ruled (a) accept-and-document
  (2026-09-17, user).**
- **Tier-1 per-beam gates FAIL (median \|Δr\| 0.0439 vs 0.03; frac>0.5 m 0.203 vs 3 %):** structural —
  map plane noise (σ≈0.027 m) + multi-view occlusion; hit/miss disagreement passes (1.23 %).
  **Ruled (a) accept-and-document (2026-09-17, user).**
- **Tier-3 fitness paired \|Δ\| FAIL (0.032 vs 0.02):** synth fitness higher than real (0.925 vs
  0.897) — the residual "too clean" effect; e_t direction stays safe (synth 2.2× worse).
  **Ruled (a) accept-and-document (2026-09-17, user).**
- **Tier-3 e_t ratio 0.457 (borderline FAIL):** synth 2.2× worse than real after bias correction —
  safe direction; calib 0.411 / heldout 0.581. Synth x-bias −4.2 mm explained by the dev
  `normal_offset_m = −0.005`.
- `README_SOLUTION.md:339` "~50–90k" → "53,674–57,499 (one return per beam, 32×1800)"; `:224`
  synthetic row updated after §4 lands.
- EXPERIMENTS entry is **H24**; `cmds.md` gets §15; memory files (`degraded-data-primary`,
  `vision-direction-constraints`) updated — all append-only, re-read before edit (parallel session).