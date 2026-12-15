"""Reference counts for experiment 3b: exactly the 3x3 windows the parallel-row chip sees.

Bands of N rows start at row -1 and step N - 2 rows; rows outside the image are white. In every band the
chip counts, at each column c = 0 .. W-1, the windows of columns c-2, c-1, c over lines i, i+1, i+2
(columns -2 and -1 are the cleared, white history). So the window centres are rows 0 .. bands*(N-2) - 1 and
columns -1 .. W-2.

    python3 par_reference.py image.rgb N      -> the counts and the circle rule (signature.py)
"""
import sys

import numpy as np

from shapes import code
from signature import BANK, GROUPS, is_circle

def dark_of(path, W=200, H=200):
    raw = np.fromfile(path, np.uint8)
    img = raw.reshape(H, W, 3).max(axis=2) if raw.size == W * H * 3 else raw.reshape(H, W)
    return (img < 64).astype(np.int64)

def counts_par(dark, N, step=None):
    """step = N - 2 (default): overlapping bands, every window row once; step = N: bands of N rows without
    overlap, only the N - 2 window rows inside each band"""
    if step is not None and step != N - 2:
        H, W = dark.shape
        bands = -(-H // step)
        pad = np.zeros((bands * step + 2, W + 2), np.int64)
        pad[:H, 2:2 + W] = dark
        h = np.zeros(512, np.int64)
        for k in range(bands):
            r0 = k * step
            blk = pad[r0:r0 + N]
            c = np.zeros((N - 2, W), np.int64)
            for dy in range(3):
                for dx in range(3):
                    c = c * 2 + blk[dy:dy + N - 2, dx:dx + W]
            h += np.bincount(c.ravel(), minlength=512)
        return {n: int(h[code(p)]) for n, p, _ in BANK}
    H, W = dark.shape
    bands = -(-H // (N - 2))
    rows = bands * (N - 2)                                    # window centres 0 .. rows-1
    pad = np.zeros((rows + 2, W + 2), np.int64)               # rows -1 .. rows, columns -2 .. W-1
    pad[1:1 + H, 2:2 + W] = dark
    c = np.zeros((rows, W), np.int64)
    for dy in range(3):
        for dx in range(3):
            c = c * 2 + pad[dy:dy + rows, dx:dx + W]
    h = np.bincount(c.ravel(), minlength=512)
    return {n: int(h[code(p)]) for n, p, _ in BANK}

if __name__ == '__main__':
    c = counts_par(dark_of(sys.argv[1]), int(sys.argv[2]))
    g = {k: sum(c[n] for n in ns) for k, ns in GROUPS.items()}
    print(f"ref circle {int(is_circle(c))} " + " ".join(f"{k}={v}" for k, v in c.items()) + " " +
          " ".join(f"{k}={v}" for k, v in g.items()))
