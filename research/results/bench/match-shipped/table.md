**bl_bbs shipped (legacy FFT)**

| match-dist-m | score | SR@fine | sec/scene | peak RSS | mean e_t | median e_t | mean e_r | |dx| | |dy| |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.08 | 97.6370 | 39/40 | 3.76 | 1107 MB | 2777.374 mm | 3.720 mm | 0.01560 | 2775.323 | 6.379 |
| 0.10 | 97.8295 | 39/40 | 3.81 | 1107 MB | 2768.517 mm | 3.890 mm | 0.08180 | 2764.667 | 5.785 |
| 0.12 | 97.8301 | 39/40 | 3.91 | 1107 MB | 2768.042 mm | 4.221 mm | 0.08015 | 2764.130 | 5.819 |
| 0.15 | **97.8351** | 39/40 | 4.09 | 1105 MB | 2767.001 mm | 4.257 mm | 0.07514 | 2763.061 | 5.831 |
| 0.30 **◄** | 97.7411 | 39/40 | 4.12 | 1107 MB | 2765.434 mm | 4.449 mm | 0.10273 | 2760.526 | 7.130 |
| 0.50 | 97.4954 | 39/40 | 4.23 | 1106 MB | 2781.823 mm | 6.394 mm | 0.17164 | 2776.855 | 8.382 |
| 1.00 | 96.2088 | 39/40 | 4.35 | 1106 MB | 2809.441 mm | 20.573 mm | 0.39877 | 2799.223 | 17.523 |

◄ shipped bl_bbs default max_correspondence_dist (0.3 m, baselines/common/icp.py).
All runs are the unmodified shipped pipeline (legacy FFT, 8 workers) with only the ICP
match distance overridden at runtime; baseline_0.3.txt is byte-identical to out/sub_bbs.txt.
