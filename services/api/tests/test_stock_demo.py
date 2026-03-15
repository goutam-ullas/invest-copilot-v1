# tests/test_stock_demo.py
"""
Tests for GET /stock/demo/{symbol} public endpoint.
No auth required. Rate-limited (not tested here — unit tests skip rate limit).
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import app
from app.migrations.runner import run_migrations
import app.routes.engines as engines_routes

API_HEADERS = {}  # public endpoint — no auth needed


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _make_research_row(symbol: str = "AAPL") -> dict:
    """Minimal analyst_research-shaped dict for monkeypatching."""
    return {
        "symbol": symbol,
        "analyst_view": "POSITIVE",
        "conviction": 75,
        "insight": "Strong fundamentals with durable competitive moat.",
        "thesis": "AAPL has consistently grown EPS 15%+ with strong FCF.",
        "risks": "Valuation premium; China exposure.",
        "explanation_short": "Buy on dips.",
        "upside_pct": 0.18,
        "why_now": "Earnings beat upcoming; valuation gap vs sector.",
        "price_snapshot": {"price": 185.0, "source": "finnhub"},
        "target_range": {
            "available": True,
            "target_low": 195.0,
            "target_base": 210.0,
            "target_high": 225.0,
            "confidence": 0.72,
        },
        "checklist_json": json.dumps({
            "signals_merged": {
                "revenue_trend": {"label": "improving", "confidence": 0.8},
                "beneish_m": {"label": "low_risk", "value": -2.8},
            },
            "facts": {},
            "facts_availability": {},
            "catalysts": ["Earnings beat expected"],
            "red_flags": [],
            "quotes": [],
        }),
    }


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------

def test_demo_aapl_success(monkeypatch):
    """AAPL with data → 200 with correct shape."""
    monkeypatch.setattr(engines_routes, "get_analyst_research", lambda **kw: _make_research_row())
    monkeypatch.setattr(engines_routes, "get_latest_deep_insight", lambda **kw: None)

    client = TestClient(app)
    res = client.get("/stock/demo/AAPL")
    assert res.status_code == 200
    body = res.json()
    assert body["demo"] is True
    assert "research" in body
    assert "narrative" in body
    assert "signals" in body
    assert body["narrative"]["thesis"] is not None
    assert "disclosure" in body


def test_demo_case_insensitive(monkeypatch):
    """Lowercase 'aapl' should work."""
    monkeypatch.setattr(engines_routes, "get_analyst_research", lambda **kw: _make_research_row())
    monkeypatch.setattr(engines_routes, "get_latest_deep_insight", lambda **kw: None)

    client = TestClient(app)
    res = client.get("/stock/demo/aapl")
    assert res.status_code == 200


# ---------------------------------------------------------------------------
# Non-AAPL rejection
# ---------------------------------------------------------------------------

def test_demo_non_aapl_returns_403(monkeypatch):
    """Any symbol other than AAPL returns 403."""
    client = TestClient(app)
    for sym in ["MSFT", "GOOG", "TSLA", "SPY"]:
        res = client.get(f"/stock/demo/{sym}")
        assert res.status_code == 403, f"Expected 403 for {sym}, got {res.status_code}"
        assert "AAPL" in res.json()["detail"]


# ---------------------------------------------------------------------------
# Missing data → 404
# ---------------------------------------------------------------------------

def test_demo_aapl_no_data_returns_404(monkeypatch):
    """AAPL with no analyst data → 404 with helpful message."""
    monkeypatch.setattr(engines_routes, "get_analyst_research", lambda **kw: None)
    monkeypatch.setattr(engines_routes, "get_latest_deep_insight", lambda **kw: None)

    client = TestClient(app)
    res = client.get("/stock/demo/AAPL")
    assert res.status_code == 404
    detail = res.json()["detail"]
    assert "AAPL" in detail
    # Should mention when it runs, not a generic server error
    assert "daily" in detail.lower() or "analyst" in detail.lower() or "available" in detail.lower()
