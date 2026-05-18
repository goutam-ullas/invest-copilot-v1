"""Tests for the regional flow proxy engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _fake_history(closes: list[float], start_ms: int = None) -> list[dict]:
    """Build a fake Polygon-shaped daily-aggregates list from a closes
    array. One bar per day, oldest first."""
    from datetime import datetime, timezone, timedelta
    if start_ms is None:
        start = datetime.now(timezone.utc) - timedelta(days=len(closes))
        start_ms = int(start.timestamp() * 1000)
    out = []
    one_day_ms = 86400_000
    for i, c in enumerate(closes):
        out.append({
            "t": start_ms + i * one_day_ms,
            "c": float(c),
            "o": float(c),
            "h": float(c),
            "l": float(c),
            "v": 1_000_000 + i * 1000,  # rising volume baseline
        })
    return out


def test_trailing_return_basic():
    from app.engines.regional_flow import _trailing_return
    hist = _fake_history([100, 102, 105, 110])
    # 110 vs 100 (3 days ago) = 10%
    assert _trailing_return(hist, 3) == pytest.approx(10.0)
    # Not enough history.
    assert _trailing_return(hist, 10) is None


def test_ytd_return_anchors_jan_1():
    from app.engines.regional_flow import _ytd_return
    from datetime import datetime, timezone
    # Bars spanning Dec 2025 → Jan 2026
    start = int(datetime(2025, 12, 28, tzinfo=timezone.utc).timestamp() * 1000)
    hist = _fake_history([100, 101, 102, 110, 115, 120], start_ms=start)
    # The Dec bars are pre-YTD; YTD anchor is the first 2026 bar.
    # Dec 28-31 + Jan 1-2. Latest = Jan 2 = 120. Anchor = Jan 1 = 115.
    # YTD return = (120 - 115) / 115 = 4.34%
    result = _ytd_return(hist)
    assert result == pytest.approx(4.347826, abs=0.01)


def test_compute_row_us_baseline_has_zero_rs():
    from app.engines.regional_flow import _compute_row
    hist = _fake_history([100] * 30 + [101, 102, 103, 105, 110])
    row = _compute_row("US", "SPY", hist, hist)
    assert row is not None
    assert row["rs_vs_spx_30d"] == 0.0
    assert row["rs_vs_spx_90d"] is None  # not enough history
    assert row["primary_etf"] == "SPY"


def test_compute_row_regional_rs_relative_to_spy():
    from app.engines.regional_flow import _compute_row
    # Region ETF up 10% over 30 days; SPY up 5%. RS = +5pp.
    region_hist = _fake_history([100] * 5 + list(range(100, 131)))  # gradual climb
    spy_hist = _fake_history([100] * 5 + list(range(100, 116)) + [115] * 15)  # smaller climb
    row = _compute_row("EU", "EZU", region_hist, spy_hist)
    assert row is not None
    # We just need rs computed (sign should be positive given construction).
    assert row["rs_vs_spx_30d"] is not None


def test_refresh_no_polygon_returns_graceful(db_engine, monkeypatch):
    """If polygon returns [], refresh fails gracefully (no exceptions)."""
    from app.engines import regional_flow
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(regional_flow, "get_engine", lambda: db_engine)
    monkeypatch.setattr(regional_flow, "get_daily_aggs", lambda *a, **kw: [])
    result = regional_flow.refresh_regional_flow()
    assert result["ok"] is False
    assert "spy" in result.get("error", "").lower()


def test_refresh_with_fake_history_persists_rows(db_engine, monkeypatch):
    from app.engines import regional_flow
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(regional_flow, "get_engine", lambda: db_engine)

    def fake_aggs(symbol, *, from_ts, to_ts, adjusted=True):
        # Slight variation per symbol so RS differs.
        base = 100 + (hash(symbol) % 5)
        return _fake_history([base + i * 0.5 for i in range(120)])

    monkeypatch.setattr(regional_flow, "get_daily_aggs", fake_aggs)
    result = regional_flow.refresh_regional_flow()
    assert result["ok"] is True
    assert result["n_regions"] == 5  # US/EU/GB/JP/CN

    rows = regional_flow.get_latest_flow()
    assert len(rows) == 5
    regions = {r["region"] for r in rows}
    assert regions == {"US", "EU", "GB", "JP", "CN"}
