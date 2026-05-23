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
from .treasury_yield import compute_rate_sensitivity, get_current_yield_curve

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

# Credit quality scoring for composite/weighting
_CREDIT_SCORE: dict[str, int] = {
    "AAA": 10, "AA+": 9, "AA": 8, "AA-": 7,
    "A+": 6, "A": 5, "A-": 4,
    "BBB+": 3, "BBB": 2, "BBB-": 1,
    "BB+": 0, "BB": -1, "BB-": -2,
    "B+": -3, "B": -4, "B-": -5,
    "CCC": -7, "CC": -8, "C": -9, "D": -10,
}

# Tenor → approximate years for matching treasury duration
_TENOR_YEARS: dict[str, float] = {
    "1M": 0.083, "3M": 0.25, "6M": 0.5, "1Y": 1, "2Y": 2,
    "3Y": 3, "5Y": 5, "7Y": 7, "10Y": 10, "20Y": 20, "30Y": 30,
}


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

            # Bond-specific metrics (only for fixed_income ETFs)
            bond_metrics: dict[str, Any] = {}
            if asset_class == "fixed_income":
                bond_metrics = _compute_bond_metrics(conn, sym, meta)
                # Interest rate sensitivity
                dur = bond_metrics.get("effective_duration")
                if dur and dur > 0:
                    bond_metrics["rate_sensitivity_json"] = compute_rate_sensitivity(dur)
                # Yield spread vs treasury
                ytm = bond_metrics.get("yield_to_maturity")
                bst = bond_metrics.get("bond_sub_type")
                if ytm and dur:
                    bond_metrics["yield_spread_bps"] = _compute_yield_spread(bst, ytm, dur)
                # Risk narrative
                cq = bond_metrics.get("credit_quality")
                bond_metrics["bond_risk_narrative"] = _classify_bond_risk(dur, cq, bst)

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
                bond_metrics=bond_metrics if asset_class == "fixed_income" else None,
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
                # Bond-specific fields (None for non-bond ETFs)
                "effective_duration": bond_metrics.get("effective_duration"),
                "avg_maturity_years": bond_metrics.get("avg_maturity_years"),
                "yield_to_maturity": bond_metrics.get("yield_to_maturity"),
                "avg_coupon": bond_metrics.get("avg_coupon"),
                "credit_quality": bond_metrics.get("credit_quality"),
                "credit_quality_json": bond_metrics.get("credit_quality_json"),
                "maturity_profile_json": bond_metrics.get("maturity_profile_json"),
                "bond_sub_type": bond_metrics.get("bond_sub_type"),
                "rate_sensitivity_json": bond_metrics.get("rate_sensitivity_json"),
                "yield_spread_bps": bond_metrics.get("yield_spread_bps"),
                "bond_risk_narrative": bond_metrics.get("bond_risk_narrative"),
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
        for jcol in ("sector_weights_json", "country_weights_json", "top_holdings_json",
                      "flags_json", "credit_quality_json", "maturity_profile_json",
                      "rate_sensitivity_json"):
            val = d.get(jcol)
            if isinstance(val, str):
                try:
                    d[jcol] = json.loads(val)
                except Exception:
                    d[jcol] = [] if jcol != "credit_quality_json" else {}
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
                      AND run_ts = (SELECT MAX(run_ts) FROM screen_results WHERE score_total IS NOT NULL)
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
                  AND run_ts = (SELECT MAX(run_ts) FROM screen_results WHERE score_total IS NOT NULL)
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
    bond_metrics: dict | None = None,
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

    # Bond-specific flags
    if bond_metrics and asset_class == "fixed_income":
        dur = bond_metrics.get("effective_duration")
        cq = bond_metrics.get("credit_quality")
        spread = bond_metrics.get("yield_spread_bps")

        # Duration risk
        if dur is not None:
            if dur > 12:
                flags.append({
                    "level": "red",
                    "message": f"High duration ({dur:.1f}yr) — a 1% rate rise could cause ~{dur:.0f}% price decline",
                })
            elif dur > 7:
                flags.append({
                    "level": "yellow",
                    "message": f"Elevated duration ({dur:.1f}yr) — meaningful sensitivity to rate changes",
                })
            elif dur < 2:
                flags.append({
                    "level": "green",
                    "message": f"Low duration ({dur:.1f}yr) — minimal interest rate risk",
                })

        # Credit quality
        cq_score = _CREDIT_SCORE.get(cq or "", None)
        if cq_score is not None and cq_score < 0:
            flags.append({
                "level": "yellow",
                "message": f"Below-investment-grade credit ({cq}) — higher default risk",
            })

        # Yield spread
        if spread is not None and spread > 300:
            flags.append({
                "level": "yellow",
                "message": f"Wide credit spread ({spread}bps) — market pricing elevated default risk",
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
                etf_score, etf_rating, flags_json,
                effective_duration, avg_maturity_years, yield_to_maturity, avg_coupon,
                credit_quality, credit_quality_json, maturity_profile_json, bond_sub_type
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
                :etf_score, :etf_rating, :flags_json,
                :effective_duration, :avg_maturity_years, :yield_to_maturity, :avg_coupon,
                :credit_quality, :credit_quality_json, :maturity_profile_json, :bond_sub_type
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
            "effective_duration": data.get("effective_duration"),
            "avg_maturity_years": data.get("avg_maturity_years"),
            "yield_to_maturity": data.get("yield_to_maturity"),
            "avg_coupon": data.get("avg_coupon"),
            "credit_quality": data.get("credit_quality"),
            "credit_quality_json": json.dumps(data.get("credit_quality_json") or {}, default=str) if data.get("credit_quality_json") else None,
            "maturity_profile_json": json.dumps(data.get("maturity_profile_json") or [], default=str) if data.get("maturity_profile_json") else None,
            "bond_sub_type": data.get("bond_sub_type"),
        },
    )


# ---------------------------------------------------------------------------
# Bond ETF Analysis Helpers
# ---------------------------------------------------------------------------


def _compute_bond_metrics(conn, symbol: str, meta: dict) -> dict:
    """
    Compute bond-specific metrics from etf_reference seed data.
    Returns dict with effective_duration, avg_maturity_years, yield_to_maturity,
    avg_coupon, credit_quality, credit_quality_json, maturity_profile_json, bond_sub_type.
    """
    result: dict[str, Any] = {
        "effective_duration": None,
        "avg_maturity_years": None,
        "yield_to_maturity": None,
        "avg_coupon": None,
        "credit_quality": None,
        "credit_quality_json": None,
        "maturity_profile_json": None,
        "bond_sub_type": None,
    }

    try:
        row = conn.execute(
            text("""
                SELECT duration, avg_maturity, credit_quality, bond_sub_type,
                       dividend_yield, expense_ratio
                FROM etf_reference
                WHERE UPPER(symbol) = :sym LIMIT 1
            """),
            {"sym": symbol.upper()},
        ).fetchone()

        if not row:
            return result

        m = dict(row._mapping)
        result["effective_duration"] = m.get("duration")
        result["avg_maturity_years"] = m.get("avg_maturity")
        result["credit_quality"] = m.get("credit_quality")
        result["bond_sub_type"] = m.get("bond_sub_type")

        # Estimate YTM from dividend yield (proxy — bond ETF yield ≈ YTM for most funds)
        dy = m.get("dividend_yield")
        if dy is not None:
            # etf_reference stores dividend_yield as percentage (3.4 = 3.4%)
            ytm = dy / 100 if dy > 0.5 else dy
            result["yield_to_maturity"] = round(ytm, 4)

        # Estimate avg coupon (for most bond index ETFs, coupon ≈ yield + small premium)
        if result["yield_to_maturity"]:
            # Simple proxy: coupon rate ≈ YTM for par-priced bond indices
            result["avg_coupon"] = round(result["yield_to_maturity"], 4)

        # Build credit quality distribution based on sub-type
        cq = result["credit_quality"]
        bst = result["bond_sub_type"]
        result["credit_quality_json"] = _estimate_credit_distribution(cq, bst)

        # Build maturity profile based on duration/avg_maturity
        dur = result["effective_duration"]
        mat = result["avg_maturity_years"]
        if dur and mat:
            result["maturity_profile_json"] = _estimate_maturity_profile(dur, mat, bst)

    except Exception as e:
        log.warning("_compute_bond_metrics(%s) failed: %s", symbol, e)

    return result


def _estimate_credit_distribution(credit_quality: str | None, bond_sub_type: str | None) -> dict:
    """
    Estimate credit quality breakdown based on overall rating and fund type.
    Real data would come from fund fact sheets; these are reasonable approximations.
    """
    if not credit_quality:
        return {}

    cq = credit_quality.upper()
    bst = (bond_sub_type or "").lower()

    # Treasury / government — virtually all AAA/AA
    if bst in ("treasury", "tips", "mbs"):
        return {"AAA": 70, "AA": 25, "A": 5}

    # Investment grade corporate
    if bst == "corporate_ig":
        return {"AAA": 2, "AA": 8, "A": 40, "BBB": 50}

    # High yield
    if bst == "corporate_hy":
        return {"BB": 45, "B": 35, "CCC": 15, "Other": 5}

    # Municipal
    if bst == "municipal":
        return {"AAA": 20, "AA": 55, "A": 20, "BBB": 5}

    # Aggregate
    if bst == "aggregate":
        return {"AAA": 40, "AA": 15, "A": 20, "BBB": 25}

    # International — varies
    if bst == "international":
        if _CREDIT_SCORE.get(cq, 0) >= 5:  # IG international
            return {"AAA": 20, "AA": 25, "A": 30, "BBB": 25}
        else:  # EM debt
            return {"BBB": 20, "BB": 35, "B": 30, "CCC": 10, "Other": 5}

    # Fallback: center distribution around the credit quality rating
    return {"AAA": 10, "AA": 20, "A": 30, "BBB": 25, "BB": 10, "Other": 5}


def _estimate_maturity_profile(duration: float, avg_maturity: float, bond_sub_type: str | None) -> list[dict]:
    """
    Estimate maturity bucket breakdown based on duration and average maturity.
    Buckets: 0-1Y, 1-3Y, 3-5Y, 5-7Y, 7-10Y, 10-20Y, 20+Y.
    """
    bst = (bond_sub_type or "").lower()
    buckets = ["0-1Y", "1-3Y", "3-5Y", "5-7Y", "7-10Y", "10-20Y", "20+Y"]

    # Short duration funds (< 3yr)
    if duration < 3:
        weights = [30, 45, 20, 5, 0, 0, 0]
    # Intermediate (3-8yr)
    elif duration < 8:
        if avg_maturity < 10:
            weights = [5, 15, 25, 25, 20, 8, 2]
        else:
            weights = [3, 10, 15, 20, 25, 20, 7]
    # Long duration (8-15yr)
    elif duration < 15:
        weights = [2, 5, 8, 12, 20, 35, 18]
    # Ultra-long (15+yr)
    else:
        weights = [0, 2, 3, 5, 10, 30, 50]

    # Adjust for specific sub-types
    if bst == "treasury" and duration > 12:
        weights = [0, 0, 0, 0, 5, 25, 70]
    elif bst == "corporate_hy":
        # HY tends to have shorter maturities
        weights = [5, 20, 35, 25, 10, 5, 0]

    return [{"bucket": b, "weight_pct": w} for b, w in zip(buckets, weights) if w > 0]


def _compute_yield_spread(bond_sub_type: str | None, ytm: float, duration: float) -> float | None:
    """
    Compute yield spread vs matched-maturity treasury in basis points.
    Positive spread = higher yield than government benchmark.
    """
    try:
        curve = get_current_yield_curve()
        if not curve.get("ok") or not curve.get("curve"):
            return _estimate_spread_from_sub_type(bond_sub_type, ytm)

        # Find the treasury yield closest to this bond ETF's duration
        best_tenor = None
        best_diff = float("inf")
        for pt in curve["curve"]:
            tenor_years = _TENOR_YEARS.get(pt["tenor"], 999)
            diff = abs(tenor_years - duration)
            if diff < best_diff:
                best_diff = diff
                best_tenor = pt

        if not best_tenor:
            return _estimate_spread_from_sub_type(bond_sub_type, ytm)

        treasury_yield = best_tenor["yield_pct"] / 100  # convert from pct to decimal
        spread_bps = round((ytm - treasury_yield) * 10000)
        return spread_bps

    except Exception as e:
        log.warning("_compute_yield_spread failed: %s", e)
        return _estimate_spread_from_sub_type(bond_sub_type, ytm)


def _estimate_spread_from_sub_type(bond_sub_type: str | None, ytm: float) -> float | None:
    """Fallback spread estimate based on fund type when treasury curve unavailable."""
    bst = (bond_sub_type or "").lower()
    # Approximate typical spreads by sub-type (basis points)
    _TYPICAL_SPREADS = {
        "treasury": 0,
        "tips": 10,
        "mbs": 40,
        "aggregate": 50,
        "corporate_ig": 100,
        "municipal": -30,  # munis often trade through treasuries on after-tax basis
        "corporate_hy": 350,
        "international": 80,
    }
    return _TYPICAL_SPREADS.get(bst)


def _classify_bond_risk(
    duration: float | None,
    credit_quality: str | None,
    bond_sub_type: str | None,
) -> str:
    """
    Generate a human-readable risk narrative for a bond ETF.
    Considers interest rate risk (duration), credit risk, and fund type.
    """
    parts: list[str] = []
    bst = (bond_sub_type or "").lower()

    # Duration / interest rate risk
    if duration is not None:
        if duration <= 2:
            parts.append("Low interest rate risk (short duration)")
        elif duration <= 5:
            parts.append("Moderate interest rate risk")
        elif duration <= 10:
            parts.append("Elevated interest rate risk — sensitive to rate changes")
        else:
            parts.append("High interest rate risk — very sensitive to rate changes")

    # Credit risk
    cq_score = _CREDIT_SCORE.get(credit_quality or "", None)
    if cq_score is not None:
        if cq_score >= 8:
            parts.append("Minimal credit risk (government-grade)")
        elif cq_score >= 5:
            parts.append("Low credit risk (investment grade)")
        elif cq_score >= 1:
            parts.append("Moderate credit risk (lower investment grade)")
        else:
            parts.append("Significant credit risk (below investment grade)")

    # Sub-type specific notes
    if bst == "tips":
        parts.append("Provides inflation protection via CPI adjustment")
    elif bst == "mbs":
        parts.append("Subject to prepayment risk from mortgage refinancing")
    elif bst == "municipal":
        parts.append("Income may be tax-exempt at federal and/or state level")
    elif bst == "international":
        parts.append("Exposed to foreign currency and sovereign credit risk")
    elif bst == "corporate_hy":
        parts.append("Higher default risk offset by higher income")

    if not parts:
        return "Bond ETF — risk characteristics unavailable"

    return ". ".join(parts) + "."
