# Frequency matrix prototype: Lattice ECP5-45F

A small version of the chip for tests on an FPGA board: **8 inputs, 4 outputs, 32 FAs, 2 engines,
one value-link port each way**. It uses the same RTL as the chip (`../../src/matrix/rtl`); only the generics differ.

## Files

| File | Purpose |
|---|---|
| `fm_top_ecp5.vhd` | Board top level: PLL, reset, `fm_chip` with the prototype generics, tristate outputs and bidirectional SPI data lines, two LEDs |
| `pll_25_20.v` | ECP5 PLL, 25 MHz board oscillator → 20 MHz core clock (generated with `ecppll -i 25 -o 20`) |
| `board.lpf` | Pin constraints. **Fill in the pin sites of your board** (from its schematic or reference .lpf) |
| `build.sh` | Synthesis, place and route, bitstream: `./build.sh [package]` → `fm_top_ecp5.bit` |
| `../../src/matrix/rtl/*.vhd` | The chip RTL (9 files) |

Tools (all open source): GHDL, Yosys with the GHDL plugin, nextpnr-ecp5, Project Trellis (`ecppack`),
and a programmer such as openFPGALoader. On Ubuntu: `apt install ghdl yosys yosys-plugin-ghdl nextpnr-ecp5 fpga-trellis`.

## Clock and frequencies

- Core clock 20 MHz (the current RTL reaches ~27 MHz on the ECP5; the chip design's 200 MHz needs a pipelined front end).
- `FULL_SCALE_DIV = 10`, so the full scale is still **K = 2 MHz**.
- All frequency values written over SPI (C1–C8) and read back are steps of the 20 MHz clock:
  **step = round(f × 2^48 / 20 000 000)**, f = step × 20 000 000 / 2^48 (resolution 0.07 µHz).
- Gate times and timeouts are in core clocks: 0.5 ms = 10 000.
- Input timing resolution is 50 ns: about 100 ppm at a 0.5 ms gate (the chip at 200 MHz: 10 ppm).

## Pins

| Signal | Direction | Notes |
|---|---|---|
| `clk_25mhz` | in | board oscillator |
| `btn_rst_n` | in | reset button, low = reset (pull-up) |
| `fin[7:0]` | in | frequency inputs, 3.3 V. `fin[5..7]` are link RX port 0 when enabled |
| `fout[3:0]` | out | frequency outputs, high-Z after reset. `fout[1..3]` are link TX port 0 when enabled |
| `spi_sclk`, `spi_cs_n`, `spi_io[3:0]` | in / in / inout | configuration (SPI mode 0; IO0 = MOSI, IO1 = MISO; quad mode optional). **SCLK ≤ 1.25 MHz** (core clock / 16) |
| `update`, `sync` | in | commit pulse and SYNC (optional; pulled low) |
| `irq` | out | interrupt (loop / link error, per IRQ mask) |
| `led[1:0]` | out | 0: PLL locked, 1: IRQ |

The configuration is written from a PC through a USB-to-SPI adapter (3.3 V), or from a microcontroller.
The register map is in `../../src/matrix/README.md`.

## Build

```
./build.sh               # CABGA381 package (default)
./build.sh CABGA256      # another package of the 45F
```

Without LOCATE lines in `board.lpf` the build is a trial (nextpnr places the pins itself).

## Trial build result (2026-12-10, no pin constraints, LFE5U-45F CABGA381)

| Resource | Used |
|---|---|
| logic (LUT4 / carry) | 30 800 of 43 800 (70 %) |
| flip-flops | ~7 000 of 43 800 |
| block RAM (DP16KD) | 12 of 108 |
| multipliers | 4 of 72 |
| PLL | 1 |
| maximum core clock | **25.8 MHz, passes at 20 MHz** |

The bitstream (`fm_top_ecp5.bit`, 650 kB compressed) was produced. It has not been run on a board.
