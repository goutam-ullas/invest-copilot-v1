"""Pure D6 forecast-ledger validation, resolution, and scoring kernels.

This module has no provider, database, scheduler, or portfolio route. Creating a
valid record in memory is not authority to issue or publish a forecast.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
from datetime import date, datetime, time, timezone
from typing import Any, Mapping, Sequence


FAMILY_VERSION = "d6-first-forecast-family:v1"
FORECAST_IDS = (
    "D6_GROWTH_LOWER_12M",
    "D6_INFLATION_HIGHER_12M",
    "D6_REAL_YIELD_HIGHER_12M",
)
EVENT_SERIES = {
    "D6_GROWTH_LOWER_12M": ("INDPRO",),
    "D6_INFLATION_HIGHER_12M": ("CPIAUCSL",),
    "D6_REAL_YIELD_HIGHER_12M": ("DGS10", "T10YIE"),
}
OUTCOME_ROLE_SERIES = {
    "D6_GROWTH_LOWER_12M": {
        "origin_level": "INDPRO", "target_level": "INDPRO",
    },
    "D6_INFLATION_HIGHER_12M": {
        "origin_level": "CPIAUCSL", "origin_lag_12m": "CPIAUCSL",
        "target_level": "CPIAUCSL", "target_lag_12m": "CPIAUCSL",
    },
    "D6_REAL_YIELD_HIGHER_12M": {
        "origin_dgs10": "DGS10", "origin_t10yie": "T10YIE",
        "target_dgs10": "DGS10", "target_t10yie": "T10YIE",
    },
}
EVENT_DESCRIPTIONS = {
    "D6_GROWTH_LOWER_12M": "target INDPRO level is strictly below origin INDPRO level",
    "D6_INFLATION_HIGHER_12M": "target trailing-12-month CPI inflation is strictly above origin",
    "D6_REAL_YIELD_HIGHER_12M": "target DGS10 minus T10YIE is strictly above origin",
}
OUTCOME_SOURCES = {
    forecast_id: {
        "provider": "ALFRED",
        "series_ids": list(series_ids),
        "vintage_semantics": "unique realtime interval containing fixed resolution cutoff",
    }
    for forecast_id, series_ids in EVENT_SERIES.items()
}
RESOLUTION_RULES = {
    "D6_GROWTH_LOWER_12M": "target_level < origin_level; equality=0",
    "D6_INFLATION_HIGHER_12M": (
        "target_level/target_lag_12m-1 > origin_level/origin_lag_12m-1; equality=0"
    ),
    "D6_REAL_YIELD_HIGHER_12M": (
        "target_dgs10-target_t10yie > origin_dgs10-origin_t10yie; equality=0"
    ),
}
CLIMATOLOGY_RULE = {
    "estimator": "matched_mask_expanding_jeffreys_binary",
    "formula": "(prior_positive_labels+0.5)/(prior_resolved_labels+1)",
    "minimum_prior_resolved": 60,
    "probability_clip": [0.01, 0.99],
}
SCORE_RULE = {
    "candidate_and_climatology_mask": "identical_sealed_and_resolved_records",
    "metrics": ["brier", "binary_log_loss"],
    "lower_is_better": True,
    "unresolved_score": None,
}
AUTHORITY = {
    "research_scoring": True,
    "ranking": False,
    "tactical_weights": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
ABSTENTION_CODES = {
    "INSUFFICIENT_60_MATCHED",
    "SOURCE_NOT_PIT_ADMITTED",
    "NO_UNIQUE_VINTAGE",
    "MISSING_OR_NONFINITE_VALUE",
    "MISSING_12M_LAG",
    "MONTHLY_ORIGIN_STALE",
    "DAILY_COMMON_DATE_STALE",
    "TARGET_NOT_PUBLISHED_BY_FIXED_CUTOFF",
    "NONPOSITIVE_RATIO_DENOMINATOR",
    "LINEAGE_OR_RULE_MISMATCH",
    "MISSED_ORIGIN_ISSUANCE",
    "UNSPECIFIED_CONTRACT_FAILURE",
}


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError("D6 timestamps must be explicitly UTC")
    return parsed.astimezone(timezone.utc)


def _utc_text(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("D6 timestamps must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _shift_month_end(origin: date, months: int) -> date:
    index = origin.year * 12 + origin.month - 1 + months
    return _month_end(index // 12, index % 12 + 1)


def timing_for_origin(origin: date) -> dict[str, str]:
    if origin != _month_end(origin.year, origin.month):
        raise ValueError("D6 origin must be a calendar month-end")
    cutoff = datetime.combine(origin, time(21, 0), timezone.utc)
    next_month = _shift_month_end(origin, 1).replace(day=1)
    horizon_start = datetime.combine(next_month, time.min, timezone.utc)
    horizon_end_date = _shift_month_end(origin, 12)
    horizon_end = datetime.combine(horizon_end_date, time(23, 59, 59), timezone.utc)
    resolution_date = _shift_month_end(horizon_end_date, 3)
    resolution = datetime.combine(resolution_date, time(23, 59, 59), timezone.utc)
    return {
        "information_cutoff": _utc_text(cutoff),
        "horizon_start": _utc_text(horizon_start),
        "horizon_end": _utc_text(horizon_end),
        "resolution_date": _utc_text(resolution),
    }


def _finite_probability(value: Any, field: str) -> float:
    probability = float(value)
    if not math.isfinite(probability) or not 0.01 <= probability <= 0.99:
        raise ValueError(f"{field} must be finite and in [0.01, 0.99]")
    return probability


def _valid_sha(value: Any, field: str) -> str:
    digest = str(value)
    if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
        raise ValueError(f"{field} is invalid")
    return digest


def resolved_prior_record_sha256(record: Mapping[str, Any]) -> str:
    unsigned = {key: value for key, value in record.items() if key != "resolved_record_sha256"}
    return hashlib.sha256(canonical_json_bytes(unsigned)).hexdigest()


def selected_outcome_row_sha256(record: Mapping[str, Any]) -> str:
    unsigned = {key: value for key, value in record.items() if key != "selected_row_sha256"}
    return hashlib.sha256(canonical_json_bytes(unsigned)).hexdigest()


def _validate_lineage(
    lineage: Sequence[Mapping[str, Any]], forecast_id: str, cutoff: datetime
) -> None:
    if not isinstance(lineage, list) or not lineage:
        raise ValueError("D6 evidence lineage must be a non-empty list")
    seen: set[tuple[str, str]] = set()
    for item in lineage:
        if set(item) != {"series_id", "published_at", "source_sha256", "role"}:
            raise ValueError("D6 evidence lineage schema differs")
        series_id = str(item["series_id"])
        if series_id not in EVENT_SERIES[forecast_id]:
            raise ValueError("D6 evidence lineage escaped the event series allowlist")
        published_at = _parse_utc(str(item["published_at"]))
        if published_at > cutoff:
            raise ValueError("D6 evidence was published after the information cutoff")
        _valid_sha(item["source_sha256"], "D6 evidence source hash")
        key = (series_id, str(item["role"]))
        if key in seen:
            raise ValueError("D6 evidence lineage contains a duplicate identity")
        seen.add(key)
    if {item["series_id"] for item in lineage} != set(EVENT_SERIES[forecast_id]):
        raise ValueError("D6 evidence lineage is missing a required event series")


def build_climatology_evidence(
    prior_records: Sequence[Mapping[str, Any]], *, forecast_id: str, origin: date,
    trusted_prior_hashes: Mapping[str, str] | None,
) -> dict[str, Any]:
    if forecast_id not in FORECAST_IDS or not isinstance(prior_records, (list, tuple)):
        raise ValueError("D6 climatology input differs")
    if not isinstance(trusted_prior_hashes, Mapping):
        raise ValueError("D6 prior-record trust root is missing")
    current_cutoff = _parse_utc(timing_for_origin(origin)["information_cutoff"])
    canonical: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in prior_records:
        if set(item) != {
            "record_id", "forecast_id", "origin", "resolution_date", "label",
            "source_availability_passed", "staleness_passed", "outcome_lineage_sha256",
            "resolved_record_sha256",
        }:
            raise ValueError("D6 matched-prior schema differs")
        record_id = str(item["record_id"])
        prior_origin = date.fromisoformat(str(item["origin"]))
        expected_resolution = timing_for_origin(prior_origin)["resolution_date"]
        resolved_hash = resolved_prior_record_sha256(item)
        if (
            not record_id
            or record_id in seen
            or item["forecast_id"] != forecast_id
            or prior_origin >= origin
            or item["resolution_date"] != expected_resolution
            or _parse_utc(str(item["resolution_date"])) > current_cutoff
            or type(item["label"]) is not int
            or item["label"] not in {0, 1}
            or item["source_availability_passed"] is not True
            or item["staleness_passed"] is not True
            or item["resolved_record_sha256"] != resolved_hash
            or trusted_prior_hashes.get(record_id) != resolved_hash
        ):
            raise ValueError("D6 matched-prior eligibility differs")
        _valid_sha(item["outcome_lineage_sha256"], "D6 prior outcome lineage hash")
        seen.add(record_id)
        canonical.append(dict(item))
    canonical.sort(key=lambda item: (item["origin"], item["record_id"]))
    if list(prior_records) != canonical:
        raise ValueError("D6 matched priors must be in canonical order")
    resolved = len(canonical)
    if resolved < 60:
        raise ValueError("D6 forecast has fewer than 60 matched resolved priors")
    positive = sum(item["label"] for item in canonical)
    probability = min(0.99, max(0.01, (positive + 0.5) / (resolved + 1)))
    return {
        "matched_prior_records": canonical,
        "prior_resolved_count": resolved,
        "prior_positive_count": positive,
        "matched_mask_sha256": hashlib.sha256(canonical_json_bytes(canonical)).hexdigest(),
        "climatology_probability": probability,
    }


def seal_record(
    record: Mapping[str, Any], *, trusted_prior_hashes: Mapping[str, str] | None
) -> dict[str, Any]:
    candidate = dict(record)
    candidate.pop("seal_sha256", None)
    validate_record(candidate, require_seal=False, trusted_prior_hashes=trusted_prior_hashes)
    candidate["seal_sha256"] = hashlib.sha256(canonical_json_bytes(candidate)).hexdigest()
    return candidate


def validate_record(
    record: Mapping[str, Any], *, require_seal: bool = True,
    trusted_prior_hashes: Mapping[str, str] | None,
) -> None:
    required = {
        "schema_version", "family_version", "record_id", "forecast_id", "forecast_type",
        "origin", "information_cutoff", "issued_at", "horizon_start", "horizon_end",
        "resolution_date", "point_probability", "climatology_probability",
        "climatology_evidence", "probability_provenance", "outcome_source",
        "resolution_rule", "states_or_event",
        "climatology_rule", "score_rule", "evidence_lineage", "status", "authority",
    }
    if require_seal:
        required.add("seal_sha256")
    if set(record) != required:
        raise ValueError("D6 forecast record schema differs")
    if record["schema_version"] != "1.0" or record["family_version"] != FAMILY_VERSION:
        raise ValueError("D6 forecast schema or family differs")
    forecast_id = str(record["forecast_id"])
    if forecast_id not in FORECAST_IDS or record["forecast_type"] != "binary":
        raise ValueError("D6 forecast identity or type differs")
    if not isinstance(record["record_id"], str) or not record["record_id"]:
        raise ValueError("D6 record_id is missing")
    origin = date.fromisoformat(str(record["origin"]))
    expected_timing = timing_for_origin(origin)
    for field, expected in expected_timing.items():
        if record[field] != expected:
            raise ValueError(f"D6 {field} differs from the frozen origin timing")
    cutoff = _parse_utc(str(record["information_cutoff"]))
    issued = _parse_utc(str(record["issued_at"]))
    horizon_start = _parse_utc(str(record["horizon_start"]))
    horizon_end = _parse_utc(str(record["horizon_end"]))
    resolution = _parse_utc(str(record["resolution_date"]))
    if not cutoff <= issued < horizon_start <= horizon_end <= resolution:
        raise ValueError("D6 forecast chronology differs")
    _finite_probability(record["point_probability"], "point_probability")
    stated_climatology = _finite_probability(
        record["climatology_probability"], "climatology_probability"
    )
    evidence = record["climatology_evidence"]
    if not isinstance(evidence, Mapping):
        raise ValueError("D6 climatology evidence differs")
    rebuilt = build_climatology_evidence(
        evidence.get("matched_prior_records", []), forecast_id=forecast_id, origin=origin,
        trusted_prior_hashes=trusted_prior_hashes,
    )
    if dict(evidence) != rebuilt or abs(stated_climatology - rebuilt["climatology_probability"]) > 1e-12:
        raise ValueError("D6 climatology evidence or probability differs")
    expected_provenance = {
        "method": "matched_mask_climatology_only",
        "base_climatology_probability": stated_climatology,
        "adjustment_probability_points": 0.0,
        "model_or_judgment_artifact_sha256": None,
    }
    if record["probability_provenance"] != expected_provenance:
        raise ValueError("D6 probability provenance differs")
    if abs(float(record["point_probability"]) - stated_climatology) > 1e-12:
        raise ValueError("D6 point probability lacks an admitted conditioning model")
    _validate_lineage(record["evidence_lineage"], forecast_id, cutoff)
    if record["outcome_source"] != OUTCOME_SOURCES[forecast_id]:
        raise ValueError("D6 outcome source differs")
    if record["resolution_rule"] != RESOLUTION_RULES[forecast_id]:
        raise ValueError("D6 resolution rule differs")
    if record["states_or_event"] != {
        "event": EVENT_DESCRIPTIONS[forecast_id], "complement": "event is false"
    }:
        raise ValueError("D6 event definition differs")
    if record["climatology_rule"] != CLIMATOLOGY_RULE or record["score_rule"] != SCORE_RULE:
        raise ValueError("D6 climatology or score rule differs")
    if record["status"] != "sealed_unresolved" or record["authority"] != AUTHORITY:
        raise ValueError("D6 status or authority differs")
    if require_seal:
        seal = str(record["seal_sha256"])
        unsigned = {key: value for key, value in record.items() if key != "seal_sha256"}
        expected = hashlib.sha256(canonical_json_bytes(unsigned)).hexdigest()
        if seal != expected:
            raise ValueError("D6 forecast seal differs")


def abstention_record(*, forecast_id: str, origin: date, code: str) -> dict[str, Any]:
    if forecast_id not in FORECAST_IDS or code not in ABSTENTION_CODES:
        raise ValueError("D6 abstention identity or code differs")
    return {
        "schema_version": "1.0",
        "family_version": FAMILY_VERSION,
        "forecast_id": forecast_id,
        "origin": origin.isoformat(),
        "status": "abstained",
        "abstention_code": code,
        "point_probability": None,
        "score": None,
        "authority": dict(AUTHORITY),
    }


def validate_abstention(record: Mapping[str, Any]) -> None:
    if set(record) != {
        "schema_version", "family_version", "forecast_id", "origin", "status",
        "abstention_code", "point_probability", "score", "authority",
    }:
        raise ValueError("D6 abstention record schema differs")
    if record["schema_version"] != "1.0" or record["family_version"] != FAMILY_VERSION:
        raise ValueError("D6 abstention schema or family differs")
    if record["forecast_id"] not in FORECAST_IDS:
        raise ValueError("D6 abstention forecast identity differs")
    timing_for_origin(date.fromisoformat(str(record["origin"])))
    if (
        record["status"] != "abstained"
        or record["abstention_code"] not in ABSTENTION_CODES
        or record["point_probability"] is not None
        or record["score"] is not None
        or record["authority"] != AUTHORITY
    ):
        raise ValueError("D6 abstention state or authority differs")


def validate_forecast_batch(
    records: Sequence[Mapping[str, Any]], *, trusted_prior_hashes: Mapping[str, str] | None
) -> dict[str, Any]:
    if not isinstance(records, (list, tuple)) or len(records) != len(FORECAST_IDS):
        raise ValueError("D6 batch must contain the complete forecast family")
    origins: set[str] = set()
    statuses: list[str] = []
    for expected_id, record in zip(FORECAST_IDS, records):
        if record.get("forecast_id") != expected_id:
            raise ValueError("D6 batch order differs from the frozen family")
        if record.get("status") == "sealed_unresolved":
            validate_record(record, trusted_prior_hashes=trusted_prior_hashes)
        elif record.get("status") == "abstained":
            validate_abstention(record)
        else:
            raise ValueError("D6 batch record status differs")
        origins.add(str(record["origin"]))
        statuses.append(str(record["status"]))
    if len(origins) != 1:
        raise ValueError("D6 batch mixes forecast origins")
    return {
        "family_version": FAMILY_VERSION,
        "origin": origins.pop(),
        "record_count": len(records),
        "statuses": statuses,
        "batch_sha256": hashlib.sha256(canonical_json_bytes(list(records))).hexdigest(),
        "portfolio_authority": False,
    }


def _finite_values(values: Mapping[str, Any], required: set[str]) -> dict[str, float]:
    if set(values) != required:
        raise ValueError("D6 outcome input schema differs")
    output = {key: float(value) for key, value in values.items()}
    if not all(math.isfinite(value) for value in output.values()):
        raise ValueError("D6 outcome inputs must be finite")
    return output


def resolve_binary_label(forecast_id: str, values: Mapping[str, Any]) -> int:
    if forecast_id == "D6_GROWTH_LOWER_12M":
        clean = _finite_values(values, {"origin_level", "target_level"})
        return int(clean["target_level"] < clean["origin_level"])
    if forecast_id == "D6_INFLATION_HIGHER_12M":
        clean = _finite_values(
            values, {"origin_level", "origin_lag_12m", "target_level", "target_lag_12m"}
        )
        if clean["origin_lag_12m"] <= 0 or clean["target_lag_12m"] <= 0:
            raise ValueError("D6 inflation ratio denominator must be positive")
        origin = clean["origin_level"] / clean["origin_lag_12m"] - 1.0
        target = clean["target_level"] / clean["target_lag_12m"] - 1.0
        return int(target > origin)
    if forecast_id == "D6_REAL_YIELD_HIGHER_12M":
        clean = _finite_values(
            values,
            {"origin_dgs10", "origin_t10yie", "target_dgs10", "target_t10yie"},
        )
        origin = clean["origin_dgs10"] - clean["origin_t10yie"]
        target = clean["target_dgs10"] - clean["target_t10yie"]
        return int(target > origin)
    raise ValueError("D6 forecast identity differs")


def score_binary(
    record: Mapping[str, Any], label: int, *, trusted_prior_hashes: Mapping[str, str] | None
) -> dict[str, Any]:
    validate_record(record, trusted_prior_hashes=trusted_prior_hashes)
    if label not in {0, 1}:
        raise ValueError("D6 binary label must be zero or one")
    point = float(record["point_probability"])
    climatology = float(record["climatology_probability"])

    def scores(probability: float) -> dict[str, float]:
        return {
            "brier": (probability - label) ** 2,
            "log_loss": -(label * math.log(probability) + (1 - label) * math.log(1 - probability)),
        }

    return {
        "record_id": record["record_id"],
        "forecast_id": record["forecast_id"],
        "origin": record["origin"],
        "label": label,
        "candidate": scores(point),
        "climatology": scores(climatology),
        "matched_mask_sha256": record["climatology_evidence"]["matched_mask_sha256"],
        "portfolio_authority": False,
    }


def resolve_and_score(
    record: Mapping[str, Any],
    *,
    outcome_lineage: Sequence[Mapping[str, Any]],
    resolved_at: str,
    trusted_prior_hashes: Mapping[str, str] | None,
    trusted_outcome_source_hashes: set[str] | frozenset[str] | None,
    trusted_outcome_row_hashes: Mapping[str, str] | None,
) -> dict[str, Any]:
    """Resolve supplied frozen-source values; never fetch or mutate a ledger."""
    validate_record(record, trusted_prior_hashes=trusted_prior_hashes)
    if not isinstance(trusted_outcome_source_hashes, (set, frozenset)):
        raise ValueError("D6 outcome-source trust root is missing")
    if not isinstance(trusted_outcome_row_hashes, Mapping):
        raise ValueError("D6 selected-outcome-row trust root is missing")
    resolved = _parse_utc(resolved_at)
    resolution = _parse_utc(str(record["resolution_date"]))
    if resolved < resolution:
        raise ValueError("D6 outcome cannot resolve before its fixed resolution date")
    if not isinstance(outcome_lineage, list) or not outcome_lineage:
        raise ValueError("D6 outcome lineage must be a non-empty list")
    forecast_id = str(record["forecast_id"])
    expected_roles = OUTCOME_ROLE_SERIES[forecast_id]
    actual_roles: dict[str, Mapping[str, Any]] = {}
    cutoff_date = resolution.date()
    for item in outcome_lineage:
        if set(item) != {
            "series_id", "role", "observation_date", "realtime_start", "realtime_end",
            "value", "source_sha256",
            "selection_rule",
            "selected_row_sha256",
            "forecast_record_id", "forecast_origin",
        }:
            raise ValueError("D6 outcome lineage schema differs")
        series_id = str(item["series_id"])
        role = str(item["role"])
        if (
            item["forecast_record_id"] != record["record_id"]
            or item["forecast_origin"] != record["origin"]
        ):
            raise ValueError("D6 selected outcome row forecast identity differs")
        if role in actual_roles or expected_roles.get(role) != series_id:
            raise ValueError("D6 outcome lineage differs from the frozen source roles")
        observation_date = date.fromisoformat(str(item["observation_date"]))
        realtime_start = date.fromisoformat(str(item["realtime_start"]))
        realtime_end = date.fromisoformat(str(item["realtime_end"]))
        if not realtime_start <= cutoff_date <= realtime_end:
            raise ValueError("D6 outcome row does not contain the fixed resolution cutoff")
        value = float(item["value"])
        if not math.isfinite(value):
            raise ValueError("D6 outcome row value must be finite")
        _valid_sha(item["source_sha256"], "D6 outcome source hash")
        if item["source_sha256"] not in trusted_outcome_source_hashes:
            raise ValueError("D6 outcome source is outside the trusted exact-hash set")
        if item["selection_rule"] != "latest_eligible_on_or_before_endpoint":
            raise ValueError("D6 outcome observation selection rule differs")
        selected_hash = selected_outcome_row_sha256(item)
        trust_key = f"{record['record_id']}|{role}"
        if (
            item["selected_row_sha256"] != selected_hash
            or trusted_outcome_row_hashes.get(trust_key) != selected_hash
        ):
            raise ValueError("D6 selected outcome row differs from its trusted exact hash")
        actual_roles[role] = {**dict(item), "_date": observation_date, "_value": value}
    if set(actual_roles) != set(expected_roles):
        raise ValueError("D6 outcome lineage differs from the frozen source roles")

    def month_number(value: date) -> int:
        return value.year * 12 + value.month

    origin_date = date.fromisoformat(str(record["origin"]))
    horizon_end_date = _parse_utc(str(record["horizon_end"])).date()
    if forecast_id in {"D6_GROWTH_LOWER_12M", "D6_INFLATION_HIGHER_12M"}:
        origin_obs = actual_roles["origin_level"]["_date"]
        target_obs = actual_roles["target_level"]["_date"]
        if origin_obs > origin_date or month_number(target_obs) - month_number(origin_obs) != 12:
            raise ValueError("D6 monthly origin or target observation date differs")
        if month_number(origin_date) - month_number(origin_obs) > 2:
            raise ValueError("D6 monthly origin observation is stale")
        if target_obs > horizon_end_date:
            raise ValueError("D6 target observation is after the horizon")
        if forecast_id == "D6_INFLATION_HIGHER_12M":
            if (
                month_number(origin_obs) - month_number(actual_roles["origin_lag_12m"]["_date"]) != 12
                or month_number(target_obs) - month_number(actual_roles["target_lag_12m"]["_date"]) != 12
            ):
                raise ValueError("D6 inflation lag observation date differs")
    else:
        origin_dates = {
            actual_roles["origin_dgs10"]["_date"], actual_roles["origin_t10yie"]["_date"]
        }
        target_dates = {
            actual_roles["target_dgs10"]["_date"], actual_roles["target_t10yie"]["_date"]
        }
        if (
            len(origin_dates) != 1 or len(target_dates) != 1
            or next(iter(origin_dates)) > origin_date
            or not origin_date < next(iter(target_dates)) <= horizon_end_date
            or (origin_date - next(iter(origin_dates))).days > 7
            or (horizon_end_date - next(iter(target_dates))).days > 7
        ):
            raise ValueError("D6 real-yield common observation dates differ")

    values = {role: item["_value"] for role, item in actual_roles.items()}
    label = resolve_binary_label(forecast_id, values)
    result = score_binary(record, label, trusted_prior_hashes=trusted_prior_hashes)
    canonical_lineage = [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for _, item in sorted(actual_roles.items())
    ]
    result.update({
        "resolved_at": _utc_text(resolved),
        "outcome_input_sha256": hashlib.sha256(canonical_json_bytes(dict(values))).hexdigest(),
        "outcome_lineage_sha256": hashlib.sha256(
            canonical_json_bytes(canonical_lineage)
        ).hexdigest(),
    })
    return result
