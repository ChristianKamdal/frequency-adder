#!/bin/bash
# Manufacturing package for fm_a7_board (2026-12-13). Needs KiCad 7+ (kicad-cli, pcbnew Python), reportlab.
#   fab/       -> PCB fabrication (NCAB or any fab): Gerber X2 + job file, Excellon drills (PTH / NPTH) + drill map,
#                 IPC-D-356A netlist, fabrication notes (stackup, impedance, finish) as PDF and Markdown
#   assembly/  -> assembly house: BOM, pick-and-place (both sides), assembly drawings top / bottom (PDF)
# Zips: fm_a7_board_fab.zip and fm_a7_board_assembly.zip. If the board has no routed tracks the zips are
# named ..._UNROUTED_preview: do not order those.
set -e
cd "$(dirname "$0")"
PY=${PY:-/usr/bin/python3}
PCB=fm_a7_board.kicad_pcb
rm -rf fab assembly && mkdir -p fab/gerbers fab/drill assembly

# copper, mask, silk, paste, outline. X2 attributes on, netlist attributes on, job file written by KiCad.
LAYERS=F.Cu,In1.Cu,In2.Cu,In3.Cu,In4.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts
kicad-cli pcb export gerbers --layers $LAYERS --subtract-soldermask --exclude-value -o fab/gerbers/ $PCB > /dev/null
kicad-cli pcb export drill --format excellon --excellon-units mm --excellon-separate-th --excellon-oval-format alternate \
  --generate-map --map-format pdf -o fab/drill/ $PCB > /dev/null
kicad-cli pcb export pos --format csv --units mm --side both -o assembly/fm_a7_board-pos.csv $PCB > /dev/null
kicad-cli pcb export pdf --layers F.Fab,F.SilkS,Edge.Cuts --exclude-value --include-border-title \
  -o assembly/fm_a7_board-assembly-top.pdf $PCB > /dev/null
kicad-cli pcb export pdf --layers B.Fab,B.SilkS,Edge.Cuts --exclude-value --include-border-title --mirror \
  -o assembly/fm_a7_board-assembly-bottom.pdf $PCB > /dev/null
cp fm_a7_board_bom.csv assembly/
[ -f fm_a7_board.step ] && cp fm_a7_board.step assembly/
$PY gen_fab.py          # IPC-D-356A netlist, fab notes (md + pdf), checks, README of the package

TRACKS=$(grep -c "^\s*(segment\|^\s*(arc " $PCB || true)
if [ "$TRACKS" -lt 1000 ]; then SUF=_UNROUTED_preview; echo "WARNING: board not routed ($TRACKS segments) - preview only, not for ordering"
else SUF=; fi
rm -f fm_a7_board_fab*.zip fm_a7_board_assembly*.zip
(cd fab && zip -qr ../fm_a7_board_fab$SUF.zip .)
(cd assembly && zip -qr ../fm_a7_board_assembly$SUF.zip .)
echo "-> fm_a7_board_fab$SUF.zip, fm_a7_board_assembly$SUF.zip ($TRACKS track segments)"
