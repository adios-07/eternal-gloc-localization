# bl_ga: flaw inventory and implementation plan

Written the same way as the `bl_bbs` report: mechanism first, then the measurement
that would confirm or kill it, then a prediction written down *before* the run.
Everything here is derived from reading `baselines/bl_ga/run.py`,
`baselines/common/icp.py`, `baselines/common/bev.py`, `eval/metrics.py` and
`docs/BASELINES.md`. Where a claim is arithmetic or reasoning rather than a
measurement, it says so.

Baseline to beat: **27.96** (seed 0), spanning **27.96–32.05** over five seeds,
SR@fine **0.125–0.170**, 10.27 s/scenario.

---

## 0. What the code actually does

Per scenario, in order:

1. Read `lidar.pcd` (~57 k points), take a **uniform random 500-point subsample**.
2. Compute per-point fitness weights from the point's height band (`per-band`).
3. Draw **300 poses uniformly** over the map's xy bounding rectangle, yaw uniform
   over `[-π, π)`.
4. For 40 generations: score every pose (batched 3-D `cKDTree` query, inlier =
   nearest map point within **0.5 m**), keep the top 30 as elites, breed 240
   Gaussian-jittered children, inject 30 fresh uniform immigrants, shrink
   `sigma_xy` and `sigma_yaw` by 0.92.
5. Take the top 3 poses at least 1 m apart in xy (`distinct_top`), drop any whose
   fitness is below 0.98× the best (`confident_subset`).
6. Crop the map to **5 m** around each survivor, run point-to-plane ICP.
7. Weight the survivors by their **pre-ICP GA fitness share** and write them out.

Budget arithmetic (all exact):

| quantity | value |
| --- | --- |
| pose evaluations per scenario | 41 × 300 = **12,300** |
| KD-tree point queries | 12,300 × 500 = **6.15 M** |
| statistically independent draws | 300 + 40×30 = **1,500** |
| map footprint | 161.2 × 98.4 = **15,862 m²** |
| area per opening draw | 52.9 m² → **7.27 m** grid-equivalent spacing |
| rack-row pitch it must resolve | **5.0 m** |

The opening scatter is coarser than the alias period it has to distinguish. That
is your `bl_ga.txt` finding and it is correct.

---

## 1. Flaw inventory

Fourteen items. Severity is my estimate of score impact, not measured.

### Group A — the proposal distribution

**A1. Uniform over the bounding rectangle, including volume the robot cannot occupy.**
`random_population` draws from `(x_min, x_max) × (y_min, y_max)`. That rectangle
includes the inside of every rack block, the inside of walls, and any re-entrant
corner. A pose there is not merely unlikely, it is *impossible* — the ground truth
poses are rig poses and the rig has a body. Every draw spent there is wasted.
**Severity: high.** This is the specific thing `docs/BASELINES.md` names as the fix:
"a proposal distribution that is not uniform over the footprint."

**A2. Yaw is drawn uniformly over 360° in a building with four dominant orientations.**
Nothing in the code looks at the map's or the scan's dominant direction. This is
worse than A1 and nobody has written it down: the yaw dimension has the *narrowest*
basin of the three. For a scan point at range `r`, a yaw error `δ` displaces it by
`r·δ`, so the fitness stops registering agreement once `δ > d/r`. At `d = 0.5 m`
and a representative `r = 20 m`, that is **±1.43°** — 0.8 % of the yaw circle.
Position gets a 0.5 m basin out of 161 m; yaw gets 1.4° out of 360°. The yaw
dimension is roughly as hard as the two position dimensions combined, and it is the
one with the strongest available prior.
**Severity: high.**

**A3. Immigrants get exactly one generation to prove themselves.**
30 fresh uniform draws per generation. Each is scored once against a population of
elites that have been annealing for `g` generations. An immigrant that lands 2 m
from the truth scores no better than one that lands 100 m away (see B1), so it is
culled immediately. The immigrant stream only pays off if a draw lands *inside* the
sub-metre basin in a single shot — it can never convert "near" into "in".
**Severity: high.** This is why raising `IMMIGRANTS` (your idea 3) will disappoint:
you are buying more lottery tickets for a lottery whose winning square is the
problem, not the ticket count.

**A4. One seed shared across all 40 scenarios, and shared with the scan subsampler.**
`run_scenario` builds `np.random.default_rng(seed)` from the same `args.seed` for
every scenario, then uses that same stream for both `rng.choice` on the scan and the
population draw. The streams only decorrelate because `len(scan)` differs between
scenarios. This is fragile: two scenarios with equal-length scans get the *same*
300 opening poses, and a "seed sweep" is then not sampling 40 independent searches
per seed. **Severity: low for score, high for experimental hygiene.** Fix is one
line: `default_rng([seed, int(scenario_id)])`, and a second `rng` for the subsample.

### Group B — the fitness's capture radius

**B1. `INLIER_DIST_M` is fixed at 0.5 m while `SIGMA_XY_M` anneals from 2.0 m to 0.07 m.**
The search step size and the distance over which the fitness carries information are
never matched. At generation 0 the mutation jitter is 2.0 m; the fitness is flat
beyond ~0.5 m. The search is taking 2 m steps across a landscape whose only slope is
0.5 m wide. `sigma_xy` does not drop below the inlier radius until **generation 17**,
so the first 40 % of every run is a random walk with no usable gradient, and after
generation ~25 (`sigma_xy` ≈ 0.25 m) the search is polishing whatever it already has.
**Severity: highest.** This is the flaw I would put money on.

**B2. The inlier test is a hard 0/1 indicator, so the fitness is a plateau, not a slope.**
Two poses at 0.6 m and 40 m from the truth score identically on any given point.
Selection can only rank what the fitness distinguishes. A soft kernel
(`exp(-d²/2s²)`) over the same distances costs the same arithmetic and produces a
monotone slope over the whole capture radius.
**Severity: high**, and it composes with B1 rather than competing with it.

**B3. The fitness is one-sided.**
It rewards scan points that land on map structure. It never penalises a pose whose
scan puts structure where the map is empty, and never penalises map structure the
scan should have seen and didn't. That is exactly the asymmetry `bl_bbs` removes by
demeaning its map grids. `per-band` averaging drops the pedestal from 0.51 to 0.39;
a negative term would drop it further, and it is the *range above the pedestal* that
the search climbs.
**Severity: medium-high.**

**B4. The 500-point subsample is drawn uniformly, so the disambiguating band gets ~15 points.**
`docs/BASELINES.md` records that the truss/lamp/HVAC layer carries about **3 % of the
scan**. 3 % of 500 is 15 points. `per-band` weighting then gives that band a full vote
computed from a 15-point average — resolution 1/15, and binomial noise of roughly
±0.13 on a quantity whose real signal is a few hundredths. The one band that
distinguishes bays is the noisiest number in the fitness.
**Severity: medium-high**, and the fix is free (stratify the subsample by band).

### Group C — throughput, which is what caps the sample count

**C1. Exact 3-D nearest-neighbour search where only a threshold test is needed.**
6.15 M `cKDTree` queries per scenario against 8.8 M map points, to answer a *boolean*
question ("is anything within 0.5 m?"). A precomputed Euclidean distance field on a
0.2 m voxel grid answers it with one array index. Grid size: 806 × 492 × 60 = **23.8 M
cells**, 24 MB as `uint8` in 0.05 m units. Built once, cached to disk, reused for all
40 scenarios. Expected speedup on the fitness call: 1–2 orders of magnitude.
**Severity: high as an enabler.** Throughput is not scored, but it is what converts
into samples, and samples are the bottleneck.

**C2. Roughly the last 15 generations are spent after the anneal has converged.**
`sigma_xy` at generation 30 is 0.16 m, at generation 40 it is 0.07 m — both well
inside what ICP would recover anyway. Those generations are refining a pose that is
about to be handed to a refiner.
**Severity: medium.** That budget is free and should be spent on independent restarts.

**C3. No multiprocessing, unlike `bl_bbs`.**
`bl_bbs` ships a spawn-based worker pool (with a documented fork/Open3D deadlock
to avoid). `bl_ga` runs 40 scenarios serially at 10.27 s each. Same pattern applies.
**Severity: zero for score, high for iteration speed** — the same argument section 5.1
of your `bl_bbs` report makes.

### Group D — the back end

**D1. `ICP_CROP_RADIUS_M = 5.0`, the same value you already measured as wrong on `bl_bbs`.**
Worth +0.315 there. Two mechanisms, and the second is stronger than the normals
argument in your report: a 5 m crop taken inside a warehouse aisle contains the floor
slab and two parallel rack faces and **nothing that constrains motion along the aisle**.
The geometry is translation-degenerate in exactly the direction the aliasing runs.
10–15 m pulls in uprights and cross-aisles. And `bl_ga` starts 1–2 m from the truth
where `bl_bbs` starts within one 0.25 m cell, so the crop is centred worse here and
matters more. **Severity: high, transfers by construction.**

**D2. `max_correspondence_dist` is left at the 0.3 m default — and `bl_bbs`'s 0.15 m must NOT be copied.**
Your report adopted 0.15 m because `bl_bbs` hands ICP a pose already inside a
quarter-metre cell. `bl_ga` hands it a pose 1–2 m out (`docs/BASELINES.md`: converged
at 2.07 m on the run in the animation). At 0.15 m, most correspondences simply do not
exist and ICP does nothing. `bl_ga` needs a **coarse-to-fine cascade** (e.g. 1.5 m →
0.6 m → 0.2 m, 30 iterations each). Copying the `bl_bbs` constant here would be a
regression. **Severity: high, and it is a trap.**

**D3. ICP's fitness is computed and discarded.**
`x, y, yaw, _ = refine_pose(...)`, then `refined.append((x, y, yaw, float(fit)))` —
`fit` is the *pre-ICP GA fitness*. So the ordering and the weights are decided before
the only step that actually tests geometric agreement. `bl_retrieval_gicp`'s own
docstring records that selecting by ICP fitness rather than by the coarse score is
what fixed its analogous failure. **Severity: high.**

> On your report's `correlation(ICP fitness, error) = -0.063`: that was measured
> *across* 40 scenarios where 39 candidates were already correct to millimetres. You
> correlated a signal against a variable with almost no variance — classic range
> restriction, and the result is ~0 by construction. The question here is different:
> **within one scenario, does ICP fitness separate hypotheses that sit in different
> bays 10–150 m apart?** That is a fresh measurement and the old one does not bear on it.

**D4. `distinct_top` and `confident_subset` run before ICP, and separate in xy only.**
Two poses 1.2 m apart with 90° different headings survive as "distinct"; two poses
0.9 m apart with the same heading are merged. Yaw is not in the separation test at all.
And filtering by GA fitness at a 0.98 ratio before ICP throws away the candidate ICP
might have promoted. **Severity: medium.**

**D5. `hypothesis_weights` normalises raw fitness shares — and the loss is linear in the weights.**
`eval/metrics.py`: `L = Σ w_k·L_k + (1 − Σ w_k)·1`. That is linear in `w` over the
simplex, so it is minimised at a **vertex**: under your own belief, the optimal
submission is always all mass on the single hypothesis with the lowest expected loss.
Hedging is *weakly dominated* — it ties when your ranking is uninformative and loses
whenever the ranking carries any information at all.

`docs/CHALLENGE.md` says hedging "pays off exactly when you're genuinely unsure";
read that as "is not punished", not "beats committing". And today it is strictly a
loss: `oracle@fine == SR@fine` on all four arms means the alternates **never** held an
answer the primary missed, while near-tied fitnesses produce near-uniform weights
(0.34/0.33/0.33), so a correct primary is submitted at a third of its value.

Estimated cost, arithmetic only: multi-hypothesis in 14 % of runs × 12.5 % primary-correct
× ~0.66 loss surrendered = **≈ 0.0116 mean loss ≈ +1.16 score points** left on the table
by a change that deletes code. **Severity: medium-high, cost: one line.**

The corollary matters more than the fix: the three-hypothesis affordance is worth
nothing until you have a **re-ranker**. Its value is in identifying the right mode,
not in spreading mass across modes.

**D6. `crop_map_near` is O(map) per call.**
A full pass over 8.8 M points per hypothesis. Fine at K=3, painful at K=5–10 with
restarts. Build a 2-D cell index of the map once instead.

---

## 2. The diagnosis, in one paragraph

`bl_ga` fails for two multiplicative reasons, and every experiment reported so far has
attacked neither. **The proposal is uniform over a space that is mostly impossible**
(inside racks, and at headings the building does not support), and **the fitness only
carries information within 0.5 m and ~1.4° of the truth**, so a draw has to land
inside a target that is roughly `10⁻⁷` of the SE(2) volume, or be culled. Fitness
reweighting (`--banding`) changed the *scale* of the landscape without widening the
target. Crossover changed how children are bred without widening the target. Raising
`IMMIGRANTS` buys more tickets without widening the target. The two changes that widen
the target — a proposal restricted to reachable poses and plausible headings, and a
capture radius annealed to match the mutation step — are the ones nobody has run.

---

## 3. Measure first (before changing any search code)

Four diagnostics. All cheap, all produce a number that *predicts* the size of the gain,
so a change that is going to fail can be killed before it is written. This is Rule 1
from your `bl_bbs` report and it is the reason that report has as many measurements
in it as it does.

**M1 — Capture-radius profile.** For each of the 40 dev scenarios, take the GT pose and
sweep fitness along +x, along +y, and in yaw, at `INLIER_DIST_M ∈ {0.5, 1.0, 2.0, 4.0}`.
Record the offset at which fitness falls to the alias pedestal.
*Output:* a table of capture radius vs `d`, in metres and degrees.
*This single table predicts the entire gain from Stage 2.* Pre-register: if the capture
radius does not grow roughly linearly with `d`, the annealed-radius change is dead and
should not be written.

**M2 — Free-space audit.** Rasterise the map's "robot body" band (`z ∈ [0.2, 1.8] m`) at
0.25 m, erode by a robot half-width, keep the largest connected component. Report the
fraction of the bounding rectangle that survives, and check that **all 40 GT poses land
inside it**. If any GT pose falls outside, the mask is too aggressive and the erosion
radius or the band must change.
*Output:* one fraction (your estimate: 25–30 %) and a 40/40 containment check.

**M3 — Orientation audit.** Estimate the map's dominant direction (2-D orientation
histogram of local normals, or the peak of the Radon/FFT power spectrum of the rack-band
raster, taken mod 90°). Do the same per scan. Histogram `(GT yaw − map dominant) mod 90°`
across all 40 scenarios.
*Output:* if that histogram concentrates within ±10° of 0, the yaw prior is worth
somewhere between 9× and 18×. If it is flat, drop A2 entirely and say so.
This is the measurement that decides between your idea (ii) as written (hardcoded
0/90/180/270) and the data-driven version.

**M4 — Truth-in-top-K.** The exact diagnostic you ran for `bl_bbs`. Instrument the
population, take the top 5 modes ≥ 2 m apart, and record how often the truth is among
them and at what rank.
*Output:* if truth-in-top-5 is ~15 % (i.e. barely above SR@fine), then **no re-ranking
work can help** and Stage 5 should not be built until Stages 2–3 raise it. If it is
40 %+, re-ranking is the single biggest remaining lever.

**Stage 0 also rebuilds the instrumentation harness.** `docs/BASELINES.md` states that
the harness producing the basin-entry numbers "is not in the repo". You need it: it is
the only way to see whether a change moved *the search* rather than moving `distinct_top`
/ `confident_subset` / ICP downstream of it. `docs/BASELINES.md` documents exactly that
confound for crossover. Requirement: `evolve()` gains an optional `history` callback, and
a harness records per generation the best pose, the best fitness, the distance from truth,
and whether any population member is within 0.5 m of truth.

---

## 4. The changes, in order

Ordered by (expected gain) ÷ (cost × transfer risk). Stages 1 and 2 are independent;
3 and 4 depend on the diagnostics.

### Stage 1 — Back-end fixes. No search change, transfers by construction.

Cheap, and they raise the score *conditional on the search having worked*, which means
they compound with everything after.

```python
# baselines/bl_ga/run.py
ICP_CROP_RADIUS_M = 12.0          # was 5.0  (D1)
ICP_CASCADE_M = (1.5, 0.6, 0.2)   # was a single 0.3 m pass  (D2)
N_HYPOTHESES_CONSIDER = 5         # ICP this many
N_HYPOTHESES_SUBMIT = 1           # commit; see D5
HYPOTHESIS_MIN_SEP_M = 2.0        # was 1.0; below one rack pitch is the same bay
HYPOTHESIS_MIN_SEP_DEG = 15.0     # new: yaw was not in the separation test at all
```

```python
def refine_cascade(scan, local_map, x, y, yaw):
    """Coarse-to-fine ICP. Returns (x, y, yaw, fitness_at_finest)."""
    fitness = 0.0
    for dist in ICP_CASCADE_M:
        x, y, yaw, fitness = refine_pose(scan, local_map, x, y, yaw,
                                          init_z=SENSOR_HEIGHT_M,
                                          max_correspondence_dist=dist)
    return x, y, yaw, fitness
```

and in `run_scenario`, the ordering change that matters (D3, D4):

```python
top_poses, top_fitness = distinct_top(poses, fitness,
                                       N_HYPOTHESES_CONSIDER,
                                       HYPOTHESIS_MIN_SEP_M,
                                       HYPOTHESIS_MIN_SEP_DEG)
# no confident_subset here: filter AFTER the evidence exists, not before

refined = []
for (x, y, yaw), ga_fit in zip(top_poses, top_fitness):
    local_map = crop_map_near(map_points, x, y, ICP_CROP_RADIUS_M)
    if local_map.shape[0] <= 100:
        continue
    rx, ry, ryaw, icp_fit = refine_cascade(scan, local_map, x, y, yaw)
    refined.append((rx, ry, ryaw, icp_fit, ga_fit))

refined.sort(key=lambda r: r[3], reverse=True)      # rank by ICP fitness (D3)
refined = refined[:N_HYPOTHESES_SUBMIT]
```

**Measurement:** full 40-scenario run, five seeds, one change at a time. Report score,
SR@fine, SR@coarse, oracle@fine, and the within-scenario re-rank accuracy from M4.

**Pre-registered predictions:**
- Crop 5 → 12 m: **+0.3 to +1.0**. Larger than the `bl_bbs` gain because the start pose
  is worse. Signature to check: the residual error should shrink preferentially *along*
  the aisle axis. If it does not, the degeneracy argument is wrong and only the normals
  argument survives.
- ICP cascade: **+0.5 to +1.5**, concentrated in scenarios where the GA landed in the
  right bay but 1–2 m along it (S-coarse hits that miss S-fine). Check `SR@coarse −
  SR@fine` before and after; that gap is exactly the population this change targets.
- Commit to one hypothesis: **+1.0 to +1.3** (arithmetic in D5). If measured gain is far
  from that, my model of when the hedge fires is wrong and D5 needs re-deriving.
- Rank by ICP fitness: **conditional on M4**. If truth-in-top-5 is ≤ 0.20, predict ≈ 0
  and do not draw conclusions from it yet.

**Transfer risk:** low. Crop radius and cascade are geometric, not map-specific. The
weight change is a property of the scorer, not of the map.

### Stage 2 — Annealed capture radius and a soft kernel. (B1, B2)

The one change I expect to dominate everything else.

```python
INLIER_DIST_START_M = 3.0    # matched to SIGMA_XY_M's opening scale, not to it/6
INLIER_DIST_END_M   = 0.5    # the current constant, reached at the end
SOFT_KERNEL = True           # exp(-d^2 / 2s^2) instead of d <= s
```

```python
def evaluate(poses, scan, tree, point_weights=None, inlier_dist=INLIER_DIST_END_M):
    ...
    dist, _ = tree.query(points, k=1, workers=-1)
    d = dist.reshape(len(poses), -1)
    score = (np.exp(-0.5 * (d / inlier_dist) ** 2) if SOFT_KERNEL
             else (d <= inlier_dist).astype(np.float64))
    if point_weights is None:
        return score.mean(axis=1)
    return (score * point_weights).sum(axis=1) / point_weights.sum()
```

and in `evolve`, tie the radius to the same anneal that already governs the step size:

```python
inlier = INLIER_DIST_START_M
decay = (INLIER_DIST_END_M / INLIER_DIST_START_M) ** (1.0 / max(1, generations - 1))
for _ in range(generations):
    fitness = evaluate(poses, scan, tree, point_weights, inlier_dist=inlier)
    ...
    sigma_xy *= SIGMA_DECAY
    sigma_yaw *= SIGMA_DECAY
    inlier *= decay
```

**Why this should work.** The capture radius scales with `d` in both position and
heading. At `d = 3.0 m` the position basin is ~6× wider (≈36× in area) and the yaw
basin at a 20 m representative range widens from ±1.4° to ±8.6° (≈6×). Effective target
volume grows by roughly two orders of magnitude, against a fixed 1,500 draws. The soft
kernel then means a pose *near* the basin is ranked above one far from it, so an
immigrant that lands 2 m out is no longer culled on arrival (A3 dissolves as a
side-effect). The tightening schedule restores the original 0.5 m discrimination for
the final ranking, so nothing is given up on precision.

**The obvious objection, and how to test it.** A larger `d` also blurs aliases together
— the pedestal rises and bays become *less* distinguishable. That is why it must be a
schedule and not a constant, and it is why M1 is run first. Ablate three arms: fixed 0.5
(control), fixed 3.0, annealed 3.0 → 0.5. Prediction: fixed 3.0 finds the right *region*
more often but the right *bay* less often (SR@coarse up, SR@fine flat or down); annealed
beats both. If fixed 3.0 beats annealed, the anneal is over-engineering and should be
dropped.

**Pre-registered prediction:** basin-entry rate (from the Stage 0 harness, measured
pre-ICP) rises from 0.17 to **0.45–0.70**. Score: **+15 to +35**. This is the change that
either works or sends the whole plan back to the drawing board.

**Transfer risk:** low-medium. `INLIER_DIST_START_M = 3.0` is a tuned constant, but it is
tuned against the *mutation step*, which is itself already in the code. The defensible
framing is "the fitness's reach should match the search's step", and the value follows
from `SIGMA_XY_M`, not from this map.

### Stage 3 — A structured proposal. (A1, A2, A3)

Only build the parts M2 and M3 justify.

**3a — Free-space mask.**

```python
def build_free_mask(map_points, res=0.25, body_band=(0.2, 1.8), robot_radius=0.45):
    """2-D boolean mask of poses the rig could physically occupy.

    Occupied = any map return in the robot's own height band. Eroding by the robot
    radius removes cells the body would not fit in; taking the largest connected
    component removes voids sealed inside rack blocks that the lidar happened to
    see into through a gap between uprights, which is the failure mode a raw
    'no points here' test has on a scanned map rather than a CAD model.
    """
    import scipy.ndimage as ndi
    body = map_points[(map_points[:, 2] >= body_band[0]) & (map_points[:, 2] < body_band[1])]
    ix = np.floor((body[:, 0] - x_min) / res).astype(np.int64)
    iy = np.floor((body[:, 1] - y_min) / res).astype(np.int64)     # np.floor, not astype: your 5.4
    occ = np.zeros(shape, dtype=bool)
    occ[ix, iy] = True
    free = ~ndi.binary_dilation(occ, _disk(robot_radius / res))
    labels, _ = ndi.label(free)
    return labels == np.bincount(labels.ravel())[1:].argmax() + 1
```

Then `random_population` rejection-samples against the mask (or, cheaper, samples
directly from the mask's index array — one `rng.choice` over the free cells plus a
uniform jitter within the cell, which is O(n) and exact).

Your point in `bl_ga.txt` about lidar seeing *through* rack gaps is exactly right, and
the connected-component step is the principled version of "ignore empty cells smaller
than the robot". Worth stating that way in the write-up: it is a reachability
constraint, not a size heuristic.

**3b — Orientation prior.** Conditional on M3.

```python
def dominant_direction(points_xy, res=0.25):
    """Building's principal axis, mod 90 degrees, from the rack-band raster's
    Fourier power spectrum. Returns an angle in [0, pi/2)."""
```

Draw yaws as: `PRIOR_SHARE` (start at 0.7) from the four alignments
`{θ, θ+90°, θ+180°, θ+270°}` with a ±10° Gaussian, and `1 − PRIOR_SHARE` uniform. The
uniform remainder is the graceful-degradation clause: if the evaluation map is not
rectilinear, or a scenario is genuinely off-axis, you keep 30 % of the old behaviour
rather than losing the scenario outright. This is your 50/50 split idea, with the split
moved toward the prior and the axis *measured* per map instead of hardcoded to 0/90/180/270
— which also removes the transfer risk your idea (ii) would otherwise carry.

**Pre-registered predictions:** free-space mask alone, **+3 to +8** (draws land in
reachable space; the gain is bounded by the 3–4× density increase M2 reports).
Orientation prior alone, **+5 to +15** if M3's histogram concentrates, **≈0** if flat.
Both together, sub-additive with Stage 2 — Stage 2 widens the target, these two shrink
the haystack, and once the target is wide enough the haystack matters less. Predict the
combination at **60–75 %** of the sum of the individual gains, and say so in advance so
that a sub-additive result reads as confirmation rather than disappointment.

**Transfer risk:** free-space mask, low (derived from the map at run time, no tuned
constant except robot radius, which is a rig property). Orientation prior, low *if*
the axis is measured per map and the uniform remainder is kept; high if you hardcode
0/90/180/270.

### Stage 4 — Throughput, and spending it on restarts. (C1, C2, C3, B4, A4)

```python
# fitness: voxel EDT instead of exact NN
EDT_RES_M = 0.2                # 806 x 492 x 60 = 23.8 M cells, 24 MB as uint8
EDT_UNIT_M = 0.05              # stored distance quantum, caps at 12.75 m
```

Build once with `scipy.ndimage.distance_transform_edt` over the map's occupancy voxels,
quantise to `uint8`, cache to `map/prior_map.edt.npz`. Query with trilinear
interpolation (`scipy.ndimage.map_coordinates(order=1)`), which keeps the quantisation
error well under the 0.05 m quantum rather than the 0.17 m half-diagonal a
nearest-cell lookup would give.

**Non-negotiable validation gate:** against the `cKDTree`, on 10⁵ random poses, report
(a) the correlation of the two fitness values, (b) Spearman rank agreement, (c) the
fraction of pose *pairs* the two disagree about ordering. If rank agreement is below
0.99 the grid resolution is too coarse — do not ship it and do not use it for the final
generations. The safe design is a two-stage fitness: grid for the coarse generations,
exact tree for the last few and for the final ranking.

Then spend the speedup:

```python
RESTARTS = 4
GENERATIONS = 12          # was 40; the anneal is done by ~17 and useless by ~25
```

Four independent 12-generation searches is four independent basin lotteries at the same
cost as one 40-generation search of which 15 generations were polish. This is your idea
2 ("multiple independent runs") moved *inside* the compute budget instead of multiplying
it — and unlike running 5 seeds and picking the best, it is legal on the hidden eval set,
where you have no ground truth to pick with.

Also in this stage, both nearly free:

- **Stratified scan subsample (B4):** draw `SCAN_SAMPLE // n_bands` points *per band*
  instead of 500 uniform. The disambiguating band goes from ~15 points to 100. Predict
  **+2 to +5** and a visible drop in seed-to-seed spread, since that spread is partly
  subsample noise. Check: run five seeds, compare the range, not just the mean.
- **Per-scenario RNG (A4):** `np.random.default_rng([seed, int(scenario_id)])` plus a
  separate stream for the subsample. Score-neutral by design; it makes every subsequent
  seed sweep mean what you think it means.
- **Worker pool (C3):** copy `bl_bbs`'s spawn-based pool verbatim, including the
  fork/Open3D deadlock note.

### Stage 5 — Re-ranking, if and only if M4 says the truth is in the set. (D3, D5)

Once Stages 2–3 raise truth-in-top-K, the top-K set becomes worth re-ranking, and the
repo already ships two re-rankers that nobody can currently use:

1. **ICP fitness**, now that it survives (D3).
2. **`bl_vpr_rerank`**, which "cannot change anything when it is handed a single
   hypothesis" — which is precisely what `bl_ga` hands it today. Emit K=3–5 distinct
   modes in *different bays* and the camera re-ranker becomes a genuine disambiguator,
   scoring hypotheses on signage and floor markings that lidar geometry cannot see. It
   is a documented composition of the repo's own components and it is a system-level
   result rather than a constant change.

Pipeline: `bl_ga --emit-hypotheses K=5` → `bl_vpr_rerank` → commit weight 1.0 to the
top-ranked. Note the asymmetry that makes this attractive: for `bl_bbs` the re-ranker
has nothing to do because its primary is already right; for `bl_ga` it has everything
to do.

Also revisit here: your section 5.6 finding (cell-centre vs corner) explicitly recorded
that sub-cell precision "only becomes measurable if the system ever submits more than
one candidate, which it currently does not." A `bl_ga` that emits K hypotheses is the
system where that finding becomes live.

---

## 5. Experiment ledger

Fill in as you go. One change per run, five seeds each, full 40 scenarios, and the
prediction written before the run.

| # | Change | Stage | Cost | Predicted | Measured | Transfers? |
| --- | --- | --- | --- | --- | --- | --- |
| M1 | capture-radius profile | 0 | 1 h | — | | — |
| M2 | free-space audit + 40/40 containment | 0 | 1 h | 25–30 % free | | — |
| M3 | orientation histogram | 0 | 1 h | concentrated ±10° | | — |
| M4 | truth-in-top-5 | 0 | 2 h | 0.20–0.30 | | — |
| 1 | ICP crop 5 → 12 m | 1 | 10 min | +0.3 … +1.0 | | yes |
| 2 | ICP coarse-to-fine cascade | 1 | 30 min | +0.5 … +1.5 | | yes |
| 3 | rank by ICP fitness | 1 | 30 min | cond. on M4 | | yes |
| 4 | commit to one hypothesis | 1 | 5 min | +1.0 … +1.3 | | yes |
| 5 | annealed capture radius | 2 | 2 h | **+15 … +35** | | mostly |
| 6 | soft kernel | 2 | 30 min | +2 … +6 | | yes |
| 7 | free-space proposal | 3 | 4 h | +3 … +8 | | yes |
| 8 | orientation prior | 3 | 4 h | +5 … +15 or 0 | | yes |
| 9 | voxel-EDT fitness | 4 | 6 h | 0 score, 10–50× | | yes |
| 10 | 4 restarts × 12 gens | 4 | 30 min | +3 … +10 | | yes |
| 11 | stratified subsample | 4 | 30 min | +2 … +5 | | yes |
| 12 | per-scenario RNG | 4 | 5 min | 0 | | yes |
| 13 | worker pool | 4 | 1 h | 0 score | | yes |
| 14 | camera re-rank on K modes | 5 | 4 h | cond. on M4 | | yes |

**Reporting discipline, carried over from the `bl_bbs` report.** `bl_ga` is stochastic
and spans ~4 score points across seeds at fixed configuration. A single-seed comparison
is an anecdote. Every row above is **mean over five matched seeds, with the range
reported**, and the bar a change has to clear is the one `docs/BASELINES.md` already
set for `--banding`: **lead the control on all five seeds**, not just on the mean.
`uniform` crossover failed exactly that bar with a better mean, and it was right to
reject it.

---

## 6. Pre-registered negatives

Written down now so they are not re-tested later, and so that a surprise is legible
as a surprise.

- **Tuning `POPULATION`, `ELITE_K`, `SIGMA_*`, `SIGMA_DECAY`, `CROSSOVER_RATE`:** no
  effect beyond noise. Every one of these changes how the search *exploits*; none
  widens the target. `docs/BASELINES.md` already measured this for crossover.
- **Raising `IMMIGRANTS` alone:** ≤ +2, and negative past ~100. More tickets, same
  winning square, fewer generations to convert a win (your own note in `bl_ga.txt`).
  It becomes worth revisiting *after* Stage 2, because a wider capture radius is what
  makes an immigrant convertible.
- **A different `--banding` mode:** already measured; `per-band` wins; nothing left.
- **Copying `bl_bbs`'s 0.15 m ICP correspondence distance:** predicted **regression**
  here, for the reason in D2.
- **Copying `bl_bbs`'s band weights `[1,2,2,1,1]`:** predicted ≈0. Those weights fix a
  *ranking* problem between two well-separated peaks that the search had already found.
  `bl_ga`'s problem is that it never finds the peak. Your section 5.5 mechanism does not
  apply until the search does. (Worth running once anyway — it is one line — but predict
  zero and mean it.)
- **Making the search 3-D (searching z):** z is pinned at the rig height by the design.
  Adding a dimension to a search that cannot cover three is strictly worse.

---

## 7. What would falsify this plan

- **M1 shows the capture radius does not grow with `d`.** Then B1 is wrong, Stage 2 is
  dead, and the real limit is that the aliases are genuinely indistinguishable at every
  scale — in which case the answer is the camera (Stage 5) and nothing else.
- **M3's histogram is flat.** Drop A2 and the orientation prior; the yaw arithmetic
  still stands but there is no prior to exploit, and Stage 3 shrinks to the free-space
  mask alone.
- **M4 shows truth-in-top-5 ≈ SR@fine.** Then the population genuinely contains only
  one mode and every re-ranking idea (D3, D5, Stage 5) is worthless until Stages 2–3
  land. Do them first and re-measure; do not build the re-ranker on faith.
- **Stage 2 lands but SR@coarse rises far more than SR@fine.** The search is now
  finding the right *region* and failing to resolve within it. That is an ICP problem,
  not a search problem, and the effort moves to Stage 1's cascade and to `small_gicp`.

## 8. A note on where this can realistically land

`bl_bbs` is at 99.85 and is exhaustive. `bl_ga` will not beat it on this map — it is a
sampler competing with a method that evaluates every placement, and on a 161 × 98 m
footprint exhaustive is affordable. The honest framing for the write-up is that
`bl_ga`'s claim is **scaling**: it pays only for what it samples, so it is the method
that survives a map where `bl_bbs`'s grid does not fit. Taking it from 28 to somewhere
in the 60s–80s, with the gain attributed to a measured proposal distribution and a
matched capture radius rather than to tuned constants, is a stronger result for the
write-up than another point on `bl_bbs` — and it directly answers the sentence
`docs/BASELINES.md` leaves open: *"What would is a proposal distribution that is not
uniform over the footprint."*
