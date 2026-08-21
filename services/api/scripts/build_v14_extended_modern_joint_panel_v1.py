#!/usr/bin/env python3
"""Acquire full NL first-release HICP and build the V14 extended joint panel."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.eurostat_hicp_full_history_v1 import (  # noqa: E402
    CURRENT_URL,
    FPD_URL,
    content_sanity,
    fetch_payload,
    normalize_full_history,
)


OWNER = "pilot_project_owner_personal_fund"
VARIANT = "eq_55_35_10__gold_base__bond_D7_DE_NL_IT_equal"
PRIVATE = API / ".fund-account-truth" / OWNER
SOURCE_PANEL = PRIVATE / "strategic-outcomes/extended-panels-v1/extended-panels.csv"
SOURCE_LINEAGE = PRIVATE / "strategic-outcomes/extended-panels-v1/lineage.json"
PRIVATE_OUT = PRIVATE / "forward-ranges-v14/inflation-full-history-v1"
PANEL_OUT = ROOT / "docs/fund/v14-extended-modern-joint-panel-v1-2026-08-21.csv"
MANIFEST_OUT = ROOT / "docs/fund/v14-extended-modern-joint-panel-manifest-v1-2026-08-21.json"
MEMO_OUT = ROOT / "docs/fund/v14-full-history-hicp-admission-v1-2026-08-21.md"
ASSETS = (
    "return_global_equity",
    "return_nominal_government_bonds",
    "return_inflation_linked_bonds",
    "return_gold",
    "return_broad_commodities",
    "return_cash",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_private(name: str, raw: bytes) -> Path:
    PRIVATE_OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = PRIVATE_OUT / name
    path.write_bytes(raw)
    os.chmod(path, 0o600)
    return path


def main() -> None:
    retrieved_at = datetime.now(timezone.utc).isoformat()
    fpd_raw = fetch_payload(FPD_URL)
    current_raw = fetch_payload(CURRENT_URL)
    normalized, reconciliation = normalize_full_history(
        fpd_raw, current_raw, retrieved_at=retrieved_at
    )
    sanity = content_sanity(normalized)

    fpd_path = write_private("eurostat-prc-hicp-fpd-nl-full-raw.json", fpd_raw)
    current_path = write_private("eurostat-prc-hicp-midx-nl-full-raw.json", current_raw)
    normalized_path = PRIVATE_OUT / "eurostat-nl-hicp-full-normalized.csv"
    with normalized_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=normalized[0].keys())
        writer.writeheader()
        writer.writerows(normalized)
    os.chmod(normalized_path, 0o600)

    inflation = pd.DataFrame(normalized).sort_values("observation_month")
    inflation["inflation_first_release_monthly"] = inflation.first_release_level.pct_change()
    inflation["inflation_revised_monthly"] = inflation.revised_level.pct_change()
    source = pd.read_csv(SOURCE_PANEL)
    panel = source[source.variant_id == VARIANT].copy()
    if len(panel) != panel.month.nunique() or len(panel) < 200:
        raise ValueError("canonical extended sleeve variant is missing or duplicated")
    panel = panel.merge(
        inflation[[
            "observation_month", "inflation_first_release_monthly",
            "inflation_revised_monthly", "first_release_available_at",
            "first_release_availability_semantics", "revised_value_semantics",
        ]],
        left_on="month", right_on="observation_month", how="left", validate="one_to_one",
    ).drop(columns=["observation_month"])
    required = list(ASSETS) + ["inflation_first_release_monthly", "inflation_revised_monthly"]
    if panel[required].isna().any().any():
        raise ValueError("extended joint panel has missing return or inflation values")
    panel.to_csv(PANEL_OUT, index=False)

    lineage = {
        "schema_version": "1.0",
        "artifact": "v14_extended_modern_joint_panel_manifest_v1",
        "owner_profile_id": OWNER,
        "retrieved_at": retrieved_at,
        "canonical_variant": VARIANT,
        "rows": len(panel),
        "first_month": str(panel.month.iloc[0]),
        "last_month": str(panel.month.iloc[-1]),
        "source_kind_counts": {str(key): int(value) for key, value in panel.source_kind.value_counts().items()},
        "horizon_capacity_upper_bounds": {
            "12_month_nonoverlapping_before_warmup": len(panel) // 12,
            "24_month_nonoverlapping_before_warmup": len(panel) // 24,
            "36_month_nonoverlapping_before_warmup": len(panel) // 36,
            "120_month_nonoverlapping_before_warmup": len(panel) // 120,
        },
        "eurostat": {
            "fpd_url": FPD_URL,
            "current_url": CURRENT_URL,
            "fpd_private_reference": str(fpd_path.relative_to(ROOT)),
            "current_private_reference": str(current_path.relative_to(ROOT)),
            "normalized_private_reference": str(normalized_path.relative_to(ROOT)),
            "fpd_sha256": sha(fpd_path),
            "current_sha256": sha(current_path),
            "normalized_sha256": sha(normalized_path),
            "reconciliation": reconciliation,
            "content_sanity": sanity,
            "reviewer_content_sanity_countersignature": "PENDING_INDEPENDENT_REVIEW",
        },
        "inputs": {
            "extended_panel": {"path": str(SOURCE_PANEL.relative_to(ROOT)), "sha256": sha(SOURCE_PANEL)},
            "extended_panel_lineage": {"path": str(SOURCE_LINEAGE.relative_to(ROOT)), "sha256": sha(SOURCE_LINEAGE)},
        },
        "output": {"path": str(PANEL_OUT.relative_to(ROOT)), "sha256": sha(PANEL_OUT)},
        "claim_boundary": {
            "label": "HISTORICAL_FUTURE_BLIND_CHALLENGER_INPUT",
            "exact_current_instrument_history": False,
            "ten_year_calibration": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    private_lineage = PRIVATE_OUT / "lineage.json"
    private_lineage.write_text(json.dumps(lineage, indent=2, sort_keys=True) + "\n")
    os.chmod(private_lineage, 0o600)
    lineage["private_lineage"] = {
        "path": str(private_lineage.relative_to(ROOT)), "sha256": sha(private_lineage)
    }
    MANIFEST_OUT.write_text(json.dumps(lineage, indent=2, sort_keys=True) + "\n")

    sign = sanity["monthly_change_sign_distribution"]
    MEMO_OUT.write_text("\n".join([
        "# V14 Full-History Netherlands HICP Admission v1",
        "",
        "**Status: constructed; independent semantic review pending.**",
        "",
        "## Content Sanity",
        "",
        f"- First-release observations: {sanity['row_count']} months, {normalized[0]['observation_month']} through {normalized[-1]['observation_month']}.",
        f"- Level range: {sanity['first_release_minimum']:.2f} to {sanity['first_release_maximum']:.2f}, 2015=100.",
        f"- Monthly change range: {sanity['monthly_change_minimum']:.2%} to {sanity['monthly_change_maximum']:.2%}.",
        f"- Change signs: {sign['negative']} negative, {sign['zero']} zero, {sign['positive']} positive.",
        f"- Current-snapshot common months: {reconciliation['common_months']}; nonzero level revisions: {reconciliation['common_nonzero_revision_months']}.",
        f"- FPD-only months after the current CP00 series ends: {reconciliation['fallback_months_after_current_series_end']}.",
        "",
        "The first and last three normalized observations are embedded in the manifest. Older exact release timestamps are not present in the API response. The panel therefore uses observation-month plus two months at 00:00 UTC as a conservative availability bound; it does not claim those are actual publication times.",
        "",
        "## Sleeve Join",
        "",
        f"The canonical `{VARIANT}` series contributes {len(panel)} complete monthly rows from {panel.month.iloc[0]} through {panel.month.iloc[-1]}. Its source-kind column preserves {lineage['source_kind_counts']} rather than presenting proxy-spliced history as exact instruments.",
        "",
        "## Boundary",
        "",
        "This source is admitted only as input to a frozen historical future-blind risk challenger. It does not establish ten-year calibration, expected returns, frontier selection, allocation, deployment, orders, or trades.",
    ]) + "\n")
    print(json.dumps({
        "rows": len(panel), "first_month": panel.month.iloc[0], "last_month": panel.month.iloc[-1],
        "manifest_sha256": sha(MANIFEST_OUT), "panel_sha256": sha(PANEL_OUT),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
