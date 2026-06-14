"""Tests for engagement_notifier — the trust-based event→notification
chokepoint. Verifies the four guardrails: held/watched scoping, the
weekly cap, per-symbol dedup, and advice/price-free framing.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.engagement_notifier as en
import app.engines.notifications as notif
import app.engines.thesis_health as th
import app.engines.analysis_eligibility as elig


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    # The watchlist_items migration uses Postgres-only `DEFAULT now()`
    # (wrapped in _safe), so it no-ops on SQLite. Create a SQLite-safe
    # equivalent so the watch path is exercised in tests (prod has it).
    with eng.connect() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS watchlist_items ("
            "  watchlist_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, "
            "  symbol TEXT NOT NULL, region TEXT NOT NULL DEFAULT 'us', "
            "  notes TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, "
            "  updated_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        ))
        conn.commit()
    return eng


@pytest.fixture
def wired(db_engine, monkeypatch):
    """Point every engine the notifier touches at the temp DB, enable the
    flag, and neutralise the IPO filter (no DB dependency in tests)."""
    monkeypatch.setattr(en, "get_engine", lambda: db_engine)
    monkeypatch.setattr(notif, "get_engine", lambda: db_engine)
    monkeypatch.setattr(th, "get_engine", lambda: db_engine)
    monkeypatch.setattr(en, "EVENT_NOTIFY_ENABLED", True)
    monkeypatch.setattr(th, "THESIS_HEALTH_ENABLED", True, raising=False)
    monkeypatch.setattr(elig, "_is_ipo_symbol", lambda s, r="us": False)
    return db_engine


def _hold(eng, user_id, symbol, qty=10.0):
    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO portfolio_positions (account_id, symbol, user_id, qty) "
                "VALUES (:acc, :sym, :uid, :qty)"
            ),
            {"acc": f"acc-{user_id}", "sym": symbol, "uid": user_id, "qty": qty},
        )
        conn.commit()


def _watch(eng, user_id, symbol, region="us"):
    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO watchlist_items (watchlist_id, user_id, symbol, region) "
                "VALUES (:wid, :uid, :sym, :reg)"
            ),
            {"wid": str(uuid.uuid4()), "uid": user_id, "sym": symbol, "reg": region},
        )
        conn.commit()


def _symbols_notified(user_id):
    return sorted(
        n["payload"].get("symbol")
        for n in notif.list_for_user(user_id)
        if n["kind"] == en.MATERIAL_KIND
    )


def test_disabled_emits_nothing(wired, monkeypatch):
    monkeypatch.setattr(en, "EVENT_NOTIFY_ENABLED", False)
    _hold(wired, "u1", "AAPL")
    res = en.maybe_notify_material_events({"earnings": ["AAPL"]})
    assert res.get("skipped") is True
    assert _symbols_notified("u1") == []


def test_scopes_to_held_or_watched_only(wired, monkeypatch):
    monkeypatch.setattr(en, "EVENT_NOTIFY_MAX_PER_WEEK", 5)
    _hold(wired, "u1", "AAPL")
    _watch(wired, "u1", "MSFT")
    # NVDA triggers but u1 neither holds nor watches it → must be ignored.
    res = en.maybe_notify_material_events(
        {"earnings": ["AAPL"], "rating_change": ["MSFT"], "price_move": ["NVDA"]}
    )
    assert res["ok"] is True
    assert _symbols_notified("u1") == ["AAPL", "MSFT"]


def test_weekly_cap_enforced(wired, monkeypatch):
    monkeypatch.setattr(en, "EVENT_NOTIFY_MAX_PER_WEEK", 1)
    _hold(wired, "u1", "AAPL")
    _hold(wired, "u1", "MSFT")
    en.maybe_notify_material_events({"earnings": ["AAPL", "MSFT"]})
    # Only one slot this week.
    assert len(_symbols_notified("u1")) == 1


def test_per_symbol_dedup(wired, monkeypatch):
    monkeypatch.setattr(en, "EVENT_NOTIFY_MAX_PER_WEEK", 5)
    _hold(wired, "u1", "AAPL")
    en.maybe_notify_material_events({"earnings": ["AAPL"]})
    # Same symbol fires again within the dedup window → no second notice.
    en.maybe_notify_material_events({"price_move": ["AAPL"]})
    assert _symbols_notified("u1") == ["AAPL"]  # exactly one


def test_framing_has_no_price_or_urgency_tokens(wired, monkeypatch):
    monkeypatch.setattr(en, "EVENT_NOTIFY_MAX_PER_WEEK", 5)
    _hold(wired, "u1", "AAPL")
    en.maybe_notify_material_events({"earnings": ["AAPL"], "rating_change": ["AAPL"]})
    items = [n for n in notif.list_for_user("u1") if n["kind"] == en.MATERIAL_KIND]
    assert items
    banned = ["$", "%", "!", "▲", "▼", "buy", "sell", "alert", "urgent"]
    for it in items:
        text_blob = (it["payload"].get("headline", "") + " " + it["payload"].get("body", "")).lower()
        for tok in banned:
            assert tok not in text_blob, f"banned token {tok!r} in: {text_blob}"
        # the heads-up carries the action affordances the UI needs
        assert "action_hint" in it["payload"]
        assert "no_action_needed" in it["payload"]


def test_no_users_no_emit(wired):
    # Symbol triggers but nobody holds/watches it.
    res = en.maybe_notify_material_events({"earnings": ["TSLA"]})
    assert res["ok"] is True
    assert res["notified"] == 0


def test_empty_triggers(wired):
    res = en.maybe_notify_material_events({})
    assert res["ok"] is True
    assert res["notified"] == 0
