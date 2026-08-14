"""Fail-closed boundary between synthetic diagnostics and future real evidence."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
from typing import Any, Mapping, Sequence

from app.fund_policy import active_return_lineage_v1 as legacy_lineage


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-active-evidence-consumption-prereg-v2-2026-08-08.json"
ARTIFACT_SHA256 = "8c9762796e66a9f984536469848cf56a92031013618644eaf25e90d53c9f85ab"
MAX_BYTES = 2_000_000

EVIDENCE_CLASS = "synthetic_diagnostic_only"
NO_AUTHORITY = {
    "real_outcomes_present": False,
    "real_outcome_access_authorized": False,
    "real_prior_access_authorized": False,
    "real_evidence_consumption_authorized": False,
    "real_joint_inference_authorized": False,
    "admission_evidence_authorized": False,
    "historical_backtest_execution_authorized": False,
    "empirical_selection_authorized": False,
    "owner_consideration_authorized": False,
    "owner_acceptance_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "allocation_authorized": False,
    "capital_authority": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

# These names are prospectively frozen. Their trusted digests intentionally do
# not exist in this version; a post-outcome reviewed code successor must supply
# them. Files appearing at these paths cannot self-authorize.
FUTURE_REAL_EVIDENCE_PATHS = {
    "canonical_raw_input": "docs/fund/stage4-active-real-raw-input-v1-post-outcome-2026-08-08.json",
    "deterministic_recomputation": "docs/fund/stage4-active-real-deterministic-recomputation-v1-post-outcome-2026-08-08.json",
    "independent_review": "docs/fund/stage4-active-real-evidence-independent-review-v1-post-outcome-2026-08-08.json",
    "execution_manifest": "docs/fund/stage4-active-real-evidence-execution-manifest-v1-post-outcome-2026-08-08.json",
}
TRUSTED_FUTURE_SHA256 = {key: None for key in FUTURE_REAL_EVIDENCE_PATHS}
PROTOCOL_BINDINGS = {
    "rejected_v4_independent_review": {
        "path": "docs/fund/stage4-hybrid-foundation-manifest-v4-independent-review-2026-08-08.json",
        "sha256": "b08d9917859e1edab2e60edb072a10aec483e9d940b968ae7f0ecf57bac987cc",
    },
    "legacy_synthetic_lineage_protocol": {
        "path": "docs/fund/stage4-active-return-lineage-prereg-v1-2026-08-08.json",
        "sha256": "e0901194a3338ea40e1cbc88332203d9a16aea815bbcaa8b08d8e728baf828d3",
    },
}


class ActiveEvidenceConsumptionV2Error(ValueError):
    """Raised when evidence crosses an unauthorized trust boundary."""


@dataclass(frozen=True, init=False)
class SyntheticDiagnosticFamily:
    evidence_class: str
    admission_evidence_eligible: bool
    real_evidence: bool
    source_artifacts: tuple[legacy_lineage.SealedTrialArtifact, ...]
    diagnostic_sha256: str
    authority: tuple[tuple[str, bool], ...]
    _mint: object


_SYNTHETIC_MINT = object()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ActiveEvidenceConsumptionV2Error(message)


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def _read_beneath(repo_root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    _require(
        bool(parts) and not Path(relative).is_absolute() and all(part not in {"", ".", ".."} for part in parts),
        "unsafe evidence path",
    )
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(repo_root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        descriptor = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(descriptor)
            _require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES, "evidence must be a bounded regular file")
            chunks: list[bytes] = []
            remaining = MAX_BYTES + 1
            while remaining:
                chunk = os.read(descriptor, min(65_536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            _require(len(raw) == info.st_size and len(raw) <= MAX_BYTES, "evidence changed or exceeds size bound")
            return raw
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def _strict_json(raw: bytes) -> dict[str, Any]:
    _require(0 < len(raw) <= MAX_BYTES, "JSON exceeds byte boundary")

    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ActiveEvidenceConsumptionV2Error(f"non-finite JSON number: {value}")

    try:
        payload = json.loads(raw.decode("ascii"), object_pairs_hook=object_pairs, parse_constant=reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActiveEvidenceConsumptionV2Error("strict ASCII JSON required") from exc
    _require(type(payload) is dict, "JSON object required")
    return payload


def _diagnostic_payload(artifacts: Sequence[legacy_lineage.SealedTrialArtifact]) -> Mapping[str, Any]:
    return {
        "domain": "stage4-active-evidence-consumption-v2|synthetic-diagnostic-only|",
        "evidence_class": EVIDENCE_CLASS,
        "admission_evidence_eligible": False,
        "real_evidence": False,
        "legacy_self_hashes_are_admission_evidence": False,
        "trial_ids": [item.trial_id for item in artifacts],
        "legacy_lineage_sha256": [item.lineage_sha256 for item in artifacts],
        "authority": NO_AUTHORITY,
    }


def build_synthetic_diagnostics(
    artifacts: Sequence[legacy_lineage.SealedTrialArtifact],
) -> SyntheticDiagnosticFamily:
    """Wrap current adapter output with an irrevocably synthetic classification."""
    _require(type(artifacts) in {list, tuple}, "arbitrary arrays are not diagnostic artifacts")
    _require(len(artifacts) == len(legacy_lineage.TRIAL_IDS), "complete exact five-trial family required")
    _require(all(type(item) is legacy_lineage.SealedTrialArtifact for item in artifacts), "arbitrary arrays are prohibited")
    prepared = tuple(artifacts)
    _require(tuple(item.trial_id for item in prepared) == legacy_lineage.TRIAL_IDS, "exact trial order required")
    for item in prepared:
        try:
            legacy_lineage.validate_sealed_trial(item)
        except legacy_lineage.ActiveReturnLineageError as exc:
            raise ActiveEvidenceConsumptionV2Error(f"synthetic diagnostic input rejected: {exc}") from exc
    value = object.__new__(SyntheticDiagnosticFamily)
    fields = {
        "evidence_class": EVIDENCE_CLASS,
        "admission_evidence_eligible": False,
        "real_evidence": False,
        "source_artifacts": prepared,
        "diagnostic_sha256": hashlib.sha256(_canonical(_diagnostic_payload(prepared))).hexdigest(),
        "authority": tuple(NO_AUTHORITY.items()),
        "_mint": _SYNTHETIC_MINT,
    }
    for key, item in fields.items():
        object.__setattr__(value, key, item)
    return value


def validate_synthetic_diagnostics(value: SyntheticDiagnosticFamily) -> tuple[legacy_lineage.SealedTrialArtifact, ...]:
    _require(type(value) is SyntheticDiagnosticFamily and value._mint is _SYNTHETIC_MINT, "exact synthetic diagnostic type required")
    _require(
        (value.evidence_class, value.admission_evidence_eligible, value.real_evidence)
        == (EVIDENCE_CLASS, False, False),
        "synthetic classification cannot be promoted",
    )
    _require(value.authority == tuple(NO_AUTHORITY.items()), "synthetic authority differs")
    expected = hashlib.sha256(_canonical(_diagnostic_payload(value.source_artifacts))).hexdigest()
    _require(value.diagnostic_sha256 == expected, "synthetic diagnostic digest differs")
    return build_synthetic_diagnostics(value.source_artifacts).source_artifacts


def real_evidence_gate_status(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    """Report the frozen gate without reading outcome or prior content."""
    present = tuple(key for key, relative in FUTURE_REAL_EVIDENCE_PATHS.items() if (repo_root / relative).exists())
    blockers = tuple(f"trusted_sha256_unconfigured:{key}" for key in FUTURE_REAL_EVIDENCE_PATHS)
    if present:
        blockers += tuple(f"untrusted_file_at_configured_path:{key}" for key in present)
    return {
        "status": "closed_pending_post_outcome_reviewed_successor",
        "configured_paths": dict(FUTURE_REAL_EVIDENCE_PATHS),
        "trusted_sha256": dict(TRUSTED_FUTURE_SHA256),
        "present_unread_paths": present,
        "blockers": blockers,
        "real_outcome_or_prior_content_read": False,
        "real_evidence_consumption_authorized": False,
        "real_joint_inference_authorized": False,
        "admission_evidence_authorized": False,
        "capital_authority": False,
    }


def consume_real_evidence() -> None:
    """Remain uncallable until a reviewed successor hard-codes all trusted hashes."""
    status = real_evidence_gate_status()
    raise ActiveEvidenceConsumptionV2Error(
        "real evidence gate closed; caller-authored reviews, manifests, paths, hashes, and arrays are prohibited: "
        + ",".join(status["blockers"])
    )


def validate_protocol(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    expected = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings",
        "current_synthetic_boundary", "future_real_evidence_gate", "failure_semantics", "authority",
    }
    _require(set(payload) == expected, "active evidence consumption schema differs")
    _require(
        (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["owner_profile_id"])
        == ("2.0", "stage4_active_evidence_consumption_prereg_v2", "2026-08-08", "pilot_project_owner_personal_fund"),
        "active evidence consumption identity differs",
    )
    boundary = payload["current_synthetic_boundary"]
    _require(boundary["evidence_class"] == EVIDENCE_CLASS, "synthetic evidence class differs")
    _require(boundary["self_hashes_can_establish_real_admission_evidence"] is False, "self-hash authority opened")
    gate = payload["future_real_evidence_gate"]
    _require(gate["exact_configured_paths"] == FUTURE_REAL_EVIDENCE_PATHS, "future evidence paths differ")
    _require(gate["trusted_sha256"] == TRUSTED_FUTURE_SHA256, "future trusted digests differ")
    _require(gate["all_four_required"] is True and gate["caller_supplied_paths_or_objects_accepted"] is False, "future gate weakened")
    for key in (
        "canonical_raw_input_required", "deterministic_recomputation_from_exact_raw_bytes_required",
        "exact_content_hashes_required", "independent_review_must_report_zero_P0_and_zero_P1",
        "post_outcome_execution_manifest_must_bind_raw_recomputation_and_review_by_exact_path_and_sha256",
    ):
        _require(gate[key] is True, f"future gate requirement disabled: {key}")
    for key in (
        "caller_authored_review_or_manifest_accepted", "path_presence_or_self_declared_hash_can_open_gate",
    ):
        _require(gate[key] is False, f"caller-authored evidence opened: {key}")
    _require(payload["authority"] == NO_AUTHORITY, "authority differs")
    _require(payload["bindings"] == PROTOCOL_BINDINGS, "predecessor binding metadata differs")
    for binding in PROTOCOL_BINDINGS.values():
        raw = _read_beneath(repo_root, binding["path"])
        _require(hashlib.sha256(raw).hexdigest() == binding["sha256"], "bound predecessor differs")
    status = real_evidence_gate_status(repo_root=repo_root)
    _require(status["real_evidence_consumption_authorized"] is False, "real evidence gate opened")
    return {
        "valid": True,
        "synthetic_diagnostics_only": True,
        "real_evidence_gate_open": False,
        "real_outcome_access_authorized": False,
        "real_prior_access_authorized": False,
        "capital_authority": False,
    }


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    _require(path.resolve() == (repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)).resolve(), "only exact configured prereg path accepted")
    raw = _read_beneath(repo_root, DEFAULT_PATH.relative_to(REPO_ROOT).as_posix())
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "active evidence prereg exact bytes differ")
    return validate_protocol(_strict_json(raw), repo_root=repo_root)


__all__ = [
    "ARTIFACT_SHA256", "DEFAULT_PATH", "EVIDENCE_CLASS", "FUTURE_REAL_EVIDENCE_PATHS", "NO_AUTHORITY",
    "TRUSTED_FUTURE_SHA256", "ActiveEvidenceConsumptionV2Error", "SyntheticDiagnosticFamily",
    "build_synthetic_diagnostics", "consume_real_evidence", "load_and_validate", "real_evidence_gate_status",
    "validate_protocol", "validate_synthetic_diagnostics",
]
