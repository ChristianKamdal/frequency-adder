"""Evolution of a letter / digit reader on the 3b sensor interface (10 parallel rows, column-ready, row-done).

Two steps:
  step 1  basic shapes: 3 x 3 patterns (pixels 1 dark, 0 light, x don't care), counted per frame
  step 2  alignment: the same patterns also counted per zone of the character's box: top / bottom third
          (pattern flag y) and left / right third (flag x); the middle thirds are whole - top - bottom, so a
          linear reader needs no counter for them
plus the box's height h and width w. The reader is linear: 36 integer scores
      S_c = sum_f W[c, f] * F_f        (F = the counters, h, w, each counted in its own unit 1, 8, 64 or 512)
and the chip shows the character with the highest score. Every feature divided by h * w would be scale-free;
the division is common to all 36 scores, so the chip never does it (argmax is unchanged).

Output (user, 2026-12-15): 8 channels x 5 bands in 1-2 MHz = 40 codes. Character n (0-9, A-Z) is shown on
channel n // 5 at the band centre 1.1 + 0.2 (n % 5) MHz; the other channels are 0 Hz. A tie for the highest
score lights two codes and counts as wrong.

What evolves: the pattern set and its y / x flags, and Q (the largest weight). The weights are trained for each
candidate (multinomial logistic regression on the scale-free features, then rounded to integers in [-Q, Q] with a
unit per feature), so the fitness is the integer reader's accuracy, exactly as the chip computes it.

Selection (1 + 4, neutral drift), lexicographic:
  1. validation accuracy (images not used for the weights), capped at the start design's
  2. fewer FAs    3. shorter scan time
Mode 'step1' never sets flags (counts per frame only); 'step2' may. Start 'guided' = the 22 patterns of
experiment 3 / 3b (all flags in step2), 'scratch' = 6 random patterns. Both are held to the same bar: the
validation accuracy of the 22-pattern start (capped there, then fewer FAs).

    python3 evolve_letters.py step2 guided --minutes 20 --seed 1 -o evo/step2_guided.json
"""
import argparse
import json
import math
import os
import random
import sys
import time

import numpy as np
from scipy.optimize import minimize

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from make_letters import CHARS, load, W as FW, H as FH, N          # noqa: E402

NC = len(CHARS)
BITS = np.array([[(c >> (8 - i)) & 1 for i in range(9)] for c in range(512)])
UNITS = (1, 7 * 8 ** 3)          # unit per feature = base 8^k (k = 0..3) x multiplicity 1..7 (smallest, largest)
PMAX = 24
# cost model constants (see README; the interface part checked against the built netlists)
FIX = {'step1': {'a': (0, 0), 'b': (0, 0)}, 'step2': {'a': (0, 0), 'b': (0, 0)}}
IF_FA, IF_EN, CNT_LEV = 256, 3739, 19                               # 3b interface (N = 10)

HAND = ['000010000', '000111000', '010010010', '001010100', '100010001', '111111111', '111111110', '111111011',
        '110111111', '011111111', '110100000', '011001000', '000001011', '000100110',
        '000000111', '111000000', '100100100', '001001001', '000001011', '110100000', '011001000', '000100110']

def pmask(p):
    ok = np.ones(512, bool)
    for i, ch in enumerate(p):
        if ch != 'x':
            ok &= BITS[:, i] == int(ch)
    return ok

def hand_bank():
    sys.path.insert(0, os.path.join(HERE, '..', 'patterns'))
    from signature import BANK
    return [p.replace('/', '') for _, p, _ in BANK]

class Data:
    def __init__(self, d):
        self.hy = d['hy'].astype(np.int64); self.hx = d['hx'].astype(np.int64)
        self.whole = self.hy.sum(1)
        self.h = d['h'].astype(np.int64); self.w = d['w'].astype(np.int64); self.y = d['y']
        self.hw = (self.h * self.w).astype(float)
        self.cache = {}
    def counts(self, p):
        v = self.cache.get(p)
        if v is None:
            m = pmask(p).astype(np.int64)
            v = (self.whole @ m, self.hy[:, 0] @ m, self.hy[:, 2] @ m, self.hx[:, 0] @ m, self.hx[:, 2] @ m)
            self.cache[p] = v
        return v
    def raw(self, g):
        cols = [self.h, self.w]
        for p, fy, fx in g.pats:
            wh, t, b, l, r = self.counts(p)
            cols.append(wh)
            if fy: cols += [t, b]
            if fx: cols += [l, r]
        return np.stack(cols, 1)

def colkeys(g):
    k = ['h', 'w']
    for p, fy, fx in g.pats:
        k.append(p + ':all')
        if fy: k += [p + ':top', p + ':bottom']
        if fx: k += [p + ':left', p + ':right']
    return k

class Genome:
    def __init__(self, pats, Q=7):
        self.pats = [list(x) for x in pats]; self.Q = Q
    def copy(self): return Genome([list(x) for x in self.pats], self.Q)
    def to_json(self): return {'patterns': [[p, int(fy), int(fx)] for p, fy, fx in self.pats], 'Q': self.Q}
    @staticmethod
    def from_json(d): return Genome([[p, bool(fy), bool(fx)] for p, fy, fx in d['patterns']], d['Q'])

def unit_groups(keys):
    """column groups that share one base unit 8^k: a pattern's whole / left / right counters (they count the
    same pattern FAs, only on different edges); top, bottom, h and w on their own"""
    groups = {}
    for j, k in enumerate(keys):
        p, _, kind = k.partition(':')
        g = p + ':alr' if kind in ('all', 'left', 'right') else k
        groups.setdefault(g, []).append(j)
    return list(groups.values())

def softmax_fit(X, y, l2=1.0, iters=150, W0=None):
    n, f = X.shape
    Y = np.eye(NC)[y]
    def fg(wv):
        Wm = wv.reshape(NC, f)
        Z = X @ Wm.T; Z -= Z.max(1, keepdims=True)
        P = np.exp(Z); P /= P.sum(1, keepdims=True)
        loss = -np.log(P[np.arange(n), y] + 1e-12).sum() + 0.5 * l2 * (Wm ** 2).sum()
        G = (P - Y).T @ X + l2 * Wm
        return loss, G.ravel()
    w0 = np.zeros(NC * f) if W0 is None else W0.ravel()
    r = minimize(fg, w0, jac=True, method='L-BFGS-B', options={'maxiter': iters})
    return r.x.reshape(NC, f)

def train(g, tr, iters=150, warm=None):
    """integer weights Wq (NC x F) and feature units c (F) for genome g; warm = (keys, standardized float W)
    of the parent: its columns start the fit, so fewer iterations are needed"""
    R = tr.raw(g); X = R / tr.hw[:, None]
    s = X.std(0)
    s = np.where(s > 0, s, 1.0)
    keys = colkeys(g)
    W0 = None
    if warm is not None:
        pk = {k: i for i, k in enumerate(warm[0])}
        W0 = np.zeros((NC, len(keys)))
        for j, k in enumerate(keys):
            if k in pk: W0[:, j] = warm[1][:, pk[k]]
    Wf = softmax_fit(X / s, tr.y, iters=iters, W0=W0)
    g.float_w = (keys, Wf)
    Wt = Wf / s                                               # weights on raw / (h w)
    Wt[:, X.std(0) == 0] = 0
    t = np.abs(Wt).max(0)
    rel = np.maximum(t / t.max() * UNITS[-1], 1.0)           # wanted unit per feature: the largest weights get 3584
    c = np.ones(len(keys))
    for grp in unit_groups(keys):                             # counters that share their pattern FAs share a base
        k = max(0, min(3, int(math.floor(math.log(rel[grp].max(), 8) + 1e-9))))
        for j in grp:
            c[j] = 8 ** k * min(7, max(1, int(round(rel[j] / 8 ** k))))
    Wp = Wt / c
    Wq = np.round(Wp / np.abs(Wp).max() * g.Q).astype(np.int64)
    return Wq, c.astype(np.int64)

def predict(g, Wq, c, d):
    S = (d.raw(g) * c) @ Wq.T
    top = S.max(1)
    win = S.argmax(1)
    tie = (S == top[:, None]).sum(1) > 1
    return np.where(tie, -1, win), S

def accuracy(g, Wq, c, d):
    p, _ = predict(g, Wq, c, d)
    return float(np.mean(p == d.y))

# ------------------------------------------------------------------ cost model
def score_bits(S):
    """unit exponent E (K = 2^E units) so that offset scores fit: span < 2^(E-1)"""
    span = int(S.max() - S.min()) + 2
    E = 18
    while span >= 2 ** (E - 1): E += 2
    return E

def gain_plan(E):
    """multiplicities of the gain stages that turn a 1-unit difference into >= K"""
    st, tot = [], 1
    while tot < 2 ** E:
        m = 63 if tot * 63 < 2 ** E else -(-2 ** E // tot)
        st.append(m); tot *= m
    return st

def cost(g, Wq, c, E, mode='step2', src='a'):
    fas = IF_FA; en = IF_EN
    for p, fy, fx in g.pats:
        spec = sum(ch != 'x' for ch in p)
        fas += 8 + 6; en += 8 * (spec + 2) + 26
        if fy: fas += 2 * (8 + 6); en += 2 * (8 * (spec + 3) + 26)
        if fx: fas += 2 * 7; en += 2 * 28
    pos = np.clip(Wq, 0, None).sum(1); neg = np.clip(-Wq, 0, None).sum(1)
    sfa = np.ceil(pos / 62) + np.ceil(neg / 62) + 2
    fas += int(sfa.sum()); en += int((pos + neg).sum() + 4 * NC)
    gp = gain_plan(E)
    fas += 105 + 1 + NC * (1 + len(gp) + 1) + 8 + 5
    en += 105 * 4 + NC * (3 + sum(m + 1 for m in gp) + 3) + 8 * 6 + 5 * 13
    fx_fa, fx_en = FIX[mode][src]
    fas += fx_fa; en += fx_en
    lev = CNT_LEV + int(np.max(np.ceil(np.maximum(pos, neg) / 62))) + 2 + 1 + 18 + 1 + len(gp) + 2
    scans = 2 if (mode == 'step2' and src == 'a') else 1
    return fas, en, lev, scans * scan_time(en, lev)

def scan_time(entries, levels, gate=4e-6):
    p = (entries / 13 + levels * 5) / 200e6
    meas = lambda f: (math.ceil(gate * f) + 1) / f
    ev_data = 2 * (meas(990000 + 232 * 3906.25) + 2 * p)
    ev_ck = 2 * (meas(1.0e6) + 2 * p)
    bands = -(-FH // (N - 2))
    return bands * (FW * (ev_data + ev_ck) + 3 * ev_ck)

# ------------------------------------------------------------------ evolution
def rand_pattern(rng):
    while True:
        p = ''.join(rng.choice('01x') for _ in range(9))
        if '1' in p and sum(ch != 'x' for ch in p) >= 2: return p

def mutate(g, rng, mode):
    c = g.copy()
    k = rng.random()
    if k < 0.45 and c.pats:                                   # change a pixel
        i = rng.randrange(len(c.pats)); p = list(c.pats[i][0]); j = rng.randrange(9)
        p[j] = rng.choice([x for x in '01x' if x != p[j]])
        if '1' in p: c.pats[i][0] = ''.join(p)
    elif k < 0.60 and len(c.pats) > 1:                        # drop a pattern
        c.pats.pop(rng.randrange(len(c.pats)))
    elif k < 0.72 and len(c.pats) < PMAX:                     # add a pattern
        c.pats.append([rand_pattern(rng), mode == 'step2' and rng.random() < 0.5,
                       mode == 'step2' and rng.random() < 0.5])
    elif k < 0.90 and mode == 'step2' and c.pats:             # toggle a zone flag
        i = rng.randrange(len(c.pats)); c.pats[i][1 + rng.randrange(2)] ^= True
    else:                                                     # weight range
        c.Q = rng.choice([3, 5, 7, 11, 15, 23, 31])
    return c

def quantize(g, Wf, tr):
    """integer reader from standardized float weights Wf (as train())"""
    R = tr.raw(g); X = R / tr.hw[:, None]
    s = X.std(0); s = np.where(s > 0, s, 1.0)
    Wt = Wf / s
    Wt[:, X.std(0) == 0] = 0
    t = np.abs(Wt).max(0)
    rel = np.maximum(t / t.max() * UNITS[-1], 1.0)
    keys = colkeys(g)
    c = np.ones(len(keys))
    for grp in unit_groups(keys):
        k = max(0, min(3, int(math.floor(math.log(rel[grp].max(), 8) + 1e-9))))
        for j in grp:
            c[j] = 8 ** k * min(7, max(1, int(round(rel[j] / 8 ** k))))
    Wp = Wt / c
    Wq = np.round(Wp / np.abs(Wp).max() * g.Q).astype(np.int64)
    return Wq, c.astype(np.int64)

def evaluate(g, tr, va, mode, src, warm=None, iters=150):
    if not g.pats or len({p for p, _, _ in g.pats}) < len(g.pats): return None
    Wq, c = train(g, tr, iters=iters, warm=warm)
    acc = accuracy(g, Wq, c, va)
    _, S = predict(g, Wq, c, tr)
    E = score_bits(S)
    fas, en, lev, sc = cost(g, Wq, c, E, mode, src)
    return dict(acc=acc, fas=fas, entries=en, levels=lev, scan=sc, E=E)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['step1', 'step2'])
    ap.add_argument('start', choices=['guided', 'scratch'])
    ap.add_argument('--minutes', type=float, default=20)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--lam', type=int, default=4)
    ap.add_argument('--iters', type=int, default=40)
    ap.add_argument('--target', type=float, help='accuracy bar instead of the 22-pattern start')
    ap.add_argument('-o', '--out', required=True)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    tr, va = Data(load('train')), Data(load('val'))
    z = a.mode == 'step2'
    hand = hand_bank()
    if a.start == 'guided':
        g = Genome([[p, z, z] for p in dict.fromkeys(hand)], Q=15)
    else:
        g = Genome([[rand_pattern(rng), z and rng.random() < .5, z and rng.random() < .5] for _ in range(6)], Q=7)
    r = evaluate(g, tr, va, a.mode, 'a', iters=400)
    if a.start == 'guided':
        target = r['acc']
    else:                                                      # the same bar as the guided start: the hand bank
        hg = Genome([[p, z, z] for p in dict.fromkeys(hand)], Q=15)
        target = evaluate(hg, tr, va, a.mode, 'a', iters=400)['acc']
    if a.target: target = a.target
    key = lambda r: (round(min(r['acc'], target), 4), -r['fas'], -r['scan'])
    start = dict(r)
    best, bk = g, key(r)
    t0 = time.time(); gen = 0; log = open(a.out.replace('.json', '.log'), 'w'); imp = []
    print(f'start: {len(g.pats)} patterns, val {r["acc"]:.4f}, FAs {r["fas"]}, entries {r["entries"]}, '
          f'scan {r["scan"]*1e3:.1f} ms, target {target:.4f}', file=log, flush=True)
    last = 0
    while time.time() - t0 < a.minutes * 60:
        gen += 1
        for _ in range(a.lam):
            c = mutate(best, rng, a.mode)
            rc = evaluate(c, tr, va, a.mode, 'a', warm=best.float_w, iters=a.iters)
            if rc is None: continue
            kc = key(rc)
            if kc >= bk:
                if kc > bk: imp.append([gen, round(time.time() - t0, 1), rc['acc'], rc['fas'], rc['scan']])
                best, bk, r = c, kc, rc
        if time.time() - last > 30:
            last = time.time()
            print(f'gen {gen} {time.time()-t0:.0f} s val {r["acc"]:.4f} FAs {r["fas"]} entries {r["entries"]} '
                  f'levels {r["levels"]} scan {r["scan"]*1e3:.1f} ms patterns {len(best.pats)} Q {best.Q}',
                  file=log, flush=True)
    out = dict(mode=a.mode, start=a.start, seed=a.seed, minutes=a.minutes, generations=gen, target=target,
               start_stats=start, best=r, improvements=imp, genome=best.to_json(),
               float_w={'keys': best.float_w[0], 'W': best.float_w[1].tolist()})
    json.dump(out, open(a.out, 'w'), indent=1)
    print(f'done: {gen} generations, val {r["acc"]:.4f}, FAs {r["fas"]}, scan {r["scan"]*1e3:.1f} ms', file=log)

if __name__ == '__main__':
    main()
