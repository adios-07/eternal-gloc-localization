# H16 robustness sweep — mode `compound`

**lambda=0**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | **97.9411** | 0.975 | 568.578 mm | 1.811 mm | 0.00620 | - | - | 000034 |

**lambda=0.3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | 99.6883 | 1.000 | 8.639 mm | 1.811 mm | 0.00623 | - | - | - |

**lambda=0.5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | 99.6883 | 1.000 | 8.639 mm | 1.811 mm | 0.00623 | - | - | - |

**lambda=0.7**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | 99.6883 | 1.000 | 8.639 mm | 1.811 mm | 0.00623 | - | - | - |

**lambda=1**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | 99.6883 | 1.000 | 8.639 mm | 1.811 mm | 0.00623 | - | - | - |

**lambda=3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | **98.1763** | 0.975 | 481.802 mm | 1.811 mm | 0.00622 | - | - | 000020 |

**lambda=10**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | **98.1763** | 0.975 | 481.802 mm | 1.811 mm | 0.00622 | - | - | 000020 |

**lambda=30**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.20:90 | 0 | **98.1763** | 0.975 | 481.802 mm | 1.811 mm | 0.00622 | - | - | 000020 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
