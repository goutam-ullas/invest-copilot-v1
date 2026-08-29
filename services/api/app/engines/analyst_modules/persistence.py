from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import text

from ...db import get_engine


def _resolve_industry(symbol: str, conn) -> str | None:
    """Resolve a symbol's GICS industry-group for `analyst_research.industry`.

    Cascade (cheapest first; each falls back gracefully on miss/error):
      1. Most recent existing `analyst_research` row with industry IS NOT NULL
         — covers the steady state where a prior LA run or the one-time
         backfill (`scripts/backfill_analyst_research_industry.py`) populated
         the row. Industry is stable across LA refreshes so carry-forward is
         correct by construction.
      2. `symbol_enrichment.industry` — covers the cold-start case where no
         prior `analyst_research` row has industry yet; the same backfill
         script populates this table from FMP/Finnhub.

    Phase 3 calibrator (`assumptions_researcher._lookup_industry_growth_anchor`)
    queries `analyst_research.industry` to resolve the symbol → industry →
    `industry_outlook` chain. Without this resolution the LA write path
    silently breaks the calibrator's industry anchor for every freshly
    written row.

    Never raises; returns None when both sources miss.
    """
    # Each lookup runs inside a SAVEPOINT (begin_nested) so a query failure
    # — e.g. `symbol_enrichment` not existing in this DB, or a column-type
    # mismatch — does not poison the outer transaction and abort the
    # primary `analyst_research` INSERT downstream. Without this, the
    # Python try/except still leaves Postgres in `InFailedSqlTransaction`
    # state and the parent write fails with `current transaction is
    # aborted, commands ignored until end of transaction block`.
    try:
        with conn.begin_nested():
            row = conn.execute(
                text(
                    "SELECT industry FROM analyst_research "
                    "WHERE symbol = :sym AND industry IS NOT NULL "
                    "ORDER BY run_ts DESC LIMIT 1"
                ),
                {"sym": symbol},
            ).fetchone()
            if row and row[0]:
                cleaned = str(row[0]).strip()
                if cleaned:
                    return cleaned
    except Exception:
        pass

    try:
        with conn.begin_nested():
            row = conn.execute(
                text(
                    "SELECT industry FROM symbol_enrichment "
                    "WHERE symbol = :sym AND industry IS NOT NULL LIMIT 1"
                ),
                {"sym": symbol},
            ).fetchone()
            if row and row[0]:
                cleaned = str(row[0]).strip()
                if cleaned:
                    return cleaned
    except Exception:
        pass

    return None


def write_research(
    *,
    run_ts: datetime,
    screener_run_ts: datetime,
    symbol: str,
    region: str | None,
    user_id: str | None,
    view: str,
    conviction: int,
    score: float | None,
    thesis: str,
    risks: str,
    checklist_json: dict[str, Any],
    evidence_ids: list[int],
    price_snapshot: dict[str, Any] | None,
    target_range: dict[str, Any] | None,
    upside_pct: float | None,
    why_now: str | None,
    sources_used: str,
    model_version: str,
    insight: str | None,
    sanitize_pg_text: Callable[[str | None], str | None],
    sanitize_obj: Callable[[Any], Any],
    json_safe: Callable[[Any], Any],
    safe_float: Callable[[Any], float | None],
    valuation_rank: int | None = None,
    industry: str | None = None,
    # The required-path percentile, with the two identifiers that make it
    # interpretable. Deliberately NOT folded into valuation_rank: the two point
    # in opposite directions (high rank = attractive, high percentile =
    # demanding) and measure different things.
    required_growth_pctile: float | None = None,
    cohort_snapshot_id: str | None = None,
    kernel_id: str | None = None,
) -> None:
    thesis_s = sanitize_pg_text(thesis) or ""
    risks_s = sanitize_pg_text(risks) or ""
    insight_s = sanitize_pg_text(insight)

    checklist_obj = sanitize_obj(json_safe(checklist_json)) or {}
    thesis_json_obj = sanitize_obj(json_safe({"checklist": checklist_json})) or {"checklist": {}}
    eids_obj = sanitize_obj(json_safe(evidence_ids)) or []

    industry_clean = sanitize_pg_text(industry) if industry else None

    payload: dict[str, Any] = {
        "run_ts": run_ts,
        "srt": screener_run_ts,
        "sym": symbol,
        "region": region,
        "user_id": user_id,
        "sources_used": sources_used,
        "thesis": thesis_s,
        "risks": risks_s,
        "view": view,
        "conviction": int(conviction),
        "notes": None,
        "thesis_json": json.dumps(thesis_json_obj, ensure_ascii=True),
        "eids": json.dumps(eids_obj, ensure_ascii=True),
        "confidence": None,
        "confidence_reason": None,
        "model_version": model_version,
        "insight": insight_s,
        "checklist": json.dumps(checklist_obj, ensure_ascii=True),
        "price_snapshot": json.dumps(json_safe(price_snapshot), ensure_ascii=True),
        "target_range": json.dumps(json_safe(target_range or {}), ensure_ascii=True),
        "upside_pct": safe_float(upside_pct),
        "why_now": sanitize_pg_text(why_now) if why_now else None,
        "valuation_rank": int(valuation_rank) if valuation_rank is not None else None,
        "required_growth_pctile": safe_float(required_growth_pctile),
        "cohort_snapshot_id": sanitize_pg_text(cohort_snapshot_id),
        "kernel_id": sanitize_pg_text(kernel_id),
        "industry": industry_clean,
    }

    sql = """
      INSERT INTO analyst_research (
        run_ts,
        screener_run_ts,
        symbol,
        region,
        user_id,
        sources_used,
        thesis,
        risks,
        view,
        conviction,
        notes,
        thesis_json,
        evidence_ids,
        confidence,
        confidence_reason,
        model_version,
        insight,
        checklist_json,
        price_snapshot,
        target_range,
        upside_pct,
        why_now,
        valuation_rank,
        required_growth_pctile,
        cohort_snapshot_id,
        kernel_id,
        industry
      )
      VALUES (
        :run_ts,
        :srt,
        :sym,
        :region,
        :user_id,
        :sources_used,
        :thesis,
        :risks,
        :view,
        :conviction,
        :notes,
        CAST(:thesis_json AS jsonb),
        CAST(:eids AS jsonb),
        :confidence,
        :confidence_reason,
        :model_version,
        :insight,
        CAST(:checklist AS jsonb),
        CAST(:price_snapshot AS jsonb),
        CAST(:target_range AS jsonb),
        :upside_pct,
        :why_now,
        :valuation_rank,
        :required_growth_pctile,
        :cohort_snapshot_id,
        :kernel_id,
        :industry
      )
      ON CONFLICT (run_ts, symbol) DO UPDATE SET
        screener_run_ts = EXCLUDED.screener_run_ts,
        region = EXCLUDED.region,
        user_id = EXCLUDED.user_id,
        sources_used = EXCLUDED.sources_used,
        thesis = EXCLUDED.thesis,
        risks = EXCLUDED.risks,
        view = EXCLUDED.view,
        conviction = EXCLUDED.conviction,
        notes = EXCLUDED.notes,
        thesis_json = EXCLUDED.thesis_json,
        evidence_ids = EXCLUDED.evidence_ids,
        confidence = EXCLUDED.confidence,
        confidence_reason = EXCLUDED.confidence_reason,
        model_version = EXCLUDED.model_version,
        insight = EXCLUDED.insight,
        checklist_json = EXCLUDED.checklist_json,
        price_snapshot = EXCLUDED.price_snapshot,
        target_range = EXCLUDED.target_range,
        upside_pct = EXCLUDED.upside_pct,
        why_now = EXCLUDED.why_now,
        valuation_rank = EXCLUDED.valuation_rank,
        required_growth_pctile = EXCLUDED.required_growth_pctile,
        cohort_snapshot_id = EXCLUDED.cohort_snapshot_id,
        kernel_id = EXCLUDED.kernel_id,
        industry = COALESCE(EXCLUDED.industry, analyst_research.industry)
    """

    with get_engine().begin() as conn:
        # Resolve industry inside the same connection as the write so the
        # carry-forward lookup sees the freshest state. The cascade prefers
        # a prior `analyst_research` row, then `symbol_enrichment` — the
        # backfill script populates both, so actively-covered symbols
        # always resolve.
        if payload["industry"] is None:
            resolved = _resolve_industry(symbol, conn)
            if resolved:
                payload["industry"] = sanitize_pg_text(resolved)
        conn.execute(text(sql), payload)
        # Analysis packet is a precomputed serving row for fast consumer retrieval.
        # Keep this best-effort and non-blocking to preserve core research writes.
        # IMPORTANT: Use a SAVEPOINT (begin_nested) so that if this INSERT fails,
        # the PostgreSQL transaction is rolled back to the savepoint — NOT the
        # entire transaction. Without this, a failed INSERT poisons the whole
        # transaction and the primary analyst_research write gets rolled back too.
        try:
            with conn.begin_nested():
                conn.execute(
                    text(
                        """
                        INSERT INTO analyst_analysis_packets (
                          packet_id, run_ts, screener_run_ts, symbol, user_id, region,
                          view, conviction, score, thesis, risks, why_now,
                          checklist_json, evidence_ids, price_snapshot, target_range, upside_pct, updated_at
                        )
                        VALUES (
                          :packet_id, :run_ts, :srt, :sym, :user_id, :region,
                          :view, :conviction, :score, :thesis, :risks, :why_now,
                          CAST(:checklist AS jsonb), CAST(:eids AS jsonb), CAST(:price_snapshot AS jsonb),
                          CAST(:target_range AS jsonb), :upside_pct, now()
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
                    {
                        "packet_id": uuid.uuid4().hex,
                        "run_ts": run_ts,
                        "srt": screener_run_ts,
                        "sym": symbol,
                        "user_id": user_id,
                        "region": region or "us",
                        "view": view,
                        "conviction": int(conviction),
                        "score": safe_float(score),
                        "thesis": thesis_s,
                        "risks": risks_s,
                        "why_now": sanitize_pg_text(why_now) if why_now else None,
                        "checklist": json.dumps(checklist_obj, ensure_ascii=True),
                        "eids": json.dumps(eids_obj, ensure_ascii=True),
                        "price_snapshot": json.dumps(json_safe(price_snapshot), ensure_ascii=True),
                        "target_range": json.dumps(json_safe(target_range or {}), ensure_ascii=True),
                        "upside_pct": safe_float(upside_pct),
                    },
                )
        except Exception:
            pass


def write_rankings(
    *,
    run_ts: datetime,
    screener_run_ts: datetime,
    region: str | None,
    user_id: str | None,
    rows: list[Any],
    config_snapshot: dict[str, Any],
    price_snapshot_map: dict[str, dict[str, Any] | None] | None,
    target_range_map: dict[str, dict[str, Any] | None] | None,
    upside_map: dict[str, float | None] | None,
    why_now_map: dict[str, str | None] | None,
    debate_map: dict[str, dict[str, Any]] | None = None,
    sources_used_default: str,
    sanitize_pg_text: Callable[[str | None], str | None],
    sanitize_obj: Callable[[Any], Any],
    json_safe: Callable[[Any], Any],
    safe_float: Callable[[Any], float | None],
) -> None:
    cfg_obj = sanitize_obj(json_safe(config_snapshot)) or {}
    cfg_json = json.dumps(cfg_obj, ensure_ascii=True)

    with get_engine().begin() as conn:
        for idx, r in enumerate(rows, start=1):
            checklist_obj = sanitize_obj(json_safe(r.checklist)) or {}
            eids_obj = sanitize_obj(json_safe(r.evidence_ids)) or []

            explanation_short = sanitize_pg_text((r.explanation_short or "")[:400]) or ""

            # Extract debate fields for this symbol (if available)
            _debate = (debate_map or {}).get(r.symbol) or {}
            _adj = _debate.get("adjudication") or {}
            _prob_bull = safe_float(_debate.get("probability_bull") or _adj.get("probability_bull"))
            _primary_risk = sanitize_pg_text(str(_adj.get("primary_risk", "")))[:500] if _adj.get("primary_risk") else None
            _key_dis = _adj.get("key_disagreements")
            _key_dis_json = json.dumps(_key_dis, ensure_ascii=True) if isinstance(_key_dis, list) else None

            payload: dict[str, Any] = {
                "run_ts": run_ts,
                "srt": screener_run_ts,
                "sym": r.symbol,
                "region": region,
                "user_id": user_id,
                "rank": int(idx),
                "analyst_view": sanitize_pg_text(r.view) or r.view,
                "conviction": int(r.conviction),
                "analyst_score": float(r.score),
                "explanation_short": explanation_short,
                "eids": json.dumps(eids_obj, ensure_ascii=True),
                "sources_used": sanitize_pg_text(r.sources_used or sources_used_default) or sources_used_default,
                "cfg": cfg_json,
                "checklist": json.dumps(checklist_obj, ensure_ascii=True),
                "price_snapshot": json.dumps(json_safe((price_snapshot_map or {}).get(r.symbol)), ensure_ascii=True),
                "target_range": json.dumps(json_safe((target_range_map or {}).get(r.symbol) or {}), ensure_ascii=True),
                "upside_pct": safe_float((upside_map or {}).get(r.symbol)),
                "why_now": sanitize_pg_text((why_now_map or {}).get(r.symbol)) if (why_now_map or {}).get(r.symbol) else None,
                "probability_bull": _prob_bull,
                "primary_risk": _primary_risk,
                "key_disagreements": _key_dis_json,
            }

            sql = """
              INSERT INTO analyst_rankings (
                run_ts,
                screener_run_ts,
                symbol,
                region,
                user_id,
                rank,
                analyst_view,
                conviction,
                analyst_score,
                explanation_short,
                evidence_ids,
                sources_used,
                config_snapshot,
                checklist_json,
                price_snapshot,
                target_range,
                upside_pct,
                why_now,
                probability_bull,
                primary_risk,
                key_disagreements
              )
              VALUES (
                :run_ts,
                :srt,
                :sym,
                :region,
                :user_id,
                :rank,
                :analyst_view,
                :conviction,
                :analyst_score,
                :explanation_short,
                CAST(:eids AS jsonb),
                :sources_used,
                CAST(:cfg AS jsonb),
                CAST(:checklist AS jsonb),
                CAST(:price_snapshot AS jsonb),
                CAST(:target_range AS jsonb),
                :upside_pct,
                :why_now,
                :probability_bull,
                :primary_risk,
                :key_disagreements
              )
              ON CONFLICT (run_ts, symbol) DO UPDATE SET
                screener_run_ts = EXCLUDED.screener_run_ts,
                region = EXCLUDED.region,
                user_id = EXCLUDED.user_id,
                rank = EXCLUDED.rank,
                analyst_view = EXCLUDED.analyst_view,
                conviction = EXCLUDED.conviction,
                analyst_score = EXCLUDED.analyst_score,
                explanation_short = EXCLUDED.explanation_short,
                evidence_ids = EXCLUDED.evidence_ids,
                sources_used = EXCLUDED.sources_used,
                config_snapshot = EXCLUDED.config_snapshot,
                checklist_json = EXCLUDED.checklist_json,
                price_snapshot = EXCLUDED.price_snapshot,
                target_range = EXCLUDED.target_range,
                upside_pct = EXCLUDED.upside_pct,
                why_now = EXCLUDED.why_now,
                probability_bull = EXCLUDED.probability_bull,
                primary_risk = EXCLUDED.primary_risk,
                key_disagreements = EXCLUDED.key_disagreements
            """
            conn.execute(text(sql), payload)
