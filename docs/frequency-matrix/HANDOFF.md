# Frequency matrix chip – session handoff

Read this first to continue the design discussion in a new session. Then read
[architecture.md](architecture.md) (the full design note) and run
`python cost_power_model.py` for the numbers. Last updated: 2026-12-09.

## What this is
A **separate chip** from the single frequency adder (FA) modelled in
`frequency_adder/`. Goal: many FAs on one die, any FA input connectable to any
source, configured over a serial bus. The FA behaviour itself (measure per
input, add as numbers, clamp, regenerate with a 32-bit NCO, K = f_clk / 100)
is unchanged and is defined by the existing model and `docs/design-notes.md`.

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
| Process | 65 nm low-power variant preferred (180 nm SRAM is ~7× larger). |
| Die / redundancy | **One die design** (decided 2026-12-10, for now). A double-core die (~9.1 mm) does not fit the LQFP128, costs about the same per unit as two chips and needs a second mask set. Redundancy is layered: parity + lockstep engines on chip (proposal), two copies of a function in one chip (possible today), and a chip pair for whole-chip faults and safe adaptation. Single chip, pair or three chips is the system designer's choice (same silicon, only wiring and configuration differ). See architecture.md, *Redundancy and fault detection*. |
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
VHDL-2008 RTL in `hdl/frequency-matrix/` (2026-12-10): fm_chip top, fm_core (config banks, front ends, engines, scheduler, outputs, link core), fm_spi, fm_link_tx/rx, PLL and TDC placeholders. `./run.sh` (GHDL) runs two testbenches: 8-bit example + inverse, 3 × 100 kHz, pass-through/constant/high-Z, band detector, copy, and a two-chip link ring with live update; all pass bit-exact. README lists the register map and the simplifications compared with silicon (array memories, no pipelining, oversampled SPI and link).

**Block-RAM version and checks (2026-12-10, later the same day).**
* **Memories:** all large memories are now `fm_ram` instances (simple dual-port, clocked read): list headers / entries and the value RAM with one copy per engine plus one auxiliary copy; schedule, level ends, routing and export tables. The register map is unchanged.
* **Engines:** pipelined, one entry per clock. The scheduler reads ahead; a single writer puts results and imports into the value RAM.
* **Random cross-check:** `tb_fm_random` with `tb/gen_random.py`. Random netlists, C values and input levels, every FA value compared with a reference model. 2 × 60 cases with 1, 2, 5 and 13 engines, all bit-identical. The old version also passed with 1 and 3 engines.
* **Synthesis (GHDL + Yosys, xc7), test size (M = 64, 2 engines):**
  * Block RAM is inferred.
  * Logic is ~63 000 LUTs and ~23 000 flip-flops, dominated by the 64 input front ends.
  * Timing is not checked; that needs Vivado.
* **FPGA prototype:** needs an Artix-7 200T / Kintex-7 class part, or fewer inputs. `syn/fpga_capacity.py` gives FAs per device: ~540 with 2 engines in an Artix-7 100T, about 3× more with banked lists.
* **Feature testbench `tb_fm_features`:** passes.
  * Covered: free-running and loops (integrator), SYNC pin and sync-now, IRQ, quad SPI, copy during link traffic with cable delay and skew, reset during operation.
  * Two bugs found and fixed: the link paused during a copy and lost packets; outputs kept driving after a reset.
  * Link skew window in the RTL (20 ns bits): −9 to +12 ns.
  * The link has no packet error check; proposal: a CRC in the 6 control bits.
* **Next RTL steps:**
  * banked list RAM (no copies; also the silicon plan);
  * front-end state in a RAM, processed in turn;
  * a Vivado run for timing on the chosen FPGA.

## Open questions (pick up here)
- Pad switching noise when up to 5 TX link ports (15 output pins) run at 200 Mb/s: check in pad-ring design; fallbacks: ≤ 3 fast TX ports, 100 Mb/s per lane, or 1–2 signal pins to supply. With all proposals: LQFP128 kept, die ~6.6–6.7 mm, ≤ ~180 mW per chip, no heat sink.
- Proposal recorded 2026-12-10: chip-to-chip value link, section model: one-way ports (TX on output pins, RX on input pins; 5 TX / 8 RX per chip), roles input / compute / output / ring by configuration, 80-bit packets (10-bit chip number), 4 000–16 000 routing entries, scaling 1 chip → 7-chip section (140 000 FAs, ~3 µs) → 64-chip board → ~1 024 chips (~20 M FAs, ~32 µs). Exact values, dual-use pins preferred, board-level LVDS for long paths. See architecture.md, block-diagram-link.svg, section-diagram.svg.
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

## Suggested next steps
- Extend the Python model with the value-routing chip (value RAM, list RAM,
  sum engines, output NCOs) reusing `frequency_adder/` for the front end, and
  check it bit for bit against chained single-FA models. Add the adaptive
  timeout and the 32-bit timestamp / 48-bit values to the front end.
- LQFP128 pinout for this chip, in the style of `docs/lqfp80-pinout.md`.
- Register map for the Quad SPI interface.

## Working style used so far
- Estimates are hand estimates from typical process values, stated as such.
- Numbers are worked out with a short script where possible
  (`cost_power_model.py`), not guessed.
- Decisions are recorded here and in architecture.md as they are made.
- A copy of the design note also lives in the claude.ai project
  "Frequency Adder" (`claude/frequency-matrix-architecture.md`); the repo
  version is the more complete one.

## Evolution experiments (`evolution/`)

* CGP from scratch with the exact FA arithmetic (`evolution/cgp.c`, checked on unseen cases with `evolution/verify.py`).
  * 3-bit encoder: 7 FAs instead of 11, correct for every C1 value tried.
  * Band detector: 5 FAs instead of 15, and its edges are better than the hand design's. It needed a stricter test set: with the first set, the evolved designs reported in-band slightly outside the band, and one of them also near 32 kHz.
* Hybrid (`speech/evolve_classifier.py`): pruning against training accuracy alone took the test accuracy from 97.4 % to 81 %. Pruning that also keeps the margin, plus the offset from one constant source, gave 393 FAs (from 432) at 96.4 %.
* In-chip evolution: possible with a sandbox of free FAs, loaded with copy → shadow → commit, without changing any live value. It costs only pass latency. It is slow (about 0.1 s per candidate), so it suits online adaptation, and large searches belong on the PC model. The chip-pair alternative gives full isolation. Details are in `evolution/README.md`.
