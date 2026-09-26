"""The read ledger: appended per priced driver on a read, idempotent per day,
digest over the claim, scored by the next print, backfillable from the
persisted values."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import read_ledger as RL


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


TABLE = {"drivers": {
    "data_center_revenue_growth": {"label": "Data Center revenue", "unit": "pct", "kind": "growth",
        "reported": {"value": 1.17, "period_end": "2026-07-26", "n_observations": 8, "source": "press_release"}, "trend": {"path": [0.40, 0.3]}, "price_implied": {"value": 0.24}},
    "gaming_revenue_growth": {"label": "Gaming revenue", "unit": "pct", "kind": "growth",
        "reported": {"value": 0.41, "period_end": "2026-07-26", "n_observations": 6, "source": "press_release"}, "trend": {"path": [0.40]}, "price_implied": {"value": None}},
}}


def test_record_is_per_priced_driver_idempotent_and_sealed(db_engine):
    with db_engine.connect() as c:
        assert RL.record_reads(c, "NVDA", 12, TABLE, 230.36, read_at="2026-09-11") == 1        # gaming has no price claim
        assert RL.record_reads(c, "NVDA", 12, TABLE, 230.36, read_at="2026-09-11") == 0        # same day: no second row
        row = c.execute(text("SELECT price_needs, trend, last_print, last_print_period, spot, digest, outcome FROM driver_read_ledger")).fetchone()
    assert row[0] == 0.24 and row[1] == 0.40 and row[2] == 1.17 and row[3] == "2026-07-26" and row[4] == 230.36 and row[6] == "pending"
    assert row[5] == RL.digest_of("NVDA", "2026-09-11", "data_center_revenue_growth", 0.24, 0.40, 1.17, "2026-07-26", 230.36, 12)


def test_the_next_print_scores_the_read(db_engine, monkeypatch):
    with db_engine.connect() as c:
        RL.record_reads(c, "NVDA", 12, TABLE, 230.36, read_at="2026-09-11")
        # No print after the one the read saw: still pending.
        monkeypatch.setattr("app.engines.drivers.values.observations", lambda s, conn, r="us": {
            "data_center_revenue_growth": [{"period_end": "2026-07-26", "value": 1.17, "source": "press_release", "cadence": "quarterly", "dated_at": "2026-08-20"}]})
        assert RL.score_reads(c, "NVDA") == 0
        # The October quarter prints +31%: above the +24% the price needed.
        monkeypatch.setattr("app.engines.drivers.values.observations", lambda s, conn, r="us": {
            "data_center_revenue_growth": [
                {"period_end": "2026-07-26", "value": 1.17, "source": "press_release", "cadence": "quarterly", "dated_at": "2026-08-20"},
                {"period_end": "2026-10-25", "value": 0.31, "source": "press_release", "cadence": "quarterly", "dated_at": "2026-11-18"},
                {"period_end": "2027-01-24", "value": 0.10, "source": "press_release", "cadence": "quarterly", "dated_at": "2027-02-20"}]})
        assert RL.score_reads(c, "NVDA") == 1
        row = c.execute(text("SELECT next_print, next_print_period, outcome FROM driver_read_ledger")).fetchone()
    assert row[0] == 0.31 and row[1] == "2026-10-25" and row[2] == "above"       # the first print after, not the latest
    out = RL.public_reads("us", include_drafts=True)                       # this fixture stores no structure
    assert out["ok"] and out["counts"]["above"] == 1 and out["counts"]["pending"] == 0
    assert out["rows"][0]["digest"] and len(out["rows"][0]["digest"]) == 16
    assert "not a stock price, not a verdict" in out["rule"]["score"]


def test_forward_read_refuses_a_print_that_was_public_before_the_read(db_engine, monkeypatch):
    with db_engine.connect() as c:
        RL.record_reads(c, "NVDA", 12, TABLE, 230.36, read_at="2026-09-11")
        monkeypatch.setattr("app.engines.drivers.values.observations", lambda s, conn, r="us": {
            "data_center_revenue_growth": [
                {"period_end": "2026-10-25", "value": 0.31, "source": "press_release", "cadence": "quarterly", "dated_at": "2026-09-01"},
            ]})
        assert RL.score_reads(c, "NVDA") == 0
        row = c.execute(text("SELECT outcome, next_print FROM driver_read_ledger")).fetchone()
    assert tuple(row) == ("pending", None)


def test_backfill_from_persisted_values(db_engine):
    import json
    with db_engine.begin() as c:
        for src, h, v, b in (("reported", 0, 1.17, {"period_end": "2026-07-26", "n_observations": 8, "source": "press_release"}), ("trend", 1, 0.40, {}), ("price_implied", 1, 0.24, {})):
            c.execute(text("INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of) VALUES ('NVDA','us',12,'data_center_revenue_growth',:s,:h,:v,:b,'2026-09-10')"),
                      {"s": src, "h": h, "v": v, "b": json.dumps(b)})
        c.execute(text("INSERT INTO driver_values (symbol, region, model_version, driver_id, source, horizon_idx, value, basis_json, as_of) VALUES ('NVDA','us',12,'__context__','context',0,230.36,'{}','2026-09-10')"))
    with db_engine.connect() as c:
        out = RL.backfill_from_values(c)
        row = c.execute(text("SELECT read_at, price_needs, trend, last_print, spot, structure_version, claim_mode FROM driver_read_ledger")).fetchone()
    assert out == {"ok": True, "recorded": {"NVDA": 1}}
    assert tuple(row) == ("2026-09-10", 0.24, 0.40, 1.17, 230.36, 12, "historical_replay")


def test_the_public_ledger_publishes_active_names_and_the_top_driver_by_default(db_engine):
    from app.engines.drivers.store import store_structure
    from tests.test_driver_values import _total
    with db_engine.connect() as c:
        store_structure(c, "NVDA", "us", _total(), status="active", identity={"ok": True}, authored_by="t")
        store_structure(c, "DRFT", "us", _total(), status="draft", identity={"ok": True}, authored_by="t")
        RL.record_reads(c, "NVDA", 12, TABLE, 230.0, read_at="2026-09-11")
        RL.record_reads(c, "DRFT", 1, TABLE, 50.0, read_at="2026-09-11")
        c.execute(text("INSERT INTO driver_read_ledger (symbol, region, read_at, structure_version, driver_id, driver_label, unit, price_needs, trend, spot, digest, outcome) "
                       "VALUES ('NVDA', 'us', '2026-09-11', 12, 'gaming_revenue_growth', 'Gaming revenue growth', 'pct', 0.9, 0.4, 230, 'g', 'pending')"))
        c.execute(text("INSERT INTO driver_sensitivities (symbol, region, model_version, driver_id, shock_size, shock_basis, price_up, price_down) "
                       "VALUES ('NVDA', 'us', 12, 'data_center_revenue_growth', 0.05, 'x', 498, 261), ('NVDA', 'us', 12, 'gaming_revenue_growth', 0.05, 'x', 371, 351)"))
        c.commit()
    out = RL.public_reads("us")
    assert out["scope"] == {"active_only": True, "all_drivers": False}
    assert [(r["symbol"], r["driver_id"]) for r in out["rows"]] == [("NVDA", "data_center_revenue_growth")]
    assert out["rows"][0]["driver_label"] == "Data Center revenue" and out["counts"]["names"] == 1
    every = RL.public_reads("us", all_drivers=True)
    assert sorted(r["driver_id"] for r in every["rows"]) == ["data_center_revenue_growth", "gaming_revenue_growth"]
    assert all(r["symbol"] == "NVDA" for r in every["rows"])
