"""Spoken letters -> 64-input signatures: 64 averaged bands vs 16 bands x 4 time slices.

Needs espeak-ng (synthetic voice), numpy, scipy, matplotlib. Run after letters.py
is in the same folder:  python sliced.py
"""
import numpy as np, scipy.signal as sg
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
exec(open("letters.py").read().split("# Figure 1")[0])          # reuse clips, FS, letters, S (64-band average)
mel = lambda f: 2595*np.log10(1+f/700); imel = lambda m: 700*(10**(m/2595)-1)
e16 = imel(np.linspace(mel(100), mel(7600), 17))
def sliced(x, nslice=4):
    f, t, Z = sg.stft(x, FS, nperseg=512, noverlap=352, nfft=4096)
    P = np.abs(Z)**2
    B = np.array([P[(f >= lo) & (f < hi)].sum(0) for lo, hi in zip(e16[:-1], e16[1:])])   # 16 x frames
    parts = np.array_split(np.arange(B.shape[1]), nslice)          # 4 equal slices of the letter's own length
    v = np.concatenate([10*np.log10(B[:, p].mean(1) + 1e-12) for p in parts])   # slice-major: 4 x 16 = 64
    return v - v.max()
S4 = np.array([sliced(clips[L]) for L in letters])
def report(M, name):
    C = np.corrcoef(M); n = len(letters)
    pairs = sorted(((C[i, j], letters[i], letters[j]) for i in range(n) for j in range(i+1, n)), reverse=True)
    print(f"{name}: most similar " + ", ".join(f"{a}-{b} {c:.3f}" for c, a, b in pairs[:6]))
    return {(a, b): c for c, a, b in pairs}
p1 = report(S, "64 bands, averaged      ")
p2 = report(S4, "16 bands x 4 time slices")
print("E-set pairs, averaged -> sliced:")
for a, b in [("B","D"),("B","E"),("B","V"),("D","V"),("P","T"),("T","Z"),("D","E"),("S","X")]:
    print(f"  {a}-{b}: {p1[(a,b)]:.3f} -> {p2[(a,b)]:.3f}")
fig, ax = plt.subplots(figsize=(12, 7))
im = ax.imshow(S4, aspect="auto", cmap="viridis", vmin=-40, vmax=0)
ax.set_yticks(range(26)); ax.set_yticklabels(letters)
for k in (16, 32, 48): ax.axvline(k-0.5, color="w", lw=1.5)
ax.set_xticks([8, 24, 40, 56]); ax.set_xticklabels(["slice 1 (start)\n16 bands 0.1-7.6 kHz", "slice 2", "slice 3", "slice 4 (end)"])
ax.set_ylabel("letter"); fig.colorbar(im, label="band energy (dB, per letter max = 0)")
ax.set_title("64-input signature: 16 mel bands x 4 time slices of each letter (synthetic voice)")
fig.tight_layout(); fig.savefig("signatures_16x4.png", dpi=110)

def onset(x):
    f, t, Z = sg.stft(x, FS, nperseg=512, noverlap=352, nfft=4096)
    P = np.abs(Z)**2
    B = np.array([P[(f >= lo) & (f < hi)].sum(0) for lo, hi in zip(e16[:-1], e16[1:])])
    n = B.shape[1]
    parts = [np.arange(0, 5), np.arange(5, 10), np.arange(10, (10+n)//2), np.arange((10+n)//2, n)]   # 50 ms, 50 ms, rest split in two
    v = np.concatenate([10*np.log10(B[:, p].mean(1) + 1e-12) for p in parts])
    return v - v.max()
S5 = np.array([onset(clips[L]) for L in letters])
p3 = report(S5, "16 bands x onset slices ")
print("E-set pairs, averaged -> equal slices -> onset slices:")
for a, b in [("B","D"),("B","E"),("B","V"),("D","V"),("P","T"),("D","T"),("T","Z"),("S","X"),("I","Y")]:
    print(f"  {a}-{b}: {p1[(a,b)]:.3f} -> {p2[(a,b)]:.3f} -> {p3[(a,b)]:.3f}")
for name, M in (("averaged", S), ("equal slices", S4), ("onset slices", S5)):
    C = np.corrcoef(M); np.fill_diagonal(C, -1)
    print(f"{name:13s}: pairs above 0.95: {int((np.triu(C,1) > 0.95).sum())}, mean of each letter's closest match {C.max(1).mean():.3f}")

fig, ax = plt.subplots(figsize=(12, 7))
im = ax.imshow(S5, aspect="auto", cmap="viridis", vmin=-40, vmax=0)
ax.set_yticks(range(26)); ax.set_yticklabels(letters)
for k in (16, 32, 48): ax.axvline(k-0.5, color="w", lw=1.5)
ax.set_xticks([8, 24, 40, 56]); ax.set_xticklabels(["0-50 ms (onset)\n16 bands 0.1-7.6 kHz", "50-100 ms", "first half of rest", "second half of rest"])
ax.set_ylabel("letter"); fig.colorbar(im, label="band energy (dB, per letter max = 0)")
ax.set_title("64-input signature: 16 mel bands x 4 onset-weighted time slices (synthetic voice)")
fig.tight_layout(); fig.savefig("signatures_16x4_onset.png", dpi=110)
