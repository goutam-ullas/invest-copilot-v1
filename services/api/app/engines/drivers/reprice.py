"""Reprice on the user's own driver values (driver-model plan, Phase 4).

The user sets the two or three drivers they have a view on; every other driver
stays at trend; the DCF reprices. Stance is DERIVED from the reprice against
today's price by a stated rule, and the user may override it with a reason.
Deterministic; the same kernel as the consultation.
"""
from __future__ import annotations

import logging
from typing import Any

from . import values as V
from .store import latest_structure

log = logging.getLogger(__name__)

STANCE_BAND = 0.15   # +-15% of spot: hold; above: add; below: trim


def derive_stance(price: float | None, spot: float | None) -> tuple[str | None, str]:
    if not price or not spot:
        return None, "no price to derive a stance from"
    vs = price / spot - 1.0
    if vs > STANCE_BAND:
        return "add", f"your values reprice {vs:+.0%} above today's price (beyond +{STANCE_BAND:.0%})"
    if vs < -STANCE_BAND:
        return "trim", f"your values reprice {vs:+.0%} below today's price (beyond -{STANCE_BAND:.0%})"
    return "hold", f"your values reprice {vs:+.0%} of today's price (within +-{STANCE_BAND:.0%})"


def reprice(symbol: str, user_values: dict[str, float], region: str = "us", *, conn=None) -> dict[str, Any]:
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = latest_structure(conn, sym, region)
        if not row:
            return {"ok": False, "reason": "no structure"}
        structure = row["structure"]
        ctx = V.pricing_context(sym, conn, region)
        ctx = V.enrich_pricing_context(sym, conn, structure, ctx, region)
        if not ctx:
            return {"ok": False, "reason": "no DCF inputs for this name"}
        table = V.build_table(sym, conn, structure, ctx, region)
        eff = table.get("effective_structure") or structure
        trend = dict(table["trend_paths"])
        ids = {d["id"] for d in V.M.all_drivers(eff)} | set(trend)
        applied, ignored = {}, {}
        for did, v in (user_values or {}).items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                ignored[did] = "not a number"; continue
            if did not in ids:
                ignored[did] = "not a driver of this structure"; continue
            if (table["drivers"].get(did) or {}).get("trend", {}).get("unpriceable"):
                ignored[did] = "unpriceable until observed"; continue
            unit = ((table["drivers"].get(did) or {}).get("unit")) or "pct"
            trend[did] = V.fade_path(fv, ctx, unit)
            applied[did] = fv
        price = V.price_drivers(ctx, eff, trend)
        stance, why = derive_stance(price, ctx.get("spot"))
        return {"ok": True, "symbol": sym, "price": price, "spot": ctx.get("spot"),
                "vs_spot": (price / ctx["spot"] - 1.0) if price and ctx.get("spot") else None,
                "at_trend": table.get("trend_price"), "applied": applied, "ignored": ignored,
                "stance": stance, "stance_basis": why,
                "basis": "a growth value is your first-year rate, fading to the long run as trend does; a margin holds; "
                         "every other driver at trend; the same kernel as the consultation"}
    except Exception as e:
        log.exception("reprice(%s): %s", sym, e)
        return {"ok": False, "error": str(e)[:200]}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass
