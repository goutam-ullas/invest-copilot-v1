# app/evals/v4_comparative_ranking.py
"""Restructured analyst: COMPARATIVE, price-blind within-sector ranking.

Structural fix for the two findings the isolated-valuation task produced:
  - within-sector rank was extracted as a by-product of N independent single-name
    valuations (the noisiest way to get a relative ordering), and
  - the center hugged consensus because the model was handed Street targets.

Here the unit of work is a SECTOR PEER SET at an anchor. The model is asked the
question we actually care about — "rank these peers by forward total return" —
PRICE-BLIND (no spot, no Street target, no market cap), justified by the relative
operating/competitive differences. One call ranks the whole sector (cheaper than
N valuations), and its output IS the within-sector signal.

This harness assembles peer sets from the held universe (cells we already have
realized outcomes for), calls the model (or a deterministic stub in dry-run),
scores the ranking's within-sector IC, and compares it head-to-head with the
isolated-valuation A+B champion and PIT momentum on the SAME cells via the
`forecast_significance` harness. Dry-run is zero-cost so the prompt/design can be
eyeballed before any spend; the paid path is gated behind --run-llm --yes.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from typing import Any

from ..db import get_engine
from . import forecast_significance as fs
from . import model_scorecard as scorecard
from . import v4_factor_baseline as fb
from . import v4_sota_analyst_packets as sota

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)
MIN_PEERS = 3            # a within-sector ranking needs at least 3 names
MODEL_VERSION = "comparative_rank_blind:v1"

RANKING_SCHEMA_HINT = {
    "rankings": (
        "list, one per supplied peer, of {symbol, rank (1=best expected forward "
        "return), expected_return_180d (decimal), expected_return_365d (decimal), "
        "conviction (0-1), rationale (<=200 chars, cite the RELATIVE operating or "
        "competitive difference vs the other peers that drives this ordering)}"
    ),
}


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


import re

# Price / rating language that must not reach a PRICE-BLIND ranker. Mirrors the
# quant_briefing blind linter's snippet patterns so scrubbed news is safe to keep.
_PRICE_LANG = re.compile(
    r"\$\s?\d|\bprice target|\b(?:up|down)grade|\brating\b|\bbuy\b|\bsell\b|\bhold\b|"
    r"shares?\b.*\b(?:surg|plung|jump|slump|rose|fell|rall|slid|gain|drop|sank|soar)|"
    r"\bstock\b.*\b(?:surg|plung|rose|fell|rall|gain|drop)|\d+%\s*(?:up|down|gain|loss|lower|higher)",
    re.IGNORECASE)


def _price_tainted(s: dict[str, Any]) -> bool:
    blob = f"{s.get('title') or ''} {s.get('text') or ''}"
    return bool(_PRICE_LANG.search(blob))


def _compact_snippet(s: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(s.get(k))[:280] if k == "text" else s.get(k))
            for k in ("source", "section", "published_at", "title", "text")
            if s.get(k) is not None}


def _recent_snippets(snippets: list, anchor: str, *, max_age_days: int = 730,
                     limit: int = 6) -> list[dict[str, Any]]:
    """Keep PIT snippets within max_age_days of the anchor, newest first."""
    from ..engines.expectations import common
    a = common._to_dt(anchor)
    scored = []
    for s in snippets:
        if not isinstance(s, dict) or _price_tainted(s):
            continue  # drop price/rating chatter to stay price-blind
        pub = common._to_dt(s.get("published_at")) if s.get("published_at") else None
        if a is not None and pub is not None:
            age = (a - pub).days
            if age < 0 or age > max_age_days:
                continue
            scored.append((pub, s))
        else:
            scored.append((None, s))
    scored.sort(key=lambda x: (x[0] is not None, x[0]), reverse=True)
    return [_compact_snippet(s) for _, s in scored[:limit]]


_ANON_STRIP = ("symbol", "anchor", "latest_period")  # identity hints removed when anonymized


def _compact_peer(conn, *, symbol: str, anchor: str, region: str,
                  max_snippets: int = 6, label: str | None = None,
                  include_news: bool = True) -> dict[str, Any] | None:
    """PRICE-BLIND, leak-free PIT context for one peer.

    Fundamentals come from the PIT `pit_fundamentals` assembler (build_pack's
    structured evidence is NON-PIT and withheld — see the LEAK GUARD). Only dated,
    price-scrubbed `snippets` are PIT-safe qualitative context.

    label!=None -> ANONYMIZED arm: the peer is presented as a generic label with
    identity hints stripped (no real ticker/name, no fiscal-period date) and NO
    news (news names the company). This removes the model's ability to recall the
    real name's realized outcome, isolating fundamental reasoning from
    training-data memorization.
    """
    try:
        from ..engines.quant_briefing import build_pack
        pack = build_pack(symbol, region, blind=True, as_of=anchor, conn=conn)
    except Exception:
        pack = None
    if not isinstance(pack, dict) or not pack.get("ok"):
        return None
    ev = pack.get("evidence") or {}
    from . import pit_fundamentals as pitf
    fund = pitf.pit_fundamentals(conn, symbol=symbol, anchor=anchor)
    if label is not None:
        if isinstance(fund, dict):
            fund = {k: v for k, v in fund.items() if k not in _ANON_STRIP}
        peer = {"company": label, "sector": ev.get("sector"), "pit_fundamentals": fund}
    else:
        peer = {
            "symbol": symbol.upper(),
            "sector": ev.get("sector"),
            "pit_fundamentals": fund,
            "news_filings": (_recent_snippets(ev.get("snippets") or [], anchor,
                                              limit=max_snippets)
                             if include_news else None),
        }
    return {k: v for k, v in peer.items() if v not in (None, {}, [])}


_ANON_CLAUSE = """
The companies are ANONYMIZED (Company A, B, C, ...). You do NOT know which real
companies these are — do not guess. Rank PURELY on the supplied point-in-time
fundamentals; refer to each peer by its given label.
"""


def _system_prompt(anonymized: bool = False) -> str:
    anon = _ANON_CLAUSE if anonymized else ""
    return f"""You are a state-of-the-art buy-side sector analyst running a
point-in-time, price-blind ranking exercise. You are given several companies in
ONE sector as of an anchor date, described only by their point-in-time
fundamentals and business — NO price, NO analyst target, NO market cap.{anon}

Your ONE job: rank these peers by expected TOTAL RETURN over each requested
horizon, using only the supplied point-in-time facts. This is a relative
exercise — what matters is the ORDER and the SPREAD between names, not absolute
valuation. Be decisive: express real conviction about which names out- and
under-perform. Do NOT assign near-identical expected returns to every peer; if
you cannot differentiate two names, say so with your conviction score, but still
break the tie on the operating evidence.

For each peer give expected_return_180d and expected_return_365d (decimals, may
be negative), a rank (1 = highest expected return), a conviction 0-1, and a
<=200-char rationale that cites the RELATIVE operating or competitive difference
(demand, share, margin trajectory, capital intensity, pricing power, cycle
position) that puts this name above or below its peers. Never use post-anchor
outcomes. Return only JSON matching the schema hint."""


def _user_prompt(*, sector: str, anchor: str, peers: list[dict], horizons: list[int]) -> str:
    return sota._compact_json({
        "task": "rank_sector_peers_by_forward_return",
        "sector": sector,
        "anchor": anchor,
        "horizons": horizons,
        "instruction": "rank ALL peers; output one row per peer",
        "peers": peers,
    })


def _peer_id(p: dict) -> str:
    return str(p.get("symbol") or p.get("company") or "")


def _stub_rankings(peers: list[dict], anchor: str) -> dict[str, Any]:
    """Deterministic dry-run stub (no LLM): order by a stable hash, spread returns."""
    order = sorted(peers, key=lambda p: hash((_peer_id(p), anchor)) & 0xffff)
    n = len(order)
    out = []
    for i, p in enumerate(order):
        er = round(0.20 - 0.40 * (i / max(1, n - 1)), 4)  # +20% .. -20% spread
        out.append({"symbol": _peer_id(p), "rank": i + 1,
                    "expected_return_180d": round(er / 2, 4),
                    "expected_return_365d": er, "conviction": 0.5,
                    "rationale": "stub"})
    return {"rankings": out}


def _call(provider: str, model: str, system: str, user: str) -> dict[str, Any]:
    if provider == "anthropic":
        from ..integrations.openai_llm import _call_claude
        return _call_claude(system, user, RANKING_SCHEMA_HINT, model)
    from ..integrations.openai_llm import _call_openai
    return _call_openai(system, user, RANKING_SCHEMA_HINT, model)


def _ranking_metric_rows(rankings: dict[str, Any], *, sector: str, anchor: str,
                         context: dict, horizons: list[int],
                         label2sym: dict[str, str] | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for r in (rankings.get("rankings") or []):
        raw_id = str(r.get("symbol") or r.get("company") or "").strip()
        if label2sym:  # anonymized arm returns labels; map back to real ticker
            sym = (label2sym.get(raw_id) or label2sym.get(raw_id.upper()) or "").upper()
        else:
            sym = raw_id.upper()
        meta = context.get((sym, anchor))
        if not meta:
            continue
        for h in horizons:
            er = _safe_float(r.get(f"expected_return_{int(h)}d"))
            rr = meta.get(f"realized_{int(h)}d")
            if er is None or rr is None:
                continue
            rows.append({"symbol": sym, "anchor": anchor, "horizon": int(h),
                         "sector": sector, "implied_return": er,
                         "realized_return": float(rr), "crps": None})
    return rows


def run(*, anchors, horizons, region: str = DEFAULT_REGION, min_peers: int = MIN_PEERS,
        run_llm: bool = False, seat: str = "a1", n_boot: int = 1000,
        anonymize: bool = False, include_news: bool = True,
        model_override: str | None = None, provider_override: str | None = None,
        conn=None) -> dict[str, Any]:
    own = conn is None
    if own:
        conn = get_engine().connect()
    try:
        # champion + momentum + context from the existing baseline machinery
        ab, _street, context = fb._model_metric_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        factors = fb._factor_metric_rows(
            conn, anchors=anchors, horizons=horizons, region=region, context=context)
        # group held symbols by sector
        by_sector: dict[str, set] = {}
        for (sym, anc), meta in context.items():
            by_sector.setdefault(meta.get("sector") or "UNKNOWN", set()).add(sym)

        seat_spec = sota._seat_spec(seat_id=seat, default_provider=(
            "anthropic" if seat == "a1" else "openai"))
        provider, model = seat_spec["provider"], seat_spec["model"]
        if model_override:  # cutoff-matched validation: pin an outcome-blind model
            model = model_override
            provider = provider_override or (
                "anthropic" if "claude" in model_override.lower() else "openai")

        rank_rows: list[dict[str, Any]] = []
        calls, cost = [], 0.0
        for anchor in anchors:
            for sector, syms in sorted(by_sector.items()):
                peers_syms = sorted(s for s in syms if context.get((s, anchor)))
                if len(peers_syms) < min_peers:
                    continue
                # assign anonymized labels deterministically (stable per call)
                label2sym: dict[str, str] = {}
                peers = []
                for i, s in enumerate(peers_syms):
                    label = f"Company_{chr(65 + i)}" if anonymize else None
                    p = _compact_peer(conn, symbol=s, anchor=anchor, region=region,
                                      label=label, include_news=include_news)
                    if not p:
                        continue
                    peers.append(p)
                    if label is not None:
                        label2sym[label] = s.upper()
                if len(peers) < min_peers:
                    continue
                system = _system_prompt(anonymized=anonymize)
                user = _user_prompt(sector=sector, anchor=anchor, peers=peers, horizons=horizons)
                est = sota.estimate_call_cost_usd(
                    provider=provider, model=model,
                    input_tokens=sota._estimate_tokens(system) + sota._estimate_tokens(user))
                cost += est["estimated_usd"]
                calls.append({"anchor": anchor, "sector": sector, "n_peers": len(peers),
                              **est})
                if run_llm:
                    try:
                        raw = _call(provider, model, system, user)
                    except Exception as exc:
                        log.warning("rank call failed %s %s: %s", sector, anchor, exc)
                        continue
                else:
                    raw = _stub_rankings(peers, anchor)
                rank_rows.extend(_ranking_metric_rows(
                    raw, sector=sector, anchor=anchor, context=context,
                    horizons=horizons, label2sym=(label2sym or None)))
    finally:
        if own:
            conn.close()

    def by_h(rows, h):
        return [r for r in rows if int(r.get("horizon") or 0) == int(h)]

    result: dict[str, Any] = {
        "ok": True, "version": MODEL_VERSION, "run_llm": run_llm,
        "seat": seat, "provider": provider, "model": model,
        "n_llm_calls_made": (len(calls) if run_llm else 0),
        "estimated_cost_usd": round(cost, 4), "n_sector_anchor_calls": len(calls),
        "anonymize": anonymize, "include_news": include_news,
        "anchors": anchors, "horizons": horizons, "by_horizon": {},
    }
    for h in horizons:
        hs = str(h)
        rr = by_h(rank_rows, h)
        result["by_horizon"][hs] = {
            "n_ranked_cells": len(rr),
            "comparative_within_sector_ic": fs.bootstrap_ci(rr, "sn_ic", n_boot=n_boot) if rr else None,
            "vs_champion": fs.compare(rr, by_h(ab, h), label_a="comparative", label_b="champion", n_boot=n_boot) if rr else None,
            "vs_momentum": fs.compare(rr, by_h(factors["momentum"], h), label_a="comparative", label_b="momentum", n_boot=n_boot) if rr else None,
        }
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--min-peers", type=int, default=MIN_PEERS)
    ap.add_argument("--seat", default="a1", choices=("a1", "a2"))
    ap.add_argument("--run-llm", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--anonymize", action="store_true",
                    help="Anonymized arm: generic labels, no names/news — isolates "
                         "fundamental reasoning from training-data memorization.")
    ap.add_argument("--no-news", action="store_true",
                    help="Named arm without news (fundamentals-only control).")
    ap.add_argument("--model", default=None,
                    help="Override the seat model (e.g. a cutoff-matched, outcome-blind "
                         "model like claude-3-5-sonnet-20240620 for the 2025 anchor).")
    ap.add_argument("--provider", default=None)
    ap.add_argument("--show-prompt", action="store_true",
                    help="Print the system prompt and one example user prompt, then exit.")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    if args.show_prompt:
        anchors = [a.strip() for a in args.anchors.split(",") if a.strip()]
        horizons = [int(x) for x in args.horizons.split(",") if x.strip()]
        anc = anchors[-1]
        with get_engine().connect() as conn:
            ctx = scorecard._load_context_meta(
                conn, symbols=list(fb.snr.hyb._symbols_from_sources(
                    fb.hyb._load_source_rows(conn, anchors=[anc], horizons=horizons, region=args.region))),
                anchors=[anc], region=args.region)
            bysec: dict[str, list[str]] = {}
            for (sym, a), m in ctx.items():
                if a == anc:
                    bysec.setdefault(m.get("sector") or "UNKNOWN", []).append(sym)
            sector = max(bysec, key=lambda s: len(bysec[s]))
            peers = [p for s in sorted(bysec[sector])[:args.min_peers + 1]
                     if (p := _compact_peer(conn, symbol=s, anchor=anc, region=args.region))]
        print("================= SYSTEM PROMPT =================\n")
        print(_system_prompt())
        print(f"\n============ EXAMPLE USER PROMPT ({sector} @ {anc}, {len(peers)} peers) ============\n")
        print(json.dumps(json.loads(_user_prompt(
            sector=sector, anchor=anc, peers=peers, horizons=horizons)), indent=2)[:6000])
        return 0
    if args.run_llm and not args.yes:
        print(json.dumps({"ok": False, "error": "refusing_paid_llm_without_yes"}, indent=2))
        return 2
    res = run(anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
              horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
              region=args.region, min_peers=args.min_peers, seat=args.seat,
              run_llm=args.run_llm, anonymize=args.anonymize,
              include_news=not (args.no_news or args.anonymize),
              model_override=args.model, provider_override=args.provider)
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
