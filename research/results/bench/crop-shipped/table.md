**bl_bbs shipped (legacy FFT)**

| crop-radius-m | score | SR@fine | sec/scene | peak RSS | mean e_t | median e_t | mean e_r | |dx| | |dy| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5 **◄** | 97.7411 | 39/40 | 4.18 | 1107 MB | 2765.434 mm | 4.449 mm | 0.10273 | 2760.526 | 7.130 |
| 8 | 98.0231 | 39/40 | 4.12 | 1107 MB | 2759.679 mm | 4.511 mm | 0.03004 | 2758.533 | 2.353 |
| 10 | 98.0558 | 39/40 | 4.12 | 1107 MB | 2759.161 mm | 4.161 mm | 0.02004 | 2757.956 | 2.431 |
| 12 | 98.0593 | 39/40 | 4.06 | 1106 MB | 2759.273 mm | 4.469 mm | 0.01491 | 2758.215 | 2.237 |
| 15 | 98.0745 | 39/40 | 4.23 | 1107 MB | 2758.851 mm | 4.103 mm | 0.01177 | 2757.890 | 2.124 |
| 20 | 98.0873 | 39/40 | 4.35 | 1107 MB | 2759.172 mm | 3.921 mm | 0.00930 | 2758.244 | 1.967 |
| 25 | 98.0967 | 39/40 | 4.42 | 1107 MB | 2759.008 mm | 3.775 mm | 0.00792 | 2758.138 | 1.864 |
| 30 | 98.0997 | 39/40 | 4.65 | 1106 MB | 2758.943 mm | 3.759 mm | 0.00727 | 2758.084 | 1.870 |
| 50 | **98.1078** | 39/40 | 5.26 | 1106 MB | 2758.788 mm | 3.579 mm | 0.00541 | 2757.920 | 1.831 |

◄ shipped bl_bbs default ICP crop radius (5.0 m, baselines/bl_bbs/run.py).
All runs are the unmodified shipped pipeline (legacy FFT, 8 workers) with only the
ICP crop radius overridden at runtime; baseline_5.txt is byte-identical to out/sub_bbs.txt.
