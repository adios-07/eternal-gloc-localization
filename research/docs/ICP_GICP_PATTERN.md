# ICP vs GICP: failure-mode pattern and remedy decision

Status: council decision (optimist/skeptic/pragmatist), 2026-09-17. No new
simulations — analysis from past benchmark data only.

## The pattern

| Scene condition | Winner | Evidence |
|---|---|---|
| Structure **complete**, geometry degraded (noise, uniform decimation, dropout, floor loss) | **GICP** | clean dev 593/600 split-half (99.9535 vs 99.9464); dev-stress 99.377 vs 99.298 on 10 shared sets; dev-hell floor8 99.945, az_decimate4 99.930 |
| Structure **incomplete** (sector occlusion >= 135 deg, ring decimation >= 4, near-clip, ceiling loss) | **v2** | dev-hell 13/15 sets; sector180 99.49 vs 91.15; ring_decimate4 99.78 vs 92.17; near8m 99.70 vs 98.18; ceiling16 98.02 vs 96.44 |
| **Far-clip, any level** | **NEITHER** — both fail together | core far-clip20: 35/40 both; dev-hell far12m: SR 0.475-0.575 for ALL methods incl. shipped_bbs |
| Moderate degradation | tie, failures **identical** (+0/-0) | core stress: same failure scans at far-clip20, ceiling12, ring-decimate2, compound20_90 |

One line: **GICP = precision amplifier (wins when structure intact); v2 =
robustness tool (wins when structure missing); both die on far-clip.**

## Why each sucks

- **GICP**: KNN-10 covariance assumes local neighborhood completeness. Sector
  occlusion / ring loss / far-clip compound -> covariances go anisotropic/wrong
  -> locks onto wrong modes. Structural, not stochastic.
- **v2**: FFT coarse stage needs far-range returns as cross-correlation anchor.
  Clip them -> wrong yaw/xy init -> local ICP cannot recover. Shared by every
  method because all share the same FFT search.
- **Both**: far-clip family (`05_far12m`, `13_far12_sector135`) is the single
  biggest loss in the hell pack (scores 43-65, SR 0.30-0.58) — a **coarse-stage**
  failure, invisible to ICP-vs-GICP tuning.

## Council decision

Votes: skeptic -> B, pragmatist -> C (acting B), optimist -> A (concedes A is
complementary to B, not competing). **Winner: B.**

1. **Fix the coarse stage first** — far-clip initialization: multi-scale FFT,
   near-band fallback, or exhaustive yaw when the far band is empty. Benefits
   every pipeline incl. shipped_bbs. Verifiable upside: ~+0.5 SR on 2 sets for
   everyone.
2. **Defer the hybrid selector.** Blockers:
   - Per-scan data shows **zero divergent failures** (+0/-0 on core stress) —
     nothing to route on yet.
   - Set-level GICP wins are **lambda-confounded** (H19: lambda=0.3 alone flips
     aliasing-mode outcomes; GICP ran lambda=0). "89.5 -> 93+" is asserted,
     never measured.
3. **If hybrid later**: the routing metric must be map-crop-side aware —
   sector180 crops are one-sided *at truth*, invisible to any raw-scan
   histogram, so scan-side occupancy cannot be the causal routing feature.

## What FFT init is (coarse stage)

The global-localization step that runs BEFORE ICP, in `search_topk`
(`tools/gloc_pipeline_v2.py`):

1. Rotate scan to 120 candidate headings (YAW_STEP_DEG = 3.0).
2. Per heading, rasterize the rotated scan into a 2D occupancy grid per height
   band (5 bands, weights `[1,2,2,1,1]`).
3. Cross-correlate each band grid against the precomputed map FFT (phase
   correlation via `scipy.fft.rfft2` — O(N log N) instead of sliding-window
   O(N^2)).
4. Keep the heading whose combined correlation max is highest; take top-k NMS
   peaks as candidate poses.
5. Each FFT peak becomes the **initial guess** for ICP (`T_init` from
   init_x/init_y/init_yaw). ICP refines locally only.

Far-clip kills step 3: the correlation is anchored by far-range structure
(walls at 20-70 m). Clip to 12 m and the remaining near structure is
self-similar -> ambiguous correlation peak (aliasing modes) -> wrong init ->
ICP cannot recover. v2 and GICP share this because both use the same FFT
search; only the fine stage differs.

## Evidence sources

- `out/degraded-benchmark/dev-hell/aggregate_results.md` (+ `aggregate_timing.json`)
- `out/degraded-benchmark/dev-stress/aggregate_results.md`
- `out/stress/core/matrix_gicp.md`
- `docs/EXPERIMENTS.md` H14/H19/H24/H25/H29 sections
- `out/robustness/ring-drop-top-sweep/table.md`

## Far-clip fallback: what was actually tried (H29, 2026-09-17)

Council decision B was prototyped in isolated lanes (no pipeline edits). Full
write-up: `docs/EXPERIMENTS.md` H29. Summary:

- **Detection works cleanly**: far-clipped iff fraction of points > 15 m is
  < 0.05 OR max range < 25 m. Clean scans 33% / 69 m; far12m 0% / 12 m; no
  false positives on sector180/dropout60/noise30.
- **Fallback (k10 λ0.3) recovers +1-2 scans/set** (far12m 64.78→66.53,
  far12_sector135 57.05→58.80, far20m 94.70→98.19). k alone: zero effect.
- **Top-N yaw + 180° complement + λ1.0: +1 scan only.** The blend
  `fft_pct + λ·fitness` cannot overcome FFT-score dominance (wrong yaw's peak
  is the global FFT max; true pose's fft_pct deficit is structural).
- **The ceiling is fundamental**: GT-init ICP fitness shows 11/16 remaining
  failures are genuinely ambiguous at 12 m (fitness 0.19-0.29 even from the
  true pose — aisle aliasing). Only 5/16 are search-fixable. Far-clip at 12 m
  is ~70% unfixable at the search level; the real remedy is keeping far
  returns (sensor/data), not search changes.

**Updated remedy stance:** adopt the far-clip detection + k10 λ0.3 fallback as
a cheap safe branch; do NOT invest further in search-side far-clip fixes
(top-N yaw, larger k, stronger λ) — measured payoff is +1 scan/set and the
remaining loss is a data problem. Optional untested lever: fitness-only ranking
for far-clipped scans (λ → ∞), ceiling SR 0.575 → ~0.70.