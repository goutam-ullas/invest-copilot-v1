"""A/B test Lead Analyst on Sonnet 4 (baseline) vs Opus 4.7 (challenger).

Picks N symbols from today's eligible set (sector-balanced), runs each
through Lead Analyst with the challenger model, and compares against the
existing baseline rows already in `analyst_research` from today's nightly
batch (we don't re-run Sonnet — saves half the cost + time).

Outputs:
  - JSON file at /tmp/ab_lead_analyst_<timestamp>.json with full per-symbol
    side-by-side data (verdict, conviction, thesis, scorecard, runtime)
  - Stdout summary: distribution per model, agreement rate, disagreement
    list, total cost estimate

Usage:
  PYTHONPATH=. python -m scripts.ab_test_lead_analyst \\
      --opus-model claude-opus-4-7-20260417 \\
      --sample-size 15

Decision rule (suggested):
  - If Opus shifts distribution toward the documented baseline of
    25/40/35 (POSITIVE/NEUTRAL/NEGATIVE) AND scorecard reasoning is
    qualitatively richer on disagreements → switch LEAD_ANALYST_MODEL
  - If Opus is just more decisive without being more correct → stay on
    Sonnet, save 5x cost
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any

# CRITICAL: load env BEFORE any app imports — pydantic settings reads
# ANTHROPIC_API_KEY at module import time, so a late os.environ update
# leaves settings.ANTHROPIC_API_KEY empty and the agentic loop refuses
# to fire ("ANTHROPIC_API_KEY not set — agentic loop requires Claude").
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip().strip("'").strip('"'))

from sqlalchemy import text


def _load_env() -> None:
    """Backward-compat no-op: env was loaded at module import (above)."""
    pass


def _pick_sample(eng, n: int, region: str = "us") -> list[str]:
    """Verdict-balanced N symbols from today's lead_analyst:v1 rows.
    Splits ~equally across POSITIVE/NEUTRAL/NEGATIVE so we can detect
    distribution shifts in either direction (up or down)."""
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT ON (symbol) symbol, view, conviction
            FROM analyst_research
            WHERE model_version = 'lead_analyst:v1'
              AND run_ts >= now() - interval '2 days'
              AND region = :region
            ORDER BY symbol, run_ts DESC
        """), {"region": region}).fetchall()

    by_view: dict[str, list[tuple]] = {"POSITIVE": [], "NEUTRAL": [], "NEGATIVE": []}
    for r in rows:
        v = r[1]
        if v in by_view:
            by_view[v].append(r)

    # Sort each bucket by conviction (highest first → most representative)
    for v in by_view:
        by_view[v].sort(key=lambda r: r[2] or 0, reverse=True)

    # Take ~n/3 from each
    per_view = max(1, n // 3)
    picks: list[str] = []
    for v in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
        for r in by_view[v][:per_view]:
            picks.append(r[0])

    # Fill remainder with anything else
    if len(picks) < n:
        for v in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
            for r in by_view[v][per_view:]:
                if r[0] not in picks:
                    picks.append(r[0])
                if len(picks) >= n:
                    break
            if len(picks) >= n:
                break

    return picks[:n]


def _summarize_phase_75_shape(checklist_raw: Any) -> dict:
    """Phase 7.11c: surface the Phase 7.5+ scenario bundle shape so the A/B
    comparison can spot which model produces richer modeling_frame +
    per_scenario_assumptions + catalyst strings.
    """
    cj = checklist_raw
    if isinstance(cj, str):
        try:
            cj = json.loads(cj)
        except Exception:
            return {}
    if not isinstance(cj, dict):
        return {}

    psa = cj.get("per_scenario_assumptions") or {}
    psa = psa if isinstance(psa, dict) else {}

    def _bundle(name: str) -> dict:
        b = psa.get(name) or {}
        if not isinstance(b, dict):
            return {"present": False}
        catalyst = b.get("catalyst") or b.get("catalysts")
        if isinstance(catalyst, list):
            catalyst_str = "; ".join(str(c) for c in catalyst[:3])
        else:
            catalyst_str = str(catalyst) if catalyst else ""
        return {
            "present": True,
            "growth": b.get("growth"),
            "wacc_premium_bps": b.get("wacc_premium_bps"),
            "catalyst_preview": catalyst_str[:160],
            "catalyst_chars": len(catalyst_str or ""),
        }

    modeling_frame = cj.get("modeling_frame") or {}
    reverse_dcf = cj.get("reverse_dcf") or {}
    sens = cj.get("sensitivity_analysis") or {}

    return {
        "has_psa": bool(psa),
        "has_thesis_canonical": bool(cj.get("thesis_canonical")),
        "modeling_frame": {
            "business_model": (modeling_frame or {}).get("business_model"),
            "core_drivers": (modeling_frame or {}).get("core_drivers"),
        } if isinstance(modeling_frame, dict) else None,
        "per_scenario": {
            "bull": _bundle("bull"),
            "base": _bundle("base"),
            "bear": _bundle("bear"),
        },
        "reverse_dcf_present": bool(reverse_dcf),
        "sensitivity_present": bool(sens),
    }


def _read_baseline_verdict(eng, symbol: str, region: str = "us") -> dict | None:
    """Read today's baseline (Sonnet) verdict from analyst_research."""
    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT view, conviction, thesis, run_ts, checklist_json, model_version
            FROM analyst_research
            WHERE symbol = :sym
              AND region = :region
              AND model_version = 'lead_analyst:v1'
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol, "region": region}).fetchone()
    if not row:
        return None
    return {
        "view": row[0],
        "conviction": int(row[1]) if row[1] is not None else None,
        "thesis": (row[2] or "")[:500],
        "run_ts": str(row[3]),
        "model_version": row[5],
        "phase_75_shape": _summarize_phase_75_shape(row[4]),
        # Phase 7.12c: thread raw checklist_json through so the LLM judge
        # can grade it. Kept out of the saved JSON (stripped before dump).
        "_checklist_json_raw": row[4],
    }


def _run_challenger(symbol: str, opus_model: str, region: str = "us") -> dict:
    """Run Lead Analyst on this symbol with the challenger model. Captures
    the row that was just persisted. Returns dict with verdict + runtime."""
    import app.engines.lead_analyst as la_mod
    from app.engines.analyst import run_analyst_latest
    from app.db import get_engine

    original_model = la_mod.LEAD_ANALYST_MODEL
    la_mod.LEAD_ANALYST_MODEL = opus_model

    t0 = time.time()
    try:
        result = run_analyst_latest(symbols_override=[symbol], region=region)
        elapsed = time.time() - t0
    finally:
        la_mod.LEAD_ANALYST_MODEL = original_model

    # Read the row just written (latest run_ts for this symbol)
    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT view, conviction, thesis, run_ts, checklist_json
            FROM analyst_research
            WHERE symbol = :sym AND region = :region
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol, "region": region}).fetchone()

    return {
        "view": row[0] if row else None,
        "conviction": int(row[1]) if row and row[1] is not None else None,
        "thesis": ((row[2] or "")[:500]) if row else None,
        "run_ts": str(row[3]) if row else None,
        "model_version": "challenger",  # synthetic label — DB still has lead_analyst:v1
        "challenger_model": opus_model,
        "elapsed_sec": round(elapsed, 1),
        "run_ok": result.get("ok") if isinstance(result, dict) else None,
        "failures": result.get("failures") if isinstance(result, dict) else None,
        "phase_75_shape": _summarize_phase_75_shape(row[4]) if row else {},
        "_checklist_json_raw": row[4] if row else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--opus-model", default="claude-opus-4-8",
                        help="Anthropic model ID for the challenger")
    parser.add_argument("--baseline-model", default="claude-sonnet-4-20250514",
                        help="Reference label only (we read existing rows from DB)")
    parser.add_argument("--sample-size", type=int, default=15,
                        help="Number of symbols to test")
    parser.add_argument("--symbols", default="",
                        help="Comma-separated symbol list (overrides sample)")
    parser.add_argument("--region", default="us")
    parser.add_argument("--output", default=None,
                        help="Output JSON path (default: /tmp/ab_lead_analyst_<ts>.json)")
    parser.add_argument("--no-judge", action="store_true",
                        help="Skip the Phase 7.12c LLM judge (saves ~$0.04/symbol)")
    parser.add_argument("--no-judge-persist", action="store_true",
                        help="Call the judge but don't write to llm_judge_scores")
    args = parser.parse_args()

    _load_env()

    from app.db import get_engine
    eng = get_engine()

    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = _pick_sample(eng, args.sample_size, args.region)

    if not symbols:
        print("No symbols to test (no fresh lead_analyst:v1 rows in DB).")
        return 1

    print(f"\n=== A/B test: Lead Analyst ===")
    print(f"Baseline: {args.baseline_model}  (reading existing rows from today's batch)")
    print(f"Challenger: {args.opus_model}    (running fresh on each symbol)")
    print(f"Symbols ({len(symbols)}): {', '.join(symbols)}")
    print()

    # Read baselines first
    baselines: dict[str, dict] = {}
    for sym in symbols:
        b = _read_baseline_verdict(eng, sym, args.region)
        if not b:
            print(f"  ! {sym}: no baseline row found (skipping)")
            continue
        baselines[sym] = b
    symbols = [s for s in symbols if s in baselines]

    # Run challenger on each
    results: list[dict] = []
    total_start = time.time()
    for i, sym in enumerate(symbols, 1):
        print(f"  [{i}/{len(symbols)}] {sym} — running challenger ({args.opus_model})...")
        try:
            challenger = _run_challenger(sym, args.opus_model, args.region)
        except Exception as e:
            print(f"    FAILED: {e}")
            challenger = {"error": str(e), "view": None, "conviction": None}

        # Phase 7.12c: grade both baseline + challenger with the LLM judge
        # so the operator can see which model produces richer catalyst +
        # variant_perception text. Failures are non-fatal.
        judge_baseline = None
        judge_challenger = None
        if not args.no_judge:
            try:
                from app.evals.llm_judge import judge_verdict
                judge_baseline = judge_verdict(
                    symbol=sym,
                    region=args.region,
                    checklist=baselines[sym].get("_checklist_json_raw"),
                    run_ts=baselines[sym].get("run_ts"),
                    model_version=baselines[sym].get("model_version") or "baseline",
                    persist=not args.no_judge_persist,
                )
                judge_challenger = judge_verdict(
                    symbol=sym,
                    region=args.region,
                    checklist=challenger.get("_checklist_json_raw"),
                    run_ts=challenger.get("run_ts") or "challenger",
                    model_version="challenger",
                    persist=not args.no_judge_persist,
                )
            except Exception as e:
                print(f"    judge skipped for {sym}: {e}")

        comparison = {
            "symbol": sym,
            "baseline": baselines[sym],
            "challenger": challenger,
            "agree_view": baselines[sym].get("view") == challenger.get("view"),
            "conviction_delta": (
                (challenger.get("conviction") or 0) - (baselines[sym].get("conviction") or 0)
                if challenger.get("conviction") is not None else None
            ),
            "judge_baseline": judge_baseline,
            "judge_challenger": judge_challenger,
        }
        results.append(comparison)
        v_b = baselines[sym].get("view"); v_c = challenger.get("view")
        c_b = baselines[sym].get("conviction"); c_c = challenger.get("conviction")
        flag = "✓" if v_b == v_c else "✗"
        print(f"      baseline: {v_b} ({c_b})    challenger: {v_c} ({c_c})    {flag}")

    total_elapsed = time.time() - total_start

    # Aggregates
    baseline_views = Counter(r["baseline"].get("view") for r in results)
    challenger_views = Counter(r["challenger"].get("view") for r in results)
    agree_count = sum(1 for r in results if r["agree_view"])
    n = len(results)

    summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "baseline_model": args.baseline_model,
        "challenger_model": args.opus_model,
        "n_symbols": n,
        "total_elapsed_sec": round(total_elapsed, 1),
        "baseline_distribution": dict(baseline_views),
        "challenger_distribution": dict(challenger_views),
        "agreement_rate": round(agree_count / n, 3) if n else 0,
        "n_disagreements": n - agree_count,
        "comparisons": results,
    }

    # Strip raw checklist_json blobs before saving (keeps the A/B file small
    # and avoids duplicating DB state into /tmp artifacts).
    for comp in summary.get("comparisons", []):
        for side in ("baseline", "challenger"):
            d = comp.get(side)
            if isinstance(d, dict):
                d.pop("_checklist_json_raw", None)

    out_path = args.output or f"/tmp/ab_lead_analyst_{int(time.time())}.json"
    with open(out_path, "w") as f:
        json.dump(summary, f, indent=2, default=str)

    # Render
    print()
    print("=" * 64)
    print(f"A/B summary  ({n} symbols, {total_elapsed/60:.1f} min)")
    print("=" * 64)
    print(f"\nDistribution:")
    print(f"  {'view':10} {'baseline':>10}  {'challenger':>10}  {'delta':>8}")
    for v in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
        bv = baseline_views.get(v, 0)
        cv = challenger_views.get(v, 0)
        delta = cv - bv
        sign = "+" if delta > 0 else ""
        print(f"  {v:10} {bv:>10}  {cv:>10}  {sign}{delta:>7}")
    print(f"\nAgreement: {agree_count}/{n} ({agree_count/n*100:.0f}%)" if n else "Agreement: n/a")

    if any(not r["agree_view"] for r in results):
        print(f"\nDisagreements ({n - agree_count}):")
        print(f"  {'SYM':6} {'BASE':9} {'CHAL':9} thesis-snippet")
        for r in results:
            if r["agree_view"]:
                continue
            v_b = r["baseline"].get("view") or "?"
            v_c = r["challenger"].get("view") or "?"
            snip = (r["challenger"].get("thesis") or "")[:80]
            print(f"  {r['symbol']:6} {v_b:9} {v_c:9} {snip}")

    # Phase 7.11c: Phase 7.5+ scenario shape comparison
    print()
    print("Phase 7.5+ scenario shape (per_scenario_assumptions presence + catalyst specificity):")
    print(f"  {'SYM':6} {'PSA-B':>6} {'PSA-C':>6} {'CATchB':>7} {'CATchC':>7} richer")
    for r in results:
        b_shape = r["baseline"].get("phase_75_shape") or {}
        c_shape = r["challenger"].get("phase_75_shape") or {}
        b_has = "Y" if b_shape.get("has_psa") else "n"
        c_has = "Y" if c_shape.get("has_psa") else "n"
        # Catalyst specificity proxy: total catalyst chars across bull/base/bear
        def _cat_chars(shape: dict) -> int:
            ps = (shape or {}).get("per_scenario") or {}
            return sum(int((ps.get(k) or {}).get("catalyst_chars") or 0) for k in ("bull", "base", "bear"))
        b_cat = _cat_chars(b_shape)
        c_cat = _cat_chars(c_shape)
        richer = "→CHAL" if c_cat > b_cat * 1.2 else ("→BASE" if b_cat > c_cat * 1.2 else "~")
        print(f"  {r['symbol']:6} {b_has:>6} {c_has:>6} {b_cat:>7} {c_cat:>7} {richer}")

    # Aggregate: who produces per_scenario_assumptions more consistently?
    b_psa_count = sum(1 for r in results if (r["baseline"].get("phase_75_shape") or {}).get("has_psa"))
    c_psa_count = sum(1 for r in results if (r["challenger"].get("phase_75_shape") or {}).get("has_psa"))
    print(f"  {'TOTAL':6} {b_psa_count:>6} {c_psa_count:>6}     (per_scenario_assumptions coverage out of {n})")

    # Phase 7.12c: LLM-judge averages (Sonnet scored catalyst specificity,
    # variant perception depth, thesis catalyst chain, archetype fit 0-3).
    if not args.no_judge:
        def _avg(key: str, side: str) -> str:
            vals = []
            for r in results:
                jv = r.get(f"judge_{side}") or {}
                v = jv.get(key)
                if isinstance(v, int):
                    vals.append(v)
            if not vals:
                return "  --  "
            return f"{sum(vals)/len(vals):5.2f}"
        print()
        print("Phase 7.12c LLM judge (Sonnet, 0-3 scale):")
        print(f"  {'metric':28} {'baseline':>10}  {'challenger':>10}  delta")
        for key, lbl in [
            ("catalyst_specificity", "catalyst specificity"),
            ("variant_perception_depth", "variant perception depth"),
            ("thesis_catalyst_chain", "thesis catalyst chain"),
            ("archetype_fit", "archetype fit (golden)"),
        ]:
            ab = _avg(key, "baseline")
            ac = _avg(key, "challenger")
            try:
                delta = f"{float(ac) - float(ab):+.2f}"
            except ValueError:
                delta = "   --"
            print(f"  {lbl:28} {ab:>10}  {ac:>10}  {delta}")

    print(f"\nFull comparison JSON: {out_path}")
    print(f"\nDecision guide: if challenger shifts distribution toward 25/40/35 baseline")
    print(f"AND disagreements show qualitatively richer reasoning (higher CATch chars,")
    print(f"higher Phase 7.12c judge scores, and consistent PSA coverage), switch the model.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
