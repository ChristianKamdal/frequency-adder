#!/bin/bash
# Build the frequency matrix prototype for a Lattice ECP5-45F with the open-source tools:
#   GHDL + Yosys (ghdl plugin) -> nextpnr-ecp5 -> ecppack -> fm_top_ecp5.bit
# Usage: ./build.sh [package]          (default CABGA381; e.g. CABGA256 or CSFBGA285 for other boards)
# Program (example): openFPGALoader -b <board> fm_top_ecp5.bit
set -e
cd "$(dirname "$0")"
PKG=${1:-CABGA381}
R=../../src/matrix/rtl
SRC="$R/fm_pkg.vhd $R/fm_ram.vhd $R/fm_link_tx.vhd $R/fm_link_rx.vhd $R/fm_core.vhd \
     $R/fm_spi.vhd $R/fm_clock_unit.vhd $R/fm_tdc_stub.vhd $R/fm_chip.vhd fm_top_ecp5.vhd"
# GHDL library path: Ubuntu's mcode package needs --PREFIX; other installs usually do not
PREFIX=""
[ -d /usr/lib/ghdl/mcode/vhdl ] && PREFIX="--PREFIX=/usr/lib/ghdl/mcode/vhdl"

yosys -m ghdl -q -l synth.log -p "
  read_verilog pll_25_20.v;
  ghdl $PREFIX --std=08 $SRC -e fm_top_ecp5;
  synth_ecp5 -top fm_top_ecp5 -json fm_top_ecp5.json"
EXTRA=""
if ! grep -q '^LOCATE' board.lpf; then
  echo "board.lpf has no LOCATE lines: trial build with pins placed by nextpnr (not for a real board)"
  EXTRA="--lpf-allow-unconstrained"
fi
nextpnr-ecp5 --45k --package "$PKG" --lpf board.lpf $EXTRA --json fm_top_ecp5.json \
  --textcfg fm_top_ecp5.config --log pnr.log
ecppack --compress fm_top_ecp5.config fm_top_ecp5.bit
grep -E "TRELLIS_COMB|DP16KD|Max frequency" pnr.log | tail -4
echo "bitstream: $(pwd)/fm_top_ecp5.bit"
