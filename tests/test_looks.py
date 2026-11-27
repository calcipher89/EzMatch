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

    # Match all's wall deadline (planner r14 / r15). Each step spends its floor (start, a probe per
    # slider, one step, the final read) plus 4.5 s of full-quality reads; the sky's rest after a
    # base moves 4 sliders. Worst case: a step spends its whole budget.
    def plan_run(times, worst=False, clouds=True):
        ns["_KIND_TRY"].clear()
        ns["_KIND_TRY"].update(times)
        steps = ns["_all_steps"]()
        used = times["base"]   # the start read
        ran, budgets = [], {}
        for i, (lb, kd, st) in enumerate(steps):
            if lb == "clouds" and not clouds:
                continue
            if lb == "sky":
                st = dict(st, names=["easy_sky", "easy_haze", "easy_glow", "easy_halo"])
            later = [l2 for l2, _, _ in steps[i + 1:]]
            b = ns["_run_plan"](lb, st, used, 45.0, later)
            if b is not None:
                spend = b if worst else min(b, ns["_floor_tries"](st) * times[lb] + 4.5)
                used += spend
                ran.append(lb)
                budgets[lb] = b
        ns["_KIND_TRY"].clear()
        return used + times["base"], ran, budgets   # and the end read
    rocky_def = {"base": 3.3, "clouds": 2.0, "sky": 3.3, "haze": 1.6, "glow": 1.4}
    used, ran, _ = plan_run(rocky_def, clouds=False)
    ok &= check("deadline, Rocky defaults: sky runs, <= 112 s + a try", "sky" in ran and used <= 112 + 3.3,
                "%.0f s %s" % (used, ran))
    looks = {"base": 5.4, "clouds": 3.2, "sky": 5.8, "haze": 1.8, "glow": 1.6}
    used, ran, _ = plan_run(looks, clouds=False)
    ok &= check("deadline, looks_draft: base, haze, glow run, <= 100 s",
                all(k in ran for k in ("base", "haze", "glow")) and used <= 100, "%.0f s %s" % (used, ran))
    d_times = {"base": 3.5, "clouds": 1.7, "sky": 3.9, "haze": 2.0, "glow": 1.1}
    used, ran, budgets = plan_run(d_times)
    ok &= check("deadline, case D: the clouds get >= 25 s", (budgets.get("clouds") or 0) >= 25.0,
                "%.0f s %s %s" % (used, ran, dict((k, round(v)) for k, v in budgets.items())))
    for name, times in (("Rocky", looks), ("defaults", rocky_def)):
        tt = dict((k, v * 2.0) for k, v in times.items())
        used, ran, _ = plan_run(tt, worst=True)
        ok &= check("deadline, %s try times x2: base, haze, glow still run" % name,
                    all(k in ran for k in ("base", "haze", "glow")), "%.0f s %s" % (used, ran))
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
    ok &= check("match all: no second pass without a clouds step", "second pass" not in json.dumps(log))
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
