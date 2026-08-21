"""Build the V22 AVWC/SPYI holdings-fidelity refresh artifact."""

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

from app.fund_policy import v22_avwc_spyi_fidelity_refresh as policy  # noqa: E402
from app.fund_policy.d5_factor_satellite_f1_holdings import (  # noqa: E402
    _concentration,
    compare_with_core,
    parse_avwc_html,
    parse_spyi_xlsx,
)


AS_OF_DATE = "2026-08-19"
DOCS_ROOT = REPO_ROOT / "docs/fund"
PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-runtime/v22-avwc-spyi-fidelity-refresh-v1"
OUTPUT_JSON = DOCS_ROOT / "v22-avwc-spyi-fidelity-refresh-result-v1-2026-08-19.json"
OUTPUT_MD = DOCS_ROOT / "v22-avwc-spyi-fidelity-refresh-summary-v1-2026-08-19.md"
MAX_SOURCE_BYTES = 5_000_000

SOURCES = {
    "avwc_official_total_holdings": {
        "role": "candidate_total_holdings",
        "url": "https://www.avantisinvestors.com/ucitsetf/total-holdings/840303451307042/?type=ucitsetf",
        "filename": "avwc-total-holdings.html",
        "expected_content_type": "text/html",
        "markers": ["Avantis Global Equity UCITS ETF", "Total Holdings", "AS OF"],
    },
    "avwc_official_product_page": {
        "role": "candidate_identity_and_mandate",
        "url": "https://www.avantisinvestors.com/ucitsetf/avantis-global-equity-ucits-etf/",
        "filename": "avwc-product-page.html",
        "expected_content_type": "text/html",
        "markers": ["Avantis Global Equity UCITS ETF", "IE000RJECXS5", "higher profitability ratios"],
    },
    "avwc_official_fact_sheet": {
        "role": "candidate_fact_sheet_and_mandate",
        "url": "https://res.avantisinvestors.com/docs/avantis-global-equity-ucits-etf-fact-sheet.pdf",
        "filename": "avwc-fact-sheet.pdf",
        "expected_content_type": "application/pdf",
        "markers": ["IE000RJECXS5", "lower", "profitabilityratios"],
    },
    "spyi_official_full_holdings": {
        "role": "control_full_holdings",
        "url": "https://www.ssga.com/library-content/products/fund-data/etfs/emea/holdings-daily-emea-en-spyi-gy.xlsx",
        "filename": "spyi-holdings.xlsx",
        "expected_content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "markers": ["parsed_spyi_isin_IE00B3YLTY66"],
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


def _source_text(body: bytes, content_type: str) -> str:
    if content_type == "application/pdf":
        reader = PdfReader(io.BytesIO(body))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if content_type.startswith("application/vnd.openxmlformats-officedocument"):
        return ""
    return body.decode("utf-8", "ignore")


def _fetch_source(source_id: str, source: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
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
    text = _source_text(body, content_type).replace(" ", "")
    missing = [
        marker for marker in source["markers"]
        if marker.startswith("parsed_") is False and marker.replace(" ", "") not in text
    ]
    if missing:
        raise RuntimeError(f"{source_id} missing source markers: {missing}")
    raw_path = PRIVATE_ROOT / source["filename"]
    _atomic_write(raw_path, body)
    return body, {
        "source_id": source_id,
        "role": source["role"],
        "url": source["url"],
        "content_type": content_type,
        "byte_count": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "private_path": str(raw_path.relative_to(REPO_ROOT)),
        "markers_verified": source["markers"],
    }


def _top(weights: dict[str, float], count: int = 10) -> list[dict[str, Any]]:
    return [
        {"name": name, "weight_percent": round(weight, 6)}
        for name, weight in sorted(weights.items(), key=lambda item: item[1], reverse=True)[:count]
    ]


def _overlap_attribution(avwc: dict[str, Any], spyi: dict[str, Any]) -> dict[str, Any]:
    spyi_by_isin = {row["isin"]: row for row in spyi["holdings"]}
    countries: dict[str, float] = {}
    sectors: dict[str, float] = {}
    mapped_weight = 0.0
    mapped_count = 0
    for row in avwc["holdings"]:
        spyi_row = spyi_by_isin.get(row["isin"])
        if spyi_row is None:
            continue
        weight = float(row["normalized_weight_percent"])
        mapped_weight += weight
        mapped_count += 1
        countries[spyi_row["country"]] = countries.get(spyi_row["country"], 0.0) + weight
        sectors[spyi_row["sector"]] = sectors.get(spyi_row["sector"], 0.0) + weight
    return {
        "status": "PARTIAL_OVERLAP_INFERENCE_ONLY",
        "direct_avwc_country_sector_available": False,
        "mapped_avwc_security_count": mapped_count,
        "mapped_avwc_weight_percent": round(mapped_weight, 6),
        "unmapped_avwc_weight_percent": round(100.0 - mapped_weight, 6),
        "method": "AVWC holdings inherit country/sector only where the same ISIN appears in SPYI current holdings.",
        "top_mapped_countries": _top(countries),
        "top_mapped_sectors": _top(sectors),
        "limitation": "This is not a full AVWC country/sector report; non-overlapping AVWC holdings remain unresolved.",
    }


def build_artifact(raw: dict[str, bytes], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    avwc = parse_avwc_html(raw["avwc_official_total_holdings"])
    spyi = parse_spyi_xlsx(raw["spyi_official_full_holdings"])
    comparison = compare_with_core(spyi, avwc)
    return {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "candidate_id": "slate-v1-avwc-spyi-qv-fidelity",
        "registry_idea_id": "v22-avwc-spyi-challenger",
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "source_role_boundary": (
            "The AVWC product page and fact sheet may contain NAV/performance fields. "
            "This artifact consumes current holdings, identity and mandate/fidelity text only; "
            "it performs no historical return analysis and grants no pilot or capital authority."
        ),
        "sources": [sources[source_id] for source_id in sorted(policy.REQUIRED_SOURCES)],
        "measurements": {
            "holdings": {
                "avwc_as_of": avwc["as_of"],
                "spyi_as_of": spyi["as_of"],
                "as_of_gap_days": comparison["as_of_gap_days"],
                "avwc_security_count": avwc["security_count"],
                "spyi_security_count": spyi["security_count"],
                "avwc_raw_identified_equity_weight_percent": round(avwc["raw_identified_equity_weight_percent"], 6),
                "spyi_raw_identified_equity_weight_percent": round(spyi["raw_identified_equity_weight_percent"], 6),
            },
            "overlap_and_concentration": {
                "avwc_concentration": _concentration(avwc),
                "spyi_concentration": _concentration(spyi),
                "measured_normalized_overlap_estimate_percent": comparison[
                    "measured_normalized_overlap_estimate_percent"
                ],
                "measured_normalized_active_share_estimate_percent": comparison[
                    "measured_normalized_active_share_estimate_percent"
                ],
                "full_fund_overlap_bound_percent": comparison["full_fund_overlap_bound_percent"],
                "full_fund_active_share_bound_percent": comparison["full_fund_active_share_bound_percent"],
                "unmeasured_weight_bound_percent": comparison["unmeasured_weight_bound_percent"],
            },
            "country_sector_attribution": _overlap_attribution(avwc, spyi),
            "valuation_profitability_fidelity": {
                "status": "MANDATE_LEVEL_SUPPORTED_SECURITY_LEVEL_UNMEASURED",
                "mandate_support": "Official Avantis materials describe lower valuation and higher profitability emphasis.",
                "security_level_value_available": False,
                "security_level_profitability_available": False,
                "portfolio_level_metric_table_extracted": False,
                "limitation": "No source-bound security-level valuation/profitability table is installed, so QV fidelity cannot yet be measured holding by holding.",
            },
        },
        "aggregate_results": {
            "current_decision": "CONTINUE_FORWARD_AND_FIDELITY_RESEARCH_ONLY",
            "pilot_readiness": "NOT_READY_FOR_PILOT",
            "capital_authority_present": False,
            "open_blockers": [
                "direct AVWC country and sector fields remain absent from the holdings feed",
                "security-level valuation and profitability attribution remains unresolved",
                "portfolio-utility report is absent",
                "guardrail manifest and owner learning-pilot budget are absent",
            ],
        },
        "next_actions": [
            "Locate or license a source with AVWC security-level country, sector, valuation and profitability fields.",
            "Keep AVWC/SPYI F3 spread and forward evidence accruing under the existing declaration.",
            "Build portfolio utility only after fidelity fields are sufficient to explain what AVWC actually owns differently from SPYI.",
            "Do not prepare a pilot package before fidelity, portfolio utility, guardrails and owner pilot budget exist.",
        ],
    }


def write_markdown(artifact: dict[str, Any]) -> None:
    holdings = artifact["measurements"]["holdings"]
    overlap = artifact["measurements"]["overlap_and_concentration"]
    attribution = artifact["measurements"]["country_sector_attribution"]
    lines = [
        "# V22 AVWC/SPYI Fidelity Refresh Result V1",
        "",
        f"**Date:** {artifact['as_of_date']}",
        f"**Status:** `{artifact['status']}`",
        "",
        "## Result",
        "",
        "Same-day AVWC/SPYI holdings refresh is installed. AVWC remains fit for forward and fidelity research, but not fit for a pilot.",
        "",
        "## Measurements",
        "",
        f"- AVWC holdings as of {holdings['avwc_as_of']}: {holdings['avwc_security_count']} securities, {holdings['avwc_raw_identified_equity_weight_percent']:.2f}% raw identified equity weight.",
        f"- SPYI holdings as of {holdings['spyi_as_of']}: {holdings['spyi_security_count']} securities, {holdings['spyi_raw_identified_equity_weight_percent']:.2f}% raw identified equity weight.",
        f"- Full-fund active-share bound: {overlap['full_fund_active_share_bound_percent']['lower']:.2f}% to {overlap['full_fund_active_share_bound_percent']['upper']:.2f}%.",
        f"- AVWC top-10 normalized weight: {overlap['avwc_concentration']['top_10_normalized_weight_percent']:.2f}%; SPYI top-10 normalized weight: {overlap['spyi_concentration']['top_10_normalized_weight_percent']:.2f}%.",
        f"- Country/sector attribution is partial only: {attribution['mapped_avwc_weight_percent']:.2f}% of AVWC normalized weight maps through overlapping SPYI ISINs.",
        "",
        "## Open Blockers",
        "",
    ]
    for blocker in artifact["aggregate_results"]["open_blockers"]:
        lines.append(f"- {blocker}")
    lines.extend(["", "## Next Actions", ""])
    for action in artifact["next_actions"]:
        lines.append(f"- {action}")
    lines.extend(
        [
            "",
            "## Authority",
            "",
            "This is a holdings-fidelity refresh only. It does not admit AVWC, authorize a pilot, allocate, place orders or trade.",
            "",
        ]
    )
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    raw: dict[str, bytes] = {}
    bindings: dict[str, dict[str, Any]] = {}
    for source_id, source in SOURCES.items():
        raw[source_id], bindings[source_id] = _fetch_source(source_id, source)
    artifact = build_artifact(raw, bindings)
    OUTPUT_JSON.write_text(json.dumps(artifact, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="ascii")
    write_markdown(artifact)
    errors = policy.validate_fidelity_refresh(OUTPUT_JSON)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(policy.summarize_fidelity_refresh(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
