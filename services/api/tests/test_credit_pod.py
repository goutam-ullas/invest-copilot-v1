"""Credit-carry pod (breadth Tier-1 #2, salvaged) — pure helpers, no DB. See app/evals/credit_pod.py."""
from app.evals import credit_pod as cdp


def _deep_baa(level_now: float) -> dict:
    # 120 months of flat spread then the current month at `level_now` -> deterministic z
    baa = {f"20{y:02d}-{m:02d}": 2.0 for y in range(0, 10) for m in range(1, 13)}
    baa["2010-01"] = level_now
    return baa


def test_credit_z_is_pit_and_needs_full_window():
    baa = {f"20{y:02d}-{m:02d}": 2.0 + 0.01 * (12 * y + m) for y in range(0, 11) for m in range(1, 13)}
    # too little history at the very start -> None
    assert cdp._credit_z(baa, "2000-06") is None
    z = cdp._credit_z(baa, "2010-12")
    assert z is not None
    # a FUTURE extreme must not leak into an earlier month's z (PIT)
    baa2 = dict(baa); baa2["2010-12"] = 99.0
    assert cdp._credit_z(baa2, "2009-12") == cdp._credit_z(baa, "2009-12")


def test_wide_spread_goes_long_credit_duration_hedged():
    baa = _deep_baa(5.0)                      # current spread far above the trailing mean -> z>0 -> long credit
    w = cdp.credit_weights("2010-01", baa)
    assert w.get(cdp.LONG_ETF, 0) > 0         # long LQD
    assert w.get(cdp.HEDGE_ETF, 0) < 0        # short IEF (duration hedge)
    assert abs(w[cdp.HEDGE_ETF] + cdp.HEDGE * w[cdp.LONG_ETF]) < 1e-9


def test_tight_spread_goes_short_credit():
    baa = _deep_baa(0.5)                       # spread far below the trailing mean -> z<0 -> short credit
    w = cdp.credit_weights("2010-01", baa)
    assert w.get(cdp.LONG_ETF, 0) < 0
    assert w.get(cdp.HEDGE_ETF, 0) > 0


def test_no_weights_without_full_window():
    assert cdp.credit_weights("2000-01", {"2000-01": 2.0}) == {}
