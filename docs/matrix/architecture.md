# Frequency matrix chip – architecture note

Status: working assumptions and hand estimates (typical process values, not foundry data). A separate chip from the single frequency adder (FA) modelled in this repo. Date: 2026-12-09.

Files in this folder (index with reading order: `README.md`):
- `HANDOFF.md` – summary for continuing in a new session
- `blocks.md` – each block explained, with the RAM and the value link in detail
- `prior-art-and-licensing.md` – related chips and licences (2026-12-13)
- `capabilities.md` – what one chip can do (summary of the 2026-12-09 investigation)
- `examples.md`, `example_3bit.py`, `example_8bit.py`, `example_band_mul.py` – worked configurations, computed with the engines' arithmetic
- `block-diagram-link.svg` – block diagram with the value link (section-model ports, decided 2026-12-15) and the proposed PLL
- `section-diagram.svg` – multi-chip section (input chip, compute mesh, output chip)
- `one-input-system.svg` – one input feeding a linked system (up to 1 024 chips, ~20 M adders) and its limits: values crossing chips, imports per chip, hops
- `../../src/matrix/` – VHDL-2008 RTL of this design (decided blocks + value link; PLL/TDC placeholders) with GHDL testbenches; see its README for the register map and the simplifications compared with silicon
- `src/matrix/experiments/speech/` – audio and spoken-letter investigation (FFT signatures, recognition simulation, zero crossings, evolved classifier)
- `src/matrix/experiments/evolution/` – evolutionary design experiments (CGP in C with the exact FA arithmetic, verification sweeps, in-chip evolution and chip pair)
- `src/matrix/experiments/imaging/` – imaging experiment: an invented pixel-streaming sensor (R, G, B, X, Y as frequencies) and an FA netlist (21 654 FAs) that counts black dots larger than 20 × 20 px, simulated with exact FA arithmetic
- `architecture.md` – this note
- `cost_power_model.py` – die cost and power model vs number of FAs (`python cost_power_model.py --plot`)
- `cost_power.csv`, `cost_power.png` – model output

## Goal
A programmable, high-density matrix that connects the inputs and outputs of many frequency adders (FAs) on one die, with **64 input pins (x = 64) and 16 output pins (y = 16)** in an LQFP128. **Target: M = 20 000 FAs with 13 sum engines at 200 MHz (0.5 ms update), ~6.6 mm die, ~$2.18 silicon, ~94 mW** (see *Sizing*).
- Every signal is a separate square wave; the information is in its edges (its frequency).
- **Frequency range: 0 Hz to 2 MHz.** 0 Hz is an input held constant high or constant low. Full scale K = f_FA / 100 = 2 MHz at 200 MHz, as the single FA; sums clamp at K. The slowest non-zero input is set by the global timeout (settable, up to ~20 s, i.e. down to ~0.05 Hz). See *Input measurement*.
- Every FA input (A0–A62) and ADD/SUB can be connected to any source: an external input, any FA output, constant low, constant high, or a constant-frequency source C1–C8. Every output pin can take any source.
- Fan-out: one source can feed any number of destinations.
- Configuration is loaded from outside over a serial bus. It is fixed while running and updated while no data flows; live updates may come later.

## Design principle: simplicity and traceability
The main use is to take a set of wanted input signals and get a wanted signal on each output pin. The chip must therefore behave exactly like a board of single FA chips wired together:
- **Pure connections only.** Each destination selects one source. No weight field and no sign bit: they would give several ways to reach the same result and make a configuration harder to trace back.
- **Each FA is unchanged:** `min(Σ inputs, K)` in ADD, `max(0, K − Σ inputs)` in SUB. Differences are built from SUB mode (A − B = SUB(B, SUB(A))); multiples by repeated connections (3 × A = A on three inputs).
- **A configuration is a netlist.** A host tool can draw it as a schematic, trace any output back to its inputs, and simulate it with the existing single-FA Python model.
- The only difference from wired chips: FAs inside the chip pass exact values (no NCO jitter or extra gate time per stage), so results are slightly more precise, never different in behaviour.
- No extra computational blocks unless a requirement forces them.
- **Constant-frequency sources C1–C8 (decided).** Plain connections cannot divide, so from nothing only 0 Hz and K = 2 MHz can be made. Eight extra source addresses each hold a 48-bit frequency written over SPI (e.g. C1 = 1.000000 Hz). They are constants like constant low/high, not computation, so configurations stay plain netlists. Resolution 0.7 µHz; absolute accuracy that of the 200 MHz clock. An external reference on an input pin (e.g. GPS 1PPS) remains possible when better accuracy is needed. See [examples.md](examples.md).

## Options considered

| Option | Verdict |
|---|---|
| S-T-S / TDM time switch (640 to 25 000 × 64 kb/s channels) | Rejected. Routing an edge signal needs 1 bit per clock (200 Mb/s per route), so 25 000 TDM channels at 200 MHz carry only about 8 edge routes. |
| Unclocked space crossbar for edges (one multiplexer per destination) | Works and gives full any-to-any connection with fan-out, but grows with M². M = 380 in 65 nm: 446 × 24 384 crossbar (10.9 M crosspoints), die ~38 mm², 0.3–0.9 W. Not practical in 180 nm (~325 mm²). |
| **Value routing (recommended)** | Measure each source once and route measured frequency values with a time-switch-style list memory. See below. |

## Block diagram

```
 64 input pins ─> Front end ×64 ─────> Value RAM ──────────> Output ×16 ───────> 16 output pins
                  (sync, edge,         (64 + M values,        (NCO or raw)
                   measure; 200 MHz)    const 0 / 1)
                                         │        ▲
                                    read │        │ write back FA results
                                         ▼        │
                  List RAM ×B ─────> Sum engines ×B
                  (M lists, 64        (add, ADD/SUB clamp; 200 MHz)    
                   entries each)
                        ▲
 Quad SPI ──────> Config logic ──────> lists, output sources, C1–C8, timers, SYNC enables
 UPDATE pin       (shadow banks, commit, readback, CRC, lock)

 SYNC pin ──────────> phase reset of output NCOs with "follow SYNC" set
 CLK pair 200 MHz ────> one clock domain for front ends, NCOs, SRAM and engines
```

Clock domains: one 200 MHz domain for everything except the configuration logic, which runs on SCLK.

**The matrix** is the list RAM, the value RAM and the read side of the sum engines. The matrix and the FAs are merged: each FA is one list in the list RAM, one slot in the value RAM, and a share of an engine's time. Only the input measurement (front ends) and the NCOs remain as separate blocks, at the pins.

## Recommended architecture: value routing
1. **Front end, once per external input:** synchroniser, edge detect, start and n registers, and a shared divider, as in today's FA, with a 32-bit timestamp and an adaptive timeout (see *Input measurement*). The result is a 48-bit frequency value (NCO step units).
2. **Value RAM:** one 48-bit value plus the current logic level for every source: 64 external inputs, M FA results, constant low, constant high, and the 8 constant-frequency sources C1–C8 (values from SPI registers).
3. **List RAM (the "switch"):** for each FA, up to 63 source addresses plus one ADD/SUB source address. No weight or sign bit (see design principle). One source-select register per output pin.
4. **Sum engines:** each reads its lists in order (one entry per clock), adds the values, applies the ADD/SUB clamp (`min(Σf, K)` / `max(0, K − Σf)`), and writes the result back to the value RAM as a new source. Each list stores its length (6 bits), so unconnected inputs are skipped, and passes are scheduled by dependency level (see *Pass scheduling*).
5. **One 48-bit NCO per output pin (16).** Each regenerates a square wave at its selected source's frequency, with independent phase, up to full scale K = 2 MHz. An FA that feeds another FA passes its value directly, with no NCO and no re-measurement.
6. **Raw pass-through (decided).** Each output pin has one source-select register, and the source type decides the path, so no extra mode bit is needed:
   - an external input → the pin carries a raw copy of that input's edges (a 66:1 multiplexer per output: 64 inputs + constant low/high), with no regeneration and only gate delay of a few ns;
   - an FA → the pin carries the 48-bit NCO output (≤ 2 MHz, independent phase);
   - constant low / high → the pin is held low / high.
7. **SYNC (decided).** One dedicated SYNC input pin. A rising edge resets the phase of every output NCO whose "follow SYNC" bit is set, so selected outputs (also across chips) start in phase; an SPI "sync now" command does the same. SYNC cannot go through the matrix (it carries numbers, not edge timing), and internal FAs have no NCOs, so there is no per-FA SYNC. Outputs in pass-through follow their input's phase and ignore SYNC.

Example: FA_1 to output pin 1 and to FA_2 input 3 = two configuration entries (output pin 1 source = FA_1; FA_2 list entry 3 = FA_1), then a commit. Pin 1 carries a square wave regenerated at FA_1's frequency; FA_2 uses FA_1's exact value.

Properties:
- Any-to-any connection with free fan-out.
- A shared source is measured once, so all FAs that use it see the same value.
- Cascades pass exact values, adding no NCO jitter and no extra gate time at each stage.
- The host orders the lists so that one pass is enough. A loop uses the previous pass's value, so it acts as an integrator.

## Pass scheduling (decided)
- **List length per FA (6 bits).** Engines read only the connected entries, so a pass takes as long as the configuration actually used, not 64 × M entries.
- **Dependency levels.** The host gives each FA a level = the longest path from a source (external input, constant, C1–C8) to that FA, and stores the lists grouped by level. All B engines share the lists of one level, then wait at a barrier (pipeline drain, ~5 clocks) before the next level starts. Every FA therefore sees this pass's results of the FAs it reads, even when they ran on another engine, and one pass computes any loop-free configuration.
- **Pass time** ≈ Σ over levels of (connected entries + ADD/SUB reads in the level / B, rounded up, but at least the longest single list) + ~5 clocks per level.
- **Passes run only when something changed (decided).** A pass starts when a front end delivers a new measured value that differs from the stored one, an input level changes, or a commit / SPI write changes the configuration or C1–C8. Changes that arrive during a pass trigger one more pass afterwards (coalesced). Otherwise the engines are clock-gated and the SRAM is not read. A configuration bit selects free-running passes instead, for configurations that rely on loops (integrators, delay chains).
- Capacity is unchanged: 20 000 FAs, 13 engines. The worst case (inputs changing continuously, full configuration) is the same as before: ~0.5 ms per pass, ~94 mW. A full configuration (20 000 FAs × 64 entries) still takes ~0.5 ms per pass; small or shallow configurations are much faster.
- Example 3 (8-bit input, 28 FAs, 5 levels, 50 entries + 28 ADD/SUB reads): ~45 clocks ≈ 0.2 µs per pass when it is the whole configuration, so a pin change reaches output 1/2 in < 1 µs (was ≤ 1 ms with fixed 64 × M passes).
- Power effect (Example 4, speech, 432 FAs, ~12 300 entries per pass): back-to-back passes ~45–70 mW, change-triggered passes ~10–30 mW (then mostly SRAM leakage of the 45 Mbit and the CLK receiver). With active frequency inputs, measured values change at most about every 0.5 ms per input, so passes stay far below back-to-back. The cost model keeps the worst case (passes always full). Cost: a value comparator per front end and a dirty flag, a few hundred gates.

## Protection
- **No shorts inside the matrix.** Each destination selects one source (multiplexer or memory address), so a net never has two drivers. An invalid source address reads as constant low and is flagged at commit.
- **Constant low and high are values, not supply nets.** In the core they are two reserved addresses; in the pass-through multiplexer and NCOs they come from tie-low and tie-high cells. Selecting them never joins anything to ground or the supply.
- **Fixed pin directions:** the 64 signal inputs are input only and the 16 outputs are output only, so no configuration can drive against an external signal. UPDATE is input only. The SPI data lines are high-Z while CS_N is high.
- **Output pins:** current-limited pads (e.g. 4–8 mA); a high-Z setting per pin separate from constant low, which is also the reset state; readback of each pin's level, with a status flag (and optional switch-off) if it disagrees with the driven level.
- **Simultaneous switching:** one I/O supply pair per ~6 outputs, interleaved with the output pins.
- **Loops:** the host numbers the FAs in calculation order. The engine checks that FA k only uses external inputs, constants and FAs numbered below k (one comparator). A violation sets a flag, and the entry reads as 0 or the commit is rejected; an "allow loops" bit permits intentional feedback.
- Standard ESD protection on all pins.

## Redundancy and fault detection (2026-12-10)

**Decided (for now): one die design.** A die with two 20 000-FA cores would be ~9.1 × 9.1 mm (82 mm²). That exceeds the ~7 mm limit of the LQFP128, so it would need an LQFP176/208 or a BGA. Its unit cost would be about the same as two chips (~$5.2–5.9 against ~$5.4–6.4 with package and test). It would also need a second mask set, and its two cores would share the clock, the supply and the input front ends. Redundancy is therefore built in layers on the one design:

1. **Inside the chip: parity and lockstep engines (proposal).** These detect and repair memory and arithmetic faults automatically.
2. **Two copies of a function in one chip (possible today, no hardware change).** The function is configured twice in the FAs and the results are compared with A−B. This costs half the capacity. It catches engine and RAM faults, but not faults in shared front ends, clock or supply. **This layer is for fault detection only, not for evolution:** the check needs both copies to stay the same, so neither copy can be changed. Adaptation needs a candidate that is allowed to differ (the sandbox, or chip B of a pair).
3. **Chip pair (method for redundancy and adaptation).** Two identical chips measure the same signals; see *Chip pair* below.

**Single, pair or three chips is the system designer's choice (decided 2026-12-10).** All three use the same silicon and differ only in board wiring and configuration, so the chip itself fixes nothing:

| Setup | Fault check | Adaptation |
|---|---|---|
| Single chip | parity + lockstep (if adopted); optionally two copies of a function (dual function) | sandbox (no isolation); **none with a dual function**: both copies must stay identical, so neither can evolve |
| Pair | either a fault check (same configuration) at any one time … | … or isolated adaptation (B differs) |
| Three chips | continuous (A and A′ identical) | isolated, at the same time (B) |

### Proposal: parity on the RAMs
- **Why:** soft errors (particle-induced bit flips) and stuck cells. Typical 65 nm SRAM figures are a few hundred to ~1 000 FIT per Mbit at sea level. For 45 Mbit that is roughly one flipped bit every 2–10 years per chip, and about one every few days in a 1 000-chip system.
- **List RAM:** +1 parity bit per 16-bit entry. **Repair from the shadow bank:** after each commit the host (or an auto-copy bit) copies active → shadow, so both banks hold the same configuration. A parity error in the active bank then reads the entry from the shadow bank and rewrites it. This works like error correction for one extra bit, where SEC-DED on 16-bit words would need 6 bits (+37 %). The repair is not available while the shadow bank holds a different, pending configuration. In that window, the error is flagged and the entry reads as 0.
- **Value RAM:** +1 parity bit per 48-bit value. A value is a result, so a parity error marks the FA dirty and forces a pass, and the value is correct again within one pass (≤ 0.5 ms).
- **Scrubber:** with passes only on change, some lists are rarely read. A background scanner reads both banks in idle cycles and repairs errors before they are needed.
- **Reporting:** a STATUS error flag, an error counter, and the address of the last error, readable over SPI.

### Proposal: lockstep sum engines
- Each of the 13 engines gets a second datapath (adder, clamp, control). It receives the same data every clock, and a comparator checks both results before the write. On a mismatch the result is not written, the error flag is set and the FA is computed again.
- This catches stuck gates and timing failures at temperature or voltage corners. It matters most with the 400 MHz PLL proposal.
- Cheaper variant: a 14th spare engine that repeats the work of one engine at a time, taking them in turn. It checks all engines, but detection is slower.

### Cost (parity + full lockstep)
| | Area | Die | Worst-case power |
|---|---|---|---|
| Today | 43.0 mm² | 6.56 mm, $2.18 | 94 mW |
| + parity (+2.7 Mbit) | +2.2 mm² | | +~3 mW |
| + lockstep (13 × 0.02 mm²) | +0.26 mm² | | +~13 mW (much less with passes on change) |
| **Total** | **~45.6 mm²** | **~6.75 mm, ~$2.30** | **~110 mW** |

The die stays below the ~7 mm limit, and the LQFP128 and the pins are unchanged.

### Not covered inside one chip
Single-instance parts are not covered: input front ends, the divider, NCOs and output pins, the clock and the supply. Partial on-chip checks: tie one signal to two input pins and compare the measured values with A−B. Output pin readback (already in *Protection*) checks the pin level. The full answer is the chip pair.

### Chip pair (method)
- Chip A runs the live function. Chip B gets the same inputs, through board fan-out or the value link (B imports A's input values), and its outputs are compared with A's, on chip with A−B over the link or by the host.
- **Redundancy:** B runs the same configuration as A, so any whole-chip fault (front end, clock, supply, package) shows as a disagreement.
- **Safe adaptation:** B evolves or adapts while A runs undisturbed. When B's configuration has proven better on real inputs, it is copied into A's shadow bank and committed, or the two chips swap roles. See `src/matrix/experiments/evolution/README.md`.
- In-chip alternative without isolation: a sandbox of free FAs (copy → shadow → commit). It does not change any live value and costs only pass latency.
- **Redundancy and adaptation do not overlap in time.** While B is adapting, it runs a different configuration, so its outputs are a fitness measure for the candidate, not a fault check on A. During that time A is protected only by its own parity and lockstep. If A must be checked continuously while B adapts, a third chip is needed (A and A′ identical and compared, B adapting).
- **Comparing designs that differ:** an evolved candidate does the same function with a different netlist. Its output matches A's only where both are exact; near decision edges they can differ (see `src/matrix/experiments/evolution/README.md`: the edge zones differ by up to ~0.15 Hz). The comparison is therefore a tolerance or agreement rate over time, not an exact bit check.

## Input measurement and low frequencies
Decided 2026-12-09.

| Item | Single FA today | Matrix chip |
|---|---|---|
| Timestamp | 27 bits (wraps after 0.67 s) | **32 bits** (wraps after 21 s) |
| Values and NCOs | 32 bits (steps of 0.047 Hz) | **48 bits** (steps of 0.7 µHz) |
| Gate (minimum measurement time) | 0.5 ms | per input: one of 4 gate classes set over SPI (default 0.5 ms) |
| Timeout | fixed 2 ms | **global timeout settable over SPI** (up to ~20 s); sets the slowest non-zero input |
| Stop detection | gate + timeout | **adaptive**: an input counts as stopped once its next edge is overdue by k of its own last periods; k settable over SPI (2, 4 or 8, a shift; default 4), never longer than the global timeout |

- A measurement ends at the first edge after the gate, so a slow input completes after one period without a longer gate, and fast inputs still update every 0.5 ms.
- Behaviour on an input:

| Change | New value appears after |
|---|---|
| Faster (e.g. 1 → 40 Hz) | 1–2 periods of the new frequency (≥ 0.5 ms gate); the first value spans old and new signal |
| Slower (e.g. 40 → 1 Hz) | 1–2 periods of the new frequency (physical limit). With a large drop the input may first be declared stopped (reads 0 Hz) until the new edges arrive |
| Stops (held high or low) | k periods of the last frequency (adaptive); 0 Hz is reported, never an unmeasured in-between value |
| Never toggled | reads 0 Hz |

- Hardware: +5 bits in the shared timestamp and each of the 64 start registers; overdue check "time since last edge × n > k × c" with k a power of 2 (a shift) plus one shared multiplier in the scanner; continuous scan of the 64 inputs (~0.3 µs per sweep). All inside the front ends: the FAs, the matrix and the configuration's meaning are unchanged.
- Checked in the single-FA Python model (gate 0.5 ms, 32-bit timestamp): 3 × 1 Hz → 2.9337 Hz with 32-bit values, 2.999998 Hz with 48-bit; 0.1 Hz → 0.0931 / 0.100000 Hz; 1.234567 MHz unchanged, first output after 0.5 ms. The adaptive timeout is not yet in the model.
- Cost: +0–5 % die cost (wider value RAM copies) and ~+1 mW (wider NCOs, continuous scan); included in the tables below.

## Measurement speed: gate, TDC and clock accuracy (2026-12-10)
- **What the gate trades.** A reading is timed in 5 ns clock steps over the gate: precision ≈ 5 ns / gate (0.5 ms → 10 ppm, 50 µs → 100 ppm, 5 µs → 1 000 ppm). For inputs above ~2 kHz the gate dominates the response time; below that, the input's own period does. Cascades inside the chip add no further gate time.
- **Gate per input (decided 2026-12-10).** Four gate classes, each a gate time register set over SPI (reset values proposal: 0.5 ms, 50 µs, 5 µs, 5 ms); each input selects one class with 2 bits. Fast inputs can use e.g. 50 µs at 100 ppm while others keep 0.5 ms at 10 ppm. Cost: 4 registers and 128 configuration bits.
- **Overlapping measurements** (4 staggered windows per input, ~11 000 edge-clocked FFs, ~1 % die): 4× more frequent values at full precision, but a step change is still fully seen only after one gate. Smoother, not faster; not proposed.
- **Proposal B: TDC (time-to-digital converter) in each front end — kept as a proposal.** A delay line (~100 taps of ~50 ps) times the first and last edge of each measurement; edges in between are still counted in clock cycles. Precision ~100× better: 5 µs gate at today's 10 ppm, or 50 µs at ~1 ppm.
  - Does not affect the FAs: still 20 000 FAs, 13 engines, same pins.
  - Cost: ~0.002–0.01 mm² per input, 64 inputs ≈ +0.3–1.5 % die (~$0.01–0.03); < 1 mW (2 conversions per measurement); ~7 more fractional timestamp bits.
  - Calibration: automatic, no host action, nothing stored. At power-on (a few ms) the delay line measures the clock period (N taps = 5 ns) and builds a tap-width table from a code-density histogram of the random input edges; measurements meanwhile use plain 5 ns timing. Then continuous background tracking of N every few ms (temperature, voltage). Status bit "calibrated". Alternative: a DLL locks the delay line to the clock period.
  - Downsides: a new, partly analogue circuit type sensitive to layout and supply noise (front ends may need a quieter supply and distance from the SRAM/engines); calibration logic; gain lost if input edges or the clock are noisier than ~50 ps; harder production test.
- **Clock accuracy is separate from the TDC (fact).** Inputs, FA arithmetic and output NCOs all count in clock cycles, so the oscillator's ppm error cancels between input and output: sums, differences and multiples are exact relative to their inputs. Clock accuracy only matters for C1–C8 values, thresholds against them, and absolute readout over SPI (XO ±20–50 ppm, TCXO ±0.5–2 ppm, OCXO ±0.01 ppm, or GPS-disciplined).

## Clock scheme
- **CLK** is a differential pair (LVDS): it tolerates core switching noise better than a single-ended 1.8 V input.
- **Decided: CLK = 200 MHz, one clock domain.** Front ends, timestamp, NCOs, SRAM and sum engines all run at 200 MHz (K = 2 MHz). No ÷N and no 400 MHz matrix clock; more throughput comes from more engines.
- **Input limit:** the synchronisers handle inputs up to ~f_FA / 4 (~50 MHz), far above the 2 MHz range. K = f_FA / 100 fixes f_FA at 200 MHz for a 2 MHz full scale.
- **Timers:** gate, global timeout and k are programmed over SPI; gate and timeout in FA clock cycles.
- **Option:** an on-chip PLL from a 10–25 MHz crystal would remove the external 200 MHz oscillator (20–60 mW, the largest consumer in the system), at the cost of an analogue block.

## Proposal: on-chip PLL and 400 MHz internal clock (2026-12-10)
- **PLL with bypass.** A strap selects either a 10–40 MHz reference (crystal oscillator or TCXO) → on-chip PLL → internal clock, or the external 200 MHz LVDS clock directly (today's scheme). The CLK pin pair becomes reference input / crystal pins; pin count unchanged. Lock time ~10–100 µs, lock-detect status bit; several chips lock to one shared reference (same ppm error, so input → output results still cancel; SYNC still aligns outputs).
- **Why:** system power and cost. A 200 MHz LVDS oscillator draws ~16–121 mA (~55–400 mW) and costs ~$9–14; a 25 MHz oscillator ~2.5–3.6 mA at 1.8 V (~5–7 mW, ~$1); a 65 nm PLL ~1–4 mW and ~0.007–0.02 mm² (< 0.1 % die). The LVDS receiver (~2–3 mW) also goes. Any reference works, so a cheap TCXO (±0.5–2 ppm) makes C1–C8 and thresholds accurate.
- **Internal clock 400 MHz (with the PLL).** K stays 2 MHz (full-scale divider 200 instead of 100), so FA function and configurations are unchanged; gate times and timeouts are in cycles, so their values double (host software); timestamp +1 bit.
  - **Engines stay at 13** whatever the clock source (proposal updated 2026-12-10). At 400 MHz a full 20 000-FA pass takes ~0.25 ms (2× faster); in bypass at 200 MHz it is ~0.5 ms, exactly as decided today. Die 6.56 mm and silicon ~$2.18 unchanged.
  - Gains: input timing 5 → 2.5 ns (10 ppm with a 0.25 ms gate, or 2× precision); full passes ~0.25 ms; NCO output jitter ~1 % → ~0.5 % at 2 MHz.
  - Power: typical (passes on change) ~15–40 mW vs ~10–30 mW at 200 MHz (same work per change, done faster); worst case (full configuration, inputs always changing) ~150 mW instead of ~94 mW, still far below the ~0.8–1 W no-heat-sink budget. The ~50+ mW saved on the external oscillator covers the typical increase.
  - Alternative considered: 7 engines at 400 MHz (0.5 ms passes, die 6.35 mm, ~$2.04, worst ~90–95 mW), but bypass at 200 MHz would then need ~1 ms per full pass.
  - Engines' 48-bit additions and SRAM reads need one more pipeline stage (routine in 65 nm).
  - 800 MHz considered and not proposed: SRAM and 48-bit additions at 800 MHz are risky in 65 nm, for 4 engines, $1.95 and ~100–110 mW worst case.
- **Licensing routes** (prices are quoted per project, not published): commercial 65 nm PLL hard macros (e.g. True Circuits: per-use licence with reuse options, no royalty; Silicon Creations; Analog Bits for GF 65LPe; UMC 65 nm catalogue PLLs), arranged directly or through Europractice (TSMC 65 nm access for small European companies); or an in-house synthesizable digital PLL (no licence, design time and respin risk). Rough guess, not a quote: tens of thousands of USD one-time for a mature-node hard macro. Next step: quotes from 2–3 vendors for "65 nm, 10–40 MHz in, 200/400 MHz out, integer-N, low power".

## Chip-to-chip value link (proposed 2026-12-10, decided 2026-12-15)
**Decided (user, 2026-12-15):** the value link is part of the design: it is implemented in the RTL and tested in the
testbench (two-chip link ring with live update, copy during link traffic). Still a proposal: a CRC in the packet's
6 control bits.

Diagrams: [block-diagram-link.svg](block-diagram-link.svg) (one chip with the link), [section-diagram.svg](section-diagram.svg) (multi-chip section).

### Section model (update 2026-12-10, replaces the ring as the general case)
- **One-way ports.** A port is 3 pins (clock + 2 data) in one direction. TX ports are built from output pins, RX ports from input pins, so pin directions never change.
  - TX ports T1–T5: outputs 14–16, 11–13, 8–10, 5–7, 2–4 (max 5 per chip).
  - RX ports R1–R8: inputs 62–64, 59–61, 56–58, 53–55, 50–52, 47–49, 44–46, 41–43 (max 8 per chip; enough for a mesh of a few chips).
  - Each enabled port takes its 3 pins away from normal signal use; unused ports leave the pins as normal inputs / outputs.
- **Roles by configuration only** (same silicon):

| Role | Signal pins kept | Ports typically used |
|---|---|---|
| Standalone | 64 in / 16 out | none |
| Input chip | all 64 inputs (outputs not needed) | up to 5 TX on its outputs |
| Compute chip | none needed | up to 5 TX + 8 RX |
| Output chip | all 16 outputs (inputs not needed) | up to 8 RX on its inputs (+1 TX if needed) |
| Ring member (special case) | 61 in / 13 out | T1 + R1 |

- **Forwarding table per chip:** for each global value number, a bitmask of TX ports to forward on (multicast, like fan-out in the matrix), plus the import table into the value RAM. The host computes these with the netlist partition; it stays one netlist.
- **Example section, 7 chips** (section-diagram.svg): 1 input chip (64 inputs, 5 TX) → 5 compute chips in a full mesh (each 1 RX from input, 4 RX + 4 TX to the others, 1 TX to output) → 1 output chip (5 RX, 16 outputs). 64 in / 16 out, 140 000 FAs, longest path input → Ci → Cj → output = 3 hops ≈ 3 µs.

### Scaling and fixed parameters
- **Packet (fixed now so large systems need no chip change):** ~80 bits = 10-bit source chip number (up to 1 024 chips) + 16-bit **system-wide** global value id + 48-bit value + 6 control bits (as implemented in the RTL: the routing table is indexed directly by the global id, N_ROUTE entries); ~0.2 µs per packet on 2 lanes at 200 Mb/s. (Replaces the earlier ~64-bit estimate, which left too few bits for numbering.)
- **Routing / forwarding table:** 4 000–16 000 entries per chip (values that pass through a chip in a torus need entries too; SpiNNaker2 uses 16 000 for comparison).
- **Ports:** 5 TX + 8 RX per chip: full mesh up to ~6 chips, 2D torus (N/E/S/W + 1 spare TX) beyond.

| Tier | Chips | Topology | FAs | Longest path | Power |
|---|---|---|---|---|---|
| One chip | 1 | — | 20 000 | µs | 10–150 mW |
| Section | up to ~7 | full mesh, 1 hop | 140 000 | ~3 µs | ~0.1–1 W |
| Board | e.g. 8 × 8 = 64 | 2D torus | ~1.3 million | ~8 hops ≈ 8 µs | ~1–10 W |
| Rack of boards | e.g. 32 × 32 = 1 024 | torus across boards (LVDS between boards) | ~20 million | ~32 hops ≈ 32 µs | ~10–150 W |

- **Bandwidth across the middle of a torus:** 8 × 8: 16 links each way ≈ 50 million values/s, i.e. ~25 000 changing values per 0.5 ms can cross; heavy traffic needs a good partition.
- **Clock reference** shared by all chips (fan-out buffers per board, distributed between boards; easy with the PLL proposal's 25 MHz reference).
- **Configuration:** ~0.1 s per chip at 20 000 FAs over Quad SPI; load chips in parallel (separate SPI buses per board) and commit all together with UPDATE.
- **Consistency:** after an input change the system settles within the longest path (µs to tens of µs); outputs can glitch briefly meanwhile.
- **External I/O does not grow with size:** only edge chips have real I/O (more inputs → more input chips, more outputs → more output chips).

### Related systems
Neuromorphic systems chain chips the same way (small packets, multicast routing tables): SpiNNaker / SpiNNaker2 (6 links per chip, routing table per chip), Intel Loihi / Loihi 2 (2D / hierarchical mesh up to thousands of chips), IBM TrueNorth (tiled 2D mesh). They are research platforms with spiking neurons and software frameworks, without frequency I/O; their routing and partitioning work is a useful reference. No product found that combines frequency I/O, netlist configuration and chaining (quick search 2026-12-10, not a patent search).


**Purpose:** chain several chips when 64 inputs, 16 outputs or 20 000 FAs are not enough, while keeping values exact across chips. (Without the link, chips can already be chained by wiring outputs to inputs, but each hop regenerates and re-measures the value: one gate of delay, precision loss and jitter, and at most 16 values per chip.)

**How it works**
- **Export table** per chip: which of its sources (inputs or FA results) it sends, each with a global value number.
- **Import table / import slots:** received values appear as extra sources in the value RAM (like C1–C8); FAs list them as inputs like any local source.
- **Ring:** LINK_OUT of each chip goes to LINK_IN of the next; the last closes the ring (2 chips: A → B → A). A packet (~80 bits: chip number, value number, 48-bit value; see *Scaling*) is sent when an exported value changes; every chip forwards it, chips that import it copy it into their value RAM, and the sender drops it when it returns.
- **Event-driven:** an imported value that changes starts a pass on the receiving chip (passes on change). Delay ~1 µs per chip in the ring (an 80-bit packet takes ~0.2 µs on two 200 Mb/s lanes).
- **Capacity:** ~3–6 million values per second shared by the ring, i.e. thousands of changed values per 0.5 ms.
- **Host:** still one netlist. Software splits the FAs over the chips (cuts where the fewest values cross) and fills in the export and import tables. Chips share the SPI bus (one CS each), UPDATE (common commit) and SYNC.
- **Requirement:** all chips run from the same clock reference (one shared 200 MHz clock, or the PLL proposal with one shared reference), so a value means the same frequency on every chip.

**Pins: dual-use (preferred)**

| Normal function | In chain mode |
|---|---|
| Input 62 / 63 / 64 | LINK_IN clock / data 0 / data 1 |
| Output 14 / 15 / 16 | LINK_OUT clock / data 0 / data 1 |

- Directions never change (inputs become link receive, outputs link transmit), so the fixed-pin-direction protection still holds.
- After reset the link is off and all 64 inputs and 16 outputs work normally. The host sets a "link enable" bit plus the tables over SPI and commits; small multiplexers then route inputs 62–64 to Link RX (their source slots read 0, flagged "in use by link") and outputs 14–16 from Link TX. A configuration that uses those pins in chain mode is rejected at commit. Per chip: a standalone chip never enables the link.
- A chained chip then has 61 inputs and 13 outputs; N chips give 61·N inputs, 13·N outputs, 20 000·N FAs.
- Inputs 62–64 need a fast input pad (or a Schmitt pad whose hysteresis can be switched off) for 200 Mb/s; output drive (4–8 mA) is enough for short traces. Place the six pins together at one corner with a ground next to them, away from the frequency inputs.
- Cost: 6 multiplexers, a mode bit, faster pads on 3 inputs; no package change.
- **Alternative:** LQFP144 with dedicated link pins (keeps 64 inputs / 16 outputs when chained; slightly larger package).

**Electrical**
- 1.8 V single-ended, source-synchronous (clock sent with the data), ≤ 200 Mb/s per lane, link clock running only while packets are sent. For neighbouring chips with short traces (a few cm).
- **Longer paths: LVDS on the board.** Add LVDS driver and receiver chips between chips where needed (e.g. TI SN65LVDS31 / DS90LV047A drivers, DS90LV048A receiver, 400 Mbps, ~1.7 ns delay, 13–25 mW). These run from 3.3 V with LVTTL inputs, so a 1.8 ↔ 3.3 V level translator is needed on each side (or LVDS parts with 1.8 V logic I/O). Route clock and data through the same driver and receiver so their delays match. On-chip LVDS link pads were considered and not proposed: ~15–20 mW per chip while enabled for little gain on short traces.

**Power and area**
- Link power per chip follows ring traffic: ≈ 0 when values are stable, ~0.05 mW at 100 000 values/s, ~1 mW at 2 million/s, ~3–5 mW at full link. Energy ~0.5 nJ per value per hop.
- Logic: serialiser, forwarding, export table (e.g. 256 entries), import slots (e.g. 1 024 values in the value RAM): well under 1 % of the die.

## Exploration: I/O per chip and the link (2026-12-11; current choice kept)

### Connectivity across a section does not depend on pins
An FA connects to a source *address*, not to a pin. An input measured on chip A and exported over the link sits in an import slot on chip B, and any FA there can use it like a local input: the same exact 48-bit value, free fan-out. Within a section, what can connect to what is set by addresses and routing tables. Limits:

- **Measurement:** each outside signal is still measured on some chip's pin. The link spreads signals; it does not add inputs.
- **Edges and phase:** only values travel. Raw pass-through (output copies an input's edges) and phase-aligned outputs need the input on the same chip.
- **Delay:** an imported value arrives a few µs after it was measured (~3 µs across a 7-chip section), plus one pass.
- **Table sizes:** import slots per chip (1 024 proposed), routing entries (4 000–16 000), global ids (16 bit: 65 536 shared values in the system).
- **Pins:** link ports use 3 input pins (RX) or 3 output pins (TX) each while enabled.
- **Traffic:** not a limit. 64 inputs × 2 000 updates/s ≈ 128 000 values/s, against 1.5–3 million values/s per lane.

### The 64 inputs as a state word
The 64 input pins are also **64 parallel logic states**: a 64-bit (signed) state word whose bits switch FAs between ADD and SUB, gate frequencies or select paths, next to values of ~41-bit depth. Full scale 2 MHz in 0.7 µHz steps is ~2.8 × 10¹², about 41 bits. Example: 64 frequencies each gated by one bit and summed is a dot product of a 64-bit vector with 41-bit values. A 64-bit *number* cannot be held in one value; it needs several values (e.g. 8 bytes or two 32-bit halves).

**A pin level can travel between chips, at one FA per bit.** On the chip with the pin, an FA with the pin as ADD/SUB source and no inputs gives K when the pin is high and 0 when it is low. That value is exported, and on the receiving chip the level of an imported value (value ≠ 0) is the pin's state again.

### Option explored: 8 inputs / 8 outputs per chip
| | Current chip | Small chip | 20 000-FA die, fewer pins bonded |
|---|---|---|---|
| Inputs / outputs | 64 / 16 | 8 / 8 | 8 / 8 |
| FAs | 20 000 | ~2 500 (same FAs per input) | 20 000 |
| Die | 6.6 mm | ~2.4 mm | 6.6 mm |
| Pins | 128 | ~44 (link on shared pins), ~56 (dedicated link pins) | ~56 |
| Package | LQFP128, 14 × 20 mm | QFN-48, 7 × 7 mm, or QFN/LQFP-64, 9–10 mm | LQFP-64 10 × 10 mm at best; the die is probably too large |
| Silicon + package | ~USD 3 | ~USD 0.6–0.8 | ~USD 3 |

**Eight small chips against one current chip** (64 inputs, 20 000 FAs):
- **Outputs:** 64 instead of 16.
- **Cost:** ~USD 5–6.5 instead of ~3.
- **Board area:** about the same.
- **Board wiring:** more (clock per chip, SPI selects, decoupling, link wiring).
- **Fixed power:** paid 8 times (+40–80 mW).
- **Latency:** up to ~4 link hops in a ring.
- **Yield and steps:** better yield, and chips can be added in steps of 8 inputs.

**The 64-bit state word across 8 small chips:**

| | 64-input chip | 8 × 8-input chips |
|---|---|---|
| Bits seen as levels on one chip | all 64 | 8 direct, 56 imported (1 FA at the source, 1 import slot and 1 global id at each destination per bit) |
| Delay of a bit change | 2 clocks | a few µs + one pass |
| Word updated all at once | yes (all pins sampled in the same clock) | no: a changing word can be seen half-updated for a few µs. A shared strobe that holds exported bits until a common pulse would be a new feature. |

**Outcome (2026-12-11):** **keep 20 000 FAs and 64 inputs / 16 outputs.**
- The small chip would mean a different die (the 20 000-FA die does not fit a 48-pin package) and fewer FAs per chip.
- Its gains (more outputs, small packages) do not outweigh the loss of the atomic 64-bit state word and the higher cost per FA.
- The RTL keeps the number of inputs, outputs and FAs as generics, so an 8 / 8 version can be synthesised or simulated at any time.

## Sizing
M_max ≈ update period × f_matrix × B / 64 (one value-RAM read per list entry; B = number of sum engines). This is the worst case with all 64 entries connected; with list lengths, the pass time follows the connected entries (see *Pass scheduling*).

| f_matrix | Engines B | M_max, 0.5 ms update | M_max, 0.25 ms update |
|---|---|---|---|
| 200 MHz | 1 | ~1 560 | ~780 |
| 400 MHz | 1 | ~3 100 | ~1 560 |
| 200 MHz | 2 | ~3 100 | ~1 560 |
| 200 MHz | 4 | ~6 200 | ~3 100 |

- **Preferred lever: more engines.** The lists split into B banks, each with its own engine. Each engine needs a read port into the value RAM, so use one dual-port copy per 2 engines; a copy is (64 + M + 2) × 48 bit, ~195 kbit at M = 4 000. This works in 180 nm too.
- **Higher f_matrix** is realistic in 65 nm (SRAM at 400–500 MHz), but not in 180 nm, where ~200 MHz is the ceiling.
- **Area eventually limits M.** The list RAM grows by 64 × log₂(sources) bits per FA, and the value RAM copies grow roughly with M².
- **Shadow bank:** if updates only ever happen while idle, it can be dropped to halve the list RAM.

In 180 nm the SRAM is ~7× larger: the list RAM for M = 4 000 alone is ~20–40 mm², and a 7 mm die holds only ~3 000 FAs. 65 nm (low-power variant) is the natural node.

## Die cost and power vs number of FAs (65 nm, model output)

From `cost_power_model.py` (0.5 ms update, engines at 200 MHz, shadow bank, low-power process). Die cost is silicon only, for a good die: 300 mm wafer at US$3 000, 0.1 defects/cm², Poisson yield. LQFP128 packaging and test add roughly US$0.5–1 per chip.

| FAs | Engines | SRAM | Die | Die cost | Chip power |
|---|---|---|---|---|---|
| 1 000 | 1 | 1.5 Mbit | 2.0 × 2.0 mm (pad-limited) | $0.20 | 12 mW |
| 4 000 | 3 | 6.5 Mbit | 2.9 × 2.9 mm | $0.40 | 21 mW |
| 10 000 | 7 | 20 Mbit | 4.5 × 4.5 mm | $1.02 | 44 mW |
| 15 000 | 10 | 31 Mbit | 5.5 × 5.5 mm | $1.50 | 67 mW |
| 20 000 | 13 | 45 Mbit | 6.6 × 6.6 mm | $2.18 | 94 mW |
| 25 000 | 16 | 58 Mbit | 7.3 × 7.3 mm | $2.78 | 123 mW |

![Die cost and power vs number of FAs](cost_power.png)

- Cost and power grow almost linearly with the number of FAs. Below ~2 000 FAs the 128 pads set the die size.
- Up to ~10 000 FAs, packaging and test cost more than the silicon.

## Process node: 65 nm LP now, 28 nm later (2026-12-10)

A smaller node uses less energy per operation. Switching power is about capacitance × voltage² × clock, and both capacitance and supply voltage go down: 1.2 V → ~0.9 V. Leakage per transistor goes up, so a low-leakage variant is chosen at every node. For this chip the absolute saving is small: at most ~94 mW now, typically 10–30 mW, against a ~0.8–1 W budget. The external oscillator draws more than the chip.

| | 65 nm LP (current plan) | 28 nm low-leakage (rough estimate) |
|---|---|---|
| SRAM density | 1× | ~4× |
| Die for 20 000 FAs | ~6.6 × 6.6 mm | ~3.5 × 3.5 mm |
| FAs in a ~7 mm die (LQFP128 limit) | ~20 000 | ~60 000–80 000 (more engines needed) |
| Worst-case power at 20 000 FAs | ~94 mW | ~25–35 mW |
| 400 MHz core clock | possible with care | easy |
| Full mask set | hundreds of thousands of USD | ~USD 0.8–1.5 M |
| Wafer price | 1× | up to ~2× |
| I/O | 3.3 V I/O standard | usually 1.8 V I/O; 3.3 V inputs may need special pads or level shifters |
| Analogue IP (PLL) | cheaper | more expensive |

- **Cost per chip** hardly changes. The die gets cheaper, but packaging and test (~USD 0.5–1) then dominate.
- **Where 28 nm pays off:**
  - large multi-chip systems (the ~1 024-chip system would drop from 20–180 W to a few tens of watts);
  - battery-powered use;
  - more FAs per chip.
- **Recommendation:** first silicon in 65 nm LP: lower start cost and risk, 3.3 V I/O, power already well within budget. Plan a 28 nm (or 22 nm low-leakage) version for volume or large systems.
- **What changes for a port:** the RTL does not depend on the node. Only the memory macros, pads and the PLL change.
- **Test chips at either node:** use a multi-project wafer (shared mask set), roughly USD 5 000–100 000 for 10–200 packaged dies, depending on node and die area.
- **Sources (indicative, 2026):**
  - SemiAnalysis, "The dark side of the semiconductor" (mask sets: hundreds of thousands of USD at 90–45 nm, beyond USD 1 M at 28 nm);
  - Silicon Analysts, foundry engagement guide (28 nm mask USD 0.8–1.5 M; MPW USD 5 000–100 000);
  - Electronic Specifier, "Shrinking chip geometry for maximum returns" (relative NRE and wafer price per node).

## Thermal limit without a heat sink
- LQFP128 (14 × 20 mm) on a 4-layer board: θJA ≈ 40–50 °C/W (exposed-pad variant ≈ 25–30 °C/W).
- Budget at 125 °C junction: ~0.8–1 W at 85 °C ambient (industrial), ~1.1–1.4 W at 70 °C (commercial).
- The chip uses ≤ ~125 mW even at 25 000 FAs (temperature rise ≈ 5–7 °C), so **heat does not limit M**; power alone would allow ~100 000 FAs.
- **Die size limits M first:** ~7 × 7 mm is a practical ceiling for this package body (confirm with the assembly house), which gives **~20 000–24 000 FAs** (~30 000 without the shadow bank).
- A general-purpose 65 nm process adds ~0.1–0.2 W SRAM leakage at 20 000 FAs; still no heat sink needed, but the low-power variant is preferred.

## Power breakdown (65 nm, M = 4 000, 4 engines)

| Block | Power |
|---|---|
| SRAM reads (list RAM and value RAM) | ~8–12 mW |
| Sum engines, clock tree, control | ~3–8 mW |
| SRAM leakage (~7 Mbit) | ~1–2 mW (low-power process), 10–20 mW (general-purpose) |
| CLK receiver (LVDS) | ~2–3 mW |
| Front ends, 64 inputs (synchronisers at 200 MHz) | ~1 mW |
| 16 output NCOs | ~1 mW |
| 16 output pads at 2 MHz into 15 pF | ~2 mW |
| 64 input pads | ~0.4 mW |
| **Chip** | **~20–45 mW** |

- **The outputs are not the largest consumer.** NCO outputs stop at full scale K = 2 MHz, so each costs ~0.1 mW. Raw pass-through of a 2 MHz input costs the same.
- **On the chip, memory traffic dominates** (SRAM reads plus leakage).
- **In the system, the external 200 MHz oscillator (20–60 mW) is the largest consumer**, more than the chip. An on-chip PLL is the biggest remaining saving.

## Package: LQFP128 (14 × 20 mm), all pins used

| Pins | Count |
|---|---|
| Signal inputs | 64 |
| Signal outputs | 16 |
| CLK pair (LVDS) | 2 |
| Quad SPI (SCLK, CS_N, IO0–IO3) | 6 |
| UPDATE, RST_N, BOOT, IRQ | 4 |
| JTAG | 5 |
| I/O supply (9 pairs: ~6 for inputs and control, 3 for the outputs) | 18 |
| Core supply (4 pairs) | 8 |
| Clock receiver supply | 2 |
| SYNC | 1 |
| Extra ground next to the outputs | 2 |
| **Total** | **128** |

- **Decided: 16 outputs** (19 was the maximum). The 3 freed pins are used for SYNC and two extra grounds next to the outputs.
- The package is set by the pin count, not by M.

### Smaller package options (2026-12-10)
The body size is set by the 128 pins, not by the die. Both nodes' dies fit a smaller body; a smaller node only matters for the smallest chip-scale packages.

| Package | Body | Pitch | 65 nm die (~6.6–6.8 mm) | 28 nm die (~3.5 mm) | Board |
|---|---|---|---|---|---|
| LQFP128 (current) | 14 × 20 mm | 0.5 mm | fits (limit ~7 mm) | fits | easy: 2–4 layers, hand-solderable |
| LQFP128 fine pitch | 14 × 14 mm | 0.4 mm | borderline, check with the assembly house | fits | harder to solder and inspect |
| BGA (e.g. 12 × 12 balls) | ~10 × 10 mm | 0.8 mm | fits | fits | 4–6 layers, X-ray inspection |
| Chip-scale BGA | ~7–8 mm | 0.5 mm | too tight | fits | fine pitch, microvias likely |
| Wafer-level (bumps on the die) | = die | 0.35–0.4 mm | possible | too small for 128 bumps unless the die grows | high-density board only |

- **Heat:** ≤ ~0.2 W is not a limit in any of them.
- **Fewer pins:** the 128 include 5 JTAG pins, 28 supply and ground pins, and the 2-pin LVDS clock (crystal pins with the PLL proposal). For example, 48 inputs instead of 64 would fit a 100-pin LQFP (14 × 14 mm, 0.5 mm pitch), which stays easy to solder.
- **Recommendation:** keep the LQFP128 14 × 20 mm for first silicon, because it is easiest to solder, inspect and probe. If size matters later:
  - a ~10 × 10 mm BGA is the practical step, at either node;
  - a 14 × 14 mm LQFP is safer with the 28 nm die.

## Configuration interface
- **The matrix is updated by writing chip RAM.** The configuration *is* on-chip memory: the list RAM (one entry per FA input and ADD/SUB: the source address), the output source-select registers, the C1–C8 values and the control registers are memory-mapped and written over Quad SPI. Changing a connection = writing one RAM word; no other setup or compilation step.
- **Quad SPI slave** (SCLK, CS_N, IO0–IO3), with an optional UPDATE pin. A full load at M = 20 000 (list RAM 20 000 × 64 × 15 bit ≈ 19 Mbit) takes ~0.1 s at 50 MHz Quad SPI (plain SPI at 10 MHz: ~2 s); single connections are one word each.
- **Writes** go to the shadow bank (lists, output sources, constant-frequency values C1–C8, input enables, gate, global timeout, k, follow-SYNC bits). A commit command or a pulse on UPDATE swaps banks in one step; with UPDATE wired in parallel, several chips can switch together.
- **Clock:** configuration writes are clocked by SCLK, so they work with the system clock stopped.
- **Readback** of both banks. Burst writes with auto-increment.
- **Reset:** every destination selects constant low; all output pins are high-Z.
- **Optional:** boot from an external SPI flash via the BOOT pin; a CRC check before commit; a lock bit; a status register.

## Open questions
- RTL (src/matrix, 2026-12-10) defines two details not fixed before: the level of a non-input source used as ADD/SUB is 1 when its value is non-zero; FA ids must be in calculation order (an FA may only read lower ids unless loops are allowed).
- **Pad switching noise with link ports (check during pad-ring design).** The 16 outputs and their 3 I/O supply pairs were sized for ≤ 2 MHz square waves; a compute chip with all 5 TX ports active drives 15 output pins at up to 200 Mb/s. Check simultaneous switching; use the 2 extra grounds next to the outputs; if marginal, limit fast TX ports to ~3 at a time or run the link at 100 Mb/s per lane (still 1.5–3 million values/s). Worst case: move one or two signal pins to supply pins; the package stays LQFP128.
- **Budget check with all proposals (2026-12-10):** LQFP128 unchanged; die ~6.6–6.7 mm (< ~7 mm limit); power typical ~20–50 mW, worst ~180 mW per chip (400 MHz core 150 mW + 5 busy TX ports ~25 mW + PLL; with parity and lockstep, die ~6.8 mm and worst case ~200 mW, still within the limits); temperature rise ~4–9 °C vs ~0.8–1 W no-heat-sink budget. Systems: 7-chip section ~0.15–1.3 W, 64-chip board ~1.5–12 W (airflow/spacing, no heat sinks), ~1 024 chips ~20–180 W.
- TDC front ends (proposal B, kept as proposal): see *Measurement speed*. Reset values of the four gate classes.
- Default values for the global timeout and k at reset (proposal: timeout 2 s, k = 4).
- Chip-to-chip value link: **decided 2026-12-15** (section model with one-way ports, 5 TX / 8 RX, 80-bit packets, 4 000–16 000 routing entries, scaling to ~1 024 chips, dual-use pins); see *Chip-to-chip value link*. Open: CRC in the packet, routing-table size for the chosen system tier.
- Parity on list and value RAM (repair from the shadow bank, scrubber) and lockstep engines: recorded as a proposal (~6.75 mm, ~$2.30, ~110 mW worst case); see *Redundancy and fault detection*. Decide full lockstep or the rotating 14th engine.
- Process node: 65 nm LP for first silicon; a 28 nm / 22 nm low-leakage version for volume or large systems (see *Process node*).
- On-chip PLL with bypass and 400 MHz internal clock: recorded as a proposal (see *Proposal: on-chip PLL*); needs IP quotes.
