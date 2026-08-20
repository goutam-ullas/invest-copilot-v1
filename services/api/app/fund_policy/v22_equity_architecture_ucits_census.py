"""Validation for V22 exact UCITS equity-architecture census."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-equity-architecture-ucits-census-result-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_equity_architecture_ucits_census"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "census_complete_data_fitness_blocked_before_return_test"

AUTHORITY = {
    "product_census": True,
    "data_fitness_review": True,
    "source_binding": True,
    "historical_return_analysis": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

FROZEN_WEIGHTS = {
    "us_large_cap": 60.0,
    "developed_ex_us": 25.0,
    "emerging_markets": 10.0,
    "us_small_cap": 5.0,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "candidate_id",
    "registry_idea_id",
    "status",
    "authority",
    "source_role_boundary",
    "control",
    "candidate_architecture",
    "product_census",
    "rejected_near_misses",
    "aggregate_results",
    "next_actions",
}

PRODUCT_KEYS = {
    "sleeve_id",
    "frozen_weight_percent",
    "required_exposure",
    "selected_product",
    "selection_reason",
    "data_fitness",
}

SELECTED_PRODUCT_KEYS = {
    "name",
    "issuer",
    "isin",
    "ticker",
    "primary_listing",
    "trading_currency",
    "domicile",
    "ucits",
    "income_treatment",
    "replication",
    "expense_ratio_percent",
    "launch_date",
    "benchmark",
    "source_evidence",
}

SOURCE_KEYS = {
    "source_id",
    "role",
    "url",
    "content_type",
    "byte_count",
    "sha256",
    "private_path",
    "markers_verified",
}


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _repo_relative(path: str) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        raise ValueError(f"expected repo-relative path, got absolute path: {path}")
    if ".." in candidate.parts:
        raise ValueError(f"unsafe path contains '..': {path}")
    return REPO_ROOT / candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_source(source: Any, errors: list[str], prefix: str) -> None:
    if not isinstance(source, dict):
        errors.append(f"{prefix} source must be a mapping")
        return
    missing = sorted(SOURCE_KEYS - set(source))
    extra = sorted(set(source) - SOURCE_KEYS)
    if missing:
        errors.append(f"{prefix} source missing keys: {missing}")
    if extra:
        errors.append(f"{prefix} source unexpected keys: {extra}")
    for key in ("source_id", "role", "url", "content_type", "private_path"):
        if not _is_nonempty_text(source.get(key)):
            errors.append(f"{prefix} source {key} required")
    if not str(source.get("url", "")).startswith("https://"):
        errors.append(f"{prefix} source url must be HTTPS")
    if not _is_finite_number(source.get("byte_count")) or source["byte_count"] <= 0:
        errors.append(f"{prefix} source byte_count must be positive")
    if not isinstance(source.get("sha256"), str) or len(source["sha256"]) != 64:
        errors.append(f"{prefix} source sha256 required")
    private_path = source.get("private_path")
    if isinstance(private_path, str) and private_path:
        actual_path = _repo_relative(private_path)
        if not actual_path.exists():
            errors.append(f"{prefix} source private_path does not exist")
        elif isinstance(source.get("sha256"), str) and sha256_file(actual_path) != source["sha256"]:
            errors.append(f"{prefix} source sha256 mismatch")
    markers = source.get("markers_verified")
    if not isinstance(markers, list) or not markers or not all(
        _is_nonempty_text(marker) for marker in markers
    ):
        errors.append(f"{prefix} source markers_verified must be nonempty text list")


def validate_ucits_census(path: Path = DEFAULT_RECEIPT_PATH) -> list[str]:
    errors: list[str] = []
    data = _load_json(path)

    missing = sorted(TOP_LEVEL_KEYS - set(data))
    extra = sorted(set(data) - TOP_LEVEL_KEYS)
    if missing:
        errors.append(f"missing top-level keys: {missing}")
    if extra:
        errors.append(f"unexpected top-level keys: {extra}")
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    if data.get("artifact") != ARTIFACT:
        errors.append(f"artifact must be {ARTIFACT}")
    if data.get("owner_profile_id") != OWNER_PROFILE_ID:
        errors.append(f"owner_profile_id must be {OWNER_PROFILE_ID}")
    if data.get("status") != STATUS:
        errors.append(f"status must be {STATUS}")
    if data.get("authority") != AUTHORITY:
        errors.append("authority must exactly match UCITS census authority")
    if not _is_nonempty_text(data.get("source_role_boundary")):
        errors.append("source_role_boundary required")

    control = data.get("control")
    if not isinstance(control, dict):
        errors.append("control must be a mapping")
    else:
        if control.get("isin") != "IE00B3YLTY66":
            errors.append("control.isin must be SPYI")
        if control.get("current_allocation_authority") is not False:
            errors.append("control.current_allocation_authority must be false")

    architecture = data.get("candidate_architecture")
    if not isinstance(architecture, dict):
        errors.append("candidate_architecture must be a mapping")
    else:
        if architecture.get("frozen_weights_percent") != FROZEN_WEIGHTS:
            errors.append("candidate_architecture frozen weights mismatch")
        if not math.isclose(sum(FROZEN_WEIGHTS.values()), 100.0, abs_tol=1e-9):
            errors.append("candidate_architecture frozen weights must sum to 100")

    products = data.get("product_census")
    if not isinstance(products, list) or len(products) != len(FROZEN_WEIGHTS):
        errors.append("product_census must contain exactly four sleeve records")
        products = []

    seen_sleeves: set[str] = set()
    for index, item in enumerate(products):
        prefix = f"product_census[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be a mapping")
            continue
        missing_product = sorted(PRODUCT_KEYS - set(item))
        extra_product = sorted(set(item) - PRODUCT_KEYS)
        if missing_product:
            errors.append(f"{prefix} missing keys: {missing_product}")
        if extra_product:
            errors.append(f"{prefix} unexpected keys: {extra_product}")
        sleeve_id = item.get("sleeve_id")
        if sleeve_id not in FROZEN_WEIGHTS:
            errors.append(f"{prefix} has invalid sleeve_id")
        else:
            seen_sleeves.add(str(sleeve_id))
            if item.get("frozen_weight_percent") != FROZEN_WEIGHTS[str(sleeve_id)]:
                errors.append(f"{sleeve_id} frozen_weight_percent mismatch")
        if not _is_nonempty_text(item.get("required_exposure")):
            errors.append(f"{prefix} required_exposure required")
        if not _is_nonempty_text(item.get("selection_reason")):
            errors.append(f"{prefix} selection_reason required")

        product = item.get("selected_product")
        if not isinstance(product, dict):
            errors.append(f"{prefix}.selected_product must be a mapping")
        else:
            missing_selected = sorted(SELECTED_PRODUCT_KEYS - set(product))
            extra_selected = sorted(set(product) - SELECTED_PRODUCT_KEYS)
            if missing_selected:
                errors.append(f"{prefix}.selected_product missing keys: {missing_selected}")
            if extra_selected:
                errors.append(f"{prefix}.selected_product unexpected keys: {extra_selected}")
            for key in (
                "name",
                "issuer",
                "isin",
                "ticker",
                "primary_listing",
                "trading_currency",
                "domicile",
                "income_treatment",
                "replication",
                "launch_date",
                "benchmark",
            ):
                if not _is_nonempty_text(product.get(key)):
                    errors.append(f"{prefix}.selected_product {key} required")
            if product.get("ucits") is not True:
                errors.append(f"{prefix}.selected_product ucits must be true")
            if not _is_finite_number(product.get("expense_ratio_percent")):
                errors.append(f"{prefix}.selected_product expense_ratio_percent required")
            evidence = product.get("source_evidence")
            if not isinstance(evidence, list) or not evidence:
                errors.append(f"{prefix}.selected_product source_evidence required")
            else:
                for source_index, source in enumerate(evidence):
                    _validate_source(source, errors, f"{prefix}.source_evidence[{source_index}]")

        fitness = item.get("data_fitness")
        if not isinstance(fitness, dict):
            errors.append(f"{prefix}.data_fitness must be a mapping")
        else:
            required_fitness = {
                "identity_fitness",
                "exposure_fidelity",
                "history_fitness",
                "ibkr_contract_status",
                "liquidity_evidence_status",
                "sleeve_status",
                "blockers",
            }
            missing_fitness = sorted(required_fitness - set(fitness))
            if missing_fitness:
                errors.append(f"{prefix}.data_fitness missing keys: {missing_fitness}")
            if not isinstance(fitness.get("blockers"), list):
                errors.append(f"{prefix}.data_fitness blockers must be a list")

    if seen_sleeves != set(FROZEN_WEIGHTS):
        errors.append("product_census sleeve set mismatch")

    rejected = data.get("rejected_near_misses")
    if not isinstance(rejected, list) or not rejected:
        errors.append("rejected_near_misses must be nonempty")
    elif not any(item.get("isin") == "IE00B3VWM098" for item in rejected if isinstance(item, dict)):
        errors.append("iShares ESG/CTB small-cap near miss must be recorded")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, dict):
        errors.append("aggregate_results must be a mapping")
    else:
        if aggregate.get("return_test_status") != "BLOCKED_BEFORE_RETURN_TEST":
            errors.append("aggregate_results.return_test_status must be BLOCKED_BEFORE_RETURN_TEST")
        if aggregate.get("capital_authority_present") is not False:
            errors.append("aggregate_results.capital_authority_present must be false")
        blockers = aggregate.get("blocking_items")
        if not isinstance(blockers, list) or not blockers:
            errors.append("aggregate_results.blocking_items must be nonempty")

    next_actions = data.get("next_actions")
    if not isinstance(next_actions, list) or not next_actions:
        errors.append("next_actions must be nonempty")
    elif not all(_is_nonempty_text(action) for action in next_actions):
        errors.append("next_actions must contain nonempty text")

    return errors


def summarize_ucits_census(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    data = _load_json(path)
    products = data.get("product_census") or []
    aggregate = data.get("aggregate_results") or {}
    return {
        "selected_product_count": len(products),
        "return_test_status": aggregate.get("return_test_status"),
        "capital_authority_present": aggregate.get("capital_authority_present"),
        "blocking_items": aggregate.get("blocking_items"),
    }
