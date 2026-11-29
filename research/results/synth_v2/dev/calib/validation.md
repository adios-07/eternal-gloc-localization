## synthetic validation — dev-40, half=calib (n=20, seed=20260917)

### tier 1 — per beam (real vs v2)

| metric | value | gate | verdict |
|---|---|---|---|
| median \|Δr\| (m) | 0.0433 | ≤ 0.03 | FAIL |
| RMSE (m) | 6.7606 | — | |
| p90 \|Δr\| (m) | 8.2589 | — | |
| frac \|Δr\| > 0.5 m | 0.1990 | ≤ 3 % | FAIL |
| hit/miss disagree (of 57,600) | 0.0136 | ≤ 2 % | PASS |
| hit/hit pairs | 1131905 | | |
| real-only / synth-only | 9829 / 5833 | | |
| median \|Δr\| by range | <5 0.0365 ; 5-15 0.0458 ; 15-40 0.0497 ; >40 0.9689 | | |
| median \|Δr\| by ring | r0-7 0.0439 ; r8-15 0.0545 ; r16-23 0.0460 ; r24-31 0.0346 | | |

### tier 2 — per scan

| metric | value | gate | verdict |
|---|---|---|---|
| points/scan real vs synth | 57118.6 vs 56886.9 (-0.38 %) | ±1.5 % | PASS |
| frac(r<5.3) real vs synth | 0.3974 vs 0.4623 (diff +0.0650) | ±0.02 for ≥18/20 | FAIL |
| n within ±0.02 | 4/20 | ≥18/20 | |
| F-score@5cm | 0.682 | ≥ 0.85 | FAIL |
| range JSD | 0.1013 | — | |
| Chamfer real→synth / synth→real (m) | 0.093 / 0.192 | — | |

### tier 3 — ICP at GT (production params)

| metric | real | synth | gate | verdict |
|---|---|---|---|---|
| e_t@GT median (m) | 0.0035 | 0.0037 | — | |
| e_t@GT median bias-corr (m) | 0.0012 | 0.0030 | — | |
| ratio real(corr)/synth | 0.411 | | [0.5, 2.0] | FAIL |
| fitted x-bias (m) | +0.0031 | -0.0039 | control (synth ≈ 0) | |
| fitness median | 0.9060 | 0.9309 | — | |
| fitness paired \|Δ\| mean | 0.0306 | | ≤ 0.02 | FAIL |
| fitness paired \|Δ\| ≤ 0.03 | 0.550 | | ≥ 18/20 | FAIL |
| inlier RMSE median (m) | 0.0432 | 0.0461 | — | |

### tier 4 — end to end (existing submissions)

| metric | real | synth | gate | verdict |
|---|---|---|---|---|
| SR@fine | 1.000 | 0.850 | equal | FAIL |
| e_t median (m) | 0.0035 | 0.0049 | — | |
| e_t mean (m) | 0.0034 | 3.9783 | — | |
| mean ratio synth/real | 1180.114 | | ≤ 1.5 | FAIL |
| p (synth worse, one-sided) | 0.0096 | | < 0.05 | PASS |
| |dx|/|dy| mean (m) | 0.0032/0.0008 | 3.9362/0.2106 | — | |

### old renderer (tiers 1-2, for comparison)

| metric | old renderer |
|---|---|
| median \|Δr\| (m) | 0.3033 |
| frac \|Δr\| > 0.5 m | 0.4130 |
| hit/miss disagree (of 57,600) | 0.5304 |
| points diff | -1.50 % |
| frac(r<5.3) diff | +0.0186 |
| F-score@5cm | 0.285 |
