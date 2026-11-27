"""Hazy or warm clear sky must not read as cloud.

    python3 tests/test_phantom_cloud.py

The cloudless sky stand-in of test_match_sun_sky.py at haze 1, 1.4, 2 and 3 and warmth -0.3, 0
and +0.3. Pass: cloud cover reads 0.03 or less, every sky zone is at least 90% clear, and every
SKY_RESIDUALS key is compared. At haze 3 (the low sky nearly white) 0.04 and 85%.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import ezmatch_lib as L  # noqa: E402
import test_match_sun_sky as S  # noqa: E402


def main():
    ok = True
    for haze in (1.0, 1.4, 2.0, 3.0):
        for warmth in (-0.3, 0.0, 0.3):
            s = dict(S.SKY_START, easy_haze=haze, easy_warmth=warmth)
            d = S.describe(S.render_sky(s))
            cover = d.get("cloud cover")
            shares = [v for k, v in d.items() if k.endswith("clear share")]
            low = min(shares) if shares else 1.0
            missing = [k for k in L.SKY_RESIDUALS if d.get(k) is None or d.get(k) != d.get(k)]
            max_cover, min_clear = (0.04, 0.85) if haze >= 3 else (0.03, 0.9)
            good = cover is not None and cover == cover and cover <= max_cover and low >= min_clear and not missing
            ok &= good
            print("haze %.1f warmth %+.1f  cover %.3f  least clear zone %3.0f%%  keys missing %d  %s"
                  % (haze, warmth, cover if cover is not None else float("nan"), 100 * low, len(missing),
                     "ok" if good else "FAIL"))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
