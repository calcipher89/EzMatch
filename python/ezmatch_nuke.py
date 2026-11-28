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
import os
import re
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
    if not getattr(nuke, "GUI", True):
        _render_once(node)
    smp = node.sample
    for row in range(h):
        y = h - row - 0.5
        for x in range(w):
            xx = x + 0.5
            px.append((smp("red", xx, y), smp("green", xx, y), smp("blue", xx, y)))
    return Image(w, h, px)


def _render_once(node):
    """Terminal Nuke only: after a knob upstream changes, some nodes (Blur, Multiply) answer
    sample() from a stale tree ("request() not called") with black. Rendering the proxy once
    through a throwaway Write refreshes it. The GUI doesn't need this."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "ezmatch_refresh.exr").replace("\\", "/")
    w = None
    try:
        w = nuke.nodes.Write(file=path, file_type="exr", channels="rgb")
        w.setInput(0, node)
        f = int(nuke.frame())
        nuke.execute(w, f, f)
    except Exception:
        pass
    finally:
        if w is not None:
            nuke.delete(w)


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
    """Skyline rows on the comp from its depth: in each proxy column, the top of the land that
    reaches up from the frame bottom (depth above 0 and below 'sky depth'; gaps of up to 2 rows
    are bridged). Scanning up from the bottom, cloud in the sky with its own depth (EzCloudGen
    writes it into depth.Z) is never taken for land; where the comp has a cloud alpha
    ('cloud alpha', EzCloudGen's cloud.alpha), cloud over 0.5 in front of a peak ends the land too.
    None when the comp has no depth, or its depth has no land at the bottom of the frame."""
    c = n.node("comp")
    chans = c.channels()
    chan = n["depth_channel"].value()
    if chan not in chans:
        return None
    ca = n["cloud_alpha"].value() if n.knob("cloud_alpha") is not None else ""
    ca = ca if ca and ca in chans else None
    W, H = _full_size(n)
    sky_depth = n["sky_depth"].value()
    rows, bare = [], 0
    for x in range(img.w):
        X = (x + 0.5) / img.w * W
        top, gap = None, 0
        for row in range(img.h - 1, -1, -1):
            Y = (1.0 - (row + 0.5) / img.h) * H
            d = c.sample(chan, X, Y)
            land = 0.0 < d < sky_depth and (ca is None or c.sample(ca, X, Y) < 0.5)
            if land:
                top, gap = row, 0
            elif top is None:
                break           # no land at the frame bottom in this column
            else:
                gap += 1
                if gap > 2:
                    break
        rows.append(float(top) if top is not None else img.h - 1.0)
        bare += top is None
    if bare > 0.5 * img.w:
        # Most columns have no land at the frame bottom: the depth holds no land (EzCloudGen's
        # depth out carries only its clouds unless the bg depth is copied back). Use the picture.
        return None
    return rows


def _lines_disagree(a, b, h, w):
    """Two (left, right) skyline fits more than 5% of the height or 2 degrees of tilt apart."""
    if max(abs(a[0] - b[0]), abs(a[1] - b[1])) > 0.05 * h:
        return True
    tilt = lambda l: math.degrees(math.atan2(l[1] - l[0], float(w)))
    return abs(tilt(a) - tilt(b)) > 2.0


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
                    pic = (left, right)
                    left, right = fit_line(rows)
                    conf, how = 1.0, "depth"
                    if _lines_disagree((left, right), pic, img.h, img.w):
                        # Depth and picture tell different horizons: cloud depth, fog, a depth
                        # pass that isn't terrain. Say so instead of claiming it.
                        conf, how = 0.3, "depth (the picture disagrees)"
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
        if r.get("warning"):
            out.append("<tr><td colspan=5><b>%s</b></td></tr>" % r["fix"])
            continue
        out.append("<tr><td>%s</td><td>%.3g</td><td>%.3g</td><td><b>%s</b></td><td>%s</td></tr>"
                   % (r["key"], r["yours"], r["ref"], r["verdict"], r["fix"]))
    out.append("</table>")
    return "".join(out)


def _tool_state(n):
    """What the readout's hints depend on: EzSunGlow's core and bloom (a size slider does
    nothing while its strength is 0)."""
    try:
        g = find_tool(n, "glow")[0]
        return {"glow_core": g["core"].value(), "glow_bloom": g["bloom"].value()}
    except Exception:
        return {}


def _deck_below_camera(n):
    """A warning line when EzCloudGen's layer 1 is on with its base under the camera (an aerial
    camera then sees no cloud in its sky, only a strip of tops along the horizon), else None."""
    try:
        h = find_tool(n, "clouds")[0]
        api = _api(h)
        if not h["l1_enable"].value() or api is None or "camera_height" not in api:
            return None
        cam, base = api["camera_height"](h), h["l1_base"].value()
    except Exception:
        return None
    if base >= cam:
        return None
    return ("Clouds: EzCloudGen's layer 1 base (%.0f m) is under the camera (%.0f m), so its clouds show only "
            "as a strip along the horizon. For cloud in the sky pick starting look 'Aerial Day' (or raise "
            "'base' above the camera), then match all." % (base, cam))


def measure():
    """Measures the reference and the comp in matching zones and lists the biggest differences."""
    n = _group()
    t0 = time.time()
    with n:
        res = {REF: {"desc": _ref_desc(n)}}
        img = read_proxy(n, COMP)
        sky, sun = handles(n, COMP, img)
        res[COMP] = analyse(img, bands(n), sky=sky, sun=sun)
        t_read = time.time() - t0
        rows = compare(res[REF]["desc"], res[COMP]["desc"], state=_tool_state(n))
    deck = _deck_below_camera(n)
    if deck:
        rows = [r for r in rows if not (r.get("warning") and r["key"] == "clouds")]
        rows.insert(0, {"key": "clouds", "ref": None, "yours": None, "miss": 99.0, "verdict": "deck under the camera",
                        "fix": deck, "warning": True})
    n["readout"].setValue(_html(rows, int(n["readout_rows"].value())))
    n["last_measure"].setValue(json.dumps({"ref": res[REF]["desc"], "comp": res[COMP]["desc"]}, default=str))
    misses = len([r for r in rows if r["verdict"] not in ("ok", "not compared", "info")])
    n["status"].setValue("%d zones off, measured in %.1f s" % (misses, time.time() - t0))
    print("EzMatch measure: read both proxies + analysed in %.2f s; %d misses" % (t_read, misses))
    print(format_rows(rows, 20))


def _saved_look(n):
    """The loaded look when 'target' is Saved look, else None."""
    if n.knob("target") is None or n["target"].value() != "Saved look":
        return None
    text = n["look_target"].value() if n.knob("look_target") is not None else ""
    if not text:
        raise ValueError("'target' is Saved look but no look is loaded: pick one and press load look.")
    return look_unpack(text)


def _ref_desc(n):
    """What the comp is matched to: the loaded look's numbers, or the reference input measured
    through its handles."""
    look = _saved_look(n)
    if look is not None:
        return look["target"]
    img = read_proxy(n, REF)
    sky, sun = handles(n, REF, img)
    return analyse(img, bands(n), sky=sky, sun=sun)["desc"]


def knob_changed():
    n, k = nuke.thisNode(), nuke.thisKnob()
    if k.name() not in ("edit_regions", "showPanel"):
        return
    ref = n["edit_regions"].value() == "Reference"
    for name in ("horizon_l", "horizon_r", "sun", "sun_in_frame"):
        n["ref_" + name].setVisible(ref)
        n["comp_" + name].setVisible(not ref)


# ---- Match: move another ezTool's Easy sliders until its zones match --------------------------
def _upstream_all(start):
    """Every node at or above start (through every input), nearest first."""
    seen, todo, out = set(), [start], []
    while todo:
        node = todo.pop(0)
        if node is None or node.fullName() in seen:
            continue
        seen.add(node.fullName())
        out.append(node)
        todo.extend(node.input(i) for i in range(node.inputs()))
    return out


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


# What each match button drives: the tool's name, how to find it, its sliders and the zones.
# 'names' is the knob on EzMatch that can name the node(s); several names (comma or space)
# drive several nodes with the same values, the first one leading.
TOOLS = {
    "haze": {"tool": "EzDepthHaze", "names": "haze_node", "marker": ("easy_haze", "easy_fog"),
             "sliders": lambda: HAZE_SLIDERS, "keys": lambda: HAZE_RESIDUALS, "zones": "haze zones",
             "words": {"easy_haze": "haze", "easy_exposure": "exposure", "easy_warmth": "warmth", "easy_glow": "glow"}},
    "sky": {"tool": "EzAtmosScatter", "names": "atmos_node", "marker": ("easy_halo", "aureole"),
            "sliders": lambda: SKY_SLIDERS, "keys": lambda: SKY_RESIDUALS, "zones": "sky zones",
            # Exposure and warmth first, on the side away from the sun (no glow, little cloud):
            # left to the six sliders together they took up what the haze, clouds and glow owe.
            "prior": SKY_PRIOR, "first": SKY_FIRST,
            "words": {"easy_exposure": "exposure", "easy_sky": "sky", "easy_haze": "haze", "easy_warmth": "warmth",
                      "easy_glow": "glow size", "easy_halo": "halo"}},
    "glow": {"tool": "EzSunGlow", "names": "sunglow_node", "marker": ("bloom_size", "core_size"),
             "sliders": lambda: GLOW_SLIDERS, "keys": lambda: GLOW_RESIDUALS, "zones": "sun and glow",
             "words": {"core": "sun core", "core_size": "core size", "bloom": "bloom", "bloom_size": "bloom size"}},
    "clouds": {"tool": "EzCloudGen", "names": "clouds_node", "marker": ("easy_cover", "easy_layer"),
               "sliders": lambda: CLOUD_SLIDERS, "keys": lambda: CLOUD_RESIDUALS, "zones": "clouds",
               # Underside and lit look alike from a backlit camera: a firmer pull toward the
               # start shares the move between them instead of running one to its end.
               "prior": CLOUD_PRIOR, "first": CLOUD_FIRST,
               "words": {"easy_cover": "cover", "easy_softness": "softness", "easy_underside": "underside",
                         "easy_lit": "lit"}},
}
TITLES = {"haze": "haze", "sky": "sky", "glow": "sun glow", "clouds": "clouds"}


def _is(kind):
    marks = TOOLS[kind]["marker"]
    return lambda x: all(x.knob(k) is not None for k in marks)


def find_tool(n, kind):
    """The node(s) a match drives: those named on EzMatch, else the nearest above comp."""
    t = TOOLS[kind]
    names = [v for v in n[t["names"]].value().replace(",", " ").split() if v] if n.knob(t["names"]) else []
    if names:
        out = []
        for name in names:
            h = nuke.toNode(name)
            if h is None or not _is(kind)(h):
                raise ValueError("'%s' names %r, which isn't an %s in this script." % (t["names"].replace("_", " "), name, t["tool"]))
            out.append(h)
        return out
    h = _upstream(n.input(0), _is(kind))
    if h is None:
        raise ValueError("No %s found above the comp input. Plug the comp through one, or type its name in '%s'."
                         % (t["tool"], t["names"].replace("_", " ")))
    return [h]


def find_haze(n):
    return find_tool(n, "haze")[0]


def _api(h):
    """The tool's own stored code (EzDepthHaze, EzAtmosScatter), or None (EzSunGlow: its Easy
    knobs are the look itself)."""
    if h.knob("tool_code") is None:
        return None
    import base64
    d = {}
    exec(base64.b64decode(h["tool_code"].value()).decode(), d)
    return d


_haze_api = _api


class _Quiet(object):
    """While EzMatch sets sliders, the tools' own knobChanged leaves them alone."""

    FLAGS = ("_ezhaze_busy", "_ezatmos_busy", "_ezcloudgen_busy")

    def __enter__(self):
        self.was = [getattr(nuke, f, False) for f in self.FLAGS]
        for f in self.FLAGS:
            setattr(nuke, f, True)

    def __exit__(self, *a):
        for f, v in zip(self.FLAGS, self.was):
            setattr(nuke, f, v)


def _set(nodes, apis, values):
    with _Quiet():
        for h in nodes:
            for k, v in values.items():
                h[k].setValue(v)
    for h, api in zip(nodes, apis):
        if api is not None:
            api["apply_easy"](h)


def _undo_list(n):
    """The undo snapshots, oldest first (an older node kept a single one)."""
    try:
        snap = json.loads(n["match_undo"].value() or "[]")
    except ValueError:
        snap = []
    return [snap] if isinstance(snap, dict) else snap


def _log(n, kind, entry):
    """Keeps what each match did (the latest per kind), for a saved look's card."""
    if n.knob("match_log") is None:
        return
    try:
        d = json.loads(n["match_log"].value() or "{}")
    except ValueError:
        d = {}
    d[kind] = entry
    n["match_log"].setValue(json.dumps(_json_safe(d)))


def _jac_store(n, kind, jac=None, read=False):
    """The last match's Jacobian per kind (hidden match_jac), so a second pass needn't measure it."""
    if n.knob("match_jac") is None:
        return None
    try:
        d = json.loads(n["match_jac"].value() or "{}")
    except ValueError:
        d = {}
    if read:
        return d.get(kind)
    d[kind] = jac
    n["match_jac"].setValue(json.dumps(_json_safe(d)))
    return None


def _budget(n):
    try:
        return max(5.0, float(n["match_budget"].value())) if n.knob("match_budget") is not None else 30.0
    except (TypeError, ValueError):
        return 30.0


def _has_glow(n):
    try:
        return bool(find_tool(n, "glow"))
    except ValueError:
        return False


def _why_words(why, t):
    """The solver's reason for stopping, in words."""
    why = why or ""
    if why == "no keys":
        return "none of its zones could be compared (hidden by cloud, or the sun out of frame)"
    if why == "no response":
        return "moving them changes none of its zones"
    if why.startswith("at a limit") or "; at a limit" in why:
        names = why.split("at a limit: ", 1)[1].split(", ")
        return "it wants %s past the end of the slider" % ", ".join(t["words"].get(x, x) for x in names)
    return {"budget": "the time per match ran out", "stall": "the last tries brought no real gain",
            "no better step": "no step it tried was better", "renders": "it used all its renders",
            "converged": "it is as close as these sliders get"}.get(why, why or "no gain")


_LAST = {}   # each kind's typical miss after its last match (match all's second pass reads it)
_MOVED = {}  # whether each kind's last match moved its sliders (kept a step)


# Sky-only matches (sky rest, glow) reading the comp with EzCloudGen off: off. With the clouds off a
# sunset comp's sky can blow out to white where the deck held it down, so its sky no longer
# compares with a reference that has the deck (NukeX acceptance 1: draft truth miss 0.19-0.21).
CLOUDS_OFF_FOR_SKY = False


def _match(kind, quiet=False, chain=False, second=False, stage=None):
    """Moves one tool's Easy sliders together until its zones match the reference (or the loaded
    look). Each try re-renders the comp, within 'time per match'; Esc cancels. 'undo match' puts
    them back. quiet: no message box, the summary is returned. chain: keep earlier undo snapshots
    (match all), so 'undo match' puts every match back. second: a second pass (no first stage,
    the last Jacobian when the sliders haven't moved far). stage (match all's steps): 'parts'
    [(kind, slider names)] to solve several tools' sliders together (named "<kind>.<slider>"),
    'names' (this tool's sliders to move), 'keys', 'hold', 'prior', 'max_renders', 'first',
    'no_cloud' (read the comp with its EzCloudGen off), 'label' (the name it logs under)."""
    stage = stage or {}
    label = stage.get("label", kind)
    title = "EzMatch: match " + TITLES.get(label, label)
    n = _group()
    multi = "parts" in stage
    parts = stage["parts"] if multi else [(kind, stage.get("names"))]
    groups, skipped = [], []
    try:
        look = _saved_look(n)
        for pk, pnames in parts:
            try:
                nodes = find_tool(n, pk)
            except ValueError as e:
                if not multi:
                    raise
                skipped.append(str(e))
                continue
            table = TOOLS[pk]["sliders"]()
            sl = [s_ for s_ in table if pnames is None or s_[0] in pnames]
            groups.append({"kind": pk, "prefix": pk + "." if multi else "", "nodes": nodes,
                           "apis": [_api(h) for h in nodes], "sliders": sl})
        if not groups:
            raise ValueError("; ".join(skipped) or "nothing to match")
    except ValueError as e:
        if quiet:
            return "skipped: " + str(e)
        nuke.message(title + "\n\n" + str(e))
        return None
    if kind == "clouds" and look is not None:
        cc = look["target"].get("cloud cover")
        if cc is None or cc != cc:
            msg = "skipped: the look's sky was too grey to read clouds."
            if not quiet:
                nuke.message(title + "\n\n" + msg)
            return msg
    t = TOOLS[groups[0]["kind"]] if not multi else {
        "zones": "sky and haze zones", "words": {}, "keys": lambda: BASE_RESIDUALS}
    sliders = [(g["prefix"] + s_[0],) + tuple(s_[1:]) for g in groups for s_ in g["sliders"]]
    words = {}
    for g in groups:
        for k_, w_ in TOOLS[g["kind"]]["words"].items():
            words[g["prefix"] + k_] = ((TITLES[g["kind"]] + " ") if multi else "") + w_
    by_prefix = dict((g["prefix"], g) for g in groups)

    def split(name):
        if not multi:
            return groups[0], name
        pre, _, k_ = name.partition(".")
        return by_prefix[pre + "."], k_

    for g in groups:
        for h, api in zip(g["nodes"], g["apis"]):
            if api is not None and h.knob("easy_base") is not None and not h["easy_base"].value():
                # Easy hasn't been used on this node: today's knobs become its starting point.
                api["rebase"](h)
    lead = groups[0]["nodes"][0]
    # EzCloudGen: draft quality at Quarter resolution while it tries, put back after.
    hooks = [(h, api) for g in groups for h, api in zip(g["nodes"], g["apis"])
             if api is not None and "match_begin" in api]
    # Every other tool in the comp chain with a draft hook drafts too: EzCloudGen lit by the
    # atmos re-renders on every sky try, and at full quality it was most of each try's time.
    # The match ends with one full-quality measure.
    driven = set(h.fullName() for g in groups for h in g["nodes"])
    for h in _upstream_all(n.input(0)):
        if h.fullName() not in driven and h.knob("tool_code") is not None:
            api = _api(h)
            if api is not None and "match_begin" in api:
                hooks.append((h, api))
    # Clouds off while a sky-only match tries: its keys are all clear sky, and the clouds were
    # half of each try's time.
    off = []
    if stage.get("no_cloud") and CLOUDS_OFF_FOR_SKY:
        try:
            off = [h for h in find_tool(n, "clouds") if h.knob("disable") is not None and not h["disable"].value()]
        except ValueError:
            off = []
    if off:
        hooks = [(h, api) for h, api in hooks if h not in off]
    snapshots = [dict((s_[0], g["nodes"][0][s_[0]].value()) for s_ in g["sliders"]) for g in groups]
    undo_list = _undo_list(n) if chain else []
    for g, snap in zip(groups, snapshots):
        undo_list.append({"nodes": [h.fullName() for h in g["nodes"]], "sliders": snap})
    n["match_undo"].setValue(json.dumps(undo_list))

    def put_back():
        for g, snap in zip(groups, snapshots):
            _set(g["nodes"], g["apis"], snap)

    def set_values(values):
        per = {}
        for k_, v in values.items():
            g, name = split(k_)
            per.setdefault(g["prefix"], {})[name] = v
        for pre, vals in per.items():
            g = by_prefix[pre] if multi else groups[0]
            _set(g["nodes"], g["apis"], vals)

    def get(k_):
        g, name = split(k_)
        return g["nodes"][0][name].value()

    t0 = time.time()
    budget = _budget(n)
    if stage.get("budget") is not None:
        budget = stage["budget"]   # match all's share of its run budget
    try_time = [None]   # the first try's time: the reads after the search cost about two more
    task = nuke.ProgressTask(title) if nuke.GUI else None
    count = [0]
    corr = [None]

    class Cancelled(Exception):
        pass

    def read_desc():
        cimg = read_proxy(n, COMP)
        csky, csun = handles(n, COMP, cimg)
        return analyse(cimg, bands(n), sky=csky, sun=csun, detail=False, no_cloud=bool(off))["desc"]

    with n:
        ref = _ref_desc(n)
        keys = list(stage.get("keys") or t["keys"]())
        if multi:
            # Keys the reference shows, read against the anchor zone it would share (the first
            # of ANCHOR_ZONES it shows: 'horizon away' when a deck hides the low sky).
            if "sky." in by_prefix and base_sky_keys(ref) is None:
                # Too little clear sky (cloud hides it): without the sky to tell them apart, the
                # haze alone would take the blame for a whiter sky (haze 3+ on a cloud deck). The
                # base is skipped; match all then runs sky and haze one after the other, as before.
                return "skipped: the sky is hidden (cloud), sky and haze are matched one after the other"
        full = None
        try:
            for h in off:
                h["disable"].setValue(True)
            # Draft reads a few percent off full quality (thinner clouds, softer glow). The comp
            # is read once at full quality and once in draft at the same settings; every try's
            # numbers are scaled by that ratio, so the match aims at what full quality will show.
            full = read_desc() if hooks else None

            def set_and_measure(values):
                if task is not None:
                    if task.isCancelled():
                        raise Cancelled()
                    task.setMessage("try %d" % (count[0] + 1))
                    task.setProgress(min(95, int(95 * (time.time() - t0) / budget)))
                if values:
                    set_values(values)
                count[0] += 1
                t_try = time.time()
                d = read_desc()
                if try_time[0] is None:
                    try_time[0] = time.time() - t_try
                    _TRY_TIME[0] = try_time[0]
                if count[0] == 1 and nuke.GUI:
                    took = time.time() - t_try
                    if took > 10 and not nuke.ask(
                            "Each try takes about %.0f s (is Blink running on the CPU?), so this match could take "
                            "%d minutes. Go on?" % (took, int(took * 20 / 60) + 1)):
                        raise Cancelled()
                if full is not None:
                    if corr[0] is None:
                        corr[0] = draft_ratio(full, d)
                    d = correct_draft(d, corr[0])
                return d

            undo = nuke.Undo()
            undo.begin(title)
            for h, api in hooks:
                api["match_begin"](h)
            prior = stage.get("prior") or t.get("prior", (0.004, None))
            hold = stage.get("hold")
            if hold is None:
                hold = ("easy_glow", "easy_halo") if kind == "sky" and _has_glow(n) else ()
            try:
                rows, _, sm = solve_staged(ref, sliders, keys, get, set_and_measure,
                                           first=() if second else stage.get("first", t.get("first", ())),
                                           max_renders=stage.get("max_renders", 8 if second else 20),
                                           prior=prior[0], prior_end=prior[1], hold=hold,
                                           jac=_jac_store(n, label, read=True) if second else None,
                                           stop=lambda: time.time() - t0 + 2 * (try_time[0] or 0.0) > budget,
                                           settled=SETTLED, min_keys=stage.get("min_keys", 1),
                                           guard_keys=stage.get("guard"),
                                           log=lambda s_: print("EzMatch " + s_))
            except Cancelled:
                rows = None
                put_back()
            finally:
                for h, api in hooks:
                    api["match_end"](h)
                undo.end()
                if task is not None:
                    del task
        finally:
            for h in off:
                h["disable"].setValue(False)
    if rows is None:
        n["status"].setValue("%s cancelled: sliders put back" % title[9:])
        return "cancelled: sliders put back"
    _jac_store(n, label, sm.get("jac"))
    tw = dict(t, words=words)
    lines = ["%-16s %6.2f -> %6.2f" % (words.get(k_, k_), a_, b_) for k_, a_, b_ in rows]
    before, after = sm["rms before"], sm["rms after"]
    if sm.get("why") in ("settled", "too few keys"):
        kept = False
        verdict = ("Already matched (typical miss %.0f%%, every zone within 10%%): left as it is." % (100 * before)
                   if sm["why"] == "settled" else
                   "Skipped: %s." % (stage.get("few_keys") or "too few of its zones can be compared"))
    else:
        kept = worth_keeping(sm)
        if not kept:
            # Not worth it: put the look back as it was.
            put_back()
            verdict = ("These sliders can't bring the %s closer (typical miss %.0f%%): %s. The difference is "
                       "probably another node or the scene: see the readout."
                       % (t["zones"], 100 * before, _why_words(sm.get("why"), tw)))
        else:
            worst = sorted(zip(sm["keys"], sm["after"]), key=lambda kv: -abs(kv[1]))[:3]
            verdict = "Typical miss in the %s: %.0f%% -> %.0f%%." % (t["zones"], 100 * before, 100 * after)
            if after > 0.05:
                verdict += ("\nStill off: " + ", ".join("%s %+.0f%%" % (k_, 100 * (math.exp(v) - 1)) for k_, v in worst) +
                            ".\nThe rest is probably outside these sliders.")
        if kept and after > 0.05 and sm.get("why") not in (None, "converged", "budget"):
            verdict += "\nStopped: %s." % _why_words(sm.get("why"), tw)
        if sm.get("budget"):
            verdict += "\nStopped by 'time per match' (%.0f s): raise it to let the match go further." % budget
    if sm.get("lost"):
        verdict += "\nNo longer compared (cloud or clipping hides them now): %s." % ", ".join(sm["lost"])
    if skipped and multi:
        verdict += "\n" + "; ".join(skipped) + "."
    if off:
        verdict += "\nTried with the clouds off (its zones are clear sky)."
    nodes = groups[0]["nodes"]
    who = (" + ".join(g["nodes"][0].name() for g in groups) if multi else
           lead.name() + (" (%s)" % lead["easy_layer"].value() if kind == "clouds" else "") +
           (" (+%d more)" % (len(nodes) - 1) if len(nodes) > 1 else ""))
    took = time.time() - t0
    msg = ("%s: %d renders in %.0f s (%.1f s a try)\n\n" % (who, count[0], took, took / max(count[0], 1)) +
           "\n".join(lines) + "\n\n" + verdict + "\n\n'undo match' puts the sliders back.")
    _log(n, label, {"before": before, "after": after if kept else before, "node": lead.name(), "why": sm.get("why"),
                    "rows": [[k_, a_, b_] for k_, a_, b_ in rows] if kept else [],
                    "renders": count[0], "seconds": took, "budget": budget, "pass": 2 if second else 1, "clouds off": bool(off),
                    "left": [k_ for k_, v in sorted(zip(sm["keys"], sm["after"]), key=lambda kv: -abs(kv[1] or 0))[:3]
                             if v is not None and abs(v) > 0.1]})
    _LAST[label] = after if kept else before
    _MOVED[label] = bool(kept) and any(abs((b_ or 0) - (a_ or 0)) > 1e-6 for _, a_, b_ in rows)
    measure()
    n["status"].setValue("%s on %s: miss %.0f%% -> %.0f%%" % (title[9:], lead.name(), 100 * before, 100 * min(after, before)))
    if quiet:
        return msg
    nuke.message(title + "\n\n" + msg)
    return msg


def match_haze():
    _match("haze")


def match_sky():
    _match("sky")


def match_glow():
    _match("glow")


def match_clouds():
    _match("clouds")


def undo_match():
    """Puts the sliders the last match (or every match of 'match all') moved back, last first."""
    n = _group()
    done = []
    for snap in reversed(_undo_list(n)):
        names = snap.get("nodes") or ([snap["node"]] if snap.get("node") else [])
        nodes = [h for h in (nuke.toNode(x) for x in names) if h is not None]
        if nodes:
            _set(nodes, [_api(h) for h in nodes], snap["sliders"])
            done.append(nodes[0].name())
    if not done:
        nuke.message("EzMatch: nothing to undo.")
        return
    n["match_undo"].setValue("")
    measure()
    n["status"].setValue("sliders on %s put back" % ", ".join(reversed(done)))


# ---- Match all, and looks -----------------------------------------------------------------
MATCH_ORDER = ("sky", "haze", "clouds", "glow")


def _all_steps():
    """Match all's steps: (label, kind, stage)."""
    sky_names = [s_[0] for s_ in SKY_SLIDERS]
    haze_names = [s_[0] for s_ in HAZE_SLIDERS]
    return [
        # Sky and haze together first: the haze veils the sky and the sky lights the haze.
        # Match all matches the picture, not the settings: a slider the picture can't pin stays
        # near where it was (the haze amount in the base, the clouds' shape sliders), and no step
        # may hide sky the reference shows.
        ("base", "base", {"parts": list(BASE_PARTS), "keys": BASE_RESIDUALS, "prior": BASE_PRIOR,
                          "max_renders": 12, "first": (), "label": "base", "hold": ("haze.easy_haze",),
                          "guard": SKY_RESIDUALS}),
        ("clouds", "clouds", {"max_renders": 16, "hold": ("easy_softness", "easy_underside", "easy_lit"),
                              "prior": CLOUD_PRIOR, "guard": SKY_RESIDUALS}),
        # The rest of each, with the base's sliders held firm.
        ("sky", "sky", {"names": sky_names, "hold": ("easy_exposure", "easy_warmth"), "prior": SKY_PRIOR,
                        "max_renders": 10, "first": (), "no_cloud": True}),
        ("haze", "haze", {"names": haze_names, "hold": ("easy_haze", "easy_warmth"), "prior": SKY_PRIOR,
                          "max_renders": 8, "first": ()}),
        ("glow", "glow", {"max_renders": 10, "no_cloud": True, "min_keys": 3,
                          "few_keys": "the sky round the sun is hidden"}),
    ]


TITLES["base"] = "sky and haze together"


RUN_BUDGET = 165.0   # match all's whole run, seconds (its limit is 3 minutes)
_TRY_TIME = [None]   # the last try's render + read time, for match all's run budget


def _picture_miss(n, kinds=("sky", "haze", "clouds", "glow")):
    """Typical miss of the comp against the reference (or loaded look) over the kinds' keys the
    reference shows; a key the comp doesn't show counts at LOST_KEY. None when there's nothing."""
    try:
        ref = _ref_desc(n)
        with n:
            cimg = read_proxy(n, COMP)
            csky, csun = handles(n, COMP, cimg)
            comp = analyse(cimg, bands(n), sky=csky, sun=csun, detail=False)["desc"]
    except Exception:
        return None
    keys = []
    for kind in kinds:
        for k_ in TOOLS[kind]["keys"]():
            if k_ not in keys:
                keys.append(k_)
    shown = [v for v in residuals(ref, ref, keys)]
    got = residuals(ref, comp, keys)
    e = [(g if g is not None else LOST_KEY) for s_, g in zip(shown, got) if s_ is not None]
    return (sum(x * x for x in e) / len(e)) ** 0.5 if e else None


SKY_GUARD = True     # match all keeps the sky where it started (planner r17)
SKY_KEEP = 0.01      # a step may raise the sky's typical miss by this much before its sky sliders go back
SKY_GUARDED = ("base", "sky")


def _sky_state(n):
    """The sky tool's nodes, their stored code, and their Easy slider values (None without one)."""
    try:
        nodes = find_tool(n, "sky")
    except Exception:
        return None
    return nodes, [_api(h) for h in nodes], dict((s_[0], nodes[0][s_[0]].value()) for s_ in SKY_SLIDERS)


def _sky_guard(n, label, before, start_sky):
    """After a step that moved the sky: if the sky's typical miss is now over the run's start by
    more than SKY_KEEP, put the sky tool's sliders back to before the step (the other tools' stay).
    Returns a report line, or None."""
    if not SKY_GUARD or before is None or start_sky is None:
        return None
    now = _picture_miss(n, ("sky",))
    if now is None or now <= start_sky + SKY_KEEP:
        return None
    nodes, apis, vals = before
    _set(nodes, apis, vals)
    return ("match %s: kept the sky where it was (this step would have cost it %.0f points: %.0f%% -> %.0f%%)"
            % (TITLES.get(label, label), 100 * (now - start_sky), 100 * start_sky, 100 * now))


def match_all():
    """Sky and haze together (their exposure and warmth, and the haze amount), then clouds, the
    rest of the sky, the rest of the haze and the sun glow, skipping tools that aren't there;
    then sky and haze together again (a short pass) where sky or haze still miss by over 5%.
    'undo match' puts all of them back."""
    n = _group()
    n["match_undo"].setValue("")
    _LAST.clear()
    _MOVED.clear()
    t0 = time.time()
    out = []
    stopped = False
    base_skipped = False
    start_miss = _picture_miss(n)
    start_sky = _picture_miss(n, ("sky",)) if SKY_GUARD else None
    base_reverted = False

    def present(kind):
        kinds = [p_[0] for p_ in BASE_PARTS] if kind == "base" else [kind]
        found = 0
        for k_ in kinds:
            try:
                find_tool(n, k_)
                found += 1
            except Exception:
                pass
        return found > 0
    # Only the steps whose tools are there share the run budget (the rest report themselves).
    steps = _all_steps()
    live = [present(k_) for _, k_, _ in steps]
    for i_, (label, kind, stage) in enumerate(steps):
        # One run budget: each step gets its share of what's left (or 'time per match' if less),
        # and a step with too little time for its probes and a step is skipped.
        left = RUN_BUDGET - (time.time() - t0)
        share = left / float(max(1, sum(live[i_:])))
        n_sl = len(stage.get("names") or []) or sum(len(p_[1]) for p_ in stage.get("parts", [])) or 4
        per_try = _TRY_TIME[0] or 4.0
        least = (n_sl + 3) * per_try   # start, a probe per slider, one step, the final read
        if live[i_] and share < least:
            out.append("match %s: skipped, no time left" % TITLES.get(label, label))
            continue
        # 'time per match', or the least a step needs on a slow scene if the run has it to give
        stage = dict(stage, budget=max(min(_budget(n), share), least))
        if base_skipped and stage.get("hold"):
            # No base stage: the sky and haze rest steps move every slider (the 0.6 order).
            # (0.10.0 held the sky's haze and gave the sky 16 renders here: 58-62 s steps that
            # ended neutral on the demo deck; planner r11 put back the 0.9.0 lines.)
            stage = dict((k_, v_) for k_, v_ in stage.items() if k_ not in ("hold", "prior", "first"))
        elif base_reverted and label == "haze":
            # The base's sky part went back: the haze rest moves every haze slider.
            stage = dict((k_, v_) for k_, v_ in stage.items() if k_ not in ("hold", "prior", "first"))
        before = _sky_state(n) if label in SKY_GUARDED and start_sky is not None else None
        res = _match(kind if kind != "base" else "sky", quiet=True, chain=True, stage=stage)
        if label == "base" and res and res.startswith("skipped"):
            base_skipped = True
        out.append("match %s: %s" % (TITLES.get(label, label), res if res else "skipped"))
        if res and res.startswith("cancelled"):
            stopped = True
            break
        line = _sky_guard(n, label, before, start_sky) if res and not res.startswith("skipped") else None
        if line:
            out.append(line)
            if label == "base":
                base_reverted = True
    # Each tool moves the others' zones a little: a second, short pass on sky and haze together,
    # only where the base moved something, still misses, and there's time (0.10.0's second
    # passes cost ~45 s and ended where they started).
    if not stopped and not base_skipped and not base_reverted and _MOVED.get("base") and time.time() - t0 < 120 and \
            max(_LAST.get("sky") or 0.0, _LAST.get("haze") or 0.0, _LAST.get("base") or 0.0) > 0.05:
        label, kind, stage = _all_steps()[0]
        before = _sky_state(n) if start_sky is not None else None
        res = _match("sky", quiet=True, chain=True, second=True, stage=dict(stage, max_renders=6))
        out.append("match %s, second pass: %s" % (TITLES["base"], res))
        line = _sky_guard(n, "base", before, start_sky) if res and not res.startswith("skipped") else None
        if line:
            out.append(line)
    # The whole run: the picture's numbers get closer, or every slider goes back.
    if not stopped and start_miss is not None:
        end_miss = _picture_miss(n)
        if end_miss is not None and end_miss >= start_miss:
            undo_match()
            out.append("The picture didn't get closer overall (typical miss %.0f%% -> %.0f%%): every slider is "
                       "put back." % (100 * start_miss, 100 * end_miss))
        elif end_miss is not None:
            out.append("Overall typical miss %.0f%% -> %.0f%%." % (100 * start_miss, 100 * end_miss))
    text = "EzMatch: match all (%.0f s)\n\n" % (time.time() - t0) + "\n\n".join(out)
    nuke.message(text + "\n\n'undo match' puts every slider back.")
    return text


# EzSunGlow's starting looks (its Easy knobs). Aerial Sunset leaves it as it is (match all finds
# the glow from there); Aerial Day turns the sun's core on (planner r19, pass 1's values: on our
# fair-weather render they gave the glow 18% after match all, against 24% with core 0.3 / bloom 0.2).
GLOW_LOOKS = {"Aerial Day": {"core": 0.5, "core_size": 1.5, "bloom": 0.1, "bloom_size": 8.0}}


def start_from_look():
    """'apply starting look': each tool's own starting look (EzAtmosScatter's 'starting look',
    EzDepthHaze's 'look' preset, EzCloudGen's 'starting look' on layer 1), through its stored code, then its Easy sliders centred on it."""
    n = _group()
    name = n["start_look"].value() if n.knob("start_look") is not None else "Aerial Sunset"
    done, missing = [], []
    undo = nuke.Undo()
    undo.begin("EzMatch: starting look")
    try:
        for kind in ("sky", "haze", "clouds", "glow"):
            try:
                nodes = find_tool(n, kind)
            except ValueError as e:
                missing.append(str(e))
                continue
            for h in nodes:
                api = _api(h)
                if kind == "glow":
                    # EzSunGlow's Easy knobs are its look: set them directly (no row: left alone).
                    row = GLOW_LOOKS.get(name)
                    if row is None:
                        continue
                    for k_, v_ in row.items():
                        if h.knob(k_) is not None:
                            h[k_].setValue(v_)
                    done.append(h.name())
                    continue
                if kind in ("sky", "clouds"):
                    if api is None or "apply_look" not in api or h.knob("easy_look") is None:
                        missing.append("%s has no starting looks (%s)." % (
                            h.name(), "EzAtmosScatter 1.3 or later" if kind == "sky" else "EzCloudGen 0.55 or later"))
                        continue
                    h["easy_look"].setValue(name)
                    got = api["apply_look"](h, name)
                    if isinstance(got, str) and "(" in got:
                        # EzAtmosScatter names the role it picked from its wiring.
                        done.append("%s %s" % (h.name(), got[got.index("("):]))
                        continue
                else:
                    if api is None or "apply_look" not in api or name not in h["preset"].values():
                        missing.append("%s has no '%s' look (EzDepthHaze 1.13 or later)." % (h.name(), name))
                        continue
                    h["preset"].setValue(name)
                    api["apply_look"](h)
                done.append(h.name())
    finally:
        undo.end()
    n["match_undo"].setValue("")
    measure()
    text = ("EzMatch: starting look '%s' on %s." % (name, ", ".join(done) or "nothing") +
            ("\n\n" + "\n".join(missing) if missing else "") + "\n\nNow press match all.")
    nuke.message(text)
    return text


def match_look():
    """'match to look': match every tool to the loaded look's numbers (no reference needed)."""
    n = _group()
    if not n["look_target"].value():
        nuke.message("EzMatch: load a look first (pick it in 'looks', press load look).")
        return None
    n["target"].setValue("Saved look")
    return match_all()


LOOK_DIRS = {"User": {"env": "EZLOOKS_USER", "path": "~/.nuke/ezlooks"},
             "Studio": {"env": "EZLOOKS_STUDIO", "path": "[getenv JOB]/ezlooks"}}


def look_dir(n, where):
    """The User or Studio looks folder: its environment variable when set, else the node's
    folder knob, else the default."""
    d = os.environ.get(LOOK_DIRS[where]["env"])
    knob = n.knob(where.lower() + "_looks_dir")
    if not d and knob is not None:
        d = knob.value()
    d = (d or LOOK_DIRS[where]["path"]).strip()
    # $VAR and ${VAR} are environment variables; an unset one stays as $VAR (reported below).
    d = re.sub(r"\$\{?(\w+)\}?", lambda m: os.environ.get(m.group(1), "$" + m.group(1)), d)
    if "[" in d:
        # Tcl, such as [getenv JOB]; its error names an unset variable as $JOB.
        try:
            d = nuke.tcl("subst", d)
        except RuntimeError as e:
            d = str(e)
    return os.path.expanduser(d) if d else ""


def look_dir_problem(d):
    """Why a looks folder can't be used, or None."""
    m = re.search(r"\$\{?(\w+)", d)
    if m:
        return "$%s isn't set in Nuke" % m.group(1)
    if not os.path.isabs(d):
        return "it isn't a full path"
    return None


def _text(k):
    """A multi-line text knob's text (its value() would run Tcl)."""
    return k.getText() if hasattr(k, "getText") else k.value()


def _json_knob(n, k, default):
    try:
        return json.loads(n[k].value() or "null") or default
    except ValueError:
        return default


def list_looks(n):
    """'Built-in: x', 'Node: x', 'User: x', 'Studio: x' for every look there is."""
    names = ["Built-in: " + k for k in sorted(_json_knob(n, "builtin_looks", {}))]
    names += ["Node: " + k for k in sorted(_json_knob(n, "node_looks", {}))]
    for where in ("User", "Studio"):
        d = look_dir(n, where)
        if d and not look_dir_problem(d) and os.path.isdir(d):
            names += ["%s: %s" % (where, f[:-5]) for f in sorted(os.listdir(d)) if f.endswith(".json")]
    return names


def refresh_looks():
    n = _group()
    looks = list_looks(n)
    n["looks"].setValues(looks or ["(no looks)"])
    return looks


def _backup(path):
    """A dated copy of a look file in the folder's .backup subfolder, before it changes."""
    if not os.path.isfile(path):
        return None
    import shutil
    folder = os.path.join(os.path.dirname(path), ".backup")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    name = os.path.splitext(os.path.basename(path))[0]
    stamp = time.strftime("%Y%m%d_%H%M%S")
    copy = os.path.join(folder, "%s_%s.json" % (name, stamp))
    i = 1
    while os.path.exists(copy):
        i += 1
        copy = os.path.join(folder, "%s_%s_%d.json" % (name, stamp, i))
    shutil.copy2(path, copy)
    return copy


def _safe(name):
    return "".join(c if c.isalnum() or c in " _-" else "_" for c in name).strip()


def _folder_for_saving(n, where):
    d = look_dir(n, where)
    if not d:
        raise ValueError("no %s looks folder: set '%s looks folder' or $%s"
                         % (where.lower(), where.lower(), LOOK_DIRS[where]["env"]))
    problem = look_dir_problem(d)
    if problem:
        if problem.startswith("$"):
            raise ValueError("the %s looks folder needs %s. Set '%s looks folder' to a full path, or $%s."
                             % (where.lower(), problem, where.lower(), LOOK_DIRS[where]["env"]))
        raise ValueError("can't save to the %s looks folder '%s': %s" % (where.lower(), d, problem))
    if not os.path.isdir(d):
        try:
            os.makedirs(d)
        except OSError as e:
            raise ValueError("can't create the %s looks folder '%s' (%s)" % (where.lower(), d, e.strerror or e))
    if not os.access(d, os.W_OK):
        raise ValueError("can't write to the %s looks folder '%s'" % (where.lower(), d))
    return d


def _tool_sliders(n):
    """The Easy slider values of every tool the matches drive, by kind."""
    out = {}
    for kind in MATCH_ORDER:
        try:
            nodes = find_tool(n, kind)
        except ValueError:
            continue
        h = nodes[0]
        names = [s_[0] for s_ in TOOLS[kind]["sliders"]()]
        out[kind] = {"tool": TOOLS[kind]["tool"], "node": h.name(),
                     "sliders": dict((k, h[k].value()) for k in names if h.knob(k) is not None)}
        if kind == "clouds" and h.knob("easy_layer") is not None:
            out[kind]["easy_layer"] = h["easy_layer"].value()
    return out


def save_look():
    """Saves the reference's numbers (from the last measure, or the loaded look), the sliders the
    matches set and a card, as a look in the Node, User or Studio looks."""
    n = _group()
    try:
        name = n["look_name"].value().strip()
        if not name:
            raise ValueError("type a look name first")
        look = _saved_look(n)
        if look is not None:
            target = look["target"]
        else:
            last = _json_knob(n, "last_measure", {})
            if not last.get("ref"):
                raise ValueError("press measure first: a look keeps the reference's numbers")
            target = dict((k, float("nan") if v is None else v) for k, v in last["ref"].items())
        matches = _json_knob(n, "match_log", {})
        left = []
        for e in matches.values():
            left += [k for k in e.get("left", []) if k not in left]
        new = look_pack(name, target, notes=_text(n["look_notes"]), tools=_tool_sliders(n),
                        card={"matches": matches, "left": left}, saved=time.strftime("%Y-%m-%d %H:%M"),
                        version=VERSION if "VERSION" in globals() else "")
        where = n["save_to"].value()
        if where == "Node":
            d = _json_knob(n, "node_looks", {})
            d[name] = new
            n["node_looks"].setValue(json.dumps(_json_safe(d)))
            where_text = "this node"
        else:
            path = os.path.join(_folder_for_saving(n, where), _safe(name) + ".json")
            _backup(path)
            with open(path, "w") as f:
                f.write(look_dumps(new))
            where_text = path
    except ValueError as e:
        nuke.message("EzMatch: save look\n\n" + str(e))
        return None
    refresh_looks()
    n["status"].setValue("saved look '%s'" % name)
    return where_text


def _picked(n):
    label = n["looks"].value()
    if ": " not in label:
        raise ValueError("pick a look first (press refresh if the menu is empty)")
    where, name = label.split(": ", 1)
    return where, name


def read_look(n, label=None):
    """The look a menu entry names ('Built-in: x', 'Node: x', 'User: x', 'Studio: x')."""
    where, name = label.split(": ", 1) if label else _picked(n)
    if where in ("Built-in", "Node"):
        d = _json_knob(n, "builtin_looks" if where == "Built-in" else "node_looks", {})
        if name not in d:
            raise ValueError("no %s look '%s'" % (where.lower(), name))
        return look_unpack(d[name])
    path = os.path.join(look_dir(n, where), name + ".json")
    if not os.path.isfile(path):
        raise ValueError("no look file '%s'" % path)
    with open(path) as f:
        return look_unpack(f.read())


def load_look():
    """Makes the picked look the target: the match buttons then match its numbers, with or
    without a reference plugged in. Its card shows what it is and what it needed."""
    n = _group()
    try:
        look = read_look(n)
    except ValueError as e:
        nuke.message("EzMatch: load look\n\n" + str(e))
        return None
    n["look_target"].setValue(look_dumps(look))
    n["target"].setValue("Saved look")
    n["look_card"].setValue(look_card_text(look).replace("\n", "<br>"))
    comp = _json_knob(n, "last_measure", {}).get("comp")
    warn = look_warnings(look, comp)
    n["status"].setValue("look '%s' loaded%s" % (look.get("name", ""), ("; " + warn[0]) if warn else ""))
    return look


def delete_look():
    """Deletes the picked Node, User or Studio look (after asking; a file keeps a backup)."""
    n = _group()
    try:
        where, name = _picked(n)
        if where == "Built-in":
            raise ValueError("built-in looks come with the node and can't be deleted")
    except ValueError as e:
        nuke.message("EzMatch: delete look\n\n" + str(e))
        return None
    if nuke.GUI and not nuke.ask("Delete the look '%s: %s'?" % (where, name)):
        return None
    if where == "Node":
        d = _json_knob(n, "node_looks", {})
        d.pop(name, None)
        n["node_looks"].setValue(json.dumps(d))
        copy = None
    else:
        path = os.path.join(look_dir(n, where), name + ".json")
        copy = _backup(path)
        if os.path.isfile(path):
            os.remove(path)
    refresh_looks()
    n["status"].setValue("deleted look '%s'" % name)
    return copy
