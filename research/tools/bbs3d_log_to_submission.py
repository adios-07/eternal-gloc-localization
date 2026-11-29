import sys
log, out = sys.argv[1], sys.argv[2]
times = []
with open(out, "w") as f:
    for line in open(log):
        if line.startswith("[Pose]"):
            t = line.split()
            sid, v, ms = t[1], t[2:14], float(t[15])
            f.write(" ".join([sid, "0", "1.0000"] + v) + "\n")
            times.append(ms)
print(len(times), "poses; mean ms", sum(times) / max(1, len(times)), "max", max(times or [0]))
