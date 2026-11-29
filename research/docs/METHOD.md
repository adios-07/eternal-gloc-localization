# Method: FFT + ICP blended peak selection

Technical reference for the approach that improves on the `bl_bbs` baseline.
Written to be readable without prior exposure to this repository — Section 2
explains the machinery before Section 4 changes it.

**Status: draft.** Blocks marked `[DATA NEEDED — ...]` are experiments not yet
run. Numbers that *are* present were measured in this repository and each one
names its source. Nothing here is estimated.

---

## 1. Summary

The shipped `bl_bbs` baseline searches every possible robot pose by FFT
correlation and returns **the single highest-scoring one**. It is right on 39 of
40 dev scenarios. The one it misses, it misses by 110 metres — because in a
deliberately repetitive warehouse the wrong aisle bay can out-score the right
one by a fraction of a percent.

We change only the final selection step. Instead of taking the single best
correlation peak, we take the **top K peaks**, run ICP refinement on each, and
choose between them using a **blend of two signals**:

```
score(peak) = fft_pct_of_peak0(peak) + λ · icp_fitness(peak)
```

| | score | SR@fine | scenarios wrong | notes |
| --- | --- | --- | --- | --- |
| `bl_bbs` baseline | 97.74 | 0.975 | 1 (`000014`) | single correlation argmax |
| **This method** | **99.49** | **1.000** | **0** | K=5, NMS 2.5 m, λ=1.37 |

Verified with `eval/score.py`, the official scorer (SR@coarse is also 1.000).

The key insight is that ICP fitness is **useless on its own** — selecting purely
by it scores 82.07 — but is valuable *as a tie-break weighted against* the
correlation score. Combining the signals works; substituting one for the other
does not.

---

## 2. Background for a new reader

### 2.1 The problem

A warehouse robot wakes up somewhere in a large building with no idea where it
is. It gets:

- a **prior map**: a 3D point cloud of the whole building (~8.8 M points,
  161 m × 98 m × 12 m), captured beforehand;
- one **scan**: a single 360° lidar sweep from wherever the robot currently is,
  expressed in the robot's own coordinate frame with no link to the map.

The task is to find the robot's **pose** — its position and heading in the map's
coordinate frame. Because the robot is on a flat floor with a known sensor
height, this reduces to three numbers: `x`, `y`, and the heading angle `yaw`.

### 2.2 What makes it hard

The warehouse is *built* to be ambiguous. Racking is laid out on a regular
~5 m pitch, and rack blocks repeat every ~52 m. Two bays a hundred metres apart
can present nearly identical geometry to a lidar. This is called **aliasing**:
several distinct places look the same to the sensor.

### 2.3 How the baseline searches (`bl_bbs`)

`bl_bbs` does an **exhaustive** search — it scores *every* candidate pose:

1. **Slice by height.** Both the map and the scan are cut into 5 horizontal
   height bands. The top two (ceiling structure: trusses, lamps, HVAC) are
   weighted 2× because the ceiling repeats less than the racking does.
2. **Rasterize.** Each band is flattened into a top-down 2D occupancy grid at
   0.25 m per cell — a cell is 1 if any point falls in it, else 0.
3. **Demean.** The map grid has its mean subtracted, so occupied cells score
   positive and empty cells negative. Without this, the floor slab (which
   occupies ~97% of its band) would dominate every comparison by trivially
   matching itself.
4. **Correlate by FFT.** For a fixed heading, one Fast Fourier Transform scores
   the scan against the map at **every possible (x, y) translation at once**.
   This is what makes exhaustive search affordable — otherwise it would be
   millions of independent comparisons.
5. **Sweep headings.** Repeat for 120 headings (0–360° in 3° steps).
6. **Take the argmax.** The single highest-scoring (x, y, heading) wins.
7. **Refine with ICP.** The winner is polished locally (see below).

Steps 1–6 produce, for the winning heading, a 2D grid of scores over the whole
warehouse floor. The high points of that grid are what we call **peaks**.

### 2.4 What ICP and "fitness" are

**ICP** (Iterative Closest Point) is a local refinement algorithm. Given a
roughly-correct pose, it repeatedly matches each scan point to its nearest map
surface and nudges the pose to reduce the total mismatch. It only polishes — it
cannot relocate a pose that is 110 m wrong.

**ICP fitness** is a by-product: the fraction of scan points that found a close
match in the map after refinement. It ranges 0–1; on this data typical values
are 0.25–0.55.

**What fitness actually measures here, which is not what the name suggests.**
`refine_pose` crops the map to a **5 m radius** around the candidate, while
scans reach 70 m — so any scan point beyond the crop can never find a
correspondence and is counted as a miss. Measured over the dev set,
`corr(fitness@GT, frac(r < 5 m)) = 0.995`: fitness is very nearly *the fraction
of returns falling inside the crop*. It is closer to a **local-enclosure**
statistic — how boxed-in the candidate pose is — than to a match-quality one.

That mechanism explains something the numbers alone do not. Two aliased bays
with similar enclosure produce near-identical fitness, which is exactly why
alias fitness gaps sit at noise scale (0.001–0.004, see H4 in
[`EXPERIMENTS.md`](EXPERIMENTS.md)) and why fitness fails as a standalone
ranker. It discriminates when two candidates genuinely differ in local
geometry, and not otherwise.

Even so, fitness is computed from the **full 3D scan against local map
surfaces**, whereas the FFT score comes from a **coarse 2D occupancy overlap**.
They remain genuinely different views, which is why combining them beats either
alone.

### 2.5 Glossary

| term | meaning |
| --- | --- |
| **peak** | a high-scoring cell in the correlation grid — a candidate pose |
| **peak_rank** | 0 = highest FFT score, 1 = second, etc. |
| **FFT score** | the multi-band demeaned correlation value at a peak |
| **`fft_pct_of_peak0`** | a peak's FFT score ÷ the best peak's FFT score (so the best is always 1.00) |
| **ICP fitness** | fraction of scan points matched after ICP refinement |
| **NMS** | non-maximum suppression: discard peaks too close to an already-taken one, so candidates are distinct places rather than several cells of one bump |
| **S-fine** | success threshold: translation error ≤ 0.5 m **and** rotation error ≤ 5° |
| **SR@fine** | fraction of scenarios meeting S-fine using the submitted pose |
| **oracle@fine** | fraction where *any* submitted candidate meets S-fine — an upper bound on what better ranking could achieve |
| **score** | the challenge's headline metric, `100 × (1 − mean loss)`; 100 is perfect |

---

## 3. The failure being fixed

`bl_bbs` misses exactly one dev scenario: **`000014`**. Measured with
`tools/bbs_debug.py`:

| | FFT score | position | error vs truth |
| --- | --- | --- | --- |
| peak 0 — what the baseline submits | **752.7** (100%) | x=126.7 | **110.21 m** |
| peak 1 — the true pose | 748.7 (**99.47%**) | x=16.4 | 0.00 m |

Same heading to within 0.08°, same northing to within 3 mm, but 110.2 m along
the aisle on an identical-looking bay. The wrong answer wins by **0.53%**.

Two facts follow, and they define the whole approach:

1. **The search is not broken.** It evaluates the true pose at every heading and
   never loses it. Across all 40 scenarios the true pose is present in the top 5
   peaks **every time** (`oracle@fine` would be 1.000).
2. **The defect is selection.** Everything downstream is about choosing better
   among candidates the search already found.

---

## 4. What we changed

### 4.1 Baseline pipeline

```
scan + map → FFT search over all (x, y, heading)
           → take single argmax
           → ICP refine it
           → submit
```

### 4.2 Our pipeline

```
scan + map → FFT search over all (x, y, heading)          ← unchanged
           → take top K peaks from the winning heading,
             non-max suppressed at radius R               ← new
           → ICP refine each of the K independently       ← new
           → pick argmax of  fft_pct + λ · icp_fitness    ← new
           → submit that one pose, weight 1.0
```

The search — the expensive part — is **identical**. We only add ICP runs on the
extra candidates and change which one is chosen. The submission is still a
single pose at full confidence, so there is no hedging and no risk of diluting
the scenarios the baseline already gets right.

### 4.3 The scoring formula

```
score(peak) = fft_pct_of_peak0(peak) + λ · icp_fitness(peak)
```

- **`fft_pct_of_peak0`** — the peak's FFT score divided by the best peak's FFT
  score. Peak 0 is always exactly 1.00; a peak 5% weaker is 0.95. Normalising
  matters: raw FFT scores vary by scenario (752 here, 1905 there), while ICP
  fitness is always 0–1. Dividing puts both terms on a comparable scale so a
  single λ works across all scenarios.
- **`icp_fitness`** — as defined in §2.4, already 0–1.
- **λ** — the exchange rate between the two signals. λ=0 ignores fitness
  entirely and reproduces the baseline exactly. λ=∞ ignores the FFT score and
  selects purely on fitness.

---

## 5. The three parameters

| parameter | what it controls | trade-off |
| --- | --- | --- |
| **K** (peaks considered) | how many candidates get ICP and enter the choice | larger K means the true pose is more likely to be among the candidates, but costs one extra ICP run each and adds more chances for a noisy alias to win |
| **R** (NMS radius) | minimum spacing between candidates | too small returns several cells of the *same* bay, wasting candidate slots; too large may suppress a genuinely distinct neighbouring bay |
| **λ** (blend weight) | how much fitness can override the FFT score | too small and it never overrides (baseline behaviour); too large and fitness noise overturns correct correlation decisions |

Values used for the headline result: **K = 5, R = 2.5 m (half a rack pitch),
λ = 1.37**.

> **[DATA NEEDED — NMS radius characterisation]**
> Only R = 2.5 m has been run for this method. R = 5.0 m (one full rack pitch)
> is untested here. At R = 2.5 m we measured **25 peak pairs closer than one
> rack pitch**, meaning some candidate slots were spent on the same bay twice —
> so R = 5.0 m may use the K slots more efficiently. Produce with:
> `python tools/topk_peak_dump.py --scenarios scenarios/dev/A --map map/prior_map.pcd --gt scenarios/dev/gt/A.txt --k 10 --nms-radius-m 5.0`

---

## 6. Results

### 6.1 λ sweep — measured

K = 5, R = 2.5 m, all 40 dev scenarios. `score` is the challenge headline metric.

| λ | SR@fine | score | what changes vs λ=0 |
| --- | --- | --- | --- |
| 0 (= baseline) | 0.975 | 97.74 | — |
| 0.01 | 0.975 | 97.74 | — |
| 0.03 | 0.975 | 97.74 | — |
| **0.1** | **1.000** | **99.49** | `000014` fixed |
| **0.3** | **1.000** | **99.49** | `000014` fixed |
| **1** | **1.000** | **99.49** | `000014` fixed |
| **3** | **1.000** | **99.49** | `000014` fixed |
| **10** | **1.000** | **99.49** | `000014` fixed |
| 30 | 0.975 | 97.76 | `000014` fixed, `000027` broken |
| 100 | 0.850 | 89.04 | 7 scenarios broken |
| ∞ (fitness only) | 0.675 | 76.83 | 13 scenarios broken |

### 6.2 The optimal λ range — measured exactly

The grid above only samples λ. The winner of a scenario changes only where two
peaks' score lines cross, so SR@fine is a **step function** of λ whose
breakpoints can be solved algebraically. Doing that gives the exact answer
rather than one inferred from samples:

> **SR@fine = 40/40 = 1.000 for λ ∈ (0.06926, 27.19)**
> A single open interval, **392× wide**. Geometric centre **λ = 1.37**.

The width matters more than the centre. A 392×-wide plateau means λ is not a
delicate parameter — anything from ~0.07 to ~27 gives an identical, perfect
result on this data.

**Verification.** A submission built at λ = 1.37 and scored with the official
`eval/score.py`: **score 99.49, SR@fine 1.000, SR@coarse 1.000**.

> **[DATA NEEDED — λ vs accuracy figure]**
> Figure: x = λ on a log scale, y = SR@fine (and score on a second axis), with
> the optimal interval shaded and its two edges annotated. Should visibly show
> the flat baseline region below λ≈0.07, the perfect plateau, and the collapse
> beyond λ≈27 down to the fitness-only value at λ=∞. Ideally one line per
> (K, R) configuration once §6.3 exists. Save to `docs/images/`.

### 6.3 K and NMS radius

> **[DATA NEEDED — K × NMS results table]**
> Table: for each (K, R) combination, the optimal λ interval, the SR@fine and
> score achieved, and whether the plateau widens or narrows. This is the
> evidence that λ ≈ 1 is robust rather than fitted to one configuration.
> Suggested grid: K ∈ {1, 3, 5, 7, 10} × R ∈ {2.5, 5.0}.
>
> Efficiency note for whoever runs it: NMS peak selection is greedy, so the
> first 5 peaks of a K=10 run are **identical** to a K=5 run. One dump at K=10
> per NMS radius therefore yields the accuracy analysis for every smaller K by
> truncation — only the *timing* needs separate runs.
>
> | K | R (m) | optimal λ range | SR@fine | score |
> | --- | --- | --- | --- | --- |
> | 5 | 2.5 | (0.06926, 27.19) | 1.000 | 99.49 | ← the only row measured so far
> | … | … | | | |

### 6.4 Compute cost

Controlled measurements that **do** exist, taken on a quiet machine with
`/usr/bin/time` (true wall clock ÷ 40 scenarios):

| configuration | sec/scenario |
| --- | --- |
| `bl_bbs` baseline, 8 workers | 3.75 |
| `bl_bbs` baseline, 16 workers | 3.11 |

Doubling workers buys only 1.21×, because the FFT is memory-bandwidth bound and
the workers contend for it (CPU-seconds rise ~70%).

**Expected cost shape for this method**: total ≈ *search* + *K × ICP*. The
search is unchanged and dominates; each extra ICP runs on a 5 m local crop and
is comparatively cheap. The NMS radius should have essentially no cost effect,
since it only changes a suppression test during peak selection.

First measurement of this method, `tools/bbs_blend.py` at K=5, 8 workers:
**3.89 s/scenario**, against the controlled baseline's 3.75 — **+3.7%** for four
extra ICP runs, consistent with the shallow slope predicted above. Treat as
preliminary: this run was not interleaved with the baseline run it is compared
against, so it carries the cross-run caveat described earlier. The K sweep below
is what would settle it.

> **[DATA NEEDED — compute figure and timing table]**
> Figure: x = K, y = sec/scenario, one line per NMS radius, with the baseline
> (K=1) marked as the anchor. Plus the underlying table (wall time, sec/scenario,
> CPU-seconds, peak RSS). This tests the cost model above — in particular
> whether the slope in K really is shallow enough that a larger K is affordable.
> Must be measured on a quiet machine, runs sequential (never concurrent), with
> `/usr/bin/time`, ideally 2 interleaved repetitions per point.

> **Do not use the K = 1 / 3 / 5 figures of 7.89 / 8.15 / 8.38 s per scenario
> that appear in earlier notes.** They were taken while the machine was under
> uncontrolled load — two byte-identical baseline runs differed by 1.8× in that
> period — and they were run in ascending K order, so the rise is confounded
> with machine drift. They also measured a different (hedging) variant. They are
> unusable and are recorded only so nobody quotes them.

---

## 7. Why it works

The blend behaves as a **ratio test**. Rearranging, an alias beats peak 0 only
when

```
fitness_lead  >  (1/λ) × fft_deficit
```

where `fft_deficit = 1 − fft_pct_of_peak0` and `fitness_lead` is its fitness
advantage over peak 0. So a candidate must "pay" for its correlation weakness in
fitness.

The scale that makes this work was measured. Over the 39 scenarios where the FFT
argmax is already correct — where any fitness lead by an alias is *by
construction* noise — the best alias's fitness lead is at most **+0.0052**
(99th percentile +0.0046), and an alias leads at all in 12 of those 39.

So at λ = 1.37:

- a typical alias sits ~5% down on FFT and would need a fitness lead of ~0.037
  to win — **7× more than noise can supply**. Correct decisions are safe.
- `000014`'s true peak is only **0.0053** down on FFT while leading fitness by
  **0.0771** — it clears the bar easily.

It is the only candidate in the entire dev set with a tiny FFT deficit paired
with a large fitness lead, which is exactly the signature of a genuine
correlation near-tie.

### Worked example — `000014`, K=5

| peak | fft_pct | icp_fitness | error | blended score at λ=1.37 |
| --- | --- | --- | --- | --- |
| 0 (alias) | 1.0000 | 0.3656 | 110.21 m | 1.501 |
| **1 (truth)** | 0.9947 | 0.4427 | 0.00 m | **1.601** ← wins |
| 2 (alias) | 0.7995 | 0.3749 | 111.10 m | 1.313 |
| 3 (alias) | 0.7347 | 0.3798 | 86.95 m | 1.255 |
| 4 (alias) | 0.7293 | 0.4430 | 16.80 m | 1.336 |

This table also explains why a simpler idea fails. Peak 4 has the **highest raw
fitness** of all five (0.4430 vs the truth's 0.4427 — ahead by 0.0003). Any rule
that picks by fitness alone, or that "overrides the FFT winner when some
candidate's fitness lead is large enough", selects peak 4 and lands 16.8 m from
the truth. The blend penalises peak 4's 27% FFT deficit and it loses
comfortably. See `docs/EXPERIMENTS.md` (H4) for that experiment.

---

## 8. What did not work

Recorded because a technical report needs the negative results. Full detail in
[`EXPERIMENTS.md`](EXPERIMENTS.md).

| approach | score | SR@fine | why it failed |
| --- | --- | --- | --- |
| H1 — submit multiple hypotheses, hedge the weights | 79.00 | 0.975 | aliases routinely score within 10% of the truth, so the hedge fired on *correct* scenarios too and diluted them |
| H2 — re-rank candidates with the camera | 78.37 | 0.825 | scenes are deliberately low-contrast (grayscale std ≈ 7); edge agreement demoted correct answers |
| H3 — select purely by ICP fitness | 82.07 | 0.750 | fitness differences between aliases are 0.001–0.004, i.e. noise; fixed `000014`, broke 10 others |
| H4 — override the FFT winner only when the fitness lead is large | ≤ 97.74 | 0.975 | no threshold beats the baseline: it fires on the right scenario and still picks the wrong peak (see §7) |
| **H5 — blend both signals (this document)** | **99.49** | **1.000** | — |

The pattern across H3 and H4 is that both *replace* the FFT score at the moment
of decision. H5 keeps it.

---

## 9. Limitations and threats to validity

State these plainly in any report; they are material.

1. **The entire improvement is one scenario.** The dev split has exactly one
   case (`000014`) where the correct answer is not the FFT argmax. 99.49 vs
   97.74 rests on fixing that single scenario. n = 1.
2. **λ is tuned on the data it is evaluated on.** One hyperparameter fitted on
   the same 40 scenarios. The 392×-wide plateau is a genuine mitigation — the
   result is not sensitive to the exact value — but a wide plateau established
   from one positive example is still one example. The eval set is what counts.
3. **The interval's bounds each come from a single scenario.** The lower bound
   (0.069) is set by `000014`; the upper bound (27.19) by one alias in `000027`.
4. **NMS radius is uncharacterised** for this method (§5 placeholder). Since
   `000014`'s near-miss peak 4 was a candidate only because R = 2.5 m, a
   different R could move the interval.
5. **The cost delta is not measured** (§6.4 placeholder). The cost model is a
   prediction.
6. **Dev split only.** No eval-set number exists.

---

## 10. Reproduction

Everything runs locally without Docker; see [`../cmds.md`](../cmds.md) for
environment setup.

### The method, end to end

`tools/bbs_blend.py` is the whole pipeline in one command — search, top-K peaks,
ICP on each, blended selection, submission. Defaults are the settings described
in this document (K=5, R=2.5 m, λ=1.37):

```bash
.venv/bin/python tools/bbs_blend.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out submission.txt --workers 8
```

Then score it:

```bash
.venv/bin/python eval/score.py --submission submission.txt \
    --gt scenarios/dev/gt/A.txt --track A --split dev --method blend \
    --out-dir results
```

`--k`, `--nms-radius-m` and `--lambda` are all exposed. **`--lambda 0`
reproduces the `bl_bbs` baseline exactly** (byte-identical submission), which
doubles as a regression test of the search and ICP path.

The file is deliberately self-contained for shipping in a submission image: it
imports only numpy, open3d and the challenge's own `baselines/common` library —
nothing from the other tools in `tools/`, none of which are part of the method.

**Verified** (all three checks passed):

| check | result |
| --- | --- |
| `--lambda 0` vs the shipped baseline | byte-identical submission |
| `--lambda 1.37` scored with `eval/score.py` | **99.49, SR@fine 1.000, SR@coarse 1.000** |
| poses vs the original 99.49 submission | max Δx = Δy = Δyaw = 0.000e+00 |

Exactly one scenario (`000014`) is won by a non-zero peak rank, matching the λ
sweep.

### Analysis tooling (not part of the method)

To regenerate the per-peak data and the λ sweep behind §6:

```bash
# dump every candidate peak with its two scores and ground-truth error
.venv/bin/python tools/topk_peak_dump.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --gt scenarios/dev/gt/A.txt --k 5 --nms-radius-m 2.5 --workers 8

# derive the lambda sweep and exact optimal interval from that CSV (seconds)
.venv/bin/python tools/topk_peak_dump.py --analyze-only <path>/topk_peaks.csv
```

---

## 11. Where the numbers come from

| claim | source |
| --- | --- |
| baseline 97.74 / 0.975, misses `000014` | `out/results/dev_bbs_*/summary.json` |
| `000014` peak structure, 0.53% margin | `tools/bbs_debug.py`, `tools/bbs_topk_icp.py` |
| per-peak FFT + fitness + error, all 40 | `topk_peaks.csv` (200 rows), via `tools/topk_peak_dump.py` |
| λ sweep, exact interval | `tools/topk_peak_dump.py --analyze-only` |
| 99.49 / SR@fine 1.000 | `eval/score.py` on the λ=1.37 submission |
| alias fitness noise ceiling +0.0052 | `topk_peak_dump.py` analysis §1, over the 39 peak-0-correct scenarios |
| baseline timings 3.75 / 3.11 | controlled interleaved runs, `/usr/bin/time` |

Timings in [`BASELINES.md`](BASELINES.md) were measured on different hardware
and are not comparable to any figure in this document.
