"""Frequency matrix chip: die cost and power vs number of frequency adders (FAs).

Hand-estimate model for the value-routing architecture (see architecture.md).
Typical 65 nm values, not foundry data. No dependencies beyond Python 3.10+;
matplotlib is optional and only used for the plot.

    python cost_power_model.py            # print table, write cost_power.csv
    python cost_power_model.py --plot     # also write cost_power.png
"""
from __future__ import annotations

import csv
import math
import sys
from dataclasses import dataclass
from pathlib import Path

# --- Assumptions -----------------------------------------------------------
X_INPUTS = 64             # external input pins (one front end each)
CONSTANTS = 10            # constant low / high + 8 constant-frequency sources
ENTRIES_PER_FA = 64       # 63 frequency inputs + ADD/SUB
VALUE_BITS = 48           # value RAM word (NCO step units); 48 bits for low frequencies
F_MATRIX = 200e6          # sum engine / SRAM clock, Hz
T_UPDATE = 0.5e-3         # one full pass over all lists, s
SHADOW_BANK = True        # list RAM doubled for shadow configuration

SRAM_UM2_PER_BIT = 0.8    # 65 nm SRAM incl. periphery
LOGIC_MM2 = 0.3           # front ends, NCOs, SPI, control
ENGINE_MM2 = 0.02         # per sum engine
PAD_RING_MM = 0.5         # added to the core side length (both sides)
MIN_SIDE_MM = 2.0         # pad-limited minimum for LQFP128

WAFER_COST_USD = 3000.0   # 300 mm wafer, 65 nm
WAFER_USABLE_MM = 294.0   # diameter after edge exclusion
SCRIBE_MM = 0.1
DEFECTS_PER_CM2 = 0.1     # Poisson yield model

P_FIXED_W = 9e-3          # I/O, LVDS CLK receiver, front ends (continuous timeout scan), 48-bit NCOs
E_READ_PAIR_J = 9.6e-12   # list + value read at small M; grows with macro size
P_ENGINE_W = 1e-3         # per sum engine (logic + local clock tree)
P_LEAK_W_PER_KBIT = 0.5e-6  # low-power process, hot


@dataclass
class Point:
    m: int
    engines: int
    sram_mbit: float
    side_mm: float
    area_mm2: float
    yield_: float
    die_cost_usd: float
    power_mw: float


def model(m: int) -> Point:
    engines = math.ceil(ENTRIES_PER_FA * m / (T_UPDATE * F_MATRIX))
    addr_bits = math.ceil(math.log2(m + X_INPUTS + CONSTANTS))
    list_bits = m * ENTRIES_PER_FA * addr_bits * (2 if SHADOW_BANK else 1)
    value_bits = math.ceil(engines / 2) * (m + X_INPUTS + CONSTANTS) * VALUE_BITS  # one dual-port copy per 2 engines
    bits = list_bits + value_bits

    core = LOGIC_MM2 + bits * SRAM_UM2_PER_BIT * 1e-6 + engines * ENGINE_MM2
    side = max(MIN_SIDE_MM, math.sqrt(core) + PAD_RING_MM)
    area = side * side

    step = (side + SCRIBE_MM) ** 2
    dies = math.pi * (WAFER_USABLE_MM / 2) ** 2 / step - math.pi * WAFER_USABLE_MM / math.sqrt(2 * step)
    y = math.exp(-area / 100 * DEFECTS_PER_CM2)
    cost = WAFER_COST_USD / (dies * y)

    reads_per_s = ENTRIES_PER_FA * m / T_UPDATE
    e_read = E_READ_PAIR_J * (1 + m / 20000)
    power = P_FIXED_W + reads_per_s * e_read + engines * P_ENGINE_W + bits / 1e3 * P_LEAK_W_PER_KBIT

    return Point(m, engines, bits / 1e6, side, area, y, cost, power * 1e3)


def main() -> None:
    points = [model(m) for m in range(1000, 25001, 1000)]
    here = Path(__file__).parent
    with open(here / "cost_power.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["adders", "engines", "sram_mbit", "die_side_mm", "die_area_mm2", "yield", "die_cost_usd", "power_mw"])
        for p in points:
            w.writerow([p.m, p.engines, f"{p.sram_mbit:.1f}", f"{p.side_mm:.2f}", f"{p.area_mm2:.1f}",
                        f"{p.yield_:.3f}", f"{p.die_cost_usd:.2f}", f"{p.power_mw:.1f}"])

    print(f"{'adders':>7} {'eng':>4} {'SRAM Mbit':>9} {'die mm':>11} {'cost $':>7} {'power mW':>9}")
    for p in points:
        print(f"{p.m:7d} {p.engines:4d} {p.sram_mbit:9.1f} {p.side_mm:5.2f}x{p.side_mm:<5.2f} {p.die_cost_usd:7.2f} {p.power_mw:9.1f}")

    if "--plot" in sys.argv:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        ms = [p.m for p in points]
        fig, (a1, a2) = plt.subplots(2, 1, sharex=True, figsize=(8, 6))
        a1.plot(ms, [p.die_cost_usd for p in points], color="#257de0", lw=2)
        a1.set_ylabel("Die cost (US$ per good die)")
        a1.set_ylim(bottom=0)
        a1.grid(axis="y", color="#e7e7e7")
        a2.plot(ms, [p.power_mw for p in points], color="#f47230", lw=2, ls="--")
        a2.set_ylabel("Chip power (mW)")
        a2.set_xlabel("Number of frequency adders")
        a2.set_ylim(bottom=0)
        a2.grid(axis="y", color="#e7e7e7")
        fig.suptitle("Frequency matrix chip, 65 nm estimate (silicon only, 0.5 ms update)")
        fig.tight_layout()
        fig.savefig(here / "cost_power.png", dpi=120)
        print("wrote cost_power.png")


if __name__ == "__main__":
    main()
