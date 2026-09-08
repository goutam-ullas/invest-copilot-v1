"""What a material event does to the driver model (gap round after Phase 6).

A new filing or an earnings print refreshes the driver model's INPUTS, not
the Lead Analyst: KPI observations from every source, Seam B for any claim
not yet tagged, Seam C v2 if it is on. Bounded spend per name: Haiku per
document, Sonnet per new claim, at most one Opus call. Used by the
`driver.refresh` queue job and by the event-driven scheduler hook.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


def refresh_for_event(symbol: str, region: str = "us") -> dict[str, Any]:
    from .observations import refresh_driver_kpis
    from .tagging import tag_claims
    sym = symbol.upper()
    out: dict[str, Any] = {"symbol": sym}
    # The kernel's own inputs first: a beta older than the 45-day window falls
    # back to a volatility proxy, and a stale close prices against last week.
    try:
        from ..pipeline_orchestrator import _refresh_price
        out["price"] = bool(_refresh_price(sym, region))
    except Exception as e:
        out["price"] = f"failed: {str(e)[:80]}"
    try:
        from ..symbol_beta import compute_levered_beta
        b = compute_levered_beta(sym, region, persist=True) or {}
        out["beta"] = b.get("beta") if b.get("ok") else f"failed: {b.get('error')}"
    except Exception as e:
        out["beta"] = f"failed: {str(e)[:80]}"
    # The statement tables the observations are read from, before the reading.
    try:
        from .observations import refresh_statement_inputs
        out["statements"] = refresh_statement_inputs(sym, region)
    except Exception as e:
        out["statements"] = {"error": str(e)[:80]}
    out["kpis"] = refresh_driver_kpis(sym, region)
    # The watch series (official, via FRED): monthly data, three calls.
    try:
        from ...db import get_engine
        from .watches import refresh_all
        with get_engine().connect() as conn:
            out["watch_series"] = {k: v.get("ok") for k, v in refresh_all(conn).items()}
    except Exception as e:
        out["watch_series"] = {"error": str(e)[:80]}
    try:
        out["tags"] = (tag_claims(sym, region, run_model=True) or {}).get("counts")
    except Exception as e:
        out["tags"] = {"error": str(e)[:120]}
    try:
        from .case import CASE_V2, generate_for_symbol
        if CASE_V2:
            r = generate_for_symbol(sym, region) or {}
            out["case"] = {k: v for k, v in r.items() if k in ("ok", "cached", "leaks_caught", "reason")}
    except Exception as e:
        out["case"] = {"ok": False, "error": str(e)[:120]}
    out["ok"] = bool((out["kpis"] or {}).get("ok"))
    return out


def enqueue_refresh(symbols: list[str], region: str = "us", *, source: str = "event") -> int:
    """Queue one driver.refresh per name, idempotent per name and day."""
    from datetime import datetime, timezone
    from ...workers.durable_jobs import queue
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    n = 0
    for s in symbols:
        sym = str(s or "").strip().upper()
        if not sym:
            continue
        try:
            queue.submit(job_name="driver.refresh", fn=lambda sym=sym: refresh_for_event(sym, region),
                         payload={"symbol": sym, "region": region, "source": source}, max_attempts=2,
                         idempotency_key=f"driver.refresh:{sym}:{region}:{day}")
            n += 1
        except Exception as e:
            log.warning("enqueue_refresh(%s): %s", sym, e)
    return n
