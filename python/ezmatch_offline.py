"""Run ezmatch_lib on image files (PNG/JPG; sRGB display images).

    python ezmatch_offline.py ref.png comp.png [--crop-ref y0,y1] [--json]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ezmatch_lib as L  # noqa: E402
from PIL import Image  # noqa: E402


def load(path, crop=None, proxy_w=L.PROXY_W, pil=None):
    im = pil if pil is not None else Image.open(path).convert("RGB")
    if crop:
        im = im.crop((0, crop[0], im.width, crop[1]))
    h = max(1, int(round(im.height * proxy_w / float(im.width))))
    im = im.resize((proxy_w, h), Image.BOX)
    px = [(r / 255.0, g / 255.0, b / 255.0) for r, g, b in im.getdata()]
    return L.Image(proxy_w, h, px)


def main(argv):
    crop = None
    if "--crop-ref" in argv:
        crop = tuple(int(v) for v in argv[argv.index("--crop-ref") + 1].split(","))
    ref = L.analyse(load(argv[1], crop))
    comp = L.analyse(load(argv[2]))
    rows = L.compare(ref["desc"], comp["desc"])
    for name, a in (("ref", ref), ("comp", comp)):
        print("%s: skyline %.3f (conf %.2f)  sun x %.3f y %s r %.2f%%W (conf %.1f)" % (
            name, a["skyline"]["row"] / len(a["skyline"]["rows"]) * 0 + a["skyline"]["row"],
            a["skyline"]["conf"], a["sun"]["x"], a["sun"]["y"], 100 * a["sun"]["clip_r"], a["sun"]["conf"]))
    print(L.format_rows(rows, 12))
    if "--json" in argv:
        print(json.dumps({"ref": ref["desc"], "comp": comp["desc"], "rows": rows}, default=str))


if __name__ == "__main__":
    main(sys.argv)
