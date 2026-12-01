"""Every readout hint names a slider a new artist can find: an Easy slider of the tool it names
(and that tool's match button), or says plainly there's no Easy slider / it's framing.

    python3 tests/test_hints.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402

# The Easy sliders' labels as each tool's panel shows them.
EASY = {
    "EzAtmosScatter": {"exposure", "sky", "haze", "warmth", "glow size", "halo"},
    "EzDepthHaze": {"haze", "exposure", "warmth", "glow"},
    "EzCloudGen": {"cover", "size", "softness", "wisps", "underside", "lit"},
    "EzSunGlow": {"sun core", "core size", "bloom", "bloom size"},
}
BUTTON = {"EzAtmosScatter": "match sky", "EzDepthHaze": "match haze", "EzCloudGen": "match clouds",
          "EzSunGlow": "match sun glow"}
FIX = re.compile(r"^(raise|lower) (.+?) \((\w+) Easy\)(: (.+))?$")


def check_fix(fix):
    if fix.startswith("no Easy slider: ") or fix.startswith("framing, not a tool"):
        return None
    head = fix.split(";")[0]
    m = FIX.match(head)
    if not m:
        return "not '<raise/lower> <slider> (<Tool> Easy): <button>'"
    sliders, tool, button = m.group(2), m.group(3), m.group(5)
    if tool not in EASY:
        return "unknown tool %s" % tool
    for name in sliders.split(" or "):
        if name not in EASY[tool]:
            return "%s has no Easy slider '%s'" % (tool, name)
    if button and button.split(":")[0] != BUTTON[tool] and not button.startswith("the sun colours"):
        return "button '%s' isn't %s's" % (button, tool)
    return None


def check_named(what, got, want, exact=False):
    good = (got == want) if exact else (want in got)
    print("%-36s %-70s %s" % (what, got[:70], "ok" if good else "FAIL (want %r)" % want))
    return good


def main():
    ok = True
    fixes = []
    for sub, hi, lo, fhi, flo in L.ADVICE:
        fixes += [(sub, fhi), (sub, flo)]
    for sub, (fhi, flo) in L.ADVICE_SKY.items():
        fixes += [("sky " + sub, fhi), ("sky " + sub, flo)]
    for sub, fix in fixes:
        bad = check_fix(fix)
        if bad:
            ok = False
            print("%-20s %-60s FAIL: %s" % (sub, fix, bad))
    # Routing: sky and horizon keys to EzAtmosScatter, land keys to EzDepthHaze.
    for key, tool in (("sky low away R/B", "EzAtmosScatter"), ("horizon toward sun R/B", "EzAtmosScatter"),
                      ("far away R/B", "EzDepthHaze"), ("mid toward sun R/B", "EzDepthHaze"),
                      ("sky mid away L/sky", "EzAtmosScatter"), ("near away L/sky", "EzDepthHaze")):
        for miss in (2.0, -2.0):
            _, fix = L.advice(key, miss)
            good = "(%s Easy)" % tool in fix
            ok &= good
            print("%-28s %+.0f  %-55s %s" % (key, miss, fix, "ok" if good else "FAIL"))
    # Every key a measure reports gets a hint (or is info only).
    keys = set()
    for kind in [k_ for k_ in dir(L) if k_.endswith("_RESIDUALS")]:
        keys |= set(getattr(L, kind, ()))
    missing = [k for k in sorted(keys) if L.advice(k, 2.0)[1] == "" and not k.endswith("clear share")
               and k not in L.INFO_ONLY]
    ok &= not missing
    print("keys with no hint:", missing or "none")
    # Size sliders do nothing at 0 strength: the hint names the strength.
    _, fix = L.advice("sun clip radius %W", -2.0, {"glow_core": 0.0})
    ok &= check_named("core 0: raise sun core", fix, "raise sun core (EzSunGlow Easy)")
    _, fix = L.advice("glow L(.25W)/L(.09W)", -2.0, {"glow_bloom": 0.0})
    ok &= check_named("bloom 0: raise bloom", fix, "raise bloom (EzSunGlow Easy)")
    _, fix = L.advice("sun clip radius %W", -2.0, {"glow_core": 0.4})
    ok &= check_named("core on: core size", fix, "raise core size (EzSunGlow Easy)")
    # Cloud in the reference's sky and none in the comp's: one warning first, no cloud hints.
    ref = {"cloud cover": 0.4, "cloud lit L/sky": 1.2, "far away R/B": 0.6}
    comp = {"cloud cover": 0.0, "cloud lit L/sky": 0.5, "far away R/B": 0.75}
    rows = L.compare(ref, comp)
    ok &= check_named("no cloud: warning first", rows[0].get("fix", ""), "raise 'base'")
    texts = " ".join([L.NO_CLOUD, L.SKY_CLIPPED] + [str(a) for a in L.ADVICE]
                     + [str(a) for a in getattr(L, "ADVICE_SKY", [])])
    ok &= check_named("no parked look named in hints", str(texts.count("Aerial Day")), "0", exact=True)
    ok &= check_named("no cloud: no cloud hint", " ".join(r["fix"] for r in rows if r["key"].startswith("cloud ")).strip(), "", exact=True)
    # Two land keys pulling EzDepthHaze haze opposite ways: the smaller one says it conflicts; the
    # r18 right hint (far toward sun R/B -> lower warmth) is untouched and ranks first.
    ref = {"far toward sun R/B": 0.60, "far toward sun contrast": 0.20, "near away detail": 0.30}
    comp = {"far toward sun R/B": 0.85, "far toward sun contrast": 0.30, "near away detail": 0.20}
    rows = [r for r in L.compare(ref, comp) if r["verdict"] not in ("ok", "not compared", "info")]
    ok &= check_named("first row is the warmth hint", rows[0]["fix"], "lower warmth (EzDepthHaze Easy)")
    conf = [r for r in rows if r.get("conflict")]
    ok &= check_named("a conflicting haze hint is marked", conf[0]["fix"] if conf else "", "conflicts with")
    # The comp's sky clipped where the reference's isn't: one warning first (an Easy slider
    # hint), and the glow core and cloud hints dropped.
    ref = {"sky low toward sun raw L": 0.8, "sky mid toward sun raw L": 0.7, "horizon toward sun raw L": 0.85,
           "sun clip radius %W": 1.0, "cloud cover": 0.4, "far away R/B": 0.6}
    comp = {"sky low toward sun raw L": 0.99, "sky mid toward sun raw L": 0.98, "horizon toward sun raw L": 0.9,
            "sun clip radius %W": 9.0, "cloud cover": 0.0, "far away R/B": 0.75}
    rows = L.compare(ref, comp)
    ok &= check_named("clipped: warning first", rows[0].get("fix", ""), "lower exposure (EzAtmosScatter Easy): match sky")
    ok &= check_named("clipped: it names a slider", str(check_fix(rows[0]["fix"].split(". ")[0])), "None", exact=True)
    ok &= check_named("clipped: no core / cloud hints",
                      " ".join(r["fix"] for r in rows if r["key"].startswith("cloud") or "clip radius" in r["key"]).strip(), "",
                      exact=True)
    # One side only: 'far away L/sky' too bright while 'far toward sun L/sky' is fine -> demoted;
    # both sides too bright -> the exposure hint stands.
    ref = {"far away L/sky": 0.50, "far toward sun L/sky": 0.60, "near away L/sky": 0.40, "near toward sun L/sky": 0.50}
    comp = {"far away L/sky": 0.60, "far toward sun L/sky": 0.61, "near away L/sky": 0.50, "near toward sun L/sky": 0.60}
    rows = dict((r["key"], r) for r in L.compare(ref, comp))
    if L.ONE_SIDE_EXPOSURE:
        ok &= check_named("one side only: demoted", rows["far away L/sky"]["fix"], "one side only")
    else:
        ok &= check_named("one side only: switch off, hint kept", rows["far away L/sky"]["fix"],
                          "lower exposure (EzDepthHaze Easy): match haze", exact=True)
    ok &= check_named("both sides: kept", rows["near away L/sky"]["fix"], "lower exposure (EzDepthHaze Easy): match haze", exact=True)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
