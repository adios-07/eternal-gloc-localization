# H16 robustness sweep — mode `ring-drop-top`

**crop-radius-m=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | - | 99.7203 | 1.000 | 5.658 mm | 1.417 mm | 0.05449 | - | - | - |

**crop-radius-m=15**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | - | 99.7642 | 1.000 | 5.519 mm | 1.457 mm | 0.02844 | - | - | - |

**crop-radius-m=25**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | - | 99.7782 | 1.000 | 5.601 mm | 1.402 mm | 0.01718 | - | - | - |

**crop-radius-m=35**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | - | 99.7805 | 1.000 | 5.614 mm | 1.265 mm | 0.01533 | - | - | - |

**crop-radius-m=50**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | - | 99.7835 | 1.000 | 5.647 mm | 1.212 mm | 0.01256 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
