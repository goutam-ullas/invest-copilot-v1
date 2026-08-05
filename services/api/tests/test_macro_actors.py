# tests/test_macro_actors.py
"""Phase 4: the actor monitor (who buys the bonds) + Fedspeak read."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import macro_cycle_state as mcs


ASOF = "2026-08-01"


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(mcs, "get_engine", lambda: eng)
    monkeypatch.setattr(mcs, "_utc_today", lambda: date(2026, 8, 5))
    return eng


def _seed(conn, region, source, sid, dated):
    conn.execute(
        text(
            "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
            "VALUES (:r, :s, :sid, :d, :v, :d)"
        ),
        [{"r": region, "s": source, "sid": sid, "d": d, "v": v} for d, v in dated],
    )


def _monthly(end, n, fn):
    y, m = int(end[:4]), int(end[5:7])
    out = []
    for i in range(n - 1, -1, -1):
        yy, mm = y, m - i
        while mm <= 0:
            yy, mm = yy - 1, mm + 12
        out.append((f"{yy:04d}-{mm:02d}-28", float(fn(n - 1 - i))))
    return out


def test_actors_states_computed(db_engine):
    with db_engine.connect() as conn:
        # auction: btc declining recently; dealer take-down jumping (weak demand)
        _seed(conn, "us", "treasurydirect", "auction_btc_notes", _monthly("2026-07-31", 36, lambda i: 2.6 - (0.3 if i >= 33 else 0.0)))
        _seed(conn, "us", "treasurydirect", "auction_dealer_share_notes", _monthly("2026-07-31", 20, lambda i: 0.10 if i < 17 else 0.20))
        _seed(conn, "us", "treasurydirect", "auction_indirect_share_notes", _monthly("2026-07-31", 20, lambda i: 0.65 if i < 17 else 0.55))
        _seed(conn, "us", "nyfed", "soma_total_usd", _monthly("2026-07-31", 24, lambda i: 4.0e12 + i * 50e9))
        _seed(conn, "us", "fiscaldata", "debt_outstanding_usd", _monthly("2026-07-31", 24, lambda i: 30e12 + i * 150e9))
        _seed(conn, "us", "fred", "foreign_holdings_usd_bn", _monthly("2026-07-31", 70, lambda i: 7000.0))
        conn.execute(
            text(
                "INSERT INTO policy_statements (region, hawkish_dovish_score, classified_at) "
                "VALUES ('us', :s, :ts)"
            ),
            [{"s": 0.5, "ts": "2026-07-01"}, {"s": 0.3, "ts": "2026-06-15"},
             {"s": -0.2, "ts": "2026-03-01"}, {"s": -0.4, "ts": "2026-02-01"}, {"s": -0.3, "ts": "2026-01-15"}],
        )
        conn.commit()
        out = mcs.compute_actors(conn, "us", ASOF)

    a = out["auction"]
    assert a["btc_notes_z"] < -1.0                     # recent drop vs history
    assert a["dealer_share_notes_trend"] > 0.03 and a["demand_weakening"] is True
    assert a["indirect_share_notes_trend"] < 0
    s = out["soma"]
    assert s["absorption_of_new_debt_pct"] == pytest.approx(50e9 * 12 / (150e9 * 12) * 100, abs=2)
    assert s["soma_share_of_debt_pct"] == pytest.approx(5.15e12 / 33.45e12 * 100, abs=0.2)
    assert out["foreign"]["share_of_debt_pct"] > 0
    fs = out["fedspeak"]
    assert fs["supplementary_unsealed"] is True
    assert fs["mean_score_90d"] == pytest.approx(0.4, abs=0.01)   # the two recent
    assert fs["shift_vs_prior_90d"] == pytest.approx(0.4 - (-0.3), abs=0.01)
    assert out["evidence_complete"] is True


def test_actors_us_only(db_engine):
    with db_engine.connect() as conn:
        out = mcs.compute_actors(conn, "jp", ASOF)
    assert out["coverage"] == "us_only" and out["evidence_complete"] is False


def test_actors_incomplete_without_core(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, "us", "nyfed", "soma_total_usd", _monthly("2026-07-31", 24, lambda i: 4.0e12))
        conn.commit()
        out = mcs.compute_actors(conn, "us", ASOF)
    assert out["evidence_complete"] is False  # auction missing