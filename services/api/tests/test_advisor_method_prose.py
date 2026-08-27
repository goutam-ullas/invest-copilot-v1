"""The advisor names the method instead of printing an internal identifier.

`triad_source` was appended raw as "Methodology: blended_multi_method" — an
internal token, and one describing a weighted average that is no longer what
the base case rests on.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.engines import advisor
from app.migrations.runner import run_migrations


def _block(monkeypatch, checklist: dict) -> str:
    monkeypatch.setattr(
        advisor, "_sc_load_research_row",
        lambda symbol: {
            "symbol": "MSFT", "analyst_view": "NEUTRAL", "conviction": 58,
            "checklist_json": checklist, "thesis_json": {},
            "target_low": 340.49, "target_base": 352.37, "target_high": 423.52,
            "upside_pct": -0.16, "run_ts": "2026-08-27T00:00:00Z",
        },
    )
    return advisor.build_symbol_context_block("MSFT", is_pro=True) or ""


def test_the_base_case_method_is_named_in_plain_english(monkeypatch):
    out = _block(monkeypatch, {"triad_source": "single_method:dcf"})
    assert "discounted cash flow" in out
    assert "single_method:dcf" not in out, "internal identifier leaked into prose"


def test_the_spread_across_methods_is_stated(monkeypatch):
    out = _block(monkeypatch, {
        "triad_source": "single_method:dcf",
        "valuation_range": {"low": 352.37, "low_method": "dcf",
                            "high": 505.92, "high_method": "forward_pe"},
    })
    assert "$352.37" in out and "$505.92" in out
    assert "forward P/E" in out


def test_a_legacy_blended_row_is_labelled_as_superseded(monkeypatch):
    out = _block(monkeypatch, {"triad_source": "blended_multi_method"})
    assert "legacy weighted blend" in out
    assert "blended_multi_method" not in out


def test_a_row_without_a_triad_source_does_not_raise(monkeypatch):
    """The method-name map is read by the valuation-range block too. Defining
    it inside `if triad_source:` NameErrors on every row that lacks one."""
    out = _block(monkeypatch, {
        "valuation_range": {"low": 352.37, "low_method": "dcf",
                            "high": 505.92, "high_method": "forward_pe"},
    })
    assert "$352.37" in out
