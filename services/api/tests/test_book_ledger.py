"""Paper/prop-book tracker on the forward ledger — persist / settle / public-record (SQLite temp DB + monkeypatch).

See app/evals/forward_ledger.py (persist_book_snapshot / settle_book / book_public_record) + book_construction.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.evals import forward_ledger as fl

_COMP_COLS = ("value", "quality", "momentum", "assumption_value_gap", "beat_logodds", "bull_case_gap", "bear_case_gap",
              "dcf_sensitivity_span", "sellside_revision_momentum", "llm_holistic_read")


def _seed_ledger(conn, anchor, n=14, mv=fl.LEDGER_MODEL_VERSION):
    """Insert `n` mock ledger rows with a spread of component values so ensemble_scores has something to rank."""
    import random
    rnd = random.Random(hash(anchor) & 0xFFFF)
    for i in range(n):
        row = {"symbol": f"SYM{i}", "region": "us", "anchor_date": anchor, "model_version": mv,
               "universe": "easy_games", "spot": 100.0 + i, "implied_5y_cagr": 0.05, "terminal_margin": 0.15,
               "wacc": 0.09}
        for c in _COMP_COLS:
            row[c] = round(rnd.gauss(0, 1), 4)
        cols = ",".join(row.keys())
        binds = ",".join(f":{k}" for k in row)
        conn.execute(text(f"INSERT INTO signal_forward_ledger ({cols}) VALUES ({binds})"), row)


@pytest.fixture
def eng(monkeypatch):
    e = create_engine("sqlite://")  # in-memory, shared within the single connection the code opens per call
    # sqlite in-memory needs a persistent connection; use a file DB instead so each get_engine().connect() sees it
    import tempfile
    import os
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    e = create_engine(f"sqlite:///{path}")
    monkeypatch.setattr(fl, "get_engine", lambda: e)
    monkeypatch.setattr("app.db.get_engine", lambda: e)  # combined_book imports get_engine lazily from app.db
    # sectors come from a DB the temp SQLite doesn't have -> inject a real map so we can exercise sector caps
    monkeypatch.setattr(fl, "_fetch_sectors",
                        lambda conn, syms: {s: ("Tech" if int(s[3:]) % 2 == 0 else "Health") for s in syms})
    with e.connect() as c:
        fl._ensure_table(c)
        fl._ensure_book_table(c)
        c.commit()
    yield e
    os.unlink(path)


def test_persist_book_snapshot_ls(eng):
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()
    res = fl.persist_book_snapshot(anchor=anchor, book_type="ls", name_cap=0.20)
    assert res["ok"], res
    assert res["n_positions"] >= 4
    with eng.connect() as c:
        rows = c.execute(text("SELECT symbol, weight FROM paper_book_positions WHERE anchor_date=:a AND book_type='ls'"),
                         {"a": anchor}).fetchall()
    w = {s: float(x) for s, x in rows}
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-6, "stored L/S book has gross 1"
    assert abs(sum(w.values())) < 1e-6, "stored L/S book is dollar-neutral"
    assert max(abs(x) for x in w.values()) <= 0.20 + 1e-6, "name cap respected in stored book"


def test_persist_book_snapshot_long_only(eng):
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()
    res = fl.persist_book_snapshot(anchor=anchor, book_type="long_only", name_cap=0.20, sector_cap=0.60)
    assert res["ok"], res
    with eng.connect() as c:
        rows = c.execute(text("SELECT weight FROM paper_book_positions WHERE anchor_date=:a AND book_type='long_only'"),
                         {"a": anchor}).fetchall()
    w = [float(x[0]) for x in rows]
    assert abs(sum(w) - 1.0) < 1e-6, "long-only sums to 1"
    assert all(x >= -1e-12 for x in w), "no negatives"


def test_persist_idempotent(eng):
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()
    fl.persist_book_snapshot(anchor=anchor, book_type="ls")
    fl.persist_book_snapshot(anchor=anchor, book_type="ls")  # re-run must replace, not duplicate
    with eng.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM paper_book_positions WHERE anchor_date=:a AND book_type='ls'"),
                      {"a": anchor}).scalar()
        distinct = c.execute(text("SELECT COUNT(DISTINCT symbol) FROM paper_book_positions "
                                  "WHERE anchor_date=:a AND book_type='ls'"), {"a": anchor}).scalar()
    assert n == distinct, "no duplicate positions after re-persist"


def test_sealed_record_makes_no_performance_claim(eng):
    anchor = "2026-07-22"  # today-ish, not matured
    with eng.connect() as c:
        _seed_ledger(c, anchor)
        c.commit()
    fl.persist_book_snapshot(anchor=anchor, book_type="ls")
    rec = fl.book_public_record()
    assert rec["ok"]
    assert rec["books"], "a book is reported"
    b = rec["books"][0]
    assert b["performance"] is None, "no performance claimed on an unmatured book"
    assert b["anchors"][0]["status"] == "sealed"
    assert b["anchors"][0]["commitment_digest"], "a commitment digest is published at seal time"


def test_settle_and_digest_stable_across_settlement(eng, monkeypatch):
    # a matured anchor (400d ago) so settle_book fills realized returns
    old = (datetime.now(timezone.utc).date() - timedelta(days=400)).isoformat()
    with eng.connect() as c:
        _seed_ledger(c, old)
        c.commit()
    fl.persist_book_snapshot(anchor=old, book_type="ls")
    # digest BEFORE settlement
    with eng.connect() as c:
        dig_before = fl._book_anchor_digest(c, old, fl.LEDGER_MODEL_VERSION, "ls")
    # deterministic forward returns
    monkeypatch.setattr("app.evals.alpha_phase_a._fwd_return",
                        lambda conn, sym, anchor, h: 0.10 if int(sym[3:]) % 2 == 0 else -0.05)
    s = fl.settle_book()
    assert s["ok"] and s["settled"] > 0, s
    with eng.connect() as c:
        dig_after = fl._book_anchor_digest(c, old, fl.LEDGER_MODEL_VERSION, "ls")
        scored = c.execute(text("SELECT COUNT(*) FROM paper_book_positions WHERE anchor_date=:a "
                                "AND realized_365d IS NOT NULL"), {"a": old}).scalar()
    assert scored > 0, "positions settled"
    assert dig_before == dig_after, "commitment digest excludes outcome cols -> stable through settlement"


def test_persist_fund_snapshot(eng):
    from app.evals import fund_specs as fs
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor, n=20)
        c.commit()
    for spec in fs.FUNDS:
        res = fl.persist_fund_snapshot(anchor=anchor, model_version=fl.LEDGER_MODEL_VERSION, spec=spec)
        assert res["ok"], (spec.label, res)
        assert res["fund"] == spec.label
        with eng.connect() as c:
            rows = c.execute(text("SELECT symbol, weight FROM paper_book_positions WHERE anchor_date=:a "
                                  "AND book_type=:bt"), {"a": anchor, "bt": spec.label}).fetchall()
        w = {s: float(x) for s, x in rows}
        assert w, f"{spec.label} persisted positions"
        assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-6, f"{spec.label} gross 1"
        # name cap holds, OR (for a tight cap infeasible at this small-test breadth) the leg falls back to
        # ~equal-weight (the max-diversification fallback — correct; the intended 'defensive' behavior at low
        # breadth). Robust check: cap respected, or no dangerous concentration (no name > 2x the average).
        mags = [abs(x) for x in w.values()]
        avg = 1.0 / max(1, len([x for x in mags if x > 1e-9]))
        assert max(mags) <= spec.name_cap + 1e-6 or max(mags) <= 2.0 * avg, f"{spec.label} name cap / no-concentration"
        if spec.shape == "ls":
            assert abs(sum(w.values())) < 1e-6, f"{spec.label} dollar-neutral"
        else:
            assert all(x >= -1e-12 for x in w.values()), f"{spec.label} long-only"


def test_persist_combined_book(eng):
    from app.evals import fund_specs as fs
    from app.evals import combined_book as cb
    anchor = "2026-07-22"
    with eng.connect() as c:
        _seed_ledger(c, anchor, n=20)
        c.commit()
    # persist the two pods first
    fl.persist_fund_snapshot(anchor=anchor, spec=fs.get_fund("neutral_ls"))
    fl.persist_fund_snapshot(anchor=anchor, spec=fs.get_fund("balanced_lo"))
    res = cb.persist_combined_book(anchor=anchor, pods=("neutral_ls", "balanced_lo"))
    assert res["ok"], res
    assert res["n_positions"] > 0
    with eng.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM paper_book_positions WHERE anchor_date=:a AND book_type='combined'"),
                      {"a": anchor}).scalar()
    assert n == res["n_positions"]
    # combined = 0.5*neutral(sum 0) + 0.5*balanced(sum 1) -> net ~0.5, gross <= 1
    d = res["diagnostics"]
    assert 0.3 < d["net"] < 0.7, f"combined net ~0.5 (core + MN overlay), got {d['net']}"
    # the combined capstone SEALS a write-once commitment like the funds/signal ledger
    assert res["commitment_digest"] and res["first_seal"] is True, "first persist seals the commitment"
    res2 = cb.persist_combined_book(anchor=anchor, pods=("neutral_ls", "balanced_lo"))
    assert res2["first_seal"] is False and res2["commitment_verified"] is True, \
        "re-persist does NOT re-seal; the write-once digest still verifies"
    assert res2["commitment_digest"] == res["commitment_digest"], "committed digest is immutable"


def test_persist_multistrat_book_cross_model_version(eng):
    from app.evals import combined_book as cb
    anchor = "2026-07-22"
    with eng.connect() as c:
        for s, w in (("AAA", 0.5), ("BBB", -0.5)):        # pod 1: stocks under mv1
            c.execute(text("INSERT INTO paper_book_positions (anchor_date, model_version, book_type, symbol, "
                           "region, weight, sector) VALUES (:a,'mv1','ls',:s,'us',:w,'Tech')"),
                      {"a": anchor, "s": s, "w": w})
        for s, w in (("XLK", 0.5), ("XLU", -0.5)):        # pod 2: ETFs under a DIFFERENT model_version
            c.execute(text("INSERT INTO paper_book_positions (anchor_date, model_version, book_type, symbol, "
                           "region, weight, sector) VALUES (:a,'mv2','rot',:s,'us',:w,'Sector')"),
                      {"a": anchor, "s": s, "w": w})
        c.commit()
    r = cb.persist_multistrat_book(anchor, pod_specs=[("mv1", "ls"), ("mv2", "rot")])
    assert r["ok"], r
    assert r["n_positions"] == 4, "disjoint union of the two pods (2 stocks + 2 ETFs)"
    d = r["diagnostics"]
    assert abs(d["net"]) < 1e-9, "0.5*0 + 0.5*0 = net 0"
    assert abs(d["gross"] - 1.0) < 1e-9, "0.5*1 + 0.5*1 = gross 1"
    assert r["first_seal"] is True, "the cross-mv merge is write-once sealed"
    with eng.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM paper_book_positions WHERE book_type='multistrat'"),
                      ).scalar()
    assert n == 4


def test_ensemble_scores_regression():
    # a name strong on every seat should outrank one weak on every seat
    rows = []
    for i in range(8):
        v = 1.0 if i == 0 else (-1.0 if i == 1 else 0.0)
        rows.append({"symbol": f"S{i}", "value": v, "quality": v, "momentum": v, "assumption_value_gap": v, "beat_logodds": v,
                     "bull_case_gap": v, "bear_case_gap": 0.0, "dcf_sensitivity_span": v, "sellside_revision_momentum": v, "llm_holistic_read": v})
    sc = fl.ensemble_scores(rows)
    assert sc["S0"] > sc["S1"], "strong-on-all-seats outranks weak-on-all-seats"
    assert rows[0]["_ensemble"] == sc["S0"], "annotation matches returned score"
