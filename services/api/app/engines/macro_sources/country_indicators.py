# app/engines/macro_sources/country_indicators.py
"""Per-country cycle-input mirrors (Dalio-engine Phase 1).

FRED keyless-CSV mirrors of the STDC/MP-ladder inputs the BIS/fiscal clients
don't carry: GDP (real/nominal/potential), capacity utilization, core PCE,
unemployment, non-US 10y rates. Series were probe-selected 2026-08-05 for
CURRENCY — many FRED OECD-MEI mirrors are frozen (EA unemployment ended
2023-01, JP CPI 2021-06; CPI therefore comes from BIS WS_LONG_CPI in
bis_client, and EA slack degrades to the Hamilton GDP gap).

Persists to `macro_country_series` (source='fred') via the shared scoped
upsert with documented publication lags — except for the projection series in
RELEASE_DATED_MIRRORS, which are stamped with real ALFRED release dates because
a lag cannot describe when a forecast was published.
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta

from sqlalchemy import text

from ...db import get_engine
from .bis_client import MACRO_COUNTRY_INGEST_ENABLED, _persist_series, _write_ingest_seal
from .fiscal_client import _fetch_fredgraph

log = logging.getLogger(__name__)

# (fred_id, region, series_id, lag_days, observation_frequency)
# Lags = documented release schedules, conservative.
#
# GDPPOT carries lag_days=0 but that value is NEVER USED: it is listed in
# RELEASE_DATED_MIRRORS below and stamped from real ALFRED vintage dates instead.
# Until 2026-08-21 the lag WAS used, which stamped published_at == date for all
# 352 rows and made a PIT read at any historical anchor return today's revised
# CBO estimate as though it had been available in real time. A lag is the wrong
# instrument for a projection: CBO publishes a ten-year forward path in every
# release, so the honest publication date is the release date, which for many
# rows is YEARS BEFORE the observation date.
COUNTRY_MIRRORS: tuple[tuple[str, str, str, int, str], ...] = (
    # US
    ("GDPPOT", "us", "gdp_potential", 0, "quarterly"),
    ("GDPC1", "us", "gdp_real", 30, "quarterly"),
    ("GDP", "us", "gdp_nominal", 30, "quarterly"),
    ("TCU", "us", "capacity_util", 15, "monthly"),
    ("PCEPILFE", "us", "core_pce_index", 30, "monthly"),
    ("UNRATE", "us", "unemployment", 7, "monthly"),
    ("DGS10", "us", "rate_10y", 1, "daily"),
    # Euro area (unemployment mirrors frozen -> omitted by design)
    ("IRLTLT01EZM156N", "ea", "rate_10y", 35, "monthly"),
    ("EUNNGDP", "ea", "gdp_nominal", 90, "quarterly"),
    ("CLVMNACSCAB1GQEA19", "ea", "gdp_real", 60, "quarterly"),
    # Japan
    ("LRHUTTTTJPM156S", "jp", "unemployment", 35, "monthly"),
    ("IRLTLT01JPM156N", "jp", "rate_10y", 35, "monthly"),
    ("JPNNGDP", "jp", "gdp_nominal", 90, "quarterly"),
    ("JPNRGDPEXP", "jp", "gdp_real", 60, "quarterly"),
    # UK
    ("LRHUTTTTGBM156S", "gb", "unemployment", 45, "monthly"),
    ("IRLTLT01GBM156N", "gb", "rate_10y", 35, "monthly"),
    ("UKNGDP", "gb", "gdp_nominal", 90, "quarterly"),
    ("NGDPRSAXDCGBQ", "gb", "gdp_real", 90, "quarterly"),
    # China (annual World Bank nominal GDP; no free current 10y — degraded)
    ("MKTGDPCNA646NWDB", "cn", "gdp_nominal", 180, "annual"),
)


# Series whose published_at comes from real ALFRED vintage dates, not a lag.
# Keyed by fred_id. A series listed here is a PROJECTION: it describes periods
# that have not happened yet, so "observation date + lag" is not an approximation
# of its release date, it is a different quantity entirely.
RELEASE_DATED_MIRRORS: frozenset[str] = frozenset({"GDPPOT"})


def _release_dates_by_period_end(fred_id: str, frequency: str) -> dict[str, str] | None:
    """First-release date per observation, re-keyed to the period-end dates the
    spine stores. None if the release dates could not be established."""
    from .fred_release_dates import first_release_dates

    resolved = first_release_dates(fred_id)
    if not resolved:
        return None
    out: dict[str, str] = {}
    for obs_date, release_date in resolved["released"].items():
        try:
            out[_period_end(obs_date, frequency)] = release_date
        except ValueError:
            continue
    if not out:
        return None
    log.info(
        "country_indicators: %s dated from %d ALFRED vintages (floor %s, %d observations on it)",
        fred_id, resolved["vintage_count"], resolved["archive_floor"], resolved["floor_count"],
    )
    return out


def _period_end(observed_at: str, frequency: str) -> str:
    parsed = date.fromisoformat(observed_at)
    if frequency == "daily":
        return parsed.isoformat()
    if frequency == "annual":
        return f"{parsed.year:04d}-12-31"
    months = 3 if frequency == "quarterly" else 1
    index = parsed.year * 12 + parsed.month - 1 + months
    year, month = divmod(index, 12)
    return (date(year, month + 1, 1) - timedelta(days=1)).isoformat()


def run_country_indicator_ingest() -> dict:
    """Batch entry point. Never raises."""
    if not MACRO_COUNTRY_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written: dict[str, int] = {}
    try:
        batches = []
        undatable: list[str] = []
        for fred_id, region, series_id, lag_days, frequency in COUNTRY_MIRRORS:
            dated = dict(_fetch_fredgraph(fred_id))
            obs = [
                {"ref_area": region.upper(), "period": _period_end(d, frequency), "value": v}
                for d, v in dated.items()
            ]
            published_at_by_date = None
            if fred_id in RELEASE_DATED_MIRRORS:
                published_at_by_date = _release_dates_by_period_end(fred_id, frequency)
                if published_at_by_date is None:
                    undatable.append(f"{region}:{series_id}")
            batches.append(
                (fred_id, region, series_id, lag_days, frequency, obs, published_at_by_date)
            )
        failed_series = sorted(
            f"{region}:{series_id}"
            for _, region, series_id, _, _, obs, _ in batches
            if not obs
        )
        if failed_series:
            return {
                "ok": False,
                "rows_written": 0,
                "series": {},
                "failed_series": failed_series,
                "committed": False,
                "reason": "required_series_refresh_incomplete",
                "historical_pit_authorized": False,
            }
        if undatable:
            # Deliberately fatal for the whole batch. The only alternatives are to
            # stamp a projection with a lag — which is the exact defect this path
            # was built to remove — or to write it with no published_at, which
            # every consumer silently drops. Failing loudly leaves the existing
            # rows untouched and makes the missing FRED_API_KEY visible.
            return {
                "ok": False,
                "rows_written": 0,
                "series": {},
                "undatable_series": sorted(undatable),
                "committed": False,
                "reason": "release_dates_unavailable",
                "historical_pit_authorized": False,
            }
        eng = get_engine()
        with eng.connect() as conn:
            for fred_id, region, series_id, lag_days, frequency, obs, pub_by_date in batches:
                ref = (
                    f"fred_alfred_release_dated:{fred_id}:{frequency}"
                    if pub_by_date is not None
                    else f"fred_current_snapshot:{fred_id}:{frequency}"
                )
                written[f"{region}:{series_id}"] = _persist_series(
                    conn,
                    source="fred",
                    series_id=series_id,
                    lag_days=lag_days,
                    obs=obs,
                    source_ref=ref,
                    published_at_by_date=pub_by_date,
                )
            if any(count == 0 for count in written.values()):
                conn.rollback()
                return {
                    "ok": False, "rows_written": 0, "series": written,
                    "committed": False, "reason": "normalized_persistence_incomplete",
                    "historical_pit_authorized": False,
                }
            governed_pairs = {(region, series_id) for _, region, series_id, _, _, _, _ in batches}
            persisted_rows = [
                dict(row) for row in conn.execute(
                    text(
                        "SELECT region, source, series_id, date, value, published_at, source_ref "
                        "FROM macro_country_series WHERE source='fred' "
                        "ORDER BY region, series_id, date"
                    )
                ).mappings().all()
                if (row["region"], row["series_id"]) in governed_pairs
            ]
            seal_hash = _write_ingest_seal(
                conn,
                "country_indicators",
                covered_regions=sorted({region for _, region, _, _, _, _, _ in batches}),
                rows=persisted_rows,
            )
            conn.commit()
        total = sum(written.values())
        return {
            "ok": True,
            "rows_written": total,
            "series": written,
            "failed_series": [],
            "committed": True,
            "ingest_seal_hash": seal_hash,
            "historical_pit_authorized": False,
        }
    except Exception as e:
        log.exception("country_indicators: ingest failed: %s", e)
        return {"ok": False, "error": str(e), "series": written}
