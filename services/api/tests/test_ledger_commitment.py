"""Write-once seal commitments for the forward ledger (signal + paper-book).

The credibility fix: the SHA-256 digest is captured WRITE-ONCE at seal time, so the
published commitment is immutable and any later drift of the underlying rows is
DETECTABLE (`commitment_verified: false`) rather than silently absorbed by a
recompute-from-current-rows digest.
"""
import os
import tempfile

import pytest
from sqlalchemy import create_engine, text

from app.evals import forward_ledger as fl

_COMP_COLS = ("value", "quality", "momentum", "assumption_value_gap", "beat_logodds", "bull_case_gap", "bear_case_gap",
              "dcf_sensitivity_span", "sellside_revision_momentum", "llm_holistic_read")


def _seed_ledger(conn, anchor, n=14, mv=fl.LEDGER_MODEL_VERSION):
    import random
    rnd = random.Random(hash(anchor) & 0xFFFF)
    for i in range(n):
        row = {"symbol": f"SYM{i}", "region": "us", "anchor_date": anchor, "model_version": mv,
               "universe": "easy_games", "spot": 100.0 + i, "implied_5y_cagr": 0.05,
               "terminal_margin": 0.15, "wacc": 0.09}
        for c in _COMP_COLS:
            row[c] = round(rnd.gauss(0, 1), 4)
        cols = ",".join(row.keys())
        binds = ",".join(f":{k}" for k in row)
        conn.execute(text(f"INSERT INTO signal_forward_ledger ({cols}) VALUES ({binds})"), row)


@pytest.fixture
def eng(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    e = create_engine(f"sqlite:///{path}")
    monkeypatch.setattr(fl, "get_engine", lambda: e)
    monkeypatch.setattr("app.db.get_engine", lambda: e)
    monkeypatch.setattr(fl, "_fetch_sectors",
                        lambda conn, syms: {s: ("Tech" if int(s[3:]) % 2 == 0 else "Health") for s in syms})
    with e.connect() as c:
        fl._ensure_table(c)
        fl._ensure_book_table(c)
        c.commit()
    yield e
    os.unlink(path)


# ── the helper: write-once semantics ─────────────────────────────────────────

def test_record_commitment_is_write_once(eng):
    with eng.connect() as c:
        first = fl._record_commitment(c, "signal", "2026-07-22", fl.LEDGER_MODEL_VERSION, "", "digestAAA", 10)
        assert first["first_seal"] is True and first["verified"] is True
        assert first["committed_digest"] == "digestAAA"

        # Same digest again → not first, still verified.
        same = fl._record_commitment(c, "signal", "2026-07-22", fl.LEDGER_MODEL_VERSION, "", "digestAAA", 10)
        assert same["first_seal"] is False and same["verified"] is True
        assert same["committed_digest"] == "digestAAA"

        # DIFFERENT digest → commitment PRESERVED (original), verified False.
        drift = fl._record_commitment(c, "signal", "2026-07-22", fl.LEDGER_MODEL_VERSION, "", "digestBBB", 11)
        assert drift["first_seal"] is False and drift["verified"] is False
        assert drift["committed_digest"] == "digestAAA"     # NOT overwritten

        # The stored row is still the original.
        got = fl._get_commitment(c, "signal", "2026-07-22", fl.LEDGER_MODEL_VERSION, "")
        assert got["committed_digest"] == "digestAAA"


def test_get_commitment_none_when_absent(eng):
    with eng.connect() as c:
        assert fl._get_commitment(c, "signal", "1999-01-01", fl.LEDGER_MODEL_VERSION, "") is None


# ── book ledger: seal + tamper detection ─────────────────────────────────────

def test_persist_book_records_commitment_and_reseal_is_stable(eng):
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()

    res = fl.persist_book_snapshot(anchor=anchor, book_type="ls", name_cap=0.20)
    assert res["ok"] and res["commitment"]["first_seal"] is True and res["commitment"]["verified"] is True
    committed = res["commitment"]["digest"]
    assert committed

    # Re-persist the identical book → same weights → same digest → still verified, NOT a new seal.
    res2 = fl.persist_book_snapshot(anchor=anchor, book_type="ls", name_cap=0.20)
    assert res2["commitment"]["first_seal"] is False and res2["commitment"]["verified"] is True
    assert res2["commitment"]["digest"] == committed


def test_book_tamper_is_detected_in_public_record(eng):
    anchor = "2020-01-01"          # matured (so it appears with settle attempt) — but sealed digest excludes outcomes
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()
    seal = fl.persist_book_snapshot(anchor=anchor, book_type="ls", name_cap=0.20)
    committed = seal["commitment"]["digest"]

    # Tamper: mutate a stored weight AFTER sealing (simulating a post-seal change).
    with eng.connect() as c:
        sym = c.execute(text("SELECT symbol FROM paper_book_positions WHERE book_type='ls' LIMIT 1")).scalar()
        c.execute(text("UPDATE paper_book_positions SET weight = weight + 0.001 "
                       "WHERE book_type='ls' AND symbol=:s AND anchor_date=:a"), {"s": sym, "a": anchor})
        c.commit()

    rec = fl.book_public_record()
    assert rec["ok"]
    anch = None
    for b in rec["books"]:
        for a in b["anchors"]:
            if a["anchor_date"] == anchor:
                anch = a
    assert anch is not None
    # The PUBLISHED commitment is still the immutable sealed one...
    assert anch["commitment_digest"] == committed
    # ...but the current rows no longer hash to it → tamper is visible.
    assert anch["commitment_verified"] is False
    assert anch["current_digest"] != committed


# ── signal ledger: public_record committed/verified ──────────────────────────

def test_signal_public_record_reports_commitment_and_tamper(eng):
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        # Seal the signal anchor manually (persist_forward_snapshot needs LLM; the seal helper does not).
        dig, n = fl._compute_signal_digest(c, anchor, fl.LEDGER_MODEL_VERSION)
        fl._record_commitment(c, fl._COMMIT_LEDGER_SIGNAL, anchor, fl.LEDGER_MODEL_VERSION, "", dig, n)
        c.commit()

    rec = fl.public_record()
    a = rec["arms"][0]["anchors"][0]
    assert a["commitment_digest"] == dig and a["commitment_verified"] is True

    # Tamper a prediction column → verified flips false, published commitment unchanged.
    with eng.connect() as c:
        c.execute(text("UPDATE signal_forward_ledger SET value = value + 1.0 WHERE symbol='SYM0' AND anchor_date=:a"),
                  {"a": anchor})
        c.commit()
    rec2 = fl.public_record()
    a2 = rec2["arms"][0]["anchors"][0]
    assert a2["commitment_digest"] == dig            # immutable
    assert a2["commitment_verified"] is False
    assert a2["current_digest"] != dig


def test_legacy_anchor_without_commitment_falls_back(eng):
    """An anchor sealed before commitments existed has rows but no commitment row →
    commitment_digest falls back to current, verified=None (not a false tamper flag)."""
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()   # NO _record_commitment
    rec = fl.public_record()
    a = rec["arms"][0]["anchors"][0]
    assert a["commitment_digest"] == a["current_digest"]
    assert a["commitment_verified"] is None


def test_backfill_commitments_locks_legacy_then_idempotent(eng):
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()
    fl.persist_book_snapshot(anchor=anchor, book_type="ls", name_cap=0.20)   # book gets sealed on persist
    # signal anchor is legacy (no commitment) until backfill
    with eng.connect() as c:
        assert fl._get_commitment(c, fl._COMMIT_LEDGER_SIGNAL, anchor, fl.LEDGER_MODEL_VERSION, "") is None

    r = fl.backfill_commitments()
    assert r["ok"] and r["signal"] == 1          # the one legacy signal anchor
    with eng.connect() as c:
        assert fl._get_commitment(c, fl._COMMIT_LEDGER_SIGNAL, anchor, fl.LEDGER_MODEL_VERSION, "") is not None

    r2 = fl.backfill_commitments()               # idempotent — nothing new
    assert r2["ok"] and r2["signal"] == 0 and r2["book"] == 0 and r2["skipped"] >= 2
