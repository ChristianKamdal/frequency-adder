import math

import pytest

from frequency_adder import EdgeSignal, SquareWave


def test_constant_frequency_and_duty():
    sig = SquareWave(1e6, duty=0.25).render(100e-6)
    assert sig.frequency() == pytest.approx(1e6, rel=1e-9)
    for _, d in sig.duty_cycles():
        assert d == pytest.approx(0.25, abs=1e-9)


def test_phase_sets_initial_level_and_first_edge():
    sig = SquareWave(1e3, duty=0.5, phase=0.75).render(5e-3)
    assert sig.initial == 0
    assert sig.rising_edges()[0] == pytest.approx(0.25e-3)


def test_linear_sweep_edge_count_matches_integral():
    # 1 MHz -> 2 MHz over 1 ms: 1500 cycles (the last edge lands at 1 ms,
    # so render slightly past it; the render window is [0, t_end))
    sig = SquareWave([(0, 1e6), (1e-3, 2e6)]).render(1.0001e-3)
    assert len(sig.rising_edges()) == 1500
    src = SquareWave([(0, 1e6), (1e-3, 2e6)])
    for t, f in sig.period_frequencies()[::100]:
        # each period's frequency equals the profile half a period earlier
        assert f == pytest.approx(src.frequency_at(t - 0.5 / f), rel=1e-6)


def test_step_profile_holds_last_value():
    sig = SquareWave([(0, 1e3), (1e-3, 1e3), (1e-3, 4e3)]).render(3e-3)
    assert sig.frequency(1.5e-3) == pytest.approx(4e3, rel=1e-9)


def test_callable_frequency_matches_analytic():
    a = SquareWave(lambda t: 1e6 + 1e9 * t).render(0.9995e-3)
    b = SquareWave([(0, 1e6), (1e-3, 2e6)]).render(0.9995e-3)
    assert len(a.rising_edges()) == len(b.rising_edges())
    assert a.rising_edges()[-1] == pytest.approx(b.rising_edges()[-1], abs=1e-12)


def test_zero_frequency_is_constant():
    sig = SquareWave(0.0).render(1e-3)
    assert len(sig) == 0


def test_jitter_is_reproducible():
    a = SquareWave(1e6, jitter_rms=1e-9, seed=3).render(10e-6)
    b = SquareWave(1e6, jitter_rms=1e-9, seed=3).render(10e-6)
    assert a.times == b.times


def test_edge_signal_level_and_transitions():
    s = EdgeSignal.from_transitions([(1.0, 1), (2.0, 1), (3.0, 0)])
    assert s.times == [1.0, 3.0]
    assert [s.level(t) for t in (0.5, 1.0, 2.5, 3.5)] == [0, 1, 1, 0]


def test_invalid_arguments():
    with pytest.raises(ValueError):
        SquareWave(1e3, duty=1.0)
    with pytest.raises(ValueError):
        SquareWave([(0, -5.0)])
