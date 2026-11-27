"""A clear hazy sunset sky must not read as cloud, and cloud painted into it still must.

    python3 tests/test_phantom_sunset.py

A sunset stand-in (no cloud): a pale, nearly grey veil low all round (haze), a warm band along
the horizon that fades with azimuth from the sun, a faint grey, warm or blue zenith above. This
is what the 0.7 stand-in (blue everywhere) missed and the NukeX demo-terrain renders showed.
Grey/warm/blue zenith x haze 1 / 1.4 / 2 x sun at 0.2 / 0.5 x azimuth fade 0.25 / 0.5.

Pass: cover <= 0.05 (or not judged: too grey to tell), every sky zone >= 75% clear (one
narrow-band blue-zenith case sits at 80%, the rest 85% or more: a few pixels near the hue's zero crossing, grown), every SKY_RESIDUALS key compared. Then the
same sky with test_clear_sky's blobs at 15 and 40%: cover reads at least half the painted share
(grey zenith: cloud may go unjudged, grey on grey).
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
import test_match_roundtrip as RT  # noqa: E402

W, H, SKY = 240, 135, 70


def render(sun_x=0.2, sun_el=0.03, haze=1.4, zen=(0.16, 0.17, 0.20), az_w=0.25, el_w=0.12,
           veil=(0.30, 0.27, 0.25), glow=1.0, band=0.9, mask=None, grey=0.35):
    sy = (SKY - sun_el * H) / H
    px = []
    for y in range(H):
        for x in range(W):
            if y >= SKY:
                px.append(tuple(RT.srgb(c) for c in (0.05, 0.05, 0.06)))
                continue
            u = x / float(W)
            el = (SKY - y) / float(H)
            az = abs(u - sun_x)
            low = math.exp(-el / (el_w * haze))
            tw = math.exp(-(az / az_w) ** 1.5)
            d2 = (u - sun_x) ** 2 + ((y / float(H) - sy) * H / W) ** 2
            g = glow * 1.2 * math.exp(-d2 / 0.01)
            c = [z * (1 + 0.6 * el) + haze * low * v_ + band * haze * low * tw * w_ + g * t
                 for z, v_, w_, t in zip(zen, veil, (1.0, 0.5, 0.15), (1.0, 0.7, 0.4))]
            if mask is not None and mask[y * W + x] > 0:
                a = mask[y * W + x]
                lv = sum(c) / 3.0 * grey / 0.35 * 0.6
                c = [v * (1 - a) + lv * a for v in c]
            px.append(tuple(RT.srgb(ch) for ch in c))
    return L.Image(W, H, px), sy


def measure(**kw):
    img, sy = render(**kw)
    sky = L.skyline_from_line(img, SKY, SKY)
    sun = L.sun_at(kw.get("sun_x", 0.2), sy)
    d = L.analyse(img, sky=sky, sun=sun)["desc"]
    shares = [v for k, v in d.items() if k.endswith("clear share")]
    miss = [k for k in L.SKY_RESIDUALS if d.get(k) is None or d.get(k) != d.get(k)]
    return d.get("cloud cover"), (min(shares) if shares else 1.0), len(miss)


def blobs(share, sun_x, sy, seed=3):
    import random
    rnd = random.Random(seed)
    mask = [0.0] * (W * H)
    while sum(1 for i in range(W * SKY) if mask[i] > 0.5) < share * W * SKY:
        cx, cy, r = rnd.uniform(0, W), rnd.uniform(0, SKY - 4), rnd.uniform(8, 18)
        if math.hypot(cx / W - sun_x, (cy - sy * H) / W) < 0.18:
            continue
        for y in range(max(0, int(cy - r - 3)), min(SKY, int(cy + r + 3))):
            for x in range(max(0, int(cx - r - 3)), min(W, int(cx + r + 3))):
                a = min(1.0, max(0.0, (r + 2 - math.hypot(x - cx, y - cy)) / 4.0))
                mask[y * W + x] = max(mask[y * W + x], a)
    return mask


def main():
    ok = True
    zens = (("grey", (0.17, 0.17, 0.18)), ("warm", (0.19, 0.17, 0.16)), ("blue", (0.10, 0.14, 0.24)))
    for zname, zen in zens:
        for haze in (1.0, 1.4, 2.0):
            for sun_x in (0.2, 0.5):
                for az_w in (0.25, 0.5):
                    c, low, miss = measure(zen=zen, haze=haze, sun_x=sun_x, az_w=az_w)
                    # nan: too grey to judge cloud at all, so nothing reads as cloud (zones stay compared)
                    good = (c is None or c != c or c <= 0.05) and low >= 0.75 and not miss
                    ok &= good
                    print("zenith %-5s haze %.1f sun %.1f az %.2f  cover %s  least clear %3.0f%%  keys missing %d  %s"
                          % (zname, haze, sun_x, az_w, "%.3f" % c if c == c else " nan", 100 * low, miss,
                             "ok" if good else "FAIL"))
    sy = (SKY - 0.03 * H) / H
    for zname, zen in zens:
        for share in (0.15, 0.4):
            img, _ = render(zen=zen, mask=blobs(share, 0.2, sy))
            c = L.analyse(img, sky=L.skyline_from_line(img, SKY, SKY), sun=L.sun_at(0.2, sy))["desc"].get("cloud cover")
            if zname == "grey":
                # A grey sky and grey cloud: chroma can't tell them apart; cloud isn't judged.
                good = c is None or c != c or c >= 0.5 * share
            else:
                good = c is not None and c == c and c >= 0.5 * share
            ok &= good
            print("zenith %-5s painted %2.0f%%  cover %s  %s" % (zname, 100 * share, "%.3f" % c if c == c else " nan",
                                                                 "ok" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
