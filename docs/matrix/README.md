# Frequency matrix chip – documentation index

A separate chip from the single frequency adder in the repo root: many frequency adders (FAs) on one die,
connected by a programmable matrix (value routing), configured over SPI, chainable over a value link.

## Reading order for a new session

1. [HANDOFF.md](HANDOFF.md) – status, decisions, open questions, what to do next. **Start here.**
2. [blocks.md](blocks.md) – each block explained (RAM and value link in detail).
3. [architecture.md](architecture.md) – the full design note with all decisions, numbers and history.
4. [capabilities.md](capabilities.md), [examples.md](examples.md) – what one chip can do, worked netlists.
5. [prior-art-and-licensing.md](prior-art-and-licensing.md) – similar chips, licences.
6. Hardware: [`src/matrix/README.md`](../../src/matrix/README.md) (RTL, register map, testbenches),
   [`fpga/`](../../fpga/README.md) (ECP5 prototype, Artix-7 test board) and the host software
   [`src/tools/frequency_matrix/README.md`](../../src/tools/frequency_matrix/README.md).

## Files in this folder

| File / folder | Content |
|---|---|
| `HANDOFF.md` | session handoff: status, decision table, open questions, next steps |
| `blocks.md` | block-by-block guide |
| `architecture.md` | design note (decisions, proposals, sizing, cost, power, package, configuration) |
| `capabilities.md` | investigation of what one chip can do |
| `examples.md`, `example_3bit.py`, `example_8bit.py`, `example_band_mul.py` | worked configurations, computed with the engines' arithmetic |
| `prior-art-and-licensing.md` | related chips and licences (2026-12-13) |
| `cost_power_model.py`, `cost_power.csv`, `cost_power.png` | die cost and power vs number of FAs |
| `block-diagram-link.svg`, `section-diagram.svg`, `one-input-system.svg` | block diagram with the value link and the proposed PLL; multi-chip section; one input feeding a linked system and its limits |
| `presentation/` | overview deck (24 slides, 2026-12-15): PDF, browser version with speaker notes, slide sources; copy of the claude.ai deck, see its README |
The scripts here only compute numbers for these docs. The experiments (code, data and results) are in
`src/matrix/experiments/`:

| Folder | Content |
|---|---|
| `src/matrix/experiments/speech/` | audio and spoken-letter investigation |
| `src/matrix/experiments/evolution/` | evolutionary design experiments (CGP in C, letter classifier pure vs guided) |
| `src/matrix/experiments/imaging/` | imaging experiments 1 and 2: dot counter on an invented pixel-streaming sensor (21 654 FAs; version 2: one self-clocked line, 21 280 FAs) |
| `src/matrix/experiments/patterns/` | imaging experiment 3: 3×3 pattern bank and circle signature on the line stream (2 702 FAs), fixed against learned f_clk; 3b: parallel rows + detector clock + row-done line (635 FAs for 10 rows) |
| `src/matrix/experiments/letters/` | imaging experiment 4: letter / digit reader (0–9, A–Z, any place and size) from 3×3 pattern counts per frame and per third of the character's box; evolved: 5 patterns, 1 240 FAs, 96.8 % (86.8 % in unseen fonts); output 8 channels × 5 bands |
| `src/matrix/experiments/imaging_testset/` | one shared test set (22 images, answer key) and runner for imaging experiments 1–3b, with the comparison |

Imaging experiments, newest first: 4 (`letters/`), 3b and 3 (`patterns/`), 2 and 1 (`imaging/`); table in HANDOFF.md.

Host software (fmtool, fmsim, fmtrain): `src/tools/frequency_matrix/`; see its README.

## Copies in the claude.ai Project "Frequency Adder"

`claude/frequency-matrix-architecture.md` (= architecture.md), `claude/frequency-matrix-handoff.md`
(= HANDOFF.md), `claude/frequency-matrix-blocks.md` (= blocks.md), `claude/artix7-test-board.md`
(= `fpga/artix7/README.md`). The repo versions are the reference; update the copies
when the originals change.
