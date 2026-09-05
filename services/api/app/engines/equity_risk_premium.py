# app/engines/equity_risk_premium.py
"""Daily-computed implied equity risk premium for the DCF engine.

Replicates the closed-form Gordon-Growth equivalent of Damodaran's
implied ERP (per his Spring valuation lecture packet):

    ERP = (cash_yield + LT_growth) - risk_free_rate

where:
    cash_yield  = SPX dividend yield + SPX buyback yield ("augmented div yield")
    LT_growth   = LT_real_growth + 10y_breakeven_inflation
    risk_free   = 10y UST yield

Inputs come from FRED (free) and FMP (already wired). LT real growth and
SPX buyback yield are MVP constants — see the audit + plan for the
trade-offs.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Optional

from sqlalchemy import text

from ..db import get_engine
from ..integrations import fred

log = logging.getLogger(__name__)

# MVP-tunables: hardcoded with clear rationale; can move to config later.
LT_REAL_GROWTH = float(os.getenv("ERP_LT_REAL_GROWTH", "0.020"))         # Damodaran's published US real GDP assumption
SPX_BUYBACK_YIELD = float(os.getenv("ERP_SPX_BUYBACK_YIELD", "0.025"))   # SPX gross buyback yield 2024-2026 has run 2.4-2.8%; 2.5% is the rolling midpoint per Damodaran's recent data updates

# Final-output safety clamp. Outside this band, an input is broken.
_ERP_CLAMP_LO = 0.03
_ERP_CLAMP_HI = 0.07

# Fallback ERP when no row exists in the table (boot/first-deploy).
# Matches the previous hardcoded constant in forward_model.py for
# behavioural continuity if the cron has never run.
_ERP_FALLBACK = 0.055


def _spx_dividend_yield() -> Optional[float]:
    """Pull current SPX dividend yield via SPY (SPDR S&P 500 ETF) — tracks
    the SPX with negligible drift but is queryable on FMP's stable API
    where ^GSPC isn't. Returns decimal (e.g. 0.0125).

    FMP's `/profile` endpoint returns `price` and `lastDividend` (trailing
    annual cash dividend per share for SPY). Yield = lastDividend / price.
    """
    try:
        from ..integrations.fmp import _get as _fmp_get
        rows = _fmp_get("/profile", {"symbol": "SPY"})
        if not rows or not isinstance(rows, list):
            return None
        q = rows[0]
        if not isinstance(q, dict):
            return None
        price = q.get("price")
        last_div = q.get("lastDividend")
        if not price or not last_div:
            return None
        try:
            yield_decimal = float(last_div) / float(price)
        except Exception:
            return None
        # Sanity: SPY's TTM dividend yield is historically 0.5-3.5%.
        if 0.001 < yield_decimal < 0.05:
            return yield_decimal
        return None
    except Exception as e:
        log.warning("equity_risk_premium: SPY dividend yield fetch failed: %s", e)
        return None


def compute_implied_erp(region: str = "us", persist: bool = True) -> dict:
    """Pull live inputs, compute Gordon-Growth implied ERP, optionally
    persist to the equity_risk_premium table. Returns the structured
    result. Never raises — failed input fetches surface as ok=False.
    """
    rf_10y = fred.ten_year_treasury_yield()
    breakeven = fred.ten_year_breakeven_inflation()
    div_yield = _spx_dividend_yield()

    inputs = {
        "rf_10y": rf_10y,
        "breakeven_inflation_10y": breakeven,
        "spx_dividend_yield": div_yield,
        "spx_buyback_yield": SPX_BUYBACK_YIELD,
        "lt_real_growth": LT_REAL_GROWTH,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }

    if rf_10y is None or breakeven is None or div_yield is None:
        log.warning("equity_risk_premium: missing inputs %s — not persisting", inputs)
        return {"ok": False, "reason": "missing_inputs", "inputs": inputs}

    if rf_10y < 0:
        rf_10y = 0.0  # extreme regime guard

    cash_yield = div_yield + SPX_BUYBACK_YIELD
    lt_growth = LT_REAL_GROWTH + breakeven
    erp_raw = (cash_yield + lt_growth) - rf_10y

    if not (_ERP_CLAMP_LO <= erp_raw <= _ERP_CLAMP_HI):
        log.warning(
            "equity_risk_premium: clamp triggered, erp_raw=%.4f outside [%.2f, %.2f] — not persisting; inputs=%s",
            erp_raw, _ERP_CLAMP_LO, _ERP_CLAMP_HI, inputs,
        )
        return {"ok": False, "reason": "clamp_triggered", "erp_raw": erp_raw, "inputs": inputs}

    erp = round(erp_raw, 4)

    if persist:
        try:
            eng = get_engine()
            is_sqlite = eng.dialect.name == "sqlite"
            blob = json.dumps(inputs)
            with eng.begin() as conn:
                conn.execute(text(
                    "INSERT INTO equity_risk_premium "
                    "  (computed_at, region, erp, rf_10y, cash_yield, lt_growth, source_blob) "
                    "VALUES (:ts, :region, :erp, :rf, :cy, :lg, :blob)"
                ), {
                    "ts": datetime.now(timezone.utc).isoformat() if is_sqlite else datetime.now(timezone.utc),
                    "region": region,
                    "erp": erp,
                    "rf": round(rf_10y, 4),
                    "cy": round(cash_yield, 4),
                    "lg": round(lt_growth, 4),
                    "blob": blob,
                })
        except Exception as e:
            log.exception("equity_risk_premium: persist failed: %s", e)
            return {"ok": False, "reason": "persist_failed", "erp": erp, "inputs": inputs}

    log.info(
        "equity_risk_premium: erp=%.4f (cash=%.4f + ltg=%.4f - rf=%.4f) for region=%s",
        erp, cash_yield, lt_growth, rf_10y, region,
    )
    return {
        "ok": True,
        "erp": erp,
        "rf_10y": round(rf_10y, 4),
        "cash_yield": round(cash_yield, 4),
        "lt_growth": round(lt_growth, 4),
        "inputs": inputs,
    }


def latest_implied_erp(region: str = "us", max_age_days: int = 14) -> Optional[float]:
    """Return freshest persisted ERP for `region` if younger than
    `max_age_days`. None if missing/stale — caller decides on fallback.
    """
    try:
        eng = get_engine()
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        is_sqlite = eng.dialect.name == "sqlite"
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT erp, computed_at FROM equity_risk_premium "
                "WHERE region = :r AND computed_at >= :cutoff "
                "ORDER BY computed_at DESC LIMIT 1"
            ), {
                "r": region,
                "cutoff": cutoff.isoformat() if is_sqlite else cutoff,
            }).fetchone()
        if not row:
            return None
        return float(row[0])
    except Exception as e:
        log.warning("latest_implied_erp(%s) failed: %s", region, e)
        return None


def latest_persisted_erp(region: str = "us") -> tuple[Optional[float], Optional[datetime]]:
    """Freshest persisted ERP for `region` at ANY age, with its timestamp.
    None when the table is empty. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT erp, computed_at FROM equity_risk_premium "
                "WHERE region = :r ORDER BY computed_at DESC LIMIT 1"
            ), {"r": region}).fetchone()
        if not row:
            return None, None
        ts = row[1]
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts)
            except Exception:
                ts = None
        return float(row[0]), ts
    except Exception as e:
        log.warning("latest_persisted_erp(%s) failed: %s", region, e)
        return None, None


def get_erp_with_fallback(region: str = "us", max_age_days: int = 14) -> float:
    """The ERP `forward_model._compute_wacc` uses; the fallback policy lives here.

    fresh row (<= max_age_days)  -> that value
    stale row (any age)          -> that value, with a warning naming its age
    empty table                  -> the historical constant

    Changed 2026-09-05 (driver-model plan, Phase 0). The old policy was
    fresh-or-constant, and the constant is the historical premium (5.5%).
    When the scheduler that refreshes this table was switched off, every
    valuation silently moved from a market-implied ~3.4% to 5.5% -- about
    +200 bps of discount rate, roughly a third of the published level -- and
    nothing said so. An ERP measured ten weeks ago is far closer to today's
    than a long-run average is; a market quantity that moves slowly should
    degrade to its last reading, loudly, not to a constant, silently.
    """
    erp = latest_implied_erp(region=region, max_age_days=max_age_days)
    if erp is not None:
        return erp
    stale, ts = latest_persisted_erp(region=region)
    if stale is not None:
        age = None
        if ts is not None:
            try:
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - ts).days
            except Exception:
                age = None
        log.warning("equity_risk_premium: no row within %dd for %s; using the last "
                    "persisted ERP %.4f (%s days old) rather than the %.3f constant",
                    max_age_days, region, stale, age, _ERP_FALLBACK)
        return stale
    return _ERP_FALLBACK
