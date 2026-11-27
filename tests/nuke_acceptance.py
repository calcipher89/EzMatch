"""Acceptance test 1 (plan r1): round trip on the demo terrain, in real NukeX. Synthetic only.

    set EZTOOLS_PLUGINS=C:/path/to/.nuke/plugins   (holds EzAtmosScatter, EzDepthHaze, EzCloudGen,
                                                   EzMatch; built groups)
    Nuke15.1.exe --nukex -i --gpu -t tests/nuke_acceptance.py

The scene: EzDepthHaze's DemoTerrain kernel (procedural mountains, rendered live through the
camera against a self-lit EzAtmosScatter sky 'Sky'), EzDepthHaze lit by a second atmos 'Atmos',
an EzCloudGen cumulus deck above the camera, and EzSunGlow last. The sun is in frame.

Case A: known Easy offsets on every tool are rendered as the reference; all sliders go back to
neutral; detect regions (the reference shares the comp's camera, so it takes the comp's handles);
then match sky, haze, clouds and sun glow in order, then (from neutral) match all twice.
Case B: the same with another camera and sun (the sun moves in frame).
Case C: case A's scene and reference saved as a look; the reference unplugged; match to look.
--diagnose (or ACCEPT_DIAGNOSE=1): no matching; with the truth sliders on, the miss per match kind
at full quality and with the draft hooks, the keys the draft moves, and a sky / glow try's time split.
Pass (planner r6): detect regions (clouds on) puts the comp horizon within 1% of the frame height
of the land's; after match all, sky and haze typical miss <= 5% with every compared key within 10%
(zones not compared because of cloud don't count), cloud cover within 0.05 and cloud miss <= 10%,
glow miss <= 10%; sliders: sky exposure and warmth within 0.1, haze amount within 15%, haze warmth
within 0.1, cloud cover within 0.05, any other slider fails only at a limit; match all twice from
neutral agrees within 0.02 and once more from the matched state moves nothing over 0.05; haze,
clouds, glow <= 30 s each, sky <= 45 s ('time per match' 45 for sky), <= 20 tries a match, match all
< 150 s. Per-kind numbers come from the node's match_log.
"""
import json
import math
import os
import time
import traceback

import nuke

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLUGINS = os.environ.get("EZTOOLS_PLUGINS", os.path.dirname(ROOT)).replace("\\", "/")
OUT = os.path.join(HERE, "out", "acceptance").replace("\\", "/")
W, H = 960, 540
CAM_H = 4300.0
TRUTH = {"sky": {"easy_exposure": 0.25, "easy_warmth": -0.15},
         "haze": {"easy_haze": 1.4, "easy_warmth": 0.15},
         "clouds": {"easy_cover": 0.1, "easy_lit": 0.3},
         "glow": {"bloom": 0.3, "core": 0.3}}
CASES = {"A": {"yaw": 0.0, "pitch": 0.0, "sun": [-0.3, 0.15, -1.0]},
         "B": {"yaw": -5.0, "pitch": 2.0, "sun": [0.12, 0.2, -1.0]}}
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, detail))


def paste(path, name=None):
    for n in nuke.selectedNodes():
        n.setSelected(False)
    nuke.nodePaste(path.replace("\\", "/"))
    g = nuke.selectedNode()
    if name:
        g.setName(name)
    g.setSelected(False)
    return g


def atmos(name, sun, haze_amount):
    g = paste(PLUGINS + "/EzAtmosScatter/groups/EzAtmosScatter_group.nk", name)
    for k, v in (("passes", "Atmosphere"), ("self_lit", True), ("units_confirmed", True), ("scene_scale", 1.0),
                 ("sun_from", "Manual"), ("light_from_hdri", False), ("sun_strength", 0.35),
                 ("camera_height", CAM_H), ("haze_amount", haze_amount), ("haze_height", 2.0),
                 ("render_resolution", "Full")):
        if g.knob(k) is not None:
            g[k].setValue(v)
    g["sun_direction"].setValue(sun)
    g["sun_color"].setValue([1.0, 0.72, 0.5])
    return g


def build(case):
    """The scene for one case; returns (final comp node, camera)."""
    nuke.scriptClear()
    root = nuke.root()
    root["format"].setValue(nuke.addFormat("%d %d 1 EzAcceptance" % (W, H)))
    root["first_frame"].setValue(1001)
    root["last_frame"].setValue(1001)
    nuke.frame(1001)
    c = CASES[case]
    cam = nuke.nodes.Camera3(name="DemoCamera") if hasattr(nuke.nodes, "Camera3") else nuke.nodes.Camera2(name="DemoCamera")
    cam["translate"].setValue([0, CAM_H, 0])
    cam["rotate"].setValue([c["pitch"], c["yaw"], 0])
    cam["focal"].setValue(35)
    cam["haperture"].setValue(36)
    cam["vaperture"].setValue(20.25)
    cam_view = nuke.nodes.Camera3(name="ViewCam") if hasattr(nuke.nodes, "Camera3") else nuke.nodes.Camera2(name="ViewCam")
    sky = atmos("Sky", c["sun"], 3.0)
    sky["output_mapping"].setValue("Camera") if sky.knob("output_mapping") else None
    sky.setInput(3, cam)                      # camera input: the sky seen through the shot camera
    ll = atmos("SkyLatLong", c["sun"], 3.0)   # the lat-long the terrain kernel samples for its sky
    lit = atmos("Atmos", c["sun"], 1.0)
    lit.setInput(0, ll)
    frame = nuke.nodes.Constant(name="Frame")
    terrain = nuke.nodes.BlinkScript(name="DemoTerrain")
    terrain.setInput(0, frame)
    terrain.setInput(1, ll)
    terrain["kernelSourceFile"].setValue(PLUGINS + "/EzDepthHaze/examples/DemoTerrain.blink")
    terrain["reloadKernelSourceFile"].execute()
    terrain["recompile"].execute()
    k = "DemoTerrain_"
    for row in range(3):
        for col in range(3):
            terrain[k + "cam_row%d" % row].setExpression("DemoCamera.world_matrix.%d" % (row * 4 + col), col)
    for i in range(3):
        terrain[k + "cam_position"].setExpression("DemoCamera.world_matrix.%d" % (3 + 4 * i), i)
    for knob in ("focal", "haperture", "vaperture"):
        terrain[k + knob].setExpression("DemoCamera." + knob)
    for i in range(3):
        terrain[k + "sun_direction"].setExpression("Sky.sun_direction.%s" % "xyz"[i], i)
    terrain[k + "sun_color"].setValue([1.0, 0.72, 0.5])
    terrain[k + "terrain_height"].setValue(2800)
    terrain[k + "terrain_scale"].setValue(4500)
    # Land over the camera's sky (the terrain's alpha is its distance; 0 is sky).
    depth = nuke.nodes.Copy(name="DistanceToDepth", from0="rgba.alpha", to0="depth.Z")
    depth.setInput(0, terrain)
    depth.setInput(1, terrain)
    solid = nuke.nodes.Expression(name="SolidAlpha", expr3="depth.Z > 0 ? 1 : 0")
    solid.setInput(0, depth)
    over = nuke.nodes.Merge2(name="LandOverSky", operation="over", also_merge="all")
    over.setInput(0, sky)
    over.setInput(1, solid)
    haze = paste(PLUGINS + "/EzDepthHaze/groups/EzDepthHaze_group.nk", "EzDepthHaze")
    haze.setInput(0, over)
    haze.setInput(1, cam)
    haze.setInput(2, lit)
    for name, value in [("haze_amount", 2.0), ("sun_scatter", 1.4), ("sky_handling", 1), ("sky_distance", 250.0),
                        ("haze_mode", 1), ("steps", 2), ("fog_density", 1.0), ("fog_top", 1800.0),
                        ("fog_softness", 600.0), ("noise_amount", 0.8), ("noise_size", 3000.0)]:
        if haze.knob(name) is not None:
            try:
                haze[name].setValue(value)
            except Exception:
                pass
    clouds = paste(PLUGINS + "/EzCloudGen/groups/EzCloudGen_group.nk", "EzCloudGen")
    clouds.setInput(0, haze)
    clouds.setInput(1, cam)
    clouds.setInput(2, lit)
    clouds["scene_scale"].setValue(1.0)
    clouds["depth_mode"].setValue("Distance")
    clouds["l1_type"].setValue("Cumulus")
    kc, tn, tk = clouds["knobChanged"].value(), nuke.thisNode, nuke.thisKnob
    nuke.thisNode, nuke.thisKnob = (lambda: clouds), (lambda: clouds["l1_type"])
    try:
        exec(kc, {"nuke": nuke, "__name__": "__main__"})
    finally:
        nuke.thisNode, nuke.thisKnob = tn, tk
    clouds["l1_base"].setValue(6000.0)
    clouds["l1_cover"].setValue(0.15)
    if clouds.knob("horizon_haze") is not None:
        clouds["horizon_haze"].setValue(0.0)
    for p in ("l2_", "l3_"):
        clouds[p + "enable"].setValue(False)
    clouds["resolution"].setValue("Full")
    clouds["sampling"].setValue("Medium")
    glow = paste(PLUGINS + "/EzMatch/groups/EzSunGlow_group.nk", "EzSunGlow")
    glow.setInput(0, clouds)
    return glow, cam


def load_code(m, msgs):
    ns = {"nuke": nuke, "__name__": "ezmatch"}
    exec(m["ezmatch_code"].value(), ns)
    ns["_group"] = lambda: m
    nuke.message = msgs.append
    nuke.ask = lambda s: True
    return ns


def write(node, name, kind="png"):
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    path = "%s/%s.%s" % (OUT, name, kind)
    w = nuke.nodes.Write(file=path, file_type=kind, channels="rgb")
    if kind == "png":
        w["colorspace"].setValue("sRGB")
    w.setInput(0, node)
    nuke.execute(w, 1001, 1001)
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


NEUTRAL_GLOW = {"core": 0.0, "core_size": 1.5, "bloom": 0.0, "bloom_size": 8.0}


def neutral(ns, kind):
    if kind == "glow":
        return dict(NEUTRAL_GLOW)
    return dict((s[0], 1.0 if s[1] == "log" else 0.0) for s in ns["TOOLS"][kind]["sliders"]())


def set_neutral(ns, tl):
    for kind in tl:
        ns["_set"](tl[kind][0], tl[kind][1], neutral(ns, kind))


def sliders(tl, ns):
    out = {}
    for kind, (nodes, _) in tl.items():
        names = [s[0] for s in ns["TOOLS"][kind]["sliders"]()]
        out[kind] = dict((k, round(nodes[0][k].value(), 3)) for k in names if nodes[0].knob(k))
    return out


def rms_miss(ns, m, keys):
    last = json.loads(m["last_measure"].value() or "{}")
    look = ns["_saved_look"](m)
    target = look["target"] if look is not None else last.get("ref", {})
    res = [r for r in ns["residuals"](target, last.get("comp", {}), keys) if r is not None]
    return math.sqrt(sum((math.exp(r) - 1) ** 2 for r in res) / len(res)) if res else float("nan")


def setup_case(case):
    final, cam = build(case)
    msgs = []
    m = paste(ROOT.replace("\\", "/") + "/groups/EzMatch_group.nk", "EzMatch1")
    m.setInput(0, final)
    m["atmos_node"].setValue("Sky Atmos SkyLatLong")
    ns = load_code(m, msgs)
    tl = tools(ns, m)
    print("case %s tools: %s" % (case, dict((k, [h.name() for h in v[0]]) for k, v in tl.items())))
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
    ref_path = write(final, "case%s_ref" % case, "exr")
    write(final, "case%s_ref" % case)
    print("case %s: reference rendered in %.1f s" % (case, time.time() - t))
    set_neutral(ns, tl)
    write(final, "case%s_start" % case)
    ref = nuke.nodes.Read(file=ref_path, name="Reference")
    m.setInput(1, ref)
    clouds = tl.get("clouds", ([None], None))[0][0]
    # The land's real horizon: detect regions with the clouds off (the depth is the terrain's
    # alone). Then detect regions as an artist would, with the clouds on (0.6: land only), and
    # check it against that.
    truth_h = None
    if clouds is not None:
        clouds["disable"].setValue(True)
        ns["detect_regions"]()
        truth_h = (m["comp_horizon_l"].getValue(1), m["comp_horizon_r"].getValue(1))
        clouds["disable"].setValue(False)
    ns["detect_regions"]()
    if truth_h is not None:
        err = max(abs(m["comp_horizon_l"].getValue(1) - truth_h[0]), abs(m["comp_horizon_r"].getValue(1) - truth_h[1])) / H
        check("case %s: horizon from detect (clouds on) within 1%% of height" % case, err <= 0.01,
              "%.2f%% (clouds on %.1f / %.1f px, land %.1f / %.1f px)" % (100 * err, m["comp_horizon_l"].getValue(1),
                                                                          m["comp_horizon_r"].getValue(1), truth_h[0], truth_h[1]))
        if os.environ.get("ACCEPT_HANDLES") == "terrain":
            m["comp_horizon_l"].setValue([m["comp_horizon_l"].getValue(0), truth_h[0]])
            m["comp_horizon_r"].setValue([m["comp_horizon_r"].getValue(0), truth_h[1]])
    for k in ("horizon_l", "horizon_r", "sun"):
        m["ref_" + k].setValue([m["comp_" + k].getValue(0), m["comp_" + k].getValue(1)])
    m["ref_sun_in_frame"].setValue(m["comp_sun_in_frame"].value())
    print("case %s handles: horizon %s %s, sun %s in frame %s" % (case, m["comp_horizon_l"].value(),
          m["comp_horizon_r"].value(), m["comp_sun"].value(), m["comp_sun_in_frame"].value()))
    ns["measure"]()
    return final, m, ns, tl, msgs


def report_found(tl, ns, label):
    found = sliders(tl, ns)
    for kind in ("sky", "haze", "clouds", "glow"):
        if kind in found:
            t = TRUTH.get(kind, {})
            print("  %s %-6s %s" % (label, kind, ", ".join("%s %.3f (truth %s)" % (k, v, t.get(k, neutral(ns, kind)[k]))
                                                         for k, v in sorted(found[kind].items()))))
    return found


# ---- Planner r6 criteria ------------------------------------------------------------------
LIMITS = {}


def _pct(r):
    return abs(math.exp(r) - 1.0)


def kind_stats(ns, m, kind):
    """(typical miss, worst key miss, n compared, worst key) against the reference or look."""
    last = json.loads(m["last_measure"].value() or "{}")
    look = ns["_saved_look"](m)
    target = look["target"] if look is not None else last.get("ref", {})
    keys = ns["TOOLS"][kind]["keys"]()
    res = [(k, r) for k, r in zip(keys, ns["residuals"](target, last.get("comp", {}), keys)) if r is not None]
    if not res:
        return float("nan"), float("nan"), 0, ""
    typ = math.sqrt(sum(_pct(r) ** 2 for _, r in res) / len(res))
    k, r = max(res, key=lambda kr: abs(kr[1]))
    return typ, _pct(r), len(res), k


def cover_err(m):
    last = json.loads(m["last_measure"].value() or "{}")
    a, b = last.get("ref", {}).get("cloud cover"), last.get("comp", {}).get("cloud cover")
    return abs(a - b) if isinstance(a, float) and isinstance(b, float) else float("nan")


def hook_log(ns, store):
    orig = ns["_log"]

    def log(n, kind, entry):
        store.append((kind, dict(entry)))
        return orig(n, kind, entry)
    ns["_log"] = log


def print_log(store, label):
    for kind, e in store:
        tries = e.get("renders") or 0
        print("    %s %-6s pass %s: miss %.3f -> %.3f, %d renders in %.1f s (%.2f s a try)" % (
            label, kind, e.get("pass"), e.get("before") or float("nan"), e.get("after") or float("nan"),
            tries, e.get("seconds") or 0, (e.get("seconds") or 0) / max(tries, 1)))


def criteria(case, label, ns, m, tl, store, took_all=None):
    found = sliders(tl, ns)
    for kind in ("sky", "haze"):
        typ, worst, n, k = kind_stats(ns, m, kind)
        check("case %s %s: %s typical miss <= 5%%" % (case, label, kind), typ <= 0.05, "%.1f%% (%d keys)" % (100 * typ, n))
        check("case %s %s: %s every compared key within 10%%" % (case, label, kind), worst <= 0.10, "worst %s %.1f%%" % (k, 100 * worst))
    ce = cover_err(m)
    typ, worst, n, k = kind_stats(ns, m, "clouds")
    check("case %s %s: cloud cover within 0.05" % (case, label), ce <= 0.05, "%.3f" % ce)
    check("case %s %s: cloud miss <= 10%%" % (case, label), typ <= 0.10, "%.1f%%" % (100 * typ))
    typ, worst, n, k = kind_stats(ns, m, "glow")
    check("case %s %s: glow miss <= 10%%%s" % (case, label, " (note: centred sun)" if case == "B" else ""), typ <= 0.10, "%.1f%% (%d keys)" % (100 * typ, n))
    s, h, c = found.get("sky", {}), found.get("haze", {}), found.get("clouds", {})
    t = TRUTH
    check("case %s %s: sky exposure within 0.1" % (case, label), abs(s.get("easy_exposure", 9) - t["sky"]["easy_exposure"]) <= 0.1, "%.3f vs %.2f" % (s.get("easy_exposure", float("nan")), t["sky"]["easy_exposure"]))
    check("case %s %s: sky warmth within 0.1" % (case, label), abs(s.get("easy_warmth", 9) - t["sky"]["easy_warmth"]) <= 0.1, "%.3f vs %.2f" % (s.get("easy_warmth", float("nan")), t["sky"]["easy_warmth"]))
    check("case %s %s: haze amount within 15%%" % (case, label), abs(h.get("easy_haze", 99) / t["haze"]["easy_haze"] - 1) <= 0.15, "%.3f vs %.2f" % (h.get("easy_haze", float("nan")), t["haze"]["easy_haze"]))
    check("case %s %s: haze warmth within 0.1" % (case, label), abs(h.get("easy_warmth", 9) - t["haze"]["easy_warmth"]) <= 0.1, "%.3f vs %.2f" % (h.get("easy_warmth", float("nan")), t["haze"]["easy_warmth"]))
    check("case %s %s: cloud cover slider within 0.05" % (case, label), abs(c.get("easy_cover", 9) - t["clouds"]["easy_cover"]) <= 0.05, "%.3f vs %.2f" % (c.get("easy_cover", float("nan")), t["clouds"]["easy_cover"]))
    at_limit = []
    checked = {("sky", "easy_exposure"), ("sky", "easy_warmth"), ("haze", "easy_haze"), ("haze", "easy_warmth"), ("clouds", "easy_cover")}
    for kind in found:
        for sl in ns["TOOLS"][kind]["sliders"]():
            if (kind, sl[0]) in checked or sl[0] not in found[kind]:
                continue
            v = found[kind][sl[0]]
            if abs(v - sl[2]) < 1e-3 or abs(v - sl[3]) < 1e-3:
                at_limit.append("%s %s=%.3f" % (kind, sl[0], v))
    check("case %s %s: no other slider ends at a limit" % (case, label), not at_limit, ", ".join(at_limit))
    first = {}
    for kind, e in store:
        first.setdefault((kind, e.get("pass")), e)
    for (kind, ps), e in sorted(first.items()):
        lim = 45.0 if kind == "sky" else 30.0
        check("case %s %s: match %s pass %s time <= %.0f s" % (case, label, kind, ps, lim), (e.get("seconds") or 0) <= lim, "%.1f s" % (e.get("seconds") or 0))
        check("case %s %s: match %s pass %s <= 20 tries" % (case, label, kind, ps), (e.get("renders") or 0) <= 20, "%d" % (e.get("renders") or 0))
    if took_all is not None:
        check("case %s %s: match all < 150 s (second pass included)" % (case, label), took_all < 150, "%.1f s" % took_all)
    return found


def run_case(case):
    final, m, ns, tl, msgs = setup_case(case)
    m["match_budget"].setValue(45)
    store = []
    hook_log(ns, store)
    for kind in ("sky", "haze", "clouds", "glow"):
        print("  start %-6s typical miss %.1f%%" % (kind, 100 * kind_stats(ns, m, kind)[0]))
    # In order (one by one).
    for kind in ("sky", "haze", "clouds", "glow"):
        if kind in tl:
            m["match_budget"].setValue(45 if kind == "sky" else 30)
            try:
                ns["match_" + kind]()
            except Exception:
                traceback.print_exc()
    print_log(store, "in order")
    report_found(tl, ns, "in order")
    write(final, "case%s_in_order" % case)
    # Match all, twice from neutral.
    m["match_budget"].setValue(45)
    runs = []
    for i in range(2):
        set_neutral(ns, tl)
        m["match_undo"].setValue("")
        del store[:]
        t = time.time()
        text = ns["match_all"]()
        took = time.time() - t
        print("  match all #%d: %.1f s" % (i + 1, took))
        print_log(store, "all #%d" % (i + 1))
        runs.append(report_found(tl, ns, "all #%d" % (i + 1)))
        if i == 0:
            criteria(case, "match all #1", ns, m, tl, list(store), took)
    diff = max(abs(runs[0][k][s] - runs[1][k][s]) for k in runs[0] for s in runs[0][k])
    check("case %s: match all twice from neutral, sliders within 0.02" % case, diff <= 0.02, "max diff %.4f" % diff)
    # Again from the matched state.
    del store[:]
    t = time.time()
    ns["match_all"]()
    print("  match all from matched: %.1f s" % (time.time() - t))
    print_log(store, "again")
    again = report_found(tl, ns, "again")
    move = max(abs(again[k][s] - runs[1][k][s]) for k in again for s in again[k])
    check("case %s: match all from the matched state moves no slider over 0.05" % case, move <= 0.05, "max move %.4f" % move)
    write(final, "case%s_match_all" % case)
    return final, m, ns, tl


def case_look():
    final, m, ns, tl, msgs = setup_case("A")
    m["look_name"].setValue("Acceptance A")
    m["save_to"].setValue("Node")
    ns["save_look"]()
    set_neutral(ns, tl)
    m.setInput(1, None)
    ns["refresh_looks"]()
    m["looks"].setValue("Node: Acceptance A")
    ns["load_look"]()
    m["match_budget"].setValue(45)
    store = []
    hook_log(ns, store)
    t = time.time()
    ns["match_look"]()
    took = time.time() - t
    print("  match to look: %.1f s" % took)
    print_log(store, "look")
    report_found(tl, ns, "look")
    criteria("C", "match to look", ns, m, tl, list(store), took)
    write(final, "caseC_look")


# ---- --diagnose: where the miss and the time go (no matching) -------------------------------
def _kind_misses(ns, ref, comp):
    out = {}
    for kind in ("sky", "haze", "clouds", "glow"):
        keys = ns["TOOLS"][kind]["keys"]()
        res = [(k, r) for k, r in zip(keys, ns["residuals"](ref, comp, keys)) if r is not None]
        rms = math.sqrt(sum(r * r for _, r in res) / len(res)) if res else float("nan")
        worst = sorted(res, key=lambda kr: -abs(kr[1]))[:5]
        out[kind] = (rms, worst, len(res), len(keys))
    return out


def _print_misses(label, mk):
    print("  %s" % label)
    for kind, (rms, worst, n, nk) in mk.items():
        print("    %-6s rms %.3f (%d of %d keys) worst: %s" % (kind, rms, n, nk,
              ", ".join("%s %+.0f%%" % (k, 100 * (math.exp(r) - 1)) for k, r in worst)))


def _set_truth(ns, tl):
    for kind, vals in TRUTH.items():
        if kind in tl:
            v = neutral(ns, kind)
            v.update(vals)
            ns["_set"](tl[kind][0], tl[kind][1], v)


def _measure_descs(ns, m):
    ns["measure"]()
    last = json.loads(m["last_measure"].value())
    return last["ref"], last["comp"]


def diagnose_case(case):
    final, m, ns, tl, msgs = setup_case(case)          # handles from the clouds-off detect
    clouds = tl["clouds"][0][0] if "clouds" in tl else None
    capi = tl["clouds"][1][0] if "clouds" in tl else None
    _set_truth(ns, tl)
    print("\n==== case %s, TRUTH sliders on every tool" % case)
    ref, full = _measure_descs(ns, m)
    _print_misses("full quality, clouds-off handles", _kind_misses(ns, ref, full))
    # Draft (what the tries see).
    if capi is not None and "match_begin" in capi:
        capi["match_begin"](clouds)
    ref_d, draft = _measure_descs(ns, m)
    _print_misses("draft hooks on (EzCloudGen match_begin), clouds-off handles", _kind_misses(ns, ref_d, draft))
    moved = []
    for k in full:
        a, b = full.get(k), draft.get(k)
        if isinstance(a, float) and isinstance(b, float) and a == a and b == b and abs(a) > 1e-6 and a * b > 0:
            moved.append((k, math.log(b / a)))
    moved.sort(key=lambda kr: -abs(kr[1]))
    print("  keys that move most, draft vs full: %s" % ", ".join("%s %+.1f%%" % (k, 100 * (math.exp(r) - 1)) for k, r in moved[:8]))
    # Time split of one sky try and one glow try (draft hooks on, as in a match).
    import time as _t
    timers = {}

    def wrap(name):
        f = ns[name]

        def g(*a, **k):
            t0 = _t.time()
            try:
                return f(*a, **k)
            finally:
                timers[name] = timers.get(name, 0.0) + _t.time() - t0
        ns[name] = g
        return f
    originals = dict((n, wrap(n)) for n in ("detail_map", "cloud_stats", "regions", "describe"))
    for kind, change in (("sky", {"easy_exposure": 0.3}), ("glow", {"bloom": 0.35})):
        if kind not in tl:
            continue
        v = dict((s[0], tl[kind][0][0][s[0]].value()) for s in ns["TOOLS"][kind]["sliders"]())
        v.update(change)
        t0 = _t.time()
        ns["_set"](tl[kind][0], tl[kind][1], v)
        t_set = _t.time() - t0
        timers.clear()
        with m:
            t0 = _t.time()
            img = ns["read_proxy"](m, "comp")
            t_read = _t.time() - t0
            t0 = _t.time()
            sky, sun = ns["handles"](m, "comp", img)
            res = ns["analyse"](img, ns["bands"](m), sky=sky, sun=sun)
            t_an = _t.time() - t0
        print("  one %s try: set sliders %.2f s, read_proxy (refresh render + sample) %.2f s, analyse %.2f s "
              "(detail_map %.2f, cloud_stats %.2f, regions %.2f, describe %.2f)" % (
                  kind, t_set, t_read, t_an, timers.get("detail_map", 0), timers.get("cloud_stats", 0),
                  timers.get("regions", 0), timers.get("describe", 0)))
    for n, f in originals.items():
        ns[n] = f
    if capi is not None and "match_end" in capi:
        capi["match_end"](clouds)
    # The 0.5.0 detect (clouds on: the depth skyline follows the deck).
    _set_truth(ns, tl)
    ns["detect_regions"]()
    for k in ("horizon_l", "horizon_r", "sun"):
        m["ref_" + k].setValue([m["comp_" + k].getValue(0), m["comp_" + k].getValue(1)])
    m["ref_sun_in_frame"].setValue(m["comp_sun_in_frame"].value())
    print("  0.5.0 detect handles (clouds on): horizon %s %s, sun %s" % (m["comp_horizon_l"].value(),
          m["comp_horizon_r"].value(), m["comp_sun"].value()))
    ref_o, full_o = _measure_descs(ns, m)
    _print_misses("full quality, 0.5.0 handles (clouds on)", _kind_misses(ns, ref_o, full_o))


def diagnose():
    for case in os.environ.get("ACCEPT_CASES", "A,B").split(","):
        if case in CASES:
            try:
                diagnose_case(case)
            except Exception:
                traceback.print_exc()


def main():
    if os.environ.get("ACCEPT_DIAGNOSE") or "--diagnose" in __import__("sys").argv:
        diagnose()
        return
    if os.environ.get("PREVIEW"):
        for case in ("A", "B"):
            final, cam = build(case)
            for n in ("Sky", "SkyLatLong", "DemoTerrain", "LandOverSky", "EzDepthHaze", "EzCloudGen", "EzSunGlow"):
                node = nuke.toNode(n)
                t = time.time()
                write(node, "preview%s_%s" % (case, n))
                print("PREVIEW %s %s %dx%d %.1f s" % (case, n, node.width(), node.height(), time.time() - t))
        return
    if os.environ.get("HANDLES_ONLY"):
        for case in ("A", "B"):
            final, m, ns, tl, msgs = setup_case(case)
        return
    which = os.environ.get("ACCEPT_CASES", "A,B,C").split(",")
    for case in which:
        print("\n======== case %s" % case)
        try:
            case_look() if case == "C" else run_case(case)
        except Exception:
            traceback.print_exc()
            check("case %s ran" % case, False)
    print(json.dumps({"ok": all(r[1] for r in RESULTS)}))
    print("PASS" if all(r[1] for r in RESULTS) else "FAIL")


main()
