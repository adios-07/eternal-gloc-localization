# H16 robustness sweep — mode `range-clip`

**v3_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **98.1285** | 0.975 | 563.399 mm | 3.584 mm | 0.00362 | - | - | 000012 |

**gicp_v2_final**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 20 | - | **92.1621** | 0.900 | 1160.028 mm | 2.578 mm | 4.50388 | - | - | 000007,000012,000027,000030 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
