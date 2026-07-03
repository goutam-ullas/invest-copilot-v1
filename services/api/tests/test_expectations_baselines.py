# tests/test_expectations_baselines.py
"""PR-0.2 — frozen baseline publication into forecast_ledger."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import baselines, common
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(common, "get_engine", lambda: eng)
    monkeypatch.setenv("XE_BASELINES_ENABLED", "1")
    return eng


def _seed_prices(conn, symbol: str, days: int = 300, base: float = 100.0,
                 drift: float = 0.0005):
    now = datetime.now(timezone.utc)
    px = base
    for i in range(days, 0, -1):
        ts = (now - timedelta(days=i)).isoformat()
        px = px * (1 + drift + (0.01 if i % 3 == 0 else -0.008))
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES (:s, 'us', :t, :c)"
        ), {"s": symbol, "t": ts, "c": px})


def _seed_ratings(conn, symbol: str, target_mean: float = 130.0):
    conn.execute(text(
        "INSERT INTO sell_side_ratings (symbol, region, target_mean, target_low, "
        "target_high, run_ts) VALUES (:s, 'us', :m, :lo, :hi, :t)"
    ), {"s": symbol, "m": target_mean, "lo": target_mean * 0.8,
        "hi": target_mean * 1.2,
        "t": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()})


def _seed_estimates(conn, symbol: str, eps_old: float, eps_new: float):
    now = datetime.now(timezone.utc)
    pe = (now + timedelta(days=60)).strftime("%Y-%m-%d")
    for eps, days_ago in ((eps_old, 80), (eps_new, 3)):
        conn.execute(text(
            "INSERT INTO consensus_estimates (symbol, region, period_end, "
            "eps_est_mean, fetched_at) VALUES (:s, 'us', :pe, :e, :f)"
        ), {"s": symbol, "pe": pe, "e": eps,
            "f": (now - timedelta(days=days_ago)).isoformat()})


def test_disabled_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("XE_BASELINES_ENABLED", raising=False)
    result = baselines.publish_baselines(["AAPL"])
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_publishes_all_four_baselines(db_engine):
    with db_engine.begin() as conn:
        _seed_prices(conn, "AAPL")
        _seed_prices(conn, "SPY", base=400.0)
        _seed_ratings(conn, "AAPL")
        _seed_estimates(conn, "AAPL", eps_old=5.0, eps_new=5.5)

    result = baselines.publish_baselines(["AAPL"], horizons=[91, 365])
    assert result["ok"] is True
    assert result["rows_written"] > 0

    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT model_version, object_type, horizon_days, payload_json, "
            "       spot_at_publish, consensus_snapshot_json "
            "FROM forecast_ledger WHERE symbol = 'AAPL'"
        )).fetchall()
    by_mv = {}
    for mv, ot, hz, pj, spot, cs in rows:
        by_mv.setdefault(mv, []).append((ot, hz, json.loads(pj), spot, cs))

    # 4 baselines × 2 horizons
    assert set(by_mv) == {baselines.MV_UNIFORM, baselines.MV_CONSENSUS,
                          baselines.MV_NAIVE, baselines.MV_REVMOM}
    for mv, entries in by_mv.items():
        assert len(entries) == 2, mv

    # uniform payload is exactly 0.2s
    uot, _, upayload, uspot, ucs = by_mv[baselines.MV_UNIFORM][0]
    assert uot == "rel_return_quintiles"
    assert upayload["probs"] == [0.2] * 5
    assert uspot and uspot > 0
    assert ucs  # consensus snapshot frozen on every row

    # consensus quantiles are ordered and centered above spot (PT 130 > spot)
    cot, _, cpayload, cspot, _ = by_mv[baselines.MV_CONSENSUS][0]
    assert cot == "price_quantiles"
    q = cpayload["quantiles"]
    assert q["p10"] < q["p50"] < q["p90"]
    assert q["p50"] > cspot

    # revmom tilts toward the top quintile on positive momentum (+10% eps)
    _, _, rpayload, _, _ = by_mv[baselines.MV_REVMOM][0]
    probs = rpayload["probs"]
    assert probs[4] > probs[0]
    assert sum(probs) == pytest.approx(1.0)


def test_idempotent_same_day(db_engine):
    with db_engine.begin() as conn:
        _seed_prices(conn, "MSFT")
        _seed_prices(conn, "SPY", base=400.0)
    r1 = baselines.publish_baselines(["MSFT"], horizons=[63])
    r2 = baselines.publish_baselines(["MSFT"], horizons=[63])
    assert r1["rows_written"] > 0
    assert r2["rows_written"] == 0


def test_no_price_skips_symbol(db_engine):
    result = baselines.publish_baselines(["ZZZQ"], horizons=[63])
    assert result["ok"] is True
    assert result["rows_written"] == 0
    assert result["symbols_skipped_no_price"] == 1


def test_consensus_quantiles_math():
    # horizon_days is CALENDAR days: 12m = 365 (not 252 trading days)
    payload = baselines.build_consensus_quantiles(100.0, 130.0, 365)
    q = payload["quantiles"]
    # 12m horizon: mu = +30%, sigma = 0.35
    assert q["p50"] == pytest.approx(130.0)
    assert q["p90"] == pytest.approx(130.0 + 1.2816 * 35.0, rel=0.001)
    # quarter horizon interpolates by 91/365 of the 12m drift
    quarter = baselines.build_consensus_quantiles(100.0, 130.0, 91)["quantiles"]
    assert quarter["p50"] == pytest.approx(100.0 * (1 + 0.30 * 91 / 365), rel=1e-6)
    # missing PT → None
    assert baselines.build_consensus_quantiles(100.0, None, 365) is None


def test_naive_quantiles_scale_with_horizon():
    short = baselines.build_naive_quantiles(100.0, 0.02, 91)["quantiles"]
    long = baselines.build_naive_quantiles(100.0, 0.02, 365)["quantiles"]
    assert short["p50"] == long["p50"] == 100.0
    assert (long["p90"] - long["p10"]) > (short["p90"] - short["p10"])
    # calendar → trading-day conversion: 365 calendar days ≈ 252 trading
    # days, so the 12m band is iv × √252 (NOT iv × √365)
    assert long["p90"] - 100.0 == pytest.approx(1.2816 * 100.0 * 0.02 * (252 ** 0.5), rel=0.001)
