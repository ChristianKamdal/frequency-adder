"""Fill the zones, write drc.rpt and print a summary by violation type."""
import collections, re, pcbnew
b = pcbnew.LoadBoard('fm_a7_board.kicad_pcb')
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
b.Save('fm_a7_board.kicad_pcb')
pcbnew.WriteDRCReport(b, 'drc.rpt', pcbnew.EDA_UNITS_MILLIMETRES, True)
c = collections.Counter(re.sub(r'\(.*', '', l).strip() for l in open('drc.rpt') if l.startswith('['))
for k, v in c.most_common():
    if 'lib_footprint_issues' not in k:
        print(f'{v:5d} {k}')
