from __future__ import annotations

import csv
import io
import os
import re
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Any

import requests
from sqlalchemy import text

from ..db import get_engine
from ..migrations import has_table, require_table
from .research_factory_store import (
    dumps_json,
    json_bind,
    loads_json,
    normalize_region,
    now_iso,
    ts_bind,
)


PHASE1_SOURCE_IDS: tuple[str, ...] = (
    "sec_ticker_map",
    "nasdaq_symbol_directory",
    "finra_short_interest",
    "finra_daily_short_volume",
    "finra_ats_transparency",
    "sec_fails_to_deliver",
    "fred_api",
    "bls_api",
    "bea_api",
    "treasury_fiscaldata_api",
    "cftc_cot",
    "fed_h15",
)

_SEC_HEADERS = {
    "User-Agent": "invest-copilot/1.0 (research-factory; contact=contact@example.com)",
    "Accept-Encoding": "gzip, deflate",
}

_REQ_TIMEOUT = 40
_FINRA_HEADERS = {"Content-Type": "application/json"}

_FRED_SERIES: tuple[str, ...] = ("DGS10", "DGS2", "FEDFUNDS", "UNRATE", "CPIAUCSL")
_BLS_SERIES: tuple[str, ...] = ("LNS14000000", "CUUR0000SA0")


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _freshness_score(asof_ts: Any) -> float:
    ts = _parse_dt(asof_ts)
    if ts is None:
        return 0.0
    age_days = max(0.0, (datetime.now(timezone.utc) - ts).total_seconds() / 86400.0)
    if age_days <= 1.0:
        return 100.0
    if age_days <= 7.0:
        return max(85.0, 100.0 - (age_days - 1.0) * 2.5)
    if age_days <= 30.0:
        return max(60.0, 85.0 - (age_days - 7.0) * 1.1)
    if age_days <= 120.0:
        return max(25.0, 60.0 - (age_days - 30.0) * 0.39)
    return max(0.0, 25.0 - min(25.0, (age_days - 120.0) * 0.1))


def _table_has_column(table_name: str, column_name: str) -> bool:
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            try:
                rows = conn.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
            except Exception:
                return False
            return any(str(r.get("name") or "").lower() == column_name.lower() for r in rows)
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:table_name
                  AND column_name=:column_name
                LIMIT 1
                """
            ),
            {"table_name": table_name, "column_name": column_name},
        ).first()
    return bool(row)


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    raw = str(value).strip().replace(",", "")
    if not raw or raw in {"ND", "NA", "-", "null", "None"}:
        return None
    try:
        return float(raw)
    except Exception:
        return None


def _to_iso_date(value: Any) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if len(raw) == 8 and raw.isdigit():
        # YYYYMMDD
        raw = f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]}"
    quarter_raw = raw.upper()
    if len(quarter_raw) in {6, 7} and quarter_raw[4] == "Q":
        # YYYYQn or YYYYQnn-style inputs from macro providers -> quarter end date
        try:
            y = int(quarter_raw[0:4])
            q = int(quarter_raw[5] if len(quarter_raw) == 6 else quarter_raw[6])
        except Exception:
            q = 0
        month_day = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}.get(q)
        if month_day:
            return f"{y}-{month_day}"
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except Exception:
        return None


def _parse_csv_rows(text_payload: str) -> list[dict[str, Any]]:
    header = (text_payload.splitlines()[0] if text_payload else "") or ""
    delimiter = "|" if ("|" in header and header.count("|") >= header.count(",")) else ","
    rows: list[dict[str, Any]] = []
    reader = csv.DictReader(io.StringIO(text_payload), delimiter=delimiter)
    for row in reader:
        if not isinstance(row, dict):
            continue
        clean = {str(k or "").strip(): (str(v).strip() if v is not None else None) for k, v in row.items()}
        rows.append(clean)
    return rows


def _parse_finra_rows(resp: requests.Response) -> list[dict[str, Any]]:
    # FINRA endpoints primarily return JSON arrays; keep CSV fallback for compatibility.
    try:
        payload = resp.json()
    except Exception:
        payload = None

    if isinstance(payload, list):
        out: list[dict[str, Any]] = []
        for row in payload:
            if isinstance(row, dict):
                out.append({str(k or "").strip(): row.get(k) for k in row.keys()})
        return out
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            out: list[dict[str, Any]] = []
            for row in data:
                if isinstance(row, dict):
                    out.append({str(k or "").strip(): row.get(k) for k in row.keys()})
            return out

    return _parse_csv_rows(resp.text)


def _persist_rows(sql: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    chunk_size = max(100, min(int(os.getenv("PHASE1_INSERT_CHUNK_SIZE", "1000") or "1000"), 5000))
    inserted = 0
    with get_engine().begin() as conn:
        for i in range(0, len(rows), chunk_size):
            batch = rows[i : i + chunk_size]
            if not batch:
                continue
            conn.execute(text(sql), batch)
            inserted += len(batch)
    return inserted


def _replace_rows_for_region(
    *,
    table_name: str,
    region: str,
    rows: list[dict[str, Any]],
    insert_sql: str,
) -> int:
    chunk_size = max(100, min(int(os.getenv("PHASE1_INSERT_CHUNK_SIZE", "1000") or "1000"), 5000))
    inserted = 0
    with get_engine().begin() as conn:
        conn.execute(text(f"DELETE FROM {table_name} WHERE region = :region"), {"region": region})
        for i in range(0, len(rows), chunk_size):
            batch = rows[i : i + chunk_size]
            if not batch:
                continue
            conn.execute(text(insert_sql), batch)
            inserted += len(batch)
    return inserted


def _replace_rows_scoped(
    *,
    table_name: str,
    region: str,
    rows: list[dict[str, Any]],
    insert_sql: str,
    delete_where: str,
    delete_params: dict[str, Any],
) -> int:
    """Refresh variant that deletes ONLY the slice being reinserted.

    Deep-history guard: several tables (macro_fred_series, sec_fails_to_deliver)
    carry manual deep backfills far beyond what the scheduled collector reloads.
    A region-wide DELETE + latest-window reload silently destroys that history,
    so windowed collectors must scope their DELETE to exactly the
    (series, date-window) they are about to rewrite.
    """
    chunk_size = max(100, min(int(os.getenv("PHASE1_INSERT_CHUNK_SIZE", "1000") or "1000"), 5000))
    inserted = 0
    with get_engine().begin() as conn:
        conn.execute(
            text(f"DELETE FROM {table_name} WHERE region = :region AND {delete_where}"),
            {"region": region, **delete_params},
        )
        for i in range(0, len(rows), chunk_size):
            batch = rows[i : i + chunk_size]
            if not batch:
                continue
            conn.execute(text(insert_sql), batch)
            inserted += len(batch)
    return inserted


def _dedupe_rows(rows: list[dict[str, Any]], key_fields: tuple[str, ...]) -> list[dict[str, Any]]:
    if not rows:
        return []
    by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        key = tuple(row.get(k) for k in key_fields)
        by_key[key] = row
    return list(by_key.values())


def _source_snapshot_from_table(
    *,
    source_id: str,
    table_candidates: list[str],
    region: str,
    date_candidates: list[str] | None = None,
    sample_columns: list[str] | None = None,
) -> dict[str, Any] | None:
    eng = get_engine()
    date_candidates = date_candidates or ["asof_ts", "date", "ts", "updated_at", "created_at"]
    sample_columns = sample_columns or ["symbol"]

    table_name = next((t for t in table_candidates if has_table(t)), None)
    if not table_name:
        return None

    has_region = _table_has_column(table_name, "region")
    date_col = next((c for c in date_candidates if _table_has_column(table_name, c)), None)
    source_col = "source_id" if _table_has_column(table_name, "source_id") else ("source" if _table_has_column(table_name, "source") else None)
    sample_cols = [c for c in sample_columns if _table_has_column(table_name, c)]
    if not sample_cols:
        sample_cols = ["*"]

    count_sql = f"SELECT COUNT(*) AS n FROM {table_name}"
    latest_sql = f"SELECT MAX({date_col}) AS latest_at FROM {table_name}" if date_col else None
    sample_sql = f"SELECT {', '.join(sample_cols)} FROM {table_name}"
    source_filter = ""
    params: dict[str, Any] = {}
    if has_region:
        source_filter += " WHERE region = :region"
        params["region"] = region
    if source_col:
        op = " WHERE " if not source_filter else " AND "
        source_filter += f"{op}{source_col} = :source_id"
        params["source_id"] = source_id

    with eng.connect() as conn:
        row = conn.execute(text(count_sql + source_filter), params).mappings().first()
        count = int((row or {}).get("n") or 0)
        latest_at = None
        if latest_sql:
            latest_row = conn.execute(text(latest_sql + source_filter), params).mappings().first()
            latest_at = (latest_row or {}).get("latest_at")
        samples = conn.execute(
            text(sample_sql + source_filter + " LIMIT 10"),
            params,
        ).mappings().all()

    payload = {
        "table_name": table_name,
        "sample_rows": [dict(r) for r in samples],
        "source_filter_column": source_col,
    }
    return {
        "source_id": source_id,
        "status": "ok_internal" if count > 0 else "no_internal_data",
        "record_count": count,
        "asof_ts": latest_at,
        "payload": payload,
        "source_refs": [{"source": "internal_db", "table": table_name}],
        "error": None,
    }


def _collect_sec_ticker_map(*, region: str, allow_external: bool) -> dict[str, Any]:
    if has_table("screen_universe"):
        reg_filter = ""
        if _table_has_column("screen_universe", "country"):
            if region == "us":
                reg_filter = " AND (UPPER(COALESCE(country, '')) = 'UNITED STATES' OR UPPER(symbol) NOT LIKE '%.NS')"
            else:
                reg_filter = " AND (UPPER(COALESCE(country, '')) = 'INDIA' OR UPPER(symbol) LIKE '%.NS')"
        with get_engine().connect() as conn:
            summary = conn.execute(
                text(
                    f"""
                    SELECT COUNT(*) AS rows,
                           COUNT(DISTINCT symbol) AS symbols,
                           COUNT(DISTINCT cik) AS ciks,
                           MAX(COALESCE(run_ts, updated_at)) AS latest_at
                    FROM screen_universe
                    WHERE symbol IS NOT NULL
                      AND symbol <> ''
                      AND cik IS NOT NULL
                      AND cik <> ''
                      {reg_filter}
                    """
                )
            ).mappings().first()
            samples = conn.execute(
                text(
                    f"""
                    SELECT symbol, cik, name
                    FROM screen_universe
                    WHERE symbol IS NOT NULL
                      AND symbol <> ''
                      AND cik IS NOT NULL
                      AND cik <> ''
                      {reg_filter}
                    ORDER BY symbol
                    LIMIT 25
                    """
                )
            ).mappings().all()
        rows = int((summary or {}).get("rows") or 0)
        if rows > 0:
            return {
                "source_id": "sec_ticker_map",
                "status": "ok_internal",
                "record_count": rows,
                "asof_ts": (summary or {}).get("latest_at"),
                "payload": {
                    "distinct_symbols": int((summary or {}).get("symbols") or 0),
                    "distinct_ciks": int((summary or {}).get("ciks") or 0),
                    "sample_rows": [dict(r) for r in samples],
                    "tables_used": ["screen_universe"],
                },
                "source_refs": [{"source": "internal_db", "table": "screen_universe"}],
                "error": None,
            }

    if not allow_external:
        return {
            "source_id": "sec_ticker_map",
            "status": "no_internal_data",
            "record_count": 0,
            "asof_ts": datetime.now(timezone.utc),
            "payload": {"reason": "no_internal_rows; external_fetch_disabled"},
            "source_refs": [],
            "error": None,
        }

    resp = requests.get("https://www.sec.gov/files/company_tickers.json", headers=_SEC_HEADERS, timeout=_REQ_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    rows = [v for v in data.values() if isinstance(v, dict)] if isinstance(data, dict) else []
    sample = rows[:25]
    return {
        "source_id": "sec_ticker_map",
        "status": "ok_external",
        "record_count": len(rows),
        "asof_ts": datetime.now(timezone.utc),
        "payload": {"sample_rows": sample},
        "source_refs": [{"source": "sec", "url": "https://www.sec.gov/files/company_tickers.json"}],
        "error": None,
    }


def _collect_nasdaq_symbol_directory(*, region: str, allow_external: bool) -> dict[str, Any]:
    if region != "us":
        return {
            "source_id": "nasdaq_symbol_directory",
            "status": "region_not_applicable",
            "record_count": 0,
            "asof_ts": datetime.now(timezone.utc),
            "payload": {"reason": "only_us"},
            "source_refs": [],
            "error": None,
        }

    if has_table("universe_us"):
        with get_engine().connect() as conn:
            summary = conn.execute(
                text(
                    """
                    SELECT COUNT(*) AS rows,
                           COUNT(DISTINCT symbol) AS symbols
                    FROM universe_us
                    WHERE symbol IS NOT NULL AND symbol <> ''
                    """
                )
            ).mappings().first()
            samples = conn.execute(
                text(
                    """
                    SELECT symbol, name
                    FROM universe_us
                    WHERE symbol IS NOT NULL AND symbol <> ''
                    ORDER BY symbol
                    LIMIT 25
                    """
                )
            ).mappings().all()
        rows = int((summary or {}).get("rows") or 0)
        if rows > 0:
            asof = None
            if has_table("screen_universe") and _table_has_column("screen_universe", "run_ts"):
                with get_engine().connect() as conn:
                    asof_row = conn.execute(text("SELECT MAX(run_ts) AS latest_at FROM screen_universe")).mappings().first()
                asof = (asof_row or {}).get("latest_at")
            return {
                "source_id": "nasdaq_symbol_directory",
                "status": "ok_internal",
                "record_count": rows,
                "asof_ts": asof or datetime.now(timezone.utc),
                "payload": {
                    "distinct_symbols": int((summary or {}).get("symbols") or 0),
                    "sample_rows": [dict(r) for r in samples],
                    "tables_used": ["universe_us"],
                },
                "source_refs": [{"source": "internal_db", "table": "universe_us"}],
                "error": None,
            }

    if not allow_external:
        return {
            "source_id": "nasdaq_symbol_directory",
            "status": "no_internal_data",
            "record_count": 0,
            "asof_ts": datetime.now(timezone.utc),
            "payload": {"reason": "no_internal_rows; external_fetch_disabled"},
            "source_refs": [],
            "error": None,
        }

    url = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
    resp = requests.get(url, timeout=_REQ_TIMEOUT)
    resp.raise_for_status()
    parsed: list[dict[str, Any]] = []
    reader = csv.DictReader(io.StringIO(resp.text), delimiter="|")
    for row in reader:
        symbol = str(row.get("Symbol") or "").upper().strip()
        if not symbol or symbol == "FILE CREATION TIME":
            continue
        parsed.append(
            {
                "symbol": symbol,
                "name": row.get("Security Name"),
                "market_category": row.get("Market Category"),
                "test_issue": row.get("Test Issue"),
                "financial_status": row.get("Financial Status"),
            }
        )
    return {
        "source_id": "nasdaq_symbol_directory",
        "status": "ok_external",
        "record_count": len(parsed),
        "asof_ts": datetime.now(timezone.utc),
        "payload": {"sample_rows": parsed[:25]},
        "source_refs": [{"source": "nasdaqtrader", "url": url}],
        "error": None,
    }


def _generic_table_collector(source_id: str, region: str) -> dict[str, Any]:
    table_map: dict[str, list[str]] = {
        "finra_short_interest": ["finra_short_interest", "short_interest", "market_short_interest"],
        "finra_daily_short_volume": ["finra_daily_short_volume", "short_sale_volume_daily", "finra_short_volume"],
        "finra_ats_transparency": ["finra_ats_transparency", "finra_ats_volume", "ats_transparency"],
        "sec_fails_to_deliver": ["sec_fails_to_deliver", "fails_to_deliver", "sec_ftd"],
        "fred_api": ["macro_fred_series", "fred_series", "macro_series_fred"],
        "bls_api": ["macro_bls_series", "bls_series"],
        "bea_api": ["macro_bea_series", "bea_series"],
        "treasury_fiscaldata_api": ["macro_treasury_series", "treasury_fiscaldata_series"],
        "cftc_cot": ["macro_cftc_cot", "cftc_cot"],
        "fed_h15": ["macro_fed_h15", "fed_h15_rates", "fed_h15"],
    }
    sample_map: dict[str, list[str]] = {
        "finra_short_interest": ["symbol", "settlement_date", "current_short_interest"],
        "finra_daily_short_volume": ["symbol", "date", "short_volume", "total_volume"],
        "finra_ats_transparency": ["symbol", "date", "ats_volume", "total_volume"],
        "sec_fails_to_deliver": ["symbol", "settlement_date", "quantity"],
        "fred_api": ["series_id", "date", "value"],
        "bls_api": ["series_id", "date", "value"],
        "bea_api": ["series_id", "date", "value"],
        "treasury_fiscaldata_api": ["series_id", "date", "value"],
        "cftc_cot": ["market_name", "report_date", "open_interest"],
        "fed_h15": ["series_id", "date", "value"],
    }
    out = _source_snapshot_from_table(
        source_id=source_id,
        table_candidates=table_map.get(source_id) or [],
        region=region,
        date_candidates=["asof_ts", "date", "record_date", "report_date", "settlement_date", "updated_at", "created_at", "ts"],
        sample_columns=sample_map.get(source_id) or ["symbol", "date", "value"],
    )
    if out is not None:
        return out
    return {
        "source_id": source_id,
        "status": "no_internal_data",
        "record_count": 0,
        "asof_ts": datetime.now(timezone.utc),
        "payload": {"reason": "no_internal_table_found"},
        "source_refs": [],
        "error": None,
    }


def _finra_partition_sort_key(value: str | None) -> tuple[int, str]:
    raw = str(value or "").strip()
    if not raw:
        return (0, "")
    as_date = _to_iso_date(raw)
    if as_date:
        return (2, as_date)
    return (1, raw)


def _fetch_finra_partition_filters(dataset_name: str) -> list[dict[str, str] | None]:
    """
    Discover latest FINRA partition(s) and return compare-filter payloads.
    Falls back to [None] when partition metadata is unavailable.
    """
    url = f"https://api.finra.org/partitions/group/otcMarket/name/{dataset_name}"
    try:
        resp = requests.get(url, headers={"Accept": "application/json"}, timeout=_REQ_TIMEOUT)
        resp.raise_for_status()
        parsed = resp.json()
        payload = parsed if isinstance(parsed, dict) else {}
        fields = [str(f or "").strip() for f in (payload.get("partitionFields") or []) if str(f or "").strip()]
        parts_raw = payload.get("availablePartitions") or []
        parts: list[list[str]] = []
        for item in parts_raw:
            row = item.get("partitions") if isinstance(item, dict) else None
            if not isinstance(row, list):
                continue
            vals = [str(v or "").strip() for v in row]
            if len(vals) >= len(fields) and all(vals):
                parts.append(vals)
        if not fields or not parts:
            return [None]

        # Primary partition key is date-like for these datasets.
        latest_primary = max((row[0] for row in parts), key=_finra_partition_sort_key)
        latest_parts = [row for row in parts if row and row[0] == latest_primary]

        filters: list[dict[str, str]] = []
        seen: set[tuple[str, ...]] = set()
        for row in latest_parts:
            candidate = {fields[idx]: row[idx] for idx in range(min(len(fields), len(row)))}
            key = tuple(candidate.get(f, "") for f in fields)
            if key in seen:
                continue
            seen.add(key)
            filters.append(candidate)
        return filters or [None]
    except Exception:
        return [None]


def _fetch_finra_dataset(
    dataset_name: str,
    *,
    filters: dict[str, str] | None = None,
    max_pages_override: int | None = None,
) -> list[dict[str, Any]]:
    url = f"https://api.finra.org/data/group/otcMarket/name/{dataset_name}"
    page_size = int(os.getenv("FINRA_PAGE_SIZE", "1000") or "1000")
    # The FINRA OTC Market API hard-caps each response at 1000 rows regardless of
    # the requested `limit`. If page_size > 1000 the `len(batch) < page_size` break
    # below fires after the very first page and silently truncates the dataset to
    # 1000 rows (the bug that hid every symbol alphabetically past row ~1000, e.g.
    # NVDA). Clamp to the server cap so pagination walks the full dataset.
    page_size = max(100, min(page_size, 1000))
    if max_pages_override is not None:
        max_pages = max_pages_override
    else:
        max_pages = int(os.getenv("FINRA_MAX_PAGES", "200") or "200")
    max_pages = max(1, min(max_pages, 1000))

    rows: list[dict[str, Any]] = []
    for page_idx in range(max_pages):
        payload: dict[str, Any] = {
            "limit": page_size,
            "offset": page_idx * page_size,
        }
        if filters:
            payload["compareFilters"] = [
                {
                    "fieldName": str(k),
                    "compareType": "EQUAL",
                    "fieldValue": str(v),
                }
                for k, v in filters.items()
                if str(k).strip() and str(v).strip()
            ]
        resp = requests.post(url, headers=_FINRA_HEADERS, json=payload, timeout=_REQ_TIMEOUT)
        resp.raise_for_status()
        batch = _parse_finra_rows(resp)
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < page_size:
            break
    return rows


def _finra_rows_cap(source_id: str) -> int:
    per_source = {
        "finra_short_interest": "FINRA_MAX_ROWS_SHORT_INTEREST",
        "finra_daily_short_volume": "FINRA_MAX_ROWS_DAILY_SHORT_VOLUME",
        "finra_ats_transparency": "FINRA_MAX_ROWS_ATS_TRANSPARENCY",
    }
    key = per_source.get(source_id, "")
    raw = (os.getenv(key, "") or "").strip() if key else ""
    if not raw:
        raw = (os.getenv("FINRA_MAX_ROWS", "") or "").strip()
    if not raw:
        # Conservative defaults to keep writes bounded in production.
        if source_id == "finra_short_interest":
            # Full consolidated short-interest dataset for one settlement date is
            # ~22k symbols; 10k truncated mega-caps that sort late alphabetically.
            return 30000
        return 4000
    try:
        val = int(raw)
    except Exception:
        return 0
    return max(0, val)


def _apply_finra_rows_cap(rows: list[dict[str, Any]], *, source_id: str) -> list[dict[str, Any]]:
    cap = _finra_rows_cap(source_id)
    if cap <= 0 or len(rows) <= cap:
        return rows
    return rows[:cap]


def _cap_rows(rows: list[dict[str, Any]], *, env_key: str, default_cap: int) -> list[dict[str, Any]]:
    raw = (os.getenv(env_key, "") or "").strip()
    try:
        cap = int(raw) if raw else int(default_cap)
    except Exception:
        cap = int(default_cap)
    cap = max(0, cap)
    if cap <= 0 or len(rows) <= cap:
        return rows
    return rows[:cap]


def _collect_finra_short_interest_external(*, region: str) -> dict[str, Any]:
    require_table("finra_short_interest")
    # The full consolidated short-interest dataset for one settlement date is
    # ~22k symbols at FINRA's 1000-row/page cap → request enough pages explicitly
    # so mega-caps that sort late alphabetically (NVDA, etc.) are included,
    # independent of the global FINRA_MAX_PAGES env (which throttles daily/ATS).
    si_pages = int(os.getenv("FINRA_SHORT_INTEREST_MAX_PAGES", "40") or "40")
    partition_filters = _fetch_finra_partition_filters("consolidatedShortInterest")
    rows: list[dict[str, Any]] = []
    for flt in partition_filters:
        rows.extend(_fetch_finra_dataset("consolidatedShortInterest", filters=flt, max_pages_override=si_pages))
    if not rows:
        rows = _fetch_finra_dataset("consolidatedShortInterest", max_pages_override=si_pages)
    normalized: list[dict[str, Any]] = []
    max_settlement: str | None = None
    for row in rows:
        symbol = str(row.get("symbolCode") or "").upper().strip()
        settlement_date = _to_iso_date(row.get("settlementDate"))
        if not symbol or not settlement_date:
            continue
        max_settlement = settlement_date if not max_settlement or settlement_date > max_settlement else max_settlement
        normalized.append(
            {
                "row_id": uuid.uuid4().hex,
                "region": region,
                "settlement_date": settlement_date,
                "symbol": symbol,
                "current_short_interest": _to_float(row.get("currentShortPositionQuantity")),
                "previous_short_interest": _to_float(row.get("previousShortPositionQuantity")),
                "average_daily_volume": _to_float(row.get("averageDailyVolumeQuantity")),
                "days_to_cover": _to_float(row.get("daysToCoverQuantity")),
                "payload_json": dumps_json(row),
                "source_ref": "finra:consolidatedShortInterest",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
        )
    if max_settlement:
        normalized = [r for r in normalized if str(r.get("settlement_date")) == max_settlement]
    normalized = _dedupe_rows(normalized, ("region", "settlement_date", "symbol"))
    normalized = _apply_finra_rows_cap(normalized, source_id="finra_short_interest")
    inserted = _replace_rows_for_region(
        table_name="finra_short_interest",
        region=region,
        rows=normalized,
        insert_sql=f"""
            INSERT INTO finra_short_interest (
              row_id, region, settlement_date, symbol, current_short_interest,
              previous_short_interest, average_daily_volume, days_to_cover,
              payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, {ts_bind('settlement_date')}, :symbol, :current_short_interest,
              :previous_short_interest, :average_daily_volume, :days_to_cover,
              {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
            ON CONFLICT (region, settlement_date, symbol) DO UPDATE SET
              current_short_interest = EXCLUDED.current_short_interest,
              previous_short_interest = EXCLUDED.previous_short_interest,
              average_daily_volume = EXCLUDED.average_daily_volume,
              days_to_cover = EXCLUDED.days_to_cover,
              payload_json = EXCLUDED.payload_json,
              source_ref = EXCLUDED.source_ref,
              updated_at = EXCLUDED.updated_at
        """,
    )
    return {
        "source_id": "finra_short_interest",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_settlement or datetime.now(timezone.utc),
        "payload": {
            "dataset_name": "consolidatedShortInterest",
            "rows_ingested": inserted,
            "partition_filters": partition_filters,
        },
        "source_refs": [{"source": "finra", "url": "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"}],
        "error": None,
    }


def _collect_finra_daily_short_volume_external(*, region: str) -> dict[str, Any]:
    require_table("finra_daily_short_volume")
    partition_filters = _fetch_finra_partition_filters("regShoDaily")
    rows: list[dict[str, Any]] = []
    for flt in partition_filters:
        rows.extend(_fetch_finra_dataset("regShoDaily", filters=flt))
    if not rows:
        rows = _fetch_finra_dataset("regShoDaily")
    normalized: list[dict[str, Any]] = []
    max_date: str | None = None
    for row in rows:
        symbol = str(row.get("securitiesInformationProcessorSymbolIdentifier") or "").upper().strip()
        d = _to_iso_date(row.get("tradeReportDate"))
        if not symbol or not d:
            continue
        max_date = d if not max_date or d > max_date else max_date
        normalized.append(
            {
                "row_id": uuid.uuid4().hex,
                "region": region,
                "date": d,
                "symbol": symbol,
                "short_volume": _to_float(row.get("shortParQuantity")),
                "short_exempt_volume": _to_float(row.get("shortExemptParQuantity")),
                "total_volume": _to_float(row.get("totalParQuantity")),
                "market": str(row.get("marketCode") or "").strip() or None,
                "reporting_facility": str(row.get("reportingFacilityCode") or "").strip() or None,
                "payload_json": dumps_json(row),
                "source_ref": "finra:regShoDaily",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
        )
    if max_date:
        normalized = [r for r in normalized if str(r.get("date")) == max_date]
    normalized = _dedupe_rows(normalized, ("region", "date", "symbol", "market", "reporting_facility"))
    normalized = _apply_finra_rows_cap(normalized, source_id="finra_daily_short_volume")
    inserted = _replace_rows_for_region(
        table_name="finra_daily_short_volume",
        region=region,
        rows=normalized,
        insert_sql=f"""
            INSERT INTO finra_daily_short_volume (
              row_id, region, date, symbol, short_volume, short_exempt_volume,
              total_volume, market, reporting_facility, payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, {ts_bind('date')}, :symbol, :short_volume, :short_exempt_volume,
              :total_volume, :market, :reporting_facility, {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
            ON CONFLICT (region, date, symbol, COALESCE(market, ''), COALESCE(reporting_facility, '')) DO UPDATE SET
              short_volume = EXCLUDED.short_volume,
              short_exempt_volume = EXCLUDED.short_exempt_volume,
              total_volume = EXCLUDED.total_volume,
              payload_json = EXCLUDED.payload_json,
              source_ref = EXCLUDED.source_ref,
              updated_at = EXCLUDED.updated_at
        """,
    )
    return {
        "source_id": "finra_daily_short_volume",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {
            "dataset_name": "regShoDaily",
            "rows_ingested": inserted,
            "partition_filters": partition_filters,
        },
        "source_refs": [{"source": "finra", "url": "https://api.finra.org/data/group/otcMarket/name/regShoDaily"}],
        "error": None,
    }


def _collect_finra_ats_transparency_external(*, region: str) -> dict[str, Any]:
    require_table("finra_ats_transparency")
    partition_filters = _fetch_finra_partition_filters("weeklySummary")
    rows: list[dict[str, Any]] = []
    for flt in partition_filters:
        rows.extend(_fetch_finra_dataset("weeklySummary", filters=flt))
    if not rows:
        rows = _fetch_finra_dataset("weeklySummary")
    normalized: list[dict[str, Any]] = []
    max_date: str | None = None
    for row in rows:
        symbol = str(row.get("issueSymbolIdentifier") or "").upper().strip()
        d = _to_iso_date(row.get("weekStartDate")) or _to_iso_date(row.get("summaryStartDate"))
        if not symbol or not d:
            continue
        max_date = d if not max_date or d > max_date else max_date
        normalized.append(
            {
                "row_id": uuid.uuid4().hex,
                "region": region,
                "date": d,
                "symbol": symbol,
                "ats_volume": _to_float(row.get("totalWeeklyShareQuantity")),
                "total_volume": _to_float(row.get("totalWeeklyShareQuantity")),
                "mpid": str(row.get("MPID") or "").strip() or None,
                "summary_type": str(row.get("summaryTypeCode") or "").strip() or None,
                "payload_json": dumps_json(row),
                "source_ref": "finra:weeklySummary",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
        )
    if max_date:
        normalized = [r for r in normalized if str(r.get("date")) == max_date]
    normalized = _dedupe_rows(normalized, ("region", "date", "symbol", "mpid", "summary_type"))
    normalized = _apply_finra_rows_cap(normalized, source_id="finra_ats_transparency")
    inserted = _replace_rows_for_region(
        table_name="finra_ats_transparency",
        region=region,
        rows=normalized,
        insert_sql=f"""
            INSERT INTO finra_ats_transparency (
              row_id, region, date, symbol, ats_volume, total_volume, mpid, summary_type,
              payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, {ts_bind('date')}, :symbol, :ats_volume, :total_volume, :mpid, :summary_type,
              {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
            ON CONFLICT (region, date, symbol, COALESCE(mpid, ''), COALESCE(summary_type, '')) DO UPDATE SET
              ats_volume = EXCLUDED.ats_volume,
              total_volume = EXCLUDED.total_volume,
              payload_json = EXCLUDED.payload_json,
              source_ref = EXCLUDED.source_ref,
              updated_at = EXCLUDED.updated_at
        """,
    )
    return {
        "source_id": "finra_ats_transparency",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {
            "dataset_name": "weeklySummary",
            "rows_ingested": inserted,
            "partition_filters": partition_filters,
        },
        "source_refs": [{"source": "finra", "url": "https://api.finra.org/data/group/otcMarket/name/weeklySummary"}],
        "error": None,
    }


def _collect_sec_fails_to_deliver_external(*, region: str) -> dict[str, Any]:
    require_table("sec_fails_to_deliver")
    listing_url = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
    page = requests.get(listing_url, headers=_SEC_HEADERS, timeout=_REQ_TIMEOUT)
    page.raise_for_status()
    links = re.findall(r'href="(/files/data/fails-deliver-data/cnsfails[0-9]{6}[ab]\.zip)"', page.text, flags=re.IGNORECASE)
    if not links:
        return {
            "source_id": "sec_fails_to_deliver",
            "status": "error",
            "record_count": 0,
            "asof_ts": datetime.now(timezone.utc),
            "payload": {"reason": "no_ftd_links_found"},
            "source_refs": [{"source": "sec", "url": listing_url}],
            "error": "no_ftd_links_found",
        }
    latest_rel = sorted(set(links))[-1]
    zip_url = f"https://www.sec.gov{latest_rel}"
    zresp = requests.get(zip_url, headers=_SEC_HEADERS, timeout=_REQ_TIMEOUT)
    zresp.raise_for_status()

    normalized: list[dict[str, Any]] = []
    max_settle: str | None = None
    with zipfile.ZipFile(io.BytesIO(zresp.content)) as zf:
        names = zf.namelist()
        if not names:
            raise RuntimeError("empty_ftd_zip")
        source_file = names[0]
        raw = zf.read(source_file).decode("utf-8", errors="ignore")
        reader = csv.DictReader(io.StringIO(raw), delimiter="|")
        for row in reader:
            settlement_date = _to_iso_date(row.get("SETTLEMENT DATE"))
            if not settlement_date:
                continue
            symbol = str(row.get("SYMBOL") or "").upper().strip() or None
            cusip = str(row.get("CUSIP") or "").upper().strip() or None
            max_settle = settlement_date if not max_settle or settlement_date > max_settle else max_settle
            normalized.append(
                {
                    "row_id": uuid.uuid4().hex,
                    "region": region,
                    "settlement_date": settlement_date,
                    "cusip": cusip,
                    "symbol": symbol,
                    "quantity": _to_float(row.get("QUANTITY (FAILS)")),
                    "price": _to_float(row.get("PRICE")),
                    "description": str(row.get("DESCRIPTION") or "").strip() or None,
                    "source_file": source_file,
                    "payload_json": dumps_json(row),
                    "created_at": now_iso(),
                    "updated_at": now_iso(),
                }
            )
    if max_settle:
        normalized = [r for r in normalized if str(r.get("settlement_date")) == max_settle]
    # Keep write volume bounded for reliable scheduled refreshes.
    normalized.sort(
        key=lambda r: (
            -float(r.get("quantity") or 0.0),
            str(r.get("symbol") or ""),
            str(r.get("cusip") or ""),
        )
    )
    normalized = _cap_rows(normalized, env_key="SEC_FTD_MAX_ROWS", default_cap=15000)
    normalized = _dedupe_rows(normalized, ("region", "settlement_date", "cusip", "symbol"))
    # Scoped delete: only the settlement window being reinserted. Region-wide
    # delete would wipe the 17-year deep FTD backfill (23M+ rows, 2009+).
    min_settle = min((str(r["settlement_date"]) for r in normalized), default=None)
    inserted = _replace_rows_scoped(
        table_name="sec_fails_to_deliver",
        region=region,
        delete_where="settlement_date >= :min_settle",
        delete_params={"min_settle": min_settle or "9999-12-31"},
        rows=normalized,
        insert_sql=f"""
            INSERT INTO sec_fails_to_deliver (
              row_id, region, settlement_date, cusip, symbol, quantity, price,
              description, source_file, payload_json, created_at, updated_at
            ) VALUES (
              :row_id, :region, {ts_bind('settlement_date')}, :cusip, :symbol, :quantity, :price,
              :description, :source_file, {json_bind('payload_json')}, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
        """,
    )
    return {
        "source_id": "sec_fails_to_deliver",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_settle or datetime.now(timezone.utc),
        "payload": {"zip_url": zip_url, "rows_ingested": inserted},
        "source_refs": [{"source": "sec", "url": zip_url}],
        "error": None,
    }


def _collect_fred_external(*, region: str) -> dict[str, Any]:
    require_table("macro_fred_series")
    rows: list[dict[str, Any]] = []
    max_date: str | None = None
    now_utc = datetime.now(timezone.utc)
    history_years = int(os.getenv("FRED_HISTORY_YEARS", "12") or "12")
    history_years = max(1, min(history_years, 40))
    min_date = f"{now_utc.year - history_years}-01-01"
    for series_id in _FRED_SERIES:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
        resp = requests.get(url, timeout=_REQ_TIMEOUT)
        resp.raise_for_status()
        reader = csv.DictReader(io.StringIO(resp.text))
        for row in reader:
            d = _to_iso_date(row.get("observation_date"))
            val = _to_float(row.get(series_id))
            if not d or val is None or d < min_date:
                continue
            max_date = d if not max_date or d > max_date else max_date
            rows.append(
                {
                    "row_id": uuid.uuid4().hex,
                    "region": region,
                    "series_id": series_id,
                    "date": d,
                    "value": val,
                    "payload_json": dumps_json({"observation_date": d, "value": val}),
                    "source_ref": f"fred:{series_id}",
                    "created_at": now_iso(),
                    "updated_at": now_iso(),
                }
            )
    rows = _dedupe_rows(rows, ("region", "series_id", "date"))
    rows = _cap_rows(rows, env_key="FRED_MAX_ROWS", default_cap=20000)
    # Scoped delete: only the 5 collector-managed series inside the reload
    # window. Region-wide delete would wipe the deep eval backfills
    # (DGS curve to 1962, T10Y2Y/BAA10Y/... from factor_panel).
    series_list = ", ".join(f"'{s}'" for s in _FRED_SERIES)
    inserted = _replace_rows_scoped(
        table_name="macro_fred_series",
        region=region,
        delete_where=f"series_id IN ({series_list}) AND date >= :min_date",
        delete_params={"min_date": min_date},
        rows=rows,
        insert_sql=f"""
            INSERT INTO macro_fred_series (
              row_id, region, series_id, date, value, payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, :series_id, {ts_bind('date')}, :value, {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
        """,
    )
    return {
        "source_id": "fred_api",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {
            "series_count": len(_FRED_SERIES),
            "rows_ingested": inserted,
            "history_years": history_years,
        },
        "source_refs": [{"source": "fred", "url": "https://fred.stlouisfed.org/graph/fredgraph.csv"}],
        "error": None,
    }


def _collect_bls_external(*, region: str) -> dict[str, Any]:
    require_table("macro_bls_series")
    now = datetime.now(timezone.utc)
    start_year = now.year - 6
    rows: list[dict[str, Any]] = []
    max_date: str | None = None
    for series_id in _BLS_SERIES:
        url = f"https://api.bls.gov/publicAPI/v2/timeseries/data/{series_id}?startyear={start_year}&endyear={now.year}"
        resp = requests.get(url, timeout=_REQ_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        series = (((data or {}).get("Results") or {}).get("series") or [])
        for s in series:
            for point in s.get("data") or []:
                period = str(point.get("period") or "")
                if not period.startswith("M"):
                    continue
                value = _to_float(point.get("value"))
                if value is None:
                    continue
                d = _to_iso_date(f"{point.get('year')}-{period[1:3]}-01")
                if not d:
                    continue
                max_date = d if not max_date or d > max_date else max_date
                rows.append(
                    {
                        "row_id": uuid.uuid4().hex,
                        "region": region,
                        "series_id": series_id,
                        "date": d,
                        "value": value,
                        "payload_json": dumps_json(point),
                        "source_ref": f"bls:{series_id}",
                        "created_at": now_iso(),
                        "updated_at": now_iso(),
                    }
                )
    rows = _dedupe_rows(rows, ("region", "series_id", "date"))
    inserted = _replace_rows_for_region(
        table_name="macro_bls_series",
        region=region,
        rows=rows,
        insert_sql=f"""
            INSERT INTO macro_bls_series (
              row_id, region, series_id, date, value, payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, :series_id, {ts_bind('date')}, :value, {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
        """,
    )
    return {
        "source_id": "bls_api",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {"series_count": len(_BLS_SERIES), "rows_ingested": inserted},
        "source_refs": [{"source": "bls", "url": "https://api.bls.gov/publicAPI/v2/timeseries/data"}],
        "error": None,
    }


def _collect_bea_external(*, region: str) -> dict[str, Any]:
    require_table("macro_bea_series")
    user_id = (os.getenv("BEA_API_KEY") or os.getenv("BEA_USER_ID") or "").strip()
    if not user_id:
        return {
            "source_id": "bea_api",
            "status": "no_internal_data",
            "record_count": 0,
            "asof_ts": datetime.now(timezone.utc),
            "payload": {"reason": "bea_api_key_missing"},
            "source_refs": [{"source": "bea", "url": "https://apps.bea.gov/api/data/"}],
            "error": None,
        }
    url = (
        "https://apps.bea.gov/api/data/"
        f"?UserID={user_id}&method=GetData&datasetname=NIPA&TableName=T10105&LineNumber=1&Frequency=Q&Year=X&ResultFormat=JSON"
    )
    resp = requests.get(url, timeout=_REQ_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()
    data_rows = ((((payload or {}).get("BEAAPI") or {}).get("Results") or {}).get("Data") or [])
    rows: list[dict[str, Any]] = []
    max_date: str | None = None
    for r in data_rows:
        d = _to_iso_date(r.get("TimePeriod"))
        v = _to_float(r.get("DataValue"))
        if not d or v is None:
            continue
        max_date = d if not max_date or d > max_date else max_date
        rows.append(
            {
                "row_id": uuid.uuid4().hex,
                "region": region,
                "series_id": "NIPA_T10105_LINE1",
                "date": d,
                "value": v,
                "payload_json": dumps_json(r),
                "source_ref": "bea:NIPA_T10105_LINE1",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
        )
    rows = _dedupe_rows(rows, ("region", "series_id", "date"))
    inserted = _replace_rows_for_region(
        table_name="macro_bea_series",
        region=region,
        rows=rows,
        insert_sql=f"""
            INSERT INTO macro_bea_series (
              row_id, region, series_id, date, value, payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, :series_id, {ts_bind('date')}, :value, {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
        """,
    )
    return {
        "source_id": "bea_api",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {"series_id": "NIPA_T10105_LINE1", "rows_ingested": inserted},
        "source_refs": [{"source": "bea", "url": "https://apps.bea.gov/api/data/"}],
        "error": None,
    }


def _collect_treasury_external(*, region: str) -> dict[str, Any]:
    require_table("macro_treasury_series")
    url = (
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/rates_of_exchange"
        "?sort=-record_date&page%5Bsize%5D=5000"
    )
    resp = requests.get(url, timeout=_REQ_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()
    data_rows = (payload or {}).get("data") or []
    rows: list[dict[str, Any]] = []
    max_date: str | None = None
    for r in data_rows:
        d = _to_iso_date(r.get("record_date"))
        v = _to_float(r.get("exchange_rate"))
        sid = str(r.get("country_currency_desc") or "").strip()
        if not d or v is None or not sid:
            continue
        max_date = d if not max_date or d > max_date else max_date
        rows.append(
            {
                "row_id": uuid.uuid4().hex,
                "region": region,
                "series_id": sid,
                "date": d,
                "value": v,
                "payload_json": dumps_json(r),
                "source_ref": "treasury:fiscaldata_rates_of_exchange",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
        )
    rows = _dedupe_rows(rows, ("region", "series_id", "date"))
    inserted = _replace_rows_for_region(
        table_name="macro_treasury_series",
        region=region,
        rows=rows,
        insert_sql=f"""
            INSERT INTO macro_treasury_series (
              row_id, region, series_id, date, value, payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, :series_id, {ts_bind('date')}, :value, {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
        """,
    )
    return {
        "source_id": "treasury_fiscaldata_api",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {"dataset": "rates_of_exchange", "rows_ingested": inserted},
        "source_refs": [{"source": "treasury", "url": url}],
        "error": None,
    }


def _collect_cftc_external(*, region: str) -> dict[str, Any]:
    require_table("macro_cftc_cot")
    url = "https://www.cftc.gov/dea/newcot/FinFutWk.txt"
    resp = requests.get(url, timeout=_REQ_TIMEOUT)
    resp.raise_for_status()
    reader = csv.reader(io.StringIO(resp.text))
    rows: list[dict[str, Any]] = []
    max_date: str | None = None
    for row in reader:
        if len(row) < 9:
            continue
        market_name = str(row[0] or "").strip()
        report_date = _to_iso_date(row[2])
        if not market_name or not report_date:
            continue
        open_interest = _to_float(row[7]) or _to_float(row[8])
        market_code = str(row[3] or "").strip() or None
        max_date = report_date if not max_date or report_date > max_date else max_date
        rows.append(
            {
                "row_id": uuid.uuid4().hex,
                "region": region,
                "market_code": market_code,
                "market_name": market_name,
                "report_date": report_date,
                "open_interest": open_interest,
                "payload_json": dumps_json({"row": row}),
                "source_ref": "cftc:FinFutWk",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
        )
    rows = _dedupe_rows(rows, ("region", "report_date", "market_name", "market_code"))
    inserted = _replace_rows_for_region(
        table_name="macro_cftc_cot",
        region=region,
        rows=rows,
        insert_sql=f"""
            INSERT INTO macro_cftc_cot (
              row_id, region, market_code, market_name, report_date, open_interest,
              payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, :market_code, :market_name, {ts_bind('report_date')}, :open_interest,
              {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
        """,
    )
    return {
        "source_id": "cftc_cot",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {"dataset": "FinFutWk", "rows_ingested": inserted},
        "source_refs": [{"source": "cftc", "url": url}],
        "error": None,
    }


def _collect_fed_h15_external(*, region: str) -> dict[str, Any]:
    require_table("macro_fed_h15")
    url = (
        "https://www.federalreserve.gov/datadownload/Output.aspx"
        "?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78&lastobs=4000"
        "&from=01/01/2018&to=12/31/2099&filetype=csv&label=include&layout=seriescolumn&type=package"
    )
    resp = requests.get(url, timeout=_REQ_TIMEOUT)
    resp.raise_for_status()
    lines = resp.text.splitlines()
    header_line = next((ln for ln in lines if ln.startswith('"Time Period"')), None)
    if not header_line:
        raise RuntimeError("fed_h15_header_missing")
    start_idx = lines.index(header_line)
    reader = csv.reader(io.StringIO("\n".join(lines[start_idx:])))
    header = next(reader, [])
    series_ids = [str(c or "").strip().strip('"') for c in header[1:]]
    rows: list[dict[str, Any]] = []
    max_date: str | None = None
    for rec in reader:
        if not rec:
            continue
        d = _to_iso_date(rec[0])
        if not d:
            continue
        max_date = d if not max_date or d > max_date else max_date
        for idx, sid in enumerate(series_ids, start=1):
            if idx >= len(rec) or not sid:
                continue
            v = _to_float(rec[idx])
            if v is None:
                continue
            rows.append(
                {
                    "row_id": uuid.uuid4().hex,
                    "region": region,
                    "series_id": sid,
                    "date": d,
                    "value": v,
                    "payload_json": dumps_json({"time_period": d, "series_id": sid, "value": v}),
                    "source_ref": "federalreserve:H15",
                    "created_at": now_iso(),
                    "updated_at": now_iso(),
                }
            )
    rows = _dedupe_rows(rows, ("region", "series_id", "date"))
    inserted = _replace_rows_for_region(
        table_name="macro_fed_h15",
        region=region,
        rows=rows,
        insert_sql=f"""
            INSERT INTO macro_fed_h15 (
              row_id, region, series_id, date, value, payload_json, source_ref, created_at, updated_at
            ) VALUES (
              :row_id, :region, :series_id, {ts_bind('date')}, :value, {json_bind('payload_json')}, :source_ref, {ts_bind('created_at')}, {ts_bind('updated_at')}
            )
        """,
    )
    return {
        "source_id": "fed_h15",
        "status": "ok_external" if inserted > 0 else "no_internal_data",
        "record_count": inserted,
        "asof_ts": max_date or datetime.now(timezone.utc),
        "payload": {"series_count": len(series_ids), "rows_ingested": inserted},
        "source_refs": [{"source": "federalreserve", "url": url}],
        "error": None,
    }


def _collect_external_source(source_id: str, *, region: str) -> dict[str, Any]:
    if source_id == "finra_short_interest":
        return _collect_finra_short_interest_external(region=region)
    if source_id == "finra_daily_short_volume":
        return _collect_finra_daily_short_volume_external(region=region)
    if source_id == "finra_ats_transparency":
        return _collect_finra_ats_transparency_external(region=region)
    if source_id == "sec_fails_to_deliver":
        return _collect_sec_fails_to_deliver_external(region=region)
    if source_id == "fred_api":
        return _collect_fred_external(region=region)
    if source_id == "bls_api":
        return _collect_bls_external(region=region)
    if source_id == "bea_api":
        return _collect_bea_external(region=region)
    if source_id == "treasury_fiscaldata_api":
        return _collect_treasury_external(region=region)
    if source_id == "cftc_cot":
        return _collect_cftc_external(region=region)
    if source_id == "fed_h15":
        return _collect_fed_h15_external(region=region)
    return {
        "source_id": source_id,
        "status": "no_internal_data",
        "record_count": 0,
        "asof_ts": datetime.now(timezone.utc),
        "payload": {"reason": "external_collector_not_defined"},
        "source_refs": [],
        "error": None,
    }


def _collect_source(source_id: str, *, region: str, allow_external: bool) -> dict[str, Any]:
    if source_id == "sec_ticker_map":
        return _collect_sec_ticker_map(region=region, allow_external=allow_external)
    if source_id == "nasdaq_symbol_directory":
        return _collect_nasdaq_symbol_directory(region=region, allow_external=allow_external)
    existing = _generic_table_collector(source_id=source_id, region=region)
    if allow_external:
        external = _collect_external_source(source_id, region=region)
        if str(external.get("status") or "").startswith("ok_"):
            refreshed = _generic_table_collector(source_id=source_id, region=region)
            if str(refreshed.get("status") or "") == "ok_internal":
                # Preserve external provenance while returning deterministic internal snapshot summary.
                refs = list(refreshed.get("source_refs") or [])
                refs.extend(external.get("source_refs") or [])
                refreshed["source_refs"] = refs
                ext_payload = external.get("payload") if isinstance(external.get("payload"), dict) else {}
                int_payload = refreshed.get("payload") if isinstance(refreshed.get("payload"), dict) else {}
                refreshed["payload"] = {**int_payload, "external_fetch": ext_payload}
                return refreshed
            return external

        # Keep serving internal snapshot if available, but include external failure metadata.
        if str(existing.get("status") or "") == "ok_internal":
            refs = list(existing.get("source_refs") or [])
            refs.extend(external.get("source_refs") or [])
            existing["source_refs"] = refs
            ext_payload = external.get("payload") if isinstance(external.get("payload"), dict) else {}
            int_payload = existing.get("payload") if isinstance(existing.get("payload"), dict) else {}
            existing["payload"] = {**int_payload, "external_fetch": ext_payload, "external_status": external.get("status")}
            return existing
        return external

    return existing


def _upsert_snapshot(
    *,
    source_id: str,
    region: str,
    asof_ts: Any,
    status: str,
    record_count: int,
    payload: dict[str, Any] | None,
    source_refs: list[dict[str, Any]] | None,
    error: str | None,
    freshness_score: float,
) -> dict[str, Any]:
    require_table("external_source_snapshots")
    snapshot_id = uuid.uuid4().hex
    asof_iso = (_parse_dt(asof_ts) or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    now = now_iso()

    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO external_source_snapshots (
                  snapshot_id, source_id, region, asof_ts,
                  status, record_count, freshness_score,
                  payload_json, source_refs_json, error,
                  created_at, updated_at
                ) VALUES (
                  :snapshot_id, :source_id, :region, {ts_bind('asof_ts')},
                  :status, :record_count, :freshness_score,
                  {json_bind('payload_json')}, {json_bind('source_refs_json')}, :error,
                  {ts_bind('created_at')}, {ts_bind('updated_at')}
                )
                ON CONFLICT (source_id, region, asof_ts) DO UPDATE SET
                  status = EXCLUDED.status,
                  record_count = EXCLUDED.record_count,
                  freshness_score = EXCLUDED.freshness_score,
                  payload_json = EXCLUDED.payload_json,
                  source_refs_json = EXCLUDED.source_refs_json,
                  error = EXCLUDED.error,
                  updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "snapshot_id": snapshot_id,
                "source_id": source_id,
                "region": region,
                "asof_ts": asof_iso,
                "status": status,
                "record_count": int(record_count or 0),
                "freshness_score": float(freshness_score),
                "payload_json": dumps_json(payload or {}),
                "source_refs_json": dumps_json(source_refs or []),
                "error": (str(error)[:1000] if error else None),
                "created_at": now,
                "updated_at": now,
            },
        )
        row = conn.execute(
            text(
                """
                SELECT *
                FROM external_source_snapshots
                WHERE source_id=:source_id
                  AND region=:region
                  AND asof_ts="""
                + (":asof_ts" if get_engine().dialect.name == "sqlite" else "CAST(:asof_ts AS timestamptz)")
                + " LIMIT 1"
            ),
            {
                "source_id": source_id,
                "region": region,
                "asof_ts": asof_iso,
            },
        ).mappings().first()

    out = dict(row) if row else {
        "source_id": source_id,
        "region": region,
        "asof_ts": asof_iso,
        "status": status,
        "record_count": int(record_count or 0),
        "freshness_score": freshness_score,
    }
    out["payload_json"] = loads_json(out.get("payload_json"), default={})
    out["source_refs_json"] = loads_json(out.get("source_refs_json"), default=[])
    return out


def list_latest_phase1_snapshots(*, region: str | None = None) -> list[dict[str, Any]]:
    if not has_table("external_source_snapshots"):
        return []
    reg = normalize_region(region)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT *
                FROM external_source_snapshots
                WHERE region=:region
                ORDER BY source_id, updated_at DESC, created_at DESC, asof_ts DESC
                """
            ),
            {"region": reg},
        ).mappings().all()
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        source_id = str(row.get("source_id") or "")
        if not source_id or source_id in latest:
            continue
        rec = dict(row)
        rec["payload_json"] = loads_json(rec.get("payload_json"), default={})
        rec["source_refs_json"] = loads_json(rec.get("source_refs_json"), default=[])
        latest[source_id] = rec
    return [latest[s] for s in PHASE1_SOURCE_IDS if s in latest]


def run_phase1_sources_refresh(
    *,
    region: str | None = None,
    source_ids: list[str] | None = None,
    allow_external: bool = False,
    strict: bool = False,
) -> dict[str, Any]:
    require_table("external_source_snapshots")
    reg = normalize_region(region)
    requested = source_ids if isinstance(source_ids, list) and source_ids else list(PHASE1_SOURCE_IDS)
    selected = [str(s).strip() for s in requested if str(s).strip() in PHASE1_SOURCE_IDS]
    if not selected:
        selected = list(PHASE1_SOURCE_IDS)

    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    missing: list[str] = []
    for source_id in selected:
        try:
            data = _collect_source(source_id, region=reg, allow_external=bool(allow_external))
        except Exception as exc:  # noqa: BLE001
            data = {
                "source_id": source_id,
                "status": "error",
                "record_count": 0,
                "asof_ts": datetime.now(timezone.utc),
                "payload": {},
                "source_refs": [],
                "error": str(exc)[:1000],
            }
        status = str(data.get("status") or "unknown")
        if status == "error":
            errors.append({"source_id": source_id, "error": data.get("error")})
        if status in {"no_internal_data", "missing"}:
            missing.append(source_id)
        snap = _upsert_snapshot(
            source_id=source_id,
            region=reg,
            asof_ts=data.get("asof_ts"),
            status=status,
            record_count=int(data.get("record_count") or 0),
            payload=data.get("payload") if isinstance(data.get("payload"), dict) else {},
            source_refs=data.get("source_refs") if isinstance(data.get("source_refs"), list) else [],
            error=data.get("error"),
            freshness_score=_freshness_score(data.get("asof_ts")),
        )
        results.append(snap)

    blocked = bool(errors) or (bool(strict) and bool(missing))
    return {
        "ok": not blocked,
        "region": reg,
        "strict": bool(strict),
        "allow_external": bool(allow_external),
        "sources_requested": selected,
        "sources_processed": len(results),
        "missing_sources": missing,
        "errors": errors,
        "snapshots": results,
    }
