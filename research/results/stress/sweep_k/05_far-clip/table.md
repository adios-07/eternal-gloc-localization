# H16 robustness sweep — mode `range-clip`

**k=1**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **89.6993** | 0.875 | 2132.586 mm | 1.496 mm | 9.00300 | - | - | 000005,000012,000025,000027,000029 |

**k=3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

**k=5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

**k=7**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

**k=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
