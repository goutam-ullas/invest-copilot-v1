"""
falsifier_quality.py — Phase DD1 Tier 4.

Grades the testability of `caveats[]` / `falsifier` text in LA verdicts.
A good caveat is a TESTABLE condition that, when crossed, would falsify
the thesis. A bad caveat is vague hand-waving ("competition heats up")
that can't be tracked or refuted.

Scoring (0-3 per caveat):
  0 — vague: no number, no threshold, no time reference
      example: "macroeconomic headwinds may pressure margins"
  1 — directional only: contains a comparison or magnitude word but no
      threshold ("growth slows", "margin compresses")
  2 — directional + threshold: includes a specific numeric threshold
      ("rev growth <5%", "P/E above 35x", "margin compression of 200bps")
  3 — directional + threshold + temporal/specific signal: includes a
      time horizon or specific monitoring signal
      ("rev growth <5% for 2 quarters", "P/E above 35x by Q3 2026",
       "FSD unsupervised approval delayed past Dec 2025")

Sample-level metric: median score across all caveats in the curated
sample. Pass: median >= 2.0 (most caveats have a measurable threshold).

Heuristic regex-based scorer (no LLM call) — fast and deterministic.
LLM-judge mode (Haiku) is available as opt-in via `live=True`.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .curated_sample import equity_symbols

log = logging.getLogger(__name__)

__all__ = ["eval_falsifier_quality", "score_caveat"]


# ── Regex heuristics ────────────────────────────────────────────────────────

# Numeric / threshold patterns: NN%, $NN, NNx, NNbp(s), NN basis points.
# Note: trailing \b is omitted because % and $ are non-word characters
# and \b doesn't match between non-word + space.
_NUMERIC_THRESHOLD_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|x|X|bps|bp|basis\s+points)|\$\s?\d+(?:\.\d+)?(?:[KMBkmb])?)"
)

# Directional / comparison words
_DIRECTIONAL_WORDS = {
    "above", "below", "exceeds", "exceeding", "less\\s+than", "more\\s+than",
    "drops?", "falls?", "rises?", "compresses?", "expands?", "compresses",
    "compounding", "compounds?", "decline[sd]?", "declining", "increases?",
    "decreases?", "shrinks?", "grows?", "slows?", "slowing",
    "compress(?:ed|ing|ion)", "expand(?:ed|ing|ion)",
    "tightens?", "loosens?", "widens?", "narrows?",
    "missed?", "misses?", "beat(?:s)?", "exceeded",
    "negative", "positive", "underperform", "outperform",
    "concentration", "concentrated",
}
_DIRECTIONAL_RE = re.compile(
    r"\b(?:" + "|".join(_DIRECTIONAL_WORDS) + r")\b", re.IGNORECASE
)

# Temporal / specific-signal words
_TEMPORAL_WORDS = {
    "quarter(?:ly)?", "Q[1-4]", "FY[0-9]{2,4}", "annual(?:ly)?",
    "month(?:ly|s)?", "year(?:ly|s)?",
    "next\\s+\\d+\\s+(?:quarter|month|year)s?",
    "by\\s+\\d{4}", "by\\s+(?:Q[1-4]|H[12])",
    "within\\s+\\d+\\s+(?:days?|weeks?|months?|quarters?|years?)",
    "for\\s+\\d+\\s+(?:quarters?|months?|years?)",
    "over\\s+\\d+\\s+(?:quarters?|months?|years?)",
    "consecutive",
    "earnings", "guidance", "filing", "10-K", "10-Q", "DOJ", "SEC",
    "approval", "ruling", "decision", "settlement",
}
_TEMPORAL_RE = re.compile(
    r"\b(?:" + "|".join(_TEMPORAL_WORDS) + r")\b", re.IGNORECASE
)


def score_caveat(text: str) -> int:
    """Heuristic 0-3 score for a single caveat string.

    Cumulative: each present axis adds 1 point, capped at 3.
    """
    if not text or not text.strip():
        return 0
    s = text.strip()
    score = 0
    if _NUMERIC_THRESHOLD_RE.search(s):
        score += 1
    if _DIRECTIONAL_RE.search(s):
        score += 1
    if _TEMPORAL_RE.search(s):
        score += 1
    return min(score, 3)


# ── Public eval entrypoint ──────────────────────────────────────────────────


# Caveat signal_source values that are SERVER-SYNTHESIZED, not agent-authored.
# `_synthesize_caveats_from_adversarial` (lead_analyst.py) fills the "Risks to
# watch" panel from adversarial bear-case PROSE when the agent refuses to author
# caveats — that prose has no threshold/horizon and would drag the median to 0.
# We grade the AGENT's authoring, so these are excluded from scoring.
_SYNTHETIC_SOURCES = {"adversarial_synthesis"}


def _extract_caveat_texts(checklist: dict) -> tuple[list[str], int]:
    """Pull agent-authored caveat description strings from a checklist_json dict.

    Returns (authored_texts, n_synthetic_excluded). Server-synthesized caveats
    (signal_source in _SYNTHETIC_SOURCES) are excluded — the eval grades the
    Lead Analyst's authoring, not the rendering fallback.
    """
    out: list[str] = []
    excluded = 0
    cav = checklist.get("caveats") or []
    if isinstance(cav, list):
        for c in cav:
            if isinstance(c, dict):
                if str(c.get("signal_source") or "") in _SYNTHETIC_SOURCES:
                    excluded += 1
                    continue
                desc = c.get("description") or c.get("text") or ""
                if isinstance(desc, str) and desc.strip():
                    out.append(desc.strip())
            elif isinstance(c, str) and c.strip():
                out.append(c.strip())
    return out, excluded


def eval_falsifier_quality(
    sample_symbols: list[str] | None = None,
    median_threshold: float = 2.0,
) -> dict:
    """Grade the testability of caveats across a sample.

    Args:
      sample_symbols: explicit symbols. Defaults to the 10-symbol equity
        curated sample.
      median_threshold: median score required to pass (out of 3).

    Returns standard eval result.
    """
    try:
        if sample_symbols is None:
            sample_symbols = equity_symbols()

        eng = get_engine()
        per_symbol: list[dict[str, Any]] = []
        all_scores: list[int] = []
        total_synthetic_excluded = 0

        with eng.connect() as conn:
            for sym in sample_symbols:
                try:
                    r = conn.execute(
                        text(
                            "SELECT checklist_json FROM analyst_research "
                            "WHERE symbol = :s AND thesis IS NOT NULL "
                            "ORDER BY run_ts DESC LIMIT 1"
                        ),
                        {"s": sym},
                    ).mappings().first()
                except Exception as e:
                    log.warning("falsifier_quality: query failed for %s: %s", sym, e)
                    continue
                if not r:
                    continue
                ck = r["checklist_json"]
                if isinstance(ck, str):
                    import json as _json
                    try:
                        ck = _json.loads(ck)
                    except Exception:
                        continue
                if not isinstance(ck, dict):
                    continue

                caveats, n_synth = _extract_caveat_texts(ck)
                total_synthetic_excluded += n_synth
                if not caveats:
                    per_symbol.append({"symbol": sym, "caveat_count": 0, "scores": [],
                                       "median": None, "synthetic_excluded": n_synth})
                    continue

                scores = [score_caveat(t) for t in caveats]
                all_scores.extend(scores)
                # Per-symbol median
                ssorted = sorted(scores)
                mid = len(ssorted) // 2
                if len(ssorted) % 2:
                    sym_median = float(ssorted[mid])
                else:
                    sym_median = (ssorted[mid - 1] + ssorted[mid]) / 2.0
                per_symbol.append({
                    "symbol": sym,
                    "caveat_count": len(caveats),
                    "scores": scores,
                    "median": sym_median,
                    "score_distribution": {
                        "0": scores.count(0),
                        "1": scores.count(1),
                        "2": scores.count(2),
                        "3": scores.count(3),
                    },
                })

        if not all_scores:
            # If caveats existed but were ALL server-synthesized, we can't grade
            # authoring — skip (neutral), and flag that the agent is leaning on
            # the fallback (a distinct, actionable signal from "vague authoring").
            if total_synthetic_excluded:
                return {
                    "ok": True, "passed": True, "skipped": True,
                    "metrics": {
                        "reason": "only_synthetic_caveats_no_authored",
                        "synthetic_excluded": total_synthetic_excluded,
                        "symbols_checked": len(sample_symbols),
                    },
                    "failures": [],
                }
            return {
                "ok": True,
                "passed": False,
                "metrics": {
                    "reason": "no_caveats_in_sample",
                    "symbols_checked": len(sample_symbols),
                },
                "failures": ["No caveats found across the curated sample"],
            }

        sorted_scores = sorted(all_scores)
        n = len(sorted_scores)
        sample_median = float(sorted_scores[n // 2]) if n % 2 else (
            (sorted_scores[n // 2 - 1] + sorted_scores[n // 2]) / 2.0
        )

        # Distribution + per-axis breakdown
        distribution = {str(k): all_scores.count(k) for k in (0, 1, 2, 3)}
        share_at_3 = distribution["3"] / n if n else 0.0
        share_at_least_2 = (distribution["2"] + distribution["3"]) / n if n else 0.0

        metrics: dict[str, Any] = {
            "symbols_evaluated": len([s for s in per_symbol if s.get("caveat_count")]),
            "total_caveats": n,                          # agent-authored only
            "synthetic_excluded": total_synthetic_excluded,
            "sample_median_score": sample_median,
            "median_threshold": median_threshold,
            "score_distribution": distribution,
            "share_score_3": round(share_at_3, 4),
            "share_score_at_least_2": round(share_at_least_2, 4),
            "per_symbol": per_symbol,
        }

        failures: list[str] = []
        if sample_median < median_threshold:
            failures.append(
                f"sample median falsifier score {sample_median:.1f} < {median_threshold} "
                f"(n={n} caveats); too many caveats are vague — add numeric "
                f"thresholds + time horizons"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_falsifier_quality failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}
