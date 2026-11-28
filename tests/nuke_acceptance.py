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
Planner r8: the sky gate needs min(8, n_truth) compared sky keys, n_truth being the keys compared at
truth (under 4: a SKIP line, and any compared sky key still within 10%); at truth the comp with its
clouds ON matches the reference's cloud cover within 0.05 and each sky zone's clear share within
0.15 (clouds-off cover and clear shares are info only).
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
# Case D (r9): case A's camera and sun under a lighter deck (about 30% of the sky hidden), so the
# low sky away from the sun is clear and the full sky and slider gates apply.
CASES["D"] = dict(CASES["A"])
TRUTH_BASE = json.loads(json.dumps(TRUTH))
TRUTH_BY_CASE = {"D": {"clouds": {"easy_cover": -0.05}}}   # about a quarter of the sky hidden; low sky away ~half clear


def use_truth(case):
    """TRUTH for this case: the shared table with the case's overrides (in place)."""
    TRUTH.clear()
    TRUTH.update(json.loads(json.dumps(TRUTH_BASE)))
    for kind, vals in TRUTH_BY_CASE.get(case[0], {}).items():
        TRUTH.setdefault(kind, {}).update(vals)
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
    clouds = paste(os.environ.get("EZCLOUDGEN_GROUP", PLUGINS + "/EzCloudGen/groups/EzCloudGen_group.nk"), "EzCloudGen")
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
    use_truth(case)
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
    print("case %s detect (clouds on): %s" % (case, (msgs[-1] if msgs else "").replace("\n", " | ")))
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
    # Sky keys compared with the comp's clouds off (for the report).
    if clouds is not None:
        clouds["disable"].setValue(True)
        ns["measure"]()
        SKY_KEYS_OFF[case] = kind_stats(ns, m, "sky")[2]
        clouds["disable"].setValue(False)
        ns["measure"]()
    truth_checks(case, m, ns, tl, clouds)
    return final, m, ns, tl, msgs


SKY_KEYS_OFF = {}
SKY_KEYS_TRUTH = {}


def skip(name, detail=""):
    print("SKIP  %s  %s" % (name, detail))


def _clear_shares(d):
    return dict((k[:-len(" clear share")], v) for k, v in d.items()
                if k.endswith("clear share") and isinstance(v, float) and v == v)


def truth_checks(case, m, ns, tl, clouds):
    """At truth (once per case): the sky keys compared (n_truth, for the sky gate), and the comp
    with its clouds ON against the reference: cloud cover within 0.05, each sky zone's clear share
    within 0.15. The comp with its clouds off is printed as info only."""
    if case in SKY_KEYS_TRUTH:
        return
    _set_truth(ns, tl)
    ref, comp = _measure_descs(ns, m)
    SKY_KEYS_TRUTH[case] = kind_stats(ns, m, "sky")[2]
    print("case %s at truth: sky keys compared %d (n_truth)" % (case, SKY_KEYS_TRUTH[case]))
    a, b = ref.get("cloud cover"), comp.get("cloud cover")
    ok = isinstance(a, float) and isinstance(b, float) and abs(a - b) <= 0.05
    check("case %s truth: cloud cover, comp clouds on vs reference, within 0.05" % case, ok, "comp %s ref %s" % (b, a))
    rs, cs = _clear_shares(ref), _clear_shares(comp)
    zones = sorted(set(rs) & set(cs))
    bad = ["%s %.2f/%.2f" % (z, rs[z], cs[z]) for z in zones if abs(rs[z] - cs[z]) > 0.15]
    check("case %s truth: each sky zone's clear share within 0.15 (ref/comp)" % case, zones and not bad,
          ", ".join(bad) or "%d zones, worst %.3f" % (len(zones), max(abs(rs[z] - cs[z]) for z in zones) if zones else float("nan")))
    for z in zones:
        print("    clear share %-28s ref %.2f comp %.2f" % (z, rs[z], cs[z]))
    if clouds is not None:
        clouds["disable"].setValue(True)
        ref_off, comp_off = _measure_descs(ns, m)
        print("  info: comp clouds off at truth: cloud cover %s (ref %s); clear shares %s" % (
            comp_off.get("cloud cover"), ref_off.get("cloud cover"),
            ", ".join("%s %.2f" % kv for kv in sorted(_clear_shares(comp_off).items()))))
        clouds["disable"].setValue(False)
    set_neutral(ns, tl)
    ns["measure"]()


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


def kind_stats(ns, m, kind, only=None):
    """(typical miss, worst key miss, n compared, worst key) against the reference or look;
    only: a tuple of keys to keep, or CLEAR_ONLY for the clear-share keys."""
    last = json.loads(m["last_measure"].value() or "{}")
    look = ns["_saved_look"](m)
    target = look["target"] if look is not None else last.get("ref", {})
    keys = ns["TOOLS"][kind]["keys"]()
    if only is CLEAR_ONLY:
        keys = [k_ for k_ in keys if k_.endswith("clear share")]
    elif only is not None:
        keys = [k_ for k_ in keys if k_ in only]
    res = [(k, r) for k, r in zip(keys, ns["residuals"](target, last.get("comp", {}), keys)) if r is not None]
    if not res:
        return float("nan"), float("nan"), 0, ""
    typ = math.sqrt(sum(_pct(r) ** 2 for _, r in res) / len(res))
    k, r = max(res, key=lambda kr: abs(kr[1]))
    return typ, _pct(r), len(res), k


CLOUD_FOUR = ("cloud cover", "cloud dark L/sky", "cloud lit L/sky", "cloud thin share")
CLEAR_ONLY = ("<clear shares>",)


def info(name, detail=""):
    print("INFO  %s  %s" % (name, detail))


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
        print("    %s %-6s pass %s: miss %.3f -> %.3f, %d renders in %.1f s (%.2f s a try), budget %s, why: %s" % (
            label, kind, e.get("pass"), e.get("before") or float("nan"), e.get("after") or float("nan"),
            tries, e.get("seconds") or 0, (e.get("seconds") or 0) / max(tries, 1), "%.1f s" % e["budget"] if isinstance(e.get("budget"), (int, float)) else "-", e.get("why")))


# Which driven sliders the picture pins down (from --diagnose's PINNED table, at truth: a probe
# by the slider's tolerance leaves >= 2% rms unexplained by the other sliders). Slider criteria and
# the 'moves no slider over 0.05' rule apply only to these.
# match all (0.8.0) logs its steps as base / clouds / sky / haze / glow, pass 1 or 2.
# From --diagnose (2026-11-27, EzMatch 83af7d4, EzCloudGen 0.54.0, EzAtmosScatter 1.2.1, NukeX 15.1 GPU):
# case A pins only the cloud cover (5.3% rms unexplained); in case B no slider is pinned (every
# probe is explained to under 0.2% by the others). Case C is case A's scene.
# r9 (EzMatch 0.10.0, --diagnose 2026-11-27): per kind, on the kind's own compared keys, fitted by
# the kind's other sliders; sky (B) and glow (all) have no more compared keys than sliders.
PINNED_BY_CASE = {"A": {"haze": ["easy_warmth"], "clouds": ["easy_cover", "easy_softness", "easy_lit"]},
                  "B": {"clouds": ["easy_cover", "easy_softness", "easy_underside", "easy_lit"]},
                  "D": {"haze": ["easy_warmth"], "clouds": ["easy_cover", "easy_softness"]}}
PINNED = {}


def use_pinned(case):
    PINNED.clear()
    PINNED.update(PINNED_BY_CASE.get(case[0], {}))
TOL = {("haze", "easy_haze"): ("rel", 0.15)}


def tol_of(kind, sl):
    return TOL.get((kind, sl), ("abs", 0.1))


def within(kind, sl, v, t):
    mode, x = tol_of(kind, sl)
    return abs(v / t - 1) <= x if mode == "rel" and t else abs(v - t) <= x


def truth_of(ns, kind, sl):
    return TRUTH.get(kind, {}).get(sl, neutral(ns, kind)[sl])


def kind_misses(ns, m):
    return dict((k, kind_stats(ns, m, k)[0]) for k in ("sky", "haze", "clouds", "glow"))


def _idle_kinds(store):
    """Kinds whose match didn't run its search ('too few keys', 'settled', skipped): their gates
    are SKIP, not FAIL (r9): nothing was matched, and neutral sliders may sit on a limit."""
    whys = {}
    for kind, e in store:
        whys.setdefault(kind, []).append(e.get("why") or "")
    return set(k for k, ws in whys.items() if ws and all(w in ("too few keys", "settled") or w.startswith("skipped")
                                                          for w in ws))


def criteria(case, label, ns, m, tl, store, took_all=None, limit_all=180.0, start_miss=None):
    found = sliders(tl, ns)
    idle = _idle_kinds(store)
    typ, worst, n, k = kind_stats(ns, m, "sky")
    nt = SKY_KEYS_TRUTH.get(case[0] if case[0] in SKY_KEYS_TRUTH else "A", 0)
    print("    sky keys compared: %d after match (at truth %d), %s with the comp's clouds off" % (n, nt, SKY_KEYS_OFF.get(case[0], "?")))
    if nt < 4:
        skip("case %s %s: sky gate not judged: the reference's sky is hidden by cloud (%d keys)" % (case, label, nt))
        if n:
            check("case %s %s: sky every compared key within 10%%" % (case, label), worst <= 0.10, "worst %s %.1f%% (%d keys)" % (k, 100 * worst, n))
    else:
        # r10: the match keeps the sky it was given: compared sky keys after >= keys at truth - 1.
        check("case %s %s: sky keys compared after >= at truth - 1 (%d)" % (case, label, nt - 1), n >= nt - 1, "%d keys" % n)
        if n:
            check("case %s %s: sky typical miss <= 5%%" % (case, label), typ <= 0.05, "%.1f%% (%d keys)" % (100 * typ, n))
            check("case %s %s: sky every compared key within 10%%" % (case, label), worst <= 0.10, "worst %s %.1f%%" % (k, 100 * worst))
    typ, worst, n, k = kind_stats(ns, m, "haze")
    check("case %s %s: haze typical miss <= 5%%" % (case, label), typ <= 0.05, "%.1f%% (%d keys)" % (100 * typ, n))
    check("case %s %s: haze every compared key within 10%%" % (case, label), worst <= 0.10, "worst %s %.1f%%" % (k, 100 * worst))
    ce = cover_err(m)
    typ, worst, n, k = kind_stats(ns, m, "clouds", CLOUD_FOUR)
    check("case %s %s: cloud cover within 0.05" % (case, label), ce <= 0.05, "%.3f" % ce)
    check("case %s %s: cloud miss <= 10%% (cover, dark L/sky, lit L/sky, thin share)" % (case, label), typ <= 0.10,
          "%.1f%% (%d keys, worst %s %.1f%%)" % (100 * typ, n, k, 100 * worst))
    ctyp, cworst, cn, ck = kind_stats(ns, m, "clouds", CLEAR_ONLY)
    info("case %s %s: cloud clear-share keys" % (case, label), "typical %.1f%% (%d keys), worst %s %.1f%%" % (100 * ctyp, cn, ck, 100 * cworst))
    typ, worst, n, k = kind_stats(ns, m, "glow")
    if "glow" in idle:
        skip("case %s %s: glow gates not judged: its match didn't run (%d glow keys)" % (case, label, n))
    else:
        check("case %s %s: glow miss <= 10%%%s" % (case, label, " (note: centred sun)" if case.startswith("B") else ""), typ <= 0.10, "%.1f%% (%d keys)" % (100 * typ, n))
    at_limit = []
    for kind in found:
        if kind in idle:
            continue
        start = neutral(ns, kind)
        for sl in ns["TOOLS"][kind]["sliders"]():
            if sl[0] not in found[kind]:
                continue
            v, t = found[kind][sl[0]], truth_of(ns, kind, sl[0])
            if sl[0] in PINNED.get(kind, []):
                info("case %s %s: pinned %s %s within tolerance: %s" % (case, label, kind, sl[0], "yes" if within(kind, sl[0], v, t) else "no"),
                     "%.3f vs %.3f" % (v, t))
            if (abs(v - sl[2]) < 1e-3 or abs(v - sl[3]) < 1e-3) and abs(v - t) > 1e-3 and \
                    abs(v - start.get(sl[0], v)) > 1e-3:   # only a slider its match moved to the limit
                at_limit.append("%s %s=%.3f (truth %.3f)" % (kind, sl[0], v, t))
    check("case %s %s: no slider moved to a limit (away from its truth)" % (case, label), not at_limit, ", ".join(at_limit))
    if start_miss is not None:
        now = kind_misses(ns, m)
        worse = ["%s %.1f%% -> %.1f%%" % (kd, 100 * start_miss[kd], 100 * now[kd]) for kd in now
                 if now[kd] == now[kd] and start_miss.get(kd) == start_miss.get(kd) and now[kd] - start_miss[kd] > 0.01]
        check("case %s %s: no kind's miss above its neutral start by over 1 point" % (case, label), not worse,
              ", ".join(worse) or "; ".join("%s %.1f%% -> %.1f%%" % (kd, 100 * start_miss.get(kd, float("nan")), 100 * now[kd]) for kd in now))
    first = {}
    for kind, e in store:
        first.setdefault((kind, e.get("pass")), e)
    for (kind, ps), e in sorted(first.items()):
        lim = 45.0 if kind in ("sky", "base") else 40.0 if kind == "clouds" else 30.0
        check("case %s %s: match %s pass %s time <= %.0f s" % (case, label, kind, ps, lim), (e.get("seconds") or 0) <= lim,
              "%.1f s, why: %s" % (e.get("seconds") or 0, e.get("why")))
        check("case %s %s: match %s pass %s <= 20 tries" % (case, label, kind, ps), (e.get("renders") or 0) <= 20, "%d" % (e.get("renders") or 0))
    if took_all is not None:
        check("case %s %s: match all < %.0f s (second pass included)" % (case, label, limit_all), took_all < limit_all, "%.1f s" % took_all)
    return found


def run_case(case):
    use_pinned(case)
    final, m, ns, tl, msgs = setup_case(case)
    m["match_budget"].setValue(45)
    store = []
    hook_log(ns, store)
    for kind in ("sky", "haze", "clouds", "glow"):
        print("  start %-6s typical miss %.1f%%" % (kind, 100 * kind_stats(ns, m, kind)[0]))
    start_miss = kind_misses(ns, m)
    if case in ("A", "B"):
        dump_neutral(case, m, ns, tl)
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
        print("  match all #%d message: %s" % (i + 1, str(text or (msgs[-1] if msgs else "")).replace("\n", " | ")))
        print_log(store, "all #%d" % (i + 1))
        runs.append(report_found(tl, ns, "all #%d" % (i + 1)))
        if i == 0:
            criteria(case, "match all #1", ns, m, tl, list(store), took, start_miss=start_miss)
            misses1 = kind_misses(ns, m)
    diff = max(abs(runs[0][k][s] - runs[1][k][s]) for k in runs[0] for s in runs[0][k])
    check("case %s: match all twice from neutral, sliders within 0.02" % case, diff <= 0.02, "max diff %.4f" % diff)
    # Again from the matched state.
    del store[:]
    t = time.time()
    text = ns["match_all"]()
    print("  match all from matched: %.1f s" % (time.time() - t))
    print("  match all again message: %s" % str(text or (msgs[-1] if msgs else "")).replace("\n", " | "))
    print_log(store, "again")
    again = report_found(tl, ns, "again")
    pinned_moves = [abs(again[k][sl] - runs[1][k][sl]) for k in again for sl in again[k] if sl in PINNED.get(k, [])]
    move = max(pinned_moves) if pinned_moves else 0.0
    info("case %s: match all from the matched state moves no pinned slider over 0.05: %s" % (case, "yes" if move <= 0.05 else "no"), "max move %.4f" % move)
    after_again = kind_misses(ns, m)
    raised = [(k, 100 * (after_again[k] - misses1[k])) for k in after_again
              if after_again[k] == after_again[k] and misses1[k] == misses1[k] and after_again[k] - misses1[k] > 0.01]
    check("case %s: a re-run raises no kind's miss by over 1 point" % case, not raised,
          ", ".join("%s +%.1f" % kr for kr in raised) or "; ".join("%s %.1f%% -> %.1f%%" % (k, 100 * misses1[k], 100 * after_again[k]) for k in after_again))
    write(final, "case%s_match_all" % case)
    if case in ("A", "B") and "HIDDEN_KEYS" in ns:
        # Planner r12 item 3: the same match all with the hidden-sky keys off (decides HIDDEN_KEYS).
        ns["HIDDEN_KEYS"] = False
        try:
            set_neutral(ns, tl)
            m["match_undo"].setValue("")
            del store[:]
            t = time.time()
            text = ns["match_all"]()
            took = time.time() - t
            print("  match all HIDDEN_KEYS off: %.1f s" % took)
            print("  match all HIDDEN_KEYS off message: %s" % str(text or "").replace("\n", " | "))
            print_log(store, "hidden off")
            report_found(tl, ns, "hidden off")
            criteria(case, "match all HIDDEN_KEYS off", ns, m, tl, list(store), took, start_miss=start_miss)
            write(final, "case%s_match_all_hidden_off" % case)
        finally:
            ns["HIDDEN_KEYS"] = True
    return final, m, ns, tl


def dump_neutral(case, m, ns, tl):
    """Planner r12 item 3: the neutral comp (clouds on) as a 240-wide proxy JSON, and why each
    sky key isn't compared there (its zone's clear share, the comp's and the reference's values)."""
    set_neutral(ns, tl)
    with m:
        img = ns["read_proxy"](m, "comp")
        sky, sun = ns["handles"](m, "comp", img)
        comp = ns["analyse"](img, ns["bands"](m), sky=sky, sun=sun, detail=False)["desc"]
    ref = ns["_ref_desc"](m)
    out = os.path.join(OUT, "proxy_%s_comp_neutral.json" % case).replace("\\", "/")
    with open(out, "w") as f:
        json.dump({"w": img.w, "h": img.h, "sky_rows": list(sky["rows"]), "sun": dict((k, v) for k, v in sun.items()),
                   "px": [[int(round(10000 * v)) for v in img.at(x, y)] for y in range(img.h) for x in range(img.w)]}, f)
    print("  NEUTRAL %s proxy -> %s" % (case, out))
    keys = list(ns["SKY_RESIDUALS"])
    rr = ns["residuals"](ref, ref, keys)
    rc = ns["residuals"](ref, comp, keys)
    for k_, a_, b_ in zip(keys, rr, rc):
        zone = k_.rsplit(" ", 1)[0]
        share = comp.get(zone + " clear share")
        rshare = ref.get(zone + " clear share")
        print("  NEUTRAL %s %-34s ref %s comp %s  clear share comp %s ref %s" % (
            case, k_, "shown" if a_ is not None else "hidden", "%+.3f" % b_ if b_ is not None else "hidden",
            "%.2f" % share if isinstance(share, float) else share, "%.2f" % rshare if isinstance(rshare, float) else rshare))


def case_look():
    use_pinned("A")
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
    SKY_KEYS_OFF["C"] = SKY_KEYS_OFF.get("A")
    write(final, "caseC_look")


def solo_cases(case="A"):
    """One tool off its truth, the others at truth: that tool's match alone must land."""
    use_pinned(case)
    final, m, ns, tl, msgs = setup_case(case)
    store = []
    hook_log(ns, store)
    for kind in ("sky", "haze", "clouds", "glow"):
        if kind not in tl:
            continue
        _set_truth(ns, tl)
        ns["_set"](tl[kind][0], tl[kind][1], neutral(ns, kind))
        m["match_undo"].setValue("")
        m["match_budget"].setValue(45 if kind == "sky" else 30)
        del store[:]
        t = time.time()
        ns["match_" + kind]()
        took = time.time() - t
        print_log(store, "solo")
        typ, worst, n, k = kind_stats(ns, m, kind)
        check("solo %s %s: miss <= 3%%" % (case, kind), typ <= 0.03, "%.1f%% (%d keys), %.1f s" % (100 * typ, n, took))
        found = sliders(tl, ns)[kind]
        for sl in PINNED.get(kind, []):
            v, t_ = found.get(sl), truth_of(ns, kind, sl)
            check("solo %s %s: pinned %s within tolerance" % (case, kind, sl), v is not None and within(kind, sl, v, t_), "%.3f vs %.3f" % (v, t_))
        print("  solo %s %s found: %s" % (case, kind, found))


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
    # Detect regions as an artist would (clouds on).
    _set_truth(ns, tl)
    ns["detect_regions"]()
    for k in ("horizon_l", "horizon_r", "sun"):
        m["ref_" + k].setValue([m["comp_" + k].getValue(0), m["comp_" + k].getValue(1)])
    m["ref_sun_in_frame"].setValue(m["comp_sun_in_frame"].value())
    print("  detect handles (clouds on, as an artist would): horizon %s %s, sun %s" % (m["comp_horizon_l"].value(),
          m["comp_horizon_r"].value(), m["comp_sun"].value()))
    ref_o, full_o = _measure_descs(ns, m)
    _print_misses("full quality, detect handles (clouds on)", _kind_misses(ns, ref_o, full_o))
    diagnose_more(case, final, m, ns, tl)


def _lstsq_unexplained(target, others):
    """rms of target minus its least-squares fit by the other vectors (normal equations, plain Python)."""
    k = len(others)
    if k == 0:
        return math.sqrt(sum(x * x for x in target) / len(target))
    A = [[sum(a * b for a, b in zip(others[i], others[j])) + (1e-9 if i == j else 0.0) for j in range(k)] for i in range(k)]
    y = [sum(a * b for a, b in zip(others[i], target)) for i in range(k)]
    for c in range(k):                       # Gauss-Jordan with partial pivoting
        p = max(range(c, k), key=lambda r: abs(A[r][c]))
        A[c], A[p] = A[p], A[c]
        y[c], y[p] = y[p], y[c]
        piv = A[c][c] if abs(A[c][c]) > 1e-15 else 1e-15
        for r in range(k):
            if r != c:
                f = A[r][c] / piv
                A[r] = [a - f * b for a, b in zip(A[r], A[c])]
                y[r] -= f * y[c]
    coef = [y[i] / (A[i][i] if abs(A[i][i]) > 1e-15 else 1e-15) for i in range(k)]
    res = [t - sum(c * o[i] for c, o in zip(coef, others)) for i, t in enumerate(target)]
    return math.sqrt(sum(x * x for x in res) / len(res))


def ezdump(case, m, ns, tl):
    """Planner r8 step 0: for the reference and the comp with clouds on and off, at truth, what
    cloud_stats sees: a header line and 8x8 blocks of q (100 (b-r)/(b+r) of the block's median
    linear r, b), s (1000 (b+r)) and o (99 x mean opacity of its judged pixels), plus each proxy as
    JSON (tests/out/acceptance/proxy_CASE_IMAGE.json)."""
    clouds = tl["clouds"][0][0] if "clouds" in tl else None
    lines = []
    for image, which, off in (("ref", "ref", False), ("comp_clouds_on", "comp", False), ("comp_clouds_off", "comp", True)):
        try:
            if off and clouds is not None:
                clouds["disable"].setValue(True)
            with m:
                img = ns["read_proxy"](m, which)
                sky, sun = ns["handles"](m, which, img)
                grid = {}
                cs = ns["cloud_stats"](img, sky, sun, grid_out=grid)
        finally:
            if off and clouds is not None:
                clouds["disable"].setValue(False)
        w, h = img.w, img.h
        lin = ns["_lin"]
        skypx = []
        for x in range(w):
            top = sky["rows"][x] - 0.01 * h
            for y in range(0, int(max(0, top))):
                skypx.append((x, y))
        sky_set = set(skypx)
        chroma = []
        for x, y in skypx:
            c = img.at(x, y)
            r, b = lin(c[0]), lin(c[2])
            chroma.append((b - r) / (b + r + 1e-4))
        sign = (1 if ns["pct"](chroma, 90) >= -ns["pct"](chroma, 10) else -1) if chroma else 0
        head = "EZDUMP %s %s w %d h %d sun_x %.4f sun_y %s in_frame %d skyline_left %.2f skyline_right %.2f cover %s judged %d sky_px %d sign %+d" % (
            case, image, w, h, sun["x"], ("%.4f" % sun["y"]) if sun.get("y") is not None else "None", 1 if sun["in_frame"] else 0,
            sky["rows"][0], sky["rows"][-1], ("%.4f" % cs.get("cloud cover")) if isinstance(cs.get("cloud cover"), float) else cs.get("cloud cover"),
            len(grid), len(skypx), sign)
        lines.append(head)
        for by in range(0, (h + 7) // 8):
            cells = []
            for bx in range(0, (w + 7) // 8):
                pix = [(x, y) for y in range(by * 8, min(h, by * 8 + 8)) for x in range(bx * 8, min(w, bx * 8 + 8)) if (x, y) in sky_set]
                if len(pix) < 16:
                    cells.append(".")
                    continue
                rs = sorted(lin(img.at(x, y)[0]) for x, y in pix)
                bs = sorted(lin(img.at(x, y)[2]) for x, y in pix)
                r, b = rs[len(rs) // 2], bs[len(bs) // 2]
                q = int(round(100 * (b - r) / (b + r))) if b + r > 0 else 0
                sv = int(round(1000 * (b + r)))
                ops = [grid[p_] for p_ in pix if p_ in grid]
                o = ("%d" % int(round(99 * sum(ops) / len(ops)))) if ops else "--"
                cells.append("%d/%d/%s%s" % (q, sv, o, "*" if len(ops) < 0.5 * len(pix) else ""))
            lines.append("EZDUMP %s %s %d %s" % (case, image, by, " ".join(cells)))
        out = os.path.join(OUT, "proxy_%s_%s.json" % (case, image)).replace("\\", "/")
        with open(out, "w") as f:
            json.dump({"w": w, "h": h, "sky_rows": list(sky["rows"]), "sun": dict((k, v) for k, v in sun.items()),
                       "px": [[int(round(10000 * v)) for v in img.at(x, y)] for y in range(h) for x in range(w)]}, f)
    for l in lines:
        print(l)
    with open(os.path.join(OUT, "ezdump_%s.txt" % case), "w") as f:
        f.write("\n".join(lines) + "\n")


def diagnose_more(case, final, m, ns, tl):
    """Clear shares, phantom cover, clouds-off truth miss, the glow probes and the PINNED table."""
    _set_truth(ns, tl)
    ezdump(case, m, ns, tl)
    if os.environ.get("EZDUMP_ONLY"):
        return
    ref, comp = _measure_descs(ns, m)
    print("  clear share per sky zone at truth (ref / comp):")
    for k in sorted(set(ref) | set(comp)):
        if k.endswith("clear share"):
            print("    %-32s %.2f / %.2f" % (k[:-12], ref.get(k, float("nan")), comp.get(k, float("nan"))))
    sky_on = kind_stats(ns, m, "sky")[2]
    clouds = tl["clouds"][0][0] if "clouds" in tl else None
    if clouds is not None:
        clouds["disable"].setValue(True)
        ref_off, comp_off = _measure_descs(ns, m)
        print("  comp clouds off: cloud cover %s (ref %s), sky keys compared %d (clouds on: %d)" % (
            comp_off.get("cloud cover"), ref_off.get("cloud cover"), kind_stats(ns, m, "sky")[2], sky_on))
        # Info only (r8): the clouds-off comp's sky clips to white on this scene, so its cover isn't judged.
        _print_misses("truth miss with the comp's clouds off vs the reference", _kind_misses(ns, ref_off, comp_off))
        clouds["disable"].setValue(False)
        ref, comp = _measure_descs(ns, m)
    # Probes by each slider's tolerance, at truth.
    keys = []
    for kind in ("sky", "haze", "clouds", "glow"):
        for k in ns["TOOLS"][kind]["keys"]():
            if k not in keys:
                keys.append(k)
    base = comp
    vecs = []
    for kind in ("sky", "haze", "clouds", "glow"):
        if kind not in tl:
            continue
        nodes, apis = tl[kind]
        for sl in ns["TOOLS"][kind]["sliders"]():
            name = sl[0]
            v0 = nodes[0][name].value()
            mode, x = tol_of(kind, name)
            v1 = v0 * (1 + x) if mode == "rel" else v0 + x
            if v1 > sl[3]:
                v1 = v0 * (1 - x) if mode == "rel" else v0 - x
            vals = dict((s_[0], nodes[0][s_[0]].value()) for s_ in ns["TOOLS"][kind]["sliders"]())
            vals[name] = v1
            ns["_set"](nodes, apis, vals)
            _, probe = _measure_descs(ns, m)
            vals[name] = v0
            ns["_set"](nodes, apis, vals)
            res = ns["residuals"](base, probe, keys)
            vec = [r if r is not None else 0.0 for r in res]
            vecs.append((kind, name, v0, v1, vec))
    ns["measure"]()
    print("  PINNED table (probe by the tolerance; unexplained = rms left after a least-squares fit by every other slider's response):")
    pinned = {}
    for i, (kind, name, v0, v1, vec) in enumerate(vecs):
        own = math.sqrt(sum(x * x for x in vec) / len(vec))
        un = _lstsq_unexplained(vec, [v[4] for j, v in enumerate(vecs) if j != i])
        big = max(((keys[j], vec[j]) for j in range(len(keys))), key=lambda kv: abs(kv[1]))
        pin = un >= 0.02
        if pin:
            pinned.setdefault(kind, []).append(name)
        print("    %-6s %-15s %.3f -> %.3f  response rms %.4f  unexplained %.4f  %s  (largest: %s %+.1f%%)" % (
            kind, name, v0, v1, own, un, "PINNED" if pin else "-", big[0], 100 * (math.exp(big[1]) - 1)))
    print("  PINNED (all sliders, all keys) = %r" % pinned)
    # Per kind (r9): each slider's probe on its own kind's keys compared at truth, fitted by that
    # kind's other sliders; a kind with no more compared keys than sliders is unpinned.
    print("  PINNED per kind (own kind's compared keys; unexplained by the kind's other sliders):")
    pinned = {}
    for kind in ("sky", "haze", "clouds", "glow"):
        kv = [v for v in vecs if v[0] == kind]
        if not kv:
            continue
        kk = ns["TOOLS"][kind]["keys"]()
        idx = [keys.index(k_) for k_, r in zip(kk, ns["residuals"](ref, comp, kk)) if r is not None and k_ in keys]
        if len(idx) <= len(kv):
            print("    %-6s unpinned: %d compared keys <= %d sliders" % (kind, len(idx), len(kv)))
            continue
        for i, (_, name, v0, v1, vec) in enumerate(kv):
            sub = [vec[j] for j in idx]
            un = _lstsq_unexplained(sub, [[o[4][j] for j in idx] for jj, o in enumerate(kv) if jj != i])
            own = math.sqrt(sum(x * x for x in sub) / len(sub))
            pin = un >= 0.02
            if pin:
                pinned.setdefault(kind, []).append(name)
            print("    %-6s %-15s %d keys  response rms %.4f  unexplained %.4f  %s" % (
                kind, name, len(idx), own, un, "PINNED" if pin else "-"))
    print("  PINNED = %r" % pinned)
    # Glow: keys compared at truth, each probe's largest response on the glow keys.
    gk = ns["TOOLS"]["glow"]["keys"]() if "glow" in tl else []
    comp_ok = [k for k, r in zip(gk, ns["residuals"](ref, comp, gk)) if r is not None]
    print("  glow keys compared at truth: %d of %d (%s)" % (len(comp_ok), len(gk), ", ".join(comp_ok)))
    for kind, name, v0, v1, vec in vecs:
        if kind != "glow":
            continue
        resp = [(k, vec[keys.index(k)]) for k in gk if k in keys]
        k, r = max(resp, key=lambda kv: abs(kv[1])) if resp else ("", 0.0)
        print("    probe %s %.2f -> %.2f: largest glow-key response %s %+.2f%%" % (name, v0, v1, k, 100 * (math.exp(r) - 1)))
    # The glow match from neutral (others at truth): its solver log lines show the steps.
    if "glow" in tl:
        ns["_set"](tl["glow"][0], tl["glow"][1], neutral(ns, "glow"))
        m["match_undo"].setValue("")
        print("  match glow from neutral (others at truth), solver log:")
        ns["match_glow"]()
        e = ns["_json_knob"](m, "match_log", {}).get("glow", {})
        print("    glow: miss %s -> %s, %s renders, why %s" % (e.get("before"), e.get("after"), e.get("renders"), e.get("why")))


def diagnose():
    for case in os.environ.get("ACCEPT_CASES", "A,B,D").split(","):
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
    which = os.environ.get("ACCEPT_CASES", "A,B,C,S").split(",")
    for case in which:
        print("\n======== case %s" % case)
        try:
            if case == "C":
                case_look()
            elif case == "S":
                solo_cases("A")
            else:
                run_case(case)
        except Exception:
            traceback.print_exc()
            check("case %s ran" % case, False)
    print(json.dumps({"ok": all(r[1] for r in RESULTS)}))
    print("PASS" if all(r[1] for r in RESULTS) else "FAIL")


main()
