# Imaging experiment: counting black dots with frequency adders (2026-12-11)

An invented sensor streams an image into the frequency matrix one pixel at a time on 5 inputs. The FA netlist counts the black dots that are **wider and taller than 20 pixels** (bounding box ≥ 21 × 21) and puts the count on an output pin as a frequency.

![Test image: 2 × 2 grid of dots, 34, 26, 18 and 12 px](test_image.png)

## Sensor interface (invented)

| Input | Carries | Frequency (unit U = 7 812.5 Hz = 2 MHz / 256) |
|---|---|---|
| R, G, B | colour 1–255 | 1–255 U = 7.8 kHz – 1.99 MHz |
| X | column 0–199 | (x + 1) U |
| Y | row 0–199, then 2 blank rows | (y + 1) U |

- **Order per pixel:** raster order. The sensor changes Y (when the row changes), then X, then the colour, and holds each until it has been measured. Any order works as long as X and Y change before the colour, because every write is recomputed until the pixel is left.
- **End of image:** after the image the sensor sends 2 white rows, so the lowest dots are finished.
- **Output:** count × U, e.g. 2 dots → 15 625 Hz.

## How the netlist works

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

## Results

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

## Size, chips and speed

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
