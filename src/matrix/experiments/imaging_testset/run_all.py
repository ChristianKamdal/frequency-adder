"""Runs imaging experiments 1, 2 and 3 on the shared test set under the same conditions.

    python3 make_testset.py          # images and answer key
    python3 run_all.py [jobs]        # -> build/ (netlists, simulators), results.csv, comparison.md
    python3 run_all.py --report      # comparison.md again from results.csv (no simulations)
Scan times come from scan_time.py (a timing model; see there).

Experiment 1  imaging/gen_netlist.py + sim_netlist.c       5 inputs (R, G, B, X, Y)
Experiment 2  imaging/gen_netlist_line.py + sim_line.c      one self-clocked line, f_clk learned
Experiment 3  patterns/gen_netlist_pat.py + sim_pat.c       one self-clocked line, f_clk fixed (C5)

Same conditions for all three: the same image, the same random measurement error (up to +-ppm per
measurement) and the same seed. Experiments 2 and 3 also get one measurement across every change of the
line (their sensor protocol); experiment 1's simulator has no such case (its inputs change one at a time).
f_clk = 0.99 MHz for experiments 2 and 3.
"""
import csv
import os
import subprocess
import sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_DIR = os.path.join(HERE, '..', 'imaging')
PAT_DIR = os.path.join(HERE, '..', 'patterns')
BUILD = os.path.join(HERE, 'build')
FCLK = 990000
BASE_PPM = 500
SWEEP_PPM = [0, 1000, 1500, 2000, 3000]
SWEEP_IMAGES = ['T1', 'T6', 'S1']
# fast experiment 3: a shorter gate; the error is one core clock in gate x 200 MHz clocks
FAST_GATES_US = {4: 1250, 2: 2500}     # gate (us) -> measurement error (ppm)

def build():
    os.makedirs(BUILD, exist_ok=True)
    steps = [
        ([sys.executable, os.path.join(IMG_DIR, 'gen_netlist.py'), '200', '200'], 'netlist.txt'),
        ([sys.executable, os.path.join(IMG_DIR, 'gen_netlist_line.py'), '200', '200'], 'netlist_line.txt'),
        ([sys.executable, os.path.join(PAT_DIR, 'gen_netlist_pat.py'), '200', '200', 'fixed'], 'netlist_pat.txt'),
    ]
    for cmd, out in steps:
        if not os.path.exists(os.path.join(BUILD, out)):
            subprocess.run(cmd, cwd=BUILD, check=True, capture_output=True)
    for src, exe in [(os.path.join(IMG_DIR, 'sim_netlist.c'), 'sim_netlist'),
                     (os.path.join(IMG_DIR, 'sim_line.c'), 'sim_line'),
                     (os.path.join(PAT_DIR, 'sim_pat.c'), 'sim_pat')]:
        subprocess.run(['gcc', '-O3', '-o', os.path.join(BUILD, exe), src, '-lm'], check=True)

def run(job):
    exp, tid, ppm, seed = job
    img = os.path.join(HERE, 'images', f'{tid}.rgb')
    b = lambda f: os.path.join(BUILD, f)
    if exp == 1:
        cmd = [b('sim_netlist'), b('netlist.txt'), img, '200', '200', str(ppm), '0', str(seed)]
    elif exp == 2:
        cmd = [b('sim_line'), b('netlist_line.txt'), img, '200', '200', str(FCLK), str(ppm), '1', '1', '0',
               str(seed), b('netlist_line_probes.txt')]
    else:
        cmd = [b('sim_pat'), b('netlist_pat.txt'), img, '200', '200', str(FCLK), str(FCLK), str(ppm), '1', '1',
               '0', str(seed), b('netlist_pat_probes.txt')]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    words = out.split()
    if exp in (1, 2):
        v = float(words[1])
        ans, clean = round(v), abs(v - round(v)) < 1e-3
    else:
        ans = int(words[1]); clean = ans in (0, 1)
    return dict(exp=exp, id=tid, ppm=ppm, seed=seed, answer=ans, clean=int(clean), raw=out[:120])

def main():
    key = {r['id']: r for r in csv.DictReader(open(os.path.join(HERE, 'testset.csv')))}
    if len(sys.argv) > 1 and sys.argv[1] == '--report':
        res = []
        for r in csv.DictReader(open(os.path.join(HERE, 'results.csv'))):
            for f in ('exp', 'ppm', 'seed', 'answer', 'reference', 'correct', 'clean'):
                r[f] = int(r[f])
            res.append(r)
        report(key, res)
        return
    jobs_n = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    done = {}
    rpath = os.path.join(HERE, 'results.csv')
    if os.path.exists(rpath) and '--fresh' not in sys.argv:          # reuse earlier runs
        for r in csv.DictReader(open(rpath)):
            for f in ('exp', 'ppm', 'seed', 'answer', 'reference', 'correct', 'clean'):
                r[f] = int(r[f])
            done[(r['exp'], r['id'], r['ppm'], r['seed'])] = r
    build()
    jobs = []
    for i, tid in enumerate(key):
        for exp in (1, 2, 3):
            jobs.append((exp, tid, BASE_PPM, 100 + i))
    for tid in SWEEP_IMAGES:
        for ppm in SWEEP_PPM:
            for exp in (1, 2, 3):
                jobs.append((exp, tid, ppm, 200 + ppm))
    for i, tid in enumerate(key):
        for ppm in FAST_GATES_US.values():
            jobs.append((3, tid, ppm, 300 + i))
    todo = [j for j in jobs if j not in done]
    print(f'{len(jobs)} jobs, {len(todo)} to run', file=sys.stderr)
    with Pool(jobs_n) as pool:
        new = pool.map(run, todo, chunksize=1)
    new = {(r['exp'], r['id'], r['ppm'], r['seed']): r for r in new}
    res = [done[j] if j in done else new[j] for j in jobs]
    for r in res:
        k = key[r['id']]
        ref = int(k['dots']) if r['exp'] in (1, 2) else int(k['circles'])
        r['reference'] = ref
        r['correct'] = int(r['answer'] == ref and r['clean'] == 1)
        if r['exp'] == 3:
            r['rule_on_exact_image'] = int(k['sig_ref'])
    fields = ['exp', 'id', 'ppm', 'seed', 'answer', 'reference', 'correct', 'clean', 'rule_on_exact_image', 'raw']
    with open(os.path.join(HERE, 'results.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader(); w.writerows(res)
    report(key, res)

def report(key, res):
    import scan_time
    st = {}
    for k in key:
        img = __import__('numpy').fromfile(os.path.join(HERE, 'images', f'{k}.rgb'), 'uint8').reshape(200, 200, 3)
        st[k] = scan_time.times(img)
        st[k]['4us'] = scan_time.times(img, 4e-6)[3]
        st[k]['2us'] = scan_time.times(img, 2e-6)[3]
    fast = {(r['id'], r['ppm']): r for r in res if r['exp'] == 3 and 300 <= r['seed'] < 400}  # fast-gate seeds
    g4, g2 = FAST_GATES_US[4], FAST_GATES_US[2]
    base = {(r['exp'], r['id']): r for r in res if r['ppm'] == BASE_PPM}
    ok = lambda r: '' if r['correct'] else ' ✗'
    part = lambda r: '' if r['clean'] else ' (partial)'
    L = ['# Imaging experiments 1, 2, 3 on the shared test set', '',
         f'Generated by `run_all.py`: every image through each experiment, measurement error +-{BASE_PPM} ppm, '
         f'the same seed for all three, f_clk {FCLK / 1e6:.2f} MHz (experiments 2, 3). Scan times: estimate from '
         '`scan_time.py` (gate 10 us for all three, worst-case edge wait, measurement and pass one after the other).',
         '', '## Results per image', '',
         'Experiment 3 also runs with a shorter gate: 4 us (error +-1 250 ppm) and 2 us (+-2 500 ppm).', '',
         '| Image | Description | Dots ref | Exp 1 dots | Exp 2 dots | All circles? | Exp 3 rule on exact image | '
         'Exp 3 (10 us) | Exp 3 (4 us) | Exp 3 (2 us) | Exp 1 scan | Exp 2 scan | Exp 3 scan 10 / 4 / 2 us |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    yn = lambda v: 'yes' if int(v) == 1 else 'no'
    for tid, k in key.items():
        r1, r2, r3 = base[(1, tid)], base[(2, tid)], base[(3, tid)]
        L.append(f"| {tid} | {k['description']} | {k['dots']} | {r1['answer']}{ok(r1)}{part(r1)} | "
                 f"{r2['answer']}{ok(r2)}{part(r2)} | {yn(k['circles'])} | {yn(k['sig_ref'])} | "
                 f"{yn(r3['answer'])}{ok(r3)} | {yn(fast[(tid, g4)]['answer'])}{ok(fast[(tid, g4)])} | "
                 f"{yn(fast[(tid, g2)]['answer'])}{ok(fast[(tid, g2)])} | {st[tid][1]:.1f} s | {st[tid][2]:.1f} s | "
                 f"{st[tid][3]:.2f} / {st[tid]['4us']:.2f} / {st[tid]['2us']:.2f} s |")
    n = len(key)
    s = {e: sum(base[(e, t)]['correct'] for t in key) for e in (1, 2, 3)}
    rule_ok = sum(int(k['sig_ref']) == int(k['circles']) for k in key.values())
    chip_eq_rule = sum(base[(3, t)]['answer'] == int(key[t]['sig_ref']) for t in key)
    mean = lambda e: sum(st[t][e] for t in key) / n
    sf = {g: sum(fast[(t, FAST_GATES_US[g])]['correct'] for t in key) for g in FAST_GATES_US}
    L += ['', '## Summary', '',
          '| | Exp 1 | Exp 2 | Exp 3 |', '|---|---|---|---|',
          '| Goal | count dots >= 21 x 21 px | count dots >= 21 x 21 px | all shapes circles? |',
          '| Input | 5 lines (R, G, B, X, Y) | 1 line, f_clk learned | 1 line, f_clk fixed |',
          '| FAs | 21 654 | 21 280 | 2 702 |',
          '| Chips | 2 | 2 | 1 |',
          '| Pass time | 79.5 us | 58.1 us | 5.2 us |',
          f'| Correct at +-{BASE_PPM} ppm | {s[1]}/{n} | {s[2]}/{n} | {s[3]}/{n} (rule on exact images {rule_ok}/{n}; '
          f'chip = rule {chip_eq_rule}/{n}) |',
          f'| Scan time per image (mean, estimate) | {mean(1):.1f} s | {mean(2):.1f} s | {mean(3):.2f} s |',
          f'| Exp 3 with a 4 us gate | | | {sf[4]}/{n} correct, {mean("4us"):.2f} s |',
          f'| Exp 3 with a 2 us gate | | | {sf[2]}/{n} correct, {mean("2us"):.2f} s |',
          '', '## Noise sweep (same images, seeds and error for all three)', '',
          '| Image | ppm | Exp 1 (dots) | Exp 2 (dots) | Exp 3 (circle) |', '|---|---|---|---|---|']
    sw = {(r['exp'], r['id'], r['ppm']): r for r in res if r['seed'] == 200 + r['ppm']}      # sweep seeds
    for tid in SWEEP_IMAGES:
        for ppm in SWEEP_PPM:
            c = [sw[(e, tid, ppm)] for e in (1, 2, 3)]
            L.append(f"| {tid} | {ppm} | {c[0]['answer']}{ok(c[0])}{part(c[0])} | {c[1]['answer']}{ok(c[1])}{part(c[1])} | "
                     f"{yn(c[2]['answer'] == 1)}{ok(c[2])} |")
    L += ['', '✗ = differs from the reference; (partial) = the output is not a whole count (a logic level broke).']
    open(os.path.join(HERE, 'comparison.md'), 'w').write('\n'.join(L) + '\n')
    print('\n'.join(L))

if __name__ == '__main__':
    main()
