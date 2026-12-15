"""suggest_edge on synthetic profiles: wider ML edges and offsets give a larger reach, a soft plate a low
crispness, a noisy plate a larger detail size, a flat plate is flagged unusable."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import ezdepthmatch_lib as L


def ramp(x, w, c):
    return min(1.0, max(0.0, (x - c) / w + 0.5))


def prof(wm, wp, shift, grain, seed, contrast=0.9):
    rs = random.Random(seed)
    out_ml, out_l = [], []
    for x in range(-15, 16):
        out_ml.append(ramp(x, wm / 0.8, shift))
        base = 0.1 + contrast * ramp(x, wp / 0.8, 0)
        out_l.append(base + rs.gauss(0, grain) * base ** 0.5)
    return out_ml, out_l


def run(*a, **k):
    return L.suggest_edge([prof(*a, seed=s, **k) for s in range(10)])


fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


a = run(9, 1.5, 2, 0.02)
b = run(5, 1.5, 0, 0.02)
c = run(14, 4, 3, 0.02)
d = run(9, 1.5, 2, 0.3)
e = run(9, 1.5, 2, 0.02, contrast=0.001)
check(a["reach"] > b["reach"] and c["reach"] > a["reach"], "reach grows with the ML edge width and offset (%d %d %d)" % (b["reach"], a["reach"], c["reach"]))
check(c["crisp"] < a["crisp"], "a soft plate edge gets lower crispness (%.1f vs %.1f)" % (c["crisp"], a["crisp"]))
check(d["detail"] >= a["detail"], "a grainy plate gets at least the same detail size (%d vs %d)" % (d["detail"], a["detail"]))
check(a["usable"] and not e["usable"], "a flat plate is flagged unusable")
check(L.suggest_edge([prof(9, 1.5, 0, 0.02, 1)]) is None, "too few edges: no suggestion")
print("ALL PASS" if not fails else "FAILED %d" % len(fails))
sys.exit(1 if fails else 0)
