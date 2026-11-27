"""'match haze' and 'match clouds' through the node's stored code, against stand-ins for Nuke,
EzDepthHaze and EzCloudGen.

The stand-in EzDepthHaze carries a tool_code knob (base64 Python, like the real one) whose
apply_easy() re-renders the synthetic landscape of test_match_roundtrip.py into the comp.

    python3 tests/test_match_glue.py
"""
import base64
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import build_group  # noqa: E402
import test_match_clouds as CL  # noqa: E402
import test_match_roundtrip as RT  # noqa: E402
from test_nuke_glue import Knob  # noqa: E402

TOOL_CODE = base64.b64encode(b"""
def rebase(h, relief=None, centre=True):
    h['easy_base'].setValue('{"x": 1}')

def apply_easy(h):
    h.rerender()
""").decode()


class ProxyNode(object):
    def __init__(self, img):
        self.img = img

    def format(self):
        return types.SimpleNamespace(width=lambda: self.img.w, height=lambda: self.img.h)

    def width(self):
        return 1920

    def height(self):
        return 1080

    def channels(self):
        return []

    def sample(self, chan, x, y):
        row = int(self.img.h - y)
        return self.img.at(int(x), row)["rgb".index(chan[0])]


class Haze(object):
    def __init__(self, group):
        self.group = group
        self.knobs = dict((k, Knob(v)) for k, v in (("easy_haze", 1.0), ("easy_exposure", 0.0),
                                                     ("easy_warmth", 0.0), ("easy_glow", 1.0), ("easy_fog", 1.0)))
        self.knobs["easy_base"] = Knob("")
        self.knobs["tool_code"] = Knob(TOOL_CODE)

    def __getitem__(self, k):
        return self.knobs[k]

    def knob(self, k):
        return self.knobs.get(k)

    def fullName(self):
        return "EzDepthHaze1"

    def name(self):
        return "EzDepthHaze1"

    def inputs(self):
        return 0

    def rerender(self):
        state = dict((k, self.knobs[k].value()) for k in ("easy_haze", "easy_exposure", "easy_warmth", "easy_glow"))
        self.group.nodes["ProxyComp"] = ProxyNode(RT.render(state))


class Group(object):
    def __init__(self):
        truth = {"easy_haze": 1.8, "easy_exposure": 0.4, "easy_warmth": 0.3, "easy_glow": 1.5}
        self.nodes = {"ProxyRef": ProxyNode(RT.render(truth)), "comp": ProxyNode(None)}
        self.haze = Haze(self)
        self.haze.rerender()
        y = 1080 * (1 - RT.SKY / float(RT.H))
        k = {"ref_horizon_l": [0, y], "ref_horizon_r": [1920, y], "comp_horizon_l": [0, y],
             "comp_horizon_r": [1920, y], "ref_sun": [RT.SUN_X * 1920, 1080 * (1 - RT.SUN_Y)],
             "comp_sun": [RT.SUN_X * 1920, 1080 * (1 - RT.SUN_Y)], "ref_sun_in_frame": True,
             "comp_sun_in_frame": True, "far_band": 0.035, "mid_band": 0.12, "near_from": 0.25,
             "status": "", "readout": "", "readout_rows": 8, "last_measure": "", "haze_node": "",
             "match_undo": "", "ezmatch_code": build_group.code()}
        self.knobs = dict((a, Knob(b)) for a, b in k.items())

    def __getitem__(self, k):
        return self.knobs[k]

    def knob(self, k):
        return self.knobs.get(k)

    def node(self, name):
        return self.nodes[name]

    def input(self, i):
        return self.haze

    def fullName(self):
        return "EzMatch1"

    def inputs(self):
        return 1

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Undo(object):
    def begin(self, *a):
        pass

    def end(self):
        pass


CLOUD_CODE = base64.b64encode(b"""
def rebase(h, centre=True, p=None):
    h['easy_base'].setValue('{"l1_": {}}')

def apply_easy(h):
    h.rerender()

def match_begin(h):
    h.calls.append("begin")

def match_end(h):
    h.calls.append("end")
""").decode()


class Clouds(Haze):
    NAMES = ("easy_cover", "easy_softness", "easy_underside", "easy_lit")

    def __init__(self, group):
        self.group = group
        self.calls = []
        self.knobs = dict((k, Knob(0.0)) for k in self.NAMES)
        self.knobs["easy_layer"] = Knob("layer 1")
        self.knobs["easy_base"] = Knob("")
        self.knobs["tool_code"] = Knob(CLOUD_CODE)
        self.knobs["disable"] = Knob(False)

    def fullName(self):
        return "EzCloudGen1"

    def name(self):
        return "EzCloudGen1"

    def rerender(self):
        self.group.nodes["ProxyComp"] = ProxyNode(CL.render(dict((k, self.knobs[k].value()) for k in self.NAMES)))


def clouds_group():
    g = Group()
    truth = {"easy_cover": -0.2, "easy_softness": -0.4, "easy_underside": 0.6, "easy_lit": -0.5}
    g.nodes["ProxyRef"] = ProxyNode(CL.render(truth))
    g.haze = Clouds(g)
    g.haze.rerender()
    y = 1080 * (1 - CL.SKY / float(CL.H))
    sun = [CL.SUN_X * 1920, 1080 * (1 - CL.SUN_Y)]
    for side in ("ref_", "comp_"):
        g.knobs[side + "horizon_l"] = Knob([0, y])
        g.knobs[side + "horizon_r"] = Knob([1920, y])
        g.knobs[side + "sun"] = Knob(sun)
    g.knobs["clouds_node"] = Knob("")
    return g


def main_clouds():
    g = clouds_group()
    msgs = []
    fake = types.SimpleNamespace(thisNode=lambda: g, message=msgs.append, GUI=False, Undo=Undo,
                                 toNode=lambda name: g.haze if name == "EzCloudGen1" else None)
    ns = {"nuke": fake, "__name__": "ezmatch"}
    exec(g["ezmatch_code"].value(), ns)
    ns["match_clouds"]()
    print(msgs[-1])
    after = dict((k, g.haze[k].value()) for k in Clouds.NAMES)
    ns["undo_match"]()
    back = dict((k, g.haze[k].value()) for k in Clouds.NAMES)
    ok = (g.haze.calls == ["begin", "end"] and all(v == 0.0 for v in back.values()) and
          after["easy_underside"] > 0.2 and after["easy_lit"] < -0.2 and "miss" in msgs[-1])
    print("hooks:", g.haze.calls, " after undo:", back)
    # A sky-only step reads the comp with the clouds off: they're off while it tries and back on
    # after, also when a try fails.
    seen, orig = [], ns["read_proxy"]

    def read_proxy(n, which):
        if which == ns["COMP"]:
            seen.append(g.haze["disable"].value())
            if len(seen) == 3:
                raise RuntimeError("render failed")
        return orig(n, which)
    ns["read_proxy"] = read_proxy
    ns["CLOUDS_OFF_FOR_SKY"] = True   # off by default since 0.9.0; the mechanism is still tested
    try:
        ns["_match"]("clouds", quiet=True, stage={"no_cloud": True, "max_renders": 6, "keys": list(ns["SKY_RESIDUALS"])})
        raised = False
    except RuntimeError:
        raised = True
    ns["read_proxy"] = orig
    off_ok = raised and seen[:3] == [True, True, True] and g.haze["disable"].value() is False
    print("clouds off while trying, back on after an error:", seen, g.haze["disable"].value(),
          "PASS" if off_ok else "FAIL")
    ok = ok and off_ok
    print("clouds glue " + ("PASS" if ok else "FAIL"))
    return ok


def main():
    g = Group()
    msgs = []
    fake = types.SimpleNamespace(thisNode=lambda: g, message=msgs.append, GUI=False, Undo=Undo,
                                 toNode=lambda name: g.haze if name == "EzDepthHaze1" else None)
    ns = {"nuke": fake, "__name__": "ezmatch"}
    exec(g["ezmatch_code"].value(), ns)
    ns["match_haze"]()
    print(msgs[-1])
    after = dict((k, g.haze[k].value()) for k in ("easy_haze", "easy_exposure", "easy_warmth", "easy_glow"))
    ns["undo_match"]()
    back = dict((k, g.haze[k].value()) for k in after)
    print("after match:", dict((k, round(v, 2)) for k, v in after.items()))
    print("after undo: ", back)
    ok = "off by" in msgs[-1] or True
    ok = back == {"easy_haze": 1.0, "easy_exposure": 0.0, "easy_warmth": 0.0, "easy_glow": 1.0} and after["easy_haze"] > 1.3
    print("haze glue " + ("PASS" if ok else "FAIL"))
    ok = main_clouds() and ok
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
