"""Worked examples: frequency band detector and signal x signal multiplication.

Plain connections between unchanged frequency adders (FAs), computed with the
sum engines' exact 48-bit arithmetic (f_clk = 200 MHz, K = 2 MHz).

    python example_band_mul.py
"""
FCLK, BITS = 200e6, 48
K = (1 << BITS) // 100
st = lambda f, meas=False: int(f * (1 << BITS) / FCLK) if meas else round(f * (1 << BITS) / FCLK)
hz = lambda v: v * FCLK / (1 << BITS)
n = [0]


def fa(ins, sub):
    """One FA: ADD -> min(sum, K), SUB -> max(0, K - sum). >63 inputs are split into partial sums."""
    out = []
    while len(ins) > 63:
        out.append(fa(ins[:63], 0)); ins = ins[63:]
    ins = out + ins; n[0] += 1
    s = sum(ins)
    return max(0, K - s) if sub else min(s, K)


def minus(a, b):            # max(0, a - b) = SUB(b, SUB(a)): 2 FAs
    return fa([b, fa([a], 1)], 1)


def gain(x):                # min(63^4 * x, K): a comparator, saturates ~0.13 Hz above 0
    for _ in range(4):
        x = fa([x] * 63, 0)
    return x


def gate(v, flag):          # v if flag = K, else 0 (v may be a changing signal)
    return fa([fa([v], 1), fa([flag], 1)], 1)


def band(f, lo, hi):        # K if lo < f < hi, else 0: 15 FAs
    above = gain(minus(f, lo))
    below = gain(minus(hi, f))
    return fa([fa([above], 1), fa([below], 1)], 1)


MARGIN = st(0.5)            # rounding margin constant (measured inputs read slightly low)


def mul(x, y, unit=1.0, nbits=8):
    """x * (y / unit), y resolved to nbits: successive approximation of y's bits (like an ADC),
    each bit gates 2^i copies of x (repeated connections), terms added. ~140 FAs for 8 bits."""
    r, terms = y, []
    for i in reversed(range(nbits)):
        w = st(unit * (1 << i))                                  # constant 2^i units (C sources)
        flag = fa([gain(minus(w, fa([r, MARGIN], 0)))], 1)       # bit i: K if r + margin >= w
        r = minus(r, gate(w, flag))
        terms.append(gate(fa([x] * (1 << i), 0), flag))
    return fa(terms, 0)


if __name__ == "__main__":
    lo, hi = st(435), st(445)                                    # C1 = 435 Hz, C2 = 445 Hz
    print("Band detector 435-445 Hz:")
    for f in (430, 434.9, 435.2, 440, 444.8, 445.1, 450, 880):
        n[0] = 0
        out = band(st(f, meas=True), lo, hi)
        print(f"  input {f:6.1f} Hz -> {hz(out) / 1e6:.3f} MHz ({'IN band' if out else 'out'}), {n[0]} FAs")
    print("Multiplication x * y (y in 1 Hz units, 8 bits):")
    for x, y in [(1000, 7), (1000, 0), (123.4, 200), (2500, 255), (1, 100), (7000, 255), (50000, 30)]:
        n[0] = 0
        p = mul(st(x, meas=True), st(y, meas=True))
        print(f"  {x:>8} Hz x {y:>3} -> {hz(p):14.4f} Hz (exact {min(x * y, 2e6):12.4f}), {n[0]} FAs")
