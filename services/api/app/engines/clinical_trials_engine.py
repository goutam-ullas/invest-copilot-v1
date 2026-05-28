from __future__ import annotations

"""
Clinical trials engine (Tier B / B2 — INDEPENDENT mosaic data for pharma).

Pulls the clinical pipeline (Phase 1/2/3 active trials + 12-month primary
completion forecasts) from ClinicalTrials.gov v2 for the pharma / biotech
cohort, sector-routed, deterministic (no LLM), cached in
`clinical_trial_signals` by a weekly job. The Lead Analyst reads the cached
row; no per-analysis external call.

For pharma/biotech the clinical pipeline IS the valuation — Phase 3 readouts
and PDUFA dates are the largest catalysts. This signal feeds the `### CLINICAL
TRIAL PIPELINE` briefing block (B2-1) and, via base rates, can later inform
scenario_prior.

Default OFF (CLINICAL_TRIALS_ENGINE_ENABLED) until coverage/quality is
validated against PFE/MRK/LLY. All entry points return {"ok": bool} /
dict | None and never raise.
"""

import json
import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

CLINICAL_TRIALS_ENGINE_ENABLED = os.getenv(
    "CLINICAL_TRIALS_ENGINE_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Sector substrings (case-insensitive) that gate the engine. ClinicalTrials.gov
# is meaningful only for pharma/biotech/medical-device names; for everyone
# else we skip the API call entirely.
_PHARMA_SECTORS = (
    "health",
    "pharma",
    "biotech",
    "medical",
    "life science",
    "drug",
)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _is_pharma_sector(sector: str | None) -> bool:
    s = (sector or "").lower()
    return any(k in s for k in _PHARMA_SECTORS)


def _resolve_sponsor_names(symbol: str, company_name: str | None) -> list[str]:
    """Best-effort: produce candidate lead-sponsor strings to try against
    CT.gov. Prefer the entity_resolution `fda_sponsor_names` list (already
    curated for pharma names like 'JANSSEN BIOTECH' → JNJ) and fall back to
    the company name. Returns ordered list, dedupe-preserving."""
    out: list[str] = []
    try:
        from .entity_resolution import resolve
        ent = resolve(symbol, company_name=company_name) or {}
        for n in ent.get("fda_sponsor_names") or []:
            if isinstance(n, str) and n.strip() and n not in out:
                out.append(n.strip())
    except Exception:
        pass
    if company_name and company_name not in out:
        out.append(company_name.strip())
    return out


def compute_clinical_signal(
    symbol: str,
    company_name: str | None,
    sector: str | None,
) -> dict | None:
    """Core compute: sector-gate, resolve sponsor name(s), query CT.gov, pick
    the candidate with the most trials, build a signal dict. No DB write.
    Returns None when the symbol isn't pharma, no sponsor name resolves, or
    no trials match."""
    if not _is_pharma_sector(sector):
        return None
    candidates = _resolve_sponsor_names(symbol, company_name)
    if not candidates:
        return None

    from ..integrations.clinical_trials import aggregate_signal

    best: dict | None = None
    best_total = -1
    for name in candidates[:3]:  # cap fan-out so we don't burn CT.gov budget
        try:
            sig = aggregate_signal(name)
        except Exception as e:
            log.debug("clinical_trials aggregate(%s, %s) failed: %s", symbol, name, e)
            continue
        if not sig:
            continue
        total = (
            (sig.get("phase3_active_count") or 0)
            + (sig.get("phase2_active_count") or 0)
            + (sig.get("phase1_active_count") or 0)
        )
        if total > best_total:
            best = sig
            best_total = total
    if best is None or best_total == 0:
        return None
    best["symbol"] = symbol.upper()
    best["note"] = _note(best)
    return best


def _note(s: dict) -> str:
    """Build a one-line LA-prompt summary. Mentions phase counts and any
    near-term Phase 3 readouts."""
    bits: list[str] = []
    p3a = s.get("phase3_active_count") or 0
    p2a = s.get("phase2_active_count") or 0
    p1a = s.get("phase1_active_count") or 0
    if p3a or p2a or p1a:
        bits.append(
            f"{p3a} Phase 3 / {p2a} Phase 2 / {p1a} Phase 1 active trials"
        )
    p3c = s.get("phase3_completions_12mo") or 0
    if p3c:
        bits.append(f"{p3c} Phase 3 primary-completion within 12mo")
    p2c = s.get("phase2_completions_12mo") or 0
    if p2c:
        bits.append(f"{p2c} Phase 2 primary-completion within 12mo")
    return "; ".join(bits) if bits else "no active clinical-trial signal"


def run_clinical_trials_refresh(
    profiles: list[dict],
    region: str = "us",
) -> dict:
    """Batch refresh. `profiles`: list of {symbol, company_name, sector}.
    Persists each non-None signal to clinical_trial_signals. Sector-gating
    happens inside compute_clinical_signal so callers can pass the whole
    coverage universe."""
    if not CLINICAL_TRIALS_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written = 0
    skipped_sector = 0
    skipped_no_data = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for p in profiles or []:
                sym = (p.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                if not _is_pharma_sector(p.get("sector")):
                    skipped_sector += 1
                    continue
                sig = compute_clinical_signal(
                    sym, p.get("company_name"), p.get("sector")
                )
                if not sig:
                    skipped_no_data += 1
                    continue
                conn.execute(text("""
                    INSERT INTO clinical_trial_signals
                      (symbol, region, sponsor_name,
                       phase3_active_count, phase2_active_count,
                       phase1_active_count,
                       phase3_completions_12mo, phase2_completions_12mo,
                       notable_trials, note, sources, run_ts)
                    VALUES (:s, :r, :sponsor,
                            :p3a, :p2a, :p1a,
                            :p3c, :p2c,
                            :notable, :note, :src, :ts)
                """), {
                    "s": sym,
                    "r": region,
                    "sponsor": sig.get("sponsor_name"),
                    "p3a": sig.get("phase3_active_count"),
                    "p2a": sig.get("phase2_active_count"),
                    "p1a": sig.get("phase1_active_count"),
                    "p3c": sig.get("phase3_completions_12mo"),
                    "p2c": sig.get("phase2_completions_12mo"),
                    "notable": json.dumps(sig.get("notable_trials") or []),
                    "note": sig.get("note"),
                    "src": json.dumps(sig.get("sources") or []),
                    "ts": _now_iso(),
                })
                written += 1
            conn.commit()
        return {
            "ok": True,
            "written": written,
            "skipped_sector": skipped_sector,
            "skipped_no_data": skipped_no_data,
        }
    except Exception as e:
        log.exception("run_clinical_trials_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_clinical_signal(symbol: str, region: str = "us") -> dict | None:
    """Read the latest cached clinical-trial signal for the briefing.
    None-safe."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM clinical_trial_signals "
                "WHERE symbol = :s AND region = :r "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
        if not row:
            return None
        m = dict(row._mapping)
        # JSONB columns auto-decode to dict/list; TEXT columns (sqlite) need a
        # cheap json.loads. Tolerate both.
        def _maybe_parse(v: Any) -> Any:
            if v is None or isinstance(v, (dict, list)):
                return v
            try:
                return json.loads(v)
            except Exception:
                return v
        return {
            "symbol": m.get("symbol"),
            "sponsor_name": m.get("sponsor_name"),
            "phase3_active_count": m.get("phase3_active_count"),
            "phase2_active_count": m.get("phase2_active_count"),
            "phase1_active_count": m.get("phase1_active_count"),
            "phase3_completions_12mo": m.get("phase3_completions_12mo"),
            "phase2_completions_12mo": m.get("phase2_completions_12mo"),
            "notable_trials": _maybe_parse(m.get("notable_trials")) or [],
            "note": m.get("note"),
            "as_of": m.get("run_ts").isoformat()
                if hasattr(m.get("run_ts"), "isoformat") else str(m.get("run_ts")),
        }
    except Exception as e:
        log.warning("fetch_clinical_signal(%s) failed: %s", symbol, e)
        return None
