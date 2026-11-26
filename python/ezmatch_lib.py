"""EzMatch measurement library: pure Python (no numpy), so it can live in a Nuke knob.

Everything works on a small proxy image: an object with .w, .h and .px, a flat list of
(r, g, b) tuples in display-referred 0-1 values (sRGB-encoded), row 0 at the TOP.
In Nuke the node Reformats ref and comp to PROXY_W wide (box filter), converts to sRGB, and
reads every pixel once with node.sample(); offline, ezmatch_offline.py does the same with PIL.

Flow:  sky = find_skyline(img); sun = find_sun(img, sky); reg = regions(img, sky, sun)
       d = describe(img, reg)                   # ~30 numbers, all framing-proof ratios
       rows = compare(d_ref, d_comp)            # readout rows, biggest miss first
"""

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


def ring(img, sky, sun, r_frac, width=0.012):
    """Mean L on a ring of radius r_frac * width round the sun, above the skyline."""
    if not sun["in_frame"]:
        return float("nan")
    w, h = img.w, img.h
    cx, cy = sun["x"] * w, sun["y"] * h
    r, dw = r_frac * w, max(1.0, width * w)
    vals = []
    y0, y1 = int(max(0, cy - r - dw)), int(min(h, cy + r + dw + 1))
    for y in range(y0, y1):
        for x in range(int(max(0, cx - r - dw)), int(min(w, cx + r + dw + 1))):
            d = ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2) ** 0.5
            if abs(d - r) < dw and y < sky["rows"][x] - 0.01 * h:
                vals.append(lum(img.at(x, y)))
    return mean(vals)


# ----------------------------------------------------------------------------- describe
def _lin(v):
    return ((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92


def _stats(img, pts, clear_sky=False):
    cs = [img.at(x, y) for x, y in pts]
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


def describe(img, reg, sky, sun):
    """The look descriptor. Every value is a ratio, so exposure, grade gain and framing
    change it little. Keys are stable names used by the readout."""
    st = {k: _stats(img, v, k.startswith("sky")) for k, v in reg.items() if v}
    anchor = st.get("sky_low_away", {}).get("L", float("nan"))
    det = detail_map(img)
    d = {}

    def put(k, v):
        d[k] = v

    put("sun x", sun["x"])
    put("sun height", (sky["row"] / img.h - sun["y"]) if sun["in_frame"] else float("nan"))
    put("sun clip radius %W", 100 * sun["clip_r"])
    r09 = ring(img, sky, sun, 0.09)
    put("glow L(.25W)/L(.09W)", ring(img, sky, sun, 0.25) / r09 if r09 == r09 else float("nan"))
    put("glow L(.44W)/L(.09W)", ring(img, sky, sun, 0.44) / r09 if r09 == r09 else float("nan"))
    for k in ("sky_low", "sky_mid", "horizon", "far", "mid", "near"):
        for side in ("sun", "away"):
            s = st.get(k + "_" + side)
            if not s:
                continue
            tag = "%s %s" % (k.replace("_", " "), "toward sun" if side == "sun" else "away")
            if k != "sky_low" or side != "away":
                put(tag + " L/sky", s["L"] / anchor)
            put(tag + " R/B", s["RB"])
            if k in ("far", "mid", "near"):
                put(tag + " contrast", s["contrast"])
                put(tag + " detail", mean([det[y * img.w + x] for x, y in reg[k + "_" + side]]) / anchor)
            if k in ("sky_low", "sky_mid"):
                put(tag + " G/M", s["GM"])
    return d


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


def sun_at(x_frac, y_frac, in_frame=True, clip_r=0.0):
    """A sun given by the artist's handle, as fractions of width and height from the top left."""
    return {"x": x_frac, "y": y_frac if in_frame else None, "in_frame": in_frame,
            "clip_r": clip_r, "conf": 1.0}


def detect(img):
    """First guess for the handles: (skyline line, sun). Each carries a confidence."""
    sky = find_skyline(img)
    left, right = fit_line(sky["rows"])
    return {"line": (left, right), "skyline_conf": sky["conf"], "sun": find_sun(img, sky)}


def analyse(img, bands=None, sky=None, sun=None):
    """Describe an image. sky / sun come from the handles when given, else from detection.
    With a sun handle, the clipped core is still measured round that point."""
    sky = sky or find_skyline(img)
    found = find_sun(img, sky)
    if sun is None:
        sun = found
    elif sun["in_frame"]:
        sun = dict(sun, clip_r=found["clip_r"] if found["in_frame"] and
                   abs(found["x"] - sun["x"]) < 0.05 and abs((found["y"] or 0) - sun["y"]) < 0.05 else 0.0)
    reg = regions(img, sky, sun, bands)
    return {"skyline": sky, "sun": sun, "desc": describe(img, reg, sky, sun)}


# ----------------------------------------------------------------------------- compare
# Tolerances: how far a value may sit from the reference and still "match", as a ratio
# (values are ratios) or, for keys in ABS_TOL, an absolute difference.
REL_TOL = 0.10
REL_TOL_BY_FAMILY = {"contrast": 0.15, "detail": 0.20}
ABS_TOL = {"sun clip radius %W": 1.0}
# Framing, not look: reported so the artist knows, never counted as a miss.
INFO_ONLY = ("sun x", "sun height")

# Artist words and the slider to move, per measurement family.  Each entry:
# (substring of key, what "too high" means, what "too low" means, fix if high, fix if low)
ADVICE = [
    ("detail", "too crisp/sharp", "too soft",
     "raise haze or texture softness", "lower haze, raise texture detail"),
    ("contrast", "too crisp", "too flat",
     "raise haze (EzDepthHaze) or lower 'haze fades by'", "lower haze (EzDepthHaze)"),
    (" L/sky", "too bright", "too dark", "lower exposure / haze (EzDepthHaze)",
     "raise exposure (EzDepthHaze) or haze"),
    ("R/B", "too warm", "too cool", "lower warmth", "raise warmth"),
    ("G/M", "too green", "too magenta", "lower sky depth / raise ozone (EzAtmosScatter)",
     "raise sky depth (EzAtmosScatter)"),
    ("glow", "glow too wide", "glow too tight", "lower glow size", "raise glow size"),
    ("clip radius", "sun core too big", "sun core too small", "lower sun strength / glow",
     "raise sun strength / glow"),
    ("sun", "sun too far right/low", "sun too far left/high", "move sun", "move sun"),
]


def compare(ref, comp, top=8):
    rows = []
    for k, rv in ref.items():
        cv = comp.get(k)
        if cv is None or rv != rv or cv != cv:
            rows.append({"key": k, "ref": rv, "yours": cv, "miss": 0.0, "verdict": "not compared"})
            continue
        if k in INFO_ONLY:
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
            for sub, hi, lo, fhi, flo in ADVICE:
                if sub in k:
                    verdict, fix = (hi, fhi) if miss > 0 else (lo, flo)
                    break
        rows.append({"key": k, "ref": rv, "yours": cv, "miss": miss, "verdict": verdict, "fix": fix})
    rows.sort(key=lambda r: -abs(r["miss"]))
    return rows


def format_rows(rows, top=8):
    out = []
    for r in rows[:top]:
        if r["verdict"] in ("ok", "not compared", "info"):
            continue
        out.append("%-34s %6.3f vs %6.3f  %s: %s" % (r["key"], r["yours"], r["ref"], r["verdict"], r["fix"]))
    return "\n".join(out) or "all measured zones within tolerance"


# ----------------------------------------------------------------------------- match (solve)
import math as _math

# What each EzDepthHaze Easy slider is matched on: the mean log ratio comp/ref of these
# measurements, which rises as the slider rises (sign +1) or falls (-1).
# 'space' says how the slider is searched: 'log' for multipliers, 'lin' for offsets.
HAZE_STAGE = [
    # (slider, measurement keys, sign, space, low, high, first step)
    ("easy_haze", ["far toward sun contrast", "far away contrast", "mid toward sun contrast",
                   "mid away contrast"], -1, "log", 0.1, 8.0, 0.4),
    ("easy_exposure", ["far toward sun L/sky", "far away L/sky", "mid toward sun L/sky", "mid away L/sky"],
     +1, "lin", -4.0, 4.0, 0.5),
    ("easy_warmth", ["far toward sun R/B", "far away R/B", "mid toward sun R/B", "mid away R/B"],
     +1, "lin", -1.0, 1.0, 0.25),
    ("easy_glow", ["glow far", "glow mid"], +1, "log", 0.2, 5.0, 0.3),
]


def _objective(ref, comp, keys):
    """Mean log(comp / ref) over keys both sides have. 'glow far' / 'glow mid' are derived:
    how much brighter the land toward the sun is than away from it."""
    vals = []
    for k in keys:
        if k.startswith("glow "):
            z = k.split()[1]
            a, b = "%s toward sun L/sky" % z, "%s away L/sky" % z
            if all(x in ref and x in comp for x in (a, b)):
                r, c = ref[a] / max(ref[b], 1e-6), comp[a] / max(comp[b], 1e-6)
            else:
                continue
        else:
            r, c = ref.get(k), comp.get(k)
            if r is None or c is None:
                continue
        # Ratios of near-zero values are noise (a far zone with almost no contrast left).
        floor = 0.02 if "contrast" in k else 1e-6
        if r == r and c == c and r > floor and c > 1e-6:
            vals.append(_math.log(c / r))
    return mean(vals) if vals else None


def solve_stage(ref, stage, get, set_and_measure, tol=0.03, probes=4, passes=2, log=None):
    """Match sliders one at a time, each by a secant search on its objective.

    get(slider) -> current value; set_and_measure(slider, value) -> comp descriptor after the
    change. Returns [(slider, before, after, objective before, objective after, note)].
    Monotone objectives assumed (each slider checked to move its measurement the right way);
    a slider that hits its limit is left there and reported.
    """
    log = log or (lambda s: None)
    comp = set_and_measure(None, None)
    results = {}
    for p in range(passes):
        for name, keys, sign, space, lo, hi, step in stage:
            x0 = get(name)
            f0 = _objective(ref, comp, keys)
            if name not in results:
                results[name] = [name, x0, x0, f0, f0, ""]
            if f0 is None:
                results[name][5] = "not measured (zone missing)"
                continue
            if abs(f0) < tol:
                continue
            to_u = (lambda v: _math.log(max(v, 1e-6))) if space == "log" else (lambda v: v)
            to_x = (lambda u: _math.exp(u)) if space == "log" else (lambda u: u)
            u_lo, u_hi = to_u(lo), to_u(hi)
            u0 = to_u(x0)
            # First probe: a fixed step against the error.
            u1 = min(max(u0 - sign * step * (1 if f0 > 0 else -1) * min(3.0, abs(f0) / 0.1 + 0.5), u_lo), u_hi)
            best = (abs(f0), u0, comp, f0)
            for i in range(probes):
                if abs(u1 - u0) < 1e-6:
                    break
                comp1 = set_and_measure(name, to_x(u1))
                f1 = _objective(ref, comp1, keys)
                log("  %s %.3f -> objective %.3f" % (name, to_x(u1), f1 if f1 is not None else float("nan")))
                if f1 is None:
                    break
                if abs(f1) < best[0]:
                    best = (abs(f1), u1, comp1, f1)
                if abs(f1) < tol:
                    break
                slope = (f1 - f0) / (u1 - u0)
                if slope * sign <= 0 or abs(slope) < 1e-4:
                    # Moved the wrong way or not at all: this slider can't fix it here.
                    results[name][5] = "no effect on its measurement"
                    break
                u0, f0 = u1, f1
                u1 = min(max(u1 - f1 / slope, u_lo), u_hi)
            # Keep the best value seen.
            if abs(best[1] - to_u(get(name))) > 1e-9:
                comp = set_and_measure(name, to_x(best[1]))
            else:
                comp = best[2]
            results[name][2] = to_x(best[1])
            results[name][4] = best[3]
            at_limit = abs(best[1] - u_lo) < 1e-6 or abs(best[1] - u_hi) < 1e-6
            if at_limit and abs(best[3]) >= tol:
                results[name][5] = "hit the slider's limit"
    # The final error of every slider's measurement, on the final comp (a later slider can
    # move an earlier one's measurement a little).
    for name, keys, _, _, _, _, _ in stage:
        if name in results and results[name][3] is not None:
            results[name][4] = _objective(ref, comp, keys)
            if results[name][4] is not None and abs(results[name][4]) < tol:
                results[name][5] = ""
    return [tuple(results[n]) for n, _, _, _, _, _, _ in stage if n in results], comp
