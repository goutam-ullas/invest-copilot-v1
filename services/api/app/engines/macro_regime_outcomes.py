"""Macro regime-conditional outcomes — the base-rate layer (Macro Desk Phase 0c).

Phase 0a (`macro_history.py`) built the *labels*: a month-by-month historical
regime series, re-classified with the LIVE `macro_regime.classify_regime` ruleset
so the historical regime is consistent with the regime Dawo shows today. This
engine takes that same series and answers the question that lets macro actually
*drive* analysis:

    "Conditioned on the regime in month T, what did <bucket> return over the next
     N months, and how volatile was it?"

We compute that for three dimensions of <bucket>:

  • SECTOR  — the 11 GICS sectors, via their SPDR sector ETFs
              (XLK/XLF/XLE/XLV/XLI/XLY/XLP/XLB/XLU/XLRE/XLC).
  • REGION  — SPY=US, EFA=developed-ex-US, EEM=emerging-markets.
  • FACTOR  — the Fama-French factors (Mkt-RF, SMB, HML, RMW, CMA, Mom) from the
              free Kenneth French data library. Best-effort: if the public CSVs
              are unreachable / unparseable, factors are skipped (never stubbed).

For each (regime × dimension × bucket × horizon) we persist the **mean / median
forward return** and the **realized forward volatility** plus the **sample_n**
(how many historical months fed the cell) into `macro_regime_outcomes`. This is
the table that lets Track A condition scenario odds on history and Track B seed
top-down ideas ("late_cycle → Financials historically +X% / Tech -Y% next 12m").

REAL DATA ONLY — returns are computed from actual ETF/factor history aligned to
the regime series; nothing is synthesised. `run_regime_outcomes(region)` is the
batch entry. `get_regime_outcomes(regime, dimension, region)` is the read helper.
Never raises; no-ops gracefully when history is missing or the flag is off.
"""
from __future__ import annotations

import io
import logging
import os
import statistics
import zipfile
from typing import Any, Callable

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ── Feature flag (matches macro_history convention: default "1") ───────
MACRO_REGIME_OUTCOMES_ENABLED = os.getenv(
    "MACRO_REGIME_OUTCOMES_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Forward horizons to compute (months). 12m is the core base-rate horizon;
# 6m is cheap to add on the same alignment pass.
HORIZONS_MONTHS: tuple[int, ...] = tuple(
    int(x) for x in os.getenv("MACRO_REGIME_OUTCOME_HORIZONS", "12,6").split(",") if x.strip()
) or (12,)

# How far back to ask the price store / vendors for. ETFs don't predate ~1998;
# asking for ~30y of daily history is harmless (we just get each ETF's true
# start). Kept generous so the sample is as deep as the data allows.
_PRICE_LOOKBACK_DAYS = int(os.getenv("MACRO_REGIME_OUTCOME_LOOKBACK_DAYS", str(35 * 365)))

# Minimum forward windows required before a (regime × bucket × horizon) cell is
# persisted — guards against 1-sample cells that look authoritative but aren't.
_MIN_SAMPLE_N = int(os.getenv("MACRO_REGIME_OUTCOME_MIN_SAMPLE", "3"))


# ── Bucket → instrument maps ───────────────────────────────────────────


# GICS sector → SPDR sector ETF proxy. Bucket label is the GICS sector name so
# downstream consumers can join on `company_profiles.sector` directly.
_SECTOR_ETFS: dict[str, str] = {
    "Information Technology": "XLK",
    "Financials": "XLF",
    "Energy": "XLE",
    "Health Care": "XLV",
    "Industrials": "XLI",
    "Consumer Discretionary": "XLY",
    "Consumer Staples": "XLP",
    "Materials": "XLB",
    "Utilities": "XLU",
    "Real Estate": "XLRE",
    "Communication Services": "XLC",
}

# Region bucket → broad ETF proxy.
_REGION_ETFS: dict[str, str] = {
    "US": "SPY",
    "Developed ex-US": "EFA",
    "Emerging Markets": "EEM",
}

# Fama-French factor column → bucket label. The first two are the free
# 5-factor file; "Mom" comes from the separate momentum file.
_FF_5FACTOR_URL = os.getenv(
    "FF_5FACTOR_URL",
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_CSV.zip",
)
_FF_MOM_URL = os.getenv(
    "FF_MOM_URL",
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Momentum_Factor_CSV.zip",
)
_FF_REQUEST_TIMEOUT = float(os.getenv("FF_REQUEST_TIMEOUT", "30.0"))
# Factor columns we keep (bucket label == column header from the CSVs).
_FF_FACTOR_COLS = ("Mkt-RF", "SMB", "HML", "RMW", "CMA")
_FF_MOM_COL = "Mom"


# ── Regime series (reuse Phase 0a) ─────────────────────────────────────


def _regime_month_map() -> dict[str, str]:
    """Reuse Phase 0a's regime series builder so labels are identical to the
    macro_history tables. Returns {`YYYY-MM`: regime}. Empty on any failure."""
    try:
        from .macro_history import _build_regime_series
    except Exception as e:
        log.warning("macro_regime_outcomes: macro_history unavailable: %s", e)
        return {}
    try:
        api_key = (
            settings.FRED_API_KEY
            if hasattr(settings, "FRED_API_KEY")
            else os.getenv("FRED_API_KEY")
        )
        series, _usrec = _build_regime_series(api_key)
    except Exception as e:
        log.warning("macro_regime_outcomes: regime series build failed: %s", e)
        return {}
    return {ym: regime for ym, regime in (series or [])}


# ── Monthly-close → monthly-return helpers ─────────────────────────────


def _monthly_closes_from_history(rows: list[dict[str, Any]]) -> dict[str, float]:
    """Reduce a daily-close history ([{ts, close}]) to {`YYYY-MM`: last_close}.
    The last close in each calendar month wins (rows arrive sorted ascending,
    but we don't rely on it)."""
    by_month: dict[str, tuple[str, float]] = {}
    for r in rows or []:
        try:
            ts = str(r.get("ts") or "")
            close = r.get("close")
            if not ts or close is None:
                continue
            ym = ts[:7]
            day = ts[:10]
            prev = by_month.get(ym)
            if prev is None or day >= prev[0]:
                by_month[ym] = (day, float(close))
        except Exception:
            continue
    return {ym: v[1] for ym, v in by_month.items()}


def _monthly_returns_from_closes(closes: dict[str, float]) -> dict[str, float]:
    """Month-over-month simple return per month from end-of-month closes.
    {`YYYY-MM`: return} where return is decimal (0.05 == +5%). Only months whose
    immediately-prior calendar month also has a close are emitted."""
    out: dict[str, float] = {}
    for ym, c in closes.items():
        prev_ym = _prev_month(ym)
        pc = closes.get(prev_ym)
        if pc is not None and pc != 0:
            try:
                out[ym] = c / pc - 1.0
            except Exception:
                continue
    return out


def _prev_month(ym: str) -> str:
    try:
        y, m = (int(x) for x in ym.split("-"))
    except Exception:
        return ym
    if m == 1:
        return f"{y - 1}-12"
    return f"{y}-{m - 1:02d}"


# ── Forward-window aggregation ─────────────────────────────────────────


def _compound(returns: list[float]) -> float:
    """Compound a list of simple monthly returns into a cumulative return."""
    acc = 1.0
    for r in returns:
        acc *= (1.0 + r)
    return acc - 1.0


def _aggregate_by_regime(
    monthly_returns: dict[str, float],
    regime_by_month: dict[str, str],
    horizon: int,
) -> dict[str, dict[str, Any]]:
    """For each anchor month T that HAS a regime label and a full forward window
    of `horizon` consecutive monthly returns, compute the compounded forward
    return; bucket it by regime[T].

    Returns {regime: {fwd_returns: [...], monthly_returns: [...], n: int}}.
    `fwd_returns` feeds mean/median; `monthly_returns` (the individual months
    inside each forward window) feeds the realized-vol estimate.
    """
    months_with_ret = set(monthly_returns)
    acc: dict[str, dict[str, Any]] = {}
    for ym, regime in regime_by_month.items():
        window_months = _forward_window(ym, horizon)
        if not all(m in months_with_ret for m in window_months):
            continue  # incomplete forward window (off the end of data)
        window_returns = [monthly_returns[m] for m in window_months]
        slot = acc.setdefault(regime, {"fwd_returns": [], "monthly_returns": [], "n": 0})
        slot["fwd_returns"].append(_compound(window_returns))
        slot["monthly_returns"].extend(window_returns)
        slot["n"] += 1
    return acc


def _forward_window(ym: str, horizon: int) -> list[str]:
    """The `horizon` calendar months strictly AFTER `ym` (T+1 .. T+horizon)."""
    out: list[str] = []
    cur = ym
    for _ in range(horizon):
        cur = _next_month(cur)
        out.append(cur)
    return out


def _next_month(ym: str) -> str:
    try:
        y, m = (int(x) for x in ym.split("-"))
    except Exception:
        return ym
    if m == 12:
        return f"{y + 1}-01"
    return f"{y}-{m + 1:02d}"


def _cells_for_bucket(
    bucket: str,
    dimension: str,
    monthly_returns: dict[str, float],
    regime_by_month: dict[str, str],
) -> list[dict[str, Any]]:
    """Produce one outcome row per (regime × horizon) for a single bucket."""
    rows: list[dict[str, Any]] = []
    if not monthly_returns:
        return rows
    for horizon in HORIZONS_MONTHS:
        by_regime = _aggregate_by_regime(monthly_returns, regime_by_month, horizon)
        for regime, slot in by_regime.items():
            n = slot["n"]
            if n < _MIN_SAMPLE_N:
                continue
            fwd = slot["fwd_returns"]
            monthly = slot["monthly_returns"]
            # Realized forward vol: stdev of the monthly returns experienced
            # inside this regime's forward windows, annualised (×√12). This is
            # the "how bumpy was the ride" measure, distinct from the dispersion
            # of the N-month outcomes.
            vol: float | None = None
            if len(monthly) >= 2:
                try:
                    vol = statistics.pstdev(monthly) * (12 ** 0.5)
                except Exception:
                    vol = None
            rows.append({
                "regime": regime,
                "dimension": dimension,
                "bucket": bucket,
                "horizon_months": horizon,
                "fwd_return_mean": round(statistics.mean(fwd), 6) if fwd else None,
                "fwd_return_median": round(statistics.median(fwd), 6) if fwd else None,
                "fwd_vol": round(vol, 6) if vol is not None else None,
                "sample_n": n,
            })
    return rows


# ── Dimension builders (sector / region / factor) ──────────────────────


def _etf_monthly_returns(symbol: str) -> dict[str, float]:
    """Fetch an ETF's history via the canonical market_data path (which reads
    the store first, then self-backfills from the configured vendor), then
    reduce to monthly returns. Returns {} on any failure / no data."""
    try:
        from ..data import market_data
    except Exception as e:
        log.warning("macro_regime_outcomes: market_data unavailable: %s", e)
        return {}
    try:
        rows = market_data.fetch_daily_history(
            symbol, lookback_days=_PRICE_LOOKBACK_DAYS, region="us"
        )
    except Exception as e:
        log.warning("macro_regime_outcomes: history fetch failed for %s: %s", symbol, e)
        return {}
    closes = _monthly_closes_from_history(rows)
    return _monthly_returns_from_closes(closes)


def _build_dimension_rows(
    dimension: str,
    bucket_to_symbol: dict[str, str],
    regime_by_month: dict[str, str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for bucket, symbol in bucket_to_symbol.items():
        mr = _etf_monthly_returns(symbol)
        if not mr:
            log.info("macro_regime_outcomes: no history for %s (%s/%s)", symbol, dimension, bucket)
            continue
        rows.extend(_cells_for_bucket(bucket, dimension, mr, regime_by_month))
    return rows


# ── Fama-French factor fetch + parse (best-effort) ─────────────────────


def _fetch_ff_zip_text(url: str) -> str | None:
    """Download a Ken French CSV zip and return the inner CSV text. None on any
    failure (network, non-zip, empty) — factors are then skipped, never stubbed."""
    try:
        import requests  # local import keeps test boot light
        resp = requests.get(url, timeout=_FF_REQUEST_TIMEOUT)
        if resp.status_code != 200 or not resp.content:
            log.info("macro_regime_outcomes: FF fetch %s http %s", url, resp.status_code)
            return None
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not names:
                return None
            return zf.read(names[0]).decode("latin-1", errors="replace")
    except Exception as e:
        log.info("macro_regime_outcomes: FF fetch/parse %s failed: %s", url, e)
        return None


def _parse_ff_monthly(csv_text: str, columns: tuple[str, ...]) -> dict[str, dict[str, float]]:
    """Parse a Ken French CSV's MONTHLY section into
    {column: {`YYYY-MM`: decimal_return}}.

    The file layout: preamble lines, then a header row whose first cell is empty
    and remaining cells are factor names, then `YYYYMM, v1, v2, ...` monthly rows,
    then a blank line and an "Annual Factors:" section we must stop before.
    Values are percent (e.g. -0.39 == -0.39%); -99.99 / -999 are missing.
    """
    out: dict[str, dict[str, float]] = {c: {} for c in columns}
    header_cols: list[str] | None = None
    col_idx: dict[str, int] = {}
    for raw_line in csv_text.splitlines():
        line = raw_line.strip()
        if not line:
            if header_cols is not None:
                # Blank line after data begins → end of the monthly block.
                break
            continue
        if line.lower().startswith("annual factors"):
            break
        cells = [c.strip() for c in line.split(",")]
        # Header row: first cell empty, the wanted columns present.
        if header_cols is None:
            if cells and cells[0] == "" and any(c in cells for c in columns):
                header_cols = cells
                col_idx = {c: header_cols.index(c) for c in columns if c in header_cols}
            continue
        # Data row: first cell is a 6-digit YYYYMM.
        token = cells[0]
        if len(token) != 6 or not token.isdigit():
            # Past the monthly block (e.g. into annual YYYY rows) → stop.
            break
        ym = f"{token[:4]}-{token[4:]}"
        for c, idx in col_idx.items():
            if idx >= len(cells):
                continue
            try:
                v = float(cells[idx])
            except (TypeError, ValueError):
                continue
            if v <= -99.0:  # FF missing-data sentinels (-99.99 / -999)
                continue
            out[c][ym] = v / 100.0  # percent → decimal
    return out


def _build_factor_rows(regime_by_month: dict[str, str]) -> tuple[list[dict[str, Any]], bool]:
    """Build factor outcome rows from the Ken French library. Returns
    (rows, included). `included` is False when the library was unreachable /
    unparseable so the caller can report that factors were skipped.

    Factor returns ARE the monthly bucket returns (long-short portfolio % per
    month), so they feed the same forward-window aggregation directly.
    """
    five_txt = _fetch_ff_zip_text(_FF_5FACTOR_URL)
    mom_txt = _fetch_ff_zip_text(_FF_MOM_URL)
    if not five_txt and not mom_txt:
        return [], False

    factor_returns: dict[str, dict[str, float]] = {}
    if five_txt:
        parsed = _parse_ff_monthly(five_txt, _FF_FACTOR_COLS)
        for col, m in parsed.items():
            if m:
                factor_returns[col] = m
    if mom_txt:
        parsed_mom = _parse_ff_monthly(mom_txt, (_FF_MOM_COL,))
        m = parsed_mom.get(_FF_MOM_COL) or {}
        if m:
            factor_returns[_FF_MOM_COL] = m

    if not factor_returns:
        return [], False

    rows: list[dict[str, Any]] = []
    for factor, mr in factor_returns.items():
        rows.extend(_cells_for_bucket(factor, "factor", mr, regime_by_month))
    return rows, True


# ── Persistence (idempotent: delete + reinsert per region) ─────────────


def _persist(conn, region: str, rows: list[dict[str, Any]]) -> None:
    reg = region.lower()
    conn.execute(text("DELETE FROM macro_regime_outcomes WHERE region = :r"), {"r": reg})
    for row in rows:
        conn.execute(text("""
            INSERT INTO macro_regime_outcomes
              (region, regime, dimension, bucket, horizon_months,
               fwd_return_mean, fwd_return_median, fwd_vol, sample_n)
            VALUES
              (:region, :regime, :dimension, :bucket, :horizon,
               :rmean, :rmedian, :vol, :n)
        """), {
            "region": reg,
            "regime": row["regime"],
            "dimension": row["dimension"],
            "bucket": row["bucket"],
            "horizon": int(row["horizon_months"]),
            "rmean": row.get("fwd_return_mean"),
            "rmedian": row.get("fwd_return_median"),
            "vol": row.get("fwd_vol"),
            "n": int(row.get("sample_n") or 0),
        })


# ── Public batch entry ─────────────────────────────────────────────────


def run_regime_outcomes(region: str = "us") -> dict:
    """Batch entry. Reuses Phase 0a's monthly regime series, computes the
    regime-conditional forward return + realized vol for every (sector / region /
    factor) bucket × horizon, and persists idempotently for `region`.

    Returns {ok, rows, dimensions}. Never raises. No-ops gracefully when the flag
    is off, the regime series is empty, or no bucket has usable history.
    """
    if not MACRO_REGIME_OUTCOMES_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        regime_by_month = _regime_month_map()
        if not regime_by_month:
            log.warning("macro_regime_outcomes: no regime series, skipping")
            return {"ok": False, "reason": "no_regime_series", "rows": 0, "dimensions": []}

        all_rows: list[dict[str, Any]] = []
        dimensions: list[str] = []

        sector_rows = _build_dimension_rows("sector", _SECTOR_ETFS, regime_by_month)
        if sector_rows:
            all_rows.extend(sector_rows)
            dimensions.append("sector")

        region_rows = _build_dimension_rows("region", _REGION_ETFS, regime_by_month)
        if region_rows:
            all_rows.extend(region_rows)
            dimensions.append("region")

        factor_rows, factors_included = _build_factor_rows(regime_by_month)
        if factor_rows:
            all_rows.extend(factor_rows)
            dimensions.append("factor")

        if not all_rows:
            log.warning("macro_regime_outcomes: no usable bucket history, skipping persist")
            return {"ok": False, "reason": "no_bucket_history", "rows": 0, "dimensions": []}

        from ..db import get_engine
        with get_engine().connect() as conn:
            _persist(conn, region, all_rows)
            try:
                conn.commit()
            except Exception:
                pass

        log.info(
            "macro_regime_outcomes: %s — %d rows over dimensions=%s (factors_included=%s)",
            region, len(all_rows), dimensions, factors_included,
        )
        return {
            "ok": True,
            "rows": len(all_rows),
            "dimensions": dimensions,
            "factors_included": factors_included,
        }
    except Exception as e:
        log.exception("macro_regime_outcomes: run failed: %s", e)
        return {"ok": False, "error": str(e)}


# ── Per-read helper (list | None, never raise) ─────────────────────────


def get_regime_outcomes(
    regime: str,
    dimension: str | None = None,
    region: str = "us",
) -> list | None:
    """Read the regime-conditional outcomes for a regime, optionally filtered to
    a single dimension ('sector' | 'region' | 'factor').

    Returns a list of
      {regime, region, dimension, bucket, horizon_months,
       fwd_return_mean, fwd_return_median, fwd_vol, sample_n}
    sorted by (dimension, horizon_months, fwd_return_mean desc), or None on
    empty / error.
    """
    try:
        from ..db import get_engine
        params: dict[str, Any] = {"r": region.lower(), "reg": regime}
        sql = """
            SELECT regime, dimension, bucket, horizon_months,
                   fwd_return_mean, fwd_return_median, fwd_vol, sample_n
            FROM macro_regime_outcomes
            WHERE region = :r AND regime = :reg
        """
        if dimension:
            sql += " AND dimension = :dim"
            params["dim"] = dimension
        with get_engine().connect() as conn:
            rows = conn.execute(text(sql), params).fetchall()
        if not rows:
            return None
        out = [
            {
                "regime": r[0],
                "region": region.lower(),
                "dimension": r[1],
                "bucket": r[2],
                "horizon_months": int(r[3]) if r[3] is not None else None,
                "fwd_return_mean": float(r[4]) if r[4] is not None else None,
                "fwd_return_median": float(r[5]) if r[5] is not None else None,
                "fwd_vol": float(r[6]) if r[6] is not None else None,
                "sample_n": int(r[7]) if r[7] is not None else None,
            }
            for r in rows
        ]
        out.sort(key=lambda d: (
            d["dimension"],
            d["horizon_months"] or 0,
            -(d["fwd_return_mean"] if d["fwd_return_mean"] is not None else -1e9),
        ))
        return out
    except Exception as e:
        log.debug("get_regime_outcomes(%s) failed: %s", regime, e)
        return None
