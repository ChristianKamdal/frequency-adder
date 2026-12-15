"""Compares the hand design with evolved 3b classifiers (evolve_3b.py).

For every design: size and scan time (cost model, equal to the built netlist), the shared test set (score and
misses), and accuracy on 420 fresh random shapes that no run trained on (another seed of the training-set
generator). With --verify, every evolved design is also rebuilt (gen_netlist_evo.py) and run through the chip
simulation (sim_par.c) on the shared test set.

    python3 compare_evo.py [--verify] [--md evo/results.md] evo/*.json
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evolve_3b as E                                  # noqa: E402

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='+')
    ap.add_argument('--verify', action='store_true')
    ap.add_argument('--md', default=None)
    a = ap.parse_args()
    Hh, yh = E.training_set(n=420, seed=777)          # fresh shapes (training used seed 2026)
    Ht, yt, ids = E.test_set()
    ev = E.Evaluator(np.vstack([Hh, Ht]))
    n = len(yh)
    designs = [('hand 3b', None, E.hand_genome())]
    for f in a.files:
        d = json.load(open(f))
        designs.append((os.path.splitext(os.path.basename(f))[0], (f, d), E.Genome.from_json(d['genome'])))
    rows = []
    for name, src, g in designs:
        p = ev.run(g)
        fas, en, lev, sc = E.cost(g)
        nodes, cnts, pats = E.active(g)
        miss = [i for i, v, t in zip(ids, p[n:], yt) if v != t]
        ho = p[:n] == yh
        info = dict(name=name, fas=fas, entries=en, levels=lev, scan=sc, pats=len(pats), cnts=len(cnts),
                    dec=len(nodes), test=int((p[n:] == yt).sum()), miss=miss, hold=ho.mean() * 100,
                    hold_c=ho[yh == 1].mean() * 100, hold_o=ho[yh == 0].mean() * 100, chip='')
        if src:
            f, d = src
            info.update(start=d['start'], train_n=d.get('train_n', 420), minutes=d['minutes'],
                        gens=d['generations'], met=d['criteria_met'])
            if a.verify:
                subprocess.run([sys.executable, os.path.join(HERE, 'gen_netlist_evo.py'), f], cwd=HERE,
                               capture_output=True, check=True)
                out = subprocess.run([sys.executable, os.path.join(HERE, 'verify_evo.py'), f], cwd=HERE,
                                     capture_output=True, text=True).stdout.strip()
                info['chip'] = out.split(': ', 1)[1] if ': ' in out else out
        rows.append(info)
    L = ['| Design | Start | Training shapes | Run | FAs | Entries | Levels | Scan (4 µs) | Patterns / counters / '
         'decision FAs | Test set | Test misses | Fresh shapes | Circles / others | Chip simulation |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in rows:
        start = r.get('start', 'hand')
        run = f"{r['minutes']:.0f} min, {r['gens'] / 1e6:.2f} M gen{'' if r['met'] else ', criteria NOT met'}" if 'gens' in r else '—'
        L.append(f"| {r['name']} | {start} | {r.get('train_n', '—')} | {run} | {r['fas']} | {r['entries']} | {r['levels']} | "
                 f"{r['scan']:.3f} s | {r['pats']} / {r['cnts']} / {r['dec']} | {r['test']}/22 | {', '.join(r['miss'])} | "
                 f"{r['hold']:.1f} % | {r['hold_c']:.1f} / {r['hold_o']:.1f} % | {r['chip']} |")
    text = '\n'.join(L)
    print(text)
    if a.md:
        open(a.md, 'w').write(text + '\n')

if __name__ == '__main__':
    main()
