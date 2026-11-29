# Global Localisation in a Self-Similar Warehouse

**Team ABORRT | Eternal AI GLoc Challenge | TechQuest 2026 · Track A**

A robot is dropped somewhere inside a large warehouse. It has no GPS, no starting position, and no idea which aisle it's in. All it gets is a single 3D LiDAR scan and a map of the building.

The tricky part? The warehouse is full of repeating shelves and identical-looking aisles. A scan from one part of the building can look almost identical to one taken 50 metres away.

We built a LiDAR-based global localisation pipeline to solve this problem, without relying on an initial pose estimate.

**Our final submission localised all 40 development scans correctly, achieving a score of 99.91 with a typical position error of around 2.5 mm, in under a second per scan.**

---

## Demo

**From a single scan to a position on the map.**

![Scan compared against the warehouse map](docs/images/scan_vs_map.png)

**Searching across the warehouse.** The algorithm evaluates possible positions across 120 headings. Brighter regions indicate stronger matches. The circle marks the ground truth, while the X marks the current best estimate.

![Global localisation search sweep](docs/images/search_sweep.gif)

### The environment

A 160 m × 98 m warehouse represented by approximately 8.8 million 3D points.

![Warehouse map](docs/images/map_3d.png)

---

## Results

We evaluated our solution against the organisers' baseline and 3D-BBS (ICRA 2024), a published method designed for 3D point-cloud global localisation.

### Development set (40 scans)

| Metric | Organisers' baseline | Our solution |
|---|---:|---:|
| Correctly localised | 39/40 | **40/40** |
| Score | 97.74 | **99.91** |
| Typical position error | 10 mm* | **2.5 mm** |
| Time per scan | 3.9 s | **0.6–1.0 s** |

*The baseline's typical error excludes its 110 m localisation failure.*

### Comparison with 3D-BBS

| Metric | 3D-BBS | 3D-BBS + our refinement | Ours |
|---|---:|---:|---:|
| Correct within 0.5 m and 5° | 2/40 | 40/40 | **40/40** |
| Score | 77.74 | 99.88 | **99.91** |
| Typical position error | 62 cm | 3.4 mm | **2.4 mm** |
| Time per scan | ~20 s | ~22 s | **0.6–1.0 s** |

Both methods found the correct general area on all 40 scans. Our pipeline achieved comparable or better final accuracy while being approximately 20–30× faster on the same CPU.

The 3D-BBS comparison used its CPU implementation with 8 threads; its GPU implementation could not be compiled on our machine.

### Beyond the development set

- **149/150** correctly localised on the hidden tiebreaker set, scoring 99.08.
- **212/225** successful localisations across 15 degraded-scan test sets, compared to 187 for the organisers' baseline.
- Maintained similar performance on 100 additional synthetic poses.

### Outside the warehouse: KITTI

To check how well the approach transfers, we built the same kind of benchmark from
[KITTI](https://www.cvlibs.net/datasets/kitti/) sequence 07, a public self-driving dataset. The map
comes from the first 946 scans. The 28 test scans come from the end of the drive, where the car
passes its starting point again. The final submission ran unchanged.

| Metric | 3D-BBS | 3D-BBS + our refinement | Ours |
|---|---:|---:|---:|
| Correct area (within 2 m and 5°) | 24/28 | 24/28 | 4/28 |
| Correct within 0.5 m and 5° | 1/28 | 14/28 | 4/28 |
| Time per scan | ~71 s | ~73 s | **3.7 s** |

Here our pipeline performs much worse. Its search relies heavily on overhead structure such as
the warehouse ceiling, roof beams and lamps. A car-mounted LiDAR sees almost nothing above itself,
so the bands it depends on are nearly empty, and the search is drawn towards the most densely
mapped region. 3D-BBS compares full 3D structure and transfers much better. Our method is
specialised for this warehouse setting, not a general street-scale localiser. Details are in
[`research/results/kitti07/`](research/results/kitti07/).

---

## How it works

The pipeline has three main stages: search globally, shortlist candidates, and refine the best matches.

```mermaid
flowchart TD
    S[Single 3D LiDAR Scan] --> L[Height Band Extraction]
    M[Prior Warehouse Map] --> ML[Map Height Bands]

    L --> F[Global FFT Correlation]
    ML --> F

    F --> T[Top 3 Candidate Positions]
    T --> R[GICP Refinement]
    R --> P[Candidate Ranking]
    P --> O[Final Position and Heading]

    classDef input fill:#e3f2fd,stroke:#1565c0,color:#0d1b2a
    classDef search fill:#fff3e0,stroke:#ef6c00,color:#0d1b2a
    classDef refine fill:#e8f5e9,stroke:#2e7d32,color:#0d1b2a

    class S,M input
    class L,ML,F,T search
    class R,P,O refine
```

**1. Global search**

We divide the scan and map into five horizontal height bands, capturing everything from the floor and shelving to the ceiling structure.

For each of 120 possible headings, FFT-based cross-correlation evaluates the scan against the entire map simultaneously. This gives us a ranked set of candidate locations without needing an initial position estimate.

**2. Candidate selection**

Instead of trusting only the highest correlation peak, we retain the three best spatially distinct candidates.

We combine correlation scores with ICP fitness, allowing geometric alignment to break close ties without letting it override a confident global match.

**3. Fine alignment**

Each candidate is refined using Generalized ICP (GICP), with a coarse-to-fine matching schedule.

The refined candidates are then ranked to produce the final position and heading.

---

## Some interesting engineering discoveries

A few things made a much bigger difference than simply changing algorithms.

- **Found a 1 m coordinate-frame bug:** The original baseline divided the LiDAR scan into height bands without accounting for the sensor's 1 m mounting height. Correcting this fixed the hardest development scan, which the baseline had misplaced by 110 m.
- **Made global search 5.2× faster:** Optimised FFT operations, reused map computations, and improved memory handling without changing the search results.
- **ICP fitness isn't always a good ranking metric:** We found that fitness was strongly influenced by how much of the scan fell inside the local map crop. Using it as a standalone ranking metric actually broke several correct localisations. Combining it with global correlation worked much better.
- **Added sensor self-calibration:** The final pipeline estimates LiDAR range bias from scan-to-map residuals, allowing it to correct systematic sensor errors without requiring ground-truth poses.
- **Adapted the pipeline to different maps and sensor configurations:** Map height bands, sensor mounting height, and other parameters are estimated at runtime rather than relying entirely on fixed values.

We also experimented with camera-based matching, synthetic training data, multi-hypothesis localisation, and several ICP variants. Some helped, some didn't. The reasoning and results are documented in the technical write-up.

---

## Robustness and limitations

The system was tested with deliberately degraded scans, including:

- Partial occlusion of the LiDAR field of view.
- Random removal of up to 40% of points.
- Missing laser rings.
- Range clipping and measurement noise.

One particularly difficult case was limiting the LiDAR range to 12 m. This removes much of the ceiling structure, which is often the only reliable way to distinguish otherwise identical aisles.

Some warehouse layouts also remain challenging when their symmetry creates genuinely ambiguous matches.

---

## Running it

The final submission is self-contained and runs on a regular CPU. No GPU or internet connection is required once the map and dependencies are available.

```bash
cd submission

# Set up the environment
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Download the warehouse map
tools/fetch_map.sh

# Run localisation on all 40 development scans
.venv/bin/python run.py

# Evaluate the results
.venv/bin/python eval/score.py \
    --submission submission.txt \
    --gt scenarios/dev/gt/A.txt \
    --track A \
    --out-dir results
```

To use the point-to-plane ICP variant instead:

```bash
.venv/bin/python run.py --pipeline p2plane
```

See [`submission/README.md`](submission/README.md) for additional options.

---

## Repository structure

| Directory | Contents |
|---|---|
| [`submission/`](submission/) | Final frozen solution and execution pipeline |
| [`research/`](research/) | Development code, experiments, benchmarks, and test tools |
| [`reports/`](reports/) | Project reports |
| [`docs/`](docs/) | Technical essay and visualisations |

For a deeper look at the implementation, experiments, failed approaches, and the reasoning behind our design decisions, see the [Technical Essay](docs/TECHNICAL_ESSAY.md).

---

## Built with

Python · NumPy · SciPy · Open3D

---

## References

- A. Segal et al., *Generalized-ICP*, RSS 2009.
- K. Koide et al., *small_gicp: Efficient and parallel algorithms for point cloud registration*, 2024.
- K. Aoki et al., *3D-BBS: Global Localization for 3D Point Cloud Scan Matching Using Branch-and-Bound Algorithm*, ICRA 2024.

Challenge code, baseline implementations, scoring code, and test data are credited in [`NOTICE`](NOTICE).
