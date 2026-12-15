# Shared test set for the imaging experiments (2026-12-15)

One set of images and one set of conditions for all three imaging experiments, so their results can be
compared directly:

| | Experiment 1 | Experiment 2 | Experiment 3 |
|---|---|---|---|
| Folder | `../imaging` (version 1) | `../imaging` (version 2) | `../patterns` |
| Goal | count dark dots ≥ 21 × 21 px | same | are all shapes circles? |
| Input | 5 lines: R, G, B, X, Y | 1 self-clocked line, f_clk learned | 1 self-clocked line, f_clk fixed |
| FAs | 21 654 (2 chips) | 21 280 (2 chips) | 2 702 (1 chip) |

![The test set](testset.png)

## Images and answer key (`make_testset.py`, `testset.csv`)

22 images, 200 × 200 RGB. Dark pixels are 1–40 per channel and light pixels 200–255, so for every experiment
"dark" means the same thing: all channels below 64, which is max(R, G, B) < 64.

* **T1–T5:** exactly the earlier dot images of experiment 1 (`../imaging/make_image.py`).
* **T6:** T1 at grey 63 on grey 64, the hardest case for the dark threshold. Its preview (`images/T6.png`) is
  stretched (63 → black, 64 → white), because the real image looks plain grey; the `.rgb` data is not stretched.
* **T7 (added 2026-12-15):** dots off the grid: 7 circles of 36, 23, 41, 19, 27, 15 and 21 px at irregular
  positions with sub-pixel centres. 5 of them reach 21 × 21 px; the 21 px one is exactly at the limit.
* **S1–S13:** single shapes from experiment 3: circles of 60, 30, 22 and 16 px filled, and of 100 and 40 px
  outline; squares (straight, turned 30°, outline turned 45°), a triangle, an ellipse, a hexagon outline and
  an octagon.
* **M1, M2:** four squares in T1's layout; two circles and two squares.

Each image has two answers:

* **dots:** the reference count for experiments 1 and 2. A dot is a dark region connected through its edge
  neighbours, with a bounding box of at least 21 × 21 px.
  * A 1-pixel outline with diagonal steps is not connected that way, so outline shapes count 0. That is how
    experiments 1 and 2 are designed: they look for solid dots.
* **circles:** the truth for experiment 3: 1 if every shape in the image is a circle.
  * The answer key also gives what experiment 3's rule says on the exact image (`sig_ref`). A wrong answer
    can then be told apart: the rule's limit, or the chip or the noise.

## Conditions (`run_all.py`)

* **Base condition.** Every image through every experiment with the same measurement error (up to ±500 ppm
  per measurement) and the same seed; f_clk = 0.99 MHz for experiments 2 and 3.
* **Noise sweep.** T1, T6 and S1 at 0, 1 000, 1 500, 2 000 and 3 000 ppm, again with the same seeds for all
  three experiments.
* **Line protocol.** Experiments 2 and 3 also get one measurement across every frequency change of the line,
  which is part of their protocol. Experiment 1's simulator has no such case, because its inputs change one
  at a time.

```
python3 make_testset.py        # images/*.rgb (+ .png previews), testset.csv, testset.png
python3 run_all.py [jobs]      # builds the 3 netlists and simulators in build/ and runs the 155 simulations
                               # that are not in results.csv yet (all of them: ~20 min on 2 cores, --fresh)
                               # -> results.csv, comparison.md
```

## Results (`comparison.md`, `results.csv`)

**Base condition (±500 ppm):**

| Experiment | Correct | Wrong |
|---|---|---|
| 1, dot count | **22/22** | none |
| 2, dot count | **22/22** | none |
| 3, all circles? | **19/22** | T3 (four 20 px circles), S4 (16 px circle), S13 (octagon) |

* **All three experiments agree on every dot count.** That includes the size boundary (T5), the threshold
  boundary (T6), the turned squares and the mixed images.
* **Experiment 3's three misses are all limits of its rule, not of the chip.** The rule gets the same three
  wrong on the exact images, and the chip's answer equals the rule on 22 of 22:
  * circles under about 25 px are not called circles;
  * an octagon looks like a circle in 3 × 3 windows.

**Noise sweep (measurement error, same seeds):**

| Image | Exp 1 (dots) | Exp 2 (dots) | Exp 3 (circle) |
|---|---|---|---|
| T1 (normal greys) | right to ±2 000 ppm, wrong at ±3 000 | right to ±1 500, wrong at ±2 000 | right at all, up to ±3 000 |
| T6 (greys 63 / 64) | right to ±2 000, wrong at ±3 000 | right at 0 only, wrong from ±1 000 | right to ±1 500, wrong at ±2 000 |
| S1 (one circle) | right to ±2 000, wrong at ±3 000 | right to ±2 000, wrong at ±3 000 | right at all, up to ±3 000 |

**Scan time per 200 × 200 image (estimate, `scan_time.py`):**

| | Exp 1 | Exp 2 | Exp 3 |
|---|---|---|---|
| Scan time | 14.8–15.2 s | 11.1–11.2 s | 2.6 s |
| of which computing (passes) | ~12.9 s (4 changes per pixel × 79.5 µs) | ~9.4 s (4 × 58.1 µs) | ~0.8 s (4 × 5.2 µs) |
| of which measuring | ~2.1 s, more for dark pixels and small X / Y (7.8 kHz values take up to 128 µs) | ~1.8 s (all values 1–2 MHz) | ~1.8 s |

* **The model is the same for all three:**
  * a 10 µs gate (the ±500 ppm of the runs);
  * a worst-case wait for the first input edge;
  * one pass after each new measurement;
  * measuring and computing one after the other.
* **Experiment 3 with a shorter gate (run 2026-12-15 on the whole set).** The error is one core clock in
  gate × 200 MHz clocks:

  | Gate | Error | Correct | Scan time |
  |---|---|---|---|
  | 10 µs | ±500 ppm | 19/22 | 2.61 s |
  | **4 µs** | ±1 250 ppm | **19/22**, the same answers | **1.62 s** |
  | 2 µs | ±2 500 ppm | 18/22: T6 (greys 63 / 64) is lost | 1.30 s |

  **4 µs is the fastest gate that keeps every answer**, so it is the recommended setting. The grey threshold
  allows about ±1 570 ppm.
  * At 4 µs the time is about half computing (4 passes × 5.2 µs per pixel, 0.84 s) and half measuring.
  * The next step in speed would be fewer passes per pixel, for example no pass on the measurement taken
    across a change of the line.
* **The time per row stays the same as rows go by:** every scan time grows linearly with the number of pixels.

**Experiment 3b** (`run_par.py`, `comparison_par.md`, `results_par.csv`) adds parallel rows, a detector clock
and a row-done line. See `../patterns/README.md` for how it works.

| | 3b, N = 3 | 3b, N = 10 | 3b, N = 18 |
|---|---|---|---|
| FAs | 313 | 635 | 1 003 |
| Correct, 4 µs gate | 19/22 | 19/22 | 19/22 |
| Scan time, 4 µs gate | 1.57 s | 0.26 s | 0.17 s |
| Correct, 1 µs gate | 18/22 (T6 lost) | 18/22 | 18/22 |
| Scan time, 1 µs gate | 1.08 s | 0.20 s | 0.14 s |

At 4 µs all counts are bit-exact with its reference and equal to experiment 3's on every image.

Without the 2-row overlap between blocks (`run_par_seam.py`): N = 10 drops to 16/22 (T2, T5 and S3 lose edges on a seam); N = 18 stays at 19/22 by chance. The overlap is kept.

**What limits each one:**

* **Experiment 1:** the X / Y decoders. Coordinates go up to 200 units and are compared to half a unit,
  which gives about ±1 960 ppm.
  * The grey threshold is easy for it: it is checked per colour at 63.5 units, half a unit away, which allows
    about ±7 800 ppm. So T6 is no harder than T1.
* **Experiment 2:** the learned f_clk.
  * The lowest of many noisy readings sits about one error low, so every pixel carries two errors.
  * The clk ticks allow about ±1 970 ppm, the grey threshold about ±870 ppm. That makes experiment 2 the
    most sensitive to T6.
* **Experiment 3:** the fixed f_clk carries no such bias. The clk ticks allow about ±3 950 ppm, the grey
  threshold about ±1 570 ppm.
  * Experiment 2's front end with a fixed f_clk would gain the same margins; experiment 3 shows the gain.

## Files

| File | Purpose |
|---|---|
| `make_testset.py` | generates the images, `testset.csv` and `testset.png` (uses `../imaging/make_image.py`, `../patterns/shapes.py`, `../patterns/signature.py`) |
| `run_all.py` | builds and runs the three experiments on every image, writes `results.csv` and `comparison.md` |
| `testset.csv` | answer key: id, description, dots, circles, sig_ref |
| `testset.png`, `images/*.png` | previews (T6 stretched) |
| `comparison.md`, `results.csv` | results of the last run, one row per image with scan times (`raw` = the simulator's output line); `python3 run_all.py --report` rebuilds `comparison.md` from `results.csv` |
| `scan_time.py`, `scan_times.csv` | scan time per image and experiment from the timing model |
| `run_par.py`, `comparison_par.md`, `results_par.csv` | experiment 3b (N = 3, 10, 18; 4 µs and 1 µs gates) on the same images, with bit-exact count checks |
