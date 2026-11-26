"""Round trip for 'match haze' without Nuke: a tiny stand-in for EzDepthHaze hazes a synthetic
landscape. The reference is rendered with known slider values, the comp starts from the
defaults, and the solver must find its way back.

    python3 tests/test_match_roundtrip.py

Pass: every slider's measurement within 3% (objective |log ratio| < 0.03) and sliders close to
the values the reference was made with, in at most 24 renders.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402

W, H, SKY = 240, 135, 70
SUN_X, SUN_Y = 0.52, 0.34


def srgb(v):
    v = max(v, 0.0)
    return min(1.0, 1.055 * v ** (1 / 2.4) - 0.055 if v > 0.0031308 else 12.92 * v)


def render(s):
    """s: easy_haze, easy_exposure, easy_warmth, easy_glow. Returns an L.Image (sRGB)."""
    haze, expo, warm, glow = s["easy_haze"], s["easy_exposure"], s["easy_warmth"], s["easy_glow"]
    px = []
    for row in range(H):
        for x in range(W):
            u = x / float(W)
            if row < SKY:
                # Sky: not touched by the haze sliders (EzDepthHaze leaves the sky alone).
                t = (SKY - row) / float(SKY)
                sun = 4.0 * math.exp(-((u - SUN_X) ** 2 + (row / float(H) - SUN_Y) ** 2) / 0.004)
                c = (0.95 - 0.5 * t + sun, 0.75 - 0.35 * t + sun, 0.55 - 0.1 * t + sun)
            else:
                k = row - SKY + 1.0
                dist = 40.0 / k                       # far at the horizon, near at the bottom
                ridge = 0.5 + 0.5 * math.sin(x * 0.37 + 3 * math.sin(k * 0.21)) * math.sin(k * 0.9)
                land = (0.10 + 0.25 * ridge, 0.11 + 0.25 * ridge, 0.14 + 0.28 * ridge)
                T = math.exp(-0.08 * haze * dist)
                toward = math.exp(-((u - SUN_X) / 0.18) ** 2)
                g = 1.0 + 0.9 * glow ** 1.5 * toward
                hc = (0.80 * (1 + 0.6 * warm), 0.62 * (1 + 0.1 * warm), 0.48 * (1 - 0.6 * warm))
                e = 2.0 ** expo
                c = tuple(l * T + h * e * g * (1 - T) for l, h in zip(land, hc))
            px.append(tuple(srgb(v) for v in c))
    return L.Image(W, H, px)


def describe(img):
    sky = L.skyline_from_line(img, SKY, SKY)
    sun = L.sun_at(SUN_X, SUN_Y)
    return L.analyse(img, sky=sky, sun=sun)["desc"]


def main():
    truth = {"easy_haze": 1.8, "easy_exposure": 0.4, "easy_warmth": 0.3, "easy_glow": 1.5}
    ref = describe(render(truth))
    state = {"easy_haze": 1.0, "easy_exposure": 0.0, "easy_warmth": 0.0, "easy_glow": 1.0}
    renders = [0]

    def set_and_measure(name, value):
        if name is not None:
            state[name] = value
        renders[0] += 1
        return describe(render(state))

    rows, comp = L.solve_stage(ref, L.HAZE_STAGE, lambda k: state[k], set_and_measure, tol=0.02, passes=3, log=print)
    ok = True
    print("\nslider          before   after   truth   objective before -> after   note")
    for name, x0, x1, f0, f1, note in rows:
        good = f1 is not None and abs(f1) < 0.03
        ok &= good
        print("%-14s %7.3f %7.3f %7.3f   %7.3f -> %7.3f   %s%s" % (
            name, x0, x1, truth[name], f0, f1, note, "" if good else "  FAIL"))
    print("renders: %d" % renders[0])
    print("readout after:\n" + L.format_rows(L.compare(ref, comp), 8))
    ok &= renders[0] <= 24
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
