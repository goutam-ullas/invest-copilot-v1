#!/usr/bin/env python3
"""Run the one-shot V14 L3 Netherlands-base deep-tail transport sensitivity."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy import d4g_global_composite as d4g  # noqa: E402
from app.fund_policy.d4g_global_feasibility import REQUIRED_FIELDS  # noqa: E402
from app.fund_policy.deep_tail_transport_v1 import (  # noqa: E402
    SLEEVES,
    compound,
    convert_usd_nominal_to_nld_real,
    episode_result,
    nominal_to_real,
    select_positive_correlation_worst_window,
)
from scripts.run_d4_deep_history_outcomes_v4 import load_aqr, load_world_bank_gold  # noqa: E402


OWNER = "pilot_project_owner_personal_fund"
PRIVATE = API / ".fund-account-truth" / OWNER
JST = PRIVATE / "d4-source-data/JSTdatasetR6.dta"
AQR = PRIVATE / "d4-extended-sources-v1/aqr_commodities/commodities-long-run-monthly.xlsx"
GOLD = PRIVATE / "d4-extended-sources-v1/world_bank_gold/CMO-Historical-Data-Monthly.xlsx"
WEIGHTS = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json"
PREREG = ROOT / "docs/fund/v14-l3-deep-tail-transport-preregistration-v1-2026-08-21.md"
JSON_OUT = ROOT / "docs/fund/v14-l3-deep-tail-transport-result-v1-2026-08-21.json"
CSV_OUT = ROOT / "docs/fund/v14-l3-deep-tail-frontier-episodes-v1-2026-08-21.csv"
MEMO_OUT = ROOT / "docs/fund/v14-l3-deep-tail-transport-result-v1-2026-08-21.md"

EXPECTED_SHA = {
    JST: "b0ebb74a8d1b5b1bc9033fc46a6dcc578736afff8ce1e1086b7840f2649e79b3",
    AQR: "eeb89c65fa7dca2bfbbebb7af2cbecade7b470d6a4da52883e9413a162b5fe75",
    GOLD: "bd89b83eeceadaecb803018c104f76b316d2df3fae28ef7afde48021100c7e11",
    WEIGHTS: "a2be2f17fb520cf680198c464b2bcf8cb947139ce775173935ff905c9dd12f08",
    PREREG: "f4ce7a00f34b3861670ea2726e2e55a18cf973d4bbf4c26f4b41cd2b5fa4cafc",
}
EVIDENCE_BINDINGS = (
    ROOT / "docs/fund/d4-final-source-admission-disposition-2026-08-15.md",
    ROOT / "docs/fund/d4-source-content-sanity-v1-independent-review-2026-08-15.md",
    ROOT / "docs/fund/d4-deep-history-outcome-v4-terminal-independent-review-2026-08-15.md",
    ROOT / "docs/fund/d4g-stage1-global-composite-terminal-independent-review-2026-08-15.md",
    ROOT / "docs/fund/d4-return-convention-reconciliation-gate-2026-08-15.md",
    ROOT / "docs/fund/d4-return-convention-reconciliation-gate-independent-review-2026-08-15.md",
    ROOT / "services/api/app/fund_policy/deep_tail_transport_v1.py",
    ROOT / "services/api/scripts/run_v14_l3_deep_tail_transport_v1.py",
    ROOT / "services/api/tests/test_deep_tail_transport_v1.py",
    ROOT / "docs/fund/v14-l3-independent-adversarial-review-v1-2026-08-21.md",
)

EPISODES = {
    "STAGFLATION_1973_74": [1973, 1974],
    "BOND_SHOCK_1994": [1994],
    "GFC_2008_09": [2008, 2009],
}
PARTIAL_EPISODES = {
    "DEFLATION_1930_32": [1930, 1931, 1932],
    "POSTWAR_INFLATION_1946_48": [1946, 1947, 1948],
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_bindings() -> None:
    for path, expected in EXPECTED_SHA.items():
        actual = sha(path)
        if actual != expected:
            raise ValueError(f"bound input differs: {path.name}: {actual}")


def load_jst() -> tuple[dict[tuple[str, int], dict[str, Any]], list[dict[str, Any]], list[str]]:
    frame = pd.read_stata(JST, columns=list(REQUIRED_FIELDS), convert_categoricals=False)
    frame = frame.where(pd.notna(frame), None)
    records = [{field: row[field] for field in REQUIRED_FIELDS} for row in frame.to_dict("records")]
    lookup, countries, _ = d4g._load(records)
    probe_weights = {"PROBE": (1.0, 0.0, 0.0)}
    panel = d4g._panel_series(
        lookup, countries, probe_weights, "AVAILABILITY_CONDITIONED", (1880, 2020)
    )
    return lookup, panel, countries


def build_annual_real_sleeves() -> tuple[dict[int, dict[str, float]], dict[str, Any]]:
    lookup, global_panel, countries = load_jst()
    aqr = load_aqr(AQR)
    gold = load_world_bank_gold(GOLD)
    output: dict[int, dict[str, float]] = {}
    commodity_rows = []
    gold_rows = []
    for row in global_panel:
        year = int(row["year"])
        inflation = float(row["nld_inflation"])
        current_nld, prior_nld = lookup.get(("NLD", year)), lookup.get(("NLD", year - 1))
        current_usa, prior_usa = lookup.get(("USA", year)), lookup.get(("USA", year - 1))
        core = {
            "global_equity": nominal_to_real(float(row["components"]["eq_tr"]), inflation),
            "nominal_bonds": nominal_to_real(float(row["components"]["bond_tr"]), inflation),
            "cash": nominal_to_real(float(row["nld_bill"]), inflation),
        }
        output[year] = core
        if (
            current_nld is None or prior_nld is None or current_usa is None or prior_usa is None
            or any(value is None for value in (
                current_nld["xrusd"], prior_nld["xrusd"],
                current_usa["xrusd"], prior_usa["xrusd"],
            ))
        ):
            continue
        fx_factor = (
            (float(current_nld["xrusd"]) / float(current_usa["xrusd"]))
            / (float(prior_nld["xrusd"]) / float(prior_usa["xrusd"]))
        )
        if year in aqr and current_usa["bill_rate"] is not None:
            commodity_usd_total = (1 + float(aqr[year])) * (1 + float(current_usa["bill_rate"])) - 1
            commodity_usd_additive = float(aqr[year]) + float(current_usa["bill_rate"])
            commodity_real = convert_usd_nominal_to_nld_real(commodity_usd_total, fx_factor, inflation)
            commodity_additive_real = convert_usd_nominal_to_nld_real(commodity_usd_additive, fx_factor, inflation)
            output[year]["broad_commodities"] = commodity_real
            output[year]["broad_commodities_additive_sensitivity"] = commodity_additive_real
            commodity_rows.append({
                "year": year, "nld_inflation": inflation,
                "nld_currency_per_usd_change_factor": fx_factor,
                "aqr_excess_return": float(aqr[year]),
                "usa_bill_rate_proxy": float(current_usa["bill_rate"]),
                "commodity_usd_collateralized_proxy": commodity_usd_total,
                "commodity_usd_additive_sensitivity": commodity_usd_additive,
                "commodity_nld_real": commodity_real,
                "commodity_additive_nld_real": commodity_additive_real,
            })
        if year in gold:
            gold_real = convert_usd_nominal_to_nld_real(float(gold[year]), fx_factor, inflation)
            output[year]["gold"] = gold_real
            gold_rows.append({
                "year": year, "nld_inflation": inflation,
                "nld_currency_per_usd_change_factor": fx_factor,
                "gold_usd_spot_price_change": float(gold[year]),
                "gold_nld_real": gold_real,
            })
    if commodity_rows[0]["year"] != 1880 or commodity_rows[-1]["year"] != 2020:
        raise ValueError("commodity conversion coverage differs")
    if gold_rows[0]["year"] != 1961 or gold_rows[-1]["year"] != 2020:
        raise ValueError("gold conversion coverage differs")
    def field_sanity(rows: list[dict[str, float]], field: str) -> dict[str, Any]:
        values = [(float(row[field]), int(row["year"])) for row in rows]
        minimum = min(values)
        maximum = max(values)
        return {
            "minimum": {"value": minimum[0], "year": minimum[1]},
            "maximum": {"value": maximum[0], "year": maximum[1]},
            "negative": sum(value < 0 for value, _ in values),
            "zero": sum(value == 0 for value, _ in values),
            "positive": sum(value > 0 for value, _ in values),
        }

    def sanity(rows: list[dict[str, float]], fields: tuple[str, ...]) -> dict[str, Any]:
        return {
            "count": len(rows), "first_year": rows[0]["year"], "last_year": rows[-1]["year"],
            "first_three": rows[:3], "last_three": rows[-3:],
            "fields": {field: field_sanity(rows, field) for field in fields},
        }
    inflation_rows = [{"year": int(row["year"]), "nld_inflation": float(row["nld_inflation"])} for row in global_panel]
    membership_rows = [{"year": int(row["year"]), "members": list(row["members"])} for row in global_panel]
    all_years = list(range(min(output), max(output) + 1))
    return output, {
        "commodity": sanity(commodity_rows, ("nld_inflation", "nld_currency_per_usd_change_factor", "aqr_excess_return", "usa_bill_rate_proxy", "commodity_usd_collateralized_proxy", "commodity_usd_additive_sensitivity", "commodity_nld_real", "commodity_additive_nld_real")),
        "gold": sanity(gold_rows, ("nld_inflation", "nld_currency_per_usd_change_factor", "gold_usd_spot_price_change", "gold_nld_real")),
        "core_sleeves": {
            sleeve: {
                "count": len([year for year in output if sleeve in output[year]]),
                "minimum": min((output[year][sleeve], year) for year in output if sleeve in output[year]),
                "maximum": max((output[year][sleeve], year) for year in output if sleeve in output[year]),
                "negative": sum(output[year][sleeve] < 0 for year in output if sleeve in output[year]),
                "zero": sum(output[year][sleeve] == 0 for year in output if sleeve in output[year]),
                "positive": sum(output[year][sleeve] > 0 for year in output if sleeve in output[year]),
            }
            for sleeve in ("global_equity", "nominal_bonds", "cash")
        },
        "dutch_inflation": sanity(inflation_rows, ("nld_inflation",)),
        "country_memberships": {
            "eligible_country_universe": countries,
            "first_three": membership_rows[:3],
            "last_three": membership_rows[-3:],
            "minimum_count": min(len(row["members"]) for row in membership_rows),
            "maximum_count": max(len(row["members"]) for row in membership_rows),
            "by_year": {str(row["year"]): row["members"] for row in membership_rows},
        },
        "missingness": {
            sleeve: {
                "present_count": sum(sleeve in output[year] for year in all_years),
                "missing_count": sum(sleeve not in output[year] for year in all_years),
                "missing_years": [year for year in all_years if sleeve not in output[year]],
            }
            for sleeve in (*SLEEVES, "broad_commodities_additive_sensitivity")
        },
    }


def cumulative_sleeves(rows: dict[int, dict[str, float]], years: list[int]) -> dict[str, float | None]:
    result: dict[str, float | None] = {}
    for sleeve in SLEEVES:
        if sleeve == "inflation_linked_bonds":
            result[sleeve] = None
        elif all(year in rows and sleeve in rows[year] for year in years):
            result[sleeve] = compound([rows[year][sleeve] for year in years])
        else:
            result[sleeve] = None
    return result


def main() -> None:
    check_bindings()
    annual, content_sanity = build_annual_real_sleeves()
    weights_doc = json.loads(WEIGHTS.read_text())
    point_weights = {
        point: {sleeve: float(item["weights"][sleeve]) for sleeve in SLEEVES}
        for point, item in weights_doc["points"].items()
    }
    selected = select_positive_correlation_worst_window(annual)
    episodes = {**EPISODES, "POSITIVE_CORRELATION_WORST_3Y": selected["years"]}
    results = {}
    table_rows = []
    for episode, years in episodes.items():
        sleeve_cumulative = cumulative_sleeves(annual, years)
        results[episode] = {
            "status": "COMPLETE_SIX_SLEEVE_PROXY_SCENARIO_SET",
            "years": years,
            "sleeve_cumulative_real_returns": sleeve_cumulative,
            "points": {},
        }
        for point, weights in point_weights.items():
            nominal = episode_result(annual, years, weights, linker_mode="NOMINAL_BOND_PROXY")
            principal = episode_result(annual, years, weights, linker_mode="ZERO_REAL_PRINCIPAL_PROXY")
            additive_rows = {
                year: {**annual[year], "broad_commodities": annual[year]["broad_commodities_additive_sensitivity"]}
                for year in years
            }
            additive_nominal = episode_result(additive_rows, years, weights, linker_mode="NOMINAL_BOND_PROXY")
            additive_principal = episode_result(additive_rows, years, weights, linker_mode="ZERO_REAL_PRINCIPAL_PROXY")
            results[episode]["points"][point] = {
                "NOMINAL_BOND_SCENARIO": nominal,
                "ZERO_REAL_PRINCIPAL_SCENARIO": principal,
                "signed_linker_mapping_effect": principal["cumulative_real_return"] - nominal["cumulative_real_return"],
                "linker_scenario_spread": abs(principal["cumulative_real_return"] - nominal["cumulative_real_return"]),
                "commodity_additive_annual_sensitivity": {
                    "NOMINAL_BOND_SCENARIO": additive_nominal["cumulative_real_return"],
                    "ZERO_REAL_PRINCIPAL_SCENARIO": additive_principal["cumulative_real_return"],
                    "difference_from_product_bridge_nominal_bond_scenario": additive_nominal["cumulative_real_return"] - nominal["cumulative_real_return"],
                    "difference_from_product_bridge_zero_real_scenario": additive_principal["cumulative_real_return"] - principal["cumulative_real_return"],
                },
            }
            table_rows.append({
                "episode": episode,
                "years": "-".join(str(year) for year in years),
                "point": point,
                "nominal_bond_linker_proxy_real_return": nominal["cumulative_real_return"],
                "zero_real_principal_linker_proxy_real_return": principal["cumulative_real_return"],
                "signed_linker_mapping_effect": principal["cumulative_real_return"] - nominal["cumulative_real_return"],
                "linker_scenario_spread": abs(principal["cumulative_real_return"] - nominal["cumulative_real_return"]),
                "commodity_additive_sensitivity_nominal_bond_scenario": additive_nominal["cumulative_real_return"],
                "commodity_additive_difference": additive_nominal["cumulative_real_return"] - nominal["cumulative_real_return"],
            })
    partial = {
        episode: {
            "status": "PARTIAL_CORE_ONLY_NO_SIX_SLEEVE_RESULT",
            "years": years,
            "available_sleeve_cumulative_real_returns": cumulative_sleeves(annual, years),
            "missing_required_sleeves": [
                sleeve for sleeve in ("global_equity", "nominal_bonds", "gold", "broad_commodities", "cash")
                if any(year not in annual or sleeve not in annual[year] for year in years)
            ],
        }
        for episode, years in PARTIAL_EPISODES.items()
    }
    content_sanity["consumed_episode_source_rows"] = {
        episode: [
            {
                "year": year,
                "members": content_sanity["country_memberships"]["by_year"][str(year)],
                "annual_real_sleeves": annual[year],
            }
            for year in years
        ]
        for episode, years in episodes.items()
    }
    with CSV_OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=table_rows[0].keys())
        writer.writeheader()
        writer.writerows(table_rows)
    bindings = {str(path.relative_to(ROOT)): actual for path, actual in ((path, sha(path)) for path in EXPECTED_SHA)}
    result = {
        "schema_version": "1.0",
        "artifact": "v14_l3_deep_tail_transport_v1",
        "status": "HISTORICAL_PROXY_STRESS_SCENARIO_SET_REMEDIATED",
        "claim_label": "HISTORICAL_PROXY_STRESS_SCENARIO_SET",
        "superseded_pre_review_result_sha256_informational_unverifiable": "23f18426e0f8cea644150e013a8604b42eab4ea4fd112ebcb37328443c83d95a",
        "correction": "commodity translation no longer depends on gold-source availability; linker width is absolute and signed effect is separate",
        "common_convention": "annual_Netherlands_base_unhedged_real_total_return_proxy_before_cost_and_tax",
        "complete_episodes": results,
        "partial_episodes": partial,
        "positive_correlation_selection": selected,
        "content_sanity": content_sanity,
        "bindings": {**bindings, **{str(path.relative_to(ROOT)): sha(path) for path in EVIDENCE_BINDINGS}},
        "output_csv": {"path": str(CSV_OUT.relative_to(ROOT)), "sha256": sha(CSV_OUT)},
        "separate_unpooled_references": {
            "country_local_disasters": "docs/fund/d4-deep-history-outcome-v4-result-2026-08-15.md",
            "us_equity_cross_check": "Ken French panel in the D4 V4 private result",
        },
        "limitations": [
            "non_PIT_current_vintage_historical_reconstruction",
            "changing_country_availability_global_proxy",
            "commodity_collateral_is_US_bill_rate_proxy",
            "commodity_product_bridge_is_sensitivity_not_established_total_return_identity",
            "gold_is_spot_price_without_ETC_fee",
            "inflation_linked_bonds_are_two_scenarios_not_bounds_or_observations",
            "annual_timing_proxy_mixes_within_year_source_conventions",
            "named_stresses_have_no_occurrence_probability",
            "not_exact_current_instruments",
        ],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    JSON_OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    lines = [
        "# V14 L3 Deep-Tail Transport Result v1", "",
        "**Status:** historical proxy stress-scenario set; narrow review remediation applied. No probability or portfolio authority.", "",
        "All figures are cumulative Netherlands-base real-return proxies. The two columns are declared linker scenarios, not bounds; actual linker outcomes may fall outside them.", "",
        "| Episode | Point | Linker follows nominal-bond scenario | Linker zero-real scenario | Scenario spread |",
        "|---|---|---:|---:|---:|",
    ]
    for row in table_rows:
        lines.append(
            f"| {row['episode']} ({row['years']}) | {row['point']} | "
            f"{row['nominal_bond_linker_proxy_real_return']:.1%} | "
            f"{row['zero_real_principal_linker_proxy_real_return']:.1%} | "
            f"{row['linker_scenario_spread']:.1%} |"
        )
    lines += ["", "## Incomplete Older Episodes", ""]
    for episode, item in partial.items():
        lines.append(f"- `{episode}`: no six-sleeve number; missing {', '.join(item['missing_required_sleeves'])}.")
    lines += [
        "", "## Boundary", "",
        "These are historical proxy stresses, not forecasts or calibrated probabilities. Commodity collateralization uses a declared annual product sensitivity and publishes an additive sensitivity; neither is an exact self-financing history. Annual source timing is approximate. Deep means are not imported into current expected returns. Country-local disasters and the Ken French U.S. equity tail remain separate cross-checks. No frontier point is selected.",
        "", "No allocation, deployment, orders, or trades are authorized.", "",
    ]
    MEMO_OUT.write_text("\n".join(lines))
    print(json.dumps({
        "status": result["status"],
        "positive_correlation_years": selected["years"],
        "result_sha256": sha(JSON_OUT),
        "csv_sha256": sha(CSV_OUT),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
