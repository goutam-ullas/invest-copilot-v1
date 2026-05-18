"""Macro panel engine — daily spot panel of macroeconomic indicators.

Persists ~25 indicators (rates / credit / inflation / growth / labor /
consumer / debt / activity / cross-asset / cycle / geopolitics) into
the `macro_panel` table once a day, then exposes read helpers that the
downstream overlays consume:

  • `_compute_wacc` reads `dgs10` + `bamlh0a0hym2` for live RFR + ERP.
  • `assumptions_researcher._apply_macro_tilt` reads `recproba`,
    `usslind_yoy`, `t10y2y`, `vixcls`, `gpr_index` to nudge bull/base/
    bear weights.
  • `lead_analyst.build_macro_context_block` reads the same series to
    write a `## MACRO CONTEXT` prompt block.

Most series come from FRED via the existing
`macro_sources/fred_client.fetch_series` helper (free, 120 req/min).
GPR (Caldara-Iacoviello) is a monthly CSV from matteoiacoviello.com —
fetched optionally; falls back gracefully when unavailable.

Idempotent: re-running the cron upserts on (asof_date, indicator) so
no duplicates. Returns `{ok, n_series, n_updates}` from
`refresh_macro_panel()` — never raises.
"""
from __future__ import annotations

import csv
import io
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable

import httpx
from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ── Feature flag ──────────────────────────────────────────────────────
MACRO_PANEL_REFRESH_ENABLED = os.getenv(
    "MACRO_PANEL_REFRESH_ENABLED", "1"
).lower() in ("1", "true", "yes")


# ── Series catalog ────────────────────────────────────────────────────


@dataclass
class MacroSeries:
    indicator: str  # canonical internal key
    fred_id: str | None  # None → not from FRED
    category: str
    transform: str = "latest"  # "latest" | "yoy_pct" | "mom_diff"


INDICATORS: list[MacroSeries] = [
    # Rates
    MacroSeries("dgs2", "DGS2", "rates"),
    MacroSeries("dgs10", "DGS10", "rates"),
    MacroSeries("dgs30", "DGS30", "rates"),
    MacroSeries("t10y2y", "T10Y2Y", "rates"),
    MacroSeries("t10y3m", "T10Y3M", "rates"),
    MacroSeries("dfii10", "DFII10", "rates"),  # 10Y real yield (TIPS)
    # Credit
    MacroSeries("bamlh0a0hym2", "BAMLH0A0HYM2", "credit"),  # HY OAS
    MacroSeries("bamlc0a0cm", "BAMLC0A0CM", "credit"),  # IG OAS
    # Inflation
    MacroSeries("cpi_yoy", "CPIAUCSL", "inflation", transform="yoy_pct"),
    MacroSeries("core_cpi_yoy", "CPILFESL", "inflation", transform="yoy_pct"),
    MacroSeries("t5yifr", "T5YIFR", "inflation"),  # 5Y5Y forward break-even
    # Growth
    MacroSeries("gdpnow", "GDPNOW", "growth"),
    MacroSeries("lei_yoy", "USSLIND", "growth", transform="yoy_pct"),
    # Labor
    MacroSeries("unrate", "UNRATE", "labor"),
    MacroSeries("payems_mom", "PAYEMS", "labor", transform="mom_diff"),
    MacroSeries("icsa_4wma", "IC4WSA", "labor"),
    # Consumer
    MacroSeries("retail_yoy", "RSAFS", "consumer", transform="yoy_pct"),
    MacroSeries("pce_yoy", "PCE", "consumer", transform="yoy_pct"),
    MacroSeries("umcsent", "UMCSENT", "consumer"),
    # Debt
    MacroSeries("tdsp", "TDSP", "debt"),  # household debt-service ratio
    MacroSeries("federal_debt_gdp", "GFDEGDQ188S", "debt"),
    # Activity
    MacroSeries("ism_mfg", "AMTMNO", "activity"),  # mfg new orders as PMI proxy
    # Cross-asset
    MacroSeries("vixcls", "VIXCLS", "cross_asset"),
    MacroSeries("dtwexbgs", "DTWEXBGS", "cross_asset"),  # DXY broad
    MacroSeries("dcoilwtico", "DCOILWTICO", "cross_asset"),
    MacroSeries("gold", "GOLDPMGBD228NLBM", "cross_asset"),
    # Cycle
    MacroSeries("recproba", "RECPROUSM156N", "cycle"),  # NY Fed recession prob
    # Geopolitics (non-FRED; pulled separately)
    MacroSeries("gpr_index", None, "geopolitics"),
]


# ── Fetch helpers ─────────────────────────────────────────────────────


def _fetch_fred_observations(
    series_id: str,
    *,
    start_date: str | None = None,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """Thin wrapper over the existing fred_client.fetch_series. Returns
    a list of {date, value} or []."""
    try:
        from .macro_sources import fred_client
    except Exception as e:
        log.warning("macro_panel: fred_client unavailable: %s", e)
        return []
    resp = fred_client.fetch_series(
        series_id, start_date=start_date, api_key=api_key
    )
    if not resp.get("ok"):
        log.warning(
            "macro_panel: FRED fetch %s failed: %s",
            series_id,
            resp.get("reason"),
        )
        return []
    return resp.get("observations") or []


def _value_from_transform(obs: list[dict[str, Any]], transform: str) -> tuple[str, float] | None:
    """Reduce a FRED observation series to (latest_date, value) given a
    transform. Returns None when not enough data."""
    if not obs:
        return None
    if transform == "latest":
        last = obs[-1]
        try:
            return (str(last["date"]), float(last["value"]))
        except Exception:
            return None
    if transform == "yoy_pct":
        # Find observation ~12 months before the latest with a non-null value.
        try:
            last = obs[-1]
            last_v = float(last["value"])
            last_date = datetime.fromisoformat(str(last["date"]))
            cutoff = last_date - timedelta(days=360)
            prior = None
            for ob in reversed(obs[:-1]):
                d = datetime.fromisoformat(str(ob["date"]))
                if d <= cutoff and ob.get("value") not in (None, ""):
                    prior = float(ob["value"])
                    break
            if prior is None or prior == 0:
                return None
            return (str(last["date"]), (last_v / prior - 1) * 100)
        except Exception:
            return None
    if transform == "mom_diff":
        # Month-over-month difference in level (e.g. NFP).
        try:
            if len(obs) < 2:
                return None
            last_v = float(obs[-1]["value"])
            prev_v = float(obs[-2]["value"])
            return (str(obs[-1]["date"]), last_v - prev_v)
        except Exception:
            return None
    log.warning("macro_panel: unknown transform %r", transform)
    return None


def _fetch_gpr_index() -> tuple[str, float] | None:
    """Fetch the latest Caldara-Iacoviello Geopolitical Risk Index.

    The authors publish a monthly CSV. Returns (asof_date, value) or
    None when the fetch fails (which is fine — engine carries the
    last-known value via the panel's prior row).
    """
    url = os.getenv(
        "GPR_INDEX_URL",
        "https://www.matteoiacoviello.com/gpr_files/gpr_daily.csv",
    )
    try:
        resp = httpx.get(url, timeout=15.0)
        resp.raise_for_status()
    except Exception as e:
        log.info("macro_panel: GPR fetch skipped: %s", e)
        return None
    try:
        reader = csv.DictReader(io.StringIO(resp.text))
        rows = list(reader)
        if not rows:
            return None
        last = rows[-1]
        # The daily file has columns 'DATE' / 'GPRD' (daily index).
        date_str = last.get("DATE") or last.get("date") or last.get("Date")
        value = (
            last.get("GPRD")
            or last.get("gprd")
            or last.get("GPR")
            or last.get("gpr")
        )
        if not date_str or value in (None, "", "."):
            return None
        return (str(date_str), float(value))
    except Exception as e:
        log.info("macro_panel: GPR parse failed: %s", e)
        return None


# ── Persistence ───────────────────────────────────────────────────────


def _upsert_panel_row(
    conn, asof_date: str, indicator: str, value: float, source: str, category: str
) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    params = {
        "asof": asof_date,
        "ind": indicator,
        "val": float(value),
        "src": source,
        "cat": category,
    }
    if is_sqlite:
        conn.execute(text("""
            INSERT INTO macro_panel (asof_date, indicator, value, source, category)
            VALUES (:asof, :ind, :val, :src, :cat)
            ON CONFLICT(asof_date, indicator)
            DO UPDATE SET value = excluded.value, source = excluded.source, category = excluded.category
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO macro_panel (asof_date, indicator, value, source, category)
            VALUES (:asof, :ind, :val, :src, :cat)
            ON CONFLICT (asof_date, indicator)
            DO UPDATE SET value = EXCLUDED.value, source = EXCLUDED.source, category = EXCLUDED.category
        """), params)


# ── Public API ────────────────────────────────────────────────────────


def refresh_macro_panel() -> dict:
    """Daily refresh. Pulls every series in INDICATORS, persists to
    `macro_panel`. Returns {ok, n_series, n_updates}. Never raises."""
    if not MACRO_PANEL_REFRESH_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        from ..db import get_engine
        eng = get_engine()
        api_key = settings.FRED_API_KEY if hasattr(settings, "FRED_API_KEY") else os.getenv("FRED_API_KEY")
        # FRED needs at least a 2-year window to compute YoY transforms.
        start_date = (date.today() - timedelta(days=2 * 365)).isoformat()
        n_updates = 0
        n_series = 0
        with eng.connect() as conn:
            for s in INDICATORS:
                try:
                    if s.fred_id is None and s.indicator == "gpr_index":
                        gpr = _fetch_gpr_index()
                        if gpr is None:
                            continue
                        asof, val = gpr
                        _upsert_panel_row(conn, asof, s.indicator, val, "gpr", s.category)
                        n_updates += 1
                        n_series += 1
                        continue
                    if not s.fred_id:
                        continue
                    obs = _fetch_fred_observations(
                        s.fred_id, start_date=start_date, api_key=api_key
                    )
                    if not obs:
                        continue
                    reduced = _value_from_transform(obs, s.transform)
                    if reduced is None:
                        continue
                    asof, val = reduced
                    _upsert_panel_row(conn, asof, s.indicator, val, "fred", s.category)
                    n_updates += 1
                    n_series += 1
                except Exception as e:
                    log.warning(
                        "macro_panel: indicator %s failed: %s", s.indicator, e
                    )
            try:
                conn.commit()
            except Exception:
                pass
        log.info("macro_panel: refresh done — %d series, %d updates", n_series, n_updates)
        return {"ok": True, "n_series": n_series, "n_updates": n_updates}
    except Exception as e:
        log.exception("macro_panel: refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def get_latest_panel(conn=None) -> dict[str, float]:
    """Single read of the LATEST value per indicator. Returns
    {indicator: value}. Empty dict on error or empty table."""
    owns_conn = conn is None
    if owns_conn:
        try:
            from ..db import get_engine
            conn = get_engine().connect()
        except Exception:
            return {}
    try:
        is_pg = conn.engine.dialect.name != "sqlite"
        if is_pg:
            rows = conn.execute(text("""
                SELECT DISTINCT ON (indicator) indicator, value
                FROM macro_panel
                ORDER BY indicator, asof_date DESC
            """)).fetchall()
        else:
            rows = conn.execute(text("""
                SELECT indicator, value
                FROM macro_panel mp1
                WHERE asof_date = (
                  SELECT MAX(asof_date) FROM macro_panel mp2 WHERE mp2.indicator = mp1.indicator
                )
            """)).fetchall()
        out = {r[0]: float(r[1]) for r in rows if r[1] is not None}
        return out
    except Exception as e:
        log.debug("get_latest_panel failed: %s", e)
        return {}
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def get_signal(indicator: str, conn=None) -> float | None:
    """Read the latest value for a single indicator."""
    panel = get_latest_panel(conn)
    return panel.get(indicator)


def get_trend(
    indicator: str, lookback_days: int = 90, conn=None
) -> dict | None:
    """Return {value, prior, change, change_pct, direction} comparing the
    latest reading to one ~lookback_days back. None when insufficient
    history."""
    owns_conn = conn is None
    if owns_conn:
        try:
            from ..db import get_engine
            conn = get_engine().connect()
        except Exception:
            return None
    try:
        rows = conn.execute(text("""
            SELECT asof_date, value FROM macro_panel
            WHERE indicator = :ind
            ORDER BY asof_date DESC
            LIMIT 250
        """), {"ind": indicator}).fetchall()
        if len(rows) < 2:
            return None
        latest_date_str, latest_val = rows[0][0], float(rows[0][1])
        try:
            latest_dt = datetime.fromisoformat(str(latest_date_str)[:10])
        except Exception:
            return None
        cutoff = latest_dt - timedelta(days=lookback_days)
        prior_val = None
        for d_str, v in rows[1:]:
            try:
                d = datetime.fromisoformat(str(d_str)[:10])
            except Exception:
                continue
            if d <= cutoff:
                prior_val = float(v)
                break
        if prior_val is None:
            prior_val = float(rows[-1][1])  # oldest in window
        change = latest_val - prior_val
        change_pct = (
            (change / abs(prior_val) * 100) if prior_val != 0 else None
        )
        direction = "rising" if change > 0 else "falling" if change < 0 else "stable"
        return {
            "value": latest_val,
            "prior": prior_val,
            "change": change,
            "change_pct": change_pct,
            "direction": direction,
        }
    except Exception as e:
        log.debug("get_trend(%s) failed: %s", indicator, e)
        return None
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
