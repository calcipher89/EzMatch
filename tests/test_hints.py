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
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
