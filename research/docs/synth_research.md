# Synthetic lidar data — consolidated research (2026-09-15)

What has been tried, what the literature offers, what is dead, and what is
worth pursuing. Sources: our own H6/H6b work (`SYNTHETIC_DATA.md`), four
literature surveys run on 2026-09-15 (physics-based simulation; learned
synthesis; sensor-error models and validation; alternatives to synthesis), and
a set of measurements made on the real scans the same day that overrule several
of the surveys' recommendations.

The measurements come first, because every proposal has to survive them.

---

## 1. What synthetic data is for, and the acceptance gate

Synthetic scans exist to reproduce the **failure structure** of real ones, so
that decisions currently resting on one scenario (the λ plateau, the K=5
hedging) can rest on a distribution. They are not for scoring well.

The gate, unchanged since H6: on `bl_bbs`, a synthetic copy of the 40 dev poses
must land near **98.19 / SR@fine 0.975**, missing 000014 by aliasing. A
generator that scores 100.00 has *failed* — that is exactly what H6b's v2 set
did (99.89, 40/40) and why it was rejected.

Every score below is dev Track A, 40 scenarios, `eval/score.py`.

## 2. Measured facts every proposal must respect

All measured 2026-09-15 on the real scans against the prior map.

**2.1 The scan is an exact beam grid.** 32 elevation rings × 1800 azimuth bins
(0.2° step), elevation −15° to +45°. Capacity 57,600; real scans carry
53,674–57,499 points. Every return is indexable by (ring, azimuth) with no
resampling, so a 32×1800 range image is a lossless representation.

**2.2 Dropout is small and measurable.** 0.23%–6.87% of cells empty across the
40 scans, mean **0.73%**.

**2.3 The nearest-vertex residual is discretisation-dominated.**

| | value |
| --- | --- |
| map nearest-neighbour point spacing (median) | 55.9 mm |
| real scan → nearest map vertex (median, 3 scans) | **40.5–41.4 mm** |
| p95 / p99 | 65–74 mm / 89–332 mm |

A real return lands on the true surface; the nearest *map vertex* is ~28 mm
away on average from sampling alone. That is most of the 40 mm.

**2.4 The residual is flat in incidence angle and in range.** Pooled 229,089
returns over 4 scans:

| incidence | median resid | signed bias | | range | median resid | signed bias |
| --- | --- | --- | --- | --- | --- | --- |
| 0–15° | 40.0 mm | −1.4 mm | | 0–3 m | 38.9 mm | −1.8 mm |
| 30–45° | 41.1 mm | −1.9 mm | | 6–10 m | 41.3 mm | −1.7 mm |
| 60–75° | 41.3 mm | −0.9 mm | | 20–40 m | 42.6 mm | −0.1 mm |
| 75–90° | 43.2 mm | −0.9 mm | | 40–70 m | 49.3 mm | −0.8 mm |

No incidence-angle bias, no range bias, no growth worth modelling. Any method
whose mechanism is "range error as a function of incidence or range" has
nothing to fit here.

**2.5 Off-surface returns exist but are rare.**

| threshold | fraction of returns beyond it | of those, in front of the map |
| --- | --- | --- |
| > 0.10 m | 0.76%–3.12% | 37–47% |
| > 0.25 m | 0.20%–1.55% | 26–47% |
| > 0.50 m | 0.00%–0.29% | 16–42% |

"In front" = nearer the sensor than the matched map point: mixed pixels or
unmapped clutter. "Behind" = seeing through gaps in the map.

## 3. Why the current generator is too easy — the mechanism

`tools/synth_scan.py` casts rays into the map and returns the nearest map
point. Point counts match real (0.92–0.98×) but:

- ICP converges **8.6× tighter** than on real scans (0.62 vs 4.33 mm median).
- The FFT correlation peak at the true pose is **+11.4%** too high.

The reason is structural, not a missing noise term. Synthetic returns *are* map
vertices, so the cloud is generated from the same geometric model that
point-to-plane ICP fits it to; the residual collapses by construction. Three
attempted fixes, all measured, all failed, and the failures are the most useful
thing we know:

| attempt | result | why |
| --- | --- | --- |
| isotropic 3D noise, σ up to 56 mm (= map spacing, 2.8× sensor range noise) | median ICP error 1.31 → 1.82 mm; real is 3.88 | zero-mean per-point noise averages out over 57k points |
| lateral jitter, calibrated to match the residual distribution | FFT score got **worse**: +11.4% → +19.7% | BEV occupancy is **binary**; spreading points along a surface lights up *more* map-occupied cells. Only *off-surface* returns can lower the score |
| calibrating to the nearest-neighbour residual distribution | every downstream metric degraded | wrong target: §2.3 shows that distribution is discretisation, not sensor error; and λ uses `fft_pct`, a *ratio*, so a uniform FFT scale error cancels anyway |

Two properties any fix must therefore have: it must produce returns that are
**off the surface**, and its error must be **structured or correlated** rather
than zero-mean per point.

## 4. Dead — with the reason each is dead

| method | why it is dead | evidence |
| --- | --- | --- |
| Isotropic noise, lateral jitter, residual-distribution calibration | averages out / raises FFT / wrong target | §3, measured (H6) |
| **Surface reconstruction before ray casting** (Poisson, ball-pivot, surfels, NKSR, TSDF) | invisible to point-to-plane ICP: a return on the surface interpolated through the map points has ~0 distance to the local plane fitted through those same points. It changes the nearest-*vertex* residual (§2.3), which is not what the cost function sees | argued by the physics survey; my own contrary hypothesis this session was wrong for exactly this reason |
| Parametric error model ε(incidence, range) — polynomial, GP, lookup | nothing to fit; the residual is flat in both (§2.4). Would fit a constant, which is isotropic noise, already dead | measured |
| Published incidence-angle bias (20 cm beyond 60°, 50+ mm noise at 60°) | terrestrial/hyperspectral scanner figures; contradicted by our data | §2.4 |
| LiDARsim ray-drop network (Manivasagam et al., CVPR 2020) | CNN on range images; needs ~1,000–100,000 frames. We have 40 | learned-synthesis survey |
| NeRF-LiDAR, LiDAR-NeRF, UniSim, NeuRAD, LiDAR4D | scene-specific, need 50+ views per scene or 10k+ frames, GPU | learned-synthesis survey |
| CycleGAN / CUT / diffusion / score-based domain adaptation | need 100×+ our data; mode collapse or memorisation at n=28 | learned-synthesis survey |
| DANN-style adversarial adaptation | needs a trained task model to adapt; our pipeline has none | — |
| PolarMix / LaserMix / Mix3D / PointMixup | stitch sectors from scans at *different* poses → no valid GT pose. Fatal: we need (scan, pose) pairs | alternatives survey + our constraint |
| Pose jitter (re-label a real scan at a perturbed pose) | GT becomes a lie; at a 1–4 mm precision target a ±0.5 m relabel is meaningless | alternatives survey |
| Residual transplant (real error field onto synthetic geometry) | no literature; and the field we would transplant is discretisation (§2.3), which the synthetic geometry already has | alternatives survey + §2.3 |
| CARLA, Gazebo/Ignition, BlenSor, Isaac, AirSim, LGSVL | need meshes/CAD, not a point cloud; GPU | physics survey |
| HELIOS++ out of the box | same nearest-point collision as ours | physics survey |
| TSTR / TRTS validation framing | "train on synthetic, test on real" — nothing to train | noise/validation survey |
| Pure distribution tests (Chamfer, EMD, MMD on clouds) as the *primary* validation | measure cloud similarity, not task behaviour; the gate in §1 is the primary test | noise/validation survey, agreed |
| Beam-divergence super-sampling *alone* | rays still hit the same surface | physics survey |

## 5. Worth pursuing, ranked

### 5.1 Mixed pixels at depth edges — the mechanism

The one proposal all four surveys converge on, and the one our own F2 note
predicted. A beam straddling a depth discontinuity returns a range between the
near and far surface, placing a point in free space. That is the only physical
source of **off-surface** returns, which is what both the point-to-plane
residual and the binary-occupancy FFT score need (§3).

Implementation on the grid (§2.1): detect azimuth-neighbour range discontinuities
(> 0.3 m); for a calibrated fraction of edge beams return `r ~ U(r_near, r_far)`.
Cost negligible.

Calibration targets — measured, not guessed. The noise survey proposed p =
0.08–0.12; our data says the true rate is far lower:

| target | value | source |
| --- | --- | --- |
| off-surface rate (resid > 0.10 m) | 0.76–3.12% | §2.5 |
| of those, in front of the surface | 37–47% | §2.5 |
| residual p99 | 0.2957 m | `SYNTHETIC_DATA.md` |
| frac(resid > 9 cm) | 0.0294 | `SYNTHETIC_DATA.md` |
| FFT peak at truth, real vs current synth | 1256.9 vs 1400.8 → aim ~1280 | `SYNTHETIC_DATA.md` |

Judge it by the FFT peak and the ICP median, never by the residual distribution.

### 5.2 Per-ring structured bias — measured 2026-09-16: present, small

A constant per-laser range offset, identical across all 1800 azimuths of a
ring, is **non-averaging by construction** — the property every failed attempt
in §3 lacked. Measured on 20 scans (on-surface returns only, per-ring median of
the signed range residual, then median across scans):

| ring | elevation | bias | ring | elevation | bias |
| --- | --- | --- | --- | --- | --- |
| 0 | −15.0° | −0.78 mm | 16 | +16.0° | −1.91 mm |
| 6 | −3.4° | −1.69 mm | 20 | +23.7° | −1.02 mm |
| 12 | +8.2° | −2.54 mm | 26 | +35.3° | −0.60 mm |
| 14 | +12.1° | **−3.00 mm** | 30 | +43.1° | −0.04 mm |

Spread of ring medians 0.76 mm, max |bias| 3.0 mm, sign consistent across
≥ 80 % of scans for 66 % of rings. So a weak structured component **does**
exist — returns sit slightly in front of the map, most on the mid rings — and
being ring-constant it would not average out. It is the right *size* to
account for a share of the 4.33 vs 0.62 mm ICP gap, though not all of it.

Verdict: cheap to apply (a 32-entry lookup added along the ray) and it should
go in if the generator is ever revived. It does not change the parked status
on its own.

### 5.3 Ray-drop as a lookup, not a network

The grid is exact and the target rate is 0.73% (§2.2). A (ring, incidence,
range) lookup fitted on 28 scans and checked on the held-out 12 is enough. The
LiDARsim idea survives; its network does not.

### 5.4 Validation protocol

- **Primary**: the task-level gate in §1. Does the 000014 alias reproduce; does
  `bl_bbs` land near 98.19 / 0.975; does the within-scenario fitness spread
  match (0.0654 vs 0.0665 in H6)?
- **Secondary**: FFT peak at truth vs real, ICP median vs real, sliced
  Wasserstein on the 32×1800 range images.
- **Statistics**: bootstrap CIs on everything. n=40 has ample power for effects
  this size — 4.33 vs 0.62 mm is a very large effect — so the current negative
  result on the generator is solid, not underpowered.

## 6. Framing for the write-up

No major localisation benchmark — KITTI, nuScenes, Oxford RobotCar, NCLT,
MulRan, Wild-Places, Newer College — evaluates on synthetic scans. Where
synthesis appears, it augments *training*; the scored data is real, and more
test cases come from repeat traversals and sequence splits.

Two consequences. The 40 real scans stay the scoring set regardless of how good
the generator gets. And the job synthetic data was originally for — stressing
the selection logic where dev has no aliasing — is now covered by **H16**, which
degrades the *real* scans over the beam grid (dropout, sector occlusion, ring
loss) with the ground truth untouched by construction. That has no fidelity gap
to defend. The remaining case for a generator is variety the 40 poses cannot
give (new positions, not new damage), and it must clear §1 first.

## 7. Citation hygiene

The surveys' reference lists are not reliable. Known misattributions: NeuRAD
(credited to the wrong authors), NeRF-LiDAR (wrong venue and year), the
LiDARsim title conflated with the Waymo Open Dataset paper. Verified enough to
cite: Manivasagam et al., "LiDARsim", CVPR 2020; Zhu et al., CycleGAN, ICCV
2017; Ganin et al., DANN, JMLR 2016; the PolarMix / Mix3D / Real3D-Aug arXiv
entries. Treat everything else in the agent outputs as unverified until checked
against the actual paper.
