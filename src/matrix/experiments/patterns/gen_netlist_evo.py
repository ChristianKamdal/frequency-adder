"""Builds the full experiment 3b netlist (10 parallel rows) around an evolved classifier (evolve_3b.py).

The sensor interface is the same as gen_netlist_par.py (data front ends, column-ready / row-done logic, two
stored columns per line); the pattern bank, counters and decision come from the genome. Only what the output
depends on is built. The output reads as "circle" when OUT >= K/2 (sim_par.c prints circle 1 / 0 that way).

    python3 gen_netlist_evo.py evo/guided_s1.json   -> netlist_evo_<name>.txt, _probes.txt, _stats.txt
"""
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evolve_3b as E                                  # noqa: E402

src = sys.argv[1]
name = os.path.splitext(os.path.basename(src))[0]
gen = E.Genome.from_json(json.load(open(src))['genome'])
nodes_act, cnts_act, pats_act = E.active(gen)

N = E.N
K = E.K
UC = E.UC
LO, HI = 0, 1
C1, C2, C3, C4, C5, C6, C7, C8 = range(2, 10)
IN0 = 10
DATA = [IN0 + i for i in range(N)]
CK, RD = IN0 + N, IN0 + N + 1
NIN = N + 2
FA_BASE = IN0 + NIN
U = round(2 ** 48 * 7812.5 / 2e8)
CONSTS = {C1: U, C2: U // 2, C3: 32 * U, C4: U // 4, C5: -1, C6: UC, C7: UC // 2, C8: K - UC}
CK_Q = 717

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
def gate(v, na): return fa(na, [v, na])
def gate_not(v, a): return fa(a, [v, a])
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
def hold_clr(cell, new, sel, nsel, clr):
    a = fa(sel, [cell, sel]); b = gate(new, nsel)
    return emit(cell, clr, [a, b, clr])

# ---------------- sensor interface (as gen_netlist_par.py) ----------------
tag[0] = "clock and row done"
ck = ge_q(CK, CK_Q); nck = NOT(ck)
prev = placeholder(); edge = gate_not(ck, prev); nedge = NOT(edge); emit(prev, LO, [ck])
rd = ge_q(RD, CK_Q)
tag[0] = "data front ends"
dark = []
for i in range(N):
    diff = fa(HI, [fa(HI, [DATA[i]]), C5])
    dark.append(NOT(ge_q(diff, 131)))
tag[0] = "column stages"
M1 = [placeholder() for _ in range(N)]; S1 = [placeholder() for _ in range(N)]
M2 = [placeholder() for _ in range(N)]; S2 = [placeholder() for _ in range(N)]
for i in range(N):
    hold_clr(M1[i], dark[i], edge, nedge, rd); hold_clr(M2[i], S1[i], edge, nedge, rd)
for i in range(N):
    hold_clr(S1[i], M1[i], nck, ck, rd); hold_clr(S2[i], M2[i], nck, ck, rd)
nS1 = [NOT(s) for s in S1]; nS2 = [NOT(s) for s in S2]; ndark = [NOT(d) for d in dark]

# ---------------- evolved pattern bank ----------------
tag[0] = "pattern bank"
inc = {i: [] for i in pats_act}
for r in range(N - 2):
    taps, ntaps = [], []
    for line in (r, r + 1, r + 2):
        taps += [S2[line], S1[line], dark[line]]; ntaps += [nS2[line], nS1[line], ndark[line]]
    for i in pats_act:
        viol = [ntaps[k] if ch == '1' else taps[k] for k, ch in enumerate(gen.pat[i]) if ch != 'x']
        inc[i].append(fa(HI, viol + [C8]))

# ---------------- evolved counters ----------------
tag[0] = "counters"
cnt = {}
for c in sorted(cnts_act):
    incs = [f for i in pats_act if gen.pc[i] == c for f in inc[i]]
    cm, cs = placeholder(), placeholder()
    a = fa(edge, [cm, edge]); b = fa(nedge, [cs] + incs + [nedge]); emit(cm, LO, [a, b])
    a2 = fa(nck, [cs, nck]); b2 = gate(cm, ck); emit(cs, LO, [a2, b2])
    cnt[c] = cs

# ---------------- evolved decision ----------------
tag[0] = "decision"
built = {}
def source(s, data=True):
    if s >= E.NODE0: return built[s - E.NODE0]
    if s == E.SRC_UC: return C6
    if s == E.SRC_UC2: return C7
    if s == E.LO: return LO
    if s == E.HI: return HI
    return cnt.get(s)                                  # None: counter without patterns (reads 0)
for j in nodes_act:
    m, sl = gen.nodes[j]
    mode = source(m, data=False)
    if mode is None: mode = LO
    ins = []
    for s, k in sl:
        if k > 0:
            x = source(s)
            if x is not None: ins += [x] * k
    built[j] = fa(mode, ins)
OUT = built[gen.out]

# ---------------- write ----------------
for i, f in enumerate(order):
    f.id = FA_BASE + i
def sid(s): return s.id if isinstance(s, FA) else s
base = f"netlist_evo_{name}"
with open(f"{base}.txt", "w") as fo:
    fo.write(f"{len(order)} {sid(OUT)} {len(CONSTS)} {NIN}\n")
    for idx, v in CONSTS.items():
        fo.write(f"{idx} {v}\n")
    for f in order:
        fo.write(f"{sid(f.mode)} {len(f.ins)} " + " ".join(str(sid(s)) for s in f.ins) + "\n")
with open(f"{base}_probes.txt", "w") as fo:
    for c, f in cnt.items():
        fo.write(f"c{c} {sid(f)}\n")
from collections import Counter
cc = Counter(f.tag for f in order)
entries = sum(len(f.ins) + 1 for f in order)
depth = {}
for f in order:
    dd = 0
    for s in f.ins + [f.mode]:
        if isinstance(s, FA) and s.id < f.id: dd = max(dd, depth[s.id])
    depth[f.id] = dd + 1
lines = [f"evolved classifier {name}: {N} parallel row lines + column-ready + row-done ({NIN} inputs)",
         f"FAs {len(order)}", f"list entries incl. ADD/SUB {entries}", f"dependency depth (levels) {max(depth.values())}",
         f"patterns {len(pats_act)}: " + ", ".join(f"{gen.pat[i][0:3]}/{gen.pat[i][3:6]}/{gen.pat[i][6:9]}->c{gen.pc[i]}" for i in pats_act),
         f"counters {len(cnts_act)}, decision FAs {len(nodes_act)}"]
lines += [f"  {k:28s} {v:6d}" for k, v in cc.items()]
open(f"{base}_stats.txt", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
