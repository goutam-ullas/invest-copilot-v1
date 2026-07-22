# app/evals/adversarial_arm.py
"""Track 1 ADVERSARIAL ARM v2 — reframed around probability ELICITATION (drifting-swimming-hopcroft PLANNED).

The single-call scenario/probability dimension was NULL (af_ev_div 0.108 ~= af_base_div 0.109; convexity weak) ->
verbalized probabilities are noise. LLMs are poor at emitting calibrated cardinal probabilities (focal-value
clustering, RLHF-degraded calibration, poor cross-sectional resolution) but their INTERNAL token logprobs are
usually better-calibrated + continuous (great ranking resolution) + same-yardstick across names.

So instead of asking for P(beat) as a number, we read the LOGPROB of a forced YES/NO:
    "Will the company BEAT the market-implied bar over the next ~1 year? YES / NO"
    P_beat = softmax(logprob(YES), logprob(NO))     ->     tilt = P_beat - 0.5   (+ = bullish)

PHASE 0 (this module, cheap): is the logprob tilt a better/additive DIRECTION signal than the verbalized af/1B,
on the SAME saved backtest rows? All cutoff-clean GPT-4o (gpt-4o-2024-08-06), price-blind, PIT <= anchor.
Reuses app/evals/results/af_def_rows.json.gz (af / 1B / QV / realized already computed) so only ONE new logprob
call per name is spent.

    python -m app.evals.adversarial_arm smoke
    python -m app.evals.adversarial_arm phase0 2024-03-01,2024-06-01,2024-09-01
"""
from __future__ import annotations

import gzip
import json
import logging
import math
import os
import urllib.request

from ..db import get_engine
from . import alpha_phase_a as pa
from . import assumption_formation as af
from . import evidence_pack as ep
from . import variant_expectations as ve

log = logging.getLogger(__name__)

JUDGE_MODEL = "openai/gpt-4o"
_ROWS_GZ = os.path.join(os.path.dirname(__file__), "results", "af_def_rows.json.gz")


def _llm_logprobs(prompt: str, model: str = JUDGE_MODEL, max_tokens: int = 2,
                  top_logprobs: int = 20) -> list | None:
    """OpenAI-direct chat call requesting token logprobs. Returns the `logprobs.content` list (per-token dicts,
    each with `top_logprobs`) or None. Logprobs are an OpenAI feature -> requires the OpenAI-direct path."""
    oai = os.getenv("OPENAI_API_KEY")
    if not oai:
        return None
    mid = model.split("/", 1)[1] if "/" in model else model
    body = json.dumps({
        "model": mid, "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0, "max_tokens": max_tokens,
        "logprobs": True, "top_logprobs": top_logprobs,
    }).encode()
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {oai}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read())
        return (resp["choices"][0].get("logprobs") or {}).get("content")
    except Exception as e:
        log.warning("_llm_logprobs failed: %s", e)
        return None


def _extract_yes_no(content_logprobs: list) -> tuple[float, float] | None:
    """Scan the first few answer tokens' top_logprobs for YES / NO tokens; return (logprob_yes, logprob_no)
    as the best (max) logprob seen for each side. Robust to leading spaces / casing / punctuation."""
    if not content_logprobs:
        return None
    ly = ln = None
    for tok in content_logprobs[:3]:  # answer is 1-2 tokens; scan a few
        for alt in (tok.get("top_logprobs") or []):
            t = (alt.get("token") or "").strip().upper().strip(".,!\"'")
            lp = alt.get("logprob")
            if lp is None or not t:
                continue
            if t in ("YES", "Y", "BEAT"):
                ly = lp if ly is None else max(ly, lp)
            elif t in ("NO", "N", "MISS"):
                ln = lp if ln is None else max(ln, lp)
        if ly is not None and ln is not None:
            break
    if ly is None and ln is None:
        return None
    # if only one side surfaced in the top-k, treat the other as very unlikely
    ly = ly if ly is not None else -20.0
    ln = ln if ln is not None else -20.0
    return ly, ln


def logprob_beat_tilt(ev: dict, imp: dict, sym: str | None = None, blind: bool = False,
                      model: str = JUDGE_MODEL, pack: dict | None = None) -> dict | None:
    """Forced YES/NO 'will it BEAT the implied bar?' -> P_beat from token logprobs. Returns
    {p_beat, tilt} (tilt = p_beat - 0.5, + = bullish) or None. Price-blind; PIT evidence only."""
    if not os.getenv("OPENAI_API_KEY"):
        return None
    ident = "a company (identity withheld)" if blind else (f"the company {sym}" if sym else "the company below")
    tail = ("" if blind else
            " You may use your own knowledge of this company AS OF YOUR TRAINING CUTOFF plus the fresh evidence; "
            "do NOT use any knowledge of events after the assessment date.")
    pack_block = ""
    if pack:
        pack_block = ("\n\nINDEPENDENT MARKET SIGNALS (not from the company):\n"
                      + json.dumps(pack, default=str)[:2000])
    prompt = (
        f"You are a buy-side analyst assessing {ident}. The market price IMPLIES these forward expectations "
        f"(derived deterministically, NOT a price): {ve._bar_str(imp)}.\n"
        "Given the evidence below (SEC filings + earnings call + independent signals, all dated up to the "
        "assessment date), will the company BEAT these market-implied expectations over the next ~1 year?\n"
        "Answer with EXACTLY ONE WORD: YES or NO." + tail +
        "\n\nEVIDENCE:\n" + json.dumps(ev, default=str)[:6000] + pack_block)
    cl = _llm_logprobs(prompt, model=model)
    yn = _extract_yes_no(cl) if cl else None
    if yn is None:
        return None
    ly, ln = yn
    m = max(ly, ln)
    p_beat = math.exp(ly - m) / (math.exp(ly - m) + math.exp(ln - m))
    # log-odds preserve cross-sectional RESOLUTION that the softmax saturates (RLHF overconfidence pushes
    # p_beat to ~0/1); clipped for stability. The logit is the better RANKING signal; keep both.
    logit = max(-15.0, min(15.0, ly - ln))
    return {"p_beat": round(p_beat, 4), "tilt": round(p_beat - 0.5, 4), "logit": round(logit, 4)}


# ---------------------------------------------------------------------------
# PHASE 0 — logprob tilt vs verbalized af/1B, on the saved backtest rows.
# ---------------------------------------------------------------------------

def _load_rows(anchors=None) -> list:
    with gzip.open(_ROWS_GZ) as fh:
        rows = json.load(fh)
    rows = [r for r in rows if r.get("_has_af") and r.get("_has_base") and r.get("realized") is not None]
    if anchors:
        keep = set(anchors)
        rows = [r for r in rows if r["anchor"] in keep]
    return rows


def phase0_logprob(anchors=("2024-03-01", "2024-06-01", "2024-09-01"), *, region="us",
                   blind_diag=12, progress="/tmp/aa_lp.sum") -> dict:
    """Reuse the saved rows (af/1B/QV/realized already computed); add ONE logprob-tilt call per name; score
    logprob_tilt orthogonal-to-QV IC vs af_ev_div (0.108) + base_1B, its correlation/orthogonality to them,
    whether it lifts the af+1B blend, and a named/blind contamination diagnostic."""
    rows_all = _load_rows(anchors)
    eng = get_engine()
    ncalls = 0
    diag = []
    with eng.connect() as conn:
        for r in rows_all:
            sym, anchor = r["sym"], r["anchor"]
            try:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    r["sig_lp"] = None
                    continue
                evd = pa.raw_evidence(conn, sym, anchor, blind=False)
                pack = ep.build_pack(conn, sym, anchor)
                lp = logprob_beat_tilt(evd, imp, sym=sym, blind=False, pack=pack)
                ncalls += 1
                r["sig_lp"] = lp["tilt"] if lp else None
                r["sig_lp_logit"] = lp["logit"] if lp else None
                if lp and len(diag) < blind_diag:
                    evb = pa.raw_evidence(conn, sym, anchor, blind=True)
                    lpb = logprob_beat_tilt(evb, imp, blind=True, pack=pack)
                    ncalls += 1
                    if lpb:
                        diag.append({"named": lp["logit"], "blind": lpb["logit"], "realized": r["realized"]})
            except Exception as e:
                log.warning("phase0 %s@%s: %s", sym, anchor, e)
                try:
                    conn.rollback()
                except Exception:
                    pass
                r["sig_lp"] = None
            open(progress, "w").write(f"lp calls={ncalls}/{len(rows_all)}")

    rows = [r for r in rows_all if r.get("sig_lp") is not None]
    # the existing af+1B blend, then the logprob LOGIT (better resolution than the saturated softmax) added to it
    af._add_blend(rows, "sig_ev_div", "sig_base", 0.5, "sig_afblend")
    af._add_blend(rows, "sig_lp_logit", "sig_afblend", 0.5, "sig_lp_plus_afblend")
    out = {
        "test": "phase0_logprob_tilt", "n": len(rows), "n_calls": ncalls,
        "anchors": sorted({r["anchor"] for r in rows}),
        "signals": {
            "af_ev_div": af._score(rows, "sig_ev_div"),
            "base_1B": af._score(rows, "sig_base"),
            "af1B_blend": af._score(rows, "sig_afblend"),
            "logprob_tilt_softmax": af._score(rows, "sig_lp"),
            "logprob_tilt_logit": af._score(rows, "sig_lp_logit"),
            "lp_logit_plus_af1B": af._score(rows, "sig_lp_plus_afblend"),
        },
        "corr_lp_af": round(af._corr_between(rows, "sig_lp_logit", "sig_ev_div") or 0, 4),
        "corr_lp_1b": round(af._corr_between(rows, "sig_lp_logit", "sig_base") or 0, 4),
    }
    if diag:
        nm = [d["named"] for d in diag]; bl = [d["blind"] for d in diag]; rz = [d["realized"] for d in diag]
        out["diag"] = {"n": len(diag), "corr_named_blind": round(pa._spearman(nm, bl) or 0, 4),
                       "ic_named": round(pa._spearman(nm, rz) or 0, 4),
                       "ic_blind": round(pa._spearman(bl, rz) or 0, 4)}
    return out


def _summary0(o: dict) -> str:
    L = [f"PHASE 0 LOGPROB TILT: n={o['n']} calls={o['n_calls']} anchors={len(o['anchors'])}"]
    for k, v in o["signals"].items():
        if not v:
            continue
        ls = v.get("ls") or {}
        L.append(f"  [{k:15s}] orth-to-QV IC={v.get('ic_orth')} (raw {v.get('ic')}) | "
                 f"L/S={ls.get('ls_return_mean')} t={ls.get('ls_return_t')}")
    L.append(f"  orthogonality: corr(logprob, af)={o.get('corr_lp_af')} corr(logprob, 1B)={o.get('corr_lp_1b')}")
    if o.get("diag"):
        d = o["diag"]
        L.append(f"  CONTAMINATION (n={d['n']}): corr(named,blind)={d['corr_named_blind']} "
                 f"IC_named={d['ic_named']} IC_blind={d['ic_blind']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "smoke"
    if mode == "smoke":
        rows = _load_rows(("2024-06-01",))[:1]
        eng = get_engine()
        with eng.connect() as conn:
            for r in rows:
                imp = pa.implied_for(r["sym"], r["anchor"])
                evd = pa.raw_evidence(conn, r["sym"], r["anchor"], blind=False)
                pack = ep.build_pack(conn, r["sym"], r["anchor"])
                print("SYM", r["sym"], r["anchor"], "BAR", ve._bar_str(imp))
                print("LOGPROB TILT", logprob_beat_tilt(evd, imp, sym=r["sym"], pack=pack))
                print("(saved af_ev_div=%s, base_1B=%s, realized=%s)" %
                      (r.get("sig_ev_div"), r.get("sig_base"), r.get("realized")))
    elif mode == "phase0":
        ancs = tuple(sys.argv[2].split(",")) if len(sys.argv) > 2 else ("2024-03-01", "2024-06-01", "2024-09-01")
        res = phase0_logprob(anchors=ancs)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary0(res))
    else:
        print("modes: smoke | phase0")
