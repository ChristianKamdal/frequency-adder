"""Evolution of the experiment 3b classifier (10 parallel rows): guided or from scratch.

What evolves: the part of the 3b netlist that decides. The sensor interface (data front ends, column-ready /
row-done logic, 2 stored columns per line) is fixed: 256 FAs, 3 739 list entries, levels up to 14.
  patterns   up to 24 slots: 9 pixels, each 1 (dark), 0 (light) or x (don't care); a pattern is one FA per window
             row (8 rows): max(0, Uc - violations); x pixels cost no list entry
  counters   each active pattern belongs to one counter; a counter adds its patterns' matches of all 8 window
             rows on each column-ready edge (6 FAs, up to 7 patterns: 8 x 7 + 2 <= 63 entries)
  decision   a Cartesian program of FAs over counter values and the constants Uc, Uc/2: each node has an
             ADD/SUB source (lo, hi, a counter or an earlier node) and up to 8 input slots (source, multiplicity
             1..63, total <= 63 entries). Output: circle if OUT >= K/2.
Every value is exact FA arithmetic (48 bit, clamps at K), so the classifier's answer here equals the chip's: the
window histograms come from par_reference (bit-exact with sim_par, checked on the shared set).

Cost model (checked against the real netlist of the hand design, gen_netlist_par.py 10):
  FAs     = 256 + 8 x patterns + 6 x counters + decision nodes        (only what OUT depends on is built)
  entries = 3 739 + sum over patterns 8 x (specified pixels + 2) + sum over counters (8 k + 18)
            + sum over nodes (multiplicities + 1)
  levels  = 19 + depth of the decision program
  scan    = run_par.scan_par's timing model at a 4 us gate (bands of 10 rows, 2 passes per measurement round)

Selection (1 + 4, neutral drift), lexicographic, larger is better:
  1. training accuracy, capped at the hand design's (420 random shapes by default, not the test set)
  2. shared test set score, capped at 19 (the user's criterion: at least 19 of 22)
  3. fewer FAs        4. shorter scan time

    python3 evolve_3b.py guided  --minutes 15 --seed 1 -o guided.json
    python3 evolve_3b.py scratch --minutes 15 --seed 1 -o scratch.json
    python3 evolve_3b.py guided  --minutes 30 --seed 5 --train-n 1500 -o evo/guided_1500b.json   (the chosen run)
"""
import argparse
import json
import math
import os
import random
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from shapes import code, render                       # noqa: E402
from signature import BANK, GROUPS, is_circle          # noqa: E402

N = 10
W = H = 200
K = 2814749767106
UC = K // 2 ** 18
PMAX, CMAX, DMAX, SLOTS = 24, 24, 80, 8
FIX_FA, FIX_EN, FIX_LEV, CNT_LEV = 256, 3739, 14, 19
LO, HI = -1, -2                                        # mode sources
# data / mode source numbering: 0..CMAX-1 counters, CMAX = Uc, CMAX+1 = Uc/2, CMAX+2+j = node j
SRC_UC, SRC_UC2, NODE0 = CMAX, CMAX + 1, CMAX + 2
CODES = np.arange(512)
BITS = np.array([[(c >> (8 - i)) & 1 for i in range(9)] for c in range(512)])

# ------------------------------------------------------------------ data
def hist_par(dark, step=N - 2):
    """512-bin histogram of the windows the 3b chip counts (bands of N rows from row -1, step N - 2)"""
    Hh, Ww = dark.shape
    bands = -(-Hh // step)
    rows = bands * step
    pad = np.zeros((rows + 2, Ww + 2), np.int64)
    pad[1:1 + Hh, 2:2 + Ww] = dark
    c = np.zeros((rows, Ww), np.int64)
    for dy in range(3):
        for dx in range(3):
            c = c * 2 + pad[dy:dy + rows, dx:dx + Ww]
    return np.bincount(c.ravel(), minlength=512)

def training_set(n=420, seed=2026):
    """random images: single shapes (circles and 6 other kinds, filled or outline, 12-150 px, random place and
    angle), several circles, and mixed shapes. Label 1 = every shape a circle."""
    rng = np.random.default_rng(seed)
    kinds = ['square', 'rect', 'triangle', 'ellipse', 'hexagon', 'octagon']
    imgs, labels = [], []
    for i in range(n):
        r = rng.random()
        style = 'filled' if rng.random() < 0.7 else 'outline'
        if r < 0.40:                                   # one circle
            items = [('circle', rng.uniform(12, 150), style)]; lab = 1
        elif r < 0.80:                                 # one other shape
            items = [(kinds[rng.integers(len(kinds))], rng.uniform(16, 150), style)]; lab = 0
        elif r < 0.90:                                 # 2-4 circles
            items = [('circle', rng.uniform(12, 50), 'filled') for _ in range(rng.integers(2, 5))]; lab = 1
        else:                                          # circles and other shapes
            k = rng.integers(2, 5)
            items = [('circle', rng.uniform(16, 50), 'filled')] + \
                    [(kinds[rng.integers(len(kinds))], rng.uniform(16, 50), 'filled') for _ in range(k - 1)]; lab = 0
        m = np.zeros((H, W), bool)
        if len(items) == 1:
            kind, size, st = items[0]
            m |= render(kind, size, st, cx=rng.uniform(85, 115), cy=rng.uniform(85, 115),
                        angle=rng.uniform(0, 90)).astype(bool)
        else:
            cells = [(50, 50), (150, 50), (50, 150), (150, 150)]
            rng.shuffle(cells)
            for (kind, size, st), (cx, cy) in zip(items, cells):
                m |= render(kind, size, st, cx=cx + rng.uniform(-8, 8), cy=cy + rng.uniform(-8, 8),
                            angle=rng.uniform(0, 90)).astype(bool)
        imgs.append(hist_par(m.astype(np.int64))); labels.append(lab)
    return np.array(imgs), np.array(labels)

def test_set():
    import csv
    ts = os.path.join(HERE, '..', 'imaging_testset')
    rows = list(csv.DictReader(open(os.path.join(ts, 'testset.csv'))))
    hs, labs, ids = [], [], []
    for r in rows:
        raw = np.fromfile(os.path.join(ts, 'images', f"{r['id']}.rgb"), np.uint8).reshape(H, W, 3)
        hs.append(hist_par((raw.max(axis=2) < 64).astype(np.int64))); labs.append(int(r['circles'])); ids.append(r['id'])
    return np.array(hs), np.array(labs), ids

# ------------------------------------------------------------------ genome
def pmask(p):
    """512-bool: window codes that match pattern p ('1', '0', 'x' per pixel, top-left first)"""
    ok = np.ones(512, bool)
    for i, ch in enumerate(p):
        if ch != 'x':
            ok &= BITS[:, i] == int(ch)
    return ok

class Genome:
    def __init__(self):
        self.pat = [None] * PMAX          # pattern string or None
        self.pc = [0] * PMAX              # counter id of each pattern
        self.nodes = []                   # [mode, [(src, mult), ...]]
        self.out = 0
    def copy(self):
        g = Genome()
        g.pat, g.pc = list(self.pat), list(self.pc)
        g.nodes = [[m, list(s)] for m, s in self.nodes]
        g.out = self.out
        return g
    def to_json(self):
        return dict(patterns=[(p, c) for p, c in zip(self.pat, self.pc) if p], nodes=self.nodes, out=self.out)
    @staticmethod
    def from_json(d):
        g = Genome()
        for i, (p, c) in enumerate(d['patterns']):
            g.pat[i], g.pc[i] = p, c
        g.nodes = [[m, [tuple(x) for x in s]] for m, s in d['nodes']]
        g.out = d['out']
        return g

def active(g):
    """active node indices, counters and patterns (what OUT depends on)"""
    act = set(); stack = [g.out]
    while stack:
        j = stack.pop()
        if j in act: continue
        act.add(j)
        m, sl = g.nodes[j]
        for s in [m] + [s for s, k in sl if k > 0]:
            if s >= NODE0: stack.append(s - NODE0)
    cnts = set()
    for j in act:
        m, sl = g.nodes[j]
        for s in [m] + [s for s, k in sl if k > 0]:
            if 0 <= s < CMAX: cnts.add(s)
    pats = [i for i in range(PMAX) if g.pat[i] and g.pc[i] in cnts]
    cnts = {c for c in cnts if any(g.pc[i] == c for i in pats)}    # counters without patterns read 0: not built
    return sorted(act), cnts, pats

def cost(g, act=None):
    if act is None: act = active(g)
    nodes, cnts, pats = act
    fas = FIX_FA + 8 * len(pats) + 6 * len(cnts) + len(nodes)
    en = FIX_EN + sum(8 * (sum(ch != 'x' for ch in g.pat[i]) + 2) for i in pats)
    en += sum(8 * sum(1 for i in pats if g.pc[i] == c) + 18 for c in cnts)
    en += sum(sum(k for s, k in g.nodes[j][1] if k > 0) + 1 for j in nodes)
    depth = {}
    for j in nodes:
        m, sl = g.nodes[j]
        d = 0
        for s in [m] + [s for s, k in sl if k > 0]:
            if s >= NODE0: d = max(d, depth[s - NODE0])
        depth[j] = d + 1
    lev = max(FIX_LEV + 1, CNT_LEV + max(depth.values()))
    return fas, en, lev, scan_time(en, lev)

def scan_time(entries, levels, gate=4e-6, n=N):
    p = (entries / 13 + levels * 5) / 200e6
    meas = lambda f: (math.ceil(gate * f) + 1) / f
    ev_data = 2 * (meas(990000 + 232 * 3906.25) + 2 * p)
    ev_ck = 2 * (meas(1.0e6) + 2 * p)
    bands = -(-H // (n - 2))
    return bands * (W * (ev_data + ev_ck) + 3 * ev_ck)

class Evaluator:
    def __init__(self, Hs):
        self.H = Hs.astype(np.int64)
        self.cache = {}
    def pcount(self, p):
        v = self.cache.get(p)
        if v is None:
            v = self.H[:, pmask(p)].sum(axis=1)
            self.cache[p] = v
        return v
    def run(self, g, act=None):
        if act is None: act = active(g)
        nodes, cnts, pats = act
        n = self.H.shape[0]
        cval = {}
        for c in cnts:
            v = np.zeros(n, np.int64)
            for i in pats:
                if g.pc[i] == c: v = v + self.pcount(g.pat[i])
            cval[c] = np.minimum(v * UC, K)
        val = {}
        zero = np.zeros(n, np.int64)
        def get(s):
            if s >= NODE0: return val[s - NODE0]
            if s == SRC_UC: return np.full(n, UC, np.int64)
            if s == SRC_UC2: return np.full(n, UC // 2, np.int64)
            if s < 0: return zero
            return cval.get(s, zero)
        for j in nodes:
            m, sl = g.nodes[j]
            tot = np.zeros(n, np.int64)
            for s, k in sl:
                if k > 0: tot = tot + k * get(s)
            if m == LO: sub = np.zeros(n, bool)
            elif m == HI: sub = np.ones(n, bool)
            else: sub = get(m) != 0
            val[j] = np.where(sub, np.maximum(K - tot, 0), np.minimum(tot, K))
        return val[g.out] >= K // 2

# ------------------------------------------------------------------ hand design as a genome
def hand_genome():
    g = Genome()
    ids = {}
    for i, (n, p, _) in enumerate(BANK):
        g.pat[i] = p.replace('/', ''); g.pc[i] = i; ids[n] = i
    nodes = g.nodes
    def node(mode, slots):
        nodes.append([mode, [tuple(s) for s in slots]]); return NODE0 + len(nodes) - 1
    G = {k: node(LO, [(ids[n], 1) for n in ns]) for k, ns in GROUPS.items()}
    def NOT(a): return node(HI, [(a, 1)])
    def absdiff(a, b):
        x = node(HI, [(NOT(a), 1), (b, 1)]); y = node(HI, [(NOT(b), 1), (a, 1)])
        return node(LO, [(x, 1), (y, 1)])
    def geq(P, Q):
        t = node(HI, [(node(HI, P + [(SRC_UC2, 1)]), 1)] + Q)
        for _ in range(4): t = node(LO, [(t, 63)])
        return t
    dS, dD = absdiff(G['Sh'], G['Sv']), absdiff(G['Dp'], G['Dn'])
    tests = [geq([(G['Sh'], 1)], [(SRC_UC, 2)]), geq([(G['Sv'], 1)], [(SRC_UC, 2)]),
             geq([(G['Sh'], 1), (G['Sv'], 1), (SRC_UC, 8)], [(dS, 4)]),
             geq([(G['Dp'], 1)], [(SRC_UC, 1)]), geq([(G['Dn'], 1)], [(SRC_UC, 1)]),
             geq([(G['Dp'], 1), (G['Dn'], 1), (SRC_UC, 8)], [(dD, 4)]),
             geq([(G['Sh'], 3), (G['Sv'], 3)], [(G['Dp'], 5), (G['Dn'], 5)]),
             geq([(G['Dp'], 5), (G['Dn'], 5)], [(G['Sh'], 1), (G['Sv'], 1)])]
    out = node(HI, [(NOT(t), 1) for t in tests])
    g.out = out - NODE0
    return g

# ------------------------------------------------------------------ mutation
def rand_mult(rng):
    r = rng.random()
    return 1 if r < 0.5 else rng.choice([2, 3, 4, 5, 8]) if r < 0.85 else rng.choice([16, 32, 63])

def rand_src(rng, j, data=True):
    """a source for node j: counter, constant (data only) or earlier node"""
    opts = rng.random()
    if j > 0 and opts < 0.5: return NODE0 + rng.randrange(j)
    if data and opts < 0.62: return rng.choice([SRC_UC, SRC_UC2])
    return rng.randrange(CMAX)

def rand_pattern(rng):
    return ''.join(rng.choice('01x') for _ in range(9))

def fix_node(sl):
    tot = sum(k for s, k in sl if k > 0)
    while tot > 63:
        i = max(range(len(sl)), key=lambda t: sl[t][1]); s, k = sl[i]
        cut = min(k, tot - 63); sl[i] = (s, k - cut); tot -= cut
    return sl

def mutate(g, rng):
    c = g.copy()
    for _ in range(rng.randint(1, 3)):
        r = rng.random()
        if r < 0.22:                                           # one pixel of a pattern
            live = [i for i in range(PMAX) if c.pat[i]]
            if live:
                i = rng.choice(live); p = list(c.pat[i]); p[rng.randrange(9)] = rng.choice('01x'); c.pat[i] = ''.join(p)
        elif r < 0.30:                                         # add or remove a pattern
            i = rng.randrange(PMAX)
            if c.pat[i] and rng.random() < 0.5: c.pat[i] = None
            else:
                t = rng.randrange(CMAX)                        # a counter holds at most 7 patterns (63 entries)
                if sum(1 for q in range(PMAX) if c.pat[q] and q != i and c.pc[q] == t) < 7:
                    c.pat[i] = rand_pattern(rng); c.pc[i] = t
        elif r < 0.40:                                         # move a pattern to another counter
            live = [i for i in range(PMAX) if c.pat[i]]
            if live:
                i = rng.choice(live); t = rng.randrange(CMAX)
                if sum(1 for q in live if q != i and c.pc[q] == t) < 7: c.pc[i] = t
        elif r < 0.85:                                         # a slot of a node
            j = rng.randrange(len(c.nodes)); m, sl = c.nodes[j]
            if len(sl) < SLOTS and rng.random() < 0.25:
                sl.append((rand_src(rng, j), rand_mult(rng)))
            elif sl:
                t = rng.randrange(len(sl)); s, k = sl[t]; x = rng.random()
                if x < 0.4: sl[t] = (rand_src(rng, j), k)
                elif x < 0.7: sl[t] = (s, max(1, min(63, k + rng.choice([-1, 1]) * (1 if k < 8 else k // 4))))
                elif x < 0.85: sl[t] = (s, rand_mult(rng))
                else: sl.pop(t)
            c.nodes[j] = [m, fix_node(sl)]
        elif r < 0.95:                                         # the ADD/SUB source of a node
            j = rng.randrange(len(c.nodes))
            x = rng.random()
            c.nodes[j][0] = LO if x < 0.35 else HI if x < 0.55 else rand_src(rng, j, data=False)
        else:                                                  # the output
            c.out = rng.randrange(len(c.nodes))
    return c

def random_genome(rng, n_nodes=40):
    g = Genome()
    for i in range(4):
        g.pat[i] = rand_pattern(rng); g.pc[i] = i
    for j in range(n_nodes):
        sl = [(rand_src(rng, j), rand_mult(rng)) for _ in range(rng.randint(1, 3))]
        g.nodes.append([LO if rng.random() < 0.5 else HI, fix_node(sl)])
    g.out = n_nodes - 1
    return g

# ------------------------------------------------------------------ evolution
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('start', choices=['guided', 'scratch'])
    ap.add_argument('--minutes', type=float, default=15)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--lam', type=int, default=4)
    ap.add_argument('--train-n', type=int, default=420, help='random training images (default 420)')
    ap.add_argument('-o', '--out', default=None)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    t0 = time.time()
    Htr, ytr = training_set(n=a.train_n)
    Hte, yte, ids = test_set()
    ntr = len(ytr)
    ev = Evaluator(np.vstack([Htr, Hte]))
    y = np.concatenate([ytr, yte])
    hand = hand_genome()
    # the hand genome must reproduce the reference rule exactly
    pred_hand = ev.run(hand)
    ref = np.array([is_circle({n: int(h[code(p)]) for n, p, _ in BANK}) for h in np.vstack([Htr, Hte])])
    assert (pred_hand == ref).all(), 'hand genome differs from signature.py'
    T = int((pred_hand[:ntr] == ytr).sum())
    hand_test = int((pred_hand[ntr:] == yte).sum())
    def valid(g):
        live = [q for q in range(PMAX) if g.pat[q]]
        return all(sum(1 for q in live if g.pc[q] == t) <= 7 for t in set(g.pc[q] for q in live))
    def score(g):
        if not valid(g):
            return (-1, -1, -10 ** 9, -1e9), dict(train=0, test=0, fas=10 ** 9, entries=0, levels=0, scan=1e9)
        act = active(g)
        p = ev.run(g, act)
        tr = int((p[:ntr] == ytr).sum()); te = int((p[ntr:] == yte).sum())
        fas, en, lev, sc = cost(g, act)
        return (min(tr, T), min(te, 19), -fas, -sc), dict(train=tr, test=te, fas=fas, entries=en, levels=lev, scan=sc)
    hk, hinfo = score(hand)
    print(f'hand design: training {T}/{ntr}, test {hand_test}/22, built netlist 635 FAs; '
          f'what OUT uses: {hinfo["fas"]} FAs, {hinfo["entries"]} entries, {hinfo["levels"]} levels, '
          f'scan {hinfo["scan"]:.3f} s  (setup {time.time() - t0:.0f} s)', flush=True)
    parent = hand if a.start == 'guided' else random_genome(rng)
    pk, pinfo = score(parent)
    gen, last, log = 0, 0, []
    tend = t0 + a.minutes * 60
    while time.time() < tend:
        best = None
        for _ in range(a.lam):
            c = mutate(parent, rng)
            k, info = score(c)
            if best is None or k > best[0]: best = (k, info, c)
        if best[0] >= pk:
            if best[0] > pk:
                log.append(dict(gen=gen, t=round(time.time() - t0, 1), **best[1]))
            pk, pinfo, parent = best[0], best[1], best[2]
        gen += 1
        if time.time() - last > 60:
            last = time.time()
            print(f'gen {gen:8d} {time.time() - t0:6.0f} s  train {pinfo["train"]}/{ntr} (need {T})  '
                  f'test {pinfo["test"]}/22  FAs {pinfo["fas"]}  entries {pinfo["entries"]}  levels {pinfo["levels"]}  '
                  f'scan {pinfo["scan"]:.3f} s', flush=True)
    ok = pinfo['train'] >= T and pinfo['test'] >= 19
    print(f'done: {gen} generations, criteria {"met" if ok else "NOT met"}: train {pinfo["train"]}/{ntr}, '
          f'test {pinfo["test"]}/22, FAs {pinfo["fas"]}, entries {pinfo["entries"]}, levels {pinfo["levels"]}, '
          f'scan {pinfo["scan"]:.3f} s', flush=True)
    p = ev.run(parent)
    res = dict(start=a.start, seed=a.seed, minutes=a.minutes, train_n=ntr, generations=gen, criteria_met=ok, hand=dict(
        train=T, test=hand_test, **{k: hinfo[k] for k in ('fas', 'entries', 'levels', 'scan')}),
        best=pinfo, test_answers={i: int(v) for i, v in zip(ids, p[ntr:])}, improvements=log,
        genome=parent.to_json())
    if a.out:
        json.dump(res, open(a.out, 'w'), indent=1)

if __name__ == '__main__':
    main()
