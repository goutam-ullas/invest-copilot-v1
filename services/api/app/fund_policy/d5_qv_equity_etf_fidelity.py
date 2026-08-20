"""Outcome-blind ETF holdings and US QV fidelity measurement."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from statistics import mean
from typing import Any, Mapping, Sequence

from app.fund_policy.d5_factor_satellite_f1_holdings import (
    _concentration, compare_with_core,
)


PRODUCTS = {
    "US_QUALITY": {
        "product_id": 285209, "isin": "IE00BD1F4L37", "ticker": "IUQA",
        "name": "iShares Edge MSCI USA Quality Factor UCITS ETF", "ter_percent": 0.20,
    },
    "US_VALUE": {
        "product_id": 285207, "isin": "IE00BD1F4M44", "ticker": "IUVL",
        "name": "iShares Edge MSCI USA Value Factor UCITS ETF", "ter_percent": 0.20,
    },
    "WORLD_QUALITY": {
        "product_id": 270054, "isin": "IE00BP3QZ601", "ticker": "IWQU",
        "name": "iShares Edge MSCI World Quality Factor UCITS ETF", "ter_percent": 0.25,
    },
    "WORLD_VALUE": {
        "product_id": 270048, "isin": "IE00BP3QZB59", "ticker": "IWVL",
        "name": "iShares Edge MSCI World Value Factor UCITS ETF", "ter_percent": 0.25,
    },
}
AUTHORITY = {
    "historical_outcome_access": False,
    "candidate_admission": False,
    "dose_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def parse_product(payload: Mapping[str, Any], expected: Mapping[str, Any]) -> dict[str, Any]:
    record = payload.get(str(expected["product_id"]))
    if not isinstance(record, Mapping):
        raise ValueError("product is absent from Dutch official screener")
    if (
        record.get("isin") != expected["isin"]
        or record.get("fundName") != expected["name"]
        or record.get("domicile") not in {"Ireland", "Ierland"}
        or float(record.get("ter", {}).get("r")) != expected["ter_percent"]
    ):
        raise ValueError("official product identity or terms differ")
    return {
        **dict(expected),
        "domicile": "Ireland",
        "inception_yyyymmdd": int(record["inceptionDate"]["r"]),
        "fund_assets_usd": float(record["totalNetAssets"]["r"]),
        "dutch_product_page": str(record["productPageUrl"]),
        "official_dutch_catalogue_presence": True,
    }


def parse_holdings(body: bytes, role: str, expected: Mapping[str, Any]) -> dict[str, Any]:
    try:
        payload = json.loads(body)
        points = payload["componentsByNameMap"]["holdings"]["containersByNameMap"]["all"]["dataPointsByNameMap"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("official holdings structure differs") from exc
    if payload.get("productId") != expected["product_id"] or payload.get("fundName") != expected["name"]:
        raise ValueError("official holdings identity differs")
    fields = {
        key: points[source]["value"] for key, source in {
            "ticker": "ticker", "isin": "isin", "name": "issueName",
            "weight_percent": "holdingPercent", "country": "countryOfRisk",
            "sector": "sectorName", "asset_class": "assetClass",
        }.items()
    }
    if len({len(value) for value in fields.values()}) != 1:
        raise ValueError("official holdings arrays differ")
    rows = []
    for index in range(len(fields["ticker"])):
        weight = fields["weight_percent"][index]
        if fields["asset_class"][index] == "Equity" and _finite(weight) and weight > 0:
            rows.append({key: fields[key][index] for key in fields if key != "asset_class"})
    raw_weight = sum(float(row["weight_percent"]) for row in rows)
    if not 95 <= raw_weight <= 105:
        raise ValueError("identified equity coverage differs")
    for row in rows:
        row["weight_percent"] = float(row["weight_percent"])
        row["normalized_weight_percent"] = row["weight_percent"] * 100 / raw_weight
    return {
        "source_id": role,
        "as_of": datetime.strptime(str(points["asOfDate"]["value"]), "%Y%m%d").date().isoformat(),
        "security_count": len(rows),
        "raw_identified_equity_weight_percent": raw_weight,
        "holdings": sorted(rows, key=lambda row: str(row["isin"])),
        "source_sha256": sha256_bytes(body),
    }


def _z(values: Mapping[str, float]) -> dict[str, float]:
    mu = mean(values.values())
    sd = math.sqrt(sum((value - mu) ** 2 for value in values.values()) / len(values))
    return {key: (value - mu) / sd for key, value in values.items()} if sd else {}


def score_qv_universe(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    components: dict[str, dict[str, dict[str, float]]] = {"value": {}, "quality": {}}
    for family, source in (("value", "value_components"), ("quality", "quality_components")):
        names = sorted({name for row in rows for name in (row.get(source) or {}) if _finite(row[source][name])})
        z_by_name = {
            name: _z({str(row["ticker"]): float(row[source][name]) for row in rows if _finite((row.get(source) or {}).get(name))})
            for name in names
        }
        for row in rows:
            ticker = str(row.get("ticker") or "")
            values = [scores[ticker] for scores in z_by_name.values() if ticker in scores]
            if ticker and len(values) >= 2:
                components[family][ticker] = {"score": mean(values)}
    common = set(components["value"]) & set(components["quality"])
    return {
        ticker: {
            "value_score": components["value"][ticker]["score"],
            "quality_score": components["quality"][ticker]["score"],
            "qv_score": 0.5 * components["value"][ticker]["score"] + 0.5 * components["quality"][ticker]["score"],
        }
        for ticker in common
    }


def _ticker_candidates(ticker: str) -> tuple[str, ...]:
    raw = ticker.strip().upper()
    return tuple(dict.fromkeys((raw, raw.replace("/", "."), raw.replace(" ", "."), raw.replace("-", "."))))


def factor_fidelity(snapshot: Mapping[str, Any], scores: Mapping[str, Mapping[str, float]]) -> dict[str, Any]:
    ranked = sorted(float(value["qv_score"]) for value in scores.values())
    threshold = ranked[(2 * len(ranked)) // 3]
    us_weight = mapped_weight = top_weight = 0.0
    weighted = {"qv_score": 0.0, "value_score": 0.0, "quality_score": 0.0}
    for row in snapshot["holdings"]:
        if row.get("country") != "United States":
            continue
        weight = float(row["normalized_weight_percent"])
        us_weight += weight
        match = next((scores[item] for item in _ticker_candidates(str(row.get("ticker") or "")) if item in scores), None)
        if match is None:
            continue
        mapped_weight += weight
        for key in weighted:
            weighted[key] += weight * float(match[key])
        if match["qv_score"] >= threshold:
            top_weight += weight
    if mapped_weight <= 0:
        raise ValueError("no US holdings map to the frozen QV universe")
    return {
        "us_weight_percent": us_weight,
        "mapped_us_weight_percent": mapped_weight,
        "unmapped_us_weight_percent": us_weight - mapped_weight,
        "weighted_scores_on_mapped_us_subset": {key: value / mapped_weight for key, value in weighted.items()},
        "mapped_us_weight_in_frozen_qv_top_tercile_percent": top_weight,
        "top_tercile_threshold": threshold,
        "score_units": "cross-sectional z-score using the frozen US QV components as of the holdings date",
    }


def detailed_concentration(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    result = _concentration(snapshot)
    rows = sorted(snapshot["holdings"], key=lambda row: float(row["normalized_weight_percent"]), reverse=True)
    result.update({
        "largest_holding": {
            "isin": str(rows[0]["isin"]), "ticker": str(rows[0].get("ticker") or ""),
            "name": str(rows[0]["name"]),
            "normalized_weight_percent": float(rows[0]["normalized_weight_percent"]),
        },
        "top_5_normalized_weight_percent": sum(float(row["normalized_weight_percent"]) for row in rows[:5]),
    })
    return result


def combine_snapshots(role: str, left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, Any]:
    combined: dict[str, dict[str, Any]] = {}
    for source in (left, right):
        for row in source["holdings"]:
            item = combined.setdefault(str(row["isin"]), {**row, "weight_percent": 0.0, "normalized_weight_percent": 0.0})
            item["weight_percent"] += 0.5 * float(row["normalized_weight_percent"])
            item["normalized_weight_percent"] = item["weight_percent"]
    return {
        "source_id": role, "as_of": left["as_of"], "security_count": len(combined),
        "raw_identified_equity_weight_percent": 100.0,
        "holdings": sorted(combined.values(), key=lambda row: str(row["isin"])),
    }


def build_result(
    products: Mapping[str, Mapping[str, Any]], snapshots: Mapping[str, Mapping[str, Any]],
    spyi: Mapping[str, Any], scores: Mapping[str, Mapping[str, float]], source_bindings: Mapping[str, Any],
) -> dict[str, Any]:
    if set(products) != set(PRODUCTS) or set(snapshots) != set(PRODUCTS):
        raise ValueError("exact product family differs")
    baskets = {
        "E2_WORLD_QV_EQUAL": combine_snapshots("E2_WORLD_QV_EQUAL", snapshots["WORLD_QUALITY"], snapshots["WORLD_VALUE"]),
        "E3_US_QV_EQUAL": combine_snapshots("E3_US_QV_EQUAL", snapshots["US_QUALITY"], snapshots["US_VALUE"]),
    }
    all_snapshots = {**snapshots, **baskets}
    measurements = {}
    for role, snapshot in all_snapshots.items():
        measurements[role] = {
            "concentration": detailed_concentration(snapshot),
            "versus_spyi": compare_with_core(spyi, snapshot),
            "us_qv_fidelity": factor_fidelity(snapshot, scores),
        }
    payload = {
        "schema_version": "1.0", "artifact": "d5_qv_equity_etf_holdings_fidelity",
        "as_of": "2026-08-18", "products": dict(products), "measurements": measurements,
        "score_universe_count": len(scores), "source_bindings": dict(source_bindings),
        "claim_boundary": "OUTCOME_BLIND_CURRENT_HOLDINGS_FIDELITY_NOT_EXPECTED_RETURN_OR_PRODUCT_ALPHA",
        "authority": AUTHORITY,
    }
    payload["content_sha256"] = sha256_bytes(canonical_bytes(payload))
    return payload
