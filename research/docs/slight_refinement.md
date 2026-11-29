# GLoc Track A — Best Configuration (dev score 99.908)

This repository is the stock `eternal-gloc-challenge` `bl_bbs` baseline with six
changes. On the 40-scenario Track A dev split it scores:

| Metric | Value |
|---|---|
| Headline score | **99.908286980** |
| SR@fine | 1.000 (40/40) |
| SR@coarse | 1.000 (40/40) |
| Mean translation error | 2.4100 mm |
| Mean rotation error | ~0.004 deg |

Baseline for comparison: **97.741117** (39/40).

---

## The six changes (already applied in this repo)

### 1. Fast FFT — `baselines/common/bev.py`
`precompute_map_fft` and `correlate_translation_full_precomputed` use SciPy
`rfft2`/`irfft2`, `next_fast_len` padding, and float32. Roughly 2.3x faster,
byte-identical output.

### 2. Floor rasterization — `baselines/common/bev.py`
`rasterize_slice` uses `np.floor` instead of `.astype(np.int64)`, so points just
outside the negative grid edge are rejected instead of silently counted in cell 0.

### 3. Band weights — `baselines/common/bev.py`
`build_slice_bands` returns `[1.0, 1.0, 2.0, 2.0, 1.0]`: the sparse, discriminative
bands (above-rack and sparse ceiling structure) are doubled; the near-uniform floor
and roof deck stay at weight 1.

### 4. GICP refinement — `baselines/common/icp.py`
`refine_pose` uses Open3D `registration_generalized_icp` with KNN(20) covariances
instead of point-to-plane ICP.

### 5. ICP crop radius — `baselines/bl_bbs/run.py`
`ICP_CROP_RADIUS_M = 25.0` (default was 5.0).

### 6. Scan voxel downsample before ICP — `baselines/bl_bbs/run.py`
Inside `run_scenario`, the scan is voxel-downsampled at **0.12 m** for ICP only
(the FFT search still uses the full scan).

---

## How to run

Requires Docker. From the repository root:

```bash
# 1. Build the runtime image
docker build -f docker/runtime.Dockerfile -t eternal-gloc-runtime .

# 2. Fetch the prior map (202 MB, skipped if already present)
./tools/fetch_map.sh

# 3. Run all 40 Track A dev scenarios
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/workspace" -w /workspace eternal-gloc-runtime \
  python3.12 baselines/bl_bbs/run.py \
    --scenarios scenarios/dev/A --map map/prior_map.pcd \
    --out submission.txt --workers 8

# 4. Score with the official scorer
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/workspace" -w /workspace eternal-gloc-runtime \
  python3.12 eval/score.py \
    --submission submission.txt --gt scenarios/dev/gt/A.txt \
    --track A --split dev --out-dir results
```

Expected: `headline score: 99.91` (exact `99.908286980`), `SR@fine: 1.000`,
`SR@coarse: 1.000`.

Runtime on an 8-worker machine: roughly 3.7 s/scenario when the host is idle.

---

## Caveats

- **The band weights are map-dependent.** They encode which height band is
  self-similar on this map, and the exact allocation rests on a single scenario
  (`000014`). On a building of different height or layout the fractional band
  edges reassign structure and the weights may not transfer.
- **The 0.12 m voxel size was selected from the dev curve.** The mechanism
  (downsample before GICP) is general; the exact value is dev-tuned.
- **Safe fallback:** with the original untuned weights `[1,1,1,2,2]` the same
  pipeline scores about **98.14** on dev.
- All numbers are validated on the single dev map only. Re-score on the
  evaluation map before trusting the exact value.
