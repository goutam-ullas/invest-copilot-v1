"""Macro Desk Track B — allocation-conviction batch capture.

Running the migrations on a fresh SQLite DB also validates the new migration
(v20260627_0193 — the two nullable allocation columns + the batch index).
Covers: one allocation plan -> N rows sharing a single batch_id, each
stance_action='add' / source_artifact='allocation_plan' /
trigger_provenance='pull' with the shared reason + the per-symbol
allocation_pct; the rows satisfy the shared ACC examined-gate (count in
compute_acc); empty items / empty reason are rejected; get_allocation_conviction
round-trips the batch; never raises; the single-symbol path stays unchanged
(both new columns NULL).
"""
from __future__ import annotations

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


# --- migration sanity ------------------------------------------------------

def test_migration_adds_allocation_columns(db):
    with db.connect() as conn:
        cols = {r[1] for r in conn.execute(text(
            "PRAGMA table_info(examined_conviction)")).fetchall()}
    assert "allocation_batch_id" in cols
    assert "allocation_pct" in cols


# --- the batch write -------------------------------------------------------

def test_three_items_one_batch(db):
    items = [
        {"symbol": "nvda", "pct": 40.0},   # lowercase in -> normalized
        {"symbol": "MSFT", "pct": 35.0},
        {"symbol": "AVGO", "pct": 25.0},
    ]
    res = ec.record_allocation_conviction(
        "u1", items, "late-cycle quality tilt; deploying fresh cash",
        conviction=72, revisit_by="Q3 earnings", amount_usd=10_000)
    assert res["ok"]
    assert res["count"] == 3
    assert set(res["symbols"]) == {"NVDA", "MSFT", "AVGO"}
    batch_id = res["batch_id"]
    assert batch_id

    # all three rows share the batch_id + the canonical Track-B field values
    with db.connect() as conn:
        rows = conn.execute(text("""
            SELECT symbol, stance_action, source_artifact, trigger_provenance,
                   reason, conviction, revisit_by, allocation_batch_id, allocation_pct
            FROM examined_conviction
            WHERE allocation_batch_id = :b
            ORDER BY symbol
        """), {"b": batch_id}).fetchall()
    assert len(rows) == 3
    batch_ids = {r._mapping["allocation_batch_id"] for r in rows}
    assert batch_ids == {batch_id}                       # exactly ONE shared batch id
    for r in rows:
        m = r._mapping
        assert m["stance_action"] == "add"
        assert m["source_artifact"] == "allocation_plan"
        assert m["trigger_provenance"] == "pull"          # considered, not noise
        assert m["reason"] == "late-cycle quality tilt; deploying fresh cash"
        assert m["conviction"] == 72
        assert m["revisit_by"] == "Q3 earnings"
    # per-symbol allocation_pct is persisted
    by_sym = {r._mapping["symbol"]: r._mapping["allocation_pct"] for r in rows}
    assert by_sym == {"NVDA": 40.0, "MSFT": 35.0, "AVGO": 25.0}


# --- the rows count toward ACC (pull-provenance, stance_action='add') ------

def test_allocation_rows_count_toward_acc(db):
    # hold three names; allocate fresh capital across all three -> all examined.
    _add_position(db, "u1", "NVDA", 4_000, account_id="u1-a")
    _add_position(db, "u1", "MSFT", 3_000, account_id="u1-a")
    _add_position(db, "u1", "AVGO", 3_000, account_id="u1-a")
    res = ec.record_allocation_conviction(
        "u1",
        [{"symbol": "NVDA", "pct": 40}, {"symbol": "MSFT", "pct": 30}, {"symbol": "AVGO", "pct": 30}],
        "deploy across quality compounders")
    assert res["ok"] and res["count"] == 3
    acc = ec.compute_acc("u1")
    assert acc["ok"]
    assert acc["held_positions"] == 3
    assert acc["examined_positions"] == 3                 # all three satisfy the gate
    assert acc["acc_weight_pct"] == 100.0
    # pull-provenance -> NOT counted as a price-triggered (noise) share
    assert acc["price_triggered_share"] == 0.0


# --- guards ----------------------------------------------------------------

def test_empty_items_rejected(db):
    res = ec.record_allocation_conviction("u1", [], "a reason")
    assert res["ok"] is False
    assert res["error"] == "items_required"


def test_empty_reason_rejected(db):
    res = ec.record_allocation_conviction(
        "u1", [{"symbol": "NVDA", "pct": 100}], "   ")
    assert res["ok"] is False
    assert res["error"] == "reason_required"


def test_no_user_rejected(db):
    res = ec.record_allocation_conviction("", [{"symbol": "NVDA", "pct": 100}], "reason")
    assert res["ok"] is False


def test_items_with_no_valid_symbol_rejected(db):
    res = ec.record_allocation_conviction(
        "u1", [{"symbol": "", "pct": 50}, {"pct": 50}], "reason")
    assert res["ok"] is False
    assert res["error"] == "no_valid_items"


def test_missing_pct_is_tolerated(db):
    # pct is optional metadata; a missing/garbage pct shouldn't fail the row.
    res = ec.record_allocation_conviction(
        "u1", [{"symbol": "NVDA"}, {"symbol": "MSFT", "pct": "oops"}], "deploy")
    assert res["ok"] and res["count"] == 2
    batch = ec.get_allocation_conviction("u1", res["batch_id"])
    pcts = {r["symbol"]: r["allocation_pct"] for r in batch}
    assert pcts == {"NVDA": None, "MSFT": None}


# --- get_allocation_conviction ---------------------------------------------

def test_get_allocation_conviction_round_trips(db):
    res = ec.record_allocation_conviction(
        "u1",
        [{"symbol": "NVDA", "pct": 60}, {"symbol": "MSFT", "pct": 40}],
        "deploy fresh cash")
    batch = ec.get_allocation_conviction("u1", res["batch_id"])
    assert batch is not None
    assert len(batch) == 2
    syms = [r["symbol"] for r in batch]
    assert syms == ["NVDA", "MSFT"]                       # allocation_pct DESC
    assert batch[0]["allocation_pct"] == 60.0
    assert all(r["source_artifact"] == "allocation_plan" for r in batch)
    assert all(r["allocation_batch_id"] == res["batch_id"] for r in batch)


def test_get_allocation_conviction_unknown_batch(db):
    assert ec.get_allocation_conviction("u1", "nope") is None


def test_get_allocation_conviction_no_args(db):
    assert ec.get_allocation_conviction("", "x") is None
    assert ec.get_allocation_conviction("u1", "") is None


# --- backwards-compat: single-symbol path unchanged ------------------------

def test_single_symbol_record_leaves_allocation_cols_null(db):
    res = ec.record_examined_conviction(
        "u1", "AAPL", stance_action="hold", reason="thesis intact")
    assert res["ok"]
    with db.connect() as conn:
        row = conn.execute(text("""
            SELECT allocation_batch_id, allocation_pct
            FROM examined_conviction WHERE symbol = 'AAPL'
        """)).fetchone()
    assert row[0] is None and row[1] is None              # both NULL — untouched


# --- never raises ----------------------------------------------------------

def test_never_raises_on_bad_engine(monkeypatch):
    def boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(ec, "get_engine", boom)
    res = ec.record_allocation_conviction(
        "u1", [{"symbol": "NVDA", "pct": 100}], "reason")
    assert res["ok"] is False                             # caught, not raised
    assert ec.get_allocation_conviction("u1", "batch") is None
