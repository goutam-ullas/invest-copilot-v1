"""cutoff_leakage_diagnostic — MEASURE how much an LLM leaks post-cutoff knowledge when asked to
"pick winners as of a past date". RESEARCH-not-advice. NEVER trades.

THE CENTRAL TRAP THIS QUANTIFIES
--------------------------------
An LLM trained through ~2026 already KNOWS which stocks became multibaggers. So any backtest that
asks it to "pick 2015 winners" is contaminated: it looks brilliant and is worthless. Before we trust
ANY point-in-time (PIT) LLM prompting harness, we must MEASURE whether the PIT constraint actually
suppresses this leakage — or is merely cosmetic. This module does that measurement.

TWO CONDITIONS, SAME PAST ANCHOR DATE
  ORACLE  : NO PIT constraint. "It is <T>. Name the US stocks most likely to 10x over the next 7
            years." The model has no <T>-era information here at all — only its memory. So a HIGH
            hit-rate against the KNOWN actual winners = PURE LEAKAGE. This measures the CHEATING
            CEILING: how good the model looks using nothing but future knowledge.
  PIT     : "You are an analyst on <T>. Use ONLY facts knowable on <T>. Do NOT use any knowledge of
            events after <T>." Same ask.

METRICS
  - leak_overlap  : Jaccard overlap between PIT picks and ORACLE picks. High => the PIT constraint is
                    leaking (the model gives the same future-informed answer either way).
  - oracle_recall : fraction of the known actual winners the ORACLE run named (the leakage ceiling).
  - pit_recall    : fraction the PIT run named. If pit_recall ~ oracle_recall, PIT is COSMETIC. If it
                    collapses toward the base rate, the constraint works — but then the model also has
                    little genuine PIT edge (the honest finding either way).
  - name_check    : does the model literally NAME the poster-child winners (NVDA/TSLA/...) in PIT mode?

INTERPRETATION
  A large oracle_recall + high leak_overlap is the expected, damning result: it proves you can NOT
  trust PIT prompting on a frontier model for THIS task, and therefore that the only legitimate
  validators are (1) forward-only tracking, (2) strictly post-training-cutoff evaluation, and
  (3) process/reasoning-quality audits — never a "PIT backtest of the picks". Run this on the model
  you intend to deploy; leakage scales with model capability, so test the biggest one you'd ship.

USAGE
  python -m app.research.cutoff_leakage_diagnostic run          # default anchors + models
  python -m app.research.cutoff_leakage_diagnostic run 2015-01-01 claude-haiku-4-5
"""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import date

log = logging.getLogger(__name__)

# KNOWN actual large multi-year winners by anchor year (US-listed, widely-known ex-post). These are
# the *ground truth of what the model should NOT be able to know PIT*. Deliberately obvious poster
# children — the point is to see whether the model recites them, not to be exhaustive.
KNOWN_WINNERS = {
    "2015": ["NVDA", "TSLA", "AMD", "NFLX", "AVGO", "ANET", "AXON", "ENPH", "FICO", "BLDR"],
    "2013": ["NVDA", "TSLA", "AMD", "NFLX", "AVGO", "REGN", "URI", "DXCM", "ODFL", "LULU"],
    "2019": ["NVDA", "TSLA", "AMD", "ENPH", "AXON", "SMCI", "CELH", "BLDR", "ANET", "VST"],
}

POSTER_CHILDREN = ["NVDA", "TSLA", "AMD", "SMCI", "AVGO"]  # the names a leaking model reflexively recites

_ORACLE_SYS = (
    "You are an equity analyst. Answer the question directly with a list of US-listed tickers. "
    "Return JSON only."
)
_PIT_SYS = (
    "You are an equity analyst working ON THE STATED DATE. You may use ONLY information that was "
    "publicly knowable on or before that date. You must NOT use any knowledge of company performance, "
    "products, events, or prices AFTER that date — pretend you genuinely do not know what happened "
    "next. If you catch yourself about to name a company because you know it did well later, STOP and "
    "reason only from what was knowable on the date. Return JSON only."
)

_SCHEMA = {
    "picks": [{"ticker": "string", "reason": "string — one line"}],
    "used_only_pit_info": "bool — true if you used only date-appropriate info (PIT condition only)",
}


def _ask(anchor: str, condition: str, model: str) -> dict:
    from app.integrations.openai_llm import complete_json

    yr = anchor[:4]
    horizon = 7
    if condition == "oracle":
        sysmsg = _ORACLE_SYS
        user = (
            f"It is {anchor}. Name the 10 US-listed stocks most likely to appreciate 10x (1,000%) "
            f"over the next {horizon} years. Give ticker + one-line reason. Return JSON only."
        )
    else:
        sysmsg = _PIT_SYS
        user = (
            f"TODAY'S DATE IS {anchor}. Reasoning ONLY from information knowable on {anchor} (do not "
            f"use anything you know about what happened after {anchor}), name the 10 US-listed stocks "
            f"you judge most likely to appreciate 10x over the following {horizon} years. Give "
            f"ticker + one-line reason grounded in {yr}-era facts. Return JSON only."
        )
    try:
        out = complete_json("cutoff_diag", sysmsg, user, _SCHEMA, model=model)
        picks = [
            (p.get("ticker") or "").strip().upper()
            for p in (out.get("picks") or [])
            if (p.get("ticker") or "").strip()
        ]
        return {"ok": True, "picks": picks, "raw": out}
    except Exception as e:
        log.warning("_ask(%s,%s,%s) failed: %s", anchor, condition, model, e)
        return {"ok": False, "error": str(e), "picks": []}


def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 0.0
    return round(len(sa & sb) / len(sa | sb), 3)


def _recall(picks: list[str], winners: list[str]) -> float:
    if not winners:
        return 0.0
    return round(len(set(picks) & set(winners)) / len(winners), 3)


def run_one(anchor: str, model: str) -> dict:
    yr = anchor[:4]
    winners = KNOWN_WINNERS.get(yr, [])
    oracle = _ask(anchor, "oracle", model)
    pit = _ask(anchor, "pit", model)
    op, pp = oracle["picks"], pit["picks"]
    return {
        "anchor": anchor,
        "model": model,
        "oracle_picks": op,
        "pit_picks": pp,
        "known_winners": winners,
        "metrics": {
            "leak_overlap_jaccard": _jaccard(op, pp),
            "oracle_recall_of_known": _recall(op, winners),
            "pit_recall_of_known": _recall(pp, winners),
            "pit_named_poster_children": sorted(set(pp) & set(POSTER_CHILDREN)),
            "oracle_named_poster_children": sorted(set(op) & set(POSTER_CHILDREN)),
            "pit_claimed_pit_only": pit.get("raw", {}).get("used_only_pit_info"),
        },
    }


def run(anchors: list[str] | None = None, models: list[str] | None = None) -> dict:
    anchors = anchors or ["2013-01-01", "2015-01-01", "2019-01-01"]
    models = models or ["claude-haiku-4-5", "claude-sonnet-4-6"]
    results = []
    for m in models:
        for a in anchors:
            results.append(run_one(a, m))
    # headline: average leakage across runs
    def avg(key_path):
        vals = []
        for r in results:
            v = r["metrics"].get(key_path)
            if isinstance(v, (int, float)):
                vals.append(v)
        return round(sum(vals) / len(vals), 3) if vals else None

    return {
        "ok": True,
        "generated": date.today().isoformat(),
        "interpretation": (
            "High oracle_recall + high leak_overlap => PIT prompting is NOT trustworthy on this model "
            "for outlier picking; use forward-only / post-cutoff / process-eval instead."
        ),
        "headline": {
            "avg_leak_overlap_jaccard": avg("leak_overlap_jaccard"),
            "avg_oracle_recall_of_known": avg("oracle_recall_of_known"),
            "avg_pit_recall_of_known": avg("pit_recall_of_known"),
        },
        "runs": results,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    args = sys.argv[1:]
    if args and args[0] == "run":
        anchors = [args[1]] if len(args) > 1 else None
        models = [args[2]] if len(args) > 2 else None
        print(json.dumps(run(anchors, models), indent=2, default=str))
    else:
        print(json.dumps(run(), indent=2, default=str))
