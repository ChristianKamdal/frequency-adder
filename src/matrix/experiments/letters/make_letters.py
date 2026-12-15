"""Letter images for the letter experiment: 0-9 and A-Z, one dark character per 64 x 64 frame, anywhere, any size.

Each image: a character from one font, cap height 14-44 px, rotated -4..+4 degrees, placed at random inside the
frame; ink grey 0-40, background 190-250 with +-8 noise. The chip's front end calls a pixel dark when its grey is
below 64 (as in the shared imaging test set).

For each image the script stores the window histograms the 3b chip counts (bands of 10 rows stepping 8, 3 x 3
windows), split by where the window's centre lies in the character's box (the dark pixels' bounding box):
  y-zone  top / middle / bottom third: 3 (row - top) >= h and >= 2h      (h = bottom - top + 1)
  x-zone  left / middle / right third: the same with columns
and the box's height and width. These are exactly the numbers the chip has after a scan.

    python3 make_letters.py            writes data/*.npz and letters.png (examples)
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
CHARS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
W = H = 64
N = 10
STEP = N - 2
FONTS_TRAIN = {
    'DejaVu Sans': '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    'DejaVu Sans Bold': '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    'DejaVu Serif': '/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf',
    'Fira Sans': '/usr/share/fonts/truetype/google-fonts/ofl/firasans/FiraSans-Regular.ttf',
    'Inter': '/usr/share/fonts/opentype/inter/Inter-Regular.otf',
    'Liberation Sans': '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
    'Liberation Serif': '/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf',
    'Carlito': '/usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf',
}
FONTS_UNSEEN = {
    'FreeSans': '/usr/share/fonts/truetype/freefont/FreeSans.ttf',
    'Caladea': '/usr/share/fonts/truetype/crosextra/Caladea-Regular.ttf',
}

def glyph(path, ch, cap, angle):
    """binary-ish grey glyph (ink 255 on 0), cropped, with cap height `cap` (the glyph box height)"""
    def draw(size):
        f = ImageFont.truetype(path, size)
        im = Image.new('L', (4 * size, 4 * size), 0)
        ImageDraw.Draw(im).text((size, size), ch, fill=255, font=f)
        im = im.rotate(angle, resample=Image.BICUBIC)
        return im.crop(im.getbbox())
    g = draw(100)
    g = draw(max(6, int(round(100 * cap / g.size[1]))))
    return np.asarray(g, np.float64) / 255.0

def make_image(path, ch, rng):
    cap = rng.uniform(14, 44)
    g = glyph(path, ch, cap, rng.uniform(-4, 4))
    gh, gw = g.shape
    gh, gw = min(gh, H - 2), min(gw, W - 2)
    g = g[:gh, :gw]
    y0 = rng.integers(1, H - gh), 0
    y0 = int(rng.integers(1, H - gh)) if H - gh > 1 else 1
    x0 = int(rng.integers(1, W - gw)) if W - gw > 1 else 1
    bg = rng.uniform(190, 250); ink = rng.uniform(0, 40)
    img = np.full((H, W), bg) + rng.uniform(-8, 8, (H, W))
    img[y0:y0 + gh, x0:x0 + gw] = img[y0:y0 + gh, x0:x0 + gw] * (1 - g) + ink * g
    return np.clip(np.round(img), 0, 255).astype(np.uint8)

def windows(dark):
    """codes and centres of the windows the 3b chip counts (as evolve_3b.hist_par)"""
    bands = -(-H // STEP)
    rows = bands * STEP
    pad = np.zeros((rows + 2, W + 2), np.int64)
    pad[1:1 + H, 2:2 + W] = dark
    c = np.zeros((rows, W), np.int64)
    for dy in range(3):
        for dx in range(3):
            c = c * 2 + pad[dy:dy + rows, dx:dx + W]
    r = np.repeat(np.arange(rows)[:, None], W, axis=1)          # centre row
    x = np.repeat(np.arange(W)[None, :] - 1, rows, axis=0)      # centre column
    return c, r, x

def zone(v, lo, size):
    t = 3 * (v - lo)
    return (t >= size).astype(int) + (t >= 2 * size).astype(int)

def features(img):
    dark = (img < 64).astype(np.int64)
    ys, xs = np.nonzero(dark)
    top, bot, left, right = ys.min(), ys.max(), xs.min(), xs.max()
    h, w = bot - top + 1, right - left + 1
    c, r, x = windows(dark)
    zy, zx = zone(r, top, h), zone(x, left, w)
    hy = np.stack([np.bincount(c[zy == k], minlength=512) for k in range(3)])
    hx = np.stack([np.bincount(c[zx == k], minlength=512) for k in range(3)])
    return hy, hx, h, w

def build(fonts, per, seed):
    rng = np.random.default_rng(seed)
    HY, HX, HH, WW, Y, F, IM = [], [], [], [], [], [], []
    for fi, (name, path) in enumerate(fonts.items()):
        for ci, ch in enumerate(CHARS):
            for _ in range(per):
                img = make_image(path, ch, rng)
                hy, hx, h, w = features(img)
                HY.append(hy); HX.append(hx); HH.append(h); WW.append(w); Y.append(ci); F.append(fi); IM.append(img)
    return dict(hy=np.array(HY, np.int32), hx=np.array(HX, np.int32), h=np.array(HH), w=np.array(WW),
                y=np.array(Y), font=np.array(F), fonts=np.array(list(fonts)), img=np.array(IM))

SETS = {'train': (FONTS_TRAIN, 20, 1), 'val': (FONTS_TRAIN, 20, 2), 'test': (FONTS_TRAIN, 10, 3),
        'unseen': (FONTS_UNSEEN, 20, 4)}

def load(name):
    return dict(np.load(os.path.join(HERE, 'data', name + '.npz')))

def main():
    os.makedirs(os.path.join(HERE, 'data'), exist_ok=True)
    only = sys.argv[1:]
    for name, (fonts, per, seed) in SETS.items():
        if only and name not in only: continue
        d = build(fonts, per, seed)
        np.savez_compressed(os.path.join(HERE, 'data', name + '.npz'), **d)
        print(name, len(d['y']), 'images', file=sys.stderr)
    # examples: one row per font (training fonts, then the 2 unseen), a few characters each
    rows = []
    for fonts in (FONTS_TRAIN, FONTS_UNSEEN):
        rng = np.random.default_rng(9)
        for path in fonts.values():
            rows.append(np.concatenate([np.pad(make_image(path, ch, rng), 1, constant_values=0)
                                        for ch in '0369ABEMOQRW'], axis=1))
    Image.fromarray(np.concatenate(rows, axis=0)).resize((12 * 66 * 2, len(rows) * 66 * 2), Image.NEAREST) \
        .save(os.path.join(HERE, 'letters.png'))

if __name__ == '__main__':
    main()
