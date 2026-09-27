"""The policy statement as a document.

The risk here is not a crash — it is voice. Every line of this document is
supposed to be the user's own: I will hold, I decided, I will act. A renderer
that slips into the second person turns a record someone wrote for themselves
into a recommendation somebody made to them, which is both the wrong product
and the wrong side of the advice perimeter.
"""

from __future__ import annotations

import re

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import ips as ips_engine


CURRENT = {
    "id": 2, "version": 2,
    "target": {"weights": {"global_equity": 0.55, "nominal_bonds": 0.25,
                           "gold": 0.10, "cash": 0.10}},
    "evidence": {
        "live_decision_impact": {"currency": "USD"},
        "decision_record": {
            "statement": "I will hold META at no more than 15.0% of this portfolio.",
            "estimated_tax_cost": 4200,
            "personal_note": "I can take a year to complete this route.",
            "evidence_used": [{
                "label": "META operating evidence",
                "detail": "Latest growth remains below what the price needs.",
                "source": "Decision-specific company read",
            }],
            "alternatives_considered": [
                {"id": "hold", "label": "Hold at the current size", "selected": False,
                 "consequence": "Retains the current concentration."},
                {"id": "route:1", "label": "Trim now", "selected": True,
                 "consequence": "Reaches the target immediately."},
            ],
        },
    },
    "rationale": "I can live through a 30% fall without selling, and I want the growth.",
    "drift_band_pct": 5.0,
    "review_cadence": "quarterly",
    "revisit": ["If I lose my job", "If the employer stake drops below 10%"],
    "superseded_at": None,
    "created_at": "2026-08-25T10:00:00Z",
}

PRIOR = {
    "id": 1, "version": 1, "target": {"weights": {"global_equity": 0.80, "cash": 0.20}},
    "evidence": {}, "rationale": "Mostly equities, no particular reason.",
    "drift_band_pct": None, "review_cadence": "annual", "revisit": [],
    "superseded_at": "2026-08-25T10:00:00Z", "created_at": "2026-02-01T09:00:00Z",
}


def _patch(monkeypatch, current=CURRENT, history=()):
    """The stub honours `include_history` deliberately.

    A stub that ignores it would make "ask for the history" and "do not" the
    same call, and the renderer could quietly stop asking without any test
    noticing — which is exactly how a versioned policy becomes an overwritten
    one.
    """
    def fake(user_id, plan_id, include_history=True):
        return {
            "ok": True, "plan_id": plan_id, "current": current,
            "history": list(history) if include_history else [],
        }
    monkeypatch.setattr(ips_engine, "get_ips", fake)


def test_the_document_renders_every_section(monkeypatch):
    _patch(monkeypatch, history=[PRIOR])
    result = ips_engine.render_markdown("u1", 7)
    assert result["ok"] is True
    md = result["markdown"]
    for heading in ("# Investment Decision Record", "## Decision", "## What I will hold",
                    "## Why this, and not something else", "## When I will rebalance",
                    "## Evidence used", "## Alternatives considered",
                    "## What would change my mind", "## Personal note", "## What this replaced"):
        assert heading in md, heading


def test_it_is_written_in_the_users_voice(monkeypatch):
    """A statement an adviser writes for a client is advice. One a person writes
    for themselves is a record. The pronouns are the difference."""
    _patch(monkeypatch)
    md = ips_engine.render_markdown("u1", 7)["markdown"]
    assert "This is my decision record" in md
    assert "I will look at this" in md
    assert "I will act when" in md
    # Nothing addresses the reader as someone being advised.
    assert not re.search(r"\byou should\b", md, re.I)
    assert not re.search(r"\bwe recommend\b", md, re.I)


def test_weights_render_as_percentages_in_descending_order(monkeypatch):
    _patch(monkeypatch)
    md = ips_engine.render_markdown("u1", 7)["markdown"]
    rows = [ln for ln in md.splitlines() if ln.startswith("| ") and "%" in ln]
    assert rows[0].startswith("| Global equity | 55.0%")
    values = [float(r.rsplit("| ", 1)[1].rstrip("% |")) for r in rows]
    assert values == sorted(values, reverse=True)


def test_the_drift_band_says_what_inaction_is_for(monkeypatch):
    """The band is a pre-commitment to do nothing inside it. A document that
    prints the number without saying that has recorded a threshold, not a rule."""
    _patch(monkeypatch)
    md = ips_engine.render_markdown("u1", 7)["markdown"]
    assert "5 percentage points" in md
    assert "leave it alone" in md


def test_missing_revisit_conditions_are_named_not_hidden(monkeypatch):
    bare = {**CURRENT, "revisit": []}
    _patch(monkeypatch, current=bare)
    md = ips_engine.render_markdown("u1", 7)["markdown"]
    assert "worth going back to fill in" in md


def test_superseded_versions_are_kept_with_their_reasons(monkeypatch):
    _patch(monkeypatch, history=[PRIOR])
    md = ips_engine.render_markdown("u1", 7)["markdown"]
    assert "**Version 1**" in md
    assert "Mostly equities, no particular reason." in md
    assert "2026-02-01" in md


def test_a_first_version_has_no_replaced_section(monkeypatch):
    _patch(monkeypatch, history=[])
    md = ips_engine.render_markdown("u1", 7)["markdown"]
    assert "## What this replaced" not in md
    assert "Supersedes" not in md


def test_the_filename_carries_the_version(monkeypatch):
    _patch(monkeypatch)
    assert ips_engine.render_markdown("u1", 7)["filename"] == "investment-decision-v2.md"


def test_it_states_that_dawo_has_no_discretion(monkeypatch):
    _patch(monkeypatch)
    md = ips_engine.render_markdown("u1", 7)["markdown"]
    assert "no discretion" in md
    assert "executes nothing" in md


def test_a_missing_statement_passes_the_error_through(monkeypatch):
    monkeypatch.setattr(ips_engine, "get_ips", lambda *a, **k: {"ok": False, "error": "no_ips"})
    assert ips_engine.render_markdown("u1", 7)["error"] == "no_ips"


def test_render_never_raises(monkeypatch):
    def boom(*a, **k): raise RuntimeError("db down")
    monkeypatch.setattr(ips_engine, "get_ips", boom)
    assert ips_engine.render_markdown("u1", 7)["ok"] is False


def test_the_document_does_not_read_as_a_recommendation(monkeypatch):
    _patch(monkeypatch, history=[PRIOR])
    assert_no_recommendation(ips_engine.render_markdown("u1", 7))
