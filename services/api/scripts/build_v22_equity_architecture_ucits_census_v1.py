"""Build the V22 exact UCITS equity-architecture census artifact."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from pypdf import PdfReader


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_equity_architecture_ucits_census as policy  # noqa: E402


AS_OF_DATE = "2026-08-19"
DOCS_ROOT = REPO_ROOT / "docs/fund"
PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-runtime/v22-equity-architecture-ucits-census-v1"
OUTPUT_JSON = DOCS_ROOT / "v22-equity-architecture-ucits-census-result-v1-2026-08-19.json"
OUTPUT_MD = DOCS_ROOT / "v22-equity-architecture-ucits-census-summary-v1-2026-08-19.md"

MAX_SOURCE_BYTES = 5_000_000

SOURCES = {
    "cspx_ishares_product_page": {
        "role": "us_large_cap_official_product_identity",
        "url": "https://www.ishares.com/uk/individual/en/products/253743",
        "filename": "cspx-ishares-product-page.html",
        "expected_content_type": "text/html",
        "markers": ["IE00B5BMR087", "Total Expense Ratio", "UCITS"],
    },
    "sxr8_deutsche_boerse_listing": {
        "role": "us_large_cap_eur_xetra_listing",
        "url": "https://live.deutsche-boerse.com/en/etf/ishares-core-s-p-500-ucits-etf-usd-acc",
        "filename": "sxr8-deutsche-boerse-listing.html",
        "expected_content_type": "text/html",
        "markers": ["IE00B5BMR087", "Symbol: SXR8", "Trading currency"],
    },
    "exus_dws_factsheet": {
        "role": "developed_ex_us_official_product_identity",
        "url": "https://etf.dws.com/download/asset/5f54ef99-b467-4ee2-8c6a-fdf6668f4a06",
        "filename": "exus-dws-factsheet.pdf",
        "expected_content_type": "application/pdf",
        "markers": ["IE0006WW1TQ4", "MSCI World ex USA", "XETRA"],
    },
    "exus_dws_kid": {
        "role": "developed_ex_us_kid_and_ucits_identity",
        "url": "https://etf.dws.com/download/asset/e5e8146c-736c-42e8-8a7f-5591e4f4474c",
        "filename": "exus-dws-kid.pdf",
        "expected_content_type": "application/pdf",
        "markers": ["IE0006WW1TQ4", "UCITS", "excluding the United States"],
    },
    "exus_deutsche_boerse_listing": {
        "role": "developed_ex_us_eur_xetra_listing",
        "url": "https://live.deutsche-boerse.com/en/etf/xtrackers-msci-world-ex-usa-ucits-etf-1c",
        "filename": "exus-deutsche-boerse-listing.html",
        "expected_content_type": "text/html",
        "markers": ["IE0006WW1TQ4", "Symbol: EXUS", "Trading currency"],
    },
    "emim_ishares_product_page": {
        "role": "emerging_markets_official_product_identity",
        "url": "https://www.ishares.com/uk/individual/en/products/264659",
        "filename": "emim-ishares-product-page.html",
        "expected_content_type": "text/html",
        "markers": ["IE00BKM4GZ66", "MSCI Emerging Markets Investable Market Index", "UCITS"],
    },
    "is3n_deutsche_boerse_listing": {
        "role": "emerging_markets_eur_xetra_listing",
        "url": "https://live.deutsche-boerse.com/en/etf/ishares-core-msci-em-imi-ucits-etf-usd-acc",
        "filename": "is3n-deutsche-boerse-listing.html",
        "expected_content_type": "text/html",
        "markers": ["IE00BKM4GZ66", "Symbol: IS3N", "Trading currency"],
    },
    "zprr_ssga_product_page": {
        "role": "us_small_cap_official_product_identity",
        "url": "https://www.ssga.com/ch/en_gb/intermediary/etfs/state-street-spdr-russell-2000-us-small-cap-ucits-etf-acc-zprr-gy",
        "filename": "zprr-ssga-product-page.html",
        "expected_content_type": "text/html",
        "markers": ["IE00BJ38QD84", "Russell 2000", "Netherlands"],
    },
    "zprr_deutsche_boerse_listing": {
        "role": "us_small_cap_eur_xetra_listing",
        "url": "https://live.deutsche-boerse.com/en/etf/state-street-spdr-russell-2000-u-s-small-cap-ucits-etf-acc",
        "filename": "zprr-deutsche-boerse-listing.html",
        "expected_content_type": "text/html",
        "markers": ["IE00BJ38QD84", "Symbol: ZPRR", "Trading currency"],
    },
    "spyi_ssga_product_page": {
        "role": "control_official_product_identity",
        "url": "https://www.ssga.com/uk/en_gb/intermediary/etfs/state-street-spdr-msci-all-country-world-investable-market-ucits-etf-acc-spyi-gy",
        "filename": "spyi-ssga-product-page.html",
        "expected_content_type": "text/html",
        "markers": ["IE00B3YLTY66", "MSCI ACWI IMI", "Netherlands"],
    },
}


def _atomic_write(path: Path, body: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _fetch_source(source_id: str, source: dict[str, Any]) -> dict[str, Any]:
    request = Request(
        source["url"],
        headers={"User-Agent": "Mozilla/5.0 invest-copilot-research/1.0"},
    )
    with urlopen(request, timeout=45) as response:
        body = response.read(MAX_SOURCE_BYTES + 1)
        content_type = response.headers.get_content_type()
    if len(body) > MAX_SOURCE_BYTES:
        raise RuntimeError(f"{source_id} exceeds max source bytes")
    if content_type != source["expected_content_type"]:
        raise RuntimeError(f"{source_id} content type differs: {content_type}")
    if content_type == "application/pdf":
        reader = PdfReader(io.BytesIO(body))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        text = body.decode("utf-8", "ignore")
    missing = [marker for marker in source["markers"] if marker not in text]
    if missing:
        raise RuntimeError(f"{source_id} missing source markers: {missing}")
    raw_path = PRIVATE_ROOT / source["filename"]
    _atomic_write(raw_path, body)
    return {
        "source_id": source_id,
        "role": source["role"],
        "url": source["url"],
        "content_type": content_type,
        "byte_count": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "private_path": str(raw_path.relative_to(REPO_ROOT)),
        "markers_verified": source["markers"],
    }


def _evidence(source_bindings: dict[str, dict[str, Any]], *ids: str) -> list[dict[str, Any]]:
    return [source_bindings[source_id] for source_id in ids]


def build_artifact(source_bindings: dict[str, dict[str, Any]]) -> dict[str, Any]:
    products = [
        {
            "sleeve_id": "us_large_cap",
            "frozen_weight_percent": 60.0,
            "required_exposure": "broad US large-cap equity",
            "selected_product": {
                "name": "iShares Core S&P 500 UCITS ETF USD (Acc)",
                "issuer": "BlackRock iShares",
                "isin": "IE00B5BMR087",
                "ticker": "SXR8",
                "primary_listing": "Xetra",
                "trading_currency": "EUR",
                "domicile": "Ireland",
                "ucits": True,
                "income_treatment": "Accumulating",
                "replication": "Physical replication",
                "expense_ratio_percent": 0.07,
                "launch_date": "2010-05-19",
                "benchmark": "S&P 500 Index",
                "source_evidence": _evidence(
                    source_bindings,
                    "cspx_ishares_product_page",
                    "sxr8_deutsche_boerse_listing",
                ),
            },
            "selection_reason": "Clean low-cost UCITS S&P 500 exposure with EUR exchange listing.",
            "data_fitness": {
                "identity_fitness": "PASS",
                "exposure_fidelity": "PASS",
                "history_fitness": "LIKELY_FIT_AFTER_RETURN_SOURCE_BINDING",
                "ibkr_contract_status": "UNRESOLVED_NOT_YET_QUALIFIED_READ_ONLY",
                "liquidity_evidence_status": "UNRESOLVED_NOT_IN_D3_ROSTER",
                "sleeve_status": "PRODUCT_CENSUS_PASS_DATA_GATES_OPEN",
                "blockers": [
                    "IBKR read-only contract resolution missing",
                    "prospective liquidity and transition-cost evidence missing",
                    "exact total-return/NAV source not yet bound",
                ],
            },
        },
        {
            "sleeve_id": "developed_ex_us",
            "frozen_weight_percent": 25.0,
            "required_exposure": "developed-market equity excluding the United States",
            "selected_product": {
                "name": "Xtrackers MSCI World ex USA UCITS ETF 1C",
                "issuer": "DWS Xtrackers",
                "isin": "IE0006WW1TQ4",
                "ticker": "EXUS",
                "primary_listing": "Xetra",
                "trading_currency": "EUR",
                "domicile": "Ireland",
                "ucits": True,
                "income_treatment": "Capitalizing",
                "replication": "Direct physical replication",
                "expense_ratio_percent": 0.15,
                "launch_date": "2024-03-06",
                "benchmark": "MSCI World ex USA Index",
                "source_evidence": _evidence(
                    source_bindings,
                    "exus_dws_factsheet",
                    "exus_dws_kid",
                    "exus_deutsche_boerse_listing",
                ),
            },
            "selection_reason": "Single-fund UCITS exposure directly excludes the United States and avoids hidden US overlap.",
            "data_fitness": {
                "identity_fitness": "PASS",
                "exposure_fidelity": "PASS",
                "history_fitness": "SHORT_LIVE_HISTORY_BLOCKER",
                "ibkr_contract_status": "UNRESOLVED_NOT_YET_QUALIFIED_READ_ONLY",
                "liquidity_evidence_status": "UNRESOLVED_NOT_IN_D3_ROSTER",
                "sleeve_status": "PRODUCT_CENSUS_PASS_RETURN_TEST_BLOCKED",
                "blockers": [
                    "live share-class launch date is 2024-03-06",
                    "exact product history is too short for a robust exact-product test",
                    "IBKR read-only contract resolution missing",
                    "prospective liquidity and transition-cost evidence missing",
                ],
            },
        },
        {
            "sleeve_id": "emerging_markets",
            "frozen_weight_percent": 10.0,
            "required_exposure": "broad emerging-market equity",
            "selected_product": {
                "name": "iShares Core MSCI EM IMI UCITS ETF USD (Acc)",
                "issuer": "BlackRock iShares",
                "isin": "IE00BKM4GZ66",
                "ticker": "IS3N",
                "primary_listing": "Xetra",
                "trading_currency": "EUR",
                "domicile": "Ireland",
                "ucits": True,
                "income_treatment": "Accumulating",
                "replication": "Replicated physical exposure",
                "expense_ratio_percent": 0.18,
                "launch_date": "2014-05-30",
                "benchmark": "MSCI Emerging Markets Investable Market Index",
                "source_evidence": _evidence(
                    source_bindings,
                    "emim_ishares_product_page",
                    "is3n_deutsche_boerse_listing",
                ),
            },
            "selection_reason": "Broad EM IMI UCITS exposure with large-, mid- and small-cap coverage.",
            "data_fitness": {
                "identity_fitness": "PASS",
                "exposure_fidelity": "PASS",
                "history_fitness": "LIKELY_FIT_AFTER_RETURN_SOURCE_BINDING",
                "ibkr_contract_status": "UNRESOLVED_NOT_YET_QUALIFIED_READ_ONLY",
                "liquidity_evidence_status": "UNRESOLVED_NOT_IN_D3_ROSTER",
                "sleeve_status": "PRODUCT_CENSUS_PASS_DATA_GATES_OPEN",
                "blockers": [
                    "IBKR read-only contract resolution missing",
                    "prospective liquidity and transition-cost evidence missing",
                    "exact total-return/NAV source not yet bound",
                ],
            },
        },
        {
            "sleeve_id": "us_small_cap",
            "frozen_weight_percent": 5.0,
            "required_exposure": "broad US small-cap equity",
            "selected_product": {
                "name": "State Street SPDR Russell 2000 U.S. Small Cap UCITS ETF (Acc)",
                "issuer": "State Street Global Advisors",
                "isin": "IE00BJ38QD84",
                "ticker": "ZPRR",
                "primary_listing": "Deutsche Boerse",
                "trading_currency": "EUR",
                "domicile": "Ireland",
                "ucits": True,
                "income_treatment": "Accumulation",
                "replication": "Optimised physical exposure",
                "expense_ratio_percent": 0.30,
                "launch_date": "2014-06-30",
                "benchmark": "Russell 2000 Index",
                "source_evidence": _evidence(
                    source_bindings,
                    "zprr_ssga_product_page",
                    "zprr_deutsche_boerse_listing",
                ),
            },
            "selection_reason": "Closer broad US small-cap fit than the iShares ESG/CTB small-cap route.",
            "data_fitness": {
                "identity_fitness": "PASS",
                "exposure_fidelity": "PASS",
                "history_fitness": "LIKELY_FIT_AFTER_RETURN_SOURCE_BINDING",
                "ibkr_contract_status": "UNRESOLVED_NOT_YET_QUALIFIED_READ_ONLY",
                "liquidity_evidence_status": "UNRESOLVED_NOT_IN_D3_ROSTER",
                "sleeve_status": "PRODUCT_CENSUS_PASS_DATA_GATES_OPEN",
                "blockers": [
                    "IBKR read-only contract resolution missing",
                    "prospective liquidity and transition-cost evidence missing",
                    "exact total-return/NAV source not yet bound",
                ],
            },
        },
    ]
    return {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "candidate_id": "slate-v1-equity-architecture-exact-ucits",
        "registry_idea_id": "v22-equity-architecture-60-25-10-5",
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "source_role_boundary": (
            "Official product and listing sources may contain incidental NAV or performance fields. "
            "This artifact records only identity, exposure, listing, cost, launch and data-fitness facts; "
            "it performs no return comparison and grants no capital authority."
        ),
        "control": {
            "name": "State Street SPDR MSCI ACWI IMI UCITS ETF (Acc)",
            "isin": "IE00B3YLTY66",
            "ticker": "SPYI",
            "benchmark": "MSCI ACWI IMI Index",
            "source_evidence": _evidence(source_bindings, "spyi_ssga_product_page"),
            "current_allocation_authority": False,
        },
        "candidate_architecture": {
            "frozen_weights_percent": policy.FROZEN_WEIGHTS,
            "rebalance_assumption_for_future_test": "annual calendar rebalance unless separately preregistered",
            "forbidden_moves": [
                "weight optimization",
                "US-only or 70% US rescue",
                "inverse-volatility rescue",
                "post-outcome product substitution",
            ],
        },
        "product_census": products,
        "rejected_near_misses": [
            {
                "name": "iShares MSCI USA Small Cap CTB Enhanced ESG UCITS ETF",
                "isin": "IE00B3VWM098",
                "reason": "benchmark changed to an ESG/CTB enhanced focus index; this adds a material policy tilt to the broad US small-cap sleeve",
            }
        ],
        "aggregate_results": {
            "selected_primary_products": 4,
            "sleeves_with_clean_exposure_fidelity": 4,
            "sleeves_with_contract_resolution": 0,
            "sleeves_with_prospective_liquidity_evidence": 0,
            "sleeves_with_bound_total_return_source": 0,
            "blocking_items": [
                "developed_ex_us exact product live history is short",
                "IBKR read-only contract resolution is missing for all four candidate sleeves",
                "prospective liquidity and transition-cost evidence is missing for all four candidate sleeves",
                "exact total-return/NAV source binding is not yet installed",
            ],
            "return_test_status": "BLOCKED_BEFORE_RETURN_TEST",
            "capital_authority_present": False,
        },
        "next_actions": [
            "Run read-only IBKR contract resolution for SXR8, EXUS, IS3N and ZPRR.",
            "Bind exact NAV or total-return source histories before any return comparison.",
            "Decide whether the short ex-USA product history forces UNRESOLVED status, an index-bridge learning-pilot design, or a longer waiting period.",
            "Add prospective liquidity sampling for the four candidate sleeves only after read-only route controls are installed.",
        ],
    }


def write_markdown(artifact: dict[str, Any]) -> None:
    lines = [
        "# V22 Equity-Architecture UCITS Census Result V1",
        "",
        f"**Date:** {artifact['as_of_date']}",
        f"**Status:** `{artifact['status']}`",
        "",
        "## Result",
        "",
        "The 60/25/10/5 challenger has a plausible exact UCITS product map, but it is not ready for a return test.",
        "The binding blockers are short live history for the developed ex-US sleeve, missing IBKR contract resolution, missing prospective liquidity evidence and missing exact NAV/total-return source binding.",
        "",
        "## Product Map",
        "",
        "| Sleeve | Weight | Product | ISIN | Ticker | Cost | Fitness |",
        "| --- | ---: | --- | --- | --- | ---: | --- |",
    ]
    for item in artifact["product_census"]:
        product = item["selected_product"]
        lines.append(
            "| "
            + " | ".join(
                [
                    item["sleeve_id"],
                    f"{item['frozen_weight_percent']:.0f}%",
                    product["name"],
                    product["isin"],
                    product["ticker"],
                    f"{product['expense_ratio_percent']:.2f}%",
                    item["data_fitness"]["sleeve_status"],
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## Blockers",
            "",
        ]
    )
    for blocker in artifact["aggregate_results"]["blocking_items"]:
        lines.append(f"- {blocker}")
    lines.extend(["", "## Next Actions", ""])
    for action in artifact["next_actions"]:
        lines.append(f"- {action}")
    lines.extend(
        [
            "",
            "## Authority",
            "",
            "This is a product-census and data-fitness artifact only. It does not admit the candidate, authorize a pilot, select a risk point, allocate, place orders or trade.",
            "",
        ]
    )
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    source_bindings = {
        source_id: _fetch_source(source_id, source) for source_id, source in SOURCES.items()
    }
    artifact = build_artifact(source_bindings)
    OUTPUT_JSON.write_text(json.dumps(artifact, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="ascii")
    write_markdown(artifact)
    errors = policy.validate_ucits_census(OUTPUT_JSON)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(policy.summarize_ucits_census(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
