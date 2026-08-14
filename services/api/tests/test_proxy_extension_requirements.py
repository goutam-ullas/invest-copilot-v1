from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import proxy_extension_requirements as policy
from app.fund_policy.proxy_extension_requirements import (
    CANONICAL_SHA256,
    DEFAULT_PATH,
    REPO_ROOT,
    canonical_hash,
    load_and_validate_proxy_extension_requirements,
    validate_proxy_extension_requirements,
)


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_canonical_proxy_extension_contract_validates() -> None:
    assert load_and_validate_proxy_extension_requirements() == {
        "valid": True,
        "exact_product_ceiling_months": 182,
        "strategic_minimum_months_provisional": 208,
        "strategic_additional_months_before_missingness": 26,
        "PIT_minimum_months": 213,
        "PIT_additional_months_before_missingness": 31,
        "sleeves": 6,
        "splice_status": "withheld_metadata_only",
        "metadata_reconciliation_authorized": True,
        "procurement_authorized": False,
        "value_access_authorized": False,
        "trades_authorized": False,
    }
    assert canonical_hash(_payload()) == CANONICAL_SHA256


def test_bound_files_exist_and_match_exact_bytes() -> None:
    for binding in _payload()["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_sleeve_contract_is_complete_and_exact() -> None:
    rows = _payload()["sleeve_requirements"]
    assert [row["sleeve"] for row in rows] == [
        "cash", "commodities", "global_equity", "gold",
        "inflation_linked_bonds", "nominal_government_bonds",
    ]
    for row in rows:
        assert row["proxy_family"]
        assert row["product_bridge"]
        assert row["duration_requirement"]
        assert len(row["special_requirements"]) >= 3


def test_shortfalls_are_exact_before_any_missingness() -> None:
    history = _payload()["history_requirements"]
    assert history["strategic_minimum_full_common_months"] - history["exact_product_full_common_month_ceiling"] == 26
    assert history["PIT_minimum_full_common_months"] - history["exact_product_full_common_month_ceiling"] == 31
    assert history["proxy_extension_can_create_independent_regimes"] is False


def test_every_admission_gate_starts_closed() -> None:
    assert set(_payload()["admission_gates"].values()) == {False}


def test_canonical_mutation_fails() -> None:
    payload = _payload()
    payload["history_requirements"]["exact_product_full_common_month_ceiling"] = 183
    with pytest.raises(ValueError, match="canonical content differs"):
        validate_proxy_extension_requirements(payload)


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda p: p.update(status="accepted_for_empirical_research"), "identity differs"),
        (lambda p: p["bindings"]["accepted_fold_v4"].update(role="unreviewed"), "binding semantics"),
        (lambda p: p["results_blind_boundary"].update(series_or_provider_values_accessed=True), "boundary opened"),
        (lambda p: p["results_blind_boundary"].update(permitted_work=["fetch_values"]), "permitted metadata work"),
        (lambda p: p["history_requirements"].update(strategic_minimum_full_common_months=182), "history arithmetic"),
        (lambda p: p["history_requirements"].update(proxy_extension_can_create_independent_regimes=True), "history arithmetic"),
        (lambda p: p["common_proxy_requirements"].update(values_permitted_during_this_stage=True), "proxy values permitted"),
        (lambda p: p["sleeve_requirements"].pop(), "sleeve requirements differ"),
        (lambda p: p["splice_method_candidate"].update(status="accepted"), "splice candidate semantics"),
        (lambda p: p["splice_method_candidate"]["overlap_requirement"].update(overlap_values_authorized_now=True), "splice overlap gate"),
        (lambda p: p["admission_gates"].update(metadata_identity_complete=True), "admission gate opened"),
        (lambda p: p["transferability_contract"].update(calendar_extension_implies_regime_independence=True), "transferability or regime"),
        (lambda p: p["metadata_reconciliation_and_RFI"].update(provider_contact_authorized=True), "RFI or procurement"),
        (lambda p: p["authority"].update(procurement_authorized=True), "authority differs"),
        (lambda p: p["authority"].update(trades_authorized=True), "authority differs"),
    ],
)
def test_semantic_mutations_fail_even_after_canonical_rebind(monkeypatch, mutate, message) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(policy, "CANONICAL_SHA256", canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_proxy_extension_requirements(payload)


def test_top_level_addition_fails_even_after_rebind(monkeypatch) -> None:
    payload = _payload()
    payload["outcome_access_authorized"] = True
    monkeypatch.setattr(policy, "CANONICAL_SHA256", canonical_hash(payload))
    with pytest.raises(ValueError, match="fields differ"):
        validate_proxy_extension_requirements(payload)
