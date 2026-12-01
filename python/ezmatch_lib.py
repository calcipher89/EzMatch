"""EzMatch measurement library: pure Python (no numpy), so it can live in a Nuke knob.

Everything works on a small proxy image: an object with .w, .h and .px, a flat list of
(r, g, b) tuples in display-referred 0-1 values (sRGB-encoded), row 0 at the TOP.
In Nuke the node Reformats ref and comp to PROXY_W wide (box filter), converts to sRGB, and
reads every pixel once with node.sample(); offline, ezmatch_offline.py does the same with PIL.

Flow:  sky = find_skyline(img); sun = find_sun(img, sky); reg = regions(img, sky, sun)
       d = describe(img, reg)                   # ~30 numbers, all framing-proof ratios
       rows = compare(d_ref, d_comp)            # readout rows, biggest miss first
"""

import math as _math

PROXY_W = 240


# ----------------------------------------------------------------------------- basics
class Image(object):
    def __init__(self, w, h, px):
        self.w, self.h, self.px = w, h, px

    def at(self, x, y):
        x = min(max(int(x), 0), self.w - 1)
        y = min(max(int(y), 0), self.h - 1)
        return self.px[y * self.w + x]


def lum(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def mean(v):
    return sum(v) / float(len(v)) if v else float("nan")


def pct(v, p):
    if not v:
        return float("nan")
    s = sorted(v)
    k = (len(s) - 1) * p / 100.0
    i = int(k)
    j = min(i + 1, len(s) - 1)
    return s[i] + (s[j] - s[i]) * (k - i)


def median(v):
    return pct(v, 50)


def smooth(v, r):
    out = []
    for i in range(len(v)):
        a, b = max(0, i - r), min(len(v), i + r + 1)
        out.append(sum(v[a:b]) / float(b - a))
    return out


def median_filter(v, r):
    return [median(v[max(0, i - r):i + r + 1]) for i in range(len(v))]


# ----------------------------------------------------------------------------- detection
def find_skyline(img, hint=None):
    """Row of the sky/land edge in every column (float rows, top = 0), plus a confidence.

    1. A global row first: the row where, summed over all columns, the sky just above is
       brightest compared with everything below it down to the frame bottom, plus a bonus for
       a sharp step. Land stays dark to the bottom; the top of a dark cloud bar has bright sky
       under it, so it scores lower. 'hint' (a row, from the artist's handle) replaces it.
    2. Then each column looks for its own edge within +-8% of the height of that row, and the
       columns are median-filtered so a single peak or cloud can't pull the line.
    """
    w, h = img.w, img.h
    up = max(2, h // 40)
    cols = [smooth([lum(img.at(x, y)) for y in range(h)], 1) for x in range(w)]
    # Suffix sums for "mean of everything below".
    suf = []
    for col in cols:
        s, acc = [0.0] * (h + 1), 0.0
        for y in range(h - 1, -1, -1):
            acc += col[y]
            s[y] = acc
        suf.append(s)

    def score(x, y):
        col = cols[x]
        a = mean(col[y - up:y])
        b = suf[x][y] / float(h - y)
        step = mean(col[max(0, y - 2):y]) - mean(col[y:y + 2])
        return (a - b) + 2.0 * max(0.0, step)

    lo_y, hi_y = up, h - 4
    if hint is None:
        tot = [sum(score(x, y) for x in range(0, w, 2)) for y in range(lo_y, hi_y)]
        y0 = lo_y + tot.index(max(tot))
    else:
        y0 = int(hint)
    band = max(3, int(0.08 * h))
    rows, strength = [], []
    for x in range(w):
        best, by = -1e9, y0
        for y in range(max(lo_y, y0 - band), min(hi_y, y0 + band)):
            sc = score(x, y)
            if sc > best:
                best, by = sc, y
        rows.append(float(by))
        strength.append(best)
    rows = median_filter(rows, max(2, w // 8))
    jump = median(strength)
    spread = pct(rows, 90) - pct(rows, 10)
    conf = max(0.0, min(1.0, jump / 0.15)) * max(0.0, 1.0 - spread / (0.16 * h))
    return {"rows": rows, "row": median(rows), "conf": conf}


def find_sun(img, sky):
    """Brightest clipped blob above the skyline. Returns position, clipped radius, confidence."""
    w, h = img.w, img.h
    top = int(pct(sky["rows"], 10))
    best, bx, by = -1.0, 0, 0
    for y in range(top):
        for x in range(w):
            l = lum(img.at(x, y))
            if l > best:
                best, bx, by = l, x, y
    skyl = [lum(img.at(x, y)) for y in range(0, top, 2) for x in range(0, w, 2)]
    sky_med = median(skyl)
    if best < 0.97 and best < 1.6 * sky_med:
        # No clipped sun in frame: guess the side from where the sky just above the line is
        # brightest. Low confidence, never applied, only reported.
        band = int(max(1, sky["row"] - 0.06 * h))
        prof = smooth([lum(img.at(x, band)) for x in range(w)], w // 10)
        sx = prof.index(max(prof))
        return {"x": sx / float(w), "y": None, "in_frame": False, "clip_r": 0.0, "conf": 0.2}
    # Flood-fill the blob within 3% of the peak luminance from the brightest pixel. (Luminance,
    # not the smallest channel: a clipped orange sky must still count as one blob, and the blob
    # must not change when exposure drops and the clip goes away.)
    thr = 0.97 * best
    seen, stack, area, sx, sy = set(), [(bx, by)], 0, 0.0, 0.0
    while stack:
        x, y = stack.pop()
        if (x, y) in seen or not (0 <= x < w and 0 <= y < h):
            continue
        seen.add((x, y))
        if lum(img.at(x, y)) < thr:
            continue
        area += 1
        sx += x
        sy += y
        stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    cx, cy = (sx / area + 0.5) / w, (sy / area + 0.5) / h
    return {"x": cx, "y": cy, "in_frame": True,
            "clip_r": (area / 3.14159265) ** 0.5 / w if best > 0.97 else 0.0,
            # A sun is a small blob: a clipped area bigger than ~15% of the width is more
            # likely a bright sky or cloud face, so trust it less.
            "conf": (1.0 if best > 0.97 else 0.6) * (1.0 if area < (0.15 * w) ** 2 else 0.5)}


# ----------------------------------------------------------------------------- regions
# Bands as fractions of the image height relative to the skyline (+ = above, - = below).
# The artist moves these in EzMatch (handles); defaults suit a horizon near mid-frame.
DEFAULT_BANDS = {
    "sky_low": (0.02, 0.10),     # clear sky just above the skyline: the match-space anchor
    "sky_mid": (0.10, 0.22),
    "horizon": (0.0, 0.02),
    "far": (-0.035, 0.0),
    "mid": (-0.12, -0.035),
    "near": (-1.0, -0.25),
}


def regions(img, sky, sun, bands=None):
    """Named zones as lists of (x, y) proxy pixels. Each band is split into 'sun' (the third of
    the width centred on the sun) and 'away' (the rest), so toward/away comparisons hold
    whatever the framing."""
    b = dict(DEFAULT_BANDS)
    b.update(bands or {})
    w, h = img.w, img.h
    sx = sun["x"] * w
    out = {}
    for name, (lo, hi) in b.items():
        pts_sun, pts_away = [], []
        for x in range(w):
            line = sky["rows"][x]
            y0 = int(round(line - hi * h))
            y1 = int(round(line - lo * h))
            for y in range(max(0, y0), min(h, y1)):
                (pts_sun if abs(x - sx) < w / 6.0 else pts_away).append((x, y))
        out[name + "_sun"], out[name + "_away"] = pts_sun, pts_away
    return out


def ring(img, sky, sun, r_frac, width=0.012, grid=None):
    """Mean L on a ring of radius r_frac * width round the sun, above the skyline (clear sky
    only, when the set of cloudy pixels from near_cloud() is given)."""
    grid = grid or set()
    if not sun["in_frame"]:
        return float("nan")
    w, h = img.w, img.h
    cx, cy = sun["x"] * w, sun["y"] * h
    r, dw = r_frac * w, max(1.0, width * w)
    vals, n_sky = [], 0
    y0, y1 = int(max(0, cy - r - dw)), int(min(h, cy + r + dw + 1))
    for y in range(y0, y1):
        for x in range(int(max(0, cx - r - dw)), int(min(w, cx + r + dw + 1))):
            d = ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2) ** 0.5
            if abs(d - r) < dw and y < sky["rows"][x] - 0.01 * h:
                n_sky += 1
                if (x, y) not in grid:
                    vals.append(lum(img.at(x, y)))
    if len(vals) < CLEAR_RING_SHARE * n_sky:
        return float("nan")   # mostly cloud on this ring: not compared
    return mean(vals)


# ----------------------------------------------------------------------------- describe
def _lin(v):
    return ((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92


CLEAR_O = 0.25         # a sky pixel under this cloud opacity is clear sky
CLEAR_MIN_SHARE = 0.25  # a sky zone with less clear sky than this isn't compared
CLEAR_MIN_PX = 30
CLEAR_ANCHOR_SHARE = 0.05   # the low sky away from the sun anchors every L/sky: kept down to this
CLEAR_RING_SHARE = 0.5      # a glow ring with less clear sky than this isn't compared


CLEAR_GROW = 2   # proxy pixels round cloud that don't count as clear (its soft edge)


def near_cloud(grid):
    """The sky pixels that aren't clear: cloud (opacity grid at CLEAR_O or more) and the
    CLEAR_GROW pixels round it, since a cloud's soft edge tints the sky without reaching the
    cut. Pixels the grid doesn't cover (round the sun, a grey patch) count as clear unless
    cloud is next to them."""
    r = CLEAR_GROW
    near = set()
    for (x, y), o in grid.items():
        if o >= CLEAR_O:
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    near.add((x + dx, y + dy))
    return near


def _clear(pts, near):
    return [p_ for p_ in pts if p_ not in near]


def _fill(img, clear, pts, sun=None):
    """Colours at pts: the clear pixels as they are, the others from a smooth surface per
    channel fitted on the zone's clear pixels (low order in x and y, plus the glow terms round
    the sun that cloud_stats uses), levelled per row to the row's clear pixels."""
    w, h = img.w, img.h
    xs, ys = [p_[0] for p_ in pts], [p_[1] for p_ in pts]
    cx, cy = 0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys))
    sx, sy = max(1.0, 0.5 * (max(xs) - min(xs))), max(1.0, 0.5 * (max(ys) - min(ys)))
    insun = bool(sun) and sun.get("in_frame") and sun.get("y") is not None

    def f(x, y):
        u, v = (x - cx) / sx, (y - cy) / sy     # -1..1 over the zone
        out = [1.0, u, v, u * u, u * v, v * v]
        if insun:
            d = (((x + 0.5) / w - sun["x"]) ** 2 + ((y + 0.5 - sun["y"] * h) / w) ** 2) ** 0.5
            out += [_math.exp(-d / 0.04), _math.exp(-d / 0.15), _math.exp(-d / 0.4)]
        return out

    rows = [f(x, y) for x, y in clear]
    cols = [img.at(x, y) for x, y in clear]
    coef = [_fit(rows, [c[i] for c in cols]) for i in range(3)]
    keep = set(clear)
    by_row = {}
    for (x, y), c, fr in zip(clear, cols, rows):
        by_row.setdefault(y, []).append((c, fr))
    row_fix = {}
    for y, cf in by_row.items():
        row_fix[y] = [mean([c[i] for c, _ in cf]) - mean([_dot(coef[i], fr) for _, fr in cf]) for i in range(3)]
    out = []
    for x, y in pts:
        if (x, y) in keep:
            out.append(img.at(x, y))
        else:
            fix = row_fix.get(y, (0.0, 0.0, 0.0))
            fr = f(x, y)
            out.append(tuple(max(0.0, _dot(cf, fr) + fx) for cf, fx in zip(coef, fix)))
    return out


def _stats(img, pts, clear_sky=False, grid=None, cols=None, sun=None, min_share=CLEAR_MIN_SHARE):
    if clear_sky and grid is not None:
        # Clear sky only, the same way on the reference and the comp: cloud in a sky zone is
        # the clouds' business (match clouds), not the sky's.
        clear = _clear(pts, grid)
        if len(clear) < max(CLEAR_MIN_PX, min_share * len(pts)):
            return {"n": 0, "clear": len(clear) / float(max(len(pts), 1))}
        if len(clear) == len(pts):
            st = _stats(img, pts)
        else:
            # The zone's clear sky, filled in where cloud hides it: a smooth surface per channel
            # fitted on the clear pixels, read at every pixel of the zone. Averaging the clear
            # pixels alone would weigh the zone toward wherever the cloud isn't (the sky's
            # gradient made that read as a few percent of colour).
            st = _stats(img, pts, cols=_fill(img, clear, pts, sun))
        st["clear"] = len(clear) / float(max(len(pts), 1))
        return st
    cs = cols if cols is not None else [img.at(x, y) for x, y in pts]
    if clear_sky and len(cs) > 8:
        # Backlit cloud is darker than the clear sky round it: keep the brighter half, so a
        # cloud bar crossing a sky zone doesn't count as "sky too dark".
        cut = median([lum(c) for c in cs])
        cs = [c for c in cs if lum(c) >= cut]
    # All pixels count: means in linear light scale with exposure, so the ratios hold still.
    # (Dropping clipped or near-black pixels made the set change with exposure.)
    ok = cs
    ls = [lum(c) for c in cs]
    # Colour ratios in linear light, so an exposure change doesn't read as a colour change.
    r = mean([_lin(c[0]) for c in ok])
    g = mean([_lin(c[1]) for c in ok])
    b = mean([_lin(c[2]) for c in ok])
    l5, l95 = pct(ls, 5), pct(ls, 95)
    return {"L": median(ls), "contrast": (l95 - l5) / max(l95 + l5, 1e-6),
            "RB": r / max(b, 1e-6), "GM": g / max(0.5 * (r + b), 1e-6), "n": len(cs)}


def detail_map(img, r=2):
    """|L - local mean L| per proxy pixel: fine texture (crisp ridges, cloud grain)."""
    w, h = img.w, img.h
    l = [lum(c) for c in img.px]
    rows = [smooth(l[y * w:(y + 1) * w], r) for y in range(h)]
    out = [0.0] * (w * h)
    for x in range(w):
        col = smooth([rows[y][x] for y in range(h)], r)
        for y in range(h):
            out[y * w + x] = abs(l[y * w + x] - col[y])
    return out


def describe(img, reg, sky, sun, detail=True, no_cloud=False):
    """The look descriptor. Every value is a ratio, so exposure, grade gain and framing
    change it little. Keys are stable names used by the readout. no_cloud: the image is known
    to have no cloud (a comp read with its clouds off): every sky pixel is clear sky and the
    cloud numbers are left out."""
    if no_cloud:
        clouds, grid = {}, set()
    else:
        grid = {}
        clouds = cloud_stats(img, sky, sun, grid_out=grid)
        # None: the sky is too grey to tell cloud from it (the zones keep their brighter half).
        grid = near_cloud(grid) if grid else None
    sky_zone = lambda k: k.startswith("sky") or k.startswith("horizon")
    st = {k: _stats(img, v, sky_zone(k), grid if sky_zone(k) else None, sun=sun,
                    min_share=CLEAR_ANCHOR_SHARE if k == "sky_low_away" else CLEAR_MIN_SHARE)
          for k, v in reg.items() if v}
    clear_share = dict((k, s_["clear"]) for k, s_ in st.items() if "clear" in s_)
    st = dict((k, s_) for k, s_ in st.items() if s_.get("n"))
    anchor = st.get("sky_low_away", {}).get("L", float("nan"))
    if not anchor > 1e-6:
        # A black (or missing) clear sky: no ratios can be taken against it.
        anchor = float("nan")
    det = detail_map(img) if detail else None
    d = {}

    def put(k, v):
        d[k] = v

    # The one absolute number: how bright the clear sky reads on screen (display-referred),
    # which is what exposure moves.
    put("sky brightness", anchor)
    put("sun x", sun["x"])
    put("sun height", (sky["row"] / img.h - sun["y"]) if sun["in_frame"] else float("nan"))
    put("sun clip radius %W", 100 * sun["clip_r"])
    r09 = ring(img, sky, sun, 0.09, grid=grid)
    ok = r09 == r09 and r09 > 1e-6     # no ring (sun out of frame) or a black one: no ratio
    put("glow L(.25W)/L(.09W)", ring(img, sky, sun, 0.25, grid=grid) / r09 if ok else float("nan"))
    put("glow L(.44W)/L(.09W)", ring(img, sky, sun, 0.44, grid=grid) / r09 if ok else float("nan"))
    for k in ("sky_low", "sky_mid", "horizon", "far", "mid", "near"):
        for side in ("sun", "away"):
            s = st.get(k + "_" + side)
            if not s:
                continue
            tag = "%s %s" % (k.replace("_", " "), "toward sun" if side == "sun" else "away")
            # The zone's own L (display), so the solver can pick a brightness anchor both
            # sides show when cloud hides 'sky low away' (residuals(), ANCHOR_ZONES).
            put(tag + " raw L", s["L"])
            if k != "sky_low" or side != "away":
                put(tag + " L/sky", s["L"] / anchor)
            put(tag + " R/B", s["RB"])
            if k in ("far", "mid", "near"):
                put(tag + " contrast", s["contrast"])
                if det is not None:
                    dv = mean([det[y * img.w + x] for x, y in reg[k + "_" + side]])
                    put(tag + " raw detail", dv)
                    put(tag + " detail", dv / anchor)
            if k in ("sky_low", "sky_mid"):
                put(tag + " G/M", s["GM"])
    for k, v in clear_share.items():
        tag = "%s %s" % (k.rsplit("_", 1)[0].replace("_", " "), "toward sun" if k.endswith("_sun") else "away")
        put(tag + " clear share", v)
    d.update(clouds)
    return d


# ----------------------------------------------------------------------------- clouds
# Clouds in the sky, from the picture alone, the same way on the reference and the comp.
# Cloud is grey or white; clear sky is coloured (blue by day). So the clear sky's colour is
# the upper envelope of the sky's chroma: in blocks of the sky, the most coloured pixels, fitted
# with a smooth surface (low order in x and y, plus two glow terms round the sun) and refitted
# on the blocks that reach it, so blocks full of cloud drop out. Each pixel's chroma against
# that surface gives an opacity: 0 for clear sky, 1 for cloud that hides it. Cloud brightness
# is taken against the clear sky's brightness, fitted the same way on the same blocks, so
# exposure doesn't read as cloud.
CLOUD_SUN_R = 0.06   # sky within this many widths of the sun is left out (glare, not cloud)
CLOUD_GLARE_R = 0.25   # clipped sky this near the sun is glare, not cloud
CLOUD_BLOCK = 8      # proxy pixels per block side
CLOUD_MIN_CHROMA = 0.08   # a sky less coloured than this can't tell cloud from sky
CLOUD_DEFICIT_FLOOR = 0.04   # chroma deficits under this share of b + r are clear sky, not cloud


CLOUD_D_KNOTS = (0.06, 0.1, 0.15, 0.22, 0.32, 0.45, 0.65)   # widths from the sun
CLOUD_T_KNOTS = (0.0, 0.03, 0.08, 0.16, 0.3)             # frame heights above the skyline


def _hats(x, knots):
    """Piecewise-linear 'hat' terms over the knots (the first and last ones run flat beyond):
    any smooth profile along x, with no shape assumed."""
    out = []
    for i, k in enumerate(knots):
        lo = knots[i - 1] if i > 0 else None
        hi = knots[i + 1] if i + 1 < len(knots) else None
        if x <= k:
            v = 1.0 if lo is None else max(0.0, (x - lo) / (k - lo))
        else:
            v = 1.0 if hi is None else max(0.0, (hi - x) / (hi - k))
        out.append(v)
    return out[1:]   # the constant term carries the first


def _features(u, v, d, t=None, a=None):
    """Smooth terms for the clear sky's colour: low order in x and y, a profile along the height
    above the skyline (t, frame heights: the horizon's haze pales the sky just above it) and a
    profile along the distance from the sun (d, widths: the glow, whatever its shape). With a
    (signed x distance from the sun, widths), the height profile also changes with azimuth: a
    sunset's warm horizon band fades away from the sun, a product the sum of terms can't follow."""
    f = [1.0, u, v, u * u, u * v, v * v]
    if t is not None:
        ht = _hats(t, CLOUD_T_KNOTS)
        f += ht
        if a is not None:
            # Every height band (the horizon row's too) gets its own slope and bend in azimuth.
            hb = [1.0 - sum(ht)] + ht
            e1, e2 = _math.exp(-abs(a) / 0.15), _math.exp(-abs(a) / 0.4)
            f += [q * a for q in hb] + [q * e1 for q in hb] + [q * e2 for q in hb]
    if d is not None:
        f += _hats(d, CLOUD_D_KNOTS)
    return f


def _fit(rows, ys):
    k = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(k)] for i in range(k)]
    b = [sum(r[i] * y for r, y in zip(rows, ys)) for i in range(k)]
    for i in range(k):
        a[i][i] += 1e-4 * len(rows)
    return _solve(a, b)


def _dot(c, f):
    return sum(a * b for a, b in zip(c, f))


def cloud_stats(img, sky, sun, grid_out=None):
    """Cloud cover of the sky (mean opacity), how dark and lit the dense clouds are against the
    clear sky behind them, their colour, how much of them is thin, and how streaky they are.
    grid_out (a dict) receives each sky pixel's opacity, {(x, y): 0..1}, when the sky is
    coloured enough to tell cloud from it."""
    w, h = img.w, img.h
    insun = sun["in_frame"] and sun.get("y") is not None
    out = {"cloud cover": float("nan"), "cloud dark L/sky": float("nan"), "cloud lit L/sky": float("nan"),
           "cloud dark R/B": float("nan"), "cloud lit R/B": float("nan"), "cloud thin share": float("nan"),
           "cloud streaks": float("nan")}
    pts, blocks = [], {}
    # The sky's own hue, roughly (blue by day: +1; orange at sunset: -1), from its upper half.
    sample = [img.at(x, y) for x in range(0, w, 8) for y in range(0, max(1, int(min(sky["rows"]) * 0.5)), 4)]
    sign0 = 1.0 if median([c[2] - c[0] for c in sample] or [1.0]) >= 0 else -1.0
    for x in range(w):
        top = sky["rows"][x] - 0.01 * h
        for y in range(0, int(max(0, top))):
            d = None
            if insun:
                d = (((x + 0.5) / w - sun["x"]) ** 2 + ((y + 0.5 - sun["y"] * h) / w) ** 2) ** 0.5
                if d < CLOUD_SUN_R:
                    continue
            c = img.at(x, y)
            if max(c) >= 0.995 and ((min(c) < 0.995 and (c[2] - c[0]) * sign0 > 0) or
                                    (d is not None and d < CLOUD_GLARE_R)):
                # Sky with its own colour clipped (blue by day: its hue is unreliable), or white
                # glare round the sun: not judged, so kept as sky. Clipped cloud still counts
                # (warm-lit cloud clips red first; white cloud away from the sun).
                continue
            r, g, b = _lin(c[0]), _lin(c[1]), _lin(c[2])
            p_ = (x, y, _features((x + 0.5) / w - 0.5, (y + 0.5) / h - 0.5, d,
                                  max(0.0, sky["rows"][x] - y - 0.5) / h,
                                  (x + 0.5) / w - (sun["x"] if sun.get("x") is not None else 0.5)),
                  b - r, 0.2126 * r + 0.7152 * g + 0.0722 * b, r / max(b, 1e-6), b + r)
            pts.append(p_)
            blocks.setdefault((x // CLOUD_BLOCK, y // CLOUD_BLOCK), []).append(p_)
    if len(pts) < 50:
        return out
    # Which way the sky is coloured: blue (chroma > 0) or orange (< 0).
    cs = [p_[3] / (p_[6] + 1e-4) for p_ in pts]
    sign = 1.0 if pct(cs, 90) >= -pct(cs, 10) else -1.0
    env = []
    for bl in blocks.values():
        if len(bl) < CLOUD_BLOCK * CLOUD_BLOCK // 4:
            continue
        # Colour as b - r in linear light: clear sky and glow add up in it, and grey cloud over
        # the sky scales it by (1 - opacity), so a smooth surface can follow the clear sky.
        s_bl = median([p_[6] for p_ in bl])
        top = pct([sign * p_[3] for p_ in bl], 90)
        best = [p_ for p_ in bl if sign * p_[3] >= top - 0.01 * s_bl]
        # Placed where its most coloured pixels are, not at the block's middle: the sky's colour
        # can change across a block (the edge of the glare round the sun).
        f = [mean(col) for col in zip(*[p_[2] for p_ in best])]
        env.append((f, top, _math.log(median([p_[4] for p_ in best]) + 1e-4), mean([p_[6] for p_ in best])))
    if len(env) < 4:
        return out
    keep = env
    for it in range(6):
        cc = _fit([e[0] for e in keep], [e[1] for e in keep])
        # Upper envelope: keep the blocks that reach the surface (cloudy ones fall below it).
        nk = [e for e in env if e[1] >= _dot(cc, e[0]) - 0.02 * e[3]]
        if len(nk) < 4 or nk == keep:
            break
        keep = nk
    cl = _fit([e[0] for e in keep], [e[2] for e in keep])
    cs_ = _fit([e[0] for e in keep], [e[3] for e in keep])
    ops, grid = [], {}
    for p_ in pts:
        c_sky = _dot(cc, p_[2])
        if c_sky < CLOUD_MIN_CHROMA * max(_dot(cs_, p_[2]), 1e-6):
            continue
        # Opacity from the chroma deficit, with a floor in units of the sky's own b + r: a nearly
        # grey hazy sky (c_sky a few % of b + r) would otherwise read a 2% misfit as cloud.
        fl = CLOUD_DEFICIT_FLOOR * max(_dot(cs_, p_[2]), 1e-6)
        o = min(1.0, max(0.0, (c_sky - sign * p_[3] - fl) / max(c_sky - fl, 1e-6)))
        ops.append((o, p_[4] / max(_math.exp(_dot(cl, p_[2])), 1e-6), p_[5]))
        grid[(p_[0], p_[1])] = o
    if len(ops) < 0.5 * len(pts):
        # Mostly a grey or white sky: nothing to tell cloud from.
        return out
    if grid_out is not None:
        grid_out.update(grid)
    out["cloud cover"] = mean([o for o, _, _ in ops])
    some = [o for o, _, _ in ops if o > 0.15]
    out["cloud thin share"] = len([o for o in some if o < 0.6]) / float(len(some)) if some else float("nan")
    dense = sorted((q, rb) for o, q, rb in ops if o > 0.5)
    if len(dense) >= max(30, 0.01 * len(ops)):
        out["cloud dark L/sky"] = pct([q for q, _ in dense], 20)
        out["cloud lit L/sky"] = pct([q for q, _ in dense], 80)
        third = max(1, len(dense) // 3)
        out["cloud dark R/B"] = mean([rb for _, rb in dense[:third]])
        out["cloud lit R/B"] = mean([rb for _, rb in dense[-third:]])
    # Streaks: how much the cloud's edges line up (structure tensor coherence of the opacity).
    jxx = jyy = jxy = 0.0
    for (x, y), v in grid.items():
        if v < 0.1:
            continue
        a, b = grid.get((x + 1, y)), grid.get((x - 1, y))
        c, e = grid.get((x, y + 1)), grid.get((x, y - 1))
        if None in (a, b, c, e):
            continue
        gx, gy = 0.5 * (a - b), 0.5 * (c - e)
        jxx, jyy, jxy = jxx + gx * gx, jyy + gy * gy, jxy + gx * gy
    if jxx + jyy > 1e-9:
        out["cloud streaks"] = ((jxx - jyy) ** 2 + 4 * jxy * jxy) ** 0.5 / (jxx + jyy)
    return out

def fit_line(rows):
    """Straight line through a detected skyline: (row at x=0, row at the last column).
    Theil-Sen (the median of the slopes between pairs of columns, then the median offset), so
    a stray block of wrong columns (a peak, a bright cloud) neither tilts nor shifts it."""
    n = len(rows)
    xs = list(range(0, n, max(1, n // 48)))
    slopes = [(rows[b] - rows[a]) / float(b - a) for i, a in enumerate(xs) for b in xs[i + 1:]]
    k = median(slopes) if slopes else 0.0
    c = median([rows[x] - k * x for x in range(n)])
    return c, c + k * (n - 1)


def skyline_from_line(img, row_left, row_right, conf=1.0):
    """A skyline given as a straight line (the artist's handles), in proxy rows from the top."""
    n = img.w
    rows = [row_left + (row_right - row_left) * x / float(max(1, n - 1)) for x in range(n)]
    return {"rows": rows, "row": median(rows), "conf": conf}


def clip_radius_at(img, sky, sun, search=0.02):
    """Radius (fraction of width) of the clipped core round a sun handle: the blob within 3% of
    the brightest pixel near the handle, filled from there. Measured as an area, so a big blob
    whose middle drifts off the handle (a bright, blown sky) still counts in full. 0 when
    nothing there is clipped."""
    w, h = img.w, img.h
    cx, cy = int(sun["x"] * w), int(sun["y"] * h)
    r = max(1, int(search * w))
    best, bx, by = -1.0, cx, cy
    for y in range(max(0, cy - r), min(h, cy + r + 1)):
        for x in range(max(0, cx - r), min(w, cx + r + 1)):
            l = lum(img.at(x, y))
            if l > best:
                best, bx, by = l, x, y
    if best <= 0.97:
        return 0.0
    thr = 0.97 * best
    seen, stack, area = set(), [(bx, by)], 0
    while stack:
        x, y = stack.pop()
        if (x, y) in seen or not (0 <= x < w and 0 <= y < h):
            continue
        seen.add((x, y))
        if lum(img.at(x, y)) < thr:
            continue
        area += 1
        stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    return (area / 3.14159265) ** 0.5 / w


def sun_at(x_frac, y_frac, in_frame=True, clip_r=0.0):
    """A sun given by the artist's handle, as fractions of width and height from the top left."""
    return {"x": x_frac, "y": y_frac if in_frame else None, "in_frame": in_frame,
            "clip_r": clip_r, "conf": 1.0}


def detect(img):
    """First guess for the handles: (skyline line, sun). Each carries a confidence."""
    sky = find_skyline(img)
    left, right = fit_line(sky["rows"])
    return {"line": (left, right), "skyline_conf": sky["conf"], "sun": find_sun(img, sky)}


def analyse(img, bands=None, sky=None, sun=None, detail=True, no_cloud=False):
    """Describe an image. sky / sun come from the handles when given, else from detection.
    With a sun handle, the clipped core is still measured round that point."""
    sky = sky or find_skyline(img)
    found = find_sun(img, sky)
    if sun is None:
        sun = found
    elif sun["in_frame"]:
        sun = dict(sun, clip_r=clip_radius_at(img, sky, sun))
    reg = regions(img, sky, sun, bands)
    return {"skyline": sky, "sun": sun, "desc": describe(img, reg, sky, sun, detail, no_cloud)}


# ----------------------------------------------------------------------------- compare
# Tolerances: how far a value may sit from the reference and still "match", as a ratio
# (values are ratios) or, for keys in ABS_TOL, an absolute difference.
REL_TOL = 0.10
REL_TOL_BY_FAMILY = {"contrast": 0.15, "detail": 0.20}
ABS_TOL = dict([("sun clip radius %W", 1.0), ("cloud cover", 0.05), ("cloud thin share", 0.08), ("cloud streaks", 0.1)] +
               [("%s clear share" % z, 0.1) for z in ("sky low away", "sky low toward sun", "sky mid away",
                                                      "sky mid toward sun", "horizon away", "horizon toward sun")])
# Framing, not look: reported so the artist knows, never counted as a miss.
INFO_ONLY = ("sun x", "sun height")

# Artist words and the slider to move, per measurement family.  Each entry:
# (substring of key, what "too high" means, what "too low" means, fix if high, fix if low)
# Every fix names an Easy slider and its tool ("<raise/lower> <slider> (<Tool> Easy)") and the
# match button that moves it, or says there's no Easy slider for it (tests/test_hints.py).
ADVICE = [
    ("cloud cover", "too much cloud", "too little cloud", "lower cover (EzCloudGen Easy): match clouds",
     "raise cover (EzCloudGen Easy): match clouds"),
    ("cloud dark L", "cloud undersides too light", "cloud undersides too dark",
     "raise underside (EzCloudGen Easy): match clouds", "lower underside (EzCloudGen Easy): match clouds"),
    ("cloud lit L", "sunlit cloud too bright", "sunlit cloud too dull",
     "lower lit (EzCloudGen Easy): match clouds", "raise lit (EzCloudGen Easy): match clouds"),
    ("cloud thin", "clouds too soft/thin", "cloud edges too hard",
     "lower softness (EzCloudGen Easy): match clouds", "raise softness (EzCloudGen Easy): match clouds"),
    ("cloud streaks", "clouds too streaky", "clouds not streaky enough",
     "lower wisps (EzCloudGen Easy)", "raise wisps (EzCloudGen Easy)"),
    ("cloud", "cloud too warm", "cloud too cool", "lower warmth (EzAtmosScatter Easy): the sun colours the clouds",
     "raise warmth (EzAtmosScatter Easy): the sun colours the clouds"),
    ("sky brightness", "too bright", "too dark", "lower exposure (EzAtmosScatter Easy): match sky",
     "raise exposure (EzAtmosScatter Easy): match sky"),
    ("detail", "too crisp/sharp", "too soft",
     "raise haze (EzDepthHaze Easy): match haze",
     "lower haze (EzDepthHaze Easy): match haze; if still soft, the scene's texture, not a tool"),
    ("contrast", "too crisp", "too flat",
     "raise haze (EzDepthHaze Easy): match haze", "lower haze (EzDepthHaze Easy): match haze"),
    (" L/sky", "too bright", "too dark", "lower exposure (EzDepthHaze Easy): match haze",
     "raise exposure (EzDepthHaze Easy): match haze"),
    ("R/B", "too warm", "too cool", "lower warmth (EzDepthHaze Easy): match haze",
     "raise warmth (EzDepthHaze Easy): match haze"),
    ("G/M", "too green", "too magenta", "no Easy slider: raise 'ozone' (EzAtmosScatter Advanced)",
     "no Easy slider: lower 'ozone' (EzAtmosScatter Advanced)"),
    ("glow", "glow too wide", "glow too tight", "lower bloom size or bloom (EzSunGlow Easy): match sun glow",
     "raise bloom size or bloom (EzSunGlow Easy): match sun glow"),
    ("clip radius", "sun core too big", "sun core too small", "lower core size (EzSunGlow Easy): match sun glow",
     "raise core size (EzSunGlow Easy): match sun glow"),
    ("sun", "sun too far right/low", "sun too far left/high",
     "framing, not a tool: move the sun handle or the camera", "framing, not a tool: move the sun handle or the camera"),
]
# The sky's own zones (sky ..., horizon ...) are EzAtmosScatter's: its fixes replace the land's.
ADVICE_SKY = {
    " L/sky": ("lower exposure (EzAtmosScatter Easy): match sky", "raise exposure (EzAtmosScatter Easy): match sky"),
    "R/B": ("lower warmth (EzAtmosScatter Easy): match sky", "raise warmth (EzAtmosScatter Easy): match sky"),
    "contrast": ("raise haze (EzAtmosScatter Easy): match sky", "lower haze (EzAtmosScatter Easy): match sky"),
}


def advice(k, miss, state=None):
    """(verdict, fix) for a key that misses by `miss` tolerances (sign: too high > 0). state: what
    the tools are set to, where a hint depends on it ({"glow_core": .., "glow_bloom": ..}): a size
    slider does nothing while its strength is 0, so the hint names the strength."""
    state = state or {}
    sky_zone = k.startswith("sky ") or k.startswith("horizon ")
    for sub, hi, lo, fhi, flo in ADVICE:
        if sub in k:
            if sky_zone and sub in ADVICE_SKY:
                fhi, flo = ADVICE_SKY[sub]
            if sub == "clip radius" and state.get("glow_core") == 0:
                flo = "raise sun core (EzSunGlow Easy): match sun glow"
                fhi = "lower exposure (EzAtmosScatter Easy): match sky"
            if sub == "glow" and state.get("glow_bloom") == 0:
                flo = "raise bloom (EzSunGlow Easy): match sun glow"
            return (hi, fhi) if miss > 0 else (lo, flo)
    return "ok", ""


FIX_RE = None


def _fix_slider(fix):
    """(tool, first slider, +1/-1) a fix names, or None."""
    import re
    global FIX_RE
    FIX_RE = FIX_RE or re.compile(r"^(raise|lower) (.+?) \((\w+) Easy\)")
    m = FIX_RE.match(fix or "")
    if not m:
        return None
    return m.group(3), m.group(2).split(" or ")[0], 1 if m.group(1) == "raise" else -1


ONE_SIDE_EXPOSURE = False  # planner r20: a land L/sky exposure hint on one side only is demoted (off: the round-2 replay could not show it marking the wrong row)
ONE_SIDE_TOL = 0.5         # the other side must miss the same way by this many tolerances

SKY_ZONES_ALL = ("sky low away", "sky low toward sun", "sky mid away", "sky mid toward sun", "horizon away",
                 "horizon toward sun")
SKY_CLIPPED = ("lower exposure (EzAtmosScatter Easy): match sky. The comp's sky is clipped to white, so clouds and "
               "sun glow can't be read.")

NO_CLOUD = ("Clouds: the reference has cloud in the sky and the comp none (EzCloudGen's layer 1 may be "
            "off, or its deck under the camera). Turn layer 1 on and raise 'base' on EzCloudGen above the "
            "camera, then match all.")


def compare(ref, comp, top=8, state=None):
    """Rows per key, worst first. A hint that moves a slider the opposite way to a bigger miss's
    hint on the same slider is marked 'conflict' (and says so): match <tool> balances those. With
    cloud in the reference's sky and none in the comp's, the cloud hints are dropped and the first
    row says why (NO_CLOUD)."""
    rows = []
    for k, rv in ref.items():
        cv = comp.get(k)
        if cv is None or rv != rv or cv != cv:
            rows.append({"key": k, "ref": rv, "yours": cv, "miss": 0.0, "verdict": "not compared"})
            continue
        if k in INFO_ONLY or k.endswith("clear share") or k.endswith(" raw L") or k.endswith(" raw detail"):
            rows.append({"key": k, "ref": rv, "yours": cv, "miss": 0.0, "verdict": "info", "fix": ""})
            continue
        if "contrast" in k and max(rv, cv) < 0.02:
            # Both all but flat: their ratio is noise.
            rows.append({"key": k, "ref": rv, "yours": cv, "miss": 0.0, "verdict": "ok", "fix": ""})
            continue
        if k in ABS_TOL:
            miss = (cv - rv) / ABS_TOL[k]
        else:
            tol = REL_TOL
            for fam, t in REL_TOL_BY_FAMILY.items():
                if fam in k:
                    tol = t
            miss = (cv / rv - 1.0) / tol if abs(rv) > 1e-6 else 0.0
        verdict, fix = "ok", ""
        if abs(miss) > 1.0:
            verdict, fix = advice(k, miss, state)
        rows.append({"key": k, "ref": rv, "yours": cv, "miss": miss, "verdict": verdict, "fix": fix})
    rows.sort(key=lambda r: -abs(r["miss"]))
    no_cloud = (ref.get("cloud cover") or 0) > 0.1 and comp.get("cloud cover") is not None and \
        (comp.get("cloud cover") or 0) <= 0.01
    clipped = [z for z in SKY_ZONES_ALL
               if (comp.get(z + " raw L") or 0.0) >= ANCHOR_CLIP and 1e-6 < (ref.get(z + " raw L") or 0.0) < ANCHOR_CLIP]
    if len(clipped) >= 2:
        # A white sky hides the clouds and reads as a huge sun core: say so first, and drop the
        # hints that can't work until it's down (acceptance 3, a day sky after match all).
        for r in rows:
            if (r["key"].startswith("cloud") or "clip radius" in r["key"]) and \
                    r["verdict"] not in ("ok", "not compared", "info"):
                r["verdict"], r["fix"] = "not compared", ""
        rows.insert(0, {"key": "sky clipped", "ref": None, "yours": None, "miss": 98.0,
                        "verdict": "the comp's sky is clipped to white (%s)" % ", ".join(clipped),
                        "fix": SKY_CLIPPED, "warning": True})
    if no_cloud and len(clipped) < 2:
        for r in rows:
            if r["key"].startswith("cloud") and r["verdict"] not in ("ok", "not compared", "info"):
                r["verdict"], r["fix"] = "not compared", ""
        rows.insert(0, {"key": "clouds", "ref": ref.get("cloud cover"), "yours": comp.get("cloud cover"),
                        "miss": 99.0, "verdict": "no cloud in the comp's sky", "fix": NO_CLOUD, "warning": True})
    if ONE_SIDE_EXPOSURE:
        # A land zone's L/sky exposure hint keeps its rank only when the zone's other side (toward
        # the sun / away) misses the same way: one side alone is the haze's glow, which match haze
        # balances (acceptance 3: a second exposure step on 'far away L/sky' raised the haze miss).
        by_key = dict((r["key"], r) for r in rows)
        for r in rows:
            k = r["key"]
            if not k.endswith(" L/sky") or k.startswith("sky ") or k.startswith("horizon ") or \
                    r["verdict"] in ("ok", "not compared", "info") or "exposure" not in (r.get("fix") or ""):
                continue
            other = k.replace("toward sun", "@").replace("away", "toward sun").replace("@", "away")
            o = by_key.get(other)
            if o is None or o["miss"] * r["miss"] <= 0 or abs(o["miss"]) < ONE_SIDE_TOL:
                r["conflict"] = other
                r["fix"] += " (one side only: leave exposure, match haze balances the two sides)"
    seen = {}
    for r in rows:
        if r.get("conflict"):
            continue
        f = _fix_slider(r.get("fix"))
        if f is None or r["verdict"] in ("ok", "not compared", "info"):
            continue
        tool, slider, sign = f
        first = seen.get((tool, slider))
        if first is None:
            seen[(tool, slider)] = (sign, r["key"])
        elif first[0] != sign:
            r["conflict"] = first[1]
            r["fix"] += " (conflicts with '%s': leave %s, the match button balances these)" % (first[1], slider)
    return rows


def format_rows(rows, top=8):
    out = []
    for r in rows[:top]:
        if r["verdict"] in ("ok", "not compared", "info"):
            continue
        if r.get("warning"):
            out.append(r["fix"])
            continue
        out.append("%-34s %6.3f vs %6.3f  %s: %s" % (r["key"], r["yours"], r["ref"], r["verdict"], r["fix"]))
    return "\n".join(out) or "all measured zones within tolerance"


# ----------------------------------------------------------------------------- match (solve)
import math as _math

# ----------------------------------------------------------------------------- joint solve
# The sliders interact (more haze also brightens and warms the land, exposure warms it too), so
# one at a time lets the first slider do the others' work. This solves all of them together:
# damped Gauss-Newton on every zone's log ratio, a gentle pull back toward where the artist
# started, capped steps, and a step is kept only if it really lowers the error.
HAZE_SLIDERS = [
    # (slider, space, low, high, probe step, max step per iteration)
    ("easy_haze", "log", 0.1, 8.0, 0.25, 0.7),
    ("easy_exposure", "lin", -3.0, 3.0, 0.3, 1.0),
    ("easy_warmth", "lin", -1.0, 1.0, 0.2, 0.4),
    ("easy_glow", "log", 0.2, 5.0, 0.25, 0.5),
]
HAZE_RESIDUALS = (
    ["%s %s contrast" % (z, s) for z in ("far", "mid") for s in ("toward sun", "away")] +
    ["%s %s L/sky" % (z, s) for z in ("far", "mid") for s in ("toward sun", "away")] +
    ["%s %s R/B" % (z, s) for z in ("far", "mid") for s in ("toward sun", "away")] +
    ["glow L/sky far", "glow L/sky mid", "glow R/B far", "glow R/B mid"])


# Match sky: EzAtmosScatter's Easy sliders on the clear-sky zones and the glow rings.
SKY_SLIDERS = [("easy_exposure", "lin", -3.0, 3.0, 0.3, 1.0), ("easy_sky", "log", 0.1, 3.0, 0.25, 0.7),
               ("easy_haze", "log", 0.1, 4.0, 0.25, 0.7), ("easy_warmth", "lin", -1.0, 1.0, 0.2, 0.4),
               ("easy_glow", "log", 0.2, 4.0, 0.25, 0.5), ("easy_halo", "lin", 0.0, 1.0, 0.2, 0.4)]
SKY_RESIDUALS = (
    ["sky brightness"] +
    ["sky low toward sun L/sky", "sky mid toward sun L/sky", "sky mid away L/sky",
     "horizon toward sun L/sky", "horizon away L/sky"] +
    ["%s %s R/B" % (z, s) for z in ("sky low", "sky mid", "horizon") for s in ("toward sun", "away")] +
    ["%s %s G/M" % (z, s) for z in ("sky low", "sky mid") for s in ("toward sun", "away")] +
    ["glow L(.25W)/L(.09W)", "glow L(.44W)/L(.09W)"])
# Exposure and warmth first, on the side away from the sun (where neither glow, halo nor the sun
# glow node reach), then everything with a firm pull toward the start easing off: six sliders on
# a sky that clouds and glow still differ in otherwise run off to pay for them.
SKY_FIRST = [(("easy_exposure", "easy_warmth"),
              ["sky brightness", "sky mid away L/sky", "sky low away R/B", "sky mid away R/B", "horizon away R/B",
               "sky low away G/M", "sky mid away G/M"], 6)]
SKY_PRIOR = (0.03, 0.003)

# Match sun glow: EzSunGlow's core and bloom on the clipped core, the rings and the sky round the sun.
GLOW_SLIDERS = [("core", "lin", 0.0, 2.0, 0.2, 0.5), ("core_size", "log", 0.1, 5.0, 0.25, 0.5),
                ("bloom", "lin", 0.0, 2.0, 0.1, 0.3), ("bloom_size", "log", 1.0, 40.0, 0.25, 0.5)]
# Match all's first stage: the sky's exposure and warmth and the haze's amount and warmth in one
# solve. The haze veils the sky and the sky's light colours the haze, so solved one after the
# other the sky takes the haze's share (and its warmth with the wrong sign) and the haze undoes
# it. Sliders are named "<kind>.<slider>"; keys: the sky away from the sun, and the far and mid
# land's contrast, brightness and warmth.
BASE_PARTS = (("sky", ("easy_exposure", "easy_warmth")), ("haze", ("easy_haze", "easy_warmth")))


def base_sliders():
    table = {"sky": SKY_SLIDERS, "haze": HAZE_SLIDERS}
    out = []
    for kind, names in BASE_PARTS:
        for s_ in table[kind]:
            if s_[0] in names:
                out.append((kind + "." + s_[0],) + tuple(s_[1:]))
    return out


BASE_RESIDUALS = (["sky brightness", "sky mid away L/sky", "sky low away R/B", "sky mid away R/B", "horizon away R/B",
                   "sky low away G/M", "sky mid away G/M"] +
                  ["%s %s %s" % (z, sd, f) for f in ("contrast", "L/sky", "R/B") for z in ("far", "mid")
                   for sd in ("toward sun", "away")])
BASE_PRIOR = (0.03, 0.003)
BASE_MIN_SKY_KEYS = 4   # fewer sky keys compared than this (or from one zone): the base is skipped


def base_sky_keys(ref):
    """The base stage's sky keys the reference shows (against the anchor it would share), or None
    when they can't pin the sky's two sliders: it needs 'sky brightness' (exposure) and a sky
    R/B (warmth). A deck can leave just those two, read off 'horizon away'."""
    keys = [k for k in BASE_RESIDUALS if k.startswith("sky") or k.startswith("horizon")]
    seen = [k for k, v in zip(keys, residuals(ref, ref, keys)) if v is not None]
    # (0.10.0 ran it on 'sky brightness' + 'horizon away R/B': one zone 29-35% clear for two
    # sliders, and the sky took exposure 0.81, warmth +0.37 on the demo deck.)
    anchor = common_anchor(ref, ref)
    zones = set(anchor if k == "sky brightness" else k.rsplit(" ", 1)[0] for k in seen)
    if len(seen) >= BASE_MIN_SKY_KEYS and len(zones) >= 2 and "sky brightness" in seen:
        return seen
    return None


GLOW_RESIDUALS = ["sun clip radius %W", "glow L(.25W)/L(.09W)", "glow L(.44W)/L(.09W)",
                  "sky low toward sun L/sky", "sky mid toward sun L/sky", "sky brightness"]


# Match clouds: EzCloudGen's Easy sliders (on its 'easy layer') on the sky's cloud statistics.
# Size and wisps are left to the artist: the statistics barely see size, and streaks are weak.
CLOUD_SLIDERS = [("easy_cover", "lin", -1.0, 1.0, 0.1, 0.3), ("easy_softness", "lin", -1.0, 1.0, 0.25, 0.5),
                 ("easy_underside", "lin", -1.0, 1.0, 0.25, 0.5), ("easy_lit", "lin", -1.0, 1.0, 0.3, 0.4)]
# Where the cloud is, not only how much: each sky zone's clear share (two decks of the same cover
# that hide different zones read apart; the matched comp mustn't hide the zones the reference shows).
CLEAR_SHARE_KEYS = ["%s clear share" % z for z in ("sky low away", "sky low toward sun", "sky mid away",
                                                   "sky mid toward sun", "horizon away", "horizon toward sun")]
CLOUD_RESIDUALS = ["cloud cover", "cloud dark L/sky", "cloud lit L/sky", "cloud thin share"] + CLEAR_SHARE_KEYS
CLOUD_PRIOR = (0.03, 0.003)   # the pull toward the start: firm at first, light at the end
# Cover first, on its own: it changes every other cloud number too.
CLOUD_FIRST = [(("easy_cover",), ["cloud cover"], 5)]
# Shares near 0 would make log ratios explode: compare them with this much added to both.
RES_OFFSET = dict([("cloud cover", 0.05), ("cloud thin share", 0.05), ("cloud streaks", 0.05)] +
                  # (0.5: a share moves in steps as cloud crosses the clear cut; planner r10's 0.15
                  # failed test_match_clouds' first round trip at 0.15 and 0.25. Only zones the
                  # reference compares, see residuals())
                  [("%s clear share" % z, 0.5) for z in ("sky low away", "sky low toward sun", "sky mid away",
                                                          "sky mid toward sun", "horizon away", "horizon toward sun")])


def _value(d, k):
    if k in d:
        return d[k]
    if k.startswith("glow ") and len(k.split()) == 3:
        # "glow L/sky far": how much brighter the zone is toward the sun than away.
        _, what, z = k.split()
        a, b = "%s toward sun %s" % (z, what), "%s away %s" % (z, what)
        if a in d and b in d and d[b] > 1e-6:
            return d[a] / d[b]
        return None
    return d.get(k)


# The clear sky's brightness anchor: the first of these zones that both sides show (clear enough
# and not clipped). 'sky brightness' and every L/sky key are read against it, the same zone on
# both sides, so a deck that hides the low sky away from the sun doesn't take them all out.
ANCHOR_ZONES = ("sky low away", "sky mid away", "horizon away", "horizon toward sun")
ANCHOR_CLIP = 0.97   # a zone this bright (display) is clipped: no anchor, no L/sky


def common_anchor(ref, comp):
    """The anchor zone both descriptors show, or None (an old look without raw L: as stored)."""
    for z in ANCHOR_ZONES:
        a, b = ref.get(z + " raw L"), comp.get(z + " raw L")
        if a is None or b is None:
            continue
        if a == a and b == b and 1e-6 < a < ANCHOR_CLIP and 1e-6 < b < ANCHOR_CLIP:
            return z
    return None


def _anchored(d, k, z):
    """k read against anchor zone z (raw L on d), or None when it can't be."""
    if k == "sky brightness":
        return d.get(z + " raw L")
    tag = k[:-len(" L/sky")]
    if tag == z:
        return None   # the anchor against itself
    v, a = d.get(tag + " raw L"), d.get(z + " raw L")
    if v is None or a is None or v != v or a != a or a <= 1e-6 or v >= ANCHOR_CLIP:
        return None
    return v / a


def residuals(ref, comp, keys):
    out = []
    z = common_anchor(ref, comp)
    for k in keys:
        if z is not None and (k == "sky brightness" or (k.endswith(" L/sky") and not k.startswith("cloud")
                                                         and not k.startswith("glow"))):
            r, c = _anchored(ref, k, z), _anchored(comp, k, z)
        elif k.endswith(" contrast") and max(ref.get(k[:-9] + " raw L") or 0.0,
                                             comp.get(k[:-9] + " raw L") or 0.0) >= ANCHOR_CLIP:
            r, c = None, None   # a clipped zone has no contrast to compare
        elif k.endswith(" clear share") and (ref.get(k) is None or ref.get(k) != ref.get(k) or
                                             ref.get(k) < CLEAR_MIN_SHARE):
            r, c = None, None   # a zone the reference doesn't compare: where its cloud is, is moot
        elif z is not None and k.endswith(" detail") and (k[:-7] + " raw detail") in ref:
            ra, ca = ref.get(z + " raw L"), comp.get(z + " raw L")
            rd, cd = ref.get(k[:-7] + " raw detail"), comp.get(k[:-7] + " raw detail")
            r = rd / ra if rd is not None else None
            c = cd / ca if cd is not None else None
        elif z is not None and k.startswith("glow ") and len(k.split()) == 3:
            _, what, zz = k.split()
            if what == "L/sky":
                # toward / away of the same band: no anchor needed, raw L on both sides
                tw_r, aw_r = ref.get("%s toward sun raw L" % zz), ref.get("%s away raw L" % zz)
                tw_c, aw_c = comp.get("%s toward sun raw L" % zz), comp.get("%s away raw L" % zz)
                ok_ = all(x is not None and x == x for x in (tw_r, aw_r, tw_c, aw_c)) and \
                    max(tw_r, aw_r, tw_c, aw_c) < ANCHOR_CLIP and min(aw_r, aw_c) > 1e-6
                r = tw_r / aw_r if ok_ else None
                c = tw_c / aw_c if ok_ else None
            else:
                r, c = _value(ref, k), _value(comp, k)
        else:
            r, c = _value(ref, k), _value(comp, k)
        floor = 0.02 if "contrast" in k else 1e-6
        off = RES_OFFSET.get(k, 0.0)
        if r is None or c is None or r != r or c != c or r + off <= floor or c + off <= 1e-6:
            out.append(None)
        else:
            out.append(_math.log((c + off) / (r + off)))
    return out


def _solve(a, b):
    """Solve a x = b (small, dense) by Gaussian elimination with pivoting."""
    n = len(b)
    m = [list(a[i]) + [b[i]] for i in range(n)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        if abs(m[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-12 else 0.0 for i in range(n)]


SETTLED = (0.05, 0.10)   # a match that starts within 5% typical, every zone within 10%, doesn't run


def solve_staged(ref, sliders, keys, get, set_and_measure, first=(), max_renders=30, settled=None, min_keys=1,
                 **kw):
    # (kw: prior, prior_end, tol, stall, log, stop, jac, hold - see solve_joint)
    """solve_joint, after first solving each (slider names, keys, renders) of 'first' on its own.
    For a slider that moves everything (cloud cover changes how dark and thin the clouds read
    too), so the joint solve starts near its answer instead of chasing it with the others.
    A render asked for the settings already on the tools (a stage's last measure, the next
    stage's first) is not made again."""
    names = [s_[0] for s_ in sliders]
    orig = dict((n, get(n)) for n in names)
    seen, last, made = [], [None, None], [0]

    def measure(values):
        state = dict((n, get(n)) for n in names)
        if values:
            state.update(values)
        key = tuple(sorted(state.items()))
        if last[0] == key:
            return last[1]
        d = set_and_measure(values)
        made[0] += 1
        last[0], last[1] = key, d
        if not seen:
            seen.append(d)   # the comp as the artist left it
        return d

    # Settled already, or too few zones to go by: nothing moves.
    c0 = measure(None)
    r0 = residuals(ref, c0, keys)
    e0 = [x for x in r0 if x is not None]
    rms0 = (sum(x * x for x in e0) / max(len(e0), 1)) ** 0.5
    why = None
    if len(e0) < max(1, min_keys):
        why = "too few keys"
    elif settled and rms0 <= settled[0] and max([abs(x) for x in e0] or [0.0]) <= _math.log(1 + settled[1]):
        why = "settled"
    if why:
        return ([(n, orig[n], orig[n]) for n in names], c0,
                {"rms before": rms0, "rms after": rms0, "renders": made[0], "why": why, "budget": False, "jac": None,
                 "keys": [k for k, x in zip(keys, r0) if x is not None], "before": e0, "after": e0})
    for sub, sub_keys, n_r in first:
        sl = [s_ for s_ in sliders if s_[0] in sub]
        solve_joint(ref, sl, sub_keys, get, measure, max_renders=n_r, **dict(kw, prior_end=None, jac=None))
    rows, comp, sm = solve_joint(ref, sliders, keys, get, measure,
                                 max_renders=max(len(names) + 3, max_renders - made[0] + 1), **kw)
    if first:
        r0 = residuals(ref, seen[0], keys)
        use = [keys.index(k) for k in sm["keys"]]
        sm["before"] = [r0[i] if r0[i] is not None else 0.0 for i in use]
        sm["rms before"] = (sum(x * x for x in sm["before"]) / max(len(use), 1)) ** 0.5
    sm["renders"] = made[0]
    return [(n, orig[n], b) for n, a, b in rows], comp, sm


LOST_KEY = 0.10      # added to the miss of a key a try loses
GUARD_LOSS = 1       # a try may hide at most this many of the guard keys
FREEZE_MOVE = 0.01   # a slider whose probe moves no key by this much (log ratio) is left alone
CLAMPED_GAIN = 0.02  # a step cut to its largest size is kept only if the rms falls this much


def _frozen(J, names, spec):
    """Sliders whose probe step moves no key by FREEZE_MOVE: a near-flat slope is noise, and
    Gauss-Newton would answer it with the largest step allowed."""
    return [max([abs(x) for x in J[j]] or [0.0]) * abs(spec[n][4]) < FREEZE_MOVE for j, n in enumerate(names)]


def solve_joint(ref, sliders, keys, get, set_and_measure, max_renders=30, prior=0.004, tol=0.03, stall=4, log=None,
                prior_end=None, stop=None, jac=None, hold=(), guard_keys=None):
    """set_and_measure(values or None) -> comp descriptor; values: {slider: value}.

    Damped Gauss-Newton on every zone's log ratio. The Jacobian is measured once by forward
    differences (one render per slider), then kept up to date with Broyden's rank-one update
    from each new render, and measured again only when a step fails. 'prior' gently pulls the
    sliders back toward where the artist started, so a look the sliders can't reach doesn't run
    them to their ends. With prior_end, the pull starts at 'prior' and halves with each kept step
down to prior_end: firm while the sliders that look alike sort themselves out, then light so
the last steps can close the gap. A slider that moves none of the keys it is solved on (glow
and halo with the sun out of frame) is left where it is. stop() (a time budget) ends the search
once the Jacobian has been measured and one step tried. jac: an earlier summary's "jac"
(same sliders and keys, started within one probe step of here) is used instead of measuring
the Jacobian again. hold: sliders whose pull stays at 'prior' while the others' eases (glow and
halo when an EzSunGlow does the glow). guard_keys: keys (SKY_RESIDUALS) a try mustn't hide: one
that compares over GUARD_LOSS fewer of them than where the search stands is a failed step, and a
final measure that does puts the sliders back ("it would hide sky the reference shows").
Returns (rows, comp, summary)."""
    log = log or (lambda s: None)
    stop = stop or (lambda: False)
    stopped = [False]
    names = [s_[0] for s_ in sliders]
    spec = dict((s_[0], s_) for s_ in sliders)
    k = len(names)

    def to_u(n, v):
        return _math.log(max(v, 1e-6)) if spec[n][1] == "log" else v

    def to_x(n, u):
        return _math.exp(u) if spec[n][1] == "log" else u

    start = [to_u(n, get(n)) for n in names]
    lo = [to_u(n, spec[n][2]) for n in names]
    hi = [to_u(n, spec[n][3]) for n in names]
    renders = [1]
    comp0 = set_and_measure(None)
    r0 = residuals(ref, comp0, keys)
    use = [i for i, v in enumerate(r0) if v is not None]
    lost_at = {}   # key -> the try that lost it (cloud hid its zone, a clipped zone...)
    here = [None]  # the residuals where the search stands, for keys a try loses

    def vec(r, note=False):
        # A key a try loses keeps the miss it had where the search stood, plus LOST_KEY: hiding
        # a zone isn't matching it (as 0.0 it counted as matched, and the search walked into it).
        out = []
        for j, i in enumerate(use):
            if r[i] is not None:
                out.append(r[i])
            else:
                last = here[0][j] if here[0] is not None else 0.0
                out.append(last + (LOST_KEY if last >= 0 else -LOST_KEY))
                if note:
                    lost_at.setdefault(keys[i], renders[0])
        return out

    def seen(d):
        if not guard_keys:
            return 0
        return len([v for v in residuals(ref, d, list(guard_keys)) if v is not None])

    g_here = [seen(comp0)]
    g_try = [g_here[0]]

    def run(u):
        renders[0] += 1
        d = set_and_measure(dict((n, to_x(n, v)) for n, v in zip(names, u)))
        g_try[0] = seen(d)
        return vec(residuals(ref, d, keys))

    m = len(use)
    pr = [prior]

    def pw(a):
        return prior if names[a] in hold else pr[0]

    def cost(e, u):
        return sum(x * x for x in e) / max(m, 1) + sum(pw(a) * (u[a] - start[a]) ** 2 for a in range(k))

    def jacobian(u, e):
        J = []
        for j, n in enumerate(names):
            d = spec[n][4] if u[j] + spec[n][4] <= hi[j] else -spec[n][4]
            uj = list(u)
            uj[j] += d
            ej = run(uj)
            J.append([(a - b) / d for a, b in zip(ej, e)])
        return J   # J[slider][residual]

    u, e = list(start), vec(r0)
    here[0] = e
    first = list(e)
    c = cost(e, u)
    J = None
    if jac and jac.get("names") == names and jac.get("keys") == [keys[i] for i in use] and \
            all(abs(a - b) <= spec[n][4] for n, a, b in zip(names, u, jac.get("u", []))) and \
            len(jac.get("u", [])) == k:
        J = [list(col) for col in jac["J"]]
        frozen = _frozen(J, names, spec)
        log("using the Jacobian of the last match")
    lam = 0.1
    fresh = False
    best_at, best_c = renders[0], c   # stop once a few renders bring no real gain
    if J is None:
        frozen = [False] * k
    J_measured = [J is not None]
    why = None
    if m == 0:
        why = "no keys"
    while m and renders[0] < max_renders and max([abs(x) for x in e] or [0]) >= tol:
        # The budget ends the search once a step has been tried, and before a costly re-measure.
        if ((J is not None and renders[0] > k + 2) or (J is None and J_measured[0])) and stop():
            log("stopping: the time budget is spent")
            stopped[0] = True
            why = "budget"
            break
        if renders[0] - best_at >= stall:
            log("stopping: no real gain in the last %d renders" % stall)
            why = "stall"
            break
        if J is None:
            if J_measured[0] and renders[0] + k >= max_renders:
                why = "renders"
                break   # no renders left to measure it again and step
            J_measured[0] = True
            J = jacobian(u, e)
            best_at = max(best_at, renders[0])   # probing the slopes isn't a try that failed
            fresh = True
            frozen = _frozen(J, names, spec)
        if all(frozen):
            why = "no response"
            break
        jtj = [[sum(J[a][i] * J[b][i] for i in range(m)) / m for b in range(k)] for a in range(k)]
        jte = [sum(J[a][i] * e[i] for i in range(m)) / m for a in range(k)]
        A = [[jtj[a][b] + (lam * jtj[a][a] + pw(a) if a == b else 0.0) for b in range(k)] for a in range(k)]
        g = [-(jte[a] + pw(a) * (u[a] - start[a])) for a in range(k)]
        for a in range(k):
            if frozen[a]:
                A[a] = [0.0] * k
                A[a][a] = 1.0
                g[a] = 0.0
                for b in range(k):
                    if b != a:
                        A[b][a] = 0.0
        step = _solve(A, g)
        clamped = any(abs(s_) > spec[n][5] for n, s_ in zip(names, step))
        step = [max(-spec[n][5], min(spec[n][5], s_)) for n, s_ in zip(names, step)]
        u1 = [max(l_, min(h_, a + b)) for a, b, l_, h_ in zip(u, step, lo, hi)]
        du = [a - b for a, b in zip(u1, u)]
        if max(abs(x) for x in du) < 1e-4:
            pushed = [j for j in range(k) if not frozen[j] and abs(step[j]) > 1e-4 and
                      (u[j] <= lo[j] + 1e-6 or u[j] >= hi[j] - 1e-6)]
            why = "at a limit: " + ", ".join(names[j] for j in pushed) if pushed else "converged"
            break
        e1 = run(u1)
        c1 = cost(e1, u1)
        log("render %d: rms %.3f -> %.3f (%s)" % (renders[0], cost(e, u) ** 0.5, c1 ** 0.5, ", ".join(
            "%s %.2f" % (n.replace("easy_", ""), to_x(n, v)) for n, v in zip(names, u1))))
        # Broyden: correct the Jacobian along the step just taken.
        dd = sum(x * x for x in du)
        pred = [sum(J[j][i] * du[j] for j in range(k)) for i in range(m)]
        for j in range(k):
            for i in range(m):
                J[j][i] += (e1[i] - e[i] - pred[i]) * du[j] / dd
        # A step cut to its largest size on a slope that may be noise: kept only for a real gain.
        better = c1 < c and (not clamped or c1 ** 0.5 <= (1.0 - CLAMPED_GAIN) * c ** 0.5) and \
            g_try[0] >= g_here[0] - GUARD_LOSS
        if better:
            if c1 < 0.98 * best_c:
                best_at, best_c = renders[0], c1
            u, e, c = u1, e1, c1
            here[0] = e
            g_here[0] = g_try[0]
            if prior_end is not None and pr[0] > prior_end:
                pr[0] = max(prior_end, pr[0] / 2.0)
                c = cost(e, u)
            lam = max(lam / 3.0, 0.01)
            fresh = False
        else:
            lam *= 4.0
            if fresh and lam > 10:
                why = "no better step"
                break
            if not fresh:
                J = None   # measure it again where we are
    if why is None:
        why = "converged" if max([abs(x) for x in e] or [0]) < tol else "renders"
    if why == "converged" or why == "renders" or why == "stall":
        # A slider the search ran into its end is worth naming whatever stopped it.
        ends = [n for j, n in enumerate(names) if not frozen[j] and (u[j] <= lo[j] + 1e-6 or u[j] >= hi[j] - 1e-6)
                and abs(u[j] - start[j]) > 1e-6]
        if ends and why != "converged":
            why += "; at a limit: " + ", ".join(ends)
    final_comp = set_and_measure(dict((n, to_x(n, v)) for n, v in zip(names, u)))
    renders[0] += 1
    if guard_keys and seen(final_comp) < seen(comp0) - GUARD_LOSS and u != start:
        log("putting the sliders back: the step would hide sky the reference shows")
        why = "would hide sky"
        u = list(start)
        final_comp = set_and_measure(dict((n, to_x(n, v)) for n, v in zip(names, u)))
        renders[0] += 1
    rf = residuals(ref, final_comp, keys)
    final = vec(rf, note=True)
    lost = [keys[i] for i in use if rf[i] is None]
    rows = [(n, to_x(n, a), to_x(n, b)) for n, a, b in zip(names, start, u)]
    summary = {"rms before": (sum(x * x for x in first) / max(m, 1)) ** 0.5,
               # lost keys count at their penalised miss (hiding the worst zone isn't a gain);
               # they are also named in "lost"
               "rms after": (sum(x * x for x in final) / max(m, 1)) ** 0.5,
               "lost": lost,
               "renders": renders[0], "keys": [keys[i] for i in use], "before": first, "after": final,
               "budget": stopped[0], "why": why,
               "jac": {"names": names, "keys": [keys[i] for i in use], "u": list(u), "J": J} if J else None}
    return rows, final_comp, summary


def pinned_sliders(ref, keys, state, set_and_measure, steps, min_rms=0.02):
    """Which sliders the picture pins at 'state': each slider moved by its step (its tolerance)
    changes the keys' log ratios by a vector; a slider is pinned when what the other sliders'
    vectors can't explain of its own (least squares) is at least min_rms (rms over the keys).
    steps: {slider: (step, 'lin' or 'log')}. Returns {slider: unexplained rms}."""
    names = list(steps)
    base = set_and_measure(dict(state))
    r0 = residuals(ref, base, keys)
    use = [i for i, v in enumerate(r0) if v is not None]
    cols = {}
    for n in names:
        st, space = steps[n]
        v = state[n] * _math.exp(st) if space == "log" else state[n] + st
        r = residuals(ref, set_and_measure(dict(state, **{n: v})), keys)
        cols[n] = [(r[i] if r[i] is not None else 0.0) - r0[i] for i in use]
    set_and_measure(dict(state))
    out = {}
    m = max(len(use), 1)
    for n in names:
        others = [cols[o] for o in names if o != n]
        y = cols[n]
        if others:
            a = [[sum(p * q for p, q in zip(oa, ob)) for ob in others] for oa in others]
            for i in range(len(a)):
                a[i][i] += 1e-9
            b = [sum(p * q for p, q in zip(oa, y)) for oa in others]
            c = _solve(a, b)
            y = [yi - sum(cj * oc[i] for cj, oc in zip(c, others)) for i, yi in enumerate(y)]
        out[n] = (sum(x * x for x in y) / m) ** 0.5
    return out


def worth_keeping(sm):
    """A match is kept when its typical miss fell by a tenth, or when its worst zone fell by
    almost a third and the typical miss didn't rise (one zone fixed, the rest held)."""
    before, after = sm["rms before"], sm["rms after"]
    if after <= 0.9 * before:
        return True
    wb = max([abs(x) for x in sm.get("before", [])] or [0.0])
    wa = max([abs(x) for x in sm.get("after", [])] or [0.0])
    return after <= before and wa <= 0.7 * wb


def correct_draft(desc, corr):
    """A draft try's numbers, as the same settings read at full quality (per key, the ratio the
    start state showed between the two)."""
    out = dict(desc)
    for k, f in corr.items():
        v = out.get(k)
        if v is not None and v == v:
            out[k] = v * f
    return out


def draft_ratio(full, draft):
    """Per key full / draft at the same settings, for correct_draft (kept within 0.5..2)."""
    corr = {}
    for k, f in full.items():
        d = draft.get(k)
        if isinstance(f, (int, float)) and isinstance(d, (int, float)) and f == f and d == d and abs(d) > 1e-6 \
                and abs(f) > 1e-6 and (f > 0) == (d > 0):
            corr[k] = max(0.5, min(2.0, f / d))
    return corr


# ----------------------------------------------------------------------------- looks
# A look is what a matched shot leaves behind: the reference's descriptor (numbers only, no
# pixels), the Easy slider values the matches found, and a card in words. A stored target
# stands in for the reference image, so the match buttons can run with no reference plugged in.
LOOK_VERSION = 1


def _json_safe(v):
    """NaN and inf as None (JSON has no NaN), recursively."""
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None
    if isinstance(v, dict):
        return dict((k, _json_safe(x)) for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    return v


def look_pack(name, target, notes="", tools=None, card=None, saved="", version=""):
    """A look as a plain dict, ready for json.dumps."""
    frame = {"sun height": target.get("sun height"), "sun x": target.get("sun x"),
             "sun in frame": target.get("sun height") == target.get("sun height")}
    return _json_safe({"ezlook": LOOK_VERSION, "name": name, "notes": notes, "saved": saved,
                       "ezmatch": version, "target": dict(target), "frame": frame,
                       "tools": tools or {}, "card": card or {}})


def look_dumps(look):
    import json
    return json.dumps(_json_safe(look), indent=1, sort_keys=True)


def look_unpack(text):
    """A look from its JSON text (or dict). The target's missing numbers come back as NaN, as
    describe() leaves them. Unknown keys are kept; a newer look format is refused."""
    import json
    look = json.loads(text) if isinstance(text, str) else dict(text)
    if not isinstance(look, dict) or "ezlook" not in look or not isinstance(look.get("target"), dict):
        raise ValueError("this isn't an EzMatch look")
    if int(look["ezlook"]) > LOOK_VERSION:
        raise ValueError("this look was saved by a newer EzMatch (look format %s); update EzMatch to load it"
                         % look["ezlook"])
    look["target"] = dict((k, float("nan") if v is None else v) for k, v in look["target"].items())
    look.setdefault("tools", {})
    look.setdefault("card", {})
    look.setdefault("notes", "")
    return look


def look_card_text(look):
    """The look's card in words: what it is, what the matches did, what they left."""
    out = [look.get("name") or "(unnamed look)"]
    if look.get("notes"):
        out.append(look["notes"])
    t = look.get("target", {})
    sh = t.get("sun height")
    if sh is not None and sh == sh:
        out.append("Sun %.2f of the frame above the horizon." % sh)
    else:
        out.append("Sun out of frame.")
    cc = t.get("cloud cover")
    if cc is not None and cc == cc:
        out.append("Cloud cover %.0f%%." % (100 * cc))
    for kind, e in sorted(look.get("card", {}).get("matches", {}).items()):
        moved = sorted(e.get("rows", []), key=lambda r: -abs(r[2] - r[1]))[:3]
        out.append("match %s: miss %.0f%% -> %.0f%%%s" % (
            kind, 100 * e.get("before", 0), 100 * e.get("after", 0),
            (" (" + ", ".join("%s %+.2f" % (r[0].replace("easy_", ""), r[2] - r[1]) for r in moved) + ")") if moved else ""))
    left = look.get("card", {}).get("left") or []
    if left:
        out.append("Left over: " + ", ".join(left[:3]) + " (another node or the scene).")
    tools = look.get("tools", {})
    for kind in sorted(tools):
        sl = tools[kind].get("sliders", {})
        if sl:
            out.append("%s %s: %s" % (kind, tools[kind].get("node", ""),
                                      ", ".join("%s %.2f" % (k.replace("easy_", ""), v) for k, v in sorted(sl.items())
                                                if v is not None)))
    return "\n".join(out)


def look_warnings(look, comp=None):
    """Why a look may not carry over to this comp: different sun height, sun in frame or not,
    clouds not comparable."""
    t = look.get("target", {})
    w = []
    if comp:
        a, b = t.get("sun height"), comp.get("sun height")
        a_in, b_in = a is not None and a == a, b is not None and b == b
        if a_in != b_in:
            w.append("the look has the sun %s frame and this comp %s: the glow and sky-by-the-sun numbers "
                     "won't carry over" % ("in" if a_in else "out of", "in" if b_in else "out of"))
        elif a_in and abs(a - b) > 0.05:
            w.append("the sun sits %.2f of the frame %s here than in the look: sky and haze toward the sun "
                     "will differ" % (abs(a - b), "higher" if b > a else "lower"))
        x, y = t.get("sun x"), comp.get("sun x")
        if a_in and b_in and x is not None and y is not None and x == x and y == y and abs(x - y) > 0.1:
            w.append("the sun sits %.2f of the width further %s here than in the look: the sides toward and "
                     "away from the sun are framed differently" % (abs(x - y), "right" if y > x else "left"))
    cc = t.get("cloud cover")
    if cc is None or cc != cc:
        w.append("the look's sky was too grey to read clouds: match clouds is skipped")
    if _older(look.get("ezmatch") or "", "0.7.0"):
        w.append("the look was saved by EzMatch %s, which read %s: measure the shot again and save it "
                 "over, or the sky and cloud matches aim a little off"
                 % (look.get("ezmatch") or "before 0.6",
                    "the sky zones with their cloud in" if _older(look.get("ezmatch") or "", "0.6.0")
                    else "hazy or warm clear sky as a little cloud"))
    return w


def _older(v, than):
    """True when version string v is before 'than' (an empty v counts as older)."""
    def parts(x):
        out = []
        for p_ in x.split("."):
            try:
                out.append(int(p_))
            except ValueError:
                out.append(0)
        return out
    return not v or parts(v) < parts(than)
