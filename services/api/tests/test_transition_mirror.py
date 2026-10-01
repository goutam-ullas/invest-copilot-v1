"""The mirror — an honest bookkeeper of the user's own decisions.

This is the easiest place in the product to do real harm, because the obvious
implementation is a percentage. "You have been right 100% of the time", off
three decisions, is precisely the overconfidence the product exists to work
against — and worse than showing nothing, because it carries Dawo's authority.

Two properties, both pinned here:

    A rate is refused below the sample that could support one.
    An unresolved decision is not a wrong one.
"""

from __future__ import annotations

from datetime import date, timedelta
import json

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import mirror
from app.migrations.runner import run_migrations


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'m.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(mirror, "get_engine", lambda: eng)
    return eng


def _add(eng, *, symbol, outcome=None, revisit_by=None, days_ago=10,
         action="hold", reason="because", conviction=70):
    when = (date.today() - timedelta(days=days_ago)).isoformat()
    with eng.connect() as c:
        c.execute(text("""
            INSERT INTO examined_conviction
              (user_id, symbol, region, stance, stance_action, conviction, reason,
               revisit_condition, revisit_by, trigger_provenance,
               resolved_outcome, resolved_at, created_at)
            VALUES (:u, :s, 'us', :st, :a, :cv, :r, :rc, :rb, 'pull', :ro, :ra, :ct)
        """), {
            "u": "u1", "s": symbol, "st": action, "a": action, "cv": conviction,
            "r": reason, "rc": "if margins break", "rb": revisit_by,
            "ro": outcome, "ra": when if outcome else None, "ct": when,
        })
        c.commit()


# --- The rate floor -----------------------------------------------------------

def test_a_perfect_record_of_three_shows_no_rate(db):
    """The exact failure this file exists for: three-for-three is 100%, and
    printing that would be the most confident thing on the screen and the least
    supported."""
    for sym in ("AAA", "BBB", "CCC"):
        _add(db, symbol=sym, outcome="correct")
    track = mirror.decision_record("u1")["track_record"]
    assert track["resolved"] == 3
    assert track["held"] == 3
    assert track["enough_to_rate"] is False
    assert track["held_rate"] is None
    assert "about luck" in track["note"]


def test_a_rate_appears_once_the_sample_supports_one(db):
    for i in range(mirror.MIN_RESOLVED_FOR_RATE):
        _add(db, symbol=f"S{i}", outcome="correct" if i < 7 else "incorrect")
    track = mirror.decision_record("u1")["track_record"]
    assert track["enough_to_rate"] is True
    assert track["held_rate"] == pytest.approx(0.7)


def test_the_floor_counts_resolved_decisions_not_all_of_them(db):
    """Fifty open positions and two resolved is not a track record."""
    for i in range(50):
        _add(db, symbol=f"O{i}")
    for i in range(2):
        _add(db, symbol=f"R{i}", outcome="correct")
    record = mirror.decision_record("u1")
    assert record["total"] == 52
    assert record["track_record"]["enough_to_rate"] is False


# --- Unresolved is its own state ----------------------------------------------

def test_an_unresolved_decision_is_not_counted_as_wrong(db):
    """Folding open decisions into the denominator would make the record lie in
    the flattering direction for anyone who simply stopped looking."""
    for i in range(mirror.MIN_RESOLVED_FOR_RATE):
        _add(db, symbol=f"S{i}", outcome="correct")
    for i in range(20):
        _add(db, symbol=f"OPEN{i}")
    track = mirror.decision_record("u1")["track_record"]
    assert track["resolved"] == mirror.MIN_RESOLVED_FOR_RATE
    assert track["held_rate"] == pytest.approx(1.0)   # of what actually resolved


def test_open_and_due_are_distinguished(db):
    past = (date.today() - timedelta(days=3)).isoformat()
    future = (date.today() + timedelta(days=30)).isoformat()
    _add(db, symbol="DUE", revisit_by=past)
    _add(db, symbol="LATER", revisit_by=future)
    _add(db, symbol="NOCOND")
    record = mirror.decision_record("u1")
    assert record["due"] == 1
    assert [d["symbol"] for d in record["due_now"]] == ["DUE"]
    assert record["open"] == 2


def test_a_resolved_decision_is_never_also_due(db):
    past = (date.today() - timedelta(days=3)).isoformat()
    _add(db, symbol="DONE", outcome="correct", revisit_by=past)
    record = mirror.decision_record("u1")
    assert record["due"] == 0
    assert record["decisions"][0]["state"] == "resolved"


# --- Shape --------------------------------------------------------------------

def test_an_unknown_outcome_counts_as_neither_held_nor_broken(db):
    _add(db, symbol="ODD", outcome="something_else")
    track = mirror.decision_record("u1")["track_record"]
    assert track["resolved"] == 1
    assert track["held"] == 0 and track["broke"] == 0


def test_the_reason_survives_verbatim(db):
    _add(db, symbol="AAA", reason="I can live through a 30% fall without selling.")
    d = mirror.decision_record("u1")["decisions"][0]
    assert d["reason"] == "I can live through a 30% fall without selling."


def test_a_saved_plan_decision_appears_in_the_same_watch_record(db):
    with db.begin() as c:
        c.execute(text("""
            INSERT INTO transition_ips
              (plan_id, user_id, version, target_json, evidence_json, rationale,
               drift_band_pct, review_cadence, revisit_json)
            VALUES (7, 'u1', 1, :target, :evidence, :reason, 5, 'annual', :revisit)
        """), {
            "target": json.dumps({"weights": {"global_equity": 1.0}, "position_targets": {"META": 0.15}}),
            "evidence": json.dumps({"live_decision_impact": {"symbol": "META", "change_weight": -0.11}}),
            "reason": "Reduce dependence on one company while keeping broad equity exposure.",
            "revisit": json.dumps(["META rises above 18% of the portfolio."]),
        })
    record = mirror.decision_record("u1")
    assert record["total"] == 1
    decision = record["decisions"][0]
    assert decision["decision_kind"] == "portfolio_policy"
    assert decision["symbol"] == "META" and decision["action"] == "trim"
    assert decision["target"]["position_targets"] == {"META": 0.15}


def test_multiple_active_portfolio_decisions_and_their_events_are_returned(db):
    with db.begin() as c:
        for index, key in enumerate(("cluster:growth", "single:META"), start=1):
            c.execute(text("""
                INSERT INTO transition_ips
                  (plan_id, user_id, version, decision_key, target_json, evidence_json,
                   rationale, drift_band_pct, review_cadence, revisit_json)
                VALUES (7, 'u1', :version, :key, :target, :evidence, :reason, 5, 'annual', :revisit)
            """), {
                "version": index,
                "key": key,
                "target": json.dumps({"weights": {"global_equity": 1.0}}),
                "evidence": json.dumps({"decision_scope": {"candidate_id": key}}),
                "reason": f"Reason for {key}",
                "revisit": json.dumps([f"Review {key}"]),
            })
        meta_id = c.execute(text(
            "SELECT id FROM transition_ips WHERE user_id='u1' AND decision_key='single:META'"
        )).scalar_one()
        c.execute(text("""
            INSERT INTO transition_decision_events
              (decision_id, user_id, event_type, status, note)
            VALUES (:id, 'u1', 'reviewed', 'quiet', 'Still holds.')
        """), {"id": meta_id})

    decisions = [d for d in mirror.decision_record("u1")["decisions"] if d.get("decision_kind") == "portfolio_policy"]
    assert {d["decision_key"] for d in decisions} == {"cluster:growth", "single:META"}
    meta = next(d for d in decisions if d["decision_key"] == "single:META")
    assert meta["record_id"] == meta_id
    assert meta["events"][0]["note"] == "Still holds."


def test_saved_plan_review_cadence_creates_a_real_due_date(db):
    created = (date.today() - timedelta(days=100)).isoformat()
    with db.begin() as c:
        c.execute(text("""
            INSERT INTO transition_ips
              (plan_id, user_id, version, target_json, evidence_json, rationale,
               drift_band_pct, review_cadence, revisit_json, created_at)
            VALUES (9, 'u1', 1, :target, :evidence, :reason, 5, 'quarterly', :revisit, :created)
        """), {
            "target": json.dumps({"weights": {"global_equity": 1.0}}),
            "evidence": json.dumps({"decision_scope": {"target_kind": "cluster", "symbols": ["TSM", "MSFT"]}}),
            "reason": "Keep the combined growth-style exposure intentional.",
            "revisit": json.dumps(["Review the evidence every quarter."]),
            "created": created,
        })
    decision = mirror.decision_record("u1")["decisions"][0]
    assert decision["revisit_by"] == str(date.fromisoformat(created) + timedelta(days=91))
    assert decision["state"] == "due"
    assert decision["record_status"] == "needs_review"


def test_an_empty_record_says_what_it_would_become(db):
    record = mirror.decision_record("u1")
    assert record["ok"] is True
    assert record["total"] == 0
    assert record["empty_note"] and "honestly" in record["empty_note"]


def test_another_users_decisions_are_not_visible(db):
    _add(db, symbol="MINE", outcome="correct")
    with db.connect() as c:
        c.execute(text("""
            INSERT INTO examined_conviction
              (user_id, symbol, region, stance, stance_action, conviction, reason,
               trigger_provenance, created_at)
            VALUES ('someone_else','THEIRS','us','hold','hold',70,'x','pull',:t)
        """), {"t": date.today().isoformat()})
        c.commit()
    record = mirror.decision_record("u1")
    assert [d["symbol"] for d in record["decisions"]] == ["MINE"]


def test_no_user_is_refused(db):
    assert mirror.decision_record("")["error"] == "no_user"


def test_it_never_raises(monkeypatch):
    monkeypatch.setattr(mirror, "get_engine",
                        lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert mirror.decision_record("u1")["ok"] is False


def test_it_does_not_read_as_a_recommendation(db):
    _add(db, symbol="AAA", outcome="correct", action="add")
    assert_no_recommendation(mirror.decision_record("u1"))
