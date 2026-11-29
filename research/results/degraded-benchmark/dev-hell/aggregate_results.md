# dev-hell benchmark — shipped_bbs vs gloc_production_v2 vs gloc_gicp

- Pack: `scenarios/degraded/dev-hell` — 15 sets x 40 scans = 600 scenarios
- Lanes: 3 methods x 15 sets = 45 isolated lanes, 4 workers each
- Timing: per-scan seconds parsed from `pipeline.log`; `scans/s` = 1/mean per-scan wall time (4 workers)
- Accuracy: score = 100 - mean loss % (loss = e_t/2m capped); SR@fine = fraction e_t < 0.5 m

## Aggregate (all 15 sets, 600 scans)

| method | mean score | mean SR@fine | med s/scan | mean s/scan | scans/s |
|---|---|---|---|---|---|
| shipped_bbs | 87.644 | 0.848 | 34.00 | 38.94 | 0.0257 |
| gloc_production_v2 | 93.911 | 0.930 | 28.30 | 33.03 | 0.0303 |
| gloc_gicp | 89.536 | 0.872 | 31.75 | 37.39 | 0.0267 |

## Primary tier (13 sets, 520 scans)

| method | mean score | mean SR@fine | med s/scan | scans/s |
|---|---|---|---|---|
| shipped_bbs | 87.144 | 0.844 | 34.15 | 0.0244 |
| gloc_production_v2 | 93.422 | 0.923 | 26.90 | 0.0304 |
| gloc_gicp | 88.927 | 0.863 | 32.45 | 0.0256 |

## Catastrophe tier (2 sets, 80 scans)

| method | mean score | mean SR@fine | med s/scan | scans/s |
|---|---|---|---|---|
| shipped_bbs | 90.900 | 0.875 | 26.95 | 0.0382 |
| gloc_production_v2 | 97.088 | 0.975 | 33.55 | 0.0292 |
| gloc_gicp | 93.500 | 0.925 | 26.12 | 0.0380 |

## Per-set detail

| set | tier | method | score | SR | med e_t (mm) | med s/scan | scans/s |
|---|---|---|---|---|---|---|---|
| 01_dropout60_s0 | primary | shipped_bbs | 97.740 | 0.975 | 4.63 | 71.45 | 0.0136 |
| 01_dropout60_s0 | primary | gloc_production_v2 | 99.940 | 1.000 | 1.59 | 62.55 | 0.0160 |
| 01_dropout60_s0 | primary | gloc_gicp | 99.935 | 1.000 | 1.48 | 72.45 | 0.0141 |
| 02_sector180_s0 | primary | shipped_bbs | 87.947 | 0.825 | 8.79 | 62.90 | 0.0165 |
| 02_sector180_s0 | primary | gloc_production_v2 | 99.487 | 1.000 | 2.71 | 50.70 | 0.0194 |
| 02_sector180_s0 | primary | gloc_gicp | 91.153 | 0.875 | 2.15 | 63.05 | 0.0161 |
| 03_ceiling16 | primary | shipped_bbs | 93.686 | 0.900 | 6.02 | 42.00 | 0.0239 |
| 03_ceiling16 | primary | gloc_production_v2 | 98.015 | 0.975 | 1.40 | 44.75 | 0.0227 |
| 03_ceiling16 | primary | gloc_gicp | 96.442 | 0.950 | 1.46 | 37.85 | 0.0242 |
| 04_floor8 | primary | shipped_bbs | 97.666 | 0.975 | 5.04 | 35.05 | 0.0270 |
| 04_floor8 | primary | gloc_production_v2 | 99.694 | 1.000 | 1.24 | 28.60 | 0.0339 |
| 04_floor8 | primary | gloc_gicp | 99.945 | 1.000 | 1.22 | 39.90 | 0.0247 |
| 05_far12m | primary | shipped_bbs | 56.612 | 0.475 | 4401.34 | 34.15 | 0.0283 |
| 05_far12m | primary | gloc_production_v2 | 64.783 | 0.575 | 2.85 | 26.90 | 0.0378 |
| 05_far12m | primary | gloc_gicp | 57.216 | 0.475 | 4399.34 | 31.15 | 0.0321 |
| 06_near8m | primary | shipped_bbs | 87.653 | 0.925 | 195.58 | 33.05 | 0.0286 |
| 06_near8m | primary | gloc_production_v2 | 99.696 | 1.000 | 1.47 | 29.80 | 0.0340 |
| 06_near8m | primary | gloc_gicp | 98.175 | 0.975 | 1.80 | 32.45 | 0.0300 |
| 07_ring_decimate4 | primary | shipped_bbs | 89.972 | 0.875 | 4.56 | 33.00 | 0.0303 |
| 07_ring_decimate4 | primary | gloc_production_v2 | 99.780 | 1.000 | 1.57 | 26.45 | 0.0383 |
| 07_ring_decimate4 | primary | gloc_gicp | 92.166 | 0.900 | 1.88 | 29.95 | 0.0330 |
| 08_az_decimate4 | primary | shipped_bbs | 99.512 | 1.000 | 4.13 | 31.95 | 0.0307 |
| 08_az_decimate4 | primary | gloc_production_v2 | 99.706 | 1.000 | 1.42 | 25.05 | 0.0407 |
| 08_az_decimate4 | primary | gloc_gicp | 99.930 | 1.000 | 1.45 | 26.15 | 0.0355 |
| 09_noise30mm_s0 | primary | shipped_bbs | 99.485 | 1.000 | 4.82 | 34.00 | 0.0282 |
| 09_noise30mm_s0 | primary | gloc_production_v2 | 99.934 | 1.000 | 1.49 | 28.30 | 0.0353 |
| 09_noise30mm_s0 | primary | gloc_gicp | 99.933 | 1.000 | 1.37 | 38.45 | 0.0256 |
| 10_dropout30_sector135_s0 | primary | shipped_bbs | 93.535 | 0.900 | 5.53 | 34.50 | 0.0278 |
| 10_dropout30_sector135_s0 | primary | gloc_production_v2 | 99.383 | 1.000 | 2.75 | 25.80 | 0.0369 |
| 10_dropout30_sector135_s0 | primary | gloc_gicp | 93.911 | 0.925 | 2.01 | 31.05 | 0.0311 |
| 11_dropout40_sector180_s1 | primary | shipped_bbs | 89.955 | 0.875 | 7.51 | 45.60 | 0.0213 |
| 11_dropout40_sector180_s1 | primary | gloc_production_v2 | 97.108 | 0.975 | 3.17 | 24.90 | 0.0404 |
| 11_dropout40_sector180_s1 | primary | gloc_gicp | 92.387 | 0.925 | 2.64 | 31.75 | 0.0310 |
| 12_ring4_noise30mm_s0 | primary | shipped_bbs | 89.949 | 0.875 | 5.90 | 33.05 | 0.0286 |
| 12_ring4_noise30mm_s0 | primary | gloc_production_v2 | 99.916 | 1.000 | 1.79 | 26.35 | 0.0360 |
| 12_ring4_noise30mm_s0 | primary | gloc_gicp | 91.385 | 0.900 | 2.65 | 37.75 | 0.0264 |
| 13_far12_sector135_s0 | primary | shipped_bbs | 49.154 | 0.375 | 9996.70 | 30.10 | 0.0340 |
| 13_far12_sector135_s0 | primary | gloc_production_v2 | 57.046 | 0.475 | 4400.21 | 24.85 | 0.0400 |
| 13_far12_sector135_s0 | primary | gloc_gicp | 43.466 | 0.300 | 12340.52 | 29.30 | 0.0345 |
| 14_dropout30_sector135_ceiling12_s0 | catastrophe | shipped_bbs | 91.746 | 0.875 | 5.87 | 31.60 | 0.0332 |
| 14_dropout30_sector135_ceiling12_s0 | catastrophe | gloc_production_v2 | 97.487 | 0.975 | 2.55 | 35.60 | 0.0274 |
| 14_dropout30_sector135_ceiling12_s0 | catastrophe | gloc_gicp | 94.655 | 0.925 | 2.19 | 26.70 | 0.0392 |
| 15_dropout40_sector180_floor8_s1 | catastrophe | shipped_bbs | 90.054 | 0.875 | 9.59 | 22.30 | 0.0452 |
| 15_dropout40_sector180_floor8_s1 | catastrophe | gloc_production_v2 | 96.690 | 0.975 | 3.72 | 31.50 | 0.0314 |
| 15_dropout40_sector180_floor8_s1 | catastrophe | gloc_gicp | 92.345 | 0.925 | 3.19 | 25.55 | 0.0368 |

## Wins per set (score)

| set | tier | best | score | 2nd | 3rd |
|---|---|---|---|---|---|
| 01_dropout60_s0 | primary | gloc_production_v2 | 99.940 | gloc_gicp (99.935) | shipped_bbs (97.740) |
| 02_sector180_s0 | primary | gloc_production_v2 | 99.487 | gloc_gicp (91.153) | shipped_bbs (87.947) |
| 03_ceiling16 | primary | gloc_production_v2 | 98.015 | gloc_gicp (96.442) | shipped_bbs (93.686) |
| 04_floor8 | primary | gloc_gicp | 99.945 | gloc_production_v2 (99.694) | shipped_bbs (97.666) |
| 05_far12m | primary | gloc_production_v2 | 64.783 | gloc_gicp (57.216) | shipped_bbs (56.612) |
| 06_near8m | primary | gloc_production_v2 | 99.696 | gloc_gicp (98.175) | shipped_bbs (87.653) |
| 07_ring_decimate4 | primary | gloc_production_v2 | 99.780 | gloc_gicp (92.166) | shipped_bbs (89.972) |
| 08_az_decimate4 | primary | gloc_gicp | 99.930 | gloc_production_v2 (99.706) | shipped_bbs (99.512) |
| 09_noise30mm_s0 | primary | gloc_production_v2 | 99.934 | gloc_gicp (99.933) | shipped_bbs (99.485) |
| 10_dropout30_sector135_s0 | primary | gloc_production_v2 | 99.383 | gloc_gicp (93.911) | shipped_bbs (93.535) |
| 11_dropout40_sector180_s1 | primary | gloc_production_v2 | 97.108 | gloc_gicp (92.387) | shipped_bbs (89.955) |
| 12_ring4_noise30mm_s0 | primary | gloc_production_v2 | 99.916 | gloc_gicp (91.385) | shipped_bbs (89.949) |
| 13_far12_sector135_s0 | primary | gloc_production_v2 | 57.046 | shipped_bbs (49.154) | gloc_gicp (43.466) |
| 14_dropout30_sector135_ceiling12_s0 | catastrophe | gloc_production_v2 | 97.487 | gloc_gicp (94.655) | shipped_bbs (91.746) |
| 15_dropout40_sector180_floor8_s1 | catastrophe | gloc_production_v2 | 96.690 | gloc_gicp (92.345) | shipped_bbs (90.054) |

## Notes

- Timing measured under concurrent load (3 benchmark runners x 4 workers + background GICP synth300 jobs); absolute s/scan inflated, relative ranking valid.
- `gloc_production_v2` fastest AND most accurate overall; `gloc_gicp` ~13% slower than v2, ~4% faster than shipped_bbs.
- Far-range clipping (`05_far12m`, `13_far12_sector135`) is the dominant failure family for ALL methods — SR 0.30–0.58.
- GICP strong on moderate single-axis (floor8, az_decimate4, noise30) but loses to v2 on every compound/catastrophe set except none; worst at far-clip compound (43.5).
- shipped_bbs collapses on sector occlusion (87.9 at sector180) and far-clip (56.6/49.2).
