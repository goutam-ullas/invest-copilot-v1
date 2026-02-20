from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..migrations import require_table
from .research_factory_store import dumps_json, json_bind, now_iso, safe_float, ts_bind


def run_recommendation_eval(
    *,
    region: str | None = None,
    max_rows: int = 2000,
) -> dict[str, Any]:
    require_table("evaluation_runs")
    require_table("evaluation_metrics")
    require_table("user_recommendations")

    reg = (region or "us").strip().lower() or "us"
    eval_id = uuid.uuid4().hex
    now = now_iso()

    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO evaluation_runs (
                  eval_id, eval_type, region, status,
                  config_json, summary_json, error,
                  created_at, started_at, completed_at, updated_at
                ) VALUES (
                  :eval_id, 'recommendation_backtest_proxy', :region, 'running',
                  {json_bind('config_json')}, {json_bind('summary_json')}, NULL,
                  {ts_bind('created_at')}, {ts_bind('started_at')}, NULL, {ts_bind('updated_at')}
                )
                """
            ),
            {
                "eval_id": eval_id,
                "region": reg,
                "config_json": dumps_json({"max_rows": int(max_rows)}),
                "summary_json": dumps_json({}),
                "created_at": now,
                "started_at": now,
                "updated_at": now,
            },
        )

    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT symbol, action, confidence, position_size_pct, target_json, risk_json,
                           data_quality_score, freshness_score, created_at
                    FROM user_recommendations
                    WHERE region=:region
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                ),
                {"region": reg, "lim": max(10, int(max_rows))},
            ).mappings().all()

        total = len(rows)
        if total == 0:
            summary = {"total": 0, "message": "no_recommendations"}
            with get_engine().begin() as conn:
                conn.execute(
                    text(
                        f"""
                        UPDATE evaluation_runs
                        SET status='complete', summary_json={json_bind('summary_json')},
                            completed_at={ts_bind('completed_at')}, updated_at={ts_bind('updated_at')}
                        WHERE eval_id=:eval_id
                        """
                    ),
                    {"eval_id": eval_id, "summary_json": dumps_json(summary), "completed_at": now_iso(), "updated_at": now_iso()},
                )
            return {"ok": True, "eval_id": eval_id, "summary": summary}

        buckets: dict[str, list[float]] = defaultdict(list)
        weighted_edge = 0.0
        edge_den = 0.0

        for r in rows:
            target = r.get("target_json")
            if isinstance(target, str):
                try:
                    import json

                    target = json.loads(target)
                except Exception:
                    target = {}
            if not isinstance(target, dict):
                target = {}

            base = safe_float(target.get("target_base"))
            low = safe_float(target.get("target_low"))
            high = safe_float(target.get("target_high"))
            span = None
            if low is not None and high is not None:
                span = max(0.0, high - low)
            proxy_edge = safe_float(r.get("confidence"), 0.0) or 0.0
            if span is not None and span > 0:
                proxy_edge = proxy_edge * min(1.0, span / max(1.0, abs(base or span)))

            dq = safe_float(r.get("data_quality_score"), 50.0) or 50.0
            fr = safe_float(r.get("freshness_score"), 50.0) or 50.0
            cohort = "high_quality" if dq >= 70 and fr >= 70 else ("medium_quality" if dq >= 50 else "low_quality")
            buckets[cohort].append(proxy_edge)

            w = safe_float(r.get("position_size_pct"), 0.0) or 0.0
            weighted_edge += proxy_edge * max(0.0, w)
            edge_den += max(0.0, w)

        summary = {
            "total": total,
            "weighted_proxy_edge": round(weighted_edge / edge_den, 6) if edge_den > 0 else None,
            "cohorts": {k: {"count": len(v), "avg_proxy_edge": round(sum(v) / len(v), 6) if v else None} for k, v in buckets.items()},
        }

        with get_engine().begin() as conn:
            for cohort, vals in buckets.items():
                conn.execute(
                    text(
                        f"""
                        INSERT INTO evaluation_metrics (
                          metric_id, eval_id, cohort, symbol, metric_name, metric_value, metric_json, created_at
                        ) VALUES (
                          :metric_id, :eval_id, :cohort, NULL, 'avg_proxy_edge', :metric_value, {json_bind('metric_json')}, {ts_bind('created_at')}
                        )
                        """
                    ),
                    {
                        "metric_id": uuid.uuid4().hex,
                        "eval_id": eval_id,
                        "cohort": cohort,
                        "metric_value": (sum(vals) / len(vals)) if vals else None,
                        "metric_json": dumps_json({"count": len(vals)}),
                        "created_at": now_iso(),
                    },
                )

            conn.execute(
                text(
                    f"""
                    UPDATE evaluation_runs
                    SET status='complete', summary_json={json_bind('summary_json')},
                        completed_at={ts_bind('completed_at')}, updated_at={ts_bind('updated_at')}
                    WHERE eval_id=:eval_id
                    """
                ),
                {
                    "eval_id": eval_id,
                    "summary_json": dumps_json(summary),
                    "completed_at": now_iso(),
                    "updated_at": now_iso(),
                },
            )

        return {"ok": True, "eval_id": eval_id, "summary": summary}
    except Exception as exc:  # noqa: BLE001
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    f"""
                    UPDATE evaluation_runs
                    SET status='failed', error=:error,
                        completed_at={ts_bind('completed_at')}, updated_at={ts_bind('updated_at')}
                    WHERE eval_id=:eval_id
                    """
                ),
                {
                    "eval_id": eval_id,
                    "error": str(exc)[:500],
                    "completed_at": now_iso(),
                    "updated_at": now_iso(),
                },
            )
        raise


def get_latest_recommendation_eval(*, region: str | None = None) -> dict[str, Any] | None:
    require_table("evaluation_runs")
    reg = (region or "us").strip().lower() or "us"
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM evaluation_runs
                WHERE eval_type='recommendation_backtest_proxy' AND region=:region
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"region": reg},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    import json

    for key in ("config_json", "summary_json"):
        val = out.get(key)
        if isinstance(val, str):
            try:
                out[key] = json.loads(val)
            except Exception:
                out[key] = {}
    return out
