"""FA netlist for the dot counter, version 2: one self-clocked input line (imaging experiment).

The sensor sends the image on ONE input, pixel by pixel in raster order. Between pixels the line
returns to a clock frequency f_clk, the lowest frequency on the line:

    f_clk, pixel 0, f_clk, pixel 1, ..., f_clk, pixel W-1, f_clk, pixel 0 of the next row, ...
    pixel  = f_clk + (g + 2) * D        g = grey 0..255, D = 3 906.25 Hz (2 MHz / 512)
    f_clk  ~ 1 MHz (any value with f_clk + 257 D <= 2 MHz); the sensor starts with f_clk

The chip is told nothing about f_clk: it learns it as the lowest frequency seen and decodes every
pixel as the difference to it. Every return to f_clk is a tick that moves to the next pixel; a
ring of FAs counts the ticks (column), a 3-step ring counts the rows (row phase y mod 3).
The netlist counts black dots (grey < 64) whose bounding box is at least 21 x 21 pixels and drives
the output with count x U (U = 7 812.5 Hz).

Every FA is an unchanged frequency adder: ADD = min(sum, K), SUB = max(0, K - sum), one ADD/SUB
source whose level (value != 0) selects SUB. Logic values are K (true) or 0 (false).

Front end of the netlist (new in version 2):
  present  = line has a frequency                [D]*63 -> K
  M'       = K - (lowest frequency seen)          max-tracker, starts at 0 = "none seen yet"
  diff     = max(0, D - f_clk)
  clk      = present and diff < D/2... (diff < 1/2 U = 1 step)
  active   = present and not clk                   (a pixel is on the line)
  peak     = largest diff since the last clk       values measured across a frequency change
                                                   lie between clk and pixel, so the peak is
                                                   the pixel's own value
  dark     = peak < 65.5 steps                     (g <= 63)
  column   = master-slave shift ring, one position per column, moved by clk
  phase    = master-slave ring of 3, moved by the clk that wraps the column ring
The row banks, row processing, flags and count are the same as version 1 (gen_netlist.py).

    python3 gen_netlist_line.py [columns] [rows]   -> netlist_line.txt, netlist_line_stats.txt
"""
import sys

NX = int(sys.argv[1]) if len(sys.argv) > 1 else 200
NY = (int(sys.argv[2]) if len(sys.argv) > 2 else 200) + 2      # + 2 blank rows
MIN_SIZE = 21
DARK_Q = 131           # dark threshold: 65.5 steps = 32.75 U = 131 quarter-U
CLK_Q = 2              # clk threshold: 1 step = 1/2 U = 2 quarter-U

# source addresses (simulator / chip map): 0 lo, 1 hi, 2.. C1..C8, input from 10, FAs from 16
LO, HI, C1, C2, C3, C4 = 0, 1, 2, 3, 4, 5      # C1 = U, C2 = U/2, C3 = 32 U, C4 = U/4
LINE = 10
FA_BASE = 16

class FA:
    __slots__ = ("mode", "ins", "id", "tag")
    def __init__(self, mode, ins, tag):
        self.mode, self.ins, self.id, self.tag = mode, list(ins), None, tag

order = []
tag = ["misc"]

def fa(mode, ins):
    assert len(ins) <= 63, len(ins)
    f = FA(mode, ins, tag[0]); order.append(f); return f

def placeholder():
    return FA(LO, [], tag[0])

def emit(f, mode, ins):
    assert len(ins) <= 63
    f.mode, f.ins, f.tag = mode, list(ins), tag[0]; order.append(f); return f

def NOT(a): return fa(HI, [a])
def OR(xs):
    xs = list(xs)
    while len(xs) > 63:
        xs = [fa(LO, xs[i:i + 63]) for i in range(0, len(xs), 63)]
    return fa(LO, xs)
def gate(v, na): return fa(na, [v, na])          # a ? v : 0   (na = NOT a)
def gate_not(v, a): return fa(a, [v, a])         # !a ? v : 0

def units_q(q):
    """constant list for q quarter-units"""
    k, r = divmod(q, 4)
    lst = [C3] * (k // 32) + [C1] * (k % 32)
    if r >= 2:
        lst.append(C2); r -= 2
    return lst + [C4] * r

def ge_q(x, q, sx=None, stages=2):
    """K if x >= q/4 U, else 0, through `stages` gain stages of 63. A value within K / 63^stages of the
    threshold gives a partial result: ~500 Hz with 2 stages, ~0.13 Hz with 4."""
    if sx is None: sx = fa(HI, [x])                            # K - x
    g = fa(HI, units_q(q) + [sx])                              # max(0, x - q/4 U)
    for _ in range(stages):
        g = fa(LO, [g] * 63)
    return g

def ge(x, k, sx=None):
    """K if x >= (k - 1/2) U, for values that are whole multiples of U"""
    return ge_q(x, 4 * k - 2, sx)

def hold(cell, new, sel, nsel):
    """cell = sel ? new : cell(previous pass)"""
    a = fa(sel, [cell, sel])
    b = gate(new, nsel)
    return emit(cell, LO, [a, b])

# ---------------- line front end ----------------
tag[0] = "line: f_clk, clk, pixel"
nD = fa(HI, [LINE])                                            # K - D
Dp = fa(LO, [LINE] * 63)                                       # present (K for D >= 32 kHz)
nDp = NOT(Dp)
Mc = placeholder()                                             # K - lowest frequency seen (0 = none)
cand = gate(nD, nDp)                                           # present ? K - D : 0
up = fa(HI, [fa(HI, [cand]), Mc])                              # max(0, cand - M')
emit(Mc, LO, [Mc, up])                                         # M' = max(M', cand)
m = fa(HI, [Mc])                                               # f_clk = K - M'
diff = fa(HI, [nD, m])                                         # max(0, D - f_clk)
far = ge_q(diff, CLK_Q, stages=4)                              # diff >= 1 step (4 stages: measured values
                                                               # cross this threshold at every change)
clk = gate_not(Dp, far)                                        # present and not far
nclk = NOT(clk)
active = gate(far, nDp)                                        # present and far: a pixel
nact = NOT(active)
Pk = placeholder()                                             # peak diff since the last clk
upk = fa(HI, [fa(HI, [diff]), Pk])                             # max(0, diff - peak)
newpk = fa(LO, [Pk, upk])
emit(Pk, clk, [newpk, clk])                                    # clk ? 0 : max(peak, diff)
light = ge_q(Pk, DARK_Q, stages=4)                             # grey >= 64
dark = NOT(light)
ndark = light

# ---------------- column ring and row phase ring ----------------
tag[0] = "column ring"
# positions 1..NX-1 are master/slave cells; position 0 = no cell set (the power-up state).
# Column x is at position (x + 1) mod NX: the sensor's first f_clk moves the ring to column 0.
Am = [None] + [placeholder() for _ in range(1, NX)]           # masters: take the previous slave on clk
Bs = [None] + [placeholder() for _ in range(1, NX)]           # slaves: copy the master between clks
pos0_prev = NOT(OR(Bs[1:]))                                    # previous-pass slaves (they hold during clk)
for p in range(1, NX):
    hold(Am[p], pos0_prev if p == 1 else Bs[p - 1], clk, nclk)
for p in range(1, NX):
    hold(Bs[p], Am[p], nclk, clk)
pos0 = NOT(OR(Bs[1:]))                                         # current slaves
E = [Bs[x + 1] if x + 1 < NX else pos0 for x in range(NX)]    # one-hot column
nE = [NOT(e) for e in E]

tag[0] = "row phase ring"
wrap = gate(pos0_prev, nclk)                                   # clk at the last column: next row
nwrap = NOT(wrap)
Qm = [None, placeholder(), placeholder()]
Qs = [None, placeholder(), placeholder()]
q0_prev = NOT(OR([Qs[1], Qs[2]]))
hold(Qm[1], q0_prev, wrap, nwrap)
hold(Qm[2], Qs[1], wrap, nwrap)
for b in (1, 2):
    hold(Qs[b], Qm[b], nclk, clk)
P = [NOT(OR([Qs[1], Qs[2]])), Qs[1], Qs[2]]                    # row phase y mod 3 (shifted by one, any labels work)
nP = [NOT(p) for p in P]
Pw = [gate(P[b], nact) for b in range(3)]                      # phase b and a pixel on the line

# ---------------- row banks (written by the pixel stream) ----------------
tag[0] = "row banks"
D = [[placeholder() for _ in range(NX)] for _ in range(3)]
V = [[placeholder() for _ in range(NX)] for _ in range(3)]
for x in range(NX):
    for b in range(3):
        sel = gate(Pw[b], nE[x])
        nsel = NOT(sel)
        hold(D[b][x], dark, sel, nsel)
        vnew = fa(ndark, [V[(b - 1) % 3][x], C1, ndark])
        hold(V[b][x], vnew, sel, nsel)

# ---------------- row processing: unchanged from version 1 ----------------
Fw = [[placeholder() for _ in range(NX)] for _ in range(3)]
Ft = [[placeholder() for _ in range(NX)] for _ in range(3)]

def by_phase(banks, shift, x):
    return OR([gate(banks[(p - shift) % 3][x], nP[p]) for p in range(3)])

tag[0] = "processing: bank select"
a = [by_phase(D, 1, x) for x in range(NX)]
bb = [by_phase(D, 2, x) for x in range(NX)]
Vq = [by_phase(V, 1, x) for x in range(NX)]
Fwp = [by_phase(Fw, 2, x) for x in range(NX)]
Ftp = [by_phase(Ft, 2, x) for x in range(NX)]
tag[0] = "processing: runs and flags"
na = [NOT(v) for v in a]
nb = [NOT(v) for v in bb]
L = []
for x in range(NX):
    L.append(fa(na[x], ([L[-1]] if x else []) + [C1, na[x]]))
wide = [ge(L[x], MIN_SIZE) for x in range(NX)]
tall = [ge(Vq[x], MIN_SIZE) for x in range(NX)]
ab = [gate(bb[x], na[x]) for x in range(NX)]
nab = [NOT(v) for v in ab]
cw = [fa(LO, [wide[x], gate(Fwp[x], nab[x])]) for x in range(NX)]
ct = [fa(LO, [tall[x], gate(Ftp[x], nab[x])]) for x in range(NX)]
Pw_, Pt, PB = [], [], []
for x in range(NX):
    Pw_.append(fa(na[x], [cw[x]] + ([Pw_[-1]] if x else []) + [na[x]]))
    Pt.append(fa(na[x], [ct[x]] + ([Pt[-1]] if x else []) + [na[x]]))
    PB.append(fa(nb[x], [ab[x]] + ([PB[-1]] if x else []) + [nb[x]]))
Sw, St, SB = [None] * NX, [None] * NX, [None] * NX
for x in reversed(range(NX)):
    nxt = x + 1 < NX
    Sw[x] = fa(na[x], [cw[x]] + ([Sw[x + 1]] if nxt else []) + [na[x]])
    St[x] = fa(na[x], [ct[x]] + ([St[x + 1]] if nxt else []) + [na[x]])
    SB[x] = fa(nb[x], [ab[x]] + ([SB[x + 1]] if nxt else []) + [nb[x]])
Tw = [fa(LO, [Pw_[x], Sw[x]]) for x in range(NX)]
Tt = [fa(LO, [Pt[x], St[x]]) for x in range(NX)]
cont = [fa(LO, [PB[x], SB[x]]) for x in range(NX)]
tag[0] = "processing: events"
ev = []
for x in range(NX):
    endb = gate_not(bb[x], bb[x + 1]) if x + 1 < NX else bb[x]
    e1 = gate_not(endb, cont[x])
    e2 = gate(e1, NOT(Fwp[x]))
    e3 = gate(e2, NOT(Ftp[x]))
    ev.append(gate(C1, NOT(e3)))
tag[0] = "flag latches"
for q in range(3):
    p = (q + 1) % 3
    for x in range(NX):
        hold(Fw[q][x], Tw[x], P[p], nP[p])
        hold(Ft[q][x], Tt[x], P[p], nP[p])

tag[0] = "count"
evsum = OR(ev)
CNT = [placeholder() for _ in range(3)]
for p in range(3):
    hold(CNT[p], fa(LO, [CNT[(p - 1) % 3], evsum]), P[p], nP[p])
OUT = OR([gate(CNT[p], nP[p]) for p in range(3)])

# ---------------- write ----------------
for i, f in enumerate(order):
    f.id = FA_BASE + i
def sid(s): return s.id if isinstance(s, FA) else s
probes = {"fclk": m, "clk": clk, "active": active, "peak": Pk, "dark": dark, "pos0": pos0}
with open("netlist_line.txt", "w") as fo:
    fo.write(f"{len(order)} {sid(OUT)}\n")
    for f in order:
        fo.write(f"{sid(f.mode)} {len(f.ins)} " + " ".join(str(sid(s)) for s in f.ins) + "\n")
with open("netlist_line_probes.txt", "w") as fo:
    for k, v in probes.items():
        fo.write(f"{k} {sid(v)}\n")

from collections import Counter
cnt = Counter(f.tag for f in order)
entries = sum(len(f.ins) + 1 for f in order)
loops = sum(1 for f in order for s in f.ins + [f.mode] if isinstance(s, FA) and s.id >= f.id)
depth = {}
for f in order:
    dd = 0
    for s in f.ins + [f.mode]:
        if isinstance(s, FA) and s.id < f.id: dd = max(dd, depth[s.id])
    depth[f.id] = dd + 1
lines = [f"columns {NX}, rows {NY} (incl. 2 blank), one input line", f"FAs {len(order)}",
         f"list entries incl. ADD/SUB {entries}",
         f"loop entries (previous-pass reads) {loops}", f"dependency depth (levels) {max(depth.values())}"]
lines += [f"  {k:28s} {v:6d}" for k, v in cnt.items()]
open("netlist_line_stats.txt", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
