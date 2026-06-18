# tests/test_trim_tax_note.py
"""Tests for the neutral trim/sell tax-context helper (tax_engine)."""
from __future__ import annotations

import app.engines.tax_engine as te


def test_summarize_mixed_short_and_long():
    lots = [
        {"total_gain": 3000.0, "term": "short", "days_to_long_term": 40},
        {"total_gain": 5000.0, "term": "long", "days_to_long_term": 0},
    ]
    s = te.summarize_lots_for_trim(lots)
    assert s["short_term"] == 3000.0 and s["long_term"] == 5000.0
    assert s["total_unrealized"] == 8000.0
    assert s["soonest_days_to_long_term"] == 40
    assert "short-term gain" in s["note"] and "long-term" in s["note"]
    assert "40 days" in s["note"]


def test_summarize_short_only_picks_soonest_gain_lot():
    lots = [
        {"total_gain": 1000.0, "term": "short", "days_to_long_term": 90},
        {"total_gain": 2000.0, "term": "short", "days_to_long_term": 20},
        {"total_gain": -500.0, "term": "short", "days_to_long_term": 5},  # loss → ignored for soonest
    ]
    s = te.summarize_lots_for_trim(lots)
    assert s["short_term"] == 2500.0
    assert s["soonest_days_to_long_term"] == 20  # soonest GAIN lot, not the loss lot
    assert s["loss_lot_count"] == 1
    assert "could offset gains" in s["note"]


def test_summarize_net_loss():
    lots = [{"total_gain": -1200.0, "term": "long", "days_to_long_term": 0}]
    s = te.summarize_lots_for_trim(lots)
    assert s["total_unrealized"] == -1200.0
    assert "loss" in s["note"]


def test_summarize_empty():
    assert te.summarize_lots_for_trim([]) == {}


def test_trim_tax_note_gated_off(monkeypatch):
    monkeypatch.setattr(te, "get_tax_config", lambda uid: {"tax_aware_enabled": False})
    assert te.trim_tax_note("u1", "GOOGL") is None


def test_trim_tax_note_filters_to_symbol(monkeypatch):
    monkeypatch.setattr(te, "get_tax_config", lambda uid: {"tax_aware_enabled": True})
    monkeypatch.setattr(te, "compute_unrealized_gains", lambda uid, account_id=None: {
        "ok": True,
        "positions": [
            {"symbol": "GOOGL", "total_gain": 6000.0, "term": "long", "days_to_long_term": 0},
            {"symbol": "MSFT", "total_gain": 100.0, "term": "short", "days_to_long_term": 10},
        ],
    })
    note = te.trim_tax_note("u1", "googl")
    assert note is not None
    assert note["long_term"] == 6000.0 and note["short_term"] == 0.0
    assert "GOOGL" not in note["note"]  # note is symbol-agnostic prose
    assert "long-term" in note["note"]


def test_trim_tax_note_no_lots(monkeypatch):
    monkeypatch.setattr(te, "get_tax_config", lambda uid: {"tax_aware_enabled": True})
    monkeypatch.setattr(te, "compute_unrealized_gains", lambda uid, account_id=None: {"ok": True, "positions": []})
    assert te.trim_tax_note("u1", "GOOGL") is None
