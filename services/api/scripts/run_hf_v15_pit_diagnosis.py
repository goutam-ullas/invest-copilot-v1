#!/usr/bin/env python3
"""Diagnose V2 PIT gaps with source-level context while withholding values."""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import bindparam, create_engine, text

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import iso_day, normalized_accession, sha256_bytes, values_close  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v15"
SOURCE = API_ROOT / ".fund-runtime" / "hf-research-v1" / "ziplime" / "data" / "data_bundle" / "sec_fundamentals_pit" / "1784818614" / "data.delta"
PUBLIC = ROOT / "docs" / "fund" / "hf-v15-pit-diagnosis-result-2026-08-18.json"
FIELD_CONCEPTS = {
    "revenue": {"Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"},
    "eps_diluted": {"EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"},
    "net_income": {"NetIncomeLoss", "ProfitLoss"},
    "total_assets": {"Assets"},
}
FIELD_UNITS = {"revenue": {"USD"}, "eps_diluted": {"USD/shares"}, "net_income": {"USD"}, "total_assets": {"USD"}}


def fiscal_focus(value: object) -> str | None:
    text_value = str(value or "").upper()
    if text_value.startswith("FY") or text_value.endswith("FY"):
        return "FY"
    # The challenger uses calendar-period labels such as 2009Q2. SEC `fp` is
    # issuer-fiscal focus and can legitimately be Q3 for that same end date.
    return None


def classify(expected, row: dict, field: str, exact: list[dict], accession: list[dict], period: list[dict]) -> str:
    allowed_units = FIELD_UNITS[field]
    value_matches = [item for item in exact if values_close(item["value"], expected)]
    if value_matches:
        dated = [item for item in value_matches if iso_day(item["filed"]) == iso_day(row["knowledge_date"])]
        units = [item for item in dated if item.get("unit") in allowed_units]
        forms = [item for item in units if item.get("form") == row.get("form")]
        focus = fiscal_focus(row.get("fiscal_period"))
        focused = [item for item in forms if focus and str(item.get("fp") or "").upper() == focus]
        if focused or (forms and focus is None):
            return "VALUE_DATE_UNIT_FORM_JOIN_MATCH_CONTEXT_UNVERIFIED"
        if forms:
            return "FISCAL_FOCUS_DIFFERENCE"
        if units:
            return "FORM_DIFFERENCE"
        if dated:
            return "UNIT_DIFFERENCE"
        return "FILED_DATE_DIFFERENCE"
    if exact:
        fps = {str(item.get("fp") or "") for item in exact}
        frames = {str(item.get("frame") or "") for item in exact}
        if len(exact) > 1 or len(fps) > 1 or len(frames) > 1:
            return "VALUE_DIFFERENCE_MULTIPLE_OWNED_CONTEXTS"
        focus = fiscal_focus(row.get("fiscal_period"))
        if focus and focus not in {str(exact[0].get("fp") or "").upper(), ""}:
            return "VALUE_DIFFERENCE_FISCAL_FOCUS"
        return "VALUE_DIFFERENCE_SINGLE_CONTEXT_UNRESOLVED"
    if accession:
        return "PERIOD_END_DIFFERENCE_WITHIN_ACCESSION"
    if period:
        return "ACCESSION_OR_AMENDMENT_DIFFERENCE_AT_PERIOD"
    return "OWNED_HISTORY_OR_ALIAS_GAP"


def main() -> None:
    import pyarrow.dataset as pads

    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    external = pads.dataset(SOURCE, format="parquet", partitioning="hive").to_table().to_pylist()
    symbols = sorted({str(row["entity_id"]).upper() for row in external})
    concepts = sorted({concept for values in FIELD_CONCEPTS.values() for concept in values})
    env = dotenv_values(API_ROOT.parent / ".env")
    url = env.get("NEON_CONN_STR") or env.get("DATABASE_URL")
    stmt = text("""
        SELECT symbol,concept,value,period_end,fy,fp,form,filed,accn,unit,frame,metadata_json
        FROM company_facts WHERE UPPER(symbol) IN :symbols AND concept IN :concepts
          AND filed IS NOT NULL
    """).bindparams(bindparam("symbols", expanding=True), bindparam("concepts", expanding=True))
    engine = create_engine(str(url), connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        owned = [dict(row) for row in connection.execute(stmt, {"symbols": symbols, "concepts": concepts}).mappings()]
    by_exact = defaultdict(list)
    by_accession = defaultdict(list)
    by_period = defaultdict(list)
    for item in owned:
        symbol = str(item["symbol"]).upper()
        accession = normalized_accession(item["accn"])
        period = iso_day(item["period_end"]) or ""
        by_exact[(symbol, accession, period, item["concept"])].append(item)
        by_accession[(symbol, accession, item["concept"])].append(item)
        by_period[(symbol, period, item["concept"])].append(item)
    counts = Counter()
    by_field = {field: Counter() for field in FIELD_CONCEPTS}
    by_year = {field: defaultdict(Counter) for field in FIELD_CONCEPTS}
    samples = []
    for row in external:
        symbol = str(row["entity_id"]).upper()
        accession = normalized_accession(row["accession_no"])
        period = iso_day(row["event_date"]) or ""
        for field, concepts_for_field in FIELD_CONCEPTS.items():
            expected = row.get(field)
            if expected is None:
                continue
            exact = [item for concept in concepts_for_field for item in by_exact.get((symbol, accession, period, concept), [])]
            accession_rows = [item for concept in concepts_for_field for item in by_accession.get((symbol, accession, concept), [])]
            period_rows = [item for concept in concepts_for_field for item in by_period.get((symbol, period, concept), [])]
            status = classify(expected, row, field, exact, accession_rows, period_rows)
            counts[status] += 1
            by_field[field][status] += 1
            year = (iso_day(row.get("knowledge_date")) or "UNKNOWN")[:4]
            by_year[field][year][status] += 1
            if status != "VALUE_DATE_UNIT_FORM_JOIN_MATCH_CONTEXT_UNVERIFIED" and len(samples) < 80:
                samples.append({
                    "symbol": symbol, "accession": accession, "period_end": period,
                    "knowledge_date": iso_day(row.get("knowledge_date")), "fiscal_period": row.get("fiscal_period"),
                    "form": row.get("form"), "field": field, "classification": status,
                    "exact_candidate_count": len(exact), "accession_candidate_count": len(accession_rows),
                    "period_candidate_count": len(period_rows),
                    "owned_contexts": sorted({f"{item.get('fp')}|{item.get('form')}|{item.get('unit')}|{item.get('frame')}" for item in exact})[:8],
                })
    created_at = datetime.now(timezone.utc).isoformat()
    private = {"artifact": "hf_v15_pit_diagnosis_private", "created_at": created_at, "samples_without_values": samples}
    private_raw = json.dumps(private, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    (PRIVATE / "pit-diagnosis-v1-private.json").write_bytes(private_raw)
    public = {
        "artifact": "hf_v15_pit_diagnosis_result", "created_at": created_at,
        "external_rows": len(external), "owned_candidate_rows": len(owned),
        "classification_counts": dict(sorted(counts.items())),
        "classification_by_field": {field: dict(sorted(values.items())) for field, values in by_field.items()},
        "classification_by_field_and_year": {field: {year: dict(sorted(values.items())) for year, values in sorted(years.items())} for field, years in by_year.items()},
        "sample_without_values": samples[:30], "private_detail_sha256": sha256_bytes(private_raw),
        "comparison_dimensions": ["entity", "accession", "period_end", "concept_alias", "value", "filed_date", "unit", "form", "fiscal_period", "owned_frame", "candidate_multiplicity"],
        "unavailable_from_challenger": ["duration_start", "dimensional_context", "amendment_chain"],
        "interpretation": "Classifications isolate join and context failure modes. A join match is not accounting-context-exact because the challenger omits duration and dimension identity. A value difference cannot be declared an owned-data defect without that context.",
        "authority": {"data_quality_reconciliation": True, "factor_validation": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    out = json.dumps(public, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    PUBLIC.write_bytes(out)
    print(json.dumps({"public_path": str(PUBLIC), "public_sha256": sha256_bytes(out), "classification_by_field": public["classification_by_field"]}, sort_keys=True))


if __name__ == "__main__":
    main()
