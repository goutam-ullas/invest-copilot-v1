"""Tax context builder — assembles structured tax context for LLM advisor.

Combines account type, jurisdiction, tax config, gains summary, withholding
notes, and advisory flags into a formatted block for the advisor system prompt.

All functions return dict or str. Never raise.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .account_type_utils import (
    ACCOUNT_TYPE_LABELS,
    get_account_type,
    get_tax_classification,
    get_tax_notes,
    has_dual_obligations,
    is_tax_advantaged,
    _residence_region,
)
from .withholding_rates import (
    get_portfolio_withholding_notes,
    get_pfic_warning,
    get_nra_withholding_rate,
)

log = logging.getLogger(__name__)

TAX_CONTEXT_ENABLED = os.getenv("TAX_CONTEXT_ENABLED", "1").lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# Tax config loader
# ---------------------------------------------------------------------------

def _get_tax_config(user_id: str, conn) -> dict:
    """Load tax_config row with safe defaults."""
    try:
        row = conn.execute(text("""
            SELECT jurisdiction, filing_status, federal_bracket, state_rate,
                   stcg_rate, ltcg_rate, niit_applies,
                   uk_basic_rate, uk_higher_rate, uk_annual_exempt,
                   citizenship, tax_residence, nra_status, non_domiciled
            FROM tax_config
            WHERE user_id = :uid
        """), {"uid": user_id}).fetchone()
        if row:
            return dict(row._mapping)
    except Exception as e:
        log.warning("_get_tax_config(%s): %s", user_id, e)

    return {
        "jurisdiction": "US",
        "filing_status": "single",
        "federal_bracket": 0.24,
        "state_rate": 0.0,
        "stcg_rate": None,
        "ltcg_rate": 0.15,
        "niit_applies": False,
        "uk_basic_rate": 0.10,
        "uk_higher_rate": 0.20,
        "uk_annual_exempt": 3000,
        "citizenship": "US",
        "tax_residence": "US",
        "nra_status": 0,
        "non_domiciled": 0,
    }


def _get_portfolio_symbols(user_id: str, account_id: str, conn) -> list[str]:
    """Get list of symbols in the user's portfolio."""
    try:
        acct_filter = "AND account_id = :aid" if account_id else ""
        rows = conn.execute(text(f"""
            SELECT DISTINCT symbol FROM portfolio_positions
            WHERE user_id = :uid {acct_filter}
              AND qty > 0
        """), {"uid": user_id, **({"aid": account_id} if account_id else {})}).fetchall()
        return [r[0] for r in rows]
    except Exception as e:
        log.warning("_get_portfolio_symbols(%s): %s", user_id, e)
        return []


# ---------------------------------------------------------------------------
# Gains summary (lightweight, no full lot walk)
# ---------------------------------------------------------------------------

def _get_gains_summary(user_id: str, account_id: str, conn) -> dict | None:
    """Try to get a quick unrealized gains summary. Returns None if no data."""
    try:
        from .tax_engine import compute_unrealized_gains
        result = compute_unrealized_gains(user_id, account_id)
        if result.get("ok") and result.get("summary"):
            return result["summary"]
    except Exception as e:
        log.warning("_get_gains_summary(%s): %s", user_id, e)
    return None


def _get_harvest_count(user_id: str, account_id: str, conn) -> int:
    """Count harvest candidates. Returns 0 if unavailable."""
    try:
        from .tax_engine import find_harvest_candidates
        result = find_harvest_candidates(user_id, account_id)
        if result.get("ok"):
            return len(result.get("candidates", []))
    except Exception as e:
        log.warning("_get_harvest_count(%s): %s", user_id, e)
    return 0


# ---------------------------------------------------------------------------
# Main builder
# ---------------------------------------------------------------------------

def build_tax_context(user_id: str, account_id: str = "MAIN") -> dict:
    """Assemble complete tax context for the advisor LLM.

    Returns a dict with:
    - account_type, account_label, tax_classification
    - tax_residence, citizenship, jurisdiction_region
    - dual_obligations (bool)
    - nra_status, non_domiciled
    - tax_config_summary (rates)
    - tax_notes (advisory strings)
    - withholding_notes (per-holding notes)
    - pfic_warnings (for US persons with non-US funds)
    - gains_summary (if available)
    - harvest_count (if taxable account)
    """
    if not TAX_CONTEXT_ENABLED:
        return {"enabled": False}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Core data
            tax_cfg = _get_tax_config(user_id, conn)
            account_type = get_account_type(user_id, account_id, conn)

            tax_residence = tax_cfg.get("tax_residence", "US")
            citizenship = tax_cfg.get("citizenship", "US")
            nra = bool(tax_cfg.get("nra_status", 0))
            non_dom = bool(tax_cfg.get("non_domiciled", 0))

            classification = get_tax_classification(account_type, tax_residence, citizenship)
            dual = has_dual_obligations(tax_residence, citizenship)
            advantaged = is_tax_advantaged(account_type, tax_residence, citizenship)
            region = _residence_region(tax_residence)

            # Advisory notes
            notes = get_tax_notes(account_type, tax_residence, citizenship, nra, non_dom)

            # Portfolio symbols for withholding
            symbols = _get_portfolio_symbols(user_id, account_id, conn)
            withholding_notes = get_portfolio_withholding_notes(symbols, tax_residence)

            # PFIC warnings for US persons
            pfic_warnings = []
            if citizenship.upper() == "US":
                for sym in symbols:
                    warning = get_pfic_warning(sym, citizenship)
                    if warning:
                        pfic_warnings.append(warning)

            # NRA withholding override
            nra_info = None
            if nra and region == "US":
                nra_info = get_nra_withholding_rate(citizenship)

            # Gains summary (only for taxable or dual-obligation accounts)
            gains_summary = None
            harvest_count = 0
            if not advantaged or dual:
                gains_summary = _get_gains_summary(user_id, account_id, conn)
                if not advantaged:
                    harvest_count = _get_harvest_count(user_id, account_id, conn)

            # Tax config summary (human-readable rates)
            rates_summary = _format_rates(tax_cfg, region)

            return {
                "enabled": True,
                "account_type": account_type,
                "account_label": ACCOUNT_TYPE_LABELS.get(account_type, account_type),
                "tax_classification": classification,
                "tax_residence": tax_residence,
                "jurisdiction_region": region,
                "citizenship": citizenship,
                "dual_obligations": dual,
                "nra_status": nra,
                "non_domiciled": non_dom,
                "tax_advantaged": advantaged,
                "rates_summary": rates_summary,
                "tax_notes": notes,
                "withholding_notes": withholding_notes,
                "pfic_warnings": pfic_warnings,
                "nra_info": nra_info,
                "gains_summary": gains_summary,
                "harvest_count": harvest_count,
            }
    except Exception as e:
        log.exception("build_tax_context(%s) failed: %s", user_id, e)
        return {"enabled": False, "error": str(e)}


def _format_rates(cfg: dict, region: str) -> str:
    """Format tax rates into a readable summary string."""
    if region == "US":
        parts = []
        fs = cfg.get("filing_status", "single")
        parts.append(f"Filing: {fs}")
        fb = cfg.get("federal_bracket")
        if fb:
            parts.append(f"Federal: {int(fb * 100)}%")
        sr = cfg.get("state_rate", 0)
        if sr:
            parts.append(f"State: {int(sr * 100)}%")
        ltcg = cfg.get("ltcg_rate", 0.15)
        parts.append(f"LTCG: {int(ltcg * 100)}%")
        if cfg.get("niit_applies"):
            parts.append("NIIT: 3.8%")
        return " | ".join(parts)

    elif region == "UK":
        parts = []
        basic = cfg.get("uk_basic_rate", 0.10)
        higher = cfg.get("uk_higher_rate", 0.20)
        exempt = cfg.get("uk_annual_exempt", 3000)
        parts.append(f"CGT Basic: {int(basic * 100)}%")
        parts.append(f"CGT Higher: {int(higher * 100)}%")
        parts.append(f"Annual Exempt: £{int(exempt):,}")
        return " | ".join(parts)

    else:
        return "EU country — rates vary. Consult local tax professional."


# ---------------------------------------------------------------------------
# LLM formatter
# ---------------------------------------------------------------------------

def format_tax_context_for_llm(ctx: dict) -> str:
    """Format the tax context dict into a structured text block for the LLM.

    Returns a string suitable for injection into the advisor system prompt.
    """
    if not ctx.get("enabled"):
        return ""

    lines: list[str] = []
    lines.append("--- TAX CONTEXT ---")

    # Header
    residence = ctx.get("tax_residence", "US")
    citizenship = ctx.get("citizenship", "US")
    dual = ctx.get("dual_obligations", False)

    header = f"Tax Residence: {residence}"
    if ctx.get("nra_status"):
        header += " (NRA)"
    header += f" | Citizenship: {citizenship}"
    if dual:
        header += " (⚠ DUAL OBLIGATIONS)"
    lines.append(header)

    # Account info
    label = ctx.get("account_label", "Unknown")
    cls = ctx.get("tax_classification", "taxable")
    cls_display = cls.replace("_", "-")
    lines.append(f"Account: {label} — {cls_display}")
    lines.append("")

    # Classification-specific guidance
    if cls == "tax_deferred":
        lines.append("Gains in this account are NOT currently taxed (tax-deferred until withdrawal).")
        lines.append("Do NOT suggest tax-loss harvesting for this account.")
        lines.append("Focus on long-term growth and asset allocation.")
    elif cls == "tax_free":
        lines.append("Gains in this account are tax-free (if qualified withdrawals).")
        lines.append("Emphasize growth-oriented holdings — no CGT concern.")
    elif cls == "tax_advantaged":
        lines.append("This account has special tax advantages in the local jurisdiction.")
        lines.append("Check holding period requirements before recommending sales.")
    elif cls == "foreign_retirement":
        lines.append("This is a foreign retirement account. Cross-border treatment is complex.")
        lines.append("Do NOT give specific tax filing advice. Recommend a qualified tax professional.")
    elif cls == "taxable":
        region = ctx.get("jurisdiction_region", "US")
        if region == "US":
            lines.append("Standard US taxable account. Consider STCG/LTCG holding periods.")
            lines.append("Wash sale rule: 30-day window before/after sale.")
            lines.append("Annual $3,000 net capital loss deduction available.")
        elif region == "UK":
            lines.append("UK taxable account (GIA). UK CGT rules apply.")
            lines.append("Section 104 pooling for cost basis. 30-day bed-and-breakfast rule.")
            lines.append(f"Annual CGT exemption applies.")
        else:
            lines.append("Taxable account. CGT rules vary by country. Consult local professional.")

    # Rates
    rates = ctx.get("rates_summary", "")
    if rates:
        lines.append(f"Tax Rates: {rates}")

    # Gains summary
    gains = ctx.get("gains_summary")
    if gains:
        lines.append("")
        st = gains.get("short_term", 0)
        lt = gains.get("long_term", 0)
        total = gains.get("total_unrealized", 0)
        lines.append(f"Unrealized Gains: ${total:,.0f} total (ST: ${st:,.0f}, LT: ${lt:,.0f})")

    # Harvest candidates
    harvest = ctx.get("harvest_count", 0)
    if harvest > 0 and cls == "taxable":
        lines.append(f"Tax-Loss Harvest Candidates: {harvest} positions with unrealized losses >$100")

    # Withholding notes
    wh_notes = ctx.get("withholding_notes", [])
    if wh_notes:
        lines.append("")
        lines.append("Withholding on dividends:")
        for note in wh_notes:
            lines.append(f"  - {note}")

    # PFIC warnings
    pfic = ctx.get("pfic_warnings", [])
    if pfic:
        lines.append("")
        for warning in pfic:
            lines.append(warning)

    # NRA info
    nra_info = ctx.get("nra_info")
    if nra_info:
        lines.append("")
        lines.append(f"NRA Withholding: {nra_info['note']}")

    # Advisory notes
    notes = ctx.get("tax_notes", [])
    if notes:
        lines.append("")
        for note in notes:
            lines.append(note)

    lines.append("--- END TAX CONTEXT ---")
    return "\n".join(lines)
