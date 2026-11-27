"""Match all's first stage: sky and haze solved together, on a stand-in where they are coupled.

    python3 tests/test_match_base.py

The stand-in: test_match_sun_sky.py's sky (EzAtmosScatter's six Easy sliders) over
test_match_roundtrip.py's hazed land (EzDepthHaze's four), coupled both ways as in the ezTools
chain: the depth haze veils the sky too (EzDepthHaze's sky handling), and the haze is lit by the
atmos, so the sky's exposure and warmth colour it. The reference is made with sky exposure 0.25,
warmth -0.15, haze 1.4, haze warmth +0.15 (acceptance 1's truth); the comp starts neutral.

Pass:
- sky then haze, one after the other, is shown for comparison (not judged);
- the base stage (the four together) then the rest of each brings the picture within 3%, and each
  of the four the picture pins (L.pinned_sliders at the truth) within its tolerance: sky exposure
  and warmth and haze warmth 0.1, haze amount 15%;
- running it again from there moves no slider over 0.05.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
import test_match_roundtrip as RT  # noqa: E402
import test_match_sun_sky as S  # noqa: E402

W, H, SKY = RT.W, RT.H, RT.SKY
SKY_N = [s_[0] for s_ in L.SKY_SLIDERS]
HAZE_N = [s_[0] for s_ in L.HAZE_SLIDERS]
START = dict([("sky." + k, v) for k, v in S.SKY_START.items()] +
             [("haze.easy_haze", 1.0), ("haze.easy_exposure", 0.0), ("haze.easy_warmth", 0.0), ("haze.easy_glow", 1.0)])
TRUTH = dict(START, **{"sky.easy_exposure": 0.25, "sky.easy_warmth": -0.15, "haze.easy_haze": 1.4,
                       "haze.easy_warmth": 0.15})
_CACHE = {}
DECK = [False]   # cloud hides the low and mid sky away from the sun (both sides)
HIDDEN = ("sky low away", "sky mid away")


def render(st):
    key = tuple(sorted(st.items()))
    if key in _CACHE:
        return _CACHE[key]
    sky_s = dict((k[4:], v) for k, v in st.items() if k.startswith("sky."))
    sky_img = S.render_sky(sky_s)
    haze, hexp, hwarm, hglow = (st["haze.easy_haze"], st["haze.easy_exposure"], st["haze.easy_warmth"],
                                st["haze.easy_glow"])
    # The atmos light the haze is lit by: the sky's exposure and warmth.
    e_sky = 2.0 ** sky_s["easy_exposure"]
    w_sky = sky_s["easy_warmth"]
    light = (e_sky * (1 + 0.5 * w_sky), e_sky * (1 + 0.08 * w_sky), e_sky * (1 - 0.5 * w_sky))
    hc = tuple(a * b * 2.0 ** hexp for a, b in zip(
        (0.80 * (1 + 0.6 * hwarm), 0.62 * (1 + 0.1 * hwarm), 0.48 * (1 - 0.6 * hwarm)), light))
    veil = 0.35 * (1 - math.exp(-0.25 * haze))     # the depth haze over the sky
    px = []
    for row in range(H):
        for x in range(W):
            u = x / float(W)
            if row < SKY:
                c = tuple(L._lin(v) for v in sky_img.px[row * W + x])
                low = math.exp(-3.0 * (SKY - row) / float(SKY))
                v = veil * (0.4 + 0.6 * low)
                c = tuple(a * (1 - v) + b * v for a, b in zip(c, hc))
            else:
                k = row - SKY + 1.0
                dist = 40.0 / k
                ridge = 0.5 + 0.5 * math.sin(x * 0.37 + 3 * math.sin(k * 0.21)) * math.sin(k * 0.9)
                land = (0.10 + 0.25 * ridge, 0.11 + 0.25 * ridge, 0.14 + 0.28 * ridge)
                T = math.exp(-0.08 * haze * dist)
                toward = math.exp(-((u - S.SUN_X) / 0.18) ** 2)
                g = 1.0 + 0.9 * hglow ** 1.5 * toward
                c = tuple(l * T + h * g * (1 - T) for l, h in zip(land, hc))
            px.append(tuple(RT.srgb(v) for v in c))
    img = L.Image(W, H, px)
    _CACHE[key] = img
    return img


def describe(st):
    img = render(st)
    sky = L.skyline_from_line(img, SKY, SKY)
    d = L.analyse(img, sky=sky, sun=L.sun_at(S.SUN_X, S.SUN_Y), detail=False)["desc"]
    if DECK[0]:
        # As describe() reads zones a deck hides (under CLEAR_ANCHOR_SHARE / CLEAR_MIN_SHARE
        # clear): not compared. The anchor and 'sky brightness' are then read off what's left.
        d = dict((k, v) for k, v in d.items() if not any(k.startswith(z) for z in HIDDEN))
        d["sky brightness"] = float("nan")
        for k in list(d):
            if k.endswith(" L/sky") and not k.startswith("cloud"):
                d[k] = float("nan")
    return d


def prefixed(kind, table):
    return [(kind + "." + s_[0],) + tuple(s_[1:]) for s_ in table]


def solve(ref, state, sliders, keys, **kw):
    def sm(values):
        if values:
            state.update(values)
        return describe(state)
    return L.solve_staged(ref, sliders, keys, lambda k: state[k], sm, **kw)


def rms(ref, state):
    r = [x for x in L.residuals(ref, describe(state), list(L.SKY_RESIDUALS) + list(L.HAZE_RESIDUALS))
         if x is not None]
    return (sum(x * x for x in r) / max(len(r), 1)) ** 0.5


def flow_base(ref, state):
    solve(ref, state, L.base_sliders(), L.BASE_RESIDUALS, max_renders=12, prior=L.BASE_PRIOR[0],
          prior_end=L.BASE_PRIOR[1])
    solve(ref, state, prefixed("sky", L.SKY_SLIDERS), L.SKY_RESIDUALS, max_renders=10, prior=L.SKY_PRIOR[0],
          prior_end=L.SKY_PRIOR[1], hold=("sky.easy_exposure", "sky.easy_warmth"))
    solve(ref, state, prefixed("haze", L.HAZE_SLIDERS), L.HAZE_RESIDUALS, max_renders=8, prior=L.SKY_PRIOR[0],
          prior_end=L.SKY_PRIOR[1], hold=("haze.easy_haze", "haze.easy_warmth"))


def show(label, state):
    return "  ".join("%s %.2f/%.2f" % (k.replace("easy_", ""), TRUTH[k], state[k]) for k in
                     ("sky.easy_exposure", "sky.easy_warmth", "haze.easy_haze", "haze.easy_warmth"))


def main():
    ok = True
    ref = describe(TRUTH)
    tol = {"sky.easy_exposure": (0.1, "lin"), "sky.easy_warmth": (0.1, "lin"), "haze.easy_haze": (0.15, "log"),
           "haze.easy_warmth": (0.1, "lin")}
    st = dict(TRUTH)

    def sm(values):
        st.update(values)
        return describe(st)
    pin = L.pinned_sliders(ref, list(L.SKY_RESIDUALS) + list(L.HAZE_RESIDUALS), dict(TRUTH), sm, tol)
    print("pinned at the truth (unexplained rms, pinned at 0.02): " +
          "  ".join("%s %.3f" % (k.replace("easy_", ""), v) for k, v in pin.items()))
    seq = dict(START)
    solve(ref, seq, prefixed("sky", L.SKY_SLIDERS), L.SKY_RESIDUALS, max_renders=20,
          first=[(tuple("sky." + n for n in f[0]), f[1], f[2]) for f in L.SKY_FIRST],
          prior=L.SKY_PRIOR[0], prior_end=L.SKY_PRIOR[1])
    solve(ref, seq, prefixed("haze", L.HAZE_SLIDERS), L.HAZE_RESIDUALS, max_renders=20)
    print("sky then haze (shown, not judged): %s  rms %.3f" % (show("seq", seq), rms(ref, seq)))
    base = dict(START)
    flow_base(ref, base)
    m = rms(ref, base)
    off = {"sky.easy_exposure": abs(base["sky.easy_exposure"] - TRUTH["sky.easy_exposure"]) / 0.1,
           "sky.easy_warmth": abs(base["sky.easy_warmth"] - TRUTH["sky.easy_warmth"]) / 0.1,
           "haze.easy_haze": abs(base["haze.easy_haze"] / TRUTH["haze.easy_haze"] - 1) / 0.15,
           "haze.easy_warmth": abs(base["haze.easy_warmth"] - TRUTH["haze.easy_warmth"]) / 0.1}
    near = all(off[k] <= 1 for k in off if pin[k] >= 0.02)
    good = near and m <= 0.03
    ok &= good
    print("base stage, then the rest:          %s  rms %.3f  %s" % (show("base", base), m, "PASS" if good else "FAIL"))
    again = dict(base)
    flow_base(ref, again)
    move = max(abs(again[k] - base[k]) for k in base)
    good = move <= 0.05
    ok &= good
    print("again from there: largest slider move %.3f  %s" % (move, "PASS" if good else "FAIL"))
    # Cloud hides the low and mid sky away from the sun (their keys gone, L/sky and sky brightness
    # unreadable as stored): the base runs on the 'horizon away' anchor (match all's guard), and
    # still finds the four sliders the picture pins there.
    DECK[0] = True
    ref = describe(TRUTH)
    seen = L.base_sky_keys(ref)
    print("deck over the away sky: anchor %s, base sky keys %s" % (L.common_anchor(ref, ref), seen))
    good = seen is not None
    if good:
        st.clear()
        st.update(TRUTH)
        pin = L.pinned_sliders(ref, list(L.BASE_RESIDUALS), dict(TRUTH), sm, tol)
        base = dict(START)
        flow_base(ref, base)
        off = {"sky.easy_exposure": abs(base["sky.easy_exposure"] - TRUTH["sky.easy_exposure"]) / 0.1,
               "sky.easy_warmth": abs(base["sky.easy_warmth"] - TRUTH["sky.easy_warmth"]) / 0.1,
               "haze.easy_haze": abs(base["haze.easy_haze"] / TRUTH["haze.easy_haze"] - 1) / 0.15,
               "haze.easy_warmth": abs(base["haze.easy_warmth"] - TRUTH["haze.easy_warmth"]) / 0.1}
        good = all(off[k] <= 1 for k in off if pin[k] >= 0.02)
        print("  pinned: " + "  ".join("%s %.3f" % (k.replace("easy_", ""), v) for k, v in pin.items()))
        again = dict(base)
        flow_base(ref, again)
        move = max(abs(again[k] - base[k]) for k in base)
        good &= move <= 0.05
        print("  base on the fallback anchor: %s  rms %.3f  again moves %.3f" % (show("deck", base), rms(ref, base), move))
    ok &= good
    print("  %s" % ("PASS" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
