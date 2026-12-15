"""Table of the letter readers: built netlist size (both zone sources), scan time, accuracy, the pairs it mixes
up, and the chip-simulation check (verify_letters.py results in evo/verify_*.json).

    python3 compare_letters.py evo/design_hand_step2.json evo/design_step2_scratch.json ... --md evo/results.md
"""
import argparse
import json
import os
import sys
from collections import Counter

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evolve_letters as EL                                     # noqa: E402
from make_letters import load, CHARS                             # noqa: E402

def stats(name):
    d = {}
    p = os.path.join(HERE, f'netlist_{name}_stats.txt')
    if not os.path.exists(p): return None
    for l in open(p):
        l = l.strip()
        if l.startswith('FAs'): d['fas'] = int(l.split()[1])
        if l.startswith('list entries'): d['entries'] = int(l.split()[-1])
        if l.startswith('dependency'): d['levels'] = int(l.split()[-1])
        if l.startswith('inputs'): d['inputs'] = int(l.split()[1].rstrip(',')); d['scans'] = int(l.split()[-1])
    return d

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('designs', nargs='+'); ap.add_argument('--md')
    a = ap.parse_args()
    te, un = EL.Data(load('test')), EL.Data(load('unseen'))
    out = ['| Design | Patterns | Zone source | Inputs | Scans | FAs | List entries | Levels | Scan time (4 µs gate) '
           '| Test | Unseen fonts | Chip simulation |', '|' + '---|' * 12]
    conf = []
    for path in a.designs:
        D = json.load(open(path))
        base = os.path.basename(path).replace('design_', '').replace('.json', '')
        g = EL.Genome.from_json(D['genome']); Wq = np.array(D['W']); c = np.array(D['units'])
        acc_t, acc_u = D['accuracy']['test'], D['accuracy']['unseen']
        npat = len(g.pats)
        for src in ('a', 'b') if D['mode'] == 'step2' else ('a',):
            s = stats(f'{base}_{src}')
            if s is None: continue
            sc = s['scans'] * EL.scan_time(s['entries'], s['levels'])
            vp = os.path.join(HERE, 'evo', f'verify_{base}_{src}.json')
            if os.path.exists(vp):
                v = json.load(open(vp))
                chk = f"{v['exact']}/{v['n']} counts exact, answer = model {v['same']}/{v['n']}"
            else:
                chk = '-'
            srcname = {'a': 'chip (2 scans)', 'b': 'sensor lines'}[src] if D['mode'] == 'step2' else 'none (step 1)'
            out.append(f"| {base} | {npat} | {srcname} | {s['inputs']} | {s['scans']} | {s['fas']} | {s['entries']} | "
                       f"{s['levels']} | {sc * 1e3:.0f} ms | {acc_t * 100:.1f} % | {acc_u * 100:.1f} % | {chk} |")
        # confusions on test + unseen
        pairs = Counter()
        for d in (te, un):
            p, _ = EL.predict(g, Wq, c, d)
            for yy, pp in zip(d.y, p):
                if yy != pp: pairs[(CHARS[yy], CHARS[pp] if pp >= 0 else 'tie')] += 1
        per = []
        for d in (te,):
            p, _ = EL.predict(g, Wq, c, d)
            for cl in range(len(CHARS)):
                m = d.y == cl
                per.append((float(np.mean(p[m] == cl)), CHARS[cl]))
        worst = sorted(per)[:6]
        conf.append(f"* **{base}**: most mixed up (test + unseen fonts, true → read): " +
                    ', '.join(f'{x} → {y} ({n})' for (x, y), n in pairs.most_common(8)) +
                    '. Weakest characters on the test set: ' + ', '.join(f'{ch} {v * 100:.0f} %' for v, ch in worst) + '.')
    text = '\n'.join(out) + '\n\n' + '\n'.join(conf) + '\n'
    print(text)
    if a.md: open(a.md, 'w').write(text)

if __name__ == '__main__':
    main()
