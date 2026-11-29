# Global Localisation in a Self-Similar Warehouse: Our Track A Solution to the Eternal GLoc Challenge

## 1. Problem

The challenge is a kidnapped-robot problem. A robot is placed at an unknown pose in a large warehouse and gets:

- one 3D lidar scan, about 54,000–57,500 points on a 32 × 1,800 beam grid with a 70 m range, taken from a sensor 1.0 m above the floor;
- one camera image;
- a prior lidar map of the whole building: 8.8 million points covering about 160 m.

It has to output its pose. There is no GPS and no starting estimate. On this dataset roll, pitch and height are fixed, so the pose has three real degrees of freedom: x, y and yaw.

The building is designed to make this hard. Rack bays repeat about every 5 m along an aisle, and whole blocks of racking repeat about every 52 m. A scan taken in one aisle is almost indistinguishable from the same scan in another. Structure above the racks (trusses, lamps, HVAC) is the main way to tell places apart.

**Scoring.** Each scenario's loss is

L = 0.7 · min(e_t / 2 m, 1) + 0.3 · min(e_r / 20°, 1)

and the score is 100 · (1 − mean L). The capped terms make the cost very lopsided:

- landing in the wrong aisle costs about 1.75 points on a 40-scan set;
- improving mean translation error by 1 mm gains only 0.035.

So one alias costs about as much as 50 mm of error on every scan. That shaped our working rule: **no change was accepted if it lost a single scenario, however much it improved the average.**

## 2. Starting point and diagnosis

The organisers shipped four baselines:

| Baseline | Dev score |
| --- | --- |
| Correlative multi-slice search (`bl_bbs`) | 97.74, 39/40 correct |
| Camera re-ranker | adds nothing to `bl_bbs` |
| Evolutionary search | 27.96 |
| Polar-histogram retrieval | 7.63 |

`bl_bbs` missed exactly one dev scan, 000014, by 110 m. Our debugging tools showed:

- the true pose was the second correlation peak, at the same heading, beaten by 0.53%;
- the search scored the true cell correctly at every heading.

The search was finding the right place; the selection step was picking the wrong candidate. When we gave each scan five candidates, the true pose was among them for all 40 scans. So we treated candidate generation as solved and focused on ranking, and later on refinement.

Early on we also improved the evolutionary baseline from 27.96 to 35.42, by limiting samples to free space, sampling headings around the dominant directions, and adding a coarse-to-fine ICP cascade. It remained limited by how likely it was to sample near the right pose at all, so we stopped there (`research/notes/bl_ga/`).

## 3. Method discipline

Before changing any behaviour, we rewrote the baseline as our own pipeline (`research/tools/gloc_pipeline.py`). Run with the legacy flags, it produces output **byte-identical** to the shipped baseline.

Every later change was checked against that reference:

- **Speed and correctness changes** had to leave the output byte-identical.
- **Behaviour changes** were added one at a time and measured on all 40 scans.
- **Every measurement** reported SR@fine (correct within 0.5 m and 5°), mean and median error, and error split into along-aisle and cross-aisle parts.

We logged each idea as a numbered hypothesis (H1–H36) in a lab notebook (`research/docs/EXPERIMENTS.md`), with the exact command, the result and the reason it worked or failed. Robustness tests had their pass/fail rules written down before the sweeps ran, so results could not bend the rules afterwards. Constants fitted to the dev set were checked with leave-one-out and with 600 random paired split-halves.

## 4. Stage 1: global correlative search

**How it works.** Map and scan are each cut into five horizontal height bands, set as fractions of the building's height: floor, low rack, high rack, lower ceiling and roof deck. Each band becomes a binary top-down occupancy grid at 0.25 m per cell. For each of 120 headings (3° apart), the rotated scan grid is cross-correlated against the map grid at every position at once using FFTs. The bands are summed with weights, and the heading with the highest peak wins.

**Speed changes (output byte-identical):**

- real-valued FFTs (`rfft2`/`irfft2`) instead of complex ones;
- padding to FFT-friendly sizes (`next_fast_len`);
- float32 arithmetic;
- computing each band's map spectrum once per process instead of once per scenario and heading.

Together these made the search 5.2× faster (166.8 s → 32.2 s for the 40 scans).

**Latent indexing bug.** The baseline converted coordinates to grid cells by truncating instead of rounding down. Truncation folds everything in [−1, 1) cells onto cell 0, which adds a phantom row and column of occupancy at the grid edge. We switched to `floor()`. Output stayed byte-identical on dev, but the bug was real.

**The frame bug, our biggest correctness fix.** The scan is in the sensor's frame, with the origin 1 m above the floor. The band edges are heights in the map's frame. The shipped `bl_bbs` cut the scan into bands without shifting it, so every band boundary was applied 1 m too low. The evolutionary baseline shifted correctly; `bl_bbs` never did.

Raising the scan by the sensor height before banding fixed 000014 by itself and was worth +1.75 on dev (99.8535). On a set of 300 synthetic scans, aliases dropped from 84 to 7.

We first got the same +1.75 by re-weighting the bands to [1,2,2,1,1]. With the bands off by 1 m, that happened to put the weight on the racks: it hid the bug rather than fixing it. The 300-scan synthetic set exposed this, because the re-weighted version lost 36 of 300 there. The real cause was found by comparing our code against a teammate's parallel branch. After the fix, the stock weights went back in.

Two other search changes were measured and rejected:

- **a finer 0.125 m grid:** −1.75 and 5.7× slower;
- **a finer 1.5° heading step:** +0.003 for about 50% more time.

## 5. Stage 2: candidates and selection

The top K peaks of the winning heading's correlation surface are kept, at least 2.5 m apart. This rule (non-maximum suppression) makes them distinct places rather than neighbouring cells of one peak. Each candidate is then refined (Stage 3) and one is chosen.

**Ranking by ICP fitness fails (H3, H4).** Fitness is the fraction of scan points that find a map point within the match distance. On 000014 the true pose had the highest fitness. But choosing the candidate with the highest fitness fixed that scan and broke nine others, where an alias led by only 0.001–0.004.

Using synthetic data, we found out why. With a small map crop and a 70 m scan, fitness correlates at r = 0.995 with the share of the scan that falls inside the crop. It measures how enclosed the location is, not how well the scan matches. Differences between two look-alike bays are the same size as its noise.

**Blending works (H5).** Rank by the candidate's correlation score as a fraction of the top peak's, plus λ × fitness. Fitness can then break near-ties but cannot overturn a confident correlation lead. This gave 99.49 and 40/40 even before the frame fix.

We set λ and K using damaged scans rather than clean dev data, because dev had no aliases left (H17–H22, H28). K = 3 and λ = 0.3 are byte-identical to pure correlation ranking on clean dev. Under damage they recovered 5 more scans and lost none, with 3 refinements per scan instead of 5. They became the defaults in every pipeline.

## 6. Stage 3: refinement

Each candidate is refined with ICP against the map, cropped to a horizontal disc around the candidate. ICP starts at height z = 1.0 m. Starting at z = 0, as some code paths did, leaves every point out of matching range and returns zero fitness even from a perfect start.

**Point-to-plane tuning (H8, H9, H15):**

- **Crop radius 5 → 10 → 25 m.** Each step helped, because more map structure pins down the aisle direction. A 5 m crop also skews the normals at its edge: there, the error shows up almost entirely as rotation (0.103° → 0.020°).
- **Match distance 0.3 → 0.15 → 0.1 m.** This must stay above the scan-to-map residual, about 40 mm on dev. Below that there is a cliff: 0.05 m gives 11 mm error and 0.025 m gives 104 mm.
- **Normals from 10 nearest neighbours.** 5 neighbours collapses. The 0.5 m radius setting does nothing, because the neighbour count always binds first.
- **Geman-McClure robust kernel, scale 0.02.** It gently down-weights large residuals. Tukey made things worse: it drops weights all the way to zero, so at small scales it acts as a tighter hard cutoff and reproduces the cliff.

**GICP (H25).** Generalized-ICP from a single starting match distance was worse on every covariance model tried, losing 1–3 scans. What made it work was a coarse-to-fine schedule: 0.3 m, then 0.1 m. With raw covariances from 10 neighbours, GICP reached 99.9535 and 1.155 mm. It beat point-to-plane on 593 of 600 split-halves and was more accurate on all ten stress tests. Robust kernels on GICP were dead at every scale: they operate on Mahalanobis distance, not metres, and scored 94–96.

## 7. The accuracy floor and the map-frame offset

By then, ten different refinement variants (solvers, kernels, weightings, 3-DoF, symmetric ICP) all landed within 0.6 mm of each other, and averaging them made results worse. Independent methods sharing one error point to a common cause, not to the methods.

The signed errors showed it:

- mean dx was **+2.66 mm in world x, positive on 40 of 40 scans** (smallest +0.52 mm);
- in the robot's own frame the errors had no consistent sign.

A sensor-mounting error would turn with the robot's heading. An error fixed in world coordinates means the map's frame is offset from the frame the ground truth is written in. ICP was converging faithfully to a map that is itself shifted.

**Correcting it.** Subtracting the offset at output (one parameter: x only, the mean) raised dev from 99.8811 to 99.9464, with mean error 1.38 mm.

**Checks against overfitting:**

- leave-one-out gave 1.394 mm held-out against 1.379 mm in-sample;
- also fitting a y offset improved the in-sample number but made held-out error worse;
- the chosen setup won 593 of 600 paired split-halves.

This also changed how we read other results. Voxel downsampling looked like +0.018, but it was partly soaking up the offset; after the correction it was a loss. Normals from 10 neighbours have a larger raw error than from 100 but a more consistent one, so they win only once the constant is removed. Rule we adopted: remove the bias first, then compare variants.

Because the offset is fitted to the dev ground truth, the final submission does not apply it (§11).

## 8. Robustness

**Degraded-scan stress suite (H16–H22).** We damaged the 40 real dev scans by removing returns directly on the 32 × 1,800 beam grid, so ground truth stays exact. Modes:

- random dropout;
- sector occlusion;
- range clipping;
- dropping top, bottom or random rings;
- range noise;
- combinations of these.

Damage levels are nested, so curves can only get worse as damage grows. Undamaged runs are byte-identical copies of the originals. A method-agnostic tool runs any pipeline on any damaged set. This suite, not the clean dev set, is what set λ, K and the crop radius.

**Range clipping (H29).** Clipping the scan at 12 m was the main failure shared by every method. We detected it reliably (fewer than 5% of points beyond 15 m, or a maximum range under 25 m), with no false positives. Then we started ICP from the true pose for each remaining failure: 11 of 16 still fit poorly (fitness 0.19–0.29). The information is not in the scan, so no search or ranking change can fix those cases. Once the scan is cut short, the sensor's upward-looking beams no longer reach the ceiling, and the ceiling is what separates otherwise identical aisles.

**Results on harder test sets:**

| Test set | Shipped `bl_bbs` | Our GICP | Our point-to-plane |
| --- | --- | --- | --- |
| 15 damaged sets × 15 scans (H34) | 87.13, 187 found | 95.29, 212 | 95.28, 212 |
| 100 fresh synthetic poses (H35) | 87.47 | 95.35 | 95.36 |

Every condition without range clipping scored 15/15, at 99.73–99.91.

**Adversarial tests after the freeze (Great Test and Aliasing-Hell, `research/reports/`).**

*tough300* is 300 synthetic poses chosen to be hard:

- exactly one 22.2 m rack period away from real dev poses;
- within 5 m of the map edge;
- in the narrowest aisles.

On it, GICP scored 95.43, point-to-plane 94.24 and the baseline 82.66.

Three chained degradation mixes ("supa-hell") separated the refiners:

- **Structure-starved scans:** point-to-plane holds up better (66.94 vs 57.99). GICP needs structure to build its covariances.
- **Self-similar layouts:** a lattice of all measured rack periods, 18 offsets. The two pipelines tied (93.15 vs 93.11 on clean scans) and missed the same nine poses. The failures come from the shared search stage, not from the refiner.

The same test showed that a faster coarse-to-fine search variant cost 1.4–4.7 points on alias-dense sets, so it was left out of the final command.

## 9. Making it work on other maps and rigs

Several things were hard-coded and would break on a different building or sensor (H26). We replaced each with something measured at run time:

- **Map profile** (`map_precompute.py`, once per map, cached by file hash): floor and ceiling heights, height bands taken from the map's z-histogram, band weights from block cross-validation, and peak spacing from autocorrelation.
- **Sensor height** estimated from each scan's floor returns (0.995 m on dev).
- **Correspondence gate and scan voxel size** derived from the measured map point spacing. On dev these reproduce the hand-tuned 0.20 m and 0.12 m.
- **Coarse-to-fine match window**, so the method holds up when the residual is larger than on dev.
- **Rig calibration and gravity alignment** read from `calib.json`.

On dev, the full set of these settings scores the same as the tuned version (about 99.91). On a rig 0.3 m higher and on a map rotated 90° and moved 0.7 m, it held 99.905. The fixed version collapsed to 89.49 and 75.46.

**Sensor self-calibration** (`sensor_selfcal.py`, H36) estimates the lidar's range bias from scan-to-map residuals along each ray, pooled over confident scans, with no ground truth. If the bias exceeds 5 mm on at least 30 scans, the scans are corrected and localisation runs again, at most twice. With a simulated +30 mm range bias, the score went from 99.59 to 99.89. On dev the bias is about 0.2 mm, no second pass runs, and the output is unchanged.

**Zoned rack heights.** On the 150-scenario tiebreaker set, the five fixed stock bands scored 83.92 (122/150). Bands from the map profile scored 99.08 (149/150).

**Where portability stops.** We tested two further maps, `warehouse_alt` and `office_partitions`, with 30 scans each:

| Map | Shipped `bl_bbs` | Our pipelines |
| --- | --- | --- |
| `warehouse_alt` | 52 | 54–57 |
| `office_partitions` | about 11 | about 11 |

The dominant failure is a 180° heading flip. All K candidates come from the single best heading, so when that heading is the mirror image, no K can recover. Two changes together fix part of this (warehouse_alt 54 → 65):

1. searching across headings coarse-to-fine, so candidates span several headings;
2. letting ICP fitness weigh far more heavily (λ ≈ 10).

That conflicts with the λ that is safe on the main map, so it was documented rather than shipped (`research/results/diag5/FINDINGS.md`).

## 10. Compute and engineering

**Bottleneck and speed-ups (H27, H28).** Most of the time went into refining candidates nobody would pick and into recomputing per-map quantities. These speed-ups give the same poses:

- refining candidates lazily, which is exact for any λ;
- whole-map covariances and normals computed once and cached;
- a memory-mapped shared copy of the map;
- a spatial index for cropping;
- bands sliced in advance and correlated in one batch.

**Equal-conditions benchmark (H31, idle machine, 8 workers):**

| Pipeline | Time per scan | CPU-seconds | Memory per process |
| --- | --- | --- | --- |
| Shipped `bl_bbs` | 3.89 s | 26 | ~0.9 GB |
| Our GICP | 0.62 s | 3.6 | ~1.2 GB |
| Our point-to-plane | 0.45 s | 2.5 | ~1.0 GB |

The frozen commands run at 0.97 s and 0.83 s per scan, because they keep the full heading search.

**Pitfalls we fixed:**

- The worker pool uses `spawn`, not `fork`. Forking after Open3D has started its thread pools made the baseline's pool hang at shutdown, after every scan was done.
- `pool.map` keeps results in input order, so the output file is identical for any worker count.
- Runs are deterministic: the same command gives a byte-identical file every time.

## 11. Final submission

The pipelines were frozen on 2026-09-18 (H33). Their hashes are in `research/results/final/FROZEN_MD5.txt`. `submission/run.py` does four things:

1. builds the map profile (about 10 s, once per map);
2. runs the frozen GICP pipeline (`final_gicp_pipeline.py`): profile bands, scan raised by the sensor height, 120-heading FFT search, top 3 peaks, GICP with 0.3 m then 0.1 m windows, ranking by correlation + 0.3 × fitness;
3. self-calibrates the sensor's range bias;
4. re-runs on corrected scans only if the bias is significant.

There are no constants fitted to a particular map; in particular, the map-frame offset is not applied. A point-to-plane fallback (`final_p2plane_pipeline.py`) is selectable with `--pipeline p2plane`.

| Set | Shipped baseline | GICP (default) | Point-to-plane (fallback) |
| --- | --- | --- | --- |
| Dev (40 scans) | 97.74, 39/40 | **99.91, 40/40** | 99.88, 40/40 |
| Tiebreaker (150 scans) | 83.92 with fixed stock bands | **99.08, 149/150** at 0.91 s per scan | 99.09, 149/150 at 0.80 s |

The best number we reached during development was 99.95: GICP plus the dev-fitted offset.

**Comparison with a published method.** We ran 3D-BBS (Aoki et al., ICRA 2024) on the same 40 dev scans:

- CPU build, 8 threads;
- the authors' default parameters, with their recommended indoor 0.5 m grid;
- scored by the organiser's scorer.

| Method | Correct within 2 m and 0.05 rad (the paper's criterion) | Correct within 0.5 m and 5° (this challenge's criterion) | Score | Median error | Time per scan |
| --- | --- | --- | --- | --- | --- |
| 3D-BBS raw | 40/40 | 2/40 | 77.74 | 0.62 m | 19.9 s on average, 99.4 s at worst |
| 3D-BBS + our ICP | 40/40 | 40/40 | 99.88 | 3.4 mm | ~21.7 s |
| Ours | 40/40 | 40/40 | 99.91 | 2.4 mm | 0.6–1.0 s |

What this shows:

- Two completely different global searches (exhaustive branch-and-bound over 3D voxels, and banded FFT correlation) agree on all 40 scans. That is independent support that our answers are correct.
- The difference between them is cost: with the same local refinement, ours is about 20–30× faster on the same CPU.

Caveats:

- The 3D-BBS GPU build, which its authors report at sub-second speeds, would not compile against this machine's gcc 13.
- Its own public test data has no independent ground truth, so we did not score on it.

Logs and submissions are in `research/results/bbs3d_comparison/`.

**Out-of-domain check: KITTI sequence 07.** We built a benchmark in the same format from KITTI raw drive `2011_09_30_drive_0027`, using `research/tools/kitti_to_scenarios.py`:

- **Map:** 946 scans placed at their ground-truth poses.
- **Test scans:** 28 frames from the loop-closure revisit at the end of the drive. No frame within 100 of a query is in the map.

We ran the frozen submission unchanged on it.

| Method | Correct within 2 m and 5° (ground plane) | Correct within 0.5 m and 5° | Time per scan |
| --- | --- | --- | --- |
| Ours | 4/28 | 4/28 | 3.7 s |
| 3D-BBS | 24/28 | 1/28 | 71 s |
| 3D-BBS + our ICP | 24/28 | 14/28 | ~73 s |

The failure is structural:

- The search weights height bands meant for an indoor building, with the overhead bands trusted most.
- The HDL-64E's +2° upper field of view leaves those bands nearly empty.
- Un-normalised occupancy correlation then favours the most densely mapped region: all 24 misses land 183–200 m from the truth.
- The output height comes from one global floor, which fails on a road that climbs about 3 m.

Normalising the correlation by local map density, choosing bands by scan coverage instead of map height, and taking z from ICP are the obvious next steps. We did not tune them on this set. Details are in `research/results/kitti07/`.

## 12. What did not work

| Idea | Result | Why |
| --- | --- | --- |
| Multi-hypothesis hedging (H1, H36) | 79.00 at K = 3 | Aliases score within 10% of the truth, so the hedge also fired on correct scans and split their weight. Re-evaluated on real candidate dumps later, the best rule still cost 0.8. Equal-weight top-2 and top-3 scored 64.91 and 53.25. |
| Camera edge re-ranking (H2) | SR@fine 0.975 → 0.825 | The renders are very low-contrast (grey-level standard deviation about 7), so edges do not tell look-alike bays apart. |
| Camera landmarks (H13) | Not usable | Only three distinct objects appear in 40 frames, each seen once. Leave-one-out scored 0.57, and MobileNetV2 retrieval 9.54. Vision cannot help millimetre refinement: the best camera localisers reach 5–30 cm. The final system is lidar-only. |
| Synthetic training data (H6) | Abandoned as evidence | The first z-buffer renderer passed its acceptance test (98.19), but synthetic ICP converged 8.6× tighter than real, FFT peaks were 11.4% higher, and near-field returns were under-rendered about 2×. A later surfel ray-cast renderer is used only as a conservative probe; it never beats real data. |
| Correspondence re-weighting (H10) | Worse or no change | Weighting by normal direction, by band or with 3-DoF only redistributes along-aisle information; no subset of the scan carries more. |
| Symmetric ICP (H11) | 88.43, then 99.88 | The first version had two bugs. Fixed, it was genuine but smaller than the Geman-McClure gain. |
| Voxel downsampling (H14) | Looked +0.018, actually −0.02 | It was absorbing the map-frame offset. |
| The map's own shipped normals | Rejected | They match a 30-neighbour estimate, which is less consistent across scans than 10 neighbours. |

## 13. Lessons

1. **Prove a rewrite is faithful before changing behaviour.** Byte-identity guards made every later number trustworthy.
2. **Combine weak signals instead of substituting them.** ICP fitness hurt as a ranker but helped as a tie-breaker.
3. **A residual shared by many estimators is a bias, not an estimator problem.** Look at signed errors, and check which frame they are fixed in.
4. **A first implementation's negative result says something about the implementation.** Symmetric ICP went from 88.43 to 99.88 once its bugs were fixed.
5. **Tune on data that can fail.** With zero aliases left on dev, λ and K were set on damaged real scans with pre-registered rules. Synthetic data was treated as a smoke test, never as evidence.
