# H16 robustness sweep — mode `random-dropout`

**crop-radius-m=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 0 | 99.7388 | 1.000 | 5.455 mm | 1.551 mm | 0.04683 | - | - | - |

**crop-radius-m=15**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 0 | 99.9382 | 1.000 | 1.546 mm | 1.502 mm | 0.00514 | - | - | - |

**crop-radius-m=25**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 0 | 99.9448 | 1.000 | 1.419 mm | 1.344 mm | 0.00370 | - | - | - |

**crop-radius-m=35**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 0 | 99.9475 | 1.000 | 1.365 mm | 1.259 mm | 0.00313 | - | - | - |

**crop-radius-m=50**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 0 | 99.9485 | 1.000 | 1.350 mm | 1.211 mm | 0.00281 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
