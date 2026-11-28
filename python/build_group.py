"""Write groups/EzMatch_group.nk and gizmos/EzMatch.gizmo.

Plain Python, no Nuke needed (EzMatch has no BlinkScript, so there is no kernel hash):

    python3 python/build_group.py

The node is self-contained: ezmatch_lib.py and ezmatch_nuke.py are stored on it in the hidden
'ezmatch_code' knob and every button execs them, so it needs no init.py, menu.py or module on the
plugin path. The graph inside is laid out with node_layout.py (shared with the other ezTools).

Inputs: 0 comp (your result, the B pipe; passes through untouched), 1 ref (the reference).
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
import node_layout  # noqa: E402
from ezmatch_lib import DEFAULT_BANDS, PROXY_W  # noqa: E402

# Shown on the node; bump it with each release.
VERSION = "0.10.5"

GROUP_PATH = os.path.join(ROOT, "groups", "EzMatch_group.nk")
GIZMO_PATH = os.path.join(ROOT, "gizmos", "EzMatch.gizmo")

VIEWS = ["Comp", "Reference", "Split", "Side by Side", "Difference", "Regions (Reference)", "Regions (Comp)"]


def q(text):
    """A string quoted for a .nk file (TCL): brackets and braces escaped so nothing runs."""
    out = text.replace("\\", "\\\\").replace('"', '\\"').replace("[", "\\[")
    out = out.replace("{", "\\{").replace("}", "\\}").replace("\n", "\\n")
    return '"%s"' % out


def code():
    parts = []
    for name in ("ezmatch_lib.py", "ezmatch_nuke.py"):
        with open(os.path.join(ROOT, "python", name)) as f:
            src = f.read()
        if name == "ezmatch_nuke.py":
            src = src.replace("import nuke\n", "", 1)
        parts.append("# ---- %s\n%s" % (name, src))
    return "VERSION = %r\n\n" % VERSION + "\n\n".join(parts)


def builtin_looks():
    """looks/*.json (measured from our own renders only), as one JSON object by name."""
    import json
    folder = os.path.join(ROOT, "looks")
    out = {}
    if os.path.isdir(folder):
        for f in sorted(os.listdir(folder)):
            if f.endswith(".json"):
                with open(os.path.join(folder, f)) as fh:
                    look = json.load(fh)
                out[look["name"]] = look
    return json.dumps(out, sort_keys=True)


def button(func):
    """A button's script: load the stored code into its own namespace, then call func.
    (A button's script runs in the script's Python namespace; its names must not leak.)"""
    return ("def _ezmatch_run():\n"
            "    g = {'nuke': nuke, '__name__': 'ezmatch'}\n"
            "    exec(nuke.thisNode()['ezmatch_code'].value(), g)\n"
            "    g['%s']()\n"
            "_ezmatch_run()\n" % func)


KNOB_CHANGED = ("if nuke.thisKnob().name() in ('edit_regions', 'showPanel'):\n"
                "    _n = nuke.thisNode()\n"
                "    _r = _n['edit_regions'].value() == 'Reference'\n"
                "    for _k in ('horizon_l', 'horizon_r', 'sun', 'sun_in_frame'):\n"
                "        _n['ref_' + _k].setVisible(_r)\n"
                "        _n['comp_' + _k].setVisible(not _r)\n")


def knob_lines():
    k = []
    add = k.append
    add('addUserKnob {20 ezmatch l EzMatch}')
    add('addUserKnob {26 intro l "" +STARTLINE T %s}'
        % q("1. Plug your result into comp and the reference into ref. "
            "2. Press <b>detect regions</b> and check the horizon and sun handles in the Regions views. "
            "3. Pick the <b>starting look</b> nearest your shot (Aerial Day, Aerial Sunset) and press <b>apply starting look</b>, "
            "then press <b>match all</b>. "
            "4. Read the readout: each line says what is off and which Easy slider on which tool moves it. "
            "Nudge it, press <b>measure</b> again."))
    add('addUserKnob {4 view t %s M {%s}}' % (
        q("What the node shows. Comp passes your comp through untouched; Reference is the reference fitted "
          "to the comp's format; Split wipes between them at 'split'; Side by Side puts the comp left and "
          "the reference right; Difference shows red where the comp is brighter, blue where darker; the "
          "Regions views tint the zones being compared, with the horizon line and the rings round the sun."),
        " ".join('"%s"' % v for v in VIEWS)))
    add('addUserKnob {7 split t %s -STARTLINE R 0 1}' % q("Where the Split view wipes, from left (0) to right (1)."))
    add('split 0.5')
    add('addUserKnob {22 detect l "detect regions" t %s T %s +STARTLINE}'
        % (q("Finds the horizon and the sun in the reference and the comp and puts the handles there. On the "
             "comp it uses the depth channel when there is one. It says when it is unsure: then drag the "
             "handles in a Regions view."), q(button("detect_regions"))))
    add('addUserKnob {22 measure_btn l measure t %s T %s -STARTLINE}'
        % (q("Measures the same zones on both images and lists the biggest differences below, in words, with "
             "the knob to try. Nothing is changed on your nodes."), q(button("measure"))))
    add('addUserKnob {1 status l "" -STARTLINE +DISABLED}')
    add('status "press detect regions"')
    add('addUserKnob {26 readout_div l Readout}')
    add('addUserKnob {26 readout l "" +STARTLINE T "press measure"}')
    add('addUserKnob {3 readout_rows l "rows shown" t %s}' % q("How many of the biggest differences to list."))
    add('readout_rows 8')

    add('addUserKnob {26 match_div l Match}')
    add('addUserKnob {22 match_haze_btn l "match haze" t %s T %s +STARTLINE}'
        % (q("Moves the EzDepthHaze's Easy sliders (haze, exposure, warmth, glow) together until the far "
             "and mid land zones match the reference: their contrast, brightness against the sky, warmth, and "
             "how much brighter they are toward the sun. Each try re-renders the comp (up to 30 tries); Esc "
             "cancels. Run detect regions (and check the handles) first. Order: match sky, match haze, "
             "match clouds, then match sun glow."),
           q(button("match_haze"))))
    add('addUserKnob {22 undo_match_btn l "undo match" t %s T %s -STARTLINE}'
        % (q("Puts back the sliders the last match moved (Ctrl-Z works too)."), q(button("undo_match"))))
    add('addUserKnob {1 haze_node l "haze node" t %s -STARTLINE}'
        % q("The EzDepthHaze to drive. Empty: the nearest one above the comp input."))
    add('addUserKnob {22 match_sky_btn l "match sky" t %s T %s +STARTLINE}'
        % (q("Moves the EzAtmosScatter's Easy sliders (exposure, sky, haze, warmth, glow size, halo) together "
             "until the clear sky matches the reference: its brightness, how it brightens and warms toward the "
             "sun and the horizon, its green/magenta, and the glow rings round the sun. Press it first."),
           q(button("match_sky"))))
    add('addUserKnob {1 atmos_node l "atmos node" t %s -STARTLINE}'
        % q("The EzAtmosScatter to drive. Empty: the nearest one above the comp input. Several names (with "
            "spaces or commas) all get the same sliders, e.g. separate sky and haze atmos nodes."))
    add('addUserKnob {22 match_glow_btn l "match sun glow" t %s T %s +STARTLINE}'
        % (q("Moves the EzSunGlow's sun core and bloom (amount and size) together until the blown-out core "
             "of the sun, the glow rings round it and the sky beside it match the reference. Put the "
             "EzSunGlow last on the comp, and press this last."), q(button("match_glow"))))
    add('addUserKnob {1 sunglow_node l "sun glow node" t %s -STARTLINE}'
        % q("The EzSunGlow to drive. Empty: the nearest one above the comp input."))
    add('addUserKnob {22 match_clouds_btn l "match clouds" t %s T %s +STARTLINE}'
        % (q("Moves the EzCloudGen's Easy sliders (cover, softness, underside, lit) on its 'easy layer' together "
             "until the clouds in the sky match the reference: how much sky they cover, how dark their "
             "undersides and how bright their sunlit sides are against the clear sky round them, and how much "
             "of them is thin. It renders at draft quality and Quarter resolution while it tries, and puts "
             "them back after. Size and wisps stay yours. Press it after match sky."),
           q(button("match_clouds"))))
    add('addUserKnob {1 clouds_node l "clouds node" t %s -STARTLINE}'
        % q("The EzCloudGen to drive. Empty: the nearest one above the comp input. Pick the layer to move "
            "with its 'easy layer' menu."))
    add('addUserKnob {4 start_look l "starting look" t %s M {"Aerial Day" "Aerial Sunset"} +STARTLINE}'
        % q("A starting point for a kind of shot, set on every tool before match all. Aerial Day: a "
            "fair-weather day from high above (EzCloudGen: cumulus above the camera; EzSunGlow: the sun's core "
            "on). Aerial Sunset: from "
            "high above toward a low sun (EzAtmosScatter: thicker, taller haze; EzDepthHaze: its Aerial "
            "Sunset look; EzCloudGen: layer 1 off). From midday defaults the Easy sliders can't reach a sunset "
            "aerial."))
    add('addUserKnob {22 start_look_btn l "apply starting look" t %s T %s -STARTLINE}'
        % (q("Applies the starting look through each tool's own look (EzAtmosScatter 1.3+, EzDepthHaze "
             "1.13+), centring their Easy sliders on it. 'undo match' doesn't undo it: use Nuke's undo."),
           q(button("start_from_look"))))
    add('addUserKnob {22 match_all_btn l "match all" t %s T %s +STARTLINE}'
        % (q("Matches sky and haze together first (the sky's exposure and warmth, the haze's amount and "
             "warmth: the haze veils the sky and the sky lights the haze), then the clouds, the rest of the "
             "sky, the rest of the haze and the sun glow, skipping the tools that aren't there; the sky and "
             "glow steps try with the clouds off. A step already within 5% doesn't run. Then sky and haze "
             "together once more where they still miss by over 5%. 'undo match' puts every slider back."),
           q(button("match_all"))))
    add('addUserKnob {7 match_budget l "time per match" t %s -STARTLINE R 5 120}'
        % q("Seconds each match may take. When it runs out the match keeps the best it found and says so."))
    add('match_budget 30')
    add('addUserKnob {1 match_undo +INVISIBLE}')
    add('addUserKnob {1 match_jac +INVISIBLE}')
    add('addUserKnob {1 match_log +INVISIBLE}')

    add('addUserKnob {26 looks_div l Looks}')
    add('addUserKnob {4 target t %s M {"Reference input" "Saved look"}}'
        % q("What the comp is measured and matched against: the reference plugged into ref, or the numbers "
            "of a loaded look (no reference needed)."))
    add('addUserKnob {4 looks t %s -STARTLINE M {"(press refresh)"}}'
        % q("Looks to start from: Built-in (come with the node), Node (saved in this node, so in the script), "
            "User (your folder) and Studio (the show's folder). A look is a matched shot's numbers and "
            "sliders: no pictures."))
    add('addUserKnob {22 refresh_looks_btn l refresh t %s T %s -STARTLINE}'
        % (q("Lists the looks again."), q(button("refresh_looks"))))
    add('addUserKnob {22 load_look_btn l "load look" t %s T %s +STARTLINE}'
        % (q("Makes the picked look the target ('target' becomes Saved look) and shows its card. Then measure "
             "or match as usual, or press match to look."), q(button("load_look"))))
    add('addUserKnob {22 match_look_btn l "match to look" t %s T %s -STARTLINE}'
        % (q("Matches every tool to the loaded look (match all against its numbers). The sliders are re-found "
             "for this shot; the look's own slider values are on its card."), q(button("match_look"))))
    add('addUserKnob {22 delete_look_btn l "delete look" t %s T %s -STARTLINE}'
        % (q("Deletes the picked Node, User or Studio look (a file keeps a copy in .backup)."),
           q(button("delete_look"))))
    add('addUserKnob {26 look_card l "" +STARTLINE T "no look loaded"}')
    add('addUserKnob {1 look_name l "look name" t %s}'
        % q("The name to save the look under."))
    add('addUserKnob {4 save_to l "save to" t %s -STARTLINE M {Node User Studio}}'
        % q("Node: inside this node (goes with the script). User: your looks folder. Studio: the show's."))
    add('addUserKnob {22 save_look_btn l "save look" t %s T %s -STARTLINE}'
        % (q("Saves the reference's numbers (from the last measure, or the loaded look), the sliders the "
             "matches set and what they left over. Measure and match first."), q(button("save_look"))))
    add('addUserKnob {43 look_notes l notes t %s}' % q("Notes kept on the look's card."))
    add('addUserKnob {1 user_looks_dir l "user looks folder" t %s}'
        % q("Your looks folder. $EZLOOKS_USER wins when set."))
    add('user_looks_dir ~/.nuke/ezlooks')
    add('addUserKnob {1 studio_looks_dir l "studio looks folder" t %s}'
        % q("The show's looks folder; [getenv JOB] and $VAR work. $EZLOOKS_STUDIO wins when set."))
    add('studio_looks_dir %s' % q("[getenv JOB]/ezlooks"))
    add('addUserKnob {1 look_target +INVISIBLE}')
    add('addUserKnob {1 node_looks +INVISIBLE}')
    add('addUserKnob {1 builtin_looks +INVISIBLE}')
    add('builtin_looks %s' % q(builtin_looks()))
    add('addUserKnob {26 regions_div l Regions}')
    add('addUserKnob {4 edit_regions l "handles for" t %s M {Reference Comp}}'
        % q("Which image's handles show in the viewer. Look at the matching Regions view while you drag them."))
    for side, label in (("ref", "reference"), ("comp", "comp")):
        add('addUserKnob {12 %s_horizon_l l "%s horizon left" t %s}'
            % (side, label, q("A point on the %s's horizon (the skyline of the far land), towards the left." % label)))
        add('addUserKnob {12 %s_horizon_r l "right" t %s -STARTLINE}'
            % (side, q("A point on the %s's horizon, towards the right." % label)))
        add('addUserKnob {12 %s_sun l "%s sun" t %s}'
            % (side, label, q("The centre of the sun in the %s. Out of frame: put it just outside, on its side." % label)))
        add('addUserKnob {6 %s_sun_in_frame l "in frame" -STARTLINE}' % side)
        add('%s_sun_in_frame true' % side)
    add('ref_horizon_l {192 540}')
    add('ref_horizon_r {1728 540}')
    add('ref_sun {960 720}')
    add('comp_horizon_l {192 540}')
    add('comp_horizon_r {1728 540}')
    add('comp_sun {960 720}')
    add('addUserKnob {7 far_band l "far band" t %s R 0 0.2}'
        % q("How far below the horizon the far land zone reaches, as a share of the frame height."))
    add('far_band %g' % -DEFAULT_BANDS["far"][0])
    add('addUserKnob {7 mid_band l "mid band" t %s -STARTLINE R 0 0.4}'
        % q("How far below the horizon the mid land zone reaches (it starts where the far band ends)."))
    add('mid_band %g' % -DEFAULT_BANDS["mid"][0])
    add('addUserKnob {7 near_from l "near from" t %s R 0 1}'
        % q("Where the near land zone starts below the horizon; it runs to the bottom of the frame."))
    add('near_from %g' % -DEFAULT_BANDS["near"][1])

    add('addUserKnob {26 ref_div l Reference}')
    add('addUserKnob {7 ref_crop_top l "crop top" t %s R 0 0.3}'
        % q("Share of the reference's height to drop at the top (a letterbox bar)."))
    add('addUserKnob {7 ref_crop_bottom l "crop bottom" t %s -STARTLINE R 0 0.3}'
        % q("Share of the reference's height to drop at the bottom (a caption bar, a watermark strip)."))
    add('addUserKnob {1 depth_channel l "comp depth" t %s}'
        % q("The comp's depth channel, used to find its horizon. Sky is depth 0 or beyond 'sky depth'."))
    add('depth_channel depth.Z')
    add('addUserKnob {7 sky_depth l "sky depth" t %s -STARTLINE R 0 1e7}'
        % q("Depth at or beyond which a comp pixel counts as sky."))
    add('sky_depth 1e7')
    add('addUserKnob {1 cloud_alpha l "cloud alpha" t %s}'
        % q("The comp's cloud alpha (EzCloudGen breakout: cloud.alpha). Cloud over 0.5 in front of land "
            "isn't taken for the horizon. Empty or missing: depth alone."))
    add('cloud_alpha cloud.alpha')

    add('addUserKnob {26 version_divider l "" +STARTLINE}')
    add('addUserKnob {26 version T "EzMatch v%s"}' % VERSION)
    add('addUserKnob {22 ezmatch_code +INVISIBLE T %s}' % q(code()))
    add('addUserKnob {1 last_measure +INVISIBLE}')
    return k


# ---- Regions overlay: the same zones the library measures, drawn with an Expression ----------
COLORS = {1: (0.31, 0.78, 1.0), 2: (0.16, 0.47, 1.0), 3: (1.0, 1.0, 0.0),
          4: (1.0, 0.55, 0.0), 5: (1.0, 0.0, 0.63), 6: (0.0, 1.0, 0.47)}


def regions_expression(side):
    p = "parent.%s_" % side
    ly = ("({p}h0.y + ({p}h1.y-{p}h0.y)*(x+0.5-{p}h0.x)/(abs({p}h1.x-{p}h0.x)<1 ? 1 : {p}h1.x-{p}h0.x))"
          .format(p=p).replace("h0", "horizon_l").replace("h1", "horizon_r"))
    sky = DEFAULT_BANDS
    zone = ("hf>=%g && hf<%g ? 2 : hf>=%g && hf<%g ? 1 : hf>=0 && hf<%g ? 3 : "
            "hf<0 && hf>=-parent.far_band ? 4 : hf<-parent.far_band && hf>=-parent.mid_band ? 5 : "
            "hf<-parent.near_from ? 6 : 0"
            % (sky["sky_mid"][0], sky["sky_mid"][1], sky["sky_low"][0], sky["sky_low"][1], sky["horizon"][1]))
    temps = [("hf", "(y+0.5-%s)/height" % ly),
             ("z", zone),
             ("t", "(abs(x+0.5-%ssun.x)<width/6) ? 1 : 0.45" % p),
             ("d", "sqrt(pow2(x+0.5-%ssun.x)+pow2(y+0.5-%ssun.y))/width" % (p, p))]
    out = ["temp_name%d %s" % (i, n) for i, (n, _) in enumerate(temps)]
    out += ["temp_expr%d %s" % (i, q(e)) for i, (_, e) in enumerate(temps)]
    line = "abs(hf*height)<1.5"
    rings = ("%ssun_in_frame && (abs(d-0.09)*width<1 || abs(d-0.25)*width<1 || abs(d-0.44)*width<1)" % p)
    for ci, ch in enumerate("rgb"):
        tint = " : ".join("z==%d ? %g" % (z, COLORS[z][ci]) for z in sorted(COLORS)) + " : 0"
        e = ("%s ? %s : %s ? 1 : z==0 ? %s : %s*0.65 + 0.35*t*(%s)"
             % (line, "1" if ch == "r" else "0", rings, ch, ch, tint))
        out.append("expr%d %s" % (ci, q(e)))
    return out


SRGB = "clamp(%s<=0.0031308 ? 12.92*%s : 1.055*pow(max(%s,0),1/2.4)-0.055, 0, 1)"


def srgb_expression():
    return ["channel3 none"] + ["expr%d %s" % (i, q(SRGB % (c, c, c))) for i, c in enumerate("rgb")]


def proxy(src):
    return ['type "to box"', "box_width %d" % PROXY_W,
            'box_height {{"max(rint(%d*%s.height/max(%s.width,1)),1)"}}' % (PROXY_W, src, src),
            "box_fixed true", "resize distort", "filter Cubic"]


def nodes():
    """(name, class, [input names], [knob lines]) in creation order. Two-input merges take B first."""
    lum = "(0.2126*%sr+0.7152*%sg+0.0722*%sb)"
    return [
        ("comp", "Input", [], ["inputs 0"]),
        ("ref", "Input", [], ["inputs 0", "number 1"]),
        ("RefCrop", "Crop", ["ref"],
         ['box {0 {"input.height*parent.ref_crop_bottom"} {input.width} {"input.height*(1-parent.ref_crop_top)"}}',
          "reformat true", "crop false"]),
        ("RefFit", "Reformat", ["RefCrop"],
         ['type "to box"', "box_width {{comp.width}}", "box_height {{comp.height}}", "box_fixed true",
          "resize fill", "black_outside true"]),
        ("SplitView", "MergeExpression", ["comp", "RefFit"],
         ["inputs 2", "expr0 %s" % q("abs(x+0.5-parent.split*width)<1 ? 1 : x+0.5 < parent.split*width ? Br : Ar"),
          "expr1 %s" % q("abs(x+0.5-parent.split*width)<1 ? 1 : x+0.5 < parent.split*width ? Bg : Ag"),
          "expr2 %s" % q("abs(x+0.5-parent.split*width)<1 ? 1 : x+0.5 < parent.split*width ? Bb : Ab"),
          "channel3 none"]),
        ("CompHalf", "Transform", ["comp"], ["scale 0.5", "center {0 {height/2}}", "filter Cubic"]),
        ("RefHalf", "Transform", ["RefFit"], ["scale 0.5", "center {{width} {height/2}}", "filter Cubic"]),
        ("SideBySide", "MergeExpression", ["CompHalf", "RefHalf"],
         ["inputs 2"] + ["expr%d %s" % (i, q("x+0.5 < width/2 ? B%s : A%s" % (c, c))) for i, c in enumerate("rgb")]
         + ["channel3 none"]),
        # Brightness difference in stops: red where the comp is brighter, blue where darker, full
        # strength at 2 stops; the reference dimmed in green underneath for orientation.
        ("DiffView", "MergeExpression", ["comp", "RefFit"],
         ["inputs 2",
          "expr0 %s" % q("clamp(log(max(%s,1e-4)/max(%s,1e-4))/log(2)/2, 0, 1)" % (lum % ("B", "B", "B"), lum % ("A", "A", "A"))),
          "expr1 %s" % q("0.25*sqrt(max(%s,0))" % (lum % ("A", "A", "A"))),
          "expr2 %s" % q("clamp(log(max(%s,1e-4)/max(%s,1e-4))/log(2)/2, 0, 1)" % (lum % ("A", "A", "A"), lum % ("B", "B", "B"))),
          "channel3 none"]),
        ("RegionsRef", "Expression", ["RefFit"], regions_expression("ref") + ["channel3 none"]),
        ("RegionsComp", "Expression", ["comp"], regions_expression("comp") + ["channel3 none"]),
        ("CompView", "NoOp", ["comp"], []),
        ("RefView", "NoOp", ["RefFit"], []),
        # Seven views in two small Switches, so the pipes into them stay readable.
        ("ViewsA", "Switch", ["CompView", "RefView", "SplitView", "SideBySide"],
         ["inputs 4", 'which {{"min(parent.view, 3)"}}']),
        ("ViewsB", "Switch", ["DiffView", "RegionsRef", "RegionsComp"],
         ["inputs 3", 'which {{"max(parent.view - 4, 0)"}}']),
        ("ViewOutput", "Switch", ["ViewsA", "ViewsB"], ["inputs 2", 'which {{"parent.view >= 4"}}']),
        # What 'measure' reads: display-referred (sRGB) and PROXY_W wide.
        ("SrgbRef", "Expression", ["RefFit"], srgb_expression()),
        ("ProxyRef", "Reformat", ["SrgbRef"], proxy("SrgbRef")),
        ("SrgbComp", "Expression", ["comp"], srgb_expression()),
        ("ProxyComp", "Reformat", ["SrgbComp"], proxy("SrgbComp")),
        ("Output1", "Output", ["ViewOutput"], []),
    ]


MODULES = [
    ("Inputs", 0x4a5a6aff, r"comp|ref|RefCrop|RefFit"),
    ("Measured (sRGB proxies read by 'measure')", 0x3a5a4aff, r"Srgb.*|Proxy.*"),
    ("Views", 0x5a4a6aff, r"CompView|RefView|SplitView|CompHalf|RefHalf|SideBySide|DiffView|RegionsRef|RegionsComp|ViewsA|ViewsB|ViewOutput"),
    ("Output", 0x6a4a4aff, r"Output\d*"),
]
HINTS = {"modules": MODULES, "left": [], "labels": {"ViewOutput": "view", "ViewsA": "comp / ref / split / side", "ViewsB": "diff / regions"}, "direct": []}


def write(path, kind):
    out = ["version 15.1 v3", "%s {" % kind, " name EzMatch1",
           " knobChanged " + q(KNOB_CHANGED), " tile_color 0x6a8a5aff",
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
        var[name] = "N%08x" % (0x2e700000 + len(var))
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
