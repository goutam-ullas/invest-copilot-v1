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
from . import easy_games_universe as eg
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
    import time as _time
    for _attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                resp = json.loads(r.read())
            return (resp["choices"][0].get("logprobs") or {}).get("content")
        except Exception as e:
            transient = ("429" in str(e) or "Too Many" in str(e) or "500" in str(e)
                         or "502" in str(e) or "503" in str(e) or "timed out" in str(e).lower())
            if _attempt < 4 and transient:
                _time.sleep(2 ** (_attempt + 1))
                continue
            if _attempt >= 4:
                log.warning("_llm_logprobs failed: %s", e)
                return None
            _time.sleep(2)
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


# ---------------------------------------------------------------------------
# PHASE A — the adversarial advocates + the tail-DIFFERENTIATION kill-check.
# Bear Challenger and Bull Champion argue INDEPENDENTLY (neither sees the other or the single-call packet).
# The gate: do the adversarial tails genuinely DIFFER from form_assumptions' self-reported g_bull/g_bear, and
# do they anchor LESS to the market-implied bar (the consensus-convergence fix)? If the tails just reproduce
# the single-call ones, the adversarial half is dead -> KILL.
# ---------------------------------------------------------------------------

def _advocate(side: str, ev: dict, imp: dict, sym: str | None, blind: bool, pack: dict | None,
              model: str) -> dict | None:
    if not os.getenv("OPENAI_API_KEY"):
        return None
    ident = "a company (identity withheld)" if blind else (f"the company {sym}" if sym else "the company below")
    tail = ("" if blind else " Use your knowledge AS OF YOUR TRAINING CUTOFF plus the fresh evidence; do NOT use "
            "any knowledge of events after the assessment date.")
    pack_block = ("\n\nINDEPENDENT MARKET SIGNALS (not from the company):\n" + json.dumps(pack, default=str)[:2000]) if pack else ""
    if side == "bear":
        role = ("You are a SHORT-SELLER / skeptical bear analyst. Build the BEAR case ONLY: what specifically in "
                "the evidence could make this company MISS the market-implied bar? Be genuinely adversarial — find "
                "the fault lines, ground them in disclosed risks. Give your realistic DOWNSIDE (bad-but-not-"
                "catastrophic) 5-year revenue CAGR and terminal operating margin.")
        keys = ('"bear_growth":<float decimal 5y rev CAGR>, "bear_margin":<float decimal>, '
                '"key_risk":"<the single most important downside driver>", "rationale":"<one line>"')
    else:
        role = ("You are a LONG-BIASED bull analyst / champion. Build the BULL case ONLY: what specifically in the "
                "evidence could make this company BEAT the market-implied bar? Be genuinely constructive — find the "
                "underappreciated drivers. Give your realistic UPSIDE (good-but-plausible) 5-year revenue CAGR and "
                "terminal operating margin.")
        keys = ('"bull_growth":<float decimal 5y rev CAGR>, "bull_margin":<float decimal>, '
                '"key_driver":"<the single most important upside driver>", "rationale":"<one line>"')
    prompt = (f"{role}\nYou are assessing {ident}. The market price IMPLIES (derived deterministically, NOT a "
              f"price): {ve._bar_str(imp)}.\nOutput ONLY compact JSON: {{{keys}}}. Decimals only (0.12 = 12%)."
              + tail + " Never state the price itself.\n\nEVIDENCE:\n" + json.dumps(ev, default=str)[:6000] + pack_block)
    try:
        txt = ve._llm_chat(prompt, model=model, max_tokens=240)
        if not txt:
            return None
        d = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
        return d
    except Exception as e:
        log.warning("_advocate(%s) failed: %s", side, e)
        return None


def bear_challenge(ev, imp, sym=None, blind=False, pack=None, model=JUDGE_MODEL):
    return _advocate("bear", ev, imp, sym, blind, pack, model)


def bull_champion(ev, imp, sym=None, blind=False, pack=None, model=JUDGE_MODEL):
    return _advocate("bull", ev, imp, sym, blind, pack, model)


def phaseA_tail_diff(anchor="2024-06-01", n_names=5, region="us") -> dict:
    """KILL-CHECK. For a few names: single-call form_assumptions (g_bull/g_bear) vs INDEPENDENT adversarial
    bear/bull advocates. Do the adversarial tails DIFFER from the single-call ones, and do they anchor LESS to
    the implied bar? Cheap (~3 calls/name). Reports a per-name table + aggregate diff stats + a kill verdict."""
    rows = _load_rows((anchor,))[:n_names * 3]  # over-sample; some will lack kernel/evidence
    eng = get_engine()
    recs = []
    with eng.connect() as conn:
        for r in rows:
            if len(recs) >= n_names:
                break
            sym = r["sym"]
            imp = pa.implied_for(sym, anchor)
            if imp is None or imp.get("implied_5y_cagr") is None:
                continue
            ev = pa.raw_evidence(conn, sym, anchor, blind=False)
            if pa.evidence_richness(ev) == 0:
                continue
            pack = ep.build_pack(conn, sym, anchor)
            single = af.form_assumptions(ev, imp, sym=sym, blind=False, pack=pack)
            bear = bear_challenge(ev, imp, sym=sym, pack=pack)
            bull = bull_champion(ev, imp, sym=sym, pack=pack)
            if not (single and bear and bull):
                continue
            imp_c = float(imp.get("implied_5y_cagr") or 0.0)
            try:
                sg_bull = float(single.get("g_bull")); sg_bear = float(single.get("g_bear"))
                ab_bull = float(bull.get("bull_growth")); ab_bear = float(bear.get("bear_growth"))
            except (TypeError, ValueError):
                continue
            # Reject parse/hallucination garbage: a 5y revenue CAGR outside [-50%, +100%] is nonsense (e.g. the
            # bear that emitted "3.0" = 300%). Skip the name rather than let one outlier corrupt the aggregate.
            if not all(-0.5 <= x <= 1.0 for x in (sg_bull, sg_bear, ab_bull, ab_bear)):
                continue
            single_mid = (sg_bull + sg_bear) / 2.0
            adv_mid = (ab_bull + ab_bear) / 2.0
            recs.append({
                "sym": sym, "implied_cagr": round(imp_c, 3),
                "single_bear": round(sg_bear, 3), "adv_bear": round(ab_bear, 3),
                "single_bull": round(sg_bull, 3), "adv_bull": round(ab_bull, 3),
                "bull_diff": round(ab_bull - sg_bull, 3), "bear_diff": round(ab_bear - sg_bear, 3),
                "spread_single": round(sg_bull - sg_bear, 3), "spread_adv": round(ab_bull - ab_bear, 3),
                "bar_dist_single": round(abs(single_mid - imp_c), 3), "bar_dist_adv": round(abs(adv_mid - imp_c), 3),
                "bear_key_risk": bear.get("key_risk"), "bull_key_driver": bull.get("key_driver"),
            })
    if not recs:
        return {"ok": False, "note": "no_usable_names", "anchor": anchor}
    import statistics as st
    mean_bull_diff = st.mean(abs(x["bull_diff"]) for x in recs)
    mean_bear_diff = st.mean(abs(x["bear_diff"]) for x in recs)
    mean_spread_single = st.mean(x["spread_single"] for x in recs)
    mean_spread_adv = st.mean(x["spread_adv"] for x in recs)
    mean_bardist_single = st.mean(x["bar_dist_single"] for x in recs)
    mean_bardist_adv = st.mean(x["bar_dist_adv"] for x in recs)
    # KILL gate: tails must MATERIALLY differ from the single-call ones (>~1.5pp avg on at least one tail).
    tails_differ = (mean_bull_diff >= 0.015 or mean_bear_diff >= 0.015)
    return {
        "test": "phaseA_tail_differentiation", "anchor": anchor, "n": len(recs),
        "mean_abs_bull_diff": round(mean_bull_diff, 4), "mean_abs_bear_diff": round(mean_bear_diff, 4),
        "mean_spread_single": round(mean_spread_single, 4), "mean_spread_adv": round(mean_spread_adv, 4),
        "mean_bar_dist_single": round(mean_bardist_single, 4), "mean_bar_dist_adv": round(mean_bardist_adv, 4),
        "adv_tails_wider": mean_spread_adv > mean_spread_single,
        "adv_diverges_from_bar_more": mean_bardist_adv > mean_bardist_single,
        "KILL_GATE_tails_differ": tails_differ,
        "verdict": ("PROCEED — adversarial tails differ from single-call" if tails_differ
                    else "KILL — adversarial tails reproduce the single-call tails"),
        "per_name": recs,
    }


LOGIT_TEMP = 5.0  # pre-registered de-saturation temperature for adv_logit_v2 (NOT tuned on the outcome)


def _adv_signals(kernel: dict, bear: dict, bull: dict, p_beat: float | None,
                 logit: float | None = None) -> dict | None:
    """DCF-reprice the adversarial tails through the PIT kernel and form the candidate signals:
      adv_fixed    = 0.5*(bull_div + bear_div)              magnitude ASYMMETRY, direction-free
      adv_logit    = p_beat*bull_div + (1-p_beat)*bear_div  OLD (saturated softmax weight — under-tested)
      adv_logit_v2 = w*bull_div + (1-w)*bear_div, w=sigmoid(logit/T)  THE FIX (de-saturated log-odds weight)
      adv_disagree = bull_div - bear_div                    dispersion / uncertainty
    Returns None on parse garbage (CAGR outside [-50%,+100%] or margin outside [-50%,90%])."""
    import math
    try:
        bg = float(bull.get("bull_growth")); bm = float(bull.get("bull_margin"))
        rg = float(bear.get("bear_growth")); rm = float(bear.get("bear_margin"))
    except (TypeError, ValueError):
        return None
    if not (all(-0.5 <= x <= 1.0 for x in (bg, rg)) and all(-0.5 <= x <= 0.9 for x in (bm, rm))):
        return None
    spot = kernel["spot"]
    def _clip(x, lim=3.0):
        return max(-lim, min(lim, x))
    bull_div = _clip(af.reprice_cagr(kernel, bg, bm) / spot - 1.0)
    bear_div = _clip(af.reprice_cagr(kernel, rg, rm) / spot - 1.0)
    pb = 0.5 if p_beat is None else max(0.0, min(1.0, p_beat))
    w = pb if logit is None else 1.0 / (1.0 + math.exp(-max(-15.0, min(15.0, logit)) / LOGIT_TEMP))
    return {
        "adv_fixed": _clip(0.5 * (bull_div + bear_div)),
        "adv_logit": _clip(pb * bull_div + (1.0 - pb) * bear_div),
        "adv_logit_v2": _clip(w * bull_div + (1.0 - w) * bear_div),
        "adv_disagree": _clip(bull_div - bear_div),
        "bull_div": bull_div, "bear_div": bear_div,
    }


def _incremental_ci(rows, sigkey, ctrl_keys, n_boot=600):
    """Anchor-block bootstrap of the INCREMENTAL IC: residualize sigkey on ctrl_keys per anchor, then IC to
    returns. Returns point + p5/p50/p95 + frac>0. Deterministic LCG seed (no Math.random)."""
    anchors = sorted({r["anchor"] for r in rows})
    by_a = {a: [r for r in rows if r["anchor"] == a] for a in anchors}
    na = len(anchors)

    def _inc(sample):
        grp_by: dict = {}
        for r in sample:
            grp_by.setdefault(r["anchor"], []).append(r)
        res, real = [], []
        for a, grp in grp_by.items():
            if len(grp) < 6:
                continue
            y = pa._z([g[sigkey] for g in grp])
            Xc = [pa._z([g[k] for g in grp]) for k in ctrl_keys]
            res += af._resid_multi(y, Xc); real += [g["realized"] for g in grp]
        return pa._spearman(res, real) if len(res) >= 6 else None

    point = _inc(rows)
    seed = 987654
    dist = []
    for _b in range(n_boot):
        pick = []
        for _ in range(na):
            seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
            pick.append(anchors[seed % na])
        sample = []
        for a in pick:
            sample += by_a[a]
        ic = _inc(sample)
        if ic is not None:
            dist.append(ic)
    if not dist:
        return {"point": round(point, 4) if point is not None else None}
    s = sorted(dist)
    return {"point": round(point, 4) if point is not None else None,
            "p5": round(s[int(0.05 * len(s))], 4), "p50": round(s[len(s) // 2], 4),
            "p95": round(s[min(len(s) - 1, int(0.95 * len(s)))], 4),
            "frac_gt_0": round(sum(1 for x in dist if x > 0) / len(dist), 3)}


def phaseC_adversarial(anchors=None, *, region="us", diag_per_anchor=3,
                       progress="/tmp/aa_advC.sum") -> dict:
    """POWERED. For the 19-anchor easy_games grid (joined to the saved af/1B/QV rows), run bear+bull+logit
    (3 calls/name), DCF-reprice the adversarial tails, and test whether the adversarial MAGNITUDE signals add
    over {af, 1B, logit}. Scores orth-to-QV IC + L/S + incremental-over-blend + anchor-block bootstrap CIs +
    a clean named/blind contamination check on adv_logit and the logit tilt."""
    from . import variant_expectations as _ve
    anchors = anchors or _ve.ANCHORS_365_MONTHLY
    rows_all = _load_rows(anchors)
    eng = get_engine()
    ncalls = 0
    diag = []
    kept = []
    with eng.connect() as conn:
        for r in rows_all:
            sym, anchor = r["sym"], r["anchor"]
            try:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                kernel = af.build_pit_kernel(sym, conn, anchor, region=region)
                if kernel is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                pack = ep.build_pack(conn, sym, anchor)
                bear = bear_challenge(ev, imp, sym=sym, pack=pack); ncalls += 1
                bull = bull_champion(ev, imp, sym=sym, pack=pack); ncalls += 1
                lp = logprob_beat_tilt(ev, imp, sym=sym, pack=pack); ncalls += 1
                if not (bear and bull):
                    continue
                p_beat = lp["p_beat"] if lp else None
                sig = _adv_signals(kernel, bear, bull, p_beat)
                if sig is None:
                    continue
                r["sig_lp_logit"] = lp["logit"] if lp else 0.0
                r["sig_adv_fixed"] = sig["adv_fixed"]
                r["sig_adv_logit"] = sig["adv_logit"]
                r["sig_adv_disagree"] = sig["adv_disagree"]
                kept.append(r)
                # clean contamination: blind bear+bull+logit on a per-anchor subset
                if len([d for d in diag if d["anchor"] == anchor]) < diag_per_anchor:
                    evb = pa.raw_evidence(conn, sym, anchor, blind=True)
                    bearb = bear_challenge(evb, imp, blind=True, pack=pack)
                    bullb = bull_champion(evb, imp, blind=True, pack=pack)
                    lpb = logprob_beat_tilt(evb, imp, blind=True, pack=pack)
                    ncalls += 3
                    if bearb and bullb:
                        sb = _adv_signals(kernel, bearb, bullb, (lpb["p_beat"] if lpb else None))
                        if sb:
                            diag.append({"anchor": anchor, "named_advlogit": sig["adv_logit"],
                                         "blind_advlogit": sb["adv_logit"],
                                         "named_logit": (lp["logit"] if lp else 0.0),
                                         "blind_logit": (lpb["logit"] if lpb else 0.0),
                                         "realized": r["realized"]})
            except Exception as e:
                log.warning("phaseC %s@%s: %s", sym, anchor, e)
                try:
                    conn.rollback()
                except Exception:
                    pass
            open(progress, "w").write(f"advC calls={ncalls} kept={len(kept)}")

    rows = kept
    # blends
    af._add_blend(rows, "sig_ev_div", "sig_base", 0.5, "sig_afblend")           # af+1B
    af._add_blend(rows, "sig_lp_logit", "sig_afblend", 0.5, "sig_lp_af")         # +logit
    # incremental-over-{af,1B,logit}: residualize each adv signal on those three, per anchor, then IC
    def _incremental_ic(sigkey):
        import numpy as np
        by_a: dict = {}
        for x in rows:
            by_a.setdefault(x["anchor"], []).append(x)
        res_all, real_all = [], []
        for a, grp in by_a.items():
            if len(grp) < 6:
                continue
            y = pa._z([g[sigkey] for g in grp])
            Xc = [pa._z([g["sig_ev_div"] for g in grp]), pa._z([g["sig_base"] for g in grp]),
                  pa._z([g["sig_lp_logit"] for g in grp])]
            resid = af._resid_multi(y, Xc)
            res_all += resid; real_all += [g["realized"] for g in grp]
        return round(pa._spearman(res_all, real_all) or 0, 4) if len(res_all) >= 6 else None

    out = {
        "test": "phaseC_adversarial", "n": len(rows), "n_calls": ncalls,
        "anchors": sorted({r["anchor"] for r in rows}),
        "signals": {
            "af_ev_div": af._score(rows, "sig_ev_div"),
            "base_1B": af._score(rows, "sig_base"),
            "logit_tilt": af._score(rows, "sig_lp_logit"),
            "af1B_blend": af._score(rows, "sig_afblend"),
            "logit+af1B": af._score(rows, "sig_lp_af"),
            "adv_fixed": af._score(rows, "sig_adv_fixed"),
            "adv_logit": af._score(rows, "sig_adv_logit"),
            "adv_disagree": af._score(rows, "sig_adv_disagree"),
        },
        "incremental_over_af_1B_logit": {
            "adv_fixed": _incremental_ic("sig_adv_fixed"),
            "adv_logit": _incremental_ic("sig_adv_logit"),
            "adv_disagree": _incremental_ic("sig_adv_disagree"),
        },
        "corr": {
            "advlogit_af": round(af._corr_between(rows, "sig_adv_logit", "sig_ev_div") or 0, 4),
            "advlogit_logit": round(af._corr_between(rows, "sig_adv_logit", "sig_lp_logit") or 0, 4),
            "advfixed_af": round(af._corr_between(rows, "sig_adv_fixed", "sig_ev_div") or 0, 4),
        },
        "bootstrap": af._bootstrap_ci(rows, ["sig_ev_div", "sig_lp_logit", "sig_adv_logit", "sig_adv_fixed"],
                                      n_boot=600, diff_pair=("sig_lp_logit", "sig_ev_div")),
    }
    if diag:
        def _sp(a, b):
            return round(pa._spearman([d[a] for d in diag], [d[b] for d in diag]) or 0, 4)
        out["contamination"] = {
            "n": len(diag),
            "adv_logit": {"corr_named_blind": _sp("named_advlogit", "blind_advlogit"),
                          "ic_named": _sp("named_advlogit", "realized"), "ic_blind": _sp("blind_advlogit", "realized")},
            "logit": {"corr_named_blind": _sp("named_logit", "blind_logit"),
                      "ic_named": _sp("named_logit", "realized"), "ic_blind": _sp("blind_logit", "realized")},
        }
    return out


def phaseC2_confirm(anchors=None, *, region="us", save_rows="/tmp/aa_c2_rows.json",
                    progress="/tmp/aa_c2.sum") -> dict:
    """CONFIRMATORY (pre-registered). easy_games grid, reuse saved af/1B/QV rows, re-run bear+bull+logit,
    add the adv_logit_v2 FIX (de-saturated log-odds weight), SAVE rows, and put anchor-block bootstrap CIs on
    the standalone orth-ICs AND the incremental-over-{af,1B,logit} for adv_fixed/adv_logit_v2/adv_disagree,
    plus a temporal split-half (2024 vs 2025 anchors)."""
    from . import variant_expectations as _ve
    anchors = anchors or _ve.ANCHORS_365_MONTHLY
    rows_all = _load_rows(anchors)
    eng = get_engine()
    ncalls = 0
    kept = []
    with eng.connect() as conn:
        for r in rows_all:
            sym, anchor = r["sym"], r["anchor"]
            try:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                kernel = af.build_pit_kernel(sym, conn, anchor, region=region)
                if kernel is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                pack = ep.build_pack(conn, sym, anchor)
                bear = bear_challenge(ev, imp, sym=sym, pack=pack); ncalls += 1
                bull = bull_champion(ev, imp, sym=sym, pack=pack); ncalls += 1
                lp = logprob_beat_tilt(ev, imp, sym=sym, pack=pack); ncalls += 1
                if not (bear and bull):
                    continue
                sig = _adv_signals(kernel, bear, bull, (lp["p_beat"] if lp else None),
                                   logit=(lp["logit"] if lp else None))
                if sig is None:
                    continue
                r["sig_lp_logit"] = lp["logit"] if lp else 0.0
                r["sig_adv_fixed"] = sig["adv_fixed"]
                r["sig_adv_logit"] = sig["adv_logit"]
                r["sig_adv_logit_v2"] = sig["adv_logit_v2"]
                r["sig_adv_disagree"] = sig["adv_disagree"]
                kept.append(r)
            except Exception as e:
                log.warning("phaseC2 %s@%s: %s", sym, anchor, e)
                try:
                    conn.rollback()
                except Exception:
                    pass
            open(progress, "w").write(f"c2 calls={ncalls} kept={len(kept)}")

    rows = kept
    if save_rows:
        keep_cols = ("sym", "anchor", "realized", "val", "qual", "sig_base", "sig_ev_div",
                     "sig_lp_logit", "sig_adv_fixed", "sig_adv_logit", "sig_adv_logit_v2", "sig_adv_disagree")
        try:
            json.dump([{k: r.get(k) for k in keep_cols} for r in rows], open(save_rows, "w"), default=str)
        except Exception as e:
            log.warning("save_rows failed: %s", e)

    ctrl = ["sig_ev_div", "sig_base", "sig_lp_logit"]
    adv_keys = ["sig_adv_fixed", "sig_adv_logit", "sig_adv_logit_v2", "sig_adv_disagree"]
    y2024 = [r for r in rows if r["anchor"] < "2025-01-01"]
    y2025 = [r for r in rows if r["anchor"] >= "2025-01-01"]

    def _inc_point(rws, sigkey):
        return _incremental_ci(rws, sigkey, ctrl, n_boot=1).get("point")

    out = {
        "test": "phaseC2_confirm", "n": len(rows), "n_calls": ncalls, "anchors": len(set(r["anchor"] for r in rows)),
        "standalone_orth_ic": {k: af._score(rows, k)["ic_orth"] for k in (["sig_ev_div", "sig_base", "sig_lp_logit"] + adv_keys)},
        "incremental_ci_over_af_1B_logit": {k: _incremental_ci(rows, k, ctrl, n_boot=600) for k in adv_keys},
        "split_half_incremental": {
            k: {"2024": _inc_point(y2024, k), "2025": _inc_point(y2025, k),
                "same_sign": (lambda a, b: (a is not None and b is not None and (a > 0) == (b > 0)))(
                    _inc_point(y2024, k), _inc_point(y2025, k))}
            for k in adv_keys
        },
        "n_2024": len(y2024), "n_2025": len(y2025),
    }
    return out


def phaseC2_generalize(pool="mega", anchors=None, *, max_names=30, region="us",
                       save_rows="/tmp/aa_gen_rows.json", progress="/tmp/aa_gen.sum") -> dict:
    """ARM 2 (pre-registered, conditional). CROSS-UNIVERSE generalization: run the FULL signal set fresh
    (1B + af + bear + bull + logit = 5 calls/name) on a DIFFERENT universe (default mega-cap) at the same
    2024-25 anchors. Tests whether adv_disagree / adv_logit_v2 hold their orthogonal incremental over {af,1B,
    logit} on entirely different NAMES (not just a different time-slice). Bootstrap CI on the incrementals."""
    from . import variant_expectations as _ve
    anchors = anchors or _ve.ANCHORS_365_MONTHLY
    eng = get_engine()
    ncalls = 0
    kept = []
    with eng.connect() as conn:
        for anchor in anchors:
            if not pa.cutoff_clean(anchor):
                continue
            names = eg.cohort(conn, anchor, pool=pool, source="docs", max_names=max_names)
            for sym in names:
                try:
                    imp = pa.implied_for(sym, anchor)
                    if imp is None or imp.get("implied_5y_cagr") is None:
                        continue
                    kernel = af.build_pit_kernel(sym, conn, anchor, region=region)
                    if kernel is None:
                        continue
                    ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                    if pa.evidence_richness(ev) == 0:
                        continue
                    rr = pa._fwd_return(conn, sym, anchor, 365)
                    if rr is None:
                        continue
                    v, q = pa._qv_raw(conn, sym, anchor)
                    if v is None or q is None:
                        continue
                    pack = ep.build_pack(conn, sym, anchor)
                    jb = ve.judge_variant(ev, imp, sym=sym, blind=False, pack=pack); ncalls += 1
                    ja = af.form_assumptions(ev, imp, sym=sym, blind=False, pack=pack); ncalls += 1
                    bear = bear_challenge(ev, imp, sym=sym, pack=pack); ncalls += 1
                    bull = bull_champion(ev, imp, sym=sym, pack=pack); ncalls += 1
                    lp = logprob_beat_tilt(ev, imp, sym=sym, pack=pack); ncalls += 1
                    if not (bear and bull):
                        continue
                    sig = _adv_signals(kernel, bear, bull, (lp["p_beat"] if lp else None),
                                       logit=(lp["logit"] if lp else None))
                    if sig is None:
                        continue
                    asig = af.assumption_signals(ja, kernel) if ja else {}
                    kept.append({"sym": sym, "anchor": anchor, "realized": rr, "val": v, "qual": q,
                                 "sig_base": (ve._signal(jb) if jb else 0.0),
                                 "sig_ev_div": asig.get("ev_div", 0.0),
                                 "sig_lp_logit": (lp["logit"] if lp else 0.0),
                                 "sig_adv_fixed": sig["adv_fixed"], "sig_adv_logit_v2": sig["adv_logit_v2"],
                                 "sig_adv_disagree": sig["adv_disagree"]})
                except Exception as e:
                    log.warning("phaseC2_gen %s@%s: %s", sym, anchor, e)
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                open(progress, "w").write(f"gen[{pool}] calls={ncalls} kept={len(kept)}")

    rows = kept
    if save_rows:
        try:
            json.dump(rows, open(save_rows, "w"), default=str)
        except Exception:
            pass
    ctrl = ["sig_ev_div", "sig_base", "sig_lp_logit"]
    adv = ["sig_adv_fixed", "sig_adv_logit_v2", "sig_adv_disagree"]
    return {
        "test": "phaseC2_generalize", "pool": pool, "n": len(rows), "n_calls": ncalls,
        "anchors": len(set(r["anchor"] for r in rows)),
        "standalone_orth_ic": {k: af._score(rows, k)["ic_orth"] for k in (["sig_ev_div", "sig_base", "sig_lp_logit"] + adv)},
        "incremental_ci_over_af_1B_logit": {k: _incremental_ci(rows, k, ctrl, n_boot=600) for k in adv},
    }


def _summary_gen(o: dict) -> str:
    L = [f"ARM 2 GENERALIZE [{o['pool']}]: n={o['n']} calls={o['n_calls']} anchors={o['anchors']}"]
    L.append("  standalone orth-to-QV IC:")
    for k, v in o["standalone_orth_ic"].items():
        L.append(f"    {k:20s} {v}")
    L.append("  incremental-over-{af,1B,logit} (bootstrap CI):")
    for k, c in o["incremental_ci_over_af_1B_logit"].items():
        L.append(f"    {k:20s} point={c.get('point')} CI[{c.get('p5')},{c.get('p95')}] frac>0={c.get('frac_gt_0')}")
    return "\n".join(L)


def _summaryC2(o: dict) -> str:
    L = [f"PHASE C2 CONFIRM: n={o['n']} (2024={o['n_2024']} 2025={o['n_2025']}) calls={o['n_calls']} anchors={o['anchors']}"]
    L.append("  standalone orth-to-QV IC:")
    for k, v in o["standalone_orth_ic"].items():
        L.append(f"    {k:20s} {v}")
    L.append("  incremental-over-{af,1B,logit} (anchor-block bootstrap CI):")
    for k, c in o["incremental_ci_over_af_1B_logit"].items():
        L.append(f"    {k:20s} point={c.get('point')} CI[{c.get('p5')},{c.get('p95')}] frac>0={c.get('frac_gt_0')}")
    L.append("  temporal split-half incremental (2024 | 2025 | same-sign):")
    for k, s in o["split_half_incremental"].items():
        L.append(f"    {k:20s} {s['2024']} | {s['2025']} | {s['same_sign']}")
    return "\n".join(L)


def _summaryC(o: dict) -> str:
    L = [f"PHASE C ADVERSARIAL: n={o['n']} calls={o['n_calls']} anchors={len(o['anchors'])}"]
    for k, v in o["signals"].items():
        if not v:
            continue
        ls = v.get("ls") or {}
        L.append(f"  [{k:12s}] orth-to-QV IC={v.get('ic_orth')} | L/S={ls.get('ls_return_mean')} t={ls.get('ls_return_t')}")
    L.append(f"  incremental-over-{{af,1B,logit}}: {o.get('incremental_over_af_1B_logit')}")
    L.append(f"  corr: {o.get('corr')}")
    bs = o.get("bootstrap") or {}
    for k, c in (bs.get("ci") or {}).items():
        if c:
            L.append(f"  CI[{k:14s}] p5/p50/p95={c['p5']}/{c['p50']}/{c['p95']}")
    if bs.get("diff_ci"):
        d = bs["diff_ci"]; L.append(f"  CI[logit-af DIFF] p5/p50/p95={d['p5']}/{d['p50']}/{d['p95']} frac>0={d['frac_gt_0']}")
    cont = o.get("contamination")
    if cont:
        for nm in ("adv_logit", "logit"):
            c = cont[nm]; L.append(f"  CONTAM[{nm}] n={cont['n']} corr(n,b)={c['corr_named_blind']} "
                                   f"IC_named={c['ic_named']} IC_blind={c['ic_blind']}")
    return "\n".join(L)


def frontier_compare(anchor="2026-07-22", n_names=10, frontier="claude-opus-4-8",
                     weak="openai/gpt-4o", region="us") -> dict:
    """QUALITATIVE (leak-safe: current anchor, output-quality not prediction). Run form_assumptions + bear + bull
    with a FRONTIER reasoner (Claude Opus) vs the weak gpt-4o on the SAME current names, and compare the OUTPUTS:
    tail differentiation (bull-bear growth spread), assumption levels, and the bull/bear rationales. Tests whether
    a capable model FIXES the weak-LLM execution failures (lazy/garbage tails) the capability ladder implies."""
    eng = get_engine()
    out = []
    with eng.connect() as conn:
        names = eg.cohort(conn, anchor, pool="easy_games", source="docs", max_names=n_names * 4)
        for sym in names:
            if len(out) >= n_names:
                break
            try:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                pack = ep.build_pack(conn, sym, anchor)
                rec = {"sym": sym, "implied_cagr": round(float(imp.get("implied_5y_cagr") or 0), 3)}
                for tag, model in (("weak", weak), ("frontier", frontier)):
                    ja = af.form_assumptions(ev, imp, sym=sym, blind=False, pack=pack, model=model)
                    bear = bear_challenge(ev, imp, sym=sym, pack=pack, model=model)
                    bull = bull_champion(ev, imp, sym=sym, pack=pack, model=model)
                    d = {}
                    if ja:
                        d["g_base"] = ja.get("g_base"); d["g_bull"] = ja.get("g_bull"); d["g_bear"] = ja.get("g_bear")
                        d["tm"] = ja.get("terminal_margin"); d["kpis"] = ja.get("key_kpis")
                    if bear and bull:
                        try:
                            d["adv_spread"] = round(float(bull.get("bull_growth")) - float(bear.get("bear_growth")), 3)
                        except (TypeError, ValueError):
                            d["adv_spread"] = None
                        d["bear_risk"] = (bear.get("key_risk") or "")[:140]
                        d["bull_driver"] = (bull.get("key_driver") or "")[:140]
                    rec[tag] = d
                out.append(rec)
            except Exception as e:
                log.warning("frontier_compare %s: %s", sym, e)
                try:
                    conn.rollback()
                except Exception:
                    pass
    # aggregate: mean adv tail spread + mean assumption dispersion (bull-bear) per model
    import statistics as st
    def _mean(tag, key):
        vals = [r[tag].get(key) for r in out if r.get(tag) and isinstance(r[tag].get(key), (int, float))]
        return round(st.mean(vals), 4) if vals else None
    return {
        "test": "frontier_compare", "anchor": anchor, "frontier": frontier, "weak": weak, "n": len(out),
        "mean_adv_spread": {"weak": _mean("weak", "adv_spread"), "frontier": _mean("frontier", "adv_spread")},
        "mean_assumption_spread": {
            "weak": round(st.mean([r["weak"]["g_bull"] - r["weak"]["g_bear"] for r in out
                                   if r.get("weak") and isinstance(r["weak"].get("g_bull"), (int, float))
                                   and isinstance(r["weak"].get("g_bear"), (int, float))]), 4) if out else None,
            "frontier": round(st.mean([r["frontier"]["g_bull"] - r["frontier"]["g_bear"] for r in out
                                       if r.get("frontier") and isinstance(r["frontier"].get("g_bull"), (int, float))
                                       and isinstance(r["frontier"].get("g_bear"), (int, float))]), 4) if out else None,
        },
        "per_name": out,
    }


def _orth_ic_h(rows, sigkey, retkey):
    """Orthogonal-to-QV IC of `sigkey` vs the horizon return `retkey` (z + QV-residualize per anchor)."""
    import numpy as np
    by_a: dict = {}
    for r in rows:
        if r.get(retkey) is None:
            continue
        by_a.setdefault(r["anchor"], []).append(r)
    orth, real = [], []
    for a, grp in by_a.items():
        if len(grp) < 6:
            continue
        zs = pa._z([g[sigkey] for g in grp])
        zv = pa._z([g["val"] for g in grp]); zq = pa._z([g["qual"] for g in grp])
        zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
        b = float(np.polyfit(zqv, zs, 1)[0]) if np.std(zqv) > 0 else 0.0
        for i, g in enumerate(grp):
            orth.append(zs[i] - b * zqv[i]); real.append(g[retkey])
    return round(pa._spearman(orth, real) or 0, 4) if len(orth) >= 6 else None


def _boot_ic_h(rows, sigkey, retkey, n_boot=400):
    """Anchor-block bootstrap CI of the orthogonal IC at one horizon."""
    anchors = sorted({r["anchor"] for r in rows if r.get(retkey) is not None})
    by_a = {a: [r for r in rows if r["anchor"] == a and r.get(retkey) is not None] for a in anchors}
    na = len(anchors)
    if na < 3:
        return None
    seed = 424242
    dist = []
    for _b in range(n_boot):
        pick = []
        for _ in range(na):
            seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
            pick.append(anchors[seed % na])
        sample = []
        for a in pick:
            sample += by_a[a]
        ic = _orth_ic_h(sample, sigkey, retkey)
        if ic is not None:
            dist.append(ic)
    if not dist:
        return None
    s = sorted(dist)
    return {"p5": round(s[int(0.05 * len(s))], 3), "p50": round(s[len(s) // 2], 3),
            "p95": round(s[min(len(s) - 1, int(0.95 * len(s)))], 3),
            "frac_gt_0": round(sum(1 for x in dist if x > 0) / len(dist), 3)}


def _add_overlay_blend(rows):
    """Per-anchor equal-z blend of {af, 1B, logit} -> r['sig_overlay']."""
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    for a, grp in by_a.items():
        za = pa._z([g.get("sig_ev_div") or 0.0 for g in grp])
        zb = pa._z([g.get("sig_base") or 0.0 for g in grp])
        zl = pa._z([g.get("sig_lp_logit") or 0.0 for g in grp])
        for i, g in enumerate(grp):
            g["sig_overlay"] = (za[i] + zb[i] + zl[i]) / 3.0


def horizon_sweep(rows_path=None, horizons=(60, 90, 180, 270, 365), n_boot=400) -> dict:
    """FREE (no LLM). Re-score the SAVED signal rows at multiple forward-return horizons (deterministic price
    data) to test HORIZON-ROBUSTNESS: is af/logit/overlay a genuine signal across horizons, or a 365d-only
    fluke? Reports orth-to-QV IC at each horizon + anchor-block bootstrap CIs for the key signals."""
    rows_path = rows_path or os.path.join(os.path.dirname(__file__), "results", "aa_c2_rows.json.gz")
    rows = json.load(gzip.open(rows_path)) if rows_path.endswith(".gz") else json.load(open(rows_path))
    rows = [r for r in rows if r.get("val") is not None and r.get("qual") is not None]
    has_logit = any(r.get("sig_lp_logit") is not None for r in rows)
    eng = get_engine()
    with eng.connect() as conn:
        for r in rows:
            for h in horizons:
                try:
                    r[f"ret_{h}"] = pa._fwd_return(conn, r["sym"], r["anchor"], h)
                except Exception:
                    conn.rollback()
                    r[f"ret_{h}"] = None
    if has_logit:
        _add_overlay_blend(rows)
    signals = [("af", "sig_ev_div"), ("1B", "sig_base")]
    if has_logit:
        signals += [("logit", "sig_lp_logit"), ("overlay_af1Blogit", "sig_overlay"),
                    ("dispersion", "sig_adv_disagree"), ("adv_logit_v2", "sig_adv_logit_v2")]
    out = {"test": "horizon_sweep", "rows": os.path.basename(rows_path), "n": len(rows),
           "horizons": list(horizons),
           "n_per_horizon": {h: sum(1 for r in rows if r.get(f"ret_{h}") is not None) for h in horizons},
           "orth_ic": {}, "boot_ci": {}}
    for name, key in signals:
        out["orth_ic"][name] = {h: _orth_ic_h(rows, key, f"ret_{h}") for h in horizons}
    for name, key in [s for s in signals if s[0] in ("af", "logit", "overlay_af1Blogit", "dispersion")]:
        out["boot_ci"][name] = {h: _boot_ic_h(rows, key, f"ret_{h}", n_boot) for h in horizons}
    return out


def mini_replication(anchors=None, *, model="openai/gpt-4o-mini", rows_path=None, region="us",
                     progress="/tmp/aa_mini.sum") -> dict:
    """MODEL-REPLICATION (firewall-clean). Re-run af (form_assumptions) + logit on the SAME 2024-25 anchors with
    gpt-4o-mini (~same Oct-2023 cutoff -> clean, ~15-30x cheaper) and compare orth-to-QV IC + corr vs the saved
    gpt-4o values. If af replicates on a DIFFERENT model, it's not a gpt-4o-specific quirk. Scored at 365d (the
    horizon where af works). Reuses saved rows for the gpt-4o comparison + QV + realized(365d)."""
    from . import variant_expectations as _ve
    anchors = anchors or _ve.ANCHORS_365_MONTHLY
    rows_path = rows_path or os.path.join(os.path.dirname(__file__), "results", "aa_c2_rows.json.gz")
    saved = json.load(gzip.open(rows_path)) if rows_path.endswith(".gz") else json.load(open(rows_path))
    want = [r for r in saved if r["anchor"] in set(anchors) and r.get("val") is not None
            and r.get("qual") is not None and r.get("realized") is not None]
    eng = get_engine()
    ncalls = 0
    kept = []
    with eng.connect() as conn:
        for r0 in want:
            sym, anchor = r0["sym"], r0["anchor"]
            try:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                kernel = af.build_pit_kernel(sym, conn, anchor, region=region)
                if kernel is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                pack = ep.build_pack(conn, sym, anchor)
                ja = af.form_assumptions(ev, imp, sym=sym, blind=False, pack=pack, model=model); ncalls += 1
                lp = logprob_beat_tilt(ev, imp, sym=sym, blind=False, pack=pack, model=model); ncalls += 1
                if not ja and not lp:
                    continue
                asig = af.assumption_signals(ja, kernel) if ja else {}
                kept.append({"sym": sym, "anchor": anchor, "realized": r0["realized"],
                             "val": r0["val"], "qual": r0["qual"],
                             "sig_af_mini": asig.get("ev_div"), "sig_logit_mini": (lp["logit"] if lp else None),
                             "sig_af_4o": r0.get("sig_ev_div"), "sig_logit_4o": r0.get("sig_lp_logit")})
            except Exception as e:
                log.warning("mini_repl %s@%s: %s", sym, anchor, e)
                try:
                    conn.rollback()
                except Exception:
                    pass
            open(progress, "w").write(f"mini calls={ncalls} kept={len(kept)}")

    af_rows = [r for r in kept if r.get("sig_af_mini") is not None and r.get("sig_af_4o") is not None]
    lg_rows = [r for r in kept if r.get("sig_logit_mini") is not None and r.get("sig_logit_4o") is not None]
    return {
        "test": "mini_replication", "model": model, "n": len(kept),
        "n_af": len(af_rows), "n_logit": len(lg_rows), "n_calls": ncalls,
        "orth_ic": {
            "af_mini": af._score(af_rows, "sig_af_mini")["ic_orth"] if af_rows else None,
            "af_4o": af._score(af_rows, "sig_af_4o")["ic_orth"] if af_rows else None,
            "logit_mini": af._score(lg_rows, "sig_logit_mini")["ic_orth"] if lg_rows else None,
            "logit_4o": af._score(lg_rows, "sig_logit_4o")["ic_orth"] if lg_rows else None,
        },
        "corr_mini_vs_4o": {
            "af": round(af._corr_between(af_rows, "sig_af_mini", "sig_af_4o") or 0, 4) if af_rows else None,
            "logit": round(af._corr_between(lg_rows, "sig_logit_mini", "sig_logit_4o") or 0, 4) if lg_rows else None,
        },
    }


def _summary_mini(o: dict) -> str:
    ic = o["orth_ic"]; c = o["corr_mini_vs_4o"]
    return "\n".join([
        f"MINI REPLICATION [{o['model']}]: n={o['n']} (af={o['n_af']} logit={o['n_logit']}) calls={o['n_calls']}",
        f"  af    orth-IC: mini={ic['af_mini']} vs 4o={ic['af_4o']} | corr(mini,4o)={c['af']}",
        f"  logit orth-IC: mini={ic['logit_mini']} vs 4o={ic['logit_4o']} | corr(mini,4o)={c['logit']}",
    ])


def _summary_hsweep(o: dict) -> str:
    L = [f"HORIZON SWEEP [{o['rows']}]: n={o['n']} horizons={o['horizons']}",
         f"  n_per_horizon: {o['n_per_horizon']}", "  orth-to-QV IC by horizon:"]
    hdr = "    " + "signal".ljust(20) + "".join(f"{h}d".rjust(9) for h in o["horizons"])
    L.append(hdr)
    for name, byh in o["orth_ic"].items():
        L.append("    " + name.ljust(20) + "".join(str(byh.get(h)).rjust(9) for h in o["horizons"]))
    L.append("  bootstrap CI [p5,p95] (frac>0) by horizon:")
    for name, byh in o["boot_ci"].items():
        L.append(f"    {name}:")
        for h in o["horizons"]:
            c = byh.get(h)
            if c:
                L.append(f"      {h}d: [{c['p5']},{c['p95']}] p50={c['p50']} frac>0={c['frac_gt_0']}")
    return "\n".join(L)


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
    elif mode == "phaseA":
        res = phaseA_tail_diff(anchor=(sys.argv[2] if len(sys.argv) > 2 else "2024-06-01"))
        print(json.dumps(res, indent=2, default=str))
        print("\nVERDICT:", res.get("verdict"))
    elif mode == "phaseC":
        res = phaseC_adversarial()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summaryC(res))
    elif mode == "phaseC2":
        res = phaseC2_confirm()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summaryC2(res))
    elif mode == "arm2":
        res = phaseC2_generalize(pool=(sys.argv[2] if len(sys.argv) > 2 else "mega"))
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary_gen(res))
    elif mode == "hsweep":
        res = horizon_sweep(rows_path=(sys.argv[2] if len(sys.argv) > 2 else None))
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary_hsweep(res))
    elif mode == "mini":
        res = mini_replication()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary_mini(res))
    elif mode == "frontier":
        res = frontier_compare(n_names=int(sys.argv[2]) if len(sys.argv) > 2 else 10)
        print(json.dumps(res, indent=2, default=str))
    else:
        print("modes: smoke | phase0 | phaseA | phaseC | phaseC2 | arm2 | hsweep | mini | frontier")
