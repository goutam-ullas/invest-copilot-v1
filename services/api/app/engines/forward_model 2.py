from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------
FORWARD_MODEL_ENABLED = os.getenv("FORWARD_MODEL_ENABLED", "1").lower() in ("1", "true", "yes")
WACC_RISK_FREE = float(os.getenv("WACC_RISK_FREE", "0.042"))
WACC_ERP = float(os.getenv("WACC_ERP", "0.055"))
WACC_TERMINAL_GROWTH_BASE = float(os.getenv("WACC_TERMINAL_GROWTH_BASE", "0.025"))

_TAX_RATE = 0.21


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_utc() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _safe_div(num: float | None, denom: float | None) -> float | None:
    if num is None or denom is None or denom == 0:
        return None
    return num / denom


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _json_loads_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Historical extraction
# ---------------------------------------------------------------------------

# Concept aliases used in company_facts
_CONCEPT_MAP = {
    "revenue": [
        "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet", "SalesRevenueGoodsNet",
    ],
    "operating_income": [
        "OperatingIncomeLoss",
    ],
    "net_income": [
        "NetIncomeLoss",
    ],
    "cfo": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsForCapitalImprovements",
    ],
    "d_and_a": [
        "DepreciationDepletionAndAmortization",
        "Depreciation",
    ],
    "total_assets": [
        "Assets",
    ],
    "shares_outstanding": [
        "CommonStockSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasic",
    ],
}


def _fetch_concept(symbol: str, conn, concepts: list[str], fp: str = "FY", limit: int = 6) -> list[tuple[str, float]]:
    """Fetch (period_end, value) pairs for the first matching concept, annual FY only."""
    sym = symbol.upper()
    for concept in concepts:
        try:
            rows = conn.execute(text("""
                SELECT period_end, value FROM company_facts
                WHERE symbol = :sym AND concept = :concept AND fp = :fp
                  AND unit IN ('USD', 'shares', 'pure')
                  AND value IS NOT NULL
                ORDER BY period_end DESC
                LIMIT :lim
            """), {"sym": sym, "concept": concept, "fp": fp, "lim": limit}).fetchall()
            if rows:
                return [(str(r[0]), float(r[1])) for r in rows]
        except Exception as e:
            log.debug("_fetch_concept(%s, %s) failed: %s", sym, concept, e)
    return []


def _cagr(start: float, end: float, years: int) -> float | None:
    if years <= 0 or start <= 0 or end <= 0:
        return None
    return (end / start) ** (1.0 / years) - 1.0


def _extract_historical(symbol: str, conn) -> dict | None:
    """
    Extract up to 5 most recent annual FY data points from company_facts.
    Returns None if fewer than 3 years of revenue data.
    """
    sym = symbol.upper()

    rev_series = _fetch_concept(sym, conn, _CONCEPT_MAP["revenue"])
    if len(rev_series) < 3:
        return None

    # Reverse to oldest-first for CAGR computation
    rev_series = list(reversed(rev_series[:5]))
    rev_values = [v for _, v in rev_series]
    n_years = len(rev_values) - 1
    rev_cagr = _cagr(rev_values[0], rev_values[-1], n_years)
    rev_growth_rates = []
    for i in range(1, len(rev_values)):
        if rev_values[i - 1] > 0:
            rev_growth_rates.append((rev_values[i] - rev_values[i - 1]) / rev_values[i - 1])
    rev_std_dev = float(
        (sum((g - sum(rev_growth_rates) / len(rev_growth_rates)) ** 2 for g in rev_growth_rates) / len(rev_growth_rates)) ** 0.5
    ) if len(rev_growth_rates) >= 2 else 0.05

    # Operating income + D&A → EBITDA
    oi_series = _fetch_concept(sym, conn, _CONCEPT_MAP["operating_income"])
    da_series = _fetch_concept(sym, conn, _CONCEPT_MAP["d_and_a"])
    oi_values = {pe: v for pe, v in oi_series}
    da_values = {pe: v for pe, v in da_series}

    ebitda_margins: list[float] = []
    for pe, rev in rev_series:
        oi = oi_values.get(pe)
        da = da_values.get(pe)
        if oi is not None and rev > 0:
            ebitda = oi + (da or 0.0)
            ebitda_margins.append(ebitda / rev)

    ebitda_margin_avg = sum(ebitda_margins) / len(ebitda_margins) if ebitda_margins else 0.15
    ebitda_margin_trend = (ebitda_margins[-1] - ebitda_margins[0]) if len(ebitda_margins) >= 2 else 0.0

    # Capex intensity
    capex_series = _fetch_concept(sym, conn, _CONCEPT_MAP["capex"])
    capex_values = {pe: abs(v) for pe, v in capex_series}  # capex is often negative in XBRL
    capex_pcts: list[float] = []
    for pe, rev in rev_series:
        cx = capex_values.get(pe)
        if cx is not None and rev > 0:
            capex_pcts.append(cx / rev)
    capex_pct_rev_avg = sum(capex_pcts) / len(capex_pcts) if capex_pcts else 0.04

    # Shares outstanding (most recent)
    shares_series = _fetch_concept(sym, conn, _CONCEPT_MAP["shares_outstanding"])
    shares_outstanding = shares_series[0][1] if shares_series else None

    # Latest revenue
    latest_revenue = rev_values[-1]

    return {
        "latest_revenue": latest_revenue,
        "rev_cagr_5y": rev_cagr,
        "ebitda_margin_avg": ebitda_margin_avg,
        "ebitda_margin_trend": ebitda_margin_trend,
        "capex_pct_rev_avg": capex_pct_rev_avg,
        "nwc_delta_approx": 0.02,  # conservative approximation
        "rev_std_dev": rev_std_dev,
        "shares_outstanding": shares_outstanding,
        "years_available": n_years + 1,
        "data_quality": "full" if n_years >= 4 else "partial",
    }


# ---------------------------------------------------------------------------
# WACC
# ---------------------------------------------------------------------------

def _beta_from_price_history(symbol: str, conn) -> float | None:
    """
    Estimate beta from screen_universe vol_1y proxy: beta ≈ vol_stock / vol_market.
    Market vol benchmark: 0.18 (S&P 500 typical annual vol).
    Falls back to regression-less approximation.
    """
    sym = symbol.upper()
    try:
        row = conn.execute(text("""
            SELECT vol_1y FROM screen_universe
            WHERE symbol = :sym
            LIMIT 1
        """), {"sym": sym}).fetchone()
        if row and row[0] is not None:
            vol = float(row[0])
            beta = vol / 0.18
            return _clamp(beta, 0.4, 2.5)
    except Exception as e:
        log.debug("_beta_from_price_history(%s) failed: %s", sym, e)
    return None


def _compute_wacc(symbol: str, conn, market_cap: float) -> dict:
    risk_free = WACC_RISK_FREE
    erp = WACC_ERP

    beta = _beta_from_price_history(symbol, conn) or 1.0

    if market_cap < 2e9:
        size_premium = 0.015
    elif market_cap < 10e9:
        size_premium = 0.0075
    else:
        size_premium = 0.0

    wacc = risk_free + beta * erp + size_premium
    wacc = _clamp(wacc, 0.07, 0.18)

    return {
        "wacc": wacc,
        "beta": beta,
        "risk_free": risk_free,
        "erp": erp,
        "size_premium": size_premium,
    }


# ---------------------------------------------------------------------------
# Scenario projection
# ---------------------------------------------------------------------------

def _project_scenario(
    historical: dict,
    scenario: str,
    consensus_anchor: dict | None,
    wacc: float,
) -> dict:
    """
    Pure function. Projects 5-year DCF for one scenario.
    Returns full scenario dict matching the schema or raises ValueError.
    """
    hist_cagr = historical.get("rev_cagr_5y") or 0.05
    std_dev = historical.get("rev_std_dev") or 0.05
    margin_avg = historical.get("ebitda_margin_avg") or 0.15
    margin_trend = historical.get("ebitda_margin_trend") or 0.0
    capex_pct = historical.get("capex_pct_rev_avg") or 0.04
    nwc_pct = historical.get("nwc_delta_approx") or 0.02
    rev0 = historical.get("latest_revenue") or 1.0
    shares = historical.get("shares_outstanding")
    tg = WACC_TERMINAL_GROWTH_BASE

    # Consensus NTM growth anchor
    ntm_rev_est = (consensus_anchor or {}).get("ntm_rev_est")
    consensus_cagr: float | None = None
    if ntm_rev_est and rev0 > 0:
        consensus_cagr = max(-0.10, min(0.30, ntm_rev_est / rev0 - 1.0))

    # Scenario-specific overrides
    if scenario == "base":
        rev_cagr = consensus_cagr if consensus_cagr is not None else hist_cagr * 0.9
        margin_delta_per_yr = 0.0
        margin_start = margin_avg
    elif scenario == "bull":
        rev_cagr = hist_cagr + std_dev
        margin_delta_per_yr = 0.005  # +50bps/yr
        margin_start = margin_avg
    elif scenario == "bear":
        rev_cagr = max(hist_cagr - std_dev, -0.05)
        margin_delta_per_yr = -0.01  # -100bps/yr
        margin_start = margin_avg
    else:
        raise ValueError(f"Unknown scenario: {scenario}")

    # Cap growth rates to sane ranges
    rev_cagr = _clamp(rev_cagr, -0.10, 0.30)

    # 5-year FCF projection
    fcf_list: list[float] = []
    pv_fcfs = 0.0
    revenue_t = rev0
    margin_t = margin_start

    for t in range(1, 6):
        revenue_t = revenue_t * (1.0 + rev_cagr)
        margin_t = margin_t + margin_delta_per_yr
        margin_t = _clamp(margin_t, 0.01, 0.60)
        ebitda_t = revenue_t * margin_t
        ebit_t = ebitda_t  # simplified: ignore D&A for FCF
        tax_t = ebit_t * _TAX_RATE
        capex_t = revenue_t * capex_pct
        nwc_delta_t = revenue_t * nwc_pct
        fcf_t = ebitda_t * (1.0 - _TAX_RATE) - capex_t - nwc_delta_t
        fcf_list.append(fcf_t)
        pv_fcfs += fcf_t / ((1.0 + wacc) ** t)

    year5_fcf = fcf_list[-1] if fcf_list else 0.0
    year1_revenue = rev0 * (1.0 + rev_cagr)
    year5_revenue = rev0 * ((1.0 + rev_cagr) ** 5)

    # Terminal value (Gordon growth)
    if wacc <= tg:
        tg = wacc - 0.01  # prevent division by zero
    terminal_value = year5_fcf * (1.0 + tg) / (wacc - tg)
    pv_terminal = terminal_value / ((1.0 + wacc) ** 5)

    intrinsic_ev = pv_fcfs + pv_terminal
    # No net debt adjustment available without balance sheet data; use EV as equity proxy
    intrinsic_equity = intrinsic_ev

    implied_price: float | None = None
    if shares and shares > 0:
        implied_price = intrinsic_equity / shares

    return {
        "revenue_cagr": round(rev_cagr, 4),
        "year1_revenue": round(year1_revenue, 0),
        "year5_revenue": round(year5_revenue, 0),
        "ebitda_margin_y1": round(margin_start + margin_delta_per_yr, 4),
        "ebitda_margin_y5": round(margin_start + 5 * margin_delta_per_yr, 4),
        "capex_pct_revenue": round(capex_pct, 4),
        "nwc_delta_pct_revenue": round(nwc_pct, 4),
        "year5_fcf": round(year5_fcf, 0),
        "terminal_value": round(terminal_value, 0),
        "present_value_fcfs": round(pv_fcfs, 0),
        "intrinsic_value": round(intrinsic_equity, 0),
        "implied_price": round(implied_price, 2) if implied_price is not None else None,
    }


# ---------------------------------------------------------------------------
# Sensitivity table
# ---------------------------------------------------------------------------

def _sensitivity_table(
    base_scenario: dict,
    wacc_base: float,
    tg_base: float,
    shares: float | None,
) -> list[list]:
    """
    5×3 matrix: rows = WACC ± [100, 50, 0, -50, -100] bps,
    cols = TG [0.01, 0.02, 0.03].
    Returns implied price at each cell (or None if shares unavailable).
    """
    wacc_offsets = [0.01, 0.005, 0.0, -0.005, -0.01]  # +100, +50, 0, -50, -100 bps
    tg_values = [0.01, 0.02, 0.03]

    year5_fcf = base_scenario.get("year5_fcf") or 0.0
    pv_fcfs = base_scenario.get("present_value_fcfs") or 0.0

    table: list[list] = []
    for w_offset in wacc_offsets:
        row_vals: list = []
        w = _clamp(wacc_base + w_offset, 0.05, 0.25)
        for tg in tg_values:
            if w <= tg:
                row_vals.append(None)
                continue
            tv = year5_fcf * (1.0 + tg) / (w - tg)
            pv_tv = tv / ((1.0 + w) ** 5)
            iv = pv_fcfs + pv_tv
            price = round(iv / shares, 2) if shares and shares > 0 else None
            row_vals.append(price)
        table.append(row_vals)

    return table


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def build_forward_model(
    symbol: str,
    user_id: str | None,
    conn,
) -> dict | None:
    """
    Build full forward model for one symbol using an open connection.
    Returns the model dict ready for upsert, or None if data is insufficient.
    """
    sym = symbol.upper()

    historical = _extract_historical(sym, conn)
    if historical is None:
        log.info("build_forward_model(%s): insufficient historical data", sym)
        return None

    # Market cap from screen_results
    market_cap: float = 1e10  # default large-cap
    price: float | None = None
    try:
        row = conn.execute(text("""
            SELECT market_cap, price FROM screen_results
            WHERE symbol = :sym
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": sym}).fetchone()
        if row:
            if row[0] is not None:
                market_cap = float(row[0])
            if row[1] is not None:
                price = float(row[1])
    except Exception as e:
        log.debug("build_forward_model(%s): screen_results fetch failed: %s", sym, e)

    wacc_info = _compute_wacc(sym, conn, market_cap)
    wacc = wacc_info["wacc"]

    # Consensus anchor (optional)
    consensus_anchor: dict | None = None
    try:
        from .consensus_engine import fetch_consensus_signals
        consensus_anchor = fetch_consensus_signals(sym)
    except Exception as e:
        log.debug("build_forward_model(%s): consensus fetch failed: %s", sym, e)

    shares = historical.get("shares_outstanding")

    # Project 3 scenarios
    scenarios: dict[str, dict] = {}
    for sc in ("bull", "base", "bear"):
        try:
            scenarios[sc] = _project_scenario(historical, sc, consensus_anchor, wacc)
        except Exception as e:
            log.warning("build_forward_model(%s): scenario %s failed: %s", sym, sc, e)
            scenarios[sc] = {}

    base_sc = scenarios.get("base", {})
    bull_sc = scenarios.get("bull", {})
    bear_sc = scenarios.get("bear", {})

    # Intrinsic value summary
    base_price = base_sc.get("implied_price")
    bull_price = bull_sc.get("implied_price")
    bear_price = bear_sc.get("implied_price")

    upside_base = None
    upside_bull = None
    upside_bear = None
    if price and price > 0:
        if base_price is not None:
            upside_base = round((base_price - price) / price, 4)
        if bull_price is not None:
            upside_bull = round((bull_price - price) / price, 4)
        if bear_price is not None:
            upside_bear = round((bear_price - price) / price, 4)

    intrinsic_value_json = {
        "base_iv": base_price,
        "bull_iv": bull_price,
        "bear_iv": bear_price,
        "upside_base": upside_base,
        "upside_bull": upside_bull,
        "upside_bear": upside_bear,
    }

    # Sensitivity table
    sensitivity: list[list] = []
    try:
        sensitivity = _sensitivity_table(base_sc, wacc, WACC_TERMINAL_GROWTH_BASE, shares)
    except Exception as e:
        log.warning("build_forward_model(%s): sensitivity table failed: %s", sym, e)

    assumptions_json = {
        "rev_cagr_5y": historical.get("rev_cagr_5y"),
        "ebitda_margin_avg": historical.get("ebitda_margin_avg"),
        "ebitda_margin_trend": historical.get("ebitda_margin_trend"),
        "capex_pct_rev_avg": historical.get("capex_pct_rev_avg"),
        "nwc_delta_approx": historical.get("nwc_delta_approx"),
        "rev_std_dev": historical.get("rev_std_dev"),
        "years_available": historical.get("years_available"),
        "consensus_ntm_rev": (consensus_anchor or {}).get("ntm_rev_est"),
    }

    data_quality = historical.get("data_quality", "partial")
    data_notes = f"{historical.get('years_available', 0)} years of annual data"

    return {
        "symbol": sym,
        "user_id": user_id,
        "region": "us",
        "run_ts": _now_utc(),
        "wacc": wacc_info["wacc"],
        "beta": wacc_info["beta"],
        "risk_free_rate": wacc_info["risk_free"],
        "erp": wacc_info["erp"],
        "size_premium": wacc_info["size_premium"],
        "scenario_json": json.dumps(scenarios),
        "assumptions_json": json.dumps(assumptions_json),
        "intrinsic_value_json": json.dumps(intrinsic_value_json),
        "sensitivity_json": json.dumps(sensitivity),
        "model_version": "v1",
        "data_quality": data_quality,
        "data_notes": data_notes,
    }


# ---------------------------------------------------------------------------
# Batch entry point
# ---------------------------------------------------------------------------

def run_forward_model(symbols: list[str], region: str = "us") -> dict:
    """
    Batch: build and upsert forward models for all supplied symbols.
    Typically called with active_coverage symbols.
    Returns {"ok": bool, "count": int, ...}.  Never raises.
    """
    if not FORWARD_MODEL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    symbols = symbols or []
    if not symbols:
        return {"ok": True, "count": 0}
    try:
        eng = get_engine()
        count = 0
        errors = 0
        with eng.connect() as conn:
            for sym in symbols:
                try:
                    model = build_forward_model(sym, user_id=None, conn=conn)
                    if model is None:
                        log.info("run_forward_model: skipping %s (insufficient data)", sym)
                        continue
                    is_sqlite = conn.engine.dialect.name == "sqlite"
                    if is_sqlite:
                        conn.execute(text("""
                            INSERT INTO forward_models
                              (symbol, user_id, region, run_ts, wacc, beta, risk_free_rate, erp,
                               size_premium, scenario_json, assumptions_json, intrinsic_value_json,
                               sensitivity_json, model_version, data_quality, data_notes)
                            VALUES
                              (:symbol, :user_id, :region, :run_ts, :wacc, :beta, :risk_free_rate,
                               :erp, :size_premium, :scenario_json, :assumptions_json,
                               :intrinsic_value_json, :sensitivity_json, :model_version,
                               :data_quality, :data_notes)
                        """), model)
                    else:
                        conn.execute(text("""
                            INSERT INTO forward_models
                              (symbol, user_id, region, run_ts, wacc, beta, risk_free_rate, erp,
                               size_premium, scenario_json, assumptions_json, intrinsic_value_json,
                               sensitivity_json, model_version, data_quality, data_notes)
                            VALUES
                              (:symbol, :user_id, :region, :run_ts, :wacc, :beta, :risk_free_rate,
                               :erp, :size_premium, CAST(:scenario_json AS JSONB),
                               CAST(:assumptions_json AS JSONB), CAST(:intrinsic_value_json AS JSONB),
                               CAST(:sensitivity_json AS JSONB),
                               :model_version, :data_quality, :data_notes)
                        """), model)
                    count += 1
                except Exception as e:
                    log.warning("run_forward_model: %s failed: %s", sym, e)
                    errors += 1
                    conn.rollback()  # reset aborted transaction so next symbol can run
            conn.commit()
        return {"ok": True, "count": count, "errors": errors}
    except Exception as e:
        log.exception("run_forward_model failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Per-symbol fetch for analyst integration
# ---------------------------------------------------------------------------

def fetch_forward_model(symbol: str) -> dict | None:
    """
    Return latest forward_models row for symbol, or None on missing/error.
    Deserializes JSON columns before returning.
    Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT symbol, user_id, region, run_ts, wacc, beta, risk_free_rate, erp,
                       size_premium, scenario_json, assumptions_json, intrinsic_value_json,
                       sensitivity_json, model_version, data_quality, data_notes, created_at
                FROM forward_models
                WHERE symbol = :sym
                ORDER BY run_ts DESC
                LIMIT 1
            """), {"sym": sym}).fetchone()
        if row is None:
            return None
        result = dict(row._mapping)
        for col in ("scenario_json", "assumptions_json", "intrinsic_value_json", "sensitivity_json"):
            result[col] = _json_loads_safe(result.get(col))
        return result
    except Exception as e:
        log.warning("fetch_forward_model(%s) failed: %s", sym, e)
        return None
