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
