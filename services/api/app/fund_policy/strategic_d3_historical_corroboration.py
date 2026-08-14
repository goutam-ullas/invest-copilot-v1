"""Descriptive historical corroboration for D3 execution research."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import statistics
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable


RECENT_SESSIONS = 252
ANNUALIZATION_SESSIONS = 252
REQUIRED_SERIES = {"ADJUSTED_LAST", "ASK", "BID"}
CSV_FIELDS = {"date", "open", "high", "low", "close", "volume"}
ACQUISITION_SUMMARY_REFERENCE = (
    "docs/fund/stage2-ibkr-market-data-acquisition-2026-08-05.json"
)
ACQUISITION_SUMMARY_SHA256 = (
    "69736d0365bf8ee8cd5b73cf8385a66c6be32dd36e420984a3132ceb4d81fa1a"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _quantile(values: list[float], probability: float) -> float:
    """Return the type-7 linear quantile used by the frozen report."""
    if not values or not 0 <= probability <= 1:
        raise ValueError("quantile input is invalid")
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return (
        ordered[lower] * (upper - position)
        + ordered[upper] * (position - lower)
    )


def _parse_date(raw: str) -> date:
    try:
        return datetime.strptime(raw, "%Y%m%d").date()
    except ValueError:
        raise ValueError("historical bar date must use YYYYMMDD") from None


def _safe_series_path(root: Path, reference: Any) -> Path:
    if not isinstance(reference, str) or not reference or Path(reference).name != reference:
        raise ValueError("historical series path must be a basename")
    path = (root / reference).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("historical series path is outside the private root")
    return path


def _series_identity(root: Path, raw: Any, series: str) -> tuple[dict[str, Any], Path]:
    if not isinstance(raw, dict):
        raise ValueError(f"{series} lineage is invalid")
    expected = {"path", "sha256", "row_count", "first_date", "last_date"}
    if set(raw) != expected:
        raise ValueError(f"{series} lineage schema is invalid")
    path = _safe_series_path(root, raw["path"])
    if _sha256(path) != raw["sha256"]:
        raise ValueError(f"{series} history hash mismatch")
    return raw, path


def _adjusted_rows(path: Path) -> list[tuple[date, float, float]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if set(reader.fieldnames or ()) != CSV_FIELDS:
            raise ValueError("adjusted history CSV schema is invalid")
        rows: list[tuple[date, float, float]] = []
        for raw in reader:
            day = _parse_date(str(raw["date"]))
            close = float(raw["close"])
            volume = float(raw["volume"])
            if (
                not math.isfinite(close)
                or close <= 0
                or not math.isfinite(volume)
                or volume < 0
            ):
                raise ValueError("adjusted history contains invalid close or volume")
            rows.append((day, close, volume))
    if len(rows) < RECENT_SESSIONS or rows != sorted(rows) or len({row[0] for row in rows}) != len(rows):
        raise ValueError("adjusted history must contain unique ordered dates and 252 rows")
    return rows


def _coverage_dates(path: Path) -> list[date]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if set(reader.fieldnames or ()) != CSV_FIELDS:
            raise ValueError("historical series CSV schema is invalid")
        dates = [_parse_date(str(raw["date"])) for raw in reader]
    if not dates or dates != sorted(dates) or len(set(dates)) != len(dates):
        raise ValueError("historical series must contain unique ordered dates")
    return dates


def _instrument_result(
    private_root: Path,
    instrument_id: str,
    *,
    expected_manifest_sha256: str,
    as_of_date: date,
) -> dict[str, Any]:
    manifest_path = (private_root / f"{instrument_id}-lineage.json").resolve()
    if not manifest_path.is_relative_to(private_root.resolve()) or not manifest_path.is_file():
        raise ValueError(f"missing historical lineage for {instrument_id}")
    if _sha256(manifest_path) != expected_manifest_sha256:
        raise ValueError(f"historical manifest hash mismatch for {instrument_id}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    instrument = manifest.get("instrument")
    series = manifest.get("series")
    controls = manifest.get("controls")
    if (
        not isinstance(instrument, dict)
        or instrument.get("instrument_id") != instrument_id
        or instrument.get("currency") != "EUR"
        or not isinstance(series, dict)
        or set(series) != REQUIRED_SERIES
        or not isinstance(controls, dict)
        or controls.get("orders_created") is not False
        or controls.get("trades_authorized") is not False
    ):
        raise ValueError(f"historical lineage is not eligible for {instrument_id}")

    identities: dict[str, Any] = {}
    adjusted_path: Path | None = None
    for name in sorted(REQUIRED_SERIES):
        identity, path = _series_identity(private_root, series[name], name)
        identities[name] = {
            "sha256": identity["sha256"],
            "row_count": identity["row_count"],
            "first_date": identity["first_date"],
            "last_date": identity["last_date"],
        }
        coverage_dates = _coverage_dates(path)
        if (
            len(coverage_dates) != identity["row_count"]
            or coverage_dates[0].strftime("%Y%m%d") != identity["first_date"]
            or coverage_dates[-1].strftime("%Y%m%d") != identity["last_date"]
        ):
            raise ValueError(f"{name} history does not match lineage coverage")
        if name == "ADJUSTED_LAST":
            adjusted_path = path
    if adjusted_path is None:
        raise ValueError("adjusted history is unavailable")
    rows = _adjusted_rows(adjusted_path)
    if rows[-1][0] > as_of_date:
        raise ValueError("historical series extends beyond the as-of date")
    adjusted_identity = series["ADJUSTED_LAST"]
    if (
        len(rows) != adjusted_identity["row_count"]
        or rows[0][0].strftime("%Y%m%d") != adjusted_identity["first_date"]
        or rows[-1][0].strftime("%Y%m%d") != adjusted_identity["last_date"]
    ):
        raise ValueError("adjusted history does not match lineage coverage")

    recent = rows[-RECENT_SESSIONS:]
    returns = [
        math.log(recent[index][1] / recent[index - 1][1])
        for index in range(1, len(recent))
    ]
    value_traded = [close * volume for _, close, volume in recent if volume > 0]
    if len(value_traded) < 60:
        raise ValueError("insufficient positive-volume sessions")
    calendar_gaps = [
        (rows[index][0] - rows[index - 1][0]).days
        for index in range(1, len(rows))
    ]
    return {
        "instrument_id": instrument_id,
        "symbol": instrument.get("symbol"),
        "currency": "EUR",
        "manifest_sha256": _sha256(manifest_path),
        "series": identities,
        "adjusted_last_coverage": {
            "row_count": len(rows),
            "first_date": rows[0][0].isoformat(),
            "last_date": rows[-1][0].isoformat(),
            "duplicate_dates": 0,
            "nonpositive_volume_rows": sum(volume <= 0 for _, _, volume in rows),
            "maximum_calendar_gap_days": max(calendar_gaps),
        },
        "recent_252_session_context": {
            "sessions": len(recent),
            "positive_volume_sessions": len(value_traded),
            "annualized_log_return_volatility_pct": round(
                statistics.stdev(returns) * math.sqrt(ANNUALIZATION_SESSIONS) * 100, 3
            ),
            "adjusted_close_volume_proxy_eur_p10": round(_quantile(value_traded, 0.1), 2),
            "adjusted_close_volume_proxy_eur_median": round(_quantile(value_traded, 0.5), 2),
            "adjusted_close_volume_proxy_eur_p90": round(_quantile(value_traded, 0.9), 2),
        },
    }


def build_historical_corroboration(
    repo_root: Path,
    private_root: Path,
    instrument_ids: Iterable[str],
    *,
    as_of_date: str,
) -> dict[str, Any]:
    """Authenticate retained IBKR histories and emit descriptive aggregates only."""
    try:
        parsed_as_of_date = date.fromisoformat(as_of_date)
    except ValueError:
        raise ValueError("as-of date must use YYYY-MM-DD") from None
    ids = tuple(instrument_ids)
    if (
        not ids
        or len(set(ids)) != len(ids)
        or any(not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", item) for item in ids)
    ):
        raise ValueError("instrument IDs must be unique and nonempty")
    acquisition_path = (repo_root.resolve() / ACQUISITION_SUMMARY_REFERENCE).resolve()
    if (
        not acquisition_path.is_relative_to(repo_root.resolve())
        or not acquisition_path.is_file()
        or _sha256(acquisition_path) != ACQUISITION_SUMMARY_SHA256
    ):
        raise ValueError("trusted acquisition summary hash mismatch")
    acquisition = json.loads(acquisition_path.read_text(encoding="utf-8"))
    acquisition_rows = acquisition.get("instruments")
    if not isinstance(acquisition_rows, list):
        raise ValueError("trusted acquisition summary schema is invalid")
    expected_manifests = {
        str(item.get("instrument_id")): str(item.get("manifest_sha256"))
        for item in acquisition_rows
        if isinstance(item, dict)
    }
    if any(item not in expected_manifests for item in ids):
        raise ValueError("instrument is absent from trusted acquisition summary")
    results = [
        _instrument_result(
            private_root.resolve(),
            item,
            expected_manifest_sha256=expected_manifests[item],
            as_of_date=parsed_as_of_date,
        )
        for item in ids
    ]
    return {
        "schema_version": "1.0",
        "artifact": "strategic_d3_historical_corroboration",
        "as_of_date": as_of_date,
        "trusted_acquisition_summary": {
            "reference": ACQUISITION_SUMMARY_REFERENCE,
            "sha256": ACQUISITION_SUMMARY_SHA256,
        },
        "methodology": {
            "recent_sessions": RECENT_SESSIONS,
            "return_convention": "daily_log_return_on_ibkr_adjusted_last_close",
            "volatility": "sample_standard_deviation_times_sqrt_252",
            "activity_proxy": (
                "adjusted_last_close_times_reported_volume_in_listing_eur; "
                "not_actual_exchange_turnover"
            ),
            "quantile": "type_7_linear_interpolation",
            "daily_bid_ask_use": "coverage_identity_only_not_contemporaneous_spread",
            "exchange_calendar_missing_session_classification": "unavailable",
        },
        "instruments": results,
        "controls": {
            "descriptive_only": True,
            "may_exclude_or_reclassify_live_observations": False,
            "may_change_evidence_thresholds": False,
            "may_satisfy_live_gate": False,
            "candidate_admission_granted": False,
            "automatic_portfolio_use": False,
            "allocation_authorized": False,
            "deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
