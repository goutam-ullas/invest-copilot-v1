"""Tests for the NEUTRAL-verdict expected_price blended-ladder fallback.

Surfaced 2026-06-29: NEUTRAL verdicts frequently omit the discrete target
ladder (target_low/base/high stay None), so the reconciler never computes
`expected_price` — leaving `checklist.expected_price` null and the symbol-page
hero blank (observed on F and TSM, both NEUTRAL, neither force-accepted). The
blended scenario ladder (`per_scenario_blended_prices`) IS present and is what
the targets are required to match, so `_expected_price_with_fallback` prob-
weights it as a display fallback. It must never override an authoritative value
and never re-derive the view.
"""
from __future__ import annotations

import pytest

from app.engines.lead_analyst import _expected_price_with_fallback


def test_prefers_authoritative_expected_price():
    # When the reconciler already set expected_price, return it untouched —
    # never recompute from the ladder.
    verdict = {
        "expected_price": 123.45,
        "per_scenario_blended_prices": {"bull": 200, "base": 100, "bear": 50},
        "scenario_probabilities": {"bull": 0.3, "base": 0.4, "bear": 0.3},
    }
    assert _expected_price_with_fallback(verdict) == pytest.approx(123.45)


def test_falls_back_to_blended_ladder_F():
    # Real F prod row: blended {bear 11.16, base 15.54, bull 21.04} x
    # {bear .307, base .423, bull .27} -> ~15.68 (vs $14.13 spot). Was blank.
    verdict = {
        "expected_price": None,
        "per_scenario_blended_prices": {"bull": 21.04, "base": 15.54, "bear": 11.16},
        "scenario_probabilities": {"bull": 0.27, "base": 0.423, "bear": 0.307},
    }
    ep = _expected_price_with_fallback(verdict)
    assert ep == pytest.approx(0.27 * 21.04 + 0.423 * 15.54 + 0.307 * 11.16, rel=1e-4)
    assert 15.0 < ep < 16.5


def test_falls_back_to_blended_ladder_TSM():
    # Real TSM prod row: {bear 450, base 520, bull 748} x {.30,.37,.33} -> ~574.
    verdict = {
        "per_scenario_blended_prices": {"bull": 748, "base": 520, "bear": 450},
        "scenario_probabilities": {"bull": 0.33, "base": 0.37, "bear": 0.30},
    }
    ep = _expected_price_with_fallback(verdict)
    assert ep == pytest.approx(0.33 * 748 + 0.37 * 520 + 0.30 * 450, rel=1e-4)


def test_coerces_string_numerics():
    verdict = {
        "per_scenario_blended_prices": {"bull": "748", "base": "520", "bear": "450"},
        "scenario_probabilities": {"bull": "0.33", "base": "0.37", "bear": "0.30"},
    }
    assert _expected_price_with_fallback(verdict) == pytest.approx(574.24, rel=1e-3)


@pytest.mark.parametrize(
    "verdict",
    [
        {},  # nothing
        {"per_scenario_blended_prices": {"bull": 200, "base": 100, "bear": 50}},  # no probs
        {"scenario_probabilities": {"bull": 0.3, "base": 0.4, "bear": 0.3}},  # no ladder
        # partial ladder (missing a leg)
        {
            "per_scenario_blended_prices": {"bull": 200, "base": 100},
            "scenario_probabilities": {"bull": 0.3, "base": 0.4, "bear": 0.3},
        },
        # probs don't sum to ~1 (partial / corrupt) -> refuse to weight
        {
            "per_scenario_blended_prices": {"bull": 200, "base": 100, "bear": 50},
            "scenario_probabilities": {"bull": 0.3, "base": 0.2, "bear": 0.1},
        },
        # non-numeric junk
        {
            "per_scenario_blended_prices": {"bull": "n/a", "base": 100, "bear": 50},
            "scenario_probabilities": {"bull": 0.3, "base": 0.4, "bear": 0.3},
        },
        # blended is not a dict
        {
            "per_scenario_blended_prices": [200, 100, 50],
            "scenario_probabilities": {"bull": 0.3, "base": 0.4, "bear": 0.3},
        },
    ],
)
def test_returns_none_when_unusable(verdict):
    assert _expected_price_with_fallback(verdict) is None


def test_never_raises_on_garbage():
    for bad in (None, 123, "x", [], {"per_scenario_blended_prices": None, "scenario_probabilities": None}):
        v = bad if isinstance(bad, dict) else {}
        assert _expected_price_with_fallback(v) is None


# --- View↔expected-price coherence (_coherent_view) -------------------------

from app.engines.lead_analyst import _coherent_view


def test_coherent_view_flips_TSM_neutral_to_positive():
    # Real TSM: blended {360,530,690} x {.30,.37,.33} -> ~$540 vs $432 spot
    # (+25%) — the ladder-less NEUTRAL must become POSITIVE.
    v = {"per_scenario_blended_prices": {"bull": 690, "base": 530, "bear": 360},
         "scenario_probabilities": {"bull": 0.33, "base": 0.37, "bear": 0.30}}
    assert _coherent_view(v, "NEUTRAL", 432.35) == "POSITIVE"


def test_coherent_view_flips_LLY_neutral_to_negative():
    # Real LLY: expected $1024 vs $1208 spot (-15%) -> NEGATIVE by the rule.
    v = {"expected_price": 1024.33}
    assert _coherent_view(v, "NEUTRAL", 1208.12) == "NEGATIVE"


def test_coherent_view_noop_when_already_coherent():
    # A name whose expected (+3%) already maps to its NEUTRAL view — unchanged.
    v = {"expected_price": 103.0}
    assert _coherent_view(v, "NEUTRAL", 100.0) == "NEUTRAL"


def test_coherent_view_guards_scale_broken_expected_SPCX():
    # Pre-IPO SPCX class: expected $9.95 vs $153 spot (6.5% of spot, far below the
    # 25% band) must NOT fabricate a NEGATIVE — keep the original view.
    v = {"expected_price": 9.95}
    assert _coherent_view(v, "NEUTRAL", 153.23) == "NEUTRAL"


def test_coherent_view_guards_absurd_high_expected():
    # >4x spot is equally untrustworthy — keep the original view.
    v = {"expected_price": 900.0}
    assert _coherent_view(v, "NEUTRAL", 100.0) == "NEUTRAL"


def test_coherent_view_passthrough_when_no_expected_or_spot():
    assert _coherent_view({}, "POSITIVE", 100.0) == "POSITIVE"
    assert _coherent_view({"expected_price": 120.0}, "POSITIVE", None) == "POSITIVE"
    assert _coherent_view({"expected_price": 120.0}, "POSITIVE", 0) == "POSITIVE"


def test_coherent_view_never_raises():
    for bad_v, bad_view, bad_spot in [(None, "NEUTRAL", 100), ("x", "NEUTRAL", 100),
                                       ({"expected_price": "nan"}, "NEUTRAL", "y")]:
        v = bad_v if isinstance(bad_v, dict) else {}
        assert _coherent_view(v, bad_view, bad_spot) in ("POSITIVE", "NEUTRAL", "NEGATIVE")
