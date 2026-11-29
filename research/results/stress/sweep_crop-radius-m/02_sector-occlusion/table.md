# H16 robustness sweep — mode `sector-occlusion`

**crop-radius-m=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 0 | **97.8221** | 0.975 | 2339.543 mm | 2.568 mm | 0.05156 | - | - | 000018 |

**crop-radius-m=15**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 0 | **97.8752** | 0.975 | 2338.820 mm | 2.333 mm | 0.03536 | - | - | 000018 |

**crop-radius-m=25**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 0 | **98.0682** | 0.975 | 2334.601 mm | 2.230 mm | 0.00712 | - | - | 000018 |

**crop-radius-m=35**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 0 | **98.1478** | 0.975 | 2332.423 mm | 2.176 mm | 0.00544 | - | - | 000018 |

**crop-radius-m=50**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 0 | **98.1667** | 0.975 | 2331.956 mm | 2.100 mm | 0.00453 | - | - | 000018 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
