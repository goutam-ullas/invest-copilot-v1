"""Credit spread proxy engine — market-wide credit stress signals.

No direct corporate credit spread API available at our data tier.
Uses two proxy approaches:

1. FRED API: Moody's BAA minus AAA corporate bond yield spread
   (BAAFFM series). The classic institutional credit stress indicator.

2. Bond ETF spread: HYG (high yield) vs IEF (treasury 7-10y) price
   ratio from existing market_price_daily table.

For individual companies: maps to credit quality band using balance
sheet ratios + Piotroski score from existing engines.

Engine pattern: returns dict | None, never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

# FRED series IDs
_FRED_BAA = "BAAFFM"  # Moody's Baa corporate bond yield (monthly)
_FRED_AAA = "AAA"      # Moody's Aaa corporate bond yield (monthly)

# Credit regime thresholds (BAA-AAA spread in basis points)
_REGIME_THRESHOLDS = {
    "normal": 120,     # < 120 bps
    "caution": 200,    # 120-200 bps
    "stress": 300,     # 200-300 bps
    # > 300 bps = crisis
}


def fetch_credit_regime() -> dict[str, Any] | None:
    """Fetch current credit regime from FRED BAA-AAA spread.

    Returns None on failure. Never raises.
    """
    fred_key = os.getenv("FRED_API_KEY")
    if not fred_key:
        log.debug("FRED_API_KEY not set — credit spread unavailable")
        return None

    try:
        import requests

        # Fetch latest BAA yield
        baa_url = f"https://api.stlouisfed.org/fred/series/observations?series_id={_FRED_BAA}&sort_order=desc&limit=5&api_key={fred_key}&file_type=json"
        aaa_url = f"https://api.stlouisfed.org/fred/series/observations?series_id={_FRED_AAA}&sort_order=desc&limit=5&api_key={fred_key}&file_type=json"

        baa_resp = requests.get(baa_url, timeout=10)
        aaa_resp = requests.get(aaa_url, timeout=10)

        if baa_resp.status_code != 200 or aaa_resp.status_code != 200:
            return None

        baa_obs = baa_resp.json().get("observations", [])
        aaa_obs = aaa_resp.json().get("observations", [])

        if not baa_obs or not aaa_obs:
            return None

        # Get latest non-missing value
        baa_yield = None
        for obs in baa_obs:
            try:
                baa_yield = float(obs["value"])
                baa_date = obs["date"]
                break
            except (ValueError, KeyError):
                continue

        aaa_yield = None
        for obs in aaa_obs:
            try:
                aaa_yield = float(obs["value"])
                break
            except (ValueError, KeyError):
                continue

        if baa_yield is None or aaa_yield is None:
            return None

        spread_pct = baa_yield - aaa_yield
        spread_bps = round(spread_pct * 100)

        # Determine regime
        if spread_bps < _REGIME_THRESHOLDS["normal"]:
            regime = "normal"
        elif spread_bps < _REGIME_THRESHOLDS["caution"]:
            regime = "caution"
        elif spread_bps < _REGIME_THRESHOLDS["stress"]:
            regime = "stress"
        else:
            regime = "crisis"

        return {
            "baa_aaa_spread_bps": spread_bps,
            "baa_yield_pct": round(baa_yield, 2),
            "aaa_yield_pct": round(aaa_yield, 2),
            "credit_regime": regime,
            "as_of": baa_date,
            "source": "fred",
        }

    except Exception as e:
        log.warning("fetch_credit_regime failed: %s", e)
        return None


def assess_symbol_credit_quality(symbol: str) -> dict[str, Any] | None:
    """Assess individual company credit quality from balance sheet.

    Uses existing company_facts + forensic_signals to determine if a
    company is investment grade, high yield, or distressed.
    Returns None on failure. Never raises.
    """
    try:
        from .forensic_signals import fetch_forensic_signals
        from ..db import get_engine
        from sqlalchemy import text

        forensic = fetch_forensic_signals(symbol)
        piotroski = forensic.get("piotroski_f", 5) if forensic else 5

        eng = get_engine()
        with eng.connect() as conn:
            # Get debt/equity ratio from company_facts
            row = conn.execute(text("""
                SELECT value FROM company_facts
                WHERE symbol = :sym AND concept LIKE '%DebtEquity%'
                ORDER BY period_end DESC LIMIT 1
            """), {"sym": symbol}).fetchone()

            debt_equity = float(row._mapping["value"]) if row else None

            # Get interest coverage
            row2 = conn.execute(text("""
                SELECT value FROM company_facts
                WHERE symbol = :sym AND concept LIKE '%InterestCoverage%'
                ORDER BY period_end DESC LIMIT 1
            """), {"sym": symbol}).fetchone()

            interest_coverage = float(row2._mapping["value"]) if row2 else None

        # Simple heuristic for credit quality
        if piotroski >= 7 and (debt_equity is None or debt_equity < 1.0):
            quality = "investment_grade"
        elif piotroski >= 4 and (debt_equity is None or debt_equity < 3.0):
            quality = "high_yield"
        else:
            quality = "distressed"

        distress_flag = (
            (piotroski <= 3)
            or (debt_equity is not None and debt_equity > 5.0)
            or (interest_coverage is not None and interest_coverage < 1.5)
        )

        return {
            "symbol": symbol,
            "credit_quality": quality,
            "distress_flag": distress_flag,
            "piotroski_f": piotroski,
            "debt_equity_ratio": round(debt_equity, 2) if debt_equity else None,
            "interest_coverage": round(interest_coverage, 2) if interest_coverage else None,
        }

    except Exception as e:
        log.warning("assess_symbol_credit_quality(%s) failed: %s", symbol, e)
        return None
