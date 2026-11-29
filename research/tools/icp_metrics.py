#!/usr/bin/env python3
"""One-line metric summary for a submission, for the ICP refinement series.

Reports the official score and SR@fine (computed with the shipped scorer, not a
re-derived loss formula) alongside the translation-error breakdown that the ICP
experiments are judged on: mean/median e_t and the along-aisle / cross-aisle
split of the translation error.

The aisles run along world x, so |dx| is the along-aisle component and |dy| the
cross-aisle one. Their ratio is the mechanism check: a change that lowers mean
e_t without shrinking the ratio is not fixing the aisle degeneracy, whatever it
does to the score.

Analysis only -- never imported by tools/gloc_pipeline.py, which must stay
self-contained for the submission image.

Usage:
    python tools/icp_metrics.py --submission out/nn/nn100.txt --gt scenarios/dev/gt/A.txt
    python tools/icp_metrics.py --submission out/rk/tukey_0.05.txt \
        --gt scenarios/dev/gt/A.txt --compare out/nn/nn100.txt
"""

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eval"))
from io_formats import load_gt, load_submission          # noqa: E402
from metrics import score_scenario, pose_error, S_FINE_TRANS_M, S_FINE_ROT_DEG  # noqa: E402


def measure(sub_path, gt_path, track="A"):
    gt = load_gt(gt_path)
    sub = load_submission(sub_path, track)

    rows = []
    for sid in sorted(gt):
        hyps = sub.get(sid, [])
        s = score_scenario(sid, gt[sid], hyps, track)
        if hyps:
            primary = max(hyps, key=lambda h: h.weight)
            d = primary.T[:3, 3] - gt[sid][:3, 3]
        else:
            d = np.full(3, np.nan)
        rows.append({"id": sid, "loss": s.loss, "e_t": s.e_t, "e_r": s.e_r,
                     "sr_fine": s.sr_fine, "missing": s.missing,
                     "dx": float(d[0]), "dy": float(d[1]), "dz": float(d[2])})

    loss = np.array([r["loss"] for r in rows])
    e_t = np.array([r["e_t"] for r in rows])
    e_r = np.array([r["e_r"] for r in rows])
    dx = np.abs([r["dx"] for r in rows])
    dy = np.abs([r["dy"] for r in rows])
    summary = {
        "n": len(rows),
        "score": 100.0 * (1.0 - float(np.mean(loss))),
        "sr_fine": float(np.mean([r["sr_fine"] for r in rows])),
        "n_fail": int(sum(1 for r in rows if not r["sr_fine"])),
        "mean_e_t": float(np.nanmean(e_t)),
        "median_e_t": float(np.nanmedian(e_t)),
        "mean_e_r": float(np.nanmean(e_r)),
        "mean_dx": float(np.nanmean(dx)),
        "mean_dy": float(np.nanmean(dy)),
        "ratio": float(np.nanmean(dx) / np.nanmean(dy)) if np.nanmean(dy) else float("nan"),
        "n_dx_dominant": int(np.sum(dx > dy)),
        "worst": max(rows, key=lambda r: (r["e_t"] if np.isfinite(r["e_t"]) else 1e9)),
    }
    return rows, summary


def fmt(summary, label):
    w = summary["worst"]
    return (
        f"{label}\n"
        f"  score      {summary['score']:.4f}   SR@fine {summary['sr_fine']:.3f} "
        f"({summary['n'] - summary['n_fail']}/{summary['n']})\n"
        f"  e_t        mean {summary['mean_e_t']*1000:.3f} mm   "
        f"median {summary['median_e_t']*1000:.3f} mm   "
        f"e_r mean {summary['mean_e_r']:.5f} deg\n"
        f"  anisotropy |dx| {summary['mean_dx']*1000:.3f} mm   "
        f"|dy| {summary['mean_dy']*1000:.3f} mm   "
        f"ratio {summary['ratio']:.2f}   dx-dominant {summary['n_dx_dominant']}/{summary['n']}\n"
        f"  worst      {w['id']}  e_t {w['e_t']*1000:.3f} mm  e_r {w['e_r']:.5f} deg"
    )


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--submission", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--track", default="A")
    ap.add_argument("--compare", help="baseline submission; print per-scenario deltas")
    ap.add_argument("--tsv", action="store_true", help="one tab-separated line, for sweep tables")
    args = ap.parse_args(argv)

    rows, s = measure(args.submission, args.gt, args.track)

    if args.tsv:
        print("\t".join([
            os.path.basename(args.submission), f"{s['score']:.4f}", f"{s['sr_fine']:.3f}",
            f"{s['mean_e_t']*1000:.3f}", f"{s['median_e_t']*1000:.3f}", f"{s['mean_e_r']:.5f}",
            f"{s['mean_dx']*1000:.3f}", f"{s['mean_dy']*1000:.3f}", f"{s['ratio']:.2f}",
            f"{s['n_dx_dominant']}/{s['n']}"]))
        return 0

    print(fmt(s, args.submission))

    if args.compare:
        base_rows, base_s = measure(args.compare, args.gt, args.track)
        print()
        print(fmt(base_s, f"{args.compare}  (baseline)"))
        print(f"\ndelta: score {s['score'] - base_s['score']:+.4f}   "
              f"mean e_t {(s['mean_e_t'] - base_s['mean_e_t'])*1000:+.3f} mm   "
              f"ratio {s['ratio'] - base_s['ratio']:+.2f}")

        base_by_id = {r["id"]: r for r in base_rows}
        drop = [r for r in rows if not r["sr_fine"] and base_by_id[r["id"]]["sr_fine"]]
        if drop:
            print("\n!! S-fine DROPOUTS (each costs ~1.75 score):")
            for r in drop:
                print(f"   {r['id']}  e_t {r['e_t']:.4f} m  e_r {r['e_r']:.4f} deg")

        moved = sorted(rows, key=lambda r: abs(r["e_t"] - base_by_id[r["id"]]["e_t"]), reverse=True)[:5]
        print("\nlargest per-scenario e_t moves (mm):")
        for r in moved:
            b = base_by_id[r["id"]]
            print(f"   {r['id']}  {b['e_t']*1000:8.3f} -> {r['e_t']*1000:8.3f}  "
                  f"({(r['e_t'] - b['e_t'])*1000:+.3f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
