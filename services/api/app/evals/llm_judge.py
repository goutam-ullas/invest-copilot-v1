# app/evals/llm_judge.py
"""Phase 7.12c — LLM-as-judge for qualitative scoring of Dawo analyst outputs.

Grades four qualitative dimensions that heuristics can't capture:
  - catalyst_specificity: is "FSD Unsupervised Q4 2026" vs "regulatory risks"
  - variant_perception_depth: specific non-consensus insight vs echo
  - thesis_catalyst_chain: thesis links scenarios to blended prices
  - archetype_fit: modeling_frame.business_model matches the symbol's
    archetype (golden symbols only)

Judge model: Claude Sonnet (not Opus). Grading catalyst specificity doesn't
need Opus reasoning — Sonnet is ~5x cheaper and scores correlate tightly.
Budget: ~$0.02/symbol × 30 symbols/nightly sample ≈ $0.60/night.

Persistence: every judge call writes a row to `llm_judge_scores` keyed on
(symbol, region, run_ts, judge_model) so re-runs don't re-charge.

Invocation:
  from app.evals.llm_judge import judge_verdict
  result = judge_verdict(symbol, region, checklist_json, run_ts,
                         model_version, persist=True)
  # {"catalyst_specificity": 2, "variant_perception_depth": 3, ...}
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..integrations.openai_llm import complete_json, LLMError

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Judge model is pinned to Sonnet regardless of ADVISOR_MODEL. The judge must
# NOT accidentally route to Opus pricing. Override via env for experiments.
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "claude-sonnet-4-6")


def _call_claude(system: str, user: str, schema_hint: dict[str, Any], model: str) -> dict[str, Any]:
    """Compatibility shim for existing tests; resolves through llm_judge config."""
    return complete_json("llm_judge", system, user, schema_hint, model=model)

_GOLDEN_PATH = Path(__file__).parent.parent.parent / "tests" / "golden" / "dawo_golden_symbols.json"

_SCHEMA_HINT: dict[str, Any] = {
    "catalyst_specificity": (
        "int 0-3. 0=generic ('regulatory risks', 'competition'); "
        "1=named category ('oil price', 'FSD'); "
        "2=named + direction ('FSD Unsupervised 2026 attach rate'); "
        "3=named + direction + magnitude ('FSD Unsupervised Q4 2026, "
        "~$5/share lift at 20% attach by mid-2027')."
    ),
    "variant_perception_depth": (
        "int 0-3. 0=echoes consensus or absent; "
        "1=generic non-consensus claim without mechanism; "
        "2=specific non-consensus insight citing 1 scenario catalyst by name; "
        "3=specific non-consensus insight tied to ≥2 scenario catalysts by name."
    ),
    "thesis_catalyst_chain": (
        "int 0-3. 0=thesis cites no scenarios or catalysts; "
        "1=thesis mentions scenarios but not named catalysts; "
        "2=thesis chains one named catalyst to a scenario price; "
        "3=thesis explicitly chains bull+base+bear catalysts to blended prices."
    ),
    "archetype_fit": (
        "int 0-3, or null when not a golden symbol. 0=business_model contradicts "
        "the archetype; 1=neutral/partial; 2=fits the archetype; 3=exemplary match "
        "with the archetype's typical_method_limits also named."
    ),
    "rationale": (
        "string, ≤400 chars. Brief judge reasoning. "
        "Cite specific excerpts from catalysts/thesis/variant_perception."
    ),
}

_SYSTEM_PROMPT = (
    "You are a strict equity-research quality judge. You grade a Dawo "
    "analyst's Phase 7.5+ output for catalyst specificity, variant perception "
    "depth, thesis-catalyst chaining, and archetype fit. Score each "
    "dimension 0-3 using the integer rubric exactly as defined in the "
    "schema hint. Do not reward vague language. Do not penalize brevity "
    "if specific. When in doubt, score lower.\n\n"
    "Return integer scores + ≤400-char rationale via the json_result tool."
)


# ---------------------------------------------------------------------------
# Golden-symbol archetype lookup (cached once per process)
# ---------------------------------------------------------------------------

_GOLDEN_CACHE: dict[str, dict] | None = None


def _load_golden() -> dict[str, dict]:
    global _GOLDEN_CACHE
    if _GOLDEN_CACHE is not None:
        return _GOLDEN_CACHE
    try:
        data = json.loads(_GOLDEN_PATH.read_text())
        out = {s["symbol"]: s for s in data.get("symbols", [])}
        _GOLDEN_CACHE = out
    except Exception as e:
        log.warning("llm_judge: failed to load golden fixture: %s", e)
        _GOLDEN_CACHE = {}
    return _GOLDEN_CACHE


def _archetype_for(symbol: str) -> str | None:
    g = _load_golden().get(symbol.upper())
    return (g or {}).get("archetype")


# ---------------------------------------------------------------------------
# Input projection — keep the judge's view SMALL to contain cost + hallucination
# ---------------------------------------------------------------------------

def _project_for_judge(symbol: str, checklist: dict) -> dict:
    """Extract only the qualitative fields the judge needs to grade."""
    psa = checklist.get("per_scenario_assumptions") or {}
    mf = checklist.get("modeling_frame") or {}

    def _bundle(name: str) -> dict:
        b = psa.get(name) or {}
        if not isinstance(b, dict):
            return {}
        return {
            "catalyst": (b.get("catalyst") or "")[:300],
            "rationale": (b.get("rationale") or "")[:300],
            "evidence_citations": (b.get("evidence_citations") or [])[:4],
        }

    archetype = _archetype_for(symbol)
    return {
        "symbol": symbol,
        "archetype": archetype,
        "business_model": mf.get("business_model") if isinstance(mf, dict) else None,
        "thesis_canonical": (checklist.get("thesis_canonical") or "")[:800],
        "variant_perception": (checklist.get("variant_perception") or "")[:500],
        "per_scenario_assumptions": {
            "bull": _bundle("bull"),
            "base": _bundle("base"),
            "bear": _bundle("bear"),
        },
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _upsert_score(symbol: str, region: str, run_ts: str, model_version: str,
                  judge_model: str, result: dict) -> None:
    try:
        eng = get_engine()
    except Exception as e:
        log.warning("llm_judge: get_engine failed: %s", e)
        return
    try:
        with eng.begin() as conn:
            # Use simple INSERT-or-REPLACE semantics that work on both
            # SQLite and Postgres. For Postgres use ON CONFLICT DO UPDATE.
            dialect = conn.engine.dialect.name
            params = {
                "sym": symbol.upper(),
                "region": region,
                "run_ts": run_ts,
                "mv": model_version,
                "judge": judge_model,
                "cs": result.get("catalyst_specificity"),
                "vpd": result.get("variant_perception_depth"),
                "tcc": result.get("thesis_catalyst_chain"),
                "af": result.get("archetype_fit"),
                "rat": (result.get("rationale") or "")[:500],
            }
            if dialect == "postgresql":
                conn.execute(text("""
                    INSERT INTO llm_judge_scores
                      (symbol, region, run_ts, model_version, judge_model,
                       catalyst_specificity, variant_perception_depth,
                       thesis_catalyst_chain, archetype_fit, rationale)
                    VALUES
                      (:sym, :region, :run_ts, :mv, :judge,
                       :cs, :vpd, :tcc, :af, :rat)
                    ON CONFLICT (symbol, region, run_ts, judge_model) DO UPDATE SET
                      catalyst_specificity = EXCLUDED.catalyst_specificity,
                      variant_perception_depth = EXCLUDED.variant_perception_depth,
                      thesis_catalyst_chain = EXCLUDED.thesis_catalyst_chain,
                      archetype_fit = EXCLUDED.archetype_fit,
                      rationale = EXCLUDED.rationale,
                      model_version = EXCLUDED.model_version
                """), params)
            else:
                # SQLite: rely on the composite PK and OR REPLACE
                conn.execute(text("""
                    INSERT OR REPLACE INTO llm_judge_scores
                      (symbol, region, run_ts, model_version, judge_model,
                       catalyst_specificity, variant_perception_depth,
                       thesis_catalyst_chain, archetype_fit, rationale)
                    VALUES
                      (:sym, :region, :run_ts, :mv, :judge,
                       :cs, :vpd, :tcc, :af, :rat)
                """), params)
    except Exception as e:
        log.warning("llm_judge: _upsert_score failed: %s", e)


def _lookup_cached(symbol: str, region: str, run_ts: str, judge_model: str) -> dict | None:
    """Short-circuit re-grading if this (symbol, run_ts, judge_model) already scored."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT catalyst_specificity, variant_perception_depth,
                       thesis_catalyst_chain, archetype_fit, rationale
                FROM llm_judge_scores
                WHERE symbol = :sym AND region = :region
                  AND run_ts = :run_ts AND judge_model = :judge
                LIMIT 1
            """), {"sym": symbol.upper(), "region": region,
                   "run_ts": run_ts, "judge": judge_model}).fetchone()
        if row is None:
            return None
        return {
            "catalyst_specificity": row[0],
            "variant_perception_depth": row[1],
            "thesis_catalyst_chain": row[2],
            "archetype_fit": row[3],
            "rationale": row[4],
            "cached": True,
        }
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def judge_verdict(
    symbol: str,
    region: str,
    checklist: dict | str | None,
    run_ts: str,
    model_version: str,
    *,
    persist: bool = True,
    judge_model: str | None = None,
    force: bool = False,
) -> dict:
    """Grade a single analyst verdict. Returns the rubric dict + 'cached' flag.

    - `checklist` may be a dict or a JSON string (or None for graceful no-op).
    - If `persist=True`, writes to `llm_judge_scores` (idempotent on PK).
    - If `force=False`, uses cache when available.
    """
    jm = judge_model or JUDGE_MODEL

    if not checklist:
        return {"error": "empty checklist", "cached": False}

    if isinstance(checklist, str):
        try:
            checklist = json.loads(checklist)
        except Exception:
            return {"error": "checklist not valid JSON", "cached": False}

    if not isinstance(checklist, dict):
        return {"error": "checklist not a dict", "cached": False}

    # Cache short-circuit
    if not force and persist:
        cached = _lookup_cached(symbol, region, run_ts, jm)
        if cached is not None:
            return cached

    projection = _project_for_judge(symbol, checklist)

    user_msg = (
        "Grade this Dawo analyst output. Score each dimension 0-3 using the "
        "rubric in the schema. Return via the json_result tool.\n\n"
        f"{json.dumps(projection, indent=2, default=str)}"
    )

    try:
        result = _call_claude(
            system=_SYSTEM_PROMPT,
            user=user_msg,
            schema_hint=_SCHEMA_HINT,
            model=jm,
        )
    except LLMError as e:
        log.warning("llm_judge: LLM call failed for %s: %s", symbol, e)
        return {"error": f"llm_error: {e}", "cached": False}
    except Exception as e:
        log.exception("llm_judge: unexpected failure for %s", symbol)
        return {"error": f"unexpected: {e}", "cached": False}

    # Clamp scores to the 0-3 range (Sonnet occasionally returns 4 on excellent).
    for key in ("catalyst_specificity", "variant_perception_depth",
                "thesis_catalyst_chain", "archetype_fit"):
        v = result.get(key)
        if v is None:
            continue
        try:
            vi = int(v)
        except (TypeError, ValueError):
            result[key] = None
            continue
        result[key] = max(0, min(3, vi))

    # Null-out archetype_fit for non-golden symbols — judge sometimes
    # speculates a score without the reference.
    if _archetype_for(symbol) is None:
        result["archetype_fit"] = None

    if persist:
        _upsert_score(symbol, region, run_ts, model_version, jm, result)

    result["cached"] = False
    return result


def judge_sample(
    sample_size: int = 30,
    region: str = "us",
    lookback_days: int = 7,
    golden_weight: int = 3,
    persist: bool = True,
    judge_model: str | None = None,
) -> dict:
    """Sample Phase 7.5+ rows + score them. Returns aggregate metrics.

    - Samples `sample_size` rows from recent analyst_rankings.
    - Weights golden symbols `golden_weight`x more likely (via duplication
      in the pool before random.sample).
    - Skips rows lacking per_scenario_assumptions.
    """
    import random

    try:
        eng = get_engine()
    except Exception as e:
        return {"ok": False, "error": f"no db: {e}"}

    from datetime import timedelta
    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
    try:
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, region, run_ts, checklist_json, model_version
                FROM analyst_rankings
                WHERE checklist_json IS NOT NULL AND run_ts >= :cutoff
                ORDER BY run_ts DESC
                LIMIT 500
            """), {"cutoff": cutoff}).mappings().all()
    except Exception as e:
        return {"ok": False, "error": f"query failed: {e}"}

    eligible: list[dict] = []
    for r in rows:
        cj_raw = r.get("checklist_json")
        try:
            cj = cj_raw if isinstance(cj_raw, dict) else json.loads(cj_raw or "{}")
        except Exception:
            continue
        if not isinstance(cj, dict) or not cj.get("per_scenario_assumptions"):
            continue
        eligible.append({
            "symbol": r["symbol"],
            "region": r["region"] or "us",
            "run_ts": str(r["run_ts"]),
            "checklist": cj,
            "model_version": r.get("model_version") or "unknown",
        })

    if not eligible:
        return {"ok": True, "skipped": True, "reason": "no_eligible_rows",
                "sampled": 0}

    # Bias the pool toward golden symbols
    golden = _load_golden()
    weighted_pool: list[dict] = []
    for e in eligible:
        weighted_pool.append(e)
        if e["symbol"].upper() in golden:
            # Add extra copies so random.sample hits golden more often
            weighted_pool.extend([e] * (golden_weight - 1))

    # Deduplicate-while-sampling: sample more than needed, then take unique
    n = min(sample_size, len(eligible))
    seen_keys: set[tuple] = set()
    picks: list[dict] = []
    random.shuffle(weighted_pool)
    for e in weighted_pool:
        key = (e["symbol"], e["run_ts"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        picks.append(e)
        if len(picks) >= n:
            break

    results: list[dict] = []
    for e in picks:
        r = judge_verdict(
            symbol=e["symbol"],
            region=e["region"],
            checklist=e["checklist"],
            run_ts=e["run_ts"],
            model_version=e["model_version"],
            persist=persist,
            judge_model=judge_model,
        )
        r["_symbol"] = e["symbol"]
        results.append(r)

    # Aggregate
    def _avg(k: str) -> float | None:
        vals = [r.get(k) for r in results if isinstance(r.get(k), int)]
        if not vals:
            return None
        return round(sum(vals) / len(vals), 3)

    return {
        "ok": True,
        "sampled": len(results),
        "from_eligible": len(eligible),
        "golden_share": sum(
            1 for r in results if r.get("_symbol", "").upper() in golden
        ) / len(results) if results else 0,
        "averages": {
            "catalyst_specificity": _avg("catalyst_specificity"),
            "variant_perception_depth": _avg("variant_perception_depth"),
            "thesis_catalyst_chain": _avg("thesis_catalyst_chain"),
            "archetype_fit": _avg("archetype_fit"),
        },
        "errors": [r for r in results if "error" in r],
    }


# ---------------------------------------------------------------------------
# CLI entry point (smoke testing)
# ---------------------------------------------------------------------------

def _main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", help="single symbol to judge")
    ap.add_argument("--limit", type=int, default=1, help="(with --symbol) number of recent rows")
    ap.add_argument("--sample-size", type=int, default=30, help="(without --symbol) sample size")
    ap.add_argument("--region", default="us")
    ap.add_argument("--no-persist", action="store_true")
    ap.add_argument("--force", action="store_true", help="ignore cached judgments")
    args = ap.parse_args()

    persist = not args.no_persist

    if args.symbol:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, region, run_ts, checklist_json, model_version
                FROM analyst_rankings
                WHERE symbol = :sym AND region = :region
                  AND checklist_json IS NOT NULL
                ORDER BY run_ts DESC LIMIT :lim
            """), {"sym": args.symbol.upper(), "region": args.region,
                   "lim": args.limit}).mappings().all()
        for r in rows:
            res = judge_verdict(
                symbol=r["symbol"],
                region=r["region"] or "us",
                checklist=r["checklist_json"],
                run_ts=str(r["run_ts"]),
                model_version=r.get("model_version") or "unknown",
                persist=persist,
                force=args.force,
            )
            print(f"{r['symbol']}  {r['run_ts']}")
            print(json.dumps(res, indent=2))
        return 0

    result = judge_sample(sample_size=args.sample_size, region=args.region,
                         persist=persist)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
