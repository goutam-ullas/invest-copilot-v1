"""Damodaran-aligned ERP engine — formula, clamp, persistence, fallback."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.equity_risk_premium.get_engine", lambda: eng)
    return eng


def _stub_inputs(monkeypatch, *, rf=0.0420, breakeven=0.0240, div_yield=0.0140):
    """Stub the four live inputs so tests are deterministic. Defaults
    chosen to land at Damodaran's Jan 2026 ERP ≈ 4.2%:
        cash_yield  = 0.014 + 0.022 = 0.036
        lt_growth   = 0.020 + 0.024 = 0.044
        ERP         = (0.036 + 0.044) - 0.042 = 0.038  → ≈ Damodaran 4.23%
    """
    from app.engines import equity_risk_premium as erp_mod
    monkeypatch.setattr(erp_mod.fred, "ten_year_treasury_yield", lambda: rf)
    monkeypatch.setattr(erp_mod.fred, "ten_year_breakeven_inflation", lambda: breakeven)
    monkeypatch.setattr(erp_mod, "_spx_dividend_yield", lambda: div_yield)


def test_compute_implied_erp_baseline_lands_close_to_damodaran(db_engine, monkeypatch):
    """With inputs near Jan 2026 reality, ERP should land in [3.5%, 4.5%]."""
    _stub_inputs(monkeypatch)
    from app.engines.equity_risk_premium import compute_implied_erp
    res = compute_implied_erp(persist=True)
    assert res["ok"] is True
    assert 0.035 <= res["erp"] <= 0.045, f"got {res['erp']}"


def test_compute_implied_erp_persists_row(db_engine, monkeypatch):
    _stub_inputs(monkeypatch)
    from app.engines.equity_risk_premium import compute_implied_erp
    compute_implied_erp(persist=True)
    with db_engine.connect() as conn:
        rows = conn.execute(text("SELECT erp, rf_10y, cash_yield, lt_growth FROM equity_risk_premium")).fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert 0.03 <= row[0] <= 0.07          # erp inside clamp
    assert row[1] == pytest.approx(0.042, abs=0.001)  # rf_10y persisted


def test_clamp_triggered_outside_band_does_not_persist(db_engine, monkeypatch):
    """Pathological inputs (e.g. div_yield 12% from a stale fetch) should
    refuse to persist and return ok=False — leaves yesterday's row live."""
    _stub_inputs(monkeypatch, div_yield=0.12)  # absurd; cash_yield blows past 14%
    from app.engines.equity_risk_premium import compute_implied_erp
    res = compute_implied_erp(persist=True)
    assert res["ok"] is False
    assert res["reason"] == "clamp_triggered"
    with db_engine.connect() as conn:
        cnt = conn.execute(text("SELECT count(*) FROM equity_risk_premium")).scalar_one()
    assert cnt == 0


def test_missing_inputs_does_not_persist(db_engine, monkeypatch):
    """If FRED is unreachable, return ok=False without writing junk."""
    from app.engines import equity_risk_premium as erp_mod
    monkeypatch.setattr(erp_mod.fred, "ten_year_treasury_yield", lambda: None)
    monkeypatch.setattr(erp_mod.fred, "ten_year_breakeven_inflation", lambda: 0.024)
    monkeypatch.setattr(erp_mod, "_spx_dividend_yield", lambda: 0.014)
    res = erp_mod.compute_implied_erp(persist=True)
    assert res["ok"] is False
    assert res["reason"] == "missing_inputs"


def test_latest_implied_erp_returns_freshest_row(db_engine, monkeypatch):
    _stub_inputs(monkeypatch)
    from app.engines.equity_risk_premium import compute_implied_erp, latest_implied_erp
    compute_implied_erp(persist=True)
    val = latest_implied_erp()
    assert val is not None
    assert 0.03 <= val <= 0.07


def test_latest_implied_erp_returns_none_when_stale(db_engine, monkeypatch):
    """Manually insert a 30-day-old row; staleness check should reject it."""
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO equity_risk_premium "
            "  (computed_at, region, erp, rf_10y, cash_yield, lt_growth) "
            "VALUES (:ts, 'us', 0.0423, 0.042, 0.036, 0.044)"
        ), {"ts": old})
    from app.engines.equity_risk_premium import latest_implied_erp
    assert latest_implied_erp(max_age_days=14) is None


def test_get_erp_with_fallback_uses_constant_when_table_empty(db_engine):
    """First-deploy/boot safety: empty table → fallback to 5.5%."""
    from app.engines.equity_risk_premium import get_erp_with_fallback
    val = get_erp_with_fallback()
    assert val == pytest.approx(0.055)


def test_get_erp_with_fallback_uses_persisted_when_fresh(db_engine, monkeypatch):
    _stub_inputs(monkeypatch)
    from app.engines.equity_risk_premium import compute_implied_erp, get_erp_with_fallback
    compute_implied_erp(persist=True)
    val = get_erp_with_fallback()
    # Should NOT be the 5.5% fallback — should be the live computed value.
    assert val != pytest.approx(0.055)
    assert 0.03 <= val <= 0.07


def test_get_erp_with_fallback_uses_last_persisted_when_stale(db_engine, monkeypatch, caplog):
    """Phase 0 (2026-09-05): a stale row beats the historical constant. The
    scheduler being off must not silently move every valuation to 5.5%."""
    import logging
    old = (datetime.now(timezone.utc) - timedelta(days=70)).isoformat()
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO equity_risk_premium "
            "  (computed_at, region, erp, rf_10y, cash_yield, lt_growth) "
            "VALUES (:ts, 'us', 0.0336, 0.042, 0.036, 0.044)"
        ), {"ts": old})
    from app.engines.equity_risk_premium import get_erp_with_fallback, latest_implied_erp
    assert latest_implied_erp(max_age_days=14) is None          # still stale by the strict reader
    with caplog.at_level(logging.WARNING):
        val = get_erp_with_fallback()
    assert val == pytest.approx(0.0336)
    assert "last persisted ERP" in caplog.text and "days old" in caplog.text


def test_get_erp_with_fallback_constant_only_when_table_empty(db_engine):
    from app.engines.equity_risk_premium import get_erp_with_fallback, latest_persisted_erp
    assert latest_persisted_erp() == (None, None)
    assert get_erp_with_fallback() == pytest.approx(0.055)
