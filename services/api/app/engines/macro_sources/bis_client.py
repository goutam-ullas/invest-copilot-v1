# app/engines/macro_sources/bis_client.py
"""BIS Data Portal ingest (Dalio-engine Phase 0).

Pulls the debt-cycle core from the BIS SDMX v2 REST API (keyless, CSV):
- WS_TC v2.0        total credit by borrowing sector, % of GDP (~44 economies, deep)
- WS_DSR v1.0       debt service ratios (17 economies sector-split)
- WS_CREDIT_GAP v1.0 BIS official credit-to-GDP gaps (reference only — the cycle
                    engine recomputes its own Hamilton-projection gap; the BIS
                    gap uses a one-sided HP filter with known end-point drift)
- WS_CBPOL v1.0     central bank policy rates, monthly end-of-period (~38 economies)

Persistence: `macro_country_series`, per-(region, source, series_id) scoped
delete+reinsert (idempotent, never touches other series — the factor_panel
pattern; NO region-wide deletes).

PIT: multi-country vintage archives do not exist, so every row carries
`published_at` = observation date + the documented publication lag. Consumers
MUST filter `published_at <= anchor` (the FTD-lag lesson).
"""
from __future__ import annotations

import csv
import io
import logging
import os
import uuid
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

MACRO_COUNTRY_INGEST_ENABLED = os.getenv("MACRO_COUNTRY_INGEST_ENABLED", "1").lower() in ("1", "true", "yes")

BIS_API_BASE = "https://stats.bis.org/api/v2/data/dataflow/BIS"
BIS_REQUEST_TIMEOUT = float(os.getenv("BIS_REQUEST_TIMEOUT", "60.0"))

# BIS REF_AREA codes to pull. XM = euro area. Env-overridable.
BIS_COUNTRIES: tuple[str, ...] = tuple(
    c.strip().upper()
    for c in os.getenv(
        "MACRO_BIS_COUNTRIES",
        "US,XM,JP,GB,CN,DE,FR,IT,ES,CA,AU,KR,CH,SE,IN,BR,MX",
    ).split(",")
    if c.strip()
)

# BIS REF_AREA -> our region code (lowercase; XM -> ea).
_REGION_MAP = {"XM": "ea"}


def _region_of(ref_area: str) -> str:
    return _REGION_MAP.get(ref_area.upper(), ref_area.lower())


# (flow, version, key_template, series_id, publication_lag_days)
# {CTYS} is replaced with the +-joined country list; FREQ is the first key dim.
_BIS_SPECS: tuple[tuple[str, str, str, str, int], ...] = (
    # Total credit, % of GDP, adjusted for breaks. Private/households/NFCs at
    # market value; general government at NOMINAL value (the fiscal-standard
    # face-value measure Dalio's debt ratios use).
    ("WS_TC", "2.0", "Q.{CTYS}.P.A.M.770.A", "tc_private_pgdp", 150),
    ("WS_TC", "2.0", "Q.{CTYS}.H.A.M.770.A", "tc_households_pgdp", 150),
    ("WS_TC", "2.0", "Q.{CTYS}.N.A.M.770.A", "tc_nfc_pgdp", 150),
    ("WS_TC", "2.0", "Q.{CTYS}.G.A.N.770.A", "tc_govt_pgdp", 150),
    # Debt service ratios (households / NFCs / private non-financial).
    # Levels are NOT cross-country comparable (BIS instalment assumption) —
    # consumers must use changes / own-history z-scores.
    ("WS_DSR", "1.0", "Q.{CTYS}.H", "dsr_households", 150),
    ("WS_DSR", "1.0", "Q.{CTYS}.N", "dsr_nfc", 150),
    ("WS_DSR", "1.0", "Q.{CTYS}.P", "dsr_private", 150),
    # BIS official credit-to-GDP gap (reference; engine recomputes Hamilton-style).
    ("WS_CREDIT_GAP", "1.0", "Q.{CTYS}.P.A.C", "credit_gap_bis", 150),
    # Central bank policy rates, monthly end-of-period.
    ("WS_CBPOL", "1.0", "M.{CTYS}", "policy_rate", 7),
)


def _quarter_end(period: str) -> str | None:
    """'2025-Q4' -> '2025-12-31'."""
    try:
        year_s, q_s = period.split("-Q")
        year, q = int(year_s), int(q_s)
        month = q * 3
        nxt = date_cls(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
        return (nxt - timedelta(days=1)).isoformat()
    except Exception:
        return None


def _month_end(period: str) -> str | None:
    """'2026-04' -> '2026-04-30' (CBPOL is end-of-period)."""
    try:
        year_s, m_s = period.split("-")
        year, month = int(year_s), int(m_s)
        nxt = date_cls(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
        return (nxt - timedelta(days=1)).isoformat()
    except Exception:
        return None


def _obs_date(period: str) -> str | None:
    period = (period or "").strip()
    if "-Q" in period:
        return _quarter_end(period)
    if len(period) == 7 and period[4] == "-":
        return _month_end(period)
    if len(period) == 10:
        return period
    if len(period) == 4 and period.isdigit():
        return f"{period}-12-31"
    return None


def fetch_bis_flow(flow: str, version: str, key: str) -> list[dict]:
    """One SDMX CSV data query. Returns [{ref_area, period, value}]. Never raises."""
    url = f"{BIS_API_BASE}/{flow}/{version}/{key}?format=csv"
    try:
        resp = requests.get(url, timeout=BIS_REQUEST_TIMEOUT)
        resp.raise_for_status()
        out: list[dict] = []
        for row in csv.DictReader(io.StringIO(resp.text)):
            ref_area = (row.get("REF_AREA") or row.get("BORROWERS_CTY") or "").strip()
            period = (row.get("TIME_PERIOD") or "").strip()
            raw = (row.get("OBS_VALUE") or "").strip()
            if not ref_area or not period or raw in ("", "NaN"):
                continue
            try:
                value = float(raw)
            except ValueError:
                continue
            out.append({"ref_area": ref_area, "period": period, "value": value})
        return out
    except Exception as e:
        log.warning("bis_client: fetch %s/%s/%s failed: %s", flow, version, key, e)
        return []


def _persist_series(conn, *, source: str, series_id: str, lag_days: int, obs: list[dict], source_ref: str) -> int:
    """Scoped delete+reinsert per (region, source, series_id). Returns rows written."""
    by_region: dict[str, dict[str, float]] = {}
    for o in obs:
        d = _obs_date(o["period"])
        if not d:
            continue
        by_region.setdefault(_region_of(o["ref_area"]), {})[d] = o["value"]

    written = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for region, dated in by_region.items():
        params = []
        for d, v in sorted(dated.items()):
            pub = (datetime.fromisoformat(d) + timedelta(days=lag_days)).date().isoformat()
            params.append(
                {
                    "region": region,
                    "source": source,
                    "sid": series_id,
                    "d": d,
                    "v": v,
                    "pub": pub,
                    "src": source_ref,
                    "now": now_iso,
                }
            )
        if not params:
            continue
        conn.execute(
            text(
                "DELETE FROM macro_country_series "
                "WHERE region=:region AND source=:source AND series_id=:sid"
            ),
            {"region": region, "source": source, "sid": series_id},
        )
        conn.execute(
            text(
                """
                INSERT INTO macro_country_series
                  (region, source, series_id, date, value, published_at, source_ref, created_at, updated_at)
                VALUES (:region, :source, :sid, :d, :v, :pub, :src, :now, :now)
                """
            ),
            params,
        )
        written += len(params)
    return written


def run_bis_ingest(countries: tuple[str, ...] | None = None) -> dict:
    """Batch entry point: pull all BIS specs for the country set. Never raises."""
    if not MACRO_COUNTRY_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    ctys = "+".join(countries or BIS_COUNTRIES)
    written: dict[str, int] = {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for flow, version, key_tpl, series_id, lag_days in _BIS_SPECS:
                key = key_tpl.format(CTYS=ctys)
                obs = fetch_bis_flow(flow, version, key)
                written[series_id] = _persist_series(
                    conn,
                    source="bis",
                    series_id=series_id,
                    lag_days=lag_days,
                    obs=obs,
                    source_ref=f"bis:{flow}/{version}",
                )
            conn.commit()
        total = sum(written.values())
        return {"ok": True, "rows_written": total, "series": written}
    except Exception as e:
        log.exception("bis_client: run_bis_ingest failed: %s", e)
        return {"ok": False, "error": str(e), "series": written}


def fetch_country_series(
    region: str,
    series_id: str,
    *,
    source: str = "bis",
    as_of: str | None = None,
) -> list[tuple[str, float]]:
    """Ascending [(date, value)] honoring published_at <= as_of when given. Never raises."""
    try:
        eng = get_engine()
        clause = "AND published_at <= :asof" if as_of else ""
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT date, value FROM macro_country_series
                    WHERE region=:r AND source=:src AND series_id=:sid AND value IS NOT NULL
                    {clause}
                    ORDER BY date
                    """
                ),
                {"r": region, "src": source, "sid": series_id, **({"asof": as_of} if as_of else {})},
            ).fetchall()
        return [(str(r[0])[:10], float(r[1])) for r in rows]
    except Exception as e:
        log.warning("bis_client: fetch_country_series(%s,%s) failed: %s", region, series_id, e)
        return []
