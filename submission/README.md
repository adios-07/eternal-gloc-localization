# Eternal GLoc Challenge — Track A submission

Single-shot lidar localisation against a prior map. One command turns a
directory of scenarios and a map into a submission file.

## Project structure

```
submission/
├── run.py                        ENTRY POINT: `python3 run.py` (dev set) / `python3 run.py --eval`
├── README.md
├── REPORT.pdf                    end-term report
├── requirements.txt              to help generate the env
│
├── tools/                        OUR CODE
│   ├── final_gicp_pipeline.py      submission pipeline
│   ├── final_p2plane_pipeline.py   fallback pipeline
│   ├── map_precompute.py           map profile
│   ├── sensor_selfcal.py           lidar calibration
│   ├── viewer.py                   scenario viewer
│   └── fetch_map.sh                downloads the default prior map into map/
│
├── map/                          PRIOR MAP (not shipped, 202 MB)
│   └── prior_map.pcd               <-- tools/fetch_map.sh downloads it, or put your map here
│
├── scenarios/                    SCENARIOS
│   ├── eval/                       <-- put your scenario folders here (format under "Adding the eval data")
│   └── dev/
│       ├── A/000000 ... 000039       the 40 dev scenarios
│       └── gt/A.txt                  their ground truth
│
├── baselines/                    baselines, unmodified
├── eval/                         scorer, unmodified
├── docker/runtime.Dockerfile     runtime image
├── LICENSE
└── out/                          caches + logs, created on the first run
```

A scenario folder holds `lidar.pcd` and `calib.json` (camera files are
present but unused).

## Environment

Create the environment once (Python 3.12; ~2 GB, a few minutes):

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

The runtime image (`docker/runtime.Dockerfile`) also has everything needed;
run the same commands inside it with `python3.12`.

## Map

The prior map is not in the zip (202 MB). Download it once:

```bash
tools/fetch_map.sh            # -> map/prior_map.pcd, sha256-verified; skips if already present
```

For a different building, put its `.pcd` at `map/prior_map.pcd` or pass
`--map` to `run.py`.

## Run

```bash
source .venv/bin/activate

# 1. dev set (default): scenarios/dev/A + map/prior_map.pcd -> submission.txt
python3 run.py

# 2. eval set: scenarios/eval + map/prior_map.pcd -> submission.txt
python3 run.py --eval

# 3. any paths
python3 run.py --scenarios /path/to/scenarios --map /path/to/map.pcd --out submission.txt

# fallback pipeline (add to any of the above)
python3 run.py --eval --pipeline p2plane
```

## Score

Where ground truth exists (the dev set), score a submission with the
organiser's scorer; it prints the headline score / SR@fine / SR@coarse and
writes an HTML report with per-scenario tables and maps to `results/`:

```bash
python3 eval/score.py --submission submission.txt --gt scenarios/dev/gt/A.txt --track A \
    --map map/prior_map.pcd --out-dir results
```

## Adding the eval data

Put the scenario folders directly under `scenarios/eval/` and the map at
`map/prior_map.pcd` (or pass `--map`):

```
scenarios/eval/
├── 000000/
│   ├── lidar.pcd        the scan
│   └── calib.json       rig calibration
├── 000001/
│   └── ...
└── ...
```

Same layout as `scenarios/dev/A/`; extra files (camera.png, camera_info.json,
meta.json) are ignored. Folder names become the scenario ids in the output.

`--workers auto` (default) uses the available cores. The first run on a new
map builds its profile and caches under `out/` (~25 s extra); later runs reuse
them. Dev set with 8 workers: ~40 s in total (localisation 0.65 s per
scenario, self-calibration ~11 s), ~1.2 GB RAM per worker. Dependencies:
`numpy`, `scipy`, `open3d` (the rest of `requirements.txt` is for the scorer
and baselines); no network access.

`run.py` writes `<out>`, `<out>.log` and `<out>.meta.json` (settings,
timings, self-calibration result). The submission file is one line per
scenario in the challenge format (`<id> 0 1.0 r11 ... tz`).

## What run.py does

1. profiles the map (`tools/map_precompute.py`, once per map, keyed by md5);
2. runs the pipeline: bird's-eye-view occupancy correlation over height bands
   taken from the map profile, over
   120 headings (FFT), top-3 peaks, each refined by GICP with a 0.3 m then
   0.1 m correspondence window, selection by correlation score + 0.3 x ICP
   fitness;
3. estimates the lidar's range bias from the scan-to-map residuals
   (`tools/sensor_selfcal.py`); if it exceeds 5 mm the scans are corrected
   and step 2 repeats.

No per-map constants anywhere: everything is derived from the map and the
scans at run time.

Dev set: 99.91 / 40 of 40 within 0.5 m and 5 degrees (organiser baseline
`bl_bbs`: 97.74 / 39 of 40). Tiebreaker set `tb_d100_rt100` (150 scenarios,
zoned rack heights), scored with the organiser's `tools/run_submission.sh`:
99.08 / 149 of 150 at 0.91 s per scenario (fallback pipeline 99.09 / 149 of
150 at 0.80 s); with the fixed five stock bands it was 83.92 / 122 of 150.
Method, ablations and references are in the
accompanying report. The two pipeline files keep their development
docstrings, which refer to the experiment numbers (H..) used in the report.
