"""Bounded source-feasibility diagnostics for a selected-market QV panel."""

from __future__ import annotations

import collections
import hashlib
import json
from typing import Any, Mapping


EUROPE_COUNTRIES = ("NL", "FR", "GB", "DE")
FIELD_PATTERNS = {
    "revenue": ("ifrs-full:Revenue", "ifrs-full:RevenueFromContractsWithCustomers"),
    "gross_profit": ("ifrs-full:GrossProfit",),
    "assets": ("ifrs-full:Assets",),
    "equity": ("ifrs-full:Equity", "ifrs-full:EquityAttributableToOwnersOfParent"),
    "profit": ("ifrs-full:ProfitLoss", "ifrs-full:ProfitLossAttributableToOwnersOfParent"),
    "operating_cash_flow": ("ifrs-full:CashFlowsFromUsedInOperatingActivities",),
    "capex": (
        "ifrs-full:PurchaseOfPropertyPlantAndEquipment",
        "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ),
    "cash": ("ifrs-full:CashAndCashEquivalents",),
    "shares": (
        "ifrs-full:NumberOfSharesIssued",
        "ifrs-full:WeightedAverageNumberOfSharesOutstanding",
    ),
}
AUTHORITY = {
    "research_only": True,
    "source_feasibility_only": True,
    "historical_backtest": False,
    "candidate_admission": False,
    "dose_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii") + b"\n"


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def summarize_filing_index(country: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    if country not in EUROPE_COUNTRIES or not isinstance(payload, Mapping):
        raise ValueError("country or filing-index payload differs")
    meta, data = payload.get("meta"), payload.get("data")
    if not isinstance(meta, Mapping) or not isinstance(data, list):
        raise ValueError("filing-index schema differs")
    count = meta.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("filing-index count differs")
    if count == 0:
        if data:
            raise ValueError("empty filing-index count has data")
        return {"country": country, "filing_count": 0, "latest": None}
    if len(data) != 1 or not isinstance(data[0], Mapping):
        raise ValueError("bounded filing-index sample differs")
    attributes = data[0].get("attributes")
    required = {
        "sha256", "json_url", "warning_count", "error_count", "inconsistency_count",
        "country", "fxo_id", "processed", "period_end",
    }
    if not isinstance(attributes, Mapping) or not required.issubset(attributes):
        raise ValueError("filing metadata differs")
    if attributes["country"] != country or not str(attributes["json_url"]).startswith("/"):
        raise ValueError("filing country or URL differs")
    return {
        "country": country,
        "filing_count": count,
        "latest": {key: attributes[key] for key in sorted(required)},
    }


def summarize_xbrl_json(country: str, payload: Mapping[str, Any], raw: bytes) -> dict[str, Any]:
    if country not in EUROPE_COUNTRIES or not isinstance(payload, Mapping):
        raise ValueError("country or XBRL payload differs")
    facts = payload.get("facts")
    if not isinstance(facts, Mapping) or not facts:
        raise ValueError("XBRL facts are absent")
    concepts = []
    for fact in facts.values():
        if not isinstance(fact, Mapping) or not isinstance(fact.get("dimensions"), Mapping):
            raise ValueError("XBRL fact schema differs")
        concept = fact["dimensions"].get("concept")
        if isinstance(concept, str) and concept:
            concepts.append(concept)
    if not concepts:
        raise ValueError("XBRL concepts are absent")
    unique = set(concepts)
    prefixes = collections.Counter(concept.split(":", 1)[0] for concept in concepts)
    field_presence = {
        field: any(candidate in unique for candidate in candidates)
        for field, candidates in FIELD_PATTERNS.items()
    }
    return {
        "country": country,
        "bytes": len(raw),
        "sha256": sha256_bytes(raw),
        "fact_count": len(facts),
        "unique_concept_count": len(unique),
        "ifrs_fact_count": prefixes.get("ifrs-full", 0),
        "extension_fact_count": len(concepts) - prefixes.get("ifrs-full", 0),
        "field_presence": field_presence,
        "economic_values_retained": False,
    }


def summarize_edinet_probe(http_status: int, payload: Mapping[str, Any]) -> dict[str, Any]:
    if http_status != 200 or not isinstance(payload, Mapping):
        raise ValueError("EDINET transport differs")
    status = payload.get("StatusCode")
    if status == 401:
        return {
            "transport_http_status": 200,
            "application_status": 401,
            "status": "SUBSCRIPTION_KEY_REQUIRED",
            "economic_values_accessed": False,
        }
    raise ValueError("unexpected unauthenticated EDINET response")
