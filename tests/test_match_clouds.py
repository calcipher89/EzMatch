"""Round trip for 'match clouds' without Nuke, and checks of the cloud statistics.

Stand-in: a clear sky (blue deepening with height, a glow round the sun) with clouds made from
a fixed value-noise field, answering EzCloudGen's Easy sliders the way the real ones lean:
cover moves the threshold, softness widens the edges and thins the density, underside darkens
the shaded side, lit brightens the sunlit side. The reference is rendered with known slider
values, the comp starts from neutral, and the solver must find its way back.

    python3 tests/test_match_clouds.py

Pass:
- a clear sky reads under 4% cover; the stand-in's cover follows the slider (monotone);
- the statistics barely move with exposure (-1 vs -2 stops, nothing clipped: cover within 0.02,
  ratios within 5%);
- each round trip ends with rms of the cloud log ratios under 0.05 in at most 36 renders.
"""
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402

W, H, SKY = 240, 135, 90
SUN_X, SUN_Y = 0.70, 0.30
START = {"easy_cover": 0.0, "easy_softness": 0.0, "easy_underside": 0.0, "easy_lit": 0.0}


def srgb(v):
    v = max(v, 0.0)
    return min(1.0, 1.055 * v ** (1 / 2.4) - 0.055 if v > 0.0031308 else 12.92 * v)


def _noise(seed, cells):
    rnd = random.Random(seed)
    gw, gh = cells + 2, int(cells * H / float(W)) + 3
    g = [[rnd.random() for _ in range(gw)] for _ in range(gh)]

    def at(u, v):
        x, y = u * cells, v * cells
        i, j = int(x), int(y)
        fx, fy = x - i, y - j
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        a = g[j][i] + (g[j][i + 1] - g[j][i]) * fx
        b = g[j + 1][i] + (g[j + 1][i + 1] - g[j + 1][i]) * fx
        return a + (b - a) * fy
    return at


_FIELD = None


def field():
    """Cloud noise (fbm, 0..1) and a 'facing the sun' share per pixel, fixed for every render."""
    global _FIELD
    if _FIELD is None:
        octs = [(_noise(1 + o, 6 * 2 ** o), 0.5 ** o) for o in range(4)]
        face = _noise(11, 10)
        norm = sum(a for _, a in octs)
        n, f = [], []
        for row in range(H):
            for x in range(W):
                u, v = x / float(W), row / float(W)
                n.append(sum(fn(u, v) * a for fn, a in octs) / norm)
                f.append(min(1.0, max(0.0, 3.0 * face(u, v) - 1.0)))
        _FIELD = (n, f)
    return _FIELD


def render(s, exposure=0.0, clouds=True):
    n, f = field()
    e = 2.0 ** exposure
    cov = 0.35 + 0.5 * s["easy_cover"]
    thr = 0.5 + 0.18 * (0.5 - cov) / 0.5        # the fbm sits mostly in 0.32..0.68
    soft = max(-1.0, min(1.0, s["easy_softness"]))
    u_ = max(-1.0, min(1.0, s["easy_underside"]))
    edge = 0.03 * 4.0 ** soft
    dens_k = 10.0 * 2.0 ** -soft
    lit = 0.9 * 2.0 ** s["easy_lit"]
    dark = 0.22 * 2.0 ** (-1.2 * u_)
    px = []
    for row in range(H):
        for x in range(W):
            i = row * W + x
            if row >= SKY:
                c = (0.08, 0.09, 0.10)
            else:
                t = (SKY - row) / float(SKY)
                d2 = (x / float(W) - SUN_X) ** 2 + ((row - SUN_Y * H) / float(W)) ** 2
                glow = 0.6 * math.exp(-d2 / 0.01) + (5.0 if d2 < 0.0003 else 0.0)
                c = [0.20 + 0.05 * t + glow, 0.32 + 0.10 * t + 0.9 * glow, 0.60 + 0.20 * t + 0.8 * glow]
                if clouds:
                    z = (n[i] - thr) / edge
                    dens = 0.0 if z < -1 else 1.0 if z > 1 else 0.5 + 0.75 * z - 0.25 * z ** 3
                    a = 1.0 - math.exp(-dens_k * dens * max(n[i] - thr + edge, 0.0) * 4)
                    sh = [dark * k * (1 - f[i]) + lit * kk * f[i]
                          for k, kk in zip((0.75, 0.8, 0.95), (1.0, 0.93, 0.82))]
                    c = [b * (1 - a) + cc * a for b, cc in zip(c, sh)]
            px.append(tuple(srgb(e * ch) for ch in c))
    return L.Image(W, H, px)


def describe(img):
    sky = L.skyline_from_line(img, SKY, SKY)
    return L.analyse(img, sky=sky, sun=L.sun_at(SUN_X, SUN_Y))["desc"]


def run(truth):
    ref = describe(render(truth))
    state = dict(START)

    def set_and_measure(values):
        if values:
            state.update(values)
        return describe(render(state))

    return L.solve_staged(ref, L.CLOUD_SLIDERS, L.CLOUD_RESIDUALS, lambda k: state[k], set_and_measure,
                          first=L.CLOUD_FIRST,
                         prior=L.CLOUD_PRIOR[0], prior_end=L.CLOUD_PRIOR[1])


def main():
    ok = True
    clear = describe(render(START, clouds=False))["cloud cover"]
    good = clear < 0.04
    ok &= good
    print("clear sky cover %.3f  %s" % (clear, "PASS" if good else "FAIL"))

    covers = []
    for c in (-0.6, -0.3, 0.0, 0.3, 0.6):
        covers.append(describe(render(dict(START, easy_cover=c)))["cloud cover"])
    good = all(b > a for a, b in zip(covers, covers[1:]))
    ok &= good
    print("cover at easy_cover -.6..+.6: " + " ".join("%.3f" % v for v in covers) + ("  PASS" if good else "  FAIL"))

    for name in ("easy_softness", "easy_underside", "easy_lit"):
        row = []
        for v in (-0.6, 0.0, 0.6):
            d = describe(render(dict(START, **{name: v})))
            row.append("%s %.3f/%.3f/%.3f/%.3f" % (v, d["cloud cover"], d["cloud dark L/sky"], d["cloud lit L/sky"],
                                                   d["cloud thin share"]))
        print("%s (cover/dark/lit/thin): %s" % (name, "   ".join(row)))

    a, b = describe(render(START, exposure=-1.0)), describe(render(START, exposure=-2.0))
    worst = []
    for k in ("cloud cover", "cloud dark L/sky", "cloud lit L/sky", "cloud thin share", "cloud dark R/B", "cloud lit R/B"):
        dv = abs(b[k] - a[k]) if k == "cloud cover" else abs(b[k] / a[k] - 1)
        worst.append((k, dv, 0.02 if k == "cloud cover" else 0.05))
    good = all(dv <= lim for _, dv, lim in worst)
    ok &= good
    print("exposure -1 vs -2: " + ", ".join("%s %.3f" % (k, dv) for k, dv, _ in worst) + ("  PASS" if good else "  FAIL"))

    print("match clouds (truth -> found; rms before -> after; renders)")
    for truth in ({"easy_cover": 0.25, "easy_softness": 0.5, "easy_underside": -0.4, "easy_lit": 0.6},
                  {"easy_cover": -0.2, "easy_softness": -0.4, "easy_underside": 0.6, "easy_lit": -0.5},
                  {"easy_cover": 0.4, "easy_softness": 0.0, "easy_underside": 0.3, "easy_lit": 0.0}):
        rows, _, sm = run(truth)
        good = sm["rms after"] < 0.05 and sm["renders"] <= 36
        ok &= good
        print("  " + "  ".join("%s %.2f->%.2f" % (n.replace("easy_", ""), truth[n], b_) for n, a_, b_ in rows) +
              "   rms %.3f -> %.3f  %d renders  %s" % (sm["rms before"], sm["rms after"], sm["renders"],
                                                      "PASS" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
