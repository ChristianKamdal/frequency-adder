"""Tests for the frequency matrix host software (fmtool / fmsim / fmtrain).

    pytest tests/test_frequency_matrix.py            # fast tests
    pytest tests/test_frequency_matrix.py -m rtl     # also the GHDL comparison (Linux/WSL with ghdl)
"""
import random
import shutil
import threading
from pathlib import Path

import pytest

from frequency_matrix import Device, compile_netlist, get_profile, Netlist, ChipModel, open_target
from frequency_matrix.chipmodel import measure_step
from frequency_matrix import regmap as R

np = pytest.importorskip('numpy')

EX = Path(__file__).resolve().parents[1] / 'src' / 'tools' / 'frequency_matrix' / 'examples'


def _loaded(target='local'):
    nl = Netlist.load(EX / 'sum_inverse.json')
    c = compile_netlist(nl)
    t = open_target(target, 'a7')
    d = Device(t, c.profile)
    assert d.load(c) == []
    return t, d, c


def test_profile_step_roundtrip():
    p = get_profile('a7')
    assert p.fa_base == p.imp_base + p.n_imp
    assert abs(p.step_to_hz(p.hz_to_step(1000.0)) - 1000.0) < 1e-6
    assert measure_step(p.f_core / 1000, int(0.0005 * p.f_core), p.f_core, 2 * p.f_core) == (1 << 48) // 1000


def test_spi_chip_id_frame():
    m = ChipModel('a7')
    miso = m.spi(bytes([R.CMD_READ, 0, 0, 0, 0, 0, 0, 0, 0]))
    assert int.from_bytes(miso[5:9], 'big') == 0x464D0001


def test_load_and_values_local():
    t, d, c = _loaded()
    t.stim(0, 2000.0, None)
    t.stim(1, 1500.0, None)
    t.stim(2, None, 0)
    v = d.values(c, ['s', 'inv', 'x3'])
    p = c.profile
    assert abs(v['s'][1] - 3500.0) < 0.1
    assert abs(v['inv'][1] - (p.k_hz - 3500.0)) < 0.1
    assert abs(v['x3'][1] - 6000.0) < 0.2
    t.stim(2, None, 1)                                  # x3 becomes SUB
    assert abs(d.values(c, ['x3'])['x3'][1] - (p.k_hz - 6000.0)) < 0.01


def test_compile_rejects_loops():
    nl = Netlist.from_dict({'name': 'loop', 'inputs': {'a': 0},
                            'fas': [{'name': 'x', 'in': ['a', 'y']}, {'name': 'y', 'in': ['x']}],
                            'outputs': {'0': 'y'}})
    with pytest.raises(Exception):
        compile_netlist(nl)


def test_sim_server_over_tcp():
    from frequency_matrix import simserver
    box = {}
    ev = threading.Event()

    def ready(addr):
        box['addr'] = addr
        ev.set()
    th = threading.Thread(target=simserver.serve, kwargs=dict(port=0, ready=ready, allow_shutdown=True), daemon=True)
    th.start()
    assert ev.wait(5)
    host, port = box['addr']
    t, d, c = _loaded(f'sim://{host}:{port}')
    t.stim(0, 20000.0, None)
    t.stim(1, 12500.0, None)
    assert abs(d.values(c, ['s'])['s'][1] - 32500.0) < 0.01
    assert d.chip_id() == 0x464D0001
    t._call(op='shutdown')
    t.close()
    th.join(5)


def test_c_core_matches_python_evaluator():
    from frequency_matrix.train import Task, Problem, Evolver, run_c, load_core
    if load_core() is None:
        pytest.skip('no C compiler')
    for name, n, a, mm in (('task_encoder3.json', 16, 4, 8), ('task_sum_diff.json', 12, 4, 2)):
        task = Task.load(EX / name)
        prob = Problem(task, task.cases)
        ev = Evolver(prob, n, a, random.Random(3), max_mult=mm)
        for _ in range(100):
            g = ev.random_genome()
            for _ in range(4):
                g = ev.mutate(g)
            assert np.array_equal(prob.run(g), run_c(prob, g, n, a))


@pytest.mark.parametrize('use_c', [True, False])
def test_train_sum_diff_and_verify(use_c):
    from frequency_matrix.train import Task, train, netlist_from_genome, verify, Problem
    task = Task.load(EX / 'task_sum_diff.json')
    g, s, prob = train(task, kgens=20 if use_c else 5, rng_seed=1, log=lambda *_: None, use_c=use_c)
    if use_c:
        assert s[0] == 1.0
    nl = netlist_from_genome(g, prob, 'sum_diff')
    compile_netlist(nl)                              # must fit the chip
    assert verify(nl, task, 'local', log=lambda *_: None)


@pytest.mark.rtl
@pytest.mark.skipif(shutil.which('ghdl') is None, reason='ghdl not installed')
def test_rtl_matches_model():
    from frequency_matrix import rtl
    nl, stim = rtl.random_netlist('a7', 1)
    ok, report = rtl.check(compile_netlist(nl), stim, log=lambda *_: None)
    assert ok, report
