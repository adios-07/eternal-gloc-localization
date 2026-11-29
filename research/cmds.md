# Manual test / debug commands

Every command used to run and debug the baselines locally, **without Docker**.
Run all of them from the repo root.

> Results and hypotheses live in [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md) —
> what was tried, what it scored, and why it failed. Every new experiment gets
> an entry there. The working approach is written up in
> [`docs/METHOD.md`](docs/METHOD.md), which is the basis for the technical report.

> Which pipeline is which (lineage, status, best command, cost):
> [`docs/PIPELINES.md`](docs/PIPELINES.md). Where the compute goes:
> [`docs/COMPUTE_AUDIT.md`](docs/COMPUTE_AUDIT.md).
>
> **Selection values: `--k 3 --lambda 0.3`, always** (H28; the pipeline
> defaults). Older sections below still show `--k 5 --lambda 0` — those are
> historical commands that reproduce files made before H28. Do not copy them
> into new work; see §15.

> Keep this file up to date: whenever the run/score/debug workflow changes
> (new flags, new tools, new baselines), edit the relevant section here so a
> fresh checkout can be tested by copy-paste.

## 0. One-time setup

The Docker image (`docker/runtime.Dockerfile`) only bundles the Python deps;
it is not required. We reuse the system packages (numpy, scipy, opencv, PIL,
matplotlib) and add `open3d` in a project-local virtualenv.

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install open3d
```

- Everything below runs with `.venv/bin/python`.
- `onnxruntime` (in the Dockerfile) is not needed — no baseline imports it.
- Verify the environment:

```bash
.venv/bin/python -c "import open3d, numpy, scipy, cv2, PIL, matplotlib; print('ok')"
```

## 1. Get the prior map

The 202 MB prior map is not tracked in git; it downloads from a release.
(Already present at `map/prior_map.pcd` on this machine.)

```bash
./tools/fetch_map.sh
```

## 2. Run the baselines

Dev split, Track A, 40 scenarios in `scenarios/dev/A`. Submissions go to `out/`.

```bash
mkdir -p out
```

### bl_bbs — multi-slice FFT correlative search (the workhorse)

```bash
.venv/bin/python baselines/bl_bbs/run.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/sub_bbs.txt --workers 8
```

- `--workers 8` bounds RAM (~1.1 GB per worker); `0` = all cores, `1` = serial.
- Deterministic: same poses every run.

### bl_ga — evolutionary pose search (stochastic)

```bash
.venv/bin/python baselines/bl_ga/run.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/sub_ga.txt --seed 0
```

- Fix `--seed` for a reproducible run. Optional: `--banding {none,per-point,per-band}`,
  `--crossover {none,uniform,blend,blx}`.

### bl_retrieval_gicp — polar-histogram retrieval (slow, single-threaded)

```bash
.venv/bin/python baselines/bl_retrieval_gicp/run.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/sub_ret.txt
```

### bl_vpr_rerank — camera re-ranking of another method's hypotheses

Cannot localize alone; it re-ranks a hypothesis file (here bl_bbs's output).

```bash
.venv/bin/python baselines/bl_vpr_rerank/run.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --hypotheses out/sub_bbs.txt --out out/sub_rerank.txt
```

### bbs_blend — the best-known method (FFT + ICP blend)

Full pipeline in one command: FFT correlative search, top-K peaks, ICP on each,
blended selection. Scores **99.49 / SR@fine 1.000** on dev, against the
baseline's 97.74 / 0.975. Written up in [`docs/METHOD.md`](docs/METHOD.md).

```bash
.venv/bin/python tools/bbs_blend.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/sub_blend.txt --workers 8
```

- Defaults `--k 5 --nms-radius-m 2.5 --lambda 1.37`; any λ in (0.069, 27.19)
  selects identically on dev.
- `--lambda 0` reproduces the `bl_bbs` baseline byte-identically — a regression
  test of the search + ICP path.
- Self-contained: imports only numpy, open3d and `baselines/common`, nothing
  from the other files in `tools/`.

## 3. Score a submission

Same scorer as the official eval. Writes `out/results/dev_<method>_<ts>/` plus
an HTML report.

```bash
.venv/bin/python eval/score.py \
    --submission out/sub_bbs.txt --gt scenarios/dev/gt/A.txt \
    --track A --split dev --method bbs --out-dir out/results
```

- Add `--map map/prior_map.pcd` to enable the report's scenario-map viewer.
- Add `--no-plots` to skip rendering the CDF/loss plots.
- Score all four in one go:

```bash
for m in bbs ga ret rerank; do
  .venv/bin/python eval/score.py --submission out/sub_$m.txt \
      --gt scenarios/dev/gt/A.txt --track A --split dev --method $m \
      --out-dir out/results --no-plots
done
```

### Expected dev numbers (Track A, 40 scenarios)

| method | score | SR@fine | wrong (of 40) |
| --- | --- | --- | --- |
| bl_bbs | 97.74 | 0.975 | 1 |
| bl_vpr_rerank | 97.74 | 0.975 | 1 |
| bl_ga (seed 0) | 27.95 | 0.125 | 35 |
| bl_retrieval_gicp | 7.63 | 0.000 | 40 |

## 4. Dump the scenarios a submission gets WRONG

`tools/dump_wrong.py` makes `<out>/<scenario_id>/` for every scenario the
submission misses, copying `camera.png` + `lidar.pcd` and writing a `pose.txt`
that puts the submitted pose next to ground truth (x/y/yaw, 3x4 matrices,
e_t/e_r). "Wrong" = fails S-fine (0.5 m / 5 deg), the same bar SR@fine uses.

```bash
.venv/bin/python tools/dump_wrong.py \
    --submission out/sub_bbs.txt --gt scenarios/dev/gt/A.txt \
    --scenarios scenarios/dev/A --out out/bbs_wrong
```

- Add `--coarse` to flag only S-coarse misses (2.0 m / 10 deg) instead.
- Dump every baseline's misses into its own folder:

```bash
for m in bbs ga ret rerank; do
  .venv/bin/python tools/dump_wrong.py --submission out/sub_$m.txt \
      --gt scenarios/dev/gt/A.txt --scenarios scenarios/dev/A \
      --out out/${m}_wrong
done
```

## 5. Render per-scenario figures (optional)

Top-down map + truth + each submitted pose, beside the camera frame.

```bash
.venv/bin/python eval/render_scenarios.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --gt scenarios/dev/gt/A.txt --out out/results/figures \
    --submission bbs=out/sub_bbs.txt --submission ga=out/sub_ga.txt
```

## 6. View predicted vs ground-truth pose boxes

`tools/pose_boxes.py` opens the prior map in an open3d window with two oriented
cuboids for one scenario: **blue** = the submission's predicted pose, **green**
= ground truth. Each box is centered on the pose and rotated by its yaw, so
heading is visible. Flag-driven — pass the scenario id explicitly.

```bash
.venv/bin/python tools/pose_boxes.py \
    --map map/prior_map.pcd --submission out/sub_bbs.txt \
    --gt scenarios/dev/gt/A.txt --scenario 000014
```

- `--dry-run` prints the two poses + e_t/e_r and skips the window (headless):

```bash
.venv/bin/python tools/pose_boxes.py --map map/prior_map.pcd \
    --submission out/sub_bbs.txt --gt scenarios/dev/gt/A.txt \
    --scenario 000014 --dry-run
```

- Bright colors, plus a tall vertical rod ("flagpole") rising from each pose
  center, so both poses are easy to spot on the big map from any angle.
  Default rod is 60 m tall; tune with `--rod-height --rod-radius`.
- Box size defaults to 10 x 6 x 16 m (length along heading x width x height);
  the 16 m height overshoots the ~12 m map so the box pokes above the roof.
  Override with `--length --width --height`.
- Works on any submission — swap `--submission out/sub_ga.txt` etc.

## 7. Debug bl_bbs's provisional pose trace

`tools/bbs_debug.py` mirrors bl_bbs's exhaustive FFT search for one scenario and
records, per heading: the argmax pose it would take, its distance to ground
truth, and the correlation score at the true-pose cell. It reports the
running-best trajectory, whether the best was ever closer to truth than the
final answer, and the top-K peaks at the winning heading (so an aliased near-tie
is visible). A built-in fidelity check asserts the trace matches the shipped
`match_scan_to_map`.

```bash
.venv/bin/python tools/bbs_debug.py --scenario 000014 \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --gt scenarios/dev/gt/A.txt --last 20 --topk 5 --out out
```

- `--last N` running-best updates to print, `--topk K` peaks at the winning
  heading, `--out DIR` writes `bbs_debug_<scenario>.csv` (all 120 heading rows).
- On 000014 it shows the true pose as the 2nd peak, beaten by ~0.5% of the
  winning score — the aliasing miss, quantified.

## 8. Probe: top-K peaks + ICP for one scenario

`tools/bbs_topk_icp.py` runs bl_bbs's search but keeps the top-K correlation
peaks (not just the argmax), ICP-refines each, and reports the K poses, their
scores, ICP fitness, and closeness to ground truth. Standalone — does not touch
the baseline. Used to understand the 000014 aliasing miss.

```bash
.venv/bin/python tools/bbs_topk_icp.py --scenario 000014 \
    --scenarios scenarios/dev/A --map map/prior_map.pcd --gt scenarios/dev/gt/A.txt --out out
```

- `--k` (default 3) peaks, `--nms-radius-m` (default 5 = one rack pitch),
  `--out DIR` writes a CSV. Finding on 000014: the true pose is peak #1 by
  correlation (0.5% below the alias) but has the **highest ICP fitness** —
  fitness separates truth from alias where correlation does not.

## Docker path (reference, not used here)

The shipped end-to-end checks, for completeness:

```bash
docker build -f docker/runtime.Dockerfile -t eternal-gloc-runtime .
./ci/smoke_test.sh        # builds image + tiny synthetic fixture, runs bl_bbs, scores
./run_all.sh              # drives every tool against a synthetic fixture
```

## 9. The current best pipeline (`gloc_pipeline.py`)

Self-contained scan → submission: fast-FFT multi-band correlative search, top-K
peaks, ICP on each, blended selection. Scores **99.85 / SR@fine 1.000** (40/40,
mean e_t 3.85 mm) against the baseline's 97.74. Leaves `baselines/` untouched.

```bash
.venv/bin/python tools/gloc_pipeline.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/sub_gloc.txt --workers 8
```

Defaults: `--k 5 --nms-radius-m 2.5 --lambda 0 --crop-radius-m 10
--match-dist-m 0.15 --band-weights new --fast-fft --floor-index`.

Every fix is behind a flag, so the ladder is reproducible:

```bash
# rung 0 — legacy mode, byte-identical to the original bl_bbs submission
.venv/bin/python tools/gloc_pipeline.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/rung0.txt --workers 8 --k 1 --lambda 0 \
    --no-fast-fft --no-floor-index --crop-radius-m 5 --match-dist-m 0.3 \
    --band-weights legacy
diff out/rung0.txt out/sub_bbs.txt      # must be empty
```

- `--band-weights legacy` + `--crop-radius-m 5 --match-dist-m 0.3` reproduces
  97.74; each fix added in turn gives 98.056 → 98.104 → 99.854.
- `--lambda` is inert on dev (identical output for any λ in [0, 10]) because the
  band weights already rank the truth first everywhere; it breaks by λ=100. Kept
  as eval-set insurance.
- The fast FFT is byte-identical to the legacy path and ~5× faster
  (166.8 s → 32.2 s for 40 scenarios).

### ICP variants (the H9 refinement series)

The pipeline exposes the ICP objective itself, not just its parameters:

```bash
# robust kernel instead of a hard correspondence cutoff
.venv/bin/python tools/gloc_pipeline.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/rk/tukey_0.05.txt --workers 8 \
    --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 100 \
    --robust-kernel tukey --kernel-scale 0.05
```

- `--robust-kernel {none,tukey,gm,huber,cauchy}` (default `none`), `--kernel-scale`
  (default 0.05). `none` reproduces the tuned baseline byte-identically.
- Current best config is the one above with `--robust-kernel none`:
  **99.8822**, SR@fine 1.000, mean e_t 3.176 mm (`out/nn/nn100.txt`).

## 10. Measure a submission (score + error breakdown)

`tools/icp_metrics.py` prints the official score and SR@fine (via the shipped
scorer) plus the numbers the ICP experiments are judged on: mean/median e_t,
mean e_r, and the along-aisle/cross-aisle split of the translation error. The
`|dx|/|dy|` ratio is the mechanism check — a change that lowers mean e_t without
shrinking the ratio is not fixing the aisle degeneracy.

```bash
.venv/bin/python tools/icp_metrics.py \
    --submission out/nn/nn100.txt --gt scenarios/dev/gt/A.txt
```

- `--compare BASELINE` adds per-scenario deltas against another submission and
  flags any scenario that drops out of S-fine (each costs ~1.75 score).
- `--tsv` emits one tab-separated line, for sweep tables.
- Analysis only: never imported by `gloc_pipeline.py`, so the submission image
  stays self-contained.

### Best known configuration (99.9381)

```bash
.venv/bin/python tools/gloc_pipeline.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/sub_best.txt \
    --workers 8 --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 100 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002659
```

**99.9381 / SR@fine 1.000 / mean e_t 1.585 mm** on dev Track A. Three pieces on
top of the H7 pipeline, each measured separately in `docs/EXPERIMENTS.md`:

- tuned ICP (`--crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 100`) — H8
- Geman-McClure robust kernel at scale 0.02 — H9
- `--bias-x-m 0.002659`, the constant map-frame offset — H12

The ICP-variant flags (`--icp-solver custom`, `--icp-dof`, `--icp-weights`,
`--icp-objective`, `--icp-robust`) exist for the H10/H11 experiments; all of them
scored below the line above, and every one defaults to the open3d path so the
command above is unaffected by their presence.

## 11a. Camera: item catalog, vision-only benchmark, map-crop harness (H13)

Everything camera-side lives in `tools/item_vision.py` (HSV item detector,
lidar→camera projection, pose arc). No learned model in the pipeline; the
CNN row of the benchmark needs `onnxruntime` + `onnx` in the venv
(`.venv/bin/pip install onnxruntime onnx` — then `.venv/bin/pip uninstall numpy`
if pip dragged a numpy 2.x in, so the system numpy is used again).

### Build the item catalog (dev, needs GT)

```bash
.venv/bin/python tools/item_catalog.py --scenarios scenarios/dev/A \
    --gt scenarios/dev/gt/A.txt --out out/items --map map/prior_map.pcd
```

Writes `out/items/catalog.json`, `detections.png` (contact sheet) and
`item_map.png`; prints how many items are seen from ≥ 2 frames (the
leave-one-out coverage). Currently 3 items, each seen from one frame.

### Vision-only benchmark (photo → top-M → ICP, no FFT search)

```bash
C="--scenarios scenarios/dev/A --map map/prior_map.pcd --catalog out/items/catalog.json --gt scenarios/dev/gt/A.txt"
.venv/bin/python tools/vision_loc.py $C --out out/sub_vis_items_loo.txt                          # leave-one-out (default)
.venv/bin/python tools/vision_loc.py $C --out out/sub_vis_items_insample.txt --no-loo            # in-sample upper bound
.venv/bin/python tools/vision_loc.py $C --out out/sub_vis_items_photo.txt --no-loo --range-source photo
.venv/bin/python tools/vision_loc.py $C --out out/sub_vis_cnn_loo.txt --mode cnn                 # MobileNetV2 retrieval ablation
```

- `--M` arc samples per (detection, item) pair (default 72); `--range-source
  {lidar,photo}`; `--mode cnn` needs `--onnx out/models/mobilenetv2-12-feat.onnx`
  (MobileNetV2 from the ONNX model zoo with the 1280-d pooled feature exposed as
  a second output; fetched once at dev time, runtime stays offline).
- Uncovered scenarios get no submission line, so `eval/score.py` charges L = 1
  for them — that is the honest vision-only score.

### Map-crop heuristic harness (pipeline untouched)

```bash
.venv/bin/python tools/gloc_vision_crop.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --catalog out/items/catalog.json --out out/sub_vcrop.txt --workers 8
# regression: the off-switch must reproduce gloc_pipeline.py byte-for-byte
.venv/bin/python tools/gloc_vision_crop.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/sub_vcrop_off.txt --workers 8 --no-vision-crop
.venv/bin/python tools/gloc_pipeline.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/sub_gloc_ref.txt --workers 8
diff out/sub_gloc_ref.txt out/sub_vcrop_off.txt && echo OFF-SWITCH BYTE-IDENTICAL
```

- `--crop-margin-m` (10) padding around the rig circle(s); `--fallback-fitness`
  (0.35) reruns the full search when the crop's best ICP fitness is below it;
  `--loo` uses the leave-one-out catalog (dev honesty check). Exposes only
  `--k --nms-radius-m --lambda --bias-x-m --bias-y-m` of the pipeline's flags;
  everything else runs at the pipeline defaults.
- Per-scenario log shows `[full|crop|fallback map=NN%]`.

## 11b. `gloc_pipeline_v2.py` — testbed for `docs/slight_refinement.md`

A copy of `gloc_pipeline.py` with three extra flags, added to test the three
untested ideas from that document. The validated pipeline is untouched; with all
three flags at their defaults v2 reproduces it byte-for-byte.

```bash
# guard: v2 defaults == v1
.venv/bin/python tools/gloc_pipeline_v2.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/v2/guard.txt --workers 8 \
    --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 --normal-max-nn 100 \
    --robust-kernel gm --kernel-scale 0.02
diff out/v2/guard.txt out/rk/gm_0.02.txt     # must be empty
```

- `--icp-solver gicp` — generalized ICP, KNN(20) covariances. Measured worse
  (H14); ignores `--robust-kernel` and the normal parameters.
- `--icp-voxel-m 0.12` — voxel-downsample the scan for refinement only. Looks
  like a gain (+0.018) until the H12 bias correction is applied, then it is a
  loss — it absorbs part of the offset rather than removing it.
- `--band-weights 1,1,2,2,1` — arbitrary 5-vector; `new`/`legacy` still work.

### Current best overall (99.9465)

```bash
.venv/bin/python tools/gloc_pipeline_v2.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/v2/final_v2.txt \
    --workers 8 --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002998
```

**99.94647 / SR@fine 1.000 / mean e_t 1.379 mm.** Uses no v2-only flag —
`tools/gloc_pipeline.py` with the same arguments produces a byte-identical file.

## 12. Parameter benchmarks (`bench_param.py`)

Sweeps one pipeline parameter across the two reference arms and writes a
comparison table. Reusable: `--param X` maps to the pipeline's `--X`.

```bash
.venv/bin/python tools/bench_param.py \
    --param crop-radius-m --values 5,8,10,12,15,20,25,30,50
```

- Arms: **baseline** (`bl_bbs` numerics: `--k 1 --lambda 0 --band-weights legacy
  --match-dist-m 0.3 --normal-max-nn 30`) and **blend** (adds `--k 5
  --nms-radius-m 2.5 --lambda 1.37`). Restrict with `--arms blend`.
- Writes submissions and `table.md` to `out/bench/<param>/`. Existing runs are
  skipped, so an interrupted sweep resumes.
- Self-checking: the baseline arm at the reference value must be byte-identical
  to `out/sub_bbs.txt` (`GUARD PASS`) and both arms print an `ANCHOR` line
  against their known score (97.7411 / 99.4922).
- Columns: score, SR@fine, sec/scene (from the run's own meta sidecar), mean and
  median e_t, mean e_r, and the along/cross-aisle split.

Results are logged in [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md) — H15 onward.

## 13. Robustness: degraded real scans (H16 onward)

Degrade the 40 real scans over their exact 32x1800 beam grid — returns are only
ever removed, never invented, so the ground truth stays exact. This is the
validation basis going forward; synthetic generation is parked
(`docs/synth_research.md`).

```bash
# one degraded set
.venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
    --output degraded/ring-drop-top/12/A --mode ring-drop-top --num-rings 12

# sweep a mode across levels for one or more methods
.venv/bin/python tools/robustness_sweep.py --mode ring-drop-top --levels 0,8,12,16,20 \
    --methods shipped_bbs,gloc_v2 --out-dir out/robustness/ring-drop-top
```

- Modes: `random-dropout --fraction`, `sector-occlusion --width-deg`,
  `range-clip --max-range-m`, `ring-drop-top|bottom|random --num-rings`,
  `compound`. Seeded modes take `--seeds 0,1,2`.
- `--methods` takes presets (`shipped_bbs`, `blend`, `gloc_v2`, `bl_ga`, ...) or
  `name::cmd` templates with `{scenarios} {map} {out} {workers}` placeholders,
  so any flag variant can be scored without editing the tool.
- `--resume` reuses degraded trees and finished rows. `--dry-run` prints the
  command matrix.

### The standing gate (run this for every pipeline change)

```bash
.venv/bin/python tools/robustness_gate.py --method gloc_v2
```

Four rows: clean, random-dropout 0.30, ring-drop-top 8, sector-occlusion 180.
The first three are gated (SR@fine 1.000 and score >= 99.5); the severe row is
tracked only. Exit code 1 on failure.

### The lambda sweep (H17)

Production ships `--lambda 0`. Sweep it with everything else fixed, on the two
damage levels where production fails:

```bash
./out/robustness/lambda_phase1.sh      # lam in {0,0.3,1,1.37,3,5,10,30} x {ring-drop 12, sector 180}
```

Adoption rule, fixed before the run: most scenarios recovered summed over
levels, none lost that lambda=0 kept, level-0 byte-identical to
`out/v2/final_v2.txt`; ties to the smallest lambda.

## 14. Stress suite (H18)

Ten degradations of the 40 real scans, defined in `tools/stress_manifest.json`
(edit the manifest, not the tool). Six use existing degrade modes; four are new:
`range-clip-near --min-range-m`, `ring-decimate --keep-every`,
`az-decimate --keep-every`, `range-noise --sigma-m` (the only mode that moves
points — along the ray, pose unchanged, labelled additive).

```bash
# anchor: reference baseline + production on the core suite (one level per test)
.venv/bin/python tools/stress_suite.py run --suite core --methods shipped_bbs,gloc_v2 --ref gloc_v2

# rebuild the matrix from finished rows without running anything
.venv/bin/python tools/stress_suite.py report --suite core --methods shipped_bbs,gloc_v2 --ref gloc_v2

# the full matrix (every level and seed) -- run once per production candidate
.venv/bin/python tools/stress_suite.py run --suite full --methods shipped_bbs,gloc_v2

# sweep one parameter's manifest values on core (revise the manifest first)
.venv/bin/python tools/stress_suite.py sweep --param lambda
.venv/bin/python tools/stress_suite.py sweep --param band-weights   # routes to gloc_pipeline_v2.py
```

- Output under `out/stress/<suite>/<NN_test>/` (the sweep tool's layout) and one
  collated `matrix.md`; cells are `SR/40 score (+recovered/−lost vs --ref)`.
- `--dry-run` prints the command matrix. Everything is `--resume`d.
- Compound levels are `fraction:width_deg` (e.g. `0.20:90`). Method templates
  containing commas are joined with `;` automatically.
- `tools/stress_manifest_harsh.json` is the same suite one or two notches
  harsher (H22); pass `--manifest tools/stress_manifest_harsh.json --root
  out/stress/harsh_<name>`.
- Parallelism rule: split tests across lanes (`--tests 1,2,3,4` etc.), 3 lanes
  × 6 workers; never more than 19 workers in total (60 % of the 32 cores).
- The tuning protocol these feed is written in `docs/EXPERIMENTS.md` H18.

## 15. Current production (H24, re-qualified H26) — z-frame fix, legacy bands, match 0.1

```bash
.venv/bin/python tools/gloc_pipeline_v2.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/sub_final.txt \
    --workers 8 --band-z-shift --band-weights legacy \
    --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.1 \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --bias-x-m 0.002999
```

> **Selection values are `--k 3 --lambda 0.3` (H28 adoption; they are now the
> pipeline defaults in v2 / v3 / gicp / gicp_v2). Never write `--lambda 0` in
> a new command.** On clean dev this is byte-identical to the old `--k 5
> --lambda 0` (guard: `out/h28/`); under damaged scans it recovers +5
> scenarios and loses none (H19/H20) and runs 3 ICPs per scan instead of 5.
> `--k 5 --lambda 0` appears elsewhere in this file only inside guard
> commands that reproduce pre-H28 files.

dev **99.9464 / 40**. `--band-z-shift` shifts the sensor-frame scan by +1.0 m
before height-band slicing (the stock `bl_bbs` bug; see H24). `--band-weights
new` (`[1,2,2,1,1]`) is retired — it was compensating for that bug.

`scenarios/latest_scenarios/dev/A` (GT `dev/gt/gt.txt`, 300 scans) is
**synthetic** and not representative — smoke test only. Numbers there: this
command 94.37 / 293; with `--match-dist-m 0.3` 97.25 / 293 (the 0.3
recommendation an earlier revision drew from it is withdrawn); stock baseline
86.65 / 252; old `[1,2,2,1,1]` config 75.31 / 216.

Head-to-head runs against the co-worker's pipeline are under `out/h2h/`.

## 16. `gloc_pipeline_gicp.py` — generalized ICP refinement (H25)

Separate pipeline: v2's search half unchanged, refinement is GICP only (no
point-to-plane, no custom solver, no `--normal-*` flags). v2's `--icp-solver
gicp` fed open3d raw KNN(20) covariances, which open3d never regularises, so
that was not Segal-style GICP and its epsilon was inert; this file exposes both
models.

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
# guard: raw covariances, KNN 20, per-crop estimate == v2 --icp-solver gicp (byte-identical)
.venv/bin/python tools/gloc_pipeline_gicp.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/gicp/guard.txt --workers 6 \
    --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.3 --band-weights new \
    --gicp-cov raw --gicp-knn 20 --map-cov crop
diff out/gicp/guard.txt out/v2/a_gicp_md03.txt && echo GUARD BYTE-IDENTICAL

# H25 dev best: raw covariances, knn 10, coarse-to-fine window 0.3 -> 0.1
.venv/bin/python tools/gloc_pipeline_gicp.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/gicp/final_gicp.txt --workers 6 \
    --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.3,0.1 --band-weights new \
    --gicp-cov raw --gicp-knn 10 --bias-x-m 0.002237
# -> 99.9535 / 40 / mean e_t 1.155 mm  (H14 champion: 99.9465 / 1.379 mm)
# H28: --k 3 --lambda 0.3 are the defaults; byte-identical to the K5/lambda0 file this was first made with

# same refinement under the H24 search flags (compare out/h2h/z_dev_md03_bias.txt, 99.9411)
.venv/bin/python tools/gloc_pipeline_gicp.py --scenarios scenarios/dev/A \
    --map map/prior_map.pcd --out out/gicp/bench/gicp_dev_bias.txt --workers 6 \
    --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.3,0.1 \
    --band-z-shift --band-weights legacy --gicp-cov raw --gicp-knn 10 --bias-x-m 0.002247
# -> 99.9533 / 1.159 mm; LOO 1.176 vs 1.535 mm, 600/600 paired splits
```

### Benchmark (H25): shipped bbs vs gloc_v2 vs gloc_gicp, real data only

```bash
# clean dev table from existing submissions
.venv/bin/python tools/bench_methods.py --set "dev 40::scenarios/dev/gt/A.txt" \
    --method "shipped bl_bbs::out/sub_bbs.txt" \
    --method "gloc_v2 (H14)::out/v2/final_v2.txt" \
    --method "gloc_gicp (H25)::out/gicp/final_gicp.txt" --out out/gicp/bench/clean.md
# core stress suite for the GICP preset (3 lanes x 6 workers), then one matrix
./out/stress/core_gicp.sh        # = stress_suite.py run --methods gloc_gicp --tests ... --no-report
.venv/bin/python tools/stress_suite.py report --suite core \
    --methods shipped_bbs,gloc_v2,gloc_gicp --ref gloc_v2 --out-md out/stress/core/matrix_gicp.md
# fair timing: both pipelines concurrently, 6 pinned workers each
./out/gicp/bench/timing.sh       # gloc_v2 11.2 s/scene, gloc_gicp 14.0 s/scene (wall, incl. precompute)
# per-stage, one core, precompute excluded: search 7.9 s; refine K=5 32.6 s (p2plane) vs 45.2 s (gicp)
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python tools/time_refine.py --workers 6 --out out/gicp/bench/time_refine.json
```

- `gloc_gicp` is a `robustness_sweep.py` preset (anchor 99.9535), so
  `robustness_gate.py --method gloc_gicp` works too.
- `scenarios/latest_scenarios` is **synthetic** — never benchmark on it.
- Fixed in passing: `robustness_sweep.py --resume` used to drop the other
  methods' rows from `results.csv` when run with a subset of `--methods`.

- `--gicp-cov raw|plane` — `raw` = `estimate_covariances` used as-is (v2);
  `plane` = estimate normals only and let open3d build `diag(eps,1,1)`
  covariances from them (the paper's GICP). Default `raw` (the H25 winner; also the guard path).
- `--gicp-knn N` (10; the guard passes 20) and `--gicp-cov-radius R` (0 = pure KNN; >0 = Hybrid
  with `max_nn=N`) — the neighbourhood behind either model.
- `--gicp-epsilon` (1e-3) — live only with `plane`. 1e-2 is worse at every knn.
- `--match-dist-m 0.3,0.1` — a comma list is a coarse-to-fine schedule, each
  stage running `--icp-iters` from the previous pose. **Required for GICP**: the
  FFT peak can sit ~0.28 m off along the aisle and a lone 0.1 m window leaves
  GICP parked at the init (000019/27/31/36); a lone 0.3 m window is 2x less
  accurate. Three-stage ladders are paired ties with `0.3,0.1`.
- `--map-cov crop|global` — estimate on each 25 m crop (v2) or once on the
  whole map in the worker and slice per crop. Paired tie in accuracy
  (248/600); halves refinement time (one-off ~47 s per worker on the 8.8 M
  map, then ~13–25 s vs 27–37 s per scenario's 5 candidates, one core).
- `--icp-voxel-m` — 0.06 helps the corrected error (1.105 vs 1.171 mm) but
  only 449/600 paired; 0.12 has the best raw score and is worse corrected
  (bias absorption, as H14). Not adopted.
- `--robust-kernel`/`--kernel-scale` — dead for GICP at every scale (0.02 to
  2): the kernel discards the along-aisle residuals the wide stage exists to
  use, and the slides come back.
- Crop radius held at the ICP-tuned 25 m; final window 0.1 m.
- Sweep lanes: `out/gicp/sweep1.sh` (model × KNN × eps at 0.1), `sweep1c.sh`
  (the schedule grid), `sweep2.sh` (map-cov / voxel / kernel / ladders),
  `final.sh`. 3 lanes × 6 workers, ~4.5–7 min per run with threads pinned.
  Results: `docs/EXPERIMENTS.md` H25.

### Bias-corrected comparison (`bias_loo.py`)

Judges any submission the way the champion was chosen (H12/H14): fitted
x-bias, leave-one-out corrected e_t, std of dx, and with `--ref` the paired
20/20 split-half over 600 seeded splits with the win count (adoption bar
> 550/600).

```bash
.venv/bin/python tools/bias_loo.py out/gicp/*.txt --ref out/v2/nn10_gm.txt --md
# anchor: the champion at bias 0 must give LOO e_t 1.394 mm
.venv/bin/python tools/bias_loo.py out/v2/nn10_gm.txt
```

## 17. Map-agnostic add-ons (H26) — `map_precompute.py`, `gloc_pipeline_v3.py`, `make_variant_map.py`

Design: `docs/MAP_AGNOSTIC.md`. v3 = v2 + flags that are all off by default;
with them off it is byte-identical to v2 (guard: `cmp` against a v2 run with
the same flags). Existing pipelines untouched.

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1

# 1. one pass per map: profile JSON (md5-guarded) -- floor/ceiling planes, z
#    histogram, histogram-derived bands, per-band occupancy / block-CV / ACF,
#    block-CV weights, structural periods, NMS radius, K suggestion (~30 s)
.venv/bin/python tools/map_precompute.py --map map/prior_map.pcd \
    --calib scenarios/dev/A/000000/calib.json --out map/prior_map.profile.json

# 2. production flags, v3 (identical to the section-15 command)
ICP="--band-z-shift --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 \
     --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02"
.venv/bin/python tools/gloc_pipeline_v3.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/v3/ident_off.txt --workers 8 --band-weights legacy $ICP
cmp out/v3/ident_off.txt out/h2h/z_dev_f1.txt     # v2 reference (bias 0): must be identical

# 3. the add-ons, one at a time
#    --batch-bands            one inverse FFT per heading      (byte-identical on dev)
#    --coarse-to-fine 60      1 m coarse pass + exact 0.25 m local re-scoring (byte-identical on dev)
#    --auto-sensor-height --z-source floor|icp   per-scan floor fit; z = fit + profile floor_z, or ICP's z
#    --profile P [--profile-bands auto|stock] [--band-weights profile] [--profile-nms] [--profile-k]
#    --range-from-calib       query extent from calib.json (no-op on the 70 m rig)
#    --match-dist-m 0.3,0.1   ICP window schedule (absorbs a one-cell-off search peak)
.venv/bin/python tools/gloc_pipeline_v3.py --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out out/v3/full.txt --workers 8 $ICP --profile map/prior_map.profile.json \
    --profile-bands stock --band-weights profile --auto-sensor-height --z-source floor \
    --batch-bands --coarse-to-fine 60 --range-from-calib

# 4. GT-exact variants that break the hardcoded assumptions on purpose
.venv/bin/python tools/make_variant_map.py --scenarios scenarios/dev/A --gt scenarios/dev/gt/A.txt \
    --map map/prior_map.pcd --name rig --rig-dz -0.3                 # rig 1.3 m high; GT tz = 1.3
.venv/bin/python tools/make_variant_map.py --scenarios scenarios/dev/A --gt scenarios/dev/gt/A.txt \
    --map map/prior_map.pcd --name rot90 --rotate-deg 90 --translate 300,200,0.7   # map + GT moved
.venv/bin/python tools/map_precompute.py --map out/variants/rot90/map.pcd \
    --calib scenarios/dev/A/000000/calib.json --out out/variants/rot90/map.profile.json
# score a variant with its own GT
.venv/bin/python tools/icp_metrics.py --submission out/v3/rig_ash.txt --gt out/variants/rig/gt/A.txt
```

Results table: `docs/EXPERIMENTS.md` H26.

### Synthetic 300, on explicit request only (H25 addendum)

```bash
./out/gicp/synth300/run.sh     # three GICP configs on scenarios/latest_scenarios (synthetic)
.venv/bin/python tools/bench_methods.py --set "latest 300 (SYNTHETIC)::scenarios/latest_scenarios/dev/gt/gt.txt" \
    --method "shipped bl_bbs::out/latest/sub_bbs.txt" \
    --method "gloc_v2 H24::out/h2h/z_300_md0.3.txt" \
    --method "gloc_gicp 0.5,0.3::out/gicp/synth300/h24flags_0503.txt"
```
GICP loses there on accuracy (36 vs 23 mm hits median at its best window); see H25 addendum.

## 18. `gloc_pipeline_gicp_v2.py` — the H25 GICP config, 7× faster, same poses (H27)

gicp_v2 = `gloc_pipeline_gicp.py` + default-off flags. Flags off ⇒ byte-identical
to it (guard below). Exact speed-ups: `--lazy-k` (skip refinements that cannot
win the blend; at λ 0 only rank 0 is refined), `--map-cov global --cov-cache DIR`
(whole-map covariances stored once per map md5), `--batch-bands`,
`--coarse-to-fine 60`. Map-agnostic flags as v3 (§17).

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
B="--scenarios scenarios/dev/A --map map/prior_map.pcd --workers 4 --k 5 --lambda 0 \
   --crop-radius-m 25 --match-dist-m 0.3,0.1 --band-weights new --gicp-cov raw --gicp-knn 10"

# guard: flags off == gloc_pipeline_gicp.py
.venv/bin/python tools/gloc_pipeline_gicp_v2.py $B --out out/gicp_v2/off.txt
cmp out/gicp_v2/off.txt out/gicp/sch_raw_k10.txt && echo IDENTICAL       # 99.9094, 6.67 s/scan

# fast: same poses as `--map-cov global` (H25 tie, 99.9083), 0.96 s/scan
FAST="--lazy-k --map-cov global --cov-cache out/cov_cache --coarse-to-fine 60 --batch-bands"
.venv/bin/python tools/gloc_pipeline_gicp_v2.py $B $FAST --out out/gicp_v2/fast.txt
cmp out/gicp_v2/fast.txt out/gicp_v2/global.txt && echo IDENTICAL
# first run per map writes out/cov_cache/<md5>.raw_knn10.f32.npy (211 MB, 47 s); later runs load it in ~1 s

# with the dev bias (the H25 headline number, now at 1 s/scan)
.venv/bin/python tools/gloc_pipeline_gicp_v2.py $B $FAST --bias-x-m 0.002237 --out out/gicp_v2/fast_bias.txt

# map-agnostic stack on GICP (needs the map's profile, §17; refused if the md5 differs)
AG="--band-z-shift --profile map/prior_map.profile.json --profile-bands stock --band-weights profile \
    --auto-sensor-height --z-source floor --range-from-calib"
.venv/bin/python tools/gloc_pipeline_gicp_v2.py $B $FAST $AG --out out/gicp_v2/dev_ag.txt   # 99.9053
# rig / rot90 variants: same, with out/variants/<name>/{A,map.pcd,map.profile.json}; score with their gt/A.txt

# lambda 0.3 with lazy-k: 153/160 refinements skipped, byte-identical to full K
.venv/bin/python tools/gloc_pipeline_gicp_v2.py $B $FAST --lambda 0.3 --out out/gicp_v2/lam03_lazy.txt
```

Rejected: `--gicp-cov-radius profile` (Hybrid radius cap, 99.65, 0/600). Results
and the stage-by-stage profile: `docs/EXPERIMENTS.md` H27.

## 19. H30 fixes in v3 / gicp_v2 (built, not yet benchmarked)

Default-off flags added to `tools/gloc_pipeline_v3.py` and
`tools/gloc_pipeline_gicp_v2.py` (`docs/SUBMISSION_PLAN.md` §2). Both files now
pin `OMP/OPENBLAS/MKL/NUMEXPR_NUM_THREADS=1` themselves (an explicit env value
wins), accept `--workers auto`, and write peak RSS to the sidecar.

```bash
# 3-scan smoke used for the crash + byte-identity check (out/smoke3)
S=out/smoke3; mkdir -p $S/A; for id in 000000 000014 000031; do ln -s $PWD/scenarios/dev/A/$id $S/A/$id; done
B="--scenarios $S/A --map map/prior_map.pcd --band-z-shift --band-weights legacy --match-dist-m 0.1 \
   --crop-radius-m 25 --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --workers 3"
.venv/bin/python tools/gloc_pipeline_v3.py $B --out $S/off.txt
.venv/bin/python tools/gloc_pipeline_v3.py $B --rig-calib --gravity-align --crop-index --preslice-bands \
    --map-cache out/map_cache --coarse-to-fine 60 --batch-bands --out $S/on.txt
cmp $S/off.txt $S/on.txt            # identical (dev rig: T_base_lidar = I, gravity = -z)

# whole-map normals for p2plane (rohit-vr C10 ported): cache miss == cache hit; a tie vs per-crop, not identity
.venv/bin/python tools/gloc_pipeline_v3.py $B --workers auto --map-normals global \
    --normals-cache out/normals_cache --map-cache out/map_cache --crop-index --out $S/gn.txt

# gicp_v2: same flags (+ its cov cache); identical with --map-cov crop, the H25 tie with global
.venv/bin/python tools/gloc_pipeline_gicp_v2.py --scenarios $S/A --map map/prior_map.pcd --band-z-shift \
    --band-weights legacy --match-dist-m 0.3,0.1 --crop-radius-m 25 --gicp-cov raw --gicp-knn 10 --workers 3 \
    --rig-calib --gravity-align --crop-index --preslice-bands --map-cache out/map_cache \
    --coarse-to-fine 60 --batch-bands --out $S/g_on2.txt

# --extent-cap max|none changes numerics: run only as an experiment (SUBMISSION_PLAN §3.3)
```

Pending (needs approval to run): full-dev identity of every flag, variant
suite (`rig`, `rot90`, non-identity `T_base_lidar`, roll, 1×8 strip, 2×2
tile, small room), timings and RSS, the decision run of §3.1.

## 20. Equal-conditions compute benchmark (H31)

```bash
out/h30/bench_equal.sh            # idle box, 8 workers each, one at a time; shipped bbs (unpinned, pinned),
                                  # gicp_v2 fast stack (cold, warm), v3 fast stack (cold, warm)
# one RSS instrument for every method:
.venv/bin/python tools/rss_sampler.py --out run.rss.json -- .venv/bin/python baselines/bl_bbs/run.py ...
```
Results: `docs/EXPERIMENTS.md` H31; artefacts `out/h30/bench_equal/`.

## 21. Phase A flags (H32; built, not benchmarked)

All default off. gicp_v2 unless noted. Run list and decision rules: `docs/SUBMISSION_PLAN.md` §6.
```bash
--coarse-cell auto            # coarse cell from the map extent (both files)
--yaw-coarse-deg 6            # coarse headings at 6 deg, exact +/-3 deg re-score (both)
--band-reweight scan          # per-scan band weights from the scan's band shares (needs --profile; both)
--farclip-fallback            # H29 detector -> K 10 on far-clipped scans
--alias-lambda 3 [--alias-min-pct 0.9]     # lambda 3 when the runner-up is one map period away and a near-tie
--distinct-lambda 3 [--distinct-thresh 0.15]  # lambda 3 in low-distinctiveness blocks (profile distinct_grid)
--match-from-residual 0.8,0.1,0.5          # stage-2 window from stage-1 residual
--refine hybrid [--hybrid-tau 0.8]         # p2plane+GM then GICP polish
--coarse-tile-m 60            # tiled coarse pass (memory bound on huge maps)
--dump-candidates             # per-scan candidates into the sidecar (both) -> tools/hedge_eval.py
.venv/bin/python tools/hedge_eval.py --gt scenarios/dev/gt/A.txt out/x/dev.txt.meta.json --hell 'out/x/hell/*.meta.json'
.venv/bin/python tools/make_variant_map.py ... --name rbias --range-bias 0.03   # sensor reading 3 cm long
```
Parent-side precompute is automatic with `--cov-cache` / `--normals-cache` (sidecar `precompute_sec_parent`).

## 22. FINAL (frozen, H33) — no pipeline-file edits after this

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
.venv/bin/python tools/map_precompute.py --map map/prior_map.pcd --calib scenarios/dev/A/000000/calib.json --out map/prior_map.profile.json
AG="--band-z-shift --profile map/prior_map.profile.json --profile-bands stock --band-weights profile \
    --auto-sensor-height --z-source floor --range-from-calib --rig-calib --gravity-align \
    --crop-radius-m 25 --match-dist-m 0.3,0.1 --batch-bands --crop-index --preslice-bands --map-cache out/map_cache"
# submission
.venv/bin/python tools/gloc_pipeline_gicp_v2.py --scenarios scenarios/dev/A --map map/prior_map.pcd --workers 8 $AG \
    --gicp-cov raw --gicp-knn 10 --map-cov global --cov-cache out/cov_cache --out out/final/gicp_v2_dev.txt   # 99.9053
# fallback
.venv/bin/python tools/gloc_pipeline_v3.py --scenarios scenarios/dev/A --map map/prior_map.pcd --workers 8 $AG \
    --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 --map-normals global --normals-cache out/normals_cache \
    --out out/final/v3_dev.txt                                                                                 # 99.8787
md5sum -c out/final/FROZEN_MD5.txt     # the two pipeline files are unchanged
```
# Distinct final files (byte-identical copies, H33): tools/final_gicp_pipeline.py, tools/final_p2plane_pipeline.py
# Cold vs warm (out/final/coldwarm): profile 10.1 s; gicp cold 55.4 s / warm 39.0 s for 40 scans (1.39 / 0.97 s/scan, 20.8 s parent covariances);
# p2plane cold 50.9 s / warm 33.4 s (1.27 / 0.83 s/scan, 21.1 s parent normals). Cold == warm byte-for-byte.

## 23. H34 three-way dev-hell check (15 scans per set)
```bash
out/h34/run.sh bbs 5 '0[1-5]_*' & out/h34/run.sh bbs 5 '0[6-9]_*' & out/h34/run.sh bbs 5 '1[0-5]_*' &
out/h34/run.sh gicp 4 & out/h34/run.sh p2plane 3 &        # 22 workers, ~12 min; subsets in out/h34/sets
```
Results: `docs/EXPERIMENTS.md` H34 — bbs 87.13 / 187, GICP final 95.29 / 212, p2plane final 95.28 / 212 of 225.

## 24. H35 — 100 fresh synthetic poses (our v2 renderer), frozen pipelines
```bash
.venv/bin/python tools/synth_poses.py --map map/prior_map.pcd --count 100 --n-fresh 100 --n-jitter 0 --fresh-seed 11 --out out/synth100/gt/A.txt
# render in chunks (11 s each): --poses-from <chunk of gt/A.txt> --ownbody-poses out/synth100/gt/A.txt --decimate-m 0.10 --seed 0
.venv/bin/python tools/synth_raycast.py --map map/prior_map.pcd --sensor dev --decimate-m 0.10 --seed 0 --poses-from <chunk> --ownbody-poses out/synth100/gt/A.txt --out out/synth100/partN/A --gt-out out/synth100/partN/gt/A.txt
out/h35/run.sh bbs_a 5 & out/h35/run.sh bbs_b 5 & out/h35/run.sh bbs_c 5 & out/h35/run.sh gicp 4 & out/h35/run.sh p2plane 3 &
```
Results (`docs/EXPERIMENTS.md` H35): bbs 87.47 / 84, GICP final 95.35 / 94, p2plane final 95.36 / 94 of 100. SYNTHETIC — label it.

## 25. Entry point + self-calibration (H36)
```bash
python3 submit.py --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/sub.txt --workers auto [--pipeline p2plane] [--no-selfcal] [--no-map-calibration]
.venv/bin/python tools/sensor_selfcal.py --submission out/sub.txt.pass1.txt --scenarios scenarios/dev/A --map map/prior_map.pcd --out out/sub.selfcal.json --log out/sub.txt.log
.venv/bin/python tools/make_variant_map.py --scenarios scenarios/dev/A --gt scenarios/dev/gt/A.txt --map map/prior_map.pcd --name rbias --range-bias 0.03   # the proof variant
```
dev: `submit.py --no-map-calibration` ≡ `out/final/gicp_v2_dev.txt`; rbias variant: pipeline alone 99.5918 → submit.py 99.8871.
