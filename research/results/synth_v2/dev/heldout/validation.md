## synthetic validation — dev-40, half=heldout (n=20, seed=20260917)

### tier 1 — per beam (real vs v2)

| metric | value | gate | verdict |
|---|---|---|---|
| median \|Δr\| (m) | 0.0445 | ≤ 0.03 | FAIL |
| RMSE (m) | 7.1369 | — | |
| p90 \|Δr\| (m) | 9.2592 | — | |
| frac \|Δr\| > 0.5 m | 0.2068 | ≤ 3 % | FAIL |
| hit/miss disagree (of 57,600) | 0.0109 | ≤ 2 % | PASS |
| hit/hit pairs | 1134961 | | |
| real-only / synth-only | 10387 / 2179 | | |
| median \|Δr\| by range | <5 0.0371 ; 5-15 0.0505 ; 15-40 0.0481 ; >40 1.2583 | | |
| median \|Δr\| by ring | r0-7 0.0446 ; r8-15 0.0566 ; r16-23 0.0476 ; r24-31 0.0353 | | |

### tier 2 — per scan

| metric | value | gate | verdict |
|---|---|---|---|
| points/scan real vs synth | 57299.1 vs 56857.0 (-0.77 %) | ±1.5 % | PASS |
| frac(r<5.3) real vs synth | 0.3939 vs 0.4603 (diff +0.0664) | ±0.02 for ≥18/20 | FAIL |
| n within ±0.02 | 3/20 | ≥18/20 | |
| F-score@5cm | 0.673 | ≥ 0.85 | FAIL |
| range JSD | 0.1037 | — | |
| Chamfer real→synth / synth→real (m) | 0.102 / 0.208 | — | |

### tier 3 — ICP at GT (production params)

| metric | real | synth | gate | verdict |
|---|---|---|---|---|
| e_t@GT median (m) | 0.0033 | 0.0045 | — | |
| e_t@GT median bias-corr (m) | 0.0015 | 0.0027 | — | |
| ratio real(corr)/synth | 0.581 | | [0.5, 2.0] | PASS |
| fitted x-bias (m) | +0.0028 | -0.0044 | control (synth ≈ 0) | |
| fitness median | 0.8889 | 0.9218 | — | |
| fitness paired \|Δ\| mean | 0.0342 | | ≤ 0.02 | FAIL |
| fitness paired \|Δ\| ≤ 0.03 | 0.500 | | ≥ 18/20 | FAIL |
| inlier RMSE median (m) | 0.0430 | 0.0461 | — | |

### tier 4 — end to end (existing submissions)

| metric | real | synth | gate | verdict |
|---|---|---|---|---|
| SR@fine | 1.000 | 0.850 | equal | FAIL |
| e_t median (m) | 0.0034 | 0.0061 | — | |
| e_t mean (m) | 0.0031 | 3.7975 | — | |
| mean ratio synth/real | 1218.877 | | ≤ 1.5 | FAIL |
| p (synth worse, one-sided) | 0.0000 | | < 0.05 | PASS |
| |dx|/|dy| mean (m) | 0.0028/0.0011 | 3.1679/1.1484 | — | |

### old renderer (tiers 1-2, for comparison)

| metric | old renderer |
|---|---|
| median \|Δr\| (m) | 0.3355 |
| frac \|Δr\| > 0.5 m | 0.4254 |
| hit/miss disagree (of 57,600) | 0.5164 |
| points diff | -0.67 % |
| frac(r<5.3) diff | +0.0288 |
| F-score@5cm | 0.280 |
