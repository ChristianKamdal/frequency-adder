"""fmtrain: evolve frequency-matrix netlists against a set of cases.

    fmtrain TASK.json [--seed-netlist NET.json] (--kgens 10 | --time 5m) [--objective accuracy|fas]
            [-o best.json] [--verify sim://127.0.0.1:5555]

A task file names the inputs and outputs and lists cases:

{
  "name": "3-bit encoder",
  "profile": "a7",
  "inputs":  {"b0": 0, "b1": 1, "b2": 2},          # name -> input pin
  "outputs": {"y": 0},                              # name -> output pin
  "constants": {"C1": 1000.0},                      # constant-frequency sources the netlist may use (Hz)
  "cases": [ {"in": {"b0": "L1", "b1": "L0", "b2": "L0"}, "out": {"y": 1000.0}}, ... ],
  "test_cases": [ ... ],                            # optional: reported, never used for selection
  "tolerance_hz": 0.5,                              # a case output counts as right within this (or tolerance_rel)
  "mode": "frequency",                              # or "classify": target "H" / "L", output high = above K / 2
  "max_fas": 24, "max_inputs": 4, "max_mult": 8     # genome: FAs, connection slots per FA, multiplicity per slot
}
Input values: a number is a frequency in Hz (level 0); "L0" / "L1" is a level only (0 Hz); or {"hz": .., "level": ..}.

Method: Cartesian-genetic-programming style (1 + lambda) evolution with neutral drift, as in
src/matrix/experiments/evolution/cgp.c. The genome is max_fas FAs in calculation order; each has max_inputs
connection slots (a source times a multiplicity 1..max_mult, or empty; at most 63 list entries) and an
ADD/SUB gene.
Only FAs reachable from the outputs are active: they are the netlist that is exported.

Objectives:
  accuracy  frequency tasks: minimise the mean error (relative to the targets' range), then maximise the share
            of right case outputs; classify tasks: maximise the share of right outputs, then the margin.
            Ties go to fewer FAs, then fewer list entries.
  fas       reach the target accuracy (--target-accuracy, default: the seed's, else 1.0), then use as few
            FAs as possible (then as few list entries: SRAM reads per pass, the main power cost)

The evaluator computes with the chip's exact arithmetic (48-bit values, clamp at K, ADD/SUB by level, input
measurement as the front end does after one gate). --evaluator sim evaluates every candidate on a running
simulator through the SPI path instead (slow, literal). --verify loads the best netlist into a target and
checks every case there.
"""
import argparse
import csv
import json
import math
import random
import sys
import time
import numpy as np
from .chipmodel import measure_step
from .netlist import Netlist, FA, DEFAULT_GATES_S
from .profile import get_profile, PROFILES


# ------------------------------------------------------------------------------------------- task
def _parse_in(v):
    if isinstance(v, str):
        if v.upper() in ('L0', 'L1', 'H', 'L'):
            return 0.0, 1 if v.upper() in ('L1', 'H') else 0
        return float(v), 0
    if isinstance(v, dict):
        return float(v.get('hz', 0.0)), int(v.get('level', 0))
    return float(v), 0


class Task:
    def __init__(self, d, profile=None):
        self.name = d.get('name', 'task')
        self.p = get_profile(profile or d.get('profile', 'a7'))
        self.inputs = dict(d['inputs'])
        self.outputs = dict(d['outputs'])
        self.constants = {k.upper(): float(v) for k, v in d.get('constants', {}).items()}
        self.mode = d.get('mode', 'frequency')
        self.tol_hz = float(d.get('tolerance_hz', 0.0))
        self.tol_rel = float(d.get('tolerance_rel', 0.0))
        if self.mode == 'frequency' and not (self.tol_hz or self.tol_rel):
            self.tol_hz = 0.5
        self.max_fas = int(d.get('max_fas', 24))
        self.max_inputs = int(d.get('max_inputs', 4))
        self.max_mult = int(d.get('max_mult', 8))
        self.cases = self._cases(d.get('cases', []), d.get('cases_csv'))
        self.test_cases = self._cases(d.get('test_cases', []), d.get('test_cases_csv'))
        if not self.cases:
            raise ValueError('the task has no cases')
        gate = int(round(DEFAULT_GATES_S[0] * self.p.f_core))
        self.timeout = int(round(2.0 * self.p.f_core))
        self.gate = gate

    def _cases(self, lst, csv_path):
        cases = []
        for c in lst:
            cases.append(({k: _parse_in(v) for k, v in c['in'].items()}, dict(c['out'])))
        if csv_path:
            with open(csv_path) as f:
                for row in csv.DictReader(f):
                    ins = {k: _parse_in(row[k]) for k in self.inputs}
                    outs = {k: (row[k] if self.mode == 'classify' else float(row[k])) for k in self.outputs}
                    cases.append((ins, outs))
        return cases

    @classmethod
    def load(cls, path, profile=None):
        with open(path) as f:
            return cls(json.load(f), profile)


# ------------------------------------------------------------------------------------------- evaluator
class Problem:
    """Source table and case arrays shared by all candidates."""

    def __init__(self, task, cases):
        p = task.p
        self.task, self.p, self.K = task, p, p.k
        self.in_names = list(task.inputs)
        self.c_names = sorted(task.constants)
        self.out_names = list(task.outputs)
        self.src_names = ['lo', 'hi'] + self.c_names + self.in_names
        self.n_fixed = len(self.src_names)
        Genome.n_fixed = self.n_fixed
        n = len(cases)
        self.n_cases = n
        val = np.zeros((self.n_fixed, n), dtype=np.int64)
        lvl = np.zeros((self.n_fixed, n), dtype=bool)
        lvl[1] = True
        for i, c in enumerate(self.c_names):
            s = p.hz_to_step(task.constants[c])
            val[2 + i] = s
            lvl[2 + i] = s != 0
        base = 2 + len(self.c_names)
        for ci, (ins, _) in enumerate(cases):
            for k, name in enumerate(self.in_names):
                hz, l = ins.get(name, (0.0, 0))
                val[base + k, ci] = measure_step(hz, task.gate, p.f_core, task.timeout)
                lvl[base + k, ci] = bool(l)
        self.val0, self.lvl0 = val, lvl
        # inputs that carry a frequency in any case must not steer ADD/SUB: on the chip their level toggles
        self.freq_inputs = {nm for nm in self.in_names if any(ins.get(nm, (0.0, 0))[0] > 0 for ins, _ in cases)}
        self.in_hz = [{n: ins.get(n, (0.0, 0)) for n in self.in_names} for ins, _ in cases]
        # targets
        self.classify = task.mode == 'classify'
        tgt = np.zeros((len(self.out_names), n), dtype=np.float64)
        for ci, (_, outs) in enumerate(cases):
            for o, name in enumerate(self.out_names):
                t = outs[name]
                if self.classify:
                    tgt[o, ci] = 1.0 if str(t).upper() in ('H', '1', 'TRUE') or t is True else 0.0
                else:
                    tgt[o, ci] = float(t)
        self.tgt = tgt
        tol = np.maximum(task.tol_hz, task.tol_rel * np.abs(tgt))
        self.tol = tol
        span = float(np.max(np.abs(tgt))) if (tgt.size and not self.classify) else 0.0
        self.err_scale = max(span, 1.0)          # errors relative to the targets' range: a useful gradient

    def run(self, g):
        """Values of the output sources of genome g for every case: (outputs, cases) int64."""
        n_fixed = self.n_fixed
        active = g.active()
        vals = {}
        lvls = {}

        def get(ref):
            if ref < n_fixed:
                return self.val0[ref], self.lvl0[ref]
            return vals[ref], lvls[ref]

        K = self.K
        for j in active:
            acc = np.zeros(self.n_cases, dtype=np.int64)
            for r, m in g.ins[j]:
                if m:
                    acc += get(r)[0] * m
            sub = get(g.sub[j])[1]
            add_v = np.minimum(acc, K)
            sub_v = np.where(acc >= K, 0, K - acc)
            v = np.where(sub, sub_v, add_v)
            vals[n_fixed + j] = v
            lvls[n_fixed + j] = v != 0
        return np.array([get(r)[0] for r in g.outs])

    def score(self, g):
        out = self.run(g)
        hz = out.astype(np.float64) * (self.p.f_core / 2 ** 48)
        if self.classify:
            pred = out >= (self.K // 2)
            right = pred == (self.tgt > 0.5)
            margin = np.abs(out.astype(np.float64) / self.K - 0.5)
            err = float(np.mean(np.where(right, 0.0, 1.0 - margin)))
        else:
            d = np.abs(hz - self.tgt)
            right = d <= self.tol
            err = float(np.mean(np.minimum(d / self.err_scale, 1.0)))
        acc = float(np.mean(right))
        act = g.active()
        entries = sum(m for j in act for r, m in g.ins[j])
        return acc, err, len(act), entries, hz


# ------------------------------------------------------------------------------------------- genome
class Genome:
    def __init__(self, n, a, n_out):
        self.ins = [[(-1, 0)] * a for _ in range(n)]     # slots: (source, multiplicity); 0 = empty
        self.sub = [0] * n
        self.outs = [0] * n_out
        self._act = None

    def copy(self):
        g = Genome.__new__(Genome)
        g.ins = [list(r) for r in self.ins]
        g.sub = list(self.sub)
        g.outs = list(self.outs)
        g._act = None
        return g

    def active(self):
        """Indices (in calculation order) of the FAs reachable from the outputs."""
        if self._act is None:
            n_fixed = Genome.n_fixed
            seen = set()
            stack = [r - n_fixed for r in self.outs if r >= n_fixed]
            while stack:
                j = stack.pop()
                if j in seen:
                    continue
                seen.add(j)
                for r in [r for r, m in self.ins[j] if m] + [self.sub[j]]:
                    if r >= n_fixed and (r - n_fixed) not in seen:
                        stack.append(r - n_fixed)
            self._act = sorted(seen)
        return self._act


class Evolver:
    def __init__(self, prob, n_nodes, arity, rng, p_empty=0.35, max_mult=8):
        self.prob, self.n, self.a, self.r = prob, n_nodes, arity, rng
        self.p_empty = p_empty
        self.max_mult = max(1, min(max_mult, 63))
        nf = prob.n_fixed
        n_c = len(prob.c_names)
        base = 2 + n_c
        freq = [base + i for i, nm in enumerate(prob.in_names) if nm in prob.freq_inputs]
        level = [base + i for i, nm in enumerate(prob.in_names) if nm not in prob.freq_inputs]
        self.data_fixed = list(range(2, base)) + freq             # C sources and frequency inputs
        self.level_fixed = [0, 1] + level                         # ADD/SUB: constants and level-only inputs

    def rand_ref(self, j):
        k = len(self.data_fixed) + j
        i = self.r.randrange(k)
        return self.data_fixed[i] if i < len(self.data_fixed) else self.prob.n_fixed + (i - len(self.data_fixed))

    def rand_mult(self):
        return 1 if self.r.random() < 0.5 else self.r.randint(1, self.max_mult)

    def rand_in(self, j):
        if self.r.random() < self.p_empty:
            return (-1, 0)
        return (self.rand_ref(j), self.rand_mult())

    def mutate_slot(self, j, slot):
        ref, m = slot
        x = self.r.random()
        if m == 0 or x < 0.4:
            return (self.rand_ref(j), self.rand_mult())
        if x < 0.6:
            return (-1, 0)
        if x < 0.8:
            return (ref, max(1, min(self.max_mult, m + self.r.choice((-1, 1)))))
        return (ref, self.rand_mult())

    def rand_sub(self, j):
        k = len(self.level_fixed) + j
        i = self.r.randrange(k)
        if i < len(self.level_fixed):
            return self.level_fixed[i]
        return self.prob.n_fixed + (i - len(self.level_fixed))

    def rand_out(self):
        nf = self.prob.n_fixed
        if self.r.random() < 0.9:
            return nf + self.r.randrange(self.n)
        return self.r.choice(self.data_fixed + [0, 1])

    def random_genome(self):
        g = Genome(self.n, self.a, len(self.prob.out_names))
        for j in range(self.n):
            g.ins[j] = [self.rand_in(j) for _ in range(self.a)]
            g.sub[j] = 0 if self.r.random() < 0.6 else self.rand_sub(j)
        g.outs = [self.rand_out() for _ in g.outs]
        return g

    def mutate(self, g, max_genes=3):
        c = g.copy()
        n_genes = self.n * (self.a + 1) + len(c.outs)
        for _ in range(self.r.randint(1, max_genes)):
            i = self.r.randrange(n_genes)
            if i < self.n * self.a:
                j, k = divmod(i, self.a)
                c.ins[j][k] = self.mutate_slot(j, c.ins[j][k])
                tot = sum(m for _, m in c.ins[j])
                if tot > 63:                                   # at most 63 list entries per FA
                    r_, m_ = c.ins[j][k]
                    c.ins[j][k] = (r_, max(0, m_ - (tot - 63)))
            elif i < self.n * (self.a + 1):
                j = i - self.n * self.a
                c.sub[j] = self.rand_sub(j)
            else:
                c.outs[i - self.n * (self.a + 1)] = self.rand_out()
        return c


# ------------------------------------------------------------------------------------------- seed / export
def genome_from_netlist(nl, prob, n_nodes, arity):
    """Seed: the netlist's FAs (in calculation order) become the first genome nodes."""
    c = nl.compile(prob.p)
    order = sorted(c.fa_id, key=lambda n: c.fa_id[n])
    if len(order) > n_nodes:
        raise ValueError(f'seed has {len(order)} FAs, more than max_fas {n_nodes}')
    a = max([arity] + [len(set(f.ins)) for f in nl.fas])
    g = Genome(n_nodes, a, len(prob.out_names))
    nf = prob.n_fixed
    idx = {n: nf + i for i, n in enumerate(order)}
    fixed = {n: i for i, n in enumerate(prob.src_names)}

    def ref(s):
        if s in idx:
            return idx[s]
        low = s.lower()
        if low in ('lo', 'add', 'low'):
            return 0
        if low in ('hi', 'sub', 'high'):
            return 1
        if s.upper() in fixed:
            return fixed[s.upper()]
        if s in fixed:
            return fixed[s]
        raise ValueError(f'seed source {s!r} is not an input or constant of the task')

    byname = {f.name: f for f in nl.fas}
    for f in nl.fas:
        if f.sub in prob.freq_inputs:
            print(f'warning: seed FA {f.name} uses input {f.sub} as ADD/SUB, but {f.sub} carries a frequency in the '
                  'cases; on the chip its level toggles', file=sys.stderr)
    for i, n in enumerate(order):
        f = byname[n]
        counts = {}
        for s in f.ins:
            counts[s] = counts.get(s, 0) + 1
        slots = [(ref(s), m) for s, m in counts.items()]
        g.ins[i] = slots + [(-1, 0)] * (a - len(slots))
        g.sub[i] = ref(f.sub)
    pins = {pin: src for pin, (src, _, _) in nl.outputs.items()}
    for o, name in enumerate(prob.out_names):
        pin = prob.task.outputs[name]
        if pin not in pins:
            raise ValueError(f'seed netlist has no output pin {pin} ({name})')
        g.outs[o] = ref(pins[pin])
    return g, a


def netlist_from_genome(g, prob, name):
    t = prob.task
    nl = Netlist(name=name, profile=t.p.name)
    nl.inputs = dict(t.inputs)
    nl.constants = {c: ('hz', t.constants[c]) for c in prob.c_names}
    nf = prob.n_fixed
    act = g.active()
    fa_name = {nf + j: f'fa{k}' for k, j in enumerate(act)}

    def nm(r):
        return fa_name[r] if r >= nf else prob.src_names[r]

    for j in act:
        sub = nm(g.sub[j])
        nl.fas.append(FA(fa_name[nf + j], [nm(r) for r, m in g.ins[j] for _ in range(m)], sub))
    for o, name in enumerate(prob.out_names):
        nl.outputs[t.outputs[name]] = (nm(g.outs[o]), False, True)
    return nl


# ------------------------------------------------------------------------------------------- sim evaluator
class SimProblem(Problem):
    """Evaluates candidates on a running simulator or board through the SPI path (slow)."""

    def __init__(self, task, cases, target):
        super().__init__(task, cases)
        from .transport import open_target
        from .device import Device
        self.t = open_target(target, task.p.name)
        self.dev = Device(self.t, task.p)
        if not hasattr(self.t, 'stim'):
            raise ValueError('--evaluator sim needs a simulator target (it sets the inputs)')

    def run(self, g):
        nl = netlist_from_genome(g, self, 'candidate')
        c = nl.compile(self.p)
        bad = self.dev.load(c, verify=False, keep_shadow=False)
        if bad:
            raise RuntimeError(bad)
        res = np.zeros((len(self.out_names), self.n_cases), dtype=np.int64)
        for ci, ins in enumerate(self.in_hz):
            for name, (hz, lvl) in ins.items():
                self.t.stim(self.task.inputs[name], hz, lvl)
            for o, name in enumerate(self.out_names):
                w = c.outcfg[self.task.outputs[name]]
                res[o, ci] = self.dev.value(w & 0xFFFF)
        return res


def verify(nl, task, target, log=print):
    """Load nl into a target and check every case there against the evaluator's exact prediction."""
    from .transport import open_target
    from .device import Device
    prob = Problem(task, task.cases)
    t = open_target(target, task.p.name)
    d = Device(t, task.p)
    c = nl.compile(task.p)
    bad = d.load(c)
    if bad:
        raise RuntimeError(f'readback mismatches: {bad[:5]}')
    exp_model = __import__('frequency_matrix.chipmodel', fromlist=['ChipModel']).ChipModel(task.p, 'gate')
    from .transport import LocalTransport
    lt = LocalTransport(exp_model)
    Device(lt, task.p).load(c)
    n_ok = n_tot = 0
    worst = []
    for ci, ins in enumerate(prob.in_hz):
        for name, (hz, lvl) in ins.items():
            t.stim(task.inputs[name], hz, lvl)
            lt.stim(task.inputs[name], hz, lvl)
        for name in prob.out_names:
            w = c.outcfg[task.outputs[name]]
            got = d.value(w & 0xFFFF)
            exp = exp_model.value(w & 0xFFFF)
            n_tot += 1
            if got == exp:
                n_ok += 1
            else:
                worst.append((ci, name, got, exp))
    t.close()
    log(f'verify on {target}: {n_ok}/{n_tot} case outputs bit-identical with the evaluator' +
        ('' if not worst else f'; first differences: {worst[:3]}'))
    return not worst


# ------------------------------------------------------------------------------------------- C core
_LIB = None


def load_core(verbose=False):
    """Build (once) and load fmevo.c. Returns None when no C compiler is available."""
    global _LIB
    if _LIB is not None:
        return _LIB or None
    import ctypes
    import os
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    src = Path(__file__).with_name('fmevo.c')
    ext = '.dll' if sys.platform.startswith('win') else '.so'
    cache = Path(os.environ.get('FMTRAIN_CACHE', Path(tempfile.gettempdir()) / 'fmtrain'))
    cache.mkdir(parents=True, exist_ok=True)
    lib = cache / f'fmevo_{int(src.stat().st_mtime)}{ext}'
    cc = shutil.which('gcc') or shutil.which('cc')
    try:
        if not lib.exists():
            if not cc:
                raise OSError('no C compiler')
            r = subprocess.run([cc, '-O3', '-shared', '-fPIC', str(src), '-o', str(lib), '-lm'],
                               capture_output=True, text=True)
            if r.returncode:
                raise OSError(r.stderr)
        L = ctypes.CDLL(str(lib))
    except OSError as e:
        if verbose:
            print(f'fmtrain: C core not available ({str(e).strip()[:120]}); using the Python loop', file=sys.stderr)
        _LIB = False
        return None
    c_int, c_d, c_ll, c_ull = ctypes.c_int, ctypes.c_double, ctypes.c_longlong, ctypes.c_ulonglong
    P = ctypes.c_void_p
    L.fm_evolve.restype = c_int
    L.fm_evolve.argtypes = [c_int] * 9 + [P, P, P, P, ctypes.c_int64, c_d, c_d, c_d, c_d, P, c_int, P, c_int,
                                          P, P, P, P, c_ll, c_d, c_ull, P]
    L.fm_run.restype = None
    L.fm_run.argtypes = [c_int] * 5 + [P, P, ctypes.c_int64, P, P, P, P, P]
    _LIB = L
    return L


def _arrays(g, n, a):
    iref = np.array([r for row in g.ins for r, m in row], dtype=np.int32)
    imul = np.array([m for row in g.ins for r, m in row], dtype=np.int32)
    return iref, imul, np.array(g.sub, dtype=np.int32), np.array(g.outs, dtype=np.int32)


def _from_arrays(g, iref, imul, sub, outs, n, a):
    g.ins = [[(int(iref[j * a + k]), int(imul[j * a + k])) for k in range(a)] for j in range(n)]
    g.sub = [int(x) for x in sub]
    g.outs = [int(x) for x in outs]
    g._act = None


def run_c(prob, g, n, a):
    """Outputs of genome g computed by the C core (same as prob.run(g))."""
    L = load_core()
    iref, imul, sub, outs = _arrays(g, n, a)
    out = np.zeros((len(prob.out_names), prob.n_cases), dtype=np.int64)
    v0 = np.ascontiguousarray(prob.val0, dtype=np.int64)
    l0 = np.ascontiguousarray(prob.lvl0, dtype=np.uint8)
    L.fm_run(prob.n_fixed, prob.n_cases, len(prob.out_names), n, a, v0.ctypes.data, l0.ctypes.data, prob.K,
             iref.ctypes.data, imul.ctypes.data, sub.ctypes.data, outs.ctypes.data, out.ctypes.data)
    return out


# ------------------------------------------------------------------------------------------- main loop
def _parse_time(s):
    if s is None:
        return None
    s = str(s).strip().lower()
    mult = {'s': 1, 'm': 60, 'h': 3600}
    if s[-1] in mult:
        return float(s[:-1]) * mult[s[-1]]
    return float(s)


def train(task, seed_nl=None, kgens=None, time_limit=None, objective='accuracy', target_accuracy=None,
          lam=4, rng_seed=1, max_fas=None, max_inputs=None, log=print, log_every=1000, evaluator='model',
          eval_target=None, progress_csv=None, use_c=True):
    rng = random.Random(rng_seed)
    prob = SimProblem(task, task.cases, eval_target) if evaluator == 'sim' else Problem(task, task.cases)
    n_nodes = max_fas or task.max_fas
    arity = max_inputs or task.max_inputs
    if seed_nl is not None:
        n_nodes = max(n_nodes, len(seed_nl.fas))
        parent, arity = genome_from_netlist(seed_nl, prob, n_nodes, arity)
        ev = Evolver(prob, n_nodes, arity, rng, max_mult=task.max_mult)
    else:
        ev = Evolver(prob, n_nodes, arity, rng, max_mult=task.max_mult)
        parent = ev.random_genome()
    ps = prob.score(parent)
    if target_accuracy is None:
        target_accuracy = ps[0] if (seed_nl is not None and objective == 'fas') else 1.0

    def key(s):
        acc, err, fas, entries, _ = s
        if objective == 'fas':
            reached = acc >= target_accuracy - 1e-12
            return (min(acc, target_accuracy), -fas if reached else 0, -entries if reached else 0, acc, -err)
        if prob.classify:
            return (acc, -err, -fas, -entries)
        return (-err, acc, -fas, -entries)        # frequency targets: the error is the smooth gradient

    pk = key(ps)
    log(f'start: accuracy {ps[0]:.4f}, error {ps[1]:.5f}, {ps[2]} FAs, {ps[3]} entries '
        f'({"seed" if seed_nl is not None else "random genome"}; genome {n_nodes} FAs x {arity} inputs; '
        f'objective {objective}' + (f', target accuracy {target_accuracy:.4f}' if objective == 'fas' else '') + ')')
    t0 = time.time()
    max_gen = int(kgens * 1000) if kgens else None
    if max_gen is None and time_limit is None:
        max_gen = 10000
    gen = 0
    rows = []
    core = load_core(verbose=True) if (use_c and evaluator == 'model') else None
    if core is not None:
        v0 = np.ascontiguousarray(prob.val0, dtype=np.int64)
        l0 = np.ascontiguousarray(prob.lvl0, dtype=np.uint8)
        tgt = np.ascontiguousarray(prob.tgt, dtype=np.float64)
        tol = np.ascontiguousarray(np.broadcast_to(prob.tol, prob.tgt.shape), dtype=np.float64)
        dfx = np.array(ev.data_fixed, dtype=np.int32)
        lfx = np.array(ev.level_fixed, dtype=np.int32)
        iref, imul, sub, outs = _arrays(parent, n_nodes, ev.a)
        stats = np.zeros(4)
        while True:
            chunk = log_every if max_gen is None else min(log_every, max_gen - gen)
            remaining = -1.0 if time_limit is None else time_limit - (time.time() - t0)
            if chunk <= 0 or (time_limit is not None and remaining <= 0):
                break
            done = core.fm_evolve(prob.n_fixed, prob.n_cases, len(prob.out_names), n_nodes, ev.a, ev.max_mult,
                                  int(prob.classify), 1 if objective == 'fas' else 0, lam, v0.ctypes.data,
                                  l0.ctypes.data, tgt.ctypes.data, tol.ctypes.data, prob.K,
                                  prob.p.f_core / 2 ** 48, prob.err_scale, ev.p_empty, target_accuracy,
                                  dfx.ctypes.data, len(dfx), lfx.ctypes.data, len(lfx), iref.ctypes.data,
                                  imul.ctypes.data, sub.ctypes.data, outs.ctypes.data, chunk, remaining,
                                  rng.getrandbits(64) | 1, stats.ctypes.data)
            gen += done
            el = time.time() - t0
            log(f'gen {gen:10d}  {el:7.1f} s  accuracy {stats[0]:.4f}  error {stats[1]:.5f}  '
                f'FAs {int(stats[2]):3d}  entries {int(stats[3]):4d}')
            rows.append((gen, round(el, 2), stats[0], stats[1], int(stats[2]), int(stats[3])))
            if done < chunk:
                break
        _from_arrays(parent, iref, imul, sub, outs, n_nodes, ev.a)
        ps = prob.score(parent)
        max_gen = gen                      # the Python loop below does nothing more
    while True:
        if max_gen is not None and gen >= max_gen:
            break
        if time_limit is not None and time.time() - t0 >= time_limit:
            break
        gen += 1
        best_c, best_s, best_k = None, None, None
        for _ in range(lam):
            ch = ev.mutate(parent)
            s = prob.score(ch)
            k = key(s)
            if best_k is None or k > best_k:
                best_c, best_s, best_k = ch, s, k
        if best_k >= pk:
            parent, ps, pk = best_c, best_s, best_k
        if gen % log_every == 0:
            el = time.time() - t0
            log(f'gen {gen:8d}  {el:7.1f} s  accuracy {ps[0]:.4f}  error {ps[1]:.5f}  FAs {ps[2]:3d}  entries {ps[3]:4d}')
            rows.append((gen, round(el, 2), ps[0], ps[1], ps[2], ps[3]))
    el = time.time() - t0
    rows.append((gen, round(el, 2), ps[0], ps[1], ps[2], ps[3]))
    if progress_csv:
        with open(progress_csv, 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['generation', 'seconds', 'accuracy', 'error', 'fas', 'entries'])
            w.writerows(rows)
    log(f'done: {gen} generations in {el:.1f} s ({gen * lam / max(el, 1e-9):,.0f} evaluations/s): '
        f'accuracy {ps[0]:.4f}, {ps[2]} FAs, {ps[3]} list entries')
    return parent, ps, prob


def main(argv=None):
    ap = argparse.ArgumentParser(prog='fmtrain', description='Evolve frequency-matrix netlists against a task.')
    ap.add_argument('task', help='task JSON file')
    ap.add_argument('--seed-netlist', help='start from this netlist (fmtool format) instead of a random genome')
    ap.add_argument('--kgens', type=float, help='stop after this many thousand generations')
    ap.add_argument('--time', help='stop after this long: 90, 90s, 5m, 1h (both limits: whichever comes first)')
    ap.add_argument('--objective', choices=['accuracy', 'fas'], default='accuracy',
                    help='accuracy (default), or fas: fewest FAs (power) at the target accuracy')
    ap.add_argument('--target-accuracy', type=float, help='objective fas: accuracy to keep (default: the seed\'s, else 1.0)')
    ap.add_argument('--max-fas', type=int, help='genome size in FAs (default from the task, 24)')
    ap.add_argument('--max-inputs', type=int, help='connection slots per FA (default from the task, 4)')
    ap.add_argument('--lambda', dest='lam', type=int, default=4, help='offspring per generation (default 4)')
    ap.add_argument('--rng-seed', type=int, default=1)
    ap.add_argument('--profile', choices=sorted(PROFILES), help='override the task profile')
    ap.add_argument('--evaluator', choices=['model', 'sim'], default='model',
                    help='model: exact vectorised evaluator (default); sim: every candidate through --eval-target')
    ap.add_argument('--eval-target', default='sim://127.0.0.1:5555', help='simulator for --evaluator sim')
    ap.add_argument('-o', '--output', default='best_netlist.json', help='best netlist (fmtool format)')
    ap.add_argument('--progress', help='write progress to this CSV file')
    ap.add_argument('--log-every', type=int, default=100000, help='log every N generations (default 100000)')
    ap.add_argument('--python', action='store_true', help='use the Python loop instead of the C core')
    ap.add_argument('--verify', metavar='TARGET', help='load the result into TARGET (sim://..., local) and check every case')
    a = ap.parse_args(argv)
    task = Task.load(a.task, a.profile)
    if a.max_inputs and a.max_inputs > 63:
        sys.exit('fmtrain: an FA has at most 63 list entries')
    seed = Netlist.load(a.seed_netlist) if a.seed_netlist else None
    g, s, prob = train(task, seed, a.kgens, _parse_time(a.time), a.objective, a.target_accuracy, a.lam, a.rng_seed,
                       a.max_fas, a.max_inputs, log_every=a.log_every, evaluator=a.evaluator,
                       eval_target=a.eval_target, progress_csv=a.progress, use_c=not a.python)
    nl = netlist_from_genome(g, prob, f'{task.name} (fmtrain, {a.objective})')
    nl.save(a.output)
    c = nl.compile(task.p)
    print(f'saved {a.output}: {c.summary()}')
    if task.test_cases:
        tp = Problem(task, task.test_cases)
        ts = tp.score(g)
        print(f'test cases (not used in training): accuracy {ts[0]:.4f} on {len(task.test_cases)} cases')
    if a.verify:
        ok = verify(nl, task, a.verify)
        if not ok:
            sys.exit(1)


if __name__ == '__main__':
    main()
