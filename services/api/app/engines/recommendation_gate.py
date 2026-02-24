from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import require_table
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, now_iso, safe_float, ts_bind


def run_recommendation_gate(
    *,
    run_id: str,
    user_id: str | None,
    region: str | None = None,
    min_confidence: float = 0.55,
    min_freshness_score: float = 45.0,
    min_data_quality_score: float = 50.0,
    min_evidence_refs: int = 2,
) -> dict[str, Any]:
    require_table("user_recommendations")
    require_table("recommendation_gate_audit")

    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT recommendation_id, symbol, confidence, data_quality_score, freshness_score,
                       evidence_refs_json, action, status,
                       target_json, risk_json, industry_context_json, management_context_json, thesis
                FROM user_recommendations
                WHERE run_id=:run_id AND user_id=:user_id AND region=:region
                ORDER BY confidence DESC NULLS LAST, symbol ASC
                """
            ),
            {"run_id": run_id, "user_id": uid, "region": reg},
        ).mappings().all()

    checks: list[dict[str, Any]] = []
    passed_symbols: list[str] = []
    failed_symbols: list[str] = []

    for row in rows:
        evidence_refs = loads_json(row.get("evidence_refs_json"), default=[])
        evidence_count = len(evidence_refs) if isinstance(evidence_refs, list) else 0
        confidence = safe_float(row.get("confidence"), 0.0) or 0.0
        freshness = safe_float(row.get("freshness_score"), 0.0) or 0.0
        quality = safe_float(row.get("data_quality_score"), 0.0) or 0.0
        target = loads_json(row.get("target_json"), default={})
        risk = loads_json(row.get("risk_json"), default={})
        industry = loads_json(row.get("industry_context_json"), default={})
        management = loads_json(row.get("management_context_json"), default={})
        thesis = str(row.get("thesis") or "").strip()

        reasons: list[str] = []
        if confidence < float(min_confidence):
            reasons.append("low_confidence")
        if freshness < float(min_freshness_score):
            reasons.append("stale_packet")
        if quality < float(min_data_quality_score):
            reasons.append("low_data_quality")
        if evidence_count < int(min_evidence_refs):
            reasons.append("insufficient_evidence")
        if not isinstance(target, dict) or not target:
            reasons.append("missing_target_packet")
        if not isinstance(risk, dict) or not risk:
            reasons.append("missing_risk_packet")
        if not isinstance(industry, dict) or not industry:
            reasons.append("missing_industry_packet")
        if not isinstance(management, dict) or not management:
            reasons.append("missing_management_packet")
        if not thesis:
            reasons.append("missing_thesis")

        passed = len(reasons) == 0
        checks.append(
            {
                "recommendation_id": row.get("recommendation_id"),
                "symbol": row.get("symbol"),
                "passed": passed,
                "reasons": reasons,
                "confidence": confidence,
                "freshness_score": freshness,
                "data_quality_score": quality,
                "evidence_count": evidence_count,
            }
        )
        if passed:
            passed_symbols.append(str(row.get("symbol") or ""))
        else:
            failed_symbols.append(str(row.get("symbol") or ""))

    # Run-level gate pass is kept for ops audit, but publication is row-level.
    # This avoids all-or-nothing collapse where one failing row blocks all others.
    overall_pass = bool(rows) and len(failed_symbols) == 0
    now = now_iso()

    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO recommendation_gate_audit (
                  audit_id, run_id, user_id, region, passed,
                  reasons_json, thresholds_json, metrics_json, created_at
                ) VALUES (
                  :audit_id, :run_id, :user_id, :region, :passed,
                  {json_bind('reasons_json')}, {json_bind('thresholds_json')}, {json_bind('metrics_json')}, {ts_bind('created_at')}
                )
                ON CONFLICT (run_id, user_id, region) DO UPDATE SET
                  passed = EXCLUDED.passed,
                  reasons_json = EXCLUDED.reasons_json,
                  thresholds_json = EXCLUDED.thresholds_json,
                  metrics_json = EXCLUDED.metrics_json,
                  created_at = EXCLUDED.created_at
                """
            ),
            {
                "audit_id": uuid.uuid4().hex,
                "run_id": run_id,
                "user_id": uid,
                "region": reg,
                "passed": bool(overall_pass),
                "reasons_json": dumps_json(
                    {
                        "failed_symbols": failed_symbols,
                        "reason_codes": sorted({reason for row in checks for reason in row.get("reasons", [])}),
                    }
                ),
                "thresholds_json": dumps_json(
                    {
                        "min_confidence": min_confidence,
                        "min_freshness_score": min_freshness_score,
                        "min_data_quality_score": min_data_quality_score,
                        "min_evidence_refs": min_evidence_refs,
                    }
                ),
                "metrics_json": dumps_json(
                    {
                        "total": len(rows),
                        "passed_count": len(passed_symbols),
                        "failed_count": len(failed_symbols),
                        "checks": checks,
                    }
                ),
                "created_at": now,
            },
        )

        for row in checks:
            conn.execute(
                text(
                    """
                    UPDATE user_recommendations
                    SET status=:status, updated_at=:updated_at
                    WHERE recommendation_id=:recommendation_id
                    """
                ),
                {
                    "recommendation_id": row.get("recommendation_id"),
                    # Publish recommendations per-row based on row checks.
                    # Run-level pass/fail is still tracked in recommendation_gate_audit.passed.
                    "status": "approved" if bool(row.get("passed")) else "rejected",
                    "updated_at": now,
                },
            )

    return {
        "ok": True,
        "run_id": run_id,
        "user_id": uid,
        "region": reg,
        "passed": overall_pass,
        "total": len(rows),
        "passed_count": len(passed_symbols),
        "failed_count": len(failed_symbols),
        "failed_symbols": failed_symbols,
        "checks": checks,
    }


def get_latest_gate_audit(*, user_id: str | None, region: str | None = None) -> dict[str, Any] | None:
    require_table("recommendation_gate_audit")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM recommendation_gate_audit
                WHERE user_id=:user_id AND region=:region
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"user_id": uid, "region": reg},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["reasons_json"] = loads_json(out.get("reasons_json"), default={})
    out["thresholds_json"] = loads_json(out.get("thresholds_json"), default={})
    out["metrics_json"] = loads_json(out.get("metrics_json"), default={})
    return out
