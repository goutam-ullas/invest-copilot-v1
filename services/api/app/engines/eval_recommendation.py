from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
import os
from typing import Any

import requests
from sqlalchemy import text

from ..db import get_engine
from ..migrations import has_table, require_table
from .eval_outcomes_pit import fetch_pit_outcomes
from .research_factory_store import dumps_json, json_bind, loads_json, now_iso, safe_float, ts_bind

_VALID_MODES = {"offline", "shadow"}
_HORIZON_WINDOWS_DAYS = (30, 90, 180)
_BENCHMARK_CANDIDATES = ("SPY", "IVV")
_SYNTHETIC_RISK_PROFILES = ("conservative", "moderate", "aggressive")
_SYNTHETIC_HORIZONS = {"short": 21, "medium": 63, "long": 126}
_RISK_CONF_MULT = {"conservative": 0.92, "moderate": 1.0, "aggressive": 1.06}
_CALIBRATION_PRIOR_STRENGTH = 40.0
_CALIBRATION_BIN_SHRINKAGE = 25.0
_CALIBRATION_CONF_CAP = 0.99
_CALIBRATION_MIN_GAIN = 0.005
_CALIBRATION_RUN_FALLBACK_DELTA = 0.01
_DRIFT_NOISE_FLOOR = 0.01
_EVAL_SCHEMA_VERSION = "2026-02-22-eval-v4"
_FEATURE_MODEL_VERSION = "deterministic_action_v1"
_ACTION_CALIBRATION_MIN_SAMPLES = 40
_DEFAULT_EVAL_CONFIDENCE_MODEL_VERSION = (
    str(os.getenv("EVAL_CONFIDENCE_MODEL_VERSION", _FEATURE_MODEL_VERSION) or "").strip() or _FEATURE_MODEL_VERSION
)
_DEFAULT_OFFLINE_SYMBOL_CAP = max(1, int(safe_float(os.getenv("EVAL_OFFLINE_SYMBOL_CAP"), 25) or 25))


def _parse_ts(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _column_exists(conn: Any, table_name: str, column_name: str) -> bool:
    dialect = getattr(getattr(conn, "engine", None), "dialect", None)
    is_sqlite = bool(getattr(dialect, "name", "") == "sqlite")
    try:
        if is_sqlite:
            rows = conn.execute(text(f"PRAGMA table_info({table_name})")).all()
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
    except Exception:
        return False


def _resolve_confidence_model_version(
    *,
    conn: Any,
    region: str,
    requested: str | None,
) -> str | None:
    requested_norm = str(requested or "").strip() or None
    if requested_norm:
        return requested_norm
    if not _column_exists(conn, "user_recommendations", "confidence_model_version"):
        return _DEFAULT_EVAL_CONFIDENCE_MODEL_VERSION

    default_model = str(_DEFAULT_EVAL_CONFIDENCE_MODEL_VERSION or "").strip() or None
    if default_model:
        has_default = conn.execute(
            text(
                """
                SELECT 1
                FROM user_recommendations
                WHERE region=:region
                  AND COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') = :model_version
                LIMIT 1
                """
            ),
            {"region": region, "model_version": default_model},
        ).first()
        if has_default:
            return default_model

    # Fallback to the latest non-legacy model if available.
    row_non_legacy = conn.execute(
        text(
            """
            SELECT COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') AS model_version
            FROM user_recommendations
            WHERE region=:region
              AND COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') <> 'legacy_v0'
            ORDER BY created_at DESC
            LIMIT 1
            """
        ),
        {"region": region},
    ).first()
    if row_non_legacy:
        value = str(row_non_legacy[0] or "").strip()
        if value:
            return value

    # Last resort: latest row for backward compatibility.
    row = conn.execute(
        text(
            """
            SELECT COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') AS model_version
            FROM user_recommendations
            WHERE region=:region
            ORDER BY created_at DESC
            LIMIT 1
            """
        ),
        {"region": region},
    ).first()
    if not row:
        return None
    value = str(row[0] or "").strip()
    return value or None


def _horizon_bucket(horizon_years: int | None) -> str:
    if horizon_years is None:
        return "unknown"
    if horizon_years <= 1:
        return "short"
    if horizon_years <= 3:
        return "medium"
    return "long"


def _horizon_days(horizon_years: int | None) -> int:
    if horizon_years is None:
        return 63
    if horizon_years <= 1:
        return 21
    if horizon_years <= 3:
        return 63
    return 126


def _segment_key(risk_profile: str | None, horizon_years: int | None) -> str:
    risk = (str(risk_profile or "").strip().lower() or "unknown")
    return f"risk:{risk}|horizon:{_horizon_bucket(horizon_years)}"


def _clamp_conf(value: Any) -> float:
    conf = safe_float(value, 0.5) or 0.5
    return max(0.01, min(0.99, conf))


def _unit_interval(value: Any, default: float = 0.5) -> float:
    v = safe_float(value, default)
    if v is None:
        v = default
    return max(0.0, min(1.0, float(v)))


def _pct_or_unit(value: Any, default: float = 0.5) -> float:
    v = safe_float(value)
    if v is None:
        return _unit_interval(default, default)
    fv = abs(float(v))
    if fv > 1.0:
        fv = fv / 100.0
    return max(0.0, min(1.0, fv))


def _action_bucket(action: Any) -> str:
    a = str(action or "HOLD").strip().upper()
    if a in {"BUY", "SELL", "HOLD"}:
        return a
    return "HOLD"


def _json_obj(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    parsed = loads_json(value, default={})
    return parsed if isinstance(parsed, dict) else {}


def _target_mid(target_json: Any) -> float | None:
    obj = _json_obj(target_json)
    for key in ("mid", "target", "target_price", "fair_value", "base", "base_case", "price", "value"):
        val = safe_float(obj.get(key))
        if val is not None and val > 0:
            return float(val)
    low = safe_float(obj.get("low"))
    high = safe_float(obj.get("high"))
    if low is not None and high is not None and low > 0 and high > 0:
        return float((low + high) / 2.0)
    return None


def _risk_penalty(risk_json: Any) -> float:
    obj = _json_obj(risk_json)
    # Phase 9 Fix K: analyst-derived financial quality signals written by user_analyst_orchestrator.
    # accrual_signal="low_quality" → CFO/NI < 0.5; coverage_signal="tight"/"negative" → thin interest cover.
    extra = 0.0
    _accrual = str(obj.get("accrual_signal") or "").strip().lower()
    if _accrual == "low_quality":
        extra += 0.10
    _cov = str(obj.get("coverage_signal") or "").strip().lower()
    extra += {"negative": 0.15, "tight": 0.08}.get(_cov, 0.0)
    for key in ("downside_case", "downside", "max_drawdown", "drawdown", "risk_score", "volatility"):
        v = safe_float(obj.get(key))
        if v is not None:
            return min(1.0, _pct_or_unit(v, default=0.35) + extra)
    vals = [_pct_or_unit(v, default=0.0) for v in obj.values() if safe_float(v) is not None]
    if vals:
        return max(0.0, min(1.0, sum(vals) / len(vals) + extra))
    return min(1.0, 0.35 + extra)


def _target_support(*, action: str, entry_price: float | None, target_json: Any) -> float:
    target_mid = _target_mid(target_json)
    if target_mid is None or entry_price is None or entry_price <= 0:
        return 0.5
    gap = (target_mid / entry_price) - 1.0
    g = max(-0.35, min(0.35, gap))
    a = _action_bucket(action)
    if a == "BUY":
        return _unit_interval(0.5 + (g / 0.7), default=0.5)
    if a == "SELL":
        return _unit_interval(0.5 - (g / 0.7), default=0.5)
    # HOLD prefers small gap magnitude.
    return _unit_interval(1.0 - (abs(g) / 0.35), default=0.5)


def _status_score(status: Any) -> float:
    s = str(status or "").strip().lower()
    if s == "approved":
        return 0.85
    if s == "draft":
        return 0.6
    if s == "rejected":
        return 0.35
    return 0.55


def _feature_confidence(*, row: dict[str, Any], action: str, base_conf: float, entry_price: float | None) -> float:
    dq = _unit_interval((safe_float(row.get("data_quality_score"), 50.0) or 50.0) / 100.0, default=0.5)
    fr = _unit_interval((safe_float(row.get("freshness_score"), 50.0) or 50.0) / 100.0, default=0.5)
    pos = _unit_interval(safe_float(row.get("position_size_pct"), 0.0) or 0.0, default=0.0)
    pos_penalty = _unit_interval(max(0.0, pos - 0.18) / 0.22, default=0.0)
    tgt = _target_support(action=action, entry_price=entry_price, target_json=row.get("target_json"))
    risk_conf = 1.0 - _risk_penalty(row.get("risk_json"))
    status = _status_score(row.get("status"))
    # Phase 9 Fix M: beat acceleration leading indicator (written by user_analyst_orchestrator).
    _ba = str(row.get("beat_accel_label") or "").strip().lower()
    _ba_adj = {"accelerating": 0.015, "mild_acceleration": 0.007, "stable": 0.0,
               "mild_deceleration": -0.007, "decelerating": -0.015}.get(_ba, 0.0)
    score = (
        0.36 * _clamp_conf(base_conf)
        + 0.18 * dq
        + 0.15 * fr
        + 0.10 * tgt
        + 0.10 * risk_conf
        + 0.05 * status
        - 0.10 * pos_penalty
        + _ba_adj
    )
    # Shrink toward 0.5 to prevent overconfidence, but allow enough spread for ECE and AUC to be
    # meaningful.  Previous factor 0.50 compressed scores into [0.56, 0.72], making the calibration
    # gate (ECE ≤ 0.12) unreachable regardless of model quality.  Factor 0.65 allows the model to
    # express meaningful differentiation while still protecting against extreme overconfidence.
    score = 0.5 + ((score - 0.5) * 0.65)
    act = _action_bucket(action)
    if act == "BUY":
        score -= 0.04
        score = min(score, 0.82)
    elif act == "SELL":
        score -= 0.02
        score = min(score, 0.76)
    else:
        score = min(score, 0.72)
    if dq < 0.4 or fr < 0.4:
        score -= 0.03
    return _clamp_conf(score)


def _first_close_on_or_after(points: list[tuple[datetime, float]], ts: datetime) -> tuple[datetime, float] | None:
    for p in points:
        if p[0] >= ts:
            return p
    return None


def _last_close_on_or_before(points: list[tuple[datetime, float]], ts: datetime) -> tuple[datetime, float] | None:
    hit = None
    for p in points:
        if p[0] <= ts:
            hit = p
        else:
            break
    return hit


def _compute_outcome_snapshot(
    *,
    series: list[tuple[datetime, float]],
    created_at: datetime,
    action: str,
    horizon_days: int,
    now_dt: datetime,
    hold_band: float,
    require_matured: bool = False,
) -> dict[str, Any]:
    entry_pair = _last_close_on_or_before(series, created_at) or _first_close_on_or_after(series, created_at)
    exit_target = created_at + timedelta(days=max(1, int(horizon_days)))
    if require_matured and now_dt < exit_target:
        return {
            "realized_return": None,
            "buy_drawdown": None,
            "sell_regret": None,
            "outcome_success": None,
            "entry_ts": None,
            "exit_ts": None,
            "entry_px": None,
            "exit_px": None,
        }
    exit_pair = _first_close_on_or_after(series, exit_target)
    if not exit_pair and not require_matured:
        exit_pair = _last_close_on_or_before(series, now_dt)
    out = {
        "realized_return": None,
        "buy_drawdown": None,
        "sell_regret": None,
        "outcome_success": None,
        "entry_ts": None,
        "exit_ts": None,
        "entry_px": None,
        "exit_px": None,
    }
    if not entry_pair or not exit_pair:
        return out
    entry_ts, entry_px = entry_pair
    exit_ts, exit_px = exit_pair
    if entry_px <= 0:
        return out
    realized_return = (exit_px / entry_px) - 1.0
    path = [p for p in series if p[0] >= entry_ts and p[0] <= exit_ts]
    if not path:
        path = [entry_pair, exit_pair]
    action_u = str(action or "HOLD").upper()
    outcome_success = None
    buy_drawdown = None
    sell_regret = None
    if action_u == "BUY":
        min_px = min((p[1] for p in path), default=entry_px)
        buy_drawdown = (min_px / entry_px) - 1.0
        outcome_success = realized_return > 0.0
    elif action_u == "SELL":
        max_px = max((p[1] for p in path), default=entry_px)
        sell_regret = max(0.0, (max_px / entry_px) - 1.0)
        outcome_success = realized_return < 0.0
    else:
        outcome_success = abs(realized_return) <= hold_band
    out.update(
        {
            "realized_return": realized_return,
            "buy_drawdown": buy_drawdown,
            "sell_regret": sell_regret,
            "outcome_success": outcome_success,
            "entry_ts": entry_ts.isoformat(),
            "exit_ts": exit_ts.isoformat(),
            "entry_px": entry_px,
            "exit_px": exit_px,
        }
    )
    return out


def _target_segment_specs() -> list[tuple[str, str, int]]:
    out: list[tuple[str, str, int]] = []
    for risk in _SYNTHETIC_RISK_PROFILES:
        for horizon_key, horizon_days in _SYNTHETIC_HORIZONS.items():
            out.append((risk, horizon_key, int(horizon_days)))
    return out


def _fit_bin_calibration(
    rows: list[dict[str, Any]],
    *,
    conf_key: str,
    outcome_key: str,
    bins: int = 10,
) -> dict[str, Any] | None:
    if bins < 2:
        bins = 2
    pairs: list[tuple[float, float]] = []
    for row in rows:
        conf = _clamp_conf(row.get(conf_key))
        outcome_val = row.get(outcome_key)
        if outcome_val is None:
            continue
        outcome = 1.0 if bool(outcome_val) else 0.0
        pairs.append((conf, outcome))
    if len(pairs) < 20:
        return None
    prior = sum(o for _, o in pairs) / len(pairs)
    # Guardrail against near-single-class windows; keep calibration anchored to model priors.
    class_balance = max(0.0, 1.0 - (2.0 * abs(prior - 0.5)))
    reliability_scale = 0.95 + (0.05 * class_balance)
    buckets: list[dict[str, Any]] = []
    for i in range(bins):
        lo = i / bins
        hi = (i + 1) / bins if i < bins - 1 else 1.000001
        vals = [o for c, o in pairs if c >= lo and c < hi]
        pred = [c for c, _ in pairs if c >= lo and c < hi]
        count = len(vals)
        successes = sum(vals)
        smoothed_outcome = ((successes + (_CALIBRATION_PRIOR_STRENGTH * prior)) / (count + _CALIBRATION_PRIOR_STRENGTH)) if count > 0 else None
        mean_pred = (sum(pred) / len(pred)) if pred else None
        base_pred = mean_pred if mean_pred is not None else prior
        reliability = ((count / (count + _CALIBRATION_BIN_SHRINKAGE)) * reliability_scale) if count > 0 else 0.0
        blended_target = (
            (reliability * float(smoothed_outcome)) + ((1.0 - reliability) * float(base_pred))
            if smoothed_outcome is not None
            else None
        )
        buckets.append(
            {
                "lo": lo,
                "hi": hi,
                "count": count,
                "mean_pred": mean_pred,
                "mean_outcome": (successes / count) if count > 0 else None,
                "mean_outcome_smoothed": smoothed_outcome,
                "target": blended_target,
                "calibrated": None,
            }
        )
    # Monotonic smoothing: enforce non-decreasing calibrated probability.
    running = 0.0
    for b in buckets:
        raw = b.get("target")
        if raw is None:
            b["calibrated"] = None
            continue
        running = max(running, float(raw))
        b["calibrated"] = min(_CALIBRATION_CONF_CAP, max(1.0 - _CALIBRATION_CONF_CAP, running))
    min_calibrated_conf = None
    if prior >= 0.8:
        min_calibrated_conf = min(_CALIBRATION_CONF_CAP, max(1.0 - _CALIBRATION_CONF_CAP, prior - 0.02))
    return {"bins": buckets, "samples": len(pairs), "prior": prior, "min_calibrated_conf": min_calibrated_conf}


def _apply_calibration(conf: float, model: dict[str, Any] | None) -> float:
    c = _clamp_conf(conf)
    if not model:
        return c
    bins = model.get("bins") if isinstance(model, dict) else None
    if not isinstance(bins, list):
        return c
    nearest: list[tuple[float, float]] = []
    hit_empty = False
    for b in bins:
        lo = safe_float((b or {}).get("lo"))
        hi = safe_float((b or {}).get("hi"))
        cv = safe_float((b or {}).get("calibrated"))
        if lo is None or hi is None:
            continue
        if cv is not None:
            nearest.append((((lo + hi) / 2.0), float(cv)))
        if c >= lo and c < hi:
            if cv is not None:
                return _clamp_conf(cv)
            hit_empty = True
            break
    if hit_empty and nearest:
        _, best = min(nearest, key=lambda x: abs(x[0] - c))
        c = _clamp_conf(best)
    floor_conf = safe_float((model or {}).get("min_calibrated_conf"))
    if floor_conf is not None:
        c = max(c, _clamp_conf(floor_conf))
    return c


def _stability_key(*, eval_type: str, mode: str, thresholds: dict[str, Any], split: dict[str, Any]) -> str:
    payload = {
        "schema": _EVAL_SCHEMA_VERSION,
        "eval_type": eval_type,
        "mode": mode,
        "thresholds": thresholds,
        "split": split,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _history_stability(
    *,
    eval_type: str,
    region: str,
    current_passed: bool,
    current_hit_rate: float | None,
    current_calibration_error: float | None,
    required_consecutive_passes: int,
    drift_hit_rate_drop_limit: float,
    drift_calibration_increase_limit: float,
    stability_key: str | None = None,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    with get_engine().connect() as conn:
        out = conn.execute(
            text(
                """
                SELECT summary_json, created_at
                FROM evaluation_runs
                WHERE eval_type=:eval_type AND region=:region
                ORDER BY created_at DESC
                LIMIT 20
                """
            ),
            {"eval_type": eval_type, "region": region},
        ).mappings().all()
        rows = [dict(r) for r in out]

    passes = [bool(current_passed)]
    hit_series: list[float] = []
    cal_series: list[float] = []
    if current_hit_rate is not None:
        hit_series.append(float(current_hit_rate))
    if current_calibration_error is not None:
        cal_series.append(float(current_calibration_error))

    matched_history = 0
    for row in rows:
        summary = loads_json(row.get("summary_json"), default={})
        if not isinstance(summary, dict):
            continue
        row_key = str(summary.get("stability_key") or "").strip()
        if stability_key and row_key != stability_key:
            continue
        matched_history += 1
        exit_criteria = summary.get("exit_criteria") if isinstance(summary, dict) else {}
        if isinstance(exit_criteria, dict):
            base_prev = exit_criteria.get("base_pass")
            if base_prev is None:
                base_prev = exit_criteria.get("passed")
            if base_prev is not None:
                passes.append(bool(base_prev))
        overall = summary.get("overall") if isinstance(summary, dict) else {}
        if isinstance(overall, dict):
            hr = safe_float(overall.get("hit_rate"))
            ce = safe_float(overall.get("calibration_error"))
            if hr is not None:
                hit_series.append(hr)
            if ce is not None:
                cal_series.append(ce)

    streak = 0
    for p in passes:
        if p:
            streak += 1
        else:
            break
    required_streak = max(1, int(required_consecutive_passes))
    history_points = len(passes)
    warmup_remaining = max(0, required_streak - history_points)
    consecutive_gate = bool(streak >= required_streak)
    consecutive_gate_effective = bool(consecutive_gate or warmup_remaining > 0)

    def _se(xs: list[float]) -> float:
        if len(xs) < 2:
            return 0.0
        mean = sum(xs) / len(xs)
        var = sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)
        return math.sqrt(max(0.0, var)) / math.sqrt(len(xs))

    def _drift(values: list[float], *, mode: str) -> tuple[float | None, bool, float | None]:
        if len(values) < 6:
            return None, False, None
        last3_vals = values[:3]
        prev3_vals = values[3:6]
        last3 = sum(last3_vals) / 3.0
        prev3 = sum(prev3_vals) / 3.0
        delta = last3 - prev3
        uncertainty = max(_DRIFT_NOISE_FLOOR, _se(last3_vals) + _se(prev3_vals))
        if mode == "hit":
            return delta, (delta < -(abs(float(drift_hit_rate_drop_limit)) + uncertainty)), uncertainty
        return delta, (delta > (abs(float(drift_calibration_increase_limit)) + uncertainty)), uncertainty

    hit_delta, hit_alert, hit_uncertainty = _drift(hit_series, mode="hit")
    cal_delta, cal_alert, cal_uncertainty = _drift(cal_series, mode="cal")
    drift_alert = bool(hit_alert or cal_alert)

    return {
        "required_consecutive_passes": int(required_streak),
        "stability_key": stability_key,
        "history_matched_runs": int(matched_history),
        "history_points": int(history_points),
        "warmup_remaining": int(warmup_remaining),
        "current_consecutive_passes": int(streak),
        "consecutive_pass_gate": bool(consecutive_gate),
        "consecutive_pass_gate_effective": bool(consecutive_gate_effective),
        "drift": {
            "hit_rate_delta_last3_vs_prev3": round(hit_delta, 6) if hit_delta is not None else None,
            "calibration_error_delta_last3_vs_prev3": round(cal_delta, 6) if cal_delta is not None else None,
            "hit_rate_uncertainty_buffer": round(hit_uncertainty, 6) if hit_uncertainty is not None else None,
            "calibration_error_uncertainty_buffer": round(cal_uncertainty, 6) if cal_uncertainty is not None else None,
            "drift_alert": drift_alert,
            "drift_ok": not drift_alert,
        },
    }


def _baseline_eval_comparison(
    *,
    eval_type: str,
    region: str,
    current_eval_id: str,
    current_overall: dict[str, Any],
    current_exit: dict[str, Any],
) -> dict[str, Any]:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT eval_id, summary_json, created_at
                FROM evaluation_runs
                WHERE eval_type=:eval_type
                  AND region=:region
                  AND status='complete'
                  AND eval_id<>:current_eval_id
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"eval_type": eval_type, "region": region, "current_eval_id": current_eval_id},
        ).mappings().first()
    if not row:
        return {"available": False, "reason": "no_previous_completed_run"}

    prev_summary = loads_json(row.get("summary_json"), default={})
    prev_overall = prev_summary.get("overall") if isinstance(prev_summary, dict) else {}
    prev_exit = prev_summary.get("exit_criteria") if isinstance(prev_summary, dict) else {}
    if not isinstance(prev_overall, dict):
        prev_overall = {}
    if not isinstance(prev_exit, dict):
        prev_exit = {}

    def _delta(cur: Any, prev: Any) -> float | None:
        cur_f = safe_float(cur)
        prev_f = safe_float(prev)
        if cur_f is None or prev_f is None:
            return None
        return round(float(cur_f - prev_f), 6)

    current_passed = bool(current_exit.get("passed")) if current_exit else None
    previous_passed = bool(prev_exit.get("passed")) if prev_exit else None
    hit_delta = _delta(current_overall.get("hit_rate"), prev_overall.get("hit_rate"))
    cal_delta = _delta(current_overall.get("calibration_error"), prev_overall.get("calibration_error"))
    gate_delta = _delta(current_overall.get("gate_pass_rate"), prev_overall.get("gate_pass_rate"))
    outcome_delta = _delta(current_overall.get("outcome_count"), prev_overall.get("outcome_count"))

    return {
        "available": True,
        "previous_eval_id": str(row.get("eval_id") or ""),
        "previous_created_at": str(row.get("created_at") or ""),
        "previous_passed": previous_passed,
        "current_passed": current_passed,
        "deltas": {
            "hit_rate": hit_delta,
            "calibration_error": cal_delta,
            "gate_pass_rate": gate_delta,
            "outcome_count": outcome_delta,
        },
        "directional": {
            "hit_rate_improved": (hit_delta is not None and hit_delta > 0.0),
            "calibration_error_improved": (cal_delta is not None and cal_delta < 0.0),
            "gate_pass_rate_improved": (gate_delta is not None and gate_delta > 0.0),
            "outcome_count_improved": (outcome_delta is not None and outcome_delta > 0.0),
        },
    }


def _send_eval_alert(*, text_message: str) -> None:
    webhook = (os.getenv("EVAL_ALERTS_SLACK_WEBHOOK_URL") or os.getenv("SLACK_WEBHOOK_URL") or "").strip()
    if not webhook:
        return
    try:
        resp = requests.post(webhook, json={"text": text_message[:2800]}, timeout=8)
        resp.raise_for_status()
    except Exception:
        return


def _feedback_signal(*, region: str, recommendation_ids: list[str]) -> dict[str, Any]:
    if not recommendation_ids or not has_table("user_recommendation_feedback"):
        return {"count": 0, "agreement_rate": None, "verdict_counts": {}, "top_reason_tags": []}

    rec_ids = sorted({str(rid or "").strip() for rid in recommendation_ids if str(rid or "").strip()})
    if not rec_ids:
        return {"count": 0, "agreement_rate": None, "verdict_counts": {}, "top_reason_tags": []}

    latest_by_rec: dict[str, dict[str, Any]] = {}
    reason_counts: defaultdict[str, int] = defaultdict(int)
    with get_engine().connect() as conn:
        chunks = [rec_ids[i : i + 250] for i in range(0, len(rec_ids), 250)]
        for chunk in chunks:
            binds = ", ".join(f":rid_{i}" for i in range(len(chunk)))
            sql = (
                f"""
                SELECT recommendation_id, verdict, reason_tags_json, created_at
                FROM user_recommendation_feedback
                WHERE region=:region
                  AND recommendation_id IN ({binds})
                ORDER BY created_at DESC
                """
            )
            params: dict[str, Any] = {"region": region}
            for i, rid in enumerate(chunk):
                params[f"rid_{i}"] = rid
            rows = conn.execute(text(sql), params).mappings().all()
            for row in rows:
                rec_id = str(row.get("recommendation_id") or "").strip()
                if not rec_id or rec_id in latest_by_rec:
                    continue
                latest_by_rec[rec_id] = dict(row)

    verdict_counts: defaultdict[str, int] = defaultdict(int)
    agree_n = 0
    disagree_n = 0
    for row in latest_by_rec.values():
        verdict = str(row.get("verdict") or "").strip().lower()
        if verdict:
            verdict_counts[verdict] += 1
        if verdict == "agree":
            agree_n += 1
        elif verdict == "disagree":
            disagree_n += 1
        tags = loads_json(row.get("reason_tags_json"), default=[])
        for tag in tags if isinstance(tags, list) else []:
            t = str(tag or "").strip().lower()
            if t:
                reason_counts[t] += 1

    denom = agree_n + disagree_n
    agreement_rate = (agree_n / denom) if denom > 0 else None
    return {
        "count": len(latest_by_rec),
        "agreement_rate": round(agreement_rate, 6) if agreement_rate is not None else None,
        "verdict_counts": dict(verdict_counts),
        "top_reason_tags": [
            {"tag": tag, "count": int(cnt)}
            for tag, cnt in sorted(reason_counts.items(), key=lambda x: x[1], reverse=True)[:10]
        ],
    }


def _gate_audits_for_cohort(
    *,
    region: str,
    cohort_pairs: set[tuple[str, str]],
) -> list[dict[str, Any]]:
    if not cohort_pairs:
        return []
    out: list[dict[str, Any]] = []
    items = sorted({(str(rid or "").strip(), str(uid or "").strip()) for rid, uid in cohort_pairs if str(rid or "").strip() and str(uid or "").strip()})
    if not items:
        return []
    with get_engine().connect() as conn:
        for i in range(0, len(items), 150):
            chunk = items[i : i + 150]
            where_parts: list[str] = []
            params: dict[str, Any] = {"region": region}
            for j, (rid, uid) in enumerate(chunk):
                where_parts.append(f"(run_id=:rid_{j} AND user_id=:uid_{j})")
                params[f"rid_{j}"] = rid
                params[f"uid_{j}"] = uid
            rows = conn.execute(
                text(
                    f"""
                    SELECT run_id, user_id, passed, reasons_json, metrics_json, created_at
                    FROM recommendation_gate_audit
                    WHERE region=:region
                      AND ({' OR '.join(where_parts)})
                    """
                ),
                params,
            ).mappings().all()
            out.extend(dict(r) for r in rows)
    return out


def _mean_ci(values: list[float], *, z: float = 1.96) -> tuple[float | None, float | None]:
    xs = [float(v) for v in values if v is not None]
    n = len(xs)
    if n == 0:
        return None, None
    mean = sum(xs) / n
    if n == 1:
        return mean, mean
    var = sum((x - mean) ** 2 for x in xs) / (n - 1)
    sem = math.sqrt(max(0.0, var)) / math.sqrt(n)
    lo = max(0.0, mean - z * sem)
    hi = min(1.0, mean + z * sem)
    return lo, hi


def _wilson_ci(successes: int, n: int, *, z: float = 1.96) -> tuple[float | None, float | None]:
    if n <= 0:
        return None, None
    s = max(0, min(int(successes), int(n)))
    p = s / n
    denom = 1.0 + (z**2) / n
    center = (p + (z**2) / (2.0 * n)) / denom
    margin = (z / denom) * math.sqrt((p * (1.0 - p) / n) + ((z**2) / (4.0 * (n**2))))
    return max(0.0, center - margin), min(1.0, center + margin)


def _confidence_quality(rows: list[dict[str, Any]], *, conf_key: str) -> dict[str, Any]:
    pairs: list[tuple[float, int]] = []
    for row in rows:
        conf = safe_float(row.get(conf_key))
        outcome = row.get("outcome_success")
        if conf is None or outcome is None:
            continue
        pairs.append((_clamp_conf(conf), 1 if bool(outcome) else 0))
    if not pairs:
        return {"quality_count": 0, "roc_auc": None, "average_precision": None}

    n_pos = sum(1 for _, y in pairs if y == 1)
    n_neg = len(pairs) - n_pos
    roc_auc = None
    if n_pos > 0 and n_neg > 0:
        sorted_pairs = sorted(pairs, key=lambda t: t[0])
        rank_sum_pos = 0.0
        i = 0
        n = len(sorted_pairs)
        while i < n:
            j = i + 1
            while j < n and sorted_pairs[j][0] == sorted_pairs[i][0]:
                j += 1
            avg_rank = ((i + 1) + j) / 2.0
            pos_in_group = sum(1 for _, y in sorted_pairs[i:j] if y == 1)
            rank_sum_pos += avg_rank * pos_in_group
            i = j
        roc_auc = (rank_sum_pos - (n_pos * (n_pos + 1) / 2.0)) / (n_pos * n_neg)
        roc_auc = max(0.0, min(1.0, float(roc_auc)))

    average_precision = None
    if n_pos > 0:
        sorted_desc = sorted(pairs, key=lambda t: t[0], reverse=True)
        tp = 0
        precision_sum = 0.0
        for idx, (_, y) in enumerate(sorted_desc, start=1):
            if y == 1:
                tp += 1
                precision_sum += tp / idx
        average_precision = precision_sum / n_pos
        average_precision = max(0.0, min(1.0, float(average_precision)))

    return {
        "quality_count": int(len(pairs)),
        "roc_auc": round(roc_auc, 6) if roc_auc is not None else None,
        "average_precision": round(average_precision, 6) if average_precision is not None else None,
    }


def _compute_ece(
    rows: list[dict[str, Any]],
    *,
    conf_key: str,
    hold_band: float,
    n_bins: int = 10,
) -> float | None:
    """Expected Calibration Error (ECE): Σ_bins (n_bin/N) × |mean_conf_bin − empirical_rate_bin|.

    ECE is the correct metric for probability calibration.  Per-sample MAE is bounded at ~0.40
    when confidence is clipped to [0.56, 0.72] against binary outcomes, making a 0.22 MAE threshold
    mathematically unreachable.  ECE is achievable at 0.05–0.12 with well-calibrated predictions.
    """
    pairs: list[tuple[float, float]] = []
    for row in rows:
        conf = safe_float(row.get(conf_key))
        realized_return = safe_float(row.get("realized_return"))
        if conf is None or realized_return is None:
            continue
        action = str(row.get("action") or "HOLD").upper()
        if action == "BUY":
            outcome = 1.0 if realized_return > 0.0 else 0.0
        elif action == "SELL":
            outcome = 1.0 if realized_return < 0.0 else 0.0
        else:
            outcome = 1.0 if abs(realized_return) <= hold_band else 0.0
        pairs.append((_clamp_conf(conf), outcome))
    if len(pairs) < 5:
        return None
    n = len(pairs)
    ece = 0.0
    for i in range(n_bins):
        lo = i / n_bins
        hi = (i + 1) / n_bins if i < n_bins - 1 else 1.000001
        bp = [(c, o) for c, o in pairs if c >= lo and c < hi]
        if not bp:
            continue
        nb = len(bp)
        mean_c = sum(c for c, _ in bp) / nb
        mean_o = sum(o for _, o in bp) / nb
        ece += (nb / n) * abs(mean_c - mean_o)
    return round(ece, 6)


def _window_metrics(
    rows: list[dict[str, Any]],
    *,
    hold_band: float,
    conf_key: str = "confidence",
) -> dict[str, Any]:
    if not rows:
        return {
            "count": 0,
            "outcome_count": 0,
            "hit_rate": None,
            "avg_return": None,
            "calibration_error": None,
            "mae_calibration_error": None,
            "avg_buy_drawdown": None,
            "avg_sell_regret": None,
            "quality_count": 0,
            "roc_auc": None,
            "average_precision": None,
        }

    total = len(rows)
    outcomes = 0
    hits = 0
    ret_sum = 0.0
    ret_n = 0
    cal_errs: list[float] = []
    buy_dd: list[float] = []
    sell_regret: list[float] = []

    for row in rows:
        conf = _clamp_conf(row.get(conf_key))
        realized_return = safe_float(row.get("realized_return"))
        action = str(row.get("action") or "HOLD").upper()
        if realized_return is None:
            continue
        outcomes += 1
        ret_sum += realized_return
        ret_n += 1

        success = False
        if action == "BUY":
            success = realized_return > 0.0
        elif action == "SELL":
            success = realized_return < 0.0
        else:
            success = abs(realized_return) <= hold_band

        if success:
            hits += 1
        cal_errs.append(abs(conf - (1.0 if success else 0.0)))

        dd = safe_float(row.get("buy_drawdown"))
        if dd is not None:
            buy_dd.append(dd)
        rg = safe_float(row.get("sell_regret"))
        if rg is not None:
            sell_regret.append(rg)

    hit_lo, hit_hi = _wilson_ci(hits, outcomes)
    mae_cal = sum(cal_errs) / len(cal_errs) if cal_errs else None
    cal_lo, cal_hi = _mean_ci(cal_errs)
    ece = _compute_ece(rows, conf_key=conf_key, hold_band=hold_band)
    quality = _confidence_quality(rows, conf_key=conf_key)
    return {
        "count": total,
        "outcome_count": outcomes,
        "hit_success_count": hits,
        "hit_rate": round(hits / outcomes, 6) if outcomes > 0 else None,
        "hit_rate_ci_low": round(hit_lo, 6) if hit_lo is not None else None,
        "hit_rate_ci_high": round(hit_hi, 6) if hit_hi is not None else None,
        "avg_return": round(ret_sum / ret_n, 6) if ret_n > 0 else None,
        # calibration_error is ECE (Expected Calibration Error) — the gate metric.
        # ECE = Σ_bins (n/N)×|mean_conf_bin − empirical_rate_bin|; threshold 0.12.
        # mae_calibration_error retains the old per-sample MAE for backward diagnostics.
        "calibration_error": ece,
        "mae_calibration_error": round(mae_cal, 6) if mae_cal is not None else None,
        "calibration_error_ci_low": round(cal_lo, 6) if cal_lo is not None else None,
        "calibration_error_ci_high": round(cal_hi, 6) if cal_hi is not None else None,
        "avg_buy_drawdown": round(sum(buy_dd) / len(buy_dd), 6) if buy_dd else None,
        "avg_sell_regret": round(sum(sell_regret) / len(sell_regret), 6) if sell_regret else None,
        "quality_count": quality.get("quality_count"),
        "roc_auc": quality.get("roc_auc"),
        "average_precision": quality.get("average_precision"),
    }


def _model_calibration_error(
    rows: list[dict[str, Any]],
    *,
    hold_band: float,
    conf_key: str,
) -> float | None:
    metrics = _window_metrics(rows, hold_band=hold_band, conf_key=conf_key)
    return safe_float(metrics.get("calibration_error"))


def _decision_return(action: str, realized_return: float | None, hold_band: float) -> float | None:
    if realized_return is None:
        return None
    a = str(action or "HOLD").upper()
    if a == "BUY":
        return realized_return
    if a == "SELL":
        return -realized_return
    if abs(realized_return) <= hold_band:
        return 0.0
    return -abs(realized_return)


def _decision_skill_metrics(rows: list[dict[str, Any]], *, hold_band: float) -> dict[str, Any]:
    model_returns: list[float] = []
    hold_returns: list[float] = []
    buy_returns: list[float] = []
    benchmark_returns: list[float] = []

    for row in rows:
        realized = safe_float(row.get("realized_return"))
        if realized is None:
            continue
        action = str(row.get("action") or "HOLD")
        model_ret = _decision_return(action, realized, hold_band)
        hold_ret = _decision_return("HOLD", realized, hold_band)
        buy_ret = _decision_return("BUY", realized, hold_band)
        if model_ret is not None:
            model_returns.append(float(model_ret))
        if hold_ret is not None:
            hold_returns.append(float(hold_ret))
        if buy_ret is not None:
            buy_returns.append(float(buy_ret))
        bret = safe_float(row.get("benchmark_return"))
        if bret is not None:
            benchmark_returns.append(float(bret))

    def _avg(xs: list[float]) -> float | None:
        return (sum(xs) / len(xs)) if xs else None

    avg_model = _avg(model_returns)
    avg_hold = _avg(hold_returns)
    avg_buy = _avg(buy_returns)
    avg_bench = _avg(benchmark_returns)
    return {
        "avg_decision_return": round(avg_model, 6) if avg_model is not None else None,
        "avg_baseline_hold_return": round(avg_hold, 6) if avg_hold is not None else None,
        "avg_baseline_buy_return": round(avg_buy, 6) if avg_buy is not None else None,
        "avg_baseline_benchmark_return": round(avg_bench, 6) if avg_bench is not None else None,
        "alpha_vs_hold": round(avg_model - avg_hold, 6) if avg_model is not None and avg_hold is not None else None,
        "alpha_vs_buy": round(avg_model - avg_buy, 6) if avg_model is not None and avg_buy is not None else None,
        "alpha_vs_benchmark": round(avg_model - avg_bench, 6) if avg_model is not None and avg_bench is not None else None,
    }


def _time_split_rows(
    rows: list[dict[str, Any]],
    *,
    now_dt: datetime,
    train_window_days: int,
    test_window_days: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    test_cutoff = now_dt - timedelta(days=max(1, int(test_window_days)))
    train_start = test_cutoff - timedelta(days=max(1, int(train_window_days)))
    train_rows: list[dict[str, Any]] = []
    test_rows: list[dict[str, Any]] = []
    malformed = 0
    for row in rows:
        ts = _parse_ts(row.get("created_at"))
        if ts is None:
            malformed += 1
            continue
        if ts >= test_cutoff:
            test_rows.append(row)
        elif ts >= train_start:
            train_rows.append(row)
    integrity = {
        "train_window_days": int(train_window_days),
        "test_window_days": int(test_window_days),
        "train_start": train_start.isoformat(),
        "test_cutoff": test_cutoff.isoformat(),
        "train_count": len(train_rows),
        "test_count": len(test_rows),
        "malformed_ts_rows": int(malformed),
    }
    return train_rows, test_rows, integrity


def _apply_symbol_embargo(
    *,
    train_rows: list[dict[str, Any]],
    test_rows: list[dict[str, Any]],
    test_cutoff: datetime,
    symbol_embargo_days: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    embargo_days = max(0, int(symbol_embargo_days))
    if embargo_days <= 0:
        train_symbols = {str(r.get("symbol") or "").upper() for r in train_rows if str(r.get("symbol") or "").strip()}
        test_symbols = {str(r.get("symbol") or "").upper() for r in test_rows if str(r.get("symbol") or "").strip()}
        overlap = sorted(train_symbols.intersection(test_symbols))
        return test_rows, {
            "symbol_embargo_days": 0,
            "symbol_embargo_purged_test_rows": 0,
            "symbol_embargo_boundary_symbols": 0,
            "symbol_overlap_after_purge": len(overlap),
            "symbol_disjoint_ok": len(overlap) == 0,
            "symbol_embargo_ok": True,
        }

    boundary_start = test_cutoff - timedelta(days=embargo_days)
    boundary_end = test_cutoff + timedelta(days=embargo_days)

    train_last_ts: dict[str, datetime] = {}
    for row in train_rows:
        sym = str(row.get("symbol") or "").upper().strip()
        ts = _parse_ts(row.get("created_at"))
        if not sym or ts is None:
            continue
        prev = train_last_ts.get(sym)
        if prev is None or ts > prev:
            train_last_ts[sym] = ts

    boundary_symbols = {
        sym
        for sym, ts in train_last_ts.items()
        if ts >= boundary_start
    }
    kept: list[dict[str, Any]] = []
    purged = 0
    for row in test_rows:
        sym = str(row.get("symbol") or "").upper().strip()
        ts = _parse_ts(row.get("created_at"))
        if sym and ts is not None and sym in boundary_symbols and ts <= boundary_end:
            purged += 1
            continue
        kept.append(row)

    train_symbols = set(train_last_ts.keys())
    kept_symbols = {str(r.get("symbol") or "").upper() for r in kept if str(r.get("symbol") or "").strip()}
    overlap = sorted(train_symbols.intersection(kept_symbols))
    return kept, {
        "symbol_embargo_days": embargo_days,
        "symbol_embargo_purged_test_rows": int(purged),
        "symbol_embargo_boundary_symbols": int(len(boundary_symbols)),
        "symbol_overlap_after_purge": int(len(overlap)),
        "symbol_disjoint_ok": len(overlap) == 0,
        "symbol_embargo_ok": True,
    }


def _metrics_with_thresholds(
    *,
    metrics: dict[str, Any],
    gate_pass_rate: float | None,
    turnover_cost_bps: float | None,
    min_hit_rate: float,
    max_calibration_error: float,
    max_avg_buy_drawdown: float,
    max_turnover_cost_bps: float,
    min_gate_pass_rate: float,
    min_outcomes: int,
    avg_decision_regret: float | None = None,
    max_avg_decision_regret: float | None = None,
    avg_alpha_vs_hold: float | None = None,
    min_alpha_vs_hold: float | None = None,
    avg_alpha_vs_benchmark: float | None = None,
    min_alpha_vs_benchmark: float | None = None,
) -> dict[str, Any]:
    hit_for_gate = metrics.get("hit_rate_ci_low")
    if hit_for_gate is None:
        hit_for_gate = metrics.get("hit_rate")
    # Gate on ECE (calibration_error) directly — ECE is a point estimate that doesn't require CI.
    # The old MAE ci_high path is retained as a fallback for any legacy metric dict that lacks ECE.
    cal_for_gate = metrics.get("calibration_error")
    if cal_for_gate is None:
        cal_for_gate = metrics.get("calibration_error_ci_high")
    checks = {
        "min_outcomes": int(metrics.get("outcome_count") or 0) >= int(min_outcomes),
        "hit_rate": (hit_for_gate is not None) and float(hit_for_gate) >= float(min_hit_rate),
        "calibration_error": (cal_for_gate is not None) and float(cal_for_gate) <= float(max_calibration_error),
        "avg_buy_drawdown": (metrics.get("avg_buy_drawdown") is None)
        or abs(float(metrics["avg_buy_drawdown"])) <= float(max_avg_buy_drawdown),
        "gate_pass_rate": (gate_pass_rate is None) or float(gate_pass_rate) >= float(min_gate_pass_rate),
        "turnover_cost_bps": (turnover_cost_bps is None) or float(turnover_cost_bps) <= float(max_turnover_cost_bps),
    }
    if max_avg_decision_regret is not None:
        checks["avg_decision_regret"] = (avg_decision_regret is not None) and float(avg_decision_regret) <= float(max_avg_decision_regret)
    if min_alpha_vs_hold is not None:
        checks["alpha_vs_hold"] = (avg_alpha_vs_hold is not None) and float(avg_alpha_vs_hold) >= float(min_alpha_vs_hold)
    if min_alpha_vs_benchmark is not None:
        checks["alpha_vs_benchmark"] = (avg_alpha_vs_benchmark is None) or float(avg_alpha_vs_benchmark) >= float(min_alpha_vs_benchmark)
    failed_checks = [k for k, v in checks.items() if not bool(v)]
    return {"passed": all(checks.values()), "checks": checks, "failed_checks": failed_checks}


def run_recommendation_eval(
    *,
    region: str | None = None,
    max_rows: int = 2000,
    mode: str = "offline",
    rolling_windows_days: list[int] | None = None,
    min_hit_rate: float = 0.52,
    max_calibration_error: float = 0.12,
    max_avg_buy_drawdown: float = 0.18,
    max_turnover_cost_bps: float = 35.0,
    min_gate_pass_rate: float = 0.35,
    min_outcomes: int = 30,
    min_segment_outcomes: int = 20,
    min_active_segments: int = 2,
    hold_band: float = 0.03,
    turnover_cost_bps: float = 10.0,
    train_window_days: int = 365,
    test_window_days: int = 180,
    enforce_time_split: bool = True,
    max_avg_decision_regret: float = 0.08,
    synthesize_shadow_segments: bool = True,
    calibration_bins: int = 10,
    min_segment_calibration_samples: int = 40,
    required_consecutive_passes: int = 5,
    drift_hit_rate_drop_limit: float = 0.05,
    drift_calibration_increase_limit: float = 0.03,
    symbol_embargo_days: int = 14,
    require_symbol_disjoint_split: bool = False,
    min_alpha_vs_hold: float = 0.0,
    min_alpha_vs_benchmark: float = 0.0,
    confidence_model_version: str | None = None,
    offline_pool_multiplier: int = 8,
    offline_segment_balancing: bool = True,
    strict_offline_active_segment_requirement: bool = True,
    allow_proxy_offline: bool = False,
) -> dict[str, Any]:
    require_table("evaluation_runs")
    require_table("evaluation_metrics")
    require_table("user_recommendations")
    require_table("user_investment_policy")
    require_table("recommendation_gate_audit")

    reg = (region or "us").strip().lower() or "us"
    eval_mode = (mode or "offline").strip().lower()
    if eval_mode not in _VALID_MODES:
        raise ValueError("mode must be one of: offline, shadow")
    eval_type = "recommendation_backtest_shadow" if eval_mode == "shadow" else "recommendation_backtest_offline"
    offline_pool_multiplier_eff = max(1, int(offline_pool_multiplier))
    pool_limit = max(10, int(max_rows))
    if eval_mode == "offline":
        pool_limit = max(pool_limit, pool_limit * offline_pool_multiplier_eff)
    windows = sorted({int(x) for x in (rolling_windows_days or list(_HORIZON_WINDOWS_DAYS)) if int(x) > 0})
    if not windows:
        windows = list(_HORIZON_WINDOWS_DAYS)
    # Offline recommendation quality should reflect user-facing outputs only.
    status_filter = ["approved"] if eval_mode == "offline" else None
    eval_id = uuid.uuid4().hex
    now = now_iso()

    with get_engine().begin() as conn:
        resolved_model_version = _resolve_confidence_model_version(
            conn=conn,
            region=reg,
            requested=confidence_model_version,
        )
        conn.execute(
            text(
                f"""
                INSERT INTO evaluation_runs (
                  eval_id, eval_type, region, status,
                  config_json, summary_json, error,
                  created_at, started_at, completed_at, updated_at
                ) VALUES (
                  :eval_id, :eval_type, :region, 'running',
                  {json_bind('config_json')}, {json_bind('summary_json')}, NULL,
                  {ts_bind('created_at')}, {ts_bind('started_at')}, NULL, {ts_bind('updated_at')}
                )
                """
            ),
            {
                "eval_id": eval_id,
                "eval_type": eval_type,
                "region": reg,
                "config_json": dumps_json(
                    {
                        "max_rows": int(max_rows),
                        "pool_limit": int(pool_limit),
                        "mode": eval_mode,
                        "confidence_model_version": resolved_model_version,
                        "rolling_windows_days": windows,
                        "thresholds": {
                            "min_hit_rate": min_hit_rate,
                            "max_calibration_error": max_calibration_error,
                            "max_avg_buy_drawdown": max_avg_buy_drawdown,
                            "max_turnover_cost_bps": max_turnover_cost_bps,
                            "min_gate_pass_rate": min_gate_pass_rate,
                            "min_outcomes": min_outcomes,
                            "min_segment_outcomes": min_segment_outcomes,
                            "min_active_segments": min_active_segments,
                            "hold_band": hold_band,
                            "turnover_cost_bps": turnover_cost_bps,
                            "max_avg_decision_regret": max_avg_decision_regret,
                            "train_window_days": train_window_days,
                            "test_window_days": test_window_days,
                            "enforce_time_split": bool(enforce_time_split),
                            "synthesize_shadow_segments": bool(synthesize_shadow_segments),
                            "calibration_bins": int(calibration_bins),
                            "min_segment_calibration_samples": int(min_segment_calibration_samples),
                            "required_consecutive_passes": int(required_consecutive_passes),
                            "drift_hit_rate_drop_limit": float(drift_hit_rate_drop_limit),
                            "drift_calibration_increase_limit": float(drift_calibration_increase_limit),
                            "symbol_embargo_days": int(symbol_embargo_days),
                            "require_symbol_disjoint_split": bool(require_symbol_disjoint_split),
                            "min_alpha_vs_hold": float(min_alpha_vs_hold),
                            "min_alpha_vs_benchmark": float(min_alpha_vs_benchmark),
                            "offline_pool_multiplier": int(offline_pool_multiplier_eff),
                            "offline_segment_balancing": bool(offline_segment_balancing),
                            "offline_symbol_cap": int(_DEFAULT_OFFLINE_SYMBOL_CAP),
                            "strict_offline_active_segment_requirement": bool(strict_offline_active_segment_requirement),
                        },
                    }
                ),
                "summary_json": dumps_json({}),
                "created_at": now,
                "started_at": now,
                "updated_at": now,
            },
        )

    try:
        with get_engine().connect() as conn:
            if status_filter:
                status_binds = ", ".join(f":status_{i}" for i in range(len(status_filter)))
                sql = (
                    f"""
                    SELECT recommendation_id, run_id, user_id, symbol, action, confidence, position_size_pct, status,
                           target_json, risk_json, data_quality_score, freshness_score, created_at
                    FROM user_recommendations
                    WHERE region=:region
                      AND lower(COALESCE(status, '')) IN ({status_binds})
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                )
                params: dict[str, Any] = {"region": reg, "lim": int(pool_limit)}
                for i, st in enumerate(status_filter):
                    params[f"status_{i}"] = st
                if _column_exists(conn, "user_recommendations", "confidence_model_version") and resolved_model_version:
                    sql = sql.replace(
                        "ORDER BY created_at DESC",
                        "  AND COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') = :confidence_model_version\n"
                        "                    ORDER BY created_at DESC",
                    )
                    params["confidence_model_version"] = resolved_model_version
                rows = conn.execute(text(sql), params).mappings().all()
            else:
                sql = """
                    SELECT recommendation_id, run_id, user_id, symbol, action, confidence, position_size_pct, status,
                           target_json, risk_json, data_quality_score, freshness_score, created_at
                    FROM user_recommendations
                    WHERE region=:region
                """
                params = {"region": reg, "lim": int(pool_limit)}
                if _column_exists(conn, "user_recommendations", "confidence_model_version") and resolved_model_version:
                    sql += "\n  AND COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') = :confidence_model_version"
                    params["confidence_model_version"] = resolved_model_version
                sql += "\nORDER BY created_at DESC\nLIMIT :lim"
                rows = conn.execute(text(sql), params).mappings().all()

            users = sorted({str(r.get("user_id") or "") for r in rows if r.get("user_id")})
            policy_by_user: dict[str, dict[str, Any]] = {}
            if users:
                user_binds = ", ".join(f":uid_{i}" for i in range(len(users)))
                pol_sql = (
                    f"""
                    SELECT user_id, risk_profile, horizon_years
                    FROM user_investment_policy
                    WHERE region=:region AND user_id IN ({user_binds})
                    """
                )
                pol_params: dict[str, Any] = {"region": reg}
                for i, uid in enumerate(users):
                    pol_params[f"uid_{i}"] = uid
                pol_rows = conn.execute(text(pol_sql), pol_params).mappings().all()
                policy_by_user = {str(p.get("user_id") or ""): dict(p) for p in pol_rows}

            fetched_rows = [dict(r) for r in rows]
            rec_ids_fetched = [
                str(r.get("recommendation_id") or "").strip()
                for r in fetched_rows
                if str(r.get("recommendation_id") or "").strip()
            ]
            pit_available = bool(has_table("evaluation_outcomes_pit"))
            pit_outcomes_by_rec: dict[str, dict[str, Any]] = {}
            if pit_available and rec_ids_fetched:
                pit_outcomes_by_rec = fetch_pit_outcomes(
                    conn=conn,
                    region=reg,
                    recommendation_ids=rec_ids_fetched,
                    matured_only=bool(eval_mode == "offline" and not allow_proxy_offline),
                )
            pit_enforced = bool(pit_available and pit_outcomes_by_rec)
            now_dt = datetime.now(timezone.utc)
            offline_selection: dict[str, Any] = {
                "enabled": bool(eval_mode == "offline"),
                "pool_limit": int(pool_limit),
                "pool_fetched": int(len(fetched_rows)),
                "segment_balancing": bool(offline_segment_balancing),
                "symbol_cap": int(_DEFAULT_OFFLINE_SYMBOL_CAP),
                "matured_candidates": None,
                "selected_rows": None,
                "selected_unique_symbols": None,
                "segment_counts_selected_top": [],
                "symbol_counts_selected_top": [],
                "pit_enabled": bool(pit_available),
                "pit_matches": int(len(pit_outcomes_by_rec)),
                "pit_enforced": bool(pit_enforced),
            }
            recs = fetched_rows
            if eval_mode == "offline":
                matured_candidates: list[dict[str, Any]] = []
                for rec in fetched_rows:
                    rec_id = str(rec.get("recommendation_id") or "").strip()
                    pit_row = pit_outcomes_by_rec.get(rec_id) if rec_id else None
                    if pit_enforced:
                        if pit_row is None:
                            continue
                        item = dict(rec)
                        item["_pit_outcome"] = pit_row
                        item["_eval_segment"] = str(pit_row.get("segment") or "").strip() or "unknown"
                        matured_candidates.append(item)
                        continue
                    created_at = _parse_ts(rec.get("created_at"))
                    if created_at is None:
                        continue
                    user_id = str(rec.get("user_id") or "")
                    policy = policy_by_user.get(user_id, {})
                    risk_profile = str(policy.get("risk_profile") or "").strip().lower() or "unknown"
                    hz_years = None
                    try:
                        hz_years = int(policy.get("horizon_years")) if policy.get("horizon_years") is not None else None
                    except Exception:
                        hz_years = None
                    horizon_days = _horizon_days(hz_years)
                    if now_dt < (created_at + timedelta(days=max(1, int(horizon_days)))):
                        continue
                    item = dict(rec)
                    if pit_row is not None:
                        item["_pit_outcome"] = pit_row
                    item["_eval_segment"] = _segment_key(risk_profile, hz_years)
                    matured_candidates.append(item)

                selected_rows: list[dict[str, Any]] = []
                symbol_cap = max(1, int(_DEFAULT_OFFLINE_SYMBOL_CAP))
                if bool(offline_segment_balancing):
                    by_segment: dict[str, list[dict[str, Any]]] = defaultdict(list)
                    for item in matured_candidates:
                        by_segment[str(item.get("_eval_segment") or "unknown")].append(item)
                    segment_order = sorted(by_segment.keys(), key=lambda s: (-len(by_segment[s]), s))
                    seg_idx = {seg: 0 for seg in segment_order}
                    symbol_counts: dict[str, int] = defaultdict(int)
                    while len(selected_rows) < int(max_rows):
                        progressed = False
                        for seg in segment_order:
                            i = int(seg_idx.get(seg) or 0)
                            seg_rows = by_segment.get(seg, [])
                            if i >= len(seg_rows):
                                continue
                            candidate = seg_rows[i]
                            seg_idx[seg] = i + 1
                            sym = str(candidate.get("symbol") or "").upper()
                            if sym and int(symbol_counts.get(sym) or 0) >= int(symbol_cap):
                                progressed = True
                                continue
                            selected_rows.append(candidate)
                            if sym:
                                symbol_counts[sym] = int(symbol_counts.get(sym) or 0) + 1
                            progressed = True
                            if len(selected_rows) >= int(max_rows):
                                break
                        if not progressed:
                            break
                else:
                    symbol_counts: dict[str, int] = defaultdict(int)
                    for candidate in matured_candidates:
                        sym = str(candidate.get("symbol") or "").upper()
                        if sym and int(symbol_counts.get(sym) or 0) >= int(symbol_cap):
                            continue
                        selected_rows.append(candidate)
                        if sym:
                            symbol_counts[sym] = int(symbol_counts.get(sym) or 0) + 1
                        if len(selected_rows) >= int(max_rows):
                            break

                seg_counts: dict[str, int] = defaultdict(int)
                sym_counts: dict[str, int] = defaultdict(int)
                for item in selected_rows:
                    seg_counts[str(item.get("_eval_segment") or "unknown")] += 1
                    sym = str(item.get("symbol") or "").upper()
                    if sym:
                        sym_counts[sym] += 1
                seg_counts_top = sorted(seg_counts.items(), key=lambda kv: (-int(kv[1]), kv[0]))[:10]
                sym_counts_top = sorted(sym_counts.items(), key=lambda kv: (-int(kv[1]), kv[0]))[:10]
                recs = selected_rows
                offline_selection["matured_candidates"] = int(len(matured_candidates))
                offline_selection["selected_rows"] = int(len(selected_rows))
                offline_selection["selected_unique_symbols"] = int(len(sym_counts))
                offline_selection["segment_counts_selected_top"] = [
                    {"segment": seg, "count": int(cnt)}
                    for seg, cnt in seg_counts_top
                ]
                offline_selection["symbol_counts_selected_top"] = [
                    {"symbol": sym, "count": int(cnt)}
                    for sym, cnt in sym_counts_top
                ]

            rec_tss = [_parse_ts(r.get("created_at")) for r in recs]
            rec_tss = [x for x in rec_tss if x is not None]
            if rec_tss and recs and has_table("market_price_daily"):
                earliest = min(rec_tss) - timedelta(days=10)
                symbols = sorted({str(r.get("symbol") or "").upper() for r in recs if r.get("symbol")})
                for b in _BENCHMARK_CANDIDATES:
                    if b not in symbols:
                        symbols.append(b)
                price_by_symbol: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
                if symbols:
                    sym_chunks = [symbols[i : i + 200] for i in range(0, len(symbols), 200)]
                    for chunk in sym_chunks:
                        binds = ", ".join(f":sym_{i}" for i in range(len(chunk)))
                        psql = (
                            f"""
                            SELECT symbol, ts, close
                            FROM market_price_daily
                            WHERE region=:region
                              AND ts >= :start_ts
                              AND symbol IN ({binds})
                            ORDER BY symbol ASC, ts ASC
                            """
                        )
                        pparams: dict[str, Any] = {"region": reg, "start_ts": earliest}
                        for i, sym in enumerate(chunk):
                            pparams[f"sym_{i}"] = sym
                        p_rows = conn.execute(text(psql), pparams).mappings().all()
                        for pr in p_rows:
                            sym = str(pr.get("symbol") or "").upper()
                            ts = _parse_ts(pr.get("ts"))
                            close = safe_float(pr.get("close"))
                            if not sym or ts is None or close is None:
                                continue
                            price_by_symbol[sym].append((ts, close))
                else:
                    price_by_symbol = defaultdict(list)
            else:
                price_by_symbol = defaultdict(list)

        total = len(recs)
        if total == 0:
            summary = {
                "mode": eval_mode,
                "total": 0,
                "message": "no_recommendations" if eval_mode != "offline" else "no_matured_recommendations",
                "confidence_model_version": resolved_model_version,
                "offline_cohort_selection": offline_selection,
            }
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
        weighted_ret = 0.0
        weight_den = 0.0
        enriched_rows: list[dict[str, Any]] = []
        segment_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
        run_weights_by_user: dict[str, dict[str, dict[str, float]]] = defaultdict(dict)
        run_created_by_user: dict[str, dict[str, datetime]] = defaultdict(dict)
        synth_specs = _target_segment_specs() if bool(synthesize_shadow_segments) and eval_mode == "shadow" else []

        for r in recs:
            symbol = str(r.get("symbol") or "").upper()
            action = _action_bucket(r.get("action"))
            created_at = _parse_ts(r.get("created_at"))
            if not symbol or created_at is None:
                continue
            rec = dict(r)
            recommendation_id = str(rec.get("recommendation_id") or "").strip()
            pit_outcome = None
            if recommendation_id:
                pit_outcome = rec.get("_pit_outcome")
                if not isinstance(pit_outcome, dict):
                    pit_outcome = pit_outcomes_by_rec.get(recommendation_id)
            if eval_mode == "offline" and pit_enforced and not isinstance(pit_outcome, dict):
                continue
            user_id = str(rec.get("user_id") or "")
            policy = policy_by_user.get(user_id, {})
            risk_profile = str(policy.get("risk_profile") or "").strip().lower() or "unknown"
            hz_years = None
            try:
                hz_years = int(policy.get("horizon_years")) if policy.get("horizon_years") is not None else None
            except Exception:
                hz_years = None

            horizon_days = _horizon_days(hz_years)
            series = price_by_symbol.get(symbol) or []
            if isinstance(pit_outcome, dict):
                horizon_days = int(safe_float(pit_outcome.get("horizon_days"), horizon_days) or horizon_days)
                snapshot = {
                    "realized_return": safe_float(pit_outcome.get("realized_return")),
                    "buy_drawdown": None,
                    "sell_regret": None,
                    "outcome_success": (
                        bool(pit_outcome.get("outcome_success"))
                        if pit_outcome.get("outcome_success") is not None
                        else None
                    ),
                    "entry_ts": pit_outcome.get("entry_ts"),
                    "exit_ts": pit_outcome.get("exit_ts"),
                    "entry_px": safe_float(pit_outcome.get("entry_px")),
                    "exit_px": safe_float(pit_outcome.get("exit_px")),
                    "outcome_proxy": bool(pit_outcome.get("outcome_proxy")),
                }
            else:
                snapshot = _compute_outcome_snapshot(
                    series=series,
                    created_at=created_at,
                    action=action,
                    horizon_days=horizon_days,
                    now_dt=now_dt,
                    hold_band=hold_band,
                    require_matured=True,
                )
                snapshot["outcome_proxy"] = False

            dq = safe_float(rec.get("data_quality_score"), 50.0) or 50.0
            fr = safe_float(rec.get("freshness_score"), 50.0) or 50.0
            q_bucket = "high_quality" if dq >= 70 and fr >= 70 else ("medium_quality" if dq >= 50 else "low_quality")
            conf = _clamp_conf(rec.get("confidence"))
            seg = str((pit_outcome or {}).get("segment") or "").strip() if isinstance(pit_outcome, dict) else ""
            if not seg:
                seg = _segment_key(risk_profile, hz_years)
            rec["segment"] = seg
            rec["horizon_days"] = horizon_days
            rec["realized_return"] = snapshot.get("realized_return")
            rec["buy_drawdown"] = snapshot.get("buy_drawdown")
            rec["sell_regret"] = snapshot.get("sell_regret")
            rec["outcome_success"] = snapshot.get("outcome_success")
            rec["outcome_proxy"] = bool(snapshot.get("outcome_proxy"))
            rec["is_synthetic_segment"] = False
            rec["confidence_raw"] = conf
            rec["entry_price"] = safe_float(snapshot.get("entry_px"))
            rec["confidence_feature_raw"] = _feature_confidence(
                row=rec,
                action=action,
                base_conf=conf,
                entry_price=safe_float(snapshot.get("entry_px")),
            )
            enriched_rows.append(rec)
            if snapshot.get("outcome_success") is not None:
                buckets[q_bucket].append(1.0 if bool(snapshot.get("outcome_success")) else 0.0)
            segment_rows[seg].append(rec)

            if snapshot.get("realized_return") is not None:
                w = max(0.0, safe_float(rec.get("position_size_pct"), 0.0) or 0.0)
                weighted_ret += w * float(snapshot.get("realized_return") or 0.0)
                weight_den += w

            if user_id and rec.get("run_id"):
                rid = str(rec.get("run_id") or "")
                if rid:
                    run_map = run_weights_by_user[user_id].setdefault(rid, {})
                    run_map[symbol] = max(0.0, safe_float(rec.get("position_size_pct"), 0.0) or 0.0)
                    existing_ts = run_created_by_user[user_id].get(rid)
                    if existing_ts is None or created_at < existing_ts:
                        run_created_by_user[user_id][rid] = created_at

            # Synthetic policy overlays for missing cohorts (phase-2 coverage expansion).
            if synth_specs and series:
                for synth_risk, synth_h_key, synth_h_days in synth_specs:
                    synth_seg = f"risk:{synth_risk}|horizon:{synth_h_key}"
                    # Keep original realized path for identical segment to avoid duplication.
                    if synth_seg == seg:
                        continue
                    synth_snapshot = _compute_outcome_snapshot(
                        series=series,
                        created_at=created_at,
                        action=action,
                        horizon_days=synth_h_days,
                        now_dt=now_dt,
                        hold_band=hold_band,
                        require_matured=True,
                    )
                    synth_rec = dict(rec)
                    synth_rec["segment"] = synth_seg
                    synth_rec["horizon_days"] = int(synth_h_days)
                    synth_rec["realized_return"] = synth_snapshot.get("realized_return")
                    synth_rec["buy_drawdown"] = synth_snapshot.get("buy_drawdown")
                    synth_rec["sell_regret"] = synth_snapshot.get("sell_regret")
                    synth_rec["outcome_success"] = synth_snapshot.get("outcome_success")
                    synth_rec["is_synthetic_segment"] = True
                    synth_conf = _clamp_conf(conf * float(_RISK_CONF_MULT.get(synth_risk, 1.0)))
                    synth_rec["confidence"] = synth_conf
                    synth_rec["confidence_raw"] = synth_conf
                    synth_rec["entry_price"] = safe_float(synth_snapshot.get("entry_px"))
                    synth_rec["confidence_feature_raw"] = _feature_confidence(
                        row=synth_rec,
                        action=action,
                        base_conf=synth_conf,
                        entry_price=safe_float(synth_snapshot.get("entry_px")),
                    )
                    enriched_rows.append(synth_rec)
                    segment_rows[synth_seg].append(synth_rec)

        # In shadow mode, prefer matured outcomes but allow proxy fallback to keep
        # monitoring continuity when fresh labels are sparse.
        for rec in enriched_rows:
            if rec.get("outcome_proxy") is None:
                rec["outcome_proxy"] = False
        matured_real_count = sum(
            1
            for rec in enriched_rows
            if not bool(rec.get("is_synthetic_segment")) and rec.get("outcome_success") is not None
        )
        proxy_outcomes_used = False
        if eval_mode != "offline" and matured_real_count < max(1, int(min_outcomes)):
            for rec in enriched_rows:
                if rec.get("outcome_success") is not None:
                    continue
                symbol = str(rec.get("symbol") or "").upper()
                action = _action_bucket(rec.get("action"))
                created_at = _parse_ts(rec.get("created_at"))
                horizon_days = int(rec.get("horizon_days") or 63)
                if not symbol or created_at is None:
                    continue
                series = price_by_symbol.get(symbol) or []
                snapshot = _compute_outcome_snapshot(
                    series=series,
                    created_at=created_at,
                    action=action,
                    horizon_days=horizon_days,
                    now_dt=now_dt,
                    hold_band=hold_band,
                    require_matured=False,
                )
                if snapshot.get("outcome_success") is None:
                    continue
                rec["realized_return"] = snapshot.get("realized_return")
                rec["buy_drawdown"] = snapshot.get("buy_drawdown")
                rec["sell_regret"] = snapshot.get("sell_regret")
                rec["outcome_success"] = snapshot.get("outcome_success")
                rec["entry_price"] = safe_float(snapshot.get("entry_px"))
                rec["confidence_feature_raw"] = _feature_confidence(
                    row=rec,
                    action=action,
                    base_conf=_clamp_conf(rec.get("confidence")),
                    entry_price=safe_float(snapshot.get("entry_px")),
                )
                rec["outcome_proxy"] = True
                proxy_outcomes_used = True

        real_enriched_rows = [r for r in enriched_rows if not bool(r.get("is_synthetic_segment"))]
        matured_real_outcomes_all = sum(
            1
            for r in real_enriched_rows
            if r.get("outcome_success") is not None and not bool(r.get("outcome_proxy"))
        )
        proxy_real_outcomes_all = sum(
            1
            for r in real_enriched_rows
            if r.get("outcome_success") is not None and bool(r.get("outcome_proxy"))
        )
        train_rows, test_rows, split_integrity = _time_split_rows(
            real_enriched_rows,
            now_dt=now_dt,
            train_window_days=max(30, int(train_window_days)),
            test_window_days=max(7, int(test_window_days)),
        )
        if bool(enforce_time_split) and int(split_integrity.get("train_count") or 0) == 0 and len(real_enriched_rows) >= int(min_outcomes + min_segment_outcomes):
            ordered = sorted(
                [r for r in real_enriched_rows if _parse_ts(r.get("created_at")) is not None],
                key=lambda r: _parse_ts(r.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc),
            )
            cut = max(int(min_segment_outcomes), min(len(ordered) - 1, int(len(ordered) * 0.4)))
            if cut > 0 and cut < len(ordered):
                train_rows = ordered[:cut]
                test_rows = ordered[cut:]
                split_integrity["fallback_strategy"] = "chronological_within_sample"
                split_integrity["train_count"] = len(train_rows)
                split_integrity["test_count"] = len(test_rows)
        split_integrity["symbol_embargo_applied"] = False
        split_integrity["symbol_embargo_days"] = int(max(0, int(symbol_embargo_days)))
        split_integrity["symbol_embargo_purged_test_rows"] = 0
        split_integrity["symbol_overlap_after_purge"] = None
        split_integrity["symbol_disjoint_ok"] = True
        split_integrity["symbol_embargo_ok"] = True
        test_cutoff_dt = _parse_ts(split_integrity.get("test_cutoff")) or now_dt
        if bool(enforce_time_split):
            test_rows, leakage = _apply_symbol_embargo(
                train_rows=train_rows,
                test_rows=test_rows,
                test_cutoff=test_cutoff_dt,
                symbol_embargo_days=int(symbol_embargo_days),
            )
            split_integrity["symbol_embargo_applied"] = True
            split_integrity.update(leakage)
            split_integrity["test_count"] = len(test_rows)
        eval_rows = test_rows if bool(enforce_time_split) else real_enriched_rows
        eval_train_rows = train_rows if bool(enforce_time_split) else []

        cal_train = eval_train_rows if eval_train_rows else eval_rows
        global_cal_model_candidate = _fit_bin_calibration(
            cal_train,
            conf_key="confidence_feature_raw",
            outcome_key="outcome_success",
            bins=max(5, int(calibration_bins)),
        )
        action_cal_models_candidate: dict[str, dict[str, Any]] = {}
        for action_key in ("BUY", "SELL", "HOLD"):
            a_train = [r for r in cal_train if _action_bucket(r.get("action")) == action_key]
            if len(a_train) < int(_ACTION_CALIBRATION_MIN_SAMPLES):
                continue
            a_model = _fit_bin_calibration(
                a_train,
                conf_key="confidence_feature_raw",
                outcome_key="outcome_success",
                bins=max(5, int(calibration_bins)),
            )
            if a_model:
                action_cal_models_candidate[action_key] = a_model
        segment_keys = sorted({str(r.get("segment") or "") for r in (eval_rows + eval_train_rows) if str(r.get("segment") or "")})
        segment_cal_models_candidate: dict[str, dict[str, Any]] = {}
        for seg in segment_keys:
            seg_train_rows = [r for r in cal_train if str(r.get("segment") or "") == seg]
            if len(seg_train_rows) < int(min_segment_calibration_samples):
                continue
            model = _fit_bin_calibration(
                seg_train_rows,
                conf_key="confidence_feature_raw",
                outcome_key="outcome_success",
                bins=max(5, int(calibration_bins)),
            )
            if model:
                segment_cal_models_candidate[seg] = model

        def _train_guard(rows: list[dict[str, Any]], model: dict[str, Any] | None) -> tuple[bool, float | None, float | None]:
            raw_err = _model_calibration_error(rows, hold_band=hold_band, conf_key="confidence_feature_raw")
            if raw_err is None or not model:
                return False, raw_err, None
            cal_rows: list[dict[str, Any]] = []
            for row in rows:
                r = dict(row)
                r["_guard_conf"] = _apply_calibration(_clamp_conf(row.get("confidence_feature_raw")), model)
                cal_rows.append(r)
            cal_err = _model_calibration_error(cal_rows, hold_band=hold_band, conf_key="_guard_conf")
            enabled = (
                raw_err is not None
                and cal_err is not None
                and float(cal_err) <= (float(raw_err) - float(_CALIBRATION_MIN_GAIN))
            )
            return bool(enabled), raw_err, cal_err

        calibration_guard: dict[str, Any] = {
            "min_gain_required": float(_CALIBRATION_MIN_GAIN),
            "run_fallback_delta": float(_CALIBRATION_RUN_FALLBACK_DELTA),
            "global": {},
            "actions": {},
            "segments": {},
        }
        global_cal_model: dict[str, Any] | None = None
        action_cal_models: dict[str, dict[str, Any]] = {}
        segment_cal_models: dict[str, dict[str, Any]] = {}

        global_enabled, global_raw_err, global_cal_err = _train_guard(cal_train, global_cal_model_candidate)
        calibration_guard["global"] = {
            "samples": int(len(cal_train)),
            "raw_error": round(global_raw_err, 6) if global_raw_err is not None else None,
            "calibrated_error": round(global_cal_err, 6) if global_cal_err is not None else None,
            "enabled": bool(global_enabled),
        }
        if global_enabled:
            global_cal_model = global_cal_model_candidate

        for action_key, model in action_cal_models_candidate.items():
            a_train = [r for r in cal_train if _action_bucket(r.get("action")) == action_key]
            enabled, raw_err, cal_err = _train_guard(a_train, model)
            calibration_guard["actions"][action_key] = {
                "samples": int(len(a_train)),
                "raw_error": round(raw_err, 6) if raw_err is not None else None,
                "calibrated_error": round(cal_err, 6) if cal_err is not None else None,
                "enabled": bool(enabled),
            }
            if enabled:
                action_cal_models[action_key] = model

        for seg, model in segment_cal_models_candidate.items():
            seg_train_rows = [r for r in cal_train if str(r.get("segment") or "") == seg]
            enabled, raw_err, cal_err = _train_guard(seg_train_rows, model)
            calibration_guard["segments"][seg] = {
                "samples": int(len(seg_train_rows)),
                "raw_error": round(raw_err, 6) if raw_err is not None else None,
                "calibrated_error": round(cal_err, 6) if cal_err is not None else None,
                "enabled": bool(enabled),
            }
            if enabled:
                segment_cal_models[seg] = model

        for rec in eval_rows:
            seg = str(rec.get("segment") or "")
            act = _action_bucket(rec.get("action"))
            raw_conf = _clamp_conf(rec.get("confidence_feature_raw"))
            model_source = "raw"
            model = None
            if act in action_cal_models:
                model = action_cal_models.get(act)
                model_source = "action"
            elif seg in segment_cal_models:
                model = segment_cal_models.get(seg)
                model_source = "segment"
            elif global_cal_model:
                model = global_cal_model
                model_source = "global"
            rec["confidence_calibrated"] = _apply_calibration(raw_conf, model) if model else raw_conf
            rec["confidence"] = rec["confidence_calibrated"]
            rec["confidence_calibration_source"] = model_source

        overall_metrics = _window_metrics(eval_rows, hold_band=hold_band, conf_key="confidence")
        overall_metrics_raw = _window_metrics(eval_rows, hold_band=hold_band, conf_key="confidence_raw")
        train_metrics = _window_metrics(eval_train_rows, hold_band=hold_band, conf_key="confidence") if eval_train_rows else None
        train_metrics_raw = _window_metrics(eval_train_rows, hold_band=hold_band, conf_key="confidence_raw") if eval_train_rows else None
        run_level_fallback = False
        run_level_reason = None
        overall_cal_err = safe_float(overall_metrics.get("calibration_error"))
        overall_raw_err = safe_float(overall_metrics_raw.get("calibration_error"))
        if (
            overall_cal_err is not None
            and overall_raw_err is not None
            and float(overall_cal_err) > (float(overall_raw_err) + float(_CALIBRATION_RUN_FALLBACK_DELTA))
        ):
            run_level_fallback = True
            run_level_reason = "overall_calibration_degraded_vs_raw"
            for rec in eval_rows:
                raw = _clamp_conf(rec.get("confidence_raw"))
                rec["confidence"] = raw
                rec["confidence_calibrated"] = raw
                rec["confidence_calibration_source"] = "raw_run_fallback"
            overall_metrics = _window_metrics(eval_rows, hold_band=hold_band, conf_key="confidence")
            train_metrics = train_metrics_raw if train_metrics_raw is not None else train_metrics

        calibration_guard["run_level_fallback"] = {
            "enabled": bool(run_level_fallback),
            "reason": run_level_reason,
            "overall_calibration_error": round(overall_cal_err, 6) if overall_cal_err is not None else None,
            "overall_raw_calibration_error": round(overall_raw_err, 6) if overall_raw_err is not None else None,
        }

        # Turnover/cost from consecutive recommendation runs per user.
        turnover_vals: list[float] = []
        turnover_cost_vals_bps: list[float] = []
        for user_id, run_maps in run_weights_by_user.items():
            run_order = sorted(run_maps.keys(), key=lambda rid: run_created_by_user[user_id].get(rid) or datetime.min.replace(tzinfo=timezone.utc))
            prev: dict[str, float] | None = None
            for rid in run_order:
                cur = run_maps.get(rid) or {}
                if prev is None:
                    prev = cur
                    continue
                symbols = set(prev.keys()) | set(cur.keys())
                turnover = 0.5 * sum(abs((cur.get(s) or 0.0) - (prev.get(s) or 0.0)) for s in symbols)
                turnover_vals.append(turnover)
                turnover_cost_vals_bps.append(turnover * float(turnover_cost_bps))
                prev = cur

        avg_turnover = (sum(turnover_vals) / len(turnover_vals)) if turnover_vals else None
        avg_turnover_cost_bps = (sum(turnover_cost_vals_bps) / len(turnover_cost_vals_bps)) if turnover_cost_vals_bps else None

        cohort_pairs = {
            (str(r.get("run_id") or "").strip(), str(r.get("user_id") or "").strip())
            for r in eval_rows
            if str(r.get("run_id") or "").strip() and str(r.get("user_id") or "").strip()
        }
        audit_rows = _gate_audits_for_cohort(region=reg, cohort_pairs=cohort_pairs)

        # Gate pass/fail reason distribution.
        gate_reason_counts: dict[str, int] = defaultdict(int)
        gate_total = len(audit_rows)
        gate_passed = 0
        gate_by_segment: dict[str, dict[str, Any]] = defaultdict(lambda: {"total": 0, "passed": 0, "reason_counts": defaultdict(int)})
        for gr in audit_rows:
            uid = str(gr.get("user_id") or "")
            pol = policy_by_user.get(uid, {})
            try:
                hz = int(pol.get("horizon_years")) if pol.get("horizon_years") is not None else None
            except Exception:
                hz = None
            seg = _segment_key(pol.get("risk_profile"), hz)
            passed = bool(gr.get("passed"))
            if passed:
                gate_passed += 1
            gate_by_segment[seg]["total"] += 1
            gate_by_segment[seg]["passed"] += 1 if passed else 0
            reasons = loads_json(gr.get("reasons_json"), default={})
            codes = reasons.get("reason_codes") if isinstance(reasons, dict) else []
            if not isinstance(codes, list):
                codes = []
            for code in codes:
                key = str(code or "").strip().lower()
                if not key:
                    continue
                gate_reason_counts[key] += 1
                gate_by_segment[seg]["reason_counts"][key] += 1

        gate_pass_rate = (gate_passed / gate_total) if gate_total > 0 else None

        benchmark_symbol = next((sym for sym in _BENCHMARK_CANDIDATES if (price_by_symbol.get(sym) or [])), None)
        benchmark_series = price_by_symbol.get(benchmark_symbol) if benchmark_symbol else []
        benchmark_returns: list[float] = []
        decision_regrets: list[float] = []
        excess_returns: list[float] = []
        benchmark_coverage_n = 0

        for rec in eval_rows:
            created_at = _parse_ts(rec.get("created_at"))
            horizon_days = int(rec.get("horizon_days") or 63)
            if created_at is None or not benchmark_series:
                rec["benchmark_return"] = None
                rec["excess_return"] = None
                rec["decision_regret_vs_benchmark"] = None
                continue
            b_entry = _last_close_on_or_before(benchmark_series, created_at) or _first_close_on_or_after(benchmark_series, created_at)
            b_exit_target = created_at + timedelta(days=horizon_days)
            b_exit = _first_close_on_or_after(benchmark_series, b_exit_target)
            if not b_entry or not b_exit or b_entry[1] <= 0:
                rec["benchmark_return"] = None
                rec["excess_return"] = None
                rec["decision_regret_vs_benchmark"] = None
                continue
            b_ret = (b_exit[1] / b_entry[1]) - 1.0
            rec["benchmark_return"] = b_ret
            benchmark_coverage_n += 1
            realized = safe_float(rec.get("realized_return"))
            if realized is not None:
                excess = realized - b_ret
                rec["excess_return"] = excess
                excess_returns.append(excess)
            else:
                rec["excess_return"] = None
            dec_ret = _decision_return(str(rec.get("action") or "HOLD"), realized, hold_band)
            if dec_ret is not None:
                regret = max(0.0, b_ret - dec_ret)
                rec["decision_regret_vs_benchmark"] = regret
                decision_regrets.append(regret)
            else:
                rec["decision_regret_vs_benchmark"] = None
            benchmark_returns.append(b_ret)

        avg_decision_regret = (sum(decision_regrets) / len(decision_regrets)) if decision_regrets else None
        avg_benchmark_return = (sum(benchmark_returns) / len(benchmark_returns)) if benchmark_returns else None
        avg_excess_return = (sum(excess_returns) / len(excess_returns)) if excess_returns else None
        overall_skill = _decision_skill_metrics(eval_rows, hold_band=hold_band)

        segment_summary: dict[str, Any] = {}
        active_segment_checks: list[bool] = []
        for seg in segment_keys:
            seg_rows = [r for r in eval_rows if str(r.get("segment") or "") == seg]
            seg_real_rows = [r for r in seg_rows if not bool(r.get("is_synthetic_segment"))]
            sm = _window_metrics(seg_rows, hold_band=hold_band, conf_key="confidence")
            sm_raw = _window_metrics(seg_rows, hold_band=hold_band, conf_key="confidence_raw")
            seg_skill = _decision_skill_metrics(seg_rows, hold_band=hold_band)
            sm_gate = _window_metrics(seg_real_rows, hold_band=hold_band, conf_key="confidence")
            seg_skill_gate = _decision_skill_metrics(seg_real_rows, hold_band=hold_band)
            seg_gate = gate_by_segment.get(seg, {"total": 0, "passed": 0, "reason_counts": {}})
            seg_gate_rate = (seg_gate["passed"] / seg_gate["total"]) if seg_gate["total"] > 0 else None
            seg_outcomes = int(sm.get("outcome_count") or 0)
            seg_real_outcomes = int(sm_gate.get("outcome_count") or 0)
            sample_status = "active" if seg_outcomes >= int(min_segment_outcomes) else "insufficient_sample"
            gate_sample_status = "active" if seg_real_outcomes >= int(min_segment_outcomes) else "insufficient_sample"
            seg_regrets = [safe_float(r.get("decision_regret_vs_benchmark")) for r in seg_real_rows]
            seg_regrets = [x for x in seg_regrets if x is not None]
            seg_avg_regret = (sum(seg_regrets) / len(seg_regrets)) if seg_regrets else None
            seg_threshold_eval = None
            if gate_sample_status == "active":
                seg_threshold_eval = _metrics_with_thresholds(
                    metrics=sm_gate,
                    gate_pass_rate=seg_gate_rate,
                    turnover_cost_bps=avg_turnover_cost_bps,
                    min_hit_rate=min_hit_rate,
                    max_calibration_error=max_calibration_error,
                    max_avg_buy_drawdown=max_avg_buy_drawdown,
                    max_turnover_cost_bps=max_turnover_cost_bps,
                    min_gate_pass_rate=min_gate_pass_rate,
                    min_outcomes=min_segment_outcomes,
                    avg_decision_regret=seg_avg_regret,
                    max_avg_decision_regret=max_avg_decision_regret,
                    avg_alpha_vs_hold=safe_float(seg_skill_gate.get("alpha_vs_hold")),
                    min_alpha_vs_hold=min_alpha_vs_hold,
                    avg_alpha_vs_benchmark=safe_float(seg_skill_gate.get("alpha_vs_benchmark")),
                    min_alpha_vs_benchmark=min_alpha_vs_benchmark,
                )
                active_segment_checks.append(bool(seg_threshold_eval.get("passed")))
            segment_summary[seg] = {
                **sm,
                **seg_skill,
                "passed": (bool(seg_threshold_eval.get("passed")) if seg_threshold_eval is not None else None),
                "gate_pass_rate": round(seg_gate_rate, 6) if seg_gate_rate is not None else None,
                "gate_total": int(seg_gate.get("total") or 0),
                "sample_status": sample_status,
                "gate_sample_status": gate_sample_status,
                "real_count": len(seg_real_rows),
                "synthetic_count": max(0, len(seg_rows) - len(seg_real_rows)),
                "outcome_count_real": seg_real_outcomes,
                "hit_rate_real": sm_gate.get("hit_rate"),
                "calibration_error_real": sm_gate.get("calibration_error"),
                "calibration_error_ci_high_real": sm_gate.get("calibration_error_ci_high"),
                "min_segment_outcomes": int(min_segment_outcomes),
                "calibration_error_raw": sm_raw.get("calibration_error"),
                "avg_decision_regret_vs_benchmark": round(seg_avg_regret, 6) if seg_avg_regret is not None else None,
                "threshold_eval": seg_threshold_eval,
                "top_gate_reasons": sorted(
                    [{"reason": k, "count": int(v)} for k, v in dict(seg_gate.get("reason_counts") or {}).items()],
                    key=lambda x: x["count"],
                    reverse=True,
                )[:8],
            }

        # Rolling-window stability.
        window_summary: dict[str, Any] = {}
        stable = True
        any_window_with_data = False
        for wd in windows:
            cutoff = now_dt - timedelta(days=int(wd))
            w_rows = [r for r in eval_rows if (_parse_ts(r.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc)) >= cutoff]
            wm = _window_metrics(w_rows, hold_band=hold_band, conf_key="confidence")
            wm_raw = _window_metrics(w_rows, hold_band=hold_band, conf_key="confidence_raw")
            w_skill = _decision_skill_metrics(w_rows, hold_band=hold_band)
            w_regrets = [safe_float(r.get("decision_regret_vs_benchmark")) for r in w_rows]
            w_regrets = [x for x in w_regrets if x is not None]
            w_avg_regret = (sum(w_regrets) / len(w_regrets)) if w_regrets else None
            outcome_n = int(wm.get("outcome_count") or 0)
            sample_status = "active" if outcome_n >= int(min_outcomes) else "insufficient_sample"
            wr = _metrics_with_thresholds(
                metrics=wm,
                gate_pass_rate=gate_pass_rate,
                turnover_cost_bps=avg_turnover_cost_bps,
                min_hit_rate=min_hit_rate,
                max_calibration_error=max_calibration_error,
                max_avg_buy_drawdown=max_avg_buy_drawdown,
                max_turnover_cost_bps=max_turnover_cost_bps,
                min_gate_pass_rate=min_gate_pass_rate,
                min_outcomes=min_outcomes,
                avg_decision_regret=w_avg_regret,
                max_avg_decision_regret=max_avg_decision_regret,
                avg_alpha_vs_hold=safe_float(w_skill.get("alpha_vs_hold")),
                min_alpha_vs_hold=min_alpha_vs_hold,
                avg_alpha_vs_benchmark=safe_float(w_skill.get("alpha_vs_benchmark")),
                min_alpha_vs_benchmark=min_alpha_vs_benchmark,
            )
            any_window_with_data = any_window_with_data or outcome_n > 0
            if sample_status == "active" and not wr["passed"]:
                stable = False
            window_summary[f"{wd}d"] = {
                **wm,
                **w_skill,
                "calibration_error_raw": wm_raw.get("calibration_error"),
                "threshold_eval": wr,
                "sample_status": sample_status,
                "passed": (bool(wr["passed"]) if sample_status == "active" else None),
            }

        threshold_eval = _metrics_with_thresholds(
            metrics=overall_metrics,
            gate_pass_rate=gate_pass_rate,
            turnover_cost_bps=avg_turnover_cost_bps,
            min_hit_rate=min_hit_rate,
            max_calibration_error=max_calibration_error,
            max_avg_buy_drawdown=max_avg_buy_drawdown,
            max_turnover_cost_bps=max_turnover_cost_bps,
            min_gate_pass_rate=min_gate_pass_rate,
            min_outcomes=min_outcomes,
            avg_decision_regret=avg_decision_regret,
            max_avg_decision_regret=max_avg_decision_regret,
            avg_alpha_vs_hold=safe_float(overall_skill.get("alpha_vs_hold")),
            min_alpha_vs_hold=min_alpha_vs_hold,
            avg_alpha_vs_benchmark=safe_float(overall_skill.get("alpha_vs_benchmark")),
            min_alpha_vs_benchmark=min_alpha_vs_benchmark,
        )

        # Segment gating uses real user outcomes only; synthetic overlays remain diagnostics-only.
        active_segments = [k for k, v in segment_summary.items() if str(v.get("gate_sample_status") or "") == "active"]
        real_segments_with_data = [k for k, v in segment_summary.items() if int(v.get("real_count") or 0) > 0]
        real_segments_eligible = [k for k, v in segment_summary.items() if int(v.get("outcome_count_real") or 0) >= int(min_segment_outcomes)]
        if eval_mode == "offline" and bool(strict_offline_active_segment_requirement):
            required_active_segments_effective = int(min_active_segments)
        else:
            required_active_segments_effective = min(int(min_active_segments), max(1, len(real_segments_eligible))) if real_segments_eligible else 0
        segment_gate_ok = (
            (len(active_segments) >= int(required_active_segments_effective) and all(active_segment_checks))
            if int(required_active_segments_effective) > 0
            else True
        )
        split_ok = True
        symbol_disjoint_ok = bool(split_integrity.get("symbol_disjoint_ok", True))
        symbol_embargo_ok = bool(split_integrity.get("symbol_embargo_ok", True))
        if bool(enforce_time_split):
            split_ok = (
                int(split_integrity.get("test_count") or 0) >= int(min_outcomes)
                and int(split_integrity.get("train_count") or 0) >= int(min_segment_outcomes)
                and symbol_embargo_ok
                and (not bool(require_symbol_disjoint_split) or symbol_disjoint_ok)
            )
        thresholds_payload = {
            "min_hit_rate": float(min_hit_rate),
            "max_calibration_error": float(max_calibration_error),
            "max_avg_buy_drawdown": float(max_avg_buy_drawdown),
            "max_turnover_cost_bps": float(max_turnover_cost_bps),
            "min_gate_pass_rate": float(min_gate_pass_rate),
            "min_outcomes": int(min_outcomes),
            "min_segment_outcomes": int(min_segment_outcomes),
            "min_active_segments": int(min_active_segments),
            "max_avg_decision_regret": float(max_avg_decision_regret),
            "required_consecutive_passes": int(required_consecutive_passes),
            "drift_hit_rate_drop_limit": float(drift_hit_rate_drop_limit),
            "drift_calibration_increase_limit": float(drift_calibration_increase_limit),
            "symbol_embargo_days": int(symbol_embargo_days),
            "require_symbol_disjoint_split": bool(require_symbol_disjoint_split),
            "min_alpha_vs_hold": float(min_alpha_vs_hold),
            "min_alpha_vs_benchmark": float(min_alpha_vs_benchmark),
            "strict_offline_active_segment_requirement": bool(strict_offline_active_segment_requirement),
        }
        split_payload = {
            "train_window_days": int(train_window_days),
            "test_window_days": int(test_window_days),
            "enforce_time_split": bool(enforce_time_split),
            "hold_band": float(hold_band),
            "turnover_cost_bps": float(turnover_cost_bps),
            "calibration_bins": int(calibration_bins),
            "min_segment_calibration_samples": int(min_segment_calibration_samples),
            "synthesize_shadow_segments": bool(synthesize_shadow_segments),
            "feature_model_version": _FEATURE_MODEL_VERSION,
            "action_calibration_min_samples": int(_ACTION_CALIBRATION_MIN_SAMPLES),
            "confidence_model_version": resolved_model_version,
        }
        stability_key = _stability_key(
            eval_type=eval_type,
            mode=eval_mode,
            thresholds=thresholds_payload,
            split=split_payload,
        )
        base_pass = bool(threshold_eval["passed"] and stable and any_window_with_data and segment_gate_ok and split_ok)
        stability = _history_stability(
            eval_type=eval_type,
            region=reg,
            current_passed=base_pass,
            current_hit_rate=safe_float(overall_metrics.get("hit_rate")),
            current_calibration_error=safe_float(overall_metrics.get("calibration_error")),
            required_consecutive_passes=int(required_consecutive_passes),
            drift_hit_rate_drop_limit=float(drift_hit_rate_drop_limit),
            drift_calibration_increase_limit=float(drift_calibration_increase_limit),
            stability_key=stability_key,
        )
        consecutive_gate_ok = bool((stability.get("consecutive_pass_gate_effective", stability.get("consecutive_pass_gate"))))
        drift_ok = bool(((stability.get("drift") or {}).get("drift_ok", True)))
        final_pass = bool(base_pass and consecutive_gate_ok and drift_ok)
        feedback_signal = _feedback_signal(
            region=reg,
            recommendation_ids=[str(r.get("recommendation_id") or "") for r in recs],
        )
        matured_eval_outcomes = sum(
            1 for r in eval_rows if r.get("outcome_success") is not None and not bool(r.get("outcome_proxy"))
        )
        proxy_eval_outcomes = sum(
            1 for r in eval_rows if r.get("outcome_success") is not None and bool(r.get("outcome_proxy"))
        )

        summary = {
            "mode": eval_mode,
            "total": total,
            "pool_fetched_total": int(len(rows)),
            "confidence_model_version": resolved_model_version,
            "offline_cohort_selection": offline_selection,
            "time_split": {
                **split_integrity,
                "enforced": bool(enforce_time_split),
                "split_ok": bool(split_ok),
                "train_metrics": train_metrics,
            },
            "outcome_coverage": {
                "count": int(overall_metrics.get("outcome_count") or 0),
                "pct": round((overall_metrics.get("outcome_count") or 0) / max(1, len(eval_rows)), 6),
                "matured_count": int(matured_eval_outcomes),
                "proxy_count": int(proxy_eval_outcomes),
                "proxy_used": bool(proxy_outcomes_used),
                "matured_total_rows": int(matured_real_outcomes_all),
                "proxy_total_rows": int(proxy_real_outcomes_all),
            },
            "overall": {
                **overall_metrics,
                **overall_skill,
                "calibration_error_raw": overall_metrics_raw.get("calibration_error"),
                "weighted_realized_return": round(weighted_ret / weight_den, 6) if weight_den > 0 else None,
                "avg_turnover": round(avg_turnover, 6) if avg_turnover is not None else None,
                "avg_turnover_cost_bps": round(avg_turnover_cost_bps, 6) if avg_turnover_cost_bps is not None else None,
                "gate_pass_rate": round(gate_pass_rate, 6) if gate_pass_rate is not None else None,
                "avg_benchmark_return": round(avg_benchmark_return, 6) if avg_benchmark_return is not None else None,
                "avg_excess_return_vs_benchmark": round(avg_excess_return, 6) if avg_excess_return is not None else None,
                "avg_decision_regret_vs_benchmark": round(avg_decision_regret, 6) if avg_decision_regret is not None else None,
                "benchmark_symbol": benchmark_symbol,
                "benchmark_coverage": round(benchmark_coverage_n / max(1, len(eval_rows)), 6),
            },
            "feedback_signal": feedback_signal,
            "calibration_models": {
                "global": global_cal_model,
                "actions": action_cal_models,
                "segments": segment_cal_models,
                "candidate_global": global_cal_model_candidate,
                "candidate_actions": action_cal_models_candidate,
                "candidate_segments": segment_cal_models_candidate,
                "model_train_rows": len(cal_train),
                "min_segment_calibration_samples": int(min_segment_calibration_samples),
                "input_confidence_key": "confidence_feature_raw",
                "feature_model_version": _FEATURE_MODEL_VERSION,
            },
            "calibration_guard": calibration_guard,
            "quality_cohorts": {
                k: {
                    "count": len(v),
                    "hit_rate_proxy": round(sum(v) / len(v), 6) if v else None,
                }
                for k, v in buckets.items()
            },
            "segments": segment_summary,
            "gate_reasons": sorted(
                [{"reason": reason, "count": int(count)} for reason, count in gate_reason_counts.items()],
                key=lambda x: x["count"],
                reverse=True,
            )[:15],
            "rolling_windows": window_summary,
            "thresholds": thresholds_payload,
            "stability_key": stability_key,
            "eval_schema_version": _EVAL_SCHEMA_VERSION,
            "segment_readiness": {
                "active_segments": active_segments,
                "active_count": len(active_segments),
                "required_active_segments": int(min_active_segments),
                "required_active_segments_effective": int(required_active_segments_effective),
                "strict_offline_active_segment_requirement": bool(strict_offline_active_segment_requirement),
                "real_segments_with_data": real_segments_with_data,
                "real_segments_eligible": real_segments_eligible,
                "all_active_segments_passed": bool(all(active_segment_checks)) if active_segment_checks else False,
                "active_segments_all": [k for k, v in segment_summary.items() if str(v.get("sample_status") or "") == "active"],
                "failing_active_segments": [
                    seg
                    for seg in active_segments
                    if segment_summary.get(seg, {}).get("passed") is False
                ],
            },
            "stability": stability,
            "exit_criteria": {
                "base_pass": bool(base_pass),
                "passed": final_pass,
                "overall_thresholds": threshold_eval,
                "rolling_stable": bool(stable),
                "rolling_windows_with_outcomes": bool(any_window_with_data),
                "segment_gate_ok": bool(segment_gate_ok),
                "time_split_ok": bool(split_ok),
                "symbol_embargo_ok": bool(symbol_embargo_ok),
                "symbol_disjoint_ok": bool(symbol_disjoint_ok),
                "consecutive_pass_gate": bool(stability.get("consecutive_pass_gate")),
                "consecutive_pass_gate_effective": bool(consecutive_gate_ok),
                "drift_ok": bool(drift_ok),
            },
        }
        summary["baseline_comparison"] = _baseline_eval_comparison(
            eval_type=eval_type,
            region=reg,
            current_eval_id=eval_id,
            current_overall=(summary.get("overall") if isinstance(summary.get("overall"), dict) else {}),
            current_exit=(summary.get("exit_criteria") if isinstance(summary.get("exit_criteria"), dict) else {}),
        )

        if not drift_ok:
            drift_payload = stability.get("drift") if isinstance(stability.get("drift"), dict) else {}
            _send_eval_alert(
                text_message=(
                    "Eval Drift Alert (recommendation)\n"
                    f"- env: {os.getenv('FLY_APP_NAME') or os.getenv('FLY_APP') or 'unknown'}\n"
                    f"- eval_id: {eval_id}\n"
                    f"- mode: {eval_mode}\n"
                    f"- hit_rate_delta_last3_vs_prev3: {drift_payload.get('hit_rate_delta_last3_vs_prev3')}\n"
                    f"- calibration_error_delta_last3_vs_prev3: {drift_payload.get('calibration_error_delta_last3_vs_prev3')}"
                )
            )

        with get_engine().begin() as conn:
            for cohort, payload in summary.get("segments", {}).items():
                conn.execute(
                    text(
                        f"""
                        INSERT INTO evaluation_metrics (
                          metric_id, eval_id, cohort, symbol, metric_name, metric_value, metric_json, created_at
                        ) VALUES (
                          :metric_id, :eval_id, :cohort, NULL, 'segment_metrics', :metric_value, {json_bind('metric_json')}, {ts_bind('created_at')}
                        )
                        """
                    ),
                    {
                        "metric_id": uuid.uuid4().hex,
                        "eval_id": eval_id,
                        "cohort": cohort,
                        "metric_value": safe_float((payload or {}).get("hit_rate")),
                        "metric_json": dumps_json(payload),
                        "created_at": now_iso(),
                    },
                )

            conn.execute(
                text(
                    f"""
                    INSERT INTO evaluation_metrics (
                      metric_id, eval_id, cohort, symbol, metric_name, metric_value, metric_json, created_at
                    ) VALUES (
                      :metric_id, :eval_id, 'all', NULL, 'overall_metrics', :metric_value, {json_bind('metric_json')}, {ts_bind('created_at')}
                    )
                    """
                ),
                {
                    "metric_id": uuid.uuid4().hex,
                    "eval_id": eval_id,
                    "metric_value": safe_float(((summary.get("overall") or {}).get("hit_rate"))),
                    "metric_json": dumps_json(summary),
                    "created_at": now_iso(),
                },
            )

            for w_key, payload in (summary.get("rolling_windows") or {}).items():
                conn.execute(
                    text(
                        f"""
                        INSERT INTO evaluation_metrics (
                          metric_id, eval_id, cohort, symbol, metric_name, metric_value, metric_json, created_at
                        ) VALUES (
                          :metric_id, :eval_id, :cohort, NULL, 'rolling_window', :metric_value, {json_bind('metric_json')}, {ts_bind('created_at')}
                        )
                        """
                    ),
                    {
                        "metric_id": uuid.uuid4().hex,
                        "eval_id": eval_id,
                        "cohort": w_key,
                        "metric_value": safe_float((payload or {}).get("hit_rate")),
                        "metric_json": dumps_json(payload),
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


def get_latest_recommendation_eval(*, region: str | None = None, mode: str | None = None) -> dict[str, Any] | None:
    require_table("evaluation_runs")
    reg = (region or "us").strip().lower() or "us"
    mode_key = (mode or "").strip().lower()
    where_clause = "WHERE region=:region AND eval_type IN ('recommendation_backtest_offline', 'recommendation_backtest_shadow')"
    params: dict[str, Any] = {"region": reg}
    if mode_key in _VALID_MODES:
        where_clause = "WHERE region=:region AND eval_type=:eval_type"
        params["eval_type"] = "recommendation_backtest_shadow" if mode_key == "shadow" else "recommendation_backtest_offline"
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                f"""
                SELECT *
                FROM evaluation_runs
                {where_clause}
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            params,
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    for key in ("config_json", "summary_json"):
        out[key] = loads_json(out.get(key), default={})
    return out
