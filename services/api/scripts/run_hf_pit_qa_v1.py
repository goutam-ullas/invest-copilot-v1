#!/usr/bin/env python3
"""Reconcile the pinned ZipLime PIT sample against owner-controlled Neon facts."""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.dataset as pads
from dotenv import dotenv_values
from huggingface_hub import snapshot_download
from sqlalchemy import bindparam, create_engine, text

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import content_sanity, iso_day, normalized_accession, sha256_bytes, values_close  # noqa: E402


REVISION = "4fc44fb1b8041bc8bfc73947eb6c11aa4d82dcec"
PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v1" / "ziplime"
FIELD_CONCEPTS = {
    "revenue": {"Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"},
    "eps_diluted": {"EarningsPerShareDiluted"},
    "net_income": {"NetIncomeLoss", "ProfitLoss"},
    "total_assets": {"Assets"},
}
FIELD_UNITS = {"revenue": {"USD"}, "eps_diluted": {"USD/shares"}, "net_income": {"USD"}, "total_assets": {"USD"}}


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    snapshot = Path(snapshot_download(
        "ZipLime/sec-fundamentals-pit", repo_type="dataset", revision=REVISION,
        local_dir=PRIVATE, allow_patterns=["data/data_bundle/**/*.parquet", "manifest.json", "README.md"],
    ))
    parquet_root = snapshot / "data" / "data_bundle" / "sec_fundamentals_pit" / "1784818614" / "data.delta"
    table = pads.dataset(parquet_root, format="parquet", partitioning="hive").to_table()
    external = table.to_pylist()
    symbols = sorted({str(row["entity_id"]).upper() for row in external})

    env = dotenv_values(API_ROOT.parent / ".env")
    database_url = env.get("NEON_CONN_STR") or env.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("owned Neon connection unavailable")
    concepts = sorted({c for values in FIELD_CONCEPTS.values() for c in values})
    stmt = text(
        "SELECT symbol, concept, value, period_end, filed, accn, unit, form FROM company_facts "
        "WHERE UPPER(symbol) IN :symbols AND concept IN :concepts AND filed IS NOT NULL"
    ).bindparams(bindparam("symbols", expanding=True), bindparam("concepts", expanding=True))
    engine = create_engine(str(database_url), connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        owned = connection.execute(stmt, {"symbols": symbols, "concepts": concepts}).mappings().all()

    by_key: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in owned:
        key = (str(row["symbol"]).upper(), normalized_accession(row["accn"]), iso_day(row["period_end"]) or "")
        by_key[key].append(dict(row))

    counts = Counter()
    field_counts = {field: Counter() for field in FIELD_CONCEPTS}
    field_year_counts: dict[str, dict[str, Counter]] = {field: defaultdict(Counter) for field in FIELD_CONCEPTS}
    difference_symbols = Counter()
    mismatches = []
    for row in external:
        key = (str(row["entity_id"]).upper(), normalized_accession(row["accession_no"]), iso_day(row["event_date"]) or "")
        candidates = by_key.get(key, [])
        for field, allowed in FIELD_CONCEPTS.items():
            expected = row.get(field)
            if expected is None:
                continue
            relevant = [item for item in candidates if item["concept"] in allowed]
            if not relevant:
                status = "OWNED_ACCESSION_PERIOD_OR_ALIAS_GAP"
            elif any(values_close(item["value"], expected) for item in relevant):
                matching = [item for item in relevant if values_close(item["value"], expected)]
                date_matches = [item for item in matching if iso_day(item["filed"]) == iso_day(row["knowledge_date"])]
                unit_matches = [item for item in date_matches if item.get("unit") in FIELD_UNITS[field]]
                form_matches = [item for item in unit_matches if item.get("form") == row.get("form")]
                if form_matches:
                    status = "PARTIAL_VALUE_FILED_DATE_UNIT_FORM_MATCH"
                elif unit_matches:
                    status = "FORM_DIFFERENCE"
                elif date_matches:
                    status = "UNIT_DIFFERENCE"
                else:
                    status = "FILED_DATE_DIFFERENCE"
            else:
                status = "VALUE_DIFFERENCE_CONTEXT_UNRESOLVED"
            counts[status] += 1
            field_counts[field][status] += 1
            filed_year = (iso_day(row.get("knowledge_date")) or "UNKNOWN")[:4]
            field_year_counts[field][filed_year][status] += 1
            if status == "VALUE_DIFFERENCE_CONTEXT_UNRESOLVED":
                difference_symbols[key[0]] += 1
            if status != "PARTIAL_VALUE_FILED_DATE_UNIT_FORM_MATCH" and len(mismatches) < 30:
                mismatches.append({"symbol": key[0], "accession": key[1], "period_end": key[2], "field": field, "status": status})

    sanity = content_sanity(external, numeric_fields=list(FIELD_CONCEPTS), date_fields=["event_date", "knowledge_date"])
    sanity["first"] = {k: str(v) if k.endswith("date") else v for k, v in sanity["first"].items() if k not in FIELD_CONCEPTS or v is not None}
    sanity["last"] = {k: str(v) if k.endswith("date") else v for k, v in sanity["last"].items() if k not in FIELD_CONCEPTS or v is not None}
    public = {
        "artifact": "hf_pit_qa_v2_result", "generated_at": datetime.now(timezone.utc).isoformat(),
        "predecessor_disposition": "V1_MATCH_LABEL_WITHDRAWN_BECAUSE_DURATION_DIMENSIONS_AND_FISCAL_CONTEXT_WERE_NOT_COMPARED",
        "source": {"repo": "ZipLime/sec-fundamentals-pit", "revision": REVISION, "license": "cc0-1.0"},
        "external_rows": len(external), "external_symbols": len(symbols), "owned_candidate_rows": len(owned),
        "content_sanity": sanity, "classification_counts": dict(sorted(counts.items())),
        "classification_by_field": {
            field: {**dict(sorted(values.items())), "total": sum(values.values()), "partial_match_rate": values.get("PARTIAL_VALUE_FILED_DATE_UNIT_FORM_MATCH", 0) / sum(values.values())}
            for field, values in field_counts.items()
        },
        "classification_by_field_and_filing_year": {
            field: {year: dict(sorted(values.items())) for year, values in sorted(years.items())}
            for field, years in field_year_counts.items()
        },
        "value_difference_context_unresolved_symbols": dict(sorted(difference_symbols.items())),
        "mismatch_sample_without_values": mismatches,
        "comparison_dimensions": ["entity", "accession", "period_end", "concept_alias", "value", "filed_date", "unit", "form"],
        "not_compared": ["duration_start", "dimensional_context", "fiscal_year_focus", "amendment_semantics"],
        "interpretation": "Partial agreement validates value/date/unit/form plumbing only. It is not full PIT or accounting-context validation; unresolved differences require source-level classification before any affected factor claim.",
        "authority": {"data_quality_reconciliation": True, "factor_validation": False, "strategy_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-pit-qa-v2-result-2026-08-17.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "counts": dict(counts)}, sort_keys=True))


if __name__ == "__main__":
    main()
