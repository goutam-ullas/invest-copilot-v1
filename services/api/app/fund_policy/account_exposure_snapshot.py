"""Build a private current-account exposure snapshot from signed Stage 1 evidence."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _content_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _finite(value: Any, field: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{field} must be finite")
    return parsed


def calculate_return_beta(
    asset_levels: Mapping[str, float],
    benchmark_levels: Mapping[str, float],
    *,
    minimum_observations: int,
) -> dict[str, float | int] | None:
    """Calculate an aligned simple-return beta without filling missing dates."""
    shared_dates = sorted(set(asset_levels) & set(benchmark_levels))
    pairs: list[tuple[float, float]] = []
    for previous_date, current_date in zip(shared_dates, shared_dates[1:]):
        asset_previous = _finite(asset_levels[previous_date], "asset level")
        asset_current = _finite(asset_levels[current_date], "asset level")
        benchmark_previous = _finite(benchmark_levels[previous_date], "benchmark level")
        benchmark_current = _finite(benchmark_levels[current_date], "benchmark level")
        if min(asset_previous, asset_current, benchmark_previous, benchmark_current) <= 0:
            raise ValueError("beta levels must be positive")
        pairs.append((
            asset_current / asset_previous - 1.0,
            benchmark_current / benchmark_previous - 1.0,
        ))
    if len(pairs) < minimum_observations:
        return None
    asset_returns, benchmark_returns = zip(*pairs)
    variance = statistics.variance(benchmark_returns)
    if not math.isfinite(variance) or variance <= 0:
        return None
    beta = statistics.covariance(asset_returns, benchmark_returns) / variance
    if not math.isfinite(beta):
        return None
    return {"beta": beta, "n_obs": len(pairs)}


def calculate_adv_eur(
    daily_dollar_values: Sequence[float],
    fx_rates_to_eur: Sequence[float],
    *,
    required_observations: int,
) -> float | None:
    """Return ADV in EUR only when the configured session count is complete."""
    if (
        isinstance(required_observations, bool)
        or not isinstance(required_observations, int)
        or required_observations < 1
    ):
        raise ValueError("required ADV observations must be a positive integer")
    if len(daily_dollar_values) != required_observations or not fx_rates_to_eur:
        return None
    values = [_finite(value, "daily dollar value") for value in daily_dollar_values]
    fx_rates = [_finite(value, "FX rate to EUR") for value in fx_rates_to_eur]
    if any(value <= 0 for value in values) or any(rate <= 0 for rate in fx_rates):
        raise ValueError("ADV values and FX rates must be positive")
    return statistics.fmean(values) * statistics.fmean(fx_rates)


def build_account_exposure_snapshot(
    *,
    positions_path: Path,
    nav_path: Path,
    normalization_lineage_path: Path,
    signed_account_truth_path: Path,
    signed_stage1_completion_path: Path,
    account_scope_confirmation_path: Path,
    intake_manifest_path: Path,
    provider_scope_path: Path,
    sleeve_config: Mapping[str, Any],
    profile_by_symbol: Mapping[str, Mapping[str, Any]],
    beta_by_symbol: Mapping[str, Mapping[str, Any]],
    adv_eur_by_symbol: Mapping[str, float],
    enrichment_evidence_path: Path,
    enrichment_lineage: Mapping[str, Any],
    owner_profile_id: str,
) -> dict[str, Any]:
    """Return private position mappings plus a non-identifying public summary."""
    lineage = json.loads(normalization_lineage_path.read_text(encoding="utf-8"))
    signed_truth = json.loads(signed_account_truth_path.read_text(encoding="utf-8"))
    signed_completion = json.loads(
        signed_stage1_completion_path.read_text(encoding="utf-8")
    )
    account_scope = json.loads(account_scope_confirmation_path.read_text(encoding="utf-8"))
    intake_manifest = json.loads(intake_manifest_path.read_text(encoding="utf-8"))
    provider_scope = json.loads(provider_scope_path.read_text(encoding="utf-8"))
    files = {item["section"]: item for item in lineage.get("files", [])}
    signed_sections = (
        signed_truth.get("broker_evidence", {}).get("summary", {}).get("sections", {})
    )
    if (
        sleeve_config.get("schema_version") != "1.0"
        or sleeve_config.get("owner_profile_id") != owner_profile_id
        or sleeve_config.get("policy_currency") != "EUR"
        or signed_truth.get("artifact", {}).get("owner_profile_id") != owner_profile_id
        or signed_truth.get("stage_assessment", {}).get("signed_reconciliation") is not True
        or lineage.get("owner_profile_id") != owner_profile_id
        or files.get("open_positions_lots", {}).get("sha256") != _sha(positions_path)
        or files.get("nav_summary", {}).get("sha256") != _sha(nav_path)
        or signed_sections.get("open_positions_lots", {}).get("sha256") != _sha(positions_path)
        or signed_sections.get("nav_summary", {}).get("sha256") != _sha(nav_path)
        or signed_completion.get("owner_profile_id") != owner_profile_id
        or signed_completion.get("status") != "passed_owner_signed"
        or signed_completion.get("bound_artifacts", {}).get("signed_account_truth", {}).get(
            "sha256"
        ) != _sha(signed_account_truth_path)
        or account_scope.get("owner_profile_id") != owner_profile_id
        or account_scope.get("accepted_by_profile_id") != owner_profile_id
        or account_scope.get("economic_account_count") != 1
        or intake_manifest.get("owner_profile_id") != owner_profile_id
        or intake_manifest.get("expected_account_count") != 1
        or intake_manifest.get("account_scope_evidence", {}).get(
            "owner_confirmation_sha256"
        ) != _sha(account_scope_confirmation_path)
        or intake_manifest.get("account_scope_evidence", {}).get("provider_sha256")
        != _sha(provider_scope_path)
        or account_scope.get("provider_evidence_sha256") != _sha(provider_scope_path)
    ):
        raise ValueError("account exposure sources are invalid or unbound")

    all_positions = _rows(positions_path)
    all_nav = _rows(nav_path)
    if not all_positions or not all_nav:
        raise ValueError("position and NAV evidence are required")
    raw_as_of_date = max(row["reportdate"] for row in all_positions)
    as_of_date = datetime.strptime(raw_as_of_date, "%Y%m%d").date().isoformat()
    positions = [row for row in all_positions if row["reportdate"] == raw_as_of_date]
    nav_rows = [row for row in all_nav if row["reportdate"] == raw_as_of_date]
    if len(nav_rows) != 1:
        raise ValueError("exactly one NAV row is required on the position date")
    nav_row = nav_rows[0]
    position_account_ids = sorted({str(row.get("accountid") or "") for row in positions})
    if (
        position_account_ids != sorted(account_scope.get("account_ids") or [])
        or position_account_ids != sorted(provider_scope.get("native_account_numbers") or [])
    ):
        raise ValueError("position account IDs do not match sealed owner and provider scope")
    nav = _finite(nav_row["total"], "NAV")
    stock_nav = _finite(nav_row["stock"], "stock NAV")
    cash_nav = _finite(nav_row["cash"], "cash NAV")
    interest_accruals = _finite(nav_row.get("interestaccruals", 0), "interest accruals")
    dividend_accruals = _finite(nav_row.get("dividendaccruals", 0), "dividend accruals")
    accrual_nav = interest_accruals + dividend_accruals
    if nav <= 0 or stock_nav < 0 or cash_nav < 0 or accrual_nav < 0:
        raise ValueError("NAV components must be nonnegative with positive total NAV")
    if abs(nav - stock_nav - cash_nav - accrual_nav) > max(0.02, nav * 1e-8):
        raise ValueError("NAV components do not reconcile to total NAV")

    expected_enrichment_hashes = {
        "profile_mapping_hash": _content_hash(profile_by_symbol),
        "beta_mapping_hash": _content_hash(beta_by_symbol),
        "adv_mapping_hash": _content_hash(adv_eur_by_symbol),
    }
    enrichment_evidence = json.loads(
        enrichment_evidence_path.read_text(encoding="utf-8")
    )
    if (
        enrichment_lineage.get("as_of_date") != as_of_date
        or enrichment_evidence.get("owner_profile_id") != owner_profile_id
        or enrichment_evidence.get("as_of_date") != as_of_date
        or enrichment_evidence.get("profile_mapping") != profile_by_symbol
        or enrichment_evidence.get("beta_mapping") != beta_by_symbol
        or enrichment_evidence.get("adv_eur_mapping") != adv_eur_by_symbol
        or any(
            enrichment_lineage.get(key) != value
            for key, value in expected_enrichment_hashes.items()
        )
        or not isinstance(enrichment_lineage.get("raw_evidence_hash"), str)
        or enrichment_lineage.get("raw_evidence_hash") != _sha(enrichment_evidence_path)
    ):
        raise ValueError("account enrichment lineage is invalid or unbound")

    asset_sleeves = sleeve_config.get("asset_class_sleeves") or {}
    sector_factors = sleeve_config.get("sector_primary_factors") or {}
    grouped: defaultdict[tuple[str, str, str], dict[str, Any]] = defaultdict(
        lambda: {"quantity": 0.0, "value_eur": 0.0, "lot_count": 0}
    )
    for row in positions:
        symbol = str(row.get("symbol") or "").upper().strip()
        conid = str(row.get("conid") or "").strip()
        isin = str(row.get("isin") or "").upper().strip()
        asset_class = str(row.get("assetclass") or "").upper().strip()
        if not symbol or not conid or not isin or asset_class not in asset_sleeves:
            raise ValueError("position identity or governed asset-class mapping is missing")
        fx_rate = _finite(row.get("fxratetobase"), "position FX rate")
        if fx_rate <= 0:
            raise ValueError("position FX rate must be positive")
        item = grouped[(symbol, conid, isin)]
        item["quantity"] += _finite(row.get("quantity"), "position quantity")
        item["value_eur"] += _finite(row.get("positionvalue"), "position value") * fx_rate
        item["lot_count"] += 1
        item["asset_class"] = asset_class

    aggregate_stock = sum(item["value_eur"] for item in grouped.values())
    if abs(aggregate_stock - stock_nav) > max(0.02, stock_nav * 1e-8):
        raise ValueError("aggregated signed positions do not reconcile to stock NAV")

    blockers: set[str] = set()
    private_positions: list[dict[str, Any]] = []
    sector_values: defaultdict[str, float] = defaultdict(float)
    sleeve_values: defaultdict[str, float] = defaultdict(float)
    for (symbol, conid, isin), item in sorted(grouped.items()):
        profile = profile_by_symbol.get(symbol) or {}
        beta_evidence = beta_by_symbol.get(symbol) or {}
        sector = str(profile.get("sector") or "").strip()
        beta = beta_evidence.get("beta")
        if not sector:
            blockers.add(f"missing_sector:{symbol}")
            sector = "Unknown"
        if profile.get("provisional_override") is True:
            blockers.add(f"provisional_sector_override:{symbol}")
        if not isinstance(beta, (int, float)) or isinstance(beta, bool) or not math.isfinite(beta):
            blockers.add(f"missing_beta:{symbol}")
            beta = None
        sleeve = str(asset_sleeves[item["asset_class"]])
        primary_factor = str(sector_factors.get(sector) or sector_factors.get("default") or "")
        if not primary_factor:
            blockers.add(f"missing_primary_factor:{symbol}")
        adv_eur = adv_eur_by_symbol.get(symbol)
        if not isinstance(adv_eur, (int, float)) or not math.isfinite(adv_eur) or adv_eur <= 0:
            blockers.add(f"missing_adv:{symbol}")
            adv_eur = None
            days_at_max_participation = None
        else:
            participation = _finite(
                sleeve_config.get("liquidity", {}).get("maximum_participation_rate"),
                "maximum participation rate",
            )
            if not 0 < participation <= 1:
                raise ValueError("maximum participation rate must be in (0, 1]")
            days_at_max_participation = abs(item["value_eur"]) / (adv_eur * participation)
        sector_values[sector] += item["value_eur"]
        sleeve_values[sleeve] += item["value_eur"]
        private_positions.append({
            "symbol": symbol,
            "conid": conid,
            "isin": isin,
            "asset_class": item["asset_class"],
            "sleeve": sleeve,
            "sector": sector,
            "primary_scenario_factor": primary_factor,
            "quantity": item["quantity"],
            "value_eur": item["value_eur"],
            "weight": item["value_eur"] / nav,
            "beta": beta,
            "beta_source": beta_evidence.get("source"),
            "adv_20d_eur": adv_eur,
            "days_at_max_participation": days_at_max_participation,
            "lot_count": item["lot_count"],
        })

    cash_sleeve = str(sleeve_config.get("cash_sleeve") or "")
    accrual_sleeve = str(sleeve_config.get("accrual_sleeve") or "")
    if not cash_sleeve or not accrual_sleeve:
        raise ValueError("cash and accrual sleeve mappings are required")
    sleeve_values[cash_sleeve] += cash_nav
    sleeve_values[accrual_sleeve] += accrual_nav
    account_scope_hash = _content_hash({
        "signed_account_truth_hash": _sha(signed_account_truth_path),
        "signed_stage1_completion_hash": _sha(signed_stage1_completion_path),
        "position_account_ids": position_account_ids,
        "owner_scope_confirmation_hash": _sha(account_scope_confirmation_path),
        "provider_scope_hash": _sha(provider_scope_path),
    })
    private_snapshot = {
        "schema_version": "1.0",
        "artifact": "stage3_private_account_exposure_snapshot",
        "owner_profile_id": owner_profile_id,
        "as_of_date": as_of_date,
        "policy_currency": "EUR",
        "account_scope_hash": account_scope_hash,
        "signed_account_truth_hash": _sha(signed_account_truth_path),
        "signed_stage1_completion_hash": _sha(signed_stage1_completion_path),
        "nav": nav,
        "cash_eur": cash_nav,
        "accruals_eur": accrual_nav,
        "positions": private_positions,
        "sleeve_values_eur": dict(sorted(sleeve_values.items())),
        "sector_values_eur": dict(sorted(sector_values.items())),
        "blockers": sorted(blockers),
        "enrichment_lineage": dict(enrichment_lineage),
        "controls": {
            "scenario_results_generated": False,
            "database_mutation_performed": False,
            "candidate_admission_authorized": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    private_snapshot["position_snapshot_hash"] = _content_hash(private_positions)
    private_snapshot["position_snapshot_id"] = f"ibkr-open-positions-{as_of_date}"
    private_snapshot["sleeve_taxonomy_hash"] = _content_hash(sleeve_config)
    public_summary = {
        "schema_version": "1.0",
        "artifact": "stage3_account_exposure_snapshot_preflight",
        "owner_profile_id": owner_profile_id,
        "as_of_date": as_of_date,
        "policy_currency": "EUR",
        "nav_reconciled": True,
        "enrichment_frozen": True,
        "mapping_complete": not blockers,
        "blocker_count": len(blockers),
        "blocker_categories": sorted({item.split(":", 1)[0] for item in blockers}),
        "controls": private_snapshot["controls"],
    }
    return {"private_snapshot": private_snapshot, "public_summary": public_summary}
