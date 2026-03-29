from __future__ import annotations
import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text

from ..db import get_engine
from ..core.user_scope import normalize_user_id

log = logging.getLogger(__name__)

def _now_utc():
    return datetime.now(timezone.utc)

def _table_has_column(table: str, column: str) -> bool:
    engine = get_engine()
    with engine.connect() as conn:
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

def _get_active_screener_config() -> dict[str, Any]:
    engine = get_engine()
    with engine.connect() as conn:
        r = conn.execute(text("SELECT * FROM screener_config WHERE id=1")).mappings().first()
    return dict(r) if r else {}

def _latest_analyst_run_ts(region: str | None = None, user_id: str | None = None) -> Optional[str]:
    engine = get_engine()
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    where: list[str] = []
    params: dict[str, Any] = {}
    if region and has_region:
        where.append("region = :region")
        params["region"] = region
    if has_user and user_id:
        where.append("user_id = :user_id")
        params["user_id"] = normalize_user_id(user_id)
    sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings"
    if where:
        sql += " WHERE " + " AND ".join(where)
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().first()
    return str(r["run_ts"]) if r and r["run_ts"] else None

def _latest_screener_run_ts(region: str | None = None, user_id: str | None = None) -> Optional[str]:
    engine = get_engine()
    has_region = _table_has_column("screen_results", "region")
    has_user = _table_has_column("screen_results", "user_id")
    where: list[str] = []
    params: dict[str, Any] = {}
    if region and has_region:
        where.append("region = :region")
        params["region"] = region
    if has_user and user_id:
        where.append("user_id = :user_id")
        params["user_id"] = normalize_user_id(user_id)
    sql = "SELECT MAX(run_ts) AS run_ts FROM screen_results"
    if where:
        sql += " WHERE " + " AND ".join(where)
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().first()
    return str(r["run_ts"]) if r and r["run_ts"] else None

def run_reallocator_latest(
    account_uuid: str | None = None,
    user_id: str | None = None,
    region: str | None = None,
) -> dict[str, Any]:
    """
    Contract:
    - Portfolio-aware scenarios, not trades.
    - Strategy-aligned via screener_config snapshot.
    - Prefer analyst_rankings (evidence-gated) over screener-only picks.
    """
    run_ts = _now_utc()
    engine = get_engine()

    scope_user_id = normalize_user_id(user_id) if user_id else None
    cfg = _get_active_screener_config()
    policy_snapshot = {
        "screener_config": cfg,
        "constraints": {
            "max_single_position_weight": 0.12,
            "max_turnover_weight": 0.25,
            "notes": "Defaults; make user-configurable later.",
        },
        "inputs": {
            "account_uuid": account_uuid,
            "user_id": scope_user_id,
            "region": region,
        }
    }

    # Load current holdings
    # If your table uses a different key than account_uuid/user_id, adjust here.
    sql_pos = text("""
        SELECT symbol, quantity, market_value, weight
        FROM portfolio_positions
        WHERE (:account_uuid IS NULL OR account_uuid = :account_uuid)
          AND (:user_id IS NULL OR user_id = :user_id)
        ORDER BY COALESCE(weight, 0) DESC
    """)
    with engine.connect() as conn:
        holdings = conn.execute(sql_pos, {"account_uuid": account_uuid, "user_id": scope_user_id}).mappings().all()
    holdings = [dict(h) for h in holdings]

    if not holdings:
        return {"ok": False, "error": "No portfolio_positions found for that account/user."}

    # Candidate buys: prefer analyst_rankings (already excludes no-filings)
    analyst_run_ts = _latest_analyst_run_ts(region=region, user_id=scope_user_id)
    buys: list[dict[str, Any]] = []
    source_mode = "analyst_rankings" if analyst_run_ts else "screen_results"

    if analyst_run_ts:
        has_analyst_region = _table_has_column("analyst_rankings", "region")
        has_analyst_user = _table_has_column("analyst_rankings", "user_id")
        where_parts = ["run_ts = :run_ts"]
        params: dict[str, Any] = {"run_ts": analyst_run_ts}
        if region and has_analyst_region:
            where_parts.append("region = :region")
            params["region"] = region
        if has_analyst_user and scope_user_id:
            where_parts.append("user_id = :user_id")
            params["user_id"] = scope_user_id
        sql_buys = text("""
            SELECT symbol, rank, analyst_score, analyst_view, conviction, explanation_short
            FROM analyst_rankings
            WHERE """ + " AND ".join(where_parts) + """
            ORDER BY rank ASC
            LIMIT 20
        """)
        with engine.connect() as conn:
            buys = conn.execute(sql_buys, params).mappings().all()
        buys = [dict(b) for b in buys]
    else:
        screener_run_ts = _latest_screener_run_ts(region=region, user_id=scope_user_id)
        if screener_run_ts:
            has_screen_region = _table_has_column("screen_results", "region")
            has_screen_user = _table_has_column("screen_results", "user_id")
            where_parts = ["run_ts = :run_ts"]
            params: dict[str, Any] = {"run_ts": screener_run_ts}
            if region and has_screen_region:
                where_parts.append("region = :region")
                params["region"] = region
            if has_screen_user and scope_user_id:
                where_parts.append("user_id = :user_id")
                params["user_id"] = scope_user_id
            sql_buys2 = text("""
                SELECT symbol, score_total, risk_band, mode_label
                FROM screen_results
                WHERE """ + " AND ".join(where_parts) + """
                ORDER BY score_total DESC
                LIMIT 20
            """)
            with engine.connect() as conn:
                buys = conn.execute(sql_buys2, params).mappings().all()
            buys = [dict(b) for b in buys]

    # Very simple scenario logic (professional version comes next):
    # - Identify exits: largest weights that are not in top buy list
    buy_syms = {b["symbol"] for b in buys if b.get("symbol")}
    exits = [h for h in holdings if h.get("symbol") and h["symbol"] not in buy_syms][:5]

    # Pair exits with top buys (excluding existing holdings)
    held_syms = {h["symbol"] for h in holdings}
    buy_new = [b for b in buys if b.get("symbol") and b["symbol"] not in held_syms][:5]

    proposals = []
    for i in range(min(len(exits), len(buy_new))):
        proposals.append(
            {
                "type": "swap",
                "reduce": {"symbol": exits[i]["symbol"], "suggest_delta_weight": 0.03},
                "increase": {"symbol": buy_new[i]["symbol"], "suggest_delta_weight": 0.03},
                "reason": f"Rotate from non-top candidate into higher-ranked ({source_mode}) idea.",
            }
        )

    warnings = []
    if source_mode == "screen_results":
        warnings.append("Analyst rankings not available; using screener-only candidates.")
    if not proposals:
        warnings.append("No clear swap proposals produced; portfolio may already align with top candidates.")

    proposals_json = {
        "source_mode": source_mode,
        "analyst_run_ts": analyst_run_ts,
        "holdings_count": len(holdings),
        "buy_candidates": buys[:10],
        "exit_candidates": exits,
        "scenarios": proposals,
    }

    # Write summary
    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO reallocation_summary
                  (run_ts, account_uuid, user_id,
                   policy_snapshot, proposals_json, warnings_json,
                   exit_count, buy_count, proposals_count,
                   confidence, confidence_reason, created_at)
                VALUES
                  (:run_ts, :account_uuid, :user_id,
                   :policy_snapshot::jsonb, :proposals_json::jsonb, :warnings_json::jsonb,
                   :exit_count, :buy_count, :proposals_count,
                   :confidence, :confidence_reason, now())
            """),
            {
                "run_ts": run_ts,
                "account_uuid": account_uuid,
                "user_id": scope_user_id,
                "policy_snapshot": json.dumps(policy_snapshot),
                "proposals_json": json.dumps(proposals_json),
                "warnings_json": json.dumps(warnings),
                "exit_count": len(exits),
                "buy_count": len(buy_new),
                "proposals_count": len(proposals),
                "confidence": 60 if source_mode == "analyst_rankings" else 40,
                "confidence_reason": "Uses analyst-ranked (filings-grounded) candidates." if source_mode == "analyst_rankings"
                                      else "Screener-only; analyst not available.",
            },
        )

    log.info("Reallocator complete: account_uuid=%s source=%s proposals=%s", account_uuid, source_mode, len(proposals))

    return {"ok": True, "run_ts": run_ts.isoformat(), "source_mode": source_mode, "proposals_count": len(proposals)}
