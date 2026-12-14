"""The RTL (GHDL) as a chip: scripted replay for checking, and an interactive engine for fmsim.

* check(): load a netlist and stimulus through the host tool into BOTH the Python model and the VHDL
  (tb_fm_replay.vhd around fm_chip), then compare every SPI reply bit for bit and every output's edge
  count. This is what makes the tool and the simulator a checked pair.
* RtlChip: fm_chip running in GHDL behind named pipes. fmsim --engine rtl serves it over the same TCP
  protocol as the Python model. Simulated time only advances while commands run, so stimulus changes are
  followed by a timed window (default: two gate times) in which the RTL measures and computes.

Needs GHDL (VHDL-2008) on PATH. The VHDL sources are found at src/matrix in this repository
(or --hdl-dir / FM_HDL_DIR).
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from .chipmodel import ChipModel
from .device import Device
from .profile import get_profile, IN_BASE, C_BASE
from .transport import RecordTransport
from . import regmap as R

SRC_FILES = ['fm_pkg', 'fm_ram', 'fm_link_tx', 'fm_link_rx', 'fm_core', 'fm_spi', 'fm_clock_unit',
             'fm_tdc_stub', 'fm_chip']


class RtlError(RuntimeError):
    pass


def hdl_dir(override=None):
    d = Path(override or os.environ.get('FM_HDL_DIR') or Path(__file__).resolve().parents[2] / 'matrix')
    if not (d / 'rtl' / 'fm_chip.vhd').exists():
        raise RtlError(f'VHDL sources not found in {d} (use --hdl-dir)')
    return d


def generics(p):
    return {'N_IN': p.n_in, 'N_OUT': p.n_out, 'M': p.m, 'B': p.b, 'N_IMP': p.n_imp, 'N_EXP': p.n_exp,
            'N_ROUTE': p.n_route, 'N_LEV': p.n_lev, 'N_TX': p.n_tx, 'N_RX': p.n_rx,
            'FULL_SCALE_DIV': p.full_scale_div, 'TCLK_PS': int(round(1e12 / p.f_core))}


def build(work=None, hdl=None):
    """Analyse and elaborate tb_fm_replay. Returns the work directory (cached per source state)."""
    if not shutil.which('ghdl'):
        raise RtlError('GHDL not found on PATH (Ubuntu: apt install ghdl)')
    h = hdl_dir(hdl)
    files = [h / 'rtl' / f'{f}.vhd' for f in SRC_FILES] + [h / 'tb' / 'tb_fm_replay.vhd']
    stamp = str(max(f.stat().st_mtime for f in files))
    work = Path(work or Path(tempfile.gettempdir()) / 'fm_rtl_work')
    work.mkdir(parents=True, exist_ok=True)
    if (work / 'stamp').exists() and (work / 'stamp').read_text() == stamp:
        return work
    for cmd in (['ghdl', '-a', '--std=08', f'--workdir={work}'] + [str(f) for f in files],
                ['ghdl', '-e', '--std=08', f'--workdir={work}', 'tb_fm_replay']):
        r = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
        if r.returncode:
            raise RtlError('GHDL failed:\n' + r.stdout + r.stderr)
    (work / 'stamp').write_text(stamp)
    return work


def _run_cmd(work, p, fin, fout):
    g = generics(p)
    return (['ghdl', '-r', '--std=08', f'--workdir={work}', 'tb_fm_replay', '--ieee-asserts=disable']
            + [f'-g{k}={v}' for k, v in g.items()] + [f'-gIN_FILE={fin}', f'-gOUT_FILE={fout}'])


def run_script(script, profile, work=None, hdl=None, timeout=3600):
    """Run a recorded script through the RTL; returns the reply lines."""
    p = get_profile(profile)
    work = build(work, hdl)
    out = Path(script).with_suffix('.out')
    r = subprocess.run(_run_cmd(work, p, Path(script).resolve(), out.resolve()), cwd=work,
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RtlError('simulation failed:\n' + r.stdout[-2000:] + r.stderr[-2000:])
    return out.read_text().split('\n')


def settle_clocks(compiled, stim):
    """Clocks the RTL needs after a stimulus change: two gate times plus a few input periods."""
    p = compiled.profile
    gates = [int(round(s * p.f_core)) for s in (list(compiled.netlist.gates_s) + [0.0005] * 4)[:4]]
    longest = max((p.f_core / hz for _, hz, _ in stim if hz), default=0)
    return int(2 * max(gates) + 3 * longest + 2000)


def check(compiled, stim, window_clocks=None, script='rtl_check.txt', work=None, hdl=None, log=print):
    """stim: list of (pin, hz or None, level or None). Frequencies must be f_core / whole number.
    Returns (ok, report lines)."""
    p = compiled.profile
    model = ChipModel(p, 'gate')
    t = RecordTransport(script, model)
    d = Device(t, p)
    bad = d.load(compiled)
    if bad:
        raise RtlError(f'model readback mismatch before the RTL even ran: {bad[:5]}')
    for pin, hz, lvl in stim:
        t.stim(pin, hz, lvl)
    t.wait_hint(settle_clocks(compiled, stim))
    d.values(compiled)
    d.status()
    window = window_clocks or int(p.f_core * 0.002)
    for pin, w in enumerate(compiled.outcfg):
        if w & R.OUT_ENABLE:
            t.count_edges(pin, window)
    t.f.write('Q\n')
    t.close()
    n_frames = sum(1 for e in t.expected if e[0] == 'S')
    log(f'rtl check: {n_frames} SPI frames, {len(t.expected) - n_frames} output windows; running GHDL ...')
    lines = [l for l in run_script(script, p, work, hdl) if l and l[0] in 'SC']
    report, ok = [], True
    if len(lines) != len(t.expected):
        return False, [f'reply count differs: RTL {len(lines)}, expected {len(t.expected)}']
    for i, (exp, got) in enumerate(zip(t.expected, lines)):
        if exp[0] == 'S':
            if got != f'S {exp[1]}':
                ok = False
                report.append(f'frame {i}: RTL {got[2:]} model {exp[1]}')
        else:
            o, clocks = exp[1], exp[2]
            hz = o['hz'] if o['mode'] in ('nco', 'raw') else 0.0
            if o['mode'] == 'const':
                lo = hi = 0
            else:
                x = hz * clocks / p.f_core
                lo, hi = int(x) - 1, int(x) + 1
            cnt = int(got.split()[1])
            line = (f'output {o["pin"]} ({o["mode"]}, {hz:.3f} Hz): {cnt} rising edges in {clocks} clocks, '
                    f'expected {lo}..{hi}')
            if not lo <= cnt <= hi:
                ok = False
                line += '  MISMATCH'
            report.append(line)
    report.insert(0, f'{n_frames} SPI frames compared bit for bit: ' +
                  ('all equal' if all(not r.startswith('frame') for r in report) else 'DIFFERENCES'))
    return ok, report


class RtlChip:
    """fm_chip in GHDL behind named pipes, with the same interface fmsim uses for the Python model."""

    def __init__(self, profile='a7', window_s=None, work=None, hdl=None):
        self.p = get_profile(profile)
        self.measure_mode = 'rtl'
        self.work = build(work, hdl)
        self.tmp = Path(tempfile.mkdtemp(prefix='fm_rtl_'))
        fin, fout = self.tmp / 'in', self.tmp / 'out'
        os.mkfifo(fin)
        os.mkfifo(fout)
        self.proc = subprocess.Popen(_run_cmd(self.work, self.p, fin, fout), cwd=self.work,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.wf = open(fin, 'w')
        self.rf = open(fout, 'r')
        self.window = int(self.p.f_core * (window_s if window_s is not None else 0.0011))
        self.in_hz = [0.0] * self.p.n_in
        self.in_lvl = [0] * self.p.n_in
        self.in_val = [0] * self.p.n_in
        self.passes = 0
        self.pass_clocks = 0
        self.sync_count = 0
        self.ab = 0

    def _cmd(self, line):
        if self.proc.poll() is not None:
            raise RtlError('the RTL simulation has stopped')
        self.wf.write(line + '\n')
        self.wf.flush()
        r = self.rf.readline()
        if not r:
            raise RtlError('no reply from the RTL simulation')
        return r.strip()

    def spi(self, mosi):
        r = self._cmd('S ' + bytes(mosi).hex())
        miso = bytes.fromhex(r[2:])
        if mosi and mosi[0] in (R.CMD_COMMIT, R.CMD_COPY):
            self.wait(2 * max(self.p.m * 64, self.p.n_route) + 64 if mosi[0] == R.CMD_COPY else 64)
        return miso

    def wait(self, clocks):
        self._cmd(f'W {int(clocks)}')

    def update_pin(self):
        self._cmd('U')

    def sync_pin(self):
        self._cmd('Y')
        self.sync_count += 1

    def reset(self):
        self._cmd('R')

    @property
    def irq(self):
        return self._cmd('O').split()[3] == '1'

    def sim_time_ns(self):
        return int(self._cmd('T').split()[1])

    def set_input(self, pin, hz=None, level=None):
        if hz is not None:
            period = round(self.p.f_core / hz) if hz > 0 else 0
            self.in_hz[pin] = self.p.f_core / period if period else 0.0
            self._cmd(f'F {pin} {period}')
        if level is not None:
            self.in_lvl[pin] = 1 if level else 0
            self._cmd(f'L {pin} {self.in_lvl[pin]}')
        self.wait(self.window)                      # timed window: measure and compute
        self.in_val[pin] = self._value(IN_BASE + pin)

    def set_import(self, slot, value):
        raise RtlError('imports need the value link; not available in the RTL engine')

    def run_pass(self):
        self.wait(self.window)

    def _read(self, addr):
        return int.from_bytes(self.spi(bytes([R.CMD_READ]) + addr.to_bytes(3, 'big') + bytes(5))[5:9], 'big')

    def _value(self, src):
        return (self._read(R.A_VHI + src) & 0xFFFF) << 32 | self._read(R.A_VLO + src)

    def outputs(self):
        """Read each output's source over SPI, then count its edges over a 1 ms window."""
        res = []
        oe = self._cmd('O').split()[1][::-1]
        for o in range(self.p.n_out):
            w = self._read(R.A_OUTCFG + o)            # shadow bank; fmtool keeps both banks equal
            s = w & R.OUT_SRC_MASK
            clocks = int(self.p.f_core * 0.001)
            cnt = int(self._cmd(f'C {o} {clocks}').split()[1])
            d = {'pin': o, 'src': s, 'enabled': oe[o] == '1', 'follow_sync': bool(w & R.OUT_FOLLOW_SYNC),
                 'hz': cnt * self.p.f_core / clocks, 'measured_edges': cnt, 'window_s': clocks / self.p.f_core}
            if s in (0, 1):
                d['mode'] = 'const'
            elif IN_BASE <= s < self.p.imp_base:
                d['mode'] = 'raw'
                d['input'] = s - IN_BASE
            else:
                d['mode'] = 'nco'
                d['step'] = self._value(s) if s >= self.p.imp_base or C_BASE <= s < C_BASE + 8 else 0
            res.append(d)
        return res

    def close(self):
        try:
            self._cmd('Q')
        except (RtlError, OSError, BrokenPipeError):
            pass
        self.proc.wait(timeout=10)
        shutil.rmtree(self.tmp, ignore_errors=True)


def random_netlist(profile='a7', seed=1, n_fa=None):
    """A random loop-free netlist that exercises sums, clamps, SUB, C constants, input levels and many levels.
    Input frequencies are whole-clock periods, so the RTL measures them exactly. Returns (netlist, stimulus)."""
    import random
    from .netlist import Netlist, FA
    p = get_profile(profile)
    r = random.Random(seed)
    n_fa = n_fa or min(p.m, r.randrange(4, p.m + 1))
    nl = Netlist(name=f'random {seed}', profile=p.name)
    n_in = min(p.n_in, 6)
    for i in range(n_in):
        nl.inputs[f'i{i}'] = i
    for c in range(1, 5):
        nl.constants[f'C{c}'] = ('hz', r.choice([1000.0, 50000.0, 250000.0, 1.0e6, 1.9e6, p.k_hz]))
    names = []
    for j in range(n_fa):
        pool = list(nl.inputs) + [f'C{c}' for c in range(1, 5)] + ['lo', 'hi'] + names
        k = r.choice([0, 1, 1, 2, 3, 5, 8, 20, 63]) if r.random() < 0.9 else 0
        ins = [r.choice(pool) for _ in range(k)]
        sub = r.choice(['lo', 'lo', 'hi', 'i1', 'i2'] + (names[-3:] if names else []))   # i1, i2: levels only
        nm = f'f{j}'
        nl.fas.append(FA(nm, ins, sub))
        names.append(nm)
    for o in range(p.n_out):
        nl.outputs[o] = (r.choice(names[-6:] + ['i0', 'C1', 'hi']), False, True)
    periods = [r.choice([400, 500, 640, 800, 1000, 1250, 2000, 4000]) for _ in range(n_in)]
    stim = [(i, p.f_core / periods[i], None) for i in range(n_in)]
    stim[1] = (1, None, r.randrange(2))            # i1, i2 steer ADD/SUB: levels only (a toggling input
    stim[2] = (2, None, r.randrange(2))            # used as a level flips the mode at its own rate)
    return nl, stim
