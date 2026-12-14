# Evolution on the frequency matrix

Can evolutionary pressure design configurations for the chip? The chip is a good
target for evolution. A configuration is only a netlist of unchanged FAs, and the
arithmetic is exact and deterministic (48-bit values, `min(Σ, K)` / `max(0, K−Σ)`).
So a configuration evolved on a PC model behaves bit for bit the same on every
chip. Thompson's 1996 evolved FPGA circuit did not have this property: it relied on
analogue quirks of one particular die and did not work on another.

Two experiments were run, and every result was checked on cases that evolution
never saw.

| Files | What they do |
|---|---|
| `cgp.c` | Cartesian Genetic Programming in C with the exact FA arithmetic. Each node is an FA with one ADD/SUB source and 4 connection slots (source × multiplicity 0..63, at most 63 entries). It uses a (1+4) evolution strategy with neutral drift. The fitness is the error first; once all cases are exact, it is the active FA count. |
| `verify.py` | Re-runs an evolved netlist on unseen cases. For `enc3` it tries 9 other values of C1. For the band detector it sweeps 0–3000 Hz in 0.01 Hz steps, then 20 000 log-spaced points up to 2 MHz, with the input level low and high. |
| `results/*.txt` | The evolved netlists (`problem`, `seed`, active FAs, then the netlist). `band_hand.txt` is the hand design from `examples.md`, written in the same format. |
| `../speech/evolve_classifier.py`, `../speech/evolve_classifier_output.txt` | Experiment 2. |

Build and run: `gcc -O3 -o cgp cgp.c -lm`, `./cgp band2 4 8000000 40 > r.txt`, `python3 verify.py r.txt`.

## Experiment 1: evolution from scratch

### 3-bit level → frequency encoder (`enc3`)

The inputs are three pin levels and C1 = 1 Hz. The required output is v × C1.
There are 8 test cases.

| | FAs | Unseen cases (other C1 values, 1 mHz–285 kHz) |
|---|---|---|
| Hand design (`examples.md`) | 11 | correct |
| Evolved, 5 of 8 seeds exact (20 M generations each) | **7** (one seed: 8) | 72/72 correct for all of them |

The evolved encoders use the levels of the bit inputs as ADD/SUB selectors. For
example, `SUB(bit2: 63×bit2)` gives K when bit2 is high. They then combine these
gated K values with clamps. The results are correct for any C1, not only the
trained 1 Hz, so they did not overfit. They are also hard to read, unlike the hand
design.

### Band detector 435–445 Hz (`band`, then `band2`)

The inputs are the measured f, C1 = 435 Hz and C2 = 445 Hz. The required output
is K when 435 < f < 445, and 0 otherwise.

| | FAs | Unseen sweep (640 000 cases): where it is wrong |
|---|---|---|
| Hand design (2 × A−B, 2 × 4 gain stages, AND) | 15 | 435.01–435.12 and 444.88–444.99 Hz, always inside the band (it never reports in-band when f is outside) |
| `band`: 52 test cases, 8 seeds | 4–7 | 7 of 8: edges 0.02–0.16 Hz wide, often *outside* the band. Seed 6 (4 FAs) also reports in-band near 31.8–34.5 kHz. |
| `band2`: stricter set (points 0.05 and 0.1 Hz outside each edge, 40 log-spaced points up to 2 MHz), 6 seeds | 5–8 | Seeds 1, 3, 4: inside the band only, **seed 4 has 5 FAs and only 435.01–435.07 Hz is wrong (better than the hand design)**. Seeds 2, 6: 445.01–445.04 Hz. Seed 5: false window near 365 Hz and near 1.99 MHz. |

Evolution found band detectors with a third of the FAs. The evolved designs get
their gain from the multiplicities in a few FAs (for example 62×f) and do not
need 4 separate gain stages. The 2 MHz full scale and the clamps do the rest.

## Experiment 2: hybrid, starting from the trained letter classifier

This experiment starts from the whole-number templates of `../speech/classify.py`:
432 FAs, 97.4 % on the unseen accents. It mutates weights and offsets (±1, or set
to 0) and keeps a change only when the training accuracy stays at or above the
floor and the FA count does not grow. The two test accents are never used during
evolution.

| Run | FAs | Train | Unseen accents |
|---|---|---|---|
| Start | 432 | 100 % | 97.4 % |
| Prune, floor 100 % (2 seeds) | 413–414 | 100 % | 81.0–81.5 % |
| Prune, floor 97 % | 412 | 97 % | 76.4–79.6 % |
| Prune, floor 100 % **and keep the training margin** | 417 | 100 % | 94.2 % |
| Offset from one constant source, prune + keep margin | **393** | 100 % | **96.4 %** |

The "keep margin" condition: the 10th percentile, over the training clips, of
(own score − best other score) / ‖W‖ may not fall below the starting value.

The 417-FA result was rebuilt as the chip netlist and run with exact FA
arithmetic. It matches the template classifier on 416/416 clips.

**Lessons**

* Pruning against training accuracy alone overfits badly. It removed 2/3 of
  the weight entries but lost 16 points on new speakers. A robustness term (the
  margin) is needed.
* Most of the 432 FAs are fixed structure that weight evolution cannot touch:
  26 × (A−B + 4 gain stages + gate + code) plus the 75-FA max chain, 336 FAs in
  all. The biggest saving came from a structural change: the 5 000-unit offset
  from one constant source instead of 50 × C3 connections. A structure-evolving
  search (CGP) can find changes of that kind. Weight evolution cannot.

## What this shows

1. The exact model transfers. Every evolved netlist gives the same values on the
   chip as in the model.
2. Evolution reliably finds smaller circuits (7 vs 11, 5 vs 15 FAs). It also
   finds the gaps in the test set (edges, false windows far from the band), so a
   dense verification sweep is part of the method, not an extra.
3. Hand designs are traceable and conservative by construction. Evolved ones are
   not. A practical flow is to evolve on the PC model, check with `verify.py`, and
   keep the hand construction where traceability matters. Fitness can also reward
   "never in-band outside the band".

## Can evolution run inside the chip without disturbing a live function?

**Yes, with a sandbox, and the existing configuration mechanism already supports it.**

* The live function uses some FAs. The rest of the 20 000 are free. A candidate
  is placed in free FAs (the sandbox) and reads the live inputs or values through
  free fan-out. No output pin selects a sandbox FA.
* Each candidate is loaded the same way: copy active → shadow, rewrite only the
  sandbox lists (plus the shadow schedule), then commit. The commit swaps banks
  between passes and leaves the value RAM alone. The live FAs have identical lists
  in both banks, so they compute the same values and the NCOs never see a change.
* Fitness is read from the value RAM over SPI. It can also be computed on chip,
  for example |sandbox − live| with two A−B FAs, so only one value has to be read.
* Test stimuli come either from the live inputs (online adaptation) or from
  constant sources reserved for the sandbox, written over SPI as test vectors.
  The constants the live function uses must not be rewritten. This is one more
  reason for the 16-constant proposal.

**What it costs the live function:**

* The sandbox's list entries share the 13 engines, so the pass is longer. With
  passes only on change, each commit also starts a pass.
* A sandbox with deep dependency levels adds levels to every pass.
* Slightly more power.

None of this changes a live value. It only adds latency, within the pass budget.

**Speed:** one candidate takes an SPI write, a commit and about one pass per test
case, roughly 0.5–1 ms per case. `band2` (130 cases) is then about 0.1 s per
candidate. The 8 M-generation runs above would take weeks on the chip, against
minutes in C. So large searches belong on the exact PC model. In-chip evolution
suits *online adaptation*: small changes (weights, thresholds) whose fitness comes
from real signals that a model does not have.

## Chip pair: two chips that check each other

Chip pair: chip A runs the live function. Chip B receives the same inputs, either
through board fan-out or over the value link with B as a section member importing
A's input values. B evolves or adapts. The two chips' outputs are compared, either
on chip with A−B over the link or by the host. This gives:

* full isolation: a mistake in B's configuration can never touch A, including the
  extra pass latency and the shared constants above;
* redundancy and fault detection while B runs the same configuration as A;
* a safe hand-over: once B's candidate has beaten A over a long run on real
  inputs, its configuration is copied into A's shadow bank and committed (or the
  chips swap roles), and B starts the next round.

The sandbox costs nothing extra. The pair costs a second chip and board space but
gives full isolation. Both use only features that are already decided or proposed
(shadow banks, commit, value link).

**Limits (added 2026-12-10):**
* Two identical copies of a function in one chip are a fault check only. The check needs both copies to stay the same, so neither can evolve.
* While B adapts, it runs a different configuration. Its output is then a fitness signal, not a fault check on A, and A relies on its own parity and lockstep. A third chip (A and A′ identical, B adapting) is needed if A must be checked all the time.
* Evolved and hand-made netlists for the same function differ near decision edges. A and B are therefore compared by agreement rate or tolerance, not bit for bit.

## Experiment 3: pure and guided evolution of the letter classifier (`letters/`)

Connection counts of the letter-classifier netlist evolved with a (1+1) strategy, 20 M steps, 3 seeds, fitness on the training accents only. Full results are in `letters/README.md`.

| Version | Budget | Unseen accents | FAs |
|---|---|---|---|
| Trained templates (ML) | – | 97.4 % | 432 |
| Pure (from empty) | 3 433 connections | 95.0–95.4 % | 441–445 |
| Guided (from the trained templates) | 3 433 connections | 96.9–97.1 % | 435–437 |
| Either version | none | 90.9–95.2 % | 536–557 |

- Pure evolution reaches 95 % on unseen speakers from nothing.
- Guided evolution does not improve on the trained solution.
- Without a connection budget, both inflate the counts (a bigger score gives a bigger margin), costing ~100 FAs and accuracy.
