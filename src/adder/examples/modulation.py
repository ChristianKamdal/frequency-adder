"""A63 (ADD/SUB) driven by a square wave: frequency-shift keying.

Slow A63 gives two clear output frequencies, S and K - S. Fast A63 (2 MHz)
locks the output to K/2. Run:  python src/adder/examples/modulation.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from frequency_adder import FrequencyAdder, SquareWave  # noqa: E402

for f_mode in (5e3, 100e3, 2e6):
    chip = FrequencyAdder()
    chip.connect(0, SquareWave(200e3))
    chip.connect(1, SquareWave(200e3, phase=0.3))
    chip.connect(2, SquareWave(100e3, phase=0.6))
    chip.connect_mode(SquareWave(f_mode))
    r = chip.run(4e-3)
    per = [f for t, f in r.sq_out.period_frequencies() if t > 1.5e-3]
    duty = [d for t, d in r.sq_out.duty_cycles() if t > 1.5e-3]
    print(f"A63 = {f_mode / 1e3:7.1f} kHz: average {r.frequency(1.5e-3) / 1e6:.4f} MHz, "
          f"per-period {min(per) / 1e6:.3f}-{max(per) / 1e6:.3f} MHz, "
          f"duty {min(duty) * 100:.1f}-{max(duty) * 100:.1f} %")
