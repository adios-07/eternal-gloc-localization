# H16 robustness sweep — mode `range-noise`

**crop-radius-m=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.010 | 0 | 99.7402 | 1.000 | 5.426 mm | 1.615 mm | 0.04661 | - | - | - |

**crop-radius-m=15**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.010 | 0 | 99.9382 | 1.000 | 1.557 mm | 1.517 mm | 0.00487 | - | - | - |

**crop-radius-m=25**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.010 | 0 | 99.9455 | 1.000 | 1.411 mm | 1.371 mm | 0.00345 | - | - | - |

**crop-radius-m=35**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.010 | 0 | 99.9476 | 1.000 | 1.374 mm | 1.337 mm | 0.00284 | - | - | - |

**crop-radius-m=50**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.010 | 0 | 99.9483 | 1.000 | 1.365 mm | 1.383 mm | 0.00262 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
