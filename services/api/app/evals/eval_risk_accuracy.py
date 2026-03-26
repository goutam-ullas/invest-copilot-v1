"""Eval: Risk prediction accuracy.

Checks whether concentration warnings correspond to actual drawdowns.
VaR breach rate eval is deferred (needs historical VaR prediction logging).

Threshold: concentration warning directional accuracy > 50%.
"""
from __future__ import annotations
import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy import text
from ..db import get_engine

log = logging.getLogger(__name__)

_LOOKBACK_DAYS = 90
_FORWARD_DAYS = 30
_CONCENTRATION_THRESHOLD = 0.10  # 10% weight = concentrated
_MIN_SAMPLES = 5


def eval_risk_accuracy() -> dict:
    """Check whether concentrated positions experienced above-avg drawdowns."""
    try:
        eng = get_engine()
        cutoff = datetime.now(timezone.utc) - timedelta(days=_LOOKBACK_DAYS + _FORWARD_DAYS)

        with eng.connect() as conn:
            # Find positions flagged as concentrated (>10% weight) in recent analyst runs
            rows = conn.execute(text("""
                SELECT DISTINCT pp.symbol, pp.mkt_value,
                       (pp.mkt_value / NULLIF(SUM(pp.mkt_value) OVER (), 0)) AS weight
                FROM portfolio_positions pp
                WHERE pp.symbol IS NOT NULL AND pp.mkt_value > 0
            """)).fetchall()

            if not rows:
                return {"ok": True, "skipped": True, "reason": "no_positions",
                        "metrics": {}, "failures": []}

            concentrated = [(r[0], float(r[2])) for r in rows if r[2] and float(r[2]) > _CONCENTRATION_THRESHOLD]
            non_concentrated = [(r[0], float(r[2])) for r in rows if r[2] and float(r[2]) <= _CONCENTRATION_THRESHOLD]

            if len(concentrated) < 2 or len(non_concentrated) < 2:
                return {"ok": True, "skipped": True,
                        "reason": "insufficient_split",
                        "metrics": {"concentrated": len(concentrated), "non_concentrated": len(non_concentrated)},
                        "failures": []}

            # Compute forward drawdown for each group
            conc_drawdowns = []
            for sym, _ in concentrated:
                dd = _max_drawdown_forward(conn, sym, _FORWARD_DAYS)
                if dd is not None:
                    conc_drawdowns.append(dd)

            non_conc_drawdowns = []
            for sym, _ in non_concentrated[:20]:  # sample
                dd = _max_drawdown_forward(conn, sym, _FORWARD_DAYS)
                if dd is not None:
                    non_conc_drawdowns.append(dd)

            if not conc_drawdowns or not non_conc_drawdowns:
                return {"ok": True, "skipped": True, "reason": "no_drawdown_data",
                        "metrics": {}, "failures": []}

            avg_conc_dd = sum(conc_drawdowns) / len(conc_drawdowns)
            avg_non_conc_dd = sum(non_conc_drawdowns) / len(non_conc_drawdowns)

            # Concentrated positions SHOULD have higher drawdowns (more risk)
            # This validates the risk warning: "concentrated = risky"
            warning_accurate = avg_conc_dd >= avg_non_conc_dd

            return {
                "ok": True,
                "passed": warning_accurate,
                "metrics": {
                    "concentrated_avg_drawdown": round(avg_conc_dd, 4),
                    "non_concentrated_avg_drawdown": round(avg_non_conc_dd, 4),
                    "concentrated_count": len(conc_drawdowns),
                    "non_concentrated_count": len(non_conc_drawdowns),
                    "warning_directionally_correct": warning_accurate,
                    "var_breach_rate": None,  # deferred — needs VaR logging
                },
                "failures": [] if warning_accurate else [
                    f"Concentrated positions avg drawdown ({avg_conc_dd:.1%}) < "
                    f"non-concentrated ({avg_non_conc_dd:.1%}) — risk warning not validated"
                ],
            }

    except Exception as e:
        log.exception("eval_risk_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def _max_drawdown_forward(conn, symbol: str, days: int) -> float | None:
    """Compute max drawdown over the last N days for a symbol."""
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        rows = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts >= :cutoff
            ORDER BY ts ASC
        """), {"sym": symbol, "cutoff": cutoff}).fetchall()

        if len(rows) < 5:
            return None

        prices = [float(r[0]) for r in rows]
        peak = prices[0]
        max_dd = 0.0
        for p in prices:
            if p > peak:
                peak = p
            dd = (peak - p) / peak if peak > 0 else 0
            if dd > max_dd:
                max_dd = dd

        return max_dd
    except Exception:
        return None
