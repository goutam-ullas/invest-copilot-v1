"""Smoke tests for macro routes."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from fastapi.testclient import TestClient

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_panel(eng):
    """Seed a couple indicators with 5 days of history."""
    from app.engines.macro_panel import _upsert_panel_row
    with eng.connect() as conn:
        rows = [
            ("2026-05-14", "dgs10", 4.40, "fred", "rates"),
            ("2026-05-15", "dgs10", 4.43, "fred", "rates"),
            ("2026-05-16", "dgs10", 4.45, "fred", "rates"),
            ("2026-05-17", "dgs10", 4.46, "fred", "rates"),
            ("2026-05-18", "dgs10", 4.47, "fred", "rates"),
            ("2026-05-18", "vixcls", 17.26, "fred", "cross_asset"),
            ("2026-05-18", "bamlh0a0hym2", 2.76, "fred", "credit"),
            ("2026-05-18", "recproba", 1.82, "fred", "cycle"),
        ]
        for asof, ind, val, src, cat in rows:
            _upsert_panel_row(conn, asof, ind, val, src, cat)
        conn.commit()


def test_unit_format():
    from app.routes.macro import _unit_format
    assert _unit_format(4.47, "pct") == "4.47%"
    assert _unit_format(0.5, "spread_bps") == "50 bps"
    assert _unit_format(1234.5, "level") == "1,234"
    assert _unit_format(99.0, "level") == "99.00"
    assert _unit_format(None, "pct") == "—"


def test_indicator_meta_coverage():
    """Every indicator in INDICATORS has a metadata entry."""
    from app.engines.macro_panel import INDICATORS
    from app.routes.macro import INDICATOR_META

    missing = [s.indicator for s in INDICATORS if s.indicator not in INDICATOR_META]
    assert not missing, f"Indicators missing UI metadata: {missing}"


def test_snapshot_returns_graceful_empty(db_engine, monkeypatch):
    """With no panel rows, snapshot returns null regime + empty indicators."""
    from app.routes.macro import macro_snapshot
    from app import db as db_module
    from app.routes import macro as macro_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(macro_module, "get_engine", lambda: db_engine)
    # Bypass the auth dep for unit test — call the function directly.
    result = macro_snapshot(region="US", user_id="test-user")
    assert "indicators" in result
    assert result["indicators"] == []
    assert result["regime"] is None
    assert result["sector_implications"] is None


def test_snapshot_with_seeded_data(db_engine, monkeypatch):
    """With seeded indicators + a regime row, snapshot returns the
    full structured payload."""
    from app.engines.macro_regime import refresh_macro_regime
    from app.routes.macro import macro_snapshot
    from app import db as db_module
    from app.routes import macro as macro_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(macro_module, "get_engine", lambda: db_engine)
    _seed_panel(db_engine)
    refresh_macro_regime()  # populate macro_regime from the seeded panel
    result = macro_snapshot(region="US", user_id="test-user")

    assert len(result["indicators"]) >= 1
    dgs10 = next((i for i in result["indicators"] if i["indicator"] == "dgs10"), None)
    assert dgs10 is not None
    assert dgs10["value"] == pytest.approx(4.47)
    assert dgs10["label"] == "10Y Treasury"
    assert dgs10["unit"] == "pct"
    assert len(dgs10["sparkline"]) >= 5  # 5 seeded points
    # Regime should fire (expansion since no acute signals).
    assert result["regime"] is not None
    assert result["regime"]["regime"] in {"expansion", "late_cycle", "recession", "recovery"}
    # Sector implications surface.
    assert result["sector_implications"] is not None
    assert "by_sector" in result["sector_implications"]


def test_indicator_detail_unknown(db_engine, monkeypatch):
    """Detail endpoint 404s on an unknown indicator."""
    from app.routes.macro import macro_indicator
    from app import db as db_module
    from fastapi import HTTPException

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    with pytest.raises(HTTPException) as exc:
        macro_indicator(indicator="not_a_real_series", user_id="test-user")
    assert exc.value.status_code == 404


def test_indicator_detail_with_data(db_engine, monkeypatch):
    """Detail endpoint returns history + percentile + interpretation."""
    from app.routes.macro import macro_indicator
    from app import db as db_module
    from app.routes import macro as macro_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(macro_module, "get_engine", lambda: db_engine)
    _seed_panel(db_engine)
    result = macro_indicator(indicator="dgs10", user_id="test-user")
    assert result["indicator"] == "dgs10"
    assert result["label"] == "10Y Treasury"
    assert len(result["history"]) == 5
    assert result["current"]["value"] == pytest.approx(4.47)
    assert result["current"]["percentile_5y"] == pytest.approx(80.0)  # latest is 5th of 5


def test_macro_exposure_no_holdings(db_engine, monkeypatch):
    """With no holdings, macro-exposure returns has_holdings=false +
    benchmark value."""
    from app.routes.portfolio import portfolio_macro_exposure
    from app import db as db_module
    from app.engines import portfolio_rebalance

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(portfolio_rebalance, "enrich_holdings", lambda *a, **kw: [])
    result = portfolio_macro_exposure(user_id="test-user")
    assert result["has_holdings"] is False
    assert result["benchmark_elasticity"] > 0
    assert result["weighted_elasticity"] is None


def test_macro_exposure_with_holdings(db_engine, monkeypatch):
    """With holdings, returns weighted elasticity + delta vs benchmark."""
    from app.routes.portfolio import portfolio_macro_exposure
    from app import db as db_module
    from app.engines import portfolio_rebalance

    fake_holdings = [
        {"symbol": "CAT", "mkt_value": 50000, "sector": "Industrials"},
        {"symbol": "KO",  "mkt_value": 30000, "sector": "Consumer Staples"},
        {"symbol": "NVDA","mkt_value": 20000, "sector": "Information Technology"},
    ]
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(portfolio_rebalance, "enrich_holdings", lambda *a, **kw: fake_holdings)

    result = portfolio_macro_exposure(user_id="test-user")
    assert result["has_holdings"] is True
    assert result["weighted_elasticity"] > 0
    # Weighted = 50% * 1.0 + 30% * 0.3 + 20% * 0.5 = 0.69
    assert result["weighted_elasticity"] == pytest.approx(0.69, abs=0.01)
    assert len(result["sector_breakdown"]) == 3
    assert result["sector_breakdown"][0]["sector"] == "Industrials"  # largest
    assert len(result["top_sensitive_holdings"]) <= 5
    assert result["top_sensitive_holdings"][0]["symbol"] == "CAT"  # weight × elasticity highest
