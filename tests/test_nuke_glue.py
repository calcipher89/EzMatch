"""Runs the node's stored code (as built into the .nk) against a stand-in for Nuke, so the
buttons' coordinate handling can be checked without Nuke:

    python3 tests/test_nuke_glue.py ref.png comp.png [--crop-ref y0,y1]

Prints what 'detect regions' put on the handles and the 'measure' readout, and checks that
measuring with the detected handles gives the same numbers as the offline runner.
"""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
from PIL import Image  # noqa: E402

import build_group  # noqa: E402
import ezmatch_lib as L  # noqa: E402
from ezmatch_offline import load  # noqa: E402


class Knob(object):
    def __init__(self, v=0.0):
        self.v = v
        self.visible = True

    def value(self):
        return self.v

    def getValue(self, i=0):
        return self.v[i] if isinstance(self.v, (list, tuple)) else self.v

    def setValue(self, v):
        self.v = v

    def setVisible(self, b):
        self.visible = b


class Fmt(object):
    def __init__(self, w, h):
        self.w, self.h = w, h

    def width(self):
        return self.w

    def height(self):
        return self.h


class ImgNode(object):
    """A node whose pixels come from a PIL image (linear-light values are not modelled: the
    proxies in the node are already sRGB, which is what these PNGs are)."""

    def __init__(self, im):
        self.im = im.convert("RGB")
        self.px = self.im.load()

    def format(self):
        return Fmt(*self.im.size)

    def width(self):
        return self.im.size[0]

    def height(self):
        return self.im.size[1]

    def channels(self):
        return ["rgba.red", "rgba.green", "rgba.blue"]

    def sample(self, chan, x, y):
        w, h = self.im.size
        xi = min(max(int(x), 0), w - 1)
        yi = min(max(int(h - y), 0), h - 1)
        return self.px[xi, yi]["rgb".index(chan[0]) if chan[0] in "rgb" else 0] / 255.0


class Group(object):
    def __init__(self, ref, comp):
        self.knobs = {}
        W, H = comp.size
        self.nodes = {"comp": ImgNode(comp), "ProxyComp": ImgNode(proxy(comp)),
                      "ProxyRef": ImgNode(proxy(ref.resize((W, H), Image.LANCZOS)))}
        for name, v in (("ref_horizon_l", [0, 0]), ("ref_horizon_r", [0, 0]), ("ref_sun", [0, 0]),
                        ("comp_horizon_l", [0, 0]), ("comp_horizon_r", [0, 0]), ("comp_sun", [0, 0]),
                        ("ref_sun_in_frame", True), ("comp_sun_in_frame", True),
                        ("far_band", 0.035), ("mid_band", 0.12), ("near_from", 0.25),
                        ("depth_channel", "depth.Z"), ("sky_depth", 1e7), ("status", ""),
                        ("readout", ""), ("readout_rows", 8), ("last_measure", ""),
                        ("edit_regions", "Reference")):
            self.knobs[name] = Knob(v)
        self.knobs["ezmatch_code"] = Knob(build_group.code())

    def __getitem__(self, k):
        return self.knobs[k]

    def node(self, name):
        return self.nodes[name]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def proxy(im):
    h = max(1, int(round(L.PROXY_W * im.size[1] / float(im.size[0]))))
    return im.resize((L.PROXY_W, h), Image.BOX)


def main(argv):
    crop = tuple(int(v) for v in argv[argv.index("--crop-ref") + 1].split(",")) if "--crop-ref" in argv else None
    ref = Image.open(argv[1]).convert("RGB")
    if crop:
        ref = ref.crop((0, crop[0], ref.width, crop[1]))
    comp = Image.open(argv[2]).convert("RGB")
    g = Group(ref, comp)
    messages = []
    fake = types.SimpleNamespace(thisNode=lambda: g, message=messages.append)
    ns = {"nuke": fake, "__name__": "ezmatch"}
    exec(g["ezmatch_code"].value(), ns)
    ns["detect_regions"]()
    print(messages[-1])
    for k in ("ref_horizon_l", "ref_horizon_r", "ref_sun", "comp_horizon_l", "comp_horizon_r", "comp_sun"):
        print("%-16s %s" % (k, [round(v, 1) for v in g[k].value()]))
    ns["measure"]()
    print("status:", g["status"].value())
    # Same numbers as the offline path with the same handles?
    img = ns["read_proxy"](g, "comp")
    sky, sun = ns["handles"](g, "comp", img)
    a = L.analyse(load(None, pil=comp), L.DEFAULT_BANDS, sky=sky, sun=sun)
    b = ns["analyse"](img, ns["bands"](g), sky=sky, sun=sun)
    worst = max(abs(a["desc"][k] - b["desc"][k]) / max(abs(a["desc"][k]), 1e-6)
                for k in a["desc"] if a["desc"][k] == a["desc"][k])
    print("glue vs offline, worst relative difference: %.3f" % worst)


if __name__ == "__main__":
    main(sys.argv)
