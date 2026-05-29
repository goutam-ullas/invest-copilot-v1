"""Year-over-year risk-factor diff (Phase B — filing-quality upgrade).

Professional analysts redline Item 1A risk factors across filings: risks that
persist verbatim year after year are boilerplate (low incremental signal), while
*newly added* or *escalated* risks are the decision-useful part. We already store
extracted risks per filing in `filing_risk_factors` (one row per (symbol, as_of),
six category columns each a JSON array of {title, description, severity,
source_line}). This engine diffs the two most recent filings — no new storage,
no migration.

Engine contract: entry points return {"ok": bool, ...} / dict | None; never raise.
"""
from __future__ import annotations

import json
import logging
import os
import re

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

RISK_FACTOR_DIFF_ENABLED = os.getenv("RISK_FACTOR_DIFF_ENABLED", "1").lower() in ("1", "true", "yes")
_SIM = float(os.getenv("RISK_FACTOR_BOILERPLATE_SIM", "0.6"))

_CATEGORY_COLS = (
    "technology_risk", "regulatory_risk", "competitive_risk",
    "supply_chain_risk", "macro_risk", "operational_risk",
)
_SEV_RANK = {"low": 1, "medium": 2, "high": 3}
_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "for", "on", "our", "we",
    "may", "could", "with", "as", "that", "this", "is", "are", "be", "by", "risk",
    "risks", "factors", "from", "if", "which", "such", "any", "other", "including",
}


def _loads(v):
    if v is None:
        return []
    if isinstance(v, (list, dict)):
        return v if isinstance(v, list) else [v]
    try:
        parsed = json.loads(v)
        return parsed if isinstance(parsed, list) else [parsed]
    except (ValueError, TypeError):
        return []


def _tokens(s: str) -> frozenset[str]:
    words = re.sub(r"[^a-z0-9\s]", " ", str(s or "").lower()).split()
    return frozenset(w for w in words if len(w) > 2 and w not in _STOP)


def _jaccard(a: frozenset, b: frozenset) -> float:
    if not a and not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _flatten(row_mapping) -> list[dict]:
    """Flatten the six category JSON arrays into a single list of risk items,
    each tagged with its category + a token set for matching."""
    items: list[dict] = []
    for col in _CATEGORY_COLS:
        for it in _loads(row_mapping.get(col)):
            if not isinstance(it, dict):
                continue
            title = (it.get("title") or "").strip()
            desc = (it.get("description") or "").strip()
            if not title and not desc:
                continue
            sev = str(it.get("severity") or "").lower()
            items.append({
                "category": col.replace("_risk", ""),
                "title": title or desc[:80],
                "severity": sev if sev in _SEV_RANK else "medium",
                "_tok": _tokens(f"{title} {desc}"),
            })
    return items


def _best_match(item: dict, candidates: list[dict]) -> dict | None:
    best, best_sim = None, 0.0
    for c in candidates:
        if c["category"] != item["category"]:
            continue
        sim = _jaccard(item["_tok"], c["_tok"])
        if sim > best_sim:
            best, best_sim = c, sim
    return best if best_sim >= _SIM else None


def compute_risk_factor_diff(symbol: str, conn) -> dict | None:
    """Diff the two most recent filing_risk_factors rows for `symbol`.

    Returns:
      None  — engine disabled / no rows.
      {"ok": True, "has_prior": False, ...} — only one filing on record.
      {"ok": True, "has_prior": True, n_new/n_dropped/n_persisted/n_escalated,
       boilerplate_ratio, new_risks[], escalated[], current_as_of, prior_as_of}
    Never raises.
    """
    if not RISK_FACTOR_DIFF_ENABLED:
        return None
    try:
        cols = ", ".join(_CATEGORY_COLS)
        rows = conn.execute(text(
            f"SELECT as_of, {cols} FROM filing_risk_factors "
            f"WHERE symbol = :s ORDER BY as_of DESC LIMIT 2"
        ), {"s": symbol}).fetchall()
        if not rows:
            return None
        current = _flatten(rows[0]._mapping)
        if len(rows) < 2:
            return {"ok": True, "has_prior": False, "n_current": len(current),
                    "current_as_of": str(rows[0]._mapping.get("as_of"))}
        prior = _flatten(rows[1]._mapping)

        new_risks, escalated, persisted = [], [], 0
        matched_prior_ids: set[int] = set()
        for it in current:
            m = _best_match(it, [p for i, p in enumerate(prior) if i not in matched_prior_ids])
            if m is None:
                new_risks.append({"category": it["category"], "title": it["title"],
                                  "severity": it["severity"]})
            else:
                matched_prior_ids.add(prior.index(m))
                persisted += 1
                if _SEV_RANK.get(it["severity"], 2) > _SEV_RANK.get(m["severity"], 2):
                    escalated.append({"category": it["category"], "title": it["title"],
                                      "from": m["severity"], "to": it["severity"]})
        n_dropped = len(prior) - len(matched_prior_ids)
        total_cur = len(current) or 1
        return {
            "ok": True,
            "has_prior": True,
            "n_current": len(current),
            "n_new": len(new_risks),
            "n_dropped": n_dropped,
            "n_persisted": persisted,
            "n_escalated": len(escalated),
            "boilerplate_ratio": round(persisted / total_cur, 3),
            "new_risks": new_risks[:8],
            "escalated": escalated[:8],
            "current_as_of": str(rows[0]._mapping.get("as_of")),
            "prior_as_of": str(rows[1]._mapping.get("as_of")),
        }
    except Exception as e:
        log.warning("compute_risk_factor_diff(%s) failed: %s", symbol, e)
        return None


def fetch_risk_factor_diff(symbol: str) -> dict | None:
    """Per-symbol fetch for the quant briefing. Returns dict | None; never raises."""
    if not RISK_FACTOR_DIFF_ENABLED:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            return compute_risk_factor_diff(symbol, conn)
    except Exception as e:
        log.warning("fetch_risk_factor_diff(%s) failed: %s", symbol, e)
        return None
