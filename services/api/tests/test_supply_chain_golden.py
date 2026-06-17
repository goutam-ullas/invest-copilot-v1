# tests/test_supply_chain_golden.py
"""Shape regression for the supply-chain extraction golden anchors + the eval
scorer's matching helpers.

The anchors live in scripts/supply_chain_eval.GOLDEN (embedded, not a tests/
fixture — tests/ is excluded from the prod image and the harness must run on
Fly). Does NOT run extraction; only verifies the anchor schema + matching logic.
"""
from __future__ import annotations

from app.engines.supply_chain_engine import _norm_cp_name
from scripts.supply_chain_eval import GOLDEN, _hit, _leak

_ARCHETYPES = {
    "named_customer_rich", "anonymous_concentration", "supplier_concentrated",
    "retailer_supplier_disclosed", "thin_foreign_adr",
}


def test_golden_has_symbols():
    assert len(GOLDEN) >= 10


def test_each_symbol_has_required_shape():
    seen = set()
    for s in GOLDEN:
        assert s["symbol"] and s["symbol"].isupper()
        assert s["symbol"] not in seen, f"duplicate symbol {s['symbol']}"
        seen.add(s["symbol"])
        assert s["archetype"] in _ARCHETYPES, f"{s['symbol']}: unknown archetype {s['archetype']}"
        assert isinstance(s.get("must_include", []), list)
        assert isinstance(s.get("must_exclude", []), list)
        for inc in s.get("must_include", []):
            assert inc["name"] and inc["relation"] in ("customer", "supplier")


def test_anchors_normalize_nonempty():
    for s in GOLDEN:
        for inc in s.get("must_include", []):
            assert _norm_cp_name(inc["name"]), f"{s['symbol']}: must_include '{inc['name']}' normalizes empty"
        for exc in s.get("must_exclude", []):
            assert _norm_cp_name(exc), f"{s['symbol']}: must_exclude '{exc}' normalizes empty"


def test_recall_matching_logic():
    preds = [_norm_cp_name(n) for n in
             ["Foundry Partners / TSMC", "Coca-Cola FEMSA, S.A.B. de C.V."]]
    assert _hit(_norm_cp_name("TSMC"), preds)             # contained-by
    assert _hit(_norm_cp_name("Coca-Cola FEMSA"), preds)   # prefix substring
    assert not _hit(_norm_cp_name("Microsoft"), preds)


def test_noise_matching_is_exact_not_substring():
    # specific junk + bare labels flag on exact normalized match...
    assert _leak(_norm_cp_name("Groq"), [_norm_cp_name("Groq, Inc.")])
    assert _leak(_norm_cp_name("Mellanox"), [_norm_cp_name("Mellanox (Acquired 2020)")])
    assert _leak(_norm_cp_name("distributors"), [_norm_cp_name("Distributors")])
    # ...but a real entity that merely CONTAINS a generic word does NOT leak
    assert not _leak(_norm_cp_name("bottlers"), [_norm_cp_name("Coca-Cola Bottlers' Sales & Services Company")])
    assert not _leak(_norm_cp_name("customers"), [_norm_cp_name("Direct Customer 1")])
