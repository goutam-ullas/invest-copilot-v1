"""Levers carry the numbers. Drivers act through them.

The engine used to attach a magnitude to each NAMED DRIVER, taken from the model
input that driver mapped to. Since there are five inputs and eight or so
drivers, every driver sharing an input received the same number — export
control escalation and an inference demand wave both sized at 1.8% on NVDA,
because both were mapped to terminal growth. They are the same size because
they share a lever, not because they are comparably consequential.

Which is an attribution error, not a presentation problem. Ask what can be
defended:

    the DCF and its inputs .................... defensible
    the elasticity of the DCF to an input ..... defensible, given a stated shock
    the mapping driver -> input ............... a model JUDGEMENT, unverified
    the magnitude of a DRIVER ................. not defensible at all

So the number goes on the lever, which owns it, and the drivers are listed as
acting through it. The model's mapping claim becomes visible and arguable
instead of buried in a `maps_to` field nobody sees.

Three things this fixes structurally rather than guarding against:

  * DOUBLE COUNTING. Composition runs over levers, so two same-direction
    drivers on one input can no longer multiply that input's move twice.
  * A ZERO THAT READ AS IRRELEVANCE. A lever whose shock lands outside the
    model's own bounds reports that, by name, rather than 0.0%.
  * FALSE PRECISION, without anyone having to read a disclaimer.

Engine pattern: returns a dict, never raises.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

LEVERS = ("base_growth", "margin_y5", "terminal_growth", "exit_multiple", "wacc")

LABELS = {
    "base_growth": "Company revenue growth",
    "margin_y5": "EBITDA margin",
    "terminal_growth": "Terminal growth",
    "exit_multiple": "Exit multiple",
    "wacc": "Cost of capital",
}


def _clamped_reason(lever: str, before: float, after: float) -> str | None:
    """Name the bound a shock ran into, when it ran into one."""
    if lever != "base_growth":
        return None
    try:
        from .forward_model import GROWTH_CAPS
        lo, hi = GROWTH_CAPS.get("base", (-0.10, 0.40))
    except Exception:
        return None
    def _eff(v: float) -> float:
        return max(lo, min(hi, v))
    if abs(_eff(before) - _eff(after)) < 1e-12:
        side = "above" if before > hi else ("below" if before < lo else "at")
        return (f"this model caps base-case growth at {hi * 100:.0f}%, and "
                f"{before * 100:.1f}% is {side} it — the projection cannot "
                f"respond to a change here")
    return None


def measure(symbol: str, conn: Any, *, profile: str = "calibrated") -> dict:
    """Every lever's response, with the shock that produced it. Never raises."""
    try:
        from .forward_model import _extract_historical, _compute_wacc, _project_scenario
        from .analyst_tools import _fetch_market_cap
        from .lever_shocks import shock_for, apply_shock, UNIFORM_RELATIVE

        sym = symbol.strip().upper()
        hist = _extract_historical(sym, conn)
        if not hist:
            return {"ok": False, "reason": "no_dcf_inputs"}
        mcap = _fetch_market_cap(sym, conn)
        wacc_info = _compute_wacc(sym, conn, mcap, historical=hist) or {}
        base_wacc = wacc_info.get("wacc")
        if not base_wacc:
            return {"ok": False, "reason": "no_wacc"}

        base_price = (_project_scenario(hist, "base", None, wacc=base_wacc)
                      or {}).get("implied_price")
        if not base_price or base_price <= 0:
            return {"ok": False, "reason": "no_baseline"}

        def _shocked(lever: str, sign: int) -> tuple[float | None, str | None]:
            h = dict(hist)
            overrides: dict[str, Any] = {}
            wacc = float(base_wacc)
            shock = (shock_for(lever, hist) if profile == "calibrated"
                     else {"size": UNIFORM_RELATIVE, "unit": "relative"})
            clamp_note = None
            if lever == "base_growth":
                cur = h.get("rev_cagr_5y") or 0.05
                new = apply_shock(cur, shock, sign)
                clamp_note = _clamped_reason(lever, cur, new)
                h["rev_cagr_5y"] = new
            elif lever == "margin_y5":
                cur = h.get("ebitda_margin_latest") or 0.15
                h["ebitda_margin_latest"] = apply_shock(cur, shock, sign)
                h["ebitda_margin_avg"] = apply_shock(
                    h.get("ebitda_margin_avg") or cur, shock, sign)
            elif lever == "terminal_growth":
                from .analyst_tools import _baseline_terminal_growth
                cur = _baseline_terminal_growth(hist)
                overrides["terminal_growth"] = max(0.0, apply_shock(cur, shock, sign))
            elif lever == "exit_multiple":
                from .analyst_tools import _baseline_exit_multiple
                cur = _baseline_exit_multiple(hist)
                overrides["exit_multiple"] = max(1.0, apply_shock(cur, shock, sign))
            elif lever == "wacc":
                wacc = apply_shock(base_wacc, shock, sign)
            try:
                p = (_project_scenario(h, "base", None, wacc=wacc,
                                       assumptions=overrides or None)
                     or {}).get("implied_price")
            except Exception:
                p = None
            return p, clamp_note

        out = []
        for lever in LEVERS:
            shock = (shock_for(lever, hist) if profile == "calibrated"
                     else {"size": UNIFORM_RELATIVE, "unit": "relative",
                           "profile": "uniform",
                           "basis": "10% of its current value"})
            p_up, note_up = _shocked(lever, +1)
            p_dn, note_dn = _shocked(lever, -1)
            entry: dict[str, Any] = {
                "lever": lever,
                "label": LABELS.get(lever, lever),
                "shock": shock,
            }
            if p_up is None or p_dn is None:
                entry["unavailable"] = {"reason": "projection_failed"}
            elif note_up and note_dn:
                # Both legs pinned by the same bound. Reporting 0.0% here is
                # what made NVDA's growth read as irrelevant when the truth is
                # that the model cannot represent it.
                entry["unavailable"] = {"reason": "at_model_bound", "detail": note_up}
            else:
                entry["up_pct"] = round((p_up / base_price - 1.0) * 100.0, 2)
                entry["down_pct"] = round((p_dn / base_price - 1.0) * 100.0, 2)
                entry["span_pct"] = round(abs(entry["up_pct"]) + abs(entry["down_pct"]), 2)
                if note_up or note_dn:
                    entry["partial"] = {"reason": "at_model_bound",
                                        "detail": note_up or note_dn,
                                        "side": "up" if note_up else "down"}
            out.append(entry)

        return {"ok": True, "symbol": sym, "baseline_price": round(float(base_price), 2),
                "profile": profile, "levers": out}
    except Exception as e:
        log.warning("levers.measure(%s) failed: %s", symbol, e)
        return {"ok": False, "reason": "error", "error": str(e)}


def attach_drivers(levers: list[dict], drivers: list[dict] | None) -> list[dict]:
    """Group the model's named drivers under the lever each acts through.

    A driver whose `maps_to` is not a model input is returned separately by
    `unmapped()` — it is a real business driver we cannot price, which is a
    different thing from a bad one.
    """
    by_lever: dict[str, list[dict]] = {}
    for d in (drivers or []):
        if not isinstance(d, dict):
            continue
        mt = str(d.get("maps_to") or "").strip()
        if mt in LEVERS:
            by_lever.setdefault(mt, []).append({
                "name": d.get("name"),
                "direction": d.get("direction"),
                "mechanism": d.get("mechanism"),
                "probability_band": d.get("probability_band"),
            })
    out = []
    for lev in levers:
        out.append({**lev, "drivers": by_lever.get(lev["lever"], [])})
    return out


def unmapped(drivers: list[dict] | None) -> list[dict]:
    """Named drivers that act through no model input."""
    return [{"name": d.get("name"), "direction": d.get("direction"),
             "mechanism": d.get("mechanism")}
            for d in (drivers or [])
            if isinstance(d, dict) and str(d.get("maps_to") or "") not in LEVERS]
