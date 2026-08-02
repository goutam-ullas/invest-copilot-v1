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


def cohort(conn, anchor: str, top_cap_n: int = 500, cheap_frac: float = 0.5, source: str = "transcript") -> list[str]:
    """mega-cap CHEAP cohort intersect evidence-covered + L1-invertible-eligible. Deterministic.
    source: 'transcript' (~218 names) or 'docs' (10-K/10-Q filings, ~1900 names — the powered path)."""
    if source == "docs":
        covered = {r[0] for r in conn.execute(text(
            "SELECT DISTINCT symbol FROM company_docs WHERE published_at <= :a AND doc_type IN ('10-K','10-Q')"),
            {"a": anchor}).fetchall()}
    else:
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


def raw_evidence(conn, sym: str, anchor: str, blind: bool = False, max_chars: int = 3800) -> dict:
    """Balanced RAW filing evidence <= anchor: skeptical (Item 1A risk factors) + narrative (MD&A) + structured
    guidance. Named by default (legit for cutoff-clean). This is the powered-pilot evidence (fixes the transcript-
    only strawman that only saw management's bullish spin)."""
    ev = {}
    for label, secs in (("risk_factors", ("ITEM_1A_RISK_FACTORS",)),
                        ("mda", ("ITEM_7_MDA", "ITEM_2_MDA_10Q"))):
        row = conn.execute(text("""
            SELECT content FROM company_docs WHERE symbol=:s AND published_at<=:a AND section = ANY(:secs)
             ORDER BY published_at DESC, chunk_index ASC LIMIT 1"""),
            {"s": sym, "a": anchor, "secs": list(secs)}).fetchone()
        if row and row[0]:
            ev[label] = row[0][:max_chars]
    g = conn.execute(text("SELECT * FROM earnings_transcript_signals WHERE symbol=:s AND call_date<=:a "
                          "ORDER BY call_date DESC LIMIT 1"), {"s": sym, "a": anchor}).fetchone()
    if g:
        ev["guidance"] = _clean([dict(g._mapping)], _STRIP if blind else _DATE_KEYS)
    return ev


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


def _price_asof(conn, sym, d):
    r = conn.execute(text("SELECT closeadj FROM sharadar_sep WHERE ticker=:t AND date<=:d AND closeadj>0 "
                          "ORDER BY date DESC LIMIT 1"), {"t": sym, "d": d}).fetchone()
    return float(r[0]) if r else None


def _fwd_return(conn, sym, anchor, h):
    from datetime import datetime, timedelta
    ad = datetime.strptime(anchor, "%Y-%m-%d").date()
    p0 = _price_asof(conn, sym, anchor); p1 = _price_asof(conn, sym, (ad + timedelta(days=h)).isoformat())
    return (p1 / p0 - 1.0) if (p0 and p1 and p0 > 0) else None


def _batch_price_asof(conn, syms, d):
    """{ticker: closeadj} = the latest close <= d for each ticker, in ONE query (Postgres DISTINCT ON). Avoids
    the per-symbol round-trip that makes cross-sectional backtests intractable over a high-latency DB."""
    if not syms:
        return {}
    rows = conn.execute(text(
        "SELECT DISTINCT ON (ticker) ticker, closeadj FROM sharadar_sep "
        "WHERE ticker = ANY(:t) AND date <= :d AND closeadj > 0 ORDER BY ticker, date DESC"),
        {"t": list(syms), "d": d}).fetchall()
    return {r[0]: float(r[1]) for r in rows if r[1] is not None}


def _batch_fwd_returns(conn, syms, anchor, h):
    """{ticker: h-day forward return} for a whole cross-section in 2 queries (vs 2N). Never raises.

    TIER 0 / F3 — this path feeds `pod_orthogonality._realized_at_horizon`, i.e. THE POD ADMISSION
    GATE at 90d/252d, and it was never covered by the F3 remediation (which reached deep_backbone,
    factor_library and forward_ledger only).

    Measured before fixing, at 2015-01-02 over 800 names: **0 dropped, 7 exact-zero returns.** So the
    defect is NOT the F3 "delisted names get dropped" pattern — `_batch_price_asof` has no lower
    bound, so it always finds *some* prior close and nothing is ever dropped. The defect is the
    mirror image, and it is the same one that had to be fixed in `_forward_mark`:

      * a name that stops trading mid-window silently receives its final price as the "forward"
        price, with NO check that the delisting fell inside the holding window — so a stale name can
        contribute p0 == p1 as a FABRICATED ZERO return rather than being marked or refused;
      * an unbounded lookback means the further a name is from the anchor, the more wrong it is,
        with no signal that anything is off.

    Routing through `deep_backbone._forward_mark` gives the gate the same window-guarded terminal
    marks the research panel and the ledger already use — one definition, three call sites, so they
    cannot drift apart again."""
    from datetime import datetime, timedelta
    try:
        ad = datetime.strptime(anchor, "%Y-%m-%d").date()
        from .deep_backbone import _forward_mark, _delist_state, _mna_targets
        end = (ad + timedelta(days=h)).isoformat()
        p0 = _batch_price_asof(conn, syms, anchor)
        p1 = _batch_price_asof(conn, syms, end)
        dl = _delist_state(conn)
        mna = _mna_targets(conn)
        out = {}
        for s in syms:
            a, b = p0.get(s), p1.get(s)
            if not a or a <= 0:
                continue
            d = dl.get(s)
            if d:
                # Delisted at some point: refuse the unbounded fallback and let _forward_mark decide
                # whether the exit actually fell inside (anchor, end]. A stale name now returns None
                # instead of a fabricated 0.0.
                out[s] = _forward_mark(entry_px=a, fwd_px=(b if b and b != a else None),
                                       last_px=d[2], is_delisted=True, delist_kind=mna.get(s),
                                       last_date=d[1], anchor=anchor, horizon_end=end)
            elif b and b != a:
                out[s] = b / a - 1.0
            # b == a with no delisting = no new bar in the window: a DATA gap, not a zero return.
        return {k: v for k, v in out.items() if v is not None}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}


def _qv_raw(conn, sym, anchor):
    from .factor_library import _value_composite, _quality_composite
    r = conn.execute(text("SELECT gp,assets,roe,roic,ebitda,ev,fcf,marketcap,ps,pe FROM sharadar_sf1 "
                          "WHERE ticker=:t AND dimension='ART' AND datekey<=:a ORDER BY datekey DESC LIMIT 1"),
                     {"t": sym, "a": anchor}).fetchone()
    if not r:
        return None, None
    f = {k: (float(v) if v is not None else None) for k, v in
         zip(("gp", "assets", "roe", "roic", "ebitda", "ev", "fcf", "marketcap", "ps", "pe"), r)}
    vc = _value_composite(f); qc = _quality_composite(f)
    v = (sum(vc.values()) / len(vc)) if vc else None
    q = (sum(qc.values()) / len(qc)) if qc else None
    return v, q


def _z(xs):
    v = [x for x in xs if isinstance(x, (int, float))]
    if len(v) < 3:
        return [0.0] * len(xs)
    mu = sum(v) / len(v); sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5 or 1.0
    return [((x - mu) / sd if isinstance(x, (int, float)) else 0.0) for x in xs]


def _spearman(a, b):
    import math
    n = len(a)
    if n < 6:
        return None
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0] * len(v)
        for i, o in enumerate(order):
            r[o] = i
        return r
    ra, rb = rank(a), rank(b); ma, mb = sum(ra) / n, sum(rb) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in ra)); sb = math.sqrt(sum((x - mb) ** 2 for x in rb))
    return sum((ra[i] - ma) * (rb[i] - mb) for i in range(n)) / (sa * sb) if (sa and sb) else None


def run(*, anchors=("2024-06-02", "2024-12-02", "2025-06-02"), h=180, max_names=80,
        blind_diag_n=20, source="transcript", evidence_fn=None, progress="/tmp/pa.sum") -> dict:
    """Phase-A pilot: NAMED cutoff-clean GPT-4o realism judge on the mega-cap cheap invertible cohort.
    POWERED path: source='docs', evidence_fn=raw_evidence (Item 1A risk + MD&A + guidance = balanced skeptical/
    narrative), late-2025 anchors. Scores realism IC + ORTHOGONAL-to-QV IC + named-vs-blind diagnostic. GATED SPEND."""
    ev_fn = evidence_fn or evidence_for
    eng = get_engine()
    rows = []; ncalls = 0; diag = []
    with eng.connect() as conn:
        for anchor in anchors:
            if not cutoff_clean(anchor):
                continue
            names = cohort(conn, anchor, source=source)[:max_names]
            log.info("anchor %s cohort=%d", anchor, len(names))
            for i, sym in enumerate(names):
                imp = implied_for(sym, anchor)
                if imp is None:
                    continue
                ev = ev_fn(conn, sym, anchor, blind=False)
                if evidence_richness(ev) == 0:
                    continue
                rr = _fwd_return(conn, sym, anchor, h)
                if rr is None:
                    continue
                j = judge(ev, blind=False, sym=sym); ncalls += 1
                if not j or "realism_score" not in j:
                    continue
                v, q = _qv_raw(conn, sym, anchor)
                rows.append({"sym": sym, "anchor": anchor, "realism": float(j["realism_score"]),
                             "realized": rr, "val": v, "qual": q, "implied": imp.get("implied_5y_cagr")})
                if anchor == anchors[0] and len([d for d in diag if d["anchor"] == anchor]) < blind_diag_n:
                    evb = ev_fn(conn, sym, anchor, blind=True)
                    jb = judge(evb, blind=True); ncalls += 1
                    if jb and "realism_score" in jb:
                        diag.append({"sym": sym, "anchor": anchor, "named": float(j["realism_score"]),
                                     "blind": float(jb["realism_score"]), "realized": rr})
            open(progress, "w").write(f"anchors done through {anchor}: rows={len(rows)} calls={ncalls}")
    # score: pool across anchors, z within anchor, orthogonalize realism vs QV
    by_a = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    realism_all, orth_all, realized_all, qv_all = [], [], [], []
    for a, grp in by_a.items():
        zr = _z([g["realism"] for g in grp])
        zv = _z([g["val"] for g in grp]); zq = _z([g["qual"] for g in grp])
        zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
        # residualize realism on QV (simple OLS beta)
        import numpy as np
        if len(grp) >= 6:
            b = float(np.polyfit(zqv, zr, 1)[0]) if np.std(zqv) > 0 else 0.0
        else:
            b = 0.0
        for i, g in enumerate(grp):
            realism_all.append(zr[i]); qv_all.append(zqv[i]); realized_all.append(g["realized"])
            orth_all.append(zr[i] - b * zqv[i])
    out = {
        "n": len(rows), "n_calls": ncalls, "anchors": list(by_a.keys()),
        "ic_realism": round(_spearman(realism_all, realized_all) or 0, 4) if realism_all else None,
        "ic_qv": round(_spearman(qv_all, realized_all) or 0, 4) if qv_all else None,
        "ic_realism_orthogonal_to_qv": round(_spearman(orth_all, realized_all) or 0, 4) if orth_all else None,
        "corr_realism_qv": round(_spearman(realism_all, qv_all) or 0, 4) if realism_all else None,
    }
    if diag:
        nm = [d["named"] for d in diag]; bl = [d["blind"] for d in diag]; rz = [d["realized"] for d in diag]
        out["diag"] = {"n": len(diag), "corr_named_blind": round(_spearman(nm, bl) or 0, 4),
                       "ic_named": round(_spearman(nm, rz) or 0, 4), "ic_blind": round(_spearman(bl, rz) or 0, 4)}
    return out


def _summary(o):
    L = [f"PHASE-A PILOT: n={o.get('n')} judgments, {o.get('n_calls')} LLM calls, anchors={o.get('anchors')}"]
    L.append(f"  IC realism (named, cutoff-clean) vs realized {o.get('ic_realism')}   IC QV {o.get('ic_qv')}")
    L.append(f"  IC realism ORTHOGONAL to QV: {o.get('ic_realism_orthogonal_to_qv')}   (corr realism~QV {o.get('corr_realism_qv')})")
    if o.get("diag"):
        d = o["diag"]
        L.append(f"  CONTAMINATION DIAG (n={d['n']}): corr(named,blind)={d['corr_named_blind']}  IC_named={d['ic_named']}  IC_blind={d['ic_blind']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
