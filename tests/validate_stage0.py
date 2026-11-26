"""Stage 0 checks for ezmatch_lib: does each measurement hold still when it should, and move
the right way when the look changes?  Uses only the reference still (synthetic edits) plus
any renders given on the command line.

    python validate_stage0.py ref.png [render.png ...]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
from ezmatch_offline import load  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

CROP = (3, 477)  # Rocky sunset still: picture area (caption bar below). Change for other references.


def to_lin(v):
    return [((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92 for c in v]


def to_srgb(v):
    return [1.055 * c ** (1 / 2.4) - 0.055 if c > 0.0031308 else 12.92 * c for c in v]


def per_pixel(im, f):
    px = [tuple(min(1.0, max(0.0, c)) for c in to_srgb(f(to_lin([v / 255.0 for v in p]))))
          for p in im.getdata()]
    out = Image.new("RGB", im.size)
    out.putdata([tuple(int(round(c * 255)) for c in p) for p in px])
    return out


def below_skyline(im, sky_frac, f):
    """Apply f only to pixels below the skyline row (fraction of height)."""
    y0 = int(sky_frac * im.height)
    top = im.crop((0, 0, im.width, y0))
    bot = per_pixel(im.crop((0, y0, im.width, im.height)), f)
    out = im.copy()
    out.paste(bot, (0, y0))
    return out


def run(ref_im, test_im):
    a = L.analyse(load(None, pil=ref_im))
    b = L.analyse(load(None, pil=test_im))
    return a, b, L.compare(a["desc"], b["desc"])


def flagged(rows):
    return {r["key"]: r for r in rows if r["verdict"] not in ("ok", "not compared", "info")}


def main(argv):
    ref = Image.open(argv[1]).convert("RGB").crop((0, CROP[0], 845, CROP[1]))
    base = L.analyse(load(None, pil=ref))
    sky_frac = base["skyline"]["row"] / float(load(None, pil=ref).h)
    print("reference: skyline at %.3f of height (conf %.2f), sun at (%.3f, %.3f), clip r %.2f%%W"
          % (sky_frac, base["skyline"]["conf"], base["sun"]["x"], base["sun"]["y"], 100 * base["sun"]["clip_r"]))

    # 1. Invariance: these should flag (almost) nothing.
    w, h = ref.size
    hold = {
        "half resolution": ref.resize((w // 2, h // 2), Image.LANCZOS),
        "reframed (crop 8% left, 6% top)": ref.crop((int(0.08 * w), int(0.06 * h), w, h)),
        "exposure -0.25 stop": per_pixel(ref, lambda c: [v * 0.84 for v in c]),
        "jpeg-ish noise (blur 0.7px)": ref.filter(ImageFilter.GaussianBlur(0.7)),
    }
    print("\n== should hold still (flags = false alarms)")
    false_alarms = 0
    for name, im in hold.items():
        _, _, rows = run(ref, im)
        f = flagged(rows)
        if name.startswith("exposure"):
            f.pop("sun clip radius %W", None)  # clipping depends on exposure by definition
        false_alarms += len(f)
        print("%-34s %d flagged %s" % (name, len(f), ", ".join(sorted(f))[:200]))

    # 2. Sensitivity: each edit must flag the metric family it should, in the right direction.
    move = {
        "land hazed 35%": (below_skyline(ref, sky_frac + 0.005, lambda c: [0.65 * v + 0.35 * s for v, s in zip(c, (0.75, 0.55, 0.40))]),
                           [("far", "contrast", "too flat"), ("mid", "contrast", "too flat")]),
        "land darker 1 stop": (below_skyline(ref, sky_frac + 0.005, lambda c: [0.5 * v for v in c]),
                               [("mid", "L/sky", "too dark"), ("near", "L/sky", "too dark")]),
        "warmer (R x1.15, B x0.85)": (per_pixel(ref, lambda c: [c[0] * 1.15, c[1], c[2] * 0.85]),
                                      [("mid", "R/B", "too warm"), ("near", "R/B", "too warm")]),
        "cooler (R x0.87, B x1.15)": (per_pixel(ref, lambda c: [c[0] * 0.87, c[1], c[2] * 1.15]),
                                      [("mid", "R/B", "too cool"), ("near", "R/B", "too cool")]),
        "greener sky (G x1.12)": (per_pixel(ref, lambda c: [c[0], c[1] * 1.12, c[2]]),
                                  [("sky", "G/M", "too green")]),
        "blurred 3px (softer land)": (ref.filter(ImageFilter.GaussianBlur(3)),
                                      [("near", "detail", "too soft"), ("mid", "detail", "too soft")]),
    }
    print("\n== should move (each listed family must flag the right way)")
    misses = 0
    for name, (im, wants) in move.items():
        _, _, rows = run(ref, im)
        f = flagged(rows)
        res = []
        for zone, fam, verdict in wants:
            hit = [k for k, r in f.items() if k.startswith(zone) and fam in k and r["verdict"] == verdict]
            res.append("%s %s %s: %s" % (zone, fam, verdict, "YES" if hit else "NO"))
            misses += 0 if hit else 1
        print("%-34s %s" % (name, " | ".join(res)))

    print("\nsummary: %d false alarms over %d hold-still edits; %d missed detections" % (false_alarms, len(hold), misses))

    # 3. Real renders.
    for p in argv[2:]:
        _, b, rows = run(ref, Image.open(p).convert("RGB"))
        print("\n== %s: skyline %.3f, sun (%.3f, %s), clip r %.2f%%W" % (
            os.path.basename(p), b["skyline"]["row"] / len(b["skyline"]["rows"]) * 0 + b["skyline"]["row"],
            b["sun"]["x"], b["sun"]["y"], 100 * b["sun"]["clip_r"]))
        print(L.format_rows(rows, 10))


if __name__ == "__main__":
    main(sys.argv)
