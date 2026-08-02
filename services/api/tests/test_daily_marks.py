# tests/test_daily_marks.py
"""Guards for the daily-mark layer.

THE PROPERTY THAT MATTERS MOST is separation: the mark is a revisable monitoring view, the seal is a
write-once commitment, and the mark must never touch the seal. If marking could alter
`paper_book_positions`, the credibility instrument would become editable by a nightly job — which is
the one failure this whole ledger design exists to prevent.

Every guard here is sabotage-tested.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.evals import daily_marks as dm
from app.evals import forward_ledger as fl
from app.migrations.runner import run_migrations

pytestmark = pytest.mark.unit


@pytest.fixture
def eng(tmp_path, monkeypatch):
    e = create_engine(f"sqlite:///{tmp_path}/marks.db")
    run_migrations(engine=e)
    monkeypatch.setattr(fl, "get_engine", lambda: e)
    return e


def _seed(e, *, book_ret=0.10, bench_ret=0.04, bt="qv_active_lo", with_bench=True):
    """A book that rises `book_ret` and a benchmark that rises `bench_ret` over the window."""
    with e.connect() as c:
        fl._ensure_book_table(c)
        pos, px = [], []
        for i in range(10):
            pos.append({"a": "2026-01-02", "mv": "t:v1", "bt": bt, "s": f"S{i}", "w": 0.1})
            px += [{"t": f"S{i}", "d": "2026-01-02", "c": 100.0},
                   {"t": f"S{i}", "d": "2026-02-02", "c": 100.0 * (1 + book_ret)}]
        if with_bench:
            for i in range(10, 20):
                pos.append({"a": "2026-01-02", "mv": "t:v1", "bt": fl.bench_book_type(bt),
                            "s": f"B{i}", "w": 0.1})
                px += [{"t": f"B{i}", "d": "2026-01-02", "c": 50.0},
                       {"t": f"B{i}", "d": "2026-02-02", "c": 50.0 * (1 + bench_ret)}]
        c.execute(text("INSERT INTO paper_book_positions"
                       "(anchor_date,model_version,book_type,symbol,region,weight) "
                       "VALUES(:a,:mv,:bt,:s,'us',:w)"), pos)
        c.execute(text("CREATE TABLE IF NOT EXISTS sharadar_sep "
                       "(ticker TEXT, date TEXT, closeadj REAL)"))
        c.execute(text("INSERT INTO sharadar_sep(ticker,date,closeadj) VALUES(:t,:d,:c)"), px)
        c.commit()


def test_mark_reports_ACTIVE_return_not_absolute(eng):
    """Book +10%, benchmark +4% => the number that matters is +6%, never +10%.

    A long-only equity book's absolute return is market beta; a monitoring surface showing it would
    be tracking the market and calling it the strategy.
    """
    _seed(eng)
    with eng.connect() as c:
        r = dm.mark_book(c, "2026-01-02", "t:v1", "qv_active_lo", "2026-02-02")
    assert r["ok"], r
    assert r["book_return"] == pytest.approx(0.10, abs=1e-6)
    assert r["benchmark_return"] == pytest.approx(0.04, abs=1e-6)
    assert r["active_return"] == pytest.approx(0.06, abs=1e-6), (
        f"active return wrong: {r['active_return']} (should be book 0.10 - benchmark 0.04)")
    assert "ACTIVE" in r["readout"]


def test_mark_REFUSES_when_the_benchmark_is_not_sealed(eng):
    """Without the benchmark leg, `book_return` alone IS market beta. Refuse, don't publish it."""
    _seed(eng, with_bench=False)
    with eng.connect() as c:
        r = dm.mark_book(c, "2026-01-02", "t:v1", "qv_active_lo", "2026-02-02")
    assert r["ok"] is False, f"published an absolute return for a benchmark-relative book: {r}"
    assert r["error"] == "benchmark_not_sealed", r


def test_marking_never_mutates_the_seal(eng):
    """The single most important property: a nightly job must not be able to edit a commitment."""
    _seed(eng)
    with eng.connect() as c:
        before = c.execute(text(
            "SELECT symbol, weight, realized_365d FROM paper_book_positions ORDER BY symbol"
        )).fetchall()
        n_before = c.execute(text("SELECT COUNT(*) FROM paper_book_positions")).scalar()
        dm.mark_book(c, "2026-01-02", "t:v1", "qv_active_lo", "2026-02-02")
        after = c.execute(text(
            "SELECT symbol, weight, realized_365d FROM paper_book_positions ORDER BY symbol"
        )).fetchall()
        n_after = c.execute(text("SELECT COUNT(*) FROM paper_book_positions")).scalar()
    assert before == after, "marking altered the sealed positions"
    assert n_before == n_after, "marking added or removed sealed rows"


def test_mark_at_or_before_its_anchor_is_refused(eng):
    """A mark on the anchor date is a zero dressed up as a monitoring point."""
    _seed(eng)
    with eng.connect() as c:
        for d in ("2026-01-02", "2025-12-01"):
            r = dm.mark_book(c, "2026-01-02", "t:v1", "qv_active_lo", d)
            assert r["ok"] is False and r["error"] == "mark_date_not_after_anchor", (d, r)


def test_partial_price_coverage_is_refused(eng):
    """A mark computed on part of the book is a different book, not a small error."""
    _seed(eng)
    with eng.connect() as c:
        # strip prices for 5 of the 10 held names at the mark date -> 50% priced weight
        c.execute(text("DELETE FROM sharadar_sep WHERE date='2026-02-02' AND ticker IN "
                       "('S0','S1','S2','S3','S4')"))
        c.commit()
        r = dm.mark_book(c, "2026-01-02", "t:v1", "qv_active_lo", "2026-02-02")
    assert r["ok"] is False, f"published a mark on partial coverage: {r}"
    assert r["error"] == "insufficient_price_coverage"
    assert r["priced_weight"] == pytest.approx(0.5, abs=1e-6)


def test_remarking_UPDATES_rather_than_duplicating_or_failing(eng):
    """Marks are revisable (late price corrections), so a re-mark must SUCCEED and overwrite.

    Asserting only the row count is not enough: with `INSERT OR REPLACE` downgraded to a plain
    `INSERT`, the UNIQUE index rejects the second write, the error is swallowed by the never-raises
    contract, and the count is still 1 — so a count-only test passes while re-marking is silently
    broken. This changes the price between the two marks and checks the STORED VALUE moved.
    """
    _seed(eng)
    with eng.connect() as c:
        r1 = dm.mark_book(c, "2026-01-02", "t:v1", "qv_active_lo", "2026-02-02")
        assert r1["ok"] and r1["book_return"] == pytest.approx(0.10, abs=1e-6)

        # a corrected price lands: the book is now +20%, not +10%
        c.execute(text("UPDATE sharadar_sep SET closeadj=120.0 "
                       "WHERE date='2026-02-02' AND ticker LIKE 'S%'"))
        c.commit()
        r2 = dm.mark_book(c, "2026-01-02", "t:v1", "qv_active_lo", "2026-02-02")
        assert r2["ok"], f"re-mark failed instead of updating: {r2}"

        n = c.execute(text("SELECT COUNT(*) FROM paper_book_daily_marks")).scalar()
        stored = c.execute(text("SELECT book_return FROM paper_book_daily_marks")).scalar()
    assert n == 1, f"re-marking duplicated rows: {n}"
    assert stored == pytest.approx(0.20, abs=1e-6), (
        f"stored mark not updated: {stored} (expected the corrected 0.20)")


def test_mark_all_skips_benchmark_row_sets(eng):
    """The benchmark is an input to an active return, not a book to be monitored."""
    _seed(eng)
    out = dm.mark_all("2026-02-02")
    assert out["marked"] >= 1, out
    with eng.connect() as c:
        bts = [r[0] for r in c.execute(text(
            "SELECT DISTINCT book_type FROM paper_book_daily_marks")).fetchall()]
    assert not any(b.endswith(fl.BENCH_SUFFIX) for b in bts), (
        f"benchmark row set marked as its own book: {bts}")


def test_flat_book_records_zero_rather_than_refusing(eng):
    """A book whose every sealed weight is zero is a legitimate STATE, not a failure.

    `long_vol_tail_mt` holds VIXM at weight 0.0 when the tail hedge is stood down, and its return
    genuinely IS zero. Without an explicit branch the gross-weight denominator collapses,
    priced_weight computes as 0.0, and the book is reported as `unsupported_instrument_class` — an
    instrument problem it does not have. That misdiagnosis is what this guards.
    """
    with eng.connect() as c:
        fl._ensure_book_table(c)
        c.execute(text("INSERT INTO paper_book_positions"
                       "(anchor_date,model_version,book_type,symbol,region,weight) "
                       "VALUES('2026-01-02','t:v1','long_vol_tail_mt','VIXM','us',0.0)"))
        c.commit()
        r = dm.mark_book(c, "2026-01-02", "t:v1", "long_vol_tail_mt", "2026-02-02")
    assert r["ok"] is True, f"flat book refused instead of recorded: {r}"
    assert r.get("flat_book") is True
    assert r["book_return"] == 0.0
    assert "FLAT" in r["readout"]
    with eng.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM paper_book_daily_marks")).scalar()
    assert n == 1, "flat mark was not persisted"


def test_futures_price_from_close_but_etfs_still_may_not(eng):
    """'@SYM' futures read `close`; ETFs must NOT — the two rules coexist and must not leak.

    The no-fallback-to-`close` rule exists so an ETF cannot be silently DIVIDEND-BLIND. Futures pay no
    dividends, `close_tr` is never populated for them, and futures_pod/cot_pod both measure off
    `close` — so reading it there is correct AND matches how the book itself is measured. The risk is
    that a fix for futures quietly becomes a general fallback, re-opening the dividend bug: this
    asserts the futures symbol prices while an ETF with only `close` still does not.
    """
    with eng.connect() as c:
        fl._ensure_book_table(c)
        c.execute(text("INSERT INTO paper_book_positions"
                       "(anchor_date,model_version,book_type,symbol,region,weight) VALUES"
                       "('2026-01-02','t:v1','futures_trend','@ES','us',1.0)"))
        c.execute(text("CREATE TABLE IF NOT EXISTS market_price_daily "
                       "(symbol TEXT, region TEXT, ts TEXT, close REAL, close_tr REAL)"))
        # futures: close only, no close_tr (which is how the backfill writes them)
        c.execute(text("INSERT INTO market_price_daily(symbol,region,ts,close,close_tr) VALUES"
                       "('@ES','us','2026-01-02',5000.0,NULL),"
                       "('@ES','us','2026-02-02',5500.0,NULL)"))
        # an ETF with close only must stay UNPRICED — the dividend-blindness rule
        c.execute(text("INSERT INTO market_price_daily(symbol,region,ts,close,close_tr) VALUES"
                       "('SPY','us','2026-01-02',400.0,NULL),"
                       "('SPY','us','2026-02-02',440.0,NULL)"))
        c.commit()

        r = dm.mark_book(c, "2026-01-02", "t:v1", "futures_trend", "2026-02-02")
        assert r["ok"], f"futures book refused: {r}"
        assert r["book_return"] == pytest.approx(0.10, abs=1e-6), r

        px = dm._prices_asof(c, ["@ES", "SPY"], "2026-02-02")
        assert "@ES" in px, "futures symbol not priced from close"
        assert "SPY" not in px, (
            "an ETF was priced from `close` — the dividend-blindness fallback has leaked back in")
