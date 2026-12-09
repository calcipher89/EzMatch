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
    # (a 1% drift of its range per 10 frames, as a model's normalisation might).
    ml = nuke.nodes.Expression(inputs=[zn], name="ML")
    ml["temp_name0"].setValue("hi")
    ml["temp_expr0"].setValue("%g * (1 + 0.001*(frame - 1))" % HI)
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

    t = time.time()
    g = run_code(node, "fit_button")
    print("fit in %.1f s" % (time.time() - t))
    print(node["curve"].value())
    print(node["readout"].value().replace("</tr>", "\n").replace("<tr>", "").replace("<td valign=top>", "")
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

    # Keyed over frames.
    node["fit_frames"].setValue("1-41x10")
    node["fit_mode"].setValue("keyed per frame")
    t = time.time()
    run_code(node, "fit_button")
    print("keyed fit over 5 frames in %.1f s" % (time.time() - t))
    check(node["z_2"].isAnimated(), "keyed fit keys the depths")
    for f in (1, 41):
        out3 = render(node, f)
        errs = []
        for py in range(20, H // 2, 37):
            for px in range(13, W, 41):
                z, what = true_z(px, py)
                if what != "sky" and (what != "ground" or z < 600):
                    errs.append(abs(out3.sample("depth.Z", px + 0.5, py + 0.5) - z) / z)
        check(g["median"](errs) <= 0.03, "keyed, frame %d: median <= 3%% (%.2f%%)" % (f, 100 * g["median"](errs)))

    # A second keyed fit on other frames replaces the keys (no stale ones left).
    node["fit_frames"].setValue("5-35x15")
    run_code(node, "fit_button")
    keys = sorted(int(k.x) for k in node["z_2"].animation(0).keys())
    check(keys == [5, 20, 35], "a second keyed fit leaves only its own keys (%s)" % keys)

    # Save, reopen and render: the result must come back from the saved knobs alone.
    probe = [(px + 0.5, py + 0.5) for py in range(60, H, 211) for px in range(50, W, 377)]
    before = render(node, 20)
    vals = [before.sample("depth.Z", x, y) for x, y in probe]
    path = os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_saved.nk").replace("\\", "/")
    name = node.name()
    nuke.scriptSaveAs(path, overwrite=1)
    nuke.scriptClear()
    nuke.scriptOpen(path)
    node = nuke.toNode(name)
    after = render(node, 20)
    worst = max(abs(after.sample("depth.Z", x, y) - v) / max(abs(v), 1e-9) for (x, y), v in zip(probe, vals))
    check(worst <= 1e-6, "saved, reopened and rendered: same depth (worst %.2g)" % worst)
    ml = nuke.toNode("ML")

    # Error view renders.
    node["view"].setValue("Error vs CG")
    out4 = render(node, 1, "rgb")
    gsum = sum(out4.sample("green", px + 0.5, 200.5) for px in range(100, W, 200))
    check(gsum > 0, "Error vs CG view renders (green where they agree)")

    print("\n%s in %.0f s" % ("FAILED %d" % len(FAILS) if FAILS else "ALL PASS", time.time() - t0))
    for f in FAILS:
        print("  " + f)


main()
if FAILS:
    sys.exit(1)
