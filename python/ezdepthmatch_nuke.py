"""EzDepthMatch's buttons, run inside Nuke. build_depthmatch.py stores this file and
ezdepthmatch_lib.py on the node (hidden 'ezdm_code' knob), so the node needs no Python on the
plugin path.

The node's graph makes small proxies of its inputs (ProxyML, ProxyCG, ProxyMatte; impulse
filtered, so no pixel mixes two depths). 'fit to CG' reads them with node.sample(), fits the
curve, and writes it into the point knobs (ml_N, z_N). The Remap expression reads only those
knobs, so the node renders without Python. Knobs change only on a button press.
"""
import re

import nuke

# ezdepthmatch_lib's functions are in this namespace too: the node execs both files into one dict.

MAX_FRAMES = 60


def _node():
    return nuke.thisNode()


def _channels(src):
    try:
        return list(src.channels())
    except Exception:
        return []


def _check_channel(n, idx, knob, what):
    src = n.input(idx)
    if src is None:
        raise RuntimeError("Plug the %s into the '%s' input." % (what, ("ml", "cg")[idx]))
    c = n[knob].value().strip()
    chans = _channels(src)
    if c not in chans:
        hint = [x for x in chans if "depth" in x.lower() or x.startswith("rgba.")][:12]
        raise RuntimeError("The %s input has no channel '%s' (the '%s' knob). It has: %s"
                           % (what, c, n[knob].label() or knob, ", ".join(hint) or "no channels"))
    return c


def _render_once(node, frame):
    """Terminal Nuke only: refresh a proxy before sample() (see EzMatch's read_proxy)."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "ezdepthmatch_refresh.exr").replace("\\", "/")
    w = None
    try:
        w = nuke.nodes.Write(file=path, file_type="exr", channels="all")
        w.setInput(0, node)
        nuke.execute(w, frame, frame)
    except Exception:
        pass
    finally:
        if w is not None:
            nuke.delete(w)


def read_grids(n, frame):
    """(ml, cg, hold, w, h) for one frame: flat lists, top row first, on the proxy grid."""
    ml_c = _check_channel(n, 0, "ml_channel", "ML depth")
    cg_c = _check_channel(n, 1, "cg_channel", "CG depth")
    pm, pc = n.node("ProxyML"), n.node("ProxyCG")
    has_matte = n.input(2) is not None
    pt = n.node("ProxyMatte") if has_matte else None
    fmt = pm.format()
    w, h = fmt.width(), fmt.height()
    fa, fb = n.input(0).format(), n.input(1).format()
    if (fa.width(), fa.height()) != (fb.width(), fb.height()):
        raise RuntimeError("The CG's format (%dx%d) isn't the plate's (%dx%d), so their pixels don't line up. "
                           "Reformat or crop the CG to the plate's format first (overscan in the bounding box "
                           "is fine)." % (fb.width(), fb.height(), fa.width(), fa.height()))
    if not getattr(nuke, "GUI", True):
        for p in (pm, pc, pt):
            if p is not None:
                _render_once(p, frame)
    ml, cg, hold = [], [], []
    sm, sc = pm.sample, pc.sample
    st = pt.sample if pt is not None else None
    for row in range(h):
        y = h - row - 0.5
        for x in range(w):
            xx = x + 0.5
            ml.append(sm(ml_c, xx, y))
            cg.append(sc(cg_c, xx, y))
            if st is not None:
                hold.append(st("rgba.alpha", xx, y) > 0.5)
    return ml, cg, (hold if has_matte else None), w, h


def parse_frames(text, current):
    """Frames to fit on: blank = the current frame; '1001-1100x10', '1001 1050 1100',
    '1001-1100' (spread to at most MAX_FRAMES)."""
    text = (text or "").strip()
    if not text:
        return [int(current)]
    out = []
    for part in re.split(r"[\s,]+", text):
        m = re.match(r"^(-?\d+)(?:-(-?\d+)(?:x(\d+))?)?$", part)
        if not m:
            raise RuntimeError("Can't read the frames '%s'. Use e.g. 1001-1100x10 or 1001 1050 1100." % text)
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        step = int(m.group(3)) if m.group(3) else 1
        if b < a:
            a, b = b, a
        out += list(range(a, b + 1, max(step, 1)))
    out = sorted(set(out))
    if len(out) > MAX_FRAMES:
        k = len(out) / float(MAX_FRAMES)
        out = sorted(set(out[int(i * k)] for i in range(MAX_FRAMES)) | {out[-1]})
    return out


def _kinds(n, ml, cg, w, h):
    flip, inv = detect_kinds(ml, cg, w, h)
    near = int(n["ml_near"].getValue())
    if near == 1:
        flip = False
    elif near == 2:
        flip = True
    kind = int(n["cg_kind"].getValue())
    if kind == 1:
        inv = True
    elif kind == 2:
        inv = False
    return flip, inv


def _clear_keys(n):
    for i in range(MAX_KNOTS):
        n["ml_%d" % (i + 1)].clearAnimated()
        n["z_%d" % (i + 1)].clearAnimated()


def _linear_keys(n):
    """Linear between keys, so the curve keeps rising between fitted frames."""
    for i in range(MAX_KNOTS):
        k = n["z_%d" % (i + 1)]
        if k.isAnimated():
            for a in k.animations():
                a.changeInterpolation(a.keys(), nuke.LINEAR)


def _set_knots(n, knots, frame=None):
    vals = knob_values(knots)
    for i, (x, z) in enumerate(vals):
        kx, kz = n["ml_%d" % (i + 1)], n["z_%d" % (i + 1)]
        if frame is None:
            kx.clearAnimated()
            kz.clearAnimated()
            kx.setValue(x)
            kz.setValue(z)
        else:
            if not kz.isAnimated():
                kz.setAnimated()
            kx.clearAnimated()
            kx.setValue(x)
            kz.setValueAt(z, frame)


def knots_now(n, frame=None):
    out = []
    for i in range(MAX_KNOTS):
        kx, kz = n["ml_%d" % (i + 1)], n["z_%d" % (i + 1)]
        x = kx.value() if frame is None else kx.getValueAt(frame)
        if x > 2.0:
            break
        out.append((x, kz.value() if frame is None else kz.getValueAt(frame)))
    return out


def _html(rows):
    out = ["<table cellspacing=3>"]
    for label, text in rows:
        out.append("<tr><td valign=top><b>%s</b></td><td>%s</td></tr>" % (label, text))
    out.append("</table>")
    return "".join(out)


def fit_button():
    n = _node()
    title = "EzDepthMatch: fit to CG"
    try:
        msg = _fit(n)
    except Exception as e:
        n["readout"].setValue(_html([("fit", "not done: %s" % e)]))
        if nuke.GUI:
            nuke.message(title + "\n\n" + str(e))
        else:
            raise
        return
    if nuke.GUI:
        nuke.message(title + "\n\n" + msg)


def _fit(n):
    import time
    t0 = time.time()
    here = int(nuke.frame())
    frames = parse_frames(n["fit_frames"].value(), here)
    per = []
    flip = inv = None
    labels = None
    task = nuke.ProgressTask("EzDepthMatch") if nuke.GUI and len(frames) > 1 else None
    try:
        for k, f in enumerate(frames):
            if task is not None:
                if task.isCancelled():
                    raise RuntimeError("cancelled")
                task.setMessage("reading frame %d" % f)
                task.setProgress(int(100 * k / len(frames)))
            if f != int(nuke.frame()):
                nuke.frame(f)
            ml, cg, hold, w, h = read_grids(n, f)
            if flip is None:
                flip, inv = _kinds(n, ml, cg, w, h)
            if hold is not None:
                cg = [0.0 if hd else v for v, hd in zip(cg, hold)]
            pairs = make_pairs(ml, cg, w, h, flip, inv, n["sky_ml"].value(),
                               int(n["edge_margin"].value()))
            per.append((f, pairs))
            if f == here or labels is None:
                labels = (regions(cg, w, h, inv), pairs, f)
    finally:
        if task is not None:
            del task
        if int(nuke.frame()) != here:
            nuke.frame(here)
    pooled = [p for _, ps in per for p in ps]
    if len(pooled) < 100:
        raise RuntimeError("Only %d pixels have both a CG depth and a usable ML value. Check the channels, "
                           "that the CG covers part of the frame, and 'cg depth is'." % len(pooled))
    knots, kept = fit(pooled, int(n["points"].value()))
    if len(knots) < 2:
        raise RuntimeError("The CG covers too little of the frame to fit a curve.")
    undo = nuke.Undo()
    undo.begin("EzDepthMatch fit")
    try:
        n["ml_flip"].setValue(bool(flip))
        n["cg_inverse"].setValue(bool(inv))
        keyed = int(n["fit_mode"].getValue()) == 1 and len(per) > 1
        _clear_keys(n)
        if keyed:
            for f, ps in per:
                _set_knots(n, refit_scale(knots, ps) if len(ps) >= 100 else knots, f)
            _linear_keys(n)
        else:
            _set_knots(n, knots)
        n["curve"].setValue(curve_text(knots))
    finally:
        undo.end()
    lab, pairs_here, f_here = labels
    start = 0
    for f, ps in per:
        if f == f_here:
            break
        start += len(ps)
    kept_here = kept[start:start + len(pairs_here)]
    shown = knots_now(n, f_here) if keyed else knots
    rows = report(shown, pairs_here, kept_here, w, h, lab, n["units_to_metres"].value() or 0.1)
    rows.insert(0, ("read", "ML %s (%s is near), CG %s as %s; %d frame%s, %.1f s." % (
        n["ml_channel"].value(), "1" if flip else "0", n["cg_channel"].value(), "1/Z" if inv else "Z",
        len(frames), "" if len(frames) == 1 else "s", time.time() - t0)))
    if keyed:
        rows.insert(1, ("keys", "one curve shape, its depths keyed on each fitted frame; the readout is for "
                                "frame %d." % f_here))
    n["readout"].setValue(_html(rows))
    return "\n".join("%s: %s" % r for r in rows)


def apply_curve():
    """Points from the 'curve' text (hand edits) into the point knobs."""
    n = _node()
    knots = parse_curve(n["curve"].value())
    if len(knots) < 2:
        nuke.message("EzDepthMatch: the curve needs at least two lines of 'ml depth'.")
        return
    undo = nuke.Undo()
    undo.begin("EzDepthMatch apply curve")
    try:
        _set_knots(n, knots)
        n["curve"].setValue(curve_text(knots))
    finally:
        undo.end()
    n["readout"].setValue(_html([("curve", "%d points set by hand." % len(knots))]))
