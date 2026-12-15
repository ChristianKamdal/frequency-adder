# Frequency matrix chip – session handoff

Read this first to continue in a new session. Then [blocks.md](blocks.md) (each block explained) and
[architecture.md](architecture.md) (the full design note). The folder index is [README.md](README.md).
Last updated: 2026-12-15 (value link decided; input timing / mixed results open question; host software: fmtool, fmsim, fmtrain; repository reorganised; imaging version 2; experiment 3: pattern signatures; shared imaging test set; T7 and fast experiment 3; experiment 3b; sensor readout by blocks; 3b with 10 lines chosen; 3b evolved; experiment 4: letter reader).

**Repository layout (reorganised 2026-12-14):** `docs/` by section (`adder/`, `matrix/`; index `docs/README.md`),
`src/adder/` (single-FA model + examples), `src/matrix/` (RTL in `rtl/`, testbenches `tb/`, `syn/`, experiments
`experiments/`), `src/tools/` (host software), `fpga/` (Artix-7 board, ECP5 prototype, FPGA synthesis), `tests/`.

## What this is
A **separate chip** from the single frequency adder (FA) modelled in
`src/adder/frequency_adder/`. Goal: many FAs on one die, any FA input connectable to any
source, configured over a serial bus. The FA behaviour itself (measure per
input, add as numbers, clamp, regenerate with a 32-bit NCO, K = f_clk / 100)
is unchanged and is defined by the existing model and `docs/adder/design-notes.md`.

## Status at a glance (2026-12-14)

| Workstream | State | Where |
|---|---|---|
| Architecture | decided: value routing, 20 000 FAs, 13 engines, 200 MHz, 64 in / 16 out, LQFP128, 65 nm LP, chip-to-chip value link (decided 2026-12-15). Proposals open: PLL + 400 MHz, TDC, parity + lockstep, value link CRC | `architecture.md`, `blocks.md` |
| RTL (VHDL-2008) | complete for the decided design + value link; PLL/TDC placeholders; all testbenches pass bit-exact (GHDL) | `src/matrix/` |
| ECP5 prototype | trial build to bitstream (8 in / 4 out, 32 FAs, 20 MHz); board pins not filled in; never run on hardware | `fpga/ecp5/` |
| Artix-7 35T test board | schematic, BOM (~USD 88), placed 6-layer PCB, planes, fiducials, BGA fan-out, XDC, Vivado script, STEP; manufacturing package for NCAB scripted (`make_fab.sh`), routing DSN ready. **Not routed (Freerouting run pending), not reviewed, Vivado not run** | `fpga/artix7/` |
| Host software | done 2026-12-14: `fmtool` (netlist → SPI writes, readback, live values; targets simulator / FT2232H board / in-process), `fmsim` (chip as a process: Python model, or the RTL in GHDL in timed windows), `fmtrain` (CGP training with a C core, accuracy or fewest-FA objective). Model = RTL checked bit for bit over SPI. **Not yet run on the board** | `src/tools/frequency_matrix/` (README) |
| Experiments | speech letters, evolution (CGP, letters pure vs guided), imaging experiments 4 (letter / digit reader, 96.8 %, 1 240 FAs), 3b, 3 (pattern counting), 2, 1 (dot counters); **imaging winner (2026-12-15): experiment 3b, 10 parallel rows, 635 FAs** | `src/matrix/experiments/` |
| Prior art, licences | no identical chip found (quick search); ASIC needs licensed foundry libraries / SRAM compiler / PLL; repo has no LICENSE file | `prior-art-and-licensing.md` |

## Next steps (pick up here)

1. **Artix-7 board to manufacturing (fab: NCAB, chosen 2026-12-13 for price):** run Freerouting on
   `fpga/artix7/board/route/fm_a7_board.dsn` and save `route/fm_a7_board.ses` (needs the user's approval in the cloud
   environment, or the user runs it on the PC: board README, *Routing*), then `make_all.sh` + `make_fab.sh`.
   Then: check the USB pair and the bucks, DRC in KiCad 8+, Vivado run, review, send `fm_a7_board_fab.zip` to
   NCAB and ask for their stackup / USB width and DFM report. NCAB makes bare boards: assembly needs a separate
   house (`fm_a7_board_assembly.zip`).
2. **Host software on hardware:** once the board runs, `fmtool -t ftdi load ...` and compare `values` with
   `fmsim` for the same inputs. Training ideas: an LUT-style or C-pass seed for larger tasks, the audio / letters
   tasks as fmtrain task files, `--evaluator sim` against `fmsim --engine rtl` for final checks.
3. **RTL:** banked list RAM (no copies, needed for larger FPGAs and silicon); front-end state in a RAM;
   CRC in the link packet's 6 control bits.
4. **ASIC preparation:** PLL IP quotes; LQFP128 pinout of the matrix chip (style of `docs/adder/lqfp80-pinout.md`);
   decide parity / lockstep.
5. **Before publishing or patenting:** patent search (see `prior-art-and-licensing.md`); choose a LICENSE.

## SRAM vs number of FAs (65 nm model; list = M × 64 × address bits × 2 banks, value = ceil(B/2) copies × (M + 74) × 48)

| FAs | List RAM | Value RAM | Total |
|---|---|---|---|
| 1 000 | 1.41 Mbit | 0.05 | 1.46 |
| 5 000 | 8.32 | 0.49 | 8.81 |
| 10 000 | 17.92 | 1.93 | 19.85 |
| 15 000 | 26.88 | 3.62 | 30.5 |
| 20 000 | 38.4 | 6.74 | 45.14 |
| 25 000 | 48 | 9.63 | 57.63 |

FPGAs with enough block RAM for banked lists (85 % usable): ECP5-45F ~1 150 FAs, Artix-7 35T ~1 070,
Artix-7 100T ~2 650, Artix-7 200T ~6 300, Kintex UltraScale+ KU5P ~16 300. The current RTL (list RAM copied
per engine) fits about a third of these.

## Host software (2026-12-14)

Package `src/tools/frequency_matrix/` (usage guide: `src/tools/frequency_matrix/README.md`). One register model shared by all three
programs, so a netlist that works on the simulator loads the same way on the board.

* **fmtool**: JSON netlist → levels, FA ids, schedule, list RAM, output selects → SPI writes to the shadow bank →
  readback check → commit → copy. Live values, status, raw read/write. Targets `sim://host:port`, `ftdi`
  (FT2232H channel B, BDBUS0–7 as on the board), `local`, `record:FILE`.
* **fmsim**: TCP server (JSON lines). Engine `model` (bit-exact Python, real time) or `rtl` (the VHDL in GHDL via
  `src/matrix/tb/tb_fm_replay.vhd` and named pipes, Linux/WSL; about 1.5 ms chip time per second, so it runs a window of
  simulated time after each request, default 1.1 ms).
* **Check model = RTL** (`fmtool check-rtl`): the same SPI session replayed in GHDL. sum_inverse and 5 random
  netlists: 562 SPI frames bit-identical, output edge counts within ±1.
* **fmtrain**: (1 + 4) CGP with neutral drift, genome slots (source, multiplicity); exact chip arithmetic for all
  cases at once; C core about 2–2.5 M evaluations/s (numpy fallback ~20 k/s). Limits in kilo-generations or time;
  objective accuracy or fewest FAs. Results: sum + difference solved with 3 FAs in under a second; 3-bit encoder
  solved by 3 of 4 seeds in 60 s each (8–9 FAs). Results verified by loading them into fmsim.
* Rule found while testing: an input used as an ADD/SUB select must carry a level, not a frequency (the RTL flips
  mode at the input's rate). The model warns about it; the trainer never builds it.

## Current state of the design (decided)

| Topic | Decision |
|---|---|
| Architecture | **Value routing**: measure each external input once, store frequency values in a value RAM, each FA is a list of 64 source addresses in a list RAM, shared sum engines add and clamp, NCOs only on output pins. |
| Matrix sources | 64 external inputs, all FA results, constant low, constant high, and 8 constant-frequency sources C1–C8 (48-bit values written over SPI; internal references, e.g. 1 Hz). |
| Matrix destinations | Every FA input A0–A62, every FA's ADD/SUB, every output pin. Any source to any destination, free fan-out. |
| Frequency range | 0 Hz (input held constant high or low) to 2 MHz, as the single FA (K = f_FA / 100 = 2 MHz at 200 MHz). Confirmed 2026-12-09; an earlier "20 MHz" in the discussion was a mistake. |
| Low frequencies | 32-bit timestamp, 48-bit values and NCOs, gate stays 0.5 ms, global timeout settable over SPI (up to ~20 s, floor ~0.05 Hz). |
| Stop detection | Adaptive timeout per input: stopped once the next edge is overdue by k of its own periods (k = 2/4/8 over SPI); reports 0 Hz. Rises are seen after 1–2 new periods, drops after 1–2 new periods (physical limit). |
| Target size | M = 20 000 FAs, **13 sum engines** at 200 MHz (0.5 ms update): ~6.6 mm die in 65 nm, ~$2.18 silicon, ~94 mW. (4 engines / 1.6 ms update was the alternative: ~$1.95, ~49 mW.) |
| External I/O | 64 inputs, 16 outputs, SYNC input, 2 extra grounds (128 pins). |
| SYNC | One SYNC pin; rising edge resets the phase of output NCOs with "follow SYNC" set (plus an SPI "sync now"). Not routed through the matrix; no per-FA SYNC (internal FAs have no NCOs). |
| Output pins | One source select per output: external input → raw pass-through of its edges (output follows the input, including its phase); FA → 48-bit NCO; constant → held low/high. |
| Package | LQFP128, all 128 pins used (pin budget in architecture.md). |
| Clock | CLK = 200 MHz, differential (LVDS); one clock domain for front ends, NCOs, SRAM and engines (K = 2 MHz). |
| Scaling | More sum engines (B) is the preferred lever: M_max ≈ T_update × f_matrix × B / 64 (worst case, all entries connected). |
| Pass scheduling | List length per FA (6 bits, unconnected inputs skipped); FAs grouped by dependency level, all engines share a level, barrier between levels, so one pass computes any loop-free configuration. Full 20 000-FA configuration ~0.5 ms per pass; Example 3 alone ~0.2 µs per pass (< 1 µs pin to output). Passes run only when an input value/level or the configuration changes (decided; free-running mode for loop configurations); capacity stays 20 000 FAs, worst case unchanged (~94 mW), Example 4 speech ~10–30 mW instead of ~45–70 mW. |
| Configuration | The matrix is updated by writing chip RAM: list RAM entries (source address per FA input / ADD/SUB), output source selects, C1–C8 and control registers are memory-mapped over Quad SPI slave + UPDATE pin; shadow bank + commit; readback; reset = all destinations constant low, outputs high-Z. Updated only while idle for now. |
| Protection | No internal shorts (one source per destination); constants are values, not supply nets; fixed pin directions; current-limited outputs with readback; loop check in the engine. |
| Principle | **Simplicity and traceability**: pure connections only, no weight field, no sign bit, no extra computational blocks. Each FA behaves exactly like the single FA chip; a configuration is a netlist that can be traced back and simulated with the existing model. |
| Die / redundancy | **One die design** (decided 2026-12-10, for now). A double-core die (~9.1 mm) does not fit the LQFP128, costs about the same per unit as two chips and needs a second mask set. Redundancy is layered: parity + lockstep engines on chip (proposal), two copies of a function in one chip (possible today), and a chip pair for whole-chip faults and safe adaptation. Single chip, pair or three chips is the system designer's choice (same silicon, only wiring and configuration differ). See architecture.md, *Redundancy and fault detection*. |
| Process | 65 nm LP for first silicon (180 nm SRAM is ~7× larger). 28 nm (or 22 nm low-leakage) later for volume or large systems: ~4× denser, ~3× less power, but mask cost ~USD 0.8–1.5 M and usually 1.8 V I/O. See architecture.md, *Process node*. |
| I/O per chip | **64 inputs / 16 outputs and 20 000 FAs kept** (2026-12-11). An 8-in / 8-out chip was explored: the link makes connectivity independent of pins, and a pin level can travel as a K/0 value (1 FA per bit). The gain was judged too small: a different die, fewer FAs per chip, and no atomic 64-bit state word across chips. See architecture.md, *Exploration: I/O per chip and the link*. |
| Value link | **Decided 2026-12-15** (user; it is in the RTL and testbench): chips chain over one-way ports, 3 pins each, TX on output pins (up to 5), RX on input pins (up to 8); roles by configuration; forwarding table per chip; ~80-bit packets. Diagram `block-diagram-link.svg` redrawn to the section model. CRC still a proposal. |
| Thermal | No heat sink needed: ≤ ~125 mW even at 25 000 FAs vs ~0.8–1 W package budget. Die size limits M first (~20–25 k FAs at a ~7 mm die). |

## How we got here (rejected options)
1. **S-T-S switch, 640 × 640 TDM channels** – the starting point. Rejected:
   the signals are separate square waves (0–2 MHz), not TDM channels.
   Routing an edge needs 1 bit per clock (200 Mb/s), so TDM capacity
   (25 000 × 64 kb/s at 200 MHz) carries only ~8 edge routes.
2. **Unclocked edge crossbar** (one multiplexer per destination) – works,
   but grows with M²: 380 FAs ≈ 38 mm² and 0.3–0.9 W in 65 nm.
3. **Value routing** – chosen; size grows ~linearly with M.

## Key numbers (65 nm, hand estimates)

| FAs | Engines | Die | Die cost (silicon) | Chip power |
|---|---|---|---|---|
| 1 000 | 1 | 2.0 mm (pad-limited) | $0.20 | 12 mW |
| 4 000 | 3 | 2.9 mm | $0.40 | 21 mW |
| 10 000 | 7 | 4.5 mm | $1.02 | 44 mW |
| 20 000 | 13 | 6.6 mm | $2.18 | 94 mW |

Biggest consumer on chip: SRAM traffic and leakage (not the outputs – NCO
outputs stop at 2 MHz). Biggest in the system: the external 200 MHz
oscillator (20–60 mW).

## RTL
VHDL-2008 RTL in `src/matrix/` (2026-12-10): fm_chip top, fm_core (config banks, front ends, engines, scheduler, outputs, link core), fm_spi, fm_link_tx/rx, PLL and TDC placeholders. `./run.sh` in `src/matrix` (GHDL) runs two testbenches: 8-bit example + inverse, 3 × 100 kHz, pass-through/constant/high-Z, band detector, copy, and a two-chip link ring with live update; all pass bit-exact. README lists the register map and the simplifications compared with silicon (array memories, no pipelining, oversampled SPI and link).

**Block-RAM version and checks (2026-12-10, later the same day).**
* **Memories:** all large memories are now `fm_ram` instances (simple dual-port, clocked read): list headers / entries and the value RAM with one copy per engine plus one auxiliary copy; schedule, level ends, routing and export tables. The register map is unchanged.
* **Engines:** pipelined, one entry per clock. The scheduler reads ahead; a single writer puts results and imports into the value RAM.
* **Random cross-check:** `tb_fm_random` with `src/matrix/tb/gen_random.py`. Random netlists, C values and input levels, every FA value compared with a reference model. 2 × 60 cases with 1, 2, 5 and 13 engines, all bit-identical. The old version also passed with 1 and 3 engines.
* **Synthesis (GHDL + Yosys, xc7), test size (M = 64, 2 engines):**
  * Block RAM is inferred.
  * Logic is ~63 000 LUTs and ~23 000 flip-flops, dominated by the 64 input front ends.
  * Timing is not checked; that needs Vivado.
* **FPGA prototype:** needs an Artix-7 200T / Kintex-7 class part, or fewer inputs. `fpga/syn/fpga_capacity.py` gives FAs per device: ~540 with 2 engines in an Artix-7 100T, about 3× more with banked lists.
* **Feature testbench `tb_fm_features`:** passes.
  * Covered: free-running and loops (integrator), SYNC pin and sync-now, IRQ, quad SPI, copy during link traffic with cable delay and skew, reset during operation.
  * Two bugs found and fixed: the link paused during a copy and lost packets; outputs kept driving after a reset.
  * Link skew window in the RTL (20 ns bits): −9 to +12 ns.
  * The link has no packet error check; proposal: a CRC in the 6 control bits.
* **FPGA prototype:** `fpga/ecp5/` targets a Lattice ECP5-45F.
  * Size: 8 inputs, 4 outputs, 32 FAs, 20 MHz core clock with K kept at 2 MHz.
  * The trial build reaches a bitstream: 70 % logic, 25.8 MHz.
  * Still needed: the board's pins in `board.lpf` (the host tool now exists: `src/tools/frequency_matrix/`, profile `ecp5`).
* **Test board, Artix-7 35T (2026-12-11):** chosen as the low-cost test version. `fpga/artix7/`.
  * XC7A35T-1FTG256C (1.0 mm BGA, 6-layer board); 15T–100T fit the same footprint, so a 100T can run all 64 inputs later.
  * Board: 64 inputs / 16 outputs on 2x17 IDC headers (Schmitt input buffers, 5 V tolerant; output drivers high-Z until enabled), USB-C with FT2232H (JTAG for Vivado + SPI host), 5 V from USB or a screw terminal, three TPS62130 bucks (1.0 / 1.8 / 3.3 V, power-good sequenced), quad-SPI configuration flash.
  * Clock: 20 MHz TCXO (±2.5 ppm) → MMCM → 20 MHz core clock; optional external 10 MHz reference on SMA through a second MMCM, glitch-free switch (DIP0).
  * Done: schematic, BOM (components ≈ USD 88), PCB placement and planes, XDC generated from the same design file. Still needed: routing, a Vivado run, review.
* **Board to manufacturing (2026-12-13, later):** fab is **NCAB** (user's choice, good pricing; bare boards only).
  * Added in `fpga/artix7/board/design.py`: 8 fiducials (3 global per side, 2 at the BGA), BGA dog-bone fan-out (196 locked
    vias 0.5/0.25 mm), net classes in one table (Default 0.1, Power 0.3, Wide 0.5 instead of 0.8 mm so it fits the
    0.5 mm pitch pins, USB 0.17 / 0.15 mm gap for 90 Ω).
  * `stackup.py`: proposed 1.6 mm 6-layer stackup, USB width from the IPC-2141 formula (estimate; NCAB tunes it).
  * `route.py`: Specctra DSN export (net classes patched in, planes as power layers) and session import; the routed
    board stays generated (design.py + stored session).
  * `make_fab.sh` / `gen_fab.py`: fab package (Gerber X2 + job, Excellon PTH/NPTH, drill maps, IPC-D-356A netlist,
    FAB_NOTES.pdf) and assembly package (BOM, pick-and-place, assembly drawings, STEP). Preview zips made; the
    final ones need the routing run.
* **Next RTL steps:**
  * banked list RAM (no copies; also the silicon plan);
  * front-end state in a RAM, processed in turn;
  * a Vivado run for timing on the chosen FPGA.

## Open questions
- Pad switching noise when up to 5 TX link ports (15 output pins) run at 200 Mb/s: check in pad-ring design; fallbacks: ≤ 3 fast TX ports, 100 Mb/s per lane, or 1–2 signal pins to supply. With all proposals: LQFP128 kept, die ~6.6–6.7 mm, ≤ ~180 mW per chip, no heat sink.
- **Decided (user, 2026-12-15), proposed 2026-12-10: chip-to-chip value link** (in the RTL and its testbench; packet CRC still a proposal), section model: one-way ports (TX on output pins, RX on input pins; 5 TX / 8 RX per chip), roles input / compute / output / ring by configuration, 80-bit packets (10-bit chip number), 4 000–16 000 routing entries, scaling 1 chip → 7-chip section (140 000 FAs, ~3 µs) → 64-chip board → ~1 024 chips (~20 M FAs, ~32 µs). Exact values, dual-use pins preferred, board-level LVDS for long paths. See architecture.md, block-diagram-link.svg, section-diagram.svg.
- **Open (2026-12-15): input timing and brief mixed results across the value link.** An input needs to be steady only during its own measurement gate (0.5 ms default; a change inside the gate gives the average). After that the value is a stored 48-bit number sent once; the chain never reads the pin again. A new measurement sends a new packet and each chip runs one more pass (a change during a pass triggers a pass afterwards), so every FA settles on the newest value. A full ~32-hop chain (~32 µs) finishes well inside a 0.5 ms gate; overlap matters only with short gate classes. Catch: where two values (two inputs, or one input that branches and rejoins over paths of different length) meet in one FA, it can for a few µs combine a new value with an old one, a short wrong blip that settles; an output NCO can show it. Packets carry no measurement number today (the 6 control bits are earmarked for the CRC proposal). Options, none decided: (a) settle-time hold on outputs (update only after the worst-case chain time since the last change; cheapest), (b) measurement counter in the control bits, compute once all values with the same number have arrived (competes with the CRC), (c) start input gates on the SYNC edge so inputs change together (narrows the window, does not remove it).
- Proposal recorded 2026-12-10: on-chip PLL with bypass and 400 MHz internal clock (K stays 2 MHz, 13 engines kept: ~0.25 ms full passes at 400 MHz, 0.5 ms in bypass); next step IP quotes. See architecture.md.
- Proposal recorded 2026-12-10: parity on list and value RAM (repair from the shadow bank, background scrubber) and lockstep sum engines: die ~6.75 mm, ~$2.30, ~110 mW worst case, LQFP128 unchanged. Decide full lockstep or a rotating 14th check engine.
0. Reset defaults for the global timeout and k (proposal: 2 s, k = 4).
1. PLL proposal: get IP quotes, then decide PLL + 400 MHz vs external 200 MHz.

## Rejected during discussion
- Weight field per list entry (and the sign bit): rejected for simplicity and traceability; repeated connections and SUB mode cover multiples and differences. Only fractional ratios (e.g. ×1.5) are lost.

## Capabilities (investigation 2026-12-09)
See `capabilities.md`: arithmetic, routing, levels → frequency, comparators/logic/band detectors, signal × signal multiplication (~140 FAs, 8-bit, checked) and division by shift-and-add, pitch tracking, spoken letters with an external FFT block (97.4 % synthetic), probably keyword spotting (an FA with the A − B construction is a ReLU unit); not: transcription, creating values from nothing. Undecided proposals there: 16 C sources instead of 8, SPI-written sources, max tree, TDC front ends (kept as proposal; see *Measurement speed* in architecture.md). Decided 2026-12-10: gate per input (4 gate classes over SPI, 2 bits per input).

## Worked examples
See `examples.md` / `example_3bit.py`: 3 pins as a 3-bit level → 0–7 Hz on output 1 (11 FAs; reference from a pin or from C1), and 1 Hz → 3 Hz. Key facts: levels steer FAs via ADD/SUB; SUB with no inputs gives K; plain connections cannot divide, hence C1–C8.

## Imaging experiments, newest first (numbering decided by the user, 2026-12-15)

| No. | Experiment | Folder | Result |
|---|---|---|---|
| 4 | letter and digit reader: pattern counts per frame and per third of the character's box, linear reader, 8 channels × 5 bands | `letters/` | 96.8 % (86.8 % unseen fonts), 1 240 FAs |
| 3b | parallel rows, column-ready and row-done lines; evolved (`patterns/evo/`) | `patterns/` | 19/22, 635 FAs; evolved 334 FAs, 20/22 |
| 3 | 3×3 pattern bank and circle signature on the one-line stream | `patterns/` | 19/22, 2 702 FAs |
| 2 | dot counter, one self-clocked line (imaging version 2) | `imaging/` | 22/22, 21 280 FAs |
| 1 | dot counter, 5 inputs (R, G, B, X, Y) | `imaging/` | 22/22, 21 654 FAs |

Folders are under `src/matrix/experiments/`. The evolution and speech folders have their own experiment
numbers, which are separate from these.

## Working style used so far
- **Commits:** the user commits and pushes (over SSH). Claude edits files and lists what changed; Claude does
  not commit. The `Claude outputs/` folder in the repo root is never committed (it is in `.gitignore`).
- Estimates are hand estimates from typical process values, stated as such.
- Numbers are worked out with a short script where possible (`cost_power_model.py`), not guessed.
- Decisions are recorded here and in architecture.md as they are made, with dates.
- Copies of some docs live in the claude.ai Project "Frequency Adder" (list in `README.md`); the repo
  versions are the reference.
- Board files are generated: change `fpga/artix7/board/design.py`, then run
  `make_all.sh`, never edit the KiCad files or the XDC by hand.

## Evolution experiments (`src/matrix/experiments/evolution/`)

* CGP from scratch with the exact FA arithmetic (`src/matrix/experiments/evolution/cgp.c`, checked on unseen cases with `src/matrix/experiments/evolution/verify.py`).
  * 3-bit encoder: 7 FAs instead of 11, correct for every C1 value tried.
  * Band detector: 5 FAs instead of 15, and its edges are better than the hand design's. It needed a stricter test set: with the first set, the evolved designs reported in-band slightly outside the band, and one of them also near 32 kHz.
* Hybrid (`src/matrix/experiments/speech/evolve_classifier.py`): pruning against training accuracy alone took the test accuracy from 97.4 % to 81 %. Pruning that also keeps the margin, plus the offset from one constant source, gave 393 FAs (from 432) at 96.4 %.
* In-chip evolution: possible with a sandbox of free FAs, loaded with copy → shadow → commit, without changing any live value. It costs only pass latency. It is slow (about 0.1 s per candidate), so it suits online adaptation, and large searches belong on the PC model. The chip-pair alternative gives full isolation. Details are in `src/matrix/experiments/evolution/README.md`.
* Letter classifier, pure against guided (`src/matrix/experiments/evolution/letters/`), with a budget of 3 433 connections:
  * pure, from an empty netlist: 95.0–95.4 % on unseen accents, 441–445 FAs;
  * guided, from the trained templates: 96.9–97.1 %, ~436 FAs;
  * trained templates: 97.4 %, 432 FAs.
  * Without a budget, evolution inflates the counts: ~550 FAs and worse accuracy.

## Imaging experiments 1 and 2 (`src/matrix/experiments/imaging/`, 2026-12-11)
* **Setup:** an invented sensor streams pixels on 5 inputs (R, G, B 1–255 and X, Y as frequencies, unit 7 812.5 Hz, up to 2 MHz). An FA netlist counts black dots wider and taller than 20 px and outputs count × 7 812.5 Hz.
* **Size:** 21 654 FAs (2 chips), 422 levels.
* **Design:** two stored rows are processed combinationally over all 200 columns; every write is idempotent.
* **Results:** exact simulation gives the right count on 5 test images, including the 21 / 20 px boundary, with up to ±1 800 ppm measurement error. It fails beyond the ±1 960 ppm margin.
* **Speed:** ~80 µs per pass, ~8–18 s per 200 × 200 image.
* **Experiment 2 (version 2, 2026-12-14): one self-clocked input line.**
  * Protocol: pixels at f_clk + (g + 2) × 3 906.25 Hz in the 1–2 MHz band, with the line back at f_clk
    between pixels.
  * The chip learns f_clk as the lowest frequency seen, counts the returns to it as ticks (a master/slave
    shift ring gives the column, a ring of 3 the row phase), and keeps a per-pixel peak, so measurements
    across a frequency change do no harm.
  * Size: 21 280 FAs, 122 347 list entries (−32 %), ~58 µs per pass, ~6–11 s per image (estimate).
  * Results: all images right at ±500–1 500 ppm and for f_clk 0.75–0.99 MHz with no configuration; fails at
    ±2 000 ppm (clk margin). Worst-case greys 63/64: right to ±800 ppm, sensor drift to ±7 000 ppm.
  * Found: thresholds on measured values need 4 gain stages; with 2, an in-between measurement gave a partial
    tick and broke the ring. Details: `src/matrix/experiments/imaging/README.md`, `results_line.txt`.

## Experiment 3: 3×3 pattern bank and circle signature (`src/matrix/experiments/patterns/`, 2026-12-14)
* **Setup:** the one-line stream of imaging v2, with f_clk **fixed** (constant C5 over SPI). A shift chain of
  2W + 3 master/slave stages moved by the clk ticks holds two lines, so the 3×3 window needs no position.
* **Bank:** 22 patterns, each 1 FA, counted per frame:
  * 14 from the user's sketch (dot, lines, diagonals, full, corner-missing, L-corners);
  * 8 added: straight and 45° edges of filled shapes.
* **Signature and rule:** straight edges (H/V) balanced, 45° edges (/ \) balanced, and
  0.2 ≤ diagonal/straight ≤ 0.6 (circles 0.27–0.56).
* **Size:** 2 702 FAs (one chip; the shift chain is 90 %), 10 816 entries, ~5 µs per pass, ~0.7–2 s per
  image (estimate).
* **Results:**
  * Counts bit-identical to the numpy reference on 140 random shapes.
  * Circles ≥ 26 px found (filled and outline).
  * Squares, rectangles, triangles, hexagons and most ellipses are rejected.
  * Octagons pass about half the time: not separable in 3×3 windows.
* **Fixed against learned f_clk:**
  * fixed: noise ±3 500 ppm (learned ±1 500, because the learned minimum is biased by noise), worst-case
    grey ±1 500 (learned ±800);
  * but fixed only allows drift −7 000…+3 000 ppm and f_clk offsets of −4…+2 kHz (learned ±10 000 ppm, any
    f_clk).

## Shared imaging test set (`src/matrix/experiments/imaging_testset/`, 2026-12-15)
* **Set:** 21 RGB images run through experiments 1, 2 and 3 with the same error and seeds:
  * the 6 dot images (T1–T6, identical to before);
  * 13 single shapes;
  * 2 mixed images.
* **Answer key:** dot count for experiments 1 and 2, "all circles" for experiment 3, plus experiment 3's rule on
  the exact image.
* **Base condition (±500 ppm):**
  * experiments 1 and 2: 21/21 dot counts right;
  * experiment 3: 18/21; the misses (20 px and 16 px circles, an octagon) are rule limits, and the chip equals
    the rule on 21/21.
* **Noise sweep:**
  * experiment 1: right to ±2 000 ppm, at grey 63/64 too;
  * experiment 2: right to ±1 500, but at grey 63/64 only without noise (learned f_clk carries two errors);
  * experiment 3: circle answers right to ±3 000, and to ±1 500 at grey 63/64.
* **Rerun:** `python3 make_testset.py && python3 run_all.py` (~15 min).
* **Update 2026-12-15:**
  * **T7 added:** 7 dots off the grid (sub-pixel centres, 15–41 px). All three experiments are right on it
    (5 dots; circles).
  * **Experiment 3 with a 4 µs gate:** the same answers as 10 µs (19/22) and **1.62 s per image** instead of
    2.61 s; with a 2 µs gate (1.30 s) it loses T6. Experiments 1 and 2: 22/22, 15.0 s and 11.2 s per image.
  * Scan times come from a timing model (`scan_time.py`); the report has one row per image
    (`comparison.md`).

## Experiment 3b: parallel rows, detector clock, row-done line (`src/matrix/experiments/patterns/`, 2026-12-15)
* **Inputs:**
  * N data lines carry N image rows (pixels only, 0.99 MHz + (g + 2) × 3.9 kHz);
  * a detector clock CK (1.0 / 1.8 MHz): on its rising edge the chip latches a column and counts the windows;
  * a row-done line RD (same encoding): a pulse after each band clears the 2 stored columns.
  * The bands of rows step N − 2 rows.
* **No line buffer:** each line keeps 2 columns. The FA count no longer depends on the image width.
* **Edge-only latching:** latching happens only in the single pass where CK is first seen high, so data that
  changes as CK falls cannot be caught half-way.
* **Size:** 313 / 635 / 1 003 FAs for N = 3 / 10 / 18 (5 / 12 / 20 inputs); 30 levels.
* **Shared test set:**
  * at 4 µs: 19/22 for every N (as experiment 3);
  * all 22 counts bit-exact with its reference and equal to experiment 3's on every image, with the lines'
    measurements in random order and a pass after each;
  * at 1 µs: only T6 (greys 63 / 64) is lost.
* **Scan time (estimate, 2 passes per measurement round):**
  * 4 µs gate: 0.26 s for N = 10, 0.17 s for N = 18 (experiment 3: 1.62 s);
  * 1 µs gate, normal greys only: 0.20 s and 0.14 s.
* **Costs:** the sensor reads N rows in parallel and repeats 2 rows per band; N + 2 inputs.
* **Sensor readout (user, 2026-12-15):**
  * The sensor latches a block of N rows (N = the parallel inputs) and sends it column by column along the
    whole row; a block-ready pulse says a column is ready for read; it shifts down when the row is complete.
  * This is 3b's protocol: the block-ready pulse is CK (column-ready), and row complete is RD.
  * Without the 2-row overlap between blocks, N = 10 drops to 16/22 (shapes with an edge on a seam), so the
    overlap stays.
  * The exact alternative is a 2-row on-chip buffer (~2 400 FAs, estimate).
* **Decision (user, 2026-12-15): experiment 3b with 10 lines is the imaging winner for now.**
  * Basis: 635 FAs (one chip, fits the Artix-7 100T build), 12 inputs, 19/22 on the shared test set at 4 µs,
    ~0.26 s per 200 × 200 image (estimate), counts bit-exact; the sensor logic (block of 10 rows, column-ready
    pulse, row-done pulse, 2-row overlap) looks simple to build.
  * Lesson 1: the chip's FA count depends strongly on how the data arrives. A sensor whose readout matches the
    chip's way of working (parallel rows, a column-ready pulse) took the design from 21 654 FAs (experiment 1) to
    635, so there is a sweet spot to find between sensor and chip.
  * Lesson 2: the misses are the near-circles (circles of 16–20 px, an octagon), the cases a person would also
    look at twice. A possible next step: a second output "close call" when a test of the rule passes or fails by a
    small margin, so those images can get a closer look instead of a plain yes / no.
  * **Close call: kept as an available option (user, 2026-12-15), not built yet.**

## Evolution of 3b, 10 lines (`src/matrix/experiments/patterns/evo/`, 2026-12-15)
* **Criteria (user):** at least 19/22 on the shared test set; beneficial mutations: fewer FAs, shorter scan time.
* **Setup:**
  * The sensor interface is fixed (256 FAs). Patterns with don't-care pixels, counter grouping and an FA decision
    program evolve.
  * Guard against learning the 22 test images: training accuracy at least the hand design's on 420 / 1 500
    random shapes, and a final score on 420 fresh shapes.
  * Every design was rebuilt and run in the chip simulation: answers equal the prediction on 22/22 for all 8.
* **Results:**
  * Guided: 316–342 FAs (hand 635 built, 495 without unused patterns), scan ~0.19 s (0.26 s), 19–20/22.
  * With 420 training shapes, fresh-shape accuracy drops to 83–87 % (overfitting); with 1 500 it is 91.7–92.9 %
    (hand 91.9 %).
  * From scratch: 327–337 FAs with 420 shapes, but 83 % on fresh shapes; with 1 500 shapes the training criterion
    was not reached in 30 minutes.
* **Candidate:** `guided_1500b.json`: 334 FAs, 0.189 s, 20/22, 91.7 %. `guided_1500.json` (342 FAs, 19/22,
  92.9 %) is the safer choice on fresh shapes.
* **Still missed:** the near-circles (20 px and 16 px circles, the octagon), as by the hand design.

## Experiment 4: letter and digit reader (`src/matrix/experiments/letters/`, 2026-12-15)
* **Task:** 0–9 and A–Z, one character per 64 × 64 frame, anywhere, 14–44 px, on the 3b interface (10 rows).
  8 training fonts, 2 unseen fonts for the final score.
* **Output (user, 2026-12-15):** 8 channels × 5 bands in 1–2 MHz = 40 codes; character n on channel n ÷ 5 at
  1.1 + 0.2 (n mod 5) MHz, other channels 0 Hz; 4 codes spare (one could be "not sure").
* **Two steps (user's guidance):**
  * step 1: 3×3 patterns counted per frame;
  * step 2: the same patterns counted per third of the character's box (top / bottom, left / right), plus the
    box height and width.
  * Reader: 36 integer linear scores. All features divided by h × w would be scale-free; the division is
    common, so the chip never divides. Argmax → band output.
* **Zone source, both built:**
  * a: the chip finds the box in scan 1 and counts per zone in scan 2 (frame sent twice; 12 inputs);
  * b: the sensor sends 3 zone lines (15 inputs, 1 scan).
  * b saves the second scan, not FAs (decoding measured lines costs as much as exact comparisons).
* **Evolution:** patterns (with don't-care pixels), zone flags and weight range evolve; weights retrained per
  candidate and rounded to integers.
* **Results:**
  * step 1 alone: ~74 % (Q / Y, J / 1, 8 / 6 not separable from whole-frame counts);
  * step 2 with the 22 hand patterns: 94.0 % (unseen fonts 87.4 %), 2 459 FAs;
  * evolved from scratch, 5 patterns: 94.1 % at 1 224 FAs, or 96.8 % (86.8 %) at 1 240 FAs with a 97 % bar.
  * From scratch beat guided (11 patterns, 1 404 FAs, 93.0 %).
* **Scan time (4 µs gate, 64 × 64):** 114 ms (a) / 56 ms (b).
* **Chip simulation:** all counters, scores and the decoded character bit-exact against the model on every
  image tried (108 + 108 + 36 for the best design, 36 for each other one).
* **Open:**
  * unseen fonts are the limit (86–87 %): train on more fonts;
  * the look-alikes O / 0, I / 1 / L;
  * a "not sure" code from the score margin (close call).
* **Decision (user, 2026-12-15): keep experiment 4 as it is.** Reading characters anywhere and at any size in a
  frame is more versatile than the FA savings of a sensor that crops and scales the character to a fixed cell
  (estimated ~1 240 → ~850–900 FAs with dark/light pixels, not built).
