"""Write groups/EzDepthMatch_group.nk and gizmos/EzDepthMatch.gizmo.

Plain Python, no Nuke needed (Nuke nodes only, no BlinkScript, so there is no kernel hash):

    python3 python/build_depthmatch.py

EzDepthMatch remaps a plate's machine-learning depth (relative, 0 to 1) into the matchmove's
CG depth: 'fit to CG' fits one rising curve from ML to depth on every pixel where the CG
render and the ML can both be trusted, and the node applies it to the whole frame with a plain
expression (no Python at render time, so it renders on the farm).

Inputs: 0 ml (the plate stream carrying the ML depth; passes through with depth.Z replaced),
1 cg (the matchmove render's depth), 2 matte (optional: alpha over 0.5 holds CG out of the fit).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
import node_layout  # noqa: E402
import ezdepthmatch_lib as lib  # noqa: E402
from build_group import q  # noqa: E402

# Shown on the node; bump it with each release.
VERSION = "0.10.0"

GROUP_PATH = os.path.join(ROOT, "groups", "EzDepthMatch_group.nk")
GIZMO_PATH = os.path.join(ROOT, "gizmos", "EzDepthMatch.gizmo")

PROXY_W = 320
VIEWS = ["Result", "Error vs CG", "Edge matte", "Edge change", "Floor bands"]
BAND_COLOURS = ("orange", "blue", "yellow", "purple")


def code():
    parts = []
    for name in ("ezdepthmatch_lib.py", "ezdepthmatch_nuke.py"):
        with open(os.path.join(ROOT, "python", name)) as f:
            src = f.read()
        if name == "ezdepthmatch_nuke.py":
            src = src.replace("import nuke\n", "", 1)
        parts.append("# ---- %s\n%s" % (name, src))
    return "VERSION = %r\n\n" % VERSION + "\n\n".join(parts)


def button(func):
    """A button's script: load the stored code into its own namespace, then call func."""
    return ("def _ezdm_run():\n"
            "    g = {'nuke': nuke, '__name__': 'ezdepthmatch'}\n"
            "    exec(nuke.thisNode()['ezdm_code'].value(), g)\n"
            "    g['%s']()\n"
            "_ezdm_run()\n" % func)


# Point handles in use are listed in the hidden 'pt_shown' knob (a value, so a gizmo instance saves
# it; knob flags are only saved by a Group). This puts the knobs' INVISIBLE flags back from it, on
# create (also on script load), when the panel opens and when the list changes (undo brings the list
# back, not the flags).
SHOW_HANDLES = ("_n = nuke.thisNode()\n"
                "_s = _n['pt_shown'].value().split()\n"
                "for _i in range(1, %d):\n"
                "    _h = _n['pt_' + str(_i)]\n"
                "    if str(_i) in _s:\n"
                "        _h.clearFlag(nuke.INVISIBLE)\n"
                "        _h.setVisible(True)\n"
                "    else:\n"
                "        _h.setFlag(nuke.INVISIBLE)\n"
                "        _h.setVisible(False)\n" % (lib.MAX_KNOTS + 1))

# Show only the points in use (unused ones sit past ML 2). The channel menus list their own input's
# channels (filled when the panel opens or an input changes); a pick goes into the hidden ml_chan /
# cg_chan, which the expressions read and the script saves (the menus themselves aren't saved).
KNOB_CHANGED = ("_k = nuke.thisKnob().name()\n"
                "_n = nuke.thisNode()\n"
                "if _k == 'showPanel' or _k.startswith('ml_') or _k.startswith('z_'):\n"
                "    for _i in range(1, %d):\n"
                "        _on = _n['ml_%%d' %% _i].value() <= 2.0\n"
                "        for _p in ('ml_', 'z_'):\n"
                "            _n[_p + str(_i)].setVisible(_on)\n"
                "for _i, _c in ((0, 'ml_'), (1, 'cg_')):\n"
                "    _m, _h = _n[_c + 'channel'], _n[_c + 'chan']\n"
                "    if _k in ('showPanel', 'inputChange'):\n"
                "        try:\n"
                "            _l = sorted(_n.input(_i).channels()) if _n.input(_i) is not None else []\n"
                "        except Exception:\n"
                "            _l = []\n"
                "        _v = _h.value()\n"
                "        _m.setValues(_l + ([_v] if _v and _v not in _l else []))\n"
                "        _m.setValue(_v)\n"
                "    elif _k == _c + 'channel' and _m.value():\n"
                "        _h.setValue(_m.value())\n"
                % (lib.MAX_KNOTS + 1)) + \
    "if nuke.thisKnob().name() in ('showPanel', 'pt_shown'):\n" + "".join("    " + l + "\n" for l in SHOW_HANDLES.splitlines())

# The panel's own text and rows (the view's legend, the floor bands' note and a row per band in use): from the stored
# code, when the panel opens, when the view changes and when the node is created.
REFRESH = ("try:\n"
           "    _g = {'nuke': nuke, '__name__': 'ezdepthmatch'}\n"
           "    exec(nuke.thisNode()['ezdm_code'].value(), _g)\n"
           "    _g['refresh_panel']()\n"
           "except Exception as _e:\n"
           "    nuke.tprint('EzDepthMatch panel: %s' % _e)\n")
KNOB_CHANGED += ("if _k in ('showPanel', 'view', 'band_on', 'stab_bands', 'stab_lock', 'stab_on', 'readout_saved', 'pt_shown', 'ml_near', 'band1_hi', 'band2_hi', 'band3_hi', 'band4_hi'):\n" + "".join("    " + l + "\n" for l in REFRESH.splitlines()))


def knob_lines():
    k = []
    add = k.append

    # ---------------- tab 1: what you need to get a result ----------------
    add('addUserKnob {20 ezdepthmatch l EzDepthMatch}')
    add('addUserKnob {26 intro l "" +STARTLINE T %s}'
        % q("Plug the plate with its ML depth into <b>ml</b>.<br>"
            "Have a CG depth render? Plug it into <b>cg</b> and fit to it.<br>"
            "No CG? Press <b>stabilise</b>."))
    add('addUserKnob {4 view t %s M {%s}}' % (
        q("Result: the ml input with depth.Z replaced by the remapped depth. Error vs CG: over the CG, green "
          "where the result agrees, red where it is farther than the CG, blue where nearer (full at 10%); "
          "elsewhere the ML depth, dimmed. Edge matte, Edge change: the edge detail stage's views. Floor bands: "
          "what the floor bands do (press show / hide bands on the Refine tab). Set back to Result before rendering."),
        " ".join('"%s"' % v for v in VIEWS)))
    add('addUserKnob {26 view_key l "" +STARTLINE T %s}' % q("The finished depth, in depth.Z."))
    add('addUserKnob {4 ml_channel l "ML channel" t %s +DO_NOT_WRITE M {depth.Z}}'
        % q("The ml input's channel holding the ML depth (0 to 1), e.g. depth.Z or rgba.red. Default depth.Z."))
    add('addUserKnob {4 cg_channel l "CG channel" t %s -STARTLINE +DO_NOT_WRITE M {depth.Z}}'
        % q("The cg input's depth channel. 0 (or a huge distance) means no geometry there. Same format "
            "as the plate."))
    # What the menus picked, in full (the menus are refilled from the inputs, so not saved).
    add('addUserKnob {1 ml_chan +INVISIBLE}')
    add('ml_chan depth.Z')
    add('addUserKnob {1 cg_chan +INVISIBLE}')
    add('cg_chan depth.Z')
    add('addUserKnob {3 first_frame l "frames" t %s}' % q("First frame to analyze. 0 and 0: the script's range."))
    add('addUserKnob {3 last_frame l "to" t %s -STARTLINE}' % q("Last frame to analyze."))
    add('addUserKnob {26 analyze_div l "With CG"}')
    add('addUserKnob {22 fit_btn l "fit to CG (this frame)" t %s T %s +STARTLINE}'
        % (q("This frame: reads the ML and the CG on a small grid, fits the curve on every pixel where both "
             "can be trusted (edges, sky and pixels that disagree are left out), sets the points and puts "
             "their handles in the viewer. Clears any keys. Undoable."),
           q(button("fit_button"))))
    add('addUserKnob {22 analyze_btn l "analyze range (whole shot)" t %s T %s -STARTLINE}'
        % (q("Reads every step-th frame of the range, fits one curve for the shot and the ML's drift per "
             "frame, and keys the drift (see keys on the Advanced tab). Esc cancels with nothing changed. Undoable."),
           q(button("analyze_button"))))
    add('addUserKnob {26 stab_div l "Steady the shot"}')
    add('addUserKnob {22 stab_btn l "stabilise" t %s T %s +STARTLINE}'
        % (q("Reads the ML's far level on every frame of the range and keys ml gain so it holds steady (a model "
             "like MoGe changes its whole-frame scale from frame to frame). No CG needed: then ML range is set and "
             "the curve is straight, so the depth comes out in the ML's own units. With a CG plugged in and 'use the "
             "CG' ticked it also fits one curve to the CG. Undoable."),
           q(button("stabilise_button"))))
    add('addUserKnob {6 stab_cg l "use the CG when plugged in" t %s -STARTLINE}'
        % q("Ticked, with a CG plugged in: after steadying, stabilise fits one curve for the whole shot to the CG, so "
            "the depth comes out in CG units and the background level is steady. Needs CG on at least 3 frames."))
    add('stab_cg false')
    add('addUserKnob {26 readout_div l Result}')
    add('addUserKnob {26 readout l "" +STARTLINE T "Nothing done yet."}')
    add('addUserKnob {20 details l "readout details" n 2}')
    add('addUserKnob {26 readout_details l "" +STARTLINE T ""}')
    add('addUserKnob {20 endGroup_details l endGroup n -1}')
    # A gizmo does not save a text knob's value, so the result line and its details are kept here too and put
    # back by refresh_panel when the panel opens.
    add('addUserKnob {1 readout_saved +INVISIBLE}')
    add('addUserKnob {1 details_saved +INVISIBLE}')
    add('addUserKnob {7 match_fill +INVISIBLE}')
    add('match_fill 0.5')
    add('addUserKnob {15 match_box l "CG area" +INVISIBLE}')
    add('match_box {0 0 0 0}')

    # ---------------- tab 2: Refine ----------------
    add('addUserKnob {20 refine_tab l Refine}')
    add('addUserKnob {26 refine_intro l "" +STARTLINE T %s}' % q("Optional. Switch a part off to compare.<br>After changing anything under Steady, press stabilise again."))
    add('addUserKnob {26 steady_div l Steady}')
    add('addUserKnob {6 stab_lock l "lock background" t %s +STARTLINE}'
        % q("Keeps the background at one fixed depth. Turn off if the camera really moves in or out, then press "
            "stabilise again."))
    add('stab_lock true')
    add('addUserKnob {7 stab_cap l "far cap" t %s +STARTLINE R 0 3}'
        % q("stabilise with lock background: the ML's farthest pixels (a few percent, far behind the background) "
            "jump from frame to frame; cap them at this many times the background's depth (the sky too). 0 is off."))
    add('stab_cap 1.25')
    add('addUserKnob {3 stab_window l "smooth over +/- frames" t %s}'
        % q("Removes jumps but keeps slow, real movement. Higher is steadier. 0 holds the depth flat."))
    add('stab_window 12')
    add('addUserKnob {6 stab_bands l "look for floor bands" t %s +STARTLINE}'
        % q("Stabilise also checks whether the floor jumps by itself and steadies it in stripes. Takes effect the "
            "next time you press stabilise."))
    add('stab_bands true')

    add('addUserKnob {26 band_div l "Floor bands"}')
    add('addUserKnob {26 band_note l "" +STARTLINE T %s}' % q("No floor bands yet."))
    add('addUserKnob {6 band_on l "use floor bands" t %s +STARTLINE}'
        % q("Use the floor bands stabilise found. Off: the depth without them."))
    add('band_on false')
    add('addUserKnob {22 band_show l "show / hide bands" t %s T %s -STARTLINE}'
        % (q("Switches the viewer between the Floor bands view and Result. This changes the view knob, so set it back to Result before rendering."),
           q(button("band_show_button"))))
    add('addUserKnob {26 band_key l "" +STARTLINE T ""}')
    for bi in range(1, 5):
        add('addUserKnob {7 band%d_amt l "band %d (%s) strength" t %s +STARTLINE R 0 1}' % (
            bi, bi, BAND_COLOURS[bi - 1],
            q("How much of this band's steadying to use. 1 is all, 0 turns the band off.")))
        add('band%d_amt 1' % bi)
        add('addUserKnob {7 band_e%d l "top edge" t %s -STARTLINE R 0 1}' % (
            bi, q("Where this band ends, as a height in the picture (0 bottom, 1 top). Press show / hide bands and "
                  "drag this to watch the line move.")))
        add('band_e%d 0' % bi)
    add('addUserKnob {20 band_nums l "band numbers (written by stabilise)" n 2}')
    add('addUserKnob {7 band_e0 l "bottom of band 1" t %s R 0 1}'
        % q("Band edge, as a fraction of the frame height from the bottom (set by stabilise)."))
    add('band_e0 0')
    for bi in range(1, 5):
        add('addUserKnob {7 band%d_lo l "band %d from" t %s +STARTLINE R 0 100}' % (
            bi, bi, q("Only depths from here (ML units) up to 'to' are steadied. If a person is coloured in the "
                      "band view, narrow this.")))
        add('band%d_lo 0' % bi)
        add('addUserKnob {7 band%d_hi l "to" t %s -STARTLINE R 0 100}' % (
            bi, q("Only depths up to here (ML units) are steadied. If a person is coloured in the band view, "
                  "narrow this.")))
        add('band%d_hi 0' % bi)
        add('addUserKnob {7 band%d_gain l "push" t %s -STARTLINE R 0.8 1.2}' % (
            bi, q("Band %d's level correction, keyed per frame by stabilise." % bi)))
        add('band%d_gain 1' % bi)
    add('addUserKnob {7 band_blend l "edge softness" t %s +STARTLINE R 0 0.1}'
        % q("How soft a band's top and bottom edges are, as a fraction of the frame height."))
    add('band_blend 0.013')
    add('addUserKnob {7 band_soft l "depth softness" t %s +STARTLINE R 0 0.3}'
        % q("How soft a band's depth window is (fraction of its depth): only depths inside the window follow the "
            "band, so a subject standing on it and the wall are left alone. Keep it under 3%: the window stops at "
            "97% of the wall's depth."))
    add('band_soft 0.02')
    add('addUserKnob {7 band_cap l "largest push" t %s +STARTLINE R 0 0.5}'
        % q("The largest correction stabilise lets a band make (fraction of depth)."))
    add('band_cap 0.1')
    add('addUserKnob {20 endGroup_bandnums l endGroup n -1}')

    add('addUserKnob {26 edge_div l "Edge detail"}')
    add('addUserKnob {6 edge_on l "edge detail" t %s +STARTLINE}'
        % q("Puts fine edges (hair, fingers, thin props) back: round every depth edge the ML blurred, the depth "
            "is split into its near and far values and blended between them by a matte that follows the "
            "plate's own edges (a guided filter on the plate's luma, the ml input's rgb). Away from edges "
            "the depth is untouched, and it never goes past the near or far value, so there are no halos. "
            "Off by default; off is the same image as without the stage."))
    add('edge_on false')
    add('addUserKnob {22 edge_suggest_btn l "suggest settings" t %s T %s -STARTLINE}'
        % (q("Measures the ML's edges against the plate's on up to 5 frames of the range and sets edge reach, detail size and "
             "crispness as a starting point (analyze range does this too). Undoable."),
           q(button("suggest_edge_button"))))
    add('addUserKnob {22 edge_show l "show edge matte" t %s T %s -STARTLINE}'
        % (q("Switches the viewer between the Edge matte view and Result. This changes the view knob, so set it back to Result before rendering."),
           q(button("edge_show_button"))))
    add('addUserKnob {7 edge_strength l strength t %s +STARTLINE R 0 1}'
        % q("0: the ML as it is. 1: the full edge detail."))
    add('edge_strength 1')
    add('addUserKnob {20 edge_nums l "edge settings" n 2}')
    add('addUserKnob {3 edge_radius l "reach (pixels)" t %s}'
        % q("How far from a depth edge (pixels) the stage looks for the near and far depth. At least as "
            "wide as the ML's blur at the edge; wider catches more strands but pulls in other objects."))
    add('edge_radius 12')
    add('addUserKnob {3 edge_detail l "detail size (pixels)" t %s +STARTLINE}'
        % q("Size (pixels) of the plate patch the matte is fitted over. Smaller follows finer strands but "
            "picks up more plate noise."))
    add('edge_detail 6')
    add('addUserKnob {7 edge_crisp l crispness t %s +STARTLINE R 1 8}'
        % q("How hard the matte is pushed toward near or far (1: soft, as the guide gives it)."))
    add('edge_crisp 2')
    add('addUserKnob {6 edge_ramp l "ignore smooth slopes" t %s +STARTLINE}'
        % q("A smooth slope in the ML (a floor or wall receding) has no edge to re-cut, but the stage sees a near "
            "and far across it and would copy the plate's texture into it. With this on, the stage only acts "
            "where the ML changes in a step: the depth spread over half the reach has to be most of the "
            "spread over the full reach."))
    add('edge_ramp true')
    add('addUserKnob {7 edge_hl l "highlight limit" t %s R 0 20}'
        % q("Caps the plate's brightness (scene-linear luma) in the guide, so specular highlights and bright "
            "sky on an edge can't pull the matte. 0: off. Try 1-4 if the edge views show blotches at highlights."))
    add('edge_hl 0')
    add('addUserKnob {7 edge_span l "smallest depth step" t %s +STARTLINE R 0.1 100}'
        % q("How much depth change counts as a real depth edge for edge detail, as the typical depth spread of the "
            "shot in the ML's own units (1 for a 0 to 1 ML). Edge detail starts at 5% of it and is full at 10%. "
            "Stabilise (no CG) sets it from the shot, so the large ML range doesn't hide the edges."))
    add('edge_span 1')
    add('addUserKnob {20 endGroup_edgenums l endGroup n -1}')

    add('addUserKnob {26 range_div l Distance}')
    add('addUserKnob {7 far l "farthest distance" t %s R 0 10000}'
        % q("0 = no limit. Caps the depth, in the CG's units (the sky and anything past it get this). 0: off, the curve "
            "carries on with its last slope past the farthest CG."))
    add('far 0')

    # ---------------- tab 3: Advanced ----------------
    add('addUserKnob {20 advanced_tab l Advanced}')
    add('addUserKnob {26 adv_in_div l Inputs}')
    add('addUserKnob {4 ml_near l "ML near is" t %s M {Auto "0 (near is dark)" "1 (near is bright)"}}'
        % q("Which end of the ML is near. Auto reads it from the numbers when you fit."))
    add('addUserKnob {4 cg_kind l "CG depth is" t %s -STARTLINE M {Auto "1/Z" "Z (distance)"}}'
        % q("How the CG depth is stored: 1/Z (ScanlineRender, or a DeepToImage with 1/depth.Z), or Z "
            "(distance, e.g. a raw DeepToImage or Arnold's Z). Auto: values under 1 read as 1/Z (anything past "
            "one scene unit), above 1 as Z."))
    add('addUserKnob {7 ml_scale l "ML range" t %s +STARTLINE R 1 100}'
        % q("The ML value that counts as 1.0. The tool works on an ML between 0 and 1 (0.99 and up is sky); a metric "
            "ML such as MoGe's (depth in 2 to 10) needs this set above its largest value; stabilise (no CG) sets it. "
            "The depth comes out in the ML's units when the curve is straight."))
    add('ml_scale 1')
    add('addUserKnob {7 sky_ml l "sky starts at ML" t %s -STARTLINE R 0.9 1}'
        % q("ML at or past this (counted from near) is sky: it is left out of the fit, and gets the depth "
            "of this value (then 'farthest distance' if that is lower)."))
    add('sky_ml 0.99')
    add('addUserKnob {26 adv_fit_div l "Fit to CG"}')
    add('addUserKnob {3 points t %s}' % q("Points on the curve (2 to %d). More follows a bendier ML; "
                                          "fewer is steadier." % lib.MAX_KNOTS))
    add('points 8')
    add('addUserKnob {3 edge_margin l "edge margin" t %s -STARTLINE}'
        % q("Pixels (on a %d-wide grid) left out round the CG's silhouettes and edges, where the ML is soft "
            "and the matchmove may be off." % PROXY_W))
    add('edge_margin 2')
    add('addUserKnob {3 step l "read every N frames" t %s -STARTLINE}' % q("Analyze every step-th frame (the last frame always)."))
    add('step 1')
    add('addUserKnob {4 keys t %s +STARTLINE M {auto "every frame read" "none (one curve)"}}'
        % q("The curve is one for the shot; the ML's own drift over the shot (a model renormalising) is "
            "followed with 'ml gain' and 'ml offset'. auto: keys where the drift changes, like a camera "
            "tracker's key frames (none if the ML holds steady). every frame read: a key on each analyzed "
            "frame (steadiest match, follows every wobble). none: one curve, no keys."))
    add('addUserKnob {7 key_tol l "key within %%" t %s -STARTLINE R 0.5 10}'
        % q("auto keys: add keys until every analyzed frame is within this much depth of its own fit."))
    add('key_tol 2.5')
    add('addUserKnob {6 match_hold l "match to hold frame" t %s +STARTLINE}'
        % q("Evens out the ML's frame-to-frame level changes: a ColorTransfer matches each frame's ML "
            "to its levels on the hold frame (set by fit to CG, fit from points and analyze range to "
            "the frame they read). Best on shots whose depth range stays about the same. Ignored after stabilise "
            "(no CG), which steadies with its own keys."))
    add('match_hold true')
    add('addUserKnob {3 hold_frame l "hold frame" t %s -STARTLINE}'
        % q("The frame the match holds to. Set by fit to CG, fit from points and analyze range; type to "
            "change."))
    add('hold_frame 1')
    add('addUserKnob {4 match_over l "match over" t %s -STARTLINE M {"CG area" format bbox}}'
        % q("The region the match measures. CG area (set by the fit, keeps the sky out of it); the "
            "format; or the whole bbox when the plate has overscan."))
    add('addUserKnob {4 fill_with l "sky fill" t %s +STARTLINE M {inpaint blur}}'
        % q("How the sky is filled for the match (so its fixed value doesn't drag it). blur (default): a "
            "normalised blur, mid values that drift with the model like the ground does; tested best (16% -> "
            "2% on a x1.08 ML step). inpaint: Inpaint2 (NukeX), looks more even but carries the horizon's "
            "near-1 ML up the sky, which drifts less and holds the match back (16% -> 4.8%)."))
    add('fill_with blur')
    add('addUserKnob {26 adv_out_div l Output}')
    add('addUserKnob {4 output_as l "output as" t %s M {"Z (distance)" "1/Z"}}'
        % q("How depth.Z is written. Z for EzDepthHaze and most tools; 1/Z like Nuke's ScanlineRender."))
    add('addUserKnob {7 units_to_metres l "units to metres" t %s -STARTLINE R 0 1}'
        % q("For the readout only: scene units to metres (0.1 for decimetres)."))
    add('units_to_metres 0.1')
    add('addUserKnob {26 adv_written_div l "Written by the buttons"}')
    add('addUserKnob {6 stab_on l "stabilised" t %s +STARTLINE +DISABLED}'
        % q("Set by stabilise (no CG), cleared by fit, analyze and reset. While it is on, the per-frame gain, offset "
            "and tilt keys do the steadying and match to hold frame is ignored (it would replace the keys with the "
            "hold frame's and add its own per-frame level change)."))
    add('stab_on false')
    add('addUserKnob {7 stab_far l "cap depth" t %s -STARTLINE R 0 100}'
        % q("Set by stabilise (far cap times the background's depth, in the ML's units, sky included); 0 is "
            "no cap. Fit to CG and analyze clear it. Not the CG 'farthest distance' knob."))
    add('stab_far 0')
    add('addUserKnob {7 error_pct l "error %%" t %s +STARTLINE R 0 20}'
        % q("Set by analyze range, keyed on every frame it read: the typical depth error vs the CG with the "
            "keys as rendered (match to hold frame off). Open it in the Curve Editor to see the error over the "
            "shot."))
    add('addUserKnob {7 drift_pct l "drift %%" t %s -STARTLINE R 0 20}'
        % q("Set by analyze range (and stabilise): how much the ML gain/offset keys move the depth on each frame read, i.e. the "
            "model's level drift (0 on a steady shot). error % is what is left after it."))
    add('addUserKnob {20 advanced l "curve as text" n 2}')
    add('addUserKnob {43 curve t %s +STARTLINE}'
        % q("The fitted points, one 'ML depth' pair per line. Edit and press apply curve to set them by hand "
            "(like a multi-sample remap)."))
    add('curve "0  0\\n1  1"')
    add('addUserKnob {22 apply_btn l "apply curve" t %s T %s +STARTLINE}'
        % (q("Sets the points from the curve text above."), q(button("apply_curve"))))
    add('addUserKnob {20 endGroup n -1}')
    add('addUserKnob {22 reset_btn l "reset all" t %s T %s +STARTLINE}'
        % (q("Sets every knob back to its default (channels depth.Z, no keys, points or handles, a straight "
             "curve). The inputs stay plugged. Undoable."), q(button("reset_button"))))

    # ---------------- tab 4: Points ----------------
    add('addUserKnob {20 points_tab l Points}')
    add('addUserKnob {22 points_btn l "fit from points" t %s T %s +STARTLINE}'
        % (q("Like a multi-sample remap: reads the ML and the CG in a small box under each point handle in "
             "the viewer (drag them where you trust the CG) and puts the curve straight through them, at "
             "this frame."), q(button("points_button"))))
    add('addUserKnob {26 points_intro l "" +STARTLINE T %s}'
        % q("The curve the node renders with: straight lines between points, the end lines carried on.<br>"
            "Set by fit to CG or analyze range; you can type or key them.<br>Their handles show in the viewer "
            "while this panel is open."))
    add('addUserKnob {7 ml_gain l "ml gain" t %s R 0.5 1.5}'
        % q("The ML is read as ml * gain + offset before the curve. 'analyze range' keys these to follow "
            "the model's drift over the shot."))
    add('ml_gain 1')
    add('addUserKnob {7 ml_offset l "ml offset" t %s -STARTLINE R -0.2 0.2}' % q("See ml gain."))
    add('addUserKnob {7 ml_tilt_x l "tilt x" t %s +STARTLINE R -0.2 0.2}'
        % q("Left to right slope added to the ML (in ML range units across the frame), keyed by stabilise (lock "
            "background) to hold the background's tilt still."))
    add('addUserKnob {7 ml_tilt_y l "tilt y" t %s -STARTLINE R -0.2 0.2}' % q("Bottom to top slope; see tilt x."))
    vals = lib.knob_values([(0.0, 0.0), (1.0, 1.0)])
    for i, (x, z) in enumerate(vals):
        add('addUserKnob {7 ml_%d l "point %d  ML" R 0 1}' % (i + 1, i + 1))
        add('ml_%d %g' % (i + 1, x))
        add('addUserKnob {7 z_%d l depth -STARTLINE R 0 1000}' % (i + 1))
        add('z_%d %g' % (i + 1, z))
        add('addUserKnob {12 pt_%d l "" t %s -STARTLINE +INVISIBLE}'
            % (i + 1, q("Where point %d was read in the frame (a viewer handle). Drag it and press fit from "
                        "points to sample there instead." % (i + 1))))

    add('addUserKnob {20 about l About}')
    add('addUserKnob {26 version l version T %s}' % q("EzDepthMatch " + VERSION))
    add('addUserKnob {1 pt_shown l "handles shown" +INVISIBLE}')
    add('addUserKnob {6 ml_flip l "ML flipped" +INVISIBLE}')
    add('addUserKnob {6 cg_inverse l "CG is 1/Z" +INVISIBLE}')
    add('cg_inverse true')
    add('addUserKnob {22 ezdm_code +INVISIBLE T %s}' % q(code()))
    return k


def curve_expression():
    names = [("parent.ml_%d" % (i + 1), "parent.z_%d" % (i + 1)) for i in range(lib.MAX_KNOTS)]
    return lib.expression(names, "d")


def proxy(src):
    return ['type "to box"', "box_width %d" % PROXY_W,
            'box_height {{"max(rint(%d*%s.height/max(%s.width,1)),1)"}}' % (PROXY_W, src, src),
            "box_fixed true", "resize distort", "filter Impulse", "black_outside false"]




# The edge matte, shared by the stage and its views: B = near/far/luma/depth stream, A = the guided filter's
# a and b (means) with the half-reach spread in alpha.
EDGE_TEMPS = ["temp_name0 q", "temp_expr0 %s" % q("A.red*B.green + A.green"),
              "temp_name1 m", "temp_expr1 %s" % q("clamp((q - 0.5)*parent.edge_crisp + 0.5, 0, 1)"),
              "temp_name2 sp", "temp_expr2 %s" % q("B.red - B.blue")]
EDGE_W_VIEW = ("clamp((sp - 0.05*max(parent.edge_span, 1e-3)/parent.ml_scale)/(0.05*max(parent.edge_span, 1e-3)/parent.ml_scale), 0, 1)*"
               "(parent.edge_ramp ? clamp((A.alpha/max(sp, 1e-6) - 0.6)/0.2, 0, 1) : 1)")
EDGE_W = ("clamp((sp - 0.05*max(parent.edge_span, 1e-3)/parent.ml_scale)/(0.05*max(parent.edge_span, 1e-3)/parent.ml_scale), 0, 1)*parent.edge_strength*"
          "(parent.edge_ramp ? clamp((A.alpha/max(sp, 1e-6) - 0.6)/0.2, 0, 1) : 1)")


def band_w(k):
    """Band k's row weight (a function of v, the height from the bottom) and its depth gate (a function of D)."""
    e0, e1 = "parent.band_e%d" % (k - 1), "parent.band_e%d" % k
    w = ("max((%s <= 0 ? 1 : smoothstep(%s - parent.band_blend, %s + parent.band_blend, v)) - "
         "smoothstep(%s - parent.band_blend, %s + parent.band_blend, v), 0)" % (e0, e0, e0, e1, e1))
    lo, hi = "parent.band%d_lo" % k, "parent.band%d_hi" % k
    gate = ("(%s < %s ? smoothstep(%s*(1 - parent.band_soft), %s, D)*(1 - smoothstep(%s, %s*(1 + parent.band_soft), D)) : 0)"
            % (lo, hi, lo, lo, hi, hi))
    return w, gate


def band_nodes():
    """Floor bands (optional): after the remap, one soft-edged level correction per band, chained, and a switch
    that bypasses them all (band_on off: the depth is exactly the remap's)."""
    out = []
    prev = "Remap"
    for k in range(1, 5):
        w, gate = band_w(k)
        fix = "D*(1 + wt*gt*(parent.band%d_gain - 1)*parent.band%d_amt)" % (k, k)
        out.append(("BandFix%d" % k, "MergeExpression", [prev, prev],
                    ["inputs 2",
                     "temp_name0 D", "temp_expr0 %s" % q("max(parent.output_as ? 1/max(B.depth.Z, 1e-9) : B.depth.Z, 1e-9)"),
                     "temp_name1 v", "temp_expr1 %s" % q("(y + 0.5)/height"),
                     "temp_name2 wt", "temp_expr2 %s" % q(w),
                     "temp_name3 gt", "temp_expr3 %s" % q(gate),
                     "channel0 depth",
                     "expr0 %s" % q("wt*gt*parent.band%d_amt > 0 ? (parent.output_as ? 1/max(%s, 1e-9) : %s) : B.depth.Z" % (k, fix, fix)),
                     "channel1 none", "channel2 none", "channel3 none"]))
        prev = "BandFix%d" % k
    out.append(("BandSwitch", "Switch", ["Remap", prev], ["inputs 2", "which {{parent.band_on}}"]))
    return out


# Scene-linear stripe colours of the Floor bands view: orange, blue, yellow, purple from the bottom.
BAND_RGB = ((0.791, 0.347, 0.0), (0.093, 0.456, 0.815), (0.871, 0.776, 0.054), (0.604, 0.191, 0.386))
_EXPR_CH = ("channel0 {rgba.red -rgba.green -rgba.blue none}", "channel1 {-rgba.red rgba.green -rgba.blue none}",
            "channel2 {-rgba.red -rgba.green rgba.blue none}", "channel3 none")


def band_view_nodes():
    """The Floor bands view: the plate dimmed, a stripe per band (solid where the band steadies the depth, diagonal
    lines where its depth window leaves it alone), then a bar in each stripe for this frame's push. Views only:
    nothing here feeds the depth."""
    out = [("BandViewBase", "Expression", ["BandSwitch"],
            ["temp_name0 L", "temp_expr0 %s" % q("max(0.2126*r + 0.7152*g + 0.0722*b, 0)")]
            + ["channel0 {rgba.red -rgba.green -rgba.blue none}", "expr0 %s" % q("0.35*L/(1 + L)"),
               "channel1 {-rgba.red rgba.green -rgba.blue none}", "expr1 %s" % q("0.35*L/(1 + L)"),
               "channel2 {-rgba.red -rgba.green rgba.blue none}", "expr2 %s" % q("0.35*L/(1 + L)"),
               "channel3 none"])]
    prev = "BandViewBase"
    feed = "Remap"
    for k in range(1, 5):
        w, gate = band_w(k)
        hatch = "(((x + y)*24/height - floor((x + y)*24/height)) < 0.15 ? 1 : 0)"
        mix = ("wt*(parent.band_on ? 1 : 0.5)*(0.6*gt*(0.4 + 0.6*min(parent.band%d_amt, 1)) + 0.35*(1 - gt)*%s)"
               % (k, hatch))
        knobs = ["inputs 2",
                 "temp_name0 D", "temp_expr0 %s" % q("A.depth.Z == A.depth.Z ? max(parent.output_as ? 1/max(A.depth.Z, 1e-9) : A.depth.Z, 1e-9) : 1e-9"),
                 "temp_name1 v", "temp_expr1 %s" % q("(y + 0.5)/height"),
                 "temp_name2 wt", "temp_expr2 %s" % q("parent.band_e%d > parent.band_e%d && parent.band%d_lo < parent.band%d_hi ? (%s) : 0" % (k, k - 1, k, k, w)),
                 "temp_name3 gt", "temp_expr3 %s" % q(gate)]
        for ci, ch in enumerate(("red", "green", "blue")):
            knobs.append("expr%d %s" % (ci, q("B.%s + %s*(%g - B.%s)" % (ch, mix, BAND_RGB[k - 1][ci], ch))))
        knobs.append("channel3 none")
        out.append(("BandView%d" % k, "MergeExpression", [prev, feed], knobs))
        prev = "BandView%d" % k
        feed = "BandFix%d" % k
    e = ["parent.band_e%d" % i for i in range(5)]
    g = ["parent.band%d_gain" % i for i in range(5)]
    a = ["parent.band%d_amt" % i for i in range(5)]
    lo = ("v < {e0} ? -1 : v < {e1} ? {e0} : v < {e2} ? {e1} : v < {e3} ? {e2} : v < {e4} ? {e3} : -1").format(
        **dict(("e%d" % i, e[i]) for i in range(5)))
    hi = "v < {e1} ? {e1} : v < {e2} ? {e2} : v < {e3} ? {e3} : {e4}".format(**dict(("e%d" % i, e[i]) for i in range(5)))
    push = ("100*(v < {e1} ? ({g1} - 1)*{a1} : v < {e2} ? ({g2} - 1)*{a2} : v < {e3} ? ({g3} - 1)*{a3} : ({g4} - 1)*{a4})"
            ).format(**dict([("e%d" % i, e[i]) for i in range(5)] + [("g%d" % i, g[i]) for i in range(1, 5)]
                            + [("a%d" % i, a[i]) for i in range(1, 5)]))
    # One tick (1% push) is 6% of the frame width, centred at 30% across, so a 0.7% push is a 17 px bar on a 410 px stripe.
    P = "(((x + 0.5)/width - 0.3)/0.06)"
    mark = ("lo < 0 ? {c} : (abs(v - lo)*height < 1.5 || abs(v - hi)*height < 1.5) ? 1 : "
            "(abs(v - (lo + hi)/2) < max(0.12*(hi - lo), 2/height) && abs({P}) <= 5.05) ? "
            "(abs({P}) < 33/width ? 1 : ({P}*push > 0 && abs({P}) < abs(push)) ? "
            "(abs({P} - rint({P})) < 17/width ? 0.02 : (parent.band_on ? 1 : 0.3)) : "
            "abs({P} - rint({P})) < 17/width ? 0.4 : 0.02) : {c}")
    knobs = ["temp_name0 v", "temp_expr0 %s" % q("(y + 0.5)/height"),
             "temp_name1 lo", "temp_expr1 %s" % q(lo),
             "temp_name2 hi", "temp_expr2 %s" % q(hi),
             "temp_name3 push", "temp_expr3 %s" % q(push)]
    for ci, c in enumerate("rgb"):
        knobs += [_EXPR_CH[ci], "expr%d %s" % (ci, q(mark.format(c=c, P=P)))]
    knobs.append(_EXPR_CH[3])
    out.append(("BandMarks", "Expression", [prev], knobs))
    return out


def nodes():
    """(name, class, [input names], [knob lines]) in creation order. Two-input merges take B first."""
    ml_val = "[value parent.ml_chan]"
    cg_val = "A.[value parent.cg_chan]"
    rel = ("cz > 0 ? ((parent.output_as ? 1/max(B.depth.Z, 1e-12) : B.depth.Z) - cz)/cz : 0")
    out = [
        ("ml", "Input", [], ["inputs 0"]),
        ("cg", "Input", [], ["inputs 0", "number 1"]),
        ("matte", "Input", [], ["inputs 0", "number 2"]),
        ("WithDepth", "AddChannels", ["ml"], ["channels depth"]),
        # Match to hold frame, in ML space (where the model's drift is a gain and offset, so a
        # mean/std match undoes it): the ML (flipped, sky clamped) grey in rgba (ColorTransfer
        # gives only red valid on grey), matched to its levels on the hold frame over the CG's
        # area (no sky in the stats).
        ("MLPrep", "Expression", ["WithDepth"],
         ["temp_name0 m", "temp_expr0 %s" % q(ml_val + "/parent.ml_scale"),
          "temp_name1 d", "temp_expr1 %s" % q("parent.ml_flip ? 1 - m : m"),
          "temp_name2 k", "temp_expr2 %s" % q("d < parent.sky_ml && d == d"),
          "channel0 {rgba.red -rgba.green -rgba.blue none}", "expr0 %s" % q("k ? d : 0"),
          "channel1 {-rgba.red rgba.green -rgba.blue none}", "expr1 k",
          "channel2 none", "channel3 alpha", "expr3 k"]),
        # The sky gets filled from the ML round it, so it moves with the model's drift like the
        # rest and doesn't drag the match: a normalised blur by default, or Inpaint2 (NukeX).
        # The sky gets the blurred ML round it (a linear blur of the non-sky ML only), so it moves
        # with the model's drift like the rest and doesn't drag the match.
        ("MLBlur", "Blur", ["MLPrep"],
         ["channels {rgba.red rgba.green -rgba.blue none}", "size {{input.width/8}}",
          "disable {{!parent.fill_with}}"]),
        ("MLFill", "MergeExpression", ["MLPrep", "MLBlur"],
         ["inputs 2", "channel0 rgba", "expr0 %s" % q(
             "B.green > 0.5 ? B.red : A.green > 1e-6 ? A.red/A.green : parent.match_fill"),
          "channel1 none", "channel2 none", "channel3 none"]),
        ("MLInpaint", "Inpaint2", ["MLPrep"],
         ["inputs 1", "channels rgb", 'fillRegion "Source Inverted Alpha"',
          "disable {{parent.fill_with}}"]),
        ("MLInpaintGrey", "Expression", ["MLInpaint"],
         ["channel0 rgba", "expr0 red", "channel1 none", "channel2 none", "channel3 none"]),
        ("FillSwitch", "Switch", ["MLInpaintGrey", "MLFill"], ["inputs 2", "which {{parent.fill_with}}"]),
        ("HoldFrame", "FrameHold", ["FillSwitch"], ["firstFrame {{parent.hold_frame}}"]),
        ("Transfer", "ColorTransfer", ["FillSwitch", "HoldFrame"],
         ["inputs 2", "ROI {%s}" % " ".join(
             '{"parent.match_over == 0 && parent.match_box.r > parent.match_box.x ? parent.match_box.%s : '
             'parent.match_over == 2 ? bbox.%s : format.%s"}' % (c, c, c) for c in "xyrt")]),
        ("MatchSwitch", "Switch", ["MLPrep", "Transfer"], ["inputs 2", 'which {{"parent.match_hold && !parent.stab_on"}}']),
        # Edge detail (optional): the ML's depth edges, re-cut along the plate's. Grey ML (sky = sky) with the
        # plate's luma in green; the near / far depth round each pixel (Dilate); a matte from where the ML
        # sits between them, sharpened by a guided filter on the luma; depth blended between near and far.
        ("EdgeIn", "MergeExpression", ["WithDepth", "MatchSwitch"],
         ["inputs 2",
          "temp_name0 m", "temp_expr0 %s" % q("B." + ml_val + "/parent.ml_scale"),
          "temp_name1 d", "temp_expr1 %s" % q("parent.ml_flip ? 1 - m : m"),
          "channel0 {rgba.red -rgba.green -rgba.blue none}", "expr0 %s" % q(
              "(min(d, parent.sky_ml) >= parent.sky_ml || A.red != A.red) ? parent.sky_ml : min(A.red, parent.sky_ml)"),
          "channel1 {-rgba.red rgba.green -rgba.blue none}",
          "expr1 %s" % q(
              "parent.edge_hl > 0 ? min(0.2126*B.red + 0.7152*B.green + 0.0722*B.blue, parent.edge_hl) : "
              "0.2126*B.red + 0.7152*B.green + 0.0722*B.blue"),
          "channel2 none", "channel3 none"]),
        ("EdgeFar", "Dilate", ["EdgeIn"],
         ["channels {rgba.red -rgba.green -rgba.blue -rgba.alpha}", "size {{parent.edge_radius}}"]),
        ("EdgeNear", "Dilate", ["EdgeIn"],
         ["channels {rgba.red -rgba.green -rgba.blue -rgba.alpha}", "size {{-parent.edge_radius}}"]),
        # red far, green luma, blue near, alpha the depth itself
        ("EdgeNF1", "Copy", ["EdgeFar", "EdgeNear"], ["inputs 2", "from0 rgba.red", "to0 rgba.blue"]),
        ("EdgeNF2", "Copy", ["EdgeNF1", "EdgeIn"], ["inputs 2", "from0 rgba.red", "to0 rgba.alpha"]),
        # The soft foreground share, and the sums a guided filter needs: m, g, g*m, g*g.
        ("EdgeM0", "Expression", ["EdgeNF2"],
         ["temp_name0 sp", "temp_expr0 %s" % q("r - b"),
          "temp_name1 m", "temp_expr1 %s" % q("sp > 1e-6 ? clamp((r - a)/sp, 0, 1) : 0"),
          "channel0 {rgba.red -rgba.green -rgba.blue none}", "expr0 m",
          "channel1 {-rgba.red rgba.green -rgba.blue none}", "expr1 g",
          "channel2 {-rgba.red -rgba.green rgba.blue none}", "expr2 g*m",
          "channel3 alpha", "expr3 g*g"]),
        ("EdgeBlur1", "Blur", ["EdgeM0"],
         ["channels rgba", "filter box", "size {{parent.edge_detail*2}}", "crop false"]),
        ("EdgeAB", "Expression", ["EdgeBlur1"],
         ["temp_name0 aa", "temp_expr0 %s" % q("(b - g*r)/(a - g*g + 0.001)"),
          "channel0 {rgba.red -rgba.green -rgba.blue none}", "expr0 aa",
          "channel1 {-rgba.red rgba.green -rgba.blue none}", "expr1 %s" % q("r - aa*g"),
          "channel2 none", "channel3 none"]),
        ("EdgeBlur2", "Blur", ["EdgeAB"],
         ["channels rgba", "filter box", "size {{parent.edge_detail*2}}", "crop false"]),
        # Step or ramp: the depth spread at half the reach (alpha), to tell an edge from a slope.
        ("EdgeFar2", "Dilate", ["EdgeIn"],
         ["channels {rgba.red -rgba.green -rgba.blue -rgba.alpha}", "size {{parent.edge_radius/2}}"]),
        ("EdgeNear2", "Dilate", ["EdgeIn"],
         ["channels {rgba.red -rgba.green -rgba.blue -rgba.alpha}", "size {{-parent.edge_radius/2}}"]),
        ("EdgeHalf", "MergeExpression", ["EdgeFar2", "EdgeNear2"],
         ["inputs 2", "channel0 {rgba.red -rgba.green -rgba.blue none}", "expr0 %s" % q("B.red - A.red"),
          "channel1 none", "channel2 none", "channel3 none"]),
        ("EdgeRamp", "Copy", ["EdgeBlur2", "EdgeHalf"], ["inputs 2", "from0 rgba.red", "to0 rgba.alpha"]),
        ("EdgeOut", "MergeExpression", ["EdgeNF2", "EdgeRamp"],
         ["inputs 2"] + EDGE_TEMPS + [
          "temp_name3 w", "temp_expr3 %s" % q(EDGE_W),
          "channel0 {rgba.red -rgba.green -rgba.blue none}",
          "expr0 %s" % q("B.alpha + w*((B.red - m*sp) - B.alpha)"),
          "channel1 none", "channel2 none", "channel3 none"]),
        ("EdgeSwitch", "Switch", ["MatchSwitch", "EdgeOut"], ["inputs 2", "which {{parent.edge_on}}"]),
        # The remap: only knob values, no Python, so it renders anywhere. B is the plate (its
        # channels pass through), A the (matched) ML in red; the sky stays sky.
        ("Remap", "MergeExpression", ["WithDepth", "EdgeSwitch"],
         ["inputs 2",
          "temp_name0 m", "temp_expr0 %s" % q("B." + ml_val + "/parent.ml_scale"),
          "temp_name1 d", "temp_expr1 %s" % q(
              "(min(parent.ml_flip ? 1 - m : m, parent.sky_ml) >= parent.sky_ml || A.red != A.red ? "
              "parent.sky_ml : min(A.red, parent.sky_ml))*"
              "((parent.match_hold && !parent.stab_on) ? parent.ml_gain(parent.hold_frame) : parent.ml_gain) + "
              "((parent.match_hold && !parent.stab_on) ? parent.ml_offset(parent.hold_frame) : parent.ml_offset) + "
              "((parent.match_hold && !parent.stab_on) ? parent.ml_tilt_x(parent.hold_frame) : parent.ml_tilt_x)*((x + 0.5)/width - 0.5) + ((parent.match_hold && !parent.stab_on) ? parent.ml_tilt_y(parent.hold_frame) : parent.ml_tilt_y)*((y + 0.5)/height - 0.5)"),
          "temp_name2 f", "temp_expr2 %s" % q(curve_expression()),
          "temp_name3 g", "temp_expr3 %s" % q("max(parent.stab_far > 0 ? min(parent.far > 0 ? min(f, parent.far) : f, parent.stab_far) : (parent.far > 0 ? min(f, parent.far) : f), 1e-6)"),
          "channel0 depth", "expr0 %s" % q("parent.output_as ? 1/g : g"),
          "channel1 none", "channel2 none", "channel3 none"]),
        # Error vs CG: green where they agree, red farther, blue nearer (full at 10 %).
        ("ErrorView", "MergeExpression", ["BandSwitch", "cg"],
         ["inputs 2",
          "temp_name0 c", "temp_expr0 %s" % q(cg_val),
          "temp_name1 cz", "temp_expr1 %s" % q("c > 0 ? (parent.cg_inverse ? 1/c : c) : 0"),
          "temp_name2 e", "temp_expr2 %s" % q(rel),
          "temp_name3 m", "temp_expr3 %s" % q("B.%s/parent.ml_scale" % ml_val),
          "expr0 %s" % q("cz > 0 ? clamp(e/0.1, 0, 1) : 0.35*m"),
          "expr1 %s" % q("cz > 0 ? clamp(0.5 - 5*abs(e), 0, 0.5) : 0.35*m"),
          "expr2 %s" % q("cz > 0 ? clamp(-e/0.1, 0, 1) : 0.35*m"),
          "channel3 none"]),
        # Edge views (what the stage does, whether it is on or not): the near / far split inside the edge band,
        # and how far it moves the depth (red nearer, blue farther), over the dimmed plate.
        ("EdgeMatteView", "MergeExpression", ["EdgeNF2", "EdgeRamp"],
         ["inputs 2"] + EDGE_TEMPS + [
          "temp_name3 w", "temp_expr3 %s" % q(EDGE_W_VIEW),
          "expr0 %s" % q("0.25*B.green/(1 + B.green)*(1 - w) + w*(m*1.0 + (1 - m)*0.1)"),
          "expr1 %s" % q("0.25*B.green/(1 + B.green)*(1 - w) + w*(m*0.55 + (1 - m)*0.4)"),
          "expr2 %s" % q("0.25*B.green/(1 + B.green)*(1 - w) + w*(m*0.1 + (1 - m)*1.0)"),
          "channel3 none"]),
        ("EdgeChangeView", "MergeExpression", ["EdgeNF2", "EdgeRamp"],
         ["inputs 2"] + EDGE_TEMPS + [
          "temp_name3 w", "temp_expr3 %s" % q(EDGE_W),
          "expr0 %s" % q("0.25*B.green/(1 + B.green) + clamp(-w*((B.red - m*sp) - B.alpha)/(0.1*max(parent.edge_span, 1e-3)/parent.ml_scale), 0, 1)"),
          "expr1 %s" % q("0.25*B.green/(1 + B.green)"),
          "expr2 %s" % q("0.25*B.green/(1 + B.green) + clamp(w*((B.red - m*sp) - B.alpha)/(0.1*max(parent.edge_span, 1e-3)/parent.ml_scale), 0, 1)"),
          "channel3 none"]),
        ("ViewOutput", "Switch", ["BandSwitch", "ErrorView", "EdgeMatteView", "EdgeChangeView", "BandMarks"],
         ["inputs 5", "which {{parent.view}}"]),
        # What 'fit to CG' reads: impulse-filtered, so no proxy pixel mixes two depths.
        ("ProxyML", "Reformat", ["ml"], proxy("ml")),
        ("ProxyCG", "Reformat", ["cg"], proxy("ml")),
        ("ProxyMatte", "Reformat", ["matte"], proxy("ml")),
        ("Output1", "Output", ["ViewOutput"], []),
    ]
    at = [o[0] for o in out].index("Remap") + 1
    out[at:at] = band_nodes()
    at = [o[0] for o in out].index("ViewOutput")
    out[at:at] = band_view_nodes()
    return out


MODULES = [
    ("Inputs", 0x4a5a6aff, r"ml|cg|matte"),
    ("Match to hold frame", 0x4a4a6aff, r"WithDepth|ML(Prep|Inpaint|InpaintGrey|Blur|Fill)|FillSwitch|HoldFrame|Transfer|MatchSwitch"),
    ("Edge detail (optional)", 0x5a4a4aff, r"Edge(?!Switch|MatteView|ChangeView).*"),
    ("Remap (the curve, from the point knobs)", 0x3a5a4aff, r"Remap|EdgeSwitch"),
    ("Floor bands (optional)", 0x4a5a4aff, r"Band(?!View|Marks).*"),
    ("Views", 0x5a4a6aff, r"ErrorView|EdgeMatteView|EdgeChangeView|BandView.*|BandMarks|ViewOutput"),
    ("Read by 'fit to CG'", 0x5a5a3aff, r"Proxy.*"),
    ("Output", 0x6a4a4aff, r"Output\d*"),
]
HINTS = {"modules": MODULES, "left": [r"matte", r"MLBlur", r"EdgeFar2", r"EdgeNear2"], "labels": {"ViewOutput": "view", "MatchSwitch": "match to hold frame"},
         "direct": []}


def write(path, kind):
    out = ["version 15.1 v3", "%s {" % kind, " name EzDepthMatch1",
           " knobChanged " + q(KNOB_CHANGED), " onCreate " + q(SHOW_HANDLES + REFRESH), " tile_color 0x4a7a9aff",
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
        var[name] = "N%08x" % (0x2e900000 + len(var))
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
