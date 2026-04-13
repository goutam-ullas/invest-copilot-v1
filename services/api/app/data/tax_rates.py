"""
Static tax rate reference tables — auto-derive rates from user profile.

All rates are for tax year 2025/2026. Updated annually.
No external API calls — deterministic lookups only.
"""
from __future__ import annotations


# ── Income bracket simplification ─────────────────────────────────────────────
# Instead of asking users for exact income, we use 4 buckets.
# Each maps to a representative federal marginal rate + LTCG rate.

INCOME_BRACKETS = {
    "low":       {"label": "Under $50k",     "federal": 0.12, "ltcg": 0.00},
    "medium":    {"label": "$50k – $190k",   "federal": 0.22, "ltcg": 0.15},
    "high":      {"label": "$190k – $600k",  "federal": 0.32, "ltcg": 0.15},
    "very_high": {"label": "Over $600k",     "federal": 0.37, "ltcg": 0.20},
}

# NIIT (3.8%) applies above these thresholds
NIIT_RATE = 0.038
NIIT_THRESHOLDS = {
    "single": 200_000,
    "married_joint": 250_000,
    "married_separate": 125_000,
    "head_of_household": 200_000,
}

# Income bracket → rough income midpoint for NIIT check
_BRACKET_INCOME_EST = {
    "low": 35_000,
    "medium": 120_000,
    "high": 350_000,
    "very_high": 800_000,
}


# ── US state capital gains tax rates (top marginal, 2025) ─────────────────────
# Most states tax capital gains as ordinary income. Some have special rates.

US_STATE_RATES: dict[str, float] = {
    "AL": 0.050, "AK": 0.000, "AZ": 0.025, "AR": 0.044, "CA": 0.133,
    "CO": 0.044, "CT": 0.0699, "DE": 0.066, "DC": 0.1075, "FL": 0.000,
    "GA": 0.0549, "HI": 0.110, "ID": 0.058, "IL": 0.0495, "IN": 0.0305,
    "IA": 0.060, "KS": 0.057, "KY": 0.040, "LA": 0.0425, "ME": 0.0715,
    "MD": 0.0575, "MA": 0.090, "MI": 0.0425, "MN": 0.0985, "MS": 0.050,
    "MO": 0.048, "MT": 0.0675, "NE": 0.0664, "NV": 0.000, "NH": 0.000,
    "NJ": 0.1075, "NM": 0.059, "NY": 0.109, "NC": 0.045, "ND": 0.0195,
    "OH": 0.0357, "OK": 0.0475, "OR": 0.099, "PA": 0.0307, "RI": 0.0599,
    "SC": 0.065, "SD": 0.000, "TN": 0.000, "TX": 0.000, "UT": 0.0465,
    "VT": 0.0875, "VA": 0.0575, "WA": 0.070, "WV": 0.0512, "WI": 0.0765,
    "WY": 0.000,
}

# Full state name → code mapping for frontend dropdowns
US_STATES: list[dict[str, str]] = [
    {"code": "AL", "name": "Alabama"}, {"code": "AK", "name": "Alaska"},
    {"code": "AZ", "name": "Arizona"}, {"code": "AR", "name": "Arkansas"},
    {"code": "CA", "name": "California"}, {"code": "CO", "name": "Colorado"},
    {"code": "CT", "name": "Connecticut"}, {"code": "DE", "name": "Delaware"},
    {"code": "DC", "name": "District of Columbia"}, {"code": "FL", "name": "Florida"},
    {"code": "GA", "name": "Georgia"}, {"code": "HI", "name": "Hawaii"},
    {"code": "ID", "name": "Idaho"}, {"code": "IL", "name": "Illinois"},
    {"code": "IN", "name": "Indiana"}, {"code": "IA", "name": "Iowa"},
    {"code": "KS", "name": "Kansas"}, {"code": "KY", "name": "Kentucky"},
    {"code": "LA", "name": "Louisiana"}, {"code": "ME", "name": "Maine"},
    {"code": "MD", "name": "Maryland"}, {"code": "MA", "name": "Massachusetts"},
    {"code": "MI", "name": "Michigan"}, {"code": "MN", "name": "Minnesota"},
    {"code": "MS", "name": "Mississippi"}, {"code": "MO", "name": "Missouri"},
    {"code": "MT", "name": "Montana"}, {"code": "NE", "name": "Nebraska"},
    {"code": "NV", "name": "Nevada"}, {"code": "NH", "name": "New Hampshire"},
    {"code": "NJ", "name": "New Jersey"}, {"code": "NM", "name": "New Mexico"},
    {"code": "NY", "name": "New York"}, {"code": "NC", "name": "North Carolina"},
    {"code": "ND", "name": "North Dakota"}, {"code": "OH", "name": "Ohio"},
    {"code": "OK", "name": "Oklahoma"}, {"code": "OR", "name": "Oregon"},
    {"code": "PA", "name": "Pennsylvania"}, {"code": "RI", "name": "Rhode Island"},
    {"code": "SC", "name": "South Carolina"}, {"code": "SD", "name": "South Dakota"},
    {"code": "TN", "name": "Tennessee"}, {"code": "TX", "name": "Texas"},
    {"code": "UT", "name": "Utah"}, {"code": "VT", "name": "Vermont"},
    {"code": "VA", "name": "Virginia"}, {"code": "WA", "name": "Washington"},
    {"code": "WV", "name": "West Virginia"}, {"code": "WI", "name": "Wisconsin"},
    {"code": "WY", "name": "Wyoming"},
]


# ── EU country CGT rates (2025) ──────────────────────────────────────────────

EU_CGT_RATES: dict[str, dict] = {
    "DE": {"rate": 0.26375, "label": "Flat 25% + 5.5% solidarity surcharge", "exemption": 1000},
    "FR": {"rate": 0.30, "label": "Flat tax (PFU) 30%", "exemption": 0},
    "NL": {"rate": 0.36, "label": "Box 3 wealth tax (~36% on deemed return)", "exemption": 57000,
            "note": "Netherlands taxes deemed return on wealth, not actual capital gains"},
    "IE": {"rate": 0.33, "label": "CGT 33%", "exemption": 1270},
    "IT": {"rate": 0.26, "label": "Capital gains 26%", "exemption": 0},
    "ES": {"rate": 0.28, "label": "Top rate 28% (over \u20ac300k)", "exemption": 0},
    "BE": {"rate": 0.00, "label": "No CGT on shares (normal management)", "exemption": 0,
            "note": "Belgium has no capital gains tax on stocks held as normal management of private assets"},
    "AT": {"rate": 0.275, "label": "Flat 27.5%", "exemption": 0},
    "PT": {"rate": 0.28, "label": "Flat 28%", "exemption": 0},
    "SE": {"rate": 0.30, "label": "Flat 30%", "exemption": 0},
    "DK": {"rate": 0.42, "label": "42% above DKK 61,000", "exemption": 61000},
    "FI": {"rate": 0.34, "label": "34% above \u20ac30k", "exemption": 0},
    "NO": {"rate": 0.378, "label": "37.84% effective (22% \u00d7 1.72 uplift)", "exemption": 0},
    "CH": {"rate": 0.00, "label": "No federal CGT on private securities", "exemption": 0,
            "note": "Switzerland has no capital gains tax on private securities. Cantonal wealth tax applies instead."},
    "PL": {"rate": 0.19, "label": "Flat 19%", "exemption": 0},
    "CZ": {"rate": 0.15, "label": "15% (exempt after 3 years)", "exemption": 0,
            "note": "Gains on shares held over 3 years are exempt"},
    "GR": {"rate": 0.15, "label": "15% on listed shares", "exemption": 0},
    "HU": {"rate": 0.15, "label": "Flat 15%", "exemption": 0},
    "RO": {"rate": 0.10, "label": "Flat 10%", "exemption": 0},
    "LU": {"rate": 0.00, "label": "Exempt after 6 months", "exemption": 0,
            "note": "Gains on shares held over 6 months are generally exempt"},
    # EEA
    "IS": {"rate": 0.22, "label": "22%", "exemption": 0},
    "LI": {"rate": 0.00, "label": "No CGT", "exemption": 0},
}

# Non-EU countries with common expat presence
OTHER_COUNTRY_RATES: dict[str, dict] = {
    "CA": {"rate": 0.2675, "label": "50% inclusion \u00d7 53.5% top rate", "exemption": 0,
            "note": "Canada taxes 50% of capital gains at your marginal income tax rate"},
    "AU": {"rate": 0.235, "label": "50% CGT discount \u00d7 47% top rate", "exemption": 0,
            "note": "Australia provides 50% CGT discount for assets held over 12 months"},
}


# ── UK CGT rates (2025/26) ───────────────────────────────────────────────────

UK_CGT = {
    "basic_rate": 0.18,
    "higher_rate": 0.24,
    "annual_exempt": 3000,
}


# ── Derivation functions ─────────────────────────────────────────────────────

def derive_us_rates(
    state: str = "",
    filing_status: str = "single",
    income_bracket: str = "medium",
) -> dict:
    """Auto-derive US tax rates from state + filing status + income bracket."""
    bracket = INCOME_BRACKETS.get(income_bracket, INCOME_BRACKETS["medium"])

    state_rate = US_STATE_RATES.get(state.upper(), 0.0)

    # NIIT check
    threshold = NIIT_THRESHOLDS.get(filing_status, 200_000)
    est_income = _BRACKET_INCOME_EST.get(income_bracket, 120_000)
    niit_applies = est_income > threshold

    return {
        "jurisdiction": "US",
        "federal_bracket": bracket["federal"],
        "stcg_rate": bracket["federal"],  # STCG taxed as ordinary income
        "ltcg_rate": bracket["ltcg"],
        "state_rate": state_rate,
        "niit_applies": niit_applies,
        "state": state.upper() if state else None,
        "filing_status": filing_status,
        "income_bracket": income_bracket,
        # Effective combined rates for display
        "effective_stcg": round(bracket["federal"] + state_rate + (NIIT_RATE if niit_applies else 0), 4),
        "effective_ltcg": round(bracket["ltcg"] + state_rate + (NIIT_RATE if niit_applies else 0), 4),
    }


def derive_eu_rates(country: str) -> dict:
    """Auto-derive CGT rates for an EU/EEA/Swiss resident."""
    info = EU_CGT_RATES.get(country.upper(), {})
    if not info:
        info = OTHER_COUNTRY_RATES.get(country.upper(), {})
    if not info:
        return {"jurisdiction": country.upper(), "note": "Tax rates not available for this country. Enter manually."}

    result = {
        "jurisdiction": country.upper(),
        "cgt_rate": info["rate"],
        "label": info.get("label", ""),
        "exemption": info.get("exemption", 0),
        # Map to existing tax_config fields
        "ltcg_rate": info["rate"],
        "stcg_rate": info["rate"],  # Most EU countries don't distinguish ST/LT
        "state_rate": 0.0,
        "federal_bracket": info["rate"],  # Single rate in most EU countries
        "niit_applies": False,
        "effective_stcg": info["rate"],
        "effective_ltcg": info["rate"],
    }
    if info.get("note"):
        result["note"] = info["note"]
    return result


def derive_uk_rates() -> dict:
    """Return current UK CGT rates."""
    return {
        "jurisdiction": "UK",
        "uk_basic_rate": UK_CGT["basic_rate"],
        "uk_higher_rate": UK_CGT["higher_rate"],
        "uk_annual_exempt": UK_CGT["annual_exempt"],
        # For compatibility with US-centric fields
        "ltcg_rate": UK_CGT["basic_rate"],
        "stcg_rate": UK_CGT["basic_rate"],  # UK doesn't distinguish
        "state_rate": 0.0,
        "federal_bracket": UK_CGT["higher_rate"],
        "niit_applies": False,
        "effective_stcg": UK_CGT["higher_rate"],
        "effective_ltcg": UK_CGT["higher_rate"],
    }


def derive_rates(
    tax_residence: str = "US",
    state: str = "",
    filing_status: str = "single",
    income_bracket: str = "medium",
) -> dict:
    """Universal entry point — derive rates based on residence."""
    from ..engines.account_type_utils import _residence_region

    region = _residence_region(tax_residence)

    if region == "US":
        return derive_us_rates(state, filing_status, income_bracket)
    elif region == "UK":
        return derive_uk_rates()
    else:
        # EU, EEA, Swiss, or other country
        return derive_eu_rates(tax_residence)
