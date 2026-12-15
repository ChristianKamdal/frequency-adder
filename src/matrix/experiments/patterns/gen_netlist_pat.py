"""FA netlist for experiment 3: 3x3 pattern bank and circle signature on the one-line pixel stream.

Input: the self-clocked line of the imaging experiment, version 2 (one input):
    f_clk, pixel, f_clk, pixel, ...   raster order, then 2 white rows
    pixel = f_clk + (g + 2) * D       g = grey 0..255, D = 3 906.25 Hz
f_clk is either FIXED (written over SPI into constant C5 before the run; this experiment's default) or
LEARNED (the lowest frequency seen, as in version 2) for comparison:

    python3 gen_netlist_pat.py [columns] [rows] [fixed|learned]
        fixed   -> netlist_pat.txt, netlist_pat_probes.txt, netlist_pat_stats.txt
        learned -> netlist_pat_learned.txt, netlist_pat_learned_probes.txt, netlist_pat_learned_stats.txt

Blocks (every FA an unchanged frequency adder, logic K / 0):
  line front end   diff = f - f_clk, clk = diff < 1 D, active = pixel on the line, peak since the last clk,
                   dark = peak < 65.5 D; the dark bit is latched in Px while the pixel is on the line
  window           shift chain of 2W + 3 master/slave stages, moved one step per clk tick:
                   stage k holds the pixel of k ticks ago, so the 3x3 window is stages
                   1-3 (row y), W+1..W+3 (row y-1), 2W+1..2W+3 (row y-2). No column or row counter.
  pattern bank     22 patterns (14 from the sketch, 8 added edges); a pattern is one FA:
                   inc = max(0, Uc - sum of violations), a violation is a window pixel that differs
                   from the pattern (K), so inc = Uc on an exact match, else 0
  counters         per pattern a master/slave pair: on each clk tick, count += inc of the window
  signature        group sums Sh, Sv, Dp, Dn and the 9 comparisons of the circle rule (signature.py);
                   output = K (2 MHz) for "circle", 0 otherwise. Counts in units Uc = K / 2^18 (7.6 Hz).
"""
import sys
sys.path.insert(0, __import__('os').path.dirname(__file__) or '.')
from signature import BANK, GROUPS

W = int(sys.argv[1]) if len(sys.argv) > 1 else 200
NY = (int(sys.argv[2]) if len(sys.argv) > 2 else 200) + 2
MODE = sys.argv[3] if len(sys.argv) > 3 else 'fixed'
assert MODE in ('fixed', 'learned')

K = 2814749767106                  # floor(2^48 / 100)
UC = K // 2 ** 18                  # count unit
# sources: 0 lo, 1 hi, 2..9 C1..C8, 10 line input, FAs from 16
LO, HI = 0, 1
C1, C2, C3, C4, C5, C6, C7, C8 = range(2, 10)      # U, U/2, 32U, U/4, f_clk, Uc, Uc/2, K - Uc
LINE, FA_BASE = 10, 16
U = round(2 ** 48 * 7812.5 / 2e8)
CONSTS = {C1: U, C2: U // 2, C3: 32 * U, C4: U // 4, C5: -1, C6: UC, C7: UC // 2, C8: K - UC}   # -1: f_clk (SPI)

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
def OR(xs):
    xs = list(xs)
    while len(xs) > 63:
        xs = [fa(LO, xs[i:i + 63]) for i in range(0, len(xs), 63)]
    return fa(LO, xs)
def gate(v, na): return fa(na, [v, na])          # a ? v : 0
def gate_not(v, a): return fa(a, [v, a])         # !a ? v : 0
def hold(cell, new, sel, nsel):
    a = fa(sel, [cell, sel]); b = gate(new, nsel)
    return emit(cell, LO, [a, b])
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
    """K if sum(P) >= sum(Q) (whole multiples of Uc, sums below K), else 0"""
    t = fa(HI, [fa(HI, list(P) + [C7])] + list(Q))      # max(0, P + Uc/2 - Q)
    return gain(t, 4)

# ---------------- line front end ----------------
tag[0] = "line front end"
nD = fa(HI, [LINE])
Dp_ = fa(LO, [LINE] * 63)
nDp = NOT(Dp_)
if MODE == 'learned':
    Mc = placeholder()
    cand = gate(nD, nDp)
    up = fa(HI, [fa(HI, [cand]), Mc])
    emit(Mc, LO, [Mc, up])
    fclk = fa(HI, [Mc])
else:
    fclk = C5
diff = fa(HI, [nD, fclk])                       # max(0, f - f_clk)
far = ge_q(diff, 2)
clk = gate_not(Dp_, far)
nclk = NOT(clk)
active = gate(far, nDp)
nact = NOT(active)
Pk = placeholder()
upk = fa(HI, [fa(HI, [diff]), Pk])
emit(Pk, clk, [fa(LO, [Pk, upk]), clk])
light = ge_q(Pk, 131)
dark = NOT(light)
Px = placeholder()
hold(Px, dark, active, nact)                    # the pixel's dark bit, kept through the following clk

# ---------------- window: shift chain ----------------
tag[0] = "window shift chain"
NST = 2 * W + 3
Am = [None] + [placeholder() for _ in range(NST)]
Bs = [None] + [placeholder() for _ in range(NST)]
for k in range(1, NST + 1):
    hold(Am[k], Px if k == 1 else Bs[k - 1], clk, nclk)
for k in range(1, NST + 1):
    hold(Bs[k], Am[k], nclk, clk)
taps = [Bs[2 * W + 3], Bs[2 * W + 2], Bs[2 * W + 1],     # top row, left to right
        Bs[W + 3], Bs[W + 2], Bs[W + 1],
        Bs[3], Bs[2], Bs[1]]
ntaps = [NOT(t) for t in taps]

# ---------------- pattern bank and counters ----------------
tag[0] = "pattern bank"
inc = {}
for n, p, _ in BANK:
    bits = p.replace('/', '')
    viol = [ntaps[i] if b == '1' else taps[i] for i, b in enumerate(bits)]
    inc[n] = fa(HI, viol + [C8])                          # max(0, Uc - violations)
tag[0] = "counters"
cnt = {}
for n, _, _ in BANK:
    cm, cs = placeholder(), placeholder()
    hold(cm, fa(LO, [cs, inc[n]]), clk, nclk)              # on a tick: count + this window
    hold(cs, cm, nclk, clk)
    cnt[n] = cs

# ---------------- signature ----------------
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
OUT = fa(HI, [NOT(t) for t in tests])                      # all tests pass -> K

# ---------------- write ----------------
NAME = "netlist_pat" if MODE == "fixed" else "netlist_pat_learned"
for i, f in enumerate(order):
    f.id = FA_BASE + i
def sid(s): return s.id if isinstance(s, FA) else s
with open(f"{NAME}.txt", "w") as fo:
    fo.write(f"{len(order)} {sid(OUT)} {len(CONSTS)}\n")
    for idx, v in CONSTS.items():
        fo.write(f"{idx} {v}\n")
    for f in order:
        fo.write(f"{sid(f.mode)} {len(f.ins)} " + " ".join(str(sid(s)) for s in f.ins) + "\n")
with open(f"{NAME}_probes.txt", "w") as fo:
    for n, _, _ in BANK:
        fo.write(f"{n} {sid(cnt[n])}\n")
    for g in G:
        fo.write(f"{g} {sid(G[g])}\n")
    fo.write(f"fclk {sid(fclk)}\n")

from collections import Counter
c = Counter(f.tag for f in order)
entries = sum(len(f.ins) + 1 for f in order)
loops = sum(1 for f in order for s in f.ins + [f.mode] if isinstance(s, FA) and s.id >= f.id)
depth = {}
for f in order:
    dd = 0
    for s in f.ins + [f.mode]:
        if isinstance(s, FA) and s.id < f.id: dd = max(dd, depth[s.id])
    depth[f.id] = dd + 1
lines = [f"columns {W}, rows {NY} (incl. 2 blank), f_clk {MODE}", f"FAs {len(order)}",
         f"list entries incl. ADD/SUB {entries}", f"loop entries (previous-pass reads) {loops}",
         f"dependency depth (levels) {max(depth.values())}", f"constants C1..C8 used: {len(CONSTS)}"]
lines += [f"  {k:28s} {v:6d}" for k, v in c.items()]
open(f"{NAME}_stats.txt", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
