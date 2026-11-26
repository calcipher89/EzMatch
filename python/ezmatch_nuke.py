"""EzMatch's buttons, run inside Nuke. build_group.py stores this file and ezmatch_lib.py on the
node (hidden 'ezmatch_code' knob), so the node needs no Python on the plugin path.

The node's own graph makes two small display-referred proxies, ProxyRef (the reference fitted
to the comp's format) and ProxyComp, each PROXY_W wide. These functions read them with
node.sample(), turn the handles into skylines and suns, and write the readout.

Coordinates: handles (XY knobs) are in the comp format's pixels, Nuke style (y up). The library
works top-down on the proxy, so everything goes through to_proxy() / from_proxy().
"""
import json
import math
import time

import nuke

# ezmatch_lib's functions are in this namespace too: the node execs both files into one dict.

REF, COMP = "ref", "comp"


def _group():
    n = nuke.thisNode()
    return n


def read_proxy(n, which):
    """Every pixel of ProxyRef / ProxyComp as an Image (top row first)."""
    node = n.node("ProxyRef" if which == REF else "ProxyComp")
    fmt = node.format()
    w, h = fmt.width(), fmt.height()
    px = []
    smp = node.sample
    for row in range(h):
        y = h - row - 0.5
        for x in range(w):
            xx = x + 0.5
            px.append((smp("red", xx, y), smp("green", xx, y), smp("blue", xx, y)))
    return Image(w, h, px)


def _full_size(n):
    c = n.node("comp")
    return float(c.width()), float(c.height())


def to_proxy(n, img, X, Y):
    W, H = _full_size(n)
    return X / W * img.w, (1.0 - Y / H) * img.h


def from_proxy(n, img, x, row):
    W, H = _full_size(n)
    return x / float(img.w) * W, (1.0 - row / float(img.h)) * H


def handles(n, which, img):
    """(skyline, sun) for the library, from this side's handles."""
    p = which + "_"
    W, H = _full_size(n)
    lx, ly = n[p + "horizon_l"].getValue(0), n[p + "horizon_l"].getValue(1)
    rx, ry = n[p + "horizon_r"].getValue(0), n[p + "horizon_r"].getValue(1)
    # Extend the line through the two handles to the frame edges.
    k = (ry - ly) / (rx - lx) if abs(rx - lx) > 1e-6 else 0.0
    y_at_0, y_at_w = ly + k * (0 - lx), ly + k * (W - lx)
    _, row_l = to_proxy(n, img, 0, y_at_0)
    _, row_r = to_proxy(n, img, W, y_at_w)
    sky = skyline_from_line(img, row_l, row_r)
    sx, sy = n[p + "sun"].getValue(0), n[p + "sun"].getValue(1)
    in_frame = bool(n[p + "sun_in_frame"].value())
    sun = sun_at(sx / W, 1.0 - sy / H, in_frame)
    return sky, sun


def bands(n):
    far, mid, near = n["far_band"].value(), n["mid_band"].value(), n["near_from"].value()
    return {"far": (-far, 0.0), "mid": (-mid, -far), "near": (-1.0, -near)}


def comp_skyline_from_depth(n, img):
    """Skyline rows on the comp from its depth: the first land pixel from the top in each proxy
    column (depth above 0 and below 'sky depth'). None when the comp has no depth."""
    c = n.node("comp")
    chan = n["depth_channel"].value()
    if chan not in c.channels():
        return None
    W, H = _full_size(n)
    sky_depth = n["sky_depth"].value()
    rows = []
    steps = img.h
    for x in range(img.w):
        X = (x + 0.5) / img.w * W
        found = img.h - 1.0
        for i in range(steps):
            row = (i + 0.5) / steps * img.h
            d = c.sample(chan, X, (1.0 - row / img.h) * H)
            if 0.0 < d < sky_depth:
                found = row
                break
        rows.append(found)
    return rows


def detect_regions():
    """Puts the horizon and sun handles on both sides at a first guess, and says how sure it is."""
    n = _group()
    t0 = time.time()
    notes = []
    with n:
        for which in (REF, COMP):
            img = read_proxy(n, which)
            d = detect(img)
            left, right = d["line"]
            conf = d["skyline_conf"]
            how = "picture"
            if which == COMP:
                rows = comp_skyline_from_depth(n, img)
                if rows is not None:
                    left, right = fit_line(rows)
                    conf, how = 1.0, "depth"
            W, H = _full_size(n)
            p = which + "_"
            n[p + "horizon_l"].setValue(list(from_proxy(n, img, 0.1 * img.w, left + 0.1 * (right - left))))
            n[p + "horizon_r"].setValue(list(from_proxy(n, img, 0.9 * img.w, left + 0.9 * (right - left))))
            s = d["sun"]
            n[p + "sun_in_frame"].setValue(bool(s["in_frame"]))
            if s["in_frame"]:
                n[p + "sun"].setValue([s["x"] * W, (1.0 - s["y"]) * H])
            else:
                n[p + "sun"].setValue([s["x"] * W, H * 1.02])
            label = "Reference" if which == REF else "Comp"
            line = "%s: horizon from the %s (%s)" % (label, how, "sure" if conf >= 0.6 else "UNSURE, check it")
            if s["in_frame"]:
                line += "; sun found (%s)" % ("sure" if s["conf"] >= 0.8 else "UNSURE, check it")
            else:
                line += "; no sun in frame (side guessed: %s)" % ("left" if s["x"] < 0.5 else "right")
            notes.append(line)
    msg = "\n".join(notes) + "\n\nCheck the handles in the Regions views (drag them if needed), then press measure."
    n["status"].setValue("detected in %.1f s" % (time.time() - t0))
    nuke.message("EzMatch: detect regions\n\n" + msg)


def _html(rows, top):
    shown = [r for r in rows if r["verdict"] not in ("ok", "not compared", "info")][:top]
    if not shown:
        return "<b>Every measured zone is within tolerance.</b>"
    out = ["<table cellspacing=4>",
           "<tr><td><b>zone</b></td><td><b>yours</b></td><td><b>ref</b></td><td><b>looks</b></td>"
           "<td><b>try</b></td></tr>"]
    for r in shown:
        out.append("<tr><td>%s</td><td>%.3g</td><td>%.3g</td><td><b>%s</b></td><td>%s</td></tr>"
                   % (r["key"], r["yours"], r["ref"], r["verdict"], r["fix"]))
    out.append("</table>")
    return "".join(out)


def measure():
    """Measures the reference and the comp in matching zones and lists the biggest differences."""
    n = _group()
    t0 = time.time()
    with n:
        res = {}
        for which in (REF, COMP):
            img = read_proxy(n, which)
            sky, sun = handles(n, which, img)
            res[which] = analyse(img, bands(n), sky=sky, sun=sun)
        t_read = time.time() - t0
        rows = compare(res[REF]["desc"], res[COMP]["desc"])
    n["readout"].setValue(_html(rows, int(n["readout_rows"].value())))
    n["last_measure"].setValue(json.dumps({"ref": res[REF]["desc"], "comp": res[COMP]["desc"]}, default=str))
    misses = len([r for r in rows if r["verdict"] not in ("ok", "not compared", "info")])
    n["status"].setValue("%d zones off, measured in %.1f s" % (misses, time.time() - t0))
    print("EzMatch measure: read both proxies + analysed in %.2f s; %d misses" % (t_read, misses))
    print(format_rows(rows, 20))


def knob_changed():
    n, k = nuke.thisNode(), nuke.thisKnob()
    if k.name() not in ("edit_regions", "showPanel"):
        return
    ref = n["edit_regions"].value() == "Reference"
    for name in ("horizon_l", "horizon_r", "sun", "sun_in_frame"):
        n["ref_" + name].setVisible(ref)
        n["comp_" + name].setVisible(not ref)


# ---- Match: move another ezTool's Easy sliders until its zones match --------------------------
def _upstream(start, test):
    """The nearest node at or above start (through every input) that passes test."""
    seen, todo = set(), [start]
    while todo:
        node = todo.pop(0)
        if node is None or node.fullName() in seen:
            continue
        seen.add(node.fullName())
        if test(node):
            return node
        todo.extend(node.input(i) for i in range(node.inputs()))
    return None


def find_haze(n):
    """The EzDepthHaze to drive: the one named in 'haze node', else the nearest above comp."""
    name = n["haze_node"].value().strip()
    if name:
        h = nuke.toNode(name)
        if h is None or not h.knob("easy_haze"):
            raise ValueError("'haze node' is set to %r, which isn't an EzDepthHaze in this script." % name)
        return h
    h = _upstream(n.input(0), lambda x: x.knob("easy_haze") is not None and x.knob("tool_code") is not None)
    if h is None:
        raise ValueError("No EzDepthHaze found above the comp input. Plug the comp through one, "
                         "or type its name in 'haze node'.")
    return h


def _haze_api(h):
    import base64
    d = {}
    exec(base64.b64decode(h["tool_code"].value()).decode(), d)
    return d


def match_haze():
    """Moves the EzDepthHaze's haze, exposure, warmth and glow sliders together until the far
    and mid land zones match the reference: their contrast, brightness against the sky, warmth,
    and how much brighter and warmer they are toward the sun. Each try re-renders the comp
    (up to 30 tries, typically 15-25 s); Esc cancels."""
    n = _group()
    try:
        h = find_haze(n)
    except ValueError as e:
        nuke.message("EzMatch: match haze\n\n" + str(e))
        return
    api = _haze_api(h)
    names = [s_[0] for s_ in HAZE_SLIDERS]
    if not h["easy_base"].value():
        # Easy hasn't been used on this node: today's knobs become its starting point.
        api["rebase"](h)
    snapshot = dict((k, h[k].value()) for k in names)
    n["match_undo"].setValue(json.dumps({"node": h.fullName(), "sliders": snapshot}))
    t0 = time.time()
    task = nuke.ProgressTask("EzMatch: match haze") if nuke.GUI else None
    count = [0]

    class Cancelled(Exception):
        pass

    def set_sliders(values):
        was = getattr(nuke, "_ezhaze_busy", False)
        nuke._ezhaze_busy = True
        try:
            for k, v in values.items():
                h[k].setValue(v)
        finally:
            nuke._ezhaze_busy = was
        api["apply_easy"](h)

    with n:
        img = read_proxy(n, REF)
        sky, sun = handles(n, REF, img)
        ref = analyse(img, bands(n), sky=sky, sun=sun)["desc"]

        def set_and_measure(values):
            if task is not None:
                if task.isCancelled():
                    raise Cancelled()
                task.setMessage("try %d" % (count[0] + 1))
                task.setProgress(min(95, int(3.2 * count[0])))
            if values:
                set_sliders(values)
            count[0] += 1
            cimg = read_proxy(n, COMP)
            csky, csun = handles(n, COMP, cimg)
            return analyse(cimg, bands(n), sky=csky, sun=csun)["desc"]

        undo = nuke.Undo()
        undo.begin("EzMatch match haze")
        try:
            rows, _, sm = solve_joint(ref, HAZE_SLIDERS, HAZE_RESIDUALS, lambda k: h[k].value(),
                                      set_and_measure, log=lambda s_: print("EzMatch " + s_))
        except Cancelled:
            rows = None
            set_sliders(snapshot)
        finally:
            undo.end()
            if task is not None:
                del task
    if rows is None:
        n["status"].setValue("match haze cancelled: sliders put back")
        return
    words = {"easy_haze": "haze", "easy_exposure": "exposure", "easy_warmth": "warmth", "easy_glow": "glow"}
    lines = ["%-9s %6.2f -> %6.2f" % (words.get(k, k), a, b) for k, a, b in rows]
    before, after = sm["rms before"], sm["rms after"]
    if after > 0.9 * before:
        # Not worth it: put the look back as it was.
        set_sliders(snapshot)
        verdict = ("These sliders can't bring the haze zones closer (typical miss %.0f%%). The difference "
                   "is probably the terrain, the sky or another node: see the readout." % (100 * before))
    else:
        worst = sorted(zip(sm["keys"], sm["after"]), key=lambda kv: -abs(kv[1]))[:3]
        verdict = ("Typical miss in the haze zones: %.0f%% -> %.0f%%." % (100 * before, 100 * after))
        if after > 0.05:
            verdict += ("\nStill off: " + ", ".join("%s %+.0f%%" % (k, 100 * (math.exp(v) - 1)) for k, v in worst) +
                        ".\nThe rest is probably outside these sliders (terrain, sky, other nodes).")
    msg = ("%s: %d renders in %.0f s\n\n" % (h.name(), count[0], time.time() - t0) + "\n".join(lines) +
           "\n\n" + verdict + "\n\n'undo match' puts the sliders back.")
    measure()
    n["status"].setValue("match haze on %s: miss %.0f%% -> %.0f%%" % (h.name(), 100 * before, 100 * min(after, before)))
    nuke.message("EzMatch: match haze\n\n" + msg)


def undo_match():
    """Puts the sliders the last match moved back where they were."""
    n = _group()
    try:
        snap = json.loads(n["match_undo"].value() or "{}")
    except ValueError:
        snap = {}
    h = nuke.toNode(snap.get("node", "")) if snap else None
    if h is None:
        nuke.message("EzMatch: nothing to undo.")
        return
    was = getattr(nuke, "_ezhaze_busy", False)
    nuke._ezhaze_busy = True
    try:
        for k, v in snap["sliders"].items():
            h[k].setValue(v)
    finally:
        nuke._ezhaze_busy = was
    _haze_api(h)["apply_easy"](h)
    n["match_undo"].setValue("")
    measure()
    n["status"].setValue("sliders on %s put back" % h.name())
