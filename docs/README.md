# Documentation

The repository holds two chips and their tools:

| Folder | Content |
|---|---|
| `docs/` | documentation, one section per part (this index) |
| `src/adder/` | single frequency adder chip: Python model (`frequency_adder`) and examples |
| `src/matrix/` | frequency matrix chip: VHDL RTL (`rtl/`), GHDL testbenches (`tb/`), synthesis check (`syn/`), experiments (`experiments/`) |
| `src/tools/` | host software for the matrix chip (`frequency_matrix`: fmtool, fmsim, fmtrain) |
| `fpga/` | FPGA development: Artix-7 test board, ECP5 prototype, FPGA synthesis and capacity |
| `tests/` | pytest suite for all Python code (`python -m pytest`) |

## Single frequency adder – [`adder/`](adder/)

* [design-notes.md](adder/design-notes.md) – decision log of the single-FA chip.
* [lqfp80-pinout.md](adder/lqfp80-pinout.md), [lqfp80-pinout.html](adder/lqfp80-pinout.html) – package and pins.
* Model and usage: the [repository README](../README.md).

## Frequency matrix chip – [`matrix/`](matrix/README.md)

Start with [matrix/HANDOFF.md](matrix/HANDOFF.md) (status, decisions, next steps), then
[blocks.md](matrix/blocks.md) and [architecture.md](matrix/architecture.md). Index: [matrix/README.md](matrix/README.md).

## Next to the code

These guides sit beside what they describe:

* RTL, register map, testbenches: [src/matrix/README.md](../src/matrix/README.md)
* Experiments: [evolution](../src/matrix/experiments/evolution/README.md),
  [imaging](../src/matrix/experiments/imaging/README.md), [patterns (experiment 3)](../src/matrix/experiments/patterns/README.md), [shared imaging test set](../src/matrix/experiments/imaging_testset/README.md), speech (`src/matrix/experiments/speech/`, described in
  [matrix/examples.md](matrix/examples.md))
* Host software (fmtool, fmsim, fmtrain): [src/tools/frequency_matrix/README.md](../src/tools/frequency_matrix/README.md)
* FPGA: [fpga/README.md](../fpga/README.md), [Artix-7 test board](../fpga/artix7/README.md),
  [ECP5 prototype](../fpga/ecp5/README.md)
