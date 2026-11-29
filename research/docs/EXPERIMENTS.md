# Experiment log

Every hypothesis tried against bl_bbs's dev miss, what it scored, and why it
failed. Purpose is to stop dead ends being re-run and to feed the method
write-up.

> **Keep this current.** Every new experiment gets an entry here — the
> hypothesis, the command that produced it, the measured score, the caveats,
> and why it did or did not work. Add negative results too; they are the most
> expensive thing in this file to re-derive. Commands live in
> [`cmds.md`](../cmds.md).

All numbers are Track A, the 40-scenario dev split, scored with `eval/score.py`.
Every score below traces to a directory under `out/results/`.

### Timing methodology (read before quoting any sec/scenario)

`sec/scenario` is wall-clock total ÷ 40 with N workers in parallel — a
**throughput** figure, not per-scenario latency. A single scenario in one
process takes ~38–47 s.

Timings are **not** comparable to [`BASELINES.md`](BASELINES.md), which states
its column "is from the original baseline run on different hardware and is not
re-measured here."

Early timings in this file were taken on a machine under uncontrolled load and
swung up to **1.8×** on identical work (two byte-identical `bl_bbs` runs
recorded 1143 vs 2085 CPU-seconds). A controlled re-measurement on a quiet
machine — interleaved 8/16/8/16, all 40 scenarios per run — gives the reliable
figures:

`bl_bbs`, the only baseline with a `--workers` flag, interleaved 8/16/8/16:

| workers | sec/scenario (2 reps) | median | wall | cpu-seconds | peak RSS |
| --- | --- | --- | --- | --- | --- |
| 8 | 3.70, 3.80 | **3.75** | ~150 s | ~1010 | 1107 MB |
| 16 | 2.96, 3.25 | **3.11** | ~124 s | ~1700 | 1108 MB |

All four submissions were byte-identical to each other and to the original
`out/sub_bbs.txt`, confirming worker count changes throughput only, never the
answer.

**Doubling workers buys only 1.21×**, because cpu-seconds rise ~70% — the FFT is
memory-bandwidth bound, so workers contend. And **2.65 s/scenario is not
reachable on this box**: the best single run is 2.96, and going past 16 workers
would saturate bandwidth further *and* exceed RAM (32 × ~1.1 GB ≈ 35 GB against
~25 GB free). Peak RSS above is one process, not the aggregate.

### Self-reported runtimes are not comparable across baselines

Each baseline starts its own runtime clock after a different amount of setup, so
the `runtime_sec_per_scenario` in its `.meta.json` understates its true cost by
a different factor. Measured with `/usr/bin/time` (true wall) on the quiet
machine, one run each, 40 scenarios:

| baseline | true wall | wall ÷ 40 | its own meta | meta/scen | **hidden setup** |
| --- | --- | --- | --- | --- | --- |
| `bl_bbs` (8w) | ~150 s | **3.75** | 148 s | 3.70 | ~2 s (map load) |
| `bl_ga` | 106.8 s | **2.67** | 101.2 s | 2.53 | 5.6 s (map + KD-tree) |
| `bl_vpr_rerank` | 9.6 s | **0.24** | — | — | writes no meta sidecar |
| `bl_retrieval_gicp` | 876.7 s | **21.92** | 290.9 s | 7.27 | **585.8 s** |

**`bl_retrieval_gicp` hides 67% of its runtime.** Its clock starts after
`build_database`, so the entire retrieval-database construction is invisible in
the number it publishes: it self-reports 7.27 s/scenario against a true 21.92.
`bl_bbs` and `bl_ga` hide only map loading, so their self-reported figures are
substantially honest.

The cause is a missing spatial index. `build_database` walks a 2 m grid
(81 × 49 ≈ 3,969 positions) and calls `crop_map_near` at each one, which scans
**all 8.8 M map points** — roughly 35 billion distance evaluations,
single-threaded, each allocating an 8.8 M-element temporary. The query phase
then adds ~2,000 more full-map crops (40 scenarios × 25 candidates × 2) plus
1,000 `refine_pose` calls. `bl_ga` builds one `cKDTree` and queries it;
`bl_retrieval_gicp` never does.

Only one rep was taken for these three (all deterministic), so there is no
variance spread for them — unlike the `bl_bbs` worker table above, which is the
one place a spread was actually needed.

## Reference points

| method | score | SR@fine | oracle@fine | wrong / 40 | sec/scenario (true wall) |
| --- | --- | --- | --- | --- | --- |
| `bl_bbs` (shipped baseline) | **97.74** | 0.975 | 0.975 | 1 | 3.75 (8w) / 3.11 (16w) |
| `bl_vpr_rerank` on `bl_bbs` | 97.74 | 0.975 | 0.975 | 1 | 0.24 |
| `bl_ga` (seed 0) | 27.95 | 0.125 | 0.125 | 35 | 2.67 |
| `bl_retrieval_gicp` | 7.63 | 0.000 | 0.000 | 40 | 21.92 |
| random guess (floor) | 1.64 | — | — | — | — |

Which scenarios each gets wrong (S-fine, primary hypothesis):

| method | wrong |
| --- | --- |
| `bl_bbs` | `000014` |
| `bl_vpr_rerank` on `bl_bbs` | `000014` (unchanged — one hypothesis cannot be reordered) |
| `bl_ga` | 35 of 40; the 5 it gets **right** are `000005, 000017, 000028, 000029, 000030` |
| `bl_retrieval_gicp` | all 40 |
| H3 fitness-select | `000000, 000005, 000008, 000011, 000022, 000025, 000026, 000027, 000032, 000034` |
| **H5 blend (λ=1.37)** | **none** |

Cost and quality are uncorrelated here: `bl_ga` is the *fastest* method in wall
time (2.67) and scores 27.95, while `bl_bbs` at 8 workers costs 3.75 and scores
97.74.

`bl_vpr_rerank` ties `bl_bbs` because it was handed one hypothesis per scenario;
a list of one cannot be reordered. All four reproduce `docs/BASELINES.md`
exactly.

**Best result: [H14](#h14--porting-docsslight_refinementmd-the-win-was-not-where-its-author-thought)
— 99.94647, SR@fine 1.000**, mean e_t 1.379 mm, via `tools/gloc_pipeline.py`
with `--crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm
--kernel-scale 0.02 --bias-x-m 0.002998`. The full ladder from 97.74 is in the
scoreboard below; the two largest single steps are the band weights (H7, +1.75,
the alias fix) and the constant map-frame correction (H12, +0.05).

Superseded in turn: H5 (99.49, fixed 000014 at *selection*), H7 (99.85, fixed it
at *search*), H8/H9 (99.88, ICP tuning + GM kernel), H12 (99.94, bias). H1–H4
all failed; read them before trying anything in that direction again.

H5 has a standalone technical write-up in [`METHOD.md`](METHOD.md);
`README_SOLUTION.md` at the repo root is the current end-to-end description
including an implementation specification. This file remains the running lab
notebook, including the failures.

## Scoreboard — every configuration worth reproducing

All on dev Track A, 40 scenarios, 8 workers. Every row is a single command on an
unmodified checkout; `cmds.md` has the full flag sets. `corr.` = score if the
H12 x-bias correction is fitted per config leave-one-out (comparable across rows;
see H14 for why raw and corrected rank differently).

| H | configuration | file | score | SR@fine | mean e_t | corr. | status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| — | `bl_bbs` shipped baseline | `baselines/bl_bbs/run.py` | 97.7411 | 39/40 | (alias) | — | reference |
| — | `bl_vpr_rerank` on bl_bbs | `baselines/bl_vpr_rerank/run.py` | 97.7411 | 39/40 | (alias) | — | no-op |
| — | `bl_ga` seed 0 | `baselines/bl_ga/run.py` | 27.9504 | 5/40 | — | — | reference |
| — | `bl_retrieval_gicp` | `baselines/bl_retrieval_gicp/run.py` | 7.6261 | 0/40 | — | — | reference |
| H3 | select by ICP fitness | `tools/bbs_fitness_select.py` | 82.0670 | 30/40 | (10 aliases) | — | failed |
| H5 | FFT + λ·fitness blend, λ=1.37 | `tools/bbs_blend.py` | 99.4922 | 40/40 | 10.187 mm | 99.5143 | superseded |
| H7 | report fixes, defaults | `tools/gloc_pipeline.py` | 99.8537 | 40/40 | 3.847 mm | 99.9112 | superseded |
| H8 | + crop 25, match 0.1, max_nn 100 | `tools/gloc_pipeline.py` | 99.8822 | 40/40 | 3.176 mm | 99.9354 | superseded |
| H9 | + GM kernel 0.02 | `tools/gloc_pipeline.py` | 99.8867 | 40/40 | 3.054 mm | 99.9376 | superseded |
| H10 | custom p2plane solver (fidelity) | `tools/gloc_pipeline.py --icp-solver custom` | 99.8831 | 40/40 | 3.163 mm | 99.9365 | check only |
| H10 | 3-DoF constraint | `... --icp-dof 3` | 99.8824 | 40/40 | 3.183 mm | 99.9353 | null |
| H10 | normal-space weights | `... --icp-weights normal-space` | 99.7965 | 40/40 | 4.848 mm | 99.7950 | failed |
| H10 | band weights in ICP | `... --icp-weights band` | 99.8753 | 40/40 | 3.367 mm | 99.9330 | failed |
| H11 | symmetric ICP | `... --icp-objective symmetric` | 99.8847 | 40/40 | 3.106 mm | 99.9406 | small gain, superseded |
| H12 | H9 + `--bias-x-m 0.002659` | `tools/gloc_pipeline.py` | 99.9381 | 40/40 | 1.585 mm | — | superseded |
| H14 | their config (K=1, GICP, voxel, bands) | `tools/gloc_pipeline_v2.py` | 99.8862 | 40/40 | 2.927 mm | 99.9071 | did not reproduce their 99.908 |
| H14 | GICP alone | `... --icp-solver gicp` | 99.6555 | 40/40 | 9.649 mm | 99.5169 | failed |
| H14 | voxel 0.12 alone (max_nn 100) | `... --icp-voxel-m 0.12` | 99.9044 | 40/40 | 2.570 mm | 99.9336 | best *without* bias |
| H14 | bands `1,1,2,2,1` | `... --band-weights 1,1,2,2,1` | 99.8869 | 40/40 | 3.048 mm | 99.9378 | wash |
| H14 | max_nn 10 + GM 0.02 + bias 0.002998 (bands `[1,2,2,1,1]`, match 0.1) | `tools/gloc_pipeline.py` | 99.9465 | 40/40 | 1.379 mm | 99.9459 | **retired (H24/H26): the `[1,2,2,1,1]` weights compensated the z-frame bug; 75.31 / 216 on the *synthetic* 300** |
| **H24** | **z-shift + legacy bands + match 0.1 + crop 25 / nn10 / GM 0.02 + bias 0.002999** | **`tools/gloc_pipeline_v2.py --band-z-shift`** | **99.9464** | 40/40 | 1.377 mm | — | **production** (frame fix instead of the weight hack; match 0.3 variant withdrawn in H26 — 300-set is synthetic) |
| H14 | + voxel 0.06 (bias 0.002687) | `tools/gloc_pipeline_v2.py` | 99.9492 | 40/40 | 1.304 mm | — | on the shelf: 488/600 split-half, below bar |
| H14 | max_nn 10 + voxel 0.12 | `tools/gloc_pipeline_v2.py` | 99.6697 | 40/40 | 9.287 mm | — | unstable: 000031 at −265 mm |
| H25 | GICP raw knn 10, single window 0.1 | `tools/gloc_pipeline_gicp.py` | 99.2884 | 40/40 | 20.151 mm | — | 3 scenarios sit at their FFT-peak init |
| **H25** | **GICP raw knn 10, schedule `0.3,0.1`, bias 0.002237** (bands `[1,2,2,1,1]`) | **`tools/gloc_pipeline_gicp.py`** | **99.9535** | 40/40 | **1.155 mm** | 99.9529 | **dev best; 593/600 vs H14 champion; core stress suite +0/−0, 10/10 more accurate** |
| H27 | H25 winner through `gloc_pipeline_gicp_v2.py --lazy-k --map-cov global --cov-cache --coarse-to-fine 60 --batch-bands`, bias 0 | `tools/gloc_pipeline_gicp_v2.py` | 99.9083 | 40/40 | 2.445 mm | — | same poses as H25 `--map-cov global` (tie); **0.96 s/scan vs 6.67**, 4 workers |
| H25 | same, under H24 search flags (z-shift, legacy bands), bias 0.002247 | `... --band-z-shift --band-weights legacy` | 99.9533 | 40/40 | 1.159 mm | 99.9527 | 600/600 vs the H24 config on dev |

Benchmark sweeps (H15 onward) live in `out/bench/<param>/table.md` and are not
repeated here.

## The diagnosis that framed everything

Not a hypothesis — the measurement the rest of the work responds to
(`tools/bbs_debug.py`).

`bl_bbs` misses exactly one dev scenario, **000014**. Its true pose is the
**second** correlation peak, beaten by **0.53%** (752.7 vs 748.7), at the same
heading, 110.2 m along the aisle on an identical-looking bay. The exhaustive
search scores the true cell at *every* heading and never loses it.

**The failure is selection, not search.** Everything below is an attempt to fix
the selection.

## H1 — Multi-hypothesis hedging

**Idea.** The scorer pays for probability mass on good poses
(`L = Σ wₖ·L(Tₖ) + (1−Σwₖ)·1`), so hedging across genuine aliases should cap the
loss, and collapsing to weight 1.0 when one peak dominates should make it a
strict superset of top-1.

**Built.** `n_candidates` + non-max suppression in `common/bev.py`;
`--k-consider` in `bl_bbs/run.py`: take top-K peaks, ICP-refine each, keep the
best 3 by ICP fitness, weight them gated on BEV score (`keep_ratio` 0.9).
*(Reverted — the baseline is back to as-shipped.)*

| arm | score | SR@fine | oracle@fine | sec/scenario |
| --- | --- | --- | --- | --- |
| K=1 (control) | 97.74 | 0.975 | 0.975 | 7.89 |
| K=3 | **79.00** | 0.975 | **1.000** | 8.15 |
| K=5 | **75.00** | 0.925 | 0.925 | 8.38 |

K=1 output was verified **byte-identical** to the shipped baseline.

**Why it failed.** Aliases routinely score within 10% of the true peak, so a
`keep_ratio` of 0.9 fired the hedge on *correct* scenarios too, splitting weight
~0.5/0.5 and turning `L≈0` into `L≈0.5` on the 39 scenarios that were already
right. Hedging only pays where the primary is wrong — 2.5% of the time here — and
costs everywhere else.

**Caveats.**
- `keep_ratio = 0.9` was a guess, never tuned. A much tighter gate is the one
  untested idea with quantified upside (see [Untested](#untested--next)).
- K=5 scored *worse* than K=3: the submission is capped at 3 hypotheses, and
  ranking the 5 candidates by ICP fitness culled the true peak in some
  scenarios (oracle@fine fell 1.000 → 0.925).
- Compute was never the issue — ICP is cheap beside the FFT sweep (+0.26 s/scenario
  at K=3, +0.49 at K=5).

**What it did establish.** `oracle@fine = 1.000` at K=3: the true pose is in the
candidate set for all 40 scenarios.

## H2 — Camera edge re-ranking

**Idea.** The camera is evidence independent of lidar geometry, and the
challenge docs position it as the way out of rack aliasing. H1 finally gave
`bl_vpr_rerank` multi-hypothesis input to work on.

| input | score | SR@fine |
| --- | --- | --- |
| H1 K=3 hypotheses | 78.37 | **0.825** |
| H1 K=5 hypotheses | 75.69 | **0.750** |

**Why it failed.** Edge agreement actively demoted correct primaries — SR@fine
fell from 0.975. The scenes are deliberately low-contrast (`edge_score.py` notes
captured images come back with grayscale std ≈ 7), so structural edge overlap
does not discriminate between near-identical bays.

**Caveat.** Only the *shipped* re-ranker at its defaults (auto-Canny,
`dilate_px=2`) was tested. This is not a verdict on vision generally, nor on the
above-rack band specifically.

## H3 — ICP-fitness selection

**Idea.** On 000014 the true peak had the **highest** ICP fitness (0.443 vs
0.366 and 0.375) even though it lost on correlation. ICP fitness is a finer,
independent signal — point-to-plane agreement over the full 3D scan rather than
a coarse 2D occupancy overlap. Selecting by it avoids hedging dilution entirely,
since the submission stays a single pose at weight 1.0.

**Built.** `tools/bbs_fitness_select.py` — top-K peaks, ICP each, submit the one
with the best fitness.

| | score | SR@fine | wrong / 40 |
| --- | --- | --- | --- |
| baseline | 97.74 | 0.975 | 1 |
| fitness-select (K=3) | **82.07** | **0.750** | 10 |

It **fixed 000014** and **broke 9 others**.

**Why it failed.** Fitness overrode the correlation argmax on 11 of 40
scenarios. In all 10 breakages the true pose was peak 0, and the alias that
stole the pick led on fitness by only **0.001–0.004** — noise, not signal.
Per-scenario evidence (camera, lidar, pose) is in `out/bbs_fit_wrong/`.

## H4 — Gated fitness override

**Idea.** H3's failures all had tiny fitness margins; 000014's was 0.077. So
override the argmax *only* when the fitness lead exceeds a threshold `b`, and
derive `b` from data rather than guessing.

**Built.** `tools/topk_peak_dump.py` — dumps all K=5 NMS'd peaks for all 40
scenarios (200 rows) with FFT score, ICP fitness and GT error, then derives
thresholds and simulates the rule.

**Alias-fitness noise band** — over the 39 scenarios where peak 0 *is* the true
pose, so every positive gap is noise by construction:

| metric | mean | p95 | p99 | max |
| --- | --- | --- | --- | --- |
| gap vs peak 0, best alias | −0.0160 | +0.0018 | +0.0046 | **+0.0052** |

An alias out-scores the true peak 0 in **12 of 39**. The only true-margin case is
000014, at **+0.0772** — about 15× the noise ceiling, which makes the gate look
obviously separable.

**It is not.** Simulating the rule as it would actually run, **no `b` beats the
baseline**:

| b | fires on | fixed | broke | SR@fine |
| --- | --- | --- | --- | --- |
| 0.000 | 13 scenarios | 0 | 12 | 0.675 |
| 0.005 | 2 | 0 | 1 | 0.950 |
| ≥ 0.010 | 1 (000014) | **0** | 0 | **0.975** |

At `b ≥ 0.01` the gate fires on exactly the right scenario and *still picks the
wrong pose*: at K=5 the fitness argmax in 000014 is rank 4 (an alias at
e_t = 16.8 m, fitness 0.4430), beating the true rank 1 (0.4427) by **0.0003**.
The best a gate can do here is become a no-op.

Ceiling for *any* max-fitness rule: the fitness argmax is the true pose in
**27/40** scenarios, versus **39/40** for simply trusting the FFT argmax.

**Caveats.**
- The upper bound rests on a **single** true-override example (n=1). The noise
  band is well sampled (n=39), so the "fitness is noise at 10⁻³" claim is solid;
  the "a gate cannot fire correctly" claim generalises from one case. It is not
  a threshold-tuning problem though — the argmax lands on a wrong peak *inside*
  that scenario.
- 25 peak pairs sit closer than one rack pitch at 2.5 m suppression, so some of
  the 5 candidates are the same bay counted twice.

## H5 — Linear blend of FFT score and ICP fitness (works)

**Idea.** H3 and H4 both *replaced* the FFT score with fitness at the point of
decision. Instead keep both: score each peak as

```
score = fft_pct_of_peak0 + lambda * icp_fitness
```

and take the per-scenario argmax. `lambda = 0` is the shipped baseline (FFT
argmax); `lambda = inf` is pure fitness selection (H3). The question is whether
any blend beats both endpoints.

**Measured** with `tools/topk_peak_dump.py --analyze-only` over the existing
200-row CSV — no re-search needed, since the decision only uses columns already
dumped.

| lambda | SR@fine | score | flips vs lambda=0 |
| --- | --- | --- | --- |
| 0 (baseline) | 0.975 | 97.74 | — |
| 0.01 | 0.975 | 97.74 | — |
| 0.03 | 0.975 | 97.74 | — |
| 0.1 → 10 | **1.000** | **99.49** | 000014: rank 0 → 1, FIXED |
| 30 | 0.975 | 97.76 | 000014 fixed, 000027 broke |
| 100 | 0.850 | 89.04 | 7 broke |
| inf | 0.675 | 76.83 | 13 broke |

Rather than infer the optimum from the grid, the winner of a scenario only
changes where two peaks' score lines cross, so SR@fine is a step function of
lambda whose breakpoints can be solved exactly. Doing that:

**SR@fine = 40/40 = 1.000 for lambda in (0.06926, 27.19)** — a single open
interval **392x wide**. Geometric centre `lambda = 1.37`.

**Verified end to end**: a submission built at `lambda = 1.37` and scored with
`eval/score.py` gives **99.49, SR@fine 1.000, SR@coarse 1.000** (vs the
baseline's 97.74 / 0.975) — confirming the CSV arithmetic against the official
scorer. Written to `out/sub_bbs_lambda.txt`.

**Why this works where H3 and H4 failed.** The blend is a *ratio* test: an alias
wins only if its fitness lead exceeds `(1/lambda) x` its FFT deficit. At
`lambda = 1.37` an alias 5% down on FFT needs a fitness lead of ~0.037 — far
above the +0.0052 noise ceiling — so alias noise can no longer buy a flip. But
000014's true peak is only **0.0053** down on FFT while leading fitness by
**0.0771**, so it clears easily. It is the one candidate in the whole dev set
with a tiny FFT deficit paired with a large fitness lead.
This also explains H4 precisely: gating on the fitness lead *alone* fires on
000014 but then hands the pick to the max-fitness peak, which was rank 4 — an
alias 27% down on FFT. The blend penalises that deficit and rank 4 loses.

**Caveats.**
- **The entire gain is one scenario.** n=1 positive example. The interval's
  lower bound (0.069) is set by 000014 alone; its upper bound (27.19) by a
  single alias-noise case (000027).
- **`lambda` is tuned on dev** — one hyperparameter fitted on the same 40
  scenarios it is scored on. The defence is that the plateau is 392x wide rather
  than a knife edge, so the choice is not delicate; but "a plateau exists" is
  still established from one positive case, and the eval set is what counts.
- Untested whether the interval survives a different NMS radius. At 5 m
  suppression the rank-4 alias may not be a candidate at all, which would move
  the bounds.
- **Cost is not reliably measured yet.** The K sweep recorded 7.89 / 8.15 / 8.38
  s/scenario for K=1/3/5, suggesting ~+6%. But those runs came from the
  uncontrolled-load period (see [Timing methodology](#timing-methodology-read-before-quoting-any-secscenario)),
  and they ran in ascending K order, so a monotonic rise is exactly what machine
  drift would also produce. The +6% is plausible on mechanism — the FFT sweep is
  shared and only 4 extra 5 m-crop ICP runs are added — but it needs
  re-measuring interleaved on a quiet machine before being quoted.


## H6 — Synthetic scenario generation (infrastructure, phases 0-3 passing)

**Idea.** Every bound on lambda rests on one scenario: the lower bound on 000014,
the upper on a single alias in 000027. Rendering additional scenarios from the
prior map (explicitly permitted by `docs/RULES.md`) turns n=1 into a distribution.
Full write-up in [`SYNTHETIC_DATA.md`](SYNTHETIC_DATA.md).

**Built.** `tools/synth_scan.py` — standalone spherical z-buffer renderer with
azimuth splatting. Phases 0-3 complete; Phase 4 (500 poses) not started.

**Key measurements that redirected the work:**

- **ICP fitness is a local-enclosure statistic, not a match-quality one.**
  `refine_pose` crops the map to 5 m while scans reach 70 m, so
  `corr(fitness@GT, frac(r<5 m)) = 0.995`. This also explains H4: alias fitness
  gaps of 0.001-0.004 are differences in local enclosure between two bays, which
  is why they behave as noise.
- **There is no clutter to model.** Residual scan@GT -> map is unimodal at
  0.040 m with *zero* mass beyond 1 m, so the planned `clutter_frac` and
  `p_dropout` knobs model things that do not exist.
- **The naive renderer under-returns in the near field by ~2x** while total point
  count looks fine (0.92-0.98x real) — beams slip between map points at close
  range and register on the far wall behind. Point count is a misleading
  validation metric; `frac(r<5.3m)` is the one that matters.

**Result.** Acceptance gate passed: `bl_bbs` on the synthetic 40 scores **98.19,
SR@fine 0.975**, missing exactly one scenario — not 100.00, so the generator is
not too clean. The quantities lambda depends on transfer to within ~25%, and
within-scenario fitness spread matches near-exactly (0.0654 vs 0.0665).

**Cancelled sub-experiment — the self-matching-ICP "fix".** Synthetic ICP converges
8.6x tighter than real (0.62 vs 4.33 mm median) because returns are map vertices.
A ray-plane-intersection fix was proposed to move returns off the vertices onto the
local tangent plane. **Measured: it cannot work.** `refine_pose` uses point-to-plane
ICP, whose residual for a point constructed to lie on that plane is zero by
construction — the metric is deliberately blind to in-plane displacement. Testing
with isotropic 3D noise (strictly stronger, since it also has a normal-direction
component the metric *does* penalise) moved the median from 1.31 mm only to 1.82 mm
even at sigma = 56 mm, the full map point spacing and 2.8x the sensor's own range
noise — still short of real's 3.88 mm. The cause is not vertex coincidence but that
the synthetic cloud is generated from the same geometric model ICP fits it to, so
zero-mean per-point noise averages out over 57k points. Replaced with an accurate
limitation statement; details in [`SYNTHETIC_DATA.md`](SYNTHETIC_DATA.md).

**Two further negative results on scan fidelity.** Synthetic scans score ~11%
higher than real on the FFT correlation at the true pose (1400.8 vs 1256.9).
(1) *Lateral jitter is counterproductive.* Displacing returns perpendicular to
their ray, calibrated to match real's range-independent residual (sigma=0.04 gives
median 0.0425 vs real 0.0413), pushed the FFT score the **wrong way** (+11.4% ->
+19.7%), shrank the within-scenario fitness spread (0.0654 -> 0.0607) and removed
the one informative case. Cause: BEV occupancy is **binary**, so spreading points
along a surface lights up *more* map-occupied cells and raises the score. Only
off-surface returns can lower it. `--lateral-sigma` reverted to 0.0.
(2) *The residual distribution is the wrong calibration target* — matching it to
3% degraded every metric that matters. And the gap it targets is inert anyway:
lambda uses `fft_pct_of_peak0`, a **ratio**, so a uniform FFT scale error cancels
exactly. Kept from this round: rejection sampling on point count
(`--min-points 53000`), enforcing the real 53,674-57,499 range.
**Future work (F2, low priority):** mixed-pixel returns at depth edges are the
only untried mechanism that could lower the FFT magnitude — judge it by the FFT
score, never by the residual. Full detail in [`SYNTHETIC_DATA.md`](SYNTHETIC_DATA.md).

**Caveats.** The +/-0.02 per-scenario near-field gate was *not* met (11/40) and is
not reachable by the splat cap; it was re-specified onto within-scenario structure
after establishing that absolute level offsets cancel in the differences lambda
uses. Synthetic overstates fitness noise (+0.0065 vs +0.0052), so harvested lambda
upper bounds read tighter than truth. Synthetic ICP converges 8.6x tighter than
real (0.62 vs 4.33 mm median), so **this set must not be used to estimate absolute
score** — it is valid for peak-selection structure only.

### H6b — `test_v2_output` acceptance gate (2026-09-12): REJECTED, do not use

Second synthetic set, `scenarios/test_v2_output/` (40 dirs, `lidar.pcd` only,
same ids/poses as `scenarios/dev/A`, scored against `scenarios/dev/gt/A.txt`).
Unmodified `baselines/bl_bbs/run.py`, `--workers 8`, on both sets:

| | real `dev/A` | synth `test_v2_output` |
| --- | --- | --- |
| score | 97.74 | 99.89 |
| SR@fine / SR@coarse | 0.975 / 0.975 | 1.000 / 1.000 |
| mean loss | 0.0226 | 0.0011 |
| misses | 1 (000014, e_t 110.2 m) | 0 |
| median e_t over hits | 4.40 mm | 2.32 mm |
| runtime s/scenario | 4.22 | 4.24 |

Submissions `out/sub_v2_real.txt`, `out/sub_v2_synth.txt`; results
`out/results/dev_v2_real_20260912_025503/`, `out/results/dev_v2_synth_20260912_025504/`.

**Verdict: the v2 set is unusable and is rejected outright.** It fails the
H6 acceptance gate on every axis that matters. The v1 set reproduced the single
aliasing miss (98.19 / 0.975); v2 scores 40/40, so the alias structure on 000014
— the one thing a synthetic set exists to reproduce — does not transfer; the true
peak wins outright on synthetic. Other tells that v2 is
cleaner than real: the FFT peak score at the answer is ~1.6x real (e.g. 000038:
2137 vs 1351), ICP fitness is *lower* (0.18 vs 0.30, fewer near-field returns
enclosed within the 5 m crop), and 000036's real 0.175 m / 2.4 deg refinement
wobble is absent (0.8 mm). Unlike v1, this set is not even usable for
search-structure checks: a set with no hard cases measures nothing. Do not run
further experiments on `test_v2_output`; any number derived from it is
meaningless for the real data. Regenerate with `tools/synth_scan.py` (v1 recipe)
or fix the generator until it reproduces the 000014 miss.


## H7 — New pipeline: report fixes + blend (99.85, 40/40)

**Idea.** `docs/GLoc-Report-10-9-26.docx` documents five changes taking `bl_bbs`
from 97.740 to 99.854. Port them **without touching the repository's original
pipeline**, combined with H5's top-K + ICP + blended selection.

**Built.** `tools/gloc_pipeline.py` — self-contained scan -> submission. Imports
only stdlib/numpy/scipy/open3d and unmodified `baselines/common/*`; nothing from
`tools/`. `baselines/` is byte-identical to HEAD throughout (`git diff HEAD --
baselines` empty, 65 tests green). Three of the five fixes needed no library edit
at all — crop radius and match distance are already call-site arguments to
`refine_pose`, and band weights are just the values returned by
`build_slice_bands`. Only the `np.floor` indexing and the FFT padding live inside
library functions, so the pipeline carries local copies of those two.

**Validation ladder** — every fix behind a flag, so legacy mode must reproduce the
original exactly before any fix is layered on:

| rung | adds | expected | measured |
| --- | --- | --- | --- |
| 0 | legacy everything | byte-identical to `out/sub_bbs.txt` | **byte-identical** |
| 1 | fast FFT (next_fast_len + rfft2 + float32) | byte-identical | **byte-identical**, 166.8 s -> 32.2 s (**5.2x**) |
| 2 | floor index | byte-identical | **byte-identical** |
| 3 | ICP crop 5 -> 10 m | 98.056 | **98.0558** |
| 4 | ICP match distance 0.3 -> 0.15 m | 98.104 | **98.1043** |
| 5 | band weights [1,1,1,2,2] -> [1,2,2,1,1] | 99.854 | **99.8537**, 40/40 |

Mean e_t **3.85 mm**, mean e_r **0.0077 deg** (report: 3.8 mm / 0.0077). Agreement
to 4 decimals on every rung. Rung 0 is the load-bearing check: it proves the
locally reimplemented rasterise and FFT are faithful, so the later gains are the
fixes and not an artefact of the reimplementation.

The measured speedup is **5.2x**, against the report's 2.28x. Both are
byte-identical output; the difference is presumably the starting build, not the
change.

**The blend is now a no-op on dev.** lambda sweep at K=5 under the new weights:

| lambda | score | SR@fine |
| --- | --- | --- |
| 0, 0.01, 0.1, 1, 10 | 99.85 | 1.000 |
| 100 | 98.11 | 0.975 |

Every lambda in [0, 10] gives byte-identical output, and K=5/lambda=0 is
byte-identical to K=1/lambda=0. This is the correct outcome, not a regression:
the band weights fix 000014 in the **search**, which is strictly better than H5
fixing it in **selection**, so the override has nothing left to do. H5's old
interval (0.069, 27.19) does not carry across — under the new weights there is no
lower bound at all (truth is rank 0 on all 40), only an upper bound, verified safe
to at least 10 and broken by 100. Default left at **lambda = 0**, which reproduces
the validated 99.854; the blend stays available as eval-set insurance where
SR@fine will not be 1.000.

**Deliberately not ported:** the cell-centre-instead-of-corner change. The report
measured -0.009 and reverted it — refinement absorbs the coarse offset entirely,
which also closes off making the search grid finer.

## H8 — ICP parameter tuning: 99.8537 -> 99.8822, then exhausted

**Goal.** H7 leaves SR@fine at 1.000 on all 40 dev scenarios, so aliasing is no
longer costing anything and the only remaining lever is accuracy. With
`L = 0.7·min(e_t/2,1) + 0.3·min(e_r/20,1)`, mean e_t of 3.85 mm is worth about
0.135 score; reaching **99.9 needs mean e_t <= 2.53 mm**, a 20% cut.

Measurement tool: `tools/icp_metrics.py` (new, analysis-only, never imported by
the pipeline). It reports score and SR@fine through the shipped scorer plus the
translation-error breakdown every entry below is judged on, including the
along-aisle / cross-aisle split.

**Result.** Three parameter changes to ICP, no algorithm change:

| config | score | SR@fine | mean e_t | median e_t | mean e_r |
| --- | --- | --- | --- | --- | --- |
| H7 default (crop 10 m, match 0.15 m, max_nn 30) | 99.8537 | 1.000 | 3.847 mm | 3.913 mm | 0.00775 deg |
| crop 25 m, match 0.1 m, max_nn 30 | 99.8812 | 1.000 | 3.214 mm | 3.225 mm | 0.00421 deg |
| **crop 25 m, match 0.1 m, max_nn 100** | **99.8822** | 1.000 | **3.176 mm** | 3.227 mm | 0.00443 deg |

Best submission: `out/nn/nn100.txt`. Gap to 99.9 is **0.0178**.

**Match distance has a sharp optimum at 0.1 with a cliff below it.**

| match distance | score | mean e_t | median e_t |
| --- | --- | --- | --- |
| 0.100 | 99.8822 | 3.176 mm | 3.227 mm |
| 0.075 | 99.7107 | 7.594 mm | 3.285 mm |
| 0.050 | 99.5932 | 11.030 mm | 3.470 mm |
| 0.035 | 98.0868 | 49.507 mm | 5.478 mm |
| 0.025 | 95.9221 | 103.557 mm | 88.646 mm |

Note the median holds while the mean explodes from 0.075 down to 0.035: the
tightening does not degrade the typical scenario, it *drops individual
scenarios* out of correspondence entirely. That is the signature of a hard
in/out threshold, and it is the motivation for trying a soft kernel (H9).

**max_nn is flat.** Across a 10x range the score spread is 0.007 — inside the
noise of a single scenario's contribution:

| max_nn | 10 | 20 | 30 | 50 | 100 |
| --- | --- | --- | --- | --- | --- |
| score | 99.8792 | 99.8754 | 99.8812 | 99.8813 | 99.8822 |
| mean e_t (mm) | 3.305 | 3.386 | 3.214 | 3.201 | 3.176 |

100 is kept because it is the best of a flat set, not because the difference is
meaningful. **Normal radius is inert**: at 0.5 m in this map, `max_nn` binds
first, so changing the radius changes no normal.

**Two negative / diagnostic results that re-frame the whole problem:**

- **ICP initialisation is irrelevant.** Starting refinement *at ground truth*
  converges to the same error as starting from the FFT peak. So the residual is
  **where the cost minimum sits**, not a convergence failure, and nothing that
  only improves the starting pose (annealing, multi-scale, a finer search grid)
  can help. Only changes to the objective can.
- **The residual is anisotropic.** Along-aisle |dx| **2.783 mm** vs cross-aisle
  |dy| **1.206 mm**, ratio **2.31**, along-aisle dominant in **34/40**. This is
  the aisle degeneracy of point-to-plane in a corridor, showing up directly in
  the error. Along-aisle carries ~87% of the error magnitude, so **a ~30% cut in
  that one component clears 99.9**.
- **ICP drifts in the 3 DoF the submission discards.** It converges to z off by
  **2.05 mm** and tilt **0.0048 deg**, while ground truth is exactly z = 1.0,
  roll = pitch = 0 (verified bit-exact). At a 25 m crop, 0.0048 deg is ~2 mm of
  lever-arm displacement — the same order as the entire error.

**Conclusion: parameter tuning is exhausted.** Every knob the current objective
exposes is either at a measured optimum with a cliff (match distance), flat
(max_nn), inert (normal radius), or irrelevant (initialisation). The anisotropy
and the out-of-plane drift say where the remaining error lives; both point at
the *cost function*, which is what H9 onward change.

**Caveat carried forward for every H9+ entry.** The remaining accuracy budget is
0.117 score. A single scenario dropping out of S-fine costs about **1.75**,
fifteen times that budget. So a variant that lowers mean e_t but loses one
scenario is a large net loss, and the anisotropy ratio must be reported
alongside the mean: a change that improves e_t *without* shrinking the 2.31
ratio is not fixing the degeneracy it claims to fix and should not be trusted to
generalise to the eval set.

## H9 (Test 2) — Robust kernel instead of a hard correspondence cutoff

**Idea.** H8 measured a cliff below match distance 0.1: the median e_t barely
moves while the mean explodes, i.e. tightening the cutoff throws individual
scenarios out of correspondence rather than degrading everything smoothly. That
is the signature of a hard in/out threshold. A robust kernel replaces it with a
graded downweight, so a point just past the cutoff contributes a little instead
of nothing.

**Built.** `--robust-kernel {none,tukey,gm,huber,cauchy}` and `--kernel-scale`
in `tools/gloc_pipeline.py`, passed to `TransformationEstimationPointToPlane`.
**Regression guard:** `--robust-kernel none` at the tuned config is
**byte-identical** to `out/nn/nn100.txt` (99.8822), so the flag adds no path of
its own when off.

All runs at `--k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1
--normal-max-nn 100`. Baseline row is the same config with the kernel off.

| kernel | scale | score | SR@fine | mean e_t | median e_t | \|dx\| | \|dy\| | ratio |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | — | 99.8822 | 1.000 | 3.176 mm | 3.227 mm | 2.783 | 1.206 | 2.31 |
| Tukey | 0.02 | 94.7942 | 1.000 | 128.462 mm | 116.070 mm | 82.818 | 75.854 | 1.09 |
| Tukey | 0.05 | 99.3989 | 1.000 | 15.615 mm | 3.167 mm | 8.400 | 8.529 | 0.98 |
| Tukey | 0.1 | 99.7157 | 1.000 | 7.301 mm | 3.122 mm | 2.702 | 5.523 | 0.49 |
| Tukey | 0.2 | 99.8840 | 1.000 | 3.130 mm | 3.197 mm | 2.738 | 1.197 | 2.29 |
| Geman-McClure | 0.2 | 99.8824 | 1.000 | 3.174 mm | 3.235 mm | 2.778 | 1.203 | 2.31 |
| Geman-McClure | 0.1 | 99.8828 | 1.000 | 3.163 mm | 3.226 mm | 2.770 | 1.190 | 2.33 |
| Geman-McClure | 0.05 | 99.8830 | 1.000 | 3.152 mm | 3.202 mm | 2.753 | 1.208 | 2.28 |
| **Geman-McClure** | **0.02** | **99.8867** | 1.000 | **3.054 mm** | 3.119 mm | 2.659 | 1.185 | 2.24 |

**Result: a real but small gain. Best is GM at scale 0.02 — 99.8867, +0.0045
over the tuned baseline, mean e_t 3.176 -> 3.054 mm.** SR@fine stays 1.000
everywhere, so nothing was traded away for it.

**Reading the two kernels against each other is what makes the result
interpretable, and it is the opposite of the headline.** Tukey *redescends*: past
its scale it assigns exactly zero weight, so a small Tukey scale is a
**tighter** cutoff than the hard one, and it reproduces the H8 cliff almost
exactly (0.05 -> 15.6 mm, 0.02 -> 128 mm, matching the hard-threshold collapse at
0.05 and 0.035). Tukey only reaches the baseline at scale 0.2, i.e. once it is
wide enough relative to the 0.1 m cutoff to be nearly quadratic and therefore
nearly *not robust at all*. GM never fully rejects, and improves monotonically as
its scale **shrinks**, which under a non-redescending kernel means progressively
downweighting large residuals without discarding them.

So the mechanism is **not** "the hard cutoff was discarding useful points just
outside it" — that hypothesis predicts wider is better, and Tukey's collapse at
small scales disproves it. What actually helps is **downweighting the large
residuals still inside the 0.1 m window**, which is why only the soft,
non-redescending kernel wins and why the win is small: those points are a small
minority of a set already trimmed to 0.1 m.

**The anisotropy barely moves: 2.31 -> 2.24.** Per the H8 caveat, this is the
mechanism check, and it says the kernel is not touching the aisle degeneracy —
it is shaving the residual uniformly. Consistent with the size of the gain.

**Cost.** Zero: same code path, one extra argument, no measurable runtime change.

**Status vs target.** 99.8867 leaves **0.0133** to 99.9, needing mean e_t
<= 2.53 mm against the 3.054 mm achieved. The kernel closes about a quarter of
the gap. The remaining error is still 87% along-aisle, so the degeneracy-targeted
tests (3-DoF constraint, normal-space weighting) are still where the rest has to
come from.

## H10 (Tests 0, 1, 3) — Custom weighted solver: 3-DoF, normal-space, band weights

**Why a custom solver.** Open3D's `registration_icp` has no per-correspondence
weighting hook and no way to constrain the update, so Tests 0, 1 and 3 all need
the normal equations written out. `refine_pose_custom` in
`tools/gloc_pipeline.py` is an explicit Gauss-Newton point-to-plane ICP:
correspondences from a `cKDTree`, row `J_i = [p_i x n_i, n_i]`, damped weighted
solve, left-composed update. New flags `--icp-solver {open3d,custom}`,
`--icp-dof {6,3}`, `--icp-weights {none,normal-space,band}`.

**Fidelity check (the load-bearing one).** The custom solver at 6 DoF with no
weighting must reproduce the open3d path, or nothing below means anything:

| | score | mean e_t | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- |
| open3d (`out/nn/nn100.txt`) | 99.8822 | 3.176 mm | 2.783 | 1.206 |
| custom, dof 6, weights none | 99.8831 | 3.163 mm | 2.783 | 1.183 |

Agreement is 0.0009 score / 0.013 mm over all 40, and on a single scenario the
two solvers land 0.07 mm apart. The solver is correct; every row below is
compared against the **custom dof-6 row**, not the open3d one.

**Results.** Same config as H8/H9 (`--k 5 --lambda 0 --crop-radius-m 25
--match-dist-m 0.1 --normal-max-nn 100`).

| variant | score | SR@fine | mean e_t | median e_t | \|dx\| | \|dy\| | ratio |
| --- | --- | --- | --- | --- | --- | --- | --- |
| custom, dof 6, none (reference) | 99.8831 | 1.000 | 3.163 mm | 3.262 mm | 2.783 | 1.183 | 2.35 |
| **Test 0** — dof 3 (x, y, yaw; z = 1, no tilt) | 99.8824 | 1.000 | 3.183 mm | 3.240 mm | 2.753 | 1.236 | 2.23 |
| **Test 1** — normal-space (rarity) weighting | 99.7965 | 1.000 | 4.848 mm | 4.302 mm | 3.094 | 2.883 | 1.07 |
| **Test 3** — band weighting `[1,2,2,1,1]` | 99.8753 | 1.000 | 3.367 mm | 3.491 mm | 2.951 | 1.265 | 2.33 |
| Test 0 + Test 1 combined | 99.7995 | 1.000 | 4.568 mm | 4.029 mm | 2.831 | 2.824 | 1.00 |

**All three fail. None drops a scenario out of S-fine, so the cost is only the
mean, but none of them helps either.**

**Test 0 (3-DoF) is a clean null: -0.0007, inside run-to-run noise.** H8 measured
ICP converging to z off by 2.05 mm and tilt 0.0048 deg, and the obvious reading
was that it wastes solution on unobserved DoF. It does not. The honest caveat
stated before the test — that a floating z may be *absorbing* a genuine map/scan
z mismatch and thereby protecting x and y — is the reading the data supports:
clamping z moved the error into the plane (|dy| 1.183 -> 1.236) almost exactly as
much as it removed from it (|dx| 2.783 -> 2.753). The out-of-plane drift is a
symptom, not a cause.

**Test 1 (normal-space) is the most informative failure, because it moved the
anisotropy ratio the most and made the score worse.** Ratio 2.35 -> 1.07, which
looks like the degeneracy being fixed — but it was achieved by making the
cross-aisle error **worse** (|dy| 1.183 -> 2.883), not the along-aisle error
better (|dx| 2.783 -> 3.094, also worse). This is exactly the failure the H8
caveat was written to catch. Rarity weighting hands influence to the sparsest
normal directions, and in this map those are sparse because they are **poorly
sampled**, not because they are informative: a rack end-cap seen at grazing
incidence has few points *and* noisy normals. Upweighting them amplifies their
noise into the well-constrained direction too.

**Test 3 (band weighting) is a smaller version of the same mistake** (-0.0078).
The bands that the FFT search finds discriminative (the mid-height rack rows) are
not the ones that constrain ICP's geometry, and forcing ICP's cost to agree with
the search's ranking weights simply degrades the fit. The two stages want
different things from the same points, which is worth stating plainly: the search
needs *distinctive* structure, refinement needs *well-conditioned* structure.

**Conclusion.** The aisle degeneracy is real (H8) but it is **not** something
correspondence weighting can fix, because there is no subset of the existing
points that carries better along-aisle information — the information is simply
not in the scan. Weighting can only redistribute what is there, and every
redistribution tried made the total worse.

## H11 (Test 4) — Symmetric ICP, kernel/objective combinations, and the accuracy floor

**Symmetric ICP** (Rusinkiewicz 2019) replaces point-to-plane's `(p-q)·n_map`
with `(p-q)·(n_scan + n_map)`, removing the source/target asymmetry. That
asymmetry is a *systematic bias*, which is what the residual actually looks
like — so this was the best-motivated remaining test, not the leftover one.
Added to `refine_pose_custom` as `--icp-objective symmetric` (scan normals
estimated once in the sensor frame and rotated with the pose, sign-aligned to
the map normal).

**First implementation diverged, and the reason is worth recording.** It scored
**88.43 with SR@fine 0.725** — eleven scenarios lost. Two real bugs, both
specific to the symmetric formulation:

1. The solved rotation vector `a` is a **half-angle tangent**, not the angle:
   the residual rotates the source by `+a` and the target by `-a`, so the applied
   rotation must be `2·arctan(|a|)` about `a/|a|`.
2. The moment arm `p + q` must be taken about the **correspondence centroid**.
   Uncentred, it is roughly twice a world coordinate (~130 m here), making the
   rotation block of the normal equations vastly worse conditioned than the
   translation block.

With both fixed, symmetric ICP converges normally. The lesson is the one H4 also
taught: a negative result from a first implementation of a non-trivial objective
is a statement about the implementation until proven otherwise.

**Results.** All at `--k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1
--normal-max-nn 100`. The custom solver also gained `--icp-robust {none,gm,tukey}`
with IRLS weights matching open3d's `GMLoss`/`TukeyLoss` formulas exactly, so
kernels can be combined with the symmetric objective.

| variant | score | SR@fine | mean e_t | median e_t | \|dx\| | \|dy\| | ratio |
| --- | --- | --- | --- | --- | --- | --- | --- |
| open3d, GM 0.02 (**best overall**) | **99.8867** | 1.000 | **3.054 mm** | 3.119 mm | 2.659 | 1.185 | 2.24 |
| custom, symmetric + GM 0.2 | 99.8856 | 1.000 | 3.078 mm | 3.329 mm | 2.817 | 1.001 | 2.81 |
| custom, p2plane + GM 0.02 | 99.8854 | 1.000 | 3.103 mm | 3.169 mm | 2.725 | 1.174 | 2.32 |
| custom, symmetric (no kernel) | 99.8847 | 1.000 | 3.106 mm | 3.337 mm | 2.845 | 1.006 | 2.83 |
| custom, p2plane (reference) | 99.8831 | 1.000 | 3.163 mm | 3.262 mm | 2.783 | 1.183 | 2.35 |
| custom, symmetric + GM 0.02 | 99.7020 | 1.000 | 7.068 mm | 3.008 mm | 3.046 | 5.251 | 0.58 |
| custom, symmetric + GM 0.08 | 99.7171 | 1.000 | 6.683 mm | 3.281 mm | 3.014 | 4.713 | 0.64 |

Symmetric ICP is a genuine **+0.0016** over the same solver's point-to-plane, and
it is the only variant that moves the cross-aisle error: **|dy| 1.183 -> 1.006**,
the best cross-aisle figure measured anywhere. But |dx| gets slightly *worse*, so
the net is small and it still loses to the plain GM kernel.

The kernel scale does not transfer between objectives: symmetric residuals carry
`|n_scan + n_map| ≈ 2`, so `r²` is ~4x larger and GM 0.02 behaves like GM 0.005
did on point-to-plane (compare the 99.70 rows with H9's `gm 0.005` = 99.7189).
Rescaling by 4 to GM 0.2 recovers the sensible result — a reminder that a
robust scale is only meaningful relative to the residual's units.

**Two independent checks that the custom solver is trustworthy**, both passing:
`--icp-solver custom --icp-objective p2plane --icp-robust none` reproduces
`out/rk/custom6.txt` byte-identically across all three rounds of edits, and
custom p2plane + GM 0.02 lands within 0.0013 score of open3d's GM 0.02.

## The accuracy floor — why refinement alone cannot reach 99.9

*(Superseded as a conclusion about the score by H12, which clears 99.9 without
touching refinement. Everything measured below still stands as a statement about
what refinement can do.)*

Ten independent refinement variants were measured (open3d and custom solvers,
four kernels, three weightings, two objectives, 6 and 3 DoF). Across all 40
scenarios:

| | mean e_t |
| --- | --- |
| best single variant (GM 0.02) | 3.054 mm |
| worst single variant | 3.183 mm |
| **oracle: best variant per scenario, chosen with ground truth** | **2.800 mm** |
| required for 99.9 | **<= 2.53 mm** |

**Even a perfect oracle that picks the best of all ten variants for each
scenario individually falls short of 99.9** (2.800 mm, worth about 99.896). The
minimum pairwise correlation of the per-scenario error across variants is
**0.833**, and the mean spread between best and worst variant on a scenario is
only **0.602 mm**: every variant is finding essentially the same minimum, and
what separates them is far smaller than what separates that minimum from ground
truth. Ensembling confirms it — averaging the best variants gives 3.069 mm,
*worse* than the best single, because the errors are shared bias rather than
independent noise.

**Conclusion, stated plainly as the plan required.** The remaining ~3 mm is not
an ICP problem. It is the offset between where the scan's geometry actually sits
and where ground truth says the sensor was — map discretisation, the map's own
construction accuracy, and the scan's ~2 cm range noise. No change to the
refinement objective, its weighting, its DoF, or its robustness can remove it,
because every such change converges to within 0.6 mm of the same answer.

**Final result of the series: 99.8867** (`out/rk/gm_0.02.txt`), up from 99.8537
at the start of H8 and 97.74 for the shipped baseline. SR@fine 1.000 throughout;
no variant tested ever dropped a scenario out of S-fine.

**Where the remaining score could come from, if anywhere:** not refinement.
Either the ground truth itself carries a systematic offset that could be
estimated and applied (a ~2.7 mm along-aisle bias is present in 34/40 scenarios
— worth measuring as a single global correction, though fitting a constant to
dev risks not transferring), or the eval set contains aliasing that dev does not,
in which case the blend's `lambda` and the K=5 hedging matter far more than the
last 0.013 of accuracy.

## H12 — Constant map-frame offset: 99.8867 -> 99.9381 (target cleared)

**Where it came from.** H11 concluded the ~3 mm residual is a *shared bias*, not
noise: ten refinement variants agreed to within 0.6 mm and ensembling made things
worse. That conclusion has a direct consequence nobody had checked — if the error
is a bias, it should have a **direction**. It does.

**The measurement.** Signed translation error of the best submission over all 40
dev scenarios:

| frame | mean dx | mean dy | std dx | sign consistency |
| --- | --- | --- | --- | --- |
| **world** | **+2.659 mm** | -0.418 mm | 0.938 mm | **40/40 positive in x**, 0.05 in y |
| body (rotated by GT yaw) | -0.469 mm | +0.493 mm | 2.313 mm | 0.10 / 0.25 |

Every single scenario is offset the same way in **world x**, the smallest being
+0.52 mm, and the same offset appears in every refinement variant measured:

| variant | mean dx | median dx | min dx |
| --- | --- | --- | --- |
| open3d GM 0.02 | 2.659 mm | 2.594 mm | 0.517 mm |
| open3d, no kernel | 2.783 mm | 2.716 mm | 0.572 mm |
| custom p2plane | 2.783 mm | 2.725 mm | 0.580 mm |
| custom symmetric | 2.845 mm | 2.856 mm | 0.879 mm |
| custom 3-DoF | 2.753 mm | 2.705 mm | 0.632 mm |
| Tukey 0.2 | 2.738 mm | 2.605 mm | 0.527 mm |

**The bias is in the world frame, not the body frame.** That distinction is what
identifies it: a sensor mounting/extrinsic error would be constant in the *body*
frame and would therefore rotate with yaw, and the dev yaws vary widely. A
world-frame constant means **the prior map's frame is offset from the ground-truth
frame by ~2.7 mm along x**. ICP is not failing; it is faithfully converging to a
map that sits 2.7 mm from where ground truth says it should.

Ruled out: map coordinate quantisation. The map is float32-stored with ~1.5e-5 m
spacing at these coordinates and is on no grid coarser than that, so 2.7 mm is
not a rounding artefact.

**The correction.** `--bias-x-m` / `--bias-y-m`, subtracted at the output step
only — after search, refinement and candidate ranking — so nothing upstream can
see it. Default 0.0; the default path is byte-identical to `out/rk/gm_0.02.txt`
(guard passed).

| | score | SR@fine | mean e_t | median e_t | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- |
| GM 0.02 | 99.8867 | 1.000 | 3.054 mm | 3.119 mm | 2.659 | 1.185 |
| **GM 0.02 + `--bias-x-m 0.002659`** | **99.9381** | 1.000 | **1.585 mm** | 1.450 mm | 0.779 | 1.185 |

**+0.0514 — nearly four times the entire gap to the 99.9 target**, from one
constant. The worst scenario is now 3.9 mm, and the along-aisle component drops
from dominant (34/40) to minority (16/40).

**Is this overfitting to dev?** It is one parameter estimated from 40 samples, so
the question is answerable rather than rhetorical:

- **Leave-one-out**: estimate the offset on 39 scenarios, apply to the held-out
  one, repeat. LOO mean e_t **1.599 mm** against in-sample **1.585 mm**. A 0.9%
  gap — the fit is not consuming the data.
- **Sign consistency 40/40** with min +0.52 mm: no subset drives it.
- **Stable across every refinement variant** (2.66-2.85 mm), so it is not an
  artefact of one solver's convergence.
- A two-parameter fit (x and y, geometric median) gives 1.571 mm in-sample but
  **1.629 mm LOO** — *worse* than the one-parameter fit. The y component is
  noise, and fitting it is where overfitting starts. **Only x is corrected.**

**Honest statement of the risk.** The correction transfers to the eval set if and
only if the offset is a property of the map and the ground-truth convention,
which are shared, rather than of the dev scenarios, which are not. The evidence
says the former — it is world-frame, variant-independent, and present in every
scenario — but it cannot be proven without eval ground truth. The downside is
bounded and symmetric: if the eval set has no such offset, applying 2.66 mm to
unbiased poses costs roughly what it gains here, about -0.05 score. It cannot
cause an S-fine dropout, because the S-fine threshold is 0.5 m and the largest
error in play is 3.9 mm — 128x smaller. **Worth taking.**

**Final result: 99.9381, SR@fine 1.000, mean e_t 1.585 mm** (`out/rk/gm02_bias.txt`).

```bash
.venv/bin/python tools/gloc_pipeline.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/sub_best.txt \
    --workers 8 --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 100 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002659
```

**What H11's "accuracy floor" actually bounded.** It bounded what *refinement*
can do — and that bound holds: no objective, weighting, DoF or robustness change
moved the answer more than 0.6 mm, and the oracle over all ten stopped at
2.800 mm. The floor was beaten by leaving refinement alone and correcting the
frame it converges into. The methodological point is worth keeping: a residual
that is identical across ten different estimators is not an estimator problem.

## H13 — Camera: item catalog, vision-only benchmark, map-crop heuristic (2026-09-12)

**Idea (team's).** A few world-fixed, saturated objects are visible in the dev
frames — two blue boxes and a large yellow "bed" — that lidar geometry cannot
tell apart from any other box. Detect them in `camera.png`, look up where they
are, and crop the map to the region they imply *before* the FFT search, to cut
compute; and, separately, ask whether vision can improve e_t / e_r at all.

**Framing facts, measured first.**
- Track A scores no runtime term (`docs/CHALLENGE.md`), so compute has no score
  value; the deliverable is a defensible camera component for the write-up.
- Cropping the map cannot give a large FFT speedup because the padded FFT size
  is `map + query` and the query window (314×314 cells) dominates: measured
  rfft2/irfft2 × 600 pairs = 3.26 s full map, 2.16 s at 50 %, 1.17 s at 25 %,
  0.99 s at 10 %, asymptote 0.41 s. Zeroing cells without shrinking the array
  gives 0×.
- Vision for refinement is a non-starter: residual is 3.9 mm / 0.006°; the
  best camera localizers (HLoc / ACE / DSAC* / CMRNet) sit at 5–30 cm / 0.2–1°.
- Pretrained ImageNet CNNs are texture-biased and their CAM heatmaps are
  unreliable on flat-shaded renders; VGG16/19 ONNX (528–574 MB) exceed the
  200 MB cap anyway. The detector is HSV thresholds (no model file).

**Built.** `tools/item_vision.py` (detector, lidar→camera projection, pose
arc), `tools/item_catalog.py` (dev catalog with GT), `tools/vision_loc.py`
(vision-only localizer + benchmark), `tools/gloc_vision_crop.py` (crop
heuristic as a harness around the *unmodified* `gloc_pipeline.py`).

**Catalog.** Three items in 40 frames: `blue_00` at (69.1, 56.4) seen from
000030 at 6.8 m; `blue_01` at (7.7, 91.7) and `yellow_big_02` at (12.3, 91.4)
both seen from 000036 (5.3 m and 0.9 m). Reprojection error 0 px. **Every item
is seen from exactly one frame**, so leave-one-out coverage is 0/40 by
construction; in-sample coverage is 2/40. The other 38 frames contain nothing
but racks, cardboard, yellow ceiling stripes and lamps (three are blank wall).

**Vision-only benchmark** (photo → arc of M=72 poses per (detection, item) pair
→ pipeline ICP → best fitness; scored by `eval/score.py`, uncovered scenarios
count L = 1):

| variant | coverage | SR@fine among covered | score |
| --- | --- | --- | --- |
| items, in-sample, lidar range | 2/40 | 2/2 (e_t 4 mm, 10 mm) | 4.99 |
| items, in-sample, photo-only range (blob height) | 2/40 | 2/2 (same poses) | 4.99 |
| items, leave-one-out | 2/40 | **0/2** — each blue box is matched to the *other* blue box | 0.57 |
| MobileNetV2 ONNX embedding, LOO nearest dev frame → ICP | 40/40 | 2/40 (only the 000015/000016 pair, 0.5 m apart) | 9.54 |

The geometry works (both same-colour boxes are offered, ICP fitness picks the
right one, 0.515–0.573 vs the wrong one's 0.20), and the photo-only range is as
good as the lidar range. But it works only in-sample: with the true item
unknown, a detection of a blue box is *evidence for the wrong box*. The CNN
retrieval row is the answer to "should we use a pretrained ANN?": nearest dev
frames are a median 8.7 m apart (2/40 within 2 m), outside ICP's basin, so
frame retrieval cannot localize here regardless of the backbone.

**Map-crop heuristic** (`gloc_vision_crop.py`, 8 workers, K=5, λ=0):

| run | search paths | score | note |
| --- | --- | --- | --- |
| `--no-vision-crop` | 40 full | 99.854 | **byte-identical** to `gloc_pipeline.py` (`diff` empty) |
| crop, in-sample | 38 full, 2 crop (30–32 % of map) | 99.854 | poses differ from the pipeline at the µm level; 000030 6.0 → 5.2 s, 000036 4.5 → 4.2 s |
| crop, LOO, fallback fitness 0.2 | 1 crop, 1 fallback | **98.11** | 000036 cropped to the wrong box's region; the wrong pose's fitness 0.202 cleared the 0.2 gate — the hard-crop failure, on dev |
| crop, LOO, fallback fitness 0.35 | 2 fallback | 99.854 | identical to the pipeline; dev correct-answer fitness is 0.409–0.716, so 0.35 sits in the gap |

**Verdict.** The camera component is honest but nearly empty: it fires on 2/40
frames, saves ~15 % wall time on those two (the per-scenario cost is ICP and
worker contention, not the FFT), cannot be validated out-of-sample with this
catalog, and its one failure mode is silent on eval. Kept as a harness only;
**not merged into `gloc_pipeline.py`**. It becomes worth revisiting only if the
eval set turns out to see the same items from several viewpoints, which the
dev set cannot tell us.

## H14 — Porting `docs/slight_refinement.md`: the win was not where its author thought

**What that doc claims.** A parallel effort, same challenge, editing `baselines/`
directly: **99.908287**, mean e_t **2.410 mm**, SR@fine 1.000, from six changes
against the stock baseline. Three we already had (fast FFT, floor rasterisation,
ICP crop 25 m); three were untested here:

1. **GICP** (`registration_generalized_icp`, KNN(20) covariances) instead of
   point-to-plane
2. **voxel-downsample the scan at 0.12 m for ICP only**
3. band weights **`[1,1,2,2,1]`** (ours is `[1,2,2,1,1]` — a different pair)

Their 2.410 mm against our 3.054 mm *before* the H12 bias correction is what
made this worth porting: their refinement was genuinely better than ours.

**Built.** `tools/gloc_pipeline_v2.py` — a copy of `gloc_pipeline.py` with three
new flags (`--icp-solver gicp`, `--icp-voxel-m`, `--band-weights` accepting a
comma vector). The validated pipeline is deliberately left untouched. Guard: with
all three at defaults, v2 reproduces `out/rk/gm_0.02.txt` **byte-identically**.

### Ablations, each on our tuned config (99.8867, no bias correction)

| variant | score | SR@fine | mean e_t | median e_t | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- |
| ours, unchanged | 99.8867 | 1.000 | 3.054 mm | 3.119 mm | 2.659 | 1.185 |
| **+ voxel 0.12 m** | **99.9044** | 1.000 | **2.570 mm** | 2.564 mm | 2.008 | 1.318 |
| + band weights `1,1,2,2,1` | 99.8869 | 1.000 | 3.048 mm | 3.119 mm | 2.653 | 1.184 |
| + GICP (match 0.1) | 99.6555 | 1.000 | 9.649 mm | 3.005 mm | 9.516 | 0.676 |
| + GICP (match 0.3) | 99.8518 | 1.000 | 3.803 mm | 2.823 mm | 2.731 | 1.781 |
| + GICP + voxel (match 0.3) | 99.8854 | 1.000 | 2.942 mm | 2.363 mm | 2.041 | 1.408 |
| their full config, K=1 | 99.8862 | 1.000 | 2.927 mm | 2.448 mm | 2.032 | 1.400 |

**Their gain is the voxel downsample, not GICP.** GICP on its own is the worst
variant measured in the entire series; even at its better match distance it loses
0.035. Voxel 0.12 m alone delivers more than their whole six-change stack does.
The band weights are a wash (+0.0002), so their choice and ours are
interchangeable on this map — which also means neither is load-bearing, contrary
to the caveat in their doc.

**Their headline number did not reproduce**: their exact configuration scores
**99.8862 / 2.927 mm** here, not 99.9083 / 2.410 mm. Our port is faithful in
structure (every documented change present, guard clean) so the residual gap is
some detail their write-up omits. Not chased further — the ablation already
answers which change matters, and the answer does not depend on the last 0.02.

**Voxel size is a broad optimum**, not a knife edge (their doc calls 0.12
dev-tuned; it is barely tuned at all):

| voxel | 0.06 | 0.09 | **0.12** | 0.15 | 0.20 | 0.30 |
| --- | --- | --- | --- | --- | --- | --- |
| score | 99.8881 | 99.8932 | **99.9044** | 99.8993 | 99.8988 | 99.9019 |
| mean e_t (mm) | 3.023 | 2.881 | **2.570** | 2.717 | 2.693 | 2.591 |

### The catch: most of the voxel gain is bias absorption, and it reverses

Applying H12's constant map-frame correction to each variant changes the ranking
completely, because **downsampling eats part of the very offset H12 removes**:

| config | raw e_t | fitted x-bias | e_t after correction (LOO) |
| --- | --- | --- | --- |
| ours (GM 0.02, max_nn 100) | 3.054 mm | 2.659 mm | **1.599 mm** |
| + voxel 0.12 | 2.570 mm | 2.008 mm | 1.736 mm |
| + voxel 0.30 | 2.591 mm | 1.796 mm | 2.015 mm |
| their full config | 2.927 mm | 1.681 mm | 2.331 mm |

Voxelising moves scan points onto a coarse lattice, which partly cancels a
systematic offset — the same way a coarse quantiser can flatter a biased
estimate. Once the offset is removed properly, **every voxel variant is worse
than not voxelising at all**, and the bigger the voxel the worse it gets. Their
2.410 mm and our 3.054 mm were never comparable: theirs already had ~1.7 mm of
the offset absorbed, ours had 2.66 mm of it exposed.

**This is the useful lesson from the whole exercise**: with an uncorrected
systematic bias in play, any change that shrinks the estimate toward the bias
looks like an accuracy win. Correct the bias first, then rank.

### What the exercise did produce: re-tuning under the corrected regime

Ranking every variant ever built by **bias-corrected, leave-one-out** error
surfaced something the uncorrected ranking hid — `max_nn` is *not* flat after
correction, and small is better. Re-running the normal sweep with the GM kernel:

| max_nn | 100 | 15 | **10** |
| --- | --- | --- | --- |
| raw e_t | 3.054 mm | 3.212 mm | 3.243 mm |
| fitted x-bias | 2.659 mm | 2.915 mm | 2.998 mm |
| corrected e_t (LOO) | 1.599 mm | 1.534 mm | **1.394 mm** |

Tighter normal neighbourhoods give a *larger* raw error but a *more consistent*
one, and consistency is what survives a constant correction. (`max_nn 5` breaks
down entirely, 9.4 mm raw, so 10 is a real optimum and not a monotone trend.)

**Selection validated out of sample.** Choosing a configuration by dev score
across ~20 variants is exactly where overfitting starts, so this was checked with
a paired 20/20 split-half over 600 random splits — bias fitted on one half,
error measured on the other:

| config | held-out e_t | sd |
| --- | --- | --- |
| **max_nn 10 + GM 0.02** | **1.400 mm** | 0.107 |
| max_nn 10, no kernel | 1.451 mm | 0.112 |
| symmetric + GM 0.2 | 1.509 mm | 0.108 |
| GM 0.02, max_nn 100 (previous best) | 1.603 mm | 0.142 |
| + voxel 0.12 | 1.748 mm | 0.164 |

Paired on identical splits, `max_nn 10 + GM 0.02` beats the previous best by
**0.202 mm and wins 593/600 splits**. That is a real effect, not a dev artefact.
A naive "pick the best config per split" experiment that included the broken
`max_nn 5` scored 3.839 mm held-out — worse than never selecting at all — which
is the honest reminder of what selection costs when the candidate set contains a
high-variance option.

### Addendum — the `max_nn 10` x voxel interaction (the hole in the sweep)

The voxel sweep above ran at `max_nn` 30 and 100, *before* `max_nn 10` was found,
so the two were never combined. Closing that cell, all at
`--k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 --robust-kernel gm
--kernel-scale 0.02 --bias-x-m 0`, with the bias fitted afterwards per config:

| config | raw score | raw e_t | fitted bias | corrected e_t (LOO) | std of dx |
| --- | --- | --- | --- | --- | --- |
| `max_nn 10`, no voxel (champion) | 99.8812 | 3.243 mm | 2.998 mm | 1.394 mm | 0.942 |
| `max_nn 10` + voxel 0.03 | 99.8848 | 3.142 mm | 2.887 mm | 1.363 mm | 0.885 |
| `max_nn 10` + voxel 0.045 | 99.8860 | 3.105 mm | 2.837 mm | 1.331 mm | 0.818 |
| **`max_nn 10` + voxel 0.06** | 99.8904 | 2.985 mm | 2.687 mm | **1.316 mm** | 0.787 |
| `max_nn 10` + voxel 0.075 | 99.8945 | 2.869 mm | 2.568 mm | 1.330 mm | 0.846 |
| `max_nn 10` + voxel 0.09 | 99.8836 | 3.186 mm | 2.314 mm | 1.709 mm | 2.423 |
| `max_nn 10` + voxel 0.12 | 99.6697 | 9.287 mm | −4.255 mm | 13.493 mm | 41.798 |
| `max_nn 15` + voxel 0.12 | 99.6784 | 9.050 mm | −4.262 mm | 13.187 mm | 40.698 |
| `max_nn 100` + voxel 0.12 | 99.9044 | 2.570 mm | 2.008 mm | 1.736 mm | 0.992 |

**They do interact, in both directions.**

*Below 0.075 the combination helps slightly.* Four voxel sizes (0.03–0.075) all
beat the no-voxel champion on corrected error, 1.316–1.363 mm against 1.394 mm,
and all of them shrink the spread of `dx` (0.79–0.89 vs 0.94). A plateau of four
is more convincing than a single point would be: a fine voxel regularises point
density without absorbing enough of the map offset to spoil the correction.

*At and above 0.09 with tight normals it becomes unstable.* The `max_nn 10` +
voxel 0.12 disaster is **one scenario**, `000031`, at **−265 mm** — still inside
S-fine (0.5 m) so SR stays 40/40, but enough to drag the mean to 9.3 mm and flip
the fitted bias negative. Coarse voxels plus a 10-neighbour normal estimate leave
too little local structure to pin the along-aisle direction on that scenario. At
`max_nn 100` the same voxel size is fine, which is the interaction: the voxel
size and the normal neighbourhood are both controlling how much local support
each correspondence has, and thinning both at once crosses a stability threshold.

**Not adopted, on the pre-registered rule.** The decision test set before the run
was a paired 20/20 split-half over 600 splits, needing >550 wins (the last config
change won 593/600). Voxel 0.06 wins **488/600**, held-out 1.321 mm vs 1.400 mm.
The gain is real but small — about **+0.003 score** — and 488/600 is not a
margin worth taking a stability cliff two voxel steps away for. The champion
stands at `max_nn 10`, no voxel.

Confirmed end to end: `max_nn 10 + voxel 0.06 + --bias-x-m 0.002687` scores
**99.9492 / mean e_t 1.304 mm** (`out/v2/final_vx006.txt`) against the champion's
99.9465 / 1.379 mm — **+0.0027**, matching the predicted size. Kept on the shelf,
not adopted, because 488/600 does not clear the bar we set before looking.

Recorded so nobody re-runs this cell: the interaction exists, it is worth roughly
0.003, and it sits next to a configuration that puts a scenario 26 cm out.

### Final result

| | score | SR@fine | mean e_t | median e_t | mean e_r | worst |
| --- | --- | --- | --- | --- | --- | --- |
| previous best (H12) | 99.9381 | 1.000 | 1.585 mm | 1.450 mm | 0.00429 deg | 3.904 mm |
| **new best** | **99.9465** | 1.000 | **1.379 mm** | 1.215 mm | 0.00352 deg | 3.131 mm |

```bash
.venv/bin/python tools/gloc_pipeline_v2.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/v2/final_v2.txt \
    --workers 8 --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002998
```

Note that this command uses **none of v2's new flags** — verified by running the
identical command through `tools/gloc_pipeline.py`, which produces a
byte-identical file. v2 exists to test their three ideas; the winner came out of
re-tuning provoked by that test, not out of the ideas themselves.

## H15 — Benchmark series: ICP crop radius (5 to 50 m), both reference arms

**Setup.** New standing workflow: sweep one parameter across two fixed arms and
report one table. Harness is `tools/bench_param.py` (analysis-only, resumable,
reuses `tools/icp_metrics.py:measure` so the metrics cannot drift between
sweeps).

| arm | flags | reference |
| --- | --- | --- |
| baseline (`bl_bbs` numerics) | `--k 1 --lambda 0 --band-weights legacy --match-dist-m 0.3 --normal-max-nn 30` | 97.7411 at crop 5 |
| blend (H5) | `--k 5 --nms-radius-m 2.5 --lambda 1.37`, otherwise as above | 99.4922 at crop 5 |

Both run through `tools/gloc_pipeline.py`, not `baselines/bl_bbs/run.py`, because
the baseline's crop radius is a module constant and `baselines/` is never
modified. **Guard passed**: the baseline arm at crop 5 is byte-identical to
`out/sub_bbs.txt`, and both arms hit their anchor score exactly. `--fast-fft` and
`--floor-index` are on (byte-identical to legacy), so sec/scenario sits ~3.4 s
below stock-baseline timing — a constant offset across every row.

**baseline arm**

| crop | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r |
| --- | --- | --- | --- | --- | --- | --- |
| 5 | 97.7411 | 39/40 | 1.12 | 2765.434 mm | 4.449 mm | 0.10273 |
| 8 | 98.0231 | 39/40 | 1.16 | 2759.679 mm | 4.511 mm | 0.03004 |
| 10 | 98.0558 | 39/40 | 1.19 | 2759.161 mm | 4.161 mm | 0.02004 |
| 12 | 98.0593 | 39/40 | 1.21 | 2759.273 mm | 4.469 mm | 0.01491 |
| 15 | 98.0745 | 39/40 | 1.23 | 2758.851 mm | 4.103 mm | 0.01177 |
| 20 | 98.0873 | 39/40 | 1.36 | 2759.172 mm | 3.921 mm | 0.00930 |
| 25 | 98.0967 | 39/40 | 1.51 | 2759.008 mm | 3.775 mm | 0.00792 |
| 30 | 98.0997 | 39/40 | 1.73 | 2758.943 mm | 3.759 mm | 0.00727 |
| **50** | **98.1078** | 39/40 | 2.73 | 2758.788 mm | 3.579 mm | 0.00541 |

**blend arm (lambda = 1.37)**

| crop | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r |
| --- | --- | --- | --- | --- | --- | --- |
| 5 | 99.4922 | 40/40 | 1.41 | 10.187 mm | 4.331 mm | 0.10080 |
| 8 | 99.7727 | 40/40 | 1.52 | 5.236 mm | 4.480 mm | 0.02938 |
| 10 | 99.8052 | 40/40 | 1.64 | 4.715 mm | 4.060 mm | 0.01986 |
| 12 | 99.8085 | 40/40 | 1.77 | 4.840 mm | 4.446 mm | 0.01474 |
| 15 | 99.8240 | 40/40 | 2.18 | 4.536 mm | 4.086 mm | 0.01152 |
| 20 | 99.8365 | 40/40 | 2.80 | 4.281 mm | 3.907 mm | 0.00910 |
| 25 | 99.8464 | 40/40 | 3.77 | 4.077 mm | 3.713 mm | 0.00729 |
| 30 | 99.8495 | 40/40 | 4.71 | 4.020 mm | 3.690 mm | 0.00656 |
| **50** | **99.8574** | 40/40 | 9.54 | 3.862 mm | 3.476 mm | 0.00496 |

### Reading

**Monotone and saturating, with no optimum inside the tested range.** Unlike
match distance (H8, a sharp peak with a cliff), crop radius has no interior
best — bigger is always better, with sharply diminishing returns. On the blend
arm, 5 -> 50 is worth 0.3652 total, but **crop 25 already captures 97% of it**
(0.3542) at 2.7x the time instead of 6.8x. The marginal rate collapses by three
orders of magnitude across the sweep: +2.55 score per extra second going 5 -> 8,
+0.0016 per second going 30 -> 50.

**Read the baseline arm's median, not its mean.** Its mean e_t is stuck at
~2759 mm at every radius because of the single 110 m alias, which no amount of
refinement can fix — that is the whole point of the blend arm existing. The
median column is the one carrying information, and it tracks the blend arm's mean
closely (3.58 vs 3.86 mm at crop 50).

**The two arms improve by the same amount at every step**, to four decimals:
+0.2820 vs +0.2805 at 5 -> 8, +0.0094 vs +0.0099 at 20 -> 25. Crop radius acts
purely on refinement quality and does not interact with candidate selection at
all — the blend's advantage is a constant ~1.75 offset (exactly one recovered
alias) that neither shrinks nor grows with the crop.

**Almost all of the early gain is rotational.** mean e_r falls 0.1027 -> 0.0300
between crop 5 and 8, a 3.4x cut, while median e_t actually gets slightly *worse*
(4.449 -> 4.511 mm). At 0.3 score per 0.1 deg / 0.0150 weight, that rotation
collapse is essentially the entire +0.28. A 5 m crop is smaller than the rack
pitch, so the local patch is nearly a straight corridor with no structure to fix
heading against; 8 m reaches the first cross-aisle feature.

**Runtime grows far slower than the r^2 point count.** Normalising the blend
arm's time by (r/5)^2 gives a ratio falling from 0.42 at r=8 to 0.068 at r=50, so
cost scales closer to r^0.8 than r^2. Fixed per-candidate overhead (KD-tree
build, normal estimation setup) dominates at small radii, which is why the first
few steps up are nearly free.

**Nothing drops out of S-fine anywhere**, on either arm, at any radius. The
baseline's 39/40 is the same alias throughout, and `MIN_CROP_POINTS = 100` never
triggers even at crop 5.

### Why the production config uses 25, not 50

The +0.011 that 50 buys over 25 is real but costs 2.5x the runtime, and the
project's tuned configuration pairs the crop with match distance 0.1 and
`max_nn 10`, where the marginal value of extra map is smaller still. Runtime is a
reported KPI. 25 m remains the right operating point; 50 m is the answer to
"where does this saturate", which is what this sweep was for.

### Match distance (H15b): the blend arm breaks the H8 cliff — but dies at 0.5

Same protocol as the crop sweep (`tools/bench_param.py --param match-dist-m
--guard-value 0.3`; numbers in `out/bench/match-dist-m/`). Shipped default is
0.3 m (**◄**); production uses 0.1 m.

**baseline arm**

| match-dist-m | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.08 | 97.6370 | 39/40 | 0.75 | 2777.374 mm | 3.720 mm | 0.01560 | 2775.323 | 6.379 |
| 0.10 | 97.8295 | 39/40 | 0.74 | 2768.517 mm | 3.890 mm | 0.08180 | 2764.667 | 5.785 |
| 0.12 | 97.8301 | 39/40 | 0.74 | 2768.042 mm | 4.221 mm | 0.08015 | 2764.130 | 5.819 |
| 0.15 | **97.8351** | 39/40 | 0.74 | 2767.001 mm | 4.257 mm | 0.07514 | 2763.061 | 5.831 |
| 0.30 **◄** | 97.7411 | 39/40 | 0.75 | 2765.434 mm | 4.449 mm | 0.10273 | 2760.526 | 7.130 |
| 0.50 | 97.4954 | 39/40 | 0.75 | 2781.823 mm | 6.394 mm | 0.17164 | 2776.855 | 8.382 |
| 1.0 | 96.2088 | 39/40 | 0.74 | 2809.441 mm | 20.573 mm | 0.39877 | 2799.223 | 17.523 |

**blend arm (λ = 1.37)**

| match-dist-m | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.08 | 99.3865 | 40/40 | 1.04 | 16.877 mm | 3.507 mm | 0.01520 | 14.820 | 6.396 |
| 0.10 | 99.5790 | 40/40 | 1.00 | 8.538 mm | 3.763 mm | 0.08147 | 4.677 | 5.806 |
| 0.12 | 99.5800 | 40/40 | 0.99 | 8.593 mm | 4.096 mm | 0.07951 | 4.667 | 5.842 |
| 0.15 | **99.5853** | 40/40 | 1.03 | 8.668 mm | 4.051 mm | 0.07418 | 4.711 | 5.845 |
| 0.30 **◄** | 99.4922 | 40/40 | 0.98 | 10.187 mm | 4.331 mm | 0.10080 | 5.244 | 7.104 |
| 0.50 | 97.4860 | **39/40** | 1.03 | 1195.026 mm | 6.328 mm | 0.18026 | 1190.157 | 8.129 |
| 1.0 | 96.2088 | 39/40 | 1.02 | 2809.441 mm | 20.573 mm | 0.39877 | 2799.223 | 17.523 |

**Reading.** The baseline arm has a broad plateau peaked at 0.15 (+0.09 over the
0.3 default), then a slow fall to 0.5 and a collapse at 1.0 — a wide window lets
distant, mis-associated map points drag refinement. The blend arm is *peak and
tolerant on the low side*: unlike H8 at crop 25 (cliff below 0.1), at crop 5 the
blend holds at 0.08 (99.39) because a candidate that loses correspondence drops
in fitness and is out-voted — exactly the tolerance the H15 crop sweep's reading
predicted. But past 0.3 it is worse than the baseline arm at a time **the first
SR@fine loss of the entire blend arm appears**: 0.5 collapses to 97.49, 39/40.
At 1.0 both arms converge to the *identical* output (96.2088) — with a huge
window the blend's fitness term stops distinguishing candidates. Production's
0.1 sits in the +0.09-over-default plateau (99.58), the same value H9 chose on
different grounds.

### Shipped-baseline repeats (crop + match): harness cross-check

The two sweeps above run the *gloc_pipeline* arms. The same two parameters were
also swept through the **unmodified shipped** `baselines/bl_bbs/run.py` (legacy
FFT, 8 workers) via runtime monkey-patch overrides (`tools/run_baseline_crop.py`
/ `tools/run_baseline_match.py` + their patch modules; `baselines/` untouched).
Numbers in `out/bench/crop-shipped/` and `out/bench/match-shipped/`.

**Crop radius (shipped)**

| crop | score | SR@fine | sec/scene | mean e_t | median e_t |
| --- | --- | --- | --- | --- | --- |
| 5 **◄** | 97.7411 | 39/40 | 4.18 | 2765.434 mm | 4.449 mm |
| 8 | 98.0231 | 39/40 | 4.12 | 2759.679 mm | 4.511 mm |
| 10 | 98.0558 | 39/40 | 4.12 | 2759.161 mm | 4.161 mm |
| 12 | 98.0593 | 39/40 | 4.06 | 2759.273 mm | 4.469 mm |
| 15 | 98.0745 | 39/40 | 4.23 | 2758.851 mm | 4.103 mm |
| 20 | 98.0873 | 39/40 | 4.35 | 2759.172 mm | 3.921 mm |
| 25 | 98.0967 | 39/40 | 4.42 | 2759.008 mm | 3.775 mm |
| 30 | 98.0997 | 39/40 | 4.65 | 2758.943 mm | 3.759 mm |
| 50 | **98.1078** | 39/40 | 5.26 | 2758.788 mm | 3.579 mm |

**Match distance (shipped)**

| match | score | SR@fine | sec/scene | mean e_t | median e_t |
| --- | --- | --- | --- | --- | --- |
| 0.08 | 97.6370 | 39/40 | 3.76 | 2777.374 mm | 3.720 mm |
| 0.10 | 97.8295 | 39/40 | 3.81 | 2768.517 mm | 3.890 mm |
| 0.12 | 97.8301 | 39/40 | 3.91 | 2768.042 mm | 4.221 mm |
| 0.15 | **97.8351** | 39/40 | 4.09 | 2767.001 mm | 4.257 mm |
| 0.30 **◄** | 97.7411 | 39/40 | 4.12 | 2765.434 mm | 4.449 mm |
| 0.50 | 97.4954 | 39/40 | 4.23 | 2781.823 mm | 6.394 mm |
| 1.00 | 96.2088 | 39/40 | 4.35 | 2809.441 mm | 20.573 mm |

**Reading.** Guards passed: shipped defaults reproduce `out/sub_bbs.txt`
byte-identical (crop 5, match 0.3). Scores are identical to the *baseline arm* of
the gloc_pipeline sweeps at every value (e.g. crop 50 = 98.1078 both, match 0.15
= 97.8351 both) to 4 decimals — so the gloc_pipeline baseline arm is a faithful
transcription of the shipped numerics, and the shipped monkey-patch harness
sweeps the real artifact without touching it. (The sec/scene gap, ~4.1 vs ~0.75,
is the shipped legacy-FFT runtime vs the `<--fast-fft` transcription — constant
across rows, noted in the timing section.)

## H16 — Robustness under scan degradation (2026-09-15)

Phase 4 of the synthetic plan (`docs/SYNTHETIC_DATA.md`, 500-pose peak dump) is
**cancelled**. H16 supplies the robustness evidence Phase 4 was meant to produce,
on real data, with no generator fidelity gap (ICP 8.6x tighter, FFT +11.4%) to
defend. Full spec: [`H16_ROBUSTNESS_PLAN.md`](H16_ROBUSTNESS_PLAN.md).

**Approach.** Degrade the 40 real dev scans by removing returns over the exact
32x1800 beam grid (ring/azimuth masks, no resampling); ground truth is untouched
by construction. Seven modes: random dropout, sector occlusion, range clip,
ring-drop top/bottom/random, and compound. Each (mode, level) writes its own
scenario tree so a fresh localiser can be pointed at it.

**Pre-registered break rule (fixed before any curve exists).** A level holds
while `SR@fine == 1.000` **and** `score >= 99.5`; the breakpoint is the first
fine-regridded level failing either for at least 2 of 3 seeded reps. No
post-hoc softening once results land.

**Status.** Tools verified; sweeps running (first results below). Every sweep
below standardises on **seed 0** so all levels are reproducible, and dropout is
over the exact **beam grid**, not per-point sampling. Because each level draws its
cell set from the same seeded stream, levels are **nested** — verified
5 % ⊂ 10 % ⊂ 15 % ⊂ 20 % ⊂ 30 % ⊂ 50 % — so the removed set only grows with level
and a scenario lost early stays lost (monotone curves by construction).

- `tools/degrade_scan.py` — the generator. Level 0 is a byte-for-byte copy of the
  scenario dir, so clean anchors stay exact (verified). Round-trip verified per
  mode through the pipeline's own open3d loader. Plain-language parameter guide:
  [`DEGRADE_GUIDE.md`](DEGRADE_GUIDE.md).
- `tools/robustness_sweep.py` — method-agnostic orchestrator. `--methods` accepts
  presets (`shipped_bbs`, `bl_ga`, `bl_retrieval_gicp`, `gloc_v1`,
  `gloc_v1_production`, `gloc_v2`, `blend`) or arbitrary `name::cmd` templates, so
  any localiser version can be scored against a degraded set without edits. Runs
  degrade -> per-method subprocess -> `tools/icp_metrics.measure`; writes
  `out/robustness/<mode>/{table.md,results.csv}` + raw submissions. Level-0 guard
  checks each method against its clean anchor; `--dry-run` prints the command
  matrix; `--track-rank`, `--refit-bias`, `--recover-with-blend` optional.

### Sector occlusion — 50 % probe (one severe level)

A single contiguous 180° wedge removed (`--mode sector-occlusion --width-deg 180
--start-deg 0`) from all 40 scenarios, fixed start so the **same half** is cut
everywhere. Deterministic; ~50 % of points removed. All four methods scored
(`out/robustness/sector-occlusion/` and `-ga/`).

| method | clean score | clean SR@fine | score | SR@fine | mean e_t | median e_t | lost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `shipped_bbs` | 97.7411 | 0.975 | **86.4152** | 0.825 (33/40) | 13.51 m | 7.65 mm | 000012, 000018, 000029, 000034, 000036, 000037, 000039 |
| blend (H5) | 99.4922 | 1.000 | **84.6746** | 0.800 (32/40) | 11.91 m | 8.28 mm | + 000022 |
| `gloc_v2` (prod) | 99.9465 | 1.000 | **83.0099** | 0.800 (32/40) | 11.25 m | 3.99 mm | + 000020, 000022 |
| `bl_ga` | 27.9504 | 0.125 | **17.5927** | 0.025 (1/40) | 57.85 m | 55.96 m | everything but 000034 |

Shared misses: `000018, 000029, 000034, 000036, 000037, 000039`. `000022` is the
one scenario `shipped_bbs` recovers that **both** our methods lose (blend and v2);
`000020` additionally trips only `gloc_v2`.

**Reading.** (1) All four break the bar — expected at a 50 % cut. (2) Failures are
catastrophic **aliases, not drift**: mean e_t ~11–14 m while the median stays 4–8
mm; removing half the azimuth leaves two plausible halves. (3) **The ranking
difference is one scenario and should not be read as an inversion.** Six of the
misses are shared by all three; the spread between 33/40 and 32/40 is a single
alias, worth ~1.75, which is within what n=40 can resolve, and it is set by the
geometry (half the field gone) rather than by the method. On the scenarios each
method *does* get right, production's refinement still wins clearly — median e_t
3.99 mm against the baseline's 7.65 mm. The claim that the tuned machinery
"hurts" under occlusion is not supported by one scenario; what *is* supported is
that none of the tuning helps against a catastrophic alias, which is the point
of item (5). (4) `bl_ga`
collapses to 1/40 — it had no margin even clean (5/40). Reproducibility fix along
the way: the `bl_ga` preset appended `--workers`, which its `run.py` does not have
(also a 180° wedge-placement bug in `_azbin_centers_360` found and fixed during
verification, so `--start-deg 0` now removes azimuth `[0, 180)` as documented).
(5) **Production runs with `--lambda 0`, and this is the regime where that
matters.** On clean dev the blend is a no-op — every λ in [0, 10] is
byte-identical (H7) — so it was left at 0. Under degradation aliasing returns,
and in the ring-drop sweep below the `recovered` column shows the blend preset
getting **000006 and 000015** right at levels 12 and 16, exactly the two
production loses. That recovery came from the H5 preset (legacy bands, crop 5,
match 0.3), so it is not yet evidence about production + λ. The ablation that
settles it, queued under "Untested / next": production flags with
`--lambda 1.37` on ring-drop-12 and sector-180. If it recovers scenarios, the
production λ should move from 0 to 1.37 — it costs nothing on clean dev and is
the eval-set insurance this file has listed as untested since H7.

**Review notes (2026-09-15).** Two fixes to the tooling after the runs above:
`tools/degrade_scan.py` no longer copies `camera.png` into degraded scenarios
(the localiser never reads it; 360 copies had been committed), and random
dropout now takes the first *k* cells of one seeded permutation so nestedness
across levels is guaranteed rather than inherited from numpy's `choice`
internals. The second change draws **different cells for the same seed** than
the `random-dropout-scan` results below, so those rows are not byte-reproducible
by the current tool; their conclusion (nothing breaks to 50 %) does not depend on
which cells. Provenance JSON now records `cell_sampler`. The sweep tool's
`fitted bias` column is blanked when any scenario is lost — the 1.97 m / 271 mm
LOO figures at ring-drop 12–16 were a fit polluted by aliases, not a real
re-estimate. 209 MB of degraded scans and raw submissions were untracked from
git (they remain in history); only `results.csv`/`table.md` stay tracked.

### Random dropout — 0 to 50 % by beam-cell loss (seed 0)

Uniform random beam cells removed over the full 32×1800 grid, seed 0, levels
5–50 % (nested). `out/robustness/random-dropout-scan/`.

| level | `shipped_bbs` score | SR@fine | `gloc_v2` score | SR@fine | v2 mean e_t |
| --- | --- | --- | --- | --- | --- |
| 0 | 97.7411 (guard PASS) | 0.975 | 99.9465 (guard PASS) | 1.000 | 1.379 mm |
| 0.05 | 97.7399 | 0.975 | 99.9456 | 1.000 | 1.406 mm |
| 0.10 | 97.7412 | 0.975 | 99.9459 | 1.000 | 1.394 mm |
| 0.15 | 97.7403 | 0.975 | 99.9456 | 1.000 | 1.395 mm |
| 0.20 | 97.7393 | 0.975 | 99.9456 | 1.000 | 1.407 mm |
| 0.30 | 97.7402 | 0.975 | 99.9468 | 1.000 | 1.370 mm |
| **0.50** | 97.7501 | 0.975 | 99.9429 | 1.000 | 1.470 mm |

**Reading.** **Nothing breaks — not even at 50 %.** `shipped_bbs`'s only miss is
000014, its clean-data alias, at every level; its score wanders ±0.01 (run-to-run
noise). `gloc_v2` holds SR@fine 1.000 and score ≥ 99.94 through 50 %, mean e_t
staying within 1.37–1.47 mm. The pre-registered bar is **never broken above the
clean baseline** for either method. Contrast with sector occlusion at the same
removal budget is the whole result: a contiguous 180° half destroyed everything
(86.4 / 84.7 / 83.0), a uniform 50 % subsample does not. **The localisers'
robustness is distributional, not density-based** — dispersed loss preserves the
discriminative structure the FFT peak and ICP refinement depend on, while a
contiguous block removes entire half-scan directions. The FFT score is a
scale-free occupancy ratio and ICP keeps >10⁴ correspondences at 50 % (vs a
100-point starve floor), so the mechanism matches the numbers. Stretch the curve
to 70–90 % before expecting a breakpoint, or probe whether *ring* drops (which
remove whole elevation bands) behave like sector occlusion rather than dropout.

**Next.** Run the remaining modes (P1 ring-drop family, range clip, compound),
apply the pre-registered break rule per mode, then keep each headline table here.

## H17 — λ under degradation: the blend is not inert where it matters (2026-09-16)

**Why.** Production ships `--lambda 0`. On clean dev the blend is a no-op —
every λ in [0, 10] gives a byte-identical submission (H7) — so it was left at 0.
H16 then showed the old H5 blend preset recovering the two scenarios production
loses at ring-drop 12. But that preset differs from production in three things
at once (λ, band weights, crop/match), so it was not evidence about λ. This is
the single-knob test: **production flags exactly, only λ varied**, on degraded
real scans (`tools/robustness_sweep.py`, `name::cmd` templates, level-0 guard).

**Strategy note.** From here, degraded real scans are the validation and
tuning basis; synthetic generation is parked with an explicit re-entry
condition (`docs/synth_research.md`). Degradation only ever removes returns,
so ground truth is exact by construction and there is no fidelity gap to
defend — it produces aliasing on demand, which is the one thing clean dev
cannot.

**Rule fixed before the run.** Adopt the λ that recovers the most scenarios
summed over levels AND loses none that λ=0 kept AND is byte-identical at level
0; ties to the smallest λ. Mixed recover/lose → report, do not adopt.

### Phase 1 — full sweep on the two levels where production fails

λ ∈ {0, 0.3, 1, 1.37, 3, 5, 10, 30}. **Level 0: all eight byte-identical to
`out/v2/final_v2.txt`** — so the safe-on-clean range extends at least to 30,
wider than the λ ≤ 10 proven in H7.

| λ | ring-drop 12 | sector 180 | sector-180 recovered vs λ=0 | newly lost |
| --- | --- | --- | --- | --- |
| 0 | 38/40 96.28 | 32/40 83.01 | — | — |
| 0.3 | 40/40 99.78 | 33/40 84.75 | 029 | — |
| 1, 1.37 | 40/40 99.78 | 34/40 86.74 | 022, 029, 034 | **000030** |
| 3, 5, 10, 30 | 40/40 99.78 | 36/40 90.23 | 018, 022, 029, 034, 039 | **000030** |

Ring-drop 12 is fixed by *any* λ > 0. Sector 180 is monotone in λ up to 3 and
flat from 3 to 30 — a plateau, not a knife edge.

### Phase 2 — the candidates across every level

| level | λ=0 | λ=0.3 | λ=1.37 | λ=3 |
| --- | --- | --- | --- | --- |
| ring-drop 8 | 40/40 99.78 | 40/40 | 40/40 | 40/40 |
| ring-drop 12 | 38/40 96.28 | **40/40** +2 | **40/40** +2 | **40/40** +2 |
| ring-drop 16 | 38/40 96.26 | 39/40 +1 | 39/40 +1 | 39/40 +1 |
| ring-drop 20 | 24/40 70.27 | 30/40 +6 | 32/40 +8 | **33/40** +9 |
| sector 90 | 37/40 94.67 | **40/40 99.92** +3 | **40/40** +3 | **40/40** +3 |
| sector 135 | 36/40 91.90 | 38/40 +2 | 39/40 +3 | 39/40 +3 |
| sector 180 | 32/40 83.01 | 33/40 +1 | 34/40 +3/−1 | **36/40** +5/−1 |
| **net over 7 levels** | — | **+15 / −0** | +20 / −1 | **+23 / −1** |

The only scenario any λ loses is **000030 at sector 180**, at λ ≥ 1.37. At λ=0
it was already 27 cm off under that 50% occlusion (inside the 0.5 m bar, just);
with λ it aliases 8.4 m along the aisle. A marginal case that λ tips, not a
healthy one that λ breaks.

### Reading

- **λ is the reason the old blend did better under damage**, and it works far
  beyond the two scenarios that prompted the test. Sector 90 — one forklift's
  worth of occlusion — goes from 37/40 to 40/40 at 99.92 for every λ > 0.
- **The blend was never inert; clean dev just had nothing for it to do.** The
  "λ is a no-op" finding in H7 was about the dev set, not the mechanism. The
  eval-set insurance this log has listed as untested since H7 is now measured.
- **Clean cost is zero** for every value tested, so the choice is purely about
  damaged-scan behaviour.

### Decision

By the pre-registered rule, **λ = 0.3** is the only qualifying value (+15, no
losses). **Recommended: override to λ = 3** — +23/−1 is not the marginal
trade the rule was written to block, the one loss is a borderline scenario at
the most extreme level, and 3 is the smallest value on the plateau. The
production default has **not** been changed pending that decision; it is a
one-line edit to `LAMBDA` in `tools/gloc_pipeline.py` (`gloc_pipeline_v2.py`
carries the same constant).

**Standing gate, λ = 3** (`tools/robustness_gate.py`, the four-row check every
pipeline change should now report):

| set | score | SR@fine | mean e_t | median e_t | bar |
| --- | --- | --- | --- | --- | --- |
| clean | 99.9465 | 40/40 | 1.379 mm | 1.215 mm | PASS (byte-identical to λ=0) |
| random-dropout 0.30 | 99.9448 | 40/40 | 1.419 mm | 1.344 mm | PASS |
| ring-drop-top 8 | 99.7826 | 40/40 | 5.457 mm | 1.335 mm | PASS |
| sector-occlusion 180 | 90.2346 | 36/40 | — | 3.236 mm | tracked (λ=0: 83.01, 32/40) |

Note the mild-loss row is *not* byte-identical to λ=0 (99.9448 vs 99.9468):
under 30% random dropout λ changes at least one candidate choice by a hair,
still 40/40. So "λ is free" is exact on clean dev and approximate under damage.

Raw tables: `out/robustness/lambda-ringdrop/`, `out/robustness/lambda-sector/`,
`out/robustness/gate/`.

## H18 — Stress suite: ten degradations as a parameter-proof instrument (PLAN, 2026-09-16 — not yet run)

**Goal.** A fixed list of degradations applied to all 40 real scans, run on
`shipped_bbs` (reference, no knobs) and on production `gloc_v2` (the thing
being tuned), so that each production parameter can be swept wide, narrowed,
and shown to sit on a **plateau** — the way λ was in H17 (+23/−1 across seven
levels, flat from 3 to 30). The output the write-up needs, per parameter, is
one sentence of the form "production sits on a plateau from a to b, falling
off at c and d".

**Design rule (from H16).** *Removal only*: every test deletes returns over
the exact 32×1800 beam grid and never moves or invents one, so ground truth
stays exact by construction and there is no fidelity gap to defend. Test 10
deliberately breaks that rule and is labelled.

### The ten tests

| # | test | mode | levels | what it imitates | parameters it stresses |
| --- | --- | --- | --- | --- | --- |
| 1 | random beam dropout | `random-dropout` | 0.10, 0.30, 0.50 × 3 seeds | dust, dark surfaces | `max_nn`, `match-dist`. Known flat to 50 % (H16); the control that must stay 40/40 |
| 2 | sector occlusion | `sector-occlusion` | 45, 90, 135, 180° × 3 random starts | forklift / pallet / wall beside the robot | **λ, K, NMS** — the aliasing test |
| 3 | ceiling loss | `ring-drop-top` | 4, 8, 10, 12, 16 rings | tarps, mezzanine, a different building | **band weights** — ceiling bands vanish |
| 4 | floor / low-rack loss | `ring-drop-bottom` | 2, 4, 6, 8 rings | stacked pallets around the robot | band weights the other way, `crop-radius` |
| 5 | far-field clip | `range-clip` | max 10, 15, 20, 30, 40 m | fog, low reflectivity, cheaper sensor | `crop-radius`, **K** — fewer distinct far features |
| 6 | near-field removal | `range-clip-near` (new) | drop r < 2, 4, 6, 8 m | boxed in by close objects not in the map | `crop-radius`, `match-dist`, **`bias-x`** — is the map-frame offset a near-field artefact? |
| 7 | ring decimation | `ring-decimate` (new) | keep every 2nd / 4th ring | a 16- or 8-beam lidar | `max_nn`, `match-dist`, band rasterisation |
| 8 | azimuth decimation | `az-decimate` (new) | keep every 2nd / 4th / 8th bin | lower angular resolution | BEV density, `K`, `NMS` — the FFT peak flattens |
| 9 | compound | `compound` | (0.20, 90°), (0.30, 135°) × 3 seeds | the realistic bad day | everything at once; the row the write-up quotes |
| 10 | range noise ⚠ additive | `range-noise` (new) | σ = 5, 10, 20, 50 mm along the ray | a worse sensor | `match-dist`, `kernel-scale`, `max_nn` — exercises the ICP cost tolerances directly. **Moves points; GT still exact**; not removal-only |

Dropped: sensor-frame yaw/tilt perturbation (changes the true pose, so the
shared GT would be wrong); world-z band removal (duplicates 3/4).

### Parameter → test map

Every parameter has tests that *should* move it and tests that should not. A
sweep that moves an "insensitive" test is itself a finding.

| parameter | production | sensitive tests | insensitive (expect flat) |
| --- | --- | --- | --- |
| λ | 0 (→ 3 pending, H17) | 2, 5, 8, 9 | 1, 10 |
| K (top-K) | 5 | 2, 5, 8, 9 | 1, 3, 4 |
| NMS radius | 2.5 m | 2, 8, 9 | rest |
| band weights | `[1,2,2,1,1]` | 3, 4 | 1, 10 |
| crop radius | 25 m | 4, 5, 6 | 1, 8 |
| match-dist | 0.1 m | 1, 6, 7, 10 | 2, 3 |
| max_nn | 10 | 1, 7, 10 | 2, 5 |
| kernel scale | 0.02 (GM) | 10, 1 | rest |
| bias-x | 0.002998 | 6 (fitted on hits only, per level) | rest — should be constant |

### Two suite sizes

The full matrix is ~75 degraded sets × 2 methods ≈ 150 runs ≈ 6–8 h: fine once
per production candidate, useless for sweeping eight values of a parameter.

- **core** — one mid-severity level per test, seed 0: dropout 0.30, sector
  90, ring-top 12, ring-bottom 4, far-clip 20, near-clip 4, ring-dec 2, az-dec
  2, compound (0.20, 90), noise 10 mm. Ten sets, ~35 min per config. **Sweeps
  run on core.**
- **full** — every level and seed. Run once for `shipped_bbs`, once for
  production, and once for a candidate *after* it wins on core.

### Tuning protocol (fixed before any sweep, so results cannot bend it)

Per parameter, in the order λ → K → NMS → band weights → crop → match-dist →
max_nn → kernel scale:

1. **Coarse** — 6–8 values spanning well past both sides of production, on
   core, `gloc_v2` only. Per test: SR@fine, score, scenarios recovered / newly
   lost vs production.
2. **Guard** — every value must be byte-identical to production on clean dev;
   otherwise the clean change is reported and adoption needs a 600-split paired
   split-half (>550/600, the H14 bar).
3. **Narrow** — values that beat production on net (Σ recovered − Σ lost over
   the ten core tests) define the plateau; 3–4 values inside and just outside
   it, still on core.
4. **Confirm** — the plateau's smallest value on full. Adopt only if no test
   family loses a scenario production keeps, and clean dev is byte-identical.
5. **Record** — one section here per parameter: coarse curve, narrowed curve,
   plateau edges.

H17 already fits this template (coarse: 8 λ on 2 tests; narrow: 4 λ on 7
levels; plateau 3–30; adoption pending) and is the worked example.

### Status

Tests approved. Candidate parameter values are a first draft and live in an
editable manifest (`tools/stress_manifest.json`), to be revised before any
sweep. This round builds the four new modes, the suite driver, and runs
**core only** for `shipped_bbs` and production as an anchor. No parameter
sweep is run until the manifest is reviewed.

### Anchor run — core suite, both reference methods (2026-09-16)

| test | level | shipped_bbs | gloc_v2 (production, λ=0) |
| --- | --- | --- | --- |
| 1 random-dropout | 0.30 s0 | 39/40 97.74 | **40/40 99.94** |
| 2 sector-occlusion | 90° s0 (random start) | 38/40 95.95 | **39/40 98.07** |
| 3 ceiling-loss | 12 rings | **39/40 98.96** | 38/40 96.28 |
| 4 floor-loss | 4 rings | 39/40 97.72 | **40/40 99.95** |
| 5 far-clip | 20 m | **37/40 93.57** | 35/40 89.70 |
| 6 near-clip | 4 m | 38/40 95.84 | **40/40 99.93** |
| 7 ring-decimate | k=2 | 39/40 97.73 | 39/40 97.97 |
| 8 az-decimate | k=2 | 39/40 97.74 | **40/40 99.94** |
| 9 compound | 0.20 + 90° s0 | **40/40 99.47** | 39/40 97.94 |
| 10 range-noise | σ 10 mm s0 | 40/40 99.49 | **40/40 99.95** |

Net, shipped vs production: **+6 / −8**. Known cells reproduce (dropout 0.30,
ceiling-12, the 97.74 control). Sector-90 here uses a random start per scenario
(seed 0), not `--start-deg 0` as in H17, so 39/40 vs 37/40 is a different
wedge, not a contradiction.

**Three cells where the shipped baseline beats production**, each on a
parameter the suite was built to expose: far-clip 20 (35 vs 37 — `crop-radius`
/ `K` on an emptier field), ceiling-loss 12 (38 vs 39 — band weights once the
ceiling is gone), compound (39 vs 40 — aliasing at λ=0). All three are tests
H17 showed λ > 0 helps on; production + λ = 3 is the obvious first sweep column
once the manifest values are reviewed.

Verified along the way: the four new modes on one scenario (near-clip removes
exactly the 21,651 returns inside 4 m — 37.7 % of the scan; decimation removes
exactly 50 / 75 %; noise σ = 10 mm measures mean 0.000 / sd 10.00 mm with ray
directions unchanged to 4e-8; both no-op levels byte-identical). Fixed a latent
H16 bug: `compound` through the sweep tool passed no `--width-deg`, so it was
silently dropout-only; levels are now `fraction:width_deg`.

Raw: `out/stress/core/<NN_test>/`, matrix `out/stress/core/matrix.md`.

## H19 — Stress-suite sweep #1: λ on the core suite (2026-09-16)

First run of the H18 protocol. Production flags exactly, only `--lambda`
varied, λ ∈ {0, 0.3, 1, 3, 10, 30}, all ten core tests, two lanes × 8 workers
(≈ 1.5 h). **Reproducibility check passed:** the `lambda=0` submissions are
byte-identical to the anchor run's `gloc_v2` on all ten tests.

| test | level | λ=0 | 0.3 | 1 | 3 | 10 | 30 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 | 40/40 99.94 | 40 | 40 | 40 | 40 | 40 |
| 2 sector-occlusion | 90° | 39/40 98.07 | 39 | 39 | 39 | 39 | 39 |
| 3 ceiling-loss | 12 | 38/40 96.28 | **40** 99.78 | 40 | 40 | 40 | 40 |
| 4 floor-loss | 4 | 40/40 99.95 | 40 | 40 | 40 | 40 | 40 |
| 5 far-clip | 20 | 35/40 89.70 | 36 91.45 | **37** 93.20 | 37 | 37 | 37 |
| 6 near-clip | 4 | 40/40 99.93 | 40 | 40 | 40 | 40 | 40 |
| 7 ring-decimate | k=2 | 39/40 97.97 | **40** 99.72 | 39 98.19 | 39 | 39 | 39 |
| 8 az-decimate | k=2 | 40/40 99.94 | 40 | 40 | 40 | 40 | 40 |
| 9 compound | 0.20 + 90° | 39/40 97.94 | **40** 99.69 | 40 99.69 | 39 98.18 | 39 | 39 |
| 10 range-noise | 10 mm | 40/40 99.95 | 40 | 40 | 40 | 40 | 40 |
| **net vs λ=0** | | | **+5 / −0** | +6 / −1 | +6 / −2 | +6 / −2 | +6 / −2 |

Scenario detail: ceiling-loss recovers 000006, 000015 at any λ > 0 (as H17).
Far-clip recovers 000005 at 0.3 and 000012 from 1. Ring-decimate recovers
000026 at 0.3 but **loses 000031 from λ = 1**. Compound recovers 000034 at 0.3
but **loses 000020 from λ = 3**.

**Negative controls hold.** Tests 1 and 10 (the map's "insensitive" pair) are
flat to four decimals at every λ; so are 4, 6 and 8. λ moves exactly the
aliasing-type tests it was predicted to move.

### Reading — the core suite corrects H17, and the correction is informative

H17 swept λ on *severe* damage (ring-drop 12–20, sector 135–180) and found
λ = 3 best: +23/−1, plateau 3–30. The core suite runs *mid* severity and finds
that **λ = 3 is already past the optimum**: net peaks at +5 for 0.3 and 1, then
falls to +4 from 3 up, because a strong fitness weight starts overruling a
mostly-correct FFT ranking — ring-decimate and compound each hand back a
scenario. Under severe damage the FFT is wrong often enough that a heavy
tie-break pays; under mild damage it is right often enough that the same weight
costs.

**λ = 0.3 is the only value that never loses a scenario anywhere**: 0 losses
across the ten core tests here and the seven severe levels of H17 — 17
comparisons. Net on core: 0.3 ties λ = 1 at +5; H17 gave it +15/−0.

**Decision (protocol: smallest value on the max-net plateau, zero losses):
λ\\* = 0.3.** Written into the manifest's production base; the K and crop
sweeps run on it. Clean dev is byte-identical at every λ tested (H17), so this
is free on the leaderboard.

Recorded tension, not hidden: λ = 3 buys +8 more recoveries than 0.3 on
H17's severe levels at the cost of 3 losses across both studies. That is a
deliberate risk trade for a later full-suite decision, not the default. A
narrowing pass at λ ∈ {0.5, 0.7} was run afterwards (same base, resumed):

| λ | 0.3 | 0.5 | 0.7 | 1 | 3 |
| --- | --- | --- | --- | --- | --- |
| far-clip 20 | 36 | 37 | 37 | 37 | 37 |
| ring-decimate | **40** | 39 | 39 | 39 | 39 |
| compound | 40 | 40 | 40 | 40 | 39 |
| net vs λ=0 | **+5/−0** | +6/−1 | +6/−1 | +6/−1 | +6/−2 |

0.5 and 0.7 are indistinguishable from 1: the second far-clip recovery
(000012) and the ring-decimate loss (000031) switch on together, somewhere in
(0.3, 0.5). There is no free value between them. **λ\* = 0.3 stands** as the
only zero-loss point; anything above it is a deliberate one-for-one trade.

Tooling fix made during this pass: `robustness_sweep.py --resume` re-ran
*every* method for a partially-complete level (adding two λ values cost eight
runs per test, not two). It now re-measures an existing submission instead of
re-running it.

Raw: `out/stress/sweep_lambda/` (matrix, per-test `results.csv`, submissions).

## H20 — Stress-suite sweep #2: K (top-K candidates) at λ = 0.3 (2026-09-16)

K can only be swept once λ > 0: at λ = 0 the top FFT peak always wins and K is
byte-identically inert. Base = production + λ* = 0.3 from H19; only `--k`
varied, K ∈ {1, 3, 5, 7, 10}, ten core tests, two lanes. **Cross-check
passed:** `k=5` submissions are byte-identical to H19's `lambda=0.3` on all
ten tests, so the two sweeps share exactly one base.

| test | level | K=1 | K=3 | K=5 (prod) | K=7 | K=10 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 | 40 | 40 | 40/40 99.94 | 40 | 40 |
| 2 sector-occlusion | 90° | 39 | **40** 99.61 | 39/40 98.07 | 39 | 39 |
| 3 ceiling-loss | 12 | 38 | 40 | 40/40 99.78 | 40 | 40 |
| 4 floor-loss | 4 | 40 | 40 | 40/40 99.95 | 40 | 40 |
| 5 far-clip | 20 | 35 | 36 | 36/40 91.45 | 36 | 36 |
| 6 near-clip | 4 | 40 | 40 | 40/40 99.93 | 40 | 40 |
| 7 ring-decimate | k=2 | 39 | 40 | 40/40 99.72 | 40 | 40 |
| 8 az-decimate | k=2 | 40 | 40 | 40/40 99.94 | 40 | 40 |
| 9 compound | 0.20 + 90° | 39 | 40 | 40/40 99.69 | 40 | 40 |
| 10 range-noise | 10 mm | 40 | 40 | 40/40 99.95 | 40 | 40 |
| **net vs K=5** | | **+0 / −5** | **+1 / −0** | — | +0 / −0 | +0 / −0 |

**Negative controls hold** (1, 3, 4 flat between K = 3 and 10; test 3 moves
only at K = 1, where the blend has nothing to choose from — expected).

### Reading

- **K = 1 gives back every λ gain** (−5): with one candidate there is nothing
  for fitness to overrule. This is the "search only" floor and confirms the
  H19 recoveries come from the blend picking a non-top peak, not from anything
  else.
- **K ≥ 5 is flat**: 5, 7 and 10 are identical on every test. More candidates
  neither help nor hurt at λ = 0.3 — the 4th-plus peaks never win.
- **K = 3 is one scenario better than 5**, on sector-90: 000018 is lost at
  K = 1, 5, 7 and 10 but recovered at K = 3. So its truth sits at rank 2–3 and
  a wrong candidate at rank 4–5 out-scores it once λ is on. That is exactly the
  upper-edge failure shape the H18 map predicted ("more candidates = more
  chances for fitness to pick a wrong one"), observed once.

**Decision (protocol: smallest value on the max-net plateau): K\\* = 3, with
the caveat stated plainly that the margin over 5 is a single scenario** (1.75
points on one test). K = 3 is also cheaper (three ICPs per scenario instead of
five). K = 5 is not wrong — it is on the flat part — and the full suite should
be what separates 3 from 5 before either is written into the pipeline. Clean
dev: K ≥ 3 at λ ≤ 10 is byte-identical to production (H7 proved K=5/λ=0 ≡
K=1/λ=0; the λ=0.3 runs at level 0 in H17 were identical to production, and
the K=3 level-0 check is part of the adoption step).

Raw: `out/stress/sweep_k/`.

## H21 — Stress-suite sweep #3: ICP crop radius at λ = 0.3 (2026-09-16)

Base = production + λ 0.3; only `--crop-radius-m` varied, {10, 15, 25, 35,
50}, ten core tests, two lanes (≈ 1.7 h; crop 50 is 2.8× production's cost).

| test | level | 10 | 15 | **25 (prod)** | 35 | 50 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 | 40 99.74 | 40 99.94 | 40/40 99.94 | 40 99.95 | 40 99.95 |
| 2 sector-occlusion | 90° | 39 97.82 | 39 97.88 | 39/40 98.07 | 39 98.15 | 39 98.17 |
| 3 ceiling-loss | 12 | 40 99.72 | 40 99.76 | 40/40 99.78 | 40 99.78 | 40 99.78 |
| 4 floor-loss | 4 | 40 99.93 | 40 99.94 | 40/40 99.95 | 40 99.95 | 40 99.95 |
| 5 far-clip | 20 | **35** 89.50 | 36 91.45 | 36/40 91.45 | 36 91.45 | 36 91.45 |
| 6 near-clip | 4 | 40 99.89 | 40 99.92 | 40/40 99.93 | 40 99.93 | 40 **99.25** |
| 7 ring-decimate | k=2 | **39** 97.98 | 40 99.93 | 40/40 99.72 | 40 99.71 | 40 99.70 |
| 8 az-decimate | k=2 | 40 99.73 | 40 99.93 | 40/40 99.94 | 40 99.94 | 40 99.95 |
| 9 compound | 0.20 + 90° | **39** 98.04 | **39** 98.17 | 40/40 99.69 | 40 99.93 | 40 99.69 |
| 10 range-noise | 10 mm | 40 99.74 | 40 99.94 | 40/40 99.95 | 40 99.95 | 40 99.95 |
| **net vs 25** | | **+0 / −3** | +0 / −1 | — | +0 / −0 | +0 / −0 |

Mean e_t and cost on the flat tests (mm / s per scenario):

| crop | dropout 0.30 | floor-loss 4 | near-clip 4 | s/scene |
| --- | --- | --- | --- | --- |
| 10 | 5.46 | 1.74 | 2.90 | 1.6 |
| 15 | 1.55 | 1.52 | 2.15 | 2.1 |
| **25** | 1.42 | 1.33 | 1.83 | 3.4 |
| 35 | 1.36 | 1.30 | 1.75 | 5.4 |
| 50 | 1.35 | 1.29 | **21.25** | 9.6 |

### Reading

**Both edges of the plateau are visible, and production sits on it.**

- **Below 25 the crop starves ICP.** 10 m loses three scenarios (far-clip,
  ring-decimate, compound) and quadruples dropout e_t (1.42 → 5.46 mm); 15 m
  still loses compound's 000020-class alias. A 10 m disc around a pose in a
  5 m-pitch rack layout barely reaches the next rack face — H15 found the same
  cliff on clean data, and damage sharpens it.
- **25 → 35 is flat on SR and buys ~0.05 mm of e_t for 1.6× the runtime.**
- **50 m is the upper edge, and it fails in a way H15 could not see.** On
  clean data crop was monotone (H15: 50 best). Under **near-clip 4 m** — the
  near field removed — crop 50 blows near-clip's mean e_t from 1.83 to
  21.25 mm (99.93 → 99.25) with SR still 40/40: several scenarios drift tens of
  centimetres. With the dense near returns gone, a 50 m disc hands
  point-to-plane a huge, mostly far-field, partly self-similar map crop and the
  fit slides along the aisle. That is the along-aisle degeneracy (H8) reappearing
  when the near-field anchor is removed. 2.8× the runtime for the privilege.

**Also settled: the anchor's far-clip weakness is not crop's doing.** Far-clip
20 is 35/40 at crop 10 and 36/40 at every crop ≥ 15, regardless — the cut-off
scan simply has fewer distinctive far features, which is a search/selection
problem. λ recovered it (H19: 36 → 37 at λ ≥ 1), crop cannot.

**Negative controls**: tests 1 and 8 were predicted flat and are flat on SR;
their e_t moves only at crop 10 (starvation), which is the same edge.

**Decision (protocol): crop\\* = 25 — unchanged.** Plateau 25–35; 25 is the
smallest value on it and the cheapest. Production's value is confirmed rather
than tuned, which is what this suite exists to establish.

Raw: `out/stress/sweep_crop-radius-m/`.

## H22 — Harsh stress suite: λ confirmation at {0.3, 1, 3} (2026-09-16)

**Why.** H19 (core, mid severity) found λ = 0.3 the only zero-loss value and
higher λ trading; H17 (severe levels) preferred λ = 3. A separate, harsher
manifest — `tools/stress_manifest_harsh.json`, same ten tests pushed one or
two notches up, two seeds on the stochastic ones — was built to test the
reading that the optimum is severity-dependent. Hypothesis fixed before the
run: higher λ recovers more under harsher damage; the question is whether it
also loses more. Three lanes × 6 workers (18 of 32 cores, the 60 % cap).

| test | harsh level | λ=0 | 0.3 | 1 | 3 |
| --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.50 s0 / s1 | 40 / 40 | 40 / 40 | 40 / 40 | 40 / 40 |
| 2 sector-occlusion | 135° s0 | 39/40 97.86 | **40** 99.60 | 39 (+1/−1) | 39 (+1/−1) |
| 2 sector-occlusion | 135° s1 | 38/40 95.41 | 39 97.16 | 39 | 39 |
| 3 ceiling-loss | 16 | 38/40 96.26 | 39 98.01 | 39 | 39 |
| 4 floor-loss | 8 | 40/40 99.94 | 40 | 40 | 40 |
| 5 far-clip | 12 m | 19/40 57.21 | 21 60.71 (+2) | 22 62.46 (+3) | **24** 65.96 (+5) |
| 6 near-clip | 8 m | 39/40 97.95 | **40** 99.70 | 39 (+1/−1) | 39 (+1/−1) |
| 7 ring-decimate | k=4 | 36/40 92.04 | 37 93.79 (+1) | 38 95.53 (+2) | **39** 97.28 (+3) |
| 8 az-decimate | k=4 | 40/40 99.94 | 40 | 40 | 40 |
| 9 compound | 0.30 + 135° s0 | 37/40 95.35 | 37 (+1/−1) | 37 (+1/−1) | 38 (+2/−1) |
| 9 compound | 0.30 + 135° s1 | 33/40 86.67 | 36 91.92 (+3) | 37 93.67 (+4) | **38** 95.65 (+6/−1) |
| 10 range-noise | 30 mm | 40/40 99.93 | 40 | 40 | 40 |
| **net vs λ=0** | | | **+11 / −1** | +14 / −3 | **+20 / −4** |

Newly lost: λ = 0.3 → 000023 (compound s0). λ = 1 adds 000018 (sector s0),
000031 (near-clip). λ = 3 adds 000031 again (compound s1). The same handful of
fragile scenarios — 000018, 000020, 000023, 000030, 000031 — recur across
H17/H19/H22: they are the ones whose truth sits at rank 2–3 with a wrong
candidate close behind, so any fitness weight can tip them either way.

**Negative controls hold** at the harsher levels: dropout 50 %, floor-loss 8,
az-decimate 4 and noise 30 mm are flat across λ. Noise at 30 mm does not make
ICP fitness noisy enough to mislead the blend.

### Across all three studies

| λ | core (mid) | harsh | H17 (severe) | total | net |
| --- | --- | --- | --- | --- | --- |
| 0.3 | +5/−0 | +11/−1 | +15/−0 | **+31 / −1** | +30 |
| 1 | +6/−1 | +14/−3 | ~+20/−1 (1.37) | ~+40 / −5 | +35 |
| 3 | +6/−2 | +20/−4 | +23/−1 | **+49 / −7** | **+42** |

### Reading

**Outcome 1 of the pre-registered three, with a correction to outcome 3.**
The optimum is severity-dependent: the harder the damage, the wider λ = 3's
lead (far-clip 12 m: 24 vs 21; compound s1: 38 vs 36). But 0.3 is *not*
perfectly zero-loss once damage is severe enough — one loss in 30 test sets.
"Safe" rather than "free".

**Decision.** This is now a risk-preference call, and the score metric
answers it: the score is a mean loss, so expected value is what it rewards.
λ = 3 nets 12 more scenario-recoveries than 0.3 over 30 test sets at a loss
rate of 7 vs 1. **Recommended default: λ = 3.** λ = 0.3 is the choice if
never regressing a single scenario matters more than expected score. Both are
byte-identical to production on clean dev (H17). The shipped λ = 0 is the
worst point on every curve under every kind of damage tested.

### Extension — λ ∈ {3.5, 4, 4.5, 5} on the same harsh suite

| λ | 0.3 | 1 | 3 | 3.5 | 4 | 4.5 | 5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| net vs λ=0 | +11/−1 | +14/−3 | +20/−4 | +20/−4 | +20/−4 | **+21/−4** | +21/−4 |

3, 3.5 and 4 are identical on every cell. 4.5 and 5 recover one more scenario
on far-clip 12 m (24 → 25/40) and add no loss. With H17 (3 = 5 = 10 = 30 on
the severe levels) the curve is now known from 0 to 30: **losses saturate at
λ = 3 and never resume; gains saturate at 3 bar one far-clip scenario from
4.5.** Negative controls flat throughout. Recommendation unchanged at **λ = 3**
(smallest value on the plateau); 4.5 is defensible for the one extra recovery
with no observed downside through 30.

Operational note from this pass: pipeline workers are multithreaded
(open3d/BLAS), so 18 workers ran 60+ threads — load average 66 on 32 cores and
~3× slower per run. All lane launchers now export `OMP_NUM_THREADS=1` (and
the BLAS equivalents); one worker = one core, load ≈ worker count.

Not yet applied to the pipeline defaults; awaiting the team's call.

Raw: `out/stress/harsh_sweep_lambda/`; manifest `tools/stress_manifest_harsh.json`.

## H23 — `scenarios/latest_scenarios`: 300 SYNTHETIC scans (see H26) — the dev tuning does not transfer (2026-09-17)

> **Re-qualified 2026-09-17 (H26):** this set is *synthetic* and not
> representative of the sensor; its −50 mm range bias is an artefact of its
> generator. Conclusions that depend on that bias — chiefly match 0.3 — are
> withdrawn. The band-weight finding is real and is explained by H24.

**The set.** 300 scenarios at `scenarios/latest_scenarios/dev/A`, GT at
`dev/gt/gt.txt` (13-token format, planar, z = 1.0, same map extent). Same
sensor model as dev — exact 32×1800 beam grid, ~57.4k returns, 70 m — but the
ranges differ from the map in a way dev's never did:

| | dev | latest |
| --- | --- | --- |
| scan → map residual at GT (median) | 40.5 mm | **92 mm** |
| returns beyond 0.10 m | 1–3 % | **35 %** |
| signed along-ray bias | ~−1 mm | **−50 mm** (90 % of returns in front of the map) |
| along-ray noise sd | ~0 | **35 mm** |
| world-x bias on hits | +2.66 mm, 40/40 positive | −2.0 mm, 42 % positive |

So: a systematic 5 cm range shrink plus 3.5 cm noise, on every ring, in every
scan. The dev map-frame x-offset (H12) is **absent**; `--bias-x-m` is inert
here (±0.03).

**Shipped baseline on the 300: 86.65, SR@fine 0.840 (252/300)**, hits median
31.8 mm. 47 of the 48 misses are clean aliases (> 2 m, heading correct — the
rack-pitch failure); dev had one such in 40. Aliasing rate 16 % vs 2.5 %.

**Production on the 300: 75.31, 216/300, hits median 121 mm.** Worse than the
baseline on both counts. λ = 3 makes it slightly worse still (74.20, 211/300).

### 2×2 ablation — bands × match distance, otherwise production ICP

| bands | match | score | SR@fine | hits median |
| --- | --- | --- | --- | --- |
| new `[1,2,2,1,1]` | 0.1 | 75.34 | 216/300 | 121 mm |
| new | 0.3 | 77.50 | 216/300 | 40 mm |
| legacy `[1,1,1,2,2]` | 0.1 | 84.26 | 252/300 | 117 mm |
| **legacy** | **0.3** | **86.79** | **252/300** | **28 mm** |

- **Band weights own the aliasing.** `[1,2,2,1,1]` costs 36 scenarios at either
  match distance. On dev it was worth +1.75 by fixing 000014 — one scenario —
  and that generalised into a 12 % loss.
- **Match distance owns the accuracy.** 0.1 m discards a third of every scan
  here (H8's cliff was measured on a 40 mm residual; at 92 mm it sits near
  0.2 m). 0.3 m recovers 28–40 mm hits.
- **The rest of the ICP tuning survives**: legacy + 0.3 with crop 25 /
  max_nn 10 / GM 0.02 beats the shipped baseline (86.79 vs 86.65; 28 vs 32 mm).

### Reading

The two largest dev "wins" — band weights and match 0.1 — were **overfit to
40 clean scenarios**. Dev had one alias and a 40 mm residual, so it carried no
information about either knob's behaviour under aliasing or sensor offset.
This set has both. It is 8× the size, real, with GT, and should be the primary
tuning and validation ground from here; dev stays as the byte-identity
regression anchor.

Everything tuned on degraded dev (λ, K, crop) is now unverified where it
matters: λ = 3 was −5 scenarios on this set at the *broken* base, and has not
been re-run at legacy/0.3.

### Queued (not run)

On the 300, base = legacy bands + match 0.3 + crop 25 + max_nn 10 + GM 0.02,
K 5, λ 0, bias 0 — the 86.79 row:

1. band-weight permutations (the ten two-2s vectors), `--pipeline v2`;
2. match distance {0.2, 0.3, 0.5};
3. λ {0, 0.3, 1, 3} and K {3, 5};
4. a range-bias pre-correction (+50 mm along every ray) as a candidate fix for
   the measured shrink — a new pipeline flag, tested here first.

Raw: `out/latest/` (`sub_bbs.txt`, `prod_*.txt`, `new_md03.txt`,
`legacy_md0{1,3}.txt`, logs, `results/`).

## H24 — The z-frame band bug: why our band weights were a hack, found by diffing `rohit-vr` (2026-09-17)

**Trigger.** Our best pipeline and a co-worker's (`../rohit-vr/Eternal-TechQuest`,
a modified stock checkout) score identically on dev — 99.9465 vs 99.9464 —
but he reports far better numbers on new data. Head-to-head on one scorer:

| | dev (40) | latest (300) | s/scene |
| --- | --- | --- | --- |
| ours, `gloc_pipeline_v2` production | 99.9465 / 40 | **75.31 / 216** | 5.1 |
| his, `bl_bbs/run.py` as committed | 99.9464 / 40 | **94.10 / 292** | 1.9 |

Same dev score, 19 points apart on the 300. The diff explains it.

### Root cause — the stock `bl_bbs` slices the scan in the wrong frame

The lidar scan is in the **sensor** frame (origin `SENSOR_HEIGHT_M` = 1.0 m
above the floor). The five height bands are built from the **map's** z-extent
(floor ≈ 0). Stock `bl_bbs` rasterises the unshifted scan against those bands,
so every band boundary lands 1 m too low on the scan. Stock `bl_ga/run.py`
does the shift (`z = scan[:, 2] + SENSOR_HEIGHT_M`, line 92); `bl_bbs` never
did, and `tools/gloc_pipeline*.py` inherited it. His fix (his change 3):

```python
scan_bands = scan.copy()
scan_bands[:, 2] += SENSOR_HEIGHT_M      # band match only; ICP keeps the sensor-frame scan
```

**Our `[1,2,2,1,1]` band weights were compensating for this bug.** With the
bands 1 m off, doubling rows 2–3 happened to weight the racks, which fixed
000014 on dev. His ladder: frame fix alone, original `[1,1,1,2,2]` weights,
**+1.749155 → 99.853490**. Our H7 rung 5: weights hack, **+1.7494 → 99.8537**.
Identical effect on dev; only one is a correct model of the sensor. On the 300
the hack costs 36 scenarios (H23) because it is scan-specific; the frame fix
costs none and *removes* 40 more aliases than the baseline. His notes had
already said it: "the earlier tuned vectors were compensating for the z-frame
bug, so they were reverted."

Everything else in his refinement is ours: point-to-plane + GM 0.02, max_nn 10,
crop 25, match 0.1, an output x-bias of 0.002999. His changes 8–10 are
runtime-only (Fourier-domain band batching, per-worker map precompute, cached
map normals; byte-identical output, ~2.7× faster) — a separate port.

### Port and fidelity

`--band-z-shift` added to `tools/gloc_pipeline_v2.py` (default off; v1 and all
byte-identity guards untouched). Reproduces his dev ladder exactly:

| rung | his | ours (v2, z-shift, legacy weights) |
| --- | --- | --- |
| A5: crop 10, match 0.15, nn30 | 99.853490 | **99.8535** |
| F1: + crop 25, match 0.1, nn10, GM 0.02 | 99.881076 | **99.8811** |

### The 300 — his fix plus H23's match-distance finding stack

Base: v2, z-shift, legacy weights, crop 25, nn10, GM 0.02, K 5, λ 0, bias 0.

| config | score | SR@fine | hits median e_t |
| --- | --- | --- | --- |
| ours as shipped | 75.31 | 216/300 | 123 mm |
| shipped baseline | 86.65 | 252/300 | 32 mm |
| his | 94.10 | 292/300 | 113 mm |
| z-shift, match 0.1 (= his config, our code) | 94.37 | 293/300 | 112 mm |
| z-shift, match 0.2 | 97.24 | 293/300 | 24 mm |
| **z-shift, match 0.3** | **97.25** | **293/300** | **23 mm** |

The z-shift takes aliases 84 → 7. Match 0.3 takes the hits 112 → 23 mm on
these 92 mm-residual scans (H23). The two effects are independent and both
survive.

**Dev with the final config:** 99.8799 without bias, **99.9411** with
`--bias-x-m 0.002999` — 0.005 below the old dev best (99.9465), for +22 on
the 300. The bias stays a dev-only knob (inert on the 300, ±0.03).

### New production command

```bash
.venv/bin/python tools/gloc_pipeline_v2.py \
    --scenarios <set> --map map/prior_map.pcd --out submission.txt --workers 8 \
    --band-z-shift --band-weights legacy \
    --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.3 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002999
```

> **Re-qualified 2026-09-17 (H26):** the 300-set is synthetic. The z-shift
> and the retirement of `[1,2,2,1,1]` stand (dev evidence, second team). The
> match-0.3 recommendation below is **withdrawn**; production stays at 0.1.

**Retired:** `--band-weights new` (`[1,2,2,1,1]`). Match 0.1 is *kept* (the 0.3
figure below was synthetic-set evidence only).
Both were dev-overfit; the H8 match-distance cliff and the H7 band-weight
win are re-explained by this entry. λ / K / crop were tuned on degraded dev
*with the hack in place* and are unverified at the new base — re-sweep on the
300 before trusting them.

**Methodological note for the write-up.** Two teams reached the same dev
score, 99.9465, by different routes, and only the second data set could tell
which was right. One scenario (000014) carried the entire +1.75; a
compensating hack and a correctness fix are indistinguishable at n=1. The
failure was not in the tuning — it was in accepting a one-scenario gain
without asking *why* re-weighting height bands should fix an alias.

Raw: `out/h2h/` (both pipelines' submissions on both sets, ladder runs, logs).

## H25 — GICP done properly: the window schedule, not the covariance model (2026-09-17)

**Why revisit.** H14 measured GICP as the worst refinement variant in the series
(99.6555 at match 0.1, 99.8518 at 0.3) and it was dropped; the voxel downsample
was that experiment's real gain. Probing v2's GICP path from a perturbed GT
initialisation showed that H14 never tested the GICP of Segal et al.:

- `gloc_pipeline_v2.py --icp-solver gicp` calls `estimate_covariances` (KNN 20)
  on both clouds and passes the **raw** empirical 3x3 scatters. Open3d applies
  the plane regularisation `R diag(eps,1,1) R^T` only to covariances it derives
  itself from normals (`GeneralizedICP.cpp`, `GetCovarianceFromNormal`); with
  precomputed covariances `epsilon` is never touched. Verified: eps 1e-4 .. 1e-1
  give bit-identical poses under v2's path. So v2's "GICP" is a
  covariance-weighted point-to-point, with whatever anisotropy 20 neighbours
  happen to have, and its one tunable was inert.
- Estimating **normals** instead and letting open3d build the plane model is
  the paper's algorithm, and its behaviour is different: on 5 dev scenarios
  (init = GT + 5 cm / 0.5 deg), raw knn20 3.10 mm -> raw knn10 2.69 mm ->
  plane knn10 eps 1e-3 **2.45 mm**; plane eps 1e-2 is worse (2.93 mm).
- GICP + GM 0.02 (H9's kernel) explodes to 41 mm: the GICP residual is
  Mahalanobis-scaled, not metres, so the kernel scale does not transfer.

**Built.** `tools/gloc_pipeline_gicp.py` — v2's search half verbatim, GICP-only
refinement, with `--gicp-cov raw|plane`, `--gicp-knn`, `--gicp-cov-radius`,
`--gicp-epsilon`, `--map-cov crop|global` (estimate once on the whole map and
slice per crop), `--icp-voxel-m`, `--robust-kernel`. Scan-side covariances are
estimated once per scenario, not per candidate. **Guard**: raw / knn 20 / crop,
match 0.3, new bands reproduces `out/v2/a_gicp_md03.txt` byte-for-byte.

`tools/bias_loo.py` — H14's bias-corrected selection made a fixed tool: fitted
x-bias, leave-one-out corrected e_t, std of dx, and the paired 20/20 split-half
(600 seeded splits, bias fitted on one half, e_t on the other) against a
reference. Anchor: `out/v2/nn10_gm.txt` gives LOO 1.394 mm, held-out
1.405 ± 0.108 mm — H14's figures (1.394 / 1.400 ± 0.107; different split seed).

**Protocol.** Dev 40, crop 25 / match 0.1 held at the ICP-tuned values (user
decision: no crop/match re-sweep). Every row at `--k 5 --lambda 0
--band-weights new --bias-x-m 0`; judged on LOO-corrected e_t and split-half
wins against the champion at bias 0 (`nn10_gm.txt`, 1.394 mm), adoption bar
> 550/600 as pre-registered in H14. Raw score is reported but is not the
criterion — it rewards whichever variant happens to absorb the map offset.

### Stage 1 — covariance model × KNN at match 0.1: every variant slides 1–3 scenarios

`out/gicp/{raw,plane}_k*_e*.txt`, lanes in `out/gicp/sweep1.sh`. Columns from
`tools/bias_loo.py`; **gross** = scenarios with e_t > 20 mm, **LOO hits** = the
bias-corrected LOO error over the others.

| model | knn | eps | score | raw e_t | fitted bias | LOO e_t | gross | LOO hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| champion p2plane (`nn10_gm`) | — | — | 99.8812 | 3.243 mm | +2.998 | **1.394 mm** | 0 | 1.394 mm |
| raw | 10 | — | 99.2884 | 20.151 mm | −15.936 | 34.404 mm | 3 | 1.195 mm |
| raw | 20 (= v2 `a_gicp`) | — | 99.6555 | 9.649 mm | −4.117 | 13.610 mm | 2 | 1.257 mm |
| raw | 30 | — | 99.7491 | 6.959 mm | −0.772 | 7.856 mm | 1 | 1.313 mm |
| raw | 50 | — | 99.7420 | 7.113 mm | −0.783 | 8.015 mm | 1 | 1.428 mm |
| plane | 10 | 1e-3 | 99.3686 | 17.263 mm | −11.342 | 27.462 mm | 3 | 1.231 mm |
| plane | 10 | 1e-2 | 99.4950 | 13.595 mm | −4.986 | 17.945 mm | 3 | 1.478 mm |
| plane | 20 | 1e-3 | 99.7498 | 6.978 mm | −1.117 | 8.219 mm | 1 | **1.158 mm** |
| plane | 20 | 1e-2 | 99.5669 | 12.232 mm | −6.523 | 18.508 mm | 2 | 1.171 mm |
| plane | 30 | 1e-3 | 99.5278 | 13.320 mm | −7.750 | 20.714 mm | 2 | 1.337 mm |
| plane | 30 | 1e-2 | 99.5185 | 13.607 mm | −8.299 | 21.070 mm | 3 | 1.354 mm |
| plane | 50 | 1e-3 | 99.7061 | 8.178 mm | −2.582 | 10.669 mm | 1 | 1.674 mm |
| plane | 50 | 1e-2 | 99.7357 | 7.372 mm | −1.873 | 9.263 mm | 1 | 1.511 mm |

Two things sit in this table at once.

**The slides are a window problem, not a model problem.** The gross misses are
always drawn from the same four scenarios — 000019, 000027, 000031, 000036 —
and each lands at **exactly its FFT-peak init**: the peak cell sits 246 / 287 /
176 mm off along the aisle (a 0.25 m grid plus floor rasterisation), and at a
0.1 m window GICP has no along-aisle correspondence left to pull it back, so
the aisle-parallel walls match themselves in place and it converges at once.
Verified offline: from GT ± 12 cm / 1° every model converges to 1–5 mm at match
0.1; from the *actual* peak init the same models sit at −281 / −110 / −141 mm.
Point-to-plane recovers from the same inits (the champion has zero gross
misses) — H8's "initialisation is irrelevant" was measured for point-to-plane
and does not hold for GICP.

**On the scenarios that do converge, GICP is already more accurate than the
champion.** The hits-only LOO column is 1.16–1.31 mm for raw/plane at knn 10–30
against the champion's 1.394 mm, which is the entire remaining budget (H8).
Plane knn 20 eps 1e-3 is the best cell (1.158 mm); eps 1e-2 is worse at every
knn, so the paper's near-zero regulariser is the right one and open3d's default
stands. knn 50 is worse for both models — the same "tighter neighbourhood is
more consistent" effect H14 found for point-to-plane normals.

### Stage 1c — coarse-to-fine match schedule `0.3,0.1`

The fix that follows from the diagnosis: run GICP at 0.3 m first (the window
H14 found workable, wide enough to see across the init offset), then re-run at
0.1 m from that pose. Implemented as `--match-dist-m 0.3,0.1` (a comma list;
each stage runs `--icp-iters` from the previous stage's pose; a single value
is the plain call and keeps the guard). Offline, from the real peak inits, the
schedule brings all three sliders to 1–5 mm and also removes the +15 mm
cross-aisle wander that a single 0.3 m stage shows on 000027 with knn 20.

`out/gicp/sch_*.txt`, lanes in `out/gicp/sweep1c.sh`. Split-half is paired
against the champion at bias 0 (`out/v2/nn10_gm.txt`, held-out 1.405 ± 0.108 mm).

| model | knn | eps | raw score | raw e_t | fitted bias | LOO e_t | std dx | gross | held-out e_t | wins vs champion |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **raw** | **10** | — | 99.9094 | 2.415 mm | +2.237 | **1.171 mm** | **1.033** | 0 | 1.193 ± 0.115 | **593/600** |
| raw | 20 | — | 99.8883 | 3.000 mm | +2.857 | 1.259 mm | 1.108 | 0 | 1.275 ± 0.113 | 547/600 |
| plane | 10 | 1e-3 | 99.9143 | 2.247 mm | +2.016 | 1.251 mm | 1.183 | 0 | 1.263 ± 0.123 | 495/600 |
| plane | 10 | 1e-2 | 99.8986 | 2.719 mm | +2.519 | 1.315 mm | 1.108 | 0 | 1.321 ± 0.123 | 429/600 |
| plane | 20 | 1e-3 | 99.8864 | 3.076 mm | +3.020 | 1.151 mm | 1.140 | 0 | 1.169 ± 0.109 | 576/600 |
| plane | 20 | 1e-2 | 99.8865 | 3.102 mm | +3.017 | 1.180 mm | 1.063 | 0 | 1.191 ± 0.093 | 587/600 |
| plane | 30 | 1e-3 | 99.8870 | 3.061 mm | +2.935 | 1.333 mm | 1.212 | 0 | 1.351 ± 0.112 | 399/600 |
| plane | 30 | 1e-2 | 99.8894 | 3.010 mm | +2.861 | 1.326 mm | 1.126 | 0 | 1.340 ± 0.103 | 438/600 |
| plane | 50 | 1e-3 | 99.8831 | 3.131 mm | +2.750 | 1.714 mm | 1.467 | 0 | 1.735 ± 0.161 | 9/600 |

**The schedule removes every gross miss** — nine configurations, zero slides
— and four of them clear the pre-registered > 550/600 bar against the champion.
The stage-1 "hits" column predicted this within ~0.03 mm per cell, so the
diagnosis was right: the slides were the only thing wrong with GICP at 0.1.

**Winner: raw covariances, knn 10, schedule 0.3 → 0.1** — LOO 1.171 mm, the
smallest dx spread in the table (1.033), 593/600 against the champion (the
champion itself won 593/600 against its predecessor in H14, so this is the same
size of step). Plane knn 20 eps 1e-3 is a paired tie with it (346/600 head to
head; LOO 1.151 but wider spread) and is kept as the alternate. The plane model
does not beat the raw one once the window is right; what the paper's
regularisation buys is robustness to *bad* neighbourhoods (knn 20–30 plane ≥
knn 20–30 raw), and the tight knn 10 raw scatter is already a good plane
estimate on this map's flat rack faces. knn 50 is dead for both.

**Raw score is misleading in the usual direction**: plane knn 10 has the best
raw score (99.9143) because it absorbs more of the map offset (bias +2.016 vs
+2.237) and the worse corrected error (1.251 vs 1.171) — H14's voxel lesson
again.

Single-stage 0.3 m references (`md03_*`): see the stage-2 table below.

### Stage 2 — at the winner (raw, knn 10, 0.3 → 0.1): map-cov, voxel, kernel, schedule shape

`out/gicp/s2_*.txt` and `md03_*` (`out/gicp/sweep2.sh`). Split-half here is
paired against **the winner**, not the champion.

| variant | raw score | raw e_t | fitted bias | LOO e_t | std dx | gross | held-out e_t | wins vs winner |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| winner (`sch_raw_k10`) | 99.9094 | 2.415 mm | +2.237 | 1.171 mm | 1.033 | 0 | 1.193 ± 0.115 | — |
| single stage 0.3 (`md03_raw_k10`) | 99.8802 | 3.023 mm | +1.609 | 2.446 mm | 1.974 | 0 | 2.498 ± 0.433 | 0/600 |
| single stage 0.3, knn 20 (= v2 H14) | 99.8518 | 3.803 mm | +2.596 | 2.588 mm | 1.645 | 0 | 2.621 ± 0.535 | 0/600 |
| single stage 0.3, plane knn 10 | 99.8859 | 2.899 mm | +1.777 | 2.182 mm | 1.308 | 0 | 2.211 ± 0.507 | 3/600 |
| `--map-cov global` | 99.9083 | 2.445 mm | +2.259 | 1.180 mm | 1.024 | 0 | 1.199 ± 0.115 | 248/600 |
| schedule 0.5,0.2,0.1 | 99.9091 | 2.423 mm | +2.243 | 1.171 mm | 1.026 | 0 | 1.189 ± 0.116 | 361/600 |
| schedule 0.3,0.15,0.1 | 99.9092 | 2.419 mm | +2.239 | 1.168 mm | 1.050 | 0 | 1.190 ± 0.120 | 333/600 |
| + voxel 0.03 | 99.9114 | 2.356 mm | +2.134 | 1.202 mm | 1.021 | 0 | 1.223 ± 0.115 | 188/600 |
| + voxel 0.06 | 99.9162 | 2.212 mm | +2.000 | **1.105 mm** | **0.904** | 0 | 1.122 ± 0.112 | 449/600 |
| + voxel 0.12 | **99.9278** | 1.846 mm | +1.479 | 1.291 mm | 1.116 | 0 | 1.305 ± 0.113 | 132/600 |
| + GM kernel k 0.5 | 98.8799 | 30.153 mm | −22.922 | 43.731 mm | 58.390 | 9 | 43.657 ± 3.924 | 0/600 |
| + GM kernel k 1 | 99.5278 | 12.350 mm | −4.072 | 15.949 mm | 30.988 | 2 | 15.972 ± 3.890 | 0/600 |
| + GM kernel k 2 | 99.5674 | 11.262 mm | −2.284 | 13.461 mm | 27.073 | 2 | 13.616 ± 4.235 | 0/600 |

- **A single 0.3 m stage is not the answer** (2.2–2.6 mm LOO, exactly H14's
  GICP): the wide window is needed to *reach* the basin and the tight window
  to *settle* in it. Both stages are load-bearing.
- **Schedule shape is inert** once it has a ≥ 0.3 m first stage: three-stage
  ladders are paired ties (333–361/600).
- **`--map-cov global` is a numerical tie** (248/600; the crop-edge
  neighbourhood does not matter at 25 m) but **halves refinement time**: on
  one core, 5 candidates take 27–37 s with per-crop estimation against
  13–25 s with the global slice, after a one-off 47 s estimate over the
  8.8 M-point map per worker. Keep `crop` as the default for the guard; use
  `global` for throughput.
- **Voxel repeats H14 exactly.** 0.06 m is a real improvement in the
  corrected error (1.105 vs 1.171 mm, tighter dx) but wins only 449/600 —
  below the bar, as its point-to-plane twin was (488/600). 0.12 m has the best
  *raw* score in the whole series (99.9278) and is worse after correction:
  bias absorption. Same verdict as H14: on the shelf, not adopted.
- **Robust kernels are dead for GICP** at every scale tried (0.02 in the
  offline probe, 0.5 / 1 / 2 here): the kernel down-weights exactly the
  large-residual along-aisle correspondences the wide stage exists to use,
  and the slides come back (2–9 gross misses).

### Final result

| | score | SR@fine | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| | worst |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| previous dev champion (H14, p2plane + GM + max_nn 10, bias 0.002998) | 99.9465 | 1.000 | 1.379 mm | 1.215 mm | 0.00352 deg | 0.764 mm | 0.941 mm | 3.131 mm |
| **GICP raw knn 10, 0.3 → 0.1, bias 0.002237** | **99.9535** | 1.000 | **1.155 mm** | 1.031 mm | 0.00406 deg | 0.800 mm | **0.673 mm** | 3.104 mm |

**Where the gain is.** Both are bias-corrected, so the along-aisle component
H8 worried about is the same in both (0.76 vs 0.80 mm — H8's 2.3x anisotropy
was mostly the map offset, which H12 removed). GICP's whole improvement is
**cross-aisle: \|dy\| 0.941 → 0.673 mm (−28 %)**, i.e. it sits closer to the
rack faces than point-to-plane does. That is consistent with the mechanism:
the plane-to-plane cost uses a covariance on the *scan* side too, so a scan
point's own local plane, not just the map's, decides the residual, and the
scan's rack-face planes are exactly what a single map normal fits worst.

```bash
.venv/bin/python tools/gloc_pipeline_gicp.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/gicp/final_gicp.txt \
    --workers 6 --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.3,0.1 \
    --band-weights new --gicp-cov raw --gicp-knn 10 --bias-x-m 0.002237
```

The bias here (+2.237 mm) is smaller than the point-to-plane one (+2.998 mm):
GICP's cost minimum sits closer to the ground truth before any correction,
which is also why its raw score (99.9094) already beats the champion's raw
score (99.8812) — the first refinement variant in the series to do so.

**Standing caveats.**
- H24 (parallel) moved production to `--band-z-shift --band-weights legacy
  --match-dist-m 0.3` on evidence from `scenarios/latest_scenarios`, which is
  **synthetic** and is not a validation set here (user decision, 2026-09-17;
  the GICP runs that had been started on it were killed and are not
  reported). For the record, the GICP winner under those *search* flags on
  dev (`out/gicp/bench/gicp_dev_bias.txt`, bias 0.002247): **99.9533 /
  1.159 mm**, LOO 1.176 mm against that config's 1.535 mm
  (`out/h2h/z_dev_md03_bias.txt`, 99.9411), 600/600 paired splits — the
  refinement gain is independent of the search flags.
- Runtime. The sidecar's s/scene (concurrent paired run, 6 pinned workers
  each: `gloc_v2` 11.2, `gloc_gicp` 14.0) folds in contention and each
  worker's precompute. Per stage on one core, precompute excluded
  (`tools/time_refine.py`, same 40 scans, search shared):

  | stage | gloc_v2 (p2plane + GM) | gloc_gicp | Δ |
  | --- | --- | --- | --- |
  | precompute, once per worker | 6.8 s | 6.8 s | — |
  | FFT search per scan | 7.9 s | 7.9 s | identical |
  | refine, K=5 | 32.6 s | 45.2 s | +12.5 s (x1.38) |
  | **per scan** | **40.5 s** | **53.1 s** | **+31 %** |

  Refinement is ~80 % of both pipelines' budget (five 25 m crops, each with
  a normal / covariance estimate), so the search is not the lever; the
  extra GICP cost is covariances on both clouds per crop. Levers not adopted: `--map-cov global` halves the
  refinement time (paired tie) but holds ~0.6 GB more per worker (a 6-worker
  run of it died on a 31 GB box already 22 GB busy, and `pool.map` then hung
  on the dead worker); at `--lambda 0` only `peak_rank` 0 can win the blend,
  so `--k 1` is byte-identical and 5x cheaper in refinement.
- H8's "initialisation is irrelevant, only the cost function matters" was a
  point-to-plane result. For GICP the init *is* the failure mode, and the
  cure is a window schedule, not a cost change.

### Benchmark — shipped baseline vs production vs GICP, real data only

Instrument: `tools/bench_methods.py` (clean dev) and the H18 core stress
suite (`tools/stress_suite.py`, ten degradations of the 40 real scans, one
level each; `gloc_gicp` added as a `robustness_sweep.py` preset with anchor
99.9535). Every number is from the shipped scorer via `icp_metrics.measure`.
Files: `out/gicp/bench/`, `out/stress/core/matrix_gicp.md`.

**Dev 40, clean**

| method | score | SR@fine | mean e_t | median e_t | mean e_r | worst | sec/scene\* |
| --- | --- | --- | --- | --- | --- | --- | --- |
| shipped `bl_bbs` | 97.7411 | 39/40 | (alias) | 4.45 mm | 0.1027° | 000014, 110 m | 4.2 (8 w, unpinned) |
| `gloc_v2` H14 champion | 99.9465 | 40/40 | 1.379 mm | 1.215 mm | 0.0035° | 000034, 3.1 mm | 11.2 (6 w) |
| **`gloc_gicp` H25** | **99.9535** | 40/40 | **1.155 mm** | **1.031 mm** | 0.0041° | 000032, 3.1 mm | 14.0 (6 w) |

\* sidecar wall figures; the two `gloc_*` rows are the paired concurrent run.
Precompute-free single-core cost is 40.5 vs 53.1 s per scan (+31 %), see the
runtime caveat above. The baseline's figure is its own old record and not
comparable (H16's timing methodology note).

Paired split-half, `gloc_gicp` vs `gloc_v2` (both bias-corrected, 600 seeded
20/20 splits): held-out **1.193 ± 0.115 mm vs 1.405 ± 0.108 mm, 593/600 wins**
— clears the pre-registered > 550 bar.

**Core stress suite (SR / score); Δ = GICP median e_t minus gloc_v2's**

| test | level | shipped_bbs | gloc_v2 | gloc_gicp | Δ median e_t |
| --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 s0 | 39/40 97.74 | 40/40 99.94 | 40/40 99.95 | −0.21 mm |
| 2 sector-occlusion | 90 s0 | 38/40 95.95 | 39/40 98.07 | 39/40 98.18 | −0.83 mm |
| 3 ceiling-loss | 12 | 39/40 98.96 | 38/40 96.28 | 38/40 96.45 | −0.27 mm |
| 4 floor-loss | 4 | 39/40 97.72 | 40/40 99.95 | 40/40 99.95 | −0.09 mm |
| 5 far-clip | 20 | 37/40 93.57 | 35/40 89.70 | 35/40 89.71 | −0.20 mm |
| 6 near-clip | 4 | 38/40 95.84 | 40/40 99.93 | 40/40 99.94 | −0.14 mm |
| 7 ring-decimate | 2 | 39/40 97.73 | 39/40 97.97 | 39/40 98.19 | −0.17 mm |
| 8 az-decimate | 2 | 39/40 97.74 | 40/40 99.94 | 40/40 99.95 | −0.06 mm |
| 9 compound | 0.20:90 s0 | 40/40 99.47 | 39/40 97.94 | 39/40 98.18 | −0.27 mm |
| 10 range-noise | 0.010 s0 | 40/40 99.49 | 40/40 99.95 | 40/40 99.95 | −0.31 mm |

Recovered / newly-lost vs `gloc_v2`, summed over the suite: `shipped_bbs`
+6/−8, **`gloc_gicp` +0/−0**.

**Reading.**
- **Same scenarios hit and missed in all ten tests** (+0/−0). Every miss the
  two `gloc_*` pipelines share is a search failure (the FFT peak is a wrong
  bay — tests 2, 3, 5, 7, 9), which refinement cannot touch; the search half
  of `gloc_gicp` is `gloc_v2`'s byte-for-byte. GICP changes accuracy, not
  recall.
- **On every test GICP is more accurate**, 10/10, by 0.06–0.83 mm median
  and 0.01–0.24 score; the largest gain is under sector occlusion (2.23 →
  1.40 mm), where half the scan is gone and the plane-to-plane cost makes
  better use of what remains.
- **No degradation exposes a GICP weakness**: the schedule's 0.3 m stage is
  what protects it, and it held under 30 % dropout, 1 cm range noise and
  2x decimation. The window-schedule failure mode (parked at the init) did
  not recur in any of the 400 degraded scenarios.
- The shipped baseline's better recall on far-clip / ceiling-loss (+2 each)
  is H18's known K=5-vs-K=1 aliasing effect, unchanged here.

**Verdict.** On real data (clean + 10 degradations), `gloc_gicp` is at least
as good as the production pipeline on every row and better on accuracy on
every row, for +26 % wall time. Not yet adopted as production — that is the
team's call; the remaining unknown is the eval sensor, which no dev set
resolves.

### Addendum — the synthetic 300 (`scenarios/latest_scenarios`), on explicit request

Run only because the team asked for the comparison; the set is synthetic
(−50 mm along-ray shrink, 35 mm noise, 92 mm median residual) and nothing is
tuned or adopted from it. Reference rows are the existing ones, not re-run.
`out/gicp/synth300/`, table by `tools/bench_methods.py`.

| method | score | SR@fine | median e_t, hits |
| --- | --- | --- | --- |
| shipped `bl_bbs` | 86.65 | 252/300 | 26.2 mm |
| `gloc_v2` H14 champion (new bands, match 0.1, bias) | 75.31 | 216/300 | 114 mm |
| `gloc_v2` H24 config (z-shift, legacy, match 0.3) | **97.25** | 293/300 | **23.0 mm** |
| `gloc_gicp` H25 as-is (new bands, 0.3→0.1, bias) | 74.82 | 216/300 | 138 mm |
| `gloc_gicp`, H24 flags, 0.3→0.1 | 93.52 | 293/300 | 138 mm |
| `gloc_gicp`, H24 flags, 0.5→0.3 | 96.70 | 293/300 | 36.3 mm |

- Recall is the search's, as on dev: each GICP row matches its point-to-plane
  twin's SR exactly.
- **On this sensor model GICP is less accurate than point-to-plane + GM.** A
  0.1 m final window leaves a third of the shrunk scan outside it and GICP
  parks ~138 mm off — the dev slide failure, now at the final stage. Ending
  at 0.3 m recovers to 36 mm, still 1.6x the point-to-plane row's 23 mm: with
  35 mm range noise the knn-10 covariances are noisy themselves, and the GM
  kernel that keeps point-to-plane honest is unusable with GICP (H25 stage 2).
- The dev gain therefore does not transfer to a range-biased, noisy sensor.
  If eval resembles this synthetic model rather than dev, point-to-plane +
  GM at match 0.3 is the safer refinement; if it resembles dev, GICP is
  0.2 mm better. That is the trade-off, and no dev set decides it.

## H26 — Map-agnosticism: what is hardcoded, what the map itself can tell us (2026-09-17)

**Context.** Two corrections change how H23/H24 should be read, then a new
direction. Full design in [`MAP_AGNOSTIC.md`](MAP_AGNOSTIC.md).

1. **`scenarios/latest_scenarios` is synthetic and unrepresentative** (team's
   statement, 2026-09-17). It remains a smoke test only. The **z-frame band
   fix (H24) stands** — it is a real bug in the stock code, visible on dev with
   the stock weights (+1.7492) and found independently by a second team. The
   **match-distance 0.3 recommendation is withdrawn**: its only support was
   that set's artificial −50 mm range bias. Production recommendation reverts
   to **match 0.1** (dev 99.9464 with z-shift + legacy weights + bias 0.002999).
2. **The eval may be a different building and a different rig.** `RULES.md`:
   "would this still work if the eval set were regenerated from a fresh seed
   tomorrow?" That is now the bar for every constant.

### Hardcoded assumptions, ranked by damage on a new map / rig

| constant | value | on a new map / rig | derivable at runtime? |
| --- | --- | --- | --- |
| `SENSOR_HEIGHT_M` | 1.0 (not in `calib.json`) | **fatal** if the rig differs — band shift and ICP `init_z` both wrong | **yes, from the scan**: floor-plane RANSAC on downward beams → **0.995 ± 0.001 m** on 4 dev scans, tilt 0.01° |
| band edges | fixed fractions of z-extent | degrades | **yes, from the map z-histogram** (below) |
| band weights | `[1,1,1,2,2]` | degrades | yes, from per-band BEV statistics (below) |
| `BIAS_X_M` | 0.002999 | **wrong on any other map**, no GT to re-fit | no — ship 0 |
| query-extent cap | `min(75, min(L,W)/2.5)` | breaks with another lidar | yes, `calib.json` `lidar.range_max_m` |
| `NMS_RADIUS_M` | 2.5 | degrades | yes, from BEV autocorrelation periods |
| crop / match / nn / GM | 25 / 0.1 / 10 / 0.02 | degrades; match must exceed the scan-to-map residual | match from the first ICP pass's residual; others leave |
| whole-map FFT | one map-sized grid per band per heading | ~3 min/scenario on a 1 km map | coarse-to-fine + Fourier band batching |
| floor at map z ≈ 0 | implicit | degrades if the map's z origin differs | yes, map floor plane |

### Measurements that make the precompute concrete

**Map z-histogram** (0.25 m bins, 8.8M points): floor spike 0–0.25 (1.23M),
shelf levels at 1.5–1.75 / 3.0–3.25 / 4.5–4.75 / 6.0–6.25, ceiling structure
11.0–11.5 (0.74M), roof deck 11.75–12.0 (**3.0M, 34 % of all points**).
Troughs at 2.75–3.0, 3.75–4.0, 5.25–6.0 and 6.5–10 m. Band edges can be read
off this without any fixed fraction.

**Per-band discriminativeness** (current five bands, 0.25 m BEV):

| band | occupancy | block-CV (5 m blocks) | ACF peak / sidelobe |
| --- | --- | --- | --- |
| floor | 97.3 % | 0.02 | 2.63 |
| low rack | 19.5 % | 0.40 | 1.42 |
| high rack | 10.3 % | 0.66 | 1.31 |
| lower ceiling | 3.3 % | **1.50** | 1.55 |
| roof deck | 99.5 % | 0.02 | 1.65 |

Floor and roof are spatially uniform — their BEV is the building footprint —
which is why `[1,1,1,2,2]` and `[1,2,2,1,1]` both scored the same once the
frame was right: the weight on those two bands barely matters. The information
is in the three middle bands, most of all the sparse structure above the racks.
Candidate rule to test: weights ∝ block-CV, clipped to [0.25, 2].

**Structural periods** (high-rack band autocorrelation): **22.2 m and 10.2 m
along x**, **1.3 m along y**. The self-repetition that produces our aliases is
~22 m, not the "5 m rack pitch" of earlier notes.

**Sensor height from the scan alone**: 0.994 / 0.996 / 0.995 / 0.995 m on
000000 / 000014 / 000024 / 000031 (RANSAC, 3 cm threshold, 3.6k–6.8k
inliers), plane tilt ≤ 0.01°. The constant is not needed.

### Direction

One precompute pass per map (`tools/map_precompute.py` → MD5-guarded profile:
floor/ceiling, histogram bands, block-CV weights, periods → NMS/K, lidar
range) plus per-scan self-calibration (sensor height; post-ICP range bias /
match distance), read by a new `tools/gloc_pipeline_v3.py` behind flags that
default off. Coarse-to-fine search for large maps. Descriptor-based search
databases (FPFH, Scan Context, landmark detectors) are ruled out for a
deliberately self-similar building — see `MAP_AGNOSTIC.md` §5.

Validation without a second real map: transform the dev map (rotate 90°,
translate, **+0.7 m in z**) with the GT transformed alongside; tile it 2 × 2;
shift every scan −0.3 m to fake a different rig. All GT-exact.

### Implementation (same day) — three new files, nothing existing touched

- `tools/map_precompute.py` — one pass per map (~30 s) → `map/<stem>.profile.json`,
  MD5-guarded: floor/ceiling planes (RANSAC; dev floor at **+0.005 m**, ceiling
  11.91), 5 cm z-histogram, histogram-derived bands, per-band occupancy /
  block-CV / ACF ratio for both the stock and the derived bands, block-CV
  weights (clip [0.25, 2], Σ = 7), 1-D ACF periods, NMS radius, K suggestion.
  The trough rule had to be rewritten once: "below 30 % of the adjacent peak"
  on a 5 cm histogram finds nothing (bin-to-bin wiggle is ~0.9); the working
  rule is peak-pair minima — prominent peaks first (prominence ≥ 0.5 × height,
  histogram zero-padded so the floor spike counts), a cut wherever the minimum
  between two consecutive peaks is < 0.5 × the lower peak, placed at the
  centre of the flat run (the empty air between rack levels is a plateau, not
  a V). Dev map → 7 bands: floor / 1.06–2.76 / 2.76–4.36 / 4.36–8.11 /
  8.11–10.76 / 10.76–11.66 / roof. Stock-band CV weights come out
  `[0.573, 0.908, 1.51, 3.436, 0.573]`. Periods (1-D marginal ACF, high-rack
  band): 19.25 / 24.0 / 43.25 m and 5.0 / 10.25 / 15.25 m → `nms_radius_m`
  1.5, `k_suggested` 10 (raw count 80; neither flag evaluated yet).
- `tools/gloc_pipeline_v3.py` — v2 plus, all default-off: `--profile` (+
  `--profile-bands auto|stock`, `--band-weights profile`, `--profile-nms`,
  `--profile-k`), `--auto-sensor-height` with `--z-source fixed|floor|icp`,
  `--range-from-calib`, `--batch-bands`, `--coarse-to-fine N`
  (`--coarse-per-heading M`), and a `--match-dist-m 0.3,0.1` ICP window
  schedule. The floor fit is deterministic (lowest 2 cm slab with ≥ 20 % of
  the densest slab's count, two least-squares refits; guard = ≥ 300 inliers
  and |n_z| ≥ 0.98 — an inlier *fraction* guard was tried first and rejected 9
  of 40 rig-shifted scans whose heights were correct, because the fraction of
  below-sensor returns that are floor depends on the rig height itself).
  Coarse-to-fine re-scores candidates *exactly* (direct sum of the demeaned map
  grid over the query's occupied cells; max |diff| vs the FFT surface
  1.2e-4), so it can be byte-identical to the full search.
- `tools/make_variant_map.py` — `--rotate-deg/--translate`, `--tile RxC`,
  `--rig-dz` (also moves GT tz, since e_t is 3-D). `out/variants/rig`
  (scans −0.3 m, GT tz 1.3) and `out/variants/rot90` (map + GT rotated 90°,
  moved +300/+200/**+0.7 m**) built; the 2×2 tile (35 M points) not yet run.

### Results (production ICP flags, bias 0, dev reference 99.8811 / 40 / 3.244 mm)

| set | config | score | SR | mean e_t | note |
| --- | --- | --- | --- | --- | --- |
| dev | v3, every add-on off | 99.8811 | 40/40 | 3.244 | **byte-identical to v2** (twice, before and after the schedule edit) |
| dev | `--batch-bands` | 99.8811 | 40/40 | 3.244 | byte-identical; search 6.4 → 4.6 s |
| dev | `--coarse-to-fine 60` | 99.8811 | 40/40 | 3.244 | **byte-identical**; search 6.4 → 2.3 s on this 161 × 98 m map, coarse grid 162 × 99 |
| dev | `--match-dist-m 0.3,0.1` | 99.8805 | 40/40 | 3.266 | neutral |
| dev | `--profile-bands stock --band-weights profile` | 99.8817 | 40/40 | 3.233 | CV weights ≈ stock weights on the real map |
| dev | `--profile-bands auto` (7 bands) + CV weights | 99.6550 | 40/40 | 9.701 | 000020 slips 263 mm: peak one cell off, 0.1 m window cannot recover |
| dev | same + `0.3,0.1` schedule | 99.8809 | 40/40 | 3.253 | slip gone; derived bands neutral |
| dev | `--auto-sensor-height --z-source floor` (no profile) | 99.7663 | 40/40 | 6.524 | fit 0.9945 m; map floor sits at +0.005 → 5.5 mm z error |
| dev | `--auto-sensor-height --z-source icp` | 99.8590 | 40/40 | 3.877 | ICP's own z is ~2 mm off |
| dev | profile (stock) + `--auto-sensor-height --z-source floor` | 99.8795 | 40/40 | 3.294 | z residual 0.6 mm: **height measured, nothing assumed** |
| dev | everything on (profile stock + CV weights, auto height, batch, c2f 60, calib range, schedule) | 99.8789 | 40/40 | 3.312 | full stack, 16 s/scenario at 5 workers |
| rig −0.3 m | v3 off (= v2) | **89.4941** | 40/40 | 300.0 | hardcoded z: every scenario 300 mm out |
| rig −0.3 m | `--auto-sensor-height --z-source floor` | 99.7679 | 40/40 | 6.480 | fits 1.294 ± 0.001, 0 fallbacks; equals dev's same-config 99.7663 |
| rot90 +0.7 m | v3 off (= v2) | **75.4574** | **0/40** | 701.0 | z off by 0.70 m; x/y still found |
| rot90 +0.7 m | profile + auto height (window 0.1) | 99.4792 | 40/40 | 14.707 | two ICP slips (000012 −0.268 y, 000037 −0.196 x): the one-cell-off mode again |
| rot90 +0.7 m | same + `0.3,0.1` schedule | **99.8792** | 40/40 | 3.306 | equals dev's same-config 99.8795 — frame, floor and rig all derived |

### What this establishes

- Every hardcoded item in the audit table that said "derivable" now is, behind
  a flag, with dev byte-identity when off. The two tests that today's v2
  fails outright (rig height, map z origin) pass with the add-ons at dev's
  own accuracy.
- The derived quantities are *neutral* on dev, not better: block-CV weights ≈
  stock weights, 7 histogram bands ≈ 5 fixed-fraction bands. That is the
  expected result on the map the constants were tuned for; the point is that
  they exist without the map.
- **The ICP window schedule is not optional once the search grid moves.** A
  peak one BEV cell (0.25 m) off — seen twice on the rotated map and once with
  the 7-band split — leaves a 0.1 m window stranded (fitness 0.39 vs 0.90).
  `0.3,0.1` costs 0.0006 on dev and removes the mode. Same lesson as H25's
  GICP schedule.
- Floor fit + map floor_z beats ICP's own z (0.6 mm vs 2 mm residual).
- Per-run ledger (file names, exact flags), the full dev profile, the
  per-scan height fits and the search timings are in `docs/MAP_AGNOSTIC.md`
  §7.1–7.4; raw outputs under `out/v3/`, variants under `out/variants/`.
- Not done: `--profile-nms` / `--profile-k` evaluation; the 2×2 tiled map;
  the post-ICP residual → match window (§3.2); the stress suite on v3 (v3
  with flags off is v2, so nothing regresses until a flag is turned on).


## H27 — GICP pipeline: the bottleneck, exact speed-ups (7.6×), and the map-agnostic add-ons (2026-09-17)

**Files.** New `tools/gloc_pipeline_gicp_v2.py` = `tools/gloc_pipeline_gicp.py`
(H25) + default-off flags; **byte-identical to it with every flag off**
(`out/gicp_v2/off.txt` ≡ `out/gicp/sch_raw_k10.txt`, checked twice). One
field added to `tools/map_precompute.py` (`nn_spacing_m`). Nothing else
touched: `git diff HEAD -- baselines tools/gloc_pipeline.py` empty, v2 carries
only its H24 flag, `gloc_pipeline_gicp.py` / `_v3.py` unmodified.

### Where the time went (one core, threads pinned, `scenarios/dev/A/000000`)

Production config: K = 5, crop 25 m, raw KNN-10 covariances, schedule 0.3 → 0.1.

| stage | per call | × per scan | per scan | share |
| --- | --- | --- | --- | --- |
| FFT search, 120 headings × 5 bands | 4.9–6.1 s | 1 | ~6 s | 21 % |
| scan covariances (57k points) | 0.06–0.09 s | 1 | 0.1 s | — |
| crop mask over 8.8 M points | 0.13 s | 5 | 0.7 s | 2 % |
| **covariances on the crop (0.82–1.04 M points, KNN 10)** | 1.25 s quiet, 2.5–4.4 s loaded | 5 | **6–17 s** | **45 %** |
| GICP, two stages (target KD-tree ×2 + iterations) | 0.9 s quiet, 1.7–4.7 s loaded | 5 | 5–12 s | 30 % |
| worker init: map load 3.9 s, raster + FFT 1.2 s, (+47 s whole-map covariances if `--map-cov global`) | once per worker | | | |

≈ 28 s per scan single-core; 23.1 CPU-s per scan in the 4-worker run below.
Two doors closed by measurement: GICP stage 1 converges by iteration 10
(poses at 10/20/30 identical, same wall time — open3d's own convergence test
already stops it), and a scan-driven crop (map points within 0.75 m of the
scan at the init pose: 44 % of the disc, identical pose) costs 0.45 s to
select with a cKDTree, so with global covariances it gains nothing.

### The exact speed-ups

1. **`--lazy-k`.** Every log of every GICP run says "overrode the FFT argmax
   in 0": at λ = 0 the answer is always rank 0, and ranks 1–4 were 80 % of
   refinement time. Candidate *j* can only win if `fft_pct_j + λ·1 >
   best_blended`; refining in rank order and skipping the rest is exact.
   λ = 0: 160/160 skipped, byte-identical. λ = 0.3: 153/160 skipped
   (36 scans skip all four, 5 alias-prone scans refine 2–5), byte-identical
   to the full-K λ = 0.3 run — which itself equals the λ = 0 output on dev.
2. **`--map-cov global --cov-cache DIR`.** H25 showed the whole-map estimate
   is a numerical tie with per-crop estimation (99.9083 vs 99.9094, 248/600)
   but cost 47 s per worker. It is now stored once per map under
   `out/cov_cache/<md5>.raw_knn10.f32.npy` (packed float32 upper triangle,
   211 MB, ~1 s to load) and expanded to 3×3 float64 only on the crop slice.
   The float32 round-trip moved **no pose**: cache miss ≡ cache hit ≡
   in-memory `global`, byte for byte.
3. **`--batch-bands`, `--coarse-to-fine 60`** (H26's search, copied in):
   each byte-identical to the full search through GICP refinement.

**Timing, each run alone, 4 workers, dev (40 scans):**

| config | wall | s/scan | CPU-s/scan | output |
| --- | --- | --- | --- | --- |
| gicp_v2, flags off (= `gloc_pipeline_gicp.py`) | 269.5 s | 6.67 | 23.1 | ≡ reference 99.9094 |
| `--lazy-k --map-cov global --cov-cache --coarse-to-fine 60 --batch-bands` | **41.4 s** | **0.96** | **3.04** | ≡ `global` 99.9083 |

**6.5× wall, 7.6× CPU, same poses.** What is left per scan: ~2 s search
(coarse-to-fine), 0.13 s crop, ~0.9 s one GICP; the 41 s wall is now ~20 %
worker init (map load + cache load), which amortises over more scans.

### Map-agnostic add-ons on GICP (same flags and semantics as v3 / H26)

Full stack `--profile --profile-bands stock --band-weights profile
--auto-sensor-height --z-source floor --range-from-calib --band-z-shift` on
top of the fast flags, bias 0:

| set | flags off (z-shift, legacy) | agnostic stack | |
| --- | --- | --- | --- |
| dev | 99.9082 / 40 / 2.448 mm | 99.9053 / 40 / 2.531 mm | z residual + CV weights, −0.003 |
| rig −0.3 m | **89.4934** (300 mm) | **99.9052** / 40 / 2.531 mm | = dev's agnostic score |
| rot90 +0.7 m | **75.4937, 0/40** | **99.9058** / 40 / 2.517 mm | = dev's agnostic score |

2.0–3.4 s/scan at 3 workers. The profile guard did its job once on the way:
`out/variants/rig/map.pcd` is a re-written copy (different md5) and the dev
profile was refused for it until the rig map had its own.

**`--gicp-cov-radius profile` — rejected.** The idea: KNN-10 is a distance
on this map (nn spacing 0.056 m → ~0.10 m neighbourhood), so a new map
should use the distance, not the count. Implemented as
Hybrid(radius = 3 × spacing = 0.169 m, max_nn 10): **99.6504, 3 gross
misses, 0/600 split-half** vs the KNN run. A radius cap starves sparse
regions of neighbours and the degenerate covariances derail the wide stage.
If density adaptation is ever needed it has to scale the *count*, never cap
the radius. Field stays in the profile; flag stays off.

### Addendum — the same agnostic stack on both refiners (after H28's K = 3, λ = 0.3 defaults)

`--lazy-k` was also added to `gloc_pipeline_v3.py` (exact; v3 flags-off and
v3 `--lazy-k --coarse-to-fine 60 --batch-bands` both re-checked byte-identical
to the v2 reference, 10.6 → 2.8 s/scan at 3 concurrent lanes). Then the
identical agnostic stack — `--band-z-shift --profile (stock bands)
--band-weights profile --auto-sensor-height --z-source floor
--range-from-calib --match-dist-m 0.3,0.1 --coarse-to-fine 60 --batch-bands`,
crop 25 — on both pipelines, bias 0 unless stated:

| set | v3 (p2plane, GM 0.02, nn 10) | gicp_v2 (raw knn 10, cached global cov) |
| --- | --- | --- |
| dev | 99.8789 / 40 / 3.312 mm | 99.9053 / 40 / 2.531 mm |
| rig −0.3 m | 99.8789 / 40 / 3.310 mm | 99.9052 / 40 / 2.531 mm |
| rot90 +0.7 m | 99.8792 / 40 / 3.306 mm | 99.9058 / 40 / 2.517 mm |
| **dev + dev bias** (0.002999 / 0.002237), K = 3, λ = 0.3 | **99.9421** / 1.508 mm, 4.1 s/scan | **99.9474** / 1.328 mm, 2.0 s/scan |
| same pipelines, non-agnostic headline | 99.9464 (H24) | 99.9535 (H25) |

Both refiners are invariant to the rig and the map frame under the stack
(the three rows agree to ±0.001), GICP keeps its ~0.02–0.03 accuracy lead,
and the stack costs 0.004–0.006 on dev (the 0.6 mm z residual of the floor
fit plus the CV weights). `out/v3b/`, `out/bob/`.

### What is established

- The GICP pipeline's cost was 75 % avoidable at λ = 0 and ~70 % at λ = 0.3
  without changing a single pose: covariances were recomputed for the same
  map points five times per scan, and four of the five refinements could not
  affect the answer.
- `gloc_pipeline_gicp_v2.py --lazy-k --map-cov global --cov-cache out/cov_cache
  --coarse-to-fine 60 --batch-bands` is the recommended way to *run* the H25
  configuration; the reference file stays as the guard.
- Map-agnostic behaviour transfers to GICP unchanged: rig and rotated-map
  tests pass at dev accuracy.
- Not done: the stress suite (H18–H22) on gicp_v2 (flags-off is H25's file,
  so nothing regresses until a flag is on); the 2×2 tiled map; scan-driven
  crop with a cheap voxel-set selector; KD-tree reuse across schedule
  stages (not reachable from open3d's Python API).

## H28 — Compute audit: what a production scan pays for that cannot change its output (2026-09-17)

Analysis only — no run was made. Full argument with every citation in
[`docs/COMPUTE_AUDIT.md`](COMPUTE_AUDIT.md); the registry of every pipeline it
covers is [`docs/PIPELINES.md`](PIPELINES.md) (new, to be kept current).

**Budget** (`tools/time_refine.py`, one core, K=5, precompute excluded):
production v2 40.5 s per scan = search 7.9 s (19 %) + refinement 32.6 s
(81 %); GICP 53.1 s = 7.9 + 45.2. Refinement is half neighbourhood estimation
on the crop, half solver (H27, co-worker C10).

**Measured output-neutral, with a switch already built somewhere:**

| # | computed | proof | share of scan | switch |
| --- | --- | --- | --- | --- |
| 1 | refining candidates 2–5 at λ = 0 | H7, H20 byte-identity; H27 `--lazy-k` 160/160 skipped, identical | **~64 %** | `gicp_v2 --lazy-k`; `--k 1` anywhere |
| 2 | map normals / covariances re-estimated per crop, per candidate | co-worker C10 cache +0.00009; H25 `global` tie 248/600; H27 cache ≡ | ~half of refinement | `gicp_v2 --map-cov global --cov-cache`; **no p2plane version in our tree** |
| 3 | 5 inverse FFTs per heading | H26 `--batch-bands` ≡, 6.4 → 4.6 s | ~5 % | v3 / gicp_v2 |
| 4 | full-res FFT over the whole map, 120× | H26 `--coarse-to-fine 60` ≡, 6.4 → 2.3 s | ~10 % | v3 / gicp_v2 |
| 5 | per-worker precompute × N workers | co-worker C9 | ~1 s/scan at 40 scans | — |
| 6 | inert knobs: `--normal-radius`, `--gicp-epsilon` (raw), K > 5, band-weight permutations | H8, H25, H20, H14 | 0 (sweep time only) | prune from help |
| 7 | dead solver branches (`custom`, dof 3, weights, symmetric, `--icp-robust`, voxel) | H10, H11, H14 | 0 (code weight) | leave in v1 |

Items 1–4 ≈ 85–90 % of a production scan. Demonstrated, not projected: the
GICP tree runs the H25 config with all four at **0.96 s/scene sidecar /
3.04 CPU-s per scan vs 6.67 / 23.1 flags off, same poses** (H27); the
co-worker's p2plane build went 6.61 → 1.86 s/scene on items 2–5 alone.
**Gap:** for production `gloc_pipeline_v2.py` only items 3–4 have a switch
(in v3); item 1 is `--k 1`; item 2 exists only in the GICP tree and in
`../rohit-vr`.

**Needs slight experimentation** (plausible, unproven, not run): `--icp-iters
30` on p2plane / the 0.1 stage; `--nms-radius-m` at λ = 0; yaw step 3°;
coarse-to-fine with `--band-z-shift` on the shipped bias; per-worker
precompute; GICP crop radius; thread pinning; the 0.3 m stage on the p2plane
path. Cheapest test for each is in the audit §3.

**Not waste:** the GICP 0.3 m stage, knn/max_nn 10, GM 0.02, z-shift + bias,
K = 5 if λ > 0 is adopted (and `--lazy-k` keeps that cheap), crop 25.

Bookkeeping fixed in the same pass: H25's synthetic addendum was filed under
H26; `cmds.md` had two §11; `README_SOLUTION.md` §5 called v1 the main
pipeline.

### Adoption — λ = 0.3, K = 3 become the defaults (same day)

The team's question was why production still ran `--lambda 0` when H19/H20
had already found the value. Answer: λ was never adopted because clean dev
cannot show it (every λ ∈ [0, 10] with K ≥ 3 is byte-identical there), and
λ = 0 with K = 5 was left as "safest" — which is the worst of both: five
refinements per scan, four discarded (item 1 above). Adopted now, in the
code, so it cannot be forgotten again:

- `K_PEAKS = 3`, `LAMBDA = 0.3` are the defaults in `gloc_pipeline_v2.py`,
  `_v3.py`, `_gicp.py`, `_gicp_v2.py`, each with a comment block saying why
  and citing this entry; the `--k` / `--lambda` help text says the same.
  v1 keeps its old defaults (frozen history). `--lazy-k` defaults to on in
  v3 / gicp_v2 (exact at any λ, H27).
- `robustness_sweep.py` presets `gloc_v2` / `gloc_gicp` use K 3 / λ 0.3.
- `cmds.md` (header + §15), `README_SOLUTION.md`, `docs/PIPELINES.md` carry
  the rule: **never write `--lambda 0` in a new command**; it appears only in
  guard commands that reproduce pre-H28 files.
- Level-0 guards for the new defaults: `out/h28/` (v2 production flags,
  gicp, gicp_v2 fast stack) — results below.

Evidence base: H19 (λ sweep, core suite: 0.3 = +5/−0), H20 (K sweep at 0.3:
K=3 +1 over 5, K=1 −5, 5/7/10 identical), H22 (harsh suite confirmation),
H27 (`--lazy-k` at λ 0.3 skips 153/160 refinements, byte-identical).

**Level-0 guards (`out/h28/`, K 3 / λ 0.3 as defaults, nothing else changed):**

| pipeline | flags | reference (K 5 / λ 0) | result |
| --- | --- | --- | --- |
| `gloc_pipeline_v2.py` | production search + ICP flags, bias 0 | `out/h2h/z_dev_f1.txt` | **byte-identical** |
| `gloc_pipeline_gicp.py` | H25 flags, bias 0.002237 | `out/gicp/final_gicp.txt` (99.9535) | **byte-identical** |
| `gloc_pipeline_gicp_v2.py` | fast stack (`--lazy-k` default on, global + cache, batch, c2f 60), bias 0 | `out/gicp_v2/global.txt` | **byte-identical** |

The blend overrode the FFT argmax in 0/40 on each (clean dev has no alias to
overrule), which is exactly why λ could never be chosen on dev and had to be
chosen on the degraded suites. Per-scan sidecar with the new defaults:
v2 3.62 s/scene (6 workers) — was ~11 at K 5; gicp_v2 fast stack 1.04.

## H30 — Generalisation and efficiency fixes, built and smoke-checked, not yet benchmarked (2026-09-17)

**Context.** The organiser's clarification (eval on anonymous maps and rigs,
company-run, compute graded) turned `docs/SUBMISSION_PLAN.md` §2 into code:
every item that could silently cost score, time or memory on a map we have
not seen, as a default-off flag in `tools/gloc_pipeline_v3.py` and
`tools/gloc_pipeline_gicp_v2.py`. Nothing in `gloc_pipeline.py`,
`gloc_pipeline_v2.py`, `gloc_pipeline_gicp.py` or `baselines/` changed.

| fix | flag | what it removes | dev smoke (3 scans) |
| --- | --- | --- | --- |
| `T_base_lidar` never applied | `--rig-calib` | wrong frame on any rig where base ≠ lidar; output is now `T_map_base = T_map_aligned · R_g` | byte-identical (identity on dev) |
| `gravity_in_base` never used | `--gravity-align` | planar search on a tilted rig | byte-identical (gravity −z on dev); unit test: 3° roll → aligned exactly |
| extent cap `min(L,W)/2.5` (39.4 m on dev, 16 m on a 1000 × 40 m strip) | `--extent-cap min\|max\|none` | truncated search window on thin maps | not run (changes numerics) |
| private map copy per worker (24 B/pt) | `--map-cache DIR` | memory-mapped shared float64 map | byte-identical |
| linear crop over every map point per candidate | `--crop-index` | 5 m bucket index; same points, same order | identical on 4 probes and 3 scans |
| scan re-sliced into bands per heading | `--preslice-bands` | 120× band masking | byte-identical |
| p2plane map normals re-estimated per crop | `--map-normals global --normals-cache DIR` | the H27 covariance cache, for normals (rohit-vr C10: 2.92 → 1.86 s/scene) | cache miss ≡ hit; tie vs per-crop (3 scans: 3.032 vs 3.016 mm) |
| workers chosen blind | `--workers auto` | OOM on a large map: 60 % of cores bounded by MemAvailable / per-worker footprint (map copy, grids + FFTs, cache, KD-tree transient) | picked 19 on the idle box (0.42 GB/worker est., measured 1.11 GB RSS incl. shared pages) |
| threads unpinned in the company's run | in-file `os.environ.setdefault` | 3× oversubscription (H16) | — |
| no memory measurement | sidecar `peak_rss_mb_*` | the PS asks for memory | worker 1111 MB; 1755 MB during the one-off normals estimate |
| floor fit needs ≥ 300 returns within 12 m | widened fallback | fallback on a boxed-in scan | — |
| dead solver branches (H10/H11 custom solver, 3-DoF, normal-space/band weights, symmetric, IRLS) | removed from v3 | 190 lines nobody runs | byte-identical after removal |

### Full-dev identity (40 scans, K 3 / λ 0.3 / lazy-k defaults, bias 0) — `out/h30/dev/identity.txt`

`--rig-calib`, `--gravity-align`, `--map-cache`, `--crop-index`,
`--preslice-bands` and all of them together with `--coarse-to-fine 60
--batch-bands`: **byte-identical** to flags-off (99.8811 / 3.244 mm).
`--map-normals global` (with and without the rest): 99.8814 / 3.235 mm — the
expected tie, not identity; cache miss ≡ hit.

### The decision run (§3.1 of `docs/SUBMISSION_PLAN.md`): dev-hell under the identical corrected search — `out/h30/devhell/`

Both refiners with `--band-z-shift --band-weights legacy --crop-radius-m 25
--coarse-to-fine 60 --batch-bands` (+ the exact fixes), K 3, λ 0.3, bias 0,
8 workers each. v3 = point-to-plane GM 0.02 / nn 10 / match 0.1; gicp_v2 = raw
knn 10 / 0.3 → 0.1 / cached global covariances.

| set | v3 | SR | e_t mm | gicp_v2 | SR | e_t mm | Δ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01 dropout60 | 99.8814 | 1.000 | 3.22 | 99.8959 | 1.000 | 2.75 | +0.014 |
| 02 sector180 | 99.4499 | 1.000 | 15.46 | 99.6984 | 1.000 | 8.32 | +0.249 |
| 03 ceiling16 | 97.9477 | 0.975 | 117.75 | 98.1458 | 0.975 | 112.76 | +0.198 |
| 04 floor8 | 99.6346 | 1.000 | 10.25 | 99.8959 | 1.000 | 2.77 | +0.261 |
| 05 far12m | 56.7234 | 0.475 | 7163 | 56.7351 | 0.475 | 7163 | +0.012 |
| 06 near8m | 99.6602 | 1.000 | 9.54 | 99.8961 | 1.000 | 2.76 | +0.236 |
| 07 ring_decimate4 | 97.9826 | 0.975 | 116.80 | 98.1362 | 0.975 | 113.01 | +0.154 |
| 08 az_decimate4 | 99.6509 | 1.000 | 9.75 | 99.8977 | 1.000 | 2.63 | +0.247 |
| 09 noise30mm | 99.8607 | 1.000 | 3.82 | 99.8842 | 1.000 | 3.12 | +0.024 |
| 10 dropout30+sector135 | 99.3491 | 1.000 | 18.23 | 99.8666 | 1.000 | 3.47 | +0.517 |
| 11 dropout40+sector180 | 95.3290 | 0.950 | 2577 | 95.6086 | 0.950 | 2571 | +0.280 |
| 12 ring4+noise30 | 98.1202 | 0.975 | 113.56 | 98.0883 | 0.975 | 114.33 | −0.032 |
| 13 far12+sector135 | 54.6680 | 0.450 | 11816 | 54.6852 | 0.450 | 11819 | +0.017 |
| 14 dropout30+sector135+ceiling12 | 99.1951 | 1.000 | 21.40 | 99.8658 | 1.000 | 3.47 | +0.671 |
| 15 dropout40+sector180+floor8 | 94.9169 | 0.950 | 2587 | 95.5597 | 0.950 | 2572 | +0.643 |
| **mean** | **92.8246** | | | **93.0573** | | | GICP 14/15 |

- **SR@fine is identical on all 15 sets.** Every miss is a search miss; the
  refiner never changes who is found. The earlier "GICP collapses under
  structure loss" (dev-hell with the retired band hack: 89.54 vs 93.91,
  sector180 91.15) was the search confound in full.
- With the search equal, **GICP is more accurate on 14/15 sets**, most on
  the compound sets (+0.5 to +0.7 on 10, 14, 15) where p2plane's 0.1 m
  window leaves 18–21 mm on found scans and GICP's schedule leaves 3.5 mm.
  The one loss (12, −0.032) is noise-level.
- Speed at 8 workers: gicp_v2 1.00 s/scan, v3 1.24 s/scan (v3 without the
  normals cache).

**Decision (rule pre-registered in `docs/SUBMISSION_PLAN.md` §3.1): the GICP
refiner ships.** `tools/gloc_pipeline_gicp_v2.py` is now rank 1; v3 stays as
the p2plane fallback and the byte-identity anchor for the search half.

**Not run yet (needs approval, see `cmds.md` §19 and
`out/h30/run_variants.sh`):** the variant suite (`rig`, `rot90`, non-identity `T_base_lidar`,
roll, 1×8 strip, 2×2 tile, small room), and the §3.1 decision run.

## H31 — Compute under equal conditions: shipped `bl_bbs` vs our two fast stacks (2026-09-17)

**Protocol.** Idle machine (load 0.3 at start), runs strictly one at a time,
**8 workers each**, same `scenarios/dev/A` (40), same map, same scorer,
bias 0 for everyone. One RSS instrument for all rows (`tools/rss_sampler.py`:
/proc RSS of the parent and every worker every 0.5 s → peak single process,
peak sum over the tree). Threads pinned to 1 per worker for our files (they
pin themselves) and for the "pinned" baseline row; the "as shipped" baseline
row is unpinned, as the organiser runs it. The fast stacks are timed **cold**
(cache dirs emptied: the one-off whole-map covariance / normals estimate and
the map cache write are inside the number) and **warm** (second run).
Launcher: `out/h30/bench_equal.sh`; artefacts `out/h30/bench_equal/`.

| method | score | SR@fine | s/scenario (sidecar) | s/scenario (wall ÷ 40) | CPU-s/scan | peak RSS, one process | peak RSS, whole tree (8 w + parent) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| shipped `bl_bbs`, as shipped (unpinned) | 97.7411 | 0.975 | 3.89 | 3.97 | 26.1 | 907 MB | 6.3 GB |
| shipped `bl_bbs`, threads pinned | 97.7411 | 0.975 | 4.45 | 4.54 | 30.3 | 1034 MB | 7.0 GB |
| **gicp_v2 fast stack, cold** | 99.9082 | 1.000 | 1.27 | 1.36 | 3.6 | 2033 MB | 15.4 GB |
| **gicp_v2 fast stack, warm** | **99.9082** | **1.000** | **0.62** | **0.69** | **3.6** | 1177 MB | 8.8 GB |
| v3 fast stack, cold | 99.8814 | 1.000 | 1.08 | 1.15 | 2.5 | 1744 MB | 14.7 GB |
| v3 fast stack, warm | 99.8814 | 1.000 | 0.45 | 0.54 | 2.5 | 970 MB | 8.0 GB |

Guards: both baseline rows are byte-identical to `out/sub_bbs.txt`; cold ≡
warm byte-identical within each of our pairs. The mid-term table's 4.23 s
for `bl_bbs` and 2.16 s for our then-best sit between these rows (different
day, unpinned).

**Reading.**
- **Per scan we are 6–7× cheaper than the shipped baseline** (warm: 0.62 vs
  3.89 s wall, 3.6 vs 26 CPU-s) at +2.17 points and 40/40. Even cold — the
  first 40 scans of a never-seen map, one-off precompute included — we are
  3× cheaper.
- Pinning **slows the baseline** (3.89 → 4.45 s): with 8 workers on 32 cores
  its per-worker thread pools have idle cores to use. The fair CPU figure is
  the pinned one (30 CPU-s/scan); the as-shipped wall figure is what the
  organiser's machine sees. Our files pin themselves, so they never
  oversubscribe when the company runs them with many workers.
- **Memory is the same floor for everybody**: ~1 GB per process (map +
  KD-tree). Our warm tree peak (8.8 GB) vs the baseline's (6.3–7.0 GB) is the
  covariance/normals cache (24 B/point) plus the memory-mapped map counted
  once per worker by RSS even though its pages are shared. The cold peak
  (2 GB single, 15 GB tree) is the transient KD-tree of the one-off
  whole-map estimate running in all 8 workers at once — a first-run cost per
  map; on a large map `--workers auto` caps the worker count to fit it.
- v3 (p2plane) is ~30 % cheaper than GICP per scan at −0.027 on dev and
  −0.23 on dev-hell (H30); GICP is the better trade.
- Cold-to-warm delta = the per-map precompute: ~26 s (GICP) / ~25 s (v3)
  spread over 40 scans. On a larger eval set it vanishes; on a larger map it
  grows linearly with the point count and is paid once.

## H32 — Phase A of the untested-ideas plan: everything built, smoke-checked, nothing run (2026-09-18)

`docs/SUBMISSION_PLAN.md` §6 items, built as default-off flags (gicp_v2 is
the shipped file; the search-side ones are mirrored in v3). Every flag was
run on the 3-scan smoke set (`out/smoke3`); "identical" = byte-identical to
the fast stack with the flag off.

| item | flag(s) | where | smoke |
| --- | --- | --- | --- |
| 2 parent-side precompute | automatic with `--cov-cache` / `--normals-cache` | gicp_v2, v3 | cache file byte-identical to the worker-built one; poses identical; cold run now peaks at 1.9 GB in the parent once instead of 2 GB in every worker (sampler: 3 workers, tree 3.5 GB); 18 s per map |
| 4 dynamic coarse grid | `--coarse-cell auto\|<m>` (auto = max(1 m, extent/256) rounded to 0.25) | both | dev extent 161 m → 1.0 m → identical |
| 5 per-scan band re-weighting | `--band-reweight scan` (+ profile per-band point fractions) | both | runs; roof/floor multipliers 0.34–0.91 on dev scans; poses identical on 3 scans |
| 6 far-clip fallback | `--farclip-fallback` (H29 detector: < 5 % returns beyond 15 m or max range < 25 m → K 10) | gicp_v2 | never fires on dev (far fractions 0.16–0.26); identical |
| 7 hedging instrument | `--dump-candidates` (both) + `tools/hedge_eval.py` (replays fft/blend gates × weights over dumped candidates; reports fires/gains/losses per set and the clean-dev zero-fire check) | both + tool | runs on the smoke sidecars |
| 10 yaw coarse-to-fine | `--yaw-coarse-deg 6` (coarse pass at 6°, exact ±3° re-score per candidate) | both | identical on 3 scans |
| 11 alias λ | `--alias-lambda L` (+ `--alias-min-pct 0.9`): runner-up one profile period (±1.5 m) away **and** a near-tie → λ = L for that scan | gicp_v2 | first version fired on 2/3 normal scans (K 3 candidates are often a period apart); with the near-tie condition 0/3; identical |
| 12 distinctiveness prior | profile `distinct_grid` (20 m blocks; dev median 0.16, range 0.07–0.29, 66 % below 0.2) + `--distinct-lambda L --distinct-thresh 0.15` | map_precompute + gicp_v2 | runs; identical on 3 scans |
| 14 hybrid refiner | `--refine hybrid --hybrid-tau 0.8 --hybrid-nn 10 --hybrid-gm 0.02` (p2plane + GM over the schedule, GICP tight-window polish when fitness ≥ τ) | gicp_v2 | runs; 3/3 found, 2.65 mm mean on the 3 scans (different poses, as expected) |
| 15 residual-driven window | `--match-from-residual FIT,LO,HI` (stage-2 window = clip(median + 3 MAD of stage-1 NN residual, LO, HI) when stage-1 fitness ≥ FIT) + `make_variant_map.py --range-bias B` | gicp_v2 + variant tool | on dev the window comes out exactly 0.1 (lower clip binds) → identical |
| 18 tiled coarse pass | `--coarse-tile-m T` (per-tile coarse FFTs with a one-query-extent margin, core-only peaks) | gicp_v2 | 60 m and 40 m tiles: identical |

Also in the profile now: `distinct_block_m`, `distinct_grid`. All identity
guards re-checked after the edits: gicp_v2 flags-off ≡ H25 file; v3
flags-off ≡ v2; both fast stacks ≡ their earlier outputs.

**Phase B (runs, each on approval; order and decision rules in
`docs/SUBMISSION_PLAN.md` §6):** variants → extent cap → dynamic grid on
strip/tile → v3 schedule on dev-hell → band re-weighting → far-clip gates →
alias λ → residual window + range-bias variant → hedge dump/eval → profile
bands/weights/nms/k → GICP crop → distinct/hybrid/yaw/tile.

## H33 — rohit-vr "final" vs our gicp_v2 on 5 scans per degraded set; the coarse-to-fine recall bug; the freeze (2026-09-18)

**Comparison.** His 2026-09-18 final (`bl_bbs/run.py`: GICP KNN 20, single
gate 0.20 m, scan voxel 0.12 m, yaw 1.5°, K = 1, no bias, fixed sensor
height, "auto-cal" ratios that reproduce his dev constants) vs our gicp_v2
fast stack (KNN 10, 0.3→0.1, K 3 / λ 0.3, coarse-to-fine 60, bias 0). First
five scenarios of every dev-hell (15) and dev-stress (16) set, 8 workers
each, GT-exact. Scores below are the 5-scan set scored against the 40-line
GT, ×8 to put them on the usual scale (one miss costs 14 points here).
Raw tables: `out/h33/{rohit,gicp_v2}/results.tsv`.

| dev-hell set | rohit | SR | e_t mm | ours (c2f) | SR | e_t mm |
| --- | --- | --- | --- | --- | --- | --- |
| 01 dropout60 | 99.91 | 5/5 | 2.1 | 99.93 | 5/5 | 1.9 |
| 02 sector180 | 99.86 | 5/5 | 3.5 | 99.87 | 5/5 | 3.5 |
| 03 ceiling16 | 99.91 | 5/5 | 2.0 | 99.92 | 5/5 | 2.1 |
| 04 floor8 | 99.91 | 5/5 | 2.2 | 99.93 | 5/5 | 2.0 |
| **05 far12m** | **85.93** | **4/5** | 4482 | **65.95** | **3/5** | 9300 |
| 06 near8m | 99.83 | 5/5 | 4.3 | 99.90 | 5/5 | 2.7 |
| 07 ring_decimate4 | 99.74 | 5/5 | 6.0 | 99.91 | 5/5 | 2.1 |
| 08 az_decimate4 | 99.91 | 5/5 | 2.0 | 99.92 | 5/5 | 1.9 |
| 09 noise30mm | 99.94 | 5/5 | 1.8 | 99.92 | 5/5 | 2.2 |
| 10 dropout30+sector135 | 99.88 | 5/5 | 3.0 | 99.88 | 5/5 | 3.1 |
| 11 dropout40+sector180 | 99.84 | 5/5 | 4.1 | 99.85 | 5/5 | 3.9 |
| 12 ring4+noise30 | 99.75 | 5/5 | 6.3 | 99.89 | 5/5 | 2.5 |
| **13 far12+sector135** | **85.88** | **4/5** | 4483 | **65.92** | **3/5** | 9301 |
| 14 dropout30+sector135+ceiling12 | 99.89 | 5/5 | 2.9 | 99.89 | 5/5 | 3.0 |
| 15 dropout40+sector180+floor8 | 99.80 | 5/5 | 5.0 | 99.83 | 5/5 | 4.3 |
| dev-stress, all 16 sets | 99.88–99.94 | 5/5 each | 1.9–3.3 | 99.89–99.94 | 5/5 each | 1.7–3.1 |

Mean over the 31 sets: 98.98 (his) vs 97.72 (ours with c2f). 29/31 sets
identical SR; ours more accurate on found scans on 27/31 sets (ring-decimate
6.0 → 2.1 mm), his on 4 (noise 30 mm, near 4 m); 2.58 vs 1.69 s/scan. **The
whole gap is scan 000004 of the two far-clip sets, which he finds and we
did not.**

**Root cause — coarse-to-fine loses weak peaks.** Probes on `05_far12m`
(5 scans, `out/h33/probe/`): our full-resolution search finds 4/5 like his
(`full`, `--lambda 0`, `--k 1` all 4/5); `--coarse-to-fine 60` finds 3/5,
and so do 200 candidates / 30 per heading and a 0.5 m coarse cell. The
candidate dump (`out/h33/one/`) shows why: at 1.0 m the far-clipped scan's
true peak (heading 0.674 rad) is not among the strongest coarse candidates —
the 180°-flipped heading's peaks outrank it at coarse resolution — so it is
never re-scored. Guaranteeing every heading's top 2 (`--coarse-to-fine 240
--coarse-per-heading 2`) recovers 4/5 but costs as much as the full search.
On clean dev the coarse pass is byte-identical; on damaged scans it is not
exact. **The final configuration drops coarse-to-fine**: full 0.25 m search
with `--batch-bands` (dev 0.95 s/scan at 8 workers vs 0.62 with c2f). c2f
stays as an option for maps too large for a whole-map FFT, with this
caveat. (H30's dev-hell numbers for both refiners were taken with c2f on;
the refiner ranking there is unaffected — same search, same misses.)

**His two other differences, tested with the full search (dev 40 + the two
far-clip sets):**

| config | dev score | dev s/scan | far12m | far12+sector |
| --- | --- | --- | --- | --- |
| ours, full search | 99.9082 | 0.95 | 4/5 | 4/5 |
| + yaw 1.5° (`--yaw-step-deg 1.5`, new flag) | 99.9081 | 1.42 | 4/5 | 4/5 |
| + his refiner (KNN 20, gate 0.2, voxel 0.12) | 99.9085 | 0.83 | 4/5 | 4/5 |

Neither adopted: yaw 1.5° buys nothing for +50 % search time; his refiner's
+0.0003 raw is the voxel/bias-absorption effect H25 measured as worse after
correction (132/600 split-half), and on the 155 degraded scans his found-scan
accuracy was below ours on 27/31 sets. Also not adopted from his: K = 1 (our
K 3 / λ 0.3 is stress-suite evidence he does not have), fixed sensor height
(fails the rig test), area guard (our c2f/tiles serve big maps without
losing 0.25 m accuracy). Already shared: normals/covariance caches,
per-worker FFTs, bias 0.

### The frozen pipelines (no pipeline-file edits after this point)

`out/final/FROZEN_MD5.txt` holds the two file hashes;
`out/final/{gicp_v2,v3}_dev.txt` (+ sidecars) are the guard submissions.
Flags-off identity re-checked for both files after the last edit.

| pipeline | dev (bias 0) | SR | mean e_t | s/scan (8 w) | RSS/worker |
| --- | --- | --- | --- | --- | --- |
| **gicp_v2 final (submission)** | **99.9053** | 40/40 | 2.53 mm | 0.96 | 1295 MB |
| v3 final (fallback) | 99.8787 | 40/40 | 3.32 mm | 0.78 | 1111 MB |

**Cold vs warm, final commands (idle box, 8 workers, one at a time, one
RSS instrument; `out/final/coldwarm/`).** Cold = no profile, no map cache,
no covariance/normals cache on disk; the parent builds them once before the
workers start. Warm = second run.

| | wall total | wall/scan | of which one-off per map | peak RSS 1 process | tree |
| --- | --- | --- | --- | --- | --- |
| map profile (`map_precompute.py`, once per map) | 10.1 s | — | 10.1 s | 1189 MB | — |
| gicp final, cold | 55.4 s | 1.39 | 20.8 s covariances + ~5 s map cache | 1874 MB (parent, during the estimate) | 8.9 GB |
| gicp final, warm | 39.0 s | **0.97** | 0 | 1296 MB | 8.9 GB |
| p2plane final, cold | 50.9 s | 1.27 | 21.1 s normals + ~5 s map cache | 2064 MB (parent) | 8.2 GB |
| p2plane final, warm | 33.4 s | **0.83** | 0 | 1025 MB | 8.3 GB |

Cold ≡ warm byte-for-byte for both; both ≡ the frozen guards. Total one-off
cost on a never-seen map ≈ 10 s profile + 21 s cache + 5 s map cache ≈ 36 s,
paid once, in the parent (workers never duplicate it).

**Distinct final files.** To leave no doubt which files are the submission,
byte-identical copies of the two frozen pipelines exist as
`tools/final_gicp_pipeline.py` (submission) and
`tools/final_p2plane_pipeline.py` (fallback); all four hashes are in
`out/final/FROZEN_MD5.txt`.

Common flags: `--band-z-shift --profile <map>.profile.json --profile-bands stock
--band-weights profile --auto-sensor-height --z-source floor --range-from-calib
--rig-calib --gravity-align --crop-radius-m 25 --match-dist-m 0.3,0.1
--batch-bands --crop-index --preslice-bands --map-cache out/map_cache`
(K 3, λ 0.3, lazy-K defaults; no coarse-to-fine). gicp_v2 adds `--gicp-cov raw
--gicp-knn 10 --map-cov global --cov-cache out/cov_cache`; v3 adds
`--normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --map-normals global
--normals-cache out/normals_cache`. Profile: `tools/map_precompute.py` once
per map. Bias 0.

## H34 — dev-hell, 15 scans per set: shipped `bl_bbs` vs final GICP vs final point-to-plane (2026-09-18)

First 15 scenario ids of every dev-hell set (15 × 15 = 225 scans per
method), GT `scenarios/dev/gt/A.txt`, bias 0, the two frozen final commands
(`cmds.md` §22) and the shipped baseline as delivered. Five lanes at once
(3 × 5 workers for the baseline, 4 + 3 for ours; 22 workers), ~12 min.
Artefacts `out/h34/`. e_t = mean on found scans, mm.

| set | bbs | SR | e_t | **GICP final** | SR | e_t | p2plane final | SR | e_t | missed ids (last 2 digits) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 01 dropout60 | 95.12 | 14/15 | 4.9 | 99.91 | 15/15 | 2.4 | 99.90 | 15/15 | 2.6 | bbs 14 |
| 02 sector180 | 92.85 | 13/15 | 6.8 | 99.84 | 15/15 | 4.4 | 99.82 | 15/15 | 5.0 | bbs 06, 14 |
| 03 ceiling16 | 95.09 | 14/15 | 5.0 | 99.91 | 15/15 | 2.4 | 99.89 | 15/15 | 3.1 | bbs 06 |
| 04 floor8 | 95.08 | 14/15 | 5.2 | 99.79 | 15/15 | 5.7 | 99.79 | 15/15 | 6.0 | bbs 14 |
| 05 far12m | 56.57 | 7/15 | 2.5 | 72.61 | 10/15 | 2.3 | 72.59 | 10/15 | 2.9 | bbs 02 04 05 06 07 08 12 14 · ours 02 05 06 07 12 |
| 06 near8m | 89.73 | 14/15 | 145.7 | 99.89 | 15/15 | 3.1 | 99.88 | 15/15 | 3.2 | bbs 14 |
| 07 ring_decimate4 | 90.41 | 13/15 | 6.0 | 99.88 | 15/15 | 3.2 | 99.89 | 15/15 | 2.9 | bbs 05, 14 |
| 08 az_decimate4 | 99.80 | 15/15 | 4.5 | 99.91 | 15/15 | 2.2 | 99.90 | 15/15 | 2.8 | — |
| 09 noise30mm | 99.79 | 15/15 | 4.8 | 99.91 | 15/15 | 2.6 | 99.89 | 15/15 | 3.1 | — |
| 10 dropout30+sector135 | 95.04 | 14/15 | 6.0 | 99.86 | 15/15 | 3.5 | 99.84 | 15/15 | 4.4 | bbs 14 |
| 11 dropout40+sector180 | 88.27 | 12/15 | 6.8 | 99.86 | 15/15 | 3.6 | 99.84 | 15/15 | 4.4 | bbs 06 10 14 |
| 12 ring4+noise30 | 90.42 | 13/15 | 6.4 | 99.82 | 15/15 | 4.7 | 99.89 | 15/15 | 2.9 | bbs 05, 14 |
| 13 far12+sector135 | 40.49 | 4/15 | 4.5 | 58.60 | 7/15 | 3.4 | 58.58 | 7/15 | 3.9 | bbs 11 ids · ours 02 05 06 07 08 09 12 14 |
| 14 dropout30+sector135+ceiling12 | 90.31 | 13/15 | 6.2 | 99.87 | 15/15 | 3.5 | 99.83 | 15/15 | 4.5 | bbs 11, 13 |
| 15 dropout40+sector180+floor8 | 88.01 | 12/15 | 10.9 | 99.74 | 15/15 | 6.9 | 99.73 | 15/15 | 7.4 | bbs 06 10 14 |
| **mean, 225 scans** | **87.13** | 187/225 | | **95.29** | **212/225** | | **95.28** | 212/225 | | sets won: GICP 13, p2plane 2, bbs 0 |

**Misses.** bbs 38, GICP 13, p2plane 13. Missed by all three: 12 (all in the
two far-clip sets). Missed only by bbs: 26 (scan 14 in eight sets, 06 in
four — the sector-occlusion and compound sets it cannot handle). Missed only
by one of ours: 0 — the two finals find exactly the same 212 scans. Outside
far-clip, **ours are 13/15 on every set; the baseline drops 1–3 scans per
set** and, when it does find near-clipped scans (06), lands 146 mm off.

**Accuracy on found scans.** GICP ≤ p2plane on 13/15 sets (2.2–6.9 mm vs
2.6–7.4 mm); p2plane wins 07 and 12 (ring-decimated scans, 2.9 vs 3.2 / 4.7
mm). Both are 1.5–2× more accurate than the baseline on every set, and the
baseline's single-window ICP shows the one-cell-off slide (near8m 146 mm).

**Timing under this concurrency** (22 workers, so not the idle-box
figures of H31): bbs 11.9 s/scan at 5 w (53 CPU-s/scan, unpinned), GICP
3.2 s/scan at 4 w (10.1 CPU-s), p2plane 3.5 s/scan at 3 w (8.4 CPU-s); peak
RSS 1105 / 1111 / 1110 MB per process. The idle-box ratio (H31: 26 vs 3.6
vs 2.5 CPU-s/scan) is the clean number.

**The five deal-breaker conditions** (largest spread between the three
methods; e_t = mean on found scans; s/scan = wall per scan from each
method's sidecar in this concurrent run — bbs 5 workers unpinned, GICP 4,
p2plane 3, 22 workers busy on the box; CPU-s/scan in brackets):

| condition (what it imitates) | bbs | found | s/scan | GICP final | found | s/scan | p2plane final | found | s/scan | spread |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 13 far-clip 12 m + 135° occlusion (fog + a forklift beside the robot) | 40.49 | 4/15 | 13.7 (60.5) | **58.60** (3.4 mm) | 7/15 | 4.4 (14.7) | 58.58 (3.9 mm) | 7/15 | 3.2 (7.3) | 18.1 |
| 05 far-clip 12 m (fog / low reflectivity) | 56.57 | 7/15 | 8.5 (39.3) | **72.61** (2.3 mm) | 10/15 | 3.2 (9.5) | 72.59 (2.9 mm) | 10/15 | 3.7 (9.1) | 16.0 |
| 15 dropout 40 % + 180° occlusion + floor loss | 88.01 (10.9 mm) | 12/15 | 5.0 (23.9) | **99.74** (6.9 mm) | 15/15 | 2.5 (7.4) | 99.73 (7.4 mm) | 15/15 | 2.6 (6.2) | 11.7 |
| 11 dropout 40 % + 180° occlusion | 88.27 (6.8 mm) | 12/15 | 12.6 (56.8) | **99.86** (3.6 mm) | 15/15 | 2.2 (6.6) | 99.84 (4.4 mm) | 15/15 | 4.9 (12.4) | 11.6 |
| 06 near-clip 8 m (boxed in by objects not in the map) | 89.73 (145.7 mm) | 14/15 | 12.5 (57.6) | **99.89** (3.1 mm) | 15/15 | 3.4 (10.0) | 99.88 (3.2 mm) | 15/15 | 4.4 (10.9) | 10.2 |

The per-scan times swing with what was running alongside (the three bbs
lanes finished at different moments); the idle-box reference is H31
(bbs 3.89 / GICP 0.62–0.97 / p2plane 0.45–0.83 s/scan at 8 workers). The
far-clip sets are the slowest for every method because K candidates are
all refined (lazy-K cannot skip when the blend is close).

Between the two finals the largest gaps are the opposite way and tiny: 12
ring-decimate + noise, p2plane 99.89 (2.9 mm) vs GICP 99.82 (4.7 mm); 07
ring-decimate, p2plane 99.89 (2.9) vs 99.88 (3.2) — the decimated scans
suit the point-to-plane normals; everywhere else GICP is 0.2–0.9 mm tighter.

**Reading.** With the full search (H33 removed coarse-to-fine) the two
finals are search-identical on damaged data — same 13 misses, all far-clip
— and differ only in refinement accuracy, where GICP keeps its H30 lead by
0.2–0.9 mm on 13/15 sets. Far-clip remains the one family where all three
fail (10/15 and 7/15 found; the baseline 7/15 and 4/15). Against the
shipped baseline the finals are +8.2 points on this pack, +25 recovered
scans out of 38, at a quarter of the CPU.

## H35 — 100 fresh SYNTHETIC poses (our v2 surfel renderer), three methods (2026-09-18)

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

## H36 — Wrapper-level additions after the freeze: sensor self-calibration (adopted), hedging (dead), extent cap (not adopted) (2026-09-18)

Pipeline files untouched throughout (`md5sum -c out/final/FROZEN_MD5.txt`).

### A. Sensor self-calibration — `tools/sensor_selfcal.py` + `submit.py` (ADOPTED as the entry point)

**Why.** The dev "bias" (map frame vs GT frame) cannot be learned on the eval
set — registration absorbs it, there is no signal without GT. What *is*
observable without GT and shared by every scan is the **sensor model**: a
lidar that reads long/short leaves a signed scan-to-map gap along every ray
with the same sign in every scan, and a fixed 0.1 m ICP window is exactly
what a few-cm range bias starves (the synthetic 300-set's −50 mm cost ~3
points). `sensor_selfcal.py` measures it: after a run, each scan is placed
at its output pose, every 4th return is paired with its nearest map point,
and the gap to the local map plane is taken **along the ray**
(`n·(m−s)/(n·ray)`, grazing pairs dropped — the plain nearest-point distance
under-reads by cos² of the incidence angle, 8 mm instead of 19 mm in the
first version); the per-scan medians are pooled over up to 200 confident
scans (fitness ≥ 0.8 from the log). It also pools the per-scan floor fits
into one rig height. 6 s on dev with the normals cache, ~20 s on a new map.

**`submit.py`** (the company's one command: `python3 submit.py --scenarios DIR
--map FILE --out submission.txt`): map profile → frozen pipeline pass 1 →
self-cal → if |range bias| > 5 mm on ≥ 30 scans, rewrite the *original*
scans with the cumulative bias removed (`p ← p·(r+b)/r`) into a temp tree and
run the frozen pipeline again, re-estimating once more (ICP absorbs ~1/3 of a
range bias into the pose, so one estimate under-reads; at most two
corrections) → md5-keyed map calibration (the dev constant only if the map
is byte-for-byte the dev map) → submission + merged sidecar.

**Proof** (`out/variants/rbias`: the 40 dev scans with every return moved
+30 mm along its ray, GT unchanged):

| run | range-bias estimates | score | SR | mean e_t |
| --- | --- | --- | --- | --- |
| frozen GICP alone | — | 99.5918 | 40/40 | 11.27 mm |
| `submit.py` (2 corrections: −19.3 then −6.7 mm = −26.0 of the 30) | residual −2.3 mm | **99.8871** | 40/40 | **3.06 mm** |
| dev, `submit.py --no-map-calibration` | +0.13 mm → no correction pass | 99.9053 | 40/40 | 2.53 mm — **byte-identical to the frozen guard** |
| dev, `submit.py` (md5 matches → bias 0.002237) | same | 99.9474 | 40/40 | 1.33 mm |

Recovers 0.30 of the 0.31 points a 3 cm range bias costs; identical output
where there is no bias. Rig height pooled: 0.9946 m (dev), 1.0003 m on the
variant (the rewrite scales z too; the floor fit tracks it).

### B. Hedging — evaluated on real dumps, DEAD

`--dump-candidates` on dev 40 + dev-hell 15×15 (final GICP), replayed with
`tools/hedge_eval.py` over 40 rules (gate on the runner-up's fft_pct 0.95–
0.999 or on the blend margin 0.005–0.05; weight 0.1–0.5). Of the 13
dev-hell misses, rank 1 is the truth in 6 — but rank 0 is *confident* on
every miss (fitness 0.89–0.98, fft_pct 1.0) and the runner-up is just as
close on dozens of correct scans: the best rule fires 42 times for 6 gains
and 33 losses (95.31 → 94.54); tighter gates fire 2–12 times, 0–1 gains,
2–8 losses. No rule is net-positive. Consistent with H1 (79.00). Not
adopted; the scorer's hedge is worthless without a calibrated confidence,
and our blend is not one.

### C. Extent cap — measured, NOT adopted

`--extent-cap none` (query window 75 m instead of the stock 39.4 m) with the
final GICP command: dev 99.9047 vs 99.9053 (40/40 both); synth100 95.05 vs
95.35 (94/100 both, three aliases swapped for three others); dev-hell
15×15 **214 vs 212 found** (+2 on 13 far-clip+sector). Cost: search CPU
6.2 → 12.6 CPU-s/scan on dev (the query grid doubles). Two scans out of 225
on the hardest set, a wash elsewhere, and 2× the search cost: the frozen
command keeps `min`. Recorded for the write-up as the one search parameter
with a measured, mixed effect.

## What is now established

- **Truth is in the top-5 peaks for all 40 scenarios.** Candidate generation is
  not the bottleneck; ranking is.
- **BEV/FFT correlation is the best available ranker on its own** (right 39/40).
  ICP fitness discriminates near-identical bays at ~10⁻³ — the same order as its
  own noise — so *replacing* correlation with it makes things worse.
- **But fitness is not worthless — it is only worthless in isolation.** Kept as
  a *tie-break weighted against* the FFT deficit (H5), it supplies exactly the
  evidence needed for the one case correlation gets wrong, without the noise
  being able to overturn a confident correlation lead. The distinction that
  matters is combining signals versus substituting one for the other.
- **Methodological trap, recorded so it is not repeated:** comparing the *true*
  candidate's margin against a noise band is necessary but **not sufficient**.
  The operational rule picks the *best-scoring* candidate, which need not be the
  true one. Always simulate the decision rule end to end before believing a
  separability result. This exact mistake produced a false "SEPARABLE" verdict
  in H4's first analysis pass.

Added by H8–H15:

- **Refinement has a floor on this map, and it is not ICP's fault.** Ten
  refinement variants (solvers, kernels, weightings, DoF, objectives) agree to
  within 0.6 mm; the oracle over all ten is 2.80 mm; averaging them makes things
  *worse*. A residual identical across ten estimators is a shared bias, not an
  estimator problem (H11).
- **The shared bias is a constant +2.7 mm in world x**, 40/40 sign-consistent,
  absent in the body frame — the map frame is offset from the GT frame, not the
  sensor from the robot. Subtracting it at output is worth +0.05 and is
  leave-one-out safe (H12).
- **Correct the bias first, then rank.** Any change that shrinks the estimate
  *toward* the offset looks like an accuracy win until the offset is removed —
  voxel downsampling is the worked example: +0.018 raw, −0.02 corrected (H14).
- **Under the corrected regime, consistency beats raw accuracy.** `max_nn 10`
  has a larger raw error than `max_nn 100` and a tighter one; it wins only once
  the constant is subtracted. Validated 593/600 on paired split-half (H14).
- **Redescending kernels are tighter cutoffs, not softer ones.** Tukey at small
  scales reproduces the match-distance cliff exactly; only the non-redescending
  GM kernel helps, and only slightly (H9).
- **Correspondence re-weighting cannot fix the aisle degeneracy** — normal-space,
  band, and 3-DoF all failed because there is no subset of the scan carrying
  better along-aisle information; weighting only redistributes what is there
  (H10).
- **A first implementation's negative result is about the implementation.**
  Symmetric ICP went 88.43 (two real bugs) -> 99.88 (fixed). Also H4's false
  SEPARABLE verdict, above (H11).
- **Crop radius has no interior optimum**, unlike match distance: monotone,
  saturating, 97% of the gain by 25 m, time ~r^0.8 not r² (H15).

## Untested / next

Refinement is at its floor on dev (see above); what remains is either
benchmarking, eval-set insurance, or a different signal.

- **Benchmark series (user-driven).** Crop radius done (H15); match distance
  done (H15b) — the blend arm tolerates small values (no H8 cliff at crop 5) but
  loses its first scenario at 0.5; shipped-baseline repeats of both sweeps done
  (H15b, byte-identical guard at shipped defaults). Remaining from the team's
  list: the H16 degradation modes in `docs/H16_ROBUSTNESS_PLAN.md` priority
  order.
- **λ under degradation — DONE, see H17.** Awaiting the decision on
  overriding the pre-registered rule (λ = 0.3 strict, λ = 3 recommended).
- **The voxel 0.06 candidate (99.9492)** is one flag from being adopted; it
  failed the pre-registered 550/600 split-half bar at 488/600. Worth re-testing
  if the eval set turns out to have more scenarios (a wider n makes a 0.08 mm
  effect resolvable).
- **Does the map-frame offset transfer to eval?** Unknowable without eval GT.
  If eval feedback arrives in any form, this is the first thing to check;
  `--bias-x-m 0` is the fallback and costs ~0.056 on dev.
- **Eval-set aliasing insurance.** Dev has zero aliasing left, so `--lambda` and
  K=5 are inert here and untested where they matter. The plateau (0.069, 27.19)
  was derived on one scenario; if eval shows SR@fine < 1.000, that is the lever
  to revisit, and hedging (H1) becomes relevant again.
- **Camera as a second signal** — H13's track; not a refinement question.
- **Adopting GICP (H25).** Dev 99.9535, 593/600 vs the champion, core stress
  suite +0/−0 and more accurate on all ten tests, +26 % wall. Decision
  pending; `scenarios/latest_scenarios` is synthetic and is not evidence.
- **Not worth re-running**: GICP *as a single-window solver* (H14/H25: it needs
  the schedule), GICP with robust kernels (H25, dead at every scale),
  normal-space weighting, band weights in ICP, 3-DoF, annealed/multi-scale
  *for point-to-plane*, synthetic data, ensembling refinements, fitting a
  y-bias. All measured, all in this file.

## Tooling built

All standalone; nothing under `baselines/` is modified (`git diff HEAD --
baselines` is empty). Commands in [`cmds.md`](../cmds.md).

| tool | what it does |
| --- | --- |
| `tools/dump_wrong.py` | per-scenario folder for each miss (camera + lidar + pose.txt) |
| `tools/pose_boxes.py` | open3d view: blue box = submitted pose, green = ground truth |
| `tools/bbs_debug.py` | traces the search per heading; scores the true cell every heading |
| `tools/bbs_topk_icp.py` | top-K peaks + ICP for one scenario, with closeness verdicts |
| `tools/bbs_fitness_select.py` | H3: submission that selects by ICP fitness |
| `tools/gloc_pipeline.py` | v1 (H7–H14); production is now `gloc_pipeline_v2.py`, see `docs/PIPELINES.md`: report fixes + blend + tuned ICP + GM kernel + bias correction, all behind flags; self-contained, leaves `baselines/` untouched |
| `tools/gloc_pipeline_v2.py` | H14: v1 + `--icp-solver gicp`, `--icp-voxel-m`, comma-vector `--band-weights`; byte-identical to v1 at defaults; the bias-off fallback build |
| **`tools/gloc_pipeline_gicp.py`** | H25: v2's search + GICP-only refinement; `--gicp-cov raw|plane`, `--gicp-knn`, `--gicp-epsilon`, `--map-cov crop|global`, and a coarse-to-fine `--match-dist-m 0.3,0.1` schedule; byte-identical to v2 `--icp-solver gicp` at defaults. **Dev best 99.9535** |
| `docs/PIPELINES.md` | H28: the registry of every pipeline (both repos) — lineage, status, best command, cost, which flags matter; **update its row with every change** |
| `docs/COMPUTE_AUDIT.md` | H28: where a scan's time goes and what is measured output-neutral, from existing data only |
| `tools/time_refine.py` | H25: per-stage timing (precompute / search / p2plane refine / GICP refine) on one core, search shared |
| `tools/bench_methods.py` | H25: method-vs-method table (score, SR, mean/median e_t, hits median, e_r, worst, sec/scene from the sidecar) over any sets, from existing submissions |
| `tools/map_precompute.py` | H26: one pass per map → `map/<stem>.profile.json` (md5-guarded): floor/ceiling planes, z-histogram bands, per-band occupancy / block-CV / ACF, block-CV weights, periods, NMS radius, K suggestion |
| `tools/gloc_pipeline_v3.py` | H26: v2 + default-off map-agnostic flags — `--profile`, `--auto-sensor-height --z-source`, `--range-from-calib`, `--batch-bands`, `--coarse-to-fine N`, `--match-dist-m 0.3,0.1` schedule; byte-identical to v2 with all off |
| `tools/make_variant_map.py` | H26: GT-exact map/scan variants — `--rotate-deg/--translate`, `--tile RxC`, `--rig-dz` (moves GT tz) under `out/variants/<name>/` |
| `tools/gloc_pipeline_gicp_v2.py` | H27: `gloc_pipeline_gicp.py` + default-off exact speed-ups (`--lazy-k`, `--map-cov global --cov-cache`, `--batch-bands`, `--coarse-to-fine`) and the v3 map-agnostic flags; byte-identical to gicp with all off; 7.6× CPU at the H25 config |
| `tools/bias_loo.py` | H25: the H12/H14 selection procedure as a tool — fitted x-bias, LOO-corrected e_t, gross-miss count, paired 20/20 split-half wins vs a reference (bar > 550/600) |
| `tools/icp_metrics.py` | H8+: score/SR via the shipped scorer + mean/median e_t, e_r, along/cross-aisle split; `--compare` flags S-fine dropouts |
| `tools/bench_param.py` | H15+: sweeps one pipeline flag across the baseline and blend arms, self-checking (guard + anchors), writes `out/bench/<param>/table.md` |
| `tools/synth_scan.py` | H6: standalone synthetic lidar renderer (z-buffer + azimuth splat) producing scenario dirs that mirror the real layout. **Superseded by H16 — see `docs/SYNTHETIC_DATA.md`** |
| `tools/degrade_scan.py` | H16: degrade a scenario set by removing returns over the exact 32x1800 beam grid (7 modes); level 0 is a byte-copy so clean anchors stay exact. Plain-language guide: [`DEGRADE_GUIDE.md`](DEGRADE_GUIDE.md) |
| `tools/robustness_sweep.py` | H16: method-agnostic degradation sweep (presets or `name::cmd` templates) -> per-method subprocess -> `icp_metrics.measure`, with level-0 guard, `--dry-run`, `--track-rank`, `--refit-bias`, `--recover-with-blend` |
| `tools/proto_farclip_fallback.py` | H29: far-clip detection (occ > 15 m < 0.05 or max range < 25 m) + isolated k/λ override lanes, scores via `icp_metrics.measure` |
| `tools/proto_farclip_topnyaw.py` | H29: top-N-yaw FFT search + 180° complement + blended ranking (isolated search reimplementation, no pipeline edits) |
| `tools/topk_peak_dump.py` | H4/H5 analysis: all peaks for all 40 to CSV, threshold derivation, gate simulation, and the exact-breakpoint lambda sweep |
| `tools/item_vision.py` | H13: HSV item detector, lidar→camera projection, catalog lookup, pose arc |
| `tools/item_catalog.py` | H13: dev item catalog (positions from lidar range + GT), contact sheet, map figure |
| `tools/vision_loc.py` | H13: vision-only localizer + benchmark (items / CNN-retrieval, leave-one-out) |
| `tools/gloc_vision_crop.py` | H13: map-crop heuristic as a harness around the unmodified pipeline, with fitness fallback |
| **`tools/bbs_blend.py`** | **H5 as a runnable pipeline**: scan -> submission in one command. Self-contained (no `tools/` imports) so it can ship in a submission image |

## H29 — Far-clip fallback: detection, k/λ levers, top-N-yaw, and the fundamental-ambiguity ceiling (2026-09-17)

**Why.** Council decision B (see `docs/ICP_GICP_PATTERN.md`): far-clip is the
dominant SHARED failure family (SR ~0.5 for every method incl. shipped_bbs) and
a coarse-stage (FFT init) problem, not an ICP-vs-GICP one. Prototype the remedy
in isolated lanes; no pipeline edits.

**Detection (validated, clean separation).** Far-clipped iff fraction of scan
points with range > 15 m is < 0.05 OR max range < 25 m (soft case, far20m).
Measured: clean dev 33% of points beyond 15 m / max range 69 m; far12m sets 0% /
12 m; far20m 20.7% / 20 m; sector180, dropout60, noise30 all 32-33% (never
flagged). No false positives.

**Lanes (all on `05_far12m`, 40 scans, 4 workers, isolated):**

| lane | config | score | SR@fine | fail | vs production |
| --- | --- | ---: | ---: | ---: | --- |
| production | k5 λ0 | 64.783 | 0.575 | 17 | — |
| fb_v1 | k10 λ0.3 | 66.531 | 0.600 | 16 | +1 scan |
| k10 alone | k10 λ0 | 64.783 | 0.575 | 17 | **zero effect** |
| top-N yaw | 2 yaws + 180° complement, k8, λ1.0 | 67.682 | 0.600 | 16 | +1 scan |

Other sets with fb_v1: `13_far12_sector135` 58.795 (vs 57.046, +1 scan);
`10_far20m` (dev-stress) 98.194 (vs 94.70, **+2 scans**, matches the known
gloc_lambda03 result — k=10 adds nothing over k=5 there).

**GT-init ICP fitness diagnostic (the ceiling).** For each of the 16 remaining
failures, refine from the TRUE pose and measure fitness:
- **11/16 fitness 0.19-0.29** — even at exact truth ICP cannot fit; the 12 m
  neighborhood is genuinely ambiguous in the map (aisle aliasing: uniform
  offsets dx ≈ 22.4 m ×4, dy ≈ ±4.4-8.8 m ×5). No search/selection change can
  fix these; the information is not in the scan.
- **5/16 fitness 0.68-0.98** — search-fixable in principle (3 yaw-flips
  e_r ≈ 180°, 2 translation-aliased).

**Why top-N yaw did not recover the yaw-flips.** The blend `fft_pct + λ·fitness`
cannot overcome FFT-score dominance: the wrong yaw's peak is the global FFT max
(fft_pct = 1.0), the true pose carries a lower fft_pct even with fitness 0.95;
λ = 1.0 is not enough. The gap is structural, not a tuning miss.

**Verdict.**
1. Far-clip detection + fb_v1 (k10 λ0.3) is a cheap, safe, small win: +1-2
   scans/set, +1.7-3.5 score, zero risk to clean data (detection never fires
   there). Adopt as the far-clip branch.
2. Far-clip at 12 m is ~70% unfixable at the search/selection level — it is a
   data problem. Real remedy = keep far returns (sensor/data), or accept the
   loss. Ceiling if the ranking were fixed (e.g. fitness-only for far-clipped
   scans): SR 0.575 → ~0.70 (the 5 fixable scans), untested.
3. k alone does nothing; λ-blend is the only active selection lever.

**Tools.** `tools/proto_farclip_fallback.py` (detection + k/λ override lanes,
scores via `icp_metrics.measure`), `tools/proto_farclip_topnyaw.py` (top-N-yaw
FFT search + 180° complement + blended ranking, isolated search reimplementation).
**Artifacts.** `out/proto-farclip/{05_far12m_fb,13_far12s135_fb,10_far20m_fb,
05_far12m_k10_l0,05_far12m_tny}/` (submission.txt, proto.json, pipeline.log).
