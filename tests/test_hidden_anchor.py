"""Under a deck that hides the low sky away from the sun, the sky, haze and glow keys still compare.

    python3 tests/test_hidden_anchor.py

tests/data/demo_sunset_{A,B}_{ref,comp_clouds_on}.json.gz are 240-wide proxies of our own demo
terrain renders (EzCloudGen deck over EzAtmosScatter + EzDepthHaze, NukeX acceptance 1 at truth,
numbers only). The deck hides 70-76% of the sky and 'sky low away' is 1-3% clear on both sides.

Pass: at truth, case A compares >= 6 sky keys including 'sky brightness', >= 11 haze keys and >= 3
glow keys, all within 6% (the two renders differ by up to 5.5% at truth in 'horizon away R/B':
the deck's own render noise, a floor no slider can close); case B >= 6, 11 and 2 (its glow zones sit under the deck). The comp's sky darkened by
a quarter stop (linear) reads 'sky brightness' lower and still compared.
"""
import gzip
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
from test_match_roundtrip import srgb  # noqa: E402


def load(case, which):
    with gzip.open(os.path.join(HERE, "data", "demo_sunset_%s_%s.json.gz" % (case, which)), "rt") as f:
        d = json.load(f)
    img = L.Image(d["w"], d["h"], [tuple(v / 10000.0 for v in p) for p in d["px"]])
    sky = {"rows": d["sky_rows"], "row": L.median(d["sky_rows"]), "conf": 1.0}
    return img, sky, d["sun"]


def desc(img, sky, sun):
    return L.analyse(img, sky=sky, sun=sun)["desc"]


def darker(img, sky, stops):
    f = 2.0 ** stops
    px = list(img.px)
    for y in range(img.h):
        for x in range(img.w):
            if y < sky["rows"][x]:
                c = px[y * img.w + x]
                px[y * img.w + x] = tuple(srgb(min(1.0, L._lin(v) * f)) for v in c)
    return L.Image(img.w, img.h, px)


def main():
    ok = True
    want = {"A": (6, 11, 3), "B": (6, 11, 2)}
    for case in "AB":
        ri, rs, rsun = load(case, "ref")
        ci, cs, csun = load(case, "comp_clouds_on")
        ref, comp = desc(ri, rs, rsun), desc(ci, cs, csun)
        print("case %s: anchor %s" % (case, L.common_anchor(ref, comp)))
        for kind, keys, need in (("sky", L.SKY_RESIDUALS, want[case][0]), ("haze", L.HAZE_RESIDUALS, want[case][1]),
                                 ("glow", L.GLOW_RESIDUALS, want[case][2])):
            r = L.residuals(ref, comp, list(keys))
            got = [(k, v) for k, v in zip(keys, r) if v is not None]
            worst = max([abs(v) for _, v in got] or [0.0])
            good = len(got) >= need and worst <= math.log(1.06)
            if kind == "sky" and need:
                good &= "sky brightness" in [k for k, _ in got]
            ok &= good
            print("  %-4s %2d of %2d keys compared (need %d), worst %4.1f%%  %s" % (
                kind, len(got), len(keys), need, 100 * (math.exp(worst) - 1), "ok" if good else "FAIL"))
            if not good:
                print("      " + ", ".join("%s %+.1f%%" % (k, 100 * (math.exp(v) - 1)) for k, v in got if abs(v) > math.log(1.06)))
        # match all's base stage runs (its guard: sky brightness and a sky R/B both compared).
        seen = L.base_sky_keys(ref)
        good = seen is not None
        ok &= good
        print("  base stage runs on %s  %s" % (seen, "ok" if good else "FAIL"))
        dk = desc(darker(ci, cs, -0.25), cs, csun)
        sb = L.residuals(ref, dk, ["sky brightness"])[0]
        good = sb is not None and -0.25 < sb < -0.03
        ok &= good
        print("  comp sky a quarter stop darker: sky brightness %s  %s" % (
            "%+.3f" % sb if sb is not None else "not compared", "ok" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
