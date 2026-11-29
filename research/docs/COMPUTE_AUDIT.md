# Compute audit — what a scan pays for, and what provably changes nothing

**Analysis only, from measurements already on disk. No run was made for this
document.** Every number cites its source (an `H` entry in
`docs/EXPERIMENTS.md`, a sidecar under `out/`, or the co-worker's
`../rohit-vr/Eternal-TechQuest/BENCHMARK.md`). Registry of the pipelines this
covers: `docs/PIPELINES.md`. Logged as H28.

## 1. Where a production scan's time goes

`tools/time_refine.py`, 40 dev scans, one core per worker, threads pinned,
search shared between the two refiners (`out/gicp/bench/time_refine.json`,
H25 runtime block):

| stage | v2 production (p2plane + GM, K=5) | gicp (raw knn 10, 0.3→0.1, K=5) |
| --- | --- | --- |
| precompute, once per worker (map load, 5-band raster, FFTs) | 6.8 s | 6.8 s |
| FFT search, 120 headings × 5 bands | 7.9 s (19 %) | 7.9 s (15 %) |
| refinement, 5 candidates | **32.6 s (81 %)** | **45.2 s (85 %)** |
| **per scan** | **40.5 s** | **53.1 s** |

H27's finer split of a GICP scan on one core (`000000`): search ~6 s (21 %),
crop mask 5 × 0.13 s (2 %), **covariance estimation on the five 25 m crops
6–17 s (45 %)**, the GICP solves 5–12 s (30 %). The co-worker's split of a
p2plane K=1 scan (their `docs/EXPERIMENTS.md:79-82, 200-206`): map normals
1.6–1.8 s of 2.92 s — the same shape, one candidate instead of five.

So for both refiners the scan is ~80 % refinement, and refinement is roughly
half neighbourhood estimation on the crop and half solver.

## 2. Computed, and measured to change nothing

Each row: what is computed, the evidence it is output-neutral, its share of
the 40.5 s, and whether a switch already exists.

| # | computed | evidence it is output-neutral | share | already built as |
| --- | --- | --- | --- | --- |
| **1** | **Refinement of candidates 2–5 at λ = 0.** Production runs K=5 with `--lambda 0`. The blend is `fft_pct + λ·fitness`; at λ = 0 rank 0 has `fft_pct = 1` and cannot be beaten, so four ICP runs per scan are discarded unread. | H7: K=5/λ=0 ≡ K=1/λ=0 byte-identical. H20: "at λ = 0 the top FFT peak always wins and K is byte-identically inert". Every production log: "overrode the FFT argmax in 0". H27 `--lazy-k`: 160/160 skipped, `cmp`-identical; sidecar 9.99 → 3.81 s/scene (4 w, same load), CPU 1490 → 537 s. Co-worker `bbs_blend` K=1/3/5 all 99.881095. | **4/5 × 81 % ≈ 64 %** (~26 s of 40.5) | `gloc_pipeline_gicp_v2.py --lazy-k` (exact at any λ); `--k 1` in every pipeline (exact at λ = 0 only) |
| **2** | **Map-side normals / covariances re-estimated on each 25 m crop, per candidate.** The crop is a slice of a fixed map; the same map points get their neighbourhood recomputed on every candidate of every scan. | Co-worker C10: whole-map normals cached once (16 s, 105 MB) → 2.92 → 1.86 s/scene, score 99.946439 → 99.946525 (+0.00009). Ours: `--map-cov global` paired tie vs per-crop, 248/600 (H25 stage 2); H27 `--cov-cache`: miss ≡ hit ≡ in-memory, byte for byte. | ~half of refinement: ~45 % of a GICP scan (H27), ~36 % of a K=1 p2plane scan (C10) | GICP: `gicp_v2 --map-cov global --cov-cache DIR`. **p2plane: nothing in our tree** — the co-worker's `tools/precompute_map_normals.py` is the only implementation. |
| **3** | **Five inverse FFTs per heading, one per band**, summed afterwards — the weighted sum can be taken in the Fourier domain first. | H26 `--batch-bands`: byte-identical on dev; search 6.4 → 4.6 s. Co-worker C8: −18.9 % run time, `stats.csv` byte-identical. | ~28 % of search ≈ 2.2 s (5 %) | `gloc_pipeline_v3.py --batch-bands`, `gicp_v2 --batch-bands` |
| **4** | **Full-resolution (0.25 m) correlation over the whole 645 × 394 map at all 120 headings.** A 1 m coarse pass finds the same peaks; only 60 candidates need exact re-scoring in a 17² window. | H26 `--coarse-to-fine 60`: byte-identical on dev; search 6.4 → 2.3 s (MAP_AGNOSTIC §7.3). Same peak and yaw on every scan tested. | ~64 % of search ≈ 4.1 s (10 %) | `v3 --coarse-to-fine 60`, `gicp_v2 --coarse-to-fine 60` (on v3 shown with the H24 ICP flags at bias 0) |
| **5** | Map load + raster + FFT **once per worker** (N workers = N copies) | Co-worker C9: raster + FFT hoisted to once per worker saved 1.02 s per call. Ours: 6.8 s × 6 workers per run, 40 scans. | fixed ~1 s/scan at 40 scans; → 0 as scans grow | — (see §3) |
| 6 | **Inert knobs still carried and swept:** `--normal-radius` (max_nn binds first; "changing the radius changes no normal", H8); `--gicp-epsilon` with raw covariances (bit-identical 1e-4 … 1e-1, H25); K = 7, 10 (identical to 5 on all ten stress tests, H20); band weights `1,1,2,2,1` vs `1,2,2,1,1` (+0.0002, H14). | measured | zero per-scan compute; they cost sweep time and reader attention | prune from help text; keep the code paths for the guards |
| 7 | **Dead solver branches** in v1/v2/v3: `--icp-solver custom`, `--icp-dof 3`, `--icp-weights normal-space|band`, `--icp-objective symmetric`, `--icp-robust*`, `--icp-voxel-m`. All measured null or worse (H10, H11, H14) and none in any production command. | measured | code weight only | leave in v1 as history; do not port further |
| 8 | Crop radius 50 instead of 25 | H15: +0.011 for 2.5× refinement time; the project already declined it | not spent | keep 25 |

**Items 1–4 together are ~85–90 % of a production scan** (26 + ~3.6 + 2.2 +
4.1 ≈ 36 of 40.5 s). This is not a projection: the GICP tree has all four
built and measured together — `gicp_v2 --lazy-k --map-cov global --cov-cache
--batch-bands --coarse-to-fine 60` runs the H25 configuration at **0.96 s/scene
sidecar, 3.04 CPU-s per scan, versus 6.67 / 23.1 with the flags off, same
poses** (H27: 6.5× wall, 7.6× CPU). The co-worker's p2plane build got 6.61 →
1.86 s/scene from items 2–5 alone (it never had K > 1 to waste).

**The gap, stated plainly:** for the *production* p2plane path
(`gloc_pipeline_v2.py`) only items 3 and 4 have a switch, and only in v3. There
is no map-normals cache and no lazy-K in v1/v2/v3. Item 1 is available today as
`--k 1` (exact at λ = 0 and 5× cheaper in refinement); item 2 exists only in
the GICP tree and in the co-worker's tree. That is the state, not a proposal.

## 3. Needs slight experimentation

Plausibly wasted, **not proven by existing data**. Not claimed above; each
line gives the cheapest test that would settle it. None was run for this audit.

| item | why it might be waste | what is missing | cheapest test |
| --- | --- | --- | --- |
| `--icp-iters 30` | H27 found GICP's *first* stage converges by iteration 10 (poses at 10/20/30 identical, same wall — open3d's own criteria stop it). Nothing equivalent for p2plane or the 0.1 stage. | iteration counts actually used | log `result` iterations per candidate for one dev run |
| `--nms-radius-m 2.5` at λ = 0 | NMS keeps the argmax first, so at λ = 0 it cannot change the answer; cost is one greedy pass over the sorted grid | a byte-identity diff | K=1 vs K=5 diff at λ = 0 (already implied by H7, never stated for NMS) |
| yaw step 3° / 120 headings | never swept; each heading is a full correlation | any data | 4° and 6° on dev with the 0.3,0.1 schedule (init tolerance is now ~0.3 m) |
| coarse-to-fine on the **production** path with `--band-z-shift` | byte-identity shown on v3 at the H24 ICP flags and bias 0 (`out/v3/c2f60.txt` ≡ `out/h2h/z_dev_f1.txt`); the shifted-band raster is the same code, so it should hold | the one guard run with the shipped bias | `v3 --band-z-shift … --coarse-to-fine 60` vs `out/h2h/z_dev_md03_bias.txt` |
| per-worker precompute (item 5) | 6.8 s × workers per run | whether runs will ever be longer than 40 scans | none until the scan count is known |
| crop radius 25 for GICP | H15's sweep is p2plane-only; GICP's own sweep was deliberately not run | GICP crop {15, 20, 25} | 3 dev runs |
| thread pinning | `OMP_NUM_THREADS=1` was chosen so 18 workers fit 19 cores; an unpinned single run may be faster per scan on an idle box | paired measurement | one run each, idle machine |
| the 0.3 m first stage on the p2plane path | H26: `0.3,0.1` on v2 costs −0.0006 on dev and removes the one-cell-off slip when the grid moves; on dev itself it is +11 % refinement for no gain | whether eval's grid can move | decided by the eval, not by dev |

## 4. Not waste — do not cut

- The **0.3 m stage** of the GICP schedule: without it 3–4 scans park at their
  FFT-peak init (H25 stage 1).
- **max_nn 10 / knn 10**: worse raw error, better bias-corrected error
  (H14, H25) — the smaller neighbourhood is the one that survives correction.
- The **GM 0.02 kernel** on p2plane (H9) and **`--band-z-shift` + bias**
  (H12, H24).
- **K = 5 if λ > 0 is ever adopted**: at λ = 0.3 the blend recovers +5
  scenarios under damage (H19/H20), and it needs candidates to choose from.
  Even then `--lazy-k` still skips 153/160 refinements (H27), so the
  robustness option and the saving are not in conflict.
- **Crop 25** (H15: 97 % of the 5 → 50 gain at 2.7× instead of 6.8× the time).

## 5. Bookkeeping found on the way (fixed in the same pass)

- The synthetic-300 addendum written for H25 had landed under H26; moved.
- `cmds.md` had two sections numbered 11; renumbered.
- `README_SOLUTION.md` §5 still called v1 "the main pipeline"; it now points
  at `docs/PIPELINES.md`.
