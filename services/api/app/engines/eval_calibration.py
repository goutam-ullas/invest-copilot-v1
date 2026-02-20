from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..migrations import require_table
from .research_factory_store import dumps_json, json_bind, now_iso, safe_float, ts_bind


def run_calibration_eval(*, region: str | None = None, max_rows: int = 3000) -> dict[str, Any]:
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
                  :eval_id, 'calibration_proxy', :region, 'running',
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
                    SELECT symbol, action, confidence, data_quality_score, freshness_score, target_json
                    FROM user_recommendations
                    WHERE region=:region
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                ),
                {"region": reg, "lim": max(20, int(max_rows))},
            ).mappings().all()

        if not rows:
            summary = {"total": 0, "calibration_error": None}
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
                    {
                        "eval_id": eval_id,
                        "summary_json": dumps_json(summary),
                        "completed_at": now_iso(),
                        "updated_at": now_iso(),
                    },
                )
            return {"ok": True, "eval_id": eval_id, "summary": summary}

        import json

        errs: list[float] = []
        by_bucket: dict[str, dict[str, float]] = {
            "0.0-0.4": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
            "0.4-0.6": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
            "0.6-0.8": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
            "0.8-1.0": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
        }

        for r in rows:
            conf = max(0.01, min(0.99, safe_float(r.get("confidence"), 0.5) or 0.5))
            dq = safe_float(r.get("data_quality_score"), 50.0) or 50.0
            fr = safe_float(r.get("freshness_score"), 50.0) or 50.0
            action = str(r.get("action") or "HOLD").upper()

            t = r.get("target_json")
            if isinstance(t, str):
                try:
                    t = json.loads(t)
                except Exception:
                    t = {}
            if not isinstance(t, dict):
                t = {}

            upside = safe_float(t.get("upside_pct"))
            if upside is None:
                low = safe_float(t.get("target_low"))
                base = safe_float(t.get("target_base"))
                if low is not None and base is not None and low > 0:
                    upside = (base - low) / low

            # proxy outcome: higher when action aligns with risk/quality and upside sign
            outcome = 0.5
            if action == "BUY":
                outcome = 0.55 + (0.15 if (upside or 0.0) > 0.10 else 0.0)
            elif action == "SELL":
                outcome = 0.45 + (0.15 if (upside or 0.0) < 0.00 else 0.0)
            else:
                outcome = 0.50
            outcome += (dq - 50.0) / 500.0
            outcome += (fr - 50.0) / 600.0
            outcome = max(0.01, min(0.99, outcome))

            errs.append(abs(conf - outcome))

            if conf < 0.4:
                bucket = "0.0-0.4"
            elif conf < 0.6:
                bucket = "0.4-0.6"
            elif conf < 0.8:
                bucket = "0.6-0.8"
            else:
                bucket = "0.8-1.0"

            b = by_bucket[bucket]
            b["count"] += 1.0
            b["mean_pred"] += conf
            b["mean_outcome"] += outcome

        for b in by_bucket.values():
            c = b["count"]
            if c > 0:
                b["mean_pred"] = b["mean_pred"] / c
                b["mean_outcome"] = b["mean_outcome"] / c

        cal_error = sum(errs) / len(errs)
        summary = {
            "total": len(rows),
            "calibration_error": round(cal_error, 6),
            "buckets": by_bucket,
        }

        with get_engine().begin() as conn:
            conn.execute(
                text(
                    f"""
                    INSERT INTO evaluation_metrics (
                      metric_id, eval_id, cohort, symbol, metric_name, metric_value, metric_json, created_at
                    ) VALUES (
                      :metric_id, :eval_id, 'all', NULL, 'calibration_error', :metric_value, {json_bind('metric_json')}, {ts_bind('created_at')}
                    )
                    """
                ),
                {
                    "metric_id": uuid.uuid4().hex,
                    "eval_id": eval_id,
                    "metric_value": cal_error,
                    "metric_json": dumps_json(by_bucket),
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


def get_latest_calibration_eval(*, region: str | None = None) -> dict[str, Any] | None:
    require_table("evaluation_runs")
    reg = (region or "us").strip().lower() or "us"
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM evaluation_runs
                WHERE eval_type='calibration_proxy' AND region=:region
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
