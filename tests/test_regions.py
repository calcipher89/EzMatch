"""The comp's horizon from depth, with cloud depth in the sky (EzCloudGen writes it into depth.Z).

    python3 tests/test_regions.py

Pass:
- a level ridge under a tilted cloud slab: the skyline is the ridge (within 1 proxy row), not the
  slab;
- a cloud in front of a peak (cloud.alpha over 0.5): the land stops under it;
- no cloud: the same rows as the top-down scan of 0.5.0;
- no depth channel: None;
- the depth and picture lines are told apart when they disagree.
"""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import build_group  # noqa: E402
from test_nuke_glue import Knob  # noqa: E402

W, H = 1920, 1080
PW, PH = 240, 135
RIDGE = 80          # proxy row of the ridge (level)


class Comp(object):
    """depth.Z: land below RIDGE (depth 5000), a cloud slab tilting from rows 20-35 (left) to
    45-60 (right) with depth 20000, sky 0. cloud.alpha: 1 on the slab, and on a puff in front of
    the ridge at columns 100-120, rows 70-90."""

    def __init__(self, slab=True, puff=False, depth=True):
        self.slab, self.puff, self.depth = slab, puff, depth

    def width(self):
        return W

    def height(self):
        return H

    def channels(self):
        return (["depth.Z"] if self.depth else []) + ["cloud.alpha"]

    def _where(self, X, Y):
        return X / W * PW, (1.0 - Y / H) * PH

    def _slab(self, x, row):
        top = 20 + 25 * x / PW
        return self.slab and top <= row <= top + 15

    def _puff(self, x, row):
        return self.puff and 100 <= x <= 120 and 70 <= row <= 90

    def sample(self, chan, X, Y):
        x, row = self._where(X, Y)
        if chan == "cloud.alpha":
            return 1.0 if (self._slab(x, row) or self._puff(x, row)) else 0.0
        if self._puff(x, row):
            return 3000.0
        if row >= RIDGE:
            return 5000.0
        if self._slab(x, row):
            return 20000.0
        return 0.0


def run(comp, cloud_alpha="cloud.alpha"):
    knobs = {"depth_channel": Knob("depth.Z"), "sky_depth": Knob(1e7), "cloud_alpha": Knob(cloud_alpha)}

    class N(object):
        def __getitem__(self, k):
            return knobs[k]

        def knob(self, k):
            return knobs.get(k)

        def node(self, name):
            return comp

    ns = {"nuke": types.SimpleNamespace(), "__name__": "ezmatch"}
    exec(build_group.code(), ns)
    img = types.SimpleNamespace(w=PW, h=PH)
    return ns, ns["comp_skyline_from_depth"](N(), img)


def check(what, good, info=""):
    print("%-56s %s %s" % (what, info, "ok" if good else "FAIL"))
    return good


def main():
    ok = True
    ns, rows = run(Comp())
    ok &= check("ridge under a tilted cloud slab", all(abs(r - RIDGE) <= 1 for r in rows),
                "rows %.0f..%.0f" % (min(rows), max(rows)))
    ns, rows = run(Comp(slab=False, puff=True))
    under = rows[105:115]
    ok &= check("cloud in front of the ridge ends the land", all(r >= 89 for r in under) and
                all(abs(r - RIDGE) <= 1 for r in rows[:90]), "under the puff %.0f" % min(under))
    ns, rows = run(Comp(slab=False, puff=True), cloud_alpha="")
    ok &= check("without cloud alpha, depth alone (puff reads as land)", all(r <= 71 for r in rows[105:115]),
                "%.0f" % max(rows[105:115]))
    ns, rows = run(Comp(slab=False))
    ok &= check("no cloud: the ridge, as before", all(abs(r - RIDGE) <= 1 for r in rows))
    ns, rows = run(Comp(depth=False))
    ok &= check("no depth: None", rows is None)
    d = ns["_lines_disagree"]
    ok &= check("disagreeing lines are told apart",
                d((80, 80), (80, 81), PH, PW) is False and d((80, 80), (50, 60), PH, PW) is True and
                d((80, 80), (75, 87), PH, PW) is True)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
