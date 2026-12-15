"""FA netlist of an evolved letter / digit reader (evolve_letters.py) on the 3b sensor interface.

    python3 gen_netlist_letters.py evo/step2_guided.json a     -> netlist_<name>_a.txt, _probes.txt, _stats.txt
                                                       b        (sensor zone lines)

The design file is first finished: the evolution's own weights are rounded as in the evolution (quantize()), the score
unit u = K / 2^E is chosen so that every counter and every score of all four image sets stays below K / 2, and the
score offset B so that every score is >= 1 u. The result is stored as design_<name>.json (genome, feature keys,
units, integer weights, E, B) and is what the netlist implements and what verify_letters.py compares against.

Inputs (simulator sources 10..):  data 0..N-1, CK, RD as experiment 3b;  version b adds
  ZT   first window row (0..8) of the band whose centre is in the middle or bottom third of the character's box,
       f = F0 + (2 + 16 idx) x 3 906.25 Hz
  ZB   the same for the bottom third
  XZ   x third of the window centre column (the column before the one being latched): 1.0 / 1.4 / 1.8 MHz

Version a: no zone lines. The sensor sends the frame twice. Scan 1: the chip finds the box (top, bottom, left,
right) and counts the patterns per frame. Scan 2: it counts per zone, the zones computed from the box exactly
as make_letters.py (3 (y - top) >= h, >= 2h, the same for x). The chip knows scan 2 from its band counter.
Version b: one scan; the box is still found (for h and w), the zones come from the lines.

Blocks (every FA an unchanged frequency adder; logic K / 0; values in units u):
  interface        as gen_netlist_par.py: CK edge, RD, data front ends (dark = grey < 64), 2 stored columns
  position         column counter CX (+u per CK edge, cleared by RD), band counter BY (+8u per RD pulse)
  box              per CK edge (scan 1): first and last dark line of the column -> row; any dark -> column;
                   4 running maxima (top and left stored as K - value, so all start at 0 after reset)
  zones (a)        per window row: 3 BY + (3i + 3) u >= 3 top + h + 192 u (middle or bottom), ... + 2h (bottom);
                   per column: 3 CX >= 3 left + w + 3 u, ... + 2 w
  zones (b)        thresholds on ZT, ZB, XZ (4 gain stages each, as the front ends)
  patterns         per window row and pattern: inc = 8^k u on an exact match (max(0, K - violations - (K - 8^k u)));
                   zone copies have one more violation input (not in the zone)
  counters         master / slave as 3b; whole counters count on the scan-1 edge, left / right counters on
                   (edge and the column's x zone), top / bottom on the zone copies; multiplicity m per counter
  scores           S_c = B + sum W+ F - sum W- F (exact, in u)
  argmax           max tree (3 FAs per pair), M - S_c through gain stages = "not the winner" (K / 0)
  outputs          channel n // 5 = sum over its 5 characters of max(0, band - not_winner); band = (11 + 2 b) K / 20
"""
import json
import math
import os
import sys
from collections import Counter

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evolve_letters as EL                              # noqa: E402
from make_letters import load, N, CHARS                  # noqa: E402

K = 2814749767106
LO, HI = 0, 1
C1, C2, C3, C4, C5, C6, C7, C8 = range(2, 10)          # U, U/2, 32U, U/4, F0, u (score unit), A = K/20, -
U = round(2 ** 48 * 7812.5 / 2e8)
CK_Q = 717
NC = len(CHARS)

# ------------------------------------------------------------------ finish the design
def finish(evo_path):
    d = json.load(open(evo_path))
    g = EL.Genome.from_json(d['genome'])
    tr = EL.Data(load('train'))
    keys = EL.colkeys(g)
    if 'float_w' in d and d['float_w']['keys'] == keys:          # the evolution's own reader
        Wq, c = EL.quantize(g, np.array(d['float_w']['W']), tr)
    else:
        Wq, c = EL.train(g, tr, iters=400)
    sets = {n: EL.Data(load(n)) for n in ('train', 'val', 'test', 'unseen')}
    smin, pmax, fmax = 0, 0, 0
    for dd in sets.values():
        F = dd.raw(g) * c
        S = F @ Wq.T
        P = F @ np.clip(Wq, 0, None).T
        smin = min(smin, int(S.min())); pmax = max(pmax, int(P.max())); fmax = max(fmax, int(F.max()))
    B = -smin + 1
    E = 18
    while max(pmax + B, fmax, 192) * 2 >= 2 ** E: E += 1
    acc = {n: EL.accuracy(g, Wq, c, dd) for n, dd in sets.items()}
    return dict(source=os.path.basename(evo_path), mode=d['mode'], genome=g.to_json(), keys=keys,
                units=[int(x) for x in c], W=Wq.tolist(), E=E, B=B, accuracy=acc)

# ------------------------------------------------------------------ netlist primitives
class FA:
    __slots__ = ("mode", "ins", "id", "tag")
    def __init__(self, mode, ins, tag):
        self.mode, self.ins, self.id, self.tag = mode, list(ins), None, tag

order, tag = [], ["misc"]
def fa(mode, ins):
    assert len(ins) <= 63, len(ins)
    f = FA(mode, ins, tag[0]); order.append(f); return f
def placeholder(): return FA(LO, [], tag[0])
def emit(f, mode, ins):
    assert len(ins) <= 63
    f.mode, f.ins, f.tag = mode, list(ins), tag[0]; order.append(f); return f
def NOT(a): return fa(HI, [a])
def gate(v, na): return fa(na, [v, na])                 # a ? v : 0   (na = NOT a)
def gate_not(v, a): return fa(a, [v, a])                # !a ? v : 0
def units_q(q):
    k, r = divmod(q, 4)
    lst = [C3] * (k // 32) + [C1] * (k % 32)
    if r >= 2: lst.append(C2); r -= 2
    return lst + [C4] * r
def gain(g, plan):
    for m in plan: g = fa(LO, [g] * m)
    return g
def ge_q(x, q):                                          # measured value x >= q U/4 (as 3b)
    return gain(fa(HI, units_q(q) + [fa(HI, [x])]), [63] * 4)
_mc = {}
def mult(src, n):
    """n x src (n >= 0) with chains of <= 63 entries"""
    key = (id(src) if isinstance(src, FA) else src, n)
    if key in _mc: return _mc[key]
    if n == 0: r = LO
    elif n == 1: r = src
    elif n <= 63: r = fa(LO, [src] * n)
    else:
        big = mult(fa(LO, [src] * 63), n // 63)
        r = fa(LO, [big] + [src] * (n % 63)) if n % 63 else big
    _mc[key] = r
    return r
def add_all(lst):
    """sum of a list of sources (FAs of up to 63 entries, then their sum)"""
    if not lst: return LO
    while len(lst) > 1:
        lst = [fa(LO, lst[i:i + 63]) if len(lst[i:i + 63]) > 1 else lst[i] for i in range(0, len(lst), 63)]
    return lst[0]
def hold(cell, new, sel, nsel):
    """cell = sel ? new : cell"""
    a = fa(sel, [cell, sel]); b = gate(new, nsel)
    return emit(cell, LO, [a, b])
def hold_clr(cell, new, sel, nsel, clr):
    a = fa(sel, [cell, sel]); b = gate(new, nsel)
    return emit(cell, clr, [a, b, clr])

def build(design, src):
    global order
    order = []; _mc.clear()
    E, B = design['E'], design['B']
    u_val = K // 2 ** E
    need = -(-K // u_val)
    plan = []
    tot = 1
    while tot < need:
        m = 63 if tot * 63 < need else -(-need // tot)
        plan.append(m); tot *= m
    u = C6
    two_scans = design['mode'] == 'step2' and src == 'a'
    zone_lines = design['mode'] == 'step2' and src == 'b'
    IN0 = 10
    DATA = [IN0 + i for i in range(N)]
    CK, RD = IN0 + N, IN0 + N + 1
    ZT, ZB, XZ = IN0 + N + 2, IN0 + N + 3, IN0 + N + 4
    NIN = N + 2 + (3 if zone_lines else 0)
    consts = {C1: U, C2: U // 2, C3: 32 * U, C4: U // 4, C5: -1, C6: u_val, C7: K // 20, C8: 0}
    def ge(P, Q):                                        # exact values: P >= Q  (P + u <= K)
        return gain(fa(HI, [fa(HI, list(P) + [u])] + list(Q)), plan)

    # interface (as gen_netlist_par.py)
    tag[0] = "interface"
    ck = ge_q(CK, CK_Q); nck = NOT(ck)
    prev = placeholder(); edge = gate_not(ck, prev); nedge = NOT(edge); emit(prev, LO, [ck])
    rd = ge_q(RD, CK_Q); nrd = NOT(rd)
    rprev = placeholder(); rd_edge = gate_not(rd, rprev); nrd_edge = NOT(rd_edge); emit(rprev, LO, [rd])
    dark = []
    for i in range(N):
        diff = fa(HI, [fa(HI, [DATA[i]]), C5])
        dark.append(NOT(ge_q(diff, 131)))
    ndark = [NOT(x) for x in dark]
    M1 = [placeholder() for _ in range(N)]; S1 = [placeholder() for _ in range(N)]
    M2 = [placeholder() for _ in range(N)]; S2 = [placeholder() for _ in range(N)]
    for i in range(N):
        hold_clr(M1[i], dark[i], edge, nedge, rd)
        hold_clr(M2[i], S1[i], edge, nedge, rd)
    for i in range(N):
        hold_clr(S1[i], M1[i], nck, ck, rd)
        hold_clr(S2[i], M2[i], nck, ck, rd)
    nS1 = [NOT(s) for s in S1]; nS2 = [NOT(s) for s in S2]

    # position: column counter (cleared by RD), band counter
    tag[0] = "position"
    CXm, CXs = placeholder(), placeholder()
    hold_clr(CXm, fa(LO, [CXs, u]), edge, nedge, rd)
    hold_clr(CXs, CXm, nck, ck, rd)
    BYm, BYs = placeholder(), placeholder()
    hold(BYm, fa(LO, [BYs] + [u] * 8), rd_edge, nrd_edge)
    hold(BYs, BYm, nrd, rd)
    if two_scans:
        P2 = ge([BYs], [mult(u, 64)]); nP2 = NOT(P2)
        edge1 = gate_not(edge, P2); edge2 = gate(edge, nP2)
    else:
        edge1 = edge2 = edge
    nedge1, nedge2 = NOT(edge1), NOT(edge2)

    # box (scan 1)
    tag[0] = "box"
    R = [fa(LO, [BYs] + [u] * j) if j else BYs for j in range(N)]        # row + 1 of line j
    KR = [NOT(r) for r in R]
    first = LO                                                            # K - (row + 1) of the first dark line
    for j in reversed(range(N)):
        first = fa(LO, [gate(KR[j], ndark[j]), gate_not(first, dark[j])]) if first != LO else gate(KR[j], ndark[j])
    last = LO                                                             # row + 1 of the last dark line
    for j in range(N):
        last = fa(LO, [gate(R[j], ndark[j]), gate_not(last, dark[j])]) if last != LO else gate(R[j], ndark[j])
    anyd = fa(LO, dark); nany = NOT(anyd)
    cand = {'top': first, 'bot': last, 'left': gate(NOT(CXs), nany), 'right': gate(CXs, nany)}
    reg = {}
    for k, cnd in cand.items():                                           # running maxima on the scan-1 edge
        m, s = placeholder(), placeholder()
        new = fa(LO, [s, fa(HI, [fa(HI, [cnd]), s])])                     # s + max(0, cand - s)
        hold(m, new, edge1, nedge1)
        hold(s, m, nck, ck)
        reg[k] = s
    top = NOT(reg['top']); left = NOT(reg['left'])
    h = fa(HI, [fa(HI, [reg['bot'], u]), top])                            # bottom - top + 1
    w = fa(HI, [fa(HI, [reg['right'], u]), left])                         # right - left + 1  ((right+1) - (left+1))
    # note: right / left store the column itself, bottom / top store row + 1; both differences + 1 u

    # zones
    tag[0] = "zones"
    Z1, Z2 = [], []
    if two_scans:
        c192 = mult(u, 192)
        for i in range(N - 2):
            P = [BYs] * 3 + [u] * (3 * i + 3)
            Z1.append(ge(P, [top] * 3 + [h, c192]))
            Z2.append(ge(P, [top] * 3 + [h, h, c192]))
        X1 = ge([CXs] * 3, [left] * 3 + [w] + [u] * 3)
        X2 = ge([CXs] * 3, [left] * 3 + [w, w] + [u] * 3)
    elif zone_lines:
        dT = fa(HI, [fa(HI, [ZT]), C5]); dB = fa(HI, [fa(HI, [ZB]), C5])
        for i in range(N - 2):
            Z1.append(NOT(ge_q(dT, 32 * i + 20)))
            Z2.append(NOT(ge_q(dB, 32 * i + 20)))
        X1 = ge_q(XZ, 614); X2 = ge_q(XZ, 819)
    if Z1:
        nZ2 = [NOT(z) for z in Z2]
        XL, XR = NOT(X1), X2
        eL = gate(XL, nedge2)                                             # edge2 and left third
        eR = gate(XR, nedge2)
        neL, neR = NOT(eL), NOT(eR)

    # patterns and counters
    W = np.array(design['W']); units = design['units']; keys = design['keys']
    kidx = {k: j for j, k in enumerate(keys)}
    feat = {}
    base_fa = {}
    def KmB(k):
        if k not in base_fa: base_fa[k] = fa(HI, [mult(u, 8 ** k)])
        return base_fa[k]
    def base_of(c):
        k = 0
        while c % 8 == 0 and c // 8 >= 1 and k < 3 and c > 7: c //= 8; k += 1
        return k, c
    def counter(incs, m, e, ne):
        cm, cs = placeholder(), placeholder()
        a = fa(e, [cm, e])
        b = fa(ne, [cs] + [x for x in incs for _ in range(m)] + [ne])
        emit(cm, LO, [a, b])
        a2 = fa(nck, [cs, nck]); b2 = gate(cm, ck)
        emit(cs, LO, [a2, b2])
        return cs
    for p, fy, fx in design['genome']['patterns']:
        tag[0] = "patterns"
        def incs_for(k, extra=None):
            out = []
            for i in range(N - 2):
                taps, ntaps = [], []
                for line in (i, i + 1, i + 2):
                    taps += [S2[line], S1[line], dark[line]]
                    ntaps += [nS2[line], nS1[line], ndark[line]]
                viol = [ntaps[q] if b == '1' else taps[q] for q, b in enumerate(p) if b != 'x']
                if extra is not None: viol.append(extra[i])
                out.append(fa(HI, viol + [KmB(k)]))
            return out
        ka, ma = base_of(units[kidx[p + ':all']])
        inc = incs_for(ka)
        tag[0] = "counters"
        nonzero = lambda key: key in kidx and np.any(W[:, kidx[key]] != 0)
        if nonzero(p + ':all'): feat[p + ':all'] = counter(inc, ma, edge1, nedge1)
        if fx:
            for side, e, ne in (('left', eL, neL), ('right', eR, neR)):
                if nonzero(p + ':' + side):
                    kk, mm = base_of(units[kidx[p + ':' + side]])
                    assert kk == ka, (p, side)
                    feat[p + ':' + side] = counter(inc, mm, e, ne)
        if fy:
            for side, viol in (('top', Z1), ('bottom', nZ2)):
                if nonzero(p + ':' + side):
                    kk, mm = base_of(units[kidx[p + ':' + side]])
                    tag[0] = "patterns"
                    zi = incs_for(kk, viol)
                    tag[0] = "counters"
                    feat[p + ':' + side] = counter(zi, mm, edge2, nedge2)
    tag[0] = "scores"
    feat['h'] = mult(h, units[kidx['h']]); feat['w'] = mult(w, units[kidx['w']])
    Bc = mult(u, B)
    S = []
    for cl in range(NC):
        pos = [feat[keys[j]] for j in range(len(keys)) for _ in range(max(0, W[cl, j]))]
        neg = [feat[keys[j]] for j in range(len(keys)) for _ in range(max(0, -W[cl, j]))]
        P = add_all(pos); Nn = add_all(neg)
        S.append(fa(HI, [fa(HI, [P, Bc]), Nn]) if Nn != LO else fa(LO, [P, Bc]))
    tag[0] = "argmax"
    lst = S[:]
    while len(lst) > 1:
        nxt = []
        for i in range(0, len(lst) - 1, 2):
            a, b = lst[i], lst[i + 1]
            nxt.append(fa(LO, [a, fa(HI, [fa(HI, [b]), a])]))
        if len(lst) % 2: nxt.append(lst[-1])
        lst = nxt
    nM = NOT(lst[0])
    tag[0] = "outputs"
    NB = [fa(HI, [C7] * (11 + 2 * b)) for b in range(5)]
    outs = []
    for cl in range(NC):
        nw = gain(fa(HI, [nM, S[cl]]), plan)                                # K unless S_c is the maximum
        outs.append(fa(HI, [NB[cl % 5], nw]))
    chans = [fa(LO, outs[5 * ch:5 * ch + 5]) for ch in range(-(-NC // 5))]

    for i, f in enumerate(order):
        f.id = IN0 + NIN + i
    sid = lambda s: s.id if isinstance(s, FA) else s
    probes = [('h', sid(h)), ('w', sid(w))] + [(k, sid(v)) for k, v in feat.items() if k not in ('h', 'w')] + \
             [(f'S_{CHARS[c]}', sid(S[c])) for c in range(NC)] + [(f'ch{c}', sid(x)) for c, x in enumerate(chans)]
    entries = sum(len(f.ins) + 1 for f in order)
    depth = {}
    for f in order:
        dd = 0
        for s in f.ins + [f.mode]:
            if isinstance(s, FA) and s.id < f.id: dd = max(dd, depth[s.id])
        depth[f.id] = dd + 1
    return dict(order=order, out=sid(chans[0]), consts=consts, nin=NIN, probes=probes, entries=entries,
                levels=max(depth.values()), tags=Counter(f.tag for f in order), sid=sid, scans=2 if two_scans else 1,
                gain=plan)

def write(net, name):
    sid = net['sid']
    with open(f"netlist_{name}.txt", "w") as fo:
        fo.write(f"{len(net['order'])} {net['out']} {len(net['consts'])} {net['nin']}\n")
        for idx, v in net['consts'].items():
            fo.write(f"{idx} {v}\n")
        for f in net['order']:
            fo.write(f"{sid(f.mode)} {len(f.ins)} " + " ".join(str(sid(s)) for s in f.ins) + "\n")
    with open(f"netlist_{name}_probes.txt", "w") as fo:
        for k, v in net['probes']:
            fo.write(f"{k} {v}\n")
    lines = [f"inputs {net['nin']}, scans {net['scans']}", f"FAs {len(net['order'])}",
             f"list entries incl. ADD/SUB {net['entries']}", f"dependency depth (levels) {net['levels']}",
             f"gain stages {net['gain']}"]
    lines += [f"  {k:12s} {v:6d}" for k, v in net['tags'].items()]
    open(f"netlist_{name}_stats.txt", "w").write("\n".join(lines) + "\n")
    return lines

def main():
    evo, src = sys.argv[1], sys.argv[2]
    name = os.path.basename(evo).replace('.json', '')
    dpath = os.path.join(os.path.dirname(evo), f'design_{name}.json')
    if os.path.exists(dpath):
        design = json.load(open(dpath))
    else:
        design = finish(evo)
        json.dump(design, open(dpath, 'w'))
    net = build(design, src)
    for l in write(net, f'{name}_{src}'): print(l)
    print('accuracy (exact integer reader):', {k: round(v, 4) for k, v in design['accuracy'].items()})

if __name__ == '__main__':
    main()
