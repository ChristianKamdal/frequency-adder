# Frequency adder – suggested LQFP-80 pinout

Status: suggestion for discussion, not a foundry-checked pad ring.
Drawing and filterable pin table: [lqfp80-pinout.html](lqfp80-pinout.html) (open in a browser).

Totals: 63 frequency inputs (A0–A62), 3 control (ADD/SUB = A63, SYNC, RST_N), 1 clock, 1 output, 2 test, 10 supply = 80.
Numbering anticlockwise from the top of the left side (standard LQFP). All I/O at 1.8 V.

| Side | Pins | Assignment |
|---|---|---|
| Left | 1–20 | 1–8 A0–A7 · 9 VDDIO · 10 VSSIO · 11–18 A8–A15 · 19 VDD · 20 VSS |
| Bottom | 21–40 | 21–28 A16–A23 · 29 VDDIO · 30 VSSIO · 31–38 A24–A31 · 39 TEST_MODE · 40 SCAN_EN |
| Right | 41–60 | 41–49 A32–A40 · 50 VDDIO · 51 VSSIO · 52–60 A41–A49 |
| Top | 61–80 | 61–73 A50–A62 · 74 SQ_OUT · 75 ADD/SUB · 76 SYNC · 77 VSS · 78 CLK · 79 VDD · 80 RST_N |

Shared in test mode: SCAN_IN on pin 1 (A0), SCAN_OUT on pin 74 (SQ_OUT).

## Placement reasons
- CLK between core VSS and VDD, no switching neighbours.
- SYNC two pins from CLK so the board can route them as a matched pair (SYNC must meet setup/hold on every chip).
- SQ_OUT, the only switching output, four pins from CLK.
- One VDDIO/VSSIO pair mid-side on left, bottom and right; core supplies on top and the left corner.
- TEST_MODE and SCAN_EN together in one corner; tie low in normal use.
