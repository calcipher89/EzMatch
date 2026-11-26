"""EzMatch's buttons, run inside Nuke. build_group.py stores this file and ezmatch_lib.py on the
node (hidden 'ezmatch_code' knob), so the node needs no Python on the plugin path.

The node's own graph makes two small display-referred proxies, ProxyRef (the reference fitted
to the comp's format) and ProxyComp, each PROXY_W wide. These functions read them with
node.sample(), turn the handles into skylines and suns, and write the readout.

Coordinates: handles (XY knobs) are in the comp format's pixels, Nuke style (y up). The library
works top-down on the proxy, so everything goes through to_proxy() / from_proxy().
"""
import json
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
