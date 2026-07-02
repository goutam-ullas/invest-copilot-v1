# tests/test_forecast_resolver.py
"""PR-0.2 — resolution of matured forecast_ledger rows."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import common, forecast_resolver
from app.migrations.runner import run_migrations

NOW = datetime.now(timezone.utc)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(common, "get_engine", lambda: eng)
    monkeypatch.setenv("XE_FORECAST_RESOLUTION_ENABLED", "1")
    return eng


def _seed_price(conn, symbol: str, days_ago: int, close: float):
    conn.execute(text(
        "INSERT INTO market_price_daily (symbol, region, ts, close) "
        "VALUES (:s, 'us', :t, :c)"
    ), {"s": symbol, "t": (NOW - timedelta(days=days_ago)).isoformat(), "c": close})


def _seed_ledger(conn, *, symbol="AAPL", object_type="price_quantiles",
                 payload=None, horizon=63, days_ago=70,
                 model_version="lead_analyst:v1", spot=100.0, idio_vol=0.02,
                 consensus=None) -> int:
    run_ts = NOW - timedelta(days=days_ago)
    conn.execute(text("""
        INSERT INTO forecast_ledger
          (symbol, region, run_ts, model_version, object_type, payload_json,
           horizon_days, resolve_at, consensus_snapshot_json,
           spot_at_publish, idio_vol_at_publish)
        VALUES (:s, 'us', :rts, :mv, :ot, :pj, :hz, :ra, :cs, :spot, :iv)
    """), {
        "s": symbol, "rts": run_ts.isoformat(), "mv": model_version,
        "ot": object_type, "pj": json.dumps(payload or {}),
        "hz": horizon, "ra": (run_ts + timedelta(days=horizon)).isoformat(),
        "cs": json.dumps(consensus) if consensus else None,
        "spot": spot, "iv": idio_vol,
    })
    return int(conn.execute(text("SELECT MAX(id) FROM forecast_ledger")).scalar())


def _scores(conn, ledger_id: int) -> dict[str, dict]:
    rows = conn.execute(text(
        "SELECT metric, value, baseline_uniform, baseline_consensus, baseline_naive "
        "FROM forecast_scores WHERE ledger_id = :i"
    ), {"i": ledger_id}).fetchall()
    return {r[0]: {"value": r[1], "uniform": r[2], "consensus": r[3], "naive": r[4]}
            for r in rows}


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("XE_FORECAST_RESOLUTION_ENABLED", raising=False)
    result = forecast_resolver.run_forecast_resolution()
    assert result["ok"] is True and result.get("skipped") is True


def test_price_quantiles_resolution(db_engine):
    with db_engine.begin() as conn:
        # published 70d ago at spot 100; realized ~115 at the 63d mark
        _seed_price(conn, "AAPL", 70, 100.0)
        _seed_price(conn, "AAPL", 8, 115.0)
        _seed_price(conn, "AAPL", 2, 116.0)
        lid = _seed_ledger(conn, payload={"quantiles": {"p10": 90, "p50": 105, "p90": 125}},
                           consensus={"target_mean": 120.0})

    result = forecast_resolver.run_forecast_resolution()
    assert result["ok"] is True
    assert result["resolved"] == 1

    with db_engine.connect() as conn:
        scores = _scores(conn, lid)
        resolved_at = conn.execute(text(
            "SELECT resolved_at FROM forecast_ledger WHERE id = :i"), {"i": lid}
        ).scalar()
    assert resolved_at is not None
    assert set(scores) == {"pinball", "crps", "coverage_hit"}
    assert scores["coverage_hit"]["value"] == 1.0  # 115 inside [90, 125]
    assert scores["crps"]["value"] == pytest.approx(2 * scores["pinball"]["value"])
    # analytic baselines computed from the frozen snapshot
    assert scores["pinball"]["consensus"] is not None
    assert scores["pinball"]["naive"] is not None


def test_quintile_resolution_scores_uniform_baseline(db_engine):
    with db_engine.begin() as conn:
        _seed_price(conn, "MSFT", 70, 100.0)
        _seed_price(conn, "MSFT", 8, 120.0)   # +20%
        _seed_price(conn, "SPY", 70, 400.0)
        _seed_price(conn, "SPY", 8, 408.0)    # +2% → excess +18% → top bucket
        lid = _seed_ledger(conn, symbol="MSFT", object_type="rel_return_quintiles",
                           payload={"probs": [0.1, 0.1, 0.2, 0.3, 0.3],
                                    "benchmark": "SPY"})
    result = forecast_resolver.run_forecast_resolution()
    assert result["resolved"] == 1
    with db_engine.connect() as conn:
        scores = _scores(conn, lid)
    assert "rps" in scores
    # bullish forecast beat the uniform baseline on a top-bucket outcome
    assert scores["rps"]["value"] < scores["rps"]["uniform"]


def test_event_prob_resolution(db_engine):
    with db_engine.begin() as conn:
        _seed_price(conn, "NVDA", 70, 100.0)
        _seed_price(conn, "NVDA", 8, 130.0)  # +30% → bull fired
        lid = _seed_ledger(conn, symbol="NVDA", object_type="event_prob",
                           payload={"events": [
                               {"key": "bull", "p": 0.8, "kind": "return_above", "threshold": 0.10},
                               {"key": "bear", "p": 0.1, "kind": "return_below", "threshold": -0.10},
                           ]})
    result = forecast_resolver.run_forecast_resolution()
    assert result["resolved"] == 1
    with db_engine.connect() as conn:
        scores = _scores(conn, lid)
    # brier = ((0.8-1)^2 + (0.1-0)^2)/2 = (0.04 + 0.01)/2
    assert scores["brier"]["value"] == pytest.approx(0.025)
    assert scores["brier"]["uniform"] == pytest.approx(0.25)


def test_trigger_price_cross(db_engine):
    with db_engine.begin() as conn:
        _seed_price(conn, "TSLA", 70, 100.0)
        _seed_price(conn, "TSLA", 30, 150.0)  # crossed 140 within window
        _seed_price(conn, "TSLA", 2, 120.0)
        lid = _seed_ledger(conn, symbol="TSLA", object_type="trigger",
                           payload={"kind": "price_cross", "direction": "above",
                                    "threshold": 140.0, "p": 0.6})
    forecast_resolver.run_forecast_resolution()
    with db_engine.connect() as conn:
        scores = _scores(conn, lid)
    assert scores["brier"]["value"] == pytest.approx((0.6 - 1.0) ** 2)


def test_fundamental_path_resolves_on_print(db_engine):
    period = (NOW - timedelta(days=30)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO earnings_actuals (symbol, period_end, actual_eps) "
            "VALUES ('AMZN', :pe, 1.10)"
        ), {"pe": period})
        # nominal horizon far in the future — must resolve early on the print
        lid = _seed_ledger(conn, symbol="AMZN", object_type="fundamental_path",
                           horizon=252, days_ago=60,
                           payload={"metric": "eps",
                                    "quarters": [{"period_end": period,
                                                  "p10": 0.9, "p50": 1.0, "p90": 1.2}]},
                           consensus={"eps_est_mean": 1.05})
    result = forecast_resolver.run_forecast_resolution()
    assert result["resolved"] == 1
    with db_engine.connect() as conn:
        scores = _scores(conn, lid)
    assert "pinball" in scores
    assert scores["pinball"]["consensus"] is not None


def test_stale_price_defers_resolution(db_engine):
    with db_engine.begin() as conn:
        # only price is at publish; nothing near resolve_at → defer, not score
        _seed_price(conn, "DEAD", 70, 100.0)
        lid = _seed_ledger(conn, symbol="DEAD",
                           payload={"quantiles": {"p10": 90, "p50": 105, "p90": 125}})
    result = forecast_resolver.run_forecast_resolution()
    assert result["resolved"] == 0
    assert result["deferred"] == 1
    with db_engine.connect() as conn:
        resolved_at = conn.execute(text(
            "SELECT resolved_at FROM forecast_ledger WHERE id = :i"), {"i": lid}).scalar()
    assert resolved_at is None


def test_scoreboard_refresh(db_engine):
    with db_engine.begin() as conn:
        _seed_price(conn, "AAPL", 70, 100.0)
        _seed_price(conn, "AAPL", 8, 115.0)
        _seed_ledger(conn, payload={"quantiles": {"p10": 90, "p50": 105, "p90": 125}})
    forecast_resolver.run_forecast_resolution()
    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT source_id, horizon_days, metric, n_resolved FROM source_scoreboard"
        )).fetchall()
    keys = {(r[0], r[1], r[2]) for r in rows}
    assert ("lead_analyst:v1", 63, "pinball") in keys
    assert all(r[3] == 1 for r in rows)


def test_resolution_idempotent(db_engine):
    with db_engine.begin() as conn:
        _seed_price(conn, "AAPL", 70, 100.0)
        _seed_price(conn, "AAPL", 8, 115.0)
        lid = _seed_ledger(conn, payload={"quantiles": {"p10": 90, "p50": 105, "p90": 125}})
    r1 = forecast_resolver.run_forecast_resolution()
    r2 = forecast_resolver.run_forecast_resolution()
    assert r1["resolved"] == 1
    assert r2["resolved"] == 0
    with db_engine.connect() as conn:
        n = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_scores WHERE ledger_id = :i"), {"i": lid}
        ).scalar()
    assert n == 3  # pinball, crps, coverage_hit — once each
