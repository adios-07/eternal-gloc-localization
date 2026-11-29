**baseline**

| crop-radius-m | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5 | **97.7411** | 0.975 (39/40) | 0.79 | 2765.434 mm | 4.449 mm | 0.10273 | 2760.526 | 7.130 |

**blend**

| crop-radius-m | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5 | **99.4922** | 1.000 (40/40) | 1.08 | 10.187 mm | 4.331 mm | 0.10080 | 5.244 | 7.104 |

All on scenarios/dev/A, 8 workers, fast FFT on (byte-identical to legacy, ~3.4 s/scenario faster than the stock baseline's timing). Blend arm is lambda = 1.37.
