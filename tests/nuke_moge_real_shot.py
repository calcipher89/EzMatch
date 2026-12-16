"""A real MoGe test shot (studio-sensitive: prints text and numbers only, no images). Set EZDM_MOGE_SRC to the script (it needs a node named Crop1 for the plate and Read2 for the MoGe depth) and, to save a copy, EZDM_MOGE_OUT (never an existing file):
plate Crop1 + MoGe depth Read2 -> EzDepthMatch (no CG): stabilise, suggest edge settings, measure the depth's
frame-to-frame jitter raw / stabilised / stabilised + edge detail, save a copy when EZDM_MOGE_OUT is set.
Run: Nuke15.1.exe --nukex -i -t tests/nuke_moge_real_shot.py groups/EzDepthMatch_group.nk"""
import math
import os
import sys
import time
import nuke

GROUP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "groups/EzDepthMatch_group.nk")
SRC = os.environ["EZDM_MOGE_SRC"]
OUT = os.environ.get("EZDM_MOGE_OUT", "")
TMP = os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_moge").replace("\\", "/")
os.makedirs(TMP, exist_ok=True)


def quantile(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))]


def jitter(v):
    s = [math.log(v[i + 1] / v[i]) for i in range(len(v) - 1)]
    m = sum(s) / len(s)
    return math.sqrt(sum((a - m) ** 2 for a in s) / len(s))


def run_code(node, func):
    g = {"nuke": nuke, "__name__": "ezdepthmatch"}
    exec(node["ezdm_code"].value(), g)
    g["_node"] = lambda: node
    g[func]()


def series(src, frames, label, W, H):
    """Per frame: far (90th pct) level, lower-third median, and the lower-third values for step change."""
    far, low, lows = [], [], []
    for f in frames:
        nuke.frame(f)
        path = "%s/%s.exr" % (TMP, label)
        w = nuke.nodes.Write(inputs=[src], file=path, file_type="exr", channels="depth")
        w["datatype"].setValue("32 bit float")
        nuke.execute(w, f, f)
        nuke.delete(w)
        r = nuke.nodes.Read(file=path)
        r["reload"].execute()
        allv, lo = [], []
        for j in range(40):
            y = (j + 0.5) * H / 40.0
            for i in range(40):
                v = r.sample("depth.Z", (i + 0.5) * W / 40.0, y)
                if v == v and v > 0:
                    allv.append(v)
                    if j < 13:
                        lo.append(v)
        nuke.delete(r)
        far.append(quantile(allv, 0.9))
        low.append(quantile(lo, 0.5))
        lows.append(lo)
    step = []
    for k in range(len(frames) - 1):
        a, b = lows[k], lows[k + 1]
        n = min(len(a), len(b))
        step.append(sum(abs(a[i] - b[i]) for i in range(n)) / n)
    return far, low, step


def main():
    t0 = time.time()
    nuke.scriptOpen(SRC)
    plate, depth = nuke.toNode("Crop1"), nuke.toNode("Read2")
    first, last = int(nuke.root()["first_frame"].value()), int(nuke.root()["last_frame"].value())
    frames = list(range(first, last + 1))
    fmt = plate.format()
    W, H = fmt.width(), fmt.height()
    add = nuke.nodes.AddChannels(inputs=[plate], channels="depth")
    cp = nuke.nodes.Copy(inputs=[add, depth])
    cp["from0"].setValue("rgba.red")
    cp["to0"].setValue("depth.Z")
    cp["name"].setValue("MoGeToDepthZ")
    nuke.nodePaste(GROUP)
    node = [n for n in nuke.allNodes() if n.knob("ezdm_code") is not None][0]
    nuke.addFormat("%d %d 1 ezdm_moge" % (W, H))
    node.setInput(0, cp)
    node.setInput(1, nuke.nodes.Constant(format="ezdm_moge", channels="rgba"))
    print("frames %d-%d, plate %dx%d, node %s" % (first, last, W, H, node["version"].value()))
    nuke.frame(first)
    far0, low0, step0 = series(cp, frames, "raw", W, H)
    print("RAW        far-level jitter %.4f, lower-third median jitter %.4f, lower-third mean |step| %.4f" % (
        jitter(far0), jitter(low0), sum(step0) / len(step0)))
    run_code(node, "stabilise_button")
    print("READOUT:", node["readout"].value())
    print("DETAILS:", node["readout_details"].value())
    print("ml_scale %g, stab_window %d, keys on ml_gain: %s" % (
        node["ml_scale"].value(), node["stab_window"].value(), node["ml_gain"].isAnimated()))
    gains = [node["ml_gain"].getValueAt(f) for f in frames]
    print("gain range %.3f..%.3f" % (min(gains), max(gains)))
    far1, low1, step1 = series(node, frames, "stab", W, H)
    print("STABILISED far-level jitter %.4f, lower-third median jitter %.4f, lower-third mean |step| %.4f" % (
        jitter(far1), jitter(low1), sum(step1) / len(step1)))
    nuke.frame(first)
    run_code(node, "suggest_edge_button")
    print("EDGE READOUT:", node["readout"].value())
    print("EDGE DETAILS:", node["readout_details"].value())
    print("edge reach %d detail %d crisp %.1f" % (node["edge_radius"].value(), node["edge_detail"].value(), node["edge_crisp"].value()))
    node["edge_on"].setValue(True)
    far2, low2, step2 = series(node, frames, "stabedge", W, H)
    print("STAB+EDGE  far-level jitter %.4f, lower-third median jitter %.4f, lower-third mean |step| %.4f" % (
        jitter(far2), jitter(low2), sum(step2) / len(step2)))
    if not OUT:
        print("NOT saved (set EZDM_MOGE_OUT to save a copy); total %.0f s" % (time.time() - t0))
    else:
        if os.path.exists(OUT):
            raise RuntimeError("%s already exists; not overwriting" % OUT)
        nuke.scriptSaveAs(OUT)
        print("saved %s; total %.0f s" % (OUT, time.time() - t0))


main()
