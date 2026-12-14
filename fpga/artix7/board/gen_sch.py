"""Write fm_a7_board.kicad_sch from design.py.

Every pin carries a net label (no drawn wires): the sheet is a readable, ERC-checkable netlist.
Symbols come from the KiCad 7 libraries and are embedded (derived symbols flattened).
"""
import uuid, sexpdata, copy, re
from sexpdata import Symbol as S
import kilib, design as D

OUT = 'fm_a7_board.kicad_sch'
G = 1.27
def snap(v):
    return round(v / G) * G
def U():
    return str(uuid.uuid4())
def q(s):
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'

# ---- embedded library symbols ---------------------------------------------------------------
def flat_symbol(lib, sym):
    base_tree, base, derived = kilib.resolve(lib, sym)
    t = copy.deepcopy(base_tree)
    t[1] = f'{lib}:{sym}'
    out = [t[0], t[1]]
    dprops = {}
    if derived is not None:
        for e in derived:
            if isinstance(e, list) and e and e[0] == S('property'):
                dprops[e[1]] = e
    for e in t[2:]:
        if isinstance(e, list) and e and e[0] == S('extends'):
            continue
        if isinstance(e, list) and e and e[0] == S('property') and e[1] in dprops:
            e = dprops.pop(e[1])
        if isinstance(e, list) and e and e[0] == S('symbol'):
            e = copy.deepcopy(e)
            e[1] = re.sub(r'^' + re.escape(base) + r'_', sym + '_', e[1])
        out.append(e)
    for e in dprops.values():
        out.insert(2, e)
    return sexpdata.dumps(out)

used_syms = sorted({(p['lib'], p['sym']) for p in D.PARTS} | {('power', 'PWR_FLAG')})
lib_text = '\n'.join(flat_symbol(l, s) for l, s in used_syms)

# ---- pin data and bounding boxes -------------------------------------------------------------
PINS = {(l, s): kilib.pins(l, s) for l, s in used_syms}
def unit_box(l, s, unit):
    ps = [p for p in PINS[(l, s)] if p['unit'] in (unit, 0)]
    xs = [p['x'] for p in ps] or [0]; ys = [-p['y'] for p in ps] or [0]
    t, base, _ = kilib.resolve(l, s)
    for sub in t:
        if isinstance(sub, list) and sub and sub[0] == S('symbol'):
            m = re.match(r'.*_(\d+)_(\d+)$', sub[1])
            if int(m.group(1)) not in (unit, 0):
                continue
            for g in sub:
                if isinstance(g, list) and g and g[0] == S('rectangle'):
                    st = [e for e in g if isinstance(e, list) and e[0] == S('start')][0]
                    en = [e for e in g if isinstance(e, list) and e[0] == S('end')][0]
                    xs += [st[1], en[1]]; ys += [-st[2], -en[2]]
    return min(xs), min(ys), max(xs), max(ys)

LABEL_W = 26.0   # room for labels left/right of a symbol
items = []       # (part, unit)
for p in D.PARTS:
    for u in kilib.units(p['lib'], p['sym']):
        items.append((p, u))

# group order for the sheet
order = ['fpga', 'config', 'decoupling', 'clock', 'usb', 'jtag', 'spi', 'ui', 'power', 'reg1V0', 'reg1V8', 'reg3V3',
         'J_IN0', 'J_IN1', 'J_IN2', 'J_IN3', 'J_OUT', 'mech']
items.sort(key=lambda it: (order.index(it[0]['group']) if it[0]['group'] in order else 99))

PAGE_W = 1600.0
x0, y0 = 30.0, 40.0
x, y, row_h = x0, y0, 0.0
placed = []
texts = []
cur_group = None
for p, u in items:
    bx0, by0, bx1, by1 = unit_box(p['lib'], p['sym'], u)
    w = (bx1 - bx0) + 2 * LABEL_W + 8
    h = (by1 - by0) + 16
    if p['group'] != cur_group:
        # new group starts on a new row
        if cur_group is not None:
            x = x0; y += row_h + 14; row_h = 0
        cur_group = p['group']
        texts.append((p['group'], x, y))
        y += 8
    if x + w > PAGE_W - 30:
        x = x0; y += row_h + 6; row_h = 0
    sx, sy = snap(x + LABEL_W - bx0 + 4), snap(y - by0 + 6)
    placed.append((p, u, sx, sy))
    x += w; row_h = max(row_h, h)
PAGE_H = y + row_h + 40

# ---- power flags: nets that feed power_in pins without any power_out pin --------------------
pin_types = {}
for p in D.PARTS:
    for pin in PINS[(p['lib'], p['sym'])]:
        n = p['conns'].get(pin['num'])
        if n:
            pin_types.setdefault(n, set()).add(pin['type'])
flag_nets = sorted(n for n, t in pin_types.items() if 'power_in' in t and 'power_out' not in t)

# ---- write ------------------------------------------------------------------------------------
root = U()
o = []
o.append(f'(kicad_sch (version 20230121) (generator eeschema)\n  (uuid {root})\n  (paper "User" {PAGE_W:.1f} {PAGE_H:.1f})')
o.append('  (title_block (title "Frequency matrix test board, Artix-7 35T") (date "2026-12-11") (rev "A")'
         ' (comment 1 "Generated from fpga/artix7/board/design.py; every pin is labelled with its net"))')
o.append('  (lib_symbols\n' + lib_text + '\n  )')


def sym_inst(lib_id, ref, value, fp, sx, sy, unit, pins, extra_props=()):
    s = [f'  (symbol (lib_id {q(lib_id)}) (at {sx:.2f} {sy:.2f} 0) (unit {unit}) (in_bom yes) (on_board yes) (dnp no)',
         f'    (uuid {U()})',
         f'    (property "Reference" {q(ref)} (at {sx:.2f} {sy - 3:.2f} 0) (effects (font (size 1.27 1.27))))',
         f'    (property "Value" {q(value)} (at {sx:.2f} {sy + 3:.2f} 0) (effects (font (size 1.27 1.27))))',
         f'    (property "Footprint" {q(fp)} (at {sx:.2f} {sy:.2f} 0) (effects (font (size 1.27 1.27)) hide))']
    for k, v in extra_props:
        s.append(f'    (property {q(k)} {q(v)} (at {sx:.2f} {sy:.2f} 0) (effects (font (size 1.27 1.27)) hide))')
    for pn in pins:
        s.append(f'    (pin {q(pn)} (uuid {U()}))')
    s.append(f'    (instances (project "fm_a7_board" (path "/{root}" (reference {q(ref)}) (unit {unit}))))\n  )')
    return '\n'.join(s)


labels = []
for p, u, sx, sy in placed:
    lib_id = f"{p['lib']}:{p['sym']}"
    pins = [pp for pp in PINS[(p['lib'], p['sym'])] if pp['unit'] in (u, 0)]
    extra = [('MPN', p['mpn']), ('Manufacturer', p['mfr']), ('Description', p['desc'])]
    o.append(sym_inst(lib_id, p['ref'], p['value'], p['fp'], sx, sy, u, [pp['num'] for pp in pins], extra))
    for pp in pins:
        px, py = sx + pp['x'], sy - pp['y']
        net = p['conns'].get(pp['num'], '')
        ang = {0: 180, 180: 0, 90: 270, 270: 90}[int(pp['ang'])]
        just = 'right' if ang in (180, 270) else 'left'
        if net:
            labels.append(f'  (label {q(net)} (at {px:.2f} {py:.2f} {ang}) (fields_autoplaced)'
                          f' (effects (font (size 1.0 1.0)) (justify {just} bottom)) (uuid {U()}))')
        else:
            labels.append(f'  (no_connect (at {px:.2f} {py:.2f}) (uuid {U()}))')
o += labels
# power flags in a row at the bottom
fx, fy = 40.0, PAGE_H - 25
for k, n in enumerate(flag_nets):
    sx, sy = snap(fx + k * 25.4), snap(fy)
    o.append(sym_inst('power:PWR_FLAG', f'#FLG{k + 1:02d}', 'PWR_FLAG', '', sx, sy, 1, ['1']))
    o.append(f'  (label {q(n)} (at {sx:.2f} {sy:.2f} 270) (fields_autoplaced)'
             f' (effects (font (size 1.0 1.0)) (justify right bottom)) (uuid {U()}))')
for g, tx, ty in texts:
    o.append(f'  (text {q(g)} (at {tx:.2f} {ty + 4:.2f} 0) (effects (font (size 4 4) (thickness 0.6) bold) (justify left bottom)) (uuid {U()}))')
o.append(f'  (sheet_instances (path "/" (page "1")))\n)')
open(OUT, 'w').write('\n'.join(o) + '\n')
print('wrote', OUT, len(placed), 'symbol units,', len(labels), 'labels/no-connects,', len(flag_nets), 'power flags',
      f'page {PAGE_W:.0f} x {PAGE_H:.0f} mm')
