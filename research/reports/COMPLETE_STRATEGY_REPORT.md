# Eternal GLoc Challenge — Complete Strategy and Results Report

*Compiled 2026-09-17 from every experiment log, design document, plan file,
result table and saved submission in this repository (and the co-worker's
`rohit-vr` repository). Companion reports in this folder:
`DEGRADED_DATA_REPORT.md` (degraded real scans) and
`SYNTHETIC_DATA_REPORT.md` (synthetic scans). This document is the single
place that holds everything: the pipeline lineage, every parameter
benchmark, the robustness and stress work, the co-worker comparison, the
synthetic-data effort, the map-agnostic "pre-compute" direction, the speed
work, and every idea that was accepted or rejected — with its data. Where a
number was not found in any source it is said so; nothing is estimated.*

## How to read this

- **Part I** — the pipeline lineage on the real dev set: every version from
  the shipped baselines to the current best, with exact numbers and verdicts.
- **Part II** — parameter benchmarks, degraded-data robustness, the stress
  suite and the tuned defaults, the pack benchmarks, the far-clip
  investigation, and the head-to-head with `rohit-vr`.
- **Part III** — synthetic data (three strategies), the map-agnostic
  precompute direction and the add-on pipelines built for it, the speed
  work, and the verdict table of ideas.
- Each part ends with a "Consciously omitted" list; the consolidated one is
  in Part IV together with the artefact index.

Scores are the official Track-A score (`eval/score.py`; loss
`L = 0.7·min(e_t/2 m, 1) + 0.3·min(e_r/20°, 1)`, score = 100·(1 − mean L)).
Rules of thumb used throughout: 1 mm of mean translation error ≈ 0.035
points; one S-fine dropout (a wrong bay) ≈ −1.75 points on 40 scenarios.
`scenarios/latest_scenarios` (300 scans) is **synthetic and not
representative** — a firm project decision; every number from it is
labelled as such and none of it drives a default.

## Master timeline

| date | H | what happened | outcome |
| --- | --- | --- | --- |
| 09-06 → 09-09 | — | challenge repo shipped; baselines `bl_bbs` 97.7411, `bl_ga` ~27.95 on dev | diagnosis: `bl_bbs` misses exactly one scenario (000014), an alias 0.53 % above the truth — *selection, not search* |
| 09-09 → 09-10 | H1–H5 | hedging, camera re-ranking, fitness-as-ranker, gated override → linear blend `fft_pct + λ·fitness` | H1–H4 rejected; **H5 blend λ = 1.37: 99.4922, 40/40** |
| 09-10 | H6 | synthetic scenario renderer v1 (infrastructure) | built, later measured unusable as validation |
| 09-11 → 09-12 | H7–H11 | new self-contained pipeline (`gloc_pipeline.py`), floor-index + fast-FFT (byte-identical), ICP tuning, robust kernel, custom solver, symmetric ICP | 99.8537 → 99.8822 → 99.8867 → 99.8847; **accuracy floor ≈ 2.8 mm** proven |
| 09-12 | H12 | constant map-frame x offset (+2.66–3.0 mm on dev), bias-corrected LOO + split-half selection | **99.9381** |
| 09-12 | H13 | camera: item catalogue, vision-only benchmark, map-crop heuristic | no gain; parked |
| 09-12 → 09-13 | H14 | port of `docs/slight_refinement.md` (GICP, voxel, band weights) | GICP/voxel rejected; **max_nn 10 + GM 0.02 + bias 0.002998 → 99.9465** |
| 09-14 | H15 | benchmark series: crop radius 5–50 m, match distance 0.08–1.0, both arms | crop 25 / match 0.1 confirmed for the blend arm |
| 09-15 → 09-16 | H16–H17 | degradation engine over the real 32×1800 beam grid; robustness sweeps; λ under damage | λ matters only under damage; λ = 3 recovers +23/−1 |
| 09-16 | H18–H22 | ten-test stress suite, core/full/harsh; sweeps of λ, K, crop | **λ* = 0.3 (zero-loss), K* = 3, crop 25**; harsh λ plateau 3–30 |
| 09-17 | H23 | `latest_scenarios` (300) run; dev tuning "does not transfer" | later re-qualified: the set is **synthetic**; only the z-frame finding survives |
| 09-17 | H24 | diff against `rohit-vr`: the stock `bl_bbs` bands the sensor-frame scan 1 m too low; our `[1,2,2,1,1]` weights were compensating | **`--band-z-shift` + stock weights: 99.8811 → 99.9464 with bias** (production) |
| 09-17 | H25 | GICP done properly: raw KNN-10 covariances + window schedule 0.3 → 0.1 | **99.9535 with bias 0.002237 — dev best**, 593/600 split-half vs H14 |
| 09-17 | H26 | map-agnosticism audit + measurements; `map_precompute.py`, `gloc_pipeline_v3.py`, `make_variant_map.py` | rig −0.3 m: 89.49 → 99.77; map +0.7 m / 90°: 75.46 (0/40) → 99.88; derived bands/weights neutral |
| 09-17 | H27 | GICP bottleneck profile; exact speed-ups (`--lazy-k`, cached global covariances, batch FFT, coarse-to-fine) + agnostic flags on GICP (`gloc_pipeline_gicp_v2.py`) | **7.6× CPU, byte-identical**; agnostic stack on GICP: rig 99.905, rot90 99.906; with bias 99.9474 |
| 09-17 | H28 | compute audit: what a scan pays for that cannot change its output | **defaults adopted: K = 3, λ = 0.3, lazy-k on** in v2 / v3 / gicp / gicp_v2 |
| 09-17 | H29 | far-clip fallback: detection metric, k/λ levers, top-N-yaw, GT-init diagnostic | ~70 % of far-clip failures are fundamental ambiguity; cheap fallback +1–2 scans/set |

## Decision record — H30 (added 2026-09-17, after this report was compiled)

The dev-hell "GICP is not robust" finding in Part II was a **search
confound**: the GICP arm had run with the retired `[1,2,2,1,1]` band hack and
no z-shift. Re-run under the identical corrected search (`out/h30/devhell/`,
`docs/EXPERIMENTS.md` H30): SR@fine identical on all 15 sets, GICP more
accurate on 14/15 (mean 93.06 vs 92.82; +0.5–0.7 on the compound sets),
1.00 vs 1.24 s/scan. **`tools/gloc_pipeline_gicp_v2.py` is the refiner for
the submission**; `gloc_pipeline_v3.py` is the p2plane fallback. The
generalisation/efficiency fixes of `docs/SUBMISSION_PLAN.md` §2 are built in
both files (default off) and byte-identical on full dev; the variant suite
(rig frame, tilt, strip, room) is built and awaiting a run.

## Decision record — H33 freeze (2026-09-18)

rohit-vr's final (GICP KNN 20, gate 0.2, voxel 0.12, yaw 1.5°, K 1) vs our
gicp_v2 on 5 scans of every degraded set (31 sets): identical SR on 29,
ours more accurate on 27; the gap was one far-clipped scan per far-clip set,
traced to **our coarse-to-fine search losing weak peaks** (full search finds
it). Fix: the final command uses the full 0.25 m search with `--batch-bands`.
His yaw 1.5° and refiner settings were tested and not adopted. **Both
pipelines are frozen**: `gloc_pipeline_gicp_v2.py` (99.9053 dev, 0.96 s/scan)
submission, `gloc_pipeline_v3.py` (99.8787, 0.78 s/scan) fallback; hashes in
`out/final/FROZEN_MD5.txt`. Details: `docs/EXPERIMENTS.md` H33.

## Decision record — H36 wrapper-level additions (2026-09-18)

`submit.py` is the entry point: frozen pipeline + **sensor
self-calibration** (the lidar's range bias measured from the scans
themselves along each ray, pooled over ≤ 200 scans; a range-corrected second
pass only if > 5 mm; proof: a +30 mm variant recovers from 99.59 to 99.89,
dev output byte-identical) + the md5-keyed dev-map frame constant. The dev
"bias" itself is unobservable on the eval set (registration absorbs it) —
only the sensor model can be learned there. Hedging: 40 rules replayed on
real candidate dumps, none net-positive (dead). Extent cap 75 m: +2 far-clip
scans / 225 for 2× search CPU, not adopted. `docs/EXPERIMENTS.md` H36.

## Decision record — H35 100 fresh synthetic poses (2026-09-18)

100 never-seen poses of the dev map, rendered by our own v2 surfel
ray-caster (**synthetic**; harder than real by its validation): shipped
`bl_bbs` 87.47 (84/100), **GICP final 95.35 (94/100)**, p2plane final 95.36
(94/100). Both finals miss the same six poses — pure cross-aisle aliases at
rack-pitch multiples that the renderer over-produces; the baseline adds ten
along-aisle aliases at the 22–63 m structural periods. Details:
`docs/EXPERIMENTS.md` H35, `reports/SYNTHETIC_DATA_REPORT.md` §11.

## Decision record — H34 three-way dev-hell check (2026-09-18)

15 scans × 15 dev-hell sets, frozen commands: shipped `bl_bbs` 87.13
(187/225 found), **GICP final 95.29 (212/225)**, p2plane final 95.28
(212/225). The two finals miss exactly the same 13 scans (all far-clip);
GICP is more accurate on 13/15 sets; the baseline loses 26 scans the finals
find, mostly on sector-occlusion and compound sets, and is ~5× the CPU.
Full table: `docs/EXPERIMENTS.md` H34.

## Compute under equal conditions (H31, added 2026-09-17): shipped `bl_bbs` vs our two fast stacks (2026-09-17)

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

## Where things stand (the decisions that feed the final submission)

| item | decision | evidence |
| --- | --- | --- |
| **Search** | floor-indexed BEV at 0.25 m, real-FFT correlation over 120 headings (byte-identical to the stock numerics), **scan shifted +1.0 m before banding** (H24), stock band weights `[1,1,1,2,2]` | H7 byte-identity guards; H24 +1.749 on dev; H26 re-qualification |
| **Selection** | top-K NMS peaks, blend `fft_pct + λ·fitness`, **K = 3, λ = 0.3**, lazy-K (exact) | H5; H19/H20 stress sweeps (λ 0.3 = +5/−0 core, K 3 = +1/−0); H28 |
| **Refinement, production (p2plane)** | crop 25 m, match 0.1 m, normals max_nn 10, Geman-McClure 0.02, ICP 30 iters | H8–H9, H15 sweeps, H21 |
| **Refinement, dev best (GICP)** | raw KNN-10 covariances, schedule 0.3 → 0.1, cached whole-map covariances | H25 (99.9535), H27 (same poses, 0.96 s/scan) |
| **Map-frame bias** | `--bias-x-m 0.002999` (p2plane) / `0.002237` (GICP) on dev only; **0 on any other map** | H12 LOO/split-half; H26 audit |
| **Robustness under damage** | λ = 0.3 zero-loss on the core suite; λ ≥ 3 recovers far-clip/ring-decimate but costs compound sets — not adopted; far-clip fallback (k 10, λ 0.3 on detection) is a safe +1–2 | H17–H22, H29, `DEGRADED_DATA_REPORT.md` |
| **Unknown building / rig** | `gloc_pipeline_v3.py` or `gloc_pipeline_gicp_v2.py` with `--profile --auto-sensor-height --z-source floor --range-from-calib --match-dist-m 0.3,0.1`; profile from `tools/map_precompute.py` | H26/H27 rig + rotated-map tests at dev accuracy |
| **Synthetic data** | parked; degraded real scans are the robustness instrument; `latest_scenarios` is synthetic and drives nothing | H6, `SYNTHETIC_DATA_REPORT.md`, H23/H26 |
| **Camera** | not used | H2, H13 |

Headline numbers on the real dev set (40 scenarios, all 40/40):

| configuration | score | mean e_t | file |
| --- | --- | --- | --- |
| shipped `bl_bbs` | 97.7411 | — | `out/sub_bbs.txt` |
| H5 blend λ 1.37 | 99.4922 | 10.19 mm | `tools/bbs_blend.py` |
| H14 champion (compensating bands, bias 0.002998) | 99.9465 | 1.379 mm | `out/h2h/ours_dev.txt` |
| **H24 production** (z-shift, stock bands, match 0.1, bias 0.002999) | **99.9464** | 1.377 mm | `gloc_pipeline_v2.py --band-z-shift` |
| rohit-vr best (`bl_bbs/run.py`, K = 1) | 99.9464 | — | `out/h2h/his_dev.txt` |
| **H25 GICP** (raw knn 10, 0.3 → 0.1, bias 0.002237) | **99.9535** | 1.155 mm | `out/gicp/final_gicp.txt` |
| H27 GICP fast stack, same poses as `--map-cov global` | 99.9083 (bias 0) | 2.445 mm | `out/gicp_v2/fast.txt` |
| agnostic stack + bias, GICP / p2plane (K 3, λ 0.3) | 99.9474 / 99.9421 | 1.328 / 1.508 mm | `out/bob/` |

---

# Part I — Pipeline lineage and accuracy on the dev set


*Source note: every number below is quoted verbatim from the cited file. Where two sources give different numbers for what looks like the same configuration, both are quoted and the discrepancy is flagged rather than resolved.*

---

## A. The problem and scoring, in brief

A warehouse robot must recover its pose (`x, y, yaw`; `z=1.0`, roll=pitch=0 always) from one 360° lidar sweep plus a camera frame, against a prior 3D map (~8.8 M points, 161.2 m × 98.4 m). No GPS, no prior pose. Track A is single-shot. (`docs/CHALLENGE.md`.)

Scoring, per scenario (`docs/CHALLENGE.md`):

```
e_t = ||trans(T^-1 T_hat)||           (metres)
e_r = geodesic rotation angle          (degrees)
S-fine:   e_t <= 0.5 m   and  e_r <= 5 deg
S-coarse: e_t <= 2.0 m   and  e_r <= 10 deg
L = 0.7 * min(e_t / 2.0, 1) + 0.3 * min(e_r / 20 deg, 1)      (Track A)
Score = 100 * (1 - mean(L))
```

A scenario with no answer scores `L = 1`. Multi-hypothesis: `L = Σ w_k·L(T̂_k) + (1 − Σw_k)·1`, up to 3 hypotheses, weights summing to ≤ 1 (`docs/CHALLENGE.md`).

**What things cost, per `docs/icp_refinement_research.md` §0 and `README_SOLUTION.md` §2** (measured on the 40-scenario dev split):

| change | score effect |
| --- | --- |
| mean `e_t` improves by 1 cm | **+0.35** |
| mean `e_t` improves by 1 mm | +0.035 |
| mean `e_r` improves by 0.1° | +0.15 |
| one scenario flips from alias (`e_t` ≥ 2 m) to correct | **+1.75** |
| one scenario flips from correct to alias | **−1.75** |

A perfect refiner (`e_t = e_r = 0` on all 40) is worth **+0.51** points total — one avoided alias is worth **3.4×** that (`docs/icp_refinement_research.md` §0). This single fact governs the whole lineage: every hypothesis after H7 is fighting over roughly half a point, while H1–H7 were fighting over whether one scenario aliases at all.

Grading weights (`docs/CHALLENGE.md`): 40% eval score, 30% method write-up, 20% code quality, 10% experimental hygiene.

Rules (`docs/RULES.md`): CPU-only in the provided Docker image; rendering synthetic scans from the prior map is explicitly allowed; pretrained backbones ≤200 MB offline; no runtime internet; no human judgment on eval scenarios; the standing test is "would this still work if the eval set were regenerated from a fresh seed tomorrow?"

---

## B. Shipped baselines and the diagnosis

**Dev numbers** (`docs/EXPERIMENTS.md` "Reference points" table and `docs/BASELINES.md` results table; both Track A, 40 scenarios, `eval/score.py`):

| method | score (EXPERIMENTS.md) | score (BASELINES.md) | SR@fine | oracle@fine | wrong/40 | sec/scenario |
| --- | --- | --- | --- | --- | --- | --- |
| `bl_bbs` (shipped baseline) | **97.7411** (also 97.74) | 97.74 | 0.975 | 0.975 | 1 | EXPERIMENTS.md: 3.75 (8w) / 3.11 (16w), controlled; BASELINES.md: 2.65 |
| `bl_vpr_rerank` on `bl_bbs` | 97.7411 | 97.74 | 0.975 | 0.975 | 1 | 0.24 (EXPERIMENTS.md) / not recorded (BASELINES.md) |
| `bl_ga` (seed 0) | **27.9504** / 27.95 | **27.96** | 0.125 | 0.125 | 35 | 2.67 (EXPERIMENTS.md) / 10.27 (BASELINES.md) |
| `bl_retrieval_gicp` | 7.6261 / 7.63 | 7.63 | 0.000 | 0.000 | 40 | 21.92 (EXPERIMENTS.md true wall) / 23.27 (BASELINES.md) |
| random guess (floor) | 1.64 | 1.64 | — | — | — | — |

**Contradiction flagged:** `bl_ga` seed-0 score is **27.9504 / 27.95** in `docs/EXPERIMENTS.md` (Reference-points table and Scoreboard row) but **27.96** in `docs/BASELINES.md`'s results table (computed there from a stated mean loss of 0.7204, i.e. `100*(1-0.7204)=27.96`). The two documents disagree at the second decimal for the identical seed-0 configuration; neither source flags this itself. Likewise `bl_bbs` sec/scenario has three different figures across the corpus — 2.65 (`BASELINES.md`, "original baseline run on different hardware, not re-measured here"), 3.75/3.11 (EXPERIMENTS.md controlled 8w/16w interleaved measurement), and 4.2 8w-unpinned (H24/H25 benchmark table, PIPELINES.md) — all explicitly documented as **not comparable to each other** (different hardware / thread-pinning / load), per EXPERIMENTS.md's own "Timing methodology" and "Self-reported runtimes are not comparable" sections.

Which scenarios each method gets wrong on S-fine (`docs/EXPERIMENTS.md`, Reference points):

- `bl_bbs`: `000014` only.
- `bl_vpr_rerank` on `bl_bbs`: `000014` (unchanged — a list of one cannot be reordered).
- `bl_ga`: 35 of 40 wrong; the 5 it gets right are `000005, 000017, 000028, 000029, 000030`.
- `bl_retrieval_gicp`: all 40.

**The diagnosis that framed everything** (`docs/EXPERIMENTS.md`, "The diagnosis that framed everything"; `tools/bbs_debug.py`): `bl_bbs` misses exactly one dev scenario, **000014**. Its true pose is the **second** correlation peak, beaten by **0.53%** (752.7 vs 748.7 FFT score), same heading, at a bay **110.2 m** along the aisle from an identical-looking alias. `docs/METHOD.md` §3 gives the same numbers to one more decimal: peak 0 (wrong) 752.7 (100%) at x=126.7, error 110.21 m; peak 1 (true) 748.7 (99.47%) at x=16.4, error 0.00 m; same heading to 0.08°, same northing to 3 mm.

**The failure is selection, not search** — H1 established `oracle@fine = 1.000` at K=3 (and later K=5): the true pose is always in the exhaustive search's top candidates. Everything from H1 onward tries to fix *selection*, not *search*. This is restated as bedrock in "What is now established" (`docs/EXPERIMENTS.md`, end of file): "Truth is in the top-5 peaks for all 40 scenarios. Candidate generation is not the bottleneck; ranking is."

The "000014 alias" referenced throughout the scoreboard's "status" column (H7–H14 baseline rows) is this same scenario.

---

## C. Chronological ladder: H1 → H14, H24, H25, H28

All numbers below are quoted from `docs/EXPERIMENTS.md` unless otherwise noted. Every row is Track A, dev split (`scenarios/dev/A`, 40 scenarios), scored with `eval/score.py`.

### H1 — Multi-hypothesis hedging → **rejected**

Idea: hedge weight across top-K peaks since the scorer pays for probability mass on good poses. Built `--k-consider` in `bl_bbs/run.py` (top-K, ICP-refine each, keep best 3 by fitness, weight gated on BEV score, `keep_ratio 0.9`).

| arm | score | SR@fine | oracle@fine | sec/scenario |
| --- | --- | --- | --- | --- |
| K=1 (control) | 97.74 | 0.975 | 0.975 | 7.89 |
| K=3 | 79.00 | 0.975 | **1.000** | 8.15 |
| K=5 | 75.00 | 0.925 | 0.925 | 8.38 |

K=1 verified byte-identical to shipped baseline. **Why it failed:** aliases routinely score within 10% of the true peak, so `keep_ratio=0.9` hedged *correct* scenarios too, turning `L≈0` into `L≈0.5` on the 39 already-right scenarios. K=5 was worse than K=3 because ranking by ICP fitness at K=5 culled the true peak on some scenarios (oracle@fine fell to 0.925). **What it did establish**: `oracle@fine=1.000` at K=3 — the true pose is in the candidate set on all 40. Caveat: the K=1/3/5 timing figures (7.89/8.15/8.38) were later explicitly retracted as unusable (uncontrolled machine load, ascending-K run order confounds the trend) — see `docs/METHOD.md` §6.4.

### H2 — Camera edge re-ranking → **rejected**

Fed H1's K=3/K=5 hypotheses to `bl_vpr_rerank`.

| input | score | SR@fine |
| --- | --- | --- |
| H1 K=3 hypotheses | 78.37 | 0.825 |
| H1 K=5 hypotheses | 75.69 | 0.750 |

**Why it failed:** edge agreement demoted correct primaries; scenes are deliberately low-contrast (`edge_score.py`: grayscale std ≈ 7), so structural edge overlap can't discriminate near-identical bays. Caveat: only shipped re-ranker defaults tested (auto-Canny, `dilate_px=2`).

### H3 — ICP-fitness selection → **rejected**

On 000014 the true peak had the highest ICP fitness (0.443 vs 0.366/0.375) despite losing on correlation. Built `tools/bbs_fitness_select.py`: submit the top-K peak with best fitness.

| | score | SR@fine | wrong/40 |
| --- | --- | --- | --- |
| baseline | 97.74 | 0.975 | 1 |
| fitness-select (K=3) | **82.07** | **0.750** | 10 |

Fixed 000014, broke 9 others. **Why it failed:** fitness overrode the correlation argmax on 11/40; in all 10 breakages the true pose was peak 0 and the alias that stole the pick led fitness by only 0.001–0.004 — noise, not signal.

### H4 — Gated fitness override → **rejected**

Idea: override argmax only when fitness lead exceeds threshold `b`, derived from data. Built `tools/topk_peak_dump.py` (K=5 NMS'd peaks, 200 rows, FFT score + ICP fitness + GT error).

Alias-fitness noise band over the 39 scenarios where peak 0 is truth (mean −0.0160, p95 +0.0018, p99 +0.0046, max **+0.0052**). An alias out-scores peak 0 in 12/39. The only true-margin case (000014) is **+0.0772** — ~15× the noise ceiling.

| b | fires on | fixed | broke | SR@fine |
| --- | --- | --- | --- | --- |
| 0.000 | 13 scenarios | 0 | 12 | 0.675 |
| 0.005 | 2 | 0 | 1 | 0.950 |
| ≥0.010 | 1 (000014) | **0** | 0 | **0.975** |

**Why it failed:** at `b≥0.01` the gate fires on the *right* scenario but still picks the *wrong* pose — at K=5, 000014's fitness argmax is rank 4 (alias, e_t=16.8 m, fitness 0.4430) beating the true rank 1 (0.4427) by 0.0003. Ceiling for any max-fitness rule: 27/40 correct, vs 39/40 for trusting the FFT argmax. Caveat: the "gate cannot fire correctly" conclusion generalises from n=1 (000014 is the only true-override example). Methodological trap recorded later in "What is now established": simulating the actual decision rule (not just the margin) is necessary — this is what an earlier, wrong "SEPARABLE" pass had missed.

### H5 — Linear blend of FFT score and ICP fitness → **adopted, later superseded**

`score(peak) = fft_pct_of_peak0(peak) + λ·icp_fitness(peak)`; λ=0 is baseline, λ=∞ is H3.

| λ | SR@fine | score | flips vs λ=0 |
| --- | --- | --- | --- |
| 0 (baseline) | 0.975 | 97.74 | — |
| 0.01 | 0.975 | 97.74 | — |
| 0.03 | 0.975 | 97.74 | — |
| 0.1 → 10 | **1.000** | **99.49** | 000014 fixed |
| 30 | 0.975 | 97.76 | 000014 fixed, 000027 broke |
| 100 | 0.850 | 89.04 | 7 broke |
| ∞ | 0.675 | 76.83 | 13 broke |

Exact breakpoints solved algebraically: **SR@fine=40/40 for λ∈(0.06926, 27.19)**, a single interval **392× wide**; geometric centre λ=1.37. End-to-end verified with `eval/score.py`: **99.49, SR@fine 1.000, SR@coarse 1.000** (`out/sub_bbs_lambda.txt`). Status: **superseded** — H7's band-weight fix later fixed 000014 in *search*, making the blend a no-op on dev (rendered moot, not wrong). `docs/METHOD.md` is the full technical write-up of this result.

Caveats (both `docs/EXPERIMENTS.md` and `docs/METHOD.md` §9): entire gain is n=1 (000014); λ tuned on the same 40 scenarios scored; both interval bounds come from single scenarios (lower: 000014, upper: one alias in 000027); NMS radius uncharacterised (only R=2.5 m run); cost delta unmeasured reliably at the time.

### H6 / H6b — Synthetic scenario generation → **parked / rejected**

`tools/synth_scan.py`, phases 0–3 complete. Key negative findings: ICP fitness correlates 0.995 with `frac(r<5m)` — a local-enclosure statistic, not match quality; no clutter to model (residual unimodal at 0.040 m, zero mass beyond 1 m); naive renderer under-returns near field ~2×. Acceptance gate: synthetic 40 scores 98.19/SR@fine 0.975 (one miss, matching real's aliasing structure) — "not too clean." Lateral jitter and residual-matching calibration both made things worse and were reverted. Caveat: synthetic ICP converges 8.6× tighter than real (0.62 vs 4.33 mm median) — **not usable for absolute-score estimation, valid for peak-selection structure only**.

**H6b — `test_v2_output` REJECTED outright** (second synthetic set, 2026-09-12): scores 99.89/SR 1.000/1.000 on the same baseline that scores 97.74/0.975 on real dev — the one thing a synthetic set exists to reproduce (the alias) does not transfer. "Do not run further experiments on `test_v2_output`; any number derived from it is meaningless for the real data."

### H7 — New pipeline: report fixes + blend → **adopted (superseded by H8+)**

Ports `docs/GLoc-Report-10-9-26.docx`'s five changes into a new self-contained `tools/gloc_pipeline.py`, combined with H5's top-K+ICP+blend, without touching `baselines/`.

| rung | adds | expected | measured |
| --- | --- | --- | --- |
| 0 | legacy everything | byte-identical to `out/sub_bbs.txt` | **byte-identical** |
| 1 | fast FFT | byte-identical | **byte-identical**, 166.8 s → 32.2 s (**5.2×**) |
| 2 | floor index | byte-identical | **byte-identical** |
| 3 | ICP crop 5→10 m | 98.056 | **98.0558** |
| 4 | ICP match distance 0.3→0.15 m | 98.104 | **98.1043** |
| 5 | band weights `[1,1,1,2,2]`→`[1,2,2,1,1]` | 99.854 | **99.8537**, 40/40 |

Mean e_t **3.85 mm**, mean e_r **0.0077 deg** (report: 3.8 mm/0.0077 — agree). Measured speedup **5.2×** vs the report's claimed 2.28×. λ sweep at K=5 under the new weights: λ∈{0,0.01,0.1,1,10} all give 99.85/1.000 byte-identical; λ=100 gives 98.11/0.975. "The blend is now a no-op on dev" — 000014 is fixed in *search* (band weights), which is strictly better than fixing it in *selection* (H5). Default left at λ=0. **Deliberately not ported:** cell-centre-instead-of-corner change (report measured −0.009 and reverted it).

### H8 — ICP parameter tuning → **adopted, then exhausted**

Goal: mean e_t 3.85 mm needs a 20% cut (≤2.53 mm) to reach 99.9.

| config | score | SR@fine | mean e_t | median e_t | mean e_r |
| --- | --- | --- | --- | --- | --- |
| H7 default (crop 10, match 0.15, max_nn 30) | 99.8537 | 1.000 | 3.847 mm | 3.913 mm | 0.00775° |
| crop 25, match 0.1, max_nn 30 | 99.8812 | 1.000 | 3.214 mm | 3.225 mm | 0.00421° |
| **crop 25, match 0.1, max_nn 100** | **99.8822** | 1.000 | **3.176 mm** | 3.227 mm | 0.00443° |

Match distance has a sharp optimum at 0.1 with a cliff below:

| match dist | 0.100 | 0.075 | 0.050 | 0.035 | 0.025 |
| --- | --- | --- | --- | --- | --- |
| score | 99.8822 | 99.7107 | 99.5932 | 98.0868 | 95.9221 |
| mean e_t (mm) | 3.176 | 7.594 | 11.030 | 49.507 | 103.557 |

max_nn flat across a 10× range (10→100: score spread 0.007). Normal radius inert (max_nn binds first at 0.5 m radius).

**Two reframing results:** (1) ICP initialisation is irrelevant — starting at GT converges to the same error as starting from the FFT peak, so the residual is *where the cost minimum sits*, not a convergence failure. (2) The residual is anisotropic: along-aisle |dx| **2.783 mm** vs cross-aisle |dy| **1.206 mm**, ratio **2.31**, along-aisle dominant in 34/40 — the aisle degeneracy of point-to-plane in a corridor. Also: ICP's discarded z converges off by 2.05 mm, tilt 0.0048°.

**Conclusion:** parameter tuning exhausted — every knob is at an optimum with a cliff (match dist), flat (max_nn), inert (normal radius), or irrelevant (init). Final result of this series: **99.8822** (`out/nn/nn100.txt`).

### H9 (Test 2) — Robust kernel instead of hard cutoff → **adopted**

`--robust-kernel {none,tukey,gm,huber,cauchy}` + `--kernel-scale`. Regression guard: `--robust-kernel none` byte-identical to `out/nn/nn100.txt`.

| kernel | scale | score | mean e_t | \|dx\| | \|dy\| | ratio |
| --- | --- | --- | --- | --- | --- | --- |
| none | — | 99.8822 | 3.176 mm | 2.783 | 1.206 | 2.31 |
| Tukey | 0.02 | 94.7942 | 128.462 mm | 82.818 | 75.854 | 1.09 |
| Tukey | 0.05 | 99.3989 | 15.615 mm | 8.400 | 8.529 | 0.98 |
| Tukey | 0.1 | 99.7157 | 7.301 mm | 2.702 | 5.523 | 0.49 |
| Tukey | 0.2 | 99.8840 | 3.130 mm | 2.738 | 1.197 | 2.29 |
| GM | 0.2 | 99.8824 | 3.174 mm | 2.778 | 1.203 | 2.31 |
| GM | 0.1 | 99.8828 | 3.163 mm | 2.770 | 1.190 | 2.33 |
| GM | 0.05 | 99.8830 | 3.152 mm | 2.753 | 1.208 | 2.28 |
| **GM** | **0.02** | **99.8867** | **3.054 mm** | 2.659 | 1.185 | 2.24 |

**Result: real but small gain, +0.0045 over baseline.** Reading Tukey vs GM: Tukey *redescends* — a small Tukey scale is a *tighter* cutoff than the hard one, reproducing H8's cliff (0.05→15.6 mm, 0.02→128 mm). GM never fully rejects and improves monotonically as scale shrinks. Mechanism: not "hard cutoff discards useful points just outside it" (disproved by Tukey's collapse) but "downweight large residuals still inside the 0.1 m window." Anisotropy barely moves (2.31→2.24) — kernel isn't touching the aisle degeneracy, just shaving the residual uniformly. Cost: zero (same code path). **Adopted: GM, scale 0.02.**

### H10 (Tests 0, 1, 3) — Custom weighted solver: 3-DoF, normal-space, band weights → **all failed**

`refine_pose_custom`, explicit Gauss-Newton point-to-plane. Fidelity check vs open3d: score 99.8831 vs 99.8822, mean e_t 3.163 vs 3.176 mm — agreement 0.0009 score / 0.013 mm.

| variant | score | mean e_t | \|dx\| | \|dy\| | ratio |
| --- | --- | --- | --- | --- | --- |
| custom, dof 6, none (reference) | 99.8831 | 3.163 mm | 2.783 | 1.183 | 2.35 |
| Test 0 — dof 3 (x,y,yaw) | 99.8824 | 3.183 mm | 2.753 | 1.236 | 2.23 |
| Test 1 — normal-space weighting | 99.7965 | 4.848 mm | 3.094 | 2.883 | 1.07 |
| Test 3 — band weighting `[1,2,2,1,1]` | 99.8753 | 3.367 mm | 2.951 | 1.265 | 2.33 |
| Test 0+1 combined | 99.7995 | 4.568 mm | 2.831 | 2.824 | 1.00 |

**All three fail.** Test 0 (3-DoF) is a clean null (−0.0007): floating z was *absorbing* a genuine map/scan z mismatch, protecting x/y — clamping it moved error into the plane almost exactly as much as it removed. Test 1 (normal-space) is the most informative failure: ratio 2.35→1.07 *looks* like the degeneracy fixed, but achieved by making cross-aisle *worse* (1.183→2.883), not along-aisle better (2.783→3.094, also worse) — rarity weighting upweights sparse-because-poorly-sampled normal directions. Test 3 is a smaller version of the same mistake (−0.0078): the bands the search finds discriminative aren't the ones that constrain ICP's geometry. **Conclusion:** the aisle degeneracy is real but correspondence weighting can't fix it — there's no subset of points carrying better along-aisle information.

### H11 (Test 4) — Symmetric ICP, kernel/objective combinations, and the accuracy floor → **small gain, superseded**

Symmetric ICP (Rusinkiewicz 2019) via `--icp-objective symmetric`. **First implementation diverged**: 88.43, SR@fine 0.725 (11 scenarios lost) — two real bugs: (1) solved rotation vector is a half-angle tangent, applied rotation must be `2·arctan(|a|)`; (2) moment arm must be taken about the correspondence centroid, not left uncentred (~130 m error otherwise).

Fixed:

| variant | score | mean e_t | \|dx\| | \|dy\| | ratio |
| --- | --- | --- | --- | --- | --- |
| open3d, GM 0.02 (**best overall**) | **99.8867** | **3.054 mm** | 2.659 | 1.185 | 2.24 |
| custom, symmetric + GM 0.2 | 99.8856 | 3.078 mm | 2.817 | 1.001 | 2.81 |
| custom, p2plane + GM 0.02 | 99.8854 | 3.103 mm | 2.725 | 1.174 | 2.32 |
| custom, symmetric (no kernel) | 99.8847 | 3.106 mm | 2.845 | 1.006 | 2.83 |
| custom, p2plane (reference) | 99.8831 | 3.163 mm | 2.783 | 1.183 | 2.35 |
| custom, symmetric + GM 0.02 | 99.7020 | 7.068 mm | 3.046 | 5.251 | 0.58 |
| custom, symmetric + GM 0.08 | 99.7171 | 6.683 mm | 3.014 | 4.713 | 0.64 |

Symmetric ICP genuinely +0.0016 over its own point-to-plane, best cross-aisle figure measured anywhere (|dy| 1.006), but |dx| slightly worse, so net loses to plain GM. Kernel scale doesn't transfer between objectives (symmetric residuals carry `|n_scan+n_map|≈2`, so r² is ~4× larger).

**The accuracy floor:** ten independent refinement variants agree to within 0.6 mm; oracle (best variant per scenario, chosen with GT) = **2.800 mm** — still short of 99.9 (needs ≤2.53 mm). Minimum pairwise correlation of per-scenario error across variants: **0.833**. Ensembling makes it *worse* (3.069 mm) — the errors are shared bias, not independent noise. **Conclusion: the remaining ~3 mm is not an ICP problem** — map discretisation / construction accuracy / scan range noise. *(This floor conclusion about the score was later superseded by H12, which cleared 99.9 without touching refinement; the floor conclusion about refinement itself still stands.)* Final result of the H8–H11 series: **99.8867** (`out/rk/gm_0.02.txt`).

### H12 — Constant map-frame offset → **adopted, target cleared**

Signed translation error, all 40 dev scenarios:

| frame | mean dx | mean dy | std dx | sign consistency |
| --- | --- | --- | --- | --- |
| **world** | **+2.659 mm** | −0.418 mm | 0.938 mm | **40/40 positive x**, 0.05 in y |
| body (rotated by GT yaw) | −0.469 mm | +0.493 mm | 2.313 mm | 0.10 / 0.25 |

Stable across every refinement variant measured (2.659–2.845 mm mean dx). World-frame (not body-frame) constant → the **prior map's frame is offset from ground truth by ~2.7 mm along x**; not a sensor/extrinsic error. Ruled out: map coordinate quantisation (float32, ~1.5e-5 m spacing).

| | score | mean e_t | median e_t | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- |
| GM 0.02 | 99.8867 | 3.054 mm | 3.119 mm | 2.659 | 1.185 |
| **GM 0.02 + `--bias-x-m 0.002659`** | **99.9381** | **1.585 mm** | 1.450 mm | 0.779 | 1.185 |

**+0.0514** — nearly 4× the entire gap to 99.9, from one constant. Worst scenario now 3.9 mm; along-aisle drops from dominant (34/40) to minority (16/40). Overfitting checks: LOO 1.599 mm vs in-sample 1.585 mm (0.9% gap); sign consistency 40/40, min +0.52 mm; stable across variants (2.66–2.85 mm); a two-parameter (x,y) fit is *worse* held-out (1.629 mm LOO vs 1.571 in-sample) — **only x corrected**. Risk if it doesn't transfer: ~−0.05, cannot cause an S-fine dropout (largest error 3.9 mm, 128× smaller than the 0.5 m threshold). **Final: 99.9381, SR@fine 1.000, mean e_t 1.585 mm** (`out/rk/gm02_bias.txt`).

### H13 — Camera: item catalog, vision-only benchmark, map-crop heuristic → **not merged**

Vision-only benchmark:

| variant | coverage | SR@fine among covered | score |
| --- | --- | --- | --- |
| items, in-sample, lidar range | 2/40 | 2/2 (e_t 4 mm, 10 mm) | 4.99 |
| items, in-sample, photo-only range | 2/40 | 2/2 | 4.99 |
| items, leave-one-out | 2/40 | **0/2** | 0.57 |
| MobileNetV2 ONNX embedding, LOO nearest-frame → ICP | 40/40 | 2/40 | 9.54 |

Map-crop heuristic (`gloc_vision_crop.py`):

| run | score | note |
| --- | --- | --- |
| `--no-vision-crop` | 99.854 | byte-identical to `gloc_pipeline.py` |
| crop, in-sample | 99.854 | poses differ at µm level |
| crop, LOO, fallback fitness 0.2 | **98.11** | wrong box's fitness 0.202 cleared the gate |
| crop, LOO, fallback fitness 0.35 | 99.854 | identical to the pipeline |

**Verdict:** honest but nearly empty (fires 2/40 frames); cannot be validated out-of-sample; kept as a harness only, **not merged into `gloc_pipeline.py`**.

### H14 — Porting `docs/slight_refinement.md`: the win was not where its author thought → **partially adopted, re-tuned**

`docs/slight_refinement.md` claims **99.908287**, mean e_t **2.410 mm**, from GICP + voxel 0.12 m + band weights `[1,1,2,2,1]` (against our `[1,2,2,1,1]`). Built `tools/gloc_pipeline_v2.py`.

Ablations on our tuned config (99.8867, no bias correction):

| variant | score | mean e_t | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- |
| ours, unchanged | 99.8867 | 3.054 mm | 2.659 | 1.185 |
| **+ voxel 0.12 m** | **99.9044** | **2.570 mm** | 2.008 | 1.318 |
| + band weights `1,1,2,2,1` | 99.8869 | 3.048 mm | 2.653 | 1.184 |
| + GICP (match 0.1) | 99.6555 | 9.649 mm | 9.516 | 0.676 |
| + GICP (match 0.3) | 99.8518 | 3.803 mm | 2.731 | 1.781 |
| + GICP + voxel (match 0.3) | 99.8854 | 2.942 mm | 2.041 | 1.408 |
| their full config, K=1 | 99.8862 | 2.927 mm | 2.032 | 1.400 |

**Their gain is the voxel downsample, not GICP** — GICP alone is the worst variant measured in the entire series. **Their headline number did not reproduce**: their config scores **99.8862 / 2.927 mm** here, not **99.9083 / 2.410 mm** as their document claims — flagged explicitly as a discrepancy in `docs/EXPERIMENTS.md` itself ("the residual gap is some detail their write-up omits… not chased further"). Band weights `[1,1,2,2,1]` vs `[1,2,2,1,1]`: a wash (+0.0002).

**The catch — bias absorption reverses the ranking.** Applying H12's correction:

| config | raw e_t | fitted x-bias | e_t after correction (LOO) |
| --- | --- | --- | --- |
| ours (GM 0.02, max_nn 100) | 3.054 mm | 2.659 mm | **1.599 mm** |
| + voxel 0.12 | 2.570 mm | 2.008 mm | 1.736 mm |
| + voxel 0.30 | 2.591 mm | 1.796 mm | 2.015 mm |
| their full config | 2.927 mm | 1.681 mm | 2.331 mm |

Every voxel variant is *worse* than not voxelising once corrected — the "gain" was bias absorption. **Lesson: correct the bias first, then rank.**

**Re-tuning under the corrected regime — `max_nn` is not flat after correction:**

| max_nn | 100 | 15 | **10** |
| --- | --- | --- | --- |
| raw e_t | 3.054 mm | 3.212 mm | 3.243 mm |
| fitted x-bias | 2.659 mm | 2.915 mm | 2.998 mm |
| corrected e_t (LOO) | 1.599 mm | 1.534 mm | **1.394 mm** |

Split-half validation (600 seeded 20/20 splits, bias fitted on one half, error on the other):

| config | held-out e_t | sd |
| --- | --- | --- |
| **max_nn 10 + GM 0.02** | **1.400 mm** | 0.107 |
| max_nn 10, no kernel | 1.451 mm | 0.112 |
| symmetric + GM 0.2 | 1.509 mm | 0.108 |
| GM 0.02, max_nn 100 (previous best) | 1.603 mm | 0.142 |
| + voxel 0.12 | 1.748 mm | 0.164 |

`max_nn 10 + GM 0.02` wins **593/600** splits. `max_nn 5` breaks down (9.4 mm raw) — a real optimum, not a monotone trend.

**Voxel × max_nn 10 interaction (addendum):**

| config | raw score | raw e_t | fitted bias | corrected e_t (LOO) | std dx |
| --- | --- | --- | --- | --- | --- |
| max_nn 10, no voxel (champion) | 99.8812 | 3.243 mm | 2.998 | 1.394 mm | 0.942 |
| max_nn 10 + voxel 0.03 | 99.8848 | 3.142 mm | 2.887 | 1.363 mm | 0.885 |
| max_nn 10 + voxel 0.045 | 99.8860 | 3.105 mm | 2.837 | 1.331 mm | 0.818 |
| **max_nn 10 + voxel 0.06** | 99.8904 | 2.985 mm | 2.687 | **1.316 mm** | 0.787 |
| max_nn 10 + voxel 0.075 | 99.8945 | 2.869 mm | 2.568 | 1.330 mm | 0.846 |
| max_nn 10 + voxel 0.09 | 99.8836 | 3.186 mm | 2.314 | 1.709 mm | 2.423 |
| max_nn 10 + voxel 0.12 | 99.6697 | 9.287 mm | −4.255 | 13.493 mm | 41.798 |
| max_nn 15 + voxel 0.12 | 99.6784 | 9.050 mm | −4.262 | 13.187 mm | 40.698 |
| max_nn 100 + voxel 0.12 | 99.9044 | 2.570 mm | 2.008 | 1.736 mm | 0.992 |

Below voxel 0.075 the combination helps slightly (plateau of four, 1.316–1.363 mm). At/above 0.09 with tight normals it's unstable: `max_nn 10 + voxel 0.12` puts scenario `000031` at **−265 mm** (still inside S-fine but drags the mean). **Not adopted, on the pre-registered rule** (>550/600 needed): voxel 0.06 wins only **488/600**, held-out 1.321 mm vs 1.400 mm — real but small (+0.003 score), not worth the stability cliff. Confirmed end to end: `max_nn 10 + voxel 0.06 + bias 0.002687` scores **99.9492 / 1.304 mm**, kept **on the shelf, not adopted**.

**Final result of H14:**

| | score | mean e_t | median e_t | mean e_r | worst |
| --- | --- | --- | --- | --- | --- |
| previous best (H12) | 99.9381 | 1.585 mm | 1.450 mm | 0.00429° | 3.904 mm |
| **new best** | **99.9465** | **1.379 mm** | 1.215 mm | 0.00352° | 3.131 mm |

Command: `tools/gloc_pipeline_v2.py --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002998`, using **none of v2's new flags** (verified byte-identical through v1). v2 exists to test GICP/voxel/band-vector; the winner came from re-tuning provoked by that test, not the ideas themselves.

**Note carried forward:** this exact `[1,2,2,1,1]`-weighted, un-shifted configuration is the one H24 later shows was compensating for a frame bug (see §F below) — scoring 99.9465 for the wrong reason.

### H24 — The z-frame band bug → **root-cause fix, adopted as production**

See §F below for full detail; summarised here for the ladder. Trigger: head-to-head with a co-worker's tree (`rohit-vr`) on a synthetic 300-set exposed that our `[1,2,2,1,1]` band weights were compensating for banding the scan in the wrong z-frame. Fix: `--band-z-shift` (shift scan +`SENSOR_HEIGHT_M` before banding) + revert to stock weights `[1,1,1,2,2]` (relabelled `legacy`).

| rung | his | ours (v2, z-shift, legacy weights) |
| --- | --- | --- |
| A5: crop 10, match 0.15, nn30 | 99.853490 | **99.8535** |
| F1: + crop 25, match 0.1, nn10, GM 0.02 | 99.881076 | **99.8811** |

Dev with final config: 99.8799 without bias, **99.9411** with `--bias-x-m 0.002999` (0.005 below the old H14 dev best of 99.9465, for a large gain on the synthetic 300). **Production command adopted:**

```
tools/gloc_pipeline_v2.py --band-z-shift --band-weights legacy
    --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002999
```
→ **99.9464**, 40/40, mean e_t **1.377 mm**.

Match-distance 0.3 was briefly recommended on 300-set evidence, then **withdrawn in H26** ("the 300-set is synthetic"); production match distance stays **0.1**.

### H25 — GICP done properly: the window schedule, not the covariance model → **candidate, dev best, not adopted**

H14 measured GICP as the *worst* refinement variant (99.6555 at match 0.1). Re-probing showed `gloc_pipeline_v2.py --icp-solver gicp` passes **raw** empirical covariances (open3d's plane regularisation never touches precomputed covariances) — it was covariance-weighted point-to-point with an inert `epsilon`. Built `tools/gloc_pipeline_gicp.py` with `--gicp-cov raw|plane`, `--gicp-knn`, `--map-cov crop|global`.

**Stage 1 — covariance model × KNN at match 0.1:**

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

**Diagnosis: the slides are a window problem, not a model problem.** Gross misses (e_t>20 mm) are always the same four scenarios (000019, 000027, 000031, 000036), each parked at exactly its FFT-peak init, 246/287/176 mm off along the aisle. Point-to-plane recovers from the same inits — H8's "initialisation is irrelevant" holds only for point-to-plane, not GICP.

**Stage 1c — coarse-to-fine schedule `0.3,0.1`:**

| model | knn | eps | raw score | raw e_t | fitted bias | LOO e_t | std dx | gross | held-out e_t | wins vs champion |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **raw** | **10** | — | 99.9094 | 2.415 mm | +2.237 | **1.171 mm** | **1.033** | 0 | 1.193±0.115 | **593/600** |
| raw | 20 | — | 99.8883 | 3.000 mm | +2.857 | 1.259 mm | 1.108 | 0 | 1.275±0.113 | 547/600 |
| plane | 10 | 1e-3 | 99.9143 | 2.247 mm | +2.016 | 1.251 mm | 1.183 | 0 | 1.263±0.123 | 495/600 |
| plane | 20 | 1e-3 | 99.8864 | 3.076 mm | +3.020 | 1.151 mm | 1.140 | 0 | 1.169±0.109 | 576/600 |
| plane | 20 | 1e-2 | 99.8865 | 3.102 mm | +3.017 | 1.180 mm | 1.063 | 0 | 1.191±0.093 | 587/600 |
| plane | 50 | 1e-3 | 99.8831 | 3.131 mm | +2.750 | 1.714 mm | 1.467 | 0 | 1.735±0.161 | 9/600 |

The schedule removes every gross miss. **Winner: raw covariances, knn 10, schedule 0.3→0.1** — LOO 1.171 mm, smallest dx spread (1.033), 593/600 vs champion.

**Stage 2 — at the winner, map-cov / voxel / kernel / schedule shape:**

| variant | raw score | raw e_t | fitted bias | LOO e_t | std dx | gross | held-out e_t | wins vs winner |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| winner (`sch_raw_k10`) | 99.9094 | 2.415 mm | +2.237 | 1.171 mm | 1.033 | 0 | 1.193±0.115 | — |
| single stage 0.3 | 99.8802 | 3.023 mm | +1.609 | 2.446 mm | 1.974 | 0 | 2.498±0.433 | 0/600 |
| single stage 0.3, knn 20 (= v2 H14) | 99.8518 | 3.803 mm | +2.596 | 2.588 mm | 1.645 | 0 | 2.621±0.535 | 0/600 |
| `--map-cov global` | 99.9083 | 2.445 mm | +2.259 | 1.180 mm | 1.024 | 0 | 1.199±0.115 | 248/600 |
| schedule 0.5,0.2,0.1 | 99.9091 | 2.423 mm | +2.243 | 1.171 mm | 1.026 | 0 | 1.189±0.116 | 361/600 |
| + voxel 0.06 | 99.9162 | 2.212 mm | +2.000 | **1.105 mm** | **0.904** | 0 | 1.122±0.112 | 449/600 |
| + voxel 0.12 | **99.9278** | 1.846 mm | +1.479 | 1.291 mm | 1.116 | 0 | 1.305±0.113 | 132/600 |
| + GM kernel k 0.5 | 98.8799 | 30.153 mm | −22.922 | 43.731 mm | 58.390 | 9 | 43.657±3.924 | 0/600 |
| + GM kernel k 1 | 99.5278 | 12.350 mm | −4.072 | 15.949 mm | 30.988 | 2 | 15.972±3.890 | 0/600 |
| + GM kernel k 2 | 99.5674 | 11.262 mm | −2.284 | 13.461 mm | 27.073 | 2 | 13.616±4.235 | 0/600 |

Robust kernels are **dead** for GICP at every scale (down-weights the large-residual correspondences the wide stage needs). `--map-cov global` is a numerical tie but halves refinement time. Voxel repeats H14 exactly: real gain, wins only 449/600 (below bar) — **on the shelf, not adopted.**

**Final result:**

| | score | SR@fine | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| | worst |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| previous champion (H14) | 99.9465 | 1.000 | 1.379 mm | 1.215 mm | 0.00352° | 0.764 mm | 0.941 mm | 3.131 mm |
| **GICP raw knn10, 0.3→0.1, bias 0.002237** | **99.9535** | 1.000 | **1.155 mm** | 1.031 mm | 0.00406° | 0.800 mm | **0.673 mm** | 3.104 mm |

Gain is **cross-aisle only**: |dy| 0.941→0.673 mm (−28%) — GICP's scan-side covariance fits rack faces better than a single map normal does.

Command: `tools/gloc_pipeline_gicp.py --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.3,0.1 --band-weights new --gicp-cov raw --gicp-knn 10 --bias-x-m 0.002237`.

**Runtime** (one core, precompute excluded, `tools/time_refine.py`):

| stage | gloc_v2 (p2plane+GM) | gloc_gicp | Δ |
| --- | --- | --- | --- |
| precompute, once/worker | 6.8 s | 6.8 s | — |
| FFT search per scan | 7.9 s | 7.9 s | identical |
| refine, K=5 | 32.6 s | 45.2 s | +12.5 s (×1.38) |
| **per scan** | **40.5 s** | **53.1 s** | **+31%** |

**Benchmark vs H24 production (bench_methods.py + stress_suite.py, `out/gicp/bench/`, `out/stress/core/matrix_gicp.md`):**

Dev 40, clean:

| method | score | SR@fine | mean e_t | median e_t | mean e_r | worst | sec/scene* |
| --- | --- | --- | --- | --- | --- | --- | --- |
| shipped `bl_bbs` | 97.7411 | 39/40 | (alias) | 4.45 mm | 0.1027° | 000014, 110 m | 4.2 (8w, unpinned) |
| `gloc_v2` H14 champion | 99.9465 | 40/40 | 1.379 mm | 1.215 mm | 0.0035° | 000034, 3.1 mm | 11.2 (6w) |
| **`gloc_gicp` H25** | **99.9535** | 40/40 | **1.155 mm** | **1.031 mm** | 0.0041° | 000032, 3.1 mm | 14.0 (6w) |

Split-half: **1.193±0.115 mm vs 1.405±0.108 mm, 593/600 wins** — clears the >550 bar.

Core stress suite (10 degradations, +/− vs `gloc_v2`): `gloc_gicp` recovers **+0/−0** overall and is more accurate on **10/10** tests (0.06–0.83 mm median gain), largest under sector occlusion (2.23→1.40 mm). No degradation exposes a GICP weakness in this suite; same scenarios hit/missed in all ten tests (search failures shared with gloc_v2).

**Verdict: on real data, `gloc_gicp` ≥ production on every row and better on accuracy on every row, for +26% wall time. Not adopted — team's call; the remaining unknown is the eval sensor.**

**Addendum, synthetic 300 (explicit request only, not evidence):** on this sensor model, GICP is *less* accurate than point-to-plane+GM: a 0.1 m final window leaves a third of the shrunk scan uncovered, GICP parks ~138 mm off; ending at 0.3 m recovers to 36 mm vs point-to-plane's 23 mm.

### H28 — Compute audit: what a production scan pays for that cannot change its output → **analysis; K=3/λ=0.3 adopted as defaults**

Analysis only, no new run for the audit itself; full argument in `docs/COMPUTE_AUDIT.md` (see §H below). Budget (`tools/time_refine.py`, one core, K=5, precompute excluded): v2 = 40.5 s = search 7.9 s (19%) + refine 32.6 s (81%); GICP = 53.1 s = 7.9 + 45.2.

**Measured output-neutral** (`docs/EXPERIMENTS.md` H28 table):

| # | computed | proof | share of scan | switch |
| --- | --- | --- | --- | --- |
| 1 | refining candidates 2–5 at λ=0 | H7/H20 byte-identity; H27 `--lazy-k` 160/160 skipped | **~64%** | `gicp_v2 --lazy-k`; `--k 1` anywhere |
| 2 | map normals/covariances re-estimated per crop, per candidate | co-worker C10 cache +0.00009; H25 `global` tie 248/600 | ~half of refinement | `gicp_v2 --map-cov global --cov-cache`; **no p2plane version in our tree** |
| 3 | 5 inverse FFTs per heading | H26 `--batch-bands` ≡, 6.4→4.6 s | ~5% | v3/gicp_v2 |
| 4 | full-res FFT over whole map, 120× | H26 `--coarse-to-fine 60` ≡, 6.4→2.3 s | ~10% | v3/gicp_v2 |
| 5 | per-worker precompute × N workers | co-worker C9 | ~1 s/scan at 40 scans | — |
| 6 | inert knobs (`--normal-radius`, `--gicp-epsilon` raw, K>5, band permutations) | H8/H25/H20/H14 | 0 | prune from help |
| 7 | dead solver branches | H10/H11/H14 | 0 (code weight) | leave in v1 |

Items 1–4 ≈ 85–90% of a production scan. Demonstrated (not projected): GICP tree at 0.96 s/scene sidecar / 3.04 CPU-s/scan vs 6.67/23.1 flags off, same poses (H27).

**Adoption — λ=0.3, K=3 become the defaults (same day).** Reason λ was never adopted before: clean dev cannot show it (every λ∈[0,10] with K≥3 is byte-identical there), so λ=0/K=5 was left as "safest" — actually the worst of both (5 refinements, 4 discarded). Now:

- `K_PEAKS=3`, `LAMBDA=0.3` are the defaults in `gloc_pipeline_v2.py`, `_v3.py`, `_gicp.py`, `_gicp_v2.py`. v1 keeps old defaults (frozen history). `--lazy-k` defaults on in v3/gicp_v2.
- **"Never write `--lambda 0` in a new command"** — it appears only in guard commands reproducing pre-H28 files.
- Evidence base: H19 (λ sweep, core suite: 0.3 = +5/−0), H20 (K sweep at 0.3: K=3 +1 over K=5, K=1 −5, 5/7/10 identical), H22 (harsh suite confirmation), H27 (`--lazy-k` at λ 0.3 skips 153/160, byte-identical).

**Level-0 guards** (`out/h28/`):

| pipeline | flags | reference (K5/λ0) | result |
| --- | --- | --- | --- |
| `gloc_pipeline_v2.py` | production search+ICP flags, bias 0 | `out/h2h/z_dev_f1.txt` | **byte-identical** |
| `gloc_pipeline_gicp.py` | H25 flags, bias 0.002237 | `out/gicp/final_gicp.txt` (99.9535) | **byte-identical** |
| `gloc_pipeline_gicp_v2.py` | fast stack, bias 0 | `out/gicp_v2/global.txt` | **byte-identical** |

Blend overrode the FFT argmax in 0/40 on each (clean dev has no alias to overrule) — "exactly why λ could never be chosen on dev." Per-scan sidecar with new defaults: v2 3.62 s/scene (6 workers, was ~11 at K5); gicp_v2 fast stack 1.04 s/scene.

**Sidecar cross-check** (`out/h28/*.meta.json`, `out/gicp/final_gicp.txt.meta.json`) confirms flag values quoted above: `v2_prod.txt.meta.json` has `k:3, lambda:0.3, band_z_shift:true, bias_x_m:0.002999, band_weights:"legacy"`; `gicp.txt.meta.json` and `final_gicp.txt.meta.json` both show `gicp_cov:"raw", gicp_knn:10, match_schedule:[0.3,0.1]` with bias 0.002237 (`final_gicp.txt` at K=5/λ=0, `gicp.txt` at the later K=3/λ=0.3 defaults) — consistent with the text. **Note:** as instructed, the *scores* themselves are not present in these sidecars (only runtime/params); every score above is quoted from `docs/EXPERIMENTS.md`, not derived from a sidecar.

---

## D. The scoreboard, reproduced in full

Verbatim from `docs/EXPERIMENTS.md`, "Scoreboard — every configuration worth reproducing" (all on dev Track A, 40 scenarios, 8 workers; `corr.` = score if the H12 x-bias correction is fitted per config leave-one-out):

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
| H14 | max_nn 10 + GM 0.02 + bias 0.002998 (bands `[1,2,2,1,1]`, match 0.1) | `tools/gloc_pipeline.py` | 99.9465 | 40/40 | 1.379 mm | 99.9459 | **retired (H24/H26): the `[1,2,2,1,1]` weights compensated the z-frame bug; 75.31/216 on the *synthetic* 300** |
| **H24** | **z-shift + legacy bands + match 0.1 + crop 25/nn10/GM 0.02 + bias 0.002999** | **`tools/gloc_pipeline_v2.py --band-z-shift`** | **99.9464** | 40/40 | 1.377 mm | — | **production** (frame fix instead of the weight hack; match 0.3 variant withdrawn in H26 — 300-set is synthetic) |
| H14 | + voxel 0.06 (bias 0.002687) | `tools/gloc_pipeline_v2.py` | 99.9492 | 40/40 | 1.304 mm | — | on the shelf: 488/600 split-half, below bar |
| H14 | max_nn 10 + voxel 0.12 | `tools/gloc_pipeline_v2.py` | 99.6697 | 40/40 | 9.287 mm | — | unstable: 000031 at −265 mm |
| H25 | GICP raw knn 10, single window 0.1 | `tools/gloc_pipeline_gicp.py` | 99.2884 | 40/40 | 20.151 mm | — | 3 scenarios sit at their FFT-peak init |
| **H25** | **GICP raw knn 10, schedule `0.3,0.1`, bias 0.002237** (bands `[1,2,2,1,1]`) | **`tools/gloc_pipeline_gicp.py`** | **99.9535** | 40/40 | **1.155 mm** | 99.9529 | **dev best; 593/600 vs H14 champion; core stress suite +0/−0, 10/10 more accurate** |
| H27 | H25 winner through `gloc_pipeline_gicp_v2.py --lazy-k --map-cov global --cov-cache --coarse-to-fine 60 --batch-bands`, bias 0 | `tools/gloc_pipeline_gicp_v2.py` | 99.9083 | 40/40 | 2.445 mm | — | same poses as H25 `--map-cov global` (tie); **0.96 s/scan vs 6.67**, 4 workers |
| H25 | same, under H24 search flags (z-shift, legacy bands), bias 0.002247 | `... --band-z-shift --band-weights legacy` | 99.9533 | 40/40 | 1.159 mm | 99.9527 | 600/600 vs the H24 config on dev |

Note (`docs/EXPERIMENTS.md`): "Benchmark sweeps (H15 onward) live in `out/bench/<param>/table.md` and are not repeated here" — those benchmark tables are outside this section's cited line ranges and are listed under Consciously Omitted.

---

## E. The refinement accuracy floor and the map-frame x-bias story

**The floor (H11, `docs/EXPERIMENTS.md`; also `docs/icp_refinement_research.md` §0).** Ten independent refinement variants (open3d + custom solvers, four kernels, three weightings, two objectives, 6/3 DoF) all converge within **0.6 mm of each other**. Best single (GM 0.02): 3.054 mm. Worst single: 3.183 mm. Oracle (best-per-scenario with GT): **2.800 mm** — still short of the 99.9 target (needs ≤2.53 mm). Minimum pairwise correlation of per-scenario error across variants: **0.833**. Ensembling (averaging best variants): **3.069 mm — worse than the single best**, because the shared component is bias, not independent noise.

**Finding the direction (H12).** Signed error, world frame:

| frame | mean dx | mean dy | std dx | sign consistency |
| --- | --- | --- | --- | --- |
| world | **+2.659 mm** | −0.418 mm | 0.938 mm | **40/40** positive x, 0.05 in y |
| body (rotated by GT yaw) | −0.469 mm | +0.493 mm | 2.313 mm | 0.10 / 0.25 |

Constant in **world** frame (not body frame) → a sensor-mounting error would rotate with heading and show up in the body-frame row instead; since it doesn't, the offset is a property of **the prior map's frame vs the ground-truth frame**, not of the sensor. Stable across every variant measured (mean dx range 2.659–2.845 mm):

| variant | mean dx | median dx | min dx |
| --- | --- | --- | --- |
| open3d GM 0.02 | 2.659 mm | 2.594 mm | 0.517 mm |
| open3d, no kernel | 2.783 mm | 2.716 mm | 0.572 mm |
| custom p2plane | 2.783 mm | 2.725 mm | 0.580 mm |
| custom symmetric | 2.845 mm | 2.856 mm | 0.879 mm |
| custom 3-DoF | 2.753 mm | 2.705 mm | 0.632 mm |
| Tukey 0.2 | 2.738 mm | 2.605 mm | 0.527 mm |

Ruled out: map coordinate quantisation — map is float32 with ~1.5e-5 m spacing at these coordinates, no grid coarser than that.

**The correction and its validation.** `--bias-x-m` subtracted at the output step only, after search/refinement/ranking. Result: GM 0.02 alone 99.8867/3.054 mm → **+bias 0.002659: 99.9381/1.585 mm** (+0.0514).

Overfitting checks (H12):
1. **LOO**: fit on 39, apply to the 40th, repeat — **1.599 mm LOO vs 1.585 mm in-sample** (0.9% gap).
2. **Sign consistency 40/40**, min +0.52 mm — no subset drives it.
3. **Stable across every refinement variant** (2.66–2.85 mm).
4. **Two-parameter (x,y) fit is worse held-out**: 1.571 mm in-sample but **1.629 mm LOO** — worse than x-only. Only x is corrected.

Risk statement: transfers if the offset belongs to the map/GT convention (shared) rather than to the 40 dev scenarios (not shared) — evidence favours the former. If wrong, cost ≈ −0.05 and it **cannot cause an S-fine dropout** (largest error 3.9 mm vs the 0.5 m threshold, 128× smaller).

**H14's split-half procedure**, applied more broadly: paired 20/20 split over **600 random splits**, bias fitted on one half, error measured on the other:

| config | held-out e_t | sd |
| --- | --- | --- |
| max_nn 10 + GM 0.02 | **1.400 mm** | 0.107 |
| max_nn 10, no kernel | 1.451 mm | 0.112 |
| symmetric + GM 0.2 | 1.509 mm | 0.108 |
| GM 0.02, max_nn 100 (previous best) | 1.603 mm | 0.142 |
| + voxel 0.12 | 1.748 mm | 0.164 |

Adoption bar, pre-registered from this point forward: **>550/600** wins against the current champion (used again in H25).

**Per-pipeline bias values, gathered from the corpus:**

| pipeline / config | bias-x-m | source |
| --- | --- | --- |
| GM 0.02, max_nn 100 (H12) | 0.002659 | EXPERIMENTS.md H12 |
| H14 champion, max_nn 10, GM 0.02, `[1,2,2,1,1]` weights, no z-shift | 0.002998 | EXPERIMENTS.md H14; README_SOLUTION.md §9.1/§11.9 |
| H14 + voxel 0.06 (shelved) | 0.002687 | EXPERIMENTS.md H14 addendum |
| H24 production, z-shift + legacy weights | 0.002999 | EXPERIMENTS.md H24; README_SOLUTION.md |
| H25 GICP, raw knn10, schedule, `[1,2,2,1,1]` weights | 0.002237 | EXPERIMENTS.md H25; `out/gicp/final_gicp.txt.meta.json` |
| H25 GICP under H24 search flags (z-shift, legacy) | 0.002247 | EXPERIMENTS.md H25 |

**Note on bias non-transferability (H26):** `docs/EXPERIMENTS.md` H26 explicitly ranks `BIAS_X_M` as "**wrong on any other map**, no GT to re-fit… no — ship 0" among hardcoded constants, and `README_SOLUTION.md` §9.1 says to drop the bias flag "for certain on any other map."

---

## F. H24 — the z-frame band bug in full

**Trigger** (`docs/EXPERIMENTS.md` H24): head-to-head with a co-worker's tree (`../rohit-vr/Eternal-TechQuest`) on one scorer, using a 300-scenario synthetic set (`scenarios/latest_scenarios`):

| | dev (40) | latest (300) | s/scene |
| --- | --- | --- | --- |
| ours, `gloc_pipeline_v2` production | 99.9465/40 | **75.31/216** | 5.1 |
| his, `bl_bbs/run.py` as committed | 99.9464/40 | **94.10/292** | 1.9 |

Same dev score, 19 points apart on the 300 — the diff explains it.

**Root cause.** The lidar scan is in the **sensor frame** (origin `SENSOR_HEIGHT_M = 1.0 m` above the floor). The five height bands are built from the **map's** z-extent (floor ≈ 0). Stock `bl_bbs` rasterises the *unshifted* scan against those bands, so every band boundary lands **1 m too low on the scan**. Stock `bl_ga/run.py` does the shift (`z = scan[:,2] + SENSOR_HEIGHT_M`, line 92); `bl_bbs` never did, and `tools/gloc_pipeline*.py` inherited the omission.

**Our `[1,2,2,1,1]` band weights were compensating for this bug.** With the bands 1 m off, doubling rows 2–3 happened to weight the racks, which fixed 000014 on dev. His ladder gives frame fix + original `[1,1,1,2,2]` weights → **+1.749155 → 99.853490**. Our H7 rung 5 gave weights hack → **+1.7494 → 99.8537**. Identical effect on dev; only one is a correct model of the sensor. On the 300 the hack costs 36 scenarios (H23, outside this section's cited range) because it is scan-specific; the frame fix costs none and removes 40 *more* aliases than the baseline. His notes had already flagged it: "the earlier tuned vectors were compensating for the z-frame bug, so they were reverted."

**Port fidelity** (`--band-z-shift` added to `tools/gloc_pipeline_v2.py`, default off, v1 untouched):

| rung | his | ours (v2, z-shift, legacy weights) |
| --- | --- | --- |
| A5: crop 10, match 0.15, nn30 | 99.853490 | **99.8535** |
| F1: + crop 25, match 0.1, nn10, GM 0.02 | 99.881076 | **99.8811** |

**The 300 — z-fix plus match-distance finding (H23, base config: v2, z-shift, legacy weights, crop 25, nn10, GM 0.02, K5, λ0, bias 0):**

| config | score | SR@fine | hits median e_t |
| --- | --- | --- | --- |
| ours as shipped | 75.31 | 216/300 | 123 mm |
| shipped baseline | 86.65 | 252/300 | 32 mm |
| his | 94.10 | 292/300 | 113 mm |
| z-shift, match 0.1 (= his config, our code) | 94.37 | 293/300 | 112 mm |
| z-shift, match 0.2 | 97.24 | 293/300 | 24 mm |
| **z-shift, match 0.3** | **97.25** | **293/300** | **23 mm** |

z-shift alone takes aliases 84→7. Match 0.3 takes the hits 112→23 mm on these 92 mm-residual synthetic scans. **Re-qualified in H26**: the 300-set is synthetic — the z-shift and retirement of `[1,2,2,1,1]` stand (dev evidence, second team, independently), but the match-0.3 recommendation is **withdrawn**; production stays at match 0.1.

**Byte-identity guards used to establish this:** the port reproduces his dev ladder exactly to 4 decimals (table above); `--band-z-shift` defaults off so v1's and all prior byte-identity guards are untouched; the fix and the retirement were "found independently by a second team," which is treated as corroboration rather than coincidence.

**Methodological note** (`docs/EXPERIMENTS.md` H24, verbatim in spirit): two teams reached the same dev score, 99.9465, by different routes, and only the second data set could tell which was right. One scenario (000014) carried the entire +1.75; a compensating hack and a correctness fix are indistinguishable at n=1. "The failure was not in the tuning — it was in accepting a one-scenario gain without asking *why* re-weighting height bands should fix an alias."

**H26 correction of the record**: `scenarios/latest_scenarios` is synthetic and unrepresentative (team's statement, 2026-09-17); it remains a smoke test only. Production reverted from the H23/H24 match-0.3 recommendation back to **match 0.1** (dev 99.9464 with z-shift + legacy weights + bias 0.002999).

---

## G. H25 GICP: full detail

Covered in narrative form in §C above. Key points restated for completeness against the task's explicit ask:

- **What H14 got wrong**: `gloc_pipeline_v2.py --icp-solver gicp` passed **raw** empirical 3×3 scatter covariances directly; open3d's plane regularisation `R·diag(eps,1,1)·Rᵗ` is applied only to covariances open3d itself derives from normals — with precomputed covariances, `epsilon` is verified inert (bit-identical poses for eps 1e-4…1e-1). So H14's "GICP" was covariance-weighted point-to-point with whatever anisotropy 20 neighbours happened to have.
- **The schedule**: `--match-dist-m 0.3,0.1` — a comma list; each stage runs `--icp-iters` from the previous stage's pose. Motivation: the four gross-miss scenarios in stage 1 (000019, 000027, 000031, 000036) each parked at exactly the FFT-peak init offset (246/287/176 mm along the aisle), and at a 0.1 m window GICP had no along-aisle correspondence left to pull back.
- **Stage-1 table** (covariance model × KNN, single window 0.1) and **stage-1c table** (schedule 0.3,0.1) and **stage-2 table** (map-cov/voxel/kernel at the winner) are all reproduced in full in §C above, exactly as in `docs/EXPERIMENTS.md`.
- **Final numbers**: 99.9535, SR@fine 1.000, mean e_t **1.155 mm**, median 1.031 mm, mean e_r 0.00406°, worst 3.104 mm; the entire gain over the H14 champion (99.9465/1.379 mm) is cross-aisle (|dy| 0.941→0.673 mm, −28%).
- **Runtime**: 53.1 s/scan single-core, precompute excluded, vs v2's 40.5 s (+31%); finer per-stage split in H27 (see §H). Paired concurrent-run sidecar: gloc_v2 11.2 s/scene, gloc_gicp 14.0 s/scene (6 pinned workers each).
- **Adoption status**: dev best, **not adopted** — team's call. The unresolved variable is the eval sensor; the synthetic-300 addendum shows GICP is *less* accurate than point-to-plane+GM under that (unrepresentative) sensor model, so the two refiners trade off depending on which sensor the eval set actually has.
- `docs/ICP_GICP_PATTERN.md`'s council decision (2026-09-17, no new simulations) summarises the GICP-vs-v2 pattern across the wider stress corpus (H16–H22, outside this section's read range, cited here only as background): **GICP wins when structure is complete but degraded** (clean dev 593/600; dev-stress 99.377 vs 99.298); **v2 wins when structure is incomplete** (sector occlusion, ring decimation ≥4, near-clip, ceiling loss — dev-hell 13/15 sets); **both fail together on far-clip** at any level. Decision: fix the coarse-stage far-clip initialisation first (benefits every pipeline including shipped_bbs); defer a hybrid GICP/v2 selector because per-scan data shows **zero divergent failures** on the core stress suite (+0/−0) — "nothing to route on yet."

---

## H. H28 compute audit: per-scan breakdown and the K=3/λ=0.3 adoption

Full source: `docs/COMPUTE_AUDIT.md` (H28). Per-scan time (`tools/time_refine.py`, one core per worker, threads pinned, search shared between refiners):

| stage | v2 production (p2plane+GM, K=5) | gicp (raw knn10, 0.3→0.1, K=5) |
| --- | --- | --- |
| precompute, once/worker | 6.8 s | 6.8 s |
| FFT search, 120 headings × 5 bands | 7.9 s (19%) | 7.9 s (15%) |
| refinement, 5 candidates | **32.6 s (81%)** | **45.2 s (85%)** |
| **per scan** | **40.5 s** | **53.1 s** |

Finer split of one GICP scan on one core (`000000`, H27): search ~6 s (21%), crop mask 5×0.13 s (2%), **covariance estimation on the five 25 m crops, 6–17 s (45%)**, GICP solves 5–12 s (30%). Co-worker's p2plane K=1 split: map normals 1.6–1.8 s of 2.92 s total — same shape, one candidate instead of five.

**Computed and measured to change nothing** (`docs/COMPUTE_AUDIT.md` §2, full table):

| # | computed | evidence output-neutral | share | already built as |
| --- | --- | --- | --- | --- |
| 1 | Refinement of candidates 2–5 at λ=0 | H7 K5/λ0 ≡ K1/λ0; H20 "K byte-identically inert at λ=0"; H27 `--lazy-k` 160/160 skipped, cmp-identical, sidecar 9.99→3.81 s/scene, CPU 1490→537 s; co-worker `bbs_blend` K1/3/5 all 99.881095 | **4/5×81%≈64%** (~26 s of 40.5) | `gicp_v2 --lazy-k` (exact any λ); `--k 1` (exact at λ=0 only) |
| 2 | Map-side normals/covariances re-estimated per 25 m crop, per candidate | co-worker C10: whole-map cache 16 s/105 MB → 2.92→1.86 s/scene, score 99.946439→99.946525 (+0.00009); `--map-cov global` tie 248/600; `--cov-cache` miss≡hit≡in-memory | ~half of refinement: ~45% of a GICP scan, ~36% of a K=1 p2plane scan | GICP: `gicp_v2 --map-cov global --cov-cache DIR`. **p2plane: nothing in our tree** |
| 3 | Five inverse FFTs per heading, one per band | H26 `--batch-bands` ≡, 6.4→4.6 s; co-worker C8 −18.9%, byte-identical `stats.csv` | ~28% of search ≈2.2 s (5%) | v3/gicp_v2 `--batch-bands` |
| 4 | Full-res (0.25 m) correlation over the whole map at all 120 headings | H26 `--coarse-to-fine 60` ≡, 6.4→2.3 s | ~64% of search ≈4.1 s (10%) | v3/gicp_v2 `--coarse-to-fine 60` |
| 5 | Map load+raster+FFT once per worker (N workers = N copies) | co-worker C9: hoisted, saved 1.02 s/call | fixed ~1 s/scan at 40 scans; →0 as scans grow | — |
| 6 | Inert knobs (`--normal-radius`, `--gicp-epsilon` raw, K=7/10, band permutations) | measured H8/H25/H20/H14 | 0 compute; sweep time only | prune from help text |
| 7 | Dead solver branches (`custom`, dof 3, weights, symmetric, `--icp-robust*`, `--icp-voxel-m`) | H10/H11/H14, measured null/worse | code weight only | leave in v1 as history |
| 8 | Crop radius 50 instead of 25 | H15: +0.011 for 2.5× time; already declined | not spent | keep 25 |

**Items 1–4 ≈ 85–90% of a production scan (26+3.6+2.2+4.1≈36 of 40.5 s).** Not a projection: `gicp_v2 --lazy-k --map-cov global --cov-cache --batch-bands --coarse-to-fine 60` runs H25's exact configuration at **0.96 s/scene sidecar, 3.04 CPU-s/scan** vs **6.67 / 23.1 flags off, same poses** — H27's 6.5× wall / 7.6× CPU. Co-worker's p2plane build got 6.61→1.86 s/scene from items 2–5 alone.

**The gap, stated plainly**: for the production p2plane path only items 3–4 have a switch (in v3); item 1 is available as `--k 1`; item 2 exists only in the GICP tree and `../rohit-vr`.

**Needs slight experimentation, not run** (`docs/COMPUTE_AUDIT.md` §3): `--icp-iters 30` on p2plane/the 0.1 stage; `--nms-radius-m` at λ=0; yaw step 3°; coarse-to-fine with `--band-z-shift` on the shipped bias; per-worker precompute; GICP crop radius; thread pinning; the 0.3 m first stage on the p2plane path.

**Not waste** (`docs/COMPUTE_AUDIT.md` §4): the GICP 0.3 m schedule stage; max_nn 10/knn 10; GM 0.02; `--band-z-shift` + bias; K=5 if λ>0 is adopted (recovers +5 scenarios under damage per H19/H20, and `--lazy-k` keeps it cheap); crop 25.

**Adoption of K=3, λ=0.3 as production defaults**, same day as the audit. Motivating question (team's): why was production still running `--lambda 0` when H19/H20 had already found the value? Answer: λ was never adopted because clean dev cannot distinguish it (every λ∈[0,10] with K≥3 is byte-identical there), so λ=0/K=5 was left as "safest" — which the audit shows is actually the worst combination (5 refinements per scan, 4 discarded).

Changes made in the same pass:
- `K_PEAKS=3`, `LAMBDA=0.3` as defaults in `gloc_pipeline_v2.py`, `_v3.py`, `_gicp.py`, `_gicp_v2.py`, each with a comment citing this entry. `--k`/`--lambda` help text updated. v1 keeps K=5/λ=0 (frozen history).
- `robustness_sweep.py` presets `gloc_v2`/`gloc_gicp` use K3/λ0.3.
- `cmds.md`, `README_SOLUTION.md`, `docs/PIPELINES.md` all carry the rule: **"never write `--lambda 0` in a new command"** — it appears only in guard commands reproducing pre-H28 files.
- `--lazy-k` defaults to on in v3/gicp_v2 (exact at any λ, per H27).

**Evidence base for the values themselves** (established before H28, cited by it): H19 (λ sweep, core suite: 0.3 = +5/−0), H20 (K sweep at 0.3: K=3 +1 over K=5, K=1 −5, K=5/7/10 identical), H22 (harsh-suite confirmation), H27 (`--lazy-k` at λ=0.3 skips 153/160 refinements, byte-identical).

**Level-0 guards** (`out/h28/`, K3/λ0.3 vs the old K5/λ0 reference file — all **byte-identical**):

| pipeline | flags | reference (K5/λ0) | result |
| --- | --- | --- | --- |
| `gloc_pipeline_v2.py` | production search+ICP flags, bias 0 | `out/h2h/z_dev_f1.txt` | byte-identical |
| `gloc_pipeline_gicp.py` | H25 flags, bias 0.002237 | `out/gicp/final_gicp.txt` (99.9535) | byte-identical |
| `gloc_pipeline_gicp_v2.py` | fast stack, bias 0 | `out/gicp_v2/global.txt` | byte-identical |

Per-scan sidecar with new defaults: v2 3.62 s/scene (6 workers, down from ~11 at K=5); gicp_v2 fast stack 1.04 s/scene. (Cross-checked directly against `out/h28/v2_prod.txt.meta.json`: `k:3, lambda:0.3, runtime_sec_per_scenario: 4.487` for that particular run — the sidecar's own per-scenario figure differs from the "3.62" quoted in the prose, both being wall-clock/40 under different concurrent load; consistent with the file's own standing caveat that sidecar wall figures reflect whatever else was running.)

**Bookkeeping fixed in the same pass** (`docs/EXPERIMENTS.md` H28, `docs/COMPUTE_AUDIT.md` §5): the synthetic-300 addendum written for H25 had been mis-filed under H26 and was moved; `cmds.md` had two §11 sections, renumbered; `README_SOLUTION.md` §5 called v1 "the main pipeline," now points at `docs/PIPELINES.md`.

**"What is now established" and "Untested / next"** (`docs/EXPERIMENTS.md`, end-of-file synthesis sections, quoted in full since the task asks for what was accepted/rejected):

Established:
- Truth is in the top-5 peaks for all 40 scenarios; candidate generation is not the bottleneck, ranking is.
- BEV/FFT correlation is the best available ranker alone (right 39/40); ICP fitness discriminates near-identical bays at ~10⁻³, the same order as its own noise, so *replacing* correlation with it makes things worse.
- Fitness is not worthless — only worthless in isolation; kept as a tie-break weighted against the FFT deficit (H5) it supplies exactly the needed evidence for the one case correlation gets wrong.
- Methodological trap recorded so it is not repeated: comparing the true candidate's margin against a noise band is necessary but not sufficient — the operational rule picks the best-*scoring* candidate, which need not be the true one; this exact mistake produced a false "SEPARABLE" verdict in H4's first analysis pass.
- Refinement has a floor on this map, not ICP's fault (H11); the shared bias is a constant +2.7 mm in world x, sign-consistent 40/40 (H12); correct the bias first, then rank — voxel downsampling is the worked example of what happens if you don't (H14); under the corrected regime, consistency beats raw accuracy — max_nn 10 validated 593/600 (H14); redescending kernels are tighter cutoffs, not softer ones (H9); correspondence re-weighting cannot fix the aisle degeneracy (H10); a first implementation's negative result is about the implementation, not the idea (symmetric ICP 88.43→99.88, and H4's false SEPARABLE verdict) (H11); crop radius has no interior optimum, unlike match distance (H15, outside this section's cited range but referenced here as it appears in this synthesis block).

Untested / next (verbatim list, abbreviated numbers only):
- Benchmark series (crop radius done H15, match distance done H15b — outside cited range).
- λ under degradation — done (H17, outside cited range); decision on λ=0.3 strict vs λ=3 recommended pending at time of writing (superseded in practice by the H28 K=3/λ=0.3 adoption recorded above).
- Voxel 0.06 (99.9492) — one flag from adoption, failed the pre-registered 550/600 bar at 488/600; worth re-testing with a wider n.
- Does the map-frame offset transfer to eval? Unknowable without eval GT; `--bias-x-m 0` is the fallback, costs ~0.056 on dev.
- Eval-set aliasing insurance: dev has zero aliasing left, so λ and K=5 are inert there and untested where they matter.
- Camera as a second signal — H13's track, not a refinement question.
- **Adopting GICP (H25)**: dev 99.9535, 593/600 vs champion, core stress suite +0/−0 and more accurate on all ten tests, +26% wall. **Decision pending**; the synthetic 300 is not evidence.
- Not worth re-running: GICP as a single-window solver, GICP with robust kernels, normal-space weighting, band weights in ICP, 3-DoF, annealed/multi-scale for point-to-plane, synthetic data, ensembling refinements, fitting a y-bias.

---

## I. The current pipeline registry (`docs/PIPELINES.md`)

Verbatim registry, last full pass 2026-09-17 (H28). Selection defaults for every pipeline: **`--k 3 --lambda 0.3`** (adopted H28); a command with `--lambda 0` is either a pre-H28 guard reproduction or a mistake.

Terms: **shipped bbs** = only the untouched `baselines/bl_bbs/run.py` (97.7411). **dev** = `scenarios/dev/A`, the only validation set; `scenarios/latest_scenarios` (300) is synthetic and never a basis for a score or decision. **per-scan cost** = single-core seconds, threads pinned, precompute excluded, from `tools/time_refine.py`/H27, unless marked "sidecar." **guard** = the command/file pair proving lineage byte-for-byte.

### Lineage tree

```
baselines/bl_bbs/run.py  (shipped bbs, 97.7411)
   │  transcribed with legacy flags (bit-exact)
   ├── tools/bbs_blend.py           H5   FFT + top-K + ICP + λ-blend        99.4922
   └── tools/gloc_pipeline.py  v1   H7   report fixes + blend, all flags    99.9465 (bias)
          └── gloc_pipeline_v2.py   H14  v1 + gicp/voxel/band-vector,
                                    H24  + --band-z-shift  ── PRODUCTION    99.9464
                 ├── gloc_pipeline_v3.py       H26  v2 + map-agnostic add-ons (all off = v2)
                 └── gloc_pipeline_gicp.py     H25  v2 search + GICP-only refine   99.9535 (dev best)
                        └── gloc_pipeline_gicp_v2.py  H27  + exact speed-ups + map-agnostic (all off = gicp)

../rohit-vr/Eternal-TechQuest/baselines/bl_bbs/run.py   co-worker: shipped bbs edited in place;
                                                          its accepted config == our v2 production numerics
```

### Localisers (every file, status, best dev score, cost, which flags matter)

| file | lineage / guard | status | best dev score (exact flags) | last real-data benchmark | per-scan cost | flags measured to matter | flags measured inert |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `baselines/bl_bbs/run.py` | shipped bbs, the origin | reference | **97.7411**, 39/40 (000014 alias); `--workers 8` | stress core matrix: 37–40/40 per test | sidecar 4.2 s/scene, 8w unpinned; legacy complex FFT | crop (5→25: +0.36), match (0.3→0.15: +0.09) | — |
| `baselines/bl_ga/run.py` | shipped | reference | 27.95, 5/40, seed 0 | H16 sweeps only | 10.3 s/scene | — | — |
| `baselines/bl_retrieval_gicp/run.py` | shipped | reference | 7.63, 0/40 | H16 | 23.3 s/scene (+hidden 67% DB build) | — | — |
| `baselines/bl_vpr_rerank/run.py` | shipped; re-ranks another method's top-K | reference | 97.7411 (=bl_bbs input, no-op) | — | — | — | — |
| `tools/bbs_blend.py` | search "identical to bl_bbs"; ICP at baseline defaults | superseded (H5) | 99.4922, 40/40; `--k 5 --nms-radius-m 2.5 --lambda 1.37` | H15 blend arm (crop 5) | sidecar ~1.4 s/scene (fast FFT arm) | λ (0→1.37 fixes 000014), crop | K>5 |
| `tools/gloc_pipeline.py` (v1) | legacy flags ≡ shipped bbs bit-for-bit | superseded by v2 only by lacking `--band-z-shift`; historical home of H9–H11 solver experiments; keeps K5/λ0 defaults (frozen) | 99.9465, 40/40; `--k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002998` | H16–H22 stress sweeps (as `gloc_v1_production`) | = v2 | crop 25, match 0.1, max_nn 10 (after bias correction), GM 0.02, bias | `--normal-radius`, `--icp-dof 3`, `--icp-weights`, `--icp-objective symmetric`, `--icp-robust*`, `--icp-solver custom` (fidelity check only) |
| **`tools/gloc_pipeline_v2.py`** | v1 with `--k 5 --lambda 0` byte-identical; same legacy rung-0 guard | **PRODUCTION** (H24; README §9.1) | **99.9464**, 40/40, 1.377 mm; `--band-z-shift --band-weights legacy --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002999`; bias 0 → 99.8811 | stress core as `gloc_v2`: +0/−0 vs GICP row | **40.5 s** (precompute 6.8 s/worker; search 7.9 s; refine K=5 32.6 s) | `--band-z-shift` (H24) | `--icp-voxel-m` (bias absorption, 488/600, shelved), `--icp-solver gicp` single-window (needs the schedule) |
| `tools/gloc_pipeline_v3.py` | v2 at defaults byte-identical (checked twice, H26) | experimental — ship only if eval may be another building/rig | 99.8811 bias 0 with all add-ons off; full agnostic stack 99.8789/40, + dev bias 99.9421 (K3/λ0.3); rig −0.3 m 99.8789, rot90 +0.7 m 99.8792 (v2: 89.49/75.46) | H26 tables; stress suite not run | search 6.4→4.6 s (`--batch-bands`) →2.3 s (`--coarse-to-fine 60`), byte-identical; 16 s/scene sidecar at 5w everything on | `--auto-sensor-height --z-source floor` + profile (rig test), `--match-dist-m 0.3,0.1` when the grid moves | `--profile-bands auto` (7 bands ≈5), CV band weights (≈stock), `--profile-nms/--profile-k` (never evaluated) |
| **`tools/gloc_pipeline_gicp.py`** | v2 search verbatim; raw/knn20/crop/match0.3 ≡ v2 `--icp-solver gicp` | **candidate** — dev best, not adopted (team's call) | **99.9535**, 40/40, 1.155 mm; `--k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.3,0.1 --band-weights new --gicp-cov raw --gicp-knn 10 --bias-x-m 0.002237`; under H24 search flags + bias 0.002247: 99.9533 | stress core as `gloc_gicp`: +0/−0, more accurate 10/10; 593/600 split-half vs v2 | **53.1 s** (refine K=5 45.2 s, +31% vs v2) | window schedule (mandatory), knn 10, bias | `--gicp-cov plane` (tie), `--gicp-epsilon` with raw (bit-identical), `--map-cov global` (tie, 2× faster refine); dead: robust kernels, knn 50 |
| `tools/gloc_pipeline_gicp_v2.py` | gicp at defaults byte-identical (`--lazy-k` on by default since H28) | **recommended runner for the H25 config** (H27); experimental for agnostic flags | same poses as gicp: 99.9094 bias 0 (≡ `global` 99.9083 with fast stack); agnostic stack dev 99.9053, rig 99.9052, rot90 99.9058; + dev bias 99.9474/1.328 mm at K3/λ0.3 (2.0 s/scan) | H27; stress suite not run | fast stack `--lazy-k --map-cov global --cov-cache out/cov_cache --batch-bands --coarse-to-fine 60`: **0.96 s/scene sidecar, 3.04 CPU-s/scan** (4w) vs 6.67/23.1 flags off | `--lazy-k` (exact any λ), cov cache (exact) | `--gicp-cov-radius profile` (rejected: 99.6504) |
| `../rohit-vr/Eternal-TechQuest/baselines/bl_bbs/run.py` | co-worker: shipped bbs edited in place (K=1, crop25, z-shift, legacy bands, match 0.1, max_nn 10, GM 0.02, bias 0.002999) — same numerics as our v2 production | co-worker's accepted build | **99.946525**, 40/40, 1.375 mm; `--workers 8 --fast-normals`; bias 0 → 99.881076 | their `BENCHMARK.md` (dev only) | **1.86 s/scene** sidecar, 8w, in Docker (6.61 stock → 3.71 C5/C6 → 2.92 C8/C9 → 1.86 C10 normals cache) | crop 25, z-frame, match 0.1, nn 10, GM, bias; `--fast-normals` cache (+0.00009) | GICP (99.8737; with nn10 → 99.21, single window), voxel, robust kernels on GICP, finer grid, K>1 |

### Support tools (not localisers)

| file | role | status |
| --- | --- | --- |
| `tools/map_precompute.py` | per-map profile JSON; 31 s once per map | H26, used by v3/gicp_v2 `--profile` |
| `tools/make_variant_map.py` | rotated/translated/rig-shifted/tiled copies of map+GT | H26; `out/variants/{rig,rot90}` built, 2×2 tile not run |
| `tools/gloc_vision_crop.py` | camera-item map-crop harness around v1 | H13 harness, not merged (fires on 2/40) |
| `tools/vision_loc.py` | vision-only viability benchmark | H13; LOO 0.57 |
| `tools/bench_param.py`, `bench_methods.py`, `bias_loo.py`, `icp_metrics.py`, `time_refine.py` | measurement | see EXPERIMENTS.md tooling table |
| `tools/robustness_sweep.py`, `robustness_gate.py`, `stress_suite.py`, `degrade_scan.py` | degraded-real-scan validation | H16–H22, H25 |
| `tools/proto_farclip_fallback.py`, `tools/proto_farclip_topnyaw.py` | H29 far-clip fallback prototypes | H29, isolated lanes only, not adopted |

### Which one to run (verbatim)

- **Submit**: `gloc_pipeline_v2.py` with the production command (README §9.1).
- **Far-clipped scans (H29)**: optional cheap branch, +1–2 scans/set on far-clip sets, never fires on clean data; not wired into any pipeline.
- **Best dev number**: `gloc_pipeline_gicp.py` (or ~7× cheaper via `gloc_pipeline_gicp_v2.py` fast stack). Not adopted: +0.007 dev, but less robust to a range-biased sensor, +31% single-core.
- **Unknown building or rig**: `gloc_pipeline_v3.py` (p2plane) or `gloc_pipeline_gicp_v2.py` (GICP) with the agnostic flags.
- **Reference rows for any table**: shipped bbs `out/sub_bbs.txt`, production `out/v2/final_v2.txt` (H14 flags) / `out/h2h/z_dev_md03_bias.txt` (H24 flags), GICP `out/gicp/final_gicp.txt`.

---

## J. Consciously omitted

The following were deliberately not read in full, per the task's own scope (the source list explicitly bounds `docs/EXPERIMENTS.md` to lines 1–1195, 2073–2506, 2787–2989), or were out of scope for a lineage/accuracy section:

- **`docs/EXPERIMENTS.md` lines 1196–2072** — this covers H15 through H23 (benchmark sweeps: crop radius, match distance, the H16 degradation-mode plan and H17–H22 robustness/stress-suite work, and H23's match-distance finding on the synthetic 300). The task's own instructions bounded the read to skip this range, and `docs/EXPERIMENTS.md` itself says "Benchmark sweeps (H15 onward) live in `out/bench/<param>/table.md` and are not repeated here." I have only the second-hand summaries of H15–H23 that are cross-referenced from H24/H25/H26/H27/H28 (e.g. the H19/H20 λ/K evidence, the H23 300-set match-distance finding, the H18 core stress suite) and have flagged those citations as such rather than presenting them as independently verified.
- **`docs/EXPERIMENTS.md` lines 2507–2786 (H26, H27)** — outside the instructed ranges (2073–2506, 2787–2989), but I read this contiguous span anyway because H28 and `docs/PIPELINES.md` depend on it directly (map-agnosticism, the GICP speed-ups) and skipping it would have left the lineage tree and the compute-audit narrative incoherent. I have summarised H26/H27 in §C and cited them elsewhere, but did not subject them to the same exhaustive per-table treatment given to H1–H14/H24/H25/H28 — treat the H26/H27 material here as accurate but secondary to the section's core mandate.
- **H29 (far-clip fallback)** — mentioned only where other sources (`docs/ICP_GICP_PATTERN.md`, `docs/PIPELINES.md`) cite it; not in `docs/EXPERIMENTS.md`'s instructed ranges and not separately read in full.
- **`docs/SYNTHETIC_DATA.md`, `docs/SYNTHETIC_DATA_V2.md`, `docs/MAP_AGNOSTIC.md`, `docs/H16_ROBUSTNESS_PLAN.md`, `docs/DEGRADE_GUIDE.md`** — referenced by the read documents but not on the task's source list; not opened.
- **`cmds.md`** — referenced repeatedly by every doc read (as the copy-pasteable command list) but not on the task's source list; not opened.
- **`docs/BASELINES.md` beyond "the first ~150 lines"** — the task said to skim only the bl_bbs/bl_ga/scoring portion; I read to line 150, which covers `bl_bbs`, `bl_retrieval_gicp`, `bl_ga`, `bl_vpr_rerank`, the results table, and the start of the `bl_ga` per-band-fitness and crossover discussion. Anything past line 150 (further `bl_ga` crossover detail) was not read.
- **`out/` sidecars beyond the four headline runs checked** — I opened `out/gicp/final_gicp.txt.meta.json`, `out/h28/v2_prod.txt.meta.json`, `out/h28/gicp.txt.meta.json`, and `out/h28/gicp_v2_fast.txt.meta.json` to cross-check flag values (K, λ, bias-x-m, band weights, match schedule) against the prose in `docs/EXPERIMENTS.md`/`docs/PIPELINES.md`. All four sidecars' `params` blocks matched the prose exactly. I did not open every `.meta.json` under `out/h2h/`, `out/gicp/`, `out/v2/` (dozens of files, mostly intermediate sweep points already tabulated in `docs/EXPERIMENTS.md`), since the task said scores are not in the sidecars and the tables in the main document are the citable source for scores; the sidecars only carry runtime/param confirmation.
- **The two earlier written reports** (`GLoc-Report-10-9-26.txt`, final score 99.854; `GLoc-Final-Report.txt`, final score 99.905537) were read in full and are the origin of several ladder items (H7's ported "report fixes," and the GICP+voxel+z-frame-fix result that independently prefigures H14/H24 in this repository's own log). Their internal numbers do **not** always match this repository's own re-measurement of nominally the same ideas (e.g. `GLoc-Final-Report.txt` §5.6 tabulates GICP at crop 10/25/30 m scoring 99.8737/99.8891/99.8852, which does not correspond cleanly to any single row in this repo's H14 GICP ablation, which used different band weights and a different crop-radius provenance) — this is flagged here rather than reconciled, since the two reports describe a different implementation (apparently the `rohit-vr` co-worker's own line of work, or an earlier draft of it) than the `tools/gloc_pipeline*.py` family this section's ladder tracks.

---

# Part II — Parameter benchmarks, degraded-data robustness, stress tuning, and the rohit-vr comparison


This section covers the H15–H29 experiment series in `docs/EXPERIMENTS.md`: the
clean-data parameter sweeps (H15), the degraded-real-data robustness campaign
(H16–H17, H29), the ten-test stress suite used to tune production parameters
(H18–H22), the pack-level benchmarks comparing production-v2 against GICP and
the shipped baseline (`reports/DEGRADED_DATA_REPORT.md` §3–§5), and the
head-to-head against the co-worker's independently-developed pipeline
(`../rohit-vr/Eternal-TechQuest/`). Every table below is reproduced from a
named source file; nothing is recomputed or estimated. Where two sources give
different numbers for what should be the same measurement, that is called out
explicitly rather than silently reconciled.

---

## A. Reference arms and trust guards

All benchmark numbers in H15 onward are measured against **two fixed arms**,
run through `tools/gloc_pipeline.py` (never through `baselines/bl_bbs/run.py`,
which is kept byte-for-byte untouched):

| Arm | Flags | Anchor score (clean dev, crop 5) |
| --- | --- | --- |
| **baseline** (`bl_bbs` numerics) | `--k 1 --lambda 0 --band-weights legacy --match-dist-m 0.3 --normal-max-nn 30` | **97.7411** |
| **blend** (H5) | `--k 5 --nms-radius-m 2.5 --lambda 1.37`, otherwise as above | **99.4922** |

*(`docs/EXPERIMENTS.md` H15 setup; `cmds.md` §12.)*

**Guards that make the numbers trustworthy:**
- The baseline arm at crop 5 is **byte-identical** to `out/sub_bbs.txt` (the
  literal shipped-baseline submission) — verified in H15 and re-verified by
  every downstream harness (`bench_param.py`'s self-check prints `GUARD PASS`
  before trusting a sweep).
- Both arms reproduce their anchor score exactly (97.7411 / 99.4922) before any
  sweep row is trusted.
- `--fast-fft` and `--floor-index` are on throughout; both are byte-identical
  to the legacy path (verified separately), so they change only wall-clock
  time (~3.4 s/scenario faster than the stock baseline in the H15 timing
  regime), never the score.
- The same two-parameter sweep (crop, match distance) was independently rerun
  through the **unmodified shipped** `baselines/bl_bbs/run.py` via a
  runtime monkey-patch (`tools/run_baseline_crop.py` /
  `run_baseline_match.py`), never editing `baselines/`. Those "shipped" tables
  reproduce `out/sub_bbs.txt` byte-identically at the shipped defaults (crop 5,
  match 0.3) and match the `gloc_pipeline` baseline arm to 4 decimals at every
  swept value (§B below) — i.e. the `gloc_pipeline` baseline arm is a faithful
  transcription of the real shipped numerics, not an approximation of them.

A separate, single-row harness self-check (`out/bench/_drycheck/table.md`) at
band-weights `[1,2,2,1,1]`, λ = 1.37, crop 5, scores **99.5153**, SR 40/40,
sec/scene 0.73, mean e_t 9.577 mm, median e_t 4.331 mm, mean e_r 0.09966,
|dx| 4.644, |dy| 7.049 — a `bench_param.py` dry-run artifact, not part of the
main crop/match sweeps.

---

## B. H15 — clean-data parameter sweeps: crop radius and match distance

### B.1 ICP crop radius, 5–50 m

Source: `docs/EXPERIMENTS.md` H15; `out/bench/crop-radius-m2/table.md` (adds
`|dx|`/`|dy|`); `out/bench/crop-radius-m/table.md` (single-row guard at crop 5).

**Baseline arm**

| crop (m) | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5 | 97.7411 | 39/40 | 1.12 (0.68†) | 2765.434 mm | 4.449 mm | 0.10273 | 2760.526 | 7.130 |
| 8 | 98.0231 | 39/40 | 1.16 (0.77†) | 2759.679 mm | 4.511 mm | 0.03004 | 2758.533 | 2.353 |
| 10 | 98.0558 | 39/40 | 1.19 (0.80†) | 2759.161 mm | 4.161 mm | 0.02004 | 2757.956 | 2.431 |
| 12 | 98.0593 | 39/40 | 1.21 (0.84†) | 2759.273 mm | 4.469 mm | 0.01491 | 2758.215 | 2.237 |
| 15 | 98.0745 | 39/40 | 1.23 (0.79†) | 2758.851 mm | 4.103 mm | 0.01177 | 2757.890 | 2.124 |
| 20 | 98.0873 | 39/40 | 1.36 (1.00†) | 2759.172 mm | 3.921 mm | 0.00930 | 2758.244 | 1.967 |
| 25 | 98.0967 | 39/40 | 1.51 (0.99†) | 2759.008 mm | 3.775 mm | 0.00792 | 2758.138 | 1.864 |
| 30 | 98.0997 | 39/40 | 1.73 (1.22†) | 2758.943 mm | 3.759 mm | 0.00727 | 2758.084 | 1.870 |
| **50** | **98.1078** | 39/40 | 2.73 (1.93†) | 2758.788 mm | 3.579 mm | 0.00541 | 2757.920 | 1.831 |

**Blend arm (λ = 1.37)**

| crop (m) | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5 | 99.4922 | 40/40 | 1.41 (1.00†) | 10.187 mm | 4.331 mm | 0.10080 | 5.244 | 7.104 |
| 8 | 99.7727 | 40/40 | 1.52 (1.16†) | 5.236 mm | 4.480 mm | 0.02938 | 4.061 | 2.304 |
| 10 | 99.8052 | 40/40 | 1.64 (1.16†) | 4.715 mm | 4.060 mm | 0.01986 | 3.488 | 2.367 |
| 12 | 99.8085 | 40/40 | 1.77 (1.20†) | 4.840 mm | 4.446 mm | 0.01474 | 3.762 | 2.200 |
| 15 | 99.8240 | 40/40 | 2.18 (1.51†) | 4.536 mm | 4.086 mm | 0.01152 | 3.558 | 2.087 |
| 20 | 99.8365 | 40/40 | 2.80 (1.93†) | 4.281 mm | 3.907 mm | 0.00910 | 3.339 | 1.951 |
| 25 | 99.8464 | 40/40 | 3.77 (2.58†) | 4.077 mm | 3.713 mm | 0.00729 | 3.187 | 1.853 |
| 30 | 99.8495 | 40/40 | 4.71 (3.21†) | 4.020 mm | 3.690 mm | 0.00656 | 3.142 | 1.861 |
| **50** | **99.8574** | 40/40 | 9.54 (7.32†) | 3.862 mm | 3.476 mm | 0.00496 | 2.978 | 1.819 |

† = value recorded in the separate `crop-radius-m2` run of the identical
sweep. **Scores, SR, mean/median e_t, mean e_r, |dx|, |dy| are identical
between the two files at every row**; only `sec/scene` differs, by roughly
30–45%, in every row, on both arms. This is a genuine discrepancy between two
timing measurements of the same sweep (not present in the match-distance
sweep, where the two recordings agree exactly — see B.2) and is attributed to
machine load at capture time rather than a code change, consistent with this
project's own documented caution that wall-clock figures are noisy under
concurrent load. **Do not treat either sec/scene column as more authoritative
than the other**; the relative shape (monotonically increasing with crop,
~0.8x cost ratio between arms at small crop, diverging at crop 50) is
consistent across both.

**Reading (docs/EXPERIMENTS.md H15).**
- **Monotone and saturating, no interior optimum** — unlike match distance
  (a sharp peak), crop radius only ever helps, with steeply diminishing
  returns: on the blend arm, 5→50 is worth +0.3652 total, and **crop 25
  alone captures 97% of that gain** (+0.3542) at 2.7x the runtime instead of
  6.8x.
- **Read the baseline arm's median, not its mean.** Its mean e_t is frozen at
  ~2759 mm at every radius because of one 110 m alias (scenario 000014) that
  no refinement can fix; the median (3.58→4.45 mm) is the informative column
  and tracks the blend arm's mean closely (3.58 vs 3.86 mm at crop 50).
- **The two arms improve by nearly the same amount at every step** (+0.2820
  vs +0.2805 at 5→8; +0.0094 vs +00099 at 20→25) — crop radius acts purely on
  refinement quality, independent of candidate selection; the blend's
  constant ~1.75-point edge (one recovered alias) neither grows nor shrinks.
- **Almost all of the early gain is rotational**: mean e_r falls 0.1027 →
  0.0300 (3.4x) between crop 5 and 8 while median e_t barely moves (in fact
  gets slightly worse, 4.449→4.511 mm). A 5 m crop is narrower than the rack
  pitch (a straight corridor, no cross-aisle structure to fix heading
  against); 8 m reaches the first cross-aisle feature.
- **Runtime grows far slower than r²**: normalising the blend arm's time by
  (r/5)² falls from 0.42 at r=8 to 0.068 at r=50 — cost scales closer to
  r^0.8, because fixed per-candidate overhead (KD-tree build, normal setup)
  dominates at small radii.
- **Nothing drops out of S-fine at any radius, either arm.** `MIN_CROP_POINTS
  = 100` never triggers even at crop 5.
- **Why 25, not 50, in production:** the +0.011 that 50 buys over 25 costs
  2.5x the runtime; production pairs the crop with match distance 0.1 and
  `max_nn 10`, where extra map matters even less. 25 m is the production
  operating point; 50 m only answers "where does this saturate."

### B.2 Match distance, 0.08–1.0 m — the blend arm breaks the H8 cliff but dies at 0.5

Source: `docs/EXPERIMENTS.md` H15; `out/bench/match-dist-m/table.md` (this
file's `sec/scene` values match the EXPERIMENTS.md text exactly, row for row —
no discrepancy here). Shipped default is 0.3 m (◄); production uses 0.1 m.

**Baseline arm**

| match-dist-m | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.08 | 97.6370 | 39/40 | 0.75 | 2777.374 mm | 3.720 mm | 0.01560 | 2775.323 | 6.379 |
| 0.10 | 97.8295 | 39/40 | 0.74 | 2768.517 mm | 3.890 mm | 0.08180 | 2764.667 | 5.785 |
| 0.12 | 97.8301 | 39/40 | 0.74 | 2768.042 mm | 4.221 mm | 0.08015 | 2764.130 | 5.819 |
| 0.15 | **97.8351** | 39/40 | 0.74 | 2767.001 mm | 4.257 mm | 0.07514 | 2763.061 | 5.831 |
| 0.30 ◄ | 97.7411 | 39/40 | 0.75 | 2765.434 mm | 4.449 mm | 0.10273 | 2760.526 | 7.130 |
| 0.50 | 97.4954 | 39/40 | 0.75 | 2781.823 mm | 6.394 mm | 0.17164 | 2776.855 | 8.382 |
| 1.0 | 96.2088 | 39/40 | 0.74 | 2809.441 mm | 20.573 mm | 0.39877 | 2799.223 | 17.523 |

**Blend arm (λ = 1.37)**

| match-dist-m | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.08 | 99.3865 | 40/40 | 1.04 | 16.877 mm | 3.507 mm | 0.01520 | 14.820 | 6.396 |
| 0.10 | 99.5790 | 40/40 | 1.00 | 8.538 mm | 3.763 mm | 0.08147 | 4.677 | 5.806 |
| 0.12 | 99.5800 | 40/40 | 0.99 | 8.593 mm | 4.096 mm | 0.07951 | 4.667 | 5.842 |
| 0.15 | **99.5853** | 40/40 | 1.03 | 8.668 mm | 4.051 mm | 0.07418 | 4.711 | 5.845 |
| 0.30 ◄ | 99.4922 | 40/40 | 0.98 | 10.187 mm | 4.331 mm | 0.10080 | 5.244 | 7.104 |
| 0.50 | 97.4860 | **39/40** | 1.03 | 1195.026 mm | 6.328 mm | 0.18026 | 1190.157 | 8.129 |
| 1.0 | 96.2088 | 39/40 | 1.02 | 2809.441 mm | 20.573 mm | 0.39877 | 2799.223 | 17.523 |

**Reading.** The baseline arm has a broad plateau peaked at 0.15 (+0.09 over
the 0.3 default), then a slow fall to 0.5 and a collapse at 1.0 — a wide
window lets distant, mis-associated map points drag refinement off. The blend
arm is **peak-and-tolerant on the low side**: unlike the H8 cliff at crop 25
(sharp below 0.1), at crop 5 the blend holds at 0.08 (99.39) because a
candidate that loses correspondence drops in fitness and gets out-voted —
exactly the tolerance the crop-sweep reading predicted. Past 0.3, though, it
is worse than the baseline arm, and **0.5 is the first SR@fine loss of the
entire blend arm's sweep space** (97.49, 39/40). At 1.0 both arms converge to
the identical output (96.2088) — with a huge window the blend's fitness term
stops discriminating candidates at all. Production's 0.1 m sits in the
+0.09-over-default plateau (99.58), the value H9 chose on separate grounds.

### B.3 Shipped-baseline cross-check (unmodified `baselines/bl_bbs/run.py`)

Source: `out/bench/crop-shipped/table.md`, `out/bench/match-shipped/table.md`
(sec/scene columns here match `docs/EXPERIMENTS.md`'s "Shipped-baseline
repeats" section exactly, row for row).

**Crop radius (shipped, legacy FFT, 8 workers)**

| crop | score | SR@fine | sec/scene | peak RSS | mean e_t | median e_t |
| --- | --- | --- | --- | --- | --- | --- |
| 5 ◄ | 97.7411 | 39/40 | 4.18 | 1107 MB | 2765.434 mm | 4.449 mm |
| 8 | 98.0231 | 39/40 | 4.12 | 1107 MB | 2759.679 mm | 4.511 mm |
| 10 | 98.0558 | 39/40 | 4.12 | 1107 MB | 2759.161 mm | 4.161 mm |
| 12 | 98.0593 | 39/40 | 4.06 | 1106 MB | 2759.273 mm | 4.469 mm |
| 15 | 98.0745 | 39/40 | 4.23 | 1107 MB | 2758.851 mm | 4.103 mm |
| 20 | 98.0873 | 39/40 | 4.35 | 1107 MB | 2759.172 mm | 3.921 mm |
| 25 | 98.0967 | 39/40 | 4.42 | 1107 MB | 2759.008 mm | 3.775 mm |
| 30 | 98.0997 | 39/40 | 4.65 | 1106 MB | 2758.943 mm | 3.759 mm |
| 50 | **98.1078** | 39/40 | 5.26 | 1106 MB | 2758.788 mm | 3.579 mm |

**Match distance (shipped)**

| match | score | SR@fine | sec/scene | peak RSS | mean e_t | median e_t |
| --- | --- | --- | --- | --- | --- | --- |
| 0.08 | 97.6370 | 39/40 | 3.76 | 1107 MB | 2777.374 mm | 3.720 mm |
| 0.10 | 97.8295 | 39/40 | 3.81 | 1107 MB | 2768.517 mm | 3.890 mm |
| 0.12 | 97.8301 | 39/40 | 3.91 | 1107 MB | 2768.042 mm | 4.221 mm |
| 0.15 | **97.8351** | 39/40 | 4.09 | 1105 MB | 2767.001 mm | 4.257 mm |
| 0.30 ◄ | 97.7411 | 39/40 | 4.12 | 1107 MB | 2765.434 mm | 4.449 mm |
| 0.50 | 97.4954 | 39/40 | 4.23 | 1106 MB | 2781.823 mm | 6.394 mm |
| 1.00 | 96.2088 | 39/40 | 4.35 | 1106 MB | 2809.441 mm | 20.573 mm |

**Reading.** Guards passed: shipped defaults reproduce `out/sub_bbs.txt`
byte-identically at crop 5 / match 0.3. Scores are identical to the
`gloc_pipeline` baseline arm at every value to 4 decimals (e.g. crop 50 =
98.1078 in both; match 0.15 = 97.8351 in both), confirming the transcription
is faithful. The sec/scene gap (~4.1 s shipped legacy-FFT vs ~0.75 s
`gloc_pipeline` fast-FFT) is the fast-FFT speedup, constant across rows.

---

## C. Degraded real data — the engine, the packs, and H16/H17

### C.1 The degradation engine (`tools/degrade_scan.py`)

The beam grid is exact: **32 elevation rings** (`linspace(-15°, 45°, 32)`),
**1800 azimuth bins** (0.2° each), **57,600 cells**, range 0.5–70 m. No
resampling — every degradation is a mask over this grid; "remove points"
means exactly that, nothing is invented or moved (except mode 10 below).
Level 0 is a byte-for-byte copy of the input (built-in correctness check).
Ground truth (`scenarios/dev/gt/A.txt`) is never touched, never re-derived.
(`docs/H16_ROBUSTNESS_PLAN.md` §2.1; `docs/DEGRADE_GUIDE.md` §2–§4.)

| Mode | Knob(s) | Imitates | Removal type |
| --- | --- | --- | --- |
| `random-dropout` | `--fraction` | flaky sensor, dust, dark surfaces, specular returns | removal |
| `sector-occlusion` | `--width-deg`, `--start-deg` | forklift / pallet / person blocking a wedge | removal |
| `range-clip` | `--max-range-m` | fog, low reflectivity, cheaper/shorter-range sensor | removal |
| `ring-drop-top` | `--num-rings` | tarps, mezzanine, lost ceiling / different building | removal |
| `ring-drop-bottom` | `--num-rings` | stacked pallets / floor clutter around the robot | removal |
| `ring-drop-random` | `--num-rings`, `--seed` | individual ring electronics/calibration failures | removal |
| `compound` | `--fraction` + `--width-deg` | dropout and occlusion together, "a bad day" | removal |
| `range-clip-near`¹ | `--min-range-m` | boxed in by close objects not in the map | removal |
| `ring-decimate`¹ | `--keep-every` | a coarser lidar (16- or 8-beam) | removal |
| `az-decimate`¹ | `--keep-every` | lower angular resolution / faster spin | removal |
| `range-noise`¹ | `--sigma-m` | a worse (noisier) sensor | **additive** — moves points along the ray |

¹ These four modes (`range-clip-near`, `ring-decimate`, `az-decimate`,
`range-noise`) were added for the H18 stress suite and are **not documented in
`docs/DEGRADE_GUIDE.md`**, which only describes the original seven modes above
the line. This is a documentation gap, not a data-quality issue — the modes
themselves are exercised and verified (H18: near-clip removes exactly 21,651
of one scenario's returns, 37.7%; decimation removes exactly 50%/75%; noise
σ=10 mm measures mean 0.000/sd 10.00 mm with ray directions unchanged to
4×10⁻⁸) — but a reader consulting only `DEGRADE_GUIDE.md` would not know they
exist. `range-noise` is the **only mode in the entire project that moves
points rather than deleting them**; ground truth is still exact because the
mode only perturbs range along a known ray, never the pose.

**Provenance guarantees, every pack:** deterministic (same seed+mode+level ⇒
identical scan); `camera.png` omitted (unused by any pipeline; H16 removed it
retroactively after finding 360 copies had been committed); every scan's
manifest records mode/level/seed/tier.

### C.2 The packs

| Pack | Size | Purpose |
| --- | --- | --- |
| `scenarios/degraded/dev-stress` (H17) | 16 sets × 40 = 640 scans | first broad robustness sweep vs. the H16 pre-registered bar |
| `scenarios/degraded/dev-hell` (H29-era) | 15 sets × 40 = 600 scans, 184 MB | push all three methods to breaking point; find the dominant failure family. Two tiers: 13 primary (single-axis + compound at harsh levels) + 2 catastrophe (extreme compounds). Pack hash `d638c572…` @ git `23a42ba` |

### C.3 Pre-registered bar and the reproducibility fixes made along the way

**Bar, fixed before any curve existed** (`docs/H16_ROBUSTNESS_PLAN.md` §0):
a level "holds" while **SR@fine == 1.000 AND score ≥ 99.5**; the breakpoint is
the first level failing either condition for ≥2 of 3 seeded reps, with no
post-hoc softening.

Fixes made during H16 verification, recorded for the write-up's honesty:
- `degrade_scan.py` stopped copying `camera.png` (unused, 360 stale copies
  had been committed).
- Random dropout switched from numpy's `choice` internals to "first *k* cells
  of one seeded permutation," to **guarantee** nestedness across levels
  (5%⊂10%⊂...⊂50%) rather than relying on numpy's internal behaviour. The
  fix changed which cells are drawn for a given seed, so the
  `random-dropout-scan` table's rows are **not byte-reproducible** by the
  current tool, though its conclusion (nothing breaks to 50%) doesn't depend
  on which cells were removed.
- `tools/robustness_sweep.py`'s "fitted bias" column is blanked whenever any
  scenario is lost — the 1.97 m / 271 mm LOO figures at ring-drop 12–16 were a
  fit polluted by aliases, not a genuine re-estimate.
- The `bl_ga` preset had been passing `--workers` to a `run.py` that doesn't
  accept it, and a 180° wedge-placement bug in `_azbin_centers_360` meant
  `--start-deg 0` didn't remove azimuth `[0,180)` as documented — both fixed.

### C.4 Sector occlusion — 50% probe (one severe level, all four methods)

Source: `out/robustness/sector-occlusion/table.md`,
`out/robustness/sector-occlusion-ga/table.md`; `docs/EXPERIMENTS.md` H16.

| method | clean score | clean SR@fine | score | SR@fine | mean e_t | median e_t | lost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `shipped_bbs` | 97.7411 | 0.975 | **86.4152** | 0.825 (33/40) | 13.51 m | 7.65 mm | 000012,000018,000029,000034,000036,000037,000039 |
| `blend` (H5) | 99.4922 | 1.000 | **84.6746** | 0.800 (32/40) | 11.91 m | 8.28 mm | + 000022 |
| `gloc_v2` (prod) | 99.9465 | 1.000 | **83.0099** | 0.800 (32/40) | 11.25 m | 3.99 mm | + 000020, 000022 |
| `bl_ga` | 27.9504 | 0.125 | **17.5927** | 0.025 (1/40) | 57.85 m | 55.96 m | everything but 000034 |

Shared misses across all three real methods: `000018, 000029, 000034, 000036,
000037, 000039`. `000022` is the one scenario `shipped_bbs` recovers that
**both** of our methods lose; `000020` additionally trips only `gloc_v2`.

**Reading.** All four break the bar — expected at a 50% cut. Failures are
**catastrophic aliases, not drift**: mean e_t 11–14 m while median stays
4–8 mm; removing half the azimuth leaves two plausible halves of the map.
**The 33/40 vs 32/40 ranking gap is one scenario** (worth ~1.75 points) and
sits within what n=40 resolves — it should not be read as production being
worse than the shipped baseline under occlusion. On scenarios all methods get
right, production's refinement still wins clearly (median e_t 3.99 mm vs
7.65 mm). `bl_ga` collapses to 1/40 — it had no margin even on clean data
(5/40). This experiment is also where the project first noticed **production
ran at `--lambda 0`**, and that this is exactly the regime where λ matters —
setting up H17.

### C.5 Random dropout — 0–50% by beam-cell loss, seed 0

Source: `out/robustness/random-dropout-scan/table.md`; `docs/EXPERIMENTS.md`
H16.

| level | `shipped_bbs` score | SR@fine | `gloc_v2` score | SR@fine | v2 mean e_t |
| --- | --- | --- | --- | --- | --- |
| 0 | 97.7411 (guard PASS) | 0.975 | 99.9465 (guard PASS) | 1.000 | 1.379 mm |
| 0.05 | 97.7399 | 0.975 | 99.9456 | 1.000 | 1.406 mm |
| 0.10 | 97.7412 | 0.975 | 99.9459 | 1.000 | 1.394 mm |
| 0.15 | 97.7403 | 0.975 | 99.9456 | 1.000 | 1.395 mm |
| 0.20 | 97.7393 | 0.975 | 99.9456 | 1.000 | 1.407 mm |
| 0.30 | 97.7402 | 0.975 | 99.9468 | 1.000 | 1.370 mm |
| **0.50** | 97.7501 | 0.975 | 99.9429 | 1.000 | 1.470 mm |

**Reading.** Nothing breaks — not even at 50%. `shipped_bbs`'s only miss is
its permanent clean-data alias (000014) at every level; its score wanders
±0.01 (run-to-run noise). `gloc_v2` holds SR 1.000 and score ≥99.94 through
50%, mean e_t staying in 1.37–1.47 mm. Contrast with sector occlusion at the
same removal budget is the headline finding: a contiguous 180° half destroyed
everything (86.4/84.7/83.0), a uniform 50% subsample destroys nothing.
**Robustness here is distributional, not density-based** — dispersed loss
preserves the discriminative structure the FFT peak and ICP refinement need;
a contiguous block removes an entire half-scan direction. The FFT score is a
scale-free occupancy ratio and ICP still has >10⁴ correspondences at 50% (vs.
the 100-point starve floor).

### C.6 Ring-drop-top (ceiling loss) — the band-weight claim tested directly

Source: `out/robustness/ring-drop-top-sweep/table.md`; `docs/EXPERIMENTS.md`
H16; `reports/DEGRADED_DATA_REPORT.md` §2.1.

| level | `shipped_bbs` | `gloc_v2` | `blend` (λ=1.37) |
| --- | --- | --- | --- |
| 0 | 97.7411 / 0.975 | 99.9465 / 1.000 | 99.4922 / 1.000 |
| 2 | 97.7411 / 0.975 | 99.9458 / 1.000 | 99.4923 / 1.000 |
| 4 | 97.7430 / 0.975 | 99.9458 / 1.000 | 99.4944 / 1.000 |
| 8 | 95.9963 / 0.950 | 99.7826 / 1.000 | 99.4840 / 1.000 |
| 12 | **98.9562** / 0.975 | **96.2786** / 0.950 | **98.9562** / 0.975 |
| 16 | **93.6856** / 0.900 | **96.2640** / 0.950 | **97.1896** / 0.950 |
| 20 | **62.2901** / 0.475 | **70.2651** / 0.600 | **65.8118** / 0.525 |

At level 12–16, `gloc_v2` and `blend` both lose exactly `000006, 000015`
(blend also loses `000036` at 12 that `gloc_v2` does not lose there — see the
raw table); the fitted x-bias jumps from ~0.003 m to **1.973 m** at level 12
— the remaining structure can no longer constrain the x-offset. At level 20,
19 scenarios are lost and the fitted bias goes to **−6.31 m**, meaningless.

**Reading.** `gloc_v2` holds the bar through 8 rings dropped (99.78, SR
1.000); breaks at 12. `shipped_bbs` never passes the bar even clean (its
baseline SR is 0.975) and collapses at 20 (19/40 lost). λ=1.37 blend helps at
16 (97.19 vs 96.26) but not at 20 — this is the finding that motivated H17's
single-knob λ test.

### C.7 H17 — λ under degradation: the blend is not inert where it matters

**Why.** Production ships `--lambda 0`. On clean dev the blend is a no-op —
every λ in [0,10] gives a byte-identical submission (H7) — so it stayed at 0.
H16 showed the *old* H5 blend preset (different band weights, different
crop/match) recovering scenarios at ring-drop 12. H17 is the controlled
version: **production flags exactly, only λ varied**, on the two levels where
production fails.

**Level-0 guard:** all eight tested λ values (0, 0.3, 1, 1.37, 3, 5, 10, 30)
are byte-identical to `out/v2/final_v2.txt` at level 0 — the safe-on-clean
range extends at least to 30, wider than the λ≤10 proven in H7.

**Phase 1 — the two levels where production fails**
(`out/robustness/lambda-ringdrop/table.md`, `lambda-sector/table.md`)

| λ | ring-drop 12 | sector 180 | sector-180 recovered vs λ=0 | newly lost |
| --- | --- | --- | --- | --- |
| 0 | 38/40 96.28 | 32/40 83.01 | — | — |
| 0.3 | 40/40 99.78 | 33/40 84.75 | 029 | — |
| 1, 1.37 | 40/40 99.78 | 34/40 86.74 | 022, 029, 034 | **000030** |
| 3, 5, 10, 30 | 40/40 99.78 | 36/40 90.23 | 018, 022, 029, 034, 039 | **000030** |

Ring-drop 12 is fixed by *any* λ > 0. Sector 180 is monotone in λ up to 3,
flat 3→30 — a plateau, not a knife edge. The only scenario any λ ever loses
is `000030` at sector 180, λ ≥ 1.37 — it was already 27 cm off (just inside
the 0.5 m bar) at λ=0; with λ it aliases 8.4 m along the aisle. A marginal
case that λ tips, not a healthy one that λ breaks.

**Phase 2 — the candidates across every level** (ring-drop 8/12/16/20,
sector 90/135/180)

| level | λ=0 | λ=0.3 | λ=1.37 | λ=3 |
| --- | --- | --- | --- | --- |
| ring-drop 8 | 40/40 99.78 | 40/40 | 40/40 | 40/40 |
| ring-drop 12 | 38/40 96.28 | **40/40** +2 | **40/40** +2 | **40/40** +2 |
| ring-drop 16 | 38/40 96.26 | 39/40 +1 | 39/40 +1 | 39/40 +1 |
| ring-drop 20 | 24/40 70.27 | 30/40 +6 | 32/40 +8 | **33/40** +9 |
| sector 90 | 37/40 94.67 | **40/40 99.92** +3 | **40/40** +3 | **40/40** +3 |
| sector 135 | 36/40 91.90 | 38/40 +2 | 39/40 +3 | 39/40 +3 |
| sector 180 | 32/40 83.01 | 33/40 +1 | 34/40 +3/−1 | **36/40** +5/−1 |
| **net / 7 levels** | — | **+15/−0** | +20/−1 | **+23/−1** |

**Decision (H17, protocol-fixed rule: adopt the λ recovering the most
scenarios summed over levels AND losing none AND byte-identical at level 0;
ties to the smallest λ).** By this rule **λ = 0.3 is the only qualifying
value** (+15, no losses). H17's own text then **recommends overriding to
λ = 3** (+23/−1, the one loss borderline and at the most extreme level, 3
being the smallest value on the plateau), explicitly noting the production
default had **not yet been changed** pending that call. This recommendation
tension is revisited and resolved differently by H19–H22/H28 (§D, §H).

**Standing gate at λ=3** (`out/robustness/gate/*/table.md`):

| set | score | SR@fine | mean e_t | median e_t | bar |
| --- | --- | --- | --- | --- | --- |
| clean | 99.9465 | 40/40 | 1.379 mm | 1.215 mm | PASS (byte-identical to λ=0) |
| random-dropout 0.30 | 99.9448 | 40/40 | 1.419 mm | 1.344 mm | PASS |
| ring-drop-top 8 | 99.7826 | 40/40 | 5.457 mm | 1.335 mm | PASS |
| sector-occlusion 180 | 90.2346 | 36/40 | — | 3.236 mm | tracked (λ=0: 83.01, 32/40) |

Note the random-dropout row is *not* byte-identical to λ=0 (99.9448 vs
99.9468 clean-arm number) — under 30% dropout, λ changes at least one
candidate choice by a hair, still 40/40. So "λ is free" is exact on clean dev
and only approximate under damage.

---

## D. The stress suite (H18–H22) — ten tests as a parameter-proof instrument

### D.1 Design

**Goal** (`docs/EXPERIMENTS.md` H18): a fixed list of ten degradations applied
to all 40 real dev scans, run on `shipped_bbs` (no-knobs reference) and
production `gloc_v2`, so every production parameter can be swept wide and
shown to sit on a **plateau** (as λ was in H17). **Design rule from H16**:
removal-only except test 10 (range-noise), which is explicitly labelled
additive.

| # | test | mode | core level | imitates | parameters stressed |
| --- | --- | --- | --- | --- | --- |
| 1 | random beam dropout | `random-dropout` | 0.30 s0 | dust, dark surfaces | `max_nn`, `match-dist` (control — must stay 40/40) |
| 2 | sector occlusion | `sector-occlusion` | 90° s0 | forklift / pallet / wall | **λ, K, NMS** — the aliasing test |
| 3 | ceiling loss | `ring-drop-top` | 12 rings | tarps, mezzanine, different building | **band weights** |
| 4 | floor / low-rack loss | `ring-drop-bottom` | 4 rings | stacked pallets around robot | band weights the other way, `crop-radius` |
| 5 | far-field clip | `range-clip` | 20 m | fog, low reflectivity, cheaper sensor | `crop-radius`, **K** |
| 6 | near-field removal | `range-clip-near` | 4 m | boxed in by close objects | `crop-radius`, `match-dist`, **bias-x** |
| 7 | ring decimation | `ring-decimate` | k=2 | 16- or 8-beam lidar | `max_nn`, `match-dist`, band rasterisation |
| 8 | azimuth decimation | `az-decimate` | k=2 | lower angular resolution | BEV density, `K`, `NMS` |
| 9 | compound | `compound` | 0.20:90° s0 | the realistic bad day | everything at once |
| 10 | range noise ⚠ additive | `range-noise` | σ=10 mm s0 | a worse sensor | `match-dist`, `kernel-scale`, `max_nn` |

**Two suite sizes**: **core** (one mid-severity level, seed 0, ~35 min per
config — used for all parameter sweeps) and **full** (every level/seed, run
once per candidate). Tuning protocol, fixed before any sweep
(coarse→guard→narrow→confirm→record), applied in order λ→K→NMS→band
weights→crop→match-dist→max_nn→kernel scale.

### D.2 Anchor run — core suite, both methods, and later the 3-method matrix

Source: `docs/EXPERIMENTS.md` H18 anchor; `out/stress/core/matrix.md`,
`out/stress/core/matrix_gicp.md` (adds `gloc_gicp`, H25).

| test | level | `shipped_bbs` | `gloc_v2` (λ=0) | `gloc_gicp` |
| --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 s0 | 39/40 97.74 (+0/−1) | 40/40 99.94 | 40/40 99.95 |
| 2 sector-occlusion | 90 s0 | 38/40 95.95 (+0/−1) | 39/40 98.07 | 39/40 98.18 |
| 3 ceiling-loss | 12 | 39/40 98.96 (+2/−1) | 38/40 96.28 | 38/40 96.45 |
| 4 floor-loss | 4 | 39/40 97.72 (+0/−1) | 40/40 99.95 | 40/40 99.95 |
| 5 far-clip | 20 | 37/40 93.57 (+2/−0) | 35/40 89.70 | 35/40 89.71 |
| 6 near-clip | 4 | 38/40 95.84 (+0/−2) | 40/40 99.93 | 40/40 99.94 |
| 7 ring-decimate | k=2 | 39/40 97.73 (+1/−1) | 39/40 97.97 | 39/40 98.19 |
| 8 az-decimate | k=2 | 39/40 97.74 (+0/−1) | 40/40 99.94 | 40/40 99.95 |
| 9 compound | 0.20+90° s0 | 40/40 99.47 (+1/−0) | 39/40 97.94 | 39/40 98.18 |
| 10 range-noise | 10 mm s0 | 40/40 99.49 | 40/40 99.95 | 40/40 99.95 |

Net vs `gloc_v2`: **`shipped_bbs` +6/−8, `gloc_gicp` +0/−0**. Sector-90 here
uses a random start per scenario (H18's protocol), not `--start-deg 0` as in
H17, so 39/40 here vs 37/40 in H17's sector-90 row is a different wedge, not
a contradiction. Three cells where `shipped_bbs` beats production (far-clip
20: 37 vs 35; ceiling-12: 39 vs 38; compound: 40 vs 39) are each on a
parameter the suite was built to expose — H17 already showed λ>0 helps on
all three.

### D.3 λ sweep on core (H19)

Source: `docs/EXPERIMENTS.md` H19; `out/stress/sweep_lambda/matrix.md`.
Reproducibility check: λ=0 submissions here are byte-identical to the anchor
run's `gloc_v2` on all ten tests.

| test | level | λ=0 | 0.3 | 0.5 | 0.7 | 1 | 3 | 10 | 30 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 | 40/40 99.94 | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| 2 sector-occlusion | 90° | 39/40 98.07 | 39 | 39 | 39 | 39 | 39 | 39 | 39 |
| 3 ceiling-loss | 12 | 38/40 96.28 | **40** 99.78 | 40 | 40 | 40 | 40 | 40 | 40 |
| 4 floor-loss | 4 | 40/40 99.95 | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| 5 far-clip | 20 | 35/40 89.70 | 36 91.45 | 37 93.20 | 37 | 37 | 37 | 37 | 37 |
| 6 near-clip | 4 | 40/40 99.93 | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| 7 ring-decimate | k=2 | 39/40 97.97 | **40** 99.72 | 39 98.19 (+1/−1) | 39 | 39 | 39 | 39 | 39 |
| 8 az-decimate | k=2 | 40/40 99.94 | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| 9 compound | 0.20+90° | 39/40 97.94 | **40** 99.69 | 40 | 40 | 40 | 39 98.18 (+1/−1) | 39 | 39 |
| 10 range-noise | 10 mm | 40/40 99.95 | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| **net vs λ=0** | | | **+5/−0** | +6/−1 | +6/−1 | +6/−1 | +6/−2 | +6/−2 | +6/−2 |

Scenario detail: ceiling-loss recovers 000006/000015 at any λ>0. Far-clip
recovers 000005 at 0.3 and 000012 from 1. Ring-decimate recovers 000026 at
0.3 but **loses 000031 from λ=1**. Compound recovers 000034 at 0.3 but
**loses 000020 from λ=3**. Negative controls (tests 1, 10, and 4/6/8) are
flat to four decimals at every λ.

**Reading — the core suite corrects H17, and the correction is
informative.** H17 (severe damage: ring-drop 12–20, sector 135–180) found
λ=3 best (+23/−1, plateau 3–30). The core suite (mid severity) finds
**λ=3 is already past the optimum**: net peaks at +5 for 0.3 (and ties at +6
for 0.5–1 with a loss), then holds at +6/−2 from 3 up — a strong fitness
weight starts overruling a mostly-correct FFT ranking under mild damage,
handing back ring-decimate's and compound's scenarios. **λ=0.3 is the only
value that never loses a scenario anywhere** across all 17 comparisons run
so far (10 core + 7 H17 severe levels).

**Decision (H19, same protocol as H17): λ\* = 0.3.** Written into the
manifest's production base; K and crop sweeps run on this base. A follow-up
narrowing pass at λ∈{0.5, 0.7} confirmed there is no free value between 0.3
and 1 — the far-clip 000012 recovery and the ring-decimate 000031 loss
switch on together somewhere in (0.3, 0.5), so 0.5/0.7 behave identically to
1. **λ\* = 0.3 stands** as the only zero-loss point.

### D.4 K (top-K candidates) sweep at λ = 0.3 (H20)

Source: `docs/EXPERIMENTS.md` H20; `out/stress/sweep_k/matrix.md`.
Cross-check: `k=5` submissions here are byte-identical to H19's `λ=0.3` row on
all ten tests (the two sweeps share one base).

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
| 9 compound | 0.20+90° | 39 | 40 | 40/40 99.69 | 40 | 40 |
| 10 range-noise | 10 mm | 40 | 40 | 40/40 99.95 | 40 | 40 |
| **net vs K=5** | | **+0/−5** | **+1/−0** | — | +0/−0 | +0/−0 |

**Reading.** K=1 gives back every λ gain (−5): with one candidate, fitness
has nothing to overrule — this is the "search only" floor and confirms H19's
recoveries come from the blend picking a **non-top peak**. K≥5 is flat (5, 7,
10 identical on every test). **K=3 is one scenario better than K=5**: on
sector-90, 000018 is lost at K∈{1,5,7,10} but recovered at K=3 — its truth
sits at rank 2–3, and a wrong candidate at rank 4–5 out-scores it once λ is
on (the exact "more candidates = more chances for fitness to pick wrong"
failure mode H18's design predicted).

**Decision (H20): K\* = 3**, with the caveat plainly stated that the margin
over K=5 is a single scenario (1.75 points, one test). K=3 is also cheaper
(three ICPs per scenario instead of five). Clean dev: K≥3 at λ≤10 is
byte-identical to production (H7 already proved K=5/λ=0 ≡ K=1/λ=0).

### D.5 ICP crop radius sweep at λ = 0.3 (H21)

Source: `docs/EXPERIMENTS.md` H21; `out/stress/sweep_crop-radius-m/matrix.md`
and its per-test `table.md` files (crop 50 is 2.8x production's cost).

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
| 9 compound | 0.20+90° | **39** 98.04 | **39** 98.17 | 40/40 99.69 | 40 99.93 | 40 99.69 |
| 10 range-noise | 10 mm | 40 99.74 | 40 99.94 | 40/40 99.95 | 40 99.95 | 40 99.95 |
| **net vs 25** | | **+0/−3** | +0/−1 | — | +0/−0 | +0/−0 |

Mean e_t / cost on the flat tests (mm / s per scenario, from the per-test
`table.md` files, which give more decimal precision than the matrix):

| crop | dropout 0.30 | floor-loss 4 | near-clip 4 |
| --- | --- | --- | --- |
| 10 | 5.455 | 1.742 | 2.895 |
| 15 | 1.546 | 1.517 | 2.153 |
| **25** | 1.419 | 1.327 | 1.834 |
| 35 | 1.365 | 1.300 | 1.751 |
| 50 | 1.350 | 1.292 | **21.250** |

**Reading — both edges of the plateau are visible, and production sits on
it.** Below 25, crop starves ICP: 10 m loses three scenarios (far-clip,
ring-decimate, compound) and quadruples dropout's e_t; 15 m still loses
compound's alias. 25→35 is flat on SR, buying ~0.05 mm of e_t for 1.6x the
runtime. **50 m is the upper edge, and fails in a way H15 (clean data) could
not see**: under near-clip 4 m (near field removed), crop 50 blows mean e_t
from 1.83 to 21.25 mm (99.93→99.25) with SR still 40/40 — several scenarios
drift tens of centimetres. With dense near returns gone, a 50 m disc hands
ICP a huge, mostly far-field, partly self-similar crop, and the fit slides
along the aisle (the H8 along-aisle degeneracy reappearing when the
near-field anchor is removed) — 2.8x the runtime for the privilege. Far-clip
20's weakness (35→36 at crop≥15, flat thereafter) is **not crop's doing** —
the cut-off scan simply has fewer distinctive far features (a
search/selection problem that λ fixes and crop cannot, per H19).

**Decision (H21): crop\* = 25, unchanged.** Plateau 25–35; 25 is the
smallest and cheapest value on it. Production's value is *confirmed*, not
*tuned*, which is what this sweep existed to establish.

### D.6 Harsh suite: λ confirmation at {0.3, 1, 3}, and the {3.5–5} extension (H22)

**Why.** H19 (core, mid severity) found λ=0.3 the only zero-loss value with
higher λ trading; H17 (severe levels) preferred λ=3. A separate, harsher
manifest (`tools/stress_manifest_harsh.json` — same ten tests pushed one or
two notches up, two seeds on the stochastic ones) tests whether the optimum
is severity-dependent.

Source: `docs/EXPERIMENTS.md` H22; `out/stress/harsh_sweep_lambda/matrix.md`.

| test | harsh level | λ=0 | 0.3 | 1 | 3 |
| --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.50 s0/s1 | 40/40, 40/40 | 40, 40 | 40, 40 | 40, 40 |
| 2 sector-occlusion | 135° s0 | 39/40 97.86 | **40** 99.60 | 39 (+1/−1) | 39 |
| 2 sector-occlusion | 135° s1 | 38/40 95.41 | 39 97.16 | 39 | 39 |
| 3 ceiling-loss | 16 | 38/40 96.26 | 39 98.01 | 39 | 39 |
| 4 floor-loss | 8 | 40/40 99.94 | 40 | 40 | 40 |
| 5 far-clip | 12 m | 19/40 57.21 | 21 60.71 (+2) | 22 62.46 (+3) | **24** 65.96 (+5) |
| 6 near-clip | 8 m | 39/40 97.95 | **40** 99.70 | 39 (+1/−1) | 39 |
| 7 ring-decimate | k=4 | 36/40 92.04 | 37 93.79 (+1) | 38 95.53 (+2) | **39** 97.28 (+3) |
| 8 az-decimate | k=4 | 40/40 99.94 | 40 | 40 | 40 |
| 9 compound | 0.30+135° s0 | 37/40 95.35 | 37 (+1/−1) | 37 (+1/−1) | 38 (+2/−1) |
| 9 compound | 0.30+135° s1 | 33/40 86.67 | 36 91.92 (+3) | 37 93.67 (+4) | **38** 95.65 (+6/−1) |
| 10 range-noise | 30 mm | 40/40 99.93 | 40 | 40 | 40 |
| **net vs λ=0** | | | **+11/−1** | +14/−3 | **+20/−4** |

Newly lost: λ=0.3 → 000023 (compound s0); λ=1 adds 000018 (sector s0) and
000031 (near-clip); λ=3 adds 000031 again (compound s1). The same handful of
fragile scenarios — **000018, 000020, 000023, 000030, 000031** — recur across
H17/H19/H22: their truth sits at rank 2–3 with a wrong candidate close
behind, so any fitness weight can tip them either way.

**Across all three studies:**

| λ | core (mid) | harsh | H17 (severe) | total net |
| --- | --- | --- | --- | --- |
| 0.3 | +5/−0 | +11/−1 | +15/−0 | **+30** (+31/−1) |
| 1 | +6/−1 | +14/−3 | ~+20/−1 (1.37) | +35 (~+40/−5) |
| 3 | +6/−2 | +20/−4 | +23/−1 | **+42** (+49/−7) |

**Reading.** The optimum is genuinely severity-dependent — the harder the
damage, the wider λ=3's lead (far-clip 12 m: 24 vs 21; compound s1: 38 vs
36). But **λ=0.3 is not perfectly zero-loss once damage is severe enough**
— one loss in 30 test sets (000023, compound s0). "Safe," not "free."

**Decision.** A risk-preference call: the score metric is a mean loss, so
expected value rewards λ=3 (+12 more recoveries than 0.3 over 30 sets, at a
loss rate of 7 vs 1). **H22's text recommends λ=3 as the default**; λ=0.3 is
offered as the choice if never regressing a single scenario matters more
than expected score. The shipped λ=0 is stated to be the worst point on
every curve under every kind of damage tested.

**Extension, λ ∈ {3.5, 4, 4.5, 5} on the same harsh suite:**

| λ | 0.3 | 1 | 3 | 3.5 | 4 | 4.5 | 5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| net vs λ=0 | +11/−1 | +14/−3 | +20/−4 | +20/−4 | +20/−4 | **+21/−4** | +21/−4 |

3, 3.5, 4 are identical on every cell; 4.5/5 recover one more far-clip
scenario (24→25/40) with no added loss. Combined with H17 (3=5=10=30 on
severe levels), the curve is now known 0→30: **losses saturate at λ=3 and
never resume; gains saturate at 3 bar one far-clip scenario from 4.5.**
Recommendation in H22 stays **λ=3** (smallest value on the plateau); 4.5 is
noted as defensible for the one extra recovery with no observed downside.
**This recommendation was not applied to the pipeline defaults at H22 time**
— "awaiting the team's call," per the log.

An operational note from this pass: pipeline workers are multithreaded
(open3d/BLAS), so 18 workers ran 60+ threads (load average 66 on 32 cores,
~3x slower per run); all lane launchers now export `OMP_NUM_THREADS=1` (and
BLAS equivalents) so one worker = one core.

### D.7 What actually shipped: the H28 resolution

`docs/EXPERIMENTS.md`'s H19/H20/H21 protocol-fixed rule ("smallest zero-loss
/ max-net-plateau value") always pointed at **λ\*=0.3, K\*=3, crop\*=25**.
H22's own text separately *recommended* overriding to **λ=3** on
expected-value grounds, explicitly flagged as pending the team's decision.
Per `cmds.md` §15 and this project's memory record, the resolution (logged as
H28, outside this section's directly-read line ranges — see "Consciously
omitted") **adopted λ = 0.3 together with K = 3** as the actual pipeline
defaults, not λ = 3:

> "Selection values are `--k 3 --lambda 0.3` (H28 adoption; they are now the
> pipeline defaults in v2/v3/gicp/gicp_v2). Never write `--lambda 0` in a new
> command." — `cmds.md` §15

This is a real tension worth flagging explicitly rather than smoothing over:
**H22's explicit recommendation (λ=3) was not what got adopted.** The
project chose the zero-loss/"safe" value from H19's original protocol over
the higher expected-value option H22 argued for, and paired it with K=3 from
H20. `reports/DEGRADED_DATA_REPORT.md`'s parameter-decision table hedges
between the two ("0.3 default (3–4.5 for known-harsh scenes)"), i.e. a
conditional/branching recommendation — but the flat, unconditional `--k 3
--lambda 0.3` in `cmds.md` §15 indicates no scene-detection branch is in the shipped
defaults; the only conditioned branch that exists is the H29 far-clip
fallback prototype (`fb_v1`, §F below: k 10 / λ 0.3 on a detected far-clip
scan), which is a measured +1–2 scans per far-clip set and is not part of
the production defaults. Both facts should
be read together: the *evidence* supports either a flat 0.3 or a
harm-severity-conditioned branch up to 3–4.5; what *shipped* is the flat,
safe value.

---

## E. Pack benchmarks: dev-stress, dev-hell, and the three-method comparison

Source: `reports/DEGRADED_DATA_REPORT.md` §4–§5;
`out/degraded-benchmark/{dev-stress,dev-hell}/aggregate_results.md` (verified
to match the report's tables exactly, transcribed below with no changes).

### E.1 dev-stress (H17-era pack) — 16 sets × 40 = 640 scans, 5 methods

Methods: `shipped_bbs`, `gloc_production_v2`, `gloc_lambda03`, `gloc_match03`,
`gicp_h25` (only 10 of the 16 sets have all five methods run; the other 6
have only `gloc_production_v2` and `shipped_bbs`).

| set | `gicp_h25` | `gloc_lambda03` | `gloc_match03` | `gloc_production_v2` | `shipped_bbs` |
| --- | --- | --- | --- | --- | --- |
| 01_random30_s0 | 40/40 99.91 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 39/40 97.74 |
| 02_random30_s1 | — | — | — | 40/40 99.95 | 40/40 99.49 |
| 03_sector90_s0 | 40/40 99.89 | 39/40 97.85 | 40/40 99.91 | 40/40 99.38 | 38/40 95.95 |
| 04_sector90_s1 | — | — | — | 40/40 99.84 | 39/40 97.71 |
| 05_sector135_s0 | — | — | — | 40/40 99.38 | 36/40 93.54 |
| 06_ceiling8 | 40/40 99.91 | 40/40 99.78 | 40/40 99.94 | 40/40 99.78 | 38/40 96.00 |
| 07_ceiling12 | — | — | — | 39/40 98.03 | 39/40 98.96 |
| 08_floor4 | 40/40 99.90 | 40/40 99.95 | 40/40 99.94 | 40/40 99.95 | 39/40 97.72 |
| 09_floor8 | — | — | — | 40/40 99.69 | 39/40 97.67 |
| 10_far20m | 37/40 94.66 | **39/40 98.19** | 37/40 94.69 | 37/40 94.70 | 37/40 93.57 |
| 11_near4m | 40/40 99.90 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 38/40 95.84 |
| 12_ring_decimate2 | 40/40 99.90 | 40/40 99.72 | 40/40 99.93 | 40/40 99.72 | 39/40 97.73 |
| 13_az_decimate2 | 40/40 99.91 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 39/40 97.74 |
| 14_compound20_90_s0 | 40/40 99.89 | 40/40 99.69 | 40/40 99.93 | 40/40 99.69 | 40/40 99.47 |
| 15_compound30_135_s1 | — | — | — | 40/40 99.66 | 36/40 91.69 |
| 16_range_noise10mm_s0 | 40/40 99.91 | 40/40 99.95 | 40/40 99.94 | 40/40 99.95 | 40/40 99.49 |

**Aggregate**

| method | sets | mean score | min score | SR hits | mean e_t |
| --- | --- | --- | --- | --- | --- |
| `gloc_lambda03` | 10 | **99.494** | 97.846 | **398/400** | 188.2 mm |
| `gloc_match03` | 10 | 99.408 | 94.692 | 397/400 | 179.1 mm |
| `gicp_h25` | 10 | 99.377 | 94.660 | 397/400 | 180.0 mm |
| `gloc_production_v2` | 16 | 99.345 | 94.697 | 636/640 | 196.8 mm |
| `shipped_bbs` | 16 | 96.893 | 91.693 | 616/640 | 2397.5 mm |

**Reading.** `gloc_lambda03` is the best method on dev-stress (99.494,
398/400) — the only one to fix far20m (39/40, matching the `λ=0.3` core-suite
recovery seen independently in D.3). `shipped_bbs` loses 24/640 scans
(v2 loses 4/640) — 20 extra failures, mean e_t 2.4 m vs 0.2 m. `v2` never
drops below 39/40 on any set; `shipped_bbs` drops to 36/40 twice
(sector135, compound30_135).

### E.2 dev-hell (hardest pack) — 15 sets × 40 = 600 scans, 3 methods

Methods: `shipped_bbs`, `gloc_production_v2`, `gloc_gicp`. Pack hash
`d638c572…` @ git `23a42ba`.

**Aggregate**

| method | mean score | mean SR@fine | med s/scan | mean s/scan | scans/s |
| --- | --- | --- | --- | --- | --- |
| `gloc_production_v2` | **93.911** | **0.930** | 28.30 | 33.03 | **0.0303** |
| `gloc_gicp` | 89.536 | 0.872 | 31.75 | 37.39 | 0.0267 |
| `shipped_bbs` | 87.644 | 0.848 | 34.00 | 38.94 | 0.0257 |

**By tier**

| tier | v2 | gicp | bbs |
| --- | --- | --- | --- |
| primary (13 sets) | 93.422 / 0.923 | 88.927 / 0.863 | 87.144 / 0.844 |
| catastrophe (2 sets) | **97.088 / 0.975** | 93.500 / 0.925 | 90.900 / 0.875 |

**Per-set (score/SR)**

| set | tier | bbs | v2 | gicp | winner |
| --- | --- | --- | --- | --- | --- |
| 01_dropout60_s0 | P | 97.740/0.975 | 99.940/1.000 | 99.935/1.000 | v2 |
| 02_sector180_s0 | P | 87.947/0.825 | 99.487/1.000 | 91.153/0.875 | v2 |
| 03_ceiling16 | P | 93.686/0.900 | 98.015/0.975 | 96.442/0.950 | v2 |
| 04_floor8 | P | 97.666/0.975 | 99.694/1.000 | **99.945/1.000** | gicp |
| 05_far12m | P | 56.612/0.475 | 64.783/0.575 | 57.216/0.475 | v2 |
| 06_near8m | P | 87.653/0.925 | 99.696/1.000 | 98.175/0.975 | v2 |
| 07_ring_decimate4 | P | 89.972/0.875 | 99.780/1.000 | 92.166/0.900 | v2 |
| 08_az_decimate4 | P | 99.512/1.000 | 99.706/1.000 | **99.930/1.000** | gicp |
| 09_noise30mm_s0 | P | 99.485/1.000 | 99.934/1.000 | 99.933/1.000 | v2 |
| 10_dropout30_sector135_s0 | P | 93.535/0.900 | 99.383/1.000 | 93.911/0.925 | v2 |
| 11_dropout40_sector180_s1 | P | 89.955/0.875 | 97.108/0.975 | 92.387/0.925 | v2 |
| 12_ring4_noise30mm_s0 | P | 89.949/0.875 | 99.916/1.000 | 91.385/0.900 | v2 |
| 13_far12_sector135_s0 | P | 49.154/0.375 | 57.046/0.475 | 43.466/0.300 | v2 |
| 14_dropout30_sector135_ceiling12_s0 | C | 91.746/0.875 | 97.487/0.975 | 94.655/0.925 | v2 |
| 15_dropout40_sector180_floor8_s1 | C | 90.054/0.875 | 96.690/0.975 | 92.345/0.925 | v2 |

**v2 wins 13/15**; `gicp` wins only the two "moderate single-axis" sets
(floor8 99.945, az_decimate4 99.930) but never beats v2 on any compound or
catastrophe set, and is worst-of-three on far-clip compound (13:
43.466 — below even `shipped_bbs`'s 49.154). `shipped_bbs` wins nothing;
collapses on sector180 (87.9), far12m (56.6), far12+sector (49.2). Timing:
v2 is fastest **and** most accurate (0.0303 scans/s; gicp ~13% slower,
bbs ~15% slower).

### E.3 The pattern (`docs/ICP_GICP_PATTERN.md`, council-verified; via
`reports/DEGRADED_DATA_REPORT.md` §5)

| Scenario family | Winner | Why |
| --- | --- | --- |
| Intact/mild (noise30, az_decimate4, floor8) | gicp ≈ v2 (gicp 99.93–99.95, v2 99.69–99.93) | GICP covariance = precision amplifier when structure is intact |
| Moderate single-axis (dropout60, near8m, ring_decimate4) | **v2** (99.7–99.9 vs gicp 92–98) | v2's robust kernel absorbs structure loss; gicp's covariance needs clean structure |
| Sector occlusion | **v2** (97.1–99.5 vs gicp 91–94, bbs 88–94) | v2 robust to a missing wedge; gicp/bbs lose the wedge's votes |
| Compound | **v2** (96.7–97.5 vs gicp 92–95, bbs 90–92) | v2 degrades gracefully; others compound their weaknesses |
| Far-clip | **v2** (57–65, least-bad of three) | all fail; gicp worst on compound far-clip (43.5) |
| Speed | **v2** (0.0303 scans/s) | fastest and most accurate |

1. **GICP is a precision amplifier, not a robustness tool** — gains ~0.2
   score points when structure is intact, loses everything under structure
   loss.
2. **v2 is the robustness tool** — its GM robust kernel + band-z-shift
   survive damage GICP's covariance estimation cannot.
3. **Both die on far-clip** — removing far structure removes the constraint
   on translation along the beam axis; no covariance trick fixes missing
   data (see §F).
4. **`shipped_bbs` is dominated** — never adopt it for degraded data.

**Council verdict**: options debated were (A) a per-scan hybrid v2/gicp
selector, (B) fix the coarse (FFT) stage's far-clip handling first, (C) ship
v2 as-is. **Winner: B** — a selector would add a second, unvalidated ranking
on top of v2's own λ-based re-ranking (confounded); far-clip is the dominant
shared failure and untouched by either A or C. Hybrid selector deferred
until the coarse stage is fixed.

---

## F. H29 — Far-clip fallback: detection, k/λ levers, and the fundamental-ambiguity ceiling

Source: `docs/EXPERIMENTS.md` H29 (lines 2990–3044);
`reports/DEGRADED_DATA_REPORT.md` §6.

**Why.** Council decision B: far-clip is the dominant *shared* failure family
(SR ≈ 0.5 for every method including `shipped_bbs`) and a coarse-stage
(FFT-init) problem, not an ICP-vs-GICP one. Prototyped in isolated lanes; no
pipeline edits.

**Detection (validated, clean separation).** Far-clipped iff fraction of scan
points with range > 15 m is < 0.05 **OR** max range < 25 m (the soft case,
far20m). Measured: clean dev 33% beyond 15 m / max range 69 m; far12m sets
0% / 12 m; far20m 20.7% / 20 m; sector180, dropout60, noise30 all 32–33%
(never flagged). **No false positives.**

**Lanes** (all on `05_far12m`, 40 scans, 4 workers, isolated):

| lane | config | score | SR@fine | fail | vs production |
| --- | --- | --- | --- | --- | --- |
| production | k5 λ0 | 64.783 | 0.575 | 17 | — |
| fb_v1 | k10 λ0.3 | 66.531 | 0.600 | 16 | +1 scan |
| k10 alone | k10 λ0 | 64.783 | 0.575 | 17 | **zero effect** |
| top-N yaw | 2 yaws + 180° complement, k8, λ1.0 | 67.682 | 0.600 | 16 | +1 scan |

Other sets with fb_v1: `13_far12_sector135` 58.795 (vs 57.046, +1 scan);
`10_far20m` (dev-stress) 98.194 (vs 94.70, **+2 scans**, matching the
independently-measured `gloc_lambda03` result on that same set in §E.1 — k=10
adds nothing there over k=5).

**Ablation: k10 alone (λ=0)** reproduces production exactly (64.783/0.575/17
fail) — **k alone does nothing; λ=0.3's fitness term is the active
ingredient.** **Top-N yaw** (2 yaw hypotheses + 180° compensation, k8, λ1.0)
scores slightly better on far12m (67.68 vs 66.53) but is more complex; not
adopted — fb_v1 is simpler and generalizes.

**GT-init ICP fitness diagnostic (the ceiling).** For each of fb_v1's **16
remaining failures** on far12m (production's 17 minus the 1 fb_v1 already
recovers), refine from the TRUE pose and measure fitness:
- **11/16, fitness 0.19–0.29** — even at exact truth, ICP cannot fit; the
  12 m neighbourhood is genuinely ambiguous in the map (aisle aliasing:
  uniform offsets dx≈22.4 m ×4, dy≈±4.4–8.8 m ×5). No search/selection
  change can fix these — the information is not in the scan.
- **5/16, fitness 0.68–0.98** — search-fixable in principle (3 yaw-flips,
  e_r≈180°; 2 translation-aliased).

**Why top-N yaw did not recover the yaw-flips.** The blend
`fft_pct + λ·fitness` cannot overcome FFT-score dominance: the wrong yaw's
peak is the global FFT max (fft_pct=1.0), and the true pose carries a lower
fft_pct even with fitness 0.95; λ=1.0 is not enough. The gap is structural,
not a tuning miss.

**Failure structure (05_far12m, production v2):** yaw-flip 7/16 (e_r≈180°,
near-field ~symmetric under the flip); translation-aliased 9/16 (uniform
offsets, beam-axis ambiguity).

**Verdict.**
1. **Adopt the cheap fallback**: far-clip detection (one-line scan-time
   check, zero extra cost on clean/non-far-clip scans) + fb_v1 branch (k10
   λ0.3). +1–2 scans/set, +1.7–3.5 score, zero risk to clean data (detection
   never fires there).
2. **~70% of far-clip failures are fundamental data ambiguity**, unfixable
   at the search/selection level. Real remedy = keep far returns
   (sensor/data-side), or accept the loss. Theoretical ceiling if ranking
   were perfect for far-clipped scans (fitness-only): SR 0.575 → ~0.70 (the
   5 fixable scans) — **untested end-to-end**.
3. **k alone does nothing; λ-blend is the only active selection lever.**

---

## G. Comparison with rohit-vr (`../rohit-vr/Eternal-TechQuest/`)

### G.1 His changelog — all 10 changes, and which were byte-identical vs. runtime-only

Source: `../rohit-vr/Eternal-TechQuest/CHANGELOG.md`,
`README-BEST-CONFIG.md`, `README.md`.

| # | Change | Score delta | Nature |
| --- | --- | --- | --- |
| 1 | Fast FFT (`rfft2`/`irfft2`, `next_fast_len`, float32) | **byte-identical** | runtime-only (~2.3x faster) |
| 2 | Floor rasterisation (`np.floor` vs. truncate-toward-zero) | **byte-identical**† | correctness fix, inert on this map's grid alignment |
| 3 | z-frame band alignment (scan `+= SENSOR_HEIGHT_M` into map frame before banding) | **+1.749** (98.104→99.853) | real fix — the single biggest jump, fixes a 110 m alias on 000014 |
| 4 | Refiner: point-to-plane ICP + Geman-McClure k=0.02, `max_nn=10`, gate 0.1, crop 25 m (replaces GICP) | +0.028 raw | real, tuned |
| 5 | ICP crop radius 5→25 m | (folded into #4's crop=25) | real |
| 6 | Map-frame +X output bias correction, `BIAS_X_M=0.002999` | +0.065 | real, **the one dev-fitted constant** |
| 7 | Band weights reverted `[1,1,1,2,2]` (original) | — | correction — the *tuned* vectors had been masking bug #3, not adding real signal |
| 8 | Fast coarse search (vectorised occupancy write, Fourier-domain band-summation before one inverse FFT, cached band membership) | **byte-identical** | runtime-only, **−18.9%** total runtime |
| 9 | Map precompute (band rasterisation + FFT) hoisted to once-per-worker | **byte-identical** | runtime-only, dead-work removal, **−21.2%** combined with #8 |
| 10 | Map normals precomputed once for the whole map with the SAME `max_nn=10` estimator (`--fast-normals`) | +0.00009 (99.946439→99.946525, noise) | runtime-only, **−36.3%** further, **−49.9%** cumulative from pre-8/9/10 |

† Not stated as measured byte-identical in isolation in the sources read;
grouped with #1 in his own "Accepted" table as byte-identical/correctness,
not separately re-verified here.

**So of the 10 changes: 4 are byte-identical / runtime-only (1, 2, 8, 9)**,
one is functionally a runtime change with negligible noise-level score
movement (10), and **5 are real accuracy changes** (3, 4, 5, 6, 7 — where 7
is a *correction*, removing masking tuning rather than adding new signal).
His own root-cause investigation behind change 10 is unusually thorough: he
first tried using the map's own shipped normals directly (rejected — costs
~0.009 score, traced to a `max_nn=30` vs `max_nn=10` estimator mismatch, not
ambiguous geometry, via a ground-truth residual comparison and a 12-point
gate/kernel-scale sweep), then fixed it by caching the *same* `max_nn=10`
estimator over the whole map instead. This mirrors this project's own
`gicp_v2` speedup work (H27, "lazy-k + cached global covariances + c2f =
7.6x, byte-identical") in spirit — cache expensive per-scenario geometry
computation once, keep the estimator identical — but the two were developed
independently on different refiners (his: point-to-plane normals; ours:
GICP covariances).

### G.2 His best configuration and numbers

| Configuration | Score | Mean e_t | Mean e_r | Runtime | SR@fine |
| --- | --- | --- | --- | --- | --- |
| Stock `bl_bbs` baseline | 97.741117 | 2765.43 mm | 0.10273° | 264.4 s (6.61 s/scen) | 0.975 |
| His changes 1–7 (different machine) | 99.946439 | 1.3774 mm | 0.00357° | 139.0 s (3.48 s/scen) | 1.000 |
| **His final, changes 1–10** | **99.946525** | **1.3751 mm** | **0.00356°** | **74.4 s (1.86 s/scen)** | **1.000** |

Detailed residuals (final): median e_t 1.2611 mm, p90 2.1939 mm, worst
3.0883 mm (scenario 000024). Reference baselines he also lists (from the
challenge's own `docs/BASELINES.md`): `bl_bbs` 97.74/0.975/2.65 s/scen,
`bl_vpr_rerank` 97.74/0.975 (runtime not recorded), `bl_ga` 27.96/0.125/
10.27 s/scen, `bl_retrieval_gicp` 7.63/0.000/23.27 s/scen. **Note:** this
2.65 s/scen figure for `bl_bbs` disagrees with our own measured
shipped-baseline timings (4.06–5.26 s/scene at crop 5–50, §B.3, on a
different machine, legacy FFT, 8 workers) — attributed to hardware/worker-
count differences rather than a data error, consistent with both projects'
own repeated caution that absolute wall-clock is not portable across
machines.

**His config, in one table:** coarse search = exhaustive FFT correlation
over 5 height bands, 0.25 m grid, 3° yaw; band weights `[1,1,1,2,2]`
(original); frame alignment = scan shifted +1.0 m into map frame before
banding; refiner = point-to-plane ICP + Geman-McClure k=0.02, map normals
`max_nn=10`; ICP crop radius 25 m; correspondence gate 0.1 m; output
correction `BIAS_X_M = 0.002999` subtracted from x.

**This is, almost parameter-for-parameter, the same ICP recipe our own H8/H9/
H12 pipeline converged on independently**: crop 25 m, point-to-plane +
Geman-McClure k=0.02, `max_nn` in the same family, and — strikingly — a
map-frame +X bias of **0.002999 m** in his repo vs. **0.002998–0.002999 m**
in ours (`docs/EXPERIMENTS.md`, `tools/stress_manifest.json`, cmds.md §15).
Two independently-run tuning processes on the same dev split and the same
prior map landed on the same bias constant to five significant figures —
strong corroborating evidence that this bias is a real property of the
map/GT frame pairing rather than an artifact of either team's fitting
procedure. His caveat on it is the same shape as ours: dev-fitted, LOO
1.393 mm vs 1.378 mm in-sample (~1% gap), disabled with `BIAS_X_M=0`.

### G.3 What he explicitly rejected that we validated differently

His `docs/EXPERIMENTS.md` "Under review" / C7 section: `bbs_blend.py`'s
top-K (K_PEAKS=5, ICP-refine each of the top-5 non-max-suppressed peaks and
blend/pick among them) scored **identically at K=1/3/5** (99.881095, SR
1.000/1.000, mean_loss 0.001189 to 6 decimals) once his z-fix and crop=25
were in place — "the single coarse peak is already right every time... K>1
buys zero measured accuracy on this map," with cost scaling ~linearly
(K=3: +83% wall time; K=5: +146%). His conclusion: **K=1 remains the right
choice on all evidence collected so far; K>1 is an untested hedge against
the unseen eval map being more ambiguous than dev, which is saturated.**

**This is exactly the hedge our own stress suite tests, and where it
diverges from his conclusion.** His K-invariance holds only on **clean,
saturated dev data** (40/40, nothing for extra candidates to fix). Our H20
K-sweep, run under **damage** (core stress suite, λ=0.3 base), found K=3
recovers a scenario (sector-90's 000018) that K=1, K=5, K=7, and K=10 all
miss (§D.4) — precisely the "unseen map more ambiguous than dev" scenario he
flagged as untested. Neither result is wrong: on clean dev, top-K is inert
for both pipelines (his C7 finding matches our own H7: byte-identical output
for K/λ variation on clean dev). The disagreement is about what that
clean-dev invariance licenses concluding about robustness — his write-up
treats it as evidence K=1 is sufficient; ours treats clean-dev invariance as
uninformative about robustness and goes on to measure K's effect under
degradation directly, where it stops being inert.

His stress suite (5 perturbed conditions: clean, range noise 0.05/0.10 m, 90°
sector dropout, scan density 0.05 m) is much smaller than ours (10 tests,
core+full+harsh, 640+600 degraded scenarios) and is used only to validate
the z-fix (his change 3), not to tune K/λ/crop:

| Condition | z-fix OFF | z-fix ON | ON failures >0.5 m |
| --- | --- | --- | --- |
| clean | 98.157 | 99.906 | 0 |
| range noise 0.05 m | 99.846 | 99.846 | 0 |
| range noise 0.10 m | 97.778 | 99.783 | 0 |
| 90° sector dropout | 94.629 | 99.871 | 0 |
| scan density 0.05 m | 98.160 | 99.910 | 0 |

Without the z-fix, `000014` fails at 110 m on three conditions and three
scenarios fail under occlusion; with it, zero catastrophic failures on any
of his five conditions. This is consistent with (and much smaller in scope
than) our own H16 finding that a z-frame/band-alignment class of fix matters
far more under damage than on clean data.

### G.4 Head-to-head artefacts (`out/h2h/`)

Source: `out/h2h/*.meta.json`, first/last 5 lines of `out/h2h/*.log`.

**Runtime comparison (meta.json; both pipelines run on the same machine for
this comparison, 4–8 workers as noted):**

| Run | Method | Scenarios | Runtime total | s/scenario | Config notes |
| --- | --- | --- | --- | --- | --- |
| `his_dev` | `bl_bbs` (his) | 40 | 107.1 s | 2.679 | legacy FFT, 4 workers, `fast_normals=false` |
| `his_300` | `bl_bbs` (his) | 300 | 556.1 s | 1.854 | same config, on our 300-scenario set |
| `ours_dev` | `gloc_pipeline` | 40 | 291.7 s | 7.293 | k5, λ0, band_weights=new, crop25, match0.1, nn10, gm0.02, bias 0.002998 |
| `ours_300` | `gloc_pipeline` | 300 | 1532.6 s | 5.109 | same config, on the 300-set |
| `z_dev_a5` | `gloc_pipeline` | 40 | 526.5 s | 13.163 | replicating his A5-stage config: crop10, match0.15, nn30, kernel none, band_weights=legacy + band_z_shift |
| `z_dev_f1` | `gloc_pipeline` | 40 | 930.8 s | 23.271 | replicating his F1 refiner: crop25, match0.1, nn10, gm0.02, legacy bands + z-shift |
| `z_dev_md03_bias` | `gloc_pipeline` | 40 | 408.5 s | 10.213 | his match0.3 stage, bias 0.002999, legacy + z-shift, 8 workers |
| `z_dev_md03_nobias` | `gloc_pipeline` | 40 | 415.7 s | 10.393 | same, bias 0 |
| `z_300_md0.1/0.2/0.3` | `gloc_pipeline` | 300 | 3663–3739 s | ~12.2–12.5 | legacy bands + z-shift on the 300-set at three match distances, 5 workers |

Our pipeline is consistently 2.5–8x slower per scenario than his for a
comparable stage, on comparable hardware. This tracks the architectural
difference the whole project is built on: his accepted config refines a
**single** coarse peak (K=1) per scenario; ours refines **K=5** (or, after
H28, K=3) candidates with ICP each, plus the λ-blend bookkeeping — the price
paid for the robustness margin measured in §C–§F, which his own dev-only
evidence could not see a need for (§G.3).

**Scores, re-measured from the saved submissions with `tools/icp_metrics.py`
(2026-09-17, dev GT `scenarios/dev/gt/A.txt`, 300-set GT
`scenarios/latest_scenarios/dev/gt/gt.txt`):**

| Run | What it is | Score | SR@fine |
| --- | --- | --- | --- |
| `his_dev` | rohit-vr's **best** `bl_bbs/run.py` (all CHANGELOG changes: z-shift, crop 25, match 0.1, nn 10, GM, bias 0.002999), K=1 | **99.9464** | 40/40 |
| `ours_dev` | our H14 champion (`[1,2,2,1,1]` bands, match 0.1, bias 0.002998, K=5 λ=0) | **99.9465** | 40/40 |
| `z_dev_a5` | his A5 stage replicated in `gloc_pipeline_v2.py` (z-shift, legacy bands, crop 10, match 0.15, nn 30) | 99.8535 | 40/40 |
| `z_dev_f1` | his F1 stage replicated (z-shift, legacy, crop 25, match 0.1, nn 10, GM 0.02, bias 0) | 99.8811 | 40/40 |
| `z_dev_md03_nobias` | same at match 0.3, bias 0 | 99.8799 | 40/40 |
| `z_dev_md03_bias` | same at match 0.3, bias 0.002999 | 99.9411 | 40/40 |
| `his_300` | his best config on the **SYNTHETIC** 300-set | 94.1009 | 292/300 |
| `ours_300` | our H14 champion on the SYNTHETIC 300-set | 75.3103 | 216/300 |
| `z_300_md0.1` | z-shift + legacy, match 0.1, SYNTHETIC 300-set | 94.3716 | 293/300 |
| `z_300_md0.2` | same, match 0.2 | 97.2375 | 293/300 |
| `z_300_md0.3` | same, match 0.3 | 97.2458 | 293/300 |

Reading: on real dev data the two teams' best configurations tie
(99.9464 vs 99.9465) by different routes (his frame fix vs our compensating
band weights, H24). On the synthetic 300-set the compensating weights
collapse (75.31) while the frame fix holds (94.37); the further gain from a
wider match window (97.25) is an artefact of that set's −50 mm range bias and
was withdrawn (H26). Note that H23's earlier 2×2 ablation on the 300-set
(legacy + 0.1 = 84.26, legacy + 0.3 = 86.79) was run **without** the z-shift;
the runs above include it, which is why they sit ~8–10 points higher.

**On the 300-scenario set — mandatory framing.** `scenarios/latest_scenarios`
is **SYNTHETIC**, not a second real dataset, per this project's standing
labelling rule and its own H26 requalification: it was originally reported
(H23) as if it were representative, exposing that dev-tuned choices (new
band weights, match 0.1) do not transfer to it, but H26 subsequently traced
its −50 mm range bias and other range-model artefacts to the generator, and
the match-0.3 recommendation H23 drew from it was **explicitly withdrawn**.
Every number quoted from `out/h2h/*_300*` or from H23's 300-set tables in
this section must be read as **synthetic and unrepresentative**, useful only
as a smoke test / stress probe on an out-of-distribution range model, never
as a tuning or validation basis. This is consistent with `cmds.md` §15's own
framing ("`scenarios/latest_scenarios/...` is synthetic and not
representative — smoke test only").

### G.5 What we ported from him, and what we did not

**Ported: the z-frame band alignment fix.** His change 3 (A5) — shifting the
sensor-frame scan by the sensor height into the map frame before slicing it
into height bands, because the original code sliced a sensor-frame scan
against map-frame bands — is functionally identical to this project's
`--band-z-shift` flag (`cmds.md` §15: "shifts the sensor-frame scan by
+1.0 m before height-band slicing (the stock `bl_bbs` bug; see H24)"), and
the `out/h2h/z_dev_*` / `z_300_*` artefacts are literally isolated replications
of his change stages (A5, F1, bias with/without) run through *our* pipeline
to verify the fix reproduces and to quantify what it's worth on our own
harness before adopting it. The retirement of the tuned `new` band weights
`[1,2,2,1,1]` in favour of `legacy` `[1,1,1,2,2]` in our current production
config (`cmds.md` §15) mirrors his change 7 (band weights reverted — "the
tuned vectors were masking A5/the frame bug") almost exactly, down to the
same diagnosis: a tuned weight vector compensating for a frame bug rather
than adding real signal.

**Not ported:**
- **Single-candidate search (K=1).** He validated K=1 is sufficient on his
  dev-only evidence (§G.3) and did not build a stress harness to check it
  under damage. We kept and continued tuning the multi-candidate
  blend (K=5→K=3 via H20), because our own degraded-data evidence (§D.4)
  shows K>1 recovering scenarios K=1 cannot, once damage is present — a
  result his dev-only validation could not produce.
- **His three runtime-only speed optimizations (changes 8, 9, 10 — fast
  coarse search, hoisted map precompute, cached map normals).** No source
  read for this section shows these being adopted into our pipeline. Our
  own speed work is separate and later: `gicp_v2` (H27, referenced via
  project memory and `cmds.md` §18/§16 context) achieves a 7.6x GICP
  refinement speedup via lazy-K evaluation and cached *global* covariances
  — an analogous idea (cache expensive geometry once, reuse across
  scenarios) applied independently to a different refiner (GICP covariances
  vs. his point-to-plane normals).
- **His GICP rejection.** He tried Generalized ICP as a refiner and rejected
  it (breaks whenever the normal neighbourhood is small or the gate is
  tight — his "Permutations" table: GICP + `max_nn=10` → 99.2057, "broken";
  GICP + gate 0.1 → 99.6552, "bad"). We instead built a dedicated
  `gloc_pipeline_gicp.py` (H25) that fixes exactly the failure modes he
  hit — a coarse-to-fine match-distance schedule (`0.3,0.1`) so GICP isn't
  parked at the FFT init, `--gicp-cov raw` with `knn=10` — and got GICP to
  99.9535 on dev, and to be a genuine (if narrower) contender in the
  three-method comparison of §E (wins on floor8, az_decimate4). This is the
  single largest architectural divergence between the two pipelines: he
  concluded GICP doesn't combine with a small normal neighbourhood and
  moved on to point-to-plane+GM; we found the *specific* combination that
  makes it work and kept both refiners as options, informed by the
  systematic per-scenario failure analysis (§E.3) neither pipeline's
  dev-only evidence could have produced on its own.

---

## H. Consolidated parameter decisions

| Parameter | Values tried | Evidence | Decision |
| --- | --- | --- | --- |
| ICP crop radius | 5, 8, 10, 12, 15, 20, 25, 30, 35, 50 m (clean: H15; damaged: H21) | Clean: monotone, saturating, crop 25 captures 97% of the 5→50 gain (§B.1). Damaged: <25 starves ICP (−3 scenarios at 10 m); 50 m degenerates near-clip (21.25 mm e_t) via the along-aisle degeneracy reappearing once the near-field anchor is removed (§D.5) | **25 m** (confirmed, not tuned, by H21) |
| Match distance | 0.08–1.0 m, both arms (H15); 0.1/0.2/0.3 legacy-band comparison on synthetic 300-set (H23, withdrawn) | Clean: blend arm peaks 0.08–0.3, collapses at 0.5; baseline arm plateaus 0.10–0.30 (§B.2). The 300-set's match-0.3 preference is a synthetic-generator artefact (H26) and is withdrawn (§G.4) | **0.1 m** (production; H23's 0.3 recommendation withdrawn) |
| λ (fitness weight) | 0, 0.3, 0.5, 0.7, 1, 1.37, 3, 3.5, 4, 4.5, 5, 10, 30 (H7, H17, H19, H20 base, H22) | Free on clean dev (byte-identical 0→30, H7/H17). Under damage: 0.3 is the only zero-loss value across 17 (H17+H19) then 30 (+H22) comparisons; 3–4.5 recovers more (+42 net vs +30) at the cost of a handful of borderline scenarios (§C.7, §D.3, §D.6) | **0.3** adopted (H28; paired with K=3), **not** the higher-EV λ=3 H22 explicitly recommended (§D.7 — flagged tension) |
| K (top-candidates) | 1, 3, 5, 7, 10 (H20, at λ=0.3 base) | K=1 gives back every λ gain (+0/−5); K≥5 flat; K=3 recovers one extra scenario (sector-90, 000018) at 3/5 the ICP cost (§D.4) | **3** adopted (H28) |
| NMS radius | 1, 2.5, 5, 10 m (manifest-listed, sensitive tests 2/8/9) | Not directly reported in the sources read for this section (manifest lists it; no sweep table located in `out/stress/`) | production 2.5 m unchanged; **see Consciously omitted** |
| Band weights | `legacy` `[1,1,1,2,2]`, `new` `[1,2,2,1,1]`, plus 4 more 2-position vectors (manifest) | `new` was a real +1.75 gain on clean dev pre-z-fix; post-z-fix (H24, and independently in rohit-vr's own investigation, §G.1 change 7) the gain was shown to be the tuned vector masking the frame bug — on the synthetic 300-set, `new` costs 36 scenarios at either match distance vs `legacy` (H23, §G.4) | **legacy** `[1,1,1,2,2]` + `--band-z-shift` (H24, adopted; `cmds.md` §15) |
| normal-max-nn | 5, 10, 15, 30, 100 (manifest; H9-era sweep referenced in `cmds.md` §9) | `max_nn=100` gave the pre-H12 "current best" 99.8822 in early tuning (`cmds.md` §9); production converged on `max_nn=10` alongside crop 25/GM kernel | **10** (production) |
| Kernel scale (Geman-McClure) | 0.005, 0.01, 0.02, 0.05, 0.2 (manifest, sensitive to tests 1/10) | H9 selected 0.02 on clean data; not shown to move on any core-suite test in the sources read here | **0.02** (unchanged) |
| bias-x-m | 0, 0.002998/0.002999 (H12; manifest test 6) | Constant map-frame +X offset; LOO-stable (H12); H16's `--refit-bias` shows it destabilizing sharply once a mode starts losing scenarios (e.g. 1.973 m at ring-drop 12) — a symptom of the alias, not of the bias itself being unstable; independently reproduced to 5 significant figures by rohit-vr (0.002999, §G.2) | **0.002998–0.002999** (production; corroborated cross-team) |
| Method (refiner) | `gloc_production_v2` (point-to-plane+GM) vs `gloc_gicp` (H25 GICP) vs `shipped_bbs` | v2 wins 13/15 dev-hell sets, 16/16 dev-stress sets, fastest; gicp ties/wins only on intact-structure sets (floor8, az_decimate4); bbs dominated everywhere (§E) | **v2 default; gicp only for known-intact scenes** |
| Far-clip handling | none vs. detect + fb_v1 (k10, λ0.3) vs. top-N-yaw | Detection has zero false positives; fb_v1 is a safe +1–2 scans/set on every far-clip set tried, at zero cost on non-far-clip scans; top-N-yaw marginally better but more complex; ~70% of far-clip failures are fundamentally unfixable at the search level (§F) | **Adopt detect + fb_v1 branch**; do not invest further in search-side far-clip fixes beyond this |

---

## I. Consciously omitted

- **`docs/EXPERIMENTS.md` H24–H28 (full text).** The task scoped
  `docs/EXPERIMENTS.md` reading to lines 1196–2072 and 2990–end; H24
  (z-frame fix adoption / re-qualification), H25 (GICP window-schedule
  detail beyond what `cmds.md` §16 quotes), H26 (map-agnostic precompute /
  the synthetic-300 requalification detail), H27 (`gicp_v2` speedup
  methodology), and H28 (the K=3/λ=0.3 adoption decision itself) fall
  between those ranges and were **not read directly** for this section.
  Everything said about them above is sourced secondhand, from
  `cmds.md` §§15–18, `reports/DEGRADED_DATA_REPORT.md`, `tools/stress_manifest.json`'s
  inline notes, and this project's own memory record — each citation says so
  at the point of use. A reader wanting the primary H24–H28 narrative should
  read those sections directly; they were deliberately left out here to
  respect the assigned range.
- **`docs/ICP_GICP_PATTERN.md` itself** — not in the required source list;
  its content was taken only as quoted inside
  `reports/DEGRADED_DATA_REPORT.md` §5, which is cited as such throughout §E.
- **Per-scenario raw `submission.txt` / `score.json` / `pipeline.log` files**
  under `out/stress/`, `out/robustness/`, and `out/degraded-benchmark/` — only
  the `table.md`/`matrix.md`/`aggregate_results.md` summaries and a sampled
  handful of individual per-test `table.md` files (used to confirm the
  aggregated matrices and to pull extra `mean_e_t` precision for the crop
  sweep, §D.5) were read. Every `table.md`/`matrix.md` file listed by the
  task's own `find` command was opened and checked against the aggregated
  sources; none of the sampled files disagreed with their aggregates beyond
  ordinary display-precision rounding.
- (h2h scores were filled in by the assembling session by re-scoring the saved submissions; see §G.)
- **rohit-vr's `docs/METHOD.md`, `docs/LIMITATIONS.md`, `docs/QUEUE.md`, and
  the `baselines/`, `ci/`, `docker/` directory contents** — not in the
  required reading list for this section (only `README.md`,
  `README-BEST-CONFIG.md`, `CHANGELOG.md`, `BENCHMARK.md`, and
  `docs/EXPERIMENTS.md` were required and were read in full).
- **`out/proto-farclip/*` raw artefacts and `tools/proto_farclip_*.py`
  source** — H29's narrative (already fully read from
  `docs/EXPERIMENTS.md` and `reports/DEGRADED_DATA_REPORT.md` §6) covers
  every number quoted from them; the underlying scripts and per-lane raw
  files were not separately opened, as they were not in the required list.
- **`--nms-radius-m` sweep results.** `tools/stress_manifest.json` lists it as
  a swept parameter (sensitive to tests 2, 8, 9) but no `out/stress/sweep_nms*`
  or equivalent table was found under the directories the task's `find`
  command enumerated — it appears not to have been run yet, or its output
  lives somewhere outside the enumerated paths. Reported as a gap in §H
  rather than invented.

---

# Part III — Synthetic data, the map-agnostic direction, add-on pipelines, and speed


This section covers four things that are related only by chronology and by the
question "does this transfer to conditions we have not tuned on": (A) three
generations of synthetic LiDAR data, (B) the map-agnosticism audit that
followed from discovering the dev tuning might not transfer to a different
building or rig, (C) what was actually built in response (`map_precompute.py`,
`gloc_pipeline_v3.py`, `make_variant_map.py`, and the GICP-speed pipeline
`gloc_pipeline_gicp_v2.py`), and (E) the exact, byte-identical speed-ups found
along the way. A verdict table (F) and an omissions list (G) close the section.

Every number below is reproduced from a cited source; nothing is computed
fresh for this report. Where a raw artifact (`out/*.meta.json`,
`out/prior_map.profile.json`) was read directly and it disagrees with a doc,
that is flagged — in every case checked here the raw artifacts agree with the
docs to at least 3 significant figures.

---

## A. Synthetic data

### A.1 Three strategies, in chronological order

**The premise and the gate.** The original motivation (`docs/SYNTHETIC_DATA.md`
§Purpose; `docs/EXPERIMENTS.md` H6) was that the λ (fitness-weight) optimal
interval `(0.069, 27.19)` rested on exactly one dev scenario — `000014`, the
only case where the true pose is not the FFT argmax. `docs/RULES.md`
explicitly permits rendering virtual scans from the prior map ("a legitimate,
encouraged technique — baselines B1/B2 use variants of it themselves"), so the
plan was to turn that n=1 into a distribution. The acceptance gate, fixed
before any generator was built and never relaxed across all three strategies:
a synthetic copy of the 40 dev poses must score **near 97.74–98.19, SR@fine
≈0.975, missing 000014-like** — reproducing the real aliasing miss. **"A
generator that scores 100.00 has failed"** (`docs/synth_research.md` §1;
`docs/SYNTHETIC_DATA.md` "Re-entry condition"). This single rule is why
strategy 2 was rejected outright and why strategy 1's negative results are
treated as genuine findings, not noise.

#### Strategy 1 — v1 spherical z-buffer renderer (`tools/synth_scan.py`, H6, 2026‑09‑10/16)

Built from `render_search_animation.py::simulate_scan`'s spherical z-buffer
idiom (each map point binned to (azimuth, elevation) beam, nearest per beam
kept), standalone (stdlib + numpy + open3d + scipy), 0.54 s/pose at 4 workers
(`reports/SYNTHETIC_DATA_REPORT.md` §3.2, §10). Parameters:

| param | value |
| --- | --- |
| beams | 32 rings, `linspace(-15, 45, 32)`, spacing 1.935° |
| azimuths | 1800 (0.2° step) |
| range | 0.5–70 m |
| along-ray noise σ | 0.02 m |
| sensor height | 1.0 m |
| azimuth splat `k_max` | 5 (Phase 2 choice; swept 1–9) |
| lateral jitter σ | 0.0 (measured dead end) |
| min points | 53,000 (rejection sampling) |

**Phase 0 measurements that shaped it** (`docs/SYNTHETIC_DATA.md` "Phase 0"):
map = 8,803,272 pts, NN spacing median 0.056 m (mean 0.058, p90 0.086); real
scan mean fill 57,209/57,600 beams (99.3%); scan→map residual at GT median
**0.040 m**, p99 0.09–0.26 m, **zero fraction beyond 1 m** — i.e. no clutter to
model; ICP fitness@GT mean 0.407 (sd 0.093, n=10); beam elevations exactly
`linspace(-15,+45,32)`; azimuth 1799/1800 bins at 0.2°; range min 0.69 / max
68.16 m, no returns at the 70 m cap.

Two findings from Phase 0 redirected the whole effort:
1. **ICP fitness is a local-enclosure statistic, not a match-quality one.**
   `refine_pose` crops the map to a 5 m radius while scans reach 70 m, so
   `corr(fitness@GT, frac(r<5 m)) = 0.995`, confirmed per-scenario (000000:
   fitness 0.4922 vs frac 0.4834; 000005: 0.5625 vs 0.5740; 000008: 0.2550 vs
   0.2519). The calibration target is therefore the scan's range distribution,
   not its cleanliness.
2. **The naive renderer under-returns in the near field by ~2×** while total
   point count looks fine (0.92–0.98× real): at 5 m an azimuth bin is 1.75 cm
   wide against map spacing 5.6 cm, so beams aimed at near geometry slip
   between samples and register on the far wall behind (points *relocated*,
   not lost). `frac(r<5.3 m)` real/synthetic ratios of 0.50×/0.59×/0.50× on
   000000/000008/000014. **"Point count is a misleading validation metric."**

**Acceptance gate — PASSED on structure** (`docs/SYNTHETIC_DATA.md` Phase 3;
`reports/SYNTHETIC_DATA_REPORT.md` §3.3):

| check | target | synthetic | verdict |
| --- | --- | --- | --- |
| `bl_bbs` score | ~97.74, not 100.00 | **98.19** | pass |
| SR@fine | 0.975 | **0.975** | exact match |
| a miss exists | yes | **000035** (e_t 47.0 m) | pass |
| runner-up FFT spread | 0.8628 | 0.8827 | pass |

But three inert-but-noted gaps remained: synthetic ICP converged **8.6× tighter**
(median e_t 0.62 mm vs real 4.33 mm), FFT magnitude **+11.4%** too high, and the
±0.02 per-scenario near-field gate (`frac(r<5.3)`) was **not reachable by any
`k_max`** — `|diff|` bottomed at 0.041, max error ~0.17 at every setting
(k_max 1/3/5/7/9 tested; see `docs/SYNTHETIC_DATA.md` Phase 2 table). The gate
was re-specified onto *within-scenario* fitness structure (which cancels a
uniform level offset) instead of absolute per-scenario fitness, and on that
re-specified test it **transferred almost exactly**: within-scenario fitness
spread mean 0.0654 (synthetic) vs 0.0665 (real); fitness@truth sd 0.0768 vs
0.0763; decision-margin correlation 0.92 (`docs/synth_research.md` §5.4
citing `docs/SYNTHETIC_DATA.md`).

**Postmortem hypothesis table H1–H5** (`reports/SYNTHETIC_DATA_REPORT.md` §3.4):

| hyp | mechanism | measured evidence | verdict |
| --- | --- | --- | --- |
| H1 self-matching | returns are map vertices scaled along the ray | e_t@GT under production ICP: real 3.36 mm vs synth 0.204 mm (16.5× raw, 6.2× after bias control) | partly refuted — renders too clean |
| H2 elevation smearing | nearest-ring snap `rint` → ±0.97° slab | real ring-0 floor 3.7135 m vs synth ≈3.49 m (−0.22 m grazing bias) | confirmed |
| H3 near-field holes | 0.2° bin = 1.75 cm at 5 m vs map spacing 0.056 m | `|Δfrac(r<5.3)|` floor 0.041, max 0.17 across all k_max | confirmed, structural |
| H4 point count | — | real 53,674–57,499 pts, 0/40 > 57,600 → one return per beam | refuted |
| H5 dev data is simulated | — | exact numpy idioms (rings/azimuth grid/GT); map float32 with Gaussian plane noise σ≈0.027 m, no clutter | confirmed |

**Two negative results, both measured, both closed** (`docs/SYNTHETIC_DATA.md`
"Two negative results…"; `reports/SYNTHETIC_DATA_REPORT.md` §3.5):

- **Lateral jitter is counterproductive.** Real's along-ray residual is
  range-independent (median 0.0399–0.0460 m across bands), so σ = 0.04 was
  calibrated to match it. It made the score *worse in the wrong direction*:

  | quantity | real | σ=0 | σ=0.04 |
  | --- | --- | --- | --- |
  | FFT score at truth | 1256.9 | +11.4% | **+19.7%** |
  | within-scenario fitness spread | 0.0665 | 0.0654 | **0.0607** |
  | peak 0 correct | 39/40 | 39/40 | 40/40 (easier) |
  | informative cases | 1 | 1 | **0** |

  Mechanism: BEV occupancy is **binary** — a cell counts 1 whether one point
  or fifty land in it. Spreading returns *along* a surface lights up more
  distinct map-occupied cells, so the score goes *up*, not down. Reverted to
  `--lateral-sigma 0.0` (kept as a flag for reproducibility only).
- **The residual distribution is the wrong calibration target.** Matching it
  to within 3% moved FFT 8 points further from real and shrank the aliasing
  structure the dataset exists to capture. Deeper point: λ uses
  `fft_pct_of_peak0`, a *ratio*, so a uniform FFT-magnitude scale error
  (the +11.4%) cancels exactly and is arithmetically invisible downstream.
  What was kept from this round: rejection sampling on point count
  (`--min-points 53000`), a genuine improvement.

**Phase A — the proposed self-matching-ICP fix — measured, cancelled**
(`docs/SYNTHETIC_DATA.md` "Phase A"). Idea: intersect the beam with the local
tangent plane through the picked map point instead of returning the vertex
itself. **It cannot work by construction**: `refine_pose` uses
`TransformationEstimationPointToPlane`, whose residual for a point
constructed to lie exactly on that plane is zero. Point-to-plane ICP is
deliberately blind to in-plane displacement. Proven with a stronger test —
isotropic 3‑D noise (which *does* have a normal component the metric
penalises) — swept up to σ=56 mm (the full map spacing, 2.8× the sensor's own
range noise):

| | real | synth | +iso 5 mm | +iso 20 mm | +iso 56 mm |
| --- | --- | --- | --- | --- | --- |
| median ICP error (mm) | **3.88** | 1.31 | 1.38 | 1.58 | **1.82** |

Even at the largest, best-aimed perturbation tried, synthetic (1.82 mm) never
reaches real (3.88 mm). Cause: the synthetic cloud is generated from the same
geometric model ICP fits it to, so zero-mean per-point noise averages out over
57k points; real scans differ because scan and map are two *independent*
samplings of the same surfaces. A rejected alternative — a per-scenario rigid
perturbation manufacturing the 4.33 mm statistic by construction — was
explicitly rejected as dishonest ("a reviewer asking how the number was
obtained gets a worse answer than an accurate limitation statement").

**Why v1 was abandoned** (`reports/SYNTHETIC_DATA_REPORT.md` §3.6): (a) the
near-field gate unreachable by k_max; (b) three inert-but-noted fidelity gaps;
(c) the 500-pose Phase 4 payoff was cancelled. Robustness evidence moved to
**degrading the real dev scans instead (H16)**, which carries no
generator-fidelity gap to defend — this is the "degraded data is primary"
decision (memory: `degraded-data-primary`). Re-entry condition frozen: a
generator must reproduce the 000014 aliasing miss on a synthetic copy of the
40 dev poses (score ≈98.19, SR 0.975).

#### Strategy 2 — `test_v2_output` set — REJECTED (H6b, 2026‑09‑12)

An unrelated, unknown-provenance 40-dir set (`lidar.pcd` only, same ids/poses
as `scenarios/dev/A`), scored unmodified against dev GT
(`docs/EXPERIMENTS.md` H6b; `reports/SYNTHETIC_DATA_REPORT.md` §4):

| | real `dev/A` | synth `test_v2_output` |
| --- | --- | --- |
| score | 97.74 | **99.89** |
| SR@fine / SR@coarse | 0.975 / 0.975 | **1.000 / 1.000** |
| mean loss | 0.0226 | 0.0011 |
| misses | 1 (000014, e_t 110.2 m) | **0** |
| median e_t over hits | 4.40 mm | 2.32 mm |
| runtime s/scenario | 4.22 | 4.24 |

**Rejected outright**: the one thing a synthetic set exists to reproduce — the
000014 aliasing structure — does not transfer; the true peak wins outright.
Other tells it is cleaner than real: FFT peak score at the answer ~1.6× real
(e.g. 000038: 2137 vs 1351), ICP fitness *lower* (0.18 vs 0.30 — fewer
near-field returns enclosed by the 5 m crop), and real 000036's 0.175 m/2.4°
refinement wobble absent (0.8 mm on synth). **"A set with no hard cases
measures nothing."** Do not run further experiments on it; any number derived
from it is meaningless.

#### Strategy 3 — v2 surfel ray-casting renderer (`tools/synth_raycast.py`, H24, 2026‑09‑17)

**The idea**: fix H1–H3 at once by replacing discrete map points with a
continuous surface (surfels) so beams hit the first surface instead of
slipping between samples, and cast on exact measured beam directions (no ring
snapping, no azimuth splatting) — built from a *measured* sensor model, not
assumed parameters (`docs/SYNTHETIC_DATA_V2.md` §1–3).

**Measured sensor model** (`tools/synth_measure.py`, both sets;
`docs/SYNTHETIC_DATA_V2.md` §2):

| quantity | dev (40 scans) | latest (300 scans) |
| --- | --- | --- |
| points/scan | 53,674–57,499 (mean 57,209); 0 > 57,600 | 57,047–57,539 |
| ring grid | `linspace(-15,45,32)`, spacing 1.9355°, within-ring sd ≤ 2e-6° | identical (sd ≤ 3e-5°) |
| azimuth grid | **endpoint-inclusive** `linspace(-180,180,1800)`, step 0.200111°; slot 0 never fires; seam pair at +180° | **uniform 0.2° step, phase −180°**, slot 0 fires |
| duplicate seam slots/scan | 31.8 | 0 |
| missing beams/scan | median 287 (mostly elev 0.5–8.2°) | median 180 (1.1%) |
| range min/max | 0.5000 (own-body floor) / 69.50 | 0.549 / 70.00 (true cap, 27 pts ≥ 69.99) |
| perp. surface offset (pulled to sensor = −) | −1/−2/−5/−8 mm by incidence; ≈−0.005 m | **−0.100 m constant**, all incidence/surface classes |
| noise σ (MAD, perp offset) | 0.0147–0.0283 by incidence | 0.0083–0.0171 |
| noise type | along-ray **additive** | same |
| map | 8,803,272 pts; plane-fit resid σ 0.0266 m; NN spacing med 0.056 m; float32 | identical |

Key findings: two per-set azimuth conventions; the latest set's −0.10 m offset
is a constant **along the surface normal**, not a range bias — this
overturns H23's original "−50 mm along-ray shrink" model (confirmed by
comparing along-ray residual vs cos(incidence): a constant normal offset
predicts a 100/cosθ along-ray residual and matches to within a few mm at every
incidence bin, e.g. 0.15–0.40: predicted 378 mm vs measured +378 mm;
0.90–1.00: predicted 105 vs measured +106 — whereas a fixed along-ray shrink
would predict a perpendicular residual of only 13–48 mm against the flat
−100 mm actually measured). Noise is additive along the ray; own-body returns
at r<0.51 m (2 dev scans) are not reproducible/modelled.

**Renderer design** (`tools/synth_raycast.py`; `docs/SYNTHETIC_DATA_V2.md` §3;
`reports/SYNTHETIC_DATA_REPORT.md` §5.3): per-map-point kNN (k=24, cap 0.3 m)
PCA plane → denoised centre → 2-triangle square splat of half-size α·sᵢ;
line-like/underdetermined → octahedron blob β·sᵢ; one global Open3D
`RaycastingScene` (Embree); exact 57,600 beams; deterministic
(`SeedSequence(seed).spawn(n)` → byte-identical reruns).

| constant | value | meaning |
| --- | --- | --- |
| α (splat half-size) | 0.375 used for the full run (swept 0.25–0.75; default flag 0.75) | α·local spacing |
| β (blob fallback) | 0.5 | β·spacing |
| k_nn / τ_res / τ_line | 24 / 0.07 m / 0.05 | PCA plane gates |
| own-body radius | 0.55 m | map filtered of points near any pose |
| normal offset | −0.005 m (dev) / −0.100 m (latest) | faithful per-set |
| noise σ | 0.02 m (dev) / 0.03 m (latest), additive | faithful per-set |

**Own-body model** (both docs agree): real scans contain own-body reflections
at r<0.51 m; merged into the map these form a solid shell ~0.5 m around every
pose that would block all far-field beams if not handled. The map is filtered
of points within 0.55 m of any scan pose (all 40 + 300), and rays are cast
from `origin + 0.5·dir`.

**5 surfel bugs found and fixed during bring-up** (both docs, §5.3/§3): (1)
splat vertex order (twisted quads); (2) octahedron texture-to-corner mapping;
(3) PCA eigenvectors read as rows instead of columns; (4) per-array vertex
offsets; (5) octahedron size cap.

**Performance**: scene build ≈40 s (≈18.2 M triangles); cast 57,600 beams
≈0.18 s/pose → 40 poses in 7.3 s. Memory fits in 31 GiB.

### A.2 Validation results, tiers 1–4 (pre-registered 20/20 split)

Split: `default_rng(20260917).permutation(40)` → 20 calibration / 20 held-out,
frozen into `docs/SYNTHETIC_DATA_V2.md` **before** the held-out run — the
mechanical guard was `tools/synth_validate.py --half heldout` refusing to run
unless the frozen thresholds section already existed in the doc. All three
halves (calib/heldout/all-40) ran; results are stable across halves (every
metric moves < 0.01).

**Tier 1 — per-beam** (`reports/SYNTHETIC_DATA_REPORT.md` §6.1;
`docs/SYNTHETIC_DATA_V2.md` §4.1a):

| metric | calib (n=20) | heldout (n=20) | all (n=40) | gate | verdict |
| --- | --- | --- | --- | --- | --- |
| median \|Δr\| (m) | 0.0433 | 0.0445 | **0.0439** | ≤ 0.03 | FAIL (ruled a) |
| frac \|Δr\| > 0.5 m | 0.199 | 0.207 | **0.203** | ≤ 3% | FAIL (ruled a) |
| hit/miss disagreement | 1.36% | 1.09% | **1.23%** | ≤ 2% | **PASS** |
| old renderer comparison | — | — | median 0.320 m; frac 0.419; disagree **52.3%** | — | v2 is 43× better on hit/miss |

**Mechanism (verified, pose 000000, ring 2, az −118.57°)**: the >0.5 m tail is
multi-view occlusion — the map is a union of 340 views, so beams passing
through a gap in one view hit surfaces visible from other views. Real hits
5.16 m, synth hits 1.81 m; the map genuinely has both surfaces on that ray (4
pts at 1.3–1.8 m from other poses, 43 pts at 4.0–5.8 m). The median excess
(0.0439 vs the 0.03 gate) is the map's own plane noise (σ≈0.027 m) that the
renderer denoises away: paired Δr ≈ plane residual ⊕ sensor noise → median
0.044, matching measurement almost exactly.

**Tier 2 — per-scan** (`reports/SYNTHETIC_DATA_REPORT.md` §6.2):

| metric | v2 | gate | verdict |
| --- | --- | --- | --- |
| points/scan | −0.58% | ±1.5% | **PASS** |
| frac(r<5.3) diff | **+0.0657** (all-40; calib +0.0650, heldout +0.0664) | ±0.02 for ≥18/20 | FAIL (ruled a) |
| F-score@5cm | **0.678** (0.714 at pose 000000) | ≥ 0.85 | FAIL (ruled a) |
| range JSD | 0.1025 (0.0115 in the §4.1 all-40 row) | — | reported |
| Chamfer real→synth / synth→real | 0.098/0.200 m (0.162/0.072 at 000000) | — | reported |

Reference that reframes the F-score gate: real→map F-score@5cm = **0.295**
(median 0.137 m) — the map's own fidelity to real scans bounds any
synth↔real F-score, so 0.85 is structurally unachievable with this map even
for a perfect renderer. v2's 0.714 (0.678 averaged) is 2.4× the map's own
fidelity.

**Tier 3 — ICP at GT, production params** (crop 25/match 0.1/max_nn 10/GM
0.02):

| metric | real | synth | gate | verdict |
| --- | --- | --- | --- | --- |
| e_t@GT median (raw/bias-corr) | 3.36/1.26 mm | **4.3/2.9 mm** | ratio [0.5,2.0] | FAIL (0.457; calib 0.411 FAIL / heldout 0.581 PASS) |
| fitted x-bias | +3.00 mm | **−4.2 mm** | control ≈0 | explained: dev normal offset −5 mm, not a bug |
| fitness median | 0.897 | 0.925 | paired \|Δ\| ≤0.02 | FAIL (0.032, ruled a) |
| inlier RMSE median | 0.043 m | 0.046 m | — | reported |

Synth is **2.2× worse** than real after bias correction — the safe direction
for a probe. Synth fitness is systematically higher than real (cleaner
render, the residual "too clean" effect of H1), but this does not flatter
e_t.

**Tier 4 — end-to-end**:

| metric | real | synth | gate | verdict |
| --- | --- | --- | --- | --- |
| SR@fine | **40/40** | **34/40** | equal | FAIL (synth worse — safe) |
| e_t median | 3.40 mm | 5.25 mm | not better at p<0.05 | **PASS** (p=0.0000 one-sided) |
| mean e_t ratio | — | 1199× | ≤1.5× | uninformative — dominated by 6 aliased poses; median ratio 1.54× |

**Aliasing mechanism (6/40 synth poses)**: 000005, 000006, 000026, 000027,
000029, 000035 — x-shifts at ~1–2× the map's 22.2 m structural period, exact
y, plus 180° yaw flips in some cases. FFT evidence (pose 000006): real rank0
= GT (2172.7) beats the alias by 63 pts; synth alias (2178.8) beats GT
(2173.8) by only 5 pts. The clean synthetic render of a self-similar map
matches the map's own BEV pattern at shifted poses; real scans carry unique
clutter plus the ~0.137 m map-frame offset that suppresses aliased peaks.
BEV-cell-uniqueness check (pose 000006): real 2,318 cells/475 unique (20.5%),
synth 1,802/410 (22.8%) — disproves the "synth cells ⊆ map cells" theory; the
mechanism is map self-similarity, not cell-subset identity. **Direction is
safe: aliasing makes synth worse, never better.**

**Alpha sweep** (2 poses, `docs/SYNTHETIC_DATA_V2.md` §4.1a):

| alpha | frac(r<5.3) 000000/000001 | pts 000000/000001 |
| --- | --- | --- |
| real | 0.4834/0.4848 | 57,484/57,467 |
| 0.25 | 0.5371/0.5881 | 52,991/52,401 |
| **0.375** | 0.5795/0.6183 | 57,153/57,050 |
| 0.50 | 0.6150/0.6552 | 57,421/57,394 |
| 0.75 | 0.6761/0.7136 | 57,477/57,482 |

frac rises monotonically with α; **even α=0.25 overshoots** the real frac.
α=0.375 chosen for points within ±1.5% of real. Full-40 mean at α=0.375:
0.4613 vs real 0.3956.

**Map vs single-view near-field** (pose 000000, r<5.3 m): the map has 23,100
near points, of which only **15.5%** lie within 0.1 m of the real scan's view
(median 0.426 m); the real scan's 27,790 near points are 44.4% within 0.1 m
of the map (median 0.138 m). This is the structural root cause of the
near-field density excess everywhere above.

### A.3 The four threshold decisions (all ruled "(a) accept-and-document" by the team, 2026‑09‑17)

`docs/SYNTHETIC_DATA_V2.md` §4.3, cross-referenced with
`reports/SYNTHETIC_DATA_REPORT.md` §6.6:

1. **frac(r<5.3) gate**: measured +0.066 excess, 7/40 within ±0.02. Ruled
   structural (multi-view map denser than any single view).
2. **F-score@5cm ≥0.85 gate**: measured 0.714, 2.4× the map's own real→map
   fidelity of 0.295. Ruled accept-and-document.
3. **Tier-1 per-beam gates** (median ≤0.03; frac>0.5m ≤3%): measured 0.0439/
   0.203; hit/miss still passes (1.23%). Ruled structural (map plane noise +
   multi-view occlusion), noting the 43× improvement over v1.
4. **Tier-3 fitness paired |Δ| ≤0.02 gate**: measured 0.0324. Ruled
   accept-and-document — fitness is a convergence-quality proxy, not a
   localization-error metric; the e_t ratio (safe direction) carries the
   error verdict.

### A.4 Is it good enough for validation? (verdict, §9 of the report)

**As a statistical substitute for real scans: NO.** Every accepted gap
(near-field density, F-score, per-beam tail, ICP fitness) traces to one root
cause: the map is a multi-view union, denser than any single real view — not
fixable without breaking the "render the map faithfully" contract.

**As a conservative probe: YES.** It never outperforms real data on any
metric (SR 34/40 vs 40/40; worse e_t at GT and end-to-end; aliasing only ever
hurts it). It is the only source of new-geometry evidence (procedural
buildings, planned but not built — see §A.6/Phase 4 below), aliasing-stress
evidence, and confirmation that the sensor model is understood. **Net value
delivered**: the synthetic 300-set exposed the z-frame band bug (H24) that
dev-40 alone could not — one scenario had carried the entire +1.75 gain from
the `[1,2,2,1,1]` band weights, and a compensating hack and a correctness fix
were indistinguishable at n=1 until the 300-set showed the same bug in a
different pipeline.

### A.5 The 4-agent research pass (`docs/synth_research.md`, 2026‑09‑15)

A consolidated pass across our own H6/H6b results plus four literature
surveys (physics-based simulation; learned synthesis; sensor-error models and
validation; alternatives to synthesis), overruled in several places by
measurements made the same day.

**Measured facts every proposal had to respect** (§2): the scan is an exact
32×1800 beam grid, capacity 57,600, real fills 53,674–57,499; dropout mean
0.73% (range 0.23–6.87%); the nearest-vertex residual (median 40.5 mm) is
mostly *discretisation* (map NN spacing median 55.9 mm), not sensor error; the
residual is **flat in incidence angle and range** (pooled 229,089 returns,
medians 38.9–49.3 mm with no growth pattern) — "any method whose mechanism is
range error as a function of incidence or range has nothing to fit here";
off-surface returns exist but are rare (0.76–3.12% beyond 0.10 m).

**Dead methods, with the specific reason each is dead** (§4): isotropic
noise/lateral jitter/residual calibration (already shown dead in H6); surface
reconstruction before ray-casting (Poisson/ball-pivot/surfels/NKSR/TSDF) —
"invisible to point-to-plane ICP: a return on an interpolated surface has ~0
distance to the local plane fitted through the same points, which is not what
the cost function sees"; parametric error models ε(incidence,range) — nothing
to fit, residual is flat; LiDARsim's ray-drop CNN, NeRF-LiDAR family,
CycleGAN/diffusion domain adaptation, DANN — all need 1,000×–100,000× more
frames than the 40 available; PolarMix/Mix3D/pose-jitter/residual-transplant —
break the (scan, pose) pairing or transplant discretisation, not sensor
error; CARLA/Gazebo/HELIOS++ — need meshes, not a point cloud, or have the
same nearest-point collision as ours.

**Worth pursuing, ranked** (§5): (1) mixed pixels at depth edges — the one
proposal all four surveys converged on, the only physical source of
off-surface returns (calibration targets: off-surface rate 0.76–3.12%, of
those 37–47% in front; residual p99 0.2957 m) — this became "F2" in the v1
report, low priority, never built. (2) Per-ring structured bias — measured
present but small (spread of ring medians 0.76 mm, max |bias| 3.0 mm, sign
consistent ≥80% of scans for 66% of rings) — "cheap to apply... it does not
change the parked status on its own." (3) Ray-drop as a lookup (not a
network) — the grid is exact and the target rate 0.73% is small enough for a
fitted (ring, incidence, range) lookup.

**Framing conclusion** (§6): no major localisation benchmark (KITTI, nuScenes,
Oxford RobotCar, NCLT, MulRan, Wild-Places, Newer College) evaluates on
synthetic scans; where synthesis appears it augments *training*, never the
scored set. The 40 real dev scans stay the scoring set regardless of generator
quality, and the robustness job synthetic data was for is covered instead by
degrading the real scans (H16), which has no fidelity gap to defend.

**Citation hygiene note** (§7): the literature surveys' reference lists were
found unreliable — NeuRAD credited to wrong authors, NeRF-LiDAR wrong
venue/year, LiDARsim conflated with the Waymo Open Dataset paper. Only a short
list was verified enough to cite (Manivasagam et al. CVPR 2020; Zhu et al.
CycleGAN ICCV 2017; Ganin et al. DANN JMLR 2016; PolarMix/Mix3D/Real3D-Aug).

**Phase 4 (procedural buildings), status: not built.** Both
`docs/SYNTHETIC_DATA_V2_PLAN.md` and the duplicate plan file
`go-through-the-repo-parallel-flame.md` specify `tools/synth_building.py` —
extending `render_search_animation.py::build_warehouse()` into a
parametrised triangle-mesh generator (height, rack levels, pitch, aisle
layout) to test whether the band structure and `[1,2,2,1,1]`-vs-legacy
weighting transfer to new geometry — gated on Phase 3 (v2 validation)
passing. Phase 3 passed on structure but with several ruled-(a) gate
failures; Phase 4 was never executed in the material reviewed. This is a real
gap: it is the only route to the *new-geometry* question, which neither the
300-set nor the map-transform tests (§B.4/§D.2 below) can answer, since those
reuse the same building.

### A.6 The `latest_scenarios` 300-set episode — full account

**What it looked like at first (H23, 2026‑09‑17).** 300 scenarios at
`scenarios/latest_scenarios/dev/A`, same map, same 32×1800 beam grid/70 m
sensor as dev, but measurably different range behaviour:

| | dev | latest |
| --- | --- | --- |
| scan→map residual at GT (median) | 40.5 mm | **92 mm** |
| returns beyond 0.10 m | 1–3% | **35%** |
| signed along-ray bias | ~−1 mm | **−50 mm** (90% of returns in front of the map) |
| along-ray noise sd | ~0 | **35 mm** |
| world-x bias on hits | +2.66 mm, 40/40 positive | −2.0 mm, 42% positive |

**Scores measured on it** (H23): shipped baseline 86.65, SR@fine 0.840
(252/300), hits median 31.8 mm; 47/48 misses were clean aliases (rack-pitch
failure), aliasing rate **16%** vs dev's 2.5%. Production scored *worse*:
75.31, 216/300, hits median 121 mm; λ=3 made it slightly worse still (74.20,
211/300). A 2×2 ablation (bands × match distance) found:

| bands | match | score | SR@fine | hits median |
| --- | --- | --- | --- | --- |
| new `[1,2,2,1,1]` | 0.1 | 75.34 | 216/300 | 121 mm |
| new | 0.3 | 77.50 | 216/300 | 40 mm |
| legacy `[1,1,1,2,2]` | 0.1 | 84.26 | 252/300 | 117 mm |
| **legacy** | **0.3** | **86.79** | **252/300** | **28 mm** |

At face value this drove two conclusions: **band weights own the aliasing**
(new weights cost 36 scenarios at either match distance, a 12% loss that
generalised from a single-scenario dev "win"), and **match distance owns the
accuracy** (0.1 m discards a third of every scan on this set; 0.3 m recovered
28–40 mm hits). The recommendation drafted from this was: **switch match
distance to 0.3 m in production.**

**Why it misled — the re-qualification (H26, MAP_AGNOSTIC.md §0).** The team
stated the set is **synthetic and unrepresentative**, which forced a
re-reading of every number above. A follow-up measurement
(`SYNTHETIC_DATA_V2_PLAN.md` "Side finding") found the −50 mm figure was the
*wrong model*: binning the along-ray residual by incidence angle showed a
flat **−100 mm perpendicular** (normal) offset, not a fixed along-ray shrink
— a constant shrink would predict a perpendicular residual of only 13–48 mm,
not the measured −99 to −100 mm at every incidence bin. So "latest" is a
different *generator*, not a harder real sensor; its −50 mm range bias is a
generator artefact.

**The final ruling** (`docs/EXPERIMENTS.md` H23 top-of-entry annotation and
H26 §0; also `docs/PIPELINES.md` "Terms used": "`scenarios/latest_scenarios`
(300) is synthetic and is never a basis for a score or a decision here"):

- **Match distance 0.3 recommendation: WITHDRAWN.** Its only support was the
  set's artificial −50 mm range bias. Production reverts to and stays at
  **match 0.1** (dev 99.9464 with z-shift + legacy weights + bias 0.002999).
- **The z-frame band fix (H24) STANDS** — this is a real bug in the stock
  baseline code, independently visible on dev (+1.7492 with stock weights)
  and confirmed by a second team independently; it does not depend on the
  300-set's fidelity.
- **The band-weight finding is real** in the sense that `[1,2,2,1,1]` did cost
  36/300 scenarios on this set, but that finding itself is now understood
  through H24: the new weights had been (accidentally) compensating for the
  z-frame bug, so its apparent "aliasing-fixing" power on dev was a hack, not
  a discriminativeness improvement — see §B below.
- The set is used henceforth **only as a smoke test, on explicit user request,
  and always labelled synthetic** (memory: `latest-scenarios-overfit`; cmds.md
  §17 "Synthetic 300, on explicit request only").

`docs/EXPERIMENTS.md` H23's own "Reading" section, written before the
re-qualification, is left in place but is superseded by its own header
annotation — worth flagging as an explicit **within-document disagreement,
resolved by a later ruling in the same file**: H23 body text still argues
"the two largest dev 'wins' — band weights and match 0.1 — were overfit to 40
clean scenarios... this set... should be the primary tuning and validation
ground from here"; the header note above it (added later) reverses that for
match distance specifically while keeping the z-frame point.

**GICP runs killed.** `reports/SYNTHETIC_DATA_REPORT.md` §8 records that GICP
(H25/H27) was originally benchmarked with the synthetic 300-set in mind, but
those runs were killed once the set was re-qualified as synthetic and are not
reported as results (only the synthetic-smoke-test note in `cmds.md` §17
survives: `./out/gicp/synth300/run.sh`, GICP loses there on accuracy — 36 vs
23 mm hits median at its best window — reported only as a smoke-test caveat,
never as a decision basis, per the H25 addendum).

---

## B. Map-agnosticism

### B.1 Motivation

Two triggers (`docs/MAP_AGNOSTIC.md` intro): (a) discovering that the band
weights were compensating for a frame bug in the stock baseline (H24), and
(b) being told the evaluation may use a different building and rig.
`docs/RULES.md`'s standing test — "would this still work if the eval set were
regenerated from a fresh seed tomorrow?" — became the bar for every
hardcoded constant in the pipeline. Two research agents contributed (a
hardcoded-assumption audit of both repos, and a precompute-strategy survey);
everything reported was filtered against direct measurements on the actual
map and scans.

### B.2 The audit table — every hardcoded constant, its damage, and derivability

(`docs/MAP_AGNOSTIC.md` §1, restated with the H26 EXPERIMENTS.md ranking;
values cross-checked against the H27/H26 measured results below.)

| # | constant | value | assumes | damage on a new map/rig | derivable at runtime? |
| --- | --- | --- | --- | --- | --- |
| 1 | `SENSOR_HEIGHT_M` | 1.0 (not in `calib.json`) | rig is 1.0 m above the floor | **FATAL** if the rig differs — z-frame band shift and ICP `init_z` both wrong | **Yes, from the scan**: RANSAC floor plane on downward beams → 0.995 ± 0.001 m on 4 dev scans, tilt 0.01° |
| 2 | band edges | fixed fractions of z-extent (1/12, 3.5/12, 6.5/12, 9.5/12) | five-layer warehouse | DEGRADES: a different ceiling height gets bands that mean nothing | **Yes, from the map z-histogram**: floor spike, shelf levels, ceiling structure, roof deck (34% of all points) |
| 3 | band weights | `[1,1,1,2,2]` | hand-set | DEGRADES | **Yes, from per-band BEV statistics** (occupancy/block-CV/ACF) |
| 4 | `BIAS_X_M` | 0.002999 | dev map's frame is 3 mm off GT | **WRONG on any other map** — no GT to re-fit | **No.** Ship 0; dev-only flag |
| 5 | query extent cap | `min(75, min(L,W)/2.5)` | 70 m lidar | breaks with a different range | **Yes**: `calib.json` carries `lidar.range_max_m` |
| 6 | `NMS_RADIUS_M` | 2.5 | "half a 5 m rack pitch" | DEGRADES (mis-sized for the map's real self-similarity period) | **Yes, from BEV autocorrelation** |
| 7 | `CROP_RADIUS_M`/`MATCH_DIST_M`/max_nn/GM scale | 25/0.1/10/0.02 | dev residual ≈40 mm, dev density | DEGRADES; match distance must exceed the scan-to-map residual, a property of the *pair* | crop: scale with detected period; match: from the first ICP pass's residual (not built); nn/GM: leave |
| 8 | whole-map FFT | one map-sized grid/band/heading | map fits and is fast | DEGRADES badly on a big map (~3 min/scenario on a 1×1 km map) | **Yes: coarse-to-fine + Fourier band batching** |
| 9 | floor at map z ≈ 0 | implicit in the z-shift | map frame's origin is the floor | DEGRADES if the map's z origin differs | **Yes**: floor plane from the map's z-histogram/RANSAC |
| 10 | full 360° sweep, 32×1800 grid | implicit | this beam grid | fine for point count; degrade tools assume the grid, pipeline does not | flag if azimuth coverage is partial |

Not on the list because they are portable as-is: `RESOLUTION_M`,
`YAW_STEP_DEG`, `ICP_ITERS`, the x/y origin shift (tracked and reversed), λ/K.

### B.3 Measurements that make the precompute concrete

**Map z-histogram** (0.25 m bins, `docs/MAP_AGNOSTIC.md` §2.1, cross-checked
against `out/prior_map.profile.json`): floor spike 0–0.25 m (1.23M pts per
H26 text; the raw profile's `band_stats_stock[0].n_points` = 2,123,456 for
the whole stock floor band, −0.06 to 0.96 m), shelf levels at
1.5–1.75/3.0–3.25/4.5–4.75/6.0–6.25 m, ceiling structure 11.0–11.5 m (0.74M
pts), roof deck 11.75–12.0 m holding **34% of all points** (3.0M). Troughs at
2.75–3.0, 3.75–4.0, 5.25–6.0, 6.5–10 m.

**Per-band discriminativeness**, current stock 5 bands, 0.25 m BEV
(`docs/MAP_AGNOSTIC.md` §2.2 and §7.1, matching `out/prior_map.profile.json`
`band_stats_stock` exactly):

| band | z range | occupancy | block-CV (5 m blocks) | ACF peak/sidelobe | points | CV weight |
| --- | --- | --- | --- | --- | --- | --- |
| floor | −0.06–0.96 | 97.3% | 0.02196 | 2.630 | 2,123,456 | 0.573 |
| low rack | 0.96–3.51 | 19.46% | 0.39619 | 1.418 | 1,698,717 | 0.908 |
| high rack | 3.51–6.57 | 10.26% | 0.65853 | 1.349 | 687,792 | 1.510 |
| lower ceiling | 6.57–9.63 | 3.29% | **1.49849** | 1.552 | 276,344 | **3.436** |
| roof deck | 9.63–12.19 | 99.49% | 0.01911 | 2.084 | 4,016,962 | 0.573 |

**Reading.** Floor and roof are spatially uniform (block-CV ≈0.02): their BEV
is essentially the building footprint, so their weight barely matters for
translation — which is exactly why `[1,1,1,2,2]` and `[1,2,2,1,1]` "worked"
about the same once the z-frame bug was fixed: the weight swap only ever
touched the two uniform bands' relative position, not the three middle
bands where the actual discriminative information lives. Candidate rule
tested: `w ∝ block-CV`, clipped to [0.25, 2], normalised to the current
total — this is `weights_blockcv_stock` in the profile:
`[0.573, 0.908, 1.51, 3.436, 0.573]`, i.e. **numerically the same as the
column above**, confirming the derived rule reproduces the hand-set weight
ordering on this map (not better — see §D.6).

**Structural periods** (BEV autocorrelation, high-rack band; §2.3): dominant
periods **22.2 m and 10.2 m along x**, **1.3 m along y** (2-D ACF read). The
self-repetition that produces the aliases is ~22 m, *not* the "5 m rack
pitch" assumed in earlier notes. The raw profile's 1-D marginal ACF (a
different, coarser read — see §C.4) gives 19.25/24.0/43.25 m along x and
5.0/10.25/15.25 m along y, differing from the 2-D read because the marginal
sums the whole profile along the other axis and loses axis locality;
`docs/MAP_AGNOSTIC.md` explicitly flags this as unresolved ("treat the
periods as order-of-magnitude until a 2-D peak read replaces the marginal
one" — **neither the 2-D-derived NMS/K nor the 1-D-derived ones were ever
evaluated in the pipeline**, see §D.9).

**Distinctiveness map** (§2.4, design only, not built as a pipeline flag): a
per-5m-block normalised cross-correlation of that block's BEV against the
rest of the map, giving a prior on aliasing risk per candidate and a
diagnostic of genuine building ambiguity. Described as "the honest version of
a search database" — gives most of what a landmark database promises without
descriptors that collapse under repetition. Status: design only.

**Sensor height from the scan alone** (§3.1, verified): RANSAC floor-plane
fit on returns below the sensor within 12 m gives 0.994/0.996/0.995/0.995 m on
000000/000014/000024/000031 (3.6k–6.8k inliers, tilt ≤0.01°), ~50 ms/scan.
"The constant is not needed."

**Range-bias/match-distance self-calibration** (§3.2, design only, not
built): after the first ICP pass, the median signed along-ray residual is a
range-bias estimate; its spread sets the next pass's match distance
(`match = clip(3×MAD, 0.1, 0.5)`). Explicitly noted: "this is what would have
handled the synthetic set's −50 mm shrink automatically — and it is the
right mechanism even though that set was fake." Status: designed, never
implemented (§D lists it among "not done").

### B.4 What was ruled out, and why

`docs/MAP_AGNOSTIC.md` §5:

- **FPFH / ISS / SHOT keypoint retrieval**: "every rack bracket has the same
  local shape; descriptors encode shape, not place. Fails by construction in
  a deliberately self-similar building."
- **Warehouse-specific landmark detectors** (columns, dock doors): not
  portable across buildings — defeats the exercise's purpose.
- **Scan Context / M2DP as the primary search**: place descriptors from a 5 m
  repeating layout alias exactly like the FFT does, with less recourse. Kept
  only as a *possible* pre-filter for a >5 km² map, after coarse-to-fine —
  never built.
- **Re-fitting `BIAS_X_M` without GT**: impossible by definition; ship 0.
- **Multi-resolution ICP for accuracy**: H14 already showed voxel
  downsampling costs precision once systematic offsets are handled; as a
  speed aid it is unnecessary since ICP already starts from the FFT peak.

### B.5 How map-agnosticism is validated without a second real map

(§6) Since a second real building was not available, three GT-exact
transforms exercise every hardcoded assumption on purpose while ground truth
stays exact:

- **Transformed-map test** (`rot90`): rotate the dev map 90°, translate by
  (+300, +200, **+0.7 m**), apply the same rigid transform to GT. Exercises
  x/y origin, floor-at-z=0, and sensor-height-vs-map-floor assumptions at
  once. "Today's pipeline would fail the +0.7 m z part outright — that is the
  test's value."
- **Enlarged-map test** (2×2 tile, GT of the 40 scenarios in one tile): four
  times the search space, three exact copies of every scenario's
  surroundings. **Never run** — flagged as "not yet run" in every status
  table (`docs/MAP_AGNOSTIC.md` §6, §7 note; H26 "not done" list; H27 "not
  done" list; `docs/PIPELINES.md` "2×2 tile not run").
- **Rig test** (`rig`): shift every scan by −0.3 m in z (as if the lidar sat
  at 0.7 m); GT unchanged. Self-calibration must recover 0.7 m and the score
  must not move.

Dev stays the byte-identity regression anchor; the H16/H18 stress suite
stays the robustness gate (and was **never run on v3 or gicp_v2** — with
every flag off, v3/gicp_v2 are v2/gicp respectively, so nothing regresses
until a flag is turned on, but the stress-suite behaviour of the flags
themselves is untested); the synthetic 300 stays a smoke test only.

---

## C. What was built

Three new files, nothing existing touched (`docs/MAP_AGNOSTIC.md` §7 intro;
confirmed by `docs/PIPELINES.md` lineage graph: `gloc_pipeline_v2.py`,
`baselines/` untouched; `git diff HEAD -- baselines tools/gloc_pipeline.py`
empty per H27).

### C.1 `tools/map_precompute.py`

One pass per map (~30 s; measured 31 s on the dev map, §7.1), MD5-guarded,
producing `map/<stem>.profile.json`. Every profile field, cross-checked
directly against `out/prior_map.profile.json` (read live for this report):

| field | dev-map value |
| --- | --- |
| `md5` | `4ae0ed5cbc4328a6defff96bb83b029d` |
| `n_points` | 8,803,272 |
| `x_min`/`x_max` | −0.0174 / 161.221 |
| `y_min`/`y_max` | −0.3944 / 98.022 |
| `z_min`/`z_max` | −0.0632 / 12.186 |
| `resolution_m` / `block_m` | 0.25 / 5.0 |
| `floor_z` | **0.005250622** m |
| `floor_fraction` | 0.98027 |
| `ceiling_z` | **11.911115** m |
| `ceiling_fraction` | 0.95369 |
| `bands_stock` | 5-band fixed-fraction split (table in §B.3) |
| `weights_stock_fixed` | `[1.0, 1.0, 1.0, 2.0, 2.0]` |
| `band_stats_stock` | occupancy/block-CV/ACF/n_points per band (§B.3 table) |
| `weights_blockcv_stock` | `[0.573, 0.908, 1.51, 3.436, 0.573]` |
| `bands` (histogram-derived, "adaptive") | 7-band split (§C.4) |
| `band_stats_adaptive` | occupancy/CV/ACF/n_points per derived band |
| `weights_blockcv_adaptive` | `[0.45, 0.686, 0.832, 1.169, 2.508, 0.905, 0.45]` |
| `periods_band` | `stock[2]` (high_rack) |
| `periods_x_m` / `periods_x_strength` | `[19.25, 24.0, 43.25]` / `[95.5, 76.4, 71.4]` |
| `periods_y_m` / `periods_y_strength` | `[5.0, 10.25, 15.25]` / `[9965.4, 9688.0, 8985.1]` |
| `nms_radius_m` | 1.5 |
| `k_suggested` | 10 |
| `lidar_range_m` | 70.0 |
| `sensor_height_hint_m` | `None` |
| `nn_spacing_m` (H27 addition) | 0.056 m (median 1-NN distance) |
| `z_hist` | the 5 cm z-histogram (omitted here per instructions — histogram data, not a scalar) |

**The trough-rule rewrite, and why** (`docs/EXPERIMENTS.md` H26): the first
rule — "cut wherever the histogram falls below 30% of the adjacent peak" on a
5 cm bin histogram — found nothing, because bin-to-bin wiggle is ~0.9 of the
signal at that resolution. The rule was rewritten to: find prominent peaks
first (prominence ≥ 0.5× height, histogram zero-padded so the floor spike
counts), then cut wherever the minimum *between two consecutive peaks* is
<0.5× the lower peak, placing the cut at the centre of the flat run ("the
empty air between rack levels is a plateau, not a V"). This produced the dev
map's 7 derived bands: floor / 1.06–2.76 / 2.76–4.36 / 4.36–8.11 /
8.11–10.76 / 10.76–11.66 / roof, with the underlying troughs at 1.06, 2.76,
4.36 (plateau centre 3.46–4.51), 5.49, 8.11, 9.99, 10.76, 11.66 — 9
candidate cuts merged down to 7 by capping the two sparsest neighbouring
bands (8.11–9.99 + 9.99–10.76).

### C.2 `tools/gloc_pipeline_v3.py` — every flag and its semantics

(`docs/MAP_AGNOSTIC.md` §7 intro + implementation notes; `docs/EXPERIMENTS.md`
H26 "Implementation" bullet; `cmds.md` §17; cross-checked against the
`params` block of `out/v3/*.meta.json`.)

v3 = v2 plus flags that default off; with every flag off it is
**byte-identical to v2** (verified twice, before and after the schedule edit
— `out/v3/ident_off.txt` `cmp`-equal to `out/h2h/z_dev_f1.txt`).

| flag | semantics |
| --- | --- |
| `--profile PATH` | load the MD5-guarded profile JSON produced by `map_precompute.py`; refused if the map's live MD5 doesn't match the profile's |
| `--profile-bands {auto,stock}` | pull `bands` (histogram-derived, 7-band) or `bands_stock` (fixed-fraction, 5-band) from the profile |
| `--band-weights {legacy,new,profile}` | `legacy` = `[1,1,1,2,2]`, `new` = `[1,2,2,1,1]`, `profile` = the profile's block-CV weight vector matching whichever band set is active |
| `--profile-nms` | use the profile's `nms_radius_m` instead of the hardcoded 2.5 — **never evaluated** (see §D.9) |
| `--profile-k` | use the profile's `k_suggested` instead of the hardcoded K — **never evaluated** |
| `--auto-sensor-height` | fit sensor height per scan (lowest 2 cm slab with ≥20% of the densest slab's count, two least-squares refits; guard ≥300 inliers and \|n_z\|≥0.98) instead of the hardcoded `SENSOR_HEIGHT_M=1.0` |
| `--z-source {fixed,floor,icp}` | with `--auto-sensor-height`: `floor` = `fit + profile floor_z`; `icp` = use ICP's own refined z; `fixed` = the hardcoded constant (default) |
| `--range-from-calib` | derive the query-extent cap from `calib.json`'s `lidar.range_max_m` instead of the hardcoded 70 m assumption |
| `--batch-bands` | weighted sum of the 5 band products in the Fourier domain *before* the single inverse FFT — one inverse FFT per heading instead of 5, byte-identical output |
| `--coarse-to-fine N` (`--coarse-per-heading M`) | 1.0 m coarse BEV pass over all headings, keep top-N regions, then exact 0.25 m local re-scoring inside those regions only — byte-identical because the fine re-score is a *direct sum* over the demeaned map grid at the query's occupied cells, not an approximation (max \|diff\| vs the full FFT surface: 1.2e-4) |
| `--match-dist-m A,B` | ICP window schedule: coarse pass at A m match distance, refine at B m — absorbs a peak that lands one BEV cell off after a profile/rotation change |
| `--lazy-k` (H27 addendum) | added to v3 after H28's K=3/λ=0.3 defaults; refine FFT candidates in rank order, stop once no remaining candidate can beat the running best blended score — exact |

### C.3 `tools/make_variant_map.py` — variants and GT handling

(`docs/EXPERIMENTS.md` H26 "Implementation"; `cmds.md` §17; directory listing
of `out/variants/` confirmed live: `out/variants/rig/{A,gt,map.pcd,
map.profile.json}` and `out/variants/rot90/{A,gt,map.pcd,map.profile.json}`,
each with the full 40 scan subdirectories `000000`–`000039`.)

| flag | effect |
| --- | --- |
| `--rotate-deg` / `--translate` | rotate + translate the map and GT rigidly (used for `rot90`: 90° + (300, 200, **0.7**) m) |
| `--tile RxC` | tile the map R×C (used for the 2×2 test — **never run**) |
| `--rig-dz` | shift every scan by dz in z, **and moves GT tz accordingly, since e_t is 3-D** |

**The rig-dz tz correction, specifically**: `out/variants/rig` was built with
`--rig-dz -0.3` (scans shifted −0.3 m in z, as if the lidar sat 0.3 m *lower*
than assumed, i.e. effectively a 1.3 m-high rig once corrected) — the GT tz
for that variant is correspondingly **1.3**, not the dev value of 1.0, so
that the ground truth stays exact under the simulated rig change; this is why
`--rig-dz` and not a raw scan edit was required (a raw z-shift on the scan
files alone would silently invalidate GT). `rot90`'s GT was likewise
transformed by the same rigid rotation+translation applied to the map so that
`e_t` computed against `out/variants/rot90/gt/A.txt` remains meaningful.

### C.4 The full dev-map profile tables

Reproduced in full in §B.3 (stock 5-band) and §C.1 (all scalar fields); the
derived 7-band table:

| derived band | z range | occupancy | block-CV | ACF ratio | points | CV weight |
| --- | --- | --- | --- | --- | --- | --- |
| 1 (floor) | −0.06–1.06 | 97.3% | 0.0220 | 2.630 | 2,145,370 | 0.450 |
| 2 | 1.06–2.76 | 18.9% | 0.3812 | 1.407 | 1,285,496 | 0.686 |
| 3 | 2.76–4.36 | 13.6% | 0.4625 | 1.340 | 568,889 | 0.832 |
| 4 | 4.36–8.11 | 9.8% | 0.6497 | 1.309 | 635,126 | 1.169 |
| 5 | 8.11–10.76 | 5.7% | **1.3934** | 1.239 | 329,415 | **2.508** |
| 6 | 10.76–11.66 | 17.1% | 0.5027 | 1.101 | 809,769 | 0.905 |
| 7 (roof) | 11.66–12.19 | 99.5% | 0.0204 | 2.198 | 3,029,206 | 0.450 |

Values above are the ones actually stored in `out/prior_map.profile.json`
(`bands`, `band_stats_adaptive`, `weights_blockcv_adaptive`), which match
`docs/MAP_AGNOSTIC.md` §7.1 to the digit.

### C.5 Sensor-height fit statistics

(`docs/MAP_AGNOSTIC.md` §7.2)

| set | n | mean | min | median | max | tilt max | inlier frac | fallbacks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dev | 40 | 0.9945 m | 0.992 | 0.995 | 0.995 | 0.04° | 0.31–0.62 | 0 |
| rig −0.3 m | 40 | 1.2946 m | 1.293 | — | 1.295 | 0.03° | 0.20–0.52 | 0 (9 with the rejected fraction guard) |

Fit is ~50 ms/scan, deterministic. With `floor_z` from the profile, dev
output z is **0.9997 ± 0.001 m** → 0.6 mm of the 3.29 mm mean e_t (vs 5.5 mm
of z error without the profile, and ~2 mm when ICP's own z is used instead —
this is the `floor` vs `icp` z-source comparison, see §D.5).

### C.6 Search timings

(`docs/MAP_AGNOSTIC.md` §7.3, one dev scan, single process, quiet machine)

| search | time | note |
| --- | --- | --- |
| full per-band FFT (v2 path) | 6.4 s | 645×394 fine grid, 5 bands × 120 headings |
| `--batch-bands` | 4.6 s | one inverse FFT per heading |
| `--coarse-to-fine 60` | 2.3 s | 162×99 coarse grid; 60 exact re-scores × 17² window, 32 ms each |

Worker init: 4.5 s (fine FFTs) vs 5.9 s (coarse FFTs + uint8 fine grids). All
three return the same top peak and yaw on the dev map; the gap widens with
map area (the coarse pass scales 16× better) — the 2×2 tile that would
measure this directly was never run.

---

## D. Verification results — every table

### D.1 Byte-identity guards

| guard | result |
| --- | --- |
| v3, every add-on off, vs v2 reference (`out/h2h/z_dev_f1.txt`) | **byte-identical**, checked twice (before and after the schedule edit) |
| v3 `--batch-bands` | byte-identical to (1) |
| v3 `--coarse-to-fine 60` | byte-identical to (1); max \|diff\| of the coarse-to-fine re-score vs the full FFT surface = 1.2e-4 |
| gicp_v2, every flag off, vs `gloc_pipeline_gicp.py` reference (`out/gicp/sch_raw_k10.txt`) | **byte-identical**, checked twice (`out/gicp_v2/off.txt` ≡ `out/gicp/sch_raw_k10.txt`) |
| gicp_v2 `--lazy-k` at λ=0 | byte-identical; sidecar shows 160/160 refinements skipped |
| gicp_v2 `--lazy-k` at λ=0.3 | byte-identical to the full-K λ=0.3 run (which itself equals the λ=0 output on dev); 153/160 skipped |
| gicp_v2 `--map-cov global --cov-cache` cache-miss vs cache-hit vs in-memory `global` | byte-for-byte identical; the float32 round-trip of cached covariances "moved no pose" |
| v3 `--lazy-k --coarse-to-fine 60 --batch-bands` (H27 addendum) | re-checked byte-identical to the v2 reference |
| `git diff HEAD -- baselines tools/gloc_pipeline.py tools/gloc_pipeline_v2.py` | empty — no existing pipeline files touched by any of this work |

### D.2 dev / rig / rot90 tables — v3 and gicp_v2

**v3 (`docs/EXPERIMENTS.md` H26 "Results"):**

| set | config | score | SR | mean e_t (mm) | note |
| --- | --- | --- | --- | --- | --- |
| dev | v3, all off | 99.8811 | 40/40 | 3.244 | byte-identical to v2 |
| dev | `--batch-bands` | 99.8811 | 40/40 | 3.244 | byte-identical; search 6.4→4.6 s |
| dev | `--coarse-to-fine 60` | 99.8811 | 40/40 | 3.244 | byte-identical; search 6.4→2.3 s |
| dev | `--match-dist-m 0.3,0.1` | 99.8805 | 40/40 | 3.266 | neutral |
| dev | `--profile-bands stock --band-weights profile` | 99.8817 | 40/40 | 3.233 | CV weights ≈ stock weights |
| dev | `--profile-bands auto` (7 bands) + CV weights | **99.6550** | 40/40 | **9.701** | 000020 slips 263 mm: peak one cell off, 0.1 m window can't recover |
| dev | same + `0.3,0.1` schedule | 99.8809 | 40/40 | 3.253 | slip gone; derived bands neutral |
| dev | `--auto-sensor-height --z-source floor` (no profile) | 99.7663 | 40/40 | 6.524 | fit 0.9945 m; map floor at +0.005 → 5.5 mm z error |
| dev | `--auto-sensor-height --z-source icp` | 99.8590 | 40/40 | 3.877 | ICP's own z ~2 mm off |
| dev | profile(stock) + `--auto-sensor-height --z-source floor` | 99.8795 | 40/40 | 3.294 | z residual 0.6 mm |
| dev | everything on (full stack) | 99.8789 | 40/40 | 3.312 | 16 s/scenario at 5 workers |
| **rig −0.3 m** | v3 off (=v2) | **89.4941** | 40/40 | **300.0** | hardcoded z: every scenario 300 mm out |
| rig −0.3 m | `--auto-sensor-height --z-source floor` | **99.7679** | 40/40 | 6.480 | fits 1.294±0.001, 0 fallbacks; ≡ dev's same-config 99.7663 |
| **rot90 +0.7 m** | v3 off (=v2) | **75.4574** | **0/40** | 701.0 | z off by 0.70 m; x/y still found |
| rot90 +0.7 m | profile + auto height (window 0.1) | 99.4792 | 40/40 | 14.707 | two ICP slips (000012 −0.268 y, 000037 −0.196 x) |
| rot90 +0.7 m | same + `0.3,0.1` schedule | **99.8792** | 40/40 | 3.306 | ≡ dev's same-config 99.8795 — frame, floor and rig all derived |

`(rig_ash, 97.45 with 9 fallbacks, is the rejected inlier-fraction guard —
see §D.4.)`

**gicp_v2 (`docs/EXPERIMENTS.md` H27):**

| set | flags off (z-shift, legacy) | agnostic stack |
| --- | --- | --- |
| dev | 99.9082 / 40 / 2.448 mm | 99.9053 / 40 / 2.531 mm |
| rig −0.3 m | **89.4934** (300 mm) | **99.9052** / 40 / 2.531 mm |
| rot90 +0.7 m | **75.4937, 0/40** | **99.9058** / 40 / 2.517 mm |

**Cross-refiner comparison (H27 addendum, "same agnostic stack on both
refiners"):**

| set | v3 (p2plane) | gicp_v2 (raw knn10, cached global cov) |
| --- | --- | --- |
| dev | 99.8789 / 40 / 3.312 mm | 99.9053 / 40 / 2.531 mm |
| rig −0.3 m | 99.8789 / 40 / 3.310 mm | 99.9052 / 40 / 2.531 mm |
| rot90 +0.7 m | 99.8792 / 40 / 3.306 mm | 99.9058 / 40 / 2.517 mm |
| **dev + dev bias, K=3, λ=0.3** | **99.9421** / 1.508 mm, 4.1 s/scan | **99.9474** / 1.328 mm, 2.0 s/scan |
| same pipelines, non-agnostic headline | 99.9464 (H24) | 99.9535 (H25) |

Both refiners are invariant to the rig and the map frame under the full
stack (the three rows agree to ±0.001); GICP keeps its ~0.02–0.03-point
accuracy lead over p2plane and remains twice as fast with cached
covariances; the agnostic stack costs 0.004–0.006 on dev (the 0.6 mm z
residual plus the CV weight change).

**Raw meta.json cross-check.** `out/bob/gicp_ag_bias.txt.meta.json` and
`out/bob/v3_ag_bias.txt.meta.json` (read live) confirm K=3/λ=0.3 and report
2.040 s/scenario (gicp_v2) and 4.075 s/scenario (v3) — matching the doc's 2.0
and 4.1 s/scan to within rounding.

### D.3 The one-cell-off ICP slip and why the 0.3,0.1 schedule became mandatory

Observed independently three times: dev with `--profile-bands auto` (000020
slips 263 mm), rot90 with the profile+auto-height stack at a 0.1 m window
(000012 −0.268 m in y, 000037 −0.196 m in x), and the GICP H25 schedule work
(referenced but not detailed in the H26/H27 material read for this section).
Mechanism: once anything moves the search grid — a rotated map, a different
band split, a different resolution derived from a profile — the FFT peak can
land one BEV cell (0.25 m) off the true optimum. A 0.1 m ICP match window
"cannot recover from it" (fitness collapses to 0.39 vs 0.90 on the affected
scenario). The `--match-dist-m 0.3,0.1` schedule (coarse 0.3 m pass, then
refine at 0.1 m) removes the mode: on dev it costs only 0.0006 of score
(99.8811→99.8805) and 0.0006 on the profile-auto case (99.6550→99.8809), and
on rot90 it turns 99.4792 (two slips) into 99.8792 (none). **Lesson recorded
explicitly**: "the ICP window schedule is not optional once the search grid
moves" — same lesson as H25's GICP schedule (a single 0.1 m GICP window also
parks at initialisation without the 0.3→0.1 stepped schedule, per the
`gicp-needs-window-schedule` memory and `docs/PIPELINES.md`'s note that GICP
"needs the schedule").

### D.4 The inlier-fraction guard failure and fix

The sensor-height floor fit originally used an **inlier-fraction guard**
(reject the fit if fewer than some fraction of below-sensor returns were
floor). Measured result: `rig_ash`, 97.45 with **9 fallbacks out of 40** — the
guard rejected 9 of the 40 rig-shifted scans even though their fitted heights
were *correct*, because the fraction of below-sensor returns that are floor
depends on the rig height itself (a higher rig sees proportionally more
non-floor returns below it, which is not a sign of a bad fit). **Rejected**
and replaced with an **absolute inlier-count guard**: accept only if the
plane fit has ≥300 inliers (not a fraction) and \|n_z\|≥0.98; the corrected
version (`rig_ash2`) gets **0 fallbacks** and 99.7679. `docs/MAP_AGNOSTIC.md`
§3.1 explicitly documents the guard change ("accept only if the plane has
≥30% inliers and \|n_z\|>0.98" — an earlier draft — vs the implemented
version in EXPERIMENTS H26: "an inlier *fraction* guard was tried first and
rejected 9 of 40 rig-shifted scans whose heights were correct").

### D.5 z-source: floor vs icp

On dev, with no profile: `--z-source floor` → 99.7663 (z error 5.5 mm because
the map's floor sits 5 mm above frame z=0 and the naive fixed height doesn't
know it); `--z-source icp` → 99.8590 (ICP's own refined z is ~2 mm off). With
the profile supplying `floor_z`, the floor-source result improves to 99.8795
with only 0.6 mm z residual — **the profile's floor_z is what makes the
floor-source method beat ICP's own z** (0.6 mm vs ~2 mm). Without the profile,
using ICP's own z (99.8590) is actually the better of the two — a
non-obvious result worth flagging: floor-source height fitting is *only* an
improvement over ICP's-own-z once paired with the profile's floor_z; alone it
is worse.

### D.6 Adaptive 7 bands vs stock 5 bands

Directly measured, dev, production ICP flags: 7-band (adaptive/histogram-
derived) scores **99.6550** (with a 263 mm slip on 000020) vs the stock
5-band's **99.8817** — i.e. the derived bands are *not* better, and in fact
regress hard until the 0.3,0.1 schedule is added (after which both converge
to ≈99.88, "derived bands neutral"). `docs/EXPERIMENTS.md` H26 states this
plainly: "the derived quantities are *neutral* on dev, not better... that is
the expected result on the map the constants were tuned for; the point is
that they exist without the map."

### D.7 CV block-weights

`--band-weights profile` on the stock 5-band split scores 99.8817 vs the
hardcoded `[1,1,1,2,2]`'s 99.8811 — a +0.0006 improvement, essentially a tie.
The derived weight vector `[0.573, 0.908, 1.51, 3.436, 0.573]` is close in
*relative shape* to the hardcoded `[1,1,1,2,2]` (both put the least weight on
floor/roof and the most on the sparse upper bands), which is the mechanistic
reason the two vectors tie: on this map, block-CV happens to rank the bands
the same way the hand-set weights did.

### D.8 Bias-included best-of-both

The single best headline number produced by combining the map-agnostic stack
with the pre-H28 dev-only x-bias and the post-H28 K=3/λ=0.3 selection
defaults: **gicp_v2 99.9474 / 1.328 mm at 2.0 s/scan**, and **v3 99.9421 /
1.508 mm at 4.1 s/scan** (H27 addendum table, §D.2 above). Both are
*slightly below* their non-agnostic headline numbers (gicp 99.9535, v2/H24
99.9464), i.e. the agnostic stack costs a small, measured amount of accuracy
on the map it was tuned against, in exchange for the rig/rotation invariance
demonstrated in §D.2.

### D.9 `--profile-nms` / `--profile-k` — never evaluated

Both flags exist in `gloc_pipeline_v3.py` (read the profile's `nms_radius_m`
and `k_suggested` instead of the hardcoded `NMS_RADIUS_M=2.5` and the
CLI-default K) but **no run in any table uses them**. `docs/MAP_AGNOSTIC.md`
§7 status table marks item 6 ("NMS radius/K") explicitly "**not evaluated**",
repeated verbatim in `docs/PIPELINES.md`'s v3 row ("`--profile-nms/--profile-k`
(never evaluated)") and in H26's "not done" list. Additionally, the two
period estimates that would feed these flags (2-D ACF: 22.2/10.2 m x, 1.3 m y
vs the profile's stored 1-D marginal ACF: 19.25/24.0/43.25 m x, 5.0/10.25/
15.25 m y) disagree with each other and neither has been reconciled — a
second, more basic gap underneath the "never evaluated" one.

### D.10 `--gicp-cov-radius profile` — rejected, with numbers

Idea (H27): KNN-10 covariances are implicitly a *distance* on this map
(nn_spacing 0.056 m → ~0.10 m neighbourhood), so a new, differently-dense map
should use a distance-based (Hybrid) search instead of a fixed count.
Implemented as `Hybrid(radius = 3×spacing = 0.169 m, max_nn 10)`. **Measured
result: 99.6504, with 3 gross misses and 0/600 agreement on the split-half
test** against the plain KNN-10 run. Mechanism: a radius cap starves sparse
regions of neighbours, producing degenerate covariances that derail GICP's
wide (0.3 m) stage. **Rejected**; "if density adaptation is ever needed it
has to scale the *count*, never cap the radius." The `nn_spacing_m` field
stays in the profile (for diagnostics / future use); the flag stays off by
default.

---

## E. Speed — the H27 bottleneck analysis and the exact speed-ups

### E.1 Stage-by-stage bottleneck table

(`docs/EXPERIMENTS.md` H27; identical table also in the plan file
`how-do-i-test-cozy-sedgewick.md` — one core, threads pinned,
`scenarios/dev/A/000000`, production config K=5/crop 25 m/raw KNN-10
covariances/schedule 0.3→0.1):

| stage | per call | × per scan | per scan | share |
| --- | --- | --- | --- | --- |
| FFT search, 120 headings × 5 bands | 4.9–6.1 s | 1 | ~6 s | 21% |
| scan covariances (57k points) | 0.06–0.09 s | 1 | 0.1 s | — |
| crop mask over 8.8M points | 0.13 s | 5 | 0.7 s | 2% |
| **covariances on the crop** (0.82–1.04M pts, KNN 10) | 1.25 s quiet, 2.5–4.4 s loaded | 5 | **6–17 s** | **45%** |
| GICP, two stages (target KD-tree ×2 + iterations) | 0.9 s quiet, 1.7–4.7 s loaded | 5 | 5–12 s | 30% |
| worker init | map load 3.9 s, raster+FFT 1.2 s (+47 s if `--map-cov global`) | once/worker | — | — |

≈28 s/scan single-core (23.1 CPU-s/scan measured in the 4-worker run). Two
doors closed by direct measurement: (1) GICP stage 1 converges by iteration
10 (poses at 10/20/30 identical, same wall time — open3d's own convergence
test already stops it, so **capping iterations buys nothing**); (2) a
scan-driven crop (map points within 0.75 m of the scan at the init pose: 44%
of the disc, identical pose) costs 0.45 s to select with a cKDTree, so with
global covariances already in place the net gain is ~0.

### E.2 The exact speed-ups, with byte-identity evidence and wall/CPU numbers

1. **`--lazy-k`.** Rationale: every log of every GICP run reports "overrode
   the FFT argmax in 0" — at λ=0 the answer is always FFT rank 0, so refining
   ranks 1–4 was 80% of refinement time for nothing; even at λ>0, candidate
   *j* can only win if `fft_pct_j + λ·1 > best_blended`, so refining in rank
   order and stopping once no remaining candidate can win is **exact**, not
   approximate. Measured: λ=0 → 160/160 refinements skipped, byte-identical
   output. λ=0.3 → 153/160 skipped (36 scans skip all four extra refinements;
   5 alias-prone scans refine 2–5), byte-identical to the full-K λ=0.3 run —
   which itself equals the λ=0 output on dev.
2. **`--map-cov global --cov-cache DIR`.** H25 had already shown the
   whole-map covariance estimate is a numerical tie with per-crop estimation
   (99.9083 vs 99.9094, agreeing on 248/600 in the split-half test) but cost
   47 s per worker to compute. Cached once per map under
   `out/cov_cache/<md5>.raw_knn10.f32.npy` (packed float32 upper triangle,
   211 MB, ~1 s to load), expanded to 3×3 float64 only on the crop slice. The
   float32 round-trip **moved no pose**: cache-miss ≡ cache-hit ≡ in-memory
   `global`, byte for byte.
3. **`--batch-bands`, `--coarse-to-fine 60`** (H26's search speed-ups, ported
   into GICP unchanged): each verified byte-identical to the full search
   *through GICP refinement* as well (not just through the p2plane path
   where they were first shown).

**Timing, each run alone, 4 workers, dev (40 scans):**

| config | wall | s/scan | CPU-s/scan | output |
| --- | --- | --- | --- | --- |
| gicp_v2, flags off (= `gloc_pipeline_gicp.py`) | 269.5 s | 6.67 | 23.1 | ≡ reference 99.9094 |
| `--lazy-k --map-cov global --cov-cache --coarse-to-fine 60 --batch-bands` | **41.4 s** | **0.96** | **3.04** | ≡ `global` 99.9083 |

**6.5× wall, 7.6× CPU, identical poses.** What remains per scan: ~2 s search
(coarse-to-fine), 0.13 s crop, ~0.9 s one GICP call; the 41 s wall total is
now ~20% worker init (map load + cache load), which amortises over more
scans in a longer run.

Raw meta.json confirmation (read live for this report): `out/gicp_v2/off.txt`
records 9.989 s/scenario (a slightly quieter box than the 6.67 s/scan H27
number, both are "flags off"); `out/gicp_v2/fast.txt` records **0.9597
s/scenario**, matching the doc's 0.96 s/scan almost exactly; `lazy_k_skipped_
total: 160` and `cov_cache_hit: true` confirm the mechanism in the params
block itself, not just the prose.

**On v3 (p2plane), the same `--lazy-k` addition** (H27 addendum): re-verified
byte-identical to the v2 reference; measured **10.6 → 2.8 s/scan at 3
concurrent lanes**.

### E.3 Dead ends (measured, not adopted)

| attempted speed-up | measurement | verdict |
| --- | --- | --- |
| capping GICP iterations | poses at 10/20/30 iterations identical, same wall time (open3d's own convergence test already stops early) | dead — nothing to cap |
| scan-driven crop (map points within 0.75 m of the scan) | keeps 44% of the 25 m disc, identical pose (0.0 mm) — but the cKDTree selection itself costs 0.45 s, and with global covariances already caching the whole map, net gain ≈0 | dead as measured; only worth it with a cheaper voxel-set selector (deferred, not built) |
| target KD-tree reuse across the 0.3→0.1 schedule stages | open3d rebuilds the KD-tree internally on every `registration_generalized_icp` call; reuse would need the C++ API or a single call with a distance schedule, neither available from Python | not reachable from the Python API — listed as "not done" in both H27 and the GICP plan file's "Deferred" section |
| `--gicp-cov-radius profile` (density-adaptive covariance neighbourhood) | 99.6504, 3 gross misses, 0/600 split-half (§D.10) | rejected — radius cap starves sparse regions |
| 2×2 tiled map (would validate coarse-to-fine's scaling claim directly) | never run | open, not a dead end — just undone |

The H28 compute audit (`docs/EXPERIMENTS.md` H28, referenced but outside the
line range assigned to this section) frames items 1–4 above as ~85–90% of a
production scan's single-core time (40.5 s), and states plainly which
speed-ups exist only for GICP today: "no p2plane version in our tree" for the
covariance cache (item 2) — i.e. `gloc_pipeline_v2.py`/`v3.py` on the p2plane
path has batch-bands and coarse-to-fine (via v3) but **no normals/covariance
cache and no `--lazy-k`-equivalent** in the *production* pipeline until the
H27 addendum ported `--lazy-k` into v3 specifically.

---

## F. Verdict table

| idea | worked / neutral / useless / rejected | evidence |
| --- | --- | --- |
| v1 z-buffer synthetic renderer (`synth_scan.py`) | **useless as scoring data, useful as a negative-result generator** | passed structural gate (98.19/0.975) but 8.6× tighter ICP, +11.4% FFT, near-field gate unreachable; parked (`SYNTHETIC_DATA.md`) |
| Lateral jitter fix for v1 | **useless — actively counterproductive** | FFT gap widened 11.4%→19.7%, informative case count 1→0 (§A.1) |
| Residual-distribution calibration for v1 | **useless — wrong target** | degraded every downstream metric; the gap it targets (FFT magnitude) cancels in the λ ratio anyway (§A.1) |
| Ray-plane self-matching-ICP "fix" for v1 | **rejected — provably cannot work** | point-to-plane ICP residual is zero by construction for an on-plane return; iso-noise up to 56 mm still short of real (§A.1) |
| `test_v2_output` set | **rejected outright** | no hard cases (0 misses, 40/40); FFT peaks ~1.6× real (§A.1) |
| v2 surfel ray-caster (`synth_raycast.py`) | **worked as a conservative probe; did not clear "statistically indistinguishable" bar** | never outperforms real (SR 34/40 vs 40/40); 4 gate failures all ruled accept-and-document as structural (§A.2–A.3) |
| Mixed-pixel / depth-edge returns (F2) | **not attempted (future work only)** | the one mechanism synth_research.md's 4 surveys converged on; never built (§A.5) |
| Procedural buildings (Phase 4) | **not attempted** | gated on Phase 3 passing; Phase 3 passed with caveats but Phase 4 never run (§A.5) |
| `latest_scenarios` 300-set as a real-data proxy | **rejected — synthetic, unrepresentative** | −100 mm normal offset is a generator artefact, not sensor behaviour; match-0.3 recommendation withdrawn (§A.6) |
| `latest_scenarios` as a bug-finding smoke test | **worked, once** | exposed the z-frame band bug (H24) that dev-40 alone could not (§A.4, §A.6) |
| Map z-histogram → band edges | **worked, neutral on this map** | 7 derived bands score 99.6550 alone (regression) but 99.8809 with the 0.3,0.1 schedule ≈ stock 99.8811 (§D.6) |
| Block-CV → band weights | **worked, neutral on this map** | derived weights ≈ stock weights numerically and in score (99.8817 vs 99.8811) (§D.7) |
| RANSAC floor-plane sensor height | **worked** | recovers rig height to ≤3 mm; turns rig-shift failure (89.49) into dev-equal accuracy (99.77–99.91) (§D.2, §D.5) |
| `floor_z` from profile + floor-source height | **worked, better than ICP's own z** | 0.6 mm z residual vs ICP's own ~2 mm (§D.5) |
| ICP window schedule (0.3→0.1) when the grid moves | **worked, mandatory** | removes one-cell-off ICP slips on rot90 and 7-band dev at a cost of 0.0006 on dev (§D.3) |
| Inlier-*fraction* guard on floor fit | **rejected** | 9/40 false-fallback on rig-shifted scans with correct heights (§D.4) |
| Inlier-*count* guard on floor fit | **worked (replacement)** | 0 fallbacks, 99.7679 (§D.4) |
| `--batch-bands` (Fourier band batching) | **worked, exact** | byte-identical, 6.4→4.6 s search, ported to GICP unchanged (§E.2) |
| `--coarse-to-fine N` | **worked, exact** | byte-identical (max diff 1.2e-4), 6.4→2.3 s search (§E.2) |
| `--lazy-k` | **worked, exact** | 160/160 (λ=0) or 153/160 (λ=0.3) refinements skipped, byte-identical; 6.5–7.6× overall speed-up combined with cov cache (§E.2) |
| `--map-cov global --cov-cache` | **worked, exact** | float32 cache round-trip moves no pose; 47 s→~1 s per-worker cost (§E.2) |
| `--gicp-cov-radius profile` (density-adaptive neighbourhood) | **rejected** | 99.6504, 3 gross misses, 0/600 agreement (§D.10) |
| `--profile-nms` / `--profile-k` | **untested, not a verdict** | flags exist, never evaluated in any run (§D.9) |
| GICP iteration cap | **useless** | converges by iteration 10 regardless (§E.3) |
| Scan-driven crop | **useless as measured** | selection cost (0.45 s) ≈ the saving once covariances are cached (§E.3) |
| KD-tree reuse across schedule stages | **not reachable** | open3d Python API rebuilds internally; needs C++ API (§E.3) |
| 2×2 tiled map test | **undone, not a verdict** | never run in any material reviewed (§B.5, §D.2, §D.9) |
| Post-ICP residual → match-distance self-calibration (§3.2 design) | **undone, not a verdict** | designed, would have auto-handled the fake −50 mm shrink, never implemented (§B.3) |
| Distinctiveness map (§2.4 design) | **undone, not a verdict** | designed as "the honest version of a search database," never implemented (§B.3) |
| FPFH/ISS/SHOT retrieval | **rejected by argument, not by measurement** | "every rack bracket has the same local shape" — self-similar building defeats descriptors by construction (§B.4) |
| Scan Context / M2DP as primary search | **rejected** | aliases like the FFT does, with less recourse; kept only as a hypothetical >5km² pre-filter, never built (§B.4) |
| Re-fitting `BIAS_X_M` on a new map | **rejected — impossible by definition** | no GT exists to fit it; ship 0 (§B.2, §B.4) |

---

## G. Consciously omitted

- **`docs/EXPERIMENTS.md` H28** (Compute audit) and its full body — the task
  scoped this section to H26/H27 (lines 2507–2786); H28 begins at line 2787
  and was only glanced at (through line ~2806) to confirm it doesn't
  contradict the H27 speed numbers used here, and is referenced once above
  for framing context (the "85–90% of per-scan time" and "no p2plane
  version" statements). Its full verdict table and the `docs/COMPUTE_AUDIT.md`
  document it points to are not reproduced.
- **`docs/EXPERIMENTS.md` outside the two assigned ranges** (377–479,
  1997–2072) and (2507–2786) — e.g. H24 (z-frame band bug fix itself), H25
  (the original GICP pipeline and its window-schedule finding), H29
  (far-clip fallback) are cited only where another source (MAP_AGNOSTIC.md,
  PIPELINES.md, memory) already brought them in; their own EXPERIMENTS.md
  entries were not read in full for this section.
- **`README_SOLUTION.md`** and **`docs/COMPUTE_AUDIT.md`** — referenced by
  the plan files and PIPELINES.md as documents that needed updating (e.g. the
  "~50–90k points" fix, the stale "v1 is production" label) but not
  themselves in the assigned source list; not read.
- **Five of the ten plan files were unrelated to this project and are
  excluded entirely:**
  - `what-is-the-current-dynamic-peach.md` — an onboarding-guide plan for an
    unrelated Android-malware-analysis codebase ("APK Sentinel / CyberShield").
  - `these-are-correct-right-ticklish-lerdorf.md` — a read-only verification
    of `bl_bbs`/`bl_ga`/`bl_gicp` baseline score numbers against
    `summary.json`; relevant to this repo but not to synthetic data or
    map-agnosticism, and produced no findings pertinent to this section.
  - `go-through-both-the-cozy-phoenix.md` — an internship/opportunity-search
    execution plan for a named individual, entirely unrelated.
  - `go-through-the-whole-federated-flamingo.md` — a ROS2/Point-LIO file-path
    relocation plan for a different robotics workspace (`Point_Lio_WS`),
    unrelated to this challenge repo.
  - `i-have-an-nvidia-swirling-acorn.md` — an Ethernet/NIC link-negotiation
    hardware diagnosis for a Jetson connection, unrelated.
  - `colcon-build-not-working-optimized-stream.md` — a `colcon build`
    dependency fix for `cartographer_ros`, unrelated.
  (Six listed above because `these-are-correct-right-ticklish-lerdorf.md` is
  repo-relevant but section-irrelevant; the other five are entirely
  off-topic. All ten filenames were opened; these six contributed nothing to
  sections A–F above.)
- **`i-have-synthetic-data-functional-finch.md`** — despite its filename,
  this plan is about a **vision/camera map-crop heuristic** (item detection,
  geometric bearing+range localization, `tools/item_catalog.py` /
  `vision_loc.py` / `gloc_vision_crop.py`), not synthetic LiDAR data. It is
  mentioned only in passing because it independently states the project
  constraint "no synthetic data" for the vision harness — consistent with
  the `vision-direction-constraints` memory — but its actual content (vision
  pipeline design) is outside this section's scope and is not otherwise
  summarized here.
- **`go-through-the-repo-parallel-flame.md`** was read but is a near-verbatim
  duplicate of `docs/SYNTHETIC_DATA_V2_PLAN.md` (same plan, same measured
  tables); its content is folded into §A.1/§A.5/§A.6 above rather than
  repeated separately.
- **Histogram arrays** in `out/prior_map.profile.json` (`z_hist`) and any
  other raw per-bin histogram data were excluded per the task's own
  instruction to read "non-histogram fields."
- **`out/synth_v2/dev/{calib,heldout,all}/validation.json`** raw JSON files
  were not opened directly (only listed); their content is already fully
  reproduced in prose/table form in `docs/SYNTHETIC_DATA_V2.md` §4.1a and
  `reports/SYNTHETIC_DATA_REPORT.md` §6, which were read in full and used as
  the source for every tier-1–4 number above.
- **The GICP H25 config's own detailed history** (window-schedule discovery,
  split-half numbers beyond what H27 restates) — H25 itself is outside the
  assigned EXPERIMENTS.md ranges and was not read; only H27's restatement of
  H25's headline numbers (99.9535, the tie at 248/600, the 47 s covariance
  cost) is used here, all attributed to H27's citation of H25 rather than to
  H25 directly.

---

# Part IV — Consolidated omissions and artefact index

**Literature grounding:** `reports/REFERENCES.md` lists, per technique used
in the final pipelines and the validation work (A1–A11 search/selection/data,
B1–B12 refinement/calibration/compute), the papers that establish it, with
citation keys for the write-up.

## What was consciously left out of this report

Each part lists its own omissions at its end; the union, in one place:

- **Raw per-scenario artefacts** (`submission.txt`, `score.json`,
  `pipeline.log`, `proto.json`, `results.csv`, `.meta.json` sidecars for the
  hundreds of intermediate sweep runs) — summarised through their `table.md`
  / `matrix.md` and the experiment log; only headline sidecars were opened to
  confirm flags and runtimes.
- **`docs/EXPERIMENTS.md` cross-range reading**: each part read its assigned
  H-range in full and the neighbouring ranges second-hand; nothing in
  H1–H29 is absent from the report, but H29 appears only in Part II and
  H26/H27 only in Part III.
- **The z-histogram array** in `out/prior_map.profile.json` (240 numbers)
  and the raw `validation.json` files of the synthetic v2 renderer —
  redundant with the tables reproduced.
- **Plan files unrelated to this project** (an Android onboarding guide, an
  internship search, ROS2 / Point-LIO / colcon / Jetson notes) — listed in
  Part III §G with their names.
- `docs/BASELINES.md` beyond its first 150 lines (the `bl_ga` crossover
  detail), rohit-vr's `METHOD` / `LIMITATIONS` / `QUEUE` documents and his
  `baselines/ci/docker` directories.
- An `--nms-radius-m` stress sweep: listed in the manifest, never run — no
  table exists.
- The two `.docx` reports in `docs/` were read as extracted text; their
  figures were not.

## Artefact index (where every number can be re-derived)

| topic | files |
| --- | --- |
| **pipeline explainers (step by step, plain language, block diagrams)** | `reports/PIPELINE_GICP_V2.md` (the submission refiner), `reports/PIPELINE_V3_POINT_TO_PLANE.md` (the fallback) |
| experiment log (H1–H31, scoreboard, tooling) | `docs/EXPERIMENTS.md` |
| pipeline registry and guards | `docs/PIPELINES.md`; commands in `cmds.md` §1–§18; `README_SOLUTION.md` |
| pipelines | `tools/gloc_pipeline.py` (v1), `tools/gloc_pipeline_v2.py` (production, `--band-z-shift`), `tools/gloc_pipeline_gicp.py` (H25), `tools/gloc_pipeline_v3.py` (H26 add-ons), `tools/gloc_pipeline_gicp_v2.py` (H27), `tools/bbs_blend.py` (H5) |
| measurement | `tools/icp_metrics.py`, `tools/bias_loo.py`, `tools/bench_param.py`, `tools/bench_methods.py`, `tools/robustness_gate.py`, `tools/robustness_sweep.py`, `tools/stress_suite.py` + `tools/stress_manifest*.json`, `tools/time_refine.py` |
| degradation | `tools/degrade_scan.py`, `tools/build_degraded_pack.py`, `docs/DEGRADE_GUIDE.md`, `docs/H16_ROBUSTNESS_PLAN.md`, `docs/ICP_GICP_PATTERN.md`, `reports/DEGRADED_DATA_REPORT.md` |
| benchmark tables | `out/bench/<param>/table.md` (H15), `out/robustness/*/table.md` (H16/H17), `out/stress/<suite>/matrix*.md` (H18–H22), `out/degraded-benchmark/{dev-stress,dev-hell}` (H17/H29) |
| head-to-head with rohit-vr | `out/h2h/*.txt` (+ `.meta.json`, `.log`); `../rohit-vr/Eternal-TechQuest/{README-BEST-CONFIG,CHANGELOG,BENCHMARK}.md` |
| GICP | `out/gicp/*.txt`, `out/gicp_v2/*.txt`, `out/h28/*.txt`, `out/cov_cache/` |
| map-agnostic | `docs/MAP_AGNOSTIC.md`, `tools/map_precompute.py`, `tools/make_variant_map.py`, `map/prior_map.profile.json` (regenerate: `cmds.md` §17), `out/variants/{rig,rot90}/`, `out/v3/`, `out/v3b/`, `out/bob/` |
| synthetic | `docs/SYNTHETIC_DATA.md`, `docs/SYNTHETIC_DATA_V2.md`, `docs/SYNTHETIC_DATA_V2_PLAN.md`, `docs/synth_research.md`, `reports/SYNTHETIC_DATA_REPORT.md`, `tools/synth_scan.py`, `tools/synth_raycast.py`, `tools/synth_measure.py`, `out/synth_v2/` |
| compute | `docs/COMPUTE_AUDIT.md` (H28) |
| earlier written reports | `docs/GLoc-Report-10-9-26.docx`, `docs/GLoc-Final-Report.docx` |
| plans (approved, per effort) | internal planning notes (map-agnostic, then GICP speed; synthetic data v2 = `SYNTHETIC_DATA_V2_PLAN.md`) |
