import hashlib
import json
from collections import Counter
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
FUND_DOCS = REPO_ROOT / "docs" / "fund"


def _load(name: str) -> dict:
    return json.loads((FUND_DOCS / name).read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_bindings_match_exact_bytes() -> None:
    artifact = _load("strategic-policy-long-history-metadata-gap-reconciliation-v1-2026-08-09.json")
    for binding in artifact["bindings"].values():
        assert _sha256(REPO_ROOT / binding["path"]) == binding["sha256"]


def test_all_132_field_states_recompute_from_accepted_composite() -> None:
    gap = _load("strategic-policy-long-history-metadata-gap-reconciliation-v1-2026-08-09.json")
    v3 = _load("strategic-policy-long-history-source-contract-v3-2026-08-09.json")
    v5 = _load("strategic-policy-long-history-source-contract-v5-2026-08-09.json")
    required = v5["exact_supported_fields"]
    required_fields = _load("strategic-policy-long-history-source-contract-v4-2026-08-09.json")[
        "required_fields"
    ]

    recomputed = {}
    for sleeve, state_map in v3["authenticated_field_states"].items():
        counter = Counter()
        for field in required_fields:
            if field == "admissibility_state":
                state = v5["field_state_corrections"][sleeve][field]["state"]
            else:
                state = state_map["overrides"].get(field, state_map["default"])["state"]
            counter[state] += 1
        recomputed[sleeve] = dict(counter)

    for sleeve, expected in gap["per_sleeve_counts"].items():
        assert {state: recomputed[sleeve].get(state, 0) for state in expected} == expected
    aggregate = Counter()
    for counts in recomputed.values():
        aggregate.update(counts)
    assert {state: aggregate.get(state, 0) for state in gap["aggregate_counts"] if state != "total"} == {
        state: count for state, count in gap["aggregate_counts"].items() if state != "total"
    }
    assert sum(aggregate.values()) == gap["aggregate_counts"]["total"] == 132
    assert set(required) == set(v3["evidence_registry"])


def test_documented_fields_and_authority_are_exactly_fail_closed() -> None:
    artifact = _load("strategic-policy-long-history-metadata-gap-reconciliation-v1-2026-08-09.json")
    v5 = _load("strategic-policy-long-history-source-contract-v5-2026-08-09.json")
    public_scopes = {
        sleeve: v5["exact_supported_fields"][reference["evidence_id"]]
        for sleeve, reference in _load(
            "strategic-policy-long-history-source-contract-v3-2026-08-09.json"
        )["official_reference_semantics"].items()
    }
    assert artifact["documented_unverified_fields"] == public_scopes
    assert all(value is False for value in artifact["authority"].values())
    assert artifact["procurement_disposition"]["new_subscription_justified_now"] is False
