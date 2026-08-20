"""Build the V22 Layer 1 Rank 3 managed-futures intake receipt."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_rank3_managed_futures_intake as policy  # noqa: E402


GENERATED_AT = "2026-08-20T13:08:00+02:00"
DOCS_ROOT = REPO_ROOT / "docs/fund"
MARKET_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.md"

DECLARATION_PATH = DOCS_ROOT / "d5-successor-candidate-funded-managed-futures-v1-2026-08-14.json"
DISPOSITION_PATH = DOCS_ROOT / "d5-successor-product-feasibility-disposition-v1-2026-08-15.md"
APPROVALS_PATH = DOCS_ROOT / "stage2-execution-candidate-approvals-2026-08-04.json"
MARKET_REGISTRY_PATH = REPO_ROOT / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
COST_CONFIG_PATH = REPO_ROOT / "services/api/config/fund_costs/pilot_project_owner_personal_fund.json"
RANK2_REFERENCE_PATH = DOCS_ROOT / "v22-equity-architecture-cost-tax-withholding-spread-overlay-v1-2026-08-20.json"
DBMFE_LINEAGE_PATH = MARKET_ROOT / "managed-futures-imgp-r-eur-lineage.json"
MFEH_LINEAGE_PATH = MARKET_ROOT / "managed-futures-imgp-mfeh-lineage.json"

SUBJECTS = {
    "managed-futures-imgp-r-eur": {
        "lineage_path": DBMFE_LINEAGE_PATH,
        "known_blockers": [
            "exact KID and prospectus bytes must resolve share-class/base-currency semantics",
            "short adjusted-history window prevents long-horizon product evidence",
            "prospective executable quote/depth/fill evidence is still required",
            "vehicle-specific tax and all-in fee treatment remains unresolved",
        ],
    },
    "managed-futures-imgp-mfeh": {
        "lineage_path": MFEH_LINEAGE_PATH,
        "known_blockers": [
            "very short post-launch adjusted-history window prevents return research",
            "quote-bar spread diagnostics are wide and not executable evidence",
            "exact KID and prospectus byte binding still required",
            "vehicle-specific tax and all-in fee treatment remains unresolved",
        ],
    },
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "sha256": _sha256(path),
        "role": role,
    }


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _parse_date(value: str) -> str:
    value = str(value).strip()
    if len(value) == 8 and value.isdigit():
        return datetime.strptime(value, "%Y%m%d").date().isoformat()
    return value


def _levels(path: Path, expected_sha256: str) -> dict[str, float]:
    if _sha256(path) != expected_sha256:
        raise ValueError(f"{path.name} hash mismatch")
    output: dict[str, float] = {}
    for row in _read_csv(path):
        observed = _parse_date(str(row["date"]))
        close = float(row["close"])
        if observed in output or not math.isfinite(close) or close <= 0:
            raise ValueError(f"{path.name} contains invalid close levels")
        output[observed] = close
    if not output:
        raise ValueError(f"{path.name} contains no levels")
    return dict(sorted(output.items()))


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        raise ValueError("percentile requires non-empty values")
    ordered = sorted(values)
    index = (len(ordered) - 1) * percentile
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] * (upper - index) + ordered[upper] * (index - lower)


def _round(value: float, digits: int = 10) -> float:
    if not math.isfinite(value):
        raise ValueError("public metric is non-finite")
    return round(float(value), digits)


def _quote_diagnostics(lineage: Mapping[str, Any]) -> dict[str, Any]:
    bid = lineage["series"]["BID"]
    ask = lineage["series"]["ASK"]
    bid_levels = _levels(MARKET_ROOT / bid["path"], bid["sha256"])
    ask_levels = _levels(MARKET_ROOT / ask["path"], ask["sha256"])
    paired_dates = sorted(set(bid_levels).intersection(ask_levels))
    half_spreads: list[float] = []
    invalid = 0
    for observed in paired_dates:
        bid_close = bid_levels[observed]
        ask_close = ask_levels[observed]
        mid = (ask_close + bid_close) / 2.0
        if not (
            math.isfinite(bid_close)
            and math.isfinite(ask_close)
            and bid_close > 0
            and ask_close > 0
            and ask_close > bid_close
            and math.isfinite(mid)
            and mid > 0
        ):
            invalid += 1
            continue
        half_spreads.append((ask_close - bid_close) / mid * 10000.0 / 2.0)
    return {
        "paired_quote_bar_observations": len(paired_dates),
        "valid_positive_spread_observations": len(half_spreads),
        "invalid_or_crossed_quote_bar_observations": invalid,
        "median_half_spread_bps": _round(_percentile(half_spreads, 0.50), 4),
        "p95_half_spread_bps": _round(_percentile(half_spreads, 0.95), 4),
        "execution_gate_eligible": False,
        "interpretation": "asynchronous daily BID/ASK bar closes; derived spread diagnostic only, not executable depth or fill evidence",
    }


def _instrument_fitness(instrument_id: str, lineage_path: Path) -> dict[str, Any]:
    lineage = _load_json(lineage_path)
    instrument = lineage["instrument"]
    adjusted = lineage["series"]["ADJUSTED_LAST"]
    adjusted_levels = _levels(MARKET_ROOT / adjusted["path"], adjusted["sha256"])
    first_date = min(adjusted_levels)
    last_date = max(adjusted_levels)
    if first_date.replace("-", "") != adjusted["first_date"] or last_date.replace("-", "") != adjusted["last_date"]:
        raise ValueError(f"{instrument_id} adjusted history date range mismatch")
    if len(adjusted_levels) != adjusted["row_count"]:
        raise ValueError(f"{instrument_id} adjusted history row count mismatch")
    history_status = (
        "SHORT_HISTORY_IMPLEMENTATION_DILIGENCE_ONLY"
        if adjusted["row_count"] >= 252
        else "VERY_SHORT_HISTORY_PRODUCT_FEASIBILITY_ONLY"
    )
    return {
        "instrument_id": instrument_id,
        "isin": instrument["isin"],
        "symbol": instrument["symbol"],
        "con_id": instrument["con_id"],
        "currency": instrument["currency"],
        "primary_exchange": instrument["primary_exchange"],
        "adjusted_last_history": {
            "first_date": first_date,
            "last_date": last_date,
            "row_count": adjusted["row_count"],
            "private_csv_sha256": adjusted["sha256"],
            "ten_year_history_met": False,
        },
        "quote_bar_diagnostics": _quote_diagnostics(lineage),
        "fitness_status": history_status,
        "blocking_items": SUBJECTS[instrument_id]["known_blockers"],
    }


def _managed_futures_cost_context(cost_config: Mapping[str, Any]) -> dict[str, Any]:
    components: dict[str, float] = {}
    statuses: dict[str, str] = {}
    rules: dict[str, str] = {}
    for component, spec in cost_config["components"].items():
        values = spec.get("values")
        if values is None:
            value = float(spec["default_value"])
        else:
            value = float(values["managed_futures"])
        components[component] = _round(value, 4)
        overrides = spec.get("evidence_status_by_instrument") or {}
        statuses[component] = overrides.get("managed_futures", spec["evidence_status"])
        rules[component] = spec["application_rule"]
    return {
        "sleeve_proxy_used": "managed_futures",
        "managed_futures_components_bps": dict(sorted(components.items())),
        "evidence_status_by_component": dict(sorted(statuses.items())),
        "application_rule_by_component": dict(sorted(rules.items())),
    }


def _approved_managed_futures_count(approvals: Mapping[str, Any]) -> int:
    return sum(
        1
        for item in approvals["approved_candidates"]
        if item.get("sleeve") == "managed_futures"
    )


def build_artifact() -> dict[str, Any]:
    declaration = _load_json(DECLARATION_PATH)
    approvals = _load_json(APPROVALS_PATH)
    market_registry = _load_json(MARKET_REGISTRY_PATH)
    cost_config = _load_json(COST_CONFIG_PATH)
    if declaration["candidate_id"] != "d5_funded_managed_futures_successor:v1":
        raise ValueError("managed-futures declaration identity mismatch")
    registry_subject_ids = {
        item["instrument_id"]
        for item in market_registry["instruments"]
        if item.get("sleeve") == "managed_futures"
    }
    if set(SUBJECTS) - registry_subject_ids:
        raise ValueError("managed-futures market registry subjects incomplete")
    fitness = [
        _instrument_fitness(instrument_id, SUBJECTS[instrument_id]["lineage_path"])
        for instrument_id in SUBJECTS
    ]
    dbmfe_ref = _file_reference(DBMFE_LINEAGE_PATH, "private DBMFE adjusted/BID/ASK history lineage")
    mfeh_ref = _file_reference(MFEH_LINEAGE_PATH, "private MFEH adjusted/BID/ASK history lineage")
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": GENERATED_AT,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "funded_managed_futures_declaration": _file_reference(
                DECLARATION_PATH,
                "declared D5 funded managed-futures successor research candidate",
            ),
            "d5_product_feasibility_disposition": _file_reference(
                DISPOSITION_PATH,
                "product-class feasibility disposition that advances managed futures to exact-selection due diligence",
            ),
            "stage2_execution_candidate_approvals": _file_reference(
                APPROVALS_PATH,
                "owner-approved read-only IBKR discovery candidates including managed-futures subjects",
            ),
            "fund_market_data_registry": _file_reference(
                MARKET_REGISTRY_PATH,
                "owner private market-data registry with DBMFE and MFEH listings",
            ),
            "dbmfe_private_lineage": dbmfe_ref,
            "mfeh_private_lineage": mfeh_ref,
            "research_cost_model_config": _file_reference(
                COST_CONFIG_PATH,
                "research cost model with unresolved managed-futures vehicle evidence status",
            ),
        },
        "queue_selection": {
            "rule_version": "v22_layer1_research_queue_evidence_readiness_v1",
            "rank2_completed_reference": str(RANK2_REFERENCE_PATH.relative_to(REPO_ROOT)),
            "performance_or_outcome_data_used": False,
            "evaluated_candidate_classes": [
                {
                    "candidate_class": "funded_managed_futures",
                    "standing": "declared_research_candidate_not_admitted",
                    "disposition": "ADVANCE_PRODUCT_CLASS_TO_EXACT_SELECTION_DUE_DILIGENCE",
                    "owner_approved_ibkr_subject_count": _approved_managed_futures_count(approvals),
                    "private_history_subject_count": len(fitness),
                    "route": "SELECTED_AS_RANK3_RESEARCH_LANE",
                    "route_reason": "declared successor plus product-class feasibility advancement plus existing owner-approved IBKR subjects and private histories",
                },
                {
                    "candidate_class": "qv_long_only",
                    "standing": "declared_research_candidate_not_admitted",
                    "disposition": "ADVANCE_PRODUCT_CLASS_TO_EXACT_SELECTION_DUE_DILIGENCE",
                    "owner_approved_ibkr_subject_count": 0,
                    "private_history_subject_count": 0,
                    "route": "HOLD_FOR_EXACT_PRODUCT_ENUMERATION",
                    "route_reason": "feasible class but exact product or basket has not yet been owner-approved for read-only contract and history binding",
                },
                {
                    "candidate_class": "defined_loss_tail_insurance",
                    "standing": "declared_research_candidate_not_admitted",
                    "disposition": "ARITHMETIC_GATE_PARTIAL",
                    "owner_approved_ibkr_subject_count": 0,
                    "private_history_subject_count": 0,
                    "route": "HOLD_FOR_OPTIONS_PERMISSION_AND_QUOTE_SERIES_GATE",
                    "route_reason": "requires exact option-series rule, premium budget, permission, and quote-level evidence before product intake",
                },
                {
                    "candidate_class": "macro_long_only",
                    "standing": "declared_research_candidate_not_admitted",
                    "disposition": "HOLD_PENDING_STRATEGY_SPECIFICATION",
                    "owner_approved_ibkr_subject_count": 0,
                    "private_history_subject_count": 0,
                    "route": "HOLD_FOR_SIGNAL_TO_WEIGHT_SPECIFICATION",
                    "route_reason": "strategy mapping is not frozen, so product or history binding would be premature",
                },
            ],
            "selected_rank3_research_lane": "d5_funded_managed_futures_successor:v1",
            "selection_rationale": "Rank 3 is assigned to the candidate class with the strongest non-performance readiness: declared successor status, advanced product-class disposition, approved owner IBKR subjects, and existing private histories. No return outcome, backtest, or product performance comparison is used.",
        },
        "rank3_candidate_class": {
            "candidate_id": declaration["candidate_id"],
            "candidate_kind": declaration["candidate_kind"],
            "role": declaration["role"],
            "hypothesis": declaration["hypothesis"],
            "null_hypothesis": declaration["null_hypothesis"],
            "standing": declaration["standing"],
            "exact_product_selected": False,
            "deployable_weight": 0,
        },
        "instrument_data_fitness": fitness,
        "cost_context": _managed_futures_cost_context(cost_config),
        "interpretation": {
            "result_label": "RANK3_RESEARCH_INTAKE_ONLY_NOT_PRODUCT_SELECTION",
            "research_lane_advanced": "d5_funded_managed_futures_successor:v1",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "Funded managed futures is the next research lane because it is operationally more ready than the other D5 successors, not because it has proven higher returns.",
                "DBMFE has materially more private history than MFEH but still lacks long-horizon product evidence and has unresolved document/currency semantics.",
                "MFEH may be economically cleaner as an EUR-hedged subject, but its history is extremely short and quote-bar spreads are currently wide.",
                "Both subjects remain unselected; the next step is document, contract, fee, tax, currency, and execution due diligence.",
            ],
            "remaining_blockers": [
                "Bind current KID, prospectus, factsheet, issuer page and exchange listing bytes for DBMFE and MFEH.",
                "Resolve DBMFE share-class/base-currency semantics and do not treat EUR trading currency as currency hedging.",
                "Collect prospective executable quote, depth, fill, commission and NAV-deviation evidence.",
                "Freeze benchmark, funding rule, strategic comparator, thresholds and write-once forward ledger before outcome access.",
                "Obtain vehicle-specific Dutch tax and withholding treatment before after-tax ranking.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "private_history_hashes_verified_by_builder": True,
            "public_receipt_contains_raw_rows": False,
            "queue_selection_used_no_return_outcomes": True,
            "both_subjects_remain_unselected": True,
            "quote_bars_marked_non_executable": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Create a current official-document byte-binding package for DBMFE and MFEH.",
            "Create an exact-selection due-diligence rubric that can eliminate or retain subjects without looking at product return outcomes.",
            "If a subject survives document and access gates, refresh read-only IBKR contract/history evidence under versioned output names.",
            "Only after exact product, benchmark, costs, tax, currency and funding rule are sealed, build the forward ledger preregistration.",
        ],
    }
    issues = policy.validate_rank3_intake(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _bps(value: float) -> str:
    return f"{value:.2f} bps"


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    fitness_by_id = {item["instrument_id"]: item for item in payload["instrument_data_fitness"]}
    dbmfe = fitness_by_id["managed-futures-imgp-r-eur"]
    mfeh = fitness_by_id["managed-futures-imgp-mfeh"]
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Intake",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "Rank 3 is assigned to the funded managed-futures research lane by "
            "evidence readiness, not by return outcomes. DBMFE and MFEH are unselected "
            "due-diligence subjects; neither is admitted or authorized for deployment."
        ),
        "",
        f"- Selected research lane: {payload['queue_selection']['selected_rank3_research_lane']}",
        f"- DBMFE adjusted-history rows: {dbmfe['adjusted_last_history']['row_count']} ({dbmfe['adjusted_last_history']['first_date']} to {dbmfe['adjusted_last_history']['last_date']})",
        f"- DBMFE median half-spread diagnostic: {_bps(dbmfe['quote_bar_diagnostics']['median_half_spread_bps'])}",
        f"- MFEH adjusted-history rows: {mfeh['adjusted_last_history']['row_count']} ({mfeh['adjusted_last_history']['first_date']} to {mfeh['adjusted_last_history']['last_date']})",
        f"- MFEH median half-spread diagnostic: {_bps(mfeh['quote_bar_diagnostics']['median_half_spread_bps'])}",
        "",
        "## Boundary",
        "",
        (
            "No exact product is selected. No managed-futures weight is deployable. "
            "Daily BID/ASK bars are diagnostics only, not executable quote evidence. "
            "No candidate admission, allocation, orders or trades are authorized."
        ),
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_rank3_intake(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
