# H16 robustness sweep — mode `sector-occlusion`

**v3_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 0 | **97.8002** | 0.975 | 1292.387 mm | 3.951 mm | 0.00739 | - | - | 000018 |

**gicp_v2_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 0 | 99.8874 | 1.000 | 2.966 mm | 2.926 mm | 0.00589 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
