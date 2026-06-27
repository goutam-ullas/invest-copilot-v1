# app/engines/macro_sensitivity.py
"""Macro Research Desk — Track A2: per-stock macro sensitivities.

Reads each name's ACTUAL macro exposure (its rate / FX / credit betas) rather
than inferring it from its GICS sector alone. The desk (A1 tilt + A3 macro-fit
line) can then say "a rate-sensitive, long-duration name", not just "a Tech
name", and size the scenario tilt by the name's true sensitivity.

Deterministic (numpy only — multivariate OLS, no scipy/sklearn/statsmodels).
Additive, never raises, dual-dialect.

──────────────────────────────────────────────────────────────────────────────
Regression spec
──────────────────────────────────────────────────────────────────────────────
Macro betas are noisy at daily resolution, so we work in WEEKLY changes.

Three macro factor series (FRED, fetched ONCE and shared across all symbols):
  • Δrate   — weekly change in DGS10 (10Y yield, in % i.e. ~bp/100)
  • usd_ret — weekly % change in DTWEXBGS (broad trade-weighted USD)
  • Δcredit — weekly change in BAMLH0A0HYM2 (HY OAS, % spread)

Each series is sampled to weekly (last observation per ISO week), then reduced
to the week-over-week change (Δ for rate & credit, % return for USD).

For each symbol: weekly returns from `market_price_daily` (last close per ISO
week → week-over-week % return), inner-joined to the factor weeks, then a
multivariate OLS (numpy `lstsq`) of the stock's weekly return on
`[Δrate, usd_ret, Δcredit]` plus an intercept:

    r_t = a0 + rate_beta·Δrate_t + fx_beta·usd_ret_t + credit_beta·Δcredit_t + ε

Lookback ~156 weeks (3y), env-tunable. A minimum overlap (≥52 weeks) is required
or the symbol is skipped (no row written, no raise).

Sign convention (IMPORTANT):
  • rate_beta   = ∂(weekly return)/∂(Δ10Y).  NEGATIVE = hurt by RISING rates =
                  long-duration / rate-sensitive (e.g. high-multiple growth,
                  REITs, utilities).
  • credit_beta = ∂(weekly return)/∂(Δ HY OAS).  NEGATIVE = hurt by WIDENING
                  credit spreads = credit-sensitive (e.g. levered / cyclical).
  • fx_beta     = ∂(weekly return)/∂(USD weekly % change).  Large |fx_beta| =
                  USD-sensitive (exporters typically negative, importers/
                  domestics positive). Sign less directionally clean than the
                  other two, so we read it on magnitude.

`r2` is the in-sample fit (the share of the stock's weekly variance the three
factors explain). `lookback_weeks` = aligned weeks used.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)

# ── Tunables (env, safe defaults) ──────────────────────────────────────

MACRO_SENSITIVITY_ENABLED = os.getenv(
    "MACRO_SENSITIVITY_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Lookback in weeks (~3y). The factor pull window is sized to cover this.
MACRO_SENSITIVITY_LOOKBACK_WEEKS = int(
    os.getenv("MACRO_SENSITIVITY_LOOKBACK_WEEKS", "156")
)
# Minimum overlapping weeks before a regression is trustworthy.
MACRO_SENSITIVITY_MIN_WEEKS = int(
    os.getenv("MACRO_SENSITIVITY_MIN_WEEKS", "52")
)

# The three macro factor FRED series (all already in macro_panel.INDICATORS).
_FACTOR_SERIES = {
    "rate": "DGS10",          # 10Y yield, % → Δ in %
    "usd": "DTWEXBGS",        # broad trade-weighted USD → % return
    "credit": "BAMLH0A0HYM2",  # HY OAS, % spread → Δ in %
}


def _iso_week_key(date_str: str) -> str | None:
    """'YYYY-MM-DD' → 'GGGG-Www' (ISO year + ISO week), for weekly bucketing.
    Returns None on parse failure."""
    try:
        d = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None
    iso = d.isocalendar()
    return f"{iso[0]:04d}-W{iso[1]:02d}"


def _weekly_last(observations: list[dict]) -> list[tuple[str, float]]:
    """Reduce daily (date, value) observations to one value per ISO week (the
    LAST observation in each week). Returns a chronologically sorted list of
    (week_key, value)."""
    by_week: dict[str, tuple[str, float]] = {}
    for obs in observations:
        date = obs.get("date")
        val = obs.get("value")
        if date is None or val is None:
            continue
        wk = _iso_week_key(str(date))
        if wk is None:
            continue
        try:
            v = float(val)
        except (TypeError, ValueError):
            continue
        prev = by_week.get(wk)
        # Keep the chronologically LAST date within the week.
        if prev is None or str(date) >= prev[0]:
            by_week[wk] = (str(date), v)
    return [(wk, by_week[wk][1]) for wk in sorted(by_week.keys())]


def _factor_changes(
    weekly: list[tuple[str, float]], *, pct: bool
) -> dict[str, float]:
    """Week-over-week change for a weekly level series, keyed by the LATER
    week. `pct=True` → percent return ((v/prev)-1); `pct=False` → absolute Δ.
    Skips weeks where the prior level is unusable for a % return.
    """
    out: dict[str, float] = {}
    for i in range(1, len(weekly)):
        wk, v = weekly[i]
        prev_v = weekly[i - 1][1]
        if pct:
            if prev_v == 0:
                continue
            out[wk] = (v / prev_v) - 1.0
        else:
            out[wk] = v - prev_v
    return out


def _fetch_factor_changes() -> dict[str, dict[str, float]] | None:
    """Fetch the three macro factor series ONCE and reduce each to weekly
    changes keyed by ISO week. Returns
        {"rate": {wk: Δ}, "usd": {wk: ret}, "credit": {wk: Δ}}
    or None when the factor data is unusable (no FRED key / empty pull).
    Never raises."""
    try:
        from .macro_sources import fred_client
    except Exception as e:
        log.warning("macro_sensitivity: fred_client import failed: %s", e)
        return None

    api_key = getattr(settings, "FRED_API_KEY", None) or os.getenv("FRED_API_KEY")
    # Pull enough history to cover the lookback (weeks → days) + a buffer.
    from datetime import date, timedelta
    days = int(MACRO_SENSITIVITY_LOOKBACK_WEEKS * 7 * 1.25) + 60
    start_date = (date.today() - timedelta(days=days)).isoformat()

    changes: dict[str, dict[str, float]] = {}
    for factor, series_id in _FACTOR_SERIES.items():
        try:
            resp = fred_client.fetch_series(
                series_id, start_date=start_date, api_key=api_key
            )
        except Exception as e:
            log.warning("macro_sensitivity: fetch %s failed: %s", series_id, e)
            resp = None
        obs = (resp or {}).get("observations") or []
        weekly = _weekly_last(obs)
        if len(weekly) < MACRO_SENSITIVITY_MIN_WEEKS + 1:
            log.info(
                "macro_sensitivity: factor %s has only %d weekly obs (<min) — "
                "betas will be unavailable",
                factor,
                len(weekly),
            )
            return None
        changes[factor] = _factor_changes(weekly, pct=(factor == "usd"))
    return changes


def _stock_weekly_returns(symbol: str, region: str, conn) -> dict[str, float] | None:
    """Weekly returns for a symbol from `market_price_daily` (last close per ISO
    week → week-over-week % return), keyed by ISO week. None on missing data.
    Never raises."""
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        date_col = "DATE(ts)" if is_sqlite else "ts::date"
        rows = conn.execute(
            text(f"""
                SELECT {date_col} AS d, close
                FROM market_price_daily
                WHERE symbol = :sym AND region = :region
                  AND close IS NOT NULL
                ORDER BY d ASC
            """),
            {"sym": symbol.upper(), "region": region},
        ).fetchall()
    except Exception:
        # region column may not be selective for some rows — retry without it.
        try:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            date_col = "DATE(ts)" if is_sqlite else "ts::date"
            rows = conn.execute(
                text(f"""
                    SELECT {date_col} AS d, close
                    FROM market_price_daily
                    WHERE symbol = :sym AND close IS NOT NULL
                    ORDER BY d ASC
                """),
                {"sym": symbol.upper()},
            ).fetchall()
        except Exception as e:
            log.warning("macro_sensitivity: price read %s failed: %s", symbol, e)
            return None

    if not rows or len(rows) < 2:
        return None

    daily: list[tuple[str, float]] = []
    for r in rows:
        try:
            daily.append((str(r[0]), float(r[1])))
        except (TypeError, ValueError):
            continue
    if len(daily) < 2:
        return None

    weekly = _weekly_last([{"date": d, "value": v} for d, v in daily])
    if len(weekly) < MACRO_SENSITIVITY_MIN_WEEKS + 1:
        return None
    return _factor_changes(weekly, pct=True)


def _ols(
    rate: list[float],
    usd: list[float],
    credit: list[float],
    y: list[float],
) -> tuple[float, float, float, float] | None:
    """Multivariate OLS via numpy lstsq: y ~ a0 + b1·rate + b2·usd + b3·credit.
    Returns (rate_beta, fx_beta, credit_beta, r2) or None. Never raises."""
    try:
        import numpy as np

        n = len(y)
        if n < MACRO_SENSITIVITY_MIN_WEEKS:
            return None
        X = np.column_stack([
            np.ones(n),
            np.asarray(rate, dtype=float),
            np.asarray(usd, dtype=float),
            np.asarray(credit, dtype=float),
        ])
        yv = np.asarray(y, dtype=float)
        # Guard against degenerate (constant) factor columns.
        if not np.all(np.isfinite(X)) or not np.all(np.isfinite(yv)):
            return None

        coef, _resid, _rank, _sv = np.linalg.lstsq(X, yv, rcond=None)
        if coef is None or len(coef) != 4:
            return None
        a0, rate_beta, fx_beta, credit_beta = (float(c) for c in coef)

        # R² from residuals.
        yhat = X @ coef
        ss_res = float(np.sum((yv - yhat) ** 2))
        ss_tot = float(np.sum((yv - np.mean(yv)) ** 2))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-18 else 0.0
        r2 = max(0.0, min(1.0, r2))

        for b in (rate_beta, fx_beta, credit_beta, r2):
            if b != b:  # NaN
                return None
        return (
            round(rate_beta, 5),
            round(fx_beta, 5),
            round(credit_beta, 5),
            round(r2, 4),
        )
    except Exception as e:
        log.warning("macro_sensitivity: OLS failed: %s", e)
        return None


def _compute_for_symbol(
    symbol: str, region: str, factor_changes: dict[str, dict[str, float]], conn
) -> dict | None:
    """Align a symbol's weekly returns to the shared factor weeks and run the
    OLS. Returns a row dict or None (insufficient overlap / degenerate).
    Never raises."""
    try:
        stock = _stock_weekly_returns(symbol, region, conn)
        if not stock:
            return None

        rate_c = factor_changes["rate"]
        usd_c = factor_changes["usd"]
        credit_c = factor_changes["credit"]

        # Inner-join on weeks present in ALL four series.
        weeks = sorted(
            set(stock) & set(rate_c) & set(usd_c) & set(credit_c)
        )
        # Respect the lookback (most-recent N weeks).
        if len(weeks) > MACRO_SENSITIVITY_LOOKBACK_WEEKS:
            weeks = weeks[-MACRO_SENSITIVITY_LOOKBACK_WEEKS:]

        if len(weeks) < MACRO_SENSITIVITY_MIN_WEEKS:
            return None

        rate = [rate_c[w] for w in weeks]
        usd = [usd_c[w] for w in weeks]
        credit = [credit_c[w] for w in weeks]
        y = [stock[w] for w in weeks]

        res = _ols(rate, usd, credit, y)
        if res is None:
            return None
        rate_beta, fx_beta, credit_beta, r2 = res
        return {
            "symbol": symbol.upper(),
            "region": region,
            "rate_beta": rate_beta,
            "fx_beta": fx_beta,
            "credit_beta": credit_beta,
            "r2": r2,
            "lookback_weeks": len(weeks),
        }
    except Exception as e:
        log.warning("macro_sensitivity: compute %s failed: %s", symbol, e)
        return None


def _persist(row: dict, conn) -> None:
    """Idempotent upsert per (symbol, region): delete then insert. Never raises."""
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            text("""
                DELETE FROM macro_sensitivities
                WHERE symbol = :symbol AND region = :region
            """),
            {"symbol": row["symbol"], "region": row["region"]},
        )
        conn.execute(
            text("""
                INSERT INTO macro_sensitivities
                  (symbol, region, rate_beta, fx_beta, credit_beta, r2,
                   lookback_weeks, run_ts)
                VALUES
                  (:symbol, :region, :rate_beta, :fx_beta, :credit_beta, :r2,
                   :lookback_weeks, :run_ts)
            """),
            {**row, "run_ts": now_iso},
        )
    except Exception as e:
        log.warning("macro_sensitivity: persist %s failed: %s", row.get("symbol"), e)


# ── Public entry points ────────────────────────────────────────────────


def run_macro_sensitivities(
    symbols: list[str] | None = None, region: str = "us"
) -> dict:
    """Batch entry point. Computes rate/fx/credit betas for each symbol and
    upserts one row per (symbol, region). Runs over active-coverage when
    `symbols` is None. Always returns {"ok": bool, ...}. Never raises."""
    if not MACRO_SENSITIVITY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        if symbols is None:
            try:
                from .coverage_manager import get_all_active_coverage_symbols
                symbols = get_all_active_coverage_symbols(region=region)
            except Exception as e:
                log.warning("macro_sensitivity: coverage fetch failed: %s", e)
                symbols = []
        symbols = [s for s in (symbols or []) if s]
        if not symbols:
            return {"ok": True, "count": 0, "reason": "no_symbols"}

        # Fetch the three macro factor series ONCE (shared across all symbols).
        factor_changes = _fetch_factor_changes()
        if not factor_changes:
            return {"ok": True, "count": 0, "skipped": True,
                    "reason": "factor_data_unavailable"}

        from ..db import get_engine
        eng = get_engine()
        count = 0
        skipped = 0
        with eng.connect() as conn:
            for sym in symbols:
                row = _compute_for_symbol(sym, region, factor_changes, conn)
                if row is None:
                    skipped += 1
                    continue
                _persist(row, conn)
                count += 1
            conn.commit()
        return {"ok": True, "count": count, "skipped": skipped,
                "total": len(symbols)}
    except Exception as e:
        log.exception("run_macro_sensitivities failed: %s", e)
        return {"ok": False, "error": str(e)}


def get_macro_sensitivity(symbol: str, region: str = "us") -> dict | None:
    """Per-symbol read helper. Returns the latest sensitivity row as a dict or
    None (no data / error). Never raises."""
    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT symbol, region, rate_beta, fx_beta, credit_beta,
                           r2, lookback_weeks, run_ts
                    FROM macro_sensitivities
                    WHERE symbol = :sym AND region = :region
                    ORDER BY run_ts DESC
                    LIMIT 1
                """),
                {"sym": symbol.upper(), "region": region},
            ).fetchone()
        return dict(row._mapping) if row else None
    except Exception as e:
        log.warning("get_macro_sensitivity(%s) failed: %s", symbol, e)
        return None
