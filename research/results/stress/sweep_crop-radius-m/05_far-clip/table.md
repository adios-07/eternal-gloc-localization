# H16 robustness sweep — mode `range-clip`

**crop-radius-m=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **89.4951** | 0.875 | 2136.622 mm | 1.925 mm | 9.04574 | - | - | 000005,000012,000025,000027,000029 |

**crop-radius-m=15**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4463** | 0.900 | 1590.858 mm | 1.512 mm | 9.00349 | - | - | 000012,000025,000027,000029 |

**crop-radius-m=25**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

**crop-radius-m=35**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

**crop-radius-m=50**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
