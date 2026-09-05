"""The archetype library (Seam A's vocabulary).

Each archetype is a driver SKELETON plus the arithmetic that turns driver paths
into the two inputs the DCF already consumes (`growth_path`, `margin_path`).
Seam A adapts a skeleton to a company -- names the drivers, assigns them to
the company's segments -- it does not invent the arithmetic.

Seeded from two things that already existed: the 16 valuation frameworks in
`analyst_tools.FRAMEWORK_MAP` (which tell us HOW a business is valued) and the
12 industry KPI sets in `expectations.value_chain_taxonomy.INDUSTRY_PROFILES`
(which tell us WHAT its analysts watch). The general fallback is equivalent
to today's model, so a company without an authored structure loses nothing.

Every driver value is a FRACTION per forecast year (0.12 = 12%), except `pp`
drivers, which are percentage-point changes (0.01 = +1pp).
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Skeletons. `kind` is what the driver is: volume | price | mix | cost | rate |
# growth. `unit`: pct (a growth rate) | ratio (a level, e.g. margin) | pp.
# ---------------------------------------------------------------------------
ARCHETYPES: dict[str, dict[str, Any]] = {
    "general_total": {
        "label": "Revenue growth x operating margin (today's model)",
        "segment_drivers": [
            {"id": "revenue_growth", "label": "Revenue growth", "unit": "pct", "kind": "growth",
             "history_source": "xbrl"},
        ],
        "segment_growth_expr": "revenue_growth",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["general"],
    },
    "general_segments": {
        "label": "Segment growth x operating margin",
        "segment_drivers": [
            {"id": "growth", "label": "Segment revenue growth", "unit": "pct", "kind": "growth",
             "history_source": "company_segments"},
        ],
        "segment_growth_expr": "growth",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["general"],
    },
    "volume_price": {
        "label": "Units x price",
        "segment_drivers": [
            {"id": "units_growth", "label": "Unit volume growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "asp_growth", "label": "Average selling price growth", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + units_growth) * (1 + asp_growth) - 1",
        "margin_drivers": [
            {"id": "gross_margin", "label": "Gross margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"},
            {"id": "opex_ratio", "label": "Operating expenses / revenue", "unit": "ratio", "kind": "cost",
             "history_source": "xbrl"},
        ],
        "margin_expr": "gross_margin - opex_ratio",
        "frameworks": ["consumer_staple", "healthcare_devices", "general"],
        "kpis": ["hyperscaler_capex", "wafer_starts", "volume_mix", "price_mix", "gross_margin"],
    },
    "customers_arpu": {
        "label": "Customers x ARPU",
        "segment_drivers": [
            {"id": "customer_growth", "label": "Customer / seat growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "arpu_growth", "label": "Revenue per customer growth", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + customer_growth) * (1 + arpu_growth) - 1",
        "margin_drivers": [
            {"id": "gross_margin", "label": "Gross margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"},
            {"id": "opex_ratio", "label": "Operating expenses / revenue", "unit": "ratio", "kind": "cost",
             "history_source": "xbrl"},
        ],
        "margin_expr": "gross_margin - opex_ratio",
        "frameworks": ["saas", "fintech"],
        "kpis": ["net_retention", "billings_growth", "rpo_growth", "seat_expansion", "cloud_gross_margin"],
    },
    "marketplace": {
        "label": "GMV x take rate",
        "segment_drivers": [
            {"id": "gmv_growth", "label": "Gross merchandise volume growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "take_rate_change", "label": "Take-rate change", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + gmv_growth) * (1 + take_rate_change) - 1",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["marketplace"],
        "kpis": ["ad_load", "cpm", "engagement", "take_rate", "content_spend"],
    },
    "stores_productivity": {
        "label": "Stores x sales per store",
        "segment_drivers": [
            {"id": "store_growth", "label": "Store / footprint growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "sales_per_store_growth", "label": "Sales per store growth", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + store_growth) * (1 + sales_per_store_growth) - 1",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["consumer_discretionary"],
        "kpis": ["same_store_sales", "ticket", "traffic", "promo_intensity", "consumer_credit"],
    },
    "balance_sheet_spread": {
        "label": "Earning assets x spread",
        "segment_drivers": [
            {"id": "earning_asset_growth", "label": "Earning-asset growth", "unit": "pct", "kind": "volume",
             "history_source": "xbrl"},
            {"id": "nim_change", "label": "Net interest margin change", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + earning_asset_growth) * (1 + nim_change) - 1",
        "margin_drivers": [
            {"id": "efficiency_ratio", "label": "Efficiency ratio (cost / income)", "unit": "ratio", "kind": "cost",
             "history_source": "xbrl"},
            {"id": "provision_rate", "label": "Provisions / income", "unit": "ratio", "kind": "cost",
             "history_source": "xbrl"},
        ],
        "margin_expr": "1 - efficiency_ratio - provision_rate",
        "frameworks": ["bank", "insurance"],
        "kpis": ["nim", "efficiency_ratio", "cet1_ratio", "npl_ratio", "roe"],
    },
    "pharma_products": {
        "label": "Products x price, less patent erosion",
        "segment_drivers": [
            {"id": "volume_growth", "label": "Volume growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "price_mix", "label": "Price / mix", "unit": "pct", "kind": "price", "history_source": "transcript"},
            {"id": "patent_erosion", "label": "Loss-of-exclusivity erosion", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + volume_growth) * (1 + price_mix) - 1 - patent_erosion",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["healthcare_pharma", "biotech"],
        "kpis": ["pipeline_events", "volume_growth", "price_mix", "patent_expiry", "trial_readouts"],
    },
    "industrial_orders": {
        "label": "Orders x pricing",
        "segment_drivers": [
            {"id": "order_growth", "label": "Order / volume growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "pricing", "label": "Realised pricing", "unit": "pct", "kind": "price", "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + order_growth) * (1 + pricing) - 1",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["industrial"],
        "kpis": ["book_to_bill", "backlog", "utilization", "freight_rates", "order_growth"],
    },
    "reit_space": {
        "label": "Space x rent x occupancy",
        "segment_drivers": [
            {"id": "space_growth", "label": "Leasable space growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "rent_growth", "label": "Rent per unit growth", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
            {"id": "occupancy_change", "label": "Occupancy change", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + space_growth) * (1 + rent_growth) * (1 + occupancy_change) - 1",
        "margin_drivers": [
            {"id": "operating_margin", "label": "NOI margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["reit"],
        "kpis": ["ffo_per_share", "occupancy", "same_store_noi_growth", "cap_rate"],
    },
    "utility_rate_base": {
        "label": "Rate base x allowed return",
        "segment_drivers": [
            {"id": "rate_base_growth", "label": "Rate-base growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "allowed_return_change", "label": "Allowed-return change", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + rate_base_growth) * (1 + allowed_return_change) - 1",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["utility"],
        "kpis": ["load_growth", "rate_base_growth", "allowed_roe", "fuel_cost", "debt_cost"],
    },
    "commodity_volume_price": {
        "label": "Production x realised price",
        "segment_drivers": [
            {"id": "production_growth", "label": "Production growth", "unit": "pct", "kind": "volume",
             "history_source": "transcript"},
            {"id": "realised_price_change", "label": "Realised price change", "unit": "pct", "kind": "price",
             "history_source": "transcript"},
        ],
        "segment_growth_expr": "(1 + production_growth) * (1 + realised_price_change) - 1",
        "margin_drivers": [
            {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
             "history_source": "xbrl"},
        ],
        "margin_expr": "operating_margin",
        "frameworks": ["energy", "mining"],
        "kpis": ["oil_price", "gas_price", "production_growth", "realized_margin", "capex_discipline"],
    },
}

FRAMEWORK_TO_ARCHETYPE: dict[str, str] = {
    fw: aid for aid, a in ARCHETYPES.items() for fw in a.get("frameworks", [])
    if aid not in ("general_total", "general_segments")
}
FRAMEWORK_TO_ARCHETYPE.setdefault("general", "general_segments")


def archetype(aid: str) -> dict[str, Any] | None:
    return ARCHETYPES.get(aid)


def archetype_for_framework(framework: str | None) -> str:
    return FRAMEWORK_TO_ARCHETYPE.get(str(framework or "general"), "general_segments")


def library_text() -> str:
    """The library as the authoring prompt sees it: ids, skeleton, arithmetic."""
    lines = []
    for aid, a in ARCHETYPES.items():
        if aid == "general_total":
            continue
        sd = ", ".join(f"{d['id']} ({d['unit']}, {d['kind']})" for d in a["segment_drivers"])
        md = ", ".join(f"{d['id']} ({d['unit']})" for d in a["margin_drivers"])
        lines.append(f"- {aid}: {a['label']}\n    per-segment drivers: {sd}\n"
                     f"    segment growth = {a['segment_growth_expr']}\n"
                     f"    margin drivers: {md}\n    margin = {a['margin_expr']}")
    return "\n".join(lines)


def framework_and_kpis(sector: str | None, industry: str | None) -> tuple[str, list[str]]:
    """What the two existing libraries say about this company: the valuation
    framework by sector and the KPI set by industry. Best-effort, never raises."""
    fw = "general"
    try:
        from ..analyst_tools import _SECTOR_TO_ARCHETYPE  # type: ignore
        s = str(sector or "").lower()
        for k, v in _SECTOR_TO_ARCHETYPE.items():
            if k in s:
                fw = v
                break
    except Exception:
        pass
    kpis: list[str] = []
    try:
        from ..expectations.value_chain_taxonomy import profile_for_industry
        kpis = list(profile_for_industry(industry).get("kpis") or [])
    except Exception:
        pass
    return fw, kpis
