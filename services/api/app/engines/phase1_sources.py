from __future__ import annotations

import csv
import io
import uuid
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
    "User-Agent": "invest-copilot/1.0 (research-factory; contact=goutam.ullas.2023@gmail.com)",
}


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

    resp = requests.get("https://www.sec.gov/files/company_tickers.json", headers=_SEC_HEADERS, timeout=30)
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
    resp = requests.get(url, timeout=30)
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
        "finra_short_interest": ["symbol", "settlement_date", "short_interest"],
        "finra_daily_short_volume": ["symbol", "date", "short_volume", "total_volume"],
        "finra_ats_transparency": ["symbol", "date", "ats_volume", "total_volume"],
        "sec_fails_to_deliver": ["symbol", "settlement_date", "quantity"],
        "fred_api": ["series_id", "date", "value"],
        "bls_api": ["series_id", "date", "value"],
        "bea_api": ["series_code", "date", "value"],
        "treasury_fiscaldata_api": ["series_id", "record_date", "value"],
        "cftc_cot": ["market_code", "report_date", "open_interest"],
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


def _collect_source(source_id: str, *, region: str, allow_external: bool) -> dict[str, Any]:
    if source_id == "sec_ticker_map":
        return _collect_sec_ticker_map(region=region, allow_external=allow_external)
    if source_id == "nasdaq_symbol_directory":
        return _collect_nasdaq_symbol_directory(region=region, allow_external=allow_external)
    return _generic_table_collector(source_id=source_id, region=region)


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
                ORDER BY source_id, asof_ts DESC, updated_at DESC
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
