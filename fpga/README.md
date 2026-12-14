# FPGA development

FPGA builds and boards for the frequency matrix chip. They all use the chip RTL in `../src/matrix/rtl` unchanged,
with smaller generics (register map and testbenches: [`src/matrix/README.md`](../src/matrix/README.md)).

| Folder | Content |
|---|---|
| [`artix7/`](artix7/README.md) | Artix-7 35T test board: top level, generated XDC, Vivado build script, and `board/` (KiCad project generated from `board/design.py`, BOM, manufacturing package, STEP). **The chosen test board.** |
| [`ecp5/`](ecp5/README.md) | Lattice ECP5-45F prototype build with the open-source tools (GHDL + Yosys + nextpnr); pins still to fill in |
| `syn/` | open-source synthesis of the prototype size (`proto_ecp5.ys`, `proto_xc7.ys`) and `fpga_capacity.py` (block RAM → FAs per FPGA) |

```
cd fpga
yosys -m ghdl syn/proto_ecp5.ys        # or syn/proto_xc7.ys; the --PREFIX path in them is for Ubuntu's GHDL package
python3 syn/fpga_capacity.py           # FAs per device from block RAM
artix7/                                # vivado -mode batch -source build_a7.tcl
ecp5/build.sh [package]                # bitstream with the open-source tools
```

The PC side (load a netlist over SPI, simulator, training) is `src/tools/frequency_matrix/`: the Artix-7 board is
target `fmtool -t ftdi` with profile `a7`, the ECP5 build profile `ecp5`.
