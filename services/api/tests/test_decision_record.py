"""One read view over two decision tables.

The tables stay separate — separate write paths, separate guards, separate
histories — and only reading needs them together. What these tests protect is
that the union does not quietly lose one altitude, invent an outcome, or fall
over when a table an install never used is absent.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import decision_record as DR


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    run_migrations(engine=eng)
    c = eng.connect()
    yield c
    c.close()


def _holding(conn, sym, when, action="hold", user="u1"):
    conn.execute(text("""
        INSERT INTO examined_conviction (user_id, symbol, region, stance_action,
            reason, trigger_provenance, source_artifact, created_at)
        VALUES (:u, :s, 'us', :a, 'datacenter growth holds', 'pull', 'stance', :t)
    """), {"u": user, "s": sym, "a": action, "t": when})


def _policy(conn, when, user="u1", superseded=None, rationale="60/40 suits me"):
    conn.execute(text("""
        INSERT INTO transition_ips (plan_id, user_id, version, target_json,
            rationale, drift_band_pct, review_cadence, revisit_json,
            superseded_at, created_at)
        VALUES (1, :u, 1, :tg, :r, 5.0, 'annual', :rv, :sup, :t)
    """), {"u": user, "tg": json.dumps({"weights": {"equity": 0.6}}),
           "r": rationale, "rv": json.dumps(["equity above 70%"]),
           "sup": superseded, "t": when})


def test_both_altitudes_come_back_in_one_list(conn):
    _holding(conn, "NVDA", "2026-05-01 09:00:00")
    _policy(conn, "2026-06-01 09:00:00")
    got = DR.for_user(conn, "u1")
    assert {r["altitude"] for r in got} == {"holding", "portfolio"}


def test_newest_first_ACROSS_altitudes(conn):
    # Sorting within each and concatenating would show a stale policy above a
    # call made yesterday.
    _holding(conn, "NVDA", "2026-05-01 09:00:00")
    _policy(conn, "2026-08-01 09:00:00")
    _holding(conn, "AAPL", "2026-07-01 09:00:00")
    assert [r["subject"] for r in DR.for_user(conn, "u1")] == ["portfolio", "AAPL", "NVDA"]


def test_a_policy_is_a_CALL_with_a_subject(conn):
    # Giving it a subject is what lets one query serve both altitudes.
    _policy(conn, "2026-06-01 09:00:00")
    r = DR.for_user(conn, "u1")[0]
    assert r["subject"] == "portfolio" and r["call"] == "policy"
    assert r["because"] == "60/40 suits me"
    assert r["revisit"] == "equity above 70%"


def test_a_SUPERSEDED_policy_is_not_a_resolved_one(conn):
    # It was replaced. Calling that an outcome would score a change of mind as
    # a result, and calibration would then read it as a verdict.
    _policy(conn, "2026-06-01 09:00:00", superseded="2026-08-01 09:00:00")
    r = DR.for_user(conn, "u1")[0]
    assert r["outcome"] is None
    assert r["superseded_at"] == "2026-08-01 09:00:00"


def test_filtering_by_symbol_excludes_the_portfolio_row(conn):
    # A symbol page asking "what did I say about NVDA" must not be handed a
    # policy about the whole book.
    _holding(conn, "NVDA", "2026-05-01 09:00:00")
    _policy(conn, "2026-06-01 09:00:00")
    got = DR.for_user(conn, "u1", symbol="NVDA")
    assert [r["subject"] for r in got] == ["NVDA"]


def test_one_users_decisions_are_not_anothers(conn):
    _holding(conn, "NVDA", "2026-05-01 09:00:00", user="u1")
    _policy(conn, "2026-06-01 09:00:00", user="u2")
    assert DR.for_user(conn, "u2")[0]["altitude"] == "portfolio"
    assert len(DR.for_user(conn, "u2")) == 1


def test_a_missing_policy_table_is_an_ABSENCE_not_a_failure(conn):
    # An install that never used the Plan surface has no portfolio calls. It
    # must still get its holding calls back.
    _holding(conn, "NVDA", "2026-05-01 09:00:00")
    conn.execute(text("DROP TABLE transition_ips"))
    got = DR.for_user(conn, "u1")
    assert [r["subject"] for r in got] == ["NVDA"]


def test_latest_answers_for_either_kind_of_subject(conn):
    _holding(conn, "NVDA", "2026-05-01 09:00:00", action="hold")
    _holding(conn, "NVDA", "2026-08-01 09:00:00", action="trim")
    _policy(conn, "2026-06-01 09:00:00")
    assert DR.latest(conn, "u1", "NVDA")["call"] == "trim"
    assert DR.latest(conn, "u1", "portfolio")["altitude"] == "portfolio"
    assert DR.latest(conn, "u1", "MSFT") is None
