#!/usr/bin/env bash
# Aliasing-HELL test: 4 pipelines x 3 families (clean / far12 / starved),
# 100 lattice-alias poses each. gicp_v2 and v3 first (the comparison that
# matters), then the old champion and the baseline for calibration.
set -euo pipefail
cd "$(dirname "$0")"

PY=.venv/bin/python
MAP=map/prior_map.pcd
GT=out/alias_hell/gt/A.txt
TS=$(date +%Y%m%d_%H%M%S)
LOG=out/alias_hell_run_${TS}.log
echo "run started $(date -Is)" | tee "$LOG"

run_one() {
    local fam=$1 method=$2; shift 2
    local tree="out/alias_hell/A"
    [ "$fam" != clean ] && tree="out/alias_hell/A_${fam}"
    local sub="out/alias_hell_runs/${fam}_${method}/poses.csv"
    mkdir -p "$(dirname "$sub")"
    echo "== $fam/$method" | tee -a "$LOG"
    "$@" --scenarios "$tree" --map "$MAP" --out "$sub" --workers 8 \
        >>"$LOG" 2>&1
    "$PY" eval/score.py --submission "$sub" --gt "$GT" --track A \
        --split "aliashell_${fam}" --method "$method" --out-dir results \
        --no-plots >>"$LOG" 2>&1
    local sj
    sj=$(ls -dt results/aliashell_${fam}_${method}_*/summary.json | head -1)
    echo "   done: $("$PY" -c "import json;print(json.load(open('$sj'))['overall']['score'])")" | tee -a "$LOG"
}

# gicp_v2 (primary)
for fam in clean far12 starved; do
    run_one "$fam" gicp_v2 \
        "$PY" tools/gloc_pipeline_gicp_v2.py \
        --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.3,0.1 \
        --gicp-cov raw --gicp-knn 10 --map-cov global \
        --cov-cache out/cov_cache --lazy-k --batch-bands --coarse-to-fine 60 \
        --band-z-shift --band-weights legacy --bias-x-m 0
done

# v3 (fallback)
for fam in clean far12 starved; do
    run_one "$fam" v3 \
        "$PY" tools/gloc_pipeline_v3.py \
        --k 3 --lambda 0.3 --crop-radius-m 25 --match-dist-m 0.1 \
        --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 \
        --icp-solver open3d --band-z-shift --band-weights legacy --bias-x-m 0
done

# v2 old champion (calibration)
for fam in clean far12 starved; do
    run_one "$fam" v2_99p94 \
        "$PY" tools/gloc_pipeline_v2.py \
        --k 5 --lambda 0 --crop-radius-m 25 --match-dist-m 0.1 \
        --normal-max-nn 10 --robust-kernel gm --kernel-scale 0.02 \
        --bias-x-m 0.002998 --band-weights new
done

# bl_bbs baseline (calibration)
for fam in clean far12 starved; do
    run_one "$fam" bl_bbs \
        "$PY" baselines/bl_bbs/run.py
done

echo "all done $(date -Is)" | tee -a "$LOG"