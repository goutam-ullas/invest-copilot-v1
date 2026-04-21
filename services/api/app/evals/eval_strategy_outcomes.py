"""Eval: Strategy trade outcome evaluation.

Two-phase workflow:
1. record_strategy_snapshot() — called daily, records recommended trades + prices
2. eval_strategy_outcomes() — evaluates matured snapshots (age > hold_days)

Threshold: strategy_alpha >= 0 (recommendations don't destroy value).
"""
from __future__ import annotations
import json
import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy import text
from ..db import get_engine

log = logging.getLogger(__name__)

_HOLD_DAYS = 14  # Phase 7.20b: lowered from 30 to 14 — first snapshots only
                   # landed 2026-04-09 (12d ago on prod), so 30d filter returned
                   # 0 rows. 14d still meaningful for short-term trade outcomes;
                   # raise back to 30 when snapshot history matures.
_MIN_SAMPLES = 5


def record_strategy_snapshot(user_id: str, region: str = "us") -> dict:
    """Record current strategy recommendations for later evaluation."""
    try:
        from ..engines.portfolio_strategy import generate_portfolio_strategy

        result = generate_portfolio_strategy(user_id)
        if not result.get("ok"):
            return {"ok": False, "error": "strategy_generation_failed"}

        trades = result.get("trades", [])
        if not trades:
            return {"ok": True, "recorded": 0, "reason": "no_trades"}

        now = datetime.now(timezone.utc)
        portfolio_value = result.get("diagnosis", {}).get("portfolio_value", 0)

        eng = get_engine()
        recorded = 0
        with eng.connect() as conn:
            for t in trades:
                conn.execute(text("""
                    INSERT INTO strategy_eval_snapshots
                    (user_id, region, snapshot_ts, trade_type, symbol,
                     swap_to_symbol, current_weight_pct, target_weight_pct,
                     price_at_snapshot, swap_to_price, dollar_amount,
                     portfolio_value, conviction, reason)
                    VALUES (:uid, :reg, :ts, :tt, :sym,
                            :swap, :cw, :tw,
                            :price, :swap_price, :amt,
                            :pv, :conv, :reason)
                """), {
                    "uid": user_id, "reg": region, "ts": now.isoformat(),
                    "tt": t.get("action", "UNKNOWN"), "sym": t.get("symbol", ""),
                    "swap": t.get("swap_to"), "cw": t.get("current_weight_pct"),
                    "tw": t.get("target_weight_pct"),
                    "price": _latest_price(conn, t.get("symbol", "")),
                    "swap_price": _latest_price(conn, t["swap_to"]) if t.get("swap_to") else None,
                    "amt": t.get("dollar_amount", 0),
                    "pv": portfolio_value,
                    "conv": t.get("conviction_after") or t.get("conviction_before"),
                    "reason": t.get("reason", "")[:200],
                })
                recorded += 1
            conn.commit()

        log.info("strategy_eval: recorded %d trades for %s", recorded, user_id)
        return {"ok": True, "recorded": recorded}

    except Exception as e:
        log.exception("record_strategy_snapshot failed: %s", e)
        return {"ok": False, "error": str(e)}


def eval_strategy_outcomes(hold_days: int = _HOLD_DAYS) -> dict:
    """Evaluate matured strategy snapshots against actual price movements."""
    try:
        eng = get_engine()
        cutoff = datetime.now(timezone.utc) - timedelta(days=hold_days)

        with eng.connect() as conn:
            # Get matured snapshots (old enough to evaluate)
            snapshots = conn.execute(text("""
                SELECT id, user_id, snapshot_ts, trade_type, symbol,
                       swap_to_symbol, price_at_snapshot, swap_to_price,
                       current_weight_pct, target_weight_pct
                FROM strategy_eval_snapshots
                WHERE snapshot_ts < :cutoff
                ORDER BY snapshot_ts DESC
                LIMIT 200
            """), {"cutoff": cutoff.isoformat()}).fetchall()

            if len(snapshots) < _MIN_SAMPLES:
                return {"ok": True, "skipped": True,
                        "reason": f"only_{len(snapshots)}_snapshots_need_{_MIN_SAMPLES}",
                        "metrics": {"snapshot_count": len(snapshots)}, "failures": []}

            # Evaluate each trade
            trim_alphas = []
            swap_alphas = []
            add_returns = []

            for snap in snapshots:
                snap_id, uid, snap_ts, trade_type, sym, swap_to, price_at, swap_price, cw, tw = snap

                if not price_at or price_at <= 0:
                    continue

                current_price = _latest_price(conn, sym)
                if not current_price:
                    continue

                fwd_return = (current_price - price_at) / price_at

                if trade_type == "TRIM":
                    # Trimmed stocks should underperform — positive alpha means trim was right
                    trim_alphas.append(-fwd_return)  # negative return = good trim

                elif trade_type == "SWAP" and swap_to and swap_price and swap_price > 0:
                    swap_current = _latest_price(conn, swap_to)
                    if swap_current:
                        swap_return = (swap_current - swap_price) / swap_price
                        swap_alphas.append(swap_return - fwd_return)  # swap-to minus swap-from

                elif trade_type in ("ADD MORE", "BUY NEW"):
                    add_returns.append(fwd_return)

            # Compute aggregate metrics
            metrics = {
                "hold_days": hold_days,
                "total_snapshots": len(snapshots),
            }

            strategy_alpha = 0.0
            alpha_components = 0

            if trim_alphas:
                avg_trim = sum(trim_alphas) / len(trim_alphas)
                metrics["trim_alpha"] = round(avg_trim, 4)
                metrics["trim_count"] = len(trim_alphas)
                strategy_alpha += avg_trim
                alpha_components += 1

            if swap_alphas:
                avg_swap = sum(swap_alphas) / len(swap_alphas)
                metrics["swap_alpha"] = round(avg_swap, 4)
                metrics["swap_count"] = len(swap_alphas)
                strategy_alpha += avg_swap
                alpha_components += 1

            if add_returns:
                avg_add = sum(add_returns) / len(add_returns)
                metrics["add_return"] = round(avg_add, 4)
                metrics["add_count"] = len(add_returns)
                strategy_alpha += avg_add
                alpha_components += 1

            if alpha_components > 0:
                strategy_alpha /= alpha_components

            metrics["strategy_alpha"] = round(strategy_alpha, 4)
            passed = strategy_alpha >= 0

            return {
                "ok": True,
                "passed": passed,
                "metrics": metrics,
                "failures": [] if passed else [
                    f"Strategy alpha {strategy_alpha:.1%} < 0 — recommendations destroyed value"
                ],
            }

    except Exception as e:
        log.exception("eval_strategy_outcomes failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def _latest_price(conn, symbol: str | None) -> float | None:
    """Get most recent close price."""
    if not symbol:
        return None
    try:
        row = conn.execute(text(
            "SELECT close FROM market_price_daily "
            "WHERE symbol = :sym ORDER BY ts DESC LIMIT 1"
        ), {"sym": symbol}).fetchone()
        return float(row[0]) if row else None
    except Exception:
        return None
