# app/evals/assumption_formation.py
"""Track 1 — the ASSUMPTION-FORMATION variant-perception engine (deep-1B multi-step LLM alpha).

THESIS (founder-refined, docs/forecasting/analyst-desk-alpha-synthesis-v1.md + drifting-swimming-hopcroft
"CYCLE 3 STEP 0 -> Track 1"): the LLM's real alpha job is NOT judging model outputs (STEP 0 showed a fatter
single judge call DILUTES: base 1B orth-IC 0.084 -> deep-fed 0.020). It is forming BETTER-THAN-CONSENSUS
INPUTS/ASSUMPTIONS (growth/margin/durability) for a deterministic valuation model. A DCF is a commodity; the
edge is the assumptions. Variant perception, precisely = YOUR assumptions differ from the market's PRICED
assumptions (the reverse-DCF implied bar), defensibly, and the DIVERGENCE is the signal.

ARCHITECTURE (multi-step, cutoff-clean):
  1. DEEP PIT EVIDENCE (<= anchor): filings (Item 1A + MD&A) + structured extractions + guidance trajectory
     + the INDEPENDENT mosaic (evidence_pack: street/insider/13f/short/options/macro/news). Reuses
     variant_expectations._deep_evidence + evidence_pack.build_pack.
  2. ASSUMPTION FORMATION (the alpha step, cutoff-clean GPT-4o): given the evidence AND the market-implied
     bar, the LLM proposes its OWN calibrated {growth base/bull/bear, terminal margin, growth durability}
     with rationales + scenario probabilities. It forms INPUTS, it does not judge a price.
  3. DETERMINISTIC VALUATION (PIT, zero-LLM): the LLM driver vectors are run through the SAME PIT DCF kernel
     that produced the market-implied bar (expectations_inversion.implied_price on the anchor ctx) -> an
     independent fair value per scenario. Because the market bar and the LLM fair value share ONE ctx (rev0,
     margin, WACC, net-debt, shares as of the anchor), the WACC leak is COMMON-MODE and cancels in the
     divergence to first order.
  4. SIGNAL = EV-weighted value divergence (fair_value / spot - 1), convexity from the bull/bear value spread.

FIREWALL: all LLM judgment on cutoff-clean GPT-4o (gpt-4o-2024-08-06, ~Oct-2023 cutoff -> firewall intact on
2024-25 anchors), routed direct-OpenAI (variant_expectations._llm_chat). Everything PIT <= anchor. Scored
orthogonal-to-QV IC + convex L/S decile return + named/blind contamination, on the SAME easy_games cohort +
anchors as the validated +0.084 base 1B, so the head-to-head is apples-to-apples.

    python -m app.evals.assumption_formation audit          # Phase 1 PIT-feasibility gate (free-ish)
    python -m app.evals.assumption_formation smoke           # 1 name, 1 anchor (1 LLM call)
    python -m app.evals.assumption_formation pilot           # head-to-head vs base 1B (GATED spend)
"""
from __future__ import annotations

import json
import logging
import os

from ..db import get_engine
from . import alpha_phase_a as pa
from . import easy_games_universe as eg
from . import evidence_pack as ep
from . import variant_expectations as ve

log = logging.getLogger(__name__)

JUDGE_MODEL = "openai/gpt-4o"  # -> gpt-4o-2024-08-06 on the OpenAI-direct path, cutoff ~Oct-2023

# 2024 anchors: cutoff-clean (>2023-11) AND 365d realized well before today. Pilot uses 3; the powered
# ablation would extend to variant_expectations.ANCHORS_365_MONTHLY.
ANCHORS_PILOT = ("2024-03-01", "2024-06-03", "2024-09-03")


# ---------------------------------------------------------------------------
# Deterministic PIT valuation kernel — reconstruct the anchor ctx and re-price
# arbitrary driver vectors. The ctx-construction MIRRORS
# expectations_inversion._invert EXACTLY; the audit validates faithfulness by
# checking implied_price(market_drivers, ctx) ~= spot.
# ---------------------------------------------------------------------------

def build_pit_kernel(sym: str, conn, anchor: str, region: str = "us",
                     apply_fix: bool = False) -> dict | None:
    """Return a PIT re-pricing kernel for (sym, anchor):
        {ctx, spot, market_drivers, implied_5y_cagr, terminal_margin, margin_start, wacc, meta}
    or None if the name is not FCF-invertible at the anchor. `ctx` + implied_price re-price any driver vector.

    `apply_fix` (default False → byte-identical to the sealed kernel) is the per-call-site opt-in for the
    implied-growth-inflation channels. False by default so the sealed R1 forward-ledger seat + every eval
    caller (frontier/det_levers, adversarial_arm, forward_ledger, seat_v3, rank_ic) stay byte-identical
    without opting out; only read paths pass True. WHICH channels fire is still governed by the
    XE_INVERSION_* env flags (all default OFF).

    All inputs are anchor-bounded: fundamentals via forward_model._extract_historical(anchor_date=),
    spot via expectations_inversion._fetch_spot(anchor_date=) (px_on_or_before), WACC via _compute_wacc.
    The WACC's ERP/beta read current-date sources (documented common-mode leak — see module docstring)."""
    from ..engines.expectations import expectations_inversion as xe
    from ..engines.forward_model import (
        _extract_historical, _compute_wacc, WACC_TERMINAL_GROWTH_BASE,
        _DEFAULT_TAX_RATE, DCF_MIDYEAR_DISCOUNTING_ENABLED,
    )
    from ..engines.expectations import base_rate_engine as bre

    historical = _extract_historical(sym, conn, anchor_date=anchor)
    if historical is None:
        return None
    historical["_symbol"] = sym
    sector = historical.get("sector")
    skip, _methods = xe._sector_not_invertible(sector)
    if skip:
        return None
    spot = xe._fetch_spot(conn, sym, region, anchor_date=anchor)
    shares = historical.get("shares_outstanding")
    rev0 = historical.get("latest_revenue")
    if not spot or not shares or shares <= 0 or not rev0 or rev0 <= 0:
        return None

    market_cap = spot * shares
    wacc_info = _compute_wacc(sym, conn, market_cap, historical=historical)
    wacc = wacc_info["wacc"]
    # Mirror _invert's bond-proxy WACC compression (fix #3, gated OFF → 0.0 →
    # byte-identical). Common-mode with the market bar so the value divergence is
    # unaffected by the level fix. `apply_fix` is the per-call-site opt-in.
    _qwacc_comp = (xe.quality_wacc_compression(wacc_info.get("beta"), sector, historical)
                   if apply_fix else 0.0)
    if _qwacc_comp:
        wacc = max(wacc - _qwacc_comp, xe._QWACC_WACC_FLOOR)
    # DELEGATE to the engine. This used to read `ebitda_margin_avg` directly, so it
    # silently IGNORED Phase 0 fix A (XE_INVERSION_MARGIN_START_LATEST) — meaning a
    # kernel measured through this helper ran a DIFFERENT kernel from production,
    # and any A/B routed here would return a confident false null.
    margin_now = xe._margin_now(historical)
    g_term = min(WACC_TERMINAL_GROWTH_BASE, wacc - 0.01)
    capex_in = historical.get("capex_pct_rev_avg")
    capex_in = 0.04 if capex_in is None else max(0.0, min(0.18, capex_in))
    nwc_in = historical.get("nwc_delta_approx")
    nwc_in = 0.02 if nwc_in is None else max(-0.04, min(0.05, nwc_in))
    # Mirror _invert's buyback/dilution per-share bridge (env-gated, default OFF
    # → byte-identical). Both the market-implied bar AND the LLM repricing run on
    # this same ctx, so the fix stays common-mode in the value divergence.
    share_growth_in = (
        (historical.get("share_growth_annual") or 0.0)
        if (apply_fix and xe.XE_INVERSION_BUYBACK_ENABLED) else 0.0
    )
    exit_mult_in, tv_gordon_w_in = (
        xe.exit_multiple_ctx_params(historical, sector) if apply_fix else (None, 1.0)
    )
    # s2c / maint_pct are what fix C (XE_INVERSION_GROWTH_REINVESTMENT) needs. Omitted
    # here, `_Ctx` defaulted them to None and the reinvestment branch could never fire,
    # so this helper reported "no difference" for a flag it was structurally incapable
    # of exercising. Same failure shape as the margin read above: an instrument that
    # cannot see the thing it is measuring, reporting a clean null.
    _ic = historical.get("invested_capital")
    _rev_latest = historical.get("latest_revenue")
    s2c_in = ((float(_rev_latest) / float(_ic))
              if (_ic or 0) > 0 and (_rev_latest or 0) > 0 else None)
    ctx = xe._Ctx(
        rev0=rev0, margin_start=margin_now, capex=capex_in, nwc=nwc_in,
        s2c=s2c_in, maint_pct=historical.get("da_pct_rev"),
        tax=historical.get("effective_tax_rate") or _DEFAULT_TAX_RATE,
        net_debt=(historical.get("total_debt") or 0) - (historical.get("cash_and_equivalents") or 0),
        shares=shares, wacc=wacc, g_term=g_term, midyear=DCF_MIDYEAR_DISCOUNTING_ENABLED,
        share_growth=share_growth_in,
        exit_multiple=exit_mult_in, tv_gordon_weight=tv_gordon_w_in,
    )
    # FCF-invertibility guard (same as _invert): implied_price must be increasing in g0.
    _g_lo, _g_hi = xe._BOUNDS["g0"]
    _probe = {"g0": 0.05, "lam": 0.25, "mstar": margin_now, "T": 5.0}
    if margin_now <= 0 or not (xe.implied_price({**_probe, "g0": _g_hi}, ctx)
                               > xe.implied_price({**_probe, "g0": _g_lo}, ctx)):
        return None

    # Solve the market-implied driver vector (reuse the engine's regularized solver for faithfulness).
    breakpoints = bre.load_breakpoints(conn)
    cohort = bre.assign_cohort(historical, breakpoints)
    # The cohort-relative terminal-margin band is a READ-PATH channel, gated on
    # `apply_fix` like every other one. With apply_fix False the bounds are the
    # global `_BOUNDS` and this helper stays byte-identical to the sealed kernel
    # the R1 forward seat and the eval callers were measured on.
    margin_band = (xe.terminal_margin_band(margin_now, cohort, conn)
                   if apply_fix else None)
    bounds = xe.driver_bounds(margin_band) if margin_band else None
    mu, sigma = xe._driver_priors(historical, cohort, conn, bounds=bounds)
    drivers, price_check, method = xe._solve_regularized(ctx, spot, mu, sigma, bounds)
    residual = (price_check - spot) / spot if spot > 0 else None
    implied_5y = xe._implied_5y_cagr(drivers, ctx)
    return {
        "ctx": ctx, "spot": spot, "market_drivers": drivers,
        "implied_5y_cagr": implied_5y, "terminal_margin": drivers["mstar"],
        "margin_start": margin_now, "wacc": wacc, "g_term": g_term,
        "margin_band": margin_band, "cohort": cohort,
        "cohort_mu": mu, "cohort_sigma": sigma,
        "meta": {"sector": sector, "solve_method": method, "solve_residual": residual,
                 "shares": shares, "rev0": rev0, "market_cap": market_cap,
                 "beta": wacc_info.get("beta"), "risk_free": wacc_info.get("risk_free")},
    }


def reprice_cagr(kernel: dict, target_5y_cagr: float, terminal_margin: float | None = None) -> float:
    """Fair value per share for an assumption set expressed as (5y revenue CAGR, terminal margin).

    Holds the market-implied fade shape (lam, T) and bisects g0 so the resulting implied 5y CAGR matches
    `target_5y_cagr`; substitutes `terminal_margin` (default: keep market-implied m*). This isolates the
    value impact of the analyst's growth+margin view vs the market's, at a FIXED discount rate + fade shape
    (so the divergence is attributable to the assumption divergence, not the discount rate)."""
    from ..engines.expectations import expectations_inversion as xe
    ctx = kernel["ctx"]
    base = dict(kernel["market_drivers"])
    if terminal_margin is not None:
        # Clamped into the kernel's OWN band when it carries one; the literal
        # (0.02, 0.60) is the global fallback and keeps every sealed-kernel
        # caller (apply_fix False → no band) byte-identical.
        _band = kernel.get("margin_band") or {}
        _lo = float(_band.get("lo", 0.02))
        _hi = float(_band.get("hi", 0.60))
        base["mstar"] = max(_lo, min(_hi, float(terminal_margin)))
    lo, hi = xe._BOUNDS["g0"]
    # implied 5y cagr is monotone increasing in g0 (fixed lam) -> bisect.
    def cagr_at(g0: float) -> float:
        d = dict(base); d["g0"] = g0
        return xe._implied_5y_cagr(d, ctx)
    t = float(target_5y_cagr)
    if t <= cagr_at(lo):
        g0 = lo
    elif t >= cagr_at(hi):
        g0 = hi
    else:
        for _ in range(60):
            mid = (lo + hi) / 2.0
            if cagr_at(mid) < t:
                lo = mid
            else:
                hi = mid
            if abs(hi - lo) < 1e-6:
                break
        g0 = (lo + hi) / 2.0
    d = dict(base); d["g0"] = g0
    return xe.implied_price(d, ctx)


# ---------------------------------------------------------------------------
# PHASE 1 — PIT-feasibility audit (the gate). Runs on the Fly worker.
# ---------------------------------------------------------------------------

def _price_row_date(conn, sym: str, anchor: str, region: str = "us"):
    """The actual date of the PIT spot row (must be <= anchor)."""
    from sqlalchemy import text
    for sql, params in (
        ("SELECT date FROM sharadar_sep WHERE ticker=:s AND date<=:a AND closeadj>0 ORDER BY date DESC LIMIT 1",
         {"s": sym, "a": anchor}),
    ):
        try:
            r = conn.execute(text(sql), params).fetchone()
            if r:
                return str(r[0])
        except Exception:
            conn.rollback()
    return None


def audit(anchors=ANCHORS_PILOT, n_names: int = 8, region: str = "us") -> dict:
    """PHASE 1 GATE. For a handful of easy_games names at 2024 anchors, verify the assumption-formation DCF
    can run cutoff-clean:
      (a) invert_expectations(anchor_date=) is invertible + spot is PIT (<= anchor),
      (b) build_pit_kernel reconstructs the anchor ctx faithfully — implied_price(market_drivers, ctx) ~= spot
          (self-validating: a small residual proves the kernel matches the engine),
      (c) reprice_cagr moves fair value sensibly with the assumption (monotone, signed correctly),
      (d) evidence_pack.audit_pit passes (independent mosaic has no post-anchor leak),
      (e) leak report: price-row date, WACC beta/ERP source (documented common-mode).
    Free except the deterministic solves. NO LLM."""
    from sqlalchemy import text
    eng = get_engine()
    out = {"phase": "1_pit_feasibility", "anchors": list(anchors), "names": [], "leaks": []}
    with eng.connect() as conn:
        for anchor in anchors:
            names = eg.cohort(conn, anchor, pool="easy_games", source="docs", max_names=200)
            checked = 0
            for sym in names:
                if checked >= n_names:
                    break
                try:
                    k = build_pit_kernel(sym, conn, anchor, region=region)
                except Exception as e:
                    conn.rollback()
                    log.warning("kernel build failed %s@%s: %s", sym, anchor, e)
                    continue
                if k is None:
                    continue
                checked += 1
                from ..engines.expectations import expectations_inversion as xe
                # (b) faithfulness: re-price the market drivers -> should reproduce spot
                repriced = xe.implied_price(k["market_drivers"], k["ctx"])
                faith_resid = (repriced - k["spot"]) / k["spot"] if k["spot"] else None
                # (c) sensitivity: +300bps on the 5y CAGR must raise fair value; -300bps must lower it
                base_fv = reprice_cagr(k, k["implied_5y_cagr"])
                up_fv = reprice_cagr(k, k["implied_5y_cagr"] + 0.03)
                dn_fv = reprice_cagr(k, k["implied_5y_cagr"] - 0.03)
                monotone = (up_fv > base_fv > dn_fv)
                # base_fv (repriced AT the implied cagr) should ~= spot too (divergence baseline ~0)
                base_div = (base_fv / k["spot"] - 1.0) if k["spot"] else None
                # (a)/(e) PIT price-row date
                prow = _price_row_date(conn, sym, anchor, region)
                price_pit_ok = (prow is not None and prow <= anchor)
                # (d) independent mosaic PIT
                try:
                    pit = ep.audit_pit(conn, sym, anchor)
                except Exception:
                    conn.rollback()
                    pit = {"ok": None, "leaks": ["audit_error"]}
                rec = {
                    "sym": sym, "anchor": anchor,
                    "spot": round(k["spot"], 2),
                    "implied_5y_cagr": round(k["implied_5y_cagr"], 4),
                    "terminal_margin": round(k["terminal_margin"], 4),
                    "wacc": round(k["wacc"], 4),
                    "beta": k["meta"]["beta"],
                    "solve_method": k["meta"]["solve_method"],
                    "faithfulness_residual": round(faith_resid, 5) if faith_resid is not None else None,
                    "reprice_baseline_divergence": round(base_div, 5) if base_div is not None else None,
                    "sensitivity_monotone": monotone,
                    "fv_up_+300bps": round(up_fv, 2), "fv_base": round(base_fv, 2), "fv_dn_-300bps": round(dn_fv, 2),
                    "price_row_date": prow, "price_pit_ok": price_pit_ok,
                    "mosaic_pit_ok": pit.get("ok"), "mosaic_sources": pit.get("sources"),
                }
                out["names"].append(rec)
                if faith_resid is not None and abs(faith_resid) > 0.02:
                    out["leaks"].append(f"{sym}@{anchor}: kernel faithfulness residual {faith_resid:.3f} > 2%")
                if not price_pit_ok:
                    out["leaks"].append(f"{sym}@{anchor}: price row {prow} NOT <= anchor")
                if not monotone:
                    out["leaks"].append(f"{sym}@{anchor}: reprice NOT monotone in growth")
                if pit.get("ok") is False:
                    out["leaks"].append(f"{sym}@{anchor}: mosaic PIT leak {pit.get('leaks')}")
    # summary stats
    recs = out["names"]
    out["summary"] = {
        "n_checked": len(recs),
        "n_faithful_lt_1pct": sum(1 for r in recs if r["faithfulness_residual"] is not None
                                  and abs(r["faithfulness_residual"]) < 0.01),
        "n_monotone": sum(1 for r in recs if r["sensitivity_monotone"]),
        "n_price_pit_ok": sum(1 for r in recs if r["price_pit_ok"]),
        "n_mosaic_pit_ok": sum(1 for r in recs if r["mosaic_pit_ok"]),
        "n_leaks": len(out["leaks"]),
        "gate_pass": (len(recs) >= 6 and len(out["leaks"]) == 0
                      and all(r["price_pit_ok"] for r in recs)),
    }
    return out


# ---------------------------------------------------------------------------
# PHASE 2 — the ASSUMPTION-FORMATION LLM step (cutoff-clean GPT-4o) + head-to-head pilot.
# The LLM forms its OWN calibrated drivers; the deterministic kernel converts them to a value divergence.
# ---------------------------------------------------------------------------

def _bar_str(imp: dict) -> str:
    return ve._bar_str(imp)


def form_assumptions(ev: dict, imp: dict, sym: str | None = None, blind: bool = False,
                     model: str = JUDGE_MODEL, pack: dict | None = None) -> dict | None:
    """The ALPHA STEP. Given PIT evidence + the market-implied bar, the LLM proposes ITS OWN calibrated
    5y-revenue-CAGR (base/bull/bear) + terminal operating margin + scenario probabilities. It FORMS INPUTS
    for a DCF; it does NOT judge a price. Returns
      {key_kpis, g_base, g_bull, g_bear, terminal_margin, p_bull, p_base, p_bear, rationale} (decimals) or None.

    Cutoff-clean GPT-4o via ve._llm_chat (direct OpenAI). Price-blind. `pack` = the independent mosaic."""
    if not (os.getenv("OPENAI_API_KEY") or os.getenv("OPENROUTER_API_KEY")):
        return None
    ident = "a company (identity withheld)" if blind else (f"the company {sym}" if sym else "the company below")
    tail = ("" if blind else
            " You may use your own knowledge of this company AS OF YOUR TRAINING CUTOFF plus the fresh evidence; "
            "do NOT use any knowledge of events after the assessment date.")
    pack_block = ""
    if pack:
        pack_block = ("\n\nINDEPENDENT MARKET SIGNALS (NOT from the company — analyst ratings/revisions, insider "
                      "& institutional flows, positioning, macro-factor tilt, news; all dated <= the assessment "
                      "date). Corroborate or CONTRADICT management's self-reported narrative with these:\n"
                      + json.dumps(pack, default=str)[:2500])
    imp_margin = imp.get("terminal_margin")
    imp_margin_s = f"{imp_margin*100:.1f}%" if imp_margin is not None else "n/a"
    prompt = (
        f"You are a buy-side analyst building the forward operating assumptions for {ident}. The current market "
        f"price IMPLIES these forward expectations (derived deterministically as of the assessment date, NOT a "
        f"price): {_bar_str(imp)}.\n"
        "Below is qualitative evidence from its SEC filings + earnings call, dated up to the assessment date, "
        "plus independent market signals.\n"
        "Your job is NOT to judge the price. Your job is to FORM YOUR OWN CALIBRATED FORECASTS for the two "
        "drivers that most determine intrinsic value, grounded in the evidence, and to state where your view "
        "DIFFERS from the market-implied bar and WHY.\n"
        "STEP 1: name the 1-2 KEY KPIs that most determine the forecast.\n"
        "STEP 2: forecast the company's 5-YEAR REVENUE CAGR in three scenarios (bear <= base <= bull) — YOUR "
        "best estimate from the evidence, which may be above OR below the market-implied "
        f"{_bar_str(imp)}.\n"
        f"STEP 3: forecast the 5-YEAR TERMINAL OPERATING (EBITDA) MARGIN (market-implied ~ {imp_margin_s}).\n"
        "STEP 4: assign probabilities to the three scenarios (sum ~1.0); a fat bull/bear tail is a convex/"
        "concave setup — reflect asymmetry in the weights, not just the point estimate.\n"
        "Output ONLY compact JSON: {\"key_kpis\":\"<1-2 variables>\", \"g_base\":<float decimal 5y rev CAGR>, "
        "\"g_bull\":<float>, \"g_bear\":<float>, \"terminal_margin\":<float decimal>, \"p_bull\":<float 0..1>, "
        "\"p_base\":<float 0..1>, \"p_bear\":<float 0..1>, \"rationale\":\"<one line: where you differ from the "
        "implied bar and why>\"}. Decimals only (0.12 = 12%). bear<=base<=bull." + tail +
        " Never state the price itself.\n\nEVIDENCE:\n" + json.dumps(ev, default=str)[:6000] + pack_block)
    try:
        txt_ = ve._llm_chat(prompt, model=model, max_tokens=320)
        if not txt_:
            return None
        js = txt_[txt_.find("{"): txt_.rfind("}") + 1]
        d = json.loads(js)
        return d if ("g_base" in d and "terminal_margin" in d) else None
    except Exception as e:
        log.warning("form_assumptions failed: %s", e)
        return None


def _clip_probs(j: dict) -> tuple[float, float, float]:
    pb = max(0.0, float(j.get("p_bull") if j.get("p_bull") is not None else 0.25))
    p0 = max(0.0, float(j.get("p_base") if j.get("p_base") is not None else 0.50))
    pr = max(0.0, float(j.get("p_bear") if j.get("p_bear") is not None else 0.25))
    s = pb + p0 + pr
    if s <= 0:
        return 0.25, 0.50, 0.25
    return pb / s, p0 / s, pr / s


def assumption_signals(j: dict, kernel: dict) -> dict:
    """DETERMINISTIC: convert the LLM driver forecasts into value divergences vs the market price, via the PIT
    DCF kernel. Returns several candidate signals so the pilot can pick the winner:
      ev_div     — EV-weighted fair-value divergence (Σ p_s · (fv_s/spot − 1))  [PRIMARY]
      base_div   — point divergence at the base-case CAGR
      cagr_gap   — raw assumption divergence (g_base − market-implied 5y CAGR), no DCF
      convexity  — (bull_div − base_div) − (base_div − bear_div): payoff asymmetry of the value spread
    """
    spot = kernel["spot"]
    tm = j.get("terminal_margin")
    try:
        tm = float(tm) if tm is not None else None
    except (TypeError, ValueError):
        tm = None
    g_base = float(j.get("g_base") or 0.0)
    g_bull = float(j.get("g_bull") if j.get("g_bull") is not None else g_base)
    g_bear = float(j.get("g_bear") if j.get("g_bear") is not None else g_base)
    # enforce ordering defensively
    g_bear, g_base, g_bull = sorted((g_bear, g_base, g_bull))
    fv_base = reprice_cagr(kernel, g_base, tm)
    fv_bull = reprice_cagr(kernel, g_bull, tm)
    fv_bear = reprice_cagr(kernel, g_bear, tm)
    base_div = fv_base / spot - 1.0 if spot else 0.0
    bull_div = fv_bull / spot - 1.0 if spot else 0.0
    bear_div = fv_bear / spot - 1.0 if spot else 0.0
    pb, p0, pr = _clip_probs(j)
    ev_div = pb * bull_div + p0 * base_div + pr * bear_div
    convexity = (bull_div - base_div) - (base_div - bear_div)
    cagr_gap = g_base - float(kernel.get("implied_5y_cagr") or 0.0)
    # winsorize the DCF divergences (deep-OTM growth names can produce extreme FV multiples)
    def _clip(x, lim=3.0):
        return max(-lim, min(lim, x))
    return {"ev_div": _clip(ev_div), "base_div": _clip(base_div), "cagr_gap": cagr_gap,
            "convexity": _clip(convexity), "bull_div": _clip(bull_div), "bear_div": _clip(bear_div)}


def _score(rows, sigkey) -> dict:
    """Orthogonal-to-QV IC + raw IC + convex L/S for one precomputed signal column, QV-residualized per anchor."""
    import numpy as np
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    sig_all, orth_all, qv_all, realized_all = [], [], [], []
    for a, grp in by_a.items():
        svals = [g[sigkey] for g in grp]
        zs = pa._z(svals)
        zv = pa._z([g["val"] for g in grp]); zq = pa._z([g["qual"] for g in grp])
        zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
        b = float(np.polyfit(zqv, zs, 1)[0]) if (len(grp) >= 6 and np.std(zqv) > 0) else 0.0
        for i, g in enumerate(grp):
            g["_s"] = svals[i]
            sig_all.append(zs[i]); qv_all.append(zqv[i]); realized_all.append(g["realized"])
            orth_all.append(zs[i] - b * zqv[i])
    return {
        "ic": round(pa._spearman(sig_all, realized_all) or 0, 4) if sig_all else None,
        "ic_qv": round(pa._spearman(qv_all, realized_all) or 0, 4) if qv_all else None,
        "ic_orth": round(pa._spearman(orth_all, realized_all) or 0, 4) if orth_all else None,
        "ls": ve._decile_ls_return(rows, key="_s"),
    }


def _orth_ic(rows, sigkey) -> float | None:
    """Scalar orthogonal-to-QV IC for a signal column (z within anchor, residualize vs QV, pooled spearman)."""
    import numpy as np
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    orth_all, realized_all = [], []
    for a, grp in by_a.items():
        zs = pa._z([g[sigkey] for g in grp])
        zv = pa._z([g["val"] for g in grp]); zq = pa._z([g["qual"] for g in grp])
        zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
        b = float(np.polyfit(zqv, zs, 1)[0]) if (len(grp) >= 6 and np.std(zqv) > 0) else 0.0
        for i, g in enumerate(grp):
            orth_all.append(zs[i] - b * zqv[i]); realized_all.append(g["realized"])
    return pa._spearman(orth_all, realized_all) if orth_all else None


def _add_blend(rows, kA, kB, wA=0.5, out="sig_blend") -> None:
    """Add a per-anchor z-blend column: out = wA*z_anchor(kA) + (1-wA)*z_anchor(kB). Mutates rows in place."""
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    for a, grp in by_a.items():
        za = pa._z([g[kA] for g in grp]); zb = pa._z([g[kB] for g in grp])
        for i, g in enumerate(grp):
            g[out] = wA * za[i] + (1.0 - wA) * zb[i]


def _corr_between(rows, kA, kB) -> float | None:
    """Spearman corr between two signal columns, per-anchor z-scored then pooled (how redundant are they?)."""
    a_all, b_all = [], []
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    for a, grp in by_a.items():
        za = pa._z([g[kA] for g in grp]); zb = pa._z([g[kB] for g in grp])
        a_all += za; b_all += zb
    return pa._spearman(a_all, b_all) if a_all else None


def _bootstrap_ci(rows, sigkeys, n_boot=600, diff_pair=None) -> dict:
    """Anchor-block bootstrap: resample the ANCHORS with replacement (the real unit of independence — overlapping
    365d windows make names within an anchor correlated), recompute each signal's orth-IC per resample, report
    5/50/95 percentiles. diff_pair=(a,b) also CIs the paired orth-IC difference (a-b) on the SAME resamples.
    Deterministic RNG (no Math.random): index arithmetic over a fixed anchor list + a linear-congruential seed."""
    anchors = sorted({r["anchor"] for r in rows})
    by_a: dict = {a: [r for r in rows if r["anchor"] == a] for a in anchors}
    na = len(anchors)
    if na < 3:
        return {"n_anchors": na, "note": "too_few_anchors"}
    dists: dict = {k: [] for k in sigkeys}
    diffs: list = []
    seed = 1234567
    for _b in range(n_boot):
        pick = []
        for _ in range(na):
            seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
            pick.append(anchors[seed % na])
        sample = []
        for a in pick:
            sample.extend(by_a[a])
        for k in sigkeys:
            ic = _orth_ic(sample, k)
            if ic is not None:
                dists[k].append(ic)
        if diff_pair:
            ia = _orth_ic(sample, diff_pair[0]); ib = _orth_ic(sample, diff_pair[1])
            if ia is not None and ib is not None:
                diffs.append(ia - ib)

    def _pcts(xs):
        if not xs:
            return None
        s = sorted(xs)
        return {"p5": round(s[int(0.05 * len(s))], 4), "p50": round(s[len(s) // 2], 4),
                "p95": round(s[min(len(s) - 1, int(0.95 * len(s)))], 4)}
    out = {"n_anchors": na, "n_boot": n_boot, "ci": {k: _pcts(v) for k, v in dists.items()}}
    if diff_pair and diffs:
        d = _pcts(diffs)
        d["frac_gt_0"] = round(sum(1 for x in diffs if x > 0) / len(diffs), 3)
        out["diff_ci"] = {"pair": f"{diff_pair[0]}-{diff_pair[1]}", **d}
    return out


# ---------------------------------------------------------------------------
# COMBINED ARCHITECTURE — the 2-layer design: deterministic SPINE (QV + momentum + Layer-A) as the base rank,
# plus a BOUNDED orthogonal LLM overlay (the af+1B blend). Backtested from the saved per-row signals + PIT
# momentum/Layer-A (deterministic, FREE — no LLM). Answers: does the LLM overlay add on top of the FULL spine
# (not just QV), and at what weight does the combined beat the spine floor?
# ---------------------------------------------------------------------------

def _pit_momentum(conn, sym: str, anchor: str) -> float | None:
    """PIT 12-1 momentum: total return from (anchor-365d) to (anchor-21d), skipping the last ~month (the
    standard momentum construction that drops short-term reversal). Prices <= those dates only."""
    from datetime import datetime, timedelta
    try:
        ad = datetime.strptime(anchor, "%Y-%m-%d").date()
    except Exception:
        return None
    p0 = pa._price_asof(conn, sym, (ad - timedelta(days=365)).isoformat())
    p1 = pa._price_asof(conn, sym, (ad - timedelta(days=21)).isoformat())
    return (p1 / p0 - 1.0) if (p0 and p1 and p0 > 0) else None


def _pit_layer_a(conn, sym: str, anchor: str) -> float | None:
    """PIT Layer-A macro-factor tilt_z (<= anchor), via the same reader the evidence pack uses."""
    try:
        r = ep._layer_a(conn, sym, anchor)
        return float(r["tilt_z"]) if r and r.get("tilt_z") is not None else None
    except Exception:
        conn.rollback()
        return None


def _resid_multi(y, Xcols):
    """Residualize y on the columns in Xcols (list of equal-length lists) via OLS with intercept. Returns the
    residual vector. Cross-sectional, called per anchor."""
    import numpy as np
    n = len(y)
    if n < 6 or not Xcols:
        return list(y)
    X = np.column_stack([np.ones(n)] + [np.array(c, dtype=float) for c in Xcols])
    yv = np.array(y, dtype=float)
    try:
        beta, *_ = np.linalg.lstsq(X, yv, rcond=None)
        return list(yv - X @ beta)
    except Exception:
        return list(y)


def _decile_monotonicity(rows, sigkey, realkey="realized", nq=5):
    """Per-anchor decile/quantile mean realized return by signal bucket -> pooled monotonicity (Spearman of
    bucket index vs mean return) + top-minus-bottom. A monotone signal ranks returns across ALL buckets, not
    just the tails."""
    import numpy as np
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    bucket_means = [[] for _ in range(nq)]
    for a, grp in by_a.items():
        if len(grp) < nq * 3:
            continue
        pairs = sorted(grp, key=lambda g: g[sigkey])
        m = len(pairs)
        for qi in range(nq):
            lo = qi * m // nq; hi = (qi + 1) * m // nq
            seg = pairs[lo:hi]
            if seg:
                bucket_means[qi].append(sum(g[realkey] for g in seg) / len(seg))
    means = [(sum(b) / len(b) if b else None) for b in bucket_means]
    valid = [(i, mv) for i, mv in enumerate(means) if mv is not None]
    if len(valid) < 3:
        return {"buckets": means, "monotonicity": None}
    idx = [i for i, _ in valid]; mv = [m for _, m in valid]
    mono = pa._spearman(idx, mv)
    return {"buckets": [round(m, 4) if m is not None else None for m in means],
            "monotonicity": round(mono, 3) if mono is not None else None,
            "top_minus_bottom": round(mv[-1] - mv[0], 4)}


def combined_backtest(rows_path="/tmp/af_def_rows.json", region="us",
                      lambdas=(0.0, 0.1, 0.2, 0.3, 0.5, 1.0), progress="/tmp/af_comb.sum") -> dict:
    """Backtest the COMBINED 2-layer architecture from saved per-row LLM signals + PIT momentum/Layer-A.
    FREE (deterministic, no LLM). For each row augments {val,qual,sig_base,sig_ev_div} with PIT 12-1 momentum
    + Layer-A tilt, builds the full spine, residualizes the af+1B blend against QV / QV+mom / QV+mom+LayerA
    (the honest orthogonality progression), then sweeps combined = z(spine) + lambda*z(blend) and measures
    IC + L/S decile return + decile monotonicity vs the spine floor (lambda=0)."""
    import numpy as np
    eng = get_engine()
    rows = json.load(open(rows_path))
    # augment with PIT momentum + Layer-A
    with eng.connect() as conn:
        for i, r in enumerate(rows):
            r["mom"] = _pit_momentum(conn, r["sym"], r["anchor"])
            r["la"] = _pit_layer_a(conn, r["sym"], r["anchor"])
            if i % 50 == 0:
                open(progress, "w").write(f"augment {i}/{len(rows)}")
    # keep rows with the core spine + both LLM signals + return present
    rows = [r for r in rows if r.get("val") is not None and r.get("qual") is not None
            and r.get("realized") is not None and r.get("_has_af") and r.get("_has_base")]
    mom_cov = sum(1 for r in rows if r.get("mom") is not None)
    la_cov = sum(1 for r in rows if r.get("la") is not None)

    # per-anchor z-scores + spine construction + blend + orthogonalization
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    for a, grp in by_a.items():
        zv = pa._z([g["val"] for g in grp]); zq = pa._z([g["qual"] for g in grp])
        zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
        # momentum / layer-A: z within anchor; missing -> 0 (neutral)
        zm = pa._z([(g["mom"] if g.get("mom") is not None else 0.0) for g in grp])
        zl = pa._z([(g["la"] if g.get("la") is not None else 0.0) for g in grp])
        zb = pa._z([g["sig_base"] for g in grp]); ze = pa._z([g["sig_ev_div"] for g in grp])
        blend = [0.5 * ze[i] + 0.5 * zb[i] for i in range(len(grp))]
        # spine variants
        spine_qv = list(zqv)
        spine_qvm = [zqv[i] + zm[i] for i in range(len(grp))]
        spine_full = [zqv[i] + zm[i] + 0.5 * zl[i] for i in range(len(grp))]
        # blend residualized against each spine (the honest orthogonal incremental)
        b_orth_qv = _resid_multi(blend, [zqv])
        b_orth_qvm = _resid_multi(blend, [zqv, zm])
        b_orth_full = _resid_multi(blend, [zqv, zm, zl])
        for i, g in enumerate(grp):
            g["_zqv"] = zqv[i]; g["_zm"] = zm[i]; g["_zl"] = zl[i]
            g["_blend"] = blend[i]
            g["_spine_qv"] = spine_qv[i]; g["_spine_qvm"] = spine_qvm[i]; g["_spine_full"] = spine_full[i]
            g["_b_orth_qv"] = b_orth_qv[i]; g["_b_orth_qvm"] = b_orth_qvm[i]; g["_b_orth_full"] = b_orth_full[i]

    def ic(key):
        return round(pa._spearman([r[key] for r in rows], [r["realized"] for r in rows]) or 0, 4)

    out = {
        "test": "combined_architecture", "n": len(rows), "anchors": len(by_a),
        "mom_coverage": mom_cov, "la_coverage": la_cov,
        # the honest orthogonality progression: what does the LLM blend add over each spine layer?
        "blend_orth_ic": {
            "vs_QV": ic("_b_orth_qv"),
            "vs_QV+mom": ic("_b_orth_qvm"),
            "vs_QV+mom+LayerA": ic("_b_orth_full"),
        },
        "component_ic": {
            "QV": ic("_zqv"), "momentum": ic("_zm"), "layerA": ic("_zl"),
            "blend_raw": ic("_blend"),
            "spine_QV": ic("_spine_qv"), "spine_QV+mom": ic("_spine_qvm"), "spine_full": ic("_spine_full"),
        },
        "lambda_sweep": {},
    }
    # combined = z(spine_full) + lambda * z(blend), per anchor; measure IC + L/S + monotonicity
    for lam in lambdas:
        for a, grp in by_a.items():
            zs = pa._z([g["_spine_full"] for g in grp]); zbl = pa._z([g["_blend"] for g in grp])
            for i, g in enumerate(grp):
                g["_comb"] = zs[i] + lam * zbl[i]
        ls = ve._decile_ls_return(rows, key="_comb")
        mono = _decile_monotonicity(rows, "_comb")
        out["lambda_sweep"][f"{lam:.2f}"] = {
            "ic": ic("_comb"),
            "ls_return_mean": ls.get("ls_return_mean"), "ls_return_t": ls.get("ls_return_t"),
            "ls_skew": ls.get("top_decile_skew"),
            "decile_monotonicity": mono.get("monotonicity"), "buckets": mono.get("buckets"),
        }
    return out


def _summary_combined(o: dict) -> str:
    L = [f"COMBINED ARCHITECTURE: n={o.get('n')} anchors={o.get('anchors')} "
         f"(mom_cov={o.get('mom_coverage')} la_cov={o.get('la_coverage')})"]
    bo = o.get("blend_orth_ic") or {}
    L.append(f"  LLM blend orthogonal IC:  vs QV={bo.get('vs_QV')}  vs QV+mom={bo.get('vs_QV+mom')}  "
             f"vs QV+mom+LayerA={bo.get('vs_QV+mom+LayerA')}  <- the honest incremental over the SPINE")
    ci = o.get("component_ic") or {}
    L.append(f"  components: QV={ci.get('QV')} mom={ci.get('momentum')} layerA={ci.get('layerA')} "
             f"blend_raw={ci.get('blend_raw')} | spine_full={ci.get('spine_full')}")
    L.append("  lambda-sweep (combined = spine_full + lambda*blend):")
    for lam, v in (o.get("lambda_sweep") or {}).items():
        L.append(f"    lam={lam}: IC={v.get('ic')} L/S={v.get('ls_return_mean')} t={v.get('ls_return_t')} "
                 f"skew={v.get('ls_skew')} monotonicity={v.get('decile_monotonicity')}")
    return "\n".join(L)


def _rand_for(sym: str, anchor: str) -> float:
    """Deterministic pseudo-random control in [-1,1] (no Math.random) — a null signal that MUST score ~0."""
    h = 0
    for ch in f"{sym}|{anchor}":
        h = (h * 131 + ord(ch)) & 0xFFFFFFFF
    return (h / 0xFFFFFFFF) * 2.0 - 1.0


def pilot(*, anchors=ANCHORS_PILOT, pool="easy_games", h=365, max_names=40, use_pack=True,
          diag_per_anchor=4, progress="/tmp/af_pilot.sum", region="us",
          save_rows=None, ci=False, n_boot=600) -> dict:
    """PHASE 2 head-to-head (GATED SPEND). On the SAME (sym, anchor) cohort, for each name make TWO cutoff-clean
    GPT-4o calls — the validated base 1B `judge_variant` (the +0.084 baseline) and the new `form_assumptions`
    (converted to an EV value-divergence by the PIT DCF kernel) — plus a deterministic random control. Score all
    on orthogonal-to-QV IC + convex L/S, with a named/blind contamination diagnostic for the assumption signal.
    Everything is identical to the base run except the LLM TASK + the deterministic re-pricing -> the comparison
    isolates the assumption-formation architecture."""
    eng = get_engine()
    rows, ncalls, diag = [], 0, []
    pack_cov = 0
    with eng.connect() as conn:
        for anchor in anchors:
            if not pa.cutoff_clean(anchor):
                continue
            names = eg.cohort(conn, anchor, pool=pool, source="docs", max_names=max_names)
            log.info("anchor %s pool=%s cohort=%d", anchor, pool, len(names))
            for sym in names:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                try:
                    kernel = build_pit_kernel(sym, conn, anchor, region=region)
                except Exception:
                    conn.rollback(); kernel = None
                if kernel is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                rr = pa._fwd_return(conn, sym, anchor, h)
                if rr is None:
                    continue
                pack = ep.build_pack(conn, sym, anchor) if use_pack else None
                if pack:
                    pack_cov += 1
                # base 1B (the +0.084 baseline) on the SAME row
                jb = ve.judge_variant(ev, imp, sym=sym, blind=False, pack=pack); ncalls += 1
                # assumption formation (the new architecture)
                ja = form_assumptions(ev, imp, sym=sym, blind=False, pack=pack); ncalls += 1
                if not jb and not ja:
                    continue
                v, q = pa._qv_raw(conn, sym, anchor)
                sig_base = ve._signal(jb) if jb else 0.0
                asig = assumption_signals(ja, kernel) if ja else {}
                row = {"sym": sym, "anchor": anchor, "realized": rr, "val": v, "qual": q,
                       "sig_base": sig_base, "sig_rand": _rand_for(sym, anchor)}
                for k in ("ev_div", "base_div", "cagr_gap", "convexity"):
                    row[f"sig_{k}"] = asig.get(k, 0.0)
                row["_has_af"] = ja is not None
                row["_has_base"] = jb is not None
                # PERSIST THE RAW LLM PACKET, not just the signals derived from it.
                #
                # Every sig_* above is `assumption_signals(ja, kernel)` -- a JOINT product of the
                # LLM's forecast and the kernel that repriced it. Storing only the output welds
                # each signal to the kernel version that produced it, so a later kernel change
                # cannot be tested against the LLM layer at all: you would need `ja` to recompute,
                # and `ja` was being dropped one line below where it was made.
                #
                # That is not a hypothetical. It made B.4.1's gate (a) -- "does the repair move
                # af's orthogonal IC back toward raw" -- UNEVALUABLE on the frozen cohorts, and
                # regenerating the packets is inadmissible because re-running an LLM over 2024-25
                # anchors reintroduces the cutoff lookahead this program measured rather than
                # assumed (PIT prompting is cosmetic; leakage scales with capability).
                #
                # These five fields are exactly what `assumption_signals` consumes (g_base/bull/
                # bear, terminal_margin, and the three probabilities via `_clip_probs`). They are
                # already in memory here, so the cost is a few bytes per row and the benefit is
                # that every future kernel change stays testable.
                if ja:
                    for _k in ("g_base", "g_bull", "g_bear", "terminal_margin",
                               "p_bull", "p_base", "p_bear"):
                        row[f"af_{_k}"] = ja.get(_k)
                rows.append(row)
                # contamination diagnostic: blind assumption formation on a per-anchor subset
                if ja and len([d for d in diag if d["anchor"] == anchor]) < diag_per_anchor:
                    evb = pa.raw_evidence(conn, sym, anchor, blind=True)
                    jab = form_assumptions(evb, imp, blind=True, pack=pack); ncalls += 1
                    if jab:
                        sb = assumption_signals(jab, kernel).get("ev_div", 0.0)
                        diag.append({"anchor": anchor, "named": asig.get("ev_div", 0.0),
                                     "blind": sb, "realized": rr})
            open(progress, "w").write(f"pool={pool} through {anchor}: rows={len(rows)} calls={ncalls}")

    af_rows = [r for r in rows if r["_has_af"]]
    base_rows = [r for r in rows if r["_has_base"]]
    # rows with BOTH signals present — the fair set for the blend / orthogonality test
    both_rows = [r for r in rows if r["_has_af"] and r["_has_base"]]
    if both_rows:
        _add_blend(both_rows, "sig_ev_div", "sig_base", wA=0.5, out="sig_blend")
    out = {
        "test": "assumption_formation_pilot", "pool": pool, "h": h, "n": len(rows),
        "n_af": len(af_rows), "n_base": len(base_rows), "n_both": len(both_rows),
        "n_calls": ncalls, "use_pack": use_pack,
        "pack_fed": pack_cov, "anchors": sorted({r["anchor"] for r in rows}),
        "signals": {
            "base_1B": _score(base_rows, "sig_base") if base_rows else None,
            "af_ev_div": _score(af_rows, "sig_ev_div") if af_rows else None,
            "af_base_div": _score(af_rows, "sig_base_div") if af_rows else None,
            "af_cagr_gap": _score(af_rows, "sig_cagr_gap") if af_rows else None,
            "af_convexity": _score(af_rows, "sig_convexity") if af_rows else None,
            "blend_af_base": _score(both_rows, "sig_blend") if both_rows else None,
            "random_control": _score(rows, "sig_rand") if rows else None,
        },
        # THE orthogonality question: how redundant is af_ev_div with the base 1B?
        "corr_af_base": round(_corr_between(both_rows, "sig_ev_div", "sig_base") or 0, 4) if both_rows else None,
    }
    if save_rows:
        # `af_*` are the RAW LLM drivers. Without them a saved cohort's sig_* values are welded
        # to the kernel that produced them and no later kernel change can be tested against the
        # LLM layer -- see the block where they are attached.
        keep = ("sym", "anchor", "realized", "val", "qual", "sig_base", "sig_ev_div", "sig_base_div",
                "sig_cagr_gap", "sig_convexity", "sig_rand", "_has_af", "_has_base",
                "af_g_base", "af_g_bull", "af_g_bear", "af_terminal_margin",
                "af_p_bull", "af_p_base", "af_p_bear")
        try:
            with open(save_rows, "w") as fh:
                json.dump([{k: r.get(k) for k in keep} for r in rows], fh, default=str)
        except Exception as e:
            log.warning("save_rows failed: %s", e)
    if ci and both_rows:
        # anchor-block bootstrap: per-signal orth-IC CIs + the paired (af_ev_div - base) difference CI.
        out["bootstrap"] = _bootstrap_ci(
            both_rows, ["sig_base", "sig_ev_div", "sig_blend", "sig_rand"],
            n_boot=n_boot, diff_pair=("sig_ev_div", "sig_base"))
    if diag:
        nm = [d["named"] for d in diag]; bl = [d["blind"] for d in diag]; rz = [d["realized"] for d in diag]
        out["diag"] = {"n": len(diag), "corr_named_blind": round(pa._spearman(nm, bl) or 0, 4),
                       "ic_named": round(pa._spearman(nm, rz) or 0, 4),
                       "ic_blind": round(pa._spearman(bl, rz) or 0, 4)}
    return out


def _summary(o: dict) -> str:
    L = [f"ASSUMPTION-FORMATION PILOT: pool={o.get('pool')} h={o.get('h')}d n={o.get('n')} "
         f"(af={o.get('n_af')} base={o.get('n_base')}) calls={o.get('n_calls')} anchors={len(o.get('anchors') or [])}"]
    for name, v in (o.get("signals") or {}).items():
        if not v:
            continue
        ls = v.get("ls") or {}
        L.append(f"  [{name:14s}] orth-to-QV IC={v.get('ic_orth')} (raw {v.get('ic')}) | "
                 f"L/S q-return mean={ls.get('ls_return_mean')} t={ls.get('ls_return_t')} "
                 f"skew={ls.get('top_decile_skew')}")
    if o.get("corr_af_base") is not None:
        L.append(f"  ORTHOGONALITY: corr(af_ev_div, base_1B) = {o.get('corr_af_base')} "
                 f"(low -> additive; high -> redundant)")
    bs = o.get("bootstrap")
    if bs and bs.get("ci"):
        for k, c in bs["ci"].items():
            if c:
                L.append(f"  CI[{k:12s}] orth-IC p5/p50/p95 = {c['p5']}/{c['p50']}/{c['p95']}")
        if bs.get("diff_ci"):
            d = bs["diff_ci"]
            L.append(f"  CI[af-base DIFF] p5/p50/p95 = {d['p5']}/{d['p50']}/{d['p95']} "
                     f"frac>0={d['frac_gt_0']}")
    if o.get("diag"):
        d = o["diag"]
        L.append(f"  CONTAMINATION (n={d['n']}): corr(named,blind)={d['corr_named_blind']} "
                 f"IC_named={d['ic_named']} IC_blind={d['ic_blind']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "audit"
    if mode == "audit":
        res = audit()
        print(json.dumps(res, indent=2, default=str))
        s = res["summary"]
        print(f"\nPHASE 1 GATE: checked={s['n_checked']} faithful<1%={s['n_faithful_lt_1pct']} "
              f"monotone={s['n_monotone']} price_pit={s['n_price_pit_ok']} mosaic_pit={s['n_mosaic_pit_ok']} "
              f"leaks={s['n_leaks']} -> PASS={s['gate_pass']}")
    elif mode == "smoke":
        eng = get_engine()
        with eng.connect() as conn:
            names = eg.cohort(conn, ANCHORS_PILOT[1], pool="easy_games", source="docs", max_names=40)
            for sym in names:
                imp = pa.implied_for(sym, ANCHORS_PILOT[1])
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                kernel = build_pit_kernel(sym, conn, ANCHORS_PILOT[1])
                if kernel is None:
                    continue
                ev = pa.raw_evidence(conn, sym, ANCHORS_PILOT[1], blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                pack = ep.build_pack(conn, sym, ANCHORS_PILOT[1])
                print("BAR:", _bar_str(imp), "| spot", round(kernel["spot"], 2))
                j = form_assumptions(ev, imp, sym=sym, pack=pack)
                print("SYM", sym, "ASSUMPTIONS", j)
                if j:
                    print("SIGNALS", assumption_signals(j, kernel))
                break
    elif mode == "pilot":
        res = pilot()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
    elif mode == "combined":
        rp = sys.argv[2] if len(sys.argv) > 2 else "/tmp/af_def_rows.json"
        res = combined_backtest(rows_path=rp)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary_combined(res))
    else:
        print("modes: audit | smoke | pilot | combined")
