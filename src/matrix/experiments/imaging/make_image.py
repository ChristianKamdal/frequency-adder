"""Test image for the imaging experiment and the reference answer.

200 x 200 pixels, white background with a little noise, a 2 x 2 grid of black dots.
Colour values are 1..255 (0 would be a stopped input). Writes image.rgb (raw R, G, B
bytes, row by row), image.png, and prints the reference count: connected dark pixels
(R, G and B all below 64) whose bounding box is at least 21 x 21 pixels.

    python3 make_image.py [name] [d1 d2 d3 d4] [seed] [boundary]

With `boundary`, every dark pixel becomes grey 63 and every light pixel grey 64 (all channels): the
worst case for the dark threshold (used for version 2, the one-line input).
"""
import sys
import numpy as np

W = H = 200
THRESH = 64          # dark: R, G and B all below this
MIN_SIZE = 21        # "larger than 20 x 20": bounding box at least 21 x 21

def make(diams, seed=1):
    rnd = np.random.default_rng(seed)
    img = rnd.integers(200, 256, size=(H, W, 3))                       # light background
    centres = [(50, 50), (150, 50), (50, 150), (150, 150)]              # (x, y)
    yy, xx = np.mgrid[0:H, 0:W]
    for (cx, cy), d in zip(centres, diams):
        r = d / 2
        o = 0.5 if round(d) % 2 == 0 else 0.0                            # odd sizes: centre on a pixel
        disk = (xx - cx + o) ** 2 + (yy - cy + o) ** 2 <= r * r          # d pixels across
        img[disk] = rnd.integers(1, 40, size=(disk.sum(), 3))           # dark, not pure black
    return img.astype(np.uint8)

def reference_count(img):
    dark = (img < THRESH).all(axis=2)
    seen = np.zeros_like(dark)
    found = []
    for y0 in range(H):
        for x0 in range(W):
            if dark[y0, x0] and not seen[y0, x0]:
                stack = [(y0, x0)]; seen[y0, x0] = True; ys = []; xs = []
                while stack:
                    y, x = stack.pop(); ys.append(y); xs.append(x)
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        v, u = y + dy, x + dx
                        if 0 <= v < H and 0 <= u < W and dark[v, u] and not seen[v, u]:
                            seen[v, u] = True; stack.append((v, u))
                w = max(xs) - min(xs) + 1; h = max(ys) - min(ys) + 1
                found.append((w, h))
    big = [s for s in found if s[0] >= MIN_SIZE and s[1] >= MIN_SIZE]
    return len(big), found

if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "image"
    diams = [float(v) for v in sys.argv[2:6]] if len(sys.argv) >= 6 else [34, 26, 18, 12]
    seed = int(sys.argv[6]) if len(sys.argv) > 6 else 1
    img = make(diams, seed)
    if len(sys.argv) > 7 and sys.argv[7] == "boundary":
        dark = (img < THRESH).all(axis=2)
        img = np.repeat(np.where(dark, THRESH - 1, THRESH)[..., None], 3, axis=2).astype(np.uint8)
    img.tofile(f"{name}.rgb")
    try:
        from PIL import Image
        Image.fromarray(img).resize((400, 400), Image.NEAREST).save(f"{name}.png")
    except ImportError:
        pass
    n, found = reference_count(img)
    print(f"{name}: dots (width x height): {found} -> reference count {n}")
