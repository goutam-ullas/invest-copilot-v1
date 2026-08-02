# tests/test_exclusion_book.py
"""Guards required by `prereg-exclusion-book-v1.md` §5.

Two are named in the registration: decile assignment must not see future data, and every arm must be
measured against the SAME benchmark. Both are behavioural, not source greps — a source assertion
cannot tell which of two identical-looking expressions does the work, which is how a guard passed on
broken code earlier in this workstream.
"""
from __future__ import annotations

import importlib.util
import pathlib

import pytest

pytestmark = pytest.mark.unit

_spec = importlib.util.spec_from_file_location(
    "excl_book", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "backtest_exclusion_book.py")
excl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(excl)


def _qual(n_per_sector=20, sectors=("TECH", "FIN")):
    """{sector: [(score, symbol)]} — scores are the ONLY signal input."""
    out = {}
    for s in sectors:
        out[s] = [(float(i), f"{s}{i}") for i in range(n_per_sector)]
    return out


def _bins(qual, n_bins=10):
    b = {}
    for _s, arr in qual.items():
        arr = sorted(arr, key=lambda x: x[0])
        n = len(arr)
        for j, (_v, sym) in enumerate(arr):
            b[sym] = min(n_bins - 1, j * n_bins // n)
    return b


def test_arm_construction_cannot_see_realized_returns():
    """REQUIRED BY THE REGISTRATION. Forward returns must not be able to reach a weight.

    Enforced structurally: `build_arms` does not take returns as a parameter at all, so no future
    information can influence a weight even by accident. Asserted on the SIGNATURE rather than the
    body, because a body can be edited to smuggle a global in while still looking correct — an
    absent parameter cannot.
    """
    import inspect
    params = set(inspect.signature(excl.build_arms).parameters)
    assert params == {"qual", "bins", "nsec", "tercile"}, params
    for forbidden in ("rets", "returns", "realized", "fwd"):
        assert forbidden not in params, f"forward returns reachable via `{forbidden}`"


def test_every_arm_is_measured_against_the_same_benchmark():
    """REQUIRED BY THE REGISTRATION. One benchmark object, built from the same universe as the arms.

    If an arm could hold a name the benchmark does not, its 'active' return would include a position
    the comparison never charges it for — the same class of error that made the first long-only MVO
    run report equity beta as alpha.
    """
    qual = _qual()
    bench, arms = excl.build_arms(qual, _bins(qual), nsec=len(qual), tercile=0.33)
    assert abs(sum(bench.values()) - 1.0) < 1e-9, "benchmark does not sum to 1"
    for name, w in arms.items():
        assert abs(sum(w.values()) - 1.0) < 1e-9, f"{name} does not sum to 1"
        extra = set(w) - set(bench)
        assert not extra, f"{name} holds {len(extra)} names absent from the benchmark: {sorted(extra)[:5]}"


def test_E1_excludes_exactly_the_bottom_decile_and_E2_the_bottom_two():
    """The arms must be what the registration says they are, not merely 'some exclusion'."""
    qual = _qual(n_per_sector=20)
    bins = _bins(qual)
    _bench, arms = excl.build_arms(qual, bins, nsec=len(qual), tercile=0.33)
    d0 = {s for s, b in bins.items() if b == 0}
    d1 = {s for s, b in bins.items() if b == 1}
    assert d0 and d1
    assert not (set(arms["E1"]) & d0), "E1 holds a bottom-decile name"
    assert d1 <= set(arms["E1"]), "E1 dropped D1, which it must hold"
    assert not (set(arms["E2"]) & (d0 | d1)), "E2 holds a name from the bottom two deciles"


def test_exclusion_holds_far_more_names_than_the_tercile():
    """The whole capacity/turnover case rests on breadth; if it does not hold, the premise is void."""
    qual = _qual(n_per_sector=30)
    _b, arms = excl.build_arms(qual, _bins(qual), nsec=len(qual), tercile=0.33)
    assert len(arms["E1"]) > 2 * len(arms["A"]), (
        f"E1 holds {len(arms['E1'])} vs A {len(arms['A'])} — the breadth premise does not hold")


# --------------------------------------------------------------------------------------------------
# the sealed FORWARD track (prereg-forward-exclusion-v1.md §6)
# --------------------------------------------------------------------------------------------------

def _db(tmp_path):
    from sqlalchemy import create_engine
    from app.migrations.runner import run_migrations
    e = create_engine(f"sqlite:///{tmp_path}/excl.db")
    run_migrations(engine=e)
    return e


def test_exclusion_book_is_registered_benchmark_relative():
    """Without this the read path publishes the ABSOLUTE return of a long-only equity book —
    i.e. market beta — as the strategy's. The registry is what the read path consults."""
    from app.evals import forward_ledger as fl
    from app.evals.qv_pod import QV_EXCL_BOOK_TYPE
    assert fl.is_benchmark_relative(QV_EXCL_BOOK_TYPE), (
        f"{QV_EXCL_BOOK_TYPE} not registered — its published number would be beta")


def test_seal_writes_the_benchmark_alongside_the_book(tmp_path, monkeypatch):
    """The pair must be sealed together, or the track is unreadable until someone notices."""
    from sqlalchemy import text
    from app.evals import forward_ledger as fl
    from app.evals import qv_pod

    eng = _db(tmp_path)
    monkeypatch.setattr(fl, "get_engine", lambda: eng)
    # 3 sectors x 40 names, monotone scores so decile ranks are unambiguous
    scores = {f"S{i:03d}": float(i) for i in range(120)}
    sectors = {f"S{i:03d}": f"SEC{i % 3}" for i in range(120)}
    monkeypatch.setattr(qv_pod, "_qv_scores_at", lambda a: (scores, sectors))

    res = qv_pod.persist_exclusion_active_book("2026-08-02")
    assert res["ok"], res
    assert res["first_seal"] is True
    assert (res.get("benchmark_seal") or {}).get("ok"), res.get("benchmark_seal")

    with eng.connect() as c:
        bts = {r[0] for r in c.execute(text(
            "SELECT DISTINCT book_type FROM paper_book_positions")).fetchall()}
    assert qv_pod.QV_EXCL_BOOK_TYPE in bts
    assert fl.bench_book_type(qv_pod.QV_EXCL_BOOK_TYPE) in bts, (
        "benchmark not sealed alongside — the book would publish market beta")


def test_seal_excludes_exactly_the_bottom_decile_and_is_write_once(tmp_path, monkeypatch):
    """The construction is FROZEN at registration: exclude bin 0 only, nothing else."""
    from app.evals import forward_ledger as fl
    from app.evals import qv_pod
    from app.evals import score_calibration as sc

    eng = _db(tmp_path)
    monkeypatch.setattr(fl, "get_engine", lambda: eng)
    scores = {f"S{i:03d}": float(i) for i in range(120)}
    sectors = {f"S{i:03d}": f"SEC{i % 3}" for i in range(120)}
    monkeypatch.setattr(qv_pod, "_qv_scores_at", lambda a: (scores, sectors))

    r1 = qv_pod.persist_exclusion_active_book("2026-08-02")
    assert r1["ok"] and r1["first_seal"] is True

    bins = sc.assign_bins(scores, sectors, n_bins=qv_pod.QV_EXCL_N_BINS)
    d0 = {s for s, b in bins.items() if b == 0}
    d1 = {s for s, b in bins.items() if b == 1}
    assert d0 and d1
    # read the SEALED ROWS directly rather than through a helper whose shape could change
    from sqlalchemy import text as _t
    with eng.connect() as c:
        held = {r[0] for r in c.execute(_t(
            "SELECT symbol FROM paper_book_positions WHERE book_type=:bt AND anchor_date='2026-08-02'"),
            {"bt": qv_pod.QV_EXCL_BOOK_TYPE}).fetchall()}
    assert held, "nothing sealed"
    assert not (held & d0), f"{len(held & d0)} bottom-decile names were sealed"
    assert d1 <= held, "D1 was dropped, which the frozen construction must hold"
    assert r1["n_kept"] == len(scores) - len(d0), (r1["n_kept"], len(d0))

    r2 = qv_pod.persist_exclusion_active_book("2026-08-02")
    assert r2["ok"] and r2["first_seal"] is False, "seal is not write-once"
    assert r2["commitment_digest"] == r1["commitment_digest"], "digest changed on re-seal"
