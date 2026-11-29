# H16 — Robustness Under Scan Degradation: Implementation Plan

Replaces synthetic Phase 4. Validates the pipeline by damaging real scans from the
40 dev scenarios and measuring where it breaks — ground truth is untouched by
construction, so this sidesteps the "does synthetic match real" objection entirely.

**Status: not started. This is the spec to build against.**

---

## 0. Pre-registration — write this before running anything

Per the H14 lesson (an uncorrected ranking looked like a real win and reversed
once corrected) and the H4 lesson (a separability claim that isn't the actual
decision rule is worthless), the bar has to exist *before* the sweep produces a
curve to rationalize a bar from.

**Definition of "holds," fixed now:**

- SR@fine = 1.000 **and** score ≥ 99.5, up to the reported breakpoint.
- Below that, report the level as "broke here," not "started to degrade" — no
  post-hoc softening of the definition once the curve is in hand.

**Definition of "breakpoint," per mode:** the first grid level (after fine
regridding, see §3) where either condition fails, holding for at least 2 of the
3 seeded reps where seeds apply.

Do not change these thresholds after seeing results. If they turn out to be
miscalibrated (e.g. every mode holds to 95% and the numbers are uninteresting),
that itself is a finding — log it, don't move the goalposts.

---

## 1. Contract with EXPERIMENTS.md

```
H16 — Robustness under scan degradation

Phase 4 (synthetic, 500-pose peak dump) is cancelled. H16 supplies the
robustness evidence Phase 4 was meant to produce, on real data, with no
generator fidelity gap (ICP 8.6x tighter, FFT +11.4% — see SYNTHETIC_DATA.md)
to defend.
```

Log this closure line the moment H16's first result lands, not at the end —
per the working-method rule ("negative results included," "log the outcome").

---

## 2. Tools

### 2.1 `tools/degrade_scan.py`

Plain-language parameter guide for non-repo users: [`DEGRADE_GUIDE.md`](DEGRADE_GUIDE.md).

Standalone (no imports from other `tools/` modules — same hygiene rule as
`synth_scan.py` and `gloc_pipeline.py`). Reads one scenario directory, applies
one degradation, writes a new scenario directory in the identical format.
`meta.json` and `calib.json` are copied unchanged. The pipeline must not be able
to tell degraded input from real input by format.

**Grid is exact** (per the fidelity measurements already on file): 32 elevation
rings at `linspace(-15, 45, 32)`, 1800 azimuth bins at 0.2°, capacity 57,600.
Every mode below is a mask over this grid — no resampling, no interpolation, so
"remove points" means exactly that and nothing is invented in their place.

```
python tools/degrade_scan.py \
    --input scenarios/dev/A \
    --output degraded/<mode>/<level>/A \
    --mode <mode> [mode-specific params] --seed <seed>
```

| `--mode` | parameters | behavior |
| --- | --- | --- |
| `random-dropout` | `--fraction`, `--seed` | remove fraction f of all beams uniformly at random over the 32×1800 grid |
| `sector-occlusion` | `--width-deg`, `--start-deg` (or `--seed` for random start) | remove a contiguous azimuth wedge of width W |
| `range-clip` | `--max-range-m` | discard returns beyond R |
| `ring-drop-top` | `--num-rings` | remove rings from index 31 (+45°) downward |
| `ring-drop-bottom` | `--num-rings` | remove rings from index 0 (−15°) upward |
| `ring-drop-random` | `--num-rings`, `--seed` | remove K random ring indices |
| `compound` | `--fraction`, `--width-deg`, `--start-deg`, `--seed` | random dropout AND sector occlusion applied together (mode 5, see §3) |

**Verification step, mandatory before the sweep runs on it:** round-trip one
degraded file through the same loader the pipeline uses
(`o3d.io.read_point_cloud` / `io_formats.load_gt` equivalents) immediately after
writing it. A format bug here surfaces hours later as a mystery score collapse,
exactly the failure mode `synth_scan.py`'s Phase 1 write-up already flagged for
the same reason.

### 2.2 `tools/robustness_sweep.py`

Orchestrates one full sweep for one mode, across **two pipeline arms**, with
rank-of-truth tracking, optional bias refitting, and optional blend recovery.

```
python tools/robustness_sweep.py \
    --scenarios scenarios/dev/A \
    --map map/prior_map.pcd \
    --gt scenarios/dev/gt/A.txt \
    --mode <mode> \
    --levels <comma-separated> \
    --seeds <comma-separated, where applicable> \
    --arms baseline,production \
    --workers 8 \
    --track-rank \
    --refit-bias \
    --recover-with-blend \
    --out-dir out/robustness/<mode>
```

**Two arms, matching the H15 protocol exactly** (not a new config — reuse the
guarded, byte-identical-verified flag sets already on file):

| arm | flags | clean-data anchor |
| --- | --- | --- |
| `baseline` | `--k 1 --lambda 0 --band-weights legacy --match-dist-m 0.3 --normal-max-nn 30 --crop-radius-m 5` | 97.7411, byte-identical to `out/sub_bbs.txt` |
| `production` | `--k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002998` | 99.9465 (H14 current best) |

Guard check before the sweep is trusted: both arms at level 0 (no degradation)
must reproduce their anchor scores exactly. If either doesn't, stop — the
harness is broken, not the pipeline.

**Per (level, seed) iteration:**

1. Call `degrade_scan.py` to produce the degraded scenario dir.
2. Round-trip-verify the output format (per §2.1).
3. Run `tools/topk_peak_dump.py`-style peak extraction (not just the final
   submission) so rank-of-truth is available, not only the top-1 pick.
4. Run the pipeline (`tools/gloc_pipeline.py`, both arms) as a subprocess,
   unchanged.
5. Score with `eval/score.py`, unchanged.
6. If `--refit-bias`: refit the H12 x-bias via leave-one-out on this level's
   40 scenarios, record it alongside the level's other metrics.
7. If `--recover-with-blend` and this (level, seed) has an SR@fine failure on
   the production arm: re-score the failed scenario(s) at `--k 5 --lambda 1.37`
   and record whether the flip is recovered.
8. Parse into the summary table; write raw submissions and score reports to
   `out-dir` for reproducibility (same convention as every prior H-numbered
   experiment).

**Per-row fields in the output table** (superset of doc 1's original plan —
SR@fine alone hides which stage failed):

```
mode, level, seed, arm, score, SR@fine, mean_e_t, median_e_t, mean_e_r,
rank_of_truth (mean over scenarios, and count where truth fell out of top-5),
scenarios_lost (list), crop_starved_count (MIN_CROP_POINTS triggered),
fitted_x_bias (if --refit-bias), blend_recovered (if --recover-with-blend and applicable)
```

---

## 3. Degradation modes — priority order and sweep grids

Reordered from doc 1's severity-first ordering to a diagnostic-value-first
ordering: modes that test a specific claim already made in EXPERIMENTS.md come
before modes that only produce a generic margin number.

### Priority 1 — Ring dropout, top-down vs. bottom-up

**What it tests.** H7's single largest gain (+1.75, the alias fix) was band
weights that up-weight ceiling structure over floor/rack structure. This mode
tests that claim directly, on real data, for the first time — everything in
EXPERIMENTS.md about the ceiling mattering is currently inferred from *why* a
weighting scheme worked, never from *removing the ceiling and watching it fail*.

- `top-down`: strip from ring 31 downward. `--num-rings` = 0, 2, 4, 8, 12, 16, 20, 24, 28
- `bottom-up`: strip from ring 0 upward. Same grid.
- `random`: K random rings, 3 seeds per K, same grid.

**Headline result:** the asymmetry between top-down and bottom-up collapse. If
removing 8 ceiling rings breaks SR@fine while removing 8 floor rings does not,
that is the band-weight story confirmed on real data.

**Coarse-to-fine:** run the full grid above first. If top-down and bottom-up
diverge sharply between two adjacent K values, regrid at K±1 to pin the exact
crossover rather than reporting a 4-ring-wide bracket.

### Priority 2 — Sector occlusion

**What it tests.** Closest physical analog to the actual dev→eval shift this
whole study exists to bound — a forklift, pallet stack, or person blocking part
of the scan is the literal scenario `docs/RULES.md` and doc 1 both cite.

- `--width-deg` = 0, 30, 60, 90, 120, 150, 180, 210, 240, 270
- 4 random `--start-deg` per (W, scenario) pair, report median across starts —
  wedge position matters (blocking the aisle vs. blocking the rack face), and a
  single start could get lucky or unlucky on a given scenario.

**Headline result:** maximum W achieving SR@fine = 1.000, score ≥ 99.5, both
arms.

**Fine regrid rule:** once the coarse grid finds the bracket where the
production arm's score first drops below 99.5, rerun at 15° steps inside that
bracket.

### Priority 3 — Range clipping

**What it tests.** Resolves the open question in `SYNTHETIC_DATA.md`'s Finding
1: whether the discriminative signal is near-field or far-field. From H8, the
ICP crop is 25 m; from H7, band weights up-weight structure that's typically
overhead but not necessarily far in plan. This sweep separates those.

- `--max-range-m` = 5, 8, 10, 15, 20, 25, 30, 40, 50, 70 (no clip)

**Headline result:** minimum R achieving SR@fine = 1.000. If R ≈ 15–20 m, the
far-field aisle end-wall is redundant to the method; if R ≈ 40+ m, it's load-
bearing.

**Fine regrid rule:** 2 m steps inside the bracket where score first drops
below 99.5.

### Priority 4 — Random beam dropout

**What it tests.** The generic margin number — "survives X% beam loss" — useful
as a headline figure for the write-up, but per the reordering rationale, it
doesn't isolate which mechanism fails first. Kept, but deprioritized.

- `--fraction` = 0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95
- 3 seeds per level (mask variance).

**Headline result:** the f where SR@fine first drops below 1.000, and the f
where score drops below the production arm's 99.9465 (report both — the
"1.000 → 0.975" transition and the softer "still 1.000 but score eroding"
transition are different facts).

**Fine regrid rule:** 0.02 steps inside whichever coarse bracket first shows
either score erosion or an SR@fine drop.

### Priority 5 (new) — Compound: dropout + sector occlusion together

**What it tests.** Real degradation at eval time won't isolate to one axis. A
"worse day" is more plausibly moderate beam loss *and* a partially blocked
sector than either alone at a severe level. This is absent from doc 1 entirely
and is the mode most representative of what "moderate distributional shift"
actually looks like.

- Fix sector width at the Priority-2 breakpoint's midpoint (i.e., a wedge size
  known individually survivable), cross with `--fraction` = 0, 0.1, 0.2, 0.3,
  0.4, 0.5.
- 2 seeds per (fraction, start) pair.

**Headline result:** whether the two individually-survivable degradations
combine sub-additively (fine), additively (expected), or super-additively
(a real finding worth flagging — would mean the modes interact, not just
stack).

---

## 4. New checks beyond doc 1's original scope

### 4.1 Does hedging (H5's blend) recover SR@fine failures?

EXPERIMENTS.md already flags this as open and untested: *"Eval-set aliasing
insurance... if eval shows SR@fine < 1.000, that is the lever to revisit."*
This sweep manufactures exactly that condition, on real data, as a byproduct.

At every (mode, level, seed) where the production arm (`--lambda 0`) loses a
scenario from SR@fine, re-score that scenario at `--k 5 --lambda 1.37` (H5's
validated interval midpoint) and record whether it recovers. This directly
answers a currently-open question in the log at near-zero marginal cost — it's
the `--recover-with-blend` flag in §2.2, not a separate pass.

### 4.2 Does the H12 x-bias survive degradation?

H12's `+2.7mm` world-frame x-bias was argued to be a property of the map/GT
convention, supported by LOO stability on 40 *clean* scenarios. If it's really
a map-frame property, it should stay near 2.7mm even as input degrades. If it
drifts with degradation level, that's evidence it's partly an artifact of clean
scan geometry after all — which would matter for whether it's safe to apply on
eval.

Refit via LOO at every degradation level (`--refit-bias`), plot fitted bias vs.
degradation level per mode. Flat = supports H12's claim. Trending = a finding
that should feed back into whether `--bias-x-m` is a safe default.

### 4.3 `MIN_CROP_POINTS` starvation

H15 notes this constant (100 points) never triggers at crop ≥ 5 m on clean
data. Severe dropout (≥70%) crossed with the production arm's 25 m crop is the
first place it plausibly could. Track `crop_starved_count` explicitly per row
(§2.2) rather than letting a starved-crop scenario silently degrade the mean
e_t alongside ordinary refinement noise — those are different failure modes and
must be reported separately.

---

## 5. Execution order

1. Build `degrade_scan.py`. Verify round-trip on one file per mode before
   anything else runs.
2. Build `robustness_sweep.py` with both arms wired in. Run the level-0 guard
   on both arms; confirm byte-identical / exact-score match to the existing
   anchors before trusting any degraded result.
3. Run Priority 1 (ring dropout) first — cheapest mode to interpret and
   directly tests the highest-value existing claim (H7's band weights).
4. Run Priorities 2–4 in order. Apply fine regridding as each coarse sweep's
   bracket is found — don't batch all coarse sweeps before any fine ones; each
   mode's regrid depends only on its own coarse result.
5. Run Priority 5 (compound) last, using the Priority 2 breakpoint as an input.
6. Run `--refit-bias` and `--recover-with-blend` as part of the same passes
   above (they're flags on the same sweep, not separate runs) — do not treat
   them as an afterthought pass over already-completed sweeps.
7. Log to EXPERIMENTS.md as H16 the moment the headline table is ready, per
   the working-method's "log the outcome" rule — including whatever came back
   negative (e.g. if a mode holds to 95% with nothing interesting happening,
   say so plainly rather than under-reporting it).

---

## 6. Cost estimate

Reusing H15's controlled, quiet-machine timings rather than doc 1's older
estimate (production arm: 1.4–3.8 s/scenario depending on crop radius; baseline
arm faster throughout):

| mode | levels × seeds × arms | approx wall time (8 workers) |
| --- | --- | --- |
| Ring dropout (3 sub-modes) | 9 × (1 or 3) × 2 | ~18 min |
| Sector occlusion | 10 × 4 × 2 | ~20 min |
| Range clipping | 10 × 1 × 2 | ~5 min |
| Random dropout | 11 × 3 × 2 | ~18 min |
| Compound | 6 × 2 × 2 | ~8 min |
| Fine regrids (all modes, estimate) | ~30% of coarse cost | ~20 min |
| **Total** | | **~1.5 h** |

Still well under the shelved synthetic Phase 4's 1.5–3.5 h estimate, and unlike
that estimate, this one is immune to the generalizability objection that
shelved it in the first place.

---

## 7. Output format

Per mode: a markdown table (`out/robustness/<mode>/table.md`) and CSV, in the
same convention as `out/bench/<param>/table.md` from H15 — headers matching
§2.2's per-row field list, both arms shown side by side per level so the
comparison doesn't require cross-referencing two files.

---

## 8. What this proves and what it doesn't — for the write-up

**Proves:** a margin under controlled, physically-motivated proxy stress, on
real ground truth, with the specific mechanisms (ceiling reliance, near/far-
field reliance, aliasing recoverability, bias stability) checked individually
rather than inferred.

**Does not prove:** that this margin matches the actual, unknown dev→eval
distributional shift. State this explicitly, not as a footnote — it's the same
caveat the synthetic plan carried in its "honest assessment of the premise"
section, and the cleaner methodology here is not a license to drop it.

**Draft paragraph, to be filled in once results land:**

> We evaluated the pipeline under five physically-motivated degradation modes
> applied to the 40 real dev scans, at both the shipped baseline configuration
> and the tuned production configuration. Ring dropout is asymmetric: removing
> N ceiling rings (top-down) [drops/does not drop] SR@fine at [X]% score, while
> removing the same count of floor rings (bottom-up) [has no effect/...],
> validating the band-weight structure directly on real data. Sector occlusion
> is tolerated up to [W]° blocked; range clipping below [R] m [does/does not]
> lose accuracy; random beam dropout survives to [F]% removal before SR@fine
> drops. Where SR@fine failures occurred, [N/M] were recoverable via the H5
> blend at λ=1.37. The H12 map-frame bias correction remained stable at
> [range] mm across all degradation levels tested, supporting its
> interpretation as a map/ground-truth-frame property rather than an artifact
> of clean-scan geometry. Combined, these results establish a margin under
> controlled proxy stress; they do not measure the actual dev-to-eval
> distributional shift, which remains unknown pending eval feedback.
