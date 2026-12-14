"""Build fm_a7_board.kicad_pcb from design.py: 6 layers, footprints placed, nets, planes.
Run with the system python that has pcbnew:  /usr/bin/python3 gen_pcb.py [out.kicad_pcb]
"""
import sys, pcbnew
import design as D

OUT = sys.argv[1] if len(sys.argv) > 1 else 'fm_a7_board.kicad_pcb'
import os
FPLIB = os.environ.get('KICAD7_FOOTPRINT_DIR', '/usr/share/kicad/footprints').rstrip('/') + '/'
mm = pcbnew.FromMM

b = pcbnew.BOARD()
b.SetCopperLayerCount(6)
ds = b.GetDesignSettings()
ds.SetBoardThickness(mm(1.6))
# JLCPCB 6-layer capabilities (2026): 0.09 mm track/space, 0.15 mm via drill; we stay above them
ds.m_TrackMinWidth = mm(0.1)
ds.m_MinClearance = mm(0.1)
ds.m_ViasMinSize = mm(0.45)
ds.m_MinThroughDrill = mm(0.2)
ds.m_HoleClearance = mm(0.18)   # the GCT USB4105 library footprint itself has 0.19 mm
ds.m_CopperEdgeClearance = mm(0.3)
nc = ds.m_NetSettings.m_DefaultNetClass
nc.SetTrackWidth(mm(0.1))
nc.SetClearance(mm(0.1))
nc.SetViaDiameter(mm(0.45))
nc.SetViaDrill(mm(0.25))

# layer roles: signal F / In2 / B; planes In1 (GND), In3 (1V0/1V8), In4 (3V3/5V)
names = {pcbnew.F_Cu: 'F.Cu', pcbnew.In1_Cu: 'In1.GND', pcbnew.In2_Cu: 'In2.Sig', pcbnew.In3_Cu: 'In3.PwrCore',
         pcbnew.In4_Cu: 'In4.Pwr3V3', pcbnew.B_Cu: 'B.Cu'}
for lid, n in names.items():
    b.SetLayerName(lid, n)
for lid in (pcbnew.In1_Cu, pcbnew.In3_Cu, pcbnew.In4_Cu):
    b.SetLayerType(lid, pcbnew.LT_POWER)

# nets
netcodes = {}
for n in sorted(D.nets()):
    ni = pcbnew.NETINFO_ITEM(b, n)
    b.Add(ni)
    netcodes[n] = ni

# net classes from design.NET_CLASSES (KiCad 7 keeps the assignment in the .kicad_pro: gen_pro.py)
for cname, c in D.NET_CLASSES.items():
    if cname == 'Default':
        continue
    k = pcbnew.NETCLASS(cname)
    k.SetTrackWidth(mm(c['track'])); k.SetClearance(mm(c['clearance']))
    k.SetViaDiameter(mm(c['via'])); k.SetViaDrill(mm(c['drill']))
    if 'diff_gap' in c:
        k.SetDiffPairWidth(mm(c['track'])); k.SetDiffPairGap(mm(c['diff_gap']))
    ds.m_NetSettings.m_NetClasses[cname] = k
    for n in c['nets']:
        if n in netcodes:
            netcodes[n].SetNetClass(k)

# footprints
for p in D.PARTS:
    lib, name = p['fp'].split(':')
    fp = pcbnew.FootprintLoad(FPLIB + lib + '.pretty', name)
    if fp is None:
        raise SystemExit('missing footprint ' + p['fp'])
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(p['ref'])
    fp.SetValue(p['value'])
    b.Add(fp)
    for pad in fp.Pads():
        net = p['conns'].get(pad.GetNumber(), None)
        if net:
            pad.SetNet(netcodes[net])
    fp.SetOrientationDegrees(p['rot'])
    if p['side'] == 'B':
        fp.Flip(fp.GetPosition(), False)
    # place so that the pad bounding box centre lands on pos
    bb = fp.GetBoundingBox(False, False)
    cx, cy = bb.GetCenter().x, bb.GetCenter().y
    px, py = mm(p['pos'][0]), mm(p['pos'][1])
    fp.Move(pcbnew.VECTOR2I(px - cx, py - cy))
    # keep silkscreen reference small
    fp.Reference().SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
    fp.Reference().SetTextThickness(mm(0.12))
    fp.Value().SetVisible(False)


# ---- legalise: push small parts out of each other's way (connectors / ICs stay where design.py put them)
FIXED = ('J', 'H', 'U', 'L', 'SW', 'X', 'Y', 'F')
def is_fixed(f):
    r = f.GetReference()
    pre = ''.join(ch for ch in r if ch.isalpha())
    return pre in FIXED or (pre == 'D' and f.GetValue() in ('SS34',))
def box(f):
    bb = f.GetBoundingBox(False, False)
    return [pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom())]
fps = list(b.GetFootprints())
for it in range(400):
    moved = 0
    for i, a in enumerate(fps):
        for c in fps[i + 1:]:
            if a.IsFlipped() != c.IsFlipped():
                continue
            A, B = box(a), box(c)
            ox = min(A[2], B[2]) - max(A[0], B[0]); oy = min(A[3], B[3]) - max(A[1], B[1])
            if ox <= 0.0 or oy <= 0.0:
                continue
            fa, fc = is_fixed(a), is_fixed(c)
            if fa and fc:
                continue
            movers = [x for x in (a, c) if not is_fixed(x)]
            dx = (A[0] + A[2] - B[0] - B[2]) / 2; dy = (A[1] + A[3] - B[1] - B[3]) / 2
            if ox < oy:
                d = (ox + 0.25) / len(movers); vec = (1 if dx >= 0 else -1, 0)
            else:
                d = (oy + 0.25) / len(movers); vec = (0, 1 if dy >= 0 else -1)
            for x in movers:
                sgn = 1 if x is a else -1
                x.Move(pcbnew.VECTOR2I(mm(vec[0] * d * sgn), mm(vec[1] * d * sgn)))
            moved += 1
    for f in fps:   # keep inside the board
        A = box(f)
        if is_fixed(f): continue
        mx = max(0, 0.5 - A[0]) - max(0, A[2] - (D.BOARD_W - 0.5))
        my = max(0, 0.5 - A[1]) - max(0, A[3] - (D.BOARD_H - 0.5))
        if mx or my:
            f.Move(pcbnew.VECTOR2I(mm(mx), mm(my)))
    if not moved:
        break
print('legalise iterations', it, 'last moves', moved)

# ---- fiducials (PCB only) ----
for k, (side, (x, y)) in enumerate(D.FIDUCIALS, start=1):
    lib, name = D.FIDUCIAL_FP.split(':')
    fp = pcbnew.FootprintLoad(FPLIB + lib + '.pretty', name)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(f'FID{k}'); fp.SetValue('Fiducial')
    fp.Reference().SetVisible(False); fp.Value().SetVisible(False)
    fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_EXCLUDE_FROM_BOM)
    b.Add(fp)
    if side == 'B':
        fp.Flip(fp.GetPosition(), False)
    fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
print('fiducials', len(D.FIDUCIALS))

# ---- BGA fan-out: dog-bone stub + via for every ball with a net (locked) ----
fpga_fp = next(f for f in b.GetFootprints() if f.GetValue().startswith('XC7A'))
cx, cy = mm(D.FPGA_XY[0]), mm(D.FPGA_XY[1])
nvia = 0
for pad in fpga_fp.Pads():
    net = pad.GetNetname()
    if not net:
        continue
    p = pad.GetPosition()
    dx = mm(0.5) if p.x > cx else -mm(0.5)
    dy = mm(0.5) if p.y > cy else -mm(0.5)
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pcbnew.VECTOR2I(p.x + dx, p.y + dy))
    v.SetWidth(mm(D.FANOUT_VIA[0])); v.SetDrill(mm(D.FANOUT_VIA[1]))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetNet(pad.GetNet()); v.SetLocked(True)
    b.Add(v)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(p); t.SetEnd(v.GetPosition()); t.SetLayer(pcbnew.F_Cu)
    t.SetWidth(mm(D.FANOUT_STUB['power' if D.net_class(net) == 'Power' else 'signal']))
    t.SetNet(pad.GetNet()); t.SetLocked(True)
    b.Add(t)
    nvia += 1
print('BGA fan-out vias', nvia)

# board outline
W, H = D.BOARD_W, D.BOARD_H
def seg(x1, y1, x2, y2, layer=pcbnew.Edge_Cuts, w=0.1):
    s = pcbnew.PCB_SHAPE(b)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pcbnew.VECTOR2I(mm(x1), mm(y1))); s.SetEnd(pcbnew.VECTOR2I(mm(x2), mm(y2)))
    s.SetLayer(layer); s.SetWidth(mm(w)); b.Add(s)
for (x1, y1, x2, y2) in [(0, 0, W, 0), (W, 0, W, H), (W, H, 0, H), (0, H, 0, 0)]:
    seg(x1, y1, x2, y2)


def zone(net, layer, pts, prio=0, name=''):
    z = pcbnew.ZONE(b)
    z.SetLayer(layer)
    z.SetNet(netcodes[net])
    ol = z.Outline()
    ol.NewOutline()
    for x, y in pts:
        ol.Append(mm(x), mm(y))
    z.SetAssignedPriority(prio)
    z.SetLocalClearance(mm(0.2))
    z.SetMinThickness(mm(0.2))
    z.SetThermalReliefGap(mm(0.25))
    z.SetThermalReliefSpokeWidth(mm(0.3))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL if layer != pcbnew.F_Cu and layer != pcbnew.B_Cu
                       else pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER if layer not in (pcbnew.F_Cu, pcbnew.B_Cu)
                           else pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    if name:
        z.SetZoneName(name)
    b.Add(z)
    return z


m = 0.5
full = [(m, m), (W - m, m), (W - m, H - m), (m, H - m)]
zone('GND', pcbnew.In1_Cu, full, name='GND plane')
# In3: core supplies. 1V0 under the left / centre of the ball field and down to its regulator,
# 1V8 under columns 10-12 (VCCAUX G10 J10 K11 L10) and down to its regulator.
cx, cy = D.FPGA_XY
zone('+1V0', pcbnew.In3_Cu, [(cx - 20.0, cy - 6.0), (cx + 1.0, cy - 6.0), (cx + 1.0, cy - 4.5), (cx + 3.5, cy - 4.5),
                              (cx + 3.5, cy - 2.0), (cx + 1.0, cy - 2.0), (cx + 1.0, cy + 6.3), (cx - 12.0, cy + 6.3),
                              (cx - 12.0, cy + 26.0), (cx - 20.0, cy + 26.0), (cx - 20.0, cy + 44.0),
                              (cx - 36.0, cy + 44.0), (cx - 36.0, cy + 22.0), (cx - 20.0, cy + 22.0)], prio=1, name='1V0')
zone('+1V8', pcbnew.In3_Cu, [(cx + 1.5, cy - 1.5), (cx + 7.0, cy - 1.5), (cx + 7.0, cy + 12.0), (cx - 4.0, cy + 12.0),
                              (cx - 4.0, cy + 44.0), (cx - 18.0, cy + 44.0), (cx - 18.0, cy + 28.0), (cx - 10.0, cy + 28.0),
                              (cx - 10.0, cy + 8.5), (cx + 1.5, cy + 8.5)], prio=1, name='1V8')
# In4: 3V3 everywhere (5 V runs as wide tracks)
zone('+3V3', pcbnew.In4_Cu, full, prio=0, name='3V3 plane')
# outer layers: GND pour between the tracks (refill after routing)
zone('GND', pcbnew.F_Cu, full, prio=0, name='GND top')
zone('GND', pcbnew.B_Cu, full, prio=0, name='GND bottom')

b.Save(OUT)
print('saved', OUT, len(D.PARTS), 'footprints')
