# app/evals/demand_supply_signals.py
"""P2 — industry DEMAND-SUPPLY cycle signal (deterministic, PIT, zero LLM).

Layer B of the structured real-economy engine. Each physical-economy industry has
leading DEMAND drivers (auto SAAR, housing starts, capex/durable orders, capacity
utilization, IP, freight, semi output, inv-to-sales) and input-COST drivers (PPI
metals/commodities, ECI/wages, import prices, oil, copper, iron ore) — all hard
government/market series with deep FRED history. `real_economy_map` already hand-
authors which drivers lead which industries + the sign of each. Here we:

  1. backfill the driver FRED series DEEP (keyless CSV) into macro_fred_series;
  2. for each driver, compute its PIT year-over-year reading as-of an anchor and
     z-score it vs the driver's OWN trailing history (is it unusually strong/weak?);
  3. aggregate to a per-INDUSTRY net score = demand momentum + cost-margin effect
     (directions from real_economy_map), and project to each NAME via its
     company_profiles.industry (fuzzy-matched by real_economy_map).

The sign is known a priori (rising demand / easing costs = bullish), so — unlike
the macro-factor layer — B needs NO fitted model. Covered names (cyclicals/
industrials/materials/semis/consumer) get the tilt; others are neutral (0).
Deterministic. PIT. No LLM.
"""
from __future__ import annotations

import logging
import math
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..engines import real_economy_map as rem
from ..engines.expectations import common
from . import factor_panel as fpanel

log = logging.getLogger(__name__)

# driver_key -> FRED series id (raw level; we compute YoY ourselves for uniformity).
# Mirrors macro_panel.INDICATORS (real_demand / real_cost + two cross-asset commodities).
DRIVER_FRED: dict[str, str] = {
    # demand
    "capacity_util": "TCU", "industrial_production_yoy": "INDPRO",
    "mfg_production_yoy": "IPMAN", "durable_new_orders_yoy": "DGORDER",
    "core_capex_orders_yoy": "NEWORDER", "durable_unfilled_orders": "AMDMUO",
    "housing_starts": "HOUST", "building_permits": "PERMIT", "auto_saar": "TOTALSA",
    "retail_inv_to_sales": "RETAILIRSA", "total_inv_to_sales": "ISRATIO",
    "cass_freight_shipments_yoy": "FRGSHPUSM649NCIS", "semi_production_yoy": "IPG3344S",
    # cost
    "ppi_all_commodities_yoy": "PPIACO", "ppi_metals_yoy": "WPU10",
    "eci_comp_yoy": "ECIALLCIV", "avg_hourly_earnings_yoy": "CES0500000003",
    "import_price_yoy": "IR", "dcoilwtico": "DCOILWTICO",
    "copper_monthly": "PCOPPUSDM", "iron_ore_monthly": "PIORECRUSDM",
}


def _direction(driver_key: str) -> int:
    spec = rem.DEMAND_DRIVERS.get(driver_key) or rem.COST_DRIVERS.get(driver_key) or {}
    return -1 if spec.get("direction") == "-" else 1


# --------------------------------------------------------------------------- #
# Backfill (idempotent, additive) — reuse factor_panel's keyless CSV fetch      #
# --------------------------------------------------------------------------- #
def ensure_driver_panel(conn, *, region: str = "us", refresh: bool = False) -> dict[str, Any]:
    written: dict[str, int] = {}
    for sid in set(DRIVER_FRED.values()):
        try:
            have = conn.execute(text(
                "SELECT count(*) FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                {"s": sid, "r": region}).scalar() or 0
            if have and not refresh:
                written[sid] = 0
                continue
            obs = fpanel._fetch_csv(sid)
            if not obs:
                written[sid] = 0
                continue
            params = [{"rid": uuid.uuid4().hex, "r": region, "s": sid, "d": d, "v": v,
                       "src": f"fred_csv:{sid}"} for d, v in obs]
            with conn.begin_nested():
                conn.execute(text("DELETE FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                             {"s": sid, "r": region})
                conn.execute(text("""
                    INSERT INTO macro_fred_series
                      (row_id, region, series_id, date, value, source_ref, created_at, updated_at)
                    VALUES (:rid, :r, :s, :d, :v, :src, now(), now())
                """), params)
            written[sid] = len(obs)
        except Exception as e:
            log.warning("driver backfill %s failed: %s", sid, e)
            written[sid] = -1
    return {"ok": True, "written": written}


# --------------------------------------------------------------------------- #
# PIT driver readings                                                          #
# --------------------------------------------------------------------------- #
def load_driver_cache(conn, region: str = "us") -> dict[str, list[tuple[Any, float]]]:
    return {k: fpanel.load_series(conn, sid, region) for k, sid in DRIVER_FRED.items()}


def _asof(series, dates, vals, t) -> float | None:
    import bisect
    i = bisect.bisect_right(dates, t) - 1
    return vals[i] if i >= 0 else None


def _yoy_reading(series, as_of) -> float | None:
    """Year-over-year % change of the raw series as-of anchor (PIT)."""
    if not series:
        return None
    dates = [d for d, _ in series]
    vals = [v for _, v in series]
    v1 = _asof(series, dates, vals, as_of)
    v0 = _asof(series, dates, vals, as_of - timedelta(days=365))
    if v1 is None or v0 is None or v0 == 0:
        return None
    return v1 / v0 - 1.0 if v0 > 0 else (v1 - v0)


def _hist_z(series, as_of, lookback_years: int = 10) -> float | None:
    """z-score of the current YoY reading vs the driver's own trailing YoY history."""
    cur = _yoy_reading(series, as_of)
    if cur is None:
        return None
    hist = []
    for m in range(3, lookback_years * 12):        # monthly grid, skip most recent 3m (revisions)
        t = as_of - timedelta(days=30 * m)
        r = _yoy_reading(series, t)
        if r is not None and math.isfinite(r):
            hist.append(r)
    if len(hist) < 24:
        return None
    mu = sum(hist) / len(hist)
    sd = math.sqrt(sum((x - mu) ** 2 for x in hist) / len(hist)) or 1.0
    z = (cur - mu) / sd
    return max(-3.0, min(3.0, z))                  # clip tails


def industry_net_scores(driver_cache, as_of) -> dict[str, float]:
    """{driver_key: signed hist-z} at as_of — the shared driver readings."""
    out: dict[str, float] = {}
    for k, series in driver_cache.items():
        z = _hist_z(series, as_of)
        if z is not None:
            out[k] = _direction(k) * z             # sign so + is always bullish for the industry
    return out


def name_signal(driver_scores: dict[str, float], industry: str | None) -> float | None:
    """Net demand-supply score for a name's industry (mean of its matched drivers)."""
    if not industry:
        return None
    dem = [driver_scores[s["indicator"]] for s in rem.drivers_for_industry(industry)
           if s.get("indicator") in driver_scores]
    cost = [driver_scores[s["indicator"]] for s in rem.cost_drivers_for_industry(industry)
            if s.get("indicator") in driver_scores]
    if not dem and not cost:
        return None
    dem_score = sum(dem) / len(dem) if dem else 0.0
    cost_score = sum(cost) / len(cost) if cost else 0.0
    return dem_score + cost_score                  # both already "+ = bullish"


def feature_map(conn, *, symbols: list[str], anchors: list[str],
                name_industry: dict[str, str], driver_cache=None, region: str = "us"
                ) -> dict[tuple[str, str], float]:
    """{(symbol, anchor): raw demand-supply score} — None-covered names omitted."""
    if driver_cache is None:
        driver_cache = load_driver_cache(conn, region)
    out: dict[tuple[str, str], float] = {}
    for anc in anchors:
        a = common._to_dt(anc)
        if a is None:
            continue
        dscores = industry_net_scores(driver_cache, a)
        for sym in symbols:
            v = name_signal(dscores, name_industry.get(sym.upper()))
            if v is not None and math.isfinite(v):
                out[(sym.upper(), anc)] = v
    return out
