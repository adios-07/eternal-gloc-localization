# H16 robustness sweep — mode `sector-occlusion`

**lambda=0**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | **97.8584** | 0.975 | 1045.842 mm | 2.832 mm | 0.00764 | - | - | 000029 |
| 135 | 1 | **95.4094** | 0.950 | 1155.406 mm | 2.482 mm | 4.53017 | - | - | 000027,000035 |

**lambda=0.3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | 99.6031 | 1.000 | 11.022 mm | 2.832 mm | 0.00744 | - | - | - |
| 135 | 1 | **97.1586** | 0.975 | 905.559 mm | 2.365 mm | 4.52985 | - | - | 000027 |

**lambda=1**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | **97.9918** | 0.975 | 1047.044 mm | 2.832 mm | 0.00724 | - | - | 000018 |
| 135 | 1 | **97.1586** | 0.975 | 905.559 mm | 2.365 mm | 4.52985 | - | - | 000027 |

**lambda=3**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | **97.9918** | 0.975 | 1047.044 mm | 2.832 mm | 0.00724 | - | - | 000018 |
| 135 | 1 | **97.1586** | 0.975 | 905.559 mm | 2.365 mm | 4.52985 | - | - | 000027 |

**lambda=3.5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | **97.9918** | 0.975 | 1047.044 mm | 2.832 mm | 0.00724 | - | - | 000018 |
| 135 | 1 | **97.1586** | 0.975 | 905.559 mm | 2.365 mm | 4.52985 | - | - | 000027 |

**lambda=4**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | **97.9918** | 0.975 | 1047.044 mm | 2.832 mm | 0.00724 | - | - | 000018 |
| 135 | 1 | **97.1586** | 0.975 | 905.559 mm | 2.365 mm | 4.52985 | - | - | 000027 |

**lambda=4.5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | **97.9918** | 0.975 | 1047.044 mm | 2.832 mm | 0.00724 | - | - | 000018 |
| 135 | 1 | **97.1586** | 0.975 | 905.559 mm | 2.365 mm | 4.52985 | - | - | 000027 |

**lambda=5**

| level | seed | score | SR@fine | mean e_t | median e_t | mean e_r | rank(truth) | out>5 | lost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 135 | 0 | **97.9918** | 0.975 | 1047.044 mm | 2.832 mm | 0.00724 | - | - | 000018 |
| 135 | 1 | **97.1586** | 0.975 | 905.559 mm | 2.365 mm | 4.52985 | - | - | 000027 |

Bold = fails the pre-registered bar (SR@fine < 1.000 or score < 99.5). raw submissions under subs/, degrade provenance under degraded/.
