"""Shared test set for the imaging experiments 1, 2 and 3.

Every image is 200 x 200 RGB (raw R, G, B bytes, row by row), dark shapes on a light background:
dark pixels have R, G, B in 1..40, light pixels 200..255 (independent per channel, fixed seed;
T1-T5 are exactly the images of imaging/make_image.py, which use 200..255 for the background too),
so dark = all channels below 64 = max(R, G, B) < 64 for every experiment. The boundary image uses
63 / 64 instead (the hardest case for the dark threshold).

Answer key per image (testset.csv):
  dots         reference for experiments 1 and 2: dark 4-connected regions whose bounding box is at least
               21 x 21 px (imaging/make_image.py reference_count). A 1 px outline with diagonal steps is not
               4-connected, so outline shapes break into small pieces and count 0, as in the experiments' design.
  circles      ground truth for experiment 3: 1 if every shape in the image is a circle, else 0
  sig_ref      what experiment 3's rule gives on the exact image (patterns/signature.py), so a wrong answer
               can be told apart: rule limit (sig_ref wrong too) or implementation / noise (sig_ref right)

    python3 make_testset.py      -> images/<id>.rgb, images/<id>.png, testset.csv, testset.png
"""
import csv
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'imaging'))
sys.path.insert(0, os.path.join(HERE, '..', 'patterns'))
import make_image                                    # noqa: E402  (experiment 1/2 images and dot reference)
from shapes import render                            # noqa: E402  (experiment 3 shapes)
from signature import counts, is_circle              # noqa: E402

W = H = 200
QUAD = [(50, 50), (150, 50), (50, 150), (150, 150)]  # (x, y) centres used by the dot images

def colour(mask, seed, boundary=False):
    rng = np.random.default_rng(seed)
    if boundary:
        g = np.where(mask, 63, 64)
        return np.repeat(g[..., None], 3, axis=2).astype(np.uint8)
    dark = rng.integers(1, 41, size=(H, W, 3))
    light = rng.integers(200, 256, size=(H, W, 3))
    return np.where(mask[..., None], dark, light).astype(np.uint8)

def shapes_mask(items):
    """items: (kind, size, style, cx, cy, angle) -> combined dark mask"""
    m = np.zeros((H, W), bool)
    for kind, size, style, cx, cy, ang in items:
        m |= render(kind, size, style, cx=cx, cy=cy, angle=ang).astype(bool)
    return m

# id, description, kind of image, builder, all shapes circles
SET = []
def add(tid, desc, group, mask_fn, circles, seed, boundary=False):
    SET.append((tid, desc, group, mask_fn, circles, seed, boundary))

class Original:
    """the exact RGB image of imaging/make_image.py (so earlier results stay comparable)"""
    def __init__(self, diams, seed=1):
        self.diams, self.seed = diams, seed
    def __call__(self):
        return make_image.make(self.diams, self.seed)

def dots(diams, seed=1):
    return Original(diams, seed)

# --- the dot images used so far (experiments 1 and 2): 4 dots each ---
add('T1', 'dots 34, 26, 18, 12 (= imaging test_image)', 'dot images', dots([34, 26, 18, 12]), 1, 1)
add('T2', 'dots 40, 22, 20, 18 (= imaging image2)', 'dot images', dots([40, 22, 20, 18]), 1, 2)
add('T3', 'dots 20, 20, 20, 20, none counts (= image3)', 'dot images', dots([20, 20, 20, 20]), 1, 3)
add('T4', 'dots 44, 30, 60, 24 (= image4)', 'dot images', dots([44, 30, 60, 24]), 1, 4)
add('T5', 'dots 21, 20, 21, 19, size boundary (= image5)', 'dot images', dots([21, 20, 21, 19]), 1, 5)
add('T6', 'T1 at grey 63 on grey 64, threshold boundary (= image6)', 'dot images', dots([34, 26, 18, 12]), 1, 6, True)
T7_DOTS = [(36, 37.3, 61.8), (23, 121.6, 33.4), (41, 158.2, 118.7), (19, 71.9, 142.3),
           (27, 104.4, 93.1), (15, 168.7, 171.4), (21, 24.5, 172.6)]          # (diameter, cx, cy)
add('T7', 'dots 36, 23, 41, 19, 27, 15, 21 off the grid (irregular, sub-pixel centres)', 'dot images',
    lambda: shapes_mask([('circle', d, 'filled', cx, cy, 0) for d, cx, cy in T7_DOTS]), 1, 7)
# --- single shapes (experiment 3) ---
S = lambda *it: (lambda: shapes_mask([it]))
add('S1', 'circle 60, filled', 'single shapes', S('circle', 60, 'filled', 100.3, 99.7, 0), 1, 11)
add('S2', 'circle 30, filled', 'single shapes', S('circle', 30, 'filled', 97.6, 103.2, 0), 1, 12)
add('S3', 'circle 22, filled', 'single shapes', S('circle', 22, 'filled', 101.4, 98.1, 0), 1, 13)
add('S4', 'circle 16, filled (below 21 px)', 'single shapes', S('circle', 16, 'filled', 99.2, 100.6, 0), 1, 14)
add('S5', 'circle 100, outline', 'single shapes', S('circle', 100, 'outline', 100.6, 99.4, 0), 1, 15)
add('S6', 'circle 40, outline', 'single shapes', S('circle', 40, 'outline', 102.2, 101.7, 0), 1, 16)
add('S7', 'square 60, filled', 'single shapes', S('square', 60, 'filled', 100.3, 99.7, 0), 0, 17)
add('S8', 'square 60, filled, turned 30 degrees', 'single shapes', S('square', 60, 'filled', 100.3, 99.7, 30), 0, 18)
add('S9', 'square 50, outline, turned 45 degrees', 'single shapes', S('square', 50, 'outline', 100.3, 99.7, 45), 0, 19)
add('S10', 'triangle 70, filled', 'single shapes', S('triangle', 70, 'filled', 100.3, 104.7, 0), 0, 20)
add('S11', 'ellipse 80 x 48, filled, turned 20 degrees', 'single shapes', S('ellipse', 80, 'filled', 100.3, 99.7, 20), 0, 21)
add('S12', 'hexagon 60, outline', 'single shapes', S('hexagon', 60, 'outline', 100.3, 99.7, 0), 0, 22)
add('S13', 'octagon 60, filled, turned 10 degrees', 'single shapes', S('octagon', 60, 'filled', 100.3, 99.7, 10), 0, 23)
# --- several shapes ---
add('M1', 'squares 34, 26, 18, 12 (T1 layout)', 'mixed', lambda: shapes_mask(
    [('square', d, 'filled', cx + 0.3, cy - 0.3, 0) for d, (cx, cy) in zip([34, 26, 18, 12], QUAD)]), 0, 31)
add('M2', 'circles 40, 30 and squares 40, 30', 'mixed', lambda: shapes_mask(
    [('circle', 40, 'filled', 50.3, 49.7, 0), ('square', 40, 'filled', 150.3, 49.7, 0),
     ('circle', 30, 'filled', 50.3, 149.7, 0), ('square', 30, 'filled', 150.3, 149.7, 0)]), 0, 32)

def main():
    os.makedirs(os.path.join(HERE, 'images'), exist_ok=True)
    rows, thumbs = [], []
    for tid, desc, group, mask_fn, circles, seed, boundary in SET:
        if isinstance(mask_fn, Original):
            img = mask_fn()
            mask = (img < 64).all(axis=2)
            if boundary:
                img = colour(mask, seed, True)
        else:
            mask = mask_fn()
            img = colour(mask, seed, boundary)
        img.tofile(os.path.join(HERE, 'images', f'{tid}.rgb'))
        ndots, found = make_image.reference_count(img)
        sig = int(is_circle(counts((img < 64).all(axis=2).astype(np.uint8))))
        rows.append(dict(id=tid, group=group, description=desc, dots=ndots, circles=circles, sig_ref=sig,
                         shapes=len(found), dark_px=int(mask.sum())))
        # preview: the boundary image (grey 63 / 64) is invisible as it is, so its preview is stretched
        # (63 -> black, 64 -> white); the .rgb data is not changed
        view = np.where(img < 64, 0, 255).astype(np.uint8) if boundary else img
        thumbs.append((tid, view))
        try:
            from PIL import Image
            Image.fromarray(view).save(os.path.join(HERE, 'images', f'{tid}.png'))
        except ImportError:
            pass
    with open(os.path.join(HERE, 'testset.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    try:
        from PIL import Image, ImageDraw, ImageFont
        try:
            font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 13)
        except OSError:
            font = ImageFont.load_default()
        cols, tw = 7, 120
        sheet = Image.new('RGB', (cols * (tw + 10) + 10, ((len(thumbs) + cols - 1) // cols) * (tw + 46) + 10), 'white')
        d = ImageDraw.Draw(sheet)
        for i, ((tid, img), r) in enumerate(zip(thumbs, rows)):
            x, y = 10 + (i % cols) * (tw + 10), 10 + (i // cols) * (tw + 46)
            sheet.paste(Image.fromarray(img).resize((tw, tw), Image.NEAREST), (x, y))
            d.rectangle([x, y, x + tw - 1, y + tw - 1], outline=(150, 150, 150))
            d.text((x, y + tw + 3), f"{tid}  dots {r['dots']}", fill='black', font=font)
            if r['id'] == 'T6':
                d.rectangle([x + 2, y + 2, x + 86, y + 18], fill='white')
                d.text((x + 4, y + 3), 'stretched 63/64', fill=(200, 30, 60), font=font)
            d.text((x, y + tw + 20), f"circles {'yes' if r['circles'] else 'no'}", fill='black', font=font)
        sheet.save(os.path.join(HERE, 'testset.png'))
    except ImportError:
        pass
    for r in rows:
        print(f"{r['id']:4s} dots {r['dots']}  circles {r['circles']}  rule on exact image {r['sig_ref']}  {r['description']}")

if __name__ == '__main__':
    main()
