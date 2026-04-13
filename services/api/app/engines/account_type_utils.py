"""Account type utilities — normalize broker strings, validate, upsert metadata.

Supports multi-jurisdiction tax classification for 12 user personas
(4 citizenships × 3 residences: US, UK, EU).
"""
from __future__ import annotations

import logging
from sqlalchemy import text
from sqlalchemy.engine import Connection

log = logging.getLogger(__name__)

VALID_ACCOUNT_TYPES = {
    # US accounts
    "taxable",
    "traditional_ira",
    "roth_ira",
    "401k",
    "403b",
    "hsa",
    "529",
    "trust",
    "joint",
    "custodial",
    # UK accounts
    "isa",
    "sipp",
    "lisa",
    "gia",
    # EU accounts
    "pea",
    # Generic international
    "tax_deferred_intl",
    "tax_free_intl",
    # Catch-all
    "other",
}

ACCOUNT_TYPE_LABELS: dict[str, str] = {
    "taxable": "Taxable Brokerage",
    "traditional_ira": "Traditional IRA",
    "roth_ira": "Roth IRA",
    "401k": "401(k)",
    "403b": "403(b)",
    "hsa": "HSA",
    "529": "529 Plan",
    "trust": "Trust",
    "joint": "Joint",
    "custodial": "Custodial",
    "isa": "ISA",
    "sipp": "SIPP",
    "lisa": "Lifetime ISA",
    "gia": "General Investment Account",
    "pea": "PEA",
    "tax_deferred_intl": "Tax-Deferred (Intl)",
    "tax_free_intl": "Tax-Free (Intl)",
    "other": "Other",
}

# Jurisdiction grouping for frontend display
ACCOUNT_TYPE_GROUPS: dict[str, list[str]] = {
    "US Accounts": ["taxable", "traditional_ira", "roth_ira", "401k", "403b", "hsa", "529"],
    "UK Accounts": ["isa", "sipp", "lisa", "gia"],
    "EU Accounts": ["pea"],
    "Other": ["trust", "joint", "custodial", "tax_deferred_intl", "tax_free_intl", "other"],
}

# Maps broker-reported strings (Plaid subtype, SnapTrade type) to our enum
_BROKER_TYPE_MAP: dict[str, str] = {
    # Plaid subtypes
    "401a": "401k",
    "401k": "401k",
    "403b": "403b",
    "457b": "other",
    "brokerage": "taxable",
    "cash isa": "isa",
    "cash management": "taxable",
    "crypto exchange": "taxable",
    "education savings account": "529",
    "fixed annuity": "other",
    "gic": "other",
    "health reimbursement arrangement": "hsa",
    "hsa": "hsa",
    "ira": "traditional_ira",
    "isa": "isa",
    "stocks and shares isa": "isa",
    "innovative finance isa": "isa",
    "junior isa": "isa",
    "keogh": "other",
    "lif": "other",
    "life insurance": "other",
    "lifetime isa": "lisa",
    "lira": "other",
    "lrif": "other",
    "lrsp": "other",
    "mutual fund": "taxable",
    "non-custodial wallet": "other",
    "non-taxable brokerage account": "other",
    "other": "other",
    "other annuity": "other",
    "other insurance": "other",
    "pea": "pea",
    "pension": "sipp",
    "prif": "other",
    "profit sharing plan": "other",
    "qshr": "other",
    "rdsp": "other",
    "resp": "529",
    "retirement": "traditional_ira",
    "rlif": "other",
    "roth": "roth_ira",
    "roth 401k": "roth_ira",
    "roth_ira": "roth_ira",
    "rrif": "other",
    "rrsp": "other",
    "sarsep": "other",
    "self-invested personal pension": "sipp",
    "sep ira": "traditional_ira",
    "simple ira": "traditional_ira",
    "sipp": "sipp",
    "stock plan": "taxable",
    "taxable": "taxable",
    "tfsa": "tax_free_intl",
    "traditional_ira": "traditional_ira",
    "trust": "trust",
    "ugma": "custodial",
    "utma": "custodial",
    "variable annuity": "other",
    # UK-specific
    "gia": "gia",
    "general investment account": "gia",
    "lisa": "lisa",
    # SnapTrade types
    "individual": "taxable",
    "joint": "joint",
    "custodial": "custodial",
}


# ---------------------------------------------------------------------------
# Tax classification — jurisdiction-aware
# ---------------------------------------------------------------------------

# Residence region buckets (country code → region for classification lookup)
_COUNTRY_TO_REGION: dict[str, str] = {
    "US": "US",
    "GB": "UK",
    # EU countries → "EU"
    "FR": "EU", "DE": "EU", "NL": "EU", "IT": "EU", "ES": "EU",
    "BE": "EU", "AT": "EU", "IE": "EU", "PT": "EU", "SE": "EU",
    "DK": "EU", "FI": "EU", "PL": "EU", "CZ": "EU", "GR": "EU",
    "LU": "EU", "HU": "EU", "RO": "EU", "BG": "EU", "HR": "EU",
    "SK": "EU", "SI": "EU", "LT": "EU", "LV": "EU", "EE": "EU",
    "CY": "EU", "MT": "EU",
    # EEA/Swiss treated as EU-like for simplicity
    "NO": "EU", "CH": "EU", "IS": "EU", "LI": "EU",
}

def _residence_region(tax_residence: str) -> str:
    """Map country code to region bucket: US, UK, EU, or OTHER."""
    return _COUNTRY_TO_REGION.get(tax_residence.upper(), "OTHER")


# Primary tax classification by (account_type, residence_region)
# This gives the treatment in the user's country of tax residence.
_TAX_CLASS: dict[tuple[str, str], str] = {
    # ── US accounts by residence region ──
    ("401k", "US"): "tax_deferred",         ("401k", "UK"): "foreign_retirement",         ("401k", "EU"): "foreign_retirement",
    ("traditional_ira", "US"): "tax_deferred", ("traditional_ira", "UK"): "foreign_retirement", ("traditional_ira", "EU"): "foreign_retirement",
    ("roth_ira", "US"): "tax_free",          ("roth_ira", "UK"): "foreign_retirement",     ("roth_ira", "EU"): "foreign_retirement",
    ("hsa", "US"): "tax_free",               ("hsa", "UK"): "taxable",                     ("hsa", "EU"): "taxable",
    ("403b", "US"): "tax_deferred",          ("403b", "UK"): "foreign_retirement",         ("403b", "EU"): "foreign_retirement",
    ("529", "US"): "tax_free",               ("529", "UK"): "taxable",                     ("529", "EU"): "taxable",
    # ── UK accounts by residence region ──
    ("isa", "UK"): "tax_free",               ("isa", "US"): "taxable",                     ("isa", "EU"): "taxable",
    ("sipp", "UK"): "tax_deferred",          ("sipp", "US"): "tax_deferred",               ("sipp", "EU"): "foreign_retirement",
    ("lisa", "UK"): "tax_free",              ("lisa", "US"): "taxable",                     ("lisa", "EU"): "taxable",
    ("gia", "UK"): "taxable",                ("gia", "US"): "taxable",                      ("gia", "EU"): "taxable",
    # ── EU accounts by residence region ──
    ("pea", "EU"): "tax_advantaged",         ("pea", "US"): "taxable",                      ("pea", "UK"): "taxable",
    # ── Generic international ──
    ("tax_deferred_intl", "US"): "tax_deferred", ("tax_deferred_intl", "UK"): "tax_deferred", ("tax_deferred_intl", "EU"): "tax_deferred",
    ("tax_free_intl", "US"): "tax_free",     ("tax_free_intl", "UK"): "tax_free",           ("tax_free_intl", "EU"): "tax_free",
    # ── Always-taxable ──
    ("taxable", "US"): "taxable",   ("taxable", "UK"): "taxable",   ("taxable", "EU"): "taxable",
    ("joint", "US"): "taxable",     ("joint", "UK"): "taxable",     ("joint", "EU"): "taxable",
    ("trust", "US"): "taxable",     ("trust", "UK"): "taxable",     ("trust", "EU"): "taxable",
    ("custodial", "US"): "taxable", ("custodial", "UK"): "taxable", ("custodial", "EU"): "taxable",
    ("other", "US"): "taxable",     ("other", "UK"): "taxable",     ("other", "EU"): "taxable",
}

# US citizen overrides: when citizenship=US but residence≠US, some US accounts
# keep their US tax treatment (recognized under treaty).
_US_CITIZEN_OVERRIDES: dict[str, str] = {
    "401k": "tax_deferred",
    "traditional_ira": "tax_deferred",
    "roth_ira": "tax_free",
    "hsa": "tax_free",
    "403b": "tax_deferred",
    "529": "tax_free",
}

# SIPP is recognized under US-UK treaty for US residents
_SIPP_US_OVERRIDE = "tax_deferred"


def get_tax_classification(
    account_type: str,
    tax_residence: str = "US",
    citizenship: str = "US",
) -> str:
    """Return the primary tax classification for an account.

    Returns one of: 'tax_deferred', 'tax_free', 'taxable',
    'tax_advantaged', 'foreign_retirement'.

    For US citizens abroad, returns the US treatment (since US taxes
    worldwide). For everyone else, returns the residence country treatment.
    """
    region = _residence_region(tax_residence)

    # US citizens abroad: use US treatment for US account types
    if citizenship.upper() == "US" and region != "US":
        override = _US_CITIZEN_OVERRIDES.get(account_type)
        if override:
            return override

    # SIPP recognized under US-UK treaty for US residents
    if account_type == "sipp" and region == "US":
        return _SIPP_US_OVERRIDE

    # Lookup by (account_type, residence_region)
    key = (account_type, region)
    if key in _TAX_CLASS:
        return _TAX_CLASS[key]

    # Fallback for OTHER region — same as EU treatment or taxable
    eu_key = (account_type, "EU")
    if eu_key in _TAX_CLASS:
        return _TAX_CLASS[eu_key]

    return "taxable"


def is_tax_advantaged(
    account_type: str,
    tax_residence: str = "US",
    citizenship: str = "US",
) -> bool:
    """True if the account has any tax advantage (deferred, free, or advantaged)."""
    cls = get_tax_classification(account_type, tax_residence, citizenship)
    return cls in ("tax_deferred", "tax_free", "tax_advantaged")


def has_dual_obligations(tax_residence: str, citizenship: str) -> bool:
    """True when the user must file in two jurisdictions (US citizen abroad)."""
    return citizenship.upper() == "US" and _residence_region(tax_residence) != "US"


def get_tax_notes(
    account_type: str,
    tax_residence: str = "US",
    citizenship: str = "US",
    nra_status: bool = False,
    non_domiciled: bool = False,
) -> list[str]:
    """Return advisory notes for the given account/jurisdiction/citizenship combo."""
    notes: list[str] = []
    region = _residence_region(tax_residence)
    cls = get_tax_classification(account_type, tax_residence, citizenship)

    # US citizen abroad — dual obligations
    if has_dual_obligations(tax_residence, citizenship):
        local_cls = _TAX_CLASS.get((account_type, region), "taxable")
        us_cls = _US_CITIZEN_OVERRIDES.get(account_type, "taxable")
        label = ACCOUNT_TYPE_LABELS.get(account_type, account_type)

        notes.append(
            f"⚠ DUAL TAX OBLIGATIONS: As a US citizen, you must report worldwide income to the IRS "
            f"regardless of your country of residence."
        )

        if local_cls == "tax_free" and us_cls == "taxable":
            notes.append(
                f"Your {label} is tax-free in your country of residence but NOT recognized by the US IRS. "
                f"Gains are US-taxable. Tax-loss harvesting IS relevant for US filing purposes."
            )
        elif local_cls == "tax_free" and us_cls in ("tax_deferred", "tax_free"):
            notes.append(
                f"Your {label} is recognized under tax treaty. Treatment: {us_cls.replace('_', '-')} for US, "
                f"{local_cls.replace('_', '-')} locally."
            )
        elif local_cls == "foreign_retirement":
            notes.append(
                f"Your {label} is a US account held abroad. It retains its US tax treatment: "
                f"{us_cls.replace('_', '-')}."
            )

        notes.append("Consult a cross-border tax professional for treaty optimization and foreign tax credits.")

    # Foreign retirement accounts (non-US citizen with US accounts outside US, etc.)
    if cls == "foreign_retirement":
        label = ACCOUNT_TYPE_LABELS.get(account_type, account_type)
        notes.append(
            f"Your {label} is a foreign retirement account in your jurisdiction. "
            f"Cross-border treatment is complex and varies by treaty. Consult a qualified tax professional."
        )

    # NRA in US
    if nra_status and region == "US":
        notes.append(
            "⚠ NON-RESIDENT ALIEN (NRA) rules may apply: No US capital gains tax on most securities. "
            "US dividends face 30% withholding (treaty may reduce). "
            "US estate tax applies to US-situs assets exceeding $60,000. "
            "Verify your residency status with a tax professional."
        )

    # Non-domiciled UK resident
    if non_domiciled and region == "UK":
        notes.append(
            "Non-domiciled UK resident: Remittance basis may be available — "
            "only UK-source income and foreign gains remitted to the UK are taxed. "
            "£2,000 annual charge applies after 7+ years of UK residence. "
            "ISA gains remain tax-free regardless of domicile status."
        )

    # Tax-deferred account: withholding drag warning
    if cls == "tax_deferred":
        notes.append(
            "Dividend withholding tax on foreign holdings in a tax-deferred account cannot be "
            "reclaimed via foreign tax credit. Consider domestic-domiciled ETFs for international exposure."
        )

    return notes


def normalize_account_type(raw: str | None) -> str:
    """Map a broker-reported account type string to our canonical enum.
    Returns 'other' for unknown strings, 'taxable' for None/empty."""
    if not raw:
        return "taxable"
    key = raw.lower().strip()
    return _BROKER_TYPE_MAP.get(key, "other" if key else "taxable")


def upsert_account_type(
    user_id: str,
    account_id: str,
    account_type: str,
    conn: Connection,
) -> None:
    """Set account_type on client_portfolio_metadata. Creates row if needed."""
    if account_type not in VALID_ACCOUNT_TYPES:
        log.warning("upsert_account_type: invalid type %r for %s/%s", account_type, user_id, account_id)
        return

    is_sqlite = conn.engine.dialect.name == "sqlite"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    if is_sqlite:
        conn.execute(text(f"""
            INSERT INTO client_portfolio_metadata (user_id, account_id, account_type, created_at, updated_at)
            VALUES (:uid, :aid, :atype, {now_expr}, {now_expr})
            ON CONFLICT (user_id, account_id) DO UPDATE SET
                account_type = :atype,
                updated_at = {now_expr}
        """), {"uid": user_id, "aid": account_id, "atype": account_type})
    else:
        conn.execute(text(f"""
            INSERT INTO client_portfolio_metadata (user_id, account_id, account_type, created_at, updated_at)
            VALUES (:uid, :aid, :atype, {now_expr}, {now_expr})
            ON CONFLICT (user_id, account_id) DO UPDATE SET
                account_type = EXCLUDED.account_type,
                updated_at = {now_expr}
        """), {"uid": user_id, "aid": account_id, "atype": account_type})

    log.info("account_type set: user=%s account=%s type=%s", user_id, account_id, account_type)


def get_account_type(user_id: str, account_id: str, conn: Connection) -> str:
    """Read account_type from metadata, defaults to 'taxable'."""
    row = conn.execute(text(
        "SELECT account_type FROM client_portfolio_metadata "
        "WHERE user_id = :uid AND account_id = :aid"
    ), {"uid": user_id, "aid": account_id}).fetchone()
    return (row[0] if row and row[0] else "taxable")
