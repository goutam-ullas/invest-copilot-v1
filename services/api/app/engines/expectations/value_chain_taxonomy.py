# app/engines/expectations/value_chain_taxonomy.py
"""Curated value-chain taxonomy for the shared research substrate.

This is deterministic scaffolding for the V3 shared substrate. It gives segment
maps a stable industry vocabulary, value-chain role, macro channel exposures,
KPIs, and typical value-capture logic before any LLM-written brief is attached.
"""
from __future__ import annotations

import re
from typing import Any

from . import sector_taxonomy


CHANNELS = (
    "duration",
    "inflation_beneficiary",
    "consumer_discretionary",
    "capex_cycle",
    "credit_sensitivity",
    "fx_sensitivity",
    "regulatory_sensitivity",
)

DEFAULT_EXPOSURE = {
    "duration": 0.25,
    "inflation_beneficiary": 0.0,
    "consumer_discretionary": 0.25,
    "capex_cycle": 0.25,
    "credit_sensitivity": 0.25,
    "fx_sensitivity": 0.25,
    "regulatory_sensitivity": 0.25,
}


INDUSTRY_PROFILES: dict[str, dict[str, Any]] = {
    "Semiconductors": {
        "sector": "Information Technology",
        "value_chain": ["eda_ip", "fabless_design", "foundry", "memory", "equipment", "oem_cloud"],
        "kpis": ["hyperscaler_capex", "wafer_starts", "hbm_supply", "gross_margin", "inventory_days"],
        "exposure": {
            "duration": 0.85, "inflation_beneficiary": 0.05,
            "consumer_discretionary": 0.20, "capex_cycle": 0.95,
            "credit_sensitivity": 0.35, "fx_sensitivity": 0.55,
            "regulatory_sensitivity": 0.65,
        },
        "value_capture": "Design leaders and scarce equipment/IP suppliers capture most upside during compute capex shocks; foundry/memory constraints decide margin durability.",
        "falsifiers": ["hyperscaler capex cuts", "inventory correction", "export-control tightening"],
    },
    "Software & Cloud Infrastructure": {
        "sector": "Information Technology",
        "value_chain": ["cloud_infra", "platform", "application", "security", "data"],
        "kpis": ["net_retention", "billings_growth", "rpo_growth", "seat_expansion", "cloud_gross_margin"],
        "exposure": {
            "duration": 0.90, "inflation_beneficiary": 0.0,
            "consumer_discretionary": 0.15, "capex_cycle": 0.45,
            "credit_sensitivity": 0.45, "fx_sensitivity": 0.45,
            "regulatory_sensitivity": 0.25,
        },
        "value_capture": "Mission-critical platforms with usage expansion and low churn hold pricing power; discretionary seat growth is vulnerable when budgets tighten.",
        "falsifiers": ["billings deceleration", "cloud optimization pressure", "sales-cycle elongation"],
    },
    "Digital Platforms & Media": {
        "sector": "Communication Services",
        "value_chain": ["content", "audience_platform", "ad_auction", "commerce", "distribution"],
        "kpis": ["ad_load", "cpm", "engagement", "take_rate", "content_spend"],
        "exposure": {
            "duration": 0.70, "inflation_beneficiary": 0.0,
            "consumer_discretionary": 0.65, "capex_cycle": 0.35,
            "credit_sensitivity": 0.25, "fx_sensitivity": 0.45,
            "regulatory_sensitivity": 0.75,
        },
        "value_capture": "Scaled audience platforms capture value when ad demand and engagement rise; content-heavy models face higher reinvestment drag.",
        "falsifiers": ["ad recession", "engagement shift", "privacy or antitrust action"],
    },
    "Energy": {
        "sector": "Energy",
        "value_chain": ["upstream", "midstream", "refining", "marketing", "oilfield_services"],
        "kpis": ["oil_price", "gas_price", "production_growth", "realized_margin", "capex_discipline"],
        "exposure": {
            "duration": 0.05, "inflation_beneficiary": 0.95,
            "consumer_discretionary": 0.05, "capex_cycle": 0.70,
            "credit_sensitivity": 0.35, "fx_sensitivity": 0.35,
            "regulatory_sensitivity": 0.55,
        },
        "value_capture": "Resource owners and disciplined refiners benefit from inflation/commodity shocks; services lag until producer capex follows.",
        "falsifiers": ["commodity price rollover", "supply surge", "policy windfall tax"],
    },
    "Materials": {
        "sector": "Materials",
        "value_chain": ["mining", "chemicals", "processing", "packaging", "distribution"],
        "kpis": ["commodity_price", "spread_margin", "utilization", "input_cost", "china_demand"],
        "exposure": {
            "duration": 0.15, "inflation_beneficiary": 0.70,
            "consumer_discretionary": 0.20, "capex_cycle": 0.75,
            "credit_sensitivity": 0.45, "fx_sensitivity": 0.55,
            "regulatory_sensitivity": 0.45,
        },
        "value_capture": "Low-cost resource owners benefit when pricing exceeds input inflation; converters lose when pass-through lags.",
        "falsifiers": ["spread compression", "construction slowdown", "inventory destocking"],
    },
    "Consumer Discretionary": {
        "sector": "Consumer Discretionary",
        "value_chain": ["brand", "retail", "marketplace", "travel", "restaurant"],
        "kpis": ["same_store_sales", "ticket", "traffic", "promo_intensity", "consumer_credit"],
        "exposure": {
            "duration": 0.35, "inflation_beneficiary": 0.0,
            "consumer_discretionary": 0.90, "capex_cycle": 0.25,
            "credit_sensitivity": 0.60, "fx_sensitivity": 0.25,
            "regulatory_sensitivity": 0.20,
        },
        "value_capture": "Strong brands and marketplaces retain value when traffic holds; retailers with weak differentiation surrender margin to promotions.",
        "falsifiers": ["traffic decline", "promo spike", "delinquency rise"],
    },
    "Consumer Staples": {
        "sector": "Consumer Staples",
        "value_chain": ["brand", "manufacturing", "retail_distribution", "foodservice"],
        "kpis": ["organic_growth", "volume_mix", "gross_margin", "input_cost", "shelf_share"],
        "exposure": {
            "duration": 0.15, "inflation_beneficiary": 0.25,
            "consumer_discretionary": 0.05, "capex_cycle": 0.10,
            "credit_sensitivity": 0.10, "fx_sensitivity": 0.35,
            "regulatory_sensitivity": 0.20,
        },
        "value_capture": "Scaled brands with pricing power protect margins; weak volume after price hikes signals exhaustion.",
        "falsifiers": ["volume elasticity", "private-label share gains", "input-cost squeeze"],
    },
    "Health Care Products": {
        "sector": "Health Care",
        "value_chain": ["r_and_d", "drug_owner", "device", "diagnostics", "distribution"],
        "kpis": ["pipeline_events", "volume_growth", "price_mix", "patent_expiry", "trial_readouts"],
        "exposure": {
            "duration": 0.25, "inflation_beneficiary": 0.10,
            "consumer_discretionary": 0.05, "capex_cycle": 0.10,
            "credit_sensitivity": 0.15, "fx_sensitivity": 0.35,
            "regulatory_sensitivity": 0.70,
        },
        "value_capture": "IP owners capture value when clinical differentiation and reimbursement hold; patent cliffs and pricing reform dominate downside.",
        "falsifiers": ["trial failure", "pricing pressure", "patent cliff acceleration"],
    },
    "Managed Care": {
        "sector": "Health Care",
        "value_chain": ["payer", "pbm", "provider_network", "government_programs"],
        "kpis": ["medical_loss_ratio", "membership", "rate_updates", "utilization", "stars_ratings"],
        "exposure": {
            "duration": 0.15, "inflation_beneficiary": 0.10,
            "consumer_discretionary": 0.05, "capex_cycle": 0.05,
            "credit_sensitivity": 0.10, "fx_sensitivity": 0.05,
            "regulatory_sensitivity": 0.90,
        },
        "value_capture": "Payers capture value through spread between premiums and utilization; policy and MLR surprises dominate.",
        "falsifiers": ["utilization spike", "rate pressure", "regulatory clampdown"],
    },
    "Industrials": {
        "sector": "Industrials",
        "value_chain": ["equipment", "aerospace", "defense", "logistics", "automation"],
        "kpis": ["book_to_bill", "backlog", "utilization", "freight_rates", "order_growth"],
        "exposure": {
            "duration": 0.30, "inflation_beneficiary": 0.15,
            "consumer_discretionary": 0.20, "capex_cycle": 0.80,
            "credit_sensitivity": 0.45, "fx_sensitivity": 0.35,
            "regulatory_sensitivity": 0.35,
        },
        "value_capture": "Equipment and automation suppliers capture value when capex/backlog holds; logistics is more spot-cycle exposed.",
        "falsifiers": ["order contraction", "backlog burn", "freight recession"],
    },
    "Utilities": {
        "sector": "Utilities",
        "value_chain": ["generation", "transmission", "distribution", "regulated_rate_base"],
        "kpis": ["load_growth", "rate_base_growth", "allowed_roe", "fuel_cost", "debt_cost"],
        "exposure": {
            "duration": 0.55, "inflation_beneficiary": 0.15,
            "consumer_discretionary": 0.05, "capex_cycle": 0.35,
            "credit_sensitivity": 0.75, "fx_sensitivity": 0.05,
            "regulatory_sensitivity": 0.85,
        },
        "value_capture": "Regulated utilities capture value through rate-base growth; higher debt costs and allowed-ROE decisions drive valuation risk.",
        "falsifiers": ["rate-case disappointment", "debt-cost spike", "load-growth miss"],
    },
}


SEGMENT_PATTERNS: list[tuple[re.Pattern[str], str, str, float]] = [
    (re.compile(r"\b(gpu|semiconductor|chip|memory|foundry|wafer|compute)\b", re.I), "Semiconductors", "producer", 0.86),
    (re.compile(r"\b(cloud|software|subscription|saas|security|database|infrastructure)\b", re.I), "Software & Cloud Infrastructure", "platform", 0.84),
    (re.compile(r"\b(advertis|search|commerce|marketplace|streaming|media|content)\b", re.I), "Digital Platforms & Media", "platform", 0.80),
    (re.compile(r"\b(oil|gas|energy|upstream|downstream|refining|petroleum|lng)\b", re.I), "Energy", "producer", 0.86),
    (re.compile(r"\b(copper|mining|materials|chemical|commodity|gold|industrial gas)\b", re.I), "Materials", "producer", 0.78),
    (re.compile(r"\b(retail|restaurant|stores|consumer|apparel|travel|hotel|booking|auto|vehicle)\b", re.I), "Consumer Discretionary", "seller", 0.78),
    (re.compile(r"\b(beverage|food|household|tobacco|grocery|snack)\b", re.I), "Consumer Staples", "seller", 0.82),
    (re.compile(r"\b(pharma|drug|medical|device|diagnostic|biotech|therapeutic)\b", re.I), "Health Care Products", "producer", 0.82),
    (re.compile(r"\b(insurance|benefits|managed care|pbm|medicare|medicaid)\b", re.I), "Managed Care", "payer", 0.85),
    (re.compile(r"\b(industrial|equipment|machinery|aerospace|defense|rail|logistics|freight|construction|automation)\b", re.I), "Industrials", "supplier", 0.78),
    (re.compile(r"\b(utility|utilities|electric|generation|transmission|regulated)\b", re.I), "Utilities", "regulated_asset_owner", 0.80),
]


SECTOR_FALLBACK_INDUSTRY = {
    "Information Technology": "Software & Cloud Infrastructure",
    "Communication Services": "Digital Platforms & Media",
    "Consumer Discretionary": "Consumer Discretionary",
    "Consumer Staples": "Consumer Staples",
    "Energy": "Energy",
    "Health Care": "Health Care Products",
    "Industrials": "Industrials",
    "Materials": "Materials",
    "Utilities": "Utilities",
}


def clean_exposure(exposure: dict[str, Any] | None) -> dict[str, float]:
    base = dict(DEFAULT_EXPOSURE)
    for k, v in (exposure or {}).items():
        if k not in base:
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            continue
        base[k] = max(0.0, min(1.0, x))
    return base


def profile_for_industry(industry: str | None) -> dict[str, Any]:
    key = str(industry or "").strip()
    prof = INDUSTRY_PROFILES.get(key)
    if prof:
        return {"industry": key, **prof, "exposure": clean_exposure(prof.get("exposure"))}
    sector = sector_taxonomy.normalize_sector(key)
    fallback = SECTOR_FALLBACK_INDUSTRY.get(sector, "Software & Cloud Infrastructure")
    prof = INDUSTRY_PROFILES[fallback]
    return {"industry": fallback, **prof, "exposure": clean_exposure(prof.get("exposure"))}


def map_segment(segment_name: str | None, fallback_sector: str | None = None) -> dict[str, Any]:
    name = str(segment_name or "")
    for rx, industry, role, conf in SEGMENT_PATTERNS:
        if rx.search(name):
            prof = profile_for_industry(industry)
            return {
                "industry": prof["industry"],
                "value_chain_role": role,
                "confidence": conf,
                "source": "curated_taxonomy:v1",
                "exposure": prof["exposure"],
                "profile": prof,
            }
    sector = sector_taxonomy.normalize_sector(fallback_sector)
    industry = SECTOR_FALLBACK_INDUSTRY.get(sector, sector or "Software & Cloud Infrastructure")
    prof = profile_for_industry(industry)
    return {
        "industry": prof["industry"],
        "value_chain_role": "sector_exposed",
        "confidence": 0.55 if sector else 0.35,
        "source": "curated_sector_fallback:v1",
        "exposure": prof["exposure"],
        "profile": prof,
    }


def macro_brief_from_gate(anchor: str, gate: dict[str, Any], *, region: str = "us") -> dict[str, Any]:
    g = float(gate.get("gate") or 0.0)
    state = "stress" if g >= 0.65 else ("tightening" if g >= 0.35 else "benign")
    return {
        "kind": "macro_regime_brief",
        "region": region,
        "anchor": str(anchor)[:10],
        "state": state,
        "summary": (
            "Macro pressure is concentrated in long-duration and credit-sensitive equities."
            if g >= 0.35 else
            "Macro pressure is not the dominant cross-sectional driver; industry and idiosyncratic evidence should carry more weight."
        ),
        "channel_pressure": {
            "duration": round(g, 4),
            "credit_sensitivity": round(0.85 * g, 4),
            "consumer_discretionary": round(0.55 * g, 4),
            "capex_cycle": round(0.45 * g, 4),
            "fx_sensitivity": round(0.25 * g, 4),
            "regulatory_sensitivity": 0.0,
            "inflation_beneficiary": round(-0.50 * g, 4),
        },
        "falsifiers": ["rates ease materially", "credit spreads tighten", "earnings revisions broaden"],
        "source_gate": gate,
    }


def industry_brief(industry: str, *, anchor: str, region: str = "us") -> dict[str, Any]:
    prof = profile_for_industry(industry)
    return {
        "kind": "industry_value_chain_brief",
        "region": region,
        "anchor": str(anchor)[:10],
        "industry": prof["industry"],
        "sector": prof["sector"],
        "value_chain": prof["value_chain"],
        "kpis": prof["kpis"],
        "macro_exposure": prof["exposure"],
        "value_capture": prof["value_capture"],
        "falsifiers": prof["falsifiers"],
    }
