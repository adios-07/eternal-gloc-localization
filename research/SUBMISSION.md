# Submission — anonymous evaluation set

## What is submitted

Code only. No CSV. The company replaces the dev map with the anonymous test
map, runs the submitted code, generates the submission CSV, and shares the
results with the teams after evaluation.

Two pipelines are submitted:

| role | pipeline | strength |
| --- | --- | --- |
| **PRIMARY** | `tools/gloc_pipeline_gicp_v2.py` | alias/corridor specialist — periodic structure along an axis (the company's kilometre-long corridor regime), wins the alias family on the adversarial set |
| **FALLBACK** | `tools/gloc_pipeline_v3.py` | robustness specialist — structure-starved / open environments where walls are not helpful |

## How to run

Primary:

```
python tools/gloc_pipeline_gicp_v2.py \
    --scenarios <TEST_SCENARIOS>/A \
    --map <TEST_MAP>.pcd \
    --out <SUBMISSION>.csv \
    --workers 8 \
    --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.3,0.1 \
    --gicp-cov raw --gicp-knn 10 --map-cov global \
    --cov-cache out/cov_cache --lazy-k --batch-bands \
    --band-z-shift --band-weights legacy --bias-x-m 0
```

Note: `--coarse-to-fine` is deliberately NOT used. The coarse search pass
loses weak peaks on degraded / alias-dense scans (measured: -1.4 to -4.7
points on the aliasing-HELL set, -8.96 points on the structure-starved set;
reports/ALIAS_HELL_REPORT.md). The full 0.25 m search is ~1.5x slower and
strictly more accurate in the eval regime.

Fallback:

```
python tools/gloc_pipeline_v3.py \
    --scenarios <TEST_SCENARIOS>/A --map <TEST_MAP>.pcd \
    --out <SUBMISSION>.csv --workers 8 \
    --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 \
    --icp-solver open3d --band-z-shift --band-weights legacy --bias-x-m 0
```

## Contract

* **Map**: a `.pcd` point cloud in the map frame (metres). Replaced by the
  company; nothing else changes. Neither pipeline references the dev map or
  dev scenarios by path.
* **Scenarios**: a directory of per-scenario subdirectories, each containing
  `lidar.pcd` (sensor-frame returns) and `calib.json` (extrinsics). The
  pipelines read only these two files per scenario.
* **Output**: a 14-token CSV, one line per scenario:
  `<scenario_id> <k> <weight> <12 pose values, row-major 3x4 T_map_base>`.
* **Sensor model**: fixed rig height z = 1.0 m, dev sensor geometry;
  `--z-source fixed` is the validated default.
* **Map-size adaptation**: `--extent-cap min` (default) caps the query crop
  at min(L,W)/2.5 — 39 m on the dev map, 16 m on a 1000x40 m corridor, 2 m
  on a 5x5 m room. The pipelines adapt to map size without reconfiguration.

## Why this pairing

Measured on the dev map, a 300-scenario adversarial synthetic set (alias /
edge / tight pose families), three extreme degradation mixes
(reports/GREAT_TEST_REPORT.md), and a dedicated aliasing-HELL lattice set
(reports/ALIAS_HELL_REPORT.md):

* gicp_v2 wins the alias family on the clean adversarial set (SR 0.960 vs v3
  0.920) and ties v3 on the aliasing-HELL lattice once coarse-to-fine is
  removed (clean 93.15 vs 93.11, far12 58.01 vs 57.25; v3 wins starved
  64.00 vs 62.57). Periodic structure along an axis — the corridor regime —
  is its strength.
* v3 wins under structure starvation on the original run (66.94 vs 57.99),
  but that gap was an artifact of gicp's coarse-to-fine flag: without it the
  two tie (66.95 vs 66.94). The two finals are statistically
  indistinguishable on the Great Test (mean 88.37 vs 88.38).
* The two are tied on the other regimes (mirror ambiguity, signal
  corruption).

The company's real deployment — kilometre-long stretches where a robot sees
only two dashed lines on either side — is the alias regime, so gicp_v2 is
the primary. v3 covers the opposite extreme. The pairing is interchangeable
on the measured data; gicp_v2 is primary for its (marginal) alias edge and
lower compute.