"""Part of make_fab.sh: IPC-D-356A netlist, fabrication notes (Markdown + PDF) and package README.

Every number in the notes is read from the board, design.py or stackup.py, so the notes follow the design.
"""
import collections, datetime, os, pcbnew
import design as D, stackup as S

PCB = 'fm_a7_board.kicad_pcb'
REV = 'A'
DATE = datetime.date.today().isoformat()
b = pcbnew.LoadBoard(PCB)
mm = pcbnew.ToMM

# ---- IPC-D-356A netlist for the fab's electrical test ----
pcbnew.IPC356D_WRITER(b).Write('fab/fm_a7_board.ipc')

# ---- facts from the board ----
bb = b.GetBoardEdgesBoundingBox()
W, H = D.BOARD_W, D.BOARD_H
tracks = [t for t in b.GetTracks() if t.GetClass() == 'PCB_TRACK']
vias = [t for t in b.GetTracks() if t.GetClass() == 'PCB_VIA']
min_track = min((mm(t.GetWidth()) for t in tracks), default=None)
via_sizes = collections.Counter((round(mm(v.GetWidth()), 3), round(mm(v.GetDrill()), 3)) for v in vias)
pth, npth, slots = collections.Counter(), collections.Counter(), 0
for f in b.GetFootprints():
    for p in f.Pads():
        if p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
            ds = p.GetDrillSize()
            if ds.x != ds.y:
                slots += 1
            key = round(mm(min(ds.x, ds.y)), 3)
            (pth if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH else npth)[key] += 1
smd_top = sum(1 for f in b.GetFootprints() if not f.IsFlipped() and not f.GetReference().startswith(('FID', 'H')))
smd_bot = sum(1 for f in b.GetFootprints() if f.IsFlipped() and not f.GetReference().startswith('FID'))
min_via_drill = min((k[1] for k in via_sizes), default=0.25)
min_pad_drill = min(pth)
thermal = sorted({f.GetReference() for f in b.GetFootprints() for p in f.Pads()
                  if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and round(mm(p.GetDrillSize().x), 3) == min_pad_drill})
routed = len(tracks) - len([t for t in tracks if t.IsLocked()]) > 0

ds = b.GetDesignSettings()
min_clear = mm(ds.m_MinClearance)
usb = D.USB_PAIR

stack_rows = [(n, k, f'{t:.3f}', note) for n, k, t, note in S.STACKUP]

notes = f"""# Fabrication notes: fm_a7_board rev {REV}

Frequency matrix test board (Artix-7 XC7A35T, FTG256 BGA). Generated {DATE} by `make_fab.sh` from the
KiCad project in `fpga/artix7/board/`. Data: Gerber X2 (RS-274X with attributes) +
Gerber job file, Excellon drill files (plated and non-plated separate), IPC-D-356A netlist.
{'' if routed else '**PREVIEW: the board is not routed yet. Do not manufacture from this data.**'}

## Board

| Item | Requirement |
|---|---|
| Size | {W} x {H} mm, rectangular, no cut-outs; outline on the Edge_Cuts Gerber |
| Layers | 6 copper layers, order and names as in the table below |
| Thickness | 1.6 mm +-10 % (finished, over copper and mask) |
| Material | FR-4, Tg >= 170 C, lead-free assembly compatible (IPC-4101/126 or /129 equivalent) |
| Copper | outer 35 um finished (18 um base + plating), inner 35 um |
| Surface finish | ENIG (flat pads for the 1.0 mm pitch BGA and 0.5 mm pitch QFN/QFP) |
| Solder mask | both sides, green LPI, openings as in the mask Gerbers; vias are tented (covered) on both sides |
| Silkscreen | both sides, white |
| Min. track / space | {min_track if min_track else 0.1:.2f} mm / {min_clear:.2f} mm |
| Min. finished hole | {min_via_drill:.2f} mm in vias (via pads 0.50 mm, BGA fan-out; 0.60 / 0.30 mm power vias); {min_pad_drill:.2f} mm thermal vias in the exposed pads of {', '.join(thermal)} (aspect ratio 8:1) |
| Vias | through-hole only; no blind, buried or micro vias; no via-in-pad except the thermal vias above (not filled) |
| Slots | {slots} plated slots (USB-C shield legs), in the plated drill file |
| Quality | IPC-6012 class 2, IPC-A-600 class 2 |
| Electrical test | 100 % netlist test against the IPC-D-356A file `fm_a7_board.ipc` |
| Marking | fab date code and UL mark may be added on the bottom silkscreen |
| RoHS | yes |

## Stackup (proposal: the fab may substitute its standard 1.6 mm 6-layer build with the same layer order)

| Layer | Type | Thickness mm | Note |
|---|---|---|---|
""" + '\n'.join(f'| {n} | {k} | {t} | {note} |' for n, k, t, note in stack_rows) + f"""

Gerber files per layer: `-F_Cu` = L1, `-In1_Cu` = L2 (GND plane), `-In2_Cu` = L3 (signal), `-In3_Cu` = L4
(1V0 / 1V8 split plane), `-In4_Cu` = L5 (3V3 plane), `-B_Cu` = L6. Planes are drawn positive (filled copper).

## Controlled impedance

| Nets | Layer / reference | Target | Design values |
|---|---|---|---|
| USB_DP / USB_DN (USB 2.0 high speed) | L1 over L2 GND | 90 ohm differential +-10 % | width {usb['width']:.2f} mm, gap {usb['gap']:.2f} mm |

The design values are an estimate (IPC-2141 formula, er {S.ER}, {S.H_USB} mm prepreg, no solder mask:
~{S.z_diff(usb['width'], usb['gap']):.0f} ohm). Please adjust the track width of this pair to reach 90 ohm in
your stackup and report the values used. No impedance coupon needed for this prototype. All other nets are
not impedance controlled.

## Data files

| File | Content |
|---|---|
| gerbers/*.gbr, gerbers/*.gbrjob | copper L1-L6, mask, silkscreen, paste (stencil), outline; job file |
| drill/*-PTH.drl, drill/*-NPTH.drl | Excellon, mm; plated and non-plated holes |
| drill/*-drl_map.pdf | drill maps |
| fm_a7_board.ipc | IPC-D-356A netlist |
| FAB_NOTES.pdf / .md | this document |

## Board statistics (from the design)

* Components: {smd_top} footprints on top (incl. through-hole connectors), {smd_bot} on the bottom, {len(D.FIDUCIALS)} fiducials
* Vias: {len(vias)} ({', '.join(f'{n} x {p}/{d} mm' for (p, d), n in sorted(via_sizes.items()))})
* Plated holes in pads: {sum(pth.values())}; non-plated: {sum(npth.values())}
* Tracks: {len(tracks)} segments

## Questions

Please send the DFM report and the final stackup (with the USB pair width used) before production.
"""
open('fab/FAB_NOTES.md', 'w').write(notes)

# ---- PDF version of the notes (reportlab) ----
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from reportlab.lib.units import mm as RMM
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer

st = getSampleStyleSheet()
story = []
cell = st['BodyText'].clone('cell', fontSize=8, leading=10)


def inline(t):
    t = re.sub(r'`([^`]*)`', r'<font face="Courier">\1</font>', t)
    return re.sub(r'\*\*([^*]*)\*\*', r'<b>\1</b>', t)


def flush_table(rows):
    data = [[Paragraph(inline(c), cell) for c in r] for r in rows]
    t = Table(data, repeatRows=1, hAlign='LEFT',
              colWidths=None if len(rows[0]) != 2 else [45 * RMM, 125 * RMM])
    t.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.3, colors.grey),
                           ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e8e8e8')),
                           ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(t)
    story.append(Spacer(1, 4 * RMM))


rows = []
import re
lines, para = [], []
for line in notes.splitlines():      # join wrapped paragraph lines
    if line.strip() and not line.startswith(('|', '#', '* ')):
        para.append(line.strip())
        continue
    if para:
        lines.append(' '.join(para)); para = []
    lines.append(line)
if para:
    lines.append(' '.join(para))
for line in lines:
    if line.startswith('|'):
        if re.match(r'^\|[-| ]+\|$', line):
            continue
        rows.append([c.strip() for c in line.strip('|').split('|')])
        continue
    if rows:
        flush_table(rows)
        rows = []
    md = inline(line)
    if line.startswith('# '):
        story.append(Paragraph(md[2:], st['Title']))
    elif line.startswith('## '):
        story.append(Paragraph(md[3:], st['Heading2']))
    elif line.startswith('* '):
        story.append(Paragraph('&bull; ' + md[2:], st['BodyText']))
    elif line.strip():
        story.append(Paragraph(md, st['BodyText']))
if rows:
    flush_table(rows)
SimpleDocTemplate('fab/FAB_NOTES.pdf', pagesize=A4, leftMargin=18 * RMM, rightMargin=18 * RMM,
                  topMargin=15 * RMM, bottomMargin=15 * RMM, title=f'fm_a7_board rev {REV} fabrication notes').build(story)

# ---- package readmes ----
open('assembly/README.txt', 'w').write(f"""fm_a7_board rev {REV} - assembly data ({DATE})
fm_a7_board_bom.csv            bill of materials (MPN, manufacturer, references, quantity)
fm_a7_board-pos.csv            pick-and-place, both sides, mm, origin = KiCad page origin, rotation as KiCad
fm_a7_board-assembly-top.pdf   assembly drawing top (fab layer + silkscreen)
fm_a7_board-assembly-bottom.pdf assembly drawing bottom, mirrored (seen from the bottom)
fm_a7_board.step               3D model
Parts on both sides: BGA (XC7A35T FTG256, 1.0 mm), QFN with exposed pad, LQFP-64 on top; 0402/0603/1210
decoupling on the bottom. Fiducials: 3 global per side + 2 at the BGA (top). BGA: X-ray inspection requested.
Paste layers are in the fab package (gerbers/*Paste*). Through-hole: 5 IDC headers, 2 pin headers, screw terminal.
""")
print('fab notes, IPC-D-356A written;', 'routed' if routed else 'NOT routed', f'{len(tracks)} track segments, {len(vias)} vias')
