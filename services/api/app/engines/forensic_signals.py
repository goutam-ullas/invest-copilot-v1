# app/engines/forensic_signals.py
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------
FORENSIC_SIGNALS_ENABLED = os.getenv("FORENSIC_SIGNALS_ENABLED", "1").lower() in ("1", "true", "yes")
FORENSIC_DEPTH_ENABLED = os.getenv("FORENSIC_DEPTH_ENABLED", "1").lower() in ("1", "true", "yes")

# ---------------------------------------------------------------------------
# XBRL concept priority lists
# ---------------------------------------------------------------------------
REVENUE_CONCEPTS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
]
RECEIVABLES_CONCEPTS = ["AccountsReceivableNetCurrent"]
COGS_CONCEPTS = ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"]
PPE_CONCEPTS = ["PropertyPlantAndEquipmentNet"]
TOTAL_ASSETS_CONCEPTS = ["Assets"]
CURRENT_ASSETS_CONCEPTS = ["AssetsCurrent"]
CURRENT_LIAB_CONCEPTS = ["LiabilitiesCurrent"]
LT_DEBT_CONCEPTS = ["LongTermDebt", "LongTermDebtNoncurrent"]
DEPRECIATION_CONCEPTS = ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"]
SGA_CONCEPTS = ["SellingGeneralAndAdministrativeExpense"]
CFO_CONCEPTS = ["NetCashProvidedByUsedInOperatingActivities"]
NET_INCOME_CONCEPTS = ["NetIncomeLoss", "ProfitLoss"]
GROSS_PROFIT_CONCEPTS = ["GrossProfit"]
CAPEX_CONCEPTS = ["PaymentsToAcquirePropertyPlantAndEquipment"]
SHARES_CONCEPTS = ["CommonStockSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"]
DILUTED_SHARES_CONCEPTS = [
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingDiluted",
]
CASH_CONCEPTS = ["CashAndCashEquivalentsAtCarryingValue"]
SHORT_DEBT_CONCEPTS = ["ShortTermBorrowings", "LongTermDebtCurrent", "CommercialPaper"]
GOODWILL_CONCEPTS = ["Goodwill"]
INVENTORY_CONCEPTS = ["InventoryNet"]
DEFERRED_REVENUE_CONCEPTS = ["ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"]
DIVIDENDS_CONCEPTS = ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"]
BUYBACK_CONCEPTS = [
    "PaymentsForRepurchaseOfCommonStock",
    "PaymentsForRepurchaseOfEquity",
]
CAPEX_CONCEPTS = ["PaymentsToAcquirePropertyPlantAndEquipment"]
OPERATING_INCOME_CONCEPTS = ["OperatingIncomeLoss"]
EQUITY_CONCEPTS = ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]
INTEREST_EXPENSE_CONCEPTS = ["InterestExpense", "InterestExpenseDebt"]
INCOME_TAX_CONCEPTS = ["IncomeTaxExpenseBenefit"]
RD_CONCEPTS = ["ResearchAndDevelopmentExpense"]
ACQUISITIONS_CONCEPTS = ["PaymentsToAcquireBusinessesNetOfCashAcquired"]
ACCOUNTS_PAYABLE_CONCEPTS = ["AccountsPayableCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"]
# 2026-05-16 — Altman Z inputs. RetainedEarnings is straightforward;
# Liabilities has two common forms (the `Liabilities` total OR the
# stockholders'-equity subtraction form via LiabilitiesAndStockholdersEquity
# - StockholdersEquity, handled at compute time).
RETAINED_EARNINGS_CONCEPTS = [
    "RetainedEarningsAccumulatedDeficit",
    "RetainedEarningsAppropriated",
]
TOTAL_LIABILITIES_CONCEPTS = [
    "Liabilities",
    "LiabilitiesAndStockholdersEquity",  # may need subtract-equity adjustment
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

FORENSIC_FORMULA_VERSION = "forensic:v2"
_FACT_TABLES_CACHE: dict[int, list[str]] = {}


def _table_exists(conn, table: str) -> bool:
    try:
        if conn.engine.dialect.name == "sqlite":
            row = conn.execute(text(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=:table LIMIT 1"
            ), {"table": table}).fetchone()
        else:
            row = conn.execute(text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_name = :table LIMIT 1"
            ), {"table": table}).fetchone()
        return row is not None
    except Exception:
        return False


def _fact_tables(conn) -> list[str]:
    cache_key = id(conn.engine)
    cached = _FACT_TABLES_CACHE.get(cache_key)
    if cached is not None:
        return cached
    tables: list[str] = []
    if _table_exists(conn, "company_facts_canonical"):
        tables.append("company_facts_canonical")
    tables.append("company_facts")
    _FACT_TABLES_CACHE[cache_key] = tables
    return tables


def _dedupe_annual_rows(rows) -> list[dict]:
    """Keep one freshest row per fiscal period, newest period first."""
    out: list[dict] = []
    seen: set[tuple[str, str | None]] = set()
    for r in rows:
        m = dict(r._mapping)
        period_key = str(m.get("period_end") or "")
        fy_key = str(m.get("fy")) if m.get("fy") is not None else None
        key = (period_key, fy_key)
        if key in seen:
            continue
        seen.add(key)
        out.append(m)
    return out


def _fetch_annual_series(
    conn,
    symbol: str,
    concepts: list[str],
    *,
    limit: int = 3,
) -> tuple[list[dict], str | None]:
    """
    Return up to `limit` deduped annual FY rows for the first concept with
    enough observations. Prefer company_facts_canonical when present.
    """
    for table in _fact_tables(conn):
        for concept in concepts:
            if table == "company_facts_canonical":
                sql = """
                    SELECT value, period_end, fy, fp, form, filed, accn, frame,
                           concept, :table AS source_table
                    FROM company_facts_canonical
                    WHERE symbol = :sym
                      AND concept = :concept
                      AND fp = 'FY'
                      AND value IS NOT NULL
                    ORDER BY period_end DESC, filed DESC NULLS LAST
                    LIMIT 8
                """
            else:
                # Tests create a minimal raw company_facts table without filed/accn/frame.
                sql = """
                    SELECT value, period_end, fy, fp, form,
                           NULL AS filed, NULL AS accn, NULL AS frame,
                           concept, :table AS source_table
                    FROM company_facts
                    WHERE symbol = :sym
                      AND concept = :concept
                      AND fp = 'FY'
                      AND value IS NOT NULL
                    ORDER BY period_end DESC
                    LIMIT 8
                """
            try:
                rows = conn.execute(text(sql), {
                    "sym": symbol,
                    "concept": concept,
                    "table": table,
                }).fetchall()
            except Exception:
                continue
            deduped = _dedupe_annual_rows(rows)
            if len(deduped) >= min(limit, 2):
                return deduped[:limit], concept
    return [], None


def _fetch_annual_values(conn, symbol: str, concepts: list[str]) -> tuple[float | None, float | None]:
    """
    For a given concept list, return (most_recent_FY_value, prior_FY_value).
    Tries each concept in order until two annual values are found.
    """
    rows, _concept = _fetch_annual_series(conn, symbol, concepts, limit=2)
    if len(rows) >= 2:
        return float(rows[0]["value"]), float(rows[1]["value"])
    return None, None


def _extract_facts(conn, symbol: str) -> dict:
    """
    Extract two years of key financial facts from company_facts for a symbol.
    Returns a flat dict of {key_t, key_t1} pairs.
    Returns {} if critical concepts are missing.
    """
    facts: dict = {"_provenance": {}}

    def _load(key: str, concepts: list[str]) -> None:
        rows, concept = _fetch_annual_series(conn, symbol, concepts, limit=3)
        values: list[float | None] = []
        for row in rows[:3]:
            try:
                values.append(float(row["value"]))
            except Exception:
                values.append(None)
        while len(values) < 3:
            values.append(None)
        facts[f"{key}_t"] = values[0]
        facts[f"{key}_t1"] = values[1]
        facts[f"{key}_t2"] = values[2]
        facts["_provenance"][key] = {
            "concept": concept,
            "source_table": rows[0].get("source_table") if rows else None,
            "rows": [
                {
                    "value": float(r["value"]) if r.get("value") is not None else None,
                    "period_end": str(r.get("period_end"))[:10] if r.get("period_end") is not None else None,
                    "fy": r.get("fy"),
                    "fp": r.get("fp"),
                    "form": r.get("form"),
                    "filed": str(r.get("filed"))[:10] if r.get("filed") is not None else None,
                    "accn": r.get("accn"),
                }
                for r in rows[:3]
            ],
        }

    _load("revenue", REVENUE_CONCEPTS)
    _load("receivables", RECEIVABLES_CONCEPTS)
    _load("cogs", COGS_CONCEPTS)
    _load("ppe", PPE_CONCEPTS)
    _load("assets", TOTAL_ASSETS_CONCEPTS)
    _load("ca", CURRENT_ASSETS_CONCEPTS)
    _load("cl", CURRENT_LIAB_CONCEPTS)
    _load("ltd", LT_DEBT_CONCEPTS)
    _load("dep", DEPRECIATION_CONCEPTS)
    _load("sga", SGA_CONCEPTS)
    _load("cfo", CFO_CONCEPTS)
    _load("ni", NET_INCOME_CONCEPTS)
    _load("gross_profit", GROSS_PROFIT_CONCEPTS)
    _load("shares", SHARES_CONCEPTS)
    _load("diluted_shares", DILUTED_SHARES_CONCEPTS)
    _load("cash", CASH_CONCEPTS)
    _load("std", SHORT_DEBT_CONCEPTS)
    _load("goodwill", GOODWILL_CONCEPTS)
    _load("inventory", INVENTORY_CONCEPTS)
    _load("deferred_revenue", DEFERRED_REVENUE_CONCEPTS)
    _load("dividends_paid", DIVIDENDS_CONCEPTS)
    _load("buybacks", BUYBACK_CONCEPTS)
    _load("capex", CAPEX_CONCEPTS)
    _load("operating_income", OPERATING_INCOME_CONCEPTS)
    _load("equity", EQUITY_CONCEPTS)
    _load("interest_expense", INTEREST_EXPENSE_CONCEPTS)
    _load("income_tax", INCOME_TAX_CONCEPTS)
    _load("rd", RD_CONCEPTS)
    _load("acquisitions", ACQUISITIONS_CONCEPTS)
    _load("payables", ACCOUNTS_PAYABLE_CONCEPTS)
    # Altman Z inputs (2026-05-16)
    _load("retained_earnings", RETAINED_EARNINGS_CONCEPTS)
    _load("total_liabilities", TOTAL_LIABILITIES_CONCEPTS)

    # Gross profit is not always tagged directly. When revenue and COGS are
    # present, derive it so Piotroski F8 does not drop a computable signal.
    for suffix in ("t", "t1", "t2"):
        gp_key = f"gross_profit_{suffix}"
        if facts.get(gp_key) is None:
            rev = facts.get(f"revenue_{suffix}")
            cogs = facts.get(f"cogs_{suffix}")
            if rev is not None and cogs is not None:
                facts[gp_key] = float(rev) - float(cogs)
                facts["_provenance"].setdefault("gross_profit", {}).setdefault("derived", []).append(suffix)

    # Require at minimum: revenue, assets, ni for two years
    if (
        facts.get("revenue_t") is None
        or facts.get("revenue_t1") is None
        or facts.get("assets_t") is None
        or facts.get("assets_t1") is None
        or facts.get("ni_t") is None
    ):
        return {}

    return facts


# ---------------------------------------------------------------------------
# Beneish M-score
# ---------------------------------------------------------------------------

BENEISH_INPUTS = ("DSRI", "GMI", "AQI", "SGI", "DEPI", "SGAI", "LVGI", "TATA")
BENEISH_WINSOR_BOUNDS: dict[str, tuple[float, float]] = {
    # Broad sanity bounds. Beneish winsorized variables at the 1st/99th
    # percentiles; we do not have a stable cross-section at compute time, so
    # use conservative hard caps and record any clipping in coverage metadata.
    "DSRI": (0.0, 5.0),
    "GMI": (0.0, 5.0),
    "AQI": (0.0, 5.0),
    "SGI": (0.0, 5.0),
    "DEPI": (0.0, 5.0),
    "SGAI": (0.0, 5.0),
    "LVGI": (0.0, 5.0),
    "TATA": (-1.0, 1.0),
}


def _clip_input(name: str, value: float | None) -> tuple[float | None, bool]:
    if value is None:
        return None, False
    lo, hi = BENEISH_WINSOR_BOUNDS[name]
    clipped = min(max(float(value), lo), hi)
    return clipped, clipped != float(value)


def _impute_beneish(name: str, value: float | None) -> float:
    if value is not None:
        return float(value)
    return 0.0 if name == "TATA" else 1.0


def _beneish_band(m: float, complete: bool, clipped: bool = False) -> str:
    if not complete:
        if m > -1.78:
            return "partial_flag"
        if m > -2.22:
            return "partial_watch"
        return "partial_clean"
    if clipped:
        if m > -1.78:
            return "clipped_flag"
        if m > -2.22:
            return "clipped_watch"
        return "clipped_clean"
    if m > -1.78:
        return "flag"
    if m > -2.22:
        return "watch"
    return "clean"


def compute_beneish(facts: dict) -> dict | None:
    """
    Compute Beneish M-score from extracted facts.
    Returns {"beneish_m": float, "beneish_flag": bool, "inputs": dict} or None.
    """
    try:
        rev_t = facts["revenue_t"]
        rev_t1 = facts["revenue_t1"]
        rec_t = facts.get("receivables_t")
        rec_t1 = facts.get("receivables_t1")
        cogs_t = facts.get("cogs_t")
        cogs_t1 = facts.get("cogs_t1")
        ca_t = facts.get("ca_t")
        ca_t1 = facts.get("ca_t1")
        ppe_t = facts.get("ppe_t")
        ppe_t1 = facts.get("ppe_t1")
        assets_t = facts["assets_t"]
        assets_t1 = facts["assets_t1"]
        dep_t = facts.get("dep_t")
        dep_t1 = facts.get("dep_t1")
        sga_t = facts.get("sga_t")
        sga_t1 = facts.get("sga_t1")
        ltd_t = facts.get("ltd_t") or 0.0
        ltd_t1 = facts.get("ltd_t1") or 0.0
        cl_t = facts.get("cl_t") or 0.0
        cl_t1 = facts.get("cl_t1") or 0.0
        ni_t = facts["ni_t"]
        cfo_t = facts.get("cfo_t")

        # Guard zero denominators
        if not rev_t or not rev_t1 or not assets_t:
            return None

        raw_inputs: dict = {}
        inputs: dict = {}

        # DSRI — Days Sales Receivable Index
        if rec_t is not None and rec_t1 is not None and rev_t1:
            dsri = (rec_t / rev_t) / (rec_t1 / rev_t1) if rec_t1 / rev_t1 != 0 else None
        else:
            dsri = None
        raw_inputs["DSRI"] = dsri

        # GMI — Gross Margin Index
        if cogs_t is not None and cogs_t1 is not None and rev_t1:
            gm_t1 = (rev_t1 - cogs_t1) / rev_t1
            gm_t = (rev_t - cogs_t) / rev_t
            gmi = gm_t1 / gm_t if gm_t != 0 else None
        else:
            gmi = None
        raw_inputs["GMI"] = gmi

        # AQI — Asset Quality Index
        if ca_t is not None and ca_t1 is not None and ppe_t is not None and ppe_t1 is not None and assets_t1:
            nca_t = 1 - (ca_t + ppe_t) / assets_t
            nca_t1 = 1 - (ca_t1 + ppe_t1) / assets_t1
            aqi = nca_t / nca_t1 if nca_t1 != 0 else 1.0
        else:
            aqi = None
        raw_inputs["AQI"] = aqi

        # SGI — Sales Growth Index
        sgi = rev_t / rev_t1
        raw_inputs["SGI"] = sgi

        # DEPI — Depreciation Index
        if dep_t is not None and dep_t1 is not None and ppe_t is not None and ppe_t1 is not None:
            dep_rate_t1 = dep_t1 / (ppe_t1 + dep_t1) if (ppe_t1 + dep_t1) != 0 else None
            dep_rate_t = dep_t / (ppe_t + dep_t) if (ppe_t + dep_t) != 0 else None
            depi = dep_rate_t1 / dep_rate_t if dep_rate_t and dep_rate_t != 0 else 1.0
        else:
            depi = None
        raw_inputs["DEPI"] = depi

        # SGAI — SG&A Index
        if sga_t is not None and sga_t1 is not None and rev_t1:
            sgai = (sga_t / rev_t) / (sga_t1 / rev_t1) if (sga_t1 / rev_t1) != 0 else None
        else:
            sgai = None
        raw_inputs["SGAI"] = sgai

        # LVGI — Leverage Index
        lev_t = (ltd_t + cl_t) / assets_t if assets_t else None
        lev_t1 = (ltd_t1 + cl_t1) / assets_t1 if assets_t1 else None
        lvgi = lev_t / lev_t1 if (lev_t is not None and lev_t1 and lev_t1 != 0) else None
        raw_inputs["LVGI"] = lvgi

        # TATA — Total Accruals to Total Assets
        if cfo_t is not None and assets_t:
            tata = (ni_t - cfo_t) / assets_t
        else:
            tata = None
        raw_inputs["TATA"] = tata

        clipped: list[str] = []
        for name in BENEISH_INPUTS:
            clipped_value, was_clipped = _clip_input(name, raw_inputs.get(name))
            inputs[name] = clipped_value
            if was_clipped:
                clipped.append(name)

        missing = [name for name in BENEISH_INPUTS if inputs.get(name) is None]
        computable = len(BENEISH_INPUTS) - len(missing)
        complete = computable == len(BENEISH_INPUTS)

        # M-score uses neutral imputation only to preserve a comparable partial
        # diagnostic. Hard flags require complete component coverage.
        m = (
            -4.84
            + 0.920 * _impute_beneish("DSRI", inputs.get("DSRI"))
            + 0.528 * _impute_beneish("GMI", inputs.get("GMI"))
            + 0.404 * _impute_beneish("AQI", inputs.get("AQI"))
            + 0.892 * _impute_beneish("SGI", inputs.get("SGI"))
            + 0.115 * _impute_beneish("DEPI", inputs.get("DEPI"))
            - 0.172 * _impute_beneish("SGAI", inputs.get("SGAI"))
            + 4.679 * _impute_beneish("TATA", inputs.get("TATA"))
            - 0.327 * _impute_beneish("LVGI", inputs.get("LVGI"))
        )
        has_clipped = bool(clipped)
        band = _beneish_band(m, complete, has_clipped)
        hard_flag = bool(complete and not has_clipped and m > -1.78)

        return {
            "beneish_m": round(m, 4),
            "beneish_flag": hard_flag,
            "beneish_watch": bool(m > -2.22),
            "beneish_band": band,
            "inputs": inputs,
            "coverage": {
                "version": FORENSIC_FORMULA_VERSION,
                "computable": computable,
                "total": len(BENEISH_INPUTS),
                "complete": complete,
                "missing": missing,
                "clipped": clipped,
                "raw_inputs": raw_inputs,
                "imputed_for_partial_score": missing,
            },
        }

    except Exception as e:
        log.warning("compute_beneish failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Piotroski F-score
# ---------------------------------------------------------------------------

def compute_piotroski(facts: dict) -> dict | None:
    """
    Compute Piotroski F-score (0-9) from extracted facts.
    Returns {"piotroski_f": int, "signals": dict} or None if <6 signals computable.
    """
    try:
        ni_t = facts.get("ni_t")
        ni_t1 = facts.get("ni_t1")
        cfo_t = facts.get("cfo_t")
        assets_t = facts.get("assets_t")
        assets_t1 = facts.get("assets_t1")
        assets_t2 = facts.get("assets_t2")
        ltd_t = facts.get("ltd_t")
        ltd_t1 = facts.get("ltd_t1")
        ca_t = facts.get("ca_t")
        ca_t1 = facts.get("ca_t1")
        cl_t = facts.get("cl_t")
        cl_t1 = facts.get("cl_t1")
        shares_t = facts.get("shares_t")
        shares_t1 = facts.get("shares_t1")
        rev_t = facts.get("revenue_t")
        rev_t1 = facts.get("revenue_t1")
        gross_profit_t = facts.get("gross_profit_t")
        gross_profit_t1 = facts.get("gross_profit_t1")

        signals: dict = {}
        basis: dict = {}
        score = 0

        avg_assets = ((assets_t or 0.0) + (assets_t1 or 0.0)) / 2 if assets_t and assets_t1 else None
        avg_assets_t1 = (
            ((assets_t1 or 0.0) + (assets_t2 or 0.0)) / 2
            if assets_t1 and assets_t2
            else (assets_t1 if assets_t1 else None)
        )

        # F1: ROA > 0
        if ni_t is not None and avg_assets and avg_assets != 0:
            roa_t = ni_t / avg_assets
            f1 = int(roa_t > 0)
            signals["F1_roa_positive"] = f1
            score += f1
        else:
            signals["F1_roa_positive"] = None

        # F2: CFO > 0
        if cfo_t is not None:
            f2 = int(cfo_t > 0)
            signals["F2_cfo_positive"] = f2
            score += f2
        else:
            signals["F2_cfo_positive"] = None

        # F3: ROA improving (roa_t > roa_t1)
        if ni_t is not None and ni_t1 is not None and avg_assets and avg_assets != 0 and avg_assets_t1:
            roa_t = ni_t / avg_assets
            roa_t1 = ni_t1 / avg_assets_t1
            f3 = int(roa_t > roa_t1)
            signals["F3_roa_improving"] = f3
            basis["F3_roa_improving"] = "avg_assets" if assets_t2 else "prior_ending_assets_fallback"
            score += f3
        else:
            signals["F3_roa_improving"] = None

        # F4: CFO > NI (accruals quality)
        if cfo_t is not None and ni_t is not None:
            f4 = int(cfo_t > ni_t)
            signals["F4_cfo_gt_ni"] = f4
            score += f4
        else:
            signals["F4_cfo_gt_ni"] = None

        # F5: Leverage decreasing
        if ltd_t is not None and ltd_t1 is not None and avg_assets and avg_assets_t1:
            lev_t = ltd_t / avg_assets
            lev_t1 = ltd_t1 / avg_assets_t1
            f5 = int(lev_t < lev_t1)
            signals["F5_leverage_decreasing"] = f5
            basis["F5_leverage_decreasing"] = "long_term_debt_over_average_assets"
            score += f5
        else:
            signals["F5_leverage_decreasing"] = None

        # F6: Current ratio improving
        if ca_t is not None and ca_t1 is not None and cl_t and cl_t1:
            cr_t = ca_t / cl_t
            cr_t1 = ca_t1 / cl_t1
            f6 = int(cr_t > cr_t1)
            signals["F6_current_ratio_improving"] = f6
            score += f6
        else:
            signals["F6_current_ratio_improving"] = None

        # F7: No dilution (shares not increasing)
        if shares_t is not None and shares_t1 is not None:
            f7 = int(shares_t <= shares_t1)
            signals["F7_no_dilution"] = f7
            score += f7
        else:
            signals["F7_no_dilution"] = None

        # F8: Gross margin improving
        if gross_profit_t is not None and gross_profit_t1 is not None and rev_t and rev_t1:
            gm_t = gross_profit_t / rev_t
            gm_t1 = gross_profit_t1 / rev_t1
            f8 = int(gm_t > gm_t1)
            signals["F8_gross_margin_improving"] = f8
            score += f8
        else:
            signals["F8_gross_margin_improving"] = None

        # F9: Asset turnover improving
        if rev_t is not None and rev_t1 is not None and assets_t1 and (assets_t2 or assets_t):
            at_t = rev_t / assets_t1
            at_t1 = rev_t1 / (assets_t2 if assets_t2 else assets_t)
            f9 = int(at_t > at_t1)
            signals["F9_asset_turnover_improving"] = f9
            basis["F9_asset_turnover_improving"] = "beginning_assets" if assets_t2 else "ending_assets_fallback"
            score += f9
        else:
            signals["F9_asset_turnover_improving"] = None

        # Require at least 6 computable signals
        computable = sum(1 for v in signals.values() if v is not None)
        if computable < 6:
            return None

        return {
            "piotroski_f": score,
            "signals": signals,
            "coverage": {
                "version": FORENSIC_FORMULA_VERSION,
                "computable": computable,
                "total": 9,
                "complete": computable == 9,
                "missing": [k for k, v in signals.items() if v is None],
                "basis": basis,
            },
        }

    except Exception as e:
        log.warning("compute_piotroski failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Accruals
# ---------------------------------------------------------------------------

def compute_accruals(facts: dict) -> dict | None:
    """
    Compute accruals ratio and Sloan ratio.
    Returns {"accruals_ratio": float, "sloan_ratio": float} or None.
    """
    try:
        ni_t = facts.get("ni_t")
        cfo_t = facts.get("cfo_t")
        assets_t = facts.get("assets_t")
        assets_t1 = facts.get("assets_t1")
        ca_t = facts.get("ca_t")
        ca_t1 = facts.get("ca_t1")
        cl_t = facts.get("cl_t")
        cl_t1 = facts.get("cl_t1")
        cash_t = facts.get("cash_t") or 0.0
        cash_t1 = facts.get("cash_t1") or 0.0
        std_t = facts.get("std_t") or 0.0
        std_t1 = facts.get("std_t1") or 0.0
        dep_t = facts.get("dep_t") or 0.0

        if ni_t is None or cfo_t is None or not assets_t or not assets_t1:
            return None

        avg_assets = (assets_t + assets_t1) / 2

        accruals_ratio = (ni_t - cfo_t) / avg_assets

        # Sloan operating accruals / avg_assets:
        # (ΔCA - ΔCash) - (ΔCL - ΔSTD) - D&A
        if ca_t is not None and ca_t1 is not None and cl_t is not None and cl_t1 is not None:
            operating_accruals = (
                (ca_t - ca_t1)
                - (cash_t - cash_t1)
                - (cl_t - cl_t1)
                + (std_t - std_t1)
                - dep_t
            )
            sloan_ratio = operating_accruals / avg_assets
        else:
            sloan_ratio = None

        result: dict = {
            "accruals_ratio": round(accruals_ratio, 6),
            "cash_accruals_ratio": round(accruals_ratio, 6),
        }
        if sloan_ratio is not None:
            result["sloan_ratio"] = round(sloan_ratio, 6)
        else:
            result["sloan_ratio"] = None

        return result

    except Exception as e:
        log.warning("compute_accruals failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Extended earnings quality signals
# ---------------------------------------------------------------------------

def compute_earnings_quality_extended(facts: dict) -> dict | None:
    """
    Compute extended earnings quality signals from XBRL data.
    Returns dict with cash_conversion, receivables, inventory, goodwill,
    dilution signals. Returns None if critical data missing.
    """
    try:
        ni_t = facts.get("ni_t")
        cfo_t = facts.get("cfo_t")
        revenue_t = facts.get("revenue_t")
        revenue_t1 = facts.get("revenue_t1")
        assets_t = facts.get("assets_t")
        receivables_t = facts.get("receivables_t")
        receivables_t1 = facts.get("receivables_t1")
        cogs_t = facts.get("cogs_t")
        inventory_t = facts.get("inventory_t")
        inventory_t1 = facts.get("inventory_t1")
        goodwill_t = facts.get("goodwill_t")
        shares_t = facts.get("diluted_shares_t") or facts.get("shares_t")
        shares_t1 = facts.get("diluted_shares_t1") or facts.get("shares_t1")
        deferred_rev_t = facts.get("deferred_revenue_t")
        deferred_rev_t1 = facts.get("deferred_revenue_t1")

        result: dict = {}

        # Cash conversion ratio: CFO / Net Income (>1.0 = high quality earnings)
        if ni_t is not None and cfo_t is not None and abs(ni_t) > 0:
            result["cash_conversion_ratio"] = round(cfo_t / ni_t, 3)
        else:
            result["cash_conversion_ratio"] = None

        # Receivables growth vs revenue growth (positive = revenue recognition concern)
        if receivables_t is not None and receivables_t1 is not None and revenue_t and revenue_t1:
            if receivables_t1 > 0 and revenue_t1 > 0:
                ar_growth = (receivables_t / receivables_t1) - 1.0
                rev_growth = (revenue_t / revenue_t1) - 1.0
                result["receivables_vs_revenue_growth"] = round(ar_growth - rev_growth, 4)
            else:
                result["receivables_vs_revenue_growth"] = None
        else:
            result["receivables_vs_revenue_growth"] = None

        # Inventory days: inventory / (COGS / 365)
        if inventory_t and cogs_t and cogs_t > 0:
            result["inventory_days"] = round(inventory_t / (cogs_t / 365.0), 1)
        else:
            result["inventory_days"] = None

        # Inventory trend
        if inventory_t and inventory_t1 and inventory_t1 > 0:
            inv_change = (inventory_t / inventory_t1) - 1.0
            if inv_change > 0.10:
                result["inventory_trend"] = "building"
            elif inv_change < -0.10:
                result["inventory_trend"] = "declining"
            else:
                result["inventory_trend"] = "stable"
        else:
            result["inventory_trend"] = None

        # Goodwill % of total assets (>30% = impairment risk)
        if goodwill_t and assets_t and assets_t > 0:
            result["goodwill_pct_assets"] = round(goodwill_t / assets_t, 4)
        else:
            result["goodwill_pct_assets"] = None

        # Share dilution: YoY change in diluted shares
        if shares_t and shares_t1 and shares_t1 > 0:
            result["share_dilution_1y"] = round((shares_t / shares_t1) - 1.0, 4)
        else:
            result["share_dilution_1y"] = None

        # Deferred revenue growth (positive = healthy backlog for SaaS/subscription)
        if deferred_rev_t and deferred_rev_t1 and deferred_rev_t1 > 0:
            result["deferred_revenue_growth"] = round((deferred_rev_t / deferred_rev_t1) - 1.0, 4)
        else:
            result["deferred_revenue_growth"] = None

        return result

    except Exception as e:
        log.warning("compute_earnings_quality_extended failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Capital allocation signals
# ---------------------------------------------------------------------------

def compute_capital_allocation(facts: dict, market_cap: float | None = None) -> dict | None:
    """
    Compute capital allocation quality signals from XBRL data.
    Returns buyback yield, dividend sustainability, capex intensity, etc.
    """
    try:
        cfo_t = facts.get("cfo_t")
        ni_t = facts.get("ni_t")
        revenue_t = facts.get("revenue_t")
        capex_t = facts.get("capex_t")
        dividends_t = facts.get("dividends_paid_t")
        buybacks_t = facts.get("buybacks_t")

        # FCF = CFO - CapEx (CapEx is stored as positive in SEC filings)
        fcf_t = None
        if cfo_t is not None and capex_t is not None:
            fcf_t = cfo_t - abs(capex_t)

        result: dict = {}

        # Buyback yield: net repurchases / market cap
        if buybacks_t and market_cap and market_cap > 0:
            result["buyback_yield"] = round(abs(buybacks_t) / market_cap, 4)
        else:
            result["buyback_yield"] = None

        # Dividend sustainability: FCF / dividends paid (>1.5 = safe)
        if fcf_t is not None and dividends_t and abs(dividends_t) > 0:
            result["dividend_sustainability"] = round(fcf_t / abs(dividends_t), 2)
        else:
            result["dividend_sustainability"] = None

        # CapEx intensity: CapEx / Revenue
        if capex_t and revenue_t and revenue_t > 0:
            result["capex_intensity"] = round(abs(capex_t) / revenue_t, 4)
        else:
            result["capex_intensity"] = None

        # CapEx trend
        capex_t1 = facts.get("capex_t1")
        if capex_t and capex_t1 and abs(capex_t1) > 0:
            capex_change = (abs(capex_t) / abs(capex_t1)) - 1.0
            if capex_change > 0.15:
                result["capex_trend"] = "investing"
            elif capex_change < -0.15:
                result["capex_trend"] = "cutting"
            else:
                result["capex_trend"] = "maintaining"
        else:
            result["capex_trend"] = None

        # Total shareholder return components
        result["tsr_components"] = {}
        if result.get("buyback_yield") is not None:
            result["tsr_components"]["buyback_yield"] = result["buyback_yield"]
        if dividends_t and market_cap and market_cap > 0:
            result["tsr_components"]["dividend_yield"] = round(abs(dividends_t) / market_cap, 4)
        if ni_t and revenue_t and revenue_t > 0:
            result["tsr_components"]["net_margin"] = round(ni_t / revenue_t, 4)

        # --- ROIC (Return on Invested Capital) ---
        # NOPAT = operating_income × (1 - effective_tax_rate)
        # Invested capital = equity + total_debt - cash
        operating_income = facts.get("operating_income_t")
        equity_t = facts.get("equity_t")
        income_tax = facts.get("income_tax_t")
        interest_expense = facts.get("interest_expense_t")
        cash_t = facts.get("cash_t") or 0.0
        ltd_t_val = facts.get("ltd_t") or 0.0
        std_t_val = facts.get("std_t") or 0.0
        total_debt = ltd_t_val + std_t_val

        # Effective tax rate from actual tax paid
        ebt = None
        if ni_t is not None and income_tax is not None:
            ebt = ni_t + abs(income_tax)
        effective_tax_rate = None
        if ebt and ebt > 0 and income_tax is not None:
            effective_tax_rate = abs(income_tax) / ebt
            result["effective_tax_rate"] = round(effective_tax_rate, 4)

        nopat = None
        if operating_income is not None:
            tax_rate = effective_tax_rate if effective_tax_rate is not None else 0.21
            nopat = operating_income * (1.0 - tax_rate)

        invested_capital = None
        if equity_t is not None:
            invested_capital = equity_t + total_debt - cash_t

        if nopat is not None and invested_capital and invested_capital > 0:
            result["roic"] = round(nopat / invested_capital, 4)
        else:
            result["roic"] = None

        # --- ROIC - WACC spread ---
        # If forward_model WACC is available, compute spread
        result["roic_wacc_spread"] = None  # filled by caller if wacc available

        # --- Reinvestment rate ---
        # reinvestment = (capex + acquisitions - D&A) / NOPAT
        dep_t = facts.get("dep_t") or 0.0
        acquisitions_t = abs(facts.get("acquisitions_t") or 0.0)
        if nopat and abs(nopat) > 0 and capex_t is not None:
            reinvestment = (abs(capex_t) + acquisitions_t - dep_t)
            result["reinvestment_rate"] = round(reinvestment / abs(nopat), 4)
        else:
            result["reinvestment_rate"] = None

        # --- Shareholder yield ---
        # shareholder_yield = buyback_yield + dividend_yield
        dividend_yield = None
        if dividends_t and market_cap and market_cap > 0:
            dividend_yield = abs(dividends_t) / market_cap
        buyback_yield = result.get("buyback_yield")
        if dividend_yield is not None or buyback_yield is not None:
            result["shareholder_yield"] = round(
                (buyback_yield or 0.0) + (dividend_yield or 0.0), 4
            )
        else:
            result["shareholder_yield"] = None

        # --- FCF conversion ---
        # fcf_conversion = FCF / operating_income
        if fcf_t is not None and operating_income and operating_income > 0:
            result["fcf_conversion"] = round(fcf_t / operating_income, 4)
        else:
            result["fcf_conversion"] = None

        # --- R&D intensity ---
        rd_t = facts.get("rd_t")
        if rd_t and revenue_t and revenue_t > 0:
            result["rd_intensity"] = round(rd_t / revenue_t, 4)
        else:
            result["rd_intensity"] = None

        return result

    except Exception as e:
        log.warning("compute_capital_allocation failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Working capital cycle (Phase 4)
# ---------------------------------------------------------------------------

def compute_working_capital_cycle(facts: dict) -> dict | None:
    """
    Compute DSO, DIO, DPO and cash conversion cycle (CCC = DSO + DIO - DPO).
    Returns dict with dso, dio, dpo, cash_conversion_cycle. None if insufficient data.
    """
    if not FORENSIC_DEPTH_ENABLED:
        return None
    try:
        revenue_t = facts.get("revenue_t")
        cogs_t = facts.get("cogs_t")
        receivables_t = facts.get("receivables_t")
        inventory_t = facts.get("inventory_t")
        payables_t = facts.get("payables_t")

        result: dict = {}

        # DSO = (receivables / revenue) × 365
        if receivables_t is not None and revenue_t and revenue_t > 0:
            result["dso"] = round(receivables_t / revenue_t * 365, 1)
        else:
            result["dso"] = None

        # DIO = (inventory / COGS) × 365
        if inventory_t is not None and cogs_t and cogs_t > 0:
            result["dio"] = round(inventory_t / cogs_t * 365, 1)
        else:
            result["dio"] = None

        # DPO = (payables / COGS) × 365
        if payables_t is not None and cogs_t and cogs_t > 0:
            result["dpo"] = round(payables_t / cogs_t * 365, 1)
        else:
            result["dpo"] = None

        # CCC = DSO + DIO - DPO
        if result["dso"] is not None and result["dpo"] is not None:
            dio_val = result["dio"] if result["dio"] is not None else 0.0
            result["cash_conversion_cycle"] = round(
                result["dso"] + dio_val - result["dpo"], 1
            )
        else:
            result["cash_conversion_cycle"] = None

        return result
    except Exception as e:
        log.warning("compute_working_capital_cycle failed: %s", e)
        return None


def compute_earnings_sustainability(facts: dict) -> float | None:
    """
    Composite earnings sustainability score (0-100).
    Combines: cash conversion quality, accruals, recurring income indicators.
    Higher = more sustainable/higher-quality earnings.
    """
    if not FORENSIC_DEPTH_ENABLED:
        return None
    try:
        ni_t = facts.get("ni_t")
        cfo_t = facts.get("cfo_t")
        revenue_t = facts.get("revenue_t")
        revenue_t1 = facts.get("revenue_t1")
        assets_t = facts.get("assets_t")
        deferred_rev_t = facts.get("deferred_revenue_t")

        if ni_t is None or cfo_t is None:
            return None

        score = 50.0  # start at neutral

        # Factor 1: Cash conversion (CFO/NI > 1.0 is good)
        if abs(ni_t) > 0:
            ccr = cfo_t / ni_t
            if ccr > 1.2:
                score += 15
            elif ccr > 1.0:
                score += 10
            elif ccr > 0.8:
                score += 0
            elif ccr > 0.5:
                score -= 10
            else:
                score -= 20

        # Factor 2: Accruals quality (low accruals = good)
        if assets_t and abs(assets_t) > 0:
            accruals_ratio = (ni_t - cfo_t) / assets_t
            if accruals_ratio < -0.05:
                score += 15  # negative accruals = CFO > NI, very good
            elif accruals_ratio < 0.0:
                score += 5
            elif accruals_ratio < 0.05:
                score -= 5
            else:
                score -= 15  # high positive accruals = bad

        # Factor 3: Revenue stability (positive growth = good)
        if revenue_t and revenue_t1 and revenue_t1 > 0:
            rev_growth = (revenue_t / revenue_t1) - 1.0
            if rev_growth > 0.10:
                score += 10
            elif rev_growth > 0.0:
                score += 5
            elif rev_growth > -0.10:
                score -= 5
            else:
                score -= 10

        # Factor 4: Deferred revenue (backlog indicator)
        if deferred_rev_t and revenue_t and revenue_t > 0:
            dr_pct = deferred_rev_t / revenue_t
            if dr_pct > 0.10:
                score += 10  # significant recurring revenue component

        return round(max(0.0, min(100.0, score)), 1)

    except Exception as e:
        log.warning("compute_earnings_sustainability failed: %s", e)
        return None


def compute_rd_intensity_trend(facts: dict) -> float | None:
    """YoY change in R&D intensity (R&D/revenue). Positive = increasing R&D investment."""
    if not FORENSIC_DEPTH_ENABLED:
        return None
    try:
        rd_t = facts.get("rd_t")
        rd_t1 = facts.get("rd_t1")
        revenue_t = facts.get("revenue_t")
        revenue_t1 = facts.get("revenue_t1")

        if rd_t is None or rd_t1 is None or not revenue_t or not revenue_t1:
            return None
        if revenue_t <= 0 or revenue_t1 <= 0:
            return None

        intensity_t = rd_t / revenue_t
        intensity_t1 = rd_t1 / revenue_t1
        return round(intensity_t - intensity_t1, 4)
    except Exception as e:
        log.warning("compute_rd_intensity_trend failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Interpretation
# ---------------------------------------------------------------------------

def _interpret(
    beneish_flag: bool | None,
    piotroski_f: int | None,
    accruals_ratio: float | None,
) -> str:
    if beneish_flag:
        return "manipulation_flag"
    if piotroski_f is not None and piotroski_f <= 2:
        return "low_quality"
    if accruals_ratio is not None and accruals_ratio > 0.05:
        return "low_quality"
    if piotroski_f is not None and piotroski_f >= 7 and (accruals_ratio is None or accruals_ratio < -0.02):
        return "high_quality"
    return "medium_quality"


# ---------------------------------------------------------------------------
# Altman Z-Score (2026-05-16)
# ---------------------------------------------------------------------------

def compute_altman_z(facts: dict, market_cap: float | None = None) -> float | None:
    """Classic 1968 Altman Z-score for bankruptcy distance. Returns
    None when any required input is missing — better to show "—" than
    a misleading partial value.

    Z = 1.2(WC/TA) + 1.4(RE/TA) + 3.3(EBIT/TA) + 0.6(MVE/TL) + 1.0(Sales/TA)

    Where:
      WC    = Working capital = AssetsCurrent − LiabilitiesCurrent
      TA    = Total assets
      RE    = Retained earnings
      EBIT  = Operating income (proxy)
      MVE   = Market value of equity (market cap)
      TL    = Total liabilities (Liabilities concept directly, OR
              LiabilitiesAndStockholdersEquity − StockholdersEquity)
      Sales = Revenue

    Bands: >2.99 safe, 1.81-2.99 grey zone, <1.81 distress.

    Caveat: the classic Z works best for manufacturers. Financial
    firms (banks, insurers) have fundamentally different balance-
    sheet structures and should use Altman Z'' instead. We return
    None for symbols where TL is unrealistically large vs TA
    (likely a financial-firm misread) — better to show "—" than a
    bogus value on JPM-style names.
    """
    try:
        assets = facts.get("assets_t")
        ca = facts.get("ca_t")
        cl = facts.get("cl_t")
        retained = facts.get("retained_earnings_t")
        ebit = facts.get("operating_income_t")
        revenue = facts.get("revenue_t")
        total_liab_raw = facts.get("total_liabilities_t")

        # Handle the LiabilitiesAndStockholdersEquity form: it equals
        # total assets, so if it sneaked in here we need to subtract
        # equity. Detect by closeness to total assets.
        equity_t = facts.get("equity_t")
        total_liab: float | None = None
        if total_liab_raw is not None and assets is not None:
            # If the value matches assets (within 0.5%) it's the
            # LiabilitiesAndStockholdersEquity total — subtract equity.
            if abs(total_liab_raw - assets) / max(assets, 1) < 0.005:
                if equity_t is not None:
                    total_liab = float(total_liab_raw) - float(equity_t)
                else:
                    total_liab = None  # can't disambiguate without equity
            else:
                total_liab = float(total_liab_raw)

        # Validate required inputs
        if (
            assets is None or assets <= 0
            or ca is None or cl is None
            or retained is None
            or ebit is None
            or revenue is None
            or total_liab is None or total_liab <= 0
            or market_cap is None or market_cap <= 0
        ):
            return None

        wc = float(ca) - float(cl)
        a = 1.2 * (wc / float(assets))
        b = 1.4 * (float(retained) / float(assets))
        c = 3.3 * (float(ebit) / float(assets))
        d = 0.6 * (float(market_cap) / float(total_liab))
        e = 1.0 * (float(revenue) / float(assets))

        z = a + b + c + d + e

        # Sanity: the classic Z misfires on financial firms (very large TL
        # vs TA → D becomes meaningless). Guard heuristically.
        if total_liab / float(assets) > 5:
            return None

        return round(z, 2)
    except Exception as e:
        log.warning("compute_altman_z failed: %s", e)
        return None


def compute_altman_z_details(facts: dict, market_cap: float | None = None) -> dict:
    """Compute Altman Z plus applicability metadata for display/ranking."""
    details: dict = {
        "version": FORENSIC_FORMULA_VERSION,
        "model": "classic_public_manufacturer",
        "status": "unavailable",
        "reason": None,
        "raw_z": None,
        "display_z": None,
        "components": {},
    }
    try:
        assets = facts.get("assets_t")
        ca = facts.get("ca_t")
        cl = facts.get("cl_t")
        retained = facts.get("retained_earnings_t")
        ebit = facts.get("operating_income_t")
        revenue = facts.get("revenue_t")
        total_liab_raw = facts.get("total_liabilities_t")
        equity_t = facts.get("equity_t")

        total_liab = None
        if total_liab_raw is not None and assets is not None:
            if abs(total_liab_raw - assets) / max(assets, 1) < 0.005:
                total_liab = float(total_liab_raw) - float(equity_t) if equity_t is not None else None
            else:
                total_liab = float(total_liab_raw)

        required = {
            "assets": assets,
            "current_assets": ca,
            "current_liabilities": cl,
            "retained_earnings": retained,
            "ebit": ebit,
            "revenue": revenue,
            "total_liabilities": total_liab,
            "market_cap": market_cap,
        }
        missing = [k for k, v in required.items() if v is None or (k in {"assets", "total_liabilities", "market_cap"} and v <= 0)]
        if missing:
            details["reason"] = "missing_inputs"
            details["missing"] = missing
            return details

        z = compute_altman_z(facts, market_cap=market_cap)
        if z is None:
            details["reason"] = "not_applicable"
            return details

        assets_f = float(assets)
        wc = float(ca) - float(cl)
        components = {
            "working_capital_to_assets": 1.2 * (wc / assets_f),
            "retained_earnings_to_assets": 1.4 * (float(retained) / assets_f),
            "ebit_to_assets": 3.3 * (float(ebit) / assets_f),
            "market_equity_to_liabilities": 0.6 * (float(market_cap) / float(total_liab)),
            "sales_to_assets": 1.0 * (float(revenue) / assets_f),
        }
        details["raw_z"] = round(z, 2)
        details["components"] = {k: round(v, 4) for k, v in components.items()}
        if z > 20 or components["market_equity_to_liabilities"] > 15:
            details["status"] = "market_cap_dominated"
            details["reason"] = "market_cap_term_too_large_for_classic_z"
            details["display_z"] = None
        else:
            details["status"] = "ok"
            details["display_z"] = round(z, 2)
        return details
    except Exception as e:
        details["reason"] = f"error:{type(e).__name__}"
        log.warning("compute_altman_z_details failed: %s", e)
        return details


# ---------------------------------------------------------------------------
# Public batch entry point
# ---------------------------------------------------------------------------

def run_forensic_signals(symbols: list[str], region: str = "us") -> dict:
    """
    Batch compute forensic signals for all symbols.
    Returns {"ok": bool, "count": int, "errors": int}.
    Never raises.
    """
    if not FORENSIC_SIGNALS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    if not symbols:
        return {"ok": True, "count": 0, "errors": 0}

    count = 0
    errors = 0
    run_ts = datetime.now(timezone.utc).isoformat()

    try:
        eng = get_engine()
        for symbol in symbols:
            try:
                with eng.connect() as conn:
                    facts = _extract_facts(conn, symbol)

                if not facts:
                    # Still persist a row to mark insufficient data
                    with eng.connect() as conn:
                        _upsert_row(conn, symbol, region, run_ts,
                                    beneish=None, piotroski=None, accruals=None,
                                    data_quality="insufficient")
                        conn.commit()
                    continue

                beneish = compute_beneish(facts)
                piotroski = compute_piotroski(facts)
                accruals = compute_accruals(facts)
                extended = compute_earnings_quality_extended(facts)
                cap_alloc = compute_capital_allocation(facts)

                # Phase 4 depth signals
                wc_cycle = compute_working_capital_cycle(facts)
                earn_sust = compute_earnings_sustainability(facts)
                rd_trend = compute_rd_intensity_trend(facts)

                # 2026-05-16 — Altman Z needs market cap (the MVE term).
                # Pull from screen_results; falls back to None if absent.
                market_cap = None
                try:
                    with eng.connect() as mc_conn:
                        mc_row = mc_conn.execute(text(
                            "SELECT market_cap FROM screen_results "
                            "WHERE symbol = :s AND region = :r "
                            "ORDER BY run_ts DESC LIMIT 1"
                        ), {"s": symbol, "r": region}).fetchone()
                        if mc_row and mc_row[0] is not None:
                            market_cap = float(mc_row[0])
                except Exception:
                    market_cap = None
                altman_details = compute_altman_z_details(facts, market_cap=market_cap)
                altman_z = altman_details.get("display_z")

                data_quality = _assess_data_quality(beneish, piotroski, accruals)

                with eng.connect() as conn:
                    _upsert_row(conn, symbol, region, run_ts,
                                beneish=beneish, piotroski=piotroski,
                                accruals=accruals, data_quality=data_quality,
                                extended=extended, cap_alloc=cap_alloc,
                                wc_cycle=wc_cycle, earnings_sustainability=earn_sust,
                                rd_intensity_trend=rd_trend, altman_z=altman_z,
                                altman_applicability=altman_details,
                                fact_provenance=facts.get("_provenance"))
                    conn.commit()
                count += 1
                # Track freshness
                try:
                    from .symbol_priority import mark_refreshed
                    mark_refreshed(symbol, "forensic", region)
                except Exception:
                    pass

            except Exception as e:
                log.warning("forensic_signals: error processing %s: %s", symbol, e)
                errors += 1

        return {"ok": True, "count": count, "errors": errors}

    except Exception as e:
        log.exception("run_forensic_signals failed: %s", e)
        return {"ok": False, "error": str(e)}


def _assess_data_quality(beneish, piotroski, accruals) -> str:
    beneish_full = bool((beneish or {}).get("coverage", {}).get("complete"))
    piotroski_full = bool((piotroski or {}).get("coverage", {}).get("complete"))
    if beneish is not None and piotroski is not None and accruals is not None and beneish_full and piotroski_full:
        return "full"
    if beneish is not None or piotroski is not None or accruals is not None:
        return "partial"
    return "insufficient"


def _upsert_row(
    conn,
    symbol: str,
    region: str,
    run_ts: str,
    *,
    beneish: dict | None,
    piotroski: dict | None,
    accruals: dict | None,
    data_quality: str,
    extended: dict | None = None,
    cap_alloc: dict | None = None,
    wc_cycle: dict | None = None,
    earnings_sustainability: float | None = None,
    rd_intensity_trend: float | None = None,
    altman_z: float | None = None,
    altman_applicability: dict | None = None,
    fact_provenance: dict | None = None,
) -> None:
    beneish_flag = beneish.get("beneish_flag") if beneish else None
    beneish_watch = beneish.get("beneish_watch") if beneish else None
    beneish_band = beneish.get("beneish_band") if beneish else None
    piotroski_f_val = piotroski.get("piotroski_f") if piotroski else None
    accruals_ratio = accruals.get("accruals_ratio") if accruals else None
    cash_accruals_ratio = accruals.get("cash_accruals_ratio") if accruals else None
    sloan_ratio = accruals.get("sloan_ratio") if accruals else None

    interpretation = _interpret(
        beneish_flag=beneish_flag,
        piotroski_f=piotroski_f_val,
        accruals_ratio=accruals_ratio,
    )

    beneish_inputs_json = json.dumps(beneish.get("inputs") or {}) if beneish else None
    beneish_coverage_json = json.dumps(beneish.get("coverage") or {}) if beneish else None
    piotroski_signals_json = json.dumps(piotroski.get("signals") or {}) if piotroski else None
    piotroski_coverage_json = json.dumps(piotroski.get("coverage") or {}) if piotroski else None
    altman_applicability_json = json.dumps(altman_applicability or {}) if altman_applicability else None
    fact_provenance_json = json.dumps(fact_provenance or {}) if fact_provenance else None

    ext = extended or {}
    cap = cap_alloc or {}
    wcc = wc_cycle or {}

    conn.execute(text("""
        INSERT INTO forensic_signals
            (symbol, region, run_ts, beneish_m, beneish_flag, beneish_inputs,
             piotroski_f, piotroski_signals, accruals_ratio, sloan_ratio,
             interpretation, data_quality,
             cash_conversion_ratio, receivables_vs_revenue_growth,
             inventory_days, inventory_trend, goodwill_pct_assets,
             share_dilution_1y, deferred_revenue_growth,
             buyback_yield, dividend_sustainability, capex_intensity, capex_trend,
             roic, effective_tax_rate, reinvestment_rate, shareholder_yield,
             fcf_conversion, rd_intensity,
             dso, dio, dpo, cash_conversion_cycle,
             earnings_sustainability, rd_intensity_trend,
             altman_z,
             forensic_formula_version, beneish_coverage, beneish_band,
             beneish_watch, piotroski_coverage, cash_accruals_ratio,
             altman_applicability, fact_provenance)
        VALUES
            (:symbol, :region, :run_ts, :beneish_m, :beneish_flag, :beneish_inputs,
             :piotroski_f, :piotroski_signals, :accruals_ratio, :sloan_ratio,
             :interpretation, :data_quality,
             :cash_conversion_ratio, :receivables_vs_revenue_growth,
             :inventory_days, :inventory_trend, :goodwill_pct_assets,
             :share_dilution_1y, :deferred_revenue_growth,
             :buyback_yield, :dividend_sustainability, :capex_intensity, :capex_trend,
             :roic, :effective_tax_rate, :reinvestment_rate, :shareholder_yield,
             :fcf_conversion, :rd_intensity,
             :dso, :dio, :dpo, :cash_conversion_cycle,
             :earnings_sustainability, :rd_intensity_trend,
             :altman_z,
             :forensic_formula_version, :beneish_coverage, :beneish_band,
             :beneish_watch, :piotroski_coverage, :cash_accruals_ratio,
             :altman_applicability, :fact_provenance)
    """), {
        "symbol": symbol,
        "region": region,
        "run_ts": run_ts,
        "beneish_m": beneish.get("beneish_m") if beneish else None,
        "beneish_flag": bool(beneish_flag) if beneish_flag is not None else None,
        "beneish_inputs": beneish_inputs_json,
        "beneish_coverage": beneish_coverage_json,
        "beneish_band": beneish_band,
        "beneish_watch": bool(beneish_watch) if beneish_watch is not None else None,
        "piotroski_f": piotroski_f_val,
        "piotroski_signals": piotroski_signals_json,
        "piotroski_coverage": piotroski_coverage_json,
        "accruals_ratio": accruals_ratio,
        "cash_accruals_ratio": cash_accruals_ratio,
        "sloan_ratio": sloan_ratio,
        "interpretation": interpretation,
        "data_quality": data_quality,
        "cash_conversion_ratio": ext.get("cash_conversion_ratio"),
        "receivables_vs_revenue_growth": ext.get("receivables_vs_revenue_growth"),
        "inventory_days": ext.get("inventory_days"),
        "inventory_trend": ext.get("inventory_trend"),
        "goodwill_pct_assets": ext.get("goodwill_pct_assets"),
        "share_dilution_1y": ext.get("share_dilution_1y"),
        "deferred_revenue_growth": ext.get("deferred_revenue_growth"),
        "buyback_yield": cap.get("buyback_yield"),
        "dividend_sustainability": cap.get("dividend_sustainability"),
        "capex_intensity": cap.get("capex_intensity"),
        "capex_trend": cap.get("capex_trend"),
        "roic": cap.get("roic"),
        "effective_tax_rate": cap.get("effective_tax_rate"),
        "reinvestment_rate": cap.get("reinvestment_rate"),
        "shareholder_yield": cap.get("shareholder_yield"),
        "fcf_conversion": cap.get("fcf_conversion"),
        "rd_intensity": cap.get("rd_intensity"),
        "dso": wcc.get("dso"),
        "dio": wcc.get("dio"),
        "dpo": wcc.get("dpo"),
        "cash_conversion_cycle": wcc.get("cash_conversion_cycle"),
        "earnings_sustainability": earnings_sustainability,
        "rd_intensity_trend": rd_intensity_trend,
        "altman_z": altman_z,
        "altman_applicability": altman_applicability_json,
        "fact_provenance": fact_provenance_json,
        "forensic_formula_version": FORENSIC_FORMULA_VERSION,
    })


# ---------------------------------------------------------------------------
# Per-symbol fetch (for analyst.py and screener.py)
# ---------------------------------------------------------------------------

def fetch_forensic_signals(symbol: str) -> dict | None:
    """
    Return the latest forensic_signals row for a symbol.
    Returns None on failure or missing data. Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Phase N3 — extended SELECT now surfaces capital-allocation +
            # quality-of-earnings fields that were already populated in the
            # forensic_signals table but never returned to the API. Powers
            # the new Financials-tab cards (HeadlineMetrics, EarningsQuality,
            # CapitalAllocation). All fields are nullable; fetch returns
            # whatever's populated.
            row = conn.execute(text("""
                SELECT symbol, region, run_ts, beneish_m, beneish_flag,
                       beneish_inputs, piotroski_f, piotroski_signals,
                       accruals_ratio, sloan_ratio, interpretation, data_quality,
                       created_at,
                       dso, dio, dpo, cash_conversion_cycle,
                       earnings_sustainability, rd_intensity_trend,
                       cash_conversion_ratio,
                       receivables_vs_revenue_growth,
                       inventory_days, inventory_trend,
                       goodwill_pct_assets, share_dilution_1y,
                       deferred_revenue_growth,
                       buyback_yield, dividend_sustainability,
                       capex_intensity, capex_trend,
                       roic, effective_tax_rate, reinvestment_rate,
                       shareholder_yield, fcf_conversion,
                       rd_intensity, altman_z,
                       forensic_formula_version, beneish_coverage,
                       beneish_band, beneish_watch, piotroski_coverage,
                       cash_accruals_ratio, altman_applicability,
                       fact_provenance
                FROM forensic_signals
                WHERE symbol = :sym
                ORDER BY run_ts DESC
                LIMIT 1
            """), {"sym": symbol}).fetchone()
        if row is None:
            return None
        d = dict(row._mapping)
        # Deserialize JSON fields
        for field in (
            "beneish_inputs",
            "beneish_coverage",
            "piotroski_signals",
            "piotroski_coverage",
            "altman_applicability",
            "fact_provenance",
        ):
            if isinstance(d.get(field), str):
                try:
                    d[field] = json.loads(d[field])
                except Exception:
                    pass
        # Normalize beneish_flag to bool
        if d.get("beneish_flag") is not None:
            d["beneish_flag"] = bool(d["beneish_flag"])
        if d.get("beneish_watch") is not None:
            d["beneish_watch"] = bool(d["beneish_watch"])
        return d
    except Exception as e:
        log.warning("fetch_forensic_signals(%s) failed: %s", symbol, e)
        return None
