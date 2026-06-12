"""S-1-derived quality flags for IPOs.

A fresh IPO has no multi-year XBRL → no Beneish/Piotroski/accruals forensics.
But the S-1 itself carries the decision-relevant quality signals: profitability,
cash runway, lockup/float overhang, founder control, and capital discipline.
This computes those deterministically from the extracted prospectus so the IPO
research has a quality read instead of a blank Quality tab.

Deterministic, no LLM. `compute_ipo_quality_flags` returns `dict | None` and
never raises.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


def _f(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _pct(v: float | None) -> float | None:
    """Normalize a value that may be expressed as a percent (11.5) or a
    fraction (0.115)."""
    if v is None:
        return None
    return v / 100.0 if abs(v) > 1.5 else v


def compute_ipo_quality_flags(
    financials: dict[str, Any] | None,
    cap_table: dict[str, Any] | None,
    use_of_proceeds: str | None = None,
) -> dict[str, Any] | None:
    """Deterministic quality flags from the S-1. Returns None if there's nothing
    to assess.

    Each flag: {label, status (good|neutral|warn|bad), note, value?}.
    """
    fin = financials or {}
    cap = cap_table or {}
    flags: list[dict[str, Any]] = []

    rev = _f(fin.get("revenue_latest_fy"))
    ni = _f(fin.get("net_income_latest_fy"))
    fcf = _f(fin.get("free_cash_flow"))
    cash = _f(fin.get("cash_and_equivalents"))

    # 1. Profitability
    if rev and rev > 0 and ni is not None:
        net_margin = ni / rev
        if net_margin >= 0.10:
            status, note = "good", f"Profitable — {net_margin * 100:.0f}% net margin"
        elif net_margin >= 0:
            status, note = "neutral", f"Near breakeven — {net_margin * 100:.0f}% net margin"
        elif net_margin > -0.25:
            status, note = "warn", f"Unprofitable — {net_margin * 100:.0f}% net margin"
        else:
            status, note = "bad", f"Deeply unprofitable — {net_margin * 100:.0f}% net margin"
        flags.append({"label": "Profitability", "status": status, "note": note, "value": round(net_margin, 3)})

    # 2. Cash runway (only meaningful for a cash burner)
    burn = None
    if fcf is not None and fcf < 0:
        burn = -fcf
    elif ni is not None and ni < 0:
        burn = -ni
    if burn and burn > 0 and cash is not None:
        runway = cash / burn
        if runway >= 4:
            status, note = "good", f"~{runway:.1f}y cash runway at current burn"
        elif runway >= 2:
            status, note = "neutral", f"~{runway:.1f}y cash runway — may need more capital"
        else:
            status, note = "bad", f"~{runway:.1f}y cash runway — capital-dependent"
        flags.append({"label": "Cash runway", "status": status, "note": note, "value": round(runway, 1)})

    # 3. Float / lockup overhang
    fp = _pct(_f(cap.get("public_float_pct")))
    if fp is not None and fp > 0:
        expansion = 1.0 / fp
        if fp <= 0.15:
            status = "warn"
            note = f"Only {fp * 100:.0f}% public float — large overhang (~{expansion:.0f}x supply at lockup expiry)"
        elif fp <= 0.30:
            status, note = "neutral", f"{fp * 100:.0f}% public float — moderate lockup overhang"
        else:
            status, note = "good", f"{fp * 100:.0f}% public float — limited overhang"
        flags.append({"label": "Float / lockup overhang", "status": status, "note": note, "value": round(fp, 3)})

    # 4. Founder / voting concentration
    founder = _pct(_f(cap.get("founder_ownership_pct")))
    if founder is not None:
        if founder >= 0.50:
            status = "warn"
            note = f"Founder holds ~{founder * 100:.0f}% — concentrated control, limited shareholder say"
        elif founder >= 0.25:
            status, note = "neutral", f"Founder holds ~{founder * 100:.0f}%"
        else:
            status, note = "good", f"Founder holds ~{founder * 100:.0f}% — dispersed ownership"
        flags.append({"label": "Founder control", "status": status, "note": note, "value": round(founder, 3)})

    # 5. Use of proceeds (capital discipline)
    if use_of_proceeds:
        uop = use_of_proceeds.lower()
        vague = "general corporate purposes" in uop and len(uop) < 240
        if vague:
            flags.append({
                "label": "Use of proceeds", "status": "warn",
                "note": "Mostly 'general corporate purposes' — limited capital-allocation specificity",
            })
        else:
            flags.append({
                "label": "Use of proceeds", "status": "neutral",
                "note": "Specific allocation disclosed",
            })

    if not flags:
        return None

    bad = sum(1 for f in flags if f["status"] == "bad")
    warn = sum(1 for f in flags if f["status"] == "warn")
    good = sum(1 for f in flags if f["status"] == "good")
    if bad >= 1 or warn >= 3:
        band = "WEAK"
    elif good >= max(warn, 1):
        band = "SOLID"
    else:
        band = "MIXED"

    return {"flags": flags, "band": band, "narrative": _narrative(flags, band)}


def _narrative(flags: list[dict[str, Any]], band: str) -> str:
    goods = [f["note"] for f in flags if f["status"] == "good"]
    concerns = [f["note"] for f in flags if f["status"] in ("warn", "bad")]
    parts: list[str] = []
    if goods:
        parts.append("Strengths: " + "; ".join(goods) + ".")
    if concerns:
        parts.append("Watch: " + "; ".join(concerns) + ".")
    lead = {
        "SOLID": "S-1 quality reads solid.",
        "MIXED": "S-1 quality is mixed.",
        "WEAK": "S-1 quality flags caution.",
    }.get(band, "")
    return (lead + " " + " ".join(parts)).strip()
