"""Writes a test shape as a grey image (W*H bytes) and prints the reference counts and decision.
    python3 mkgrey.py out.grey kind size style cx cy angle seed [boundary]"""
import sys, numpy as np
from shapes import render
from signature import counts, groups, is_circle
out, kind, size, style = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4]
cx, cy, ang, seed = float(sys.argv[5]), float(sys.argv[6]), float(sys.argv[7]), int(sys.argv[8])
boundary = len(sys.argv) > 9 and sys.argv[9] == "boundary"     # dark = grey 63, light = grey 64
m = render(kind, size, style, cx=cx, cy=cy, angle=ang)
rng = np.random.default_rng(seed)
g = np.where(m == 1, rng.integers(1, 41, m.shape), rng.integers(200, 256, m.shape)).astype(np.uint8)
if boundary:
    g = np.where(m == 1, 63, 64).astype(np.uint8)
g.tofile(out)
c = counts(m)
print(f"ref circle {int(is_circle(c))} " + " ".join(f"{k}={v}" for k, v in c.items()) + " " + " ".join(f"{k}={v}" for k, v in groups(c).items()))
