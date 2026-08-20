"""Build the V22 UCITS contract and return-source binding receipt."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_equity_architecture_ucits_binding as binding_policy  # noqa: E402


AS_OF_DATE = "2026-08-19"
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = (
    DOCS_ROOT
    / "v22-equity-architecture-ibkr-contract-and-return-source-binding-v1-2026-08-19.json"
)
OUTPUT_MD = (
    DOCS_ROOT
    / "v22-equity-architecture-ibkr-contract-and-return-source-binding-v1-2026-08-19.md"
)

INPUTS = {
    "candidate_origination_slate_v1": {
        "path": DOCS_ROOT / "v22-candidate-origination-slate-v1-2026-08-19.json",
        "role": "confirms the candidate was process-generated and ranked second",
    },
    "source_expansion_register_v1": {
        "path": DOCS_ROOT
        / "mechanism-atlas/v22-layer1-l1d7-source-expansion-register-v1-2026-08-19.json",
        "role": "confirms this package closes the rank 1 L1D7 UCITS source gap only as a design/prep artifact",
    },
    "selected_research_artifacts_v1": {
        "path": DOCS_ROOT / "v22-first-slate-selected-research-artifacts-v1-2026-08-19.json",
        "role": "confirms ranks 2-4 are research-only with no capital authority",
    },
    "ucits_census_result_v1": {
        "path": DOCS_ROOT / "v22-equity-architecture-ucits-census-result-v1-2026-08-19.json",
        "role": "source of exact UCITS product identity, listing, launch and data-fitness state",
    },
}

RETURN_SOURCE_CANDIDATES = {
    "us_large_cap": [
        {
            "source_id": "sxr8_ishares_product_page_download_area",
            "provider": "BlackRock iShares",
            "source_url": "https://www.ishares.com/uk/individual/en/products/253743",
            "access_class": "issuer_public_web_page",
            "expected_grain": "official NAV, NAV total-return, performance/literature downloads and share-class metadata",
            "role": "candidate official SXR8 NAV/total-return route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
        {
            "source_id": "sxr8_deutsche_boerse_listing_page",
            "provider": "Deutsche Boerse",
            "source_url": "https://live.deutsche-boerse.com/en/etf/ishares-core-s-p-500-ucits-etf-usd-acc",
            "access_class": "exchange_listing_page",
            "expected_grain": "EUR listing identity, exchange price route and trading-currency confirmation",
            "role": "candidate listed-price and execution-currency cross-check route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
    ],
    "developed_ex_us": [
        {
            "source_id": "exus_dws_product_page",
            "provider": "DWS Xtrackers",
            "source_url": "https://etf.dws.com/en-dk/IE0006WW1TQ4-msci-world-ex-usa-ucits-etf-1c/",
            "access_class": "issuer_public_web_page",
            "expected_grain": "official NAV, performance, fund document and share-class metadata route",
            "role": "candidate official EXUS NAV/return route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
        {
            "source_id": "exus_deutsche_boerse_listing_page",
            "provider": "Deutsche Boerse",
            "source_url": "https://live.deutsche-boerse.com/en/etf/xtrackers-msci-world-ex-usa-ucits-etf-1c",
            "access_class": "exchange_listing_page",
            "expected_grain": "EUR listing identity, exchange price route and trading-currency confirmation",
            "role": "candidate listed-price and execution-currency cross-check route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
    ],
    "emerging_markets": [
        {
            "source_id": "is3n_ishares_product_page_download_area",
            "provider": "BlackRock iShares",
            "source_url": "https://www.ishares.com/uk/individual/en/products/264659",
            "access_class": "issuer_public_web_page",
            "expected_grain": "official NAV, NAV total-return, performance/literature downloads and share-class metadata",
            "role": "candidate official IS3N NAV/total-return route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
        {
            "source_id": "is3n_deutsche_boerse_listing_page",
            "provider": "Deutsche Boerse",
            "source_url": "https://live.deutsche-boerse.com/en/etf/ishares-core-msci-em-imi-ucits-etf-usd-acc",
            "access_class": "exchange_listing_page",
            "expected_grain": "EUR listing identity, exchange price route and trading-currency confirmation",
            "role": "candidate listed-price and execution-currency cross-check route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
    ],
    "us_small_cap": [
        {
            "source_id": "zprr_ssga_product_page_nav_history_area",
            "provider": "State Street Global Advisors",
            "source_url": "https://www.ssga.com/ch/en_gb/intermediary/etfs/state-street-spdr-russell-2000-us-small-cap-ucits-etf-acc-zprr-gy",
            "access_class": "issuer_public_web_page",
            "expected_grain": "official NAV, NAV history, fund performance and share-class metadata route",
            "role": "candidate official ZPRR NAV/return route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
        {
            "source_id": "zprr_deutsche_boerse_listing_page",
            "provider": "Deutsche Boerse",
            "source_url": "https://live.deutsche-boerse.com/en/etf/state-street-spdr-russell-2000-u-s-small-cap-ucits-etf-acc",
            "access_class": "exchange_listing_page",
            "expected_grain": "EUR listing identity, exchange price route and trading-currency confirmation",
            "role": "candidate listed-price and execution-currency cross-check route",
            "current_status": "candidate_only_history_not_downloaded_or_hash_bound",
        },
    ],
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


def _product_by_sleeve(census: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    records = census.get("product_census")
    if not isinstance(records, list):
        raise ValueError("UCITS census product_census must be a list")
    by_sleeve: dict[str, Mapping[str, Any]] = {}
    for record in records:
        if not isinstance(record, Mapping) or not isinstance(record.get("sleeve_id"), str):
            raise ValueError("UCITS census product record missing sleeve_id")
        by_sleeve[record["sleeve_id"]] = record
    return by_sleeve


def _source_ids(record: Mapping[str, Any]) -> list[str]:
    product = record["selected_product"]
    return [
        source["source_id"]
        for source in product["source_evidence"]
        if isinstance(source, Mapping) and isinstance(source.get("source_id"), str)
    ]


def _product_record(sleeve_id: str, census_record: Mapping[str, Any]) -> dict[str, Any]:
    product = census_record["selected_product"]
    ticker = product["ticker"]
    return {
        "sleeve_id": sleeve_id,
        "frozen_weight_percent": binding_policy.FROZEN_WEIGHTS[sleeve_id],
        "product_identity": {
            "name": product["name"],
            "issuer": product["issuer"],
            "isin": product["isin"],
            "ticker": ticker,
            "primary_listing": product["primary_listing"],
            "trading_currency": product["trading_currency"],
            "launch_date": product["launch_date"],
        },
        "census_binding": {
            "census_status": census_record["data_fitness"]["sleeve_status"],
            "source_evidence_ids": _source_ids(census_record),
        },
        "ibkr_contract_request": {
            "request_status": "PENDING_READ_ONLY_IBKR_RESPONSE",
            "read_only_only": True,
            "sec_type": "STK",
            "symbol": ticker,
            "currency": product["trading_currency"],
            "listing_venue_from_census": product["primary_listing"],
            "exchange_candidates": ["SMART", "IBIS"],
            "primary_exchange_candidates": ["IBIS", "XETRA"],
            "required_response_fields": binding_policy.REQUIRED_IBKR_FIELDS,
            "prohibited_actions": [
                "do not place orders",
                "do not submit market data subscriptions without separate authorization",
                "do not mutate account settings",
                "do not treat a symbol-only match as contract resolution",
            ],
        },
        "return_source_binding": {
            "binding_status": "CANDIDATE_SOURCES_IDENTIFIED_HISTORY_NOT_HASH_BOUND",
            "candidate_sources": RETURN_SOURCE_CANDIDATES[sleeve_id],
            "required_history_fields": binding_policy.REQUIRED_RETURN_HISTORY_FIELDS,
            "currency_rule": (
                "Return tests must use one coherent EUR investor-return convention. "
                "USD official NAV may be used only with a separately bound FX and "
                "distribution/accumulation adjustment rule; EUR market close or "
                "reference NAV may be used only after source-role review."
            ),
            "admitted_use_if_completed": (
                "Hash-bound exact-product daily history may support a preregistered "
                "data-fitness and return comparison, but cannot by itself admit the "
                "candidate or authorize capital."
            ),
        },
        "liquidity_observation_plan": {
            "plan_status": "PLANNED_AFTER_CONTRACT_RESOLUTION_NO_PROSPECTIVE_EVIDENCE",
            "sampling_requirement": (
                "At least five eligible market sessions with timestamped bid, ask, "
                "mid, indicative size/quote context where available and trading "
                "venue/currency checks."
            ),
            "required_observations": 5,
            "start_condition": (
                "Start only after conId/exchange/currency are resolved through a "
                "read-only IBKR response or equivalent owner-supplied account-safe evidence."
            ),
            "prohibited_use_before_completion": (
                "No liquidity score, transition-cost estimate, return test or pilot "
                "package may use this plan until observations are collected and hash-bound."
            ),
        },
        "sleeve_binding_status": "BLOCKED_PENDING_IBKR_CONTRACT_AND_RETURN_SOURCE",
        "blockers": [
            "read-only IBKR contract response not installed",
            "exact daily NAV or return history not downloaded and hash-bound",
            "prospective liquidity observations not collected",
        ]
        + (
            [
                "EXUS live product history remains short and needs an explicit route decision",
            ]
            if sleeve_id == "developed_ex_us"
            else []
        ),
    }


def build_artifact() -> dict[str, Any]:
    census = _load_json(INPUTS["ucits_census_result_v1"]["path"])
    by_sleeve = _product_by_sleeve(census)
    product_records = [
        _product_record(sleeve_id, by_sleeve[sleeve_id])
        for sleeve_id in binding_policy.FROZEN_WEIGHTS
    ]
    return {
        "schema_version": binding_policy.SCHEMA_VERSION,
        "artifact": binding_policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": binding_policy.OWNER_PROFILE_ID,
        "candidate_id": "slate-v1-equity-architecture-exact-ucits",
        "registry_idea_id": "v22-equity-architecture-60-25-10-5",
        "l1d7_gap_id": "l1d7_ucits_contract_nav_liquidity_binding",
        "status": binding_policy.STATUS,
        "authority": binding_policy.AUTHORITY,
        "policy": binding_policy.POLICY,
        "input_references": {
            name: _file_reference(meta["path"], meta["role"])
            for name, meta in INPUTS.items()
        },
        "source_role_boundary": (
            "This receipt prepares exact-product contract and source binding. "
            "It records source candidates and read-only request fields only. "
            "It does not connect to IBKR, download issuer histories, buy data, "
            "run a return test, admit the candidate or grant capital authority."
        ),
        "contract_resolution_method": (
            "Use a read-only IBKR TWS/Gateway or Client Portal contract-detail "
            "response. IBKR documentation says contract details include conId, "
            "symbol, local symbol and currency, and IBKR best practice favors "
            "conId plus exchange once resolved."
        ),
        "product_binding_records": product_records,
        "aggregate_results": {
            "selected_product_count": len(product_records),
            "contract_resolution_prepared_count": len(product_records),
            "contracts_resolved_count": 0,
            "return_source_candidate_identified_count": len(product_records),
            "return_sources_hash_bound_count": 0,
            "liquidity_plans_prepared_count": len(product_records),
            "prospective_liquidity_evidence_count": 0,
            "ready_for_return_test_count": 0,
            "account_connection_authorized": False,
            "capital_authority_present": False,
            "overall_status": binding_policy.STATUS,
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "all_products_from_ucits_census": True,
            "all_ibkr_requests_read_only": True,
            "all_required_contract_fields_named": True,
            "all_return_sources_candidate_only": True,
            "no_network_or_account_access_performed": True,
            "no_return_analysis_performed": True,
            "capital_authority_absent": True,
        },
        "blocking_items": [
            "IBKR conId/exchange/currency/trading-class responses are not installed for SXR8, EXUS, IS3N or ZPRR",
            "exact issuer NAV, exchange price or total-return histories are source candidates only and are not hash-bound",
            "EXUS live product history is short and still needs an explicit route decision",
            "prospective liquidity observations cannot start until contract resolution is installed",
            "no return test, candidate admission, learning pilot or allocation can rely on this receipt",
        ],
        "next_actions": [
            "Owner or data operator supplies read-only IBKR contract-detail responses for SXR8, EXUS, IS3N and ZPRR.",
            "Install a separate hash-bound issuer/exchange history receipt for daily NAV, EUR price and return-convention data.",
            "Decide whether EXUS remains unresolved, waits for longer exact history, or receives a separately preregistered index-bridge design.",
            "Begin five-session liquidity observation only after contract resolution and read-only account controls are installed.",
        ],
    }


def write_markdown(artifact: Mapping[str, Any]) -> None:
    lines = [
        "# V22 Equity-Architecture IBKR Contract And Return-Source Binding V1",
        "",
        f"**Date:** {artifact['as_of_date']}",
        f"**Status:** `{artifact['status']}`",
        "",
        "## Result",
        "",
        "The rank 2 UCITS binding package is prepared, but the return test remains blocked.",
        "The package identifies the read-only IBKR contract fields, issuer/exchange return-source candidates and liquidity-observation start conditions for all four sleeves.",
        "",
        "## Product Binding Status",
        "",
        "| Sleeve | Product | ISIN | Ticker | IBKR contract | Return source | Liquidity |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in artifact["product_binding_records"]:
        identity = record["product_identity"]
        lines.append(
            "| "
            + " | ".join(
                [
                    record["sleeve_id"],
                    identity["name"],
                    identity["isin"],
                    identity["ticker"],
                    record["ibkr_contract_request"]["request_status"],
                    record["return_source_binding"]["binding_status"],
                    record["liquidity_observation_plan"]["plan_status"],
                ]
            )
            + " |"
        )
    lines.extend(["", "## Blocking Items", ""])
    for blocker in artifact["blocking_items"]:
        lines.append(f"- {blocker}")
    lines.extend(["", "## Next Actions", ""])
    for action in artifact["next_actions"]:
        lines.append(f"- {action}")
    lines.extend(
        [
            "",
            "## Authority",
            "",
            "This receipt records source candidates and read-only request fields only. It does not connect accounts, download histories, run return analysis, admit the candidate, authorize a pilot, allocate, place orders or trade.",
            "",
        ]
    )
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    OUTPUT_JSON.write_text(
        json.dumps(artifact, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="ascii",
    )
    write_markdown(artifact)
    issues = binding_policy.validate_ucits_binding_file(OUTPUT_JSON)
    if issues:
        for issue in issues:
            print(f"ERROR: {issue}", file=sys.stderr)
        return 1
    print(json.dumps(binding_policy.summarize_ucits_binding(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
