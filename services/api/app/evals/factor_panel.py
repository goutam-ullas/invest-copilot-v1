# app/evals/factor_panel.py
"""P1 — deep, point-in-time MACRO FACTOR PANEL for the structured forecaster.

The prod `macro_fred_series` table only ingests 5 series (DGS10, DGS2, FEDFUNDS,
UNRATE, CPIAUCSL). To recompute per-name macro factor loadings PIT we need a wider
set of *deep-history* factor innovations. This module backfills a focused factor
set from FRED's KEYLESS public CSV endpoint (full history, no API key) into
`macro_fred_series` (additive — new series_ids only, the existing 5 are left
untouched), and exposes a PIT weekly factor-innovation frame.

Factors (the macro state a stock loads on):
  rate_10y   DGS10        10y Treasury yield          (Δ level)
  rate_2y    DGS2         2y Treasury yield            (Δ level)
  curve      T10Y2Y       10y-2y term spread           (Δ level)
  credit     BAMLH0A0HYM2 HY OAS credit spread         (Δ level)
  usd        DTWEXBGS     broad trade-weighted USD     (log return)
  growth     INDPRO       industrial production        (log YoY, monthly)
  infl_exp   T10YIE       10y breakeven inflation      (Δ level)
  vol        VIXCLS       equity implied vol           (Δ log)

Everything here is deterministic and PIT: `factor_frame(as_of)` only reads
observations dated <= as_of. No LLM.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import text

from ..engines.expectations import common

log = logging.getLogger(__name__)

# series_id -> (factor_name, transform). Transform applied when building innovations.
#   dlevel = first difference of the level; logret = log return; logyoy = log(x/x_1y)
BACKFILL_SERIES: dict[str, tuple[str, str]] = {
    "T10Y2Y": ("curve", "dlevel"),
    "BAA10Y": ("credit", "dlevel"),      # Moody's Baa - 10Y spread, deep to 1986 (HY OAS won't serve deep)
    "DTWEXBGS": ("usd", "logret"),
    "INDPRO": ("growth", "logyoy"),
    "T10YIE": ("infl_exp", "dlevel"),
    "VIXCLS": ("vol", "dlogret"),
}
# The existing 5 series we also read (already deep in macro_fred_series).
EXISTING_SERIES: dict[str, tuple[str, str]] = {
    "DGS10": ("rate_10y", "dlevel"),
    "DGS2": ("rate_2y", "dlevel"),
}
# Full factor set used for the per-name beta regression.
FACTORS = ("rate_10y", "curve", "credit", "usd", "growth", "infl_exp", "vol")
_SERIES_FOR_FACTOR = {f: sid for sid, (f, _) in {**BACKFILL_SERIES, **EXISTING_SERIES}.items()}
_TRANSFORM = {f: tr for _, (f, tr) in {**BACKFILL_SERIES, **EXISTING_SERIES}.items()}

# cosd forces full deep history (some series otherwise default to a short recent window)
_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd=1990-01-01"


# --------------------------------------------------------------------------- #
# Backfill (idempotent, additive)                                             #
# --------------------------------------------------------------------------- #
def _fetch_csv(series_id: str) -> list[tuple[str, float]]:
    """Full-history observations from FRED's keyless CSV endpoint."""
    import requests
    url = _CSV_URL.format(sid=series_id)
    resp = requests.get(url, timeout=30.0)
    resp.raise_for_status()
    out: list[tuple[str, float]] = []
    lines = resp.text.splitlines()
    for row in lines[1:]:                       # skip header (DATE,SERIES)
        parts = row.split(",")
        if len(parts) < 2:
            continue
        d, v = parts[0].strip(), parts[1].strip()
        if not d or v in ("", "."):
            continue
        try:
            out.append((d, float(v)))
        except ValueError:
            continue
    return out


def ensure_factor_panel(conn, *, region: str = "us", refresh: bool = False) -> dict[str, Any]:
    """Backfill BACKFILL_SERIES into macro_fred_series. Idempotent.

    Only touches the new series_ids; the existing 5 prod series are left alone.
    Set refresh=True to re-pull (delete+reinsert) a series.
    """
    written: dict[str, int] = {}
    for series_id in BACKFILL_SERIES:
        try:
            have = conn.execute(text(
                "SELECT count(*) FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                {"s": series_id, "r": region}).scalar() or 0
            if have and not refresh:
                written[series_id] = 0            # already present
                continue
            obs = _fetch_csv(series_id)
            if not obs:
                log.warning("factor_panel: no obs for %s", series_id)
                written[series_id] = 0
                continue
            params = [{"rid": uuid.uuid4().hex, "r": region, "s": series_id,
                       "d": d, "v": v, "src": f"fred_csv:{series_id}"} for d, v in obs]
            with conn.begin_nested():
                conn.execute(text(
                    "DELETE FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                    {"s": series_id, "r": region})
                conn.execute(text("""
                    INSERT INTO macro_fred_series
                      (row_id, region, series_id, date, value, source_ref, created_at, updated_at)
                    VALUES (:rid, :r, :s, :d, :v, :src, now(), now())
                """), params)                     # executemany (bulk)
            written[series_id] = len(obs)
        except Exception as e:
            log.warning("factor_panel backfill %s failed: %s", series_id, e)
            written[series_id] = -1
    return {"ok": True, "written": written}


# --------------------------------------------------------------------------- #
# PIT factor frame                                                            #
# --------------------------------------------------------------------------- #
def load_series(conn, series_id: str, region: str = "us") -> list[tuple[Any, float]]:
    """Ascending [(date, value)] for one series."""
    rows = conn.execute(text(
        "SELECT date, value FROM macro_fred_series WHERE series_id=:s AND region=:r "
        "AND value IS NOT NULL ORDER BY date"), {"s": series_id, "r": region}).fetchall()
    out: list[tuple[Any, float]] = []
    for d, v in rows:
        dt = common._to_dt(str(d)[:10])
        if dt is not None and v is not None:
            out.append((dt, float(v)))
    return out


def _asof(series: list[tuple[Any, float]], target) -> float | None:
    val = None
    for d, v in series:
        if d <= target:
            val = v
        else:
            break
    return val


def _weekly_innovations(series: list[tuple[Any, float]], transform: str,
                        as_of, lookback_weeks: int) -> dict[Any, float]:
    """Weekly innovation series ending at as_of, {week_monday: innovation}.

    Sampled at weekly (7-day) grid points back from as_of; PIT (only data <= as_of).
    Binary-search as-of lookup (series is ascending) — hot path.
    """
    import bisect
    from datetime import timedelta
    if not series:
        return {}
    dates = [d for d, _ in series]
    vals = [v for _, v in series]

    def asof(t):
        i = bisect.bisect_right(dates, t) - 1
        return vals[i] if i >= 0 else None

    out: dict[Any, float] = {}
    for k in range(lookback_weeks):
        t1 = as_of - timedelta(days=7 * k)
        t0 = t1 - timedelta(days=7)
        v1 = asof(t1)
        if transform == "logyoy":
            v0 = asof(t1 - timedelta(days=365))
        else:
            v0 = asof(t0)
        if v1 is None or v0 is None:
            continue
        if transform == "dlevel":
            inn = v1 - v0
        elif transform == "logret":
            inn = (v1 / v0 - 1.0) if v0 > 0 else None
        elif transform in ("logyoy", "dlogret"):
            import math
            inn = math.log(v1 / v0) if (v0 > 0 and v1 > 0) else None
        else:
            inn = v1 - v0
        if inn is not None:
            out[t1] = inn                       # keyed by datetime (aligns w/ price series)
    return out


def load_factor_cache(conn, region: str = "us") -> dict[str, list[tuple[Any, float]]]:
    """{factor: raw series} loaded ONCE — pass to factor_frame to avoid per-anchor reloads."""
    cache: dict[str, list[tuple[Any, float]]] = {}
    for f in FACTORS:
        sid = _SERIES_FOR_FACTOR.get(f)
        if sid:
            cache[f] = load_series(conn, sid, region)
    return cache


def factor_frame(conn, *, as_of, lookback_weeks: int = 156, region: str = "us",
                 cache: dict[str, list[tuple[Any, float]]] | None = None,
                 factors: tuple[str, ...] | list[str] | None = None
                 ) -> dict[str, dict[Any, float]]:
    """{factor: {week: innovation}} ending at as_of, PIT. Weekly frequency.

    Pass `cache` (from load_factor_cache) to build in-memory without DB reads.
    Pass `factors` (a subset of FACTORS) for leave-one-out / ablation studies.
    """
    if isinstance(as_of, str):
        as_of = common._to_dt(as_of)
    frame: dict[str, dict[Any, float]] = {}
    for f in (factors if factors is not None else FACTORS):
        series = cache.get(f) if cache is not None else None
        if series is None:
            sid = _SERIES_FOR_FACTOR.get(f)
            if not sid:
                continue
            series = load_series(conn, sid, region)
        frame[f] = _weekly_innovations(series, _TRANSFORM[f], as_of, lookback_weeks)
    return frame
