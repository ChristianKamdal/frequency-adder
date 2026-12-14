# Frequency matrix test board: Xilinx Artix-7 35T

A board for testing the frequency matrix RTL on an FPGA: **Artix-7 XC7A35T-1FTG256C**, 64 input and 16 output
connections, USB (JTAG + SPI host on one cable), a 20 MHz TCXO clock and an SMA input for an external reference.
The same RTL as the chip (`../../src/matrix/rtl`); this folder adds the board top level, pin constraints, a Vivado build
script and the board itself (`board/`: schematic, PCB, BOM).

**Status (2026-12-13):** schematic, PCB placement, power planes, BOM, preview Gerbers and STEP done.
**The PCB is not routed yet** and has not been reviewed: see *Manufacturing readiness* at the end.
**Update 2026-12-13 (later):** fiducials, BGA fan-out, USB 90 Ω pair class, proposed stackup, routing round trip
(`route.py`, DSN ready) and the manufacturing package for NCAB (`make_fab.sh`) are done. Only the routing run is
left before the order data is final: see *Routing* and *Ordering from NCAB*.

## Why this FPGA and package

* The 35T has room for the prototype configuration: 8 inputs, 4 outputs, 32 FAs, 2 engines (Yosys estimate
  ~14 000 of 20 800 LUTs, 6 of 50 RAMB36). Its 1.8 Mbit of block RAM fits ~1 070 FAs with banked lists
  (fewer with the current RTL, which copies the lists per engine).
* **FTG256** (17 × 17 mm, 1.0 mm ball pitch, 170 I/O) can be routed on a standard 6-layer board without micro-vias.
  The 15T, 50T, 75T and 100T come in the same footprint. A 100T (63 400 LUTs, 4.9 Mbit) on the same board
  runs all 64 inputs: every input and output is already wired to the FPGA.

## Board overview

| Block | Parts | Notes |
|---|---|---|
| Power in | USB-C (5 V) **or** 2-pole screw terminal (5 V), SS34 Schottky OR-ing, 2 A PTC fuse, SMF5.0CA TVS, 100 µF + 10 µF | Either source; the diodes stop back-feeding. Expected draw at 20 MHz is well below what a USB port supplies (estimate; check with Xilinx XPE). |
| Regulators | 3 × TPS62130 (3 A buck, 2.5 MHz) with 2.2 µH shielded inductors | 1.0 V (VCCINT + VCCBRAM), 1.8 V (VCCAUX), 3.3 V (all VCCO banks and the rest of the board) |
| Sequencing | power-good chain: 1V0 good → enables 1V8 → good → enables 3V3 | The Xilinx order VCCINT → VCCBRAM → VCCAUX → VCCO. Soft start 3.3 nF on each. |
| Clean power | ferrite + local caps for the TCXO, the FT2232H PHY/PLL and the XADC supply; decoupling around the BGA (bottom side): 1V0 100 µF + 3 × 4.7 µF + 6 × 470 nF, 1V8 47 µF + 2 × 4.7 µF + 4 × 470 nF, 3V3 100 µF + 2 × 47 µF + 5 × 4.7 µF + 10 × 470 nF | Plane pairs: GND (In1) under the top layer, 1V0 / 1V8 split plane (In3) under the ball field, 3V3 plane (In4). |
| Clock | 20 MHz TCXO, HCMOS, ±2.5 ppm (ECS-TXO-3225MV-200) + SMA reference input (50 Ω, AC-coupled, squared by a 74LVC1G17) | Both on MRCC pins of bank 35; one MMCM each (see *Clock*). |
| Configuration | MT25QL128 128 Mbit quad-SPI flash, mode Master SPI (M = 001), PROG button, DONE LED | CFGBVS = 3.3 V. Vivado writes the `.mcs` through JTAG. |
| USB | FT2232H: channel A = JTAG, channel B = SPI host (MPSSE), 93LC56 EEPROM, USBLC6 ESD | Run Vivado's `program_ftdi -write -ftdi FT2232H ...` once; Vivado then sees the board as a cable. Channel B drives the matrix's SPI, UPDATE, SYNC and reset and reads IRQ (e.g. with pyftdi). |
| Inputs | 4 × 2x17 IDC headers, 16 inputs each (odd pins = signal, even pins = GND). Per input: 100 Ω series, 100 kΩ pull-down, 74LVC14 Schmitt inverter | Inputs accept 0–5 V logic; an open input reads 0. The RTL inverts back (`fin_n`). |
| Outputs | 1 × 2x17 IDC header, 16 outputs: 2 × 74LVC245 drivers + 33 Ω series | High-Z until the FPGA enables the drivers (pull-up on the enable). |
| Also | Xilinx 14-pin JTAG header (2 mm) for a Platform Cable; 2x6 SPI header for an external host; RESET button; 4-way DIP switch (DIP0 = reference select); LEDs: power, DONE, MMCM locked, IRQ, 4 user | Use either the USB or the headers, not both at once. |

Size 140 × 128 mm, 6 layers (F signal, In1 GND, In2 signal, In3 1V0/1V8, In4 3V3, B signal + decoupling),
1.6 mm. Rules: 0.1 mm track and space, vias 0.5/0.25 mm (power 0.6/0.3 mm), within standard 6-layer
capabilities. Net classes (`NET_CLASSES` in `board/design.py`, written to `fm_a7_board.kicad_pro`): Default 0.1 mm,
Power 0.3 mm, Wide 0.5 mm (5 V and the switch nodes; 0.5 mm so it fits the 0.5 mm pitch pins of the TPS62130),
USB 0.17 mm with 0.15 mm gap (90 Ω differential, see `board/stackup.py`). Changed 2026-12-13 from Power 0.4 /
Wide 0.8 mm, which could not enter the fine-pitch pins.

## Clock

The board has no fast oscillator: the TCXO runs at 20 MHz and the FPGA's MMCM makes the core clock
(`fm_top_a7.vhd`):

| Source | MMCM | Core clock |
|---|---|---|
| TCXO 20 MHz | × 40 → VCO 800 MHz, ÷ 40 | 20 MHz |
| External 10 MHz (SMA, DIP0 on) | × 60 → VCO 600 MHz, ÷ 30 | 20 MHz |

* **Stability:** the MMCM output is exactly reference × M / D, so the core clock has the TCXO's ±2.5 ppm (or the
  lab reference's accuracy). Every frequency the matrix measures or produces inherits that. The MMCM adds some
  jitter, which does not matter at gate times of 0.5 ms.
* **Heat:** the board has no 200 MHz trace and no fast oscillator. Most of the FPGA's power is set by the core
  clock frequency, not by the reference: at 20 MHz it is small. Raising the core clock raises the power.
* **20 MHz core clock** as on the ECP5 prototype, so the step formula is unchanged:
  `step = round(f × 2^48 / 20 000 000)`, `FULL_SCALE_DIV = 10` (K = 2 MHz). When Vivado timing shows room,
  raise it by changing the divider generics (VCO stays 600–1200 MHz) and `FULL_SCALE_DIV = core / 2 MHz`.
* The 10 MHz external reference is at the MMCM's lowest input frequency (10 MHz); 20 MHz or more also works
  (change `EXT_REF_NS`, `EXT_MULT`, `EXT_DIV`). Select the reference before reset: if the external reference
  disappears while it is selected, the core clock stops until it returns or the board is reset.

## Build the FPGA

```
vivado -mode batch -source build_a7.tcl     # -> build/fm_top_a7.bit, build/fm_top_a7.mcs, reports
```

`fm_board_a7.xdc` is generated from `board/design.py` (the same data as the schematic and the PCB), so the pins
cannot drift from the board. Not yet run in Vivado: the first run gives the real LUT count, timing and power.

## Connector pinout

| Header | Odd pins 1, 3, … 31 | Even pins, 33, 34 |
|---|---|---|
| J3 | fin 0–15 | GND |
| J4 | fin 16–31 | GND |
| J5 | fin 32–47 | GND |
| J6 | fin 48–63 | GND |
| J7 | fout 0–15 | GND |
| J8 (SMA) | external reference, 50 Ω, ≥ 1.5 Vpp sine or 3.3 V square | |
| J10 SPI | 1 SCLK, 3 CS_N, 5 IO0, 6 IO1, 7 IO2, 8 IO3, 9 UPDATE, 10 SYNC, 11 IRQ | 2, 4, 12 GND |

The ECP5 prototype's link ports keep their places: link RX port 0 on fin 5–7, link TX port 0 on fout 1–3.

## Files

| File | Purpose |
|---|---|
| `fm_top_a7.vhd` | board top level: 2 MMCMs + glitch-free clock switch, reset, input inversion, output enable, `fm_chip` with the prototype generics |
| `fm_board_a7.xdc` | pins, I/O standards, clocks, configuration settings (generated) |
| `build_a7.tcl` | Vivado batch build to bitstream and flash image |
| `board/design.py` | **the board in one file**: every part, value, MPN, footprint, net and position; FPGA ball assignment |
| `board/gen_sch.py`, `gen_pcb.py`, `gen_bom.py`, `gen_xdc.py`, `gen_pro.py` | generate the schematic, PCB, BOM, XDC and KiCad project from `design.py` |
| `board/check_sch.py`, `overlap.py`, `fill_drc.py` | checks: schematic netlist = design netlist, no overlapping parts, DRC summary |
| `board/make_all.sh` | runs everything (KiCad 7 with its Python module, `pip install sexpdata`) |
| `board/fm_a7_board.kicad_pro / .kicad_sch / .kicad_pcb` | KiCad 7 project (opens in KiCad 7 or later) |
| `board/fm_a7_board_schematic.pdf` | schematic as PDF (every pin carries its net label) |
| `board/fm_a7_board_bom.csv` | BOM: 55 lines, 234 parts, components ≈ USD 88 for one board |
| `board/pcb_top.png`, `pcb_bottom.png` | placement renders |
| `board/stackup.py` | proposed 6-layer stackup and the USB pair width for 90 Ω (IPC-2141 estimate) |
| `board/route.py`, `board/route/` | routing round trip: `export` writes `route/fm_a7_board.dsn` for Freerouting, `import` adds `route/fm_a7_board.ses` to the board (`make_all.sh` does this when the session exists) |
| `board/make_fab.sh`, `board/gen_fab.py` | manufacturing package: `fab/` (Gerber X2 + job file, Excellon PTH / NPTH + drill maps, IPC-D-356A netlist, `FAB_NOTES.pdf/.md`) and `assembly/` (BOM, pick-and-place, assembly drawings top / bottom, STEP); zipped as `fm_a7_board_fab.zip` and `fm_a7_board_assembly.zip` (`..._UNROUTED_preview` while the board has no tracks). `make_gerbers.sh` now calls it |
| `board/fm_a7_board_fab_UNROUTED_preview.zip`, `board/fm_a7_board_assembly_UNROUTED_preview.zip` | **preview only** (no tracks yet): shows the package that will go to the fab. `fm_a7_board_gerbers_UNROUTED_preview.zip` is the older preview and can be deleted |
| `board/make_step.py` | 3D export with `kicad-cli`: board + component bodies as `fm_a7_board.step`. Uses KiCad's 3D model library (`$KICAD7_3DMODEL_DIR` or a path argument) |
| `board/fm_a7_board.step` | STEP model (24 MB): the 140 × 128 × 1.6 mm board with all component bodies. z = 0 is the underside of the board; parts reach 2.6 mm below it (bottom-side capacitors) and 15.5 mm above it (the screw terminal). KiCad 7's library has no model for five footprints, so the export uses same-size stand-ins: FTG256 → generic 17 × 17 mm 1.0 mm BGA-256, TPS62130 VQFN-16 → QFN-16 3 × 3 mm, flash SOIC-8 5.23 mm → 5.275 mm, TCXO → 3.2 × 2.5 mm crystal body, 1812 fuse → 1812 resistor. The SMA (J8) has no body in the model |

The schematic is drawn as labelled pins (no wires): it is complete and its exported netlist is checked to equal
`design.py`, but for review a hand-drawn version per block would read better.

## Routing

The board is routed by Freerouting from a Specctra DSN that the scripts write, and the result (a session file)
is kept in the repo, so the routed board is still regenerated from `design.py`:

1. `make_all.sh` places the parts, adds the fiducials and the BGA fan-out, and writes `route/fm_a7_board.dsn`.
   * **BGA fan-out:** every FTG256 ball with a net has a locked dog-bone stub on F.Cu and a 0.5 / 0.25 mm via in the
     centre of the four balls around it, on the side away from the package centre (196 vias). Power and ground
     balls reach their planes through these vias; signal balls are routed from them on F, In2 or B.
   * The DSN carries the net classes (widths, clearances, vias) and the planes (In1 GND, In3 1V0 / 1V8, In4 3V3) as
     power layers, so the router connects supply pins with vias. The outer GND pours are left out and refilled after.
2. Route the DSN with Freerouting 2.x (free, Java 21). In its window: *File → Open* `route/fm_a7_board.dsn`,
   *Autorouter → Start*, wait for the optimiser, *File → Export Specctra Session File* as `route/fm_a7_board.ses`.
   Or headless: `java -jar freerouting-2.1.0.jar -de route/fm_a7_board.dsn -do route/fm_a7_board.ses -mp 100`.
3. `make_all.sh` again: it imports the session (tracks and vias), refills the pours and prints the DRC summary.
   Then `make_fab.sh` writes the order data.
4. Open the board in KiCad 8 or later, run DRC (with the net-class clearances of the project) and look at:
   the buck regulators (switch node and input loop short and wide), the USB pair (side by side, 0.15 mm gap, no
   stubs), the TCXO and reference clock (short, over GND), and that no GND plane on In1 is cut by rows of vias.

A session only fits the placement it was routed from: after moving a part, route again.

## Ordering from NCAB

NCAB sells bare boards (fabrication only), so the order has two parts: the PCB from NCAB and assembly at an
assembly house (BGA on top, decoupling on the bottom, X-ray of the BGA). Send NCAB `fm_a7_board_fab.zip`:

| In the fab package | What NCAB uses it for |
|---|---|
| `gerbers/*` (Gerber X2) + `fm_a7_board-job.gbrjob` | copper L1–L6, mask, silkscreen, paste, outline |
| `drill/*-PTH.drl`, `*-NPTH.drl`, drill maps | plated and non-plated holes (incl. USB-C slots) |
| `fm_a7_board.ipc` | IPC-D-356A netlist for the electrical test (NCAB asks for it with the Gerbers) |
| `FAB_NOTES.pdf` | 6 layers 1.6 mm, FR-4 Tg 170, ENIG, 35 µm copper, mask and silk both sides, IPC class 2, proposed stackup, **USB_DP/USB_DN 90 Ω differential on L1 over L2** (NCAB sets the final width), min. track/space 0.1 mm, vias 0.5/0.25 mm, 0.2 mm thermal vias in the TPS62130 pads |

Ask NCAB for: their 6-layer 1.6 mm stackup and the USB pair width they will use (then set `USB_PAIR` in
`design.py` and regenerate), the DFM report, and whether they deliver single boards or an assembly array (the
array, rails and tooling holes must match what the assembly house wants). The assembly house gets
`fm_a7_board_assembly.zip` (BOM, pick-and-place, assembly drawings, STEP) and the paste Gerbers for the stencil.

## Checks done

* Schematic netlist (exported by KiCad) is identical to the design netlist: 342 nets.
* No net with a single pin; every FPGA power, ground, configuration and XADC pin is tied.
* No overlapping footprints; DRC on the placed board shows only the unrouted connections (499), silkscreen
  overlaps and the zone warnings that routing removes.
* The top level elaborates with GHDL (against a stub of the Xilinx primitives).

## Manufacturing readiness (2026-12-13)

**Not ready to order.** Routing is the last step for the data; review and the Vivado run should come before the order. Status of each item a fab and an assembly house need
(updated 2026-12-13, later the same day):

| Item | State |
|---|---|
| Schematic | done, generated; its netlist is checked equal to `design.py`. Not reviewed by a second person |
| BOM | done: MPNs, manufacturers, footprints, prices (5 looked up, rest estimates). Missing: the assembly house's own part numbers (e.g. LCSC codes for JLCPCB) and alternates |
| Placement | done, no overlapping parts |
| **Routing** | **missing: the Freerouting run.** BGA fan-out done (196 dog-bone vias), DSN written (`board/route/fm_a7_board.dsn`), session import scripted (`route.py`). See *Routing* |
| Stackup / impedance | proposed in `board/stackup.py` and `FAB_NOTES.pdf`; USB D+/D− in net class USB (0.17 mm, 0.15 mm gap, ~90 Ω estimate) with 90 Ω ±10 % asked of the fab. Still to do: NCAB's stackup and pair width back into `USB_PAIR`. Freerouting does not route pairs coupled: check the pair after routing and redraw it side by side if needed (~22 mm long) |
| Fiducials | done (2026-12-13): 3 global per side in an L, 2 at the BGA on top (`FIDUCIALS` in `design.py`) |
| Gerbers, drills, netlist | done as a pipeline (`board/make_fab.sh`): Gerber X2 + job file, Excellon PTH/NPTH, drill maps, IPC-D-356A. Current zips are previews without tracks |
| Pick-and-place | generated; check rotations against the assembler's conventions |
| Fab notes | done: `fab/FAB_NOTES.pdf` / `.md`, generated from the board (size, holes, vias, stackup, impedance, finish, class 2, electrical test) |
| DRC / ERC | placed board: only unrouted connections and cosmetic warnings. Run DRC and ERC in KiCad 8+ after routing |
| Footprint check | check USB-C (GCT USB4105) and SMA (Amphenol 132289) against the bought parts |
| Decoupling | at or above the usual values; compare line by line with UG483 (XC7A35T, FTG256) |
| STEP model | done (5 stand-in bodies, no SMA body) |
| FPGA build | Vivado not run yet: first run gives pin DRC, utilization, timing at 20 MHz, power |
| Host software | done: `fmtool -t ftdi` loads netlists over FT2232H channel B (profile `a7` matches the default build); checked against the simulator and the RTL, not yet on a board. See `src/tools/frequency_matrix/README.md` |

Not included in the BOM: PCB fabrication and assembly (6 layers, 140 × 128 mm, one BGA).
