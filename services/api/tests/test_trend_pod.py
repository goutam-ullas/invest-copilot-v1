"""Cross-asset trend/TSMOM pod signal + weights — pure, no DB. See app/evals/trend_pod.py."""
from app.evals import trend_pod as tp


def _months(start_year=2024, n=24):
    out = []
    y, m = start_year, 1
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            m = 1; y += 1
    return out


def _series(pattern):
    """Build {ym: return} over 24 months from a 2-cycle pattern (adds variance so trailing-vol > 0)."""
    ms = _months()
    return {ym: pattern[i % len(pattern)] for i, ym in enumerate(ms)}


def test_trend_signal_direction():
    up = _series([0.03, 0.01])       # mean +0.02
    down = _series([-0.03, -0.01])   # mean -0.02
    assert tp._trend_signal(up, "2026-01") > 0, "uptrend => positive blended momentum"
    assert tp._trend_signal(down, "2026-01") < 0, "downtrend => negative"


def test_trend_signal_insufficient():
    assert tp._trend_signal({"2025-12": 0.01}, "2026-01") is None


def test_trailing_vol():
    flat = _series([0.02, 0.02])     # zero variance -> no usable vol
    assert tp._trailing_vol(flat, "2026-01") is None
    noisy = _series([0.06, -0.02])
    assert tp._trailing_vol(noisy, "2026-01") > 0


def test_trend_weights_long_short_and_gross_normalized():
    mret = {
        "UP":   _series([0.03, 0.01]),      # +trend
        "DOWN": _series([-0.03, -0.01]),    # -trend
        "UP2":  _series([0.02, 0.04]),      # +trend
    }
    w = tp.trend_weights("2026-01", mret)
    assert w, "weights produced"
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9, "gross exposure normalized to 1"
    assert w["UP"] > 0 and w["UP2"] > 0, "positive-trend assets long"
    assert w["DOWN"] < 0, "negative-trend asset short"


def test_trend_weights_inverse_vol_scaling():
    # two long assets, same +trend sign, different vol -> lower-vol gets the LARGER |weight|
    mret = {
        "LOWVOL": _series([0.025, 0.015]),   # mean +0.02, small swings
        "HIGHVOL": _series([0.06, -0.02]),   # mean +0.02, big swings
    }
    w = tp.trend_weights("2026-01", mret)
    assert w["LOWVOL"] > 0 and w["HIGHVOL"] > 0, "both long (positive trend)"
    assert w["LOWVOL"] > w["HIGHVOL"], "inverse-vol: lower-vol asset carries more weight"


def test_trend_weights_too_few_assets():
    assert tp.trend_weights("2026-01", {"A": _series([0.03, 0.01])}) == {}


def test_spy_excluded_from_tradeable_universe():
    assert "SPY" not in tp.TREND_ETFS, "SPY is benchmark-only, never traded by the pod"
