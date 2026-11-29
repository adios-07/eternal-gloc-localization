#!/usr/bin/env python3
"""Bias-corrected comparison of submissions, the way the champion was chosen.

H12 found a constant map-frame x-offset on dev (~+2.7 mm, 40/40 same sign) that
`--bias-x-m` subtracts at output. Any refinement variant therefore has to be
judged on what is left AFTER that constant is removed, and the constant has to
be fitted out of sample or the comparison rewards whatever happens to have the
most consistent bias. This tool makes H14's ad-hoc procedure a fixed one:

  fitted x-bias      mean signed dx over all scenarios
  LOO e_t            for each scenario, subtract the mean dx of the OTHER n-1
                     and take the planar error; report the mean
  std dx             spread of the signed dx -- what actually survives a
                     constant correction (small = consistent)
  gross / LOO hits   scenarios with e_t > --gross-mm (default 20: an ICP that
                     never left its grid-cell init, not a refinement error),
                     and the LOO e_t over the remaining ones -- so a variant's
                     fine accuracy is visible even when a few slides wreck
                     its mean
  split-half vs ref  --ref: 600 seeded paired 20/20 splits (same splits for
                     both submissions), bias fitted on one half, e_t measured
                     on the other; prints held-out mean e_t +- sd and the win
                     count. The pre-registered adoption bar is > 550/600 (H14).

Reuses tools/icp_metrics.py:measure for the per-scenario dx/dy so the numbers
cannot drift from the metric series. Analysis only; nothing imports this.

Usage:
    python tools/bias_loo.py out/gicp/plane_k10_e1e-3.txt --ref out/v2/nn10_gm.txt
    python tools/bias_loo.py out/gicp/*.txt --ref out/v2/nn10_gm.txt --gt scenarios/dev/gt/A.txt
"""

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from icp_metrics import measure  # noqa: E402

N_SPLITS = 600
SEED = 0


def signed_xy(sub_path, gt_path):
    rows, summary = measure(sub_path, gt_path)
    dx = np.array([r["dx"] for r in rows])
    dy = np.array([r["dy"] for r in rows])
    return dx, dy, summary


def loo_e_t(dx, dy):
    """Mean planar error after subtracting, per scenario, the x-bias fitted on
    the other n-1 scenarios (leave-one-out)."""
    n = len(dx)
    bias_others = (dx.sum() - dx) / (n - 1)
    return float(np.mean(np.hypot(dx - bias_others, dy)))


def split_half(dx, dy, splits):
    """Held-out e_t per split: bias fitted on the fit half, error on the other."""
    out = np.empty(len(splits))
    for i, (fit_idx, test_idx) in enumerate(splits):
        b = dx[fit_idx].mean()
        out[i] = np.mean(np.hypot(dx[test_idx] - b, dy[test_idx]))
    return out


def make_splits(n, n_splits, seed):
    rng = np.random.default_rng(seed)
    half = n // 2
    splits = []
    for _ in range(n_splits):
        perm = rng.permutation(n)
        splits.append((perm[:half], perm[half:]))
    return splits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("submissions", nargs="+")
    ap.add_argument("--gt", default="scenarios/dev/gt/A.txt")
    ap.add_argument("--ref", help="reference submission for the paired split-half test")
    ap.add_argument("--splits", type=int, default=N_SPLITS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--md", action="store_true", help="markdown table rows")
    ap.add_argument("--gross-mm", type=float, default=20.0,
                    help="e_t above this counts as a gross miss (default 20)")
    args = ap.parse_args(argv)

    ref = None
    if args.ref:
        rdx, rdy, _ = signed_xy(args.ref, args.gt)
        splits = make_splits(len(rdx), args.splits, args.seed)
        ref = split_half(rdx, rdy, splits)

    if args.md:
        head = ("| submission | score | SR@fine | raw e_t | fitted x-bias | LOO e_t | std dx | "
                "gross | LOO hits |")
        if ref is not None:
            head += " held-out e_t | wins vs ref |"
        print(head)
        print("| --- " * (head.count("|") - 1) + "|")

    for sub in args.submissions:
        dx, dy, s = signed_xy(sub, args.gt)
        if np.isnan(dx).any():
            print(f"{sub}: missing scenarios, skipped")
            continue
        bias = dx.mean()
        loo = loo_e_t(dx, dy)
        hit = np.hypot(dx, dy) <= args.gross_mm / 1000.0
        n_gross = int((~hit).sum())
        loo_hits = loo_e_t(dx[hit], dy[hit]) if hit.sum() > 1 else float("nan")
        cols = [os.path.relpath(sub), f"{s['score']:.4f}",
                f"{s['sr_fine']:.3f} ({s['n'] - s['n_fail']}/{s['n']})",
                f"{s['mean_e_t']*1000:.3f} mm", f"{bias*1000:+.3f} mm",
                f"{loo*1000:.3f} mm", f"{dx.std()*1000:.3f}",
                f"{n_gross}", f"{loo_hits*1000:.3f} mm"]
        if ref is not None:
            held = split_half(dx, dy, splits)
            wins = int(np.sum(held < ref))
            cols += [f"{held.mean()*1000:.3f} +- {held.std()*1000:.3f} mm",
                     f"{wins}/{len(held)}"]
        if args.md:
            print("| " + " | ".join(cols) + " |")
        else:
            labels = ["", "score", "SR", "raw e_t", "x-bias", "LOO e_t", "std dx",
                      "gross", "LOO hits", "held-out", "wins"]
            print("  ".join(f"{l} {c}".strip() for l, c in zip(labels, cols)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
