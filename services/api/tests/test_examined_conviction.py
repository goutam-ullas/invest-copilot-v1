"""ACC Phase 0 — examined_conviction artifact + ACC measurement.

Running the migrations on a fresh SQLite DB also validates the new migration
(v20260625_0188 examined_conviction + acc_daily). Covers the write-path guard
(non-empty reason), the load-bearing price-trigger gate (a justified hold
counts; a noise-trim does not), capture-before-surface (an in-window
valuation_edits row lifts ACC; a stale one does not), dollar-weighting, and the
nightly rollup job.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import examined_conviction as ec


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(ec, "get_engine", lambda: eng)
    return eng


def _add_position(eng, user_id, symbol, mkt_value, account_id="acct1"):
    with eng.begin() as c:
        c.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, mkt_value)
            VALUES (:a, :s, :u, :mv)
        """), {"a": account_id, "s": symbol, "u": user_id, "mv": mkt_value})


def _add_valuation_edit(eng, user_id, symbol, *, updated_at, region="us"):
    with eng.begin() as c:
        c.execute(text("""
            INSERT INTO valuation_edits (user_id, symbol, region, method_weights, updated_at)
            VALUES (:u, :s, :r, :w, :ts)
        """), {"u": user_id, "s": symbol, "r": region, "w": '{"dcf": 1.0}', "ts": updated_at})


# --- migration sanity ------------------------------------------------------

def test_migration_creates_tables(db):
    with db.connect() as conn:
        names = {r[0] for r in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
    assert "examined_conviction" in names
    assert "acc_daily" in names


# --- write-path + basic ACC reflection -------------------------------------

def test_record_then_acc_reflects_it(db):
    _add_position(db, "u1", "NVDA", 10_000)
    res = ec.record_examined_conviction(
        "u1", "nvda", stance_action="hold",
        reason="FCF margin durable; segment tailwind intact")
    assert res["ok"] and res["symbol"] == "NVDA"   # symbol normalized
    acc = ec.compute_acc("u1")
    assert acc["ok"]
    assert acc["held_positions"] == 1
    assert acc["examined_positions"] == 1
    assert acc["acc_weight_pct"] == 100.0
    assert acc["acc_count_pct"] == 100.0


def test_empty_reason_rejected(db):
    res = ec.record_examined_conviction("u1", "AAPL", stance_action="hold", reason="   ")
    assert res["ok"] is False
    assert res["error"] == "reason_required"


def test_bad_stance_action_rejected(db):
    res = ec.record_examined_conviction("u1", "AAPL", stance_action="yolo", reason="x")
    assert res["ok"] is False and res["error"] == "bad_stance_action"


# --- C1 candidate stances (capture-from-idea on a NON-held name) ------------

@pytest.mark.parametrize("action", ["conviction_buy", "watching", "pass"])
def test_candidate_stances_accepted(db, action):
    res = ec.record_examined_conviction(
        "u1", "COIN", stance_action=action, reason="cheap vs the take-rate durability")
    assert res["ok"] is True


def test_candidate_stance_on_unheld_name_does_not_touch_acc(db):
    """A candidate conviction on a name the user does NOT hold compounds the
    record but must never move ACC (denominator = held positions)."""
    ec.record_examined_conviction(
        "u1", "COIN", stance_action="conviction_buy", reason="undervalued on the base case")
    acc = ec.compute_acc("u1")
    assert acc["ok"] and acc["held_positions"] == 0 and acc["acc_weight_pct"] == 0.0


def test_acc_empty_portfolio_zero(db):
    acc = ec.compute_acc("nobody")
    assert acc["ok"] and acc["acc_weight_pct"] == 0.0 and acc["held_positions"] == 0


# --- the price-trigger gate (load-bearing) ---------------------------------

def test_price_triggered_trim_does_not_lift_acc(db):
    _add_position(db, "u1", "TSLA", 5_000)
    ec.record_examined_conviction(
        "u1", "TSLA", stance_action="trim", trigger_provenance="price",
        reason="cut on the 9% drop")
    acc = ec.compute_acc("u1")
    assert acc["examined_positions"] == 0       # reaction-to-noise is barred
    assert acc["acc_weight_pct"] == 0.0


def test_price_triggered_hold_does_lift_acc(db):
    _add_position(db, "u1", "TSLA", 5_000)
    ec.record_examined_conviction(
        "u1", "TSLA", stance_action="hold", trigger_provenance="price",
        reason="drop is noise; thesis intact")
    acc = ec.compute_acc("u1")
    assert acc["examined_positions"] == 1       # reasoned inaction-under-noise counts
    assert acc["acc_weight_pct"] == 100.0
    assert acc["price_triggered_share"] == 1.0  # brake A sees it


# --- capture before surface (valuation_edits) ------------------------------

def test_recent_valuation_edit_lifts_acc(db):
    _add_position(db, "u1", "MSFT", 8_000)
    recent = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    _add_valuation_edit(db, "u1", "MSFT", updated_at=recent)
    acc = ec.compute_acc("u1")
    assert acc["examined_positions"] == 1       # editing a DCF counts unconditionally
    assert acc["acc_weight_pct"] == 100.0


def test_stale_valuation_edit_does_not_lift_acc(db):
    _add_position(db, "u1", "MSFT", 8_000)
    stale = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
    _add_valuation_edit(db, "u1", "MSFT", updated_at=stale)
    acc = ec.compute_acc("u1")
    assert acc["examined_positions"] == 0       # outside the 90d window
    assert acc["acc_weight_pct"] == 0.0


# --- dollar weighting ------------------------------------------------------

def test_dollar_weighting(db):
    # two users, identical structure except WHICH position is examined.
    # 12%-weight examined holding should move ACC far more than a 0.5% one.
    for uid in ("big", "small"):
        _add_position(db, uid, "BIGCO", 12_000, account_id=f"{uid}-a")
        _add_position(db, uid, "SMALLCO", 500, account_id=f"{uid}-a")
        _add_position(db, uid, "REST", 87_500, account_id=f"{uid}-a")
    ec.record_examined_conviction("big", "BIGCO", stance_action="hold", reason="conviction")
    ec.record_examined_conviction("small", "SMALLCO", stance_action="hold", reason="conviction")
    big = ec.compute_acc("big")
    small = ec.compute_acc("small")
    # both examined exactly one position (same count-based ACC)
    assert big["acc_count_pct"] == small["acc_count_pct"]
    # but dollar-weighted ACC is materially higher for the big holding
    assert big["acc_weight_pct"] > small["acc_weight_pct"]
    assert big["acc_weight_pct"] == 12.0        # 12k / 100k
    assert small["acc_weight_pct"] == 0.5       # 500 / 100k


# --- open_questions (MVP M1: the inverse of the ACC numerator) -------------

def test_open_questions_returns_unexamined_sorted_by_value(db):
    # weights 12% / 5% / 0.5% of a 17,500 book -> examine the 12% one; the
    # other two are the open questions, biggest first.
    _add_position(db, "u1", "BIGCO", 12_000, account_id="u1-a")
    _add_position(db, "u1", "MIDCO", 5_000, account_id="u1-a")
    _add_position(db, "u1", "SMALLCO", 500, account_id="u1-a")
    ec.record_examined_conviction("u1", "BIGCO", stance_action="hold", reason="conviction")
    oq = ec.open_questions("u1")
    assert oq["ok"]
    assert oq["held_count"] == 3
    assert oq["examined_count"] == 1
    syms = [o["symbol"] for o in oq["open"]]
    assert syms == ["MIDCO", "SMALLCO"]            # un-examined, mkt_value DESC
    assert oq["open"][0]["symbol"] == "MIDCO"      # biggest open question
    assert oq["open"][0]["weight_pct"] == 28.6     # 5000 / 17500
    assert oq["total_value"] == 17_500.0


def test_open_questions_price_trim_stays_open(db):
    # a price-provenance trim does NOT examine a position (reaction-to-noise),
    # so it remains an open question — exactly the compute_acc gate.
    _add_position(db, "u1", "TSLA", 5_000)
    ec.record_examined_conviction(
        "u1", "TSLA", stance_action="trim", trigger_provenance="price",
        reason="cut on the 9% drop")
    oq = ec.open_questions("u1")
    assert oq["examined_count"] == 0
    assert [o["symbol"] for o in oq["open"]] == ["TSLA"]


def test_open_questions_valuation_edit_marks_examined(db):
    # an in-window valuation_edits row examines the position (capture-before-
    # surface) -> it drops out of the open questions.
    _add_position(db, "u1", "MSFT", 8_000)
    recent = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    _add_valuation_edit(db, "u1", "MSFT", updated_at=recent)
    oq = ec.open_questions("u1")
    assert oq["examined_count"] == 1
    assert oq["open"] == []


def test_open_questions_consistent_with_compute_acc(db):
    # adversarial: the examined gate in open_questions must be byte-consistent
    # with compute_acc — a position examined per compute_acc is NEVER an open
    # question, and the counts agree across both reads.
    _add_position(db, "u1", "AAA", 4_000, account_id="u1-a")  # hold (examined)
    _add_position(db, "u1", "BBB", 3_000, account_id="u1-a")  # valuation edit (examined)
    _add_position(db, "u1", "CCC", 2_000, account_id="u1-a")  # price-trim (NOT examined)
    _add_position(db, "u1", "DDD", 1_000, account_id="u1-a")  # untouched (NOT examined)
    ec.record_examined_conviction("u1", "AAA", stance_action="hold", reason="thesis intact")
    recent = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    _add_valuation_edit(db, "u1", "BBB", updated_at=recent)
    ec.record_examined_conviction(
        "u1", "CCC", stance_action="trim", trigger_provenance="price", reason="noise cut")
    acc = ec.compute_acc("u1")
    oq = ec.open_questions("u1")
    # counts agree across both reads
    assert acc["held_positions"] == oq["held_count"] == 4
    assert acc["examined_positions"] == oq["examined_count"] == 2
    # the examined set never leaks into open questions
    open_syms = {o["symbol"] for o in oq["open"]}
    assert open_syms == {"CCC", "DDD"}
    assert "AAA" not in open_syms and "BBB" not in open_syms


def test_open_questions_no_user(db):
    res = ec.open_questions("")
    assert res["ok"] is False


# --- list_examined_convictions (MVP M1: per-symbol "your calls") -----------

def test_list_examined_convictions_newest_first(db):
    ec.record_examined_conviction("u1", "NVDA", stance_action="add", reason="first call")
    ec.record_examined_conviction("u1", "NVDA", stance_action="hold", reason="second call")
    res = ec.list_examined_convictions("u1", "NVDA")
    assert res["ok"] and res["symbol"] == "NVDA"
    assert len(res["convictions"]) == 2
    # newest first -> the 'hold' authored second leads
    assert res["convictions"][0]["reason"] == "second call"
    assert res["convictions"][0]["stance_action"] == "hold"
    assert res["convictions"][1]["reason"] == "first call"


def test_list_examined_convictions_respects_limit(db):
    for i in range(5):
        ec.record_examined_conviction("u1", "NVDA", stance_action="hold", reason=f"call {i}")
    res = ec.list_examined_convictions("u1", "NVDA", limit=2)
    assert len(res["convictions"]) == 2


def test_list_examined_convictions_empty_for_unseen_symbol(db):
    res = ec.list_examined_convictions("u1", "ZZZZ")
    assert res["ok"] and res["convictions"] == []


def test_list_examined_convictions_normalizes_symbol(db):
    ec.record_examined_conviction("u1", "NVDA", stance_action="hold", reason="durable")
    res = ec.list_examined_convictions("u1", "nvda")    # lowercase in -> normalized
    assert res["symbol"] == "NVDA"
    assert len(res["convictions"]) == 1


def test_list_examined_convictions_includes_resolved_outcome(db):
    ec.record_examined_conviction("u1", "NVDA", stance_action="hold", reason="durable")
    with db.begin() as c:
        c.execute(text(
            "UPDATE examined_conviction SET resolved_outcome = 'held_correct' WHERE symbol = 'NVDA'"))
    res = ec.list_examined_convictions("u1", "NVDA")
    assert res["convictions"][0]["resolved_outcome"] == "held_correct"


# --- nightly rollup job ----------------------------------------------------

def test_job_acc_snapshot_writes_one_row_per_user(db, monkeypatch):
    _add_position(db, "u1", "NVDA", 10_000)
    _add_position(db, "u2", "AAPL", 4_000)
    ec.record_examined_conviction("u1", "NVDA", stance_action="hold", reason="durable")
    # patch the engines + db the job imports
    monkeypatch.setattr("app.engines.examined_conviction.get_engine", lambda: db)
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db)
    from app.workers import scheduler
    scheduler.job_acc_snapshot()
    with db.connect() as conn:
        rows = conn.execute(text(
            "SELECT user_id, acc_weight_pct FROM acc_daily ORDER BY user_id")).fetchall()
    by_user = {r[0]: r[1] for r in rows}
    assert set(by_user) == {"u1", "u2"}          # one row per portfolio user
    assert by_user["u1"] == 100.0                # examined holding
    assert by_user["u2"] == 0.0                  # no artifact yet
