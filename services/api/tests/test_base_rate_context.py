"""The outside view reaches the Lead Analyst.

26,194 cohort cells measure what each reference class actually went on to
deliver, and nothing on the product path consulted them. Growth was chosen from
model judgement anchored on trailing CAGR — a variable whose predictive power is
cohort-dependent and often near zero:

    Technology x size-decile-9   rev_cagr  r = +0.16 (1y) +0.25 (3y) +0.26 (5y)
    Consumer Defensive x d9      rev_cagr  r = -0.01 (1y) -0.14 (3y) -0.20 (5y)
    margin_delta, both cohorts   r ~ 0.89-0.93 at 1y

Probed on the audited MSFT run, every scenario sat in the right tail of its
cohort — bear at the 85th percentile, base 91st, bull 92nd. Whether that is
right is a judgement; that it is invisible was the defect.
"""
from __future__ import annotations

import inspect
from unittest.mock import patch

import pytest

from app.engines import base_rate_context as brc

COHORT = {"sector": "Technology", "size_decile": 9, "growth_quintile": 3,
          "margin_tercile": 2, "roic_quintile": 4}
HIST = {"latest_revenue": 281.7e9, "rev_cagr_5y": 0.138, "sector": "Technology"}


def _prior(mean, sd, r, n=52, level="size", fell_back=False):
    return {"mean": mean, "sd": sd, "r_direct": r, "n": n,
            "cohort_level": level, "fell_back": fell_back}


def _patched(**kw):
    m = patch.multiple(
        "app.engines.expectations.base_rate_engine",
        _load_breakpoints=lambda conn, **k: {"stub": True},
        assign_cohort=lambda h, bp: COHORT,
        **kw,
    )
    return m


def test_priors_report_persistence_not_just_a_mean():
    """`r_direct` is the load-bearing number — it says whether the trailing rate
    is evidence at all. A prior without it invites anchoring on noise."""
    with _patched(get_prior=lambda c, m, h, conn=None, **k: _prior(0.012, 0.171, 0.259)):
        out = brc.cohort_priors("MSFT", conn=object(), historical=HIST)
    assert out["cohort"] == COHORT
    assert out["drivers"]["rev_cagr"]["5y"]["r_direct"] == 0.259
    assert out["drivers"]["rev_cagr"]["5y"]["n"] == 52


def test_score_records_the_signed_departure_from_the_base_rate():
    """Not a percentile alone: the signed gap is what a later ledger marks when
    asking whether departing from the outside view paid."""
    def _score(value, cohort, metric, horizon, conn=None):
        return {"percentile": 0.907, "mean": 0.0124, "sd": 0.171,
                "r_direct": 0.259, "n": 52, "cohort_level": "size",
                "low_confidence": False}
    with _patched(score_driver=_score):
        out = brc.score_assumptions(
            "MSFT", {"base": {"growth_cagr": 0.138}}, conn=object(), historical=HIST)
    h5 = out["by_scenario"]["base"]["vs_cohort"]["5y"]
    assert h5["percentile"] == 0.907
    assert h5["departure_pp"] == pytest.approx(12.56, abs=0.01)


def test_a_bear_case_in_the_right_tail_is_visible():
    """The finding on the audited run: the 'pessimistic' scenario still assumed
    growth better than 85% of the reference class. That should be legible."""
    def _score(value, cohort, metric, horizon, conn=None):
        return {"percentile": 0.854, "mean": 0.0124, "sd": 0.171,
                "r_direct": 0.259, "n": 52, "cohort_level": "size",
                "low_confidence": False}
    with _patched(score_driver=_score):
        out = brc.score_assumptions(
            "MSFT", {"bear": {"growth_cagr": 0.085}}, conn=object(), historical=HIST)
    assert out["by_scenario"]["bear"]["vs_cohort"]["5y"]["percentile"] > 0.8


def test_briefing_states_the_cohort_and_what_r_means():
    with _patched(get_prior=lambda c, m, h, conn=None, **k: _prior(0.012, 0.171, 0.259)):
        text = brc.briefing_block("MSFT", conn=object(), historical=HIST)
    assert "Technology" in text and "size decile 9" in text
    assert "persistence r=0.259" in text
    assert "not evidence" in text, "the prompt must say what a low r implies"


def test_briefing_says_margins_are_the_better_evidenced_call():
    with _patched(get_prior=lambda c, m, h, conn=None, **k: _prior(-0.008, 0.116, 0.893, n=93)):
        text = brc.briefing_block("MSFT", conn=object(), historical=HIST)
    assert "more persistent than growth" in text


def test_thin_cohorts_are_flagged_not_hidden():
    with _patched(get_prior=lambda c, m, h, conn=None, **k: _prior(0.012, 0.171, 0.259, fell_back=True)):
        text = brc.briefing_block("MSFT", conn=object(), historical=HIST)
    assert "thin cell" in text, "a widened fallback cohort must say so"


def test_degrades_to_none_without_breakpoints():
    """No cohort means the run proceeds unregularized, exactly as before."""
    with patch("app.engines.expectations.base_rate_engine._load_breakpoints",
               lambda conn, **k: None):
        assert brc.cohort_priors("MSFT", conn=object(), historical=HIST) is None
        assert brc.briefing_block("MSFT", conn=object(), historical=HIST) is None


def test_never_raises_on_a_broken_engine():
    with patch("app.engines.expectations.base_rate_engine._load_breakpoints",
               side_effect=RuntimeError("boom")):
        assert brc.cohort_priors("X", conn=object(), historical=HIST) is None
        assert brc.score_assumptions("X", {"base": {"growth_cagr": 0.1}},
                                     conn=object(), historical=HIST) is None


def test_the_flag_turns_it_off_cleanly(monkeypatch):
    monkeypatch.setattr(brc, "BASE_RATE_CONTEXT_ENABLED", False)
    assert brc.cohort_priors("MSFT", conn=object(), historical=HIST) is None


# --- wiring: an engine with no caller is indistinguishable from a broken one ---

def test_the_prompt_receives_the_outside_view_before_numbers_are_chosen():
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    assert "base_rate_section" in src
    i, j = src.find("base_rate_section = "), src.find("initial_message = (")
    assert 0 < i < j, "the block must be built BEFORE the message that carries it"
    assert 'f"{base_rate_section}"' in src, "built but never interpolated"


def test_persist_records_where_the_assumptions_landed():
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    assert 'checklist["assumptions_vs_cohort"]' in src
