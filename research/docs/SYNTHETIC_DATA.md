# Synthetic scenario generation — SUPERSEDED

> **SUPERSEDED by [`H16_ROBUSTNESS_PLAN.md`](H16_ROBUSTNESS_PLAN.md).** Phase 4
> (generate 500 poses + peak dump) is **cancelled** and will not be run. The
> robustness evidence it was meant to produce now comes from *degrading the real
> dev scans* (H16), which carries no generator-fidelity gap (the ICP 8.6x-tighter
> and FFT +11.4% caveats below) to defend. This document is retained for its
> fidelity findings and the two closed negative results, not as a live plan.

---

# Synthetic scenario generation — working plan

Purpose: λ's optimal interval (0.069, 27.19) currently rests on **one** scenario.
`000014` is the only dev case where the true pose is not the FFT argmax, so every
bound on λ is an n=1 result. Generating hundreds of additional scenarios from the
prior map turns that into a distribution.

`docs/RULES.md` explicitly permits this: rendering virtual scans from the prior
map is "a legitimate, encouraged technique (baselines B1/B2 use variants of it
themselves)."

**Status: Phases 0-3 complete and passing. Phase 4 not started.**

---

## Working method

One phase at a time, with a review gate between each:

1. Specify the phase precisely against the Phase-0 measurements.
2. A subagent on a weaker model writes the code.
3. High-effort review: correctness against spec and measured targets, the
   hygiene rules below, and the named failure modes.
4. Run that phase's verification. Do not start the next phase until it passes.
5. Log the outcome to `EXPERIMENTS.md`, negative results included.

### Progress

- [x] **Phase 0** — measure the real scans (results below)
- [x] **Phase 1** — generator `tools/synth_scan.py`
- [x] **Phase 2** — calibrate (re-gated mid-phase, see Results)
- [x] **Phase 3** — acceptance gate **PASSED**
- [x] **Phase A** — proposed fidelity fix: measured, cancelled (see verdict below)
- [ ] **Phase 4** — generate 500 poses and dump the peak table

---

## Parameter separation contract

The generator and the localisation stack must stay independent, or the dataset
cannot fairly evaluate the method.

| owns | parameters | file |
| --- | --- | --- |
| **generator** (sensor physics) | `BEAMS`, `AZIMUTHS`, elevation table, range limits, `sigma_range`, splat `k_max`, `p_dropout` | `tools/synth_scan.py` only |
| **localiser** (search + selection) | `RESOLUTION_M`, `YAW_STEP_DEG`, `ICP_CROP_RADIUS_M`, `K`, NMS radius, `lambda` | `tools/bbs_blend.py` only |

- **No imports in either direction.** `synth_scan.py` must not import the
  localiser, and must not be imported by it.
- **One genuinely shared constant**: `SENSOR_HEIGHT_M = 1.0`, a physical rig fact
  from `docs/SENSORS.md`. The generator *places* the sensor there; the localiser
  *assumes* it. Defined locally in each. **Never fitted.**
- **Calibration discipline — the rule that actually enforces separation.** The
  generator is calibrated on **scan statistics only** (Phase 2). The `bl_bbs`
  score in Phase 3 is a **one-way accept/reject gate, never an optimisation
  target.** Tuning the generator until the score reads 97.74 couples the two and
  voids the dataset. A Phase 3 failure means fix the physics, not the number.
- **Interface identity**: `synth/A/<id>/` mirrors `scenarios/dev/A/<id>/` exactly,
  so `--scenarios synth/A` and `--scenarios scenarios/dev/A` are interchangeable
  for every existing tool.

---

## Phase 0 — measurements (done, do not re-run)

| quantity | measured |
| --- | --- |
| map | 8,803,272 pts, float64, x -0.02..161.22, y -0.39..98.02, z -0.06..12.19 |
| map self NN spacing | median **0.056 m**, mean 0.058, p90 0.086 |
| real scan size | mean 57,209 / 57,600 beams = **99.3% fill** (min 53,674) |
| residual, scan@GT -> map | median **0.040 m**, p99 0.09-0.26, **0.000 fraction beyond 1 m** |
| ICP fitness @ GT | mean **0.407**, sd 0.093, range 0.255-0.563 (n=10) |
| beam elevations | **32 rings at linspace(-15, +45, 32), spacing 1.935 deg** |
| azimuth | 1799/1800 bins at 0.2 deg |
| range | min 0.69, max 68.16, **no returns at the 70 m cap** |

### Finding 1 — ICP fitness is a local-enclosure statistic

`refine_pose` crops the map to a 5 m radius while scans reach 70 m, so scan
points beyond the crop can never match. Measured
`corr(fitness@GT, frac(r < 5 m)) = 0.995`, and `frac(r < 5.3 m)` tracks fitness
to within 1-2% on every scenario:

| scenario | fitness@GT | frac(r<5.3) |
| --- | --- | --- |
| 000000 | 0.4922 | 0.4834 |
| 000005 | 0.5625 | 0.5740 |
| 000008 | 0.2550 | 0.2519 |

Fitness is approximately *the fraction of returns inside the crop*. **The
calibration target is the scan's range distribution, not its cleanliness.**

This also explains H4: alias fitness differences of 0.001-0.004 are differences
in *local enclosure* between two bays, which is why they behave as noise.

### Finding 2 — there is no clutter to model

Zero residual mass beyond 1 m, median 0.040 m, consistent with map sampling
density plus 0.02 m range noise. No unmapped objects, no systematic registration
offset. Therefore:

- `clutter_frac` models something that does not exist
- `p_dropout` ~ 0.007
- `sigma_range` = 0.02 m sits 15x below the 0.3 m correspondence gate

**All three are near-no-ops. Do not build a knob framework.**

### Finding 3 — the naive renderer is already wrong, where it matters

Running `render_search_animation.py::simulate_scan` logic against the real map at
real GT poses:

| scenario | real frac(r<5.3) | synthetic | ratio |
| --- | --- | --- | --- |
| 000000 | 0.4834 | 0.2404 | 0.50x |
| 000008 | 0.2519 | 0.1484 | 0.59x |
| 000014 | 0.4406 | 0.2215 | 0.50x |

Total point count is 0.92-0.98x real — **looks fine** — while the near field is
half. Predicted synthetic fitness ~0.24 against a real 0.41.

**Cause.** At 5 m an azimuth bin is `5 * 0.00349 = 1.7 cm` wide against a map
spacing of 5.6 cm, so most near-field bins hold no map point. Beams aimed at near
geometry slip between samples and register on the far wall behind — points are
**relocated, not lost**. This is simultaneously the "fitness mismatch" and the
"seeing through racks" failure; one root cause.

Angular sampling equals map spacing at **azimuth r ~ 16 m** (holes below) and
**elevation r ~ 1.7 m** (fine almost everywhere). Azimuth is the whole problem.

> **Point count is a misleading validation metric.** A gate of "point count
> within 2x of real" passes a generator that is 50% wrong on the quantity that
> drives everything. Gate on `frac(r < 5.3 m)`.

---

## Phase 1 — Generator

New `tools/synth_scan.py`, self-contained (no imports from other `tools/`
modules — the submission-hygiene rule from `bbs_blend.py`).

Start from `render_search_animation.py::simulate_scan` (spherical z-buffer,
SENSORS.md spec, sigma = 0.02 m range noise), with these corrections:

1. **Azimuth splatting — the primary fix, not an optional extra.** Give each map
   point the angular footprint its spacing deserves:
   `k_az(r) = clip(ceil(0.056 / (r * 0.00349)), 1, k_max)` — about 8 bins at 2 m,
   3 at 5 m, 1 beyond 16 m. One `np.repeat` over the near-field subset; the
   z-buffer structure is unchanged. `k_max` starts at 9.
2. **Exact ring elevations.** Snap to the 32 measured `linspace(-15, 45, 32)`
   elevations rather than 32 uniform bins across the span (1.935 vs 1.875 deg).
   Measured effect is small (0.2404 -> 0.2429): correctness, not a fix.
3. **Per-pose RNG seed.** `simulate_scan` uses a fixed module-level `SCAN_SEED`;
   hundreds of scenarios must not share one noise realisation.
4. **Speed.** float32 map at load; 5 m plan-cell prefilter gathering only cells
   intersecting the 70 m circle. Measured baseline 1.3-2.0 s/pose unoptimised.
   **Keep the sort-based z-buffer** (`lexsort` + `np.unique`, the idiom in
   `projection.remove_occluded`); benchmark `np.minimum.at` before adopting it,
   as unbuffered `ufunc.at` is frequently slower than sorting.

**Pose sampling**: free-space mask from the rack bands eroded by the robot
footprint; sample x, y, yaw **continuously** — never snapped to the 0.25 m grid
or the 3 deg yaw step, which would delete discretisation error and inflate every
downstream result. Use the map's own bounds (x starts at -0.02, not 0).

**Output** mirrors the real tree: `synth/A/<id>/{lidar.pcd,meta.json,calib.json}`
and `synth/gt/A.txt`. No `camera.png` — the map is textureless, so vision
baselines are out of scope for this set. Round-trip one file through
`o3d.io.read_point_cloud` and `io_formats.load_gt` immediately; a format bug here
surfaces hours later as a mystery score of 1.64.

---

## Phase 2 — Calibrate (one knob, not three)

Render at the 40 real GT poses and match the **range distribution**:

- Primary: per-scenario `frac(r < 5.3 m)` within +/-0.02 of the real value.
- Then confirm ICP fitness @ GT lands at mean ~0.41, spread ~0.25-0.56.
- Secondary: total point count ~99% fill, and the full range histogram.

The only real free parameter is `k_max`. If fitness is still low after the
near-field fraction matches, the remaining gap is occlusion, not sampling —
investigate before adding knobs.

---

## Phase 3 — Acceptance gate

```bash
.venv/bin/python baselines/bl_bbs/run.py --scenarios synth/A \
    --map map/prior_map.pcd --out out/sub_synth.txt --workers 8
.venv/bin/python eval/score.py --submission out/sub_synth.txt \
    --gt synth/gt/A.txt --track A --split dev --method synth --out-dir out/results
```

| check | pass | fail means |
| --- | --- | --- |
| `frac(r<5.3)` vs real, per scenario | within +/-0.02 | near-field sampling still wrong |
| fitness @ GT distribution | mean 0.41 +/- 0.05 | lambda breakpoints will be scaled wrong |
| `bl_bbs` score | ~97.74 | **100.00 -> too clean; stop, return to Phase 2** |
| runner-up FFT pct spread | matches the real top-5 distribution | z-buffer leaking through racks |
| misses 000014 | **signal, not a gate** | see below |

The 000014 miss is deliberately **downgraded from a hard gate**: it hinges on a
0.53% FFT margin, far finer than the generator's fidelity, so it can flip either
way for a perfectly good generator. Treat it as corroboration; the score and the
runner-up-spread rows are the real gates.

---

## Phase 4 — Generate and dump

- 500 poses. One expensive pass, then everything downstream is arithmetic.
- Extend `tools/topk_peak_dump.py` to dump the top ~200 peaks at 0.5 m
  suppression with ICP on each:
  `scenario, rank, x, y, yaw, fft_raw, fft_pct, icp_fitness, icp_rmse, err_t, err_r, is_truth`.
  K becomes a rank filter, NMS radius becomes post-hoc greedy suppression, lambda
  comes from closed-form breakpoints — the whole (K, r, lambda) surface with no
  re-runs.
- **Verify the post-hoc NMS equivalence**: greedy suppression at radius R over the
  stored 0.5 m list must reproduce direct NMS at R. That holds only if every peak
  R would select is present in the top-200. Confirm rather than assume.
- Cost is ICP-dominated (~0.25 s per ICP measured, so ~50 s of the ~80 s
  CPU/scenario). At 8 workers, roughly 1.5-3.5 h for 500. Measure on 5 first.
- No tier labels ship with this repo (`--tiers` is an optional private CSV), so
  tier-matched stratification is not directly actionable. Either compute an
  alias-count proxy per pose and stratify on that, or report untiered and say so.

---

## Honest assessment of the premise

The dev scenarios are themselves simulator output, so this is not a sim-to-real
leap — it is reproducing the same generator, and the measured scan/map agreement
(0.040 m median, no clutter) confirms the gap is small. The plan is likely to work
**once the near-field sampling is fixed**. Without that fix it would produce
fitness ~0.24 against a real 0.41, and every lambda bound harvested would be
scaled wrong while every surface-level check looked fine.


---

# Results (Phases 1-3)

## Phase 1 — generator

`tools/synth_scan.py`. Standalone: stdlib + numpy + open3d + scipy.ndimage only,
no imports from `tools/` or `baselines/`. Reviewed against spec — closed-form ring
assignment, symmetric odd-k azimuth splat mapped back to pre-splat indices,
sort-based z-buffer, noise along the ray, rotation by -yaw. **Prefilter verified
lossless**: prefiltered vs full-map render at the same pose and seed are
bit-identical. **0.54 s/pose** at 4 workers.

## Phase 2 — calibration, and why the gate was changed

`k_max` swept against the real near-field target (`frac(r<5.3m)`), all 40 poses:

| k_max | mean | bias | \|diff\| mean | max\|d\| | within +/-0.02 | corr |
| --- | --- | --- | --- | --- | --- | --- |
| 1 (no splat) | 0.2068 | -0.189 | 0.189 | 0.390 | 0/40 | 0.681 |
| 3 | 0.3567 | -0.039 | 0.049 | 0.239 | 8/40 | 0.755 |
| **5 (chosen)** | **0.4193** | **+0.024** | **0.041** | 0.169 | 11/40 | 0.782 |
| 7 | 0.4385 | +0.043 | 0.054 | 0.162 | 7/40 | 0.799 |
| 9 | 0.4452 | +0.050 | 0.059 | 0.169 | 7/40 | 0.810 |

Real target: mean 0.3956, sd 0.0758.

**The +/-0.02 per-scenario gate is not reachable by `k_max`.** `|diff|` bottoms out
at 0.041 and max error stays ~0.17 at every setting; errors run -0.11 to +0.17, so
they are not a constant bias a single cap can remove. Root cause: the splat gives
every point the same angular footprint from one global spacing constant (0.056 m),
ignoring local map density (p90 0.086) and surface incidence.

**The gate was therefore re-specified.** lambda is derived from *within-scenario*
differences between candidate peaks, not from absolute per-scenario fitness. A
uniform level offset cancels in those differences; compressed peak-to-peak spread
would not. So the real question is whether the within-scenario structure transfers:

| quantity | REAL | SYNTHETIC | verdict |
| --- | --- | --- | --- |
| alias fitness gap — max | +0.0052 | +0.0065 | same scale, +25% |
| alias fitness gap — p99 | +0.0046 | +0.0059 | same scale |
| alias fitness gap — p95 | +0.0018 | +0.0034 | same scale |
| alias fitness gap — mean | -0.0160 | -0.0125 | same scale |
| scenarios where an alias leads | 12/39 | 16/39 | comparable |
| **within-scenario fitness spread, mean** | 0.0665 | 0.0654 | **near-exact** |
| within-scenario fitness spread, sd | 0.0429 | 0.0405 | near-exact |
| **fitness@truth sd** | 0.0763 | 0.0768 | **near-exact** |
| fitness@truth mean | 0.3973 | 0.4295 | +0.032 level offset |
| runner-up fft_pct mean | 0.8628 | 0.8827 | close |
| no true peak in top-5 | 0 | 0 | matches |

**It transfers.** The structural quantities match almost exactly; the only
discrepancy is a level offset, which cancels. Conclusion: the +/-0.02 per-scenario
failure does not matter for this purpose, and the local-density renderer fix is
**not** required.

Carry this caveat forward: synthetic **overstates** fitness noise (+0.0065 vs
+0.0052), so a lambda upper bound harvested from synthetic data reads tighter than
truth. Conservative direction, but not unbiased.

## Phase 3 — acceptance gate: PASSED

| check | target | synthetic | verdict |
| --- | --- | --- | --- |
| `bl_bbs` score | ~97.74, **not** 100.00 | **98.19** | pass |
| SR@fine | 0.975 | **0.975** | exact match |
| miss set | a miss exists | **000035** | matches the peak table's prediction |
| runner-up fft_pct spread | 0.8628 | 0.8827 | pass |
| sec/scenario | 3.75 (8w) | 3.95 (8w) | comparable |

39/40 synthetic scenarios have peak 0 = the true pose, exactly as the real set
does. The generator is **not too clean** in aliasing structure, which was the
go/no-go.

### Two honest limitations

**1. The one synthetic true-margin case is degenerate.** Real 000014 has the true
pose 0.53% down on FFT (margin +0.0772). Synthetic 000035 has peaks 0 and 1 at
*bit-identical* FFT scores (1090.69287109375 both) — an exact float32 tie, the true
pose losing the tie-break on array ordering. Under the blend any lambda > 0 fixes
it, so it contributes essentially **no lower-bound constraint** on lambda. This is
why 500 poses is the point.

**2. Synthetic is optimistic in convergence precision** — a "too clean" signal in a
dimension the gate did not cover. At the true peak, post-ICP error:

| | median e_t | mean e_t | median e_r |
| --- | --- | --- | --- |
| real | 4.33 mm | 10.19 mm | 0.0255 deg |
| synthetic | 0.62 mm | 1.19 mm | 0.0044 deg |

Synthetic ICP converges **8.6x tighter**, because synthetic scan points *are* map
points perturbed along the ray, while real scans independently sample the same
surfaces (~4 mm floor). Both sit far below the 0.5 m S-fine threshold so no
hit/miss changes, but it is why synthetic scores +0.45 high (98.19 vs 97.74).
**Do not use this set to estimate absolute score.** It is valid for peak-selection
structure, which is what lambda needs. Fixable if ever needed by jittering points
laterally off the map samples, not just along the ray.

---

# Phase A (proposed fidelity fix) — measured verdict: cancelled

A fix was proposed for the self-matching-ICP defect: after the z-buffer picks a
map point `p`, intersect the beam ray with the plane through `p` with normal
`n_p` and return that intersection, so returns lie on the local surface without
being map vertices. **Measured, it does not work, and it was cancelled.**

## Why it cannot work

`baselines/common/icp.py:refine_pose` uses `TransformationEstimationPointToPlane`,
whose residual is `dot(q - p, n_p)`. A return constructed to lie *on the plane
through p with normal n_p* has that residual equal to **zero by construction**.
Point-to-plane ICP is deliberately insensitive to in-plane displacement — that
insensitivity is what lets it slide along surfaces — so moving returns off the
vertices but onto the tangent planes changes the minimised quantity by
approximately nothing.

## The measurement

Isotropic 3D noise is **strictly stronger** than the proposed in-plane
displacement, because it also has a normal-direction component that
point-to-plane *does* penalise. If the fix could work, this must work first.
ICP convergence error at ground truth, median over 5 scenarios (mm):

| REAL | synth | +iso 5 mm | +iso 20 mm | +iso 56 mm |
| --- | --- | --- | --- | --- |
| **3.88** | 1.31 | 1.38 | 1.58 | **1.82** |

At sigma = 56 mm — the entire measured map point spacing, 2.8x the sensor's own
20 mm range noise — synthetic reaches 1.82 mm against a real 3.88 mm, failing
the proposal's own 2.0 mm accept threshold under a perturbation far larger and
better-aimed than the fix would apply.

**Per-point displacement of any kind does not reproduce the real convergence
error.** The cause is not that returns coincide with vertices. It is that the
synthetic cloud is generated from the same geometric model ICP fits it to, so
the optimal alignment *is* the truth; zero-mean per-point noise averages out
over 57k points. Real scans differ because scan and map are two independent
samplings of the same surfaces, leaving a small correlated per-scenario
disagreement no per-point noise model reproduces.

**Rejected alternative:** a per-scenario rigid perturbation (~4 mm / ~0.02 deg
applied to the whole rendered scan) *would* reproduce 4.33 mm by construction.
It manufactures the statistic rather than deriving it from the sensor model, and
a reviewer asking how the number was obtained gets a worse answer than an
accurate limitation statement.

**Note for anyone revisiting this:** there is no cached full-map normal
estimation to reuse. The only `estimate_normals` call is inside `refine_pose`,
on the 5 m crop, recomputed per ICP call. A renderer-side normal cache would be
new work serving only the renderer (8.8 M points, ~106 MB as float32).

## The limitation statement that replaces it

> Synthetic returns are drawn from the prior map's own geometry, so ICP
> converges tighter on synthetic scans than on real ones (0.6 mm vs 4.3 mm
> median). This is inert for the purpose: ICP fitness is a coverage statistic
> gated at 0.3 m correspondence distance, ~75x coarser than that difference
> (`corr(fitness@GT, frac(r<5 m)) = 0.995`), and the within-scenario fitness
> structure lambda is derived from matches real data to within 25% — spread
> 0.0654 vs 0.0665, spread sd 0.0405 vs 0.0429, `fitness@truth` sd 0.0768 vs
> 0.0763, decision-margin correlation 0.92. Across the 40-scenario side-by-side
> no decision differs. The synthetic set is therefore used for **peak-selection
> structure only** — never to estimate absolute score or absolute accuracy.

---

# Two negative results on scan fidelity (both measured, both closed)

Prompted by the observation that synthetic scans score ~11% higher than real
ones on the FFT correlation at the true pose (1400.8 vs 1256.9). The suspected
cause was correct; both attempted fixes were not.

## Negative result 1 — lateral jitter is counterproductive

**Hypothesis.** Every synthetic return sits exactly on a map vertex, whereas a
real return sits a median of 0.041 m from the nearest map point. Displacing each
return perpendicular to its ray should reproduce that and pull the score down.

**Calibration.** The real residual is **range-independent** (median 0.0399 /
0.0424 / 0.0400 / 0.0420 / 0.0460 across the 0-5 / 5-10 / 10-20 / 20-40 /
40-70 m bands), which rules out beam divergence and implies a fixed-sigma model.
Swept against all 40 pooled (real: median 0.0413, frac>9cm 0.0294):

| sigma | median | frac>9cm |
| --- | --- | --- |
| 0.00 | 0.0134 | 0.0000 |
| 0.03 | 0.0371 | 0.0032 |
| **0.04** | **0.0425** | **0.0209** |
| 0.06 | 0.0497 | 0.0963 |

sigma = 0.04 matches the residual distribution well. **It made everything that
matters worse:**

| quantity | REAL | sigma=0 | sigma=0.04 |
| --- | --- | --- | --- |
| FFT score at truth | 1256.9 | +11.4% | **+19.7%** |
| truth/alias ratio, mean | 1.1724 | 1.1456 | 1.1443 |
| within-scenario fitness spread | 0.0665 | 0.0654 | **0.0607** |
| peak 0 correct | 39/40 | 39/40 | **40/40** (easier) |
| informative cases | 1 | 1 | **0** |

**Why.** BEV occupancy is **binary** — a cell counts 1 whether one point or fifty
land in it. Spreading points laterally *along* a surface lights up **more**
distinct cells, all still map-occupied, so the correlation goes **up**. To push
the score down, returns must land in map-**empty** cells, which requires moving
**off** the surface, not along it.

**Action.** `--lateral-sigma` default reverted to **0.0**. The flag is kept so
the result is reproducible, not because it should be used.

## Negative result 2 — the residual distribution is the wrong calibration target

The residual was chosen as the primary target on the reasoning that the FFT
magnitude, ICP convergence and near-field gaps all share one root cause and
would move together. They do share a cause, but they do **not** respond alike:
matching the residual to within 3% moved the FFT score 8 points further from
real and reduced the aliasing the dataset exists to capture.

**The deeper point: the FFT magnitude gap does not matter.** lambda is computed
from `fft_pct_of_peak0 = fft_score / peak0_fft_score` — a **ratio**, so a uniform
scale error cancels exactly. An 11% inflation is arithmetically invisible
downstream. The quantity that matters is the truth/alias *ratio* distribution,
and that already matched at sigma = 0 (1.1456 vs real 1.1724).

**Conclusion on synthetic data quality.** It matches where it counts —
truth/alias ratio, near-tie pool (5 vs 3), within-scenario fitness spread (0.0654
vs 0.0665), decision-margin correlation 0.92, `bl_bbs` SR@fine 39/40 both, and
sec/scenario within 1%. It differs only where the difference is inert: absolute
FFT magnitude (cancels in the ratio), ICP convergence (75x below the 0.3 m
correspondence gate) and the residual distribution (a proxy, not a target).

## What was kept

**Rejection sampling on point count** (`--min-points`, default 53000). Real scans
span 53,674-57,499 points; one sampled pose produced 44,625. This is a genuine
improvement, enforced empirically against the real range rather than by
diagnosing the cause. Note the cause is *not* map-boundary proximity — that pose
sat 1.86 m from the edge and the closest real pose is 1.85 m.

## F2 — the one mechanism not yet tried (future work)

Only returns landing in map-**empty** BEV cells can lower the FFT score, and the
sole physical source of those is **off-surface returns**: mixed pixels, where a
beam straddling a depth discontinuity returns a range between the near and far
surface, placing the point in free space between them.

Evidence it is the missing population: real's residual p99 is **0.2957 m** — 1%
of real points sit ~30 cm from any map point, which lateral jitter at sigma=0.04
reproduces only to 0.0996 m. Points that far off a surface are exactly those that
fall into empty cells.

**Sketch.** During the z-buffer pass, detect beams whose neighbouring beams
differ sharply in range (a depth edge). For a small fraction of those, return an
intermediate range drawn between the near and far hit instead of the near one.
Calibrate the fraction against real's p99 = 0.2957 and frac>9cm = 0.0294.

**Target to judge it by — not the residual.** Use the FFT score at truth
(1400.8 -> 1256.9, i.e. -11.4%) while the must-not-regress table above holds.
Given negative result 2, do not calibrate on the residual distribution again.

**Priority: low.** The gap it would close is provably inert for lambda (the ratio
cancels it). Worth doing only for presentation completeness, or if a later use of
the synthetic set depends on absolute correlation magnitude.
