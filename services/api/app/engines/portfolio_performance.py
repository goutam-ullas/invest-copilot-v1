"""
portfolio_performance.py
Computes historical NAV series, benchmark comparison, and institutional-grade risk metrics
for a user's portfolio using market_price_daily price history.
"""
from __future__ import annotations

import math
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings
from ..migrations import has_table
from ..integrations.openai_llm import call_openai_json, LLMError

logger = logging.getLogger(__name__)

Window = Literal["week", "month", "quarter", "ytd", "year", "3y", "5y", "all"]

WINDOW_DAYS: dict[str, int] = {
    "week": 7,
    "month": 30,
    "quarter": 90,
    "year": 365,
    "3y": 1095,
    "5y": 1825,
    "all": 3650,
}

BENCHMARK_SYMBOLS = ["SPY"]

# ---------------------------------------------------------------------------
# Process-level TTL cache  (same pattern as enrich_holdings)
# ---------------------------------------------------------------------------
_PERF_CACHE: dict[str, tuple[float, dict]] = {}
_PERF_CACHE_TTL = 120  # seconds


def _perf_cache_get(key: str) -> dict | None:
    entry = _PERF_CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < _PERF_CACHE_TTL:
        return entry[1]
    return None


def _perf_cache_set(key: str, value: dict) -> None:
    _PERF_CACHE[key] = (time.monotonic(), value)


def invalidate_perf_cache(user_id: str | None = None) -> None:
    if user_id:
        prefix = f"{user_id}:"
        keys = [k for k in _PERF_CACHE if k.startswith(prefix)]
        for k in keys:
            _PERF_CACHE.pop(k, None)
    else:
        _PERF_CACHE.clear()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _window_days(window: str) -> int:
    if window == "ytd":
        now = datetime.now(timezone.utc)
        jan1 = datetime(now.year, 1, 1, tzinfo=timezone.utc)
        return max((now - jan1).days, 7)  # at least 7 days
    return WINDOW_DAYS.get(window, 365)


def _fetch_positions(conn, account_id: str, user_id: str) -> list[dict]:
    if account_id in (None, "", "all"):
        rows = conn.execute(text("""
            SELECT symbol, qty
            FROM portfolio_positions
            WHERE (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0
        """), {"uid": user_id}).mappings().all()
    else:
        rows = conn.execute(text("""
            SELECT symbol, qty
            FROM portfolio_positions
            WHERE account_id = :acct
              AND (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0
        """), {"acct": account_id, "uid": user_id}).mappings().all()
    return [{"symbol": str(r["symbol"]).upper().strip(), "qty": float(r["qty"] or 0.0)} for r in rows]


def _fetch_price_series(conn, symbols: list[str], region: str, since_date: str) -> dict[str, dict[str, float]]:
    """
    Returns {symbol: {date_str: close_price}} for each symbol.
    """
    if not symbols or not has_table("market_price_daily"):
        return {}

    out: dict[str, dict[str, float]] = {s: {} for s in symbols}
    chunk_size = 50

    for i in range(0, len(symbols), chunk_size):
        chunk = symbols[i : i + chunk_size]
        binds = ", ".join(f":sym_{j}" for j in range(len(chunk)))
        params: dict = {"region": region, "since": since_date}
        for j, sym in enumerate(chunk):
            params[f"sym_{j}"] = sym

        rows = conn.execute(
            text(f"""
                SELECT symbol, ts::DATE AS day, close
                FROM market_price_daily
                WHERE region = :region
                  AND symbol IN ({binds})
                  AND ts >= CAST(:since AS DATE)
                ORDER BY symbol, ts ASC
            """),
            params,
        ).mappings().all()

        for row in rows:
            sym = str(row["symbol"]).upper().strip()
            day = str(row["day"])[:10]
            try:
                px = float(row["close"])
            except Exception:
                px = 0.0
            if sym in out and px > 0:
                out[sym][day] = px

    return out


def _build_nav_series(
    positions: list[dict],
    price_series: dict[str, dict[str, float]],
) -> tuple[list[str], list[float]]:
    """
    Build sorted list of (date, nav) pairs using forward-filled prices.
    Returns (dates, nav_values).

    Only starts the series from the date when ALL symbols that have ANY price
    data are first covered.  Symbols with zero price data in market_price_daily
    (options, crypto, illiquid names) are excluded from the NAV silently.
    This prevents the false "0 → real_price" jump that produces nonsensical
    return numbers like +1200%.
    """
    # Only consider symbols that actually have price data
    covered_syms = [pos["symbol"] for pos in positions if price_series.get(pos["symbol"])]
    if not covered_syms:
        return [], []

    # Determine NAV start date using a coverage-threshold approach:
    # Start when ≥80% of portfolio value (by latest prices) is covered,
    # rather than waiting for ALL symbols.  This prevents a few symbols
    # with short history from capping the entire chart window.
    _COV_THRESHOLD = 0.80

    # Latest price per covered symbol → estimate portfolio weight
    _latest_px: dict[str, float] = {}
    for sym in covered_syms:
        px_map = price_series[sym]
        _latest_px[sym] = px_map[max(px_map.keys())]

    _pos_val: dict[str, float] = {}
    for pos in positions:
        sym = pos["symbol"]
        if sym in _latest_px:
            _pos_val[sym] = _pos_val.get(sym, 0) + abs(pos["qty"]) * _latest_px[sym]
    _total_val = sum(_pos_val.values()) or 1.0

    # Sort symbols by first-available date (earliest first)
    _sym_first = sorted(
        [(min(price_series[sym].keys()), sym) for sym in covered_syms]
    )

    # Walk forward accumulating value-weight; start NAV when threshold met
    _cum_w = 0.0
    nav_start = _sym_first[-1][0]  # fallback: wait for all (old behavior)
    for _fd, _s in _sym_first:
        _cum_w += _pos_val.get(_s, 0) / _total_val
        if _cum_w >= _COV_THRESHOLD:
            nav_start = _fd
            break

    all_dates: set[str] = set()
    for sym in covered_syms:
        all_dates |= set(price_series[sym].keys())

    sorted_dates = sorted(d for d in all_dates if d >= nav_start)
    if not sorted_dates:
        return [], []

    # Forward-fill price for each covered symbol (skip uncovered ones)
    nav_values: list[float] = []
    last_prices: dict[str, float] = {}

    for d in sorted_dates:
        nav = 0.0
        for pos in positions:
            sym = pos["symbol"]
            if sym not in price_series:
                continue  # no price data — exclude from NAV
            qty = pos["qty"]
            px_map = price_series[sym]
            if d in px_map:
                last_prices[sym] = px_map[d]
            px = last_prices.get(sym)
            if px is None or px <= 0:
                continue  # skip until first real price (avoids 0→price jump)
            nav += qty * px
        nav_values.append(round(nav, 2))

    return sorted_dates, nav_values


def _return_series(nav_values: list[float]) -> list[float]:
    if not nav_values or nav_values[0] == 0:
        return [0.0] * len(nav_values)
    base = nav_values[0]
    return [round((v - base) / base, 6) for v in nav_values]


def _benchmark_return_series(
    price_series: dict[str, dict[str, float]],
    symbol: str,
    portfolio_dates: list[str],
) -> list[float]:
    """
    Given the portfolio date list, return the cumulative return series for a benchmark symbol.
    Uses forward-fill: if the first portfolio date has no benchmark price, look back to
    the most recent available benchmark price as the starting base.
    """
    px_map = price_series.get(symbol, {})
    if not px_map:
        return []

    # Find the best starting price: the most recent benchmark price on or before
    # the first portfolio date (handles short windows where portfolio dates may not
    # align with benchmark trading days).
    first_date = portfolio_dates[0] if portfolio_dates else None
    start_px = 0.0
    if first_date:
        # Look for exact match first, then most recent earlier date
        if first_date in px_map:
            start_px = px_map[first_date]
        else:
            earlier = [d for d in sorted(px_map.keys()) if d <= first_date]
            if earlier:
                start_px = px_map[earlier[-1]]

    prices: list[float] = []
    last_px = start_px
    for d in portfolio_dates:
        if d in px_map:
            last_px = px_map[d]
        prices.append(last_px)

    if not prices or prices[0] == 0:
        return [0.0] * len(prices)
    base = prices[0]
    return [round((p - base) / base, 6) for p in prices]


# ---------------------------------------------------------------------------
# MWR (Money-Weighted Return) via XIRR
# ---------------------------------------------------------------------------

def _xirr(cashflows: list[tuple[datetime, float]], guess: float = 0.1) -> float | None:
    """Compute XIRR (annualized IRR) via Newton's method.
    cashflows = [(date, amount), ...] where outflows are negative.
    """
    if len(cashflows) < 2:
        return None
    t0 = cashflows[0][0]
    rate = guess
    for _ in range(200):
        npv = 0.0
        dnpv = 0.0
        for d, cf in cashflows:
            t = (d - t0).days / 365.25
            denom = (1 + rate) ** t
            if abs(denom) < 1e-15:
                return None
            npv += cf / denom
            if t != 0:
                dnpv += -t * cf / ((1 + rate) ** (t + 1))
        if abs(dnpv) < 1e-12:
            return None
        new_rate = rate - npv / dnpv
        if abs(new_rate - rate) < 1e-7:
            # Sanity check: reject absurd rates
            if abs(new_rate) > 100:
                return None
            return new_rate
        rate = new_rate
    return None  # didn't converge


def _compute_mwr_from_rows(
    lots_rows: list,
    start_nav: float,
    end_nav: float,
    start_date_str: str,
    end_date_str: str,
) -> float | None:
    """Compute MWR using pre-fetched portfolio_lots rows + start/end NAV.

    Returns None when there are no intermediate cash flows (lots_rows empty),
    because MWR without real transaction data is just an annualized TWR via XIRR
    which can produce misleading extreme values for short periods.
    """
    if not lots_rows:
        return None
    if start_nav == 0:
        return None

    cashflows: list[tuple[datetime, float]] = []

    # Initial investment: portfolio value at start of period (outflow)
    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d")
    if start_nav > 0:
        cashflows.append((start_dt, -start_nav))

    # Intermediate cash flows from trades
    for row in lots_rows:
        action = str(row.get("action", "")).upper()
        try:
            qty = float(row["qty"] or 0)
            px = float(row["price"] or 0)
            td = row["trade_date"]
            if isinstance(td, str):
                td = datetime.strptime(td[:10], "%Y-%m-%d")
            elif hasattr(td, "year") and not isinstance(td, datetime):
                td = datetime(td.year, td.month, td.day)
            amount = qty * px
        except Exception:
            continue
        if amount <= 0:
            continue
        if action == "BUY":
            cashflows.append((td, -amount))  # cash outflow
        elif action == "SELL":
            cashflows.append((td, amount))   # cash inflow

    # Terminal value: portfolio value at end of period (inflow)
    end_dt = datetime.strptime(end_date_str, "%Y-%m-%d")
    if end_nav > 0:
        cashflows.append((end_dt, end_nav))

    if len(cashflows) < 2:
        return None

    # Sort by date
    cashflows.sort(key=lambda x: x[0])

    # Try multiple guesses for robustness
    for g in [0.1, 0.0, -0.1, 0.3, -0.3]:
        result = _xirr(cashflows, guess=g)
        if result is not None:
            return round(result, 4)
    return None


# ---------------------------------------------------------------------------
# Risk metric computations
# ---------------------------------------------------------------------------

def _safe_div(a: float, b: float) -> float | None:
    return (a / b) if b != 0 else None


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _compute_metrics(
    nav_values: list[float],
    return_series: list[float],
    bench_series: list[float],
    n_days: int,
) -> dict:
    if len(return_series) < 2:
        return {k: None for k in [
            "total_return", "annualized_return", "sharpe_ratio", "sortino_ratio",
            "max_drawdown", "volatility", "beta", "alpha", "mwr", "twr",
        ]}

    # Daily returns
    daily_rets = [return_series[i] - return_series[i - 1] for i in range(1, len(return_series))]
    bench_daily = [bench_series[i] - bench_series[i - 1] for i in range(1, len(bench_series))] if len(bench_series) > 1 else []

    total_return = return_series[-1]

    # Guard annualization: require at least 30 days for meaningful annualization,
    # and cap at 500% to flag unreliable numbers (review issue #1)
    if n_days >= 30 and total_return > -1:
        ann_factor = 365.0 / n_days
        annualized_return = (1 + total_return) ** ann_factor - 1
        # Sanity cap: if annualized return exceeds 500%, it's almost certainly
        # a data artifact (e.g. sparse price history for some holdings)
        if annualized_return is not None and abs(annualized_return) > 5.0:
            logger.warning("annualized_return %.1f%% exceeds sanity cap for %d-day window, capping",
                           annualized_return * 100, n_days)
            annualized_return = min(max(annualized_return, -0.99), 5.0)
    elif total_return > -1:
        # Less than 30 days — show total return only, skip annualization
        annualized_return = None
    else:
        annualized_return = None

    # ── Annualized risk metrics: require ≥ 30 days (same guard as annualized_return) ──
    if n_days >= 30:
        rf_daily = _mean(bench_daily) if bench_daily else 0.0
        excess = [r - rf_daily for r in daily_rets]
        excess_std = _std(excess)
        sharpe = _safe_div(_mean(excess) * math.sqrt(252), excess_std)

        downside = [min(r, 0.0) for r in excess]
        downside_std = _std(downside) if any(d < 0 for d in downside) else None
        sortino = (
            _safe_div(_mean(excess) * math.sqrt(252), downside_std)
            if downside_std and downside_std > 0
            else None
        )

        daily_std = _std(daily_rets)
        volatility = daily_std * math.sqrt(252) if daily_std > 0 else None
    else:
        sharpe = None
        sortino = None
        volatility = None

    # Max drawdown
    peak = nav_values[0]
    max_dd = 0.0
    for v in nav_values:
        if v > peak:
            peak = v
        dd = (v - peak) / peak if peak > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Beta and Alpha vs benchmark
    # Use min(len) instead of exact match to tolerate date gaps (review issue #5)
    beta: float | None = None
    alpha: float | None = None
    n_common = min(len(bench_daily), len(daily_rets)) if bench_daily else 0
    if n_common >= 20:
        bd = bench_daily[:n_common]
        dr = daily_rets[:n_common]
        bench_mean = _mean(bd)
        bench_var = _std(bd) ** 2
        if bench_var > 0:
            port_mean = _mean(dr)
            cov = sum((dr[i] - port_mean) * (bd[i] - bench_mean) for i in range(n_common)) / (n_common - 1)
            beta = cov / bench_var
            if annualized_return is not None:
                bench_total = bench_series[-1] if bench_series else 0.0
                if n_days >= 30 and bench_total > -1:
                    bench_ann = (1 + bench_total) ** (365.0 / n_days) - 1
                    alpha = annualized_return - beta * bench_ann
                else:
                    alpha = None

    def _r(v: float | None, decimals: int = 4) -> float | None:
        return round(v, decimals) if v is not None else None

    return {
        "total_return": _r(total_return),
        "annualized_return": _r(annualized_return),
        "sharpe_ratio": _r(sharpe, 2),
        "sortino_ratio": _r(sortino, 2),
        "max_drawdown": _r(max_dd),
        "volatility": _r(volatility),
        "beta": _r(beta, 2),
        "alpha": _r(alpha),
        "mwr": None,
        "twr": _r(total_return),
    }


# ---------------------------------------------------------------------------
# LLM plain-English summary
# ---------------------------------------------------------------------------

def _plain_english_summary(
    metrics: dict,
    positions: list[dict],
    window: str,
    bench_found: list[str],
) -> str:
    try:
        n_holdings = len(positions)
        symbols_preview = ", ".join(p["symbol"] for p in positions[:5])
        if len(positions) > 5:
            symbols_preview += f" and {len(positions) - 5} more"

        bench_text = f" vs {bench_found[0]}" if bench_found else ""
        tr = metrics.get("total_return")
        ar = metrics.get("annualized_return")
        sh = metrics.get("sharpe_ratio")
        dd = metrics.get("max_drawdown")

        metric_summary = (
            f"total_return={tr:.1%}" if tr is not None else "total_return=unknown"
        )
        if ar is not None:
            metric_summary += f", annualized_return={ar:.1%}"
        if sh is not None:
            metric_summary += f", sharpe_ratio={sh:.2f}"
        if dd is not None:
            metric_summary += f", max_drawdown={dd:.1%}"

        result = call_openai_json(
            system=(
                "You are a clear, concise investment analyst. "
                "Explain portfolio performance in plain English for a non-expert investor. "
                "Be specific about the numbers but avoid jargon. "
                "Highlight what is good and what to watch out for. "
                "Use 3-4 sentences maximum."
            ),
            user=(
                f"Portfolio with {n_holdings} holdings ({symbols_preview}). "
                f"Window: {window}{bench_text}. "
                f"Metrics: {metric_summary}. "
                "Summarize performance and explain the most important metric."
            ),
            schema_hint={"plain_english": "string (3-4 sentences)"},
            use_case="advisor_chat",
        )
        return str(result.get("plain_english", ""))
    except (LLMError, Exception) as e:
        logger.warning("Portfolio LLM summary failed: %s", e)
        tr = metrics.get("total_return")
        sh = metrics.get("sharpe_ratio")
        dd = metrics.get("max_drawdown")
        parts = []
        if tr is not None:
            direction = "gained" if tr >= 0 else "lost"
            parts.append(f"Your portfolio {direction} {abs(tr):.1%} over the {window} period.")
        if sh is not None:
            quality = "strong" if sh > 1 else ("moderate" if sh > 0.5 else "below average")
            parts.append(f"Sharpe ratio of {sh:.2f} indicates {quality} risk-adjusted returns.")
        if dd is not None and dd < -0.05:
            parts.append(f"The largest drawdown was {dd:.1%}.")
        return " ".join(parts) if parts else "Performance data computed from historical prices."


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def compute_portfolio_performance(
    account_id: str | None = None,
    user_id: str | None = None,
    window: str = "year",
    region: str | None = None,
    benchmarks: list[str] | None = None,
    include_summary: bool = True,
) -> dict:
    # Phase 7.24/Bug 4 hotfix #3 — do NOT coerce None → DEFAULT_ACCOUNT_ID
    # here. Downstream (_fetch_positions, portfolio_lots filter, etc.)
    # already treats None / "" / "all" as "aggregate across all accounts
    # for this user". The prior coalesce silently converted a caller's
    # intent of "use all my accounts" into "use the 'primary' account",
    # which for demo/CSV users returned an empty position set and broke
    # NAV beta downstream. Callers that explicitly want the legacy
    # fallback behavior should pass the string "primary" themselves.
    if account_id is None or account_id == "" or account_id == "all":
        acct: str | None = None
    else:
        acct = account_id
    uid = user_id or ""
    reg = str(region or "us").strip().lower() or "us"
    n_days = _window_days(window)
    since_date = (datetime.now(timezone.utc) - timedelta(days=n_days)).strftime("%Y-%m-%d")

    # ── TTL cache check ──────────────────────────────────────────────────
    bench_key = ",".join(sorted(benchmarks or BENCHMARK_SYMBOLS))
    cache_key = f"{uid}:{acct or 'all'}:{reg}:{window}:{bench_key}"
    cached = _perf_cache_get(cache_key)
    if cached is not None:
        logger.info("perf cache hit for %s", cache_key)
        return cached

    engine = get_engine()

    with engine.connect() as conn:
        positions = _fetch_positions(conn, account_id=acct, user_id=uid)

        if not positions:
            return {
                "ok": True,
                "window": window,
                "account_id": acct,
                "dates": [],
                "portfolio_nav": [],
                "portfolio_return_series": [],
                "benchmarks": {},
                "metrics": {k: None for k in [
                    "total_return", "annualized_return", "sharpe_ratio", "sortino_ratio",
                    "max_drawdown", "volatility", "beta", "alpha", "mwr", "twr",
                ]},
                "benchmark_symbols_found": [],
                "plain_english": "No positions found. Upload a portfolio CSV to see performance analytics.",
            }

        port_symbols = [p["symbol"] for p in positions]
        bench_symbols = benchmarks if benchmarks is not None else BENCHMARK_SYMBOLS
        all_symbols = list({*port_symbols, *bench_symbols})

        price_series = _fetch_price_series(conn, symbols=all_symbols, region=reg, since_date=since_date)

        # Ensure benchmarks have a starting price even for short windows (weekends/holidays)
        bench_since = (datetime.strptime(since_date, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d")
        bench_extra = _fetch_price_series(conn, symbols=bench_symbols, region=reg, since_date=bench_since)
        for bsym in bench_symbols:
            if bsym not in price_series or not price_series[bsym]:
                price_series[bsym] = bench_extra.get(bsym, {})
            elif bsym in bench_extra:
                price_series[bsym] = {**bench_extra[bsym], **price_series[bsym]}

        # Pre-fetch lots for MWR (while conn is open)
        _lots_rows = []
        try:
            if acct in (None, "", "all"):
                _lots_rows = conn.execute(text("""
                    SELECT action, qty, price, trade_date
                    FROM portfolio_lots
                    WHERE (user_id = :uid OR user_id IS NULL)
                      AND trade_date >= :since
                    ORDER BY trade_date ASC
                """), {"uid": uid, "since": since_date}).mappings().all()
            else:
                _lots_rows = conn.execute(text("""
                    SELECT action, qty, price, trade_date
                    FROM portfolio_lots
                    WHERE account_id = :acct
                      AND (user_id = :uid OR user_id IS NULL)
                      AND trade_date >= :since
                    ORDER BY trade_date ASC
                """), {"acct": acct, "uid": uid, "since": since_date}).mappings().all()
        except Exception:
            pass  # table may not exist

    # Build portfolio NAV series
    port_prices = {sym: price_series.get(sym, {}) for sym in port_symbols}
    dates, nav_values = _build_nav_series(positions, port_prices)

    if not dates:
        return {
            "ok": True,
            "window": window,
            "account_id": acct,
            "dates": [],
            "portfolio_nav": [],
            "portfolio_return_series": [],
            "benchmarks": {},
            "metrics": {k: None for k in [
                "total_return", "annualized_return", "sharpe_ratio", "sortino_ratio",
                "max_drawdown", "volatility", "beta", "alpha", "mwr", "twr",
            ]},
            "benchmark_symbols_found": [],
            "plain_english": (
                "No historical price data found for your holdings in this region. "
                "Run a market-data sync or switch to a region with coverage."
            ),
        }

    port_return_series = _return_series(nav_values)

    # Benchmark series
    benchmark_series: dict[str, list[float]] = {}
    bench_found: list[str] = []
    for bsym in bench_symbols:
        series = _benchmark_return_series(price_series, bsym, dates)
        if series:
            benchmark_series[bsym] = series
            bench_found.append(bsym)

    # Primary benchmark for risk metrics — use first found
    primary_bench = benchmark_series.get(bench_found[0], []) if bench_found else []

    # Use calendar days (not trading-day count) for annualisation.
    # len(dates) gives ~252 trading days/year, which would over-annualise.
    if len(dates) >= 2:
        _d0 = datetime.strptime(dates[0], "%Y-%m-%d")
        _d1 = datetime.strptime(dates[-1], "%Y-%m-%d")
        calendar_days = max((_d1 - _d0).days, 1)
    else:
        calendar_days = max(len(dates), 1)

    metrics = _compute_metrics(
        nav_values=nav_values,
        return_series=port_return_series,
        bench_series=primary_bench,
        n_days=calendar_days,
    )

    # Compute MWR from lots + NAV.
    # XIRR returns an annualized rate; de-annualize to a cumulative return
    # for the actual window so it's comparable to the cumulative TWR shown
    # alongside it (e.g. 14.5% TWR vs 70.9% MWR was confusing when both
    # represent the same ~3-month period — the gap was annualization, not
    # a real difference in money-weighted performance).
    mwr_annualized = _compute_mwr_from_rows(
        lots_rows=_lots_rows,
        start_nav=nav_values[0] if nav_values else 0,
        end_nav=nav_values[-1] if nav_values else 0,
        start_date_str=dates[0] if dates else since_date,
        end_date_str=dates[-1] if dates else since_date,
    )
    if mwr_annualized is not None and len(dates) >= 2:
        try:
            _d0 = datetime.strptime(dates[0], "%Y-%m-%d")
            _d1 = datetime.strptime(dates[-1], "%Y-%m-%d")
            period_days = max((_d1 - _d0).days, 1)
            mwr_cumulative = (1 + mwr_annualized) ** (period_days / 365.25) - 1
            metrics["mwr"] = round(mwr_cumulative, 4)
            metrics["mwr_annualized"] = round(mwr_annualized, 4)
        except Exception:
            metrics["mwr"] = round(mwr_annualized, 4)
            metrics["mwr_annualized"] = round(mwr_annualized, 4)
    else:
        metrics["mwr"] = round(mwr_annualized, 4) if mwr_annualized is not None else None
        metrics["mwr_annualized"] = round(mwr_annualized, 4) if mwr_annualized is not None else None

    plain_english = _plain_english_summary(metrics, positions, window, bench_found) if include_summary else ""

    # Build benchmark NAV series (scale return series to portfolio starting NAV)
    benchmark_nav: dict[str, list[float]] = {}
    start_nav = nav_values[0] if nav_values else 0
    for bsym, ret_series in benchmark_series.items():
        benchmark_nav[bsym] = [round(start_nav * (1 + r), 2) for r in ret_series]

    result = {
        "ok": True,
        "window": window,
        "account_id": acct,
        "dates": dates,
        "portfolio_nav": nav_values,
        "portfolio_return_series": port_return_series,
        "benchmarks": benchmark_series,
        "benchmark_nav": benchmark_nav,
        "metrics": metrics,
        "benchmark_symbols_found": bench_found,
        "plain_english": plain_english,
        "data_start": dates[0] if dates else None,
        "data_limited": len(dates) > 0 and n_days > calendar_days + 30,
    }
    _perf_cache_set(cache_key, result)
    return result


# ---------------------------------------------------------------------------
# Portfolio chat analytics
# ---------------------------------------------------------------------------

def portfolio_chat_response(
    query: str,
    account_id: str | None = None,
    user_id: str | None = None,
    window: str = "year",
    region: str | None = None,
) -> dict:
    """
    LLM-driven analytics: interpret a plain-English query about the portfolio
    and return the relevant metric, chart focus, and explanation.
    """
    # Phase 7.24/Bug 4 hotfix #3 — mirror of compute_portfolio_performance: do
    # NOT coerce None → DEFAULT_ACCOUNT_ID here. Aggregate-all is the correct
    # default for a user-scoped question.
    if account_id is None or account_id == "" or account_id == "all":
        acct: str | None = None
    else:
        acct = account_id
    uid = user_id or ""
    reg = str(region or "us").strip().lower() or "us"

    engine = get_engine()
    with engine.connect() as conn:
        positions = _fetch_positions(conn, account_id=acct, user_id=uid)

    # Build a brief context summary
    n_holdings = len(positions)
    symbols_preview = ", ".join(p["symbol"] for p in positions[:8])
    if len(positions) > 8:
        symbols_preview += f" + {len(positions) - 8} more"

    context = (
        f"Portfolio: {n_holdings} holdings ({symbols_preview}). "
        f"Current view: {window} window. Region: {reg}. "
        f"Available benchmarks: SPY, QQQ, IWM, GLD, AGG."
    )

    try:
        result = call_openai_json(
            system=(
                "You are a portfolio analytics assistant. "
                "Given a user's portfolio context and question: "
                "1) Identify which metric or chart they want to understand. "
                "2) Give a concise plain-English explanation (2-3 sentences). "
                "3) If the question implies a view change (time period, benchmark comparison, "
                "holdings filter, or chart metric), include the relevant action fields. "
                "Only set action fields when clearly implied by the question. "
                "Do not give investment advice — only explain metrics and update the view."
            ),
            user=(
                f"Portfolio context: {context}\n"
                f"User question: {query}\n"
                "Respond with:\n"
                "- metric_focus (one of: sharpe_ratio, max_drawdown, volatility, beta, alpha, "
                "total_return, annualized_return, allocation, gainers, losers, sortino_ratio, mwr, twr, general)\n"
                "- explanation (2-3 sentences plain English)\n"
                "- data_note (optional)\n"
                "- actions (optional object with view-update commands)"
            ),
            schema_hint={
                "metric_focus": "string (one of the metrics listed)",
                "explanation": "string (2-3 sentences plain English)",
                "data_note": "string (optional: what data is needed to answer fully)",
                "actions": {
                    "window": "optional string — one of: month, year, 3y, 5y, all — only when user asks for a time period change",
                    "benchmarks": "optional list of strings — from: SPY, QQQ, IWM, GLD, AGG — only when user asks to compare to an index",
                    "focus": "optional string — one of: allocation, gainers, losers, risk — only when user asks to filter or sort holdings",
                    "chart_metric": "optional string — 'return' (cumulative % TWR-based) or 'nav' (portfolio value in $) — only when user asks to change what the chart shows",
                },
            },
            use_case="advisor_chat",
        )
        return {
            "ok": True,
            "metric_focus": result.get("metric_focus", "general"),
            "explanation": result.get("explanation", ""),
            "data_note": result.get("data_note", ""),
            "actions": result.get("actions") or {},
        }
    except (LLMError, Exception) as e:
        logger.warning("Portfolio chat LLM failed: %s", e)
        return {
            "ok": True,
            "metric_focus": "general",
            "explanation": (
                "I couldn't generate a specific response right now. "
                "Try asking about your Sharpe ratio, max drawdown, returns, or top holdings."
            ),
            "data_note": "",
            "actions": {},
        }
