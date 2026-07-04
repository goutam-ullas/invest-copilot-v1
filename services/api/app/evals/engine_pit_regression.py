# app/evals/engine_pit_regression.py
"""Expectations Engine Phase 5 (PR-5.2) — the anchored blind-PIT REGRESSION SUITE.

Replays the engine as-of a historical anchor over the KNOWN FAILURE CASES that
motivated the redesign, and asserts the structural properties the new engine must
hold — the point-in-time analogue of a golden-case gate. Each fixture records its
leakage_score (persisted via run_engine_pit) so a leaky replay is never mistaken
for a clean one.

The known failure cases (each maps to a diagnosis from the redesign blueprint):

  JPM  — a BANK. The FCF DCF is invalid for banks → the engine MUST ABSTAIN
         (sector_not_fcf_invertible), never publish a garbage number. This is the
         property that stops the old LA's "JPM garbage" outputs.

  PFE  — the PATENT CLIFF. The market extrapolates a forward path richer than the
         base rate sustains; the engine's base-rate-plausible fair value must NOT
         be wildly bullish (the old LA's structural optimism bias). Pass = abstain
         OR a non-euphoric read (upside ≤ +25%).

  NVDA — the MOMENTUM name that produced a 5× cross-model fair-value spread
         ($39 vs $200 on identical facts, 2025-12-31) under the old LLM-authored
         DCF. The deterministic engine must (a) be BOUNDED — width < 12×, p50
         within [0.25×, 4×] of spot (no blow-up), and (b) be REPRODUCIBLE — the
         same seed yields the identical p50 (zero cross-model spread, by
         construction). This is the ill-conditioning the redesign exists to kill.

  KO   — a stable mega-cap sanity anchor: must PUBLISH a bounded distribution.

Read-only unless XE_PIT_ENGINE_ENABLED (or persist=True) — then each replay writes
a pit_engine_runs row. Returns a pass/fail summary; never raises.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

log = logging.getLogger(__name__)

# Bounds for the NVDA-class "no blow-up" assertion.
_MAX_WIDTH = 12.0            # p90/p10
_P50_LO, _P50_HI = 0.25, 4.0  # p50/spot band
_PFE_BULLISH_MAX = 0.25     # PFE must not be euphoric (upside ≤ +25%)


def _fixtures() -> list[dict]:
    return [
        {"symbol": "JPM", "kind": "abstain_bank",
         "why": "bank → FCF DCF invalid → must abstain, not publish garbage"},
        {"symbol": "PFE", "kind": "not_euphoric",
         "why": "patent cliff → base-rate fair value must not be wildly bullish"},
        {"symbol": "NVDA", "kind": "bounded_reproducible",
         "why": "5× cross-model spread → deterministic engine must be bounded + reproducible"},
        {"symbol": "KO", "kind": "published_bounded",
         "why": "stable mega-cap sanity → publishes a bounded distribution"},
    ]


def _width(fv: dict | None) -> float | None:
    if not fv:
        return None
    p10, p90 = fv.get("p10"), fv.get("p90")
    if p10 and p90 and p10 > 0:
        return p90 / p10
    return None


def _assert_fixture(fix: dict, res: dict, res2: dict | None) -> dict:
    """Evaluate one fixture's assertions against its run_engine_pit result.
    `res2` is a second run (same seed) for the reproducibility check. Returns
    {pass: bool, detail: str}."""
    kind = fix["kind"]
    fv = res.get("fair_value")
    spot = res.get("spot_at_anchor")
    up = res.get("upside_pct")
    width = _width(fv)

    if not res.get("ok"):
        return {"pass": False, "detail": f"run failed: {res.get('reason')}"}

    if kind == "abstain_bank":
        ok = bool(res.get("abstained")) and not res.get("invertible")
        reason = str(res.get("reason") or "")
        ok = ok and ("invertible" in reason or "sector" in reason or "fcf" in reason.lower())
        return {"pass": ok, "detail": f"abstained={res.get('abstained')} reason={reason}"}

    if kind == "not_euphoric":
        if res.get("abstained"):
            return {"pass": True, "detail": f"abstained ({res.get('reason')}) — acceptable"}
        if up is None:
            return {"pass": False, "detail": "published but no upside_pct"}
        ok = up <= _PFE_BULLISH_MAX
        return {"pass": ok, "detail": f"upside={up:+.1%} (≤ {_PFE_BULLISH_MAX:+.0%}? {ok})"}

    if kind == "bounded_reproducible":
        if not res.get("invertible") or not fv:
            return {"pass": False, "detail": f"did not publish ({res.get('reason')})"}
        bounded = (width is not None and width < _MAX_WIDTH)
        p50 = fv.get("p50")
        in_band = bool(p50 and spot and spot > 0 and _P50_LO <= p50 / spot <= _P50_HI)
        reproducible = True
        repro_detail = "n/a"
        if res2 is not None:
            p50b = (res2.get("fair_value") or {}).get("p50")
            reproducible = (p50 is not None and p50b is not None
                            and abs(p50 - p50b) < 1e-6)
            repro_detail = f"p50 {p50}=={p50b}? {reproducible}"
        ok = bounded and in_band and reproducible
        return {"pass": ok,
                "detail": f"width={_fmt(width)}(<{_MAX_WIDTH}? {bounded}) "
                          f"p50/spot={_fmt(p50/spot if (p50 and spot) else None)}"
                          f"(in[{_P50_LO},{_P50_HI}]? {in_band}) repro={repro_detail}"}

    if kind == "published_bounded":
        if res.get("abstained"):
            return {"pass": False, "detail": f"abstained ({res.get('reason')}) — expected publish"}
        ok = bool(res.get("invertible") and fv and width is not None and width < _MAX_WIDTH)
        return {"pass": ok, "detail": f"published={res.get('invertible')} width={_fmt(width)}"}

    return {"pass": False, "detail": "unknown fixture kind"}


def run_regression(anchor_date: str | None = None, region: str = "us", *,
                   run_llm: bool = False, seed: int = 12345,
                   persist: bool | None = None) -> dict:
    """Run the PIT regression suite at `anchor_date` (default: 90 days ago).
    Returns {ok, anchor_date, passed, failed, results:[...], leakage:{...}}.
    Never raises."""
    from .pit_backtest import run_engine_pit
    from ..db import get_engine

    if not anchor_date:
        anchor_date = (datetime.now(timezone.utc) - timedelta(days=90)).strftime("%Y-%m-%d")

    out: dict[str, Any] = {"ok": True, "anchor_date": anchor_date,
                           "run_llm": run_llm, "results": [], "passed": 0,
                           "failed": 0}
    try:
        eng = get_engine()
    except Exception as e:
        return {"ok": False, "error": f"no_engine: {e}"}

    leak_scores: list[float] = []
    with eng.connect() as conn:
        for fix in _fixtures():
            sym = fix["symbol"]
            res = run_engine_pit(sym, anchor_date, region, conn=conn,
                                 run_llm=run_llm, seed=seed, persist=persist)
            # reproducibility second run for the NVDA-class fixture (same seed)
            res2 = None
            if fix["kind"] == "bounded_reproducible":
                res2 = run_engine_pit(sym, anchor_date, region, conn=conn,
                                      run_llm=run_llm, seed=seed, persist=False)
            verdict = _assert_fixture(fix, res, res2)
            if res.get("leakage_score") is not None:
                leak_scores.append(res["leakage_score"])
            row = {
                "symbol": sym, "kind": fix["kind"], "why": fix["why"],
                "pass": verdict["pass"], "detail": verdict["detail"],
                "abstained": res.get("abstained"), "invertible": res.get("invertible"),
                "upside_pct": res.get("upside_pct"),
                "fair_value": res.get("fair_value"),
                "spot_at_anchor": res.get("spot_at_anchor"),
                "leakage_score": res.get("leakage_score"),
                "llm_cutoff_ok": res.get("llm_cutoff_ok"),
            }
            out["results"].append(row)
            out["passed" if verdict["pass"] else "failed"] += 1

    out["all_pass"] = out["failed"] == 0
    if leak_scores:
        out["leakage"] = {
            "mean": round(sum(leak_scores) / len(leak_scores), 3),
            "max": round(max(leak_scores), 3),
            "run_llm": run_llm,
            "note": ("deterministic-seat replay: leakage is the residual "
                     "non-anchorable reads (guidance/base-rate/wacc/idio-vol); "
                     "0 = fully clean" if not run_llm else
                     "LLM replay: leakage floored high unless XE_PIT_LLM_CUTOFF "
                     "predates the anchor"),
        }
    return out


def _fmt(v) -> str:
    return f"{v:.2f}" if isinstance(v, (int, float)) else "—"
