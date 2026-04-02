# app/engines/etf_analysis_engine.py
"""ETF Analysis Engine — compute ETF-native metrics.

ETFs need fundamentally different analysis than stocks:
- Stocks: earnings, XBRL filings, forensic, valuation (DCF/comps), consensus
- ETFs: expense ratio, holdings breakdown, sector/country allocation,
  tracking error, constituent quality, AUM, yield, performance vs benchmark

This engine computes all ETF-specific metrics and stores them in the
etf_analysis table, parallel to analyst_rankings for stocks.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ETF_ANALYSIS_ENABLED = os.getenv("ETF_ANALYSIS_ENABLED", "1").lower() in ("1", "true", "yes")

# Category average expense ratios (basis points) for scoring context
_CATEGORY_AVG_EXPENSE: dict[str, float] = {
    "equity": 0.0020,       # 0.20%
    "fixed_income": 0.0015, # 0.15%
    "alternatives": 0.0040, # 0.40%
    "cash": 0.0010,         # 0.10%
}

# Benchmark symbols by asset class
_BENCHMARK: dict[str, str] = {
    "equity": "SPY",
    "fixed_income": "AGG",
    "alternatives": "GLD",
    "cash": "BIL",
}

RISK_FREE_RATE = 0.045  # ~4.5% annual


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def run_etf_analysis(symbol: str, region: str = "us") -> dict:
    """Run full ETF analysis for a symbol. Always returns {"ok": bool, ...}."""
    if not ETF_ANALYSIS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        from .etf_constituents_engine import is_etf, fetch_etf_holdings, refresh_etf_constituents

        sym = symbol.upper()

        if not is_etf(sym):
            return {"ok": False, "error": f"{sym} is not a known ETF"}

        # Ensure fresh constituents
        holdings = fetch_etf_holdings(sym)
        if not holdings:
            refresh_etf_constituents(sym, region)
            holdings = fetch_etf_holdings(sym)

        eng = get_engine()
        with eng.connect() as conn:
            # Metadata from etf_reference
            meta = _fetch_etf_metadata(conn, sym)
            asset_class = (meta.get("asset_class") or "equity").lower().strip()

            # Sector/country weightings (FMP first, fallback to constituent data)
            sector_weights = _fetch_sector_weights(sym, holdings=holdings, conn=conn)
            country_weights = _fetch_country_weights(sym)

            # Fresh AUM + dividend yield from FMP company profile
            # (the /information ETF endpoint returns 404 on Starter plan,
            #  but company profile works for ETFs and gives marketCap=AUM)
            live = _fetch_live_etf_data(sym)
            if live:
                if live.get("aum") is not None:
                    meta["aum"] = live["aum"]
                if live.get("dividend_yield") is not None:
                    meta["dividend_yield"] = live["dividend_yield"]

            # Holdings metrics
            holdings_metrics = _compute_holdings_metrics(holdings or [])

            # Constituent quality (aggregate screen_results scores of underlying)
            quality_metrics = _compute_constituent_quality(holdings or [], conn)

            # Performance from market_price_daily
            perf_metrics = _compute_performance(sym, asset_class, conn)

            # Composite score
            expense = meta.get("expense_ratio")
            cat_avg_expense = _CATEGORY_AVG_EXPENSE.get(asset_class, 0.0020)

            score, rating = _compute_etf_score(
                expense_ratio=expense,
                cat_avg_expense=cat_avg_expense,
                sharpe=perf_metrics.get("sharpe_ratio"),
                return_1y=perf_metrics.get("return_1y"),
                holdings_hhi=holdings_metrics.get("holdings_hhi", 10000),
                avg_quality=quality_metrics.get("avg_quality_score"),
                aum=meta.get("aum"),
            )

            # Flags
            flags = _generate_etf_flags(
                expense_ratio=expense,
                cat_avg_expense=cat_avg_expense,
                top10_weight=holdings_metrics.get("top10_weight", 0),
                tracking_error=perf_metrics.get("tracking_error"),
                holdings_count=holdings_metrics.get("holdings_count", 0),
                avg_quality=quality_metrics.get("avg_quality_score"),
                asset_class=asset_class,
            )

            # Try yfinance for fresher top holdings + total holdings count
            top_holdings_display = (holdings or [])[:15]
            total_holdings_count = None
            try:
                from ..integrations.yfinance_adapter import get_etf_top_holdings, get_etf_fund_info
                yf_holdings = get_etf_top_holdings(sym)
                if yf_holdings:
                    log.info("run_etf_analysis(%s): got %d holdings from yfinance", sym, len(yf_holdings))
                    top_holdings_display = yf_holdings
                yf_info = get_etf_fund_info(sym)
                if yf_info and yf_info.get("total_holdings"):
                    total_holdings_count = yf_info["total_holdings"]
                    log.info("run_etf_analysis(%s): total holdings = %d", sym, total_holdings_count)
            except Exception as e:
                log.warning("run_etf_analysis(%s) yfinance holdings failed: %s", sym, e)

            # Build result
            result = {
                "ok": True,
                "symbol": sym,
                "region": region,
                "asset_class": asset_class,
                "category": meta.get("industry") or meta.get("sector") or asset_class,
                "expense_ratio": expense,
                "expense_ratio_category_avg": cat_avg_expense,
                "aum": meta.get("aum"),
                "dividend_yield": meta.get("dividend_yield"),
                **holdings_metrics,
                "sector_weights_json": sector_weights,
                "country_weights_json": country_weights,
                "top_holdings_json": top_holdings_display,
                **perf_metrics,
                **quality_metrics,
                "etf_score": score,
                "etf_rating": rating,
                "flags_json": flags,
            }

            # Persist
            _persist(conn, sym, region, result)

            # Update etf_reference with fresh AUM/yield/total_holdings so seed stays current
            _update_etf_reference(
                conn, sym,
                aum=meta.get("aum"),
                dividend_yield=meta.get("dividend_yield"),
                total_holdings=total_holdings_count,
            )

            conn.commit()

        return result

    except Exception as e:
        log.exception("run_etf_analysis(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e)}


def fetch_etf_analysis(symbol: str, region: str = "us") -> dict | None:
    """Read latest ETF analysis from DB. Returns dict or None. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT * FROM etf_analysis
                    WHERE symbol = :sym AND region = :reg
                    ORDER BY run_ts DESC LIMIT 1
                """),
                {"sym": symbol.upper(), "reg": region},
            ).fetchone()
        if not row:
            return None
        d = dict(row._mapping)
        # Parse JSON columns
        for jcol in ("sector_weights_json", "country_weights_json", "top_holdings_json", "flags_json"):
            val = d.get(jcol)
            if isinstance(val, str):
                try:
                    d[jcol] = json.loads(val)
                except Exception:
                    d[jcol] = []
        return d
    except Exception as e:
        log.warning("fetch_etf_analysis(%s) failed: %s", symbol, e)
        return None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _fetch_etf_metadata(conn, symbol: str) -> dict:
    """Read metadata from etf_reference table.

    Note: etf_reference stores expense_ratio as a percentage (e.g., 0.06 = 0.06%)
    and dividend_yield as a percentage (e.g., 3.4 = 3.4%).  The analysis engine
    works in decimal fractions (0.0006, 0.034) so we normalize here.
    """
    row = conn.execute(
        text("SELECT * FROM etf_reference WHERE UPPER(symbol) = :sym LIMIT 1"),
        {"sym": symbol.upper()},
    ).fetchone()
    if not row:
        return {}
    meta = dict(row._mapping)

    # Normalize expense_ratio from percentage to decimal (0.06 → 0.0006)
    er = meta.get("expense_ratio")
    if er is not None:
        # etf_reference stores as percentage (0.06 = 0.06%); if > 0.01, it's in pct form
        if er > 0.01:
            meta["expense_ratio"] = round(er / 100, 6)

    # Normalize dividend_yield from percentage to decimal (3.4 → 0.034)
    dy = meta.get("dividend_yield")
    if dy is not None:
        if dy > 0.5:  # if > 0.5, stored as percentage (3.4% not 0.034)
            meta["dividend_yield"] = round(dy / 100, 6)

    return meta


def _fetch_sector_weights(symbol: str, holdings: list[dict] | None = None, conn=None) -> list[dict]:
    """Fetch sector allocation — yfinance primary, FMP fallback, constituent-derived last resort."""
    # Try yfinance first (free, 11 sectors, live)
    try:
        from ..integrations.yfinance_adapter import get_etf_sector_weights
        yf_sectors = get_etf_sector_weights(symbol)
        if yf_sectors:
            log.info("_fetch_sector_weights(%s): got %d sectors from yfinance", symbol, len(yf_sectors))
            return yf_sectors
    except Exception as e:
        log.warning("_fetch_sector_weights(%s) yfinance failed: %s", symbol, e)

    # FMP fallback (for future plan upgrade — currently returns 404)
    try:
        from ..integrations.fmp import get_etf_sector_weighting
        data = get_etf_sector_weighting(symbol)
        if data:
            result = []
            for item in data:
                sector = item.get("sector", "")
                wp = item.get("weightPercentage", "0")
                try:
                    pct = float(str(wp).replace("%", "").strip())
                except (ValueError, TypeError):
                    pct = 0.0
                if sector and pct > 0:
                    result.append({"sector": sector, "weight_pct": round(pct, 2)})
            if result:
                return sorted(result, key=lambda x: -x["weight_pct"])
    except Exception as e:
        log.warning("_fetch_sector_weights(%s) FMP failed: %s", symbol, e)

    # Fallback: derive from constituents + screen_results sectors
    if holdings and conn:
        try:
            syms = [str(h.get("symbol") or "").upper() for h in holdings if h.get("symbol")][:100]
            if not syms:
                return []
            placeholders = ", ".join(f":s{i}" for i in range(len(syms)))
            params = {f"s{i}": s for i, s in enumerate(syms)}
            rows = conn.execute(
                text(f"""
                    SELECT symbol, sector FROM screen_results
                    WHERE symbol IN ({placeholders})
                      AND run_ts = (SELECT MAX(run_ts) FROM screen_results)
                      AND sector IS NOT NULL
                """),
                params,
            ).mappings().all()
            if rows:
                # Build weight-by-sector using constituent weights
                weight_map = {str(h.get("symbol") or "").upper(): float(h.get("weight_pct") or 0)
                              for h in holdings}
                sector_totals: dict[str, float] = {}
                for r in rows:
                    sec = r["sector"]
                    w = weight_map.get(r["symbol"], 0)
                    sector_totals[sec] = sector_totals.get(sec, 0) + w
                total = sum(sector_totals.values())
                if total > 0:
                    result = [{"sector": s, "weight_pct": round(w / total * 100, 2)}
                              for s, w in sector_totals.items() if w > 0]
                    return sorted(result, key=lambda x: -x["weight_pct"])
        except Exception as e:
            log.warning("_fetch_sector_weights(%s) fallback failed: %s", symbol, e)

    return []


def _fetch_country_weights(symbol: str) -> list[dict]:
    """Fetch geographic allocation from FMP."""
    try:
        from ..integrations.fmp import get_etf_country_weighting
        data = get_etf_country_weighting(symbol)
        if not data:
            return []
        result = []
        for item in data:
            country = item.get("country", "")
            wp = item.get("weightPercentage", "0")
            try:
                pct = float(str(wp).replace("%", "").strip())
            except (ValueError, TypeError):
                pct = 0.0
            if country and pct > 0:
                result.append({"country": country, "weight_pct": round(pct, 2)})
        return sorted(result, key=lambda x: -x["weight_pct"])
    except Exception as e:
        log.warning("_fetch_country_weights(%s) failed: %s", symbol, e)
        return []


def _fetch_live_etf_data(symbol: str) -> dict | None:
    """Fetch fresh AUM and dividend yield from FMP company profile.

    The dedicated FMP ETF endpoints (/information, /etf-holder) return 404 on
    the Starter plan. But the company profile endpoint works for ETFs and gives:
    - marketCap = AUM for ETFs
    - lastDividend / price = dividend yield
    """
    try:
        from ..integrations.fmp import get_company_profile
        profile = get_company_profile(symbol)
        if not profile:
            return None

        result: dict = {}

        # marketCap == AUM for ETFs
        mc = profile.get("marketCap")
        if mc is not None:
            result["aum"] = float(mc)

        # Compute dividend yield from lastDividend / price
        last_div = profile.get("lastDividend")
        price = profile.get("price")
        if last_div and price and price > 0:
            result["dividend_yield"] = round(float(last_div) / float(price), 4)

        return result if result else None
    except Exception as e:
        log.warning("_fetch_live_etf_data(%s) failed: %s", symbol, e)
        return None


def _compute_holdings_metrics(holdings: list[dict]) -> dict:
    """Compute holdings concentration metrics."""
    if not holdings:
        return {"holdings_count": 0, "top10_weight": 0.0, "holdings_hhi": 10000}

    weights = [float(h.get("weight_pct") or 0) for h in holdings if float(h.get("weight_pct") or 0) > 0]
    weights.sort(reverse=True)

    total_w = sum(weights)
    if total_w <= 0:
        return {"holdings_count": 0, "top10_weight": 0.0, "holdings_hhi": 10000}

    # Normalize weights to fractions
    norm = [w / total_w for w in weights]
    top10 = sum(norm[:10]) * 100
    hhi = round(sum(w ** 2 for w in norm) * 10000)

    return {
        "holdings_count": len(weights),
        "top10_weight": round(top10, 1),
        "holdings_hhi": hhi,
    }


def _compute_constituent_quality(holdings: list[dict], conn) -> dict:
    """Aggregate quality/growth/value/momentum scores from screen_results for underlying holdings."""
    if not holdings:
        return {
            "avg_quality_score": None, "avg_growth_score": None,
            "avg_value_score": None, "avg_momentum_score": None,
            "pct_holdings_scored": 0.0,
        }

    # Get top 50 holdings by weight
    top_holdings = sorted(holdings, key=lambda h: float(h.get("weight_pct") or 0), reverse=True)[:50]
    symbols = [str(h.get("symbol") or "").upper() for h in top_holdings if h.get("symbol")]
    if not symbols:
        return {
            "avg_quality_score": None, "avg_growth_score": None,
            "avg_value_score": None, "avg_momentum_score": None,
            "pct_holdings_scored": 0.0,
        }

    placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
    params = {f"s{i}": s for i, s in enumerate(symbols)}

    try:
        rows = conn.execute(
            text(f"""
                SELECT symbol, score_quality, score_growth, score_value, score_momentum
                FROM screen_results
                WHERE symbol IN ({placeholders})
                  AND run_ts = (SELECT MAX(run_ts) FROM screen_results)
            """),
            params,
        ).mappings().all()
    except Exception:
        return {
            "avg_quality_score": None, "avg_growth_score": None,
            "avg_value_score": None, "avg_momentum_score": None,
            "pct_holdings_scored": 0.0,
        }

    if not rows:
        return {
            "avg_quality_score": None, "avg_growth_score": None,
            "avg_value_score": None, "avg_momentum_score": None,
            "pct_holdings_scored": 0.0,
        }

    scores = {"quality": [], "growth": [], "value": [], "momentum": []}
    for r in rows:
        for key in scores:
            v = r.get(f"score_{key}")
            if v is not None:
                scores[key].append(float(v))

    def _avg(lst: list[float]) -> float | None:
        return round(sum(lst) / len(lst), 3) if lst else None

    return {
        "avg_quality_score": _avg(scores["quality"]),
        "avg_growth_score": _avg(scores["growth"]),
        "avg_value_score": _avg(scores["value"]),
        "avg_momentum_score": _avg(scores["momentum"]),
        "pct_holdings_scored": round(len(rows) / len(symbols) * 100, 1) if symbols else 0.0,
    }


def _compute_performance(symbol: str, asset_class: str, conn) -> dict:
    """Compute return and risk metrics from market_price_daily."""
    result: dict[str, Any] = {
        "return_1m": None, "return_3m": None, "return_1y": None, "return_3y_ann": None,
        "volatility_1y": None, "max_drawdown_1y": None,
        "tracking_error": None, "sharpe_ratio": None,
    }

    benchmark = _BENCHMARK.get(asset_class, "SPY")

    try:
        # Fetch up to 3 years of daily prices for ETF and benchmark
        since = (datetime.now(timezone.utc) - timedelta(days=1100)).strftime("%Y-%m-%d")
        rows = conn.execute(
            text("""
                SELECT symbol, ts, close
                FROM market_price_daily
                WHERE symbol IN (:sym, :bench)
                  AND region = 'us'
                  AND ts >= :since
                ORDER BY ts ASC
            """),
            {"sym": symbol, "bench": benchmark, "since": since},
        ).mappings().all()

        if not rows:
            return result

        # Build price series
        prices: dict[str, dict[str, float]] = {}
        for r in rows:
            s = r["symbol"]
            if s not in prices:
                prices[s] = {}
            prices[s][str(r["ts"])[:10]] = float(r["close"])

        etf_prices = prices.get(symbol, {})
        bench_prices = prices.get(benchmark, {})

        if len(etf_prices) < 20:
            return result

        # Sort dates
        dates = sorted(etf_prices.keys())
        closes = [etf_prices[d] for d in dates]

        # Returns
        if len(closes) >= 22:
            result["return_1m"] = round((closes[-1] / closes[-22] - 1), 4)
        if len(closes) >= 63:
            result["return_3m"] = round((closes[-1] / closes[-63] - 1), 4)
        if len(closes) >= 252:
            result["return_1y"] = round((closes[-1] / closes[-252] - 1), 4)
        if len(closes) >= 756:
            r3y = closes[-1] / closes[-756] - 1
            result["return_3y_ann"] = round((1 + r3y) ** (1 / 3) - 1, 4)

        # Daily returns for volatility
        daily_returns = [(closes[i] / closes[i - 1] - 1) for i in range(1, len(closes)) if closes[i - 1] > 0]

        # 1Y volatility and Sharpe
        returns_1y = daily_returns[-252:] if len(daily_returns) >= 252 else daily_returns
        if len(returns_1y) >= 20:
            mean_r = sum(returns_1y) / len(returns_1y)
            var_r = sum((r - mean_r) ** 2 for r in returns_1y) / (len(returns_1y) - 1)
            vol = math.sqrt(var_r) * math.sqrt(252)
            result["volatility_1y"] = round(vol, 4)

            ann_return = result.get("return_1y") or (mean_r * 252)
            if vol > 0:
                result["sharpe_ratio"] = round((ann_return - RISK_FREE_RATE) / vol, 2)

        # Max drawdown (1Y)
        peak = closes[0]
        max_dd = 0.0
        lookback = closes[-252:] if len(closes) >= 252 else closes
        peak = lookback[0]
        for p in lookback:
            if p > peak:
                peak = p
            dd = (p - peak) / peak if peak > 0 else 0
            if dd < max_dd:
                max_dd = dd
        result["max_drawdown_1y"] = round(max_dd, 4)

        # Tracking error vs benchmark (1Y)
        if bench_prices and len(dates) >= 252:
            common_dates = [d for d in dates[-252:] if d in bench_prices and d in etf_prices]
            if len(common_dates) >= 20:
                etf_rets = []
                bench_rets = []
                for i in range(1, len(common_dates)):
                    d0, d1 = common_dates[i - 1], common_dates[i]
                    er = etf_prices[d1] / etf_prices[d0] - 1
                    br = bench_prices[d1] / bench_prices[d0] - 1
                    etf_rets.append(er)
                    bench_rets.append(br)

                diffs = [e - b for e, b in zip(etf_rets, bench_rets)]
                mean_diff = sum(diffs) / len(diffs)
                var_diff = sum((d - mean_diff) ** 2 for d in diffs) / (len(diffs) - 1)
                te = math.sqrt(var_diff) * math.sqrt(252)
                result["tracking_error"] = round(te, 4)

    except Exception as e:
        log.warning("_compute_performance(%s) failed: %s", symbol, e)

    return result


def _compute_etf_score(
    expense_ratio: float | None,
    cat_avg_expense: float,
    sharpe: float | None,
    return_1y: float | None,
    holdings_hhi: float,
    avg_quality: float | None,
    aum: float | None,
) -> tuple[float, str]:
    """Compute composite ETF score (0-100) and rating."""
    score = 0.0

    # Expense efficiency: 25 pts (lower = better)
    if expense_ratio is not None and cat_avg_expense > 0:
        ratio = expense_ratio / cat_avg_expense
        if ratio <= 0.2:
            score += 25
        elif ratio <= 0.5:
            score += 22
        elif ratio <= 1.0:
            score += 18
        elif ratio <= 1.5:
            score += 12
        elif ratio <= 2.0:
            score += 6
        else:
            score += 2
    else:
        score += 12  # neutral if unknown

    # Performance: 25 pts
    if sharpe is not None:
        if sharpe >= 1.5:
            score += 25
        elif sharpe >= 1.0:
            score += 21
        elif sharpe >= 0.5:
            score += 16
        elif sharpe >= 0.0:
            score += 10
        else:
            score += 4
    elif return_1y is not None:
        if return_1y >= 0.15:
            score += 22
        elif return_1y >= 0.05:
            score += 16
        elif return_1y >= 0:
            score += 10
        else:
            score += 4
    else:
        score += 10

    # Diversification: 20 pts (lower HHI = better)
    if holdings_hhi <= 200:
        score += 20
    elif holdings_hhi <= 500:
        score += 17
    elif holdings_hhi <= 1000:
        score += 13
    elif holdings_hhi <= 2000:
        score += 8
    else:
        score += 3

    # Constituent quality: 20 pts
    if avg_quality is not None:
        score += min(20, round(avg_quality * 20))
    else:
        score += 10

    # Size/liquidity: 10 pts
    if aum is not None:
        if aum >= 50e9:
            score += 10
        elif aum >= 10e9:
            score += 8
        elif aum >= 1e9:
            score += 6
        elif aum >= 100e6:
            score += 4
        else:
            score += 2
    else:
        score += 5

    score = round(min(100, max(0, score)), 1)

    if score >= 80:
        rating = "Strong"
    elif score >= 60:
        rating = "Good"
    elif score >= 40:
        rating = "Average"
    else:
        rating = "Weak"

    return score, rating


def _generate_etf_flags(
    expense_ratio: float | None,
    cat_avg_expense: float,
    top10_weight: float,
    tracking_error: float | None,
    holdings_count: int,
    avg_quality: float | None,
    asset_class: str,
) -> list[dict]:
    """Generate ETF-specific risk/opportunity flags."""
    flags: list[dict] = []

    # Expense ratio
    if expense_ratio is not None and cat_avg_expense > 0:
        ratio = expense_ratio / cat_avg_expense
        if ratio > 2.5:
            flags.append({
                "level": "red",
                "message": f"Expense ratio ({expense_ratio*100:.2f}%) is {ratio:.1f}x the category average ({cat_avg_expense*100:.2f}%)",
            })
        elif ratio > 1.5:
            flags.append({
                "level": "yellow",
                "message": f"Expense ratio ({expense_ratio*100:.2f}%) is above category average ({cat_avg_expense*100:.2f}%)",
            })
        elif ratio <= 0.5:
            flags.append({
                "level": "green",
                "message": f"Very low expense ratio ({expense_ratio*100:.2f}%) vs category average ({cat_avg_expense*100:.2f}%)",
            })

    # Holdings concentration
    if top10_weight > 70:
        flags.append({
            "level": "yellow",
            "message": f"Concentrated: top 10 holdings are {top10_weight:.0f}% of the fund",
        })
    elif holdings_count > 100:
        flags.append({
            "level": "green",
            "message": f"Well diversified with {holdings_count} holdings",
        })

    # Tracking error (only for index/equity ETFs)
    if tracking_error is not None and asset_class in ("equity",):
        if tracking_error > 0.05:
            flags.append({
                "level": "yellow",
                "message": f"Tracking error of {tracking_error*100:.1f}% — may deviate from benchmark",
            })
        elif tracking_error < 0.01:
            flags.append({
                "level": "green",
                "message": f"Tight benchmark tracking (TE: {tracking_error*100:.2f}%)",
            })

    # Constituent quality
    if avg_quality is not None:
        if avg_quality >= 0.7:
            flags.append({
                "level": "green",
                "message": f"Strong underlying quality — avg quality score {avg_quality:.2f}",
            })
        elif avg_quality < 0.3:
            flags.append({
                "level": "yellow",
                "message": f"Below-average underlying quality — avg quality score {avg_quality:.2f}",
            })

    return flags


def _update_etf_reference(
    conn, symbol: str,
    aum: float | None = None,
    dividend_yield: float | None = None,
    total_holdings: int | None = None,
) -> None:
    """Update etf_reference with live data so seed values stay current.

    AUM and dividend_yield are stored back in the original etf_reference format:
    - dividend_yield as percentage (0.034 → 3.4)
    """
    updates = []
    params: dict[str, Any] = {"sym": symbol.upper()}

    if aum is not None:
        updates.append("aum = :aum")
        params["aum"] = aum

    if dividend_yield is not None:
        # Convert back to percentage form for etf_reference (0.034 → 3.4)
        updates.append("dividend_yield = :dy")
        params["dy"] = round(dividend_yield * 100, 2) if dividend_yield < 1 else dividend_yield

    if total_holdings is not None:
        updates.append("total_holdings = :th")
        params["th"] = total_holdings

    if not updates:
        return

    try:
        conn.execute(
            text(f"UPDATE etf_reference SET {', '.join(updates)} WHERE UPPER(symbol) = :sym"),
            params,
        )
    except Exception as e:
        log.warning("_update_etf_reference(%s) failed: %s", symbol, e)


def _persist(conn, symbol: str, region: str, data: dict) -> None:
    """Write ETF analysis results to DB."""
    now = datetime.now(timezone.utc).isoformat()

    conn.execute(
        text("""
            INSERT INTO etf_analysis (
                symbol, region, run_ts,
                asset_class, category, expense_ratio, expense_ratio_category_avg,
                aum, dividend_yield,
                holdings_count, top10_weight, holdings_hhi,
                sector_weights_json, country_weights_json, top_holdings_json,
                return_1m, return_3m, return_1y, return_3y_ann,
                volatility_1y, max_drawdown_1y, tracking_error, sharpe_ratio,
                avg_quality_score, avg_growth_score, avg_value_score, avg_momentum_score,
                pct_holdings_scored,
                etf_score, etf_rating, flags_json
            ) VALUES (
                :symbol, :region, :run_ts,
                :asset_class, :category, :expense_ratio, :expense_ratio_category_avg,
                :aum, :dividend_yield,
                :holdings_count, :top10_weight, :holdings_hhi,
                :sector_weights_json, :country_weights_json, :top_holdings_json,
                :return_1m, :return_3m, :return_1y, :return_3y_ann,
                :volatility_1y, :max_drawdown_1y, :tracking_error, :sharpe_ratio,
                :avg_quality_score, :avg_growth_score, :avg_value_score, :avg_momentum_score,
                :pct_holdings_scored,
                :etf_score, :etf_rating, :flags_json
            )
        """),
        {
            "symbol": symbol,
            "region": region,
            "run_ts": now,
            "asset_class": data.get("asset_class"),
            "category": data.get("category"),
            "expense_ratio": data.get("expense_ratio"),
            "expense_ratio_category_avg": data.get("expense_ratio_category_avg"),
            "aum": data.get("aum"),
            "dividend_yield": data.get("dividend_yield"),
            "holdings_count": data.get("holdings_count"),
            "top10_weight": data.get("top10_weight"),
            "holdings_hhi": data.get("holdings_hhi"),
            "sector_weights_json": json.dumps(data.get("sector_weights_json") or [], default=str),
            "country_weights_json": json.dumps(data.get("country_weights_json") or [], default=str),
            "top_holdings_json": json.dumps(data.get("top_holdings_json") or [], default=str),
            "return_1m": data.get("return_1m"),
            "return_3m": data.get("return_3m"),
            "return_1y": data.get("return_1y"),
            "return_3y_ann": data.get("return_3y_ann"),
            "volatility_1y": data.get("volatility_1y"),
            "max_drawdown_1y": data.get("max_drawdown_1y"),
            "tracking_error": data.get("tracking_error"),
            "sharpe_ratio": data.get("sharpe_ratio"),
            "avg_quality_score": data.get("avg_quality_score"),
            "avg_growth_score": data.get("avg_growth_score"),
            "avg_value_score": data.get("avg_value_score"),
            "avg_momentum_score": data.get("avg_momentum_score"),
            "pct_holdings_scored": data.get("pct_holdings_scored"),
            "etf_score": data.get("etf_score"),
            "etf_rating": data.get("etf_rating"),
            "flags_json": json.dumps(data.get("flags_json") or [], default=str),
        },
    )
