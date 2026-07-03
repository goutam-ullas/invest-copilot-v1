"""Eval: Valuation directional accuracy (G8 launch gate).

For verdicts where target_range.available=True, checks whether the price
moved in the predicted direction (sign of upside_pct vs sign of realized
return).

PR-0.4 (Expectations Engine eval hygiene): consolidated onto
verdict_outcomes — the single realized-return backbone — instead of its own
price-joining against market_price_daily (which carried the G8 same-day
timestamp bug this module previously patched around). The F7
model_version='lead_analyst:v1' filter is enforced at READ time by
_verdict_reads.fetch_matured_outcomes (the writer also keeps
sonnet-prescreen rows). `min_age_days` snaps to the nearest ledger horizon
(30 → 21).

Threshold: directional accuracy >= 55% (better than coin flip).
"""
from __future__ import annotations

import logging

from ..db import get_engine
from ._verdict_reads import fetch_matured_outcomes, nearest_horizon

log = logging.getLogger(__name__)

_MIN_AGE_DAYS = 30  # requested evaluation window (snapped to ledger horizon)
_MIN_SAMPLES = 10   # minimum symbols needed for meaningful accuracy


def eval_valuation_accuracy(min_age_days: int = _MIN_AGE_DAYS) -> dict:
    """Evaluate whether target_base predictions move in the right direction."""
    try:
        eng = get_engine()
        horizon = nearest_horizon(min_age_days)
        records = fetch_matured_outcomes(
            eng, horizon_days=horizon, region="us",
            join_research=True, limit=500,
        )

        if len(records) < _MIN_SAMPLES:
            return {"ok": True, "skipped": True,
                    "reason": f"only_{len(records)}_samples_need_{_MIN_SAMPLES}",
                    "metrics": {"sample_count": len(records)}, "failures": []}

        correct = 0
        total = 0
        method_stats: dict[str, dict[str, int]] = {}

        for rec in records:
            tr = rec.get("target_range") or {}
            if not tr.get("available"):
                continue
            target_base = tr.get("target_base")
            methods = tr.get("methods", [])
            upside_pct = rec.get("upside_pct")
            if not target_base or not upside_pct:
                continue

            # Direction check: predicted direction vs realized return direction
            predicted_direction = 1 if upside_pct > 0 else -1
            actual_direction = 1 if rec["realized_return"] > 0 else -1

            is_correct = predicted_direction == actual_direction
            total += 1
            if is_correct:
                correct += 1

            # Track by method
            for m in methods:
                if m not in method_stats:
                    method_stats[m] = {"correct": 0, "total": 0}
                method_stats[m]["total"] += 1
                if is_correct:
                    method_stats[m]["correct"] += 1

        if total < _MIN_SAMPLES:
            return {"ok": True, "skipped": True,
                    "reason": f"only_{total}_evaluable_need_{_MIN_SAMPLES}",
                    "metrics": {"evaluable_count": total}, "failures": []}

        directional_accuracy = correct / total

        # Method breakdown
        method_accuracy = {}
        for m, stats in method_stats.items():
            if stats["total"] >= 5:
                method_accuracy[m] = {
                    "accuracy": stats["correct"] / stats["total"],
                    "count": stats["total"],
                }

        passed = directional_accuracy >= 0.55

        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "directional_accuracy": round(directional_accuracy, 3),
                "total_evaluated": total,
                "correct": correct,
                "method_accuracy": method_accuracy,
                "min_age_days": min_age_days,
                "effective_horizon_days": horizon,
            },
            "failures": [] if passed else [
                f"Directional accuracy {directional_accuracy:.1%} < 55% threshold"
            ],
        }

    except Exception as e:
        log.exception("eval_valuation_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}
