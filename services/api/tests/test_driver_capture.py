"""Phase 4: capture at driver level, reprice, the driver-print occasion, the record."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import reprice as R
from app.engines.drivers import values as V
from app.engines.drivers.store import store_structure
from tests.test_driver_values import HIST, _total


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.examined_conviction.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.forward_model._extract_historical", lambda s, c: dict(HIST))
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
    with eng.connect() as c:
        store_structure(c, "ACME", "us", _total(), status="draft", identity={"ok": True}, authored_by="t")
        for pe, v in (("2025-03-31", 0.10), ("2025-06-30", 0.11), ("2025-09-30", 0.12), ("2025-12-31", 0.12)):
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', 'revenue_growth', :pe, 'quarterly', :v, 'pct', 'xbrl', 'r', 'q')"), {"pe": pe, "v": v})
            c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                           "VALUES ('ACME', 'us', 'operating_margin', :pe, 'quarterly', 0.2, 'ratio', 'xbrl', 'r', 'q')"), {"pe": pe})
        c.commit()
    return eng


def test_reprice_equals_the_kernel_at_the_users_values_and_derives_a_stance(db_engine):
    with db_engine.connect() as c:
        r = R.reprice("ACME", {"revenue_growth": 0.25, "not_a_driver": 1, "operating_margin": "x"}, conn=c)
        assert r["ok"] and r["applied"] == {"revenue_growth": 0.25}
        assert r["ignored"] == {"not_a_driver": "not a driver of this structure", "operating_margin": "not a number"}
        ctx = V.pricing_context("ACME", c)
        ctx = V.enrich_pricing_context("ACME", c, _total(), ctx)
        table = V.build_table("ACME", c, _total(), ctx)
        trend = dict(table["trend_paths"]); trend["revenue_growth"] = V.fade_path(0.25, ctx)
        assert r["price"] == pytest.approx(V.price_drivers(ctx, table["effective_structure"], trend), rel=1e-9)
    assert r["stance"] in ("add", "hold", "trim") and "reprice" in r["stance_basis"]
    assert R.derive_stance(120.0, 100.0) == ("add", "your values reprice +20% above today's price (beyond +15%)")
    assert R.derive_stance(90.0, 100.0)[0] == "hold" and R.derive_stance(80.0, 100.0)[0] == "trim"


def test_capture_stores_driver_values_and_the_watched_driver(db_engine):
    from app.engines.examined_conviction import record_examined_conviction, list_examined_convictions
    r = record_examined_conviction("u1", "ACME", stance_action="hold", reason="units hold up",
                                   user_driver_values={"revenue_growth": 0.14}, repriced_value=104.2,
                                   revisit_driver_id="revenue_growth", revisit_metric="driver:revenue_growth",
                                   revisit_comparator="<", revisit_threshold=0.08)
    assert r["ok"]
    rows = list_examined_convictions("u1", "ACME")["convictions"]
    row = rows[0]
    assert row["user_driver_values"] == {"revenue_growth": 0.14} and row["repriced_value"] == pytest.approx(104.2)
    assert row["revisit_driver_id"] == "revenue_growth" and row["revisit_comparator"] == "<" and row["revisit_threshold"] == pytest.approx(0.08)


def test_driver_print_fires_only_when_the_threshold_is_crossed_and_once(db_engine):
    from app.engines.examined_conviction import record_examined_conviction
    from app.engines.triage import driver_prints
    record_examined_conviction("u1", "ACME", stance_action="hold", reason="r", revisit_driver_id="revenue_growth",
                               revisit_metric="driver:revenue_growth", revisit_comparator="<", revisit_threshold=0.08)
    with db_engine.connect() as c:
        c.execute(text("UPDATE examined_conviction SET created_at = '2026-01-01'"))
        c.commit()
        cards, check = driver_prints(c, "u1")
        assert cards == [] and check["ran"] and "1 watched" in check["detail"]          # 0.12 is not below 0.08
        c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                       "VALUES ('ACME', 'us', 'revenue_growth', '2026-03-31', 'quarterly', 0.05, 'pct', 'press_release', 'acc', 'grew 5%')"))
        c.commit()
        cards, _ = driver_prints(c, "u1")
        assert len(cards) == 1 and cards[0]["kind"] == "driver_print" and "printed +5.0% against your < +8.0%" in cards[0]["headline"]
        assert cards[0]["detail"]["quote"] == "grew 5%"
        again, _ = driver_prints(c, "u1")
        assert again == []                                                                # resolved, fires once
        assert c.execute(text("SELECT resolved_outcome FROM examined_conviction")).scalar() == "condition_fired"


def test_record_scores_authored_values_against_what_printed(db_engine):
    from app.engines.examined_conviction import record_examined_conviction
    from app.engines.decision_record import driver_scores
    record_examined_conviction("u1", "ACME", stance_action="add", reason="r", user_driver_values={"revenue_growth": 0.14, "operating_margin": 0.22},
                               repriced_value=110.0)
    with db_engine.connect() as c:
        c.execute(text("UPDATE examined_conviction SET created_at = '2026-01-01'")); c.commit()
        assert driver_scores(c, "u1", "ACME")[0]["drivers"][0]["printed"] is None       # nothing printed since
        c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                       "VALUES ('ACME', 'us', 'revenue_growth', '2026-03-31', 'quarterly', 0.09, 'pct', 'xbrl', 'r', 'q')")); c.commit()
        rec = driver_scores(c, "u1", "ACME")
    d = {x["driver_id"]: x for x in rec[0]["drivers"]}
    assert d["revenue_growth"]["authored"] == 0.14 and d["revenue_growth"]["printed"] == pytest.approx(0.09)
    assert d["revenue_growth"]["delta"] == pytest.approx(-0.05) and d["operating_margin"]["printed"] is None
    assert rec[0]["repriced_value"] == 110.0 and rec[0]["stance_action"] == "add"


def test_the_read_carries_the_users_position(db_engine):
    from app.engines.drivers.consultation import _position
    with db_engine.begin() as c:
        cols = [r[1] for r in c.execute(text("PRAGMA table_info(portfolio_positions)")).fetchall()]
        assert {"user_id", "symbol", "qty", "avg_cost", "mkt_value"} <= set(cols)
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_value) VALUES ('u1', 'a', 'ACME', 10, 90, 1000)"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_value) VALUES ('u1', 'a', 'OTHER', 5, 10, 3000)"))
    with db_engine.connect() as c:
        p = _position(c, "u1", "ACME")
        assert p["qty"] == 10 and p["weight_pct"] == pytest.approx(25.0) and p["unrealized_pnl_pct"] == pytest.approx(11.11, abs=0.01)
        assert _position(c, "u1", "NOPE") is None


def test_a_revisit_relative_to_the_bar_fires_against_what_the_price_needed_that_day(db_engine):
    """Register item 58: the print is measured against the bar recorded on the
    day it printed, not against a number typed weeks earlier."""
    from app.engines.examined_conviction import record_examined_conviction, list_examined_convictions
    from app.engines.triage import driver_prints
    r = record_examined_conviction("u1", "ACME", stance_action="hold", reason="r", revisit_driver_id="revenue_growth",
                                   revisit_metric="driver:revenue_growth", revisit_comparator="<", revisit_threshold=0.0,
                                   revisit_relative_to_bar=True)
    assert r["ok"]
    with db_engine.connect() as c:
        c.execute(text("UPDATE examined_conviction SET created_at = '2026-01-01'"))
        # The ledger: the bar stood at 8% in February and 6% in April.
        for day, bar in (("2026-02-10", 0.08), ("2026-04-10", 0.06)):
            c.execute(text("INSERT INTO driver_read_ledger (symbol, region, read_at, driver_id, price_needs, digest, outcome) "
                           "VALUES ('ACME', 'us', :d, 'revenue_growth', :p, :dg, 'pending')"), {"d": day, "p": bar, "dg": f"d{day}"})
        c.commit()
        cards, check = driver_prints(c, "u1")
        assert cards == [] and "1 watched" in check["detail"]                    # nothing printed since the capture
        # A print of 7% for the quarter to March: below the 8% bar that stood on that day (the April bar does not apply).
        c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                       "VALUES ('ACME', 'us', 'revenue_growth', '2026-03-31', 'quarterly', 0.07, 'pct', 'press_release', 'acc', 'grew 7%')"))
        c.commit()
        cards, _ = driver_prints(c, "u1")
        assert len(cards) == 1
        assert cards[0]["headline"] == "revenue growth printed +7.0% against the bar of +8.0% the price needed on 2026-02-10 at 2026-03-31"
        assert cards[0]["detail"]["relative_to_bar"] is True and cards[0]["detail"]["threshold"] == pytest.approx(0.08)
    row = list_examined_convictions("u1", "ACME")["convictions"][0]
    assert row["resolved_outcome"] == "condition_fired"


def test_a_relative_revisit_does_not_fire_when_the_print_clears_the_bar_of_its_day(db_engine):
    from app.engines.examined_conviction import record_examined_conviction
    from app.engines.triage import driver_prints
    record_examined_conviction("u1", "ACME", stance_action="hold", reason="r", revisit_driver_id="revenue_growth",
                               revisit_metric="driver:revenue_growth", revisit_comparator="<", revisit_threshold=0.0,
                               revisit_relative_to_bar=True)
    with db_engine.connect() as c:
        c.execute(text("UPDATE examined_conviction SET created_at = '2026-01-01'"))
        c.execute(text("INSERT INTO driver_read_ledger (symbol, region, read_at, driver_id, price_needs, digest, outcome) "
                       "VALUES ('ACME', 'us', '2026-02-10', 'revenue_growth', 0.06, 'dx', 'pending')"))
        c.execute(text("INSERT INTO driver_kpi_observations (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote) "
                       "VALUES ('ACME', 'us', 'revenue_growth', '2026-03-31', 'quarterly', 0.07, 'pct', 'press_release', 'acc', 'grew 7%')"))
        c.commit()
        cards, _ = driver_prints(c, "u1")
        assert cards == []                                                         # 7% clears a 6% bar; a fixed 0.0 would never have fired either
