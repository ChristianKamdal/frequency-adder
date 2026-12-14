"""Autorouting round trip with Freerouting (Specctra DSN / SES).

  python3 route.py export   -> route/fm_a7_board.dsn  (board without the outer GND pours; fan-out locked)
  (run Freerouting on route/fm_a7_board.dsn, save the session as route/fm_a7_board.ses; see README)
  python3 route.py import   -> adds the wires and vias of route/fm_a7_board.ses to fm_a7_board.kicad_pcb

make_all.sh runs `import` after gen_pcb.py when route/fm_a7_board.ses exists, so the routed board is
regenerated from design.py + the stored session. A session only fits the placement it was made from:
after a change of placement, export and route again (fill_drc.py reports the unconnected items).
"""
import os, sys, pcbnew, sexpdata
from sexpdata import Symbol as S

HERE = os.path.dirname(os.path.abspath(__file__))
PCB = os.path.join(HERE, 'fm_a7_board.kicad_pcb')
DSN = os.path.join(HERE, 'route', 'fm_a7_board.dsn')
SES = os.path.join(HERE, 'route', 'fm_a7_board.ses')
mm = pcbnew.FromMM


def export():
    os.makedirs(os.path.dirname(DSN), exist_ok=True)
    b = pcbnew.LoadBoard(PCB)
    # outer GND pours are refilled after routing; the router must not treat them as copper
    for z in list(b.Zones()):
        if z.GetLayer() in (pcbnew.F_Cu, pcbnew.B_Cu):
            b.Remove(z)
    ok = pcbnew.ExportSpecctraDSN(b, DSN)
    _assign_classes(DSN)
    print('DSN', DSN, 'ok' if ok else 'FAILED')


def _assign_classes(path):
    """The Python API does not apply the project's net-class patterns, so the exporter puts every net in
    kicad_default. Move the nets of design.NET_CLASSES into their classes (with width, clearance, via)."""
    import re, design as D
    txt = open(path).read()
    m = re.search(r'\(class kicad_default ""(.*?)\(circuit', txt, re.S)
    nets = m.group(1).split()
    moved = {n for c in D.NET_CLASSES.values() for n in c['nets']}
    keep = [n for n in nets if n not in moved]
    txt = txt[:m.start(1)] + ' ' + ' '.join(keep) + '\n      ' + txt[m.end(1):]
    for cname, c in D.NET_CLASSES.items():
        if cname == 'Default':
            continue
        um = lambda v: int(round(v * 1000))
        block = (f'    (class {cname} {" ".join(c["nets"])}\n'
                 f'      (circuit\n        (use_via Via[0-5]_{um(c["via"])}:{um(c["drill"])}_um)\n      )\n'
                 f'      (rule\n        (width {um(c["track"])})\n        (clearance {um(c["clearance"])}.1)\n      )\n    )\n')
        txt, n = re.subn(r'    \(class ' + cname + r'\b.*?\n    \)\n', lambda _: block, txt, count=1, flags=re.S)
        assert n == 1, cname
    open(path, 'w').write(txt)


def _find(tree, name):
    return [e for e in tree if isinstance(e, list) and e and e[0] == S(name)]


def _str(x):
    return x.value() if isinstance(x, S) else str(x)


def import_ses(path=SES, pcb=PCB):
    tree = sexpdata.loads(open(path).read())
    routes = _find(tree, 'routes')[0]
    res = _find(routes, 'resolution')[0]
    unit, per = _str(res[1]).lower(), float(res[2])
    scale = {'um': 1e-3, 'mm': 1.0, 'mil': 0.0254, 'inch': 25.4}[unit] / per   # SES unit -> mm
    b = pcbnew.LoadBoard(pcb)
    layers = {b.GetLayerName(l): l for l in range(pcbnew.PCB_LAYER_ID_COUNT) if pcbnew.IsCopperLayer(l)}
    layers.update({pcbnew.LayerName(l): l for l in layers.values()})
    nets = {str(k): v for k, v in b.GetNetsByName().items()}
    # via padstacks from the library_out section: name -> (pad, drill) in mm (KiCad names them Via[0-5]_<pad>:<drill>_um)
    padstacks = {}
    for ps in _find(_find(routes, 'library_out')[0], 'padstack') if _find(routes, 'library_out') else []:
        name = _str(ps[1])
        try:
            dims = name.split('_')[1].split(':')
            padstacks[name] = (float(dims[0]) / 1000, float(dims[1]) / 1000)
        except (IndexError, ValueError):
            pass

    def xy(x, y):   # DSN y axis points up
        return pcbnew.VECTOR2I(mm(float(x) * scale), mm(-float(y) * scale))

    # Freerouting writes the fixed fan-out back into the session: skip what is already on the board
    have_v = {(v.GetPosition().x, v.GetPosition().y) for v in b.GetTracks() if v.GetClass() == 'PCB_VIA'}
    have_t = {frozenset([(t.GetStart().x, t.GetStart().y), (t.GetEnd().x, t.GetEnd().y)])
              for t in b.GetTracks() if t.GetClass() == 'PCB_TRACK'}
    nt = nv = 0
    for net in _find(_find(routes, 'network_out')[0], 'net'):
        name = _str(net[1])
        ni = nets.get(name)
        if ni is None:
            raise SystemExit(f'net {name} of the session is not on the board: export and route again')
        for w in _find(net, 'wire'):
            wp = _find(w, 'path')[0]
            layer, width, pts = layers[_str(wp[1])], float(wp[2]) * scale, wp[3:]
            pts = [p for p in pts if not isinstance(p, list)]
            for k in range(0, len(pts) - 2, 2):
                a, c = xy(pts[k], pts[k + 1]), xy(pts[k + 2], pts[k + 3])
                if frozenset([(a.x, a.y), (c.x, c.y)]) in have_t:
                    continue
                t = pcbnew.PCB_TRACK(b)
                t.SetStart(a); t.SetEnd(c)
                t.SetLayer(layer); t.SetWidth(mm(width)); t.SetNet(ni)
                b.Add(t); nt += 1
        for v in _find(net, 'via'):
            ps, x, y = _str(v[1]), v[2], v[3]
            pad, drill = padstacks.get(ps, (0.5, 0.25))
            p = xy(x, y)
            if (p.x, p.y) in have_v:
                continue
            via = pcbnew.PCB_VIA(b)
            via.SetPosition(p); via.SetWidth(mm(pad)); via.SetDrill(mm(drill))
            via.SetViaType(pcbnew.VIATYPE_THROUGH); via.SetNet(ni)
            b.Add(via); nv += 1
    b.Save(pcb)
    print(f'imported {nt} track segments, {nv} vias from {os.path.basename(path)}')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'export':
        export()
    elif cmd == 'import':
        import_ses(*sys.argv[2:3])
    else:
        print(__doc__)
