# services/api/tests/test_golden_symbols.py
"""Phase 7.12b — shape regression for the Dawo golden-symbols fixture.

The fixture (tests/golden/dawo_golden_symbols.json) defines 15 curated
symbols across 5 business-model archetypes with reasonable bounds for
growth/margin and expected catalyst keywords. It serves as:
  - A ground-truth reference for the Phase 7.12c LLM-judge rubric
  - A regression target: when a golden symbol runs through the LA
    pipeline, its output should sit inside the documented bounds.

These tests don't run the pipeline — they only verify fixture shape so
downstream consumers can rely on the schema.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest


_FIXTURE_PATH = Path(__file__).parent / "golden" / "dawo_golden_symbols.json"

_EXPECTED_ARCHETYPES = {
    "hypergrowth_consumer",
    "moated_cashflow_compounder",
    "cyclical_commodity",
    "pharma_pipeline",
    "financial_services",
}

_BOUNDS_KEYS = {
    "bear_growth_cagr", "base_growth_cagr", "bull_growth_cagr",
    "bear_margin_y5", "base_margin_y5", "bull_margin_y5",
}


@pytest.fixture(scope="module")
def fixture() -> dict:
    assert _FIXTURE_PATH.exists(), f"fixture missing: {_FIXTURE_PATH}"
    return json.loads(_FIXTURE_PATH.read_text())


def test_fixture_has_metadata(fixture):
    meta = fixture.get("_metadata") or {}
    assert meta.get("schema_version") == 1
    assert "curated_on" in meta
    assert "next_review_due" in meta


def test_fixture_has_all_archetypes(fixture):
    arche = fixture.get("archetypes") or {}
    assert set(arche.keys()) == _EXPECTED_ARCHETYPES


def test_each_archetype_has_fields(fixture):
    for name, arche in fixture["archetypes"].items():
        assert "description" in arche, name
        assert "expected_business_model_substrings" in arche, name
        assert "typical_method_limits" in arche, name
        assert isinstance(arche["expected_business_model_substrings"], list)
        assert isinstance(arche["typical_method_limits"], list)


def test_has_fifteen_symbols(fixture):
    symbols = fixture.get("symbols") or []
    assert len(symbols) == 15
    # 3 per archetype
    from collections import Counter
    counts = Counter(s["archetype"] for s in symbols)
    for arche in _EXPECTED_ARCHETYPES:
        assert counts[arche] == 3, f"archetype {arche}: {counts[arche]} symbols (expected 3)"


def test_every_symbol_references_known_archetype(fixture):
    for s in fixture["symbols"]:
        assert s["archetype"] in _EXPECTED_ARCHETYPES, s["symbol"]


def test_every_symbol_has_required_fields(fixture):
    for s in fixture["symbols"]:
        for k in ("symbol", "archetype", "expected_key_drivers",
                  "reasonable_bounds", "expected_catalysts_contain_any",
                  "optionality_expected", "notes"):
            assert k in s, f"{s.get('symbol')}: missing {k}"
        assert re.match(r"^[A-Z]{1,5}$", s["symbol"]), s["symbol"]
        assert isinstance(s["expected_key_drivers"], list) and len(s["expected_key_drivers"]) >= 2
        assert isinstance(s["optionality_expected"], bool)
        assert isinstance(s["notes"], str) and len(s["notes"]) > 20


def test_bounds_shape_and_ordering(fixture):
    for s in fixture["symbols"]:
        b = s["reasonable_bounds"]
        assert set(b.keys()) == _BOUNDS_KEYS, s["symbol"]
        for k, rng in b.items():
            assert isinstance(rng, list) and len(rng) == 2, f"{s['symbol']}.{k}"
            lo, hi = rng
            assert isinstance(lo, (int, float)) and isinstance(hi, (int, float))
            assert lo <= hi, f"{s['symbol']}.{k}: lo {lo} > hi {hi}"
        # Bear-lower should never exceed bull-lower (bear is the pessimistic floor)
        assert b["bear_growth_cagr"][0] <= b["bull_growth_cagr"][0] + 1e-6, s["symbol"]
        assert b["bear_margin_y5"][0] <= b["bull_margin_y5"][0] + 1e-6, s["symbol"]


def test_symbols_unique(fixture):
    syms = [s["symbol"] for s in fixture["symbols"]]
    assert len(syms) == len(set(syms))
