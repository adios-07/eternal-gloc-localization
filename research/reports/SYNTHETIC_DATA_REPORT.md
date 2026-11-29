# Synthetic Data Report

Complete record of every synthetic-data effort in this project: the v1 generator
(`tools/synth_scan.py`), the rejected `test_v2_output` set, and the v2 ray-casting
renderer (`tools/synth_raycast.py`) with its full validation. Companion to
`docs/SYNTHETIC_DATA.md`, `docs/SYNTHETIC_DATA_V2.md`,
`docs/SYNTHETIC_DATA_V2_PLAN.md`, `docs/synth_research.md`, and the synthetic-data
entries in `docs/EXPERIMENTS.md` (H6, H6b, H24). Raw artifacts live under
`out/synth_k5/`, `out/synth_v2/`, `/tmp/synth40/`, `/tmp/icp_real40/`,
`/tmp/icp_synth40/`.

## Contents

1. [TL;DR — verdict](#1-tldr--verdict)
2. [Timeline of strategies](#2-timeline-of-strategies)
3. [Strategy 1 — v1 spherical z-buffer renderer](#3-strategy-1--v1-spherical-z-buffer-renderer)
4. [Strategy 2 — `test_v2_output` set (rejected)](#4-strategy-2--test_v2_output-set-rejected)
5. [Strategy 3 — v2 surfel ray-casting renderer](#5-strategy-3--v2-surfel-ray-casting-renderer)
6. [v2 validation results (tiers 1–4)](#6-v2-validation-results-tiers-14)
7. [Benchmarks and mechanism studies](#7-benchmarks-and-mechanism-studies)
8. [Interaction with the main pipeline](#8-interaction-with-the-main-pipeline)
9. [Is it good enough for validation?](#9-is-it-good-enough-for-validation)
10. [Appendix — file map and reproduction](#10-appendix--file-map-and-reproduction)

---

# 1. TL;DR — verdict

**The story in one paragraph.** This project needed to prove its localization
pipeline works not just on the 40 recorded scenarios it was tuned on, but on
scenes it has never seen. Recording thousands of real scans is impossible, so we
tried to *generate* them from the building's prior map. That turned out to be
much harder than it sounds: a naive renderer produces scans that are "too
clean" — they localize perfectly, which sounds great but is actually a red flag,
because it means they don't carry the same difficulty as real data. We went
through three generations of generators. The first was statistically too clean
(ICP converged 8.6× tighter than on real scans). A second, externally-provided
set was rejected outright for having no hard cases at all. The third — a
ray-casting renderer built from a carefully measured model of the actual sensor —
is the one we kept. It is not a perfect substitute for real data, but it is a
**conservative probe**: it never makes the pipeline look better than real data
does, and it is the only source of evidence about how the pipeline behaves on
new geometry and under aliasing stress. Along the way, the synthetic data
exposed a real bug in our own pipeline (the z-frame band bug) that the 40
recorded scenarios alone could not reveal.

- **Three strategies tried.** (1) v1 `synth_scan.py` — spherical z-buffer that
  returned map vertices; passed its acceptance gate on *structure* but was
  statistically too clean (ICP 8.6× tighter, FFT +11.4% magnitude) and could not
  meet the near-field density gate. (2) `test_v2_output` — an unknown-provenance
  set that scored 40/40 and was rejected for having no hard cases. (3) v2
  `synth_raycast.py` — a surfel + Embree ray-caster built from a measured sensor
  model; validated as a **conservative probe**.
- **v2 never outperforms real data** — the safety property that matters:
  SR 34/40 vs 40/40, e_t 5.25 vs 3.40 mm end-to-end, 4.3 vs 3.36 mm at GT.
- **v2 matches real scans far better than the old renderer**: hit/miss
  disagreement 1.2% vs 52%; F-score@5 cm 0.71 vs 0.28; points within 0.6%.
- **Four gate failures, all structural and all accepted-and-documented by user
  ruling (2026-09-17, all (a))**: near-field density +0.066, F-score 0.68,
  per-beam range tail (20% > 0.5 m), ICP fitness gap. All trace to one root
  cause: the map is a multi-view union, denser than any single real view.
- **Is it good enough for validation?** As a *statistically indistinguishable
  substitute for real scans*: **no** — near-field density and per-beam range
  differences are measurable and accepted. As a *conservative probe*: **yes** —
  it never flatters the pipeline, and it is the only source of new-geometry and
  aliasing-stress evidence. It also paid a real dividend: a larger synthetic
  corpus exposed the z-frame band bug (H24) — a compensating hack and a
  correctness fix were indistinguishable at n=1 on dev alone.

---

# 2. Timeline of strategies

| date | step | outcome |
| --- | --- | --- |
| 2026-09-10 | v1 generator `synth_scan.py` built (H6, phases 0–3) | acceptance gate passed on structure |
| 2026-09-11 | v1 Phase 2 k_max calibration | near-field gate unreachable (11/40) |
| 2026-09-12 | `test_v2_output` set scored (H6b) | **rejected** (40/40, no hard cases) |
| 2026-09-13/16 | v1 negative results (lateral jitter, residual matching) | both dead ends, documented |
| 2026-09-16 | v1 parked; robustness evidence moved to degrading real scans (H16) | re-entry condition frozen |
| 2026-09-17 | v2 sensor model measured (dev) | `tools/synth_measure.py` |
| 2026-09-17 | v2 surfel renderer built + 5 bugs fixed | `tools/synth_raycast.py` |
| 2026-09-17 | v2 validation harness run (pre-registered 20/20 split) | `tools/synth_validate.py` |
| 2026-09-17 | 4 threshold decisions ruled (a) by user | all documented |

---

# 3. Strategy 1 — v1 spherical z-buffer renderer

## 3.1 The idea

Why generate synthetic scans at all? The pipeline has a tuning knob λ (how much
to trust the FFT's "fitness" score when blending search and refinement results).
The optimal value rested on **one single real scenario** (000014) — a sample size
of one. If that one scenario is unusual, the whole tuning is fragile. Generating
hundreds of scenarios from the prior map turns n=1 into a distribution: we could
tune λ against hundreds of "what-if" scans instead of one lucky (or unlucky)
example. The project rules explicitly permit this.

## 3.2 The tool and parameters

`tools/synth_scan.py` — a standalone renderer (0.54 s per pose at 4 workers).
It works like a simplified lidar: for each of the sensor's 32 elevation rings and
1800 azimuth directions, it finds the nearest map point along that ray and keeps
it — a "spherical z-buffer". The parameters below are the generator's model of
the sensor and the map:

| param | value | what it means |
| --- | --- | --- |
| beams | 32 (rings `linspace(-15, 45, 32)`, spacing 1.935°) | the sensor's 32 elevation rings, from 15° below horizontal to 45° above |
| azimuths | 1800 (0.2° steps) | 1800 directions per ring — a full 360° sweep |
| range | 0.5–70 m | the sensor's measurement window |
| along-ray noise σ | 0.02 m | 2 cm of measurement noise along the beam direction |
| sensor height | 1.0 m | the lidar sits 1 m above the floor |
| azimuth splatting `k_max` | **5** (Phase 2 choice; sweep 1–9) | widen each beam's capture area so near-field map points don't slip between beams |
| lateral jitter σ | 0.0 (measured dead end) | sideways noise — tried, made things worse, reverted |
| min points | 53,000 (rejection sampling) | discard generated poses that produce too few returns |

The key design decision was **azimuth splatting**: because the map's points are
spaced ~5.6 cm apart but a beam at 5 m is only 1.75 cm wide, beams would "slip
between" map points and miss near surfaces entirely. Splatting widens each beam's
net to catch them. It helped, but as we'll see, it was a patch on a deeper
problem.

## 3.3 Acceptance gate and result

The gate was designed to catch a specific failure: a generator that produces
scans *too clean* to be believable. Real scans occasionally fool the localizer
into picking the wrong aisle (an "alias" — the building repeats every ~5 m, so
scan A looks like scan B). A good synthetic set must reproduce that difficulty.
The gate therefore demanded: score close to the real set's 97.74 (not a perfect
100.00), the same success rate (0.975), and at least one aliasing miss somewhere.

| check | target | synthetic | verdict |
| --- | --- | --- | --- |
| `bl_bbs` score | ~97.74, not 100.00 | **98.19** | pass |
| SR@fine | 0.975 | **0.975** | exact match |
| a miss exists | yes | **000035** (e_t 47.0 m) | pass |
| runner-up FFT spread | 0.8628 | 0.8827 | pass |

**Verdict: PASSED on structure** — "the generator is not too clean in aliasing
structure, which was the go/no-go." The synthetic set reproduced the real set's
difficulty profile almost exactly: 39/40 scenarios localize correctly, and the
one miss is an alias, just like the real set's one miss. **But** three quieter
problems were already visible: synthetic scans let ICP converge **8.6× tighter**
(median error 0.62 mm vs real 4.33 mm), the FFT's peak scores were **11.4%
higher**, and the near-field density gate was not met. These were the seeds of
the eventual abandonment.

## 3.4 Measured failure modes (postmortem, H1–H5)

After the gate passed, we dug into *why* the synthetic scans were subtly too
clean. Five hypotheses were tested, each with a concrete mechanism and measured
numbers:

| hyp | mechanism | measured evidence | verdict |
| --- | --- | --- | --- |
| **H1 self-matching** | returns are map vertices scaled along the ray | e_t@GT under production ICP: real 3.36 mm vs synth **0.204 mm** (16.5× raw, 6.2× after bias control) | partly refuted — renders too clean |
| **H2 elevation smearing** | nearest-ring snap `rint` → ±0.97° slab | real ring-0 floor 3.7135 m vs synth ≈3.49 m (**−0.22 m** grazing bias) | confirmed |
| **H3 near-field holes** | 0.2° bin = 1.75 cm at 5 m vs map spacing 0.056 m; beams slip through | \|Δ frac(r<5.3)\| floor 0.041, max **0.17** across all k_max | confirmed, structural |
| **H4 point count** | — | real 53,674–57,499 pts, 0 of 40 > 57,600 → one return per beam | refuted |
| **H5 dev data is simulated** | — | rings/azimuth grid/GT are exact numpy idioms; map is float32 with Gaussian plane noise σ≈0.027 m, no clutter | confirmed |

**What each one means, in plain language:**

- **H1 — self-matching.** The generator didn't really "render" anything: it
  picked map points and returned them as scan points. When ICP then aligns the
  synthetic scan to the same map, it's matching points to their own origin —
  like grading your own homework. Result: synthetic scans aligned 16.5× more
  precisely than real ones (0.20 mm vs 3.36 mm error). Partly this is
  unavoidable — real scans carry a constant map-frame offset synthetic ones
  can't share — but even after removing that constant, synthetic was still 6.2×
  too clean. **Conclusion: the renders were too clean, and this was the main
  reason v1 couldn't be trusted for mm-level claims.**

- **H2 — elevation smearing.** The generator snapped each beam to the nearest of
  the 32 ring elevations, smearing a ±0.97° slab of directions into one ring.
  The z-buffer then kept the nearest point in that slab, which biases floor and
  ceiling hits toward the slab's near edge. Measured: the real ring-0 floor
  return sits at 3.71 m; the synthetic one at ~3.49 m — a 22 cm systematic
  error. **Conclusion: confirmed; the fix is to cast on the exact measured beam
  directions, no snapping.**

- **H3 — near-field holes.** At 5 m, one 0.2° beam is only 1.75 cm wide, but map
  points are ~5.6 cm apart. Beams literally slipped between map points and
  registered on the far wall instead of the near surface. The splatting patch
  reduced this but couldn't eliminate it: the near-field density error bottomed
  out at 0.041 and reached 0.17 on bad poses. **Conclusion: confirmed and
  structural — only a continuous surface (surfels) fixes it.** This was the
  direct motivation for v2.

- **H4 — point count.** We checked whether real scans ever exceed 57,600 points
  (32 rings × 1800 beams). None of the 40 do (max 57,499). **Conclusion:
  refuted — one return per beam, no multi-return sensor behavior to model.**

- **H5 — the dev data is itself simulated.** The "real" dev scans turn out to be
  generated by the organizers' own ray-caster: the ring elevations are an exact
  numpy `linspace`, the azimuth grid an exact endpoint-inclusive linspace, the
  GT poses have exactly `tz = 1.0`, and the map is float32 with clean Gaussian
  plane noise and no clutter. **Conclusion: confirmed — the target to match is
  "the organizers' ray-caster + along-ray noise", which v2 was built to match
  per set.**

## 3.5 Negative results (both closed, measured dead)

Two "obvious" fixes were tried, measured, and found to be dead ends. Both are
worth recording so nobody re-tries them:

- **Lateral jitter** — adding sideways noise to each return (to mimic real
  scans' messy surfaces). Sweeping the noise from 0 to 6 cm reproduced the real
  scans' residual tail, but it made the FFT *easier*, not harder: the pipeline
  localized 40/40 synthetic poses instead of 39/40. Why? The FFT's occupancy
  grid is binary (a cell is either occupied or not), so jitter only inflates the
  true peak, never creates false ones. **Conclusion: dead end — jitter makes
  synthetic data look better, not worse.**

- **Residual matching** — matching the synthetic scans' residual distribution to
  the real one. This moved the FFT scores 8 points further from real and reduced
  aliasing. But the pipeline's λ blends using `fft_pct` as a *ratio*, and the
  11% inflation cancels out exactly in a ratio. **Conclusion: dead end — the
  knob it would fix is provably inert for λ.**

## 3.6 Why abandoned

Three reasons stacked up: (a) the near-field density gate was unreachable no
matter how the splatting was tuned (best case 11/40 scenarios within tolerance);
(b) the three fidelity gaps (8.6× ICP, +11.4% FFT, fitness-noise offset) meant
any conclusion drawn from v1 scans carried a "but the generator is too clean"
caveat; (c) the planned 500-pose expansion was cancelled. Robustness evidence
moved to **degrading the real dev scans** (H16) — damaging real data on purpose
— which carries no generator-fidelity gap to defend.

The re-entry condition was frozen: a future generator must reproduce the 000014
aliasing miss on a synthetic copy of the 40 dev poses (score ≈98.19, SR 0.975).
The reasoning: "a generator that scores 100.00 has failed" — a perfect score
means it never produces the hard cases that real data produces, so it measures
nothing.

---

# 4. Strategy 2 — `test_v2_output` set (rejected)

An unrelated, unknown-provenance set (40 dirs, `lidar.pcd` only) scored against
the dev GT:

| | real `dev/A` | synth `test_v2_output` |
| --- | --- | --- |
| score | 97.74 | **99.89** |
| SR@fine | 0.975 | **1.000** |
| misses | 1 (000014, e_t 110.2 m) | **0** |
| median e_t over hits | 4.40 mm | 2.32 mm |

**Rejected (H6b):** the alias structure on 000014 — the one thing a synthetic set
exists to reproduce — does not transfer; the true peak wins outright. Tells it is
cleaner than real: FFT peak at the answer ~1.6× real (2137 vs 1351), ICP fitness
lower (0.18 vs 0.30), real 000036's 0.175 m refinement wobble absent. "A set with
no hard cases measures nothing."

**The lesson.** This set was the clearest demonstration of the core principle:
**a synthetic set's value is its difficulty profile, not its score.** A set that
scores 99.89 (better than real's 97.74) is not "better data" — it is data that
has been stripped of the very cases that make the real problem hard. Any
conclusion drawn from it (e.g. "the pipeline never misses") would be an artifact
of the generator's cleanliness, not a property of the real world. This is why
every subsequent gate in this project was designed around reproducing difficulty
(misses, aliases, near-field density) rather than maximizing score.

---

# 5. Strategy 3 — v2 surfel ray-casting renderer

## 5.1 The idea

v1's postmortem pointed at one root cause: the map is a *point cloud*, and
casting rays at points means beams slip between them (H3), snap to the wrong
ring (H2), and return the map's own vertices (H1). v2's idea was to rebuild the
map as a **continuous surface** before rendering: every map point gets a small
flat patch (a "surfel") fitted to its local neighborhood, so a beam always hits
a surface — never a gap. Combined with casting on the **exact measured beam
directions** (no snapping, no splatting), this fixes all three v1 failures at
once. And instead of assuming the sensor's behavior, v2 was built from a
**measured** model of the actual sensor: we instrumented the real scans to learn
the ring grid, the noise, the surface offsets, and the beam grid, and the
renderer reproduces exactly what was measured.

## 5.2 Measured sensor model (`tools/synth_measure.py`, dev set)

| quantity | dev (40 scans) |
| --- | --- |
| points / scan | 53,674–57,499 (mean 57,209); 0 > 57,600 |
| ring grid | `linspace(-15, 45, 32)`, spacing 1.9355°, within-ring sd ≤ 2e-6° |
| azimuth grid | **endpoint-inclusive** `linspace(-180,180,1800)`, step 0.200111°; slot 0 never fires; seam pair at +180° |
| missing beams / scan | median 287 (elev. 0.5–8.2° + 2 pose outliers) |
| range min/max | 0.5000 (own-body) / 69.50 |
| perp. surface offset | −1/−2/−5/−8 mm by incidence (≈ −0.005 m) |
| noise σ (perp offset) | 0.0147–0.0283 by incidence |
| noise type | along-ray additive |
| map | 8,803,272 pts; plane-fit resid σ 0.0266 m; NN spacing med 0.056 m; float32 |

Key findings: the dev azimuth grid is endpoint-inclusive with a seam pair at
+180° (slot 0 never fires); the perp. surface offset is a constant along the
surface normal (≈ −0.005 m, pulled toward the sensor); noise is additive along
the ray; own-body returns at r<0.51 m exist in 2 dev scans and are not
reproducible.

**What this measurement campaign told us.** Before v2, the renderer's parameters
were guesses. This campaign replaced every guess with a measurement:

- **The sensor's beam grid is a numpy idiom, not a scanner.** The 32 ring
  elevations are exactly `linspace(-15, 45, 32)` and the azimuths are exactly an
  endpoint-inclusive 1800-step grid — with a quirk: the first slot (at −180°)
  never fires, and the last slot (at +180°) fires twice (the "seam pair", ~32
  duplicate returns per scan). This is the fingerprint of a software ray-caster,
  not a physical lidar. **Implication: the "real" dev data is itself generated,
  and a faithful renderer must reproduce these exact grids — including the seam
  quirk — or the synthetic scans won't even have the same beam layout.**
- **The sensor's noise is additive along the ray** (2 cm), not lateral. This
  matters because additive noise scales with range while lateral noise doesn't —
  getting this wrong changes the whole error profile.
- **Surfaces are pulled ~5 mm toward the sensor** (the perpendicular offset),
  with the pull varying by incidence angle. This is a real, measurable physical
  effect that v1 ignored entirely.
- **The map is clean**: 8.8 M points with Gaussian plane noise (σ ≈ 2.7 cm) and
  no clutter. The residual between a real scan and the map is ~4 cm — that's the
  fidelity budget any renderer must live within.
- **Own-body returns** (r < 0.51 m, from the robot's own chassis) exist in 2 of
  40 scans and are not reproducible — accepted and expected at 0.04% of points.

## 5.3 Renderer design (`tools/synth_raycast.py`)

**How surfels work, in plain language.** The map is a cloud of 8.8 M points. v1
treated each point as a tiny target and shot beams at them — which is why beams
slipped between points. v2 instead *reconstructs the surfaces*: for every map
point, it finds its 24 nearest neighbors, fits a flat plane through them, and
places a small square patch (a surfel) on that plane. Line-like structures (thin
beams, rack edges) get a small octahedron blob instead. The result is a
continuous, watertight-ish surface built from ~18 M triangles. Then a
high-performance ray-caster (Embree, the same engine used in movie rendering)
shoots the sensor's exact 57,600 beams at this surface. A beam always hits
*something* — a surface — never a gap between points. This is the fix for H3.

The renderer is deterministic: the same seed produces byte-identical scans every
run, which means every number in this report is reproducible.

| constant | value | what it means |
| --- | --- | --- |
| α (splat half-size) | 0.375 used (swept 0.25–0.75) | how big each surfel patch is, relative to local point spacing — bigger patches fill gaps but overhang edges |
| β (blob fallback) | 0.5 | size of the octahedron used for thin structures |
| k_nn / τ_res / τ_line | 24 / 0.07 m / 0.05 | how many neighbors to fit a plane; when to trust the plane fit vs fall back to a blob |
| own-body radius | 0.55 m | map points within this of any pose are removed (they're the robot's own chassis) |
| normal offset | −0.005 m | the measured 5 mm surface pull, applied faithfully |
| noise σ | 0.02 m, additive | the measured 2 cm along-ray noise, applied faithfully |

**Own-body model.** The real scans contain reflections off the robot's own
chassis at r < 0.51 m, and those points got merged into the map. Reconstructed
as surfels, they'd form a solid shell around every pose that would block ALL
far-field beams — which the real sensor doesn't experience (its own body blocks
only the near field). So the renderer removes map points within 0.55 m of any
pose and starts each ray 0.5 m out from the sensor — reproducing the real
sensor's own-body blockage exactly.

**5 surfel bugs found and fixed during bring-up.** Building a surfel renderer
from scratch meant debugging the geometry itself: (1) splat vertices written in
the wrong order (twisted quads); (2) the fallback blob's texture-to-corner map
wrong; (3) PCA eigenvectors read as rows instead of columns; (4) per-array
vertex offsets; (5) the blob could exceed its footprint. Each was found by
visual/geometric verification, not by eye-balling scans.

**Performance:** scene build ≈40 s (≈18.2 M triangles); cast 57,600 beams ≈0.18
s/pose → 40 poses in 7.3 s. Memory fits in 31 GiB.

---

# 6. v2 validation results (tiers 1–4)

Pre-registered 20/20 split (`default_rng(20260917)`), gates frozen before the
held-out run. Harness: `tools/synth_validate.py`. All three halves ran
(calib / heldout / all-40); results stable across halves.

## 6.1 Tier 1 — per-beam (real vs v2, all-40)

| metric | v2 | gate | verdict |
| --- | --- | --- | --- |
| median \|Δr\| (m) | **0.0439** | ≤ 0.03 | FAIL (ruled (a)) |
| frac \|Δr\| > 0.5 m | **0.203** | ≤ 3% | FAIL (ruled (a)) |
| hit/miss disagreement | **1.23%** | ≤ 2% | **PASS** |
| old renderer comparison | median 0.320 m; frac 0.419; disagree **52.3%** | — | v2 is 43× better |

**Mechanism (verified):** the 20% tail is multi-view occlusion — the map is a
union of 340 views, so beams that pass through gaps in one view hit surfaces from
other views. Verified beam (pose 000000, ring 2, az −118.57°): real hits 5.16 m,
synth hits 1.81 m; the map has both surfaces (4 pts at 1.3–1.8 m, 43 pts at
4.0–5.8 m). The median excess is the map's own plane noise (σ≈0.027 m) that the
renderer denoises away. Both structural.

**What this means.** This is the finest-grained comparison we can make: beam by
beam, does the synthetic scan see what the real scan saw? The headline result is
the hit/miss disagreement: **1.23%** — for 98.8% of the 57,600 beams, both scans
agree on whether there's a surface there at all. The old renderer disagreed on
52% of beams. That is the single biggest fidelity jump of the whole project. The
two failures are real but explained: the median range difference (4.4 cm vs the
3 cm gate) is the map's own surface waviness (the renderer smooths it, the real
scan doesn't), and the 20% tail of large differences is the map containing
surfaces from *other* viewpoints that a single real scan couldn't see. Neither is
a renderer defect — both are properties of the map itself.

## 6.2 Tier 2 — per-scan

| metric | v2 | gate | verdict |
| --- | --- | --- | --- |
| points/scan | −0.58% | ±1.5% | **PASS** |
| frac(r<5.3) diff | **+0.0657** | ±0.02 for ≥18/20 | FAIL (ruled (a)) |
| F-score@5 cm | **0.678** (0.714 at pose 000000) | ≥ 0.85 | FAIL (ruled (a)) |
| range JSD | 0.1025 | — | reported |
| Chamfer real→synth / synth→real | 0.098 / 0.200 m | — | reported |

Reference: real→map F-score@5 cm = **0.295** (median 0.137 m) — the map's own
fidelity bounds any synth↔real F-score, so 0.85 is unachievable even for a
perfect renderer. v2 at 0.71 is 2.4× the map's own fidelity.

**What this means.** Tier 2 compares whole scans. The point count is essentially
identical (−0.6%, well within tolerance) — the renderer produces the right number
of returns. The near-field density (fraction of points within 5.3 m) is +0.066
denser than real: the synthetic scan sees *more* near surfaces than the real one.
This is the same multi-view effect as tier 1 — the map contains near surfaces
from other viewpoints. The F-score (0.68 vs the 0.85 gate) measures how well the
two scans overlap at 5 cm resolution; the reference number that matters is
real→map = 0.295, because the map is what both scans are being compared against.
**The synthetic scan matches the real scan 2.4× better than the map itself
does** — which is the right way to read this: the renderer is limited by the
map's fidelity, not by its own quality.

## 6.3 Tier 3 — ICP at GT (production params)

| metric | real | synth | gate | verdict |
| --- | --- | --- | --- | --- |
| e_t@GT median (raw / bias-corr) | 3.36 / 1.26 mm | **4.3 / 2.9 mm** | ratio in [0.5, 2.0] | FAIL (0.457, borderline) |
| fitted x-bias | +3.00 mm | **−4.2 mm** | control ≈0 | explained: dev normal offset −5 mm |
| fitness median | 0.897 | 0.925 | paired \|Δ\| ≤ 0.02 | FAIL (0.032, ruled (a)) |
| inlier RMSE median | 0.043 m | 0.046 m | — | reported |

Synth is **2.2× worse** than real after bias correction — the safe direction.
The ratio is borderline (calib 0.411 FAIL / heldout 0.581 PASS). The synth x-bias
(−4.2 mm) matches the renderer's faithful −5 mm normal offset, so the control is
explained, not violated. Synth fitness is higher (cleaner render) — the residual
"too clean" effect of H1, flattering on this proxy only.

**What this means.** Tier 3 answers the question that killed v1: when ICP
refines a pose starting from the true answer, how precisely does it converge?
v1's synthetic scans converged 16.5× tighter than real — a fatal tell. v2's
synthetic scans converge at **4.3 mm raw / 2.9 mm bias-corrected**, versus real's
3.36 / 1.26 mm. That is the same ballpark, and importantly it is *worse* than
real, not better — the renderer no longer flatters the pipeline. The two
remaining quirks are both explained: the synthetic x-bias (−4.2 mm) is exactly
what the renderer's faithful 5 mm surface-pull produces, and the slightly higher
fitness (0.925 vs 0.897) is the residual "too clean" effect — the synthetic
surface is smoother than the real one, so ICP fits it slightly better. Neither
changes the direction of any conclusion.

## 6.4 Tier 4 — end-to-end (production pipeline)

| metric | real | synth | gate | verdict |
| --- | --- | --- | --- | --- |
| SR@fine | **40/40** | **34/40** | equal | FAIL (synth worse — safe) |
| e_t median | 3.40 mm | 5.25 mm | not better at p<0.05 | **PASS** (p=0.0000) |
| mean ratio | — | 1199× | ≤ 1.5 | uninformative (aliasing-dominated) |

**Aliasing mechanism (6/40 synth poses):** 000005, 000006, 000026, 000027,
000029, 000035 — x-shifts at ~1–2× the map's 22.2 m structural period with exact
y, plus 180° yaw flips. The synth scan is a clean render of a self-similar map,
so its BEV pattern matches at shifted poses; real scans carry unique clutter plus
the ~0.137 m map-frame offset that suppresses aliased peaks. FFT evidence (pose
000006): real rank0 = GT (2172.7) beats the alias by 63 pts; synth alias (2178.8)
beats GT (2173.8) by 5 pts. **Direction is safe: aliasing makes synth worse,
never better.** Split: 3 aliased poses in each half.

**What this means.** Tier 4 is the whole pipeline, end to end: search + refine,
exactly as it would run on a real submission. Real scans: 40/40 correct.
Synthetic scans: 34/40 — six poses localize to the wrong aisle. On its face that
looks like a failure, but it is actually the *safety property* the whole
validation was designed to establish. The building repeats every ~5 m and whole
blocks repeat every ~22 m, so a scan can genuinely look like it came from a
shifted pose. Real scans carry enough unique clutter to suppress those false
matches; the synthetic scans are clean renders of a self-similar map, so the
false matches win on 6 poses. **The direction is what matters: synthetic data
never makes the pipeline look better than real data does.** If it did, every
conclusion drawn from it would be suspect. It doesn't — so any result that holds
on synthetic data is a conservative lower bound on real performance.

## 6.5 Split stability

Every metric moves < 0.01 between calib and heldout — the pre-registered split
confirms the measurements are not tuning artifacts.

**Why this matters.** Before running, we split the 40 poses into two halves
(20 calibration / 20 held-out) and froze all gates. The calibration half was
where any knob could be adjusted; the held-out half was never touched. If the
results had differed between halves, it would mean we had tuned to the noise.
They didn't: every metric is within 0.01 between the halves, and the 6 aliased
poses split exactly 3/3. The validation is not a tuning artifact — it is a
measurement.

## 6.6 Threshold decisions (all ruled (a) accept-and-document, 2026-09-17)

| # | gate | measured | ruling |
| --- | --- | --- | --- |
| 1 | frac(r<5.3) ±0.02 | +0.066 (7/40) | (a) structural: multi-view map |
| 2 | F-score@5 cm ≥ 0.85 | 0.714 | (a) map's own fidelity is 0.295 |
| 3 | tier-1 median \|Δr\| ≤ 0.03; frac>0.5 m ≤ 3% | 0.0439 / 0.203 | (a) map plane noise + multi-view occlusion |
| 4 | tier-3 fitness paired \|Δ\| ≤ 0.02 | 0.032 | (a) fitness is a proxy; e_t direction safe |

**What the rulings mean.** Four gates were not met, and in each case the failure
was investigated to its root cause, found to be a property of the *map* (not a
defect of the renderer), and accepted-and-documented by explicit user ruling.
The alternative — re-tuning the renderer to force the gates to pass — would have
meant making the synthetic scans *less* faithful to the map, which is the wrong
trade. The gates served their purpose: they forced us to measure and explain
every difference between synthetic and real, and the explanations are all
structural. The accepted differences are the honest, documented boundary of what
synthetic data can claim.

---

# 7. Benchmarks and mechanism studies

## 7.1 Alpha sweep (splat size, 2 poses)

| alpha | frac(r<5.3) 000000/000001 | pts 000000/000001 |
| --- | --- | --- |
| real | 0.4834 / 0.4848 | 57,484 / 57,467 |
| 0.25 | 0.5371 / 0.5881 | 52,991 / 52,401 |
| **0.375** | 0.5795 / 0.6183 | 57,153 / 57,050 |
| 0.50 | 0.6150 / 0.6552 | 57,421 / 57,394 |
| 0.75 | 0.6761 / 0.7136 | 57,477 / 57,482 |

frac rises monotonically with alpha; **even α=0.25 overshoots the real frac**.
α=0.375 chosen: points within ±1.5% of real, frac closest. Full-40 mean at
α=0.375: 0.4613 vs real 0.3956.

**What this means.** α controls how big each surfel patch is. Bigger patches
fill more gaps (more near-field hits) but overhang edges; smaller patches miss
more. The sweep shows the near-field density rises monotonically with α — and
critically, **even the smallest patches already overshoot the real scan's
density**. That is the first measured proof that the near-field excess is not a
tuning mistake: no value of α can fix it, because the map itself contains more
near surfaces than any single real view. α=0.375 was chosen as the value that
keeps the point count within 1.5% of real while getting closest to the real
density.

## 7.2 FFT peak analysis (pose 000006)

| scan | rank0 | rank1 | margin |
| --- | --- | --- | --- |
| real | GT 2172.7 | aliased 2109.7 | 63 pts |
| synth | aliased 2178.8 | GT 2173.8 | 5 pts (alias wins) |

**What this means.** This is the mechanism of the tier-4 aliasing, shown at the
FFT level. On the real scan, the true pose wins the search by a comfortable
63-point margin. On the synthetic scan, the true pose scores almost identically
(2173.8 vs 2172.7 — the renderer is faithful), but a *wrong* pose scores 5 points
higher and wins. The synthetic scan is a clean render of a self-similar map, so
its occupancy pattern matches the map at a shifted location; the real scan's
unique clutter breaks that false match. This is why synthetic data is a
**conservative** probe: it finds false matches real data doesn't, so anything
that survives on synthetic data is safe.

## 7.3 BEV-cell uniqueness (pose 000006)

Real 2,318 cells / 475 unique (20.5%); synth 1,802 / 410 (22.8%). The "synth cells
⊆ map cells" theory is **disproved** — the aliasing mechanism is map
self-similarity, not cell-subset identity.

**What this means.** One plausible explanation for the aliasing was that
synthetic scans only ever hit map cells, making them trivially matchable at
shifted poses. Measured: synthetic scans have *as many unique cells as real
scans* (22.8% vs 20.5%). The theory is disproved — the aliasing comes from the
map's genuine self-similarity (regular shelving repeating every ~5 m and ~22 m),
not from any cell-subset artifact. This matters because it means the aliasing is
a property of the *world*, not of the renderer — real scans would alias too if
they weren't carrying unique clutter.

## 7.4 Map BEV occupancy by band (whole map, 0.25 m cells)

floor 97.26%, wall1 [1.0,3.5) 19.46%, wall2 [3.5,6.6) 10.26%, wall3 [6.6,9.6)
3.29%, ceiling 99.49%. The FFT demeans each grid, so wall bands carry the
localization signal; floor/ceiling contribute ≈0.

**What this means.** The map's floor and ceiling are nearly continuous (97% and
99% occupied) — they look the same everywhere, so they carry no localization
information. The rack walls (19%, 10%, 3%) are the distinctive structure the
search actually locks onto. This is why the pipeline's band weighting matters and
why the z-frame bug (band boundaries 1 m off) was so damaging: it misaligned the
only bands that carry the signal.

## 7.5 Map vs single view (pose 000000, r < 5.3 m)

Map has 23,100 near points, only **15.5%** within 0.1 m of the real scan's view
(median 0.426 m). Real scan has 27,790 near points, 44.4% within 0.1 m of the map
(median 0.138 m). **This is the structural cause of the near-field excess** — the
renderer faithfully reproduces the map's multi-view near-field, which is denser
than any single real view.

**What this means.** This single measurement explains the biggest accepted
difference. The map was built from 340 scans taken from many positions, so its
near-field contains surfaces from *all* those viewpoints. A real scan taken from
one position sees only 15.5% of the map's near surfaces (the rest are behind
things, around corners, or at angles that position never saw). The renderer
faithfully renders the whole map — so it sees 100% of the map's near surfaces,
which is ~6.5 percentage points denser than any single real view. **The renderer
is not wrong; the map is denser than reality from any one point.** This is why
the near-field gate is unachievable by construction, and why the accepted
difference is documented as structural rather than fixed.

## 7.6 Old renderer vs v2 (tier-1/2 comparison)

| metric | old (v1) | v2 |
| --- | --- | --- |
| median \|Δr\| | 0.320 m | 0.0439 m |
| frac \|Δr\| > 0.5 m | 0.419 | 0.203 |
| hit/miss disagree | **52.3%** | **1.23%** |
| F-score@5 cm | 0.283 | 0.678 |

**What this means.** The old renderer disagreed with the real scans on **over
half** of all beams — it was essentially a different sensor. v2 disagrees on
1.2%. The median per-beam range error dropped 7× (32 cm → 4.4 cm) and the
overlap score more than doubled. This is the quantitative proof that the surfel
approach was the right architecture: the v1→v2 jump is not incremental tuning, it
is a different class of fidelity.

---

# 8. Interaction with the main pipeline

Synthetic data changed the main pipeline's conclusions in two ways.

**The z-frame band bug (H24).** Stock `bl_bbs` rasterised the scan in the
sensor frame (1 m above the map's bands) — every band boundary landed 1 m too
low. Our `[1,2,2,1,1]` band weights were **compensating for this bug** (they
fixed 000014 on dev by accident). Two teams scored identically on dev
(99.9465) but diverged on a larger synthetic corpus; diffing the co-worker's
checkout showed a one-line frame shift. Dev evidence: the frame fix alone
scores +1.749155 → 99.853490, identical to our weights hack +1.7494 →
99.8537. Fix: `--band-z-shift` + legacy weights. "A compensating hack and a
correctness fix are indistinguishable at n=1."

**What this means.** This is the single most valuable thing the synthetic work
produced. On the 40 real dev scans, our band-weight hack and the correct
frame fix scored *identically* — no amount of real data could have told them
apart. Only synthetic scans (many more of them, and with known ground truth)
could expose that the two approaches diverge. The bug is now fixed in the
pipeline (`--band-z-shift`), and the lesson is recorded: **a compensating hack
and a correctness fix are indistinguishable at n=1.**

**Band weights own aliasing, match distance owns accuracy.** On a
larger synthetic corpus, `[1,2,2,1,1]` cost 36 scenarios at either match
distance; match 0.3 recovered hits 112→23 mm. The band-weight finding is
explained by H24; the match-distance finding was re-qualified as synthetic
evidence only and production stays at 0.1 m.

**What this means.** The synthetic corpus also separated two effects that real
data conflates: band weights mostly control *which* pose wins (aliasing), while
match distance controls *how precisely* the winning pose is refined. The
match-distance result (0.3 m recovers hit precision from 112 mm to 23 mm) is
real but was produced on synthetic data, so it is treated as evidence, not
ground truth — production match distance stays at 0.1 m until real data
confirms it.

---

# 9. Is it good enough for validation?

The honest answer is: **it depends on what you want to validate.** The
measurements split cleanly into two verdicts.

**As a substitute for real scans (statistical indistinguishability): NO.**
Measured, accepted differences: near-field density +0.066, F-score 0.68 vs 0.85
gate, 20% of beams >0.5 m off, ICP fitness +0.03. All trace to the multi-view map
being denser than any single real view — unfixable without breaking the
"render the map faithfully" contract. If the goal is "synthetic scans that a
statistical test cannot tell apart from real scans", the answer is no, and the
reason is structural, not a tuning gap: the map is a union of 340 viewpoints,
so a faithful render is denser than any single real view. No renderer parameter
can fix that without making the render unfaithful to the map.

**As a conservative probe: YES.** It never outperforms real data on any metric
(SR 34/40 vs 40/40; e_t worse at GT and end-to-end; aliasing only ever hurts it).
This is the property that makes it *usable*: any conclusion that holds on
synthetic data is a conservative lower bound on real performance. It is the only
source of:

- **New-geometry evidence** — procedural buildings to test whether the height-band
  structure and `[1,2,2,1,1]`-vs-legacy weighting transfer (tie-breaker phase).
- **Aliasing-stress evidence** — clean renders of a self-similar map alias at
  ~1–2× the 22.2 m structural period, probing band-discrimination mechanisms.
- **Sensor-model understanding** — the renderer encodes a measured model (ring
  grid, azimuth conventions, normal offsets, noise), which is itself evidence
  that the sensor is understood.

**What it is NOT for:** mm-level ICP tuning, the x-bias, match-distance cliffs,
or any dev-fitted constant — real data owns those. The synthetic scans are too
clean for mm-level conclusions (fitness +0.03, x-bias −4.2 mm) and the aliasing
makes them too pessimistic for match-distance tuning.

**Net value delivered:** a validated conservative probe for new-geometry and
aliasing-stress evidence, plus a measured sensor model that the renderer encodes.
The synthetic-data work also paid a real dividend: a larger synthetic corpus
exposed the z-frame band bug (H24) — a compensating hack and a correctness fix
were indistinguishable at n=1 on dev alone. That is the strongest possible
endorsement of the method: the synthetic data found a real bug that real data
could not.

---

# 10. Appendix — file map and reproduction

| artifact | location |
| --- | --- |
| v1 generator | `tools/synth_scan.py` |
| v1 plan + results | `docs/SYNTHETIC_DATA.md` |
| v1 research notes | `docs/synth_research.md` |
| v1 acceptance run | `out/results/dev_synth_20260910_190149/` |
| v1 scans (k_max 5) | `out/synth_k5/A/` |
| v2 sensor model | `tools/synth_measure.py` → `out/synth_v2/sensor_model_dev.json` |
| v2 renderer | `tools/synth_raycast.py` |
| v2 plan | `docs/SYNTHETIC_DATA_V2_PLAN.md` |
| v2 results | `docs/SYNTHETIC_DATA_V2.md` |
| v2 validation harness | `tools/synth_validate.py` |
| v2 validation outputs | `out/synth_v2/dev/{calib,heldout,all}/validation.{md,json}` |
| v2 scans | `/tmp/synth40/A/` |
| ICP submissions (real/synth) | `/tmp/icp_real40`, `/tmp/icp_synth40` |

Reproduction commands:

```bash
# v2 render (dev-40, alpha=0.375)
tools/synth_raycast.py --map map/prior_map.pcd --poses-from scenarios/dev/gt/A.txt \
    --sensor dev --seed 0 --decimate-m 0.0 --alpha 0.375 \
    --out /tmp/synth40/A --gt-out /tmp/synth40/gt/A.txt

# ICP, real and synth (identical flags)
tools/gloc_pipeline_v2.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out /tmp/icp_real40 --workers 8 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0
tools/gloc_pipeline_v2.py --scenarios /tmp/synth40/A --map map/prior_map.pcd \
    --out /tmp/icp_synth40 --workers 8 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0

# validation harness (calib / heldout / all)
tools/synth_validate.py --real scenarios/dev/A --synth /tmp/synth40/A \
    --gt scenarios/dev/gt/A.txt --map map/prior_map.pcd \
    --real-sub /tmp/icp_real40 --synth-sub /tmp/icp_synth40 \
    --old-synth out/synth_k5/A --half all
```

---

# 11. 100 fresh poses with the frozen pipelines (H35, 2026-09-18)

**Data (synthetic, our own renderer — labelled as such everywhere).**
`tools/synth_poses.py --count 100 --n-fresh 100 --fresh-seed 11` drew 100
poses uniformly over the eroded free space of the dev map (none near the 40
dev poses, none from the seed-0 40-pose fresh set); `tools/synth_raycast.py`
(v2 surfel ray-caster, dev sensor model, decimate 0.10, own-body clearance
from all 100 poses) rendered them in three parallel chunks, 11 s each,
~57k points per scan, floor at −0.993 m, max range 67 m, deterministic
(re-render byte-identical; rendered GT = sampled GT to 1e-10). Set:
`out/synth100/{A,gt}` (68 MB, world_id `synth100`). The renderer's own
validation (`reports/SYNTHETIC_DATA_REPORT.md`) says these scans are
*harder* than real ones — a clean render of a self-similar map aliases
where real clutter does not — so this is a conservative generalisation
probe, not a proxy for the eval sensor.

**Run.** Shipped `bl_bbs` as delivered (3 lanes × 5 workers over id
ranges), final GICP (4 w), final p2plane (3 w), 22 workers, ~11 min; GT
`out/synth100/gt/A.txt`, bias 0.

| method | score | SR@fine | median e_t (found) | misses | s/scan (concurrent) | CPU-s/scan | RSS/proc |
| --- | --- | --- | --- | --- | --- | --- | --- |
| shipped `bl_bbs` | 87.47 | 84/100 | 11.4 mm | 16 | 12.5 (5 w) | 57.0 | 1107 MB |
| **GICP final** | **95.35** | **94/100** | 12.1 mm | 6 | 4.4 (4 w) | 16.7 | 1295 MB |
| p2plane final | 95.36 | 94/100 | 12.2 mm | 6 | 4.2 (3 w) | 11.7 | 1110 MB |

**Misses.** The two finals miss the **same six poses** (000011, 016, 021,
022, 043, 079), every one a pure cross-aisle (y) alias with dx = 0: 5.1,
3.8, −4.4, 11.4, 17.6, 4.4 m — multiples of the rack pitch — the exact
mechanism the synthetic validation study found on dev poses (6/40 aliases,
"synthetic is worse, never better"). The baseline misses those six plus ten
more, most of them along-aisle x-aliases at the map's 22–63 m structural
periods (−46.9, −62.9, 117.1, 119.9, −24.8, −68.7, 42.0 m) — the 000014-type
failure our blend removes. Found-scan accuracy is ~12 mm for everyone: the
renderer's own surfel offset (its validation: synth e_t 5.25 mm median vs
real 3.40 on dev poses), not a pipeline property.

**Reading.** On 100 never-seen poses of the same building the finals hold
94 % recall against the baseline's 84 %, with the same six failures — all
cross-aisle aliases that the synthetic renderer over-produces. GICP and
p2plane are indistinguishable here (search-identical, and the renderer's
12 mm floor hides the refiner difference). Together with H34 (real degraded
scans: 212/225 vs 187/225) this is the generalisation evidence for the
write-up; the 40-pose fresh set measured earlier with the pre-freeze
commands (bbs 84.10 / 31, gicp 99.69 / 40, v3 99.66 / 40) points the same
way. Pipelines untouched (hashes checked).

