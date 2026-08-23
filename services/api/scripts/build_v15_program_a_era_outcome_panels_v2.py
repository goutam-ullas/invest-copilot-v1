#!/usr/bin/env python3
"""Build the two Program A v2 era-available six-sleeve outcome panels."""

from __future__ import annotations

import csv
from datetime import date
import hashlib
import io
import json
import math
from pathlib import Path
import sys

import openpyxl

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.exact_outcome_panel import policy_currency_rows, read_level_csv  # noqa: E402
from app.fund_policy.extended_outcome_panel import monthly_level_returns  # noqa: E402
from app.fund_policy.pre_inception_proxy_evidence import canonical_csv_bytes  # noqa: E402
from app.fund_policy.v15_era_outcome_panel_v2 import (  # noqa: E402
    duration_returns, eonia_monthly_returns, equity_eur_returns, level_returns,
    linker_model_returns, monthly_last, spf_long_term_inflation,
)


OWNER = API / ".fund-account-truth/pilot_project_owner_personal_fund"
SOURCE = OWNER / "v15-program-a-era-sources-v2"
SOURCE_RECEIPT = ROOT / "docs/fund/v15-program-a-era-source-acquisition-receipt-v2-2026-08-21.json"
OUTPUT = OWNER / "v15-program-a-era-outcomes-v2"
PUBLIC_RECEIPT = ROOT / "docs/fund/v15-program-a-era-outcome-panel-receipt-v2-2026-08-21.json"
FX = OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
EONIA = OWNER / "d4-extended-sources-v1/ecb_cash/eonia.csv"
AQR = OWNER / "d4-extended-sources-v1/aqr_commodities/commodities-long-run-monthly.xlsx"
GOLD = OWNER / "d4-extended-sources-v1/world_bank_gold/CMO-Historical-Data-Monthly.xlsx"
EXACT_CORE = OWNER / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
ISSUER = OWNER / "issuer-market-data"

SLEEVES = ("global_equity", "nominal_government_bonds", "inflation_linked_bonds", "gold", "broad_commodities", "cash")
PANELS = ("preferred_where_available", "conservative_fallback")
FIELDS = ("panel", "month", *(f"return_{sleeve}" for sleeve in SLEEVES), *(f"source_{sleeve}" for sleeve in SLEEVES))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def aqr_monthly(path: Path) -> dict[str, float]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        sheet = workbook["Commodities for the Long Run"]
        if sheet.cell(11, 2).value != "Excess return of equal-weight commodities portfolio":
            raise ValueError("AQR commodity identity differs")
        result = {}
        for raw_date, raw_value in sheet.iter_rows(min_row=12, min_col=1, max_col=2, values_only=True):
            if raw_date is None and raw_value is None:
                continue
            observed = raw_date.date() if hasattr(raw_date, "date") else date.fromisoformat(str(raw_date))
            value = float(raw_value)
            month = observed.strftime("%Y-%m")
            if month in result or not math.isfinite(value) or value <= -1:
                raise ValueError("AQR commodity observation is invalid")
            result[month] = value
        return result
    finally:
        workbook.close()


def gold_usd_levels(path: Path) -> dict[str, float]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        sheet = workbook["Monthly Prices"]
        columns = [cell.column for cell in sheet[5] if cell.value == "Gold"]
        if len(columns) != 1:
            raise ValueError("World Bank gold identity differs")
        column = columns[0]
        result = {}
        for row in sheet.iter_rows(min_row=7, min_col=1, max_col=column, values_only=True):
            token, raw_value = row[0], row[column - 1]
            if token is None and raw_value is None:
                continue
            if not isinstance(token, str) or len(token) != 7 or token[4] != "M":
                raise ValueError("World Bank gold month differs")
            month = f"{token[:4]}-{token[5:]}"
            value = float(raw_value)
            if month in result or not math.isfinite(value) or value <= 0:
                raise ValueError("World Bank gold value is invalid")
            result[month] = value
        return result
    finally:
        workbook.close()


def exact_monthly(instrument: str, currency: str, fx_rows: list[dict[str, str]]) -> dict[str, float]:
    path = ISSUER / f"{instrument}-history.csv"
    levels = policy_currency_rows(read_level_csv(path), source_currency=currency, fx_rows=fx_rows)
    return {month: float(item["return"]) for month, item in monthly_level_returns(levels).items()}


def numeric_summary(values: list[float]) -> dict[str, object]:
    return {
        "count": len(values), "minimum": min(values), "maximum": max(values),
        "negative": sum(value < 0 for value in values),
        "zero": sum(value == 0 for value in values),
        "positive": sum(value > 0 for value in values),
    }


def calendar_months(first: str, last: str) -> list[str]:
    year, month = (int(part) for part in first.split("-"))
    end_year, end_month = (int(part) for part in last.split("-"))
    output = []
    while (year, month) <= (end_year, end_month):
        output.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return output


def main() -> int:
    if OUTPUT.exists() or PUBLIC_RECEIPT.exists():
        raise FileExistsError("Program A v2 outcome panels are write-once")
    source_receipt = json.loads(SOURCE_RECEIPT.read_text())
    for name, binding in source_receipt["bindings"].items():
        if sha(SOURCE / name) != binding["sha256"]:
            raise ValueError(f"Program A source hash differs: {name}")

    fx_rows = read_csv(FX)
    equity = equity_eur_returns(read_csv(SOURCE / "owner-equity-total-return.csv"), fx_rows)
    nominal_rows = read_csv(SOURCE / "euro-nominal-10y.csv")
    nominal_yields = {row["observation_date"][:7]: float(row["IRLTLT01EZM156N"]) for row in nominal_rows if row["IRLTLT01EZM156N"] not in ("", ".")}
    nominal_model = duration_returns(nominal_yields)
    hicp_levels = {row["TIME_PERIOD"]: float(row["OBS_VALUE"]) for row in read_csv(SOURCE / "euro-hicp.csv")}
    spf = spf_long_term_inflation(str(SOURCE / "ecb-spf.zip"))
    linker_model = linker_model_returns(nominal_yields, spf, hicp_levels)
    cash_model = eonia_monthly_returns(read_csv(EONIA))
    commodity_excess = aqr_monthly(AQR)
    commodity_model = {month: (1.0 + value) * (1.0 + cash_model[month]) - 1.0 for month, value in commodity_excess.items() if month in cash_model}
    fx_monthly = monthly_last(fx_rows, "date", "value")
    gold_eur_levels = {month: value / fx_monthly[month] for month, value in gold_usd_levels(GOLD).items() if month in fx_monthly}
    gold_model = {month: (1.0 + value) * (1.0 - 0.005 / 12.0) - 1.0 for month, value in level_returns(gold_eur_levels).items()}

    exact = {
        "nominal_government_bonds": exact_monthly("nominal-government-bonds-ishares-core-eur", "EUR", fx_rows),
        "inflation_linked_bonds": exact_monthly("inflation-bonds-ishares-eur-linked", "EUR", fx_rows),
        "broad_commodities": exact_monthly("commodities-ishares-diversified-swap-de", "EUR", fx_rows),
        "cash": exact_monthly("cash-xtrackers-eur-overnight-1c", "EUR", fx_rows),
    }
    exact_core = {row["month"]: row for row in read_csv(EXACT_CORE)}
    switch = {"nominal_government_bonds": "2010-01", "inflation_linked_bonds": "2006-01", "broad_commodities": "2008-01", "cash": "2008-01"}
    rows = []
    months = calendar_months("2002-02", "2026-07")
    for panel in PANELS:
        for month in months:
            row: dict[str, object] = {"panel": panel, "month": month}
            if month >= "2012-01":
                current = exact_core[month]
                for sleeve in SLEEVES:
                    row[f"return_{sleeve}"] = float(current[f"return_{sleeve}"])
                    row[f"source_{sleeve}"] = "accepted_exact_core_v2"
            else:
                row["return_global_equity"] = equity[month]
                row["source_global_equity"] = "SPY_EFA_then_EEM_EUR"
                row["return_gold"] = gold_model[month]
                row["source_gold"] = "World_Bank_spot_gold_EUR_minus_50bp"
                for sleeve, model in (("nominal_government_bonds", nominal_model), ("broad_commodities", commodity_model), ("cash", cash_model)):
                    use_exact = month >= switch[sleeve]
                    row[f"return_{sleeve}"] = exact[sleeve][month] if use_exact else model[month]
                    row[f"source_{sleeve}"] = "exact_current_product" if use_exact else "era_proxy"
                if month >= switch["inflation_linked_bonds"]:
                    row["return_inflation_linked_bonds"] = exact["inflation_linked_bonds"][month]
                    row["source_inflation_linked_bonds"] = "exact_current_product"
                elif panel == "preferred_where_available":
                    row["return_inflation_linked_bonds"] = linker_model[month]
                    row["source_inflation_linked_bonds"] = "SPF_real_yield_duration_plus_HICP"
                else:
                    row["return_inflation_linked_bonds"] = nominal_model[month]
                    row["source_inflation_linked_bonds"] = "nominal_bond_conservative_fallback"
            for sleeve in SLEEVES:
                value = float(row[f"return_{sleeve}"])
                if not math.isfinite(value) or value <= -1:
                    raise ValueError(f"invalid {sleeve} return at {panel} {month}")
            rows.append(row)
    expected = len(months) * len(PANELS)
    if len(rows) != expected or months[0] != "2002-02" or months[-1] != "2026-07":
        raise ValueError("Program A panel dimensions differ")
    panel_bytes = canonical_csv_bytes(rows, FIELDS)
    lineage = {
        "schema_version": "1.0", "artifact": "v15_program_a_era_outcome_panels_v2",
        "panels": list(PANELS), "first_month": months[0], "last_month": months[-1],
        "months_per_panel": len(months), "row_count": len(rows),
        "panel_sha256": hashlib.sha256(panel_bytes).hexdigest(),
        "bindings": {
            "source_receipt_sha256": sha(SOURCE_RECEIPT), "fx_sha256": sha(FX),
            "eonia_sha256": sha(EONIA), "aqr_sha256": sha(AQR), "gold_sha256": sha(GOLD),
            "exact_core_sha256": sha(EXACT_CORE),
        },
        "content_sanity": {
            panel: {sleeve: numeric_summary([float(row[f"return_{sleeve}"]) for row in rows if row["panel"] == panel]) for sleeve in SLEEVES}
            for panel in PANELS
        },
        "limitations": [
            "commodity history before 2008 uses AQR excess return plus EONIA collateral rather than S&P_GSCI_total_return",
            "preferred linker history before 2006 is a duration model using nominal yield less PIT_SPF_long_term_inflation plus HICP indexation",
            "conservative linker history before 2006 equals the nominal sovereign proxy",
            "historical products transition only at the declared January boundary",
        ],
        "authority": {"research": True, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUTPUT.mkdir(mode=0o700, parents=True)
    (OUTPUT / "era-outcome-panels.csv").write_bytes(panel_bytes)
    (OUTPUT / "lineage.json").write_text(json.dumps(lineage, indent=2, sort_keys=True) + "\n")
    PUBLIC_RECEIPT.write_text(json.dumps({**lineage, "contains_economic_values": False}, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": "COMPLETE", "rows": len(rows), "months_per_panel": len(months), "panel_sha256": lineage["panel_sha256"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
