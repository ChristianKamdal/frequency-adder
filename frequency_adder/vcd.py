"""Minimal VCD writer so simulations can be inspected in GTKWave or similar."""

from __future__ import annotations

import string

from .signals import EdgeSignal

_TIMESCALE_PS = 1  # 1 ps resolution


def _ids():
    chars = string.ascii_letters + string.digits
    n = 0
    while True:
        k, s = n, ""
        while True:
            s = chars[k % len(chars)] + s
            k //= len(chars)
            if k == 0:
                break
        yield "!" + s
        n += 1


def write_vcd(path: str, signals: dict[str, EdgeSignal],
              probes: dict[str, list[tuple[float, float]]], t_end: float) -> None:
    """Write 1-bit signals as wires and probes as real-valued variables."""
    gen = _ids()
    wire_ids = {name: next(gen) for name in signals}
    real_ids = {name: next(gen) for name in probes}
    changes: list[tuple[int, str]] = []
    to_ps = lambda t: max(0, round(t * 1e12 / _TIMESCALE_PS))

    for name, sig in signals.items():
        vid = wire_ids[name]
        for t, lv in sig.transitions():
            if t <= t_end:
                changes.append((to_ps(t), f"{lv}{vid}"))
    for name, pts in probes.items():
        vid = real_ids[name]
        for t, v in pts:
            if 0 < t <= t_end:
                changes.append((to_ps(t), f"r{v:.6g} {vid}"))
    changes.sort(key=lambda c: c[0])

    with open(path, "w", encoding="ascii") as f:
        f.write("$timescale 1ps $end\n$scope module frequency_adder $end\n")
        for name, vid in wire_ids.items():
            f.write(f"$var wire 1 {vid} {name.replace(' ', '_')} $end\n")
        for name, vid in real_ids.items():
            f.write(f"$var real 64 {vid} {name.replace(' ', '_')} $end\n")
        f.write("$upscope $end\n$enddefinitions $end\n#0\n$dumpvars\n")
        for name, sig in signals.items():
            f.write(f"{sig.initial}{wire_ids[name]}\n")
        for name, pts in probes.items():
            v0 = pts[0][1] if pts and pts[0][0] <= 0 else 0.0
            f.write(f"r{v0:.6g} {real_ids[name]}\n")
        f.write("$end\n")
        cur = 0
        for ts, line in changes:
            if ts != cur:
                f.write(f"#{ts}\n")
                cur = ts
            f.write(line + "\n")
        f.write(f"#{to_ps(t_end)}\n")
