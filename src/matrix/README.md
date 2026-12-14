# Frequency matrix chip – VHDL RTL

VHDL-2008, vendor neutral, checked with GHDL 4.1. Implements the decided design
in `docs/matrix/architecture.md` plus the proposed value link (section
model). The PLL and the TDC are placeholders (proposals that need IP / analogue
design).

```
./run.sh                      # analyse, elaborate and run tb_fm_examples, tb_fm_link and tb_fm_features
./run.sh tb_fm_link           # one testbench
python3 tb/gen_random.py 60 7 # new random cases (tb/random_cases.txt)
./run.sh tb_fm_random         # random cross-check against the model (~15 min)
```
Other engine counts: `ghdl -r --std=08 --workdir=work_ghdl tb_fm_random -gB_ENG=13 --stop-time=5000ms`.

## Files

| File | Content |
|---|---|
| `rtl/fm_pkg.vhd` | types, constants, source address map, packet layout |
| `rtl/fm_ram.vhd` | simple dual-port RAM (one write port, one clocked read port): maps to FPGA block RAM / an SRAM macro |
| `rtl/fm_core.vhd` | config register file (2 banks, commit, copy), front ends + shared divider + gate classes + adaptive/global timeout, value store, sum engines, level scheduler (passes on change), outputs (NCO / raw pass-through / constants / SYNC), link core (export scan, forwarding, imports), dual-use pin muxing |
| `rtl/fm_spi.vhd` | SPI slave, single or quad data lines |
| `rtl/fm_link_tx.vhd`, `rtl/fm_link_rx.vhd` | value link serialiser / deserialiser (clock + 2 data lanes) |
| `rtl/fm_clock_unit.vhd` | placeholder for the PLL with bypass (passes the clock through) |
| `rtl/fm_tdc_stub.vhd` | placeholder for the TDC proposal (not instantiated) |
| `rtl/fm_chip.vhd` | top level: pins, reset synchroniser, clock unit, SPI, core |
| `tb/fm_tb_pkg.vhd` | SPI master procedures, Hz ↔ 48-bit step helpers |
| `tb/tb_fm_examples.vhd` | one chip: 8-bit example + inverse, 3 × 100 kHz, pass-through / constant / high-Z, band detector, copy command |
| `tb/tb_fm_link.vhd` | two chips in a ring over the value link, including a live update |
| `tb/tb_fm_features.vhd` | free-running passes and loops (integrator), SYNC pin and sync-now, IRQ, quad SPI, copy during link traffic with cable delay / skew (generics `CABLE_DELAY_PS`, `SKEW_PS`), reset during operation |
| `tb/tb_fm_random.vhd`, `tb/gen_random.py`, `tb/random_cases.txt` | random cross-check: random netlists, C values and input levels; every FA value compared bit for bit with a reference model; generic `B_ENG` |
| `tb/tb_fm_replay.vhd` | replay testbench for the host software: reads SPI frames, pin and stimulus commands from a script or a named pipe and answers each line (used by `fmtool check-rtl` and `fmsim --engine rtl`, see `src/tools/frequency_matrix/README.md`) |
| `syn/synth_small.ys` | open-source synthesis check (`yosys -m ghdl syn/synth_small.ys`; the `--PREFIX` path is for Ubuntu's GHDL package) |
| `experiments/` | speech, evolution and imaging experiments (code, data, results); each has its README |
| `../../fpga/ecp5/` | board project for a Lattice ECP5-45F (8 inputs, 4 outputs, 32 FAs, 20 MHz from a 25 MHz oscillator): top level, PLL, pin file to fill in, build script to a bitstream; see its README |
| `../../fpga/artix7/` | test board with an Artix-7 35T (FTG256, pin-compatible up to the 100T): 64 inputs / 16 outputs on IDC headers, USB (JTAG + SPI host), 20 MHz TCXO + MMCM, external reference on SMA. Top level, generated XDC, Vivado build script, and `board/`: KiCad schematic, placed (not yet routed) 6-layer PCB, BOM; see its README |

## Generics (fm_chip / fm_core)

| Generic | Chip value | Testbench | Meaning |
|---|---|---|---|
| `N_IN` / `N_OUT` | 64 / 16 | 64 / 16 | signal inputs / outputs |
| `M` | 20 000 | 64 / 16 | frequency adders (FAs) |
| `B` | 13 | 2 | sum engines |
| `N_IMP` | 1 024 | 16 | import slots (value link) |
| `N_EXP` | 256 | 8 | export table entries |
| `N_ROUTE` | 16 384 | 64 | routing table entries = global value ids |
| `N_LEV` | 1 024 | 16 / 8 | max dependency levels |
| `N_TX` / `N_RX` | 5 / 8 | 5 / 8 | link ports (dual-use output / input pins) |
| `TS_W` | 32 | 32 | timestamp width (33 for 400 MHz) |
| `FULL_SCALE_DIV` | 100 | 100 | K = 2^48 / div (200 for a 400 MHz core) |
| `DIV_STEPS` | 4 | 4 | divider quotient bits per clock |

The full-size `fm_chip` (defaults) elaborates in GHDL.

## Source address map

| Address | Source |
|---|---|
| 0 / 1 | constant low / constant high (frequency 0; level 0 / 1) |
| 2–9 | C1–C8 constant-frequency sources |
| 16 … 16+N_IN−1 | external inputs |
| IMP_BASE = 16+N_IN … | import slots (value link) |
| FA_BASE = IMP_BASE+N_IMP … | FA results |

Values are 48-bit NCO steps: f = step × f_core / 2^48. Level of a source (used by
ADD/SUB): inputs = synchronised pin level, constants = 0 / 1, all other sources
= 1 when the value is non-zero.

## Register map (SPI word addresses, 32-bit words)

| Address | Register | Banked |
|---|---|---|
| 0x000000 | ID = 0x464D0001 (read only) | – |
| 0x000002 | STATUS: 0 active bank, 1 loop error, 2 pass busy, 3 copy busy, 4 link error, 5 commit pending (write 1 to bits 1 / 4 to clear) | – |
| 0x000003 | chip number (10 bits, value link) | yes |
| 0x000004 | global timeout in clocks (0 = off) | yes |
| 0x000005 | k shift for the adaptive timeout (1/2/3 → k = 2/4/8) | yes |
| 0x000006 | MODE: 0 free-running passes, 1 allow loops, 12..8 TX port enable, 23..16 RX port enable | yes |
| 0x000007 | IRQ mask (bit 1 loop error, bit 4 link error) | – |
| 0x000008–0B | gate time of classes 0–3 in clocks | yes |
| 0x000010–1F | C1–C8: low 32 bits, high 16 bits | yes |
| 0x000100 + i | input i: bits 1..0 gate class, bit 4 "level used" (level changes start a pass) | yes |
| 0x000200 + o | output o: bits 15..0 source, bit 16 output enable, bit 17 follow SYNC | yes |
| 0x001000 | number of levels | yes |
| 0x001001 + L | end index (exclusive) of level L in the schedule | yes |
| 0x002000 + i | schedule: FA id at position i (FAs ordered by level) | yes |
| 0x200000 + e | export entry e: bits 15..0 local source, bits 31..16 global value id | yes |
| 0x210000 + e | export entry e: bits 4..0 TX port mask, bit 8 valid | yes |
| 0x300000 + g | route for global id g: bits 4..0 TX forward mask, bit 8 import, bits 31..16 import slot | yes |
| 0x400000 + fa·64 + k | FA list: k = 0 header (bits 5..0 length, bits 31..16 ADD/SUB source), k = 1..63 source addresses | yes |
| 0x800000 + s / 0x900000 + s | live value of source s: low 32 / high 16 bits (read only) | – |

Banked registers are written to the shadow bank and read back from it.
SPI commands: 0x02 write (burst), 0x03 read (8 dummy bits, burst), 0x10 commit,
0x11 copy active → shadow, 0x20 SYNC now, 0x30 clear status, 0x40 / 0x41 quad on / off.
A rising edge on UPDATE also commits. Commits take effect between passes.

## Rules the host software follows

- **FA numbering in calculation order:** an FA may only use FAs with a lower id
  (loop check in the engines; MODE bit 1 allows loops, which then read the
  previous value). The schedule lists FAs grouped by dependency level.
- **Value link:** global value ids are system-wide (one id per exported value),
  so the routing table is indexed directly. Packet: 10-bit source chip, 16-bit
  global id, 48-bit value, 6 control bits (80 bits). A chip drops packets that
  return with its own chip number.
- **Dual-use pins:** TX port t uses outputs N_OUT−3−3t … N_OUT−1−3t (clock, data 0,
  data 1), RX port r uses inputs N_IN−3−3r … N_IN−1−3r. Enabled RX pins read as 0
  for the front ends; a configuration should not use those inputs or outputs.

## Memory structure (block-RAM version, 2026-12-10)

All large memories are `fm_ram` instances (one write port, one clocked read port):

| Memory | Size (both banks) | Copies | Users |
|---|---|---|---|
| list headers (length 6 bit + ADD/SUB source 16 bit) | 2·M × 22 | B + 1 | engine e reads copy e; the extra copy serves SPI readback and the copy command |
| list entries (source address) | 2·M·64 × 16 | B + 1 | as above |
| value RAM (imports, then FA results) | (N_IMP + M) × 48 | B + 1 | engines; the extra copy serves SPI readback, the export scan and the output NCOs (refreshed in turn) |
| schedule, level ends, routing table, export tables | 2·M × 16, 2·N_LEV × 16, 2·N_ROUTE × 32, 2·2·N_EXP × 32 | 1 | scheduler, link (the copy command takes the read port while it runs) |
| export "last value" | N_EXP × 48 | 1 | link |

- Writes go to all copies. A single writer puts engine results and link imports into the value RAM, one per clock.
- Engines are pipelined: an entry address at clock t, the source address at t+2, the value at t+4; one entry per clock after start-up.
- The scheduler reads the schedule ahead into a 4-entry queue and hands one FA per clock to a free engine.
- C1–C8, input / output / gate settings, mode and the 64 measured input values stay in registers.
- Unused header / entry bits read back as 0 (headers keep bits 5..0 and 31..16, entries bits 15..0).
- The value RAM is cleared after reset (N_IMP + M clocks); passes start after that.
- The copy command waits for the running pass; passes wait while it runs. The link keeps working during a copy: the routing / export table read port alternates between copy and link every clock (a copy takes 2 clocks per entry).
- Reset clears the small configuration in both banks (outputs constant low and high-Z, no levels, mode 0, C1–C8 = 0) and the value RAM; list and table RAM contents remain but are unused until configured.
- Imports set the "changed" flag whenever an import is written (export only sends changed values).
- **Copies cost memory:** the list RAM exists B + 1 times. For silicon (and for larger FPGA prototypes) each engine should own a slice of the lists (banked list RAM, no copies); the scheduler then hands each FA to its owner engine. Not done yet.

## Simplifications compared with the silicon design

| RTL | Silicon design |
|---|---|
| list RAM copied per engine (B + 1 copies) | banked list RAM, one slice per engine |
| SPI oversampled in the core clock (SCLK ≤ f_core / 16) | SPI clocked by SCLK, so configuration works with the core clock stopped |
| link oversampled, 1 bit per lane every 4 clocks, 12-clock gap between packets (~1.2 M packets/s per port at 200 MHz) | source-synchronous capture with an async FIFO, 200 Mb/s per lane (~3–6 M packets/s) |
| one shared divider, 4 quotient bits per clock | enough dividers / radix for 64 inputs at short gates |
| PLL and TDC are placeholders | licensed / designed analogue blocks |
| boot from SPI flash, JTAG, CRC check and lock bit not implemented | listed as options in the design note |
| output readback and pad switching checks not modelled | pad ring design |

## Testbench results (GHDL 4.1, 2026-12-10)

All results below hold for the block-RAM version; the earlier combinational-read version passed the same directed tests and the random cross-check with 1, 2 and 3 engines.

| Test | Result |
|---|---|
| ID register over SPI | ok |
| Example 3 (8-bit + inverse, 28 FAs, 5 levels, 2 engines) for v = 0, 1, 85, 170, 255, 37 | all values bit-exact |
| 3 × 100 kHz (3 entries of one input) | 3 × floor(2^48 / 2000) exactly; 30 output edges in 100 µs |
| raw pass-through, constant high, unused output high-Z | ok |
| band detector 43.5–44.5 kHz (15 FAs, 8 levels) with 44 / 46 / 43 kHz | K / 0 / 0 |
| copy active → shadow | ok |
| two chips in a ring: export, forward, import, drop own packet, live update after commit | 2 × 12 345 Hz then 2 × 20 000 Hz exactly, no link errors |
| random cross-check, 60 cases each (seeds 7 and 11), every case committed to the other bank | all 3 840 FA values bit-identical with the reference model and the loop flag correct, with 1, 2, 5 and 13 engines (final code re-run with 13 engines on seed 11) |

## Synthesis check (GHDL 4.1 + Yosys 0.33, `synth_xilinx -family xc7`, 2026-12-10)

Configuration of the testbench: 64 inputs, 16 outputs, M = 64, 2 engines, N_IMP = 16.

| Block | Result |
|---|---|
| block RAM inference | list entries → 4 RAMB36, headers / routing → RAMB18, small tables and the value RAM → distributed RAM |
| core logic | ~57 500 LUTs, ~22 500 flip-flops, 4 DSP48 (timeout multiplier) |
| link (5 TX + 8 RX) | ~5 500 LUTs |
| timing | not checked (needs Vivado, or nextpnr for Xilinx) |

- The logic is dominated by the 64 input front ends: each keeps 32-bit timestamps, counts and results (~250 flip-flops) and its own edge / gate / timeout logic, and the 64 measured values are read through wide multiplexers. Halving the inputs to 32 removes about a third of the logic.
- At this size an Artix-7 100T (63 400 LUTs) is full; an Artix-7 200T / Kintex-7 or a reduced input count (e.g. 16–32) is needed for a prototype. Next step for the front ends: keep their state in a RAM and process the inputs in turn (as the timeout scanner already does).
- Block RAM sets how many FAs fit: see `python3 fpga/syn/fpga_capacity.py` (e.g. ~540 FAs with 2 engines in an Artix-7 100T, ~1 600 with banked lists).
- Two code patterns made open-source synthesis fail and were changed: register arrays written with a variable index (now written in loops with a constant index) and a rotating priority search over 64 inputs in the divider (now one input per clock).

## Feature testbench (`tb_fm_features`, 2026-12-10)

| Test | Result |
|---|---|
| T1 integrator FA0 = FA0 + C1 with loops allowed: one pass per commit (exactly + C1 per commit); free-running: + C1 every pass, stops at K; loops not allowed: the entry reads 0 and the loop flag is set | ok |
| T2 SYNC: two outputs from the same FA started at different times differ in ~800 of 4 000 clocks; after a SYNC pulse (pin) or sync-now (SPI) they are identical; an output without "follow SYNC" keeps its phase | ok |
| T3 IRQ on the loop error, cleared with the status | ok |
| T4 quad SPI: writes, commit, value read, list readback, back to one line | ok |
| T5 copy on chip B while chip A sends a new value every pass | ok after a fix (before: the link paused during the copy and packets were lost) |
| T6 reset during operation: outputs high-Z, values 0, no passes, status 0 | ok after a fix (before: outputs kept driving after reset) |
| link timing margin (RTL link, 1 bit per 4 clocks = 20 ns): data skew relative to the link clock | works from −9 ns to +12 ns; at −10 ns packets are lost **without** an error flag, at +14 ns the error flag is set |

- The link has no error check on packet contents: a corrupted packet can be routed or imported silently. Proposal: a CRC in the 6 control bits of the 80-bit packet.
- The skew window scales with the bit time: at the specified 200 Mb/s per lane (5 ns) the silicon link needs proper source-synchronous capture (the simplification listed above).

## Prototype configuration for a small FPGA (2026-12-10)

Generics: `N_IN = 8, N_OUT = 4, M = 32, B = 2, N_IMP = 4, N_EXP = 4, N_ROUTE = 16, N_LEV = 16, N_TX = 1, N_RX = 1, DIV_STEPS = 1`
(8 inputs, 4 outputs, 32 FAs, one link port each way for a chip pair).

| Check | Result |
|---|---|
| random cross-check at this size (`gen_random.py 40 5 8 4 32`, `tb_fm_random -gG_N_IN=8 -gG_N_OUT=4 -gG_M=32 -gG_N_IMP=4 -gG_N_TX=1 -gG_N_RX=1`) | 40 cases, 1 280 FA values bit-identical |
| `tb_fm_examples -gG_DIV_STEPS=1` (divider one bit per clock) | all pass |
| Lattice ECP5 LFE5U-45F, Yosys + nextpnr (open-source, placed and routed) | 29 300 of 43 800 LUT4 (67 %), 7 000 flip-flops, 12 of 108 block RAMs, 4 of 72 multipliers; **27 MHz** |
| Xilinx Artix-7 35T, Yosys estimate | ~14 000 of 20 800 LUTs, ~7 000 flip-flops, 6 of 50 RAMB36, 4 DSP; timing needs Vivado |
| Lattice ECP5-25F (24 000 LUT4), iCE40 (≤ 7 700 LUTs) | too small with this code |

- **Timing:** the critical path is in the front ends (the divider finishing, the measured value and the timeout state in one long chain within one clock). Until the front end is pipelined, the clock must be low: K = f_core / `FULL_SCALE_DIV`, so 24 MHz with `FULL_SCALE_DIV = 12` keeps the 2 MHz full scale (input timing 42 ns: ~80 ppm at a 0.5 ms gate; NCO output edges move in 42 ns steps).
- **Where the logic goes (ECP5, LUT4):** front ends ~800 per input, copy command ~5 000, SPI readback ~2 400, each engine ~1 200, link port pair ~2 000. The copy logic and the front ends are the places to save.
