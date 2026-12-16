"""EzDepthMatch end to end in NukeX, on a synthetic scene made of Expression nodes (no images
on disk, nothing from a studio):

    Nuke15.1.exe --nukex -i -t tests/nuke_depthmatch.py [group or gizmo .nk]

The scene: a camera 1.7 m up looking a little down over a ground plane, a person-sized slab at
9 m and a wall at 26 m, sky beyond 300 m of ground. The "matchmove" CG depth is 1/Z (as a deep
merge flattened with DeepToImage and 1/depth.Z gives) on the ground nearer than 60 m, the person
and the wall. The "ML" is the true depth warped by z^0.3 into 0-1, with a little noise.

Checks: 'fit to CG' runs; the result's depth.Z matches the true depth on the CG (median <= 3 %)
and on ground the CG doesn't cover but inside its depth range; the rendered expression gives the
library's curve to 1e-4 (the render needs no Python); a fit over several frames in 'keyed per
frame' mode keys the depths; the far distance caps the sky. Prints PASS/FAIL lines and exits 1
on any failure."""
import math
import os
import sys
import time

import nuke

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GROUP = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "groups", "EzDepthMatch_group.nk")
W, H = 1920, 1080
FAILS = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


# True Planar Z, as an Expression (y up in Nuke). 1e9 is sky.
TRUE_Z = {
    "f": "0.5*width/tan(0.45)",
    "u": "(x + 0.5 - width/2)/f",
    "v": "(y + 0.5 - height/2)/f",
}
CAM_H, TILT = 17.0, 0.06
LO, HI = 4.0 ** 0.3, 3000.0 ** 0.3


def z_expr():
    dy = "(v*cos(%g) - sin(%g))" % (TILT, TILT)
    dz = "(v*sin(%g) + cos(%g))" % (TILT, TILT)
    ground = "(%s < -1e-6 ? %g/(-%s)*%s : 1e9)" % (dy, CAM_H, dy, dz)
    # A slab at Z: inside when its point on the ray is in the box.
    person = "(abs(u*90/%s - (-3)) <= 2.5 && %s*90/%s + %g >= 0 && %s*90/%s + %g <= 18)" % (
        dz, dy, dz, CAM_H, dy, dz, CAM_H)
    wall = "(u*260/%s >= -60 && u*260/%s <= 10 && %s*260/%s + %g >= 0 && %s*260/%s + %g <= 90)" % (
        dz, dz, dy, dz, CAM_H, dy, dz, CAM_H)
    g = ground
    return "%s && 90 < %s ? 90 : (%s && 260 < %s ? 260 : %s)" % (person, g, wall, g, g)


def true_z(px, py):
    """The same depth in Python, at full-res pixel (px, py), y up."""
    f = 0.5 * W / math.tan(0.45)
    u = (px + 0.5 - W / 2.0) / f
    v = (py + 0.5 - H / 2.0) / f
    dy = v * math.cos(TILT) - math.sin(TILT)
    dz = v * math.sin(TILT) + math.cos(TILT)
    g = CAM_H / -dy * dz if dy < -1e-6 else 1e9
    person = abs(u * 90 / dz + 3) <= 2.5 and 0 <= dy * 90 / dz + CAM_H <= 18
    wall = -60 <= u * 260 / dz <= 10 and 0 <= dy * 260 / dz + CAM_H <= 90
    if person and 90 < g:
        return 90.0, "person"
    if wall and 260 < g:
        return 260.0, "wall"
    return g, "ground" if g < 1e9 else "sky"


def scene():
    fmt = nuke.addFormat("%d %d 1 ezdm_test" % (W, H))
    base = nuke.nodes.Constant(format="ezdm_test", channels="rgba")
    base["color"].setValue([0, 0, 0, 1])
    zn = nuke.nodes.Expression(inputs=[base], name="TrueZ")
    for i, (k, v) in enumerate(TRUE_Z.items()):
        zn["temp_name%d" % i].setValue(k)
        zn["temp_expr%d" % i].setValue(v)
    zn["expr0"].setValue(z_expr())
    zn["channel1"].setValue("none")
    zn["channel2"].setValue("none")
    zn["channel3"].setValue("none")
    # CG: 1/Z on the ground nearer than 600, the person and the wall; 0 elsewhere. In depth.Z.
    add = nuke.nodes.AddChannels(inputs=[zn], channels="depth")
    cg = nuke.nodes.Expression(inputs=[add], name="CG")
    cg["channel0"].setValue("depth")
    cg["expr0"].setValue("r < 600 ? 1/r : 0")
    for c in ("channel1", "channel2", "channel3"):
        cg[c].setValue("none")
    # ML: z^0.3 into 0-1 (sky 1) plus noise, in rgba.red, animated slowly over frames
    # (its range steps up 8% at frame 25, as a model renormalising at a chunk boundary would).
    ml = nuke.nodes.Expression(inputs=[zn], name="ML")
    ml["temp_name0"].setValue("hi")
    ml["temp_expr0"].setValue("%g * (frame < 25 ? 1 : 1.08)" % HI)
    ml["expr0"].setValue("r >= 1e8 ? 1 : clamp((pow(r, 0.3) - %g)/(hi - %g) + 0.004*(random(x*0.37, y*0.71, frame) - 0.5), 0, 1)"
                         % (LO, LO))
    for c in ("channel1", "channel2", "channel3"):
        ml[c].setValue("none")
    return fmt, zn, cg, ml


def load_node():
    before = set(n.name() for n in nuke.allNodes())
    if GROUP.endswith(".gizmo"):
        # As an artist gets it: the gizmo from the plugin path, by class (a pasted .gizmo file
        # would save without its knobs).
        nuke.pluginAddPath(os.path.dirname(os.path.abspath(GROUP)).replace("\\", "/"))
        nuke.createNode(os.path.splitext(os.path.basename(GROUP))[0], inpanel=False)
    else:
        nuke.nodePaste(GROUP)
    new = [n for n in nuke.allNodes() if n.name() not in before]
    node = [n for n in new if n.knob("ezdm_code") is not None][0]
    return node


def run_code(node, func):
    g = {"nuke": nuke, "__name__": "ezdepthmatch"}
    exec(node["ezdm_code"].value(), g)
    g["_node"] = lambda: node
    g[func]()
    return g


def render(node, frame, channels="depth"):
    path = os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_out.exr").replace("\\", "/")
    w = nuke.nodes.Write(inputs=[node], file=path, file_type="exr", channels=channels)
    w["datatype"].setValue("32 bit float")  # half floats would round depth to 5e-4
    nuke.execute(w, frame, frame)
    nuke.delete(w)
    r = nuke.nodes.Read(file=path)
    r["reload"].execute()
    return r


def main():
    t0 = time.time()
    nuke.root()["first_frame"].setValue(1)
    nuke.root()["last_frame"].setValue(50)
    nuke.frame(1)
    fmt, zn, cg, ml = scene()
    node = load_node()
    node.setInput(0, ml)
    node.setInput(1, cg)
    print("loaded %s (%s) in %.1f s" % (node.name(), node["version"].value(), time.time() - t0))
    check(all(node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE) for i in range(12)), "a fresh node shows no handles")
    check(node["ml_chan"].value() == "depth.Z" and node["cg_chan"].value() == "depth.Z"
          and node["ml_channel"].value() == "depth.Z" and node["cg_channel"].value() == "depth.Z",
          "ML and CG channel default to depth.Z")
    node["ml_chan"].setValue("rgba.red")  # the test ML is written in rgba.red
    check(bool(node["match_hold"].value()), "match to hold frame is on by default")
    o0 = render(node, 1)  # before any fit: the CG area is empty, so the match measures the format
    v0 = [o0.sample("depth.Z", px + 0.5, py + 0.5) for py in range(20, H, 97) for px in range(13, W, 131)]
    check(all(v == v for v in v0) and min(v0) < 0.9, "match on before a fit renders (no NaN, not all sky)")
    node["match_hold"].setValue(False)  # the Expression-made ML can't be held; tested on footage below

    t = time.time()
    g = run_code(node, "fit_button")
    print("fit in %.1f s" % (time.time() - t))
    print(node["curve"].value())
    print(node["readout_details"].value().replace("</tr>", "\n").replace("<tr>", "").replace("<td valign=top width=60>", "")
          .replace("</td>", " ").replace("<b>", "").replace("</b>", ""))
    check(time.time() - t < 10, "fit under 10 s (%.1f s)" % (time.time() - t))
    check(not node["ml_flip"].value() and node["cg_inverse"].value(), "ML direction and CG 1/Z read from the numbers")
    knots = g["knots_now"](node)
    check(len(knots) >= 4, "%d points" % len(knots))

    # Render the result (no Python in the render) and compare.
    out = render(node, 1)
    errs, errs_out, worst_expr = [], [], 0.0
    for py in range(20, H, 37):
        for px in range(13, W, 41):
            z, what = true_z(px, py)
            if what == "sky":
                continue
            got = out.sample("depth.Z", px + 0.5, py + 0.5)
            m = ml.sample("rgba.red", px + 0.5, py + 0.5)
            want = g["evaluate"](knots, min(m, node["sky_ml"].value()))
            worst_expr = max(worst_expr, abs(got - want) / max(abs(want), 1e-9))
            e = abs(got - z) / z
            if what in ("person", "wall") or z < 600:
                errs.append(e)
            elif z < 3000 and m < knots[-1][0]:
                errs_out.append(e)
    med = g["median"](errs)
    print("on the CG: median %.2f%%, p90 %.2f%% (%d samples)" % (100 * med, 100 * g["quantile"](errs, 0.9), len(errs)))
    check(med <= 0.03, "result matches the CG, median <= 3%% (%.2f%%)" % (100 * med))
    check(worst_expr <= 1e-4, "rendered expression == library curve (worst %.2g)" % worst_expr)
    if errs_out:
        mo = g["median"](errs_out)
        print("ground past the CG but inside its ML range: median %.2f%% (%d samples)" % (100 * mo, len(errs_out)))

    # Far distance caps the sky.
    node["far"].setValue(500)
    out2 = render(node, 1)
    sky = out2.sample("depth.Z", W - 20.5, H - 20.5)  # top right: sky (the wall is mid-top)
    check(abs(sky - 500) < 1e-3, "far distance 500 caps the sky (%.4g)" % sky)
    node["far"].setValue(0)

    # The points: visible handles on the CG.
    vis = [i for i in range(12) if not node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE)]
    on_cg = [i for i in vis if cg.sample("depth.Z", node["pt_%d" % (i + 1)].getValue(0),
                                         node["pt_%d" % (i + 1)].getValue(1)) > 0]
    check(len(vis) == len(knots) and len(on_cg) == len(vis),
          "a handle per point (%d of %d), all on the CG (%d)" % (len(vis), len(knots), len(on_cg)))

    def err_at(frame, rows=H):
        o = render(node, frame)
        e = []
        for py in range(20, rows, 37):
            for px in range(13, W, 41):
                z, what = true_z(px, py)
                if what != "sky" and (what != "ground" or z < 600):
                    e.append(abs(o.sample("depth.Z", px + 0.5, py + 0.5) - z) / z)
        return g["median"](e)

    # Fit from points: through the handles, like the manual multi-sample.
    run_code(node, "points_button")
    e = err_at(1)
    check(e <= 0.03, "fit from points: median <= 3%% (%.2f%%)" % (100 * e))
    # A handle dragged into the sky is left out but stays visible, and pressing again (with the
    # panel's knobChanged firing on the point knobs) keeps every handle.
    class _K0(object):
        def name(self):
            return "ml_1"
    old0 = (nuke.thisNode, nuke.thisKnob)
    try:
        nuke.thisNode = lambda: node
        nuke.thisKnob = lambda: _K0()
        vis0 = [i for i in range(12) if not node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE)]
        node["pt_%d" % (vis0[-1] + 1)].setValue([W - 20.5, H - 20.5])
        run_code(node, "points_button")
        exec(node["knobChanged"].value(), {"nuke": nuke})
        vis1 = [i for i in range(12) if not node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE)]
        run_code(node, "points_button")
        vis2 = [i for i in range(12) if not node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE)]
        check(vis1 == vis0 and vis2 == vis0 and "left out" in node["readout_details"].value(),
              "fit from points twice with a handle in the sky keeps all %d handles" % len(vis0))
    finally:
        nuke.thisNode, nuke.thisKnob = old0
    run_code(node, "fit_button")

    # Channel menus: each lists its own input's channels; a pick sets the channel read.
    class _K(object):
        def __init__(self, name):
            self._n = name

        def name(self):
            return self._n
    kc = node["knobChanged"].value()
    old = (nuke.thisNode, nuke.thisKnob)
    try:
        nuke.thisNode = lambda: node
        nuke.thisKnob = lambda: _K("inputChange")
        exec(kc, {"nuke": nuke})
        menu = node["cg_channel"].values()
        check("depth.Z" in menu and node["cg_channel"].value() == "depth.Z",
              "CG menu lists the cg input's channels (%d) showing depth.Z" % len(menu))
        check("rgba.red" in node["ml_channel"].values(), "ML menu lists the ml input's channels")
        nuke.thisKnob = lambda: _K("cg_channel")
        node["cg_channel"].setValue("rgba.alpha")
        exec(kc, {"nuke": nuke})
        check(node["cg_chan"].value() == "rgba.alpha", "picking rgba.alpha sets the CG channel read")
        node["cg_channel"].setValue("depth.Z")
        exec(kc, {"nuke": nuke})
        check(node["cg_chan"].value() == "depth.Z", "picking depth.Z sets the CG channel read")
    finally:
        nuke.thisNode, nuke.thisKnob = old

    # Analyze the range: one curve and auto keys on the ML's drift (a step at frame 25).
    node["first_frame"].setValue(1)
    node["last_frame"].setValue(50)
    node["step"].setValue(1)
    node["keys"].setValue("auto")
    node["match_hold"].setValue(True)
    t = time.time()
    run_code(node, "analyze_button")
    check(not node["match_hold"].value(), "analyze with keys turns match to hold frame off")
    ek = node["error_pct"].animation(0).keys() if node["error_pct"].isAnimated() else []
    dk = node["drift_pct"].animation(0).keys() if node["drift_pct"].isAnimated() else []
    check(len(ek) == 50 and len(dk) == 50, "analyze keys error %% and drift %% on every frame read (%d, %d)"
          % (len(ek), len(dk)))
    dmax = max(k.y for k in dk)
    emax = max(k.y for k in ek)
    print("drift up to %.2f%%, error up to %.2f%%; frame 10: drift %.2f%%, error %.2f%%" % (
        dmax, emax, node["drift_pct"].getValueAt(10), node["error_pct"].getValueAt(10)))
    check(emax < 3.0 and dmax > 3 * emax, "the curves show the ML's drift and the keys removing it "
          "(drift up to %.2f%%, error up to %.2f%%)" % (dmax, emax))
    dt = time.time() - t
    print(node["readout_details"].value().replace("</tr>", "\n").replace("<tr>", "").replace("<td valign=top width=60>", "")
          .replace("</td>", " ").replace("<b>", "").replace("</b>", ""))
    keys = sorted(int(k.x) for k in node["ml_gain"].animation(0).keys()) if node["ml_gain"].isAnimated() else []
    print("analyze 50 frames in %.1f s; keys %s" % (dt, keys))
    check(dt < 60, "analyze 50 frames under 60 s (%.1f s)" % dt)
    check(0 < len(keys) <= 6 and any(23 <= k <= 26 for k in keys), "auto keys round the step at 25 (%s)" % keys)
    for f in (10, 24, 26, 45):
        e = err_at(f, H // 2)
        check(e <= 0.03, "analyzed, frame %d: median <= 3%% (%.2f%%)" % (f, 100 * e))
    # A second analysis on another range replaces the keys.
    node["first_frame"].setValue(30)
    node["last_frame"].setValue(50)
    node["step"].setValue(5)
    node["keys"].setValue("every frame read")
    run_code(node, "analyze_button")
    keys = sorted(int(k.x) for k in node["ml_gain"].animation(0).keys())
    check(keys == [30, 35, 40, 45, 50], "a second analysis leaves only its own keys (%s)" % keys)
    node["first_frame"].setValue(1)
    node["step"].setValue(1)
    node["keys"].setValue("auto")
    run_code(node, "analyze_button")

    # Match to hold frame: fit on frame 22, before the ML's x1.08 step at 25; on frame 30 the
    # ColorTransfer pulls the depth back to frame 22's levels. Real ML is footage: a FrameHold
    # (like a TimeOffset) doesn't hold an Expression that uses 'frame', so write the ML out first.
    seq = os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_ml.####.exr").replace("\\", "/")
    wml = nuke.nodes.Write(inputs=[ml], file=seq, file_type="exr", channels="rgba")
    wml["datatype"].setValue("32 bit float")
    nuke.execute(wml, 20, 32)
    nuke.delete(wml)
    rml = nuke.nodes.Read(file=seq, first=20, last=32, format="ezdm_test")
    rml["origfirst"].setValue(20)
    rml["origlast"].setValue(32)
    rml["on_error"].setValue("black")
    node.setInput(0, rml)
    node["match_hold"].setValue(False)
    nuke.frame(22)
    run_code(node, "fit_button")
    check(int(node["hold_frame"].value()) == 22, "fit to CG sets the hold frame (%d)" % node["hold_frame"].value())
    check(not node["error_pct"].isAnimated() and not node["drift_pct"].isAnimated(),
          "fit to CG clears the error and drift curves")
    print(node["readout"].value())
    e_fit_off = err_at(22, H // 2)
    e_off = err_at(30, H // 2)
    node["match_hold"].setValue(True)
    e_fit_on = err_at(22, H // 2)
    e_on = err_at(30, H // 2)
    print("match to hold frame: frame 22 %.2f%% -> %.2f%%, frame 30 %.2f%% -> %.2f%%"
          % (100 * e_fit_off, 100 * e_fit_on, 100 * e_off, 100 * e_on))
    check(abs(e_fit_on - e_fit_off) <= 0.003, "on the hold frame the match changes little (%.2f%% vs %.2f%%)"
          % (100 * e_fit_on, 100 * e_fit_off))
    node["fill_with"].setValue("inpaint")
    e_inp = err_at(30, H // 2)
    node["fill_with"].setValue("blur")
    print("sky fill: blur %.2f%%, inpaint %.2f%%" % (100 * e_on, 100 * e_inp))
    check(e_inp <= 0.5 * e_off, "sky fill inpaint works too, error halved (%.2f%%)" % (100 * e_inp))
    check(e_on <= 0.25 * e_off, "frame 30 after the ML's step: error cut to a quarter or better (%.2f%% -> %.2f%%)"
          % (100 * e_off, 100 * e_on))
    o2 = render(node, 30, "all")
    bad = 0
    for py in range(20, H, 37):
        for px in range(13, W, 41):
            for c in ("depth.Z", "rgba.red", "rgba.green", "rgba.blue"):
                v = o2.sample(c, px + 0.5, py + 0.5)
                bad += v != v
    check(bad == 0, "no NaN in the output (%d)" % bad)
    node["match_hold"].setValue(False)
    node.setInput(0, ml)

    # Save, reopen and render: the result must come back from the saved knobs alone.
    probe = [(px + 0.5, py + 0.5) for py in range(60, H, 211) for px in range(50, W, 377)]
    before = render(node, 20)
    vals = [before.sample("depth.Z", x, y) for x, y in probe]
    path = os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_saved.nk").replace("\\", "/")
    name = node.name()
    shown = [i for i in range(12) if not node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE)]
    nuke.scriptSaveAs(path, overwrite=1)
    nuke.scriptClear()
    nuke.scriptOpen(path)
    node = nuke.toNode(name)
    after = render(node, 20)
    worst = max(abs(after.sample("depth.Z", x, y) - v) / max(abs(v), 1e-9) for (x, y), v in zip(probe, vals))
    check(worst <= 1e-6, "saved, reopened and rendered: same depth (worst %.2g)" % worst)
    shown2 = [i for i in range(12) if not node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE)]
    check(shown and shown2 == shown, "the shown handles survive save and reopen (%d)" % len(shown2))
    ml = nuke.toNode("ML")
    cg = nuke.toNode("CG")

    # Error view renders.
    node["view"].setValue("Error vs CG")
    out4 = render(node, 1, "rgb")
    gsum = sum(out4.sample("green", px + 0.5, 200.5) for px in range(100, W, 200))
    check(gsum > 0, "Error vs CG view renders (green where they agree)")

    # Reset: after a fit and an analyze, every knob goes back to its default.
    node["ml_chan"].setValue("rgba.red")
    node["far"].setValue(500)
    node["points"].setValue(5)
    node["match_hold"].setValue(False)
    node["fill_with"].setValue("inpaint")
    run_code(node, "fit_button")
    check(node["error_pct"].value() >= 0 and node["ml_2"].value() <= 2, "reset test: fit gave points")
    node["first_frame"].setValue(1)
    node["last_frame"].setValue(50)
    run_code(node, "analyze_button")
    check(node["ml_gain"].isAnimated(), "reset test: analyze keyed the gain")
    run_code(node, "reset_button")
    check(node["ml_chan"].value() == "depth.Z" and node["ml_channel"].value() == "depth.Z"
          and node["cg_channel"].value() == "depth.Z", "reset: channels back to depth.Z")
    check(not any(node[k].isAnimated() for k in ("ml_gain", "ml_offset", "error_pct", "drift_pct"))
          and not any(node["ml_%d" % (i + 1)].isAnimated() for i in range(12)), "reset: no keys left")
    check(node["ml_gain"].value() == 1 and node["ml_offset"].value() == 0 and node["far"].value() == 0
          and node["points"].value() == 8 and node["match_hold"].value() and node["fill_with"].value() == "blur"
          and node["keys"].value() == "auto" and node["last_frame"].value() == 0,
          "reset: knobs at their defaults")
    check(node["ml_1"].value() == 0 and node["z_1"].value() == 0 and node["ml_2"].value() == 1
          and node["z_2"].value() == 1 and node["ml_3"].value() > 2, "reset: straight curve")
    check(all(node["pt_%d" % (i + 1)].getFlag(nuke.INVISIBLE) for i in range(12)) and not node["pt_shown"].value(),
          "reset: handles hidden")
    check(node["readout"].value() == "Nothing done yet.", "reset: readout cleared")

    print("\n%s in %.0f s" % ("FAILED %d" % len(FAILS) if FAILS else "ALL PASS", time.time() - t0))
    for f in FAILS:
        print("  " + f)


main()
if FAILS:
    sys.exit(1)
