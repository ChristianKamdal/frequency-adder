# Frequency adder – simulation model

Bit-accurate, event-driven Python model of the low-power frequency adder chip:

```
A0..A62 -> sync + edge (2 FF)            [every clock]
        -> channel registers (start, n)  [clocked only on that channel's edges]
timestamp counter, 27 bit                [every clock]
scanner (round robin) -> shared divider  [clock-gated: wakes on ready data or a timeout sweep]
        -> sum S -> ADD/SUB + clamp 0..K [clock-gated: only on new results]
        -> NCO (32 bit) -> SQ_OUT        [every clock, stopped while the step is 0]
A63 = ADD/SUB (sync 2 FF)                SYNC -> NCO phase reset
```

* ADD: `f_out = min(Σf, K)`; SUB: `f_out = max(0, K − Σf)`, with full scale `K = f_clk / 100`.
* Registers are integers, so results match the hardware bit for bit.
* Time only advances at events, and NCO edges are computed in closed form, so
  milliseconds of chip time at 200 MHz take a fraction of a second.
* The run counts how often each block is active; `result.power()` turns that
  into a per-block power estimate.

No dependencies beyond Python 3.10+. `pytest` for the tests, `matplotlib` optional for plots.

Design decisions, estimates and open items: [docs/adder/design-notes.md](docs/adder/design-notes.md).
Suggested package pinout: [docs/adder/lqfp80-pinout.md](docs/adder/lqfp80-pinout.md) (drawing in [docs/adder/lqfp80-pinout.html](docs/adder/lqfp80-pinout.html)).

## Quick start

```python
from frequency_adder import FrequencyAdder, SquareWave

chip = FrequencyAdder()                      # default: 200 MHz, 63 channels, K = 2 MHz
chip.connect(0, SquareWave(300e3))
chip.connect(1, SquareWave(500e3, phase=0.4))
result = chip.run(5e-3)
print(result.frequency(t0=2e-3))             # ≈ 800 kHz

chip.set_mode(subtract=True)
print(chip.run(5e-3).frequency(t0=2e-3))     # ≈ 2 MHz − 800 kHz
```

## Square-wave sources

`SquareWave(frequency, duty=0.5, phase=0.0, jitter_rms=0.0, seed=None)`

| `frequency` | Meaning |
|---|---|
| `1e6` | constant 1 MHz |
| `[(0, 1e6), (1e-3, 2e6)]` | linear sweep 1 → 2 MHz over 1 ms, then held |
| `[(0, 1e6), (1e-3, 1e6), (1e-3, 0)]` | 1 MHz, stops at 1 ms |
| `lambda t: ...` | any function of time (integrated numerically) |

Any `EdgeSignal` can be used as a source too, including another chip's
`result.sq_out` (cascading) or edges you recorded yourself
(`EdgeSignal(times, initial=0)`).

## Chip

```python
from frequency_adder import ChipConfig, FrequencyAdder

cfg = ChipConfig(
    f_clk=200e6, n_channels=63, full_scale_div=100,
    gate_time=0.5e-3, timeout=2e-3, timeout_sweep=0.25e-3,
    nco_bits=32, timestamp_bits=27, sync_stages=2, divider_cycles=40,
    metastability=False, seed=None,
)
chip = FrequencyAdder(cfg)
chip.connect(ch, source)        # A0..A(n_channels-1)
chip.connect_mode(source)       # A63: low = ADD, high = SUB (a square wave gives FSK)
chip.set_mode(subtract=True)    # or hold A63 fixed
chip.connect_sync(source)       # rising edge resets the NCO phase
result = chip.run(t_end)
```

`SimResult`:

* `sq_out` – the output as an `EdgeSignal` (`frequency()`, `period_frequencies()`, `duty_cycles()`, `rising_edges()`).
* `probes` – internal values over time: `S_hz`, `out_set_hz`, `mode`, `A<n>_hz`.
* `activity` – clocks each block was enabled, edges, divisions, pad transitions.
* `power(model)` – average power per block in watts (see below).
* `to_vcd(path)` – all inputs, `SQ_OUT` and probes for GTKWave.

## Power estimate

```python
from frequency_adder import PROCESS_180NM, PROCESS_65NM
p = result.power(PROCESS_180NM)     # dict: block -> W, plus "total"
```

`PowerModel` holds the assumptions: core voltage, switched capacitance per
flip-flop per active clock (incl. clock tree), leakage, 1.8 V I/O, pad and load
capacitances. They are rough, for comparing options, not process data. With the
defaults at 200 MHz: about 4.5 mW idle and 5–6 mW loaded (180 nm), about 2–2.6 mW
(65 nm). The always-on synchronisers, timestamp counter and the CLK pad dominate;
the gated blocks add well under 0.1 mW. `src/adder/examples/power.py` prints the table and
shows the effect of a 20 MHz clock.

Several chips with the same `f_clk` and `clock_offset` share one clock, so
`SYNC` and cascading behave as they would on a board.

## Model notes

* Input edges are captured by the first clock edge at or after them, then delayed
  by `sync_stages` clocks. Changes within one clock period collapse, as in hardware.
* `metastability=True` randomly delays edges that fall close to a clock edge by
  one clock, to test robustness.
* Each channel stores the timestamp of its measurement start and counts edges.
  On an edge with `now − start ≥ gate` the measurement `(n, c = now − start)` is
  ready and a new one starts. The timestamp subtraction wraps, like the hardware.
* The scanner visits one channel per clock, round robin, and waits while the
  shared divider works (`divider_cycles`). A newer measurement replaces one that
  is still waiting.
* A channel whose measurement started more than `gate + timeout` ago reads 0 Hz.
  The scanner checks on every visit and sweeps all channels every
  `timeout_sweep`, so a stopped input is zeroed within one sweep. The lowest
  measurable input is about `1 / (gate + timeout)` (400 Hz with the defaults).
* The NCO's clock is gated off while its step is 0.

## Layout

```
src/adder/frequency_adder/   signals.py (EdgeSignal, SquareWave), chip.py (FrequencyAdder), vcd.py
src/adder/examples/          basic.py, modulation.py, cascade_and_sync.py, power.py
docs/adder/                  design-notes.md (decision log), lqfp80-pinout.html (package drawing + pin table), lqfp80-pinout.md
tests/                       pytest suite (python -m pytest)

The frequency matrix chip (a separate design) is in docs/matrix/, src/matrix/, src/tools/ and fpga/:
see docs/README.md.
```
