"""Build the V22 exact UCITS return/liquidity fitness receipt."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_equity_architecture_ucits_fitness as policy  # noqa: E402
from app.fund_policy.market_data_reconciliation import (  # noqa: E402
    asynchronous_quote_bar_diagnostics,
    ten_year_history_met,
)


GENERATED_AT = "2026-08-20T10:30:00+02:00"
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-equity-architecture-ucits-return-liquidity-fitness-v1-2026-08-20.md"

CONTRACT_BINDING_PATH = (
    DOCS_ROOT / "v22-equity-architecture-ibkr-contract-response-and-history-binding-v1-2026-08-20.json"
)
RANK2_STATUS_PATH = (
    DOCS_ROOT / "v22-layer1-l1d7-rank2-ucits-broker-data-status-v1-2026-08-20.json"
)
PRIVATE_DISCOVERY_PATH = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/execution-data/ibkr-contract-discovery.json"
)

WEIGHTS = {
    "sxr8-ishares-core-sp-500-ucits": 60.0,
    "exus-xtrackers-msci-world-ex-usa-ucits": 25.0,
    "is3n-ishares-core-msci-em-imi-ucits": 10.0,
    "zprr-spdr-russell-2000-us-small-cap-ucits": 5.0,
}
THREE_SLEEVE_LONG_IDS = [
    "sxr8-ishares-core-sp-500-ucits",
    "is3n-ishares-core-msci-em-imi-ucits",
    "zprr-spdr-russell-2000-us-small-cap-ucits",
]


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


def _parse_ibkr_date(value: str) -> date:
    value = str(value).strip()
    if len(value) == 8 and value.isdigit():
        return datetime.strptime(value, "%Y%m%d").date()
    return date.fromisoformat(value)


def _levels(rows: list[Mapping[str, Any]]) -> dict[date, float]:
    output: dict[date, float] = {}
    for row in rows:
        observed = _parse_ibkr_date(str(row.get("date") or ""))
        close = float(row.get("close"))
        if observed in output or not math.isfinite(close) or close <= 0:
            raise ValueError("history rows must have unique dates and positive finite closes")
        output[observed] = close
    if not output:
        raise ValueError("history rows are empty")
    return dict(sorted(output.items()))


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        raise ValueError("percentile requires observations")
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _returns(levels: Mapping[date, float]) -> list[float]:
    dates = sorted(levels)
    return [levels[right] / levels[left] - 1.0 for left, right in zip(dates, dates[1:])]


def _max_drawdown(levels: Mapping[date, float]) -> float:
    peak = None
    worst = 0.0
    for value in levels.values():
        peak = value if peak is None else max(peak, value)
        worst = min(worst, value / peak - 1.0)
    return worst


def _round_float(value: float, digits: int = 10) -> float:
    if not math.isfinite(value):
        raise ValueError("non-finite public statistic")
    return round(float(value), digits)


def _history_spec(
    binding: Mapping[str, Any],
    *,
    market_root: Path,
    instrument_id: str,
    series: str,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    item = (binding.get("series") or {}).get(series) or {}
    csv_name = item.get("private_csv")
    if not isinstance(csv_name, str) or Path(csv_name).name != csv_name:
        raise ValueError(f"{instrument_id} {series} private CSV name invalid")
    path = market_root / csv_name
    if _sha256(path) != item.get("sha256"):
        raise ValueError(f"{instrument_id} {series} private CSV hash mismatch")
    rows = _read_csv(path)
    return dict(item), rows


def _panel_record(
    *,
    label: str,
    included_ids: list[str],
    levels_by_id: Mapping[str, Mapping[date, float]],
) -> dict[str, Any]:
    common = sorted(set.intersection(*(set(levels_by_id[item]) for item in included_ids)))
    if len(common) < 2:
        raise ValueError(f"{label} does not have enough common dates")
    if label == "all_exact_overlap_panel":
        status = "ELIGIBLE_FOR_SHORT_OVERLAP_RESEARCH_ONLY"
        use = (
            "Short exact-product overlap panel may be used for data-fitness and "
            "provisional portfolio-utility research only."
        )
    elif label == "three_sleeve_long_panel_without_exus":
        status = "AVAILABLE_DIAGNOSTIC_ONLY_NOT_CANDIDATE_EXPRESSION"
        use = (
            "Long panel excluding EXUS may diagnose the three older sleeves only; "
            "it is not the frozen 60/25/10/5 candidate expression."
        )
    else:
        status = "BLOCKED_EXUS_SHORT_EXACT_HISTORY"
        use = (
            "All-exact long-horizon test is blocked because EXUS exact product "
            "history is short and no bridge has been preregistered."
        )
    return {
        "included_instrument_ids": included_ids,
        "first_common_date": common[0].isoformat(),
        "last_common_date": common[-1].isoformat(),
        "common_level_observations": len(common),
        "common_return_intervals": len(common) - 1,
        "eligible_use": use,
        "status": status,
    }


def _build_instrument(
    contract: Mapping[str, Any],
    history_binding: Mapping[str, Any],
    *,
    market_root: Path,
) -> tuple[dict[str, Any], dict[date, float]]:
    instrument_id = str(contract["instrument_id"])
    manifest_ref = history_binding["private_lineage_manifest"]["reference"]
    manifest_path = REPO_ROOT / manifest_ref
    if _sha256(manifest_path) != history_binding["private_lineage_manifest"]["sha256"]:
        raise ValueError(f"{instrument_id} private manifest hash mismatch")
    adjusted_spec, adjusted_rows = _history_spec(
        history_binding,
        market_root=market_root,
        instrument_id=instrument_id,
        series="ADJUSTED_LAST",
    )
    _, bid_rows = _history_spec(
        history_binding,
        market_root=market_root,
        instrument_id=instrument_id,
        series="BID",
    )
    _, ask_rows = _history_spec(
        history_binding,
        market_root=market_root,
        instrument_id=instrument_id,
        series="ASK",
    )
    levels = _levels(adjusted_rows)
    returns = _returns(levels)
    abs_return_bps = [abs(item) * 10_000 for item in returns]
    quote_proxy, _quote_rows = asynchronous_quote_bar_diagnostics(bid_rows, ask_rows)
    history_met = ten_year_history_met(
        adjusted_spec["first_date"], adjusted_spec["last_date"], int(adjusted_spec["row_count"])
    )
    fitness_status = (
        "TEN_YEAR_EXACT_PRODUCT_HISTORY_MET"
        if history_met
        else "SHORT_EXACT_PRODUCT_HISTORY_ONLY"
    )
    blocking_items = []
    if not history_met:
        blocking_items.append(
            "short exact product history blocks all-exact long-horizon candidate test"
        )
    return ({
        "instrument_id": instrument_id,
        "sleeve": contract["sleeve"],
        "weight_percent": WEIGHTS[instrument_id],
        "isin": contract["isin"],
        "con_id": contract["con_id"],
        "symbol": contract["symbol"],
        "local_symbol": contract["local_symbol"],
        "currency": contract["currency"],
        "primary_exchange": contract["primary_exchange"],
        "adjusted_last_history": {
            "first_date": adjusted_spec["first_date"],
            "last_date": adjusted_spec["last_date"],
            "row_count": int(adjusted_spec["row_count"]),
            "return_interval_count": len(returns),
            "ten_year_history_met": history_met,
            "private_csv_sha256": adjusted_spec["sha256"],
            "private_manifest_sha256": history_binding["private_lineage_manifest"]["sha256"],
        },
        "return_scale_diagnostics": {
            "annualized_volatility_estimate": _round_float(statistics.stdev(returns) * math.sqrt(252)),
            "max_drawdown_estimate": _round_float(_max_drawdown(levels)),
            "max_absolute_daily_return_bps": _round_float(max(abs_return_bps), 6),
            "p99_absolute_daily_return_bps": _round_float(_percentile(abs_return_bps, 0.99), 6),
            "positive_finite_close_levels": True,
        },
        "asynchronous_quote_bar_close_proxy": quote_proxy,
        "fitness_status": fitness_status,
        "blocking_items": blocking_items,
    }, levels)


def build_artifact() -> dict[str, Any]:
    binding = _load_json(CONTRACT_BINDING_PATH)
    market_root = REPO_ROOT / binding["private_market_data_root"]["path"]
    contracts = {item["instrument_id"]: item for item in binding["contracts"]}
    history_bindings = {
        item["instrument_id"]: item for item in binding["history_bindings"]
    }
    instrument_fitness = []
    levels_by_id: dict[str, dict[date, float]] = {}
    for instrument_id in [
        "sxr8-ishares-core-sp-500-ucits",
        "exus-xtrackers-msci-world-ex-usa-ucits",
        "is3n-ishares-core-msci-em-imi-ucits",
        "zprr-spdr-russell-2000-us-small-cap-ucits",
    ]:
        record, levels = _build_instrument(
            contracts[instrument_id],
            history_bindings[instrument_id],
            market_root=market_root,
        )
        instrument_fitness.append(record)
        levels_by_id[instrument_id] = levels
    panel = {
        "all_exact_overlap_panel": _panel_record(
            label="all_exact_overlap_panel",
            included_ids=[item["instrument_id"] for item in instrument_fitness],
            levels_by_id=levels_by_id,
        ),
        "three_sleeve_long_panel_without_exus": _panel_record(
            label="three_sleeve_long_panel_without_exus",
            included_ids=THREE_SLEEVE_LONG_IDS,
            levels_by_id=levels_by_id,
        ),
        "all_exact_long_horizon_panel": _panel_record(
            label="all_exact_long_horizon_panel",
            included_ids=[item["instrument_id"] for item in instrument_fitness],
            levels_by_id=levels_by_id,
        ),
    }
    ten_year_count = sum(
        1 for item in instrument_fitness
        if item["adjusted_last_history"]["ten_year_history_met"]
    )
    quote_count = sum(
        1 for item in instrument_fitness
        if item["asynchronous_quote_bar_close_proxy"]["paired_quote_observations"] >= 250
    )
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": GENERATED_AT,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "candidate_id": "slate-v1-equity-architecture-exact-ucits",
        "registry_idea_id": "v22-equity-architecture-60-25-10-5",
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "contract_response_and_history_binding_v1": _file_reference(
                CONTRACT_BINDING_PATH,
                "exact IBKR contract responses and private history hash binding",
            ),
            "rank2_broker_data_status_v1": _file_reference(
                RANK2_STATUS_PATH,
                "Layer 1 status update after read-only broker/history collection",
            ),
            "contract_discovery_private_payload": _file_reference(
                PRIVATE_DISCOVERY_PATH,
                "private exact IBKR contract-discovery payload bound by private history lineage manifests",
            ),
        },
        "short_history_rule": {
            "default_exus_treatment": "exact_overlap_only_until_new_preregistered_bridge_or_wait_decision",
            "long_horizon_bridge_allowed_without_new_preregistration": False,
            "all_exact_short_overlap_allowed": True,
            "all_exact_long_horizon_allowed": False,
            "rationale": (
                "EXUS exact product data begin in 2024, so a 10-year all-exact "
                "candidate test would silently substitute a different economic "
                "object unless a bridge is separately preregistered and reviewed."
            ),
        },
        "private_data_boundary": {
            "private_market_data_root": binding["private_market_data_root"]["path"],
            "raw_rows_publication_authorized": False,
            "public_receipt_contains_raw_rows": False,
            "public_receipt_contains_derived_statistics": True,
        },
        "instrument_fitness": instrument_fitness,
        "panel_eligibility": panel,
        "aggregate_results": {
            "instrument_count": len(instrument_fitness),
            "ten_year_history_met_count": ten_year_count,
            "exact_short_overlap_eligible": True,
            "all_exact_long_horizon_eligible": False,
            "three_sleeve_long_panel_available": True,
            "coarse_liquidity_diagnostics_available_count": quote_count,
            "execution_liquidity_gate_pass_count": 0,
            "candidate_backtest_performed": False,
            "candidate_admission_granted": False,
            "capital_authority_present": False,
            "overall_status": policy.STATUS,
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "private_history_hashes_verified_by_builder": True,
            "raw_rows_excluded_from_public_receipt": True,
            "all_instruments_exact_ibkr_contracts": True,
            "all_adjusted_last_histories_positive_and_unique": True,
            "all_quote_diagnostics_marked_non_executable": True,
            "exus_short_history_flagged": True,
            "no_candidate_backtest_or_allocation_computed": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Pre-register the exact-overlap-only portfolio utility test or separately decide an EXUS index-bridge/wait route.",
            "If using exact overlap, construct the 60/25/10/5 rebalanced return panel only across the common EXUS-era window.",
            "Use BID/ASK diagnostics only as coarse quote-bar availability evidence; collect live/prospective executable quote observations before any execution-liquidity gate.",
            "Keep all raw IBKR rows private and publish only hash-bound derived receipts.",
        ],
    }
    issues = policy.validate_fitness_receipt(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    lines = [
        "# V22 UCITS Return/Liquidity Fitness",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "Exact private IBKR histories are now fit for a short-overlap research "
            "panel. A 10-year all-exact candidate test remains blocked because EXUS "
            "history starts in 2024 and no bridge has been preregistered."
        ),
        "",
        "| Product | Adjusted history | Rows | Ten-year met? | Vol scale | Quote proxy observations |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for item in payload["instrument_fitness"]:
        history = item["adjusted_last_history"]
        quote = item["asynchronous_quote_bar_close_proxy"]
        lines.append(
            "| {symbol} / {isin} | {first} to {last} | {rows:,} | {ten} | {vol} | {quote_rows:,} |".format(
                symbol=item["symbol"],
                isin=item["isin"],
                first=history["first_date"],
                last=history["last_date"],
                rows=history["row_count"],
                ten="yes" if history["ten_year_history_met"] else "no",
                vol=_pct(item["return_scale_diagnostics"]["annualized_volatility_estimate"]),
                quote_rows=quote["paired_quote_observations"],
            )
        )
    panel = payload["panel_eligibility"]
    lines.extend(
        [
            "",
            "## Panel Eligibility",
            "",
            f"- All-exact overlap: `{panel['all_exact_overlap_panel']['status']}` from {panel['all_exact_overlap_panel']['first_common_date']} to {panel['all_exact_overlap_panel']['last_common_date']}.",
            f"- All-exact long horizon: `{panel['all_exact_long_horizon_panel']['status']}`.",
            f"- Three-sleeve long panel without EXUS: `{panel['three_sleeve_long_panel_without_exus']['status']}`.",
            "",
            "## Liquidity Boundary",
            "",
            "Daily BID/ASK bars are asynchronous bar-close diagnostics. They are not executable spreads, depth, market impact, or capacity evidence. Execution-liquidity gate pass count remains 0.",
            "",
            "## Next Actions",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_fitness_receipt(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
