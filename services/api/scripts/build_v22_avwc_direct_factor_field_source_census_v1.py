"""Build the V22 AVWC direct factor-field source census."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

from pypdf import PdfReader


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_avwc_direct_factor_field_source_census as policy  # noqa: E402


AS_OF_DATE = "2026-08-20"
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-avwc-direct-factor-field-source-census-v1-2026-08-20.md"

INPUTS = {
    "candidate_origination_slate_v1": {
        "path": DOCS_ROOT / "v22-candidate-origination-slate-v1-2026-08-19.json",
        "role": "confirms AVWC/SPYI is the process-generated candidate-slate rank 3 research item",
    },
    "selected_research_artifacts_v1": {
        "path": DOCS_ROOT / "v22-first-slate-selected-research-artifacts-v1-2026-08-19.json",
        "role": "confirms selected ranks 2-4 remain research-only with no capital authority",
    },
    "source_expansion_register_v1": {
        "path": DOCS_ROOT
        / "mechanism-atlas/v22-layer1-l1d7-source-expansion-register-v1-2026-08-19.json",
        "role": "confirms AVWC direct factor fidelity remains an issuer/vendor field gap",
    },
    "avwc_spyi_fidelity_refresh_v1": {
        "path": DOCS_ROOT / "v22-avwc-spyi-fidelity-refresh-result-v1-2026-08-19.json",
        "role": "hash-bound source package for AVWC holdings, AVWC product/fact sheet and SPYI control holdings",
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
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _source_records(refresh: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    records = refresh.get("sources")
    if not isinstance(records, list):
        raise ValueError("AVWC/SPYI refresh sources must be a list")
    by_id: dict[str, Mapping[str, Any]] = {}
    for record in records:
        if not isinstance(record, Mapping) or not isinstance(record.get("source_id"), str):
            raise ValueError("AVWC/SPYI refresh source record is malformed")
        by_id[record["source_id"]] = record
    missing = policy.REQUIRED_SOURCE_DOCUMENTS - set(by_id)
    if missing:
        raise ValueError(f"AVWC/SPYI refresh source records missing: {sorted(missing)}")
    return by_id


def _source_path(record: Mapping[str, Any]) -> Path:
    path_value = record.get("private_path")
    if not isinstance(path_value, str) or not path_value:
        raise ValueError(f"{record.get('source_id')} private_path missing")
    path = Path(path_value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{record.get('source_id')} private_path unsafe")
    actual = REPO_ROOT / path
    if _sha256(actual) != record.get("sha256"):
        raise ValueError(f"{record.get('source_id')} source hash mismatch")
    return actual


def _text_from_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _fact_sheet_characteristics(record: Mapping[str, Any]) -> list[dict[str, str]]:
    text = _text_from_pdf(_source_path(record))
    as_of_match = re.search(r"Marketing Communication as of ([0-9]{2}/[0-9]{2}/[0-9]{4})", text)
    as_of = as_of_match.group(1) if as_of_match else "source_date_not_extracted"
    metrics = [
        (
            "wtd_avg_market_cap",
            r"Wtd Avg Market Cap\s+\$([0-9.]+B)\s+\$([0-9.]+B)",
        ),
        (
            "weighted_average_book_market",
            r"Weighted Average Book/Market\s+([0-9.]+x)\s+([0-9.]+x)",
        ),
        (
            "weighted_average_profits_book",
            r"Weighted Average Profits/Book\s+([0-9.]+x)\s+([0-9.]+x)",
        ),
        (
            "number_of_holdings",
            r"Number of Holdings\s+([0-9,]+)\s+([0-9,]+)",
        ),
    ]
    rows: list[dict[str, str]] = []
    for metric, pattern in metrics:
        match = re.search(pattern, text)
        if match is None:
            continue
        rows.append(
            {
                "metric": metric,
                "fund_value": match.group(1),
                "benchmark_value": match.group(2),
                "as_of": as_of,
                "source_id": "avwc_official_fact_sheet",
                "admitted_use": (
                    "portfolio-level mandate and tilt corroboration for research "
                    "triage only"
                ),
                "not_admitted_as": (
                    "security-level country, sector, valuation, profitability or "
                    "company-size attribution"
                ),
            }
        )
    if len(rows) < 3:
        raise ValueError("expected AVWC fact sheet portfolio characteristics absent")
    return rows


def _holdings_observation(record: Mapping[str, Any]) -> dict[str, Any]:
    text = _source_path(record).read_text(encoding="utf-8", errors="ignore")
    first_record_match = re.search(r"\{name:\".*?\}", text)
    first_record = first_record_match.group(0) if first_record_match else ""
    embedded_record_count = len(re.findall(r"\{name:\"", text))
    null_country_sector_count = text.count("sector:null,country:null")
    observed_fields = [
        "company",
        "ticker",
        "cusip",
        "isin",
        "sedol",
        "shares_or_principal_notional_amount",
        "market_value_usd",
        "weight_percent",
    ]
    if "sector:null,country:null" in first_record:
        observed_fields.extend(["sector_explicit_null", "country_explicit_null"])
    return {
        "embedded_record_count": embedded_record_count,
        "null_country_sector_count": null_country_sector_count,
        "observed_fields": observed_fields,
    }


def _source_document(
    *,
    record: Mapping[str, Any],
    source_kind: str,
    review_result: str,
    observed_fields: list[str],
    direct_factor_fields: bool,
    direct_country_sector_fields: bool,
    limitations: list[str],
) -> dict[str, Any]:
    return {
        "source_id": record["source_id"],
        "source_kind": source_kind,
        "source_url": record["url"],
        "source_hash": record["sha256"],
        "source_private_path": record["private_path"],
        "review_result": review_result,
        "observed_fields": observed_fields,
        "direct_security_level_factor_fields_found": direct_factor_fields,
        "direct_security_level_country_sector_fields_found": direct_country_sector_fields,
        "limitations": limitations,
    }


def _field(
    *,
    field_group: str,
    required_for: str,
    needed_grain: str,
    current_status: str,
    direct: bool,
    sources: list[str],
    inference: bool,
    use: str,
    blocker: bool,
) -> dict[str, Any]:
    return {
        "field_group": field_group,
        "required_for": required_for,
        "needed_grain": needed_grain,
        "current_status": current_status,
        "direct_avwc_field_available": direct,
        "direct_public_source_ids": sources,
        "inference_allowed_currently": inference,
        "admitted_current_use": use,
        "blocker_if_absent": blocker,
    }


def _required_field_census() -> list[dict[str, Any]]:
    return [
        _field(
            field_group="security_identity_and_weight",
            required_for="holdings identity, concentration and overlap measurement",
            needed_grain="AVWC security holding",
            current_status="DIRECT_PUBLIC_SECURITY_FIELDS_AVAILABLE",
            direct=True,
            sources=["avwc_official_total_holdings"],
            inference=False,
            use="direct holdings overlap and concentration research",
            blocker=False,
        ),
        _field(
            field_group="country",
            required_for="geographic factor-fidelity, withholding/tax review and portfolio utility",
            needed_grain="AVWC security holding",
            current_status="EXPLICIT_NULL_IN_PUBLIC_HOLDINGS_FEED",
            direct=False,
            sources=[],
            inference=True,
            use="partial overlap inference against SPYI only; not a full AVWC country report",
            blocker=True,
        ),
        _field(
            field_group="sector_or_industry",
            required_for="sector tilt, concentration and mechanism-fidelity review",
            needed_grain="AVWC security holding",
            current_status="EXPLICIT_NULL_IN_PUBLIC_HOLDINGS_FEED",
            direct=False,
            sources=[],
            inference=True,
            use="partial overlap inference against SPYI only; not a full AVWC sector report",
            blocker=True,
        ),
        _field(
            field_group="valuation",
            required_for="direct value-tilt measurement and SPYI-relative fidelity",
            needed_grain="AVWC security holding or licensed point-in-time security master",
            current_status="ABSENT_FROM_SECURITY_HOLDINGS_FEED_PORTFOLIO_LEVEL_ONLY",
            direct=False,
            sources=[],
            inference=False,
            use="portfolio-level fact-sheet book/market only as corroboration",
            blocker=True,
        ),
        _field(
            field_group="profitability_or_quality",
            required_for="direct profitability/quality tilt measurement and SPYI-relative fidelity",
            needed_grain="AVWC security holding or licensed point-in-time security master",
            current_status="ABSENT_FROM_SECURITY_HOLDINGS_FEED_PORTFOLIO_LEVEL_ONLY",
            direct=False,
            sources=[],
            inference=False,
            use="portfolio-level fact-sheet profits/book only as corroboration",
            blocker=True,
        ),
        _field(
            field_group="size_or_company_market_cap",
            required_for="size exposure and market-cap control",
            needed_grain="company/security market capitalization",
            current_status="MARKET_VALUE_ONLY_NO_COMPANY_MARKET_CAP_FIELD",
            direct=False,
            sources=[],
            inference=False,
            use="fund holding market value can support weight checks only",
            blocker=True,
        ),
        _field(
            field_group="benchmark_control_comparability",
            required_for="SPYI-relative country/sector and factor attribution",
            needed_grain="same-date control security fields",
            current_status="CONTROL_FIELDS_AVAILABLE_ONLY_BY_OVERLAP_INFERENCE",
            direct=False,
            sources=["spyi_official_full_holdings"],
            inference=True,
            use="partial control-side labels for overlapping ISINs only",
            blocker=True,
        ),
        _field(
            field_group="source_date_and_lineage",
            required_for="hash-bound source evidence and future refresh comparability",
            needed_grain="source document and parsed field",
            current_status="HASH_BOUND_SOURCE_LINEAGE_AVAILABLE",
            direct=True,
            sources=[
                "avwc_official_total_holdings",
                "avwc_official_product_page",
                "avwc_official_fact_sheet",
                "spyi_official_full_holdings",
            ],
            inference=False,
            use="source-bound field availability and refresh control",
            blocker=False,
        ),
    ]


def _source_candidate_routes() -> list[dict[str, Any]]:
    return [
        {
            "route_id": "avwc_public_holdings_feed_monitor",
            "provider": "Avantis Investors",
            "source_url": "https://www.avantisinvestors.com/ucitsetf/total-holdings/840303451307042/?type=ucitsetf",
            "access_class": "issuer_public_current_feed",
            "expected_grain": "daily or current security holding",
            "fields_sought": [
                "country",
                "sector",
                "industry",
                "security valuation",
                "security profitability",
                "company market capitalization",
            ],
            "current_handling": (
                "current public feed is useful for identity and weights, but "
                "country/sector are explicit nulls and factor fields are absent"
            ),
            "owner_decision_required": False,
        },
        {
            "route_id": "avwc_issuer_enriched_holdings_request",
            "provider": "Avantis Investors",
            "source_url": "https://www.avantisinvestors.com/ucitsetf/avantis-global-equity-ucits-etf/",
            "access_class": "issuer_request",
            "expected_grain": "security holding or portfolio attribution file",
            "fields_sought": [
                "country",
                "sector",
                "industry",
                "book-to-market or equivalent value score",
                "profits-to-book or equivalent profitability score",
                "company market capitalization",
            ],
            "current_handling": (
                "prepare request; do not send or accept terms without owner approval"
            ),
            "owner_decision_required": True,
        },
        {
            "route_id": "avwc_fact_sheet_portfolio_characteristics",
            "provider": "Avantis Investors",
            "source_url": "https://res.avantisinvestors.com/docs/avantis-global-equity-ucits-etf-fact-sheet.pdf",
            "access_class": "issuer_public_current_feed",
            "expected_grain": "monthly portfolio-level characteristic",
            "fields_sought": [
                "weighted average market cap",
                "weighted average book/market",
                "weighted average profits/book",
                "portfolio sector allocation",
            ],
            "current_handling": (
                "admit only as portfolio-level corroboration; it cannot replace "
                "security-level attribution"
            ),
            "owner_decision_required": False,
        },
        {
            "route_id": "licensed_security_master_factor_fields",
            "provider": "MSCI, FactSet, Bloomberg, Refinitiv, Morningstar or equivalent",
            "source_url": "https://www.msci.com/indexes/factor-indexes/msci-factor-indexes",
            "access_class": "paid_or_specialist_vendor",
            "expected_grain": "security-date or issuer-date country, sector, value, profitability and size fields",
            "fields_sought": [
                "country",
                "sector",
                "industry",
                "book-to-market",
                "earnings yield",
                "profits-to-book",
                "return on equity",
                "market capitalization",
            ],
            "current_handling": (
                "owner data-budget and license decision required before any purchase "
                "or licensed use"
            ),
            "owner_decision_required": True,
        },
        {
            "route_id": "spyi_control_overlap_only",
            "provider": "State Street Global Advisors",
            "source_url": "https://www.ssga.com/library-content/products/fund-data/etfs/emea/holdings-daily-emea-en-spyi-gy.xlsx",
            "access_class": "control_holdings_feed",
            "expected_grain": "control ETF security holding",
            "fields_sought": ["country", "sector"],
            "current_handling": (
                "may classify overlapping AVWC ISINs for research only; cannot fill "
                "non-overlapping AVWC records"
            ),
            "owner_decision_required": False,
        },
    ]


def build_artifact() -> dict[str, Any]:
    refresh = _load_json(INPUTS["avwc_spyi_fidelity_refresh_v1"]["path"])
    sources = _source_records(refresh)
    holdings_observation = _holdings_observation(sources["avwc_official_total_holdings"])
    characteristics = _fact_sheet_characteristics(sources["avwc_official_fact_sheet"])
    field_census = _required_field_census()
    routes = _source_candidate_routes()

    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "candidate_id": "slate-v1-avwc-spyi-qv-fidelity",
        "registry_idea_id": "v22-avwc-spyi-challenger",
        "l1d7_gap_id": "l1d7_avwc_direct_factor_fidelity",
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            key: _file_reference(value["path"], value["role"])
            for key, value in INPUTS.items()
        },
        "source_role_boundary": (
            "This artifact classifies field availability from already hash-bound "
            "public AVWC/SPYI documents. It performs no new network acquisition, "
            "does not license or request data, and does not turn portfolio-level "
            "or overlap-inferred evidence into direct security-level factor fidelity."
        ),
        "source_documents_reviewed": [
            _source_document(
                record=sources["avwc_official_total_holdings"],
                source_kind="issuer_public_holdings_feed",
                review_result=(
                    "identity_weight_fields_available_country_sector_explicit_null_factor_fields_absent"
                ),
                observed_fields=holdings_observation["observed_fields"],
                direct_factor_fields=False,
                direct_country_sector_fields=False,
                limitations=[
                    (
                        f"{holdings_observation['null_country_sector_count']} embedded "
                        "holding records carry sector:null,country:null"
                    ),
                    "valuation, profitability and company market-cap fields are absent from holding records",
                    "visible table exposes identity, shares/notional, market value and weight only",
                ],
            ),
            _source_document(
                record=sources["avwc_official_product_page"],
                source_kind="issuer_public_product_page",
                review_result="mandate_identity_available_security_factor_fields_absent",
                observed_fields=[
                    "fund name",
                    "ISIN",
                    "NAV as-of",
                    "investment approach text",
                    "resources links",
                ],
                direct_factor_fields=False,
                direct_country_sector_fields=False,
                limitations=[
                    "product page supports mandate and document routing",
                    "product page does not expose holding-level country, sector, valuation or profitability fields",
                ],
            ),
            _source_document(
                record=sources["avwc_official_fact_sheet"],
                source_kind="issuer_public_fact_sheet",
                review_result="portfolio_level_characteristics_available_security_fields_absent",
                observed_fields=[
                    "wtd_avg_market_cap",
                    "weighted_average_book_market",
                    "weighted_average_profits_book",
                    "number_of_holdings",
                    "fund_vs_benchmark_sector_allocation",
                ],
                direct_factor_fields=False,
                direct_country_sector_fields=False,
                limitations=[
                    "portfolio-level characteristics cannot identify which securities create the tilt",
                    "monthly fact sheet cannot replace holding-by-holding country, sector, valuation or profitability data",
                ],
            ),
            _source_document(
                record=sources["spyi_official_full_holdings"],
                source_kind="control_holdings_feed",
                review_result="control_country_sector_fields_available_overlap_inference_only",
                observed_fields=[
                    "isin",
                    "security_name",
                    "weight",
                    "country",
                    "sector",
                ],
                direct_factor_fields=False,
                direct_country_sector_fields=False,
                limitations=[
                    "SPYI labels are control-side fields, not direct AVWC fields",
                    "only overlapping ISINs can inherit labels for partial research attribution",
                ],
            ),
        ],
        "required_field_census": field_census,
        "portfolio_level_characteristics": characteristics,
        "source_candidate_routes": routes,
        "owner_decision_queue": [
            {
                "decision_id": "owner-decision-avwc-direct-factor-data",
                "decision_needed": (
                    "whether to contact Avantis for enriched holdings/attribution "
                    "or approve a licensed security-factor data route"
                ),
                "why_owner_needed": (
                    "issuer contact, terms acceptance or vendor data may carry "
                    "cost, licensing or relationship implications"
                ),
                "default_without_approval": (
                    "keep AVWC/SPYI at forward and fidelity research only; no "
                    "portfolio utility, pilot package or capital authority"
                ),
                "candidate_routes": [
                    "avwc_issuer_enriched_holdings_request",
                    "licensed_security_master_factor_fields",
                ],
            }
        ],
        "aggregate_results": {
            "source_document_count": len(policy.REQUIRED_SOURCE_DOCUMENTS),
            "required_field_group_count": len(policy.REQUIRED_FIELD_GROUPS),
            "direct_identity_weight_available": True,
            "direct_avwc_country_available": False,
            "direct_avwc_sector_available": False,
            "direct_security_valuation_available": False,
            "direct_security_profitability_available": False,
            "direct_security_size_available": False,
            "portfolio_level_characteristics_available": True,
            "overlap_inference_available_for_research_only": True,
            "owner_decision_required": True,
            "ready_for_portfolio_utility": False,
            "ready_for_learning_pilot_review": False,
            "capital_authority_present": False,
            "overall_status": "DIRECT_FIELD_CENSUS_DONE_NEXT_ISSUER_OR_VENDOR_DECISION",
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "official_avwc_holdings_hash_verified": True,
            "holdings_feed_null_country_sector_recorded": (
                holdings_observation["null_country_sector_count"] > 0
            ),
            "portfolio_level_not_misclassified_as_security_level": True,
            "overlap_inference_kept_research_only": True,
            "owner_purchase_authority_absent": True,
            "no_network_acquisition_performed": True,
            "no_return_analysis_performed": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Prepare an owner decision on Avantis issuer contact versus licensed security-factor data.",
            "If owner approves issuer contact, request direct AVWC country, sector, valuation, profitability and company market-cap fields or an attribution file.",
            "If owner approves a vendor route, produce a separate licensed-data source-role and budget decision packet before acquisition.",
            "Keep AVWC/SPYI F3 forward evidence accruing, but do not prepare portfolio utility or pilot review until direct fields, guardrails and owner pilot budget exist.",
        ],
    }
    issues = policy.validate_avwc_direct_factor_field_source_census(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    aggregate = payload["aggregate_results"]
    lines = [
        "# V22 AVWC Direct Factor-Field Source Census V1",
        "",
        f"**As of:** {payload['as_of_date']}",
        f"**Status:** `{payload['status']}`",
        "",
        "## Result",
        "",
        "Rank 3 AVWC/SPYI remains research-only. Direct AVWC identity and weight fields are available, and portfolio-level factor characteristics are available in the fact sheet, but direct security-level country, sector, valuation, profitability and company-size fields remain unresolved.",
        "",
        "## Field Census",
        "",
        "| Field group | Direct AVWC field? | Status | Current use |",
        "|---|---:|---|---|",
    ]
    for row in payload["required_field_census"]:
        lines.append(
            "| {field} | {direct} | `{status}` | {use} |".format(
                field=row["field_group"],
                direct="yes" if row["direct_avwc_field_available"] else "no",
                status=row["current_status"],
                use=row["admitted_current_use"],
            )
        )

    lines.extend(["", "## Portfolio-Level Characteristics", ""])
    for item in payload["portfolio_level_characteristics"]:
        lines.append(
            "- `{metric}`: AVWC {fund}; benchmark {benchmark}; as of {as_of}. Not admitted as {not_as}.".format(
                metric=item["metric"],
                fund=item["fund_value"],
                benchmark=item["benchmark_value"],
                as_of=item["as_of"],
                not_as=item["not_admitted_as"],
            )
        )

    lines.extend(["", "## Aggregate", ""])
    lines.extend(
        [
            f"- Direct identity/weight available: `{aggregate['direct_identity_weight_available']}`",
            f"- Direct AVWC country available: `{aggregate['direct_avwc_country_available']}`",
            f"- Direct AVWC sector available: `{aggregate['direct_avwc_sector_available']}`",
            f"- Direct security-level valuation available: `{aggregate['direct_security_valuation_available']}`",
            f"- Direct security-level profitability available: `{aggregate['direct_security_profitability_available']}`",
            f"- Portfolio utility ready: `{aggregate['ready_for_portfolio_utility']}`",
            f"- Learning-pilot review ready: `{aggregate['ready_for_learning_pilot_review']}`",
            f"- Capital authority present: `{aggregate['capital_authority_present']}`",
        ]
    )

    lines.extend(["", "## Owner Decision Queue", ""])
    for item in payload["owner_decision_queue"]:
        lines.append(
            f"- `{item['decision_id']}`: {item['decision_needed']} Default: {item['default_without_approval']}."
        )

    lines.extend(["", "## Next Actions", ""])
    lines.extend(f"- {action}" for action in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    issues = policy.validate_avwc_direct_factor_field_source_census_file(OUTPUT_JSON)
    if issues:
        for issue in issues:
            print(f"ERROR: {issue}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            policy.summarize_avwc_direct_factor_field_source_census(OUTPUT_JSON),
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
