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


def run_case(truth, start=None, ref_img=None, quiet=True, settled=None):
    ref = describe(ref_img or render(truth))
    state = dict(start or {"easy_haze": 1.0, "easy_exposure": 0.0, "easy_warmth": 0.0, "easy_glow": 1.0})

    def set_and_measure(values):
        if values:
            state.update(values)
        return describe(render(state))

    if settled:
        # As the match buttons run it: a comp already within SETTLED isn't matched again.
        return L.solve_staged(ref, L.HAZE_SLIDERS, L.HAZE_RESIDUALS, lambda k: state[k], set_and_measure,
                              settled=settled, log=None if quiet else print)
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
            ("budget", solve(lambda s: {"k": 1.0 + 0.3 * s["a"] ** 3 + 0.3 * s["a"]}, {"k": 1.03}, tol=1e-9,
                             stop=lambda: True), "budget")):
        hit = why.startswith(want)
        good &= hit
        print("  why it stopped: %-12s -> %-28s %s" % (label, why, "PASS" if hit else "FAIL"))
    return good


def hygiene_cases():
    """r9 step 1: a key a try loses isn't a match; a near-flat noisy slope gets no full step."""
    import random
    good = True
    sl = [("a", "lin", -1.0, 1.0, 0.05, 0.3)]

    def solve(resp, ref, keys):
        st = {"a": 0.0}

        def sm(v):
            if v:
                st.update(v)
            return resp(st)
        rows, comp, sm_ = L.solve_joint(ref, sl, list(keys), lambda n: st[n], sm, max_renders=20)
        return st["a"], sm_

    # (a) k1 wants a = 0.4, but past a = 0.2 cloud hides k2's zone (still far off).
    a, sm = solve(lambda s: {"k1": 1.0 + s["a"], "k2": 1.0 if s["a"] <= 0.2 else float("nan")},
                  {"k1": 1.4, "k2": 1.5}, ("k1", "k2"))
    hit = a <= 0.21 or "k2" in sm.get("lost", [])
    good &= hit
    print("  a lost key isn't a match: a %.2f, lost %s  %s" % (a, sm.get("lost"), "PASS" if hit else "FAIL"))
    # (b) slope 0.005 per unit with render noise of +-0.5% (a difference of two renders stays
    # under FREEZE_MOVE; larger noise needs repeated renders to tell from a slope): stays put.
    rnd = random.Random(7)
    a, sm = solve(lambda s: {"k": (1.0 + 0.005 * s["a"]) * (1 + rnd.uniform(-0.005, 0.005))}, {"k": 1.1}, ("k",))
    hit = abs(a) <= 0.05
    good &= hit
    print("  flat noisy slope, no full step: a %.2f (%s)  %s" % (a, sm["why"], "PASS" if hit else "FAIL"))
    # (c) guard keys: k1 wants a = 0.4, but past a = 0.2 two sky keys vanish; guarded, the
    # search stays where they're still compared (and says why if it got there).
    st = {"a": 0.0}

    def resp(s_):
        hid = s_["a"] > 0.2
        return {"k1": 1.0 + s_["a"], "s1": float("nan") if hid else 1.0, "s2": float("nan") if hid else 1.0}

    def sm(v):
        if v:
            st.update(v)
        return resp(st)
    L.solve_joint({"k1": 1.4, "s1": 1.0, "s2": 1.0}, sl, ["k1"], lambda n: st[n], sm, max_renders=20,
                  guard_keys=["s1", "s2"])
    hit = st["a"] <= 0.21
    good &= hit
    print("  a step that would hide sky is refused: a %.2f  %s" % (st["a"], "PASS" if hit else "FAIL"))
    return good


def budget_cases():
    """r12 1a: a step ends inside its budget (stop() read before each probe, afford() before the
    first); r12 1d: want=True solves on keys the comp hides until a try shows them."""
    good = True
    names = ["s%d" % i for i in range(6)]
    sl = [(n, "lin", -1.0, 1.0, 0.1, 0.3) for n in names]
    ref = dict(("k%d" % i, 1.5) for i in range(6))
    for label, budget in (("no room for the probes", 25.0), ("stop fires mid-probes", 30.0)):
        clock = [0.0]
        st = dict((n, 0.0) for n in names)

        def sm(v):
            if v:
                st.update(v)
            clock[0] += 5.8
            return dict(("k%d" % i, 1.0 + st[names[i]]) for i in range(6))
        try_time = 5.8
        stop = lambda: clock[0] + 2 * try_time > budget
        afford = (lambda k_: clock[0] + k_ * try_time <= budget) if label.startswith("no room") else None
        rows, _, smy = L.solve_joint(ref, sl, sorted(ref), lambda n: st[n], sm, max_renders=20,
                                     stop=stop, afford=afford)
        moved = any(abs(b - a) > 1e-9 for _, a, b in rows)
        hit = clock[0] <= budget + try_time and smy["why"] == "budget" and not moved
        good &= hit
        print("  %s: %.1f s on a %.0f s budget, why %s, moved %s  %s"
              % (label, clock[0], budget, smy["why"], moved, "PASS" if hit else "FAIL"))
    # Hidden keys: k1 wants a = -0.2; the sky keys s1, s2 only show past a = 0.05 (where they read
    # 1.0 as in the reference). want=False ignores them; want=True moves to show them.
    sl1 = [("a", "lin", -1.0, 1.0, 0.1, 0.3)]
    for want in (False, True):
        st = {"a": 0.0}

        def sm(v):
            if v:
                st.update(v)
            shown = st["a"] > 0.05
            return {"k1": 1.0 + st["a"], "s1": 1.0 if shown else float("nan"), "s2": 1.0 if shown else float("nan")}
        L.solve_joint({"k1": 0.8, "s1": 1.0, "s2": 1.0}, sl1, ["k1", "s1", "s2"], lambda n: st[n], sm,
                      max_renders=20, want=want)
        hit = (st["a"] > 0.05) if want else (st["a"] <= 0.05)
        good &= hit
        print("  hidden keys, want=%s: a %.2f  %s" % (want, st["a"], "PASS" if hit else "FAIL"))
    # D-like: every key shown, want on or off: the same answer.
    res = []
    for want in (False, True):
        st = {"a": 0.0}

        def sm(v):
            if v:
                st.update(v)
            return {"k1": 1.0 + st["a"], "k2": 1.0 + 0.5 * st["a"]}
        L.solve_joint({"k1": 1.3, "k2": 1.1}, sl1, ["k1", "k2"], lambda n: st[n], sm, max_renders=20, want=want)
        res.append(st["a"])
    hit = abs(res[0] - res[1]) < 1e-12
    good &= hit
    print("  every key shown: want on = off (%.4f, %.4f)  %s" % (res[0], res[1], "PASS" if hit else "FAIL"))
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
        found = dict((n, b) for n, a, b in rows)
        rows2, _, _ = run_case(truth, start=found, settled=L.SETTLED)
        moved = max(abs((math.log(b) - math.log(a)) if n in ("easy_haze", "easy_glow") else b - a) for n, a, b in rows2)
        close = all(abs((math.log(b) - math.log(truth[n])) if n in ("easy_haze", "easy_glow") else b - truth[n])
                    < (0.15 if n in ("easy_haze", "easy_glow") else 0.12) for n, a, b in rows)
        good = sm["rms after"] < 0.05 and sm["renders"] <= 31 and moved <= 0.05
        ok &= good
        print("  " + "  ".join("%s %.2f->%.2f" % (n[5:], truth[n], b) for n, a, b in rows) +
              "   rms %.3f -> %.3f  %d renders  sliders %s  again moves %.3f  %s" % (
                  sm["rms before"], sm["rms after"], sm["renders"], "close" if close else "OFF", moved,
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
    ok &= hygiene_cases()
    ok &= budget_cases()
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
