"""VRP short-vol pod signal + the CRISIS GUARD (the whole point). Pure, no DB. See app/evals/vrp_pod.py."""
from app.evals import vrp_pod as vp


def test_short_vol_when_vrp_positive_and_calm():
    # VIX 15 (calm), realized 10% -> VRP +0.05 > 0, guard clear -> full short vol (-1)
    assert vp.vrp_weight(15.0, 0.10, 15.0) == -1.0


def test_flat_when_vix_elevated():
    # VIX 35 > 30 -> elevated -> do NOT short into it, even if VRP is positive
    assert vp.vrp_weight(35.0, 0.10, 20.0) == 0.0


def test_flat_when_vix_spiking():
    # VIX 25 (<30) but up from 15 = 1.67x m/m (> 1.5 spike_mult) -> flat (a spike is starting)
    assert vp.vrp_weight(25.0, 0.10, 15.0) == 0.0


def test_flat_when_no_vrp():
    # realized vol (25%) above implied (VIX 15) -> VRP negative -> no short-vol edge -> flat
    assert vp.vrp_weight(15.0, 0.25, 15.0) == 0.0


def test_flat_on_missing_data():
    assert vp.vrp_weight(None, 0.10, 15.0) == 0.0
    assert vp.vrp_weight(15.0, None, 15.0) == 0.0


def test_monthly_last():
    series = [("2025-01-05", 14.0), ("2025-01-28", 16.0), ("2025-02-03", 20.0)]
    m = vp._monthly_last(series)
    assert m["2025-01"] == 16.0 and m["2025-02"] == 20.0   # last-in-month wins
