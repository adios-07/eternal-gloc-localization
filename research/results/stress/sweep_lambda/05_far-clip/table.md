# H16 robustness sweep — mode `range-clip`

**lambda=0**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **89.6993** | 0.875 | 2132.586 mm | 1.496 mm | 9.00300 | - | - | 000005,000012,000025,000027,000029 |

**lambda=0.3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **91.4486** | 0.900 | 1590.787 mm | 1.439 mm | 9.00273 | - | - | 000012,000025,000027,000029 |

**lambda=0.5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **93.1973** | 0.925 | 1030.818 mm | 1.439 mm | 9.00272 | - | - | 000025,000027,000029 |

**lambda=0.7**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **93.1973** | 0.925 | 1030.818 mm | 1.439 mm | 9.00272 | - | - | 000025,000027,000029 |

**lambda=1**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **93.1973** | 0.925 | 1030.818 mm | 1.439 mm | 9.00272 | - | - | 000025,000027,000029 |

**lambda=3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **93.1973** | 0.925 | 940.541 mm | 1.439 mm | 9.00287 | - | - | 000025,000027,000029 |

**lambda=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **93.1973** | 0.925 | 940.541 mm | 1.439 mm | 9.00287 | - | - | 000025,000027,000029 |

**lambda=30**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **93.1973** | 0.925 | 940.541 mm | 1.439 mm | 9.00287 | - | - | 000025,000027,000029 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
