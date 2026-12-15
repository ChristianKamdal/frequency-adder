#!/usr/bin/env python3
"""Build the standalone presentation from the slide sources.

    python3 build.py          -> index.html (open in any browser)
    python3 build.py --pdf    -> also frequency-matrix-chip.pdf (needs: pip install playwright,
                                 python -m playwright install chromium)

Sources: deck.json (slide order), deck.css (styles), slides/*.html (one <section> per slide),
img/ (pictures). Each slide's <aside> is its speaker note; index.html shows it under the slide.
The Layer 10 fonts used in the claude.ai deck are licensed and not in the repo; the CSS falls
back to Arial and Georgia.
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
W, H = 1920, 1080


def build():
    deck = json.loads((HERE / "deck.json").read_text(encoding="utf-8"))
    css = (HERE / "deck.css").read_text(encoding="utf-8")
    parts = []
    for n, sid in enumerate(deck["order"], 1):
        src = (HERE / "slides" / f"{sid}.html").read_text(encoding="utf-8")
        note = ""
        m = re.search(r"<aside>(.*?)</aside>", src, re.S)
        if m:
            note = m.group(1).strip()
            src = src[: m.start()] + src[m.end():]
        parts.append(
            f'<div class="page"><div class="frame"><div class="stagebox">{src}</div></div>'
            f'<p class="note"><b>{n}.</b> {note}</p></div>'
        )
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{deck['title']}</title>
<style>
{css}
html, body {{ margin: 0; background: #e9e4e1; }}
.page {{ max-width: 1280px; margin: 24px auto 40px; padding: 0 16px; }}
.frame {{ position: relative; width: 100%; aspect-ratio: 16 / 9; overflow: hidden; box-shadow: 0 2px 12px rgba(0,0,0,.15); }}
.stagebox {{ position: absolute; left: 0; top: 0; width: {W}px; height: {H}px; transform-origin: 0 0; }}
.stagebox > section {{ width: {W}px; height: {H}px; box-sizing: border-box; overflow: hidden; }}
.stagebox h1, .stagebox h2, .stagebox h3, .stagebox p {{ margin: 0; }}
.note {{ font-size: 15px; line-height: 1.45; color: #3c3c3c; margin: 10px 4px 0; }}
section .rise {{ animation: none; }}
@media print {{
  @page {{ size: {W}px {H}px; margin: 0; }}
  html, body {{ background: none; }}
  .page {{ max-width: none; margin: 0; padding: 0; page-break-after: always; }}
  .frame {{ width: {W}px; height: {H}px; aspect-ratio: auto; box-shadow: none; }}
  .stagebox {{ transform: none !important; }}
  .note {{ display: none; }}
}}
</style></head><body>
{''.join(parts)}
<script>
function fit() {{
  document.querySelectorAll('.frame').forEach(f => {{
    f.querySelector('.stagebox').style.transform = 'scale(' + f.clientWidth / {W} + ')';
  }});
}}
addEventListener('resize', fit); fit();
</script>
</body></html>
"""
    out = HERE / "index.html"
    out.write_text(html, encoding="utf-8")
    print("wrote", out.name, len(deck["order"]), "slides")
    return out


def pdf(index):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": W, "height": H})
        pg.goto(index.as_uri())
        pg.wait_for_load_state("networkidle")
        out = HERE / "frequency-matrix-chip.pdf"
        pg.pdf(path=str(out), width=f"{W}px", height=f"{H}px", print_background=True)
        b.close()
    print("wrote", out.name)


if __name__ == "__main__":
    idx = build()
    if "--pdf" in sys.argv:
        pdf(idx)
