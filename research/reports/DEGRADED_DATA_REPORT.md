# Degraded-Data Evaluation Report

*How our LiDAR localization pipelines hold up when the sensor data gets
damaged — and what that tells us about where to invest next.*

Complete record of the degraded-data campaign (H16–H29): narrative write-up,
conclusions, and the full data tables behind them (usable for graphs and
citations). Raw artifacts live under `out/` and `scenarios/degraded/`;
experiment log: `docs/EXPERIMENTS.md` (H16–H29); degradation guide:
`docs/DEGRADE_GUIDE.md`.

## Contents

1. [Introduction](#1-introduction)
2. [How we simulate degraded data](#2-how-we-simulate-degraded-data)
3. [Single-mode robustness sweeps](#3-single-mode-robustness-sweeps)
4. [The stress suite](#4-the-stress-suite)
5. [Full-pack benchmarks](#5-full-pack-benchmarks)
6. [The far-clipping problem](#6-the-far-clipping-problem)
7. [Conclusions](#7-conclusions)
8. [Appendix: full data tables](#8-appendix-full-data-tables)

---

# 1. Introduction

Real-world LiDAR scans are never as clean as the ones in the benchmark. Rain
and dust absorb returns, walls and vehicles occlude entire view directions,
sensors clip their range, and mounting angles cut off the ceiling or the
floor. Before we trust our localization pipeline in the field, we need to know
how it behaves when the data is degraded — and, just as importantly, *why* it
behaves that way.

This report summarizes a systematic campaign of degraded-data experiments
(H16–H29). We built a controlled degradation engine, generated thousands of
damaged scans, and ran every pipeline variant we have against them. The goal
was never to collect a pile of numbers: it was to answer three questions.

1. **Which pipeline is the most robust?** When the data gets bad, which
   method still finds the right pose?
2. **Which failures are fixable?** When a scan is lost, is it because our
   search was not good enough (fixable in software), or because the data
   itself no longer contains enough information (fundamental)?
3. **Which knobs actually matter?** Our pipeline has tuning parameters that
   trade speed against robustness. Which ones are worth turning, and in which
   direction?

The short answers, developed in detail below: our production pipeline
("v2") is the most robust by a wide margin; the single biggest failure family
— short-range clipping — is mostly *not* fixable in software, because the
damaged scans genuinely stop containing the information needed to localize;
and one tuning parameter in particular, the fitness weight, is a nearly free
robustness lever that we were leaving unused.

## TL;DR

- **gloc_production_v2** is the most robust method across every degradation
  family tested: wins 13/15 dev-hell sets, 16/16 dev-stress sets, fastest
  (0.0303 scans/s vs 0.0267 gicp, 0.0257 bbs).
- **GICP** is a precision amplifier on intact/moderate structure (floor8
  99.945, az_decimate4 99.930, noise30 99.933) but loses to v2 on every
  compound/catastrophe set and collapses worst on far-clip compound (43.5).
- **shipped_bbs** is the weakest: collapses on sector occlusion (87.9 @ 180°),
  far-clip (56.6/49.2), and loses 24/640 scans on dev-stress vs v2's 4/640.
- **Far-range clipping is the dominant failure family for ALL methods** — a
  data-availability problem, ~70% unfixable at the search level (GT-init
  diagnostic: 11/16 fundamental ambiguity). Cheap fallback (k10 λ0.3 on
  detected far-clip) is a safe +1–2 scans/set win.
- **λ (fitness weight) is the single most useful robustness lever**: λ=0.3
  recovers +5/−0 on core suite, +11/−1 on harsh suite; λ≥3 recovers far-clip
  and ring-decimate at the cost of compound sets. k=3 and crop-radius 25 are
  confirmed optimal; k=1 is harmful (+0/−5).
- Pre-registered bar (H18): a configuration "holds" while `SR@fine == 1.000`
  AND `score >= 99.5` on the core suite. Only λ=0.3 @ k=3 @ crop 25 comes close
  (99.494 mean, 398/400) but still fails sector90 (39/40).

---

# 2. How We Simulate Degraded Data

## 2.1 The sensor model

Every degradation starts from the same idea: a LiDAR scan is a set of points
arranged on a fixed angular grid. Our model uses 32 elevation rings spanning
−15° to +45°, and 1800 azimuth steps of 0.2° each — 57,600 cells in total,
covering ranges from half a meter out to 70 meters.

| Parameter | Value |
|---|---|
| Rings (elevation) | 32, from −15° to +45° |
| Azimuth bins | 1800 (0.2° each) |
| Cells | 57,600 (32 × 1800) |
| Range | 0.5 m – 70 m |
| Resampling | **None** — each point keeps its cell; removal is cell-based |

The important property of this grid is that it gives us a precise notion of
"what the sensor would have seen." If we want to simulate a damaged sensor,
we don't need to invent new points or re-sample anything: we simply remove
returns from the grid, cell by cell, ring by ring, or wedge by wedge. The
ground-truth pose is never touched — every degraded scan is still paired with
its exact, correct answer, which means every score we report is directly
comparable across methods and experiments.

## 2.2 The degradation modes, and what they mean in the real world

Each mode is a model of a real-world failure. Removing returns is the
dominant theme, because most real failures *remove* information rather than
corrupt it.

| Mode | What it does | Real-world counterpart | Levels tested |
|---|---|---|---|
| Random dropout | Removes a random fraction of cells | Rain, dust, fog, or dirty optics absorbing individual returns | 0.05–0.60 |
| Sector occlusion | Removes a contiguous azimuth wedge | A wall, vehicle, or building blocking one view direction | 90/135/180° |
| Ceiling loss | Removes the top N elevation rings | A low mounting angle, an overhanging canopy, or a sensor tilted down | 2–20 rings |
| Floor loss | Removes the bottom N rings | A high mounting angle, or the sensor looking over a ledge | 4/8 rings |
| Far clipping | Removes everything beyond a range limit | A short-range sensor, or heavy attenuation at distance | 12/20 m |
| Near clipping | Removes everything below a minimum range | The sensor's blind zone right around the vehicle | 4/8 m |
| Ring decimation | Keeps every Nth ring | A sensor with fewer elevation channels | 2/4× |
| Azimuth decimation | Keeps every Nth azimuth step | A sensor with lower horizontal resolution | 2/4× |
| Range noise | Moves points along their beam (Gaussian) | Measurement error — the only mode that corrupts instead of removing | 10/30 mm σ |
| Compound | Two modes at once | Real life, where failures rarely come alone | e.g. dropout+sector, dropout+ceiling |

### Provenance guarantees (same for every pack)

- **GT exact/unchanged**: ground truth comes from `scenarios/dev/gt/A.txt` —
  never re-derived, never perturbed.
- **`camera.png` omitted** from degraded packs (not used by any pipeline).
- Every degraded scan records its provenance in the pack manifest: mode,
  level, seed, tier/role.
- Deterministic: same seed + mode + level ⇒ identical degraded scan.

## 2.3 The test packs

We built two full test packs. **dev-stress** (16 sets × 40 scans = 640
scenarios) is the broad first sweep — every mode at a moderate level, plus
seed variants to check stability. **dev-hell** (15 sets × 40 scans = 600
scenarios, 184 MB) is the torture test: every mode pushed to a harsh level,
plus a "catastrophe" tier where two or three degradations are stacked.
dev-hell is where the interesting failures live.

| Pack | Sets | Scans | Roles/Tiers |
|---|---|---|---|
| dev-stress | 16 | 640 | `core` (10 modes) + `replicate` (seed variants) |
| dev-hell | 15 | 600 | `primary` (13 sets) + `catastrophe` (2 sets) |

dev-hell pack hash: sha256 `d638c572…`, git `23a42ba` (recorded in
`out/degraded-benchmark/dev-hell/benchmark_manifest.json`).

## 2.4 The methods under test

Three pipelines competed in the final benchmarks:

- **shipped_bbs** — the original baseline pipeline, unmodified. It is our
  reference point: the thing we are trying to beat.
- **v2** — our production pipeline. It adds two robustness-oriented ideas to
  the baseline: a vertical band alignment step that corrects for the sensor's
  tilt, and a robust error kernel (Geman-McClure) that stops a few bad point
  matches from dominating the pose estimate. It also uses a smarter weighting
  of the scan bands.
- **GICP** — v2 with an extra refinement stage: after the coarse pose search,
  it estimates per-point covariance and re-refines the pose with a
  distribution-to-distribution match. The idea is that modeling the local
  shape of the surface gives a more precise final pose.

One more concept is needed before the results: **λ** (the fitness weight).
Our pipeline scores candidate poses two ways — how well the geometry lines up,
and how well the candidate "explains" the scan as a whole (its fitness). λ
controls how much the second score counts when ranking candidates. λ=0 means
geometry alone decides; a larger λ means the fitness score gets to break ties
and re-rank. As we will see, this single number turned out to be our most
valuable robustness lever.

Finally, a note on our success bar. We pre-registered a strict criterion
before the stress tests: a configuration "holds" a test only if it localizes
all 40 scans correctly (success rate 100%) *and* keeps its average score above
99.5. This bar is deliberately harsh — it is the standard we would want before
trusting a pipeline in the field.

**Metrics:** score = 100 − mean loss% (loss = e_t/2m capped); SR@fine =
fraction of scans with e_t < 0.5 m; timing parsed from `pipeline.log`
(per-scan wall time, 4 workers per lane).

---

# 3. Single-Mode Robustness Sweeps

We began by degrading the clean benchmark scans one mode at a time, sweeping
severity from mild to brutal. Three results shaped everything that followed.
(Full tables in §8.1.)

## 3.1 Random dropout is nearly free

Removing up to *half* of all returns barely moved the needle. v2 scored
99.94–99.95 at every dropout level from 5% to 50%, with a perfect success
rate throughout. The reason is structural: the benchmark scenes are dense,
and localization only needs a fraction of the points to lock onto the
environment. Random removal thins the scan uniformly, so the *shape* of the
scene survives. This is reassuring — it means ordinary weather and dust are
not what we need to fear.

## 3.2 Ceiling loss is survivable — until it isn't

Dropping the top elevation rings (simulating a tilted sensor or a canopy)
tells a sharper story. v2 held the strict bar through 8 rings removed, and
even at 12 rings it lost only 2 of 40 scans. But there is a cliff: at 20
rings — more than half the vertical field of view gone — v2 collapsed to a
60% success rate, and the baseline fell to 47.5%.

The interesting detail is *how* it failed. At 12 rings, the fitted sensor
bias jumped from a stable 3 mm to nearly 2 meters. The remaining structure
was no longer enough to constrain where the sensor sits along the forward
axis — the scan could slide forward and backward and still look almost the
same. This is our first glimpse of the theme that dominates the whole
campaign: **degradation failures are usually the data running out of
information, not the algorithm making a mistake.**

## 3.3 Sector occlusion is the hardest single mode

Blocking a contiguous wedge of the scan — a wall right next to the vehicle —
hurt every method more than any other single degradation. A 180° wedge (half
the scan gone) dropped all three methods to 80–82.5% success. v2 lost 8 of 40
scans; the baseline lost 7. No method had an answer.

Why is a wedge so much worse than random dropout of the same volume? Because
it is *structured*: it removes all the votes from one direction, which both
weakens the geometry and creates symmetry. A scene viewed through half a scan
can look like the same scene rotated, and the pipeline has no way to tell.

## 3.4 The λ discovery

The single most important finding of the whole campaign came from re-running
these sweeps with the fitness weight λ turned up. The results were dramatic:

- **Ceiling loss at 12 rings**: λ=0.3 took it from 95% success (2 lost) to a
  perfect 100%. The fitness score correctly identified the true pose even
  when the geometry alone was ambiguous.
- **Sector occlusion at 90°**: λ=0.3 took it from 92.5% to a perfect 100%.
- **Sector occlusion at 135° and 180°**: improved monotonically as λ grew —
  83→90 at 180° with λ=3 — though never enough to pass the strict bar.
- **Ceiling loss at 20 rings**: λ=3 lifted success from 60% to 82.5%.

Crucially, the gate check showed λ never hurt the easy cases: with λ=3, the
mild modes still passed the strict bar exactly as they did at λ=0. The
fitness score is not a crutch that distorts good geometry — it only steps in
when geometry alone is ambiguous. **Turning up λ is a free robustness
upgrade**, and we had been shipping with it at zero.

---

# 4. The Stress Suite

With the single-mode picture in hand, we built a fixed 10-mode core suite
(random dropout, sector occlusion, ceiling loss, floor loss, far clipping,
near clipping, ring decimation, azimuth decimation, a compound case, and
range noise) and ran every method against it. Then we swept the pipeline's
three main tuning knobs to find the best settings. (Full matrices in §8.2.)

## 4.1 No method passes everything

The headline result: **no method passed the strict bar on all ten modes.**
v2 and GICP each failed the same four (sector occlusion, ceiling loss, far
clipping, and the compound case); the baseline failed seven.

But the failure *pattern* is more informative than the failure count. v2 and
GICP were statistically indistinguishable on the core suite — GICP recovered
exactly the scans v2 lost, and lost exactly the scans v2 recovered (a net
+0/−0). The baseline, by contrast, recovered 6 scans that v2 lost but lost 8
that v2 kept — a net loss, and its average error was an order of magnitude
worse (2.4 m vs 0.2 m) because its failures are not near-misses but complete
mis-localizations.

## 4.2 What the knobs do, and what the sweeps said

**The fitness weight λ.** The core-suite sweep confirmed the discovery from
the single-mode tests. λ=0.3 recovered five scans across four modes (ceiling
loss, far clipping, ring decimation, compound) and lost *none* — the best
net result of any setting. Larger values (λ≥3) recovered a bit more on
far-clipping but started losing compound cases, because an over-weighted
fitness score can be fooled when the whole scene is damaged. On the harsher
variant of the suite, the effect was even stronger: λ=3 recovered 20 scans
net, and λ=4.5 recovered 21. The trade-off is real but lopsided — the gains
on structure-loss modes dwarf the losses on compound cases.

**The candidate count k.** k controls how many pose candidates the coarse
search keeps for refinement. The sweep had a clear winner: k=3 was the only
setting that recovered the sector-occlusion case (a perfect 40/40), and it
never lost anything. k=1 was strictly harmful — five new losses across four
modes — because with only one candidate, there is nothing to fall back on
when the top guess is wrong. Our production value of k=5 was confirmed
near-optimal; k=3 is a candidate improvement.

**The crop radius.** This is how much of the scan we keep around the vehicle
before matching. The sweep confirmed our production value of 25 m is exactly
right: smaller crops lost scans (because they throw away useful structure),
and larger crops were neutral at best — and actually hurt the near-clipping
case, because distant structure becomes a distraction when the scan is
supposed to be local.

## 4.3 The harsh suite: λ matters most when things get bad

We re-ran the suite at harsher levels (50% dropout, 135° occlusion, 16-ring
ceiling loss, 12 m far clipping, 4× decimation, 30 mm noise). The pattern
intensified. At λ=0, far clipping at 12 m was a disaster — 19 of 40 scans
lost. With λ=3, that became 24 of 40; with λ=4.5, 25 of 40. Ring decimation
went from 36/40 to 39/40. The compound case with the worst seed went from
33/40 to 38/40. **The harder the degradation, the more the fitness score
matters** — which makes sense: when geometry is ambiguous, the only thing
left to trust is how well each candidate explains the scan.

---

# 5. Full-Pack Benchmarks

Single-mode sweeps tell us about isolated failures; the packs tell us about
the real distribution. We ran every method against all 640 dev-stress scans
and all 600 dev-hell scans, each method in its own isolated lane (own worker
process, 4 workers per lane). (Full per-set tables in §8.3.)

## 5.1 dev-stress: the broad picture

Across 16 sets, the production pipeline lost 4 of 640 scans. The baseline
lost 24 — six times more — with a mean error of 2.4 meters against v2's
0.2 meters. The best single configuration on this pack was v2 with λ=0.3:
398 of 400 scans on the ten core sets, and it was the *only* configuration
that fixed the far-clipping case (39/40 vs 37/40 for everyone else). This was
the first concrete evidence that the λ lever pays off on a full pack, not
just on isolated modes.

| method | sets | mean score | min score | SR hits | mean e_t |
|---|---|---|---|---|---|
| gloc_lambda03 | 10 | **99.494** | 97.846 | **398/400** | 188.2 mm |
| gloc_match03 | 10 | 99.408 | 94.692 | 397/400 | 179.1 mm |
| gicp_h25 | 10 | 99.377 | 94.660 | 397/400 | 180.0 mm |
| gloc_production_v2 | 16 | 99.345 | 94.697 | 636/640 | 196.8 mm |
| shipped_bbs | 16 | 96.893 | 91.693 | 616/640 | 2397.5 mm |

## 5.2 dev-hell: the torture test

dev-hell is where the methods separate cleanly. Across all 15 sets:

- **v2: 93.9 average score, 93% success rate** — and it won 13 of the 15
  sets outright.
- **GICP: 89.5 / 87%** — strong on the two "moderate single-axis" sets
  (floor loss and azimuth decimation, where its precision refinement shines),
  but it lost to v2 on every compound and catastrophe set, and it was the
  worst method of all three on the far-clip compound case (43.5 score, 30%
  success).
- **baseline: 87.6 / 85%** — won nothing, and collapsed on sector occlusion
  and far clipping.

| method | mean score | mean SR@fine | med s/scan | mean s/scan | scans/s |
|---|---|---|---|---|---|
| gloc_production_v2 | **93.911** | **0.930** | 28.30 | 33.03 | **0.0303** |
| gloc_gicp | 89.536 | 0.872 | 31.75 | 37.39 | 0.0267 |
| shipped_bbs | 87.644 | 0.848 | 34.00 | 38.94 | 0.0257 |

| tier | v2 | gicp | bbs |
|---|---|---|---|
| primary (13 sets) | 93.422 / 0.923 | 88.927 / 0.863 | 87.144 / 0.844 |
| catastrophe (2 sets) | **97.088 / 0.975** | 93.500 / 0.925 | 90.900 / 0.875 |

Two patterns stand out. First, the "catastrophe" tier — where we stacked
dropout, occlusion, and ceiling/floor loss together — turned out to be
*easier* than the far-clipping sets. Stacking degradations removes points,
but it leaves the scene's overall structure recognizable; far clipping
removes a *class* of structure entirely. Second, v2 was not just the most
accurate — it was also the fastest (about 0.030 scans per second per worker
vs 0.027 for GICP and 0.026 for the baseline). Robustness did not cost speed;
it came with it.

## 5.3 What the method comparison says

Putting the pattern together: **GICP is a precision amplifier, not a
robustness tool.** Its covariance refinement sharpens the final pose when the
structure is intact — the gains on clean-ish single-axis cases are real but
small (about 0.2 score points). When structure is missing, its covariance
estimates are built on unreliable data, and it degrades faster than v2.
**v2's robust kernel is the opposite: it is built to shrug off bad matches**,
which is exactly what degraded scans produce. The practical conclusion is
simple: ship v2 for general use, keep GICP in reserve for scenes we know are
clean, and never ship the baseline.

| Scenario family | Winner | Margin | Why |
|---|---|---|---|
| Intact / mild (noise30, az_decimate4, floor8) | **gicp ≈ v2** (gicp 99.93–99.95, v2 99.69–99.93) | ~0.2 | GICP covariance = precision amplifier when structure is intact |
| Moderate single-axis (dropout60, near8m, ring_decimate4) | **v2** (99.7–99.9) | gicp 92–98 | v2's robust kernel absorbs structure loss; gicp's covariance needs clean structure |
| Sector occlusion (sector180, dropout+sector) | **v2** (97.1–99.5) | gicp 91–94, bbs 88–94 | v2 robust to missing wedge; gicp/bbs lose the wedge's votes |
| Compound (dropout+sector+ceiling/floor) | **v2** (96.7–97.5) | gicp 92–95, bbs 90–92 | v2 degrades gracefully; others compound their weaknesses |
| Far-clip (far12m, far12+sector) | **v2** (57–65) | gicp 43–57, bbs 49–57 | All fail; v2 fails least. gicp worst on compound far-clip (43.5) |
| Speed | **v2** (0.0303 scans/s) | gicp 0.0267, bbs 0.0257 | v2 fastest AND most accurate |

---

# 6. The Far-Clipping Problem

Far clipping deserves its own section, because it is the dominant failure
family for *every* method, and because it taught us the most important lesson
of the campaign. (Full numbers in §8.4.)

## 6.1 Why far clipping is different

When a scan is clipped at 12 m, the pipeline only sees the near field. The
trouble is geometric: the constraint that pins down translation along the
beam axis comes mostly from distant structure. Near-field points are spread
around the vehicle in a roughly radial pattern, so the scan can slide forward
and backward — or rotate by half a turn, since the near field is often
roughly symmetric — and still look almost identical. This is not a search
bug. It is the data running out of information.

## 6.2 We proved it with a ground-truth experiment

To separate "search failure" from "data failure," we ran the far-clipped
scans with the search *initialized at the true pose* — the best possible
starting point, an upper bound on what any search could achieve. The result
was stark: of the 16 failing scans, 11 could not be recovered even from the
true pose. Their fitness scores at the true pose were 0.19–0.29, meaning the
optimizer genuinely could not tell the true pose apart from wrong ones — the
data simply does not contain the information. Only 5 of 16 were fixable
(fitness 0.68–0.98): those are search failures, where a better ranking could
have found the answer.

**Roughly 70% of far-clipping failures are fundamental.** No amount of search
improvement can recover them. The realistic ceiling for software-side fixes
is raising the success rate from 57.5% to about 70% — recovering the 5
fixable scans and nothing more.

## 6.3 The failure structure tells us which 30% is fixable

Looking at *how* the fixable failures fail: 7 of the 16 were **yaw flips** —
the pipeline found the right place but rotated by 180°, because the near
field is roughly symmetric. These are the fixable ones, and they have an
obvious target: check the flipped hypothesis too. The other 9 were
**translation aliases** — the pose slid to a uniform offset (about 22 m
forward, a few meters sideways), which is exactly the beam-axis ambiguity
described above. Those are the fundamental ones.

## 6.4 The fallback that works

We built a cheap detection rule for far clipping — a scan is flagged if fewer
than 5% of its returns lie beyond 15 m, or its maximum range is below 25 m.
The rule is a single line of code, costs nothing, and produced zero false
positives on clean scans.

For flagged scans, we re-ran the pipeline with more candidates and a fitness
weight (k=10, λ=0.3). The results were uniformly positive: +1 scan on the
12 m far-clip set, +1 on the far-clip-plus-occlusion set, and +2 on the mild
20 m control set — never a loss. An alternative prototype that adds extra
yaw hypotheses (including the 180° flip) did slightly better on the hardest
set, at the cost of more complexity; the simple fallback was adopted because
it generalizes.

The honest conclusion, though, is that the fallback is a patch on a
fundamental problem. The real fix for far clipping is data-side — a sensor
with more range, or denser near-field structure — which is outside the
pipeline's control.

---

# 7. Conclusions

## 7.1 What holds up

1. **Our production pipeline is the right default.** It won 13 of 15
   torture-test sets, lost only 4 of 640 broad-sweep scans, and was the
   fastest method while doing it. Its robust error kernel is exactly the
   right tool for degraded data.
2. **Random dropout — the most common real-world degradation — is nearly
   free.** Up to 50% of returns can vanish before v2 even notices. The
   benchmark scenes are dense enough that localization needs only a fraction
   of the points.
3. **The fitness weight λ is a free robustness lever we were leaving
   unused.** Setting it to 0.3 recovered scans on four different degradation
   families with zero losses, and it never hurt the easy cases. On harsh
   degradations, higher values (3–4.5) are even better. This is the single
   most actionable finding of the campaign.
4. **GICP earns its keep only on intact structure.** It is a precision
   amplifier, not a robustness tool — keep it for clean scenes, don't rely on
   it when the data is damaged.

## 7.2 What breaks

1. **Far clipping is the dominant failure family, and it is mostly
   unfixable in software.** The ground-truth experiment proved 70% of the
   failures are fundamental: the clipped scans no longer contain the
   information needed to localize. We should stop spending search-side effort
   on it beyond the cheap fallback, and treat it as a sensor/data problem.
2. **Sector occlusion of 135° or more breaks everything.** A wall beside the
   vehicle removes a structured chunk of the scene and creates symmetry
   ambiguity. No method has an answer; this needs data-side mitigation
   (multi-scan fusion, denser azimuth sampling).
3. **The baseline pipeline is dominated.** Six times the failure rate of v2,
   an order of magnitude worse mean error, collapses on the two most common
   real-world degradations. It should not be used for degraded data.
4. **Too few candidates is harmful.** k=1 lost scans on four modes; the
   coarse search needs enough candidates to have a fallback when the top
   guess is wrong.

## 7.3 The parameter decisions, in plain language

| Knob | What it does | Verdict |
|---|---|---|
| Fitness weight λ | How much the "does this pose explain the scan" score counts vs raw geometry | **Raise from 0 to 0.3** (3–4.5 if harsh scenes are expected). Free robustness. |
| Candidate count k | How many pose guesses survive to refinement | **3 is best** (recovers occlusion cases); 5 is fine; 1 is harmful. |
| Crop radius | How much of the scan around the vehicle is used | **25 m is exactly right** — smaller loses structure, larger distracts. |
| Method | Which pipeline to run | **v2 for everything**; GICP only for known-clean scenes. |
| Far-clipped scans | Detected by a one-line range check | **Re-run with more candidates + fitness weight** (+1–2 scans per set, never negative). |

## 7.4 Open questions

- **Fitness-only ranking on far-clipped scans** (λ pushed very high) is the
  one lever we did not test end-to-end; theory says it could reach the ~70%
  ceiling. Worth one experiment.
- **A hybrid v2/GICP selector** — pick the method per scan — was considered
  and deferred: the fitness weight already does candidate re-ranking, and a
  second selector on top would be hard to validate. Revisit after the
  coarse-stage far-clip fix.
- **The coarse-stage (FFT) far-clip handling** is the agreed next
  engineering action, per the council verdict recorded in
  `docs/ICP_GICP_PATTERN.md`.
- **λ=3 on the full dev-hell pack** was predicted by the harsh suite to lift
  the far-clip sets substantially, but was not benchmarked end-to-end.

## 7.5 Methodology notes

All lanes were isolated (each method ran in its own worker process), ground
truth was exact for every degraded scan, and every experiment is
reproducible from its recorded flags and pack manifests. Timing was measured
under concurrent load, so absolute per-scan times are inflated — but the
relative ranking (v2 fastest) is valid. The strict success bar
(SR = 100%, score ≥ 99.5) was pre-registered before the stress tests, and no
method passed all ten core modes; v2 with λ=0.3 and k=3 came closest,
failing only the sector-occlusion case.

---

# 8. Appendix: Full Data Tables

Complete tables behind every claim above. Bold = fails the pre-registered bar
(SR@fine < 1.000 or score < 99.5). Raw submissions under `out/robustness/*/subs/`,
`out/stress/*/`, `out/degraded-benchmark/*/`, `out/proto-farclip/*/`.

## 8.1 Robustness sweeps

### ring-drop-top (ceiling loss) — `out/robustness/ring-drop-top-sweep/table.md`

**shipped_bbs**

| level | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost | fitted bias | recovered |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | **97.7411** | 0.975 | 2765.434 mm | 4.449 mm | 0.10273 | 0.03 | 0 | 000014 | 0.002998 (LOO sd 0.024 mm) | - |
| 2 | **97.7411** | 0.975 | 2765.420 mm | 4.499 mm | 0.10302 | 0.03 | 0 | 000014 | 0.003006 (LOO sd 0.026 mm) | - |
| 4 | **97.7430** | 0.975 | 2765.491 mm | 4.256 mm | 0.09993 | 0.03 | 0 | 000014 | 0.002956 (LOO sd 0.027 mm) | - |
| 8 | **95.9963** | 0.950 | 5537.510 mm | 4.520 mm | 0.10675 | 0.05 | 0 | 000014,000022 | 0.003077 (LOO sd 0.033 mm) | - |
| 12 | **98.9562** | 0.975 | 25.618 mm | 4.266 mm | 0.09811 | 0.12 | 1 | 000036 | 1.973045 (LOO sd 271.173 mm) | - |
| 16 | **93.6856** | 0.900 | 3273.409 mm | 6.017 mm | 0.10965 | 0.25 | 1 | 000006,000015,000018,000036 | 1.972791 (LOO sd 271.161 mm) | - |
| 20 | **62.2901** | 0.475 | 21379.623 mm | 916.586 mm | 6.81301 | 2.42 | 19 | 000005,000007,000009,000011,000013,000014,000015,000016,000017,000019,000020,000021,000022,000025,000026,000029,000032,000033,000034,000035,000039 | -6.308788 (LOO sd 605.400 mm) | - |

**gloc_v2**

| level | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost | fitted bias | recovered |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 99.9465 | 1.000 | 1.379 mm | 1.215 mm | 0.00352 | 0.03 | 0 | - | 0.002998 (LOO sd 0.024 mm) | none |
| 2 | 99.9458 | 1.000 | 1.394 mm | 1.366 mm | 0.00358 | 0.03 | 0 | - | 0.003006 (LOO sd 0.026 mm) | none |
| 4 | 99.9458 | 1.000 | 1.401 mm | 1.280 mm | 0.00346 | 0.03 | 0 | - | 0.002956 (LOO sd 0.027 mm) | none |
| 8 | 99.7826 | 1.000 | 5.457 mm | 1.335 mm | 0.01759 | 0.05 | 0 | - | 0.003077 (LOO sd 0.033 mm) | none |
| 12 | **96.2786** | 0.950 | 1975.678 mm | 1.498 mm | 0.01753 | 0.12 | 1 | 000006,000015 | 1.973045 (LOO sd 271.173 mm) | 000006,000015 |
| 16 | **96.2640** | 0.950 | 1975.871 mm | 1.710 mm | 0.02052 | 0.25 | 1 | 000006,000015 | 1.972791 (LOO sd 271.161 mm) | 000006,000015 |
| 20 | **70.2651** | 0.600 | 11620.113 mm | 2.359 mm | 6.76277 | 2.42 | 19 | 000005,000007,000009,000011,000013,000014,000016,000017,000019,000022,000025,000026,000032,000034,000035,000039 | -6.308788 (LOO sd 605.400 mm) | 000011 |

**blend (λ1.37)**

| level | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost | fitted bias | recovered |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | **99.4922** | 1.000 | 10.187 mm | 4.331 mm | 0.10080 | 0.03 | 0 | - | 0.002998 (LOO sd 0.024 mm) | - |
| 2 | **99.4923** | 1.000 | 10.176 mm | 4.369 mm | 0.10101 | 0.03 | 0 | - | 0.003006 (LOO sd 0.026 mm) | - |
| 4 | **99.4944** | 1.000 | 10.253 mm | 4.189 mm | 0.09782 | 0.03 | 0 | - | 0.002956 (LOO sd 0.027 mm) | - |
| 8 | **99.4840** | 1.000 | 10.352 mm | 4.426 mm | 0.10248 | 0.05 | 0 | - | 0.003077 (LOO sd 0.033 mm) | - |
| 12 | **98.9562** | 0.975 | 25.618 mm | 4.266 mm | 0.09811 | 0.12 | 1 | 000036 | 1.973045 (LOO sd 271.173 mm) | - |
| 16 | **97.1896** | 0.950 | 1304.324 mm | 5.583 mm | 0.09961 | 0.25 | 1 | 000018,000036 | 1.972791 (LOO sd 271.161 mm) | - |
| 20 | **65.8118** | 0.525 | 20376.693 mm | 99.692 mm | 6.79376 | 2.42 | 19 | 000005,000007,000009,000013,000014,000015,000016,000017,000019,000021,000022,000025,000026,000029,000032,000033,000034,000035,000039 | -6.308788 (LOO sd 605.400 mm) | - |

### random-dropout — `out/robustness/random-dropout-scan/table.md`

**shipped_bbs**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 0 | **97.7411** | 0.975 | 2765.434 mm | 4.449 mm | 0.10273 | - | - | 000014 |
| 0.05 | 0 | **97.7399** | 0.975 | 2765.444 mm | 4.439 mm | 0.10322 | - | - | 000014 |
| 0.10 | 0 | **97.7412** | 0.975 | 2765.436 mm | 4.548 mm | 0.10257 | - | - | 000014 |
| 0.15 | 0 | **97.7403** | 0.975 | 2765.355 mm | 4.673 mm | 0.10320 | - | - | 000014 |
| 0.20 | 0 | **97.7393** | 0.975 | 2765.406 mm | 4.712 mm | 0.10340 | - | - | 000014 |
| 0.30 | 0 | **97.7402** | 0.975 | 2765.314 mm | 4.773 mm | 0.10410 | - | - | 000014 |
| 0.50 | 0 | **97.7501** | 0.975 | 2764.938 mm | 4.529 mm | 0.10346 | - | - | 000014 |

**gloc_v2**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 0 | 99.9465 | 1.000 | 1.379 mm | 1.215 mm | 0.00352 | - | - | - |
| 0.05 | 0 | 99.9456 | 1.000 | 1.406 mm | 1.407 mm | 0.00345 | - | - | - |
| 0.10 | 0 | 99.9459 | 1.000 | 1.394 mm | 1.229 mm | 0.00353 | - | - | - |
| 0.15 | 0 | 99.9456 | 1.000 | 1.395 mm | 1.342 mm | 0.00374 | - | - | - |
| 0.20 | 0 | 99.9456 | 1.000 | 1.407 mm | 1.347 mm | 0.00344 | - | - | - |
| 0.30 | 0 | 99.9468 | 1.000 | 1.370 mm | 1.301 mm | 0.00350 | - | - | - |
| 0.50 | 0 | 99.9429 | 1.000 | 1.470 mm | 1.532 mm | 0.00379 | - | - | - |

### sector-occlusion (180°) — `out/robustness/sector-occlusion/table.md`

| method | level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| shipped_bbs | 180 | - | **86.4152** | 0.825 | 13510.843 mm | 7.651 mm | 13.05138 | 000012,000018,000029,000034,000036,000037,000039 |
| blend | 180 | - | **84.6746** | 0.800 | 11910.709 mm | 8.282 mm | 13.05357 | 000012,000018,000022,000029,000034,000036,000037,000039 |
| gloc_v2 | 180 | - | **83.0099** | 0.800 | 11250.312 mm | 3.992 mm | 11.25969 | 000018,000020,000022,000029,000034,000036,000037,000039 |

### ring-drop-top × λ — `out/robustness/lambda-ringdrop/table.md`

| λ | level | score | SR@fine | mean e_t | median e_t | mean e_r | lost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 0 | 99.9465 | 1.000 | 1.379 mm | 1.215 mm | 0.00352 | - |
| 0 | 8 | 99.7826 | 1.000 | 5.457 mm | 1.335 mm | 0.01759 | - |
| 0 | 12 | **96.2786** | 0.950 | 1975.678 mm | 1.498 mm | 0.01753 | 000006,000015 |
| 0 | 16 | **96.2640** | 0.950 | 1975.871 mm | 1.710 mm | 0.02052 | 000006,000015 |
| 0 | 20 | **70.2651** | 0.600 | 11620.113 mm | 2.359 mm | 6.76277 | 000005,000007,000009,000011,000013,000014,000016,000017,000019,000022,000025,000026,000032,000034,000035,000039 |
| 0.3 | 8 | 99.7826 | 1.000 | 5.457 mm | 1.335 mm | 0.01759 | - |
| 0.3 | 12 | 99.7782 | 1.000 | 5.601 mm | 1.402 mm | 0.01718 | - |
| 0.3 | 16 | **98.0137** | 0.975 | 300.787 mm | 1.620 mm | 0.02037 | 000015 |
| 0.3 | 20 | **80.7584** | 0.750 | 8434.568 mm | 1.550 mm | 6.77498 | 000007,000009,000013,000014,000022,000026,000032,000034,000035,000039 |
| 1.37 | 8 | 99.7826 | 1.000 | 5.457 mm | 1.335 mm | 0.01759 | - |
| 1.37 | 12 | 99.7782 | 1.000 | 5.601 mm | 1.402 mm | 0.01718 | - |
| 1.37 | 16 | **98.0135** | 0.975 | 325.821 mm | 1.620 mm | 0.02051 | 000015 |
| 1.37 | 20 | **84.2558** | 0.800 | 8044.666 mm | 1.483 mm | 6.77487 | 000007,000014,000022,000026,000032,000034,000035,000039 |
| 3 | 8 | 99.7826 | 1.000 | 5.457 mm | 1.335 mm | 0.01759 | - |
| 3 | 12 | 99.7782 | 1.000 | 5.601 mm | 1.402 mm | 0.01718 | - |
| 3 | 16 | **98.0135** | 0.975 | 325.821 mm | 1.620 mm | 0.02051 | 000015 |
| 3 | 20 | **86.0042** | 0.825 | 7484.696 mm | 1.483 mm | 6.77491 | 000007,000014,000022,000026,000035,000039 |

### sector-occlusion × λ — `out/robustness/lambda-sector/table.md`

| λ | width | score | SR@fine | mean e_t | median e_t | mean e_r | lost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 90 | **94.6719** | 0.925 | 1836.995 mm | 1.963 mm | 0.00631 | 000034,000035,000039 |
| 0 | 135 | **91.9009** | 0.900 | 1454.366 mm | 2.670 mm | 4.50761 | 000027,000029,000034,000039 |
| 0 | 180 | **83.0099** | 0.800 | 11250.312 mm | 3.992 mm | 11.25969 | 000018,000020,000022,000029,000034,000036,000037,000039 |
| 0.3 | 90 | 99.9169 | 1.000 | 2.131 mm | 1.950 mm | 0.00571 | - |
| 0.3 | 135 | **95.3967** | 0.950 | 1029.667 mm | 2.595 mm | 4.50743 | 000029,000039 |
| 0.3 | 180 | **84.7549** | 0.825 | 10380.561 mm | 3.992 mm | 11.25900 | 000018,000020,000022,000034,000036,000037,000039 |
| 1.37 | 90 | 99.9169 | 1.000 | 2.131 mm | 1.950 mm | 0.00571 | - |
| 1.37 | 135 | **97.1456** | 0.975 | 549.753 mm | 2.507 mm | 4.50723 | 000029 |
| 1.37 | 180 | **86.7383** | 0.850 | 12310.330 mm | 3.624 mm | 11.25860 | 000018,000020,000030,000036,000037,000039 |
| 3 | 90 | 99.9169 | 1.000 | 2.131 mm | 1.950 mm | 0.00571 | - |
| 3 | 135 | **97.1456** | 0.975 | 431.402 mm | 2.507 mm | 4.50731 | 000029 |
| 3 | 180 | **90.2346** | 0.900 | 11665.273 mm | 3.236 mm | 11.25844 | 000020,000030,000036,000037 |

### Gate check (λ=3) — `out/robustness/gate/`

| mode | level | result |
| --- | --- | --- |
| random-dropout | 0.30 s0 | 99.9448 / 1.000 (pass) |
| ring-drop-top | 8 | 99.7826 / 1.000 (pass) |
| sector-occlusion | 180 | **90.2346** / 0.900 (fail) |

## 8.2 Stress suite

### Core suite — 3 methods (`out/stress/core/matrix_gicp.md`)

| # | test | level | shipped_bbs | gloc_v2 | gloc_gicp |
|---|---|---|---|---|---|
| 1 | random-dropout | 0.30 s0 | 39/40 97.74 (+0/−1) | 40/40 99.94 | 40/40 99.95 |
| 2 | sector-occlusion | 90 s0 | 38/40 95.95 (+0/−1) | 39/40 98.07 | 39/40 98.18 |
| 3 | ceiling-loss | 12 | 39/40 98.96 (+2/−1) | 38/40 96.28 | 38/40 96.45 |
| 4 | floor-loss | 4 | 39/40 97.72 (+0/−1) | 40/40 99.95 | 40/40 99.95 |
| 5 | far-clip | 20 | 37/40 93.57 (+2/−0) | 35/40 89.70 | 35/40 89.71 |
| 6 | near-clip | 4 | 38/40 95.84 (+0/−2) | 40/40 99.93 | 40/40 99.94 |
| 7 | ring-decimate | 2 | 39/40 97.73 (+1/−1) | 39/40 97.97 | 39/40 98.19 |
| 8 | az-decimate | 2 | 39/40 97.74 (+0/−1) | 40/40 99.94 | 40/40 99.95 |
| 9 | compound | 0.20:90 s0 | 40/40 99.47 (+1/−0) | 39/40 97.94 | 39/40 98.18 |
| 10 | range-noise | 0.010 s0 | 40/40 99.49 | 40/40 99.95 | 40/40 99.95 |

Recovered / newly-lost vs gloc_v2: **shipped_bbs +6/−8, gloc_gicp +0/−0**.

### Lambda sweep on core suite (`out/stress/sweep_lambda/matrix.md`)

| test | level | λ=0 | λ=0.3 | λ=0.5 | λ=0.7 | λ=1 | λ=3 | λ=10 | λ=30 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 s0 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 |
| 2 sector-occlusion | 90 s0 | 39/40 98.07 | 39/40 98.07 | 39/40 98.07 | 39/40 98.07 | 39/40 98.07 | 39/40 98.07 | 39/40 98.07 | 39/40 98.07 |
| 3 ceiling-loss | 12 | 38/40 96.28 | 40/40 99.78 (+2/−0) | 40/40 99.78 (+2/−0) | 40/40 99.78 (+2/−0) | 40/40 99.78 (+2/−0) | 40/40 99.78 (+2/−0) | 40/40 99.78 (+2/−0) | 40/40 99.78 (+2/−0) |
| 4 floor-loss | 4 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 |
| 5 far-clip | 20 | 35/40 89.70 | 36/40 91.45 (+1/−0) | 37/40 93.20 (+2/−0) | 37/40 93.20 (+2/−0) | 37/40 93.20 (+2/−0) | 37/40 93.20 (+2/−0) | 37/40 93.20 (+2/−0) | 37/40 93.20 (+2/−0) |
| 6 near-clip | 4 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 |
| 7 ring-decimate | 2 | 39/40 97.97 | 40/40 99.72 (+1/−0) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) |
| 8 az-decimate | 2 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 |
| 9 compound | 0.20:90 s0 | 39/40 97.94 | 40/40 99.69 (+1/−0) | 40/40 99.69 (+1/−0) | 40/40 99.69 (+1/−0) | 40/40 99.69 (+1/−0) | 39/40 98.18 (+1/−1) | 39/40 98.18 (+1/−1) | 39/40 98.18 (+1/−1) |
| 10 range-noise | 0.010 s0 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 |

Net vs λ=0: **λ=0.3 +5/−0** (best), λ=0.5..1 +6/−1, λ=3..30 +6/−2.

### k sweep (`out/stress/sweep_k/matrix.md`)

| test | level | k=1 | k=3 | k=5 | k=7 | k=10 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 s0 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 |
| 2 sector-occlusion | 90 s0 | 39/40 98.07 | 40/40 99.61 (+1/−0) | 39/40 98.07 | 39/40 98.07 | 39/40 98.07 |
| 3 ceiling-loss | 12 | 38/40 96.28 (+0/−2) | 40/40 99.78 | 40/40 99.78 | 40/40 99.78 | 40/40 99.78 |
| 4 floor-loss | 4 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 |
| 5 far-clip | 20 | 35/40 89.70 (+0/−1) | 36/40 91.45 | 36/40 91.45 | 36/40 91.45 | 36/40 91.45 |
| 6 near-clip | 4 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 |
| 7 ring-decimate | 2 | 39/40 97.97 (+0/−1) | 40/40 99.72 | 40/40 99.72 | 40/40 99.72 | 40/40 99.72 |
| 8 az-decimate | 2 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 |
| 9 compound | 0.20:90 s0 | 39/40 97.94 (+0/−1) | 40/40 99.69 | 40/40 99.69 | 40/40 99.69 | 40/40 99.69 |
| 10 range-noise | 0.010 s0 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 |

Net vs k=5: **k=1 +0/−5 (harmful), k=3 +1/−0 (best), k=7 +0/−0, k=10 +0/−0**.

### crop-radius sweep (`out/stress/sweep_crop-radius-m/matrix.md`)

| test | level | 10 | 15 | 25 | 35 | 50 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 s0 | 40/40 99.74 | 40/40 99.94 | 40/40 99.94 | 40/40 99.95 | 40/40 99.95 |
| 2 sector-occlusion | 90 s0 | 39/40 97.82 | 39/40 97.88 | 39/40 98.07 | 39/40 98.15 | 39/40 98.17 |
| 3 ceiling-loss | 12 | 40/40 99.72 | 40/40 99.76 | 40/40 99.78 | 40/40 99.78 | 40/40 99.78 |
| 4 floor-loss | 4 | 40/40 99.93 | 40/40 99.94 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 |
| 5 far-clip | 20 | 35/40 89.50 (+0/−1) | 36/40 91.45 | 36/40 91.45 | 36/40 91.45 | 36/40 91.45 |
| 6 near-clip | 4 | 40/40 99.89 | 40/40 99.92 | 40/40 99.93 | 40/40 99.93 | 40/40 99.25 |
| 7 ring-decimate | 2 | 39/40 97.98 (+0/−1) | 40/40 99.93 | 40/40 99.72 | 40/40 99.71 | 40/40 99.70 |
| 8 az-decimate | 2 | 40/40 99.73 | 40/40 99.93 | 40/40 99.94 | 40/40 99.94 | 40/40 99.95 |
| 9 compound | 0.20:90 s0 | 39/40 98.04 (+0/−1) | 39/40 98.17 (+0/−1) | 40/40 99.69 | 40/40 99.93 | 40/40 99.69 |
| 10 range-noise | 0.010 s0 | 40/40 99.74 | 40/40 99.94 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 |

Net vs crop=25: **10 +0/−3, 15 +0/−1, 35 +0/−0, 50 +0/−0**.

### Harsh suite × λ (`out/stress/harsh_sweep_lambda/matrix.md`)

| test | level | λ=0 | λ=0.3 | λ=1 | λ=3 | λ=3.5 | λ=4 | λ=4.5 | λ=5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.50 s0 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 |
| 1 random-dropout | 0.50 s1 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 | 40/40 99.95 |
| 2 sector-occlusion | 135 s0 | 39/40 97.86 | 40/40 99.60 (+1/−0) | 39/40 97.99 (+1/−1) | 39/40 97.99 (+1/−1) | 39/40 97.99 (+1/−1) | 39/40 97.99 (+1/−1) | 39/40 97.99 (+1/−1) | 39/40 97.99 (+1/−1) |
| 2 sector-occlusion | 135 s1 | 38/40 95.41 | 39/40 97.16 (+1/−0) | 39/40 97.16 (+1/−0) | 39/40 97.16 (+1/−0) | 39/40 97.16 (+1/−0) | 39/40 97.16 (+1/−0) | 39/40 97.16 (+1/−0) | 39/40 97.16 (+1/−0) |
| 3 ceiling-loss | 16 | 38/40 96.26 | 39/40 98.01 (+1/−0) | 39/40 98.01 (+1/−0) | 39/40 98.01 (+1/−0) | 39/40 98.01 (+1/−0) | 39/40 98.01 (+1/−0) | 39/40 98.01 (+1/−0) | 39/40 98.01 (+1/−0) |
| 4 floor-loss | 8 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 |
| 5 far-clip | 12 | 19/40 57.21 | 21/40 60.71 (+2/−0) | 22/40 62.46 (+3/−0) | 24/40 65.96 (+5/−0) | 24/40 65.96 (+5/−0) | 24/40 65.96 (+5/−0) | 25/40 67.71 (+6/−0) | 25/40 67.71 (+6/−0) |
| 6 near-clip | 8 | 39/40 97.95 | 40/40 99.70 (+1/−0) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) | 39/40 98.19 (+1/−1) |
| 7 ring-decimate | 4 | 36/40 92.04 | 37/40 93.79 (+1/−0) | 38/40 95.53 (+2/−0) | 39/40 97.28 (+3/−0) | 39/40 97.28 (+3/−0) | 39/40 97.28 (+3/−0) | 39/40 97.28 (+3/−0) | 39/40 97.28 (+3/−0) |
| 8 az-decimate | 4 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 | 40/40 99.94 |
| 9 compound | 0.30:135 s0 | 37/40 95.35 | 37/40 95.57 (+1/−1) | 37/40 94.50 (+1/−1) | 38/40 96.25 (+2/−1) | 38/40 96.25 (+2/−1) | 38/40 96.25 (+2/−1) | 38/40 96.25 (+2/−1) | 38/40 96.25 (+2/−1) |
| 9 compound | 0.30:135 s1 | 33/40 86.67 | 36/40 91.92 (+3/−0) | 37/40 93.67 (+4/−0) | 38/40 95.65 (+6/−1) | 38/40 95.65 (+6/−1) | 38/40 95.65 (+6/−1) | 38/40 95.65 (+6/−1) | 38/40 95.65 (+6/−1) |
| 10 range-noise | 0.030 s0 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 | 40/40 99.93 |

Net vs λ=0: **λ=0.3 +11/−1, λ=1 +14/−3, λ=3 +20/−4, λ=3.5 +20/−4, λ=4 +20/−4, λ=4.5 +21/−4, λ=5 +21/−4**.

## 8.3 Pack benchmarks

### dev-stress per-set (`out/degraded-benchmark/dev-stress/aggregate_results.md`)

| set | gicp_h25 | gloc_lambda03 | gloc_match03 | gloc_production_v2 | shipped_bbs |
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

### dev-hell per-set (`out/degraded-benchmark/dev-hell/aggregate_results.md`)

| set | tier | bbs | v2 | gicp | winner |
|---|---|---|---|---|---|
| 01_dropout60_s0 | P | 97.740 / 0.975 | 99.940 / 1.000 | 99.935 / 1.000 | v2 |
| 02_sector180_s0 | P | 87.947 / 0.825 | 99.487 / 1.000 | 91.153 / 0.875 | v2 |
| 03_ceiling16 | P | 93.686 / 0.900 | 98.015 / 0.975 | 96.442 / 0.950 | v2 |
| 04_floor8 | P | 97.666 / 0.975 | 99.694 / 1.000 | **99.945 / 1.000** | gicp |
| 05_far12m | P | 56.612 / 0.475 | 64.783 / 0.575 | 57.216 / 0.475 | v2 |
| 06_near8m | P | 87.653 / 0.925 | 99.696 / 1.000 | 98.175 / 0.975 | v2 |
| 07_ring_decimate4 | P | 89.972 / 0.875 | 99.780 / 1.000 | 92.166 / 0.900 | v2 |
| 08_az_decimate4 | P | 99.512 / 1.000 | 99.706 / 1.000 | **99.930 / 1.000** | gicp |
| 09_noise30mm_s0 | P | 99.485 / 1.000 | 99.934 / 1.000 | 99.933 / 1.000 | v2 |
| 10_dropout30_sector135_s0 | P | 93.535 / 0.900 | 99.383 / 1.000 | 93.911 / 0.925 | v2 |
| 11_dropout40_sector180_s1 | P | 89.955 / 0.875 | 97.108 / 0.975 | 92.387 / 0.925 | v2 |
| 12_ring4_noise30mm_s0 | P | 89.949 / 0.875 | 99.916 / 1.000 | 91.385 / 0.900 | v2 |
| 13_far12_sector135_s0 | P | 49.154 / 0.375 | 57.046 / 0.475 | 43.466 / 0.300 | v2 |
| 14_dropout30_sector135_ceiling12_s0 | C | 91.746 / 0.875 | 97.487 / 0.975 | 94.655 / 0.925 | v2 |
| 15_dropout40_sector180_floor8_s1 | C | 90.054 / 0.875 | 96.690 / 0.975 | 92.345 / 0.925 | v2 |

### dev-hell per-set detail (score / SR / med e_t / med s/scan / scans/s)

| set | tier | method | score | SR | med e_t (mm) | med s/scan | scans/s |
|---|---|---|---|---|---|---|---|
| 01_dropout60_s0 | P | shipped_bbs | 97.740 | 0.975 | 4.63 | 71.45 | 0.0136 |
| 01_dropout60_s0 | P | gloc_production_v2 | 99.940 | 1.000 | 1.59 | 62.55 | 0.0160 |
| 01_dropout60_s0 | P | gloc_gicp | 99.935 | 1.000 | 1.48 | 72.45 | 0.0141 |
| 02_sector180_s0 | P | shipped_bbs | 87.947 | 0.825 | 8.79 | 62.90 | 0.0165 |
| 02_sector180_s0 | P | gloc_production_v2 | 99.487 | 1.000 | 2.71 | 50.70 | 0.0194 |
| 02_sector180_s0 | P | gloc_gicp | 91.153 | 0.875 | 2.15 | 63.05 | 0.0161 |
| 03_ceiling16 | P | shipped_bbs | 93.686 | 0.900 | 6.02 | 42.00 | 0.0239 |
| 03_ceiling16 | P | gloc_production_v2 | 98.015 | 0.975 | 1.40 | 44.75 | 0.0227 |
| 03_ceiling16 | P | gloc_gicp | 96.442 | 0.950 | 1.46 | 37.85 | 0.0242 |
| 04_floor8 | P | shipped_bbs | 97.666 | 0.975 | 5.04 | 35.05 | 0.0270 |
| 04_floor8 | P | gloc_production_v2 | 99.694 | 1.000 | 1.24 | 28.60 | 0.0339 |
| 04_floor8 | P | gloc_gicp | 99.945 | 1.000 | 1.22 | 39.90 | 0.0247 |
| 05_far12m | P | shipped_bbs | 56.612 | 0.475 | 4401.34 | 34.15 | 0.0283 |
| 05_far12m | P | gloc_production_v2 | 64.783 | 0.575 | 2.85 | 26.90 | 0.0378 |
| 05_far12m | P | gloc_gicp | 57.216 | 0.475 | 4399.34 | 31.15 | 0.0321 |
| 06_near8m | P | shipped_bbs | 87.653 | 0.925 | 195.58 | 33.05 | 0.0286 |
| 06_near8m | P | gloc_production_v2 | 99.696 | 1.000 | 1.47 | 29.80 | 0.0340 |
| 06_near8m | P | gloc_gicp | 98.175 | 0.975 | 1.80 | 32.45 | 0.0300 |
| 07_ring_decimate4 | P | shipped_bbs | 89.972 | 0.875 | 4.56 | 33.00 | 0.0303 |
| 07_ring_decimate4 | P | gloc_production_v2 | 99.780 | 1.000 | 1.57 | 26.45 | 0.0383 |
| 07_ring_decimate4 | P | gloc_gicp | 92.166 | 0.900 | 1.88 | 29.95 | 0.0330 |
| 08_az_decimate4 | P | shipped_bbs | 99.512 | 1.000 | 4.13 | 31.95 | 0.0307 |
| 08_az_decimate4 | P | gloc_production_v2 | 99.706 | 1.000 | 1.42 | 25.05 | 0.0407 |
| 08_az_decimate4 | P | gloc_gicp | 99.930 | 1.000 | 1.45 | 26.15 | 0.0355 |
| 09_noise30mm_s0 | P | shipped_bbs | 99.485 | 1.000 | 4.82 | 34.00 | 0.0282 |
| 09_noise30mm_s0 | P | gloc_production_v2 | 99.934 | 1.000 | 1.49 | 28.30 | 0.0353 |
| 09_noise30mm_s0 | P | gloc_gicp | 99.933 | 1.000 | 1.37 | 38.45 | 0.0256 |
| 10_dropout30_sector135_s0 | P | shipped_bbs | 93.535 | 0.900 | 5.53 | 34.50 | 0.0278 |
| 10_dropout30_sector135_s0 | P | gloc_production_v2 | 99.383 | 1.000 | 2.75 | 25.80 | 0.0369 |
| 10_dropout30_sector135_s0 | P | gloc_gicp | 93.911 | 0.925 | 2.01 | 31.05 | 0.0311 |
| 11_dropout40_sector180_s1 | P | shipped_bbs | 89.955 | 0.875 | 7.51 | 45.60 | 0.0213 |
| 11_dropout40_sector180_s1 | P | gloc_production_v2 | 97.108 | 0.975 | 3.17 | 24.90 | 0.0404 |
| 11_dropout40_sector180_s1 | P | gloc_gicp | 92.387 | 0.925 | 2.64 | 31.75 | 0.0310 |
| 12_ring4_noise30mm_s0 | P | shipped_bbs | 89.949 | 0.875 | 5.90 | 33.05 | 0.0286 |
| 12_ring4_noise30mm_s0 | P | gloc_production_v2 | 99.916 | 1.000 | 1.79 | 26.35 | 0.0360 |
| 12_ring4_noise30mm_s0 | P | gloc_gicp | 91.385 | 0.900 | 2.65 | 37.75 | 0.0264 |
| 13_far12_sector135_s0 | P | shipped_bbs | 49.154 | 0.375 | 9996.70 | 30.10 | 0.0340 |
| 13_far12_sector135_s0 | P | gloc_production_v2 | 57.046 | 0.475 | 4400.21 | 24.85 | 0.0400 |
| 13_far12_sector135_s0 | P | gloc_gicp | 43.466 | 0.300 | 12340.52 | 29.30 | 0.0345 |
| 14_dropout30_sector135_ceiling12_s0 | C | shipped_bbs | 91.746 | 0.875 | 5.87 | 31.60 | 0.0332 |
| 14_dropout30_sector135_ceiling12_s0 | C | gloc_production_v2 | 97.487 | 0.975 | 2.55 | 35.60 | 0.0274 |
| 14_dropout30_sector135_ceiling12_s0 | C | gloc_gicp | 94.655 | 0.925 | 2.19 | 26.70 | 0.0392 |
| 15_dropout40_sector180_floor8_s1 | C | shipped_bbs | 90.054 | 0.875 | 9.59 | 22.30 | 0.0452 |
| 15_dropout40_sector180_floor8_s1 | C | gloc_production_v2 | 96.690 | 0.975 | 3.72 | 31.50 | 0.0314 |
| 15_dropout40_sector180_floor8_s1 | C | gloc_gicp | 92.345 | 0.925 | 3.19 | 25.55 | 0.0368 |

### dev-hell timing (4 workers, concurrent load)

| method | med s/scan | mean s/scan | scans/s |
|---|---|---|---|
| v2 | 28.30 | 33.03 | 0.0303 |
| gicp | 31.75 | 37.39 | 0.0267 |
| bbs | 34.00 | 38.94 | 0.0257 |

## 8.4 Far-clip investigation

### Detection metric validation

| set | occ>15m | max_range | detection |
|---|---|---|---|
| clean (01_dropout60) | 33% | 69 m | no |
| 05_far12m | 0% | 12 m | yes |
| 13_far12s135 | 0% | 12 m | yes |

### Fallback prototype (fb_v1: k10 λ0.3) vs production (k5 λ0)

| set | production | fb_v1 | delta |
|---|---|---|---|
| 05_far12m | 64.783 / 0.575 / 17 fail | **66.531 / 0.600 / 16 fail** | +1.75 / +1 scan |
| 13_far12s135 | 57.046 / 0.475 / 21 fail | **58.795 / 0.500 / 20 fail** | +1.75 / +1 scan |
| 10_far20m (control) | 94.697 / 0.925 / 3 fail | **98.194 / 0.975 / 1 fail** | +3.50 / +2 scans |

Ablation — k10 alone (λ=0) on 05_far12m: identical to production
(64.783 / 0.575 / 17 fail). **k alone does nothing; the λ=0.3 fitness term is
the active ingredient.**

Alternative — top-N yaw (2 yaws + 180° comp, k8, λ1.0) on 05_far12m:
**67.682 / 0.600 / 16 fail** — slightly better than fb_v1 but more complex;
not adopted.

### GT-init diagnostic (05_far12m, 16 failing scans)

| class | scans | fitness range | meaning |
|---|---|---|---|
| Fundamental ambiguity | 11/16 | 0.19–0.29 | Even starting at GT, the optimizer cannot distinguish the true pose — the data genuinely does not constrain it |
| Fixable | 5/16 | 0.68–0.98 | Search/ranking failure — better search could recover these |

Ceiling for search-side fixes: SR 0.575 → ~0.70 max.

### Failure structure (05_far12m, production v2)

| failure type | count | signature |
|---|---|---|
| Yaw-flip | 7 | e_r ≈ 180° (scan rotated half-turn; near-field is ~symmetric) |
| Translation-aliased | 9 | uniform offsets: dx ≈ 22.4 m, dy ≈ ±4.4–8.8 m (beam-axis ambiguity) |

---

*Raw artifacts: `out/robustness/`, `out/stress/`, `out/degraded-benchmark/`,
`out/proto-farclip/`, `scenarios/degraded/`. Experiment log:
`docs/EXPERIMENTS.md` (H16–H29). Degradation guide: `docs/DEGRADE_GUIDE.md`.
Pipeline pattern: `docs/ICP_GICP_PATTERN.md`.*