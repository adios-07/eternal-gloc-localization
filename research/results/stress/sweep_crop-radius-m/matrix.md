| test | level | crop-radius-m=10 | crop-radius-m=15 | crop-radius-m=25 | crop-radius-m=35 | crop-radius-m=50 |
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

Recovered / newly-lost vs `crop-radius-m=25`, summed over the core suite: `crop-radius-m=10` +0/−3, `crop-radius-m=15` +0/−1, `crop-radius-m=35` +0/−0, `crop-radius-m=50` +0/−0

Test 10 (range-noise) moves points along the ray; every other test only removes returns. Ground truth is exact for all ten.
