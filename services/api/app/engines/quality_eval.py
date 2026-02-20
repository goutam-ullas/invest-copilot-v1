from __future__ import annotations

import json
import os
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table
from .analyst import get_ideas_today

QUALITY_EVAL_SAMPLE_POOL_MULT = int(os.getenv("QUALITY_EVAL_SAMPLE_POOL_MULT", "6"))
QUALITY_EVAL_SAMPLE_POOL_MIN = int(os.getenv("QUALITY_EVAL_SAMPLE_POOL_MIN", "150"))
QUALITY_EVAL_SAMPLE_POOL_MAX = int(os.getenv("QUALITY_EVAL_SAMPLE_POOL_MAX", "600"))
QUALITY_EVAL_READY_MIN_DQ_SCORE = float(os.getenv("QUALITY_EVAL_READY_MIN_DQ_SCORE", "65"))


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


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _ensure_table() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS analyst_quality_eval_runs (
                  eval_id TEXT PRIMARY KEY,
                  user_id TEXT NOT NULL,
                  region TEXT NOT NULL,
                  sample_size INTEGER NOT NULL,
                  symbols_scored INTEGER NOT NULL,
                  overall_score DOUBLE PRECISION,
                  breakdown_json {_json_type()} NULL,
                  details_json {_json_type()} NULL,
                  created_at {_ts_type()} NOT NULL DEFAULT {_now_expr()}
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS idx_analyst_quality_eval_runs_scope_time
                ON analyst_quality_eval_runs (user_id, region, created_at DESC)
                """
            )
        )


def _latest_analyst_runtime_minutes(*, user_id: str, region: str) -> float | None:
    has_user = _table_has_column("engine_run_state", "user_id")
    has_region = _table_has_column("engine_run_state", "region")
    sql = """
      SELECT started_at, finished_at
      FROM engine_run_state
      WHERE job_name = 'analyst.pipeline'
        AND status = 'success'
    """
    params: dict[str, Any] = {}
    if has_user:
        sql += " AND user_id = :user_id"
        params["user_id"] = user_id
    if has_region:
        sql += " AND region = :region"
        params["region"] = region
    sql += """
      ORDER BY COALESCE(updated_at, created_at) DESC
      LIMIT 1
    """
    with get_engine().connect() as conn:
        row = conn.execute(text(sql), params).mappings().first()
    if not row:
        return None
    st = row.get("started_at")
    fn = row.get("finished_at")
    if not st or not fn:
        return None
    try:
        st_dt = datetime.fromisoformat(str(st).replace("Z", "+00:00"))
        fn_dt = datetime.fromisoformat(str(fn).replace("Z", "+00:00"))
        mins = (fn_dt - st_dt).total_seconds() / 60.0
        return max(0.0, mins)
    except Exception:
        return None


def _score_one_idea(idea: dict[str, Any]) -> dict[str, Any]:
    view = str(idea.get("view") or "").upper()
    conviction = int(idea.get("conviction") or 0)
    summary = str(idea.get("summary") or "").strip()
    why_now = str(idea.get("why_now") or "").strip()

    key_risks = idea.get("key_risks") if isinstance(idea.get("key_risks"), list) else []
    evidence_ids = idea.get("evidence_ids") if isinstance(idea.get("evidence_ids"), list) else []
    evidence_quotes = idea.get("evidence_quotes") if isinstance(idea.get("evidence_quotes"), list) else []
    monitoring = idea.get("monitoring_triggers") if isinstance(idea.get("monitoring_triggers"), list) else []
    falsifier = str(idea.get("falsifier") or "").strip()

    target = idea.get("target_range") if isinstance(idea.get("target_range"), dict) else {}
    upside = _safe_float(idea.get("upside_pct"))
    dq = idea.get("data_quality") if isinstance(idea.get("data_quality"), dict) else {}
    dq_score_100 = _safe_float(dq.get("score_0_100"))

    # Data reliability (0..10)
    dr = 4.0
    if dq_score_100 is not None:
        dr = 0.06 * dq_score_100
    dr += min(2.0, 0.3 * len(evidence_ids))
    if len(evidence_quotes) >= 1:
        dr += 1.0
    if len(evidence_quotes) >= 2:
        dr += 0.5
    dr = _clamp(dr, 0.0, 10.0)

    # Analytical depth (0..10)
    ad = 0.0
    ad += 2.0 if summary else 0.0
    ad += 1.5 if why_now else 0.0
    ad += 1.5 if isinstance(target, dict) else 0.0
    ad += 1.5 if upside is not None else 0.0
    ad += 1.5 if len(key_risks) >= 2 else (0.8 if len(key_risks) == 1 else 0.0)
    ad += 1.0 if falsifier else 0.0
    ad += 1.0 if len(monitoring) >= 2 else (0.5 if len(monitoring) == 1 else 0.0)
    ad = _clamp(ad, 0.0, 10.0)

    # Decision usefulness (0..10)
    du = 0.0
    du += 2.0 if view in {"POSITIVE", "NEUTRAL", "NEGATIVE"} else 0.0
    du += 2.0 if conviction >= 40 else (1.0 if conviction >= 20 else 0.0)
    du += 2.0 if why_now else 0.0
    du += 2.0 if len(key_risks) >= 2 else (1.0 if len(key_risks) == 1 else 0.0)
    du += 2.0 if falsifier else 0.0
    du = _clamp(du, 0.0, 10.0)

    # Consistency / calibration proxy (0..10)
    cc = 8.0
    if upside is not None:
        if upside < -0.05 and view == "POSITIVE":
            cc -= 4.0
        if upside > 0.10 and view == "NEGATIVE":
            cc -= 3.0
        if abs(upside) < 0.03 and view in {"POSITIVE", "NEGATIVE"} and conviction >= 70:
            cc -= 2.0
    if dq_score_100 is not None and dq_score_100 < 60 and conviction >= 70:
        cc -= 2.0
    cc = _clamp(cc, 0.0, 10.0)

    # Per-idea UX proxy (0..10)
    sx = 5.0
    sx += 1.5 if summary and len(summary) <= 220 else 0.5
    sx += 1.0 if why_now else 0.0
    sx += 1.0 if len(monitoring) >= 1 else 0.0
    sx += 1.0 if len(evidence_quotes) >= 1 else 0.0
    sx = _clamp(sx, 0.0, 10.0)

    overall = round((dr + ad + du + cc + sx) / 5.0, 3)

    return {
        "symbol": idea.get("symbol"),
        "scores": {
            "data_reliability": round(dr, 3),
            "analytical_depth": round(ad, 3),
            "decision_usefulness": round(du, 3),
            "consistency_calibration": round(cc, 3),
            "speed_ux": round(sx, 3),
            "overall": overall,
        },
        "diagnostics": {
            "view": view,
            "conviction": conviction,
            "evidence_ids": len(evidence_ids),
            "evidence_quotes": len(evidence_quotes),
            "key_risks": len(key_risks),
            "monitoring_triggers": len(monitoring),
            "has_falsifier": bool(falsifier),
            "has_why_now": bool(why_now),
            "has_summary": bool(summary),
            "upside_pct": upside,
            "data_quality_score_100": dq_score_100,
        },
    }


def _dq_bucket(idea: dict[str, Any]) -> str:
    dq = idea.get("data_quality") if isinstance(idea.get("data_quality"), dict) else {}
    score = _safe_float(dq.get("score_0_100"))
    if score is None:
        return "dq_unknown"
    if score >= 90:
        return "dq_90_plus"
    if score >= 80:
        return "dq_80_89"
    if score >= 70:
        return "dq_70_79"
    if score >= 60:
        return "dq_60_69"
    return "dq_lt_60"


def _normalize_view(v: Any) -> str:
    view = str(v or "").upper().strip()
    if view in {"POSITIVE", "NEUTRAL", "NEGATIVE"}:
        return view
    return "UNKNOWN"


def _stratified_sample_ideas(ideas: list[dict[str, Any]], sample_size: int) -> list[dict[str, Any]]:
    if sample_size <= 0 or not ideas:
        return []

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idea in ideas:
        if not isinstance(idea, dict):
            continue
        sym = str(idea.get("symbol") or "").upper().strip()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        deduped.append(idea)
    if len(deduped) <= sample_size:
        return deduped

    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for idea in deduped:
        key = (_normalize_view(idea.get("view")), _dq_bucket(idea))
        buckets[key].append(idea)

    for key in list(buckets.keys()):
        buckets[key].sort(
            key=lambda x: (
                str(x.get("sector") or "Unknown"),
                str(x.get("symbol") or ""),
            )
        )

    selected: list[dict[str, Any]] = []
    sector_counts: dict[str, int] = defaultdict(int)
    active_keys = sorted(buckets.keys())
    while len(selected) < sample_size and active_keys:
        next_active: list[tuple[str, str]] = []
        for key in active_keys:
            pool = buckets.get(key) or []
            if not pool:
                continue
            head = pool[: min(8, len(pool))]
            pick_idx = 0
            pick_sector_count = 10**9
            for i, item in enumerate(head):
                sector = str(item.get("sector") or "Unknown")
                sc = int(sector_counts.get(sector) or 0)
                if sc < pick_sector_count:
                    pick_sector_count = sc
                    pick_idx = i
            picked = pool.pop(pick_idx)
            selected.append(picked)
            sector_counts[str(picked.get("sector") or "Unknown")] += 1
            if len(selected) >= sample_size:
                break
            if pool:
                next_active.append(key)
        active_keys = next_active

    if len(selected) < sample_size:
        leftovers: list[dict[str, Any]] = []
        for pool in buckets.values():
            leftovers.extend(pool)
        leftovers.sort(
            key=lambda x: (
                _normalize_view(x.get("view")),
                _dq_bucket(x),
                str(x.get("symbol") or ""),
            )
        )
        need = sample_size - len(selected)
        selected.extend(leftovers[:need])

    return selected[:sample_size]


def _symbols_with_any_data(symbols: list[str]) -> set[str]:
    if not symbols:
        return set()
    clauses: list[str] = []
    if has_table("company_docs"):
        clauses.append("SELECT DISTINCT UPPER(symbol) AS symbol FROM company_docs WHERE UPPER(symbol) IN ({in_clause})")
    if has_table("company_facts"):
        clauses.append("SELECT DISTINCT UPPER(symbol) AS symbol FROM company_facts WHERE UPPER(symbol) IN ({in_clause})")
    if not clauses:
        return set()

    params: dict[str, Any] = {}
    ph: list[str] = []
    for i, s in enumerate(symbols):
        k = f"s{i}"
        params[k] = str(s or "").upper()
        ph.append(f":{k}")
    in_clause = ", ".join(ph)
    sql = " UNION ".join(c.format(in_clause=in_clause) for c in clauses)
    with get_engine().connect() as conn:
        rows = conn.execute(text(sql), params).all()
    return {str(r[0]).upper() for r in rows if r and r[0]}


def run_quality_eval(
    *,
    user_id: str | None,
    region: str | None,
    sample_size: int = 25,
    data_ready_only: bool = False,
) -> dict[str, Any]:
    _ensure_table()
    uid = normalize_user_id(user_id)
    reg = (region or "us").strip().lower() or "us"
    lim = max(5, min(int(sample_size or 25), 200))
    pool_lim = max(QUALITY_EVAL_SAMPLE_POOL_MIN, lim * max(2, QUALITY_EVAL_SAMPLE_POOL_MULT))
    pool_lim = min(pool_lim, QUALITY_EVAL_SAMPLE_POOL_MAX)

    ideas_out = get_ideas_today(limit=pool_lim, region=reg, user_id=uid)
    ideas = ideas_out.get("ideas") if isinstance(ideas_out, dict) else []
    if not isinstance(ideas, list):
        ideas = []

    filtered_out = 0
    if data_ready_only:
        symbols = []
        for idea in ideas:
            if not isinstance(idea, dict):
                continue
            sym = str(idea.get("symbol") or "").upper().strip()
            if sym:
                symbols.append(sym)
        symbols = list(dict.fromkeys(symbols))
        with_data = _symbols_with_any_data(symbols)
        before = len(ideas)
        ideas = [
            i
            for i in ideas
            if isinstance(i, dict) and str(i.get("symbol") or "").upper().strip() in with_data
        ]
        filtered_out = max(0, before - len(ideas))

        before = len(ideas)
        ideas = [
            i
            for i in ideas
            if (
                _safe_float(
                    (
                        (i.get("data_quality") or {})
                        if isinstance(i.get("data_quality"), dict)
                        else {}
                    ).get("score_0_100")
                )
                or 0.0
            )
            >= QUALITY_EVAL_READY_MIN_DQ_SCORE
        ]
        filtered_out += max(0, before - len(ideas))

    sampled_ideas = _stratified_sample_ideas(ideas, lim)
    scored = [_score_one_idea(i if isinstance(i, dict) else {}) for i in sampled_ideas]
    symbols_scored = len(scored)

    if symbols_scored == 0:
        breakdown = {
            "data_reliability": 0.0,
            "analytical_depth": 0.0,
            "decision_usefulness": 0.0,
            "consistency_calibration": 0.0,
            "speed_ux": 0.0,
        }
        overall = 0.0
    else:
        def _avg(k: str) -> float:
            return sum(float((r.get("scores") or {}).get(k) or 0.0) for r in scored) / float(symbols_scored)

        breakdown = {
            "data_reliability": round(_avg("data_reliability"), 3),
            "analytical_depth": round(_avg("analytical_depth"), 3),
            "decision_usefulness": round(_avg("decision_usefulness"), 3),
            "consistency_calibration": round(_avg("consistency_calibration"), 3),
            "speed_ux": round(_avg("speed_ux"), 3),
        }

        runtime_minutes = _latest_analyst_runtime_minutes(user_id=uid, region=reg)
        speed_adjust = 0.0
        if runtime_minutes is not None:
            if runtime_minutes <= 3:
                speed_adjust = 0.4
            elif runtime_minutes <= 6:
                speed_adjust = 0.2
            elif runtime_minutes >= 15:
                speed_adjust = -0.4
            elif runtime_minutes >= 10:
                speed_adjust = -0.2

        overall = round(
            _clamp(
                (
                    0.28 * breakdown["data_reliability"]
                    + 0.24 * breakdown["analytical_depth"]
                    + 0.22 * breakdown["decision_usefulness"]
                    + 0.18 * breakdown["consistency_calibration"]
                    + 0.08 * breakdown["speed_ux"]
                    + speed_adjust
                ),
                0.0,
                10.0,
            ),
            3,
        )

    eval_id = str(uuid.uuid4())
    payload = {
        "eval_id": eval_id,
        "user_id": uid,
        "region": reg,
        "sample_size": lim,
        "symbols_scored": symbols_scored,
        "overall_score": overall,
        "breakdown": breakdown,
        "details": {
            "run_ts": _now_iso(),
            "scored": scored,
            "ideas_run_ts": ideas_out.get("run_ts") if isinstance(ideas_out, dict) else None,
            "data_ready_only": bool(data_ready_only),
            "ideas_filtered_out_no_data": int(filtered_out),
            "sampling_strategy": "stratified_view_x_data_quality",
            "pool_limit": int(pool_lim),
            "pool_count_after_filters": int(len(ideas)),
            "sample_count": int(len(sampled_ideas)),
        },
    }

    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO analyst_quality_eval_runs (
                  eval_id, user_id, region, sample_size, symbols_scored, overall_score,
                  breakdown_json, details_json, created_at
                ) VALUES (
                  :eval_id, :user_id, :region, :sample_size, :symbols_scored, :overall_score,
                  {"CAST(:breakdown_json AS jsonb)" if not _is_sqlite() else ":breakdown_json"},
                  {"CAST(:details_json AS jsonb)" if not _is_sqlite() else ":details_json"},
                  {"now()" if not _is_sqlite() else ":created_at"}
                )
                """
            ),
            {
                "eval_id": eval_id,
                "user_id": uid,
                "region": reg,
                "sample_size": lim,
                "symbols_scored": symbols_scored,
                "overall_score": overall,
                "breakdown_json": json.dumps(breakdown, ensure_ascii=True),
                "details_json": json.dumps(payload["details"], ensure_ascii=True),
                "created_at": _now_iso(),
            },
        )

    return payload


def get_latest_quality_eval(*, user_id: str | None, region: str | None) -> dict[str, Any] | None:
    _ensure_table()
    uid = normalize_user_id(user_id)
    reg = (region or "us").strip().lower() or "us"

    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_quality_eval_runs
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
    out["breakdown_json"] = _json_load(out.get("breakdown_json"), {})
    out["details_json"] = _json_load(out.get("details_json"), {})
    return out
