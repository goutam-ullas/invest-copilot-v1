"""CFTC COT positioning pod — pure signal helpers, no DB. See app/evals/cot_pod.py."""
from app.evals import cot_pod as cp


def test_market_to_etf():
    assert cp._market_to_etf("GOLD - COMMODITY EXCHANGE INC.") == "GLD"
    assert cp._market_to_etf("E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE") == "SPY"
    assert cp._market_to_etf("U.S. DOLLAR INDEX - ICE FUTURES U.S.") == "UUP"
    assert cp._market_to_etf("10-YEAR U.S. TREASURY NOTES - CHICAGO BOARD OF TRADE") == "IEF"
    assert cp._market_to_etf("WHEAT-SRW - CHICAGO BOARD OF TRADE") is None


def _months(n=90, start=2015):
    out, y, m = [], start, 1
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            m = 1; y += 1
    return out


def test_cot_weights_fade_gross_net():
    ms = _months()
    # SPY spec RISING to an extreme (crowded long -> fade -> SHORT); GLD spec FALLING (-> LONG); SLV flat
    spy = {ym: float(i) for i, ym in enumerate(ms)}            # rising net_spec
    gld = {ym: float(len(ms) - i) for i, ym in enumerate(ms)}  # falling
    slv = {ym: 5.0 for ym in ms}
    panel = {"SPY": spy, "GLD": gld, "SLV": slv}
    w = cp.cot_weights(ms[80], panel)
    assert w, "weights produced"
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9, "gross-normalized to 1"
    assert abs(sum(w.values())) < 1e-9, "cross-sectionally demeaned -> net ~0"
    assert w["SPY"] < 0 < w["GLD"], "fade the crowded-long market (SPY short), long the abandoned (GLD)"


def test_cot_weights_too_few_markets():
    assert cp.cot_weights("2022-01", {"SPY": {"2021-12": 1.0}}) == {}
