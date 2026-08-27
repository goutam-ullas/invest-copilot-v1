"""A stale price anchor silently skewed every valuation.

`fetch_price_snapshot(max_stored_age_hours=4)` is meant to say "prefer a live
quote over the stored close". But a daily bar is stamped 00:00 UTC, so from
04:00 UTC onward the stored row is always older than four hours and gets
rejected. When no provider then answers, the function returned None — and each
caller substituted its OWN fallback, which is invariably older. The Lead
Analyst batch fell back to `screen_results.price`, a WEEKLY snapshot.

Measured on the 2026-08-27 runs: MSFT valued at $418.57 against a stored close
of $505.43 and a live quote of $505.06 — the anchor was 20.8% low, and every
target, upside and derived view on the row was wrong with it.
"""
from __future__ import annotations

import pytest

from app.data import market_data as md


class _Snap:
    def __init__(self, price, asof_ts, source="store", currency=None):
        self.price = price
        self.asof_ts = asof_ts
        self.source = source
        self.currency = currency


STALE_CLOSE = "2026-08-27T00:00:00+00:00"     # today's bar, >4h old by midday


@pytest.fixture
def no_providers(monkeypatch):
    """Every provider fails — the case that produced the silent fallback."""
    monkeypatch.setattr(md, "_quote_cache_get", lambda k: None)
    monkeypatch.setattr(md, "_quote_cache_set", lambda k, v: None)
    monkeypatch.setattr(md, "_provider_list", lambda region=None: ["polygon", "stooq"])
    monkeypatch.setattr(md, "_snapshot_from_polygon", lambda s, c: None)
    monkeypatch.setattr(md, "_snapshot_from_stooq", lambda s, c: None)
    monkeypatch.setattr(md, "_region_allowed", lambda r: True)
    monkeypatch.setattr(md, "is_international", lambda s: False)
    monkeypatch.setattr(
        md, "_snapshot_from_store",
        lambda sym, region, ccy: _Snap(505.43, STALE_CLOSE))


def test_without_the_opt_in_the_stored_close_is_still_discarded(no_providers):
    """Unchanged for callers that genuinely must have a live quote."""
    assert md.fetch_price_snapshot("MSFT", region="us", max_stored_age_hours=4) is None


def test_the_stored_close_is_returned_rather_than_nothing(no_providers):
    """Returning None does not mean the caller goes without a price — it means
    the caller uses a worse one."""
    snap = md.fetch_price_snapshot(
        "MSFT", region="us", max_stored_age_hours=4, allow_stale_store_fallback=True)
    assert snap is not None
    assert snap.price == 505.43
    # the real age is carried, not disguised as fresh
    assert snap.asof_ts == STALE_CLOSE


def test_a_live_quote_still_wins_over_the_stored_close(monkeypatch, no_providers):
    monkeypatch.setattr(md, "_snapshot_from_polygon",
                        lambda s, c: _Snap(505.06, "2026-08-27T20:00:00+00:00", "polygon"))
    monkeypatch.setattr(md, "_upsert_history_rows", lambda *a, **k: None)
    snap = md.fetch_price_snapshot(
        "MSFT", region="us", max_stored_age_hours=4, allow_stale_store_fallback=True)
    assert snap.price == 505.06
    assert snap.source == "polygon"


def test_a_fresh_store_never_reaches_the_providers(monkeypatch):
    """The tight bound is about preferring live data, not about refusing the
    store when it is current."""
    monkeypatch.setattr(md, "_quote_cache_get", lambda k: None)
    monkeypatch.setattr(md, "_quote_cache_set", lambda k, v: None)
    monkeypatch.setattr(md, "_region_allowed", lambda r: True)
    monkeypatch.setattr(md, "is_international", lambda s: False)
    monkeypatch.setattr(md, "price_is_stale", lambda ts, stale_hours=48: False)
    monkeypatch.setattr(md, "_snapshot_from_store",
                        lambda sym, region, ccy: _Snap(505.43, STALE_CLOSE))

    def _boom(region=None):
        raise AssertionError("providers must not be consulted for a fresh store")
    monkeypatch.setattr(md, "_provider_list", _boom)
    assert md.fetch_price_snapshot(
        "MSFT", region="us", max_stored_age_hours=4).price == 505.43


def test_no_price_at_all_still_returns_none(monkeypatch, no_providers):
    monkeypatch.setattr(md, "_snapshot_from_store", lambda sym, region, ccy: None)
    assert md.fetch_price_snapshot(
        "MSFT", region="us", max_stored_age_hours=4,
        allow_stale_store_fallback=True) is None
