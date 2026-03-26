"""Eval: Valuation directional accuracy.

For symbols where target_range.available=True, checks whether the price
moved in the predicted direction after N days.

Threshold: directional accuracy >= 55% (better than coin flip).
"""
from __future__ import annotations
import json
import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy import text
from ..db import get_engine

log = logging.getLogger(__name__)

_MIN_AGE_DAYS = 30  # minimum age before evaluating
_MIN_SAMPLES = 10   # minimum symbols needed for meaningful accuracy


def eval_valuation_accuracy(min_age_days: int = _MIN_AGE_DAYS) -> dict:
    """Evaluate whether target_base predictions move in the right direction."""
    try:
        eng = get_engine()
        cutoff = datetime.now(timezone.utc) - timedelta(days=min_age_days)

        with eng.connect() as conn:
            # Get rankings with target_range that are old enough to evaluate
            rows = conn.execute(text("""
                SELECT ar.symbol, ar.run_ts, ar.upside_pct,
                       ar.target_range
                FROM analyst_rankings ar
                WHERE ar.run_ts < :cutoff
                  AND ar.upside_pct IS NOT NULL
                ORDER BY ar.run_ts DESC
                LIMIT 500
            """), {"cutoff": cutoff.isoformat()}).fetchall()

            if len(rows) < _MIN_SAMPLES:
                return {"ok": True, "skipped": True,
                        "reason": f"only_{len(rows)}_samples_need_{_MIN_SAMPLES}",
                        "metrics": {"sample_count": len(rows)}, "failures": []}

            correct = 0
            total = 0
            method_stats: dict[str, dict[str, int]] = {}
            errors_list = []

            for symbol, run_ts, upside_pct, target_range_raw in rows:
                # Parse target_range
                tr = {}
                if target_range_raw:
                    tr = target_range_raw if isinstance(target_range_raw, dict) else json.loads(target_range_raw)

                if not tr.get("available"):
                    continue

                target_base = tr.get("target_base")
                methods = tr.get("methods", [])
                if not target_base or not upside_pct:
                    continue

                # Parse run_ts if string
                if isinstance(run_ts, str):
                    try:
                        run_ts_dt = datetime.fromisoformat(run_ts.replace("Z", "+00:00"))
                    except Exception:
                        continue
                else:
                    run_ts_dt = run_ts

                # Get price at prediction time and current/later price
                price_at_pred = _get_price(conn, symbol, run_ts_dt)
                price_later = _get_price(conn, symbol, run_ts_dt + timedelta(days=min_age_days))

                if not price_at_pred or not price_later:
                    continue

                # Direction check: did price move toward target?
                predicted_direction = 1 if upside_pct > 0 else -1
                actual_direction = 1 if price_later > price_at_pred else -1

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
                },
                "failures": [] if passed else [
                    f"Directional accuracy {directional_accuracy:.1%} < 55% threshold"
                ],
            }

    except Exception as e:
        log.exception("eval_valuation_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def _get_price(conn, symbol: str, ts) -> float | None:
    """Get closest price to a given timestamp from market_price_daily."""
    try:
        if isinstance(ts, str):
            ts_str = ts[:10]
        else:
            ts_str = ts.strftime("%Y-%m-%d") if hasattr(ts, "strftime") else str(ts)[:10]

        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND CAST(ts AS TEXT) <= :d
            ORDER BY ts DESC LIMIT 1
        """), {"sym": symbol, "d": ts_str}).fetchone()
        return float(row[0]) if row else None
    except Exception:
        return None
