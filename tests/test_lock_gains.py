"""lock_gains: pins the background, steadies the near level, keeps its slow movement."""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import ezdepthmatch_lib as L

rs = random.Random(3)
N = 80
fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


def jit(v):
    s = [math.log(v[i + 1] / v[i]) for i in range(len(v) - 1)]
    m = sum(s) / len(s)
    return math.sqrt(sum((a - m) ** 2 for a in s) / len(s))


# truth: background 4.0 fixed; near level walks slowly 0.74..0.83 of it. The model scales by g_t and adds an offset.
bg_true = [4.0] * N
near_true = [4.0 * (0.74 + 0.09 * math.sin(math.pi * i / N)) for i in range(N)]
gt = [1 + 0.06 * rs.gauss(0, 1) + 0.1 * math.sin(i / 7.0) for i in range(N)]
ot = [0.08 * rs.gauss(0, 1) for i in range(N)]
bg = [b * g + o for b, g, o in zip(bg_true, gt, ot)]
near = [nr * g + o + 0.05 * rs.gauss(0, 1) for nr, g, o in zip(near_true, gt, ot)]
res = L.lock_gains(bg, near, 12)
bg2 = [g * b + o for (g, o, tx, ty), b in zip(res, bg)]
near2 = [g * b + o for (g, o, tx, ty), b in zip(res, near)]
check(max(bg2) - min(bg2) < 1e-9, "background held fixed (%.2e spread, was %.2f)" % (max(bg2) - min(bg2), max(bg) - min(bg)))
check(jit(near2) < 0.35 * jit(near), "near level jitter %.4f -> %.4f" % (jit(near), jit(near2)))
check(abs(near2[N // 2] / near2[0] - near_true[N // 2] / near_true[0]) < 0.05, "the near level's slow walk is kept")
res0 = L.lock_gains(bg, near, 0)
n0 = [g * b + o for (g, o, tx, ty), b in zip(res0, near)]
check(jit(n0) < 0.5 * jit(near), "window 0 holds the near level nearly flat (%.4f -> %.4f; the gain may stray only 25%% from the plain gain)" % (jit(near), jit(n0)))
res1 = L.lock_gains(bg, [None] * N, 12)
check(all(o == 0.0 for g, o, tx, ty in res1) and max(g * b for (g, o, tx, ty), b in zip(res1, bg)) - min(g * b for (g, o, tx, ty), b in zip(res1, bg)) < 1e-9,
      "no near pixels: a plain gain pins the background")
res2 = L.lock_gains([4.0] * 5, [3.99] * 5, 2)
check(all(o == 0.0 for g, o, tx, ty in res2), "near level too close to the background: plain gain")
# tilt: a background whose plane wobbles is brought back to the median plane
planes = [(4.0 * g, 0.1 * 4 * g * (1 + 0.1 * rs.gauss(0, 1)), 0.02 * 4 * g * rs.gauss(0, 0.5), 0.2, -0.1) for g in gt]
rt = L.lock_gains(bg, near, 12, planes)
bx = [a[0] * p[1] + a[2] for a, p in zip(rt, planes)]
check(max(bx) - min(bx) < 0.35 * (max(p[1] for p in planes) - min(p[1] for p in planes)), "tilt x spread is cut (%.3f -> %.3f)" % (max(p[1] for p in planes) - min(p[1] for p in planes), max(bx) - min(bx)))
lvl = [g * bb + o + a[2] * 0.2 + a[3] * -0.1 for (g, o), a, bb in [((r[0], r[1]), r, b) for r, b in zip(rt, bg)]]
check(max(lvl) - min(lvl) < 1e-9, "background level at its centroid stays pinned with tilt (%.2e)" % (max(lvl) - min(lvl)))
pl = L.fit_plane([(u / 10.0 - 0.5, w / 10.0 - 0.5, 4 + 0.3 * (u / 10.0 - 0.5) - 0.2 * (w / 10.0 - 0.5)) for u in range(11) for w in range(11)])
check(abs(pl[0] - 4) < 1e-6 and abs(pl[1] - 0.3) < 1e-6 and abs(pl[2] + 0.2) < 1e-6, "fit_plane recovers a plane")
print("ALL PASS" if not fails else "FAILED %d" % len(fails))
sys.exit(1 if fails else 0)
