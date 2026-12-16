"""EzDepthMatch stabilise (no CG) in NukeX: a metric ML (2 to 9) whose whole-frame scale wobbles from frame to
frame on top of a slow real change. Run: Nuke15.1.exe --nukex -i -t tests/nuke_stabilise.py groups/EzDepthMatch_group.nk"""
import math
import os
import sys
import time
import nuke

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nuke_edge as T

FRAMES = list(range(1, 31))


def jitter(v):
    s = [math.log(v[i + 1] / v[i]) for i in range(len(v) - 1)]
    m = sum(s) / len(s)
    return math.sqrt(sum((a - m) ** 2 for a in s) / len(s))


def main():
    t0 = time.time()
    nuke.root()["first_frame"].setValue(1)
    nuke.root()["last_frame"].setValue(30)
    nuke.frame(1)
    nuke.addFormat("256 256 1 ezdm_stab")
    base = nuke.nodes.Constant(format="ezdm_stab", channels="rgba")
    ml = nuke.nodes.Expression(inputs=[base])
    ml["expr0"].setValue("(3 + 5*y/256) * (1 + 0.15*sin(frame*1.7)) * (1 + 0.002*frame)")
    for c in ("channel1", "channel2", "channel3"):
        ml[c].setValue("none")
    T.GROUP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "groups/EzDepthMatch_group.nk")
    # The ML comes from rendered footage, as on a shot (match to hold frame does nothing to an Expression).
    tmp = os.environ.get("TEMP", "/tmp").replace("\\", "/")
    mlpath = tmp + "/ezdm_stab_ml.####.exr"
    wml = nuke.nodes.Write(inputs=[ml], file=mlpath, file_type="exr", channels="rgba")
    wml["datatype"].setValue("32 bit float")
    nuke.execute(wml, FRAMES[0], FRAMES[-1])
    nuke.delete(wml)
    ml = nuke.nodes.Read(file=mlpath, first=FRAMES[0], last=FRAMES[-1])
    ml["reload"].execute()
    node = T.load()
    node.setInput(0, ml)
    node.setInput(1, nuke.nodes.Constant(format="ezdm_stab", channels="rgba"))
    node["ml_chan"].setValue("rgba.red")
    check = T.check
    check(abs(node["ml_scale"].value() - 1.0) < 1e-9, "ML range defaults to 1")

    def series(label):
        out = {50: [], 200: []}
        for f in FRAMES:
            nuke.frame(f)
            path = os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_stab_%s.exr" % label).replace("\\", "/")
            w = nuke.nodes.Write(inputs=[node], file=path, file_type="exr", channels="depth")
            w["datatype"].setValue("32 bit float")
            nuke.execute(w, f, f)
            nuke.delete(w)
            r = nuke.nodes.Read(file=path)
            r["reload"].execute()
            for y in out:
                out[y].append(r.sample("depth.Z", 128.5, y + 0.5))
            nuke.delete(r)
        return out
    raw = [(3 + 5 * 200 / 256.0) * (1 + 0.15 * math.sin(f * 1.7)) * (1 + 0.002 * f) for f in FRAMES]
    check(jitter(raw) > 0.05, "the test ML jitters (%.3f)" % jitter(raw))
    node["stab_lock"].setValue(False)  # the old one-gain test: the slow trend stays
    T.run_code(node, "stabilise_button")
    check(node["ml_scale"].value() >= 1.2 * max(8.0 * 1.15 * 1.06, 1), "ML range covers the ML (%.0f)" % node["ml_scale"].value())
    check(node["ml_gain"].isAnimated(), "ml gain is keyed per frame")
    check(len(node["details_saved"].value()) > 200 and node["readout_details"].value() == node["details_saved"].value(),
          "stabilise keeps its readout details (%d characters)" % len(node["details_saved"].value()))
    print(node["readout"].value())
    after = series("a")
    j_after = jitter(after[200])
    print("jitter of the depth at y=200: %.4f raw -> %.4f stabilised" % (jitter(raw), j_after))
    check(j_after < 0.25 * jitter(raw), "stabilised depth jitters four times less or better")
    ratio = after[200][-1] / after[200][0]
    expect = (1 + 0.002 * 30) / (1 + 0.002 * 1)
    check(abs(ratio / expect - 1) < 0.03, "the slow real trend is kept (%.3f vs %.3f)" % (ratio, expect))
    check(abs(after[200][10] / after[200][0] / (after[50][10] / after[50][0]) - 1) < 0.02, "near and far move together")
    check(max(after[200]) < 12 and min(after[50]) > 2, "depth stays in the ML's units (%.2f..%.2f)" % (min(after[50]), max(after[200])))
    node["stab_window"].setValue(0)
    T.run_code(node, "stabilise_button")
    held = series("h")
    j_hold = jitter(held[200])
    print("hold to first frame: jitter %.5f; level change %.4f" % (j_hold, held[200][-1] / held[200][0]))
    check(abs(held[200][-1] / held[200][0] - 1) < 0.02, "trend 0 holds the first frame's level")
    node["stab_lock"].setValue(True)
    node["stab_window"].setValue(12)
    T.run_code(node, "stabilise_button")
    print(node["readout"].value())
    locked = series("l")
    jl = jitter(locked[200])
    print("lock background: jitter %.4f; level change %.4f" % (jl, locked[200][-1] / locked[200][0]))
    check(jl < 0.25 * jitter(raw) and abs(locked[200][-1] / locked[200][0] - 1) < 0.02, "lock background holds the far level flat")
    check(abs(locked[50][10] / locked[50][0] - 1) < 0.1, "the nearer depth stays about where it was (%.3f)" % (locked[50][10] / locked[50][0]))
    check(node["stab_on"].value(), "stabilise marks the node as stabilised")
    node["match_hold"].setValue(True)
    held_on = series("m")
    check(max(abs(a / b - 1) for a, b in zip(held_on[200], locked[200])) < 1e-4 and
          max(abs(a / b - 1) for a, b in zip(held_on[50], locked[50])) < 1e-4,
          "match to hold frame is ignored after stabilise (the depth is the same)")
    node["match_hold"].setValue(False)
    node["stab_lock"].setValue(False)
    node["stab_window"].setValue(5)
    T.run_code(node, "reset_button")
    check(not node["stab_on"].value(), "reset clears stabilised")
    check(node["stab_lock"].value() and node["ml_scale"].value() == 1 and not node["ml_gain"].isAnimated() and node["stab_window"].value() == 12,
          "reset puts ML range, gain keys and trend back")
    print("\n%s in %.0f s" % ("FAILED %d" % len(T.FAILS) if T.FAILS else "ALL PASS", time.time() - t0))
    if T.FAILS:
        sys.exit(1)


main()
