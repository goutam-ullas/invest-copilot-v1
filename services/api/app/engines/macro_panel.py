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

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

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
    region: str = "US"  # "US" | "EU" | "GB" | "JP" | "CN" | "global"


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
    # 2026-05-18 — was USSLIND (Philadelphia Fed state coincident, not a
    # leading composite). Switched to USPHCI (Coincident Economic
    # Activity Index for the US) as the cycle-tracking proxy. True LEI
    # (Conference Board) is paywalled and not on FRED.
    MacroSeries("lei_yoy", "USPHCI", "growth", transform="yoy_pct"),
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
    # 2026-05-18 — gold removed. Both LBMA London fixings
    # (GOLDPMGBD228NLBM, GOLDAMGBD228NLBM) return 400 from FRED — the
    # ICE-published series was retired. The remaining cross-asset
    # signals (VIX, DXY, WTI) cover risk + liquidity for our purposes;
    # gold can be added back via an FMP or Polygon path when needed.
    # Cycle
    MacroSeries("recproba", "RECPROUSM156N", "cycle"),  # NY Fed recession prob
    # Geopolitics — was Caldara-Iacoviello GPR (matteoiacoviello.com).
    # 2026-05-18 — the GPR site retired its CSV publishing path and now
    # ships .xls (CDFV2 Excel) which would require an xlrd dep just for
    # this one series. Switched to USEPUINDXD (US Economic Policy
    # Uncertainty Daily, Baker-Bloom-Davis) — same conceptual signal,
    # daily resolution, on FRED. Naming kept as `gpr_index` so
    # downstream readers don't need to change.
    MacroSeries("gpr_index", "USEPUINDXD", "geopolitics"),
    # ── Regional rates (PR 1 of global macro coverage, 2026-05-18) ──
    # Indicator naming convention: `<iso2>_<series>_monthly`. These are
    # monthly on FRED — daily intl bond yields aren't free. Acceptable
    # for WACC since rates move slowly enough that monthly resolution
    # doesn't materially mis-discount a DCF. Daily upgrade via Polygon
    # is a v2 effort.
    MacroSeries("de_10y_monthly", "IRLTLT01DEM156N", "rates", region="EU"),
    MacroSeries("gb_10y_monthly", "IRLTLT01GBM156N", "rates", region="GB"),
    MacroSeries("jp_10y_monthly", "IRLTLT01JPM156N", "rates", region="JP"),
    MacroSeries("ecb_depo_rate",  "ECBDFR",          "rates", region="EU"),
    MacroSeries("boe_rate",       "INTGSBGBM193N",   "rates", region="GB"),
    MacroSeries("boj_rate",       "IRSTCI01JPM156N", "rates", region="JP"),
    # ── Regional credit (PR 1) ──────────────────────────────────
    MacroSeries("eu_hy_oas",      "BAMLHE00EHYIOAS", "credit", region="EU"),
    # ── Global cross-asset (PR 2) — commodities + FX that drive
    #    every market regardless of where the security trades.
    MacroSeries("dcoilbrenteu",   "DCOILBRENTEU",   "cross_asset", region="global"),
    MacroSeries("usd_jpy",        "DEXJPUS",        "cross_asset", region="global"),
    MacroSeries("usd_cny",        "DEXCHUS",        "cross_asset", region="global"),
    MacroSeries("copper_monthly", "PCOPPUSDM",      "cross_asset", region="global"),
    MacroSeries("iron_ore_monthly","PIORECRUSDM",   "cross_asset", region="global"),
    # ── Regional inflation (PR 3 of global macro coverage) ──────
    MacroSeries("eu_cpi_yoy", "CP0000EZ19M086NEST", "inflation", region="EU", transform="yoy_pct"),
    MacroSeries("gb_cpi_yoy", "GBRCPIALLMINMEI",    "inflation", region="GB", transform="yoy_pct"),
    MacroSeries("jp_cpi_yoy", "JPNCPIALLMINMEI",    "inflation", region="JP", transform="yoy_pct"),
    MacroSeries("cn_cpi_yoy", "CHNCPIALLMINMEI",    "inflation", region="CN", transform="yoy_pct"),
    # ── Regional labor (PR 3) ───────────────────────────────────
    MacroSeries("eu_unrate",  "LRHUTTTTEZM156S", "labor", region="EU"),
    MacroSeries("gb_unrate",  "LRHUTTTTGBM156S", "labor", region="GB"),
    MacroSeries("jp_unrate",  "LRHUTTTTJPM156S", "labor", region="JP"),
    # ── Phase 4A: International growth + activity ──────────────────
    MacroSeries("eu_gdp_yoy",  "CLVMNACSCAB1GQEA19", "growth", region="EU", transform="yoy_pct"),
    MacroSeries("jp_gdp_yoy",  "JPNRGDPEXP",          "growth", region="JP", transform="yoy_pct"),
    MacroSeries("cn_pmi",      "BSCICP03CNM665S",     "activity", region="CN"),
    MacroSeries("g7_cli",      "USALOLITONOSTSAM",     "cycle", region="global"),
    MacroSeries("us_deficit",  "FYFSD",               "debt"),
    # ── Real-economy forward-demand panel (2026-06-28) — Phase 1 of the
    #    real-economy depth program. The substrate that `real_economy_map`
    #    + `industry_outlook` reason over: forward demand (orders / backlog
    #    / starts / SAAR), supply tightness (capacity util), the inventory
    #    cycle (inv-to-sales), and goods flow (freight, semiconductor IP).
    #    All free FRED series. `refresh_macro_panel` logs+skips any id that
    #    404s, so a retired/renamed id degrades gracefully — validate the
    #    handful flagged below resolve on the first live refresh.
    MacroSeries("capacity_util", "TCU", "real_demand"),  # supply tightness → pricing power
    MacroSeries("industrial_production_yoy", "INDPRO", "real_demand", transform="yoy_pct"),
    MacroSeries("mfg_production_yoy", "IPMAN", "real_demand", transform="yoy_pct"),
    MacroSeries("durable_new_orders_yoy", "DGORDER", "real_demand", transform="yoy_pct"),
    MacroSeries("core_capex_orders_yoy", "NEWORDER", "real_demand", transform="yoy_pct"),  # nondefense cap goods ex-air
    MacroSeries("durable_unfilled_orders", "AMDMUO", "real_demand"),  # backlog = demand visibility
    MacroSeries("housing_starts", "HOUST", "real_demand"),
    MacroSeries("building_permits", "PERMIT", "real_demand"),
    MacroSeries("auto_saar", "TOTALSA", "real_demand"),  # total vehicle sales (SAAR)
    MacroSeries("retail_inv_to_sales", "RETAILIRSA", "real_demand"),
    MacroSeries("total_inv_to_sales", "ISRATIO", "real_demand"),
    MacroSeries("cass_freight_shipments_yoy", "FRGSHPUSM649NCIS", "real_demand", transform="yoy_pct"),  # validate id live
    MacroSeries("semi_production_yoy", "IPG3344S", "real_demand", transform="yoy_pct"),  # validate id live

    # ── Real-economy COST substrate (Phase 7, margin composition): free FRED
    #    input-cost / pricing series feeding the margin bridge. Mapped to
    #    industries by real_economy_map.COST_DRIVERS. (commodity inputs —
    #    WTI/copper/iron/brent — already exist above under cross_asset and the
    #    cost map references those directly.) Validate any flagged id live.
    MacroSeries("ppi_all_commodities_yoy", "PPIACO", "real_cost", transform="yoy_pct"),  # broad input-cost
    MacroSeries("ppi_metals_yoy", "WPU10", "real_cost", transform="yoy_pct"),  # metals & metal products
    MacroSeries("eci_comp_yoy", "ECIALLCIV", "real_cost", transform="yoy_pct"),  # employment cost index (labor)
    MacroSeries("avg_hourly_earnings_yoy", "CES0500000003", "real_cost", transform="yoy_pct"),  # wage cost
    MacroSeries("import_price_yoy", "IR", "real_cost", transform="yoy_pct"),  # import cost; validate id live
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


# GPR fetcher retired 2026-05-18 — switched to USEPUINDXD via the
# standard FRED path. Removed `_fetch_gpr_index` and its non-FRED
# branch in refresh_macro_panel().


# ── Persistence ───────────────────────────────────────────────────────


def _upsert_panel_row(
    conn, asof_date: str, indicator: str, value: float, source: str, category: str,
    region: str = "US",
) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    params = {
        "asof": asof_date,
        "ind": indicator,
        "val": float(value),
        "src": source,
        "cat": category,
        "reg": region,
    }
    if is_sqlite:
        conn.execute(text("""
            INSERT INTO macro_panel (asof_date, indicator, value, source, category, region)
            VALUES (:asof, :ind, :val, :src, :cat, :reg)
            ON CONFLICT(asof_date, indicator)
            DO UPDATE SET value = excluded.value, source = excluded.source,
                          category = excluded.category, region = excluded.region
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO macro_panel (asof_date, indicator, value, source, category, region)
            VALUES (:asof, :ind, :val, :src, :cat, :reg)
            ON CONFLICT (asof_date, indicator)
            DO UPDATE SET value = EXCLUDED.value, source = EXCLUDED.source,
                          category = EXCLUDED.category, region = EXCLUDED.region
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
                    _upsert_panel_row(conn, asof, s.indicator, val, "fred", s.category, region=s.region)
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


REGIME_SIGNAL_SPECS: dict[str, dict[str, float | int]] = {
    "gdpnow": {"lookback_days": 28, "max_age_days": 21, "min_change": 0.20},
    "lei_yoy": {"lookback_days": 90, "max_age_days": 75, "min_change": 0.15},
    "payems_mom": {"lookback_days": 90, "max_age_days": 50, "min_change": 25.0},
    "retail_yoy": {"lookback_days": 90, "max_age_days": 50, "min_change": 0.20},
    "cpi_yoy": {"lookback_days": 90, "max_age_days": 50, "min_change": 0.10},
    "core_cpi_yoy": {"lookback_days": 90, "max_age_days": 50, "min_change": 0.10},
    "pce_yoy": {"lookback_days": 90, "max_age_days": 50, "min_change": 0.10},
    "t5yifr": {"lookback_days": 30, "max_age_days": 10, "min_change": 0.10},
    "recproba": {"lookback_days": 90, "max_age_days": 60, "min_change": 2.0},
    "t10y2y": {"lookback_days": 30, "max_age_days": 10, "min_change": 0.10},
    "bamlh0a0hym2": {"lookback_days": 30, "max_age_days": 10, "min_change": 0.25},
    "vixcls": {"lookback_days": 30, "max_age_days": 10, "min_change": 5.0},
    "unrate": {"lookback_days": 90, "max_age_days": 50, "min_change": 0.20},
    "ism_mfg": {"lookback_days": 90, "max_age_days": 50, "min_change": 1.0},
}


def _parse_panel_date(value: date | str | None) -> date:
    if isinstance(value, date):
        return value
    if value:
        return datetime.fromisoformat(str(value)[:10]).date()
    return date.today()


def _regime_indicator_metadata(conn, reference_date: date | str | None = None) -> dict[str, dict[str, Any]]:
    """Return evidence vintage, freshness, and direction for regime inputs."""
    names = list(REGIME_SIGNAL_SPECS)
    placeholders = ", ".join(f":ind_{i}" for i in range(len(names)))
    params = {f"ind_{i}": name for i, name in enumerate(names)}
    rows = conn.execute(text(f"""
        SELECT indicator, asof_date, value
        FROM macro_panel
        WHERE indicator IN ({placeholders})
        ORDER BY indicator, asof_date DESC
    """), params).fetchall()

    histories: dict[str, list[tuple[date, float]]] = {name: [] for name in names}
    for indicator, asof, value in rows:
        if value is None:
            continue
        try:
            histories[indicator].append((_parse_panel_date(asof), float(value)))
        except (TypeError, ValueError):
            continue

    ref_date = _parse_panel_date(reference_date)
    metadata: dict[str, dict[str, Any]] = {}
    for indicator, history in histories.items():
        if not history:
            continue
        spec = REGIME_SIGNAL_SPECS[indicator]
        latest_date, latest_value = history[0]
        age_days = (ref_date - latest_date).days
        max_age_days = int(spec["max_age_days"])
        cutoff = latest_date - timedelta(days=int(spec["lookback_days"]))
        prior = next(((d, v) for d, v in history[1:] if d <= cutoff), None)

        change = latest_value - prior[1] if prior else None
        min_change = float(spec["min_change"])
        if change is None:
            direction = "insufficient_data"
        elif change > min_change:
            direction = "rising"
        elif change < -min_change:
            direction = "falling"
        else:
            direction = "stable"

        prior2 = None
        acceleration = None
        acceleration_direction = "insufficient_data"
        if prior:
            lookback_days = int(spec["lookback_days"])
            prior2_cutoff = prior[0] - timedelta(days=lookback_days)
            prior2 = next(((d, v) for d, v in history[2:] if d <= prior2_cutoff), None)
            if prior2:
                recent_spacing = (latest_date - prior[0]).days
                earlier_spacing = (prior[0] - prior2[0]).days
                min_spacing = 0.6 * lookback_days
                max_spacing = 1.6 * lookback_days
                appropriately_spaced = (
                    min_spacing <= recent_spacing <= max_spacing
                    and min_spacing <= earlier_spacing <= max_spacing
                )
                if appropriately_spaced:
                    recent_change = latest_value - prior[1]
                    earlier_change = prior[1] - prior2[1]
                    acceleration = recent_change - earlier_change
                    if acceleration > min_change:
                        acceleration_direction = "accelerating"
                    elif acceleration < -min_change:
                        acceleration_direction = "decelerating"
                    else:
                        acceleration_direction = "stable"

        metadata[indicator] = {
            "asof_date": latest_date.isoformat(),
            "age_days": age_days,
            "max_age_days": max_age_days,
            "fresh": 0 <= age_days <= max_age_days,
            "freshness_score": round(
                max(0.0, 1.0 - age_days / max_age_days)
                if age_days >= 0 else 0.0,
                4,
            ),
            "prior_asof_date": prior[0].isoformat() if prior else None,
            "prior_value": prior[1] if prior else None,
            "change": change,
            "direction": direction,
            "prior2_asof_date": prior2[0].isoformat() if prior2 else None,
            "prior2_value": prior2[1] if prior2 else None,
            "acceleration": acceleration,
            "acceleration_direction": acceleration_direction,
        }
    return metadata


def get_latest_panel(
    conn=None, *, include_metadata: bool = False, reference_date: date | str | None = None
) -> dict[str, Any]:
    """Read the latest value per indicator.

    The default remains the legacy ``{indicator: value}`` shape. Regime callers
    can request reserved metadata keys containing evidence dates, freshness,
    and trend without changing the database schema.
    """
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
                SELECT DISTINCT ON (indicator) indicator, value, asof_date
                FROM macro_panel
                ORDER BY indicator, asof_date DESC
            """)).fetchall()
        else:
            rows = conn.execute(text("""
                SELECT indicator, value, asof_date
                FROM macro_panel mp1
                WHERE asof_date = (
                  SELECT MAX(asof_date) FROM macro_panel mp2 WHERE mp2.indicator = mp1.indicator
                )
            """)).fetchall()
        out: dict[str, Any] = {r[0]: float(r[1]) for r in rows if r[1] is not None}
        if include_metadata:
            metadata = _regime_indicator_metadata(conn, reference_date=reference_date)
            out["_indicator_meta"] = metadata
            evidence_dates = [str(row[2])[:10] for row in rows if row[2] is not None]
            out["_evidence_asof_date"] = max(evidence_dates) if evidence_dates else None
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


# ── Region routing (PR 1 of global macro coverage, 2026-05-18) ────


# Map a symbol's country ISO-2 code to the macro_panel indicator that
# represents its risk-free rate. The eurozone uses Bund as the proxy
# for any EUR-denominated security (monetary union → single curve).
# Countries not in this map fall through to US (no regression vs the
# pre-global behavior).
RFR_INDICATOR_BY_COUNTRY: dict[str, str] = {
    "US": "dgs10",
    # United Kingdom
    "GB": "gb_10y_monthly", "UK": "gb_10y_monthly",
    # Eurozone — Bund 10Y as proxy
    "DE": "de_10y_monthly", "FR": "de_10y_monthly",
    "NL": "de_10y_monthly", "IT": "de_10y_monthly",
    "ES": "de_10y_monthly", "IE": "de_10y_monthly",
    "AT": "de_10y_monthly", "BE": "de_10y_monthly",
    "FI": "de_10y_monthly", "LU": "de_10y_monthly",
    "PT": "de_10y_monthly", "GR": "de_10y_monthly",
    # Japan
    "JP": "jp_10y_monthly",
}


# Map country to the credit-spread series used to derive the ERP. EUR
# HY OAS for eurozone + UK; no clean JP credit feed on FRED so JP
# falls back to US HY OAS (defensible: BOJ guides JP credit independently
# of the broader cycle).
ERP_INDICATOR_BY_COUNTRY: dict[str, str] = {
    "US": "bamlh0a0hym2",
    "GB": "eu_hy_oas", "UK": "eu_hy_oas",
    "DE": "eu_hy_oas", "FR": "eu_hy_oas",
    "NL": "eu_hy_oas", "IT": "eu_hy_oas",
    "ES": "eu_hy_oas", "IE": "eu_hy_oas",
    "AT": "eu_hy_oas", "BE": "eu_hy_oas",
    "FI": "eu_hy_oas", "LU": "eu_hy_oas",
    "PT": "eu_hy_oas", "GR": "eu_hy_oas",
}


def rfr_indicator_for_region(country: str | None) -> str:
    """Return the macro_panel indicator key for the risk-free rate of
    a given country's market. US is the fallback for unmapped or null
    countries — no regression vs pre-PR-1 behavior."""
    if not country:
        return "dgs10"
    return RFR_INDICATOR_BY_COUNTRY.get(country.upper().strip(), "dgs10")


def erp_indicator_for_region(country: str | None) -> str:
    """Return the macro_panel indicator key for the credit-spread
    series used to derive ERP for a given country. US HY OAS is the
    fallback."""
    if not country:
        return "bamlh0a0hym2"
    return ERP_INDICATOR_BY_COUNTRY.get(country.upper().strip(), "bamlh0a0hym2")
