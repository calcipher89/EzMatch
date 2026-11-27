"""Looks round trip in real NukeX, on our own synthetic scene (no plates, no reference stills).

    set EZMATCH_SCENE=C:/path/to/scene.nk     (EzAtmosScatter + EzDepthHaze + EzCloudGen; its
                                                final comp feeds a Write named WriteFinal)
    set EZMATCH_ATMOS=Atmos HazeAtmos         (the EzAtmosScatter nodes that make the sky)
    set EZMATCH_CAMERA=ShotCamera  EZMATCH_SUN=Sun   (for the camera B check)
    Nuke15.1.exe --nukex -i --gpu -t tests/nuke_looks.py

1. Renders the scene with known Easy slider offsets as the reference, puts the sliders back to
   neutral, measures, and saves the look to Node and to a temp User folder.
2. Unplugs the reference, loads the look and presses match to look: checks the sky and haze
   numbers land within 10% of the look's, the time, and that EzCloudGen's render settings come
   back. undo match, then match to look again: the sliders must agree within 0.02.
3. Saves the script, reopens it: the look must still be loaded and listed under Node.
4. Camera B: turns the camera and moves the sun's azimuth, then measure, load look and match to
   look: no error, a warning in the status, and the miss falls.
Writes tests/out/looks_*.png and prints PASS/FAIL per check.
"""
import json
import math
import os
import tempfile
import time
import traceback

import nuke

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out").replace("\\", "/")
SCENE = os.environ.get("EZMATCH_SCENE", "").replace("\\", "/")
ATMOS = os.environ.get("EZMATCH_ATMOS", "Atmos HazeAtmos")
CAMERA = os.environ.get("EZMATCH_CAMERA", "ShotCamera")
SUN = os.environ.get("EZMATCH_SUN", "Sun")
LOOK = "Test look"
# The known look: Easy slider offsets from neutral, per tool kind.
TRUTH = {"sky": {"easy_exposure": 0.25, "easy_warmth": -0.15},
         "haze": {"easy_haze": 1.4, "easy_warmth": 0.15},
         "clouds": {"easy_cover": 0.1, "easy_lit": 0.3}}
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, detail))


def paste(path):
    for n in nuke.selectedNodes():
        n.setSelected(False)
    nuke.nodePaste(path)
    return nuke.selectedNode()


def load_code(m, msgs):
    ns = {"nuke": nuke, "__name__": "ezmatch"}
    exec(m["ezmatch_code"].value(), ns)
    ns["_group"] = lambda: m
    nuke.message = msgs.append
    nuke.ask = lambda s: True
    return ns


def write(node, name, kind="png"):
    path = "%s/%s.%s" % (OUT, name, kind)
    w = nuke.nodes.Write(file=path, file_type=kind, channels="rgb")
    if kind == "png":
        w["colorspace"].setValue("sRGB")
    w.setInput(0, node)
    f = int(nuke.frame())
    nuke.execute(w, f, f)
    nuke.delete(w)
    return path


def tools(ns, m):
    out = {}
    for kind in ("sky", "haze", "clouds", "glow"):
        try:
            nodes = ns["find_tool"](m, kind)
        except ValueError:
            continue
        out[kind] = (nodes, [ns["_api"](h) for h in nodes])
    return out


def neutral(ns, kind):
    return dict((s[0], 1.0 if s[1] == "log" else 0.0) for s in ns["TOOLS"][kind]["sliders"]())


def sliders(tl, ns):
    out = {}
    for kind, (nodes, _) in tl.items():
        names = [s[0] for s in ns["TOOLS"][kind]["sliders"]()]
        out[kind] = dict((k, round(nodes[0][k].value(), 4)) for k in names if nodes[0].knob(k))
    return out


def render_settings(tl):
    out = {}
    if "clouds" in tl:
        h = tl["clouds"][0][0]
        out[h.name()] = dict((k, h[k].value()) for k in ("render_preset", "resolution", "quality", "edge_steps", "sampling"))
    for h in tl.get("sky", ([], []))[0]:
        out[h.name()] = dict((k, h[k].value()) for k in ("quality", "viewer_resolution", "render_resolution") if h.knob(k))
    return out


def misses(ns, m, keys):
    """|comp/target - 1| per key, against the loaded look (or the reference)."""
    last = json.loads(m["last_measure"].value() or "{}")
    look = ns["_saved_look"](m)
    target = look["target"] if look is not None else last.get("ref", {})
    comp = last.get("comp", {})
    res = ns["residuals"](target, comp, keys)
    return dict((k, abs(math.exp(r) - 1.0)) for k, r in zip(keys, res) if r is not None)


def rms(d):
    v = list(d.values())
    return math.sqrt(sum(x * x for x in v) / len(v)) if v else float("nan")


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    if not SCENE:
        raise SystemExit("set EZMATCH_SCENE to a scene .nk (see the docstring)")
    nuke.scriptOpen(SCENE)
    final = nuke.toNode("WriteFinal").input(0)
    msgs = []
    m = paste(ROOT.replace("\\", "/") + "/groups/EzMatch_group.nk")
    m.setInput(0, final)
    m["atmos_node"].setValue(ATMOS)
    ns = load_code(m, msgs)
    tl = tools(ns, m)
    print("tools:", dict((k, [h.name() for h in v[0]]) for k, v in tl.items()))
    sky_keys, haze_keys = list(ns["SKY_RESIDUALS"]), list(ns["HAZE_RESIDUALS"])

    # ---- 1. The reference: known offsets, rendered; then back to neutral.
    for kind, (nodes, apis) in tl.items():
        for h, api in zip(nodes, apis):
            if api is not None and h.knob("easy_base") is not None and not h["easy_base"].value():
                api["rebase"](h)
    for kind, vals in TRUTH.items():
        if kind in tl:
            v = neutral(ns, kind)
            v.update(vals)
            ns["_set"](tl[kind][0], tl[kind][1], v)
    t = time.time()
    ref_path = write(final, "looks_ref", "exr")
    write(final, "looks_ref")
    print("reference rendered in %.1f s" % (time.time() - t))
    for kind in tl:
        ns["_set"](tl[kind][0], tl[kind][1], neutral(ns, kind))
    write(final, "looks_start")
    ref = nuke.nodes.Read(file=ref_path, name="LooksRef")
    m.setInput(1, ref)
    ns["detect_regions"]()
    for k in ("horizon_l", "horizon_r", "sun"):       # same camera: the comp's handles
        m["ref_" + k].setValue([m["comp_" + k].getValue(0), m["comp_" + k].getValue(1)])
    m["ref_sun_in_frame"].setValue(m["comp_sun_in_frame"].value())
    ns["measure"]()
    before = misses(ns, m, sky_keys + haze_keys)
    print("start miss vs reference: rms %.3f" % rms(before))
    m["look_name"].setValue(LOOK)
    m["save_to"].setValue("Node")
    check("save look to Node", ns["save_look"]() == "this node", m["status"].value())
    user_dir = tempfile.mkdtemp(prefix="ezlooks_").replace("\\", "/")
    m["user_looks_dir"].setValue(user_dir)
    m["save_to"].setValue("User")
    where = ns["save_look"]()
    check("save look to User", where and os.path.isfile(where), where)

    # ---- 2. No reference: load the look, match to it.
    m.setInput(1, None)
    looks = ns["refresh_looks"]()
    check("looks listed", "Node: " + LOOK in looks and "User: " + LOOK in looks, looks)
    m["looks"].setValue("Node: " + LOOK)
    ns["load_look"]()
    check("look loaded, target Saved look", m["target"].value() == "Saved look", m["status"].value())
    keep = render_settings(tl)
    t = time.time()
    try:
        text = ns["match_look"]()
    except Exception:
        traceback.print_exc()
        text = None
    took = time.time() - t
    print(text)
    write(final, "looks_matched")
    after = misses(ns, m, sky_keys + haze_keys)
    sky_after = dict((k, v) for k, v in after.items() if k in sky_keys)
    haze_after = dict((k, v) for k, v in after.items() if k in haze_keys)
    worst = sorted(after.items(), key=lambda kv: -kv[1])[:5]
    print("after: sky rms %.3f max %.3f; haze rms %.3f max %.3f; worst %s" % (
        rms(sky_after), max(sky_after.values() or [0]), rms(haze_after), max(haze_after.values() or [0]),
        [(k, round(v, 3)) for k, v in worst]))
    check("match to look ran", text is not None)
    check("sky numbers within 10% (rms)", rms(sky_after) <= 0.10, "rms %.3f" % rms(sky_after))
    check("haze numbers within 10% (rms)", rms(haze_after) <= 0.10, "rms %.3f" % rms(haze_after))
    check("under 60 s", took < 60, "%.1f s" % took)
    check("render settings restored (EzCloudGen and every atmos)", render_settings(tl) == keep, (render_settings(tl), keep))
    first = sliders(tl, ns)
    print("truth %s\nfound %s" % (TRUTH, first))
    ns["undo_match"]()
    t = time.time()
    ns["match_look"]()
    took2 = time.time() - t
    second = sliders(tl, ns)
    diff = max(abs(first[k][s] - second[k][s]) for k in first for s in first[k])
    check("same result on a second run (sliders within 0.02)", diff <= 0.02, "max diff %.4f; %.1f s" % (diff, took2))

    # ---- 3. Save, reopen: the look comes back.
    nk = "%s/looks_test.nk" % OUT
    nuke.scriptSaveAs(nk, 1)
    name = m.name()
    nuke.scriptClear()
    nuke.scriptOpen(nk)
    m = nuke.toNode(name)
    msgs = []
    ns = load_code(m, msgs)
    looks = ns["refresh_looks"]()
    loaded = ns["_saved_look"](m)
    check("reopened: look still loaded", loaded is not None and loaded.get("name") == LOOK,
          "target %s" % m["target"].value())
    check("reopened: listed under Node", "Node: " + LOOK in looks, looks)

    # ---- 4. Camera B: another view and a different sun azimuth.
    tl = tools(ns, m)
    cam, sun = nuke.toNode(CAMERA), nuke.toNode(SUN)
    if cam is not None:
        r = list(cam["rotate"].value())
        cam["rotate"].setValue([r[0], r[1] + 8.0, r[2]])
    if sun is not None:
        x, y, z = sun["translate"].value()
        a = math.radians(20.0)
        sun["translate"].setValue([x * math.cos(a) + z * math.sin(a), y, -x * math.sin(a) + z * math.cos(a)])
    try:
        ns["detect_regions"]()
        ns["measure"]()
        b0 = rms(misses(ns, m, sky_keys + haze_keys))
        ns["load_look"]()
        status = m["status"].value()
        t = time.time()
        ns["match_look"]()
        tb = time.time() - t
        b1 = rms(misses(ns, m, sky_keys + haze_keys))
        write(m.input(0), "looks_cameraB_matched")
        ok = True
    except Exception:
        traceback.print_exc()
        ok, status, b0, b1, tb = False, "", float("nan"), float("nan"), 0
    check("camera B: no error", ok)
    check("camera B: a warning in the status", ";" in status, status)
    check("camera B: the miss falls", b1 < b0, "rms %.3f -> %.3f in %.1f s" % (b0, b1, tb))
    print(json.dumps({"ok": all(r[1] for r in RESULTS)}))
    print("PASS" if all(r[1] for r in RESULTS) else "FAIL")


main()
