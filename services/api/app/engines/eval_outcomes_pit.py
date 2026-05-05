from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..migrations import has_table, require_table
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, now_iso, safe_float, ts_bind


def _parse_ts(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _column_exists(conn: Any, table_name: str, column_name: str) -> bool:
    if conn.engine.dialect.name == "sqlite":
        try:
            rows = conn.execute(text(f"PRAGMA table_info({table_name})")).all()
        except Exception:
            return False
        return any(str(r[1]) == column_name for r in rows)
    row = conn.execute(
        text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name=:t AND column_name=:c
            LIMIT 1
            """
        ),
        {"t": table_name, "c": column_name},
    ).first()
    return bool(row)


def _action_bucket(action: Any) -> str:
    a = str(action or "HOLD").strip().upper()
    if a in {"BUY", "SELL", "HOLD"}:
        return a
    return "HOLD"


def _horizon_days(horizon_years: int | None) -> int:
    if horizon_years is None:
        return 63
    if horizon_years <= 1:
        return 21
    if horizon_years <= 3:
        return 63
    return 126


def _horizon_bucket(horizon_years: int | None) -> str:
    if horizon_years is None:
        return "unknown"
    if horizon_years <= 1:
        return "short"
    if horizon_years <= 3:
        return "medium"
    return "long"


def _segment_key(risk_profile: str | None, horizon_years: int | None) -> str:
    risk = str(risk_profile or "").strip().lower() or "unknown"
    return f"risk:{risk}|horizon:{_horizon_bucket(horizon_years)}"


def _last_close_on_or_before(series: list[tuple[datetime, float]], ts: datetime) -> tuple[datetime, float] | None:
    out = None
    for row in series:
        if row[0] <= ts:
            out = row
        else:
            break
    return out


def _first_close_on_or_after(series: list[tuple[datetime, float]], ts: datetime) -> tuple[datetime, float] | None:
    for row in series:
        if row[0] >= ts:
            return row
    return None


def get_latest_outcomes_pit_run(*, region: str | None = None) -> dict[str, Any] | None:
    if not has_table("evaluation_outcomes_pit_runs"):
        return None
    reg = normalize_region(region)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT run_id, region, status, config_json, summary_json, error,
                       created_at, started_at, completed_at, updated_at
                FROM evaluation_outcomes_pit_runs
                WHERE region=:region
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"region": reg},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["config_json"] = loads_json(out.get("config_json"), default={})
    out["summary_json"] = loads_json(out.get("summary_json"), default={})
    return out


def fetch_pit_outcomes(
    *,
    conn: Any,
    region: str,
    recommendation_ids: list[str],
    matured_only: bool = False,
) -> dict[str, dict[str, Any]]:
    if not recommendation_ids or not has_table("evaluation_outcomes_pit"):
        return {}
    ids = [str(x).strip() for x in recommendation_ids if str(x or "").strip()]
    if not ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    mature_true = True
    proxy_false = False
    if conn.engine.dialect.name == "sqlite":
        mature_true = 1
        proxy_false = 0
    # Each chunk runs as its own short-lived query. If Neon drops the
    # SSL connection mid-loop (typical on idle pgbouncer connections),
    # we transparently re-acquire from the pool and retry the chunk.
    # Without this, a single multi-minute backtest sweep would surface
    # `psycopg2.OperationalError: SSL connection has been closed
    # unexpectedly` as a Sentry error and fail the whole eval.
    from psycopg2 import OperationalError as _PgOperationalError  # type: ignore
    from sqlalchemy.exc import OperationalError as _SAOperationalError

    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        binds = ", ".join(f":rid_{j}" for j in range(len(chunk)))
        sql = (
            f"""
            SELECT recommendation_id, region, user_id, symbol, action, risk_profile, horizon_years,
                   horizon_days, segment, created_at, exit_target_ts, entry_ts, exit_ts,
                   entry_px, exit_px, realized_return, outcome_success, outcome_matured, outcome_proxy,
                   confidence, confidence_model_version, source, updated_at
            FROM evaluation_outcomes_pit
            WHERE region=:region
              AND recommendation_id IN ({binds})
            """
        )
        params: dict[str, Any] = {"region": normalize_region(region)}
        for j, rid in enumerate(chunk):
            params[f"rid_{j}"] = rid
        if matured_only:
            sql += " AND outcome_matured = :mature_true"
            sql += " AND COALESCE(outcome_proxy, :proxy_false) = :proxy_false"
            params["mature_true"] = mature_true
            params["proxy_false"] = proxy_false
        try:
            rows = conn.execute(text(sql), params).mappings().all()
        except (_SAOperationalError, _PgOperationalError):
            # Re-acquire from a fresh connection. The caller's `conn`
            # is dead; pull a new one from the pool for this chunk.
            with get_engine().connect() as fresh:
                rows = fresh.execute(text(sql), params).mappings().all()
        for r in rows:
            out[str(r.get("recommendation_id") or "")] = dict(r)
    return out


def run_outcomes_pit_materialization(
    *,
    region: str | None = None,
    max_rows: int = 50000,
    lookback_days: int = 730,
    mature_only: bool = False,
) -> dict[str, Any]:
    require_table("user_recommendations")
    require_table("user_investment_policy")
    require_table("market_price_daily")
    require_table("evaluation_outcomes_pit")
    require_table("evaluation_outcomes_pit_runs")

    reg = normalize_region(region)
    now_dt = datetime.now(timezone.utc)
    run_id = uuid.uuid4().hex
    run_created = now_iso()
    cfg = {
        "region": reg,
        "max_rows": int(max_rows),
        "lookback_days": int(lookback_days),
        "mature_only": bool(mature_only),
    }
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO evaluation_outcomes_pit_runs (
                  run_id, region, status, config_json, summary_json, error,
                  created_at, started_at, completed_at, updated_at
                ) VALUES (
                  :run_id, :region, 'running', {json_bind('config_json')}, {json_bind('summary_json')}, NULL,
                  {ts_bind('created_at')}, {ts_bind('started_at')}, NULL, {ts_bind('updated_at')}
                )
                """
            ),
            {
                "run_id": run_id,
                "region": reg,
                "config_json": dumps_json(cfg),
                "summary_json": dumps_json({}),
                "created_at": run_created,
                "started_at": run_created,
                "updated_at": run_created,
            },
        )

    try:
        with get_engine().connect() as conn:
            since_dt = now_dt - timedelta(days=max(1, int(lookback_days)))
            has_model_col = _column_exists(conn, "user_recommendations", "confidence_model_version")
            model_col = ", confidence_model_version" if has_model_col else ", NULL AS confidence_model_version"
            rows = conn.execute(
                text(
                    f"""
                    SELECT recommendation_id, user_id, symbol, action, confidence, created_at
                           {model_col}
                    FROM user_recommendations
                    WHERE region=:region
                      AND created_at >= :since_ts
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                ),
                {"region": reg, "since_ts": since_dt, "lim": max(100, int(max_rows))},
            ).mappings().all()
            recs = [dict(r) for r in rows]
            if not recs:
                summary = {
                    "region": reg,
                    "scanned": 0,
                    "upserted": 0,
                    "matured": 0,
                    "proxy": 0,
                    "skipped_no_price": 0,
                    "skipped_unmatured": 0,
                    "message": "no_recommendations",
                }
                with get_engine().begin() as conn_w:
                    conn_w.execute(
                        text(
                            f"""
                            UPDATE evaluation_outcomes_pit_runs
                            SET status='complete', summary_json={json_bind('summary_json')},
                                completed_at={ts_bind('completed_at')}, updated_at={ts_bind('updated_at')}
                            WHERE run_id=:run_id
                            """
                        ),
                        {"run_id": run_id, "summary_json": dumps_json(summary), "completed_at": now_iso(), "updated_at": now_iso()},
                    )
                return {"ok": True, "run_id": run_id, "summary": summary}

            users = sorted({str(r.get("user_id") or "") for r in recs if str(r.get("user_id") or "").strip()})
            policy_by_user: dict[str, dict[str, Any]] = {}
            if users:
                binds = ", ".join(f":uid_{i}" for i in range(len(users)))
                pol_rows = conn.execute(
                    text(
                        f"""
                        SELECT user_id, risk_profile, horizon_years
                        FROM user_investment_policy
                        WHERE region=:region
                          AND user_id IN ({binds})
                        """
                    ),
                    {"region": reg, **{f"uid_{i}": uid for i, uid in enumerate(users)}},
                ).mappings().all()
                policy_by_user = {str(r.get("user_id") or ""): dict(r) for r in pol_rows}

            rec_tss = [_parse_ts(r.get("created_at")) for r in recs]
            rec_tss = [x for x in rec_tss if x is not None]
            earliest = (min(rec_tss) - timedelta(days=10)) if rec_tss else (now_dt - timedelta(days=lookback_days + 10))
            symbols = sorted({str(r.get("symbol") or "").upper() for r in recs if str(r.get("symbol") or "").strip()})
            price_by_symbol: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
            for i in range(0, len(symbols), 300):
                chunk = symbols[i : i + 300]
                if not chunk:
                    continue
                binds = ", ".join(f":sym_{j}" for j in range(len(chunk)))
                p_rows = conn.execute(
                    text(
                        f"""
                        SELECT symbol, ts, close
                        FROM market_price_daily
                        WHERE region=:region
                          AND ts >= :start_ts
                          AND symbol IN ({binds})
                        ORDER BY symbol ASC, ts ASC
                        """
                    ),
                    {"region": reg, "start_ts": earliest, **{f"sym_{j}": s for j, s in enumerate(chunk)}},
                ).mappings().all()
                for pr in p_rows:
                    sym = str(pr.get("symbol") or "").upper()
                    ts = _parse_ts(pr.get("ts"))
                    px = safe_float(pr.get("close"))
                    if sym and ts is not None and px is not None:
                        price_by_symbol[sym].append((ts, float(px)))

        payloads: list[dict[str, Any]] = []
        scanned = 0
        skipped_no_price = 0
        skipped_unmatured = 0
        matured = 0
        proxy = 0
        for r in recs:
            scanned += 1
            recommendation_id = str(r.get("recommendation_id") or "").strip()
            created_at = _parse_ts(r.get("created_at"))
            symbol = str(r.get("symbol") or "").upper()
            action = _action_bucket(r.get("action"))
            if not recommendation_id or created_at is None or not symbol:
                skipped_no_price += 1
                continue
            # Skip non-US exchange symbols (e.g. .NS, .BO) when evaluating US region
            if reg == "us" and "." in symbol:
                skipped_no_price += 1
                continue
            policy = policy_by_user.get(str(r.get("user_id") or ""), {})
            try:
                horizon_years = int(policy.get("horizon_years")) if policy.get("horizon_years") is not None else None
            except Exception:
                horizon_years = None
            horizon_days = _horizon_days(horizon_years)
            risk_profile = str(policy.get("risk_profile") or "").strip().lower() or "unknown"
            segment = _segment_key(risk_profile, horizon_years)

            series = price_by_symbol.get(symbol) or []
            entry_row = _last_close_on_or_before(series, created_at) or _first_close_on_or_after(series, created_at)
            exit_target = created_at + timedelta(days=max(1, int(horizon_days)))
            first_matured_exit = _first_close_on_or_after(series, exit_target)
            matured_flag = bool((now_dt >= exit_target) and (first_matured_exit is not None))

            exit_row = first_matured_exit
            proxy_flag = False
            if not exit_row:
                exit_row = _last_close_on_or_before(series, now_dt)
                proxy_flag = True
            if now_dt < exit_target:
                proxy_flag = True

            if not entry_row or not exit_row:
                skipped_no_price += 1
                continue
            if bool(mature_only) and (not matured_flag or proxy_flag):
                skipped_unmatured += 1
                continue

            entry_px = float(entry_row[1])
            exit_px = float(exit_row[1])
            if entry_px <= 0:
                skipped_no_price += 1
                continue

            realized = (exit_px / entry_px) - 1.0
            if action == "BUY":
                outcome_success = realized > 0.0
            elif action == "SELL":
                outcome_success = realized < 0.0
            else:
                outcome_success = abs(realized) <= 0.03

            matured += 1 if matured_flag and not proxy_flag else 0
            proxy += 1 if proxy_flag else 0
            payloads.append(
                {
                    "recommendation_id": recommendation_id,
                    "region": reg,
                    "user_id": str(r.get("user_id") or ""),
                    "symbol": symbol,
                    "action": action,
                    "risk_profile": risk_profile,
                    "horizon_years": horizon_years,
                    "horizon_days": int(horizon_days),
                    "segment": segment,
                    "created_at": created_at.isoformat(),
                    "exit_target_ts": exit_target.isoformat(),
                    "entry_ts": entry_row[0].isoformat(),
                    "exit_ts": exit_row[0].isoformat(),
                    "entry_px": float(entry_px),
                    "exit_px": float(exit_px),
                    "realized_return": float(realized),
                    "outcome_success": bool(outcome_success),
                    "outcome_matured": bool(matured_flag and not proxy_flag),
                    "outcome_proxy": bool(proxy_flag),
                    "confidence": safe_float(r.get("confidence")),
                    "confidence_model_version": str(r.get("confidence_model_version") or "").strip() or None,
                    "source": "materializer_v1",
                    "updated_at": now_iso(),
                }
            )

        if payloads:
            upsert_sql = text(
                f"""
                INSERT INTO evaluation_outcomes_pit (
                  recommendation_id, region, user_id, symbol, action, risk_profile, horizon_years,
                  horizon_days, segment, created_at, exit_target_ts, entry_ts, exit_ts,
                  entry_px, exit_px, realized_return, outcome_success, outcome_matured, outcome_proxy,
                  confidence, confidence_model_version, source, updated_at
                ) VALUES (
                  :recommendation_id, :region, :user_id, :symbol, :action, :risk_profile, :horizon_years,
                  :horizon_days, :segment, {ts_bind('created_at')}, {ts_bind('exit_target_ts')}, {ts_bind('entry_ts')}, {ts_bind('exit_ts')},
                  :entry_px, :exit_px, :realized_return, :outcome_success, :outcome_matured, :outcome_proxy,
                  :confidence, :confidence_model_version, :source, {ts_bind('updated_at')}
                )
                ON CONFLICT(recommendation_id) DO UPDATE SET
                  region=excluded.region,
                  user_id=excluded.user_id,
                  symbol=excluded.symbol,
                  action=excluded.action,
                  risk_profile=excluded.risk_profile,
                  horizon_years=excluded.horizon_years,
                  horizon_days=excluded.horizon_days,
                  segment=excluded.segment,
                  created_at=excluded.created_at,
                  exit_target_ts=excluded.exit_target_ts,
                  entry_ts=excluded.entry_ts,
                  exit_ts=excluded.exit_ts,
                  entry_px=excluded.entry_px,
                  exit_px=excluded.exit_px,
                  realized_return=excluded.realized_return,
                  outcome_success=excluded.outcome_success,
                  outcome_matured=excluded.outcome_matured,
                  outcome_proxy=excluded.outcome_proxy,
                  confidence=excluded.confidence,
                  confidence_model_version=excluded.confidence_model_version,
                  source=excluded.source,
                  updated_at=excluded.updated_at
                """
            )
            with get_engine().begin() as conn:
                for i in range(0, len(payloads), 1000):
                    conn.execute(upsert_sql, payloads[i : i + 1000])

        summary = {
            "region": reg,
            "scanned": int(scanned),
            "upserted": int(len(payloads)),
            "matured": int(matured),
            "proxy": int(proxy),
            "skipped_no_price": int(skipped_no_price),
            "skipped_unmatured": int(skipped_unmatured),
            "lookback_days": int(lookback_days),
            "mature_only": bool(mature_only),
        }
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    f"""
                    UPDATE evaluation_outcomes_pit_runs
                    SET status='complete', summary_json={json_bind('summary_json')},
                        completed_at={ts_bind('completed_at')}, updated_at={ts_bind('updated_at')}
                    WHERE run_id=:run_id
                    """
                ),
                {"run_id": run_id, "summary_json": dumps_json(summary), "completed_at": now_iso(), "updated_at": now_iso()},
            )
        return {"ok": True, "run_id": run_id, "summary": summary}
    except Exception as exc:
        err = str(exc)[:2000]
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    f"""
                    UPDATE evaluation_outcomes_pit_runs
                    SET status='error', error=:error, updated_at={ts_bind('updated_at')}
                    WHERE run_id=:run_id
                    """
                ),
                {"run_id": run_id, "error": err, "updated_at": now_iso()},
            )
        raise
