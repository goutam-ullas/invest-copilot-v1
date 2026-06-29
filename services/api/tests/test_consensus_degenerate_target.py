# tests/test_consensus_degenerate_target.py
"""Regression: a degenerate (zero-dispersion) sell-side price target — where
FMP returns target_mean == target_high == target_low across many analysts —
must never surface as the consensus target. Observed live on NVDA 2026-06
(mean=high=low=$139 across 62 analysts on a $200 BUY-rated stock), which made
the hero's Street-consensus card contradict the BUY rating + the analyst-
captured PT. See consensus_engine._consensus_target_degenerate."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import consensus_engine as ce
from app.engines.consensus_engine import (
    _consensus_target_degenerate,
    _ct_rating_history_full,
    _ct_price_target,
    get_guarded_consensus_target,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _insert(conn, **kw):
    conn.execute(
        text(
            """
            INSERT INTO sell_side_ratings
              (symbol, region, buy_count, hold_count, sell_count,
               strong_buy_count, strong_sell_count, consensus_rating,
               target_mean, target_low, target_high, source, run_ts)
            VALUES (:sym, 'us', :buy, :hold, :sell, :sb, :ss, :cr,
                    :tm, :tl, :th, :src, :ts)
            """
        ),
        kw,
    )


# ---------------------------------------------------------------------------
# _consensus_target_degenerate — pure logic
# ---------------------------------------------------------------------------

def test_degenerate_many_analysts_zero_dispersion():
    # NVDA case: 62 analysts, mean==high==low.
    assert _consensus_target_degenerate(139.0, 139.0, 139.0, 62) is True


def test_healthy_consensus_with_dispersion_is_not_degenerate():
    assert _consensus_target_degenerate(196.0, 200.0, 192.0, 62) is False


def test_single_analyst_zero_dispersion_is_not_degenerate():
    # A legitimately thin 1-analyst name can have mean==high==low.
    assert _consensus_target_degenerate(50.0, 50.0, 50.0, 1) is False


def test_partial_target_is_not_degenerate():
    # Finnhub fallback can give a mean-only target — never degenerate.
    assert _consensus_target_degenerate(139.0, None, None, 62) is False


def test_no_count_zero_dispersion_treated_degenerate():
    # No analyst count available (e.g. raw price_target aggregate): three
    # identical aggregates is itself a strong corruption signal.
    assert _consensus_target_degenerate(139.0, 139.0, 139.0, None) is True


# ---------------------------------------------------------------------------
# read path — _ct_rating_history_full
# ---------------------------------------------------------------------------

def test_rating_history_full_nulls_degenerate_target(db_engine, monkeypatch):
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    now = datetime.now(tz=timezone.utc)
    with db_engine.begin() as conn:
        # Healthy historical snapshot.
        _insert(
            conn, sym="NVDA", buy=49, hold=7, sell=1, sb=12, ss=0, cr=4.04,
            tm=196.0, tl=192.0, th=200.0, src="fmp",
            ts=(now - timedelta(days=300)).strftime("%Y-%m-%d %H:%M:%S"),
        )
        # Latest snapshot is the corrupt zero-dispersion row.
        _insert(
            conn, sym="NVDA", buy=49, hold=2, sell=1, sb=10, ss=0, cr=4.10,
            tm=139.0, tl=139.0, th=139.0, src="fmp",
            ts=(now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
        )

    with db_engine.connect() as conn:
        rows = _ct_rating_history_full(conn, "NVDA", "us", now, months=12)

    assert len(rows) == 2
    latest = rows[-1]  # chronological ASC → last is the degenerate row
    # Rating mix + buy-share survive; only the corrupt target is suppressed.
    assert latest["consensus_rating"] == pytest.approx(4.10)
    assert latest["buy"] == 49
    assert latest["target_mean"] is None
    assert latest["target_high"] is None
    assert latest["target_low"] is None
    # Healthy historical row keeps its (dispersed) target.
    assert rows[0]["target_mean"] == pytest.approx(196.0)


# ---------------------------------------------------------------------------
# read path — _ct_price_target
# ---------------------------------------------------------------------------

def test_price_target_skips_degenerate_latest_row(db_engine, monkeypatch):
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    # No live snapshot — fall through to daily close anchor (also absent here).
    monkeypatch.setattr(
        "app.data.market_data.fetch_price_snapshot", lambda *a, **kw: None
    )
    now = datetime.now(tz=timezone.utc)
    with db_engine.begin() as conn:
        _insert(
            conn, sym="NVDA", buy=49, hold=7, sell=1, sb=12, ss=0, cr=4.04,
            tm=196.0, tl=192.0, th=200.0, src="fmp",
            ts=(now - timedelta(days=300)).strftime("%Y-%m-%d %H:%M:%S"),
        )
        _insert(
            conn, sym="NVDA", buy=49, hold=2, sell=1, sb=10, ss=0, cr=4.10,
            tm=139.0, tl=139.0, th=139.0, src="fmp",
            ts=(now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
        )

    with db_engine.connect() as conn:
        pt = _ct_price_target(conn, "NVDA", "us")

    assert pt is not None
    # The corrupt $139 latest row is skipped; the healthy $196 row anchors.
    assert pt["average"] == pytest.approx(196.0)
    assert pt["high"] == pytest.approx(200.0)
    assert pt["low"] == pytest.approx(192.0)


def test_price_target_returns_none_when_only_degenerate(db_engine, monkeypatch):
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.data.market_data.fetch_price_snapshot", lambda *a, **kw: None
    )
    now = datetime.now(tz=timezone.utc)
    with db_engine.begin() as conn:
        _insert(
            conn, sym="NVDA", buy=49, hold=2, sell=1, sb=10, ss=0, cr=4.10,
            tm=139.0, tl=139.0, th=139.0, src="fmp",
            ts=(now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
        )

    with db_engine.connect() as conn:
        pt = _ct_price_target(conn, "NVDA", "us")

    assert pt is None


# ---------------------------------------------------------------------------
# shared reader — get_guarded_consensus_target
# ---------------------------------------------------------------------------

def test_guarded_target_table_skips_degenerate_latest(db_engine, monkeypatch):
    """Table fallback: the corrupt $735 latest row is skipped; the healthy
    older row supplies the guarded target."""
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    now = datetime.now(tz=timezone.utc)
    with db_engine.begin() as conn:
        _insert(
            conn, sym="META", buy=40, hold=5, sell=1, sb=15, ss=0, cr=4.20,
            tm=827.5, tl=720.0, th=950.0, src="fmp",
            ts=(now - timedelta(days=20)).strftime("%Y-%m-%d %H:%M:%S"),
        )
        _insert(
            conn, sym="META", buy=40, hold=5, sell=1, sb=15, ss=0, cr=4.20,
            tm=735.0, tl=735.0, th=735.0, src="fmp",
            ts=(now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
        )

    # prefer_live=False → pure table path, no live FMP call.
    got = get_guarded_consensus_target("META", prefer_live=False)
    assert got is not None
    assert got["mean"] == pytest.approx(827.5)
    assert got["high"] == pytest.approx(950.0)
    assert got["low"] == pytest.approx(720.0)
    assert got["source"] == "sell_side_ratings"


def test_guarded_target_byte_identical_for_healthy_name(db_engine, monkeypatch):
    """A non-degenerate name returns its most-recent row's target verbatim —
    no behavior change vs a raw read."""
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    now = datetime.now(tz=timezone.utc)
    with db_engine.begin() as conn:
        _insert(
            conn, sym="AAPL", buy=30, hold=8, sell=2, sb=10, ss=0, cr=3.90,
            tm=240.0, tl=200.0, th=290.0, src="fmp",
            ts=(now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
        )
    got = get_guarded_consensus_target("AAPL", prefer_live=False)
    assert got["mean"] == pytest.approx(240.0)
    assert got["high"] == pytest.approx(290.0)
    assert got["low"] == pytest.approx(200.0)


def test_guarded_target_none_when_only_degenerate(db_engine, monkeypatch):
    """Only a degenerate row exists and no live value → None (never the triad)."""
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    now = datetime.now(tz=timezone.utc)
    with db_engine.begin() as conn:
        _insert(
            conn, sym="META", buy=40, hold=5, sell=1, sb=15, ss=0, cr=4.20,
            tm=735.0, tl=735.0, th=735.0, src="fmp",
            ts=(now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
        )
    assert get_guarded_consensus_target("META", prefer_live=False) is None


def test_guarded_target_prefers_live_ranged_value(db_engine, monkeypatch):
    """prefer_live=True takes the authoritative ranged value from
    fetch_consensus_signals over a (here stale) table row."""
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    monkeypatch.setattr(ce, "fetch_consensus_signals", lambda sym: {
        "sell_side_pt_mean": 827.5,
        "sell_side_pt_high": 950.0,
        "sell_side_pt_low": 720.0,
        "num_analysts": 61,
    })
    with db_engine.begin() as conn:
        _insert(
            conn, sym="META", buy=40, hold=5, sell=1, sb=15, ss=0, cr=4.20,
            tm=800.0, tl=700.0, th=900.0, src="fmp",
            ts="2026-01-01 00:00:00",
        )
    got = get_guarded_consensus_target("META")
    assert got["mean"] == pytest.approx(827.5)
    assert got["source"] == "fmp_consensus"


def test_guarded_target_skips_degenerate_live_then_falls_back(db_engine, monkeypatch):
    """A degenerate live value is rejected and the reader falls back to the
    most-recent NON-degenerate table row."""
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    monkeypatch.setattr(ce, "fetch_consensus_signals", lambda sym: {
        "sell_side_pt_mean": 735.0,
        "sell_side_pt_high": 735.0,
        "sell_side_pt_low": 735.0,
        "num_analysts": 61,
    })
    with db_engine.begin() as conn:
        _insert(
            conn, sym="META", buy=40, hold=5, sell=1, sb=15, ss=0, cr=4.20,
            tm=827.5, tl=720.0, th=950.0, src="fmp",
            ts="2026-06-20 00:00:00",
        )
    got = get_guarded_consensus_target("META")
    assert got["mean"] == pytest.approx(827.5)
    assert got["source"] == "sell_side_ratings"


# ---------------------------------------------------------------------------
# fetch_consensus_signals self-guards its live FMP value
# ---------------------------------------------------------------------------

def test_fetch_consensus_signals_nulls_degenerate_live_target(db_engine, monkeypatch):
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    # Seed a future-period estimate so the function doesn't bail early.
    future = (datetime.now(tz=timezone.utc) + timedelta(days=120)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts)
            VALUES ('META', 'us', 'annual', :pe, 25.0, 27.0, 23.0, 1.9e11, 61)
        """), {"pe": future})
    # FMP live returns a corrupt zero-dispersion triad.
    monkeypatch.setattr(ce.fmp_client, "get_price_target_consensus", lambda sym: {
        "targetConsensus": 735.0, "targetHigh": 735.0, "targetLow": 735.0,
    })
    sig = ce.fetch_consensus_signals("META")
    assert sig is not None
    assert sig["sell_side_pt_mean"] is None
    assert sig["sell_side_pt_high"] is None
    assert sig["sell_side_pt_low"] is None


# ---------------------------------------------------------------------------
# persist path supersedes stale degenerate rows
# ---------------------------------------------------------------------------

def test_persist_supersedes_existing_degenerate_rows(db_engine, monkeypatch):
    """When FMP delivers a fresh degenerate triad, any older stale-degenerate
    rows for the same symbol get their target fields NULLed so a
    `target_mean IS NOT NULL` read can't resurrect the corrupt value."""
    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    now = datetime.now(tz=timezone.utc)
    with db_engine.begin() as conn:
        # Pre-existing stale degenerate row (written before the guard existed):
        # large analyst count, identical triad.
        _insert(
            conn, sym="META", buy=40, hold=5, sell=1, sb=15, ss=0, cr=4.20,
            tm=735.0, tl=735.0, th=735.0, src="fmp",
            ts=(now - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S"),
        )
        # A legitimately thin single-analyst identical triad must NOT be touched.
        _insert(
            conn, sym="TINYCO", buy=0, hold=0, sell=0, sb=1, ss=0, cr=5.0,
            tm=50.0, tl=50.0, th=50.0, src="fmp",
            ts=(now - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S"),
        )

    # Fresh FMP response for META is itself degenerate; Finnhub supplies counts.
    monkeypatch.setattr(ce.fmp_client, "get_price_target_consensus", lambda sym: {
        "targetConsensus": 735.0, "targetHigh": 735.0, "targetLow": 735.0,
    })
    monkeypatch.setattr(ce.fmp_client, "get_price_targets", lambda sym, limit=20: None)
    monkeypatch.setattr(ce.finnhub, "get_recommendation", lambda sym: {
        "buy": 40, "hold": 5, "sell": 1, "strongBuy": 15, "strongSell": 0,
    })

    with db_engine.connect() as conn:
        ce._persist_sell_side_ratings_fmp("META", conn)
        conn.commit()

    with db_engine.connect() as conn:
        # No non-null META target survives anywhere.
        meta_rows = conn.execute(text(
            "SELECT target_mean, target_low, target_high FROM sell_side_ratings "
            "WHERE symbol = 'META'"
        )).fetchall()
        assert meta_rows, "expected META rows to exist"
        assert all(r[0] is None and r[1] is None and r[2] is None for r in meta_rows)
        # The thin 1-analyst name is left alone.
        tiny = conn.execute(text(
            "SELECT target_mean FROM sell_side_ratings WHERE symbol = 'TINYCO'"
        )).fetchone()
        assert tiny[0] == pytest.approx(50.0)
