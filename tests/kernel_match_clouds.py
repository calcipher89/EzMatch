"""match clouds round trips on real EzCloudGen renders, without Nuke: the kernel compiled on the
CPU with EzCloudGen's own Blink stand-in (reference/blink_check, needs g++ and numpy), the Easy
sliders turned into kernel params the way EzCloudGen's easy_mode.py does (Cumulus cover table),
composited over a flat blue sky as in tests/nuke_match_clouds.py. Renders are cached by params.

    EZCLOUDGEN_ROOT=/path/to/EzCloudGen python3 tests/kernel_match_clouds.py [case]

About 6 s a render at 480 wide, 20-30 renders a case.
"""
import json, math, os, subprocess, sys, hashlib
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
CG = os.environ.get("EZCLOUDGEN_ROOT", os.path.join(os.path.dirname(os.path.dirname(HERE)), "EzCloudGen"))
CACHE = os.path.join(HERE, "out", "kernel_cache")
sys.path.insert(0, os.path.join(HERE, "..", "python")); sys.path.insert(0, os.path.join(CG, "python"))
import ezmatch_lib as L
import cloud_types as CT
TAB = CT.cover_table("Cumulus")
BASE = {"coverage": 0.42, "edge": 0.06, "sigma": 0.06, "sky_occlusion": 1.0, "shadow_depth": 0.0, "ambient": 1.0}
SKY = np.array([0.12, 0.22, 0.5])
CAM = ["cam_row1=0,0.978148,-0.207912", "cam_row2=0,0.207912,0.978148", "sun_direction=0.627,0.574,-0.527",
       "haperture=24.576"]

def params(s):
    b = BASE
    cov0 = CT.to_cover(TAB, b["coverage"])
    cover = min(1, max(0, cov0 + s.get("easy_cover", 0)))
    so, u, lit = s.get("easy_softness", 0), s.get("easy_underside", 0), s.get("easy_lit", 0)
    p = {"coverage": CT.to_coverage(TAB, cover),
         "edge": min(.5, max(.01, b["edge"] * 4 ** so)), "sigma": min(.1, max(.0005, b["sigma"] * 2 ** -so)),
         "sky_occlusion": min(2, max(0, 1 + .8 * u)), "shadow_depth": min(1, max(0, .5 * u)),
         "ambient": min(3, max(0, 2 ** (-.5 * u)))}
    sc = 2 ** lit
    p["sun_color"] = "%g,%g,%g" % (1 * sc, .95 * sc, .85 * sc)
    return p

def render(s, w=480, extra=()):
    p = params(s)
    args = ["%s=%s" % (k, ("%.6g" % v) if not isinstance(v, str) else v) for k, v in sorted(p.items())]
    args += CAM + ["frame_size=%d,%d" % (w, w * 9 // 16)] + list(extra)
    key = hashlib.md5((" ".join(args)).encode()).hexdigest()[:12]
    os.makedirs(CACHE, exist_ok=True)
    out = os.path.join(CACHE, "r_%s.png" % key)
    if not os.path.exists(out[:-4] + ".npy"):
        subprocess.run([sys.executable, os.path.join(CG, "reference/blink_check/run_kernel.py"), out, str(w)] + args,
                       check=True, capture_output=True)
    a = np.load(out[:-4] + ".npy").astype(np.float64)
    rgb = (a[..., :3] + (1 - a[..., 3:4]) * SKY) / 0.8
    return rgb, a[..., 3]

def proxy(rgb):
    h, w, _ = rgb.shape
    f = w // 240
    p = rgb[: h - h % f].reshape(h // f, f, 240, f, 3).mean(axis=(1, 3))
    enc = np.where(p <= 0.0031308, 12.92 * p, 1.055 * np.clip(p, 0, None) ** (1 / 2.4) - 0.055).clip(0, 1)
    hh = p.shape[0]
    return L.Image(240, hh, [tuple(v) for v in enc.reshape(-1, 3).tolist()])

def describe(s):
    rgb, a = render(s)
    img = proxy(rgb)
    sky = L.skyline_from_line(img, img.h, img.h)
    sun = L.sun_at(1.1, 0.2, in_frame=False)
    return L.analyse(img, sky=sky, sun=sun)["desc"], a


CASES = [{"easy_cover": .15, "easy_softness": .4, "easy_underside": .5, "easy_lit": -.4},
         {"easy_cover": -.15, "easy_softness": -.3, "easy_underside": -.3, "easy_lit": .5}]


def main():
    which = [int(a) for a in sys.argv[1:]] or range(len(CASES))
    ok = True
    for i in which:
        truth = CASES[i]
        ref = describe(truth)[0]
        st = dict((k, 0.0) for k in truth)

        def sm(v):
            if v:
                st.update(v)
            return describe(st)[0]
        rows, _, s = L.solve_staged(ref, L.CLOUD_SLIDERS, L.CLOUD_RESIDUALS, lambda k: st[k], sm,
                                    first=L.CLOUD_FIRST, prior=L.CLOUD_PRIOR[0], prior_end=L.CLOUD_PRIOR[1])
        good = s["rms after"] < 0.06
        ok &= good
        print("case %d: " % i + "  ".join("%s %.2f->%.2f" % (n[5:], truth[n], b) for n, a, b in rows) +
              "   rms %.3f -> %.3f  %d renders  %s" % (s["rms before"], s["rms after"], s["renders"], "PASS" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
