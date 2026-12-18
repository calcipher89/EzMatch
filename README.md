# EzMatch

A small Nuke node that compares your comp with a reference image, zone by zone, and tells you
in words what is off and which knob to try. It is the measuring half of the ezTools'
"match the reference" workflow (EzAtmosScatter, EzDepthHaze, EzCloudGen, EzSunGlow).

## Quick start (10 minutes)

1. Plug your comp into **comp** and the reference image into **ref** (crop top / bottom for
   letterbox bars).
2. Press **detect regions**. Pick **view: Regions (Reference)** and **Regions (Comp)** and check
   the horizon line and the sun ring; drag the handles if they're off.
3. Sunset or sunrise from high above: pick starting look **Aerial Sunset**, press **apply
   starting look**. Any other shot: skip the look. Then press **match all** (2 to 3 minutes).
4. Read the **readout**. Each line names a zone, what's off, and the fix, e.g.
   *far away R/B 0.71 vs 0.62: too warm: lower warmth (EzDepthHaze Easy): match haze*. Nudge
   that Easy slider on that tool (or press the match button named), then press **measure**.
   **undo match** puts every slider a match moved back.

Which Easy slider does what:

| tool (Easy tab) | slider | moves |
|---|---|---|
| EzAtmosScatter | exposure / warmth | sky brightness / sky warmth (sky and horizon R/B) |
| EzAtmosScatter | sky / haze | bluer air / whiter, thicker air |
| EzAtmosScatter | glow size / halo | glow round the sun in the sky |
| EzDepthHaze | haze | land contrast and crispness (more haze: flatter, softer) |
| EzDepthHaze | exposure / warmth | land brightness against the sky / land warmth (far and mid R/B) |
| EzDepthHaze | glow | land brighter and warmer toward the sun |
| EzCloudGen | cover / softness / underside / lit | how much cloud / edges / dark undersides / sunlit side |
| EzSunGlow | sun core, core size / bloom, bloom size | the white core / the wide glare round the sun |

A line that says "no Easy slider" names an Advanced knob; "framing, not a tool" means the
camera or the handles.

## Status

EzDepthMatch 0.10.0: **stabilise can use the CG.** The button is now just *stabilise* (section *Steady the shot*) with a tick box *use the CG when plugged in* (off by default, so nothing changes unless it is ticked). Ticked with a CG plugged in, stabilise steadies the ML as before, then reads the CG on every frame of the range and fits one curve for the whole shot to the stabilised ML: the depth comes out in CG units, the far cap and floor band windows are converted through that curve, and *error %* is keyed per frame. With *lock background* on, the readout warns when the CG says the depth still moves against the locked background (turn lock off if the camera dollies); with lock off, each frame's gain and offset come from the CG fit, so a dolly follows the CG. If the background lies past the farthest CG, the curve's last slope carries on and the readout says so. Needs CG on at least 3 frames; otherwise it stabilises without it and says why. Offline check: tests/test_stab_cg.py.

EzDepthMatch 0.9.0: **a simpler panel and a Floor bands view.** The first tab now holds only what gets a result: view, channels, frames, *fit to CG* and *analyze range* (with CG), *stabilise (no CG)*, and the result line. The optional parts moved to a **Refine** tab (lock background, smoothing, floor bands, edge detail, farthest distance, with an on/off or a strength to compare); the settings you rarely touch and the numbers the buttons write are on **Advanced**; *fit from points* is on **Points**. Knob names, defaults and the depth are unchanged. The new view **Floor bands** draws a stripe over the dimmed plate for each band (orange, blue, yellow, purple from the bottom): solid where the band steadies the depth, diagonal lines where its depth window leaves it alone (a person, the wall), and a bright bar in each stripe (dimmed while *use floor bands* is off) for this frame's push (right farther, left nearer, one tick is 1%), so the tiny correction can be seen. *show / hide bands* flips to it; each band in use has a *strength* (1 as before, 0 off) and a *top edge*. Stabilise now clears old band edges when it finds no floor. Set the view back to Result before rendering.

EzDepthMatch 0.8.0: **floor bands** for stabilise (lock background; *floor bands* box, on by default). Stabilise now also looks at the depth profile from the bottom of the frame up. Where it finds a floor (the profile rises to the wall's level over flat runs and steps), it makes up to four soft-edged horizontal bands, each with a depth window so the wall and a subject standing on the floor are left alone, and keys a level gain per band (*band 1 to 4 gain*) that puts the band on its own slow trend (*trend frames*, capped by *band cap*, 10%). *Bands on* switches the whole pass; off, the depth is exactly what it was without bands. On a shot with no floor nothing is added, and the readout says so. Edges, windows and gains are knobs you can edit; the bands are fixed in the frame, so a shot that tilts or moves up and down should turn the pass off. Simulated on a MoGe 3 sequence of a walking figure: floor flicker per pixel per frame drops about 70% (strip 0.89% -> 0.23%, shelf 0.60% -> 0.19%) with the wall unchanged; a subject standing on the floor follows the floor's correction where its feet sit at the floor's depth, so check the band's top edge at the feet.

EzDepthMatch 0.7.0: **lock background** for stabilise (no CG), on by default. It holds the background (the pixels at the far level) at one depth for the whole shot and holds its tilt still (new keyed *tilt x* / *tilt y*), steadies the nearer depth (a subject) to its own slow movement relative to the background (*trend frames*; 0 holds it flat; the gain may stray at most 25% from the plain gain so the correction stays calm), and caps the few far pixels that jump from frame to frame (*far cap*, 1.25 times the background; 0 is off; the sky is capped too, and stabilise sets the CG *far distance* back to 0). On a MoGe 3 sequence of a walking figure (camera moving sideways), measured from the rendered depth: background drift 14% -> 0.4%, background flicker per pixel per frame 0.49% -> 0.13%, the figure's jitter per frame 1.6% -> 0.3%. The floor at the bottom of the frame still jumps about 1% per frame. Turn it off when the camera really moves in or out, so the slow change stays. *Match to hold frame* is ignored after a stabilise (the *stabilised* box shows it): it would swap the per-frame keys for the hold frame's and add its own per-frame level change.

EzDepthMatch 0.6.0: **stabilise (no CG)**, an **ML range** knob and an **edge depth span** knob (what depth change counts as an edge for edge detail, in the ML's units; stabilise sets it from the shot, so a large ML range doesn't switch edge detail off). Without CG, *stabilise* reads each frame's far level of the ML (90th percentile, or 10th when *ML near is* says far is low), builds the shot's slow trend (a moving median over *trend frames*, default 12; 0 holds the first frame's level), and keys *ML gain* so every frame sits on the trend. It sets ML range to cover the ML's values, a straight curve, and the depth comes out in the ML's own units; frames with no usable depth take the nearest good frame's level. On a MoGe 3 depth sequence of a walking figure the far level's frame-to-frame jitter fell 81% (0.0328 to 0.0062) with the slow trend kept. *Fit to CG* afterwards replaces these gains. The edge suggestion now skips holes in the ML (0, NaN, huge), measures the plate's levels and grain in windows centred on its own edge, scales its log floor to the plate's level (so dim plates keep their contrast), pools five frames across the shot, uses only depth edges where the plate has a real edge too (0.1 stop or more), and leaves the edge settings alone, saying so, when the plate shows no more contrast at the ML's edges than its grain.

EzDepthMatch 0.5.0: edge detail grows three things.
- **Edge views** in the view menu: *Edge matte* (orange where the stage pulls the depth to the near side, blue to the far side, over the dimmed plate) and *Edge change* (red where the depth moves nearer, blue where farther). They show what the stage does even with it off, so you can tune reach, detail, crispness and strength by eye, and leaks show as blotches away from edges.
- **highlight limit** caps the plate's brightness in the guide (0 is off), for specular highlights or bright sky on an edge.
- **suggest edge settings** (and **analyze range**, which does it at the end) measures the ML's edges against the plate's on this frame (profiles at full resolution across the strongest ML edges) and sets edge reach, detail size and crispness as a starting point; the readout says why. If the plate has no more contrast at its edges than its grain, it says edge detail may add little.
- **Blink version**: `groups/EzDepthMatch_blink_group.nk` / `gizmos/EzDepthMatch_blink.gizmo` run the edge stage as one kernel (`blink/EzDepthEdge.blink`, three passes) instead of the stock-node chain: same maths, pixel aspect aware, no bounding-box growth. In NukeX on the synthetic scene: band error 2.13 vs 2.16, hair match 0.944 vs 0.943, depth within 0.03 of the stock chain. Built by `python/build_blink_variant.py` in NukeX only (the kernel hash is made by Nuke; never edit it by hand). The first render compiles the kernel (about 8 s on the PC's GPU; longer on CPU-only farm nodes, cached after), and the edge views still show the stock chain's matte. Its kernel reads the whole reach window per pixel (no separable passes yet), so a large reach (suggestions stop at 32) is slow on CPU-only machines; a sampling note: an inverted ML needs a fit or analyze first so the stage knows which end is near.

EzDepthMatch 0.4.1: edge detail gets **ignore ramps** (on by default). A smooth slope in the ML (a floor or wall
receding) has no edge to re-cut, but the stage saw a near and far across it and copied the plate's texture into
it. Now it acts only where the depth changes in a step (the spread over half the reach has to be most of the
spread over the full reach). Synthetic textured floor ramp in NukeX: depth change 1.05 -> 0.07 (of a 50 range);
hair test still passes (band error 4.02 -> 2.16, hair match 0.885 -> 0.943).

EzDepthMatch 0.4.0: optional **edge detail** (off by default; off is the same image as 0.3.2). The ML blurs
depth edges, so hair and fine detail are lost. Round every depth edge the stage takes the near and far depth
within **edge reach** pixels, finds where the ML sits between them, sharpens that matte with a guided filter on
the plate's luma (the ml input's rgb, so keep the ML in another channel), and blends the depth between near and
far by it. Away from edges nothing changes and the depth can't pass the near or far value, so no halos.
Knobs: edge reach, detail size, strength, crispness. Synthetic hair scene in NukeX: band error 3.84 -> 1.83,
hair match to the true matte 0.88 -> 0.94. Limits: it can only recover detail within the reach of an ML edge
and where the plate shows it (dark hair on a dark background stays as the ML); the guide is the plate's luma,
so plate grain and texture can leak a little into the depth.

EzDepthMatch 0.3.2: a **reset all** button (Advanced tab) puts every knob back to its default (no keys, points or handles, straight curve; inputs stay plugged; undoable), and **ML channel** now defaults to depth.Z like CG channel.

EzDepthMatch 0.3.1: **sky fill** for the hold-frame match: blur (default) or Inpaint2. Inpaint
looks more even but carries the horizon's near-1 ML up the sky, which drifts less than the rest and
holds the match back (a x1.08 ML step: 16% to 4.8% with inpaint, to 2% with blur); **drift %** now shows only the
model's level drift (the keys' effect), 0 on a steady shot.

EzDepthMatch 0.3.0: **match to hold frame** (a ColorTransfer to the depth's levels on the frame
the fit read) replaces temporal smooth, which doubled edges on moving objects and motion blur; for
that, use a vector-based frame blend after the node. The readout is one summary line, with the
rest under **readout details**. Analyze range keys **error %** and **drift %** on every frame it
reads, so the Curve Editor shows the error over the shot.

EzDepthMatch 0.2.1: ML and CG channels are single channel menus, like Shuffle's (no text field).

EzDepthMatch 0.2.0: channel menus filled from each input; **analyze range** fits one curve for a
frame range and keys the ML's drift (gain and offset) only where it changes, like a camera
tracker's key frames; the curve's points show as handles in the viewer, and **fit from points**
refits through them; **temporal smooth** steadies depth that shimmers frame to frame (1 to 3 frames each side). The 0.1.0 knobs
'fit frames' and 'fit mode' are gone (analyze range replaces them); a 0.1.0 script warns about
them on load, and its fitted points still render.

EzDepthMatch 0.1.0 (new in this repo): remaps a plate's ML depth (0 to 1) into the matchmove's CG
depth with one button (see EzDepthMatch below). EzMatch itself is unchanged.

v0.10.5: the readout warns when EzCloudGen's
deck is under the camera, or the reference has cloud in the sky and the comp none, and names the
fix; a glow hint names the strength slider while it's at 0; a hint that would move a slider
against a bigger miss's hint on the same slider says so (the match button balances those). When the comp's sky is clipped to white and the reference's isn't, the
readout's first line says to lower EzAtmosScatter's exposure (clouds and the sun glow can't be
read on a white sky). If the sky goes white after match all, press undo match or lower exposure.
Known limit: day shots with cumulus have no starting look yet. From defaults, match all brings the
sky, haze and horizon close (our test render: 5 / 19 / 10 %) but not the sun glow (70 %) or the
cloud. If the sky goes white, press undo match.

v0.10.4: every readout hint names an Easy slider and its tool (sky and horizon warmth and
brightness to EzAtmosScatter, the land's to EzDepthHaze), or says there's no Easy slider for it;
the panel intro and this README start with the four-step quick start.

v0.10.3: **match all keeps the sky**: after the sky-and-haze step, the sky step and the second
pass, if the sky's typical miss went up by over 1 point from the run's start, that step's sky
sliders go back (the haze's stay) and the report says so.

v0.10.2: **starting look** + **apply starting look**: sets every tool's own starting look before
match all (Aerial Sunset: EzAtmosScatter 1.3's haze by each node's role, EzDepthHaze 1.13's Aerial
Sunset look, EzCloudGen 0.55's layer 1 off), and centres their Easy sliders on it.

Acceptance 2 (the Rocky sunset photo, from true midday defaults): pick 'Aerial Sunset', press
**apply starting look**, then **match all**. In NukeX that ends at sky 8.8%, glow 5.5%, horizon
13.6% in 134 s, against 14.5 / 34.4 / 18.1 for the hand-made look (r27).

Known limit: the haze ends at 21.9%, against r27's 13.5. The mid-distance haze stays a little too
warm and contrasty and the far haze a little too flat and cool, which are contrast misses no
single Easy slider fixes. The look also leaves the clouds off, so the photo's high cloud bands
are not there: turn EzCloudGen's layer 1 on and pick a high type by hand. From midday defaults
without the starting look, match all gets the sky to about 19% and the horizon to about 31%.

v0.10.1: match all matches the picture, not the settings. A step that would hide sky the
reference shows is refused; a slider the picture can't pin stays near where it was (the haze
amount in the sky-and-haze stage, the clouds' softness, underside and lit); and if the picture's
numbers aren't closer overall at the end, every slider goes back. The sky-and-haze stage again
needs 4 sky keys from 2 zones (0.10.0 ran it on one zone under a deck). The clouds' second pass
is gone, and the base's second pass runs only when it helps and there's time. A clipped zone gives
no contrast key, and a key a match hides counts at its penalised miss in the result.
Match all keeps to one 165 s budget: each step gets its share of what's left (at least what
its probes and one step need on a slow scene), and a step with no time left is skipped and named.

v0.10.0: match all under a cloud deck. 'sky brightness' and every L/sky key are read against the
first zone both pictures show clear (sky low away, sky mid away, horizon away, horizon toward
sun; clipped zones not compared), so a deck over the low sky no longer takes out the sky, haze
and glow brightness keys, and the sky-and-haze stage runs on it. A key a try hides counts as a
miss (it used to count as matched, and the search walked into it); a slider whose probe moves
nothing by 1% is left alone, and a step cut to its largest size must gain 2%. Match clouds also
compares each sky zone's clear share (where the cloud is, not only how much), and gets a short
second pass after sky and haze have moved.

v0.9.0: hazy sunset skies. A warm horizon band that fades away from the sun no longer reads as
cloud: the clear-sky colour now changes with azimuth along each height above the horizon, and a
chroma deficit under 4% of the sky's brightness counts as clear sky (a nearly grey hazy sky read
a 2% misfit as cloud). When cloud hides the sky (fewer than 4 sky keys, or none low on the side
away from the sun), match all skips the sky-and-haze stage and matches them one after the
other, as in 0.6, instead of letting the haze alone explain a whiter sky. The sky and glow steps
read the comp with its clouds on again: with the clouds off a sunset sky can blow out to white.
Under a deck that hides the low sky away from the sun, sky exposure and the sun glow are not
matched and haze goes by colour and contrast only. Press match all once; pressing it again can
move the haze.

v0.8.0: **match all** solves sky and haze together first. The depth haze veils the sky and the
atmos lights the haze, so matched one after the other the sky took the haze's share (and its
warmth with the wrong sign) and the haze undid it. Now the sky's exposure and warmth and the
haze's amount and warmth move in one solve, then come the clouds, the rest of the sky (with
exposure and warmth held firm), the rest of the haze and the sun glow. A step that is
already within 5% (every zone within 10%) doesn't run, so match all again from a matched comp
leaves it be. The single match buttons are unchanged.

v0.7.0: clear sky told from haze. The clouds' clear-sky colour is now fitted as blue minus red
in linear light (clear sky and glow add up there, and cloud scales it), along the height above
the horizon and the distance from the sun with no shape assumed; sky whose blue is clipped and
white glare round the sun aren't judged. A hazy, warm or glowing clear sky no longer reads as
thin cloud (it read up to 24% cover on a cloudless test sky; now 1-3%). Cloud numbers change a
little, so looks saved before 0.7 say to measure them again.

v0.6.0: matching with clouds in the sky. The comp's horizon is found from the land only (cloud
depth and **cloud alpha** no longer pass for it). The sky zones and glow rings read clear sky
only, filling in what cloud hides, and say when a zone is too cloudy to compare. Match sky
solves exposure and warmth first; match all runs a second, shorter pass on sky and haze; each
match keeps to **time per match** (30 s) and corrects for the draft renders it tries with.
Looks saved before 0.6 read their sky with the cloud in: the card says to measure them again.

v0.5.0: **looks** and **match all**. A look is what a matched shot leaves behind: the
reference's numbers (no pictures), the Easy sliders the matches found and a card in words. Load
one and the match buttons match its numbers, with no reference plugged in (see Looks below).

v0.4.0: measure and compare, and four match buttons: **match sky** (EzAtmosScatter 1.2's Easy
sliders), **match haze** (EzDepthHaze's), **match clouds** (EzCloudGen 0.51's) and **match sun
glow** (EzSunGlow's). Also in this repo: **EzSunGlow 0.1**, the camera's glare round a bright sun
(core glow, bloom, shoulder).

## Install

Nothing to install. Import `groups/EzMatch_group.nk` into a script (File > Import Script), or
put `gizmos/` on the plugin path and create EzMatch. It is plain Python and Nuke nodes, no
BlinkScript, and all its code lives on the node.

## Using it

1. Plug your result into **comp** (the B pipe, passed through untouched) and the reference image
   into **ref**. The reference is fitted to the comp's format (scaled to fill). Use **crop top**
   and **crop bottom** to drop letterbox bars or a caption strip first.
2. Press **detect regions**. It finds the horizon (the skyline of the far land) and the sun in
   both images and puts handles there. On the comp it uses the depth channel when there is one
   (**comp depth**, sky = 0 or beyond **sky depth**): each column is followed up from the bottom
   of the frame while it is land, so cloud (which EzCloudGen writes into depth too) is never
   taken for the skyline, and cloud in **cloud alpha** over 0.5 in front of a peak ends the land
   there. When that line and the one found in the picture are over 5% of the height or 2 degrees
   of tilt apart, it uses the depth line and says the picture disagrees.
3. Check the handles: pick **view: Regions (Reference)** or **Regions (Comp)**, set **handles for**
   to match, and drag the two horizon points and the sun in the viewer. Untick **in frame** when
   the sun is outside the picture (put its handle just outside, on its side).
4. Press **measure**. The readout lists the biggest differences, for example
   *far toward sun contrast 0.32 vs 0.21: too crisp: raise haze (EzDepthHaze Easy): match haze*.

5. Press **match haze** to let EzMatch move the EzDepthHaze's Easy sliders for you (below).

### Match haze

**match haze** finds the EzDepthHaze above the comp input (or the one named in **haze node**)
and moves four of its Easy sliders, re-rendering the comp after each try:

| slider | mainly matches (far and mid land, toward and away from the sun) |
|---|---|
| haze | contrast |
| exposure | brightness against the clear sky |
| warmth | warmth (R/B) |
| glow | how much brighter and warmer the land is toward the sun than away from it |

The four are solved together, not one after another: more haze also brightens and warms the
land, and exposure warms it too, so a slider solved alone would do the others' work. It measures
how each slider moves every zone (one render each), then steps all four at once (damped
Gauss-Newton, the slopes kept up to date from each new render), with each step capped and a
gentle pull back toward where you started. A step is kept only if it lowers the error. It stops
when every zone is within 3%, after 4 renders with no real gain, after 20 renders, or when
**time per match** (default 30 s) runs out, keeping the best it found; Esc cancels. The message
gives the time per try and says when the time ran out.

Tools that draft while a match tries (EzCloudGen at draft quality and Quarter resolution) read
a few percent off what full quality shows. So when one is in the chain, the comp is read once
at full quality before the match and once in draft at the same settings, and every try's
numbers are scaled by that ratio: the match aims at what the full-quality render will show.

Afterwards a message lists each slider's before and after value and the typical miss in the
haze zones before and after, and the readout shows what is left. If the sliders can't improve
the miss by at least 10%, it puts them back and says the difference is probably the terrain, the
sky or another node (it also keeps the result when its worst zone fell by almost a third and the
typical miss didn't rise). **undo match** puts the sliders back (Ctrl-Z works too). Only the Easy
sliders move, so the Advanced tab shows exactly what changed.

If Easy was never used on that EzDepthHaze, its current knobs become Easy's starting point
first (nothing about the look changes).

### Match sky and match sun glow

Press them in this order: **match sky**, **match haze**, **match clouds**, **match sun glow**. Each works like
match haze (sliders solved together, at most 20 renders within **time per match**, put back if
it can't improve the miss, **undo match** undoes the last one).

**match sky** drives the EzAtmosScatter (1.2 or later) above the comp, or the ones named in
**atmos node**. Several names, separated by spaces or commas, all get the same values, for a
scene with separate sky and haze atmos nodes. It moves exposure, sky, haze, warmth, glow size
and halo to match the clear sky: its on-screen brightness (**sky brightness**, the one
absolute number in the readout), how it brightens and warms toward the sun and the horizon,
its green/magenta, and the glow rings at 25% and 44% of the width from the sun. It first moves
exposure and warmth alone for a few renders, on the sky away from the sun (no glow there and
little cloud), then all six together with a pull toward that start that eases as it goes: left
to the six at once, exposure and warmth took up differences that belong to the haze, the clouds
or the glow. With an EzSunGlow in the comp, glow size and halo keep the firm pull, since the
glow round the sun is mostly the EzSunGlow's. Glow size and halo stay put when the sun is out of
frame (they move none of the zones).

When the reference's sky near the sun is blown white and yellow by the camera rather than
orange from the air, match sky can't close that (it says so and puts the sliders back): the
white comes from match sun glow's bloom. On the Rocky sunset test, match sun glow took the miss
in the sun and glow from 48% to 6% and the sun core from 2.7% to 8.2% of the width (8.5% in the
reference).

**match sun glow** drives the EzSunGlow (put it last on the comp), or the one named in **sun
glow node**. It moves sun core, core size, bloom and bloom size to match the blown-out core of
the sun (its radius), the glow rings and the sky beside the sun.

### Match clouds

**match clouds** drives the EzCloudGen (0.51 or later) above the comp, or the one named in
**clouds node**, on the layer picked in its **easy layer** menu. It moves cover, softness,
underside and lit together to match the clouds in the sky:

| slider | mainly matches |
|---|---|
| cover | cloud cover: how much of the sky the clouds hide |
| softness | thin share: how much of the cloud is thin or a soft edge |
| underside | how dark the shaded clouds are against the clear sky round them |
| lit | how bright the sunlit clouds are against it |

Size and wisps stay yours (the statistics barely see size; **cloud streaks** is reported, not
matched). Cloud colour follows the sun, so the readout points warm or cool clouds at
EzAtmosScatter's warmth. While it tries, EzCloudGen renders at draft quality and Quarter
resolution, and both are put back after. If the first try takes over 10 s (Blink on the CPU),
it asks before going on.

The clouds are found from the picture alone, the same way in both images. Cloud is grey or
white and clear sky is coloured, so the clear sky's colour (blue minus red, in linear light) is
taken as the most coloured pixels in each block of the sky, fitted with a smooth surface (low
order across the sky, plus free profiles along the height above the horizon and the distance
from the sun) and refitted on the blocks that reach it. Grey cloud over the sky scales that
colour by one minus its opacity, so each pixel's loss of colour against the surface is its
opacity. Sky whose blue has clipped, and white glare round the sun, aren't judged: **cloud cover** is the mean opacity of the sky (the horizon haze
counts too), **thin share** the share of the cloud between 0.15 and 0.6 opacity, and dark and
lit cloud the 20th and 80th percentiles of the dense cloud's brightness over the clear sky's
there. It needs a coloured sky (blue by day, or orange): a white or grey overcast sky has no
colour to tell cloud by, and then the cloud numbers read "not compared".

Cover moves every other cloud number (more cloud shades itself darker), so match clouds first
solves cover alone for a few renders, then all four together. Underside and lit look much alike
from a camera facing the sun, so the solve pulls firmly toward where you started at first,
lightly at the end: it shares the change between them rather than running one to its end. The
look matches even when the slider values differ from the ones the reference was made with.

### EzSunGlow

`groups/EzSunGlow_group.nk` / `gizmos/EzSunGlow.gizmo`: Nuke nodes only. Put it last on the
linear comp. Light above **threshold** (with a soft knee, **softness**) is blurred twice, a
tight **sun core** and a wide **bloom** (sizes in % of the width), and added back in its own
colour (**tint**). **shoulder** rolls the brightest values into **white point** while keeping
their colour, and still clips the very brightest to white. Everything at 0 passes the image
through exactly. The **Glow only** view shows just what it adds.

### EzDepthMatch

`groups/EzDepthMatch_group.nk` / `gizmos/EzDepthMatch.gizmo` (0.5.0): remaps a plate's
machine-learning depth (relative, 0 to 1) into the matchmove's CG depth, so depth tools get real
distances everywhere in the frame. It does automatically what a hand-made "multi sample"
remap does: instead of sampling three areas, it reads every pixel where the CG and the ML can
both be trusted.

1. Plug the plate stream carrying the ML depth into **ml** and the matchmove's depth into **cg**
   (all CG elements merged in deep and flattened, or a single render; 0 where there's no
   geometry; same format as the plate). Optional: a **matte** whose alpha holds CG out of the fit.
2. Pick **ML channel** and **CG channel** from their channel menus (like Shuffle's). **ML near is** and **CG depth is** (1/Z or Z) are read from the numbers on Auto.
3. Press **fit to CG (this frame)**, or set **frames** / **to** (0 and 0: the script's range;
   **read every N frames** is on the Advanced tab) and press **analyze range (whole shot)**. depth.Z comes out remapped, in the CG's
   units, over the whole frame. **view: Error vs CG** shows green where they agree, red where the
   result is farther, blue nearer. No CG: press **stabilise** instead (tick *use the CG when plugged in* to fit the CG too). The **Refine** tab
   holds the optional parts (lock background, floor bands, edge detail, **farthest distance**);
   its **show / hide bands** button flips the viewer to the **Floor bands** view, which shows what
   each band does (set the view back to Result before rendering).

The fit: the CG is cut into its surfaces, and pixels near silhouettes and edges (**edge
margin**), sky (**sky starts at ML**, Advanced tab) and the matte are left out. Pixels are grouped by CG depth
(even steps of log depth), each group gives a point (its median ML and median depth), the points
are made to rise, and pixels far off the curve are dropped and the curve fitted again. The
**readout** gives the typical error in metres, the bias near, middle and far, and names any
surface the ML has on a different curve from the rest (a person the model puts 5 % nearer than
the ground they stand on), so you can fix its matchmove or hold it out with the matte.

Over a range, the curve is one for the shot and the model's drift (it renormalises its 0-1 per
frame or per chunk) is followed as a gain and offset on the ML (**ml gain**, **ml offset**).
**keys: auto** keys them only where the drift changes, like a camera tracker's key frames, until
every frame read is within **key within %** of its own fit (none if the ML holds steady); **every
frame read** keys each one; **none** fits one curve.

The curve's points are knobs (**Points** tab, up to 12), and each has a handle (**pt_N**) on the
pixel it was read from, shown in the viewer while the panel is open. Drag handles to areas you
trust and press **fit from points** to put the curve straight through them at this frame (like
the manual multi-sample). One expression applies the knobs, so the node renders on the farm
without Python; you can also type or key them, or edit the **curve** text and press **apply
curve**. Past the farthest CG the last slope carries on; **far distance** caps it (and the
sky). Nearer than the nearest CG the curve carries on in log depth, so it never reaches 0.

**match to hold frame** (on by default) evens out the ML's level changes from frame to frame: a
ColorTransfer matches each frame's ML to its levels on **hold frame**, before the curve, and the
curve then uses the hold frame's ml gain and offset. Fit to CG, fit from points and analyze range
set the hold frame to the frame they read (type to change). It works on the ML, not on the
remapped depth: the model's drift is a gain and offset on the ML, which a mean/std match undoes,
while on depth the sky dominated the stats and turned it into an offset (no better in tests). The
sky is filled from the ML round it for the match (**sky fill**: a normalised blur by default, or
Inpaint2, which needs NukeX), so it moves with the drift. **match
over** picks the region it measures: CG area (set by the fit; the format until then), the
format, or the bbox for plates with overscan. Analyze range turns it off when it sets keys, since
the keys follow the drift frame by frame. Like any FrameHold, it needs ML from footage (a Read).
For shimmer on moving objects, use a vector-based frame blend (e.g. VectorFrameBlend) after the
node.

### Views

| view | shows |
|---|---|
| Comp | your comp, untouched |
| Reference | the reference fitted to the comp's format |
| Split | comp left of **split**, reference right, with a white line |
| Side by Side | comp left half, reference right half |
| Difference | red where the comp is brighter than the reference, blue where darker, full strength at 2 stops |
| Regions | the zones being compared, tinted, with the horizon line and rings round the sun at 0.09, 0.25 and 0.44 of the width |

### Looks

The **Looks** section saves a matched shot so the next one can start from it.

- **match all** runs, skipping the tools that aren't there:
  1. sky and haze together: EzAtmosScatter's exposure and warmth with EzDepthHaze's haze and
     warmth, on the sky away from the sun and the far and mid land (12 renders). With too little
     clear sky to compare, the haze goes alone;
  2. the clouds (16 renders);
  3. the rest of the sky (all six, exposure and warmth held firm; 10 renders), with the clouds off;
  4. the rest of the haze (exposure and glow; 8 renders);
  5. the sun glow (10 renders, clouds off; skipped when the sky round the sun is hidden);
  6. sky and haze together again (6 renders) where sky or haze still miss by over 5%.
  A step whose zones are already within 5% (every one within 10%) is left as it is. The message
  shows every step. **undo match** puts every slider back.
- **save look**: measure (and match) first, type a **look name**, pick **save to** and press it.
  A look keeps the reference's numbers from the last measure, every driven tool's Easy sliders,
  what each match did (miss before and after, the sliders it moved most) and what it couldn't
  fix, plus your **notes**. No pixels are kept, so a look from a sensitive plate is only numbers.
- **save to**: Node (inside this node, so it travels with the script), User (**user looks
  folder**, default `~/.nuke/ezlooks`, or `$EZLOOKS_USER`) or Studio (**studio looks folder**,
  default `[getenv JOB]/ezlooks`, or `$EZLOOKS_STUDIO`). Saving over a look keeps a dated copy
  in the folder's `.backup`.
- **looks** lists Built-in (`looks/*.json` in this repo, measured from our own renders only),
  Node, User and Studio looks; **refresh** lists them again.
- **load look** makes the picked look the target (**target** becomes Saved look) and shows its
  card. Then **measure** compares the comp with the look's numbers, and **match to look** runs
  match all against them. The sliders are found again for this shot; the look's own slider values
  are on its card as a starting point. The status line warns when the look's sun sits elsewhere
  in frame (height or side), or when its sky was too grey to read clouds (match clouds is then skipped).
- Set **target** back to Reference input to match the plugged-in reference again. The
  Reference, Split and Difference views still show the ref input.

### What it measures

Both images are read as small display-referred (sRGB) copies, 240 pixels wide. Zones are placed
relative to the horizon and the sun, not by pixel position, so a reference with different
framing can still be compared:

- **sky low / sky mid**: clear sky 2-10% and 10-22% of the frame height above the horizon.
  Cloud is left out (opacity 0.25 or more, and 2 pixels round it), and the sky it hides is filled
  in from a smooth surface fitted on the zone's clear sky (with the glow round the sun), so a
  zone half under cloud still reads its whole clear sky. A zone under 25% clear (or 30 pixels)
  is "not compared: cloud" (the low sky away from the sun, which every L/sky is taken against,
  down to 5%); its **clear share** is in the readout. A sky too grey to tell cloud from falls
  back to the brighter half of the pixels. The glow rings skip cloud the same way, and a ring
  under half clear isn't compared;
- **horizon**: the 2% band just above it;
- **far / mid / near**: land below the horizon, set by **far band**, **mid band** and **near from**;
- each zone split into **toward sun** (the third of the width centred on the sun) and **away**.

Per zone: brightness relative to the clear sky away from the sun (L/sky), contrast, warmth (R/B)
and green/magenta (G/M) in linear light, and fine detail. For the sun: the size of its clipped
core and how fast the glow falls off. Everything is a ratio, so exposure and grade gain change
it little. A difference counts when it is over 10% (15% for contrast, 20% for detail).

### Limits (v0.1)

- The horizon is a straight line between two handles.
- Detection is a first guess: it fails when far land is as bright as the sky (heavy haze) or a
  bright cloud face clips. Check the Regions views.
- Clouds are measured only above the horizon (not fog below it).

## Files

- `python/ezmatch_lib.py`: the measurements, pure Python (no numpy), stored on the node.
- `python/ezmatch_nuke.py`: the buttons, stored on the node.
- `python/build_group.py`: writes the Group and gizmo (plain Python, no Nuke needed).
- `python/build_sunglow.py`: writes the EzSunGlow Group and gizmo (no Nuke needed).
- `python/build_depthmatch.py`, `python/ezdepthmatch_lib.py`, `python/ezdepthmatch_nuke.py`:
  EzDepthMatch's Group and gizmo, its fit (pure Python) and its buttons.
- `tests/test_depthmatch.py`: EzDepthMatch's fit on synthetic scenes (`tests/depthmatch_synth.py`:
  four model-like ML curves, a misaligned matchmove, an object the ML has wrong, a drifting
  normalisation) and its render expression against the library. `tests/test_depthmatch_range.py`:
  frame ranges (drift steps, auto keys, a steady ML), the point handles and fit from points. `tests/nuke_depthmatch.py`: end to end in NukeX on an Expression-built scene.
- `python/ezmatch_offline.py`, `python/ezmatch_overlay.py`: the same measurements on image
  files, and a Regions overlay, for testing outside Nuke.
- `tests/validate_stage0.py`: checks each measurement holds still under exposure, resolution
  and framing changes, and flags synthetic haze, warmth, colour and softness edits.
- `tests/test_nuke_glue.py`: runs the node's stored code against a stand-in for Nuke.
- `tests/test_match_roundtrip.py`: hazes a synthetic landscape with four known slider sets and
  checks the solver finds its way back from the defaults, and that a reference the sliders
  can't reach leaves them sensible.
- `tests/test_match_glue.py`: match haze, match clouds and undo match through the node's code,
  with stand-ins for Nuke, EzDepthHaze and EzCloudGen.
- `tests/kernel_match_clouds.py`: match clouds round trips on real EzCloudGen renders (its kernel
  compiled on the CPU), no Nuke. `tests/nuke_match_clouds.py`: the same in NukeX.
- `tests/test_match_clouds.py`: the cloud statistics (a clear sky reads clear, cover follows the
  slider, exposure leaves them still) and match clouds round trips on synthetic clouds.
- `tests/test_match_sun_sky.py`: round trips for match sky (a synthetic sky that answers
  EzAtmosScatter's sliders) and match sun glow (a Python copy of EzSunGlow's graph), and match
  sky against a reference with glow and haze no sky slider makes.
- `tests/test_clear_sky.py`: cloud painted into a synthetic sky (0, 15 and 40%, darker and
  brighter than it) moves no sky key by 3%.
- `tests/test_match_base.py`: sky and haze coupled both ways (the haze veils the sky, the sky lights
  the haze): solved together they find the sliders the picture pins, and a second run moves none.
- `tests/test_phantom_cloud.py`: a cloudless sky at haze 1 to 3 and warmth -0.3 to +0.3 reads
  (almost) no cloud and every sky zone clear.
- `tests/test_regions.py`: the comp's horizon from depth with cloud depth in the sky.
- `tests/nuke_acceptance.py`: the acceptance runs in NukeX (cases A, B, C), with a
  `--diagnose` mode (truth sliders' miss at full quality and in draft, time split per try).

Test images must be synthetic or your own renders; do not commit references or plates.

## Rebuilding

    python3 python/build_group.py
    python3 python/build_sunglow.py
    python3 python/build_depthmatch.py

Bump `VERSION` in `python/build_group.py` and the Status line above for each release.
