#!/usr/bin/env python3
"""Peak resident memory of a process tree, sampled from /proc every 0.5 s.

Runs a command, samples the RSS of the parent and every descendant while it
runs, and writes one JSON line: peak single-process RSS, peak sum over the
tree, wall time. One instrument for every method in a benchmark, so the
numbers are comparable even for pipelines that do not record their own RSS.

    python tools/rss_sampler.py --out run.rss.json -- python some_pipeline.py ...
"""

import argparse
import json
import os
import subprocess
import sys
import time


def descendants(root):
    """All pids under root (inclusive), via /proc/<pid>/stat parent links."""
    children = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            children.setdefault(int(fields[1]), []).append(int(pid))
        except (OSError, IndexError, ValueError):
            continue
    out, stack = [], [root]
    while stack:
        p = stack.pop()
        out.append(p)
        stack.extend(children.get(p, []))
    return out


def rss_kb(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = args.cmd[1:] if args.cmd and args.cmd[0] == "--" else args.cmd
    t0 = time.time()
    proc = subprocess.Popen(cmd)
    peak_single, peak_sum, peak_n, samples = 0, 0, 0, 0
    while proc.poll() is None:
        pids = descendants(proc.pid)
        vals = [rss_kb(p) for p in pids]
        peak_single = max(peak_single, max(vals) if vals else 0)
        peak_sum = max(peak_sum, sum(vals))
        peak_n = max(peak_n, len(pids))
        samples += 1
        time.sleep(args.interval)
    wall = time.time() - t0
    rec = {"cmd": cmd, "returncode": proc.returncode, "wall_s": round(wall, 2),
           "peak_rss_single_mb": round(peak_single / 1024, 1),
           "peak_rss_tree_mb": round(peak_sum / 1024, 1),
           "peak_processes": peak_n, "samples": samples}
    with open(args.out, "w") as f:
        json.dump(rec, f)
    print(json.dumps(rec))
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
