"""Spoken-letter recognition on the frequency matrix chip: simulation.

Synthetic speakers (espeak-ng accents x voice variants, two speeds, random pitch)
-> external FFT block features (16 mel bands x 4 onset-weighted time slices = 64
values, dB) -> whole-number linear templates -> argmax -> letter code on output 1.
The chip part is built as a netlist of unchanged frequency adders and evaluated
with the sum engines' exact 48-bit arithmetic; its decisions are compared with
the float classifier. Needs espeak-ng, numpy, scipy, scikit-learn.

    python classify.py
"""
import os, random, subprocess, time
import numpy as np, scipy.io.wavfile as wf, scipy.signal as sg
from sklearn.linear_model import LogisticRegression

FS = 16000
WMAX = int(os.environ.get("WMAX", "15"))
LETTERS = [chr(c) for c in range(ord("A"), ord("Z") + 1)]
ACCENTS = ["en-us", "en-gb", "en-gb-scotland", "en-gb-x-rp", "en-gb-x-gbclan", "en-gb-x-gbcwmd", "en-029"]
VARIANTS = ["m3", "m7", "f2", "f4"]
SPEEDS = [125, 165]
TEST_ACCENTS = {"en-gb-scotland", "en-029"}           # whole accents never seen in training
mel = lambda f: 2595 * np.log10(1 + f / 700); imel = lambda m: 700 * (10 ** (m / 2595) - 1)
E16 = imel(np.linspace(mel(100), mel(7600), 17))
os.makedirs("clips", exist_ok=True)

def clip(letter, voice, speed, pitch):
    path = f"clips/{letter}_{voice}_{speed}_{pitch}.wav"
    if not os.path.exists(path):
        subprocess.run(["espeak-ng", "-v", voice, "-s", str(speed), "-p", str(pitch), "-w", path, letter], check=True)
    fs, x = wf.read(path)
    x = sg.resample_poly(x.astype(float), FS, fs); x /= np.max(np.abs(x)) + 1e-9
    nz = np.where(np.abs(x) > 0.02)[0]                  # FFT block: simple start/end detection
    return x[nz[0]:nz[-1]]

def features(x, mode="onset"):
    f, t, Z = sg.stft(x, FS, nperseg=512, noverlap=352, nfft=4096)
    P = np.abs(Z) ** 2
    if mode == "avg64":
        e = imel(np.linspace(mel(100), mel(7600), 65))
        v = np.array([P[(f >= lo) & (f < hi)].sum(0).mean() for lo, hi in zip(e[:-1], e[1:])])
        v = 10 * np.log10(v + 1e-12)
    else:
        B = np.array([P[(f >= lo) & (f < hi)].sum(0) for lo, hi in zip(E16[:-1], E16[1:])])
        n = B.shape[1]
        parts = [range(0, 5), range(5, 10), range(10, (10 + n) // 2), range((10 + n) // 2, n)]
        v = np.concatenate([10 * np.log10(B[:, list(p)].mean(1) + 1e-12) for p in parts])
    return np.clip(v - v.max() + 40, 0, 40)              # 0..40 dB above floor: what the FFT block encodes

random.seed(0)
rows = []
for acc in ACCENTS:
    for var in VARIANTS:
        for sp in SPEEDS:
            pitch = random.randint(30, 70)
            for L in LETTERS:
                rows.append((acc in TEST_ACCENTS, LETTERS.index(L), clip(L, f"{acc}+{var}", sp, pitch)))
test = np.array([r[0] for r in rows]); y = np.array([r[1] for r in rows])
print(f"{len(rows)} clips: {(~test).sum()} train (5 accents x 4 voices x 2 speeds), {test.sum()} test (2 unseen accents)")

def train_eval(mode):
    X = np.array([features(r[2], mode) for r in rows])
    clf = LogisticRegression(C=0.05, max_iter=5000).fit(X[~test], y[~test])
    float_acc = (clf.predict(X[test]) == y[test]).mean()
    scale = WMAX / np.abs(clf.coef_).max()                # whole-number weights -WMAX..+WMAX
    W = np.round(clf.coef_ * scale).astype(int); b = np.round(clf.intercept_ * scale * 1).astype(int)
    Xi = np.round(X).astype(int)                          # FFT block sends whole dB steps
    int_pred = np.argmax(Xi @ W.T + b, 1)
    return X, Xi, W, b, float_acc, (int_pred[test] == y[test]).mean(), (int_pred[~test] == y[~test]).mean()

for mode in ("avg64", "onset"):
    _, _, _, _, fa, ia, tr = train_eval(mode)
    print(f"{mode:6s}: test accuracy float {fa:.1%}, whole-number weights {ia:.1%} (train {tr:.1%})")

# ---- chip netlist, exact 48-bit FA arithmetic --------------------------------------
X, Xi, W, b, *_ = train_eval("onset")
FCLK, BITS = 200e6, 48
K = (1 << BITS) // 100
U = round(10 * (1 << BITS) / FCLK)                       # 1 dB = 10 Hz input frequency
C1, C2, C3 = U, 10 * U, 100 * U                           # constant sources: 10 Hz, 100 Hz, 1 kHz
hz = lambda v: v * FCLK / (1 << BITS)
count = [0]
def fa(ins, sub):
    out = []
    while len(ins) > 63:                                  # an FA has 63 inputs: split into partial sums
        out.append(fa(ins[:63], 0)); ins = ins[63:]
    ins = out + ins
    count[0] += 1
    s = sum(ins); return max(0, K - s) if sub else min(s, K)
def const(units):                                         # constant from C1..C3 connections
    return [C3] * (units // 100) + [C2] * (units // 10 % 10) + [C1] * (units % 10)
def minus(a, bb): return fa([bb, fa([a], 1)], 1)          # max(0, a - b)
def gain(x):
    for _ in range(4): x = fa([x] * 63, 0)
    return x
OFFSET = 5000                                             # keeps every score positive (units)
def chip(xi):
    count[0] = 0
    inp = [int(v) * U for v in xi]                        # the 64 measured input values
    scores = []
    for j in range(26):
        pos = [inp[i] for i in range(64) for _ in range(max(W[j, i], 0))] + const(OFFSET + b[j] if b[j] > 0 else OFFSET)
        neg = [inp[i] for i in range(64) for _ in range(max(-W[j, i], 0))] + (const(-b[j]) if b[j] < 0 else [])
        scores.append(minus(fa(pos, 0), fa(neg, 0)))
    m = scores[0]
    for s in scores[1:]: m = fa([m, minus(s, m)], 0)      # max(a, b) = a + max(0, b - a)
    gates = []
    for j, s in enumerate(scores):
        notmax = gain(minus(m, s))                        # K if this score is below the max, else 0
        code = fa([C1] * (j % 10 + 1) + [C2] * (j // 10), 1)   # K - letter code ((j+1)*10 Hz)
        gates.append(fa([code, notmax], 1))               # letter code if this is the max letter
    return hz(fa(gates, 0)), count[0]

t0 = time.time(); agree = right = 0; n_fa = 0
for xi, yy, ts in zip(Xi, y, test):
    if not ts: continue
    f_out, n_fa = chip(xi)
    j = round(f_out / 10) - 1
    agree += j == int(np.argmax(W @ xi + b)); right += j == yy
nt = test.sum()
print(f"chip netlist: {n_fa} FAs, output 1 = (letter index + 1) x 10 Hz; agrees with the whole-number "
      f"classifier on {agree}/{nt}, correct {right}/{nt} = {right/nt:.1%} ({time.time()-t0:.1f} s to evaluate)")
conf = {}
for xi, yy, ts in zip(Xi, y, test):
    if ts:
        p = int(np.argmax(W @ xi + b))
        if p != yy: conf[(LETTERS[yy], LETTERS[p])] = conf.get((LETTERS[yy], LETTERS[p]), 0) + 1
print("errors (said -> recognised):", ", ".join(f"{a}->{c} x{n}" for (a, c), n in sorted(conf.items(), key=lambda kv: -kv[1])[:15]))
