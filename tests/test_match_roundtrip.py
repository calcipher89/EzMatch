"""Round trip for 'match haze' without Nuke: a tiny stand-in for EzDepthHaze hazes a synthetic
landscape. The reference is rendered with known slider values, the comp starts from the
defaults, and the solver must find its way back.

    python3 tests/test_match_roundtrip.py

Pass: the zones' log ratios come back to an rms under 0.05 (5%) in at most 31 renders, for several
known slider sets; and a reference the haze sliders can't reach leaves the sliders sensible and
the error no worse. 'sliders close' (informational) says whether the solver also found the
slider values the reference was made with.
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


def run_case(truth, start=None, ref_img=None, quiet=True):
    ref = describe(ref_img or render(truth))
    state = dict(start or {"easy_haze": 1.0, "easy_exposure": 0.0, "easy_warmth": 0.0, "easy_glow": 1.0})

    def set_and_measure(values):
        if values:
            state.update(values)
        return describe(render(state))

    return L.solve_joint(ref, L.HAZE_SLIDERS, L.HAZE_RESIDUALS, lambda k: state[k], set_and_measure,
                         log=None if quiet else print)


def why_cases():
    """The solver says why it stopped: on toy responses, one per reason."""
    good = True

    def solve(resp, ref, keys=("k",), sliders=(("a", "lin", -0.5, 0.5, 0.05, 0.3),), **kw):
        st = dict((s_[0], 0.0) for s_ in sliders)

        def sm(v):
            if v:
                st.update(v)
            return resp(st)
        return L.solve_joint(ref, list(sliders), list(keys), lambda n: st[n], sm, **kw)[2]["why"]

    for label, why, want in (
            ("converged", solve(lambda s: {"k": 1.0 + s["a"]}, {"k": 1.2}), "converged"),
            ("at a limit", solve(lambda s: {"k": 1.0 + s["a"]}, {"k": 2.0}), "at a limit"),
            ("no response", solve(lambda s: {"k": 1.0}, {"k": 2.0}), "no response"),
            ("no keys", solve(lambda s: {"k": float("nan")}, {"k": 2.0}), "no keys"),
            ("budget", solve(lambda s: {"k": 1.0 + 0.3 * s["a"] ** 3 + 0.05 * s["a"]}, {"k": 1.03}, tol=1e-9,
                             stop=lambda: True), "budget")):
        hit = why.startswith(want)
        good &= hit
        print("  why it stopped: %-12s -> %-28s %s" % (label, why, "PASS" if hit else "FAIL"))
    return good


def main():
    ok = True
    cases = [{"easy_haze": 1.8, "easy_exposure": 0.4, "easy_warmth": 0.3, "easy_glow": 1.5},
             {"easy_haze": 0.5, "easy_exposure": -0.6, "easy_warmth": -0.4, "easy_glow": 0.7},
             {"easy_haze": 3.0, "easy_exposure": 0.8, "easy_warmth": 0.6, "easy_glow": 2.2},
             {"easy_haze": 1.5, "easy_exposure": 0.3, "easy_warmth": 0.3, "easy_glow": 1.3}]
    print("round trips (truth -> found; rms of zone log ratios before -> after; renders)")
    for truth in cases:
        rows, comp, sm = run_case(truth)
        close = all(abs((math.log(b) - math.log(truth[n])) if n in ("easy_haze", "easy_glow") else b - truth[n])
                    < (0.15 if n in ("easy_haze", "easy_glow") else 0.12) for n, a, b in rows)
        good = sm["rms after"] < 0.05 and sm["renders"] <= 31
        ok &= good
        print("  " + "  ".join("%s %.2f->%.2f" % (n[5:], truth[n], b) for n, a, b in rows) +
              "   rms %.3f -> %.3f  %d renders  sliders %s  %s" % (
                  sm["rms before"], sm["rms after"], sm["renders"], "close" if close else "OFF",
                  "PASS" if good else "FAIL"))

    # A reference the haze sliders can't reach (different land and sky): the sliders must stay
    # sensible and the error must not get worse.
    global render
    plain = render

    def other(s):
        img = plain(s)
        px = [(c[0] * 0.8, c[1] * 0.95, min(1.0, c[2] * 1.2)) for c in img.px]
        return L.Image(img.w, img.h, px)
    rows, comp, sm = run_case(None, ref_img=other({"easy_haze": 1.2, "easy_exposure": 0.0, "easy_warmth": 0.0, "easy_glow": 1.0}))
    sane = all(abs(math.log(b)) < 1.0 if n in ("easy_haze", "easy_glow") else abs(b) <= 1.0 for n, a, b in rows)
    good = sane and sm["rms after"] <= sm["rms before"]
    ok &= good
    print("unreachable reference: " + "  ".join("%s %.2f" % (n[5:], b) for n, a, b in rows) +
          "   rms %.3f -> %.3f  %s" % (sm["rms before"], sm["rms after"], "PASS" if good else "FAIL"))
    ok &= why_cases()
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
