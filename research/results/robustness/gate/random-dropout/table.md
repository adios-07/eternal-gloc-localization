# H16 robustness sweep — mode `random-dropout`

**lam3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 0 | 99.9465 | 1.000 | 1.379 mm | 1.215 mm | 0.00352 | - | - | - |
| 0.30 | 0 | 99.9448 | 1.000 | 1.419 mm | 1.344 mm | 0.00370 | - | - | - |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
