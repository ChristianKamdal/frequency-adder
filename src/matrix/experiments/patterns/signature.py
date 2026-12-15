"""Pattern bank and circle signature for experiment 3 (reference model, numpy).

The bank: the 14 patterns of the sketch (u1..u14) plus 8 added edge patterns (eN, eS, eW, eE, dNW, dNE,
dSE, dSW). A window matches a pattern only if all 9 pixels agree. The chip counts every pattern over the
image; the circle rule works on 4 group sums:

    Sh = eN + eS + u3     straight, horizontal edges / lines
    Sv = eW + eE + u2     straight, vertical edges / lines
    Dp = dNW + dSE + u5   45 degree edges / lines running '/'
    Dn = dNE + dSW + u4   45 degree edges / lines running '\\'

    circle  <=>  Sh >= 2 and Sv >= 2 and 4 |Sh - Sv| <= Sh + Sv + 8       (straight edges balanced)
             and Dp >= 1 and Dn >= 1 and 4 |Dp - Dn| <= Dp + Dn + 8       (45 degree edges balanced)
             and 5 (Dp + Dn) <= 3 (Sh + Sv)  and  5 (Dp + Dn) >= Sh + Sv  (0.2 <= D / S <= 0.6)
"""
import numpy as np
from shapes import code, windows

BANK = [  # (name, pattern, origin)
    ('u1', '000/010/000', 'sketch: dot'),
    ('u2', '010/010/010', 'sketch: vertical line'),
    ('u3', '000/111/000', 'sketch: horizontal line'),
    ('u4', '100/010/001', 'sketch: diagonal \\'),
    ('u5', '001/010/100', 'sketch: diagonal /'),
    ('u6', '111/111/111', 'sketch: full (area)'),
    ('u7', '011/111/111', 'sketch: top-left missing'),
    ('u8', '001/001/111', 'sketch: L bottom-right'),
    ('u9', '111/111/110', 'sketch: bottom-right missing'),
    ('u10', '111/100/100', 'sketch: L top-left'),
    ('u11', '110/111/111', 'sketch: top-right missing'),
    ('u12', '100/100/111', 'sketch: L bottom-left'),
    ('u13', '111/111/011', 'sketch: bottom-left missing'),
    ('u14', '111/001/001', 'sketch: L top-right'),
    ('eN', '000/111/111', 'added: top edge'),
    ('eS', '111/111/000', 'added: bottom edge'),
    ('eW', '011/011/011', 'added: left edge'),
    ('eE', '110/110/110', 'added: right edge'),
    ('dNW', '001/011/111', 'added: 45 degree edge, top left'),
    ('dNE', '100/110/111', 'added: 45 degree edge, top right'),
    ('dSE', '111/110/100', 'added: 45 degree edge, bottom right'),
    ('dSW', '111/011/001', 'added: 45 degree edge, bottom left'),
]
GROUPS = {'Sh': ['eN', 'eS', 'u3'], 'Sv': ['eW', 'eE', 'u2'], 'Dp': ['dNW', 'dSE', 'u5'], 'Dn': ['dNE', 'dSW', 'u4']}

def counts(img):
    h = windows(img)
    return {n: int(h[code(p)]) for n, p, _ in BANK}

def groups(c):
    return {g: sum(c[n] for n in ns) for g, ns in GROUPS.items()}

def is_circle(c):
    g = groups(c)
    Sh, Sv, Dp, Dn = g['Sh'], g['Sv'], g['Dp'], g['Dn']
    S, D = Sh + Sv, Dp + Dn
    return (Sh >= 2 and Sv >= 2 and 4 * abs(Sh - Sv) <= S + 8 and
            Dp >= 1 and Dn >= 1 and 4 * abs(Dp - Dn) <= D + 8 and
            5 * D <= 3 * S and 5 * D >= S)
