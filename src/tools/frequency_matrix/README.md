# frequency_matrix – host software for the frequency matrix chip

Three programs that share one register model, so a netlist that works on the simulator works on the board:

| Program | What it does |
|---|---|
| `fmtool` | PC tool: compiles a netlist into register writes and loads it over SPI, reads values back. Targets: the simulator process, the FPGA board (FT2232H), or an in-process model. |
| `fmsim` | the chip as a process (TCP server). Engine `model`: bit-exact Python model, real time. Engine `rtl`: the VHDL of `src/matrix` in GHDL, run in timed windows. |
| `fmtrain` | evolves netlists for a task (inputs, wanted outputs) by Cartesian genetic programming; optimises for accuracy or for the fewest FAs (power). |

Install from the repository root (Python 3.10+):

```
pip install -e ".[matrix]"          # numpy; add ,board for pyftdi (the FPGA board)
```

Without installing, put `src/tools` on the module path and run the modules, from the repository root:
`PYTHONPATH=src/tools python -m frequency_matrix.cli` (fmtool), `... -m frequency_matrix.simserver` (fmsim),
`... -m frequency_matrix.train` (fmtrain). The RTL engine finds the VHDL in `src/matrix` by itself.

## Quick start: simulator in one terminal, SPI tool in another

```
# terminal 1
fmsim                                   # profile a7 (8 in / 4 out / 32 FAs, 20 MHz), port 5555

# terminal 2
fmtool load src/tools/frequency_matrix/examples/sum_inverse.json
fmtool stim 0 20000                     # input 0 = 20 kHz (simulator only)
fmtool stim 1 12500
fmtool stim 2 --level 1                 # input 2 high, no frequency
fmtool values src/tools/frequency_matrix/examples/sum_inverse.json
fmtool outputs src/tools/frequency_matrix/examples/sum_inverse.json
fmtool status
```

The same `load`, `values`, `status` and `outputs` commands work on the board: add `-t ftdi` (FT2232H channel B,
default URL `ftdi://ftdi:2232h/2`, 1 MHz SPI). On the board the inputs come from the IDC headers, so `stim` is
simulator-only. `fmtool` checks the chip ID (0x464D0001) and, against the simulator, that the profile matches.

### Targets (`-t`)

| Target | Meaning |
|---|---|
| `sim://HOST:PORT` | an `fmsim` process (default `sim://127.0.0.1:5555`) |
| `ftdi` or `ftdi://...` | the Artix-7 test board over USB (needs `pyftdi`; on Windows the Zadig/libusb driver on channel B) |
| `local` | a model inside fmtool itself (for scripts; forgets everything when fmtool exits) |
| `record:FILE` | writes the session as a script for the RTL replay testbench (used by `check-rtl`) |

### Profiles (`-p`, must match the build in the target)

| Profile | In / out | FAs | Engines | Core clock | Build |
|---|---|---|---|---|---|
| `a7` (default) | 8 / 4 | 32 | 2 | 20 MHz | Artix-7 35T board, `fpga/artix7/fm_top_a7.vhd` defaults |
| `ecp5` | 8 / 4 | 32 | 2 | 20 MHz | ECP5 prototype |
| `a7-100t` | 64 / 16 | 1 024 | 4 | 20 MHz | 100T in the same footprint (raise the generics) |
| `tb` | 64 / 16 | 64 | 2 | 200 MHz | the GHDL testbenches |
| `chip` | 64 / 16 | 20 000 | 13 | 200 MHz | the decided silicon |

### fmtool commands

`compile NETLIST [--writes]` (no chip needed: FA ids, levels, register writes) · `load NETLIST [--no-verify]
[--update-pin]` (writes the shadow bank, reads it back, commits, copies) · `values NETLIST [NAMES]` ·
`outputs [NETLIST]` · `stim PIN [HZ] [--level 0|1]` · `status` · `info` · `commit` · `copy` · `sync` · `clear` ·
`reset` · `update` · `read ADDR [N]` · `write ADDR WORD...` · `check-rtl [NETLIST --stim 0=20000 2=L1] [--random N]`.

## Netlist format (JSON)

```json
{
 "name": "sum and inverse",
 "profile": "a7",
 "inputs": {"a": 0, "b": 1, "sel": 2},
 "constants": {"C1": 1000.0},
 "fas": [
  {"name": "s",   "in": ["a", "b"]},
  {"name": "inv", "in": ["s"], "sub": "hi"},
  {"name": "x3",  "in": ["a", "a", "a"], "sub": "sel"}
 ],
 "outputs": {"0": "s", "1": "inv", "2": "x3", "3": "a"}
}
```

* `inputs`: name → pin, or `{"pin": 0, "gate": 1}` (gate class 0–3, `gates_s` gives the four gate times).
* `constants`: `C1`..`C8` in Hz, or `{"step": N}` for a raw 48-bit value.
* `fas`: in declaration order; an FA may only use FAs declared anywhere in the list, but no loops (unless
  `"allow_loops": true`). A source listed twice is added twice. `sub` is the ADD/SUB select: `lo` (ADD, default),
  `hi` (SUB), an input pin level, an FA (SUB when its value is not 0) or a constant.
* `outputs`: pin → source, or `{"src": "s", "sync": true, "enable": true}`. An input as output passes the pin
  through raw; a constant gives a constant level.
* Optional: `gates_s`, `timeout_s` (2), `k` (KSHIFT 2/4/8), `free_running`, `chip_number`.

The compiler sorts FAs by level (longest path from the inputs), assigns ids, builds the schedule, and checks the
profile's limits (FAs, levels, 63 list entries per FA).

**Rule:** an input used as `sub` must carry a level, not a frequency. A toggling input flips its FAs between
ADD and SUB at its own rate. The model reports this as a warning (`fmtool outputs`), the trainer never does it.

## fmsim: the two engines

```
fmsim                                   # model engine: answers at once, exact values
fmsim --engine rtl                      # the VHDL in GHDL (Linux or WSL, ghdl on PATH)
fmsim --engine rtl --window-ms 2        # simulated time to run after each stimulus
```

The RTL engine is the same simulation the testbenches use. It is far slower than real time (about 1.5 ms of chip
time per second at 20 MHz), so it runs in windows: after each stimulus or command it advances simulated time by
the window (default 1.1 ms, enough for one gate and a pass), then waits for the next request. SPI frames are
exact; `outputs` counts output edges over 1 ms of simulated time (1 kHz resolution). `fmtool info` shows the
engine and the simulated time.

Options: `--profile`, `--port`, `--host`, `--measure gate|ideal` (model engine: as the RTL after one gate,
or exact), `--hdl-dir`, `--allow-shutdown`, `-v`.

### Model vs RTL check

```
fmtool check-rtl src/tools/frequency_matrix/examples/sum_inverse.json --stim 0=20000 1=12500 2=L1
fmtool check-rtl --random 5
```

Records one fmtool session against the model, replays it in `src/matrix/tb/tb_fm_replay.vhd`, and compares every SPI frame
bit for bit and every output's edge count (±1). Frequencies in `--stim` must be the core clock divided by a whole
number (20 kHz = 20 MHz / 1000), so the RTL measures them exactly.

Results on 2026-12-14 (GHDL 4.1, profile a7): `sum_inverse` 42 frames and random netlists 1–5 (68, 160, 80, 82,
130 frames), all frames equal and all output counts within ±1.

## fmtrain: training on the simulation

```
fmtrain src/tools/frequency_matrix/examples/task_sum_diff.json --kgens 20 -o best.json --verify local
fmtrain src/tools/frequency_matrix/examples/task_encoder3.json --time 2m --rng-seed 4 -o enc.json
fmtrain task.json --seed-netlist enc.json --objective fas --time 1m -o enc_small.json
fmtrain task.json -o best.json --verify sim://127.0.0.1:5555        # check on a running fmsim
```

### Task format (JSON)

```json
{
 "name": "3-bit encoder", "profile": "a7",
 "inputs":  {"b0": 0, "b1": 1, "b2": 2},
 "outputs": {"y": 0},
 "constants": {"C1": 1000.0},
 "cases": [ {"in": {"b0": "L1", "b1": "L0", "b2": "L0"}, "out": {"y": 1000.0}}, ... ],
 "test_cases": [ ... ],
 "tolerance_hz": 0.5,
 "max_fas": 16, "max_inputs": 4, "max_mult": 8
}
```

* Input values: a number (Hz), `"L0"` / `"L1"` (level only), or `{"hz": 1000, "level": 1}`.
* Wanted outputs in Hz. `"mode": "classify"` treats outputs as high/low (above or below K/2) instead.
* `tolerance_hz` (or `tolerance_rel`) decides when a case output counts as right. `cases_csv` reads cases
  from a CSV file (columns = input and output names).
* `test_cases` are not used for training; fmtrain reports their accuracy at the end.
* Genome size: `max_fas` FAs, `max_inputs` connection slots per FA, each slot a source with a multiplicity
  1..`max_mult` (a source added several times).

### Options

| Option | Meaning |
|---|---|
| `--kgens N` | stop after N thousand generations |
| `--time T` | stop after a time limit (`90`, `90s`, `5m`, `1h`); with both, whichever comes first; neither = 10 kgens |
| `--objective accuracy` | default: lowest error first (most right cases first for `classify`), then fewer FAs |
| `--objective fas` | fewest FAs (power) and then fewest list entries, at `--target-accuracy` (default: the seed's accuracy, else 1.0) |
| `--seed-netlist FILE` | start from a netlist (fmtool format) instead of a random genome |
| `--evaluator sim --eval-target sim://...` | evaluate every candidate on a running fmsim (slow; for checking) |
| `--verify TARGET` | load the result into `local` or `sim://...` and compare every case bit for bit with the evaluator |
| `--progress FILE.csv`, `--log-every N`, `--rng-seed N`, `--lambda N`, `--max-fas`, `--max-inputs`, `--profile` | |
| `--python` | use the Python loop instead of the C core |

How it works: (1 + λ) evolution with neutral drift (a child as good as the parent replaces it), λ = 4, 1–3
mutated genes per child. The evaluator computes the chip's arithmetic exactly (input steps as measured after one
gate, 48-bit sums, ADD/SUB clamps at K) for all cases at once. The loop runs in C (`fmevo.c`, compiled on first use
with gcc; about 2–2.5 million evaluations/s) and falls back to numpy (about 20 000/s) without a compiler. The test
suite checks that both give identical outputs.

Results (2026-12-14, one CPU core):

| Task | Run | Result |
|---|---|---|
| `task_sum_diff` (sum and max(0, a − b), 40 + 40 cases) | 20 kgens, < 1 s | all cases right, 3 FAs; unseen test cases all right; verified on `fmsim` (80/80 bit-identical) |
| `task_encoder3` (3 levels → 0..7 kHz) | 60 s each, seeds 1–4 (32–40 M generations) | solved by 3 of 4 seeds with 8–9 FAs; the fourth reached 7/8 cases |
| `task_encoder3`, `--objective fas` from the 8-FA result | 30 s | stayed at 8 FAs (no smaller solution found) |

Examples of trained results: `examples/sum_diff_trained.json`, `examples/encoder3_trained.json`.

## Tests

```
pytest tests/test_frequency_matrix.py           # model, SPI, fmsim over TCP, C core = Python, training
pytest tests/test_frequency_matrix.py -m rtl    # model vs GHDL RTL (Linux/WSL with ghdl)
```

## Files

| File | Content |
|---|---|
| `profile.py`, `regmap.py` | chip builds, register addresses and bits |
| `netlist.py` | netlist format and compiler (levels, ids, register writes) |
| `chipmodel.py` | bit-exact model of `fm_chip` behind its SPI frames |
| `transport.py`, `device.py` | targets (sim, FTDI, local, record) and the register-level driver (load, verify, commit) |
| `cli.py` | fmtool |
| `simserver.py`, `rtl.py` | fmsim; GHDL build, replay script check, RTL engine |
| `train.py`, `fmevo.c` | fmtrain and its C core |
| `../../matrix/tb/tb_fm_replay.vhd` | replay testbench driven by a script or named pipes |
