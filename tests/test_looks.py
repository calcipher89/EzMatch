"""Looks without Nuke: save, load, 'match to look' and the looks folders, through the node's
stored code against the stand-ins of test_match_glue.py.

    python3 tests/test_looks.py

Pass:
- a look packs and unpacks unchanged; NaN survives as null; a newer look format is refused;
- match haze against a saved look (reference unplugged) ends within 1% (miss) of the match
  against the reference image itself, and its sliders within 0.05;
- save to Node, load: the target is the saved numbers; with no reference, measure still runs;
- match all skips the tools that aren't there and 'undo match' puts every slider back exactly;
- folders: an unset variable gives a plain message and writes nothing; saving over a look leaves
  a copy in .backup; the User look lists, loads and deletes; every looks/*.json loads.
"""
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
import test_match_glue as G  # noqa: E402
from test_nuke_glue import Knob  # noqa: E402

SLIDERS = ("easy_haze", "easy_exposure", "easy_warmth", "easy_glow")


class Menu(Knob):
    def setValues(self, values):
        self.values = list(values)
        if self.v not in self.values:
            self.v = self.values[0]


def group():
    g = G.Group()
    for k, v in (("target", "Reference input"), ("look_target", ""), ("look_name", ""), ("look_notes", ""),
                 ("save_to", "Node"), ("look_card", ""), ("node_looks", ""), ("builtin_looks", "{}"),
                 ("match_log", ""), ("user_looks_dir", "~/.nuke/ezlooks"),
                 ("studio_looks_dir", "[getenv JOB]/ezlooks")):
        g.knobs[k] = Knob(v)
    g.knobs["looks"] = Menu("(press refresh)")
    return g


def tcl(cmd, text):
    import re
    m = re.search(r"\[getenv (\w+)\]", text)
    if m and m.group(1) not in os.environ:
        raise RuntimeError('can\'t read "env(%s)": no such variable ($%s)' % (m.group(1), m.group(1)))
    return re.sub(r"\[getenv (\w+)\]", lambda mm: os.environ[mm.group(1)], text)


def code(g, msgs):
    fake = types.SimpleNamespace(thisNode=lambda: g, message=msgs.append, GUI=False, Undo=G.Undo, tcl=tcl,
                                 ask=lambda *a: True,
                                 toNode=lambda name: g.haze if name == "EzDepthHaze1" else None)
    ns = {"nuke": fake, "__name__": "ezmatch"}
    exec(g["ezmatch_code"].value(), ns)
    return ns


def check(what, good, info=""):
    print("%-62s %s %s" % (what, info, "ok" if good else "FAIL"))
    return good


def same(a, b, tol=1e-9):
    for k in set(a) | set(b):
        x, y = a.get(k), b.get(k)
        if (x is None or x != x) and (y is None or y != y):
            continue
        if x is None or y is None or abs(x - y) > tol:
            return False
    return True


def main():
    ok = True
    # Pack / unpack.
    t = {"sky brightness": 0.5, "sun height": float("nan"), "cloud cover": 0.3}
    lk = L.look_unpack(L.look_dumps(L.look_pack("x", t, notes="n")))
    ok &= check("pack -> unpack keeps the numbers (NaN as null)", same(lk["target"], t) and lk["notes"] == "n")
    try:
        L.look_unpack(json.dumps(dict(L.look_pack("x", t), ezlook=L.LOOK_VERSION + 1)))
        refused = False
    except ValueError:
        refused = True
    ok &= check("a newer look format is refused", refused)

    # Match haze against the image, then against a look saved from it with the reference unplugged.
    g = group()
    msgs = []
    ns = code(g, msgs)
    ns["measure"]()
    ns["match_haze"]()
    first = json.loads(g["match_log"].value())["haze"]
    found = dict((k, g.haze[k].value()) for k in SLIDERS)
    g.knobs["look_name"].setValue("synthetic")
    ns["save_look"]()
    ok &= check("save to Node", "synthetic" in json.loads(g["node_looks"].value()), g["status"].value())
    ns["undo_match"]()
    ok &= check("undo match puts the sliders back",
                [g.haze[k].value() for k in SLIDERS] == [1.0, 0.0, 0.0, 1.0])
    ns["refresh_looks"]()
    g.knobs["looks"].setValue("Node: synthetic")
    ns["load_look"]()
    ref = json.loads(g["last_measure"].value())["ref"]
    ok &= check("load: target is Saved look, numbers as measured", g["target"].value() == "Saved look" and
                same(ns["_ref_desc"](g), dict((k, float("nan") if v is None else v) for k, v in ref.items())))
    del g.nodes["ProxyRef"]   # no reference from here on
    ns["measure"]()
    ok &= check("measure runs with no reference", "zones off" in g["status"].value(), g["status"].value())
    ns["match_haze"]()
    second = json.loads(g["match_log"].value())["haze"]
    again = dict((k, g.haze[k].value()) for k in SLIDERS)
    ok &= check("match to the look ends where the image match did",
                abs(second["after"] - first["after"]) < 0.01 and all(abs(again[k] - found[k]) < 0.05 for k in SLIDERS),
                "miss %.3f vs %.3f" % (second["after"], first["after"]))
    ok &= check("the card has the match", "match haze" in ns["look_card_text"](ns["read_look"](g, "Node: synthetic")))

    # Match all: sky, clouds and glow aren't there; undo puts everything back.
    ns["undo_match"]()
    text = ns["match_all"]()
    moved = [g.haze[k].value() for k in SLIDERS] != [1.0, 0.0, 0.0, 1.0]
    ok &= check("match all: haze moved, the missing tools skipped",
                moved and text.count("skipped") == 3, "")
    ns["undo_match"]()
    ok &= check("undo after match all puts every slider back",
                [g.haze[k].value() for k in SLIDERS] == [1.0, 0.0, 0.0, 1.0])

    # The step guard (r12 1c): a step that makes the picture's numbers worse is put back, alone.
    orig_miss = ns["_miss_of"]

    def worse_after_haze(ref, comp, keys=None):
        sc = ns["_STEP_COMP"].get("haze")
        m = orig_miss(ref, comp, keys)
        return (m or 0.0) + 0.5 if sc is not None and comp is sc[1] and sc[1] is not sc[0] else m
    ns["_miss_of"] = worse_after_haze
    try:
        text = ns["match_all"]()
    finally:
        ns["_miss_of"] = orig_miss
    haze_part = [p_ for p_ in text.split("\n\nmatch ") if p_.startswith("haze")]
    base_part = [p_ for p_ in text.split("\n\nmatch ") if p_.startswith("sky and haze together:")]
    ok &= check("a step that makes the picture worse is put back alone, and named",
                haze_part and "Put back" in haze_part[0] and base_part and "Put back" not in base_part[0])
    ns["undo_match"]()
    ok &= check("undo after a put-back step leaves every slider where it started",
                [g.haze[k].value() for k in SLIDERS] == [1.0, 0.0, 0.0, 1.0])

    # Match all's run budget on Rocky's try times (r12 1b): each step spends its whole budget
    # (the worst case); every step runs and the run fits. At twice the times, the sky's rest and
    # the clouds are skipped, the base, haze and glow run.
    def plan_run(scale):
        ns["_TRY_TIME"].clear()
        ns["_TRY_TIME"].update({"base": 5.4 * scale, "clouds": 3.2 * scale, "sky": 5.8 * scale,
                                "haze": 1.8 * scale, "glow": 1.6 * scale})
        steps = ns["_all_steps"]()
        stages = []
        for lb, kd, st in steps:
            if lb == "sky":
                st = dict(st, names=["easy_sky", "easy_haze"])   # after a base, with EzSunGlow
            stages.append((lb, st))
        used, ran = 0.0, []
        for i, (lb, st) in enumerate(stages):
            left = ns["RUN_BUDGET"] - used
            items = [(lb, ns["_step_least"](lb, st))] + [(l2, ns["_step_least"](l2, s2)) for l2, s2 in stages[i + 1:]]
            plan = ns["_plan_steps"](left, items)
            later = [lt for l2, lt in items[1:] if l2 in plan]
            b = ns["_step_budget"](left, items[0][1], later, 30.0) if lb in plan else None
            if b is not None:
                used += b
                ran.append(lb)
        ns["_TRY_TIME"].clear()
        return used, ran
    used, ran = plan_run(1.0)
    ok &= check("run budget at Rocky's try times: all five steps run, worst case <= 165 s",
                ran == ["base", "clouds", "sky", "haze", "glow"] and used <= 165.0, "%.0f s %s" % (used, ran))
    used, ran = plan_run(2.0)
    ok &= check("run budget at twice those: sky and clouds skipped, base, haze, glow run",
                ran == ["base", "haze", "glow"] and used <= 165.0, "%.0f s %s" % (used, ran))
    # Match all's time on a slow scene: a fake clock at 5.5 s a comp read (Rocky's try time).
    clock = [0.0]
    real_time = ns["time"]
    ns["time"] = types.SimpleNamespace(time=lambda: clock[0], sleep=lambda s_: None)
    orig_read = ns["read_proxy"]

    def slow_read(n, which):
        if which == ns["COMP"]:
            clock[0] += 5.5
        return orig_read(n, which)
    ns["read_proxy"] = slow_read
    try:
        ns["match_all"]()
    finally:
        ns["read_proxy"] = orig_read
        ns["time"] = real_time
    log = json.loads(g["match_log"].value())
    secs = [e.get("seconds") or 0 for e in log.values()]
    ok &= check("match all at 5.5 s a try: under 180 s, no step over its budget + a try",
                clock[0] < 180 and all((e.get("seconds") or 0) <= (e.get("budget") or 30) + 5.5 for e in log.values()), "%.0f s, steps %s" % (clock[0], [(k_, round(e.get("seconds") or 0), round(e.get("budget") or 0), e.get("renders"), e.get("why")) for k_, e in log.items()]))
    ns["undo_match"]()

    # Folders.
    tmp = tempfile.mkdtemp()
    os.environ["EZLOOKS_USER"] = os.path.join(tmp, "user")
    os.environ.pop("JOB", None)
    g.knobs["save_to"].setValue("Studio")
    msgs[:] = []
    ns["save_look"]()
    ok &= check("studio folder with $JOB unset: plain message, nothing written",
                msgs and "$JOB isn't set" in msgs[-1] and not os.path.exists(os.path.join(tmp, "ezlooks")),
                (msgs[-1].splitlines()[-1] if msgs else ""))
    g.knobs["save_to"].setValue("User")
    ns["save_look"]()
    ns["save_look"]()
    backups = os.listdir(os.path.join(tmp, "user", ".backup"))
    ok &= check("save twice to User leaves a backup", len(backups) == 1, str(backups))
    looks = ns["refresh_looks"]()
    ok &= check("the User look lists", "User: synthetic" in looks, str(looks))
    g.knobs["looks"].setValue("User: synthetic")
    ok &= check("the User look loads", ns["load_look"]() is not None)
    ns["delete_look"]()
    ok &= check("delete removes it from the list", "User: synthetic" not in ns["list_looks"](g))

    # The built-in looks that ship.
    folder = os.path.join(HERE, "..", "looks")
    files = [f for f in sorted(os.listdir(folder)) if f.endswith(".json")] if os.path.isdir(folder) else []
    good = True
    for f in files:
        with open(os.path.join(folder, f)) as fh:
            look = L.look_unpack(fh.read())
        # A cloudy look may have no clear-sky numbers (0.6: too cloudy to compare); it still
        # needs numbers to match against.
        good &= sum(1 for v in look["target"].values() if isinstance(v, float) and v == v) >= 20
    ok &= check("every looks/*.json loads (%d)" % len(files), good)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
