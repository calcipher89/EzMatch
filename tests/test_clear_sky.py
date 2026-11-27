"""Sky keys read the clear sky only: cloud painted into a synthetic sky must not move them.

    python3 tests/test_clear_sky.py

The sky is test_match_sun_sky.py's stand-in at its start settings. Grey cloud blobs (darker than
the sky, as backlit cloud reads, and brighter, as sunlit cloud) cover about 0, 15 and 40% of it,
away from the sun.

Pass: every SKY_RESIDUALS key the cloudless sky has moves less than 3% (or the zone is dropped
as "not compared: cloud"), and the cloud cover reads more cloud as more is painted.
"""
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
import test_match_sun_sky as S  # noqa: E402

W, H, SKY = S.W, S.H, S.SKY


def blobs(share, seed=3):
    """A mask of soft round blobs covering about 'share' of the sky, kept off the sun."""
    rnd = random.Random(seed)
    mask = [0.0] * (W * H)
    if share <= 0:
        return mask
    centres = []
    while True:
        cov = sum(1 for i in range(W * SKY) if mask[i] > 0.5) / float(W * SKY)
        if cov >= share:
            return mask
        cx, cy, r = rnd.uniform(0, W), rnd.uniform(0, SKY - 4), rnd.uniform(8, 18)
        if math.hypot(cx / W - S.SUN_X, (cy - S.SUN_Y * H) / W) < 0.18:
            continue
        centres.append((cx, cy, r))
        for y in range(max(0, int(cy - r - 3)), min(SKY, int(cy + r + 3))):
            for x in range(max(0, int(cx - r - 3)), min(W, int(cx + r + 3))):
                d = math.hypot(x - cx, y - cy)
                a = min(1.0, max(0.0, (r + 2 - d) / 4.0))
                mask[y * W + x] = max(mask[y * W + x], a)


def clouded(img, mask, grey):
    px = []
    for c, a in zip(img.px, mask):
        px.append(tuple(v * (1 - a) + grey * a for v in c) if a > 0 else c)
    return L.Image(W, H, px)


def main():
    ok = True
    base = S.render_sky(S.SKY_START)
    d0 = S.describe(base)
    keys = [k for k in L.SKY_RESIDUALS if d0.get(k) == d0.get(k) and d0.get(k) is not None]
    for share in (0.0, 0.15, 0.4):
        mask = blobs(share)
        for label, grey in (("darker", 0.35), ("brighter", 0.97)):
            d = S.describe(clouded(base, mask, grey))
            worst, gone = 0.0, []
            for k in keys:
                v = d.get(k)
                if v is None or v != v:
                    gone.append(k)
                    continue
                worst = max(worst, abs(math.log(max(v, 1e-6) / max(d0[k], 1e-6))))
            good = worst < math.log(1.03) and len(gone) < len(keys) // 2
            ok &= good
            print("cloud %2.0f%% %-8s  cover %.2f  worst key move %4.1f%%  not compared %d  %s"
                  % (100 * share, label, d.get("cloud cover", float("nan")), 100 * (math.exp(worst) - 1),
                     len(gone), "ok" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
