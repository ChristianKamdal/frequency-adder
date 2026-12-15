"""FA netlist for experiment 3b: the 3x3 pattern bank on N parallel row lines with a detector clock
and a row-done line.

Inputs (sources 10 .. 10 + N + 1 in the simulator's map):
  data 0..N-1   one image row each, carries only pixels: f = F0 + (g + 2) * D
                F0 = 0.99 MHz (constant C5 over SPI), D = 3 906.25 Hz, g = grey 0..255 (dark: g < 64)
  CK            detector clock: 1.0 MHz = low, 1.8 MHz = high. On every rising edge the chip latches the
                current column of all rows and counts the windows that end in this column.
  RD            row done: 1.0 MHz idle, 1.8 MHz = pulse after the last column of a band of rows. It clears the
                two stored columns, so the next band starts with white history.

Sensor protocol per band of rows r .. r + N - 1 (bands step N - 2 rows, so every window row is seen once):
  for each column: data lines change while CK is low; once settled, CK goes high (latch); then CK low
  together with the next column's data. After the last column: RD pulse.

Blocks (every FA an unchanged frequency adder, logic K / 0):
  data front end   diff = max(0, f - F0); light = diff >= 65.5 D (4 gain stages); dark = NOT light   (per line)
  clock            ck = CK >= 1.4 MHz (4 gain stages); edge = ck AND NOT ck(previous pass): high for exactly
                   one pass; rd = RD >= 1.4 MHz
  columns          per line 2 master/slave stages: master takes on the edge pass (stage 1: the line's dark bit,
                   stage 2: stage 1's slave), slave copies its master while CK is low; RD clears both
  pattern bank     per window row i (lines i, i+1, i+2) and pattern: inc = max(0, Uc - violations), window
                   columns = (stage 2, stage 1, current dark bit)
  counters         per pattern a master/slave pair: on the edge pass, count += sum of the N - 2 incs
  signature        as experiment 3 (signature.py): group sums, 8 comparisons, output K = circle

    python3 gen_netlist_par.py N   -> netlist_par<N>.txt, netlist_par<N>_probes.txt, netlist_par<N>_stats.txt
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from signature import BANK, GROUPS                      # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10
assert 3 <= N <= 62
K = 2814749767106
UC = K // 2 ** 18
LO, HI = 0, 1
C1, C2, C3, C4, C5, C6, C7, C8 = range(2, 10)          # U, U/2, 32U, U/4, F0, Uc, Uc/2, K - Uc
IN0 = 10
DATA = [IN0 + i for i in range(N)]
CK, RD = IN0 + N, IN0 + N + 1
NIN = N + 2
FA_BASE = IN0 + NIN
U = round(2 ** 48 * 7812.5 / 2e8)
CONSTS = {C1: U, C2: U // 2, C3: 32 * U, C4: U // 4, C5: -1, C6: UC, C7: UC // 2, C8: K - UC}   # -1: F0 (SPI)
CK_Q = 717                                              # 179.25 U = 1.4004 MHz: between 1.0 and 1.8 MHz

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
def gate(v, na): return fa(na, [v, na])                 # a ? v : 0
def gate_not(v, a): return fa(a, [v, a])                # !a ? v : 0
def units_q(q):
    k, r = divmod(q, 4)
    lst = [C3] * (k // 32) + [C1] * (k % 32)
    if r >= 2: lst.append(C2); r -= 2
    return lst + [C4] * r
def gain(g, stages):
    for _ in range(stages): g = fa(LO, [g] * 63)
    return g
def ge_q(x, q, stages=4):
    return gain(fa(HI, units_q(q) + [fa(HI, [x])]), stages)
def geq(P, Q):
    return gain(fa(HI, [fa(HI, list(P) + [C7])] + list(Q)), 4)
def hold_clr(cell, new, sel, nsel, clr):
    """cell = clr ? 0 : (sel ? new : cell)"""
    a = fa(sel, [cell, sel])
    b = gate(new, nsel)
    return emit(cell, clr, [a, b, clr])

# ---------------- clock and row done ----------------
tag[0] = "clock and row done"
ck = ge_q(CK, CK_Q)
nck = NOT(ck)
prev = placeholder()
edge = gate_not(ck, prev)                               # ck and not ck(previous pass)
nedge = NOT(edge)
emit(prev, LO, [ck])                                    # after edge: read as the previous pass
rd = ge_q(RD, CK_Q)

# ---------------- data front ends ----------------
tag[0] = "data front ends"
dark = []
for i in range(N):
    diff = fa(HI, [fa(HI, [DATA[i]]), C5])              # max(0, f - F0)
    light = ge_q(diff, 131)
    dark.append(NOT(light))

# ---------------- two stored columns per line ----------------
tag[0] = "column stages"
M1 = [placeholder() for _ in range(N)]; S1 = [placeholder() for _ in range(N)]
M2 = [placeholder() for _ in range(N)]; S2 = [placeholder() for _ in range(N)]
for i in range(N):
    hold_clr(M1[i], dark[i], edge, nedge, rd)           # on the edge: this column
    hold_clr(M2[i], S1[i], edge, nedge, rd)             # on the edge: the column before
for i in range(N):
    hold_clr(S1[i], M1[i], nck, ck, rd)                 # while CK low: copy the masters
    hold_clr(S2[i], M2[i], nck, ck, rd)
nS1 = [NOT(s) for s in S1]; nS2 = [NOT(s) for s in S2]; ndark = [NOT(d) for d in dark]

# ---------------- pattern bank per window row ----------------
tag[0] = "pattern bank"
inc = {n: [] for n, _, _ in BANK}
for i in range(N - 2):
    taps, ntaps = [], []
    for line in (i, i + 1, i + 2):                      # top, middle, bottom row of the window
        taps += [S2[line], S1[line], dark[line]]        # left, middle, right column
        ntaps += [nS2[line], nS1[line], ndark[line]]
    for n, p, _ in BANK:
        bits = p.replace('/', '')
        viol = [ntaps[k] if b == '1' else taps[k] for k, b in enumerate(bits)]
        inc[n].append(fa(HI, viol + [C8]))             # Uc on an exact match

# ---------------- counters ----------------
tag[0] = "counters"
cnt = {}
for n, _, _ in BANK:
    cm, cs = placeholder(), placeholder()
    a = fa(edge, [cm, edge])                            # hold when no edge
    b = fa(nedge, [cs] + inc[n] + [nedge])              # on the edge: count + this column's windows
    emit(cm, LO, [a, b])
    a2 = fa(nck, [cs, nck]); b2 = gate(cm, ck)
    emit(cs, LO, [a2, b2])                              # while CK low: copy
    cnt[n] = cs

# ---------------- signature (as experiment 3) ----------------
tag[0] = "signature"
G = {g: fa(LO, [cnt[n] for n in ns]) for g, ns in GROUPS.items()}
def absdiff(a, b):
    return fa(LO, [fa(HI, [fa(HI, [a]), b]), fa(HI, [fa(HI, [b]), a])])
dS, dD = absdiff(G['Sh'], G['Sv']), absdiff(G['Dp'], G['Dn'])
tests = [geq([G['Sh']], [C6] * 2), geq([G['Sv']], [C6] * 2),
         geq([G['Sh'], G['Sv']] + [C6] * 8, [dS] * 4),
         geq([G['Dp']], [C6]), geq([G['Dn']], [C6]),
         geq([G['Dp'], G['Dn']] + [C6] * 8, [dD] * 4),
         geq([G['Sh'], G['Sv']] * 3, [G['Dp'], G['Dn']] * 5),
         geq([G['Dp'], G['Dn']] * 5, [G['Sh'], G['Sv']])]
OUT = fa(HI, [NOT(t) for t in tests])

# ---------------- write ----------------
for i, f in enumerate(order):
    f.id = FA_BASE + i
def sid(s): return s.id if isinstance(s, FA) else s
name = f"netlist_par{N}"
with open(f"{name}.txt", "w") as fo:
    fo.write(f"{len(order)} {sid(OUT)} {len(CONSTS)} {NIN}\n")
    for idx, v in CONSTS.items():
        fo.write(f"{idx} {v}\n")
    for f in order:
        fo.write(f"{sid(f.mode)} {len(f.ins)} " + " ".join(str(sid(s)) for s in f.ins) + "\n")
with open(f"{name}_probes.txt", "w") as fo:
    for n, _, _ in BANK:
        fo.write(f"{n} {sid(cnt[n])}\n")
    for g in G:
        fo.write(f"{g} {sid(G[g])}\n")
from collections import Counter
c = Counter(f.tag for f in order)
entries = sum(len(f.ins) + 1 for f in order)
depth = {}
for f in order:
    dd = 0
    for s in f.ins + [f.mode]:
        if isinstance(s, FA) and s.id < f.id: dd = max(dd, depth[s.id])
    depth[f.id] = dd + 1
lines = [f"{N} parallel row lines + detector clock + row done ({NIN} inputs)", f"FAs {len(order)}",
         f"list entries incl. ADD/SUB {entries}", f"dependency depth (levels) {max(depth.values())}"]
lines += [f"  {k:28s} {v:6d}" for k, v in c.items()]
open(f"{name}_stats.txt", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
