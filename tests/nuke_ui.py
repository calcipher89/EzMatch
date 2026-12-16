"""EzDepthMatch panel and Floor bands view in NukeX (0.9.0): the tabs and their knobs, the legend and band rows
following the state, the view drawing nothing without bands and a stripe per band with them, strength 0 leaving
the depth alone, and the view never touching the depth.
Run: Nuke15.1.exe --nukex -i -t tests/nuke_ui.py groups/EzDepthMatch_group.nk"""
import os
import sys
import nuke

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nuke_edge as T

TAB1 = ["intro", "view", "view_key", "ml_channel", "cg_channel", "first_frame", "last_frame", "fit_btn",
        "analyze_btn", "stab_btn", "readout", "details"]
KEPT = ["stab_lock", "stab_window", "stab_bands", "band_on", "band_blend", "band_soft", "band_cap", "band_e0",
        "band_e1", "band_e2", "band_e3", "band_e4", "band1_lo", "band4_hi", "band1_gain", "band4_gain", "edge_on",
        "edge_radius", "edge_detail", "edge_strength", "edge_crisp", "edge_ramp", "edge_hl", "edge_span", "far",
        "sky_ml", "ml_scale", "ml_near", "cg_kind", "points", "edge_margin", "step", "keys", "key_tol",
        "match_hold", "hold_frame", "match_over", "fill_with", "output_as", "units_to_metres", "stab_on",
        "stab_cap", "stab_far", "error_pct", "drift_pct", "curve", "apply_btn", "reset_btn", "points_btn",
        "ml_gain", "ml_offset", "ml_tilt_x", "ml_tilt_y", "ml_1", "z_8", "advanced", "details"]
NEW = ["view_key", "band_note", "band_show", "edge_show", "band_key", "band1_amt", "band2_amt", "band3_amt", "band4_amt"]


def main():
    nuke.addFormat("256 256 1 ezdm_ui")
    T.GROUP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "groups/EzDepthMatch_group.nk")
    node = T.load()
    check = T.check
    for k in KEPT + NEW + TAB1:
        check(node.knob(k) is not None, "knob %s exists" % k)
    for t in ("refine_tab", "advanced_tab", "points_tab", "about"):
        check(node.knob(t) is not None, "tab %s exists" % t)
    tabs, cur = {}, None
    for kn in node.allKnobs():
        if kn.Class() == "Tab_Knob" and kn.name() in ("ezdepthmatch", "refine_tab", "advanced_tab", "points_tab", "about"):
            cur = kn.name()
            tabs[cur] = []
        elif cur is not None:
            tabs[cur].append(kn.name())
    check(list(tabs)[:5] == ["ezdepthmatch", "refine_tab", "advanced_tab", "points_tab", "about"], "tabs in order: %s" % list(tabs))
    for k in TAB1:
        check(k in tabs.get("ezdepthmatch", []), "%s is on tab 1" % k)
    for k in ("stab_lock", "stab_cap", "band_on", "edge_on", "far", "band1_amt"):
        check(k in tabs.get("refine_tab", []), "%s is on Refine" % k)
    for k in ("ml_scale", "step", "keys", "output_as", "stab_on", "curve", "reset_btn"):
        check(k in tabs.get("advanced_tab", []), "%s is on Advanced" % k)
    for k in ("stab_lock", "edge_on", "ml_scale", "step", "band_on", "far"):
        check(k not in tabs.get("ezdepthmatch", []), "%s is not on tab 1" % k)
    check("points_btn" in tabs.get("points_tab", []), "fit from points is on Points")
    check(node["view"].values()[-1] == "Floor bands", "Floor bands is the last view")
    check(node["band1_amt"].value() == 1.0, "strength defaults to 1")
    check(node["readout"].value() == "Nothing done yet.", "initial readout")

    base = nuke.nodes.Constant(format="ezdm_ui", channels="rgba")
    ml = nuke.nodes.Expression(inputs=[base])
    ml["expr0"].setValue("0.3 + y/640.0")
    for c in ("channel1", "channel2", "channel3"):
        ml[c].setValue("none")
    node.setInput(0, ml)
    node.setInput(1, nuke.nodes.Constant(format="ezdm_ui", channels="rgba"))
    node["ml_chan"].setValue("rgba.red")
    T.run_code(node, "refresh_panel")

    # no bands: the note says so, the view has no stripe, the legend follows the view
    check("No floor bands" in node["band_note"].value(), "note: no bands")
    check(node["view_key"].value() == "The finished depth, in depth.Z.", "legend of Result")
    node["view"].setValue("Floor bands")
    T.run_code(node, "refresh_panel")
    check("Stripes are the floor bands" in node["view_key"].value() and node["view_key"].value().endswith("before rendering."),
          "legend of Floor bands")
    node["view"].setValue("Result")
    depth0 = [node.sample("depth.Z", 128.5, y + 0.5) for y in (5, 60, 120, 200)]

    # a band by hand: rows 0 to 0.3, a window round its depth
    for k, v in (("band_e0", 0.0), ("band_e1", 0.3), ("band_e2", 0.3), ("band_e3", 0.3), ("band_e4", 0.3),
                 ("band1_lo", 0.29), ("band1_hi", 0.42)):
        node[k].setValue(v)
    T.run_code(node, "refresh_panel")
    check("1 floor band found" in node["band_note"].value() and "orange" in node["band_note"].value(), "note: one band")
    node["view"].setValue("Floor bands")
    inside = node.sample("rgba.red", 20.5, 20.5)
    above = node.sample("rgba.red", 20.5, 200.5)
    check(inside > above + 0.1, "stripe in the band's rows (%.3f vs %.3f)" % (inside, above))
    node["view"].setValue("Result")
    depth1 = [node.sample("depth.Z", 128.5, y + 0.5) for y in (5, 60, 120, 200)]
    check(depth1 == depth0, "the view and the band knobs leave the depth alone while bands are off")

    # strength 0 with bands on and a gain: the depth equals bands off
    node["band_on"].setValue(True)
    node["band1_gain"].setValue(1.05)
    node["band1_amt"].setValue(0.0)
    zero = [node.sample("depth.Z", 128.5, y + 0.5) for y in (5, 60, 120, 200)]
    check(zero == depth0, "strength 0 equals bands off")
    node["band1_amt"].setValue(1.0)
    one = [node.sample("depth.Z", 128.5, y + 0.5) for y in (5, 60, 120, 200)]
    check(abs(one[0] / depth0[0] - 1.05) < 1e-3 and one[3] == depth0[3], "strength 1 applies the gain in the band only")
    node["view"].setValue("Floor bands")
    one_v = [node.sample("depth.Z", 128.5, y + 0.5) for y in (5, 60, 120, 200)]
    check(one_v == one, "the Floor bands view leaves depth.Z as it is")

    # the buttons
    node["view"].setValue("Result")
    T.run_code(node, "band_show_button")
    check(node["view"].value() == "Floor bands", "show / hide bands shows the view")
    T.run_code(node, "band_show_button")
    check(node["view"].value() == "Result", "and hides it")
    T.run_code(node, "edge_show_button")
    check(node["view"].value() == "Edge matte", "show edge matte")
    node["view"].setValue("Result")

    # folds start closed (Nuke writes n 2 for a closed group), and the result line survives a save as a gizmo does
    # (a text knob's value isn't saved, the hidden string is)
    src = open(T.GROUP).read()
    check(" n 1}" not in src and src.count(" n 2}") == 4, "the four folds are written closed (n 2)")
    node["readout_txt"].setValue("<b>kept</b>")
    node["readout"].setValue("Nothing done yet.")
    T.run_code(node, "refresh_panel")
    check(node["readout"].value() == "<b>kept</b>", "refresh_panel puts the stored result line back")

    # reset clears the bands too
    T.run_code(node, "reset_button")
    check(node["band_e1"].value() == 0 and node["band1_hi"].value() == 0 and not node["band_on"].value(),
          "reset: no stale bands")
    check("No floor bands" in node["band_note"].value(), "reset: note")
    print("\n%s" % ("FAILED %d" % len(T.FAILS) if T.FAILS else "ALL PASS"))
    if T.FAILS:
        sys.exit(1)


main()
