# app/engines/expectations/research_artifacts.py
"""Persistence helpers for shared research substrate artifacts.

The V3 substrate produces macro/industry/value-chain briefs on their own
cadence. These helpers keep those artifacts point-in-time addressable without
making any LLM calls.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import text


def _json_dump(v: Any) -> str | None:
    if v is None:
        return None
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def _json_load(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(str(v))
    except Exception:
        return v


def stable_content_hash(*parts: Any) -> str:
    payload = _json_dump(parts) or "null"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def table_exists(conn, table_name: str) -> bool:
    if conn.engine.dialect.name == "sqlite":
        row = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
            {"t": table_name},
        ).first()
        return bool(row)
    row = conn.execute(text("""
        SELECT 1
          FROM information_schema.tables
         WHERE table_schema='public' AND table_name=:t
         LIMIT 1
    """), {"t": table_name}).first()
    return bool(row)


def artifact_tables_exist(conn) -> bool:
    return table_exists(conn, "research_artifacts")


def upsert_research_artifact(conn, *, artifact_type: str, scope_key: str,
                             vintage_date: Any, region: str = "us",
                             brief: Any = None, typed_claims: Any = None,
                             source_refs: Any = None, metadata: Any = None,
                             model_version: str | None = None,
                             content_hash: str | None = None) -> dict[str, Any]:
    """Insert or update one artifact vintage and return its stored row."""
    artifact_type = str(artifact_type).strip()
    scope_key = str(scope_key).strip()
    region = str(region or "us").strip().lower()
    vintage = str(vintage_date)[:10]
    ch = content_hash or stable_content_hash(
        artifact_type, region, scope_key, vintage, brief, typed_claims, source_refs, metadata,
    )
    params = {
        "artifact_type": artifact_type,
        "region": region,
        "scope_key": scope_key,
        "vintage_date": vintage,
        "content_hash": ch,
        "model_version": model_version,
        "brief_json": _json_dump(brief),
        "typed_claims_json": _json_dump(typed_claims),
        "source_refs_json": _json_dump(source_refs),
        "metadata_json": _json_dump(metadata),
    }
    existing = conn.execute(text("""
        SELECT id
          FROM research_artifacts
         WHERE artifact_type=:artifact_type
           AND region=:region
           AND scope_key=:scope_key
           AND vintage_date=:vintage_date
         LIMIT 1
    """), params).first()
    if existing:
        conn.execute(text("""
            UPDATE research_artifacts
               SET content_hash=:content_hash,
                   model_version=:model_version,
                   brief_json=:brief_json,
                   typed_claims_json=:typed_claims_json,
                   source_refs_json=:source_refs_json,
                   metadata_json=:metadata_json
             WHERE id=:id
        """), {**params, "id": int(existing[0])})
    else:
        conn.execute(text("""
            INSERT INTO research_artifacts
              (artifact_type, region, scope_key, vintage_date, content_hash,
               model_version, brief_json, typed_claims_json, source_refs_json,
               metadata_json)
            VALUES
              (:artifact_type, :region, :scope_key, :vintage_date, :content_hash,
               :model_version, :brief_json, :typed_claims_json, :source_refs_json,
               :metadata_json)
        """), params)
    row = latest_artifact_asof(
        conn, artifact_type=artifact_type, scope_key=scope_key, region=region,
        as_of=vintage,
    )
    if not row:
        raise RuntimeError("research artifact upsert succeeded but row was not readable")
    return row


def latest_artifact_asof(conn, *, artifact_type: str, scope_key: str,
                         as_of: Any, region: str = "us") -> dict[str, Any] | None:
    """Return the latest artifact vintage <= as_of for a scope."""
    row = conn.execute(text("""
        SELECT id, artifact_type, region, scope_key, vintage_date, content_hash,
               model_version, brief_json, typed_claims_json, source_refs_json,
               metadata_json, created_at
          FROM research_artifacts
         WHERE artifact_type=:artifact_type
           AND region=:region
           AND scope_key=:scope_key
           AND vintage_date <= :as_of
         ORDER BY vintage_date DESC, id DESC
         LIMIT 1
    """), {
        "artifact_type": str(artifact_type).strip(),
        "region": str(region or "us").strip().lower(),
        "scope_key": str(scope_key).strip(),
        "as_of": str(as_of)[:10],
    }).first()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "artifact_type": row[1],
        "region": row[2],
        "scope_key": row[3],
        "vintage_date": row[4],
        "content_hash": row[5],
        "model_version": row[6],
        "brief": _json_load(row[7]),
        "typed_claims": _json_load(row[8]),
        "source_refs": _json_load(row[9]),
        "metadata": _json_load(row[10]),
        "created_at": str(row[11]) if row[11] is not None else None,
    }


def link_artifact(conn, *, symbol: str, anchor_date: Any, artifact_id: int,
                  link_role: str, weight: float | None = None) -> None:
    """Record which artifact vintage a symbol/anchor consumed."""
    params = {
        "symbol": str(symbol or "").strip().upper(),
        "anchor_date": str(anchor_date)[:10],
        "artifact_id": int(artifact_id),
        "link_role": str(link_role),
        "weight": weight,
    }
    existing = conn.execute(text("""
        SELECT 1
          FROM research_artifact_links
         WHERE symbol=:symbol
           AND anchor_date=:anchor_date
           AND artifact_id=:artifact_id
           AND link_role=:link_role
         LIMIT 1
    """), params).first()
    if existing:
        conn.execute(text("""
            UPDATE research_artifact_links
               SET weight=:weight
             WHERE symbol=:symbol
               AND anchor_date=:anchor_date
               AND artifact_id=:artifact_id
               AND link_role=:link_role
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO research_artifact_links
              (symbol, anchor_date, artifact_id, link_role, weight)
            VALUES
              (:symbol, :anchor_date, :artifact_id, :link_role, :weight)
        """), params)
