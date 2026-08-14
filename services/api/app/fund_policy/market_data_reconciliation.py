"""Reconcile private broker history to issuer candidates and profile quoted spreads."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


METHODOLOGY_VERSION = "ibkr_issuer_diagnostics_v1.2"
_SAFE_ID = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def safe_child(root: Path, name: str) -> Path:
    """Return a direct child only; configurable identities may not escape owner storage."""
    if not name or Path(name).name != name or not _SAFE_ID.fullmatch(name):
        raise ValueError("private-data path component is unsafe")
    root = root.resolve()
    child = (root / name).resolve()
    if child.parent != root:
        raise ValueError("private-data path escapes its owner boundary")
    return child


def safe_subdirectory(root: Path, name: str) -> Path:
    """Reject symlinked or escaping fixed private-data subdirectories."""
    if Path(name).name != name:
        raise ValueError("private subdirectory name is unsafe")
    root = root.resolve()
    candidate = root / name
    if candidate.is_symlink() or candidate.resolve().parent != root:
        raise ValueError("private subdirectory escapes owner storage")
    return candidate


def _lineage_file(market_root: Path, recorded_name: str) -> Path:
    if Path(recorded_name).name != recorded_name or not recorded_name.endswith(".csv"):
        raise ValueError("lineage series path is unsafe")
    path = (market_root.resolve() / recorded_name).resolve()
    if path.parent != market_root.resolve():
        raise ValueError("lineage series path escapes market-data storage")
    return path


def ten_year_history_met(first: str, last: str, rows: int) -> bool:
    """Apply the declared ten-calendar-year coverage rule with endpoint tolerance."""
    first_date = datetime.strptime(first, "%Y%m%d").date()
    last_date = datetime.strptime(last, "%Y%m%d").date()
    try:
        ten_year_anchor = last_date.replace(year=last_date.year - 10)
    except ValueError:
        ten_year_anchor = last_date.replace(year=last_date.year - 10, day=28)
    return first_date <= ten_year_anchor + timedelta(days=10) and rows >= 2400


def instrument_governance(
    *, sleeve: str, history_met: bool, managed_futures_decision_record_bound: bool,
    managed_futures_evidence_chain_current: bool,
) -> dict[str, Any]:
    is_managed_futures = sleeve == "managed_futures"
    return {
        "disposition": (
            "paper_only_zero_deployable_weight"
            if is_managed_futures
            else "diagnostic_only_reconciliation_gate_open"
        ),
        "managed_futures_decision_record_bound": (
            managed_futures_decision_record_bound if is_managed_futures else False
        ),
        "managed_futures_evidence_chain_current": (
            managed_futures_evidence_chain_current if is_managed_futures else None
        ),
        "governance_basis": (
            "owner_paper_only_decision_and_current_evidence_chain"
            if is_managed_futures and managed_futures_evidence_chain_current
            else "conservative_zero_weight_pending_owner_evidence_refresh"
            if is_managed_futures
            else "diagnostic_only_no_admission"
        ),
        "minimum_ten_year_instrument_history_met": history_met,
        "candidate_admission_granted": False,
        "deployable_weight": 0 if is_managed_futures else None,
    }


def _parse_date(value: str) -> date:
    value = value.strip()
    return datetime.strptime(value, "%Y%m%d").date() if len(value) == 8 else date.fromisoformat(value)


def _levels(rows: Iterable[Mapping[str, Any]], value_key: str) -> dict[date, float]:
    result: dict[date, float] = {}
    for row in rows:
        observed = _parse_date(str(row.get("date") or ""))
        value = float(row.get(value_key))
        if observed in result or not math.isfinite(value) or value <= 0:
            raise ValueError("series must contain unique dates and positive finite levels")
        result[observed] = value
    if not result:
        raise ValueError("series is empty")
    return result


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


def _correlation(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 3:
        return None
    left_mean = statistics.fmean(left)
    right_mean = statistics.fmean(right)
    covariance = sum((x - left_mean) * (y - right_mean) for x, y in zip(left, right))
    left_ss = sum((x - left_mean) ** 2 for x in left)
    right_ss = sum((y - right_mean) ** 2 for y in right)
    if left_ss == 0 or right_ss == 0:
        return None
    return covariance / math.sqrt(left_ss * right_ss)


def validate_private_inputs(
    market_root: Path,
    issuer_root: Path | None,
    *,
    instrument_id: str,
    expected_instrument: Mapping[str, Any],
    acquisition_instrument: Mapping[str, Any],
    issuer_preflight_sha256: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Fail closed unless private files match their recorded hashes and identity."""
    safe_child(market_root, instrument_id)
    market_lineage_path = market_root / f"{instrument_id}-lineage.json"
    market_lineage = json.loads(market_lineage_path.read_text(encoding="utf-8"))
    instrument = market_lineage.get("instrument") or {}
    identity_keys = (
        "instrument_id", "sleeve", "isin", "con_id", "symbol", "local_symbol",
        "security_type", "exchange", "primary_exchange", "trading_class", "currency",
    )
    if {key: instrument.get(key) for key in identity_keys} != {
        key: expected_instrument.get(key) for key in identity_keys
    }:
        raise ValueError("IBKR lineage identity mismatch")
    if _sha256(market_lineage_path) != acquisition_instrument.get("manifest_sha256"):
        raise ValueError("IBKR lineage is not bound to reviewed acquisition evidence")
    for name in ("ADJUSTED_LAST", "BID", "ASK"):
        item = (market_lineage.get("series") or {}).get(name) or {}
        path = _lineage_file(market_root, str(item.get("path") or ""))
        acquisition_series = acquisition_instrument.get(name) or {}
        if (
            not path.is_file()
            or _sha256(path) != item.get("sha256")
            or item.get("sha256") != acquisition_series.get("sha256")
        ):
            raise ValueError(f"IBKR {name} history hash mismatch")

    if issuer_root is None:
        return market_lineage, None
    issuer_lineage_path = issuer_root / f"{instrument_id}-policy-lineage.json"
    issuer_lineage = json.loads(issuer_lineage_path.read_text(encoding="utf-8"))
    issuer_path = issuer_root / f"{instrument_id}-policy-eur.csv"
    if (
        issuer_lineage.get("instrument_id") != instrument_id
        or issuer_lineage.get("policy_currency") != "EUR"
        or _sha256(issuer_path) != issuer_lineage.get("normalized_sha256")
        or issuer_lineage.get("normalized_sha256") != issuer_preflight_sha256
    ):
        raise ValueError("issuer policy-currency history lineage mismatch")
    return market_lineage, issuer_lineage


def reconcile_returns(
    issuer_rows: Iterable[Mapping[str, Any]],
    ibkr_rows: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Compare returns over identical common-date intervals, not incomparable levels."""
    issuer = _levels(issuer_rows, "value")
    ibkr = _levels(ibkr_rows, "close")
    common_dates = sorted(set(issuer) & set(ibkr))
    details: list[dict[str, str]] = []
    issuer_returns: list[float] = []
    ibkr_returns: list[float] = []
    for prior, current in zip(common_dates, common_dates[1:]):
        issuer_return = issuer[current] / issuer[prior] - 1.0
        ibkr_return = ibkr[current] / ibkr[prior] - 1.0
        residual = ibkr_return - issuer_return
        issuer_returns.append(issuer_return)
        ibkr_returns.append(ibkr_return)
        details.append({
            "prior_date": prior.isoformat(),
            "date": current.isoformat(),
            "issuer_return": f"{issuer_return:.12g}",
            "ibkr_return": f"{ibkr_return:.12g}",
            "residual_bps": f"{residual * 10_000:.12g}",
        })
    if not details:
        raise ValueError("issuer and IBKR histories do not have enough common dates")
    residual_bps = [
        (ibkr_return - issuer_return) * 10_000
        for issuer_return, ibkr_return in zip(issuer_returns, ibkr_returns)
    ]
    absolute_residuals = [abs(value) for value in residual_bps]
    elapsed_years = max((common_dates[-1] - common_dates[0]).days / 365.25, 1 / 365.25)
    relative_growth = (
        (ibkr[common_dates[-1]] / ibkr[common_dates[0]])
        / (issuer[common_dates[-1]] / issuer[common_dates[0]])
    )
    annualized_relative_drift = relative_growth ** (1 / elapsed_years) - 1
    issuer_volatility = statistics.pstdev(issuer_returns) * math.sqrt(252)
    same_date_correlation = _correlation(issuer_returns, ibkr_returns)
    horizon_diagnostics = {}
    for label, interval_count in (("one_common_interval", 1), ("five_common_intervals", 5), ("twenty_one_common_intervals", 21)):
        if len(common_dates) <= interval_count:
            horizon_diagnostics[label] = {
                "interval_count": 0, "return_correlation": None,
                "median_absolute_residual_bps": None, "p95_absolute_residual_bps": None,
            }
            continue
        endpoints = list(range(interval_count, len(common_dates), interval_count))
        horizon_issuer = [
            issuer[common_dates[index]] / issuer[common_dates[index - interval_count]] - 1
            for index in endpoints
        ]
        horizon_ibkr = [
            ibkr[common_dates[index]] / ibkr[common_dates[index - interval_count]] - 1
            for index in endpoints
        ]
        horizon_residuals = [
            abs(right - left) * 10_000 for left, right in zip(horizon_issuer, horizon_ibkr)
        ]
        horizon_diagnostics[label] = {
            "interval_count": len(horizon_issuer),
            "return_correlation": _correlation(horizon_issuer, horizon_ibkr),
            "median_absolute_residual_bps": statistics.median(horizon_residuals),
            "p95_absolute_residual_bps": _percentile(horizon_residuals, 0.95),
        }
    calendar_gaps = [
        (current - prior).days for prior, current in zip(common_dates, common_dates[1:])
    ]
    return ({
        "common_level_observations": len(common_dates),
        "common_return_intervals": len(details),
        "first_common_date": common_dates[0].isoformat(),
        "last_common_date": common_dates[-1].isoformat(),
        "issuer_annualized_volatility": issuer_volatility,
        "same_interval_return_correlation": same_date_correlation,
        "horizon_diagnostics": horizon_diagnostics,
        "common_date_calendar_gap_days": {
            "median": statistics.median(calendar_gaps), "max": max(calendar_gaps),
        },
        "mean_residual_bps": statistics.fmean(residual_bps),
        "rmse_residual_bps": math.sqrt(statistics.fmean(value * value for value in residual_bps)),
        "median_absolute_residual_bps": statistics.median(absolute_residuals),
        "p95_absolute_residual_bps": _percentile(absolute_residuals, 0.95),
        "max_absolute_residual_bps": max(absolute_residuals),
        "annualized_relative_drift": annualized_relative_drift,
        "comparison_basis": "close_to_close_returns_over_identical_common_date_intervals",
        "timestamp_alignment_verified": False,
        "governance_status": "descriptive_diagnostic_only_no_reconciliation_threshold_preregistered",
    }, details)


def asynchronous_quote_bar_diagnostics(
    bid_rows: Iterable[Mapping[str, Any]],
    ask_rows: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    bids = _levels(bid_rows, "close")
    asks = _levels(ask_rows, "close")
    details: list[dict[str, str]] = []
    negative_gaps = 0
    for observed in sorted(set(bids) & set(asks)):
        bid, ask = bids[observed], asks[observed]
        if ask < bid:
            negative_gaps += 1
        midpoint = (bid + ask) / 2
        signed_gap_bps = (ask - bid) / midpoint * 10_000
        details.append({
            "date": observed.isoformat(), "bid_close": f"{bid:.12g}",
            "ask_close": f"{ask:.12g}", "midpoint": f"{midpoint:.12g}",
            "signed_asynchronous_bar_close_gap_bps": f"{signed_gap_bps:.12g}",
        })
    if not details:
        raise ValueError("no valid paired historical bid and ask bars")
    absolute_gaps = [abs(float(row["signed_asynchronous_bar_close_gap_bps"])) for row in details]
    recent = absolute_gaps[-min(252, len(absolute_gaps)):]
    return ({
        "paired_quote_observations": len(details),
        "first_date": details[0]["date"],
        "last_date": details[-1]["date"],
        "negative_signed_gap_observations_retained": negative_gaps,
        "unmatched_bid_dates": len(set(bids) - set(asks)),
        "unmatched_ask_dates": len(set(asks) - set(bids)),
        "full_history_absolute_gap": {
            "median_bps": statistics.median(absolute_gaps), "p90_bps": _percentile(absolute_gaps, 0.90),
            "p95_bps": _percentile(absolute_gaps, 0.95), "max_bps": max(absolute_gaps),
        },
        "recent_up_to_252_observations": {
            "observation_count": len(recent), "median_bps": statistics.median(recent),
            "p90_bps": _percentile(recent, 0.90), "p95_bps": _percentile(recent, 0.95),
            "max_bps": max(recent),
        },
        "interpretation": "asynchronous daily bid-bar and ask-bar closes; invalid as quoted spread, transaction-cost, depth, market-impact, or capacity evidence",
        "execution_gate_eligible": False,
    }, details)


def write_private_diagnostics(
    output_root: Path,
    *,
    instrument_id: str,
    reconciliation: Mapping[str, Any] | None,
    reconciliation_rows: list[dict[str, str]],
    quote_bar_proxy: Mapping[str, Any],
    quote_bar_rows: list[dict[str, str]],
    input_hashes: Mapping[str, str],
    governance: Mapping[str, Any],
) -> dict[str, Any]:
    if output_root.is_symlink():
        raise ValueError("private output directory may not be a symlink")
    output_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(output_root, 0o700)
    safe_child(output_root, instrument_id)
    outputs: dict[str, dict[str, Any]] = {}
    legacy_path = output_root / f"{instrument_id}-spread.csv"
    quarantine_root = safe_subdirectory(output_root, "superseded-invalid-quote-spread")
    quarantine_path = quarantine_root / legacy_path.name
    if legacy_path.exists():
        if legacy_path.is_symlink():
            raise ValueError("legacy spread output may not be a symlink")
        quarantine_root.mkdir(mode=0o700, exist_ok=True)
        os.chmod(quarantine_root, 0o700)
        os.replace(legacy_path, quarantine_path)
        os.chmod(quarantine_path, 0o600)
    for label, rows in (("reconciliation", reconciliation_rows), ("quote-bar-proxy", quote_bar_rows)):
        if not rows:
            continue
        path = output_root / f"{instrument_id}-{label}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=tuple(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        os.chmod(path, 0o600)
        outputs[label] = {"path": path.name, "row_count": len(rows), "sha256": _sha256(path)}
    manifest = {
        "schema_version": "1.0", "artifact": "private_ibkr_issuer_reconciliation",
        "methodology_version": METHODOLOGY_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "instrument_id": instrument_id, "input_hashes": dict(input_hashes),
        "governance": dict(governance),
        "reconciliation": reconciliation, "asynchronous_quote_bar_close_proxy": quote_bar_proxy,
        "private_detail_outputs": outputs,
        "superseded_invalid_spread_output": {
            "quarantined": quarantine_path.is_file(),
            "path": str(quarantine_path.relative_to(output_root)) if quarantine_path.is_file() else None,
            "eligible_for_consumption": False,
        },
        "controls": {
            "contains_raw_private_rows": False, "contains_derived_private_statistics": True,
            "canonical_database_mutation_performed": False,
            "candidate_admission_granted": False, "orders_created": False,
            "trades_authorized": False, "capital_deployment_authorized": False,
        },
    }
    path = output_root / f"{instrument_id}-lineage.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    return manifest
