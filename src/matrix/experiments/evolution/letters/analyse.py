"""Results of the letter-classifier evolution runs (evo_letters.c).

For every run: accuracy on the training clips and on the two unseen accents, the
sum of connection counts, and the FA count of the chip netlist (same construction as
speech/classify.py). The best run of each version is rebuilt as the chip netlist
and run with exact 48-bit FA arithmetic on the unseen accents. Draws the learning
curves to evolution_letters.png.

    python3 analyse.py
"""
import glob, re
import numpy as np

d = np.load("data.npz")
Xi, y, test = d["Xi"], d["y"], d["test"]
tr = ~test

OFFSET = 5000
def const_len(u): return u // 100 + u // 10 % 10 + u % 10
def sum_fas(n):
    k = 0
    while n > 63: k += 1; n -= 63
    return k + 1
def fa_count(W, b):
    t = 0
    for j in range(26):
        npos = int(np.clip(W[j], 0, None).sum()) + const_len(OFFSET + b[j] if b[j] > 0 else OFFSET)
        nneg = int(np.clip(-W[j], 0, None).sum()) + (const_len(-b[j]) if b[j] < 0 else 0)
        t += sum_fas(npos) + sum_fas(nneg) + 2 + 8
    return t + 25 * 3 + 1

def accuracy(W, b, mask):
    S = Xi[mask] @ W.T + b
    own = S[np.arange(len(S)), y[mask]]
    S2 = S.copy(); S2[np.arange(len(S)), y[mask]] = np.iinfo(np.int64).min
    return (own > S2.max(1)).mean()                      # a tie is wrong, as on the chip

def load_w(fn):
    A = np.loadtxt(fn, dtype=np.int64)
    return A[:, :64], A[:, 64]

rows = []
W0, b0 = d["W0"].astype(np.int64), d["b0"].astype(np.int64)
rows.append(("trained templates (ML)", "-", accuracy(W0, b0, tr), accuracy(W0, b0, test), int(np.abs(W0).sum()), fa_count(W0, b0), W0, b0))
for fn in sorted(glob.glob("runs/W_*_*.txt")):
    m, s, bud = re.match(r"runs/W_([a-z]+)_(\d+)(?:_b(\d+))?\.txt", fn).groups()
    W, b = load_w(fn)
    name = m + (f", budget {bud}" if bud else ", no budget")
    rows.append((name, s, accuracy(W, b, tr), accuracy(W, b, test), int(np.abs(W).sum()), fa_count(W, b), W, b))

print(f"{'version':24s} {'seed':>4s} {'train':>7s} {'unseen':>7s} {'sum|w|':>7s} {'FAs':>5s}")
for r in rows:
    print(f"{r[0]:24s} {r[1]:>4s} {r[2]:7.1%} {r[3]:7.1%} {r[4]:7d} {r[5]:5d}")

# ---- exact chip netlist check for the best run of each version ----
FCLK, BITS = 200e6, 48
K = (1 << BITS) // 100
U = round(10 * (1 << BITS) / FCLK)
C1, C2, C3 = U, 10 * U, 100 * U
cnt = [0]
def fa(ins, sub):
    out = []
    while len(ins) > 63:
        out.append(fa(ins[:63], 0)); ins = ins[63:]
    ins = out + ins
    cnt[0] += 1
    s = sum(ins); return max(0, K - s) if sub else min(s, K)
def const(u): return [C3] * (u // 100) + [C2] * (u // 10 % 10) + [C1] * (u % 10)
def minus(a, bb): return fa([bb, fa([a], 1)], 1)
def gain(x):
    for _ in range(4): x = fa([x] * 63, 0)
    return x
def chip(xi, W, b):
    cnt[0] = 0
    inp = [int(v) * U for v in xi]
    sc = []
    for j in range(26):
        pos = [inp[i] for i in range(64) for _ in range(max(W[j, i], 0))] + const(OFFSET + b[j] if b[j] > 0 else OFFSET)
        neg = [inp[i] for i in range(64) for _ in range(max(-W[j, i], 0))] + (const(-b[j]) if b[j] < 0 else [])
        sc.append(minus(fa(pos, 0), fa(neg, 0)))
    m = sc[0]
    for s in sc[1:]: m = fa([m, minus(s, m)], 0)
    gates = []
    for j, s in enumerate(sc):
        code = fa([C1] * (j % 10 + 1) + [C2] * (j // 10), 1)
        gates.append(fa([code, gain(minus(m, s))], 1))
    return fa(gates, 0) * FCLK / (1 << BITS), cnt[0]

for ver in sorted({r[0] for r in rows[1:]}):
    cand = [r for r in rows if r[0] == ver]
    if not cand: continue
    best = max(cand, key=lambda r: r[2])                 # chosen by training accuracy, not by test
    W, b = best[6], best[7]
    right = 0
    for xi, yy in zip(Xi[test], y[test]):
        f, n = chip(xi, W, b)
        right += round(f / 10) - 1 == yy
    print(f"chip netlist, {ver} seed {best[1]} (best training accuracy): {n} FAs, "
          f"{right}/{test.sum()} = {right / test.sum():.1%} on the unseen accents")

# ---- learning curves ----
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, axs = plt.subplots(1, 2, figsize=(7.6, 3.6), dpi=150, sharey=True)
col = {"pure": "#257de0", "guided": "#f47230"}
for ax, pat, title in ((axs[0], "runs/run_*_*.txt", "No connection budget"), (axs[1], "runs/runb_*_*.txt", "Budget = trained templates (3 433)")):
    for fn in sorted(glob.glob(pat)):
        m, sd = re.match(r"runs/runb?_([a-z]+)_(\d+)\.txt", fn).groups()
        A = np.loadtxt(fn, comments="#")
        if A.ndim < 2: continue
        ax.plot(A[:, 0] / 1e6, A[:, 2] * 100, color=col[m], lw=1.5, alpha=0.9, label=m if sd == "1" else None)
    ax.axhline(rows[0][3] * 100, color="#8a8a8a", lw=1, ls="--")
    ax.text(0.3, rows[0][3] * 100 + 0.4, f"trained templates {rows[0][3]:.1%}", color="#555", fontsize=7.5)
    ax.set_title(title, fontsize=9); ax.set_xlabel("evolution steps (millions)")
    ax.set_ylim(85, 100); ax.grid(axis="y", color="#e5e5e5", lw=0.6)
    for sp in ("top", "right"): ax.spines[sp].set_visible(False)
axs[0].set_ylabel("accuracy on unseen accents (%)")
axs[1].legend(frameon=False, fontsize=8, loc="lower right")
fig.suptitle("Letter classifier: evolved connection counts, 3 seeds each", fontsize=10)
fig.text(0.01, 0.01, "Fitness uses the 5 training accents only; the unseen-accent curves are shown, never used for selection.",
         fontsize=6.5, color="#555")
fig.tight_layout(rect=(0, 0.03, 1, 0.95))
fig.savefig("evolution_letters.png")
print("wrote evolution_letters.png")
