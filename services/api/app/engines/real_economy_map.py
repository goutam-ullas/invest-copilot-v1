"""Real-economy demand map — the deterministic backbone of the real-economy
depth program (Phase 1, 2026-06-28).

Maps each forward-demand macro_panel indicator (the `category='real_demand'`
series added in Phase 1a) to the industries it LEADS, with a sign, a
lead/lag note, and the causal mechanism. This is a hand-authored institutional
prior — NOT an LLM output — mirroring the spirit of
`macro_regime.SECTOR_ELASTICITY`. It is the substrate the deeper layers reason
over:

  • `industry_outlook` (Phase 2) injects `drivers_with_values()` into the
    per-industry synthesis packet so the LLM's demand call is anchored to
    real economic activity, not the GDP proxy alone.
  • The Lead Analyst `get_forward_demand` tool + the MACRO+INDUSTRY briefing
    block (Phase 4) render `render_demand_context()` so the analyst sees the
    live forward-demand read for a held name's industry.

Pure-Python: no DB writes, no LLM. Reads live indicator values via the
existing `macro_panel.get_trend()` / `get_signal()` helpers. Every public
helper is defensive — returns "" / [] on missing data and NEVER raises.

The map is a PRIOR the LLM may override; lead/lag and sign are conservative
by design. Wrong attribution is the main error mode — keep it tight.
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

# Read-only + deterministic, so default-on is safe. The render helper is only
# *called* from flag-gated consumers (Phase 4), so this flag is a belt-and-
# suspenders kill switch for the substrate's output, not a risk gate.
REAL_ECONOMY_MAP_ENABLED = os.getenv(
    "REAL_ECONOMY_MAP_ENABLED", "1"
).lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# The map: macro_panel indicator key → industries it drives.
#   direction: "+" (indicator up = demand tailwind) | "-" (inverse, e.g.
#              inventory-to-sales up = demand headwind)
#   lag_months: ~how far the indicator LEADS the industry's revenue (0 =
#               coincident).
#   mechanism: the causal one-liner the LLM / reader sees.
# Industries use GICS industry names (matched fuzzily — see _industry_matches).
# ---------------------------------------------------------------------------

# NOTE: industries use the FMP industry taxonomy (what `company_profiles.industry`
# + `analyst_research.industry` actually carry in prod — e.g. "Auto - Manufacturers",
# "Semiconductors", "Specialty Retail"), NOT GICS-group names. Validated against
# the live taxonomy 2026-06-28. Matching is fuzzy (substring either way) so close
# variants still resolve.
DEMAND_DRIVERS: dict[str, dict] = {
    "auto_saar": {
        "industries": ["Auto - Manufacturers", "Auto - Parts", "Auto - Dealerships"],
        "direction": "+", "lag_months": 0,
        "mechanism": "light-vehicle unit demand → OEM + parts + dealer revenue",
    },
    "housing_starts": {
        "industries": ["Residential Construction", "Construction Materials",
                       "Construction", "Home Improvement", "Engineering & Construction"],
        "direction": "+", "lag_months": 3,
        "mechanism": "starts lead materials, fixtures and appliance pull-through by ~1-2 quarters",
    },
    "building_permits": {
        "industries": ["Residential Construction", "Construction Materials"],
        "direction": "+", "lag_months": 6,
        "mechanism": "permits lead starts → forward construction-materials demand",
    },
    "core_capex_orders_yoy": {
        "industries": ["Industrial - Machinery", "Electrical Equipment & Parts",
                       "Agricultural - Machinery", "Industrial - Distribution", "Conglomerates"],
        "direction": "+", "lag_months": 6,
        "mechanism": "nondefense capex orders → industrial revenue ~2 quarters out",
    },
    "durable_new_orders_yoy": {
        "industries": ["Industrial - Machinery", "Aerospace & Defense", "Electrical Equipment & Parts"],
        "direction": "+", "lag_months": 3,
        "mechanism": "durable-goods orders → forward production schedules",
    },
    "durable_unfilled_orders": {
        "industries": ["Industrial - Machinery", "Aerospace & Defense", "Conglomerates"],
        "direction": "+", "lag_months": 0,
        "mechanism": "backlog = booked-but-unshipped demand visibility",
    },
    "capacity_util": {
        "industries": ["Chemicals", "Chemicals - Specialty", "Steel", "Aluminum",
                       "Copper", "Paper, Lumber & Forest Products", "Industrial Materials"],
        "direction": "+", "lag_months": 0,
        "mechanism": "high utilization → pricing power + capex restart; low → margin/pricing erosion",
    },
    "industrial_production_yoy": {
        "industries": ["Industrial - Machinery", "Electrical Equipment & Parts",
                       "Industrial - Distribution"],
        "direction": "+", "lag_months": 0,
        "mechanism": "goods output = downstream industrial + freight demand",
    },
    "mfg_production_yoy": {
        "industries": ["Industrial - Machinery", "Electrical Equipment & Parts", "Chemicals"],
        "direction": "+", "lag_months": 0,
        "mechanism": "manufacturing output drives industrial input demand",
    },
    "retail_inv_to_sales": {
        "industries": ["Specialty Retail", "Apparel - Retail", "Discount Stores",
                       "Luxury Goods", "Apparel - Footwear & Accessories"],
        "direction": "-", "lag_months": 0,
        "mechanism": "high inventory-to-sales → destock + discounting → gross-margin hit",
    },
    "total_inv_to_sales": {
        "industries": ["Industrial - Distribution", "Integrated Freight & Logistics",
                       "Railroads", "Trucking"],
        "direction": "-", "lag_months": 0,
        "mechanism": "whole-economy inventory overhang → goods-flow + restocking slowdown",
    },
    "cass_freight_shipments_yoy": {
        "industries": ["Railroads", "Trucking", "Integrated Freight & Logistics"],
        "direction": "+", "lag_months": 0,
        "mechanism": "shipment volume = freight revenue + real goods-demand nowcast",
    },
    "semi_production_yoy": {
        "industries": ["Semiconductors", "Computer Hardware", "Consumer Electronics",
                       "Hardware, Equipment & Parts", "Communication Equipment"],
        "direction": "+", "lag_months": 0,
        "mechanism": "fab output → semiconductor equipment + downstream electronics demand",
    },
}

# ── COST DRIVERS (Phase 7, margin composition) ──────────────────────────────
# Input-cost / wage / commodity indicators → the industries whose MARGIN they
# pressure. `direction` here is the indicator's effect on MARGIN ("-" = a rising
# reading is a margin HEADWIND; "+" = a rising reading helps margin). Indicators
# may be `real_cost` series OR existing cross_asset commodity series already in
# macro_panel (copper_monthly / iron_ore_monthly / dcoilwtico) — both resolve.
COST_DRIVERS: dict[str, dict] = {
    "ppi_metals_yoy": {
        "industries": ["Steel", "Aluminum", "Auto - Manufacturers", "Auto - Parts",
                       "Industrial - Machinery", "Electrical Equipment & Parts",
                       "Construction Materials", "Aerospace & Defense", "Conglomerates"],
        "direction": "-", "lag_months": 0,
        "mechanism": "metals input cost; rising prices compress gross margin for metal-intensive makers",
    },
    "ppi_all_commodities_yoy": {
        "industries": ["Chemicals", "Chemicals - Specialty", "Construction Materials",
                       "Paper, Lumber & Forest Products", "Industrial Materials", "Packaging & Containers"],
        "direction": "-", "lag_months": 0,
        "mechanism": "broad input-cost index; rising commodities → COGS pressure absent pricing pass-through",
    },
    "eci_comp_yoy": {
        "industries": ["Specialty Retail", "Apparel - Retail", "Discount Stores", "Restaurants",
                       "Leisure", "Healthcare Plans", "Medical Care Facilities", "Integrated Freight & Logistics"],
        "direction": "-", "lag_months": 0,
        "mechanism": "employment-cost index; wage inflation is the dominant opex headwind for labor-intensive models",
    },
    "avg_hourly_earnings_yoy": {
        "industries": ["Specialty Retail", "Apparel - Retail", "Restaurants", "Discount Stores",
                       "Trucking", "Leisure"],
        "direction": "-", "lag_months": 0,
        "mechanism": "wage growth; labor cost per unit rises → margin headwind unless productivity/price offsets",
    },
    "import_price_yoy": {
        "industries": ["Apparel - Retail", "Specialty Retail", "Consumer Electronics",
                       "Auto - Parts", "Footwear & Accessories", "Furnishings, Fixtures & Appliances"],
        "direction": "-", "lag_months": 0,
        "mechanism": "import-price index; rising landed cost on sourced goods squeezes retail/assembler gross margin",
    },
    "dcoilwtico": {
        "industries": ["Airlines", "Trucking", "Integrated Freight & Logistics", "Railroads",
                       "Chemicals", "Chemicals - Specialty"],
        "direction": "-", "lag_months": 0,
        "mechanism": "crude oil; fuel + petrochemical feedstock cost — direct margin driver for transport/chemicals",
    },
    "copper_monthly": {
        "industries": ["Electrical Equipment & Parts", "Auto - Manufacturers",
                       "Construction Materials", "Industrial - Machinery"],
        "direction": "-", "lag_months": 0,
        "mechanism": "copper; wiring/motor/construction input cost",
    },
    "iron_ore_monthly": {
        "industries": ["Steel"],
        "direction": "-", "lag_months": 0,
        "mechanism": "iron ore; primary steelmaking input — spread vs steel price drives steel margin",
    },
}


# Sector → representative FMP industries (only those in DEMAND_DRIVERS). Lets
# `drivers_for_sector` work when the specific industry isn't mapped.
SECTOR_TO_INDUSTRIES: dict[str, list[str]] = {
    "Consumer Discretionary": ["Auto - Manufacturers", "Auto - Parts", "Specialty Retail",
                               "Apparel - Retail", "Discount Stores", "Luxury Goods",
                               "Residential Construction", "Home Improvement"],
    "Consumer Cyclical": ["Auto - Manufacturers", "Auto - Parts", "Specialty Retail",
                          "Apparel - Retail", "Residential Construction", "Home Improvement"],
    "Industrials": ["Industrial - Machinery", "Electrical Equipment & Parts", "Conglomerates",
                    "Aerospace & Defense", "Railroads", "Trucking",
                    "Integrated Freight & Logistics", "Industrial - Distribution",
                    "Engineering & Construction"],
    "Materials": ["Chemicals", "Chemicals - Specialty", "Steel", "Aluminum", "Copper",
                  "Construction Materials", "Paper, Lumber & Forest Products", "Industrial Materials"],
    "Basic Materials": ["Chemicals", "Steel", "Aluminum", "Copper", "Construction Materials"],
    "Information Technology": ["Semiconductors", "Computer Hardware", "Consumer Electronics",
                              "Hardware, Equipment & Parts", "Communication Equipment"],
    "Technology": ["Semiconductors", "Computer Hardware", "Consumer Electronics",
                   "Hardware, Equipment & Parts", "Communication Equipment"],
}


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _norm(s: str | None) -> str:
    return (s or "").strip().lower()


def _industry_matches(query: str, target: str) -> bool:
    """Fuzzy GICS match: case-insensitive, substring either direction.
    'Automobiles' matches 'Automobiles & Components', 'Auto Manufacturers', etc."""
    q, t = _norm(query), _norm(target)
    if not q or not t:
        return False
    return q == t or q in t or t in q


def drivers_for_industry(industry: str | None) -> list[dict]:
    """Reverse lookup: the forward-demand drivers that lead `industry`.
    Returns [{indicator, direction, lag_months, mechanism}]. [] when no map."""
    if not industry:
        return []
    out: list[dict] = []
    for indicator, spec in DEMAND_DRIVERS.items():
        if any(_industry_matches(industry, ind) for ind in spec["industries"]):
            out.append({
                "indicator": indicator,
                "direction": spec["direction"],
                "lag_months": spec["lag_months"],
                "mechanism": spec["mechanism"],
            })
    return out


def drivers_for_sector(sector: str | None) -> list[dict]:
    """Union of drivers across a GICS sector's representative industries.
    De-duplicated by indicator. [] when the sector isn't mapped."""
    if not sector:
        return []
    industries = SECTOR_TO_INDUSTRIES.get(sector.strip(), [])
    seen: set[str] = set()
    out: list[dict] = []
    for ind in industries:
        for d in drivers_for_industry(ind):
            if d["indicator"] not in seen:
                seen.add(d["indicator"])
                out.append(d)
    return out


def drivers_with_values(industry: str | None, conn=None) -> list[dict]:
    """`drivers_for_industry` enriched with each driver's LIVE value + 90d
    trend from macro_panel. Drivers with no panel data are dropped. Each item:
    {indicator, direction, lag_months, mechanism, value, change_pct, trend}.
    NEVER raises — returns [] on any failure."""
    try:
        from . import macro_panel
    except Exception:
        return []
    out: list[dict] = []
    for d in drivers_for_industry(industry):
        try:
            tr = macro_panel.get_trend(d["indicator"], conn=conn)
        except Exception:
            tr = None
        val = tr.get("value") if tr else None
        # Fallback: get_trend needs ≥2 rows; when a real_demand series has only
        # one reading yet (fresh substrate), fall back to the latest spot value
        # so the indicator is still usable — the 90d trend is a bonus, not a gate.
        if val is None:
            try:
                val = macro_panel.get_signal(d["indicator"], conn=conn)
            except Exception:
                val = None
        if val is None:
            continue
        out.append({
            **d,
            "value": val,
            "change_pct": (tr or {}).get("change_pct"),
            "trend": (tr or {}).get("direction"),
        })
    return out


def cost_drivers_for_industry(industry: str | None) -> list[dict]:
    """Reverse lookup: the input-cost drivers that pressure `industry`'s margin
    (Phase 7). Returns [{indicator, direction, lag_months, mechanism}]. [] when
    no map. `direction` is the indicator's effect on MARGIN ('-' = headwind)."""
    if not industry:
        return []
    out: list[dict] = []
    for indicator, spec in COST_DRIVERS.items():
        if any(_industry_matches(industry, ind) for ind in spec["industries"]):
            out.append({
                "indicator": indicator,
                "direction": spec["direction"],
                "lag_months": spec["lag_months"],
                "mechanism": spec["mechanism"],
            })
    return out


def cost_drivers_with_values(industry: str | None, conn=None) -> list[dict]:
    """`cost_drivers_for_industry` enriched with each driver's LIVE value + 90d
    trend from macro_panel (same get_trend → get_signal fallback as demand).
    Drivers with no panel data are dropped. NEVER raises — returns [] on fail."""
    try:
        from . import macro_panel
    except Exception:
        return []
    out: list[dict] = []
    for d in cost_drivers_for_industry(industry):
        try:
            tr = macro_panel.get_trend(d["indicator"], conn=conn)
        except Exception:
            tr = None
        val = tr.get("value") if tr else None
        if val is None:
            try:
                val = macro_panel.get_signal(d["indicator"], conn=conn)
            except Exception:
                val = None
        if val is None:
            continue
        out.append({
            **d,
            "value": val,
            "change_pct": (tr or {}).get("change_pct"),
            "trend": (tr or {}).get("direction"),
        })
    return out


def render_demand_context(industry: str | None, sector: str | None = None, conn=None) -> str:
    """Deterministic forward-demand block for a held name's industry: each
    driving indicator's live value + direction + lead/lag + mechanism. Returns
    "" when disabled, when no driver maps, or when no live values exist. NEVER
    raises. This is what the LA briefing + the get_forward_demand tool render."""
    if not REAL_ECONOMY_MAP_ENABLED:
        return ""
    try:
        drivers = drivers_with_values(industry, conn=conn)
        # Fall back to sector-level drivers when the specific industry has none.
        if not drivers and sector:
            sector_drivers = drivers_for_sector(sector)
            if sector_drivers:
                from . import macro_panel
                for d in sector_drivers:
                    try:
                        tr = macro_panel.get_trend(d["indicator"], conn=conn)
                    except Exception:
                        tr = None
                    if tr and tr.get("value") is not None:
                        drivers.append({**d, "value": tr.get("value"),
                                        "change_pct": tr.get("change_pct"),
                                        "trend": tr.get("direction")})
        if not drivers:
            return ""
        label = industry or sector or "this industry"
        lines = [f"FORWARD-DEMAND SUBSTRATE (real-economy indicators leading {label} — a PRIOR; weigh against the company's own read):"]
        for d in drivers:
            try:
                val = float(d["value"])
                val_s = f"{val:.1f}"
            except (TypeError, ValueError):
                val_s = str(d.get("value"))
            chg = d.get("change_pct")
            chg_s = ""
            if chg is not None:
                try:
                    chg_s = f", {float(chg):+.1f}% 90d"
                except (TypeError, ValueError):
                    chg_s = ""
            lag = d.get("lag_months", 0)
            lag_s = "coincident" if not lag else f"~{lag}mo lead"
            lines.append(
                f"- {d['indicator']}: {val_s} ({d.get('trend', 'flat')}{chg_s}) "
                f"[{d['direction']} {lag_s}] — {d['mechanism']}"
            )
        return "\n".join(lines)
    except Exception as e:  # pragma: no cover - defensive
        log.debug("render_demand_context(%s) failed: %s", industry, e)
        return ""
