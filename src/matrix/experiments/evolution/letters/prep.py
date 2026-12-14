"""Data for the letter-classifier evolution (evo_letters.c).

Runs ../../speech/classify.py's data part (synthetic espeak-ng letters, 16 mel bands x 4
onset slices, whole-dB inputs, 5 training accents, 2 unseen accents) and its training of
the whole-number templates (WMAX = 15), then writes data.npz (for analyse.py) and data.bin
(for evo_letters.c). Needs espeak-ng and scikit-learn, as classify.py does.

    python3 prep.py
"""
import os, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
SPEECH = os.path.join(HERE, "..", "..", "speech")
os.environ.setdefault("WMAX", "15")
os.chdir(SPEECH)                                         # classify.py keeps its clip cache there
src = open("classify.py").read().split("# ---- chip netlist")[0].replace('for mode in ("avg64", "onset"):', 'for mode in ():')
exec(src)
X, Xi, W0, b0, float_acc, int_acc, train_acc = train_eval("onset")
print(f"trained templates: train {train_acc:.1%}, unseen accents {int_acc:.1%}, sum|w| {np.abs(W0).sum()}")
np.savez(os.path.join(HERE, "data.npz"), Xi=Xi.astype(np.int32), y=y.astype(np.int32), test=test,
         W0=W0.astype(np.int32), b0=b0.astype(np.int32))
with open(os.path.join(HERE, "data.bin"), "wb") as f:
    np.array([len(y), 64, 26], dtype=np.int32).tofile(f)
    Xi.astype(np.int32).tofile(f); y.astype(np.int32).tofile(f); (~test).astype(np.int32).tofile(f)
    W0.astype(np.int32).tofile(f); b0.astype(np.int32).tofile(f)
print("wrote data.npz, data.bin")
