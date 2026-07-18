# app/evals/alpha_phase_a.py
"""Alpha Phase-A scaffolding — the Expectations-Realism firewall pilot (see docs/forecasting/alpha-proposal-v1.md).

Pipeline PROVEN end-to-end by smoke (2025-06 anchor, GPT-4o judge, OpenRouter key set on worker):
  L1 IMPLIED (deterministic): expectations_inversion.invert_expectations(sym, anchor_date=) -> implied_5y_cagr,
     growth_durability_pct, invertible flag. ~1/3 of names not invertible (sector routing / sparse data).
  L2 EVIDENCE (anchored, cleaned): latest rows <= anchor from earnings_transcript_signals / filing_sentiment /
     filing_opportunities / filing_risk_factors, with identifying keys stripped (blind).
  L2 JUDGE (LLM, GATED): GPT-4o realism score in [-1,1]. PRIMARY = NAMED/full-context (legit for a cutoff-clean
     model — all its knowledge is pre-anchor); anonymized = DIAGNOSTIC arm only (contamination check). Never sees
     price/implied. Cutoff-clean iff anchor > model cutoff (GPT-4o ~Oct-2023 -> use 2024-2025 anchors, w/ buffer).
     KEY: the model's own pre-cutoff knowledge = base context; the FRESH (cutoff->anchor) evidence = the signal.
  L3 SCORE: realism residualized vs QV z + market -> orthogonal IC; ff_alpha; anon-vs-named gap.

SMOKE FINDING (load-bearing): extraction coverage is THIN + RECENT (mostly 2025-2026) -> for most (name,anchor)
only the transcript row exists; sentiment/opp/risk empty -> the judge has little to reason about. THE FULL PILOT
REQUIRES A CUTOFF-CLEAN EXTRACTION BACKFILL (Haiku) over cohort x anchors BEFORE the GPT-4o judge is worth running.

Run modes:
  cohort()/implied_for()/evidence_for() -- deterministic, free.
  judge() -- LLM, GATED (only call for the approved pilot / smoke).
"""
from __future__ import annotations

import json
import logging
import os
import urllib.request
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

JUDGE_MODEL = "openai/gpt-4o"          # cutoff ~Oct-2023 -> cutoff-clean on 2024-2025 anchors
GPT4O_CUTOFF = "2023-11-01"
_DATE_KEYS = ("date", "period", "fy", "fp", "filed", "as_of", "call_date", "analyzed_at", "created_at", "run_ts")
_STRIP = _DATE_KEYS + ("symbol", "ticker", "name", "cik", "company", "id", "url", "quote", "key_quote")


def cutoff_clean(anchor: str) -> bool:
    return anchor > GPT4O_CUTOFF


def cohort(conn, anchor: str, top_cap_n: int = 500, cheap_frac: float = 0.5) -> list[str]:
    """mega-cap CHEAP cohort intersect extraction-covered + L1-invertible-eligible. Deterministic."""
    covered = {r[0] for r in conn.execute(text(
        "SELECT DISTINCT symbol FROM earnings_transcript_signals WHERE call_date <= :a"), {"a": anchor}).fetchall()}
    # mega-cap + cheapness from sharadar SF1 (PIT ART <= anchor)
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, marketcap, pe, ps
          FROM sharadar_sf1 WHERE dimension='ART' AND datekey <= :a AND marketcap IS NOT NULL
          ORDER BY ticker, datekey DESC"""), {"a": anchor}).fetchall()
    names = [(str(r[0]), float(r[1]), (float(r[2]) if r[2] else None)) for r in rows if str(r[0]) in covered]
    names.sort(key=lambda x: x[1], reverse=True)
    mega = names[:top_cap_n]
    # cheaper half by earnings yield (1/pe), higher yield = cheaper; None pe -> treat as not-cheap
    mega_pe = [(s, (1.0 / pe) if pe and pe > 0 else -1e9) for s, _, pe in mega]
    mega_pe.sort(key=lambda x: x[1], reverse=True)
    k = int(len(mega_pe) * cheap_frac)
    return [s for s, _ in mega_pe[:k]]


def implied_for(sym: str, anchor: str) -> dict | None:
    from ..engines.expectations import expectations_inversion as ei
    r = ei.invert_expectations(sym, anchor_date=anchor)
    if not isinstance(r, dict) or not r.get("invertible"):
        return None
    imp = r.get("implied") or {}
    return {"implied_5y_cagr": imp.get("implied_5y_cagr"), "growth_durability_pct": r.get("growth_durability_pct"),
            "terminal_margin": imp.get("terminal_margin")}


def _clean(d, strip):
    if isinstance(d, dict):
        return {k: _clean(v, strip) for k, v in d.items() if not any(s in k.lower() for s in strip)}
    if isinstance(d, list):
        return [_clean(x, strip) for x in d][:4]
    return d


def evidence_for(conn, sym: str, anchor: str, blind: bool = False) -> dict:
    """anchored (<= anchor) qualitative evidence. PRIMARY path blind=False (named / full context — legit for a
    cutoff-clean model since all its knowledge is pre-anchor). blind=True (identity stripped) = DIAGNOSTIC arm only.
    Only DATE keys are always dropped (post-anchor hygiene); identity keys dropped ONLY when blind."""
    strip = _STRIP if blind else _DATE_KEYS
    ev = {}
    qs = [("guidance", "SELECT * FROM earnings_transcript_signals WHERE symbol=:s AND call_date<=:a ORDER BY call_date DESC LIMIT 1"),
          ("sentiment", "SELECT * FROM filing_sentiment WHERE symbol=:s AND analyzed_at<=:a ORDER BY analyzed_at DESC LIMIT 1"),
          ("opportunities", "SELECT * FROM filing_opportunities WHERE symbol=:s AND as_of<=:a ORDER BY as_of DESC LIMIT 3"),
          ("risks", "SELECT * FROM filing_risk_factors WHERE symbol=:s AND as_of<=:a ORDER BY as_of DESC LIMIT 3")]
    for name, sql in qs:
        try:
            rows = conn.execute(text(sql), {"s": sym, "a": anchor}).fetchall()
            ev[name] = _clean([dict(r._mapping) for r in rows], strip)
        except Exception:
            ev[name] = None
    return ev


def evidence_richness(ev: dict) -> int:
    return sum(1 for v in ev.values() if v)


def judge(ev: dict, model: str = JUDGE_MODEL, blind: bool = False, sym: str | None = None) -> dict | None:
    """GATED LLM call: realism score in [-1,1]. PRIMARY blind=False (named; the model uses its legitimate
    pre-cutoff knowledge of the company + the FRESH post-cutoff<=anchor evidence). blind=True = diagnostic arm.
    NEVER pass price / implied numbers / post-anchor text in `ev`."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        return None
    if blind:
        ident = "a company whose identity is hidden"; tail = " Never mention price, valuation, or any ticker/name."
    else:
        ident = f"the company {sym}" if sym else "the company below"
        tail = (" You may use your own knowledge of this company AS OF YOUR TRAINING CUTOFF plus the fresh evidence "
                "below; do NOT use any knowledge of events after the assessment date. Never mention its price or valuation.")
    prompt = (f"You assess {ident}. Below is structured qualitative evidence from its SEC filings and earnings call, "
              "dated up to the assessment date. Judge whether its forward business expectations are more likely to be "
              "BEATEN or MISSED over the next year vs a neutral baseline. Output ONLY compact JSON {\"realism_score\": "
              "<float -1..1, +1=strong reasons to OUTPERFORM forward expectations, -1=strong reasons to DISAPPOINT, "
              "0=neutral>, \"rationale\":\"<one line>\"}." + tail + "\n\nEVIDENCE:\n"
              + json.dumps(ev, default=str)[:6000])
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "temperature": 0, "max_tokens": 200}).encode()
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt_ = json.loads(r.read())["choices"][0]["message"]["content"]
        js = txt_[txt_.find("{"): txt_.rfind("}") + 1]
        return json.loads(js)
    except Exception as e:
        log.warning("judge failed: %s", e)
        return None


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    eng = get_engine()
    with eng.connect() as conn:
        a = "2025-06-02"
        c = cohort(conn, a)
        print(f"cohort @ {a}: {len(c)} names; sample {c[:8]}")
        rich = [(s, evidence_richness(evidence_for(conn, s, a))) for s in c[:20]]
        print("evidence richness (of 4) for first 20:", rich)
