# H16 robustness sweep — mode `compound`

**crop-radius-m=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | **98.0417** | 0.975 | 185.372 mm | 2.053 mm | 0.01360 | - | - | 000023 |

**crop-radius-m=15**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | **98.1677** | 0.975 | 181.989 mm | 2.028 mm | 0.00877 | - | - | 000023 |

**crop-radius-m=25**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | 99.6883 | 1.000 | 8.639 mm | 1.811 mm | 0.00623 | - | - | - |

**crop-radius-m=35**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | 99.9281 | 1.000 | 1.858 mm | 1.664 mm | 0.00462 | - | - | - |

**crop-radius-m=50**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | 99.6866 | 1.000 | 8.788 mm | 1.629 mm | 0.00387 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
