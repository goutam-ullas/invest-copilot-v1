"""Regional flow proxy — relative strength of regional ETFs vs SPY.

Phase 2 of the news/macro plan. The paid cross-region flow feeds
(EPFR, Lipper, Bloomberg BPIPE) are out of scope; this engine builds
a free-tier proxy from regional-ETF total returns + volume z-scores
using the existing Polygon daily aggregates endpoint.

Universe (5 regions, US is the baseline):

  US → SPY  (benchmark; rs_vs_spx_* always 0)
  EU → EZU  (iShares MSCI Eurozone)
  GB → EWU  (iShares MSCI United Kingdom)
  JP → EWJ  (iShares MSCI Japan)
  CN → FXI  (iShares China Large-Cap)

For each region we pull ~14 months of daily aggregates and compute:

  return_30d_pct, return_90d_pct, return_ytd_pct          (% change)
  rs_vs_spx_30d, rs_vs_spx_90d, rs_vs_spx_ytd             (region − US, pp)
  volume_z_30d                                            (30d vs 1y mean)

Idempotent — re-running just upserts the same row keyed on
(region, asof_date).
"""
from __future__ import annotations

import json
import logging
import os
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..integrations.polygon import get_daily_aggs

log = logging.getLogger(__name__)


REGIONAL_FLOW_ENABLED = os.getenv("REGIONAL_FLOW_ENABLED", "1").lower() in ("1", "true", "yes")
US_BASELINE = "SPY"

REGIONAL_ETFS: dict[str, str] = {
    "US": US_BASELINE,
    "EU": "EZU",
    "GB": "EWU",
    "JP": "EWJ",
    "CN": "FXI",
}


def _fetch_history(symbol: str, days: int = 420) -> list[dict[str, Any]]:
    """Pull `days` of daily aggregates from Polygon. Returns asc-sorted
    list of {t, c, v, ...}. Returns [] on any failure (caller logs)."""
    now = datetime.now(timezone.utc)
    from_ts = int((now - timedelta(days=days)).timestamp())
    to_ts = int(now.timestamp())
    try:
        rows = get_daily_aggs(symbol, from_ts=from_ts, to_ts=to_ts, adjusted=True)
        return rows or []
    except Exception as e:
        log.warning("regional_flow: polygon fetch failed for %s: %s", symbol, e)
        return []


def _trailing_return(history: list[dict[str, Any]], n_days: int) -> float | None:
    """% change of close[n] vs close[-1]. None when window not covered."""
    if len(history) <= n_days:
        return None
    try:
        latest = float(history[-1]["c"])
        past = float(history[-1 - n_days]["c"])
        if past <= 0:
            return None
        return ((latest - past) / past) * 100.0
    except Exception:
        return None


def _ytd_return(history: list[dict[str, Any]]) -> float | None:
    """% change from first trading day of current calendar year to latest."""
    if not history:
        return None
    try:
        latest = float(history[-1]["c"])
        latest_ts = history[-1]["t"]  # ms epoch
        latest_dt = datetime.fromtimestamp(latest_ts / 1000.0, tz=timezone.utc)
        year_start = datetime(latest_dt.year, 1, 1, tzinfo=timezone.utc)
        ystart_ms = int(year_start.timestamp() * 1000)
        # Find the first bar >= year_start.
        anchor = None
        for r in history:
            if r.get("t", 0) >= ystart_ms:
                anchor = r
                break
        if anchor is None:
            return None
        first = float(anchor["c"])
        if first <= 0:
            return None
        return ((latest - first) / first) * 100.0
    except Exception:
        return None


def _volume_z_30d(history: list[dict[str, Any]]) -> float | None:
    """30d mean volume vs 1y mean volume, expressed as z-score."""
    if len(history) < 60:
        return None
    try:
        vols = [float(r.get("v") or 0) for r in history if (r.get("v") or 0) > 0]
        if len(vols) < 60:
            return None
        last30 = vols[-30:]
        baseline = vols[-252:] if len(vols) >= 252 else vols
        mean_last = statistics.fmean(last30)
        mean_base = statistics.fmean(baseline)
        std_base = statistics.pstdev(baseline) if len(baseline) > 1 else 0.0
        if std_base <= 0:
            return None
        return (mean_last - mean_base) / std_base
    except Exception:
        return None


def _compute_row(
    region: str,
    etf: str,
    history: list[dict[str, Any]],
    spy_history: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Build one row of regional_flow_proxy for the latest available day."""
    if not history:
        return None
    latest_ts = history[-1].get("t")
    if not latest_ts:
        return None
    asof = datetime.fromtimestamp(latest_ts / 1000.0, tz=timezone.utc).date().isoformat()

    r_30 = _trailing_return(history, 30)
    r_90 = _trailing_return(history, 90)
    r_ytd = _ytd_return(history)

    spy_30 = _trailing_return(spy_history, 30)
    spy_90 = _trailing_return(spy_history, 90)
    spy_ytd = _ytd_return(spy_history)

    rs_30 = (r_30 - spy_30) if (r_30 is not None and spy_30 is not None) else None
    rs_90 = (r_90 - spy_90) if (r_90 is not None and spy_90 is not None) else None
    rs_ytd = (r_ytd - spy_ytd) if (r_ytd is not None and spy_ytd is not None) else None

    if region == "US":
        # By definition the baseline has zero relative strength vs itself.
        rs_30 = 0.0 if r_30 is not None else None
        rs_90 = 0.0 if r_90 is not None else None
        rs_ytd = 0.0 if r_ytd is not None else None

    return {
        "region": region,
        "asof_date": asof,
        "primary_etf": etf,
        "close": float(history[-1].get("c") or 0) or None,
        "return_30d_pct": r_30,
        "return_90d_pct": r_90,
        "return_ytd_pct": r_ytd,
        "rs_vs_spx_30d": rs_30,
        "rs_vs_spx_90d": rs_90,
        "rs_vs_spx_ytd": rs_ytd,
        "volume_z_30d": _volume_z_30d(history),
        "data_json": json.dumps({
            "etf": etf,
            "n_bars": len(history),
            "computed_at": datetime.now(timezone.utc).isoformat(),
        }),
    }


def _upsert(conn, row: dict[str, Any]) -> None:
    """Upsert one regional_flow_proxy row."""
    conn.execute(
        text("""
            INSERT INTO regional_flow_proxy
                (region, asof_date, primary_etf, close,
                 return_30d_pct, return_90d_pct, return_ytd_pct,
                 rs_vs_spx_30d, rs_vs_spx_90d, rs_vs_spx_ytd,
                 volume_z_30d, data_json)
            VALUES
                (:region, :asof_date, :primary_etf, :close,
                 :r30, :r90, :rytd,
                 :rs30, :rs90, :rsytd,
                 :vz30, :data_json)
            ON CONFLICT (region, asof_date) DO UPDATE SET
                primary_etf    = EXCLUDED.primary_etf,
                close          = EXCLUDED.close,
                return_30d_pct = EXCLUDED.return_30d_pct,
                return_90d_pct = EXCLUDED.return_90d_pct,
                return_ytd_pct = EXCLUDED.return_ytd_pct,
                rs_vs_spx_30d  = EXCLUDED.rs_vs_spx_30d,
                rs_vs_spx_90d  = EXCLUDED.rs_vs_spx_90d,
                rs_vs_spx_ytd  = EXCLUDED.rs_vs_spx_ytd,
                volume_z_30d   = EXCLUDED.volume_z_30d,
                data_json      = EXCLUDED.data_json
        """),
        {
            "region": row["region"],
            "asof_date": row["asof_date"],
            "primary_etf": row["primary_etf"],
            "close": row["close"],
            "r30": row["return_30d_pct"],
            "r90": row["return_90d_pct"],
            "rytd": row["return_ytd_pct"],
            "rs30": row["rs_vs_spx_30d"],
            "rs90": row["rs_vs_spx_90d"],
            "rsytd": row["rs_vs_spx_ytd"],
            "vz30": row["volume_z_30d"],
            "data_json": row["data_json"],
        },
    )


def refresh_regional_flow() -> dict[str, Any]:
    """Pull latest daily history for each regional ETF + persist a
    derived-metrics row keyed on (region, today). Idempotent. Returns
    {"ok": bool, "n_regions": int, ...}; never raises."""
    if not REGIONAL_FLOW_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        eng = get_engine()
        spy_hist = _fetch_history(US_BASELINE)
        if not spy_hist:
            return {"ok": False, "error": "spy_baseline_fetch_failed"}

        n_ok = 0
        n_fail = 0
        with eng.connect() as conn:
            for region, etf in REGIONAL_ETFS.items():
                hist = spy_hist if region == "US" else _fetch_history(etf)
                row = _compute_row(region, etf, hist, spy_hist)
                if row is None:
                    n_fail += 1
                    continue
                try:
                    _upsert(conn, row)
                    n_ok += 1
                except Exception as e:
                    log.warning("regional_flow: upsert failed for %s: %s", region, e)
                    n_fail += 1
            conn.commit()
        return {"ok": True, "n_regions": n_ok, "n_failed": n_fail}
    except Exception as e:
        log.exception("regional_flow: refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def get_latest_flow(conn=None) -> list[dict[str, Any]]:
    """Return latest row per region. Empty list when no data."""
    try:
        eng = get_engine() if conn is None else None
        own = False
        if conn is None:
            conn = eng.connect()
            own = True
        try:
            rows = conn.execute(
                text("""
                    SELECT region, asof_date, primary_etf, close,
                           return_30d_pct, return_90d_pct, return_ytd_pct,
                           rs_vs_spx_30d, rs_vs_spx_90d, rs_vs_spx_ytd,
                           volume_z_30d
                      FROM regional_flow_proxy
                     WHERE (region, asof_date) IN (
                       SELECT region, MAX(asof_date)
                         FROM regional_flow_proxy
                        GROUP BY region
                     )
                     ORDER BY region
                """),
            ).fetchall()
        finally:
            if own:
                conn.close()
    except Exception as e:
        log.debug("regional_flow.get_latest_flow failed: %s", e)
        return []

    return [dict(r._mapping) if hasattr(r, "_mapping") else dict(r) for r in rows]
