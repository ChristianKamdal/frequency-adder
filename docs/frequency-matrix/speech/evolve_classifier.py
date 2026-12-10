"""Experiment 2: evolve the trained letter classifier (classify.py) toward fewer FAs.

Starts from the whole-number templates that classify.py trains (WMAX = 15, 432 FAs)
and runs a (1 + 1) evolution strategy on the weights and offsets:
  mutation  : one or a few weights or offsets move by -1 / +1, or a weight is set to 0
  accept if : training accuracy >= the floor, and (FA count, sum of |weights|) is not worse
The FA count is the count of classify.py's netlist (same construction, same 63-input
splitting). The test accents are never used during evolution; they are only reported.
The best result is then rebuilt as the chip netlist and run with exact 48-bit FA arithmetic.

    python evolve_classifier.py            (needs the clips cache from classify.py)
"""
import os, random, sys, time
import numpy as np

os.environ.setdefault("WMAX", "15")
# reuse classify.py's data and training without its printing and chip run
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "classify.py")).read()
src = src.split("# ---- chip netlist")[0].replace('for mode in ("avg64", "onset"):', 'for mode in ():')
exec(src)
X, Xi, W0, b0, float_acc, int_acc, train_acc = train_eval("onset")
tr, te = ~test, test

OFFSET = 5000
def const_len(units): return units // 100 + units // 10 % 10 + units % 10
def sum_fas(n):                 # FAs that classify.py's fa() uses for a list of n inputs
    k = 0
    while n > 63: k += 1; n -= 63
    return k + 1
def fa_count(W, b, offset_as_one_source=False):
    total = 0
    for j in range(26):
        npos = int(np.clip(W[j], 0, None).sum()); nneg = int(np.clip(-W[j], 0, None).sum())
        if offset_as_one_source: npos += 1 + (b[j] > 0); nneg += (b[j] < 0)
        else:
            npos += const_len(OFFSET + b[j] if b[j] > 0 else OFFSET)
            nneg += const_len(-b[j]) if b[j] < 0 else 0
        total += sum_fas(npos) + sum_fas(nneg) + 2 + 8   # sums, A-B, gain x4, A-B, code, gate
    return total + 25 * 3 + 1                            # max chain + output adder
def acc(W, b, rows_mask): return (np.argmax(Xi[rows_mask] @ W.T + b, 1) == y[rows_mask]).mean()

print(f"start: {fa_count(W0, b0)} FAs, train {acc(W0, b0, tr):.1%}, test {acc(W0, b0, te):.1%}, "
      f"sum |w| = {np.abs(W0).sum()}")

def norm_margin(W, b, q=10):
    """q-th percentile over training rows of (own score - best other score) / ||W||"""
    S = (Xi[tr] @ W.T + b).astype(float)
    own = S[np.arange(len(S)), y[tr]]; S[np.arange(len(S)), y[tr]] = -1e18
    return np.percentile((own - S.max(1)) / np.linalg.norm(W), q)

def evolve(floor, iters, seed, offset_as_one_source=False, keep_margin=False):
    m0 = norm_margin(W0, b0)
    rnd = np.random.default_rng(seed)
    W, b = W0.copy(), b0.copy()
    key = lambda W, b: (fa_count(W, b, offset_as_one_source), int(np.abs(W).sum()))
    best = key(W, b)
    for it in range(iters):
        W2, b2 = W.copy(), b.copy()
        for _ in range(rnd.integers(1, 4)):
            if rnd.random() < 0.1:
                j = rnd.integers(26); b2[j] += rnd.choice([-1, 1])
            else:
                j, i = rnd.integers(26), rnd.integers(64)
                r = rnd.random()
                if r < 0.3: W2[j, i] = 0
                elif r < 0.8: W2[j, i] -= np.sign(W2[j, i])          # toward 0
                else: W2[j, i] += rnd.choice([-1, 1])
        if acc(W2, b2, tr) < floor: continue
        if keep_margin and norm_margin(W2, b2) < m0: continue
        k = key(W2, b2)
        if k <= best: W, b, best = W2, b2, k
    return W, b

results = []
for floor in (1.0, 0.99, 0.97):
    for seed in (1, 2):
        t0 = time.time()
        W, b = evolve(floor, 30000, seed)
        results.append((floor, seed, fa_count(W, b), acc(W, b, tr), acc(W, b, te), int(np.abs(W).sum()), W, b))
        print(f"floor {floor:.0%} seed {seed}: {fa_count(W, b)} FAs, train {acc(W, b, tr):.1%}, "
              f"test {acc(W, b, te):.1%}, sum |w| = {np.abs(W).sum()}, "
              f"nonzero weights {np.count_nonzero(W)}/{W.size} ({time.time()-t0:.0f} s)")

# structural change a designer (or a structure-evolving search) would make:
# the 5 kHz offset from one constant source instead of 50 x C3 connections
print(f"offset from one constant source: start {fa_count(W0, b0, True)} FAs")
W, b = evolve(1.0, 30000, 1, True)
print(f"  evolved at floor 100%: {fa_count(W, b, True)} FAs, train {acc(W, b, tr):.1%}, test {acc(W, b, te):.1%}")

# pruning with a robustness condition: the training margin (10th percentile, scaled by
# the weight norm) may not drop below the start's
for one in (False, True):
    W, b = evolve(1.0, 30000, 1, one, keep_margin=True)
    results.append((1.0, "margin" + ("+offset" if one else ""), fa_count(W, b, one), acc(W, b, tr), acc(W, b, te), int(np.abs(W).sum()), W, b))
    print(f"keep margin{', offset from one source' if one else ''}: {fa_count(W, b, one)} FAs, train {acc(W, b, tr):.1%}, "
          f"test {acc(W, b, te):.1%}, sum |w| = {np.abs(W).sum()}, nonzero weights {np.count_nonzero(W)}/{W.size}")

# rebuild the keep-margin result as the chip netlist with exact FA arithmetic
FCLK, BITS = 200e6, 48
K = (1 << BITS) // 100
U = round(10 * (1 << BITS) / FCLK)
C1, C2, C3 = U, 10 * U, 100 * U
hz = lambda v: v * FCLK / (1 << BITS)
count = [0]
def fa(ins, sub):
    out = []
    while len(ins) > 63:
        out.append(fa(ins[:63], 0)); ins = ins[63:]
    ins = out + ins
    count[0] += 1
    s = sum(ins); return max(0, K - s) if sub else min(s, K)
def const(units): return [C3] * (units // 100) + [C2] * (units // 10 % 10) + [C1] * (units % 10)
def minus(a, bb): return fa([bb, fa([a], 1)], 1)
def gain(x):
    for _ in range(4): x = fa([x] * 63, 0)
    return x
def chip(xi, W, b):
    count[0] = 0
    inp = [int(v) * U for v in xi]
    scores = []
    for j in range(26):
        pos = [inp[i] for i in range(64) for _ in range(max(W[j, i], 0))] + const(OFFSET + b[j] if b[j] > 0 else OFFSET)
        neg = [inp[i] for i in range(64) for _ in range(max(-W[j, i], 0))] + (const(-b[j]) if b[j] < 0 else [])
        scores.append(minus(fa(pos, 0), fa(neg, 0)))
    m = scores[0]
    for s in scores[1:]: m = fa([m, minus(s, m)], 0)
    gates = []
    for j, s in enumerate(scores):
        notmax = gain(minus(m, s))
        code = fa([C1] * (j % 10 + 1) + [C2] * (j // 10), 1)
        gates.append(fa([code, notmax], 1))
    return hz(fa(gates, 0)), count[0]

floor, seed, n, a_tr, a_te, sw, W, b = results[6]          # the keep-margin result
right = agree = 0
for xi, yy in zip(Xi[te], y[te]):
    f_out, n_fa = chip(xi, W, b)
    j = round(f_out / 10) - 1
    right += j == yy; agree += j == int(np.argmax(W @ xi + b))
print(f"chip netlist of the keep-margin result: {n_fa} FAs, agrees with the template classifier on "
      f"{agree}/{te.sum()}, correct {right}/{te.sum()} = {right/te.sum():.1%}")
np.savez("evolved_classifier.npz", W=W, b=b)
