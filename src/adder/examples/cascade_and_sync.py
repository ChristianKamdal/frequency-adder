"""Two chips on one clock: cascading and SYNC.

Chip 1 adds two inputs; its SQ_OUT feeds chip 2, which adds a third.
A shared SYNC pulse then puts two independent chips in phase.
Run:  python src/adder/examples/cascade_and_sync.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from frequency_adder import EdgeSignal, FrequencyAdder, SquareWave  # noqa: E402

T_END = 6e-3

# Cascade
chip1 = FrequencyAdder(name="chip1")
chip1.connect(0, SquareWave(400e3)).connect(1, SquareWave(300e3, phase=0.5))
out1 = chip1.run(T_END).sq_out

chip2 = FrequencyAdder(name="chip2")
chip2.connect(0, out1).connect(1, SquareWave(500e3))
print(f"Cascade: 0.4 + 0.3 + 0.5 MHz -> {chip2.run(T_END).frequency(4e-3) / 1e6:.5f} MHz")

# SYNC
sync = EdgeSignal([3e-3, 3e-3 + 50e-9])
a = FrequencyAdder(name="a")
a.connect(0, SquareWave(310e3)).connect(1, SquareWave(420e3, phase=0.2))
b = FrequencyAdder(name="b")
b.connect(0, SquareWave(310e3, phase=0.7)).connect(1, SquareWave(420e3, phase=0.9))
ra = a.connect_sync(sync).run(T_END)
rb = b.connect_sync(sync).run(T_END)
before = [round((x - y) * 1e9, 1) for x, y in zip(
    [t for t in ra.sq_out.rising_edges() if 2.5e-3 < t < 3e-3][:3],
    [t for t in rb.sq_out.rising_edges() if 2.5e-3 < t < 3e-3][:3])]
after = [round((x - y) * 1e9, 1) for x, y in zip(
    [t for t in ra.sq_out.rising_edges() if t > 3e-3][:3],
    [t for t in rb.sq_out.rising_edges() if t > 3e-3][:3])]
print(f"Edge offset a-b before SYNC (ns): {before}")
print(f"Edge offset a-b after SYNC (ns):  {after}")
