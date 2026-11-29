# scen_office_partitions — full 30 scenarios (map: office_partitions.pcd, profile auto-generated)

| method | score | SR@fine | fail | mean e_t mm | med e_t mm | mean e_r deg | s/sc | RSS MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| bl_bbs (shipped) | 11.45 | 1/30 | 29 | 12716 | 12089.2 | 95.61 | 0.29 | 314 |
| final_gicp (gicp v2) | 10.58 | 2/30 | 28 | 12974 | 12766.5 | 96.75 | 0.90 | 363 |
| final_p2plane (v3) | 10.57 | 2/30 | 28 | 12928 | 12767.8 | 95.96 | 0.51 | 362 |

## Per-scenario

| id | bbs e_t | bbs e_r | gicp e_t | gicp e_r | v3 e_t | v3 e_r | inl@GT% | class |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s000000 | 13163 | 179.46 | 14262 | 179.92 | 14258 | 179.95 | 84 | ALL FAIL |
| s000001 | 1002 | 0.30 | 34 | 0.03 | 34 | 0.01 | 84 | mixed |
| s000002 | 11926 | 0.11 | 12284 | 0.20 | 12286 | 0.19 | 78 | ALL FAIL |
| s000003 | 15847 | 90.26 | 16090 | 90.77 | 15941 | 89.99 | 92 | ALL FAIL |
| s000004 | 9125 | 0.04 | 14489 | 90.09 | 14498 | 89.65 | 74 | ALL FAIL |
| s000005 | 12716 | 179.87 | 12742 | 89.41 | 12741 | 89.88 | 91 | ALL FAIL |
| s000006 | 16062 | 89.69 | 16108 | 90.03 | 16004 | 89.86 | 87 | ALL FAIL |
| s000007 | 10060 | 179.99 | 10352 | 179.83 | 10353 | 179.84 | 79 | ALL FAIL |
| s000008 | 22851 | 179.92 | 22854 | 179.93 | 22850 | 179.97 | 87 | ALL FAIL |
| s000009 | 8287 | 89.36 | 8400 | 167.08 | 8128 | 89.89 | 83 | ALL FAIL |
| s000010 | 12253 | 0.07 | 13769 | 0.06 | 13770 | 0.02 | 72 | ALL FAIL |
| s000011 | 21928 | 89.92 | 21015 | 179.99 | 21009 | 179.96 | 84 | ALL FAIL |
| s000012 | 15007 | 90.36 | 10737 | 89.95 | 10745 | 89.90 | 69 | ALL FAIL |
| s000013 | 22759 | 90.05 | 22667 | 90.04 | 22671 | 89.94 | 93 | ALL FAIL |
| s000014 | 11180 | 90.33 | 10601 | 19.74 | 11282 | 90.03 | 95 | ALL FAIL |
| s000015 | 9539 | 90.05 | 9545 | 89.96 | 9128 | 89.97 | 93 | ALL FAIL |
| s000016 | 11222 | 179.90 | 4200 | 0.06 | 4202 | 0.03 | 89 | ALL FAIL |
| s000017 | 16187 | 167.77 | 17535 | 179.99 | 17534 | 179.92 | 77 | ALL FAIL |
| s000018 | 11182 | 90.05 | 11024 | 90.35 | 11030 | 90.02 | 80 | ALL FAIL |
| s000019 | 10 | 0.13 | 29 | 0.12 | 30 | 0.09 | 97 | OK |
| s000020 | 7792 | 90.52 | 8316 | 91.74 | 8302 | 90.04 | 80 | ALL FAIL |
| s000021 | 4193 | 0.00 | 4200 | 0.03 | 4194 | 0.04 | 88 | ALL FAIL |
| s000022 | 24812 | 179.98 | 24817 | 179.93 | 24812 | 179.99 | 88 | ALL FAIL |
| s000023 | 16308 | 179.76 | 18092 | 89.94 | 18093 | 89.94 | 78 | ALL FAIL |
| s000024 | 6803 | 0.01 | 5067 | 89.91 | 5070 | 89.94 | 89 | ALL FAIL |
| s000025 | 9514 | 90.90 | 10241 | 103.99 | 9352 | 89.98 | 90 | ALL FAIL |
| s000026 | 20641 | 179.98 | 20642 | 179.86 | 20640 | 179.90 | 85 | ALL FAIL |
| s000027 | 18928 | 179.25 | 20244 | 179.90 | 20241 | 179.99 | 79 | ALL FAIL |
| s000028 | 4201 | 0.11 | 12792 | 89.89 | 12794 | 89.88 | 96 | ALL FAIL |
| s000029 | 15970 | 90.23 | 16058 | 89.90 | 15845 | 89.97 | 90 | ALL FAIL |

## Map symmetry
identity: median_nn=0.000 m frac<0.15m=100.0%
180deg about centre (15.0,10.0): median_nn=0.072 m frac<0.15m=63.3%
x-shift +6 m: median_nn=0.060 m frac<0.15m=66.9%
x-shift +9 m: median_nn=0.072 m frac<0.15m=59.1%
x-shift +10 m: median_nn=0.099 m frac<0.15m=52.6%
y-shift +4.25 m: median_nn=0.057 m frac<0.15m=71.1%
y-shift +8.50 m: median_nn=0.107 m frac<0.15m=55.6%

## Root cause: intrinsic map ambiguity (not a pipeline bug)
- Map/GT correctly paired: median scan->map NN at GT pose = 0.042-0.055 m; 
  inlier@GT (0.2 m) = 69-97% on all 30 scenarios.
- Exhaustive translation sweep at the GT yaw (0.5 m grid, 4000-pt subsample)
  finds DISTINCT poses >4 m away whose overlap equals or EXCEEDS the true pose:
    s000001 GT 0.85 vs alias(23.0,5.0) 0.90
    s000010 GT 0.73 vs alias(14.5,5.0) 0.95
    s000002 GT 0.77 vs alias(22.0,10.0) 0.92
    s000000 GT 0.84 vs alias(19.5,15.0) 0.96
    s000003 GT 0.92 vs alias(23.0,2.5) 0.91
    s000005 GT 0.90 vs alias(18.5,15.0) 0.93
    s000012 GT 0.69 vs alias(21.5,17.5) 0.95
    s000013 GT 0.93 vs alias(6.5,2.5) 0.92
  => scoring/ranking alone cannot separate true from alias.
- Band weights ruled out: profile 10.58 (2/30), legacy 21.45 (4/30),
  new 21.48 (3/30), uniform 19.48 (3/30) -- all catastrophic.
- Map self-similarity (frac points <0.15 m after transform):
  rot90 42.7%, rot180 63.3%, x+3 m 72.3%, x+6 m 67.1%, y+4.25 m 71.1%.
