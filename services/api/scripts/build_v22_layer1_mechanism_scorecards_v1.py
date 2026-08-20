"""Build V22 Layer 1 mechanism coverage-readiness scorecards."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_ROOT = REPO_ROOT / "services/api"
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_bis_panel as bis_panel  # noqa: E402
from app.fund_policy import v22_layer1_data_bed as data_bed  # noqa: E402
from app.fund_policy import v22_layer1_imf_weo_panel as imf_weo_panel  # noqa: E402
from app.fund_policy import v22_layer1_wdi_panel as wdi_panel  # noqa: E402
from app.fund_policy import v22_mechanism_atlas as atlas  # noqa: E402
from app.fund_policy import v22_mechanism_scorecards as scorecards_policy  # noqa: E402


OUTPUT_JSON = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/v22-layer1-mechanism-scorecards-v1-2026-08-19.json"
)
OUTPUT_MD = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/v22-layer1-mechanism-scorecards-v1-2026-08-19.md"
)

SOURCE_VINTAGE_FALLBACK = "admitted_research_source_with_prior_source_role"

KNOWN_GAPS = {
    "asset_returns": (
        "Local long-run and factor return sources are admitted, but global "
        "investable country total-return, FX-hedged and product histories still "
        "need separate acquisition before expression-level tests."
    ),
    "valuation": (
        "US factor/valuation research is admitted; broad global country, sector "
        "and security-level valuation histories remain a paid-data candidate."
    ),
    "rates": (
        "WDI and ECB rate context is installed, but IMF IFS/DataMapper rate and "
        "FX census remains the next open-source completion step."
    ),
    "liquidity_and_structure": (
        "Open market-cap and turnover proxies are installed; fund-flow, crowding, "
        "market-depth and capacity data remain unresolved."
    ),
}


def _safe_relative(path: Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT))


def _file_reference(path: Path) -> dict[str, str]:
    return {"path": _safe_relative(path), "sha256": scorecards_policy.file_sha256(path)}


def _score_fraction(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        return 0
    return max(0, min(5, int((5 * numerator + denominator / 2) // denominator)))


def _source_receipt_stats() -> dict[str, dict[str, Any]]:
    receipts = [
        wdi_panel.load_wdi_panel_receipt(),
        imf_weo_panel.load_imf_weo_panel_receipt(),
        bis_panel.load_bis_selected_panel_receipt(),
    ]
    stats: dict[str, dict[str, Any]] = {}
    for receipt in receipts:
        source_id = str(receipt["source_id"])
        panel = receipt["normalized_panel"]
        rows = int(panel["row_count"])
        non_null = int(panel["non_null_value_count"])
        if source_id == "world_bank_wdi":
            period = f"{panel['minimum_year']}-{panel['maximum_year']}"
            entity_label = "countries"
            entity_count = int(panel["country_count"])
            receipt_path = _safe_relative(wdi_panel.DEFAULT_RECEIPT_PATH)
        elif source_id == "imf_weo_sdmx":
            period = f"{panel['minimum_year']}-{panel['maximum_year']}"
            entity_label = "countries_or_economies"
            entity_count = int(panel["country_count"])
            receipt_path = _safe_relative(imf_weo_panel.DEFAULT_RECEIPT_PATH)
        else:
            periods = [
                str(item[key])
                for item in receipt["selected_series_summaries"]
                for key in ("first_period_with_value", "last_period_with_value")
                if item.get(key)
            ]
            period = f"{min(periods)} to {max(periods)} mixed_monthly_quarterly"
            entity_label = "reference_areas"
            entity_count = int(panel["distinct_reference_area_count"])
            receipt_path = _safe_relative(bis_panel.DEFAULT_RECEIPT_PATH)
        stats[source_id] = {
            "source_id": source_id,
            "receipt_path": receipt_path,
            "data_families": sorted(receipt["data_families"]),
            "row_count": rows,
            "non_null_value_count": non_null,
            "entity_count_label": entity_label,
            "entity_count": entity_count,
            "period_coverage": period,
            "data_vintage_classification": str(receipt["data_vintage_classification"]),
            "normalized_panel_sha256": str(panel["sha256"]),
        }
    return stats


def _panel_stats_by_family(
    panel_stats: Mapping[str, Mapping[str, Any]],
    receipts: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    by_family: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "rows": 0,
            "non_null_values": 0,
            "source_ids": set(),
        }
    )
    for source_id, receipt in receipts.items():
        if source_id in {"world_bank_wdi", "imf_weo_sdmx"}:
            for summary in receipt["indicator_summaries"]:
                family = str(summary["data_family"])
                by_family[family]["rows"] += int(summary["rows"])
                by_family[family]["non_null_values"] += int(summary["non_null_values"])
                by_family[family]["source_ids"].add(source_id)
        elif source_id == "bis_data_portal":
            for summary in receipt["selected_series_summaries"]:
                family = str(summary["data_family"])
                by_family[family]["rows"] += int(summary["rows"])
                by_family[family]["non_null_values"] += int(summary["non_null_values"])
                by_family[family]["source_ids"].add(source_id)

    normalized: dict[str, dict[str, Any]] = {}
    for family, stats in by_family.items():
        normalized[family] = {
            "rows": stats["rows"],
            "non_null_values": stats["non_null_values"],
            "source_ids": sorted(stats["source_ids"]),
        }
    return normalized


def _build_family_inventory(
    manifest: Mapping[str, Any],
    panel_family_stats: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    acquired_sources = [
        source
        for source in manifest["source_catalog"]
        if source["status"] == "acquired_and_role_admitted"
    ]
    source_ids_by_family: dict[str, list[str]] = defaultdict(list)
    for source in acquired_sources:
        for family in source["data_families"]:
            source_ids_by_family[str(family)].append(str(source["source_id"]))

    inventory: list[dict[str, Any]] = []
    for family in manifest["data_families"]:
        family_id = str(family["family_id"])
        measured = panel_family_stats.get(
            family_id, {"rows": 0, "non_null_values": 0, "source_ids": []}
        )
        admitted_source_ids = sorted(source_ids_by_family.get(family_id, []))
        inventory.append(
            {
                "family_id": family_id,
                "covered_by_admitted_source": bool(admitted_source_ids),
                "admitted_source_ids": admitted_source_ids,
                "current_vintage_panel_rows": int(measured["rows"]),
                "current_vintage_panel_non_null_values": int(
                    measured["non_null_values"]
                ),
                "current_vintage_panel_source_ids": list(measured["source_ids"]),
                "point_in_time_ready": False,
                "known_gap": KNOWN_GAPS.get(family_id, ""),
            }
        )
    return inventory


def _build_installed_sources(
    manifest: Mapping[str, Any],
    panel_stats: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    installed: list[dict[str, Any]] = []
    for source in manifest["source_catalog"]:
        if source["status"] != "acquired_and_role_admitted":
            continue
        source_id = str(source["source_id"])
        materialized = panel_stats.get(source_id, {})
        installed.append(
            {
                "source_id": source_id,
                "provider": str(source["provider"]),
                "tier": str(source["tier"]),
                "primary_grain": str(source["primary_grain"]),
                "data_families": list(source["data_families"]),
                "local_reference": str(source["local_reference"]),
                "materialized_panel_rows": int(materialized.get("row_count", 0)),
                "materialized_panel_non_null_values": int(
                    materialized.get("non_null_value_count", 0)
                ),
                "data_vintage_classification": str(
                    materialized.get(
                        "data_vintage_classification",
                        SOURCE_VINTAGE_FALLBACK,
                    )
                ),
            }
        )
    return installed


def _build_scorecards(
    *,
    atlas_manifest: Mapping[str, Any],
    data_bed_manifest: Mapping[str, Any],
    family_inventory: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    inventory_by_family = {item["family_id"]: item for item in family_inventory}
    records_by_id = {
        str(record["mechanism_id"]): record for record in atlas_manifest["records"]
    }
    cards: list[dict[str, Any]] = []
    for pack in data_bed_manifest["mechanism_test_packs"]:
        mechanism_id = str(pack["mechanism_id"])
        required = list(pack["required_data_families"])
        covered = [
            family
            for family in required
            if inventory_by_family[family]["covered_by_admitted_source"]
        ]
        missing = sorted(set(required) - set(covered))
        measured = [
            family
            for family in required
            if inventory_by_family[family]["current_vintage_panel_rows"] > 0
        ]
        source_counts = {
            family: len(inventory_by_family[family]["admitted_source_ids"])
            for family in required
        }
        average_sources = sum(source_counts.values()) / len(source_counts)
        data_family_score = _score_fraction(len(covered), len(required))
        panel_depth_score = _score_fraction(len(measured), len(required))
        source_diversity_score = max(1, min(5, round(average_sources)))
        if missing:
            test_readiness = min(2, data_family_score)
            readiness_state = "PARTIAL_DATA_COVERAGE_NEEDS_SOURCE_COMPLETION"
        else:
            test_readiness = min(
                4,
                max(
                    1,
                    round(
                        (
                            data_family_score
                            + panel_depth_score
                            + source_diversity_score
                        )
                        / 3
                    ),
                ),
            )
            readiness_state = "READY_FOR_FIRST_CURRENT_VINTAGE_MECHANISM_TEST"
        record = records_by_id[mechanism_id]
        family_gaps = [
            inventory_by_family[family]["known_gap"]
            for family in required
            if inventory_by_family[family]["known_gap"]
        ]
        limitations = [
            "Scorecard is source-coverage evidence, not a mechanism-effect result.",
            "All installed global panels are current-vintage; point-in-time forecast evidence remains zero.",
            "No candidate backtest, risk point, allocation, order or trade is authorized by this scorecard.",
            *family_gaps,
        ]
        cards.append(
            {
                "mechanism_id": mechanism_id,
                "mechanism_grade": "SEED_PRIOR",
                "readiness_state": readiness_state,
                "linked_v22_ideas": list(record["linked_v22_ideas"]),
                "required_data_families": required,
                "covered_data_families": covered,
                "missing_data_families": missing,
                "required_family_inventory": required,
                "installed_sources_by_family": {
                    family: inventory_by_family[family]["admitted_source_ids"]
                    for family in required
                },
                "scores": {
                    "causal_record_completeness_0_to_5": 5,
                    "data_family_coverage_0_to_5": data_family_score,
                    "current_vintage_panel_depth_0_to_5": panel_depth_score,
                    "installed_source_diversity_0_to_5": source_diversity_score,
                    "point_in_time_readiness_0_to_5": 0,
                    "mechanism_test_readiness_0_to_5": test_readiness,
                },
                "score_basis": "coverage_readiness_only_no_mechanism_effect_claim",
                "capital_authority": False,
                "limitations": limitations,
                "next_test_pack": str(pack["test_goal"]),
            }
        )
    return cards


def _build_payload() -> dict[str, Any]:
    atlas_manifest = atlas.load_mechanism_atlas_manifest()
    data_bed_manifest = data_bed.load_layer1_data_bed_manifest()
    receipts = {
        "world_bank_wdi": wdi_panel.load_wdi_panel_receipt(),
        "imf_weo_sdmx": imf_weo_panel.load_imf_weo_panel_receipt(),
        "bis_data_portal": bis_panel.load_bis_selected_panel_receipt(),
    }
    panel_stats = _source_receipt_stats()
    panel_family_stats = _panel_stats_by_family(panel_stats, receipts)
    family_inventory = _build_family_inventory(data_bed_manifest, panel_family_stats)
    installed_sources = _build_installed_sources(data_bed_manifest, panel_stats)
    cards = _build_scorecards(
        atlas_manifest=atlas_manifest,
        data_bed_manifest=data_bed_manifest,
        family_inventory=family_inventory,
    )
    ready_count = sum(
        1
        for card in cards
        if card["readiness_state"] == "READY_FOR_FIRST_CURRENT_VINTAGE_MECHANISM_TEST"
    )
    return {
        "schema_version": scorecards_policy.SCHEMA_VERSION,
        "artifact": scorecards_policy.ARTIFACT,
        "as_of_date": "2026-08-19",
        "owner_profile_id": scorecards_policy.OWNER_PROFILE_ID,
        "status": scorecards_policy.SCORECARD_STATUS,
        "authority": scorecards_policy.SCORECARD_AUTHORITY,
        "policy": scorecards_policy.SCORECARD_POLICY,
        "input_references": {
            "mechanism_atlas_manifest": _file_reference(atlas.DEFAULT_MANIFEST_PATH),
            "data_bed_manifest": _file_reference(data_bed.DEFAULT_MANIFEST_PATH),
            "wdi_receipt": _file_reference(wdi_panel.DEFAULT_RECEIPT_PATH),
            "imf_weo_receipt": _file_reference(imf_weo_panel.DEFAULT_RECEIPT_PATH),
            "bis_selected_receipt": _file_reference(bis_panel.DEFAULT_RECEIPT_PATH),
        },
        "installed_data_sources": installed_sources,
        "family_inventory": family_inventory,
        "panel_summaries": [
            panel_stats["world_bank_wdi"],
            panel_stats["imf_weo_sdmx"],
            panel_stats["bis_data_portal"],
        ],
        "scorecards": cards,
        "aggregate_readiness": {
            "mechanism_count": len(cards),
            "ready_for_current_vintage_test_count": ready_count,
            "partial_data_coverage_count": len(cards) - ready_count,
            "all_mechanisms_remain_seed_prior": True,
            "capital_authority_present": False,
            "installed_source_count": len(installed_sources),
            "current_vintage_panel_source_count": len(panel_stats),
        },
        "next_actions": [
            "Run the first current-vintage mechanism test packs against WDI, IMF WEO, BIS and admitted local return sources.",
            "Complete IMF IFS/DataMapper rate, FX and financial source census before any rate-sensitive forecast rule is considered.",
            "Decide whether global investable return, valuation, flow and holdings data require paid-source budget for expression-level tests.",
        ],
    }


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    lines = [
        "# V22 Layer 1 Mechanism Scorecards V1",
        "",
        f"**Date:** {payload['as_of_date']}",
        "",
        "**Status:** Coverage readiness only. No mechanism-effect claim, forecast-skill claim, candidate admission, allocation or trading authority.",
        "",
        "## Installed Data Panels",
        "",
        "| Source | Families | Rows | Observed values | Coverage |",
        "|---|---|---:|---:|---|",
    ]
    for panel in payload["panel_summaries"]:
        lines.append(
            "| {source} | {families} | {rows:,} | {values:,} | {coverage} |".format(
                source=panel["source_id"],
                families=", ".join(panel["data_families"]),
                rows=panel["row_count"],
                values=panel["non_null_value_count"],
                coverage=panel["period_coverage"],
            )
        )
    lines.extend(
        [
            "",
            "## Mechanism Readiness",
            "",
            "| Mechanism | State | Data coverage | Panel depth | Test readiness | Grade |",
            "|---|---|---:|---:|---:|---|",
        ]
    )
    for card in payload["scorecards"]:
        scores = card["scores"]
        lines.append(
            "| {mechanism} | {state} | {coverage} | {depth} | {readiness} | {grade} |".format(
                mechanism=card["mechanism_id"],
                state=card["readiness_state"],
                coverage=scores["data_family_coverage_0_to_5"],
                depth=scores["current_vintage_panel_depth_0_to_5"],
                readiness=scores["mechanism_test_readiness_0_to_5"],
                grade=card["mechanism_grade"],
            )
        )
    lines.extend(
        [
            "",
            "## Boundary",
            "",
            "- Every mechanism remains `SEED_PRIOR` until statistical mechanism-effect tests are run.",
            "- Point-in-time readiness is `0/5` for every mechanism.",
            "- These scorecards can prioritize research; they cannot authorize pilots, risk points, allocations, orders or trades.",
            "",
            "## Next Actions",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in payload["next_actions"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    payload = _build_payload()
    issues = scorecards_policy.validate_mechanism_scorecards(payload)
    if issues:
        raise SystemExit("; ".join(issues))
    _write_json(OUTPUT_JSON, payload)
    _write_markdown(OUTPUT_MD, payload)
    print(
        json.dumps(
            {
                "output_json": _safe_relative(OUTPUT_JSON),
                "output_markdown": _safe_relative(OUTPUT_MD),
                "mechanism_count": len(payload["scorecards"]),
                "ready_for_current_vintage_test_count": payload[
                    "aggregate_readiness"
                ]["ready_for_current_vintage_test_count"],
                "capital_authority_present": payload["aggregate_readiness"][
                    "capital_authority_present"
                ],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
