"""G10 FX carry pod (breadth, new asset class) — pure helpers, no DB. See app/evals/fx_carry_pod.py."""
from app.evals import fx_carry_pod as fxp


def _panel():
    # 6 currencies with a clean rate ordering vs USD; USD in the middle
    rate = {
        "USD": {"2020-01": 1.0},
        "EUR": {"2020-01": 0.0}, "GBP": {"2020-01": 0.5}, "CHF": {"2020-01": -0.5},  # low-yield
        "AUD": {"2020-01": 3.0}, "NZD": {"2020-01": 2.5}, "CAD": {"2020-01": 2.0},   # high-yield
    }
    spot = {cc: {"2020-01": 1.0} for cc in fxp.CCY_SPOT}
    return rate, spot


def test_long_high_yield_short_low_yield():
    rate, spot = _panel()
    w = fxp.carry_weights("2020-01", rate, spot)
    assert w, "weights produced"
    # top-3 carry (AUD/NZD/CAD) long, bottom-3 (CHF/EUR/GBP) short
    assert w.get("AUD", 0) > 0 and w.get("NZD", 0) > 0 and w.get("CAD", 0) > 0
    assert w.get("CHF", 0) < 0 and w.get("EUR", 0) < 0 and w.get("GBP", 0) < 0
    assert abs(sum(w.values())) < 1e-9                 # dollar-neutral LS
    assert abs(sum(abs(x) for x in w.values()) - 2.0) < 1e-9   # gross 2 (1 long + 1 short leg)


def test_pit_uses_only_month_t_and_needs_spot():
    rate, spot = _panel()
    # drop AUD's spot at t -> it can't be traded -> excluded from the signal set
    spot2 = {cc: dict(v) for cc, v in spot.items()}
    del spot2["AUD"]["2020-01"]
    w = fxp.carry_weights("2020-01", rate, spot2)
    assert "AUD" not in w


def test_empty_without_enough_currencies():
    rate = {"USD": {"2020-01": 1.0}, "EUR": {"2020-01": 0.0}, "AUD": {"2020-01": 3.0}}
    spot = {"EUR": {"2020-01": 1.0}, "AUD": {"2020-01": 1.0}}
    assert fxp.carry_weights("2020-01", rate, spot) == {}   # <2*TOP_K currencies
