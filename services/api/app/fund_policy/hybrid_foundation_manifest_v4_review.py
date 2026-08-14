"""Independent adversarial review gate for the hybrid v4 foundation."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Iterator, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v4-independent-review-2026-08-08.json"
MANIFEST_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v4-2026-08-08.json"
ARTIFACT_SHA256 = "b08d9917859e1edab2e60edb072a10aec483e9d940b968ae7f0ecf57bac987cc"
MAX_BYTES = 2_000_000
P1_IDS = (
    "P1_lineage_seals_do_not_reject_resealed_caller_authored_returns",
    "P1_Pareto_evidence_is_self_certified_by_the_caller",
)
P2_IDS = (
    "P2_nested_authority_scanner_is_not_recursive_or_vocabulary_complete",
    "P2_future_gates_are_combined_and_future_evidence_is_not_content_addressed",
    "P2_strict_JSON_and_special_file_safety_remain_inconsistent",
)
PRESERVED_AUTHORITY = {
    "owner_consideration_authorized": False,
    "owner_acceptance_authorized": False,
    "real_outcome_access_authorized": False,
    "real_prior_access_authorized": False,
    "real_optimizer_execution_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
ALLOWED_TRUE_GRANTS = {
    "methodology_remediation_authorized",
    "synthetic_execution_authorized",
    "synthetic_fixture_compilation_authorized",
    "synthetic_fixture_execution_authorized",
    "synthetic_lineage_adapter_execution_authorized",
    "synthetic_sealed_inference_authorized",
    "research_method_development_authorized",
}


class HybridFoundationV4ReviewError(ValueError):
    """Raised when the review or its exact evidence fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HybridFoundationV4ReviewError(message)


def _read_beneath(root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    _require(
        bool(parts)
        and not Path(relative).is_absolute()
        and all(part not in {"", ".", ".."} for part in parts),
        "unsafe v4 review evidence path",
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
                "v4 review evidence must be a bounded regular file",
            )
            chunks: list[bytes] = []
            size = 0
            while size <= MAX_BYTES:
                chunk = os.read(descriptor, min(65_536, MAX_BYTES + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
            raw = b"".join(chunks)
            _require(
                len(raw) == info.st_size and len(raw) <= MAX_BYTES,
                "v4 review evidence changed or exceeds size bound",
            )
            return raw
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def _strict_json(raw: bytes) -> dict[str, Any]:
    _require(0 < len(raw) <= MAX_BYTES, "v4 review JSON exceeds byte boundary")

    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in result, f"duplicate v4 review JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise HybridFoundationV4ReviewError(f"non-finite v4 review JSON number: {value}")

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=object_pairs,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HybridFoundationV4ReviewError("v4 review must be strict ASCII JSON") from exc
    _require(isinstance(payload, dict), "v4 review JSON object required")
    return payload


def iter_true_grants(value: Any, path: tuple[str, ...] = ()) -> Iterator[str]:
    """Yield every recursively nested true authority-like field."""

    if isinstance(value, Mapping):
        for key, item in value.items():
            yield from iter_true_grants(item, (*path, str(key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from iter_true_grants(item, (*path, str(index)))
    elif value is True and path:
        key = path[-1]
        if key.endswith("_authorized") or key.endswith("_approved") or key == "capital_authority":
            yield ".".join(path)


def _validate_binding(root: Path, binding: Mapping[str, Any]) -> bytes:
    _require(set(binding) == {"path", "sha256"}, "v4 review binding schema differs")
    raw = _read_beneath(root, binding["path"])
    _require(hashlib.sha256(raw).hexdigest() == binding["sha256"], "v4 review bound evidence differs")
    return raw


def validate_review_semantics(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> None:
    expected_top = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer_role", "status",
        "reviewed_foundation", "bound_packages", "review_boundary", "v3_P1_remediation_disposition",
        "accepted_components", "findings", "preserved_authority", "verdict",
    }
    _require(set(payload) == expected_top, "v4 review schema differs")
    identity = (
        payload["schema_version"], payload["artifact"], payload["as_of_date"],
        payload["owner_profile_id"], payload["status"],
    )
    _require(identity == (
        "1.0", "stage4_hybrid_foundation_manifest_v4_independent_review", "2026-08-08",
        "pilot_project_owner_personal_fund", "independent_review_complete_v4_rejected_pending_remediation",
    ), "v4 review identity differs")

    findings = payload["findings"]
    _require(set(findings) == {"P0", "P1", "P2"} and findings["P0"] == [], "v4 P0 ledger differs")
    _require(tuple(row["finding_id"] for row in findings["P1"]) == P1_IDS, "v4 P1 ledger differs")
    _require(tuple(row["finding_id"] for row in findings["P2"]) == P2_IDS, "v4 P2 ledger differs")
    _require(all(row["severity"] == "P1" for row in findings["P1"]), "v4 P1 severity differs")
    _require(all(row["severity"] == "P2" for row in findings["P2"]), "v4 P2 severity differs")

    boundary = payload["review_boundary"]
    _require(all(value is False for value in boundary.values()), "v4 review boundary opened")
    _require(payload["preserved_authority"] == PRESERVED_AUTHORITY, "v4 preserved authority differs")
    verdict = payload["verdict"]
    _require((verdict["P0_findings"], verdict["P1_findings"], verdict["P2_findings"]) == (0, 2, 3), "v4 finding counts differ")
    for key in (
        "all_five_v3_P1_remediations_closed", "exact_foundation_accepted_for_owner_consideration",
        "owner_acceptance_granted", "real_outcome_or_prior_access_granted",
        "real_optimizer_execution_granted", "policy_or_operational_authority_granted",
    ):
        _require(verdict[key] is False, f"v4 verdict escalated: {key}")

    dispositions = payload["v3_P1_remediation_disposition"]
    _require(tuple(dispositions) == (
        "candidate_identity_and_return_lineage", "active_timing_and_input_boundary",
        "optimizer_tie_break_and_runtime", "Pareto_universe_and_owner_identity", "authority_conflict",
    ), "v3 P1 disposition ledger differs")
    _require(dispositions["candidate_identity_and_return_lineage"].startswith("not_closed"), "lineage P1 overstated")
    _require(dispositions["Pareto_universe_and_owner_identity"].startswith("not_closed"), "Pareto P1 overstated")
    _require(dispositions["active_timing_and_input_boundary"].startswith("closed"), "active v2 disposition differs")
    _require(dispositions["optimizer_tie_break_and_runtime"].startswith("closed"), "optimizer v2 disposition differs")
    _require(dispositions["authority_conflict"].startswith("closed"), "authority disposition differs")

    reviewed = payload["reviewed_foundation"]
    _require(tuple(reviewed) == ("manifest", "validator", "tests", "required_remediation_checklist"), "reviewed foundation ledger differs")
    reviewed_raw = {name: _validate_binding(repo_root, binding) for name, binding in reviewed.items()}
    manifest = _strict_json(reviewed_raw["manifest"])
    checklist = _strict_json(reviewed_raw["required_remediation_checklist"])
    _require(manifest["artifact"] == "stage4_hybrid_foundation_manifest_v4", "reviewed manifest identity differs")
    _require(checklist["status"] == "independent_review_complete_v3_rejected_pending_remediation", "v3 checklist identity differs")
    _require(len(checklist["findings"]["P1"]) == 5, "v3 five-P1 checklist differs")

    _require(payload["bound_packages"] == manifest["packages"], "v4 package ledger differs from manifest")
    _require(len(payload["bound_packages"]) == 25, "v4 review must bind all 25 files")
    for binding in payload["bound_packages"].values():
        raw = _validate_binding(repo_root, binding)
        if binding["path"].endswith(".json"):
            nested = _strict_json(raw)
            for grant_path in iter_true_grants(nested):
                key = grant_path.rsplit(".", 1)[-1]
                _require(key in ALLOWED_TRUE_GRANTS, f"real or capital authority opened at {grant_path}")

    vocabulary = manifest["authority_vocabulary"]
    _require(vocabulary["synthetic_method_execution_authorized"] is True, "synthetic method authority differs")
    for key in PRESERVED_AUTHORITY:
        manifest_key = key
        if key == "owner_acceptance_authorized":
            continue
        _require(vocabulary[manifest_key] is False, f"manifest authority opened: {manifest_key}")
    _require(manifest["pre_outcome_gate"]["independent_review_required"] is True, "independent review gate differs")
    _require(manifest["pre_outcome_gate"]["owner_acceptance_required"] is True, "owner acceptance gate differs")
    _require(manifest["pre_outcome_gate"]["real_outcomes_or_real_priors_before_both"] is False, "pre-outcome gate opened")


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "v4 review exact artifact differs")
    payload = _strict_json(raw)
    validate_review_semantics(payload, repo_root=repo_root)
    return {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 2,
        "P2_findings": 3,
        **PRESERVED_AUTHORITY,
    }


def load_and_validate(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    relative = DEFAULT_PATH.relative_to(REPO_ROOT)
    return validate_raw(_read_beneath(repo_root, str(relative)), repo_root=repo_root)


__all__ = [
    "ARTIFACT_SHA256", "DEFAULT_PATH", "HybridFoundationV4ReviewError", "P1_IDS", "P2_IDS",
    "PRESERVED_AUTHORITY", "iter_true_grants", "load_and_validate", "validate_raw",
    "validate_review_semantics",
]
