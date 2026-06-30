"""macro_view — the Dawo Macro View (Macro Research Desk Phase 0d).

The desk's HEADLINE output: a Sonnet-authored HOUSE macro thesis grounded in the
full substrate, whose signature element is the VARIANT VIEW — where Dawo's read
differs from the Fed/SPF/CBO consensus. This parallels the per-stock
`variant_perception`: it's what makes this a desk that takes a view, not a digest
that summarizes data.

ONE shared house view per region (region-level, NOT per-user), refreshed weekly.

Modeled on ``brief_synthesis.generate_analyst_note`` — assemble context from the
substrate read helpers → ONE ``_call_claude`` with a flat ``schema_hint``
(→ ``_schema_hint_to_tool`` forces a tool call) → validate/normalize → persist →
graceful DETERMINISTIC fallback when the LLM fails (so there is ALWAYS a view,
built straight from the substrate: regime + CAPE percentile + 0c's top/bottom
buckets). Never raises.

Substrate consumed (all on main):
  • 0a macro_history     — regime duration stats + conditional base rates
                           ("late-cycle has historically lasted X; P(recession|
                            curve inverted)=Y%").
  • 0b valuation_anchors — CAPE percentile + ERP vs THIS regime's mean
                           (cheap/expensive vs long-run history).
  • 0c regime_outcomes   — what sectors/factors/regions historically do in THIS
                           regime → the GROUNDED favored/avoided exposures
                           (favored_exposures cites 0c, never invented).
  • macro_regime         — the live regime + recession_prob + active signals.
  • macro_panel          — the live indicator readings + trend.
  • macro_outlook        — forward Fed/SPF/CBO consensus = the thing to form a
                           VARIANT against.
  • geopolitics_engine   — current geopolitical themes.

Guardrails (prompt + post-filter): research-not-advice (no buy/sell orders);
cite only facts present in the assembled context (no free web, no fabrication);
favored_exposures must trace to 0c's buckets.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from datetime import date, datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


# --- Tunables (safe defaults; LLM-calling → ship dark) ----------------------
MACRO_VIEW_ENABLED = os.getenv("MACRO_VIEW_ENABLED", "0").lower() in ("1", "true", "yes")
# Phase 4b (real-economy depth program): ground the house view + deploy in
# forward sector demand + the cross-sector value chain. Ship-dark until the
# industry_outlook + theme_cascade data are live.
MACRO_VIEW_FORWARD_DEMAND_ENABLED = os.getenv(
    "MACRO_VIEW_FORWARD_DEMAND_ENABLED", "0"
).lower() in ("1", "true", "yes")
MACRO_VIEW_MODEL = os.getenv("MACRO_VIEW_MODEL", "claude-sonnet-4-6")
MACRO_VIEW_CACHE_TTL = int(os.getenv("MACRO_VIEW_CACHE_TTL", "86400"))  # 24h

# In-process per-region cache: {region: (view_dict, ts)}
_view_cache: dict[str, tuple[dict, float]] = {}


# ---------------------------------------------------------------------------
# Prompt + schema (mirror brief_synthesis: ANALYST_VOICE tone + flat schema)
# ---------------------------------------------------------------------------

MACRO_VOICE_PROMPT = (
    "You are Dawo, a sharp, plain-spoken MACRO STRATEGIST writing the desk's "
    "HOUSE MACRO VIEW — one shared read of the market environment, the kind a "
    "buy-side strategist circulates to the whole firm. This is NOT a data digest; "
    "it is a VIEW. Take a clear stance, explain the so-what, and make it genuinely "
    "useful.\n\n"
    "VOICE\n"
    "- Lead with the single thing that defines the environment right now.\n"
    "- Be specific and opinionated, grounded in the SUBSTRATE below: the live "
    "regime, the historical base rates (how long this regime has lasted, the "
    "P(recession|signal) rates), the long-run valuation anchors (CAPE percentile, "
    "ERP vs this regime's mean), and what buckets historically do in THIS regime.\n"
    "- THE SIGNATURE OUTPUT IS THE VARIANT VIEW. Read the FORWARD CONSENSUS block "
    "(Fed SEP / SPF / CBO / market-implied). State precisely where Dawo's read "
    "DIFFERS from that consensus and WHY — anchored in the base rates + valuation "
    "anchors + regime outcomes. If the substrate genuinely agrees with consensus, "
    "say so and name the one underappreciated risk instead — never manufacture a "
    "contrarian take the data doesn't support.\n"
    "- DO NOT INVENT A NUMERIC CONSENSUS. Cite a consensus figure ONLY if it is "
    "explicitly present in the FORWARD CONSENSUS block. The block does NOT contain "
    "a consensus recession probability — so NEVER state or imply one (e.g. 'vs a "
    "0.15 consensus recession probability'). For the curve/recession view, CITE "
    "THE CURVE-MODEL FORWARD RECESSION PROBABILITY block — a REAL fitted "
    "12-month-AHEAD probability (Estrella-Mishkin logistic on the yield-curve "
    "spread). Use that exact number; do NOT invent a '~15% derived yield-curve' "
    "figure. If that block is absent, frame the variant from the grounded substrate "
    "tension instead — e.g. the benign CURRENT recession nowcast vs. the elevated "
    "12-month-AHEAD historical base rate given the current curve — and say the "
    "consensus lacks an explicit figure for that claim.\n"
    "- SCALE + HORIZON DISCIPLINE. The recession NOWCAST in the LIVE REGIME block "
    "is the CURRENT smoothed probability (benign when sub-1%, e.g. 0.4%). The "
    "CONDITIONAL BASE RATES and the CURVE-MODEL FORWARD RECESSION PROBABILITY are "
    "both 12-month-AHEAD probabilities (the curve-model figure is the single fitted "
    "forward number; the base rates are conditional hit-rates). The nowcast is a "
    "DIFFERENT measure on a DIFFERENT horizon from those forward numbers — never "
    "compare the nowcast head-to-head with them as if it were the same number, and "
    "read each at the scale the context states (a percent shown as '0.4%' is "
    "sub-1%, NOT 40%).\n"
    "- favored_exposures MUST be grounded in the REGIME OUTCOMES block (0c): name "
    "the sectors / factors / regions whose historical forward return in THIS "
    "regime supports leaning in or avoiding. Do not invent exposures the outcomes "
    "table does not support.\n"
    "- Plain English. If you use a term of art, define it in three words. No "
    "filler, no hedging-to-neutral, no greetings, no sign-off.\n"
    "- Every claim must trace to a fact in the SUBSTRATE below. Use ONLY numbers, "
    "regimes, and base rates present in the context. Never invent a figure or an "
    "event.\n\n"
    "HARD RULES (a violation makes the view unusable)\n"
    "- This is RESEARCH, not advice. NEVER tell the reader to buy, sell, short, "
    "add, trim, or exit. You MAY say the desk would 'lean into / be cautious on' a "
    "sector or factor, framed as a positioning view, not an order.\n"
    "- No gamification, no greeting, no sign-off.\n"
    "- If a list field has no real signal in the context, return it empty rather "
    "than padding with generic filler.\n\n"
    "Return the structured JSON macro view. Each field is described in the schema."
)

# Flat schema_hint (see openai_llm._schema_hint_to_tool): arrays whose hint
# contains "{...}" become array-of-object; favored_exposures is an object;
# all top-level fields are required (the model fills empties where appropriate).
VIEW_SCHEMA: dict = {
    "headline": (
        "string — ONE punchy line (8-16 words) naming what defines the market "
        "environment right now (e.g. \"Late-cycle and richly priced — the curve is "
        "the clock\"). No 'update', no hedging."
    ),
    "thesis": (
        "string — 2 to 4 sentences: the regime and what it MEANS, grounded in the "
        "base rates (how long this regime has lasted historically; the relevant "
        "recession base rate) AND the valuation anchors (CAPE percentile, ERP vs "
        "this regime's mean). Plain English. Cite only facts in the substrate."
    ),
    "variant_view": (
        "string — THE SIGNATURE OUTPUT. 1 to 3 sentences naming precisely where "
        "Dawo's read DIFFERS from the forward consensus (Fed SEP / SPF / CBO / "
        "market-implied) and WHY, anchored in the base rates + valuation anchors + "
        "regime outcomes. If the substrate genuinely agrees with consensus, say so "
        "and name the single most underappreciated risk instead. Never a bare "
        "contrarian claim the data doesn't support. DO NOT invent a numeric "
        "consensus figure (e.g. a consensus recession probability) — cite a "
        "consensus number ONLY if it appears in the FORWARD CONSENSUS block, which "
        "has NO recession-probability figure. For the curve/recession view, cite "
        "the REAL fitted CURVE-MODEL FORWARD RECESSION PROBABILITY (Estrella-"
        "Mishkin, 12m-ahead) from the substrate — never invent a '~15% derived' "
        "figure. Frame the tension as the benign CURRENT recession nowcast vs. that "
        "elevated 12-month-AHEAD curve-model probability (or the conditional base "
        "rate). Keep horizons distinct: the nowcast is current; the curve-model "
        "figure and base rates are 12-month-ahead — never compare them as the same "
        "number."
    ),
    "confidence": (
        "string — one of 'low', 'med', 'high'. How firmly the substrate supports "
        "this view (deep base-rate sample + clear valuation signal = higher)."
    ),
    "key_catalysts": (
        "list of str — 2 to 4 forward catalysts that would confirm or break the "
        "view (e.g. 'next CPI print', 'Fed June meeting', 'yield-curve "
        "re-steepening'). Empty list if none stand out."
    ),
    "key_risks": (
        "list of str — 2 to 4 risks to the house view, drawn from the substrate "
        "(e.g. 'recession base rate elevated with curve inverted', 'CAPE in top "
        "decile'). Empty list if none."
    ),
    "favored_exposures": (
        "object {lean_into: [list of str], avoid: [list of str]} — the sectors / "
        "factors / regions to lean into vs avoid. EACH item MUST be grounded in "
        "the REGIME OUTCOMES (0c) block — name a bucket whose historical forward "
        "return in THIS regime supports the call. Do not invent exposures the "
        "outcomes table does not support. Use empty lists if 0c data is absent."
    ),
    "positioning_summary": (
        "string — ONE line summarizing the desk's positioning stance for this "
        "environment (e.g. 'Up-in-quality, underweight cyclicals, keep duration "
        "optionality'). Positioning view, not an order."
    ),
}


# Advice-verb tripwire — a safety net behind the prompt ban (mirrors
# brief_synthesis). Matches explicit order language; positioning verbs
# ('lean into', 'be cautious on') pass.
_ADVICE_PATTERNS = [
    r"\byou should (buy|sell|short|add|trim|exit|dump|sell off)\b",
    r"\b(we|i) recommend (buying|selling|shorting|adding|trimming|exiting)\b",
    r"\b(buy|sell|short|dump) (it|now|the index|the market|stocks|more|your)\b",
    r"\b(set|place) a (stop|limit)\b",
]
_ADVICE_RE = re.compile("|".join(_ADVICE_PATTERNS), re.IGNORECASE)


def _contains_advice(text_val: str) -> bool:
    return bool(text_val) and bool(_ADVICE_RE.search(text_val))


def _json_loads_safe(val):
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

def _cache_get(region: str) -> dict | None:
    entry = _view_cache.get(region)
    if entry is None:
        return None
    view, ts = entry
    if time.time() - ts > MACRO_VIEW_CACHE_TTL:
        _view_cache.pop(region, None)
        return None
    return view


def _cache_set(region: str, view: dict) -> None:
    _view_cache[region] = (view, time.time())


# ---------------------------------------------------------------------------
# Substrate assembly (deterministic; reuses the 0a/0b/0c + live read helpers)
# ---------------------------------------------------------------------------

def _pct_fmt(v) -> str:
    try:
        return f"{float(v):.0f}%"
    except Exception:
        return str(v)


def _nowcast_pct_fmt(v) -> str:
    """Format the live recession NOWCAST (``recession_prob`` /
    RECPROUSM156N) which is stored RAW on a 0–100 PERCENT scale — e.g. ``0.44``
    means 0.44% (a benign deep-expansion nowcast), NOT 44%. Render at one decimal
    with the ``%`` so a sub-1% reading stays legible ("0.4%") rather than
    collapsing to "0%". This is a DIFFERENT scale from the 0a base rates, which
    are stored as fractions (0.53 = 53%)."""
    try:
        return f"{float(v):.1f}%"
    except Exception:
        return str(v)


def _ret_fmt(v) -> str:
    """A 0c forward-return (decimal) → a percent string."""
    try:
        return f"{float(v) * 100:+.1f}%"
    except Exception:
        return str(v)


def _assemble_substrate(region: str = "us") -> dict:
    """Pull every substrate read helper into a single structured dict.

    Each block degrades gracefully — a missing source just leaves its key None
    / empty. Returns a dict the prompt-renderer AND the deterministic fallback
    both consume, so the two paths stay anchored to the same facts.
    """
    out: dict = {
        "region": region,
        "regime": None,
        "regime_stats": None,
        "base_rates": [],
        "curve_forward_recession": None,
        "cape": None,
        "erp_regime": None,
        "froth": None,
        "tail_risk": None,
        "tail_risk_all_history": None,
        "outcomes": [],
        "panel_trend": None,
        "outlook": [],
        "geopolitics": None,
        "forward_demand": [],   # Phase 4b: industries ranked by demand/supply balance
        "value_chain": None,    # Phase 4b: cross-sector theme winners/losers
    }

    # ── Live regime (the anchor everything conditions on) ──
    try:
        from .macro_regime import get_latest_regime
        out["regime"] = get_latest_regime()
    except Exception as e:
        log.debug("macro_view: regime read failed: %s", e)

    regime_label = (out["regime"] or {}).get("regime")

    # ── 0a: regime duration stats + conditional base rates ──
    if regime_label:
        try:
            from .macro_history import get_regime_stats
            out["regime_stats"] = get_regime_stats(regime_label, region=region)
        except Exception as e:
            log.debug("macro_view: regime_stats read failed: %s", e)
    try:
        from .macro_history import fetch_base_rate
        for cond in (
            "curve_inverted_3m->recession_12m",
            "curve_inverted_1m->recession_12m",
            "lei_yoy_below_neg2->recession_12m",
            "hy_oas_above_5->recession_12m",
        ):
            br = fetch_base_rate(cond, region=region)
            if br and br.get("prob") is not None:
                out["base_rates"].append(br)
    except Exception as e:
        log.debug("macro_view: base_rate read failed: %s", e)

    # ── 0a: curve-model 12-month-AHEAD recession probability (Estrella-Mishkin) ──
    # A REAL fitted forward probability — distinct from the CURRENT nowcast above
    # and from the CONDITIONAL base rates. Grounds the curve/recession view so the
    # house view cites a number instead of inventing one.
    try:
        from .macro_history import get_forward_recession_prob
        cfr = get_forward_recession_prob(region=region)
        if cfr and cfr.get("prob") is not None:
            out["curve_forward_recession"] = cfr
    except Exception as e:
        log.debug("macro_view: forward recession prob read failed: %s", e)

    # ── 0b: CAPE percentile + ERP vs THIS regime's mean ──
    try:
        from .macro_valuation_anchors import get_valuation_anchor
        out["cape"] = get_valuation_anchor("cape", region=region)
        if regime_label:
            out["erp_regime"] = get_valuation_anchor("erp", regime=regime_label, region=region)
        if out["erp_regime"] is None:
            # fall back to the overall ERP if no regime-conditional row exists
            out["erp_regime"] = get_valuation_anchor("erp", region=region)
    except Exception as e:
        log.debug("macro_view: valuation anchor read failed: %s", e)

    # ── composite froth/bubble score (valuation + complacency + breadth + leverage) ──
    # A regime-aware read of how broad bubble-like conditions are (a single CAPE
    # print can't say that). A READ, not advice — the prompt may cite it in the
    # risk/variant, never as a crash call.
    try:
        from .macro_froth import get_froth_score
        out["froth"] = get_froth_score(region=region)
    except Exception as e:
        log.debug("macro_view: froth read failed: %s", e)

    # ── regime-conditional tail / crash-risk (severity of the left tail) ──
    # How BAD the historical downside gets in THIS regime (p05/p01 12m return +
    # expected shortfall + in-regime max drawdown) PLUS the all-history,
    # regime-agnostic worst case (the 1929–32 depression-scale max drawdown). A
    # READ of historical severity, not a crash call or advice. The prompt may cite
    # it in the risk read.
    try:
        from .macro_tail_risk import get_tail_risk
        if regime_label:
            out["tail_risk"] = get_tail_risk(regime_label, region=region)
        out["tail_risk_all_history"] = get_tail_risk("all_history", region=region)
    except Exception as e:
        log.debug("macro_view: tail_risk read failed: %s", e)

    # ── 0c: regime-conditional outcomes (the grounded favored/avoided buckets) ──
    if regime_label:
        try:
            from .macro_regime_outcomes import get_regime_outcomes
            out["outcomes"] = get_regime_outcomes(regime_label, region=region) or []
        except Exception as e:
            log.debug("macro_view: regime_outcomes read failed: %s", e)

    # ── live panel trend (a couple of headline indicators) ──
    try:
        from .macro_panel import get_trend
        trends = {}
        for ind in ("dgs10", "t10y2y", "unrate"):
            t = get_trend(ind)
            if t:
                trends[ind] = t
        out["panel_trend"] = trends or None
    except Exception as e:
        log.debug("macro_view: panel trend read failed: %s", e)

    # ── forward consensus (the thing to form a VARIANT against) ──
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT indicator, horizon, value, central_tendency_low,
                       central_tendency_high, source, as_of_date
                FROM macro_outlook
                WHERE as_of_date = (SELECT MAX(as_of_date) FROM macro_outlook)
                ORDER BY indicator, horizon
            """)).fetchall()
        out["outlook"] = [
            {
                "indicator": r[0], "horizon": r[1], "value": r[2],
                "low": r[3], "high": r[4], "source": r[5], "as_of": str(r[6]),
            }
            for r in rows
        ][:24]
    except Exception as e:
        log.debug("macro_view: outlook read failed: %s", e)

    # ── geopolitics (current themes) ──
    try:
        from .geopolitics_engine import get_latest_geopolitics
        out["geopolitics"] = get_latest_geopolitics()
    except Exception as e:
        log.debug("macro_view: geopolitics read failed: %s", e)

    # ── Real-economy forward demand + cross-sector value chain (Phase 4b) ──
    # Industries ranked by Dawo's forward demand/supply balance + the value-chain
    # winners/losers — so the house view + deploy cite forward demand, not just
    # regime/CAPE/base-rates. Flag-gated (ship-dark); degrades to [] / None.
    if MACRO_VIEW_FORWARD_DEMAND_ENABLED:
        try:
            with get_engine().connect() as c:
                rows = c.execute(text("""
                    SELECT io.industry, io.demand_supply_balance, io.pricing_power,
                           io.margin_direction, io.variant_vs_consensus_json,
                           io.demand_composition_json
                    FROM industry_outlook io
                    JOIN (SELECT industry, MAX(as_of_date) md FROM industry_outlook GROUP BY industry) l
                      ON l.industry = io.industry AND l.md = io.as_of_date
                    WHERE io.demand_supply_balance IS NOT NULL
                    ORDER BY io.demand_supply_balance DESC
                """)).fetchall()
            fd = []
            for r in rows:
                try:
                    vc = json.loads(r[4]) if isinstance(r[4], str) else (r[4] or None)
                except Exception:
                    vc = None
                row_out = {
                    "industry": r[0],
                    "balance": float(r[1]) if r[1] is not None else None,
                    "pricing_power": r[2],
                    "margin_direction": r[3],
                    "variant": (vc.get("claim") if isinstance(vc, dict) and vc.get("has_variant") else None),
                }
                # Phase 6: the lead named end-market driving this industry's demand,
                # so the house view can say "favoring semis — led by AI/HBM" not just "semis".
                try:
                    dc = json.loads(r[5]) if isinstance(r[5], str) else (r[5] or None)
                    comps = dc.get("components") if isinstance(dc, dict) else None
                    if isinstance(comps, list) and comps and isinstance(comps[0], dict) and comps[0].get("name"):
                        lead = {"name": comps[0]["name"]}
                        if comps[0].get("growth") is not None:
                            lead["growth"] = comps[0]["growth"]
                        if comps[0].get("trend"):
                            lead["trend"] = comps[0]["trend"]
                        row_out["lead_demand_driver"] = lead
                except Exception:
                    pass
                fd.append(row_out)
            out["forward_demand"] = fd
        except Exception as e:
            log.debug("macro_view: forward_demand read failed: %s", e)
        try:
            from .theme_cascade_graph import value_chain_winners_losers
            out["value_chain"] = value_chain_winners_losers()
        except Exception as e:
            log.debug("macro_view: value_chain read failed: %s", e)

    return out


def _render_substrate_context(sub: dict) -> str:
    """Render the substrate dict into the LLM context string."""
    parts: list[str] = []
    regime = sub.get("regime") or {}
    regime_label = regime.get("regime")

    parts.append("## LIVE REGIME (the anchor)")
    if regime:
        sig = ", ".join(str(s) for s in (regime.get("active_signals") or [])[:6])
        rec_now = regime.get("recession_prob")
        # recession_prob (NY Fed smoothed nowcast) is on a 0–100 PERCENT scale —
        # 0.44 means 0.44%. Render it as a percent AND show the same FRACTION the
        # base rates use ([P=0.004]) so the LLM cannot read 0.44 as 44%. Label it
        # a NOWCAST (current) to keep it distinct from the 12-month-ahead base
        # rates below.
        if rec_now is not None:
            try:
                rec_frac = float(rec_now) / 100.0
                rec_txt = (
                    f"recession nowcast (current, NY Fed smoothed): "
                    f"{_nowcast_pct_fmt(rec_now)} [P={rec_frac:.3f}]"
                )
            except Exception:
                rec_txt = f"recession nowcast (current): {rec_now}"
        else:
            rec_txt = "recession nowcast (current): n/a"
        parts.append(
            f"Regime: {regime.get('regime', 'n/a')} · {rec_txt} "
            f"· rate trend {regime.get('rate_trend', 'n/a')}"
            + (f" · signals: {sig}" if sig else "")
        )
        parts.append(
            "(SCALE NOTE: the recession NOWCAST above is the CURRENT smoothed "
            "probability and is benign when sub-1%; it is a DIFFERENT measure from "
            "the 12-month-AHEAD conditional base rates below — do not compare them "
            "head-to-head.)"
        )
    else:
        parts.append("Regime: unavailable.")

    rs = sub.get("regime_stats")
    if rs and rs.get("duration_days"):
        d = rs["duration_days"]
        follows = ", ".join(
            f"{f['to_regime']} {(_pct_fmt(f['prob'] * 100) if f.get('prob') is not None else '?')}"
            for f in (rs.get("follows") or [])[:3]
        )
        parts.append(
            f"\n## REGIME HISTORY (0a) — {regime_label}\n"
            f"Historical duration: median {d.get('median')}d "
            f"(p25 {d.get('p25')}d / p75 {d.get('p75')}d) over {rs.get('n_episodes')} episodes. "
            + (f"Typically followed by: {follows}." if follows else "")
        )

    if sub.get("base_rates"):
        parts.append("\n## CONDITIONAL BASE RATES (0a — real history, NBER-ground-truthed)")
        for br in sub["base_rates"]:
            parts.append(
                f"- {br['condition']}: {_pct_fmt((br.get('prob') or 0) * 100)} "
                f"(n={br.get('denominator')}, ~{br.get('lookback_years')}y)"
            )

    # Curve-model 12-month-AHEAD recession probability (Estrella-Mishkin logistic
    # fit on the yield-curve spread). A REAL fitted forward number, on a 0..1
    # fraction scale (0.12 → 12%). Distinct from BOTH the current nowcast and the
    # conditional base rates — label it clearly so the LLM cites it for the
    # curve/recession view rather than inventing one.
    cfr = sub.get("curve_forward_recession")
    if cfr and cfr.get("prob") is not None:
        acc = cfr.get("in_sample_accuracy")
        beta = cfr.get("beta")
        parts.append("\n## CURVE-MODEL FORWARD RECESSION PROBABILITY (0a — Estrella-Mishkin)")
        parts.append(
            f"Curve-model forward recession probability (12m-ahead, Estrella-Mishkin "
            f"logistic on the yield-curve spread): {_pct_fmt(cfr['prob'] * 100)} "
            f"[P={cfr['prob']:.3f}]"
            + (f" (fit beta={beta:+.3f}" if beta is not None else "")
            + (f", in-sample accuracy {_pct_fmt(acc * 100)}" if acc is not None else "")
            + (")" if beta is not None or acc is not None else "")
        )
        parts.append(
            "(This is a REAL fitted 12-month-AHEAD probability — cite THIS number "
            "for the curve/recession view. It is distinct from the CURRENT nowcast "
            "and from the conditional base rates above.)"
        )

    cape = sub.get("cape")
    erp = sub.get("erp_regime")
    if cape or erp:
        parts.append("\n## LONG-RUN VALUATION ANCHORS (0b)")
        if cape and cape.get("current_value") is not None:
            parts.append(
                f"CAPE {cape['current_value']:.1f} — {_pct_fmt(cape.get('percentile_now'))} "
                f"percentile vs ~{cape.get('lookback_years')}y history "
                f"(hist median {cape.get('hist_median')})."
            )
        if erp and erp.get("current_value") is not None:
            reg_tag = f" (this regime: {erp.get('regime')})" if erp.get("regime") else " (overall)"
            parts.append(
                f"ERP {erp['current_value']:.2f}% vs hist mean {erp.get('hist_mean')}"
                f"{reg_tag} — {_pct_fmt(erp.get('percentile_now'))} percentile."
            )

    # Composite froth/bubble score — a regime-aware read of HOW BROAD bubble-like
    # conditions are across valuation + complacency + breadth + leverage (one CAPE
    # print can't say that). A READ of CONDITIONS, never a crash call or advice.
    froth = sub.get("froth")
    if froth and froth.get("froth_score") is not None:
        drv = ", ".join(
            (d.get("detail") or d.get("dimension", ""))
            for d in (froth.get("drivers") or [])[:4]
            if d
        )
        deferred = (froth.get("components") or {})
        deferred_dims = [
            k for k, v in deferred.items()
            if isinstance(v, dict) and v.get("deferred")
        ]
        parts.append(
            f"Froth/bubble score: {froth['froth_score']:.0f}/100 "
            f"({froth.get('band', 'n/a')})"
            + (f" — drivers: {drv}" if drv else "")
            + (f" [deferred: {', '.join(deferred_dims)}]" if deferred_dims else "")
        )
        parts.append(
            "(This is a composite percentile-of-history read of how BROAD "
            "bubble-like conditions are — a CONDITION, not a crash prediction. "
            "VIX and HY-OAS are inverted: a LOW VIX / COMPRESSED spread reads as "
            "frothy. Cite it for the risk/variant, never as advice.)"
        )

    # Regime-conditional tail / crash-risk — the SEVERITY of the left tail in THIS
    # regime, plus the all-history (1926+) depression-scale worst case. A READ of
    # historical downside severity (how bad it has gotten), NOT a crash prediction
    # or advice. Returns are decimals (−0.14 → −14%).
    tail = sub.get("tail_risk")
    tail_all = sub.get("tail_risk_all_history")
    if (tail and tail.get("p05_return") is not None) or (
        tail_all and tail_all.get("max_drawdown") is not None
    ):
        parts.append("\n## TAIL / CRASH RISK (regime-conditional left tail + all-history worst case)")
        if tail and tail.get("p05_return") is not None:
            seg = (
                f"This regime ({regime_label}): 12m left-tail (5th pctile) "
                f"{_ret_fmt(tail.get('p05_return'))}"
            )
            if tail.get("expected_shortfall") is not None:
                seg += f", expected shortfall {_ret_fmt(tail.get('expected_shortfall'))}"
            if tail.get("p01_return") is not None:
                seg += f", 1st pctile {_ret_fmt(tail.get('p01_return'))}"
            if tail.get("max_drawdown") is not None:
                seg += f"; worst in-regime drawdown {_ret_fmt(tail.get('max_drawdown'))}"
            seg += f" (n={tail.get('sample_n')})."
            parts.append(seg)
        if tail_all and tail_all.get("max_drawdown") is not None:
            seg2 = (
                f"All-history worst case (full 1926+ market history, regime-agnostic): "
                f"max drawdown {_ret_fmt(tail_all.get('max_drawdown'))}"
            )
            if tail_all.get("p01_return") is not None:
                seg2 += f", 12m 1st-pctile {_ret_fmt(tail_all.get('p01_return'))}"
            seg2 += " — the depression-scale (1929–32) severity number."
            parts.append(seg2)
        parts.append(
            "(This sizes the HISTORICAL left tail conditioned on the regime — how "
            "bad the downside has GOTTEN, not a forecast that it will. Cite it for "
            "the risk read, never as a crash call or advice.)"
        )

    outcomes = sub.get("outcomes") or []
    if outcomes and regime_label:
        # Focus on the 12m horizon (core base-rate horizon); rank by forward mean.
        h12 = [o for o in outcomes if o.get("horizon_months") == 12] or outcomes
        sect = [o for o in h12 if o.get("dimension") == "sector"]
        fac = [o for o in h12 if o.get("dimension") == "factor"]
        reg_dim = [o for o in h12 if o.get("dimension") == "region"]
        parts.append(f"\n## REGIME OUTCOMES (0c) — what historically performs in {regime_label} (12m forward)")
        for label, rows in (("Sectors", sect), ("Factors", fac), ("Regions", reg_dim)):
            if not rows:
                continue
            ranked = sorted(
                rows,
                key=lambda o: (o.get("fwd_return_mean") if o.get("fwd_return_mean") is not None else -1e9),
                reverse=True,
            )
            top = ranked[:3]
            bot = ranked[-3:][::-1] if len(ranked) > 3 else []
            top_s = ", ".join(f"{o['bucket']} {_ret_fmt(o.get('fwd_return_mean'))}" for o in top)
            line = f"- {label} — best: {top_s}"
            if bot:
                bot_s = ", ".join(f"{o['bucket']} {_ret_fmt(o.get('fwd_return_mean'))}" for o in bot)
                line += f"; worst: {bot_s}"
            parts.append(line)

    pt = sub.get("panel_trend")
    if pt:
        parts.append("\n## LIVE INDICATOR TREND")
        for ind, t in pt.items():
            parts.append(f"- {ind}: {t.get('value')} ({t.get('direction')}, Δ{t.get('change'):+.2f})")

    outlook = sub.get("outlook") or []
    if outlook:
        parts.append("\n## FORWARD CONSENSUS (Fed SEP / SPF / CBO / derived — form the VARIANT against THIS)")
        for o in outlook:
            band = ""
            if o.get("low") is not None and o.get("high") is not None:
                band = f" [{o['low']}–{o['high']}]"
            parts.append(
                f"- {o['indicator']} ({o['horizon']}, {o['source']}): {o['value']}{band}"
            )

    geo = sub.get("geopolitics")
    if geo and geo.get("stress_score") is not None:
        themes = ", ".join(
            t.get("theme", "") for t in (geo.get("active_themes") or [])[:3] if isinstance(t, dict)
        )
        parts.append(
            f"\n## GEOPOLITICAL BACKDROP\nStress {geo.get('stress_score')}/100"
            + (f" · themes: {themes}" if themes else "")
        )

    # ── Phase 4b: forward sector demand + cross-sector value chain ──
    fd = sub.get("forward_demand") or []
    if fd:
        parts.append(
            "\n## FORWARD SECTOR DEMAND (Dawo's demand/supply balance — derived "
            "from real economic activity, independent of the Street)"
        )
        favored = [x for x in fd if (x.get("balance") or 0) > 0][:4]
        disfavored = [x for x in fd if (x.get("balance") or 0) < 0][-3:]
        def _lead_str(x: dict) -> str:
            ld = x.get("lead_demand_driver")
            if not isinstance(ld, dict) or not ld.get("name"):
                return ""
            bits = []
            if ld.get("growth") is not None:
                try:
                    gv = float(ld["growth"])
                    if math.isfinite(gv):
                        bits.append(f"{gv:+.0%}")
                except (TypeError, ValueError):
                    pass
            if ld.get("trend"):
                bits.append(str(ld["trend"]))
            suffix = f" ({', '.join(bits)})" if bits else ""
            return f", led by {ld['name']}{suffix}"
        for x in favored:
            line = (f"- {x['industry']}: balance {x['balance']:+.2f}, pricing "
                    f"{x.get('pricing_power') or 'n/a'}, margins {x.get('margin_direction') or 'n/a'}")
            line += _lead_str(x)
            if x.get("variant"):
                line += f" — VARIANT vs consensus: {x['variant']}"
            parts.append(line)
        for x in disfavored:
            line = f"- {x['industry']}: balance {x['balance']:+.2f} (demand-disfavored)"
            if x.get("variant"):
                line += f" — VARIANT vs consensus: {x['variant']}"
            parts.append(line)

    vc = sub.get("value_chain") or {}
    vthemes = vc.get("themes") or []
    if vthemes:
        parts.append("\n## CROSS-SECTOR VALUE CHAIN (theme → beneficiary / victim industries)")
        for t in vthemes[:5]:
            bens = ", ".join(b["industry"] for b in (t.get("beneficiaries") or [])[:3])
            vics = ", ".join(v["industry"] for v in (t.get("victims") or [])[:2])
            line = f"- {t.get('theme_name')}"
            if bens:
                line += f" → winners: {bens}"
            if vics:
                line += f"; losers: {vics}"
            parts.append(line)

    parts.append(
        "\n## YOUR TASK\nAuthor the Dawo Macro View as the structured JSON. Take a "
        "clear house view of this environment. Your VARIANT VIEW — where Dawo "
        "differs from the FORWARD CONSENSUS above and why — is the signature "
        "output. Ground favored_exposures in the REGIME OUTCOMES block and the "
        "FORWARD SECTOR DEMAND / VALUE CHAIN blocks when present. Cite only "
        "the facts above. Research, not advice."
    )
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Normalize + guardrail post-filter
# ---------------------------------------------------------------------------

def _clean_str(val, limit: int) -> str:
    return str(val or "").strip()[:limit]


def _clean_list(val, item_limit: int, max_n: int) -> list[str]:
    out: list[str] = []
    for it in (val or []):
        s = _clean_str(it if isinstance(it, str) else it.get("text") if isinstance(it, dict) else it, item_limit)
        if s and not _contains_advice(s):
            out.append(s)
        if len(out) >= max_n:
            break
    return out


def _normalize_view(raw: dict | None, regime_label: str | None) -> dict | None:
    """Validate, clamp, and run the advice-verb post-filter. Returns the view
    dict or None (→ caller falls back to the deterministic view)."""
    if not isinstance(raw, dict):
        return None

    headline = _clean_str(raw.get("headline"), 200)
    thesis = _clean_str(raw.get("thesis"), 1200)
    variant_view = _clean_str(raw.get("variant_view"), 1000)

    # The thesis + variant_view are the floor — without them there is no view.
    if not thesis and not variant_view:
        return None

    confidence = _clean_str(raw.get("confidence"), 12).lower()
    if confidence not in ("low", "med", "medium", "high"):
        confidence = "med"
    if confidence == "medium":
        confidence = "med"

    key_catalysts = _clean_list(raw.get("key_catalysts"), 200, 4)
    key_risks = _clean_list(raw.get("key_risks"), 200, 4)

    fe = raw.get("favored_exposures")
    lean_into: list[str] = []
    avoid: list[str] = []
    if isinstance(fe, dict):
        lean_into = _clean_list(fe.get("lean_into"), 120, 6)
        avoid = _clean_list(fe.get("avoid"), 120, 6)
    favored_exposures = {"lean_into": lean_into, "avoid": avoid}

    positioning_summary = _clean_str(raw.get("positioning_summary"), 400)

    # The lede sections are core; if they smuggle advice, log + keep (the prompt
    # ban is the primary control; we can't drop the whole view on one verb).
    if _contains_advice(thesis) or _contains_advice(variant_view):
        log.warning("macro_view: advice language in lede sections (kept, flagged)")

    return {
        "regime": regime_label,
        "headline": headline or (thesis[:140] if thesis else "Dawo Macro View"),
        "thesis": thesis,
        "variant_view": variant_view,
        "confidence": confidence,
        "key_catalysts": key_catalysts,
        "key_risks": key_risks,
        "favored_exposures": favored_exposures,
        "positioning_summary": positioning_summary,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_version": MACRO_VIEW_MODEL,
    }


# ---------------------------------------------------------------------------
# Deterministic fallback — there is ALWAYS a view
# ---------------------------------------------------------------------------

def _deterministic_view(sub: dict) -> dict:
    """Build a view straight from the substrate (no LLM): regime + CAPE
    percentile + 0c's top/bottom buckets. Fires when the LLM is off or fails,
    so the desk always has a house read."""
    regime = sub.get("regime") or {}
    regime_label = regime.get("regime") or "unknown"
    rs = sub.get("regime_stats") or {}
    cape = sub.get("cape") or {}
    erp = sub.get("erp_regime") or {}

    # Thesis from regime + duration + valuation.
    thesis_bits: list[str] = [f"The US backdrop reads {regime_label}."]
    dd = rs.get("duration_days") or {}
    if dd.get("median") is not None:
        thesis_bits.append(
            f"Historically this regime has run a median {dd.get('median')} days "
            f"({rs.get('n_episodes')} episodes)."
        )
    rec_prob = regime.get("recession_prob")
    if rec_prob is not None:
        # recession_prob is the live NOWCAST on a 0–100 PERCENT scale (0.44 → 0.44%),
        # NOT a fraction — use the nowcast formatter so a sub-1% reading stays
        # legible ("0.4%") and is never rendered as "44%".
        thesis_bits.append(
            f"The model's current recession nowcast sits at {_nowcast_pct_fmt(rec_prob)}."
        )
    if cape.get("percentile_now") is not None:
        thesis_bits.append(
            f"On valuation, CAPE is in the {_pct_fmt(cape.get('percentile_now'))} percentile "
            f"of its long-run history."
        )
    thesis = " ".join(thesis_bits)

    # Variant view from the curve-model forward prob / base rates + valuation
    # anchor. Frame it as the benign CURRENT nowcast vs the elevated
    # 12-month-AHEAD forward probability (a horizon contrast) — NOT against an
    # invented numeric consensus. Prefer the REAL fitted Estrella-Mishkin
    # curve-model figure; fall back to the conditional base rate.
    variant_bits: list[str] = []
    cfr = sub.get("curve_forward_recession") or {}
    top_br = next((b for b in (sub.get("base_rates") or []) if "curve_inverted" in b.get("condition", "")), None)
    if cfr.get("prob") is not None:
        fwd_txt = _pct_fmt(cfr["prob"] * 100)
        if rec_prob is not None:
            variant_bits.append(
                f"The current recession nowcast is benign at {_nowcast_pct_fmt(rec_prob)}, "
                f"but the curve-model 12-month-ahead recession probability "
                f"(Estrella-Mishkin) sits at {fwd_txt} — the desk weighs the fitted "
                f"forward curve model, not the calm nowcast."
            )
        else:
            variant_bits.append(
                f"The curve-model 12-month-ahead recession probability "
                f"(Estrella-Mishkin) sits at {fwd_txt} — the desk anchors on that "
                f"fitted forward number."
            )
    elif top_br and top_br.get("prob") is not None:
        if rec_prob is not None:
            variant_bits.append(
                f"The current recession nowcast is benign at {_nowcast_pct_fmt(rec_prob)}, "
                f"but the 12-month-ahead historical base rate given the curve signal is "
                f"{_pct_fmt(top_br['prob'] * 100)} — the desk weighs the forward base rate, "
                f"not the calm nowcast."
            )
        else:
            variant_bits.append(
                f"The 12-month-ahead historical base rate for recession given the curve "
                f"signal is {_pct_fmt(top_br['prob'] * 100)} — the desk anchors on that "
                f"forward base rate."
            )
    if erp.get("current_value") is not None and erp.get("hist_mean") is not None:
        cmp = "below" if erp["current_value"] < erp["hist_mean"] else "above"
        variant_bits.append(
            f"The equity risk premium sits {cmp} its {erp.get('regime') or 'long-run'} "
            f"historical mean."
        )
    if not variant_bits:
        variant_bits.append(
            "Insufficient forward-consensus data to frame a precise variant; the desk "
            "anchors on the historical base rates above."
        )
    variant_view = " ".join(variant_bits)

    # Favored exposures from 0c (12m horizon, ranked by forward mean).
    lean_into: list[str] = []
    avoid: list[str] = []
    outcomes = [o for o in (sub.get("outcomes") or []) if o.get("horizon_months") == 12] \
        or (sub.get("outcomes") or [])
    sectors = [o for o in outcomes if o.get("dimension") == "sector" and o.get("fwd_return_mean") is not None]
    if sectors:
        ranked = sorted(sectors, key=lambda o: o["fwd_return_mean"], reverse=True)
        lean_into = [
            f"{o['bucket']} (hist {_ret_fmt(o['fwd_return_mean'])} in {regime_label})"
            for o in ranked[:3]
        ]
        avoid = [
            f"{o['bucket']} (hist {_ret_fmt(o['fwd_return_mean'])} in {regime_label})"
            for o in ranked[-2:][::-1]
        ]

    catalysts: list[str] = []
    risks: list[str] = []
    if rec_prob is not None and float(rec_prob) > 30:
        # rec_prob is on the 0–100 PERCENT nowcast scale — format accordingly.
        risks.append(f"Recession nowcast elevated at {_nowcast_pct_fmt(rec_prob)}.")
    if cape.get("percentile_now") is not None and float(cape["percentile_now"]) > 75:
        risks.append(f"CAPE in the {_pct_fmt(cape['percentile_now'])} percentile — rich vs history.")
    for sig in (regime.get("active_signals") or [])[:2]:
        catalysts.append(f"Watch: {sig} signal.")

    headline = f"{regime_label.replace('_', '-').title()} backdrop"
    if cape.get("percentile_now") is not None and float(cape["percentile_now"]) > 70:
        headline += " — richly valued vs history"

    positioning = ""
    if lean_into:
        positioning = f"History favors {lean_into[0].split(' (')[0]} in this regime."

    return {
        "regime": regime_label if regime_label != "unknown" else None,
        "headline": headline,
        "thesis": thesis,
        "variant_view": variant_view,
        "confidence": "low",
        "key_catalysts": catalysts,
        "key_risks": risks,
        "favored_exposures": {"lean_into": lean_into, "avoid": avoid},
        "positioning_summary": positioning,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_version": "deterministic_fallback",
    }


# ---------------------------------------------------------------------------
# Persistence (idempotent per region, asof_date)
# ---------------------------------------------------------------------------

def _persist_view(region: str, view: dict) -> None:
    """Upsert the view for (region, asof_date). Best-effort; never raises."""
    try:
        eng = get_engine()
        asof = date.today().isoformat()
        is_pg = eng.dialect.name != "sqlite"
        sections = {k: view.get(k) for k in (
            "headline", "thesis", "variant_view", "confidence", "key_catalysts",
            "key_risks", "favored_exposures", "positioning_summary",
        )}
        params = {
            "region": region.lower(), "asof": asof,
            "regime": view.get("regime"),
            "headline": view.get("headline"),
            "thesis": view.get("thesis"),
            "variant_view": view.get("variant_view"),
            "confidence": view.get("confidence"),
            "catalysts": json.dumps(view.get("key_catalysts") or []),
            "risks": json.dumps(view.get("key_risks") or []),
            "exposures": json.dumps(view.get("favored_exposures") or {}),
            "positioning": view.get("positioning_summary"),
            "mv": view.get("model_version", MACRO_VIEW_MODEL),
            "sections": json.dumps(sections),
        }
        with eng.connect() as conn:
            if is_pg:
                conn.execute(text("""
                    INSERT INTO macro_view
                      (region, asof_date, regime, headline, thesis, variant_view,
                       confidence, key_catalysts, key_risks, favored_exposures,
                       positioning_summary, model_version, sections)
                    VALUES
                      (:region, :asof, :regime, :headline, :thesis, :variant_view,
                       :confidence, CAST(:catalysts AS jsonb), CAST(:risks AS jsonb),
                       CAST(:exposures AS jsonb), :positioning, :mv,
                       CAST(:sections AS jsonb))
                    ON CONFLICT (region, asof_date) DO UPDATE SET
                      regime = EXCLUDED.regime,
                      headline = EXCLUDED.headline,
                      thesis = EXCLUDED.thesis,
                      variant_view = EXCLUDED.variant_view,
                      confidence = EXCLUDED.confidence,
                      key_catalysts = EXCLUDED.key_catalysts,
                      key_risks = EXCLUDED.key_risks,
                      favored_exposures = EXCLUDED.favored_exposures,
                      positioning_summary = EXCLUDED.positioning_summary,
                      model_version = EXCLUDED.model_version,
                      sections = EXCLUDED.sections,
                      created_at = now()
                """), params)
            else:
                conn.execute(text("""
                    INSERT INTO macro_view
                      (region, asof_date, regime, headline, thesis, variant_view,
                       confidence, key_catalysts, key_risks, favored_exposures,
                       positioning_summary, model_version, sections)
                    VALUES
                      (:region, :asof, :regime, :headline, :thesis, :variant_view,
                       :confidence, :catalysts, :risks, :exposures, :positioning,
                       :mv, :sections)
                    ON CONFLICT(region, asof_date) DO UPDATE SET
                      regime = excluded.regime,
                      headline = excluded.headline,
                      thesis = excluded.thesis,
                      variant_view = excluded.variant_view,
                      confidence = excluded.confidence,
                      key_catalysts = excluded.key_catalysts,
                      key_risks = excluded.key_risks,
                      favored_exposures = excluded.favored_exposures,
                      positioning_summary = excluded.positioning_summary,
                      model_version = excluded.model_version,
                      sections = excluded.sections
                """), params)
            conn.commit()
    except Exception as e:
        log.warning("macro_view: persist failed (non-blocking): %s", e)


# ---------------------------------------------------------------------------
# Public batch entry
# ---------------------------------------------------------------------------

def generate_macro_view(region: str = "us") -> dict:
    """Author the Dawo Macro View for a region. Assembles the full substrate,
    calls Sonnet once for the house thesis + variant view, validates, persists,
    and caches. On LLM failure (or when the flag is off but a no-paid-call view
    is still useful) falls back to a DETERMINISTIC view built from the substrate
    so there is ALWAYS a view. Never raises.

    Returns ``{"ok": bool, "view": {...}, ...}``.

    When ``MACRO_VIEW_ENABLED`` is off this no-ops WITHOUT a paid LLM call — it
    still builds + persists the deterministic substrate view (cheap, no API
    spend) so the desk has a view before the flag is flipped on in prod.
    """
    region = (region or "us").lower()

    try:
        sub = _assemble_substrate(region)
    except Exception as e:
        log.exception("macro_view: substrate assembly failed: %s", e)
        sub = {"region": region, "regime": None}
    regime_label = (sub.get("regime") or {}).get("regime")

    # Flag off → no paid call; persist the deterministic substrate view.
    if not MACRO_VIEW_ENABLED:
        view = _deterministic_view(sub)
        _persist_view(region, view)
        _cache_set(region, view)
        return {"ok": True, "view": view, "fallback": True, "reason": "feature_disabled"}

    cached = _cache_get(region)
    if cached:
        return {"ok": True, "view": cached, "cached": True}

    # ── LLM path ──
    try:
        context = _render_substrate_context(sub)
        try:
            from ..integrations.openai_llm import complete_json
            raw = complete_json(
                "macro_view",
                system=MACRO_VOICE_PROMPT,
                user=context,
                schema_hint=VIEW_SCHEMA,
                model=MACRO_VIEW_MODEL,
            )
        except Exception as e:
            log.warning("macro_view: LLM call failed, using deterministic fallback: %s", e)
            view = _deterministic_view(sub)
            _persist_view(region, view)
            _cache_set(region, view)
            return {"ok": True, "view": view, "fallback": True, "reason": f"llm_error:{e}"}

        view = _normalize_view(raw, regime_label)
        if view is None:
            log.warning("macro_view: invalid LLM schema, using deterministic fallback")
            view = _deterministic_view(sub)
            _persist_view(region, view)
            _cache_set(region, view)
            return {"ok": True, "view": view, "fallback": True, "reason": "invalid_response_schema"}

        _persist_view(region, view)
        _cache_set(region, view)
        log.info(
            "macro_view: %s — regime=%s confidence=%s lean=%d avoid=%d",
            region, view.get("regime"), view.get("confidence"),
            len(view.get("favored_exposures", {}).get("lean_into", [])),
            len(view.get("favored_exposures", {}).get("avoid", [])),
        )
        return {"ok": True, "view": view}
    except Exception as e:
        log.exception("macro_view: generate failed, deterministic fallback: %s", e)
        try:
            view = _deterministic_view(sub)
            _persist_view(region, view)
            _cache_set(region, view)
            return {"ok": True, "view": view, "fallback": True, "reason": str(e)}
        except Exception as e2:
            return {"ok": False, "error": str(e2)}


# ---------------------------------------------------------------------------
# Per-read helper (dict | None, never raise)
# ---------------------------------------------------------------------------

def get_macro_view(region: str = "us") -> dict | None:
    """Read the latest persisted Dawo Macro View for a region. Returns the view
    dict (sections + regime + confidence + model_version + asof_date) or None."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT region, asof_date, regime, headline, thesis, variant_view,
                       confidence, key_catalysts, key_risks, favored_exposures,
                       positioning_summary, model_version, created_at
                FROM macro_view
                WHERE region = :r
                ORDER BY asof_date DESC
                LIMIT 1
            """), {"r": region.lower()}).fetchone()
        if not row:
            return None
        return {
            "region": row[0],
            "asof_date": str(row[1]) if row[1] is not None else None,
            "regime": row[2],
            "headline": row[3],
            "thesis": row[4],
            "variant_view": row[5],
            "confidence": row[6],
            "key_catalysts": _json_loads_safe(row[7]) or [],
            "key_risks": _json_loads_safe(row[8]) or [],
            "favored_exposures": _json_loads_safe(row[9]) or {},
            "positioning_summary": row[10],
            "model_version": row[11],
            "created_at": str(row[12]) if row[12] is not None else None,
        }
    except Exception as e:
        log.debug("get_macro_view(%s) failed: %s", region, e)
        return None
