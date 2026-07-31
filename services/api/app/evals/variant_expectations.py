# app/evals/variant_expectations.py
"""F1' — the FAITHFUL variant-perception test of 1B (analyst-desk-alpha-synthesis-v1.md Part 3.2).

F1 tested the WRONG question: it hid the market-implied bar and asked for an ABSOLUTE quality judgment vs a
neutral baseline, scored by a convexity-blind IC on a 180d horizon. That is not 1B. 1B (Steinhardt variant
perception; Rappaport-Mauboussin price-implied-expectations) is a RELATIVE judgment: where does your view differ
from what the market has PRICED? F1' fixes the flaws:

  FLAW 1 (fatal) -> SHOW THE BAR. Feed the DETERMINISTIC PIT implied expectations from expectations_inversion
     (implied 5y CAGR / terminal margin / growth durability — derived numbers, NOT a memorized price, so still
     cutoff-clean). Ask: "the market is pricing X; given the evidence, does the company BEAT or MISS that bar?"
  FLAW 2 -> STRUCTURED output (key KPIs + divergence + magnitude + confidence), not a lone scalar.
  FLAW 3 -> KPI ISOLATION: the model first names the 1-2 variables that decide beat/miss.
  FLAW 4 -> CONVEXITY-AWARE scoring: signal = divergence x magnitude x confidence (an EV score); scored by
     WINSORIZED L/S DECILE RETURN + top-decile SKEW, not just IC (IC is blind to the asymmetry where 1B lives).
  FLAW 5 -> CATALYST-LENGTH HORIZON: 365d (F1 used 180d). Requires anchors that are BOTH cutoff-clean (>2023-11)
     AND have 365d realized by today -> 2024-01 .. 2025-07 quarterly (7 anchors, MORE power than F1's 3).

Pool = easy_games (the corrected under-covered mid-cap pool from F1b). Named primary; blind = contamination
diagnostic (still shows the numeric bar — it carries no identity). GATED LLM spend.

    python -m app.evals.variant_expectations smoke
    python -m app.evals.variant_expectations run
"""
from __future__ import annotations

import json
import logging
import os
import urllib.request

from ..db import get_engine
from . import alpha_phase_a as pa
from . import easy_games_universe as eg

log = logging.getLogger(__name__)

JUDGE_MODEL = "openai/gpt-4o"
# cutoff-clean AND 365d-realized by 2026-07-19:
ANCHORS = ("2024-01-02", "2024-04-01", "2024-07-01", "2024-10-01", "2025-01-02", "2025-04-01", "2025-07-01")


def _llm_chat(prompt: str, model: str = JUDGE_MODEL, max_tokens: int = 260, temperature: float = 0.0) -> str | None:
    """Route the judge call. PREFERS the DIRECT OpenAI API (OpenRouter is out of credits / HTTP 402), which is
    the SAME gpt-4o with the SAME ~Oct-2023 cutoff -> the cutoff-clean firewall on 2024-25 anchors is preserved.
    Falls back to OpenRouter. (Do NOT substitute a current Claude for the BACKTEST — its 2025+ cutoff would let it
    see the anchor's future = contamination. Claude is for live/forward-ledger + extraction only.)"""
    # Frontier arm (forward-ledger / qualitative only — NEVER the cutoff-clean backtest): route claude* models
    # to the Anthropic API. Valid where there's no future to leak (live/qualitative), NOT for 2024-25 backtests.
    if model.startswith("claude") or model.startswith("anthropic/"):
        return _anthropic_chat(prompt, model.split("/", 1)[-1], max_tokens)
    oai = os.getenv("OPENAI_API_KEY")
    ork = os.getenv("OPENROUTER_API_KEY")
    is_openai = model.startswith("openai/") or model.startswith("gpt-")
    if oai and is_openai:
        url = "https://api.openai.com/v1/chat/completions"
        mid = model.split("/", 1)[1] if "/" in model else model
        key = oai
    elif ork:
        url = "https://openrouter.ai/api/v1/chat/completions"
        mid = model
        key = ork
    else:
        return None
    body = json.dumps({"model": mid, "messages": [{"role": "user", "content": prompt}],
                       "temperature": temperature, "max_tokens": max_tokens}).encode()
    req = urllib.request.Request(url, data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    # Retry with exponential backoff on transient failures (HTTP 429 rate limits / 5xx). Without this a burst
    # run gets shredded by 429s (the Arm-2 mega failure). Backoff waits ~2/4/8/16/32s across 5 attempts.
    import time as _time
    for _attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read())["choices"][0]["message"]["content"]
        except Exception as e:
            transient = ("429" in str(e) or "Too Many" in str(e) or "500" in str(e)
                         or "502" in str(e) or "503" in str(e) or "timed out" in str(e).lower())
            if _attempt < 4 and transient:
                _time.sleep(2 ** (_attempt + 1))
                continue
            if _attempt < 4:
                _time.sleep(2)
                continue
            raise


def _anthropic_chat(prompt: str, model: str, max_tokens: int = 320) -> str | None:
    """Frontier reasoner via the Anthropic API (Claude). Retry+backoff on transient errors. Returns text or None.
    ONLY for the forward-ledger / qualitative arms (leak-safe live) — NEVER the cutoff-clean 2024-25 backtest."""
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    import time as _time
    try:
        import anthropic
    except Exception:
        return None
    client = anthropic.Anthropic(api_key=key)
    for _attempt in range(5):
        try:
            resp = client.messages.create(model=model, max_tokens=max_tokens,
                                           messages=[{"role": "user", "content": prompt}])
        except Exception as e:
            s = str(e).lower()
            transient = ("429" in s or "overloaded" in s or "529" in s or "500" in s or "timeout" in s)
            if _attempt < 4 and transient:
                _time.sleep(2 ** (_attempt + 1))
                continue
            if _attempt < 4:
                _time.sleep(2)
                continue
            log.warning("_anthropic_chat failed: %s", e)
            return None
        # Extraction sits OUTSIDE the retry block on purpose. As written, a
        # response-shape bug (`content[0].text` on a ThinkingBlock) was caught by
        # the retry handler, judged non-transient, and then re-sent FIVE MORE
        # TIMES — so every failed name burned 5 paid calls to reproduce a
        # deterministic AttributeError. Retrying is for the network, not for us.
        from ..integrations.anthropic_text import extract_text
        return extract_text(resp)


def _bar_str(imp: dict) -> str:
    # expectations_inversion returns FRACTIONS (0.049 = 4.9%, 0.12 = 12%) -> ×100 for display
    parts = []
    if imp.get("implied_5y_cagr") is not None:
        parts.append(f"5-year revenue growth CAGR ~ {imp['implied_5y_cagr'] * 100:.1f}%")
    if imp.get("terminal_margin") is not None:
        parts.append(f"terminal operating margin ~ {imp['terminal_margin'] * 100:.1f}%")
    if imp.get("growth_durability_pct") is not None:
        parts.append(f"growth durability ~ {imp['growth_durability_pct'] * 100:.0f}% of horizon")
    return "; ".join(parts) if parts else "modest growth in line with its sector"


def judge_variant(ev: dict, imp: dict, sym: str | None = None, blind: bool = False,
                  model: str = JUDGE_MODEL, pack: dict | None = None) -> dict | None:
    """GATED. Shows the DETERMINISTIC implied bar; asks whether the company BEATS or MISSES it. Returns
    {key_kpis, divergence[-1..1], magnitude[0..1], confidence[0..1], rationale} or None.

    `pack` (Phase B): the PIT INDEPENDENT-data evidence pack (evidence_pack.build_pack — Layer A macro
    tilt, street ratings + revisions, insider/13F/short/options/news, all <= anchor). Presented as
    market signals NOT sourced from the company, so the model can corroborate/contradict management's
    self-reported filing narrative — the 'mosaic' a real desk adds beyond the 10-K."""
    if not (os.getenv("OPENAI_API_KEY") or os.getenv("OPENROUTER_API_KEY")):
        return None
    ident = "a company (identity withheld)" if blind else (f"the company {sym}" if sym else "the company below")
    tail = ("" if blind else
            " You may use your own knowledge of this company AS OF YOUR TRAINING CUTOFF plus the fresh evidence; "
            "do NOT use any knowledge of events after the assessment date.")
    pack_block = ""
    if pack:
        pack_block = ("\n\nINDEPENDENT MARKET SIGNALS (NOT from the company — analyst ratings/revisions, "
                      "insider & institutional flows, positioning, macro-factor tilt, news; all dated <= the "
                      "assessment date). Use these to corroborate or CONTRADICT the company's own filing "
                      "narrative:\n" + json.dumps(pack, default=str)[:2500])
    prompt = (
        f"You are a buy-side analyst assessing {ident}. The market's current price IMPLIES these forward "
        f"expectations (derived deterministically as of the assessment date, NOT a price): {_bar_str(imp)}.\n"
        "Below is qualitative evidence from its SEC filings and earnings call dated up to the assessment date.\n"
        "STEP 1: name the 1-2 KEY KPIs that most determine whether the company BEATS or MISSES that specific "
        "implied bar.\nSTEP 2: from the evidence (filings AND the independent market signals), judge whether the "
        "company is more likely to BEAT or MISS the MARKET-IMPLIED bar (not an absolute baseline) over the next "
        "~1 year.\nSTEP 3: assess the PAYOFF ASYMMETRY — is the setup CONVEX (large upside if the thesis works, "
        "limited downside) or CONCAVE (limited upside, large downside if it breaks)?\n"
        "Output ONLY compact JSON: {\"key_kpis\":\"<1-2 variables>\", \"divergence\":<float -1..1, +1=evidence "
        "strongly says it will BEAT the implied bar (market too PESSIMISTIC), -1=strongly MISS (market too "
        "OPTIMISTIC), 0=fairly priced>, \"magnitude\":<float 0..1, how far reality likely lands from the bar>, "
        "\"confidence\":<float 0..1>, \"ev_asymmetry\":<float -1..1, +1=convex (large upside, limited downside), "
        "-1=concave (limited upside, large downside), 0=symmetric>, \"rationale\":\"<one line>\"}." + tail +
        " Never state the price itself.\n\nEVIDENCE:\n" + json.dumps(ev, default=str)[:6000] + pack_block)
    try:
        txt_ = _llm_chat(prompt, model=model, max_tokens=260)
        if not txt_:
            return None
        js = txt_[txt_.find("{"): txt_.rfind("}") + 1]
        d = json.loads(js)
        return d if "divergence" in d else None
    except Exception as e:
        log.warning("judge_variant failed: %s", e)
        return None


def _clean_struct(d: dict) -> dict:
    """Keep the risk/opportunity CATEGORY item-lists; drop ids/dates/hashes (PIT hygiene + compactness)."""
    drop = ("id", "as_of", "created_at", "run_ts", "accession_no", "model_version", "symbol", "region")
    out = {}
    for k, v in (d or {}).items():
        if any(s in k.lower() for s in drop):
            continue
        if isinstance(v, list) and v:
            out[k] = [{kk: vv for kk, vv in (it or {}).items() if kk in ("title", "severity", "description")}
                      for it in v][:4]
        elif v not in (None, "", [], {}):
            out[k] = v
    return out


def _deep_evidence(conn, sym: str, anchor: str, blind: bool = False, max_chars: int = 11000) -> dict:
    """STEP-0 depth-fed evidence: less-truncated Item 1A + MD&A (11k vs 3.8k = ~3x, ~18% of a 60k filing) +
    the DISTILLED structured extractions (filing_risk_factors / filing_opportunities) + the MULTI-QUARTER
    guidance TRAJECTORY (LIMIT 3, not 1). Isolates 'more depth, same single-call architecture' vs base 1B."""
    from sqlalchemy import text
    ev = {}
    for label, secs in (("risk_factors", ("ITEM_1A_RISK_FACTORS",)),
                        ("mda", ("ITEM_7_MDA", "ITEM_2_MDA_10Q"))):
        row = conn.execute(text("""SELECT content FROM company_docs WHERE symbol=:s AND published_at<=:a
             AND section = ANY(:secs) ORDER BY published_at DESC, chunk_index ASC LIMIT 1"""),
            {"s": sym, "a": anchor, "secs": list(secs)}).fetchone()
        if row and row[0]:
            ev[label] = row[0][:max_chars]
    for key, tbl in (("structured_risks", "filing_risk_factors"), ("structured_opportunities", "filing_opportunities")):
        r = conn.execute(text(f"SELECT * FROM {tbl} WHERE symbol=:s AND as_of<=:a ORDER BY as_of DESC LIMIT 1"),
                         {"s": sym, "a": anchor}).fetchone()
        if r:
            ev[key] = _clean_struct(dict(r._mapping))
    gs = conn.execute(text("""SELECT quarter_label, forward_guidance FROM earnings_transcript_signals
         WHERE symbol=:s AND call_date<=:a ORDER BY call_date DESC LIMIT 3"""), {"s": sym, "a": anchor}).fetchall()
    if gs:
        ev["guidance_trajectory"] = [{"quarter": r[0], "guidance": r[1]} for r in gs]
    return ev


def _mgcf(j: dict):
    mg = max(0.0, min(1.0, float(j.get("magnitude") if j.get("magnitude") is not None else 0.5)))
    cf = max(0.0, min(1.0, float(j.get("confidence") if j.get("confidence") is not None else 0.5)))
    return mg, cf


def _signal(j: dict) -> float:
    """BASE EV-style score (the validated Phase-B signal): direction x size x probability."""
    dv = float(j.get("divergence") or 0.0)
    mg, cf = _mgcf(j)
    return dv * mg * cf


def _signal_asym(j: dict) -> float:
    """T1: convexity ALONE — payoff-asymmetry x size x probability (does convex/concave predict on its own?)."""
    az = max(-1.0, min(1.0, float(j.get("ev_asymmetry") or 0.0)))
    mg, cf = _mgcf(j)
    return az * mg * cf


def _signal_ev(j: dict, w: float = 0.5) -> float:
    """T1 (pre-registered w=0.5): base divergence tilted by payoff asymmetry, then x size x probability."""
    dv = float(j.get("divergence") or 0.0)
    az = max(-1.0, min(1.0, float(j.get("ev_asymmetry") or 0.0)))
    mg, cf = _mgcf(j)
    return (dv + w * az) * mg * cf


def _winsor(xs, lo=0.02, hi=0.98):
    s = sorted(xs)
    a = s[max(0, int(lo * len(s)))]
    b = s[min(len(s) - 1, int(hi * len(s)))]
    return [min(max(x, a), b) for x in xs]


def _skew(xs):
    n = len(xs)
    if n < 4:
        return None
    mu = sum(xs) / n
    sd = (sum((x - mu) ** 2 for x in xs) / n) ** 0.5 or 1e-9
    return round(sum(((x - mu) / sd) ** 3 for x in xs) / n, 3)


def _decile_ls_return(rows, frac=0.2, key="signal"):
    """Per-anchor top-minus-bottom quantile RETURN (winsorized within anchor) -> mean + t across anchors,
    plus top-quantile skew (convexity). frac=0.2 -> quintiles (n per anchor is ~100)."""
    per, top_all = [], []
    by_a = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    for a, grp in by_a.items():
        if len(grp) < 15:
            continue
        rr = _winsor([g["realized"] for g in grp])
        pairs = sorted(zip([g[key] for g in grp], rr), key=lambda x: x[0])
        k = max(2, int(frac * len(pairs)))
        bot = sum(x[1] for x in pairs[:k]) / k
        top = sum(x[1] for x in pairs[-k:]) / k
        per.append(top - bot)
        top_all += [x[1] for x in pairs[-k:]]
    if len(per) < 3:
        return {"n_anchors": len(per)}
    mu = sum(per) / len(per)
    sd = (sum((x - mu) ** 2 for x in per) / (len(per) - 1)) ** 0.5 or 1e-9
    return {"ls_return_mean": round(mu, 4), "ls_return_t": round(mu / (sd / len(per) ** 0.5), 2),
            "n_anchors": len(per), "top_decile_skew": _skew(top_all), "per_anchor": [round(x, 4) for x in per]}


# Phase-B grid: cutoff-clean (>2023-11) AND 365d-realized (<= today-365d). Filings now reach back far
# enough (coverage 92-98%) that 365d is finally usable across these anchors.
ANCHORS_365 = ("2024-01-02", "2024-04-01", "2024-07-01", "2024-10-01",
               "2025-01-02", "2025-04-01", "2025-07-01")
# Monthly grid for the power-up: cutoff-clean AND 365d-realized (2024-01 .. 2025-07 = 19 anchors).
ANCHORS_365_MONTHLY = tuple(
    f"{y}-{m:02d}-01" for (y, m) in
    ([(2024, m) for m in range(1, 13)] + [(2025, m) for m in range(1, 8)])
)


def _score_variant(rows, fn) -> dict:
    """Score one signal function: orthogonal-to-QV IC + raw IC + convex L/S, per-anchor QV-residualized."""
    import numpy as np
    by_a = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    sig_all, orth_all, qv_all, realized_all = [], [], [], []
    for a, grp in by_a.items():
        svals = [fn(g["j"]) for g in grp]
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
        "ls": _decile_ls_return(rows, key="_s"),
    }


def run(*, anchors=ANCHORS, pool="easy_games", h=365, max_names=100, progress="/tmp/ve.sum",
        use_pack=False, use_deep=False, diag_per_anchor=3, **cohort_kw) -> dict:
    """use_pack=True (Phase B): independent-data pack. use_deep=True (STEP 0): depth-fed evidence
    (less-truncated filings + structured extractions + multi-quarter guidance) vs the base 1B."""
    from . import evidence_pack as ep
    ev_fn = _deep_evidence if use_deep else pa.raw_evidence
    eng = get_engine()
    rows, ncalls, diag = [], 0, []
    pack_cov = 0
    with eng.connect() as conn:
        for anchor in anchors:
            if not pa.cutoff_clean(anchor):
                continue
            names = eg.cohort(conn, anchor, pool=pool, source="docs", max_names=max_names, **cohort_kw)
            log.info("anchor %s pool=%s cohort=%d deep=%s", anchor, pool, len(names), use_deep)
            for sym in names:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue  # no bar to diverge from -> not a variant-perception candidate
                ev = ev_fn(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                rr = pa._fwd_return(conn, sym, anchor, h)
                if rr is None:
                    continue
                pack = ep.build_pack(conn, sym, anchor) if use_pack else None
                if pack:
                    pack_cov += 1
                j = judge_variant(ev, imp, sym=sym, blind=False, pack=pack)
                ncalls += 1
                if not j:
                    continue
                v, q = pa._qv_raw(conn, sym, anchor)
                rows.append({"sym": sym, "anchor": anchor,
                             "j": {k: j.get(k) for k in ("divergence", "magnitude", "confidence", "ev_asymmetry")},
                             "signal": _signal(j), "realized": rr, "val": v, "qual": q})
                # contamination diagnostic: sample up to `diag_per_anchor` per anchor across ALL anchors
                if len([d for d in diag if d["anchor"] == anchor]) < diag_per_anchor:
                    evb = pa.raw_evidence(conn, sym, anchor, blind=True)
                    jb = judge_variant(evb, imp, blind=True, pack=pack)
                    ncalls += 1
                    if jb:
                        diag.append({"anchor": anchor, "named": _signal(j), "blind": _signal(jb), "realized": rr})
            open(progress, "w").write(f"pool={pool} through {anchor}: rows={len(rows)} calls={ncalls}")

    # T1 scoring: score the 3 pre-registered signals (base / asymmetry-alone / EV-combined) identically —
    # orthogonal-to-QV IC + convex L/S — from the SAME judge calls, so the comparison is clean.
    out = {
        "test": "F1_variant_T1", "pool": pool, "h": h, "n": len(rows), "n_calls": ncalls,
        "use_pack": use_pack, "pack_fed": pack_cov, "anchors": sorted({r["anchor"] for r in rows}),
        "variants": {},
    }
    for name, fn in (("base", _signal), ("asym", _signal_asym), ("ev", _signal_ev)):
        out["variants"][name] = _score_variant(rows, fn)
    # keep the legacy top-level keys pointing at the BASE signal for back-compat
    b = out["variants"]["base"]
    out.update({"ic_signal": b["ic"], "ic_qv": b["ic_qv"], "ic_signal_orth_to_qv": b["ic_orth"],
                "ls_return_ev_signal": b["ls"]})
    if diag:
        nm = [d["named"] for d in diag]; bl = [d["blind"] for d in diag]; rz = [d["realized"] for d in diag]
        out["diag"] = {"n": len(diag), "corr_named_blind": round(pa._spearman(nm, bl) or 0, 4),
                       "ic_named": round(pa._spearman(nm, rz) or 0, 4), "ic_blind": round(pa._spearman(bl, rz) or 0, 4)}
    return out


def _summary(o):
    L = [f"F1' T1 VARIANT+EV: pool={o.get('pool')} h={o.get('h')}d n={o.get('n')} calls={o.get('n_calls')} anchors={len(o.get('anchors') or [])}"]
    for name, v in (o.get("variants") or {}).items():
        ls = v.get("ls") or {}
        L.append(f"  [{name:5s}] orth-to-QV IC={v.get('ic_orth')} (raw {v.get('ic')}) | L/S q-return "
                 f"mean={ls.get('ls_return_mean')} t={ls.get('ls_return_t')} skew={ls.get('top_decile_skew')}")
    if o.get("diag"):
        d = o["diag"]
        L.append(f"  CONTAMINATION (n={d['n']}): corr(named,blind)={d['corr_named_blind']} IC_named={d['ic_named']} IC_blind={d['ic_blind']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "smoke"
    if mode == "smoke":
        eng = get_engine()
        with eng.connect() as conn:
            names = eg.cohort(conn, ANCHORS[0], pool="easy_games", source="docs", max_names=40)
            for sym in names:
                imp = pa.implied_for(sym, ANCHORS[0])
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                ev = pa.raw_evidence(conn, sym, ANCHORS[0], blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                print("BAR:", _bar_str(imp))
                j = judge_variant(ev, imp, sym=sym)
                print("SYM", sym, "JUDGE", j, "SIGNAL", (_signal(j) if j else None))
                break
    else:
        res = run()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
