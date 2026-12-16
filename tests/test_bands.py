"""suggest_bands / moving_trend on synthetic depth profiles."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import ezdepthmatch_lib as L

fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


rs = random.Random(1)
n = 480


def floor_profile():
    out = []
    for i in range(n):
        h = i / float(n)
        if h < 0.04:
            v = 2.9
        elif h < 0.08:
            v = 2.9 + (h - 0.04) / 0.04 * 0.8
        elif h < 0.14:
            v = 3.7 + (h - 0.08) * 3
        elif h < 0.16:
            v = 3.9 + (h - 0.14) / 0.02 * 0.15
        elif h < 0.26:
            v = 4.05 + (h - 0.16)
        else:
            v = 4.2
        out.append(v * (1 + 0.002 * rs.gauss(0, 1)))
    return out


r = L.suggest_bands(floor_profile(), [0.1] * n)
check(r is not None and r["bands"] >= 2, "a floor with a strip, a shelf and a ramp gives bands (%s)" % (r and r["bands"]))
check(r is not None and 0.03 < r["edges"][1] < 0.1, "the first edge sits at the step (%.3f)" % r["edges"][1])
check(r is not None and r["edges"][0] == 0.0 and all(a <= b for a, b in zip(r["edges"], r["edges"][1:])), "edges rise from 0")
check(L.suggest_bands([4.2 * (1 + 0.002 * rs.gauss(0, 1)) for _ in range(n)], [0.1] * n) is None, "a flat wall has no floor")
subj = [0.8 if 0.0 <= i / float(n) < 0.3 else 0.1 for i in range(n)]
check(L.suggest_bands(floor_profile(), subj) is None, "rows full of a subject are not a floor")
fr = list(range(1, 11))
lv = [4.0, 4.1, 3.9, 4.0, 4.2, 4.0, 3.8, 4.0, 4.1, 3.9]
tr = L.moving_trend(lv, fr, 0)
check(all(abs(t - L.median(lv)) < 1e-9 for t in tr), "trend 0 is the median of the shot")
tr2 = L.moving_trend(lv, fr, 2)
check(len(tr2) == 10 and abs(tr2[0] - L.median(lv[:3])) < 1e-9, "trend over +-2 frames")
# the node's own near share: relative to each row's own far level, so a floor 15% nearer than the wall is no subject
nrow = 480
strip = [3.0 if i / float(nrow) < 0.04 else (3.8 if i / float(nrow) < 0.14 else (3.8 + (i / float(nrow) - 0.14) * 3.3 if i / float(nrow) < 0.26 else 4.2)) for i in range(nrow)]
r3 = L.suggest_bands(strip, [0.0] * nrow)
check(r3 is not None and r3["bands"] >= 2 and r3["windows"][0][0] < 3.0 < r3["windows"][0][1], "the strip at 3.0 gets its own band (%s)" % (r3 and r3["windows"][0],))
check(all(w[1] <= 0.97 * 4.2 + 1e-9 for w in r3["windows"]), "no window reaches the wall's depth")
check(r3 is not None and len(r3["runs"]) == r3["bands"] and r3["runs"][0][0] < r3["runs"][0][1], "bands carry their flat runs")
print("ALL PASS" if not fails else "FAILED %d" % len(fails))
sys.exit(1 if fails else 0)
