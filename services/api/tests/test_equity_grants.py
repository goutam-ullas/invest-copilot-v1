# tests/test_equity_grants.py
"""Tests for equity-grant CRUD + unvested-concentration exposure + the
portfolio-review stock_comp_concentration flag."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.equity_grants.get_engine", lambda: eng)
    return eng


def _seed_price(eng, symbol: str, close: float):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO market_price_daily (symbol, region, ts, close, volume)
            VALUES (:s, 'us', '2026-06-15', :c, 1000000)
        """), {"s": symbol, "c": close})
        conn.commit()


def test_upsert_list_delete(db_engine):
    from app.engines.equity_grants import upsert_grant, list_grants, delete_grant
    saved = upsert_grant("u1", {
        "symbol": "googl", "grant_type": "rsu",
        "total_shares": 400, "vested_shares": 100,
        "grant_date": "2025-01-01", "vest_end_date": "2029-01-01",
    })
    assert saved and saved["symbol"] == "GOOGL" and saved["id"]
    rows = list_grants("u1")
    assert len(rows) == 1 and rows[0]["total_shares"] == 400
    # vested clamped to [0, total]
    bad = upsert_grant("u1", {"symbol": "AAPL", "total_shares": 10, "vested_shares": 99})
    assert bad and bad["vested_shares"] == 10
    # invalid: no symbol / non-positive total
    assert upsert_grant("u1", {"symbol": "", "total_shares": 5}) is None
    assert upsert_grant("u1", {"symbol": "X", "total_shares": 0}) is None
    # delete
    assert delete_grant("u1", saved["id"]) is True
    assert all(r["id"] != saved["id"] for r in list_grants("u1"))


def test_compute_grant_exposure_true_weight(db_engine):
    from app.engines.equity_grants import upsert_grant, compute_grant_exposure
    _seed_price(db_engine, "GOOGL", 200.0)
    # 300 unvested shares @ $200 = $60k unvested
    upsert_grant("u2", {"symbol": "GOOGL", "total_shares": 400, "vested_shares": 100})
    holdings = [
        {"symbol": "GOOGL", "mkt_value": 20000.0, "qty": 100.0, "current_weight": 20.0},
        {"symbol": "MSFT", "mkt_value": 80000.0, "qty": 200.0, "current_weight": 80.0},
    ]
    total_value = 100000.0
    res = compute_grant_exposure("u2", holdings, total_value)
    assert res["ok"] is True
    gx = res["by_symbol"]["GOOGL"]
    assert gx["unvested_shares"] == 300.0
    assert gx["unvested_value"] == 60000.0
    # broker weight 20%; true = (20k + 60k) / (100k + 60k) = 80k/160k = 50%
    assert gx["broker_weight"] == 20.0
    assert gx["true_weight"] == 50.0
    assert res["adjusted_total"] == 160000.0


def test_options_excluded_from_share_count(db_engine):
    from app.engines.equity_grants import upsert_grant, compute_grant_exposure
    _seed_price(db_engine, "NVDA", 100.0)
    upsert_grant("u3", {"symbol": "NVDA", "grant_type": "option",
                        "total_shares": 1000, "vested_shares": 0, "strike_price": 50})
    holdings = [{"symbol": "NVDA", "mkt_value": 10000.0, "qty": 100.0, "current_weight": 100.0}]
    res = compute_grant_exposure("u3", holdings, 10000.0)
    # options don't count → no exposure entry
    assert res["by_symbol"] == {}
    assert res["total_unvested_value"] == 0.0


def test_no_grants_is_noop(db_engine):
    from app.engines.equity_grants import compute_grant_exposure
    res = compute_grant_exposure("nobody", [{"symbol": "AAPL", "mkt_value": 5000, "current_weight": 100}], 5000.0)
    assert res["by_symbol"] == {}
    assert res["adjusted_total"] == 5000.0


def test_portfolio_review_flag_fires(db_engine, monkeypatch):
    """The stock_comp_concentration attention item fires when unvested RSUs
    push true weight past the band + materially above the broker number."""
    monkeypatch.setattr("app.engines.portfolio_review.get_engine", lambda: db_engine)
    from app.engines import portfolio_review as pr
    grant_exposure = {
        "by_symbol": {
            "GOOGL": {"true_weight": 50.0, "broker_weight": 20.0, "unvested_value": 60000.0},
            # below the flag band / no material delta → must NOT flag
            "MSFT": {"true_weight": 12.0, "broker_weight": 11.0, "unvested_value": 4000.0},
        }
    }
    items = pr._detect_attention_items(
        holdings=[], xray_data={"sector_weights": []}, forensic_data={},
        total_value=160000.0, grant_exposure=grant_exposure,
    )
    flags = [i for i in items if i["type"] == "stock_comp_concentration"]
    assert len(flags) == 1
    f = flags[0]
    assert f["symbol"] == "GOOGL" and f["severity"] == "high"
    assert f["data"]["true_weight_pct"] == 50.0 and f["data"]["broker_weight_pct"] == 20.0
