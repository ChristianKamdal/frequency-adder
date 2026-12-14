# Build the frequency matrix for the Artix-7 35T test board with Vivado (non-project mode).
#   vivado -mode batch -source build_a7.tcl
# Outputs in ./build: fm_top_a7.bit (JTAG), fm_top_a7.mcs (flash), utilization and timing reports.
# For a 100T in the same footprint: change PART and raise N_IN / N_OUT / M_FA in fm_top_a7.vhd.
set PART xc7a35tftg256-1
set here [file normalize [file dirname [info script]]]
set src  [file normalize $here/../../src/matrix/rtl]
file mkdir $here/build
cd $here/build

foreach f {fm_pkg fm_ram fm_link_tx fm_link_rx fm_core fm_spi fm_clock_unit fm_tdc_stub fm_chip} {
  read_vhdl -vhdl2008 $src/$f.vhd
}
read_vhdl -vhdl2008 $here/fm_top_a7.vhd
read_xdc $here/fm_board_a7.xdc

synth_design -top fm_top_a7 -part $PART
opt_design
place_design
phys_opt_design
route_design
report_utilization    -file utilization.rpt
report_timing_summary -file timing.rpt
report_power          -file power.rpt
write_bitstream -force fm_top_a7.bit
# 128 Mbit (16 MB) MT25QL128 in quad mode
write_cfgmem -force -format mcs -size 16 -interface SPIx4 -loadbit "up 0x0 fm_top_a7.bit" fm_top_a7.mcs
puts "done: [pwd]/fm_top_a7.bit and fm_top_a7.mcs"
