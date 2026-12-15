"""Runs a built letter reader through the chip simulation (sim_letters.c) and compares it with the exact integer
reader of its design file (evolve_letters.predict): every counter, h, w, every score, and the character read
from the 8 output channels.

    python3 verify_letters.py evo/design_step2_guided.json a [--per 2] [--set test] [--ppm 1250] [--jobs 2]

Reading the outputs (as a reader would): a channel at >= 1.0 MHz carries the answer, its band
floor((f - 1.0 MHz) / 0.2 MHz) gives the character 5 x channel + band; no such channel, or more than one, is no
answer.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from multiprocessing import Pool

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evolve_letters as EL                                    # noqa: E402
from make_letters import load, CHARS, N, W, H                   # noqa: E402

K = 2814749767106
F0 = 990000.0

def decode(chans):
    hz = [v * 2e8 / 2 ** 48 for v in chans]
    on = [i for i, f in enumerate(hz) if f >= 1.0e6]
    if len(on) != 1: return -1, hz
    b = min(4, int((hz[on[0]] - 1.0e6) / 0.2e6))
    n = 5 * on[0] + b
    return (n if n < len(CHARS) else -1), hz

def run(job):
    net, probes, img, seed, ppm, scans, zl = job
    with tempfile.NamedTemporaryFile(suffix='.grey', delete=False) as t:
        t.write(img.tobytes()); p = t.name
    out = subprocess.run([os.path.join(HERE, 'sim_letters'), net, p, str(W), str(H), str(N), str(F0), str(F0),
                          str(ppm), '0', str(seed), probes, str(scans), str(zl)], capture_output=True, text=True).stdout
    os.unlink(p)
    d = {}
    for tok in out.split():
        k, _, v = tok.partition('='); d[k] = int(v)
    return d

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('design'); ap.add_argument('src', choices=['a', 'b'])
    ap.add_argument('--per', type=int, default=2); ap.add_argument('--set', default='test')
    ap.add_argument('--ppm', type=float, default=1250); ap.add_argument('--jobs', type=int, default=2)
    ap.add_argument('--json')
    a = ap.parse_args()
    D = json.load(open(a.design))
    name = os.path.basename(a.design).replace('design_', '').replace('.json', '') + '_' + a.src
    net, probes = os.path.join(HERE, f'netlist_{name}.txt'), os.path.join(HERE, f'netlist_{name}_probes.txt')
    g = EL.Genome.from_json(D['genome']); Wq = np.array(D['W']); c = np.array(D['units'])
    u = K // 2 ** D['E']
    raw = load(a.set); data = EL.Data(raw)
    pred, S = EL.predict(g, Wq, c, data)
    F = data.raw(g) * c
    keys = D['keys']
    sel = []
    for ch in range(len(CHARS)):
        idx = np.nonzero(data.y == ch)[0]
        sel += list(idx[:a.per])
    scans = 2 if (D['mode'] == 'step2' and a.src == 'a') else 1
    zl = 1 if (D['mode'] == 'step2' and a.src == 'b') else 0
    jobs = [(net, probes, raw['img'][i], 700 + int(i), a.ppm, scans, zl) for i in sel]
    with Pool(a.jobs) as pool:
        res = pool.map(run, jobs, chunksize=1)
    n_exact = n_same = n_right = 0; rows = []
    for i, d in zip(sel, res):
        ok = True
        for j, k in enumerate(keys):
            want = F[i, j] // c[j] if k in ('h', 'w') else F[i, j]          # h, w probes are before their unit
            if k in d and d[k] != want * u: ok = False
        for cl in range(len(CHARS)):
            if d.get(f'S_{CHARS[cl]}') != (S[i, cl] + D['B']) * u: ok = False
        got, hz = decode([d[f'ch{q}'] for q in range(8)])
        n_exact += ok; n_same += got == pred[i]; n_right += got == data.y[i]
        rows.append(dict(image=int(i), char=CHARS[data.y[i]], chip=(CHARS[got] if got >= 0 else '?'),
                         model=(CHARS[pred[i]] if pred[i] >= 0 else '?'), exact=bool(ok), passes=int(d.get('passes', 0))))
    print(f'{name}: {len(sel)} images ({a.set}, +-{a.ppm:g} ppm): counts and scores exact {n_exact}/{len(sel)}, '
          f'chip answer = model {n_same}/{len(sel)}, right {n_right}/{len(sel)}, passes/image {np.mean([r["passes"] for r in rows]):.0f}')
    bad = [r for r in rows if not r['exact'] or r['chip'] != r['model']]
    for r in bad[:10]: print('  differs:', r)
    if a.json:
        json.dump(dict(name=name, n=len(sel), exact=int(n_exact), same=int(n_same), right=int(n_right), rows=rows), open(a.json, 'w'))

if __name__ == '__main__':
    main()
