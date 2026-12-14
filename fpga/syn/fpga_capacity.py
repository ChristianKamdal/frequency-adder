"""How many FAs fit in an FPGA's block RAM with the current RTL memory structure.

Memory bits for one chip configuration (both banks), counted in 36-kbit block RAMs
(Xilinx RAMB36 / 18-kbit halves; other vendors are similar):
  entry RAM  : 2 * M * 64 entries x 16 bit, one copy per engine + 1 auxiliary copy
  header RAM : 2 * M x 22 bit,               one copy per engine + 1
  value RAM  : (N_IMP + M) x 48 bit,         one copy per engine + 1
  schedule 2M x 16, level ends 2 N_LEV x 16, routing 2 N_ROUTE x 32,
  export tables 2 x 2 N_EXP x 32, export last values N_EXP x 48
"banked" shows the alternative where each engine owns a slice of the lists
(no copies of the list RAM): the structure planned for silicon.

    python3 syn/fpga_capacity.py      (from fpga/)
"""
import math

def blocks(depth, width):
    # Xilinx 7-series RAMB36 aspect ratios (width incl. parity bits where usable)
    best = None
    for w, d in ((72, 512), (36, 1024), (18, 2048), (9, 4096), (4, 8192), (2, 16384), (1, 32768)):
        n = math.ceil(width / w) * math.ceil(depth / d)
        best = n if best is None else min(best, n)
    return best

def ramb36(M, B, n_imp=64, n_lev=256, n_route=1024, n_exp=64, banked=False):
    cp = B + 1
    if banked:
        ent = blocks(2 * math.ceil(M / B) * 64, 16) * B
        hdr = blocks(2 * math.ceil(M / B), 22) * B
    else:
        ent = blocks(2 * M * 64, 16) * cp
        hdr = blocks(2 * M, 22) * cp
    val = blocks(n_imp + M, 48) * cp
    rest = blocks(2 * M, 16) + blocks(2 * n_lev, 16) + blocks(2 * n_route, 32) + 2 * blocks(2 * n_exp, 32) + blocks(n_exp, 48)
    return ent + hdr + val + rest

# approximate block RAM per device (number of 36-kbit blocks), from the vendors' tables
DEVICES = [
    ("Xilinx Artix-7 35T", 50), ("Xilinx Artix-7 100T", 135), ("Xilinx Zynq-7020", 140),
    ("Xilinx Artix-7 200T", 365), ("Xilinx Kintex-7 325T", 445),
]

def max_m(blocks_avail, B, banked):
    lo, hi = 1, 200000
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if ramb36(mid, B, banked=banked) <= blocks_avail * 0.9: lo = mid
        else: hi = mid - 1
    return lo

if __name__ == "__main__":
    print(f"{'device':24s} {'RAMB36':>6s} | max FAs, B=2: current / banked | B=4: current / banked")
    for name, nb in DEVICES:
        print(f"{name:24s} {nb:6d} | {max_m(nb, 2, False):7d} / {max_m(nb, 2, True):7d}"
              f"            | {max_m(nb, 4, False):6d} / {max_m(nb, 4, True):6d}")
    print("(90 % of the block RAM used. Logic: ~63 000 LUTs for 64 inputs and the link, see README)")
