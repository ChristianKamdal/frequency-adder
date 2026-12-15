# Experiment 4: letter and digit reader with pattern counting (2026-12-15)

Can the chip read a character, 0–9 and A–Z, from the same kind of pattern counts that found circles in
experiment 3b? The user's guidance for the evolution:
* use more of the outputs to show the result;
* a 2-step solution: first the basic shapes, then their alignment.

**Result in short.**
* **Step 1 alone does not work:** pattern counts over the whole character reach about 74 % on the test set.
* **Step 2 brings it to 94–97 %:** the same counts per third of the character's box (top / bottom, left /
  right).
* **The best design (`step2_scratch_97`):**
  * 5 evolved patterns, 1 240 FAs;
  * 96.8 % on new images in the training fonts, 86.8 % in 2 fonts it never saw;
  * it equals the 22-pattern start (2 459 FAs, 94.0 % / 87.4 %) at half the FAs.
* **Chip simulation:** every built netlist gave exactly the model's counts, scores and answers.

![examples](letters.png)

*Examples: one row per font (8 training fonts, then the 2 unseen ones: FreeSans, Caladea).*

## Images

`make_letters.py`:
* **One character per 64 × 64 frame:**
  * anywhere in the frame, any size: 14–44 px high;
  * rotated −4…+4°;
  * ink grey 0–40, background 190–250 with noise;
  * the chip calls a pixel dark below grey 64.
* **Fonts:** 8 for training (DejaVu Sans / Sans Bold / Serif, Fira Sans, Inter, Liberation Sans / Serif,
  Carlito), 2 never used (FreeSans, Caladea).

| Set | Images | Used for |
|---|---|---|
| train | 5 760 (20 per character and font) | the weights |
| val | 5 760 | selection in the evolution |
| test | 2 880 | the result, training fonts |
| unseen | 1 440 | the result, 2 new fonts |

The script stores what the chip would count: the 3 × 3 window histograms of the 3b readout (10 parallel rows,
bands of 8). They are split by where each window's centre lies in the character's box:
* **Rows:** a window is in the top, middle or bottom third, tested as 3 (y − top) ≥ h and ≥ 2h, where h is
  the box height.
* **Columns:** the same tests for left, middle and right, with the box width.

The script also stores the box's height h and width w.

## The reader

1. **Step 1, basic shapes:** 3 × 3 patterns. Each pixel of a pattern is dark, light or don't care. Each
   pattern is counted over the whole frame.
2. **Step 2, alignment:** the same pattern is also counted in the top and bottom thirds (flag y) and in the
   left and right thirds (flag x).
   * The middle thirds need no counter: middle = whole − top − bottom, and the reader is linear.
3. **Scores:** 36 integer scores, S_c = B + Σ W[c, f] × F_f.
   * The features F are the counters, h and w, each counted in its own unit m × 8^k.
   * Divided by h × w every feature would be independent of size. The division is the same for all 36 scores,
     so the chip skips it: it never has to divide.
4. **Answer:** the highest score wins. A tie counts as no answer.

**Output (user's choice):** 8 output channels × 5 bands between 1 and 2 MHz, which gives 40 codes. Character
n (0–9 then A–Z) is shown on channel n ÷ 5, at the band centre 1.1 + 0.2 × (n mod 5) MHz; the other channels
stay at 0 Hz. 4 codes are spare; one could carry "not sure" (the close call).

**Where the zones come from (both built):**

| | a: chip counts CK and RD | b: sensor zone lines |
|---|---|---|
| Inputs | 12 (as 3b) | 15: ZT, ZB (first window row in the middle / bottom third of each band) and XZ (the column's third) |
| Scans | 2: the sensor sends the frame twice. Scan 1: the chip finds the box and counts per frame. Scan 2: per zone. The chip knows scan 2 from its band counter. | 1: the sensor knows the box |
| Box logic | first / last dark line per column, any-dark per column, 4 running maxima (top and left stored as K − value, so they start at 0) | the same (h and w are still needed) |
| Zone logic | exact comparisons of positions with the box (gain stages) | thresholds on the 3 lines (4 gain stages each) |

**Finding:** the sensor lines save the second scan (about half the scan time), not FAs. Decoding 3 measured
lines costs as much as the chip's exact comparisons (1 248 against 1 240 FAs).

## Evolution (`evolve_letters.py`)

* **What evolves:**
  * the pattern set: change a pixel (dark / light / don't care), add, remove;
  * each pattern's y / x flags;
  * the weight range Q.
* **Weights:** retrained for every candidate (multinomial logistic regression on the size-independent
  features, warm-started from the parent), then rounded to integers in [−Q, Q] with a unit per counter. The
  fitness is the accuracy of that integer reader, exactly as the chip computes it.
* **Selection, (1 + 4) with neutral drift**, in order:
  1. validation accuracy up to a bar;
  2. fewer FAs;
  3. shorter scan time.
* **The bar:** the 22-pattern start's own accuracy (94.2 % on val, step 2; 74.6 %, step 1). The `_97` run used
  97 % instead.
* **Starts:**
  * guided = the 22 patterns of experiment 3 / 3b, with all flags in step 2;
  * scratch = 6 random patterns.
* **Run length:** 25 minutes each, about 3 000–3 800 generations.
* **Cost model:** the FA cost model in the evolution leaves out the fixed blocks (box, zones, position). The
  numbers below are from the built netlists.

## Results (`evo/results.md`)

| Design | Patterns | FAs (a / b) | Scan time a / b (4 µs gate) | Test | Unseen fonts |
|---|---|---|---|---|---|
| step 1, 22 patterns (start) | 22 | 1 221 | 50 ms | 74.2 % | 64.7 % |
| step 1, guided | 21 | 1 197 | 50 ms | 74.4 % | 64.7 % |
| step 2, 22 patterns (start) | 22 | 2 459 / 2 467 | 171 / 85 ms | 94.0 % | 87.4 % |
| step 2, guided | 11 | 1 404 / 1 412 | 115 / 58 ms | 93.0 % | 85.1 % |
| step 2, from scratch | 5 | 1 224 / 1 232 | 114 / 57 ms | 94.1 % | 85.4 % |
| **step 2, from scratch, bar 97 %** | **5** | **1 240 / 1 248** | **114 / 56 ms** | **96.8 %** | **86.8 %** |

* **Step 2 is what makes it work.** Counts over the whole character cannot tell apart characters made of the
  same strokes: Q and Y, J and 1, 8 and 6 / 3, M and W. Counting the same patterns per third adds where the
  strokes are, and accuracy rises by about 20 points.
* **From scratch beat guided.** Patterns with don't-care pixels match more variants of a stroke than the exact
  patterns of the circle experiment. Five of them do the work of 22.
* **Accuracy costs little:** the 97 % bar gave the same size as the 94 % bar (1 240 against 1 224 FAs). The
  start's level was a low bar.
* **New fonts are the real limit:** 85–87 % against 93–97 %. The weights learn the 8 training fonts. More fonts
  in training is the obvious next step.
* **Most mixed up:**
  * the look-alikes: O / 0, I / 1 / L, S / 8, 3 / 8, F / P, C / O, R / P;
  * the weakest characters of the best design: L 84 %, 6 88 %, 1 90 %.
* **Where the FAs go (best design, version a, 1 240 FAs):**
  * the reader itself is about 370 FAs: patterns 109, counters 102, scores 161;
  * fixed parts: interface 260, box 122, zones 124, position 27;
  * the 36-way answer is 335 FAs: argmax 106, outputs 229.
  * The 23 700 list entries are mostly the weights. They set the pass time and so half of the scan time.
* **Chip simulation (`verify_letters.py`, ±1 250 ppm, random measurement order):** all counters, h, w and all
  36 scores were bit-exact, and the character read from the 8 channels equalled the model's answer, on every
  image tried:
  * the best design: 108 test images in each version, plus 36 in unseen fonts;
  * every other design: 36 images.

### Patterns of the best design

Black = dark, white = light, grey with a cross = don't care. Under each: the counters built from it, and the
characters whose scores it raises or lowers most (test images).

![patterns step2_scratch_97](patterns_step2_scratch_97.png)

The other designs: `patterns_step2_scratch.png`, `patterns_step2_guided.png`, `patterns_step1_guided.png`.

Read as strokes, roughly:
* P1: the right side of a vertical stroke;
* P2: a lower-right edge;
* P3: a thin diagonal step;
* P4: the top edge of a horizontal stroke;
* P5: a diagonal stroke.

The zone counters turn these into "where". P4 counted in the top third raises T, 7 and P; counted in the bottom
third it raises L and E and lowers 7 and P. The weights come from `evo/design_step2_scratch_97.json`.

## Files

| File | Purpose |
|---|---|
| `make_letters.py` | image sets → `data/*.npz` (not in git; ~1.5 min to make), `letters.png` |
| `evolve_letters.py` | the evolution: `python3 evolve_letters.py step2 scratch --minutes 25 --seed 4 --target 0.97 -o evo/step2_scratch_97.json` |
| `gen_netlist_letters.py` | design file + full netlist, version a or b: `python3 gen_netlist_letters.py evo/step2_scratch_97.json b` |
| `sim_letters.c` | chip simulation of a frame (`gcc -O3 -o sim_letters sim_letters.c`) |
| `verify_letters.py` | built netlist through the simulation, compared with the model |
| `compare_letters.py` | `evo/results.md` |
| `draw_patterns.py` | `patterns_<design>.png` |
| `evo/*.json`, `evo/*.log` | each run (genome, float weights, improvements) and its progress |
| `evo/design_*.json` | finished designs: patterns, feature keys, units, integer weights, E, B, accuracy |
| `evo/verify_*.json` | per-image chip results |
| `netlist_*_stats.txt` | size of each built netlist |

All runs: `python3 make_letters.py`, then the evolve commands in the logs' JSON (mode, start, seed, minutes,
target), then `gen_netlist_letters.py`, `verify_letters.py`, `draw_patterns.py`, `compare_letters.py`.
