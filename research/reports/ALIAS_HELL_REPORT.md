# The Aliasing-HELL Test — how good is gicp_v2 at aliasing, really?

Date: 2026-09-19. A dedicated stress test for the one regime the Great Test
could not settle: self-similar structure. 300 scenarios, three families of
100, five pipelines, fifteen runs.

## TL;DR

- **gicp_v2 and v3 are essentially TIED on aliasing.** With the coarse-to-fine
  bug removed: clean 93.15 vs 93.11, far12 58.01 vs 57.25, starved 62.57 vs
  64.00. Neither pipeline dominates the other in any family by more than 1.4
  points.
- **The failure mode is dominated by the SHARED search stage, not the
  refiner.** On clean scans gicp_v2 and v3 miss the *exact same nine poses
  with the exact same error vectors*. GICP vs point-to-plane decides only a
  handful of poses at the margin.
- **`--coarse-to-fine 60` is actively harmful on alias-dense sets.** It cost
  gicp_v2 1.4 points on clean, 3.5 on far12 and 4.7 on starved. This is hard
  evidence for the recommendation already in the defense guide: **drop
  coarse-to-fine from the submission command.**
- **Far-clipping is the alias killer.** Everyone collapses when the far field
  is cut at 12 m (clean 93 -> far12 57-58 for the finals). The far field is
  what breaks the rack symmetry; without it the scan at the true pose and at
  the alias peak become nearly indistinguishable.
- The old champion (v2_99p94) and the baseline (bl_bbs) are decisively
  behind on every family (clean 71.5 / 83.5; starved 39.3 / 27.0).

## Design

The dev map has measured structural periods (docs/EXPERIMENTS.md H26):
22.2 m and 10.2 m along x (the rack bays), 1.3 m across (the rack spacing).
The Great Test's tough300 alias family used only the single 22.2 m offset
(5 directions). This set pushes harder: a 2-D **alias lattice** of all
measured periods at once.

Poses (100, seed 7): a random dev pose plus a lattice offset, same yaw:

    x offsets  { -44.4, -22.2, -10.2, +10.2, +22.2, +44.4 }  m
    y offsets  { -1.3, 0.0, +1.3 }                            m

18 offsets. Each candidate is validated against the eroded free grid
(rejected if it lands in a rack, outside the map, within 2 m of a real dev
pose, or duplicates an already-drawn pose). Because the lattice is dense, a
pose at +22.2 m x has sibling peaks at +10.2, +44.4 and +1.3 wherever those
cells are free — the blend must pick the true peak among several near-equal
FFT maxima.

Families (identical poses; scan quality is the only variable):

    clean    rendered from the map (synth_raycast defaults, same as tough300)
    far12    far-clip 12 m — removes the far field, the alias tie-breaker
    starved  far12 -> near-clip 6 -> ring-decimate 2 (the supa-hell STARVED
             recipe): thin mid-range band at half the ring count

Pipelines: gicp_v2 (submission command, WITH coarse-to-fine), gicp_noc2f
(the same command minus coarse-to-fine — the control), v3, v2_99p94 (old
champion), bl_bbs (baseline).

## Results

Score / SR@fine (SR@fine = fraction within 0.5 m and 5 deg):

| family | gicp_v2 (c2f) | gicp_noc2f | v3 | v2_99p94 | bl_bbs |
| --- | --- | --- | --- | --- | --- |
| clean (100) | 91.75 / 0.890 | **93.15 / 0.910** | 93.11 / 0.910 | 71.53 / 0.640 | 83.48 / 0.800 |
| far12 (100) | 54.53 / 0.430 | **58.01 / 0.480** | 57.25 / 0.470 | 42.77 / 0.270 | 44.88 / 0.310 |
| starved (100) | 57.90 / 0.480 | 62.57 / 0.530 | **64.00 / 0.550** | 39.31 / 0.230 | 27.00 / 0.100 |

Head-to-head, coarse-to-fine removed (the fair comparison):

| family | gicp_noc2f | v3 | winner |
| --- | --- | --- | --- |
| clean | 93.15 | 93.11 | gicp by 0.04 (a tie) |
| far12 | 58.01 | 57.25 | gicp by 0.76 |
| starved | 62.57 | 64.00 | v3 by 1.43 |

SR@fine is even closer: 0.910/0.910 clean, 0.480/0.470 far12, 0.530/0.550
starved. The score gaps come from error magnitudes on the same handful of
misses, not from different miss counts.

## The coarse-to-fine finding

The submission command for gicp_v2 includes `--coarse-to-fine 60` (a 1.0 m
coarse search pass before the fine 0.25 m search). H33 had already shown it
loses weak peaks on far-clipped scans; the aliasing-HELL set shows it is
worse than that:

| family | gicp_v2 (c2f) | gicp_noc2f | cost of c2f |
| --- | --- | --- | --- |
| clean | 91.75 | 93.15 | -1.40 |
| far12 | 54.53 | 58.01 | -3.48 |
| starved | 57.90 | 62.57 | -4.67 |

On alias-dense environments the true peak and the alias peaks sit close in
FFT score; the 1.0 m coarse pass merges or mis-picks the coarse cell, and
the fine pass never sees the true peak. The earlier "c2f is byte-identical
on clean scans" result (H33, dev set) does not transfer to alias-dense sets.
**Recommendation: remove `--coarse-to-fine 60` from the gicp_v2 submission
command** (full search is ~1.5x slower, strictly more accurate here).

## Failure-mode analysis

For every miss we computed the error vector and classified it: at a designed
lattice offset (wrong self-similar peak picked) vs elsewhere.

| run | misses | at lattice offset | elsewhere |
| --- | --- | --- | --- |
| clean/gicp_noc2f | 9 | 1 | 8 |
| clean/v3 | 9 | 1 | 8 |
| far12/gicp_noc2f | 52 | 10 | 42 |
| far12/v3 | 53 | 10 | 43 |
| starved/gicp_noc2f | 47 | 5 | 42 |
| starved/v3 | 45 | 4 | 41 |

Three distinct failure families:

1. **The shared-search miss (dominant).** On clean scans both finals miss the
   same nine poses with identical error vectors: one pose at 145 m / 90 deg
   (the true peak never enters top-K), two at -22.2 m x (the rack period),
   six aisle-comb slides of 4.4-7.6 m along y with exact yaw. The search
   stage (BEV + FFT + top-K + blend) decides these; the refiner never gets a
   chance to differ.
2. **The rack-period miss.** When a miss lands at a designed offset it is
   almost always +-22.2 m x (the measured bay period), often combined with a
   4.4-5.1 m y-slide. The +-10.2 m and +-1.3 m offsets rarely produce misses
   by themselves.
3. **The aisle comb.** The most common "elsewhere" miss is a 4-15 m slide
   along the aisle with the yaw exactly right: the scan matches the aisle
   walls at any position along the run, so the FFT correlation is a flat comb
   and the fitness discriminator cannot separate the teeth. Both refiners
   fall for it equally.

## Per-offset breakdown and a caveat

The lattice sampler's acceptance rate skewed the pose distribution: 94 of
100 poses sit at +-10.2 m x offsets, only 6 at +-22.2 m, and **zero at
+-44.4 m** (those cells are never free on this map). The +-22.2 m family —
the strong period that defeated everyone on tough300 — is therefore
under-sampled here (6 poses is too few to measure a 4% difference). The
tough300 alias family (100 poses at +-22.2 m) remains the evidence for that
regime: gicp 0.960 vs v3 0.920. Within the lattice, the +-22.2 poses behave
identically for both finals (clean 6/6, far12 3/6, starved 2/6).

The +-10.2 m offsets are genuinely hard on their own: clean +10.2/+0.0 is
7/10 for both finals, +10.2/-1.3 is 14/19. This period was measured (H26)
and is real.

## Verdict: how good is gicp at aliasing vs v3?

**About as good — a tie, with the search stage doing the work.** With the
coarse-to-fine bug removed, gicp_v2 and v3 land within 1.4 points on every
family, and they fail on the same poses with the same errors. The GICP
refiner's covariance-based fitness is not the alias discriminator the
tough300 result suggested; the shared FFT search and the blend decide almost
everything. v3 keeps a small edge in the most degraded family (starved
64.00 vs 62.57), consistent with the Great Test's STARVED result; gicp keeps
a small edge on far-clipped scans (58.01 vs 57.25).

The corridor argument for gicp as primary is weakened but not broken: on
this map's aliasing, the two finals are interchangeable. The primary/fallback
pairing stands on the Great Test's other evidence (tough300 alias 0.960 vs
0.920, corridor-scale robustness), but the honest headline is: **aliasing
does not separate the two finals; the search stage does.**

## Submission implications

1. **Drop `--coarse-to-fine 60` from the gicp_v2 submission command.** This
   test quantifies the cost on alias-dense environments (1.4-4.7 points).
   The defense guide's Q19 already recommended this; the recommendation is
   now measured, not argued.
2. The gicp_v2 docstring and SUBMISSION.md still carry the c2f flag — they
   must be updated to match.
3. The Great Test's STARVED gap (gicp 57.99 vs v3 66.94) was measured with
   c2f ON for gicp. The aliasing-HELL starved family (same recipe, synthetic
   scans) shows the gap shrinks to 1.4 points without c2f. A re-run of the
   Great Test with gicp_noc2f would settle whether the crown flips — offered
   as a follow-up (~30-40 min).

## The Great Test re-run (c2f removed) — the crown becomes a dead heat

The follow-up was approved and run: gicp_noc2f (submission command minus
`--coarse-to-fine 60`) on all four Great Test sets.

| set | gicp_v2 (c2f) | gicp_noc2f | v3 |
| --- | --- | --- | --- |
| tough300 (300) | 95.43 / 0.943 | 93.83 / 0.923 | 94.24 / 0.930 |
| supa STARVED (40) | 57.99 / 0.475 | **66.95 / 0.600** | 66.94 / 0.600 |
| supa MIRRORED (40) | 92.84 / 0.925 | 92.83 / 0.925 | 92.47 / 0.925 |
| supa CORRUPTED (40) | 99.85 / 1.000 | 99.85 / 1.000 | 99.85 / 1.000 |
| **mean** | 86.53 | **88.37** | **88.38** |
| **worst-case min** | 57.99 | **66.95** | 66.94 |

- **The c2f bug was the entire STARVED gap.** Removing it lifts gicp from
  57.99 to 66.95 — 0.01 above v3. The Great Test crown was decided by a bug.
- **With c2f removed the two finals are statistically indistinguishable:**
  mean 88.37 vs 88.38 (v3 by 0.01), worst-case 66.95 vs 66.94 (gicp by
  0.01). Both clear the SR@fine >= 0.9 bar on tough300 (0.923 / 0.930).
- The c2f effect is environment-dependent, and the direction flips:
  - *clean, sparse peaks* (tough300 alias, single +-22.2 m period): c2f
    HELPS gicp — alias SR 0.960 with c2f vs 0.920 without (edge 1.000 both,
    tight 0.870 vs 0.850). The coarse pass suppresses the distant alias
    peak; the fine pass then finds the true peak.
  - *degraded or dense peaks* (alias-HELL lattice, far-clipped, STARVED):
    c2f HURTS gicp — 1.4 to 4.7 points on the lattice, 8.96 points on
    STARVED. The coarse pass merges or mis-picks the true peak among the
    dense near-equal peaks.
- The eval regime described by the team (kilometer corridors with two dashed
  lines, small rooms, degraded returns) is the *degraded/dense* regime, not
  the clean warehouse. **c2f OFF is the right bet for the actual eval.**

### Updated verdict on the primary/fallback choice

The original rationale for gicp_v2 as primary was its aliasing edge. With
c2f removed that edge is gone: the two finals tie on the Great Test (mean
and worst-case within 0.01) and tie on the aliasing-HELL set (clean and
far12 to gicp, starved to v3, all within 1.4 points). The pairing stands —
both are top-tier and interchangeable on the data — but the honest headline
is that the search stage, not the refiner, does the aliasing work, and the
refiner choice is now a coin flip on every measured set.

## Artifacts

- Generator: `tools/alias_hell.py` (poses + render + degrade chain +
  manifest `out/alias_hell/manifest.json`, git head 6bf787b).
- Scenario trees: `out/alias_hell/A` (clean), `out/alias_hell/A_far12`,
  `out/alias_hell/A_starved`; GT `out/alias_hell/gt/A.txt`.
- Runs: `out/alias_hell_runs/<family>_<method>/poses.csv`, scored under
  `results/aliashell_<family>_<method>_*/summary.json`.
- Failure-mode tool: `tools/alias_hell_analyze.py`.
- Runner: `run_alias_hell.sh` (12 runs) + the gicp_noc2f control (3 runs).