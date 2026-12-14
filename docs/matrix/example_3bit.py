"""Worked example: n-bit level input -> frequency in Hz on output 1.

Pins 1..n are held constant high or low (bits b0..b(n-1)). Output 1 shall
carry sum(b_i * 2**i) Hz. Uses only plain connections between unchanged
frequency adders (FAs), computed with the sum engines' exact arithmetic on
48-bit values (NCO step units at f_clk = 200 MHz).

    python example_3bit.py          # 3 bits
    python example_3bit.py 4        # 4 bits (any n while 2**n - 1 Hz < K)

Version A: reference R = 1 Hz from an external input pin (e.g. GPS 1PPS on
pin 4); the measured value is truncated by the front end's divider.
Version B: reference from constant-frequency source C1 = 1 Hz, written over
SPI (no reference pin needed).
"""
FCLK, BITS = 200e6, 48
K = (1 << BITS) // 100                     # full scale K = f_clk / 100 = 2 MHz


def step(f_hz: float, measured: bool) -> int:
    """Frequency as a 48-bit NCO step: truncated if measured, rounded if written over SPI."""
    x = f_hz * (1 << BITS) / FCLK
    return int(x) if measured else round(x)


def hz(v: int) -> float:
    return v * FCLK / (1 << BITS)


def fa(inputs: list[int], sub: int) -> int:
    """One frequency adder: ADD -> min(sum, K); SUB -> max(0, K - sum)."""
    s = sum(inputs)
    return max(0, K - s) if sub else min(s, K)


def n_bit(bits: list[int], r: int) -> int:
    """FAs used: FA_K + 3 per bit + FA_out = 3n + 2."""
    fa_k = fa([], sub=1)                                # FA_K: SUB, no inputs -> K
    gated = []
    for i, b in enumerate(bits):
        w = 1 << i                                      # weight: R on w inputs (or C_i = w Hz)
        inv = fa([r] * w, sub=1)                        # FA_inv: K - w*R
        y = fa([fa_k], sub=b)                           # FA_y: bit 0 -> K, bit 1 -> 0
        gated.append(fa([inv, y], sub=1))               # FA_g: bit 1 -> w*R, bit 0 -> 0
    return fa(gated, sub=0)                             # FA_out: sum


if __name__ == "__main__":
    import sys
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    print(f"{n} bits, {3 * n + 2} FAs")
    for name, r in (("A: external 1 Hz pin", step(1.0, measured=True)),
                    ("B: constant source C1 = 1 Hz", step(1.0, measured=False))):
        print(name)
        for value in range(1 << n):
            bits = [(value >> i) & 1 for i in range(n)]
            out = hz(n_bit(bits, r))
            ok = abs(out - value) < 1e-5
            print(f"  {value:0{n}b} -> output 1 = {out:.6f} Hz  {'ok' if ok else 'WRONG'}")
