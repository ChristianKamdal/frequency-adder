"""Check an evolved netlist (cgp output) on cases that evolution never saw.

Exact FA arithmetic as on the chip: ADD -> min(sum, K), SUB -> max(0, K - sum),
K = floor(2^48 / 100) (2 MHz full scale at 200 MHz).

  python3 verify.py <cgp output file>
enc3: tries other values of the C1 constant (the design should give v x C1 for any C1).
band: dense sweep 0..3000 Hz in 0.01 Hz steps plus log-spaced up to 2 MHz, input level low and high.
"""
import math, re, sys

K = (1 << 48) // 100
FCLK = 200e6
def step_round(f): return round(f * 2**48 / FCLK)
def step_floor(f): return math.floor(f * 2**48 / FCLK)

def parse(path):
    lines = open(path).read().splitlines()
    prob = lines[0].split()[1]
    nodes, out = [], None
    for ln in lines[1:]:
        m = re.match(r"\s+(FA\d+)\s+ADD/SUB=(\S+)\s+inputs:(.*)", ln)
        if m:
            ins = re.findall(r"(\d+)x(\S+)", m.group(3))
            nodes.append((m.group(1), m.group(2), [(int(a), b) for a, b in ins]))
        m = re.match(r"\s+output = (\S+)", ln)
        if m: out = m.group(1)
    return prob, nodes, out

def run(nodes, out, prim):
    """prim: name -> (value, level)"""
    v = dict(prim); v["const_lo"] = (0, 0); v["const_hi"] = (0, 1)
    for name, asrc, ins in nodes:
        s = sum(m * v[src][0] for m, src in ins)
        r = max(0, K - s) if v[asrc][1] else min(s, K)
        v[name] = (r, int(r != 0))
    return v[out][0]

def main(path):
    prob, nodes, out = parse(path)
    bad = tot = 0
    if prob == "enc3":
        for c1f in [0.37, 1, 3, 10, 123.456, 1000, 44100, 100000, 285000]:
            c1 = step_round(c1f)
            for val in range(8):
                prim = {f"bit{b}": (0, (val >> b) & 1) for b in range(3)}
                prim["C1(1Hz)"] = (c1, 1)
                o = run(nodes, out, prim); tot += 1
                if o != c1 * val:
                    bad += 1
                    if bad <= 3: print(f"  C1={c1f} Hz v={val}: {o*FCLK/2**48:.6f} Hz, want {c1f*val:.6f} Hz")
    else:
        fs = [i * 0.01 for i in range(300000)] + \
             [3000 * (2e6 / 3000) ** (i / 20000) for i in range(20001)]
        c1, c2 = step_round(435.0), step_round(445.0)
        first_bad = []; ranges = []
        for f in fs:
            if abs(f - 435) < 1e-3 or abs(f - 445) < 1e-3: continue
            want = K if 435 < f < 445 else 0
            for lv in (0, 1):
                o = run(nodes, out, {"f": (step_floor(f), lv), "C1(435Hz)": (c1, 1), "C2(445Hz)": (c2, 1)})
                tot += 1
                if o != want:
                    bad += 1
                    if ranges and f - ranges[-1][1] < 0.05 * max(1, f / 3000): ranges[-1][1] = f
                    else: ranges.append([f, f])
        txt = ", ".join(f"{a:.2f}-{b:.2f} Hz" for a, b in ranges[:4])
        if len(ranges) > 4: txt += f", ... {ranges[-1][1]:.2f} Hz ({len(ranges)} spots in all)"
        print("  wrong where: " + (txt or "nowhere"))
    print(f"{path}: {prob}, {len(nodes)} FAs, {bad} of {tot} unseen cases wrong")

for p in sys.argv[1:]: main(p)
