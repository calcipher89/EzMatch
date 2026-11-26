"""Draw the detected skyline, sun and zones over an image (the offline 'Regions' view)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ezmatch_lib as L  # noqa: E402
from ezmatch_offline import load  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

COLORS = {"sky_low": (80, 200, 255), "sky_mid": (40, 120, 255), "horizon": (255, 255, 0),
          "far": (255, 140, 0), "mid": (255, 0, 160), "near": (0, 255, 120)}


def overlay(path, out, crop=None, bands=None):
    im = Image.open(path).convert("RGB")
    if crop:
        im = im.crop((0, crop[0], im.width, crop[1]))
    p = load(None, pil=im)
    a = L.analyse(p, bands)
    sky, sun = a["skyline"], a["sun"]
    reg = L.regions(p, sky, sun, bands)
    s = im.width / float(p.w)
    tint = Image.new("RGB", im.size)
    dt = ImageDraw.Draw(tint)
    for name, pts in reg.items():
        col = COLORS[name.rsplit("_", 1)[0]]
        if name.endswith("_away"):
            col = tuple(c // 2 for c in col)
        for x, y in pts:
            dt.rectangle([x * s, y * s, (x + 1) * s, (y + 1) * s], fill=col)
    im = Image.blend(im, tint, 0.3)
    d = ImageDraw.Draw(im)
    d.line([((x + 0.5) * s, sky["rows"][x] * s) for x in range(p.w)], fill=(255, 0, 0), width=2)
    if sun["in_frame"]:
        cx, cy, r = sun["x"] * im.width, sun["y"] * im.height, max(4, sun["clip_r"] * im.width)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 0, 0), width=2)
        for f in (0.09, 0.25, 0.44):
            rr = f * im.width
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(255, 255, 255))
    im.save(out)
    return a


if __name__ == "__main__":
    crop = tuple(int(v) for v in sys.argv[3].split(",")) if len(sys.argv) > 3 else None
    overlay(sys.argv[1], sys.argv[2], crop)
