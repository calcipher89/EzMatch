"""EzDepthMatch over a frame range (round 2): the ML's per-frame drift as a gain and offset,
automatic key frames, sample points and the temporal filter, on synthetic sequences.

    python3 tests/test_depthmatch_range.py

Targets (planner r2): 100 frames with 3 drift steps of +-10% and 0.5% noise give at most
8 keys (the ends, and two round each step, since keys interpolate straight), all at the ends or
within one step of a step, and every frame's curve error median <= 1.5%,
p90 <= 3%; a steady ML gives no keys; each point's pixel is within 0.02 ML and 4% depth (160-wide grid) of its
point; a fit through the points is within 2% of the automatic curve; the temporal filter cuts a
still pixel's shimmer by 40% or more and leaves a moving edge alone."""
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "python"))
sys.path.insert(0, HERE)
import ezdepthmatch_lib as L  # noqa: E402
import depthmatch_synth as S  # noqa: E402

W, H = 160, 90
FAILS = []


def check(ok, what):
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def drift(f):
    """The model's normalisation over 100 frames: steady, then +10% range at 30, back at 60,
    -10% from 80 (steps, as at chunk boundaries)."""
    if f < 30:
        return 1.0
    if f < 60:
        return 1.10
    if f < 80:
        return 1.0
    return 0.90


def main():
    z, obj = S.scene(W, H)
    cg = S.cg_render(z, obj, W, H)
    lo, hi = S.warped_range(z, "power 0.3")
    frames = list(range(0, 100, 2))

    def norm(f):
        return (lo, lo + (hi - lo) * drift(f))

    print("1. Drifting ML, 50 frames read (step 2)")
    t0 = time.time()
    per, ideal = [], {}
    for f in frames:
        ml = S.ml_render(z, obj, W, H, norm=norm(f), noise=0.005, seed=f)
        ideal[f] = S.ml_render(z, obj, W, H, norm=norm(f), noise=0, soft=0)
        per.append((f, L.make_pairs(ml, cg, W, H, False, True)))
    t1 = time.time()
    knots, ab, kept = L.fit_range(per)
    keys = L.choose_keys(knots, ab)
    print("  read %.1f s, fit %.1f s; keys at %s" % (t1 - t0, time.time() - t1, keys))
    check(len(keys) <= 8, "at most 8 keys (%d)" % len(keys))
    check(all(k in (frames[0], frames[-1]) or min(abs(k - b) for b in (30, 60, 80)) <= 2 for k in keys),
          "every key is at an end or next to a step")
    for b in (30, 60, 80):
        check(any(abs(k - b) <= 2 or abs(k - (b - 2)) <= 0 for k in keys), "a key within one step of the step at %d" % b)

    def interp(f):
        if not keys:
            return (L.median([v[0] for v in ab.values()]), L.median([v[1] for v in ab.values()]))
        if f <= keys[0]:
            return ab[keys[0]]
        if f >= keys[-1]:
            return ab[keys[-1]]
        i = max(j for j in range(len(keys)) if keys[j] <= f)
        f0, f1 = keys[i], keys[i + 1]
        t = (f - f0) / float(f1 - f0)
        return (ab[f0][0] + t * (ab[f1][0] - ab[f0][0]), ab[f0][1] + t * (ab[f1][1] - ab[f0][1]))

    worst_med, worst_p90 = 0.0, 0.0
    for f, ps in per:
        a, b = interp(f)
        e = [abs(L.evaluate(knots, a * ideal[f][p[3] * W + p[2]] + b) - p[1]) / p[1] for p in ps]
        worst_med = max(worst_med, L.median(e))
        worst_p90 = max(worst_p90, L.quantile(e, 0.9))
    print("  worst frame: median %.2f%%, p90 %.2f%%" % (100 * worst_med, 100 * worst_p90))
    check(worst_med <= 0.015 and worst_p90 <= 0.03, "every frame median <= 1.5%, p90 <= 3% with the keys")

    print("\n2. Steady ML")
    per2 = [(f, L.make_pairs(S.ml_render(z, obj, W, H, norm=(lo, hi), noise=0.005, seed=f), cg, W, H, False, True))
            for f in frames[:20]]
    k2, ab2, _ = L.fit_range(per2)
    keys2 = L.choose_keys(k2, ab2)
    check(keys2 == [], "no keys on a steady ML (%s)" % keys2)

    print("\n3. Sample points")
    f0, ps0 = per2[0]
    k3, kept3 = L.fit(ps0)
    pts = L.pick_points(k3, ps0, kept3)
    at = dict(((p[2], p[3]), p) for p in ps0)
    ok = True
    for (x, zk), (px, row) in zip(k3, pts):
        p = at[(px, row)]
        if abs(p[0] - x) > 0.02 or abs(p[1] - zk) / zk > 0.04:
            ok = False
            print("  point at ML %.3f depth %.1f: pixel has %.3f, %.1f" % (x, zk, p[0], p[1]))
    check(ok, "each point's pixel is within 0.02 ML and 4% depth of its point (ground rows are ~3% apart on this 160-wide grid)")
    # Sample a 5x5 box round each point, as the button does, and fit through them.
    ml = S.ml_render(z, obj, W, H, norm=(lo, hi), noise=0.005, seed=frames[0])
    samples = []
    for px, row in pts:
        ds, zs = [], []
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                xx, yy = px + dx, row + dy
                if 0 <= xx < W and 0 <= yy < H and cg[yy * W + xx] > 0:
                    ds.append(ml[yy * W + xx])
                    zs.append(1.0 / cg[yy * W + xx])
        if ds:
            samples.append((L.median(ds), L.median(zs)))
    k4 = L.knots_from_samples(samples)
    e = [abs(L.evaluate(k4, p[0]) - L.evaluate(k3, p[0])) / L.evaluate(k3, p[0]) for p in ps0]
    print("  fit from %d points vs automatic: median %.2f%%" % (len(k4), 100 * L.median(e)))
    check(L.median(e) <= 0.02, "fit through the points within 2% of the automatic curve")

    print("\n4. Temporal filter (threshold 6%)")
    rnd = random.Random(3)
    still = [100.0 * (1 + rnd.gauss(0, 0.01)) for _ in range(400)]
    out = [L.temporal_smooth(still[i - 1], still[i], still[i + 1], 0.06) for i in range(1, len(still) - 1)]

    def std(v):
        m = sum(v) / len(v)
        return (sum((x - m) ** 2 for x in v) / len(v)) ** 0.5
    cut = 1 - std(out) / std(still[1:-1])
    print("  still pixel shimmer: %.2f%% -> %.2f%% (cut %.0f%%)" % (std(still) , std(out), 100 * cut))
    check(cut >= 0.40, "still pixel shimmer cut by 40% or more")
    out3 = [L.temporal_smooth_n(still[i], [(still[i - k], still[i + k]) for k in (1, 2, 3)], 0.06)
            for i in range(3, len(still) - 3)]
    cut3 = 1 - std(out3) / std(still[3:-3])
    print("  3 frames each side: cut %.0f%%" % (100 * cut3))
    check(cut3 > cut, "3 frames each side cut more than 1 (%.0f%% > %.0f%%)" % (100 * cut3, 100 * cut))
    edge3 = L.temporal_smooth_n(100.0, [(30.0, 30.0), (30.0, 30.0), (30.0, 30.0)], 0.06)
    check(edge3 == 100.0, "3 frames each side leaves a moving edge alone")
    edge = L.temporal_smooth(30.0, 100.0, 30.0, 0.06)
    check(edge == 100.0, "a moving edge (100 between 30s) is left alone")
    half = L.temporal_smooth(103.0, 100.0, 97.0, 0.06)
    check(abs(half - 100.0) <= 4.0, "change bounded by the threshold")

    print("\nFAILED: %d" % len(FAILS) if FAILS else "\nall passed")
    for f in FAILS:
        print("  " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
