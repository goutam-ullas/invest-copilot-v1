# tests/test_fund_flow_engine.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.fund_flow_engine import (
    run_fund_flow_refresh,
    get_sector_flows,
    get_sector_flow,
    SECTOR_ETFS,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture(autouse=True)
def _no_live_etf_fetch(monkeypatch):
    """Tests pre-seed ETF prices — never make the live network refresh."""
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_REFRESH_PRICES", False)


def _seed_etf_prices(eng, symbol, n=25, base_price=100.0, base_volume=1_000_000):
    """Insert synthetic daily rows for an ETF."""
    with eng.connect() as conn:
        for i in range(n):
            ts = f"2026-06-{(i + 1):02d}"
            conn.execute(text("""
                INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES (:sym, 'us', :ts, :close, :vol)
            """), {
                "sym": symbol,
                "ts": ts,
                "close": base_price + i * 0.5,
                "vol": base_volume + i * 10000,
            })
        conn.commit()


# ---------------------------------------------------------------------------
# run_fund_flow_refresh
# ---------------------------------------------------------------------------

def test_run_fund_flow_disabled(db_engine, monkeypatch):
    """FUND_FLOW_ENABLED=False → skipped."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", False)
    result = run_fund_flow_refresh()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_run_fund_flow_no_data(db_engine, monkeypatch):
    """Enabled but no ETF data → count=0."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", True)
    result = run_fund_flow_refresh()
    assert result["ok"] is True
    assert result["count"] == 0


def test_run_fund_flow_with_data(db_engine, monkeypatch):
    """Seeded ETF prices → computes flows + persists."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", True)
    # Seed 3 ETFs with enough data
    for etf in ["XLK", "XLF", "XLE"]:
        _seed_etf_prices(db_engine, etf)
    monkeypatch.setattr(
        "app.engines.fund_flow_engine.SECTOR_ETFS",
        {"Technology": "XLK", "Financials": "XLF", "Energy": "XLE"},
    )
    result = run_fund_flow_refresh()
    assert result["ok"] is True
    assert result["count"] == 3


# ---------------------------------------------------------------------------
# Flow score computation
# ---------------------------------------------------------------------------

def test_flow_score_inflow(db_engine, monkeypatch):
    """High recent volume vs baseline → positive flow_score → inflow."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", True)
    # Seed XLK with rising volume
    with db_engine.connect() as conn:
        for i in range(25):
            ts = f"2026-06-{(i + 1):02d}"
            vol = 500_000 if i < 20 else 2_000_000  # spike in last 5 days
            conn.execute(text("""
                INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('XLK', 'us', :ts, 100.0, :vol)
            """), {"ts": ts, "vol": vol})
        conn.commit()

    monkeypatch.setattr(
        "app.engines.fund_flow_engine.SECTOR_ETFS",
        {"Technology": "XLK"},
    )
    result = run_fund_flow_refresh()
    assert result["ok"] is True
    flows = get_sector_flows()
    assert flows is not None
    assert len(flows) == 1
    assert flows[0]["flow_direction"] == "inflow"
    assert flows[0]["flow_score"] > 0


def test_flow_score_outflow(db_engine, monkeypatch):
    """Low recent volume vs baseline → negative flow_score → outflow."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", True)
    with db_engine.connect() as conn:
        for i in range(25):
            ts = f"2026-06-{(i + 1):02d}"
            vol = 2_000_000 if i < 20 else 200_000  # drop in last 5 days
            conn.execute(text("""
                INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('XLF', 'us', :ts, 50.0, :vol)
            """), {"ts": ts, "vol": vol})
        conn.commit()

    monkeypatch.setattr(
        "app.engines.fund_flow_engine.SECTOR_ETFS",
        {"Financials": "XLF"},
    )
    result = run_fund_flow_refresh()
    assert result["ok"] is True
    flows = get_sector_flows()
    assert flows is not None
    assert flows[0]["flow_direction"] == "outflow"
    assert flows[0]["flow_score"] < 0


# ---------------------------------------------------------------------------
# Sector rotation ranking
# ---------------------------------------------------------------------------

def test_sector_rotation_rank(db_engine, monkeypatch):
    """Multiple sectors → ranked by flow_score descending."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", True)
    # XLK: big inflow; XLF: outflow
    with db_engine.connect() as conn:
        for i in range(25):
            ts = f"2026-06-{(i + 1):02d}"
            xlk_vol = 500_000 if i < 20 else 3_000_000
            xlf_vol = 2_000_000 if i < 20 else 200_000
            conn.execute(text("""
                INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('XLK', 'us', :ts, 100.0, :xlk_vol)
            """), {"ts": ts, "xlk_vol": xlk_vol})
            conn.execute(text("""
                INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('XLF', 'us', :ts, 50.0, :xlf_vol)
            """), {"ts": ts, "xlf_vol": xlf_vol})
        conn.commit()

    monkeypatch.setattr(
        "app.engines.fund_flow_engine.SECTOR_ETFS",
        {"Technology": "XLK", "Financials": "XLF"},
    )
    result = run_fund_flow_refresh()
    assert result["ok"] is True
    flows = get_sector_flows()
    assert flows is not None
    assert len(flows) == 2
    assert flows[0]["sector_rotation_rank"] == 1  # XLK (highest flow)
    assert flows[1]["sector_rotation_rank"] == 2  # XLF (lowest flow)


# ---------------------------------------------------------------------------
# get_sector_flow (single sector)
# ---------------------------------------------------------------------------

def test_get_sector_flow_missing(db_engine, monkeypatch):
    """No data → None."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    assert get_sector_flow("Technology") is None


def test_get_sector_flow_found(db_engine, monkeypatch):
    """Seeded data → returns single sector dict."""
    monkeypatch.setattr("app.engines.fund_flow_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", True)
    _seed_etf_prices(db_engine, "XLK")
    monkeypatch.setattr(
        "app.engines.fund_flow_engine.SECTOR_ETFS",
        {"Technology": "XLK"},
    )
    run_fund_flow_refresh()
    result = get_sector_flow("Technology")
    assert result is not None
    assert result["sector"] == "Technology"
    assert "flow_score" in result


# ---------------------------------------------------------------------------
# _refresh_etf_prices — self-feed the sector ETFs (not in the coverage universe)
# ---------------------------------------------------------------------------

def test_refresh_etf_prices_force_syncs_every_etf(monkeypatch):
    """Force-fetches each sector ETF so flows run on fresh dollar volume."""
    import app.engines.fund_flow_engine as ffe
    calls: list[tuple[str, bool]] = []

    def _spy(symbol, *, lookback_days=400, region="us", force_refresh=False):
        calls.append((symbol, force_refresh))
        return {"ok": True, "rows": 60, "source": "polygon", "from_store": False}

    monkeypatch.setattr("app.data.market_data.sync_daily_history", _spy)
    n = ffe._refresh_etf_prices(region="us")
    assert n == len(ffe.SECTOR_ETFS)
    assert {c[0] for c in calls} == set(ffe.SECTOR_ETFS.values())
    assert all(force is True for _, force in calls)  # force_refresh bypasses the store
