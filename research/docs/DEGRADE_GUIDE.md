# Degrading Lidar Scans — a plain-language guide to `degrade_scan.py`

This tool takes a set of **clean lidar scans** and writes a **damaged copy** of
them. You choose *one kind of damage* and *how severe it is*, run the tool, and
get a new folder full of scans that are still readable by every other tool in
the project — only the scans are worse.

You would use it to answer questions like *"how much can go wrong with the
sensor before localisation stops working?"* without waiting for the real world
to provide bad weather, a blocked aisle, or a failing sensor.

**The ground truth is never touched.** The tool only rewrites the lidar scan
(`lidar.pcd`). The answer (where the robot actually is) stays exactly the same,
so you can measure how much the damage hurt.

---

## 1. The 30-second version

```bash
# Remove 20% of the laser beams at random, writing the damaged set to a new folder.
.venv/bin/python tools/degrade_scan.py \
    --input  scenarios/dev/A \
    --output degraded/random-dropout/f20/A \
    --mode random-dropout --fraction 0.2 --seed 0
```

Every parameter change gets its **own output folder**, so the clean set and every
degraded variant coexist and can be compared.

> If you are running from a fresh checkout, `.venv/bin/python` is the project's
> Python. On a system where the environment is already active, plain `python`
> works too.

---

## 2. What a "lidar scan" is here (the 30-second version)

A lidar scan is a list of points, one per laser beam that hit something. The
sensor sweeps **32 vertical rings** and **1,800 horizontal directions**, for a
grid of **57,600 possible beams** per scan (a real scan fills almost all of
them).

- **Elevation** = the up/down angle of a beam. Here it ranges from **−15°**
  (pointing slightly down, ring 0) to **+45°** (pointing up, ring 31).
- **Azimuth** = the left/right angle around the robot, a full 360°.

Every degradation in this tool is simply a rule for **which beams to delete**.
No points are invented and nothing is moved — a damaged scan is always a subset
of the clean one.

---

## 3. The common controls (same for every mode)

| Option | Meaning |
| --- | --- |
| `--input PATH` | The folder of clean scans to read (e.g. `scenarios/dev/A`). |
| `--output PATH` | Where to write the damaged scans. The layout is copied exactly. |
| `--mode NAME` | Which kind of damage to apply (see §4). |
| `--seed N` | Makes the random modes reproducible. Same seed → same result. |
| `--limit N` | Only do the first N scans. Handy for a quick test. |
| `--verify` / `--no-verify` | Re-read each written scan to confirm it is valid (on by default). |

**One knob per mode.** The "knob" is the parameter that decides severity
(`--fraction`, `--width-deg`, `--max-range-m`, or `--num-rings`). Turning it up
always means *more damage*.

**Zero = no change.** If the knob is at its neutral value (for example
`--num-rings 0` or `--fraction 0`), the output is an exact, byte-for-byte copy
of the input. This guarantees that a "level 0" run reproduces the clean results
perfectly.

---

## 4. The seven degradation modes

Each subsection says **what real-world situation it imitates**, **which knob you
turn**, and **what happens as you turn it up**.

### 4.1 `random-dropout` — random beam loss

- **Imitates:** a sensor with flaky returns, random dropouts, or generally lower
  signal quality. Holes appear everywhere with no pattern.
- **Knob:** `--fraction` — the share of the 57,600 beams to delete, from `0.0`
  to `1.0` (e.g. `0.2` = 20%).
- **Turn it up:** more beams disappear uniformly across the whole scan.
- **Example:**
  ```bash
  .venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
      --output degraded/random-dropout/f50/A \
      --mode random-dropout --fraction 0.5 --seed 0
  ```
- **Note:** `--fraction 1.0` would delete everything. Useful range is roughly
  `0.0`–`0.9`.

### 4.2 `sector-occlusion` — one direction blocked

- **Imitates:** something large standing next to the robot — a forklift, a
  pallet stack, or a person — blocking a wedge of the view. The blocked region
  is a pie-slice in the horizontal plane.
- **Knobs:** `--width-deg` (how wide the blocked slice is, `0`–`360`) and
  optionally `--start-deg` (where the slice begins, `0`–`360`).
- **If you omit `--start-deg`:** the slice is placed at a random direction, a
  different one for each scan (driven by `--seed`). This is the honest way to
  test, because blocking the open aisle is not the same as blocking a rack face.
- **Turn it up:** the blocked slice grows.
- **Example:**
  ```bash
  .venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
      --output degraded/sector-occlusion/w90/A \
      --mode sector-occlusion --width-deg 90 --start-deg 0
  ```
- **Sanity check:** `--width-deg 90` blocks a quarter of the scan, so roughly
  25% of the points disappear.

### 4.3 `range-clip` — you can only "see" so far

- **Imitates:** a lidar with a shorter maximum range, or a hazy/dusty setting
  where distant returns fade out. Only nearby structure survives.
- **Knob:** `--max-range-m` — discard every return farther than this many metres.
  The sensor's full range is **70 m**.
- **Turn it up:** you keep more of the scene. Turning it **down** is more damage.
- **Example (keep only the nearest 15 m):**
  ```bash
  .venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
      --output degraded/range-clip/r15/A \
      --mode range-clip --max-range-m 15
  ```
- **Note:** `--max-range-m 70` (the default) removes nothing.

### 4.4 `ring-drop-top` — lose the ceiling

- **Imitates:** losing the overhead structure — the upper rings that look up at
  the roof, ceiling beams, and tall rack tops.
- **Knob:** `--num-rings` — delete the top N rings, counting **down** from the
  highest angle (ring 31, +45°).
- **Turn it up:** more of the ceiling disappears.
- **Example (drop the top 8 rings, a quarter of them):**
  ```bash
  .venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
      --output degraded/ring-drop-top/t8/A \
      --mode ring-drop-top --num-rings 8
  ```

### 4.5 `ring-drop-bottom` — lose the floor

- **Imitates:** the mirror image of the above — losing the lowest rings that see
  the floor and the near ground.
- **Knob:** `--num-rings` — delete the bottom N rings, counting **up** from the
  lowest angle (ring 0, −15°).
- **Turn it up:** more of the floor disappears.
- **Example:**
  ```bash
  .venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
      --output degraded/ring-drop-bottom/b8/A \
      --mode ring-drop-bottom --num-rings 8
  ```

### 4.6 `ring-drop-random` — arbitrary broken rings

- **Imitates:** individual sensor rings failing for no directional reason —
  electronics or calibration faults rather than something in the room.
- **Knobs:** `--num-rings` (how many rings to remove) and `--seed` (which ones).
- **Turn it up:** more rings are knocked out, scattered through the vertical
  span.
- **Example:**
  ```bash
  .venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
      --output degraded/ring-drop-random/k5/A \
      --mode ring-drop-random --num-rings 5 --seed 1
  ```

### 4.7 `compound` — a bad day, not one bad thing

- **Imitates:** several problems at once — random beam loss **and** a blocked
  sector together. This is closer to what a genuinely worse day looks like,
  where no single cause explains the mess.
- **Knobs:** `--fraction` (random loss) **and** `--width-deg` (blocked slice),
  plus optional `--start-deg` and `--seed`.
- **Turn it up:** both damages grow together.
- **Example (30% of beams gone and a 120° slice blocked):**
  ```bash
  .venv/bin/python tools/degrade_scan.py --input scenarios/dev/A \
      --output degraded/compound/f30_w120/A \
      --mode compound --fraction 0.3 --width-deg 120 --seed 2
  ```

---

## 5. Quick reference

| Mode | Knob(s) | What it deletes | Real-world analogy | Bigger knob = |
| --- | --- | --- | --- | --- |
| `random-dropout` | `--fraction` | Beams scattered everywhere | Flaky sensor returns | More holes |
| `sector-occlusion` | `--width-deg`, `--start-deg` | A horizontal pie-slice | Forklift/person blocking the view | Wider block |
| `range-clip` | `--max-range-m` | Everything beyond a distance | Short-range sensor / haze | Keeps more (lower = worse) |
| `ring-drop-top` | `--num-rings` | Highest vertical rings | Losing the ceiling | More ceiling lost |
| `ring-drop-bottom` | `--num-rings` | Lowest vertical rings | Losing the floor | More floor lost |
| `ring-drop-random` | `--num-rings`, `--seed` | Random vertical rings | Failing sensor rings | More rings fail |
| `compound` | `--fraction`, `--width-deg`, `--start-deg` | Random loss **and** a blocked slice | Several problems at once | Both grow |

---

## 6. What the tool guarantees (and what it does not touch)

- **Ground truth is unchanged.** Only `lidar.pcd` is rewritten. The answer stays
  the same, so damage is measurable.
- **Only known beams are removed.** The tool maps each point back to its beam
  (ring + direction) and deletes whole beams. It never invents, moves, or
  interpolates points.
- **Everything else is copied verbatim.** `meta.json`, `calib.json`,
  `camera_info.json`, `camera.png` are copied exactly as they were.
- **The folder layout is identical** to the clean set, so any tool that reads
  the clean scans can read the degraded ones without changes.
- **Level 0 is a byte-for-byte copy**, so a clean run reproduces the clean
  numbers exactly — a built-in correctness check.

---

## 7. Reproducibility and provenance

- The random modes (`random-dropout`, `ring-drop-random`, `compound`, and a
  random-start `sector-occlusion`) depend on `--seed`. **Same seed, same
  result**, today or tomorrow.
- Each run also writes a small `degrade_run.json` next to the output recording
  the mode, the knob values, the seed, and the input/output paths — so a result
  folder always says exactly how it was made.

---

## 8. Frequently asked questions

**Do I need to re-run everything after changing one number?**
Yes — each parameter set produces its own folder. Use `--limit` while
experimenting, then run the full set once you are happy.

**Which mode should I start with?**
`ring-drop-top` and `ring-drop-bottom` together are the most informative: they
tell you whether the method leans on the ceiling or the floor, because removing
one should hurt far more than removing the other.

**What does a "good" value look like?**
There is no single right value. Start small and increase until the damaged scans
stop looking like the clean ones (or until localisation results get worse). The
whole point is to find where things break, so you *want* to reach values that
cause failures.

**Can I apply two modes?**
Use `compound` for random-loss + blocked-sector. For other combinations, run the
tool twice, using the first output as the next input.

**Is the output a real file I can open?**
Yes — the scans are standard `.pcd` files. Open one with Open3D or any point
cloud viewer (in this repo, `tools/viewer.py`) to see the damage.
