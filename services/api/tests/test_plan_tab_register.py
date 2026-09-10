"""Register items 35, 37 and 38 (Plan tab review, 2026-09-07): the snapshot
names what it left out, the overlay speaks in the customer's voice, and the
Sharpe note says which rate it used for a non-euro book."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.lab import backtest as BT
from app.engines.lab import overlay as OV


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.transition.plan.get_engine", lambda: eng, raising=False)
    return eng


def test_snapshot_names_unpriced_holdings_instead_of_dropping_them_silently(db_engine):
    from app.engines.transition import plan as P
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS portfolio_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, account_id TEXT, symbol TEXT, qty REAL, avg_cost REAL, mkt_price REAL, mkt_value REAL, currency TEXT)"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency) VALUES ('u', 'a', 'NVDA', 10, 100, 230, 2300, 'USD')"))
        c.execute(text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency) VALUES ('u', 'a', 'RYCEY', 50, 3, NULL, NULL, 'USD')"))
    snap = P.build_position_snapshot("u")
    assert snap["ok"] and snap["total_value"] == 2300 and snap["holding_count"] == 1
    assert snap["unpriced"] == [{"symbol": "RYCEY", "quantity": 50.0}]


def test_overlay_headline_has_no_ledger_vocabulary():
    status = OV.describe_overlay()["status"] if hasattr(OV, "describe_overlay") else None
    src = open(OV.__file__).read()
    i = src.index('"headline": (')
    block = src[i:i + 400].lower()
    for w in ("the fund", "admitted", "dose is"):
        assert w not in block, w
    assert "optional" in block


def test_sharpe_note_names_the_rate_for_a_dollar_book():
    notes_usd = BT._notes("ok", 120, {"label": "Cash", "first_month": "2016-01"}, [], {}, book_currency="USD")
    notes_eur = BT._notes("ok", 120, {"label": "Cash", "first_month": "2016-01"}, [], {}, book_currency="EUR")
    usd = next(n for n in notes_usd if n.startswith("Sharpe"))
    eur = next(n for n in notes_eur if n.startswith("Sharpe"))
    assert "USD book" in usd and "not computed" in usd and "euro overnight" in usd
    assert "book" not in eur and "euro overnight" in eur
