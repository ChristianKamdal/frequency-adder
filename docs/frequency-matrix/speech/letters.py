"""Spoken letters (synthetic voice, espeak-ng) -> spectrograms and 64-band average signatures.

Needs espeak-ng, numpy, scipy, matplotlib.  python letters.py
Writes spectrograms.png and signatures.png.
"""
import subprocess, numpy as np, scipy.io.wavfile as wf, scipy.signal as sg
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
FS = 16000
letters = [chr(c) for c in range(ord('A'), ord('Z') + 1)]
def say(letter, voice="en-us"):
    subprocess.run(["espeak-ng", "-v", voice, "-s", "140", "-w", f"{letter}_{voice}.wav", letter], check=True)
    fs, x = wf.read(f"{letter}_{voice}.wav")
    x = sg.resample_poly(x.astype(float), FS, fs)
    x /= np.max(np.abs(x)) + 1e-9
    nz = np.where(np.abs(x) > 0.02)[0]                  # trim silence
    return x[nz[0]:nz[-1]]
clips = {L: say(L) for L in letters}

# 64 log-spaced bands, 80 Hz - 7.6 kHz: average magnitude spectrum per letter
mel = lambda f: 2595*np.log10(1+f/700); imel = lambda m: 700*(10**(m/2595)-1)
edges = imel(np.linspace(mel(100), mel(7600), 65))   # 64 mel-spaced bands
def signature(x):
    f, t, Z = sg.stft(x, FS, nperseg=512, noverlap=352, nfft=4096)  # 32 ms window, 10 ms hop, zero-padded
    P = np.abs(Z) ** 2
    b = np.array([P[(f >= lo) & (f < hi)].sum(0) for lo, hi in zip(edges[:-1], edges[1:])])
    sig = 10 * np.log10(b.mean(1) + 1e-12)
    return sig - sig.max()
S = np.array([signature(clips[L]) for L in letters])

# Figure 1: spectrograms of 8 letters
sel = ["A", "B", "E", "F", "M", "O", "S", "Z"]
fig, axs = plt.subplots(2, 4, figsize=(13, 6), sharey=True)
for ax, L in zip(axs.flat, sel):
    f, t, Z = sg.stft(clips[L], FS, nperseg=512, noverlap=352)
    ax.pcolormesh(t, f / 1000, 20 * np.log10(np.abs(Z) + 1e-6), shading="auto", vmin=-80, vmax=-10, cmap="magma")
    ax.set_title(f'"{L}"'); ax.set_xlabel("time (s)")
for ax in axs[:, 0]: ax.set_ylabel("frequency (kHz)")
fig.suptitle("Spectrograms (FFT 512 points = 32 ms window, 10 ms hop), synthetic voice espeak-ng, 16 kHz")
fig.tight_layout(); fig.savefig("spectrograms.png", dpi=110)

# Figure 2: 64-band signatures for all letters
fig, ax = plt.subplots(figsize=(12, 7))
im = ax.imshow(S, aspect="auto", cmap="viridis", vmin=-40, vmax=0)
ax.set_yticks(range(26)); ax.set_yticklabels(letters)
xt = [0, 16, 32, 48, 63]
ax.set_xticks(xt); ax.set_xticklabels([f"{edges[i]:.0f}" for i in xt])
ax.set_xlabel("band (64 mel-spaced bands, lower edge in Hz)"); ax.set_ylabel("letter")
fig.colorbar(im, label="average band energy (dB, per letter max = 0)")
ax.set_title("64-band average spectrum per spoken letter (the 'signature' for 64 inputs)")
fig.tight_layout(); fig.savefig("signatures.png", dpi=110)

# Similarity: correlation between signatures
C = np.corrcoef(S)
np.fill_diagonal(C, -1)
pairs = sorted(((C[i, j], letters[i], letters[j]) for i in range(26) for j in range(i + 1, 26)), reverse=True)
print("most similar pairs:", ", ".join(f"{a}-{b} {c:.3f}" for c, a, b in pairs[:8]))
print("least similar:", ", ".join(f"{a}-{b} {c:.3f}" for c, a, b in pairs[-3:]))
