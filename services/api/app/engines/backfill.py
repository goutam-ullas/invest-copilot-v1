from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..data import market_data
from ..db import get_engine
from ..integrations import object_store
from ..migrations import has_table, require_table


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_sqlite() -> bool:
    return get_engine().dialect.name == "sqlite"


def _json_type() -> str:
    return "TEXT" if _is_sqlite() else "JSONB"


def _ts_type() -> str:
    return "TEXT" if _is_sqlite() else "TIMESTAMPTZ"


def _now_expr() -> str:
    return "CURRENT_TIMESTAMP" if _is_sqlite() else "now()"


def _table_has_column(table: str, column: str) -> bool:
    engine = get_engine()
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            rows = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
            return any(str(r.get("name") or "").lower() == column.lower() for r in rows)
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:t
                  AND column_name=:c
                LIMIT 1
                """
            ),
            {"t": table, "c": column},
        ).first()
    return bool(row)


def _json_load(v: Any, default: Any) -> Any:
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return default
        try:
            return json.loads(s)
        except Exception:
            return default
    return default


def _json_dump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=True, default=str)


def _safe_store_key_part(raw: str | None, fallback: str = "na") -> str:
    s = (raw or "").strip().lower()
    s = re.sub(r"[^a-z0-9._-]+", "_", s)
    s = s.strip("._-")
    return s or fallback


def _ensure_tables() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS ops_baseline_snapshots (
                  baseline_id TEXT PRIMARY KEY,
                  user_id TEXT NOT NULL,
                  region TEXT NOT NULL,
                  notes TEXT NULL,
                  summary_json {_json_type()} NULL,
                  tunables_json {_json_type()} NULL,
                  created_at {_ts_type()} NOT NULL DEFAULT {_now_expr()}
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS idx_ops_baseline_snapshots_scope_time
                ON ops_baseline_snapshots (user_id, region, created_at DESC)
                """
            )
        )
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS doc_object_store_backfill_runs (
                  run_ts {_ts_type()} PRIMARY KEY,
                  status TEXT NOT NULL,
                  processed INTEGER NOT NULL DEFAULT 0,
                  uploaded INTEGER NOT NULL DEFAULT 0,
                  skipped INTEGER NOT NULL DEFAULT 0,
                  failed INTEGER NOT NULL DEFAULT 0,
                  error TEXT NULL,
                  breakdown_json {_json_type()} NULL,
                  started_at {_ts_type()} NULL,
                  completed_at {_ts_type()} NULL,
                  updated_at {_ts_type()} NOT NULL DEFAULT {_now_expr()}
                )
                """
            )
        )
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS analyst_packets_backfill_runs (
                  run_ts {_ts_type()} PRIMARY KEY,
                  status TEXT NOT NULL,
                  processed INTEGER NOT NULL DEFAULT 0,
                  upserted INTEGER NOT NULL DEFAULT 0,
                  skipped INTEGER NOT NULL DEFAULT 0,
                  failed INTEGER NOT NULL DEFAULT 0,
                  filter_user_id TEXT NULL,
                  filter_region TEXT NULL,
                  error TEXT NULL,
                  breakdown_json {_json_type()} NULL,
                  started_at {_ts_type()} NULL,
                  completed_at {_ts_type()} NULL,
                  updated_at {_ts_type()} NOT NULL DEFAULT {_now_expr()}
                )
                """
            )
        )
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS market_data_price_sync_runs (
                  run_ts {_ts_type()} PRIMARY KEY,
                  status TEXT NOT NULL,
                  region TEXT NOT NULL,
                  lookback_days INTEGER NOT NULL DEFAULT 400,
                  symbols_total INTEGER NOT NULL DEFAULT 0,
                  processed INTEGER NOT NULL DEFAULT 0,
                  synced INTEGER NOT NULL DEFAULT 0,
                  cached INTEGER NOT NULL DEFAULT 0,
                  failed INTEGER NOT NULL DEFAULT 0,
                  limit_symbols INTEGER NULL,
                  batch_size INTEGER NOT NULL DEFAULT 100,
                  force_refresh BOOLEAN NOT NULL DEFAULT FALSE,
                  last_symbol TEXT NULL,
                  error TEXT NULL,
                  breakdown_json {_json_type()} NULL,
                  started_at {_ts_type()} NULL,
                  completed_at {_ts_type()} NULL,
                  updated_at {_ts_type()} NOT NULL DEFAULT {_now_expr()}
                )
                """
            )
        )


def capture_ops_baseline(
    *,
    user_id: str,
    region: str | None,
    summary: dict[str, Any],
    tunables: dict[str, Any] | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    _ensure_tables()
    uid = normalize_user_id(user_id)
    reg = (region or "us").strip().lower() or "us"
    baseline_id = str(uuid.uuid4())
    now_iso = _now_iso()
    with get_engine().begin() as conn:
        if _is_sqlite():
            conn.execute(
                text(
                    """
                    INSERT INTO ops_baseline_snapshots (
                      baseline_id, user_id, region, notes, summary_json, tunables_json, created_at
                    ) VALUES (
                      :baseline_id, :user_id, :region, :notes, :summary_json, :tunables_json, :created_at
                    )
                    """
                ),
                {
                    "baseline_id": baseline_id,
                    "user_id": uid,
                    "region": reg,
                    "notes": notes,
                    "summary_json": _json_dump(summary),
                    "tunables_json": _json_dump(tunables or {}),
                    "created_at": now_iso,
                },
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO ops_baseline_snapshots (
                      baseline_id, user_id, region, notes, summary_json, tunables_json, created_at
                    ) VALUES (
                      :baseline_id, :user_id, :region, :notes,
                      CAST(:summary_json AS jsonb),
                      CAST(:tunables_json AS jsonb),
                      now()
                    )
                    """
                ),
                {
                    "baseline_id": baseline_id,
                    "user_id": uid,
                    "region": reg,
                    "notes": notes,
                    "summary_json": _json_dump(summary),
                    "tunables_json": _json_dump(tunables or {}),
                },
            )
    row = get_latest_ops_baseline(user_id=uid, region=reg)
    return row or {
        "baseline_id": baseline_id,
        "user_id": uid,
        "region": reg,
        "notes": notes,
        "summary_json": summary,
        "tunables_json": tunables or {},
        "created_at": now_iso,
    }


def get_latest_ops_baseline(*, user_id: str, region: str | None) -> dict[str, Any] | None:
    _ensure_tables()
    uid = normalize_user_id(user_id)
    reg = (region or "us").strip().lower() or "us"
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM ops_baseline_snapshots
                WHERE user_id = :uid
                  AND region = :region
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"uid": uid, "region": reg},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["summary_json"] = _json_load(out.get("summary_json"), {})
    out["tunables_json"] = _json_load(out.get("tunables_json"), {})
    return out


def _discovery_region_filter_sql(region: str | None) -> str:
    has_country = _table_has_column("screen_universe", "country")
    r = (region or "us").strip().lower()
    if r == "india":
        if has_country:
            return "AND (UPPER(COALESCE(country, '')) = 'INDIA' OR UPPER(symbol) LIKE '%.NS')"
        return "AND UPPER(symbol) LIKE '%.NS'"
    if has_country:
        return (
            "AND (UPPER(COALESCE(country, '')) = 'UNITED STATES' "
            "OR ((country IS NULL OR country = '') AND UPPER(symbol) NOT LIKE '%.NS'))"
        )
    return "AND UPPER(symbol) NOT LIKE '%.NS'"


def compute_doc_ingestion_status(*, region: str | None, top_n: int | None = None, sample_missing: int = 25) -> dict[str, Any]:
    require_table("screen_universe")
    require_table("company_docs")
    require_table("company_facts")
    reg = (region or "us").strip().lower() or "us"
    rf = _discovery_region_filter_sql(reg)
    lim = int(top_n or 0)
    lim_clause = "LIMIT :lim" if lim > 0 else ""
    params: dict[str, Any] = {"sample_lim": max(1, int(sample_missing))}

    with get_engine().connect() as conn:
        latest = conn.execute(
            text(
                f"""
                SELECT MAX(run_ts) AS run_ts
                FROM screen_universe
                WHERE symbol IS NOT NULL AND symbol <> ''
                {rf}
                """
            )
        ).mappings().first()
        run_ts = latest.get("run_ts") if latest else None
        if not run_ts:
            return {
                "region": reg,
                "discovery_run_ts": None,
                "symbols_total": 0,
                "symbols_with_docs": 0,
                "symbols_with_facts": 0,
                "symbols_with_any_data": 0,
                "symbols_missing_all_data": 0,
                "coverage_any_pct": 0.0,
                "sample_missing_symbols": [],
            }
        params["rt"] = run_ts
        if lim > 0:
            params["lim"] = lim

        counts = conn.execute(
            text(
                f"""
                WITH base AS (
                  SELECT DISTINCT UPPER(symbol) AS symbol
                  FROM screen_universe
                  WHERE run_ts = :rt
                    AND symbol IS NOT NULL
                    AND symbol <> ''
                    {rf}
                  ORDER BY UPPER(symbol)
                  {lim_clause}
                )
                SELECT
                  (SELECT COUNT(*) FROM base) AS symbols_total,
                  (SELECT COUNT(*) FROM base b WHERE EXISTS (
                     SELECT 1 FROM company_docs d WHERE UPPER(d.symbol) = b.symbol
                  )) AS symbols_with_docs,
                  (SELECT COUNT(*) FROM base b WHERE EXISTS (
                     SELECT 1 FROM company_facts f WHERE UPPER(f.symbol) = b.symbol
                  )) AS symbols_with_facts,
                  (SELECT COUNT(*) FROM base b WHERE EXISTS (
                     SELECT 1 FROM company_docs d WHERE UPPER(d.symbol) = b.symbol
                  ) OR EXISTS (
                     SELECT 1 FROM company_facts f WHERE UPPER(f.symbol) = b.symbol
                  )) AS symbols_with_any_data
                """
            ),
            params,
        ).mappings().first()

        missing_rows = conn.execute(
            text(
                f"""
                WITH base AS (
                  SELECT DISTINCT UPPER(symbol) AS symbol
                  FROM screen_universe
                  WHERE run_ts = :rt
                    AND symbol IS NOT NULL
                    AND symbol <> ''
                    {rf}
                  ORDER BY UPPER(symbol)
                  {lim_clause}
                )
                SELECT b.symbol
                FROM base b
                WHERE NOT EXISTS (
                  SELECT 1 FROM company_docs d WHERE UPPER(d.symbol) = b.symbol
                )
                  AND NOT EXISTS (
                  SELECT 1 FROM company_facts f WHERE UPPER(f.symbol) = b.symbol
                )
                ORDER BY b.symbol
                LIMIT :sample_lim
                """
            ),
            params,
        ).all()

    total = int((counts or {}).get("symbols_total") or 0)
    with_any = int((counts or {}).get("symbols_with_any_data") or 0)
    missing_all = max(0, total - with_any)
    pct = round((100.0 * with_any / total), 2) if total > 0 else 0.0
    return {
        "region": reg,
        "discovery_run_ts": run_ts,
        "symbols_total": total,
        "symbols_with_docs": int((counts or {}).get("symbols_with_docs") or 0),
        "symbols_with_facts": int((counts or {}).get("symbols_with_facts") or 0),
        "symbols_with_any_data": with_any,
        "symbols_missing_all_data": missing_all,
        "coverage_any_pct": pct,
        "sample_missing_symbols": [str(r[0]).upper() for r in missing_rows if r and r[0]],
    }


def _doc_backfill_key(
    *,
    symbol: str,
    doc_type: str | None,
    doc_hash: str | None,
    date_str: str,
) -> str:
    prefix = _safe_store_key_part(os.getenv("DOCLOADER_OBJECT_STORE_PREFIX", "docloader"), fallback="docloader")
    sym = _safe_store_key_part(symbol, fallback="symbol")
    form = _safe_store_key_part(doc_type, fallback="doc")
    h = _safe_store_key_part(doc_hash, fallback="hash")
    return f"{prefix}/legacy/{date_str}/{sym}/{form}/{h}/text.txt.gz"


def _start_doc_object_store_backfill_run(run_ts: str) -> None:
    _ensure_tables()
    with get_engine().begin() as conn:
        if _is_sqlite():
            conn.execute(
                text(
                    """
                    INSERT INTO doc_object_store_backfill_runs (
                      run_ts, status, processed, uploaded, skipped, failed, error, breakdown_json, started_at, updated_at
                    ) VALUES (
                      :run_ts, 'running', 0, 0, 0, 0, NULL, :breakdown_json, :started_at, :updated_at
                    )
                    """
                ),
                {
                    "run_ts": run_ts,
                    "breakdown_json": _json_dump({}),
                    "started_at": run_ts,
                    "updated_at": run_ts,
                },
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO doc_object_store_backfill_runs (
                      run_ts, status, processed, uploaded, skipped, failed, error, breakdown_json, started_at, updated_at
                    ) VALUES (
                      CAST(:run_ts AS timestamptz), 'running', 0, 0, 0, 0, NULL, CAST(:breakdown_json AS jsonb), now(), now()
                    )
                    """
                ),
                {"run_ts": run_ts, "breakdown_json": _json_dump({})},
            )


def _update_doc_object_store_backfill_run(
    *,
    run_ts: str,
    status: str,
    processed: int,
    uploaded: int,
    skipped: int,
    failed: int,
    error: str | None,
    breakdown: dict[str, Any],
) -> None:
    with get_engine().begin() as conn:
        if _is_sqlite():
            conn.execute(
                text(
                    """
                    UPDATE doc_object_store_backfill_runs
                    SET status = :status,
                        processed = :processed,
                        uploaded = :uploaded,
                        skipped = :skipped,
                        failed = :failed,
                        error = :error,
                        breakdown_json = :breakdown_json,
                        completed_at = CASE WHEN :done = 1 THEN :completed_at ELSE completed_at END,
                        updated_at = :updated_at
                    WHERE run_ts = :run_ts
                    """
                ),
                {
                    "run_ts": run_ts,
                    "status": status,
                    "processed": int(processed),
                    "uploaded": int(uploaded),
                    "skipped": int(skipped),
                    "failed": int(failed),
                    "error": (error or None),
                    "breakdown_json": _json_dump(breakdown or {}),
                    "done": 1 if status in {"complete", "failed"} else 0,
                    "completed_at": _now_iso(),
                    "updated_at": _now_iso(),
                },
            )
        else:
            conn.execute(
                text(
                    """
                    UPDATE doc_object_store_backfill_runs
                    SET status = :status,
                        processed = :processed,
                        uploaded = :uploaded,
                        skipped = :skipped,
                        failed = :failed,
                        error = :error,
                        breakdown_json = CAST(:breakdown_json AS jsonb),
                        completed_at = CASE WHEN :done THEN now() ELSE completed_at END,
                        updated_at = now()
                    WHERE run_ts = CAST(:run_ts AS timestamptz)
                    """
                ),
                {
                    "run_ts": run_ts,
                    "status": status,
                    "processed": int(processed),
                    "uploaded": int(uploaded),
                    "skipped": int(skipped),
                    "failed": int(failed),
                    "error": (error or None),
                    "breakdown_json": _json_dump(breakdown or {}),
                    "done": status in {"complete", "failed"},
                },
            )


def get_doc_object_store_backfill_latest_meta() -> dict[str, Any] | None:
    _ensure_tables()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM doc_object_store_backfill_runs
                ORDER BY run_ts DESC
                LIMIT 1
                """
            )
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["breakdown_json"] = _json_load(out.get("breakdown_json"), {})
    return out


def run_doc_object_store_backfill(
    *,
    limit: int | None = None,
    batch_size: int = 200,
    trim_db_content: bool | None = None,
) -> dict[str, Any]:
    require_table("company_docs")
    if not object_store.object_store_enabled():
        raise RuntimeError("object_store_not_enabled")
    run_ts = _now_iso()
    _start_doc_object_store_backfill_run(run_ts)

    lim = max(1, int(limit)) if limit is not None else None
    batch = max(1, min(int(batch_size or 200), 2000))
    db_max = max(0, int(os.getenv("DOCLOADER_DB_CONTENT_MAX_CHARS", "12000") or "12000"))
    trim = (
        bool(trim_db_content)
        if trim_db_content is not None
        else str(os.getenv("DOCLOADER_LEGACY_BACKFILL_TRIM_DB_CONTENT", "1")).strip().lower() in {"1", "true", "yes", "on"}
    )

    processed = 0
    uploaded = 0
    skipped = 0
    failed = 0
    breakdown: dict[str, Any] = {
        "limit": lim,
        "batch_size": batch,
        "trim_db_content": bool(trim),
        "db_content_max_chars": int(db_max),
    }

    try:
        while True:
            remaining = None if lim is None else max(0, lim - processed)
            if remaining is not None and remaining <= 0:
                break
            fetch_lim = batch if remaining is None else min(batch, remaining)

            if _is_sqlite():
                cand_sql = """
                    SELECT id, symbol, doc_type, doc_hash, published_at, ingested_at, content, metadata_json
                    FROM company_docs
                    WHERE content IS NOT NULL
                      AND TRIM(content) <> ''
                      AND COALESCE(metadata_json, '') NOT LIKE '%"object_store"%'
                    ORDER BY COALESCE(ingested_at, published_at) ASC
                    LIMIT :lim
                """
            else:
                cand_sql = """
                    SELECT id, symbol, doc_type, doc_hash, published_at, ingested_at, content, metadata_json
                    FROM company_docs
                    WHERE content IS NOT NULL
                      AND content <> ''
                      AND COALESCE(metadata_json->'object_store'->'text'->>'uri', '') = ''
                    ORDER BY COALESCE(ingested_at, published_at) ASC
                    LIMIT :lim
                """

            with get_engine().connect() as conn:
                rows = conn.execute(text(cand_sql), {"lim": int(fetch_lim)}).mappings().all()
            if not rows:
                break

            for row in rows:
                if lim is not None and processed >= lim:
                    break
                processed += 1
                content = str(row.get("content") or "")
                if not content.strip():
                    skipped += 1
                    continue
                md = _json_load(row.get("metadata_json"), {})
                if not isinstance(md, dict):
                    md = {}

                os_md = md.get("object_store") if isinstance(md.get("object_store"), dict) else {}
                text_ref = os_md.get("text") if isinstance(os_md, dict) else None
                if isinstance(text_ref, dict) and str(text_ref.get("uri") or "").strip():
                    skipped += 1
                    continue

                symbol = str(row.get("symbol") or "").upper().strip()
                doc_type = str(row.get("doc_type") or "")
                doc_hash = str(row.get("doc_hash") or "")
                dt_raw = row.get("published_at") or row.get("ingested_at")
                date_key = str(dt_raw)[:10] if dt_raw else datetime.now(timezone.utc).date().isoformat()
                key = _doc_backfill_key(symbol=symbol, doc_type=doc_type, doc_hash=doc_hash, date_str=date_key)

                try:
                    ref = object_store.put_gzip_text(
                        key=key,
                        text=content,
                        content_type="text/plain; charset=utf-8",
                        metadata={
                            "symbol": symbol,
                            "doc_type": doc_type,
                            "doc_hash": doc_hash,
                            "backfill": "legacy_doc_store",
                        },
                    )
                    uploaded += 1
                except Exception as e:  # noqa: BLE001
                    failed += 1
                    breakdown["last_error"] = str(e)
                    continue

                os_payload = md.get("object_store") if isinstance(md.get("object_store"), dict) else {}
                os_payload["text"] = {
                    "backend": ref.get("backend"),
                    "uri": ref.get("uri"),
                    "key": ref.get("key"),
                    "bucket": ref.get("bucket"),
                    "size_bytes": ref.get("size_bytes"),
                    "raw_size_bytes": ref.get("raw_size_bytes"),
                    "content_encoding": ref.get("content_encoding"),
                }
                md["object_store"] = os_payload
                md["object_store_backfill"] = {"at": _now_iso(), "version": "v1"}

                persisted_content = content
                if trim and db_max > 0 and len(persisted_content) > db_max:
                    persisted_content = persisted_content[:db_max]
                    md["db_content_trimmed"] = True
                    md["db_content_chars"] = len(persisted_content)
                elif "db_content_chars" not in md:
                    md["db_content_chars"] = len(persisted_content)

                with get_engine().begin() as conn:
                    if _is_sqlite():
                        conn.execute(
                            text(
                                """
                                UPDATE company_docs
                                SET content = :content,
                                    metadata_json = :md
                                WHERE id = :id
                                """
                            ),
                            {"id": row.get("id"), "content": persisted_content, "md": _json_dump(md)},
                        )
                    else:
                        conn.execute(
                            text(
                                """
                                UPDATE company_docs
                                SET content = :content,
                                    metadata_json = CAST(:md AS jsonb)
                                WHERE id = :id
                                """
                            ),
                            {"id": row.get("id"), "content": persisted_content, "md": _json_dump(md)},
                        )

            _update_doc_object_store_backfill_run(
                run_ts=run_ts,
                status="running",
                processed=processed,
                uploaded=uploaded,
                skipped=skipped,
                failed=failed,
                error=None,
                breakdown=breakdown,
            )

        out = {
            "run_ts": run_ts,
            "status": "complete",
            "processed": int(processed),
            "uploaded": int(uploaded),
            "skipped": int(skipped),
            "failed": int(failed),
            "breakdown": breakdown,
        }
        _update_doc_object_store_backfill_run(
            run_ts=run_ts,
            status="complete",
            processed=processed,
            uploaded=uploaded,
            skipped=skipped,
            failed=failed,
            error=None,
            breakdown=breakdown,
        )
        return out
    except Exception as e:  # noqa: BLE001
        _update_doc_object_store_backfill_run(
            run_ts=run_ts,
            status="failed",
            processed=processed,
            uploaded=uploaded,
            skipped=skipped,
            failed=failed + 1,
            error=str(e),
            breakdown=breakdown,
        )
        raise


def _start_packets_backfill_run(run_ts: str, *, filter_user_id: str | None, filter_region: str | None) -> None:
    _ensure_tables()
    with get_engine().begin() as conn:
        if _is_sqlite():
            conn.execute(
                text(
                    """
                    INSERT INTO analyst_packets_backfill_runs (
                      run_ts, status, processed, upserted, skipped, failed,
                      filter_user_id, filter_region, error, breakdown_json, started_at, updated_at
                    ) VALUES (
                      :run_ts, 'running', 0, 0, 0, 0,
                      :filter_user_id, :filter_region, NULL, :breakdown_json, :started_at, :updated_at
                    )
                    """
                ),
                {
                    "run_ts": run_ts,
                    "filter_user_id": filter_user_id,
                    "filter_region": filter_region,
                    "breakdown_json": _json_dump({}),
                    "started_at": run_ts,
                    "updated_at": run_ts,
                },
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO analyst_packets_backfill_runs (
                      run_ts, status, processed, upserted, skipped, failed,
                      filter_user_id, filter_region, error, breakdown_json, started_at, updated_at
                    ) VALUES (
                      CAST(:run_ts AS timestamptz), 'running', 0, 0, 0, 0,
                      :filter_user_id, :filter_region, NULL, CAST(:breakdown_json AS jsonb), now(), now()
                    )
                    """
                ),
                {
                    "run_ts": run_ts,
                    "filter_user_id": filter_user_id,
                    "filter_region": filter_region,
                    "breakdown_json": _json_dump({}),
                },
            )


def _update_packets_backfill_run(
    *,
    run_ts: str,
    status: str,
    processed: int,
    upserted: int,
    skipped: int,
    failed: int,
    error: str | None,
    breakdown: dict[str, Any],
) -> None:
    with get_engine().begin() as conn:
        if _is_sqlite():
            conn.execute(
                text(
                    """
                    UPDATE analyst_packets_backfill_runs
                    SET status = :status,
                        processed = :processed,
                        upserted = :upserted,
                        skipped = :skipped,
                        failed = :failed,
                        error = :error,
                        breakdown_json = :breakdown_json,
                        completed_at = CASE WHEN :done = 1 THEN :completed_at ELSE completed_at END,
                        updated_at = :updated_at
                    WHERE run_ts = :run_ts
                    """
                ),
                {
                    "run_ts": run_ts,
                    "status": status,
                    "processed": int(processed),
                    "upserted": int(upserted),
                    "skipped": int(skipped),
                    "failed": int(failed),
                    "error": (error or None),
                    "breakdown_json": _json_dump(breakdown or {}),
                    "done": 1 if status in {"complete", "failed"} else 0,
                    "completed_at": _now_iso(),
                    "updated_at": _now_iso(),
                },
            )
        else:
            conn.execute(
                text(
                    """
                    UPDATE analyst_packets_backfill_runs
                    SET status = :status,
                        processed = :processed,
                        upserted = :upserted,
                        skipped = :skipped,
                        failed = :failed,
                        error = :error,
                        breakdown_json = CAST(:breakdown_json AS jsonb),
                        completed_at = CASE WHEN :done THEN now() ELSE completed_at END,
                        updated_at = now()
                    WHERE run_ts = CAST(:run_ts AS timestamptz)
                    """
                ),
                {
                    "run_ts": run_ts,
                    "status": status,
                    "processed": int(processed),
                    "upserted": int(upserted),
                    "skipped": int(skipped),
                    "failed": int(failed),
                    "error": (error or None),
                    "breakdown_json": _json_dump(breakdown or {}),
                    "done": status in {"complete", "failed"},
                },
            )


def get_packets_backfill_latest_meta() -> dict[str, Any] | None:
    _ensure_tables()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_packets_backfill_runs
                ORDER BY run_ts DESC
                LIMIT 1
                """
            )
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["breakdown_json"] = _json_load(out.get("breakdown_json"), {})
    return out


def _coerce_list(v: Any) -> list[Any]:
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        return _json_load(v, [])
    return []


def _coerce_obj(v: Any) -> dict[str, Any]:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        return _json_load(v, {})
    return {}


def run_analysis_packets_backfill(
    *,
    limit: int | None = None,
    batch_size: int = 500,
    filter_user_id: str | None = None,
    filter_region: str | None = None,
) -> dict[str, Any]:
    require_table("analyst_research")
    if not has_table("analyst_analysis_packets"):
        raise RuntimeError("analyst_analysis_packets_missing")

    run_ts = _now_iso()
    uid_filter = normalize_user_id(filter_user_id) if filter_user_id else None
    reg_filter = (filter_region or "").strip().lower() or None
    _start_packets_backfill_run(run_ts, filter_user_id=uid_filter, filter_region=reg_filter)

    lim = max(1, int(limit)) if limit is not None else None
    batch = max(1, min(int(batch_size or 500), 5000))
    processed = 0
    upserted = 0
    skipped = 0
    failed = 0
    default_user = normalize_user_id(None)
    default_region = "us"
    has_user_r = _table_has_column("analyst_research", "user_id")
    has_region_r = _table_has_column("analyst_research", "region")
    is_sqlite = _is_sqlite()
    breakdown: dict[str, Any] = {
        "limit": lim,
        "batch_size": batch,
        "filter_user_id": uid_filter,
        "filter_region": reg_filter,
    }

    try:
        while True:
            remaining = None if lim is None else max(0, lim - processed)
            if remaining is not None and remaining <= 0:
                break
            fetch_lim = batch if remaining is None else min(batch, remaining)

            user_expr = "COALESCE(r.user_id, :default_user)" if has_user_r else ":default_user"
            region_expr = "COALESCE(NULLIF(r.region, ''), :default_region)" if has_region_r else ":default_region"

            where_extra: list[str] = []
            params: dict[str, Any] = {
                "lim": int(fetch_lim),
                "default_user": default_user,
                "default_region": default_region,
            }
            if uid_filter:
                if has_user_r:
                    where_extra.append(f"{user_expr} = :filter_user")
                    params["filter_user"] = uid_filter
                elif uid_filter != default_user:
                    break
            if reg_filter:
                if has_region_r:
                    where_extra.append(f"{region_expr} = :filter_region")
                    params["filter_region"] = reg_filter
                elif reg_filter != default_region:
                    break

            where_suffix = (" AND " + " AND ".join(where_extra)) if where_extra else ""
            run_ts_cmp = ":p_run_ts" if is_sqlite else "CAST(:p_run_ts AS timestamptz)"
            params["p_run_ts"] = run_ts

            rows_sql = f"""
                SELECT
                  r.run_ts,
                  r.screener_run_ts,
                  r.symbol,
                  {user_expr} AS user_id_scope,
                  {region_expr} AS region_scope,
                  r.view,
                  r.conviction,
                  r.thesis,
                  r.risks,
                  r.why_now,
                  r.checklist_json,
                  r.evidence_ids,
                  r.price_snapshot,
                  r.target_range,
                  r.upside_pct
                FROM analyst_research r
                WHERE r.symbol IS NOT NULL
                  AND r.symbol <> ''
                  AND NOT EXISTS (
                    SELECT 1
                    FROM analyst_analysis_packets p
                    WHERE p.run_ts = r.run_ts
                      AND p.symbol = r.symbol
                      AND p.user_id = {user_expr}
                      AND p.region = {region_expr}
                  )
                  AND r.run_ts <= {run_ts_cmp}
                  {where_suffix}
                ORDER BY r.run_ts ASC
                LIMIT :lim
            """
            with get_engine().connect() as conn:
                rows = conn.execute(text(rows_sql), params).mappings().all()
            if not rows:
                break

            with get_engine().begin() as conn:
                for row in rows:
                    if lim is not None and processed >= lim:
                        break
                    processed += 1
                    symbol = str(row.get("symbol") or "").upper().strip()
                    if not symbol:
                        skipped += 1
                        continue
                    user_scope = normalize_user_id(row.get("user_id_scope"))
                    region_scope = str(row.get("region_scope") or default_region).strip().lower() or default_region
                    try:
                        payload = {
                            "packet_id": uuid.uuid4().hex,
                            "run_ts": row.get("run_ts"),
                            "screener_run_ts": row.get("screener_run_ts"),
                            "symbol": symbol,
                            "user_id": user_scope,
                            "region": region_scope,
                            "view": row.get("view"),
                            "conviction": int(row.get("conviction") or 0),
                            "score": None,
                            "thesis": str(row.get("thesis") or ""),
                            "risks": str(row.get("risks") or ""),
                            "why_now": row.get("why_now"),
                            "checklist_json": _json_dump(_coerce_obj(row.get("checklist_json"))),
                            "evidence_ids": _json_dump(_coerce_list(row.get("evidence_ids"))),
                            "price_snapshot": _json_dump(_coerce_obj(row.get("price_snapshot"))),
                            "target_range": _json_dump(_coerce_obj(row.get("target_range"))),
                            "upside_pct": row.get("upside_pct"),
                        }
                        if is_sqlite:
                            conn.execute(
                                text(
                                    """
                                    INSERT INTO analyst_analysis_packets (
                                      packet_id, run_ts, screener_run_ts, symbol, user_id, region,
                                      view, conviction, score, thesis, risks, why_now,
                                      checklist_json, evidence_ids, price_snapshot, target_range, upside_pct, updated_at
                                    ) VALUES (
                                      :packet_id, :run_ts, :screener_run_ts, :symbol, :user_id, :region,
                                      :view, :conviction, :score, :thesis, :risks, :why_now,
                                      :checklist_json, :evidence_ids, :price_snapshot, :target_range, :upside_pct, :updated_at
                                    )
                                    ON CONFLICT (run_ts, symbol, user_id, region) DO UPDATE SET
                                      screener_run_ts = excluded.screener_run_ts,
                                      view = excluded.view,
                                      conviction = excluded.conviction,
                                      score = excluded.score,
                                      thesis = excluded.thesis,
                                      risks = excluded.risks,
                                      why_now = excluded.why_now,
                                      checklist_json = excluded.checklist_json,
                                      evidence_ids = excluded.evidence_ids,
                                      price_snapshot = excluded.price_snapshot,
                                      target_range = excluded.target_range,
                                      upside_pct = excluded.upside_pct,
                                      updated_at = excluded.updated_at
                                    """
                                ),
                                {**payload, "updated_at": _now_iso()},
                            )
                        else:
                            conn.execute(
                                text(
                                    """
                                    INSERT INTO analyst_analysis_packets (
                                      packet_id, run_ts, screener_run_ts, symbol, user_id, region,
                                      view, conviction, score, thesis, risks, why_now,
                                      checklist_json, evidence_ids, price_snapshot, target_range, upside_pct, updated_at
                                    ) VALUES (
                                      :packet_id, :run_ts, :screener_run_ts, :symbol, :user_id, :region,
                                      :view, :conviction, :score, :thesis, :risks, :why_now,
                                      CAST(:checklist_json AS jsonb), CAST(:evidence_ids AS jsonb),
                                      CAST(:price_snapshot AS jsonb), CAST(:target_range AS jsonb),
                                      :upside_pct, now()
                                    )
                                    ON CONFLICT (run_ts, symbol, user_id, region) DO UPDATE SET
                                      screener_run_ts = EXCLUDED.screener_run_ts,
                                      view = EXCLUDED.view,
                                      conviction = EXCLUDED.conviction,
                                      score = EXCLUDED.score,
                                      thesis = EXCLUDED.thesis,
                                      risks = EXCLUDED.risks,
                                      why_now = EXCLUDED.why_now,
                                      checklist_json = EXCLUDED.checklist_json,
                                      evidence_ids = EXCLUDED.evidence_ids,
                                      price_snapshot = EXCLUDED.price_snapshot,
                                      target_range = EXCLUDED.target_range,
                                      upside_pct = EXCLUDED.upside_pct,
                                      updated_at = now()
                                    """
                                ),
                                payload,
                            )
                        upserted += 1
                    except Exception as e:  # noqa: BLE001
                        failed += 1
                        breakdown["last_error"] = str(e)

            _update_packets_backfill_run(
                run_ts=run_ts,
                status="running",
                processed=processed,
                upserted=upserted,
                skipped=skipped,
                failed=failed,
                error=None,
                breakdown=breakdown,
            )

        out = {
            "run_ts": run_ts,
            "status": "complete",
            "processed": int(processed),
            "upserted": int(upserted),
            "skipped": int(skipped),
            "failed": int(failed),
            "breakdown": breakdown,
        }
        _update_packets_backfill_run(
            run_ts=run_ts,
            status="complete",
            processed=processed,
            upserted=upserted,
            skipped=skipped,
            failed=failed,
            error=None,
            breakdown=breakdown,
        )
        return out
    except Exception as e:  # noqa: BLE001
        _update_packets_backfill_run(
            run_ts=run_ts,
            status="failed",
            processed=processed,
            upserted=upserted,
            skipped=skipped,
            failed=failed + 1,
            error=str(e),
            breakdown=breakdown,
        )
        raise


def _start_market_price_sync_run(
    run_ts: str,
    *,
    region: str,
    lookback_days: int,
    limit_symbols: int | None,
    batch_size: int,
    force_refresh: bool,
    symbols_total: int,
) -> None:
    _ensure_tables()
    with get_engine().begin() as conn:
        if _is_sqlite():
            conn.execute(
                text(
                    """
                    INSERT INTO market_data_price_sync_runs (
                      run_ts, status, region, lookback_days, symbols_total, processed, synced, cached, failed,
                      limit_symbols, batch_size, force_refresh, last_symbol, error, breakdown_json, started_at, updated_at
                    ) VALUES (
                      :run_ts, 'running', :region, :lookback_days, :symbols_total, 0, 0, 0, 0,
                      :limit_symbols, :batch_size, :force_refresh, NULL, NULL, :breakdown_json, :started_at, :updated_at
                    )
                    """
                ),
                {
                    "run_ts": run_ts,
                    "region": region,
                    "lookback_days": int(lookback_days),
                    "symbols_total": int(symbols_total),
                    "limit_symbols": int(limit_symbols) if limit_symbols is not None else None,
                    "batch_size": int(batch_size),
                    "force_refresh": 1 if force_refresh else 0,
                    "breakdown_json": _json_dump({}),
                    "started_at": run_ts,
                    "updated_at": run_ts,
                },
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO market_data_price_sync_runs (
                      run_ts, status, region, lookback_days, symbols_total, processed, synced, cached, failed,
                      limit_symbols, batch_size, force_refresh, last_symbol, error, breakdown_json, started_at, updated_at
                    ) VALUES (
                      CAST(:run_ts AS timestamptz), 'running', :region, :lookback_days, :symbols_total, 0, 0, 0, 0,
                      :limit_symbols, :batch_size, :force_refresh, NULL, NULL, CAST(:breakdown_json AS jsonb), now(), now()
                    )
                    """
                ),
                {
                    "run_ts": run_ts,
                    "region": region,
                    "lookback_days": int(lookback_days),
                    "symbols_total": int(symbols_total),
                    "limit_symbols": int(limit_symbols) if limit_symbols is not None else None,
                    "batch_size": int(batch_size),
                    "force_refresh": bool(force_refresh),
                    "breakdown_json": _json_dump({}),
                },
            )


def _update_market_price_sync_run(
    *,
    run_ts: str,
    status: str,
    processed: int,
    synced: int,
    cached: int,
    failed: int,
    last_symbol: str | None,
    error: str | None,
    breakdown: dict[str, Any],
) -> None:
    with get_engine().begin() as conn:
        if _is_sqlite():
            conn.execute(
                text(
                    """
                    UPDATE market_data_price_sync_runs
                    SET status = :status,
                        processed = :processed,
                        synced = :synced,
                        cached = :cached,
                        failed = :failed,
                        last_symbol = :last_symbol,
                        error = :error,
                        breakdown_json = :breakdown_json,
                        completed_at = CASE WHEN :done = 1 THEN :completed_at ELSE completed_at END,
                        updated_at = :updated_at
                    WHERE run_ts = :run_ts
                    """
                ),
                {
                    "run_ts": run_ts,
                    "status": status,
                    "processed": int(processed),
                    "synced": int(synced),
                    "cached": int(cached),
                    "failed": int(failed),
                    "last_symbol": last_symbol,
                    "error": error,
                    "breakdown_json": _json_dump(breakdown or {}),
                    "done": 1 if status in {"complete", "failed"} else 0,
                    "completed_at": _now_iso(),
                    "updated_at": _now_iso(),
                },
            )
        else:
            conn.execute(
                text(
                    """
                    UPDATE market_data_price_sync_runs
                    SET status = :status,
                        processed = :processed,
                        synced = :synced,
                        cached = :cached,
                        failed = :failed,
                        last_symbol = :last_symbol,
                        error = :error,
                        breakdown_json = CAST(:breakdown_json AS jsonb),
                        completed_at = CASE WHEN :done THEN now() ELSE completed_at END,
                        updated_at = now()
                    WHERE run_ts = CAST(:run_ts AS timestamptz)
                    """
                ),
                {
                    "run_ts": run_ts,
                    "status": status,
                    "processed": int(processed),
                    "synced": int(synced),
                    "cached": int(cached),
                    "failed": int(failed),
                    "last_symbol": last_symbol,
                    "error": error,
                    "breakdown_json": _json_dump(breakdown or {}),
                    "done": status in {"complete", "failed"},
                },
            )


def get_market_price_sync_latest_meta() -> dict[str, Any] | None:
    _ensure_tables()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM market_data_price_sync_runs
                ORDER BY run_ts DESC
                LIMIT 1
                """
            )
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["breakdown_json"] = _json_load(out.get("breakdown_json"), {})
    return out


def run_market_price_sync(
    *,
    region: str | None = None,
    limit_symbols: int | None = None,
    batch_size: int = 100,
    lookback_days: int = 400,
    force_refresh: bool = False,
) -> dict[str, Any]:
    require_table("screen_universe")
    run_ts = _now_iso()
    reg = (region or "us").strip().lower() or "us"
    lim = max(1, int(limit_symbols)) if limit_symbols is not None else None
    batch = max(1, min(int(batch_size or 100), 1000))
    lookback = max(30, int(lookback_days or 400))

    rf = _discovery_region_filter_sql(reg)
    with get_engine().connect() as conn:
        latest = conn.execute(
            text(
                f"""
                SELECT MAX(run_ts) AS run_ts
                FROM screen_universe
                WHERE symbol IS NOT NULL
                  AND symbol <> ''
                  {rf}
                """
            )
        ).mappings().first()
        discovery_run_ts = latest.get("run_ts") if latest else None
        if not discovery_run_ts:
            raise RuntimeError(f"screen_universe_missing_for_region_{reg}")

        params: dict[str, Any] = {"rt": discovery_run_ts}
        lim_clause = ""
        if lim is not None:
            lim_clause = "LIMIT :lim"
            params["lim"] = int(lim)
        symbols = conn.execute(
            text(
                f"""
                SELECT DISTINCT UPPER(symbol) AS symbol
                FROM screen_universe
                WHERE run_ts = :rt
                  AND symbol IS NOT NULL
                  AND symbol <> ''
                  {rf}
                ORDER BY UPPER(symbol)
                {lim_clause}
                """
            ),
            params,
        ).mappings().all()

    symbol_list = [str(r.get("symbol") or "").upper().strip() for r in symbols if str(r.get("symbol") or "").strip()]
    total = len(symbol_list)
    _start_market_price_sync_run(
        run_ts,
        region=reg,
        lookback_days=lookback,
        limit_symbols=lim,
        batch_size=batch,
        force_refresh=bool(force_refresh),
        symbols_total=total,
    )

    processed = 0
    synced = 0
    cached = 0
    failed = 0
    last_symbol: str | None = None
    heartbeat_every = max(1, min(int(batch), 10))
    by_source: dict[str, int] = {}
    by_reason: dict[str, int] = {}
    breakdown: dict[str, Any] = {
        "region": reg,
        "lookback_days": int(lookback),
        "limit_symbols": int(lim) if lim is not None else None,
        "batch_size": int(batch),
        "force_refresh": bool(force_refresh),
        "symbols_total": int(total),
        "discovery_run_ts": str(discovery_run_ts),
    }

    try:
        for idx, sym in enumerate(symbol_list, start=1):
            last_symbol = sym
            processed += 1
            try:
                out = market_data.sync_daily_history(
                    sym,
                    lookback_days=lookback,
                    region=reg,
                    force_refresh=bool(force_refresh),
                )
            except Exception as e:  # noqa: BLE001
                out = {"ok": False, "reason": type(e).__name__, "error": str(e)}

            if bool(out.get("ok")):
                source = str(out.get("source") or "unknown")
                by_source[source] = int(by_source.get(source) or 0) + 1
                if bool(out.get("from_store")):
                    cached += 1
                else:
                    synced += 1
            else:
                failed += 1
                reason = str(out.get("reason") or "unknown")
                by_reason[reason] = int(by_reason.get(reason) or 0) + 1

            if (idx % heartbeat_every) == 0 or idx == total:
                breakdown["by_source"] = by_source
                breakdown["by_reason"] = by_reason
                _update_market_price_sync_run(
                    run_ts=run_ts,
                    status="running",
                    processed=processed,
                    synced=synced,
                    cached=cached,
                    failed=failed,
                    last_symbol=last_symbol,
                    error=None,
                    breakdown=breakdown,
                )

        breakdown["by_source"] = by_source
        breakdown["by_reason"] = by_reason
        out = {
            "run_ts": run_ts,
            "status": "complete",
            "processed": int(processed),
            "synced": int(synced),
            "cached": int(cached),
            "failed": int(failed),
            "breakdown": breakdown,
        }
        _update_market_price_sync_run(
            run_ts=run_ts,
            status="complete",
            processed=processed,
            synced=synced,
            cached=cached,
            failed=failed,
            last_symbol=last_symbol,
            error=None,
            breakdown=breakdown,
        )
        return out
    except Exception as e:  # noqa: BLE001
        breakdown["by_source"] = by_source
        breakdown["by_reason"] = by_reason
        _update_market_price_sync_run(
            run_ts=run_ts,
            status="failed",
            processed=processed,
            synced=synced,
            cached=cached,
            failed=failed + 1,
            last_symbol=last_symbol,
            error=str(e),
            breakdown=breakdown,
        )
        raise
