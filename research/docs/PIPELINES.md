# Pipeline registry

**The single list of every runnable localiser in this project and in the
co-worker's tree, with what each is, what it scores, and what it costs.**

Rule: any new pipeline, new best score, status change or new timing edits the
row here **in the same commit** as the code or the `docs/EXPERIMENTS.md`
entry. If a row and an H-entry disagree, the H-entry is the measurement and
this row is stale — fix the row. Last full pass: 2026-09-17 (H28).

**Selection values, every pipeline, no exceptions: `--k 3 --lambda 0.3`**
(adopted H28, now the defaults in v2 / v3 / gicp / gicp_v2). Byte-identical to
the old `--k 5 --lambda 0` on clean dev; +5/−0 scenarios under damage
(H19/H20); 3 ICPs per scan instead of 5. A command with `--lambda 0` is either
a pre-H28 guard reproduction or a mistake.

Terms used below:

- **shipped bbs** = exactly one thing: the untouched `baselines/bl_bbs/run.py`
  from the original challenge repo, 97.7411 on dev. Nothing else is "shipped".
- **dev** = `scenarios/dev/A`, the 40 real scans; the only validation set.
  `scenarios/latest_scenarios` (300) is synthetic and is never a basis for a
  score or a decision here (H25 addendum).
- **per-scan cost** = single-core seconds, threads pinned, precompute
  excluded, from `tools/time_refine.py` / H27, unless marked "sidecar" (the
  wall s/scene a run's `.meta.json` recorded, with its worker count and
  whatever load the box was under — not comparable across rows).
- **guard** = the command/file pair that proves the lineage claim
  byte-for-byte.

## 1. Lineage

```
baselines/bl_bbs/run.py  (shipped bbs, 97.7411)
   │  transcribed with legacy flags (bit-exact)
   ├── tools/bbs_blend.py           H5   FFT + top-K + ICP + λ-blend        99.4922
   └── tools/gloc_pipeline.py  v1   H7   report fixes + blend, all flags    99.9465 (bias)
          └── gloc_pipeline_v2.py   H14  v1 + gicp/voxel/band-vector,
                                    H24  + --band-z-shift  ── PRODUCTION    99.9464
                 ├── gloc_pipeline_v3.py       H26  v2 + map-agnostic add-ons (all off = v2)
                 └── gloc_pipeline_gicp.py     H25  v2 search + GICP-only refine   99.9535 (dev best)
                        └── gloc_pipeline_gicp_v2.py  H27  + exact speed-ups + map-agnostic (all off = gicp)

../rohit-vr/Eternal-TechQuest/baselines/bl_bbs/run.py   co-worker: shipped bbs edited in place;
                                                          its accepted config == our v2 production numerics
```

## 2. Localisers

| file | lineage / guard | status | best dev score (exact flags) | last real-data benchmark | per-scan cost | flags measured to matter | flags measured inert |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `baselines/bl_bbs/run.py` | **shipped bbs**, the origin | reference | **97.7411**, 39/40 (000014 alias); `--workers 8` | stress core matrix (`out/stress/core/matrix_gicp.md`): 37–40/40 per test | sidecar 4.2 s/scene, 8 w unpinned; legacy complex FFT | crop (5 → 25: +0.36), match (0.3 → 0.15: +0.09) — H15 monkey-patch sweeps | — |
| `baselines/bl_ga/run.py` | shipped | reference | 27.95, 5/40, seed 0 | H16 sweeps only | 10.3 s/scene | — | — |
| `baselines/bl_retrieval_gicp/run.py` | shipped | reference | 7.63, 0/40 | H16 | 23.3 s/scene (+ hidden 67 % DB build) | — | — |
| `baselines/bl_vpr_rerank/run.py` | shipped; re-ranks another method's top-K | reference | 97.7411 (= bl_bbs input, no-op) | — | — | — | — |
| `tools/bbs_blend.py` | search "identical to bl_bbs"; ICP at baseline defaults | superseded (H5) | 99.4922, 40/40; `--k 5 --nms-radius-m 2.5 --lambda 1.37` | H15 blend arm (crop 5) | sidecar ~1.4 s/scene (fast FFT arm) | λ (0 → 1.37 fixes 000014), crop | K > 5 |
| `tools/gloc_pipeline.py` (v1) | legacy flags ≡ shipped bbs bit-for-bit (`diff out/sub_bbs.txt`) | superseded by v2 only by lacking `--band-z-shift`; historical home of the H9–H11 solver experiments; **keeps the old K 5 / λ 0 defaults** (frozen) | 99.9465, 40/40; `--k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002998` (byte-identical from v2) | H16–H22 stress sweeps (as `gloc_v1_production`) | = v2 | crop 25, match 0.1 (dev), max_nn 10 (after bias correction), GM 0.02, bias | `--normal-radius` (H8: max_nn binds first), `--icp-dof 3`, `--icp-weights`, `--icp-objective symmetric`, `--icp-robust*` (H10/H11: null or worse), `--icp-solver custom` (fidelity check only) |
| **`tools/gloc_pipeline_v2.py`** | v1 with `--k 5 --lambda 0` byte-identical; same legacy rung-0 guard | **PRODUCTION** (H24; README §9.1) | **99.9464**, 40/40, 1.377 mm; `--band-z-shift --band-weights legacy --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002999`; bias 0 → 99.8811 | stress core as `gloc_v2` (H14 flags): +0/−0 vs GICP row, `matrix_gicp.md` | **40.5 s** (precompute 6.8 s/worker; search 7.9 s; refine K=5 32.6 s) | + `--band-z-shift` (H24: replaces the `[1,2,2,1,1]` band hack) | `--icp-voxel-m` (H14: bias absorption, 488/600, shelved), `--icp-solver gicp` single-window (H14/H25: needs the schedule) |
| `tools/gloc_pipeline_v3.py` | v2 at defaults byte-identical (checked twice, H26; re-checked after the H30 fixes and the removal of the H10/H11 custom-solver branches) | p2plane fallback and search-half identity anchor (H30: loses 14/15 dev-hell sets to gicp_v2 on accuracy at identical SR) | 99.8811 bias 0 with all add-ons off; full agnostic stack 99.8789 / 40, + dev bias 99.9421 (K 3 / λ 0.3); rig −0.3 m 99.8789, rot90 +0.7 m 99.8792 with the same stack (v2: 89.49 / 75.46) | H26 tables; stress suite not run | search 6.4 → 4.6 s (`--batch-bands`) → 2.3 s (`--coarse-to-fine 60`), both byte-identical; 16 s/scene sidecar at 5 w with everything on | `--auto-sensor-height --z-source floor` + profile (rig test), `--match-dist-m 0.3,0.1` when the grid moves | `--profile-bands auto` (7 bands ≈ 5), CV band weights (≈ stock), `--profile-nms/--profile-k` (never evaluated) |
| **`tools/gloc_pipeline_gicp.py`** | v2 search verbatim; raw/knn20/crop/match 0.3 ≡ v2 `--icp-solver gicp` (`out/v2/a_gicp_md03.txt`) | **candidate** — dev best, not adopted (team's call) | **99.9535**, 40/40, 1.155 mm; `--k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.3,0.1 --band-weights new --gicp-cov raw --gicp-knn 10 --bias-x-m 0.002237`; under H24 search flags + bias 0.002247: 99.9533 | stress core as `gloc_gicp`: +0/−0, more accurate 10/10; 593/600 split-half vs v2 (H25) | **53.1 s** (refine K=5 45.2 s, +31 % vs v2) | window schedule (mandatory), knn 10, bias | `--gicp-cov plane` (tie), `--gicp-epsilon` with raw (bit-identical), `--map-cov global` (tie, 2× faster refine), ladder shape; dead: robust kernels, knn 50 |
| `tools/gloc_pipeline_gicp_v2.py` | gicp at defaults byte-identical (`--lazy-k` is on by default since H28: exact at any λ; H30 fixes re-checked) (`out/gicp_v2/off.txt` ≡ `out/gicp/sch_raw_k10.txt`) | **recommended runner for the H25 config** (H27); **chosen refiner for the submission (H30 decision run: SR identical on all 15 dev-hell sets, more accurate on 14/15 under the same search)**; agnostic flags verified on rig/rot90 | same poses as gicp: 99.9094 bias 0 (≡ `global` 99.9083 with the fast stack); agnostic stack dev 99.9053, rig 99.9052, rot90 99.9058; + dev bias 99.9474 / 1.328 mm at K 3 / λ 0.3 (2.0 s/scan) | H27; stress suite not run | fast stack `--lazy-k --map-cov global --cov-cache out/cov_cache --batch-bands --coarse-to-fine 60`: **0.96 s/scene sidecar, 3.04 CPU-s/scan** (4 w) vs 6.67 / 23.1 flags off — same poses | `--lazy-k` (exact at any λ), cov cache (exact) | `--gicp-cov-radius profile` (rejected: 99.6504) |
| `../rohit-vr/Eternal-TechQuest/baselines/bl_bbs/run.py` | **rohit-vr pipeline**: shipped bbs edited in place (K=1, crop 25, z-shift, legacy bands, match 0.1, max_nn 10, GM 0.02, bias 0.002999) — the same numerics as our v2 production; ladder rungs reproduce ours exactly (H24) | co-worker's accepted build | **99.946525**, 40/40, 1.375 mm; `--workers 8 --fast-normals` (their `benchmark.sh`); bias 0 → 99.881076 | their `BENCHMARK.md` (dev only) | **1.86 s/scene** sidecar, 8 w, in Docker (6.61 stock → 3.71 C5/C6 → 2.92 C8/C9 → 1.86 C10 normals cache) | crop 25, z-frame, match 0.1, nn 10, GM, bias; `--fast-normals` cache (+0.00009, "noise") | GICP (99.8737; with nn 10 → 99.21 — single window), voxel, robust kernels on GICP, finer grid, K > 1 (their `bbs_blend`: K 1/3/5 all 99.881095) |

## 3. Support tools (not localisers)

**Explainers:** `reports/PIPELINE_GICP_V2.md` and
`reports/PIPELINE_V3_POINT_TO_PLANE.md` walk each file end to end (glossary,
block diagram, every design decision with its evidence, precompute inventory,
H30/H31 numbers).

**References:** `reports/REFERENCES.md` — the papers behind each technique
(correlative matching, GICP, robust kernels, self-calibration, ...), keyed
for citation.

**Entry point (H36): `submit.py`** — profile → frozen pipeline → sensor
self-calibration (`tools/sensor_selfcal.py`: pooled along-ray range bias +
rig height, no GT) → optional range-corrected re-run → md5-keyed dev-map
bias. Proof: +30 mm range-bias variant 99.59 → 99.89; dev byte-identical.
Hedging evaluated on real dumps and dead (best rule −0.8); extent cap `none`
+2/225 on dev-hell for 2× search CPU — not adopted.

**H35 (100 fresh SYNTHETIC poses, our renderer, frozen commands):** bbs 87.47 / 84; GICP final 95.35 / 94; p2plane final 95.36 / 94 — same six cross-aisle aliases for both finals.

**H34 (dev-hell, 15 scans × 15 sets, frozen commands):** shipped bbs 87.13 / 187 found; **GICP final 95.29 / 212**; p2plane final 95.28 / 212; same 13 misses (far-clip) for both finals; GICP more accurate on 13/15 sets.

**FROZEN (H33, 2026-09-18).** Distinct final copies: `tools/final_gicp_pipeline.py` (submission) and `tools/final_p2plane_pipeline.py` (fallback), byte-identical to the two files below. Cold start on a new map ≈ 36 s once (profile 10 s + covariance/normals cache 21 s + map cache 5 s), then 0.97 / 0.83 s/scan warm. `gloc_pipeline_gicp_v2.py` is the submission,
`gloc_pipeline_v3.py` the fallback; hashes in `out/final/FROZEN_MD5.txt`,
guards `out/final/{gicp_v2,v3}_dev.txt` (99.9053 / 99.8787, bias 0, 0.96 /
0.78 s/scan at 8 w). Final flags: `reports/PIPELINE_*.md` §0 — full search
with `--batch-bands` (no `--coarse-to-fine`: H33 found it loses far-clipped
scans), agnostic stack, exact fixes, K 3 / λ 0.3. No pipeline-file edits
after this point. rohit-vr's yaw 1.5° and KNN-20/gate-0.2/voxel-0.12 refiner
were tested and not adopted (H33).

**H32 Phase-A flags (built 2026-09-18, default off, smoke-checked, not
benchmarked):** `--coarse-cell auto`, `--yaw-coarse-deg`, `--band-reweight scan`,
`--dump-candidates` (both files); `--farclip-fallback`, `--alias-lambda`,
`--distinct-lambda`, `--match-from-residual`, `--refine hybrid`,
`--coarse-tile-m` (gicp_v2); parent-side cache precompute (both);
`tools/hedge_eval.py`; profile `distinct_grid`. Run plan: SUBMISSION_PLAN §6.

**H31 equal-conditions compute (idle box, 8 workers each, dev, bias 0,
one RSS instrument):** shipped `bl_bbs` 97.7411 / 3.89 s/scan / 26 CPU-s /
907 MB per process; **gicp_v2 fast stack 99.9082 / 0.62 s / 3.6 CPU-s /
1177 MB** (cold first run 1.27 s); v3 fast stack 99.8814 / 0.45 s / 2.5
CPU-s / 970 MB. Table: `docs/EXPERIMENTS.md` H31.

**H30 generalisation / efficiency fixes (built 2026-09-17, default off, in
v3 and gicp_v2 only — `docs/SUBMISSION_PLAN.md` §2):** `--rig-calib`,
`--gravity-align`, `--extent-cap min|max|none`, `--map-cache DIR` (memory-mapped
shared map), `--crop-index`, `--preslice-bands`, `--workers auto`, thread
pinning inside the file, peak-RSS in the sidecar, widened floor fit; v3 also
`--map-normals global --normals-cache DIR` (the p2plane analogue of gicp_v2's
covariance cache). 3-scan smoke: every flag byte-identical to off on dev
except `--map-normals global` (a numerical tie by construction; cache hit ≡
miss). Full-dev guards, variant tests and timings are **not yet run** (awaiting
approval).

| file | role | status |
| --- | --- | --- |
| `tools/map_precompute.py` | per-map profile JSON (floor/ceiling, z-hist bands, block-CV weights, ACF → NMS/K, nn spacing); 31 s once per map | H26, used by v3 / gicp_v2 `--profile` |
| `tools/make_variant_map.py` | rotated / translated / rig-shifted / tiled copies of map + GT for the agnostic tests | H26; `out/variants/{rig,rot90}` built, 2×2 tile not run |
| `tools/gloc_vision_crop.py` | camera-item map-crop harness around v1; `--no-vision-crop` ≡ v1 | H13 harness, not merged (fires on 2/40) |
| `tools/vision_loc.py` | vision-only viability benchmark; "NOT a submission method" | H13; LOO 0.57 |
| `tools/bench_param.py`, `bench_methods.py`, `bias_loo.py`, `icp_metrics.py`, `time_refine.py` | measurement | see `docs/EXPERIMENTS.md` tooling table |
| `tools/robustness_sweep.py`, `robustness_gate.py`, `stress_suite.py`, `degrade_scan.py` | degraded-real-scan validation; presets `shipped_bbs, gloc_v1, gloc_v1_production, gloc_v2, gloc_gicp, blend, bl_ga, bl_retrieval_gicp` | H16–H22, H25 |
| `tools/proto_farclip_fallback.py`, `tools/proto_farclip_topnyaw.py` | H29 far-clip fallback prototypes (detection + k/λ override lanes; top-N-yaw search). **Not adopted into any pipeline** — measured payoff +1-2 scans/set; remaining far-clip loss is a data problem (see H29) | H29, isolated lanes only |

## 4. Which one to run

- **Submit:** `gloc_pipeline_v2.py` with the production command (README §9.1).
- **Far-clipped scans (H29):** optional cheap branch — detect (occ > 15 m
  < 0.05 or max range < 25 m) and run `--k 10 --lambda 0.3`; +1-2 scans/set on
  far-clip sets, never fires on clean data. Not yet wired into any pipeline.
- **Best dev number:** `gloc_pipeline_gicp.py` (or the same poses ~7× cheaper
  via `gloc_pipeline_gicp_v2.py` fast stack). Not adopted: +0.007 dev, but
  less robust to a range-biased sensor (H25 addendum), +31 % single-core.
- **Unknown building or rig:** `gloc_pipeline_v3.py` (p2plane) or
  `gloc_pipeline_gicp_v2.py` (GICP) with the agnostic flags.
- **Reference rows for any table:** shipped bbs `out/sub_bbs.txt`,
  production `out/v2/final_v2.txt` (H14 flags) / `out/h2h/z_dev_md03_bias.txt`
  (H24 flags), GICP `out/gicp/final_gicp.txt`.

Where the compute goes and what is provably wasted: `docs/COMPUTE_AUDIT.md` (H28).
