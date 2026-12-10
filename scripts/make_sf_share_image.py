"""Render sf-share.jpg, the 1200x630 link-preview (OpenGraph / Twitter) image for the SF Bay Area pages.

The Bay Area banner illustration, cropped to 1200x630, with the site name and a one-line pitch over
a dark fade on the left. Static (committed) because it shows no live numbers; rerun after changing
banner-sf.jpg:

    python3 scripts/make_sf_share_image.py
"""

import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from export_og import H, W, _font, _wrap  # noqa: E402

SRC = os.path.join(ROOT, "banner-sf.jpg")
OUT = os.path.join(ROOT, "sf-share.jpg")


def render(src=SRC, out=OUT):
    art = Image.open(src).convert("RGB")
    scale = W / art.width
    art = art.resize((W, round(art.height * scale)), Image.LANCZOS)
    top = (art.height - H) // 2
    img = art.crop((0, top, W, top + H))

    # dark fade from the left so the text reads over the bridge and sky
    shade = Image.new("L", (W, H))
    sd = ImageDraw.Draw(shade)
    for x in range(W):
        sd.line([(x, 0), (x, H)], fill=max(0, int(215 - 215 * (x / 760) ** 1.6)) if x < 760 else 0)
    img = Image.composite(Image.new("RGB", (W, H), "#070b14"), img, shade)

    d = ImageDraw.Draw(img)
    for i, col in enumerate(["#5d9bff", "#ffcc00", "#f7768e", "#73daca"]):
        d.rectangle([(i * W // 4, 0), ((i + 1) * W // 4, 7)], fill=col)

    f_pill = _font(20, bold=True)
    pill = "● LIVE · UPDATED DAILY"
    tw = d.textlength(pill, font=f_pill)
    d.rounded_rectangle([(64, 70), (64 + tw + 28, 108)], radius=10, fill="#06261f", outline="#10b981", width=1)
    d.text((78, 77), pill, fill="#34d399", font=f_pill)

    f_title = _font(76, bold=True)
    y = 140
    for line in ("SF Bay Area", "Fun Events"):
        d.text((64, y), line, fill="#ffffff", font=f_title, stroke_width=2, stroke_fill="#070b14")
        y += 88
    y += 14
    f_sub = _font(28)
    sub = "Concerts, comedy, nightlife, markets & free things to do — SF, East Bay, Peninsula, South Bay & North Bay."
    for line in _wrap(d, sub, f_sub, 560, 3):
        d.text((64, y), line, fill="#e2e8f0", font=f_sub, stroke_width=1, stroke_fill="#070b14")
        y += 40

    f_foot = _font(22, bold=True)
    d.text((64, 560), "nycfunevents.com/sanfrancisco", fill="#ffcc00", font=f_foot, stroke_width=2, stroke_fill="#070b14")
    img.save(out, "JPEG", quality=86, optimize=True, progressive=True)
    return out


if __name__ == "__main__":
    print(render())
