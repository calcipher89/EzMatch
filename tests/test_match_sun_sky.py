"""Round trips for 'match sky' and 'match sun glow' without Nuke.

Stand-ins: a synthetic sky whose colour and glow answer EzAtmosScatter's Easy sliders, and a
Python copy of EzSunGlow's graph (soft-knee bright pass, two blurs, added back) on a linear
render of test_match_roundtrip.py's landscape. The reference is rendered with known slider
values, the comp starts from the defaults, and the solver must find its way back.

    python3 tests/test_match_sun_sky.py

Pass: each case's rms of zone log ratios ends under 0.05 (5%) in at most 20 renders (the sky
solved as the node solves it: exposure and warmth first, then all six); and with a reference that
has glow and grey low haze the sliders can't make (another tool's), sky exposure keeps its sign
(the case-B failure: -0.39 found as +0.25). How far exposure and warmth land from the truth there
is printed, not judged: grey haze and warmth both raise R/B away from the sun, so this stand-in
can't pin them.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
import test_match_roundtrip as RT  # noqa: E402

W, H, SKY = RT.W, RT.H, RT.SKY
SUN_X, SUN_Y = RT.SUN_X, RT.SUN_Y


def srgb(v):
    return RT.srgb(v)


# ----------------------------------------------------------------------------- sky stand-in
SKY_START = {"easy_exposure": 0.0, "easy_sky": 1.0, "easy_haze": 1.0, "easy_warmth": 0.0,
             "easy_glow": 1.0, "easy_halo": 0.0}


def render_sky(s, extra=False):
    """Rayleigh-ish blue that deepens with height, a white haze that fills the low sky, a sun
    glow lobe (width from glow, a wide share from halo), all times exposure; the land is fixed.
    extra: a tight warm glow round the sun and some grey low haze that no slider makes (as an
    EzSunGlow or EzDepthHaze the comp doesn't have yet would add)."""
    e = 2.0 ** s["easy_exposure"]
    air, haze, w = s["easy_sky"], s["easy_haze"], s["easy_warmth"]
    g = 0.04 * s["easy_glow"]
    px = []
    for row in range(H):
        for x in range(W):
            u, v = x / float(W), row / float(H)
            if row < SKY:
                t = (SKY - row) / float(SKY)                 # 0 at the horizon, 1 at the top
                # More air: brighter, and whiter (red catches up as blue saturates), so 'sky' isn't
                # just a gain that exposure could stand in for.
                blue = tuple(b0 * (1 - math.exp(-air * k)) / (1 - math.exp(-k)) for b0, k in
                             zip((0.10 + 0.05 * t, 0.22 + 0.12 * t, 0.45 + 0.25 * t), (0.3, 0.7, 1.6)))
                low = math.exp(-3.0 * t)
                d2 = (u - SUN_X) ** 2 + (v - SUN_Y) ** 2
                lobe = (1 - s["easy_halo"]) * math.exp(-d2 / g) + s["easy_halo"] * math.exp(-d2 / (6 * g))
                sun = 0.8 * haze * lobe + (6.0 if d2 < 0.0004 else 0.0)
                tint = (1 + 0.5 * w, 1 + 0.08 * w, 1 - 0.5 * w)
                c = tuple(e * (b + 0.35 * haze * low + sun * tt) for b, tt in zip(blue, tint))
                if extra:
                    c = tuple(ch + e * (0.06 * low + 0.9 * math.exp(-d2 / 0.006) * k)
                              for ch, k in zip(c, (1.0, 0.8, 0.55)))
            else:
                c = (0.12, 0.13, 0.15)
            px.append(tuple(srgb(ch) for ch in c))
    return L.Image(W, H, px)


# ----------------------------------------------------------------------------- glow stand-in
GLOW_START = {"core": 0.0, "core_size": 1.5, "bloom": 0.0, "bloom_size": 8.0}
_LIN = None


def linear_scene():
    global _LIN
    if _LIN is None:
        keep = RT.srgb
        RT.srgb = lambda v: v
        try:
            _LIN = RT.render({"easy_haze": 1.0, "easy_exposure": 0.0, "easy_warmth": 0.0, "easy_glow": 1.0}).px
        finally:
            RT.srgb = keep
    return _LIN


def _box(ch, r, w, h):
    """Three box passes ~ a gaussian of sigma about r, separably."""
    r = max(1, int(round(r)))
    for _ in range(3):
        for horiz in (True, False):
            out = [0.0] * len(ch)
            n, m = (w, h) if horiz else (h, w)
            for j in range(m):
                idx = [(j * w + i) if horiz else (i * w + j) for i in range(n)]
                pre = [0.0]
                for k in idx:
                    pre.append(pre[-1] + ch[k])
                for i in range(n):
                    a, b = max(0, i - r), min(n, i + r + 1)
                    out[idx[i]] = (pre[b] - pre[a]) / float(b - a)
            ch = out
    return ch


def render_glow(s, threshold=1.0, softness=0.5):
    src = linear_scene()
    lo = threshold * (1 - softness)
    bright = []
    for c in src:
        lum = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        u = min(max((lum - lo) / max(threshold - lo, 1e-6), 0.0), 1.0)
        bright.append(tuple(v * u * u * (3 - 2 * u) for v in c))
    out = [list(c) for c in src]
    for amt, size in ((s["core"], s["core_size"]), (s["bloom"], s["bloom_size"])):
        if amt <= 0:
            continue
        sigma = size / 100.0 * W / 2.0
        for i in range(3):
            b = _box([c[i] for c in bright], sigma / 1.7, W, H)
            for k in range(len(out)):
                out[k][i] += amt * b[k]
    return L.Image(W, H, [tuple(srgb(v) for v in c) for c in out])


def describe(img):
    sky = L.skyline_from_line(img, SKY, SKY)
    return L.analyse(img, sky=sky, sun=L.sun_at(SUN_X, SUN_Y))["desc"]


def run(render, start, truth, sliders, keys, ref_render=None):
    ref = describe((ref_render or render)(truth))
    state = dict(start)

    def set_and_measure(values):
        if values:
            state.update(values)
        return describe(render(state))

    if sliders is L.SKY_SLIDERS:   # as the node's match sky does it
        return L.solve_staged(ref, sliders, keys, lambda k: state[k], set_and_measure, first=L.SKY_FIRST,
                              max_renders=20, prior=L.SKY_PRIOR[0], prior_end=L.SKY_PRIOR[1])
    return L.solve_joint(ref, sliders, keys, lambda k: state[k], set_and_measure, max_renders=20)


def main():
    ok = True
    for label, render, start, sliders, keys, cases in (
            ("match sky", render_sky, SKY_START, L.SKY_SLIDERS, L.SKY_RESIDUALS,
             [{"easy_exposure": 0.5, "easy_sky": 0.7, "easy_haze": 1.6, "easy_warmth": 0.4, "easy_glow": 1.8, "easy_halo": 0.3},
              {"easy_exposure": -0.4, "easy_sky": 1.4, "easy_haze": 0.6, "easy_warmth": -0.3, "easy_glow": 0.7, "easy_halo": 0.0}]),
            ("match sun glow", render_glow, GLOW_START, L.GLOW_SLIDERS, L.GLOW_RESIDUALS,
             [{"core": 0.6, "core_size": 1.5, "bloom": 0.4, "bloom_size": 12.0},
              {"core": 0.0, "core_size": 1.5, "bloom": 0.8, "bloom_size": 6.0}])):
        print(label + " (truth -> found; rms before -> after; renders)")
        for truth in cases:
            rows, _, sm = run(render, start, truth, sliders, keys)
            good = sm["rms after"] < 0.05 and sm["renders"] <= 20
            ok &= good
            print("  " + "  ".join("%s %.2f->%.2f" % (n.replace("easy_", ""), truth[n], b) for n, a, b in rows) +
                  "   rms %.3f -> %.3f  %d renders  %s" % (sm["rms before"], sm["rms after"], sm["renders"],
                                                          "PASS" if good else "FAIL"))
    print("match sky, the reference has glow and low haze no slider makes (truth -> found)")
    for truth in ({"easy_exposure": 0.3, "easy_sky": 0.8, "easy_haze": 1.3, "easy_warmth": 0.3, "easy_glow": 1.2, "easy_halo": 0.2},
                  {"easy_exposure": -0.4, "easy_sky": 1.4, "easy_haze": 0.6, "easy_warmth": -0.3, "easy_glow": 0.7, "easy_halo": 0.0}):
        rows, _, sm = run(render_sky, SKY_START, truth, L.SKY_SLIDERS, L.SKY_RESIDUALS,
                          ref_render=lambda s_: render_sky(s_, extra=True))
        found = dict((n, b) for n, a, b in rows)
        good = found["easy_exposure"] * truth["easy_exposure"] > 0 and sm["renders"] <= 20
        ok &= good
        print("  exposure %.2f->%.2f  warmth %.2f->%.2f   rms %.3f -> %.3f  %d renders  %s"
              % (truth["easy_exposure"], found["easy_exposure"], truth["easy_warmth"], found["easy_warmth"],
                 sm["rms before"], sm["rms after"], sm["renders"], "PASS" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
