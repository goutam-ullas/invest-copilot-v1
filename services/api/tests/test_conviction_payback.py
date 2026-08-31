"""The record, paid back.

"What do I do with this journal?" was the objection that sank the previous
north star. This is the answer, so what matters is that the block says
something the user did not already know — what has CHANGED about the reasons
they gave — and that it never oversteps into telling them they were right.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import conviction_payback as CP


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    run_migrations(engine=eng)
    c = eng.connect()
    yield c
    c.close()


def _prior(conn, ctx, action="hold", reason="datacenter growth holds"):
    conn.execute(text("""
        INSERT INTO examined_conviction
          (user_id, symbol, region, stance_action, reason, trigger_provenance,
           source_artifact, context_json, created_at)
        VALUES ('u1', 'NVDA', 'us', :a, :r, 'pull', 'stance', :c, '2026-05-01 09:00:00')
    """), {"a": action, "r": reason, "c": json.dumps(ctx)})


def _wire(monkeypatch, drivers, now_cagr):
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: {"ok": True, "spot": 217.55})
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: {"ok": True, "drivers": drivers})
    monkeypatch.setattr("app.engines.expectations.expectations_card.build_card",
                        lambda s, region="us", conn=None: {"prior_point": {"implied_5y_cagr": now_cagr}})


def test_it_names_which_of_THEIR_reasons_is_under_pressure(conn, monkeypatch):
    # The whole point. Restating their own sentence back at them is the
    # journaling trap with better typography.
    _prior(conn, {"reason_ids": ["drv:datacenter growth", "drv:CUDA moat"],
                  "required_5y_cagr": 0.310, "spot": 132.0})
    _wire(monkeypatch, [
        {"name": "datacenter growth", "direction": "down"},
        {"name": "CUDA moat", "direction": "up"},
    ], now_cagr=0.221)
    out = CP.build(conn, "u1", "NVDA")
    assert out["ok"] is True
    assert out["reasons_under_pressure"] == ["datacenter growth"]


def test_it_says_how_far_the_BAR_moved(conn, monkeypatch):
    # The same view is a different bet when the price requires nine points less
    # growth than it did.
    _prior(conn, {"reason_ids": [], "required_5y_cagr": 0.310})
    _wire(monkeypatch, [], now_cagr=0.221)
    out = CP.build(conn, "u1", "NVDA")
    assert out["then_required_cagr"] == 0.310
    assert out["now_required_cagr"] == 0.221
    assert out["bar_moved_pp"] == pytest.approx(-8.9, abs=0.05)


def test_no_context_still_returns_the_prior_without_inventing_a_THEN(conn, monkeypatch):
    # Convictions recorded before the context column existed. The block must
    # degrade to "here is what you said" rather than fabricate a comparison.
    _prior(conn, {})
    _wire(monkeypatch, [], now_cagr=0.221)
    out = CP.build(conn, "u1", "NVDA")
    assert out["ok"] is True
    assert out["then_required_cagr"] is None
    assert out["bar_moved_pp"] is None
    assert out["prior"]["reason"] == "datacenter growth holds"


def test_it_never_says_whether_they_were_RIGHT(conn, monkeypatch):
    """That needs an outcome, and asserting it early is how a record stops
    being trusted."""
    _prior(conn, {"reason_ids": ["drv:datacenter growth"], "required_5y_cagr": 0.31})
    _wire(monkeypatch, [{"name": "datacenter growth", "direction": "down"}], now_cagr=0.221)
    out = CP.build(conn, "u1", "NVDA")
    assert out["verdict_on_the_call"] is None


def test_a_reason_that_is_still_fine_is_not_flagged(conn, monkeypatch):
    _prior(conn, {"reason_ids": ["drv:CUDA moat"], "required_5y_cagr": 0.31})
    _wire(monkeypatch, [{"name": "CUDA moat", "direction": "up"}], now_cagr=0.30)
    assert CP.build(conn, "u1", "NVDA")["reasons_under_pressure"] == []


def test_free_text_reasons_are_never_guessed_at(conn, monkeypatch):
    # Matching prose back to a driver is guesswork; only the ids are exact, and
    # a wrong "this reason is under pressure" is worse than none.
    _prior(conn, {"required_5y_cagr": 0.31}, reason="I just like the company")
    _wire(monkeypatch, [{"name": "datacenter growth", "direction": "down"}], now_cagr=0.221)
    assert CP.build(conn, "u1", "NVDA")["reasons_under_pressure"] == []


def test_no_prior_conviction_is_an_absence_not_an_empty_block(conn, monkeypatch):
    _wire(monkeypatch, [], now_cagr=0.221)
    out = CP.build(conn, "u1", "NVDA")
    assert out["ok"] is False and out["reason"] == "no_prior_conviction"


def test_the_most_recent_conviction_wins(conn, monkeypatch):
    _prior(conn, {"required_5y_cagr": 0.31}, action="hold")
    conn.execute(text("""
        INSERT INTO examined_conviction
          (user_id, symbol, region, stance_action, reason, trigger_provenance,
           source_artifact, context_json, created_at)
        VALUES ('u1','NVDA','us','trim','margins break','pull','stance','{}',
                '2026-08-01 09:00:00')
    """))
    _wire(monkeypatch, [], now_cagr=0.221)
    assert CP.build(conn, "u1", "NVDA")["prior"]["action"] == "trim"


def test_the_capture_context_ACTUALLY_reaches_the_row(tmp_path, monkeypatch):
    """The link the payback block depends on.

    If the context never lands, `build` degrades to restating the user's own
    sentence back at them — which is the journaling trap the block exists to
    escape, and it fails silently: everything still renders, just emptier.
    """
    from sqlalchemy import create_engine
    from app.engines import examined_conviction as EC

    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    run_migrations(engine=eng)
    monkeypatch.setattr(EC, "get_engine", lambda: eng)

    res = EC.record_examined_conviction(
        "u1", "NVDA", stance_action="hold", reason="datacenter growth holds",
        context={"reason_ids": ["drv:datacenter growth"],
                 "required_5y_cagr": 0.31, "spot": 132.0})
    assert res.get("ok") is True

    with eng.connect() as c:
        got = CP.latest(c, "u1", "NVDA")
        assert got["context"]["required_5y_cagr"] == 0.31
        assert got["context"]["reason_ids"] == ["drv:datacenter growth"]


def test_a_conviction_is_still_recorded_when_the_context_cannot_be(tmp_path, monkeypatch):
    """The call matters more than the context that explains it later."""
    from sqlalchemy import create_engine, text as _t
    from app.engines import examined_conviction as EC

    eng = create_engine(f"sqlite:///{tmp_path}/t2.db")
    run_migrations(engine=eng)
    with eng.connect() as c:
        c.execute(_t("ALTER TABLE examined_conviction RENAME COLUMN context_json TO gone"))
        c.commit()
    monkeypatch.setattr(EC, "get_engine", lambda: eng)

    res = EC.record_examined_conviction(
        "u1", "NVDA", stance_action="hold", reason="because",
        context={"required_5y_cagr": 0.31})
    assert res.get("ok") is True
    with eng.connect() as c:
        n = c.execute(_t("SELECT count(*) FROM examined_conviction")).scalar()
    assert n == 1


def test_the_payback_block_works_at_the_PORTFOLIO_altitude(conn):
    """"In May you set equity at 60% because…" is the same shape of sentence as
    "in May you held NVDA because…", and deserves the same surface. Before the
    union it had none."""
    import json as _json
    conn.execute(text("""
        INSERT INTO transition_ips (plan_id, user_id, version, target_json,
            rationale, drift_band_pct, review_cadence, revisit_json, created_at)
        VALUES (1, 'u1', 1, :tg, '60/40 suits my horizon', 5.0, 'annual', :rv,
                '2026-05-01 09:00:00')
    """), {"tg": _json.dumps({"weights": {"equity": 0.6}}),
           "rv": _json.dumps(["equity above 70%"])})
    out = CP.build(conn, "u1", "portfolio")
    assert out["ok"] is True
    assert out["altitude"] == "portfolio"
    assert out["prior"]["reason"] == "60/40 suits my horizon"
    assert out["prior"]["revisit_condition"] == "equity above 70%"


def test_the_portfolio_payback_invents_no_per_symbol_numbers(conn):
    # A policy has no required CAGR. Filling those fields to keep the shape
    # uniform would put a fabricated comparison on screen.
    import json as _json
    conn.execute(text("""
        INSERT INTO transition_ips (plan_id, user_id, version, target_json,
            rationale, created_at)
        VALUES (1, 'u1', 1, '{}', 'because', '2026-05-01 09:00:00')
    """))
    out = CP.build(conn, "u1", "portfolio")
    assert out["then_required_cagr"] is None
    assert out["bar_moved_pp"] is None
    assert out["verdict_on_the_call"] is None


def test_a_holding_payback_still_carries_its_altitude(conn, monkeypatch):
    _prior(conn, {"required_5y_cagr": 0.31})
    _wire(monkeypatch, [], now_cagr=0.221)
    assert CP.build(conn, "u1", "NVDA")["altitude"] == "holding"
