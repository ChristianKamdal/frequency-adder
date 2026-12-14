"""Random cross-check of the RTL against a reference model of the chip's arithmetic.

Writes tb/random_cases.txt for tb_fm_random.vhd. Each case is a random netlist
(lists, ADD/SUB sources, dependency levels, a shuffled schedule within each level),
random C1-C8 values and random input pin levels. The expected value of every FA
is computed here with the same rules as the chip:

  ADD -> min(sum, K), SUB -> max(0, K - sum), K = floor(2^48 / 100)
  source levels: const lo 0, const hi 1, inputs = pin level, others = value != 0
  list entry naming an FA with id >= own id (loops off) reads 0 and sets the loop flag
  unused / out-of-range source addresses read 0

FA values persist across cases (FAs that a case does not schedule keep their value),
and every case is written to the shadow bank and committed, so both banks are used.

    python3 tb/gen_random.py [cases] [seed] [n_in n_imp m]
"""
import random, sys

# sizes: must match the generics of tb_fm_random.vhd (defaults 64 / 16 / 64)
N_IN  = int(sys.argv[3]) if len(sys.argv) > 3 else 64
N_IMP = int(sys.argv[4]) if len(sys.argv) > 4 else 16
M     = int(sys.argv[5]) if len(sys.argv) > 5 else 64
IN_BASE, C_BASE = 16, 2
FA_BASE = IN_BASE + N_IN + N_IMP      # 96
N_SRC = FA_BASE + M
K = (1 << 48) // 100
MASK48 = (1 << 48) - 1

def rand_value(r):
    c = r.random()
    if c < 0.10: return 0
    if c < 0.25: return r.randrange(1, 1000)
    if c < 0.40: return r.choice([K - 1, K, K + 1, K // 63, K // 63 + 1, K // 2])
    if c < 0.55: return r.randrange(0, K // 63 + 2)
    if c < 0.90: return r.randrange(0, K + 1)
    return r.randrange(0, MASK48 + 1)  # above full scale too (C values are 48-bit)

def make_case(r, fa_vals):
    nfa = r.randrange(1, M + 1)
    cvals = [rand_value(r) for _ in range(8)]
    pins = r.randrange(0, 256) & ((1 << min(8, N_IN)) - 1)   # levels of inputs 0..7
    # levels non-decreasing with id; an FA may read FAs of strictly lower levels
    level, lev = [], 0
    for i in range(nfa):
        if i > 0 and r.random() < 0.35: lev += 1
        level.append(lev)
    nlev = lev + 1
    lists, loop_exp = [], 0
    loop_case = r.random() < 0.25                   # a quarter of the cases contain loop entries
    for i in range(nfa):
        lower = [j for j in range(i) if level[j] < level[i]]
        def pick_src(for_addsub=False):
            c = r.random()
            if lower and c < 0.45: return FA_BASE + r.choice(lower)
            if c < 0.70: return C_BASE + r.randrange(8)
            if c < 0.82: return IN_BASE + r.randrange(min(8, N_IN))
            if c < 0.92: return r.choice([0, 1])
            if for_addsub: return r.choice([0, 1])
            return r.choice([10, 15, IN_BASE + N_IN - 1, FA_BASE - 3, N_SRC + 5])   # read as 0
        asrc = pick_src(True)
        shape = r.random()
        if shape < 0.15: n = 0
        elif shape < 0.30: n = 63
        else: n = r.randrange(1, 12)
        srcs = []
        for _ in range(n):
            if loop_case and r.random() < 0.03:      # loop violation: FA with id >= own
                srcs.append(FA_BASE + r.randrange(i, M)); continue
            if srcs and r.random() < 0.3: srcs.append(srcs[-1])   # repeated connection
            else: srcs.append(pick_src())
        lists.append((asrc, srcs))
    # reference evaluation, in calculation order
    vals = list(fa_vals)
    def val(a):
        if C_BASE <= a < C_BASE + 8: return cvals[a - C_BASE]
        if FA_BASE <= a < N_SRC: return vals[a - FA_BASE]
        return 0                                     # const lo/hi, unused, inputs (not toggling), imports
    def lvl(a):
        if a == 0: return 0
        if a == 1: return 1
        if IN_BASE <= a < IN_BASE + N_IN: return (pins >> (a - IN_BASE)) & 1 if a - IN_BASE < 8 else 0
        return int(val(a) != 0)
    for i in range(nfa):
        asrc, srcs = lists[i]
        s = 0
        for a in srcs:
            if FA_BASE <= a < N_SRC and a - FA_BASE >= i: loop_exp = 1; continue
            s += val(a)
        vals[i] = max(0, K - s) if lvl(asrc) else min(s, K)
    # schedule: ids grouped by level, shuffled inside each level
    sched, levend = [], []
    for L in range(nlev):
        ids = [i for i in range(nfa) if level[i] == L]
        r.shuffle(ids); sched += ids; levend.append(len(sched))
    return nfa, nlev, pins, cvals, lists, sched, levend, vals, loop_exp

def split(v): return f"{v >> 24} {v & 0xFFFFFF}"

def main():
    ncases = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    r = random.Random(seed)
    fa_vals = [0] * M
    out = [str(ncases)]
    stats = {"clamp_add": 0, "clamp_sub": 0, "loops": 0, "entries": 0}
    for _ in range(ncases):
        nfa, nlev, pins, cvals, lists, sched, levend, vals, loop_exp = make_case(r, fa_vals)
        out.append(f"{nfa} {nlev} {pins} {loop_exp}")
        out.append(" ".join(split(c) for c in cvals))
        for asrc, srcs in lists:
            out.append(" ".join(str(x) for x in [asrc, len(srcs)] + srcs))
        out.append(" ".join(map(str, sched)))
        out.append(" ".join(map(str, levend)))
        out.append(" ".join(split(v) for v in vals))     # all M FAs (unscheduled keep old values)
        fa_vals = vals
        stats["loops"] += loop_exp
        stats["entries"] += sum(len(s) for _, s in lists)
        stats["clamp_add"] += sum(1 for v in vals[:nfa] if v == K)
        stats["clamp_sub"] += sum(1 for v in vals[:nfa] if v == 0)
    open("tb/random_cases.txt", "w").write("\n".join(out) + "\n")
    print(f"{ncases} cases, {stats['entries']} list entries, FA results at K: {stats['clamp_add']}, "
          f"at 0: {stats['clamp_sub']}, cases with a loop entry: {stats['loops']}")

main()
