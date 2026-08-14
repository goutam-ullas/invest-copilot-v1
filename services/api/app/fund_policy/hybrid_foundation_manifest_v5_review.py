"""Independent adversarial review gate for the hybrid v5 foundation."""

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
    / "docs/fund/stage4-hybrid-foundation-manifest-v5-independent-review-2026-08-08.json"
)
ARTIFACT_SHA256 = "0f806ea668b9d6d797cad1f19d154c2e9411ddfb8a89eb16b850c4fdd7773740"
MAX_BYTES = 2_000_000
P1_IDS = (
    "P1_executable_synthetic_inference_dependency_graph_is_not_fully_content_addressed",
)
P2_IDS = (
    "P2_recursive_authority_scanner_is_not_deny_by_default_or_vocabulary_complete",
    "P2_dormant_future_gates_remain_name_only_and_not_separately_content_addressed",
    "P2_package_wide_strict_JSON_and_file_boundary_is_still_inconsistent",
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
ALLOWED_TRUE_AUTHORITY_KEYS = {
    "methodology_remediation_authorized",
    "static_research_anchors_declared",
    "methodology_remediation_declared",
    "synthetic_execution_authorized",
    "synthetic_fixture_compilation_authorized",
    "synthetic_fixture_execution_authorized",
    "synthetic_diagnostic_execution_authorized",
    "research_method_development_authorized",
}


class HybridFoundationV5ReviewError(ValueError):
    """Raised when the review or any exact review evidence fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HybridFoundationV5ReviewError(message)


def _read_beneath(root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    _require(
        bool(parts)
        and not Path(relative).is_absolute()
        and all(part not in {"", ".", ".."} for part in parts),
        "unsafe v5 review evidence path",
    )
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(
                part,
                flags | getattr(os, "O_DIRECTORY", 0),
                dir_fd=directory,
            )
            os.close(directory)
            directory = child
        descriptor = os.open(
            parts[-1],
            flags | getattr(os, "O_NONBLOCK", 0),
            dir_fd=directory,
        )
        try:
            info = os.fstat(descriptor)
            _require(
                stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES,
                "v5 review evidence must be a bounded regular file",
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
                "v5 review evidence changed or exceeds size bound",
            )
            return raw
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def _strict_json(raw: bytes) -> dict[str, Any]:
    _require(0 < len(raw) <= MAX_BYTES, "v5 review JSON exceeds byte boundary")

    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in result, f"duplicate v5 review JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise HybridFoundationV5ReviewError(
            f"non-finite v5 review JSON number: {value}"
        )

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=object_pairs,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HybridFoundationV5ReviewError(
            "v5 review must be strict ASCII JSON"
        ) from exc
    _require(isinstance(payload, dict), "v5 review JSON object required")
    return payload


def iter_true_authorities(
    value: Any, path: tuple[str, ...] = ()
) -> Iterator[str]:
    """Yield explicit true authority fields from nested structured evidence."""

    if isinstance(value, Mapping):
        for key, item in value.items():
            yield from iter_true_authorities(item, (*path, str(key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from iter_true_authorities(item, (*path, str(index)))
    elif value is True and path:
        key = path[-1]
        if (
            key.endswith("_authorized")
            or key.endswith("_approved")
            or key.endswith("_declared")
            or key == "capital_authority"
        ):
            yield ".".join(path)


def _validate_binding(root: Path, binding: Mapping[str, Any]) -> bytes:
    _require(set(binding) == {"path", "sha256"}, "v5 review binding schema differs")
    raw = _read_beneath(root, binding["path"])
    _require(
        hashlib.sha256(raw).hexdigest() == binding["sha256"],
        "v5 review bound evidence differs",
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
        "review_boundary",
        "test_evidence",
        "v4_P1_remediation_disposition",
        "accepted_components",
        "findings",
        "preserved_authority",
        "verdict",
    }
    _require(set(payload) == expected_top, "v5 review schema differs")
    identity = (
        payload["schema_version"],
        payload["artifact"],
        payload["as_of_date"],
        payload["owner_profile_id"],
        payload["status"],
    )
    _require(
        identity
        == (
            "1.0",
            "stage4_hybrid_foundation_manifest_v5_independent_review",
            "2026-08-08",
            "pilot_project_owner_personal_fund",
            "independent_review_complete_v5_rejected_pending_transitive_runtime_binding_remediation",
        ),
        "v5 review identity differs",
    )

    findings = payload["findings"]
    _require(
        set(findings) == {"P0", "P1", "P2"} and findings["P0"] == [],
        "v5 P0 ledger differs",
    )
    _require(
        tuple(row["finding_id"] for row in findings["P1"]) == P1_IDS,
        "v5 P1 ledger differs",
    )
    _require(
        tuple(row["finding_id"] for row in findings["P2"]) == P2_IDS,
        "v5 P2 ledger differs",
    )
    _require(
        all(row["severity"] == "P1" for row in findings["P1"]),
        "v5 P1 severity differs",
    )
    _require(
        all(row["severity"] == "P2" for row in findings["P2"]),
        "v5 P2 severity differs",
    )
    _require(
        all(value is False for value in payload["review_boundary"].values()),
        "v5 review boundary opened",
    )
    _require(
        payload["preserved_authority"] == PRESERVED_AUTHORITY,
        "v5 preserved authority differs",
    )

    dispositions = payload["v4_P1_remediation_disposition"]
    _require(
        tuple(dispositions)
        == ("caller_resealed_active_returns", "caller_self_certified_Pareto_metrics"),
        "v4 P1 disposition ledger differs",
    )
    _require(
        all(value.startswith("closed_for_") for value in dispositions.values()),
        "v4 trust-boundary P1 closure overstated",
    )
    _require(
        payload["accepted_components"]
        == {
            "declared_25_file_hash_ledger": True,
            "active_real_evidence_gate_fail_closed": True,
            "real_joint_inference_fail_closed": True,
            "Pareto_real_owner_option_gate_fail_closed": True,
            "synthetic_Pareto_fixture_deterministic": True,
            "current_real_or_capital_authority_closed": True,
            "complete_transitive_runtime_dependency_binding": False,
            "deny_by_default_recursive_authority_vocabulary": False,
        },
        "v5 accepted-component disposition differs",
    )

    verdict = payload["verdict"]
    _require(
        (verdict["P0_findings"], verdict["P1_findings"], verdict["P2_findings"])
        == (0, 1, 3),
        "v5 finding counts differ",
    )
    _require(
        verdict["both_v4_trust_boundary_P1_findings_closed"] is True,
        "v4 P1 remediation disposition differs",
    )
    _require(
        verdict[
            "caller_controlled_values_can_reach_real_evidence_admission_or_owner_options"
        ]
        is False,
        "caller-controlled real path overstated",
    )
    for key in (
        "exact_foundation_accepted_for_owner_consideration",
        "owner_acceptance_granted",
        "real_outcome_or_prior_access_granted",
        "real_optimizer_execution_granted",
        "policy_or_operational_authority_granted",
    ):
        _require(verdict[key] is False, f"v5 verdict escalated: {key}")

    reviewed = payload["reviewed_foundation"]
    _require(
        tuple(reviewed) == ("manifest", "validator", "tests"),
        "v5 reviewed foundation ledger differs",
    )
    reviewed_raw = {
        name: _validate_binding(repo_root, binding)
        for name, binding in reviewed.items()
    }
    manifest = _strict_json(reviewed_raw["manifest"])
    _require(
        manifest["artifact"] == "stage4_hybrid_foundation_manifest_v5",
        "reviewed v5 manifest identity differs",
    )
    _require(
        payload["bound_packages"] == manifest["packages"],
        "v5 review package ledger differs from manifest",
    )
    _require(len(payload["bound_packages"]) == 25, "v5 review must bind all 25 files")

    bound_paths = {
        binding["path"] for binding in payload["bound_packages"].values()
    }
    _require(
        "services/api/app/fund_policy/active_return_lineage_v1.py"
        not in bound_paths,
        "reviewed transitive-binding defect unexpectedly differs",
    )
    for binding in payload["bound_packages"].values():
        raw = _validate_binding(repo_root, binding)
        if binding["path"].endswith(".json"):
            nested = _strict_json(raw)
            for authority_path in iter_true_authorities(nested):
                key = authority_path.rsplit(".", 1)[-1]
                _require(
                    key in ALLOWED_TRUE_AUTHORITY_KEYS,
                    f"real or capital authority opened at {authority_path}",
                )

    evidence_source = reviewed_raw["validator"].decode("ascii")
    _require(
        "ALLOWED_TRUE_GRANT_KEYS" in evidence_source,
        "reviewed v5 authority scanner identity differs",
    )
    active_gate = _read_beneath(
        repo_root,
        "services/api/app/fund_policy/active_evidence_consumption_v2.py",
    ).decode("ascii")
    _require(
        "active_return_lineage_v1 as legacy_lineage" in active_gate,
        "reviewed unbound runtime dependency differs",
    )
    _require(
        "Path(legacy_lineage.__file__)" not in active_gate,
        "reviewed missing implementation-binding defect unexpectedly differs",
    )


def validate_raw(
    raw: bytes, *, repo_root: Path = REPO_ROOT
) -> Mapping[str, Any]:
    _require(
        hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256,
        "v5 review exact artifact differs",
    )
    payload = _strict_json(raw)
    validate_review_semantics(payload, repo_root=repo_root)
    return {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 1,
        "P2_findings": 3,
        "both_v4_trust_boundary_P1_findings_closed": True,
        **PRESERVED_AUTHORITY,
    }


def load_and_validate(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    relative = DEFAULT_PATH.relative_to(REPO_ROOT)
    return validate_raw(
        _read_beneath(repo_root, str(relative)),
        repo_root=repo_root,
    )


__all__ = [
    "ARTIFACT_SHA256",
    "DEFAULT_PATH",
    "HybridFoundationV5ReviewError",
    "P1_IDS",
    "P2_IDS",
    "PRESERVED_AUTHORITY",
    "iter_true_authorities",
    "load_and_validate",
    "validate_raw",
    "validate_review_semantics",
]
