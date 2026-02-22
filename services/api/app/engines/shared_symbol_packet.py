from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import bindparam, text

from ..db import get_engine
from ..migrations import require_table
from .research_factory_store import (
    dumps_json,
    json_bind,
    loads_json,
    now_iso,
    normalize_region,
    normalize_symbol,
    parse_db_row,
    safe_float,
    sql_now,
    ts_bind,
)


def _ensure_tables() -> None:
    require_table("shared_symbol_packets")
    require_table("shared_symbol_packet_runs")


def start_shared_packet_run(*, run_id: str, region: str, symbols_total: int, breakdown: dict[str, Any] | None = None) -> None:
    _ensure_tables()
    reg = normalize_region(region)
    now = now_iso()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO shared_symbol_packet_runs (
                  run_id, region, status, symbols_total, symbols_written,
                  error, breakdown_json, started_at, completed_at, updated_at
                ) VALUES (
                  :run_id, :region, 'running', :symbols_total, 0,
                  NULL, {json_bind('breakdown_json')}, {ts_bind('started_at')}, NULL, {ts_bind('updated_at')}
                )
                """
            ),
            {
                "run_id": run_id,
                "region": reg,
                "symbols_total": int(symbols_total),
                "breakdown_json": dumps_json(breakdown or {}),
                "started_at": now,
                "updated_at": now,
            },
        )


def finish_shared_packet_run(
    *,
    run_id: str,
    status: str,
    symbols_written: int,
    error: str | None = None,
    breakdown: dict[str, Any] | None = None,
) -> None:
    _ensure_tables()
    st = str(status or "complete").strip().lower()
    now = now_iso()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                UPDATE shared_symbol_packet_runs
                SET status=:status,
                    symbols_written=:symbols_written,
                    error=:error,
                    breakdown_json={json_bind('breakdown_json')},
                    completed_at={ts_bind('completed_at')},
                    updated_at={ts_bind('updated_at')}
                WHERE run_id=:run_id
                """
            ),
            {
                "run_id": run_id,
                "status": st,
                "symbols_written": int(symbols_written),
                "error": (str(error)[:1000] if error else None),
                "breakdown_json": dumps_json(breakdown or {}),
                "completed_at": now,
                "updated_at": now,
            },
        )


def upsert_shared_symbol_packet(
    *,
    symbol: str,
    region: str,
    asof_ts: str,
    fundamentals: dict[str, Any] | None,
    valuation: dict[str, Any] | None,
    industry: dict[str, Any] | None,
    management: dict[str, Any] | None,
    news: dict[str, Any] | None,
    risk: dict[str, Any] | None,
    quality_score: float | None,
    freshness_score: float | None,
    source_refs: list[dict[str, Any]] | None,
    claim_summary: dict[str, Any] | None,
) -> dict[str, Any]:
    _ensure_tables()
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    now = now_iso()

    packet_id = uuid.uuid4().hex
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO shared_symbol_packets (
                  packet_id, symbol, region, asof_ts,
                  fundamentals_json, valuation_json, industry_json, management_json, news_json, risk_json,
                  quality_score, freshness_score, source_refs_json, claim_summary_json,
                  version, created_at, updated_at
                ) VALUES (
                  :packet_id, :symbol, :region, {ts_bind('asof_ts')},
                  {json_bind('fundamentals_json')}, {json_bind('valuation_json')}, {json_bind('industry_json')},
                  {json_bind('management_json')}, {json_bind('news_json')}, {json_bind('risk_json')},
                  :quality_score, :freshness_score, {json_bind('source_refs_json')}, {json_bind('claim_summary_json')},
                  1, {ts_bind('created_at')}, {ts_bind('updated_at')}
                )
                ON CONFLICT (symbol, region, asof_ts) DO UPDATE SET
                  fundamentals_json = EXCLUDED.fundamentals_json,
                  valuation_json = EXCLUDED.valuation_json,
                  industry_json = EXCLUDED.industry_json,
                  management_json = EXCLUDED.management_json,
                  news_json = EXCLUDED.news_json,
                  risk_json = EXCLUDED.risk_json,
                  quality_score = EXCLUDED.quality_score,
                  freshness_score = EXCLUDED.freshness_score,
                  source_refs_json = EXCLUDED.source_refs_json,
                  claim_summary_json = EXCLUDED.claim_summary_json,
                  version = shared_symbol_packets.version + 1,
                  updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "packet_id": packet_id,
                "symbol": sym,
                "region": reg,
                "asof_ts": asof_ts,
                "fundamentals_json": dumps_json(fundamentals or {}),
                "valuation_json": dumps_json(valuation or {}),
                "industry_json": dumps_json(industry or {}),
                "management_json": dumps_json(management or {}),
                "news_json": dumps_json(news or {}),
                "risk_json": dumps_json(risk or {}),
                "quality_score": safe_float(quality_score),
                "freshness_score": safe_float(freshness_score),
                "source_refs_json": dumps_json(source_refs or []),
                "claim_summary_json": dumps_json(claim_summary or {}),
                "created_at": now,
                "updated_at": now,
            },
        )

        row = conn.execute(
            text(
                """
                SELECT *
                FROM shared_symbol_packets
                WHERE symbol=:symbol AND region=:region AND asof_ts = """
                + (":asof_ts" if get_engine().dialect.name == "sqlite" else "CAST(:asof_ts AS timestamptz)")
                + " LIMIT 1"
            ),
            {"symbol": sym, "region": reg, "asof_ts": asof_ts},
        ).mappings().first()

    if not row:
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": asof_ts,
            "quality_score": safe_float(quality_score, 0.0),
            "freshness_score": safe_float(freshness_score, 0.0),
        }

    out = parse_db_row(dict(row))
    out["fundamentals_json"] = loads_json(out.get("fundamentals_json"), default={})
    out["valuation_json"] = loads_json(out.get("valuation_json"), default={})
    out["industry_json"] = loads_json(out.get("industry_json"), default={})
    out["management_json"] = loads_json(out.get("management_json"), default={})
    out["news_json"] = loads_json(out.get("news_json"), default={})
    out["risk_json"] = loads_json(out.get("risk_json"), default={})
    out["source_refs_json"] = loads_json(out.get("source_refs_json"), default=[])
    out["claim_summary_json"] = loads_json(out.get("claim_summary_json"), default={})
    return out


def write_research_packet_version(
    *,
    packet_id: str,
    symbol: str,
    region: str,
    packet_version: int,
    packet_json: dict[str, Any],
    source_refs_json: list[dict[str, Any]] | None = None,
) -> None:
    require_table("research_packet_versions")
    now = now_iso()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO research_packet_versions (
                  version_id, packet_id, symbol, region,
                  packet_version, packet_json, source_refs_json, created_at
                ) VALUES (
                  :version_id, :packet_id, :symbol, :region,
                  :packet_version, {json_bind('packet_json')}, {json_bind('source_refs_json')}, {ts_bind('created_at')}
                )
                """
            ),
            {
                "version_id": uuid.uuid4().hex,
                "packet_id": packet_id,
                "symbol": normalize_symbol(symbol),
                "region": normalize_region(region),
                "packet_version": int(packet_version),
                "packet_json": dumps_json(packet_json or {}),
                "source_refs_json": dumps_json(source_refs_json or []),
                "created_at": now,
            },
        )


def write_claim_graph(
    *,
    packet_id: str,
    symbol: str,
    region: str,
    domain: str,
    claims: list[dict[str, Any]],
) -> int:
    require_table("claim_graph")
    require_table("claim_evidence_links")
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    inserted = 0
    now = now_iso()
    with get_engine().begin() as conn:
        for claim in claims or []:
            claim_text = str(claim.get("claim_text") or "").strip()
            if not claim_text:
                continue
            claim_id = uuid.uuid4().hex
            conn.execute(
                text(
                    f"""
                    INSERT INTO claim_graph (
                      claim_id, packet_id, symbol, region, domain,
                      claim_type, claim_text, agent_name, confidence, claim_ts, created_at
                    ) VALUES (
                      :claim_id, :packet_id, :symbol, :region, :domain,
                      :claim_type, :claim_text, :agent_name, :confidence,
                      {ts_bind('claim_ts')}, {ts_bind('created_at')}
                    )
                    """
                ),
                {
                    "claim_id": claim_id,
                    "packet_id": packet_id,
                    "symbol": sym,
                    "region": reg,
                    "domain": str(domain or "general"),
                    "claim_type": str(claim.get("claim_type") or "observation")[:80],
                    "claim_text": claim_text[:2000],
                    "agent_name": str(claim.get("agent_name") or "shared_verifier")[:120],
                    "confidence": safe_float(claim.get("confidence"), 0.5),
                    "claim_ts": str(claim.get("claim_ts") or now),
                    "created_at": now,
                },
            )
            inserted += 1
            for ref in claim.get("evidence_refs") or []:
                conn.execute(
                    text(
                        f"""
                        INSERT INTO claim_evidence_links (
                          link_id, claim_id, source_id, source_kind, source_url,
                          quote_span, relevance_score, created_at
                        ) VALUES (
                          :link_id, :claim_id, :source_id, :source_kind, :source_url,
                          :quote_span, :relevance_score, {ts_bind('created_at')}
                        )
                        """
                    ),
                    {
                        "link_id": uuid.uuid4().hex,
                        "claim_id": claim_id,
                        "source_id": str(ref.get("source_id") or "unknown")[:255],
                        "source_kind": str(ref.get("source_kind") or "document")[:80],
                        "source_url": str(ref.get("source_url") or "")[:1000] or None,
                        "quote_span": str(ref.get("quote_span") or "")[:2000] or None,
                        "relevance_score": safe_float(ref.get("relevance_score"), 0.5),
                        "created_at": now,
                    },
                )
    return inserted


def latest_shared_packet(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    _ensure_tables()
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM shared_symbol_packets
                WHERE symbol=:symbol AND region=:region
                ORDER BY asof_ts DESC
                LIMIT 1
                """
            ),
            {"symbol": sym, "region": reg},
        ).mappings().first()
    if not row:
        return None
    rec = parse_db_row(dict(row))
    for key, default in (
        ("fundamentals_json", {}),
        ("valuation_json", {}),
        ("industry_json", {}),
        ("management_json", {}),
        ("news_json", {}),
        ("risk_json", {}),
        ("source_refs_json", []),
        ("claim_summary_json", {}),
    ):
        rec[key] = loads_json(rec.get(key), default=default)
    return rec


def list_latest_shared_packets(
    *,
    region: str | None = None,
    symbols: list[str] | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    _ensure_tables()
    reg = normalize_region(region)
    lim = max(1, min(int(limit), 5000))
    syms = [normalize_symbol(s) for s in (symbols or []) if normalize_symbol(s)]

    sql = """
        SELECT *
        FROM shared_symbol_packets
        WHERE region=:region
    """
    params: dict[str, Any] = {"region": reg, "lim": lim}
    if syms:
        sql += " AND symbol IN :symbols"
    sql += " ORDER BY asof_ts DESC, quality_score DESC NULLS LAST, symbol ASC LIMIT :lim"

    stmt = text(sql)
    if syms:
        stmt = stmt.bindparams(bindparam("symbols", expanding=True))
        params["symbols"] = syms

    with get_engine().connect() as conn:
        rows = conn.execute(stmt, params).mappings().all()

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        rec = parse_db_row(dict(row))
        sym = normalize_symbol(rec.get("symbol"))
        if sym in seen:
            continue
        seen.add(sym)
        rec["fundamentals_json"] = loads_json(rec.get("fundamentals_json"), default={})
        rec["valuation_json"] = loads_json(rec.get("valuation_json"), default={})
        rec["industry_json"] = loads_json(rec.get("industry_json"), default={})
        rec["management_json"] = loads_json(rec.get("management_json"), default={})
        rec["news_json"] = loads_json(rec.get("news_json"), default={})
        rec["risk_json"] = loads_json(rec.get("risk_json"), default={})
        rec["source_refs_json"] = loads_json(rec.get("source_refs_json"), default=[])
        rec["claim_summary_json"] = loads_json(rec.get("claim_summary_json"), default={})
        out.append(rec)
        if len(out) >= lim:
            break
    return out


def latest_shared_research_meta(*, region: str | None = None) -> dict[str, Any] | None:
    _ensure_tables()
    reg = normalize_region(region)
    with get_engine().connect() as conn:
        run = conn.execute(
            text(
                """
                SELECT run_id, region, status, symbols_total, symbols_written,
                       error, breakdown_json, started_at, completed_at, updated_at
                FROM shared_symbol_packet_runs
                WHERE region=:region
                ORDER BY started_at DESC
                LIMIT 1
                """
            ),
            {"region": reg},
        ).mappings().first()
        packet_stats = conn.execute(
            text(
                """
                SELECT COUNT(*) AS packets, MAX(asof_ts) AS latest_asof
                FROM shared_symbol_packets
                WHERE region=:region
                """
            ),
            {"region": reg},
        ).mappings().first()

    if not run and not packet_stats:
        return None

    out: dict[str, Any] = {
        "region": reg,
        "packets": int((packet_stats or {}).get("packets") or 0),
        "latest_asof": (packet_stats or {}).get("latest_asof"),
    }
    if run:
        out.update(parse_db_row(dict(run)))
        out["breakdown_json"] = loads_json(out.get("breakdown_json"), default={})
    return out
