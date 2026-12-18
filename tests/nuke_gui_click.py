"""EzDepthMatch's buttons, pressed with real mouse clicks in a NukeX window, against the same buttons in terminal Nuke.
Terminal tests can't see this: in a window, sample() right after nuke.frame() may still read the old frame, so a button
that walks the range can read one frame over and over. Checks stabilise (also with read every N frames), analyze range, fit to CG
and fit from points (same keys and points as in terminal), one undo and redo, and the error when the ml input is missing, can't be rendered,
or Nuke's proxy mode is on.

Run it with plain Python, not inside Nuke. It opens a NukeX window for about a minute and closes it:

    NUKE_EXE=/path/to/Nuke15.1 python3 tests/nuke_gui_click.py [group or gizmo]

Nothing outside a temporary folder is written. Set EZDM_GUI_SHOTS to a folder for pictures of each panel tab."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODE = os.environ.get("EZDM_CLICK_MODE")  # set by the launcher below: "terminal" or "window"
OUT = os.environ.get("EZDM_CLICK_OUT", "")
NODE = os.environ.get("EZDM_CLICK_NODE", "")
SAMPLES = (1, 2, 3, 10, 27, 40)
STAB, ANALYZE, FIT, POINTS = "stabilise", "analyze range (whole shot)", "fit to CG (this frame)", "fit from points"


# ---------------------------------------------------------------- inside Nuke
def scene():
    """Made-up depth: a floor whose level wobbles on its own in front of a wall, the whole frame drifting."""
    import nuke
    nuke.root()["first_frame"].setValue(1)
    nuke.root()["last_frame"].setValue(40)
    nuke.addFormat("512 384 1 ezdm_click")
    nuke.root()["format"].setValue("ezdm_click")
    nuke.frame(1)
    y = "((y+0.5)/1.5)"
    shape = ("({y}<24 ? 3.0 : ({y}<40 ? 3.0+({y}-24)*0.05 : ({y}<70 ? 3.8 : ({y}<110 ? 3.8+({y}-70)*0.01 : 4.2))))").format(y=y)
    floor = "(%s<70 ? 1+0.018*sin(frame*2.9+1)+0.012*cos(frame*5.3) : 1)" % y

    def flat(expr):
        e = nuke.nodes.Expression(inputs=[nuke.nodes.Constant(format="ezdm_click", channels="rgba")])
        e["expr0"].setValue(expr)
        return e

    def depth(src):
        c = nuke.nodes.Copy(inputs=[nuke.nodes.AddChannels(inputs=[src], channels="depth"), src])
        c["from0"].setValue("rgba.red")
        c["to0"].setValue("depth.Z")
        return c

    missing = nuke.nodes.Read(file=OUT + "/no_such_file.####.exr", first=1, last=40)
    return {"metric": depth(flat("%s*%s*(1+0.15*sin(frame*1.7))" % (shape, floor))),
            "unit": depth(flat("%s/7*(1+0.1*sin(frame*0.9))" % shape)),
            "cg": flat("x < 380 ? 10*%s : 0" % shape),
            "none": nuke.nodes.Constant(format="ezdm_click", channels="rgba"), "missing": depth(missing)}


def same(a, b):
    """Equal, allowing the 7 digits or so Nuke keeps when it redoes a knob."""
    if isinstance(a, list):
        return len(a) == len(b) and all(abs(x - y) <= 1e-6 * max(abs(x), abs(y), 1.0) for x, y in zip(a, b))
    return abs(a - b) <= 1e-6 * max(abs(a), 1.0) if isinstance(a, float) else a == b


def differs(n, was, skip=()):
    """"" when the node is back to `was`, else what isn't."""
    if n is None:
        return "the node is gone"
    now = state(n)
    return "; ".join("%s is %s, was %s" % (k, str(now[k])[:60], str(was[k])[:60]) for k in was if k not in skip and not same(now[k], was[k]))


def make(name):
    import nuke
    if NODE.endswith(".gizmo"):
        nuke.pluginAddPath(os.path.dirname(NODE))
        n = nuke.createNode(os.path.basename(NODE)[:-len(".gizmo")], inpanel=False)
    else:
        before = set(nuke.allNodes())
        nuke.nodePaste(NODE)
        n = [x for x in nuke.allNodes() if x not in before and x.knob("ezdm_code")][0]
    n["name"].setValue(name)
    return n


def state(n):
    """What a button wrote: keys, points, bands, switches. The details text has the run's time in it, so only its size."""
    import nuke
    keyed = ["ml_gain", "ml_offset", "ml_tilt_x", "ml_tilt_y", "error_pct", "drift_pct"] + ["band%d_gain" % k for k in range(1, 5)]
    plain = ["ml_scale", "stab_on", "stab_far", "band_on", "edge_span", "match_hold", "hold_frame", "curve", "edge_radius", "edge_detail",
             "edge_crisp"] + ["band_e%d" % k for k in range(5)]
    plain += ["band%d_%s" % (k, s) for k in range(1, 5) for s in ("lo", "hi")]
    points = [k for k in sorted(n.knobs()) if k[:3] in ("ml_", "z_1", "z_2", "z_3", "z_4", "z_5", "z_6", "z_7", "z_8") and k[-1].isdigit()]
    out = {k: [round(n[k].valueAt(f), 9) for f in SAMPLES] for k in keyed + points}
    out.update({k: n[k].value() for k in plain})
    out["handles"] = [i for i in range(1, 13) if not n["pt_%d" % i].getFlag(nuke.INVISIBLE)]
    out["pt_shown"] = n["pt_shown"].value()
    out["readout"] = n["readout"].value()
    out["has_details"] = len(n["details_saved"].value()) > 100
    return out


def hook(n, src, case):
    """Inputs, channels and settings for a case."""
    cg = case in ("analyze", "fit", "points", "fit_stab", "stab_cg")
    ml = {"fail_empty": None, "fail_render": "missing", "stab_cg": "metric"}.get(case, "unit" if cg else "metric")
    n.setInput(0, src[ml] if ml else None)
    n.setInput(1, src["cg" if cg else "none"])
    if cg:
        n["cg_chan"].setValue("rgba.red")
        n["cg_kind"].setValue("Z (distance)")
    if case == "stab4":
        n["step"].setValue(4)
    if n.knob("stab_cg") is not None:
        n["stab_cg"].setValue(case == "stab_cg")  # stabilise, then one curve to the CG


def press(n, button):
    """A button's code without the button. Not knob.execute(): in terminal Nuke that runs at the first frame."""
    import nuke
    g = {"nuke": nuke, "__name__": "ezdepthmatch"}
    exec(n["ezdm_code"].value(), g)
    g["_node"] = lambda: n
    g[button]()


CASES = (("stab", "stabilise_button", STAB), ("analyze", "analyze_button", ANALYZE), ("fit", "fit_button", FIT),
         ("stab4", "stabilise_button", STAB), ("fit_stab", "stabilise_button", STAB),
         ("stab_cg", "stabilise_button", STAB),
         ("points", "points_button", POINTS))
FRAME = {"fit": 10, "points": 27}  # the rest start at 1; points is pressed after a fit at 10


def in_terminal():
    import nuke
    src, res = scene(), {}
    for case, knob, _ in CASES:
        n = make("T_" + case)
        hook(n, src, case)
        if case in ("points", "fit_stab"):
            nuke.frame(10)
            press(n, "fit_button")
        nuke.frame(FRAME.get(case, 1))
        press(n, knob)
        res[case] = state(n)
    with open(OUT + "/terminal.json", "w") as f:
        json.dump(res, f)


def in_window():
    """Runs as steps from a timer, each returning to Nuke's own event loop, so a click arrives as an artist's would."""
    import traceback
    import nuke
    from PySide2 import QtCore, QtGui, QtWidgets
    app, res, boxes = QtWidgets.QApplication, {"boxes": {}}, []

    def close_boxes():
        w = app.activeModalWidget()
        if isinstance(w, QtWidgets.QMessageBox):
            boxes.append(" ".join(x.text() for x in w.findChildren(QtWidgets.QLabel)))
            w.close()

    def click(text):
        for b in app.allWidgets():
            if isinstance(b, QtWidgets.QAbstractButton) and b.isVisible() and b.text() == text:
                c = QtCore.QPointF(b.rect().center())
                g = QtCore.QPointF(b.mapToGlobal(b.rect().center()))
                left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
                for kind, held in ((QtCore.QEvent.MouseButtonPress, left), (QtCore.QEvent.MouseButtonRelease, none)):
                    app.postEvent(b, QtGui.QMouseEvent(kind, c, g, left, held, QtCore.Qt.NoModifier))
                return True
        raise RuntimeError("no visible button '%s'" % text)

    def tabs():
        for w in app.allWidgets():
            if isinstance(w, QtWidgets.QTabWidget) and w.isVisible() and "Refine" in [w.tabText(i) for i in range(w.count())]:
                return w

    def panel(n):
        for x in nuke.allNodes():
            x.hideControlPanel()
        n.showControlPanel(True)

    def steps():
        src = scene()
        view = nuke.createNode("Viewer", inpanel=False)
        view.setInput(0, src["metric"])
        yield 2000
        for case, _, text in CASES + (("fail_empty", "", STAB), ("fail_render", "", STAB), ("fail_proxy", "", STAB)):
            name = "W_" + case
            n = make(name)
            hook(n, src, case)
            if case == "points":  # a fit first, also clicked, so there are points
                nuke.frame(10)
                yield 800
                panel(n)
                yield 1500
                seen = len(boxes)
                click(FIT)
                for _i in range(60):
                    yield 500
                    if len(boxes) > seen:
                        break
            if case == "fit_stab":  # a fit first, outside undo: its handles go away with stabilise and must come back
                nuke.frame(10)
                yield 800
                nuke.Undo.disable()
                try:
                    press(n, "fit_button")
                finally:
                    nuke.Undo.enable()
            nuke.frame(FRAME.get(case, 1))
            if case == "fail_proxy":
                nuke.root()["proxy"].setValue(True)
            yield 800
            if case != "points":  # already open
                panel(n)
                yield 1500
            tabs().setCurrentIndex(3 if case == "points" else 0)
            yield 600
            before, nodes, seen = state(n), len(nuke.allNodes(recurseGroups=True)), len(boxes)
            click(text)
            for _i in range(120):  # the click runs to its message box, which close_boxes answers
                yield 500
                if len(boxes) > seen:
                    break
            yield 800
            res[case] = after = state(nuke.toNode(name))
            res["boxes"][case] = boxes[seen:]
            res[case + "_frame"], res[case + "_stray"] = nuke.frame(), len(nuke.allNodes(recurseGroups=True)) - nodes
            res[case + "_undo_on"] = not nuke.Undo.disabled()
            if case.startswith("fail"):
                res[case + "_same"] = differs(nuke.toNode(name), before, ("readout", "has_details"))
                continue
            if case == "points":  # Nuke merges buttons pressed one after another into one undo step, with any node
                continue
            nuke.undo()
            yield 800
            n = nuke.toNode(name)
            res[case + "_undo"] = differs(n, before)
            nuke.redo()
            yield 800
            n = nuke.toNode(name)
            res[case + "_redo"] = differs(n, after)
        res["proxy_left_on"] = nuke.root()["proxy"].value()
        nuke.root()["proxy"].setValue(False)
        shots = os.environ.get("EZDM_GUI_SHOTS")
        if shots:
            def grab(nm):
                tabs().grab().save(os.path.join(shots, nm + ".png"))
            for name in ("W_stab", "W_stab_cg", "W_analyze", "W_fail_render", "W_fail_proxy"):
                panel(nuke.toNode(name))
                yield 1500
                tabs().window().resize(618, 1000)
                yield 900
                for i, t in enumerate(("1_first", "2_refine", "3_advanced", "4_points")):
                    tabs().setCurrentIndex(i)
                    yield 700
                    grab(name + "_" + t)
            n = nuke.toNode("W_stab_cg")
            panel(n)
            yield 1500
            tabs().window().resize(618, 1000)
            yield 900
            tabs().setCurrentIndex(0)
            n["details"].setValue(True)
            yield 900
            tabs().setCurrentIndex(0)
            yield 400
            grab("W_stab_cg_5_details_open")
            n["details"].setValue(False)
            n = nuke.toNode("W_stab")
            panel(n)
            yield 1500
            tabs().window().resize(618, 1000)
            yield 900
            for i, folds, t in ((0, ("details",), "5_details_open"), (1, ("band_nums", "edge_nums"), "6_refine_open"), (2, ("advanced",), "7_advanced_open")):
                tabs().setCurrentIndex(i)
                yield 400
                for k in folds:
                    n[k].setValue(True)
                yield 800
                tabs().setCurrentIndex(i)
                yield 400
                grab("W_stab_" + t)
                for k in folds:
                    n[k].setValue(False)
            tabs().setCurrentIndex(1)
            n["view"].setValue("Floor bands")
            yield 900
            tabs().setCurrentIndex(1)
            yield 400
            grab("W_stab_8_bands_shown")
            n["band_on"].setValue(False)
            yield 900
            grab("W_stab_9_bands_off")

    run = steps()

    def done(code):
        with open(OUT + "/window.json", "w") as f:
            json.dump(res, f)
        nuke.root().setModified(False)
        os._exit(code)

    def step():
        try:
            ms = next(run)
        except StopIteration:
            return done(0)
        except Exception:
            res["error"] = traceback.format_exc()
            return done(3)
        QtCore.QTimer.singleShot(ms, step)

    in_window.timer = QtCore.QTimer()
    in_window.timer.timeout.connect(close_boxes)
    in_window.timer.start(400)
    QtCore.QTimer.singleShot(5000, step)


# ---------------------------------------------------------------- the launcher, plain Python
def main():
    exe = os.environ.get("NUKE_EXE", "Nuke15.1.exe" if os.name == "nt" else "Nuke15.1")
    node = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "groups", "EzDepthMatch_group.nk"))
    out = tempfile.mkdtemp(prefix="ezdm_click_")
    fails = []

    def check(ok, text):
        print("%s  %s" % ("PASS" if ok else "FAIL", text))
        if not ok:
            fails.append(text)

    try:
        env = dict(os.environ, EZDM_CLICK_OUT=out.replace("\\", "/"), EZDM_CLICK_NODE=node.replace("\\", "/"))
        me = os.path.abspath(__file__).replace("\\", "/")
        with open(os.path.join(out, "menu.py"), "w") as f:
            f.write("exec(compile(open(%r).read(), %r, 'exec'), {'__name__': '__main__', '__file__': %r})\n" % (me, me, me))
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        subprocess.call([exe, "--nukex", "-i", "-t", me], env=dict(env, EZDM_CLICK_MODE="terminal"), timeout=600, **quiet)
        subprocess.call([exe, "--nukex"], env=dict(env, EZDM_CLICK_MODE="window", NUKE_PATH=out), timeout=600, **quiet)
        for nm in ("terminal.json", "window.json"):
            if not os.path.exists(os.path.join(out, nm)):
                raise SystemExit("FAILED: Nuke wrote no %s" % nm)
        want, got = (json.load(open(os.path.join(out, nm))) for nm in ("terminal.json", "window.json"))
    finally:
        shutil.rmtree(out, ignore_errors=True)
    check("error" not in got, "the window ran every step %s" % got.get("error", ""))
    for case, _, text in CASES:
        a, b = want[case], got.get(case, {})
        off = [k for k in a if a[k] != b.get(k)]
        check(not off, "%s, click '%s': same as in terminal%s" % (case, text, "" if not off else ", but not " + "; ".join(
            "%s (terminal %s, window %s)" % (k, a[k], b.get(k)) for k in off[:4])))
        check(b.get("has_details"), "  its readout details are kept")
        if case == "points":
            continue
        u, r = got.get(case + "_undo", "not run"), got.get(case + "_redo", "not run")
        check(u == "", "  one undo puts back what was there%s" % (u and ": " + u[:400]))
        check(r == "", "  redo puts the result back%s" % (r and ": " + r[:400]))
    moving = want["stab"]["ml_gain"]
    check(max(moving) / min(moving) > 1.1, "the made-up shot really drifts (gain %.3f to %.3f)" % (min(moving), max(moving)))
    drift = want["analyze"]["ml_gain"]
    check(max(drift) / min(drift) > 1.05, "analyze range keys the drift (gain %.3f to %.3f)" % (min(drift), max(drift)))
    check("proxy mode" in " ".join(got.get("boxes", {}).get("fail_proxy", [])) and got.get("proxy_left_on") is True,
          "proxy mode on: the message says to turn it off, and it is left on")
    for case in ("fail_empty", "fail_render", "fail_proxy"):
        r = got.get(case, {})
        said = " | ".join(got.get("boxes", {}).get(case, []))
        changed = got.get(case + "_same", "not run")
        check("not done" in r.get("readout", "") and bool(said), "%s: says so (%s)" % (case, said[:200]))
        check(changed == "", "  and changes nothing%s" % (changed and ": " + changed[:400]))
    for case in [c[0] for c in CASES] + ["fail_empty", "fail_render", "fail_proxy"]:
        check(got.get(case + "_frame") == FRAME.get(case, 1) and got.get(case + "_stray") == 0 and got.get(case + "_undo_on"),
              "%s: same frame after, no stray nodes, undo still on" % case)
    print("ALL PASS" if not fails else "FAILED %d" % len(fails))
    return 1 if fails else 0


if MODE == "terminal":
    in_terminal()
elif MODE == "window":
    in_window()
elif __name__ == "__main__":
    sys.exit(main())
