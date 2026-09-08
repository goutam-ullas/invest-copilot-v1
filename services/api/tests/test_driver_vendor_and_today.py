"""Tier 4 vendor claims recorded with a source, and a fired watch condition
raising a Today card on a held name."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import vendor_claims as VC
from app.engines.drivers import watches as W


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def test_a_vendor_claim_needs_a_source_and_types_as_a_labelled_estimate(db_engine):
    from app.engines.expectations import claim_typer as CT
    with db_engine.connect() as c:
        assert VC.record(c, "NVDA", vendor="Synergy", kind="risk", title="Capacity outpaces demand", body="", source_url="not a url", dated="2026-09-01", recorded_by="u")["ok"] is False
        assert VC.record(c, "NVDA", vendor="Synergy", kind="verdict", title="x", body="", source_url="https://synergy/x", dated=None, recorded_by="u")["ok"] is False
        assert VC.record(c, "NVDA", vendor="Synergy Research", kind="risk", title="Hyperscale capacity additions ahead of demand", body="Vendor estimate of 2027 capacity.",
                         source_url="https://synergy/x", dated="2026-09-01", recorded_by="u")["ok"] is True
        claims = CT._type_vendor("NVDA", "us", c)
    assert len(claims) == 1 and claims[0]["source"] == "vendor" and claims[0]["tier"] == "C" and claims[0]["polarity"] == "negative"
    assert claims[0]["claim_text"].startswith("Synergy Research (estimate, 2026-09-01): Hyperscale capacity additions ahead of demand.")
    assert claims[0]["claim_json"]["estimate"] is True


def test_a_fired_condition_on_a_held_name_is_a_today_card(db_engine, monkeypatch):
    from app.engines import triage as T
    from datetime import date
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS portfolio_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, account_id TEXT, symbol TEXT, qty REAL, avg_cost REAL, mkt_value REAL)"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_value) VALUES ('u1', 'a', 'NVDA', 1, 1, 1)"))
    with db_engine.connect() as c:
        W.seed(c)
        this = date.today().strftime("%Y-%m")
        last = W._shift_period(this, -12)
        for period, v in ((last, 3.0), (this, 1.5)):
            W.record_print(c, "gpu_rental_h100_hourly", period, v, source_ref="https://index/x", recorded_by="t")
        cards, check = T.watch_fires(c, "u1")
    assert check["ran"] and len(cards) == 1
    card = cards[0]
    assert card["kind"] == "watch_fired" and card["symbol"] == "NVDA" and "GPU rental rates" in card["headline"]
    assert card["detail"]["last_print"]["period"] == this and card["detail"]["what"].startswith("-50.0% year on year")
