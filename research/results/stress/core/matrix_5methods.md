| test | level | shipped_bbs | gloc_v2 | gloc_gicp | v3_final | gicp_v2_final |
| --- | --- | --- | --- | --- | --- | --- |
| 1 random-dropout | 0.30 s0 | 39/40 97.74 (+0/−1) | 40/40 99.94 | 40/40 99.95 | 40/40 99.88 | 40/40 99.91 |
| 2 sector-occlusion | 90 s0 | 38/40 95.95 (+0/−1) | 39/40 98.07 | 39/40 98.18 | 39/40 97.80 | 40/40 99.89 (+1/−0) |
| 3 ceiling-loss | 12 | 39/40 98.96 (+2/−1) | 38/40 96.28 | 38/40 96.45 | 40/40 99.71 (+2/−0) | 39/40 98.15 (+2/−1) |
| 4 floor-loss | 4 | 39/40 97.72 (+0/−1) | 40/40 99.95 | 40/40 99.95 | — | — |
| 5 far-clip | 20 | 37/40 93.57 (+2/−0) | 35/40 89.70 | 35/40 89.71 | 39/40 98.13 (+4/−0) | 36/40 92.16 (+3/−2) |
| 6 near-clip | 4 | 38/40 95.84 (+0/−2) | 40/40 99.93 | 40/40 99.94 | — | — |
| 7 ring-decimate | 2 | 39/40 97.73 (+1/−1) | 39/40 97.97 | 39/40 98.19 | — | — |
| 8 az-decimate | 2 | 39/40 97.74 (+0/−1) | 40/40 99.94 | 40/40 99.95 | — | — |
| 9 compound | 0.20:90 s0 | 40/40 99.47 (+1/−0) | 39/40 97.94 | 39/40 98.18 | — | — |
| 10 range-noise | 0.010 s0 | 40/40 99.49 | 40/40 99.95 | 40/40 99.95 | — | — |

Recovered / newly-lost vs `gloc_v2`, summed over the core suite: `shipped_bbs` +6/−8, `gloc_gicp` +0/−0, `v3_final` +6/−0, `gicp_v2_final` +6/−3

Test 10 (range-noise) moves points along the ray; every other test only removes returns. Ground truth is exact for all ten.
