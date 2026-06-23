# app/engines/model_export.py
"""Full valuation-model export — the Damodaran-style spreadsheet bridge.

Where `memo_export` turns a verdict into a narrative memo, this turns it into
the *full transparent model*: the year-by-year DCF projection, the WACC build-up,
the terminal-value decomposition, the bear/base/bull scenarios with their
assumptions, a sensitivity grid, and the reconciliation of the DCF up to Dawo's
blended/probability-weighted headline target.

The granular model is recomputed deterministically at export time (the same
fast `dcf-recalc` path the interactive sliders use — no LLM) from the verdict's
persisted per-scenario assumptions, via `_project_scenario(return_projection=True)`.

Always additive; never raises to the caller (returns None on failure).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

log = logging.getLogger(__name__)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _scenario_assumptions(psa: dict | None, scenario: str, base_assumptions: dict | None) -> dict:
    """Pull the drivers for one scenario from the verdict's per_scenario_assumptions,
    falling back to the base assumptions where a per-scenario value is absent."""
    a = (psa or {}).get(scenario) if isinstance(psa, dict) else None
    a = a if isinstance(a, dict) else {}
    base = base_assumptions or {}
    growth = _num(a.get("revenue_cagr")) if a.get("revenue_cagr") is not None else _num(a.get("growth"))
    margin = _num(a.get("ebitda_margin")) if a.get("ebitda_margin") is not None else _num(a.get("margin"))
    wacc = _num(a.get("wacc"))
    exit_mult = _num(a.get("exit_multiple"))
    # terminal growth is rarely per-scenario — inherit from the base block.
    tg = _num(base.get("terminal_growth"))
    return {
        "revenue_growth_cagr": growth,
        "margin_y5": margin,
        "wacc_override": wacc,
        "terminal_growth": tg,
        "exit_multiple": exit_mult,
        "rationale": a.get("rationale"),
    }


def _to_engine_assumptions(scenario: str, drivers: dict) -> dict:
    """Map canonical drivers → the `_project_scenario` assumptions dict
    (same mapping the dcf-recalc route uses)."""
    out: dict = {}
    if drivers.get("revenue_growth_cagr") is not None:
        out[f"growth_{scenario}"] = drivers["revenue_growth_cagr"]
    if drivers.get("margin_y5") is not None:
        out["margin_y5"] = drivers["margin_y5"]
    if drivers.get("exit_multiple") is not None:
        out["exit_multiple"] = drivers["exit_multiple"]
    if drivers.get("terminal_growth") is not None:
        out["terminal_growth"] = drivers["terminal_growth"]
    # Full-numeric DCF inputs — kernel reads these straight from the dict.
    for _k in ("tax_rate", "capex_pct", "nwc_pct", "net_debt", "diluted_shares"):
        if drivers.get(_k) is not None:
            out[_k] = drivers[_k]
    return out


# Inputs-sheet label → canonical override key (must match model_xlsx's drv_rows
# AND extra_rows). The bottom five are the full-numeric DCF inputs (Base column).
_INPUT_LABEL_TO_KEY = {
    "Revenue growth (CAGR)": "revenue_growth_cagr",
    "Operating margin (Y5)": "margin_y5",
    "Discount rate (WACC)": "wacc_override",
    "Terminal growth": "terminal_growth",
    "Exit multiple (EV/EBITDA)": "exit_multiple",
    "Tax rate": "tax_rate",
    "Capex (% of revenue)": "capex_pct",
    "ΔNWC (% of revenue)": "nwc_pct",
    "Net debt": "net_debt",
    "Diluted shares": "diluted_shares",
}


def parse_inputs_sheet(content: bytes) -> dict:
    """Read the BASE column of an uploaded model workbook's Inputs sheet into
    canonical override keys (the round-trip "file back"). Label-driven so it is
    robust to row shifts. Returns {} on any failure."""
    try:
        import io as _io
        from openpyxl import load_workbook
    except Exception as e:  # pragma: no cover
        log.warning("parse_inputs_sheet: openpyxl unavailable: %s", e)
        return {}
    try:
        wb = load_workbook(_io.BytesIO(content), data_only=True, read_only=True)
        if "Inputs" not in wb.sheetnames:
            return {}
        ws = wb["Inputs"]
        out: dict = {}
        for row in ws.iter_rows(min_row=2, max_row=20, min_col=1, max_col=3, values_only=True):
            label = row[0]
            base_val = row[2] if len(row) > 2 else None  # Base column
            if not label:
                continue
            key = _INPUT_LABEL_TO_KEY.get(str(label).strip())
            if key and isinstance(base_val, (int, float)):
                out[key] = float(base_val)
        return out
    except Exception as e:
        log.warning("parse_inputs_sheet failed: %s", e)
        return {}


def build_full_model(symbol: str, user_id: str | None = None,
                     user_overrides: dict | None = None) -> dict | None:
    """Assemble the complete, transparent valuation model for `symbol`.

    `user_overrides` (Tier-3 round-trip) is a canonical-key dict applied to the
    BASE scenario so an imported edited model reprices. Returns None when there
    is no verdict (404) or on any failure (graceful).
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        from .memo_export import _verdict, _build_sources, DISCLAIMER
        from .forward_model import (
            _extract_historical, _compute_wacc, _project_scenario,
        )
        from .consensus_engine import fetch_consensus_signals
        from ..db import get_engine
        from sqlalchemy import text
    except Exception as e:  # pragma: no cover - import guard
        log.warning("model_export imports failed: %s", e)
        return None

    v = _verdict(sym, user_id)
    if not v:
        return None

    reasoning = v.get("reasoning") or {}
    psa = reasoning.get("per_scenario_assumptions") or {}
    base_assumptions = v.get("base_assumptions") or {}
    verdict_scenarios = v.get("scenarios") or {}
    overrides = user_overrides or {}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            historical = _extract_historical(sym, conn)
            if not historical:
                return None
            row = conn.execute(text(
                "SELECT market_cap AS mc FROM screen_results WHERE symbol = :s "
                "AND market_cap IS NOT NULL ORDER BY run_ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
            market_cap = float(row._mapping["mc"]) if row else 1e10
            wacc_result = _compute_wacc(sym, conn, market_cap)
            base_wacc = wacc_result.get("wacc", 0.09)
            consensus = fetch_consensus_signals(sym)
            price_row = conn.execute(text(
                "SELECT close FROM market_price_daily WHERE symbol = :s ORDER BY ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
            current_price = float(price_row._mapping["close"]) if price_row else None

            scenarios: dict = {}
            for sc in ("bear", "base", "bull"):
                drivers = _scenario_assumptions(psa, sc, base_assumptions)
                if sc == "base" and overrides:
                    for k in ("revenue_growth_cagr", "margin_y5", "wacc_override",
                              "terminal_growth", "exit_multiple"):
                        if overrides.get(k) is not None:
                            drivers[k] = _num(overrides[k])
                eng_assume = _to_engine_assumptions(sc, drivers)
                scen_wacc = drivers.get("wacc_override")
                scen_wacc = scen_wacc if scen_wacc is not None else base_wacc
                try:
                    result = _project_scenario(
                        historical=historical,
                        scenario=sc,
                        consensus_anchor=consensus,
                        wacc=scen_wacc,
                        assumptions=eng_assume or None,
                        return_projection=True,
                    )
                except Exception as e:
                    log.warning("model_export _project_scenario(%s) failed for %s: %s", sc, sym, e)
                    continue
                vs = verdict_scenarios.get(sc) if isinstance(verdict_scenarios, dict) else None
                probability = (vs or {}).get("probability") if isinstance(vs, dict) else None
                scenarios[sc] = {
                    "probability": probability,
                    "wacc": round(scen_wacc, 4),
                    "drivers": drivers,
                    # The transparent DCF-only result of re-running this scenario.
                    # For the BASE case this ties to ~Dawo's headline; for bear/
                    # bull it is a pure-DCF archetype that is intentionally wider
                    # than Dawo's PUBLISHED scenario (which blends sell-side /
                    # peer / forward-PE). The published price is authoritative.
                    "projection": result.get("_projection"),
                    "dcf_implied": result.get("implied_price"),
                    "published_price": (vs or {}).get("price") if isinstance(vs, dict) else None,
                    "effective_tax_rate": result.get("effective_tax_rate"),
                    "capex_pct_revenue": result.get("capex_pct_revenue"),
                    "nwc_delta_pct_revenue": result.get("nwc_delta_pct_revenue"),
                    "share_dilution_annual": result.get("share_dilution_annual"),
                }

            if "base" not in scenarios:
                return None

            # Sensitivity grid (recomputed deterministically — base scenario,
            # 5 WACC × 5 terminal-growth). Self-contained; matches the engine.
            sens_wacc = [round(base_wacc + d, 4) for d in (-0.02, -0.01, 0.0, 0.01, 0.02)]
            sens_tg = [0.015, 0.02, 0.025, 0.03, 0.035]
            base_eng_assume = _to_engine_assumptions("base", scenarios["base"]["drivers"])
            grid: list[list] = []
            for w in sens_wacc:
                rowv = []
                for tg in sens_tg:
                    try:
                        rr = _project_scenario(
                            historical=historical, scenario="base",
                            consensus_anchor=consensus, wacc=w,
                            assumptions={**base_eng_assume, "terminal_growth": tg},
                        )
                        ip = rr.get("implied_price")
                        rowv.append(round(ip, 2) if ip is not None else None)
                    except Exception:
                        rowv.append(None)
                grid.append(rowv)
    except Exception as e:
        log.warning("model_export DB recompute failed for %s: %s", sym, e)
        return None

    # Base-case model parameters for the LIVE-FORMULA workbook (Tier 2). The
    # per-year growth/margin are seeded from the engine's exact path so the
    # unchanged formula model reproduces the engine's revenue/EBITDA; the
    # discount/FCF/terminal formulas are the transparent (simplified) DCF.
    _bs = scenarios["base"]
    _bp = _bs.get("projection") or {}
    _byears = _bp.get("years") or []
    _bterm = _bp.get("terminal") or {}
    _bbridge = _bp.get("bridge") or {}
    _rev0 = None
    if _byears:
        _y1 = _byears[0]
        _g1 = _y1.get("growth")
        if _y1.get("revenue") is not None and _g1 is not None and (1 + _g1) != 0:
            _rev0 = round(_y1["revenue"] / (1 + _g1), 0)
    base_model = {
        "rev0": _rev0,
        "n_years": len(_byears),
        "tax_rate": _bs.get("effective_tax_rate"),
        "capex_pct": _bs.get("capex_pct_revenue"),
        "nwc_pct": _bs.get("nwc_delta_pct_revenue"),
        "net_debt": _bbridge.get("net_debt"),
        "diluted_shares": _bbridge.get("diluted_shares"),
        "wacc": _bs.get("wacc"),
        "terminal_growth": (_bs.get("drivers") or {}).get("terminal_growth") or _bterm.get("terminal_growth"),
        "exit_multiple": _bterm.get("exit_multiple"),
        "tv_weight_gordon": _bterm.get("tv_weight_gordon"),
        "tv_weight_exit": _bterm.get("tv_weight_exit"),
        "years": [{"year": y.get("year"), "growth": y.get("growth"), "margin": y.get("margin")}
                  for y in _byears],
    }

    # Reconciliation: the PUBLISHED scenario prices are authoritative — each
    # blends the DCF with sell-side targets / peer regression / forward-P&E, and
    # they probability-weight to Dawo's headline. (A raw DCF re-run of bear/bull
    # is intentionally wider, so we do NOT use it for the headline.)
    headline = _num(v.get("expected_price"))
    prob_weighted = None
    pw_num, pw_den = 0.0, 0.0
    for sc, s in scenarios.items():
        p = _num(s.get("probability"))
        pp = _num(s.get("published_price"))
        if p is not None and pp is not None:
            pw_num += p * pp
            pw_den += p
    if pw_den > 0:
        prob_weighted = round(pw_num / pw_den, 2)

    return {
        "symbol": sym,
        "view": v.get("view"),
        "conviction": v.get("conviction_score"),
        "thesis_one_liner": v.get("thesis_one_liner"),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "currency": "USD",
        "current_price": current_price,
        "wacc_buildup": {
            "risk_free": wacc_result.get("risk_free"),
            "beta": wacc_result.get("beta"),
            "erp": wacc_result.get("erp"),
            "size_premium": wacc_result.get("size_premium"),
            "cost_of_equity": wacc_result.get("cost_of_equity"),
            "cost_of_debt": wacc_result.get("cost_of_debt_used") or wacc_result.get("cost_of_debt"),
            "equity_weight": wacc_result.get("equity_weight"),
            "debt_weight": wacc_result.get("debt_weight"),
            "effective_tax_rate": scenarios["base"].get("effective_tax_rate"),
            "wacc_method": wacc_result.get("wacc_method"),
            "wacc": wacc_result.get("wacc"),
        },
        "scenarios": scenarios,
        "blend": {
            "dcf_base_price": _num(scenarios["base"].get("dcf_implied")),
            "published_base_price": _num(scenarios["base"].get("published_price")),
            "probability_weighted_published": prob_weighted,
            "headline_target": headline,
            "upside_pct": _num(v.get("upside_pct")),
            "note": (
                "The DCF model on the projection sheet is the transparent base "
                "case. Dawo's PUBLISHED base scenario blends that DCF with "
                "sell-side price targets, forward P/E, PEG, and a peer "
                "regression; probability-weighting the bear/base/bull published "
                "scenarios gives the headline target. The bear/bull figures here "
                "are Dawo's published (blended) scenarios — a raw DCF would be "
                "wider."
            ),
        },
        "sensitivity": {
            "wacc_values": sens_wacc,
            "terminal_growth_values": sens_tg,
            "grid": grid,
        },
        "sources": _build_sources(v),
        "disclaimer": DISCLAIMER,
        "user_overrides": overrides or None,
        "base_model": base_model,
    }
