from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import bindparam, text

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table, require_table
from .research_factory_store import normalize_region, normalize_symbol, safe_float, table_has_column
from .shared_fundamentals_analyst import run_shared_fundamentals_analyst
from .shared_industry_analyst import run_shared_industry_context
from .shared_management_analyst import run_shared_management_analyst
from .shared_news_event_analyst import run_shared_news_event_analyst
from .shared_risk_analyst import run_shared_risk_analyst
from .shared_symbol_packet import (
    finish_shared_packet_run,
    latest_shared_research_meta,
    start_shared_packet_run,
    upsert_shared_symbol_packet,
    write_claim_graph,
    write_research_packet_version,
)
from .shared_valuation_analyst import run_shared_valuation_analyst


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _score_freshness(asof_values: list[Any]) -> float:
    now = datetime.now(timezone.utc)
    if not asof_values:
        return 0.0
    ages_h: list[float] = []
    for v in asof_values:
        ts = _parse_ts(v)
        if not ts:
            continue
        ages_h.append(max(0.0, (now - ts).total_seconds() / 3600.0))
    if not ages_h:
        return 25.0
    avg_age = sum(ages_h) / len(ages_h)
    if avg_age <= 24:
        return 95.0
    if avg_age <= 72:
        return 80.0
    if avg_age <= 168:
        return 65.0
    if avg_age <= 720:
        return 45.0
    return 25.0


def _score_quality(domain_packets: list[dict[str, Any]]) -> float:
    vals: list[float] = []
    for pkt in domain_packets:
        for key in ("quality_score", "management_score", "risk_score", "event_score", "analyst_score"):
            v = safe_float(pkt.get(key))
            if v is None:
                continue
            if key == "risk_score":
                # invert risk into quality-like scale
                vals.append(max(0.0, min(100.0, 100.0 - v)))
            else:
                vals.append(max(0.0, min(100.0, v)))
            break
    if not vals:
        return 50.0
    return round(sum(vals) / len(vals), 2)


def _candidate_symbols(*, region: str, top_n: int) -> list[str]:
    symbols: list[str] = []
    service_uid = normalize_user_id(settings.DEFAULT_USER_ID)
    eng = get_engine()
    with eng.connect() as conn:
        if has_table("analyst_rankings"):
            has_user = table_has_column("analyst_rankings", "user_id")
            has_region = table_has_column("analyst_rankings", "region")
            sql = "SELECT DISTINCT symbol FROM analyst_rankings WHERE symbol IS NOT NULL AND symbol <> ''"
            params: dict[str, Any] = {"lim": int(top_n)}
            if has_region:
                sql += " AND region=:region"
                params["region"] = region
            if has_user:
                sql += " AND user_id=:user_id"
                params["user_id"] = service_uid
            if table_has_column("analyst_rankings", "rank"):
                sql += " ORDER BY rank ASC, run_ts DESC"
            else:
                sql += " ORDER BY run_ts DESC"
            sql += " LIMIT :lim"
            try:
                rows = conn.execute(text(sql), params).mappings().all()
                symbols.extend([normalize_symbol(r.get("symbol")) for r in rows if normalize_symbol(r.get("symbol"))])
            except Exception:
                pass

        if len(symbols) < max(10, top_n // 3) and has_table("screen_results"):
            has_region = table_has_column("screen_results", "region")
            has_user = table_has_column("screen_results", "user_id")
            sql2 = "SELECT symbol FROM screen_results WHERE symbol IS NOT NULL AND symbol <> ''"
            params2: dict[str, Any] = {"lim": int(top_n)}
            if has_region:
                sql2 += " AND region=:region"
                params2["region"] = region
            if has_user:
                sql2 += " AND user_id=:user_id"
                params2["user_id"] = service_uid
            if table_has_column("screen_results", "score_total"):
                sql2 += " ORDER BY score_total DESC, run_ts DESC"
            else:
                sql2 += " ORDER BY run_ts DESC"
            sql2 += " LIMIT :lim"
            try:
                rows2 = conn.execute(text(sql2), params2).mappings().all()
                symbols.extend([normalize_symbol(r.get("symbol")) for r in rows2 if normalize_symbol(r.get("symbol"))])
            except Exception:
                pass

    out: list[str] = []
    for sym in symbols:
        if sym and sym not in out:
            out.append(sym)
    return out[: max(1, int(top_n))]


def _write_contradictions(
    *,
    symbol: str,
    region: str,
    claims_by_domain: dict[str, list[dict[str, Any]]],
) -> int:
    require_table("contradiction_log")
    summary_text = " ".join(
        str(c.get("claim_text") or "") for claims in claims_by_domain.values() for c in (claims or [])
    ).lower()
    has_positive = any(k in summary_text for k in ["strong", "positive", "upside", "buy"])
    has_negative = any(k in summary_text for k in ["negative", "fragility", "risk", "downside", "sell"])
    if not (has_positive and has_negative):
        return 0

    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO contradiction_log (
                  contradiction_id, symbol, region, claim_a_id, claim_b_id,
                  resolution_status, resolution_note, created_at, updated_at
                ) VALUES (
                  :contradiction_id, :symbol, :region, NULL, NULL,
                  'open', :resolution_note, :created_at, :updated_at
                )
                """
            ),
            {
                "contradiction_id": uuid.uuid4().hex,
                "symbol": symbol,
                "region": region,
                "resolution_note": "auto_detected_mixed_signal_across_domains",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    return 1


def run_shared_research_refresh(
    *,
    region: str | None = None,
    symbols: list[str] | None = None,
    top_n: int = 250,
    user_id: str | None = None,
) -> dict[str, Any]:
    require_table("shared_symbol_packets")
    require_table("shared_symbol_packet_runs")

    reg = normalize_region(region)
    # Shared refresh is intentionally service-scoped. Keep `user_id` arg only for
    # backward compatibility with older queue payloads.
    _ = user_id
    service_uid = normalize_user_id(settings.DEFAULT_USER_ID)

    seed_symbols = [normalize_symbol(s) for s in (symbols or []) if normalize_symbol(s)]
    if not seed_symbols:
        seed_symbols = _candidate_symbols(region=reg, top_n=max(10, int(top_n)))

    run_id = uuid.uuid4().hex
    start_shared_packet_run(
        run_id=run_id,
        region=reg,
        symbols_total=len(seed_symbols),
        breakdown={
            "source": "manual_symbols" if symbols else "candidate_pipeline",
            "top_n": int(top_n),
            "scope_user_id": service_uid,
        },
    )

    written = 0
    contradictions = 0
    failed: list[dict[str, Any]] = []

    try:
        for sym in seed_symbols:
            try:
                fundamentals = run_shared_fundamentals_analyst(symbol=sym, region=reg, user_id=service_uid)
                valuation = run_shared_valuation_analyst(symbol=sym, region=reg, user_id=service_uid)
                industry = run_shared_industry_context(symbol=sym, region=reg, user_id=service_uid)
                management = run_shared_management_analyst(symbol=sym, region=reg, user_id=service_uid)
                news = run_shared_news_event_analyst(symbol=sym, region=reg, user_id=service_uid)
                risk = run_shared_risk_analyst(symbol=sym, region=reg, user_id=service_uid)

                domains = [fundamentals, valuation, industry, management, news, risk]
                quality_score = _score_quality(domains)
                freshness_score = _score_freshness([d.get("asof_ts") for d in domains if isinstance(d, dict)])

                source_refs: list[dict[str, Any]] = []
                claims_by_domain: dict[str, list[dict[str, Any]]] = {}
                for domain_name, packet in (
                    ("fundamentals", fundamentals),
                    ("valuation", valuation),
                    ("industry", industry),
                    ("management", management),
                    ("news", news),
                    ("risk", risk),
                ):
                    refs = packet.get("evidence_refs") if isinstance(packet.get("evidence_refs"), list) else []
                    source_refs.extend(refs)
                    claims_by_domain[domain_name] = packet.get("claims") if isinstance(packet.get("claims"), list) else []

                # Basic de-dup for source refs.
                dedup: list[dict[str, Any]] = []
                seen: set[str] = set()
                for ref in source_refs:
                    sid = str(ref.get("source_id") or "unknown")
                    if sid in seen:
                        continue
                    seen.add(sid)
                    dedup.append(ref)

                asof_ts = datetime.now(timezone.utc).isoformat()
                packet_row = upsert_shared_symbol_packet(
                    symbol=sym,
                    region=reg,
                    asof_ts=asof_ts,
                    fundamentals=fundamentals,
                    valuation=valuation,
                    industry=industry,
                    management=management,
                    news=news,
                    risk=risk,
                    quality_score=quality_score,
                    freshness_score=freshness_score,
                    source_refs=dedup,
                    claim_summary={
                        "domains": {k: len(v or []) for k, v in claims_by_domain.items()},
                        "total_claims": sum(len(v or []) for v in claims_by_domain.values()),
                    },
                )

                packet_id = str(packet_row.get("packet_id") or "")
                packet_version = int(packet_row.get("version") or 1)

                write_research_packet_version(
                    packet_id=packet_id or uuid.uuid4().hex,
                    symbol=sym,
                    region=reg,
                    packet_version=packet_version,
                    packet_json={
                        "fundamentals": fundamentals,
                        "valuation": valuation,
                        "industry": industry,
                        "management": management,
                        "news": news,
                        "risk": risk,
                        "quality_score": quality_score,
                        "freshness_score": freshness_score,
                    },
                    source_refs_json=dedup,
                )

                for domain_name, claims in claims_by_domain.items():
                    if not claims:
                        continue
                    write_claim_graph(
                        packet_id=packet_id,
                        symbol=sym,
                        region=reg,
                        domain=domain_name,
                        claims=claims,
                    )

                contradictions += _write_contradictions(symbol=sym, region=reg, claims_by_domain=claims_by_domain)
                written += 1
            except Exception as exc:  # noqa: BLE001
                failed.append({"symbol": sym, "error": str(exc)[:240]})

        status = "complete" if not failed else ("partial" if written > 0 else "failed")
        breakdown = {
            "symbols_total": len(seed_symbols),
            "symbols_written": written,
            "symbols_failed": len(failed),
            "contradictions_opened": contradictions,
            "failed": failed[:25],
        }
        finish_shared_packet_run(
            run_id=run_id,
            status=status,
            symbols_written=written,
            error=(failed[0]["error"] if status == "failed" and failed else None),
            breakdown=breakdown,
        )
        return {
            "ok": status in {"complete", "partial"},
            "status": status,
            "run_id": run_id,
            "region": reg,
            "symbols_total": len(seed_symbols),
            "symbols_written": written,
            "symbols_failed": len(failed),
            "contradictions_opened": contradictions,
            "failures": failed[:10],
        }
    except Exception as exc:  # noqa: BLE001
        finish_shared_packet_run(
            run_id=run_id,
            status="failed",
            symbols_written=written,
            error=str(exc)[:500],
            breakdown={"symbols_total": len(seed_symbols), "symbols_written": written, "symbols_failed": len(failed)},
        )
        raise


def get_latest_shared_research_meta(*, region: str | None = None) -> dict[str, Any] | None:
    return latest_shared_research_meta(region=region)
