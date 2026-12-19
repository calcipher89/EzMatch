"""Stabilise with 'use the CG' (stab_cg) on made-up shots, in terminal NukeX:

    Nuke15.1.exe --nukex -i -t tests/nuke_stab_cg.py [group or gizmo]

With EZDM_REF set to a 0.9.0 group or gizmo, also checks that with the box off nothing changed.

Truth depth (metres): a floor (3 to 8 m, lower half), a wall (12 m), a far background (40 m, top rows).
ML = truth / 50, times a whole-frame scale wobble of +/-10% per frame (and a little pixel noise).
CG = truth where it is rendered (case dependent), 0 elsewhere. Dolly: truth shrinks 0.6% a frame (camera moves in).
Numbers only. Errors are |depth - truth| / truth, median over pixels; per frame, then the median and worst frame."""
import os
import sys
import math
import nuke

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEW = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "groups", "EzDepthMatch_group.nk"))
OLD = os.environ.get("EZDM_REF", "")
sys.path.insert(0, os.path.join(REPO, "tests"))
os.environ.setdefault("EZDM_CLICK_OUT", os.environ["TEMP"].replace("\\", "/"))
import nuke_gui_click as C

W, H = 256, 192
FR = list(range(1, 41))
TMP = os.environ["TEMP"].replace("\\", "/") + "/ezdm_stabcg_%d.exr" % os.getpid()
fails = []


def say(ok, t):
    print("\n%s  %s" % ("PASS" if ok else "FAIL", t), flush=True)
    if not ok:
        fails.append(t)


def info(t):
    print("\nINFO  %s" % t, flush=True)


nuke.root()["first_frame"].setValue(1)
nuke.root()["last_frame"].setValue(40)
nuke.addFormat("%d %d 1 ezdm_scg" % (W, H))
nuke.root()["format"].setValue("ezdm_scg")
Y = "(y+0.5)"
TRUTH = "({y}<96 ? 3+5*{y}/96.0 : ({y}<150 ? 12 : 40))".format(y=Y)
COVER = {"floor": "{y}<96", "lower": "{y}<150", "gaps": "({y}<150 && (frame<15 || frame>22))", "far_late": "({y}<150 || frame>=25)", "late": "({y}<150 && frame>=6)", "pan": "((frame<=20 && {y}<150) || (frame>20 && {y}>=96))",
         "all": "1"}


def truth(y, f, dolly):
    t = 3 + 5 * y / 96.0 if y < 96 else (12.0 if y < 150 else 40.0)
    return t * (1 - 0.006 * (f - 1)) if dolly else t


def depth_node(expr):
    e = nuke.nodes.Expression(inputs=[nuke.nodes.Constant(format="ezdm_scg", channels="rgba")])
    e["expr0"].setValue(expr)
    for c in ("channel1", "channel2", "channel3"):
        e[c].setValue("none")
    c = nuke.nodes.Copy(inputs=[nuke.nodes.AddChannels(inputs=[e], channels="depth"), e])
    c["from0"].setValue("rgba.red")
    c["to0"].setValue("depth.Z")
    return c, e


def sources(cover, dolly):
    d = "*(1-0.006*(frame-1))" if dolly else ""
    t = "(%s%s)" % (TRUTH, d)
    ml, _ = depth_node("%s/50.0*(1+0.1*sin(frame*1.3))*(1+0.003*sin(x*1.7+%s*2.3))" % (t, Y))
    # "late": the CG stored as 1/Z (as ScanlineRender writes it), so 'CG depth is' Auto has to find that on frame 6.
    _, cg = depth_node("(%s) ? %s : 0" % (COVER[cover].format(y=Y), ("1.0/" + t) if cover == "late" else t))
    return ml, cg


def make(path, ml, cg, lock, use_cg, name):
    C.NODE = path.replace("\\", "/")
    if path.endswith(".gizmo"):
        nuke.pluginAddPath(os.path.dirname(path))
    n = C.make(name)
    n.setInput(0, ml)
    n.setInput(1, cg)
    n["cg_chan"].setValue("rgba.red")
    n["cg_kind"].setValue("Z (distance)")
    n["stab_lock"].setValue(lock)
    if n.knob("stab_cg") is not None:
        n["stab_cg"].setValue(use_cg)
    return n


def render(n, f, stride=4):
    nuke.frame(f)
    w = nuke.nodes.Write(inputs=[n], file=TMP, file_type="exr", channels="all")
    w["datatype"].setValue("32 bit float")
    nuke.execute(w, f, f)
    nuke.delete(w)
    r = nuke.nodes.Read(file=TMP)
    r["reload"].execute()
    v = [(x, y, r.sample("depth.Z", x + 0.5, y + 0.5)) for y in range(0, H, stride) for x in range(0, W, stride)]
    nuke.delete(r)
    return v


def median(v):
    s = sorted(v)
    return s[len(s) // 2] if s else float("nan")


def measure(n, dolly, cover):
    """Per frame: median relative error in the CG-covered rows, the floor, the wall, the far background, and the wall's
    depth / truth ratio (for steps)."""
    out = {}
    for f in FR:
        v = render(n, f)
        e = {"floor": [], "wall": [], "far": []}
        for x, y, z in v:
            t = truth(y + 0.5, f, dolly)
            part = "floor" if y + 0.5 < 96 else ("wall" if y + 0.5 < 150 else "far")
            e[part].append((abs(z - t) / t, z / t))
        out[f] = dict((k, (median([a for a, b in p]), median([b for a, b in p]))) for k, p in e.items())
    return out


def steps(m, part, pairs):
    return [abs(m[b][part][1] / m[a][part][1] - 1) for a, b in pairs]


def summary(m, parts):
    rows = []
    for p in parts:
        per = [(m[f][p][0], f) for f in FR]
        rows.append("%s median %.2f%% worst %.2f%% (frame %d)" % (p, 100 * median([a for a, f in per]), 100 * max(per)[0], max(per)[1]))
    return "; ".join(rows)


def stab(n):
    C.press(n, "stabilise_button")


# 1. Box off: exactly 0.9.0.
ml, cg = sources("lower", False)
if not OLD:
    say(os.environ.get("EZDM_ALLOW_NO_REF") == "1", "EZDM_REF (a 0.9.0 group) not set: box off not compared with 0.9.0")
old = make(OLD or NEW, ml, cg, True, False, "OLD")
new = make(NEW, ml, cg, True, False, "NEW")
stab(old)
stab(new)
so, sn = C.state(old), C.state(new)
off = [k for k in so if k in sn and not C.same(so[k], sn[k]) and k != "readout"]
say(not off, "box off: same keys, curve and bands as 0.9.0 %s" % off[:6])
dm = max(max(abs(a[2] - b[2]) for a, b in zip(render(old, f, 2), render(new, f, 2))) for f in (1, 14, 27, 40))
say(dm == 0, "box off: depth identical to 0.9.0 on 4 frames (max diff %g)" % dm)

# 2. Box on, the cases.
CASES = (("CG on the lower half, lock on", "lower", False, True), ("CG on the lower half, lock off", "lower", False, False),
         ("CG missing on frames 15-22, lock on", "gaps", False, True), ("CG missing on frames 15-22, lock off", "gaps", False, False),
         ("CG reaches the far background from frame 25, lock on", "far_late", False, True),
         ("CG reaches the far background from frame 25, lock off", "far_late", False, False),
         ("CG moves from floor+wall to wall+far at frame 21, lock off", "pan", False, False),
         ("CG as 1/Z from frame 6, 'CG depth is' on Auto, lock on", "late", False, True),
         ("dolly-in, CG on the lower half, lock off", "lower", True, False),
         ("dolly-in, CG everywhere, lock off", "all", True, False),
         ("CG on the floor only, lock on", "floor", False, True))
for label, cover, dolly, lock in CASES:
    ml, cg = sources(cover, dolly)
    n = make(NEW, ml, cg, lock, True, "N")
    if cover == "late":
        n["cg_kind"].setValue("Auto")
    try:
        stab(n)
    except Exception as e:
        say(False, "%s: stabilise failed: %s" % (label, e))
        continue
    import re
    rws = re.findall(r"<b>CG[^<]*</b></td><td>(.*?)</td>", n["readout_details"].value())
    info("%s: CG rows: %s" % (label, rws))
    if cover == "late":
        say(any("CG as 1/Z" in x for x in rws), "%s: read as 1/Z" % label)
    m = measure(n, dolly, cover)
    cgpart = ["floor"] + (["wall", "far"] if cover in ("all",) else [])
    area = ("floor",) if cover == "floor" else ("wall",) if cover == "pan" else ("floor", "wall")
    per = [(max(m[f][p][0] for p in area), f) for f in FR if not (cover == "gaps" and 15 <= f <= 22)]
    med, worst = median([a for a, f in per]), max(per)
    say(med < 0.015 and worst[0] < 0.03, "%s: CG area error median %.2f%%, worst frame %d %.2f%% (targets 1.5%%, 3%%)" % (
        label, 100 * med, worst[1], 100 * worst[0]))
    info("%s: %s" % (label, summary(m, ("floor", "wall", "far"))))
    wall = steps(m, "wall", list(zip(FR[:-1], FR[1:])))
    info("%s: wall frame-to-frame step median %.3f%% max %.3f%%; readout: %s" % (
        label, 100 * median(wall), 100 * max(wall), n["readout"].value().replace("<br>", " ")[:240]))
    if cover == "gaps":
        s = steps(m, "floor", ((14, 15), (22, 23))) + steps(m, "wall", ((14, 15), (22, 23)))
        say(max(s) <= (0.005 if lock else 0.025), "%s: no jump where the CG goes and comes back (max step %.3f%%, target %s)" % (label, 100 * max(s), "0.5%" if lock else "2.5%: lock off, as steady as stabilise alone"))
        g = [m[f]["floor"][0] for f in range(15, 23)]
        say(median(g) < (0.005 if lock else 0.015), "%s: frames without CG still right (floor error median %.2f%%)" % (label, 100 * median(g)))
    if cover == "pan":
        s = steps(m, "wall", ((20, 21),))
        say(max(s) <= 0.005, "%s: no jump on the wall, the depth both halves share (step %.3f%%)" % (label, 100 * max(s)))
        s2 = steps(m, "floor", ((20, 21),)) + steps(m, "far", ((20, 21),))
        info("%s: floor and far background steps at 20->21: %.2f%% (a known limit with lock off)" % (label, 100 * max(s2)))
        say(max(s2) <= 0.025 or ("CG warning" in n["readout"].value() and "share only one CG depth" in n["readout_details"].value()),
            "%s: floor and far background jump %.2f%%: the readout warns about it" % (label, 100 * max(s2)))
    if cover == "far_late":
        s = steps(m, "far", ((24, 25),)) + steps(m, "wall", ((24, 25),))
        say(max(s) <= 0.005, "%s: no jump where the CG starts reaching the far background (step %.3f%%)" % (label, 100 * max(s)))
        fe = [m[f]["far"][0] for f in FR]
        info("%s: far background error, every frame: median %.2f%% worst %.2f%%" % (label, 100 * median(fe), 100 * max(fe)))
    if dolly:
        fe = [(m[f]["floor"][0], f) for f in FR]
        say(max(fe)[0] < 0.03, "%s: follows the dolly within 3%% on every frame (worst frame %d %.2f%%)" % (label, max(fe)[1], 100 * max(fe)[0]))

# CG rows now give the band windows in the CG's units, like the Refine knobs.
import re as _re
ml, cg = sources("lower", False)
n = make(NEW, ml, cg, True, True, "BU")
stab(n)
bd = _re.findall(r"depth ([0-9.]+)-([0-9.]+):", n["readout_details"].value())
say(bd and abs(float(bd[0][0]) - n["band1_lo"].value()) < 0.01, "box on: band rows in the CG's units, as on Refine (%s, knob %.2f)" % (bd[:1], n["band1_lo"].value()))

# 2a. A dolly with lock background on: lock assumes no move in or out, so the readout must say to turn it off.
ml, cg = sources("lower", True)
n = make(NEW, ml, cg, True, True, "D")
stab(n)
say("turn off 'lock background'" in n["readout_details"].value().replace("<br>", " "), "dolly with lock on: the details say to turn lock background off")

# 2b. Analyze range on the floor-only CG, for comparison.
ml, cg = sources("floor", False)
n = make(NEW, ml, cg, True, False, "A")
try:
    C.press(n, "analyze_button")
    m = measure(n, False, "floor")
    info("analyze range, CG on the floor only: %s" % summary(m, ("floor", "wall", "far")))
except Exception as e:
    info("analyze range, CG on the floor only: %s" % e)

# 3. One undo puts everything back (box on, lock on, CG on the lower half).
ml, cg = sources("lower", False)
n = make(NEW, ml, cg, True, True, "U")
nuke.Undo.enable()
before = C.state(n)
stab(n)
after = C.state(n)
nuke.undo()
d = C.differs(n, before)
say(d == "", "box on: one undo puts back what was there %s" % d[:300])
nuke.redo()
d = C.differs(n, after)
say(d == "", "box on: redo puts the result back %s" % d[:300])
nuke.Undo.disable()

# 4. Box on, no CG plugged in: says so in the readout, stabilises without it.
ml, cg = sources("lower", False)
n = make(NEW, ml, cg, True, True, "E")
n.setInput(1, None)
stab(n)
say("no CG is plugged in" in n["readout_details"].value(), "box on, no CG: the details say so")
say("CG not used" in n["readout"].value(), "box on, no CG: the top line says the CG was not used")
print("\n" + ("ALL PASS" if not fails else "FAILED %d" % len(fails)), flush=True)
try:
    os.remove(TMP)
except OSError:
    pass
os._exit(0)
