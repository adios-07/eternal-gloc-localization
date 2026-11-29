# Where Am I? Finding a Robot in a Warehouse Where Every Aisle Looks the Same

A robot is switched on somewhere inside a huge warehouse. It has no GPS and no idea where it is.
It takes **one 3D laser scan** of its surroundings and has to work out exactly where it is standing
and which way it is facing, using a map of the building it was given beforehand.

The catch: the warehouse is built to be confusing. The shelves repeat every few metres and whole
blocks of shelving repeat across the building, so most places look almost identical to some other place.

This is Team **ABORRT**'s solution to the **Eternal AI GLoc Challenge** (TechQuest 2026, Track A).
On the 40 test scans it finds the robot **every time, to within a few millimetres, in under a second**.

---

## Demo

**The robot's view vs. the answer.** Left: the one scan the robot gets. Right: that scan placed
exactly where it belongs in the building.

![The scan on its own, and the scan locked onto the map](docs/images/scan_vs_map.png)

**The search in action.** The robot's scan is compared against every spot in the building at once,
for one direction after another. Brighter means a better match. The circle is the true position;
the X is the best match found so far.

![Trying every heading and every position](docs/images/search_sweep.gif)

---

## The building

A 160 m × 98 m warehouse, mapped as 8.8 million 3D points. Rows of shelving, columns, and a roof
full of beams and lamps.

![The prior map, roof removed](docs/images/map_3d.png)

All 40 test positions, with the arrows showing which way the robot faces. The dashed line is the
one case where the organisers' own method got it wrong, by 110 m, because two spots looked alike.

![Test positions on the map](docs/images/dev_poses.png)

---

## Results

| | Organisers' best method | **Ours** |
| --- | --- | --- |
| Test scans located correctly | 39 of 40 | **40 of 40** |
| Score (out of 100) | 97.74 | **99.91** |
| Typical position error | 10 mm (plus one 110 m miss) | **2.5 mm** |
| Time per scan | 3.9 s | **0.6–1.0 s** |
| Damaged scans located (225 tries) | 187 | **212** |
| Extra hidden test set (150 scans) | — | **149 of 150** |

![How far off each answer was](docs/images/dev_translation_error_cdf.png)

### Against a published method

We also ran [3D-BBS](https://github.com/KOKIAOKI/3d_bbs) (ICRA 2024), a recent method built for
exactly this problem, on the same 40 scans on the same laptop, scored by the same official scorer:

| | 3D-BBS alone | 3D-BBS + our fine alignment | **Ours** |
| --- | --- | --- | --- |
| Right area (within 2 m, the 3D-BBS paper's own test) | 40 of 40 | 40 of 40 | **40 of 40** |
| Right spot (within 0.5 m and 5°, this challenge's test) | 2 of 40 | 40 of 40 | **40 of 40** |
| Score (out of 100) | 77.74 | 99.88 | **99.91** |
| Typical position error | 62 cm | 3.4 mm | **2.4 mm** |
| Time per scan | 20 s (slowest 99 s) | about 22 s | **0.6–1.0 s** |

3D-BBS also finds the right area every time, which is a good independent check that our answers are
right. It does it on a coarse grid, though, and about 20–30× more slowly. Fairness note: 3D-BBS has a
GPU version that its authors report is much faster; it would not compile against this laptop's
compiler, so both methods ran on the CPU with 8 threads. Its settings were the authors' defaults,
with their recommended indoor grid size (0.5 m).

---

## How it works

The robot never knows where it is to begin with, so the method works in three steps: look
everywhere roughly, shortlist the best few spots, then line each one up precisely.

```mermaid
flowchart LR
    S[One 3D scan] --> L[Cut into 5 height layers<br/>floor, shelves, roof]
    M[(Building map)] --> L2[Same 5 layers<br/>for the map]
    L --> F[Compare the scan against<br/>every spot and 120 headings<br/>all at once]
    L2 --> F
    F --> T[Keep the 3 best spots]
    T --> R[Line each one up<br/>to the millimetre]
    R --> P[Pick the winner]
    P --> C{Is the laser<br/>slightly off?}
    C -- yes --> X[Correct the scan<br/>and run again] --> F
    C -- no --> O([Position + heading])

    classDef in fill:#e3f2fd,stroke:#1565c0,color:#0d1b2a
    classDef search fill:#fff3e0,stroke:#ef6c00,color:#0d1b2a
    classDef fine fill:#e8f5e9,stroke:#2e7d32,color:#0d1b2a
    class S,M,L,L2 in
    class F,T search
    class R,P,C,X,O fine
```

**Height layers.** A top-down view of the floor alone looks the same everywhere, but the roof (beams,
lamps, vents) does not. So the scan and the map are each cut into five layers and compared layer by layer.

![The five height layers of the map](docs/images/map_bands.png)

| Step | What it does |
| --- | --- |
| **Compare everywhere** | Slides the scan over the whole map for 120 headings. A maths trick (the Fast Fourier Transform) checks every position at once instead of one by one. |
| **Shortlist** | Keeps the 3 best-matching spots that are far enough apart to be genuinely different places. |
| **Line up precisely** | Nudges the scan around each shortlisted spot until it sits exactly on the map's walls and shelves (a technique called ICP). This turns a 25 cm guess into a millimetre answer. |
| **Pick the winner** | Mostly trusts the broad comparison, but lets the precise fit break near-ties. |
| **Self-check the laser** | Measures whether the laser reads slightly long or short, using only the scans themselves, and corrects for it if needed. |

Two versions ship: one lines up scans with **GICP** (the default, slightly more accurate) and one
with **point-to-plane ICP** (slightly faster and sturdier on very sparse scans). Both found 40 of 40.

---

## What we fixed and found

**A hidden bug in the organisers' code.** The laser sits 1 m above the floor, but the scan was being
cut into layers as if it sat on the floor. Every layer was off by a full metre. Fixing that one line is
what stopped the 110 m mistake.

![Before and after the fix for the hardest scan](docs/images/alias_000014.png)

Left, before the fix: the wrong spot (X) beats the true spot (circle) by half a percent. Right,
after: the true spot wins clearly.

**5× faster search, same answers.** The comparison step was rewritten to produce byte-for-byte the
same results in a fifth of the time.

**A 2.7 mm mismatch in the map itself.** Ten different alignment methods all landed the same
2.7 mm off in the same direction. That is not the methods; the map's coordinates are shifted
slightly from the answer key. We documented it but left it out of the final version, since it only
applies to this one map.

**Works on other buildings.** Layer heights, the laser's mounting height and the laser's reading
error are worked out from the map and scans at run time. On a hidden test building with
different shelf heights, this took the score from 84 to 99.

**Ideas that did not work** (and why) are written up too: using the camera, hedging between several
guesses, training on simulated scans. See the [technical write-up](docs/TECHNICAL_ESSAY.md).

---

## Stress tests

We deliberately damaged the real scans (blocked half the view, dropped 40% of points, cut the range
short, removed whole laser rings) and re-ran everything: 15 kinds of damage × 15 scans.

| Damage | Organisers' method | Ours |
| --- | --- | --- |
| Half the view blocked | 92.9 | **99.8** |
| 40% of points dropped + view blocked + floor missing | 88.0 | **99.7** |
| Only every 4th laser ring kept | 90.4 | **99.9** |
| Anything closer than 8 m removed | 89.7 | **99.9** |
| Everything beyond 12 m removed | 56.6 | **72.6** |

**Where it still struggles:** when the scan is cut off at 12 m, the roof drops out of view and many
spots really are indistinguishable. Starting the alignment from the true answer does not fix it either,
so the information simply is not in the scan. Very symmetric buildings are also hard, where a
spot and its mirror image look the same.

---

## Try it

```bash
cd submission
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
tools/fetch_map.sh            # downloads the 202 MB building map
.venv/bin/python run.py       # localises all 40 test scans  ->  submission.txt  (~1 min)
.venv/bin/python eval/score.py --submission submission.txt \
    --gt scenarios/dev/gt/A.txt --track A --out-dir results
```

Add `--pipeline p2plane` to `run.py` for the second version. More options:
[`submission/README.md`](submission/README.md).

---

## What's in this repository

| Folder | What's inside |
| --- | --- |
| [`submission/`](submission/) | The final, frozen solution. One command, `run.py`, from scans + map to answers. |
| [`research/`](research/) | Everything we built along the way: every pipeline version, test tools, the lab notebook of 36 experiments ([`EXPERIMENTS.md`](research/docs/EXPERIMENTS.md)), and stress-test results. |
| [`reports/`](reports/) | Mid-term and end-term reports. |
| [`docs/`](docs/) | The [technical write-up](docs/TECHNICAL_ESSAY.md) and all figures. |

---

## Built with

Python · NumPy · SciPy · Open3D. Runs on a normal laptop CPU; no GPU and no internet needed.

---

## Credits

The challenge, the baseline methods, the scoring code and the test data are from Eternal AI and
are used under the MIT licence (see [`NOTICE`](NOTICE)).

## References

- A. Segal, D. Haehnel, S. Thrun, *Generalized-ICP*, RSS 2009.
- K. Koide et al., *small_gicp: Efficient and parallel algorithms for point cloud registration*, 2024.
- K. Aoki et al., *3D-BBS: Global Localization for 3D Point Cloud Scan Matching Using Branch-and-Bound Algorithm*, ICRA 2024.
- J. Zhang, Y. Yao, B. Deng, *Fast and Robust Iterative Closest Point*, TPAMI 2021.
