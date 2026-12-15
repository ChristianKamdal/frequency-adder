# Imaging experiment: counting black dots with frequency adders (2026-12-11)

An invented sensor streams an image into the frequency matrix one pixel at a time on 5 inputs. The FA netlist counts the black dots that are **wider and taller than 20 pixels** (bounding box ≥ 21 × 21) and puts the count on an output pin as a frequency.

![Test image: 2 × 2 grid of dots, 34, 26, 18 and 12 px](test_image.png)

**Shared test set (2026-12-15):** all imaging experiments are also run on one common set of images and conditions, for comparison: [`../imaging_testset/README.md`](../imaging_testset/README.md).

There are two versions of the input:

* **Version 1** (2026-12-11, below): 5 inputs R, G, B, X, Y, values from 7.8 kHz to 2 MHz.
* **Version 2** (2026-12-14, next section): **one input line**. Pixels in the high band (1–2 MHz), and a
  return to a clock frequency between pixels. The chip learns the clock frequency itself and counts the
  pixels from the clock ticks.

## Version 2: one self-clocked line (2026-12-14)

### Line protocol (invented sensor)

```
f_clk  p(0,0)  f_clk  p(1,0)  f_clk  ...  p(199,0)  f_clk  p(0,1)  ...   (raster order, then 2 white rows)
pixel  p = f_clk + (g + 2) × Δ      g = grey 0–255 (here max(R, G, B)), Δ = 3 906.25 Hz = 2 MHz / 512
f_clk  ≈ 1 MHz, any value with f_clk + 257 Δ ≤ 2 MHz; the line starts at f_clk
```

* **The clock is on the data line.** f_clk is the lowest frequency the line uses. Every return to it is a
  tick: the next pixel follows.
* **f_clk is not configured.** The chip keeps the lowest frequency it has seen as the reference and decodes
  every pixel as the difference to it. It was tested with f_clk = 0.75, 0.90, 0.95 and 0.99 MHz without any
  change to the chip.
* **No position inputs.** The chip counts the ticks itself.
* **The output** is the same as version 1: count × U, U = 7 812.5 Hz.

### What is new in the netlist (`gen_netlist_line.py`)

| Block | FAs | What it does |
|---|---|---|
| line front end | 30 | present = line has a frequency; **f_clk** = lowest frequency seen (max-tracker of K − f, starts at "none"); diff = f − f_clk; **clk** = diff < 1 Δ; active = a pixel is on the line; **peak** = largest diff since the last clk; dark = peak < 65.5 Δ (grey ≤ 63) |
| column ring | 1 406 | master/slave shift ring, one position per column, moved one step by each clk tick: one-hot column select without comparators |
| row phase ring | 24 | ring of 3 (row phase y mod 3), moved by the tick that leaves the last column |
| row banks, processing, flags, count | 19 820 | unchanged from version 1 |
| **Total** | **21 280** | 122 347 list entries (version 1: 179 331), 440 levels |

* **Measurements across a frequency change.** A gate that straddles a change measures a value between the
  old and the new frequency. Between pixel and clk such a value always lies between f_clk and the pixel.
  * Peak hold: the pixel's peak is its own value, whatever in-between values came first or last.
  * The clk tick cannot double: the values move one way through the clk threshold.
* **Clean logic signals.** The clk and grey thresholds use 4 gain stages of 63 instead of 2. With 2 stages, a
  value within ~500 Hz of the threshold gives a partial logic level. In-between measurements land there now
  and then, and a partial tick corrupted the column ring (count 256 instead of 2). With 4 stages that band is
  ~0.13 Hz.
* **The column ring replaces the comparators.** The ring has no X decoder (200 comparators) and no
  Y decoder (202 comparators): these made up a third of version 1's list entries.

### Results (`sim_line.c`, `results_line.txt`)

Exact 48-bit FA arithmetic in level order, one pass per measured value. Every change of the line gives one
measurement across the change (random mix of old and new) and then a clean one. All runs use one netlist; the
chip is never told f_clk.

| Test | Result |
|---|---|
| All 5 images, ±500 ppm measurement error | **all counts right** (2, 2, 0, 4, 2) |
| f_clk = 0.75 / 0.90 / 0.95 / 0.99 MHz | right; learned f_clk within the measurement error of the sent one |
| Measurement error ±1 000 / ±1 500 ppm | right |
| Measurement error ±2 000 ppm | **fails**: clk ticks lost (margin 1 Δ ≈ ±1 970 ppm at 0.99 MHz) |
| Worst-case greys (`image6.png`: dots at grey 63 on grey 64) | right up to ±800 ppm, fails at ±1 000 ppm (margin ½ Δ ≈ ±870 ppm) |
| Sensor clock drift ±5 000 ppm, +10 000 ppm | right |
| Worst-case greys with drift | right at +7 000 ppm, fails at +9 000 ppm (margin ±7 700 ppm) |

**What learning f_clk gains, and what it does not:**
* **Gained:** the ~1 MHz base frequency cancels. The sensor may use any f_clk, and a drift of its clock
  moves f_clk without effect.
* **Not gained:** the difference to f_clk (up to 257 Δ) still scales with the sensor's clock error. A
  pixel near the grey threshold allows ±7 700 ppm.

### Speed (estimate)

* **Pass time.** 122 347 entries / 13 engines + 440 levels × ~5 clocks ≈ 11 600 clocks ≈ **58 µs** at
  200 MHz (version 1: ~80 µs).
* **Time per symbol.** The sensor holds each symbol (pixel or clk) until the chip has run a pass on a clean
  measurement: in-between measurement (one gate, 10 µs for ±500 ppm) + clean measurement + 1–2 passes ≈
  70–140 µs.
* **Image time.** 2 symbols per pixel gives **~0.14–0.27 ms per pixel, ~6–11 s per 200 × 200 image**
  (version 1: 8–18 s).
* **The limit is now the pass time, not the measurement.** Version 1 waited up to 128 µs for 7.8 kHz
  values; version 2 only measures values near 1–2 MHz.

### Chips

* **2 chips**, as in version 1: 21 280 FAs.
* **Line input:** it goes to both chips (board fan-out).
* **Front end and ring:** each chip needs its own line front end (30 FAs). The column ring is either kept
  whole on both chips (+1 400 FAs), or split with one token import over the link per row half.

## Version 1: sensor interface (invented)

| Input | Carries | Frequency (unit U = 7 812.5 Hz = 2 MHz / 256) |
|---|---|---|
| R, G, B | colour 1–255 | 1–255 U = 7.8 kHz – 1.99 MHz |
| X | column 0–199 | (x + 1) U |
| Y | row 0–199, then 2 blank rows | (y + 1) U |

- **Order per pixel:** raster order. The sensor changes Y (when the row changes), then X, then the colour, and holds each until it has been measured. Any order works as long as X and Y change before the colour, because every write is recomputed until the pixel is left.
- **End of image:** after the image the sensor sends 2 white rows, so the lowest dots are finished.
- **Output:** count × U, e.g. 2 dots → 15 625 Hz.

## Version 1: how the netlist works

All blocks are plain FAs (ADD = min(Σ, K), SUB = max(0, K − Σ), the ADD/SUB source's level selects SUB). Logic values are K (true) or 0 (false).

| Block | FAs | What it does |
|---|---|---|
| x decoder | 1 000 | 200 comparators x ≥ k → one-hot column select E_x |
| y decoder | 820 | 202 comparators → row phase P_b = y mod 3 |
| colour | 14 | dark = R, G and B all below 64 |
| row banks | 5 400 | per column and per phase: dark bit and vertical dark run, held in 3-FA cells (sel ? new : itself) |
| bank select | 4 000 | picks the banks of rows y−1 and y−2 for the current phase |
| runs and flags | 5 200 | for row y−1: run length from the left; wide = a run ≥ 21, tall = a column run ≥ 21; flags inherited from overlapping runs of row y−2; run totals by prefix and suffix chains over all 200 columns |
| events | 1 599 | a run of row y−2 that does not continue into row y−1 is the bottom of its dot: if wide and tall, one event (U) at its right end |
| flag latches | 3 600 | flags per column, latched per phase |
| count | 21 | count per phase = previous count + events; output = count × U |
| **Total** | **21 654** | 179 331 list entries, 422 levels, 3 804 loop reads (cells reading themselves or held banks) |

**Key ideas:**
- **Stored rows:** the chip keeps two complete rows in FAs. While row y streams in, rows y−1 and y−2 are processed **combinationally over all 200 columns in one pass**: prefix and suffix chains, 200 levels deep.
- **Idempotent writes:** every write is recomputed from held values. Repeated passes for the same pixel, measurement jitter, or inputs measured in any order give the same state.
- **Exact comparisons:** comparators compare against half-unit thresholds ((k − ½) U) with two gain stages of 63. They are exact while the measurement error is below ½ U.
- **Counting each dot once:** a dot is counted once, at the bottom of its last run, with the flags gathered over all its rows. The dots are assumed convex; a U-shaped dot could be counted twice.

## Version 1: results

Every run was simulated with exact 48-bit FA arithmetic in level order, with one pass after every input change (`sim_netlist.c`). See `results.txt`.

| Image | Dots (px) | Reference | Chip | Measurement error |
|---|---|---|---|---|
| test image | 34, 26, 18, 12 | 2 | **2** | 0, ±1 000 ppm (+2 re-measurements per pixel), ±1 800 ppm |
| image2 | 40, 22, 20, 18 | 2 | **2** | ±500 ppm |
| image3 | 20, 20, 20, 20 | 0 | **0** | ±500 ppm (+1 re-measurement) |
| image4 | 44, 30, 60, 24 | 4 | **4** | ±1 000 ppm |
| image5 (boundary) | 21, 20, 21, 19 | 2 | **2** | ±500 ppm |
| test image | 34, 26, 18, 12 | 2 | 256 (fails) | ±2 500 ppm: beyond the ±1 960 ppm margin |

The margin: ½ U at the largest value, 255 U, is ±1 960 ppm. A gate of ≥ 5 µs (1 000 ppm) is enough; 10 µs (500 ppm) leaves room.

## Version 1: size, chips and speed

- **FAs:** 21 654, so 2 chips, as allowed by the experiment's conditions.
- **Natural split:** columns 0–99 on one chip and 100–199 on the other.
  - The 5 sensor inputs go to both chips (board fan-out), and each chip has its own decoders (the y decoder twice, +820 FAs).
  - About 9 values cross the link: the left-to-right chains at column 99→100, the right-to-left chains at 100→99, one dark bit and the event sum.
  - An imported chain value starts one more pass on the receiving chip, so a row's processing settles after 2–3 passes instead of 1.
- **Pass time on one chip** (13 engines, 200 MHz): 179 331 entries / 13 + 422 levels × ~5 clocks ≈ 16 000 clocks ≈ **80 µs** (about half per chip when split).
- **Pixel time:**
  - measurement: up to one period of the slowest input, ~128 µs at value 1;
  - passes: X, R, G, B, 4 × ~40–80 µs;
  - in total ≈ 0.2–0.45 ms per pixel, **~8–18 s per 200 × 200 image**.
- **What sets the speed:**
  - **Comparators:** about 800 comparators make up ~60 % of the list entries (2 × 63 for their gain stages).
  - **Pixel stream:** pixels come in one at a time.
  - **Faster options:** a sensor that delivers a whole row in parallel, or comparators that need fewer entries.

## Files

| File | Purpose |
|---|---|
| `make_image.py` | Test images (`.rgb` raw, `.png`) and the reference count (connected dark pixels, bounding box ≥ 21) |
| `gen_netlist.py` | Generates the FA netlist (`netlist.txt`) and `netlist_stats.txt` |
| `sim_netlist.c` | Streams an image through the netlist with exact FA arithmetic: `gcc -O3 -o sim_netlist sim_netlist.c`, `./sim_netlist netlist.txt image.rgb 200 200 <ppm> <extra passes> <seed>` |
| `results.txt` | All runs |
| `test_image.png`, `image2.png` … `image5.png` | The test images |
| `gen_netlist_line.py` | Version 2: generates `netlist_line.txt`, `netlist_line_probes.txt` (ids of f_clk, clk, peak, ...) and `netlist_line_stats.txt` |
| `sim_line.c` | Version 2: streams an image on one line: `gcc -O3 -o sim_line sim_line.c`, `./sim_line netlist_line.txt image.rgb 200 200 <f_clk Hz> <ppm> <reps> <mix 0/1> <drift ppm> <seed> netlist_line_probes.txt` |
| `results_line.txt` | Version 2: all runs and the calculated margins |
| `image6.png` | Version 2 worst case: the test image's dots at grey 63 on a background of grey 64 (`python3 make_image.py image6 34 26 18 12 1 boundary`) |
