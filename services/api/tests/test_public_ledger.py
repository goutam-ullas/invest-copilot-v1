"""The public ledger: sealed views, per-horizon status, counts, no rate
below the sample floor, misses beside hits, superseded and stale labels."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines import public_ledger as PL


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.public_ledger.get_engine", lambda: eng)
    return eng


def _price(c, sym, ts, close):
    c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) VALUES (:s, 'us', :t, :c)"), {"s": sym, "t": ts, "c": close})


def test_ledger_rows_counts_and_labels(db_engine):
    now = datetime(2026, 9, 11, tzinfo=timezone.utc)
    old = now - timedelta(days=120)          # 3mo horizon due, 6/12 pending
    recent = now - timedelta(days=5)
    with db_engine.begin() as c:
        # An old POSITIVE call on NVDA that missed at 3 months (down 8%), and a newer one that supersedes it.
        c.execute(text("INSERT INTO analyst_predictions (symbol, region, run_ts, predicted_target, predicted_view, methodology_used, conviction, sector, actual_price_3m) VALUES ('NVDA','us',:t,300,'POSITIVE','lead_analyst:v1',70,'Tech',92)"), {"t": old.isoformat()})
        c.execute(text("INSERT INTO analyst_predictions (symbol, region, run_ts, predicted_target, predicted_view, methodology_used, conviction, sector) VALUES ('NVDA','us',:t,320,'POSITIVE','lead_analyst:v1',60,'Tech')"), {"t": recent.isoformat()})
        # A NEGATIVE call on ACME, stale (no newer view), hit at 3 months (down 12%).
        c.execute(text("INSERT INTO analyst_predictions (symbol, region, run_ts, predicted_target, predicted_view, methodology_used, conviction, sector, actual_price_3m) VALUES ('ACME','us',:t,50,'NEGATIVE','lead_analyst:v1',55,'Ind',88)"), {"t": old.isoformat()})
        for sym, entry in (("NVDA", 100.0), ("ACME", 100.0), ("SPY", 400.0)):
            _price(c, sym, old.isoformat(), entry)
            _price(c, sym, (old + timedelta(days=90)).isoformat(), entry * 1.02 if sym == "SPY" else entry)
            _price(c, sym, recent.isoformat(), entry)
    # Seal the old NVDA view the way the seal job does.
    from app.evals.forward_ledger import _record_commitment
    with db_engine.connect() as c:
        _record_commitment(c, "verdict", old.date().isoformat(), "lead_analyst:v1", "NVDA", "abc123def456abc123def456", 1)
        c.commit()

    out = PL.public_ledger("us", _now=now)
    assert out["ok"], out
    rows = {(r["symbol"], r["published"][:10]): r for r in out["rows"]}
    old_nvda = rows[("NVDA", old.date().isoformat())]
    assert old_nvda["sealed"] and old_nvda["seal"]["digest"] == "abc123def456abc1"
    assert old_nvda["superseded"] is True and old_nvda["stale"] is False
    assert old_nvda["horizons"]["3mo"]["state"] == "miss"
    assert old_nvda["horizons"]["12mo"]["state"] == "pending"
    new_nvda = rows[("NVDA", recent.date().isoformat())]
    assert new_nvda["sealed"] is False and new_nvda["superseded"] is False
    acme = rows[("ACME", old.date().isoformat())]
    assert acme["horizons"]["3mo"]["state"] == "hit" and acme["stale"] is True
    c3 = out["counts"]["by_horizon"]["3mo"]
    assert (c3["evaluated"], c3["hit"], c3["miss"]) == (2, 1, 1)
    assert c3["rate_stated"] is False and c3["hit_rate"] is None            # below the sample floor
    assert out["counts"] == {**out["counts"], "views": 3, "sealed": 1, "symbols": 2, "superseded": 1, "stale": 1}
    assert [m["symbol"] for m in out["misses"]] == ["NVDA"]
    assert "never withdrawn" in out["rule"]["withdrawn"]
    assert out["counts"]["sealing_since"] == datetime.now(timezone.utc).date().isoformat()   # when sealing began, not the view date


def test_legacy_views_are_listed_not_scored_and_a_stated_rate_carries_its_interval(db_engine):
    now = datetime(2026, 9, 11, tzinfo=timezone.utc)
    old = now - timedelta(days=120)
    with db_engine.begin() as c:
        c.execute(text("INSERT INTO analyst_predictions (symbol, region, run_ts, predicted_target, predicted_view, methodology_used, conviction, sector, actual_price_3m) VALUES ('OLD','us',:t,10,'HOLD','analyst:v5',50,'X',95)"), {"t": old.isoformat()})
        _price(c, "OLD", old.isoformat(), 100.0); _price(c, "SPY", old.isoformat(), 400.0)
        # Thirty-two POSITIVE calls that all hit, so the 3-month rate is stated with an interval.
        for i in range(32):
            c.execute(text("INSERT INTO analyst_predictions (symbol, region, run_ts, predicted_target, predicted_view, methodology_used, conviction, sector, actual_price_3m) VALUES (:s,'us',:t,10,'POSITIVE','lead_analyst:v1',50,'X',110)"), {"s": f"S{i}", "t": old.isoformat()})
            _price(c, f"S{i}", old.isoformat(), 100.0)
    out = PL.public_ledger("us", _now=now)
    legacy = next(r for r in out["rows"] if r["symbol"] == "OLD")
    assert legacy["horizons"]["3mo"]["state"] == "unscored" and out["counts"]["legacy_views"] == 1
    c3 = out["counts"]["by_horizon"]["3mo"]
    assert c3["evaluated"] == 32 and c3["rate_stated"] and c3["hit_rate"] == 1.0
    lo, hi = c3["hit_rate_interval"]
    assert 0.85 < lo < 1.0 and hi == 1.0                                       # Wilson: all hits, n=32
    assert PL.wilson(602, 1361)[0] == pytest.approx(0.416, abs=0.002)
