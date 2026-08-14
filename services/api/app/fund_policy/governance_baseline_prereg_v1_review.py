"""Independent review gate for governance baseline preregistration v1."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import types
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-governance-baseline-policy-prereg-v1-independent-review-2026-08-08.json"
REVIEW_SHA256 = "68e19b035af1df69cbc517993988e581c1bf41ee8cd97c69fc19e604f1470535"
MAX_BYTES = 2_000_000
REVIEWED_PACKAGE = {
    "preregistration": (
        "docs/fund/stage4-governance-baseline-policy-prereg-v1-2026-08-08.json",
        "f2f6bbcbd35efd9b8a8656c69ae4668321f9e239a09f116cdc5aabdadae8dd19",
    ),
    "validator": (
        "services/api/app/fund_policy/governance_baseline_prereg_v1.py",
        "679044dec1a15d3b12064b8a23623d6380f817bb3cbd7c6653b73f084633c516",
    ),
    "tests": (
        "services/api/tests/test_governance_baseline_prereg_v1.py",
        "27728f682630fff54054860d66f2a875a63c52910c23502439e1c9a2cac76ab7",
    ),
}
SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
EXPECTED_PRIMARY_LOSSES = {
    "global_equity_crash": -0.17,
    "inflation_rate_shock": -0.108,
    "stagflation": -0.1145,
    "liquidity_crisis": -0.1675,
}
EXPECTED_AUTHORITY = {
    "outcome_access_authorized": False,
    "empirical_candidate_selection_authorized": False,
    "policy_weights_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class GovernanceBaselineReviewError(ValueError):
    """Raised when the independent review or reviewed package differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise GovernanceBaselineReviewError(message)


def _read_beneath(repo_root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(part in {"", ".", ".."} for part in parts):
        raise GovernanceBaselineReviewError("unsafe reviewed path")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(repo_root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(fd)
            _require(
                stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES,
                "reviewed file must be a nonempty bounded regular file",
            )
            raw = b""
            while len(raw) <= MAX_BYTES:
                chunk = os.read(fd, min(65536, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw += chunk
            _require(len(raw) == info.st_size and len(raw) <= MAX_BYTES, "reviewed file changed or exceeds size bound")
            return raw
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def _load_json(raw: bytes, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GovernanceBaselineReviewError(f"{label} must be ASCII JSON") from exc
    _require(isinstance(payload, dict), f"{label} must be a JSON object")
    return payload


def _validate_review_payload(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, verify_bound_files: bool = True
) -> None:
    required = {
        "schema_version", "artifact", "as_of_date", "reviewer_role", "status",
        "reviewed_package", "review_boundary", "verified_components", "findings",
        "preserved_authority", "verdict",
    }
    _require(set(payload) == required, "review schema differs")
    identity = (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["status"])
    _require(
        identity == (
            "1.0", "stage4_governance_baseline_policy_prereg_v1_independent_review",
            "2026-08-08", "independent_review_complete_owner_consideration_only",
        ),
        "review identity differs",
    )
    expected_package = {
        key: {"path": path, "sha256": digest}
        for key, (path, digest) in REVIEWED_PACKAGE.items()
    }
    _require(payload["reviewed_package"] == expected_package, "reviewed package declaration differs")
    boundary = payload["review_boundary"]
    _require(boundary["scope"] == "exact_three_file_governance_baseline_preregistration_package_only", "review scope differs")
    for key, value in boundary.items():
        if key != "scope":
            _require(value is False, f"review boundary opened: {key}")

    verified = payload["verified_components"]
    for key, value in verified.items():
        if key in {
            "candidate_count", "primary_candidate_id", "primary_stress_losses",
            "primary_worst_stress_loss", "primary_stress_floor", "ordinary_annual_turnover_ceiling",
        }:
            continue
        _require(value is True, f"verified component differs: {key}")
    _require(verified["candidate_count"] == 7, "review candidate count differs")
    _require(verified["primary_candidate_id"] == "baseline_balanced_prior", "review primary differs")
    _require(verified["primary_stress_losses"] == EXPECTED_PRIMARY_LOSSES, "review primary stress arithmetic differs")
    _require(verified["primary_worst_stress_loss"] == -0.17, "review worst primary stress differs")
    _require(verified["primary_stress_floor"] == -0.2, "review stress floor differs")
    _require(verified["ordinary_annual_turnover_ceiling"] == 0.25, "review turnover ceiling differs")

    findings = payload["findings"]
    _require(set(findings) == {"F01_stress_floor_name_is_broader_than_enforcement", "F02_mutation_tests_stop_at_the_exact_byte_gate"}, "review findings differ")
    _require(all(finding["severity"] == "P2" for finding in findings.values()), "review finding severity differs")
    _require(payload["preserved_authority"] == EXPECTED_AUTHORITY, "review authority differs")
    verdict = payload["verdict"]
    _require(verdict == {
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 2,
        "exact_package_accepted_for_owner_consideration_only": True,
        "owner_acceptance_granted": False,
        "policy_approval_or_operational_authority_granted": False,
        "acceptance_rule_applied": "no_P0_or_P1_means_owner_consideration_only",
    }, "review verdict differs")
    if verify_bound_files:
        for key, (relative, expected_sha256) in REVIEWED_PACKAGE.items():
            raw = _read_beneath(repo_root, relative)
            _require(hashlib.sha256(raw).hexdigest() == expected_sha256, f"reviewed {key} bytes differ")


def validate_review_payload(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, verify_bound_files: bool = True
) -> Mapping[str, Any]:
    """Validate the review semantics, optionally authenticating its three bound files."""
    _validate_review_payload(payload, repo_root=repo_root, verify_bound_files=verify_bound_files)
    return dict(payload)


def _validate_preregistration(payload: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    candidates = payload["fixed_candidate_grid"]
    sleeves = payload["sleeves"]
    _require(len(candidates) == 7, "preregistration candidate count differs")
    for candidate, weights in candidates.items():
        _require(tuple(weights) == SLEEVES, f"candidate sleeves differ: {candidate}")
        _require(abs(sum(weights.values()) - 1.0) <= 1e-12, f"candidate sum differs: {candidate}")
        _require(
            all(0.0 <= weight <= sleeves[sleeve]["research_cap"] for sleeve, weight in weights.items()),
            f"candidate cap differs: {candidate}",
        )

    for omitted in ("managed_futures", "reits", "credit", "crypto_private_assets_leverage_derivatives_and_shorts"):
        _require(sleeves[omitted]["research_cap"] == 0.0, f"omitted sleeve cap differs: {omitted}")
        _require(all(omitted not in weights for weights in candidates.values()), f"omitted sleeve entered candidate: {omitted}")
    _require(sleeves["managed_futures"]["implementation_status"] == "paper_only_zero_weight", "managed futures status differs")

    design = payload["design"]
    _require(design["outcomes_used_to_define_candidates"] is False, "candidate definition accessed outcomes")
    _require(design["backtest_winner_switching_permitted"] is False, "backtest winner switching opened")
    _require(design["primary_candidate_id"] == "baseline_balanced_prior", "primary candidate differs")
    _require(
        design["failed_primary_action"] == "reject_and_prospectively_redesign_never_promote_historical_best_challenger",
        "failed-primary action differs",
    )

    stress = payload["stress_contract"]
    losses = {
        candidate: {
            scenario: sum(weights[sleeve] * shocks[sleeve] for sleeve in SLEEVES)
            for scenario, shocks in stress["scenarios"].items()
        }
        for candidate, weights in candidates.items()
    }
    primary_losses = losses["baseline_balanced_prior"]
    _require(
        all(abs(primary_losses[key] - expected) <= 1e-12 for key, expected in EXPECTED_PRIMARY_LOSSES.items()),
        "primary stress arithmetic differs",
    )
    _require(min(primary_losses.values()) >= stress["maximum_candidate_loss"] == -0.2, "primary stress floor fails")
    _require(min(losses["simple_equity_bond"].values()) == -0.216, "simple candidate stress observation differs")
    _require(abs(min(losses["growth_diversified"].values()) - -0.214) <= 1e-12, "growth candidate stress observation differs")

    owner = payload["owner_constraints"]
    _require(owner == {
        "objective": "maximize_after_cost_after_tax_real_geometric_return",
        "base_currency": "EUR", "horizon_years": 10,
        "target_annualized_volatility": 0.08, "hard_annualized_volatility_ceiling": 0.10,
        "portfolio_drawdown_review_limit": 0.20, "pilot_drawdown_stop_and_review": 0.15,
        "single_issuer_limit": 0.05, "leverage": 0.0, "short_exposure": 0.0,
        "owner_liquidity_reserve": 0.0, "tax_reserve_retained": True,
    }, "owner constraints differ")
    measurement = payload["measurement_and_rebalancing"]
    _require(measurement["return_basis"] == "EUR_after_product_cost_after_estimated_trading_cost_after_provisional_NL_tax_measurement", "return basis differs")
    _require(measurement["review_frequency"] == "quarterly" and measurement["scheduled_rebalance"] == "annual", "review or rebalance schedule differs")
    _require(measurement["drift_rule"] == "rebalance_when_absolute_drift_exceeds_0.02_and_relative_drift_exceeds_0.20", "drift rule differs")
    _require(measurement["ordinary_annual_turnover_ceiling"] == 0.25, "turnover ceiling differs")
    _require("tax" in measurement["tax_rule"] and "reserve" in measurement["tax_rule"], "tax rule differs")
    _require("before_admission" in measurement["execution_rule"], "execution admission rule differs")
    _require(payload["authority"] | {} == {"candidate_research_weights_declared": True, **EXPECTED_AUTHORITY}, "preregistration authority differs")
    return losses


def load_and_validate(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    review_raw = _read_beneath(repo_root, str(DEFAULT_PATH.relative_to(REPO_ROOT)))
    _require(hashlib.sha256(review_raw).hexdigest() == REVIEW_SHA256, "independent review exact bytes differ")
    review_payload = _load_json(review_raw, "independent review")
    _validate_review_payload(review_payload, repo_root=repo_root)

    captured = {
        key: _read_beneath(repo_root, relative)
        for key, (relative, _) in REVIEWED_PACKAGE.items()
    }
    preregistration = _load_json(captured["preregistration"], "preregistration")
    losses = _validate_preregistration(preregistration)

    validator_path = repo_root / REVIEWED_PACKAGE["validator"][0]
    module = types.ModuleType("_authenticated_governance_baseline_prereg_v1")
    module.__file__ = str(validator_path)
    exec(compile(captured["validator"], str(validator_path), "exec"), module.__dict__)
    source_result = module.validate_raw(captured["preregistration"], repo_root=repo_root)
    _require(source_result["valid"] is True and source_result["candidate_count"] == 7, "source validator result differs")
    _require(source_result["stress_losses"] == losses, "source and independent stress arithmetic differ")

    return {
        "valid": True,
        "verdict": "owner_consideration_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 2,
        "candidate_count": 7,
        "primary_worst_stress_loss": min(losses["baseline_balanced_prior"].values()),
        "managed_futures_weight": 0.0,
        **EXPECTED_AUTHORITY,
    }


__all__ = [
    "DEFAULT_PATH", "EXPECTED_AUTHORITY", "GovernanceBaselineReviewError",
    "REPO_ROOT", "REVIEWED_PACKAGE", "REVIEW_SHA256", "load_and_validate",
    "validate_review_payload",
]
