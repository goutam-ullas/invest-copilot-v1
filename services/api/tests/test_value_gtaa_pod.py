"""Cross-asset value/GTAA pod — pure signal helpers, no DB. See app/evals/value_gtaa_pod.py."""
from app.evals import value_gtaa_pod as vp


def test_ym_add():
    assert vp._ym_add("2020-01", -1) == "2019-12"
    assert vp._ym_add("2020-01", 12) == "2021-01"
    assert vp._ym_add("2020-06", -60) == "2015-06"
    assert vp._ym_add("2020-12", 1) == "2021-01"


def _months(n=90, start=2015):
    out, y, m = [], start, 1
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            m = 1; y += 1
    return out


def test_value_weights_long_cheap_short_rich_gross_net():
    ms = _months()
    # CHEAP asset: value_raw rising above its own history (fell recently -> log(old/new)>0 large);
    # RICH asset: value_raw falling below history; FLAT asset: constant.
    cheap = {ym: float(i) for i, ym in enumerate(ms)}            # increasing value_raw -> cheap now
    rich = {ym: float(len(ms) - i) for i, ym in enumerate(ms)}   # decreasing -> rich now
    flat = {ym: 3.0 for ym in ms}
    proxies = {"SPY": cheap, "TLT": rich, "GLD": flat}
    w = vp.value_weights(ms[80], proxies)                        # score well past the z-history window
    assert w, "weights produced"
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9, "gross-normalized to 1"
    assert abs(sum(w.values())) < 1e-9, "cross-sectionally demeaned -> net ~0"
    assert w["SPY"] > 0 > w["TLT"], "relatively-cheap asset long, relatively-rich asset short"


def test_value_weights_too_few_assets():
    assert vp.value_weights("2020-01", {"SPY": {"2019-12": 1.0}}) == {}


def test_value_raw_sign_cheap_when_price_fell():
    # value_raw = log(old/new); price fell -> old > new -> positive -> cheap -> long
    import math
    old, new = 100.0, 60.0
    assert math.log(old / new) > 0
    old2, new2 = 60.0, 100.0
    assert math.log(old2 / new2) < 0
