"""EzDepthMatch's numbers, in plain Python (no numpy, no Nuke).

The problem: a plate's machine-learning depth (ML) is relative, 0 to 1. The matchmove's CG
render has true depth, but only where its geometry is. We fit one curve from ML to CG depth
using every pixel where both are trustworthy, and the node then applies that curve to the
whole frame with a plain expression (so it renders on the farm without Python).

The curve is a list of points (knots), (ml, z): straight lines between them, the last segment
carrying on past the far end (the same form as a hand-made "multi sample" remap). Before the
first point it carries on in log depth, so nothing nearer than the CG reaches 0.
It always rises (farther ML never gives nearer depth).

Grids are flat lists, top row first, w * h long. Depth z is in scene units (Planar Z).
"""
import math

MAX_KNOTS = 12
TAIL = 0.03


# ---- small statistics

def median(v):
    return quantile(v, 0.5)


def quantile(v, q):
    if not v:
        return 0.0
    s = sorted(v)
    pos = q * (len(s) - 1)
    i = int(math.floor(pos))
    j = min(i + 1, len(s) - 1)
    t = pos - i
    return s[i] * (1 - t) + s[j] * t


def _finite(v):
    return v is not None and not (math.isnan(v) or math.isinf(v))


# ---- the curve

def evaluate(knots, d):
    """Depth for ML value d: linear between knots, the end segments extended."""
    n = len(knots)
    if n == 0:
        return 0.0
    if n == 1:
        return knots[0][1]
    (x0, z0), (x1, z1) = knots[0], knots[1]
    if d < x0:
        # Nearer than the nearest CG: carry on in log depth with the first segment's slope, so
        # plate content in front of every CG comes out nearer but never at or under 0.
        return z0 * math.exp(max((d - x0) * (z1 - z0) / (x1 - x0) / max(z0, 1e-12), -50.0))
    i = 0
    while i < n - 2 and d >= knots[i + 1][0]:
        i += 1
    (x0, z0), (x1, z1) = knots[i], knots[i + 1]
    return z0 + (d - x0) * (z1 - z0) / (x1 - x0)


def _pav(vals, weights):
    """Pool-adjacent-violators: the closest non-decreasing sequence (weighted least squares)."""
    blocks = []  # [value, weight, count]
    for v, w in zip(vals, weights):
        blocks.append([v, w, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v2, w2, c2 = blocks.pop()
            v1, w1, c1 = blocks.pop()
            blocks.append([(v1 * w1 + v2 * w2) / (w1 + w2), w1 + w2, c1 + c2])
    out = []
    for v, w, c in blocks:
        out += [v] * c
    return out


def _bin_knots(pairs, n_points, min_per_bin):
    """Knots from depth-quantile bins: each bin's median ML and median CG depth, with its pixel
    count. Binned by the CG depth, which is exact, not by the ML, which is noisy: binning by a
    noisy value flattens the curve (the ML's noise would smear every bin into its neighbours)."""
    pts = sorted((p[1], p[0]) for p in pairs)
    if len(pts) < 2 * max(min_per_bin // 2, 2):
        return []
    n = len(pts)
    n_bins = max(2, min(n_points, n // max(min_per_bin, 1)))
    # The two end bins are thin (TAIL of the pixels each, at least min_per_bin), so the end
    # knots sit near the nearest and farthest CG instead of a wide bin's middle; past them the
    # curve carries on straight, which is only a guess. In between, bins are even steps of
    # log depth (even in relative terms, so a big near ground plane doesn't take every knot);
    # a bin with too few pixels joins the next.
    tail = min(max(TAIL, min_per_bin / float(n)), 0.25)
    lo_i, hi_i = int(tail * n), max(int((1 - tail) * n), int(tail * n) + 1)
    bounds = [0, lo_i]
    if n_bins > 2:
        z0, z1 = math.log(max(pts[lo_i][0], 1e-12)), math.log(max(pts[hi_i - 1][0], 1e-12))
        j = lo_i
        for k in range(1, n_bins - 2):
            cut = math.exp(z0 + (z1 - z0) * k / float(n_bins - 2))
            while j < hi_i and pts[j][0] < cut:
                j += 1
            bounds.append(j)
    bounds += [hi_i, n]
    chunks = []
    for a, b in zip(bounds, bounds[1:]):
        if b - a <= 0:
            continue
        if chunks and (b - a < min_per_bin or len(chunks[-1]) < min_per_bin) and a != hi_i and \
                chunks[-1] is not None and len(chunks) > 1:
            chunks[-1] = chunks[-1] + pts[a:b]
        else:
            chunks.append(pts[a:b])
    knots = []
    for chunk in chunks:
        knots.append([median([c[1] for c in chunk]), median([c[0] for c in chunk]), len(chunk)])
    return knots


def _monotone(knots):
    """Knots in depth order made into a rising curve: the ML must rise with depth (PAV on the
    ML), knots that end up at one ML pool into one, and knots closer in ML than a quarter of
    the average spacing merge (a slope over a tiny ML step is all noise)."""
    if len(knots) < 2:
        return knots
    d = _pav([k[0] for k in knots], [k[2] for k in knots])
    ks = [[dd, k[1], k[2]] for k, dd in zip(knots, d)]
    span = ks[-1][0] - ks[0][0]
    gap = max(span / (4.0 * len(ks)), 1e-6)
    pooled = [ks[0]]
    for k in ks[1:]:
        m = pooled[-1]
        if k[0] - m[0] < gap:
            w = m[2] + k[2]
            pooled[-1] = [(m[0] * m[2] + k[0] * k[2]) / w, (m[1] * m[2] + k[1] * k[2]) / w, w]
        else:
            pooled.append(k)
    if len(pooled) == 1:
        # The ML doesn't change over the CG: no slope to read. Keep a flat-ish pair of points.
        x, z0 = pooled[0][0], pooled[0][1]
        return [[x - 1e-3, z0, 1], [x + 1e-3, z0 * (1 + 1e-6) + 1e-9, 1]]
    rise = 1e-4 * max(abs(pooled[-1][1] - pooled[0][1]), 1e-6)
    for i in range(1, len(pooled)):
        if pooled[i][1] < pooled[i - 1][1] + rise:
            pooled[i][1] = pooled[i - 1][1] + rise
    return pooled


def fit(pairs, n_points=8, iterations=3, min_per_bin=25, reject=3.0):
    """Fit the curve to (ml, z, ...) pairs, robust to wrong pixels.

    Each pass bins the kept pairs by ML, takes median depth per bin, makes it rise, then drops
    pairs whose depth is off the curve by more than `reject` robust standard deviations
    (relative error, at least 2 %). Returns (knots as [(ml, z)], kept flags)."""
    n_points = max(2, min(int(n_points), MAX_KNOTS))
    keep = [True] * len(pairs)
    knots = []
    for it in range(iterations + 1):
        kept = [p for p, k in zip(pairs, keep) if k]
        k = _bin_knots(kept, n_points, min_per_bin)
        if len(k) < 2:
            break
        knots = _monotone(k)
        if it == iterations:
            break
        curve = [(a, b) for a, b, _ in knots]
        rel = [p[1] / max(evaluate(curve, p[0]), 1e-12) - 1.0 for p in pairs]
        mid = median([r for r, kk in zip(rel, keep) if kk])
        mad = median([abs(r - mid) for r, kk in zip(rel, keep) if kk])
        thr = max(reject * 1.4826 * mad, 0.02)
        keep = [abs(r - mid) <= thr for r in rel]
    return [(a, b) for a, b, _ in knots], keep


def refit_scale(knots, pairs, min_per_knot=10):
    """For keyed fits: the knots' ML positions stay, and each knot's depth is rescaled by the
    median ratio of CG to curve among the pairs nearest that knot (then made to rise again).
    Keeps the shape of the shot fit and follows a frame's drift."""
    if len(knots) < 2 or not pairs:
        return list(knots)
    ratios = [[] for _ in knots]
    for p in pairs:
        f = evaluate(knots, p[0])
        if f <= 0:
            continue
        i = min(range(len(knots)), key=lambda j: abs(knots[j][0] - p[0]))
        ratios[i].append(p[1] / f)
    all_r = [r for rs in ratios for r in rs]
    if not all_r:
        return list(knots)
    whole = median(all_r)
    out = []
    for (x, z), rs in zip(knots, ratios):
        s = median(rs) if len(rs) >= min_per_knot else whole
        out.append([x, z * s])
    # Same points as the shot fit (keys line up across frames); depths kept rising.
    rise = 1e-4 * max(abs(out[-1][1] - out[0][1]), 1e-6)
    for i in range(1, len(out)):
        out[i][1] = max(out[i][1], out[i - 1][1] + rise)
    return [(a, b) for a, b in out]


# ---- reading the grids

def detect_kinds(ml, cg, w, h):
    """(ml_flip, cg_inverse) from the numbers.

    CG: deep-to-image renders and ScanlineRender give 1/Z (values under 1 for anything farther
    than one scene unit); a straight Z pass gives distances. The middle covered value says which:
    below 1 reads as 1/Z (at Jeff's studio, decimetres, that is anything past 10 cm).
    ML: whichever direction makes depth rise with ML (rank correlation with true depth)."""
    vals = [v for v in cg if _finite(v) and 1e-9 < v < 1e9]
    if not vals:
        return False, False
    inverse = median(vals) < 1.0
    pts = []
    for i in range(0, w * h, max(1, (w * h) // 4000)):
        v, m = cg[i], ml[i]
        if _finite(v) and v > 0 and _finite(m):
            pts.append((m, 1.0 / v if inverse else v))
    return _rank_corr(pts) < 0, inverse


def _rank_corr(pts):
    if len(pts) < 3:
        return 0.0

    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        for k, i in enumerate(order):
            r[i] = float(k)
        return r
    a = ranks([p[0] for p in pts])
    b = ranks([p[1] for p in pts])
    n = len(pts)
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = math.sqrt(sum((x - ma) ** 2 for x in a))
    vb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return cov / max(va * vb, 1e-12)


def make_pairs(ml, cg, w, h, ml_flip=False, cg_inverse=False, sky_ml=0.99, margin=2, edge_tol=0.03):
    """(d, z, x, row) for every proxy pixel where both depths can be trusted.

    Dropped: pixels without CG (0, negative, inf, nan), ML at or past `sky_ml` (sky), and pixels
    within `margin` of a depth edge or of the CG's border. An edge is where 1/Z bends: across a
    flat surface 1/Z changes linearly on screen, even on a ground plane at a grazing angle, so
    a second difference over `edge_tol` of the value marks a silhouette (both renders are soft
    or misaligned there)."""
    inv = [None] * (w * h)
    for i, v in enumerate(cg):
        if _finite(v) and v > 0:
            inv[i] = v if cg_inverse else 1.0 / v
            if inv[i] < 1e-9:
                inv[i] = None  # "empty" written as a huge distance
    bad = [inv[i] is None for i in range(w * h)]
    edge = [False] * (w * h)
    for row in range(h):
        for x in range(w):
            i = row * w + x
            c = inv[i]
            if c is None:
                continue
            for dx, dy in ((1, 0), (0, 1)):
                if 0 < x < w - 1 if dx else 0 < row < h - 1:
                    a = inv[i - dx - dy * w]
                    b = inv[i + dx + dy * w]
                    if a is None or b is None or abs(a + b - 2 * c) > edge_tol * c:
                        edge[i] = True
    # Edge pixels sit next to the step already, so they take one ring less than the border.
    border = _dilate(bad, w, h, max(int(margin), 0))
    edges = _dilate(edge, w, h, max(int(margin) - 1, 0))
    grow = [a or b for a, b in zip(border, edges)]
    pairs = []
    for row in range(h):
        for x in range(w):
            i = row * w + x
            if grow[i]:
                continue
            m = ml[i]
            if not _finite(m):
                continue
            d = 1.0 - m if ml_flip else m
            if d >= sky_ml:
                continue
            pairs.append((d, 1.0 / inv[i], x, row))
    return pairs


def _dilate(mask, w, h, rings):
    for _ in range(rings):
        nxt = list(mask)
        for row in range(h):
            for x in range(w):
                i = row * w + x
                if mask[i]:
                    continue
                if (x > 0 and mask[i - 1]) or (x < w - 1 and mask[i + 1]) or \
                        (row > 0 and mask[i - w]) or (row < h - 1 and mask[i + w]):
                    nxt[i] = True
        mask = nxt
    return mask


# ---- the expression the node renders with (no Python at render time)

def expression(knot_names, ml_expr="d"):
    """Nuke expression text for the curve through knots named (ml_knob, z_knob), in order.
    Unused knots sit past ML 1 (2, 3, ...), so a chain of 'd < next' tests stops at the last
    real segment, which then carries on past the last point."""
    segs = []
    for i in range(len(knot_names) - 1):
        (x0, z0), (x1, z1) = knot_names[i], knot_names[i + 1]
        segs.append("%s+(%s-%s)*(%s-%s)/(%s-%s)" % (z0, ml_expr, x0, z1, z0, x1, x0))
    out = segs[-1]
    for i in range(len(segs) - 2, -1, -1):
        out = "%s<%s ? %s : (%s)" % (ml_expr, knot_names[i + 1][0], segs[i], out)
    (x0, z0), (x1, z1) = knot_names[0], knot_names[1]
    near = "%s*exp(max((%s-%s)*(%s-%s)/(%s-%s)/max(%s, 1e-12), -50))" % (z0, ml_expr, x0, z1, z0, x1, x0, z0)
    return "%s<%s ? %s : (%s)" % (ml_expr, x0, near, out)


def knob_values(knots):
    """The (ml, z) knob values for MAX_KNOTS slots: unused ones past the end, so the expression
    above never reaches them, with the last real segment's slope."""
    ks = list(knots)[:MAX_KNOTS]
    out = list(ks)
    if len(ks) >= 2:
        (x0, z0), (x1, z1) = ks[-2], ks[-1]
        slope = (z1 - z0) / (x1 - x0)
    else:
        slope = 0.0
    lx, lz = out[-1] if out else (0.0, 0.0)
    k = 1
    while len(out) < MAX_KNOTS:
        x = 2.0 + k
        out.append((x, lz + (x - lx) * slope))
        k += 1
    return out


# ---- the readout

def report(knots, pairs, kept, w, h, labels=None, to_metres=0.1, unit_name="m"):
    """Readout rows: (label, text). How well the curve fits the CG, where it doesn't, and
    what happens past the CG's depth range."""
    rows = []
    if len(knots) < 2:
        return [("fit", "Too few pixels where the CG and the ML can both be trusted. Check the "
                        "channels, and that the CG covers part of the frame.")]
    rel = []
    for p in pairs:
        f = evaluate(knots, p[0])
        rel.append((f - p[1]) / p[1])
    a = [abs(r) for r in rel]
    zs = [p[1] for p in pairs]
    rows.append(("fit", "%d pixels used (%.0f%% of the frame); %.0f%% didn't follow the curve and were left out "
                        "(edges, matchmove off, ML wrong)." % (
                            sum(kept), 100.0 * len(pairs) / max(w * h, 1),
                            100.0 * (1 - sum(kept) / float(max(len(pairs), 1))))))
    e_med = median([x for x, k in zip(a, kept) if k])
    e_p90 = quantile([x for x, k in zip(a, kept) if k], 0.9)
    z_mid = median(zs)
    rows.append(("error", "typical %.1f%% (%.2f %s at %.1f %s), 9 in 10 pixels within %.1f%%." % (
        100 * e_med, e_med * z_mid * to_metres, unit_name, z_mid * to_metres, unit_name, 100 * e_p90)))
    # By depth: near, middle, far thirds of the CG.
    cuts = [quantile(zs, 1 / 3.0), quantile(zs, 2 / 3.0)]
    for name, lo, hi in (("near", -1e30, cuts[0]), ("middle", cuts[0], cuts[1]), ("far", cuts[1], 1e30)):
        band = [(r, p[1]) for r, p, k in zip(rel, pairs, kept) if k and lo <= p[1] < hi]
        if len(band) < 10:
            continue
        bias = median([b[0] for b in band])
        z = median([b[1] for b in band])
        word = "too far" if bias > 0 else "too near"
        rows.append((name, "at %.1f %s: %.1f%% %s on average (%.2f %s)." % (
            z * to_metres, unit_name, abs(100 * bias), word, abs(bias) * z * to_metres, unit_name)))
    found = disagreements(knots, pairs, w, h, labels) if labels else []
    small = [f for f in found if not f[4]]
    # A bigger surface is only worth a line when no smaller one at its depths already explains it.
    found = small + [f for f in found if f[4] and not any(f[5] <= g[2] <= f[6] for g in small)]
    for nm, m, z, n, major, _, _ in found[:3]:
        if major:
            rows.append(("check", "%s, the surface at %.1f %s (%d pixels): the ML puts it %.0f%% %s than other CG at "
                                  "that depth. The fit follows this surface, the bigger one; if it is the one that's "
                                  "off, fix its matchmove or hold it out of the fit with the matte." % (
                                      nm, z * to_metres, unit_name, n, abs(100 * m), "farther" if m > 0 else "nearer")))
        else:
            rows.append(("check", "%s, the surface at %.1f %s (%d pixels): the ML puts it %.0f%% %s than the rest of "
                                  "the CG at that depth. The ML or the matchmove is off there." % (
                                      nm, z * to_metres, unit_name, n, abs(100 * m), "farther" if m > 0 else "nearer")))
    lo_d, hi_d = knots[0][0], knots[-1][0]
    rows.append(("range", "the CG covers ML %.3f to %.3f (%.1f to %.1f %s). Farther than that the curve carries "
                          "on with the last slope (type a far distance to cap it); nearer, nothing was measured, so "
                          "plate content in front of the CG is a guess." % (
                              lo_d, hi_d, knots[0][1] * to_metres, knots[-1][1] * to_metres, unit_name)))
    return rows


ZONES = [["top left", "top", "top right"], ["left", "middle", "right"],
         ["bottom left", "bottom", "bottom right"]]


def regions(cg, w, h, cg_inverse=False, tol=0.01):
    """Label grid splitting the CG into its surfaces (0 = no CG): neighbours join when 1/Z
    carries on smoothly (second difference under tol of the value; on a flat surface 1/Z is
    linear on screen, so a person standing on the ground splits from it at the feet)."""
    inv = [None] * (w * h)
    for i, v in enumerate(cg):
        if _finite(v) and v > 0:
            inv[i] = v if cg_inverse else 1.0 / v

    def smooth(i, j, k):
        a, b, c = inv[i], inv[j], inv[k]
        return a is not None and b is not None and c is not None and abs(a + c - 2 * b) <= tol * b

    def joins(i, j, step, lo, hi):
        # i and j side by side; check the bend on either side of the pair.
        if inv[i] is None or inv[j] is None:
            return False
        if abs(inv[i] - inv[j]) > 0.25 * max(inv[i], inv[j]):
            return False
        ok = True
        if i - step >= lo:
            ok = ok and smooth(i - step, i, j)
        if j + step < hi:
            ok = ok and smooth(i, j, j + step)
        return ok

    lab = [0] * (w * h)
    nxt = 0
    for start in range(w * h):
        if inv[start] is None or lab[start]:
            continue
        nxt += 1
        lab[start] = nxt
        stack = [start]
        while stack:
            i = stack.pop()
            x, y = i % w, i // w
            for j, step, lo, hi, side in ((i + 1, 1, y * w, (y + 1) * w, x < w - 1), (i - 1, 1, y * w, (y + 1) * w, x > 0),
                                          (i + w, w, 0, w * h, y < h - 1), (i - w, w, 0, w * h, y > 0)):
                if not side or lab[j] or inv[j] is None:
                    continue
                a, b = (i, j) if j > i else (j, i)
                if joins(a, b, step, lo, hi):
                    lab[j] = nxt
                    stack.append(j)
    return lab


def disagreements(knots, pairs, w, h, labels, min_px=40):
    """CG surfaces where the ML disagrees with the rest: [(where, relative error, depth, pixels,
    is the bigger side, depth from, depth to)],
    biggest first. Each surface (a person, a wall, the ground) is compared with the other
    surfaces at the same depths: an object the model has on its own curve (the person nearer
    than the ground they stand on) shows up even when it pulled the fit its way. A surface
    with nothing else at its depths is compared with the curve instead."""
    rel = [(evaluate(knots, p[0]) - p[1]) / p[1] for p in pairs]
    by = {}
    for k, p in enumerate(pairs):
        by.setdefault(labels[p[3] * w + p[2]], []).append(k)
    out = []
    for lab, idx in by.items():
        if len(idx) < min_px:
            continue
        zs = sorted(pairs[k][1] for k in idx)
        lo, hi = quantile(zs, 0.1) * 0.97, quantile(zs, 0.9) * 1.03
        mine = median([rel[k] for k in idx])
        others = [rel[k] for k in range(len(pairs)) if lo <= pairs[k][1] <= hi and labels[pairs[k][3] * w + pairs[k][2]] != lab]
        major = False
        if len(others) >= min_px:
            diff = mine - median(others)
            # The bigger side of a disagreement pulls the fit its way; it is reported as the one
            # the fit follows (the smaller side is reported on its own).
            major = len(others) < 0.8 * len(idx)
        else:
            diff = mine
        if abs(diff) <= 0.03:
            continue
        cx = sum(pairs[k][2] for k in idx) / float(len(idx))
        cy = sum(pairs[k][3] for k in idx) / float(len(idx))
        name = ZONES[min(int(3 * cy / h), 2)][min(int(3 * cx / w), 2)]
        out.append((name, diff, median(zs), len(idx), major, lo, hi))
    out.sort(key=lambda o: (o[4], -o[3] * abs(o[1])))
    return out


def curve_text(knots):
    return "\n".join("%.5f  %.5g" % (a, b) for a, b in knots)


def parse_curve(text):
    """Points from 'ml depth' lines (hand edits), sorted by ML; bad lines skipped."""
    out = []
    for line in text.replace(",", " ").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            out.append((float(parts[0]), float(parts[1])))
        except ValueError:
            continue
    out.sort()
    dedup = []
    for p in out:
        if dedup and abs(p[0] - dedup[-1][0]) < 1e-9:
            continue
        dedup.append(p)
    return dedup[:MAX_KNOTS]


# ---- over a frame range: one curve, and the ML's own drift as a gain and offset per frame

def invert(knots, z):
    """The ML value the curve maps to depth z (the curve rises, so this is unique)."""
    (x0, z0), (x1, z1) = knots[0], knots[1]
    if z < z0:
        s = (z1 - z0) / (x1 - x0)
        if s <= 0 or z <= 0:
            return x0
        return x0 + math.log(z / z0) * z0 / s
    for i in range(len(knots) - 1):
        (xa, za), (xb, zb) = knots[i], knots[i + 1]
        if z < zb or i == len(knots) - 2:
            return xa + (z - za) * (xb - xa) / max(zb - za, 1e-12)
    return knots[-1][0]


def fit_gain(knots, pairs, iterations=3, max_pairs=4000):
    """The frame's ML drift: (gain, offset) so that curve(gain * ml + offset) fits its CG best.
    The ML a model writes is renormalised per frame or per chunk; that drift is exactly a gain
    and offset on its 0-1 value. Robust least squares of the ML the curve wants for each CG
    depth against the ML the frame has, dropping pairs over 3 robust deviations."""
    if len(pairs) < 50 or len(knots) < 2:
        return 1.0, 0.0
    step = max(1, len(pairs) // max_pairs)
    pts = [(p[0], invert(knots, p[1])) for p in pairs[::step]]
    keep = [True] * len(pts)
    a, b = 1.0, 0.0
    for _ in range(iterations + 1):
        sel = [p for p, k in zip(pts, keep) if k]
        n = float(len(sel))
        if n < 20:
            break
        mx = sum(p[0] for p in sel) / n
        my = sum(p[1] for p in sel) / n
        sxx = sum((p[0] - mx) ** 2 for p in sel)
        if sxx < 1e-12:
            a, b = 1.0, my - mx
        else:
            a = sum((p[0] - mx) * (p[1] - my) for p in sel) / sxx
            b = my - a * mx
        res = [p[1] - (a * p[0] + b) for p in pts]
        mad = median([abs(r) for r, k in zip(res, keep) if k])
        thr = max(3 * 1.4826 * mad, 1e-4)
        keep = [abs(r) <= thr for r in res]
    if a <= 0:
        return 1.0, 0.0
    return a, b


def apply_gain(pairs, a, b):
    return [(a * p[0] + b,) + tuple(p[1:]) for p in pairs]


def fit_range(per_frame, n_points=8, rounds=2, max_pairs=60000):
    """One curve for a frame range plus each frame's (gain, offset).
    per_frame: [(frame, pairs)]. Alternates: curve on every frame's pairs (each corrected by its
    gain and offset), then each frame's gain and offset against that curve. The gains are
    centred so their median is 1 and offset 0 (the curve stays in the ML's own units).
    The curve is fitted on at most max_pairs of the pooled pairs (evenly thinned).
    Returns (knots, {frame: (a, b)}, kept flags over the thinned pooled pairs)."""
    ab = dict((f, (1.0, 0.0)) for f, _ in per_frame)
    knots, kept = [], []
    for r in range(rounds + 1):
        pooled = []
        total = sum(len(ps) for _, ps in per_frame)
        step = max(1, total // max_pairs)
        for f, ps in per_frame:
            pooled += apply_gain(ps[::step], *ab[f])
        knots, kept = fit(pooled, n_points)
        if len(knots) < 2 or r == rounds:
            break
        for f, ps in per_frame:
            ab[f] = fit_gain(knots, ps) if len(ps) >= 100 else ab[f]
        # Centre: the curve absorbs the median gain and offset.
        am = median([v[0] for v in ab.values()])
        bm = median([v[1] for v in ab.values()])
        ab = dict((f, (a / am, (b - bm) / am)) for f, (a, b) in ab.items())
    return knots, ab, kept


def _ab_miss(knots, ab1, ab2, probes):
    """Largest relative depth difference between two (gain, offset)s over probe ML values."""
    worst = 0.0
    for d in probes:
        z1 = evaluate(knots, ab1[0] * d + ab1[1])
        z2 = evaluate(knots, ab2[0] * d + ab2[1])
        worst = max(worst, abs(z1 - z2) / max(abs(z1), 1e-12))
    return worst


def choose_keys(knots, ab, tol=0.025):
    """Key frames for the (gain, offset) curves, like a camera tracker's: start from the first
    and last frame and keep adding the frame where straight interpolation between keys misses
    its own fit by most, until every frame is within tol (relative depth, over the curve's own
    ML range). A steady ML gets no keys: [] means one (gain, offset) for the shot."""
    frames = sorted(ab)
    if len(frames) < 2:
        return []
    probes = [k[0] for k in knots]
    mid = (median([ab[f][0] for f in frames]), median([ab[f][1] for f in frames]))
    if all(_ab_miss(knots, ab[f], mid, probes) <= tol for f in frames):
        return []
    keys = [frames[0], frames[-1]]

    def interp(f):
        i = max(j for j in range(len(keys)) if keys[j] <= f)
        if keys[i] == f or i == len(keys) - 1:
            return ab[keys[i]]
        f0, f1 = keys[i], keys[i + 1]
        t = (f - f0) / float(f1 - f0)
        return (ab[f0][0] + t * (ab[f1][0] - ab[f0][0]), ab[f0][1] + t * (ab[f1][1] - ab[f0][1]))

    while True:
        worst, wf = 0.0, None
        for f in frames:
            if f in keys:
                continue
            m = _ab_miss(knots, ab[f], interp(f), probes)
            if m > worst:
                worst, wf = m, f
        if wf is None or worst <= tol:
            return keys
        keys = sorted(keys + [wf])


def pick_points(knots, pairs, kept):
    """A pixel to show for each curve point: among the kept pairs, the one nearest the point
    (in ML and in relative depth). [(x, row)] on the grid, one per point."""
    out = []
    use = [p for p, k in zip(pairs, kept) if k] or pairs
    for x, z in knots:
        best = min(use, key=lambda p: max(abs(p[0] - x) / 0.01, abs(p[1] - z) / max(z, 1e-9) / 0.02))
        out.append((best[2], best[3]))
    return out


def knots_from_samples(samples):
    """Curve points straight from sampled (ml, z) pairs (a manual multi-sample fit): sorted by
    depth and made to rise. Pairs whose ML doesn't rise with depth are pooled."""
    ks = [[d, z, 1] for d, z in sorted(samples, key=lambda s: s[1])]
    return [(a, b) for a, b, _ in _monotone(ks)] if len(ks) >= 2 else []


def _crossings(v, lo_frac=0.1, hi_frac=0.9):
    """Width (samples) between the lo_frac and hi_frac levels of a profile, and the position of its mid level."""
    lo, hi = min(v), max(v)
    if hi - lo < 1e-9:
        return None, None
    if v[0] > v[-1]:
        v = [-x for x in v]
        lo, hi = -hi, -lo
    t = lambda f: lo + f * (hi - lo)

    def at(level):
        for i in range(len(v) - 1):
            if v[i] <= level <= v[i + 1] and v[i + 1] > v[i]:
                return i + (level - v[i]) / (v[i + 1] - v[i])
        return None
    a, b, m = at(t(lo_frac)), at(t(hi_frac)), at(t(0.5))
    if a is None or b is None or m is None:
        return None, None
    return abs(b - a), m


def suggest_edge(profiles):
    """Edge detail settings from profiles across ML edges. profiles: list of (ml, luma), each a list of
    samples one pixel apart through the edge (centre in the middle). Returns a dict or None:
    reach (px), detail (px), crisp, plus the medians used (ml_width, plate_width, offset, contrast in
    stops, noise in stops) and 'usable' (False when the plate has no more contrast at the edges than
    its own noise)."""
    rows = []
    for ml, luma in profiles:
        if len(ml) < 9 or len(luma) != len(ml):
            continue
        # The log floor follows the plate's own level, so a dim plate keeps its contrast.
        floor = max(1e-4, 0.02 * median(luma))
        lg = [math.log(max(x, 0.0) + floor, 2) for x in luma]
        wm, mid = _crossings(ml)
        wp, _ = _crossings(lg)
        if wm is None or wp is None:
            continue
        grad = [abs(lg[i + 1] - lg[i]) for i in range(len(lg) - 1)]
        steep = grad.index(max(grad)) + 0.5
        # Levels and grain are read in windows centred on the plate's own steepest step, clear of the edge.
        clear = max(wp, wm) / 2.0 + 1.0
        lo = [lg[i] for i in range(len(lg)) if i < steep - clear]
        hi = [lg[i] for i in range(len(lg)) if i > steep + clear]
        if len(lo) < 3 or len(hi) < 3:
            continue
        d2 = [abs(w[i + 1] - 2 * w[i] + w[i - 1]) for w in (lo, hi) for i in range(1, len(w) - 1)]
        noise = 1.4826 * median(d2) / math.sqrt(6.0)
        rows.append((wm, wp, abs(mid - steep), abs(sum(hi) / len(hi) - sum(lo) / len(lo)), noise))
    if len(rows) < 3:
        return None
    # Only depth edges where the plate has a real edge too (0.1 stop or more) tell how to cut it; the rest
    # (ML edges on a flat wall, say) would only measure grain.
    real = [r for r in rows if r[3] >= 0.1]
    if len(real) >= 3:
        rows = real
    wm, wp, off, c, s = [median([r[i] for r in rows]) for i in range(5)]
    reach = int(min(32, max(4, math.ceil(0.75 * wm + off + 2))))
    need = (8.0 * s / max(c, 1e-6) - 1.0) / 2.0
    detail = int(min(max(2, reach // 2), max(2, math.ceil(need), round(0.6 * wm))))
    crisp = min(8.0, max(1.0, (2 * detail + 1) / max(wp, 1.0)))
    return {"reach": reach, "detail": detail, "crisp": round(crisp, 1), "ml_width": wm, "plate_width": wp,
            "offset": off, "contrast": c, "noise": s, "edges": len(rows), "usable": len(real) >= 3 and c > 3.0 * s}


def fit_plane(pts):
    """Least-squares plane v = a + bx*u + by*w through points (u, w, v), u and w in -0.5..0.5. Returns
    (a, bx, by, mean u, mean w), or None when the points don't span a plane."""
    n = float(len(pts))
    if n < 12:
        return None
    for c in (0, 1):  # the points must spread across the frame, or the slope is extrapolated
        mu = sum(p[c] for p in pts) / n
        if math.sqrt(sum((p[c] - mu) ** 2 for p in pts) / n) < 0.1:
            return None
    su = sum(p[0] for p in pts)
    sw = sum(p[1] for p in pts)
    sv = sum(p[2] for p in pts)
    suu = sum(p[0] * p[0] for p in pts)
    sww = sum(p[1] * p[1] for p in pts)
    suw = sum(p[0] * p[1] for p in pts)
    suv = sum(p[0] * p[2] for p in pts)
    swv = sum(p[1] * p[2] for p in pts)
    m = [[n, su, sw], [su, suu, suw], [sw, suw, sww]]
    r = [sv, suv, swv]

    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0]) +
                a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    if abs(d) < 1e-9:
        return None
    out = []
    for c in range(3):
        mc = [row[:] for row in m]
        for k in range(3):
            mc[k][c] = r[k]
        out.append(det(mc) / d)
    return (out[0], out[1], out[2], su / n, sw / n)


def lock_gains(bg, near, window, planes=None, cap=0.25, frames=None):
    """Per-frame (gain, offset, tilt_x, tilt_y), in ML units, that pin the background and steady the subject.
    bg: each frame's background level (median of the pixels at the far level); near: each frame's nearer
    level (median of the clearly nearer pixels, None when too few); planes: each frame's plane through the
    background (a, bx, by) or None. The background is held at its median over the shot, and its tilt at the
    median tilt. The nearer level is held at its ratio to the background, smoothed over +-window frames (a
    moving median; 0 holds one ratio for the shot), so its slow, real movement stays and the frame-to-frame
    jumps go. The gain may differ from the plain gain by at most 'cap' (a fraction), so the correction itself
    stays calm. With one anchor only (no near pixels, or near too close to the background) it is a plain gain."""
    n = len(bg)
    fr = frames if frames is not None else list(range(n))
    target = median(bg)
    ratio = [(nr / b) if (nr is not None and b > 0) else None for nr, b in zip(near, bg)]
    have = [i for i, r in enumerate(ratio) if r is not None]
    pl = [p for p in (planes or []) if p is not None and p[0] > 0]
    sx = median([p[1] / p[0] for p in pl]) if pl else 0.0
    sy = median([p[2] / p[0] for p in pl]) if pl else 0.0
    out = []
    for i in range(n):
        g1 = target / bg[i]
        g, o = g1, 0.0
        if have and ratio[i] is not None and abs(bg[i] - near[i]) >= 0.05 * bg[i]:
            if window <= 0:
                r_star = median([ratio[j] for j in have])
            else:
                r_star = median([ratio[j] for j in have if abs(fr[j] - fr[i]) <= window])
            g = (target - r_star * target) / (bg[i] - near[i])
            g = min(4.0, max(0.25, min(g1 * (1 + cap), max(g1 * (1 - cap), g))))
            o = target - g * bg[i]
        tx = ty = 0.0
        if planes and planes[i] is not None and planes[i][0] > 0:
            lim = 0.05 * target
            tx = min(lim, max(-lim, sx * target - g * planes[i][1]))
            ty = min(lim, max(-lim, sy * target - g * planes[i][2]))
            # The tilt is zero at the frame centre, not at the background's centroid: take its effect there out
            # of the offset so the background's level stays pinned.
            o -= tx * planes[i][3] + ty * planes[i][4]
        out.append((min(4.0, max(0.25, g)), o, tx, ty))
    return out


def moving_trend(levels, frames, window):
    """The slow trend of a per-frame level: a moving median over +-window frames (0: the median of the shot)."""
    if window <= 0:
        m = median(levels)
        return [m] * len(levels)
    return [median([l for l, g in zip(levels, frames) if abs(g - f) <= window]) for f in frames]


def suggest_bands(profile, nearshare, max_bands=4, min_frac=0.03, slope_lim=1.25, near_lim=0.35):
    """Floor bands from the shot's depth profile, rows bottom to top (median depth per row after the lock, and
    the share of pixels per row that are clearly nearer than the background, i.e. a subject). The floor ends
    where the profile reaches 98.5% of the wall's level. Flat runs of the profile (relative slope under
    slope_lim per frame height, subject rows left out, each at least min_frac of the height) become bands;
    the edge between two bands sits at the steepest row in the gap. Returns None when there is no floor,
    else {'edges': [e0..e4] as fractions of the height from the bottom, 'windows': [(lo, hi)], 'bands': n}
    (unused bands have edge = the last edge and a window of 0..0)."""
    n = len(profile)
    if n < 20 or len(nearshare) != n:
        return None
    p = [median(profile[max(0, i - 2):i + 3]) for i in range(n)]
    wall = median(p[int(0.75 * n):])
    if wall <= 0:
        return None
    end = n
    for i in range(n):
        if p[i] >= 0.985 * wall:
            end = i
            break
    if end < min_frac * n:
        return None
    s = [0.0] * n
    for i in range(1, n - 1):
        if p[i - 1] > 0 and p[i + 1] > 0:
            s[i] = (math.log(p[i + 1]) - math.log(p[i - 1])) * n / 2.0
    flat = [1 <= i < min(end, n - 1) and abs(s[i]) <= slope_lim and nearshare[i] <= near_lim for i in range(n)]
    runs, i = [], 0
    while i < n:
        if not flat[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and (flat[j + 1] or (j + 2 < n and flat[j + 2])):
            j += 1
        runs.append((i, j))
        i = j + 1
    runs = [r for r in runs if r[1] - r[0] + 1 >= min_frac * n]
    if not runs:
        return None
    runs = sorted(sorted(runs, key=lambda r: r[0] - r[1])[:max_bands])
    edges = [0.0]
    for a, b in zip(runs, runs[1:]):
        gap = range(a[1], b[0] + 1)
        edges.append((max(gap, key=lambda k: abs(s[k])) + 0.5) / n)
    edges.append(min(1.0, (runs[-1][1] + 1.0) / n))
    wins = [(0.96 * min(p[a:b + 1]), min(1.06 * max(p[a:b + 1]), 0.94 * wall)) for a, b in runs]
    while len(edges) < max_bands + 1:
        edges.append(edges[-1])
        wins.append((0.0, 0.0))
    return {"edges": edges, "windows": wins, "bands": len(runs),
            "runs": [((a + 0.5) / n, (b + 0.5) / n) for a, b in runs]}
