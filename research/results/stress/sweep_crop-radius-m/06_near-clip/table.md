# H16 robustness sweep — mode `range-clip-near`

**crop-radius-m=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | 99.8860 | 1.000 | 2.895 mm | 1.719 mm | 0.00843 | - | - | - |

**crop-radius-m=15**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | 99.9156 | 1.000 | 2.153 mm | 1.463 mm | 0.00599 | - | - | - |

**crop-radius-m=25**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | 99.9304 | 1.000 | 1.834 mm | 1.375 mm | 0.00360 | - | - | - |

**crop-radius-m=35**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | 99.9339 | 1.000 | 1.751 mm | 1.373 mm | 0.00324 | - | - | - |

**crop-radius-m=50**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **99.2515** | 1.000 | 21.250 mm | 1.451 mm | 0.00316 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
