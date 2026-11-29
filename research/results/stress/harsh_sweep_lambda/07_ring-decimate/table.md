# H16 robustness sweep — mode `ring-decimate`

**lambda=0**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **92.0358** | 0.900 | 2745.481 mm | 1.775 mm | 2.27144 | - | - | 000005,000020,000026,000029 |

**lambda=0.3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **93.7853** | 0.925 | 2165.546 mm | 1.646 mm | 2.27095 | - | - | 000005,000020,000026 |

**lambda=1**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **95.5334** | 0.950 | 1325.666 mm | 1.646 mm | 2.27102 | - | - | 000005,000020 |

**lambda=3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **97.2820** | 0.975 | 1230.718 mm | 1.646 mm | 2.27089 | - | - | 000020 |

**lambda=3.5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **97.2820** | 0.975 | 2298.648 mm | 1.646 mm | 2.27086 | - | - | 000020 |

**lambda=4**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **97.2820** | 0.975 | 2298.648 mm | 1.646 mm | 2.27086 | - | - | 000020 |

**lambda=4.5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **97.2820** | 0.975 | 2298.648 mm | 1.646 mm | 2.27086 | - | - | 000020 |

**lambda=5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | - | **97.2820** | 0.975 | 2298.648 mm | 1.646 mm | 2.27086 | - | - | 000020 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
