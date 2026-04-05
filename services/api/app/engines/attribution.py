"""
attribution.py
Performance attribution: Brinson-Hood-Beebower sector decomposition,
factor attribution using Phase 6A tilts, and thesis attribution for closed positions.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

ATTRIBUTION_ENABLED = os.getenv("ATTRIBUTION_ENABLED", "1").lower() in ("1", "true", "yes")
ATTRIBUTION_PERIOD_DAYS = int(os.getenv("ATTRIBUTION_PERIOD_DAYS", "365"))

# ---------------------------------------------------------------------------
# Hardcoded benchmark data (S&P 500 approximate, 2025)
# ---------------------------------------------------------------------------

BENCHMARK_SECTOR_WEIGHTS: dict[str, float] = {
    "Technology": 0.29,
    "Healthcare": 0.13,
    "Financial Services": 0.13,
    "Consumer Cyclical": 0.10,
    "Industrials": 0.09,
    "Communication Services": 0.08,
    "Consumer Defensive": 0.06,
    "Energy": 0.04,
    "Utilities": 0.03,
    "Real Estate": 0.02,
    "Basic Materials": 0.02,
    "Other": 0.01,
}

# Approximate annualized sector returns (directional signal, not precision)
BENCHMARK_SECTOR_ANNUAL_RETURNS: dict[str, float] = {
    "Technology": 0.18,
    "Healthcare": 0.08,
    "Financial Services": 0.12,
    "Consumer Cyclical": 0.10,
    "Industrials": 0.11,
    "Communication Services": 0.14,
    "Consumer Defensive": 0.05,
    "Energy": 0.06,
    "Utilities": 0.04,
    "Real Estate": 0.05,
    "Basic Materials": 0.07,
    "Other": 0.08,
}

# Approximate known factor returns (annualized)
FACTOR_ANNUAL_RETURNS: dict[str, float] = {
    "beta": 0.10,    # approximate market excess return
    "size": -0.02,   # small cap premium (recent drag)
    "value": 0.03,   # HML factor
    "momentum": 0.05,  # WML factor
    "quality": 0.04,   # quality factor
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _safe_json_loads(val) -> dict | list | None:
    if isinstance(val, (dict, list)):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            pass
    return None


def _get_price_at_date(symbol: str, date_str: str, conn) -> float | None:
    """Get the most recent closing price for a symbol on or before a given date."""
    try:
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym
              AND SUBSTR(CAST(ts AS TEXT), 1, 10) <= :dt
            ORDER BY ts DESC
            LIMIT 1
        """), {"sym": symbol, "dt": date_str}).fetchone()
        if row and row[0] is not None:
            return float(row[0])
        return None
    except Exception as e:
        log.warning("_get_price_at_date(%s, %s) failed: %s", symbol, date_str, e)
        return None


def _get_positions(account_id: str, conn) -> list[dict]:
    """Return list of {symbol, qty, avg_cost, mkt_price} for an account."""
    try:
        rows = conn.execute(text("""
            SELECT symbol, qty, avg_cost, mkt_price
            FROM portfolio_positions
            WHERE account_id = :acct
              AND COALESCE(qty, 0) <> 0
        """), {"acct": account_id}).fetchall()
        return [
            {
                "symbol": str(r[0]).upper().strip(),
                "qty": float(r[1] or 0),
                "avg_cost": float(r[2]) if r[2] is not None else None,
                "mkt_price": float(r[3]) if r[3] is not None else None,
            }
            for r in rows
            if r[0] and r[1]
        ]
    except Exception as e:
        log.warning("_get_positions(%s) failed: %s", account_id, e)
        return []


def _compute_symbol_return_from_lots(symbol: str, user_id: str, conn) -> float | None:
    """
    Compute approximate return for a closed position using portfolio_lots.
    Compares avg sell price to avg buy price for the symbol.
    Returns return_pct or None if insufficient data.
    """
    try:
        rows = conn.execute(text("""
            SELECT action, price, qty FROM portfolio_lots
            WHERE symbol = :sym AND user_id = :uid
        """), {"sym": symbol, "uid": user_id}).fetchall()

        if not rows:
            return None

        buy_value = sum(float(r[1]) * float(r[2]) for r in rows if str(r[0]).upper() == "BUY" and r[1] and r[2])
        buy_qty = sum(float(r[2]) for r in rows if str(r[0]).upper() == "BUY" and r[2])
        sell_value = sum(float(r[1]) * float(r[2]) for r in rows if str(r[0]).upper() == "SELL" and r[1] and r[2])
        sell_qty = sum(float(r[2]) for r in rows if str(r[0]).upper() == "SELL" and r[2])

        if buy_qty <= 0 or sell_qty <= 0:
            return None
        avg_buy = buy_value / buy_qty
        avg_sell = sell_value / sell_qty
        if avg_buy <= 0:
            return None
        return (avg_sell - avg_buy) / avg_buy

    except Exception:
        return None


# ---------------------------------------------------------------------------
# Core attribution functions
# ---------------------------------------------------------------------------

def _get_portfolio_return(
    account_id: str, period_start: str, period_end: str, conn
) -> tuple[float | None, float | None]:
    """
    Compute buy-and-hold portfolio return and SPY benchmark return over the period.
    Returns (portfolio_return_pct, benchmark_return_pct).
    """
    try:
        positions = _get_positions(account_id, conn)
        if not positions:
            return None, None

        weighted_return = 0.0
        total_start_value = 0.0

        for pos in positions:
            symbol = pos["symbol"]
            qty = pos["qty"]
            p_start = _get_price_at_date(symbol, period_start, conn)
            p_end = _get_price_at_date(symbol, period_end, conn)
            if p_start and p_end and p_start > 0:
                start_val = qty * p_start
                total_start_value += start_val
                weighted_return += start_val * ((p_end - p_start) / p_start)

        if total_start_value <= 0:
            return None, None

        portfolio_return = weighted_return / total_start_value

        spy_start = _get_price_at_date("SPY", period_start, conn)
        spy_end = _get_price_at_date("SPY", period_end, conn)
        benchmark_return = None
        if spy_start and spy_end and spy_start > 0:
            benchmark_return = (spy_end - spy_start) / spy_start

        return round(portfolio_return, 6), (round(benchmark_return, 6) if benchmark_return is not None else None)

    except Exception as e:
        log.warning("_get_portfolio_return(%s) failed: %s", account_id, e)
        return None, None


def _get_sector_weights(account_id: str, conn) -> dict[str, float]:
    """
    Return {sector: portfolio_weight} summing to 1.0.
    Uses mkt_price or avg_cost for position value; falls back to equal-weight.
    """
    try:
        rows = conn.execute(text("""
            SELECT pp.symbol, pp.qty, pp.mkt_price, pp.avg_cost,
                   (SELECT sr.sector FROM screen_results sr
                    WHERE sr.symbol = pp.symbol
                    ORDER BY sr.run_ts DESC LIMIT 1) AS sector
            FROM portfolio_positions pp
            WHERE pp.account_id = :acct
              AND COALESCE(pp.qty, 0) <> 0
        """), {"acct": account_id}).fetchall()

        sector_values: dict[str, float] = {}
        total_value = 0.0

        for row in rows:
            symbol = str(row[0]).upper().strip()
            qty = float(row[1] or 0)
            mkt_price = float(row[2]) if row[2] is not None else None
            avg_cost = float(row[3]) if row[3] is not None else None
            sector = str(row[4]) if row[4] else "Other"

            price = mkt_price or avg_cost or 1.0
            value = qty * price
            total_value += value
            sector_values[sector] = sector_values.get(sector, 0.0) + value

        if total_value <= 0:
            return {}

        return {s: round(v / total_value, 6) for s, v in sector_values.items()}

    except Exception as e:
        log.warning("_get_sector_weights(%s) failed: %s", account_id, e)
        return {}


def _get_benchmark_sector_weights() -> dict[str, float]:
    return BENCHMARK_SECTOR_WEIGHTS


def _get_sector_returns(
    account_id: str, period_start: str, period_end: str, period_days: int, conn
) -> dict[str, dict]:
    """
    For each sector in portfolio: compute average return of portfolio positions.
    For benchmark sector return: interpolate from hardcoded annual returns.
    Return {sector: {"portfolio_return": float, "benchmark_return": float}}.
    """
    try:
        rows = conn.execute(text("""
            SELECT pp.symbol,
                   (SELECT sr.sector FROM screen_results sr
                    WHERE sr.symbol = pp.symbol
                    ORDER BY sr.run_ts DESC LIMIT 1) AS sector
            FROM portfolio_positions pp
            WHERE pp.account_id = :acct
              AND COALESCE(pp.qty, 0) <> 0
        """), {"acct": account_id}).fetchall()

        sector_returns: dict[str, list[float]] = {}
        period_scale = period_days / 365.0

        for row in rows:
            symbol = str(row[0]).upper().strip()
            sector = str(row[1]) if row[1] else "Other"

            p_start = _get_price_at_date(symbol, period_start, conn)
            p_end = _get_price_at_date(symbol, period_end, conn)
            if p_start and p_end and p_start > 0:
                ret = (p_end - p_start) / p_start
                sector_returns.setdefault(sector, []).append(ret)

        result: dict[str, dict] = {}
        for sector, returns in sector_returns.items():
            port_ret = sum(returns) / len(returns) if returns else 0.0
            annual_bench = BENCHMARK_SECTOR_ANNUAL_RETURNS.get(sector, 0.08)
            bench_ret = annual_bench * period_scale
            result[sector] = {
                "portfolio_return": round(port_ret, 6),
                "benchmark_return": round(bench_ret, 6),
            }

        return result

    except Exception as e:
        log.warning("_get_sector_returns(%s) failed: %s", account_id, e)
        return {}


def brinson_attribution(
    account_id: str, period_start: str, period_end: str, period_days: int, conn
) -> dict:
    """
    Classic Brinson-Hood-Beebower sector attribution decomposition.
    allocation_effect_s  = (port_weight_s - bench_weight_s) * bench_return_s
    selection_effect_s   = bench_weight_s * (port_return_s - bench_return_s)
    interaction_effect_s = (port_weight_s - bench_weight_s) * (port_return_s - bench_return_s)
    """
    port_weights = _get_sector_weights(account_id, conn)
    bench_weights = BENCHMARK_SECTOR_WEIGHTS
    sector_returns = _get_sector_returns(account_id, period_start, period_end, period_days, conn)

    period_scale = period_days / 365.0
    all_sectors = set(port_weights.keys()) | set(sector_returns.keys())

    sectors_detail: dict[str, dict] = {}
    total_allocation = 0.0
    total_selection = 0.0
    total_interaction = 0.0

    for sector in all_sectors:
        pw = port_weights.get(sector, 0.0)
        bw = bench_weights.get(sector, bench_weights.get("Other", 0.01))

        ret_data = sector_returns.get(sector, {})
        pr = ret_data.get("portfolio_return", 0.0)
        br = ret_data.get("benchmark_return",
                          BENCHMARK_SECTOR_ANNUAL_RETURNS.get(sector, 0.08) * period_scale)

        allocation_effect = (pw - bw) * br
        selection_effect = bw * (pr - br)
        interaction_effect = (pw - bw) * (pr - br)

        total_allocation += allocation_effect
        total_selection += selection_effect
        total_interaction += interaction_effect

        sectors_detail[sector] = {
            "portfolio_weight": round(pw, 6),
            "benchmark_weight": round(bw, 6),
            "portfolio_return": round(pr, 6),
            "benchmark_return": round(br, 6),
            "allocation_effect": round(allocation_effect, 6),
            "selection_effect": round(selection_effect, 6),
            "interaction_effect": round(interaction_effect, 6),
        }

    return {
        "sectors": sectors_detail,
        "total_allocation_effect": round(total_allocation, 6),
        "total_selection_effect": round(total_selection, 6),
        "total_interaction_effect": round(total_interaction, 6),
    }


def factor_attribution(account_id: str, period_days: int, conn) -> dict:
    """
    Simplified factor decomposition using portfolio_factor_exposure tilts (Phase 6A).
    contribution = factor_tilt * factor_annual_return * (period_days / 365)
    alpha = portfolio_return - sum(contributions) - benchmark_return  [set by run_attribution]
    """
    try:
        row = conn.execute(text("""
            SELECT tilts_json, factor_json FROM portfolio_factor_exposure
            WHERE account_id = :acct
            ORDER BY run_ts DESC LIMIT 1
        """), {"acct": account_id}).fetchone()

        tilts: dict = {}
        factor_json: dict = {}
        if row:
            tilts = _safe_json_loads(row[0]) or {}
            factor_json = _safe_json_loads(row[1]) or {}

        period_scale = period_days / 365.0
        result: dict = {}

        for factor, annual_ret in FACTOR_ANNUAL_RETURNS.items():
            if factor == "beta":
                # beta tilt = portfolio_beta - 1.0 (excess over market)
                portfolio_beta = factor_json.get("beta", 1.0) if factor_json else 1.0
                tilt = float(portfolio_beta) - 1.0
            else:
                tilt = float(tilts.get(factor, 0.0)) if tilts else 0.0

            contribution = tilt * annual_ret * period_scale
            result[factor] = {
                "tilt": round(tilt, 4),
                "factor_return": round(annual_ret * period_scale, 6),
                "contribution_pct": round(contribution, 6),
            }

        result["alpha_pct"] = 0.0  # Computed later in run_attribution
        return result

    except Exception as e:
        log.warning("factor_attribution(%s) failed: %s", account_id, e)
        return {"alpha_pct": 0.0}


def thesis_attribution(user_id: str, conn) -> dict:
    """
    Categorize closed positions by thesis quality:
      right_right_reason: positive return AND thesis confirms
      right_wrong_reason: positive return BUT no thesis confirmation
      wrong: negative return
    Return empty dict if no closed positions.
    """
    try:
        rows = conn.execute(text("""
            SELECT ur.symbol, ur.confidence
            FROM user_recommendations ur
            WHERE ur.user_id = :uid AND ur.action = 'CLOSED'
        """), {"uid": user_id}).fetchall()

        if not rows:
            return {}

        # Fetch thesis update types per symbol
        thesis_rows = conn.execute(text("""
            SELECT symbol, update_type FROM thesis_updates
            WHERE user_id = :uid
        """), {"uid": user_id}).fetchall()

        symbol_update_types: dict[str, list[str]] = {}
        for trow in thesis_rows:
            sym = str(trow[0])
            ut = str(trow[1]) if trow[1] else ""
            symbol_update_types.setdefault(sym, []).append(ut)

        right_right: list[float] = []
        right_wrong: list[float] = []
        wrong: list[float] = []

        for row in rows:
            symbol = str(row[0])
            confidence = float(row[1] or 0.5)

            # Try to get actual return from portfolio_lots
            actual_return = _compute_symbol_return_from_lots(symbol, user_id, conn)

            # Fallback: use confidence > 0.5 as positive-return proxy
            if actual_return is not None:
                is_positive = actual_return > 0.0
                ret_value = actual_return
            else:
                is_positive = confidence > 0.5
                ret_value = confidence - 0.5  # proxy: distance from neutral

            update_types = symbol_update_types.get(symbol, [])
            has_confirmation = any(
                ut in ("confirms", "strongly_confirms") for ut in update_types
            )

            if is_positive and has_confirmation:
                right_right.append(ret_value)
            elif is_positive:
                right_wrong.append(ret_value)
            else:
                wrong.append(ret_value)

        total = len(rows)

        def _avg(lst: list[float]) -> float:
            return round(sum(lst) / len(lst), 4) if lst else 0.0

        thesis_accuracy = (len(right_right) + len(right_wrong)) / total if total > 0 else 0.0
        skill_score = len(right_right) / total if total > 0 else 0.0

        return {
            "total_closed_positions": total,
            "right_right_reason": {"count": len(right_right), "avg_return_pct": _avg(right_right)},
            "right_wrong_reason": {"count": len(right_wrong), "avg_return_pct": _avg(right_wrong)},
            "wrong": {"count": len(wrong), "avg_return_pct": _avg(wrong)},
            "thesis_accuracy_pct": round(thesis_accuracy, 4),
            "skill_score": round(skill_score, 4),
        }

    except Exception as e:
        log.warning("thesis_attribution(%s) failed: %s", user_id, e)
        return {}


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def run_attribution(
    account_id: str,
    user_id: str | None = None,
    period_days: int = ATTRIBUTION_PERIOD_DAYS,
    conn=None,
) -> dict:
    """
    Orchestrate Brinson + factor + thesis attribution. Persist to performance_attribution.
    Always returns {"ok": bool, ...}. Never raises.
    """
    if not ATTRIBUTION_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    uid = user_id or "default"
    acct = account_id or settings.DEFAULT_ACCOUNT_ID

    try:
        own_conn = conn is None
        if own_conn:
            eng = get_engine()
            conn = eng.connect()

        try:
            now = datetime.now(timezone.utc)
            period_end = now.strftime("%Y-%m-%d")
            period_start = (now - timedelta(days=period_days)).strftime("%Y-%m-%d")

            # Compute all three attributions
            port_ret, bench_ret = _get_portfolio_return(acct, period_start, period_end, conn)
            active_ret = None
            if port_ret is not None and bench_ret is not None:
                active_ret = round(port_ret - bench_ret, 6)

            brinson = brinson_attribution(acct, period_start, period_end, period_days, conn)
            factor = factor_attribution(acct, period_days, conn)
            thesis = thesis_attribution(uid, conn)

            # Compute alpha: portfolio_return - factor_contributions - benchmark_return
            total_factor_contribution = sum(
                v.get("contribution_pct", 0.0)
                for k, v in factor.items()
                if isinstance(v, dict) and "contribution_pct" in v
            )
            if port_ret is not None and bench_ret is not None:
                alpha = round(port_ret - total_factor_contribution - bench_ret, 6)
            elif port_ret is not None:
                alpha = round(port_ret - total_factor_contribution, 6)
            else:
                alpha = 0.0
            factor["alpha_pct"] = alpha

            run_ts = now.isoformat()
            brinson_json = json.dumps(brinson)
            factor_json_str = json.dumps(factor)
            thesis_json_str = json.dumps(thesis) if thesis else None

            conn.execute(text("""
                INSERT INTO performance_attribution
                  (account_id, user_id, period_start, period_end, period_days,
                   portfolio_return_pct, benchmark_return_pct, active_return_pct,
                   brinson_json, allocation_effect_total, selection_effect_total, interaction_effect_total,
                   factor_attribution_json, factor_alpha_pct,
                   thesis_attribution_json, run_ts)
                VALUES
                  (:acct, :uid, :ps, :pe, :pd,
                   :port_ret, :bench_ret, :active_ret,
                   :brinson_json, :alloc, :sel, :inter,
                   :factor_json, :alpha,
                   :thesis_json, :run_ts)
            """), {
                "acct": acct,
                "uid": uid,
                "ps": period_start,
                "pe": period_end,
                "pd": period_days,
                "port_ret": port_ret,
                "bench_ret": bench_ret,
                "active_ret": active_ret,
                "brinson_json": brinson_json,
                "alloc": brinson.get("total_allocation_effect"),
                "sel": brinson.get("total_selection_effect"),
                "inter": brinson.get("total_interaction_effect"),
                "factor_json": factor_json_str,
                "alpha": alpha,
                "thesis_json": thesis_json_str,
                "run_ts": run_ts,
            })
            conn.commit()

            return {
                "ok": True,
                "account_id": acct,
                "user_id": uid,
                "period_start": period_start,
                "period_end": period_end,
                "period_days": period_days,
                "portfolio_return_pct": port_ret,
                "benchmark_return_pct": bench_ret,
                "active_return_pct": active_ret,
                "allocation_effect_total": brinson.get("total_allocation_effect"),
                "selection_effect_total": brinson.get("total_selection_effect"),
                "interaction_effect_total": brinson.get("total_interaction_effect"),
                "brinson_json": brinson,
                "factor_attribution_json": factor,
                "factor_alpha_pct": alpha,
                "thesis_attribution_json": thesis,
            }

        finally:
            if own_conn:
                conn.close()

    except Exception as e:
        log.exception("run_attribution(%s) failed: %s", account_id, e)
        return {"ok": False, "error": str(e)}


def fetch_attribution(account_id: str, period_days: int = ATTRIBUTION_PERIOD_DAYS) -> dict | None:
    """
    Return the most recent performance_attribution row for account_id within 24h.
    Returns None if no fresh data found.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
            row = conn.execute(text("""
                SELECT account_id, user_id, period_start, period_end, period_days,
                       portfolio_return_pct, benchmark_return_pct, active_return_pct,
                       brinson_json, allocation_effect_total, selection_effect_total,
                       interaction_effect_total, factor_attribution_json, factor_alpha_pct,
                       thesis_attribution_json, run_ts
                FROM performance_attribution
                WHERE account_id = :acct
                  AND period_days = :pd
                  AND run_ts >= :cutoff
                ORDER BY run_ts DESC
                LIMIT 1
            """), {"acct": account_id, "pd": period_days, "cutoff": cutoff}).fetchone()

        if not row:
            return None

        result = dict(zip([
            "account_id", "user_id", "period_start", "period_end", "period_days",
            "portfolio_return_pct", "benchmark_return_pct", "active_return_pct",
            "brinson_json", "allocation_effect_total", "selection_effect_total",
            "interaction_effect_total", "factor_attribution_json", "factor_alpha_pct",
            "thesis_attribution_json", "run_ts",
        ], row))

        for col in ("brinson_json", "factor_attribution_json", "thesis_attribution_json"):
            result[col] = _safe_json_loads(result.get(col)) or {}

        result["ok"] = True
        return result

    except Exception as e:
        log.warning("fetch_attribution(%s) failed: %s", account_id, e)
        return None
