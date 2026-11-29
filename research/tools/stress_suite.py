#!/usr/bin/env python3
"""Stress suite driver (docs/EXPERIMENTS.md H18): run the ten degradation tests
defined in tools/stress_manifest.json against one or more methods, and collate
one matrix.

Everything is delegated to tools/robustness_sweep.py (one mode per call,
--resume so finished rows and degraded trees are reused), so the metrics, the
level-0 guard and the output layout are exactly the sweep's. This file only
reads the manifest, fans out, and collates.

    # anchor the suite: reference baseline + production, core levels only
    python tools/stress_suite.py run --suite core --methods shipped_bbs,gloc_v2

    # one matrix, cells = SR / score / (+recovered/-lost vs the first method)
    python tools/stress_suite.py report --suite core --methods shipped_bbs,gloc_v2 --ref gloc_v2

    # expand a parameter's manifest values into production+flag methods and run core
    # (NOT run in the H18 build round -- revise the manifest's values first)
    python tools/stress_suite.py sweep --param lambda

Method specs are the sweep's: preset names or 'name::cmd' templates with
{scenarios} {map} {out} {workers} placeholders.
"""

import argparse
import csv
import json
import os
import subprocess
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(THIS_DIR)
PYTHON = os.path.join(REPO, ".venv/bin/python")
SWEEP = os.path.join(THIS_DIR, "robustness_sweep.py")
MANIFEST = os.path.join(THIS_DIR, "stress_manifest.json")
BAR_SR, BAR_SCORE = 1.000, 99.5


def load_manifest(path):
    with open(path) as f:
        return json.load(f)


def test_iters(test, suite):
    """(level, seed-or-None) pairs for one test in one suite."""
    spec = test[suite]
    seeds = spec["seeds"] or [None]
    return [(lv, sd) for lv in spec["levels"] for sd in seeds]


def out_dir_for(root, test):
    return os.path.join(root, f"{test['id']:02d}_{test['name']}")


def run_suite(m, suite, methods, root, workers, dry_run, only=None):
    for t in m["tests"]:
        if only and t["id"] not in only:
            continue
        spec = t[suite]
        cmd = [PYTHON, SWEEP, "--mode", t["mode"], "--levels", ",".join(spec["levels"]),
               "--methods", methods, "--out-dir", out_dir_for(root, t),
               "--workers", str(workers), "--resume"]
        if spec["seeds"]:
            cmd += ["--seeds", ",".join(str(s) for s in spec["seeds"])]
        print(f"[{t['id']:2d} {t['name']}] {t['mode']} levels={spec['levels']} "
              f"seeds={spec['seeds'] or '-'}", flush=True)
        if dry_run:
            print("   ", " ".join(cmd))
            continue
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def read_results(root, test):
    p = os.path.join(out_dir_for(root, test), "results.csv")
    if not os.path.exists(p):
        return {}
    out = {}
    with open(p) as f:
        for r in csv.DictReader(f):
            seed = int(r["seed"]) if r["seed"] not in ("", None) else None
            out[(r["level"], seed, r["method"])] = r
    return out


def lost_set(r):
    return set(x for x in (r.get("scenarios_lost") or "").split(",") if x)


def report(m, suite, methods, ref, root, out_md):
    sep = ";" if ";" in methods else ","
    names = [s.split("::", 1)[0] for s in methods.split(sep)]
    ref = ref or names[0]
    lines = []
    head = "| test | level | " + " | ".join(names) + " |"
    lines += [head, "| --- | --- | " + " | ".join("---" for _ in names) + " |"]
    net = {n: [0, 0] for n in names}
    for t in m["tests"]:
        res = read_results(root, t)
        for lv, sd in test_iters(t, suite):
            base = res.get((lv, sd, ref))
            cells = []
            for n in names:
                r = res.get((lv, sd, n))
                if r is None:
                    cells.append("—")
                    continue
                sr = int(round(float(r["sr_fine"]) * 40))
                cell = f"{sr}/40 {float(r['score']):.2f}"
                if base is not None and n != ref:
                    rec = len(lost_set(base) - lost_set(r))
                    nl = len(lost_set(r) - lost_set(base))
                    net[n][0] += rec
                    net[n][1] += nl
                    if rec or nl:
                        cell += f" (+{rec}/−{nl})"
                cells.append(cell)
            tag = lv + (f" s{sd}" if sd is not None else "")
            lines.append(f"| {t['id']} {t['name']} | {tag} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append(f"Recovered / newly-lost vs `{ref}`, summed over the {suite} suite: "
                 + ", ".join(f"`{n}` +{net[n][0]}/−{net[n][1]}" for n in names if n != ref))
    lines.append("")
    lines.append("Test 10 (range-noise) moves points along the ray; every other test only "
                 "removes returns. Ground truth is exact for all ten.")
    text = "\n".join(lines)
    print(text)
    if out_md:
        with open(out_md, "w") as f:
            f.write(text + "\n")
        print(f"\nwrote {out_md}")


def sweep_methods(m, param):
    """Expand one manifest parameter into production+value method templates."""
    p = m["params"][param]
    prod = m["production"]
    pipeline = prod["pipeline"]
    if param == "band-weights":
        pipeline = "tools/gloc_pipeline_v2.py"    # comma vectors live only in v2
    base = [f for f in prod["flags"]]
    # strip the production value of this flag so the swept value wins
    if p["flag"] in base:
        i = base.index(p["flag"])
        del base[i:i + 2]
    tmpl = (f".venv/bin/python {pipeline} --scenarios {{scenarios}} --map {{map}} "
            f"--out {{out}} --workers {{workers}} " + " ".join(base))
    specs = []
    for v in p["values"]:
        name = f"{param}={v}".replace(",", "-")
        specs.append(f"{name}::{tmpl} {p['flag']} {v}")
    # ';' when any template carries commas (band-weight vectors); the sweep
    # tool switches separator on seeing one
    sep = ";" if any("," in sp.split("::", 1)[1] for sp in specs) else ","
    return sep.join(specs), [s.split("::", 1)[0] for s in specs]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "report", "sweep"])
    ap.add_argument("--manifest", default=MANIFEST)
    ap.add_argument("--suite", choices=["core", "full"], default="core")
    ap.add_argument("--methods", default="shipped_bbs,gloc_v2")
    ap.add_argument("--ref", default=None, help="report: reference method for +/- (default first)")
    ap.add_argument("--param", default=None, help="sweep: parameter name from the manifest")
    ap.add_argument("--root", default=None, help="output root (default out/stress/<suite>)")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out-md", default=None)
    ap.add_argument("--tests", default=None,
                    help="comma-separated test ids to run (default all). Lets two "
                         "invocations on disjoint ids run concurrently -- test dirs are "
                         "independent, so nothing is shared")
    ap.add_argument("--no-report", action="store_true",
                    help="skip the matrix after running (use when lanes run concurrently; "
                         "call `report` once at the end)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    only = {int(x) for x in args.tests.split(",")} if args.tests else None

    m = load_manifest(args.manifest)
    root = args.root or os.path.join("out/stress", args.suite)

    if args.cmd == "run":
        run_suite(m, args.suite, args.methods, root, args.workers, args.dry_run, only)
        if not args.dry_run and not args.no_report:
            report(m, args.suite, args.methods, args.ref, root,
                   args.out_md or os.path.join(root, "matrix.md"))
    elif args.cmd == "report":
        methods, ref = args.methods, args.ref
        if args.param:          # report a sweep: expand the manifest's values
            methods, names = sweep_methods(m, args.param)
            prodname = f"{args.param}={m['params'][args.param]['production']}".replace(",", "-")
            ref = ref or (prodname if prodname in names else names[0])
            root = args.root or os.path.join("out/stress", f"sweep_{args.param}")
        report(m, args.suite, methods, ref, root,
               args.out_md or os.path.join(root, "matrix.md"))
    else:
        if not args.param:
            raise SystemExit("--param required for sweep")
        methods, names = sweep_methods(m, args.param)
        root = args.root or os.path.join("out/stress", f"sweep_{args.param}")
        print(f"sweep {args.param}: {names}")
        run_suite(m, "core", methods, root, args.workers, args.dry_run, only)
        if not args.dry_run and not args.no_report:
            prodname = f"{args.param}={m['params'][args.param]['production']}".replace(",", "-")
            report(m, "core", methods, prodname if prodname in names else names[0], root,
                   os.path.join(root, "matrix.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
