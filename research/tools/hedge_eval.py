#!/usr/bin/env python3
"""Offline evaluator for multi-hypothesis hedging (docs/SUBMISSION_PLAN.md
section 6, item 7).

The scorer pays for probability mass on good poses: with weights w_k summing
to <= 1, L = sum_k w_k * L(T_k) + (1 - sum w_k). Whether a second hypothesis
ever helps depends on how often rank 0 is wrong AND rank 1 is right, versus
how often a hedge fires on a correct rank 0 (H1's untuned gate lost 18.7
points that way). This tool replays candidate rules over sidecars written
with --dump-candidates, so rules are chosen on data that has misses without
re-running anything.

    python tools/hedge_eval.py --gt scenarios/dev/gt/A.txt out/x/dev.txt.meta.json \
        --gt-hell scenarios/dev/gt/A.txt out/h30/devhell/gicp_v2/*.meta.json

Rules evaluated: gate on the runner-up's fft_pct (>= g) or on its blended
margin (blended_1 >= blended_0 - m), weight w1 on the runner-up (w0 = 1 - w1).
Reports, per rule: score with and without hedging on each set, fires, and the
"never fires on clean dev" check.
"""

import argparse
import glob
import json
import math

import numpy as np

S_FINE_T, S_FINE_R = 0.5, 5.0


def load_gt(path):
    gt = {}
    with open(path) as f:
        for line in f:
            p = line.split()
            if len(p) >= 13:
                gt[p[0]] = np.array([float(v) for v in p[1:13]]).reshape(3, 4)
    return gt


def loss(x, y, yaw, z, T_gt):
    c, s = math.cos(yaw), math.sin(yaw)
    T = np.eye(4)
    T[0, 0], T[0, 1], T[1, 0], T[1, 1] = c, -s, s, c
    T[0, 3], T[1, 3], T[2, 3] = x, y, z
    G = np.eye(4)
    G[:3, :] = T_gt
    rel = np.linalg.inv(G) @ T
    e_t = float(np.linalg.norm(rel[:3, 3]))
    cos_a = np.clip((np.trace(rel[:3, :3]) - 1.0) / 2.0, -1.0, 1.0)
    e_r = math.degrees(math.acos(cos_a))
    return 0.7 * min(e_t / 2.0, 1.0) + 0.3 * min(e_r / 20.0, 1.0), e_t <= S_FINE_T and e_r <= S_FINE_R


def load_set(meta_paths, gt):
    """[(scenario_id, [candidate dicts with world x/y, loss, fine])]"""
    out = []
    for mp in meta_paths:
        m = json.load(open(mp))
        p = m["params"]
        dumps = p.get("candidates")
        if not dumps:
            continue
        x_min, y_min = p["x_min"], p["y_min"]
        bx, by = p.get("bias_x_m", 0.0), p.get("bias_y_m", 0.0)
        z = 1.0
        for sid, cands in dumps.items():
            if sid not in gt:
                continue
            rows = []
            for c in cands:
                L, fine = loss(c["x"] + x_min - bx, c["y"] + y_min - by, c["yaw"], z, gt[sid])
                rows.append(dict(c, L=L, fine=fine))
            rows.sort(key=lambda r: (r["blended"] is None, -(r["blended"] or -1e9), r["rank"]))
            out.append((sid, rows))
    return out


def evaluate(data, gate_kind, g, w1):
    """Returns (score_single, score_hedged, fires, gains, losses)."""
    Ls, Lh, fires, gains, losses = [], [], 0, 0, 0
    for sid, rows in data:
        r0 = rows[0]
        Ls.append(r0["L"])
        # rank 1 may be unrefined (lazy-K): its grid pose is still a usable
        # second hypothesis (0.25 m cell), so it is NOT skipped here
        r1 = rows[1] if len(rows) > 1 else None
        hedge = False
        if r1 is not None:
            if gate_kind == "fft" and r1["fft_pct"] >= g:
                hedge = True
            if gate_kind == "blend" and r1["blended"] is not None and r0["blended"] is not None \
                    and r1["blended"] >= r0["blended"] - g:
                hedge = True
        if hedge:
            fires += 1
            L = (1 - w1) * r0["L"] + w1 * r1["L"]
            if L < r0["L"] - 1e-9:
                gains += 1
            elif L > r0["L"] + 1e-9:
                losses += 1
            Lh.append(L)
        else:
            Lh.append(r0["L"])
    n = max(1, len(Ls))
    return 100 * (1 - sum(Ls) / n), 100 * (1 - sum(Lh) / n), fires, gains, losses


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gt", required=True, help="GT for the clean set")
    ap.add_argument("clean", nargs="+", help="sidecars (.meta.json) of clean-dev runs with --dump-candidates")
    ap.add_argument("--gt-hell", default=None, help="GT for the degraded sets (default: same as --gt)")
    ap.add_argument("--hell", nargs="*", default=[], help="sidecars of degraded-set runs (globs ok)")
    args = ap.parse_args()
    gt = load_gt(args.gt)
    gt_hell = load_gt(args.gt_hell) if args.gt_hell else gt
    clean = load_set([p for pat in args.clean for p in glob.glob(pat)], gt)
    hell = load_set([p for pat in args.hell for p in glob.glob(pat)], gt_hell)
    print(f"clean scans: {len(clean)}  degraded scans: {len(hell)}")
    miss = sum(1 for _, rows in hell if not rows[0]["fine"])
    r1_ok = sum(1 for _, rows in hell if not rows[0]["fine"] and len(rows) > 1 and rows[1]["fine"])
    print(f"degraded: rank-0 misses {miss}; of those, rank 1 (refined or not) is fine in {r1_ok}")
    print()
    print("| gate | g | w1 | clean single | clean hedged | clean fires | degraded single | degraded hedged | fires | gains | losses |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for kind, gs in (("fft", [0.95, 0.98, 0.99, 0.995, 0.999]), ("blend", [0.005, 0.01, 0.02, 0.05])):
        for g in gs:
            for w1 in (0.1, 0.2, 0.3, 0.5):
                cs, ch, cf, _, _ = evaluate(clean, kind, g, w1) if clean else (0, 0, 0, 0, 0)
                hs, hh, hf, hg, hl = evaluate(hell, kind, g, w1) if hell else (0, 0, 0, 0, 0)
                print(f"| {kind} | {g} | {w1} | {cs:.4f} | {ch:.4f} | {cf} | {hs:.4f} | {hh:.4f} | {hf} | {hg} | {hl} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
