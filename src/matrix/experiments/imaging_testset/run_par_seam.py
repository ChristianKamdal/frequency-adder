"""Experiment 3b with bands that do NOT overlap (the sensor shifts N rows on row complete instead of N - 2).

The 2 window rows across each seam between bands are never complete, so 2 of every N window rows are lost.
Runs N = 10 and 18 at the 4 us gate on the shared test set (needs run_par.py's build/ first) and prints
the score, the bit-exact check against par_reference.counts_par(.., step=N) and the answers that change
compared with overlapping bands (results_par.csv).

    python3 run_par_seam.py
"""
import csv, os, subprocess, sys
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE)
sys.path.insert(0, '../patterns')
from par_reference import counts_par, dark_of
from signature import is_circle
key = list(csv.DictReader(open('testset.csv')))
def run(a):
    n, step, tid, seed = a
    out = subprocess.run(['build/sim_par', f'build/netlist_par{n}.txt', f'images/{tid}.rgb', '200', '200', str(n),
                          '990000', '990000', '1250', '0', str(seed), f'build/netlist_par{n}_probes.txt', str(step)],
                         capture_output=True, text=True).stdout.split()
    d = dict(t.split('=') for t in out[2:] if '=' in t)
    ref = counts_par(dark_of(f'images/{tid}.rgb'), n, step)
    exact = all(str(v) == d[k] for k, v in ref.items())
    return n, step, tid, int(out[1]), exact, int(is_circle(ref)), d['Sh'], d['Sv'], d['Dp'], d['Dn']
jobs = [(n, n, k['id'], 700 + i) for n in (10, 18) for i, k in enumerate(key)]
with Pool(2) as p:
    res = p.map(run, jobs)
truth = {k['id']: int(k['circles']) for k in key}
base = {r['id']: int(r['answer']) for r in csv.DictReader(open('results_par.csv')) if r['N'] == '10' and r['gate_us'] == '4'}
for n in (10, 18):
    rows = [r for r in res if r[0] == n]
    ok = sum(r[3] == truth[r[2]] for r in rows); ex = sum(r[4] for r in rows)
    changed = [f"{r[2]} ({'yes' if r[3] else 'no'}, truth {'yes' if truth[r[2]] else 'no'}; Sh {r[6]} Sv {r[7]} Dp {r[8]} Dn {r[9]})" for r in rows if r[3] != base[r[2]]]
    print(f"N={n}, step {n} (no overlap): correct {ok}/22, counts bit-exact vs its reference {ex}/22; answers changed vs overlap: {changed}")
