"""Worked example: 8-bit level input -> value in Hz on output 1, inverse on output 2.

Pins 1-8 are held constant high or low (bits b0..b7, value v = 0..255).
Output 1 = v Hz, output 2 = (255 - v) Hz (bitwise inverse of the input).
Plain connections between unchanged frequency adders only, computed with the
sum engines' exact 48-bit arithmetic.

    python example_8bit.py

Version A: reference R = 1 Hz on input pin 9 (measured). An FA has 63 inputs,
           so weights 64 and 128 use one helper FA_R32 = 32*R (fan-out).
Version B: constant-frequency sources C1..C8 = 1, 2, 4, ..., 128 Hz (SPI).
"""
FCLK, BITS = 200e6, 48
K = (1 << BITS) // 100


def step(f, measured):
    x = f * (1 << BITS) / FCLK
    return int(x) if measured else round(x)


def hz(v):
    return v * FCLK / (1 << BITS)


def fa(inputs, sub):
    assert len(inputs) <= 63, "an FA has 63 frequency inputs"
    s = sum(inputs)
    return max(0, K - s) if sub else min(s, K)


def version_a(bits, r):
    fa_k = fa([], 1)                                   # FA_K = K
    fa_r32 = fa([r] * 32, 0)                           # FA_R32 = 32 R
    weighted = [[r] * (1 << i) for i in range(6)] + [[fa_r32] * 2, [fa_r32] * 4]
    gated = []
    for b, w_in in zip(bits, weighted):
        inv = fa(w_in, 1)                              # K - w R
        y = fa([fa_k], b)                              # bit 0 -> K, bit 1 -> 0
        gated.append(fa([inv, y], 1))                  # bit 1 -> w R, else 0
    out1 = fa(gated, 0)                                # v R
    k255 = fa([fa_r32] * 7 + [r] * 31, 1)              # K - 255 R (38 inputs)
    out2 = fa([out1, k255], 1)                         # 255 R - v R
    return out1, out2, 1 + 1 + 24 + 1 + 1 + 1         # FA count


def version_b(bits, c):
    fa_k = fa([], 1)
    gated = []
    for b, ci in zip(bits, c):
        inv = fa([ci], 1)                              # K - C_i
        y = fa([fa_k], b)
        gated.append(fa([inv, y], 1))
    out1 = fa(gated, 0)
    k255 = fa(c, 1)                                    # K - (C1 + ... + C8) = K - 255 Hz
    out2 = fa([out1, k255], 1)
    return out1, out2, 1 + 24 + 1 + 1 + 1


if __name__ == "__main__":
    r = step(1.0, measured=True)
    c = [step(1 << i, measured=False) for i in range(8)]
    for name, run in (("A: external 1 Hz on pin 9", lambda b: version_a(b, r)),
                      ("B: constant sources C1..C8 = 1..128 Hz", lambda b: version_b(b, c))):
        worst1 = worst2 = 0.0
        rows = []
        for v in range(256):
            bits = [(v >> i) & 1 for i in range(8)]
            o1, o2, n = run(bits)
            e1, e2 = hz(o1) - v, hz(o2) - (255 - v)
            worst1, worst2 = max(worst1, abs(e1)), max(worst2, abs(e2))
            if v in (0, 1, 85, 127, 128, 170, 254, 255):
                rows.append(f"  {v:08b} ({v:3d}) -> out1 {hz(o1):11.6f} Hz   out2 {hz(o2):11.6f} Hz")
        print(f"{name}: {n} FAs, worst error out1 {worst1*1e6:.1f} uHz, out2 {worst2*1e6:.1f} uHz over all 256 values")
        print("\n".join(rows))
