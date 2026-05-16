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
SHORT_DEBT_CONCEPTS = ["ShortTermBorrowings"]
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

def _fetch_annual_values(conn, symbol: str, concepts: list[str]) -> tuple[float | None, float | None]:
    """
    For a given concept list, return (most_recent_FY_value, prior_FY_value).
    Tries each concept in order until two annual values are found.
    """
    for concept in concepts:
        rows = conn.execute(text("""
            SELECT value, period_end
            FROM company_facts
            WHERE symbol = :sym
              AND concept = :concept
              AND fp = 'FY'
              AND value IS NOT NULL
            ORDER BY period_end DESC
            LIMIT 2
        """), {"sym": symbol, "concept": concept}).fetchall()
        if len(rows) >= 2:
            return float(rows[0][0]), float(rows[1][0])
        if len(rows) == 1:
            # Only one year — store for potential partial use; keep looking
            continue
    return None, None


def _extract_facts(conn, symbol: str) -> dict:
    """
    Extract two years of key financial facts from company_facts for a symbol.
    Returns a flat dict of {key_t, key_t1} pairs.
    Returns {} if critical concepts are missing.
    """
    facts: dict = {}

    def _load(key: str, concepts: list[str]) -> None:
        t, t1 = _fetch_annual_values(conn, symbol, concepts)
        facts[f"{key}_t"] = t
        facts[f"{key}_t1"] = t1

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

        inputs: dict = {}

        # DSRI — Days Sales Receivable Index
        if rec_t is not None and rec_t1 is not None and rev_t1:
            dsri = (rec_t / rev_t) / (rec_t1 / rev_t1) if rec_t1 / rev_t1 != 0 else None
        else:
            dsri = None
        inputs["DSRI"] = dsri

        # GMI — Gross Margin Index
        if cogs_t is not None and cogs_t1 is not None and rev_t1:
            gm_t1 = (rev_t1 - cogs_t1) / rev_t1
            gm_t = (rev_t - cogs_t) / rev_t
            gmi = gm_t1 / gm_t if gm_t != 0 else None
        else:
            gmi = None
        inputs["GMI"] = gmi

        # AQI — Asset Quality Index
        if ca_t is not None and ca_t1 is not None and ppe_t is not None and ppe_t1 is not None and assets_t1:
            nca_t = 1 - (ca_t + ppe_t) / assets_t
            nca_t1 = 1 - (ca_t1 + ppe_t1) / assets_t1
            aqi = nca_t / nca_t1 if nca_t1 != 0 else None
        else:
            aqi = None
        inputs["AQI"] = aqi

        # SGI — Sales Growth Index
        sgi = rev_t / rev_t1
        inputs["SGI"] = sgi

        # DEPI — Depreciation Index
        if dep_t is not None and dep_t1 is not None and ppe_t is not None and ppe_t1 is not None:
            dep_rate_t1 = dep_t1 / (ppe_t1 + dep_t1) if (ppe_t1 + dep_t1) != 0 else None
            dep_rate_t = dep_t / (ppe_t + dep_t) if (ppe_t + dep_t) != 0 else None
            depi = dep_rate_t1 / dep_rate_t if dep_rate_t and dep_rate_t != 0 else None
        else:
            depi = None
        inputs["DEPI"] = depi

        # SGAI — SG&A Index
        if sga_t is not None and sga_t1 is not None and rev_t1:
            sgai = (sga_t / rev_t) / (sga_t1 / rev_t1) if (sga_t1 / rev_t1) != 0 else None
        else:
            sgai = None
        inputs["SGAI"] = sgai

        # LVGI — Leverage Index
        lev_t = (ltd_t + cl_t) / assets_t if assets_t else None
        lev_t1 = (ltd_t1 + cl_t1) / assets_t1 if assets_t1 else None
        lvgi = lev_t / lev_t1 if (lev_t is not None and lev_t1 and lev_t1 != 0) else None
        inputs["LVGI"] = lvgi

        # TATA — Total Accruals to Total Assets
        if cfo_t is not None and assets_t:
            tata = (ni_t - cfo_t) / assets_t
        else:
            tata = None
        inputs["TATA"] = tata

        # M-score (use 0 for missing optional variables)
        m = (
            -4.84
            + 0.920 * (dsri or 1.0)
            + 0.528 * (gmi or 1.0)
            + 0.404 * (aqi or 1.0)
            + 0.892 * sgi
            + 0.115 * (depi or 1.0)
            - 0.172 * (sgai or 1.0)
            + 4.679 * (tata or 0.0)
            - 0.327 * (lvgi or 1.0)
        )

        return {
            "beneish_m": round(m, 4),
            "beneish_flag": bool(m > -1.78),
            "inputs": inputs,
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
        ltd_t = facts.get("ltd_t") or 0.0
        ltd_t1 = facts.get("ltd_t1") or 0.0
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
        score = 0

        avg_assets = ((assets_t or 0.0) + (assets_t1 or 0.0)) / 2 if assets_t and assets_t1 else None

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
        if ni_t is not None and ni_t1 is not None and avg_assets and avg_assets != 0 and assets_t1:
            avg_assets_t1 = assets_t1  # approximate with prior-year assets
            roa_t = ni_t / avg_assets
            roa_t1 = ni_t1 / avg_assets_t1
            f3 = int(roa_t > roa_t1)
            signals["F3_roa_improving"] = f3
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
        if assets_t and assets_t1:
            lev_t = ltd_t / assets_t
            lev_t1 = ltd_t1 / assets_t1
            f5 = int(lev_t < lev_t1)
            signals["F5_leverage_decreasing"] = f5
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
        if rev_t is not None and rev_t1 is not None and assets_t and assets_t1:
            at_t = rev_t / assets_t
            at_t1 = rev_t1 / assets_t1
            f9 = int(at_t > at_t1)
            signals["F9_asset_turnover_improving"] = f9
            score += f9
        else:
            signals["F9_asset_turnover_improving"] = None

        # Require at least 6 computable signals
        computable = sum(1 for v in signals.values() if v is not None)
        if computable < 6:
            return None

        return {"piotroski_f": score, "signals": signals}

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
        cl_t = facts.get("cl_t")
        cash_t = facts.get("cash_t") or 0.0
        std_t = facts.get("std_t") or 0.0
        dep_t = facts.get("dep_t") or 0.0

        if ni_t is None or cfo_t is None or not assets_t or not assets_t1:
            return None

        avg_assets = (assets_t + assets_t1) / 2

        accruals_ratio = (ni_t - cfo_t) / avg_assets

        # Sloan ratio (operating accruals / avg_assets)
        if ca_t is not None and cl_t is not None:
            operating_accruals = (ca_t - cash_t) - (cl_t - std_t) - dep_t
            sloan_ratio = operating_accruals / avg_assets
        else:
            sloan_ratio = None

        result: dict = {"accruals_ratio": round(accruals_ratio, 6)}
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
        if ni_t and cfo_t and abs(ni_t) > 0:
            result["cash_conversion_ratio"] = round(cfo_t / ni_t, 3)
        else:
            result["cash_conversion_ratio"] = None

        # Receivables growth vs revenue growth (positive = revenue recognition concern)
        if receivables_t and receivables_t1 and revenue_t and revenue_t1:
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
                altman_z = compute_altman_z(facts, market_cap=market_cap)

                data_quality = _assess_data_quality(beneish, piotroski, accruals)

                with eng.connect() as conn:
                    _upsert_row(conn, symbol, region, run_ts,
                                beneish=beneish, piotroski=piotroski,
                                accruals=accruals, data_quality=data_quality,
                                extended=extended, cap_alloc=cap_alloc,
                                wc_cycle=wc_cycle, earnings_sustainability=earn_sust,
                                rd_intensity_trend=rd_trend, altman_z=altman_z)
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
    if beneish is not None and piotroski is not None and accruals is not None:
        return "full"
    if beneish is not None or piotroski is not None:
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
) -> None:
    beneish_flag = beneish.get("beneish_flag") if beneish else None
    piotroski_f_val = piotroski.get("piotroski_f") if piotroski else None
    accruals_ratio = accruals.get("accruals_ratio") if accruals else None
    sloan_ratio = accruals.get("sloan_ratio") if accruals else None

    interpretation = _interpret(
        beneish_flag=beneish_flag,
        piotroski_f=piotroski_f_val,
        accruals_ratio=accruals_ratio,
    )

    beneish_inputs_json = json.dumps(beneish.get("inputs") or {}) if beneish else None
    piotroski_signals_json = json.dumps(piotroski.get("signals") or {}) if piotroski else None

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
             altman_z)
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
             :altman_z)
    """), {
        "symbol": symbol,
        "region": region,
        "run_ts": run_ts,
        "beneish_m": beneish.get("beneish_m") if beneish else None,
        "beneish_flag": bool(beneish_flag) if beneish_flag is not None else None,
        "beneish_inputs": beneish_inputs_json,
        "piotroski_f": piotroski_f_val,
        "piotroski_signals": piotroski_signals_json,
        "accruals_ratio": accruals_ratio,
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
                       rd_intensity, altman_z
                FROM forensic_signals
                WHERE symbol = :sym
                ORDER BY run_ts DESC
                LIMIT 1
            """), {"sym": symbol}).fetchone()
        if row is None:
            return None
        d = dict(row._mapping)
        # Deserialize JSON fields
        for field in ("beneish_inputs", "piotroski_signals"):
            if isinstance(d.get(field), str):
                try:
                    d[field] = json.loads(d[field])
                except Exception:
                    pass
        # Normalize beneish_flag to bool
        if d.get("beneish_flag") is not None:
            d["beneish_flag"] = bool(d["beneish_flag"])
        return d
    except Exception as e:
        log.warning("fetch_forensic_signals(%s) failed: %s", symbol, e)
        return None
