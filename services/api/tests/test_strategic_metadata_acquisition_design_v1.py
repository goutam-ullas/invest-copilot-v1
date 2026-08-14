import copy
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_metadata_acquisition_design_v1 import (
    AUTHORITY_KEYS, HOSTS, LIMITS, PROHIBITED, SECTION_SHA256, TARGET_ORDER,
    validate_design,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
FUND_DOCS = REPO_ROOT / "docs" / "fund"
ARTIFACT_PATH = FUND_DOCS / "strategic-policy-metadata-acquisition-design-v1-2026-08-09.json"


def _payload() -> dict:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def test_exact_design_validates() -> None:
    validate_design(_payload(), REPO_ROOT)
    assert tuple(target["target_id"] for target in _payload()["targets"]) == TARGET_ORDER


@pytest.mark.parametrize("target_id", TARGET_ORDER)
def test_target_URL_host_field_and_count_mutations_fail(target_id: str) -> None:
    base = _payload()
    index = TARGET_ORDER.index(target_id)
    mutations = []
    payload = copy.deepcopy(base)
    payload["targets"][index]["urls"][0] = "https://example.invalid/metadata"
    mutations.append(payload)
    payload = copy.deepcopy(base)
    payload["targets"][index]["urls"].append(payload["targets"][index]["urls"][0])
    mutations.append(payload)
    payload = copy.deepcopy(base)
    payload["targets"][index]["allowed_fields"].append("invented")
    mutations.append(payload)
    for mutation in mutations:
        with pytest.raises(ValueError):
            validate_design(mutation, REPO_ROOT)


@pytest.mark.parametrize("target_id", TARGET_ORDER)
def test_same_host_URL_benchmark_and_field_scope_mutations_fail(target_id: str) -> None:
    base = _payload()
    index = TARGET_ORDER.index(target_id)
    mutations = []
    payload = copy.deepcopy(base)
    payload["targets"][index]["urls"][0] += "?substituted=true"
    mutations.append(payload)
    payload = copy.deepcopy(base)
    payload["targets"][index]["benchmark_family"] += "_substitute"
    mutations.append(payload)
    payload = copy.deepcopy(base)
    payload["targets"][index]["allowed_fields"].pop()
    mutations.append(payload)
    for mutation in mutations:
        with pytest.raises(ValueError, match="exact targets contract changed"):
            validate_design(mutation, REPO_ROOT)


@pytest.mark.parametrize("host", HOSTS)
def test_host_deletion_reordering_or_addition_fails(host: str) -> None:
    payload = _payload()
    payload["network_and_storage_controls"]["allowed_hosts"].remove(host)
    with pytest.raises(ValueError, match="host allowlist changed"):
        validate_design(payload, REPO_ROOT)


@pytest.mark.parametrize("limit", tuple(LIMITS))
def test_each_network_limit_change_fails(limit: str) -> None:
    payload = _payload()
    payload["network_and_storage_controls"][limit] += 1
    with pytest.raises(ValueError, match="network limit changed"):
        validate_design(payload, REPO_ROOT)


@pytest.mark.parametrize("operation", PROHIBITED)
def test_each_prohibition_deletion_fails(operation: str) -> None:
    payload = _payload()
    payload["prohibited_operations"].remove(operation)
    with pytest.raises(ValueError, match="prohibited operation semantics changed"):
        validate_design(payload, REPO_ROOT)


@pytest.mark.parametrize("authority", AUTHORITY_KEYS)
def test_each_current_authority_deletion_addition_or_opening_fails(authority: str) -> None:
    payload = _payload()
    payload["authority"].pop(authority)
    with pytest.raises(ValueError, match="authority schema changed or opened"):
        validate_design(payload, REPO_ROOT)
    payload = _payload()
    payload["authority"][authority] = True
    with pytest.raises(ValueError, match="authority schema changed or opened"):
        validate_design(payload, REPO_ROOT)


def test_requested_authority_cannot_broaden_or_narrow() -> None:
    base = _payload()
    for key in base["requested_future_owner_authority"]:
        payload = copy.deepcopy(base)
        payload["requested_future_owner_authority"][key] = not payload[
            "requested_future_owner_authority"
        ][key]
        with pytest.raises(ValueError):
            validate_design(payload, REPO_ROOT)


@pytest.mark.parametrize(
    "section",
    tuple(
        name
        for name in SECTION_SHA256
        if name not in {"targets", "network_and_storage_controls", "prohibited_operations", "authority"}
    ),
)
def test_every_other_exact_section_rejects_addition(section: str) -> None:
    payload = _payload()
    value = payload[section]
    if isinstance(value, list):
        value.append("unauthorized_addition")
    else:
        value["unauthorized_addition"] = False
    with pytest.raises(ValueError):
        validate_design(payload, REPO_ROOT)
