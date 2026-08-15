#!/usr/bin/env python3
"""Run the reviewed D4G Stage 0 source-feasibility assessment."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import d4g_global_feasibility as d4g  # noqa: E402


SOURCE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/JSTdatasetR6.dta"
SOURCE_SHA = "b0ebb74a8d1b5b1bc9033fc46a6dcc578736afff8ce1e1086b7840f2649e79b3"
DOCUMENTATION = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/RORE_documentation.pdf"
DOCUMENTATION_SHA = "4305c9f4b7d35c1477ab2ece483654043fb29189233b3e8581842af5c6e19ac8"
PREREGISTRATION = ROOT / "docs/fund/d4g-stage0-global-composite-feasibility-preregistration-2026-08-15.md"
PREREGISTRATION_SHA = "5f48e163e5c767439e32a321483a59dfbd5b407f752354ea417efd5362ae7ab5"
OUTPUT = ROOT / "docs/fund/d4g-stage0-global-composite-feasibility-result-2026-08-15.json"
MEMO = ROOT / "docs/fund/d4g-stage0-global-composite-feasibility-result-2026-08-15.md"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check(path: Path, expected: str) -> None:
    actual = _sha(path)
    if actual != expected:
        raise ValueError(f"{path.name} SHA-256 differs: {actual}")


def _records() -> list[dict]:
    frame = pd.read_stata(SOURCE, columns=list(d4g.REQUIRED_FIELDS), convert_categoricals=False)
    frame = frame.where(pd.notna(frame), None)
    return [{field: row[field] for field in d4g.REQUIRED_FIELDS} for row in frame.to_dict("records")]


def _memo(result: dict, result_sha: str) -> str:
    clean = result["lagged_investability"]["longest_clean_minimum_8_country_segment"]
    events = result["lagged_investability"]["selected_then_missing_events"]
    status = result["status"]
    if status == "FEASIBLE":
        conclusion = "The retained JST panel passes the frozen full-history construction-feasibility gates without a selected-then-missing event. Stage 1 design may proceed, subject to the recorded exchange-rate semantic limitation."
        consequence = "Stage 1 may preregister the global comparator. Country-local D4 remains the disaster panel and is not replaced."
    elif status == "FEASIBLE_WITH_BOUNDED_PERIOD_AND_ATTRITION_SENSITIVITY":
        conclusion = "The retained JST panel can support a Netherlands-investor global comparator, but not an unqualified full-history investable simulation. Current-year availability supports a long diversification diagnostic; lagged investability encounters held-country observations that disappear and therefore requires either a bounded clean period or preregistered adverse attrition sensitivities."
        consequence = "Stage 1 may compare an explicitly availability-conditioned full-history diagnostic with the clean lagged-investable bounded period. It must predeclare adverse missing-market sensitivities and may not call contemporaneous deletion investable. Country-local D4 remains the disaster panel and is not replaced."
    else:
        conclusion = "The retained JST panel does not pass the frozen construction-feasibility gates. No Stage 1 global outcome design may proceed until the failed condition is resolved through new, independently reviewed evidence rather than changed thresholds."
        consequence = "Stage 1 is blocked. Country-local D4 remains available under its existing limitations."
    anchors = result["exchange_rate_semantics"]
    semantic_statement = (
        "All four frozen anchors match exactly and Dutch exchange-rate/CPI transitions are continuous. "
        if anchors["anchors_pass"] and anchors["nld_numeraire_continuous"]
        else "One or more frozen exchange-rate anchors or Dutch exchange-rate/CPI continuity checks failed. "
    )
    lines = [
        "# D4G Stage 0 Global-Composite Feasibility Result",
        "",
        f"**Conclusion:** `{result['status']}`",
        "",
        conclusion,
        "",
        "## Coverage",
        "",
        f"- {result['source_coverage']['country_count']} source countries, {result['source_coverage']['first_year']}-{result['source_coverage']['last_year']}.",
        f"- At least eight contemporaneously construction-ready countries for {result['cross_section']['threshold_coverage']['8']['qualifying_year_count']} years; longest run {result['cross_section']['threshold_coverage']['8']['longest_consecutive_run']['first_year']}-{result['cross_section']['threshold_coverage']['8']['longest_consecutive_run']['last_year']}.",
        f"- Longest lagged-selected, minimum-eight-country period without an unobservable held country: {clean['first_year']}-{clean['last_year']} ({clean['year_count']} years).",
        f"- Selected-then-missing events: {len(events)}.",
        "",
        "## Missing Held-Country Events",
        "",
        "| Country | Year | Missing fields |",
        "|---|---:|---|",
    ]
    lines.extend(f"| {event['iso']} | {event['year']} | {', '.join(event['missing_fields'])} |" for event in events)
    lines += [
        "",
        "## Exchange-Rate Semantics",
        "",
        semantic_statement + "The candidate interpretation is local-currency units per US dollar. Because the retained documentation does not define `xrusd`, this remains anchor-supported rather than dictionary-proven and must remain labelled or be closed with an authenticated source dictionary.",
        "",
        "## Consequence",
        "",
        consequence,
        "",
        f"Result SHA-256: `{result_sha}`",
        "",
        "No frontier outcomes, selection, allocation, deployment, orders, or trades were produced or authorized.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    _check(SOURCE, SOURCE_SHA)
    _check(DOCUMENTATION, DOCUMENTATION_SHA)
    _check(PREREGISTRATION, PREREGISTRATION_SHA)
    result = d4g.assess(_records())
    result["bindings"] = {
        "source_sha256": SOURCE_SHA,
        "documentation_sha256": DOCUMENTATION_SHA,
        "preregistration_sha256": PREREGISTRATION_SHA,
    }
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    memo = _memo(result, hashlib.sha256(raw).hexdigest()).encode("ascii")
    OUTPUT.write_bytes(raw)
    MEMO.write_bytes(memo)
    print(json.dumps({"status": result["status"], "result_sha256": hashlib.sha256(raw).hexdigest(), "memo_sha256": hashlib.sha256(memo).hexdigest()}, sort_keys=True))


if __name__ == "__main__":
    main()
