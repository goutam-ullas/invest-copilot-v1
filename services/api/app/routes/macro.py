"""Macro Research tab endpoints.

Three routes, all auth-gated, reuse the existing macro_panel /
macro_regime / geopolitics_engine helpers:

  GET /engines/macro/snapshot              — full panel + regime +
                                              geopolitics + sector
                                              implications (single
                                              round-trip for the tab)
  GET /engines/macro/indicator/{indicator} — 5y history + percentile
                                              context for the detail
                                              drawer

`/portfolio/macro-exposure` lives in routes/portfolio.py (user-scoped,
fits with the rest of the portfolio user routes).

All endpoints return graceful empty shapes (regime=null, indicators=[])
when the underlying tables are warming up — the front-end handles
the empty state.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from app.core.user_scope import get_authenticated_user_id
from app.db import get_engine

log = logging.getLogger(__name__)

router = APIRouter(prefix="/engines/macro", tags=["macro"])


# ── Indicator metadata ───────────────────────────────────────────────


# Per-indicator metadata for the UI. Mirrors the engine's INDICATORS
# list but adds display attributes (label, unit, description). Kept
# here rather than in macro_panel.py so the engine stays display-
# agnostic — the same panel could feed multiple surfaces.
INDICATOR_META: dict[str, dict[str, str]] = {
    # Rates
    "dgs2":      {"label": "2Y Treasury",      "unit": "pct",  "description": "Yield on 2-year US Treasury note."},
    "dgs10":     {"label": "10Y Treasury",     "unit": "pct",  "description": "Yield on 10-year US Treasury note — benchmark long-rate."},
    "dgs30":     {"label": "30Y Treasury",     "unit": "pct",  "description": "Yield on 30-year US Treasury bond."},
    "t10y2y":    {"label": "Curve 2s10s",      "unit": "spread_bps", "description": "10Y minus 2Y Treasury yield. Negative = inversion (historical recession signal)."},
    "t10y3m":    {"label": "Curve 3m10y",      "unit": "spread_bps", "description": "10Y Treasury minus 3-month T-Bill — NY Fed's recession-probability input."},
    "dfii10":    {"label": "10Y Real Yield",   "unit": "pct",  "description": "10-year Treasury Inflation-Protected Securities (TIPS) yield."},
    # Credit
    "bamlh0a0hym2": {"label": "HY OAS",        "unit": "pct",  "description": "ICE BofA US High Yield Index option-adjusted spread. Wider = credit stress."},
    "bamlc0a0cm":   {"label": "IG OAS",        "unit": "pct",  "description": "ICE BofA US Corporate Index OAS — investment grade credit spread."},
    # Inflation
    "cpi_yoy":      {"label": "CPI YoY",       "unit": "pct",  "description": "Headline Consumer Price Index, year-over-year change."},
    "core_cpi_yoy": {"label": "Core CPI YoY",  "unit": "pct",  "description": "Core CPI (ex food & energy), YoY change."},
    "t5yifr":       {"label": "5Y5Y Breakeven","unit": "pct",  "description": "5-year forward 5-year inflation expectation (TIPS-derived)."},
    # Growth
    "gdpnow":   {"label": "GDPNow",            "unit": "pct",  "description": "Atlanta Fed nowcast of current-quarter real GDP growth."},
    "lei_yoy":  {"label": "Coincident YoY",    "unit": "pct",  "description": "Coincident Economic Activity Index YoY change (USPHCI)."},
    # Labor
    "unrate":     {"label": "Unemployment",    "unit": "pct",  "description": "US headline unemployment rate."},
    "payems_mom": {"label": "NFP (MoM)",       "unit": "level","description": "Non-farm payrolls — monthly change in thousands."},
    "icsa_4wma":  {"label": "Jobless claims",  "unit": "level","description": "Initial jobless claims, 4-week moving average."},
    # Consumer
    "retail_yoy":{"label": "Retail sales YoY", "unit": "pct",  "description": "Retail sales (advance, ex-food services), YoY change."},
    "pce_yoy":   {"label": "Personal spending","unit": "pct",  "description": "Personal Consumption Expenditures, YoY change."},
    "umcsent":   {"label": "U-Mich Sentiment", "unit": "level","description": "University of Michigan Consumer Sentiment index."},
    # Debt
    "tdsp":              {"label": "HH debt service",   "unit": "pct",  "description": "Household debt service ratio as % of disposable income."},
    "federal_debt_gdp":  {"label": "Federal debt / GDP","unit": "pct",  "description": "US federal debt to GDP ratio."},
    # Activity
    "ism_mfg":   {"label": "Mfg new orders",   "unit": "level","description": "Manufacturers' new orders (proxy for ISM Mfg PMI)."},
    # Cross-asset
    "vixcls":    {"label": "VIX",              "unit": "level","description": "CBOE VIX volatility index — equity-vol risk gauge."},
    "dtwexbgs":  {"label": "Dollar (DXY)",     "unit": "level","description": "Trade-weighted broad US dollar index."},
    "dcoilwtico":{"label": "WTI Crude",        "unit": "level","description": "West Texas Intermediate crude oil spot price ($/bbl)."},
    # Cycle
    "recproba":  {"label": "Recession prob",   "unit": "pct",  "description": "NY Fed yield-curve-derived 12-month recession probability."},
    # Geopolitics
    "gpr_index": {"label": "Policy uncertainty","unit": "level","description": "Baker-Bloom-Davis US Economic Policy Uncertainty Index, daily."},
    # ── Regional rates (PR 1 of global macro coverage) ──
    "de_10y_monthly": {"label": "Germany 10Y",   "unit": "pct",   "description": "Germany 10-year government bond yield (Bund) — eurozone proxy."},
    "gb_10y_monthly": {"label": "UK 10Y (Gilt)", "unit": "pct",   "description": "UK 10-year government bond yield (Gilt)."},
    "jp_10y_monthly": {"label": "Japan 10Y",     "unit": "pct",   "description": "Japan 10-year government bond yield (JGB)."},
    "ecb_depo_rate":  {"label": "ECB depo rate", "unit": "pct",   "description": "European Central Bank deposit facility rate."},
    "boe_rate":       {"label": "BOE bank rate", "unit": "pct",   "description": "Bank of England bank rate (OECD-published)."},
    "boj_rate":       {"label": "BOJ call rate", "unit": "pct",   "description": "Bank of Japan uncollateralized overnight call rate."},
    # ── Regional credit (PR 1) ──
    "eu_hy_oas":      {"label": "EUR HY OAS",    "unit": "pct",   "description": "ICE BofA Euro High Yield index OAS — eurozone credit stress proxy."},
    # ── Global cross-asset (PR 2) ──
    "dcoilbrenteu":     {"label": "Brent Crude",   "unit": "level", "description": "Brent crude oil spot price ($/bbl)."},
    "usd_jpy":          {"label": "USD / JPY",     "unit": "level", "description": "USD to Japanese Yen exchange rate."},
    "usd_cny":          {"label": "USD / CNY",     "unit": "level", "description": "USD to Chinese Yuan exchange rate."},
    "copper_monthly":   {"label": "Copper (LME)",  "unit": "level", "description": "Copper spot price, LME, $/metric ton (monthly)."},
    "iron_ore_monthly": {"label": "Iron Ore",      "unit": "level", "description": "Iron ore spot price, $/metric ton (monthly)."},
    # ── Regional inflation (PR 3 of global macro coverage) ──
    "eu_cpi_yoy": {"label": "Eurozone CPI YoY",  "unit": "pct", "description": "Eurozone HICP, year-over-year change."},
    "gb_cpi_yoy": {"label": "UK CPI YoY",        "unit": "pct", "description": "UK Consumer Price Index, YoY change."},
    "jp_cpi_yoy": {"label": "Japan CPI YoY",     "unit": "pct", "description": "Japan CPI, YoY change."},
    "cn_cpi_yoy": {"label": "China CPI YoY",     "unit": "pct", "description": "China CPI, YoY change."},
    # ── Regional labor (PR 3) ──
    "eu_unrate":  {"label": "Eurozone unemp",    "unit": "pct", "description": "Eurozone harmonised unemployment rate."},
    "gb_unrate":  {"label": "UK unemployment",   "unit": "pct", "description": "UK harmonised unemployment rate."},
    "jp_unrate":  {"label": "Japan unemployment","unit": "pct", "description": "Japan harmonised unemployment rate."},
    # ── Real-economy depth panel ──
    "eu_gdp_yoy":              {"label": "Eurozone GDP YoY",     "unit": "pct",   "description": "Eurozone real GDP year-over-year growth."},
    "jp_gdp_yoy":              {"label": "Japan GDP YoY",         "unit": "pct",   "description": "Japan real GDP year-over-year growth."},
    "cn_pmi":                  {"label": "China PMI",             "unit": "level", "description": "China business activity and manufacturing survey proxy."},
    "g7_cli":                  {"label": "G7 leading index",      "unit": "level", "description": "Composite leading indicator for G7 activity."},
    "us_deficit":              {"label": "US budget balance",     "unit": "level", "description": "US federal surplus or deficit measure."},
    "capacity_util":           {"label": "Capacity utilization",  "unit": "pct",   "description": "Share of US industrial capacity in use; a supply-tightness signal."},
    "industrial_production_yoy": {"label": "Industrial output YoY", "unit": "pct", "description": "US industrial production year-over-year growth."},
    "mfg_production_yoy":      {"label": "Mfg output YoY",        "unit": "pct",   "description": "US manufacturing production year-over-year growth."},
    "durable_new_orders_yoy":  {"label": "Durable orders YoY",    "unit": "pct",   "description": "US durable-goods new orders year-over-year growth."},
    "core_capex_orders_yoy":   {"label": "Core capex orders YoY", "unit": "pct",   "description": "Nondefense capital-goods orders ex-aircraft, year-over-year growth."},
    "durable_unfilled_orders": {"label": "Unfilled durable orders", "unit": "level", "description": "US durable-goods order backlog."},
    "housing_starts":          {"label": "Housing starts",        "unit": "level", "description": "US housing starts, seasonally adjusted annual rate."},
    "building_permits":        {"label": "Building permits",      "unit": "level", "description": "US building permits, seasonally adjusted annual rate."},
    "auto_saar":               {"label": "Auto sales SAAR",       "unit": "level", "description": "US total vehicle sales, seasonally adjusted annual rate."},
    "retail_inv_to_sales":     {"label": "Retail inventory / sales", "unit": "level", "description": "Retail inventory-to-sales ratio."},
    "total_inv_to_sales":      {"label": "Total inventory / sales", "unit": "level", "description": "Total business inventory-to-sales ratio."},
    "cass_freight_shipments_yoy": {"label": "Freight shipments YoY", "unit": "pct", "description": "Cass freight shipment volume year-over-year growth."},
    "semi_production_yoy":     {"label": "Semiconductor output YoY", "unit": "pct", "description": "Semiconductor and electronic component production year-over-year growth."},
    "ppi_all_commodities_yoy": {"label": "Commodity PPI YoY",      "unit": "pct", "description": "Producer prices for all commodities, year-over-year growth."},
    "ppi_metals_yoy":          {"label": "Metals PPI YoY",          "unit": "pct", "description": "Producer prices for metals, year-over-year growth."},
    "eci_comp_yoy":            {"label": "Employment cost YoY",    "unit": "pct", "description": "Employment cost index year-over-year growth."},
    "avg_hourly_earnings_yoy": {"label": "Hourly earnings YoY",    "unit": "pct", "description": "Average hourly earnings year-over-year growth."},
    "import_price_yoy":        {"label": "Import prices YoY",      "unit": "pct", "description": "US import prices year-over-year growth."},
}


def _unit_format(value: float | None, unit: str) -> str:
    """Format a numeric indicator value according to its unit."""
    if value is None:
        return "—"
    try:
        v = float(value)
    except Exception:
        return "—"
    if unit == "pct":
        return f"{v:.2f}%"
    if unit == "spread_bps":
        return f"{v * 100:.0f} bps"
    if unit == "level":
        if abs(v) >= 1000:
            return f"{v:,.0f}"
        return f"{v:.2f}"
    if unit == "index":
        return f"{v:.0f}"
    return f"{v:.2f}"


# ── /engines/macro/snapshot ─────────────────────────────────────────


@router.get("/snapshot")
def macro_snapshot(
    region: str = Query("US", pattern="^(US|EU|GB|JP|CN|global)$"),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Full Macro tab snapshot, scoped to a region.

    Filters macro_panel by region. Global cross-asset indicators
    (region='global') are always included — they affect every market.
    Regime + geopolitics + sector_implications stay US-anchored for
    now (Fed leads global rate cycle; regional regime classifiers
    are a v2 effort).
    """
    try:
        from app.engines.macro_panel import INDICATORS
        from app.engines.macro_regime import (
            get_latest_regime,
            IMPLICATIONS,
            SECTOR_ELASTICITY,
            get_implication,
        )
        from app.engines.geopolitics_engine import get_latest_geopolitics
    except Exception as e:
        log.exception("macro.snapshot import failed: %s", e)
        raise HTTPException(status_code=500, detail="macro module unavailable")

    eng = get_engine()
    panel_date: str | None = None
    indicators_payload: list[dict[str, Any]] = []
    regime_row: dict[str, Any] | None = None
    geo_row: dict[str, Any] | None = None

    with eng.connect() as conn:
        is_pg = conn.engine.dialect.name != "sqlite"

        # Latest value per indicator + asof, filtered by region. Global
        # cross-asset indicators (region='global') are always included
        # because they drive every market.
        region_filter_params = {"region": region}
        if is_pg:
            latest_rows = conn.execute(text("""
                SELECT DISTINCT ON (indicator) indicator, asof_date, value, category
                FROM macro_panel
                WHERE region = :region OR region = 'global'
                ORDER BY indicator, asof_date DESC
            """), region_filter_params).fetchall()
        else:
            latest_rows = conn.execute(text("""
                SELECT mp1.indicator, mp1.asof_date, mp1.value, mp1.category
                FROM macro_panel mp1
                WHERE (mp1.region = :region OR mp1.region = 'global')
                  AND mp1.asof_date = (
                    SELECT MAX(asof_date) FROM macro_panel mp2
                    WHERE mp2.indicator = mp1.indicator
                  )
            """), region_filter_params).fetchall()

        latest_by_indicator: dict[str, dict[str, Any]] = {}
        for r in latest_rows:
            ind, asof, val, cat = r[0], r[1], r[2], r[3]
            latest_by_indicator[ind] = {
                "value": float(val) if val is not None else None,
                "asof_date": str(asof),
                "category": cat,
            }
            if panel_date is None or str(asof) > panel_date:
                panel_date = str(asof)

        # Batch sparkline query — last 90 days per indicator.
        ind_names = list(latest_by_indicator.keys())
        sparkline_by_indicator: dict[str, list[dict[str, Any]]] = {n: [] for n in ind_names}
        if ind_names:
            cutoff = (date.today() - timedelta(days=120)).isoformat()
            if is_pg:
                spark_rows = conn.execute(text("""
                    SELECT indicator, asof_date, value
                    FROM macro_panel
                    WHERE indicator = ANY(:names)
                      AND asof_date >= :cutoff
                    ORDER BY indicator, asof_date ASC
                """), {"names": ind_names, "cutoff": cutoff}).fetchall()
            else:
                ph = ", ".join(f":n{i}" for i in range(len(ind_names)))
                params = {f"n{i}": n for i, n in enumerate(ind_names)}
                params["cutoff"] = cutoff
                spark_rows = conn.execute(text(f"""
                    SELECT indicator, asof_date, value
                    FROM macro_panel
                    WHERE indicator IN ({ph})
                      AND asof_date >= :cutoff
                    ORDER BY indicator, asof_date ASC
                """), params).fetchall()
            for r in spark_rows:
                ind = r[0]
                if ind in sparkline_by_indicator:
                    sparkline_by_indicator[ind].append({
                        "date": str(r[1]),
                        "value": float(r[2]) if r[2] is not None else None,
                    })

        # Build the indicator list in the same order as engine INDICATORS.
        for s in INDICATORS:
            row = latest_by_indicator.get(s.indicator)
            if not row:
                continue
            meta = INDICATOR_META.get(s.indicator) or {}
            value = row["value"]
            unit = meta.get("unit", "level")
            spark = sparkline_by_indicator.get(s.indicator) or []
            # Compute 30d + 90d trend from the sparkline (cheap).
            def _trend_over(days_back: int):
                if not spark or value is None:
                    return None
                try:
                    target_dt = datetime.fromisoformat(row["asof_date"][:10]) - timedelta(days=days_back)
                except Exception:
                    return None
                prior = None
                for p in reversed(spark[:-1]):
                    try:
                        if datetime.fromisoformat(p["date"][:10]) <= target_dt:
                            prior = p["value"]
                            break
                    except Exception:
                        continue
                if prior is None:
                    prior = spark[0]["value"] if spark else None
                if prior is None:
                    return None
                change = value - prior
                change_pct = (change / abs(prior)) * 100 if prior else None
                direction = "rising" if change > 0 else "falling" if change < 0 else "stable"
                return {"direction": direction, "change": change, "change_pct": change_pct}

            indicators_payload.append({
                "indicator": s.indicator,
                "label": meta.get("label", s.indicator),
                "category": s.category,
                "value": value,
                "value_fmt": _unit_format(value, unit),
                "unit": unit,
                "description": meta.get("description", ""),
                "asof_date": row["asof_date"],
                "trend_30d": _trend_over(30),
                "trend_90d": _trend_over(90),
                "sparkline": spark[-90:],
            })

        regime_row = get_latest_regime(conn)
        geo_row = get_latest_geopolitics(conn)

    # Sector implications — only meaningful when we have a regime.
    sector_implications_payload = None
    if regime_row and regime_row.get("regime"):
        regime = regime_row["regime"]
        sectors = [
            "Information Technology",
            "Communication Services",
            "Consumer Discretionary",
            "Health Care",
            "Financials",
            "Industrials",
            "Consumer Staples",
            "Energy",
            "Utilities",
            "Real Estate",
            "Materials",
        ]
        by_sector = {s: get_implication(regime, s) for s in sectors}
        sector_implications_payload = {
            "regime_used": regime,
            "by_sector": by_sector,
            "elasticity": {s: SECTOR_ELASTICITY.get(s, 0.7) for s in sectors},
        }

    return {
        "asof": {
            "panel_date": panel_date,
            "regime_date": (regime_row or {}).get("asof_date"),
            "geopolitics_date": (geo_row or {}).get("asof_date"),
        },
        "regime": regime_row,
        "indicators": indicators_payload,
        "geopolitics": geo_row,
        "sector_implications": sector_implications_payload,
    }


# ── /engines/macro/indicator/{indicator} ────────────────────────────


@router.get("/indicator/{indicator}")
def macro_indicator(
    indicator: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Detail-drawer endpoint: up to 5 years of history + percentile
    context for one indicator."""
    indicator = indicator.lower().strip()
    meta = INDICATOR_META.get(indicator)
    if not meta:
        raise HTTPException(status_code=404, detail=f"Unknown indicator: {indicator}")

    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT asof_date, value
            FROM macro_panel
            WHERE indicator = :ind
            ORDER BY asof_date ASC
        """), {"ind": indicator}).fetchall()

    if not rows:
        return {
            "indicator": indicator,
            "label": meta.get("label"),
            "category": "unknown",
            "unit": meta.get("unit"),
            "description": meta.get("description"),
            "history": [],
            "current": None,
            "interpretation": None,
        }

    history = [{"date": str(r[0]), "value": float(r[1])} for r in rows]
    values = [p["value"] for p in history]
    latest = history[-1]

    # 30/90d trend.
    latest_dt = datetime.fromisoformat(latest["date"][:10])
    def trend_for(days_back: int):
        target = latest_dt - timedelta(days=days_back)
        for p in reversed(history[:-1]):
            try:
                if datetime.fromisoformat(p["date"][:10]) <= target:
                    return {
                        "value": p["value"],
                        "change": latest["value"] - p["value"],
                        "change_pct": ((latest["value"] - p["value"]) / abs(p["value"]) * 100) if p["value"] else None,
                        "direction": "rising" if latest["value"] > p["value"] else "falling" if latest["value"] < p["value"] else "stable",
                    }
            except Exception:
                continue
        return None

    # Percentile vs full history.
    def percentile(value: float) -> float:
        below = sum(1 for v in values if v < value)
        return (below / len(values)) * 100 if values else 0.0

    pct_5y = percentile(latest["value"])

    # Recent 5y window.
    cutoff_5y = latest_dt - timedelta(days=365 * 5)
    in_5y = [p for p in history if datetime.fromisoformat(p["date"][:10]) >= cutoff_5y]
    high_5y = max(in_5y, key=lambda p: p["value"]) if in_5y else None
    low_5y = min(in_5y, key=lambda p: p["value"]) if in_5y else None

    # Determine category from the row's most recent occurrence in panel.
    category_row = None
    with eng.connect() as conn:
        category_row = conn.execute(text(
            "SELECT category FROM macro_panel WHERE indicator = :ind ORDER BY asof_date DESC LIMIT 1"
        ), {"ind": indicator}).fetchone()
    category = category_row[0] if category_row else "unknown"

    # Interpretation: short ~1-line based on percentile + direction.
    interpretation = _build_interpretation(
        latest["value"], pct_5y, trend_for(90), meta.get("unit", "level"), meta.get("label", indicator)
    )

    return {
        "indicator": indicator,
        "label": meta.get("label"),
        "category": category,
        "unit": meta.get("unit"),
        "description": meta.get("description"),
        "history": history,
        "current": {
            "value": latest["value"],
            "value_fmt": _unit_format(latest["value"], meta.get("unit", "level")),
            "asof_date": latest["date"],
            "trend_30d": trend_for(30),
            "trend_90d": trend_for(90),
            "percentile_5y": pct_5y,
        },
        "recent_extremes": {
            "high_5y": high_5y,
            "low_5y": low_5y,
        },
        "interpretation": interpretation,
    }


@router.get("/policy-stance")
def policy_stance(
    region: str | None = Query(None, pattern="^(US|EU|GB|JP|CN)$"),
    lookback_days: int = Query(30, ge=1, le=365),
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Recent classified central-bank statements + hawkish/dovish scores.

    Reads the policy_statements + policy_statements_raw join. When
    `region` is supplied, filters to that region only. Falls back to
    all regions (US/EU/GB/JP/CN/other) ordered by statement date.
    """
    from app.engines.policy_extraction import get_policy_stance
    try:
        rows = get_policy_stance(region=region, lookback_days=lookback_days, limit=limit)
    except Exception as e:
        log.warning("policy_stance read failed: %s", e)
        rows = []

    # Compute a simple per-region aggregate hawkish-dovish score
    # (average of recent statements, weighted by recency 1/age_days).
    from collections import defaultdict
    from datetime import datetime, timezone
    aggregate: dict[str, dict[str, float]] = defaultdict(lambda: {"score_sum": 0.0, "weight_sum": 0.0, "n": 0})
    now = datetime.now(timezone.utc)
    for r in rows:
        try:
            reg = (r.get("region") or "").upper()
            if not reg:
                continue
            score = r.get("hawkish_dovish_score")
            if score is None:
                continue
            ts_str = r.get("statement_date") or r.get("classified_at")
            if not ts_str:
                continue
            ts = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age_days = max(1.0, (now - ts).total_seconds() / 86400.0)
            weight = 1.0 / age_days
            aggregate[reg]["score_sum"] += float(score) * weight
            aggregate[reg]["weight_sum"] += weight
            aggregate[reg]["n"] += 1
        except Exception:
            continue

    aggregate_out = {
        reg: {
            "score": (vals["score_sum"] / vals["weight_sum"]) if vals["weight_sum"] > 0 else None,
            "n_statements": vals["n"],
        }
        for reg, vals in aggregate.items()
    }

    # `asof` = most-recent statement_date across all returned rows;
    # surfaced for the UI so users see how fresh the snapshot is.
    asof = None
    for r in rows:
        d = r.get("statement_date") or r.get("classified_at")
        if d and (asof is None or str(d) > asof):
            asof = str(d)

    return {
        "region": region,
        "lookback_days": lookback_days,
        "asof": asof,
        "rows": rows,
        "aggregate_by_region": aggregate_out,
    }


@router.get("/regional-flow")
def regional_flow(
    user_id: str = Depends(get_authenticated_user_id),
):
    """Latest regional ETF flow proxy snapshot.

    Returns one row per region (US/EU/GB/JP/CN) with 30d/90d/YTD
    returns + relative strength vs SPY + 30d volume z-score. Read
    path for the Macro tab rotation matrix.
    """
    from app.engines.regional_flow import get_latest_flow
    try:
        rows = get_latest_flow()
    except Exception as e:
        log.warning("regional_flow read failed: %s", e)
        rows = []

    return {
        "asof": rows[0]["asof_date"] if rows else None,
        "rows": rows,
    }


@router.get("/regional-regime/{region}")
def regional_regime(
    region: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    """4-state macro regime for a non-US region (EU / JP / CN).

    Mirrors the US regime shape (`/snapshot`'s regime block) so the Macro tab
    can show a regional read. Returns regime='insufficient_data' (score=null)
    when the regional FRED series haven't populated yet — never a misleading
    confident 'expansion'.
    """
    from app.engines.macro_regime import classify_regional_regime
    try:
        result = classify_regional_regime(region)
    except Exception as e:
        log.warning("regional_regime(%s) failed: %s", region, e)
        result = {"region": region.upper(), "regime": "insufficient_data",
                  "expansion_score": None, "active_signals": []}
    return result


def _build_interpretation(
    value: float, percentile: float, trend_90d: dict | None, unit: str, label: str,
) -> str:
    """Build a 1-line interpretation string for the detail drawer."""
    parts: list[str] = []
    if percentile >= 90:
        parts.append(f"In the top decile of its history.")
    elif percentile >= 75:
        parts.append(f"In the top quartile of its history.")
    elif percentile <= 10:
        parts.append(f"In the bottom decile of its history.")
    elif percentile <= 25:
        parts.append(f"In the bottom quartile of its history.")
    else:
        parts.append(f"Near historical median.")

    if trend_90d and trend_90d.get("direction"):
        d = trend_90d["direction"]
        if d in ("rising", "falling"):
            cp = trend_90d.get("change_pct")
            if cp is not None and abs(cp) > 5:
                parts.append(f"{d.capitalize()} ~{abs(cp):.0f}% over the last 90 days.")
            else:
                parts.append(f"{d.capitalize()} over the last 90 days.")
    return " ".join(parts)
