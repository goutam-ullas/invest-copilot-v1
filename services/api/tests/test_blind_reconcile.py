"""R7 — blind-then-reconcile. The architecture answering F1.

F1 is confirmed on fresh data: the Lead Analyst sits at 9.7% median divergence from
the Street with 9.5% direction disagreement. Prompt-level "ignore the anchor" is
proven cosmetic, so the anchor is WITHHELD instead.
"""
from __future__ import annotations

import inspect

import pytest

from app.evals import arm_sampler as s
from app.evals import arm_registry as ar


def test_the_blind_prompt_contains_no_anchor_slot():
    """The load-bearing property. If {bar} were present the arm would be
    structured:v1 with extra steps."""
    assert "{bar}" not in s._BLIND_PROMPT
    assert "{bar}" in s._STRUCTURED_PROMPT      # the arm it is paired against
    assert "IMPLIES" not in s._BLIND_PROMPT


def test_the_blind_prompt_does_not_MENTION_that_an_anchor_exists():
    """Saying 'we are not showing you the market's expectation' primes the model to
    perform independence, which is the behaviour under test. Absent, not discussed."""
    low = s._BLIND_PROMPT.lower()
    for tell in ("market", "consensus", "street", "implied", "anchor", "price"):
        assert tell not in low, f"the blind prompt leaks the notion of {tell!r}"


def test_blind_and_structured_differ_ONLY_by_the_anchor():
    """Otherwise the comparison measures a prompt rewrite rather than the evidence
    order. Both must ask for the same schema."""
    for key in ("y1_growth", "g_bear", "g_base", "g_bull", "terminal_margin",
                "claims", "citations"):
        assert key in s._BLIND_PROMPT and key in s._STRUCTURED_PROMPT


def test_the_anchor_is_computed_AFTER_the_blind_call():
    """A path by which the anchor could reach the blind call would invalidate the
    whole arm, so ordering is asserted on the source."""
    src = inspect.getsource(s.sample_blind_reconcile)
    blind_at = src.index("_BLIND_PROMPT.format")
    anchor_at = src.index("invert_expectations")
    assert blind_at < anchor_at, "the anchor must be derived only after pass 1"


def test_reconciliation_requires_a_falsifier_and_permits_agreement():
    """A second opinion may agree with the market — what it may not do is leave the
    gap unexplained. And 'I cannot account for it' must be sayable, or the model
    will invent a mechanism to satisfy the schema."""
    p = s._RECONCILE_PROMPT
    assert "falsifier" in p
    assert "sometimes right" in p            # agreement is legitimate
    assert "cannot account" in p             # so is admitting no mechanism


def test_revision_is_measured_not_inferred():
    """An arm that snaps to the anchor once shown it has deferred rather than formed
    a view. `revised_g_base` makes that visible instead of hiding inside a rank
    statistic that a uniform shift would not move."""
    assert "revised_g_base" in s._RECONCILE_PROMPT
    src = inspect.getsource(s.sample_blind_reconcile)
    assert "anchor_pull" in src


def test_anchor_pull_is_a_fraction_of_the_distance_to_the_market():
    """0.0 = held the blind view; 1.0 = moved fully to the anchor."""
    src = inspect.getsource(s.sample_blind_reconcile)
    assert "(rev - g0) / span" in src
    assert "abs(span) > 1e-9" in src, "undefined when the view already equals the anchor"


def test_a_non_invertible_name_is_RECORDED_not_dropped():
    """~1/3 of names are not FCF-invertible by design. Dropping them would bias the
    sample toward exactly the names the kernel can price."""
    src = inspect.getsource(s.sample_blind_reconcile)
    assert "not invertible" in src
    assert src.index("shown_bar is None") < src.index("REVEAL")


def test_deterministic_repricing_is_deliberately_not_an_llm_call():
    """Pass 2 exists in the architecture but adds no information about it: the
    kernel is unchanged, and repricing would import its level bias into a rank
    comparison that is immune to a level offset."""
    d = inspect.getdoc(s.sample_blind_reconcile) or ""
    assert "NOT run here" in d
    r = s.sample_blind_reconcile(symbols=["AAPL"], dry_run=True)
    assert r["calls_per_name"] == 2


def test_the_run_refuses_without_spend_authorization(monkeypatch):
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", False)
    with pytest.raises(ar.SpendNotAuthorized):
        s.sample_blind_reconcile(symbols=["AAPL"])


def test_it_prices_itself_before_running():
    r = s.sample_blind_reconcile(symbols=["A", "B", "C"], dry_run=True)
    assert r["estimate"]["total_usd"] == pytest.approx(3 * 2 * 0.21, abs=0.01)


def test_the_reconcile_prompt_carries_the_UNIT_example():
    """Cost a $8.40 run. The blind prompt says 'decimals only (0.12 = 12%)'; the
    reconcile prompt said only 'decimals only', and 15 of 20 replies came back
    percent-scale (revised_g_base of 850.0 meaning 8.5%). anchor_pull was computed
    across mismatched units and produced values like -622. Every prompt eliciting a
    rate must carry the worked example, not just the word 'decimals'."""
    assert "0.12 = 12%" in s._RECONCILE_PROMPT
    assert "0.12 = 12%" in s._BLIND_PROMPT


def test_every_rate_prompt_states_its_units_the_same_way():
    """A schema is only unambiguous if every prompt that shares it says so
    identically — the drift is what let one of them mean something else."""
    for name, p in (("blind", s._BLIND_PROMPT), ("structured", s._STRUCTURED_PROMPT),
                    ("reconcile", s._RECONCILE_PROMPT)):
        assert "0.12 = 12%" in p, f"{name} prompt does not state its units"
