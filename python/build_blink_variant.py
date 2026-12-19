"""Build groups/EzDepthMatch_blink_group.nk and gizmos/EzDepthMatch_blink.gizmo, in NukeX:

    Nuke15.1.exe --nukex -t python/build_blink_variant.py

The same node as EzDepthMatch, with the edge detail stage run by blink/EzDepthEdge.blink (three BlinkScript
passes) instead of the stock-node Edge* chain. It must be built inside NukeX: a BlinkScript's kernel hash
is made by Nuke when the kernel compiles, and a hand-written or stale hash loads but silently cancels
every render. Run build_depthmatch.py first (this loads groups/EzDepthMatch_group.nk). The edge views
still show the stock chain's matte (the same maths)."""
import os
import sys
import nuke

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "groups", "EzDepthMatch_group.nk")
P = "EzDepthEdge_"  # a BlinkScript names its parameter knobs <kernel>_<param>
KERNEL = os.path.join(ROOT, "blink", "EzDepthEdge.blink").replace("\\", "/")
GROUP_PATH = os.path.join(ROOT, "groups", "EzDepthMatch_blink_group.nk")
GIZMO_PATH = os.path.join(ROOT, "gizmos", "EzDepthMatch_blink.gizmo")


def compiled(name, source_file):
    """A BlinkScript compiled from a file (terminal Nuke only compiles a kernel loaded from a file); the
    file is then cleared, so the node keeps the source and needs no file."""
    n = nuke.nodes.BlinkScript(name=name)
    n["kernelSourceFile"].setValue(source_file)
    n["reloadKernelSourceFile"].execute()
    n["recompile"].execute()
    n["kernelSourceFile"].setValue("")
    return n


def build():
    nuke.nodePaste(BASE)
    g = [n for n in nuke.allNodes() if n.Class() == "Group" and n.knob("ezdm_code") is not None][0]
    g["version"].setValue(g["version"].value() + " (Blink edge detail)")
    with g:
        edge_in, switch = nuke.toNode("EdgeIn"), nuke.toNode("EdgeSwitch")
        ks = []
        for i, name in enumerate(("EdgeBlink0", "EdgeBlink1", "EdgeBlink2")):
            k = compiled(name, KERNEL)
            print("%s knobs: %s" % (name, ", ".join(sorted(x for x in k.knobs() if x.startswith(P)))))
            # CPU renders of this kernel crashed Nuke when vectorised (most 40-frame renders); scalar is exact and stable
            k["vectorize"].setValue(False)
            k[P + "stage"].setValue(i)
            k[P + "reach"].setExpression("parent.edge_radius")
            k[P + "detail"].setExpression("parent.edge_detail")
            k[P + "crisp"].setExpression("parent.edge_crisp")
            k[P + "strength"].setExpression("parent.edge_strength")
            k[P + "span"].setExpression("max(parent.edge_span, 1e-3)/parent.ml_scale")
            k[P + "ramp"].setExpression("parent.edge_ramp")
            k[P + "pixel_aspect"].setExpression("format.pixel_aspect")
            k["xpos"].setValue(edge_in["xpos"].value() + 360)
            k["ypos"].setValue(edge_in["ypos"].value() + 60 * (i + 1))
            ks.append(k)
        ks[0].setInput(0, edge_in)
        ks[0].setInput(1, edge_in)
        ks[1].setInput(0, ks[0])
        ks[1].setInput(1, ks[0])
        ks[2].setInput(0, edge_in)
        ks[2].setInput(1, ks[1])
        switch.setInput(1, ks[2])
    for n in nuke.selectedNodes():
        n.setSelected(False)
    g.setSelected(True)
    nuke.nodeCopy(GROUP_PATH)
    with open(GROUP_PATH) as f:
        text = f.read()
    # nodeCopy drops +DO_NOT_WRITE from the channel menus. They must not be saved: they list the input's channels, so a
    # saved value such as rgba.red is a bad value when a script reopens and the menu is rebuilt with only depth.Z.
    for k in ("ml_channel", "cg_channel"):
        a = " addUserKnob {4 %s l " % k
        assert text.count(a) == 1, k
        i = text.index(a)
        j = text.index(" M {", i)
        if "+DO_NOT_WRITE" not in text[i:j]:
            text = text[:j] + " +DO_NOT_WRITE" + text[j:]
    with open(GROUP_PATH, "w") as f:
        f.write(text)
    lines = [l for l in text.splitlines() if not l.startswith(("set cut_paste_input", "push $cut_paste_input"))]
    gizmo = "\n".join(lines).replace("\nGroup {", "\nGizmo {", 1)
    if "Gizmo {" not in gizmo:
        gizmo = gizmo.replace("Group {", "Gizmo {", 1)
    with open(GIZMO_PATH, "w") as f:
        f.write(gizmo + "\n")
    print("wrote " + GROUP_PATH)
    print("wrote " + GIZMO_PATH)


build()
