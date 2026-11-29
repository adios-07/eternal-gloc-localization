# H16 robustness sweep — mode `sector-occlusion`

**shipped_bbs**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 180 | - | **86.4152** | 0.825 | 13510.843 mm | 7.651 mm | 13.05138 | - | - | 000012,000018,000029,000034,000036,000037,000039 |

**blend**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 180 | - | **84.6746** | 0.800 | 11910.709 mm | 8.282 mm | 13.05357 | - | - | 000012,000018,000022,000029,000034,000036,000037,000039 |

**gloc_v2**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 180 | - | **83.0099** | 0.800 | 11250.312 mm | 3.992 mm | 11.25969 | - | - | 000018,000020,000022,000029,000034,000036,000037,000039 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
