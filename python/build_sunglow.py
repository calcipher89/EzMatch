"""Write groups/EzSunGlow_group.nk and gizmos/EzSunGlow.gizmo.

Plain Python, no Nuke needed (Nuke nodes only, no BlinkScript, so there is no kernel hash):

    python3 python/build_sunglow.py

EzSunGlow is the camera's share of a bright sun: the glare a lens and sensor add round it (a
tight core glow and a wide bloom) and a soft shoulder that rolls the brightest values into
white the way film and sensors do. Put it last, on the final linear comp. Every amount at 0
passes the image through exactly.

Input: 0 the linear comp. Alpha passes through untouched.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
import node_layout  # noqa: E402
from build_group import q  # noqa: E402

# Shown on the node; bump it with each release.
VERSION = "0.1.0"

GROUP_PATH = os.path.join(ROOT, "groups", "EzSunGlow_group.nk")
GIZMO_PATH = os.path.join(ROOT, "gizmos", "EzSunGlow.gizmo")

VIEWS = ["Result", "Glow only"]

# The knobs EzMatch's match buttons move (the Easy ones, on the first tab).
EASY = [("core", "sun core", 0, 2, 0.0,
         "Tight glow straight round the sun, as a lens spreads it. Grows the white core."),
        ("core_size", "core size (% width)", 0.1, 5, 1.5, "How far the core glow reaches, in percent of the image width."),
        ("bloom", "bloom", 0, 2, 0.0, "Wide, soft glare round the sun, over the sky and land."),
        ("bloom_size", "bloom size (% width)", 1, 40, 8.0, "How far the bloom reaches, in percent of the image width."),
        ("shoulder", "shoulder", 0, 1, 0.0,
         "Rolls the brightest values smoothly into white instead of clipping them, keeping their colour. "
         "0 leaves the values as they are.")]


def knob_lines():
    k = []
    add = k.append
    add('addUserKnob {20 ezsunglow l EzSunGlow}')
    add('addUserKnob {26 intro l "" +STARTLINE T %s}'
        % q("Put this last, on the linear comp. Raise <b>sun core</b> and <b>bloom</b> to grow the glare round "
            "the sun; <b>shoulder</b> rolls the brightest values into white. All at 0 changes nothing."))
    add('addUserKnob {4 view t %s M {%s}}' % (
        q("Result: the comp with the glow. Glow only: just the light this node adds."),
        " ".join('"%s"' % v for v in VIEWS)))
    add('addUserKnob {26 easy_div l Easy}')
    for name, label, lo, hi, default, tip in EASY:
        add('addUserKnob {7 %s l %s t %s R %g %g}' % (name, q(label), q(tip), lo, hi))
        add('%s %g' % (name, default))
    add('addUserKnob {20 advanced l Advanced n 1}')
    add('addUserKnob {7 threshold t %s R 0 4}'
        % q("Light brighter than this (linear) glows in full. 1 is white: the sun and what clips round it."))
    add('threshold 1')
    add('addUserKnob {7 softness t %s R 0 0.99}'
        % q("How gently light below the threshold joins the glow: 0 is a hard cut at the threshold, 0.5 "
            "starts at half of it. Soft keeps the glow from showing a hard-edged disc."))
    add('softness 0.5')
    add('addUserKnob {18 tint t %s}' % q("Colour of the glow. A lens's glare usually takes the sun's colour, so 1 is right "
                                         "most of the time."))
    add('tint 1')
    add('addUserKnob {7 white_point l "white point" t %s R 0.5 4}'
        % q("Where the shoulder ends: the value it rolls the highlights into."))
    add('white_point 1')
    add('addUserKnob {20 endGroup n -1}')
    add('addUserKnob {20 about l About}')
    add('addUserKnob {26 version l version T %s}' % q("EzSunGlow " + VERSION))
    return k


LUM = "(0.2126*r+0.7152*g+0.0722*b)"


def nodes():
    """(name, class, [input names], [knob lines]) in creation order. Two-input merges take B first."""
    glow = "B%s + parent.%s*parent.tint.%s*A%s"
    shoulder = "parent.shoulder <= 0 ? %s : %s*f/max(m, 1e-9)"
    return [
        ("src", "Input", [], ["inputs 0"]),
        # What glows: each pixel's light above the threshold, in its own colour.
        # A soft knee (smoothstep from threshold*(1-softness) to the threshold), so lowering the
        # threshold grows a soft glow instead of a hard-edged disc.
        ("Bright", "Expression", ["src"],
         ["temp_name0 L", "temp_expr0 %s" % q(LUM),
          "temp_name1 lo", "temp_expr1 %s" % q("parent.threshold*(1 - clamp(parent.softness, 0, 0.99))"),
          "temp_name2 u", "temp_expr2 %s" % q("clamp((L - lo)/max(parent.threshold - lo, 1e-6), 0, 1)"),
          "channel3 none"] +
         ["expr%d %s" % (i, q("%s*u*u*(3 - 2*u)" % c)) for i, c in enumerate("rgb")]),
        ("CoreBlur", "Blur", ["Bright"],
         ["channels rgb", 'size {{"max(parent.core_size*input.width/100, 0)"}}', "disable {{parent.core==0}}"]),
        ("BloomBlur", "Blur", ["Bright"],
         ["channels rgb", 'size {{"max(parent.bloom_size*input.width/100, 0)"}}', "disable {{parent.bloom==0}}"]),
        ("AddCore", "MergeExpression", ["src", "CoreBlur"],
         ["inputs 2", "channel3 none"] +
         ["expr%d %s" % (i, q(glow % (c, "core", c, c))) for i, c in enumerate("rgb")]),
        ("AddBloom", "MergeExpression", ["AddCore", "BloomBlur"],
         ["inputs 2", "channel3 none"] +
         ["expr%d %s" % (i, q(glow % (c, "bloom", c, c))) for i, c in enumerate("rgb")]),
        # Colour-keeping shoulder on the brightest channel: values up to the knee k stay as they
        # are; above it a parabola eases them into the white point, reaching it (slope 0) at
        # k + 2*(white point - k), so the brightest values still clip to white.
        ("Shoulder", "Expression", ["AddBloom"],
         ["temp_name0 m", "temp_expr0 %s" % q("max(r, max(g, b))"),
          "temp_name1 k", "temp_expr1 %s" % q("parent.white_point*(1 - parent.shoulder)"),
          "temp_name2 f",
          "temp_expr2 %s" % q("m <= k ? m : m >= 2*parent.white_point - k ? parent.white_point : "
                              "m - (m - k)*(m - k)/max(4*(parent.white_point - k), 1e-6)"),
          "channel3 none"] +
         ["expr%d %s" % (i, q(shoulder % (c, c))) for i, c in enumerate("rgb")]),
        ("GlowOnly", "MergeExpression", ["Shoulder", "src"],
         ["inputs 2", "channel3 none"] + ["expr%d %s" % (i, q("B%s - A%s" % (c, c))) for i, c in enumerate("rgb")]),
        ("ViewOutput", "Switch", ["Shoulder", "GlowOnly"], ["inputs 2", "which {{parent.view}}"]),
        ("Output1", "Output", ["ViewOutput"], []),
    ]


MODULES = [
    ("Input", 0x4a5a6aff, r"src"),
    ("Glow (light above the threshold, blurred and added back)", 0x5a5a3aff, r"Bright|CoreBlur|BloomBlur|AddCore|AddBloom"),
    ("Shoulder", 0x3a5a4aff, r"Shoulder"),
    ("Output", 0x6a4a4aff, r"GlowOnly|ViewOutput|Output\d*"),
]
HINTS = {"modules": MODULES, "left": [], "labels": {"ViewOutput": "view"}, "direct": []}


def write(path, kind):
    out = ["version 15.1 v3", "%s {" % kind, " name EzSunGlow1", " tile_color 0xc89a3aff",
           " note_font_size 14"]
    out += [" " + line for line in knob_lines()]
    out.append("}")
    var = {}
    for name, cls, ins, knobs in nodes():
        for i in reversed(ins):
            out.append("push $" + var[i])
        out.append(" %s {" % cls)
        for line in knobs:
            out.append("  " + line)
        out.append("  name " + name)
        out.append("  xpos 0")
        out.append("  ypos 0")
        out.append(" }")
        var[name] = "N%08x" % (0x2e800000 + len(var))
        out.append("set %s [stack 0]" % var[name])
    out.append("end_group")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("\n".join(out) + "\n")
    problems = node_layout.apply_nk(path, **HINTS)
    for p in problems:
        print("%s: %s" % (path, p))
    print("wrote %s (%d layout problems)" % (os.path.relpath(path, ROOT), len(problems)))
    return problems


if __name__ == "__main__":
    bad = write(GROUP_PATH, "Group") + write(GIZMO_PATH, "Gizmo")
    sys.exit(1 if bad else 0)
