"""Driver sensitivities: shock a business quantity by its own history and
propagate through the arithmetic (driver-model plan, Phase 3).

Replaces the lever tornado's uniform relative shock. The shock is one
standard deviation of the driver's observations when at least eight exist;
otherwise an archetype default, and the basis says which. Both legs are
priced with every other driver at trend.
"""
from __future__ import annotations

import logging
import statistics as st
from typing import Any

from sqlalchemy import text

from .values import HORIZON, price_drivers

log = logging.getLogger(__name__)

DEFAULT_SHOCK = {"pct": 0.05, "ratio": 0.02}     # absolute, in the driver's unit
MAX_SHOCK = {"pct": 0.12, "ratio": 0.15}          # absolute cap; wider shocks stop being local sensitivities
MIN_OBS_FOR_SD = 8
SHOCK_WINDOW = 12                                 # the newest quarterly prints the shock is drawn from


def shock_for(driver: dict, obs: list[dict]) -> tuple[float, str]:
    """One standard deviation of the driver's own recent history. The window
    is the newest SHOCK_WINDOW quarterly prints, not the whole history: a
    history that spans a regime break (UBER's 2019 losses beside its 2026
    margins) gave a 35-point margin shock and a sub-line that priced the model
    between $36 and $86 (2026-09-13)."""
    unit = driver.get("unit") or "pct"
    q = sorted((o for o in obs if o.get("cadence") == "quarterly" and o.get("period_end")), key=lambda o: o["period_end"])
    vals = [o["value"] for o in q] or [o["value"] for o in obs]
    if len(vals) >= MIN_OBS_FOR_SD:
        window = vals[-SHOCK_WINDOW:]
        sd = st.pstdev(window)
        if sd > 0:
            cap = MAX_SHOCK.get(unit)
            if cap is not None and sd > cap:
                return cap, (
                    f"capped local shock ({cap:+.0%} absolute); newest {len(window)} quarterly prints "
                    f"have {sd:+.0%} sd, too wide for a local sensitivity"
                    + (f" (of {len(vals)})" if len(vals) > len(window) else "")
                )
            return sd, f"1 sd of the newest {len(window)} quarterly prints" + (f" (of {len(vals)})" if len(vals) > len(window) else "")
    return DEFAULT_SHOCK.get(unit, 0.05), (f"archetype default ({DEFAULT_SHOCK.get(unit, 0.05):+.0%} absolute); "
                                           f"{len(vals)} observations, fewer than {MIN_OBS_FOR_SD}")


def measure(ctx: dict, structure: dict, table: dict, obs: dict[str, list[dict]]) -> list[dict]:
    from .model import all_drivers
    trend = table["trend_paths"]
    base = table.get("trend_price")
    eff = table.get("effective_structure") or structure
    out = []
    drivers = list(all_drivers(structure)) + [{"id": c["carrier"], "unit": "pct", "kind": "growth", "carrier": True}
                                              for c in (table.get("carried") or {}).values() if c.get("carrier")]
    for d in drivers:
        did = d["id"]
        size, basis = shock_for(d, obs.get(did, []))
        tp = trend.get(did) or [None] * HORIZON
        row = (table.get("drivers") or {}).get(did) or {}
        if row.get("trend", {}).get("unpriceable"):
            out.append({"driver_id": did, "shock_size": size, "shock_basis": basis, "price_up": None, "price_down": None,
                        "unavailable": "unpriceable until observed"})
            continue
        if any(x is None for x in tp) or base is None:
            out.append({"driver_id": did, "shock_size": size, "shock_basis": basis, "price_up": None, "price_down": None,
                        "unavailable": "no trend path to shock"})
            continue
        up = dict(trend); up[did] = [x + size for x in tp]
        dn = dict(trend); dn[did] = [x - size for x in tp]
        p_up, p_dn = price_drivers(ctx, eff, up), price_drivers(ctx, eff, dn)
        entry = {"driver_id": did, "shock_size": size, "shock_basis": basis, "price_up": p_up, "price_down": p_dn}
        if p_up is not None and p_dn is not None and base:
            entry["up_pct"] = (p_up / base - 1.0)
            entry["down_pct"] = (p_dn / base - 1.0)
            entry["span_pct"] = abs(entry["up_pct"]) + abs(entry["down_pct"])
        out.append(entry)
    out.sort(key=lambda e: -(e.get("span_pct") or 0))
    return out


def persist(conn, symbol: str, model_version: int, rows: list[dict], region: str = "us") -> int:
    sym = symbol.upper()
    conn.execute(text("DELETE FROM driver_sensitivities WHERE symbol = :s AND region = :r AND model_version = :v"),
                 {"s": sym, "r": region, "v": model_version})
    n = 0
    for r in rows:
        conn.execute(text("""INSERT INTO driver_sensitivities (symbol, region, model_version, driver_id, shock_size, shock_basis, price_up, price_down)
                              VALUES (:s, :r, :v, :d, :size, :basis, :up, :dn)"""),
                     {"s": sym, "r": region, "v": model_version, "d": r["driver_id"], "size": float(r["shock_size"]),
                      "basis": r["shock_basis"], "up": r.get("price_up"), "dn": r.get("price_down")})
        n += 1
    conn.commit()
    return n
