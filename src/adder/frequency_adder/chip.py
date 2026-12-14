"""Bit-accurate, event-driven model of the low-power frequency adder chip.

Signal chain (one function per block below, matching the RTL plan):

    A0..A(N-1) -> synchroniser + edge detect          [every clock]
               -> channel registers (start, n)        [clocked only on edges]
    timestamp counter                                 [every clock]
    scanner (round robin) -> shared divider           [clock-gated, wakes on work]
               -> sum S -> ADD/SUB with clamp 0..K    [clock-gated, on new results]
               -> NCO -> SQ_OUT                       [every clock, stops at step 0]
    MODE (A63) -> synchroniser;  SYNC -> NCO phase reset

Measurement: each channel stores the timestamp of the edge that started its
measurement (start) and counts edges (n). On an edge, the channel compares
now - start with the gate time; once it is at least the gate, the measurement
(n, c = now - start) is marked ready and a new one starts. The scanner visits
channels one per clock and hands ready ones to the divider, which computes the
NCO step n * 2**bits // c. A channel with no completed measurement for
gate + timeout reads 0 Hz: the scanner checks this on every visit and sweeps all
channels every ``timeout_sweep``, so a stopped input is noticed even when
nothing else wakes the scanner.

Registers are integers, so results match the hardware bit for bit. The run
also counts how often each block is active, which drives :meth:`SimResult.power`.
"""

from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass, field
from typing import Optional

from .signals import EdgeSignal, Source


@dataclass
class ChipConfig:
    """Design parameters; defaults follow the agreed specification."""

    f_clk: float = 200e6            # shared external clock, Hz
    n_channels: int = 63            # A0..A62; A63 is the ADD/SUB pin
    full_scale_div: int = 100       # full scale K = f_clk / full_scale_div
    gate_time: float = 0.5e-3       # minimum measurement time per channel, s
    timeout: float = 2e-3           # no completed measurement for gate + timeout -> 0 Hz
    timeout_sweep: float = 0.25e-3  # scanner checks every channel at least this often, s
    nco_bits: int = 32              # phase accumulator width
    timestamp_bits: int = 27        # shared timestamp counter width
    sync_stages: int = 2            # synchroniser flip-flops on A inputs and MODE
    divider_cycles: int = 40        # clocks per division in the shared divider
    clock_offset: float = 0.0       # time of clock edge 0, s (same for chips on one clock)
    metastability: bool = False     # randomly delay edges close to a clock edge by 1 clock
    metastability_window: float = 0.1  # fraction of a clock period counted as "close"
    seed: Optional[int] = None      # seed for the metastability model

    def __post_init__(self) -> None:
        if self.full_scale_div < 4:
            raise ValueError("full_scale_div must be >= 4 (K must stay below half the NCO range)")
        if self.n_channels < 1:
            raise ValueError("n_channels must be >= 1")
        if self.gate_clocks + self.timeout_clocks >= (1 << self.timestamp_bits):
            raise ValueError("timestamp_bits too small for gate_time + timeout at this f_clk")

    @property
    def k_step(self) -> int:
        """Full scale as an NCO step: K = 2**bits / full_scale_div."""
        return (1 << self.nco_bits) // self.full_scale_div

    @property
    def full_scale_hz(self) -> float:
        """Exact output frequency of the full-scale step K."""
        return self.k_step * self.f_clk / (1 << self.nco_bits)

    @property
    def gate_clocks(self) -> int:
        return max(1, round(self.gate_time * self.f_clk))

    @property
    def timeout_clocks(self) -> int:
        return max(1, round(self.timeout * self.f_clk))

    @property
    def stale_clocks(self) -> int:
        """A measurement older than this (since its start) means 0 Hz."""
        return self.gate_clocks + self.timeout_clocks

    @property
    def sweep_clocks(self) -> int:
        return max(self.n_channels, round(self.timeout_sweep * self.f_clk))

    def step_to_hz(self, step: int) -> float:
        return step * self.f_clk / (1 << self.nco_bits)

    def clock_time(self, k: int) -> float:
        return self.clock_offset + k / self.f_clk


# ---------------------------------------------------------------------------
# Power model
# ---------------------------------------------------------------------------

@dataclass
class PowerModel:
    """Energy assumptions for :meth:`SimResult.power`. Rough, not process data.

    ``c_ff`` is the effective switched capacitance per flip-flop per active
    clock, including its share of the clock tree and the logic it drives.
    Pads: the clock pad charges ``c_clk_pad`` every cycle; input pads and the
    output spend 0.5*C*V^2 per transition.
    """

    name: str
    v_core: float
    c_ff: float
    leakage_w: float
    v_io: float = 1.8
    c_clk_pad: float = 2e-12
    c_in_pad: float = 1e-12
    c_out_load: float = 15e-12


PROCESS_180NM = PowerModel("180 nm, 1.8 V core", v_core=1.8, c_ff=22e-15, leakage_w=50e-6)
PROCESS_65NM = PowerModel("65 nm, 1.2 V core", v_core=1.2, c_ff=7e-15, leakage_w=300e-6)

# Flip-flops per block, used with the activity counts.
FF_SYNC_PER_PIN = 3          # 2 synchroniser stages + edge-detect register
FF_SCANNER = 8               # channel pointer + control
FF_SUM_UPDATE = 72           # sum register + output step register


@dataclass
class SimResult:
    """Output of :meth:`FrequencyAdder.run`."""

    config: ChipConfig
    t_end: float
    sq_out: EdgeSignal
    inputs: dict[str, EdgeSignal]
    probes: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    activity: dict[str, int] = field(default_factory=dict)

    def frequency(self, t0: float = 0.0, t1: Optional[float] = None) -> float:
        """Average SQ_OUT frequency in Hz over [t0, t1]."""
        return self.sq_out.frequency(t0, t1)

    def probe_at(self, name: str, t: float) -> float:
        """Value of a probe at time t (probes are piecewise constant)."""
        val = 0.0
        for tt, v in self.probes.get(name, []):
            if tt > t:
                break
            val = v
        return val

    def power(self, model: PowerModel = PROCESS_180NM) -> dict[str, float]:
        """Average power in watts per block over the run, from the activity counts."""
        cfg, a = self.config, self.activity
        t = a["clocks"] / cfg.f_clk
        e_ff = model.c_ff * model.v_core ** 2
        ff = lambda count, clocks: count * clocks * e_ff / t
        n_pins = cfg.n_channels + 2          # A inputs, MODE, SYNC
        p = {
            "sync + timestamp": ff(n_pins * FF_SYNC_PER_PIN + cfg.timestamp_bits, a["clocks"]),
            "NCO": ff(cfg.nco_bits, a["nco_clocks"]),
            "channel registers": ff(cfg.timestamp_bits + 10, a["channel_updates"]),
            "scanner": ff(FF_SCANNER, a["scanner_clocks"]),
            "divider": ff(2 * cfg.nco_bits + cfg.timestamp_bits, a["divider_clocks"]),
            "sum + ADD/SUB": ff(FF_SUM_UPDATE, a["sum_updates"]),
            "leakage": model.leakage_w,
            "CLK pad": model.c_clk_pad * model.v_io ** 2 * cfg.f_clk,
            "input pads": 0.5 * model.c_in_pad * model.v_io ** 2 * a["input_transitions"] / t,
            "SQ_OUT pad": 0.5 * model.c_out_load * model.v_io ** 2 * a["output_transitions"] / t,
        }
        p["total"] = sum(p.values())
        return p

    def to_vcd(self, path: str) -> None:
        """Write inputs, SQ_OUT and probes to a VCD file (e.g. for GTKWave)."""
        from .vcd import write_vcd
        signals = dict(self.inputs)
        signals["SQ_OUT"] = self.sq_out
        write_vcd(path, signals, self.probes, self.t_end)


class FrequencyAdder:
    """The chip. Connect sources, then call :meth:`run`.

    Example::

        chip = FrequencyAdder()
        chip.connect(0, SquareWave(300e3))
        chip.connect(1, SquareWave(500e3))
        result = chip.run(5e-3)
        result.frequency(t0=2e-3)   # about 800 kHz
        result.power()["total"]     # watts, 180 nm assumptions
    """

    def __init__(self, config: Optional[ChipConfig] = None, name: str = "chip") -> None:
        self.config = config or ChipConfig()
        self.name = name
        self.inputs: dict[int, Source] = {}
        self.mode_source: Optional[Source] = None
        self.sync_source: Optional[Source] = None

    # -- wiring ------------------------------------------------------------
    def connect(self, channel: int, source: Source) -> "FrequencyAdder":
        """Drive input A<channel> (0 .. n_channels-1)."""
        if not 0 <= channel < self.config.n_channels:
            raise ValueError(f"channel must be 0..{self.config.n_channels - 1}")
        self.inputs[channel] = source
        return self

    def connect_mode(self, source: Source) -> "FrequencyAdder":
        """Drive the ADD/SUB pin (A63). Low = ADD, high = SUB."""
        self.mode_source = source
        return self

    def set_mode(self, subtract: bool) -> "FrequencyAdder":
        """Hold the ADD/SUB pin at a fixed level."""
        self.mode_source = EdgeSignal.constant(1 if subtract else 0)
        return self

    def connect_sync(self, source: Source) -> "FrequencyAdder":
        """Drive the SYNC pin. A rising edge resets the NCO phase."""
        self.sync_source = source
        return self

    # -- simulation -------------------------------------------------------
    def run(self, t_end: float) -> SimResult:
        cfg = self.config
        rng = random.Random(cfg.seed)
        end_clk = math.floor((t_end - cfg.clock_offset) * cfg.f_clk)
        rendered: dict[str, EdgeSignal] = {}
        activity = {"clocks": end_clk, "input_transitions": 0, "channel_updates": 0}

        # Events: (clock, order, kind, payload). order makes same-clock
        # events deterministic: steps and mode first, then SYNC.
        events: list[tuple[int, int, str, tuple]] = []

        # 1. Inputs -> synchroniser -> channel registers.
        ready: list[tuple[int, int, int, int]] = []   # (clock, ch, n, c)
        starts: dict[int, list[tuple[int, Optional[int]]]] = {}
        for ch, src in sorted(self.inputs.items()):
            sig = src.render(t_end)
            rendered[f"A{ch}"] = sig
            activity["input_transitions"] += sum(1 for t in sig.times if t < t_end)
            rises = [k for k, lv in sample(sig, cfg, rng, cfg.sync_stages) if lv == 1 and k < end_clk]
            activity["channel_updates"] += len(rises)
            meas, st = channel_registers(rises, cfg)
            ready += [(k, ch, n, c) for k, n, c in meas]
            starts[ch] = st

        # 2. Scanner + shared divider (exact round robin, with timeout sweeps).
        results, sc_clocks, div_clocks = scanner_divider(ready, starts, cfg, end_clk)
        activity.update(scanner_clocks=sc_clocks, divider_clocks=div_clocks,
                        sum_updates=len(results))
        for done, ch, step, hz in results:
            events.append((done, 0, "step", (ch, step, hz)))

        # 3. MODE pin through the same synchroniser.
        if self.mode_source is not None:
            msig = self.mode_source.render(t_end)
            rendered["MODE"] = msig
            activity["input_transitions"] += len(msig.times)
            events.append((0, 0, "mode", (msig.level(cfg.clock_offset),)))
            for k, lv in sample(msig, cfg, rng, cfg.sync_stages):
                events.append((k, 0, "mode", (lv,)))

        # 4. SYNC: synchronous input, one register stage.
        if self.sync_source is not None:
            ssig = self.sync_source.render(t_end)
            rendered["SYNC"] = ssig
            activity["input_transitions"] += len(ssig.times)
            for k, lv in sample(ssig, cfg, rng, 1):
                if lv == 1:
                    events.append((k, 1, "sync", ()))

        events.sort(key=lambda e: (e[0], e[1]))
        sq, probes, nco_clocks = _run_core(events, cfg, end_clk)
        activity["nco_clocks"] = nco_clocks
        activity["output_transitions"] = len(sq)
        sq_sig = EdgeSignal.from_transitions(
            ((cfg.clock_time(k), lv) for k, lv in sq), initial=0, name=f"{self.name}.SQ_OUT")
        sq_sig.t_end = t_end
        return SimResult(cfg, t_end, sq_sig, rendered, probes, activity)


# ---------------------------------------------------------------------------
# Blocks. Each is a plain function so it can be tested on its own.
# ---------------------------------------------------------------------------

def sample(sig: EdgeSignal, cfg: ChipConfig, rng: random.Random,
           stages: int) -> list[tuple[int, int]]:
    """Synchroniser: the clock at which each level change becomes visible.

    An edge at time t is captured by the first clock edge at or after t and
    appears ``stages`` clocks later. Changes that fall within one clock period
    collapse to the last level, as they would in hardware. With
    ``cfg.metastability`` an edge close to a clock edge is randomly captured
    one clock late.
    """
    out: list[tuple[int, int]] = []
    for t, lv in sig.transitions():
        x = (t - cfg.clock_offset) * cfg.f_clk
        k = math.ceil(x - 1e-9)
        if cfg.metastability and (k - x) < cfg.metastability_window and rng.random() < 0.5:
            k += 1
        out.append((k + stages, lv))
    out.sort(key=lambda p: p[0])
    collapsed: list[tuple[int, int]] = []
    level = sig.initial
    i = 0
    while i < len(out):
        k = out[i][0]
        while i < len(out) and out[i][0] == k:
            last = out[i][1]
            i += 1
        if last != level:
            collapsed.append((k, last))
            level = last
    return collapsed


def channel_registers(rises: list[int], cfg: ChipConfig
                      ) -> tuple[list[tuple[int, int, int]], list[tuple[int, Optional[int]]]]:
    """One channel's registers, clocked only on its own rising edges.

    On an edge at clock d (timestamp d):
      * no measurement running, or the running one is stale
        (d - start > gate + timeout): start a new one, start = d, n = 0;
      * otherwise n += 1, and if d - start >= gate the measurement
        (n, c = d - start) is ready and a new one starts at d.

    Returns the ready measurements as (clock, n, c), and the history of the
    start register as (clock, start) for the scanner's timeout check.
    """
    gate, stale, mask = cfg.gate_clocks, cfg.stale_clocks, (1 << cfg.timestamp_bits) - 1
    ready: list[tuple[int, int, int]] = []
    hist: list[tuple[int, Optional[int]]] = []
    start: Optional[int] = None
    n = 0
    for d in rises:
        c = (d - start) & mask if start is not None else 0   # timestamp subtract wraps
        if start is None or c > stale:
            start, n = d, 0
            hist.append((d, start))
            continue
        n += 1
        if c >= gate:
            ready.append((d, n, c))
            start, n = d, 0
            hist.append((d, start))
    return ready, hist


def scanner_divider(ready: list[tuple[int, int, int, int]],
                    starts: dict[int, list[tuple[int, Optional[int]]]],
                    cfg: ChipConfig, end_clk: int
                    ) -> tuple[list[tuple[int, int, int, float]], int, int]:
    """Round-robin scanner with one shared divider.

    The scanner is clock-gated. It wakes when a channel has a ready
    measurement or a timeout sweep is due, then visits one channel per clock:
      * ready measurement: the divider runs ``divider_cycles`` clocks and the
        scanner waits; the step n * 2**bits // c is registered one clock later;
      * otherwise, if the channel's current step is non-zero and its
        measurement started more than gate + timeout ago: step := 0.
    A sweep visits every channel once. A newer measurement replaces an older
    one that is still waiting. Returns (clock the step is registered, channel,
    step, measured Hz), scanner active clocks and divider active clocks.
    """
    nch, bits, stale = cfg.n_channels, cfg.nco_bits, cfg.stale_clocks
    ready = sorted(ready)
    pending: dict[int, tuple[int, int]] = {}
    step_now = [0] * nch
    out: list[tuple[int, int, int, float]] = []
    keys = {ch: [k for k, _ in h] for ch, h in starts.items()}
    k, pos, ri, sweep_left = 0, 0, 0, 0
    next_sweep = cfg.sweep_clocks
    sc_clocks = div_clocks = 0

    def start_at(ch: int, clk: int) -> Optional[int]:
        h = starts.get(ch)
        if not h:
            return None
        j = bisect.bisect_right(keys[ch], clk) - 1
        return h[j][1] if j >= 0 else None

    while k < end_clk:
        if not pending and sweep_left == 0:             # gated off: jump to next wake-up
            nxt = min(ready[ri][0] if ri < len(ready) else end_clk, next_sweep)
            k = max(k, nxt)
            if k >= end_clk:
                break
        while ri < len(ready) and ready[ri][0] <= k:
            _, ch, n, c = ready[ri]
            pending[ch] = (n, c)
            ri += 1
        while next_sweep <= k:
            sweep_left = nch
            next_sweep += cfg.sweep_clocks
        if not pending and sweep_left == 0:
            continue

        sc_clocks += 1
        if pos in pending:
            n, c = pending.pop(pos)
            step = (n << bits) // c
            done = k + cfg.divider_cycles
            if done + 1 < end_clk:
                out.append((done + 1, pos, step, n * cfg.f_clk / c))
            step_now[pos] = step
            div_clocks += cfg.divider_cycles
            k = done + 1
        else:
            s = start_at(pos, k)
            if step_now[pos] and (s is None or k - s > stale):
                out.append((k + 1, pos, 0, 0.0))
                step_now[pos] = 0
            k += 1
        if sweep_left:
            sweep_left -= 1
        pos = (pos + 1) % nch
    return out, sc_clocks, div_clocks


def addsub_clamp(s: int, subtract: int, k: int) -> int:
    """ADD: min(S, K). SUB: max(0, K - S)."""
    return max(0, k - s) if subtract else min(s, k)


def nco_advance(acc: int, step: int, k_from: int, k_to: int, bits: int,
                out: list[tuple[int, int]]) -> int:
    """Run the NCO over clocks k_from .. k_to - 1 with a constant step.

    ``acc`` is the accumulator value after clock k_from - 1. Each clock adds
    ``step`` modulo 2**bits; SQ_OUT is the top bit. Edges are appended to
    ``out`` as (clock, new level). Returns the accumulator after k_to - 1.
    Closed form: jumps straight to the next clock where the top bit changes.
    A step of 0 means the NCO's clock is gated off and nothing changes.
    """
    mod = 1 << bits
    half = mod >> 1
    if step <= 0 or k_to <= k_from:
        return acc
    k = k_from
    while True:
        msb = 1 if acc >= half else 0
        need = (half - acc) if msb == 0 else (mod - acc)
        j = -(-need // step)  # clocks until the top bit changes (>= 1)
        if k + j - 1 >= k_to:
            return (acc + (k_to - k) * step) % mod
        acc = (acc + j * step) % mod
        k += j
        out.append((k - 1, 1 - msb))


def _run_core(events, cfg: ChipConfig, end_clk: int):
    """Sum, ADD/SUB, clamp, SYNC and NCO, driven by the sorted event list."""
    bits, k_full = cfg.nco_bits, cfg.k_step
    steps: dict[int, int] = {}
    s_total = 0
    mode = 0
    u = addsub_clamp(0, mode, k_full)
    acc = 0
    k_cur = 0
    nco_clocks = 0
    sq: list[tuple[int, int]] = []
    hz = cfg.step_to_hz
    t = cfg.clock_time
    probes: dict[str, list[tuple[float, float]]] = {
        "S_hz": [(t(0), 0.0)], "out_set_hz": [(t(0), hz(u))], "mode": [(t(0), 0.0)]}

    i = 0
    while i < len(events) and events[i][0] < end_clk:
        k = max(events[i][0], k_cur)
        acc = nco_advance(acc, u, k_cur, k, bits, sq)
        if u:
            nco_clocks += k - k_cur
        k_cur = k
        do_sync = False
        while i < len(events) and events[i][0] <= k:
            _, _, kind, p = events[i]
            if kind == "step":
                ch, st, mhz = p
                s_total += st - steps.get(ch, 0)
                steps[ch] = st
                probes.setdefault(f"A{ch}_hz", []).append((t(k), mhz))
                probes["S_hz"].append((t(k), hz(s_total)))
            elif kind == "mode":
                mode = p[0]
                probes["mode"].append((t(k), float(mode)))
            elif kind == "sync":
                do_sync = True
            i += 1
        new_u = addsub_clamp(s_total, mode, k_full)
        if new_u != u:
            u = new_u
            probes["out_set_hz"].append((t(k), hz(u)))
        if do_sync:
            if acc >= (1 << (bits - 1)):
                sq.append((k, 0))
            acc = 0
            k_cur = k + 1
    nco_advance(acc, u, k_cur, end_clk, bits, sq)
    if u:
        nco_clocks += max(0, end_clk - k_cur)
    return sq, probes, nco_clocks
