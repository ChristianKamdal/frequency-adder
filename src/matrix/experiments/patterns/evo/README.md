# Evolution of the experiment 3b classifier (10 lines), 2026-12-15

The criteria, as set by the user:
* **Result:** at least 19 of 22 right on the shared test set (`../../imaging_testset`).
* **Beneficial mutations:** fewer FAs, and a shorter scan time.

Two starts: **guided**, from the hand-made 3b classifier, and **from scratch**, from 4 random patterns and
random logic.

## What evolves (`../evolve_3b.py`)

The sensor interface stays fixed: data front ends, column-ready and row-done logic, and 2 stored columns per line
(256 FAs). Evolution works on the part that decides:

* **Patterns:** up to 24. Each pixel of a pattern is dark, light or don't care, and a don't-care pixel costs no
  list entry. A pattern is 1 FA per window row, so 8 FAs.
* **Counters:** each pattern is assigned to a counter (6 FAs, at most 7 patterns per counter).
* **Decision:** a program of FAs over the counter values and the constants Uc and Uc/2. The output reads as
  "circle" when OUT ≥ K/2.

**Selection:** (1 + 4) with neutral drift, one criterion after the other:
1. training accuracy, up to the hand design's;
2. test score, up to 19/22;
3. fewer FAs;
4. shorter scan time.

**Guard against learning the 22 test images:**
* Every candidate must also be at least as good as the hand design on random training shapes: 420, or 1 500 in
  the later runs.
* At the end, every design is scored on 420 fresh shapes that no run trained on (`../compare_evo.py`).

**Exact by construction.**
* The answers come from the window histograms of the shared images (`par_reference`, bit-exact with the chip
  simulation) and exact FA arithmetic.
* The cost model (FAs, entries, levels, scan time) equals the rebuilt netlist (`../gen_netlist_evo.py`).
* Every design was rebuilt and run through the chip simulation (`../sim_par.c`, `../verify_evo.py`): **its answers
  equal the evolution's prediction on 22/22 images, for all 8 designs.**

## Results (`results.md`, 4 µs gate)

| Design | Training shapes | FAs | Scan time | Test set | Fresh shapes | Notes |
|---|---|---|---|---|---|---|
| hand 3b, as built | — | 635 | 0.26 s | 19/22 | — | 10 of its 22 patterns are counted but not used |
| hand 3b, unused patterns removed | — | 495 | 0.242 s | 19/22 | **91.9 %** | misses T3, S4, S13 |
| guided, seed 1 | 420 | 329 | 0.186 s | 20/22 | 87.4 % | |
| guided, seed 2 | 420 | 316 | 0.188 s | 19/22 | 84.5 % | |
| **guided, 1 500 shapes** | 1 500 | **342** | **0.188 s** | 19/22 | **92.9 %** | same misses as the hand design |
| **guided, 1 500 shapes, 30 min** | 1 500 | **334** | **0.189 s** | **20/22** | **91.7 %** | misses T3, S13 |
| scratch, seed 1 | 420 | 327 | 0.186 s | 19/22 | 83.3 % | |
| scratch, seed 2 | 420 | 337 | 0.190 s | 19/22 | 82.6 % | |
| scratch, 1 500 shapes, 30 min | 1 500 | 484 | 0.210 s | 19/22 | 88.1 % | training criterion not reached (1 320 of the 1 368 needed) |

**What came out:**

* **Every guided run met the criteria and cut the classifier hard.** The whole netlist went from 635 FAs (495
  without the unused patterns) to 316–342 FAs (−47 to −50 %). Scan time went from 0.26 s to about 0.19 s (−27 %).
  It got there in three ways:
  * 4–6 patterns with don't-care pixels instead of 22 exact ones;
  * 3–4 counters instead of 22;
  * 9–14 decision FAs instead of 71, so 24–27 levels instead of 30.
* **Training size matters.** With 420 training shapes, both starts reached the criteria but did worse on fresh
  shapes (83–87 % against 92 %): they had partly learned the training set. With 1 500 shapes, the guided runs
  are as good as the hand design on fresh shapes (91.7 % and 92.9 %) at about half its FAs.
* **From scratch is harder.**
  * With 420 shapes it met the criteria (327 and 337 FAs), but its rules generalise worst (83 %).
  * With 1 500 shapes it did not reach the hand design's training accuracy in 30 minutes.
  * It needs far more generations, or the guided start.
* **The misses stay on the near-circles.** The best guided designs miss the 20 px and 16 px circles and the
  octagon (T3, S4, S13), the same cases as the hand design. Evolution did not learn to tell those apart. The
  4-dot image T3 is missed by the hand design and by every guided design except seed 1, which misses S10
  (the triangle) instead.

**Candidate to carry on with: guided, 1 500 shapes, 30 min (`guided_1500b.json`).** It has 334 FAs, a 0.189 s
scan, 20/22 on the test set and 91.7 % on fresh shapes. Its patterns (x = don't care):
`1xx/0xx/xxx`, `xxx/1x1/0x0`, `x01/0xx/1xx`, `10x/xx1/xxx`, `01x/x1x/x0x`, in 4 counters, and 14 decision FAs.
`guided_1500.json` (342 FAs, 19/22, 92.9 %) is the safer choice on fresh shapes.

## Files

| File | Purpose |
|---|---|
| `../evolve_3b.py` | the evolution: `python3 evolve_3b.py guided --minutes 30 --seed 5 --train-n 1500 -o evo/guided_1500b.json` |
| `../gen_netlist_evo.py` | the full 3b netlist around an evolved classifier → `netlist_evo_<name>.txt` |
| `../verify_evo.py` | that netlist through the chip simulation on the shared test set |
| `../compare_evo.py` | all designs: size, scan time, test set, fresh shapes, chip check → `results.md` |
| `*.json` | each run: genome, scores, the improvements over time |
| `*.log` | each run's progress |
| `results.md` | the full table |
| `../netlist_evo_*_stats.txt` | size of each rebuilt netlist |
