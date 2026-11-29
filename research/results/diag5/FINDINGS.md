# Alias-map diagnosis: candidate-heading collapse + fft-dominant selection

## Root cause
The frozen v3 config runs with --coarse-to-fine OFF. In that path `search_topk`
evaluates every heading, keeps the single best heading's combined grid, then takes
the top-k NMS peaks FROM THAT ONE GRID. So all k candidates share one yaw.
On the new alias maps the FFT's best heading is often the wrong (180-rotated)
basin, so no value of k can recover the true pose.
Evidence (k=5, no c2f): distinct yaw inside the 5-candidate set on only
6/30 warehouse and 6/30 office scenarios.

## Fix (two independent levers, both needed)
1. --coarse-to-fine N: coarse 1.0 m FFT over ALL headings, keep
   --coarse-per-heading peaks per heading, global top-N, local 0.25 m re-score.
   -> candidates now span headings; the true pose enters the pool.
2. Select by ICP fitness, i.e. blended = fft_pct + lambda*fitness with lambda >> 1
   (lambda=10). The true pose usually has LOWER fft_pct but HIGHER icp_fitness
   than the alias (warehouse s000000: true fft=0.816/fit=0.776 vs
   alias fft=1.000/fit=0.749).

## Results (v3 = final_p2plane_pipeline)
| config                        | dev 40            | warehouse_alt  | office_partitions |
|------------------------------|-------------------|----------------|-------------------|
| frozen (k=3, l=0.3, no c2f)  | 99.8787 (40/40)   | 54.10 (15/30)  | 10.57 (2/30)      |
| c2f 60, per_head 12, k5, l0  |       -           | 64.59 (19/30)  | 10.57 (2/30)      |
| c2f 60, per_head 12, k5, l10 |       -           | 74.47 (22/30)  | 32.65 (8/30)      |
| c2f 240, per_head 24, k10,l10| 99.8787 (40/40)   | 76.76 (23/30)  | 33.27 (8/30)      |

Oracle ceilings from the dumped candidates (c2f runs):
  warehouse: any-of-top-k fine 23/30  (rank0 already 23/30 = ceiling reached)
  office   : any-of-top-k fine  9/30  (rank0 8/30, so <=1 more available)

## Cost
dev s/sc: frozen 0.78 -> l10 2.39 -> c2f240+l10 3.75 (lazy-k can no longer prune).
RSS unchanged (~2.0 GB on the dev map, ~0.45 GB on the new ones).
