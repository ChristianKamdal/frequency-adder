# Frequency matrix chip – what one chip can do

Investigation of 2026-12-09: capabilities of a single chip (20 000 FAs, 13 engines,
64 inputs, 16 outputs, C1–C8, 65 nm), all by writing configurations into chip RAM.
Hand estimates unless marked as checked. See [architecture.md](architecture.md) for
the design and [examples.md](examples.md) for worked configurations.

## Summary

| Area | What the chip does | Basis |
|---|---|---|
| Frequency arithmetic | sums, differences (SUB construction), constant multiples (repeated connections), clamp at 0 and 2 MHz; 0 Hz – 2 MHz | design, single-FA model |
| Routing | any input / FA / constant to any FA input, ADD/SUB or output, with fan-out; raw pass-through of inputs to the 16 outputs | design |
| Digital levels → frequency | n-bit value on pins → value in Hz (3n + 2 FAs); 8 bits plus inverse in 28 FAs, < 1 µs | checked, `example_3bit.py`, `example_8bit.py` |
| Comparison and logic | comparator from 4 gain stages (63× each); NOT = SUB; AND/NOR from clamps; band detector 15 FAs | checked, `example_band_mul.py` |
| Multiplication / division of two signals | shift-and-add: y's bits by successive approximation, each bit gates 2^i × x; ~140 FAs for 8-bit y; division by long division, similar cost | checked (multiplication), `example_band_mul.py` |
| Tones and pitch | pitch of one clean tone via a comparator in front; tone generation; DTMF-style detection with analogue band filters in front | `src/matrix/experiments/speech/zero_crossing_audio.py`, reasoning |
| Isolated spoken letters (external FFT block) | 16 bands × 4 time slices on 64 inputs; 26 whole-number templates; 432 FAs; 97.4 % on unseen synthetic accents | simulated, `src/matrix/experiments/speech/classify.py` |
| Keyword spotting in a stream | probably ~10–30 command words: an FA with the A − B construction is a ReLU unit, so a small 2-layer network (e.g. 64 → 256 → 12, ~4 000–6 000 FAs) fits; the FFT block feeds a sliding window | reasoning only |
| Not possible | creating a non-zero value from nothing (needs an input or C source); amplitude or spectrum on its own (needs an FFT/ADC block); transcribing normal speech (needs far larger models and a language model); recurrent or attention networks at useful size | design limits |

## Key building blocks (plain connections only)

| Block | Construction | FAs |
|---|---|---|
| Full scale K = 2 MHz | SUB with no inputs | 1 |
| k × A (constant k) | A on k inputs | 1 (k ≤ 63) |
| A − B (≥ 0) | SUB(B, SUB(A)) | 2 |
| NOT (K ↔ 0) | SUB | 1 |
| Comparator "A > B" → K / 0 | A − B, then 4 gain stages with 63 inputs each | 6 |
| Gate: v if flag, else 0 | SUB(SUB(v), SUB(flag)) | 3 |
| max(A, B) | A + (B − A) | 3 |
| x × y (8-bit y) | successive approximation + gates + 2^i × x | ~140 |

## Audio: what the inputs see
- A comparator turns audio into a square wave; the front end measures its zero-crossing rate. One clean tone → its pitch (even with strong harmonics); a chord → one ambiguous value; noise without hysteresis → useless (25 kHz instead of 440 Hz in the simulation), with hysteresis → 445 Hz.
- Amplitude and spectrum are lost; for those an external FFT block sends features as input frequencies (or over SPI).

## Spoken letters: FFT signatures
- `src/matrix/experiments/speech/letters.py`, `src/matrix/experiments/speech/sliced.py`: spectrograms and 64-value signatures of synthetic letters (espeak-ng).
- Averaged over the whole letter, 64 bands make many letters nearly identical (S–X 0.999, I–Y 0.995, B–V 0.97): the "E-set" problem.
- 16 bands × 4 time slices with short onset slices (0–50 ms, 50–100 ms, rest in two halves) keep the consonant burst: classification 66.6 % → 96.9 % (float) / 97.4 % (chip, weights ±15). See Example 4 in examples.md.

## Calculation time vs input acquisition

| | 8-bit → frequency (Example 3) | Letter identification (Example 4) |
|---|---|---|
| FAs | 28 | 432 |
| List entries per pass | ~78 | ~12 300 |
| Dependency levels | 5 | 63 (≈ 25 with a max tree instead of a chain) |
| Calculation (one pass, 13 engines, 200 MHz) | ~45 clocks ≈ 0.2 µs | ~1 300 clocks ≈ 6.5 µs (≈ 5 µs with the tree) |
| Inputs | pin levels, 10 ns | 64 measured frequencies |
| End to end once inputs are valid | < 1 µs | ~10 µs |

For letters the chip is not the bottleneck: the spoken letter (~0.3–0.5 s) and the input encoding are.

| FFT-block encoding of the 64 values | Response after the letter ends |
|---|---|
| 1 dB = 10 Hz (used in the simulation; slow to measure, 0 Hz waits for the timeout) | ~20–100 ms |
| **kHz–MHz with an offset so no input is 0 Hz (recommended)** | ~1 ms (0.5 ms gate + pass) |
| Values written over SPI (option, not decided) | ~50 µs SPI transfer + pass |

## Power (65 nm low-power, estimates)

| Case | Chip power |
|---|---|
| Speech example, passes back to back | ~45–70 mW |
| Speech example, passes only on change (decided) | ~10–30 mW (mostly SRAM leakage and the CLK receiver) |
| Worst case, 20 000 FAs, inputs always changing | ~94 mW |
| System add-ons: FFT block (MCU, ~1 % load) / 200 MHz oscillator | ~10–50 mW / ~20–60 mW |

## Proposals not yet decided
- **Chip-to-chip value link** for chaining chips, section model: input chips, compute mesh/torus, output chips; one-way ports (5 TX / 8 RX), 80-bit packets, up to ~1 024 chips / ~20 million FAs with ~32 µs longest path. Originally proposed as exact 48-bit values in a ring (LINK_IN / LINK_OUT, clock + 2 data each, 1.8 V, ≤ 200 Mb/s per lane), ~1 µs per hop, ~0–5 mW per chip; dual-use pins preferred (inputs 62–64, outputs 14–16; 61 in / 13 out when chained), LQFP144 alternative; LVDS added on the board for longer paths. See architecture.md.
- **On-chip PLL with bypass + 400 MHz internal clock** (K kept at 2 MHz): saves the external 200 MHz oscillator (~55+ mW, ~$9–14), 2.5 ns input timing, 13 engines kept (full passes ~0.25 ms at 400 MHz, 0.5 ms in bypass), worst case ~150 mW; needs PLL IP (quotes). See architecture.md.
- **TDC front ends** (~100× finer timing: 5 µs gate at 10 ppm; +0.3–1.5 % die; new partly analogue circuit). Gate per input is decided (4 gate classes). See *Measurement speed* in architecture.md. Clock accuracy cancels for input → output arithmetic; it only affects C values, thresholds and absolute readout.
- **16 constant-frequency sources instead of 8.** Multiplication, division and bit encodings use up C1–C8 quickly (units 1…128 plus a rounding margin). A few hundred more flip-flops, design otherwise unchanged.
- **SPI-written sources** for magnitudes from an FFT block (64 values × 48 bit per frame, ~0.3 Mbit/s): no frequency encoding or measurement delay, but live updates while running.
- **Max tree** instead of a max chain in template classifiers (host software; halves the pass time of Example 4).
