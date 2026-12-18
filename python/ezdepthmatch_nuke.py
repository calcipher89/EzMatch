"""EzDepthMatch's buttons, run inside Nuke. build_depthmatch.py stores this file and
ezdepthmatch_lib.py on the node (hidden 'ezdm_code' knob), so the node needs no Python on the
plugin path.

The node's graph makes small proxies of its inputs (ProxyML, ProxyCG, ProxyMatte; impulse
filtered, so no pixel mixes two depths). 'fit to CG' and 'analyze range' read them with
node.sample(), fit the curve and write it into the point knobs (ml_N, z_N), the ML's drift into
'ml gain' / 'ml offset' (keyed over a range), and show the points as viewer handles (pt_N).
The Remap expression reads only knobs, so the node renders without Python. Knobs change only
on a button press.
"""
import time

import nuke

# ezdepthmatch_lib's functions are in this namespace too: the node execs both files into one dict.

MAX_FRAMES = 400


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
    c = n[knob[:3] + "chan"].value().strip()  # what the menu picked, in full
    chans = _channels(src)
    if c not in chans:
        hint = [x for x in chans if "depth" in x.lower() or x.startswith("rgba.")][:12]
        raise RuntimeError("The %s input has no channel '%s' (pick one in the '%s' menu). It has: %s"
                           % (what, c, n[knob].label() or knob, ", ".join(hint) or "no channels"))
    return c


def _render_once(node, frame):
    """Render a proxy once at frame so sample() reads that frame (see EzMatch's read_proxy). sample() right after
    nuke.frame(f) returns the old frame in the NukeX window as well as in a terminal. Undo is paused so the temporary
    Write doesn't become an undo step of its own (one undo would remove the whole node). A failed render raises."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "ezdepthmatch_refresh_%d.exr" % os.getpid()).replace("\\", "/")
    w = None
    was_off = nuke.Undo.disabled()
    if not was_off:
        nuke.Undo.disable()
    try:
        w = nuke.nodes.Write(file=path, file_type="exr", channels="all")
        w.setInput(0, node)
        nuke.execute(w, frame, frame)
    except Exception as e:
        raise RuntimeError("Could not read frame %d of the proxy (%s)." % (frame, e))
    finally:
        if w is not None:
            nuke.delete(w)
        if not was_off:
            nuke.Undo.enable()
        try:
            os.remove(path)
        except OSError:
            pass


def _check_formats(n):
    fa, fb = n.input(0).format(), n.input(1).format()
    if (fa.width(), fa.height()) != (fb.width(), fb.height()):
        raise RuntimeError("The CG's format (%dx%d) isn't the plate's (%dx%d), so their pixels don't line up. "
                           "Reformat or crop the CG to the plate's format first (overscan in the bounding box "
                           "is fine)." % (fb.width(), fb.height(), fa.width(), fa.height()))


def read_grids(n, frame, stride=1):
    """(ml, cg, hold, w, h) for one frame: flat lists, top row first, on the proxy grid (every
    stride-th proxy pixel)."""
    ml_c = _check_channel(n, 0, "ml_channel", "ML depth")
    cg_c = _check_channel(n, 1, "cg_channel", "CG depth")
    _check_formats(n)
    pm, pc = n.node("ProxyML"), n.node("ProxyCG")
    has_matte = n.input(2) is not None
    pt = n.node("ProxyMatte") if has_matte else None
    fmt = pm.format()
    W, H = fmt.width(), fmt.height()
    for p in (pm, pc, pt):
        if p is not None:
            _render_once(p, frame)
    ml, cg, hold = [], [], []
    S = n["ml_scale"].value() or 1.0
    sm, sc = pm.sample, pc.sample
    st = pt.sample if pt is not None else None
    rows = range(0, H, stride)
    cols = range(0, W, stride)
    for row in rows:
        y = H - row - 0.5
        for x in cols:
            xx = x + 0.5
            ml.append(sm(ml_c, xx, y) / S)
            cg.append(sc(cg_c, xx, y))
            if st is not None:
                hold.append(st("rgba.alpha", xx, y) > 0.5)
    return ml, cg, (hold if has_matte else None), len(cols), len(rows)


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


def _clear_bands(n):
    """Bands off, edges and windows zeroed (so the band view never draws stale stripes), gains unkeyed, strengths 1."""
    n["band_on"].setValue(False)
    for i in range(5):
        n["band_e%d" % i].setValue(0.0)
    for bi in range(1, 5):
        n["band%d_gain" % bi].clearAnimated()
        n["band%d_gain" % bi].setValue(1.0)
        n["band%d_lo" % bi].setValue(0.0)
        n["band%d_hi" % bi].setValue(0.0)
        n["band%d_amt" % bi].setValue(1.0)


def _clear_keys(n):
    n["stab_far"].setValue(0)
    n["stab_on"].setValue(False)
    _clear_bands(n)
    for i in range(MAX_KNOTS):
        n["ml_%d" % (i + 1)].clearAnimated()
        n["z_%d" % (i + 1)].clearAnimated()
    for k in ("ml_gain", "ml_offset", "ml_tilt_x", "ml_tilt_y", "error_pct", "drift_pct"):
        n[k].clearAnimated()
        if k.endswith("_pct") or k.startswith("ml_tilt"):
            n[k].setValue(0)


def _set_knots(n, knots):
    for i, (x, z) in enumerate(knob_values(knots)):
        n["ml_%d" % (i + 1)].setValue(x)
        n["z_%d" % (i + 1)].setValue(z)


def _key_linear(knob, pairs):
    """Keys written in one go, linear: setValueAt then changeInterpolation loses the interpolation on redo (the gain
    between keys moved by up to 1.5%). pairs: [(frame, value)]."""
    knob.clearAnimated()
    if pairs:
        knob.fromScript("{curve L %s}" % " ".join("x%d %.17g" % (f, v) for f, v in pairs))


def _set_gains(n, ab, keys):
    """Gain and offset (and, for stabilise, the tilt): static when keys is empty (the median), else keyed
    linearly at keys. ab: {frame: (gain, offset) or (gain, offset, tilt_x, tilt_y)}."""
    names = ("ml_gain", "ml_offset", "ml_tilt_x", "ml_tilt_y")
    ks = [n[k] for k in names]
    for k in ks:
        k.clearAnimated()
    tilt = any(len(v) > 2 for v in ab.values())
    use = ks if tilt else ks[:2]
    if not keys:
        for i, k in enumerate(use):
            k.setValue(median([v[i] for v in ab.values()]) if ab else (1.0 if i == 0 else 0.0))
        return
    for i, k in enumerate(use):
        _key_linear(k, [(f, ab[f][i]) for f in keys])


def knots_now(n, frame=None):
    out = []
    for i in range(MAX_KNOTS):
        kx, kz = n["ml_%d" % (i + 1)], n["z_%d" % (i + 1)]
        x = kx.value() if frame is None else kx.getValueAt(frame)
        if x > 2.0:
            break
        out.append((x, kz.value() if frame is None else kz.getValueAt(frame)))
    return out


def handle_on(n, i):
    """Point handle i (from 1) is in use when it is listed in the hidden 'pt_shown' knob, a value
    that a gizmo instance saves (its knob flags are not saved; onCreate re-applies them)."""
    return str(i) in n["pt_shown"].value().split()


def show_handle(n, i, on):
    k = n["pt_%d" % i]
    if on:
        k.clearFlag(nuke.INVISIBLE)
    else:
        k.setFlag(nuke.INVISIBLE)
    k.setVisible(on)
    s = [t for t in n["pt_shown"].value().split() if t != str(i)]
    if on:
        s.append(str(i))
    n["pt_shown"].setValue(" ".join(sorted(s, key=int)))


def _set_points(n, pts, w, h):
    """Put a viewer handle (pt_N) on each curve point's pixel; hide the rest."""
    src = n.input(0)
    W, H = float(src.width()), float(src.height())
    for i in range(MAX_KNOTS):
        k = n["pt_%d" % (i + 1)]
        if i < len(pts):
            x, row = pts[i]
            k.setValue([(x + 0.5) / w * W, (1.0 - (row + 0.5) / h) * H])
            show_handle(n, i + 1, True)
        else:
            show_handle(n, i + 1, False)


def _set_box(n, pairs, w, h):
    """The CG's area (where the fit read pairs), in the plate's pixels: what match to hold frame
    measures, so the sky stays out of its stats."""
    if not pairs:
        return
    src = n.input(0)
    W, H = float(src.width()), float(src.height())
    xs = [p[2] for p in pairs]
    rs = [p[3] for p in pairs]
    n["match_box"].setValue([min(xs) / float(w) * W, (1.0 - (max(rs) + 1) / float(h)) * H,
                             (max(xs) + 1) / float(w) * W, (1.0 - min(rs) / float(h)) * H])


def _set_fill(n, ml, flip):
    """Mean ML (not sky) on the hold frame: match to hold frame puts the sky at it."""
    sky = n["sky_ml"].value()
    v = [(1.0 - x) if flip else x for x in ml if x == x and abs(x) < 1e9]
    v = [x for x in v if x < sky]
    if v:
        n["match_fill"].setValue(sum(v) / len(v))


def _html(rows):
    """Detail rows as a narrow two-column table, so long lines wrap inside the panel."""
    out = ["<table width=400 cellspacing=2>"]
    for label, text in rows:
        out.append("<tr><td valign=top width=60><b>%s</b></td><td>%s</td></tr>" % (label, _wrap(text, 58)))
    out.append("</table>")
    return "".join(out)


def _set_readout(n, line, details):
    """The result line and its details, also in hidden string knobs (a gizmo doesn't save a text knob's value)."""
    n["readout"].setValue(line)
    n["readout_details"].setValue(details)
    # details first: setting readout_saved refreshes the panel from both
    n["details_saved"].setValue(details)
    n["readout_saved"].setValue(line)


def _show(n, summary, rows):
    """One short line always in view; the rest under 'readout details'."""
    _set_readout(n, "<b>%s</b>" % summary, _html(rows))
    return summary


def _err(rows):
    """'typical error 1.2% (0.03 m at 2.6 m)' from the report's error row."""
    t = dict(rows).get("error", "")
    return ("typical error " + t.split(", 9 in 10")[0][len("typical "):]) if t.startswith("typical") else t


def _wrap(text, width=72):
    """A long message broken with <br> so the panel doesn't cut it off."""
    out, line = [], ""
    for w in [word[i:i + width] for word in text.split() for i in range(0, len(word), width)]:
        if line and len(line) + 1 + len(w) > width:
            out.append(line)
            line = w
        else:
            line = (line + " " + w) if line else w
    out.append(line)
    return "<br>".join(out)


def _run(title, func):
    n = _node()
    try:
        # Not switched off for the artist: changing it during a button press makes one undo remove the whole node.
        if nuke.root()["proxy"].value():
            raise RuntimeError("Nuke's proxy mode is on, and this has to read the full-size image. Turn proxy mode off "
                               "(the proxy button above the Viewer), then press again.")
        msg = func(n)
    except Exception as e:
        _show(n, "not done: " + _wrap(str(e)), [])
        try:
            refresh_panel(n)
        except Exception:
            pass
        if nuke.GUI:
            nuke.message(title + "\n\n" + str(e))
        else:
            raise
        return
    try:
        refresh_panel(n)
    except Exception:
        pass
    if nuke.GUI and msg:
        nuke.message(title + "\n\n" + msg)


def fit_button():
    _run("EzDepthMatch: fit to CG", _fit)


def analyze_button():
    _run("EzDepthMatch: analyze range", _analyze)


def points_button():
    _run("EzDepthMatch: fit from points", _fit_points)


def _units(n):
    return n["units_to_metres"].value() or 0.1


def _fit(n):
    """The current frame: one curve, no keys."""
    t0 = time.time()
    f = int(nuke.frame())
    ml, cg, hold, w, h = read_grids(n, f)
    flip, inv = _kinds(n, ml, cg, w, h)
    if hold is not None:
        cg = [0.0 if hd else v for v, hd in zip(cg, hold)]
    pairs = make_pairs(ml, cg, w, h, flip, inv, n["sky_ml"].value(), int(n["edge_margin"].value()))
    if len(pairs) < 100:
        raise RuntimeError("Only %d pixels have both a CG depth and a usable ML value. Check the channels, "
                           "that the CG covers part of the frame, and 'CG depth is'. If your ML goes above 1, set ML range "
                           "on the Advanced tab." % len(pairs))
    knots, kept = fit(pairs, int(n["points"].value()))
    if len(knots) < 2:
        raise RuntimeError("The CG covers too little of the frame to fit a curve.")
    undo = nuke.Undo()
    undo.begin("EzDepthMatch fit")
    try:
        n["ml_flip"].setValue(bool(flip))
        n["cg_inverse"].setValue(bool(inv))
        _clear_keys(n)
        _set_knots(n, knots)
        _set_gains(n, {}, [])
        n["curve"].setValue(curve_text(knots))
        _set_points(n, pick_points(knots, pairs, kept), w, h)
        n["hold_frame"].setValue(f)
        _set_box(n, pairs, w, h)
        _set_fill(n, ml, flip)
    finally:
        undo.end()
    rows = report(knots, pairs, kept, w, h, regions(cg, w, h, inv), _units(n))
    rows.insert(0, ("read", "frame %d: ML %s (%s is near), CG %s as %s; %.1f s." % (
        f, n["ml_chan"].value(), "1" if flip else "0", n["cg_chan"].value(), "1/Z" if inv else "Z",
        time.time() - t0)))
    return _show(n, "Fitted at frame %d: %s." % (f, _err(rows)), rows)


def _range(n, limit=True):
    a, b = int(n["first_frame"].value()), int(n["last_frame"].value())
    if a == 0 and b == 0:
        a, b = int(nuke.root()["first_frame"].value()), int(nuke.root()["last_frame"].value())
    if b < a:
        a, b = b, a
    step = max(int(n["step"].value()), 1)
    frames = list(range(a, b + 1, step))
    if frames[-1] != b:
        frames.append(b)
    if limit and len(frames) > MAX_FRAMES:
        raise RuntimeError("%d frames to read; raise 'read every N frames' (Advanced tab) to keep it under %d." % (len(frames), MAX_FRAMES))
    return frames


def _analyze(n):
    """A frame range, like a camera tracker's analysis: one curve for the shot, the ML's drift
    per frame as a gain and offset, and key frames where that drift changes."""
    t0 = time.time()
    here = int(nuke.frame())
    frames = _range(n)
    per = []
    flip = inv = None
    last = None
    skipped = []
    task = nuke.ProgressTask("EzDepthMatch: analyze") if nuke.GUI else None
    try:
        for k, f in enumerate(frames):
            if task is not None:
                if task.isCancelled():
                    raise RuntimeError("cancelled; nothing was changed")
                task.setMessage("frame %d (%d of %d)" % (f, k + 1, len(frames)))
                task.setProgress(int(100 * k / len(frames)))
            if f != int(nuke.frame()):
                nuke.frame(f)
            ml, cg, hold, w, h = read_grids(n, f, stride=2)
            # Kinds come from the first frame with enough CG (geometry may enter late).
            fl, iv = (flip, inv) if flip is not None else _kinds(n, ml, cg, w, h)
            if hold is not None:
                cg = [0.0 if hd else v for v, hd in zip(cg, hold)]
            pairs = make_pairs(ml, cg, w, h, fl, iv, n["sky_ml"].value(),
                               max(int(n["edge_margin"].value()) // 2, 1))
            if len(pairs) < 100:
                skipped.append(f)
                continue
            flip, inv = fl, iv
            per.append((f, pairs))
            if last is None or abs(f - here) < abs(last[2] - here):
                last = (cg, pairs, f, w, h, ml)
    finally:
        if task is not None:
            del task
        if int(nuke.frame()) != here:
            nuke.frame(here)
    if not per:
        raise RuntimeError("No frame in %d-%d has enough CG to fit." % (frames[0], frames[-1]))
    knots, ab, kept = fit_range(per, int(n["points"].value()))
    if len(knots) < 2:
        raise RuntimeError("The CG covers too little of the frames to fit a curve.")
    mode = int(n["keys"].getValue())
    tol = n["key_tol"].value() / 100.0
    if mode == 0:
        keys = choose_keys(knots, ab, tol)
    elif mode == 1:
        keys = [f for f, _ in per]
    else:
        keys = []
        ab = dict((f, (1.0, 0.0)) for f in ab)
    undo = nuke.Undo()
    undo.begin("EzDepthMatch analyze")
    try:
        n["ml_flip"].setValue(bool(flip))
        n["cg_inverse"].setValue(bool(inv))
        _clear_keys(n)
        _set_knots(n, knots)
        _set_gains(n, ab, keys)
        n["curve"].setValue(curve_text(knots))
        # The keys follow the ML's drift frame by frame, so the hold-frame match (which renders
        # with the hold frame's gain) is turned off when there are keys.
        cg, pairs, f_r, w, h, ml_r = last
        n["hold_frame"].setValue(f_r)
        _set_box(n, pairs, w, h)
        _set_fill(n, ml_r, flip)
        if keys:
            n["match_hold"].setValue(False)
    finally:
        undo.end()
    # Points and readout on the analysed frame nearest the current one.
    a, b = n["ml_gain"].getValueAt(f_r), n["ml_offset"].getValueAt(f_r)
    fixed = apply_gain(pairs, a, b)
    keep = [abs(evaluate(knots, p[0]) / p[1] - 1) < 0.1 for p in fixed]
    _set_points(n, pick_points(knots, fixed, keep), w, h)
    # Worst frame with the keys as rendered, and the error / drift curves over the shot.
    worst = (0.0, per[0][0])
    curves = []
    for f, ps in per:
        a, b = n["ml_gain"].getValueAt(f), n["ml_offset"].getValueAt(f)
        e = median([abs(evaluate(knots, a * p[0] + b) - p[1]) / p[1] for p in ps])
        # Drift: how far this frame's gain/offset moves the depth, i.e. the model's level change
        # alone (0 on a steady shot), not the curve's mismatch with the CG.
        dr = median([abs(evaluate(knots, a * p[0] + b) / evaluate(knots, p[0]) - 1) for p in ps
                     if evaluate(knots, p[0]) > 0])
        curves.append((f, e, dr))
        if e > worst[0]:
            worst = (e, f)
    undo = nuke.Undo()
    undo.begin("EzDepthMatch error curves")
    try:
        for name, i in (("error_pct", 1), ("drift_pct", 2)):
            _key_linear(n[name], [(c[0], round(100.0 * c[i], 3)) for c in curves])
    finally:
        undo.end()
    rows = report(knots, fixed, keep, w, h, regions(cg, w, h, inv), _units(n))
    rows = [r for r in rows if r[0] != "fit"]
    if mode == 2:
        kt = "none (one curve, as set)."
    elif not keys:
        kt = "none needed: the ML holds steady within %.1f%% over the range." % (100 * tol)
    else:
        kt = "%d on ML gain and offset, at %s%s." % (len(keys), ", ".join(str(k) for k in keys[:30]),
                                                    " ..." if len(keys) > 30 else "")
    head = [("read", "frames %d-%d step %d (%d read%s), ML %s, CG %s as %s; %.0f s." % (
                frames[0], frames[-1], max(int(n["step"].value()), 1), len(per),
                (", %d with too little CG skipped" % len(skipped)) if skipped else "",
                n["ml_chan"].value(), n["cg_chan"].value(), "1/Z" if inv else "Z", time.time() - t0)),
            ("keys", kt),
            ("worst", "frame %d: typical error %.1f%%." % (worst[1], 100 * worst[0])),
            ("frame", "the lines below are for frame %d." % f_r)]
    if keys:
        head.append(("match", "match to hold frame turned off: the keys follow the drift."))
    try:
        rows = head + rows + _suggest_edge(n)
    except Exception as e:
        rows = head + rows + [("edge detail", "settings not suggested: %s" % e)]
    nk = "no keys" if not keys else "%d key%s" % (len(keys), "" if len(keys) == 1 else "s")
    return _show(n, "Frames %d-%d: %s; worst frame %d at %.1f%%%s." % (
        frames[0], frames[-1], nk, worst[1], 100 * worst[0],
        " (match to hold frame off)" if keys else ""), rows)


def _edge_profiles(n, count=16, half=None):
    """Profiles across the strongest ML edges: (ml, luma) lists, one pixel apart, read at full resolution
    from the ml input. Edges are found on the proxy (not sky, steepest per block)."""
    ml_c = _check_channel(n, 0, "ml_channel", "ML depth")
    pm = n.node("ProxyML")
    fmt = pm.format()
    W, H = fmt.width(), fmt.height()
    full = n.node("WithDepth").format()
    _render_once(pm, int(nuke.frame()))  # after the format() calls: asking for a format resets what sample() reads
    scale = float(full.width()) / W
    sky = n["sky_ml"].value()
    flip = n["ml_flip"].value()
    half = half or int(max(15, 3 * scale))  # a wide ML edge on a big plate needs a wider profile
    S = n["ml_scale"].value() or 1.0
    v = [[pm.sample(ml_c, x + 0.5, H - r - 0.5) / S for x in range(W)] for r in range(H)]
    hole = [[a != a or a <= 0 or a > 1e6 for a in row] for row in v]  # raw: no depth from the model
    if flip:
        v = [[1 - a for a in row] for row in v]
    cand = []
    for r in range(2, H - 2):
        for x in range(2, W - 2):
            c = v[r][x]
            nb = (c, v[r][x + 1], v[r + 1][x], v[r][x - 1], v[r - 1][x])
            # Skip sky, and holes where the model gave no depth (0, NaN or huge): those are not plate edges.
            if hole[r][x] or hole[r][x + 1] or hole[r + 1][x] or hole[r][x - 1] or hole[r - 1][x] or any(a >= sky for a in nb):
                continue
            gx, gy = (v[r][x + 1] - v[r][x - 1]) / 2.0, (v[r - 1][x] - v[r + 1][x]) / 2.0
            g = math.hypot(gx, gy)
            if g > 0.01 * n["edge_span"].value() / S:
                cand.append((g, x, r, gx / g, gy / g))
    best = {}
    for g, x, r, dx, dy in cand:
        key = (x // 16, r // 16)
        if key not in best or g > best[key][0]:
            best[key] = (g, x, r, dx, dy)
    picks = sorted(best.values(), reverse=True)[:count]
    wd = n.node("WithDepth")
    out = []
    for g, x, r, dx, dy in picks:
        cx, cy = (x + 0.5) * scale, (H - r - 0.5) * scale
        ml, lum = [], []
        for t in range(-half, half + 1):
            px, py = cx + t * dx, cy + t * dy
            m = wd.sample(ml_c, px, py) / S
            if flip:
                m = 1 - m
            ml.append(m)
            lum.append(0.2126 * wd.sample("rgba.red", px, py) + 0.7152 * wd.sample("rgba.green", px, py) +
                       0.0722 * wd.sample("rgba.blue", px, py))
        out.append((ml, lum))
    return out


def _suggest_edge(n):
    """Edge reach, detail size and crispness from the plate and the ML at the shot's own edges. Returns the
    readout rows (or an empty list when too few edges were found)."""
    frames = _range(n, limit=False)
    if len(frames) > 5:  # pool a few frames across the shot, so one odd frame doesn't decide
        frames = [frames[int(round(i * (len(frames) - 1) / 4.0))] for i in range(5)]
    here = int(nuke.frame())
    profiles = []
    try:
        for f in frames:
            if f != int(nuke.frame()):
                nuke.frame(f)
            profiles += _edge_profiles(n)
    finally:
        if int(nuke.frame()) != here:
            nuke.frame(here)
    s = suggest_edge(profiles)
    if s is None:
        return [("edge detail", "no clear ML edges found to measure; settings left as they are.")]
    if not s["usable"]:
        return [("edge detail", "settings left as they are: of %d ML edges over %d frame%s, too few have a "
                                "real plate edge (0.1 stop or more) clearly above the grain (%.3f stops; median "
                                "edge contrast %.3f stops). Set reach and detail by eye with the edge views." % (
                                    s["edges"], len(frames), "" if len(frames) == 1 else "s",
                                    s["noise"], s["contrast"]))]
    undo = nuke.Undo()
    undo.begin("EzDepthMatch edge settings")
    try:
        n["edge_radius"].setValue(s["reach"])
        n["edge_detail"].setValue(s["detail"])
        n["edge_crisp"].setValue(s["crisp"])
    finally:
        undo.end()
    why = ("reach %d px: the ML's edges are %.0f px wide and sit %.1f px off the plate's; detail size %d px: the "
           "plate's grain is %.3f stops against %.3f stops of edge contrast (%.0fx); crispness %.1f: the plate's edges are "
           "%.1f px wide." % (s["reach"], s["ml_width"], s["offset"], s["detail"], s["noise"], s["contrast"],
                              s["contrast"] / max(s["noise"], 1e-6), s["crisp"], s["plate_width"]))
    return [("edge detail", "set from %d edges over %d frame%s. %s Turn edge detail on and check the edge views; fine-tune from "
                            "there." % (s["edges"], len(frames), "" if len(frames) == 1 else "s", why))]


def suggest_edge_button():
    _run("EzDepthMatch: suggest edge settings", _suggest_edge_msg)


def _suggest_edge_msg(n):
    rows = _suggest_edge(n)
    done = bool(rows) and rows[0][1].startswith("set from")
    return _show(n, "Edge detail settings suggested." if done else "Edge detail settings not changed: see the details.", rows)


def _sample_box(src, chan, X, Y, r=2):
    vals = []
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            vals.append(src.sample(chan, X + dx, Y + dy))
    return vals


def _fit_points(n):
    """A manual multi-sample fit through the point handles, at the current frame: the median ML
    and CG depth in a 5x5 pixel box at each visible handle."""
    ml_c = _check_channel(n, 0, "ml_channel", "ML depth")
    cg_c = _check_channel(n, 1, "cg_channel", "CG depth")
    _check_formats(n)
    f = int(nuke.frame())
    a, b = n["ml_gain"].getValueAt(f), n["ml_offset"].getValueAt(f)
    tx, ty = n["ml_tilt_x"].getValueAt(f), n["ml_tilt_y"].getValueAt(f)
    fw, fh = float(n.node("WithDepth").format().width()), float(n.node("WithDepth").format().height())
    flip, inv = n["ml_flip"].value(), n["cg_inverse"].value()
    sky = n["sky_ml"].value()
    for p in (n.input(0), n.input(1)):
        _render_once(p, f)  # last thing before sample(), so it reads this frame: asking for a format() resets it
    samples, missed = [], []
    for i in range(MAX_KNOTS):
        k = n["pt_%d" % (i + 1)]
        if not handle_on(n, i + 1):
            continue
        X, Y = k.getValue(0), k.getValue(1)
        cgv = [v for v in _sample_box(n.input(1), cg_c, X, Y) if v > 0 and v == v and v < 1e30]
        mlv = [v / (n["ml_scale"].value() or 1.0) for v in _sample_box(n.input(0), ml_c, X, Y)]
        if len(cgv) < 13:
            missed.append(str(i + 1))
            continue
        d = median(mlv)
        d = 1.0 - d if flip else d
        if d >= sky:
            missed.append(str(i + 1))
            continue
        z = median([1.0 / v if inv else v for v in cgv])
        samples.append((a * d + b + tx * (X / fw - 0.5) + ty * (Y / fh - 0.5), z))
    knots = knots_from_samples(samples)
    if len(knots) < 2:
        raise RuntimeError("Fewer than two points sit on the CG. Drag the handles onto the CG and press again.")
    undo = nuke.Undo()
    undo.begin("EzDepthMatch fit from points")
    try:
        for i in range(MAX_KNOTS):
            n["ml_%d" % (i + 1)].clearAnimated()
            n["z_%d" % (i + 1)].clearAnimated()
        _set_knots(n, knots)
        n["curve"].setValue(curve_text(knots))
        n["stab_far"].setValue(0)  # a CG curve replaces stabilise's far cap
        _clear_bands(n)  # the bands' depth windows are in the ML's units
        n["hold_frame"].setValue(f)
    finally:
        undo.end()
    rows = [("points", "curve through %d point%s at frame %d%s." % (
        len(knots), "" if len(knots) == 1 else "s", f,
        (" (point %s off the CG or in the sky, left out)" % ", ".join(missed)) if missed else ""))]
    if len(knots) < len(samples):
        rows.append(("note", "%d points disagreed with their neighbours (farther CG but nearer ML) and were "
                             "merged." % (len(samples) - len(knots))))
    return _show(n, "Curve through %d point%s at frame %d%s." % (
        len(knots), "" if len(knots) == 1 else "s", f, " (some left out, see details)" if missed else ""), rows)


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
        for i in range(MAX_KNOTS):
            n["ml_%d" % (i + 1)].clearAnimated()
            n["z_%d" % (i + 1)].clearAnimated()
        _set_knots(n, knots)
        n["curve"].setValue(curve_text(knots))
        n["stab_far"].setValue(0)
        _clear_bands(n)
        for i in range(MAX_KNOTS):
            show_handle(n, i + 1, False)  # typed points were not read anywhere
    finally:
        undo.end()
    _show(n, "%d points set by hand." % len(knots), [("curve", "%d points set by hand." % len(knots))])
    refresh_panel(n)


# Build defaults of the value knobs (the enumerations are set by their item name).
RESET_VALUES = (("view", "Result"), ("ml_near", "Auto"), ("cg_kind", "Auto"), ("keys", "auto"),
                ("key_tol", 2.5), ("first_frame", 0), ("last_frame", 0), ("step", 1),
                ("match_hold", True), ("hold_frame", 1), ("match_over", "CG area"),
                ("fill_with", "blur"), ("match_fill", 0.5), ("far", 0), ("sky_ml", 0.99),
                ("points", 8), ("edge_margin", 2), ("units_to_metres", 0.1), ("output_as", "Z (distance)"),
                ("curve", "0  0\n1  1"), ("ml_gain", 1.0), ("ml_offset", 0.0), ("ml_flip", False),
                ("cg_inverse", True), ("edge_on", False), ("edge_radius", 12), ("edge_detail", 6),
                ("edge_strength", 1.0), ("edge_crisp", 2.0), ("edge_ramp", True), ("edge_hl", 0.0), ("ml_scale", 1.0), ("edge_span", 1.0), ("stab_window", 12), ("stab_lock", True), ("stab_cg", False), ("stab_cap", 1.25), ("stab_far", 0.0), ("stab_bands", True), ("band_on", False), ("band_blend", 0.013), ("band_soft", 0.02), ("band_cap", 0.1), ("band_e0", 0.0), ("band_e1", 0.0), ("band_e2", 0.0), ("band_e3", 0.0), ("band_e4", 0.0), ("band1_lo", 0.0), ("band1_hi", 0.0), ("band2_lo", 0.0), ("band2_hi", 0.0), ("band3_lo", 0.0), ("band3_hi", 0.0), ("band4_lo", 0.0), ("band4_hi", 0.0), ("band1_amt", 1.0), ("band2_amt", 1.0), ("band3_amt", 1.0), ("band4_amt", 1.0), ("ml_chan", "depth.Z"), ("cg_chan", "depth.Z"), ("pt_shown", ""))


INITIAL_READOUT = "Nothing done yet."

LEGEND_BACK = "<br>Set back to Result before rendering."
VIEW_KEYS = {
    "Result": "The finished depth, in depth.Z.",
    "Error vs CG": "Green agrees, red is farther than the CG,<br>blue is nearer." + LEGEND_BACK,
    "Edge matte": "Orange is pulled to the near side,<br>blue to the far side." + LEGEND_BACK,
    "Edge change": "Red moved nearer, blue moved farther." + LEGEND_BACK,
    "Floor bands": ("Stripes are the floor bands, from the bottom up:<br>1 orange, 2 blue, 3 yellow, 4 purple.<br>"
                    "Solid colour: being steadied. Diagonal lines:<br>left alone (a person, the wall).<br>"
                    "White bar: the push on this frame. Right is farther,<br>left is nearer, one tick is 1%.<br>"
                    "Play the shot to see it move." + LEGEND_BACK),
}
BAND_COLOURS = ("orange", "blue", "yellow", "purple")


def bands_used(n):
    """The bands (1 to 4) with rows or a depth window set."""
    used = []
    for k in range(1, 5):
        if n["band%d_hi" % k].value() > n["band%d_lo" % k].value():
            used.append(k)
    return used


def refresh_panel(n=None):
    """The panel's own text and rows: the legend of the chosen view, the floor bands' status, and a row for each band
    in use. Only sets what changed. Not called while an edge is dragged."""
    n = n or _node()
    line, det = n["readout_saved"].value(), n["details_saved"].value()
    if not line:  # nothing stored: a new node, a reset, or an older script
        if n["stab_on"].value():
            line = "<b>Stabilised.</b><br>Press stabilise again to see the details."
        elif n["pt_shown"].value().strip():
            line = "<b>Fitted to CG.</b><br>Fit again to see the details."
        else:
            line = INITIAL_READOUT
    if n["readout"].value() != line:
        n["readout"].setValue(line)
    if n["readout_details"].value() != det:
        n["readout_details"].setValue(det)
    view = n["view"].value()
    key = VIEW_KEYS.get(view, "")
    if n["view_key"].value() != key:
        n["view_key"].setValue(key)
    n["band_key"].setVisible(False)  # the legend is part of the band note below, where the Refine tab can show it
    used = bands_used(n)
    if used:
        note = "%d floor band%s found (from the bottom: %s).<br>%s" % (
            len(used), "" if len(used) == 1 else "s", ", ".join(BAND_COLOURS[k - 1] for k in used),
            ("" if view == "Floor bands" else "Press show / hide bands to see them.") if n["band_on"].value() else
            "They are switched off: tick use floor bands.")
    elif not n["stab_bands"].value():
        note = "No floor bands: look for floor bands is off.<br>Tick it and press stabilise again."
    elif not n["stab_lock"].value():
        note = "No floor bands: they need lock background.<br>Tick it and press stabilise again."
    elif int(n["ml_near"].getValue()) == 2:
        note = "No floor bands: they don't work with ML near is<br>set to '1 (near is bright)' (Advanced tab)."
    elif n["stab_on"].value() and "No floor bands found." in line:  # only when the last stabilise really looked
        note = "No floor bands in use. Stabilise found none<br>it could steady in this shot."
    else:
        note = "No floor bands yet. Press stabilise<br>on the first tab to look for them."
    if view == "Floor bands":
        note += "<br>" + VIEW_KEYS["Floor bands"]
    if n["band_note"].value() != note:
        n["band_note"].setValue(note)
    for k in range(1, 5):
        on = k in used
        for name in ("band%d_amt" % k, "band_e%d" % k):
            n[name].setVisible(on)  # not read back: visible() ignores the INVISIBLE flag


def band_show_button():
    n = _node()
    n["view"].setValue("Result" if n["view"].value() == "Floor bands" else "Floor bands")


def edge_show_button():
    n = _node()
    n["view"].setValue("Result" if n["view"].value() == "Edge matte" else "Edge matte")


def reset_button():
    """Every knob back to its build default: channels depth.Z, no keys, no points or handles, a straight
    curve, the readout cleared. The inputs stay plugged. One undo step."""
    n = _node()
    if nuke.GUI and not nuke.ask("EzDepthMatch: reset all knobs to their defaults? (Undoable.)"):
        return
    undo = nuke.Undo()
    undo.begin("EzDepthMatch reset")
    try:
        _clear_keys(n)
        for i in range(MAX_KNOTS):
            show_handle(n, i + 1, False)
        for k, v in RESET_VALUES:
            n[k].setValue(v)
        _set_knots(n, [(0.0, 0.0), (1.0, 1.0)])
        n["match_box"].setValue([0, 0, 0, 0])
        for c in ("ml_", "cg_"):
            m = n[c + "channel"]
            if "depth.Z" not in m.values():
                m.setValues(list(m.values()) + ["depth.Z"])
            m.setValue("depth.Z")
        _set_readout(n, "", "")
        refresh_panel(n)
    finally:
        undo.end()


def stabilise_button():
    _run("EzDepthMatch: stabilise", _stabilise)


def _proxy_rows(pm, ml_c, W, H):
    """The ML proxy sampled at every second pixel: [(y as a fraction of the height from the bottom,
    [(x as a fraction of the width, ML value)])] for each sampled row, top row first; holes left out."""
    rows = []
    for row in range(0, H, 2):
        y = H - row - 0.5
        vs = []
        for x in range(0, W, 2):
            v = pm.sample(ml_c, x + 0.5, y)
            if v == v and 0 < v < 1e9:
                vs.append(((x + 0.5) / W, v))
        rows.append((y / H, vs))
    return rows


def _stabilise(n):
    """No CG: steady the ML's level over the shot. Reads each frame's far level (90th percentile of the ML,
    which follows the whole-frame scale changes of a model like MoGe), and keys 'ml gain' so every frame
    sits on the shot's own slow trend (a moving median over +-'trend' frames, or the first frame's level
    when the trend is 0). Sets 'ML range' to cover the ML's values and a straight curve, so the depth
    comes out in the ML's own units."""
    ml_c = _check_channel(n, 0, "ml_channel", "ML depth")
    pm = n.node("ProxyML")
    frames = _range(n)
    fmt = pm.format()
    W, H = fmt.width(), fmt.height()
    flip = int(n["ml_near"].getValue()) == 2
    t0 = time.time()
    here = int(nuke.frame())
    task = nuke.ProgressTask("EzDepthMatch: stabilise") if nuke.GUI else None
    level, top, bad, spans = [], 0.0, [], []
    planes, farshare = [], []
    capk = float(n["stab_cap"].value())
    capk = 0.0 if capk <= 0 else max(capk, 1.0)  # below 1 would flatten the background itself
    bgl, nearl = [], []  # per frame: the background's level and the nearer (subject) level
    want_bands = bool(n["stab_lock"].value()) and bool(n["stab_bands"].value()) and int(n["ml_near"].getValue()) != 2
    rowdata = []  # per frame, rows bottom first: (height fraction, median ML, share of clearly nearer pixels)
    try:
        for k, f in enumerate(frames):
            if task is not None:
                if task.isCancelled():
                    raise RuntimeError("cancelled; nothing was changed")
                task.setMessage("frame %d (%d of %d)" % (f, k + 1, len(frames)))
                task.setProgress(int(100 * k / len(frames)))
            if f != int(nuke.frame()):
                nuke.frame(f)
            _render_once(pm, f)
            prow = _proxy_rows(pm, ml_c, W, H)
            vals = [v for yf, vs in prow for u, v in vs]
            pts = [(u - 0.5, yf - 0.5, v) for yf, vs in prow for u, v in vs]
            if len(vals) < 50:
                level.append(None)  # no usable depth on this frame: filled in from its neighbours below
                bgl.append(None)
                nearl.append(None)
                planes.append(None)
                farshare.append(0.0)
                rowdata.append(None)
                bad.append(f)
                continue
            lvl = quantile(vals, 0.1 if flip else 0.9)
            level.append(lvl)
            bgl.append(median([v for v in vals if abs(v - lvl) <= 0.07 * lvl]))
            planes.append(fit_plane([p for p in pts if abs(p[2] - lvl) <= 0.07 * lvl]))
            farshare.append(sum(1 for v in vals if v > capk * bgl[-1]) / float(len(vals)) if capk > 0 else 0.0)
            nv = [v for v in vals if v < 0.93 * lvl]
            nearl.append(median(nv) if len(nv) >= 0.03 * len(vals) else None)
            if want_bands:
                rd = []
                for yf, vs in reversed(prow):
                    if vs:
                        far_row = 0.93 * quantile([q for r, q in vs], 0.9)  # once per row
                        rd.append((yf, median([v for u, v in vs]), sum(1 for u, v in vs if v < far_row) / float(len(vs))))
                    else:
                        rd.append((yf, None, 0.0))
                rowdata.append(rd)
            top = max(top, quantile(vals, 0.999))
            spans.append(quantile(vals, 0.95) - quantile(vals, 0.05))
    finally:
        if task is not None:
            del task
        if int(nuke.frame()) != here:
            nuke.frame(here)
    good = [i for i, l in enumerate(level) if l is not None]
    if not good:
        raise RuntimeError("the ML has too few valid pixels on every frame.")
    for i, l in enumerate(level):
        if l is None:
            j = min(good, key=lambda g: abs(g - i))
            level[i] = level[j]
            bgl[i] = bgl[j]
            nearl[i] = None
            planes[i] = planes[j]
            farshare[i] = farshare[j]
            if want_bands:
                rowdata[i] = rowdata[j]
    # Trend: a moving median of the level, or the first frame's.
    w = max(int(n["stab_window"].value()), 0)
    trend = []
    for i, f in enumerate(frames):
        if w == 0:
            trend.append(level[0])
        else:
            near = [level[j] for j, g in enumerate(frames) if abs(g - f) <= w]
            trend.append(median(near))
    gains = [min(4.0, max(0.25, t / l)) for t, l in zip(trend, level)]
    lock = bool(n["stab_lock"].value()) and not flip
    offs = [0.0] * len(frames)
    if lock:
        lg = lock_gains(bgl, nearl, w, planes, frames=frames)
        gains = [a[0] for a in lg]
        offs = [a[1] for a in lg]

    def jitter(v):
        steps = [math.log(v[i + 1] / v[i]) for i in range(len(v) - 1)]
        if not steps:
            return 0.0
        m = sum(steps) / len(steps)
        return math.sqrt(sum((a - m) ** 2 for a in steps) / len(steps))
    before, after = jitter(level), jitter([l * g for l, g in zip(level, gains)])
    S = 1.0 if top <= 1.001 else float(math.ceil(1.25 * top))
    span = median(spans) if spans and top > 1.001 else 1.0  # the shot's typical depth spread, for edge detail
    knots = [(0.0, 0.0), (1.0, S)]
    # The bands are measured before anything is changed: a failed read must not leave the node half done.
    nbands, write_bands = 0, None
    band_rows = []
    if n["stab_bands"].value() and not want_bands:
        band_rows = [("bands", "floor bands need 'lock background' (Refine tab) and 'ML near is' not set to '1 (near is bright)' (Advanced tab); none added.")]
    elif want_bands and len(frames) < 3:
        band_rows = [("bands", "floor bands need at least 3 frames; none added.")]
    if want_bands and lock and len(frames) >= 3:
        try:
            band_rows, nbands, write_bands = _band_stage(n, pm, ml_c, W, H, frames, rowdata, lg, w)
        except RuntimeError:
            raise
        except Exception as e:
            band_rows = [("bands", "not added: %s" % e)]
    # With a CG plugged in and 'use the CG' ticked: one curve for the shot on the stabilised ML (read before
    # anything is changed, like the bands).
    cgfit, cg_rows = None, []
    if bool(n["stab_cg"].value()):
        if n.input(1) is None:
            cg_rows.append(("CG", "'use the CG' is ticked but no CG is plugged in: stabilised without it."))
        elif flip:
            cg_rows.append(("CG", "the CG fit needs 'ML near is' not set to '1 (near is bright)'; stabilised without it."))
        else:
            cgfit, cg_rows = _stab_cg(n, frames, S, lock, lg if lock else None, gains, bgl, capk)
    undo = nuke.Undo()
    undo.begin("EzDepthMatch stabilise")
    try:
        _clear_keys(n)
        _set_knots(n, knots)
        n["curve"].setValue(curve_text(knots))
        for i in range(MAX_KNOTS):
            show_handle(n, i + 1, False)
        n["ml_scale"].setValue(S)
        n["edge_span"].setValue(max(0.1, min(100.0, round(span, 3))))
        n["ml_flip"].setValue(bool(flip))
        n["match_hold"].setValue(False)
        n["stab_on"].setValue(True)
        n["hold_frame"].setValue(frames[0])
        if lock:
            ab = dict((f, (a[0], max(-0.5, min(0.5, a[1] / S)), max(-0.5, min(0.5, a[2] / S)),
                           max(-0.5, min(0.5, a[3] / S)))) for f, a in zip(frames, lg))
        else:
            ab = dict((f, (g, 0.0)) for f, g in zip(frames, gains))
        _set_gains(n, ab, frames)
        _clear_bands(n)
        if write_bands is not None:
            write_bands()
        n["far"].setValue(0)
        n["stab_far"].setValue(round(capk * median(bgl), 4) if lock and capk > 0 else 0)
        _key_linear(n["drift_pct"], [(f, 100.0 * (abs(g * b + o - b) / b if lock else abs(g - 1.0)))
                                     for f, g, o, b in zip(frames, gains, offs, bgl)])
        if cgfit is not None:
            _stab_cg_write(n, cgfit, S, frames, lock, capk, bgl)
    finally:
        undo.end()
    # With the CG fit the depth is in the CG's units: levels shown in the readout go through the curve.
    cv = (lambda v: evaluate(cgfit["knots"], v / S)) if cgfit is not None else (lambda v: v)
    rows = [("read", "frames %d-%d step %d, ML %s, far level = %s percentile; %.0f s." % (
                frames[0], frames[-1], max(int(n["step"].value()), 1), n["ml_chan"].value(),
                "10th" if flip else "90th", time.time() - t0)),
            ] + ([] if lock else [
            ("level", "the ML's far level moves %.1f%% per frame on average (%.1f%% at worst) before; after: %.1f%%." % (
                100 * _mean_abs_step(level), 100 * _max_abs_step(level),
                100 * _mean_abs_step([l * g for l, g in zip(level, gains)]))),
            ("jitter", "frame-to-frame jitter (std of the log step) %.4f -> %.4f (%.0f%% less)." % (
                before, after, 100 * (1 - after / before) if before > 0 else 0)),
            ]) + [
            ("trend", (("the %s's slow movement over +-%d frames is kept." % ("subject" if lock else "level", w)) if w
                       else ("the subject's depth is held flat." if lock else "held to the first frame's level."))),
            ("range", "ML range set to %g (the ML's top value was %.2f); %s drift %% is the correction applied; edge depth span %g." % (
                S, top, "curve fitted to the CG (Points tab); depth is in the CG's units." if cgfit is not None else
                "curve straight; depth is in the ML's units.", n["edge_span"].value()))]
    if cgfit is not None:  # band windows were converted to CG units in _stab_cg_write: show those
        band_rows = [(lab, txt.split(", depth ")[0] + ", depth %.2f-%.2f:" % (
                          n["band%s_lo" % lab[5:]].value(), n["band%s_hi" % lab[5:]].value()) + txt.split(":", 1)[1])
                     if lab.startswith("band ") and ", depth " in txt else (lab, txt) for lab, txt in band_rows]
    rows += band_rows
    rows += cg_rows
    if bad:
        rows.append(("skipped", "no usable ML on %d frame%s (%s); their level was taken from the nearest good "
                                "frame." % (len(bad), "" if len(bad) == 1 else "s", ", ".join(str(b) for b in bad[:6]))))
    if lock:
        bg_after = [g * b + o for g, o, b in zip(gains, offs, bgl)]
        pairs = [(nr, g * nr + o) for g, o, nr in zip(gains, offs, nearl) if nr is not None]
        near_row = ""
        if len(pairs) > 2:
            near_row = "; the nearer level (a subject) jitters %.4f -> %.4f" % (
                jitter([a for a, b in pairs]), jitter([b for a, b in pairs]))
        drift0 = 100 * (max(bgl) - min(bgl)) / median(bgl)
        capmsg = ""
        if capk > 0:
            capmsg = "; far cap %.2f (%.1f%% of pixels on average are farther than it and sit at it)" % (
                cv(capk * median(bgl)), 100 * sum(farshare) / max(len(farshare), 1))
        rows.append(("lock", "background held at %.2f (it drifted %.1f%% over the shot) and its tilt is held "
                             "too%s%s. Turn 'lock background' off if the camera really moves in or out." % (
                                 cv(median(bgl)), drift0, near_row, capmsg)))
        head = "Background locked at %.2f (it drifted %.1f%%)." % (cv(median(bgl)), drift0)
    else:
        head = "Level steadied: jitter %.4f -> %.4f." % (before, after)
    rows.append(("match", "match to hold frame is ignored while this stabilise is in place: it would swap the "
                          "per-frame keys for the hold frame's and add its own level change each frame."))
    if cgfit is not None:
        head = "Stabilised, fitted to CG: typical error %.1f%% (worst frame %d, %.1f%%)." % (
            100 * cgfit["err_med"], cgfit["worst"][1], 100 * cgfit["worst"][0])
    rows.append(("note", "'ML near is' is set to %s, so the ML's %s end (the far one) is steadied. Fit to CG afterwards replaces these "
                         "gains and uses the ML range as its axis." % (
                             "'1 (near is bright)'" if flip else "Auto or '0 (near is dark)'", "low" if flip else "high")))
    msg = _show(n, head, rows)
    _set_readout(n, n["readout"].value() + "<br>" + (
        ("%d floor band%s found: see Refine." % (nbands, "" if nbands == 1 else "s")) if nbands else
        "No floor bands: they need at least 3 frames." if want_bands and len(frames) < 3 else
        ("No floor bands found." if want_bands else
         "Floor bands not looked for: they need lock background,<br>look for floor bands, and ML near not set to<br>'1 (near is bright)'."))
        + ("<br>If the camera moves in or out, turn off lock background<br>on the Refine tab and press again." if lock else "")
        + ("<br>CG not used (use the CG is ticked): see readout details." if cgfit is None and bool(n["stab_cg"].value()) else "")
        + ("<br>CG warning: see readout details." if cgfit is not None and cgfit.get("loose") else ""),
                 n["readout_details"].value())
    refresh_panel(n)
    return msg


def _stab_cg(n, frames, S, lock, lg, gains, bgl, capk):
    """Read the CG on every frame and fit one curve to the stabilised ML. Nothing is written.
    Returns (result dict or None, readout rows). Pairs are in the Remap's own units: the ML over the new
    'ML range' S, corrected by the keys stabilise is about to write (lock background) or left as is (lock off:
    each frame's gain and offset then come from the fit)."""
    here = int(nuke.frame())
    Scur = n["ml_scale"].value() or 1.0
    per = []
    inv = fl = None
    task = nuke.ProgressTask("EzDepthMatch: stabilise (CG)") if nuke.GUI else None
    try:
        for k, f in enumerate(frames):
            if task is not None:
                if task.isCancelled():
                    raise RuntimeError("cancelled; nothing was changed")
                task.setMessage("CG, frame %d (%d of %d)" % (f, k + 1, len(frames)))
                task.setProgress(int(100 * k / len(frames)))
            if f != int(nuke.frame()):
                nuke.frame(f)
            ml, cg, hold, w, h = read_grids(n, f, stride=2)
            ml = [m * Scur / S for m in ml]
            # Kinds come from the first frame with enough CG (geometry may enter late), as in analyze range.
            fl, iv = (False, inv) if inv is not None else _kinds(n, ml, cg, w, h)
            if hold is not None:
                cg = [0.0 if hd else v for v, hd in zip(cg, hold)]
            pairs = make_pairs(ml, cg, w, h, False, iv, n["sky_ml"].value(), max(int(n["edge_margin"].value()) // 2, 1))
            if len(pairs) < 100:
                continue
            if inv is None:
                if fl:
                    return None, [("CG", "could not tell which way the ML runs (it looks like near is bright, or the CG covers too few depths): "
                                     "the CG fit was left out. Set 'ML near is' and press again.")]
                inv = iv
            i = frames.index(f)
            if lock:
                g, o, tx, ty = lg[i]
                pairs = [(g * d + o / S + tx / S * ((x + 0.5) / w - 0.5) + ty / S * ((1 - (r + 0.5) / h) - 0.5),) + (z, x, r)
                         for d, z, x, r in pairs]
            per.append((f, pairs, w, h))
    finally:
        if task is not None:
            del task
        if int(nuke.frame()) != here:
            nuke.frame(here)
    if len(per) < 3:
        return None, [("CG", "the CG covers 100 or more pixels on only %d frame%s (3 needed): stabilised without it." % (
            len(per), "" if len(per) == 1 else "s"))]
    pf = [(f, ps) for f, ps, w, h in per]
    knots, ab, kept = fit_range(pf, int(n["points"].value()), rounds=0 if lock else 2)
    if len(knots) < 2:
        return None, [("CG", "the CG covers too little to fit a curve: stabilised without it.")]
    loose = []  # lock off: frames that share only one CG depth with the rest of the shot
    if not lock:
        # Lock off: each frame's gain from the depths every CG frame reaches, so a frame where the CG also reaches far
        # (the background) keeps the same gain as its neighbours; then the one curve again with those gains.
        reach = 1.5 * min(max(p[1] for p in ps) for f, ps in pf)
        if any(p[1] > reach for f, ps in pf for p in ps):
            def near_gain(f, ps):
                q = [p for p in ps if p[1] <= reach]
                z = sorted(p[1] for p in q)
                if len(q) < 100 or z[int(0.95 * (len(z) - 1))] < 1.2 * z[int(0.05 * (len(z) - 1))]:
                    loose.append(f)
                    return ab[f]  # too few depths under the reach, or only one: keep the whole-frame gain
                return fit_gain(knots, q)
            ab = dict((f, near_gain(f, ps)) for f, ps in pf)
            knots = fit_range([(f, [(ab[f][0] * p[0] + ab[f][1],) + tuple(p[1:]) for p in ps]) for f, ps in pf],
                              int(n["points"].value()), rounds=0)[0]
    errs = []
    for f, ps in pf:
        a, b = ab[f]
        errs.append((median([abs(evaluate(knots, a * p[0] + b) - p[1]) / p[1] for p in ps]), f))
    worst = max(errs)
    res = {"knots": knots, "ab": ab, "inv": inv, "errs": errs, "worst": worst, "pf": pf, "w": per[0][2], "h": per[0][3],
           "err_med": median([e for e, f in errs]), "kept": kept,
           "gains": dict(zip(frames, gains or [1.0] * len(frames))), "loose": 0 < len(loose) < len(pf)}
    rows = [("CG", "one curve fitted to %d frames (CG as %s); typical error %.1f%%, worst frame %d at %.1f%%." % (
        len(pf), "1/Z" if inv else "Z", 100 * res["err_med"], worst[1], 100 * worst[0]))]
    if res["loose"]:
        rows.append(("CG warning", "frames %d-%d share only one CG depth with the other frames: with lock background off, on every frame "
                                   "the depths the CG does not cover on that frame (e.g. the far background) can be several %% off, "
                                   "and they jump where the CG moves. "
                                   "Tick lock background, or render CG that overlaps." % (min(loose), max(loose))))
    if lock:
        tol = n["key_tol"].value() / 100.0
        drift = []
        for f, ps in pf:
            a, b = fit_gain(knots, ps)
            drift.append((median([abs(evaluate(knots, a * p[0] + b) / evaluate(knots, p[0]) - 1) for p in ps
                                  if evaluate(knots, p[0]) > 0]), f))
        dm = max(drift)
        res["drift"] = dm
        if dm[0] > tol:
            rows.append(("CG drift", "the CG says the depth still moves up to %.1f%% against the locked background (frame %d): if "
                                     "the camera moves in or out, turn off 'lock background' and press again." % (100 * dm[0], dm[1])))
    top = max(p[0] for f, ps in pf for p in ps)
    if lock and median(bgl) / S > 1.05 * top:
        rows.append(("far", "the background lies farther than the CG reaches: its depth is the curve's last slope carried on."))
    return res, rows


def _stab_cg_write(n, res, S, frames, lock, capk, bgl):
    knots = res["knots"]
    n["cg_inverse"].setValue(bool(res["inv"]))
    _set_knots(n, knots)
    n["curve"].setValue(curve_text(knots))
    ml_pts = []
    for f, ps in res["pf"]:
        ml_pts.append((f, round(100.0 * [e for e, g in res["errs"] if g == f][0], 3)))
    _key_linear(n["error_pct"], ml_pts)
    if lock and capk > 0:
        n["stab_far"].setValue(round(evaluate(knots, capk * median(bgl) / S), 4))
    if not lock:
        ab = res["ab"]
        have = sorted(ab)
        sg = res["gains"]
        full = {}
        for f in frames:
            if f in ab:
                full[f] = ab[f]
            else:
                g = min(have, key=lambda c: abs(c - f))
                full[f] = (ab[g][0] * sg[f] / sg[g], ab[g][1])
        _set_gains(n, full, frames)
    for k in range(1, 5):
        lo, hi = n["band%d_lo" % k].value(), n["band%d_hi" % k].value()
        if hi > lo:
            n["band%d_lo" % k].setValue(round(evaluate(knots, lo / S), 4))
            n["band%d_hi" % k].setValue(round(evaluate(knots, hi / S), 4))


def _band_stage(n, pm, ml_c, W, H, frames, rowdata, lg, w):
    """Floor bands for stabilise (lock background): find bands from the shot's depth profile, then each band's
    level on every frame (the median of the corrected depth where the band's rows and depth window meet), and
    key a gain per band that puts it on its own slow trend. Returns (rows for the readout, bands used)."""
    here = int(nuke.frame())
    try:
        return _band_stage_run(n, pm, ml_c, W, H, frames, rowdata, lg, w)
    finally:
        if int(nuke.frame()) != here:
            nuke.frame(here)


def _band_stage_run(n, pm, ml_c, W, H, frames, rowdata, lg, w):
    nrow = len(rowdata[0])
    yfr = [r[0] for r in rowdata[0]]
    prof, near = [], []
    for j in range(nrow):
        cor = []
        for rd, a in zip(rowdata, lg):
            m = rd[j][1]
            if m is not None:
                cor.append(a[0] * m + a[1] + a[3] * (yfr[j] - 0.5))
        prof.append(median(cor) if cor else 0.0)
        near.append(median([rd[j][2] for rd in rowdata]))
    sb = suggest_bands(prof, near)
    if sb is None:
        return [("bands", "no floor found in the depth profile; no bands added.")], 0, None
    edges, wins = sb["edges"], sb["windows"]
    nb = sb["bands"]
    # Windows from the whole shot, not its median: a floor that drifts must not slide out of its window.
    wall = median(prof[int(0.75 * len(prof)):])
    top = 0.97 * wall  # with the default gate softness (2%) the fade ends at 98.9% of the wall
    for k in range(nb):
        lo_all, hi_all = None, None
        for rd, a in zip(rowdata, lg):
            for j in range(nrow):
                if sb["runs"][k][0] <= yfr[j] <= sb["runs"][k][1] and rd[j][1] is not None and rd[j][2] <= 0.35:
                    c = a[0] * rd[j][1] + a[1] + a[3] * (yfr[j] - 0.5)
                    if c <= top:
                        lo_all = c if lo_all is None else min(lo_all, c)
                        hi_all = c if hi_all is None else max(hi_all, c)
        if lo_all is not None:
            wins[k] = (min(wins[k][0], 0.985 * lo_all), min(1.03 * max(hi_all, wins[k][1] / 1.06), top))
    blend = float(n["band_blend"].value())
    levels = [[] for _ in range(nb)]
    good = [[] for _ in range(nb)]
    for f, a in zip(frames, lg):
        if int(nuke.frame()) != f:
            nuke.frame(f)
        _render_once(pm, f)
        prow = _proxy_rows(pm, ml_c, W, H)
        for k in range(nb):
            vs = []
            for yf, row in prow:
                if not (edges[k] + 0.5 * blend <= yf <= edges[k + 1] - 0.5 * blend):
                    continue
                for u, v in row:
                    c = a[0] * v + a[1] + a[2] * (u - 0.5) + a[3] * (yf - 0.5)
                    if wins[k][0] <= c <= wins[k][1]:
                        vs.append(c)
            levels[k].append(median(vs) if len(vs) >= 30 else None)
    cap = float(n["band_cap"].value())
    keep, rows = [], []
    gains_all = []
    for k in range(nb):
        lv = levels[k]
        ok = [i for i, v in enumerate(lv) if v is not None]
        if len(ok) < max(3, len(frames) // 2):
            rows.append(("band %d" % (k + 1), "too few pixels in its depth window; left out."))
            continue
        for i, v in enumerate(lv):
            if v is None:
                lv[i] = lv[min(ok, key=lambda g: abs(g - i))]
        tr = moving_trend(lv, frames, w)
        g = [min(1.0 + cap, max(1.0 - cap, t / v)) for t, v in zip(tr, lv)]
        keep.append(k)
        gains_all.append(g)
        steps0 = [math.log(lv[i + 1] / lv[i]) for i in range(len(lv) - 1)]
        lv2 = [v * x for v, x in zip(lv, g)]
        steps1 = [math.log(lv2[i + 1] / lv2[i]) for i in range(len(lv2) - 1)]

        def sd(st):
            if not st:
                return 0.0
            m = sum(st) / len(st)
            return math.sqrt(sum((q - m) ** 2 for q in st) / len(st))
        rows.append(("band %d" % (k + 1), "rows %.0f-%.0f%% up from the bottom, depth %.2f-%.2f: level jitter %.2f%% -> "
                     "%.2f%%; typical correction %.1f%%, largest %.1f%%%s." % (
                         100 * edges[k], 100 * edges[k + 1], wins[k][0], wins[k][1], 100 * sd(steps0), 100 * sd(steps1),
                         100 * median([abs(x - 1) for x in g]), 100 * max(abs(x - 1) for x in g),
                         (", %d frame%s at the cap" % (sum(1 for x in g if abs(abs(x - 1) - cap) < 1e-9),
                                                         "" if sum(1 for x in g if abs(abs(x - 1) - cap) < 1e-9) == 1 else "s"))
                         if any(abs(abs(x - 1) - cap) < 1e-9 for x in g) else "")))
    if not keep:
        return rows, 0, None
    # Unused bands collapse to the last used edge.
    ne = [edges[0]]
    for k in range(nb):
        ne.append(edges[k + 1])
    while len(ne) < 5:
        ne.append(ne[-1])

    def write():
        for i in range(5):
            n["band_e%d" % i].setValue(round(ne[i], 5))
        for k in range(4):
            if k < nb and k in keep:
                n["band%d_lo" % (k + 1)].setValue(round(wins[k][0], 4))
                n["band%d_hi" % (k + 1)].setValue(round(wins[k][1], 4))
                _key_linear(n["band%d_gain" % (k + 1)], list(zip(frames, gains_all[keep.index(k)])))
            else:
                n["band%d_lo" % (k + 1)].setValue(0)
                n["band%d_hi" % (k + 1)].setValue(0)
        n["band_on"].setValue(True)
    return rows, len(keep), write


def _mean_abs_step(v):
    s = [abs(v[i + 1] / v[i] - 1) for i in range(len(v) - 1)]
    return sum(s) / len(s) if s else 0.0


def _max_abs_step(v):
    s = [abs(v[i + 1] / v[i] - 1) for i in range(len(v) - 1)]
    return max(s) if s else 0.0
