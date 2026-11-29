**baseline**

| band-weights | score | SR@fine | sec/scene | mean e_t | median e_t | mean e_r | \|dx\| | \|dy\| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1,2,2,1,1 | **99.5153** | 1.000 (40/40) | 0.73 | 9.577 mm | 4.331 mm | 0.09966 | 4.644 | 7.049 |

All on scenarios/dev/A, 8 workers, fast FFT on (byte-identical to legacy, ~3.4 s/scenario faster than the stock baseline's timing). Blend arm is lambda = 1.37.
