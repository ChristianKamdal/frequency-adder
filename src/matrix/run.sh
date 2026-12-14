#!/bin/bash
# Analyse, elaborate and run the testbenches with GHDL (VHDL-2008).
set -e
W=work_ghdl; mkdir -p $W
SRC="rtl/fm_pkg.vhd rtl/fm_ram.vhd rtl/fm_link_tx.vhd rtl/fm_link_rx.vhd rtl/fm_core.vhd rtl/fm_spi.vhd rtl/fm_clock_unit.vhd rtl/fm_tdc_stub.vhd rtl/fm_chip.vhd"
TB="tb/fm_tb_pkg.vhd tb/tb_fm_examples.vhd tb/tb_fm_link.vhd tb/tb_fm_random.vhd tb/tb_fm_features.vhd"
ghdl -a --std=08 --workdir=$W $SRC $TB
for t in ${@:-tb_fm_examples tb_fm_link tb_fm_features}; do
  echo "=== $t ==="
  ghdl -e --std=08 --workdir=$W $t
  ghdl -r --std=08 --workdir=$W $t --ieee-asserts=disable-at-0 --stop-time=20ms
done
