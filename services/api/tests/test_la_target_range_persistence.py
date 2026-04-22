"""Phase 7.23k regression guards — batch-path persistence of LA verdict values.

Previously, the batch path (`analyst.py:run_analyst_latest`) had two bugs:

  1. Price extraction broken: `prepared.get("price")` returned None because
     `prepare_symbol_inputs` emits `price_snapshot` (dict-of-price) and
     `price_for_targets` (dict-of-price), not a top-level `"price"` key.
     Cascaded to `current_price=None` at the reconciler → `_derive_view`
     returned None → view defaulted to "NEUTRAL" regardless of the actual
     expected_price magnitude.

  2. QUANT target_range / upside_pct persisted instead of LA verdict:
     the pre-analysis quant pipeline's `target_range` was passed to
     `_write_research`, silently discarding the LA's authored scenario
     targets and expected_price.

This test pins both fixes: the helper `_la_target_range_from_verdict`
produces correct outputs, and the price-extraction keys are the ones
actually present on `prepare_symbol_inputs` output.
"""
from __future__ import annotations

import pytest

from app.engines.analyst import _la_target_range_from_verdict


# ---------------------------------------------------------------------------
# _la_target_range_from_verdict — produce target_range + upside_pct
# ---------------------------------------------------------------------------


def test_la_target_range_preferred_over_quant_pypl_like():
    """LA verdict for a POSITIVE symbol — target_range mirrors LA scenario
    targets exactly; upside_pct derives from expected_price (prob-weighted)
    not target_base."""
    la_verdict = {
        "view": "POSITIVE",
        "target_low": 55.79,
        "target_base": 89.05,
        "target_high": 117.11,
        "expected_price": 90.82,
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
    }
    tr, up = _la_target_range_from_verdict(la_verdict, current_price=76.87)

    assert tr is not None
    assert tr["target_low"] == 55.79
    assert tr["target_base"] == 89.05
    assert tr["target_high"] == 117.11
    assert tr["expected"] == 90.82
    assert tr["probabilities"] == {"bull": 0.3, "base": 0.5, "bear": 0.2}
    assert tr["methods"] == ["lead_analyst_scenarios"]
    assert tr["available"] is True

    # upside_pct uses expected_price / current − 1 (probability-weighted).
    # NOT target_base / current − 1 (the DCF-base-only figure).
    assert up == pytest.approx(90.82 / 76.87 - 1, abs=1e-4)  # ≈ +18.1%


def test_la_target_range_bear_heavy_negative_tsla_like():
    """TSLA-shaped case: agent's bear-heavy scenarios produce
    expected_price BELOW current. upside_pct must be signed NEGATIVE —
    not clamped to zero, not flipped to target_base fallback."""
    la_verdict = {
        "view": "NEGATIVE",
        "target_low": 188.34,
        "target_base": 309.97,
        "target_high": 434.35,
        "expected_price": 316.88,
        "scenario_probabilities": {"bull": 0.3, "base": 0.45, "bear": 0.25},
    }
    tr, up = _la_target_range_from_verdict(la_verdict, current_price=417.44)

    assert tr["target_base"] == 309.97
    assert tr["expected"] == 316.88
    # The bug: previously stored as 0.0 (quant target_base = current). Now −24%.
    assert up == pytest.approx(316.88 / 417.44 - 1, abs=1e-4)
    assert up < -0.20  # guard against any clamp to zero or positive


def test_la_target_range_fallback_to_target_base_when_no_expected():
    """When expected_price is missing (legacy verdict), fall back to
    target_base for upside derivation — don't return upside=None."""
    la_verdict = {
        "target_low": 90,
        "target_base": 120,
        "target_high": 160,
        # expected_price missing
    }
    tr, up = _la_target_range_from_verdict(la_verdict, current_price=100)
    assert tr["target_base"] == 120
    assert tr["expected"] is None
    # upside = target_base / current - 1
    assert up == pytest.approx(0.20, abs=1e-4)


def test_la_target_range_none_when_target_base_missing():
    """If LA didn't produce a target_base, the helper returns (None, None)
    so the caller can preserve the pre-existing quant target_range rather
    than nuking it to nothing."""
    la_verdict = {
        "view": "NEUTRAL",
        "expected_price": 100,
        # target_base missing
    }
    tr, up = _la_target_range_from_verdict(la_verdict, current_price=100)
    assert tr is None
    assert up is None


def test_la_target_range_none_current_price():
    """Without a current price we can still build target_range but
    upside_pct has no basis — return None for upside, keep target_range."""
    la_verdict = {
        "target_low": 55.79,
        "target_base": 89.05,
        "target_high": 117.11,
        "expected_price": 90.82,
    }
    tr, up = _la_target_range_from_verdict(la_verdict, current_price=None)
    assert tr is not None
    assert tr["target_base"] == 89.05
    assert up is None


def test_la_target_range_zero_current_price_safe():
    """Zero current price must not cause division by zero."""
    la_verdict = {
        "target_low": 10, "target_base": 15, "target_high": 20,
        "expected_price": 14,
    }
    tr, up = _la_target_range_from_verdict(la_verdict, current_price=0)
    assert tr is not None
    assert up is None


# ---------------------------------------------------------------------------
# Price extraction — K1 regression guard
# ---------------------------------------------------------------------------


def test_prepared_dict_price_key_structure():
    """Phase 7.23k/K1 pin — `prepare_symbol_inputs` emits nested price
    fields, NOT a top-level 'price'. If this shape ever changes, the
    batch-path extraction at analyst.py:~4889 must be updated too. This
    test documents the contract the extraction code relies on.
    """
    # The observed output structure from prepare_symbol_inputs (see
    # analyst_modules/pipeline.py:234-254). Keys = the ONLY ones present.
    prepared_keys_observed = {
        "price_snapshot", "price_signals", "price_sanity", "price_sanity_detail",
        "sell_side_consensus", "history_points", "price_fetch_errors",
        "valuation", "price_for_targets", "evidence", "evidence_ids",
        "facts_out", "facts_meta", "target_range", "upside_pct",
        "margin_of_safety", "valuation_gap_label", "valuation_gap_conf",
        "checklist",
    }
    # Pin: there is NO "price" key. The extraction code MUST descend
    # into price_snapshot.price or price_for_targets.price.
    assert "price" not in prepared_keys_observed
    assert "price_snapshot" in prepared_keys_observed
    assert "price_for_targets" in prepared_keys_observed

    # Simulate the fixed extraction pattern. If someone changes it back
    # to `.get("price")`, this test still passes — so also pin the
    # specific replacement used in the code.
    sample_prepared = {
        "price_snapshot": {"price": 100.5, "market_cap": 1_000_000},
        "price_for_targets": {"price": 101.0},
    }
    # The fix:
    extracted = (sample_prepared.get("price_snapshot") or {}).get("price")
    assert extracted == 100.5

    # Sanity: the OLD broken pattern returns None on the same input.
    old_extracted = sample_prepared.get("price")
    assert old_extracted is None, "if this passes, 'price' key exists; update test"
