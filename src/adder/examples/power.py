"""Power estimate per block, idle and loaded, for two process assumptions.

The estimate comes from activity counted during the simulation (how many
clocks each block is enabled) times rough energy figures in PowerModel.
Run:  python src/adder/examples/power.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from frequency_adder import (PROCESS_65NM, PROCESS_180NM, ChipConfig,  # noqa: E402
                             FrequencyAdder, SquareWave)


def table(title, result):
    p180, p65 = result.power(PROCESS_180NM), result.power(PROCESS_65NM)
    print(f"\n{title}  (SQ_OUT {result.frequency(2e-3) / 1e6:.4f} MHz)")
    print(f"  {'block':20s}{'180 nm':>10s}{'65 nm':>10s}")
    for k in p180:
        print(f"  {k:20s}{p180[k] * 1e3:9.3f}{p65[k] * 1e3:10.3f}  mW")


T = 4e-3
table("Idle, no inputs", FrequencyAdder().run(T))

chip = FrequencyAdder()
for i in range(63):
    chip.connect(i, SquareWave(2e6 / 63, phase=(0.37 * i) % 1))
table("63 inputs, sum at full scale", chip.run(T))

slow = FrequencyAdder(ChipConfig(f_clk=20e6))   # full scale 200 kHz
for i in range(63):
    slow.connect(i, SquareWave(200e3 / 63, phase=(0.37 * i) % 1))
table("Same at f_clk = 20 MHz", slow.run(10e-3))
