"""EzDepthMatch floor bands in NukeX: a metric ML with a floor (rows from the bottom) whose level wobbles on its
own, on top of a whole-frame wobble. Stabilise (lock background) should find the floor, key a gain for it and
steady the floor without touching the wall; with bands off the depth is the same as without the pass.
Run: Nuke15.1.exe --nukex -i -t tests/nuke_bands.py groups/EzDepthMatch_group.nk"""
import math
import os
import sys
import time
import nuke

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nuke_edge as T

FRAMES = list(range(1, 41))
H = 256


def jitter(v):
    s = [math.log(v[i + 1] / v[i]) for i in range(len(v) - 1)]
    m = sum(s) / len(s)
    return math.sqrt(sum((a - m) ** 2 for a in s) / len(s))


def main():
    t0 = time.time()
    nuke.root()["first_frame"].setValue(FRAMES[0])
    nuke.root()["last_frame"].setValue(FRAMES[-1])
    nuke.frame(1)
    nuke.addFormat("256 256 1 ezdm_band")
    base = nuke.nodes.Constant(format="ezdm_band", channels="rgba")
    ml = nuke.nodes.Expression(inputs=[base])
    # rows from the bottom: strip (y < 24) 3.0, a rise to the shelf (y 24-40) 3.8, shelf to y 70, ramp to the wall at y 110
    shape = "(y < 24 ? 3.0 : (y < 40 ? 3.0 + (y - 24)*0.05 : (y < 70 ? 3.8 : (y < 110 ? 3.8 + (y - 70)*0.01 : 4.2))))"
    floor = "(y < 70 ? (1 - 0.1*(frame - 1)/39.0) * (1 + 0.04*sin(frame*2.9 + 1.0) + 0.03*cos(frame*5.3)) : 1)"
    ml["expr0"].setValue("%s * %s * (1 + 0.15*sin(frame*1.7)) * (1 + 0.001*frame)" % (shape, floor))
    for c in ("channel1", "channel2", "channel3"):
        ml[c].setValue("none")
    tmp = os.environ.get("TEMP", "/tmp").replace("\\", "/")
    mlpath = tmp + "/ezdm_band_ml.####.exr"
    wml = nuke.nodes.Write(inputs=[ml], file=mlpath, file_type="exr", channels="rgba")
    wml["datatype"].setValue("32 bit float")
    nuke.execute(wml, FRAMES[0], FRAMES[-1])
    nuke.delete(wml)
    ml = nuke.nodes.Read(file=mlpath, first=FRAMES[0], last=FRAMES[-1])
    ml["reload"].execute()
    T.GROUP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "groups/EzDepthMatch_group.nk")
    node = T.load()
    node.setInput(0, ml)
    node.setInput(1, nuke.nodes.Constant(format="ezdm_band", channels="rgba"))
    node["ml_chan"].setValue("rgba.red")
    check = T.check

    def series(label, ys=(8, 55, 200)):
        out = dict((y, []) for y in ys)
        for f in FRAMES:
            nuke.frame(f)
            path = os.path.join(tmp, "ezdm_band_%s.exr" % label).replace("\\", "/")
            w = nuke.nodes.Write(inputs=[node], file=path, file_type="exr", channels="depth")
            w["datatype"].setValue("32 bit float")
            nuke.execute(w, f, f)
            nuke.delete(w)
            r = nuke.nodes.Read(file=path)
            r["reload"].execute()
            for y in ys:
                out[y].append(r.sample("depth.Z", 128.5, y + 0.5))
            nuke.delete(r)
        return out
    check(not node["band_on"].value(), "bands are off by default")
    node["stab_bands"].setValue(False)
    T.run_code(node, "stabilise_button")
    check(not node["band_on"].value(), "floor bands off: stabilise adds no bands")
    nob = series("n")
    node["stab_bands"].setValue(True)
    T.run_code(node, "stabilise_button")
    print(node["readout"].value())
    print(node["readout_details"].value())
    check(node["band_on"].value(), "stabilise found the floor and turned the bands on")
    check(node["band1_gain"].isAnimated(), "band 1 gain is keyed")
    yes = series("y")
    print("strip y=8: %.4f -> %.4f; shelf y=55: %.4f -> %.4f; wall y=200: %.4f -> %.4f" % (
        jitter(nob[8]), jitter(yes[8]), jitter(nob[55]), jitter(yes[55]), jitter(nob[200]), jitter(yes[200])))
    check(jitter(yes[8]) < 0.4 * jitter(nob[8]), "the strip steadies (%.4f -> %.4f)" % (jitter(nob[8]), jitter(yes[8])))
    check(jitter(yes[55]) < 0.6 * jitter(nob[55]), "the shelf steadies (%.4f -> %.4f)" % (jitter(nob[55]), jitter(yes[55])))
    check(max(abs(a / b - 1) for a, b in zip(yes[200], nob[200])) < 1e-4, "the wall is untouched")
    node["band_on"].setValue(False)
    off = series("o")
    check(all(abs(a / b - 1) < 1e-6 for y in (8, 55, 200) for a, b in zip(off[y], nob[y])),
          "bands off: the depth is the same as stabilise without bands")
    # a second stabilise that finds no floor must clear the old edges and windows (no stale stripes in the view)
    flat = nuke.nodes.Expression(inputs=[nuke.nodes.Constant(format="ezdm_band", channels="rgba")])
    flat["expr0"].setValue("4.0 * (1 + 0.01*sin(frame*1.7))")
    for c in ("channel1", "channel2", "channel3"):
        flat[c].setValue("none")
    node.setInput(0, flat)
    T.run_code(node, "stabilise_button")
    check(not node["band_on"].value() and all(node["band_e%d" % i].value() == 0 for i in range(5))
          and all(node["band%d_hi" % k].value() == 0 for k in range(1, 5)),
          "stabilise with no floor clears the old band edges and windows")
    node["band_on"].setValue(True)
    T.run_code(node, "reset_button")
    check(not node["band_on"].value() and not node["band1_gain"].isAnimated() and node["stab_bands"].value(),
          "reset clears the bands")
    print("\n%s in %.0f s" % ("FAILED %d" % len(T.FAILS) if T.FAILS else "ALL PASS", time.time() - t0))
    if T.FAILS:
        sys.exit(1)


main()
