"""The price-trigger gate, made live.

The gate — a price-driven decision counts as considered only when it is a
reasoned hold or add — was already written into the ACC accounting and the
eval's ceiling brake. It had never once fired, because both conditions test
`trigger_provenance = 'price'` and nothing in the product had ever written
that value.

A guard conditioned on a value nothing sets is not a weak guard, it is a
decorative one, and it had been quietly reporting that no price-driven
decisions were being made because none could be detected. These tests exist so
it cannot go back to being decorative.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import trigger
from app.migrations.runner import run_migrations


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(trigger, "get_engine", lambda: eng)
    return eng


def _prices(eng, symbol, closes):
    """`closes` newest-last, one per session ending today."""
    with eng.connect() as c:
        for i, close in enumerate(reversed(closes)):
            d = (date.today() - timedelta(days=i)).isoformat()
            c.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES (:s,'us',:t,:c)"
            ), {"s": symbol, "t": d, "c": close})
        c.commit()


def _conviction(eng, symbol, reason, days_ago=60, action="hold"):
    when = (date.today() - timedelta(days=days_ago)).isoformat()
    with eng.connect() as c:
        c.execute(text("""
            INSERT INTO examined_conviction
              (user_id, symbol, region, stance, stance_action, conviction, reason,
               revisit_condition, trigger_provenance, created_at)
            VALUES ('u1',:s,'us',:a,:a,70,:r,'if margins break','pull',:t)
        """), {"s": symbol, "a": action, "r": reason, "t": when})
        c.commit()


# --- Detection ----------------------------------------------------------------

def test_a_material_fall_is_detected(db):
    _prices(db, "ACME", [100.0, 98.0, 95.0, 88.0, 82.0])
    move = trigger.recent_move("ACME")
    assert move["material"] is True
    assert move["direction"] == "down"
    assert move["change"] == pytest.approx(-0.18)


def test_a_small_move_is_not_material(db):
    _prices(db, "ACME", [100.0, 100.5, 101.0, 102.0])
    assert trigger.recent_move("ACME")["material"] is False


def test_a_material_rise_counts_too(db):
    """The gate is about decisions taken because the price moved, and euphoria
    drives as many of those as panic."""
    _prices(db, "ACME", [100.0, 108.0, 115.0, 122.0])
    move = trigger.recent_move("ACME")
    assert move["material"] is True and move["direction"] == "up"


def test_too_little_history_is_unknown_not_calm(db):
    """No data is not evidence that nothing happened."""
    _prices(db, "ACME", [100.0])
    assert trigger.recent_move("ACME") is None
    assert trigger.recent_move("NEVERSEEN") is None


def test_stale_closes_are_reported_but_never_trigger(db):
    """Production refreshes per-symbol unevenly — one holding priced to
    yesterday, another three weeks ago. A 20% move measured off month-old
    closes is real history and a bad reason to interrupt somebody today."""
    with db.connect() as c:
        for i, close in enumerate([100.0, 92.0, 80.0]):
            d = (date.today() - timedelta(days=40 - i)).isoformat()
            c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) "
                           "VALUES ('OLD','us',:t,:c)"), {"t": d, "c": close})
        c.commit()
    move = trigger.recent_move("OLD")
    assert move is not None                    # the history exists and is reported
    assert move["stale"] is True
    assert move["as_of_age_days"] > trigger.MAX_STALENESS_DAYS
    assert move["large_but_stale"] is True
    assert move["material"] is False           # but it is not a live trigger
    assert trigger.provenance_for("OLD") == "pull"


def test_a_symbol_with_old_rows_is_not_reported_as_having_no_history(db):
    """The bug this pins, found in production: filtering closes by a wall-clock
    window discarded every holding whose refresh had fallen behind, and reported
    "no usable price history" for symbols with four thousand rows on file."""
    with db.connect() as c:
        for i, close in enumerate([50.0, 51.0]):
            d = (date.today() - timedelta(days=60 - i)).isoformat()
            c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) "
                           "VALUES ('LAGGY','us',:t,:c)"), {"t": d, "c": close})
        c.commit()
    assert trigger.recent_move("LAGGY") is not None


def test_fresh_closes_are_not_stale(db):
    _prices(db, "ACME", [100.0, 90.0, 82.0])
    move = trigger.recent_move("ACME")
    assert move["stale"] is False
    assert move["material"] is True


# --- Provenance ---------------------------------------------------------------

def test_provenance_is_price_after_a_material_move(db):
    _prices(db, "ACME", [100.0, 90.0, 84.0])
    assert trigger.provenance_for("ACME") == "price"


def test_provenance_is_pull_when_nothing_moved(db):
    _prices(db, "ACME", [100.0, 100.4, 99.8])
    assert trigger.provenance_for("ACME") == "pull"


def test_the_route_measures_provenance_rather_than_trusting_the_caller(db):
    """A client that declares its own provenance will declare the flattering
    one, and the gate is only worth having if it cannot be talked out of
    firing."""
    from app.routes import engines as engines_route
    _prices(db, "ACME", [100.0, 88.0, 80.0])
    # The caller insists this was a considered pull; the price series disagrees.
    assert engines_route._measured_provenance("ACME", "pull") == "price"


def test_an_unmeasurable_symbol_falls_back_to_what_was_declared(db):
    from app.routes import engines as engines_route
    assert engines_route._measured_provenance("NOPRICES", "pull") == "pull"


# --- Confrontation ------------------------------------------------------------

def test_it_quotes_your_own_previous_reason_back_to_you(db):
    _prices(db, "ACME", [100.0, 90.0, 82.0])
    _conviction(db, "ACME", "I can live through a 30% fall without selling.")
    ctx = trigger.price_trigger_context("u1", "ACME")
    assert ctx["price_triggered"] is True
    assert "I can live through a 30% fall without selling." in ctx["prompt"]
    assert "Does that reason still hold?" in ctx["prompt"]


def test_with_no_prior_view_it_asks_for_one_before_acting(db):
    _prices(db, "ACME", [100.0, 90.0, 82.0])
    ctx = trigger.price_trigger_context("u1", "ACME")
    assert ctx["price_triggered"] is True
    assert "have not written down" in ctx["prompt"]


def test_no_material_move_means_no_prompt_and_no_gate(db):
    _prices(db, "ACME", [100.0, 100.2, 100.1])
    _conviction(db, "ACME", "steady as she goes")
    ctx = trigger.price_trigger_context("u1", "ACME")
    assert ctx["price_triggered"] is False
    assert ctx["prompt"] is None
    assert ctx["gate"] is None
    assert ctx["provenance"] == "pull"


def test_the_gate_is_explained_when_it_applies(db):
    _prices(db, "ACME", [100.0, 85.0])
    ctx = trigger.price_trigger_context("u1", "ACME")
    assert "reasoned hold or add" in ctx["gate"]


def test_unknown_price_history_is_reported_as_unknown(db):
    ctx = trigger.price_trigger_context("u1", "NOPRICES")
    assert ctx["ok"] is True
    assert ctx["move_known"] is False
    assert ctx["price_triggered"] is False


def test_a_blank_symbol_is_refused(db):
    assert trigger.price_trigger_context("u1", " ")["error"] == "no_symbol"


def test_it_never_raises(monkeypatch):
    monkeypatch.setattr(trigger, "get_engine",
                        lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert trigger.recent_move("ACME") is None
    assert trigger.price_trigger_context("u1", "ACME")["ok"] is True


def test_it_does_not_read_as_a_recommendation(db):
    _prices(db, "ACME", [100.0, 85.0])
    _conviction(db, "ACME", "I hold this for the long run.")
    assert_no_recommendation(trigger.price_trigger_context("u1", "ACME"))
