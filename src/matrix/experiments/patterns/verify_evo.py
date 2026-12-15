"""Runs an evolved 3b netlist (gen_netlist_evo.py) through the chip simulation (sim_par.c) on the shared test set,
at a 4 us gate (+-1 250 ppm), and compares every answer with the evolution's prediction and with the truth.

    python3 verify_evo.py evo/guided_s1.json      (build the netlist first: python3 gen_netlist_evo.py ...)
"""
import csv
import json
import os
import subprocess
import sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
TS = os.path.join(HERE, '..', 'imaging_testset')
src = sys.argv[1]
name = os.path.splitext(os.path.basename(src))[0]
res = json.load(open(src))
net = os.path.join(HERE, f'netlist_evo_{name}.txt')
probes = os.path.join(HERE, f'netlist_evo_{name}_probes.txt')
key = list(csv.DictReader(open(os.path.join(TS, 'testset.csv'))))

def run(a):
    i, r = a
    out = subprocess.run([os.path.join(HERE, 'sim_par'), net, os.path.join(TS, 'images', f"{r['id']}.rgb"), '200', '200',
                          '10', '990000', '990000', '1250', '0', str(500 + i), probes], capture_output=True, text=True)
    return r['id'], int(out.stdout.split()[1]), int(r['circles'])

if __name__ == '__main__':
    with Pool(2) as p:
        rows = p.map(run, list(enumerate(key)))
    pred = res['test_answers']
    same = sum(a == pred[i] for i, a, t in rows)
    right = sum(a == t for i, a, t in rows)
    wrong = [i for i, a, t in rows if a != t]
    print(f'{name}: chip simulation {right}/22 right (wrong: {", ".join(wrong) or "none"}); '
          f'equal to the evolution\'s prediction on {same}/22')
