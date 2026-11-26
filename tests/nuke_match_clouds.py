"""'match clouds' round trip in real NukeX, on EzCloudGen's own synthetic test scene (no plates).

    set EZCLOUDGEN_ROOT=C:/path/to/EzCloudGen         (0.51 or later, built)
    Nuke15.1.exe --nukex -i --gpu -t tests/nuke_match_clouds.py

For each case it renders a reference with known Easy slider values (Full resolution,
Medium sampling), puts the sliders back to neutral, and presses match clouds. It prints the found
sliders, the cloud statistics of the reference, the start and the result, the time per try, and
checks that the render settings come back after the match. Writes tests/out/clouds_*.png
(reference, start and matched comp, sRGB) to look at.
"""
import json
import os
import sys
import time

import nuke

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CG = os.environ.get("EZCLOUDGEN_ROOT", os.path.join(os.path.dirname(ROOT), "EzCloudGen")).replace("\\", "/")
OUT = os.path.join(HERE, "out").replace("\\", "/")
W, H = 960, 540
NAMES = ("easy_cover", "easy_softness", "easy_underside", "easy_lit")
CASES = [{"easy_cover": 0.15, "easy_softness": 0.4, "easy_underside": 0.5, "easy_lit": -0.4},
         {"easy_cover": -0.15, "easy_softness": -0.3, "easy_underside": -0.3, "easy_lit": 0.5}]


def paste(path):
    for n in nuke.selectedNodes():
        n.setSelected(False)
    nuke.nodePaste(path)
    return nuke.selectedNode()


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    nuke.root()["format"].setValue(nuke.addFormat("%d %d 1 EzMatchCloudTest" % (W, H)))
    nuke.root()["first_frame"].setValue(1001)
    nuke.root()["last_frame"].setValue(1001)
    nuke.frame(1001)
    g = paste(CG + "/groups/EzCloudGen_group.nk")
    cam = nuke.nodes.Camera3(name="TestCam") if hasattr(nuke.nodes, "Camera3") else nuke.nodes.Camera2(name="TestCam")
    cam["translate"].setValue([0, 3000, 0])
    cam["rotate"].setValue([12, 0, 0])
    cam["focal"].setValue(24)
    sky = nuke.nodes.Constant(name="TestSky", channels="rgba")
    sky["color"].setValue([0.12, 0.22, 0.5, 1])
    g.setInput(0, sky)
    g.setInput(1, cam)
    g["sun_direction"].setValue([0.627, 0.574, -0.527])
    g["resolution"].setValue("Full")
    g["sampling"].setValue("Medium")
    tone = nuke.nodes.Grade(name="TestTone", white=0.8)
    tone.setInput(0, g)

    api = {}
    import base64
    exec(base64.b64decode(g["tool_code"].value()).decode(), api)
    api["rebase"](g)

    def set_sliders(v):
        nuke._ezcloudgen_busy = True
        for k in NAMES:
            g[k].setValue(v[k])
        nuke._ezcloudgen_busy = False
        api["apply_easy"](g)

    def write(node, name, kind="png"):
        w = nuke.nodes.Write(file="%s/%s.%s" % (OUT, name, kind), file_type=kind, channels="rgb")
        if kind == "png":
            cs = nuke.nodes.Colorspace(colorspace_out="sRGB")
            cs.setInput(0, node)
            w.setInput(0, cs)
        else:
            w.setInput(0, node)
        t = time.time()
        nuke.execute(w, 1001, 1001)
        secs = time.time() - t
        nuke.delete(w)
        return secs

    m = paste(ROOT.replace("\\", "/") + "/groups/EzMatch_group.nk")
    ref_read = nuke.nodes.Read(name="TestRef")
    m.setInput(0, tone)
    m.setInput(1, ref_read)
    # Horizon at the bottom edge (the frame is all sky), sun outside the frame to the right.
    for side in ("ref_", "comp_"):
        m[side + "horizon_l"].setValue([0, 0])
        m[side + "horizon_r"].setValue([W, 0])
        m[side + "sun_in_frame"].setValue(False)
        m[side + "sun"].setValue([W * 1.1, H * 0.8])
    m["clouds_node"].setValue(g.name())

    ns = {"nuke": nuke, "__name__": "ezmatch"}
    exec(m["ezmatch_code"].value(), ns)
    msgs = []
    # Not nuke.thisNode: EzCloudGen's [python] knob expressions call it too.
    ns["_group"] = lambda: m
    nuke.message = msgs.append
    nuke.ask = lambda s: True

    def stats(which):
        with m:
            img = ns["read_proxy"](m, which)
            sk, sn = ns["handles"](m, which, img)
            d = ns["analyse"](img, ns["bands"](m), sky=sk, sun=sn)["desc"]
        return dict((k, round(v, 3)) for k, v in d.items() if k.startswith("cloud"))

    ok = True
    keep = dict((k, g[k].value()) for k in ("render_preset", "resolution", "quality", "edge_steps", "sampling"))
    for i, truth in enumerate(CASES):
        set_sliders(truth)
        secs = write(tone, "clouds_%d_ref" % i, "exr")
        write(tone, "clouds_%d_ref" % i)
        print("case %d: reference rendered in %.1f s (Full, Medium)" % (i, secs))
        ref_read["file"].setValue("%s/clouds_%d_ref.exr" % (OUT, i))
        ref_read["reload"].execute()
        set_sliders(dict((k, 0.0) for k in NAMES))
        write(tone, "clouds_%d_start" % i)
        print("  ref   ", stats("ref"))
        print("  start ", stats("comp"))
        t = time.time()
        ns["match_clouds"]()
        took = time.time() - t
        found = dict((k, round(g[k].value(), 2)) for k in NAMES)
        now = dict((k, g[k].value()) for k in keep)
        print("  match  ", stats("comp"))
        print("  " + msgs[-1].replace("\n", "\n  "))
        print("  truth %s\n  found %s\n  match took %.1f s; settings back: %s" % (truth, found, took, now == keep))
        write(tone, "clouds_%d_matched" % i)
        try:
            summary = m["status"].value()
        except Exception:
            summary = ""
        print("  status:", summary)
        ok &= now == keep and "->" in msgs[-1]
        # Leave the next case from neutral.
        ns["undo_match"]()
    print(json.dumps({"ok": bool(ok)}))
    print("PASS" if ok else "FAIL")


main()
