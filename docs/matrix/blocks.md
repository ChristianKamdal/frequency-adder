# Frequency matrix chip – the blocks, one by one

A guided tour of the chip for someone new to it. Each section says what the block does, what it is made of,
how big it is, and where it lives in the RTL (`src/matrix/rtl`). The RAM and the value link get
the most room, because they are the least familiar parts. Numbers are for the full chip
(M = 20 000 FAs, B = 13 engines, 200 MHz, 65 nm) unless a section says otherwise.
Decisions and their history are in [architecture.md](architecture.md); this note explains, it does not decide.
Written 2026-12-13.

## 1. The whole chip in one picture

```
                 ┌──────────── configuration (Quad SPI, two banks, commit) ─────────────┐
                 │                                                                       │
 64 input pins ─►│ Front ends ──► VALUE RAM ◄──────── single writer ◄── Sum engines ×13 ◄─┤
 (frequencies    │ (measure)      one 48-bit value          ▲               ▲              │
  and levels)    │                per source                │ results       │ values       │
                 │                    │                     │               │              │
                 │                    ├──────────────► Outputs ×16 ──────► 16 output pins  │
                 │                    │                (NCO / raw / const)                   │
                 │                    │                                                      │
                 │     LIST RAM ──────┴─► which sources each FA adds ──► engines            │
                 │     SCHEDULE ────────► which FAs, in which order (levels)                │
                 │                                                                       │
 link RX pins ──►│ Value link: imports ──► VALUE RAM;  exports ◄── VALUE RAM ──► link TX pins
                 └───────────────────────────────────────────────────────────────────────┘
```

The key idea is **value routing**. A frequency is measured once, at the pin, and from then on it is a
number (48 bits). Frequency adders (FAs) do not exist as separate circuits: an FA is a *list of source
addresses* in the list RAM, a *slot* in the value RAM for its result, and a share of a sum engine's time.
Adding means reading the listed values and summing them. Only the pins (front ends, output NCOs) work
with real square waves.

## 2. Pins and package

LQFP128, all pins used: 64 signal inputs, 16 signal outputs, CLK pair (LVDS 200 MHz), Quad SPI (6),
UPDATE, RST_N, BOOT, IRQ, SYNC, JTAG (5), supplies. Pin directions never change: inputs are only inputs,
outputs only outputs, so no configuration can make two drivers fight. The link reuses some of these pins
(section 10). RTL: `fm_chip.vhd`.

## 3. Clock

One clock, one domain: 200 MHz for front ends, RAM, engines and NCOs. Full scale K = 200 MHz / 100 = 2 MHz,
the same as the single FA. A proposal replaces the 200 MHz oscillator by an on-chip PLL from a 10–40 MHz
reference (licensed IP, placeholder `fm_clock_unit.vhd`). The FPGA boards already do this with the FPGA's
own PLL/MMCM.

**Why clock accuracy mostly cancels:** inputs are measured in clock cycles and outputs are generated in
clock cycles, so a clock that is 20 ppm fast makes both 20 ppm "wrong" in the same direction, and
input → output relations stay exact. Accuracy only matters for absolute values (C1–C8, readout over SPI).

## 4. Configuration interface and register banks

**What it does:** the host (PC or microcontroller) writes the configuration as memory words over Quad SPI:
FA lists, schedule, output source selects, C1–C8, gate times, link tables. There is no compile step on the
chip – changing a connection is writing one RAM word.

**Two banks (active + shadow):** everything that defines behaviour exists twice. Writes always go to the
shadow bank while the active bank keeps running. A *commit* (SPI command 0x10 or a rising edge on UPDATE)
swaps the banks between two passes, so a new configuration appears all at once, never half-written.
*Copy* (0x11) copies active → shadow, so a small change can start from the running configuration.
Several chips with UPDATE wired together switch in the same clock.

**Cost of the second bank:** it doubles the list RAM (the largest memory). If the chip were only ever
reconfigured while stopped, the shadow bank could be dropped (−19 Mbit).

RTL: `fm_spi.vhd` (SPI slave, single or quad), register file and commit in `fm_core.vhd`.
The register map is in `src/matrix/README.md`.

## 5. Front ends (input measurement), ×64

**What they do:** turn each input pin into two things: a **frequency value** (48 bits) and a **level**
(high/low).

**Inside one front end:**
1. Synchroniser (2 flip-flops) and edge detector at 200 MHz.
2. On edges: a 32-bit timestamp of the first edge and an edge counter n.
3. When the gate time has passed (0.5 ms by default; each input picks one of 4 gate classes), the
   measurement ends at the next edge. Frequency = n edges over (last − first) clock cycles. A divider,
   shared by all 64 inputs, turns this into the 48-bit NCO step:
   `step = n × 2^48 / cycles`, i.e. `f = step × 200 MHz / 2^48` (resolution 0.7 µHz).
4. **Stopped input:** if the next edge is overdue by k of the input's own periods (k = 2/4/8), or the global
   timeout passes, the value becomes 0 Hz. A pin held high or low is 0 Hz with level 1 or 0.
5. If the new value differs from the stored one, the input is marked *changed*, which starts a pass
   (section 8).

**Precision:** one clock step (5 ns) over the gate: 10 ppm at 0.5 ms, 100 ppm at 50 µs.
A TDC (time-to-digital converter) proposal would make this ~100× finer (`fm_tdc_stub.vhd`, not used).

The 64 measured values live in registers, not in the value RAM, because they are written by 64
independent front ends.

## 6. The RAM – what is stored where, and why it is so big

The chip has two large memories and a few small tables. Together they are ~45 Mbit, about 36 mm² of the
~43 mm² die (the cost model uses 0.8 µm² per bit including the memory's own periphery). They are ordinary on-chip SRAM, delivered as *macros* by the foundry's memory compiler (licensed with
the process). On an FPGA the same memories map to the FPGA's block RAM. In the RTL every large memory is
one generic component, `fm_ram.vhd` (one write port, one clocked read port), so synthesis tools map it
to whatever RAM the target has.

### 6.1 Source addresses: one number space for everything an FA can read

Every source has a 16-bit address (15 bits are enough for 20 000 FAs on silicon):

| Address (chip build) | Source | Where its value is |
|---|---|---|
| 0, 1 | constant low, constant high (0 Hz, level 0/1) | fixed |
| 2–9 | C1–C8, constant frequencies written over SPI | registers |
| 16–79 | the 64 external inputs | front-end registers |
| 80–1 103 | 1 024 import slots (values received over the link) | value RAM |
| 1 104–21 103 | the 20 000 FA results | value RAM |

An FA "connects" to something by storing its address. That is the whole matrix.

### 6.2 List RAM – the wiring (≈ 38 Mbit, the big one)

**One list per FA, 64 words:**

| Word | Content |
|---|---|
| 0 (header) | list length (6 bits: how many entries are used) + address of the ADD/SUB source |
| 1–63 | source addresses of inputs A0–A62 (only the first *length* are read) |

The ADD/SUB source works through its *level*: low = ADD (`min(Σ, K)`), high = SUB (`max(0, K − Σ)`).
For an input pin that is the pin level; for any other source it is "value ≠ 0".

**Size:** 20 000 FAs × 64 words × 15 bits × 2 banks = **38.4 Mbit**. Every FA reserves 63 input slots
whether it uses them or not. This is the price of "any FA can have up to 63 inputs from anywhere" with a
simple, fixed layout. (A variable-length layout would save memory but make the hardware and the host
software more complex; not chosen.)

**Who reads it:** only the sum engines, one word per clock per engine. **Who writes it:** only the
configuration interface, and only into the shadow bank. So each bank is either being read (active) or being
written (shadow), never both: a **single-port** SRAM is enough, the cheapest kind.

**Silicon vs current RTL:**
- *Silicon (planned):* **banked**. The lists are split into 13 slices, one per engine; each engine owns its
  FAs and reads only its own slice. No copies.
- *Current RTL:* any engine may run any FA (the scheduler hands the next FA to whichever engine is free), so
  every engine needs all lists: the list RAM is **copied B + 1 times** (one per engine plus one for SPI
  readback). Fine for simulation and small FPGAs, wasteful for large ones: this is why the FPGA FA counts
  are about 3× lower with today's code than with banked lists. Making it banked is the main open RTL task.

### 6.3 Value RAM – the current values (≈ 7 Mbit)

**One 48-bit word per source** that is computed or imported: 20 000 FA results + 1 024 import slots.
(Inputs, constants and C1–C8 sit in registers next to it.)

**Why copies:** each engine reads **one value per clock**, and 13 engines read at the same time from
random addresses. An SRAM macro has at most two ports, so the value RAM is stored as **7 identical copies**,
each a two-port macro serving 2 engines (13 engines → 7 copies):
7 copies × ~20 000 values × 48 bits ≈ **6.7 Mbit** (+0.3 Mbit for the import slots).

**Writes:** a **single writer** puts one value per clock into all copies at once: FA results from the
engines and imported values from the link. One write port per copy is enough because an FA produces one
result only after reading all its entries; when several short FAs finish in the same clock, they wait their
turn for the writer.

**Why it grows faster than linearly:** more FAs need more engines (to finish a pass in 0.5 ms), more engines
need more copies, and each copy grows with M. Roughly M², but it stays small next to the list RAM.

### 6.4 Small tables

| Table | Size (both banks) | Used by |
|---|---|---|
| Schedule (FA ids in level order) | 2 × 20 000 × 16 bit | scheduler |
| Level ends (where each level stops in the schedule) | 2 × 1 024 × 16 bit | scheduler |
| Output source selects, C1–C8, gate classes, mode | registers | outputs, front ends |
| Export table, routing table, last-sent values | see section 10 | value link |

### 6.5 The numbers together

| Memory | Bits | Share |
|---|---|---|
| List RAM, 2 banks | 38.4 Mbit | 85 % |
| Value RAM, 7 copies | 6.7 Mbit | 15 % |
| **Total** | **≈ 45 Mbit** | about 2.25 kbit per FA |

For other sizes see the RAM-vs-FA table in the HANDOFF note and `cost_power_model.py`.
Proposals that change it: parity (+1 bit per word, +2.7 Mbit), dropping the shadow bank (−19 Mbit).

### 6.6 A tiny worked example (what is actually in the RAM)

Goal: output 1 = K − (in0 + in1), with in0 = 1 kHz and in1 = 2 kHz.

| Memory word | Value | Meaning |
|---|---|---|
| list of FA 0, header | length 2, ADD/SUB source 0 | 2 inputs, ADD (constant low) |
| list of FA 0, entries 1–2 | 16, 17 | in0, in1 |
| list of FA 1, header | length 1, ADD/SUB source 1 | 1 input, SUB (constant high) |
| list of FA 1, entry 1 | 1 104 | FA 0's result |
| schedule | FA 0 (level 1), FA 1 (level 2) | FA 1 must wait for FA 0 |
| output 0 source select | 1 105 | FA 1 → NCO on output pin 1 |

What happens: the front ends measure in0 = 1 407 374 and in1 = 2 814 749 (48-bit steps). An engine reads
FA 0's two entries, adds, clamps at K = 2 814 749 767 106 (2 MHz) and writes 4 222 123 (3 kHz) into value
address 1 104. At the level barrier, FA 1 reads 1 104, computes K − 4 222 123 (≈ 1 997 kHz) and writes it
to 1 105. The output NCO adds that step every clock and outputs a square wave at 1 997 kHz. The whole pass
takes a few dozen clocks (well under 1 µs).

## 7. Sum engines, ×13

**What they do:** compute FAs. An engine takes one FA id from the scheduler, reads its header, then one
list entry per clock, fetches each source's value (from the value RAM copy, or from the input/constant
registers), adds into a 48-bit accumulator, reads the ADD/SUB source's level, applies the clamp, and hands
the result to the single writer.

**Pipeline (RTL):** entry address at clock t → source address at t+2 → value at t+4; after start-up one
entry per clock. An FA with n inputs takes about n + 4 clocks; the engines overlap their work.

**Loop check:** FA k may only read FAs with a lower id (the host numbers FAs in calculation order). A
violation sets a status flag and reads 0, unless loops are allowed on purpose (then it reads the previous
pass's value, which makes integrators possible).

Proposal: lockstep (each engine doubled and compared) for fault detection.

## 8. Scheduler and passes

**A pass** computes every FA once, in dependency order. The host gives each FA a **level** (longest path
from a source); the schedule lists the FAs level by level. All engines share the FAs of one level, then wait
at a **barrier** (~5 clocks) so the next level sees all results. One pass is therefore enough for any
loop-free netlist.

**Passes run only on change:** a pass starts when a front end delivers a new value, a used level changes,
an import arrives, or the configuration changes. Changes during a pass cause one more pass afterwards.
Otherwise the engines and the RAM are idle (low power). A mode bit selects free-running passes for loop
configurations.

**Timing:** a pass costs roughly (connected entries of each level ÷ 13, at least the longest list) + 5 clocks
per level. Full 20 000-FA configuration: ~0.5 ms. Small netlists: < 1 µs.

## 9. Outputs, ×16

Each output pin has one source select, and the kind of source decides what the pin does:

| Source | Pin output |
|---|---|
| an FA, an import or C1–C8 | a 48-bit **NCO** regenerates a square wave at that frequency (each output has its own phase) |
| an external input | **raw pass-through** of that input's edges (a multiplexer, only gate delay) |
| constant low / high | held low / high |

Plus an output enable (high-Z after reset) and **SYNC**: a rising edge on the SYNC pin (or an SPI command)
resets the phase of the NCOs that have "follow SYNC" set, so outputs of several chips start together.
NCO output jitter is one clock (5 ns), ~1 % of a 2 MHz period.

## 10. The value link – chaining chips without losing precision

### 10.1 Why it exists

One chip has 64 inputs, 16 outputs and 20 000 FAs. For more, chips must cooperate. You could wire an output
pin of chip A to an input pin of chip B, but then the value is turned back into a square wave and measured
again: one gate time (0.5 ms) of delay, a small measurement error and jitter at every hop, and only 16 such
paths per chip. The **value link sends the 48-bit number itself**, exactly, in about a microsecond. To the
FAs on chip B an imported value looks like any other source.

### 10.2 What travels: one packet per changed value

An 80-bit packet:

| Bits | Field |
|---|---|
| 79–70 | source chip number (10 bits, up to 1 024 chips) |
| 69–54 | global value id (16 bits, unique in the whole system) |
| 53–6 | the value (48 bits) |
| 5–0 | control (6 bits; a CRC here is proposed, today there is no error check) |

Packets are only sent when a value **changes**, so a stable system has no link traffic.

### 10.3 The wires: ports on existing pins

A **port** is 3 pins in one direction: a clock and 2 data lanes (each packet is 40 bit-times on 2 lanes).
Ports reuse signal pins, and the pin direction never changes:

- **TX ports** (send) use output pins: T1 = outputs 14–16, T2 = 11–13, … up to 5 ports.
- **RX ports** (receive) use input pins: R1 = inputs 62–64, R2 = 59–61, … up to 8 ports.
- After reset no port is enabled and all 64 inputs and 16 outputs are normal. Enabling a port (MODE register)
  takes its 3 pins away from normal use.

Electrically: 1.8 V single-ended, the clock is sent with the data (source-synchronous), up to 200 Mb/s per
lane on short traces; LVDS driver chips on the board for longer paths. All chips must share one clock
reference, so that a value means the same frequency on every chip.

### 10.4 Three tables decide who sends what and who keeps what

1. **Export table (sender side).** Entry: "local source address S is global id G; send it on TX ports P".
   An export scanner walks the table, reads S's current value, compares it with the last value sent
   (kept in a small RAM) and sends a packet only if it changed.
2. **Routing table (every chip, indexed by global id).** For each id G: which TX ports to **forward** it on
   (multicast: several ports at once), whether to **import** it, and into which **import slot**.
3. **Import slots (receiver side).** Value RAM addresses 80–1 103. An imported value is written there by the
   single writer, marked as changed, and starts a pass. FAs list the slot address like any other source.

A chip drops a packet that carries its own chip number (it has gone round a ring).

### 10.5 Example: an input on chip A used by an FA on chip B

- Chip A, input 5 (address 21) is exported as global id 42 on port T1. T1's pins are wired to chip B's R1.
- Chip B's routing table, entry 42: import into slot 3 (address 83), forward nowhere.
- An FA on chip B lists 83 as an input.
- When input 5 changes, chip A sends one packet (~0.2 µs on silicon), chip B writes slot 3 and runs a pass.
  The value is bit-identical to what chip A measured.

### 10.6 Topologies and scale

The same silicon plays different roles purely by configuration: input chip (all 64 inputs, sends),
compute chip (only link ports), output chip (receives, drives 16 outputs). Planned tiers: one chip
(20 000 FAs); a **section** of ~7 chips in a full mesh (1 hop, ~3 µs, 140 000 FAs); boards of 64 chips in a
2D torus (~8 µs); up to ~1 024 chips (~20 million FAs). The host software splits one netlist over the chips
(cutting where the fewest values cross) and fills in all tables. This is the same scheme neuromorphic
systems such as SpiNNaker use for spikes.

### 10.7 What the link cannot do

- It moves **values, not edges**: raw pass-through and phase-aligned outputs need the input on the same chip.
- It adds delay: µs per hop, plus one pass on the receiving chip; outputs may glitch briefly while a change
  propagates.
- Tables have fixed sizes: 1 024 import slots, 256 export entries, 16 384 routing entries per chip.
- No error check yet (CRC proposed).

**RTL:** `fm_link_tx.vhd` / `fm_link_rx.vhd` (serialiser / deserialiser), link core in `fm_core.vhd`
(export scan, route lookup, forward, import, drop own). The RTL is slower than the silicon plan: it
oversamples in the core clock (1 bit per lane every 4 clocks, ~1.2 million packets/s per port at 200 MHz,
against 3–6 million planned). Tested with two chips in a ring (`tb_fm_link.vhd`) and with cable delay and
skew (`tb_fm_features.vhd`).

## 11. Proposals not yet decided (all optional)

| Proposal | Block | Status |
|---|---|---|
| On-chip PLL + 400 MHz core | clock | needs IP quotes |
| TDC in each front end | front ends | kept as a proposal |
| Parity on list and value RAM + scrubber | RAM | proposal |
| Lockstep engines | engines | proposal |
| CRC in the link packet | link | proposal |
| Boot from SPI flash, CRC on configuration, lock bit | configuration | options, not in the RTL |

## 12. Where each block lives

| Block | RTL | Tested by |
|---|---|---|
| Pins, reset, top level | `fm_chip.vhd` | all testbenches |
| SPI, register banks, commit, copy | `fm_spi.vhd`, `fm_core.vhd` | `tb_fm_examples`, `tb_fm_features` |
| Front ends | `fm_core.vhd` | `tb_fm_examples` (3 × 100 kHz), `tb_fm_features` |
| RAM | `fm_ram.vhd` (generic), instances in `fm_core.vhd` | all |
| Engines, scheduler | `fm_core.vhd` | `tb_fm_random` (bit-exact against a model, 1–13 engines) |
| Outputs, SYNC | `fm_core.vhd` | `tb_fm_examples`, `tb_fm_features` |
| Value link | `fm_link_tx.vhd`, `fm_link_rx.vhd`, `fm_core.vhd` | `tb_fm_link`, `tb_fm_features` |
| PLL, TDC | `fm_clock_unit.vhd`, `fm_tdc_stub.vhd` | placeholders |

## Glossary

- **FA** – frequency adder: one list (up to 63 inputs + ADD/SUB) and one result.
- **K** – full scale, 2 MHz; sums clamp at K.
- **NCO step / value** – a frequency as a 48-bit number: f = step × f_clock / 2^48.
- **Source address** – the number an FA uses to name what it reads.
- **Pass** – one computation of all FAs in level order.
- **Level** – an FA's depth in the netlist; FAs of one level run in parallel.
- **Bank** – one of two copies of the configuration (active / shadow).
- **Commit** – swap shadow and active banks.
- **SRAM macro** – a ready-made memory block from the foundry's memory compiler.
- **Single-port / two-port RAM** – one access per clock / one read and one write (or two reads) per clock.
- **Export / import / routing table** – the link's tables: what to send / where received values go / what to
  forward.
- **Global value id** – a value's system-wide number on the link.
