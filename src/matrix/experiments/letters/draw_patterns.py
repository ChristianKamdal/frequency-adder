"""Pictures of the patterns a design uses: 3 x 3 tiles (black = dark pixel, white = light, grey with a cross =
don't care), with the counters built for each (whole frame, top / bottom third, left / right third) and the
characters whose scores lean most on it (largest |weight x unit| summed over its counters, + for, - against).

    python3 draw_patterns.py evo/design_step2_guided.json [...]   -> patterns_<name>.png
"""
import json
import os
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from make_letters import CHARS                                    # noqa: E402
import evolve_letters as EL                                         # noqa: E402
from make_letters import load                                       # noqa: E402

def influence(D):
    """per pattern: mean |W x unit x feature| over the test images, per character"""
    g = EL.Genome.from_json(D['genome']); Wq = np.array(D['W']); c = np.array(D['units'])
    d = EL.Data(load('test')); F = d.raw(g) * c
    contrib = np.einsum('cf,nf->ncf', Wq, F)                         # n x class x feature
    keys = D['keys']
    out = {}
    for p, _, _ in D['genome']['patterns']:
        js = [j for j, k in enumerate(keys) if k.startswith(p + ':')]
        # for each character: mean contribution on images of that character, relative to the mean over all
        own = np.array([contrib[d.y == cl][:, cl, js].sum(-1).mean() for cl in range(len(CHARS))])
        allc = contrib[:, :, js].sum(-1).mean(0)
        out[p] = own - allc
    return out

def draw(path):
    D = json.load(open(path))
    name = os.path.basename(path).replace('design_', '').replace('.json', '')
    pats = D['genome']['patterns']
    keys = set(D['keys']); W = np.array(D['W'])
    used = lambda k: k in keys and np.any(W[:, D['keys'].index(k)] != 0)
    inf = influence(D)
    n = len(pats); cols = min(n, 6); rows = -(-n // cols)
    fig, axs = plt.subplots(rows, cols, figsize=(2.3 * cols, 3.0 * rows), squeeze=False)
    for ax in axs.ravel(): ax.axis('off')
    for i, (p, fy, fx) in enumerate(pats):
        ax = axs.ravel()[i]
        for q, ch in enumerate(p):
            r, cc = divmod(q, 3)
            fc = {'1': 'black', '0': 'white', 'x': '#c8c8c8'}[ch]
            ax.add_patch(Rectangle((cc, 2 - r), 1, 1, facecolor=fc, edgecolor='#555555', lw=1))
            if ch == 'x':
                ax.plot([cc + .25, cc + .75], [2 - r + .25, 2 - r + .75], color='#777777', lw=1)
                ax.plot([cc + .25, cc + .75], [2 - r + .75, 2 - r + .25], color='#777777', lw=1)
        ax.set_xlim(-0.1, 3.1); ax.set_ylim(-1.9, 3.1); ax.set_aspect('equal')
        ctr = [z for z, k in (('frame', ':all'), ('top', ':top'), ('bottom', ':bottom'), ('left', ':left'),
                              ('right', ':right')) if used(p + k)]
        v = inf[p]; o = np.argsort(v)
        plus = ' '.join(CHARS[j] for j in o[::-1][:4]); minus = ' '.join(CHARS[j] for j in o[:4])
        ax.text(1.5, -0.25, f'P{i + 1}: ' + ', '.join(ctr), ha='center', va='top', fontsize=8.5)
        ax.text(1.5, -0.85, f'for: {plus}', ha='center', va='top', fontsize=8.5, color='#1a6b1a')
        ax.text(1.5, -1.35, f'against: {minus}', ha='center', va='top', fontsize=8.5, color='#9b1c1c')
    fig.suptitle(f'{name}: {n} patterns (black dark, white light, grey x = any)', fontsize=10)
    fig.tight_layout()
    out = os.path.join(HERE, f'patterns_{name}.png')
    fig.savefig(out, dpi=110); plt.close(fig)
    return out

if __name__ == '__main__':
    for p in sys.argv[1:]: print(draw(p))
