import random

import pytest

from frequency_adder import ChipConfig, EdgeSignal, FrequencyAdder, SquareWave
from frequency_adder.chip import (PROCESS_65NM, PROCESS_180NM, channel_registers,
                                  nco_advance, sample, scanner_divider)

SETTLE = 1.5e-3  # past the first measurement on every channel


def chip_with(freqs, **cfg):
    chip = FrequencyAdder(ChipConfig(**cfg))
    for i, f in enumerate(freqs):
        chip.connect(i, SquareWave(f, phase=(0.13 + 0.29 * i) % 1))
    return chip


# -- block level ----------------------------------------------------------

def test_nco_closed_form_matches_clock_by_clock():
    rng = random.Random(1)
    bits, mod = 16, 1 << 16
    for _ in range(200):
        acc = rng.randrange(mod)
        step = rng.randrange(1, mod // 4)
        n = rng.randrange(1, 400)
        fast: list = []
        acc_fast = nco_advance(acc, step, 10, 10 + n, bits, fast)
        slow, a, msb = [], acc, int(acc >= mod // 2)
        for k in range(10, 10 + n):
            a = (a + step) % mod
            m = int(a >= mod // 2)
            if m != msb:
                slow.append((k, m))
                msb = m
        assert fast == slow and acc_fast == a


def test_synchroniser_latency_and_collapse():
    cfg = ChipConfig(f_clk=100e6)
    rng = random.Random(0)
    sig = EdgeSignal([12e-9, 13e-9, 55e-9])  # two edges inside one clock period
    # 12 ns and 13 ns both land on clock 2 and cancel; 55 ns -> clock 6 (+2)
    assert sample(sig, cfg, rng, 2) == [(8, 1)]


def test_channel_registers_gate_and_stale_restart():
    cfg = ChipConfig(f_clk=1000, gate_time=0.01, timeout=0.05)  # gate 10, stale after 60 clocks
    ready, hist = channel_registers([0, 4, 8, 12, 16, 20, 200, 204, 212], cfg)
    assert ready == [(12, 3, 12), (212, 2, 12)]   # 20 -> 200 is stale: restart at 200
    assert (200, 200) in hist


def test_scanner_round_robin_order_and_divider_wait():
    cfg = ChipConfig(f_clk=1e6, n_channels=4, divider_cycles=5, gate_time=1e-4,
                     timeout=1e-3, timeout_sweep=1.0)
    # channels 2 and 0 ready at clock 10; scanner starts at 0
    out, sc, div = scanner_divider([(10, 2, 1, 100), (10, 0, 1, 50)], {}, cfg, 1000)
    assert [(k, ch) for k, ch, _, _ in out] == [(16, 0), (23, 2)]
    # ch0 at clock 10 (divider 10..15, step at 16); ch1 visited at 16; ch2 at 17 -> 23
    assert out[0][2] == (1 << 32) // 50 and div == 10 and sc == 3  # visits ch0, ch1, ch2


def test_scanner_sweep_zeroes_stopped_channel():
    cfg = ChipConfig(f_clk=1e6, n_channels=4, divider_cycles=5, gate_time=1e-4,
                     timeout=1e-3, timeout_sweep=5e-4)
    starts = {1: [(0, 0), (200, 200)]}
    out, _, _ = scanner_divider([(200, 1, 2, 200)], starts, cfg, 3000)
    zero = [(k, ch) for k, ch, st, _ in out if st == 0]
    # stale after start 200 + 100 + 1000 = 1300; next sweep starting at 1500 visits ch1
    assert zero and zero[0][1] == 1 and 1300 < zero[0][0] <= 1500 + 4 + 1


# -- chip level -----------------------------------------------------------

def test_addition():
    r = chip_with([300e3, 500e3, 200e3]).run(4e-3)
    assert r.frequency(SETTLE) == pytest.approx(1.0e6, rel=1e-4)


def test_subtraction():
    chip = chip_with([300e3, 500e3, 200e3]).set_mode(True)
    r = chip.run(4e-3)
    assert r.frequency(SETTLE) == pytest.approx(chip.config.full_scale_hz - 1.0e6, rel=1e-4)


def test_add_clamps_at_full_scale():
    chip = chip_with([1.5e6, 1.5e6])
    r = chip.run(3e-3)
    assert r.frequency(SETTLE) == pytest.approx(chip.config.full_scale_hz, rel=1e-6)


def test_sub_clamps_at_zero():
    r = chip_with([1.5e6, 1.5e6]).set_mode(True).run(3e-3)
    assert r.frequency(SETTLE) == 0.0


def test_no_inputs_no_output():
    assert len(FrequencyAdder().run(1e-3).sq_out) == 0


def test_all_inputs_at_max_sub_gives_zero_add_gives_full():
    cfg = ChipConfig(n_channels=3, full_scale_div=100)
    fmax = cfg.f_clk / cfg.full_scale_div / 3  # three channels share full scale
    add = chip_with([fmax] * 3, n_channels=3).run(3e-3)
    assert add.frequency(SETTLE) == pytest.approx(cfg.full_scale_hz, rel=1e-4)
    sub = chip_with([fmax] * 3, n_channels=3).set_mode(True).run(3e-3)
    assert sub.frequency(SETTLE) < 1e3  # essentially 0


def test_timeout_drops_stopped_channel():
    chip = FrequencyAdder()
    chip.connect(0, SquareWave(400e3))
    chip.connect(1, SquareWave([(0, 300e3), (2e-3, 300e3), (2e-3, 0.0)]))
    r = chip.run(8e-3)
    assert r.frequency(1.0e-3, 1.9e-3) == pytest.approx(700e3, rel=1e-4)
    # Stale = gate + timeout after the start of the last unfinished measurement,
    # which began up to one gate before the input stopped; the next sweep
    # (<= 0.25 ms later) zeroes the channel.
    drop = [t for t, v in r.probes["A1_hz"] if v == 0.0][0]
    assert 2e-3 + 2.0e-3 < drop <= 2e-3 + 2.5e-3 + 0.25e-3 + 1e-6
    assert r.frequency(5.0e-3) == pytest.approx(400e3, rel=1e-4)


def test_mode_square_wave_averages_to_half_full_scale():
    chip = chip_with([200e3, 200e3, 100e3])
    chip.connect_mode(SquareWave(2e6))
    r = chip.run(4e-3)
    assert r.frequency(SETTLE) == pytest.approx(chip.config.full_scale_hz / 2, rel=1e-3)


def test_mode_slow_square_wave_shows_both_frequencies():
    chip = chip_with([200e3, 200e3, 100e3])
    chip.connect_mode(SquareWave(5e3))
    r = chip.run(4e-3)
    f = [hz for t, hz in r.sq_out.period_frequencies() if t > SETTLE]
    assert min(f) == pytest.approx(0.5e6, rel=2e-2)
    assert max(f) == pytest.approx(1.5e6, rel=2e-2)


def test_sync_aligns_two_chips():
    sync = EdgeSignal([2.0e-3, 2.0e-3 + 50e-9])  # one short pulse
    a = chip_with([310e3, 420e3])
    b = FrequencyAdder()
    b.connect(0, SquareWave(310e3, phase=0.61)).connect(1, SquareWave(420e3, phase=0.05))
    ra = a.connect_sync(sync).run(3e-3)
    rb = b.connect_sync(sync).run(3e-3)
    ea = [t for t in ra.sq_out.rising_edges() if t > 2.0e-3][:5]
    eb = [t for t in rb.sq_out.rising_edges() if t > 2.0e-3][:5]
    for x, y in zip(ea, eb):
        assert abs(x - y) <= 2 / a.config.f_clk


def test_cascade_two_chips():
    first = chip_with([400e3, 300e3])
    out1 = first.run(6e-3).sq_out
    second = FrequencyAdder()
    second.connect(0, out1).connect(1, SquareWave(500e3))
    r = second.run(6e-3)
    assert r.frequency(4e-3) == pytest.approx(1.2e6, rel=1e-3)


def test_metastability_model_keeps_average():
    r = chip_with([300e3, 500e3], metastability=True, seed=7).run(4e-3)
    assert r.frequency(SETTLE) == pytest.approx(800e3, rel=1e-3)


def test_nco_is_gated_when_step_is_zero():
    r = FrequencyAdder().run(1e-3)
    assert r.activity["nco_clocks"] == 0 and r.activity["scanner_clocks"] < 2000


def test_activity_counts_edges_and_divisions():
    r = chip_with([300e3, 500e3]).run(3e-3)
    a = r.activity
    assert a["channel_updates"] == pytest.approx(0.8e6 * 3e-3, abs=4)
    assert a["divider_clocks"] == 40 * a["sum_updates"] or a["sum_updates"] > a["divider_clocks"] // 40


def test_power_estimate_in_expected_range():
    r = chip_with([2e6 / 63] * 63).run(3e-3)
    p180, p65 = r.power(PROCESS_180NM), r.power(PROCESS_65NM)
    assert 3e-3 < p180["total"] < 15e-3
    assert p65["total"] < p180["total"]
    idle = FrequencyAdder().run(3e-3).power(PROCESS_180NM)
    assert idle["NCO"] == 0 and idle["total"] < p180["total"]


def test_vcd_export(tmp_path):
    r = chip_with([300e3, 500e3]).run(1e-3)
    p = tmp_path / "out.vcd"
    r.to_vcd(str(p))
    text = p.read_text()
    assert "$var wire 1" in text and "SQ_OUT" in text and "$var real 64" in text
