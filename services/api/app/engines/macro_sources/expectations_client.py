# app/engines/macro_sources/expectations_client.py
"""IMF WEO vintage-forecast ingest (Dalio-engine Phase 5.1 — what's discounted).

Every WEO edition (April/October) is a dated publication whose forecast years
constitute the consensus discounted path AS OF that date — genuinely
point-in-time, for every country at once. Served reliably by DBnomics
(api.db.nomics.world, free; the imf.org media CDN blocks non-browser clients).

Subjects (v1): NGDP_RPCH -> gdp_growth, PCPIPCH -> cpi_inflation (%/yr).
Stored: `macro_expectations` rows (region, source='imf_weo', subject,
target_period=YYYY-12-31, vintage_date=edition publication date, value).
Target years kept: vintage_year-1 .. vintage_year+5 (the current-year estimate
plus the 5-year path — realized deep history lives in the spine, not here).

Atomic + manifest-sealed ('expectations' source group), per the house pattern.
"""
from __future__ import annotations

import json
import logging
import os
from calendar import monthrange
from datetime import datetime, timezone

import requests
from sqlalchemy import text

from ...db import get_engine
from .bis_client import MACRO_COUNTRY_INGEST_ENABLED, _write_ingest_seal

log = logging.getLogger(__name__)

DBNOMICS_BASE = "https://api.db.nomics.world/v22"
# Current-edition supplement: DBnomics's WEO mirror stalled at the 2025-04
# edition (IMF portal migration); the IMF gateway serves the CURRENT edition
# with an explicit PUBLICATION_DATE column (proper vintage attribution).
IMF_WEO_URL = "https://api.imf.org/external/sdmx/2.1/data/IMF.RES,WEO"
WEO_REQUEST_TIMEOUT = float(os.getenv("WEO_REQUEST_TIMEOUT", "90.0"))

# WEO ISO3 <-> our region codes (euro area is a WEOAGG aggregate — omitted in v1;
# its members DE/FR/IT/ES/NL/BE are covered individually).
WEO_COUNTRIES: dict[str, str] = {
    "USA": "us", "JPN": "jp", "GBR": "gb", "CHN": "cn", "DEU": "de", "FRA": "fr",
    "ITA": "it", "ESP": "es", "CAN": "ca", "AUS": "au", "KOR": "kr", "CHE": "ch",
    "SWE": "se", "IND": "in", "BRA": "br", "MEX": "mx", "NLD": "nl", "BEL": "be",
    "HKG": "hk", "SGP": "sg", "MYS": "my", "ZAF": "za",
}
WEO_SUBJECTS: dict[str, str] = {"NGDP_RPCH": "gdp_growth", "PCPIPCH": "cpi_inflation"}
# Historical availability is bound to DBnomics' per-series `indexed_at` date.
# When a fixture or legacy mirror omits that field, month-end is the conservative
# fallback: it may delay a signal but cannot expose it before the edition month ends.
_TARGET_YEARS_BACK = 1
_TARGET_YEARS_FWD = 5


def list_weo_editions() -> list[str]:
    """['2008-04', ..., latest] country-level WEO editions on DBnomics. Never raises."""
    try:
        resp = requests.get(f"{DBNOMICS_BASE}/datasets/IMF?limit=500", timeout=WEO_REQUEST_TIMEOUT)
        resp.raise_for_status()
        docs = (resp.json().get("datasets") or {}).get("docs") or []
        out = []
        for ds in docs:
            code = ds.get("code") or ""
            if code.startswith("WEO:"):
                out.append(code.split(":", 1)[1])
        return sorted(out)
    except Exception as e:
        log.warning("expectations_client: edition list failed: %s", e)
        return []


def fetch_weo_edition(edition: str) -> list[dict]:
    """All (region, subject, target_year, value) rows for one edition. Never raises."""
    dims = json.dumps(
        {"weo-country": sorted(WEO_COUNTRIES), "weo-subject": sorted(WEO_SUBJECTS)},
        separators=(",", ":"),
    )
    url = f"{DBNOMICS_BASE}/series/IMF/WEO:{edition}"
    try:
        resp = requests.get(
            url,
            params={"dimensions": dims, "observations": "1", "limit": "1000"},
            timeout=WEO_REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        docs = (resp.json().get("series") or {}).get("docs") or []
    except Exception as e:
        log.warning("expectations_client: fetch WEO:%s failed: %s", edition, e)
        return []
    vintage_year = int(edition[:4])
    lo, hi = vintage_year - _TARGET_YEARS_BACK, vintage_year + _TARGET_YEARS_FWD
    out: list[dict] = []
    for s in docs:
        parts = (s.get("series_code") or "").split(".")
        if len(parts) < 2 or parts[0] not in WEO_COUNTRIES or parts[1] not in WEO_SUBJECTS:
            continue
        region = WEO_COUNTRIES[parts[0]]
        subject = WEO_SUBJECTS[parts[1]]
        for period, value in zip(s.get("period") or [], s.get("value") or []):
            try:
                year = int(str(period)[:4])
                v = float(value)
            except (TypeError, ValueError):
                continue
            if lo <= year <= hi:
                out.append({
                    "region": region,
                    "subject": subject,
                    "target_year": year,
                    "value": v,
                    "available_at": str(s.get("indexed_at") or "")[:10] or None,
                })
    return out


def _vintage_date(edition: str, rows: list[dict] | None = None) -> str:
    indexed_dates = sorted({
        str(row.get("available_at"))[:10]
        for row in (rows or [])
        if row.get("available_at")
    })
    if indexed_dates:
        return indexed_dates[-1]
    year, month = int(edition[:4]), int(edition[5:7])
    return f"{year:04d}-{month:02d}-{monthrange(year, month)[1]:02d}"


def _edition_bounds(edition: str) -> tuple[str, str]:
    year, month = int(edition[:4]), int(edition[5:7])
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
    return f"{year:04d}-{month:02d}-01", f"{next_year:04d}-{next_month:02d}-01"


def fetch_weo_current_from_imf() -> tuple[str | None, list[dict]]:
    """(vintage_date, rows) for the CURRENT WEO edition from the IMF gateway.

    Vintage comes from the response's own PUBLICATION_DATE — never inferred.
    Returns (None, []) on any failure. Never raises.
    """
    import csv as _csv
    import io as _io

    key = f"{'+'.join(sorted(WEO_COUNTRIES))}.{'+'.join(sorted(WEO_SUBJECTS))}.A"
    year_now = datetime.now(timezone.utc).year
    try:
        resp = requests.get(
            f"{IMF_WEO_URL}/{key}",
            params={"startPeriod": str(year_now - _TARGET_YEARS_BACK - 1)},
            headers={"Accept": "text/csv"},
            timeout=WEO_REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        raw_rows = list(_csv.DictReader(_io.StringIO(resp.text)))
    except Exception as e:
        log.warning("expectations_client: IMF gateway current-edition fetch failed: %s", e)
        return None, []
    pub_dates = {str(r.get("PUBLICATION_DATE") or "")[:10] for r in raw_rows if r.get("PUBLICATION_DATE")}
    pub_dates.discard("")
    if not pub_dates:
        return None, []
    vintage = max(pub_dates)
    vintage_year = int(vintage[:4])
    lo, hi = vintage_year - _TARGET_YEARS_BACK, vintage_year + _TARGET_YEARS_FWD
    out: list[dict] = []
    for r in raw_rows:
        country = (r.get("COUNTRY") or "").strip()
        indicator = (r.get("INDICATOR") or "").strip()
        if country not in WEO_COUNTRIES or indicator not in WEO_SUBJECTS:
            continue
        try:
            year = int(str(r.get("TIME_PERIOD"))[:4])
            v = float(r.get("OBS_VALUE"))
        except (TypeError, ValueError):
            continue
        if lo <= year <= hi:
            out.append(
                {"region": WEO_COUNTRIES[country], "subject": WEO_SUBJECTS[indicator],
                 "target_year": year, "value": v}
            )
    return vintage, out


def run_weo_ingest(editions: list[str] | None = None) -> dict:
    """Atomic batch entry point (all-or-nothing + manifest seal). Never raises.

    Idempotent per edition: an edition already fully present is skipped (its
    rows are immutable historical documents).
    """
    if not MACRO_COUNTRY_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written: dict[str, int] = {}
    try:
        eds = editions or list_weo_editions()
        if not eds:
            return {"ok": False, "rows_written": 0, "reason": "no_editions_listed", "committed": False}
        eng = get_engine()
        now_iso = datetime.now(timezone.utc).isoformat()
        with eng.connect() as conn:
            for edition in eds:
                rows = fetch_weo_edition(edition)
                if not rows:
                    return {
                        "ok": False, "rows_written": sum(written.values()), "series": written,
                        "failed_edition": edition, "committed": False,
                    }
                vdate = _vintage_date(edition, rows)
                lo, hi = _edition_bounds(edition)
                have_exact = conn.execute(
                    text(
                        "SELECT count(*) FROM macro_expectations "
                        "WHERE source='imf_weo' AND vintage_date=:v"
                    ),
                    {"v": vdate},
                ).scalar() or 0
                have_month = conn.execute(
                    text(
                        "SELECT count(*) FROM macro_expectations WHERE source='imf_weo' "
                        "AND vintage_date>=:lo AND vintage_date<:hi"
                    ),
                    {"lo": lo, "hi": hi},
                ).scalar() or 0
                if have_exact == len(rows) and have_month == have_exact:
                    written[edition] = 0  # already ingested (immutable)
                    continue
                conn.execute(
                    text(
                        "DELETE FROM macro_expectations WHERE source='imf_weo' "
                        "AND vintage_date>=:lo AND vintage_date<:hi"
                    ),
                    {"lo": lo, "hi": hi},
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO macro_expectations
                          (region, source, subject, target_period, vintage_date, value, created_at)
                        VALUES (:region, 'imf_weo', :subject, :tp, :v, :value, :now)
                        """
                    ),
                    [
                        {
                            "region": r["region"],
                            "subject": r["subject"],
                            "tp": f"{r['target_year']}-12-31",
                            "v": vdate,
                            "value": r["value"],
                            "now": now_iso,
                        }
                        for r in rows
                    ],
                )
                written[edition] = len(rows)
            # Current-edition supplement from the IMF gateway (non-fatal on
            # failure — the historical editions above still seal).
            cur_vintage, cur_rows = fetch_weo_current_from_imf()
            supplement_status = "unavailable"
            if cur_vintage and cur_rows:
                cur_lo, cur_hi = _edition_bounds(cur_vintage[:7])
                have = conn.execute(
                    text(
                        "SELECT count(*) FROM macro_expectations "
                        "WHERE source='imf_weo' AND vintage_date=:v"
                    ),
                    {"v": cur_vintage},
                ).scalar() or 0
                have_month = conn.execute(
                    text(
                        "SELECT count(*) FROM macro_expectations WHERE source='imf_weo' "
                        "AND vintage_date>=:lo AND vintage_date<:hi"
                    ),
                    {"lo": cur_lo, "hi": cur_hi},
                ).scalar() or 0
                if have == len(cur_rows) and have_month == have:
                    supplement_status = f"already_present:{cur_vintage}"
                else:
                    conn.execute(
                        text(
                            "DELETE FROM macro_expectations WHERE source='imf_weo' "
                            "AND vintage_date>=:lo AND vintage_date<:hi"
                        ),
                        {"lo": cur_lo, "hi": cur_hi},
                    )
                    conn.execute(
                        text(
                            """
                            INSERT INTO macro_expectations
                              (region, source, subject, target_period, vintage_date, value, created_at)
                            VALUES (:region, 'imf_weo', :subject, :tp, :v, :value, :now)
                            """
                        ),
                        [
                            {
                                "region": r["region"], "subject": r["subject"],
                                "tp": f"{r['target_year']}-12-31", "v": cur_vintage,
                                "value": r["value"], "now": now_iso,
                            }
                            for r in cur_rows
                        ],
                    )
                    written[f"imf_gateway:{cur_vintage}"] = len(cur_rows)
                    supplement_status = f"ingested:{cur_vintage}"
            persisted = [
                dict(row)
                for row in conn.execute(
                    text(
                        "SELECT region, 'imf_weo' AS source, subject AS series_id, target_period AS date, "
                        "value, vintage_date AS published_at, 'dbnomics:IMF/WEO' AS source_ref "
                        "FROM macro_expectations WHERE source='imf_weo' "
                        "ORDER BY region, subject, target_period, vintage_date"
                    )
                ).mappings().all()
            ]
            seal_hash = _write_ingest_seal(
                conn, "expectations",
                covered_regions=sorted(set(WEO_COUNTRIES.values())),
                rows=persisted,
            )
            conn.commit()
        return {
            "ok": True,
            "rows_written": sum(written.values()),
            "editions": {k: v for k, v in written.items() if v},
            "editions_skipped": sum(1 for v in written.values() if v == 0),
            "current_edition": supplement_status,
            "historical_vintage_timing": "dbnomics_indexed_at_with_conservative_month_end_fallback",
            "committed": True,
            "ingest_seal_hash": seal_hash,
        }
    except Exception as e:
        log.exception("expectations_client: run_weo_ingest failed: %s", e)
        return {"ok": False, "error": str(e), "series": written}


def fetch_expectation_path(region: str, subject: str, as_of: str, *, source: str = "imf_weo") -> dict[int, float]:
    """The DISCOUNTED path known at as_of: latest vintage <= as_of -> {target_year: value}. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            vintage = conn.execute(
                text(
                    "SELECT max(vintage_date) FROM macro_expectations "
                    "WHERE region=:r AND source=:s AND subject=:sub AND vintage_date<=:asof"
                ),
                {"r": region, "s": source, "sub": subject, "asof": as_of},
            ).scalar()
            if not vintage:
                return {}
            rows = conn.execute(
                text(
                    "SELECT target_period, value FROM macro_expectations "
                    "WHERE region=:r AND source=:s AND subject=:sub AND vintage_date=:v"
                ),
                {"r": region, "s": source, "sub": subject, "v": vintage},
            ).fetchall()
        return {int(str(tp)[:4]): float(v) for tp, v in rows if v is not None}
    except Exception as e:
        log.warning("expectations_client: fetch_expectation_path(%s,%s) failed: %s", region, subject, e)
        return {}
