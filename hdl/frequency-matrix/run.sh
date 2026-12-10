#!/bin/bash
# Analyse, elaborate and run the testbenches with GHDL (VHDL-2008).
set -e
W=work_ghdl; mkdir -p $W
SRC="src/fm_pkg.vhd src/fm_ram.vhd src/fm_link_tx.vhd src/fm_link_rx.vhd src/fm_core.vhd src/fm_spi.vhd src/fm_clock_unit.vhd src/fm_tdc_stub.vhd src/fm_chip.vhd"
TB="tb/fm_tb_pkg.vhd tb/tb_fm_examples.vhd tb/tb_fm_link.vhd tb/tb_fm_random.vhd tb/tb_fm_features.vhd"
ghdl -a --std=08 --workdir=$W $SRC $TB
for t in ${@:-tb_fm_examples tb_fm_link tb_fm_features}; do
  echo "=== $t ==="
  ghdl -e --std=08 --workdir=$W $t
  ghdl -r --std=08 --workdir=$W $t --ieee-asserts=disable-at-0 --stop-time=20ms
done
