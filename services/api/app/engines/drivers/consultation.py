"""The consultation read (driver-model plan, Phase 3): one object the symbol
page renders. Structure, the driver table with six sources, sensitivities,
the variant perception, coverage, and the identity that admitted the model.
Deterministic; the only model call it can trigger is on-demand authoring
when DRIVER_AUTHOR_ON_DEMAND is on and the name has no structure.
"""
from __future__ import annotations

import logging
from typing import Any

from . import inversion as I
from . import sensitivity as S
from . import values as V
from .observations import coverage
from .structure_author import ensure_structure

log = logging.getLogger(__name__)


def consult(symbol: str, region: str = "us", *, conn=None, persist: bool = True) -> dict[str, Any]:
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = ensure_structure(sym, region, conn=conn)
        if not row:
            return {"ok": False, "symbol": sym, "reason": "no structure"}
        structure = row["structure"]
        ctx = V.pricing_context(sym, conn, region)
        if not ctx:
            return {"ok": False, "symbol": sym, "reason": "no DCF inputs for this name",
                    "structure": {"archetype": structure.get("archetype"), "status": row["status"], "version": row["version"]}}
        table = V.build_table(sym, conn, structure, ctx, region)
        variant = I.solve_all(ctx, structure, table)
        obs = V.observations(sym, conn, region)
        sens = S.measure(ctx, structure, table, obs)
        if persist:
            try:
                V.persist_values(conn, sym, row["version"], table, region)
                S.persist(conn, sym, row["version"], sens, region)
            except Exception as e:
                log.warning("consult(%s): persist failed: %s", sym, e)
                conn.rollback()
        return {"ok": True, "symbol": sym,
                "structure": {"archetype": structure.get("archetype"), "status": row["status"], "version": row["version"],
                              "authored_by": row.get("authored_by"), "reviewed_by": row.get("reviewed_by"),
                              "segments": structure.get("segments"), "margin_expr": structure.get("margin_expr"),
                              "collapsed": structure.get("collapsed") or [], "rationale": structure.get("rationale"),
                              "identity": row.get("identity")},
                "price": {"spot": ctx.get("spot"), "model_baseline": ctx.get("baseline_price"),
                          "at_trend": table.get("trend_price"), "wacc": ctx.get("wacc"), "terminal": ctx.get("terminal"),
                          "needs_common_growth_delta": table.get("common_growth_delta")},
                "carried": table.get("carried") or {},
                "drivers": table["drivers"],
                "sensitivities": sens,
                "variant_perception": variant,
                "coverage": coverage(sym, conn, region)}
    except Exception as e:
        log.exception("consult(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass
