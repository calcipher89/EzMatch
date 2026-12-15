"""EzDepthMatch edge detail end to end in NukeX (synthetic: a head with hair strands, ML = its matte blurred and
shifted, plate = the sharp matte). Run: Nuke15.1.exe --nukex -i -t tests/nuke_edge.py groups/EzDepthMatch_group.nk"""
import math
import os
import sys
import time
import nuke

GROUP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "groups/EzDepthMatch_group.nk")
N = 256
FAILS = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def expr(inp, e0, e1=None, e2=None, e3=None, temps=()):
    n = nuke.nodes.Expression(inputs=[inp])
    for i, (k, v) in enumerate(temps):
        n["temp_name%d" % i].setValue(k)
        n["temp_expr%d" % i].setValue(v)
    for i, e in enumerate((e0, e1, e2, e3)):
        if e is None:
            n["channel%d" % i].setValue(["rgba.red", "rgba.green", "rgba.blue", "rgba.alpha"][i])
        else:
            n["channel%d" % i].setValue(["rgba.red", "rgba.green", "rgba.blue", "rgba.alpha"][i])
            n["expr%d" % i].setValue(e)
    return n


def scene():
    nuke.addFormat("%d %d 1 ezdm_edge" % (N, N))
    base = nuke.nodes.Constant(format="ezdm_edge", channels="rgba")
    base["color"].setValue([0, 0, 0, 1])
    temps = (("dx", "x - 128"), ("dy", "y - 110"), ("r", "sqrt(dx*dx + dy*dy)"),
             ("hair", "(r >= 58 && r < 95) ? 0.8*pow(max(0, cos(30*atan2(dy, dx) + r*0.12)), 20) : 0"))
    truth = expr(base, "max(clamp(60 - r, 0, 1), hair)", None, None, None, temps)
    PL = "r*0.1 + (1-r)*(0.75 + 0.1*sin(x/7))*(y < 30 ? 0.6 + 0.4*sin(x/3)*sin(y/3) : 1)"
    plate = expr(truth, PL, PL, PL, "1")
    blur = nuke.nodes.Blur(inputs=[truth], size=4)
    shift = nuke.nodes.Transform(inputs=[blur])
    shift["translate"].setValue([2, 0])
    ml = expr(shift, "y < 30 ? 0.7 - 0.2*y/30 : 0.9*(1 - r)")
    both = nuke.nodes.Copy(inputs=[plate, ml])
    both["from0"].setValue("rgba.red")
    both["to0"].setValue("rgba.alpha")
    return truth, both


def load():
    before = set(n.name() for n in nuke.allNodes())
    if GROUP.endswith(".gizmo"):
        nuke.pluginAddPath(os.path.dirname(GROUP).replace("\\", "/"))
        nuke.createNode(os.path.splitext(os.path.basename(GROUP))[0], inpanel=False)
    else:
        nuke.nodePaste(GROUP)
    return [n for n in nuke.allNodes() if n.name() not in before and n.knob("ezdm_code") is not None][0]


def run_code(node, func):
    g = {"nuke": nuke, "__name__": "ezdepthmatch"}
    exec(node["ezdm_code"].value(), g)
    g["_node"] = lambda: node
    g[func]()
    return g


def render(src, tag, channels):
    path = os.path.join(os.environ.get("TEMP", "/tmp"), "ezdm_edge_%s.exr" % tag).replace("\\", "/")
    w = nuke.nodes.Write(inputs=[src], file=path, file_type="exr", channels=channels)
    w["datatype"].setValue("32 bit float")
    nuke.execute(w, 1, 1)
    nuke.delete(w)
    r = nuke.nodes.Read(file=path)
    r["reload"].execute()
    return r


def main():
    t0 = time.time()
    nuke.root()["first_frame"].setValue(1)
    nuke.root()["last_frame"].setValue(1)
    nuke.frame(1)
    truth, both = scene()
    node = load()
    node.setInput(0, both)
    cg = nuke.nodes.Constant(format="ezdm_edge", channels="rgba")
    node.setInput(1, cg)
    print("loaded %s (%s)" % (node.name(), node["version"].value()))
    check(not node["edge_on"].value(), "edge detail is off by default")
    node["ml_chan"].setValue("rgba.alpha")
    node["match_hold"].setValue(False)
    for k, v in (("ml_1", 0.0), ("z_1", 10.0), ("ml_2", 0.9), ("z_2", 60.0)):
        node[k].setValue(v)
    for i in range(3, 13):
        node["ml_%d" % i].setValue(3 + i)
    tr = render(truth, "truth", "rgba")
    mlr = render(both, "ml", "rgba")
    off = render(node, "off", "depth")
    node["edge_on"].setValue(True)
    on = render(node, "on", "depth")
    pts = []
    for y in range(0, N, 2):
        for x in range(0, N, 2):
            r = math.hypot(x + 0.5 - 128, y + 0.5 - 110)
            pts.append((x + 0.5, y + 0.5, r))
    A = [tr.sample("red", x, y) for x, y, r in pts]
    Z = lambda a: 10 + 50 * (1 - a)
    M = [mlr.sample("alpha", x, y) for x, y, r in pts]
    O = [off.sample("depth.Z", x, y) for x, y, r in pts]
    E = [on.sample("depth.Z", x, y) for x, y, r in pts]
    worst = max(abs(o - (10 + 50 * m / 0.9)) for o, m in zip(O, M))
    check(worst < 1e-3, "off: depth is the plain curve of the ML (worst %.2g)" % worst)
    check(not any(v != v for v in E), "on: no NaN")

    def stats(D):
        band = [i for i, p in enumerate(pts) if 50 < p[2] < 105 and p[1] > 32]
        inner = [i for i, p in enumerate(pts) if p[2] < 40]
        bg = [i for i, p in enumerate(pts) if p[2] > 125]
        be = sum(abs(D[i] - Z(A[i])) for i in band) / len(band)
        ie = sum(abs(D[i] - Z(A[i])) for i in inner + bg) / len(inner + bg)
        xs = [(60 - D[i]) / 50 for i in band]
        ys = [A[i] for i in band]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        c = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / math.sqrt(
            sum((a - mx) ** 2 for a in xs) * sum((b - my) ** 2 for b in ys))
        return be, ie, c

    b0, i0, c0 = stats(O)
    print("off: band error %.3f, interior error %.3f, hair match %.3f" % (b0, i0, c0))
    node["edge_radius"].setValue(12)
    node["edge_detail"].setValue(6)
    node["edge_crisp"].setValue(4)
    for nm in ("EdgeIn", "EdgeFar", "EdgeNear", "EdgeNF2", "EdgeM0", "EdgeBlur1", "EdgeAB", "EdgeBlur2", "EdgeOut"):
        inner = node.node(nm)
        for (px, py) in ((128, 170), (140, 190)):
            print("DBG %-9s (%d,%d) r=%.4f g=%.4f b=%.4f a=%.4f" % (
                nm, px, py, inner.sample("red", px + 0.5, py + 0.5), inner.sample("green", px + 0.5, py + 0.5),
                inner.sample("blue", px + 0.5, py + 0.5), inner.sample("alpha", px + 0.5, py + 0.5)))
    best = None
    for rad in (12, 24, 40):
        for det in (3, 6):
            for crisp in (2, 4):
                node["edge_radius"].setValue(rad)
                node["edge_detail"].setValue(det)
                node["edge_crisp"].setValue(crisp)
                e = render(node, "sw", "depth")
                D = [e.sample("depth.Z", x, y) for x, y, r in pts]
                b, i_, c = stats(D)
                print("on reach %2d detail %d crisp %d: band error %.3f, interior %.3f, hair match %.3f, depth %.2f..%.2f" % (
                    rad, det, crisp, b, i_, c, min(D), max(D)))
                if best is None or b < best[0]:
                    best = (b, i_, c, rad, det, crisp, min(D), max(D))
                nuke.delete(e)
    b1, i1, c1, rad, det, crisp, lo, hi = best
    print("best: reach %d detail %d crisp %d" % (rad, det, crisp))
    node["edge_radius"].setValue(rad)
    node["edge_detail"].setValue(det)
    node["edge_crisp"].setValue(crisp)
    check(b1 <= 0.8 * b0, "edge detail cuts the band error by 20%% or more (%.3f -> %.3f)" % (b0, b1))
    check(c1 > c0, "hair matches the true matte better (%.3f -> %.3f)" % (c0, c1))
    check(i1 <= i0 + 0.5, "inside objects and background unchanged (%.3f -> %.3f)" % (i0, i1))
    check(lo >= 10 - 0.05 and hi <= 60 + 0.05, "no halo: depth stays between near and far (%.2f..%.2f)" % (lo, hi))
    fl = [i for i, p in enumerate(pts) if p[1] < 18]
    leak = sum(abs(E[i] - O[i]) for i in fl) / len(fl)
    print("floor ramp (textured plate, no edge): mean change %.4f depth units" % leak)
    check(leak < 0.15, "a textured floor ramp is left alone (change %.4f)" % leak)
    node["edge_ramp"].setValue(False)
    e2 = render(node, "noramp", "depth")
    leak2 = sum(abs(e2.sample("depth.Z", pts[i][0], pts[i][1]) - O[i]) for i in fl[::5]) / len(fl[::5])
    print("same with ignore ramps off: %.4f" % leak2)
    check(leak2 > 5 * max(leak, 1e-3), "ignore ramps is what protects the floor (off: %.4f)" % leak2)
    node["edge_ramp"].setValue(True)
    # Views: matte colours the band, change view shows the moved depth; both leave the depth alone elsewhere.
    node["edge_on"].setValue(True)
    node["view"].setValue("Edge matte")
    vm = render(node, "vm", "rgb")
    node["view"].setValue("Edge change")
    vc = render(node, "vc", "rgb")
    node["view"].setValue("Result")
    bx, by = None, None
    best_c = 0
    for (x, y, r_) in pts:
        if 50 < r_ < 100 and y > 40:
            c = abs(vm.sample("red", x, y) - vm.sample("blue", x, y))
            if c > best_c:
                best_c, bx, by = c, x, y
    check(best_c > 0.3, "edge matte view colours the band orange / blue (%.2f)" % best_c)
    check(abs(vm.sample("red", 5.5, 100.5) - vm.sample("blue", 5.5, 100.5)) < 1e-3, "edge matte view is grey away from edges")
    ch = max(abs(vc.sample("red", x, y) - vc.sample("green", x, y)) + abs(vc.sample("blue", x, y) - vc.sample("green", x, y))
             for (x, y, r_) in pts if 50 < r_ < 100 and y > 40)
    check(ch > 0.1, "edge change view shows the moved depth (%.2f)" % ch)
    check(abs(vc.sample("red", 5.5, 100.5) - vc.sample("blue", 5.5, 100.5)) < 1e-3, "edge change view is grey away from edges")
    # Highlight limit: capping the guide doesn't break the result.
    node["edge_hl"].setValue(2.0)
    hl = render(node, "hl", "depth")
    Dh = [hl.sample("depth.Z", x, y) for x, y, r_ in pts]
    bh, ih, ch2 = stats(Dh)
    check(bh <= 0.9 * b0 and not any(v != v for v in Dh), "highlight limit 2 still helps (band error %.3f)" % bh)
    node["edge_hl"].setValue(0.0)
    # Suggested settings: close to the best of the sweep.
    node["edge_radius"].setValue(5)
    node["edge_detail"].setValue(2)
    node["edge_crisp"].setValue(1)
    run_code(node, "suggest_edge_button")
    sr, sd, sc = node["edge_radius"].value(), node["edge_detail"].value(), node["edge_crisp"].value()
    es = render(node, "sug", "depth")
    Ds = [es.sample("depth.Z", x, y) for x, y, r_ in pts]
    bs, is_, cs = stats(Ds)
    print("suggested: reach %d detail %d crisp %.1f -> band error %.3f, hair match %.3f (best %.3f)" % (sr, sd, sc, bs, cs, b1))
    check(bs <= 0.75 * b0 and bs <= 1.25 * b1, "suggested settings land near the best (%.3f vs best %.3f, off %.3f)" % (bs, b1, b0))
    node["edge_strength"].setValue(0)
    z = render(node, "zero", "depth")
    wz = max(abs(z.sample("depth.Z", x, y) - o) for (x, y, r), o in zip(pts[::7], O[::7]))
    check(wz < 1e-4, "strength 0 is the same as off (worst %.2g)" % wz)
    print("\n%s in %.0f s" % ("FAILED %d" % len(FAILS) if FAILS else "ALL PASS", time.time() - t0))


if __name__ == "__main__":
    main()
    if FAILS:
        sys.exit(1)
