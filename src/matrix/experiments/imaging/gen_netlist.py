"""FA netlist for the dot counter (imaging experiment).

The sensor streams one pixel at a time on 5 inputs (frequencies, unit U = 7 812.5 Hz):
  R, G, B : colour 1..255         -> 1..255 U  (up to 1.99 MHz)
  X, Y    : coordinate 0..199(+)  -> (x+1) U, (y+1) U
The netlist counts black dots whose bounding box is at least 21 x 21 pixels and drives
the output with  count x U.

Every FA is an unchanged frequency adder: ADD = min(sum, K), SUB = max(0, K - sum),
with one ADD/SUB source whose level (value != 0) selects SUB. Logic values are K (true)
or 0 (false). Building blocks (FA count in brackets):
  NOT a            = SUB[a]                                  (1)
  OR  a, b, ...    = ADD[a, b, ...]                          (1)
  a ? v : 0        = FA(mode = NOT a, [v, NOT a])            (1, NOT a shared)
  !a ? v : 0       = FA(mode = a,     [v, a])                (1)
  x >= k U         = d = x - (k - 1/2) U, then 2 gain stages of 63 equal inputs (3 + shared K - x)
  hold cell        = (sel ? new : old), old = the cell itself (previous pass)  (3)
Constants: C1 = U, C2 = U/2, C3 = 32 U.

Design (streaming, idempotent: repeated passes for the same pixel give the same state):
  * decoders: x -> one-hot E_x (200 columns); y -> row phase P_b = y mod 3 (3 banks)
  * per pixel: dark = R, G and B all below 64
  * per column x, per bank b (rows with y mod 3 = b): dark bit D and vertical dark run V,
    written while the sensor is on (x, y) with y mod 3 = b
  * while row y streams, the complete rows y-1 (bank q) and y-2 (bank q') are processed
    combinationally over all 200 columns:
      own flags of row y-1 runs: wide (a run of >= 21 dark pixels), tall (a column with a
      vertical dark run >= 21); inherited flags from overlapping runs of row y-2;
      run totals by prefix and suffix chains; the flags are latched per bank
      a run of row y-2 that does not continue into row y-1 is the bottom of its dot:
      if its flags are wide and tall, count one event at its right end
  * count: CNT[p] = CNT[p-1] + events, latched per phase; output = count x U
The sensor sends 2 extra blank rows (y = 200, 201) so the lowest dots are finished.

    python3 gen_netlist.py [columns] [rows]   -> netlist.txt, netlist_stats.txt
"""
import sys

NX = int(sys.argv[1]) if len(sys.argv) > 1 else 200
NY = (int(sys.argv[2]) if len(sys.argv) > 2 else 200) + 2      # + 2 blank rows
THRESH, MIN_SIZE = 64, 21

# source addresses (simulator / chip map): 0 lo, 1 hi, 2.. C1..C8, inputs from 10, FAs from 16
LO, HI, C1, C2, C3 = 0, 1, 2, 3, 4
R_IN, G_IN, B_IN, X_IN, Y_IN = 10, 11, 12, 13, 14
FA_BASE = 16

class FA:
    __slots__ = ("mode", "ins", "id", "tag")
    def __init__(self, mode, ins, tag):
        self.mode, self.ins, self.id, self.tag = mode, list(ins), None, tag

order = []          # FAs in calculation order (ids are assigned from this list)
tag = ["misc"]

def fa(mode, ins):
    assert len(ins) <= 63, len(ins)
    f = FA(mode, ins, tag[0]); order.append(f); return f

def placeholder():
    """an FA created now, filled in later (for cells that are read before they are computed)"""
    f = FA(LO, [], tag[0]); return f

def emit(f, mode, ins):
    f.mode, f.ins, f.tag = mode, list(ins), tag[0]; order.append(f); return f

def NOT(a): return fa(HI, [a])
def OR(xs):
    xs = list(xs)
    while len(xs) > 63:
        xs = [fa(LO, xs[i:i + 63]) for i in range(0, len(xs), 63)]
    return fa(LO, xs)
def gate(v, na): return fa(na, [v, na])          # a ? v : 0   (na = NOT a)
def gate_not(v, a): return fa(a, [v, a])         # !a ? v : 0

def units(k2):
    """constant list for k2 half-units (k2 / 2 x U)"""
    k, half = divmod(k2, 2)
    return [C3] * (k // 32) + [C1] * (k % 32) + [C2] * half

def ge(x_list, k, sx=None):
    """K if (sum of x_list) >= k U (sums are whole multiples of U, +- less than U/2)"""
    if sx is None: sx = fa(HI, x_list)                         # K - x
    d = fa(HI, units(2 * k - 1) + [sx])                        # x - (k - 1/2) U
    g1 = fa(LO, [d] * 63)
    return fa(LO, [g1] * 63), sx

def hold(cell, new, sel, nsel):
    """cell = sel ? new : cell(previous pass)"""
    a = fa(sel, [cell, sel])                                   # old if not sel
    b = gate(new, nsel)                                        # new if sel
    return emit(cell, LO, [a, b])

# ---------------- decoders and pixel colour ----------------
tag[0] = "x decoder"
sxx = fa(HI, [X_IN])
Gx = [ge([X_IN], i + 1, sxx)[0] for i in range(NX)]
E = [gate_not(Gx[i], Gx[i + 1]) if i + 1 < NX else Gx[i] for i in range(NX)]
nE = [NOT(e) for e in E]

tag[0] = "y decoder"
syy = fa(HI, [Y_IN])
Gy = [ge([Y_IN], j + 1, syy)[0] for j in range(NY)]
Ey = [gate_not(Gy[j], Gy[j + 1]) if j + 1 < NY else Gy[j] for j in range(NY)]
P = [OR([Ey[j] for j in range(NY) if j % 3 == b]) for b in range(3)]
nP = [NOT(p) for p in P]

tag[0] = "colour"
light = [ge([c], THRESH)[0] for c in (R_IN, G_IN, B_IN)]       # channel >= 64
dark = fa(HI, light)                                           # none of them light
ndark = NOT(dark)

# ---------------- row banks (written by the pixel stream) ----------------
tag[0] = "row banks"
D = [[placeholder() for _ in range(NX)] for _ in range(3)]
V = [[placeholder() for _ in range(NX)] for _ in range(3)]
for x in range(NX):
    for b in range(3):
        sel = gate(P[b], nE[x])                                # E_x and P_b
        nsel = NOT(sel)
        hold(D[b][x], dark, sel, nsel)
        vnew = fa(ndark, [V[(b - 1) % 3][x], C1, ndark])       # dark ? V(row above) + U : 0
        hold(V[b][x], vnew, sel, nsel)

# ---------------- row processing (combinational over all columns) ----------------
Fw = [[placeholder() for _ in range(NX)] for _ in range(3)]   # latched flags per bank
Ft = [[placeholder() for _ in range(NX)] for _ in range(3)]

def by_phase(banks, shift, x):
    """value of bank (p - shift) mod 3 during phase p"""
    return OR([gate(banks[(p - shift) % 3][x], nP[p]) for p in range(3)])

tag[0] = "processing: bank select"
a = [by_phase(D, 1, x) for x in range(NX)]      # row y-1 dark
bb = [by_phase(D, 2, x) for x in range(NX)]     # row y-2 dark
Vq = [by_phase(V, 1, x) for x in range(NX)]     # vertical run up to row y-1
Fwp = [by_phase(Fw, 2, x) for x in range(NX)]   # flags of row y-2 runs
Ftp = [by_phase(Ft, 2, x) for x in range(NX)]
tag[0] = "processing: runs and flags"
na = [NOT(v) for v in a]
nb = [NOT(v) for v in bb]
L = []
for x in range(NX):
    L.append(fa(na[x], ([L[-1]] if x else []) + [C1, na[x]]))   # dark run length from the left
wide = [ge([L[x]], MIN_SIZE)[0] for x in range(NX)]
tall = [ge([Vq[x]], MIN_SIZE)[0] for x in range(NX)]
ab = [gate(bb[x], na[x]) for x in range(NX)]                  # dark in both rows
nab = [NOT(v) for v in ab]
cw = [fa(LO, [wide[x], gate(Fwp[x], nab[x])]) for x in range(NX)]
ct = [fa(LO, [tall[x], gate(Ftp[x], nab[x])]) for x in range(NX)]
Pw, Pt, PB = [], [], []
for x in range(NX):
    Pw.append(fa(na[x], [cw[x]] + ([Pw[-1]] if x else []) + [na[x]]))
    Pt.append(fa(na[x], [ct[x]] + ([Pt[-1]] if x else []) + [na[x]]))
    PB.append(fa(nb[x], [ab[x]] + ([PB[-1]] if x else []) + [nb[x]]))
Sw, St, SB = [None] * NX, [None] * NX, [None] * NX
for x in reversed(range(NX)):
    nxt = x + 1 < NX
    Sw[x] = fa(na[x], [cw[x]] + ([Sw[x + 1]] if nxt else []) + [na[x]])
    St[x] = fa(na[x], [ct[x]] + ([St[x + 1]] if nxt else []) + [na[x]])
    SB[x] = fa(nb[x], [ab[x]] + ([SB[x + 1]] if nxt else []) + [nb[x]])
Tw = [fa(LO, [Pw[x], Sw[x]]) for x in range(NX)]              # run totals, row y-1
Tt = [fa(LO, [Pt[x], St[x]]) for x in range(NX)]
cont = [fa(LO, [PB[x], SB[x]]) for x in range(NX)]            # row y-2 run continues
tag[0] = "processing: events"
ev = []
for x in range(NX):
    endb = gate_not(bb[x], bb[x + 1]) if x + 1 < NX else bb[x]  # right end of a row y-2 run
    e1 = gate_not(endb, cont[x])                               # ... that does not continue
    e2 = gate(e1, NOT(Fwp[x]))                                 # ... and is wide
    e3 = gate(e2, NOT(Ftp[x]))                                 # ... and tall
    ev.append(gate(C1, NOT(e3)))                               # U per finished dot
tag[0] = "flag latches"
for q in range(3):
    p = (q + 1) % 3                                            # row in bank q is processed in phase q+1
    for x in range(NX):
        hold(Fw[q][x], Tw[x], P[p], nP[p])
        hold(Ft[q][x], Tt[x], P[p], nP[p])

# ---------------- count and output ----------------
tag[0] = "count"
evsum = OR(ev)                                                 # sum of U per event (no clamp below K)
CNT = [placeholder() for _ in range(3)]
for p in range(3):
    hold(CNT[p], fa(LO, [CNT[(p - 1) % 3], evsum]), P[p], nP[p])
OUT = OR([gate(CNT[p], nP[p]) for p in range(3)])

# ---------------- write ----------------
for i, f in enumerate(order):
    f.id = FA_BASE + i
def sid(s): return s.id if isinstance(s, FA) else s
with open("netlist.txt", "w") as fo:
    fo.write(f"{len(order)} {sid(OUT)}\n")
    for f in order:
        fo.write(f"{sid(f.mode)} {len(f.ins)} " + " ".join(str(sid(s)) for s in f.ins) + "\n")

# statistics: FAs per block, entries, loops (reads of the same or a higher id), depth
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
lines = [f"columns {NX}, rows {NY} (incl. 2 blank)", f"FAs {len(order)}", f"list entries incl. ADD/SUB {entries}",
         f"loop entries (previous-pass reads) {loops}", f"dependency depth (levels) {max(depth.values())}"]
lines += [f"  {k:28s} {v:6d}" for k, v in cnt.items()]
open("netlist_stats.txt", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
