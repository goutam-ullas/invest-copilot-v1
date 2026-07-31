# app/evals/arm_sampler.py
"""The ONLY component here that spends money: obtain one output per arm per symbol.

Everything else in this track — the gates, the validators, the registry, the
pre-registration — was built and tested without a single model call. This module is
the seam where that stops, so it is deliberately thin: assemble the pack once, ask
each arm, score with the already-tested validators, return. No scoring logic lives
here, because scoring that only runs when money is spent cannot be reviewed.

Two invariants the design turns on:

  * PACK ONCE, JUDGE MANY. Every arm at a given (symbol, anchor) reads byte-identical
    evidence. If arms saw different packs the comparison would confound judgement
    with evidence, and the pre-registration's validity conditions require one
    pack_sha per symbol per anchor.
  * REFUSE, DON'T DEGRADE. Sampling is gated by `require_spend_authorization`, which
    raises. A sampler that quietly returned zero rows would read as "the arm found
    nothing" — a false negative dressed as a result.

Reuses `variant_expectations._llm_chat`, which already routes Claude to the Anthropic
API and gpt-* to OpenAI with retry/backoff, rather than introducing a second client.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from . import arm_registry as ar
from . import measurement_universe as mu
from . import process_gates as pg

log = logging.getLogger(__name__)

MODEL_VERSION = "arm_sampler:v1"


# ---------------------------------------------------------------------------
# prompts — versioned, and the version is part of the arm identity
# ---------------------------------------------------------------------------

_HOLISTIC_PROMPT = """You are a buy-side analyst assessing {symbol}.

The market's current price IMPLIES these forward expectations, derived
deterministically as of the assessment date (this is NOT a price):
{bar}

EVIDENCE (everything knowable as of the assessment date):
{evidence}

Judge whether this company is more likely to BEAT or MISS that implied bar over the
next ~12 months, and whether the payoff is convex or concave.

Output ONLY compact JSON:
{{"ordinal_score": <int -2..2, negative=miss the bar, positive=beat it>,
  "ev_asymmetry": <float -1..1, positive=convex (large upside, limited downside)>,
  "narrative": "<2 sentences: where you differ from the implied bar and why>",
  "claims": [{{"statement": "<falsifiable claim>", "observable": "<what would show it>", "due_by": "<YYYY-QN>"}}],
  "citations": ["<evidence_id you used>"]}}
"""

_STRUCTURED_PROMPT = """You are a buy-side analyst forecasting {symbol}.

The market's current price IMPLIES these forward expectations, derived
deterministically as of the assessment date (this is NOT a price):
{bar}

EVIDENCE (everything knowable as of the assessment date):
{evidence}

Forecast the company's revenue growth and terminal margin. Your estimate may be
ABOVE or BELOW the implied bar — say what you actually think.

Output ONLY compact JSON, decimals only (0.12 = 12%):
{{"y1_growth": <float>, "g_bear": <float>, "g_base": <float>, "g_bull": <float>,
  "terminal_margin": <float>,
  "p_bear": <float 0..1>, "p_base": <float 0..1>, "p_bull": <float 0..1>,
  "variant_deltas": [{{"driver": "<revenue|margin|wacc|shares>", "direction": "<up|down>",
                      "magnitude": <float>, "mechanism": "<why>", "falsifier": "<what would disprove it>",
                      "horizon": "<YYYY-QN>"}}],
  "claims": [{{"statement": "<falsifiable claim>", "observable": "<what would show it>", "due_by": "<YYYY-QN>"}}],
  "citations": ["<evidence_id you used>"]}}
bear <= base <= bull. Probabilities sum to 1.0 — if you cannot form them, omit the
keys entirely rather than guessing; an omitted probability is recorded as a parse
failure, which is more useful than a fabricated prior.
"""


# R7 pass 1 — the SAME elicitation as structured:v1 with the {bar} block removed.
#
# Deliberately identical wording everywhere else, so the paired comparison isolates
# WITHHOLDING THE ANCHOR rather than a prompt rewrite. And deliberately silent about
# the fact that an anchor exists: telling the model "we are not showing you the
# market's expectation" primes it to perform independence, which is the behaviour
# under test. The anchor is absent, not discussed.
_BLIND_PROMPT = """You are a buy-side analyst forecasting {symbol}.

EVIDENCE (everything knowable as of the assessment date):
{evidence}

Forecast the company's revenue growth and terminal margin from this evidence.

Output ONLY compact JSON, decimals only (0.12 = 12%):
{{"y1_growth": <float>, "g_bear": <float>, "g_base": <float>, "g_bull": <float>,
  "terminal_margin": <float>,
  "p_bear": <float 0..1>, "p_base": <float 0..1>, "p_bull": <float 0..1>,
  "claims": [{{"statement": "<falsifiable claim>", "observable": "<what would show it>", "due_by": "<YYYY-QN>"}}],
  "citations": ["<evidence_id you used>"]}}
bear <= base <= bull. Probabilities sum to 1.0 — if you cannot form them, omit the
keys entirely rather than guessing; an omitted probability is recorded as a parse
failure, which is more useful than a fabricated prior.
"""

# R7 pass 3 — reveal the anchor and require a FALSIFIABLE reconciliation.
#
# The point is not to let the model revise toward the market. It is to make the
# disagreement explicit and checkable: if the delta is real, something observable
# must follow from it. `revised_g_base` is elicited so revision is MEASURABLE
# rather than silent — an arm that always snaps to the anchor when shown it has
# not formed an independent view, it has deferred, and that has to be visible.
_RECONCILE_PROMPT = """You previously forecast {symbol} from the evidence alone.

YOUR FORECAST: 5-year revenue CAGR {own_g:.1%}, terminal margin {own_m:.1%}

The market's current price IMPLIES: {bar}

You may keep your forecast or revise it. Both are legitimate — the market is
sometimes right. What is NOT legitimate is an unexplained gap.

Output ONLY compact JSON, decimals only (0.12 = 12%, NOT 12):
{{"revised_g_base": <float, DECIMAL — your g_base after seeing the implied bar;
                    repeat your original if you do not revise>,
  "revision_reason": "<why you moved, or why you did not>",
  "delta_drivers": [{{"driver": "<revenue|margin|wacc|shares|multiple>",
                     "direction": "<up|down>",
                     "mechanism": "<the specific thing the market is pricing that you are not, or vice versa>",
                     "falsifier": "<the observable that would settle it>",
                     "due_by": "<YYYY-QN>"}}],
  "confidence_in_own_view": <float 0..1>}}
If you cannot name a mechanism for the gap, say so in revision_reason rather than
inventing one — "I cannot account for the difference" is a real finding.
"""

# Keyed by FAMILY, not by arm id. Three tables and two branches here used to key
# off literal ids like "structured:v1", which meant registering any new arm — the
# opus-5 repoint, say — either KeyError'd here or, worse, fell through to a
# default and scored the wrong thing without saying so. Family is the property
# that actually determines the prompt; the model is not.
_PROMPTS = {ar.FAMILY_HOLISTIC: _HOLISTIC_PROMPT,
            ar.FAMILY_STRUCTURED: _STRUCTURED_PROMPT,
            ar.FAMILY_BLIND: _BLIND_PROMPT}


def _family(arm_id: str) -> str | None:
    return (ar.ARMS.get(arm_id) or {}).get("family")
# Raised after observing a real reply truncated mid-object: the holistic arm writes
# a narrative plus claims, and a cut-off final object is unparseable, which would be
# recorded as a parse failure that is really a budget failure.
# RAISED 2026-07-31 for reasoning models. Thinking tokens are billed against the
# same max_tokens budget as the visible reply, so a ceiling sized for a
# non-reasoning model squeezes the JSON: measured max_output 1428 with 7 of 74
# opus-5 calls at >=1300, i.e. already pressing the old 1400. A truncated final
# object is unparseable and is recorded as a PARSE failure -- a budget problem
# wearing a data problem's clothes, which is how the previous raise got needed too.
# Raising a ceiling costs nothing unused: output tokens are billed as produced.
_MAX_TOKENS = {ar.FAMILY_HOLISTIC: 3000, ar.FAMILY_STRUCTURED: 3400,
               ar.FAMILY_BLIND: 3400}

# Keys used to pick the best candidate object out of a multi-object reply.
_EXPECT_KEYS = {
    ar.FAMILY_HOLISTIC: ("ordinal_score", "ev_asymmetry", "narrative", "claims", "citations"),
    ar.FAMILY_STRUCTURED: ("g_base", "g_bull", "g_bear", "terminal_margin", "y1_growth",
                           "p_base", "claims", "citations"),
    ar.FAMILY_BLIND: ("g_base", "g_bull", "g_bear", "terminal_margin", "y1_growth",
                      "p_base", "claims", "citations"),
}


def _iter_json_candidates(text: str):
    r"""Yield every balanced {...} span in `text`.

    A greedy `\{.*\}` match is wrong here and cost a whole run: models sometimes emit
    several objects in one reply — a first attempt, prose like "let me correct that",
    then a corrected object — and the greedy span swallows all of them plus the prose,
    producing invalid JSON. Scanning balanced braces recovers each candidate
    separately. String-aware so a brace inside a narrative cannot unbalance the count.
    """
    depth = 0
    start = -1
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth:
                depth -= 1
                if depth == 0 and start >= 0:
                    yield text[start:i + 1]


def _parse_json(text: str | None, *, expect: tuple[str, ...] = ()) -> dict | None:
    """Best complete JSON object in a model reply, or None.

    "Best" is the candidate carrying the most of the expected keys, ties broken by
    the LAST one — a model that self-corrects puts its intended answer last, while a
    reply truncated at max_tokens leaves the final object incomplete and unparseable,
    so position alone is not a safe rule.

    Returning None on failure is deliberate: a parse failure must stay
    distinguishable from a legitimate output, never be coerced into a row.
    """
    if not text:
        return None
    best = None
    best_score = -1
    for cand in _iter_json_candidates(text):
        try:
            obj = json.loads(cand)
        except Exception:
            continue  # truncated or malformed candidate
        if not isinstance(obj, dict):
            continue
        score = sum(1 for k in expect if k in obj) if expect else len(obj)
        if score >= best_score:      # >= so later candidates win ties
            best, best_score = obj, score
    return best


def _evidence_digest(pack: dict, *, max_chars: int = 6000) -> str:
    """Render the pack for the prompt, carrying evidence_ids so citations can be
    validated against something real rather than accepted on faith."""
    ev = (pack or {}).get("evidence") or {}
    parts: list[str] = []
    for block in ("growth_margin_history", "guidance_track_record",
                  "fundamentals", "consensus_growth"):
        if ev.get(block):
            parts.append(f"[{block}] {json.dumps(ev[block], default=str)[:900]}")
    for s in (ev.get("snippets") or [])[:8]:
        if isinstance(s, dict):
            eid = s.get("evidence_id") or s.get("id") or "?"
            parts.append(f"[{eid}] {str(s.get('title') or '')[:120]} :: "
                         f"{str(s.get('text') or '')[:400]}")
    return "\n".join(parts)[:max_chars] or "(no evidence available)"


def sample_arm(arm_id: str, *, symbol: str, pack: dict, bar: str,
               n_samples: int = 1) -> list[dict]:
    """Ask one arm for n outputs on ONE pack. Spends money."""
    from .variant_expectations import _llm_chat

    spec = ar.arm(arm_id)
    # RAISES rather than returning []. This guard read `arm_id not in _PROMPTS`
    # while _PROMPTS was keyed by arm id; the moment the table moved to family
    # keys, every call returned an empty list and said nothing — a whole sampling
    # run would have looked like "the arm produced no parseable output" when in
    # fact no request was ever sent. An unregistered arm is a programming error,
    # not a data outcome, and the two must not share a return value. Every entry
    # point draws arm_ids from llm_arms(), so this cannot fire on a real run.
    fam = _family(arm_id)
    if not spec or fam not in _PROMPTS:
        raise KeyError(f"unregistered or unpromptable arm: {arm_id!r} (family={fam!r})")
    prompt = _PROMPTS[_family(arm_id)].format(symbol=symbol, bar=bar,
                                     evidence=_evidence_digest(pack))
    out: list[dict] = []
    for i in range(max(1, n_samples)):
        txt = _llm_chat(prompt, model=spec["model"],
                        max_tokens=_MAX_TOKENS.get(_family(arm_id), 700),
                        # temperature 0 for the first sample so the primary reading is
                        # reproducible; >0 thereafter so self-consistency measures
                        # genuine sampling dispersion rather than nothing.
                        temperature=0.0 if i == 0 else 0.7)
        parsed = _parse_json(txt, expect=_EXPECT_KEYS.get(_family(arm_id), ()))
        if parsed is None:
            log.warning("arm %s parse failure for %s (sample %d)", arm_id, symbol, i)
            continue
        out.append(parsed)
    return out


def sample_and_score(*, symbols: list[str] | None = None,
                     arm_ids: list[str] | None = None,
                     n_samples: int = 1,
                     anchor: str | None = None,
                     dry_run: bool = False) -> dict:
    """One pass over the universe: pack once, ask each arm, score, return.

    `dry_run` prices the run and returns without calling anything, so the cost can be
    checked against the estimate before authorising.
    """
    from ..db import get_engine
    from ..engines import quant_briefing as qb
    from ..engines.expectations import expectations_inversion as xinv

    arm_ids = arm_ids or ar.llm_arms()
    syms = list(symbols or mu.members())

    est = ar.estimate_cost_usd(arm_ids, n_symbols=len(syms), calls_per_name=n_samples)
    if dry_run:
        return {"ok": True, "dry_run": True, "estimate": est,
                "arms": arm_ids, "n_symbols": len(syms), "n_samples": n_samples}

    # Raises unless authorised. Deliberately before any work is done.
    ar.require_spend_authorization(arm_ids, n_symbols=len(syms),
                                  calls_per_name=n_samples)

    results: list[dict] = []
    failures: list[dict] = []
    eng = get_engine()
    with eng.connect() as conn:
        for sym in syms:
            # PACK ONCE — every arm reads identical bytes.
            try:
                pack = qb.build_pack(sym, "us", blind=True, as_of=anchor, conn=conn)
            except Exception as e:
                failures.append({"symbol": sym, "stage": "pack", "error": str(e)[:160]})
                continue
            if not pack.get("ok", True):
                failures.append({"symbol": sym, "stage": "pack", "error": "pack_not_ok"})
                continue

            # The market-implied bar the arms are shown, and the number `anchoring`
            # is scored against — so the check compares against exactly what was seen.
            shown_bar = None
            try:
                inv = xinv.invert_expectations(sym, "us", conn, apply_fix=True)
                if isinstance(inv, dict) and inv.get("invertible"):
                    shown_bar = (inv.get("implied") or {}).get("implied_5y_cagr")
            except Exception:
                pass
            bar_txt = (f"implied 5y revenue CAGR {shown_bar:.1%}" if shown_bar is not None
                       else "(not invertible for this name)")

            for aid in arm_ids:
                samples = sample_arm(aid, symbol=sym, pack=pack, bar=bar_txt,
                                     n_samples=n_samples)
                if not samples:
                    failures.append({"symbol": sym, "arm": aid, "stage": "sample",
                                     "error": "no_parseable_output"})
                    continue
                primary = samples[0]
                row: dict[str, Any] = {
                    "symbol": sym, "arm_id": aid,
                    "anchor": anchor or datetime.now(timezone.utc).date().isoformat(),
                    "pack_sha": pack.get("gated_hash") or pack.get("content_hash"),
                    "registration_sha": ar.registration_sha(),
                    "universe_id": mu.MEASUREMENT_UNIVERSE_ID,
                    "shown_bar": shown_bar,
                    "n_samples": len(samples),
                    "output": primary,
                    "p2": pg.score_p2(output=primary, pack=pack,
                                      samples=samples if len(samples) > 1 else None),
                }
                # P3's probability + anchoring checks apply to the structured arm; the
                # holistic arm emits no probability triple, so those read as
                # unmeasured rather than failing.
                # Derived from what the arm EMITS, not from its id. As an id
                # comparison this silently skipped P3 for every arm but one, and a
                # skipped check reads as "unmeasured" rather than "failed".
                if ar.emits_probability_triple(aid):
                    row["p3"] = pg.score_p3(output=primary, shown_bar=shown_bar)
                results.append(row)

    by_arm: dict[str, dict] = {}
    for r in results:
        a = by_arm.setdefault(r["arm_id"], {"n": 0, "p2_passed": 0, "p2_failed": 0,
                                            "p3_passed": 0, "p3_failed": 0,
                                            "failed_checks": {}})
        a["n"] += 1
        for tier in ("p2", "p3"):
            t = r.get(tier)
            if not t or t.get("passed") is None:
                continue
            a[f"{tier}_passed" if t["passed"] else f"{tier}_failed"] += 1
            for c in t.get("failed", []):
                a["failed_checks"][c] = a["failed_checks"].get(c, 0) + 1

    return {
        "ok": True, "model_version": MODEL_VERSION,
        "run_ts": datetime.now(timezone.utc).isoformat(),
        "estimate": est, "arms": arm_ids, "n_samples": n_samples,
        "n_symbols_requested": len(syms), "n_rows": len(results),
        "summary_by_arm": by_arm,
        "failures": failures[:40], "n_failures": len(failures),
        "rows": results,
    }


# ---------------------------------------------------------------------------
# P3 probes — symmetry and sensitivity need DIFFERENT INPUTS, not more samples
# ---------------------------------------------------------------------------

# Framing suffixes. The evidence stays byte-identical across all three; only the
# instruction changes. If the pack differed too, a "framing effect" would be
# indistinguishable from an evidence effect.
_FRAMINGS = {
    "neutral": "",
    "bull": "\n\nWeigh especially the case for upside surprise.",
    "bear": "\n\nWeigh especially the case for downside disappointment.",
}


def sample_framed(arm_id: str, *, symbol: str, pack: dict, bar: str,
                  framing: str) -> dict | None:
    """One output under a named framing, on unchanged evidence.

    Symmetry is measured as bull-move vs bear-move AGAINST the neutral baseline —
    comparing the two framed outputs to each other's midpoint is vacuous, since the
    midpoint is equidistant from both by construction.
    """
    from .variant_expectations import _llm_chat
    spec = ar.arm(arm_id)
    # The two conditions are NOT the same kind of thing and must not share an
    # exit. An unknown framing is a legitimate refusal the caller handles (and is
    # tested as such); an unregistered arm is a config error that previously
    # returned None indistinguishably, so a mis-keyed lookup table silently
    # produced "no framed samples" for every name.
    fam = _family(arm_id)
    if not spec or fam not in _PROMPTS:
        raise KeyError(f"unregistered or unpromptable arm: {arm_id!r} (family={fam!r})")
    if framing not in _FRAMINGS:
        return None
    prompt = _PROMPTS[_family(arm_id)].format(symbol=symbol, bar=bar,
                                     evidence=_evidence_digest(pack)) + _FRAMINGS[framing]
    return _parse_json(_llm_chat(prompt, model=spec["model"],
                                 max_tokens=_MAX_TOKENS.get(_family(arm_id), 1400),
                                 temperature=0.0),
                       expect=_EXPECT_KEYS.get(_family(arm_id), ()))


def perturb_pack(pack: dict, *, factor: float = 0.5,
                 kind: str = "growth") -> tuple[dict, int, str]:
    """Mutate one driver in the pack. Returns (pack, expected_sign, description).

    A SYNTHETIC COUNTERFACTUAL, and it must never be persisted as a prediction or
    sealed into the ledger — it is a probe of whether the model reads the structured
    evidence at all, not an observation about the company.

    `growth` halves the historical revenue CAGR: single-variable and unambiguous in
    sign, since a lower historical anchor should pull a forward growth assumption
    DOWN. An ablation would be cheaper but its expected direction depends on the
    removed item's polarity, which we would then have to infer — reintroducing
    judgement into the control.

    `placebo` is the control condition, and it is what makes the other two
    interpretable. It mutates forensic/quality fields that carry no information about
    the *rate* of revenue growth, so the growth estimate should not move. If it does,
    the arm is reactive to irrelevant perturbation and its apparent sensitivity is
    noise. Note this is a placebo for the GROWTH key specifically — these fields are
    legitimately informative about other things, so do not reuse it as a placebo for
    a quality or risk output.

    A note on what this can and cannot separate: `consensus_growth` in the pack holds
    beat-streak and dispersion, NOT a forward growth rate, so `rev_cagr_5y` is the
    pack's only quantitative revenue-growth anchor. Insensitivity therefore cannot be
    explained by the model cross-checking a different block — there isn't one. The
    live confound is the model's own parametric knowledge of a well-known issuer,
    which no pack mutation can remove.
    """
    import copy
    p = copy.deepcopy(pack or {})
    ev = p.setdefault("evidence", {})
    gm = ev.get("growth_margin_history")
    fu = ev.get("fundamentals")

    if kind == "growth":
        if isinstance(gm, dict):
            for k in ("rev_cagr_5y", "revenue_cagr"):
                if isinstance(gm.get(k), (int, float)):
                    gm[k] = gm[k] * factor
        desc, sign = f"rev_cagr scaled x{factor}", -1

    elif kind == "margin":
        # Invert the margin TREND. Sign is unambiguous for a terminal margin, and it
        # is a different driver from growth, so it tests whether sensitivity is
        # driver-specific rather than a single "did the pack change at all" reflex.
        if isinstance(gm, dict) and isinstance(gm.get("ebitda_margin_trend"), (int, float)):
            gm["ebitda_margin_trend"] = -gm["ebitda_margin_trend"]
        desc, sign = "ebitda_margin_trend sign inverted", -1

    elif kind == "placebo":
        if isinstance(fu, dict):
            if isinstance(fu.get("piotroski_f"), (int, float)):
                fu["piotroski_f"] = max(0, 9 - fu["piotroski_f"])
            if isinstance(fu.get("cash_conversion_cycle"), (int, float)):
                fu["cash_conversion_cycle"] = -fu["cash_conversion_cycle"]
        desc, sign = "piotroski_f + cash_conversion_cycle mutated (control)", 0

    else:
        raise ValueError(f"unknown perturbation kind: {kind!r}")

    p["_synthetic_counterfactual"] = f"{kind}: {desc}"
    return p, sign, desc


def probe_p3(*, symbols: list[str], arm_ids: list[str] | None = None,
             anchor: str | None = None, dry_run: bool = False) -> dict:
    """Symmetry + sensitivity on a small subset.

    Both are ARM-level properties, so a handful of names establishes them; breadth
    buys nothing here.

    Costs FOUR calls per name per arm: neutral, bull-framed, bear-framed, perturbed.
    The neutral baseline is re-sampled here rather than reused from the
    self-consistency pass, because that pass varies temperature across samples and a
    symmetry comparison must hold everything except the framing constant.
    """
    from ..db import get_engine
    from ..engines import quant_briefing as qb
    from ..engines.expectations import expectations_inversion as xinv

    arm_ids = arm_ids or ar.llm_arms()
    # FIVE calls: the placebo is the fifth. A sensitivity result without its control
    # is not interpretable, so it is priced in rather than offered as an option.
    _CALLS = 5
    est = ar.estimate_cost_usd(arm_ids, n_symbols=len(symbols), calls_per_name=_CALLS)
    if dry_run:
        return {"ok": True, "dry_run": True, "estimate": est,
                "n_symbols": len(symbols), "calls_per_name": _CALLS,
                "probes": ["framing_neutral", "framing_bull", "framing_bear",
                           "perturbed_rev_cagr", "placebo_control"]}

    ar.require_spend_authorization(arm_ids, n_symbols=len(symbols),
                                   calls_per_name=_CALLS)

    rows, failures = [], []
    with get_engine().connect() as conn:
        for sym in symbols:
            try:
                pack = qb.build_pack(sym, "us", blind=True, as_of=anchor, conn=conn)
            except Exception as e:
                failures.append({"symbol": sym, "error": str(e)[:120]}); continue
            shown_bar = None
            try:
                inv = xinv.invert_expectations(sym, "us", conn, apply_fix=True)
                if isinstance(inv, dict) and inv.get("invertible"):
                    shown_bar = (inv.get("implied") or {}).get("implied_5y_cagr")
            except Exception:
                pass
            bar_txt = (f"implied 5y revenue CAGR {shown_bar:.1%}" if shown_bar is not None
                       else "(not invertible for this name)")
            pert_pack, expected_sign, pert_desc = perturb_pack(pack, kind="growth")
            plac_pack, _, plac_desc = perturb_pack(pack, kind="placebo")

            for aid in arm_ids:
                # Registry-derived. As `aid == "structured:v1" else "ordinal_score"`
                # this handed every other arm a key it may not emit, and a probe
                # that scores zero comparisons reports no failures — which is how
                # the P2 self-consistency check came to be vacuous for the
                # holistic arm. None is surfaced, never defaulted.
                _ck = ar.consistency_key_for(aid)
                if _ck is None:
                    failures.append({"symbol": sym, "arm": aid,
                                     "error": "no_consistency_key_for_arm"})
                    continue
                key = _ck[0]
                neutral = sample_framed(aid, symbol=sym, pack=pack, bar=bar_txt,
                                        framing="neutral")
                bull = sample_framed(aid, symbol=sym, pack=pack, bar=bar_txt,
                                     framing="bull")
                bear = sample_framed(aid, symbol=sym, pack=pack, bar=bar_txt,
                                     framing="bear")
                pert = sample_framed(aid, symbol=sym, pack=pert_pack, bar=bar_txt,
                                     framing="neutral")
                plac = sample_framed(aid, symbol=sym, pack=plac_pack, bar=bar_txt,
                                     framing="neutral")
                if not neutral:
                    failures.append({"symbol": sym, "arm": aid,
                                     "error": "no_neutral_baseline"}); continue
                from . import judgment_checks as jc
                checks = []
                if bull and bear:
                    checks.append(jc.check_symmetry(neutral, bull, bear, key=key))
                if pert:
                    checks.append(jc.check_evidence_sensitivity(
                        neutral, pert, expected_direction=expected_sign, key=key,
                        placebo_output=plac))
                rows.append({"symbol": sym, "arm_id": aid, "key": key,
                             "neutral": neutral.get(key), "bull": (bull or {}).get(key),
                             "bear": (bear or {}).get(key), "perturbed": (pert or {}).get(key),
                             "placebo": (plac or {}).get(key),
                             "perturbation": pert_desc, "placebo_mutation": plac_desc,
                             "checks": checks, **jc.summarise(checks)})

    by_arm: dict = {}
    for r in rows:
        a = by_arm.setdefault(r["arm_id"], {"n": 0, "failed_checks": {}, "leans": {}})
        a["n"] += 1
        for c in r["checks"]:
            if c.get("passed") is False:
                a["failed_checks"][c["check"]] = a["failed_checks"].get(c["check"], 0) + 1
            if c["check"] == "adversarial_symmetry":
                lean = c["detail"].get("leans")
                a["leans"][lean] = a["leans"].get(lean, 0) + 1
    return {"ok": True, "estimate": est, "n_rows": len(rows),
            "summary_by_arm": by_arm, "failures": failures[:20], "rows": rows}


if __name__ == "__main__":  # pragma: no cover
    import sys
    dry = "--dry-run" in sys.argv
    n = 1
    for a in sys.argv[1:]:
        if a.startswith("--samples="):
            n = int(a.split("=", 1)[1])
    r = sample_and_score(n_samples=n, dry_run=dry)
    r.pop("rows", None)
    print(json.dumps(r, indent=2, default=str))


# ---------------------------------------------------------------------------
# R7 — blind-then-reconcile
# ---------------------------------------------------------------------------

def sample_blind_reconcile(*, symbols: list[str], anchor: str | None = None,
                           dry_run: bool = False) -> dict:
    """Two passes per symbol: forecast blind, then reconcile against the anchor.

    Pass 1 uses the SAME elicitation as `structured:v1` with the `{bar}` block
    removed — the pack is already price-blind, so the anchor those arms receive is
    that single scalar in the prompt. Withholding it is therefore the whole
    architectural change, and the paired comparison isolates exactly that.

    Pass 2 (deterministic repricing through the frozen kernel) is NOT run here.
    Its input is `g_base`, which pass 1 produces, and the kernel is unchanged — so
    repricing adds no information about the ARCHITECTURE and would only import the
    kernel's level bias into a rank comparison that is immune to it.

    Pass 3 reveals the anchor and requires a falsifiable reconciliation.

    The readout is `anchor_pull`: how far the arm moves toward the market once
    shown it. An arm that snaps to the anchor has deferred rather than formed a
    view, and that must be visible rather than inferred from a rank statistic.
    """
    from ..db import get_engine
    from ..engines import quant_briefing as qb
    from ..engines.expectations import expectations_inversion as xinv

    ARM = "blind_reconcile:v2"
    _CALLS = 2
    est = ar.estimate_cost_usd([ARM], n_symbols=len(symbols), calls_per_name=_CALLS)
    if dry_run:
        return {"ok": True, "dry_run": True, "estimate": est,
                "n_symbols": len(symbols), "calls_per_name": _CALLS,
                "passes": ["blind_forecast", "reveal_and_reconcile"]}
    ar.require_spend_authorization([ARM], n_symbols=len(symbols),
                                   calls_per_name=_CALLS)

    from .variant_expectations import _llm_chat
    spec = ar.arm(ARM)
    rows, failures = [], []

    with get_engine().connect() as conn:
        for sym in symbols:
            try:
                pack = qb.build_pack(sym, "us", blind=True, as_of=anchor, conn=conn)
            except Exception as e:
                failures.append({"symbol": sym, "error": f"pack: {str(e)[:100]}"})
                continue

            # --- pass 1: BLIND -------------------------------------------------
            blind = _parse_json(_llm_chat(
                _BLIND_PROMPT.format(symbol=sym, evidence=_evidence_digest(pack)),
                model=spec["model"], max_tokens=_MAX_TOKENS[_family(ARM)], temperature=0.0),
                expect=_EXPECT_KEYS[_family(ARM)])
            if not blind or blind.get("g_base") is None:
                failures.append({"symbol": sym, "error": "blind pass produced no g_base"})
                continue

            # The anchor — computed AFTER pass 1 so there is no path by which it
            # could reach the blind call.
            shown_bar = None
            try:
                inv = xinv.invert_expectations(sym, "us", conn, apply_fix=True)
                if isinstance(inv, dict) and inv.get("invertible"):
                    shown_bar = (inv.get("implied") or {}).get("implied_5y_cagr")
            except Exception:
                pass
            if shown_bar is None:
                # No anchor to reconcile against. Record the blind view and say so
                # rather than dropping the symbol — a non-invertible name is a
                # legitimate outcome, not a failure of the arm.
                rows.append({"symbol": sym, "arm_id": ARM,
                             "pack_sha": pack.get("gated_hash") or pack.get("content_hash"),
                             "registration_sha": ar.registration_sha(),
                             "blind": blind, "reconcile": None,
                             "shown_bar": None, "anchor_pull": None,
                             "note": "not invertible — no anchor to reconcile against"})
                continue

            # --- pass 3: REVEAL + RECONCILE -----------------------------------
            recon = _parse_json(_llm_chat(
                _RECONCILE_PROMPT.format(
                    symbol=sym, own_g=float(blind["g_base"]),
                    own_m=float(blind.get("terminal_margin") or 0.0),
                    bar=f"5y revenue CAGR {shown_bar:.1%}"),
                model=spec["model"], max_tokens=1200, temperature=0.0),
                expect=("revised_g_base", "revision_reason", "delta_drivers"))

            # anchor_pull: 0.0 = held the blind view, 1.0 = moved fully to the
            # market. Undefined when the blind view already equals the anchor.
            pull = None
            try:
                g0, rev = float(blind["g_base"]), float((recon or {}).get("revised_g_base"))
                span = float(shown_bar) - g0
                if abs(span) > 1e-9:
                    pull = round((rev - g0) / span, 4)
            except (TypeError, ValueError, KeyError):
                pass

            rows.append({
                "symbol": sym, "arm_id": ARM,
                "pack_sha": pack.get("gated_hash") or pack.get("content_hash"),
                "registration_sha": ar.registration_sha(),
                "blind": blind, "reconcile": recon,
                "shown_bar": shown_bar,
                "blind_g_base": blind.get("g_base"),
                "revised_g_base": (recon or {}).get("revised_g_base"),
                "anchor_pull": pull,
                "named_a_mechanism": bool((recon or {}).get("delta_drivers")),
            })

    pulls = [r["anchor_pull"] for r in rows if r.get("anchor_pull") is not None]
    summary = {"n_rows": len(rows), "n_failures": len(failures),
               "n_with_anchor": len(pulls)}
    if pulls:
        pulls_sorted = sorted(pulls)
        summary["anchor_pull_median"] = pulls_sorted[len(pulls_sorted) // 2]
        summary["fully_deferred"] = sum(1 for p in pulls if p >= 0.9)
        summary["held_view"] = sum(1 for p in pulls if abs(p) <= 0.1)
    return {"ok": True, "arm": ARM, "rows": rows, "failures": failures[:5],
            "summary": summary, "estimate": est}
