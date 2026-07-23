# app/evals/frontier_levers.py
"""Phase 2 — new FRONTIER LLM seats for the ensemble: F4 (management execution), F5 (guidance inflection),
and structured variant-perception. Each is a distinct orthogonal INEFFICIENCY seat the current ensemble lacks.

Per the ensemble reframe: these enter the equal-weighted ensemble at 1/N once they clear a durability floor.
Each judge accepts a `model` param → run cutoff-clean gpt-4o for the 2024-25 capability-FLOOR backtest, and
Claude Opus for the forward-ledger + qualitative screen (leak-safe: current anchor / output-quality). All PIT.

    python -m app.evals.frontier_levers qual        # qualitative Opus screen on current names (leak-safe)
"""
from __future__ import annotations

import json
import logging
import os

from sqlalchemy import text

from ..db import get_engine
from . import alpha_phase_a as pa
from . import evidence_pack as ep
from . import variant_expectations as ve

log = logging.getLogger(__name__)

JUDGE_MODEL = "openai/gpt-4o"


# ---------------------------------------------------------------------------
# PIT context readers
# ---------------------------------------------------------------------------

def _f4_track_record(conn, sym: str, anchor: str, n_q: int = 8) -> list[dict]:
    """PIT beat/miss history: quarters REPORTED on/before the anchor (reported_at <= anchor)."""
    try:
        rows = conn.execute(text("""
            SELECT period_end, actual_eps, estimated_eps, surprise_pct, surprise_dir, revenue_actual, revenue_estimated
              FROM earnings_actuals
             WHERE symbol=:s AND reported_at IS NOT NULL AND CAST(reported_at AS text) <= :a
             ORDER BY period_end DESC LIMIT :n"""), {"s": sym.upper(), "a": anchor, "n": n_q}).fetchall()
    except Exception:
        conn.rollback()
        return []
    out = []
    for r in rows:
        out.append({"period": str(r[0])[:10], "actual_eps": r[1], "est_eps": r[2],
                    "surprise_pct": r[3], "dir": r[4]})
    return out


def _f5_guidance_traj(conn, sym: str, anchor: str, n_q: int = 4) -> list[dict]:
    """PIT forward-guidance trajectory: last n_q transcripts with call_date <= anchor (structured raise/cut/tone)."""
    try:
        rows = conn.execute(text("""
            SELECT quarter_label, forward_guidance, call_date FROM earnings_transcript_signals
             WHERE symbol=:s AND call_date <= :a ORDER BY call_date DESC LIMIT :n"""),
            {"s": sym.upper(), "a": anchor, "n": n_q}).fetchall()
    except Exception:
        conn.rollback()
        return []
    out = []
    for r in rows:
        fg = r[1]
        if isinstance(fg, str):
            try:
                fg = json.loads(fg)
            except Exception:
                pass
        out.append({"quarter": r[0], "guidance": fg})
    return out


def _parse_signal(txt: str, key: str) -> dict | None:
    if not txt:
        return None
    s = txt.strip()
    if "```" in s:  # strip markdown fences some models add
        s = s.split("```")[1] if s.count("```") >= 2 else s.replace("```json", "").replace("```", "")
        s = s.replace("json\n", "", 1)
    try:
        d = json.loads(s[s.find("{"): s.rfind("}") + 1])
        return d if key in d else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# The three frontier seats
# ---------------------------------------------------------------------------

def mgmt_quality_judge(conn, sym, anchor, ev, model=JUDGE_MODEL, pack=None) -> dict | None:
    """F4 — management EXECUTION quality vs what's priced. Given the PIT beat/miss track record + evidence,
    judge whether management's execution credibility is UNDER- or OVER-appreciated by the market (a
    promise-vs-deliver edge). Returns {execution_edge[-1..1], confidence, rationale}."""
    if not os.getenv("OPENAI_API_KEY") and not os.getenv("ANTHROPIC_API_KEY"):
        return None
    tr = _f4_track_record(conn, sym, anchor)
    if len(tr) < 3:
        return None
    prompt = (
        f"You are a buy-side analyst assessing the company {sym}'s MANAGEMENT EXECUTION quality. Below is its "
        f"point-in-time earnings beat/miss track record (most recent first) and qualitative evidence.\n"
        f"TRACK RECORD: {json.dumps(tr, default=str)}\n"
        "Judge whether this management team's ability to DELIVER on its plans is UNDER-appreciated or "
        "OVER-appreciated by the market right now — a reliable-execution team is a durable, often-mispriced edge "
        "(Ainslie/Halvorsen). Consider consistency of beats, guidance credibility, and the evidence.\n"
        "Output ONLY JSON: {\"execution_edge\":<float -1..1, +1=execution strongly UNDER-appreciated (bullish), "
        "-1=execution weakness UNDER-appreciated (bearish), 0=fairly priced>, \"confidence\":<0..1>, "
        "\"rationale\":\"<one line>\"}. You may use your knowledge up to your training cutoff plus this evidence; "
        "do NOT use events after the assessment date.\n\nEVIDENCE:\n" + json.dumps(ev, default=str)[:4000]
        + ("\n\nMARKET SIGNALS:\n" + json.dumps(pack, default=str)[:1500] if pack else ""))
    txt = ve._llm_chat(prompt, model=model, max_tokens=240)
    return _parse_signal(txt, "execution_edge") if txt else None


def guidance_inflection_judge(conn, sym, anchor, ev, model=JUDGE_MODEL, pack=None) -> dict | None:
    """F5 — guidance INFLECTION (change > level). Given the multi-quarter forward-guidance trajectory, judge
    whether management's forward guidance is INFLECTING (accelerating/decelerating) in a way not yet in the price
    — info that PRECEDES reported fundamentals. Returns {inflection[-1..1], confidence, rationale}."""
    if not os.getenv("OPENAI_API_KEY") and not os.getenv("ANTHROPIC_API_KEY"):
        return None
    gt = _f5_guidance_traj(conn, sym, anchor)
    if len(gt) < 2:
        return None
    prompt = (
        f"You are a buy-side analyst assessing the company {sym}'s GUIDANCE INFLECTION. Below is its point-in-time "
        f"multi-quarter forward-guidance trajectory (most recent first) + evidence.\n"
        f"GUIDANCE TRAJECTORY: {json.dumps(gt, default=str)[:2500]}\n"
        "Judge whether management's forward guidance is INFLECTING — accelerating (raises building, tone warming) "
        "or decelerating (cuts building, tone cooling) — in a direction the market has NOT yet priced. Guidance "
        "change PRECEDES reported fundamentals; the edge is spotting the inflection early.\n"
        "Output ONLY JSON: {\"inflection\":<float -1..1, +1=positive inflection under-priced (bullish), -1=negative "
        "inflection under-priced (bearish), 0=none/priced>, \"confidence\":<0..1>, \"rationale\":\"<one line>\"}. "
        "Use knowledge up to your cutoff plus this evidence; NOT events after the assessment date.\n\nEVIDENCE:\n"
        + json.dumps(ev, default=str)[:3500] + ("\n\nMARKET SIGNALS:\n" + json.dumps(pack, default=str)[:1500] if pack else ""))
    txt = ve._llm_chat(prompt, model=model, max_tokens=240)
    return _parse_signal(txt, "inflection") if txt else None


def structured_variant_perception(ev, imp, sym, model=JUDGE_MODEL, pack=None) -> dict | None:
    """Structured variant perception: belief → why-wrong → edge-type → catalyst → KPI, mapped to a numeric
    divergence. Unlike `af` (which forms numeric assumptions) this forces the analyst STRUCTURE and returns the
    divergence + edge-type. Returns {consensus_belief, why_wrong, edge_type, catalyst, key_kpi,
    divergence[-1..1], confidence, rationale}."""
    if not os.getenv("OPENAI_API_KEY") and not os.getenv("ANTHROPIC_API_KEY"):
        return None
    prompt = (
        f"You are a buy-side analyst building a VARIANT-PERCEPTION thesis for {sym}. The market price implies "
        f"(derived deterministically, not a price): {ve._bar_str(imp)}.\n"
        "Produce the structured pitch: (1) the CONSENSUS belief embedded in that priced bar, (2) precisely WHY it "
        "is wrong (or right), (3) the EDGE TYPE (analytical / behavioral / informational / time-horizon), (4) the "
        "CATALYST that closes the gap, (5) the 1-2 KEY KPIs that decide it — then a signed divergence.\n"
        "Output ONLY JSON: {\"consensus_belief\":\"<...>\", \"why_wrong\":\"<...>\", \"edge_type\":\"<...>\", "
        "\"catalyst\":\"<...>\", \"key_kpi\":\"<...>\", \"divergence\":<float -1..1, +1=evidence says the company "
        "BEATS the implied bar (market too pessimistic), -1=MISS (too optimistic)>, \"confidence\":<0..1>, "
        "\"rationale\":\"<one line>\"}. Knowledge up to your cutoff + this evidence; NOT post-date events. Never "
        "state the price. Keep each text field to ONE short phrase so the JSON stays complete.\n\nEVIDENCE:\n"
        + json.dumps(ev, default=str)[:4500]
        + ("\n\nMARKET SIGNALS:\n" + json.dumps(pack, default=str)[:1500] if pack else ""))
    txt = ve._llm_chat(prompt, model=model, max_tokens=700)
    return _parse_signal(txt, "divergence") if txt else None


# ---------------------------------------------------------------------------
# Qualitative screen (leak-safe: current anchor, output quality not prediction)
# ---------------------------------------------------------------------------

def qual_screen(anchor="2026-07-22", n_names=6, model="claude-opus-4-8", region="us") -> dict:
    """Run the 3 frontier seats on current names with a FRONTIER model and surface the outputs for inspection —
    do the judges produce sensible, differentiated, internally-consistent signals? Prunes weak seats pre-spend."""
    from . import easy_games_universe as eg
    from . import assumption_formation as af
    eng = get_engine()
    out = []
    with eng.connect() as conn:
        names = eg.cohort(conn, anchor, pool="easy_games", source="docs", max_names=n_names * 4)
        for sym in names:
            if len(out) >= n_names:
                break
            imp = pa.implied_for(sym, anchor)
            if imp is None or imp.get("implied_5y_cagr") is None:
                continue
            k = af.build_pit_kernel(sym, conn, anchor)
            if k is None:
                continue
            ev = pa.raw_evidence(conn, sym, anchor)
            if pa.evidence_richness(ev) == 0:
                continue
            pack = ep.build_pack(conn, sym, anchor)
            rec = {"sym": sym, "implied_cagr": round(float(imp.get("implied_5y_cagr") or 0), 3)}
            f4 = mgmt_quality_judge(conn, sym, anchor, ev, model=model, pack=pack)
            f5 = guidance_inflection_judge(conn, sym, anchor, ev, model=model, pack=pack)
            svp = structured_variant_perception(ev, imp, sym, model=model, pack=pack)
            rec["f4"] = ({"edge": f4.get("execution_edge"), "conf": f4.get("confidence"),
                          "why": (f4.get("rationale") or "")[:120]} if f4 else "NO_DATA")
            rec["f5"] = ({"infl": f5.get("inflection"), "conf": f5.get("confidence"),
                          "why": (f5.get("rationale") or "")[:120]} if f5 else "NO_DATA")
            rec["svp"] = ({"div": svp.get("divergence"), "edge_type": svp.get("edge_type"),
                           "why_wrong": (svp.get("why_wrong") or "")[:130]} if svp else "NO_DATA")
            out.append(rec)
    cov = {k: sum(1 for r in out if isinstance(r.get(k), dict)) for k in ("f4", "f5", "svp")}
    return {"test": "frontier_qual_screen", "anchor": anchor, "model": model, "n": len(out),
            "coverage": cov, "per_name": out}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    if (sys.argv[1] if len(sys.argv) > 1 else "qual") == "qual":
        print(json.dumps(qual_screen(), indent=2, default=str))
