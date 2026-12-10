# Notes for Claude

- `frequency_adder/`, `examples/`, `tests/`, `docs/design-notes.md`, `docs/lqfp80-pinout.*`:
  the single frequency adder chip (Python model).
- `docs/frequency-matrix/`: a **separate chip** under design – many frequency
  adders on one die with a programmable matrix. To continue that discussion,
  start with `docs/frequency-matrix/HANDOFF.md`.
- `hdl/frequency-matrix/`: VHDL-2008 RTL of the frequency matrix chip with GHDL testbenches (`./run.sh`).
