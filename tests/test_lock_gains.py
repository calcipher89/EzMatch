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
bg2 = [g * b + o for (g, o), b in zip(res, bg)]
near2 = [g * b + o for (g, o), b in zip(res, near)]
check(max(bg2) - min(bg2) < 1e-9, "background held fixed (%.2e spread, was %.2f)" % (max(bg2) - min(bg2), max(bg) - min(bg)))
check(jit(near2) < 0.35 * jit(near), "near level jitter %.4f -> %.4f" % (jit(near), jit(near2)))
check(abs(near2[N // 2] / near2[0] - near_true[N // 2] / near_true[0]) < 0.05, "the near level's slow walk is kept")
res0 = L.lock_gains(bg, near, 0)
n0 = [g * b + o for (g, o), b in zip(res0, near)]
check(max(n0) - min(n0) < 1e-9, "window 0 holds the near level flat")
res1 = L.lock_gains(bg, [None] * N, 12)
check(all(o == 0.0 for g, o in res1) and max(g * b for (g, o), b in zip(res1, bg)) - min(g * b for (g, o), b in zip(res1, bg)) < 1e-9,
      "no near pixels: a plain gain pins the background")
res2 = L.lock_gains([4.0] * 5, [3.99] * 5, 2)
check(all(o == 0.0 for g, o in res2), "near level too close to the background: plain gain")
print("ALL PASS" if not fails else "FAILED %d" % len(fails))
sys.exit(1 if fails else 0)
