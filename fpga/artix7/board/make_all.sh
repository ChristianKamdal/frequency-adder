#!/bin/bash
# Regenerate schematic, PCB, BOM, pin constraints and project from design.py.
# Needs KiCad 7 (pcbnew Python module, kicad-cli) and python3-sexpdata. Ubuntu: apt install kicad; pip install sexpdata
set -e
cd "$(dirname "$0")"
PY=${PY:-/usr/bin/python3}          # the Python that has the pcbnew module
$PY design.py
$PY gen_sch.py
kicad-cli sch export netlist -o sch.net fm_a7_board.kicad_sch > /dev/null
$PY check_sch.py                    # schematic netlist == design.py netlist
kicad-cli sch export pdf -o fm_a7_board_schematic.pdf fm_a7_board.kicad_sch > /dev/null
$PY gen_pcb.py
if [ -f route/fm_a7_board.ses ]; then $PY route.py import; else $PY route.py export; echo "not routed: route route/fm_a7_board.dsn (README, Routing)"; fi
$PY overlap.py fm_a7_board.kicad_pcb
$PY fill_drc.py
$PY gen_bom.py
$PY gen_xdc.py
$PY gen_pro.py
