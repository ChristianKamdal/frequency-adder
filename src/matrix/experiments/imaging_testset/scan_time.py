"""Scan time per image for imaging experiments 1, 2 and 3 (estimate from a timing model).

Model (the same for all three; sequential, no overlap of measuring and computing):
  measurement of frequency f   gate G = 10 us (gives the +-500 ppm used in run_all.py), worst case:
                               wait up to one period for the first edge, then whole periods until >= G:
                               t = (ceil(G * f) + 1) / f
  pass                         list entries / 13 engines + levels x 5 clocks, at 200 MHz
                               exp 1: 179 331 / 13 + 422 x 5 = 15 905 clocks = 79.5 us
                               exp 2: 122 347 / 13 + 440 x 5 = 11 611 clocks = 58.1 us
                               exp 3:  10 816 / 13 +  41 x 5 =  1 037 clocks =  5.2 us
  experiment 1 (5 inputs)      per row: Y changes; per pixel: X, R, G, B change; each change = measurement + pass
                               values: (y+1) U, (x+1) U, colour x U, U = 7 812.5 Hz
  experiments 2, 3 (one line)  per pixel: f_clk, then the pixel frequency; each change of the line =
                               a measurement across the change + a clean measurement, each followed by a pass
                               (as simulated); f_clk = 0.99 MHz, pixel = f_clk + (g + 2) x 3 906.25 Hz
  all three                    200 rows + 2 white rows, 200 columns

  fast experiment 3            the same with a gate of 4 us or 2 us (columns exp3_gate4us_s, exp3_gate2us_s)

    python3 scan_time.py     -> scan_times.csv (seconds per image and experiment)
"""
import csv
import math
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
G = 10e-6
FCORE = 200e6
U = 7812.5
FCLK, STEP = 990000.0, 3906.25
PASS = {1: (179331 / 13 + 422 * 5) / FCORE, 2: (122347 / 13 + 440 * 5) / FCORE, 3: (10816 / 13 + 41 * 5) / FCORE}
W = H = 200

def meas(f):
    f = np.asarray(f, dtype=float)
    return (np.ceil(G * f) + 1) / f

def times(img, gate=None):
    """scan time in seconds per experiment; gate (s) overrides G for experiments 2 and 3"""
    global G
    g0 = G
    if gate is not None:
        G = gate
    try:
        return _times(img, g0)
    finally:
        G = g0

def _times(img, g_exp1):
    rgb = np.concatenate([img.astype(int), np.full((2, W, 3), 255)], axis=0)       # + 2 white rows
    rgb = np.maximum(rgb, 1)
    rows = rgb.shape[0]
    gsave = globals()['G']; globals()['G'] = g_exp1                                    # experiment 1 keeps 10 us
    t1 = np.sum(meas((np.arange(rows) + 1) * U)) + rows * PASS[1]                      # Y once per row
    t1 += rows * np.sum(meas((np.arange(W) + 1) * U) + PASS[1])                       # X per pixel
    t1 += np.sum(meas(rgb * U) + PASS[1])                                             # R, G, B per pixel
    globals()['G'] = gsave
    grey = rgb.max(axis=2)
    pix = FCLK + (grey + 2) * STEP
    per_change = lambda f, p: 2 * (meas(f) + p)                                       # across + clean
    out = {1: t1}
    for e in (2, 3):
        out[e] = np.sum(per_change(pix, PASS[e])) + rows * W * per_change(FCLK, PASS[e])
    return out

def main():
    key = list(csv.DictReader(open(os.path.join(HERE, 'testset.csv'))))
    rows = []
    for k in key:
        img = np.fromfile(os.path.join(HERE, 'images', f"{k['id']}.rgb"), np.uint8).reshape(H, W, 3)
        t = times(img)
        t4, t2 = times(img, 4e-6), times(img, 2e-6)
        rows.append(dict(id=k['id'], exp1_s=round(float(t[1]), 2), exp2_s=round(float(t[2]), 2), exp3_s=round(float(t[3]), 2),
                         exp3_gate4us_s=round(float(t4[3]), 2), exp3_gate2us_s=round(float(t2[3]), 2)))
    with open(os.path.join(HERE, 'scan_times.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    for r in rows:
        print(r)

if __name__ == '__main__':
    main()
