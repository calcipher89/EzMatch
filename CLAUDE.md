# CLAUDE.md

EzMatch is a Nuke Group/gizmo that compares a comp with a reference image zone by zone and
reports what differs in artist words. It is the measuring node of the ezTools reference-match
workflow (siblings: EzAtmosScatter, EzDepthHaze, EzCloudGen, EzCloudShafts). See README.md.

## Commands

    python3 python/build_group.py                     # writes groups/EzMatch_group.nk + gizmos/EzMatch.gizmo
    python3 tests/validate_stage0.py ref.png [render.png ...]
    python3 tests/test_nuke_glue.py ref.png comp.png [--crop-ref y0,y1]
    python3 python/ezmatch_offline.py ref.png comp.png
    python3 tests/test_match_roundtrip.py              # solver round trip, synthetic
    python3 tests/test_match_glue.py                   # match haze / undo through the stored code
    python3 tests/test_match_sun_sky.py                # match sky / match sun glow round trips
    python3 tests/test_match_clouds.py                 # cloud statistics + match clouds round trips
    python3 tests/test_looks.py                        # looks: save/load/match to look, folders, match all
    python3 tests/test_regions.py                      # comp horizon from depth with cloud depth in the sky
    python3 tests/test_clear_sky.py                    # sky keys hold still with cloud painted in
    python3 tests/test_phantom_cloud.py                # hazy / warm clear sky doesn't read as cloud
    python3 tests/test_phantom_sunset.py               # hazy sunset sky (warm band fading with azimuth) isn't cloud
    python3 tests/test_hidden_anchor.py                # sky / haze / glow keys under a deck (demo render proxies)
    python3 tests/test_match_base.py                   # match all's sky + haze stage on a coupled stand-in
    python3 tests/test_hints.py                        # every readout hint names an Easy slider and its tool
    ARTIST_SCENE=scene.nk ARTIST_SCRIPTED=1 Nuke15.1.exe --nukex -i --gpu -t tests/nuke_artist.py   # acceptance 3 panel proxy
    EZMATCH_SCENE=scene.nk Nuke15.1.exe --nukex -i --gpu -t tests/nuke_looks.py   # looks end to end in NukeX
    EZCLOUDGEN_ROOT=... python3 tests/kernel_match_clouds.py  # match clouds on real EzCloudGen kernel renders (CPU, g++)
    python3 python/build_sunglow.py                   # writes groups/EzSunGlow_group.nk + gizmos/EzSunGlow.gizmo
    python3 python/build_depthmatch.py                # writes groups/EzDepthMatch_group.nk + gizmos/EzDepthMatch.gizmo
    python3 tests/test_depthmatch.py                  # EzDepthMatch fit on synthetic depth + expression == library
    python3 tests/test_depthmatch_range.py            # EzDepthMatch frame ranges: auto keys, points, temporal filter
    Nuke15.1.exe --nukex -i -t tests/nuke_depthmatch.py [group or gizmo]   # EzDepthMatch end to end in NukeX
    Nuke15.1.exe --nukex -i -t tests/nuke_ui.py [group or gizmo]           # EzDepthMatch panel + Floor bands view
    NUKE_EXE=... python3 tests/nuke_gui_click.py [group or gizmo]          # EzDepthMatch buttons: real clicks in a NukeX window == terminal

No CI. Test in NukeX 15.1 by importing the built group.

## Constraints

- Self-contained: no init.py/menu.py needed at the studio; all code lives in the node's hidden
  `ezmatch_code` knob (ezmatch_lib.py + ezmatch_nuke.py). The repo's init.py/menu.py are only
  for a home plugin path.
- Pure Python in the node: numpy is not assumed in studio Nuke. Pixel reads go through
  node.sample() on the 240-wide proxies (ProxyRef, ProxyComp).
- No BlinkScript. Never hand-edit the generated .nk/.gizmo; rebuild with build_group.py.
- Only numbers are read from images; knobs change only on a button press. Match buttons move
  only another tool's Easy sliders, through that tool's own stored code (EzDepthHaze:
  base64 `tool_code`, `apply_easy`, `rebase`), never its advanced knobs directly.
- node_layout.py treats a node without an `inputs N` line as single-input: give every
  multi-input node in build_group.py its `inputs N`.
- Test images must be synthetic or our own renders; never commit references or studio plates.
- One change per PR, against main. Bump VERSION and the README status line per release.
