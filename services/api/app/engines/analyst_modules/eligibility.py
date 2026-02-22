from __future__ import annotations

import re
from typing import Any


_SYMBOL_JUNK_SUFFIXES = (
    ".WS",
    ".W",
    ".WT",
    ".R",
    ".U",
    "-WS",
    "-W",
    "-WT",
    "-R",
    "-U",
)

_NON_OPERATING_NAME_PATTERNS = [
    re.compile(r"\bETF\b", re.IGNORECASE),
    re.compile(r"\bETN\b", re.IGNORECASE),
    re.compile(r"\bEXCHANGE[- ]TRADED\b", re.IGNORECASE),
    re.compile(r"\bCLOSED[- ]END\b", re.IGNORECASE),
    re.compile(r"\bROYALTY TRUST\b", re.IGNORECASE),
    re.compile(r"\bINCOME TRUST\b", re.IGNORECASE),
    re.compile(r"\bBLANK CHECK\b", re.IGNORECASE),
    re.compile(r"\bSPAC\b", re.IGNORECASE),
    re.compile(r"\bACQUISITION CORP(?:ORATION)?\b", re.IGNORECASE),
    re.compile(r"\bDEPOSITARY SHARES?\b", re.IGNORECASE),
    re.compile(r"\bPREFERRED STOCK\b", re.IGNORECASE),
    re.compile(r"\bWARRANTS?\b", re.IGNORECASE),
    re.compile(r"\bRIGHTS?\b", re.IGNORECASE),
    re.compile(r"\b UNITS?\b", re.IGNORECASE),
    re.compile(r"\bFUND\b", re.IGNORECASE),
]


def _safe_float(x: Any) -> float | None:
    try:
        if x is None:
            return None
        return float(x)
    except Exception:
        return None


def classify_symbol_eligibility(
    row: dict[str, Any],
    *,
    min_market_cap: float,
    min_price: float,
    min_dollar_vol_90d: float,
) -> dict[str, Any]:
    sym = str(row.get("symbol") or "").strip().upper()
    if not sym:
        return {"eligible": False, "reason": "missing_symbol"}

    if any(sym.endswith(sfx) for sfx in _SYMBOL_JUNK_SUFFIXES):
        return {"eligible": False, "reason": "symbol_share_class_derivative"}

    name = str(row.get("name") or "").strip()
    if name:
        for pat in _NON_OPERATING_NAME_PATTERNS:
            if pat.search(name):
                return {"eligible": False, "reason": "non_operating_or_fund_vehicle"}

    mcap = _safe_float(row.get("market_cap"))
    if mcap is not None and mcap < float(min_market_cap):
        return {"eligible": False, "reason": "below_market_cap_floor"}

    px = _safe_float(row.get("price"))
    if px is not None and px < float(min_price):
        return {"eligible": False, "reason": "below_price_floor"}

    dv90 = _safe_float(row.get("dollar_vol_90d"))
    if dv90 is not None and dv90 < float(min_dollar_vol_90d):
        return {"eligible": False, "reason": "below_liquidity_floor"}

    return {"eligible": True, "reason": None}


def assess_data_readiness(
    prepared: dict[str, Any],
    *,
    min_evidence_docs: int,
    min_revenue_points: int,
    min_profit_points: int,
    min_fcf_points: int,
    min_fundamentals_points: int = 0,
    min_fact_series_pass: int,
    require_all_fact_series: bool,
    min_history_points: int,
    allow_quote_only_price: bool,
    require_price_sanity_ok: bool,
    require_target_range_available: bool,
) -> dict[str, Any]:
    reasons: list[str] = []

    evidence = prepared.get("evidence") if isinstance(prepared, dict) else None
    evidence_count = len(evidence) if isinstance(evidence, list) else 0
    if evidence_count < int(min_evidence_docs):
        reasons.append("insufficient_evidence_docs")

    facts_out = prepared.get("facts_out") if isinstance(prepared, dict) else None
    availability = (facts_out or {}).get("availability") if isinstance(facts_out, dict) else {}
    rev_points = int((availability or {}).get("revenue_points") or 0)
    prof_points = int((availability or {}).get("profit_points") or 0)
    fcf_points = int((availability or {}).get("fcf_points") or 0)
    rev_ok = rev_points >= int(min_revenue_points)
    prof_ok = prof_points >= int(min_profit_points)
    fcf_ok = fcf_points >= int(min_fcf_points)
    fundamentals_points = int(rev_points + prof_points + fcf_points)
    if fundamentals_points < max(0, int(min_fundamentals_points or 0)):
        reasons.append("insufficient_fundamentals_points")
    fact_series_pass = int(rev_ok) + int(prof_ok) + int(fcf_ok)
    if require_all_fact_series:
        if not rev_ok:
            reasons.append("insufficient_revenue_points")
        if not prof_ok:
            reasons.append("insufficient_profit_points")
        if not fcf_ok:
            reasons.append("insufficient_fcf_points")
    else:
        needed = max(0, int(min_fact_series_pass))
        if needed > 0 and fact_series_pass < needed:
            reasons.append("insufficient_fundamentals_coverage")
            if not rev_ok:
                reasons.append("insufficient_revenue_points")
            if not prof_ok:
                reasons.append("insufficient_profit_points")
            if not fcf_ok:
                reasons.append("insufficient_fcf_points")

    history_points = int(prepared.get("history_points") or 0)
    price_sanity = str(prepared.get("price_sanity") or "unknown").strip().lower()
    if history_points < int(min_history_points):
        if not (allow_quote_only_price and price_sanity == "ok"):
            reasons.append("insufficient_price_history")
    if require_price_sanity_ok and price_sanity != "ok":
        reasons.append("price_not_fresh")

    target_range = prepared.get("target_range") if isinstance(prepared, dict) else None
    target_available = bool((target_range or {}).get("available")) if isinstance(target_range, dict) else False
    if require_target_range_available and not target_available:
        reasons.append("target_range_unavailable")

    return {
        "ready": len(reasons) == 0,
        "reasons": reasons,
        "metrics": {
            "evidence_docs": evidence_count,
            "revenue_points": rev_points,
            "profit_points": prof_points,
            "fcf_points": fcf_points,
            "fundamentals_points": fundamentals_points,
            "fact_series_pass": fact_series_pass,
            "history_points": history_points,
            "price_sanity": price_sanity,
            "target_available": target_available,
        },
    }
