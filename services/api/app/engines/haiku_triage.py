from __future__ import annotations

"""
Haiku triage — Stage 1 of the smart candidate funnel.

A cheap single-shot Haiku score (0-100) for whether a symbol is worth the
expensive Opus deep-analysis loop. Reads a compact quant snapshot from
`screen_results` (no extra API calls) and returns a structured score via a
tool-use call. ~$0.005-0.01/symbol; ~$7 for the full 2,500 universe.

Stage 1 is validation-only: we run this over symbols that ALREADY have an
Opus `lead_analyst:v1` verdict and check whether the cheap triage score
predicts the expensive verdict. If it does, the triage is a valid pre-filter
to widen the funnel cheaply. Persistence + promotion gating come in Stage 2.

Returns dict | never raises (per the engine contract).
"""

import logging
import os
from typing import Any

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)

_MODEL = os.getenv("HAIKU_TRIAGE_MODEL", settings.NEWS_CLASSIFIER_HAIKU_MODEL)

# Haiku 4.5 pricing (matches news_classifier constants).
_PRICE_INPUT = 1.00
_PRICE_OUTPUT = 5.00
_PRICE_CACHE_READ = 0.10
_PRICE_CACHE_CREATE = 1.25

_SYSTEM = (
    "You are a fast equity-research triage screener deciding which stocks deserve "
    "EXPENSIVE deep fundamental analysis. For the ONE stock below, weigh: valuation "
    "vs the sell-side price target (upside/downside), growth & quality, momentum, "
    "recent NEWS / REGULATORY / DEMAND signals, peer cross-read, and risk. Estimate "
    "the 12-month risk/reward and score 0-100:\n"
    "  80-100: compelling asymmetric setup — large mispricing vs target, strong "
    "catalyst, accelerating demand, OR a clear short.\n"
    "  50-79: a real opportunity worth deep work.\n"
    "  20-49: marginal — roughly fairly valued, mixed signals.\n"
    "  0-19: clear pass — no edge or cheap-for-a-reason.\n"
    "USE THE FULL 0-100 RANGE — do NOT cluster scores in the middle; differentiate. "
    "This is a WIDE-NET pre-filter and the deep analysis is the precision stage, so "
    "set promote=true GENEROUSLY: promote anything with plausible asymmetry or an "
    "active catalyst, not just the obvious picks."
)

_TOOL = {
    "name": "submit_triage",
    "description": "Submit the triage score for this stock.",
    "input_schema": {
        "type": "object",
        "properties": {
            "triage_score": {
                "type": "integer",
                "description": "0-100 attractiveness as a deep-analysis candidate.",
            },
            "lean": {"type": "string", "enum": ["bullish", "neutral", "bearish"]},
            "promote": {
                "type": "boolean",
                "description": "true if this name is worth a full deep analysis.",
            },
            "reason": {"type": "string", "description": "<= 20 words."},
        },
        "required": ["triage_score", "lean", "promote", "reason"],
    },
}

_SNAPSHOT_COLS = [
    "name", "sector", "industry", "market_cap", "price", "pe_fwd", "ps_fwd",
    "ev_ebitda", "ebitda_margin", "roe", "net_debt_ebitda", "div_yield",
    "rev_cagr_3y", "eps_cagr_3y", "mom_12m", "vol_1y", "drawdown_1y", "peg",
    "roic", "eps_growth", "score_value", "score_growth", "score_quality",
    "score_momentum", "score_risk", "score_total",
]

_PCT_FIELDS = {"ebitda_margin", "roe", "div_yield", "rev_cagr_3y", "eps_cagr_3y",
               "mom_12m", "vol_1y", "drawdown_1y", "roic", "eps_growth"}


def build_snapshot(symbol: str, conn: Any) -> str | None:
    """Compact text snapshot from the latest screen_results row. None when the
    symbol isn't in the scored universe."""
    try:
        row = conn.execute(
            text(
                "SELECT " + ", ".join(_SNAPSHOT_COLS) + " FROM screen_results "
                "WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"
            ),
            {"s": symbol.upper()},
        ).mappings().fetchone()
    except Exception as e:
        log.warning("haiku_triage.build_snapshot(%s) failed: %s", symbol, e)
        return None
    if not row:
        return None
    m = dict(row)
    lines = [f"Symbol: {symbol.upper()}"]
    name = m.get("name")
    if name:
        lines.append(f"Name: {name}")
    mc = m.get("market_cap")
    if mc:
        lines.append(f"Market cap: ${float(mc) / 1e9:,.1f}B")
    for k in _SNAPSHOT_COLS:
        if k in ("name", "market_cap"):
            continue
        v = m.get(k)
        if v is None:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            lines.append(f"{k}: {v}")
            continue
        if k in _PCT_FIELDS:
            lines.append(f"{k}: {fv * 100:.1f}%")
        elif k.startswith("score_"):
            lines.append(f"{k}: {fv:.0f}/100")
        else:
            lines.append(f"{k}: {fv:.2f}")

    # ── Enrichment: the independent / forward signals the Opus loop weighs
    # (sell-side target upside, estimate revisions, regulatory/alt-demand/
    # news/peer). Each guarded — a miss never blocks the snapshot. ──
    price = None
    try:
        price = float(m.get("price")) if m.get("price") is not None else None
    except (TypeError, ValueError):
        price = None
    sym_u = symbol.upper()

    try:
        sr = conn.execute(text(
            "SELECT target_mean, target_low, target_high, consensus_rating, "
            "buy_count, hold_count, sell_count FROM sell_side_ratings "
            "WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"
        ), {"s": sym_u}).mappings().fetchone()
        if sr:
            tm = sr.get("target_mean")
            if tm and price:
                up = (float(tm) / price - 1) * 100
                lines.append(f"Sell-side PT: ${float(tm):.2f} ({up:+.0f}% vs price); "
                             f"range ${float(sr.get('target_low') or 0):.0f}-${float(sr.get('target_high') or 0):.0f}")
            if sr.get("consensus_rating"):
                lines.append(f"Consensus rating: {sr.get('consensus_rating')} "
                             f"(buy {sr.get('buy_count') or 0}/hold {sr.get('hold_count') or 0}/sell {sr.get('sell_count') or 0})")
    except Exception:
        pass

    try:
        from .consensus_engine import compute_revision_momentum
        rm = compute_revision_momentum(sym_u, conn)
        if rm is not None:
            lines.append(f"Estimate revision momentum 90d: {float(rm):+.1f}%")
    except Exception:
        pass

    try:
        from .regulatory_engine import fetch_regulatory_signal
        reg = fetch_regulatory_signal(sym_u)
        if reg and reg.get("note") and reg["note"] != "no material regulatory signal":
            lines.append(f"Regulatory/govt: {reg['note']}")
    except Exception:
        pass

    try:
        from .alt_demand_engine import fetch_alt_demand_signal
        ad = fetch_alt_demand_signal(sym_u)
        if ad and ad.get("note"):
            lines.append(f"Alt-demand: {ad['note']}")
    except Exception:
        pass

    try:
        from .peer_crossread import fetch_peer_crossread
        xr = fetch_peer_crossread(sym_u, conn=conn)
        if xr:
            bits = []
            if xr.get("growth_vs_peers"):
                bits.append(f"growth {xr['growth_vs_peers']} vs peers")
            if xr.get("guidance_divergence"):
                bits.append("guidance DIVERGES from peers")
            if bits:
                lines.append("Peer cross-read: " + "; ".join(bits))
    except Exception:
        pass

    try:
        from .news_summarizer import render_news_block
        nb = render_news_block(sym_u)
        if nb:
            first = " ".join(nb.split())[:240]
            lines.append(f"Recent news: {first}")
    except Exception:
        pass

    return "\n".join(lines)


def _cost(usage: Any) -> tuple[float, dict]:
    in_t = int(getattr(usage, "input_tokens", 0) or 0)
    out_t = int(getattr(usage, "output_tokens", 0) or 0)
    cr_t = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    cc_t = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    cost = (
        in_t * _PRICE_INPUT + out_t * _PRICE_OUTPUT
        + cr_t * _PRICE_CACHE_READ + cc_t * _PRICE_CACHE_CREATE
    ) / 1_000_000.0
    return cost, {"input_tokens": in_t, "output_tokens": out_t,
                  "cache_read_input_tokens": cr_t, "cache_creation_input_tokens": cc_t}


def triage_symbol(symbol: str, snapshot: str, *, channels: list[str] | None = None,
                  client: Any = None) -> dict:
    """Single Haiku call → {ok, triage_score, lean, promote, reason, cost_usd, usage}.
    Never raises."""
    if not snapshot:
        return {"ok": False, "reason": "no_snapshot", "cost_usd": 0.0}
    if client is None:
        try:
            import anthropic
        except Exception as e:
            return {"ok": False, "reason": f"sdk_missing:{e}", "cost_usd": 0.0}
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {"ok": False, "reason": "api_key_missing", "cost_usd": 0.0}
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0)
        except Exception as e:
            return {"ok": False, "reason": f"client_init:{e}", "cost_usd": 0.0}

    user = snapshot
    if channels:
        user = f"Surfaced by channels: {', '.join(channels)}\n\n{snapshot}"

    sys_arg = [{"type": "text", "text": _SYSTEM, "cache_control": {"type": "ephemeral"}}]
    tool_arg = dict(_TOOL)
    tool_arg["cache_control"] = {"type": "ephemeral"}
    try:
        resp = client.messages.create(
            model=_MODEL,
            max_tokens=200,
            system=sys_arg,
            tools=[tool_arg],
            tool_choice={"type": "tool", "name": "submit_triage"},
            messages=[{"role": "user", "content": user}],
        )
    except Exception as e:
        log.warning("haiku_triage api error (%s): %s", symbol, e)
        return {"ok": False, "reason": f"api_error:{e}", "cost_usd": 0.0}

    view: dict[str, Any] = {}
    for block in getattr(resp, "content", []) or []:
        if getattr(block, "type", "") == "tool_use":
            view = dict(getattr(block, "input", {}) or {})
            break
    cost, usage = _cost(getattr(resp, "usage", None))
    if not view:
        return {"ok": False, "reason": "no_tool_use", "cost_usd": cost, "usage": usage}
    try:
        score = int(view.get("triage_score"))
    except (TypeError, ValueError):
        score = None
    return {
        "ok": score is not None,
        "symbol": symbol.upper(),
        "triage_score": score,
        "lean": view.get("lean"),
        "promote": bool(view.get("promote")),
        "reason": view.get("reason"),
        "cost_usd": round(cost, 5),
        "usage": usage,
    }


def run_triage(symbols: list[str], conn: Any, *, client: Any = None) -> dict:
    """Triage a list of symbols. Returns {ok, results, n, cost_usd}.
    `conn` provides screen_results snapshots. Never raises."""
    results: list[dict] = []
    total = 0.0
    if client is None:
        try:
            import anthropic
            client = anthropic.Anthropic(
                api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(), timeout=60.0)
        except Exception as e:
            return {"ok": False, "reason": f"client_init:{e}", "results": [], "n": 0, "cost_usd": 0.0}
    for sym in symbols:
        snap = build_snapshot(sym, conn)
        if not snap:
            results.append({"ok": False, "symbol": sym.upper(), "reason": "no_snapshot"})
            continue
        r = triage_symbol(sym, snap, client=client)
        total += float(r.get("cost_usd") or 0.0)
        results.append(r)
    return {"ok": True, "results": results, "n": len(results), "cost_usd": round(total, 4)}
