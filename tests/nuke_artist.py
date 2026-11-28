"""Acceptance 3 (planner r18): the new-artist test, through a panel proxy. In real NukeX.

A stand-in artist may only do what a new artist can do on the panels: press an EzMatch button,
set a visible EzMatch knob (a menu, a handle, a crop), set an Easy slider on one of the four tools,
pick a view and look at it (a JPEG), and read the status, the readout and the last message.
Everything else is refused. Every action is logged with its machine seconds and its modelled
artist seconds (a touch 10 s, a handle drag 30 s, a read or a look 20 s; GUESS, planner r18).

Two modes:

  Command mode (layer 2, a cold-start artist; one action per call, the script saved between):
    set ARTIST_SESSION=C:/.../artist1_R2       (a folder: script.nk, log.jsonl, view_*.jpg)
    set ARTIST_SCENE=C:/.../scene.nk           (only on the first call: copied to script.nk)
    set ARTIST_DO={"action": "press", "button": "measure"}
    Nuke15.1.exe --nukex -i --gpu -t tests/nuke_artist.py
  Actions:
    {"action": "press", "button": "<label as on the panel>"}
    {"action": "set", "knob": "<EzMatch knob name>", "value": ...}
    {"action": "easy", "tool": "EzAtmosScatter|EzDepthHaze|EzCloudGen|EzSunGlow",
     "slider": "<label as on its Easy tab>", "value": <number>}
    {"action": "look", "view": "<view menu entry>"}      (writes view_N.jpg, says where)
    {"action": "read"}                                   (status, readout, last message, sliders)
    {"action": "panel"}                                  (labels and tooltips the artist may see)
  The reply is one JSON line after 'ARTIST_REPLY '.

  Scripted mode (layer 1, no judgement): ARTIST_SCRIPTED=1 (+ ARTIST_LOOK=Aerial Sunset to apply
  a starting look first). Detect regions, (starting look), match all, then follow the readout's
  top hint one probe step at a time until close or 15 touches, scoring each hint: right when the
  step lowers that key's miss without raising the tool's typical miss by over 1 point.
  ARTIST_CLOSE={"sky": 0.145, ...} sets the close bar (typical miss per kind).
"""
import json
import math
import os
import re
import shutil
import time

import nuke

SESSION = os.environ.get("ARTIST_SESSION", "").replace("\\", "/")
TOUCH_S, HANDLE_S, READ_S = 10.0, 30.0, 20.0
BUTTONS = {"detect regions": "detect_regions", "measure": "measure", "match haze": "match_haze",
           "undo match": "undo_match", "match sky": "match_sky", "match sun glow": "match_glow",
           "match clouds": "match_clouds", "apply starting look": "start_from_look", "match all": "match_all",
           "load look": "load_look", "match to look": "match_look", "refresh": "refresh_looks"}
# Each tool's Easy sliders by their panel labels: (kind, knob).
EASY = {
    "EzAtmosScatter": ("sky", {"exposure": "easy_exposure", "sky": "easy_sky", "haze": "easy_haze",
                               "warmth": "easy_warmth", "glow size": "easy_glow", "halo": "easy_halo"}),
    "EzDepthHaze": ("haze", {"haze": "easy_haze", "exposure": "easy_exposure", "warmth": "easy_warmth",
                             "glow": "easy_glow"}),
    "EzCloudGen": ("clouds", {"cover": "easy_cover", "size": "easy_size", "softness": "easy_softness",
                              "wisps": "easy_wisps", "underside": "easy_underside", "lit": "easy_lit"}),
    "EzSunGlow": ("glow", {"sun core": "core", "core size": "core_size", "bloom": "bloom",
                           "bloom size": "bloom_size"}),
}
FIX = re.compile(r"^(raise|lower) (.+?) \((\w+) Easy\)")
MSGS = []


def ezmatch():
    for n in nuke.allNodes(recurseGroups=False):
        if n.knob("ezmatch_code") is not None:
            return n
    raise RuntimeError("no EzMatch node in the script")


def load_code(m):
    ns = {"nuke": nuke, "__name__": "ezmatch"}
    exec(m["ezmatch_code"].value(), ns)
    ns["_group"] = lambda: m
    nuke.message = MSGS.append
    nuke.ask = lambda s: True
    return ns


def tool_nodes(ns, m, kind):
    try:
        nodes = ns["find_tool"](m, kind)
    except ValueError:
        return None, None
    return nodes, [ns["_api"](h) for h in nodes]


def target_and_comp(ns, m):
    last = json.loads(m["last_measure"].value() or "{}")
    look = ns["_saved_look"](m)
    return (look["target"] if look is not None else last.get("ref", {})), last.get("comp", {})


def readout_rows(ns, m):
    ref, comp = target_and_comp(ns, m)
    return ns["compare"](ref, comp, state=ns["_tool_state"](m)) if ref and comp else []


HORIZON_KEYS = ["horizon toward sun L/sky", "horizon away L/sky", "horizon toward sun R/B", "horizon away R/B"]


def typical(ns, m, kind):
    ref, comp = target_and_comp(ns, m)
    # 'horizon' is not a tool: the readout's four horizon keys (acceptance 3's close bar).
    keys = HORIZON_KEYS if kind == "horizon" else ns["TOOLS"][kind]["keys"]()
    res = [r for r in ns["residuals"](ref, comp, keys) if r is not None]
    return math.sqrt(sum((math.exp(r) - 1) ** 2 for r in res) / len(res)) if res else float("nan")


def all_sliders(ns, m):
    out = {}
    for tool, (kind, labels) in EASY.items():
        nodes, _ = tool_nodes(ns, m, kind)
        if nodes:
            out[tool] = dict((lab, round(nodes[0][k].value(), 3)) for lab, k in labels.items() if nodes[0].knob(k))
    return out


def visible_knobs(m):
    out = {}
    for k in m.allKnobs():
        if k.getFlag(nuke.INVISIBLE) or k.Class() in ("PyScript_Knob", "Tab_Knob", "Text_Knob", "Multiline_Eval_String_Knob"):
            continue
        out[k.name()] = k
    return out


def press(ns, m, label):
    fn = BUTTONS.get(label)
    if fn is None or fn not in ns:
        raise ValueError("no button '%s' on the EzMatch panel" % label)
    del MSGS[:]
    ns[fn]()
    return MSGS[-1] if MSGS else m["status"].value()


def set_easy(ns, m, tool, label, value):
    if tool not in EASY or label not in EASY[tool][1]:
        raise ValueError("%s has no Easy slider '%s'" % (tool, label))
    kind, labels = EASY[tool]
    nodes, apis = tool_nodes(ns, m, kind)
    if not nodes:
        raise ValueError("no %s in the script" % tool)
    ns["_set"](nodes, apis, {labels[label]: float(value)})


def look(m, view, idx):
    m["view"].setValue(view)
    path = "%s/view_%d.jpg" % (SESSION or ".", idx)
    w = nuke.nodes.Write(file=path, file_type="jpeg", channels="rgb")
    w["colorspace"].setValue("sRGB")
    w.setInput(0, m)
    nuke.execute(w, nuke.frame(), nuke.frame())
    nuke.delete(w)
    return path


def panel(m):
    out = []
    for name, k in visible_knobs(m).items():
        out.append({"knob": name, "label": k.label() or name, "tooltip": k.tooltip(),
                    "values": k.values() if hasattr(k, "values") else None})
    out.append({"buttons": sorted(BUTTONS), "intro": m["intro"].value() if m.knob("intro") else ""})
    for tool, (kind, labels) in EASY.items():
        out.append({"tool": tool, "easy sliders": sorted(labels)})
    return out


def do(ns, m, act, idx):
    """One artist action: (reply dict, touches, modelled seconds)."""
    a = act.get("action")
    if a == "press":
        return {"message": press(ns, m, act["button"])}, 1, TOUCH_S
    if a == "set":
        k = visible_knobs(m).get(act["knob"])
        if k is None:
            raise ValueError("no visible EzMatch knob '%s'" % act["knob"])
        k.setValue(act["value"])
        return {"set": act["knob"]}, 1, HANDLE_S if "XY" in k.Class() else TOUCH_S
    if a == "easy":
        set_easy(ns, m, act["tool"], act["slider"], act["value"])
        return {"set": "%s %s" % (act["tool"], act["slider"])}, 1, TOUCH_S
    if a == "look":
        return {"jpeg": look(m, act["view"], idx)}, 0, READ_S
    if a == "read":
        rows = readout_rows(ns, m)
        return {"status": m["status"].value(), "readout": ns["format_rows"](rows, 8) if rows else "press measure",
                "message": MSGS[-1] if MSGS else "", "sliders": all_sliders(ns, m)}, 0, READ_S
    if a == "panel":
        return {"panel": panel(m)}, 0, 0.0
    raise ValueError("not something a new artist can do: %r" % a)


def command_mode():
    if not SESSION:
        raise RuntimeError("set ARTIST_SESSION")
    if not os.path.isdir(SESSION):
        os.makedirs(SESSION)
    script = SESSION + "/script.nk"
    if not os.path.exists(script):
        shutil.copy(os.environ["ARTIST_SCENE"], script)
    nuke.scriptOpen(script)
    m = ezmatch()
    ns = load_code(m)
    log = SESSION + "/log.jsonl"
    idx = sum(1 for _ in open(log)) if os.path.exists(log) else 0
    act = json.loads(os.environ["ARTIST_DO"])
    t0 = time.time()
    try:
        reply, touches, model = do(ns, m, act, idx)
    except Exception as e:
        reply, touches, model = {"refused": str(e)}, 0, 0.0
    machine = time.time() - t0
    nuke.scriptSave(script)
    with open(log, "a") as f:
        f.write(json.dumps({"i": idx, "t": time.time(), "action": act, "touches": touches, "model_s": model,
                            "machine_s": round(machine, 1), "reply": reply}, default=str) + "\n")
    print("ARTIST_REPLY " + json.dumps(reply, default=str))


def scripted_mode():
    scene = os.environ["ARTIST_SCENE"]
    nuke.scriptOpen(scene)
    m = ezmatch()
    ns = load_code(m)
    close = json.loads(os.environ.get("ARTIST_CLOSE", "{}"))
    log, touches, model, hints = [], 0, 0.0, []
    t0 = time.time()

    def act(a):
        nonlocal touches, model
        reply, t, s = do(ns, m, a, len(log))
        touches += t
        model += s
        log.append({"action": a, "reply": reply})
        return reply

    def is_close():
        return all(typical(ns, m, k) <= v for k, v in close.items())

    act({"action": "press", "button": "detect regions"})
    if os.environ.get("ARTIST_LOOK"):
        act({"action": "set", "knob": "start_look", "value": os.environ["ARTIST_LOOK"]})
        act({"action": "press", "button": "apply starting look"})
    act({"action": "press", "button": "match all"})
    act({"action": "press", "button": "measure"})
    tried = set()
    while touches < 15 and not is_close():
        rows = [r for r in readout_rows(ns, m) if r["verdict"] not in ("ok", "not compared", "info")]
        pick = None
        for r in rows:
            if r.get("conflict") or (r.get("warning") and r["key"] != "sky clipped"):
                continue
            mm = FIX.match(r.get("fix") or "")
            if mm and (r["key"], mm.group(1)) not in tried:
                pick = (r, mm)
                break
        if pick is None:
            break
        r, mm = pick
        tried.add((r["key"], mm.group(1)))
        tool, label = mm.group(3), mm.group(2).split(" or ")[0]
        kind, labels = EASY[tool]
        nodes, _ = tool_nodes(ns, m, kind)
        if not nodes or label not in labels:
            hints.append({"key": r["key"], "fix": r["fix"], "right": False, "why": "slider not found"})
            continue
        knob = labels[label]
        table = dict((s[0], s) for s in ns["TOOLS"][kind]["sliders"]())
        sp = table.get(knob, (knob, "lin", -1.0, 1.0, 0.2))
        v0 = nodes[0][knob].value()
        sign = 1.0 if mm.group(1) == "raise" else -1.0
        v1 = v0 * math.exp(sign * sp[4]) if sp[1] == "log" else v0 + sign * sp[4]
        v1 = max(sp[2], min(sp[3], v1))
        miss0, typ0 = abs(r["miss"]), typical(ns, m, kind)
        act({"action": "easy", "tool": tool, "slider": label, "value": v1})
        act({"action": "press", "button": "measure"})
        after = dict((x["key"], x) for x in readout_rows(ns, m))
        # The clipped-sky warning is gone once the sky is down: that's its miss going to 0.
        miss1 = abs(after.get(r["key"], {}).get("miss", 0.0 if r["key"] == "sky clipped" else miss0))
        typ1 = typical(ns, m, kind)
        right = miss1 < miss0 and not (typ1 > typ0 + 0.01)
        hints.append({"key": r["key"], "fix": r["fix"], "slider": "%s %s" % (tool, label), "from": round(v0, 3),
                      "to": round(v1, 3), "key miss": [round(miss0, 2), round(miss1, 2)],
                      "kind miss": [round(typ0, 4), round(typ1, 4)], "right": right})
        if not right:
            # A wrong hint: put the slider back (the artist would).
            act({"action": "easy", "tool": tool, "slider": label, "value": v0})
            act({"action": "press", "button": "measure"})
    kinds = dict((k, round(typical(ns, m, k), 4)) for k in ("sky", "haze", "clouds", "glow")
                 if tool_nodes(ns, m, k)[0])
    good = sum(1 for h in hints if h["right"])
    out = {"scene": os.path.basename(scene), "touches": touches, "model_s": model,
           "machine_s": round(time.time() - t0, 1), "close": is_close(), "kinds": kinds,
           "hints right": "%d/%d" % (good, len(hints)), "hints": hints, "sliders": all_sliders(ns, m)}
    print("ARTIST_SCRIPTED " + json.dumps(out, default=str))
    if SESSION:
        if not os.path.isdir(SESSION):
            os.makedirs(SESSION)
        with open(SESSION + "/scripted.json", "w") as f:
            json.dump({"result": out, "log": log}, f, indent=1, default=str)


if os.environ.get("ARTIST_SCRIPTED"):
    scripted_mode()
else:
    command_mode()
