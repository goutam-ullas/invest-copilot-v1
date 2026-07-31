"""Scoping the ledger must not disturb a single existing seal.

THE DEFECT it fixes: `ledger_seal_commitments` is keyed on scope, but
`_compute_signal_digest` ignored it and hashed every row at (anchor, arm). So a
3-name smoke run and the 47-name real run at one anchor were indistinguishable —
the second seal changed the digest the first committed to, and the first anchor
permanently read `verified=False`. Nothing had been tampered with.

THE RISK it introduces: this table backs a published track record. If the change
moved any historical digest, every past seal would look tampered with — the exact
failure the seal exists to detect. These tests exist to prove it does not.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.evals import forward_ledger as fl


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'s.db'}")
    with eng.connect() as c:
        fl._ensure_table(c)
    return eng


def _row(c, sym, anchor, mv, val, scope=None):
    cols = "symbol, region, anchor_date, model_version, spot, llm_holistic_read"
    vals = ":s,'us',:a,:mv,100.0,:v"
    params = {"s": sym, "a": anchor, "mv": mv, "v": val}
    if scope is not None:
        cols += ", scope"; vals += ",:sc"; params["sc"] = scope
    c.execute(text(f"INSERT INTO signal_forward_ledger ({cols}) VALUES ({vals})"), params)


def test_a_preexisting_unscoped_seal_still_verifies_after_scoping(db):
    """The load-bearing property. Rows written before scope existed default to '',
    and the digest defaults to '', so the row set behind every historical digest is
    unchanged byte-for-byte."""
    with db.connect() as c:
        _row(c, "AAPL", "2026-07-31", "arm:holistic:v2", -2.0)
        _row(c, "ABBV", "2026-07-31", "arm:holistic:v2", -2.0)
        c.commit()
        dig_before, n = fl._compute_signal_digest(c, "2026-07-31", "arm:holistic:v2")
        commit = fl._record_commitment(c, fl._COMMIT_LEDGER_SIGNAL, "2026-07-31",
                                       "arm:holistic:v2", "", dig_before, n)
        assert commit["first_seal"] is True and n == 2

        # the real run lands at the SAME anchor under its own scope
        for sym in ("AA", "AAPL", "ABBV", "MSFT", "KO"):
            _row(c, sym, "2026-07-31", "arm:holistic:v2", 1.0, scope="full")
        c.commit()

        dig_after, n_after = fl._compute_signal_digest(c, "2026-07-31", "arm:holistic:v2")
        assert dig_after == dig_before, "the smoke seal's row set moved"
        assert n_after == 2, "unscoped digest absorbed the full run"
        re_seal = fl._record_commitment(c, fl._COMMIT_LEDGER_SIGNAL, "2026-07-31",
                                        "arm:holistic:v2", "", dig_after, n_after)
        assert re_seal["verified"] is True, "the original anchor no longer verifies"


def test_the_full_run_gets_its_OWN_seal_at_the_same_date(db):
    """The point of the exercise: a second legitimate anchor on today's date,
    rather than waiting a day or overwriting a commitment."""
    with db.connect() as c:
        _row(c, "AAPL", "2026-07-31", "arm:holistic:v2", -2.0)
        for sym in ("AA", "AAPL", "MSFT"):
            _row(c, sym, "2026-07-31", "arm:holistic:v2", 1.0, scope="full")
        c.commit()
        d_smoke, n_smoke = fl._compute_signal_digest(c, "2026-07-31", "arm:holistic:v2")
        d_full, n_full = fl._compute_signal_digest(c, "2026-07-31", "arm:holistic:v2", "full")
        assert (n_smoke, n_full) == (1, 3)
        assert d_smoke != d_full
        a = fl._record_commitment(c, fl._COMMIT_LEDGER_SIGNAL, "2026-07-31",
                                  "arm:holistic:v2", "", d_smoke, n_smoke)
        b = fl._record_commitment(c, fl._COMMIT_LEDGER_SIGNAL, "2026-07-31",
                                  "arm:holistic:v2", "full", d_full, n_full)
        assert a["first_seal"] and b["first_seal"], "scopes must not collide"


def test_the_same_symbol_can_exist_under_two_scopes(db):
    """The old unique key was (symbol, region, anchor, model_version), so a symbol
    in both runs collided — and the writer's DELETE-then-INSERT would have removed
    the SEALED smoke row rather than coexisting with it."""
    with db.connect() as c:
        _row(c, "AAPL", "2026-07-31", "arm:holistic:v2", -2.0)
        _row(c, "AAPL", "2026-07-31", "arm:holistic:v2", 1.0, scope="full")
        c.commit()
        n = c.execute(text("SELECT COUNT(*) FROM signal_forward_ledger "
                           "WHERE symbol='AAPL'")).scalar()
    assert n == 2


def test_scope_is_NOT_in_the_digest_recipe():
    """Adding it to the canonical string would change every historical digest and
    make every past seal look tampered with — the failure this prevents."""
    assert "scope" not in fl._DIGEST_COLUMNS
    import inspect
    src = inspect.getsource(fl._compute_signal_digest)
    recipe = src[src.index("parts = ["):src.index("h.update")]
    assert "scope" not in recipe, "scope leaked into the canonical string"


def test_duplicate_within_one_scope_is_still_rejected(db):
    """Widening the key must not weaken it: two rows for one symbol in one scope
    remain a violation."""
    with db.connect() as c:
        _row(c, "AAPL", "2026-07-31", "arm:holistic:v2", -2.0, scope="full")
        c.commit()
        with pytest.raises(Exception):
            _row(c, "AAPL", "2026-07-31", "arm:holistic:v2", 9.0, scope="full")
            c.commit()
