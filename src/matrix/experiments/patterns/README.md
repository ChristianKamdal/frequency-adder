# Experiment 3: 3×3 pattern bank and a circle signature (2026-12-14)

The chip compares every 3×3 window of a streamed image against a bank of 3×3 patterns and counts the
matches of each. The counts form a **signature**, and a rule on the signature decides "circle" or "not a circle".

* **Patterns:** the starting point is a hand sketch of 14 patterns (`sketch.jpg`; the stepped circle below the
  patterns was only inspiration). 8 edge patterns were added.
* **Input:** the image comes on the one-line protocol of the imaging experiment, version 2
  (`../imaging/README.md`).
* **Clock:** f_clk is **fixed**, written into the chip over SPI before the run. The learned f_clk of
  version 2 is built too, for comparison.

**Shared test set (2026-12-15):** all imaging experiments are also run on one common set of images and conditions, for comparison: [`../imaging_testset/README.md`](../imaging_testset/README.md).

![The pattern bank](patterns.png)

## Pattern bank

| Patterns | Source | On circles |
|---|---|---|
| u1 dot, u8 / u10 / u12 / u14 L-corners | sketch | never (the L-corners fire on square outlines' corners) |
| u2 / u3 vertical / horizontal line, u4 / u5 diagonals | sketch | outline circles: lines at 0/90°, diagonals at 45° |
| u6 full | sketch | the area inside a filled shape |
| u7 / u9 / u11 / u13 one corner missing | sketch | filled circles: the 1-pixel steps between 0° and 45° |
| eN / eS / eW / eE straight edges (000/111/111 …) | **added** | filled circles near 0/90° |
| dNW / dNE / dSE / dSW 45° edges (001/011/111 …) | **added** | filled circles near 45° |

**Why the 8 additions.** The sketch's patterns describe outline shapes well. For filled shapes they lacked
the plain straight edges and the exact 45° edges. Those two families are what tells a circle from a square
(no 45° edges) and from a 45° diamond (no straight edges) (`shapes.py` analysis, all 512 windows counted
on many shapes).

## Signature and circle rule (`signature.py`)

Group sums (each counts both filled-edge and outline-line patterns, so the rule works for both):

```
Sh = eN + eS + u3     straight, horizontal          Dp = dNW + dSE + u5   45°, running /
Sv = eW + eE + u2     straight, vertical            Dn = dNE + dSW + u4   45°, running \
circle  <=>  Sh, Sv >= 2  and  4 |Sh - Sv| <= Sh + Sv + 8      (straight edges in all four directions, balanced)
        and  Dp, Dn >= 1  and  4 |Dp - Dn| <= Dp + Dn + 8      (45° edges, balanced)
        and  0.2 <= (Dp + Dn) / (Sh + Sv) <= 0.6               (circle: 0.27–0.56, median 0.46, at any size)
```

| Shape (filled / outline, 12–150 px, random position and angle) | Called circle |
|---|---|
| circle | 57/60 / 59/60 (all misses below 26 px) |
| square, rectangle, triangle, hexagon | 1 of 480 |
| ellipse (axes 1 : 0.6) | 0/60 / 2/60 (small and tilted ones) |
| octagon | about half: **an octagon looks like a circle in 3×3 windows** (same staircases, same ratio) |

* **Octagons:** telling them from circles needs longer runs than 3 pixels, for example a 5×5 bank (4 line
  buffers) or run lengths as in the dot counter.
* **Global signature:** the signature covers the whole image, so the rule assumes one shape per image.
  Counting per object would combine it with the run and flag logic of the dot counter (`../imaging`).

## Netlist (`gen_netlist_pat.py`)

| Block | FAs | What it does |
|---|---|---|
| line front end | 28 | diff = f − f_clk (f_clk = constant C5), clk tick, peak since the last tick, dark = grey < 64, dark bit latched until the next tick |
| window shift chain | 2 427 | 2W + 3 = 403 master/slave stages moved by each tick: stage k holds the pixel of k ticks ago, so the window is stages 1–3, W+1…W+3, 2W+1…2W+3. **No column or row counter is needed.** |
| pattern bank | 22 | one FA per pattern: max(0, Uc − violations); a violation is a window pixel that differs from the pattern (K) |
| counters | 154 | master/slave per pattern: each tick adds the current window's match (unit Uc = K / 2^18, 7.6 Hz) |
| signature | 71 | group sums, 2 absolute differences, 8 comparisons, AND; output 2 MHz = circle, 0 = not |
| **Total** | **2 702** | 10 816 list entries, 41 levels; **fits one chip** (the dot counter needs 2) |

* **Lines over y.** A window needs the two rows above, so the chip stores 2 lines (the shift chain, 90 % of
  the FAs) and lags 2 rows + 2 pixels behind the stream. The signature is complete one row after the image
  (the sensor sends 2 white rows). Time per pixel does not grow with the rows. A larger window grows the
  storage: 5×5 needs 4 lines.
* **Constants:** all 8 are used: U, U/2, 32 U, U/4 (front-end thresholds), f_clk, Uc, Uc/2, K − Uc.
* **Clean logic:** thresholds on measured values and the 8 count comparisons use 4 gain stages of 63, as
  version 2 of the imaging experiment found necessary.
* **Frame start:** the counters start at 0 after a chip reset; one image per reset.

## Results (`sim_pat.c`, `results.txt`)

The chip simulation uses exact 48-bit FA arithmetic and one pass per measured value. Every change of the line
gives one measurement across the change (random mix) and then a clean one.

**Bit-exact check.** 140 random shapes, 7 kinds × filled / outline × 10, at ±500 ppm:

* every one of the 22 counts equals the numpy reference on every image;
* every decision equals the reference;
* all 20 circles were found.

### Fixed f_clk against learned f_clk (filled 60 px circle)

| Condition | Fixed f_clk (C5 over SPI) | Learned f_clk (version 2) |
|---|---|---|
| Measurement error | right to **±3 500 ppm**, fails ±4 500 (margin 1 step / f_clk ≈ ±3 950) | right to ±1 500, fails ±2 000 |
| Worst-case greys 63 / 64, measurement error | right to **±1 500 ppm** (margin ±1 570) | right to ±800, fails ±1 000 |
| Sensor clock drift | right from −7 000 to +3 000 ppm; fails at +4 000 and −9 000 | right at **±10 000 ppm** |
| Worst-case greys, drift | right at ±1 000, fails at ±2 000 ppm | right to ±7 000 ppm, fails +9 000 |
| Sensor f_clk ≠ configured value | right from −4 kHz to +2 kHz; fails at +4 kHz (1 step) | does not apply: any f_clk works |
| f_clk 0.75 / 0.90 / 0.95 MHz (configured to match) | right | right |

**Why the two differ:**

* **Learned f_clk is biased by noise.** The chip keeps the lowest of many noisy f_clk measurements, which sits
  about one full error below f_clk. Every difference then carries two errors instead of one, which halves the
  noise margin.
* **A fixed f_clk has no such bias.** But every offset between the sensor's f_clk and the configured value
  goes straight into every difference: drift × 1 MHz.
* **Choice:**
  * a sensor with a stable, known clock (crystal, ±50 ppm): fixed f_clk, which also allows a gate of ~2 µs
    instead of 10 µs;
  * an unknown or drifting clock (RC oscillator, ±1 %): learned f_clk.
* **A possible middle way:** learned, but averaged: track the minimum with a hold-off instead of taking every
  low reading.

### Speed (estimate)

**Recommended gate: 4 µs (2026-12-15).** On the shared test set (`../imaging_testset`, 22 images) a 4 µs gate
(±1 250 ppm) gives the same answers as 10 µs: 19/22, the misses being rule limits. It scans an image in
**1.62 s** instead of 2.61 s. A 2 µs gate (1.30 s) loses the worst-case grey image (63 / 64), because the grey
threshold allows about ±1 570 ppm. The estimate below is the earlier, general one.


* **Pass time.** 10 816 entries / 13 engines + 41 levels × ~5 clocks ≈ 1 050 clocks ≈ **5 µs**.
* **Measurement:** now the larger part of each symbol. With a fixed f_clk a gate of ~2 µs gives ~2 500 ppm,
  inside the ±3 500 margin. Each symbol needs an in-between measurement, a clean one and a pass, about
  9–25 µs.
* **Image time.** 2 symbols per pixel gives **~0.7–2 s per 200 × 200 image** (dot counter: 6–11 s).

## Experiment 3b: parallel rows, detector clock, row-done line (2026-12-15)

**Chosen (2026-12-15): 3b with 10 lines is the imaging design to carry on with** (635 FAs, 12 inputs, 19/22, ~0.26 s per image at 4 µs; see `docs/matrix/HANDOFF.md`).

The same pattern bank and rule, with more of the chip's inputs used:

* **N data lines:** each carries one image row, pixels only: f = 0.99 MHz + (g + 2) × 3.9 kHz. The 0.99 MHz
  offset is the constant C5, written over SPI.
* **Column-ready pulse CK** (the sensor's "block ready": this column is ready for read): 1.0 MHz = low,
  1.8 MHz = high. On each rising edge the chip latches the current column of all rows and counts the windows
  that just became complete.
* **Row-done pulse RD:** the same encoding, pulsed when the row is complete, after the last column of a block of
  rows. It clears the stored columns.

The sensor (2026-12-15): it latches a block of N rows (one per data line, the "bit depth"), sends it column by
column along the whole row, each column announced by a column-ready pulse, and shifts down when the row is
complete.

The sensor sends bands of N rows that step N − 2 rows, so every window row is seen exactly once. Per column the
data changes while CK is low, then CK goes high.

**Why it is smaller and faster:**
* No line buffer: each line only keeps its last 2 columns (2 master/slave stages).
* Each column step gives N − 2 window rows at once.
* The clock has its own line with far-apart levels, so the tick is never the weak point. Only the grey
  threshold is.
* The chip latches only in the single pass where CK is first seen high. Data that changes as CK falls can
  therefore never be caught half-way, however the measurements of the lines interleave.

| | 1 line (exp 3) | 3b, N = 3 | 3b, N = 10 | 3b, N = 18 |
|---|---|---|---|---|
| Inputs | 1 | 5 | 12 | 20 |
| FAs | 2 702 | **313** | **635** | **1 003** |
| List entries / pass time | 10 816 / 5.2 µs | 4 400 / 2.4 µs | 8 460 / 4.0 µs | 13 100 / 5.8 µs |
| FAs grow with | image width | number of lines only | | |
| Scan time, 4 µs gate (estimate) | 1.62 s | 1.57 s | **0.26 s** | **0.17 s** |
| Scan time, 1 µs gate (estimate, normal greys only) | not possible (ticks fail) | 1.08 s | 0.20 s | 0.14 s |
| Shared test set, 4 µs | 19/22 | 19/22 | 19/22 | 19/22 |
| Shared test set, 1 µs | — | 18/22 (T6 lost) | 18/22 | 18/22 |

**Checks** (`sim_par.c`, `par_reference.py`, `../imaging_testset/run_par.py`):
* At the 4 µs gate all 22 counts equal the reference bit for bit on all 22 images, for every N.
* They also equal the single-line experiment 3 counts.
* The measurements of all lines arrive in random order, with a pass after each one, as a worst case.

**Seam between blocks of rows.** A 3 × 3 window needs a row above and below, so the 2 window rows across each
seam between blocks are only complete if the blocks overlap by 2 rows (the sensor shifts N − 2 rows and sends 2
rows twice). Tested without overlap (shift N rows; `../imaging_testset/run_par_seam.py`, 4 µs gate):

| | Overlap 2 rows (shift N − 2) | No overlap (shift N) |
|---|---|---|
| N = 10 | 19/22, 25 blocks | **16/22**, 20 blocks: T2, T5, S3 lost (their top or bottom edge on a seam) |
| N = 18 | 19/22, 13 blocks | 19/22, 12 blocks (fewer seams, here by chance) |

* The counts stay bit-exact against the reference for the windows that are seen.
* But 2 of every N window rows are missing, and a shape whose horizontal edge falls on a seam loses those edges
  and breaks the balance test.
* So the overlap stays. The other exact option, shifting N rows while the chip keeps the last 2 rows of the
  previous block, needs a 2-row buffer over the full width: about 2 × W × 6 ≈ 2 400 more FAs (estimate), as in
  experiment 3.

**Limits:**
* The sensor must read N rows in parallel and sends 2 rows twice per band: 25 % extra data at N = 10, 12 % at
  N = 18.
* A 1 µs gate is only for images whose greys are well away from 64: the worst-case T6 (63 / 64) needs ≥ 4 µs.
* Windows at the left and right image border are not complete (as in experiment 3, which wrapped them instead).
  Shapes touching the border are not covered by the tests.

## Evolution of 3b with 10 lines (2026-12-15)

The classifier part of 3b evolved, guided (from the hand design) and from scratch, under the user's criteria:
at least 19/22 on the shared test set, then fewer FAs and a shorter scan time. Details and all runs:
[`evo/README.md`](evo/README.md).

* **Guided runs:** all met the criteria, with 316–342 FAs instead of 635, and a 0.19 s scan instead of 0.26 s.
* **Training size:** with 1 500 training shapes the guided designs equal the hand design on fresh shapes
  (91.7 % and 92.9 %, hand design 91.9 %). With 420 they had partly learned the training set (83–87 %).
* **From scratch:** met the criteria with 420 training shapes but generalised worst. With 1 500 it did not reach
  the hand design's training accuracy in 30 minutes.
* **Chip check:** every evolved design was rebuilt and run through the chip simulation: its answers equal the
  prediction on 22/22.
* **Candidate:** `evo/guided_1500b.json`: 334 FAs, 0.189 s, 20/22, 91.7 % on fresh shapes.

## Files

| File | Purpose |
|---|---|
| `sketch.jpg` | the hand sketch of the 14 patterns |
| `patterns.png` | the bank as drawn here, with counts on a 60 px circle and square |
| `shapes.py` | test shapes (circle, square, rectangle, triangle, ellipse, octagon, hexagon; filled or 1 px outline) and the window histogram of the stream |
| `signature.py` | the pattern bank, group sums and the circle rule (reference model) |
| `gen_netlist_pat.py` | the netlist: `python3 gen_netlist_pat.py 200 200 fixed` (or `learned`) → `netlist_pat*.txt` |
| `sim_pat.c` | chip simulation of one image: `gcc -O3 -o sim_pat sim_pat.c`; see its header for the arguments |
| `mkgrey.py` | a test shape as a grey image (dark 1–40, light 200–255, or `boundary`: 63 / 64) and its reference counts |
| `check_batch.sh`, `batch.txt` | bit-exact check of random shapes against the reference: `sh check_batch.sh batch.txt` |
| `sweep.sh`, `sweeps.txt` | fixed against learned f_clk: `sh sweep.sh sweeps.txt` (make `c60` / `c60b` first, see its header) |
| `results.txt` | all results |
| `netlist_pat_stats.txt`, `netlist_pat_learned_stats.txt` | netlist sizes |
| `gen_netlist_par.py`, `sim_par.c`, `par_reference.py` | experiment 3b: netlist for N parallel rows (`python3 gen_netlist_par.py 10`), its simulator, and the reference counts for exactly its windows |
| `netlist_par3_stats.txt`, `netlist_par10_stats.txt`, `netlist_par18_stats.txt` | experiment 3b netlist sizes |
| `evolve_3b.py`, `gen_netlist_evo.py`, `verify_evo.py`, `compare_evo.py`, `evo/` | evolution of the 3b classifier (10 lines), the rebuilt netlists' sizes (`netlist_evo_*_stats.txt`) and all runs; see `evo/README.md` |
