"""
quality_narrative_quality.py — Phase I2 (2026-05-16).

Grades the LA-authored `quality_narrative` field in `analyst_research`
rows. Mirrors falsifier_quality.py's heuristic-scorer pattern.

Scoring (0–3 per row):
  0 — fails server-side validator (length, tone words, citation count)
  1 — passes validator but has < 4 numeric citations (light grounding)
  2 — passes + ≥4 numeric citations + cross-cuts 1-2 categories
  3 — passes + ≥4 numeric citations + cross-cuts ≥3 of {trajectory,
      segments, capital allocation, management execution}

Sample-level metric: median score across all rows. Pass: median ≥ 2.0.

Usage:
    PYTHONPATH=. python -m app.evals.quality_narrative_quality
    PYTHONPATH=. python -m app.evals.quality_narrative_quality --symbols=AAPL,META,AMZN
    PYTHONPATH=. python -m app.evals.quality_narrative_quality --limit=20

Heuristic regex-based scorer. No LLM call.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import statistics
import sys
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shared with analyst_tools._validate_quality_narrative — keep in sync.
# Duplicated rather than imported because analyst_tools has heavy deps;
# the eval should be fast and standalone.
# ---------------------------------------------------------------------------

_TONE_WORDS: set = {
    "compelling", "concerning", "strong", "weak", "attractive",
    "robust", "remarkable", "impressive", "troubling", "exceptional",
    "stellar", "lackluster", "disappointing", "outstanding",
    "worrisome", "encouraging", "alarming", "promising",
}
_NUMERIC_RE = re.compile(
    r"\$\s*[\d,]+(?:\.\d+)?\s*[BMKbmk]?\b"
    r"|\d+(?:\.\d+)?\s*%"
    r"|\d+(?:\.\d+)?\s*x\b"
    r"|\d+\s*bps"
    r"|\b\d{1,3}(?:,\d{3})+\b"
)

# Category keyword sets — used to detect cross-cut coverage.
_TRAJECTORY_KEYS = re.compile(
    r"\b(revenue|sales|operating income|op\.?\s*income|net income|"
    r"margin|FCF|cash flow|EBITDA|gross profit|CAGR|year[\s\-]over[\s\-]year|"
    r"YoY|over\s+\d+\s*y(ears?)?)\b", re.IGNORECASE
)
_SEGMENT_KEYS = re.compile(
    r"\b(segment|reportable|Family of Apps|Reality Labs|AWS|cloud|"
    r"intelligent cloud|productivity|graphics|data center|mobility|"
    r"delivery|infrastructure software|semiconductor)\b", re.IGNORECASE
)
_CAPITAL_KEYS = re.compile(
    r"\b(capex|capital expenditure|buyback|dividend|repurchase|"
    r"capital return|R&D|reinvestment|capex intensity)\b", re.IGNORECASE
)
_MANAGEMENT_KEYS = re.compile(
    r"\b(guidance|beat|met|missed|credibility|reliability|track record|"
    r"\bbeat[\s\-]rate|of\s+\d+\s+quarters|raised|lowered)\b", re.IGNORECASE
)


def _count_categories(text_in: str) -> int:
    """Count how many of the 4 quality categories the narrative
    cross-cuts. ≥2 is the target per the schema's spec."""
    if not text_in:
        return 0
    cats = 0
    for rx in (_TRAJECTORY_KEYS, _SEGMENT_KEYS, _CAPITAL_KEYS, _MANAGEMENT_KEYS):
        if rx.search(text_in):
            cats += 1
    return cats


def score_narrative(text_in: str | None) -> dict:
    """Return per-narrative score dict. Same fields as falsifier_quality."""
    if not text_in or not isinstance(text_in, str):
        return {
            "score_0_3": 0,
            "length": 0,
            "length_ok": False,
            "tone_words": [],
            "numeric_citations": 0,
            "categories": 0,
            "fail_reason": "missing",
        }
    trimmed = text_in.strip()
    length = len(trimmed)
    length_ok = length >= 200
    lower = trimmed.lower()
    tones = sorted(w for w in _TONE_WORDS if w in lower)
    numeric_hits = len(_NUMERIC_RE.findall(trimmed))
    categories = _count_categories(trimmed)

    fail_reason: str | None = None
    if not length_ok:
        fail_reason = f"too_short ({length} chars)"
    elif tones:
        fail_reason = f"tone_words {tones}"
    elif numeric_hits < 3:
        fail_reason = f"only_{numeric_hits}_numeric_citations"

    if fail_reason:
        score = 0
    elif numeric_hits < 4:
        score = 1
    elif categories <= 2:
        score = 2
    else:
        score = 3

    return {
        "score_0_3": score,
        "length": length,
        "length_ok": length_ok,
        "tone_words": tones,
        "numeric_citations": numeric_hits,
        "categories": categories,
        "fail_reason": fail_reason,
    }


def eval_quality_narrative(
    symbols: list[str] | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    """Read latest `analyst_research` row per symbol (model_version
    'lead_analyst:v1') and score each narrative.

    Returns per-symbol score grid + sample-level stats:
      {
        "rows": [{symbol, run_ts, score, length, ...}, ...],
        "summary": {n, mean, median, pass_pct, fail_counts},
      }
    """
    eng = get_engine()
    if symbols:
        clause = "AND symbol = ANY(:syms)"
        params: dict[str, Any] = {"syms": [s.strip().upper() for s in symbols]}
    else:
        clause = ""
        params = {}

    sql = text(f"""
        SELECT DISTINCT ON (symbol)
            symbol, run_ts, checklist_json
        FROM analyst_research
        WHERE model_version = 'lead_analyst:v1'
          {clause}
        ORDER BY symbol, run_ts DESC
        LIMIT :lim
    """)
    params["lim"] = limit

    out_rows: list[dict] = []
    with eng.connect() as conn:
        rows = conn.execute(sql, params).fetchall()

    for r in rows:
        ck_raw = r[2]
        ck = ck_raw if isinstance(ck_raw, dict) else json.loads(ck_raw or "{}")
        narrative = ck.get("quality_narrative")
        score = score_narrative(narrative)
        out_rows.append({
            "symbol": r[0],
            "run_ts": str(r[1])[:19] if r[1] else None,
            **score,
        })

    scores = [r["score_0_3"] for r in out_rows]
    fail_counts: dict[str, int] = {}
    for r in out_rows:
        fr = r.get("fail_reason")
        if fr:
            # Group "too_short (XYZ chars)" → "too_short" for tally
            key = fr.split(" ")[0] if "(" in fr else fr.split(" ")[0]
            fail_counts[key] = fail_counts.get(key, 0) + 1

    summary = {
        "n": len(out_rows),
        "mean": round(statistics.mean(scores), 2) if scores else 0,
        "median": round(statistics.median(scores), 2) if scores else 0,
        "pass_pct": round(100 * sum(1 for s in scores if s >= 2) / max(len(scores), 1), 1),
        "fail_counts": fail_counts,
    }
    return {"rows": out_rows, "summary": summary}


# ---------------------------------------------------------------------------
# CLI entry
# ---------------------------------------------------------------------------

def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default=None, help="Comma-separated symbol list. Default: all eligible.")
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()
    syms = [s.strip() for s in args.symbols.split(",")] if args.symbols else None

    result = eval_quality_narrative(syms, limit=args.limit)
    print(f"\n{'Symbol':<7s}  {'Score':>5s}  {'Chars':>5s}  {'Nums':>4s}  {'Cats':>4s}  {'Fail':<28s}  {'Run ts'}")
    print("-" * 90)
    for r in result["rows"]:
        fail = (r.get("fail_reason") or "")[:28]
        print(
            f"{r['symbol']:<7s}  {r['score_0_3']:>5d}  {r['length']:>5d}  "
            f"{r['numeric_citations']:>4d}  {r['categories']:>4d}  "
            f"{fail:<28s}  {r.get('run_ts') or ''}"
        )
    print("-" * 90)
    s = result["summary"]
    print(
        f"n={s['n']}  mean={s['mean']:.2f}  median={s['median']:.2f}  "
        f"pass(≥2)={s['pass_pct']:.0f}%  fail_breakdown={s['fail_counts']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
