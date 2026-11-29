<!-- saved from the approved plan, 2026-09-17; the working copy of the decision -->
# Submission strategy — ranking what we have, what is silently hurting it, and what is left to test

## Context

Organiser's clarification: the company runs our code inside their Docker
image on one or more **anonymous map + scenario sets** (small room, huge hall
with unhelpful walls, kilometre-long greenhouse rows), the dev map is replaced
in the code, no CSV, results reproducible after the fact. Grading: 60 % score,
20 % write-up, 20 % code quality + compute + scalability. "If there is a clear
winner on a simple map, I will have to use a tougher one." So: dev accuracy
(99.95 vs 99.94) is no longer the deciding quantity; survival and efficiency on
a map we have never seen is. All evidence is in
`reports/COMPLETE_STRATEGY_REPORT.md`; this plan only decides.

Adversarial review was run (below, compressed) for the one decision that
changes the outcome — which refiner to ship — and for hedging/bias. Everything
else is a list, not a debate.

---

## 1. Ranking of what can be submitted today (no code change)

> **Updated after the §3.1 decision run (H30, 2026-09-17):** under the
> identical corrected search on dev-hell, SR@fine is identical on all 15 sets
> and GICP is more accurate on 14/15 (mean 93.06 vs 92.82; +0.5–0.7 on the
> compound sets). The earlier dev-hell table was the search confound. **Rank 1
> is now `gloc_pipeline_gicp_v2.py`; v3 is the p2plane fallback.** The table
> below is kept as written before the run.


| rank | pipeline + flags | dev (40) | unknown-map evidence | s/scan | why here |
| --- | --- | --- | --- | --- | --- |
| **1** | `tools/gloc_pipeline_v3.py` — `--band-z-shift --profile <map>.profile.json --profile-bands stock --band-weights profile --auto-sensor-height --z-source floor --range-from-calib --match-dist-m 0.3,0.1 --coarse-to-fine 60 --batch-bands --lazy-k` (K 3, λ 0.3, crop 25, nn 10, GM 0.02, bias 0) | 99.8789 (99.9421 with dev bias) | rig −0.3 m 99.8789, map rotated +0.7 m 99.8792 (v2 alone: 89.49 / 75.46 with 0/40) | 2.8–4.1 (4 w) | The point-to-plane + GM lineage is the only refiner whose behaviour under structure loss is measured at all (dev-hell 13/15, sector occlusion 99.5), it has no unknowns, and its worst case vs GICP is −0.2 on intact data. Profile must be built first with `tools/map_precompute.py` (~30 s; `submit` wrapper in §3 automates it). |
| **2** | `tools/gloc_pipeline_gicp_v2.py` — same agnostic flags + `--gicp-cov raw --gicp-knn 10 --map-cov global --cov-cache out/cov_cache` | 99.9053 (99.9474 with dev bias) | rig 99.9052, rot90 99.9058 | 1.0–2.0 (4 w) | Higher ceiling (+0.03 on dev, +0.2 on intact degraded sets), 2× faster after H27, and the only clean same-search comparison (core stress suite) shows it ≥ p2plane on 10/10. **Unproven under structure loss**: its dev-hell losses were measured with the retired band hack and no z-shift (confounded — §4), and it has no robust kernel (all kernels dead, H25). Becomes #1 if the §4 re-run clears it. |
| 3 | `tools/gloc_pipeline_v2.py --band-z-shift --band-weights legacy --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02` (bias 0) | 99.8811 (99.9464 with bias) | **fails** any rig/frame change (hardcoded z = 1.0, bands as fractions of z-extent, 75 m literal) | 6.7 (4 w) | Best-understood production file, but exactly the "shoe-horned to the dev set" object the organiser described. Only if the eval is guaranteed to be this map and rig. |
| 4 | `tools/gloc_pipeline_gicp.py` (H25 defaults, `--bias-x-m 0.002237`) | 99.9535 | fails rig/frame change; 7× slower than #2 | 6.7–9 | Dev best and nothing else. Superseded by #2 for every purpose. |

Not rankable for submission: `gloc_pipeline.py` (v1, superseded), `bbs_blend.py`
(H5), anything with `--band-weights new` (the compensating hack), any run on
`latest_scenarios` (synthetic).

**Bias:** ship 0. Keep `0.002999` / `0.002237` as a documented, md5-keyed
map-calibration constant (verdict B); the write-up says it is per-map and a
fresh map gets 0.

**Hedging:** off (verdict B; H1 scored 79.00 with an untuned gate).

---

## 2. Things in the current pipelines that are silently costing score, time or memory (fix-level, not new ideas)

Ordered by what they cost. "Exact" = output byte-identical when fixed.

| # | what | cost today | fix | exact? |
| --- | --- | --- | --- | --- |
| 1 | **p2plane re-estimates map normals on every 25 m crop** (850k–1 M points, `estimate_normals`, per candidate, per scan). GICP got the global cache in H27; v1/v2/v3 never did. Rohit's C10 measured it: 2.92 → 1.86 s/scene, byte-identical. | ~36–45 % of a p2plane scan | port the whole-map normal cache (md5-keyed, sliced per crop) into v3 as `--map-normals global --normals-cache DIR`; verify byte-identity | yes (his data; verify ours) |
| 2 | **`query_half_extent_m = min(range+5, min(L,W)/2.5)`** = **39.4 m on dev** — the 70 m scan is truncated to 39 m in the search; a 1000 × 40 m greenhouse row would cap it at 16 m. Inherited from the stock baseline "so small maps leave room"; padding makes the cap unnecessary. | unknown on dev (probably aliasing-relevant, §3.3); crippling on a strip map | cap on `max(L,W)` (or not at all) behind a flag; test §3.3 | no — changes numerics |
| 3 | **`T_base_lidar` is never applied** and **`gravity_in_base` never used**. Dev rig: identity / −z, so nothing shows. On another rig the answer is the lidar pose, not the base pose, and a tilted rig breaks the planar search. | 0 on dev; fatal on another rig (3-D e_t) | transform scan → base frame and gravity-align before banding/ICP; output `T_map_base`; identity on dev ≡ off | yes on dev |
| 4 | **Output z**: `SENSOR_HEIGHT_M` unless `--z-source floor`. e_t is 3-D; a 0.3 m rig change costs 0.3 m on every scan (89.49). | 0 on dev | `--z-source floor` must be in the shipped defaults (it is in the #1/#2 flag sets) | — |
| 5 | **`--range-from-calib` off by default** → literal 75 m | 0 on dev (70 + 5 = 75) | on in shipped flags; the literal stays as fallback only | yes |
| 6 | **Memory: every worker holds a private copy of the map** (24 B/pt) + float32 band grids + FFTs (+ 24 B/pt cov cache for GICP). 8.8 M points ≈ 1.1 GB/worker; a 100 M-point map ≈ 5 GB/worker → OOM at 4 workers on a 32 GB box. Workers are also chosen blind (`--workers 8`). | fine on dev; fatal at scale | `np.memmap` the map (read once, share pages), uint8 grids, worker count from RAM + map size; peak RSS in the sidecar | yes |
| 7 | **`crop_map_near` is a linear pass over all map points per candidate** (0.13 s at 8.8 M, 1.5 s at 100 M) | 2 % now, grows linearly | 2-D bucket index of the map built once per worker (exact same point set) | yes |
| 8 | **Target KD-tree rebuilt twice per candidate** (one per schedule stage) inside open3d | ~0.3 s/candidate | not fixable from Python; note only | — |
| 9 | Search rotates the **whole scan** 120× and re-slices bands each heading; the band masks are yaw-invariant | small (search is 2.3 s after c2f) | pre-slice bands once per scan; rotate per band | yes |
| 10 | **Inert knobs and dead branches** still in the shipped files: `--normal-radius` (inert), `--gicp-epsilon` with raw cov (inert), `--icp-solver custom / --icp-dof / --icp-weights / --icp-objective / --icp-robust* / --icp-voxel-m` (all measured null/worse) | reader time; 20 % of the grade is code quality | prune from the shipped file's CLI (keep in v1 as history); help text says what each surviving flag was measured to do | yes |
| 11 | **Per-worker precompute** (map load 4 s + raster/FFT 1.2 s, or +47 s covariances without cache) × workers | ~1 s/scan at 40 scans → 0 as scans grow | memmap (item 6) removes the load; cache removes the 47 s | yes |
| 12 | **`--icp-iters 30`** on the 0.1 m stage: never checked whether p2plane uses them (GICP stage 1 stops by 10) | possibly ~⅓ of solver time | log iterations for one dev run; cap only if identical | needs data |
| 13 | **Sidecar has no memory measurement**; the PS asks for runtime *and* memory | grading | `resource.getrusage` peak RSS per worker + parent, in the sidecar and the log | yes |
| 14 | Thread pinning (`OMP_NUM_THREADS=1`) is set by our launch scripts, not by the code; the company's run will be unpinned → open3d/BLAS oversubscription (load 66 on 32 cores in H16) | up to 3× slower in their run | set the env vars inside the entry script before importing numpy/open3d | yes |
| 15 | Floor fit assumes returns below −0.3 m exist within 12 m (`FLOOR_FIT_MAX_RANGE_M`, `z < −0.3`); a rig < 0.3 m above the floor or a robot boxed in gets the fallback | 0 on dev | widen: lowest dense slab over all ranges when the 12 m window has < 300 points; log fallbacks | yes on dev |

---

## 3. Untested changes worth running (generalisability, dev-hell, efficiency)

Grouped; each with the cheapest test that settles it. ★ = expected to matter
most on an unknown map.

### 3.1 The decision run (blocks §1) ★
Dev-hell (15 sets × 40) with **both** refiners under the identical corrected
search (z-shift, stock weights, K 3, λ 0.3, fast stack): `gicp_v2` vs `v3`.
Rule: GICP ships if it loses no set on SR@fine and is within 0.5 on every
compound set; else point-to-plane. ~1 h at 4 workers. Log as H30.

### 3.2 Dynamic search grid from the map profile ★ (the "pre-compute for efficiency" idea, not yet built)
- Coarse-pass cell size from the map extent so the coarse grid stays ≈ 256²
  cells (`cell = max(1.0 m, extent/256)`), fine pass fixed at 0.25 m; N
  coarse candidates from the profile's alias count (`k_suggested`) and area.
  Test: 2×2 tile (35 M pts) and a 1×8 strip; time, RSS, SR.
- Padded FFT size bounded by memory: if the padded grid exceeds a budget,
  tile the coarse pass with overlap ≥ query extent. Test: same variants.
- `--profile-nms` / `--profile-k` (exist, never evaluated): core stress suite.

### 3.3 Search extent ★
Remove/raise the `min(L,W)/2.5` cap (item 2.2): dev + core suite with
half-extent 75 m (full 70 m scan) vs 39.4 m. More structure in the query
should cut aliases (the 22 m self-similarity is within 39 m; the 52 m block
period is not) — or add noise. Cheap, potentially the largest single
search-side gain we have never measured.

### 3.4 Yaw coarse-to-fine
120 headings × full correlation is the search's fixed cost. Coarse pass at
6° (60 headings) + ±3° fine around the top-N; the ICP schedule tolerates a
0.3 m / 3° init. Test: byte-identity of the chosen peak on dev, then dev-hell.

### 3.5 Robustness of the search itself (dev-hell is ~90 % search failures)
- **Per-scan band re-weighting**: when a band is nearly empty in the *scan*
  (ceiling loss, near-clip, sector occlusion) its vote is noise; scale each
  band's weight by the scan's occupied-cell count relative to the profile's
  expectation. Untested; aimed squarely at sets 03/06/10–15.
- **Alias prediction from the profile** (MAP_AGNOSTIC §2.3): when the top-2
  candidates are separated by ≈ a structural period, raise λ for that scan
  only. Untested; aimed at the 000014-type alias on a harder map.
- **Distinctiveness map** (§2.4) as a per-candidate prior. Untested.
- **Far-clip fallback** (H29 `fb_v1`: low far-range fraction → K 10, λ 0.3):
  +1–2 scans/set measured; run it through the core + harsh gates and adopt if
  +/−0 elsewhere.
- **Adaptive 7 bands + CV weights** on the stress suite (neutral on dev;
  sparse bands may be noisier under dropout, or the extra bands may help under
  ceiling loss — unknown).

### 3.6 Refinement
- **Hybrid refiner**: p2plane first; if its fitness ≥ τ, GICP polish from its
  pose with the 0.1 m stage only. Deferred by the council for lack of
  divergent failures on the core suite — dev-hell now has them (sets 04, 08
  GICP-better; 02, 07, 10–15 v2-better, pending §3.1). Test on dev-hell.
- **Post-ICP residual → match window** (§3.2 of MAP_AGNOSTIC): median
  along-ray residual after the first pass sets the second window; the one
  mechanism that would handle a sensor with a range bias without tuning.
- GICP crop {15, 20, 25} (H15 was p2plane-only); iteration logging (item 2.12).
- Voxel 0.06 re-test if the eval has many more scenarios (H14/H25: 488/449
  of 600, below the bar on n = 40).

### 3.7 Hedging (verdict B: build the instrument, adopt only on evidence)
`--dump-candidates` (pose, fft_pct, fitness for every candidate) + offline
evaluator over dev-hell's ~40 misses: does a gate exist that is net-positive
there and fires 0/40 on clean dev? H1's untuned gate lost 18.7 points; the
oracle says the truth is in the top-3 on clean dev, unknown on damaged scans.

### 3.8 GT-exact variants to build before trusting any of the above
`tools/make_variant_map.py` gets: `--rig-T` (non-identity `T_base_lidar`
written into calib, scans pre-transformed), `--roll-deg 3` (gravity), `--tile
1x8` (strip), `--room` (crop the dev map to one 20 × 20 m cell, scans placed
inside). Each answers one line of §2/§3 with exact GT.

### 3.9 Not worth re-running (measured dead — keep out of the write-up's "next")
Single-window GICP, GICP robust kernels, normal-space / band ICP weights,
3-DoF, symmetric ICP, y-bias, synthetic scans as validation, radius-capped
covariance neighbourhood, camera edge re-ranking as built in H2/H13.

---

## 4. Adversarial review (compressed) — decisions A and B

**A — which refiner.** *Advocate:* ship p2plane; dev-hell 13/15, GICP worst
of three on compound far-clip (43.5), robustness beats +0.007. *Skeptic:* the
dev-hell GICP arm ran with `band_weights new, band_z_shift False`
(`out/degraded-benchmark/dev-hell/*/gloc_gicp/*.meta.json`) — the retired
band hack; every GICP "collapse" there is an SR@fine gap, a search failure a
refiner cannot cause; the only same-search comparison (core suite) has GICP
≥ p2plane on 10/10 with +0/−0 hits; and GICP is now the faster file.
*Advocate rebuttal:* concedes the confound; what survives is that GICP has no
robust kernel and its wide stage slides on partial structure — real but
unquantified with the corrected search. *Arbitrator:* the dev-hell verdict is
dismantled as evidence; the decision is made by the §3.1 run, default
p2plane until then (bounded downside).

**B — hedging and bias.** *Advocate:* oracle@fine 1.000 at K 3 (H1) and
fundamental ambiguity on far-clip (H29) are where a second hypothesis pays;
bias is a measured map-frame offset, md5-gated is honest. *Skeptic:* H1's
gate scored 79.00; there is nothing on dev to tune a gate against after the
z-frame fix; ambiguity in H29 meant the search had *no* usable peak, so
hypothesis 2 is another wrong bay; an md5-gated GT-fitted constant is the
pattern the organiser warned about and 40 % of the grade reads the code.
*Advocate:* the gate can be chosen on dev-hell's misses with a zero-fire
constraint on clean dev; the bias is documented per-map calibration.
*Arbitrator:* hedging off; build the evaluator (§3.7) and adopt only on
evidence. Bias 0 by default; the constant stays as a named, documented,
md5-keyed calibration with its measurement in the write-up.

---

## 5. Order of work (if approved)

1. §3.1 decision run (H30). 2. §2 items 3, 4, 5, 14 (correctness on another
rig; all byte-identical on dev) and item 1 (normal cache) into the chosen
file. 3. §3.8 variants, then §3.3 and §3.2 (extent, dynamic grid) with the
strip/tile/room tests. 4. §2 items 6, 7, 13 (memory, RSS). 5. §3.5 search
robustness ideas on dev-hell, one at a time, each through the core gate.
6. §3.7 hedge evaluator. 7. Entry script `submit.py` (profile → workers →
pipeline → sidecar with time + RSS), no Dockerfile changes. 8. Write-up from
`reports/COMPLETE_STRATEGY_REPORT.md`.

Files: new `submit.py`, `tools/hedge_eval.py`; flags added to the chosen
pipeline file only; `tools/make_variant_map.py` options; docs
(`EXPERIMENTS.md` H30+, `PIPELINES.md`, `cmds.md`, the complete report).
Untouched: `baselines/`, `gloc_pipeline.py`, `gloc_pipeline_v2.py`,
`gloc_pipeline_gicp.py`, `docker/`.

---

## 6. Execution plan for §3 (approved 2026-09-17; copy of the plan file)

## The list

| # | idea | why it might matter | build | run | decision rule |
| --- | --- | --- | --- | --- | --- |
| 1 | **Variant suite** (already built: `rigT`, `roll3`, `room`, `strip`; script `out/h30/run_variants.sh`) | proves `--rig-calib`, `--gravity-align`, `--extent-cap`, `--workers auto` on GT-exact tests — the only evidence we can make for "another rig / a strip / a small room" | nothing new (strip needs item 2 first, see below) | `run_variants.sh gicp_v2 8`, ~15 min + strip | rigT/roll3 **off must fail** (pose wrong by T / tilt), **on within 0.01 of dev**; room and strip: SR reported, time and RSS logged |
| 2 | **Parent-side precompute** (cold-start fix, from H31) | today 8 workers each estimate the whole-map covariances/normals on a cold start: 8× the CPU, 2 GB per worker; on a 70 M-point strip that is ~4.5 GB × 8 = OOM | `_init_worker` waits; the parent computes cov/normals + map cache once before spawning (or worker 0 builds, others wait on the file); exact, cache file identical | 3-scan smoke + one cold dev run | cold s/scan ≈ warm + (one estimate)/40; single-process peak ≈ warm |
| 3 | **Extent cap** (`--extent-cap none` = the full 70 m scan instead of 39.4 m) | the one search parameter never varied; more structure per query = fewer aliases on the 22 m / 52 m repeats — or more noise. On a 40 m-wide greenhouse row the stock cap is 16 m | flag exists | dev (40) + core stress suite (10 tests) at `none` vs `min`, gicp_v2 fast stack; ~40 min | adopt `none` if dev ≥ −0.01 and core suite +/−0 or better in lost scenarios; else keep `min` and add `max` as the strip-map rule |
| 4 | **Dynamic coarse grid from the map** ("pre-compute for efficiency", §3.2) | on a 1 km map the 1.0 m coarse grid is 1000² cells per band per heading; choose the coarse cell from the map extent so the grid stays ≈ 256² (`cell = max(1.0, longest_extent/256)`), N candidates from the profile's alias count | `--coarse-cell auto` in both files (default 1.0 = today); `--coarse-to-fine` N unchanged | dev byte-identity (cell stays 1.0 there); `strip` (780 × 98 m) and `tile 2x2` at auto vs 1.0: time, RSS, SR | adopt if SR equal on dev and the strip, and search time on the strip ≤ 2× dev's |
| 5 | **Per-scan band re-weighting** (dev-hell's search misses: ceiling loss, near-clip, sector occlusion) | when a band is nearly empty in the *scan*, its correlation is noise; scale each band's weight by the scan's occupied-cell count relative to the profile's expectation (`w_b ← w_b · clip(occ_scan_b / occ_expected_b, 0.1, 1)`) | `--band-reweight scan` in both files (default off); needs per-band expected occupancy in the profile (`map_precompute.py` already has per-band occupancy) | dev identity when all bands present (should be ≈ byte-identical); dev-hell sets 03, 06, 10–15 | adopt if it recovers ≥ 2 of the 33 shared misses and loses none on the core suite |
| 6 | **Far-clip fallback** (H29 `fb_v1`: detect a scan whose far-range fraction is low → K 10, λ 0.3) | far clipping is the dominant failure family for every method (05: 56.7, 13: 54.7); H29 measured +1–2 scans/set | port the detector + lever as `--farclip-fallback` (default off) into gicp_v2 | core + harsh stress gates, then dev-hell 05/13 | adopt if +/−0 on the gates and ≥ +1 scan on 05/13 |
| 7 | **Hedging evaluator** (verdict B: instrument first, adopt only on evidence) | the scorer pays for weight on a second hypothesis exactly where the search is ambiguous; H1's untuned gate lost 18.7 points, so any rule must be chosen on data with misses | `--dump-candidates` (pose, fft_pct, fitness per candidate, into the sidecar) + `tools/hedge_eval.py` (replays a weight rule over dumped candidates and scores it) | dump on dev + dev-hell (600 scans, 33 misses), evaluate rules offline (no re-runs) | adopt a rule only if net-positive on dev-hell **and** fires 0/40 on clean dev |
| 8 | **v3 with the `0.3,0.1` schedule on dev-hell** | completes the H30 table (v3 ran at match 0.1; its 18–21 mm on found compound scans is the one-cell-off slip) | nothing | one lane, ~15 min | informational; does not change the refiner decision unless v3 beats GICP on ≥ 8 sets |
| 9 | **`--profile-nms` / `--profile-k`, derived 7 bands + CV weights under damage** | neutral on dev; untested where they could matter | flags exist | core suite, 4 configs | adopt only on +/−0 or better |
| 10 | **Yaw coarse-to-fine** (60 headings coarse, ±3° fine around the top-N) | halves the search's fixed cost; the 0.3 m schedule tolerates a 3° init | `--yaw-coarse-deg 6` in the c2f search | dev byte-identity of the chosen peak, then time | adopt if identical poses on dev and dev-hell SR unchanged |
| 11 | **Alias prediction from the profile** (§3.5) | when the top-2 candidates are separated by ≈ a structural period (22.2 / 10.2 m on dev; profile `periods_x/y_m`), the scan is in the known alias mode — raise λ (e.g. 3) for that scan only, which H22 showed recovers aliases without the compound-set cost of a global λ 3 | `--alias-lambda 3` (default off): if |Δ between rank 0 and rank 1| matches a profile period within ±1.5 m, use the boosted λ for that scan | dev identity when it never fires; core + harsh suites; dev-hell | adopt if the harsh suite gains ≥ the λ 3 recoveries with ≤ 1 loss |
| 12 | **Distinctiveness map as a prior** (§3.5, MAP_AGNOSTIC §2.4) | per 5 m block, how unique the block's BEV is against the whole map (second-best-match ratio); a candidate in a low-distinctiveness block deserves a heavier fitness weight | `map_precompute.py`: block distinctiveness grid (one FFT per block per band, minutes per map); pipeline: `--distinct-lambda` scales λ per candidate by the block's ambiguity | dev-hell alias sets (02, 10, 11, 15) | adopt if it recovers misses that 11 does not |
| 13 | **Adaptive 7 bands + CV weights under damage** (§3.5) | neutral on dev; under ceiling loss the extra ceiling-side bands may help, under dropout the sparse bands may hurt | flags exist | core suite, 2 configs (`--profile-bands auto --band-weights profile`, `stock + profile`) | adopt only on +/−0 or better |
| 14 | **Hybrid refiner** (§3.6): p2plane first, GICP 0.1 m polish only if p2plane's fitness ≥ τ | H30 gives divergent sets now (04/08 GICP-better by accuracy; none by SR) — the expected gain is small since GICP already wins 14/15; kept for completeness | `--refine hybrid` in gicp_v2 (p2plane needs normals: reuse the v3 cache) | dev-hell | adopt only if it beats plain GICP on ≥ 8 sets |
| 15 | **Post-ICP residual → match window** (§3.6, MAP_AGNOSTIC §3.2) | the one mechanism that handles a sensor with a range bias without tuning: after stage 1, the median signed along-ray residual estimates the bias and its spread sets stage 2's window (`clip(3·MAD, 0.1, 0.5)`) | `--match-from-residual` (default off), applied only when stage-1 fitness is high | dev identity-ish (window should come out ≈ 0.1); the `range-noise` and `range-clip` stress tests; a GT-exact variant with a +30 mm range bias (`make_variant_map.py --range-bias`) | adopt if the range-bias variant recovers to dev accuracy and dev is within 0.005 |
| 16 | **GICP crop sweep {15, 20, 25}** (§3.6; H15 was p2plane-only) and per-candidate iteration logging | 25 m was inherited from p2plane; GICP's covariances may need less context (cheaper) or more | none (flags exist); log open3d iteration count is not exposed — skip logging | 3 dev runs | keep 25 unless a smaller crop ties within 0.005 |
| 17 | **Voxel 0.06 re-test** (§3.6) | 449/600 on n = 40; a larger n could resolve a 0.08 mm effect | none | only if the eval set turns out large; otherwise skip | pre-registered bar 550/600 |
| 18 | **Padded-FFT memory bound / tiled coarse pass** (§3.2) | a > 4 km side map makes even the coarse grid large; tile the coarse pass with overlap ≥ the query extent | `--coarse-tile-m` (default off) | only the strip/tile variants; measure RSS | adopt if RSS stays under the auto-worker model on the strip |

Not on the list (measured dead, `docs/SUBMISSION_PLAN.md` §3.9): single-window
GICP, GICP robust kernels, hand-written solver variants, y-bias, synthetic
scans as validation, radius-capped covariances, camera re-ranking as built.

## Order of work

**Phase A — build (no experiments; 3-scan smokes only), in this order:**
2 (parent precompute) → 4 (`--coarse-cell auto`) → 5 (`--band-reweight scan`
+ profile field) → 6 (`--farclip-fallback` port) → 7 (`--dump-candidates` +
`tools/hedge_eval.py`) → 11 (`--alias-lambda`) → 15 (`--match-from-residual`
+ `--range-bias` variant) → 10 (`--yaw-coarse-deg`) → 12 (distinctiveness
grid) → 14 (`--refine hybrid`) → 18 (`--coarse-tile-m`). All default off;
each smoke-checked for crash and byte-identity when off. Two sessions.

**Phase B — runs, each on its own approval, in this order:** 1 (variants,
incl. strip once 2 exists) → 3 (extent cap) → 4 (dynamic grid on strip/tile)
→ 8 (v3 schedule, cheap) → 5 (band re-weighting) → 6 (far-clip gates) → 11
(alias λ) → 15 (residual window + range-bias variant) → 7 (hedge dump +
offline evaluation) → 13, 9 (profile bands/weights/nms/k on the core suite)
→ 16 (GICP crop) → 12, 14, 10, 18 → 17 only if the eval set is large.

Every run: `docs/EXPERIMENTS.md` H32+ entry with the decision rule stated
before the numbers, `docs/PIPELINES.md` row, `reports/COMPLETE_STRATEGY_REPORT.md`
decision record; adopted flags go into the production command in
`reports/PIPELINE_GICP_V2.md` §0.

## Files

- edit (flags, default off): `tools/gloc_pipeline_gicp_v2.py`,
  `tools/gloc_pipeline_v3.py`; `tools/map_precompute.py` (expected per-band
  occupancy is already computed — expose it under a stable key).
- new: `tools/hedge_eval.py`; `out/h30/run_extent.sh`, `run_reweight.sh`
  (lane scripts like `run_devhell.sh`).
- untouched: `baselines/`, `gloc_pipeline.py`, `gloc_pipeline_v2.py`,
  `gloc_pipeline_gicp.py`, `docker/`.

## Verification

- Phase A: pyflakes clean; 3-scan smoke: every new flag off ≡ current
  output; parent precompute: cache file byte-identical to the worker-built
  one.
- Phase B: each item's decision rule above; disk check before the strip
  (`df`, ≥ 4 GB free: the strip's caches are 1.7 GB each) and memory check
  (`free -g`, `--workers auto`).
