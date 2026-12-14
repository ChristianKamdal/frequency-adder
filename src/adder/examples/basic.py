"""Three inputs, ADD then SUB. Prints the result and, if matplotlib is
installed, plots the output frequency over time. Also writes a VCD file.

Run from the repository root:  python src/adder/examples/basic.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from frequency_adder import ChipConfig, FrequencyAdder, SquareWave  # noqa: E402

T_END = 5e-3

chip = FrequencyAdder(ChipConfig(f_clk=200e6, gate_time=0.5e-3))
chip.connect(0, SquareWave(350e3))
chip.connect(1, SquareWave(600e3, phase=0.4))
chip.connect(2, SquareWave(400e3, duty=0.3, phase=0.8))

for subtract in (False, True):
    chip.set_mode(subtract)
    result = chip.run(T_END)
    label = "SUB" if subtract else "ADD"
    print(f"{label}: SQ_OUT = {result.frequency(t0=2e-3) / 1e6:.6f} MHz "
          f"(full scale {chip.config.full_scale_hz / 1e6:.6f} MHz)")

result.to_vcd("basic.vcd")
print("Wrote basic.vcd (open with GTKWave)")

try:
    import matplotlib.pyplot as plt
except ImportError:
    sys.exit(0)

t, f = zip(*result.sq_out.period_frequencies())
st, sv = zip(*result.probes["out_set_hz"])
plt.plot([x * 1e3 for x in t], [y / 1e6 for y in f], ".", ms=2, label="per-period f out")
plt.step([x * 1e3 for x in st], [y / 1e6 for y in sv], where="post", label="NCO set point")
plt.xlabel("Time (ms)")
plt.ylabel("Frequency (MHz)")
plt.legend()
plt.show()
