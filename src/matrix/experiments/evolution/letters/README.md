# Evolution of the spoken-letter classifier (2026-12-10)

Two versions of evolution on the letter classifier of `../../speech/classify.py`:

- **Pure:** starts from an empty netlist (all connection counts 0) and uses no
  machine-learning information.
- **Guided:** starts from the trained templates (logistic regression, whole numbers,
  WMAX = 15: 432 FAs, 97.4 % on the unseen accents).

## What evolves

The netlist structure is the one of `classify.py`:
- per letter, a group of FAs forms score_j = Σ W[j][i] · x_i + offset_j from the 64 band inputs;
- a fixed max chain and gates turn the highest score into the output frequency.

Evolution changes the **connection counts** W[j][i] (how often input i is connected to the + or − side of letter j, |W| ≤ 15) and the offsets. The chip computes these scores exactly, so what evolution sees is what the chip does. The structure itself (one score per letter + argmax) is the designer's choice in both versions.

- **Fitness:** training clips only (5 accents × 4 voices × 2 speeds × 26 letters = 1 040). It is the sum over clips of min(margin, 400), where margin = own score − best other score. A tie counts as wrong, as on the chip.
- **Strategy:** (1+1), 1–3 mutations per step: a count ±1, a count set to 0, an offset ±1..20. A child is kept if it is not worse. 20 million steps per run (~8 min on one core), 3 seeds per version.
- **Unseen accents** (en-gb-scotland, en-029, 416 clips) are only reported, never used for selection.

## Results

| Version | Connection budget | Train | Unseen accents (3 seeds) | Σ\\|w\\| | FAs |
|---|---|---|---|---|---|
| Trained templates (ML) | – | 100 % | **97.4 %** | 3 433 | 432 |
| Pure | none | 99.9 % | 90.9 – 93.5 % | 9 350 – 9 900 | 536 – 546 |
| Guided | none | 99.9 – 100 % | 92.1 – 95.2 % | 9 450 – 10 480 | 539 – 557 |
| Pure | 3 433 | 99.0 – 99.2 % | **95.0 – 95.4 %** | 3 433 | 441 – 445 |
| Guided | 3 433 | 99.9 % | **96.9 – 97.1 %** | 3 433 | 435 – 437 |

The best run of each version (by training accuracy) was rebuilt as the chip netlist and run with exact 48-bit FA arithmetic. The results equal the table (e.g. pure with budget: 441 FAs, 397/416 = 95.4 %; guided with budget: 437 FAs, 403/416 = 96.9 %).

![Accuracy on the unseen accents during evolution](evolution_letters.png)

## What this shows

1. **Pure evolution works.**
   - From nothing, with no gradient and no machine learning, it reaches 95 % on speakers it never heard, with about the same FA cost as the trained solution (441 against 432 FAs).
   - Accuracy on the unseen accents is already 91–94 % after the first 200 000 steps (about 5 seconds).
   - It ends 2 points below the trained templates.
2. **Guided evolution does not beat the trained solution.**
   - Starting from the trained templates, evolution keeps the training clips correct, but the unseen-accent accuracy drifts slightly down (97.4 → ~97.0 %).
   - Logistic regression already places the templates close to the best general solution for this structure; evolution only optimises the training margin.
3. **A connection budget is essential.**
   - Without one, both versions roughly triple the connection counts. A bigger score gives a bigger margin, so this pays off in the fitness. It costs ~100 extra FAs and 2–6 points on unseen speakers.
   - This is the same lesson as the pruning experiment (`../README.md`): **margin must be judged at a fixed scale (budget or normalised margin), otherwise evolution inflates instead of separating.**
4. **Where evolution helps.** Guided evolution *with* FA pressure removed FAs at almost the same accuracy (earlier experiment: 393 FAs at 96.4 %). Pure evolution gives a usable classifier when no training method exists, e.g. for a fitness that only the chip can measure.
5. **Speed.** One run takes ~10¹⁰ score updates. On the chip, through the sandbox, each step needs all 1 040 clips evaluated, so large searches stay on the exact PC model, as concluded in `../README.md`.

## Files

| File | Purpose |
|---|---|
| `prep.py` | Data and trained templates from `classify.py` → `data.npz`, `data.bin` (needs espeak-ng, scikit-learn; the clips are cached in `../../speech/clips`) |
| `evo_letters.c` | The evolution: `gcc -O3 -o evo_letters evo_letters.c`, `./evo_letters pure\|guided <seed> <steps> [log_every] [budget] > run.txt` |
| `analyse.py`, `analyse_output.txt` | Table, exact chip-netlist check, figure |
| `runs/` | Logs (`run_*`: no budget, `runb_*`: budget 3 433) and the evolved counts `W_*.txt` (26 rows: 64 counts + offset) |
| `evolution_letters.png` | Accuracy on the unseen accents during the runs |
