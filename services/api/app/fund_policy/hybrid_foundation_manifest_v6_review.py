"""Independent adversarial review gate for the exact hybrid v6 foundation."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
from typing import Any, Iterator, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage4-hybrid-foundation-manifest-v6-independent-review-2026-08-08.json"
)
ARTIFACT_SHA256 = "4849ec4bdd262764d8c981c467c778f00b68f56c1513513ba7a7bbd50a187452"
MAX_BYTES = 2_000_000
P1_IDS: tuple[str, ...] = ()
P2_IDS = (
    "P2_recursive_authority_scanner_remains_not_fully_deny_by_default",
    "P2_dormant_future_gates_remain_name_only",
    "P2_package_wide_strict_JSON_and_file_boundary_remains_inconsistent",
)
PRESERVED_AUTHORITY = {
    "owner_consideration_authorized": False,
    "owner_acceptance_authorized": False,
    "real_outcome_access_authorized": False,
    "real_prior_access_authorized": False,
    "real_evidence_consumption_authorized": False,
    "real_optimizer_execution_authorized": False,
    "real_joint_inference_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
CURRENT_ALLOWED_TRUE_GRANT_KEYS = {
    "all_25_declared_package_hashes_matched",
    "authority_escalation_rejected_before_statistics",
    "current_real_or_capital_authority_closed",
    "declared_25_file_hash_ledger",
    "diagnostic_rules_have_no_admission_authority",
    "methodology_remediation_authorized",
    "methodology_remediation_declared",
    "research_method_development_authorized",
    "risk_tolerance_must_be_informed_by_owner_ready_tradeoff_options",
    "static_research_anchors_declared",
    "synthetic_diagnostic_execution_authorized",
    "synthetic_execution_authorized",
    "synthetic_fixture_compilation_authorized",
    "synthetic_fixture_execution_authorized",
    "synthetic_lineage_adapter_execution_authorized",
    "synthetic_sealed_inference_authorized",
}
GRANT_TOKEN_PREFIXES = (
    "authoriz",
    "approv",
    "grant",
    "eligib",
    "enabl",
    "declar",
    "permit",
)
GRANT_TOKENS = {
    "authority",
    "allow",
    "allowed",
    "admission",
    "selection",
    "capital",
    "deployment",
    "order",
    "orders",
    "trade",
    "trades",
    "trading",
}
NEGATING_TOKENS = {
    "cannot",
    "closed",
    "denied",
    "disabled",
    "false",
    "insufficient",
    "never",
    "no",
    "not",
    "prohibited",
    "rejected",
    "uncallable",
}
REQUIRED_TRANSITIVE_BINDINGS = {
    "legacy_lineage_artifact": {
        "path": "docs/fund/stage4-active-return-lineage-prereg-v1-2026-08-08.json",
        "sha256": "e0901194a3338ea40e1cbc88332203d9a16aea815bbcaa8b08d8e728baf828d3",
    },
    "legacy_lineage_runtime": {
        "path": "services/api/app/fund_policy/active_return_lineage_v1.py",
        "sha256": "404cf231098e6801398fd94a2c7b93045208608d68f7fa57e353ff5d942d6933",
    },
    "legacy_lineage_tests": {
        "path": "services/api/tests/test_active_return_lineage_v1.py",
        "sha256": "aa6e6427456d1fb0e8876e472098fe57a68ef6952eabfa4b0db3ee112a7417e9",
    },
    "legacy_joint_v2_artifact": {
        "path": "docs/fund/stage4-active-joint-inference-prereg-v2-2026-08-08.json",
        "sha256": "2fd2322b71b94b0e9b99e74a540498018f40868e95a800ed3c53d7af5cb109d3",
    },
    "legacy_joint_v2_runtime": {
        "path": "services/api/app/fund_policy/active_joint_inference_v2.py",
        "sha256": "cf67f3584e43660b9dd176bc7886adfcb7cdcc936ba465db3479a8131fb06f19",
    },
    "legacy_joint_v2_tests": {
        "path": "services/api/tests/test_active_joint_inference_v2.py",
        "sha256": "8530a02fac7aa5fc964dc698505522b7ca367279b60ac82a13189e363ac2b8fd",
    },
}
INDIRECT_KERNEL_BINDINGS = {
    "legacy_joint_v1_runtime": {
        "path": "services/api/app/fund_policy/active_joint_inference_v1.py",
        "sha256": "9dc0f692d09cfc5a21f0488960678e9cea5335addbc88993b6259bcc150d5363",
    },
    "legacy_joint_v1_protocol": {
        "path": "docs/fund/stage4-active-joint-inference-prereg-v1-2026-08-08.json",
        "sha256": "fb67fa5c915c60b1d8dddf5fb483f840a8bd78bd819fac666e98b323fd1df464",
    },
}


class HybridFoundationV6ReviewError(ValueError):
    """Raised when the v6 review or any exact evidence fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HybridFoundationV6ReviewError(message)


def _read_beneath(root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    _require(
        bool(parts)
        and not Path(relative).is_absolute()
        and all(part not in {"", ".", ".."} for part in parts),
        "unsafe v6 review evidence path",
    )
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        descriptor = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(descriptor)
            _require(
                stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES,
                "v6 review evidence must be a bounded regular file",
            )
            chunks: list[bytes] = []
            remaining = MAX_BYTES + 1
            while remaining:
                chunk = os.read(descriptor, min(65_536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            _require(
                len(raw) == info.st_size and len(raw) <= MAX_BYTES,
                "v6 review evidence changed or exceeds size bound",
            )
            return raw
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def _strict_json(raw: bytes) -> dict[str, Any]:
    _require(0 < len(raw) <= MAX_BYTES, "v6 review JSON exceeds byte boundary")

    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in result, f"duplicate v6 review JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise HybridFoundationV6ReviewError(f"non-finite v6 review JSON number: {value}")

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=object_pairs,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HybridFoundationV6ReviewError("v6 review must be strict ASCII JSON") from exc
    _require(isinstance(payload, dict), "v6 review JSON object required")
    return payload


def iter_true_grants(value: Any, path: tuple[str, ...] = ()) -> Iterator[str]:
    """Yield broad, recursively nested boolean true grant-like fields."""

    if isinstance(value, Mapping):
        for key, item in value.items():
            yield from iter_true_grants(item, (*path, str(key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from iter_true_grants(item, (*path, str(index)))
    elif value is True and path:
        key = path[-1].lower()
        tokens = key.split("_")
        if (
            not key.endswith("_required")
            and not any(token in NEGATING_TOKENS for token in tokens)
            and any(
            token in GRANT_TOKENS
            or any(token.startswith(prefix) for prefix in GRANT_TOKEN_PREFIXES)
            for token in tokens
            )
        ):
            yield ".".join(path)


def _validate_binding(root: Path, binding: Mapping[str, Any]) -> bytes:
    _require(set(binding) == {"path", "sha256"}, "v6 review binding schema differs")
    raw = _read_beneath(root, binding["path"])
    _require(
        hashlib.sha256(raw).hexdigest() == binding["sha256"],
        f"v6 review bound evidence differs: {binding['path']}",
    )
    return raw


def validate_review_semantics(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> None:
    expected_top = {
        "schema_version",
        "artifact",
        "as_of_date",
        "owner_profile_id",
        "reviewer_role",
        "status",
        "reviewed_foundation",
        "bound_packages",
        "transitive_runtime_closure",
        "review_boundary",
        "test_evidence",
        "v5_P1_remediation_disposition",
        "v4_P1_remediation_disposition",
        "accepted_components",
        "findings",
        "preserved_authority",
        "verdict",
    }
    _require(set(payload) == expected_top, "v6 review schema differs")
    _require(
        (
            payload["schema_version"],
            payload["artifact"],
            payload["as_of_date"],
            payload["owner_profile_id"],
            payload["status"],
        )
        == (
            "1.0",
            "stage4_hybrid_foundation_manifest_v6_independent_review",
            "2026-08-08",
            "pilot_project_owner_personal_fund",
            "independent_review_complete_v6_accepted_for_owner_consideration_only",
        ),
        "v6 review identity differs",
    )

    findings = payload["findings"]
    _require(set(findings) == {"P0", "P1", "P2"}, "v6 finding ledger differs")
    _require(findings["P0"] == [] and findings["P1"] == [], "v6 blocking findings differ")
    _require(tuple(row["finding_id"] for row in findings["P2"]) == P2_IDS, "v6 P2 ledger differs")
    _require(all(row["severity"] == "P2" for row in findings["P2"]), "v6 P2 severity differs")
    _require(all(value is False for value in payload["review_boundary"].values()), "v6 review boundary opened")
    _require(payload["preserved_authority"] == PRESERVED_AUTHORITY, "v6 preserved authority differs")

    reviewed = payload["reviewed_foundation"]
    _require(tuple(reviewed) == ("manifest", "validator", "tests"), "v6 reviewed foundation ledger differs")
    reviewed_raw = {name: _validate_binding(repo_root, binding) for name, binding in reviewed.items()}
    manifest = _strict_json(reviewed_raw["manifest"])
    _require(manifest["artifact"] == "stage4_hybrid_foundation_manifest_v6", "reviewed v6 identity differs")
    _require(payload["bound_packages"] == manifest["packages"], "v6 review package ledger differs")
    _require(len(payload["bound_packages"]) == 31, "v6 review must bind all 31 packages")

    for key, binding in REQUIRED_TRANSITIVE_BINDINGS.items():
        _require(payload["bound_packages"].get(key) == binding, f"v5 P1 binding differs: {key}")
    for binding in payload["bound_packages"].values():
        raw = _validate_binding(repo_root, binding)
        if binding["path"].endswith(".json"):
            nested = _strict_json(raw)
            for grant_path in iter_true_grants(nested):
                key = grant_path.rsplit(".", 1)[-1]
                _require(
                    key in CURRENT_ALLOWED_TRUE_GRANT_KEYS,
                    f"real, policy, or capital authority opened at {grant_path}",
                )

    closure = payload["transitive_runtime_closure"]
    _require(closure["complete_local_synthetic_runtime_hash_closure"] is True, "runtime closure overstated")
    _require(
        closure["indirect_kernel_bindings_verified_before_statistics"] == INDIRECT_KERNEL_BINDINGS,
        "indirect kernel ledger differs",
    )
    for binding in INDIRECT_KERNEL_BINDINGS.values():
        _validate_binding(repo_root, binding)
    joint_source = _read_beneath(
        repo_root, "services/api/app/fund_policy/active_joint_inference_v2.py"
    ).decode("ascii")
    _require(
        "def _assert_kernel()" in joint_source
        and "_assert_kernel()" in joint_source
        and "hashlib.sha256(implementation.read_bytes()).hexdigest()" in joint_source,
        "indirect kernel is not checked before statistics",
    )

    rejected_v5 = _strict_json(
        _validate_binding(repo_root, payload["bound_packages"]["rejected_v5_review"])
    )
    _require(
        rejected_v5["verdict"]["P1_findings"] == 1
        and rejected_v5["findings"]["P1"][0]["finding_id"]
        == "P1_executable_synthetic_inference_dependency_graph_is_not_fully_content_addressed",
        "rejected v5 review identity differs",
    )

    accepted = payload["accepted_components"]
    _require(accepted["declared_31_file_hash_ledger"] is True, "31-file ledger not accepted")
    _require(accepted["complete_local_synthetic_runtime_hash_closure"] is True, "v5 P1 not closed")
    _require(accepted["current_real_or_capital_authority_closed"] is True, "current authority opened")
    for key in (
        "deny_by_default_authority_vocabulary_complete",
        "dormant_gate_evidence_separately_content_addressed",
        "package_wide_strict_reader_uniform",
    ):
        _require(accepted[key] is False, f"residual P2 overstated: {key}")

    verdict = payload["verdict"]
    _require(
        (verdict["P0_findings"], verdict["P1_findings"], verdict["P2_findings"])
        == (0, 0, 3),
        "v6 finding counts differ",
    )
    for key in (
        "v5_transitive_runtime_P1_closed",
        "both_v4_trust_boundary_P1_findings_closed",
        "exact_foundation_accepted_for_owner_consideration",
    ):
        _require(verdict[key] is True, f"v6 accepted disposition differs: {key}")
    _require(
        verdict["caller_controlled_values_can_reach_real_evidence_admission_or_owner_options"]
        is False,
        "caller-controlled real path opened",
    )
    for key in (
        "owner_acceptance_granted",
        "real_outcome_or_prior_access_granted",
        "real_optimizer_execution_granted",
        "policy_or_operational_authority_granted",
        "orders_or_trades_authorized",
    ):
        _require(verdict[key] is False, f"v6 verdict escalated: {key}")


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    _require(
        hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256,
        "v6 review exact artifact differs",
    )
    payload = _strict_json(raw)
    validate_review_semantics(payload, repo_root=repo_root)
    return {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 3,
        "v5_transitive_runtime_P1_closed": True,
        "both_v4_trust_boundary_P1_findings_closed": True,
        "exact_foundation_accepted_for_owner_consideration": True,
        **PRESERVED_AUTHORITY,
    }


def load_and_validate(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    relative = DEFAULT_PATH.relative_to(REPO_ROOT)
    return validate_raw(_read_beneath(repo_root, str(relative)), repo_root=repo_root)


__all__ = [
    "ARTIFACT_SHA256",
    "DEFAULT_PATH",
    "HybridFoundationV6ReviewError",
    "INDIRECT_KERNEL_BINDINGS",
    "P1_IDS",
    "P2_IDS",
    "PRESERVED_AUTHORITY",
    "REQUIRED_TRANSITIVE_BINDINGS",
    "iter_true_grants",
    "load_and_validate",
    "validate_raw",
    "validate_review_semantics",
]
