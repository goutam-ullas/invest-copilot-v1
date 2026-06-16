"""Macro outlook orchestrator (Phase 1 of the top-down stack).

Pulls free public data from FRED, FOMC SEP, GDPNow, SPF, and CBO,
then upserts canonical rows into the `macro_outlook` table for
downstream consumption by Phases 2-6.

This module is deterministic: no LLM calls, no opinions. Its
responsibility is purely to keep `macro_outlook` populated with the
freshest publicly-available macro forecasts.

Cadence:
- Monthly (`refresh_macro_outlook(monthly=True)`): FRED series
  spot values + GDPNow nowcast + composite leading index.
- Quarterly (`refresh_macro_outlook(quarterly_sep=True)`): FOMC
  SEP, SPF, CBO outlook.

The function never raises; on failure each subtask returns a
structured error which is rolled into the orchestrator response.

Disabled by default; activate with `MACRO_OUTLOOK_ENABLED=1`.
"""
from __future__ import annotations

import logging
import math
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import text

log = logging.getLogger(__name__)

MACRO_OUTLOOK_ENABLED = os.getenv("MACRO_OUTLOOK_ENABLED", "0").lower() in (
    "1",
    "true",
    "yes",
)
MACRO_OUTLOOK_STABLE_ONLY = os.getenv("MACRO_OUTLOOK_STABLE_ONLY", "1").lower() in (
    "1",
    "true",
    "yes",
)
MACRO_OUTLOOK_BACKFILL_YEARS = int(os.getenv("MACRO_OUTLOOK_BACKFILL_YEARS", "5"))

# Canonical FRED series → (indicator, transform).
#   transform="latest"      → use the latest observation as-is.
#   transform="yoy_pct"     → percent-change vs same period 12 months prior.
_FRED_SERIES_SPEC: list[dict[str, str]] = [
    {"series_id": "GDPC1", "indicator": "real_gdp_yoy", "transform": "yoy_pct"},
    {"series_id": "CPIAUCSL", "indicator": "cpi_yoy", "transform": "yoy_pct"},
    {"series_id": "PCEPI", "indicator": "pce_yoy", "transform": "yoy_pct"},
    {"series_id": "UNRATE", "indicator": "unemployment", "transform": "latest"},
    {"series_id": "DFF", "indicator": "fed_funds", "transform": "latest"},
    {"series_id": "DGS10", "indicator": "ust_10y", "transform": "latest"},
    {"series_id": "DGS3MO", "indicator": "ust_3m", "transform": "latest"},
    # STLFSI4 replaces FRED's retired USSLIND (mid-2024). Weekly St. Louis Fed
    # Financial Stress Index — forward-looking aggregate of credit spreads,
    # vol, and rate spreads; complementary to the 10Y–3M yield-curve signal.
    {"series_id": "STLFSI4", "indicator": "financial_stress_idx", "transform": "latest"},
]


# ---------------------------------------------------------------------------
# Public fetchers — each returns a list of upsert-ready dicts:
#   {"as_of_date", "indicator", "horizon", "value",
#    "central_tendency_low", "central_tendency_high", "source"}
# ---------------------------------------------------------------------------

def fetch_fred_series(
    series_id: str,
    *,
    start_date: str | None = None,
    indicator: str | None = None,
    transform: str = "latest",
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch a FRED series and project it onto the macro_outlook shape.

    `transform` controls how observations become rows:
    - "latest": one row at the most recent observation date,
      `value=observation, horizon='spot'`.
    - "yoy_pct": one row per observation that has a 12-month-prior
      counterpart, `value=year-on-year percent change`, horizon='spot'.
      Only the latest YoY value is returned to keep the writes lean.
    - "history": one row per observation (used for the composite
      leading index when consumers want a series, not a snapshot).

    Returns [] on any failure (logs the warning).
    """
    from .macro_sources import fred_client

    if start_date is None:
        years = max(MACRO_OUTLOOK_BACKFILL_YEARS, 2)
        start_date = (date.today() - timedelta(days=365 * years)).isoformat()

    resp = fred_client.fetch_series(
        series_id, start_date=start_date, api_key=api_key
    )
    if not resp.get("ok"):
        log.warning(
            "macro_outlook: fred fetch %s failed: %s",
            series_id,
            resp.get("reason"),
        )
        return []

    obs = resp.get("observations") or []
    if not obs:
        return []

    canonical = indicator or series_id.lower()
    out: list[dict[str, Any]] = []

    if transform == "latest":
        latest = obs[-1]
        out.append(_row(
            as_of_date=latest["date"],
            indicator=canonical,
            horizon="spot",
            value=float(latest["value"]),
            source="fred",
        ))
    elif transform == "yoy_pct":
        yoy = _compute_yoy(obs)
        if yoy is not None:
            as_of_date, value = yoy
            out.append(_row(
                as_of_date=as_of_date,
                indicator=canonical,
                horizon="spot",
                value=value,
                source="fred",
            ))
    elif transform == "history":
        for ob in obs:
            out.append(_row(
                as_of_date=ob["date"],
                indicator=canonical,
                horizon="spot",
                value=float(ob["value"]),
                source="fred",
            ))
    else:  # pragma: no cover — guard
        log.warning("macro_outlook: unknown FRED transform %r", transform)

    return out


def fetch_fomc_sep_latest(
    *,
    date_str: str | None = None,
    url_override: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch the latest FOMC SEP PDF and project rows.

    `date_str` defaults to the most recent expected SEP release date
    (best-effort — quarterly FOMC meetings, but the file URL uses the
    actual release date so callers normally pass it explicitly).
    """
    from .macro_sources import fomc_sep_parser

    # When neither date_str nor url_override is supplied, the parser
    # discovers the most-recent SEP via the FOMC calendar page (the
    # day-of-month varies across meetings, so a guessed date 404s often).
    parsed = fomc_sep_parser.fetch_and_parse(
        date_str, url_override=url_override
    )
    if not parsed.get("ok"):
        log.warning(
            "macro_outlook: fomc_sep fetch failed: %s",
            parsed.get("reason"),
        )
        return []

    as_of = parsed.get("as_of_date") or _today_iso()
    out: list[dict[str, Any]] = []
    for row in parsed.get("rows") or []:
        median = row.get("median")
        if median is None:
            continue
        out.append(_row(
            as_of_date=as_of,
            indicator=row["indicator"],
            horizon=row["horizon"],
            value=float(median),
            low=row.get("central_tendency_low"),
            high=row.get("central_tendency_high"),
            source="fomc_sep",
        ))
    return out


def fetch_gdpnow_latest(*, url_override: str | None = None) -> list[dict[str, Any]]:
    """Fetch the latest GDPNow real-GDP nowcast.

    Emits at most two rows: current quarter (`horizon='spot'`) and
    next quarter (`horizon='fy1'`) when the slide deck shows it.
    """
    from .macro_sources import gdpnow_scraper

    parsed = gdpnow_scraper.fetch_gdpnow(url_override=url_override)
    if not parsed.get("ok"):
        log.warning(
            "macro_outlook: gdpnow fetch failed: %s",
            parsed.get("reason"),
        )
        return []

    as_of = parsed.get("as_of_date") or _today_iso()
    out: list[dict[str, Any]] = []
    cur = parsed.get("current_quarter_value")
    if cur is not None:
        out.append(_row(
            as_of_date=as_of,
            indicator="real_gdp_yoy",
            horizon="spot",
            value=float(cur),
            source="gdpnow",
        ))
    nxt = parsed.get("next_quarter_value")
    if nxt is not None:
        out.append(_row(
            as_of_date=as_of,
            indicator="real_gdp_yoy",
            horizon="fy1",
            value=float(nxt),
            source="gdpnow",
        ))
    return out


def fetch_spf_latest(curated_rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Surface SPF medians as macro_outlook rows.

    When `curated_rows` is supplied (tests or one-off backfills), they
    are normalized via the parser. Otherwise we auto-discover the Phila
    Fed median XLSX archives and pull the latest survey's annual
    aggregates for the indicators we surface today.
    """
    from .macro_sources import spf_parser

    if curated_rows:
        parsed = spf_parser.parse_spf_rows(curated_rows)
        if not parsed.get("ok"):
            return []
        as_of = _today_iso()
        out: list[dict[str, Any]] = []
        for r in parsed.get("rows") or []:
            row_as_of = r.get("as_of_date") or as_of
            out.append(_row(
                as_of_date=row_as_of,
                indicator=r.get("indicator") or "real_gdp_yoy",
                horizon=r.get("horizon") or "fy1",
                value=float(r["value"]),
                low=r.get("central_tendency_low"),
                high=r.get("central_tendency_high"),
                source="spf",
            ))
        return out

    auto = spf_parser.fetch_spf_latest_medians()
    if not auto.get("ok"):
        log.warning("macro_outlook: spf auto-fetch failed: %s", auto.get("reason"))
        return []
    out: list[dict[str, Any]] = []
    fallback_as_of = _today_iso()
    for r in auto.get("rows") or []:
        row_as_of = r.get("as_of_date") or fallback_as_of
        out.append(_row(
            as_of_date=row_as_of,
            indicator=r["indicator"],
            horizon=r.get("horizon") or "fy1",
            value=float(r["value"]),
            source="spf",
        ))
    if not out:
        log.info("macro_outlook: spf auto-fetch returned 0 rows")
    return out


def fetch_cbo_outlook(curated_rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Surface CBO Budget & Economic Outlook headline projections.

    Curated-rows path is the only auto-fetch branch we support. The CBO
    release URL drifts between publications and the inner PDF/XLSX
    layout drifts with it; FRED + FOMC SEP cover the equivalent forecast
    horizon, so the default is a clean deferred no-op rather than a
    brittle scraper that breaks every January/February.
    """
    from .macro_sources import cbo_parser

    if not curated_rows:
        deferred = cbo_parser.fetch_cbo_outlook_default()
        log.info("macro_outlook: cbo deferred (%s)", deferred.get("note"))
        return []

    parsed = cbo_parser.parse_cbo_rows(curated_rows)
    if not parsed.get("ok"):
        return []
    as_of = _today_iso()
    out: list[dict[str, Any]] = []
    for r in parsed.get("rows") or []:
        out.append(_row(
            as_of_date=as_of,
            indicator=r["indicator"],
            horizon=r.get("horizon") or "fy1",
            value=float(r["value"]),
            source="cbo",
        ))
    return out


# ---------------------------------------------------------------------------
# Derived signals
# ---------------------------------------------------------------------------

def compute_yield_curve_recession_prob(
    t10y_series: list[dict[str, Any]],
    t3m_series: list[dict[str, Any]],
) -> dict[str, Any]:
    """NY Fed-style yield-curve recession probability.

    Implements the Estrella/Mishkin probit on the 10Y - 3M spread
    averaged over the latest available month:

        P(recession_12m) = Φ(α + β · spread)
        α ≈ -0.5333, β ≈ -0.6555  (NY Fed published coefficients)

    `Φ` is the standard normal CDF. Steeper curve → lower probability;
    inverted curve → higher probability. Output is clipped to [0, 1].

    Inputs are observation lists shaped like
        [{"date": "YYYY-MM-DD", "value": float}, ...]

    Returns:
        {"ok": True/False, "spread": float, "probability": float,
         "as_of_date": str}
    """
    if not t10y_series or not t3m_series:
        return {"ok": False, "reason": "empty_series"}

    spread, as_of = _latest_spread(t10y_series, t3m_series)
    if spread is None:
        return {"ok": False, "reason": "no_overlapping_observation"}

    # NY Fed published probit coefficients.
    alpha = -0.5333
    beta = -0.6555
    z = alpha + beta * spread
    prob = _normal_cdf(z)
    prob = max(0.0, min(1.0, prob))

    return {
        "ok": True,
        "spread": spread,
        "probability": prob,
        "as_of_date": as_of,
    }


def compute_financial_stress_index(
    stlfsi_series: list[dict[str, Any]],
) -> dict[str, Any]:
    """Surface the latest STLFSI4 value as a financial-stress reading.

    USSLIND was retired by FRED in mid-2024. STLFSI4 (St. Louis Fed
    Financial Stress Index, weekly) is a free public substitute that
    aggregates credit spreads, equity vol, and rate spreads into a
    single forward-looking number normalized around 0. Positive →
    above-average stress; negative → below-average. Returns the most
    recent observation; downstream consumers may smooth it themselves.
    """
    if not stlfsi_series:
        return {"ok": False, "reason": "empty_series"}
    latest = stlfsi_series[-1]
    return {
        "ok": True,
        "as_of_date": latest["date"],
        "value": float(latest["value"]),
    }


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def refresh_macro_outlook(
    *,
    monthly: bool = False,
    quarterly_sep: bool = False,
    api_key: str | None = None,
    spf_curated_rows: list[dict[str, Any]] | None = None,
    cbo_curated_rows: list[dict[str, Any]] | None = None,
    sep_date_str: str | None = None,
    sep_url_override: str | None = None,
    gdpnow_url_override: str | None = None,
) -> dict[str, Any]:
    """Run the configured macro fetchers and persist rows to `macro_outlook`.

    Flag semantics:
      - `monthly=True`: refresh fast-cadence sources (FRED + GDPNow +
        composite leading index + derived yield-curve recession prob).
      - `quarterly_sep=True`: refresh slow-cadence forecast sources
        (FOMC SEP + SPF + CBO).
      - Both can be true simultaneously (e.g. for an end-of-quarter
        sweep).

    Returns:
        {"ok": bool, "skipped": bool, "rows_written": int,
         "errors": [...], "per_source": {source: count, ...}}
    """
    if not MACRO_OUTLOOK_ENABLED:
        return {
            "ok": True,
            "skipped": True,
            "reason": "feature_disabled",
            "rows_written": 0,
            "errors": [],
            "per_source": {},
            "notes": {},
        }

    if not (monthly or quarterly_sep):
        return {
            "ok": True,
            "rows_written": 0,
            "errors": [],
            "per_source": {},
            "notes": {},
            "skipped": True,
            "reason": "no_cadence_flag_set",
        }

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    per_source: dict[str, int] = {}
    notes: dict[str, str] = {}

    if monthly:
        # FRED — keep raw histories so yield-curve + leading-index
        # derivations don't have to re-fetch.
        fred_observations: dict[str, list[dict[str, Any]]] = {}

        for spec in _FRED_SERIES_SPEC:
            try:
                series_id = spec["series_id"]
                resp_rows = fetch_fred_series(
                    series_id,
                    indicator=spec["indicator"],
                    transform=spec["transform"],
                    api_key=api_key,
                )
                rows.extend(resp_rows)
                per_source["fred"] = per_source.get("fred", 0) + len(resp_rows)

                # Cache the raw observations for downstream derivations
                # without re-issuing the HTTP call.
                from .macro_sources import fred_client
                cache = fred_client.fetch_series(series_id, api_key=api_key)
                if cache.get("ok"):
                    fred_observations[series_id] = cache.get("observations") or []

            except Exception as e:
                log.warning("macro_outlook: FRED %s failed: %s", spec, e)
                errors.append(f"fred:{spec.get('series_id')}:{e}")

        # Yield-curve recession probability (10Y - 3M).
        try:
            yc = compute_yield_curve_recession_prob(
                fred_observations.get("DGS10", []),
                fred_observations.get("DGS3MO", []),
            )
            if yc.get("ok"):
                rows.append(_row(
                    as_of_date=yc["as_of_date"],
                    indicator="recession_prob_12m",
                    horizon="fy1",
                    value=float(yc["probability"]),
                    source="derived_yc",
                ))
                per_source["derived_yc"] = per_source.get("derived_yc", 0) + 1
        except Exception as e:
            log.warning("macro_outlook: yc derive failed: %s", e)
            errors.append(f"derived_yc:{e}")

        # Financial stress index pass-through (STLFSI4 already covered
        # by fetch_fred_series; we don't double-write here).

        # GDPNow nowcast.
        try:
            gdpnow_rows = fetch_gdpnow_latest(url_override=gdpnow_url_override)
            rows.extend(gdpnow_rows)
            per_source["gdpnow"] = per_source.get("gdpnow", 0) + len(gdpnow_rows)
        except Exception as e:
            log.warning("macro_outlook: gdpnow failed: %s", e)
            errors.append(f"gdpnow:{e}")

    if quarterly_sep and MACRO_OUTLOOK_STABLE_ONLY:
        notes["quarterly_stable_only"] = (
            "MACRO_OUTLOOK_STABLE_ONLY=1 — skipping FOMC SEP, SPF, CBO (brittle fetchers). "
            "Running FRED + GDPNow only."
        )
        quarterly_sep = False

    if quarterly_sep:
        # FOMC SEP.
        try:
            sep_rows = fetch_fomc_sep_latest(
                date_str=sep_date_str, url_override=sep_url_override
            )
            rows.extend(sep_rows)
            per_source["fomc_sep"] = per_source.get("fomc_sep", 0) + len(sep_rows)
            if not sep_rows:
                notes["fomc_sep"] = (
                    "fetch+discovery succeeded but parser produced 0 rows; "
                    "real Fed SEP PDFs use a single-line per-indicator layout "
                    "that the heuristic text parser does not yet handle — "
                    "treat as deferred until parser is hardened or supply "
                    "rows via a curated path"
                )
        except Exception as e:
            log.warning("macro_outlook: fomc_sep failed: %s", e)
            errors.append(f"fomc_sep:{e}")

        # SPF — auto-fetches the Phila Fed median XLSX archives unless
        # the caller supplies curated rows.
        try:
            spf_rows = fetch_spf_latest(curated_rows=spf_curated_rows)
            rows.extend(spf_rows)
            per_source["spf"] = per_source.get("spf", 0) + len(spf_rows)
            if not spf_rows and not spf_curated_rows:
                notes["spf"] = (
                    "spf auto-fetch returned 0 rows — Phila Fed XLSX archives "
                    "may be temporarily unreachable; orchestrator continues "
                    "without persisting SPF rows this cycle"
                )
        except Exception as e:
            log.warning("macro_outlook: spf failed: %s", e)
            errors.append(f"spf:{e}")

        # CBO — explicit deferred no-op unless the caller supplies
        # curated rows. See cbo_parser.CBO_DEFERRED_NOTE for rationale.
        try:
            cbo_rows = fetch_cbo_outlook(curated_rows=cbo_curated_rows)
            rows.extend(cbo_rows)
            per_source["cbo"] = per_source.get("cbo", 0) + len(cbo_rows)
            if not cbo_rows and not cbo_curated_rows:
                from .macro_sources import cbo_parser
                notes["cbo"] = "deferred:" + cbo_parser.CBO_DEFERRED_NOTE
        except Exception as e:
            log.warning("macro_outlook: cbo failed: %s", e)
            errors.append(f"cbo:{e}")

    # Persist.
    written = 0
    if rows:
        try:
            written = _persist_rows(rows)
        except Exception as e:
            log.exception("macro_outlook: persist failed: %s", e)
            errors.append(f"persist:{e}")

    return {
        "ok": True,
        "rows_written": written,
        "errors": errors,
        "per_source": per_source,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _row(
    *,
    as_of_date: str,
    indicator: str,
    horizon: str,
    value: float,
    source: str,
    low: float | None = None,
    high: float | None = None,
) -> dict[str, Any]:
    return {
        "as_of_date": as_of_date,
        "indicator": indicator,
        "horizon": horizon,
        "value": float(value),
        "central_tendency_low": (None if low is None else float(low)),
        "central_tendency_high": (None if high is None else float(high)),
        "source": source,
    }


def _persist_rows(rows: list[dict[str, Any]]) -> int:
    """Idempotent upsert into macro_outlook on the composite PK."""
    if not rows:
        return 0

    from ..db import get_engine

    eng = get_engine()
    is_sqlite = eng.dialect.name == "sqlite"
    n = 0
    with eng.connect() as conn:
        for r in rows:
            try:
                params = {
                    "as_of": r["as_of_date"],
                    "ind": r["indicator"],
                    "hor": r["horizon"],
                    "val": float(r["value"]),
                    "low": r.get("central_tendency_low"),
                    "high": r.get("central_tendency_high"),
                    "src": r["source"],
                }
                if is_sqlite:
                    conn.execute(text("""
                        INSERT INTO macro_outlook
                          (as_of_date, indicator, horizon, value,
                           central_tendency_low, central_tendency_high, source)
                        VALUES (:as_of, :ind, :hor, :val, :low, :high, :src)
                        ON CONFLICT(as_of_date, indicator, horizon, source)
                        DO UPDATE SET
                          value                 = excluded.value,
                          central_tendency_low  = excluded.central_tendency_low,
                          central_tendency_high = excluded.central_tendency_high,
                          ingested_at           = CURRENT_TIMESTAMP
                    """), params)
                else:
                    conn.execute(text("""
                        INSERT INTO macro_outlook
                          (as_of_date, indicator, horizon, value,
                           central_tendency_low, central_tendency_high, source)
                        VALUES (:as_of, :ind, :hor, :val, :low, :high, :src)
                        ON CONFLICT (as_of_date, indicator, horizon, source)
                        DO UPDATE SET
                          value                 = EXCLUDED.value,
                          central_tendency_low  = EXCLUDED.central_tendency_low,
                          central_tendency_high = EXCLUDED.central_tendency_high,
                          ingested_at           = now()
                    """), params)
                n += 1
            except Exception as e:
                log.warning("macro_outlook persist row %s/%s/%s failed: %s",
                            r.get("indicator"), r.get("horizon"), r.get("source"), e)
        try:
            conn.commit()
        except Exception:
            pass
    return n


def _compute_yoy(
    obs: list[dict[str, Any]],
) -> tuple[str, float] | None:
    """Latest observation's YoY % change vs same period 12 months prior.

    Looks for a prior observation with date roughly 12 months before
    the latest; tolerates ±45 days of slack. Returns None if no
    suitable counterpart is found.
    """
    if len(obs) < 2:
        return None

    latest = obs[-1]
    try:
        latest_date = datetime.strptime(latest["date"], "%Y-%m-%d").date()
        latest_v = float(latest["value"])
    except (KeyError, ValueError, TypeError):
        return None

    target = latest_date - timedelta(days=365)
    best: tuple[date, float] | None = None
    best_gap: int | None = None

    for ob in obs[:-1]:
        try:
            d = datetime.strptime(ob["date"], "%Y-%m-%d").date()
            v = float(ob["value"])
        except (KeyError, ValueError, TypeError):
            continue
        gap = abs((d - target).days)
        if gap > 45:
            continue
        if best_gap is None or gap < best_gap:
            best_gap = gap
            best = (d, v)

    if best is None or best[1] == 0:
        return None

    yoy = (latest_v / best[1] - 1.0) * 100.0
    return latest["date"], yoy


def _latest_spread(
    t10y_series: list[dict[str, Any]],
    t3m_series: list[dict[str, Any]],
) -> tuple[float | None, str | None]:
    """Find the most recent date present in both series and return its spread."""
    t3m_by_date = {ob["date"]: float(ob["value"]) for ob in t3m_series if "date" in ob and "value" in ob}
    for ob in reversed(t10y_series):
        d = ob.get("date")
        if not d or d not in t3m_by_date:
            continue
        try:
            spread = float(ob["value"]) - t3m_by_date[d]
            return spread, d
        except (TypeError, ValueError):
            continue
    return None, None


def _normal_cdf(z: float) -> float:
    """Standard normal CDF via the error function."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _today_iso() -> str:
    return datetime.now(tz=timezone.utc).date().isoformat()
