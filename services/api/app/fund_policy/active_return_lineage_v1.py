"""Synthetic-only return-lineage adapter for the frozen active trial family."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.fund_policy import active_overlay_executor_v2 as executor
from app.fund_policy import static_risk_budget_frontier_v1 as static_frontier


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-active-return-lineage-prereg-v1-2026-08-08.json"
ARTIFACT_SHA256 = "e0901194a3338ea40e1cbc88332203d9a16aea815bbcaa8b08d8e728baf828d3"
ACTIVE_EXECUTOR_ARTIFACT_SHA256 = "99d5fb9ce3a45340067a1977869568e52d82851e3603b8d2ef9cbd254b36d273"
ACTIVE_EXECUTOR_IMPLEMENTATION_SHA256 = "f86c6b308bf2267c5d2b7c6a7e9c665c04f98768ee5b1a3d488b5c56908a0fb1"
STATIC_FRONTIER_ARTIFACT_SHA256 = "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e"
ACTIVE_RULE_SHA256 = "8325dbbeb3448313e1fb270e1f08f1f8db4feb52047e96492790ff0e87f1ea90"
REFERENCE_RULE_SHA256 = "8af3be9636d5170a8ab9ddf4243e4bc13cba3df7c602c5f1a9dd8ce869110308"
RETURN_SEMANTICS = "EUR_real_total_return_net_of_exact_v2_entry_cost_and_provisional_NL_tax_measurement"
FOLD_IDS = ("fold_01", "fold_02", "fold_03", "fold_04", "fold_05")
REGIME_IDS = ("growth", "inflation", "deflation", "crisis")
MINIMUM_MONTHS = 120

TRIAL_BINDINGS = (
    ("F1_defensive_25_equity", "defensive__trend_vs_static", "51e6b172e36cecf58fb83dd4ff7b4e90a3c074a6fc5eedc7466bce545533369c"),
    ("F2_balanced_45_equity", "balanced__trend_vs_static", "02ddc6af4ceb181f7e6b412e12c0223e50a92a68e5fbd6cf56c35328c33a2817"),
    ("F3_growth_65_equity", "growth__trend_vs_static", "f9534486752a85b220f78ff4257241a72a9feb7de5703b0b41bdef8cc7d8c406"),
    ("F4_aggressive_80_equity", "aggressive__trend_vs_static", "4bb186185ad4b2c4510a2102dd8466d848b73f084f7b74fbe0e27acdb5e4613e"),
    ("F5_maximum_liquid_growth_100_equity", "maximum_liquid_growth__trend_vs_static", "04c5bbbe70e9426e8fc38db33e7dad7fb7513fd7526fb13ff6d650a9b5b8a167"),
)
TRIAL_IDS = tuple(item[1] for item in TRIAL_BINDINGS)

COST_IDENTITY = {
    "id": "active_overlay_executor_v2_exact_entry_cost_v1",
    "one_way_cost_rate": executor.ONE_WAY_COST_RATE,
    "formula": "(1-entry_cost)*(1+following_month_gross_return)-1",
    "sha256": "a96b6f9df607e0002a18578c3b13c78178ffa287a49bcdc50c06dc973d025280",
}
TAX_IDENTITY = {
    "id": "synthetic_provisional_NL_positive_return_tax_adjustment_v1",
    "formula": "post_cost_nominal_return-max(post_cost_nominal_return,0)*monthly_tax_rate",
    "sha256": "32317b5d090a1acbae3df5ca94afe3cbf942cc9544033361671b701f992d2ec1",
}
INFLATION_IDENTITY = {
    "id": "synthetic_EUR_real_fisher_adjustment_v1",
    "formula": "(1+post_tax_nominal_return)/(1+monthly_inflation_return)-1",
    "sha256": "94e972c52b64de647365855ba0bab5bc27ba1cd3467e631b44f14970eabaed36",
}
AUTHORITY = {
    "synthetic_lineage_adapter_execution_authorized": True,
    "real_outcomes_present": False,
    "real_outcome_access_authorized": False,
    "real_outcome_computation_authorized": False,
    "historical_backtest_execution_authorized": False,
    "empirical_selection_authorized": False,
    "owner_consideration_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "allocation_authorized": False,
    "capital_authority": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class ActiveReturnLineageError(ValueError):
    """Raised when synthetic lineage is incomplete or substituted."""


@dataclass(frozen=True)
class AdjustmentSourceIdentity:
    dataset_kind: str
    dataset_id: str
    source_lineage_id: str
    source_lineage_version: str
    source_lineage_sha256: str


ADJUSTMENT_SOURCE_IDENTITY = AdjustmentSourceIdentity(
    "synthetic_fixture",
    "stage4_active_return_lineage_v1_synthetic_tax_inflation_labels",
    "stage4_active_return_lineage_v1_synthetic_adjustment_generator_v1",
    "1.0",
    "6a37b5ab4f4f602601dd9ae75617fa57709de4802ed8221942d701809a447fcb",
)


@dataclass(frozen=True)
class AdjustmentInput:
    month_end: date
    provisional_tax_rate: float
    inflation_return: float
    fold_id: str
    regime_id: str


@dataclass(frozen=True)
class SealedReturnRow:
    signal_month_end: str
    return_month_end: str
    execution_date: str
    active_gross_return: float
    reference_gross_return: float
    active_entry_cost: float
    reference_entry_cost: float
    active_post_cost_nominal_return: float
    reference_post_cost_nominal_return: float
    provisional_tax_rate: float
    active_tax_adjustment: float
    reference_tax_adjustment: float
    inflation_return: float
    active_return: float
    reference_return: float
    fold_id: str
    regime_id: str
    event_sha256: str
    return_source_content_sha256: str
    adjustment_content_sha256: str
    row_lineage_sha256: str


@dataclass(frozen=True, init=False)
class SealedTrialArtifact:
    trial_id: str
    anchor_id: str
    anchor_weight_sha256: str
    active_executor_artifact_sha256: str
    static_frontier_artifact_sha256: str
    active_rule_sha256: str
    reference_rule_sha256: str
    cost_identity_sha256: str
    tax_identity_sha256: str
    inflation_identity_sha256: str
    executor_source_identity_sha256: str
    adjustment_source_identity_sha256: str
    return_semantics: str
    rows: tuple[SealedReturnRow, ...]
    lineage_sha256: str
    authority: tuple[tuple[str, bool], ...]
    _mint: object


_MINT = object()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ActiveReturnLineageError(message)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _identity_sha(identity: object) -> str:
    return _sha(identity.__dict__)


def _weight_sha(anchor_id: str, weights: Sequence[float]) -> str:
    return _sha({"anchor_id": anchor_id, "sleeve_order": list(executor.SLEEVES), "weights": list(weights)})


def _event_payload(event: executor.ExecutionEvent) -> Mapping[str, Any]:
    return {
        "signal_month_end": event.signal_month_end.isoformat(),
        "observation_completed_at": event.observation_completed_at.isoformat(),
        "published_at": event.published_at.isoformat(),
        "execution_date": event.execution_date.isoformat(),
        "active_states": list(event.active_states),
        "trend_scores": list(event.trend_scores),
        "common_target_volatility": event.common_target_volatility,
        "active_estimated_volatility": event.active_estimated_volatility,
        "comparator_estimated_volatility": event.comparator_estimated_volatility,
        "active_scale": event.active_scale,
        "comparator_scale": event.comparator_scale,
        "active_target": list(event.active_target),
        "comparator_target": list(event.comparator_target),
        "active_turnover": event.active_turnover,
        "comparator_turnover": event.comparator_turnover,
        "active_cost": event.active_cost,
        "comparator_cost": event.comparator_cost,
    }


def _return_payload(item: executor.MonthlyInput) -> Mapping[str, Any]:
    return {
        "month_end": item.month_end.isoformat(),
        "observation_completed_at": item.observation_completed_at.isoformat(),
        "published_at": item.published_at.isoformat(),
        "eur_total_returns": [[sleeve, item.eur_total_returns[sleeve]] for sleeve in executor.SLEEVES],
    }


def _adjustment_payload(item: AdjustmentInput) -> Mapping[str, Any]:
    return {
        "month_end": item.month_end.isoformat(),
        "provisional_tax_rate": item.provisional_tax_rate,
        "inflation_return": item.inflation_return,
        "fold_id": item.fold_id,
        "regime_id": item.regime_id,
    }


def _trial_binding(anchor_id: str) -> tuple[str, str]:
    for bound_anchor, trial_id, weight_sha256 in TRIAL_BINDINGS:
        if anchor_id == bound_anchor:
            return trial_id, weight_sha256
    raise ActiveReturnLineageError("anchor is outside the exact five-trial ledger")


def _assert_runtime_bindings() -> None:
    _require(executor.ARTIFACT_SHA256 == ACTIVE_EXECUTOR_ARTIFACT_SHA256, "active executor artifact identity differs")
    _require(hashlib.sha256(Path(executor.__file__).read_bytes()).hexdigest() == ACTIVE_EXECUTOR_IMPLEMENTATION_SHA256, "active executor implementation differs")
    _require(static_frontier.ARTIFACT_SHA256 == STATIC_FRONTIER_ARTIFACT_SHA256, "static frontier artifact identity differs")
    _require(hashlib.sha256(static_frontier.DEFAULT_PATH.read_bytes()).hexdigest() == STATIC_FRONTIER_ARTIFACT_SHA256, "static frontier artifact content differs")
    _require(executor.SOURCE_IDENTITY.dataset_kind == "synthetic_fixture", "active executor source boundary opened")
    _require(executor.ACTIVE_NAME == "long_cash_trend_two_month_hysteresis_common_lagged_ewma", "active rule identity differs")
    _require(executor.COMPARATOR_NAME == "same_anchor_static_monthly_rebalanced_matched_lagged_ewma", "reference rule identity differs")
    _require(
        hashlib.sha256(f"{executor.ARTIFACT_SHA256}|{executor.ACTIVE_NAME}".encode("ascii")).hexdigest() == ACTIVE_RULE_SHA256,
        "active rule digest differs",
    )
    _require(
        hashlib.sha256(f"{executor.ARTIFACT_SHA256}|{executor.COMPARATOR_NAME}".encode("ascii")).hexdigest() == REFERENCE_RULE_SHA256,
        "reference rule digest differs",
    )
    for identity in (COST_IDENTITY, TAX_IDENTITY, INFLATION_IDENTITY):
        _require(_sha({key: value for key, value in identity.items() if key != "sha256"}) == identity["sha256"], "cost, tax, or inflation identity digest differs")
    for anchor_id, weights in executor._ANCHORS:
        _, expected = _trial_binding(anchor_id)
        _require(_weight_sha(anchor_id, weights) == expected, "anchor weight digest differs")


def _validate_inputs(
    observations: Sequence[executor.MonthlyInput],
    adjustments: Sequence[AdjustmentInput],
    adjustment_source_identity: AdjustmentSourceIdentity,
) -> tuple[dict[date, executor.MonthlyInput], dict[date, AdjustmentInput]]:
    _require(type(observations) in {list, tuple}, "observations must be ordered")
    _require(type(adjustments) in {list, tuple}, "adjustments must be ordered")
    _require(type(adjustment_source_identity) is AdjustmentSourceIdentity, "adjustment source type differs")
    _require(adjustment_source_identity == ADJUSTMENT_SOURCE_IDENTITY, "exact synthetic adjustment source identity required")
    observation_map = {item.month_end: item for item in observations}
    adjustment_map = {item.month_end: item for item in adjustments}
    _require(len(observation_map) == len(observations), "duplicate observation month")
    _require(len(adjustment_map) == len(adjustments), "duplicate adjustment month")
    for item in adjustments:
        _require(type(item) is AdjustmentInput, "adjustment row type differs")
        _require(type(item.provisional_tax_rate) is float and math.isfinite(item.provisional_tax_rate) and 0.0 <= item.provisional_tax_rate < 1.0, "invalid provisional tax rate")
        _require(type(item.inflation_return) is float and math.isfinite(item.inflation_return) and item.inflation_return > -1.0, "invalid inflation return")
        _require(item.fold_id in FOLD_IDS and item.regime_id in REGIME_IDS, "fold or regime label differs")
    return observation_map, adjustment_map


def _gross(target: Sequence[tuple[str, float]], returns: Mapping[str, float | None]) -> float:
    weights = dict(target)
    return sum(weights[sleeve] * float(returns[sleeve]) for sleeve in executor.SLEEVES)


def _row(event: executor.ExecutionEvent, outcome: executor.MonthlyInput, adjustment: AdjustmentInput) -> SealedReturnRow:
    active_gross = _gross(event.active_target, outcome.eur_total_returns)
    reference_gross = _gross(event.comparator_target, outcome.eur_total_returns)
    active_post_cost = executor.net_return_after_cost(active_gross, event.active_cost)
    reference_post_cost = executor.net_return_after_cost(reference_gross, event.comparator_cost)
    active_tax = max(active_post_cost, 0.0) * adjustment.provisional_tax_rate
    reference_tax = max(reference_post_cost, 0.0) * adjustment.provisional_tax_rate
    active_post_tax = active_post_cost - active_tax
    reference_post_tax = reference_post_cost - reference_tax
    active_real = (1.0 + active_post_tax) / (1.0 + adjustment.inflation_return) - 1.0
    reference_real = (1.0 + reference_post_tax) / (1.0 + adjustment.inflation_return) - 1.0
    event_sha = _sha(_event_payload(event))
    return_sha = _sha(_return_payload(outcome))
    adjustment_sha = _sha(_adjustment_payload(adjustment))
    core = {
        "signal_month_end": event.signal_month_end.isoformat(),
        "return_month_end": outcome.month_end.isoformat(),
        "execution_date": event.execution_date.isoformat(),
        "active_gross_return": active_gross,
        "reference_gross_return": reference_gross,
        "active_entry_cost": event.active_cost,
        "reference_entry_cost": event.comparator_cost,
        "active_post_cost_nominal_return": active_post_cost,
        "reference_post_cost_nominal_return": reference_post_cost,
        "provisional_tax_rate": adjustment.provisional_tax_rate,
        "active_tax_adjustment": active_tax,
        "reference_tax_adjustment": reference_tax,
        "inflation_return": adjustment.inflation_return,
        "active_return": active_real,
        "reference_return": reference_real,
        "fold_id": adjustment.fold_id,
        "regime_id": adjustment.regime_id,
        "event_sha256": event_sha,
        "return_source_content_sha256": return_sha,
        "adjustment_content_sha256": adjustment_sha,
    }
    return SealedReturnRow(**core, row_lineage_sha256=_sha(core))


def _lineage_payload(artifact: SealedTrialArtifact) -> Mapping[str, Any]:
    return {
        "trial_id": artifact.trial_id,
        "anchor_id": artifact.anchor_id,
        "anchor_weight_sha256": artifact.anchor_weight_sha256,
        "active_executor_artifact_sha256": artifact.active_executor_artifact_sha256,
        "static_frontier_artifact_sha256": artifact.static_frontier_artifact_sha256,
        "active_rule_sha256": artifact.active_rule_sha256,
        "reference_rule_sha256": artifact.reference_rule_sha256,
        "cost_identity_sha256": artifact.cost_identity_sha256,
        "tax_identity_sha256": artifact.tax_identity_sha256,
        "inflation_identity_sha256": artifact.inflation_identity_sha256,
        "executor_source_identity_sha256": artifact.executor_source_identity_sha256,
        "adjustment_source_identity_sha256": artifact.adjustment_source_identity_sha256,
        "return_semantics": artifact.return_semantics,
        "row_lineage_sha256": [row.row_lineage_sha256 for row in artifact.rows],
        "authority": list(artifact.authority),
    }


def _mint_artifact(anchor_id: str, rows: tuple[SealedReturnRow, ...]) -> SealedTrialArtifact:
    trial_id, weight_sha256 = _trial_binding(anchor_id)
    values = {
        "trial_id": trial_id,
        "anchor_id": anchor_id,
        "anchor_weight_sha256": weight_sha256,
        "active_executor_artifact_sha256": ACTIVE_EXECUTOR_ARTIFACT_SHA256,
        "static_frontier_artifact_sha256": STATIC_FRONTIER_ARTIFACT_SHA256,
        "active_rule_sha256": ACTIVE_RULE_SHA256,
        "reference_rule_sha256": REFERENCE_RULE_SHA256,
        "cost_identity_sha256": COST_IDENTITY["sha256"],
        "tax_identity_sha256": TAX_IDENTITY["sha256"],
        "inflation_identity_sha256": INFLATION_IDENTITY["sha256"],
        "executor_source_identity_sha256": _identity_sha(executor.SOURCE_IDENTITY),
        "adjustment_source_identity_sha256": _identity_sha(ADJUSTMENT_SOURCE_IDENTITY),
        "return_semantics": RETURN_SEMANTICS,
        "rows": rows,
        "authority": tuple(AUTHORITY.items()),
        "_mint": _MINT,
    }
    provisional = object.__new__(SealedTrialArtifact)
    for key, value in {**values, "lineage_sha256": ""}.items():
        object.__setattr__(provisional, key, value)
    object.__setattr__(provisional, "lineage_sha256", _sha(_lineage_payload(provisional)))
    return provisional


def validate_sealed_trial(artifact: SealedTrialArtifact) -> None:
    _require(type(artifact) is SealedTrialArtifact and artifact._mint is _MINT, "artifact was not minted by the lineage adapter")
    trial_id, weight_sha256 = _trial_binding(artifact.anchor_id)
    _require((artifact.trial_id, artifact.anchor_weight_sha256) == (trial_id, weight_sha256), "trial or anchor identity differs")
    expected = (
        ACTIVE_EXECUTOR_ARTIFACT_SHA256, STATIC_FRONTIER_ARTIFACT_SHA256, ACTIVE_RULE_SHA256,
        REFERENCE_RULE_SHA256, COST_IDENTITY["sha256"], TAX_IDENTITY["sha256"], INFLATION_IDENTITY["sha256"],
    )
    actual = (
        artifact.active_executor_artifact_sha256, artifact.static_frontier_artifact_sha256, artifact.active_rule_sha256,
        artifact.reference_rule_sha256, artifact.cost_identity_sha256, artifact.tax_identity_sha256, artifact.inflation_identity_sha256,
    )
    _require(actual == expected, "bound implementation identity differs")
    _require(artifact.return_semantics == RETURN_SEMANTICS, "return semantics differ")
    _require(artifact.authority == tuple(AUTHORITY.items()), "authority escalation detected")
    _require(len(artifact.rows) >= MINIMUM_MONTHS, "sealed trial is incomplete")
    _require(set(row.fold_id for row in artifact.rows) == set(FOLD_IDS), "complete fold ledger required")
    _require(set(row.regime_id for row in artifact.rows) == set(REGIME_IDS), "complete regime ledger required")
    _require(all(row.row_lineage_sha256 == _sha({key: value for key, value in row.__dict__.items() if key != "row_lineage_sha256"}) for row in artifact.rows), "row lineage seal differs")
    _require(artifact.lineage_sha256 == _sha(_lineage_payload(artifact)), "trial lineage seal differs")


def build_sealed_trial(
    observations: Sequence[executor.MonthlyInput],
    adjustments: Sequence[AdjustmentInput],
    *,
    anchor_id: str,
    source_identity: executor.SourceIdentity = executor.SOURCE_IDENTITY,
    adjustment_source_identity: AdjustmentSourceIdentity = ADJUSTMENT_SOURCE_IDENTITY,
) -> SealedTrialArtifact:
    """Derive one complete synthetic trial from exact v2 events and following returns."""
    _assert_runtime_bindings()
    _require(type(source_identity) is executor.SourceIdentity and source_identity == executor.SOURCE_IDENTITY, "exact synthetic executor source identity required")
    observation_map, adjustment_map = _validate_inputs(observations, adjustments, adjustment_source_identity)
    execution = executor.execute(observations, anchor_id=anchor_id, source_identity=source_identity)
    _require(execution.valid, "active v2 execution failed")
    _require(execution.authority_identity == executor.AUTHORITY_IDENTITY, "executor authority differs")
    rows = []
    used_adjustments: set[date] = set()
    for event in execution.events:
        outcome_month = executor._next_month(event.signal_month_end)
        outcome = observation_map.get(outcome_month)
        if outcome is None:
            continue
        adjustment = adjustment_map.get(outcome_month)
        _require(adjustment is not None, "missing following-month tax, inflation, fold, or regime input")
        rows.append(_row(event, outcome, adjustment))
        used_adjustments.add(outcome_month)
    _require(used_adjustments == set(adjustment_map), "extra or non-event adjustment month")
    artifact = _mint_artifact(anchor_id, tuple(rows))
    validate_sealed_trial(artifact)
    return artifact


def build_sealed_family(
    observations: Sequence[executor.MonthlyInput],
    adjustments: Sequence[AdjustmentInput],
    *,
    source_identity: executor.SourceIdentity = executor.SOURCE_IDENTITY,
    adjustment_source_identity: AdjustmentSourceIdentity = ADJUSTMENT_SOURCE_IDENTITY,
) -> tuple[SealedTrialArtifact, ...]:
    artifacts = tuple(
        build_sealed_trial(
            observations,
            adjustments,
            anchor_id=anchor_id,
            source_identity=source_identity,
            adjustment_source_identity=adjustment_source_identity,
        )
        for anchor_id, _, _ in TRIAL_BINDINGS
    )
    _require(tuple(item.trial_id for item in artifacts) == TRIAL_IDS, "complete ordered trial family required")
    labels = tuple((row.return_month_end, row.fold_id, row.regime_id) for row in artifacts[0].rows)
    _require(all(tuple((row.return_month_end, row.fold_id, row.regime_id) for row in item.rows) == labels for item in artifacts), "family rows are not synchronized")
    return artifacts


def validate_protocol(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    expected = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings",
        "synthetic_boundary", "trial_identity_ledger", "return_derivation", "lineage_seal", "failure_semantics", "authority",
    }
    _require(set(payload) == expected, "lineage protocol schema differs")
    _require((payload["schema_version"], payload["artifact"], payload["as_of_date"]) == ("1.0", "stage4_active_return_lineage_prereg_v1", "2026-08-08"), "lineage protocol identity differs")
    _require(payload["owner_profile_id"] == "pilot_project_owner_personal_fund", "owner identity differs")
    _require(payload["authority"] == AUTHORITY, "authority differs")
    boundary = payload["synthetic_boundary"]
    _require(boundary["executor_source_identity"] == executor.SOURCE_IDENTITY.__dict__, "executor source identity differs")
    _require(boundary["adjustment_source_identity"] == ADJUSTMENT_SOURCE_IDENTITY.__dict__, "adjustment source identity differs")
    _require(all(value is False for key, value in boundary.items() if key.endswith("authorized") or key == "real_outcomes_present"), "real outcome boundary opened")
    ledger = payload["trial_identity_ledger"]
    expected_ledger = [
        {"anchor_id": anchor, "trial_id": trial, "anchor_weight_sha256": digest}
        for anchor, trial, digest in TRIAL_BINDINGS
    ]
    _require(ledger["ordered_one_to_one_map"] == expected_ledger, "trial identity ledger differs")
    identities = ledger["exact_identities"]
    _require(identities == {
        "active_executor_artifact_sha256": ACTIVE_EXECUTOR_ARTIFACT_SHA256,
        "static_frontier_artifact_sha256": STATIC_FRONTIER_ARTIFACT_SHA256,
        "active_rule_sha256": ACTIVE_RULE_SHA256,
        "reference_rule_sha256": REFERENCE_RULE_SHA256,
        "cost_identity": COST_IDENTITY,
        "tax_identity": TAX_IDENTITY,
        "inflation_identity": INFLATION_IDENTITY,
    }, "exact identities differ")
    for binding in payload["bindings"].values():
        target = (repo_root / binding["path"]).resolve()
        _require(target.is_relative_to(repo_root.resolve()) and target.is_file() and not target.is_symlink(), "binding path invalid")
        _require(hashlib.sha256(target.read_bytes()).hexdigest() == binding["sha256"], "bound artifact differs")
    return {"valid": True, "trial_count": 5, "minimum_months": MINIMUM_MONTHS, "real_outcome_access_authorized": False, "capital_authority": False}


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "lineage prereg exact artifact differs")
    try:
        payload = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActiveReturnLineageError("lineage prereg must be ASCII JSON") from exc
    return validate_protocol(payload, repo_root=repo_root)


__all__ = [
    "ADJUSTMENT_SOURCE_IDENTITY", "AUTHORITY", "ActiveReturnLineageError", "AdjustmentInput",
    "AdjustmentSourceIdentity", "DEFAULT_PATH", "FOLD_IDS", "MINIMUM_MONTHS", "REGIME_IDS",
    "RETURN_SEMANTICS", "SealedReturnRow", "SealedTrialArtifact", "TRIAL_BINDINGS", "TRIAL_IDS",
    "build_sealed_family", "build_sealed_trial", "load_and_validate", "validate_protocol", "validate_sealed_trial",
]
