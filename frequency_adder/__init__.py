"""Simulation model of the frequency adder chip.

Main classes:

* :class:`SquareWave` - reusable square-wave stimulus (constant, swept,
  stepped or arbitrary frequency, duty cycle, phase, jitter).
* :class:`EdgeSignal` - a 1-bit signal stored as edge times; chip inputs accept
  it and the chip output is one, so chips can be cascaded.
* :class:`FrequencyAdder` - the chip itself (low-power, clock-gated architecture),
  configured by :class:`ChipConfig`.
* :class:`PowerModel` - energy assumptions for ``SimResult.power()``.
"""

from .chip import PROCESS_65NM, PROCESS_180NM, ChipConfig, FrequencyAdder, PowerModel, SimResult
from .signals import EdgeSignal, SquareWave

__all__ = ["ChipConfig", "FrequencyAdder", "SimResult", "EdgeSignal", "SquareWave",
           "PowerModel", "PROCESS_180NM", "PROCESS_65NM"]
__version__ = "0.2.0"
