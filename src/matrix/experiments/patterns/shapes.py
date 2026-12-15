"""Test shapes and 3x3 window statistics for experiment 3 (pattern signatures).

A window is coded as 9 bits, row by row from the top left (MSB) to the bottom right: '111/111/111'.
Shapes are dark (1) on a light (0) background, filled or as a 1-pixel outline (the shape's own
boundary pixels, 4-connected), placed with a sub-pixel offset so the staircases differ.
"""
import numpy as np

W = H = 200

def code(s):
    return int(s.replace('/', ''), 2)

def name(c):
    b = format(c, '09b')
    return f'{b[0:3]}/{b[3:6]}/{b[6:9]}'

def windows(img):
    """histogram of all 3x3 window codes over the stream (as the chip sees it: windows ending at every
    pixel of rows 0..H+1, the 2 blank rows after the image included, wrapping across row ends)"""
    flat = np.concatenate([img.astype(np.int64).ravel(), np.zeros(2 * W, np.int64)])
    n = flat.size
    pad = np.concatenate([np.zeros(2 * W + 2, np.int64), flat])        # chain starts empty (light)
    c = np.zeros(n, np.int64)
    taps = [2 * W + 2, 2 * W + 1, 2 * W, W + 2, W + 1, W, 2, 1, 0]       # top-left .. bottom-right
    for t in taps:
        c = c * 2 + pad[2 * W + 2 - t: 2 * W + 2 - t + n]
    return np.bincount(c, minlength=512)

def outline(mask):
    """boundary pixels of a filled mask: inside pixels with a 4-neighbour outside"""
    m = mask
    inner = m.copy()
    inner[1:, :] &= m[:-1, :]; inner[:-1, :] &= m[1:, :]
    inner[:, 1:] &= m[:, :-1]; inner[:, :-1] &= m[:, 1:]
    inner[0, :] = inner[-1, :] = inner[:, 0] = inner[:, -1] = False
    return m & ~inner

def shape(kind, size, cx=100.3, cy=99.7, angle=0.0):
    yy, xx = np.mgrid[0:H, 0:W]
    x = xx + 0.5 - cx; y = yy + 0.5 - cy
    ca, sa = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    u, v = ca * x + sa * y, -sa * x + ca * y
    r = size / 2
    if kind == 'circle':
        return x * x + y * y <= r * r
    if kind == 'ellipse':
        return (u / r) ** 2 + (v / (0.6 * r)) ** 2 <= 1
    if kind == 'square':
        return (np.abs(u) <= r) & (np.abs(v) <= r)
    if kind == 'rect':
        return (np.abs(u) <= r) & (np.abs(v) <= 0.55 * r)
    if kind == 'triangle':
        # equilateral, circumradius r, one vertex pointing up (image y grows downwards)
        ok = np.ones_like(u, dtype=bool)
        for th in (90, 210, 330):
            t = np.radians(th)
            ok &= u * np.cos(t) + v * np.sin(t) <= r / 2
        return ok
    if kind == 'octagon':
        a = r
        return (np.abs(u) <= a) & (np.abs(v) <= a) & (np.abs(u) + np.abs(v) <= a * 1.414)
    if kind == 'hexagon':
        return (np.abs(v) <= r * 0.866) & (np.abs(v) * 0.577 + np.abs(u) <= r)
    raise ValueError(kind)

def render(kind, size, style='filled', **kw):
    m = shape(kind, size, **kw)
    if style == 'outline':
        m = outline(m)
    return m.astype(np.uint8)
