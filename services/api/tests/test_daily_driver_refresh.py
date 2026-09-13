"""The daily driver refresh: the right names, one read per name per day, a
weekday timer, and a kill switch."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import daily as D
from app.engines.drivers.store import store_structure
from tests.test_driver_values import HIST, _total


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.forward_model._extract_historical", lambda s, c, **k: dict(HIST))
    monkeypatch.setattr("app.engines.forward_model._compute_wacc", lambda *a, **k: {"wacc": 0.09})
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap", lambda s, c: 1e10)
    monkeypatch.setattr("app.engines.expectations.expectations_inversion._fetch_spot", lambda *a, **k: 100.0)
    monkeypatch.setattr("app.engines.drivers.model.segment_layer_from_data", lambda s, c: {"segments": [], "segment_revenue_by_fy": {}, "revenue_by_fy": {}})
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")
    with eng.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT,
            value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT, frame TEXT, accn TEXT)"""))
        c.execute(text("CREATE TABLE IF NOT EXISTS consensus_estimates (symbol TEXT, region TEXT, period_type TEXT, period_end TEXT, "
                       "eps_est_mean REAL, eps_est_high REAL, eps_est_low REAL, rev_est_mean REAL, num_analysts INTEGER, fetched_at TEXT)"))
        c.execute(text("CREATE TABLE IF NOT EXISTS app_users (id TEXT PRIMARY KEY, email TEXT, is_demo INTEGER)"))
    with eng.connect() as c:
        store_structure(c, "ACME", "us", _total(), status="active", identity={"ok": True}, authored_by="t")
        store_structure(c, "DRFT", "us", _total(), status="draft", identity={"ok": True}, authored_by="t")
        for pe, v in (("2025-03-31", 0.10), ("2025-06-30", 0.11), ("2025-09-30", 0.12), ("2025-12-31", 0.12)):
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', 'revenue_growth', :pe, 'quarterly', :v, 'pct', 'xbrl', 'r', 'q')"), {"pe": pe, "v": v})
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', 'operating_margin', :pe, 'quarterly', 0.2, 'ratio', 'xbrl', 'r', 'q')"), {"pe": pe})
        c.execute(text("INSERT INTO app_users (id, email, is_demo) VALUES ('real', 'a@b.c', 0), ('demo', NULL, 1)"))
        for uid, sym in (("real", "HELD"), ("demo", "DEMOONLY"), ("real", "ACME")):
            c.execute(text("INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, mkt_value) VALUES ('a', :s, :u, 10, 1, 10)"), {"s": sym, "u": uid})
        c.commit()
    return eng


def test_names_are_active_structures_plus_real_holders_names(db_engine):
    with db_engine.connect() as c:
        names = D.names_to_refresh(c)
        assert names[:2] == ["ACME", "HELD"]                        # DRFT is a draft; DEMOONLY is held by a demo session
        assert "DRFT" not in names and "DEMOONLY" not in names
        assert "NVDA" in names                                       # the demo template's names follow (2026-09-13)


def test_one_read_per_name_per_day_and_the_ledger_gains_the_days_row(db_engine, monkeypatch):
    calls = {"refresh": []}
    monkeypatch.setattr("app.engines.drivers.refresh.refresh_for_event", lambda sym, region="us": (calls["refresh"].append(sym), {"ok": True, "price": True, "beta": 1.1, "kpis": {"ok": True, "reads_scored": 0}})[1])
    out = D.run_daily(names=["ACME", "HELD"], force=True)
    assert out["ok"] and out["read"] == 1 and calls["refresh"] == ["ACME"]
    assert out["per_name"]["HELD"]["skipped"].startswith("no structure yet")      # the timer never authors on Opus
    assert out["per_name"]["ACME"]["read"]["ok"] and out["per_name"]["ACME"]["read"]["spot"] == 100.0
    with db_engine.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM driver_read_ledger WHERE symbol = 'ACME'")).scalar()
        assert n >= 1
        day = c.execute(text("SELECT MAX(read_at) FROM driver_read_ledger WHERE symbol = 'ACME'")).scalar()
    # A second run the same day skips the name (no second refresh, no second row) unless forced.
    again = D.run_daily(names=["ACME"], force=False, today=date.fromisoformat(day), weekend_ok=True)
    assert again["per_name"]["ACME"] == {"skipped": "already read today"} and calls["refresh"] == ["ACME"]
    with db_engine.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM driver_read_ledger WHERE symbol = 'ACME'")).scalar() == n


def test_weekends_are_skipped_unless_forced_and_the_timer_lands_on_a_weekday():
    sat = date(2026, 9, 12)
    assert D.run_daily(today=sat)["skipped"] and D.run_daily(today=sat)["reason"] == "weekend"
    # Friday 23:00 UTC -> Monday 22:30 UTC.
    fri = datetime(2026, 9, 11, 23, 0, tzinfo=timezone.utc)
    assert D.seconds_until_next_run(fri, at="22:30") == pytest.approx((datetime(2026, 9, 14, 22, 30, tzinfo=timezone.utc) - fri).total_seconds())
    # Monday 10:00 UTC -> the same day at 22:30.
    mon = datetime(2026, 9, 14, 10, 0, tzinfo=timezone.utc)
    assert D.seconds_until_next_run(mon, at="22:30") == pytest.approx(12.5 * 3600)


def test_the_thread_does_not_start_when_disabled(monkeypatch):
    monkeypatch.setattr(D, "ENABLED", False)
    assert D.start_daily_thread() is False
    monkeypatch.setattr(D, "ENABLED", True)
    monkeypatch.setattr(D, "_loop", lambda stop: stop.wait(0.05))
    assert D.start_daily_thread() is True
    D.stop_daily_thread()


def test_the_demo_template_names_are_refreshed_too(db_engine):
    """2026-09-13: the See-it-live names stay fresh even though demo users are excluded."""
    from app.engines.drivers import daily as D
    with db_engine.connect() as c:
        names = D.names_to_refresh(c, "us")
    assert "UBER" in names and "NVDA" in names
