"""Reusable live re-blend service (Interactive Valuation).

The blend math used to live inline in the `POST /engines/valuation/blend`
route. It is now a pure function here so BOTH the route (Pro-gated) and the
copilot `whatif_valuation` tool can reuse the *exact same* anchored re-blend
without duplicating the arithmetic.

`compute_blend()` reads the analyst's persisted per-method scenario prices
from `analyst_research.checklist_json` and re-blends them via the SAME
analyze-time helper (`analyst_tools._blend_scenario_valuations`). Modes:

  - ``reweight``      — new method weights (zero model runs)
  - ``reprobability`` — new scenario odds (zero model runs)
  - ``reassume``      — re-run only the DCF method per edited scenario from
                        the user's assumption overrides (one DCF per scenario),
                        anchored at the method level, then re-blend.

Anchoring: every scenario returns ``blended_price`` (the raw live recompute)
AND ``display_price`` = persisted_blended × (live_blend / analyst_blend) so an
unchanged input reads EXACTLY the analyst base (anchor_ratio == 1.0) and only
relative moves show.

Pure — no FastAPI. Raises ``BlendNotFound`` when the symbol has no Lead
Analyst valuation on file (callers map that to a 404 / friendly message).
Never raises for ordinary failures — returns ``{"ok": False, ...}``.
"""
from __future__ import annotations

import json as _json
import logging
from typing import Any

log = logging.getLogger(__name__)


class BlendNotFound(Exception):
    """No Lead Analyst valuation on file for the requested symbol."""

    def __init__(self, symbol: str):
        self.symbol = symbol
        super().__init__(f"No Dawo Research valuation on file for {symbol}.")


def _load_json(v: Any) -> dict:
    if not v:
        return {}
    if isinstance(v, dict):
        return v
    try:
        return _json.loads(v) if isinstance(v, str) else {}
    except Exception:
        return {}


def compute_blend(
    symbol: str,
    mode: str = "reweight",
    method_weights: dict | None = None,
    probabilities: dict | None = None,
    scenarios: dict | None = None,
    driver_overrides: dict | None = None,
) -> dict:
    """Live re-blend of persisted per-method scenario prices.

    Args:
        symbol: ticker.
        mode: 'reweight' | 'reprobability' | 'reassume'.
        method_weights: {dcf, forward_pe, peer, consensus_pt, peg} fractions.
        probabilities: {bull, base, bear} fractions.
        scenarios: reassume payload {scenario: {assumption_overrides: {...}}}.
        driver_overrides: catalyst-layer payload {driver_name: probability 0-1}.
            ADDITIVE EV overlay applied AFTER the blend — reuses the SAME
            `driver_ev.compute_driver_ev_view` math the driver-compare route
            calls. STRICTLY gated on a non-empty dict: when absent/empty the
            output is byte-identical to today's (the EV delta is purely
            additive). Lets the Idea Lab unify all four edit layers (weights +
            odds + assumptions + catalysts) into ONE composed expected price.

    Returns the blend result dict. Raises BlendNotFound when no verdict exists.
    """
    from .analyst_tools import (
        _blend_scenario_valuations,
        _normalize_method_weights,
        _probability_weight_scenarios,
    )
    from ..db import get_engine
    from sqlalchemy import text
    from .expectations import read_pref

    symbol = (symbol or "").upper()
    mode = (mode or "reweight").lower()

    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT checklist_json FROM analyst_research "
            f"WHERE symbol = :s AND {read_pref.mv_filter()} "
            f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
        ), {"s": symbol}).fetchone()
        if not row:
            raise BlendNotFound(symbol)
        ck = _load_json(row._mapping["checklist_json"])

        price_row = conn.execute(text(
            "SELECT close FROM market_price_daily WHERE symbol = :s "
            "ORDER BY ts DESC LIMIT 1"
        ), {"s": symbol}).fetchone()
        current_price = float(price_row._mapping["close"]) if price_row else None

    # Persisted scenario data. Prefer the deterministic full per-method
    # capture; fall back to the LLM-echoed subset on older rows.
    full = ck.get("per_scenario_method_prices_full")
    psmp = ck.get("per_scenario_method_prices")  # LLM subset fallback
    persisted_blended = ck.get("per_scenario_blended_prices") or {}
    frame = ck.get("modeling_frame") or {}
    analyst_weights = _normalize_method_weights(frame.get("valuation_method_weights"))
    stored_probs = ck.get("scenario_probabilities") or None

    # Active inputs — honor explicit overrides whenever they are provided (so
    # the NL what-if path can combine a reassume edit with weight/probability
    # overrides in ONE call), else the analyst's own. The DCF re-run below
    # stays gated on mode == 'reassume', so pure reweight/reprobability remain
    # zero-model-run.
    if isinstance(probabilities, dict) and probabilities:
        active_probs = probabilities
    else:
        active_probs = stored_probs
    if isinstance(method_weights, dict) and method_weights:
        live_weights = _normalize_method_weights(method_weights)
    else:
        live_weights = analyst_weights

    note: str | None = None

    def _methods_for_scenario(scen: str) -> tuple[dict, float]:
        """{method: price} + optionality $/share for a scenario, from the
        persisted data. Prefers per_scenario_method_prices_full; falls back
        to the LLM-echoed subset (no optionality on that path)."""
        if isinstance(full, dict) and isinstance(full.get(scen), dict):
            e = full[scen]
            m = {
                "dcf": e.get("dcf_price"),
                "forward_pe": e.get("forward_pe_price"),
                "peer": e.get("peer_price"),
                "consensus_pt": e.get("consensus_pt_price"),
            }
            try:
                opt = float(e.get("optionality_added") or 0.0)
            except (TypeError, ValueError):
                opt = 0.0
            return {k: v for k, v in m.items() if v is not None}, opt
        if isinstance(psmp, dict) and isinstance(psmp.get(scen), dict):
            e = psmp[scen]
            m = {k: e.get(k) for k in ("dcf", "forward_pe", "peer", "consensus_pt")}
            return {k: v for k, v in m.items() if v is not None}, 0.0
        return {}, 0.0

    if not (isinstance(full, dict) and full) and not (isinstance(psmp, dict) and psmp):
        return {
            "ok": False,
            "error": "no_per_method_prices",
            "note": (
                "This valuation predates per-method price persistence, so "
                "live reweighting isn't available for it yet. Re-run the "
                "analysis to enable interactive weights."
            ),
        }
    if not (isinstance(full, dict) and full) and isinstance(psmp, dict) and psmp:
        note = "limited_methods: using the analyst's echoed method subset (no optionality)."

    # reassume (Phase 3): recompute the DCF method per scenario from the
    # user's assumption overrides. Anchor at the METHOD level — apply the
    # fractional DCF change (live/analyst) to the PERSISTED dcf price — so a
    # no-change edit reblends to exactly the analyst base and only the DCF
    # leg moves. Other methods stay persisted (Phase 4 re-runs them too).
    dcf_ratio: dict[str, float] = {}
    if mode == "reassume" and scenarios and isinstance(scenarios, dict):
        try:
            from .forward_model import (
                _extract_historical, _compute_wacc, _project_scenario,
            )
            from .consensus_engine import fetch_consensus_signals
            with eng.connect() as conn2:
                historical = _extract_historical(symbol, conn2)
                market_cap = 1e10
                try:
                    mc_row = conn2.execute(text(
                        "SELECT market_cap AS mc FROM screen_results "
                        "WHERE symbol = :s AND market_cap IS NOT NULL "
                        "ORDER BY run_ts DESC LIMIT 1"
                    ), {"s": symbol}).fetchone()
                    if mc_row and mc_row._mapping["mc"]:
                        market_cap = float(mc_row._mapping["mc"])
                except Exception:
                    pass
                base_wacc = (
                    _compute_wacc(symbol, conn2, market_cap).get("wacc", 0.09)
                    if historical else 0.09
                )
            consensus = fetch_consensus_signals(symbol) if historical else None
            if historical:
                for scen, sd in scenarios.items():
                    if scen not in ("bear", "base", "bull"):
                        continue
                    ov = (sd or {}).get("assumption_overrides") or {}
                    if not ov:
                        continue
                    a: dict = {}
                    if "revenue_growth_cagr" in ov:
                        a[f"growth_{scen}"] = ov["revenue_growth_cagr"]
                    if "margin_y5" in ov:
                        a["margin_y5"] = ov["margin_y5"]
                    if "exit_multiple" in ov:
                        a["exit_multiple"] = ov["exit_multiple"]
                    if "terminal_growth" in ov:
                        a["terminal_growth"] = ov["terminal_growth"]
                    # Full-numeric DCF inputs — read directly from the
                    # assumptions dict by the kernel (override-preferring).
                    for _k in ("tax_rate", "capex_pct", "nwc_pct", "net_debt", "diluted_shares"):
                        if ov.get(_k) is not None:
                            a[_k] = ov[_k]
                    # Per-year arrays are kernel kwargs, not assumptions-dict keys.
                    _growth_path = ov.get("growth_path") if isinstance(ov.get("growth_path"), list) else None
                    _margin_path = ov.get("margin_path") if isinstance(ov.get("margin_path"), list) else None
                    wacc = ov.get("wacc_override", base_wacc)
                    live = _project_scenario(
                        historical=historical, scenario=scen,
                        consensus_anchor=consensus, wacc=wacc, assumptions=a or None,
                        growth_path=_growth_path, margin_path=_margin_path,
                    )
                    base = _project_scenario(
                        historical=historical, scenario=scen,
                        consensus_anchor=consensus, wacc=base_wacc, assumptions=None,
                    )
                    lp = live.get("implied_price") or live.get("implied_price_per_share")
                    bp = base.get("implied_price") or base.get("implied_price_per_share")
                    if lp and bp and bp > 0:
                        dcf_ratio[scen] = float(lp) / float(bp)
        except Exception as e:
            log.warning("compute_blend reassume DCF recompute failed for %s: %s", symbol, e)

    per_scenario: dict[str, Any] = {}
    live_blended: dict[str, float] = {}
    anchor_ratio_by_scenario: dict[str, float] = {}
    for scen in ("bear", "base", "bull"):
        methods, opt_vps = _methods_for_scenario(scen)
        if not methods:
            continue
        # Live blend at the user's weights (the analyze-time helper verbatim).
        # reassume: the persisted DCF price is scaled by the assumption-edit
        # ratio for the LIVE blend only; the analyst (anchor) blend keeps the
        # persisted methods so display moves solely by the user's edit.
        live_methods = dict(methods)
        if scen in dcf_ratio and live_methods.get("dcf") is not None:
            live_methods["dcf"] = live_methods["dcf"] * dcf_ratio[scen]
        blend = _blend_scenario_valuations(
            live_methods, weights=live_weights, optionality_value_per_share=opt_vps,
        )
        live_price = blend.get("blended_price")
        # Anchor denominator: re-blend the SAME per-method prices at the
        # analyst's stored weights. The ratio cancels any live-vs-analyze
        # calibration offset so unchanged weights read the persisted base.
        analyst_price = _blend_scenario_valuations(
            methods, weights=analyst_weights, optionality_value_per_share=opt_vps,
        ).get("blended_price")
        persisted = persisted_blended.get(scen)
        if isinstance(persisted, (int, float)) and analyst_price and live_price:
            ratio = live_price / analyst_price
            display_price = round(float(persisted) * ratio, 2)
        else:
            ratio = 1.0
            display_price = round(live_price, 2) if live_price else None
        anchor_ratio_by_scenario[scen] = round(ratio, 4)
        if live_price:
            live_blended[scen] = live_price
        per_scenario[scen] = {
            "methods": blend.get("methods"),
            "blended_price": live_price,
            "display_price": display_price,
        }

    if not per_scenario:
        return {
            "ok": False,
            "error": "no_per_method_prices",
            "note": note or "No per-scenario method prices to blend.",
        }

    # Probability-weight. `display_*` rolls up the anchored display prices
    # (consistent with the per-scenario boxes the user sees); `expected_price`
    # rolls up the raw live blend for reference.
    name_to_display = {
        s: per_scenario[s]["display_price"]
        for s in per_scenario
        if per_scenario[s]["display_price"] is not None
    }
    pw_display = _probability_weight_scenarios(name_to_display, active_probs, current_price)
    pw_live = _probability_weight_scenarios(live_blended, active_probs, current_price)

    display_expected_price = pw_display.get("expected_price")
    live_expected_price = pw_live.get("expected_price")

    # Catalyst layer (additive) — apply the driver-EV overlay ON TOP of the
    # composed (weights + odds + assumptions) expected price. STRICTLY gated on a
    # non-empty dict so the empty/absent path is byte-identical to today's
    # output. Reuses the SAME `compute_driver_ev_view` math the driver-compare
    # route uses; anchored at the post-blend expected price, so a no-change odds
    # set adds exactly $0. The per-scenario ladder is intentionally NOT moved
    # (the EV swing is a portfolio-of-catalysts effect, not a scenario re-run) —
    # driver-only edits move `expected` but leave bear/base/bull at the blend.
    driver_ev_delta = 0.0
    if isinstance(driver_overrides, dict) and driver_overrides:
        try:
            from .driver_ev import compute_driver_ev_view
            drivers = ck.get("narrative_sensitivity") or []
            ev = compute_driver_ev_view(display_expected_price, drivers, driver_overrides)
            if ev.get("ok"):
                driver_ev_delta = float(ev.get("total_delta") or 0.0)
                if driver_ev_delta and display_expected_price is not None:
                    display_expected_price = round(float(display_expected_price) + driver_ev_delta, 2)
                if driver_ev_delta and live_expected_price is not None:
                    live_expected_price = round(float(live_expected_price) + driver_ev_delta, 2)
        except Exception as e:
            log.warning("compute_blend driver_overrides overlay failed for %s: %s", symbol, e)
            driver_ev_delta = 0.0

    return {
        "ok": True,
        "symbol": symbol,
        "mode": mode,
        "per_scenario": per_scenario,
        "expected_price": live_expected_price,
        "display_expected_price": display_expected_price,
        "risk_reward_ratio": pw_display.get("risk_reward_ratio"),
        "upside_pct": pw_display.get("upside_pct"),
        "downside_pct": pw_display.get("downside_pct"),
        "probability_weights": pw_display.get("probability_weights"),
        "weights_used": live_weights,
        "analyst_weights": analyst_weights,
        "anchor_ratio_by_scenario": anchor_ratio_by_scenario,
        "driver_ev_delta": driver_ev_delta,
        "current_price": current_price,
        "note": note,
    }
