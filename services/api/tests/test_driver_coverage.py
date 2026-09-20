"""Authored-conviction coverage per holding: positions joined with the read's
persisted headline figures and the person's recorded view."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import coverage as CV
from app.engines.drivers.store import store_structure


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def test_coverage_joins_positions_prints_context_and_views(db_engine, monkeypatch):
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS portfolio_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, account_id TEXT, symbol TEXT, qty REAL, avg_cost REAL, mkt_value REAL)"))
        for sym, qty, cost, mv in (("NVDA", 10, 100.0, 2300.0), ("MSFT", 2, 400.0, 1000.0), ("KO", 20, 50.0, 700.0)):
            c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_value) VALUES ('u1', 'a', :s, :q, :c, :m)"),
                      {"s": sym, "q": qty, "c": cost, "m": mv})
        c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source) VALUES ('NVDA','us','dc','2026-07-26','quarterly',1.17,'pct','press_release')"))
    with db_engine.connect() as c:
        version = store_structure(c, "NVDA", "us", {"archetype": "general_segments", "segments": [], "margin_drivers": [], "margin_expr": "m"},
                                  status="active", identity={"ok": True}, authored_by="claude-opus-5")
        c.execute(text("INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of) VALUES ('NVDA','us',:v,'__context__','context',0,230.36,:b,'2026-09-07')"),
                  {"v": version, "b": json.dumps({"common_growth_delta": -0.061, "trend_price": 361.01, "spot": 230.36})})
        c.commit()
    monkeypatch.setattr("app.engines.examined_conviction.list_examined_convictions",
                        lambda uid, sym, region="us", limit=20: {"ok": True, "convictions": ([{"stance_action": "hold", "reason": "the ramp holds",
                                                                                             "created_at": "2026-09-07T10:00:00", "revisit_condition": "data center growth < 24% at next print",
                                                                                             "repriced_value": 234.98}] if sym == "NVDA" else [])})
    with db_engine.connect() as c:
        r = CV.conviction_coverage("u1", "us", conn=c)
    assert r["ok"]
    h = {x["symbol"]: x for x in r["holdings"]}
    assert [x["symbol"] for x in r["holdings"]] == ["NVDA", "MSFT", "KO"]                  # by weight
    assert h["NVDA"]["weight_pct"] == pytest.approx(57.5) and h["NVDA"]["unrealized_pnl_pct"] == pytest.approx(130.0)
    assert h["NVDA"]["last_print"] == "2026-07-26" and h["NVDA"]["read"]["common_growth_delta"] == -0.061 and h["NVDA"]["read"]["trend_price"] == 361.01
    assert h["NVDA"]["read_consistent"] is True and h["NVDA"]["read"]["analysis_version"] == h["NVDA"]["structure"]["version"]
    assert h["NVDA"]["structure"]["status"] == "active" and h["NVDA"]["view"]["stance"] == "hold" and h["NVDA"]["view"]["created_at"] == "2026-09-07"
    assert h["MSFT"]["structure"] is None and h["MSFT"]["read"] is None and h["MSFT"]["view"] is None
    assert r["coverage"] == {"n_holdings": 3, "n_with_view": 1, "money_pct": pytest.approx(57.5), "n_with_read": 1}
    assert CV.conviction_coverage("", "us")["ok"] is False


def test_coverage_refuses_stale_context_from_another_read_version(db_engine, monkeypatch):
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS portfolio_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, account_id TEXT, symbol TEXT, qty REAL, avg_cost REAL, mkt_value REAL)"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_value) VALUES ('u1', 'a', 'NVDA', 10, 100.0, 2300.0)"))
        c.execute(text("INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of) VALUES ('NVDA','us',99,'__context__','context',0,230.36,:b,'2026-09-07')"),
                  {"b": json.dumps({"common_growth_delta": 0.56, "trend_price": 361.01, "spot": 230.36})})
    with db_engine.connect() as c:
        version = store_structure(c, "NVDA", "us", {"archetype": "general_segments", "segments": [], "margin_drivers": [], "margin_expr": "m"},
                                  status="active", identity={"ok": True}, authored_by="claude-opus-5")
        assert version != 99
        c.commit()
    monkeypatch.setattr("app.engines.examined_conviction.list_examined_convictions",
                        lambda uid, sym, region="us", limit=20: {"ok": True, "convictions": []})
    with db_engine.connect() as c:
        r = CV.conviction_coverage("u1", "us", conn=c)
    h = r["holdings"][0]
    assert h["symbol"] == "NVDA"
    assert h["read"] is None
    assert h["read_consistent"] is False
    assert h["read_consistency"]["context_version"] is None
