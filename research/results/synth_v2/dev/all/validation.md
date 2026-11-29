## synthetic validation — dev-40, half=all (n=40, seed=20260917)

### tier 1 — per beam (real vs v2)

| metric | value | gate | verdict |
|---|---|---|---|
| median \|Δr\| (m) | 0.0439 | ≤ 0.03 | FAIL |
| RMSE (m) | 6.9516 | — | |
| p90 \|Δr\| (m) | 8.7328 | — | |
| frac \|Δr\| > 0.5 m | 0.2029 | ≤ 3 % | FAIL |
| hit/miss disagree (of 57,600) | 0.0123 | ≤ 2 % | PASS |
| hit/hit pairs | 2266866 | | |
| real-only / synth-only | 20216 / 8012 | | |
| median \|Δr\| by range | <5 0.0368 ; 5-15 0.0480 ; 15-40 0.0489 ; >40 1.1190 | | |
| median \|Δr\| by ring | r0-7 0.0443 ; r8-15 0.0556 ; r16-23 0.0468 ; r24-31 0.0350 | | |

### tier 2 — per scan

| metric | value | gate | verdict |
|---|---|---|---|
| points/scan real vs synth | 57208.8 vs 56871.9 (-0.58 %) | ±1.5 % | PASS |
| frac(r<5.3) real vs synth | 0.3956 vs 0.4613 (diff +0.0657) | ±0.02 for ≥18/20 | FAIL |
| n within ±0.02 | 7/20 | ≥18/20 | |
| F-score@5cm | 0.678 | ≥ 0.85 | FAIL |
| range JSD | 0.1025 | — | |
| Chamfer real→synth / synth→real (m) | 0.098 / 0.200 | — | |

### tier 3 — ICP at GT (production params)

| metric | real | synth | gate | verdict |
|---|---|---|---|---|
| e_t@GT median (m) | 0.0033 | 0.0043 | — | |
| e_t@GT median bias-corr (m) | 0.0013 | 0.0029 | — | |
| ratio real(corr)/synth | 0.457 | | [0.5, 2.0] | FAIL |
| fitted x-bias (m) | +0.0030 | -0.0042 | control (synth ≈ 0) | |
| fitness median | 0.8969 | 0.9253 | — | |
| fitness paired \|Δ\| mean | 0.0324 | | ≤ 0.02 | FAIL |
| fitness paired \|Δ\| ≤ 0.03 | 0.525 | | ≥ 18/20 | FAIL |
| inlier RMSE median (m) | 0.0431 | 0.0461 | — | |

### tier 4 — end to end (existing submissions)

| metric | real | synth | gate | verdict |
|---|---|---|---|---|
| SR@fine | 1.000 | 0.850 | equal | FAIL |
| e_t median (m) | 0.0034 | 0.0053 | — | |
| e_t mean (m) | 0.0032 | 3.8879 | — | |
| mean ratio synth/real | 1198.732 | | ≤ 1.5 | FAIL |
| p (synth worse, one-sided) | 0.0000 | | < 0.05 | PASS |
| |dx|/|dy| mean (m) | 0.0030/0.0009 | 3.5520/0.6795 | — | |

### old renderer (tiers 1-2, for comparison)

| metric | old renderer |
|---|---|
| median \|Δr\| (m) | 0.3199 |
| frac \|Δr\| > 0.5 m | 0.4193 |
| hit/miss disagree (of 57,600) | 0.5234 |
| points diff | -1.08 % |
| frac(r<5.3) diff | +0.0237 |
| F-score@5cm | 0.283 |
