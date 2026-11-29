# H16 robustness sweep — mode `ring-drop-top`

**v3_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | - | 99.7090 | 1.000 | 7.574 mm | 3.351 mm | 0.01728 | - | - | - |

**gicp_v2_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | - | **98.1534** | 0.975 | 112.566 mm | 2.551 mm | 0.00454 | - | - | 000030 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
