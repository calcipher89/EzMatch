"""The Blink edge detail kernel against the stock-node chain, in NukeX, on the synthetic hair scene.
Run: Nuke15.1.exe --nukex -i -t tests/nuke_edge_blink.py groups/EzDepthMatch_blink_group.nk
(the stock group groups/EzDepthMatch_group.nk is loaded for the comparison)."""
import math
import os
import sys
import time
import nuke

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nuke_edge as T

BLINK = T.GROUP
STOCK = os.path.join(os.path.dirname(os.path.dirname(BLINK)), "groups", "EzDepthMatch_group.nk")
N = T.N


def setup(path, truth, both, cg):
    T.GROUP = path
    node = T.load()
    node.setInput(0, both)
    node.setInput(1, cg)
    node["ml_chan"].setValue("rgba.alpha")
    node["match_hold"].setValue(False)
    for k, v in (("ml_1", 0.0), ("z_1", 10.0), ("ml_2", 0.9), ("z_2", 60.0)):
        node[k].setValue(v)
    for i in range(3, 13):
        node["ml_%d" % i].setValue(3 + i)
    return node


def main():
    nuke.root()["first_frame"].setValue(1)
    nuke.root()["last_frame"].setValue(1)
    nuke.frame(1)
    truth, both = T.scene()
    cg = nuke.nodes.Constant(format="ezdm_edge", channels="rgba")
    blink = setup(BLINK, truth, both, cg)
    stock = setup(STOCK, truth, both, cg)
    T.check("Blink" in blink["version"].value(), "loaded the Blink variant (%s)" % blink["version"].value())
    pa = blink.node("EdgeBlink0")["EzDepthEdge_pixel_aspect"].value()
    T.check(abs(pa - 1.0) < 1e-6, "pixel aspect expression reads 1 on a square-pixel format (%.3f)" % pa)
    tr = T.render(truth, "btruth", "rgba")
    pts = []
    for y in range(0, N, 2):
        for x in range(0, N, 2):
            pts.append((x + 0.5, y + 0.5, math.hypot(x + 0.5 - 128, y + 0.5 - 110)))
    A = [tr.sample("red", x, y) for x, y, r in pts]
    Z = lambda a: 10 + 50 * (1 - a)
    out = {}
    for name, node, on in (("stock off", stock, False), ("blink off", blink, False), ("stock on", stock, True),
                           ("blink on", blink, True)):
        node["edge_on"].setValue(on)
        t0 = time.time()
        r = T.render(node, name.replace(" ", "_"), "depth")
        out[name] = [r.sample("depth.Z", x, y) for x, y, p in pts]
        print("%-10s rendered in %.1f s" % (name, time.time() - t0))
    d_off = max(abs(a - b) for a, b in zip(out["stock off"], out["blink off"]))
    T.check(d_off < 1e-4, "edge detail off: Blink variant == stock (worst %.2g)" % d_off)
    T.check(not any(v != v for v in out["blink on"]), "Blink on: no NaN")

    def stats(D):
        band = [i for i, p in enumerate(pts) if 50 < p[2] < 105 and p[1] > 32]
        be = sum(abs(D[i] - Z(A[i])) for i in band) / len(band)
        xs = [(60 - D[i]) / 50 for i in band]
        ys = [A[i] for i in band]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        c = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / math.sqrt(
            sum((a - mx) ** 2 for a in xs) * sum((b - my) ** 2 for b in ys))
        return be, c
    bo, co = stats(out["stock off"])
    bs, cs = stats(out["stock on"])
    bb, cb = stats(out["blink on"])
    print("off: band error %.3f hair %.3f | stock on: %.3f %.3f | blink on: %.3f %.3f" % (bo, co, bs, cs, bb, cb))
    mean_diff = sum(abs(a - b) for a, b in zip(out["stock on"], out["blink on"])) / len(pts)
    print("mean |stock - blink| on %.4f depth units" % mean_diff)
    T.check(bb <= 0.8 * bo and cb > co, "Blink edge detail cuts the band error and improves the hair match")
    T.check(abs(bb - bs) <= 0.15 * bs and abs(cb - cs) <= 0.02, "Blink metrics within 15%% / 0.02 of the stock chain (%.3f vs %.3f)" % (bb, bs))
    T.check(mean_diff < 0.3, "Blink and stock depth agree (mean difference %.4f)" % mean_diff)
    # CPU renders of a range with edge detail on crashed Nuke when the kernels were vectorised: they must not be,
    # and a range must render several times in a row (a crash ends this test, so reaching the end is the check).
    for i in range(3):
        T.check(blink.node("EdgeBlink%d" % i)["vectorize"].value() == 0, "EdgeBlink%d is not vectorised" % i)
    blink["edge_on"].setValue(True)
    nuke.root()["last_frame"].setValue(12)
    for rep in range(3):
        w = nuke.nodes.Write(inputs=[blink], file=os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_blink_range.####.exr").replace("\\", "/"),
                             file_type="exr", channels="depth")
        nuke.execute(w, 1, 12)
        nuke.delete(w)
        T.check(True, "range render %d of 3 (12 frames, edge detail on) finished" % (rep + 1))
    print("\n%s" % ("FAILED %d" % len(T.FAILS) if T.FAILS else "ALL PASS"))
    if T.FAILS:
        sys.exit(1)


main()
