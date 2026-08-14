"""FX v17 live-run successor with a separately gated production path."""

from __future__ import annotations

import base64
import ast
import ctypes
import errno
import fcntl
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import bindparam as _bindparam
from sqlalchemy import create_engine as _create_engine
from sqlalchemy import event as _event
from sqlalchemy import text as _text
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from app.fund_policy import macro_vintage_manifest as _manifest_module
from app.fund_policy import outcome_fx_offline_kernel_v8 as _kernel_module
from app.fund_policy.outcome_fx_manifest_universe_v3 import ENDPOINT_QUERY, ENDPOINT_QUERY_SHA256
from app.fund_policy.outcome_fx_manifest_universe_v5 import (
    DATASET_HASH, MANIFEST_HASH, MANIFEST_ROW_COUNT, PROFILE_ID,
    REGISTRY_HASH, SERIES_ID, SOURCE_ID,
)
from app.fund_policy.outcome_fx_offline_kernel_v7 import CUTOFF
from app.fund_policy.outcome_fx_offline_kernel_v8 import MANIFEST_VERIFICATION


REPO_ROOT = Path(__file__).resolve().parents[4]
DESIGN_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v17-2026-08-09.json"
DESIGN_SHA256 = "bcaefa6f1b6aac6884e3bb32f1e407daaab98f9c5ac0c9a4606b7bf16b52c19d"
DESIGN_REVIEW_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v17-independent-review-2026-08-09.json"
DESIGN_REVIEW_SHA256 = "fdd628194296538d7f33ce0f067fd3ff7be6efbe57d7bd178dc8599353f9c87d"
CONSTRUCTION_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-v17-owner-construction-acceptance-2026-08-09.json"
CONSTRUCTION_ACCEPTANCE_SHA256 = "2ea4ede37ac34dcbff5ffcc3f505e13974902140b6c737959f776293667dedea"
CONSTRUCTION_REQUEST_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-v17-owner-construction-request-2026-08-09.json"
CONSTRUCTION_REQUEST_SHA256 = "d059ee2b2d55c81e8e9305c1ca97d0a75955678fb4905db89055e8d1c950e54a"
DESIGN_CHAIN = (
    (REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v11-2026-08-09.json", "eb850eefa59756ddf87dff2cd0286a2339ec1c99a9a06e6aa1497694ceb4dee0"),
    (REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v12-2026-08-09.json", "465bdffa52ad510f967629daf32882501ac446e97906329491f5b0c2bd72eb56"),
    (REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v13-2026-08-09.json", "e0d2d96955779e38bc31eb937c1195c2fd424f060a95bc6151dee2a662314356"),
    (REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v14-2026-08-09.json", "516ed504c744f047fca3556f27989b00cf10692f89625e73a0cc6e8e8bac32a3"),
    (REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v15-2026-08-09.json", "0ae24e316f50185ea9e399502ba8ea602c0b7748d4bcd5e07dd156ae090766e5"),
    (REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v16-2026-08-09.json", "5a2683249a1fe70417f1b11d2e7182221642d9bd659bc653b383572683985441"),
    (DESIGN_PATH, DESIGN_SHA256),
)
ACTIVATION_PROPOSAL_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-activation-proposal.json"
OWNER_RUN_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-owner-acceptance.json"
ACTIVATION_PROPOSAL_SHA256: str | None = None
OWNER_RUN_ACCEPTANCE_SHA256: str | None = None
IMPLEMENTATION_PATH = Path(__file__).resolve()
TESTS_PATH = REPO_ROOT / "services/api/tests/test_outcome_fx_live_run_v1.py"
DEPENDENCY_CONTRACT_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-v10-dependency-contract.json"
IMPLEMENTATION_REVIEW_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-v10-implementation-independent-review.json"
ANCHOR_MANIFEST_PATH = REPO_ROOT / "docs/fund/stage4-canonical-real-evidence-execution-manifest-v1-2026-08-08.json"
ANCHOR_MANIFEST_SHA256 = "4798a087642365f04cb4087270b99512a4b68f2e79dae61e808d9e42888d3a43"

PRIVATE_ROOT = REPO_ROOT / ".private/fund/fx-v3-reconciliation-run-1"
LOCK_PATH = PRIVATE_ROOT / "run.lock"
STATE_PATH = PRIVATE_ROOT / "state.json"
PRIVATE_ENVELOPE_PATH = PRIVATE_ROOT / "private-envelope.json"
COMPLETED_RECEIPT_PATH = PRIVATE_ROOT / "completed-receipt.json"
FAILED_RECEIPT_PATH = PRIVATE_ROOT / "failed-receipt.json"
RECOVERY_RECEIPT_PATH = PRIVATE_ROOT / "recovery-failure-receipt.json"
RECOVERY_RECEIPT_STAGING_PATH = PRIVATE_ROOT / "recovery-failure-receipt.next"
PRIVATE_FAILURE_EVIDENCE_PATH = PRIVATE_ROOT / "private-failure-evidence.json"
FAILED_TERMINAL_COMMITMENT_PATH = PRIVATE_ROOT / "failed-terminal-commitment.json"
FAILED_TERMINAL_COMMITMENT_STAGING_PATH = PRIVATE_ROOT / "failed-terminal-commitment.next"
RECOVERY_RECEIPTS_DIR = PRIVATE_ROOT / "recovery-receipts"
PRIVATE_FAILURE_EVIDENCE_DIR = PRIVATE_ROOT / "private-failure-evidence"
CLEANUP_ABSENCE_PROOFS_DIR = PRIVATE_ROOT / "cleanup-absence-proofs"
RECOVERY_SUCCESSOR_STAGING_PATH = PRIVATE_ROOT / "recovery-receipt-successor.next"
PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH = PRIVATE_ROOT / "private-evidence-successor.next"
ABSENCE_PROOF_STAGING_PATH = PRIVATE_ROOT / "cleanup-absence-proof.next"

OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
OWNER_IDENTITY = "contact@example.com"
RUN_ID = "stage3_outcome_FX_policy_v3_reconciliation_run_1"
ZERO_HASH = "0" * 64
HASH_RE = re.compile(r"[0-9a-f]{64}\Z")
ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
DOMAIN = "openai-invest-copilot:fx-private-envelope:v1"
CRYPTOGRAPHIC_COMMITMENT_LIMITATION = (
    "The frozen SHA-256 envelope commitment is not a keyed authentication mechanism "
    "or an external attestation and therefore does not prove publisher identity."
)

DESIGN_SOURCE_PATHS = {
    "ce8f828e56e97da169bcbc51e4694a749dafc084b498403cfdbe86d31ef37638": REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v1-2026-08-09.json",
    "56130363ef9c9120e8ba357027d347279d602e69ca53a068892af44ae9243b08": REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v2-2026-08-09.json",
    "0cade0eac7793989247d6b1b9589a4ed3ec13751d357b51392fda489af97b89f": REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v3-2026-08-09.json",
    "83933920dc463fb9e75e2fbbc556dbe57991d00c26556ad56da55893a7eeaa8e": REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v4-2026-08-09.json",
    "2d913b242a3dcfbe1fcdc66528bcd582d9fcd0fa24b3c071c11e7a6fedaf4648": REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v5-2026-08-09.json",
    "4b4018149a8d58c36e824a9f6925e36f2c9ad0379901dc1f075befcd311e0c17": REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v6-2026-08-09.json",
    "034d10a684641942a8d3ec1a69ae9660ab1f021b34177b29c1c2c45bce13bc7d": REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v7-2026-08-09.json",
}

PROPOSAL_KEYS = {"schema_version", "artifact", "owner_profile_id", "run_id", "bindings", "authorization"}
PROPOSAL_BINDING_KEYS = {
    "live_run_design_v3_sha256", "live_run_design_v3_review_sha256",
    "owner_construction_acceptance_sha256", "implementation_sha256",
    "tests_sha256", "dependency_contract_sha256", "implementation_review_sha256",
}
RUN_AUTHORITY = {
    "one_bounded_FX_database_reconciliation_run": True,
    "network_or_provider_access": False, "PIT_use": False,
    "feature_construction": False, "calibration": False, "selection": False,
    "admission": False, "allocation": False, "deployment": False,
    "orders": False, "trades": False,
}
STATE_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "activation_proposal_sha256", "owner_run_acceptance_sha256",
    "implementation_sha256", "state", "generation", "prior_state_sha256",
    "terminal_artifact_sha256",
}
SQL_CLASSES = (
    "TRANSACTION_CONTROL", "TRANSACTION_CHARACTERISTIC_VERIFY", "SNAPSHOT_IDENTITY",
    "SCHEMA_INTROSPECTION", "STORED_MANIFEST_LOAD", "MANIFEST_REBUILD",
    "ENDPOINT_VALUE_QUERY",
)
OPERATIONS = (
    "ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN",
    "TRANSACTION_COMMIT", "TRANSACTION_ROLLBACK", "POOL_INVALIDATE",
    "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE",
)
FAILURE_CLASSES = {
    "GOVERNANCE_FAILURE", "LOCK_OR_STATE_FAILURE", "DATABASE_ENVIRONMENT_FAILURE",
    "TRANSACTION_FAILURE", "MANIFEST_FAILURE", "ENDPOINT_QUERY_FAILURE",
    "SELECTION_ABSTENTION", "DURABILITY_FAILURE", "RECOVERY_FAILURE",
}
CLEANUP_OPERATIONS = {
    "TRANSACTION_COMMIT", "TRANSACTION_ROLLBACK", "POOL_INVALIDATE",
    "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE",
}
TERMINAL_AUTHORITY_KEYS = {
    "run_execution_completed", "reconciliation_admitted", "PIT_use",
    "feature_construction", "calibration", "selection", "admission",
    "allocation", "deployment", "orders", "trades",
}
PRIVATE_ENVELOPE_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "activation_proposal_sha256", "owner_run_acceptance_sha256",
    "implementation_review_sha256", "nonce_b64", "derived_endpoint_dates",
    "private_result", "proof_bundle", "command_ledger",
}
PRIVATE_FAILURE_EVIDENCE_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "activation_proposal_sha256", "owner_run_acceptance_sha256",
    "implementation_review_sha256", "failed_receipt_sha256",
    "public_failure_class", "primary_failure_source", "first_cleanup_failure",
    "secondary_cleanup_failures", "operation_ledger", "SQL_ledger",
}
ABSENCE_PROOF_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "activation_proposal_sha256", "owner_run_acceptance_sha256",
    "implementation_review_sha256", "selected_receipt_sha256",
    "operation_records", "SQL_records", "cleanup_failure_count", "proof_result",
}
FAILED_TERMINAL_COMMITMENT_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "activation_proposal_sha256", "owner_run_acceptance_sha256",
    "implementation_review_sha256", "selected_receipt_path",
    "selected_receipt_sha256", "private_evidence_status",
    "private_failure_evidence_path", "private_failure_evidence_sha256",
    "absence_proof_path", "absence_proof_sha256", "preserved_terminal_inventory",
}
INVENTORY_ENTRY_KEYS = {"path", "classification", "sha256"}
INVENTORY_CLASSIFICATIONS = {"VALID_SELECTED", "VALID_CONTRADICTORY", "MALFORMED_PRESERVED", "ABSENT"}
PRIVATE_EVIDENCE_STATUSES = {
    "VALID", "MALFORMED_PRESERVED", "ABSENT_PROVEN_EMPTY", "UNAVAILABLE_AFTER_CRASH",
}
FIXED_TERMINAL_PATHS = (
    "private-envelope.json", "completed-receipt.json", "failed-receipt.json",
    "recovery-failure-receipt.json", "private-failure-evidence.json",
)
PROOF_KEYS = {
    "complete_candidate_count", "complete_candidate_universe_hash",
    "complete_universe_binding_hash", "latest_available_at_count",
    "winning_revision_row_count", "distinct_revision_id_count_at_latest_available_at",
    "semantic_identity_hash", "selected_revision_id", "selected_available_at",
    "selected_retrieved_at", "selected_source_payload_hash", "execution_contract_hash",
    "manifest_hash", "manifest_dataset_hash", "manifest_row_count",
    "manifest_verification_result_hash", "query_contract_hash", "query_parameters",
    "manifest_cutoff", "transaction_snapshot_hash",
}

TRANSACTION_CONTROL_SQL = "SET TRANSACTION READ ONLY"
ISOLATION_VERIFY_SQL = "SHOW transaction_isolation"
READ_ONLY_VERIFY_SQL = "SHOW transaction_read_only"
SNAPSHOT_SQL = "SELECT txid_current_snapshot()::text"
SCHEMA_INTROSPECTION_SQL = "SELECT to_regclass(:table_name)::text"
STORED_MANIFEST_SQL = "SELECT manifest_json FROM fund_macro_vintage_manifests WHERE manifest_hash=:manifest_hash"
MANIFEST_REBUILD_SQL = (
    "SELECT research_profile_id, source_registry_hash, source_id, series_id, "
    "observation_date, available_at, retrieved_at, release_id, revision_id, "
    "value, source_payload_hash FROM fund_macro_source_vintages "
    "WHERE research_profile_id=:profile AND source_id=:source "
    "AND available_at<=:as_of AND retrieved_at<=:as_of AND series_id IN :series_ids"
)
SQL_TEMPLATE_REGISTRY = {
    hashlib.sha256(template.encode()).hexdigest(): (sql_class, template)
    for sql_class, template in (
        ("TRANSACTION_CONTROL", TRANSACTION_CONTROL_SQL),
        ("TRANSACTION_CHARACTERISTIC_VERIFY", ISOLATION_VERIFY_SQL),
        ("TRANSACTION_CHARACTERISTIC_VERIFY", READ_ONLY_VERIFY_SQL),
        ("SNAPSHOT_IDENTITY", SNAPSHOT_SQL),
        ("SCHEMA_INTROSPECTION", SCHEMA_INTROSPECTION_SQL),
        ("STORED_MANIFEST_LOAD", STORED_MANIFEST_SQL),
        ("MANIFEST_REBUILD", MANIFEST_REBUILD_SQL),
        ("ENDPOINT_VALUE_QUERY", ENDPOINT_QUERY),
    )
}
SQL_TEMPLATE_SEQUENCE = tuple(
    hashlib.sha256(template.encode()).hexdigest()
    for template in (
        TRANSACTION_CONTROL_SQL, ISOLATION_VERIFY_SQL, READ_ONLY_VERIFY_SQL,
        SNAPSHOT_SQL, SCHEMA_INTROSPECTION_SQL, STORED_MANIFEST_SQL,
        MANIFEST_REBUILD_SQL, ENDPOINT_QUERY,
    )
)


class FXRunActivationClosed(RuntimeError):
    """The separately governed live-run activation is absent or unauthorized."""


class FXRunRecoveryDesignConflict(RuntimeError):
    """V15 cannot authenticate or represent the available RUNNING recovery evidence."""


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def _hash_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _hash_object(value: Any) -> str:
    return _hash_bytes(_canonical_bytes(value))


def _require_exact_keys(value: Any, keys: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != keys:
        raise ValueError(f"{label} schema differs")
    return value


def _require_hash(value: Any, label: str) -> str:
    if type(value) is not str or HASH_RE.fullmatch(value) is None:
        raise ValueError(f"{label} hash differs")
    return value


def classify_sql_template(template_sha256: Any, statement_template: Any) -> str:
    digest = _require_hash(template_sha256, "SQL template")
    if type(statement_template) is not str or digest not in SQL_TEMPLATE_REGISTRY:
        raise ValueError("SQL template is not frozen")
    sql_class, frozen = SQL_TEMPLATE_REGISTRY[digest]
    if statement_template != frozen or _hash_bytes(statement_template.encode()) != digest:
        raise ValueError("SQL template bytes differ")
    if sql_class == "ENDPOINT_VALUE_QUERY" and digest != ENDPOINT_QUERY_SHA256:
        raise ValueError("endpoint query contract differs")
    return sql_class


def _load_exact_json(path: Path, expected_hash: str, label: str) -> dict[str, Any]:
    raw = path.read_bytes()
    if _hash_bytes(raw) != expected_hash:
        raise ValueError(f"{label} bytes differ")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError(f"{label} schema differs")
    return value


def _resolve_pointer(document: Mapping[str, Any], pointer: str) -> Any:
    if not pointer.startswith("/"):
        raise ValueError("active clause pointer differs")
    value: Any = document
    for raw_part in pointer[1:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if not isinstance(value, Mapping) or part not in value:
            raise ValueError("active clause pointer missing")
        value = value[part]
    return value


def validate_active_manifest(design: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    if "active_clause_manifest" not in design:
        design = _load_exact_json(
            REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v10-2026-08-09.json",
            "a75ba9578df0d69d3f3551d88c84b4548550709c988f1a2c3b1a09080b987e01",
            "FX v10 active design",
        )
    manifest = _require_exact_keys(design.get("active_clause_manifest"), {"semantics", "clauses", "validation"}, "active clause manifest")
    clauses = manifest["clauses"]
    if not isinstance(clauses, list) or len(clauses) != 20:
        raise ValueError("active clause cardinality differs")
    pairs: list[tuple[str, str]] = []
    for item in clauses:
        pair = _require_exact_keys(item, {"sha256", "pointer"}, "active clause")
        digest = _require_hash(pair["sha256"], "active clause source")
        pointer = pair["pointer"]
        if type(pointer) is not str or digest not in DESIGN_SOURCE_PATHS:
            raise ValueError("active clause source differs")
        source = _load_exact_json(DESIGN_SOURCE_PATHS[digest], digest, "active clause source")
        if _resolve_pointer(source, pointer) is None:
            raise ValueError("active clause is inactive")
        pairs.append((digest, pointer))
    if len(set(pairs)) != len(pairs):
        raise ValueError("active clause duplicated")
    return tuple(pairs)


def validate_construction_governance() -> None:
    chain_paths = (*DESIGN_CHAIN[:-1], (DESIGN_PATH, DESIGN_SHA256))
    chain = [_load_exact_json(path, digest, f"FX v{index} design") for index, (path, digest) in enumerate(chain_paths, start=11)]
    validate_active_manifest(chain[-1])
    predecessor_hashes = (
        "a75ba9578df0d69d3f3551d88c84b4548550709c988f1a2c3b1a09080b987e01",
        *[digest for _, digest in DESIGN_CHAIN[:-1]],
    )
    for index, (design, predecessor_hash) in enumerate(zip(chain, predecessor_hashes, strict=True), start=11):
        binding = design.get("bindings", {}).get(f"v{index - 1}_design")
        if not isinstance(binding, Mapping) or binding.get("sha256") != predecessor_hash:
            raise ValueError(f"FX v{index} predecessor binding differs")
    review = _load_exact_json(DESIGN_REVIEW_PATH, DESIGN_REVIEW_SHA256, "FX v17 design review")
    if review.get("reviewed_artifact", {}).get("expected_sha256") != DESIGN_SHA256:
        raise ValueError("FX v17 design review binding differs")
    if review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}:
        raise ValueError("FX v17 design review is not clean")
    request = _load_exact_json(CONSTRUCTION_REQUEST_PATH, CONSTRUCTION_REQUEST_SHA256, "FX v17 construction request")
    if request.get("bindings", {}).get("live_run_design", {}).get("sha256") != DESIGN_SHA256 or request.get("bindings", {}).get("independent_design_review", {}).get("sha256") != DESIGN_REVIEW_SHA256:
        raise ValueError("FX v17 construction request binding differs")
    acceptance = _load_exact_json(CONSTRUCTION_ACCEPTANCE_PATH, CONSTRUCTION_ACCEPTANCE_SHA256, "FX construction acceptance")
    if acceptance.get("artifact") != "stage3_outcome_FX_policy_v3_live_run_v17_owner_construction_acceptance" or acceptance.get("owner_profile_id") != OWNER_PROFILE_ID or acceptance.get("owner_identity") != OWNER_IDENTITY:
        raise ValueError("FX construction acceptance identity differs")
    if acceptance.get("accepted_request") != {
        "path": CONSTRUCTION_REQUEST_PATH.relative_to(REPO_ROOT).as_posix(),
        "sha256": CONSTRUCTION_REQUEST_SHA256,
    }:
        raise ValueError("FX construction request binding differs")
    if acceptance.get("bindings") != {"independent_design_review_sha256": DESIGN_REVIEW_SHA256, "live_run_design_sha256": DESIGN_SHA256}:
        raise ValueError("FX construction acceptance design binding differs")
    authorization = acceptance.get("authorization")
    expected_true = {"implementation", "synthetic_adversarial_tests", "independent_implementation_review"}
    if not isinstance(authorization, Mapping) or set(authorization) != expected_true | {
        "database_or_private_value_query", "reconciliation_execution", "PIT_use",
        "feature_construction", "calibration", "selection", "admission", "allocation",
        "deployment", "orders", "trades",
    }:
        raise ValueError("FX construction authority schema differs")
    if any(authorization[key] is not True for key in expected_true) or any(
        authorization[key] is not False for key in authorization if key not in expected_true
    ):
        raise ValueError("FX construction authority differs")


def _installed_uv_version() -> str:
    try:
        value = importlib.metadata.version("uv")
    except importlib.metadata.PackageNotFoundError:
        executable = shutil.which("uv")
        if executable is None:
            raise ValueError("uv runtime is unavailable")
        try:
            result = subprocess.run(
                [executable, "--version"], check=True, capture_output=True,
                text=True, timeout=5, env={"PATH": str(Path(executable).parent)},
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("uv runtime version unavailable") from exc
        match = re.fullmatch(r"uv\s+([0-9]+(?:\.[0-9]+){1,3}(?:[-+][0-9A-Za-z.-]+)?)\s*", result.stdout)
        if match is None:
            raise ValueError("uv runtime version differs")
        value = match.group(1)
    if type(value) is not str or re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}(?:[-+][0-9A-Za-z.-]+)?", value) is None:
        raise ValueError("uv runtime version differs")
    return value


def _resolve_project_closure(roots: set[str]) -> tuple[set[str], set[str]]:
    api_root = REPO_ROOT / "services/api"
    pending = list(roots)
    visited: set[str] = set()
    external_modules: set[str] = set()

    def local_module(name: str) -> list[Path]:
        base = api_root / Path(*name.split("."))
        candidates = [base.with_suffix(".py"), base / "__init__.py"]
        return [path for path in candidates if path.is_file() and not path.is_symlink()]

    while pending:
        relative = pending.pop()
        if relative in visited or not relative.endswith(".py"):
            continue
        visited.add(relative)
        path = REPO_ROOT / relative
        module_parts = list(Path(relative).relative_to("services/api").with_suffix("").parts)
        package_parts = module_parts[:-1] if module_parts[-1] != "__init__" else module_parts[:-1]
        tree = ast.parse(path.read_text())
        names: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    keep = len(package_parts) - node.level + 1
                    if keep < 0:
                        raise ValueError("relative import escapes project package")
                    base_parts = package_parts[:keep] + (node.module.split(".") if node.module else [])
                else:
                    base_parts = node.module.split(".") if node.module else []
                if base_parts:
                    names.append(".".join(base_parts))
                    names.extend(".".join(base_parts + [alias.name]) for alias in node.names if alias.name != "*")
        for name in names:
            local_paths = local_module(name)
            if local_paths:
                for local in local_paths:
                    pending.append(local.relative_to(REPO_ROOT).as_posix())
                    parent = local.parent
                    while parent != api_root and api_root in parent.parents:
                        initializer = parent / "__init__.py"
                        if initializer.is_file() and not initializer.is_symlink():
                            pending.append(initializer.relative_to(REPO_ROOT).as_posix())
                        parent = parent.parent
            elif name.split(".")[0] not in sys.stdlib_module_names:
                external_modules.add(name.split(".")[0])
    return visited, external_modules


def _parse_hashed_requirements_lock(raw: bytes) -> dict[str, str]:
    try:
        text_value = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("requirements lock encoding differs") from exc
    logical: list[str] = []
    current = ""
    for source_line in text_value.splitlines():
        line = source_line.strip()
        if not line or line.startswith("#"):
            continue
        current += (" " if current else "") + line.removesuffix("\\").strip()
        if not line.endswith("\\"):
            logical.append(current); current = ""
    if current:
        raise ValueError("requirements lock continuation differs")
    locked: dict[str, str] = {}
    pattern = re.compile(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)(?:\s+--hash=sha256:[0-9a-f]{64})+")
    for line in logical:
        if pattern.fullmatch(line) is None:
            raise ValueError("requirements lock entry differs")
        name, version = line.split(None, 1)[0].split("==", 1)
        version = version.split()[0]
        normalized = canonicalize_name(name)
        if normalized in locked:
            raise ValueError("requirements lock distribution duplicated")
        locked[normalized] = version
    if not locked:
        raise ValueError("requirements lock is empty")
    return locked


def _expected_distribution_versions(external_modules: set[str], locked: Mapping[str, str]) -> dict[str, str]:
    package_map = importlib.metadata.packages_distributions()
    direct: set[str] = set()
    for module in external_modules:
        distributions = {canonicalize_name(value) for value in package_map.get(module, [])}
        if len(distributions) != 1:
            raise ValueError("imported module distribution is ambiguous")
        direct.update(distributions)
    expected = set(direct)
    pending = list(direct)
    while pending:
        distribution = pending.pop()
        for raw_requirement in importlib.metadata.requires(distribution) or []:
            requirement = Requirement(raw_requirement)
            if requirement.marker is not None and not requirement.marker.evaluate({"extra": ""}):
                continue
            dependency = canonicalize_name(requirement.name)
            if dependency not in expected:
                expected.add(dependency); pending.append(dependency)
    if expected != set(locked):
        raise ValueError("requirements lock distribution closure differs")
    for distribution in sorted(expected):
        try:
            installed = importlib.metadata.version(distribution)
        except importlib.metadata.PackageNotFoundError as exc:
            raise ValueError("locked distribution is not installed") from exc
        if installed != locked[distribution]:
            raise ValueError("installed distribution version differs")
    return {name: locked[name] for name in sorted(expected)}


def validate_dependency_contract(contract: Mapping[str, Any]) -> None:
    keys = {"schema_version", "artifact", "entrypoint", "project_files", "requirements_lock", "interpreter_runtime", "dynamic_entrypoints"}
    contract = _require_exact_keys(contract, keys, "dependency contract")
    if contract["schema_version"] != "1.0" or contract["artifact"] != "stage3_outcome_FX_policy_v3_live_run_dependency_contract" or contract["entrypoint"] != "app.fund_policy.outcome_fx_live_run_v1.execute_authorized_run" or contract["dynamic_entrypoints"] != []:
        raise ValueError("dependency contract identity differs")
    project_files = contract["project_files"]
    if not isinstance(project_files, Mapping) or list(project_files) != sorted(project_files):
        raise ValueError("dependency project file order differs")
    resolved: dict[str, Path] = {}
    for raw_path, digest in project_files.items():
        if type(raw_path) is not str or raw_path.startswith(('/', '\\')) or ".." in Path(raw_path).parts or Path(raw_path).as_posix() != raw_path:
            raise ValueError("dependency project path differs")
        path = REPO_ROOT / raw_path
        if path.is_symlink() or not path.is_file() or REPO_ROOT not in path.resolve().parents:
            raise ValueError("dependency project path escapes")
        if _hash_bytes(path.read_bytes()) != _require_hash(digest, "dependency project file"):
            raise ValueError("dependency project file bytes differ")
        resolved[raw_path] = path
    floor = {
        "services/api/app/fund_policy/outcome_fx_live_run_v1.py",
        "services/api/tests/test_outcome_fx_live_run_v1.py",
        "services/api/app/fund_policy/outcome_fx_offline_kernel_v8.py",
        "services/api/app/fund_policy/outcome_fx_offline_kernel_v7.py",
        "services/api/app/fund_policy/outcome_fx_offline_kernel_v6.py",
        "services/api/app/fund_policy/outcome_fx_manifest_universe_v5.py",
        "services/api/app/fund_policy/outcome_fx_manifest_universe_v4.py",
        "services/api/app/fund_policy/outcome_fx_manifest_universe_v3.py",
        "services/api/app/fund_policy/macro_vintage_manifest.py",
        "docs/fund/stage4-canonical-real-evidence-execution-manifest-v1-2026-08-08.json",
    }
    python_floor = {path for path in floor if path.endswith(".py")}
    closure, _ = _resolve_project_closure(python_floor)
    expected_project_files = closure | (floor - python_floor)
    if set(project_files) != expected_project_files:
        raise ValueError("dependency project exact closure differs")
    _, runtime_external = _resolve_project_closure({"services/api/app/fund_policy/outcome_fx_live_run_v1.py"})
    lock = _require_exact_keys(contract["requirements_lock"], {"path", "sha256"}, "requirements lock")
    lock_path = REPO_ROOT / str(lock["path"])
    if lock_path.is_symlink() or not lock_path.is_file() or REPO_ROOT not in lock_path.resolve().parents or _hash_bytes(lock_path.read_bytes()) != _require_hash(lock["sha256"], "requirements lock"):
        raise ValueError("requirements lock differs")
    locked_distributions = _parse_hashed_requirements_lock(lock_path.read_bytes())
    _expected_distribution_versions(runtime_external, locked_distributions)
    runtime_keys = {"python_implementation", "python_version", "python_executable_sha256", "platform_system", "platform_machine", "uv_version"}
    runtime = _require_exact_keys(contract["interpreter_runtime"], runtime_keys, "interpreter runtime")
    actual_runtime = {
        "python_implementation": platform.python_implementation(),
        "python_version": platform.python_version(),
        "python_executable_sha256": _hash_bytes(Path(sys.executable).read_bytes()),
        "platform_system": platform.system(), "platform_machine": platform.machine(),
    }
    actual_runtime["uv_version"] = _installed_uv_version()
    if any(runtime[key] != value for key, value in actual_runtime.items()):
        raise ValueError("interpreter runtime differs")


def validate_implementation_review(review: Mapping[str, Any], *, implementation_hash: str, tests_hash: str, dependency_hash: str) -> None:
    keys = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "review_mode", "reviewed_files", "bindings", "findings", "severity_counts", "disposition", "authority"}
    review = _require_exact_keys(review, keys, "implementation review")
    if (review["schema_version"], review["artifact"], review["as_of_date"], review["owner_profile_id"], review["review_mode"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_live_run_v10_implementation_independent_review",
        "2026-08-09", OWNER_PROFILE_ID, "process_separated_independent_adversarial_implementation_review",
    ):
        raise ValueError("implementation review identity differs")
    expected_files = {
        "implementation": {"path": "services/api/app/fund_policy/outcome_fx_live_run_v1.py", "sha256": implementation_hash},
        "tests": {"path": "services/api/tests/test_outcome_fx_live_run_v1.py", "sha256": tests_hash},
    }
    if review["reviewed_files"] != expected_files:
        raise ValueError("implementation review file bindings differ")
    expected_bindings = {
        "design": {"path": DESIGN_PATH.relative_to(REPO_ROOT).as_posix(), "sha256": DESIGN_SHA256},
        "design_review": {"path": DESIGN_REVIEW_PATH.relative_to(REPO_ROOT).as_posix(), "sha256": DESIGN_REVIEW_SHA256},
        "owner_construction_acceptance": {"path": CONSTRUCTION_ACCEPTANCE_PATH.relative_to(REPO_ROOT).as_posix(), "sha256": CONSTRUCTION_ACCEPTANCE_SHA256},
        "dependency_contract": {"path": DEPENDENCY_CONTRACT_PATH.relative_to(REPO_ROOT).as_posix(), "sha256": dependency_hash},
    }
    if review["bindings"] != expected_bindings or review["findings"] != [] or review["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}:
        raise ValueError("implementation review findings or bindings differ")
    if review["disposition"] != {"clean": True, "eligible_for_activation_proposal": True, "database_run_authorized": False}:
        raise ValueError("implementation review disposition differs")
    expected_authority = {
        "implementation_review_record": True, "activation_proposal": False,
        "database_or_private_value_query": False, "reconciliation_execution": False,
        "PIT_use": False, "feature_construction": False, "calibration": False,
        "selection": False, "admission": False, "allocation": False,
        "deployment": False, "orders": False, "trades": False,
    }
    if review["authority"] != expected_authority:
        raise ValueError("implementation review authority differs")


def validate_activation_pair(
    proposal: Mapping[str, Any],
    acceptance: Mapping[str, Any],
    *,
    expected_bindings: Mapping[str, str],
    proposal_path: str,
    proposal_sha256: str,
) -> None:
    proposal = _require_exact_keys(proposal, PROPOSAL_KEYS, "activation proposal")
    fixed = (proposal["schema_version"], proposal["artifact"], proposal["owner_profile_id"], proposal["run_id"])
    if fixed != ("1.0", "stage3_outcome_FX_policy_v3_live_run_activation_proposal", OWNER_PROFILE_ID, RUN_ID):
        raise ValueError("activation proposal identity differs")
    bindings = _require_exact_keys(proposal["bindings"], PROPOSAL_BINDING_KEYS, "activation proposal bindings")
    if set(expected_bindings) != PROPOSAL_BINDING_KEYS or dict(bindings) != dict(expected_bindings):
        raise ValueError("activation proposal bindings differ")
    for key, value in bindings.items():
        _require_hash(value, key)
    if bindings["live_run_design_v3_sha256"] != DESIGN_SHA256 or bindings["live_run_design_v3_review_sha256"] != DESIGN_REVIEW_SHA256 or bindings["owner_construction_acceptance_sha256"] != CONSTRUCTION_ACCEPTANCE_SHA256:
        raise ValueError("activation proposal governance chain differs")
    if proposal["authorization"] != RUN_AUTHORITY:
        raise ValueError("activation proposal authority differs")
    acceptance_keys = {"schema_version", "artifact", "owner_profile_id", "owner_identity", "run_id", "accepted_proposal", "owner_statement", "authorization"}
    acceptance = _require_exact_keys(acceptance, acceptance_keys, "owner run acceptance")
    identity = (acceptance["schema_version"], acceptance["artifact"], acceptance["owner_profile_id"], acceptance["owner_identity"], acceptance["run_id"])
    if identity != ("1.0", "stage3_outcome_FX_policy_v3_live_run_owner_acceptance", OWNER_PROFILE_ID, OWNER_IDENTITY, RUN_ID):
        raise ValueError("owner run acceptance identity differs")
    accepted = _require_exact_keys(acceptance["accepted_proposal"], {"path", "sha256"}, "accepted proposal")
    if accepted != {"path": proposal_path, "sha256": proposal_sha256}:
        raise ValueError("accepted proposal binding differs")
    statement = acceptance["owner_statement"]
    if type(statement) is not str or proposal_sha256 not in statement or "one bounded FX database reconciliation run" not in statement:
        raise ValueError("owner run statement differs")
    if acceptance["authorization"] != proposal["authorization"]:
        raise ValueError("owner run authority differs")


def derive_endpoint_dates(anchor_manifest: Mapping[str, Any]) -> tuple[str, str]:
    try:
        anchors = anchor_manifest["deterministic_replay"]["anchor_dates"]
        count = anchor_manifest["sample_assessment"]["joint_anchor_count"]
    except (KeyError, TypeError) as exc:
        raise ValueError("anchor manifest pointers differ") from exc
    if type(count) is not int or count != 183 or not isinstance(anchors, list) or len(anchors) != count:
        raise ValueError("anchor count differs")
    normalized: list[str] = []
    for raw in anchors:
        if type(raw) is not str or ISO_DATE_RE.fullmatch(raw) is None:
            raise ValueError("anchor date grammar differs")
        try:
            parsed = date.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError("anchor date invalid") from exc
        if parsed.isoformat() != raw:
            raise ValueError("anchor date round trip differs")
        normalized.append(raw)
    if normalized != sorted(set(normalized)):
        raise ValueError("anchor dates are not unique and increasing")
    first, second = map(date.fromisoformat, normalized[-2:])
    if (second.year * 12 + second.month) - (first.year * 12 + first.month) != 1:
        raise ValueError("endpoint month adjacency differs")
    return normalized[-2], normalized[-1]


def validate_state(state: Mapping[str, Any], *, prior_bytes: bytes | None = None, terminal_bytes: bytes | None = None) -> None:
    state = _require_exact_keys(state, STATE_KEYS, "run state")
    fixed = (state["schema_version"], state["artifact"], state["owner_profile_id"], state["run_id"])
    if fixed != ("1.0", "stage3_outcome_FX_policy_v3_live_run_state", OWNER_PROFILE_ID, RUN_ID):
        raise ValueError("run state identity differs")
    for key in ("activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_sha256", "prior_state_sha256", "terminal_artifact_sha256"):
        _require_hash(state[key], key)
    rules = {
        "AUTHORIZED_NOT_STARTED": (0, ZERO_HASH, ZERO_HASH),
        "RUNNING": (1, _hash_bytes(prior_bytes) if prior_bytes is not None else None, ZERO_HASH),
        "COMPLETED": (2, _hash_bytes(prior_bytes) if prior_bytes is not None else None, _hash_bytes(terminal_bytes) if terminal_bytes is not None else None),
        "FAILED_TERMINAL": (2, _hash_bytes(prior_bytes) if prior_bytes is not None else None, _hash_bytes(terminal_bytes) if terminal_bytes is not None else None),
    }
    if state["state"] not in rules or type(state["generation"]) is not int:
        raise ValueError("run state enum differs")
    generation, prior_hash, terminal_hash = rules[state["state"]]
    if state["generation"] != generation or prior_hash is None or terminal_hash is None or state["prior_state_sha256"] != prior_hash or state["terminal_artifact_sha256"] != terminal_hash:
        raise ValueError("run state transition differs")


def _validate_paired_ledger(records: Any, *, keys: set[str], enum_key: str, allowed: Sequence[str], label: str, stop_after_failure: bool = True, unique_operations: bool = True) -> None:
    if not isinstance(records, list) or len(records) % 2:
        raise ValueError(f"{label} pair cardinality differs")
    seen: set[str] = set()
    for index, record in enumerate(records):
        record = _require_exact_keys(record, keys, label)
        if type(record["ordinal"]) is not int or record["ordinal"] != index + 1:
            raise ValueError(f"{label} ordinal differs")
        if record[enum_key] not in allowed:
            raise ValueError(f"{label} enum differs")
        if index % 2 == 0:
            if record["phase"] != "ATTEMPT" or record["outcome"] != "PENDING" or (unique_operations and record[enum_key] in seen):
                raise ValueError(f"{label} attempt differs")
            seen.add(record[enum_key])
        else:
            prior = records[index - 1]
            if record[enum_key] != prior[enum_key] or record.get("statement_template_sha256") != prior.get("statement_template_sha256") or record["phase"] != "RESULT" or record["outcome"] not in {"SUCCESS", "FAILURE"}:
                raise ValueError(f"{label} result differs")
            if stop_after_failure and record["outcome"] == "FAILURE" and index != len(records) - 1:
                raise ValueError(f"{label} continues after failure")


def validate_sql_ledger(records: Any, *, require_endpoint: bool = True) -> dict[str, int]:
    keys = {"ordinal", "class", "statement_template_sha256", "phase", "outcome"}
    _validate_paired_ledger(records, keys=keys, enum_key="class", allowed=SQL_CLASSES, label="SQL record", unique_operations=False)
    for record in records:
        digest = _require_hash(record["statement_template_sha256"], "SQL template")
        if digest not in SQL_TEMPLATE_REGISTRY or record["class"] != SQL_TEMPLATE_REGISTRY[digest][0]:
            raise ValueError("SQL ledger template class differs")
    attempts = [record for record in records if record["phase"] == "ATTEMPT"]
    attempted_hashes = tuple(record["statement_template_sha256"] for record in attempts)
    expected_hashes = SQL_TEMPLATE_SEQUENCE if require_endpoint else SQL_TEMPLATE_SEQUENCE[:len(attempted_hashes)]
    if attempted_hashes != expected_hashes:
        raise ValueError("SQL ledger frozen sequence differs")
    endpoint_count = [record["class"] for record in attempts].count("ENDPOINT_VALUE_QUERY")
    if endpoint_count > 1 or (require_endpoint and endpoint_count != 1):
        raise ValueError("endpoint query accounting differs")
    return {name: sum(record["class"] == name for record in attempts) for name in SQL_CLASSES}


def validate_operation_ledger(records: Any, *, success: bool, external_primary: bool = False) -> None:
    if type(external_primary) is not bool or (success and external_primary):
        raise ValueError("operation ledger primary-failure context differs")
    keys = {"ordinal", "operation", "phase", "outcome"}
    _validate_paired_ledger(records, keys=keys, enum_key="operation", allowed=OPERATIONS, label="operation record", stop_after_failure=success)
    pairs = {records[index]["operation"]: records[index + 1]["outcome"] for index in range(0, len(records), 2)}
    order = [records[index]["operation"] for index in range(0, len(records), 2)]
    if success:
        expected = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
        if order != expected or set(pairs.values()) != {"SUCCESS"}:
            raise ValueError("successful operation sequence differs")
    else:
        if not records:
            return
        if order[0] != "ENGINE_CREATE":
            raise ValueError("failure lifecycle must begin with engine creation")
        if "POOL_INVALIDATE" in pairs and "POOL_CHECKIN" in pairs:
            raise ValueError("invalidate and checkin are mutually exclusive")
        if "ENGINE_DISPOSE" in pairs and order[-1] != "ENGINE_DISPOSE":
            raise ValueError("engine disposal ordering differs")
        close_succeeded_without_checkin = pairs.get("CONNECTION_CLOSE") == "SUCCESS" and "POOL_CHECKIN" not in pairs
        invalidation_causes = {
            "POOL_CHECKOUT": pairs.get("POOL_CHECKOUT") == "FAILURE",
            "CONNECTION_CLOSE": pairs.get("CONNECTION_CLOSE") == "FAILURE",
            "POOL_CHECKIN": close_succeeded_without_checkin,
        }
        prerequisites = {
            "DRIVER_CONNECT": pairs.get("ENGINE_CREATE") == "SUCCESS",
            "POOL_CHECKOUT": pairs.get("DRIVER_CONNECT") == "SUCCESS",
            "TRANSACTION_BEGIN": pairs.get("POOL_CHECKOUT") == "SUCCESS",
            "TRANSACTION_COMMIT": pairs.get("TRANSACTION_BEGIN") == "SUCCESS",
            "TRANSACTION_ROLLBACK": pairs.get("TRANSACTION_BEGIN") == "SUCCESS" and pairs.get("TRANSACTION_COMMIT") != "SUCCESS",
            "CONNECTION_CLOSE": pairs.get("POOL_CHECKOUT") == "SUCCESS",
            "POOL_CHECKIN": pairs.get("CONNECTION_CLOSE") == "SUCCESS" and "POOL_INVALIDATE" not in pairs,
            "POOL_INVALIDATE": pairs.get("ENGINE_CREATE") == "SUCCESS" and sum(invalidation_causes.values()) == 1,
            "ENGINE_DISPOSE": pairs.get("ENGINE_CREATE") == "SUCCESS",
        }
        if any(name in pairs and not allowed for name, allowed in prerequisites.items()):
            raise ValueError("failure lifecycle prerequisite differs")
        predecessor = {
            "DRIVER_CONNECT": "ENGINE_CREATE", "POOL_CHECKOUT": "DRIVER_CONNECT",
            "TRANSACTION_BEGIN": "POOL_CHECKOUT", "TRANSACTION_COMMIT": "TRANSACTION_BEGIN",
            "TRANSACTION_ROLLBACK": "TRANSACTION_BEGIN", "CONNECTION_CLOSE": "POOL_CHECKOUT",
            "POOL_CHECKIN": "CONNECTION_CLOSE", "ENGINE_DISPOSE": "ENGINE_CREATE",
        }
        if any(name in pairs and order.index(required) >= order.index(name) for name, required in predecessor.items()):
            raise ValueError("failure lifecycle ordering differs")
        if "CONNECTION_CLOSE" in pairs and any(order.index(name) > order.index("CONNECTION_CLOSE") for name in ("TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "TRANSACTION_ROLLBACK") if name in pairs):
            raise ValueError("failure lifecycle ordering differs")
        if "POOL_INVALIDATE" in pairs:
            causes = [name for name, present in invalidation_causes.items() if present]
            causal_operation = "CONNECTION_CLOSE" if causes[0] == "POOL_CHECKIN" else causes[0]
            if order.index(causal_operation) >= order.index("POOL_INVALIDATE"):
                raise ValueError("failure lifecycle ordering differs")
        if "POOL_CHECKIN" in pairs and pairs["POOL_CHECKIN"] != "SUCCESS":
            raise ValueError("failed checkin must be represented by absence and invalidation")
        if pairs.get("ENGINE_CREATE") == "SUCCESS" and "ENGINE_DISPOSE" not in pairs:
            raise ValueError("created engine was not disposed")
        if pairs.get("DRIVER_CONNECT") == "SUCCESS" and "POOL_CHECKOUT" not in pairs:
            raise ValueError("driver connection lacks checkout outcome")
        if pairs.get("POOL_CHECKOUT") == "SUCCESS" and "TRANSACTION_BEGIN" not in pairs and not external_primary:
            raise ValueError("checked out connection lacks transaction outcome")
        if pairs.get("TRANSACTION_BEGIN") == "SUCCESS" and not ({"TRANSACTION_COMMIT", "TRANSACTION_ROLLBACK"} & set(pairs)):
            raise ValueError("begun transaction lacks terminal operation")
        if pairs.get("TRANSACTION_COMMIT") == "FAILURE" and "TRANSACTION_ROLLBACK" not in pairs:
            raise ValueError("failed commit lacks rollback")
        if pairs.get("POOL_CHECKOUT") == "SUCCESS" and "CONNECTION_CLOSE" not in pairs:
            raise ValueError("acquired connection was not closed")
        connection_failure = sum(invalidation_causes.values()) == 1
        if connection_failure != ("POOL_INVALIDATE" in pairs):
            raise ValueError("connection failure invalidation differs")
        if pairs.get("CONNECTION_CLOSE") == "SUCCESS" and not connection_failure and "POOL_CHECKIN" not in pairs:
            raise ValueError("closed connection lacks checkin")
        if pairs.get("TRANSACTION_COMMIT") == "SUCCESS" and "TRANSACTION_ROLLBACK" in pairs:
            raise ValueError("committed transaction was rolled back")
        has_failure = any(outcome == "FAILURE" for outcome in pairs.values()) or "TRANSACTION_ROLLBACK" in pairs or connection_failure
        if not has_failure and not external_primary:
            raise ValueError("failure lifecycle has no failure cause")


def _ordered_cleanup_failures(operation_records: Any) -> list[str]:
    pairs = {
        operation_records[index]["operation"]: operation_records[index + 1]["outcome"]
        for index in range(0, len(operation_records), 2)
    }
    failures = [
        operation_records[index]["operation"]
        for index in range(0, len(operation_records), 2)
        if operation_records[index]["operation"] in CLEANUP_OPERATIONS
        and operation_records[index + 1]["outcome"] == "FAILURE"
    ]
    if pairs.get("CONNECTION_CLOSE") == "SUCCESS" and "POOL_CHECKIN" not in pairs and "POOL_INVALIDATE" in pairs:
        invalidation_index = failures.index("POOL_INVALIDATE") if "POOL_INVALIDATE" in failures else len(failures)
        failures.insert(invalidation_index, "POOL_CHECKIN")
    return failures


def _derive_primary_failure_source(operation_records: Any, sql_records: Any, *, primary_before_cleanup: bool) -> str:
    if not primary_before_cleanup:
        cleanup = _ordered_cleanup_failures(operation_records)
        if not cleanup:
            raise ValueError("first cleanup failure evidence is absent")
        return "CLEANUP:" + cleanup[0]
    for index in range(0, len(sql_records), 2):
        if sql_records[index + 1]["outcome"] == "FAILURE":
            return "SQL:" + sql_records[index]["class"]
    for index in range(0, len(operation_records), 2):
        operation = operation_records[index]["operation"]
        if operation not in CLEANUP_OPERATIONS and operation_records[index + 1]["outcome"] == "FAILURE":
            return "OPERATION:" + operation
    return "EXTERNAL"


def _derive_public_failure_class(operation_records: Any, sql_records: Any) -> str:
    sql_failure_classes = {
        "TRANSACTION_CONTROL": "TRANSACTION_FAILURE",
        "TRANSACTION_CHARACTERISTIC_VERIFY": "TRANSACTION_FAILURE",
        "SNAPSHOT_IDENTITY": "TRANSACTION_FAILURE",
        "SCHEMA_INTROSPECTION": "MANIFEST_FAILURE",
        "STORED_MANIFEST_LOAD": "MANIFEST_FAILURE",
        "MANIFEST_REBUILD": "MANIFEST_FAILURE",
        "ENDPOINT_VALUE_QUERY": "ENDPOINT_QUERY_FAILURE",
    }
    for index in range(0, len(sql_records), 2):
        if sql_records[index + 1]["outcome"] == "FAILURE":
            return sql_failure_classes[sql_records[index]["class"]]
    operation_results = {
        operation_records[index]["operation"]: operation_records[index + 1]["outcome"]
        for index in range(0, len(operation_records), 2)
    }
    if any(
        outcome == "FAILURE" and operation not in CLEANUP_OPERATIONS
        for operation, outcome in operation_results.items()
    ):
        return "TRANSACTION_FAILURE"
    if not operation_records and not sql_records:
        return "DATABASE_ENVIRONMENT_FAILURE"
    if (
        operation_results.get("TRANSACTION_COMMIT") == "SUCCESS"
        and operation_results.get("ENGINE_DISPOSE") == "SUCCESS"
    ):
        return "DURABILITY_FAILURE"
    successful_sql = [
        sql_records[index]["class"]
        for index in range(0, len(sql_records), 2)
        if sql_records[index + 1]["outcome"] == "SUCCESS"
    ]
    if successful_sql:
        last_sql = successful_sql[-1]
        if last_sql == "ENDPOINT_VALUE_QUERY":
            return "SELECTION_ABSTENTION"
        if last_sql in {"SCHEMA_INTROSPECTION", "STORED_MANIFEST_LOAD", "MANIFEST_REBUILD"}:
            return "MANIFEST_FAILURE"
    return "TRANSACTION_FAILURE"


def validate_private_failure_evidence(
    evidence: Mapping[str, Any],
    *,
    failed_receipt_bytes: bytes,
    proposal_hash: str,
    acceptance_hash: str,
    implementation_review_hash: str,
) -> None:
    evidence = _require_exact_keys(evidence, PRIVATE_FAILURE_EVIDENCE_KEYS, "private failure evidence")
    if (evidence["schema_version"], evidence["artifact"], evidence["owner_profile_id"], evidence["run_id"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_private_failure_evidence", OWNER_PROFILE_ID, RUN_ID,
    ):
        raise ValueError("private failure evidence identity differs")
    bindings = (evidence["activation_proposal_sha256"], evidence["owner_run_acceptance_sha256"], evidence["implementation_review_sha256"])
    if bindings != (proposal_hash, acceptance_hash, implementation_review_hash):
        raise ValueError("private failure evidence governance binding differs")
    for value, label in zip(bindings, ("proposal", "owner acceptance", "implementation review"), strict=True):
        _require_hash(value, label)
    if evidence["failed_receipt_sha256"] != _hash_bytes(failed_receipt_bytes):
        raise ValueError("private failure evidence receipt binding differs")
    receipt = json.loads(failed_receipt_bytes)
    validate_terminal_receipt(receipt, success=False)
    if receipt["artifact"] != "stage3_outcome_FX_policy_v3_failed_receipt" or receipt["failure_class"] != evidence["public_failure_class"]:
        raise ValueError("private failure evidence public classification differs")
    primary_before_cleanup = evidence["first_cleanup_failure"] is None
    validate_operation_ledger(evidence["operation_ledger"], success=False, external_primary=primary_before_cleanup)
    validate_sql_ledger(evidence["SQL_ledger"], require_endpoint=False)
    ordered = _ordered_cleanup_failures(evidence["operation_ledger"])
    expected_source = _derive_primary_failure_source(
        evidence["operation_ledger"], evidence["SQL_ledger"],
        primary_before_cleanup=primary_before_cleanup,
    )
    expected_first = None if primary_before_cleanup else (ordered[0] if ordered else None)
    expected_secondary = ordered if primary_before_cleanup else ordered[1:]
    if evidence["primary_failure_source"] != expected_source or evidence["first_cleanup_failure"] != expected_first or evidence["secondary_cleanup_failures"] != expected_secondary:
        raise ValueError("private cleanup failure precedence differs")
    if not primary_before_cleanup and not ordered:
        raise ValueError("first cleanup failure evidence is absent")
    if _canonical_bytes(receipt) != failed_receipt_bytes:
        raise ValueError("failed receipt bytes are not canonical")


def build_private_failure_evidence(
    operation_records: Any,
    sql_records: Any,
    *,
    public_failure_class: str,
    primary_before_cleanup: bool,
    failed_receipt: Mapping[str, Any],
    proposal_hash: str,
    acceptance_hash: str,
    implementation_review_hash: str,
) -> dict[str, Any]:
    if public_failure_class not in FAILURE_CLASSES or type(primary_before_cleanup) is not bool:
        raise ValueError("private failure classification differs")
    validate_operation_ledger(operation_records, success=False, external_primary=primary_before_cleanup)
    validate_sql_ledger(sql_records, require_endpoint=False)
    failed_receipt_bytes = _canonical_bytes(failed_receipt)
    validate_terminal_receipt(failed_receipt, success=False)
    ordered_cleanup_failures = _ordered_cleanup_failures(operation_records)
    if not primary_before_cleanup and not ordered_cleanup_failures:
        raise ValueError("first cleanup failure evidence is absent")
    evidence = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_private_failure_evidence",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash,
        "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": implementation_review_hash,
        "failed_receipt_sha256": _hash_bytes(failed_receipt_bytes),
        "public_failure_class": public_failure_class,
        "primary_failure_source": _derive_primary_failure_source(
            operation_records, sql_records, primary_before_cleanup=primary_before_cleanup,
        ),
        "first_cleanup_failure": None if primary_before_cleanup else ordered_cleanup_failures[0],
        "secondary_cleanup_failures": ordered_cleanup_failures if primary_before_cleanup else ordered_cleanup_failures[1:],
        "operation_ledger": deepcopy(operation_records),
        "SQL_ledger": deepcopy(sql_records),
    }
    if _canonical_bytes(json.loads(_canonical_bytes(evidence))) != _canonical_bytes(evidence):
        raise ValueError("private failure evidence canonicalization differs")
    validate_private_failure_evidence(
        evidence, failed_receipt_bytes=failed_receipt_bytes,
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    return evidence


def validate_cleanup_absence_proof(
    proof: Mapping[str, Any], *, selected_receipt_bytes: bytes,
    proposal_hash: str, acceptance_hash: str, implementation_review_hash: str,
) -> None:
    proof = _require_exact_keys(proof, ABSENCE_PROOF_KEYS, "cleanup evidence absence proof")
    if (proof["schema_version"], proof["artifact"], proof["owner_profile_id"], proof["run_id"], proof["cleanup_failure_count"], proof["proof_result"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_cleanup_evidence_absence_proof", OWNER_PROFILE_ID, RUN_ID, 0, "ABSENT_PROVEN_EMPTY",
    ):
        raise ValueError("cleanup evidence absence proof identity differs")
    if (proof["activation_proposal_sha256"], proof["owner_run_acceptance_sha256"], proof["implementation_review_sha256"]) != (proposal_hash, acceptance_hash, implementation_review_hash):
        raise ValueError("cleanup evidence absence proof governance differs")
    if proof["selected_receipt_sha256"] != _hash_bytes(selected_receipt_bytes):
        raise ValueError("cleanup evidence absence proof receipt differs")
    receipt = json.loads(selected_receipt_bytes)
    if _canonical_bytes(receipt) != selected_receipt_bytes:
        raise ValueError("cleanup evidence absence proof receipt is not canonical")
    validate_terminal_receipt(receipt, success=False)
    validate_operation_ledger(proof["operation_records"], success=False, external_primary=True)
    validate_sql_ledger(proof["SQL_records"], require_endpoint=False)
    if _ordered_cleanup_failures(proof["operation_records"]):
        raise ValueError("cleanup evidence absence proof contains cleanup failure")
    expected_failure_class = _derive_public_failure_class(
        proof["operation_records"], proof["SQL_records"],
    )
    if receipt["failure_class"] != expected_failure_class:
        raise ValueError("cleanup evidence absence proof failure class differs")


def build_cleanup_absence_proof(
    operation_records: Any, sql_records: Any, *, selected_receipt: Mapping[str, Any],
    proposal_hash: str, acceptance_hash: str, implementation_review_hash: str,
) -> dict[str, Any]:
    selected_bytes = _canonical_bytes(selected_receipt)
    proof = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_cleanup_evidence_absence_proof",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash,
        "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": implementation_review_hash,
        "selected_receipt_sha256": _hash_bytes(selected_bytes),
        "operation_records": deepcopy(operation_records), "SQL_records": deepcopy(sql_records),
        "cleanup_failure_count": 0, "proof_result": "ABSENT_PROVEN_EMPTY",
    }
    validate_cleanup_absence_proof(
        proof, selected_receipt_bytes=selected_bytes, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash,
    )
    return proof


def validate_snapshot_identity(value: Any) -> str:
    if type(value) is not str or re.fullmatch(r"(?:0|[1-9][0-9]*):(?:0|[1-9][0-9]*):(?:(?:0|[1-9][0-9]*)(?:,(?:0|[1-9][0-9]*))*)?", value) is None:
        raise ValueError("transaction snapshot identity differs")
    lower_text, upper_text, active_text = value.split(":", 2)
    lower, upper = int(lower_text), int(upper_text)
    active = [int(item) for item in active_text.split(",")] if active_text else []
    if lower > upper or active != sorted(set(active)) or any(item < lower or item >= upper for item in active):
        raise ValueError("transaction snapshot identity differs")
    return value


def encode_operation_lifecycle(records: Any, *, snapshot_id: str | None = None) -> list[dict[str, Any]]:
    validate_operation_ledger(records, success=True)
    encoded: list[str] = []
    if snapshot_id is not None:
        snapshot_id = validate_snapshot_identity(snapshot_id)
        encoded.append("SNAPSHOT_V10:" + base64.urlsafe_b64encode(_canonical_bytes({"snapshot_id": snapshot_id})).decode().rstrip("="))
    encoded.extend(
        "OP_V10:" + base64.urlsafe_b64encode(_canonical_bytes(record)).decode().rstrip("=")
        for record in records
    )
    return [
        {
            "ordinal": index + 1,
            "event": value,
        }
        for index, value in enumerate(encoded)
    ]


def _decode_lifecycle_evidence(lifecycle: Any) -> tuple[str | None, list[dict[str, Any]]]:
    if not isinstance(lifecycle, list):
        raise ValueError("lifecycle ledger differs")
    records: list[dict[str, Any]] = []
    snapshot_id: str | None = None
    for index, item in enumerate(lifecycle):
        item = _require_exact_keys(item, {"ordinal", "event"}, "lifecycle record")
        if type(item["ordinal"]) is not int or item["ordinal"] != index + 1 or type(item["event"]) is not str:
            raise ValueError("lifecycle record differs")
        prefix = "SNAPSHOT_V10:" if item["event"].startswith("SNAPSHOT_V10:") else "OP_V10:" if item["event"].startswith("OP_V10:") else None
        if prefix is None or (prefix == "SNAPSHOT_V10:" and (index != 0 or snapshot_id is not None)):
            raise ValueError("lifecycle record differs")
        encoded = item["event"][len(prefix):]
        if "=" in encoded or re.fullmatch(r"[A-Za-z0-9_-]+", encoded) is None:
            raise ValueError("lifecycle operation encoding differs")
        try:
            raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
            record = json.loads(raw)
        except Exception as exc:
            raise ValueError("lifecycle operation encoding differs") from exc
        if _canonical_bytes(record) != raw:
            raise ValueError("lifecycle operation canonicalization differs")
        if prefix == "SNAPSHOT_V10:":
            record = _require_exact_keys(record, {"snapshot_id"}, "snapshot evidence")
            snapshot_id = validate_snapshot_identity(record["snapshot_id"])
        else:
            records.append(record)
    validate_operation_ledger(records, success=True)
    if encode_operation_lifecycle(records, snapshot_id=snapshot_id) != lifecycle:
        raise ValueError("lifecycle operation round trip differs")
    return snapshot_id, records


def decode_operation_lifecycle(lifecycle: Any) -> list[dict[str, Any]]:
    return _decode_lifecycle_evidence(lifecycle)[1]


def validate_publication_events(events: Any, *, success: bool, private_failure_evidence_applicable: bool = False) -> None:
    if type(private_failure_evidence_applicable) is not bool or (success and private_failure_evidence_applicable):
        raise ValueError("publication private-evidence context differs")
    if not isinstance(events, list) or any(type(item) is not str for item in events):
        raise ValueError("publication events schema differs")
    if events.count("PRIVATE_FAILURE_EVIDENCE_DURABLE") != int(private_failure_evidence_applicable):
        raise ValueError("publication private-evidence cardinality differs")
    required = (
        ["SQL_SUCCESS", "TRANSACTION_COMMIT_SUCCESS", "CONNECTION_CLOSE_SUCCESS", "POOL_CHECKIN_SUCCESS", "ENGINE_DISPOSE_SUCCESS", "PRIVATE_ENVELOPE_DURABLE", "COMPLETED_RECEIPT_DURABLE", "CAS_COMPLETED"]
        if success else
        ["REQUIRED_CLEANUP_ATTEMPTED"]
        + (["PRIVATE_FAILURE_EVIDENCE_DURABLE"] if private_failure_evidence_applicable else [])
        + ["FAILED_OR_RECOVERY_RECEIPT_DURABLE", "CAS_FAILED_TERMINAL"]
    )
    positions = []
    for item in required:
        if events.count(item) != 1:
            raise ValueError("publication event cardinality differs")
        positions.append(events.index(item))
    if positions != sorted(positions):
        raise ValueError("publication ordering differs")


def validate_nonce(nonce_b64: Any) -> bytes:
    if type(nonce_b64) is not str or "=" in nonce_b64 or re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce_b64) is None:
        raise ValueError("private nonce encoding differs")
    try:
        decoded = base64.urlsafe_b64decode(nonce_b64 + "=")
    except Exception as exc:
        raise ValueError("private nonce encoding differs") from exc
    if len(decoded) != 32 or base64.urlsafe_b64encode(decoded).decode().rstrip("=") != nonce_b64:
        raise ValueError("private nonce differs")
    return decoded


def sealed_envelope_commitment(envelope: Mapping[str, Any], *, proposal_sha256: str, acceptance_sha256: str) -> str:
    _require_hash(proposal_sha256, "proposal")
    _require_hash(acceptance_sha256, "owner acceptance")
    validate_nonce(envelope.get("nonce_b64"))
    preimage = {
        "activation_proposal_sha256": proposal_sha256,
        "domain": DOMAIN,
        "envelope": envelope,
        "owner_run_acceptance_sha256": acceptance_sha256,
    }
    return _hash_object(preimage)


def validate_private_envelope(envelope: Mapping[str, Any]) -> None:
    envelope = _require_exact_keys(envelope, PRIVATE_ENVELOPE_KEYS, "private envelope")
    fixed = (envelope["schema_version"], envelope["artifact"], envelope["owner_profile_id"], envelope["run_id"])
    if fixed != ("1.0", "stage3_outcome_FX_policy_v3_private_envelope", OWNER_PROFILE_ID, RUN_ID):
        raise ValueError("private envelope identity differs")
    for key in ("activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_review_sha256"):
        _require_hash(envelope[key], key)
    validate_nonce(envelope["nonce_b64"])
    dates = envelope["derived_endpoint_dates"]
    if not isinstance(dates, list) or len(dates) != 2 or dates != sorted(set(dates)) or any(type(value) is not str or ISO_DATE_RE.fullmatch(value) is None or date.fromisoformat(value).isoformat() != value for value in dates):
        raise ValueError("private envelope dates differ")
    result = _require_exact_keys(envelope["private_result"], {"endpoint_dates", "selected_levels"}, "private result")
    if result["endpoint_dates"] != dates or not isinstance(result["selected_levels"], list) or len(result["selected_levels"]) != 2:
        raise ValueError("private result dates differ")
    for index, level in enumerate(result["selected_levels"]):
        level = _require_exact_keys(level, {"observation_date", "USD_per_EUR"}, "selected level")
        if level["observation_date"] != dates[index] or type(level["USD_per_EUR"]) is not str or "e" in level["USD_per_EUR"].casefold():
            raise ValueError("selected level schema differs")
        try:
            number = Decimal(level["USD_per_EUR"])
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("selected level differs") from exc
        canonical = format(number, "f")
        if not number.is_finite() or number <= 0 or canonical != level["USD_per_EUR"]:
            raise ValueError("selected level differs")
    bundle = _require_exact_keys(envelope["proof_bundle"], {"endpoint_proofs", "execution_contract_hash", "manifest_verification"}, "proof bundle")
    _require_hash(bundle["execution_contract_hash"], "execution contract")
    if bundle["manifest_verification"] != MANIFEST_VERIFICATION:
        raise ValueError("manifest verification differs")
    endpoint_proofs = bundle["endpoint_proofs"]
    if not isinstance(endpoint_proofs, list) or len(endpoint_proofs) != 2:
        raise ValueError("endpoint proof count differs")
    expected_query = {
        "research_profile_id": PROFILE_ID, "source_registry_hash": REGISTRY_HASH,
        "source_id": SOURCE_ID, "series_id": SERIES_ID,
        "observation_dates": dates, "manifest_cutoff": CUTOFF,
    }
    manifest_hash = _hash_object(MANIFEST_VERIFICATION)
    ledger = _require_exact_keys(envelope["command_ledger"], {"lifecycle_events", "SQL_statements"}, "command ledger")
    snapshot_id, _ = _decode_lifecycle_evidence(ledger["lifecycle_events"])
    if snapshot_id is None:
        raise ValueError("snapshot evidence is absent")
    universe_binding: str | None = None
    for index, item in enumerate(endpoint_proofs):
        item = _require_exact_keys(item, {"observation_date", "proof"}, "endpoint proof")
        proof = _require_exact_keys(item["proof"], PROOF_KEYS, "endpoint proof body")
        if item["observation_date"] != dates[index] or proof["query_parameters"] != expected_query or proof["execution_contract_hash"] != bundle["execution_contract_hash"]:
            raise ValueError("endpoint proof cross binding differs")
        if (proof["manifest_hash"], proof["manifest_dataset_hash"], proof["manifest_row_count"], proof["manifest_verification_result_hash"]) != (MANIFEST_HASH, DATASET_HASH, MANIFEST_ROW_COUNT, manifest_hash):
            raise ValueError("endpoint manifest proof differs")
        integer_fields = ("complete_candidate_count", "latest_available_at_count", "winning_revision_row_count", "distinct_revision_id_count_at_latest_available_at", "manifest_row_count")
        if any(type(proof[key]) is not int or proof[key] <= 0 for key in integer_fields):
            raise ValueError("endpoint proof count differs")
        if proof["latest_available_at_count"] > proof["complete_candidate_count"] or proof["winning_revision_row_count"] != proof["latest_available_at_count"] or proof["distinct_revision_id_count_at_latest_available_at"] != 1:
            raise ValueError("endpoint proof count relation differs")
        if type(proof["selected_revision_id"]) is not str or not proof["selected_revision_id"].strip():
            raise ValueError("endpoint revision identity differs")
        for timestamp_key in ("selected_available_at", "selected_retrieved_at"):
            try:
                parsed_timestamp = datetime.fromisoformat(proof[timestamp_key])
            except (TypeError, ValueError) as exc:
                raise ValueError("endpoint proof timestamp differs") from exc
            if parsed_timestamp.tzinfo is None or parsed_timestamp.astimezone(timezone.utc).isoformat(timespec="microseconds") != proof[timestamp_key] or parsed_timestamp > datetime.fromisoformat(CUTOFF):
                raise ValueError("endpoint proof timestamp differs")
        if proof["query_contract_hash"] != ENDPOINT_QUERY_SHA256 or proof["manifest_cutoff"] != CUTOFF:
            raise ValueError("endpoint fixed proof binding differs")
        expected_execution_hash = _hash_object({"query_contract_hash": ENDPOINT_QUERY_SHA256, "query_parameters": expected_query, "manifest_verification": MANIFEST_VERIFICATION, "snapshot_id": snapshot_id})
        expected_snapshot_hash = _hash_object({"snapshot_id": snapshot_id, "isolation": "repeatable read", "read_only": "on"})
        if proof["execution_contract_hash"] != expected_execution_hash or proof["transaction_snapshot_hash"] != expected_snapshot_hash:
            raise ValueError("endpoint snapshot proof differs")
        if universe_binding is None:
            universe_binding = proof["complete_universe_binding_hash"]
        elif proof["complete_universe_binding_hash"] != universe_binding:
            raise ValueError("cross-date universe binding differs")
        for key in (key for key in proof if key.endswith("_hash")):
            _require_hash(proof[key], key)
    validate_sql_ledger(ledger["SQL_statements"])


def _verify_private_root() -> Path:
    try:
        metadata = PRIVATE_ROOT.lstat()
    except FileNotFoundError as exc:
        raise ValueError("private root is absent") from exc
    if not stat.S_ISDIR(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
        raise ValueError("private root ownership or mode differs")
    return PRIVATE_ROOT.resolve(strict=True)


def _verify_private_path(path: Path, *, must_exist: bool) -> None:
    root = _verify_private_root()
    if path.parent != PRIVATE_ROOT or path.parent.resolve(strict=True) != root:
        raise ValueError("private path containment differs")
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        if must_exist:
            raise ValueError("private file is absent")
        return
    if not stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1:
        raise ValueError("private file ownership or mode differs")


def _verify_open_private_descriptor(descriptor: int, label: str) -> None:
    metadata = os.fstat(descriptor)
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1:
        raise ValueError(f"{label} open file differs")


def _secure_read_private(path: Path, *, canonical_json: bool = True) -> bytes:
    _verify_private_path(path, must_exist=True)
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        _verify_open_private_descriptor(descriptor, "private")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            raw = stream.read()
    finally:
        os.close(descriptor)
    if canonical_json:
        try:
            value = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("private JSON differs") from exc
        if _canonical_bytes(value) != raw:
            raise ValueError("private JSON is not canonical")
    return raw


def _private_entry_exists(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _fsync_parent(path: Path) -> None:
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_no_replace(source: Path, destination: Path) -> None:
    """Atomically publish source while refusing to replace any destination."""
    library = ctypes.CDLL(None, use_errno=True)
    source_bytes, destination_bytes = os.fsencode(source), os.fsencode(destination)
    if sys.platform == "darwin" and hasattr(library, "renamex_np"):
        result = library.renamex_np(source_bytes, destination_bytes, 0x00000004)
    elif hasattr(library, "renameat2"):
        function = library.renameat2
        function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        function.restype = ctypes.c_int
        result = function(-100, source_bytes, -100, destination_bytes, 1)
    else:
        raise OSError(errno.ENOTSUP, "atomic no-replace rename is unavailable")
    if result != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise FileExistsError(error, os.strerror(error), destination)
        raise OSError(error, os.strerror(error), destination)


def _prepare_private_root() -> None:
    if PRIVATE_ROOT.exists() or PRIVATE_ROOT.is_symlink():
        _verify_private_root()
    else:
        PRIVATE_ROOT.mkdir(mode=0o700, parents=True, exist_ok=False)
        os.chmod(PRIVATE_ROOT, 0o700)
        _verify_private_root()
    _fsync_parent(PRIVATE_ROOT)


def _exclusive_write(path: Path, value: Mapping[str, Any]) -> bytes:
    _verify_private_path(path, must_exist=False)
    raw = _canonical_bytes(value)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        _verify_open_private_descriptor(descriptor, "private")
        with os.fdopen(descriptor, "wb", closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.close(descriptor)
    _fsync_parent(path)
    _verify_private_path(path, must_exist=True)
    return raw


def _verify_successor_directory(path: Path, *, create: bool) -> None:
    _verify_private_root()
    if path.parent != PRIVATE_ROOT:
        raise ValueError("successor directory containment differs")
    if not path.exists():
        if not create:
            return
        path.mkdir(mode=0o700, exist_ok=False)
        os.chmod(path, 0o700)
        _fsync_parent(path)
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
        raise ValueError("successor directory ownership or mode differs")
    for child in path.iterdir():
        child_metadata = child.lstat()
        if not stat.S_ISREG(child_metadata.st_mode) or stat.S_ISLNK(child_metadata.st_mode) or child_metadata.st_uid != os.getuid() or stat.S_IMODE(child_metadata.st_mode) != 0o600 or child_metadata.st_nlink != 1:
            raise ValueError("successor directory contains unsupported entry")


def _secure_read_successor(path: Path) -> bytes:
    _verify_successor_directory(path.parent, create=False)
    if path.parent not in {RECOVERY_RECEIPTS_DIR, PRIVATE_FAILURE_EVIDENCE_DIR, CLEANUP_ABSENCE_PROOFS_DIR}:
        raise ValueError("successor file containment differs")
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1:
        raise ValueError("successor file ownership or mode differs")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        _verify_open_private_descriptor(descriptor, "successor")
        raw = os.read(descriptor, metadata.st_size + 1)
    finally:
        os.close(descriptor)
    if _hash_bytes(raw) != path.name.removeprefix("sha256-").removesuffix(".json"):
        raise ValueError("successor filename hash differs")
    return raw


def _publish_content_addressed(directory: Path, staging_path: Path, value: Mapping[str, Any]) -> tuple[str, bytes]:
    _verify_successor_directory(directory, create=True)
    raw = _canonical_bytes(value)
    digest = _hash_bytes(raw)
    destination = directory / f"sha256-{digest}.json"
    if destination.exists() or destination.is_symlink():
        existing = _secure_read_successor(destination)
        if existing != raw:
            raise ValueError("content-addressed collision differs")
        return destination.relative_to(PRIVATE_ROOT).as_posix(), existing
    if _private_entry_exists(staging_path):
        staged = _secure_read_private(staging_path)
        if staged != raw:
            raise ValueError("content-addressed staging bytes differ")
    else:
        _exclusive_write(staging_path, value)
    if destination.exists() or destination.is_symlink():
        existing = _secure_read_successor(destination)
        if existing != raw:
            raise ValueError("content-addressed collision differs")
        return destination.relative_to(PRIVATE_ROOT).as_posix(), existing
    try:
        _atomic_no_replace(staging_path, destination)
    except FileExistsError:
        existing = _secure_read_successor(destination)
        if existing != raw:
            raise ValueError("content-addressed collision differs")
        return destination.relative_to(PRIVATE_ROOT).as_posix(), existing
    _fsync_parent(destination)
    published = _secure_read_successor(destination)
    if published != raw:
        raise ValueError("content-addressed publication differs")
    return destination.relative_to(PRIVATE_ROOT).as_posix(), published


def _read_successor_raw(path: Path) -> bytes:
    _verify_successor_directory(path.parent, create=False)
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1:
        raise ValueError("successor inventory file differs")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        _verify_open_private_descriptor(descriptor, "successor inventory")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            return stream.read()
    finally:
        os.close(descriptor)


def _terminal_artifact_raw(relative: str) -> bytes:
    path = PRIVATE_ROOT / relative
    if path.parent == PRIVATE_ROOT:
        return _secure_read_private(path)
    if path.parent in {RECOVERY_RECEIPTS_DIR, PRIVATE_FAILURE_EVIDENCE_DIR, CLEANUP_ABSENCE_PROOFS_DIR}:
        return _read_successor_raw(path)
    raise ValueError("terminal artifact path differs")


def _canonical_mapping(raw: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) and _canonical_bytes(value) == raw else None


def _receipt_semantically_valid(raw: bytes, *, proposal_hash: str, acceptance_hash: str, implementation_review_hash: str) -> bool:
    value = _canonical_mapping(raw)
    if value is None:
        return False
    try:
        validate_terminal_receipt(value, success=value.get("terminal_state") == "COMPLETED")
        _validate_current_artifact_bindings(
            value, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
    except (TypeError, ValueError):
        return False
    return True


def _successor_relative_paths() -> list[str]:
    values: list[str] = []
    for directory in (RECOVERY_RECEIPTS_DIR, PRIVATE_FAILURE_EVIDENCE_DIR, CLEANUP_ABSENCE_PROOFS_DIR):
        _verify_successor_directory(directory, create=False)
        if directory.exists():
            values.extend(path.relative_to(PRIVATE_ROOT).as_posix() for path in directory.iterdir())
    return sorted(values)


def build_preserved_terminal_inventory(
    *, selected_receipt_path: str, proposal_hash: str,
    acceptance_hash: str, implementation_review_hash: str,
) -> list[dict[str, Any]]:
    allowed_selected = selected_receipt_path == "failed-receipt.json" or (
        selected_receipt_path.startswith("recovery-receipts/sha256-") and selected_receipt_path.endswith(".json")
    )
    if not allowed_selected:
        raise ValueError("selected receipt path differs")
    paths = list(FIXED_TERMINAL_PATHS) + _successor_relative_paths()
    present_raw: dict[str, bytes] = {}
    for relative in paths:
        path = PRIVATE_ROOT / relative
        if path.exists() or path.is_symlink():
            present_raw[relative] = _terminal_artifact_raw(relative)
    receipt_raws = {
        relative: raw for relative, raw in present_raw.items()
        if relative.endswith("receipt.json") or relative.startswith("recovery-receipts/")
    }
    inventory: list[dict[str, Any]] = []
    for relative in paths:
        raw = present_raw.get(relative)
        if raw is None:
            inventory.append({"path": relative, "classification": "ABSENT", "sha256": None})
            continue
        valid = False
        if relative == "private-envelope.json":
            value = _canonical_mapping(raw)
            try:
                if value is not None:
                    validate_private_envelope(value)
                    _validate_current_artifact_bindings(value, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash)
                    valid = True
            except ValueError:
                valid = False
        elif relative == "completed-receipt.json":
            valid = _load_completed_pair(proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash)[0]
        elif relative == "failed-receipt.json" or relative == "recovery-failure-receipt.json" or relative.startswith("recovery-receipts/"):
            valid = _receipt_semantically_valid(raw, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash)
        elif relative == "private-failure-evidence.json" or relative.startswith("private-failure-evidence/"):
            value = _canonical_mapping(raw)
            if value is not None:
                for receipt_raw in receipt_raws.values():
                    try:
                        validate_private_failure_evidence(
                            value, failed_receipt_bytes=receipt_raw, proposal_hash=proposal_hash,
                            acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash,
                        )
                        valid = True; break
                    except ValueError:
                        pass
        elif relative.startswith("cleanup-absence-proofs/"):
            value = _canonical_mapping(raw)
            if value is not None:
                for receipt_raw in receipt_raws.values():
                    try:
                        validate_cleanup_absence_proof(
                            value, selected_receipt_bytes=receipt_raw, proposal_hash=proposal_hash,
                            acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash,
                        )
                        valid = True; break
                    except ValueError:
                        pass
        if "/" in relative:
            valid = valid and _hash_bytes(raw) == Path(relative).name.removeprefix("sha256-").removesuffix(".json")
        classification = "VALID_SELECTED" if valid and relative == selected_receipt_path else "VALID_CONTRADICTORY" if valid else "MALFORMED_PRESERVED"
        inventory.append({"path": relative, "classification": classification, "sha256": _hash_bytes(raw)})
    if sum(item["classification"] == "VALID_SELECTED" for item in inventory) != 1:
        raise ValueError("terminal inventory selected cardinality differs")
    return inventory


def validate_failed_terminal_commitment(
    commitment: Mapping[str, Any], *, proposal_hash: str,
    acceptance_hash: str, implementation_review_hash: str,
) -> tuple[bytes, dict[str, Any]]:
    commitment = _require_exact_keys(commitment, FAILED_TERMINAL_COMMITMENT_KEYS, "failed terminal commitment")
    if (commitment["schema_version"], commitment["artifact"], commitment["owner_profile_id"], commitment["run_id"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_failed_terminal_commitment", OWNER_PROFILE_ID, RUN_ID,
    ):
        raise ValueError("failed terminal commitment identity differs")
    if (commitment["activation_proposal_sha256"], commitment["owner_run_acceptance_sha256"], commitment["implementation_review_sha256"]) != (proposal_hash, acceptance_hash, implementation_review_hash):
        raise ValueError("failed terminal commitment governance differs")
    selected_path = commitment["selected_receipt_path"]
    if type(selected_path) is not str:
        raise ValueError("failed terminal selected path differs")
    selected_raw = _terminal_artifact_raw(selected_path)
    selected = _canonical_mapping(selected_raw)
    if selected is None or not _receipt_semantically_valid(selected_raw, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash):
        raise ValueError("failed terminal selected receipt differs")
    if selected.get("terminal_state") != "FAILED_TERMINAL" or commitment["selected_receipt_sha256"] != _hash_bytes(selected_raw):
        raise ValueError("failed terminal selected receipt binding differs")
    _require_hash(commitment["selected_receipt_sha256"], "failed terminal selected receipt")
    expected_inventory = build_preserved_terminal_inventory(
        selected_receipt_path=selected_path, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash,
    )
    if commitment["preserved_terminal_inventory"] != expected_inventory:
        raise ValueError("failed terminal inventory differs")
    completed_valid, _, _ = _load_completed_pair(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    if completed_valid:
        raise ValueError("failed terminal commitment conflicts with valid completed pair")
    relation_universe = _enumerate_reconstructible_ledger_relations(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    private_relations = relation_universe["private_relations"]
    proof_relations = relation_universe["proof_relations"]
    malformed_private_paths = relation_universe["malformed_private_paths"]

    status = commitment["private_evidence_status"]
    if status not in PRIVATE_EVIDENCE_STATUSES:
        raise ValueError("private evidence status differs")
    evidence_path, evidence_hash = commitment["private_failure_evidence_path"], commitment["private_failure_evidence_sha256"]
    proof_path, proof_hash = commitment["absence_proof_path"], commitment["absence_proof_sha256"]
    inventory_by_path = {item["path"]: item for item in expected_inventory}
    if status == "VALID":
        if type(evidence_path) is not str or not evidence_path.startswith("private-failure-evidence/sha256-") or type(evidence_hash) is not str or proof_path is not None or proof_hash is not None:
            raise ValueError("VALID private evidence relation differs")
        _require_hash(evidence_hash, "VALID private evidence")
        evidence_raw = _terminal_artifact_raw(evidence_path)
        if _hash_bytes(evidence_raw) != evidence_hash or inventory_by_path.get(evidence_path, {}).get("classification") != "VALID_CONTRADICTORY":
            raise ValueError("VALID private evidence inventory differs")
        evidence = _canonical_mapping(evidence_raw)
        if evidence is None:
            raise ValueError("VALID private evidence is malformed")
        relation_identities = {
            (relative, digest, _hash_bytes(receipt_raw))
            for relative, digest, _, receipt_raw, _ in private_relations
        }
        if len(relation_identities) != 1:
            raise ValueError("VALID private evidence relation cardinality differs")
        relative, digest, _, receipt_raw, _ = private_relations[0]
        if (
            (relative, digest, _hash_bytes(receipt_raw))
            != (evidence_path, evidence_hash, _hash_bytes(selected_raw))
            or receipt_raw != selected_raw
        ):
            raise ValueError("VALID private evidence receipt relation differs")
    elif status == "MALFORMED_PRESERVED":
        allowed_malformed_path = evidence_path == "private-failure-evidence.json" or (
            type(evidence_path) is str
            and evidence_path.startswith("private-failure-evidence/sha256-")
            and evidence_path.endswith(".json")
        )
        if not allowed_malformed_path or type(evidence_hash) is not str or proof_path is not None or proof_hash is not None:
            raise ValueError("MALFORMED private evidence relation differs")
        _require_hash(evidence_hash, "MALFORMED private evidence")
        raw = _terminal_artifact_raw(evidence_path)
        if _hash_bytes(raw) != evidence_hash or inventory_by_path.get(evidence_path) != {"path": evidence_path, "classification": "MALFORMED_PRESERVED", "sha256": evidence_hash}:
            raise ValueError("MALFORMED private evidence raw binding differs")
        if malformed_private_paths != [evidence_path]:
            raise ValueError("MALFORMED private evidence cardinality differs")
        if private_relations or proof_relations:
            raise ValueError("MALFORMED private evidence precedence differs")
    elif status == "ABSENT_PROVEN_EMPTY":
        if evidence_path is not None or evidence_hash is not None or type(proof_path) is not str or not proof_path.startswith("cleanup-absence-proofs/sha256-") or type(proof_hash) is not str:
            raise ValueError("ABSENT private evidence relation differs")
        _require_hash(proof_hash, "ABSENT cleanup proof")
        proof_raw = _terminal_artifact_raw(proof_path)
        if _hash_bytes(proof_raw) != proof_hash or inventory_by_path.get(proof_path, {}).get("classification") != "VALID_CONTRADICTORY":
            raise ValueError("ABSENT proof inventory differs")
        if private_relations:
            raise ValueError("ABSENT private evidence precedence differs")
        relation_identities = {
            (relative, digest, _hash_bytes(receipt_raw))
            for relative, digest, _, receipt_raw, _ in proof_relations
        }
        if len(relation_identities) != 1:
            raise ValueError("ABSENT proof relation cardinality differs")
        relative, digest, _, receipt_raw, _ = proof_relations[0]
        if (
            (relative, digest, _hash_bytes(receipt_raw))
            != (proof_path, proof_hash, _hash_bytes(selected_raw))
            or receipt_raw != selected_raw
        ):
            raise ValueError("ABSENT proof receipt relation differs")
    elif status == "UNAVAILABLE_AFTER_CRASH":
        if any(value is not None for value in (evidence_path, evidence_hash, proof_path, proof_hash)):
            raise ValueError("UNAVAILABLE_AFTER_CRASH evidence relation differs")
        if (
            not selected_path.startswith("recovery-receipts/sha256-")
            or not selected_path.endswith(".json")
            or selected.get("artifact") != "stage3_outcome_FX_policy_v3_recovery_failure_receipt"
            or selected.get("failure_class") != "RECOVERY_FAILURE"
        ):
            raise ValueError("UNAVAILABLE_AFTER_CRASH selected receipt differs")
        if private_relations:
            raise ValueError("UNAVAILABLE_AFTER_CRASH has reconstructible private evidence")
        if proof_relations:
            raise ValueError("UNAVAILABLE_AFTER_CRASH has reconstructible absence proof")
        if len(malformed_private_paths) == 1:
            raise ValueError("UNAVAILABLE_AFTER_CRASH malformed evidence precedence differs")
        envelope_valid, _, envelope = _load_optional_valid_json(PRIVATE_ENVELOPE_PATH, validate_private_envelope)
        if envelope_valid and envelope is not None:
            try:
                _validate_current_artifact_bindings(
                    envelope, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                    implementation_review_hash=implementation_review_hash,
                )
            except ValueError:
                pass
            else:
                raise ValueError("UNAVAILABLE_AFTER_CRASH original ledgers are available")
    else:
        raise ValueError("private evidence status differs")
    return selected_raw, selected


def _publish_failed_terminal_commitment(commitment: Mapping[str, Any]) -> bytes:
    raw = _canonical_bytes(commitment)
    if _private_entry_exists(FAILED_TERMINAL_COMMITMENT_PATH):
        existing = _secure_read_private(FAILED_TERMINAL_COMMITMENT_PATH)
        if existing != raw:
            raise ValueError("failed terminal commitment is immutable")
        return existing
    if _private_entry_exists(FAILED_TERMINAL_COMMITMENT_STAGING_PATH):
        staged = _secure_read_private(FAILED_TERMINAL_COMMITMENT_STAGING_PATH)
        if staged != raw:
            raise ValueError("failed terminal commitment staging differs")
    else:
        _exclusive_write(FAILED_TERMINAL_COMMITMENT_STAGING_PATH, commitment)
    if _private_entry_exists(FAILED_TERMINAL_COMMITMENT_PATH):
        existing = _secure_read_private(FAILED_TERMINAL_COMMITMENT_PATH)
        if existing != raw:
            raise ValueError("failed terminal commitment is immutable")
        return existing
    try:
        _atomic_no_replace(FAILED_TERMINAL_COMMITMENT_STAGING_PATH, FAILED_TERMINAL_COMMITMENT_PATH)
    except FileExistsError:
        existing = _secure_read_private(FAILED_TERMINAL_COMMITMENT_PATH)
        if existing != raw:
            raise ValueError("failed terminal commitment is immutable")
        return existing
    _fsync_parent(FAILED_TERMINAL_COMMITMENT_PATH)
    published = _secure_read_private(FAILED_TERMINAL_COMMITMENT_PATH)
    if published != raw:
        raise ValueError("failed terminal commitment publication differs")
    return published


def _commit_failed_terminal_v15(
    *, selected_receipt_path: str, selected_receipt: Mapping[str, Any],
    operation_records: Any | None, sql_records: Any | None, proposal_hash: str,
    acceptance_hash: str, implementation_review_hash: str,
    malformed_evidence_path: str | None = None,
    primary_before_cleanup: bool = True,
    valid_evidence: Mapping[str, Any] | None = None,
    unavailable_after_crash: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    selected_raw = _canonical_bytes(selected_receipt)
    if _terminal_artifact_raw(selected_receipt_path) != selected_raw:
        raise ValueError("selected receipt publication differs")
    if unavailable_after_crash:
        if operation_records is not None or sql_records is not None or malformed_evidence_path is not None or valid_evidence is not None:
            raise ValueError("UNAVAILABLE_AFTER_CRASH cannot use reconstructed ledgers or evidence")
        if (
            not selected_receipt_path.startswith("recovery-receipts/sha256-")
            or selected_receipt.get("artifact") != "stage3_outcome_FX_policy_v3_recovery_failure_receipt"
            or selected_receipt.get("failure_class") != "RECOVERY_FAILURE"
        ):
            raise ValueError("UNAVAILABLE_AFTER_CRASH requires recovery receipt")
        cleanup_failures: list[str] = []
    elif malformed_evidence_path is not None:
        if operation_records is not None or sql_records is not None or valid_evidence is not None:
            raise ValueError("MALFORMED_PRESERVED cannot claim reconstructed ledgers")
        cleanup_failures = []
    else:
        if operation_records is None or sql_records is None:
            raise ValueError("failed terminal ledgers are unavailable")
        cleanup_failures = _ordered_cleanup_failures(operation_records)
    evidence_path = evidence_hash = proof_path = proof_hash = None
    if unavailable_after_crash:
        status = "UNAVAILABLE_AFTER_CRASH"
    elif malformed_evidence_path is not None:
        evidence_raw = _terminal_artifact_raw(malformed_evidence_path)
        status = "MALFORMED_PRESERVED"
        evidence_path, evidence_hash = malformed_evidence_path, _hash_bytes(evidence_raw)
    elif valid_evidence is not None:
        status = "VALID"
        evidence_path, evidence_raw = _publish_content_addressed(
            PRIVATE_FAILURE_EVIDENCE_DIR, PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH, valid_evidence,
        )
        evidence_hash = _hash_bytes(evidence_raw)
    elif cleanup_failures:
        status = "VALID"
        evidence = build_private_failure_evidence(
            operation_records, sql_records,
            public_failure_class=selected_receipt["failure_class"],
            primary_before_cleanup=primary_before_cleanup,
            failed_receipt=selected_receipt, proposal_hash=proposal_hash,
            acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
        evidence_path, evidence_raw = _publish_content_addressed(
            PRIVATE_FAILURE_EVIDENCE_DIR, PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH, evidence,
        )
        evidence_hash = _hash_bytes(evidence_raw)
    else:
        status = "ABSENT_PROVEN_EMPTY"
        proof = build_cleanup_absence_proof(
            operation_records, sql_records, selected_receipt=selected_receipt,
            proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
        proof_path, proof_raw = _publish_content_addressed(CLEANUP_ABSENCE_PROOFS_DIR, ABSENCE_PROOF_STAGING_PATH, proof)
        proof_hash = _hash_bytes(proof_raw)
    inventory = build_preserved_terminal_inventory(
        selected_receipt_path=selected_receipt_path, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash, implementation_review_hash=implementation_review_hash,
    )
    commitment = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_failed_terminal_commitment",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash,
        "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": implementation_review_hash,
        "selected_receipt_path": selected_receipt_path,
        "selected_receipt_sha256": _hash_bytes(selected_raw),
        "private_evidence_status": status,
        "private_failure_evidence_path": evidence_path,
        "private_failure_evidence_sha256": evidence_hash,
        "absence_proof_path": proof_path, "absence_proof_sha256": proof_hash,
        "preserved_terminal_inventory": inventory,
    }
    validate_failed_terminal_commitment(
        commitment, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    return _publish_failed_terminal_commitment(commitment), commitment


def _cas_write(path: Path, value: Mapping[str, Any], *, expected_bytes: bytes) -> bytes:
    raw = _canonical_bytes(value)
    temporary = path.with_name("state.next")
    current = _secure_read_private(path)
    if current == raw:
        if _private_entry_exists(temporary):
            if _secure_read_private(temporary) != raw:
                raise ValueError("state CAS temporary differs")
            temporary.unlink()
            _fsync_parent(path)
        return raw
    if current != expected_bytes:
        raise ValueError("state CAS predecessor differs")
    if _private_entry_exists(temporary):
        if _secure_read_private(temporary) != raw:
            raise ValueError("state CAS temporary differs")
    else:
        _verify_private_path(temporary, must_exist=False)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            _verify_open_private_descriptor(descriptor, "state CAS temporary")
            with os.fdopen(descriptor, "wb", closefd=False) as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            os.close(descriptor)
        _verify_private_path(temporary, must_exist=True)
        _fsync_parent(temporary)
    if _secure_read_private(path) != expected_bytes:
        raise ValueError("state CAS predecessor changed")
    os.replace(temporary, path)
    _fsync_parent(path)
    _verify_private_path(path, must_exist=True)
    return raw


def _state_object(state: str, *, proposal_hash: str, acceptance_hash: str, implementation_hash: str, prior_hash: str, terminal_hash: str) -> dict[str, Any]:
    generation = {"AUTHORIZED_NOT_STARTED": 0, "RUNNING": 1, "COMPLETED": 2, "FAILED_TERMINAL": 2}[state]
    return {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_state",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash,
        "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_sha256": implementation_hash, "state": state,
        "generation": generation, "prior_state_sha256": prior_hash,
        "terminal_artifact_sha256": terminal_hash,
    }


def _terminal_authority(completed: bool) -> dict[str, bool]:
    authority = {key: False for key in TERMINAL_AUTHORITY_KEYS}
    authority["run_execution_completed"] = completed
    return authority


def validate_terminal_receipt(receipt: Mapping[str, Any], *, success: bool) -> None:
    common = {"schema_version", "artifact", "owner_profile_id", "run_id", "activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_review_sha256", "terminal_state", "authority"}
    keys = common | ({"sealed_envelope_commitment", "command_class_counts"} if success else {"failure_class"})
    receipt = _require_exact_keys(receipt, keys, "terminal receipt")
    for key in ("activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_review_sha256"):
        _require_hash(receipt[key], key)
    if receipt["schema_version"] != "1.0" or receipt["owner_profile_id"] != OWNER_PROFILE_ID or receipt["run_id"] != RUN_ID:
        raise ValueError("terminal receipt identity differs")
    authority = _require_exact_keys(receipt["authority"], TERMINAL_AUTHORITY_KEYS, "terminal authority")
    expected_authority = {key: False for key in TERMINAL_AUTHORITY_KEYS}
    expected_authority["run_execution_completed"] = success
    if dict(authority) != expected_authority:
        raise ValueError("terminal authority differs")
    if success:
        if receipt["artifact"] != "stage3_outcome_FX_policy_v3_completed_receipt" or receipt["terminal_state"] != "COMPLETED":
            raise ValueError("completed receipt identity differs")
        _require_hash(receipt["sealed_envelope_commitment"], "sealed envelope commitment")
        counts = _require_exact_keys(receipt["command_class_counts"], set(SQL_CLASSES), "command class counts")
        if any(type(value) is not int or value < 0 for value in counts.values()) or counts["ENDPOINT_VALUE_QUERY"] != 1:
            raise ValueError("command class counts differ")
    else:
        if receipt["artifact"] not in {"stage3_outcome_FX_policy_v3_failed_receipt", "stage3_outcome_FX_policy_v3_recovery_failure_receipt"} or receipt["terminal_state"] != "FAILED_TERMINAL" or receipt["failure_class"] not in FAILURE_CLASSES:
            raise ValueError("failed receipt differs")


def classify_recovery(*, private_envelope_valid: bool, completed_receipt_valid: bool, failed_receipt_valid: bool, malformed_or_contradictory: bool = False) -> str:
    flags = tuple(value is True for value in (private_envelope_valid, completed_receipt_valid, failed_receipt_valid))
    if malformed_or_contradictory or (flags[2] and (flags[0] or flags[1])) or flags[0] != flags[1]:
        return "RECOVERY_FAILURE"
    if flags[:2] == (True, True) and not flags[2]:
        return "COMPLETED"
    if flags[2] and not flags[0] and not flags[1]:
        return "FAILED_TERMINAL"
    return "RECOVERY_FAILURE"


def _load_validated_activation_pair() -> tuple[dict[str, Any], dict[str, Any], dict[str, str], dict[str, Any]]:
    if ACTIVATION_PROPOSAL_SHA256 is None:
        raise FXRunActivationClosed("FX live-run activation is absent")
    if not ACTIVATION_PROPOSAL_PATH.is_file():
        raise FXRunActivationClosed("FX live-run activation is absent")
    proposal_hash = _require_hash(ACTIVATION_PROPOSAL_SHA256, "activation proposal")
    proposal = _load_exact_json(ACTIVATION_PROPOSAL_PATH, proposal_hash, "activation proposal")
    proposal_bindings = proposal.get("bindings")
    if not isinstance(proposal_bindings, Mapping):
        raise ValueError("activation proposal bindings differ")
    expected = dict(proposal_bindings)
    if set(expected) != PROPOSAL_BINDING_KEYS:
        raise ValueError("activation proposal bindings differ")
    for key, value in expected.items():
        expected[key] = _require_hash(value, key)
    if expected["live_run_design_v3_sha256"] != DESIGN_SHA256 or expected["live_run_design_v3_review_sha256"] != DESIGN_REVIEW_SHA256 or expected["owner_construction_acceptance_sha256"] != CONSTRUCTION_ACCEPTANCE_SHA256:
        raise ValueError("activation proposal governance chain differs")
    if OWNER_RUN_ACCEPTANCE_SHA256 is None or not OWNER_RUN_ACCEPTANCE_PATH.is_file():
        raise FXRunActivationClosed("FX owner run acceptance is absent")
    acceptance_hash = _require_hash(OWNER_RUN_ACCEPTANCE_SHA256, "owner run acceptance")
    acceptance = _load_exact_json(OWNER_RUN_ACCEPTANCE_PATH, acceptance_hash, "owner run acceptance")
    validate_activation_pair(
        proposal, acceptance, expected_bindings=expected,
        proposal_path=ACTIVATION_PROPOSAL_PATH.relative_to(REPO_ROOT).as_posix(),
        proposal_sha256=proposal_hash,
    )
    validate_construction_governance()
    anchor_manifest = _load_exact_json(ANCHOR_MANIFEST_PATH, ANCHOR_MANIFEST_SHA256, "anchor manifest")
    derive_endpoint_dates(anchor_manifest)
    actual_files = {
        "live_run_design_v3_sha256": DESIGN_SHA256,
        "live_run_design_v3_review_sha256": DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_sha256": _hash_bytes(IMPLEMENTATION_PATH.read_bytes()),
        "tests_sha256": _hash_bytes(TESTS_PATH.read_bytes()),
        "dependency_contract_sha256": expected["dependency_contract_sha256"],
        "implementation_review_sha256": expected["implementation_review_sha256"],
    }
    if actual_files != expected:
        raise ValueError("activation implementation file bindings differ")
    dependency = _load_exact_json(DEPENDENCY_CONTRACT_PATH, expected["dependency_contract_sha256"], "dependency contract")
    validate_dependency_contract(dependency)
    review = _load_exact_json(IMPLEMENTATION_REVIEW_PATH, expected["implementation_review_sha256"], "implementation review")
    validate_implementation_review(
        review, implementation_hash=expected["implementation_sha256"],
        tests_hash=expected["tests_sha256"], dependency_hash=expected["dependency_contract_sha256"],
    )
    return proposal, acceptance, expected, anchor_manifest


def _load_optional_valid_json(path: Path, validator: Any) -> tuple[bool, bytes | None, dict[str, Any] | None]:
    if not _private_entry_exists(path):
        return False, None, None
    try:
        raw = _secure_read_private(path)
        value = json.loads(raw)
        validator(value)
        return True, raw, value
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False, None, None


def _expected_preterminal_states(*, proposal_hash: str, acceptance_hash: str, implementation_hash: str) -> tuple[bytes, bytes]:
    authorized = _state_object("AUTHORIZED_NOT_STARTED", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=ZERO_HASH, terminal_hash=ZERO_HASH)
    authorized_bytes = _canonical_bytes(authorized)
    running = _state_object("RUNNING", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=_hash_bytes(authorized_bytes), terminal_hash=ZERO_HASH)
    return authorized_bytes, _canonical_bytes(running)


def _validate_current_artifact_bindings(value: Mapping[str, Any], *, proposal_hash: str, acceptance_hash: str, implementation_review_hash: str) -> None:
    if value.get("activation_proposal_sha256") != proposal_hash or value.get("owner_run_acceptance_sha256") != acceptance_hash or value.get("implementation_review_sha256") != implementation_review_hash:
        raise ValueError("terminal artifact bindings differ")


def _failed_receipt_from_private_evidence(
    evidence: Mapping[str, Any], *,
    proposal_hash: str, acceptance_hash: str, implementation_review_hash: str,
) -> tuple[bytes, dict[str, Any]]:
    failure_class = evidence.get("public_failure_class")
    receipt = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_failed_receipt",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash,
        "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": implementation_review_hash,
        "terminal_state": "FAILED_TERMINAL", "failure_class": failure_class,
        "authority": _terminal_authority(False),
    }
    raw = _canonical_bytes(receipt)
    validate_private_failure_evidence(
        evidence, failed_receipt_bytes=raw, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    return raw, receipt


def _failed_receipt_from_absence_proof(
    proof: Mapping[str, Any], *, proposal_hash: str,
    acceptance_hash: str, implementation_review_hash: str,
) -> tuple[bytes, dict[str, Any]]:
    operation_records = proof.get("operation_records")
    sql_records = proof.get("SQL_records")
    validate_operation_ledger(operation_records, success=False, external_primary=True)
    validate_sql_ledger(sql_records, require_endpoint=False)
    failure_class = _derive_public_failure_class(operation_records, sql_records)
    receipt = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_failed_receipt",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash,
        "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": implementation_review_hash,
        "terminal_state": "FAILED_TERMINAL", "failure_class": failure_class,
        "authority": _terminal_authority(False),
    }
    raw = _canonical_bytes(receipt)
    validate_cleanup_absence_proof(
        proof, selected_receipt_bytes=raw, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    return raw, receipt


def _enumerate_reconstructible_ledger_relations(
    *, proposal_hash: str, acceptance_hash: str,
    implementation_review_hash: str,
) -> dict[str, Any]:
    private_relations: list[tuple[str, str, Mapping[str, Any], bytes, dict[str, Any]]] = []
    malformed_private_paths: list[str] = []
    private_paths: list[Path] = []
    if _private_entry_exists(PRIVATE_FAILURE_EVIDENCE_PATH):
        private_paths.append(PRIVATE_FAILURE_EVIDENCE_PATH)
    _verify_successor_directory(PRIVATE_FAILURE_EVIDENCE_DIR, create=False)
    if PRIVATE_FAILURE_EVIDENCE_DIR.exists():
        private_paths.extend(sorted(PRIVATE_FAILURE_EVIDENCE_DIR.iterdir()))
    for path in private_paths:
        raw = _secure_read_private(path) if path == PRIVATE_FAILURE_EVIDENCE_PATH else _secure_read_successor(path)
        relative = path.relative_to(PRIVATE_ROOT).as_posix()
        value = _canonical_mapping(raw)
        if value is None:
            malformed_private_paths.append(relative)
            continue
        try:
            receipt_raw, receipt = _failed_receipt_from_private_evidence(
                value, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                implementation_review_hash=implementation_review_hash,
            )
        except (TypeError, ValueError):
            malformed_private_paths.append(relative)
            continue
        private_relations.append((relative, _hash_bytes(raw), value, receipt_raw, receipt))
    proof_relations: list[tuple[str, str, Mapping[str, Any], bytes, dict[str, Any]]] = []
    _verify_successor_directory(CLEANUP_ABSENCE_PROOFS_DIR, create=False)
    if CLEANUP_ABSENCE_PROOFS_DIR.exists():
        for path in sorted(CLEANUP_ABSENCE_PROOFS_DIR.iterdir()):
            raw = _secure_read_successor(path)
            value = _canonical_mapping(raw)
            if value is None:
                continue
            try:
                receipt_raw, receipt = _failed_receipt_from_absence_proof(
                    value, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                    implementation_review_hash=implementation_review_hash,
                )
            except (TypeError, ValueError):
                continue
            proof_relations.append((
                path.relative_to(PRIVATE_ROOT).as_posix(), _hash_bytes(raw),
                value, receipt_raw, receipt,
            ))
    return {
        "private_relations": private_relations,
        "proof_relations": proof_relations,
        "malformed_private_paths": malformed_private_paths,
    }


def _load_failed_pair(
    *, proposal_hash: str, acceptance_hash: str, implementation_review_hash: str,
) -> tuple[bool, bytes | None, dict[str, Any] | None]:
    receipt_valid, receipt_bytes, receipt = _load_optional_valid_json(
        FAILED_RECEIPT_PATH, lambda value: validate_terminal_receipt(value, success=False),
    )
    if not receipt_valid or receipt_bytes is None or receipt is None or receipt.get("artifact") != "stage3_outcome_FX_policy_v3_failed_receipt":
        return False, None, None
    evidence_valid, _, _ = _load_optional_valid_json(
        PRIVATE_FAILURE_EVIDENCE_PATH,
        lambda value: validate_private_failure_evidence(
            value, failed_receipt_bytes=receipt_bytes, proposal_hash=proposal_hash,
            acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        ),
    )
    if not evidence_valid:
        return False, None, None
    try:
        _validate_current_artifact_bindings(
            receipt, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
    except ValueError:
        return False, None, None
    return True, receipt_bytes, receipt


def _load_completed_pair(
    *, proposal_hash: str, acceptance_hash: str, implementation_review_hash: str,
) -> tuple[bool, bytes | None, dict[str, Any] | None]:
    envelope_valid, _, envelope = _load_optional_valid_json(PRIVATE_ENVELOPE_PATH, validate_private_envelope)
    receipt_valid, receipt_bytes, receipt = _load_optional_valid_json(
        COMPLETED_RECEIPT_PATH, lambda value: validate_terminal_receipt(value, success=True),
    )
    if not envelope_valid or envelope is None or not receipt_valid or receipt_bytes is None or receipt is None:
        return False, None, None
    try:
        _validate_current_artifact_bindings(
            envelope, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
        _validate_current_artifact_bindings(
            receipt, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
        if receipt["sealed_envelope_commitment"] != sealed_envelope_commitment(
            envelope, proposal_sha256=proposal_hash, acceptance_sha256=acceptance_hash,
        ):
            return False, None, None
        if receipt["command_class_counts"] != validate_sql_ledger(envelope["command_ledger"]["SQL_statements"]):
            return False, None, None
    except ValueError:
        return False, None, None
    return True, receipt_bytes, receipt


def _recovery_receipt_object(*, proposal_hash: str, acceptance_hash: str, implementation_review_hash: str) -> dict[str, Any]:
    receipt = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_recovery_failure_receipt",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash,
        "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": implementation_review_hash,
        "terminal_state": "FAILED_TERMINAL", "failure_class": "RECOVERY_FAILURE",
        "authority": _terminal_authority(False),
    }
    validate_terminal_receipt(receipt, success=False)
    return receipt


def _load_recovery_receipt(
    path: Path, *, proposal_hash: str, acceptance_hash: str, implementation_review_hash: str,
) -> tuple[bool, bytes | None, dict[str, Any] | None]:
    valid, raw, receipt = _load_optional_valid_json(path, lambda value: validate_terminal_receipt(value, success=False))
    if not valid or raw is None or receipt is None or receipt.get("artifact") != "stage3_outcome_FX_policy_v3_recovery_failure_receipt":
        return False, None, None
    try:
        _validate_current_artifact_bindings(
            receipt, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
    except ValueError:
        return False, None, None
    return True, raw, receipt


def _inventory_recovery_evidence(
    *, proposal_hash: str, acceptance_hash: str, implementation_review_hash: str,
) -> dict[str, Any]:
    completed = _load_completed_pair(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    failed = _load_failed_pair(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    recovery = _load_recovery_receipt(
        RECOVERY_RECEIPT_PATH, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    staged = _load_recovery_receipt(
        RECOVERY_RECEIPT_STAGING_PATH, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    completed_present = _private_entry_exists(PRIVATE_ENVELOPE_PATH) or _private_entry_exists(COMPLETED_RECEIPT_PATH)
    failed_present = _private_entry_exists(PRIVATE_FAILURE_EVIDENCE_PATH) or _private_entry_exists(FAILED_RECEIPT_PATH)
    malformed = (
        (completed_present and not completed[0])
        or (failed_present and not failed[0])
        or (_private_entry_exists(RECOVERY_RECEIPT_PATH) and not recovery[0])
        or (_private_entry_exists(RECOVERY_RECEIPT_STAGING_PATH) and not staged[0])
    )
    valid_kinds = sum((completed[0], failed[0], recovery[0] or staged[0]))
    return {
        "completed": completed, "failed": failed, "recovery": recovery,
        "staged_recovery": staged, "malformed": malformed,
        "contradictory": valid_kinds > 1,
    }


def _stage_recovery_receipt(receipt: Mapping[str, Any]) -> bytes:
    expected = _canonical_bytes(receipt)
    if _private_entry_exists(RECOVERY_RECEIPT_STAGING_PATH):
        existing = _secure_read_private(RECOVERY_RECEIPT_STAGING_PATH)
        if existing != expected:
            raise ValueError("staged recovery receipt differs")
        return existing
    return _exclusive_write(RECOVERY_RECEIPT_STAGING_PATH, receipt)


def _materialize_staged_recovery_receipt(receipt: Mapping[str, Any]) -> bytes:
    expected = _canonical_bytes(receipt)
    if _private_entry_exists(RECOVERY_RECEIPT_PATH):
        try:
            existing = _secure_read_private(RECOVERY_RECEIPT_PATH)
            if existing == expected:
                return existing
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass
        return _secure_read_private(RECOVERY_RECEIPT_STAGING_PATH)
    if _secure_read_private(RECOVERY_RECEIPT_STAGING_PATH) != expected:
        raise ValueError("staged recovery receipt differs")
    os.replace(RECOVERY_RECEIPT_STAGING_PATH, RECOVERY_RECEIPT_PATH)
    _fsync_parent(RECOVERY_RECEIPT_PATH)
    materialized = _secure_read_private(RECOVERY_RECEIPT_PATH)
    if materialized != expected:
        raise ValueError("materialized recovery receipt differs")
    return materialized


def _recover_running_state(running_bytes: bytes, *, proposal_hash: str, acceptance_hash: str, implementation_hash: str, implementation_review_hash: str) -> dict[str, Any]:
    authorized_bytes, expected_running_bytes = _expected_preterminal_states(proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash)
    if running_bytes != expected_running_bytes:
        raise ValueError("RUNNING state bytes differ")
    validate_state(json.loads(running_bytes), prior_bytes=authorized_bytes)
    if _private_entry_exists(PRIVATE_FAILURE_EVIDENCE_PATH) and not _private_entry_exists(FAILED_RECEIPT_PATH):
        try:
            evidence_bytes = _secure_read_private(PRIVATE_FAILURE_EVIDENCE_PATH)
            reconstructed_bytes, reconstructed = _failed_receipt_from_private_evidence(
                json.loads(evidence_bytes), proposal_hash=proposal_hash,
                acceptance_hash=acceptance_hash,
                implementation_review_hash=implementation_review_hash,
            )
            if _hash_bytes(reconstructed_bytes) != json.loads(evidence_bytes)["failed_receipt_sha256"]:
                raise ValueError("reconstructed failed receipt differs")
            _exclusive_write(FAILED_RECEIPT_PATH, reconstructed)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass
    inventory = _inventory_recovery_evidence(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    recovery = _recovery_receipt_object(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    recovery_present = inventory["recovery"][0] or inventory["staged_recovery"][0]
    needs_recovery = recovery_present or inventory["malformed"] or inventory["contradictory"] or not (inventory["completed"][0] or inventory["failed"][0])
    if not needs_recovery and inventory["completed"][0]:
        _, completed_bytes, completed = inventory["completed"]
        assert completed_bytes is not None and completed is not None
        terminal = _state_object("COMPLETED", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=_hash_bytes(running_bytes), terminal_hash=_hash_bytes(completed_bytes))
        validate_state(terminal, prior_bytes=running_bytes, terminal_bytes=completed_bytes)
        _cas_write(STATE_PATH, terminal, expected_bytes=running_bytes)
        return completed
    if not needs_recovery and inventory["failed"][0]:
        _, failed_bytes, failed = inventory["failed"]
        assert failed_bytes is not None and failed is not None
        terminal = _state_object("FAILED_TERMINAL", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=_hash_bytes(running_bytes), terminal_hash=_hash_bytes(failed_bytes))
        validate_state(terminal, prior_bytes=running_bytes, terminal_bytes=failed_bytes)
        _cas_write(STATE_PATH, terminal, expected_bytes=running_bytes)
        return failed
    if not inventory["recovery"][0] and not inventory["staged_recovery"][0]:
        _stage_recovery_receipt(recovery)
    inventory = _inventory_recovery_evidence(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    if not (inventory["recovery"][0] or inventory["staged_recovery"][0]):
        raise ValueError("recovery receipt staging is not valid")
    recovery_bytes = inventory["recovery"][1] if inventory["recovery"][0] else _materialize_staged_recovery_receipt(recovery)
    inventory = _inventory_recovery_evidence(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    recovery_candidates = [item for item in (inventory["recovery"], inventory["staged_recovery"]) if item[0] and item[1] is not None]
    if not recovery_candidates or any(item[1] != recovery_bytes for item in recovery_candidates):
        raise ValueError("recovery receipt inventory differs")
    terminal = _state_object("FAILED_TERMINAL", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=_hash_bytes(running_bytes), terminal_hash=_hash_bytes(recovery_bytes))
    validate_state(terminal, prior_bytes=running_bytes, terminal_bytes=recovery_bytes)
    _cas_write(STATE_PATH, terminal, expected_bytes=running_bytes)
    return recovery


def _terminal_reentry(state_bytes: bytes, state: Mapping[str, Any], *, proposal_hash: str, acceptance_hash: str, implementation_hash: str, implementation_review_hash: str) -> dict[str, Any]:
    authorized_bytes, running_bytes = _expected_preterminal_states(proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash)
    validate_state(json.loads(running_bytes), prior_bytes=authorized_bytes)
    if state_bytes != _canonical_bytes(state):
        raise ValueError("terminal state bytes are not canonical")
    def valid_failed_pair() -> tuple[bytes, dict[str, Any]] | None:
        valid, raw, receipt = _load_failed_pair(
            proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
        return (raw, receipt) if valid and raw is not None and receipt is not None else None

    def valid_completed_pair() -> tuple[bytes, dict[str, Any]] | None:
        valid, raw, receipt = _load_completed_pair(
            proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
        return (raw, receipt) if valid and raw is not None and receipt is not None else None

    def valid_recovery_receipts() -> list[tuple[bytes, dict[str, Any]]]:
        candidates: list[tuple[bytes, dict[str, Any]]] = []
        for path in (RECOVERY_RECEIPT_PATH, RECOVERY_RECEIPT_STAGING_PATH):
            valid, raw, receipt = _load_recovery_receipt(
                path, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                implementation_review_hash=implementation_review_hash,
            )
            if valid and raw is not None and receipt is not None and all(existing[0] != raw for existing in candidates):
                candidates.append((raw, receipt))
        return candidates

    if state.get("state") == "COMPLETED":
        pair = valid_completed_pair()
        if pair is None:
            raise ValueError("completed terminal pair differs")
        receipt_bytes, receipt = pair
        contradictions = [candidate for candidate in (
            valid_failed_pair(),
            *valid_recovery_receipts(),
        ) if candidate is not None]
        if contradictions:
            raise ValueError("completed terminal artifacts conflict")
        validate_state(state, prior_bytes=running_bytes, terminal_bytes=receipt_bytes)
        return receipt
    if state.get("state") == "FAILED_TERMINAL":
        recovery_candidates = valid_recovery_receipts()
        selected_recovery = [candidate for candidate in recovery_candidates if _hash_bytes(candidate[0]) == state.get("terminal_artifact_sha256")]
        if len(selected_recovery) == 1:
            receipt_bytes, receipt = selected_recovery[0]
            validate_state(state, prior_bytes=running_bytes, terminal_bytes=receipt_bytes)
            return receipt
        if selected_recovery:
            raise ValueError("recovery terminal receipt cardinality differs")
        failed_pair = valid_failed_pair()
        if valid_completed_pair() is not None or recovery_candidates:
            raise ValueError("failed terminal artifacts conflict")
        candidates = [candidate for candidate in (failed_pair,) if candidate is not None]
        selected = [candidate for candidate in candidates if _hash_bytes(candidate[0]) == state.get("terminal_artifact_sha256")]
        if len(selected) != 1 or len(candidates) != 1:
            raise ValueError("failed terminal receipt cardinality differs")
        receipt_bytes, receipt = selected[0]
        validate_state(state, prior_bytes=running_bytes, terminal_bytes=receipt_bytes)
        return receipt
    raise ValueError("terminal reentry state differs")


def _cas_failed_commitment_v15(
    running_bytes: bytes, commitment_bytes: bytes, commitment: Mapping[str, Any], *,
    proposal_hash: str, acceptance_hash: str, implementation_hash: str,
    implementation_review_hash: str,
) -> dict[str, Any]:
    selected_raw, selected = validate_failed_terminal_commitment(
        commitment, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    terminal = _state_object(
        "FAILED_TERMINAL", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_hash=implementation_hash, prior_hash=_hash_bytes(running_bytes),
        terminal_hash=_hash_bytes(commitment_bytes),
    )
    validate_state(terminal, prior_bytes=running_bytes, terminal_bytes=commitment_bytes)
    _cas_write(STATE_PATH, terminal, expected_bytes=running_bytes)
    if _hash_bytes(selected_raw) != commitment["selected_receipt_sha256"]:
        raise ValueError("selected receipt changed before terminal CAS")
    return selected


def _recover_running_state_v15(running_bytes: bytes, *, proposal_hash: str, acceptance_hash: str, implementation_hash: str, implementation_review_hash: str) -> dict[str, Any]:
    authorized_bytes, expected_running_bytes = _expected_preterminal_states(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_hash=implementation_hash,
    )
    if running_bytes != expected_running_bytes:
        raise ValueError("RUNNING state bytes differ")
    validate_state(json.loads(running_bytes), prior_bytes=authorized_bytes)
    inventory = _inventory_recovery_evidence(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    successor_paths = _successor_relative_paths()
    if inventory["completed"][0]:
        extra_fixed = any(
            _private_entry_exists(PRIVATE_ROOT / relative)
            for relative in FIXED_TERMINAL_PATHS
            if relative not in {"private-envelope.json", "completed-receipt.json"}
        )
        extra_staging_or_commitment = any(_private_entry_exists(path) for path in (
            FAILED_TERMINAL_COMMITMENT_PATH, FAILED_TERMINAL_COMMITMENT_STAGING_PATH,
            RECOVERY_RECEIPT_STAGING_PATH, RECOVERY_SUCCESSOR_STAGING_PATH,
            PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH, ABSENCE_PROOF_STAGING_PATH,
        ))
        if extra_fixed or successor_paths or extra_staging_or_commitment:
            raise FXRunRecoveryDesignConflict(
                "valid completed pair coexists with extra terminal artifacts"
            )
        _, completed_raw, completed = inventory["completed"]
        assert completed_raw is not None and completed is not None
        terminal = _state_object(
            "COMPLETED", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_hash=implementation_hash, prior_hash=_hash_bytes(running_bytes),
            terminal_hash=_hash_bytes(completed_raw),
        )
        validate_state(terminal, prior_bytes=running_bytes, terminal_bytes=completed_raw)
        _cas_write(STATE_PATH, terminal, expected_bytes=running_bytes)
        return completed
    for path in (FAILED_TERMINAL_COMMITMENT_PATH, FAILED_TERMINAL_COMMITMENT_STAGING_PATH):
        if _private_entry_exists(path):
            raw = _secure_read_private(path)
            commitment = _canonical_mapping(raw)
            if commitment is None:
                raise ValueError("failed terminal commitment bytes are malformed")
            validate_failed_terminal_commitment(
                commitment, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                implementation_review_hash=implementation_review_hash,
            )
            published = _publish_failed_terminal_commitment(commitment)
            return _cas_failed_commitment_v15(
                running_bytes, published, commitment, proposal_hash=proposal_hash,
                acceptance_hash=acceptance_hash, implementation_hash=implementation_hash,
                implementation_review_hash=implementation_review_hash,
            )
    failed_entry_present = _private_entry_exists(FAILED_RECEIPT_PATH)
    failed_valid, failed_raw, failed_receipt = _load_optional_valid_json(
        FAILED_RECEIPT_PATH, lambda value: validate_terminal_receipt(value, success=False),
    )
    if failed_valid and failed_raw is not None and failed_receipt is not None:
        try:
            _validate_current_artifact_bindings(
                failed_receipt, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                implementation_review_hash=implementation_review_hash,
            )
            if failed_receipt.get("artifact") != "stage3_outcome_FX_policy_v3_failed_receipt":
                raise ValueError("RUNNING failed receipt artifact differs")
        except ValueError:
            failed_valid = False
    relation_universe = _enumerate_reconstructible_ledger_relations(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    valid_evidence = relation_universe["private_relations"]
    valid_proofs = relation_universe["proof_relations"]
    malformed_evidence_paths = relation_universe["malformed_private_paths"]
    selected_relation: tuple[str, Mapping[str, Any], bytes, dict[str, Any]] | None = None
    if valid_evidence:
        identities = {
            (relative, digest, _hash_bytes(receipt_raw))
            for relative, digest, _, receipt_raw, _ in valid_evidence
        }
        if len(identities) != 1:
            raise FXRunRecoveryDesignConflict("multiple valid private evidence relations differ")
        _, _, evidence, relation_receipt_raw, relation_receipt = valid_evidence[0]
        selected_relation = ("VALID", evidence, relation_receipt_raw, relation_receipt)
    elif valid_proofs:
        identities = {
            (relative, digest, _hash_bytes(receipt_raw))
            for relative, digest, _, receipt_raw, _ in valid_proofs
        }
        if len(identities) != 1:
            raise FXRunRecoveryDesignConflict("multiple valid absence proof relations differ")
        _, _, evidence, relation_receipt_raw, relation_receipt = valid_proofs[0]
        selected_relation = ("ABSENT_PROVEN_EMPTY", evidence, relation_receipt_raw, relation_receipt)
    if selected_relation is not None:
        status, evidence, relation_receipt_raw, relation_receipt = selected_relation
        if failed_entry_present:
            if not failed_valid or failed_raw != relation_receipt_raw:
                raise FXRunRecoveryDesignConflict("v17 valid recovery relation contradicts occupied failed receipt")
        else:
            if _exclusive_write(FAILED_RECEIPT_PATH, relation_receipt) != relation_receipt_raw:
                raise ValueError("reconstructed failed receipt publication differs")
        if status == "VALID":
            operation_records, sql_records = evidence["operation_ledger"], evidence["SQL_ledger"]
            primary_before_cleanup = evidence["first_cleanup_failure"] is None
            selected_private_evidence: Mapping[str, Any] | None = evidence
        else:
            operation_records, sql_records = evidence["operation_records"], evidence["SQL_records"]
            primary_before_cleanup = True
            selected_private_evidence = None
        commitment_bytes, commitment = _commit_failed_terminal_v15(
            selected_receipt_path="failed-receipt.json", selected_receipt=relation_receipt,
            operation_records=operation_records, sql_records=sql_records,
            proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
            primary_before_cleanup=primary_before_cleanup,
            valid_evidence=selected_private_evidence,
        )
        return _cas_failed_commitment_v15(
            running_bytes, commitment_bytes, commitment, proposal_hash=proposal_hash,
            acceptance_hash=acceptance_hash, implementation_hash=implementation_hash,
            implementation_review_hash=implementation_review_hash,
        )
    envelope_valid, _, envelope = _load_optional_valid_json(PRIVATE_ENVELOPE_PATH, validate_private_envelope)
    if envelope_valid and envelope is not None:
        try:
            _validate_current_artifact_bindings(
                envelope, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                implementation_review_hash=implementation_review_hash,
            )
        except ValueError:
            envelope_valid = False
    if len(malformed_evidence_paths) == 1:
        recovery = _recovery_receipt_object(
            proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
        )
        selected_path, _ = _publish_content_addressed(
            RECOVERY_RECEIPTS_DIR, RECOVERY_SUCCESSOR_STAGING_PATH, recovery,
        )
        commitment_bytes, commitment = _commit_failed_terminal_v15(
            selected_receipt_path=selected_path, selected_receipt=recovery,
            operation_records=None, sql_records=None, proposal_hash=proposal_hash,
            acceptance_hash=acceptance_hash,
            implementation_review_hash=implementation_review_hash,
            malformed_evidence_path=malformed_evidence_paths[0],
        )
        return _cas_failed_commitment_v15(
            running_bytes, commitment_bytes, commitment, proposal_hash=proposal_hash,
            acceptance_hash=acceptance_hash, implementation_hash=implementation_hash,
            implementation_review_hash=implementation_review_hash,
        )
    if envelope_valid and not malformed_evidence_paths:
        raise FXRunRecoveryDesignConflict(
            "v17 RUNNING recovery has durable original ledgers without an admissible relation"
        )
    recovery = _recovery_receipt_object(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    selected_path, _ = _publish_content_addressed(
        RECOVERY_RECEIPTS_DIR, RECOVERY_SUCCESSOR_STAGING_PATH, recovery,
    )
    commitment_bytes, commitment = _commit_failed_terminal_v15(
        selected_receipt_path=selected_path, selected_receipt=recovery,
        operation_records=None, sql_records=None, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
        unavailable_after_crash=True,
    )
    return _cas_failed_commitment_v15(
        running_bytes, commitment_bytes, commitment, proposal_hash=proposal_hash,
        acceptance_hash=acceptance_hash, implementation_hash=implementation_hash,
        implementation_review_hash=implementation_review_hash,
    )


def _terminal_reentry_v15(state_bytes: bytes, state: Mapping[str, Any], *, proposal_hash: str, acceptance_hash: str, implementation_hash: str, implementation_review_hash: str) -> dict[str, Any]:
    authorized_bytes, running_bytes = _expected_preterminal_states(
        proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_hash=implementation_hash,
    )
    validate_state(json.loads(running_bytes), prior_bytes=authorized_bytes)
    if state_bytes != _canonical_bytes(state):
        raise ValueError("terminal state bytes are not canonical")
    if state.get("state") == "COMPLETED":
        return _terminal_reentry(
            state_bytes, state, proposal_hash=proposal_hash,
            acceptance_hash=acceptance_hash, implementation_hash=implementation_hash,
            implementation_review_hash=implementation_review_hash,
        )
    if state.get("state") != "FAILED_TERMINAL":
        raise ValueError("terminal reentry state differs")
    commitment_bytes = _secure_read_private(FAILED_TERMINAL_COMMITMENT_PATH)
    if _hash_bytes(commitment_bytes) != state.get("terminal_artifact_sha256"):
        raise ValueError("FAILED_TERMINAL commitment state binding differs")
    commitment = _canonical_mapping(commitment_bytes)
    if commitment is None:
        raise ValueError("failed terminal commitment is malformed")
    selected_raw, selected = validate_failed_terminal_commitment(
        commitment, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
        implementation_review_hash=implementation_review_hash,
    )
    validate_state(state, prior_bytes=running_bytes, terminal_bytes=commitment_bytes)
    if _hash_bytes(selected_raw) != commitment["selected_receipt_sha256"]:
        raise ValueError("selected receipt binding differs")
    return selected


def execute_authorized_run() -> dict[str, Any]:
    """Execute the one bounded reconciliation after every exact external gate."""
    proposal, _, bindings, anchor_manifest = _load_validated_activation_pair()
    proposal_hash = _require_hash(ACTIVATION_PROPOSAL_SHA256, "activation proposal")
    acceptance_hash = _require_hash(OWNER_RUN_ACCEPTANCE_SHA256, "owner run acceptance")
    implementation_hash = bindings["implementation_sha256"]
    implementation_review_hash = bindings["implementation_review_sha256"]
    _prepare_private_root()
    _verify_private_path(LOCK_PATH, must_exist=False)
    lock_descriptor = os.open(LOCK_PATH, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(lock_descriptor, 0o600)
        _verify_open_private_descriptor(lock_descriptor, "run lock")
        _verify_private_path(LOCK_PATH, must_exist=True)
        _fsync_parent(LOCK_PATH)
        fcntl.flock(lock_descriptor, fcntl.LOCK_EX)
        if _private_entry_exists(STATE_PATH):
            state_bytes = _secure_read_private(STATE_PATH)
            state = json.loads(state_bytes)
            if state.get("activation_proposal_sha256") != proposal_hash or state.get("owner_run_acceptance_sha256") != acceptance_hash or state.get("implementation_sha256") != implementation_hash:
                raise ValueError("existing state bindings differ")
            if state.get("state") == "RUNNING":
                return _recover_running_state_v15(state_bytes, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, implementation_review_hash=implementation_review_hash)
            if state.get("state") in {"COMPLETED", "FAILED_TERMINAL"}:
                return _terminal_reentry_v15(state_bytes, state, proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, implementation_review_hash=implementation_review_hash)
            expected_authorized_bytes, _ = _expected_preterminal_states(proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash)
            if state_bytes != expected_authorized_bytes:
                raise ValueError("generation-0 state bytes differ")
            validate_state(state)
            authorized_bytes = state_bytes
        else:
            authorized = _state_object("AUTHORIZED_NOT_STARTED", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=ZERO_HASH, terminal_hash=ZERO_HASH)
            validate_state(authorized)
            authorized_bytes = _exclusive_write(STATE_PATH, authorized)
        running = _state_object("RUNNING", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=_hash_bytes(authorized_bytes), terminal_hash=ZERO_HASH)
        validate_state(running, prior_bytes=authorized_bytes)
        running_bytes = _cas_write(STATE_PATH, running, expected_bytes=authorized_bytes)

        endpoint_dates = derive_endpoint_dates(anchor_manifest)
        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            primary_failure = "DATABASE_ENVIRONMENT_FAILURE"
            operation_records: list[dict[str, Any]] = []
            sql_records: list[dict[str, Any]] = []
            engine = connection = transaction = None
        else:
            primary_failure = "TRANSACTION_FAILURE"
            operation_records = []
            sql_records = []
            engine = connection = transaction = None

        def operation_pair(name: str, outcome: str) -> None:
            ordinal = len(operation_records) + 1
            operation_records.extend((
                {"ordinal": ordinal, "operation": name, "phase": "ATTEMPT", "outcome": "PENDING"},
                {"ordinal": ordinal + 1, "operation": name, "phase": "RESULT", "outcome": outcome},
            ))

        def operation_attempt(name: str) -> int:
            ordinal = len(operation_records) + 1
            operation_records.append({"ordinal": ordinal, "operation": name, "phase": "ATTEMPT", "outcome": "PENDING"})
            return ordinal

        def operation_result(name: str, ordinal: int, outcome: str) -> None:
            if len(operation_records) != ordinal or operation_records[-1] != {"ordinal": ordinal, "operation": name, "phase": "ATTEMPT", "outcome": "PENDING"}:
                raise ValueError("operation result is not immediate")
            operation_records.append({"ordinal": ordinal + 1, "operation": name, "phase": "RESULT", "outcome": outcome})

        completed_output: dict[str, Any] | None = None
        database_stage = "ENVIRONMENT"
        checkout_ordinal: int | None = None
        driver_dbapi_connection: Any | None = None
        checked_out_dbapi_connection: Any | None = None
        pool_checkin_seen = False
        checkin_unobserved = False
        close_attempted = False
        dispose_attempted = False
        private_envelope_durable = False
        completed_pair_durable = False
        publication_events: list[str] = []
        failure_context = "PRIMARY"
        try:
            if not database_url:
                raise RuntimeError("database environment unavailable")
            engine_ordinal = operation_attempt("ENGINE_CREATE")
            try:
                engine = _create_engine(database_url, pool_pre_ping=False)
            except Exception:
                operation_result("ENGINE_CREATE", engine_ordinal, "FAILURE")
                raise
            operation_result("ENGINE_CREATE", engine_ordinal, "SUCCESS")

            @_event.listens_for(engine.dialect, "do_connect", retval=True)
            def _owned_driver_connect(dialect, connection_record, cargs, cparams):
                nonlocal checkout_ordinal, driver_dbapi_connection
                del connection_record
                ordinal = operation_attempt("DRIVER_CONNECT")
                try:
                    dbapi_connection = dialect.dbapi.connect(*cargs, **cparams)
                except Exception:
                    operation_result("DRIVER_CONNECT", ordinal, "FAILURE")
                    raise
                operation_result("DRIVER_CONNECT", ordinal, "SUCCESS")
                driver_dbapi_connection = dbapi_connection
                checkout_ordinal = operation_attempt("POOL_CHECKOUT")
                return dbapi_connection

            @_event.listens_for(engine.pool, "checkout")
            def _owned_pool_checkout(dbapi_connection, connection_record, connection_proxy):
                nonlocal checkout_ordinal, driver_dbapi_connection, checked_out_dbapi_connection
                del connection_record, connection_proxy
                if checkout_ordinal is None:
                    checkout_ordinal = operation_attempt("POOL_CHECKOUT")
                operation_result("POOL_CHECKOUT", checkout_ordinal, "SUCCESS")
                checkout_ordinal = None
                checked_out_dbapi_connection = dbapi_connection
                driver_dbapi_connection = None

            @_event.listens_for(engine.pool, "checkin")
            def _owned_pool_checkin(dbapi_connection, connection_record):
                nonlocal pool_checkin_seen, checked_out_dbapi_connection
                del dbapi_connection, connection_record
                pool_checkin_seen = True
                checked_out_dbapi_connection = None

            @_event.listens_for(engine, "before_cursor_execute")
            def _sql_attempt(conn, cursor, statement, parameters, context, executemany):
                del conn, cursor, statement, parameters, executemany
                template_hash = context.execution_options.get("fx_template_sha256")
                statement_template = context.execution_options.get("fx_statement_template")
                frozen_class = classify_sql_template(template_hash, statement_template)
                ordinal = len(sql_records) + 1
                sql_records.append({"ordinal": ordinal, "class": frozen_class, "statement_template_sha256": template_hash, "phase": "ATTEMPT", "outcome": "PENDING"})

            @_event.listens_for(engine, "after_cursor_execute")
            def _sql_success(conn, cursor, statement, parameters, context, executemany):
                del conn, cursor, statement, parameters, context, executemany
                prior = sql_records[-1]
                sql_records.append({**prior, "ordinal": prior["ordinal"] + 1, "phase": "RESULT", "outcome": "SUCCESS"})

            @_event.listens_for(engine, "handle_error")
            def _sql_failure(exception_context):
                del exception_context
                if sql_records and sql_records[-1]["phase"] == "ATTEMPT":
                    prior = sql_records[-1]
                    sql_records.append({**prior, "ordinal": prior["ordinal"] + 1, "phase": "RESULT", "outcome": "FAILURE"})

            def execute_frozen_sql(sql_class_name: str, statement_template: str, parameters: Mapping[str, Any] | None = None, *, expanding: str | None = None):
                template_hash = _hash_bytes(statement_template.encode())
                if classify_sql_template(template_hash, statement_template) != sql_class_name:
                    raise ValueError("SQL class binding differs")
                statement = _text(statement_template)
                if expanding is not None:
                    statement = statement.bindparams(_bindparam(expanding, expanding=True))
                statement = statement.execution_options(fx_template_sha256=template_hash, fx_statement_template=statement_template)
                return connection.execute(statement, dict(parameters or {}))

            class _ReplayResult:
                def __init__(self, replay_rows): self.replay_rows = replay_rows
                def mappings(self): return self
                def __iter__(self): return iter(self.replay_rows)

            class _ReplayConnection:
                def __init__(self, replay_rows): self.replay_rows = replay_rows
                def execute(self, statement, parameters):
                    del statement, parameters
                    return _ReplayResult(self.replay_rows)

            database_stage = "CONNECT"
            try:
                connection = engine.connect()
            except Exception:
                if checkout_ordinal is not None:
                    operation_result("POOL_CHECKOUT", checkout_ordinal, "FAILURE")
                    checkout_ordinal = None
                raise
            database_stage = "POST_CHECKOUT_SETUP"
            connection = connection.execution_options(isolation_level="REPEATABLE READ")
            database_stage = "TRANSACTION"
            begin_ordinal = operation_attempt("TRANSACTION_BEGIN")
            try:
                transaction = connection.begin()
            except Exception:
                operation_result("TRANSACTION_BEGIN", begin_ordinal, "FAILURE")
                raise
            operation_result("TRANSACTION_BEGIN", begin_ordinal, "SUCCESS")
            execute_frozen_sql("TRANSACTION_CONTROL", TRANSACTION_CONTROL_SQL)
            isolation = str(execute_frozen_sql("TRANSACTION_CHARACTERISTIC_VERIFY", ISOLATION_VERIFY_SQL).scalar_one()).casefold()
            read_only = str(execute_frozen_sql("TRANSACTION_CHARACTERISTIC_VERIFY", READ_ONLY_VERIFY_SQL).scalar_one()).casefold()
            if isolation != "repeatable read" or read_only not in {"on", "true"}:
                raise ValueError("transaction characteristics differ")
            snapshot_id = validate_snapshot_identity(execute_frozen_sql("SNAPSHOT_IDENTITY", SNAPSHOT_SQL).scalar_one())
            primary_failure = "MANIFEST_FAILURE"
            schema_name = execute_frozen_sql("SCHEMA_INTROSPECTION", SCHEMA_INTROSPECTION_SQL, {"table_name": "fund_macro_vintage_manifests"}).scalar_one()
            if str(schema_name) not in {"fund_macro_vintage_manifests", "public.fund_macro_vintage_manifests"}:
                raise ValueError("stored manifest schema differs")
            raw_manifest = execute_frozen_sql("STORED_MANIFEST_LOAD", STORED_MANIFEST_SQL, {"manifest_hash": MANIFEST_HASH}).scalar_one()
            stored_manifest = json.loads(raw_manifest) if isinstance(raw_manifest, str) else raw_manifest
            if not isinstance(stored_manifest, Mapping) or stored_manifest.get("manifest_hash") != MANIFEST_HASH:
                raise ValueError("stored manifest differs")
            rebuild_parameters = {
                "profile": stored_manifest.get("research_profile_id"),
                "source": stored_manifest.get("source_id"),
                "as_of": stored_manifest.get("as_of_timestamp"),
                "series_ids": list(stored_manifest.get("series_ids") or []),
            }
            rebuild_rows = list(execute_frozen_sql("MANIFEST_REBUILD", MANIFEST_REBUILD_SQL, rebuild_parameters, expanding="series_ids").mappings())
            verification = _manifest_module.verify_vintage_manifest(_ReplayConnection(rebuild_rows), stored_manifest)
            if verification != MANIFEST_VERIFICATION:
                raise ValueError("stored manifest verification differs")
            primary_failure = "ENDPOINT_QUERY_FAILURE"
            parameters = {
                "research_profile_id": PROFILE_ID, "source_registry_hash": REGISTRY_HASH,
                "source_id": SOURCE_ID, "series_id": SERIES_ID,
                "observation_dates": endpoint_dates, "manifest_cutoff": CUTOFF,
            }
            rows = list(execute_frozen_sql("ENDPOINT_VALUE_QUERY", ENDPOINT_QUERY, parameters, expanding="observation_dates").mappings())
            primary_failure = "SELECTION_ABSTENTION"
            selected = _kernel_module.evaluate_synthetic_complete_universe_v8(rows, endpoint_dates=endpoint_dates, snapshot_id=snapshot_id)
            validate_sql_ledger(sql_records)
            publication_events.append("SQL_SUCCESS")
            primary_failure = "TRANSACTION_FAILURE"
            failure_context = "CLEANUP"
            commit_ordinal = operation_attempt("TRANSACTION_COMMIT")
            try:
                transaction.commit()
            except Exception:
                operation_result("TRANSACTION_COMMIT", commit_ordinal, "FAILURE")
                raise
            operation_result("TRANSACTION_COMMIT", commit_ordinal, "SUCCESS")
            publication_events.append("TRANSACTION_COMMIT_SUCCESS")
            transaction = None
            close_attempted = True
            close_ordinal = operation_attempt("CONNECTION_CLOSE")
            try:
                connection.close()
            except Exception:
                operation_result("CONNECTION_CLOSE", close_ordinal, "FAILURE")
                raise
            operation_result("CONNECTION_CLOSE", close_ordinal, "SUCCESS")
            publication_events.append("CONNECTION_CLOSE_SUCCESS")
            if not pool_checkin_seen:
                checkin_unobserved = True
                raise ValueError("pool checkin was not observed")
            operation_pair("POOL_CHECKIN", "SUCCESS")
            publication_events.append("POOL_CHECKIN_SUCCESS")
            connection = None
            dispose_attempted = True
            dispose_ordinal = operation_attempt("ENGINE_DISPOSE")
            try:
                engine.dispose()
            except Exception:
                operation_result("ENGINE_DISPOSE", dispose_ordinal, "FAILURE")
                raise
            operation_result("ENGINE_DISPOSE", dispose_ordinal, "SUCCESS")
            publication_events.append("ENGINE_DISPOSE_SUCCESS")
            engine = None
            failure_context = "PRIMARY"
            validate_operation_ledger(operation_records, success=True)

            primary_failure = "DURABILITY_FAILURE"
            sql_counts = validate_sql_ledger(sql_records)
            first_proof = selected[endpoint_dates[0]]["proof"]
            envelope = {
                "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_private_envelope",
                "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
                "activation_proposal_sha256": proposal_hash,
                "owner_run_acceptance_sha256": acceptance_hash,
                "implementation_review_sha256": implementation_review_hash,
                "nonce_b64": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("="),
                "derived_endpoint_dates": list(endpoint_dates),
                "private_result": {
                    "endpoint_dates": list(endpoint_dates),
                    "selected_levels": [{"observation_date": value, "USD_per_EUR": str(selected[value]["value"])} for value in endpoint_dates],
                },
                "proof_bundle": {
                    "endpoint_proofs": [{"observation_date": value, "proof": selected[value]["proof"]} for value in endpoint_dates],
                    "execution_contract_hash": first_proof["execution_contract_hash"],
                    "manifest_verification": verification,
                },
                "command_ledger": {
                    "lifecycle_events": encode_operation_lifecycle(operation_records, snapshot_id=snapshot_id),
                    "SQL_statements": sql_records,
                },
            }
            validate_private_envelope(envelope)
            completed_output = {
                "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_completed_receipt",
                "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
                "activation_proposal_sha256": proposal_hash,
                "owner_run_acceptance_sha256": acceptance_hash,
                "implementation_review_sha256": implementation_review_hash,
                "terminal_state": "COMPLETED",
                "sealed_envelope_commitment": sealed_envelope_commitment(envelope, proposal_sha256=proposal_hash, acceptance_sha256=acceptance_hash),
                "command_class_counts": sql_counts, "authority": _terminal_authority(True),
            }
            validate_terminal_receipt(completed_output, success=True)
            _exclusive_write(PRIVATE_ENVELOPE_PATH, envelope)
            private_envelope_durable = True
            publication_events.append("PRIVATE_ENVELOPE_DURABLE")
            receipt_bytes = _exclusive_write(COMPLETED_RECEIPT_PATH, completed_output)
            publication_events.append("COMPLETED_RECEIPT_DURABLE")
            completed_pair_durable = True
            completed_state = _state_object("COMPLETED", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=_hash_bytes(running_bytes), terminal_hash=_hash_bytes(receipt_bytes))
            validate_state(completed_state, prior_bytes=running_bytes, terminal_bytes=receipt_bytes)
            validate_publication_events(publication_events + ["CAS_COMPLETED"], success=True)
            _cas_write(STATE_PATH, completed_state, expected_bytes=running_bytes)
            publication_events.append("CAS_COMPLETED")
            validate_publication_events(publication_events, success=True)
            return completed_output
        except Exception:
            if private_envelope_durable or completed_pair_durable or _private_entry_exists(PRIVATE_ENVELOPE_PATH) or _private_entry_exists(COMPLETED_RECEIPT_PATH):
                raise
            primary_before_cleanup = failure_context == "PRIMARY"
            if database_stage == "CONNECT" and engine is not None and driver_dbapi_connection is not None:
                invalidate_ordinal = operation_attempt("POOL_INVALIDATE")
                try:
                    driver_dbapi_connection.close(); operation_result("POOL_INVALIDATE", invalidate_ordinal, "SUCCESS")
                except Exception:
                    operation_result("POOL_INVALIDATE", invalidate_ordinal, "FAILURE")
                driver_dbapi_connection = None
            if transaction is not None:
                rollback_ordinal = operation_attempt("TRANSACTION_ROLLBACK")
                try:
                    transaction.rollback(); operation_result("TRANSACTION_ROLLBACK", rollback_ordinal, "SUCCESS")
                except Exception:
                    operation_result("TRANSACTION_ROLLBACK", rollback_ordinal, "FAILURE")
                transaction = None
            if connection is not None and not close_attempted:
                close_attempted = True
                close_ordinal = operation_attempt("CONNECTION_CLOSE")
                try:
                    connection.close(); operation_result("CONNECTION_CLOSE", close_ordinal, "SUCCESS")
                    if not pool_checkin_seen:
                        checkin_unobserved = True
                        raise ValueError("pool checkin was not observed")
                    operation_pair("POOL_CHECKIN", "SUCCESS")
                except Exception:
                    if operation_records[-1]["phase"] == "ATTEMPT":
                        operation_result("CONNECTION_CLOSE", close_ordinal, "FAILURE")
            close_failed = any(record["operation"] == "CONNECTION_CLOSE" and record["phase"] == "RESULT" and record["outcome"] == "FAILURE" for record in operation_records)
            if engine is not None and close_attempted and (checkin_unobserved or close_failed):
                invalidate_ordinal = operation_attempt("POOL_INVALIDATE")
                try:
                    if close_failed:
                        if connection is None:
                            raise RuntimeError("checked-out SQLAlchemy connection is unavailable")
                        connection.invalidate()
                    else:
                        if checked_out_dbapi_connection is None:
                            raise RuntimeError("checked-out DBAPI connection is unavailable")
                        checked_out_dbapi_connection.close()
                    operation_result("POOL_INVALIDATE", invalidate_ordinal, "SUCCESS")
                except Exception:
                    operation_result("POOL_INVALIDATE", invalidate_ordinal, "FAILURE")
                checked_out_dbapi_connection = None
                connection = None
            elif close_attempted:
                connection = None
            if engine is not None and not dispose_attempted:
                dispose_attempted = True
                dispose_ordinal = operation_attempt("ENGINE_DISPOSE")
                try:
                    engine.dispose(); operation_result("ENGINE_DISPOSE", dispose_ordinal, "SUCCESS")
                except Exception:
                    operation_result("ENGINE_DISPOSE", dispose_ordinal, "FAILURE")
                engine = None
            validate_operation_ledger(operation_records, success=False, external_primary=primary_before_cleanup)
            validate_sql_ledger(sql_records, require_endpoint=False)
            failed = {
                "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_failed_receipt",
                "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
                "activation_proposal_sha256": proposal_hash,
                "owner_run_acceptance_sha256": acceptance_hash,
                "implementation_review_sha256": implementation_review_hash,
                "terminal_state": "FAILED_TERMINAL", "failure_class": primary_failure,
                "authority": _terminal_authority(False),
            }
            validate_terminal_receipt(failed, success=False)
            cleanup_failures = _ordered_cleanup_failures(operation_records)
            publication_events = ["REQUIRED_CLEANUP_ATTEMPTED"]
            if cleanup_failures:
                private_failure_evidence = build_private_failure_evidence(
                    operation_records, sql_records,
                    public_failure_class=primary_failure,
                    primary_before_cleanup=primary_before_cleanup,
                    failed_receipt=failed, proposal_hash=proposal_hash,
                    acceptance_hash=acceptance_hash,
                    implementation_review_hash=implementation_review_hash,
                )
                _publish_content_addressed(
                    PRIVATE_FAILURE_EVIDENCE_DIR,
                    PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH,
                    private_failure_evidence,
                )
                publication_events.append("PRIVATE_FAILURE_EVIDENCE_DURABLE")
            else:
                absence_proof = build_cleanup_absence_proof(
                    operation_records, sql_records, selected_receipt=failed,
                    proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                    implementation_review_hash=implementation_review_hash,
                )
                _publish_content_addressed(
                    CLEANUP_ABSENCE_PROOFS_DIR, ABSENCE_PROOF_STAGING_PATH,
                    absence_proof,
                )
            failed_bytes = _exclusive_write(FAILED_RECEIPT_PATH, failed)
            publication_events.append("FAILED_OR_RECOVERY_RECEIPT_DURABLE")
            commitment_bytes, commitment = _commit_failed_terminal_v15(
                selected_receipt_path="failed-receipt.json", selected_receipt=failed,
                operation_records=operation_records, sql_records=sql_records,
                proposal_hash=proposal_hash, acceptance_hash=acceptance_hash,
                implementation_review_hash=implementation_review_hash,
                primary_before_cleanup=primary_before_cleanup,
            )
            failed_state = _state_object("FAILED_TERMINAL", proposal_hash=proposal_hash, acceptance_hash=acceptance_hash, implementation_hash=implementation_hash, prior_hash=_hash_bytes(running_bytes), terminal_hash=_hash_bytes(commitment_bytes))
            validate_state(failed_state, prior_bytes=running_bytes, terminal_bytes=commitment_bytes)
            validate_publication_events(publication_events + ["CAS_FAILED_TERMINAL"], success=False, private_failure_evidence_applicable=bool(cleanup_failures))
            _cas_write(STATE_PATH, failed_state, expected_bytes=running_bytes)
            publication_events.append("CAS_FAILED_TERMINAL")
            validate_publication_events(publication_events, success=False, private_failure_evidence_applicable=bool(cleanup_failures))
            if _hash_bytes(_canonical_bytes(commitment)) != _hash_bytes(commitment_bytes):
                raise ValueError("failed terminal commitment bytes differ")
            return failed
    finally:
        try:
            fcntl.flock(lock_descriptor, fcntl.LOCK_UN)
        finally:
            os.close(lock_descriptor)
