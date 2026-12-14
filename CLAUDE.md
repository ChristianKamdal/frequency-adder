# Notes for Claude

## What is in this repo
Layout: `docs/` (by section: `adder/`, `matrix/`; index `docs/README.md`), `src/` (code: `adder/`, `matrix/`,
`tools/`), `fpga/` (FPGA boards and builds), `tests/` (pytest for all Python code).

- **Single frequency adder chip** (Python model): `src/adder/frequency_adder/`, `src/adder/examples/`,
  `tests/` (pytest), `docs/adder/design-notes.md`, `docs/adder/lqfp80-pinout.*`.
- **Frequency matrix chip** – a separate chip under design: many frequency adders on one die with a
  programmable matrix (value routing) and a chip-to-chip value link.
  - Docs: `docs/matrix/`. **Start with `docs/matrix/HANDOFF.md`** (status, decisions,
    next steps), then `blocks.md` (each block explained) and `architecture.md` (full design note).
    The folder index is `docs/matrix/README.md`.
  - RTL: `src/matrix/` – VHDL-2008 (`rtl/`) with GHDL testbenches (`tb/`, run `./run.sh` in `src/matrix`);
    README has the register map. Experiments (speech, evolution, imaging): `src/matrix/experiments/`.
  - Host software: `src/tools/frequency_matrix/` – `fmtool` (load netlists over SPI), `fmsim` (simulator process, Python
    model or GHDL RTL), `fmtrain` (evolve netlists); usage in `src/tools/frequency_matrix/README.md`, tests in
    `tests/test_frequency_matrix.py`.
  - FPGA: `fpga/ecp5/` (prototype build), `fpga/artix7/` (Artix-7 35T test board: KiCad project generated
    from `fpga/artix7/board/design.py`, BOM, XDC, Vivado script) and `fpga/syn/` (Yosys builds, block-RAM capacity).

## Working rules
- **Never commit or push.** The user commits over SSH. Edit files, then list the changed files.
- Do not add the `Claude outputs/` folder to commits (it is git-ignored).
- Record decisions with dates in `docs/matrix/HANDOFF.md` and `architecture.md`; keep the
  copies in the claude.ai Project "Frequency Adder" in step (list in `docs/matrix/README.md`).
- Label estimates as estimates; compute numbers with a script where possible.
- Board files are generated: change `fpga/artix7/board/design.py` and run `fpga/artix7/board/make_all.sh` (KiCad 7 + its Python
  module, `pip install sexpdata`); do not hand-edit the KiCad files or the XDC.

## Tools used
- Python 3 (model, generators, experiments), GHDL 4 (RTL tests), Yosys + GHDL plugin, nextpnr-ecp5 (ECP5),
  Vivado ML Standard (free, Artix-7), KiCad 7+ (board), gcc (evolution experiments in C).
