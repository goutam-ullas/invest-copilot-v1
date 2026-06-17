# tests/test_supply_chain_golden.py
"""Shape regression for the supply-chain extraction golden fixture
(tests/golden/supply_chain_golden.json) + the eval scorer's matching helpers.

Does NOT run extraction (that needs filings + Anthropic, and runs on Fly via
scripts/supply_chain_eval.py) — only verifies the fixture schema and that the
recall/noise matching logic behaves, so the harness can rely on the shape.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.engines.supply_chain_engine import _norm_cp_name

_FIXTURE = Path(__file__).parent / "golden" / "supply_chain_golden.json"


def _load():
    return json.loads(_FIXTURE.read_text())


def test_fixture_loads_and_has_symbols():
    data = _load()
    assert "symbols" in data and len(data["symbols"]) >= 10
    assert "_metadata" in data and "archetypes" in data


def test_each_symbol_has_required_shape():
    data = _load()
    archetypes = set(data["archetypes"].keys())
    seen = set()
    for s in data["symbols"]:
        assert s["symbol"] and s["symbol"].isupper()
        assert s["symbol"] not in seen, f"duplicate symbol {s['symbol']}"
        seen.add(s["symbol"])
        assert s["archetype"] in archetypes, f"{s['symbol']}: unknown archetype {s['archetype']}"
        assert isinstance(s.get("must_include", []), list)
        assert isinstance(s.get("must_exclude", []), list)
        for inc in s.get("must_include", []):
            assert inc["name"] and inc["relation"] in ("customer", "supplier")


def test_anchors_normalize_nonempty():
    # every anchor name must normalize to something matchable
    data = _load()
    for s in data["symbols"]:
        for inc in s.get("must_include", []):
            assert _norm_cp_name(inc["name"]), f"{s['symbol']}: must_include '{inc['name']}' normalizes empty"
        for exc in s.get("must_exclude", []):
            assert _norm_cp_name(exc), f"{s['symbol']}: must_exclude '{exc}' normalizes empty"


def test_recall_and_noise_matching_logic():
    # the contains/contained-by matching the scorer uses
    from scripts.supply_chain_eval import _hit, _leak
    preds = [_norm_cp_name(n) for n in ["Foundry Partners / TSMC", "Coca-Cola FEMSA, S.A.B. de C.V.", "Hyperscalers (generic)"]]
    assert _hit(_norm_cp_name("TSMC"), preds)                  # contained-by
    assert _hit(_norm_cp_name("Coca-Cola FEMSA"), preds)        # prefix substring
    assert not _hit(_norm_cp_name("Microsoft"), preds)
    assert _leak(_norm_cp_name("hyperscalers"), preds)          # excluded label leaked
    assert not _leak(_norm_cp_name("Groq"), preds)
