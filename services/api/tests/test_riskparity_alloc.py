"""D5 mature risk-allocation layer — PIT risk-parity + vol-target + drawdown de-risk. Pure (net-series provider
monkeypatched). See app/evals/combined_book.py."""
from app.evals import combined_book as cb


def _months(n=48, start_year=2022):
    out, y, m = [], start_year, 1
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            m = 1; y += 1
    return out


def _series(pattern):
    return {ym: pattern[i % len(pattern)] for i, ym in enumerate(_months())}


def test_median():
    assert cb._median([3, 1, 2]) == 2
    assert cb._median([4, 1, 2, 3]) == 2.5
    assert cb._median([]) is None


def test_derisk_factor():
    assert cb._derisk_factor(False, None) == 1.0
    assert cb._derisk_factor(True, None) == 0.6            # crisis cut
    assert cb._derisk_factor(False, -0.10) == 0.5          # drawdown at floor -> min
    assert cb._derisk_factor(False, -0.05) == 0.75         # halfway to the floor
    assert cb._derisk_factor(True, -0.10) == 0.5           # take the more conservative
    assert cb._derisk_factor(False, 0.0) == 1.0


def test_pit_vol_annualized_and_pit(monkeypatch):
    lowvol = _series([0.01, -0.01])
    highvol = _series([0.05, -0.05])
    monkeypatch.setattr(cb, "_pod_net_series",
                        lambda bt: {"macro_rotation": lowvol, "trend_tsmom": highvol}.get(bt))
    vlo = cb._pit_vol("macro_rotation", "2026-01")
    vhi = cb._pit_vol("trend_tsmom", "2026-01")
    assert vlo and vhi and vhi > vlo, "higher-vol pod has higher PIT vol"
    # annualized: monthly ~0.01 -> ann ~0.0346
    assert 0.02 < vlo < 0.06


def test_pit_vol_excludes_future(monkeypatch):
    s = _series([0.01, -0.01])
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: s)
    # anchor far in the past -> not enough trailing history -> None
    assert cb._pit_vol("macro_rotation", "2022-06") is None


def test_riskparity_weights_inverse_vol(monkeypatch):
    lowvol = _series([0.01, -0.01])
    highvol = _series([0.05, -0.05])
    monkeypatch.setattr(cb, "_pod_net_series",
                        lambda bt: {"macro_rotation": lowvol, "trend_tsmom": highvol}.get(bt))
    specs = [("mvE", "neutral_ls"), ("mvR", "macro_rotation"), ("mvT", "trend_tsmom")]
    w, diag = cb.riskparity_weights(specs, "2026-01")
    assert diag["scheme"] == "risk_parity_pit"
    assert abs(sum(w.values()) - 1.0) < 1e-9, "capital weights sum to 1"
    assert w[("mvR", "macro_rotation")] > w[("mvT", "trend_tsmom")], "lower-vol pod gets more capital"
    assert diag["vol_estimated"]["mvE/neutral_ls"] is False, "equity fund gets the median stand-in vol"


def test_riskparity_weights_fallback(monkeypatch):
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: None)
    specs = [("mvE", "neutral_ls"), ("mvR", "macro_rotation")]
    w, diag = cb.riskparity_weights(specs, "2026-01")
    assert diag["scheme"] == "equal_capital_fallback"
    assert all(abs(v - 0.5) < 1e-9 for v in w.values())


def test_combined_trailing_stats(monkeypatch):
    s = _series([0.03, -0.05])   # drawdowns present
    monkeypatch.setattr(cb, "_pod_net_series",
                        lambda bt: s if bt in ("macro_rotation", "trend_tsmom") else None)
    specs = [("mvR", "macro_rotation"), ("mvT", "trend_tsmom")]
    w = {specs[0]: 0.5, specs[1]: 0.5}
    cvol, dd = cb._combined_trailing_stats(specs, w, "2026-01")
    assert cvol is not None and cvol > 0
    assert dd is not None and dd <= 0.0
