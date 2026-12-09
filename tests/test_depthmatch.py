"""EzDepthMatch fit library on synthetic scenes (stage 0 of the plan) and the node's render
expression against the library (stage 1's "farm == fit" check, without Nuke).

    python3 tests/test_depthmatch.py

Targets (planner r0): on four model-like ML curves, median error <= 2 %, 9 in 10 within 5 %;
with a misaligned matchmove and a wrong object (about 20 % bad pairs) median <= 3 % and
<= 1.5x the clean result; the readout names a 5 % two-object disagreement; the curve always
rises; the expression gives the library's numbers to 1e-4."""
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "python"))
sys.path.insert(0, HERE)
import ezdepthmatch_lib as L  # noqa: E402
import depthmatch_synth as S  # noqa: E402

W, H = 240, 135
FAILS = []


def check(ok, what):
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def errors(knots, pairs, z, w, ideal):
    """The curve's error: at each pair's pixel, the curve applied to the noise-free ML (the
    model's own curve, without its per-pixel noise) against the true depth. Per-pixel ML noise
    is the model's, not the fit's; the readout reports that separately."""
    out = []
    for p in pairs:
        i = p[3] * w + p[2]
        out.append(abs(L.evaluate(knots, ideal[i]) - z[i]) / z[i])
    return out


def run(z, obj, cg, ml, label, ideal):
    flip, inv = L.detect_kinds(ml, cg, W, H)
    pairs = L.make_pairs(ml, cg, W, H, flip, inv)
    t0 = time.time()
    knots, kept = L.fit(pairs)
    dt = time.time() - t0
    if flip:
        ideal = [1.0 - v for v in ideal]
    e = errors(knots, pairs, z, W, ideal)
    med, p90 = L.median(e), L.quantile(e, 0.9)
    print("%-34s flip=%d inv=%d pairs=%5d knots=%2d  median %.2f%%  p90 %.2f%%  fit %.2fs"
          % (label, flip, inv, len(pairs), len(knots), 100 * med, 100 * p90, dt))
    return flip, inv, pairs, knots, kept, med, p90


IDEAL = None


def ideal(z, obj, warp, near1):
    """The model's noise-free, unsoftened ML (direction as rendered)."""
    return S.ml_render(z, obj, W, H, warp=warp, noise=0, soft=0, near_is_one=near1)


def rises(knots):
    xs = [i / 255.0 for i in range(256)]
    v = [L.evaluate(knots, x) for x in xs]
    return all(b > a for a, b in zip(v, v[1:]))


# ---- a tiny Nuke-expression evaluator: numbers, names, + - * /, < >, ?:, min/max, ()

def nuke_eval(expr, names):
    toks = []
    i = 0
    while i < len(expr):
        c = expr[i]
        if c.isspace():
            i += 1
        elif c.isdigit() or c == "." or (c in "eE" and False):
            j = i
            while j < len(expr) and (expr[j].isdigit() or expr[j] in ".eE" or (expr[j] in "+-" and expr[j - 1] in "eE")):
                j += 1
            toks.append(("n", float(expr[i:j])))
            i = j
        elif c.isalpha() or c == "_":
            j = i
            while j < len(expr) and (expr[j].isalnum() or expr[j] in "_."):
                j += 1
            toks.append(("id", expr[i:j]))
            i = j
        elif expr[i:i + 2] in ("<=", ">=", "==", "!="):
            toks.append(("op", expr[i:i + 2]))
            i += 2
        else:
            toks.append(("op", c))
            i += 1
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else ("end", None)

    def take():
        t = toks[pos[0]]
        pos[0] += 1
        return t

    def ternary():
        c = comparison()
        if peek() == ("op", "?"):
            take()
            a = ternary()
            assert take() == ("op", ":")
            b = ternary()
            return a if c else b
        return c

    def comparison():
        a = additive()
        while peek()[0] == "op" and peek()[1] in ("<", ">", "<=", ">="):
            op = take()[1]
            b = additive()
            a = {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
        return a

    def additive():
        a = term()
        while peek() in (("op", "+"), ("op", "-")):
            op = take()[1]
            b = term()
            a = a + b if op == "+" else a - b
        return a

    def term():
        a = unary()
        while peek() in (("op", "*"), ("op", "/")):
            op = take()[1]
            b = unary()
            a = a * b if op == "*" else a / b
        return a

    def unary():
        if peek() == ("op", "-"):
            take()
            return -unary()
        return atom()

    def atom():
        t = take()
        if t[0] == "n":
            return t[1]
        if t == ("op", "("):
            v = ternary()
            assert take() == ("op", ")")
            return v
        if t[0] == "id":
            if peek() == ("op", "("):
                take()
                args = [ternary()]
                while peek() == ("op", ","):
                    take()
                    args.append(ternary())
                assert take() == ("op", ")")
                return {"min": min, "max": max, "exp": math.exp}[t[1]](*args)
            return names[t[1]]
        raise ValueError("bad token %r" % (t,))

    v = ternary()
    assert pos[0] == len(toks), "trailing tokens"
    return v


def main():
    print("Scene: %dx%d proxy, ground + person + building + far hill + sky" % (W, H))
    z, obj = S.scene(W, H)
    cg = S.cg_render(z, obj, W, H)
    cover = sum(1 for v in cg if v > 0) / float(W * H)
    global IDEAL
    IDEAL = ideal(z, obj, "power 0.3", False)
    print("CG covers %.0f%% of the frame" % (100 * cover))

    print("\n1. Model-like ML curves (noise 1%, soft edges)")
    for warp in S.WARPS:
        near1 = warp == "affine disparity"
        ml = S.ml_render(z, obj, W, H, warp=warp, near_is_one=near1)
        flip, inv, pairs, knots, kept, med, p90 = run(z, obj, cg, ml, warp, ideal(z, obj, warp, near1))
        check(flip == near1 and inv, "%s: ML direction and CG 1/Z found from the numbers" % warp)
        check(med <= 0.02 and p90 <= 0.05, "%s: median <= 2%%, p90 <= 5%%" % warp)
        check(rises(knots), "%s: curve rises over 256 ML steps" % warp)

    print("\n2. Plain Z CG pass (not 1/Z)")
    cgz = S.cg_render(z, obj, W, H, inverse=False)
    ml = S.ml_render(z, obj, W, H)
    flip, inv, pairs, knots, kept, med, p90 = run(z, obj, cgz, ml, "power 0.3, CG as Z", IDEAL)
    check(not inv and med <= 0.02, "Z pass read as Z, median <= 2%")

    print("\n3. Bad pairs: matchmove person 3 px off, building's ML 12% too far")
    ml_clean = S.ml_render(z, obj, W, H)
    _, _, _, _, _, clean_med, _ = run(z, obj, cg, ml_clean, "clean", IDEAL)
    cg_bad = S.cg_render(z, obj, W, H, shift=3)
    ml_bad = S.ml_render(z, obj, W, H, bias={3: 0.12}, norm=S.warped_range(z, "power 0.3"))
    flip, inv, pairs, knots, kept, _, _ = run(z, obj, cg_bad, ml_bad, "corrupted", IDEAL)
    bad_px = sum(1 for p in pairs if obj[p[3] * W + p[2]] == 3 or
                 abs(L.evaluate(knots, p[0]) - 1.0 / max(cg_bad[p[3] * W + p[2]], 1e-9)) > 0.2 * z[p[3] * W + p[2]])
    print("  bad pairs: %.0f%%" % (100.0 * bad_px / len(pairs)))
    # Judge on the pixels whose CG is right (ground and person where the CG matches the truth).
    good = [p for p in pairs if obj[p[3] * W + p[2]] in (1, 2) and
            abs(1.0 / cg_bad[p[3] * W + p[2]] - z[p[3] * W + p[2]]) < 1e-6 * z[p[3] * W + p[2]]]
    e = errors(knots, good, z, W, IDEAL)
    med = L.median(e)
    print("  median on the trustworthy pixels %.2f%% (clean %.2f%%)" % (100 * med, 100 * clean_med))
    check(med <= 0.03 and med <= 1.5 * max(clean_med, 0.004), "corrupted: median <= 3% and <= 1.5x clean")
    cg_now = cg_bad
    rows = L.report(knots, pairs, kept, W, H, L.regions(cg_now, W, H, True))
    for r in rows:
        print("  readout %-7s %s" % r)
    check(any(r[0] == "check" and "26.0 m" in r[1] for r in rows), "readout names the wall the ML has wrong")

    print("\n4. Two objects on different curves: the person's ML 5% nearer")
    ml2 = S.ml_render(z, obj, W, H, bias={2: -0.05}, noise=0.005, norm=S.warped_range(z, "power 0.3"))
    flip, inv, pairs, knots, kept, _, _ = run(z, obj, cg, ml2, "person biased", IDEAL)
    cg_now = cg
    rows = L.report(knots, pairs, kept, W, H, L.regions(cg_now, W, H, True))
    for r in rows:
        print("  readout %-7s %s" % r)
    check(any(r[0] == "check" for r in rows), "readout flags the part of the frame that disagrees")

    print("\n4b. Hold-out matte: the wall held out")
    hold_cg = [0.0 if o == 3 else v for v, o in zip(cg_bad, obj)]
    flip, inv, pairs, knots, kept, med, _ = run(z, obj, hold_cg, ml_bad, "wall held out", IDEAL)
    check(med <= 1.5 * max(clean_med, 0.004), "holding the wrong wall out brings the fit back to clean")

    print("\n4c. Plate content nearer than every CG")
    far_cg = [v if v > 0 and 1.0 / v > 150 else 0.0 for v in cg]
    ml = S.ml_render(z, obj, W, H)
    flip, inv, pairs, knots, kept, _, _ = run(z, obj, far_cg, ml, "CG only past 15 m", IDEAL)
    near = [(IDEAL[i], z[i]) for i in range(W * H) if obj[i] == 1 and 50 < z[i] < 150]
    vals = [L.evaluate(knots, d) for d, _ in near]
    e = [abs(v - t) / t for v, (_, t) in zip(vals, near)]
    print("  ground at 5-15 m: median %.1f%%, worst %.1f%%, nearest out %.2f m" % (
        100 * L.median(e), 100 * max(e), 0.1 * min(vals)))
    check(min(vals) > 0 and L.median(e) < 0.4, "nearer than the CG: stays above 0, median within 40%")

    print("\n5. Sky and the expression")
    ml = S.ml_render(z, obj, W, H)
    flip, inv, pairs, knots, kept, _, _ = run(z, obj, cg, ml, "power 0.3", IDEAL)
    vals = L.knob_values(knots)
    names = [("ml_%d" % (i + 1), "z_%d" % (i + 1)) for i in range(L.MAX_KNOTS)]
    curve = L.expression(names)
    env = {}
    for (xn, zn), (x, zz) in zip(names, vals):
        env[xn], env[zn] = x, zz
    worst = 0.0
    for k in list(range(-50, 1051)) + [-2000, -500]:
        d = k / 1000.0
        env["d"] = d
        got = nuke_eval(curve, env)
        want = L.evaluate(knots, d)
        worst = max(worst, abs(got - want) / max(abs(want), 1e-9))
    check(worst <= 1e-4, "expression == library over ML -0.05..1.05 (worst %.2g)" % worst)
    print("  expression is %d characters" % len(curve))

    print("\n6. Jeff's manual curve as knots")
    jeff = [(0.057, 24.367), (0.33, 30.83), (0.71, 34.882)]
    for d, want in ((0.2, 24.367 + 0.143 * 23.673992673992664), (0.5, 30.83 + 0.17 * 10.663157894736843),
                    (0.95, 34.882 + 0.24 * 10.663157894736843)):
        check(abs(L.evaluate(jeff, d) - want) < 1e-3, "manual knots evaluate like his expression at ML %.2f" % d)

    print("\n7. Hand-edited curve text")
    k2 = L.parse_curve("0.5 30\n0.1, 20\nbad line\n0.9 40")
    check(k2 == [(0.1, 20.0), (0.5, 30.0), (0.9, 40.0)], "curve text parses and sorts")

    print("\n8. Keyed fit follows a drifting normalisation")
    base_rng = S.warped_range(z, "power 0.3")
    ml0 = S.ml_render(z, obj, W, H, norm=base_rng)
    _, _, pairs0, knots0, _, _, _ = run(z, obj, cg, ml0, "frame A", IDEAL)
    lo, hi = base_rng
    drift = (lo, hi + 0.08 * (hi - lo))
    ml1 = S.ml_render(z, obj, W, H, norm=drift, seed=2)
    pairs1 = L.make_pairs(ml1, cg, W, H, False, True)
    ideal1 = S.ml_render(z, obj, W, H, norm=drift, noise=0, soft=0)
    stale = L.median(errors(knots0, pairs1, z, W, ideal1))
    keyed = L.refit_scale(knots0, pairs1)
    fresh = L.median(errors(keyed, pairs1, z, W, ideal1))
    print("  frame B with frame A's curve %.2f%%, keyed %.2f%%" % (100 * stale, 100 * fresh))
    check(fresh <= 0.02 and fresh < stale, "keyed refit brings a drifted frame back under 2%")
    check([k[0] for k in keyed] == [k[0] for k in knots0], "keyed refit keeps the shot fit's points")

    print("\nFAILED: %d" % len(FAILS) if FAILS else "\nall passed")
    for f in FAILS:
        print("  " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
