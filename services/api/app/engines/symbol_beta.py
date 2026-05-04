# app/engines/symbol_beta.py
"""Damodaran-aligned per-symbol levered beta.

Two-path pipeline (audit fix #3):

  Path A — raw regression (preferred):
    Pull last 2y of weekly closes for `symbol` and SPY (the SPX-tracking
    ETF) from market_price_daily. Compute log returns. Regress stock
    returns on market returns; β = slope. Need ≥50 weekly observations.

  Path B — bottom-up sector beta (fallback for thin-history names):
    Look up Damodaran's unlevered β for the symbol's sector, re-lever
    using Hamada's equation:  β_L = β_U × (1 + (1−t) × D/E)
    where t = effective tax rate, D = total debt, E = market cap.

  Path C — hardcoded default β=1.0 with explicit `source='hardcoded_default'`
    when both A and B fail.

Final β is clamped to [0.3, 3.0] — anything outside is a regression
artifact (extreme outlier week or stale-history symbol).
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone, timedelta
from typing import Optional

import numpy as np
from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------
LOOKBACK_DAYS = 730                    # 2 years of daily data
MIN_WEEKLY_OBS = 50                    # below this → fall back to sector path
MARKET_PROXY_SYMBOL = "SPY"            # SPX-tracking ETF
DEFAULT_TAX_RATE = 0.21                # used in Hamada relevering when missing
BETA_CLAMP_LO = 0.30
BETA_CLAMP_HI = 3.00
HARDCODED_FALLBACK = 1.0


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _resample_weekly(rows: list[tuple]) -> list[tuple[str, float]]:
    """Group daily (ts, close) → last close per ISO calendar week.

    Input: list of (ts_str_or_datetime, close_float) sorted ascending.
    Output: list of (yyyy_ww_key, close) — one entry per week,
    holding the most-recent (Friday) close in that week.
    """
    if not rows:
        return []
    by_week: dict[str, tuple[str, float]] = {}
    for ts, close in rows:
        if close is None:
            continue
        try:
            close = float(close)
        except Exception:
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        # Accept ISO string or datetime
        if isinstance(ts, str):
            try:
                d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except Exception:
                continue
        elif isinstance(ts, datetime):
            d = ts
        else:
            continue
        iso_year, iso_week, _ = d.isocalendar()
        key = f"{iso_year:04d}-{iso_week:02d}"
        # Keep latest close in the week (latest ts wins)
        prev = by_week.get(key)
        if prev is None or d.isoformat() > prev[0]:
            by_week[key] = (d.isoformat(), close)
    # Sort by week-key
    return [(k, v[1]) for k, v in sorted(by_week.items())]


def _log_returns(weekly: list[tuple[str, float]]) -> list[float]:
    """Compute log returns from sorted weekly closes."""
    out: list[float] = []
    for i in range(1, len(weekly)):
        prev = weekly[i - 1][1]
        cur = weekly[i][1]
        if prev <= 0 or cur <= 0:
            out.append(float("nan"))
            continue
        try:
            out.append(math.log(cur / prev))
        except Exception:
            out.append(float("nan"))
    return out


def _aligned_returns(stock: list[tuple[str, float]], market: list[tuple[str, float]]) -> tuple[list[float], list[float]]:
    """Inner-join weekly close series on week-key, drop weeks where either
    side is missing or non-finite. Return aligned log-return series."""
    s_by_wk = {wk: c for wk, c in stock}
    m_by_wk = {wk: c for wk, c in market}
    common = sorted(set(s_by_wk.keys()) & set(m_by_wk.keys()))
    s_aligned = [(wk, s_by_wk[wk]) for wk in common]
    m_aligned = [(wk, m_by_wk[wk]) for wk in common]
    s_ret = _log_returns(s_aligned)
    m_ret = _log_returns(m_aligned)
    # Drop NaN/inf pairs
    out_s, out_m = [], []
    for sr, mr in zip(s_ret, m_ret):
        if math.isnan(sr) or math.isnan(mr) or not math.isfinite(sr) or not math.isfinite(mr):
            continue
        out_s.append(sr)
        out_m.append(mr)
    return out_s, out_m


def _fetch_weekly_closes(symbol: str, region: str = "us") -> list[tuple[str, float]]:
    """Pull last LOOKBACK_DAYS of daily closes for a symbol from
    market_price_daily, resample to weekly."""
    eng = get_engine()
    cutoff = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    is_sqlite = eng.dialect.name == "sqlite"
    try:
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT ts, close FROM market_price_daily "
                "WHERE symbol = :sym AND region = :region AND ts >= :cutoff "
                "ORDER BY ts ASC"
            ), {
                "sym": symbol.upper(),
                "region": region,
                "cutoff": cutoff.isoformat() if is_sqlite else cutoff,
            }).fetchall()
    except Exception as e:
        log.warning("symbol_beta: market_price_daily fetch failed for %s: %s", symbol, e)
        return []
    return _resample_weekly([(r[0], r[1]) for r in rows])


def _regression_beta(symbol: str, region: str = "us") -> Optional[dict]:
    """Path A: raw regression of stock weekly returns vs SPY.

    Returns {raw_beta, alpha, r_squared, n_obs} or None on insufficient data.
    """
    stock_weekly = _fetch_weekly_closes(symbol, region)
    if len(stock_weekly) < MIN_WEEKLY_OBS + 1:
        log.info(
            "symbol_beta._regression_beta(%s): %d weekly obs, below threshold %d",
            symbol, len(stock_weekly), MIN_WEEKLY_OBS,
        )
        return None
    market_weekly = _fetch_weekly_closes(MARKET_PROXY_SYMBOL, region)
    if len(market_weekly) < MIN_WEEKLY_OBS + 1:
        log.warning("symbol_beta: market proxy %s has insufficient history", MARKET_PROXY_SYMBOL)
        return None

    s_ret, m_ret = _aligned_returns(stock_weekly, market_weekly)
    if len(s_ret) < MIN_WEEKLY_OBS:
        log.info(
            "symbol_beta._regression_beta(%s): only %d aligned obs after NaN drop",
            symbol, len(s_ret),
        )
        return None

    x = np.array(m_ret, dtype=float)
    y = np.array(s_ret, dtype=float)
    # Variance check — if market variance is ~0 the slope is undefined
    if np.var(x) < 1e-10:
        return None
    # Linear regression: y = α + β·x
    slope, intercept = np.polyfit(x, y, 1)
    # R²
    y_pred = slope * x + intercept
    ss_res = float(np.sum((y - y_pred) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else None
    return {
        "raw_beta": float(slope),
        "alpha": float(intercept),
        "r_squared": float(r_squared) if r_squared is not None else None,
        "n_obs": len(s_ret),
    }


def _company_dte_and_tax(symbol: str) -> tuple[Optional[float], Optional[float]]:
    """Pull (D/E ratio, effective tax rate) from existing tables for the
    Hamada relever. Returns (None, None) when unavailable; callers fall
    back to defaults."""
    eng = get_engine()
    sym = symbol.upper()
    debt: Optional[float] = None
    market_cap: Optional[float] = None
    tax_rate: Optional[float] = None

    # Fresh connection per lookup — same savepoint-isolation rationale
    # as _bottom_up_beta. Postgres aborts the entire txn on
    # "relation does not exist", which would poison subsequent reads.
    try:
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT assumptions_json FROM forward_models "
                "WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
            if row and row[0]:
                aj = row[0] if isinstance(row[0], dict) else json.loads(row[0])
                if "effective_tax_rate" in aj:
                    tax_rate = float(aj["effective_tax_rate"])
    except Exception:
        pass

    try:
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT market_cap FROM screen_results "
                "WHERE symbol = :s AND market_cap IS NOT NULL "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
            if row and row[0]:
                market_cap = float(row[0])
    except Exception:
        pass

    for concept in (
        "Liabilities",
        "LongTermDebtNoncurrent",
        "LongTermDebt",
        "NotesPayable",
    ):
        try:
            with eng.connect() as conn:
                row = conn.execute(text(
                    "SELECT value FROM company_facts "
                    "WHERE symbol = :s AND concept = :c "
                    "ORDER BY period_end DESC LIMIT 1"
                ), {"s": sym, "c": concept}).fetchone()
            if row and row[0] is not None:
                debt = float(row[0])
                break
        except Exception:
            continue

    dte: Optional[float] = None
    if debt is not None and market_cap is not None and market_cap > 0:
        dte = debt / market_cap
    return dte, tax_rate


def _bottom_up_beta(symbol: str, region: str = "us") -> Optional[dict]:
    """Path B: sector unlevered β × Hamada relever. Returns dict or None.

    Sector lookup goes through symbol_enrichment.sector first, then
    screen_results.sector. Falls back to None if no sector tag available.
    """
    from .sector_betas import get_sector_unlevered_beta

    eng = get_engine()
    sym = symbol.upper()
    sector: Optional[str] = None
    # Fresh connection per query so a "relation does not exist" error on
    # one optional table (e.g. symbol_enrichment in environments where it
    # hasn't been created yet) doesn't poison the next lookup with
    # InFailedSqlTransaction in psycopg2.
    for table, col in (
        ("symbol_enrichment", "sector"),
        ("screen_results", "sector"),
    ):
        try:
            with eng.connect() as conn:
                row = conn.execute(text(
                    f"SELECT {col} FROM {table} "
                    f"WHERE symbol = :s AND {col} IS NOT NULL "
                    "ORDER BY run_ts DESC LIMIT 1"
                ), {"s": sym}).fetchone()
            if row and row[0]:
                sector = str(row[0])
                break
        except Exception as e:
            log.debug("_bottom_up_beta: %s.%s lookup failed for %s: %s", table, col, sym, e)
            continue

    if not sector:
        log.info("symbol_beta._bottom_up_beta(%s): no sector tag in DB", sym)
        return None

    unlevered = get_sector_unlevered_beta(sector)
    if unlevered is None:
        return None

    dte, tax_rate = _company_dte_and_tax(sym)
    if tax_rate is None or not (0 < tax_rate < 0.5):
        tax_rate = DEFAULT_TAX_RATE
    if dte is None or dte < 0:
        dte = 0.30  # SPX median D/E proxy when company-specific D/E missing

    levered = unlevered * (1.0 + (1.0 - tax_rate) * dte)
    return {
        "beta": float(levered),
        "sector": sector,
        "sector_unlevered_beta": float(unlevered),
        "debt_to_equity": float(dte),
        "tax_rate": float(tax_rate),
    }


def compute_levered_beta(symbol: str, region: str = "us", persist: bool = True) -> dict:
    """Run the hybrid pipeline (regression → sector relever → hardcoded
    default) for `symbol`. Persists to symbol_beta when persist=True.
    Returns the structured result. Never raises."""
    sym = symbol.upper()
    out: dict = {"ok": True, "symbol": sym, "region": region}

    # F6 — quality gate. Regressions where the symbol's 2y returns are
    # statistically uncorrelated with SPY (r²<0.10) yield betas with no
    # explanatory power; the slope is dominated by noise. JNJ/XOM/KO during
    # the 2024-25 defensive-rotation regime are the canonical examples —
    # raw β collapses to 0.08-0.14 when the true asset risk is 0.55-0.85.
    # When r² is below the gate, fall through to the bottom-up path
    # (sector unlevered β + Hamada relever) and tag the source so audits
    # can see which symbols took the fallback.
    LOW_R2_THRESHOLD = 0.10

    # Path A
    reg = _regression_beta(sym, region)
    reg_low_r2 = (
        reg is not None
        and reg.get("r_squared") is not None
        and reg["r_squared"] < LOW_R2_THRESHOLD
    )
    if reg is not None and not reg_low_r2:
        beta = _clamp(reg["raw_beta"], BETA_CLAMP_LO, BETA_CLAMP_HI)
        out.update({
            "beta": beta,
            "source": "regression",
            "raw_beta": reg["raw_beta"],
            "alpha": reg["alpha"],
            "r_squared": reg["r_squared"],
            "n_obs": reg["n_obs"],
        })
    elif reg_low_r2:
        # Regression ran but is statistically meaningless — fall through to
        # Path B and tag the result for audit traceability.
        bot = _bottom_up_beta(sym, region)
        if bot is not None:
            beta = _clamp(bot["beta"], BETA_CLAMP_LO, BETA_CLAMP_HI)
            out.update({
                "beta": beta,
                "source": "regression_low_r2_fallback",
                "raw_beta": reg["raw_beta"],
                "r_squared": reg["r_squared"],
                "n_obs": reg["n_obs"],
                "sector": bot["sector"],
                "sector_unlevered_beta": bot["sector_unlevered_beta"],
                "debt_to_equity": bot["debt_to_equity"],
                "tax_rate": bot["tax_rate"],
            })
        else:
            # No sector either — final fallback. Keep the regression β but
            # tag the low-r² flag so downstream consumers know.
            beta = _clamp(reg["raw_beta"], BETA_CLAMP_LO, BETA_CLAMP_HI)
            out.update({
                "beta": beta,
                "source": "regression_low_r2_no_sector",
                "raw_beta": reg["raw_beta"],
                "r_squared": reg["r_squared"],
                "n_obs": reg["n_obs"],
            })
    else:
        # Path B
        bot = _bottom_up_beta(sym, region)
        if bot is not None:
            beta = _clamp(bot["beta"], BETA_CLAMP_LO, BETA_CLAMP_HI)
            out.update({
                "beta": beta,
                "source": "sector_relever",
                "sector": bot["sector"],
                "sector_unlevered_beta": bot["sector_unlevered_beta"],
                "debt_to_equity": bot["debt_to_equity"],
                "tax_rate": bot["tax_rate"],
            })
        else:
            # Path C
            out.update({
                "beta": HARDCODED_FALLBACK,
                "source": "hardcoded_default",
            })

    if persist:
        try:
            eng = get_engine()
            is_sqlite = eng.dialect.name == "sqlite"
            blob = json.dumps({k: v for k, v in out.items() if k not in ("ok",)}, default=str)
            with eng.begin() as conn:
                conn.execute(text(
                    "INSERT INTO symbol_beta "
                    "  (symbol, region, computed_at, beta, source, raw_beta, "
                    "   alpha, r_squared, n_obs, sector, sector_unlevered_beta, "
                    "   debt_to_equity, tax_rate, source_blob) "
                    "VALUES (:sym, :region, :ts, :beta, :source, :raw, "
                    "        :alpha, :r2, :n, :sector, :sub, :dte, :tax, :blob)"
                ), {
                    "sym": sym, "region": region,
                    "ts": datetime.now(timezone.utc).isoformat() if is_sqlite else datetime.now(timezone.utc),
                    "beta": out["beta"],
                    "source": out["source"],
                    "raw": out.get("raw_beta"),
                    "alpha": out.get("alpha"),
                    "r2": out.get("r_squared"),
                    "n": out.get("n_obs"),
                    "sector": out.get("sector"),
                    "sub": out.get("sector_unlevered_beta"),
                    "dte": out.get("debt_to_equity"),
                    "tax": out.get("tax_rate"),
                    "blob": blob,
                })
        except Exception as e:
            log.exception("symbol_beta.compute_levered_beta(%s) persist failed: %s", sym, e)
            out["ok"] = False
            out["reason"] = f"persist_failed: {e}"

    log.info(
        "symbol_beta(%s): beta=%.3f source=%s n_obs=%s",
        sym, out["beta"], out["source"], out.get("n_obs"),
    )
    return out


def latest_levered_beta(symbol: str, region: str = "us", max_age_days: int = 45) -> Optional[float]:
    """Read freshest persisted beta. Returns None if missing or stale."""
    try:
        eng = get_engine()
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        is_sqlite = eng.dialect.name == "sqlite"
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT beta FROM symbol_beta "
                "WHERE symbol = :s AND region = :r AND computed_at >= :cutoff "
                "ORDER BY computed_at DESC LIMIT 1"
            ), {
                "s": symbol.upper(),
                "r": region,
                "cutoff": cutoff.isoformat() if is_sqlite else cutoff,
            }).fetchone()
        if not row:
            return None
        return float(row[0])
    except Exception as e:
        log.warning("latest_levered_beta(%s) failed: %s", symbol, e)
        return None


def refresh_all_betas(
    symbols: Optional[list[str]] = None,
    region: str = "us",
    skip_if_recent_days: int = 25,
) -> dict:
    """Batch refresher for the cron. Loops through `symbols` (or active
    coverage when None), skipping symbols already refreshed within
    `skip_if_recent_days` days. Returns counts by source."""
    eng = get_engine()
    if symbols is None:
        symbols = []
        try:
            with eng.connect() as conn:
                # Prefer symbol_lifecycle (newer); fall back to coverage_universe
                try:
                    rows = conn.execute(text(
                        "SELECT DISTINCT symbol FROM symbol_lifecycle "
                        "WHERE stage IN ('active_coverage','watching','recently_researched') "
                        "AND symbol IS NOT NULL"
                    )).fetchall()
                    symbols = [str(r[0]).upper() for r in rows if r[0]]
                except Exception:
                    pass
                if not symbols:
                    rows = conn.execute(text(
                        "SELECT DISTINCT symbol FROM coverage_universe "
                        "WHERE removed_at IS NULL AND symbol IS NOT NULL"
                    )).fetchall()
                    symbols = [str(r[0]).upper() for r in rows if r[0]]
        except Exception as e:
            log.warning("refresh_all_betas: universe lookup failed: %s", e)
            return {"ok": False, "reason": str(e)}

    counts = {"regression": 0, "sector_relever": 0, "hardcoded_default": 0, "skipped": 0, "errors": 0}
    cutoff = datetime.now(timezone.utc) - timedelta(days=skip_if_recent_days)
    is_sqlite = eng.dialect.name == "sqlite"
    for sym in symbols:
        try:
            with eng.connect() as conn:
                row = conn.execute(text(
                    "SELECT 1 FROM symbol_beta "
                    "WHERE symbol = :s AND region = :r AND computed_at >= :cutoff "
                    "LIMIT 1"
                ), {
                    "s": sym, "r": region,
                    "cutoff": cutoff.isoformat() if is_sqlite else cutoff,
                }).fetchone()
            if row:
                counts["skipped"] += 1
                continue
            res = compute_levered_beta(sym, region=region, persist=True)
            counts[res.get("source", "errors")] = counts.get(res.get("source", "errors"), 0) + 1
        except Exception as e:
            log.warning("refresh_all_betas(%s) failed: %s", sym, e)
            counts["errors"] += 1
    log.info("refresh_all_betas: %s", counts)
    return {"ok": True, "counts": counts, "n_symbols": len(symbols)}
