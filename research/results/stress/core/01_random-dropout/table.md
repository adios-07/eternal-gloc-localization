# H16 robustness sweep — mode `random-dropout`

**v3_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 0 | 99.8831 | 1.000 | 3.187 mm | 3.394 mm | 0.00360 | - | - | - |

**gicp_v2_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 0 | 99.9079 | 1.000 | 2.451 mm | 2.460 mm | 0.00420 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
