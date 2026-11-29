# Manhattan yaw prior — tested, neutral-to-negative on accuracy

## Method
theta0 = dominant axis-aligned normal direction of the scan (mod 90 deg), from the
2D horizontal normal histogram. Candidate headings = {(-theta0)%90 + k*90, k=0..3}.
Tested by filtering the existing c2f-240 candidate dumps to within 3 deg of those
headings, then selecting by ICP fitness (same selector as the winning c2f config).

## Result
| map | full-pool best-fit | Manhattan-filter + fit | Manhattan ORACLE | full-pool oracle |
|-----|-------------------|------------------------|------------------|------------------|
| warehouse_alt   | 20/30 | 13/30 | 17/30 | 23/30 |
| office_partitions | 7/30 |  7/30 |  9/30 |  9/30 |

theta0 accuracy (|GT yaw - nearest Manhattan candidate|):
  office  : median 0.15 deg, max 0.27, outliers>5deg: 0/30
  warehouse: median 0.20 deg, max 40.82, outliers>5deg: 6/30

## Why warehouse fails: no axis-aligned structure to lock onto
Axis concentration |Z4| (1 = perfectly grid-aligned, 0 = isotropic):
  MAP warehouse_alt   |Z4|=0.598  (horiz. normals 23.8%)
  MAP office_partitions |Z4|=0.956 (horiz. normals 53.2%)
  MAP prior_map (dev) |Z4|=0.784
  warehouse scans with bad theta0: |Z4| = 0.038 - 0.145 (near isotropic)
  -> those scans carry too little axis-aligned wall geometry; theta0 is garbage,
     the filter removes the correct heading, and -7 scenarios is the cost.
  office scans: theta0 fine despite moderate |Z4| (dense partitions -> sharp peak).

## Conclusion
- Accuracy: the prior adds nothing. The c2f pool ALREADY contains the true heading;
  the ceiling is set by selection, not by heading coverage. Restricting headings can
  only remove candidates, never add them.
- Its real value is COMPUTE: 4 headings instead of 120 (~30x fewer yaw passes),
  letting you keep many more peaks per heading at the same cost.
- As a hard restriction it is UNSAFE (warehouse). Safe form = gate on |Z4|: use the
  Manhattan headings when the scan is grid-aligned, fall back to the full sweep
  otherwise. That is a speed optimisation, not an accuracy fix.
- The accuracy lever remains: fitness-based selection over a heading-diverse pool
  (c2f + lambda>>1 + no-lazy-k).
