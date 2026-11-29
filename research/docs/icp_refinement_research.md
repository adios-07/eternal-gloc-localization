# Beyond point-to-plane ICP: what exists, and what it's worth here

Scope: the refinement stage of `bl_bbs` (FFT correlative search → ICP). Ranked by
expected score gain per hour, against the actual grading function.

---

## 0. The arithmetic, before any algorithm choice

`eval/metrics.py`:

```
L = 0.7 · min(e_t / 2.0, 1) + 0.3 · min(e_r / 20.0, 1)
score = 100 · (1 − mean L)
```

Sensitivities on a 40-scenario split:

| change | score effect |
| --- | --- |
| mean `e_t` −1 cm | **+0.35** |
| mean `e_r` −0.1° | **+0.15** |
| one scenario flipped from alias (`e_t` ≥ 2 m) to correct | **+1.75** |
| one scenario flipped from correct to alias | **−1.75** |

H5 scores **99.49**, so mean `L` = 0.0051 and total residual loss over 40 scenarios
is **0.204**.

> **A perfect refiner — `e_t` = 0, `e_r` = 0 on all 40 — is worth +0.51 points.**
> One avoided alias is worth 3.4× that.

This is the finding. Refinement *accuracy* is nearly exhausted; there is half a point
left in it. Refinement as a **scoring function** is not exhausted at all, because the
alias-vs-truth fitness gap is currently 0.001–0.004 (H4's noise band) and the λ blend
that produces 99.49 rests on n=1.

On the held-out eval set the ratio gets worse, not better: SR@fine will not be 1.000
there, so alias flips dominate the loss even more heavily.

**Corollary for effort allocation:** every idea below is scored on two axes — does it
shrink the residual (worth ≤ 0.51), and does it widen the true-vs-alias margin (worth
1.75 per flip). Prioritise the second.

---

## 1. Run this diagnostic before changing any algorithm

### 1a. ICP-from-ground-truth (30 min, decides everything below)

Initialise ICP at the GT pose on all 40 dev scenarios. Record converged `e_t`, `e_r`,
and `inlier_rmse`.

| outcome | meaning | what to spend on |
| --- | --- | --- |
| converges to `e_t` ≈ 0 | cost minimum is at GT; you have a basin/init problem | §2 (annealing, symmetric ICP, wider start) |
| walks off to stable `e_t` of 1–3 cm | cost minimum is **not** at GT | §3 (different cost function) — no optimiser tuning helps |
| scatters run to run | correspondence instability | §3 robust kernels, §4 weighting |

Also: if converged `inlier_rmse` ≈ lidar range noise σ, you are at the sensor floor and
§2/§3 buy nothing. That is the "we've hit the limit" test, stated as a measurement.

### 1b. Decompose `e_t` into along-aisle and cross-aisle components

Prediction: along-aisle dominates. Reason in §4a. If it holds, the accuracy fix is
correspondence weighting, not a new solver.

### 1c. Check you aren't discarding 3 DoF (5 min, possibly free points)

`common/icp.py:refine_pose` returns `(x, y, yaw, fitness)`. `bl_bbs/run.py` then writes
`pose_matrix_from_xy_yaw(..., z=SENSOR_HEIGHT_M)` — hard-coded `z = 1.0`, zero roll,
zero pitch. But `pose_error` is full SE(3): `e_t` includes z, and `e_r` is the geodesic
angle including roll/pitch.

ICP already estimates all six. The pipeline throws three away.

Check the 40 GT lines: are `tz` all exactly 1.0, and are the rotation blocks pure yaw?
`calib.json` shipping a `gravity_in_base` vector is a hint they may not be. If there is
any z or roll/pitch signal, returning the full 4×4 from `refine_pose` is a one-line fix
worth up to ~0.9 points at 0.5° of unmodelled tilt.

---

## 2. Why 10–12 m helped, and how to get it for free

### The cost is normal estimation, not ICP

`refine_pose` calls `estimate_normals(radius=0.5, max_nn=30)` on the crop — **every call,
for every candidate, for every scenario**. Going 5 m → 12 m is ~5.8× the area, so ~5.8×
the points, so ~6× the KD-tree build and normal estimation. ICP's own per-iteration cost
scales with *scan* size (fixed) × log(map points) — nearly flat in crop radius.

| fix | effect |
| --- | --- |
| Precompute normals once over the full 9 M-point map, slice them per crop | kills ~all the added cost; crop radius becomes ~free to 15–20 m |
| Voxel-downsample the **scan** to ~5–10 k points for ICP (keep full scan for scoring) | ~10–20× fewer correspondence queries; sub-mm accuracy change |
| Build one map KD-tree / voxel hash once, radius-query it instead of rebuilding | removes the per-call tree build |

Precomputed normals are also *better* normals: current crop-boundary normals are
estimated from truncated neighbourhoods and are simply wrong, and those are exactly the
far points the wide radius was added to capture.

### Annealed correspondence distance beats a single wide radius

A fixed τ = 10 m is a blunt instrument: it buys basin width at the cost of final
precision and destroys `fitness` as a discriminator (almost everything becomes an
inlier). KISS-ICP's central argument is that τ should adapt rather than be picked
heuristically. Same idea, applied as a schedule:

```
stage 1: voxel 0.4 m, τ = 2.0 m,  15 iters
stage 2: voxel 0.2 m, τ = 0.8 m,  10 iters
stage 3: voxel 0.1 m, τ = 0.3 m,  10 iters
stage 4: full scan,   τ = 0.15 m,  5 iters   ← score from here
```

Basin of the wide radius, precision of the narrow one, and the wide stages run on
heavily downsampled clouds so they cost almost nothing. Open3D's tensor pipeline has
`multi_scale_icp` with per-scale convergence criteria built in.

**Important:** whatever τ you converge at, compute the reported fitness/score at a
*fixed narrow* τ across all candidates, or you cannot compare candidates.

---

## 3. The algorithm menu

| method | what it changes | expected here | cost | verdict |
| --- | --- | --- | --- | --- |
| **GICP (plane-to-plane)** | Mahalanobis cost over local covariances; unifies pt-pt and pt-plane | small accuracy gain; **much better score** (see §4b) | medium | **do it — for the score, not the accuracy** |
| **small_gicp** | fast parallel GICP/VGICP, header-only C++ + Python bindings | ~2.4× faster than PCL GICP single-threaded, better many-core scaling | low (pip/vendored, CPU-only, fits the Docker rule) | **do it** |
| **Multi-scale / annealed τ** | coarse-to-fine correspondence radius | replaces the 10 m hack at a fraction of the time | low | **do it first** |
| **Robust kernel (Tukey / Geman-McClure)** | soft downweight instead of hard τ cutoff | better conditioning; continuous residual usable as a score | low (Open3D tensor pipeline, pt-plane only) | **do it** |
| **Band-weighted correspondences** | weight ceiling points higher, as the BEV search already does | attacks degeneracy *and* aliasing | low | **highest EV — see §4** |
| **Normal-space sampling** (Rusinkiewicz & Levoy 2001) | sample/weight uniformly over normal directions, not over space | direct fix for sliding in planar scenes | low | **do it** |
| **Symmetric ICP** (Rusinkiewicz 2019) | symmetrised objective, exact linearisation at exact correspondences | wider basin + faster convergence at pt-plane cost | medium (~60 lines, not in Open3D) | worth it if §1a says "basin" |
| **GenZ-ICP** | adaptive per-point blend of pt-pt and pt-plane by local planarity | built for corridor-like degeneracy | medium | good fit conceptually; overlaps with band weighting |
| **Degeneracy-aware (Zhang solution remapping / X-ICP / LP-ICP)** | eigen-analysis of the Hessian, constrain or freeze ill-conditioned directions | *detects* the aisle degeneracy; doesn't fix it without a prior | medium | use the **detector** as a confidence signal, skip the remapping (you have no odometry prior in Track A) |
| **NDT / D2D-NDT** | voxel Gaussian likelihood instead of correspondences | alternative *score*, precomputable over the whole map | medium | good second opinion, poor primary |
| **TEASER++ / Quatro / FGR** | certifiable global registration from FPFH correspondences | **skip** | high | the 3D-BBS paper measured these at 11–18 / 32 in a repetitive map with similar buildings — feature correspondences alias exactly where you're failing |
| **Deep registration (GeoTransformer, PREDATOR, …)** | learned correspondences | untrainable here | very high | rules allow ≤200 MB pretrained generic backbones only; no in-domain training data |

Notes on the ones people reach for and shouldn't:

- **GICP is not a big accuracy win over point-to-plane in a warehouse.** GICP's edge is
  robustness to bad normals, sparse/anisotropic sampling, and non-planar structure. Your
  scene is flat rack faces, floor, roof deck — the regime where point-to-plane is already
  near-optimal. Expect sub-centimetre. Adopt it for its *cost value*, which is a real
  likelihood.
- **Go-ICP / branch-and-bound refinement** solves global registration, which you already
  solved with the FFT sweep. Nothing to gain.

---

## 4. Where the points actually are

### 4a. The aisle is a textbook degenerate direction, and ICP doesn't know it

Point-to-plane residual: `r_i = n_i · (R p_i + t − q_i)`. Jacobian row
`[n_iᵀ, (p_i × n_i)ᵀ]`. Translation block of the Hessian: `Σ n_i n_iᵀ`.

Let `û` be the along-aisle unit vector. Then

```
ûᵀ (Σ n_i n_iᵀ) û = Σ (n_i · û)²
```

- Rack faces: normals ⊥ û → contribute **0**
- Floor and roof deck: normals ±ẑ, also ⊥ û → contribute **0**
- Rack end-caps, cross-aisle structure, trusses/lamp rows crossing the aisle: normals with
  a û component → the **only** contributors

Those last are a small minority of points. So the along-aisle Hessian eigenvalue is small
but nonzero: ill-conditioned, not singular. The along-aisle translate has the highest
variance of any DoF and should dominate `e_t`. That's the §1b prediction.

Now the important part: **the BEV search already knows this.** `build_slice_bands`
weights the ceiling bands 2×, and `BASELINES.md` identifies the sparse above-rack band as
the discriminating one. `refine_pose` weights every point equally — so ICP is driven
almost entirely by floor and near rack faces, i.e. by the geometry that is both degenerate
*and* identical at every alias.

**Fix:** weight ICP correspondences by height band, reusing `build_slice_bands` and
`slice_weights`. One argument to `refine_pose`, no new dependency.

Predicted effect, both axes:
- accuracy: shrinks the dominant along-aisle component of `e_t`
- selection: an alias 110 m down the aisle matches the rack band equally well and the
  ceiling band worse, so the fitness margin widens out of the 0.001–0.004 noise band

This is the single highest-EV item in the document.

### 4b. `fitness` is a bad score and that's why H3/H4 failed

Open3D's `fitness` = inlier_count / source_count — a hard-thresholded count. It quantises,
it saturates, and it discards residual magnitude entirely. Two poses with identical inlier
counts but very different alignment quality score the same. That is precisely the
0.001–0.004 noise band from H4.

Ranked replacements, all computable at the converged pose:

| score | why it's better | cost |
| --- | --- | --- |
| **Band-weighted fitness** (per-band inlier fraction, ceiling ×2) | directly targets the discriminating band; matches `bl_ga`'s per-band fitness which measured ~7 points over unweighted | trivial |
| **Mean robust residual** (Tukey/GM over *all* points, not just inliers) | continuous, no threshold, uses residual magnitude | trivial |
| **GICP Mahalanobis NLL** `Σ rᵀ(C_q + R C_p Rᵀ)⁻¹ r` | a real likelihood; weights each residual by local surface uncertainty | comes free with GICP |
| **Free-space violation count** | for each scan ray, count map voxels it passes *through* that are occupied | medium — but see below |
| **Hessian condition number** | not a fit score; a confidence score. Low condition number → trust the pose | trivial once you have J |

Free-space violation deserves emphasis: it is **negative information**, logically
independent of inlier counting. An aliased pose in a warehouse routinely has the sensor
seeing through rack structure that the map says is solid. Inlier-ratio fitness is blind to
this by construction — it only rewards agreement, never penalises contradiction. You
already have BEV occupancy machinery.

### 4c. Basin stability as a confidence signal

Run ICP from 4–8 small perturbations (±0.3 m, ±2°) around each candidate. Record the
spread of converged poses.

- tight cluster → deep basin → trust it
- scatter → weak or aliased match → hedge, or defer to the other signal

This is exactly the confidence input the λ blend and the H1 weight gate need, and it
addresses the n=1 fragility flagged in `EXPERIMENTS.md`. Compute is affordable: H1
measured ICP at +0.26 s/scenario for K=3 against a 7.89 s/scenario total, so 8 restarts
on 3 candidates is still noise beside the FFT sweep.

---

## 5. Ranked plan

| # | change | axis | est. gain | cost | risk |
| --- | --- | --- | --- | --- | --- |
| 1 | §1a ICP-from-GT diagnostic | — | decides §2 vs §3 | 30 min | none |
| 2 | §1c full-SE(3) return (after checking GT) | accuracy | 0 to +0.9 | 5 min | none |
| 3 | §4a band-weighted correspondences | both | +0.2 accuracy, +1.75/flip | 2 h | low |
| 4 | §4b band-weighted fitness as the λ input | selection | widens plateau, de-risks n=1 | 2 h | low |
| 5 | §2 precompute map normals once | speed | enables 15 m crop at current cost | 2 h | none |
| 6 | §2 annealed τ schedule + scan downsample | both | replaces the 10 m hack | 3 h | low |
| 7 | §4b free-space violation score | selection | independent signal; only lever left for genuine aliases | 1 d | medium |
| 8 | §3 GICP via small_gicp | both | +0.1 accuracy, better λ input | 1 d | medium (new dep) |
| 9 | §4c multi-start basin stability | selection | confidence for hedging | 4 h | low |
| 10 | §3 symmetric ICP | accuracy | only if §1a says "basin" | 1 d | medium |

Items 1–4 are the ones that pay. Items 8 and 10 are the ones that feel like progress and
mostly aren't — do them after, and only if the diagnostic points there.

---

## 6. Pre-registered predictions

Register before running, per the usual protocol. One change at a time, five seeds where
stochastic, lead required on all seeds.

| # | prediction | falsifier |
| --- | --- | --- |
| P1 | ICP from GT converges to `e_t` < 0.5 cm on ≥ 35/40 | walks off on more than 5 → cost minimum isn't at GT |
| P2 | along-aisle \|`e_t`\| > cross-aisle \|`e_t`\| on ≥ 30/40 | roughly isotropic → degeneracy argument is wrong, skip §4a |
| P3 | band-weighted fitness raises the fitness-argmax rate above 27/40 | no improvement → ceiling band isn't carrying the signal in 3D either |
| P4 | band-weighted fitness widens the 000014 margin beyond 0.0772 and shrinks the alias noise band below 0.0052 | margin doesn't separate → selection needs a non-geometric signal |
| P5 | precomputing normals makes a 15 m crop cost < 1.3× the current 5 m crop | no speedup → normals weren't the bottleneck, re-profile |
| P6 | annealed τ matches or beats fixed τ = 10 m on score at < 40% of its runtime | loses on score → basin width, not precision, was doing the work |
| P7 | GICP changes mean `e_t` by < 0.5 cm | large change → point-to-plane normals were worse than assumed, revisit §2 |

P7 is deliberately a null prediction. If GICP *does* move accuracy materially, the real
finding is that map normal quality was the problem, and the cheap fix in §2 was the
answer all along.

---

## 7. Key references

- Segal, Haehnel & Thrun, *Generalized-ICP*, RSS 2009
- Koide, *small_gicp: Efficient and parallel algorithms for point cloud registration*, JOSS 2024 (in project files)
- Koide et al., *3D-BBS*, ICRA 2024 (in project files) — see Table II for global-registration failure rates in repetitive maps
- Vizzo et al., *KISS-ICP*, RA-L 2023 — adaptive correspondence threshold
- Rusinkiewicz, *A symmetric objective function for ICP*, SIGGRAPH 2019
- Rusinkiewicz & Levoy, *Efficient Variants of the ICP Algorithm*, 3DIM 2001 — normal-space sampling
- Lee et al., *GenZ-ICP*, RA-L 2024 — adaptive pt-pt/pt-plane weighting for corridor degeneracy
- Tuna et al., *Informed, Constrained, Aligned: degeneracy-aware point cloud registration in the wild*, 2025
- Zhang, Kaess & Singh, *On degeneracy of optimization-based state estimation problems*, ICRA 2016
- Koide, Yokozuka & Banno, *Voxelized GICP (VGICP)*, ICRA 2021
