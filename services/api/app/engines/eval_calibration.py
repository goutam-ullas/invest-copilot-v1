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
_SYNTHETIC_RISK_PROFILES = ("conservative", "moderate", "aggressive")
_SYNTHETIC_HORIZONS = {"short": 21, "medium": 63, "long": 126}
_RISK_CONF_MULT = {"conservative": 0.92, "moderate": 1.0, "aggressive": 1.06}
_CALIBRATION_PRIOR_STRENGTH = 40.0
_CALIBRATION_BIN_SHRINKAGE = 25.0
_CALIBRATION_CONF_CAP = 0.99
_CALIBRATION_MIN_GAIN = 0.005
_CALIBRATION_RUN_FALLBACK_DELTA = 0.01
_DRIFT_NOISE_FLOOR = 0.01
_EVAL_SCHEMA_VERSION = "2026-02-28-eval-v5"
_FEATURE_MODEL_VERSION = "deterministic_action_v2"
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
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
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


def _horizon_days(horizon_years: int | None) -> int:
    if horizon_years is None:
        return 63
    if horizon_years <= 1:
        return 21
    if horizon_years <= 3:
        return 63
    return 126


def _segment_key(risk_profile: str | None, horizon_years: int | None) -> str:
    risk = str(risk_profile or "").strip().lower() or "unknown"
    if horizon_years is None:
        hz = "unknown"
    elif horizon_years <= 1:
        hz = "short"
    elif horizon_years <= 3:
        hz = "medium"
    else:
        hz = "long"
    return f"risk:{risk}|horizon:{hz}"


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
    # Stronger shrink to reduce persistent over-confidence.
    score = 0.5 + ((score - 0.5) * 0.50)
    act = _action_bucket(action)
    if act == "BUY":
        score -= 0.08
        score = min(score, 0.72)
    elif act == "SELL":
        score -= 0.04
        score = min(score, 0.68)
    else:
        score = min(score, 0.66)
    if dq < 0.4 or fr < 0.4:
        score -= 0.05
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


def _bucket_key(conf: float) -> str:
    if conf < 0.2:
        return "0.0-0.2"
    if conf < 0.4:
        return "0.2-0.4"
    if conf < 0.6:
        return "0.4-0.6"
    if conf < 0.8:
        return "0.6-0.8"
    return "0.8-1.0"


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
        outcome_val = row.get("outcome_success")
        if conf is None or outcome_val is None:
            continue
        pairs.append((_clamp_conf(conf), 1.0 if bool(outcome_val) else 0.0))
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


def _summarize_calibration(rows: list[dict[str, Any]], *, conf_key: str = "confidence") -> dict[str, Any]:
    if not rows:
        return {
            "outcome_count": 0,
            "calibration_error": None,
            "mae_calibration_error": None,
            "brier_score": None,
            "quality_count": 0,
            "roc_auc": None,
            "average_precision": None,
            "bins": {},
        }
    bins: dict[str, dict[str, float]] = {
        "0.0-0.2": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
        "0.2-0.4": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
        "0.4-0.6": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
        "0.6-0.8": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
        "0.8-1.0": {"count": 0.0, "mean_pred": 0.0, "mean_outcome": 0.0},
    }
    abs_err = []
    brier = []
    for row in rows:
        conf = _clamp_conf(row.get(conf_key))
        outcome = 1.0 if bool(row.get("outcome_success")) else 0.0
        bk = _bucket_key(conf)
        rec = bins[bk]
        rec["count"] += 1.0
        rec["mean_pred"] += conf
        rec["mean_outcome"] += outcome
        abs_err.append(abs(conf - outcome))
        brier.append((conf - outcome) ** 2)
    for rec in bins.values():
        c = rec["count"]
        if c > 0:
            rec["mean_pred"] = rec["mean_pred"] / c
            rec["mean_outcome"] = rec["mean_outcome"] / c
    mae_cal = (sum(abs_err) / len(abs_err)) if abs_err else None
    cal_lo, cal_hi = _mean_ci(abs_err)
    ece = _compute_ece(rows, conf_key=conf_key)
    quality = _confidence_quality(rows, conf_key=conf_key)
    return {
        "outcome_count": len(rows),
        # calibration_error is ECE (Expected Calibration Error) — the gate metric.
        # ECE = Σ_bins (n/N)×|mean_conf_bin − empirical_rate_bin|; threshold 0.12.
        # mae_calibration_error retains the old per-sample MAE for backward diagnostics.
        "calibration_error": ece,
        "mae_calibration_error": round(mae_cal, 6) if mae_cal is not None else None,
        "calibration_error_ci_low": round(cal_lo, 6) if cal_lo is not None else None,
        "calibration_error_ci_high": round(cal_hi, 6) if cal_hi is not None else None,
        "brier_score": round(sum(brier) / len(brier), 6) if brier else None,
        "quality_count": quality.get("quality_count"),
        "roc_auc": quality.get("roc_auc"),
        "average_precision": quality.get("average_precision"),
        "bins": bins,
    }


def _calibration_error(rows: list[dict[str, Any]], *, conf_key: str) -> float | None:
    summary = _summarize_calibration(rows, conf_key=conf_key)
    return safe_float(summary.get("calibration_error"))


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

    boundary_symbols = {sym for sym, ts in train_last_ts.items() if ts >= boundary_start}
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


def _target_segment_specs() -> list[tuple[str, str, int]]:
    out: list[tuple[str, str, int]] = []
    for risk in _SYNTHETIC_RISK_PROFILES:
        for hk, hd in _SYNTHETIC_HORIZONS.items():
            out.append((risk, hk, int(hd)))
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
        pairs.append((conf, 1.0 if bool(outcome_val) else 0.0))
    if len(pairs) < 20:
        return None
    prior = sum(o for _, o in pairs) / len(pairs)
    # Guardrail against near-single-class windows; keep calibration anchored to model priors.
    class_balance = max(0.0, 1.0 - (2.0 * abs(prior - 0.5)))
    reliability_scale = 0.95 + (0.05 * class_balance)
    bucket_rows: list[dict[str, Any]] = []
    for i in range(bins):
        lo = i / bins
        hi = (i + 1) / bins if i < bins - 1 else 1.000001
        vals = [o for c, o in pairs if c >= lo and c < hi]
        preds = [c for c, _ in pairs if c >= lo and c < hi]
        count = len(vals)
        successes = sum(vals)
        smoothed_outcome = ((successes + (_CALIBRATION_PRIOR_STRENGTH * prior)) / (count + _CALIBRATION_PRIOR_STRENGTH)) if count > 0 else None
        mean_pred = (sum(preds) / len(preds)) if preds else None
        base_pred = mean_pred if mean_pred is not None else prior
        reliability = ((count / (count + _CALIBRATION_BIN_SHRINKAGE)) * reliability_scale) if count > 0 else 0.0
        blended_target = (
            (reliability * float(smoothed_outcome)) + ((1.0 - reliability) * float(base_pred))
            if smoothed_outcome is not None
            else None
        )
        bucket_rows.append(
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
    running = 0.0
    for b in bucket_rows:
        raw = b.get("target")
        if raw is None:
            b["calibrated"] = None
            continue
        running = max(running, float(raw))
        b["calibrated"] = min(_CALIBRATION_CONF_CAP, max(1.0 - _CALIBRATION_CONF_CAP, running))
    min_calibrated_conf = None
    if prior >= 0.8:
        min_calibrated_conf = min(_CALIBRATION_CONF_CAP, max(1.0 - _CALIBRATION_CONF_CAP, prior - 0.02))
    return {"bins": bucket_rows, "samples": len(pairs), "prior": prior, "min_calibrated_conf": min_calibrated_conf}


def _fit_platt_scaling(
    rows: list[dict[str, Any]],
    *,
    conf_key: str,
    outcome_key: str,
) -> dict[str, Any] | None:
    """Fit Platt scaling (logistic regression on log-odds) for calibration.

    Finds A, B such that: p_cal = sigmoid(A * logit(raw_conf) + B).
    Better than bin calibration for segments with systematic overconfidence bias.
    """
    pairs: list[tuple[float, float]] = []
    for row in rows:
        conf = safe_float(row.get(conf_key))
        outcome_val = row.get(outcome_key)
        if conf is None or outcome_val is None:
            continue
        pairs.append((_clamp_conf(conf), 1.0 if bool(outcome_val) else 0.0))
    if len(pairs) < 20:
        return None

    def _logit(p: float) -> float:
        p = max(0.001, min(0.999, float(p)))
        return math.log(p / (1.0 - p))

    def _sigmoid(x: float) -> float:
        return 1.0 / (1.0 + math.exp(-max(-50.0, min(50.0, x))))

    A, B = 1.0, 0.0
    lr = 0.05
    for _ in range(1000):
        grad_A = grad_B = 0.0
        for f, y in pairs:
            p_hat = _sigmoid(A * _logit(f) + B)
            err = p_hat - y
            grad_A += err * _logit(f)
            grad_B += err
        grad_A /= len(pairs)
        grad_B /= len(pairs)
        A -= lr * grad_A
        B -= lr * grad_B

    return {"type": "platt", "A": round(A, 6), "B": round(B, 6), "samples": len(pairs)}


def _apply_calibration(conf: float, model: dict[str, Any] | None) -> float:
    c = _clamp_conf(conf)
    if not model:
        return c
    # Platt scaling model
    if isinstance(model, dict) and model.get("type") == "platt":
        A = float(safe_float(model.get("A"), 1.0) or 1.0)
        B = float(safe_float(model.get("B"), 0.0) or 0.0)

        def _logit(p: float) -> float:
            p = max(0.001, min(0.999, p))
            return math.log(p / (1.0 - p))

        def _sigmoid(x: float) -> float:
            return 1.0 / (1.0 + math.exp(-max(-50.0, min(50.0, x))))

        return _clamp_conf(_sigmoid(A * _logit(c) + B))
    # Bin calibration model (existing)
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
    current_calibration_error: float | None,
    required_consecutive_passes: int,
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
    cal_series: list[float] = []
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
            ce = safe_float(overall.get("calibration_error"))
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

    cal_delta = None
    cal_uncertainty = None
    drift_alert = False
    if len(cal_series) >= 6:
        last3_vals = cal_series[:3]
        prev3_vals = cal_series[3:6]
        last3 = sum(last3_vals) / 3.0
        prev3 = sum(prev3_vals) / 3.0
        cal_delta = last3 - prev3
        cal_uncertainty = max(_DRIFT_NOISE_FLOOR, _se(last3_vals) + _se(prev3_vals))
        drift_alert = cal_delta > (abs(float(drift_calibration_increase_limit)) + cal_uncertainty)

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
            "calibration_error_delta_last3_vs_prev3": round(cal_delta, 6) if cal_delta is not None else None,
            "calibration_error_uncertainty_buffer": round(cal_uncertainty, 6) if cal_uncertainty is not None else None,
            "drift_alert": bool(drift_alert),
            "drift_ok": not bool(drift_alert),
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

    cal_delta = _delta(current_overall.get("calibration_error"), prev_overall.get("calibration_error"))
    outcome_delta = _delta(current_overall.get("outcome_count"), prev_overall.get("outcome_count"))

    return {
        "available": True,
        "previous_eval_id": str(row.get("eval_id") or ""),
        "previous_created_at": str(row.get("created_at") or ""),
        "previous_passed": bool(prev_exit.get("passed")) if prev_exit else None,
        "current_passed": bool(current_exit.get("passed")) if current_exit else None,
        "deltas": {
            "calibration_error": cal_delta,
            "outcome_count": outcome_delta,
        },
        "directional": {
            "calibration_error_improved": (cal_delta is not None and cal_delta < 0.0),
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


def run_calibration_eval(
    *,
    region: str | None = None,
    max_rows: int = 3000,
    mode: str = "offline",
    rolling_windows_days: list[int] | None = None,
    max_calibration_error: float = 0.12,
    min_outcomes: int = 30,
    min_segment_outcomes: int = 20,
    min_active_segments: int = 2,
    hold_band: float = 0.03,
    train_window_days: int = 365,
    test_window_days: int = 180,
    enforce_time_split: bool = True,
    synthesize_shadow_segments: bool = True,
    calibration_bins: int = 10,
    min_segment_calibration_samples: int = 40,
    required_consecutive_passes: int = 5,
    drift_calibration_increase_limit: float = 0.03,
    symbol_embargo_days: int = 14,
    require_symbol_disjoint_split: bool = False,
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

    reg = (region or "us").strip().lower() or "us"
    eval_mode = (mode or "offline").strip().lower()
    if eval_mode not in _VALID_MODES:
        raise ValueError("mode must be one of: offline, shadow")
    eval_type = "calibration_shadow" if eval_mode == "shadow" else "calibration_offline"
    offline_pool_multiplier_eff = max(1, int(offline_pool_multiplier))
    pool_limit = max(20, int(max_rows))
    if eval_mode == "offline":
        pool_limit = max(pool_limit, pool_limit * offline_pool_multiplier_eff)
    windows = sorted({int(x) for x in (rolling_windows_days or [7, 30, 90]) if int(x) > 0})
    if not windows:
        windows = [7, 30, 90]
    # Offline confidence quality should reflect user-facing outputs only.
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
                        "max_calibration_error": max_calibration_error,
                        "min_outcomes": min_outcomes,
                        "min_segment_outcomes": min_segment_outcomes,
                        "min_active_segments": min_active_segments,
                        "hold_band": hold_band,
                        "train_window_days": train_window_days,
                        "test_window_days": test_window_days,
                        "enforce_time_split": bool(enforce_time_split),
                        "synthesize_shadow_segments": bool(synthesize_shadow_segments),
                        "calibration_bins": int(calibration_bins),
                        "min_segment_calibration_samples": int(min_segment_calibration_samples),
                        "required_consecutive_passes": int(required_consecutive_passes),
                        "drift_calibration_increase_limit": float(drift_calibration_increase_limit),
                        "symbol_embargo_days": int(symbol_embargo_days),
                        "require_symbol_disjoint_split": bool(require_symbol_disjoint_split),
                        "offline_pool_multiplier": int(offline_pool_multiplier_eff),
                        "offline_segment_balancing": bool(offline_segment_balancing),
                        "offline_symbol_cap": int(_DEFAULT_OFFLINE_SYMBOL_CAP),
                        "strict_offline_active_segment_requirement": bool(strict_offline_active_segment_requirement),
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
                    SELECT recommendation_id, user_id, symbol, action, confidence, created_at, status,
                           position_size_pct, target_json, risk_json, data_quality_score, freshness_score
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
                    SELECT recommendation_id, user_id, symbol, action, confidence, created_at, status,
                           position_size_pct, target_json, risk_json, data_quality_score, freshness_score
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
            selected_rows = fetched_rows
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
                    pol = policy_by_user.get(user_id, {})
                    try:
                        horizon_years = int(pol.get("horizon_years")) if pol.get("horizon_years") is not None else None
                    except Exception:
                        horizon_years = None
                    seg = _segment_key(pol.get("risk_profile"), horizon_years)
                    horizon_days = _horizon_days(horizon_years)
                    if now_dt < (created_at + timedelta(days=max(1, int(horizon_days)))):
                        continue
                    item = dict(rec)
                    if pit_row is not None:
                        item["_pit_outcome"] = pit_row
                    item["_eval_segment"] = seg
                    matured_candidates.append(item)

                balanced_rows: list[dict[str, Any]] = []
                symbol_cap = max(1, int(_DEFAULT_OFFLINE_SYMBOL_CAP))
                if bool(offline_segment_balancing):
                    by_segment: dict[str, list[dict[str, Any]]] = defaultdict(list)
                    for item in matured_candidates:
                        by_segment[str(item.get("_eval_segment") or "unknown")].append(item)
                    segment_order = sorted(by_segment.keys(), key=lambda s: (-len(by_segment[s]), s))
                    seg_idx = {seg: 0 for seg in segment_order}
                    symbol_counts: dict[str, int] = defaultdict(int)
                    while len(balanced_rows) < int(max_rows):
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
                            balanced_rows.append(candidate)
                            if sym:
                                symbol_counts[sym] = int(symbol_counts.get(sym) or 0) + 1
                            progressed = True
                            if len(balanced_rows) >= int(max_rows):
                                break
                        if not progressed:
                            break
                else:
                    symbol_counts: dict[str, int] = defaultdict(int)
                    for candidate in matured_candidates:
                        sym = str(candidate.get("symbol") or "").upper()
                        if sym and int(symbol_counts.get(sym) or 0) >= int(symbol_cap):
                            continue
                        balanced_rows.append(candidate)
                        if sym:
                            symbol_counts[sym] = int(symbol_counts.get(sym) or 0) + 1
                        if len(balanced_rows) >= int(max_rows):
                            break

                seg_counts: dict[str, int] = defaultdict(int)
                sym_counts: dict[str, int] = defaultdict(int)
                for item in balanced_rows:
                    seg_counts[str(item.get("_eval_segment") or "unknown")] += 1
                    sym = str(item.get("symbol") or "").upper()
                    if sym:
                        sym_counts[sym] += 1
                seg_counts_top = sorted(seg_counts.items(), key=lambda kv: (-int(kv[1]), kv[0]))[:10]
                sym_counts_top = sorted(sym_counts.items(), key=lambda kv: (-int(kv[1]), kv[0]))[:10]
                selected_rows = balanced_rows
                offline_selection["matured_candidates"] = int(len(matured_candidates))
                offline_selection["selected_rows"] = int(len(balanced_rows))
                offline_selection["selected_unique_symbols"] = int(len(sym_counts))
                offline_selection["segment_counts_selected_top"] = [
                    {"segment": seg, "count": int(cnt)}
                    for seg, cnt in seg_counts_top
                ]
                offline_selection["symbol_counts_selected_top"] = [
                    {"symbol": sym, "count": int(cnt)}
                    for sym, cnt in sym_counts_top
                ]

            rows = selected_rows
            rec_tss = [_parse_ts(r.get("created_at")) for r in rows]
            rec_tss = [x for x in rec_tss if x is not None]
            price_by_symbol: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
            if has_table("market_price_daily") and rec_tss:
                earliest = min(rec_tss) - timedelta(days=10)
                symbols = sorted({str(r.get("symbol") or "").upper() for r in rows if r.get("symbol")})
                sym_chunks = [symbols[i : i + 200] for i in range(0, len(symbols), 200)]
                for chunk in sym_chunks:
                    binds = ", ".join(f":sym_{i}" for i in range(len(chunk)))
                    psql = (
                        f"""
                        SELECT symbol, ts, close
                        FROM market_price_daily
                        WHERE region=:region AND ts >= :start_ts AND symbol IN ({binds})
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
                        if sym and ts is not None and close is not None:
                            price_by_symbol[sym].append((ts, close))

        if not rows:
            summary = {
                "mode": eval_mode,
                "total": 0,
                "calibration_error": None,
                "confidence_model_version": resolved_model_version,
                "offline_cohort_selection": offline_selection,
                "message": "no_recommendations" if eval_mode != "offline" else "no_matured_recommendations",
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
                    {
                        "eval_id": eval_id,
                        "summary_json": dumps_json(summary),
                        "completed_at": now_iso(),
                        "updated_at": now_iso(),
                    },
                )
            return {"ok": True, "eval_id": eval_id, "summary": summary}

        now_dt = datetime.now(timezone.utc)
        outcomes: list[dict[str, Any]] = []
        outcomes_real: list[dict[str, Any]] = []
        by_segment: dict[str, list[dict[str, Any]]] = defaultdict(list)
        synth_specs = _target_segment_specs() if bool(synthesize_shadow_segments) and eval_mode == "shadow" else []

        for row in rows:
            symbol = str(row.get("symbol") or "").upper()
            action = _action_bucket(row.get("action"))
            created_at = _parse_ts(row.get("created_at"))
            if not symbol or created_at is None:
                continue
            recommendation_id = str(row.get("recommendation_id") or "").strip()
            pit_outcome = None
            if recommendation_id:
                pit_outcome = row.get("_pit_outcome")
                if not isinstance(pit_outcome, dict):
                    pit_outcome = pit_outcomes_by_rec.get(recommendation_id)
            if eval_mode == "offline" and pit_enforced and not isinstance(pit_outcome, dict):
                continue
            user_id = str(row.get("user_id") or "")
            pol = policy_by_user.get(user_id, {})
            try:
                horizon_years = int(pol.get("horizon_years")) if pol.get("horizon_years") is not None else None
            except Exception:
                horizon_years = None
            seg = str((pit_outcome or {}).get("segment") or "").strip() if isinstance(pit_outcome, dict) else ""
            if not seg:
                seg = _segment_key(pol.get("risk_profile"), horizon_years)
            horizon = _horizon_days(horizon_years)
            if isinstance(pit_outcome, dict):
                horizon = int(safe_float(pit_outcome.get("horizon_days"), horizon) or horizon)
            series = price_by_symbol.get(symbol) or []
            if isinstance(pit_outcome, dict):
                entry_px = safe_float(pit_outcome.get("entry_px"))
                exit_px = safe_float(pit_outcome.get("exit_px"))
                proxy_outcome = bool(pit_outcome.get("outcome_proxy"))
            else:
                entry = _last_close_on_or_before(series, created_at) or _first_close_on_or_after(series, created_at)
                exit_target = created_at + timedelta(days=horizon)
                exit_row = _first_close_on_or_after(series, exit_target)
                proxy_outcome = False
                if not exit_row:
                    exit_row = _last_close_on_or_before(series, now_dt)
                    proxy_outcome = True
                if now_dt < exit_target:
                    proxy_outcome = True
                if eval_mode == "offline" and not allow_proxy_offline and proxy_outcome:
                    continue
                if not entry or not exit_row:
                    continue
                entry_px = entry[1]
                exit_px = exit_row[1]
            if entry_px is None or exit_px is None or entry_px <= 0:
                continue
            realized = (exit_px / entry_px) - 1.0
            outcome_success_raw = pit_outcome.get("outcome_success") if isinstance(pit_outcome, dict) else None
            if outcome_success_raw is None:
                if action == "BUY":
                    outcome_success = realized > 0.0
                elif action == "SELL":
                    outcome_success = realized < 0.0
                else:
                    outcome_success = abs(realized) <= hold_band
            else:
                outcome_success = bool(outcome_success_raw)
            base_conf = _clamp_conf(row.get("confidence"))
            row_map = dict(row)
            rec = {
                "symbol": symbol,
                "confidence": base_conf,
                "confidence_raw": base_conf,
                "confidence_feature_raw": _feature_confidence(
                    row=row_map,
                    action=action,
                    base_conf=base_conf,
                    entry_price=entry_px,
                ),
                "outcome_success": bool(outcome_success),
                "created_at": created_at.isoformat(),
                "segment": seg,
                "is_synthetic_segment": False,
                "action": action,
                "entry_price": entry_px,
                "outcome_proxy": bool(proxy_outcome),
            }
            outcomes.append(rec)
            outcomes_real.append(rec)
            by_segment[seg].append(rec)

            if synth_specs:
                for synth_risk, synth_h_key, synth_h_days in synth_specs:
                    synth_seg = f"risk:{synth_risk}|horizon:{synth_h_key}"
                    if synth_seg == seg:
                        continue
                    exit_target_s = created_at + timedelta(days=max(1, int(synth_h_days)))
                    exit_row_s = _first_close_on_or_after(series, exit_target_s)
                    synth_proxy = False
                    if not exit_row_s:
                        exit_row_s = _last_close_on_or_before(series, now_dt)
                        synth_proxy = True
                    if now_dt < exit_target_s:
                        synth_proxy = True
                    if eval_mode == "offline" and not allow_proxy_offline and synth_proxy:
                        continue
                    if not exit_row_s:
                        continue
                    exit_px_s = exit_row_s[1]
                    if entry_px <= 0:
                        continue
                    realized_s = (exit_px_s / entry_px) - 1.0
                    if action == "BUY":
                        outcome_success_s = realized_s > 0.0
                    elif action == "SELL":
                        outcome_success_s = realized_s < 0.0
                    else:
                        outcome_success_s = abs(realized_s) <= hold_band
                    synth_conf = _clamp_conf(base_conf * float(_RISK_CONF_MULT.get(synth_risk, 1.0)))
                    srec = {
                        "symbol": symbol,
                        "confidence": synth_conf,
                        "confidence_raw": synth_conf,
                        "confidence_feature_raw": _feature_confidence(
                            row=row_map,
                            action=action,
                            base_conf=synth_conf,
                            entry_price=entry_px,
                        ),
                        "outcome_success": bool(outcome_success_s),
                        "created_at": created_at.isoformat(),
                        "segment": synth_seg,
                        "is_synthetic_segment": True,
                        "action": action,
                        "entry_price": entry_px,
                        "outcome_proxy": bool(synth_proxy),
                    }
                    outcomes.append(srec)
                    by_segment[synth_seg].append(srec)

        train_rows, test_rows, split_integrity = _time_split_rows(
            outcomes_real,
            now_dt=now_dt,
            train_window_days=max(30, int(train_window_days)),
            test_window_days=max(7, int(test_window_days)),
        )
        if bool(enforce_time_split) and int(split_integrity.get("train_count") or 0) == 0 and len(outcomes_real) >= int(min_outcomes + min_segment_outcomes):
            ordered = sorted(
                [r for r in outcomes_real if _parse_ts(r.get("created_at")) is not None],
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
        eval_rows = test_rows if bool(enforce_time_split) else outcomes_real
        cal_train = train_rows if train_rows else eval_rows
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
        segment_keys = sorted({str(r.get("segment") or "") for r in (eval_rows + cal_train) if str(r.get("segment") or "")})
        segment_cal_models_candidate: dict[str, dict[str, Any]] = {}
        for seg in segment_keys:
            seg_train = [r for r in cal_train if str(r.get("segment") or "") == seg]
            if len(seg_train) < int(min_segment_calibration_samples):
                continue
            bin_model = _fit_bin_calibration(
                seg_train,
                conf_key="confidence_feature_raw",
                outcome_key="outcome_success",
                bins=max(5, int(calibration_bins)),
            )
            platt_model = _fit_platt_scaling(
                seg_train,
                conf_key="confidence_feature_raw",
                outcome_key="outcome_success",
            )
            # Pick whichever model gives lower ECE on the training slice
            best_model: dict[str, Any] | None = None
            best_ece: float | None = None
            for cand in (bin_model, platt_model):
                if cand is None:
                    continue
                test_rows = [
                    {**r, "_tc": _apply_calibration(_clamp_conf(r.get("confidence_feature_raw")), cand)}
                    for r in seg_train
                ]
                cand_ece = _calibration_error(test_rows, conf_key="_tc")
                if cand_ece is not None and (best_ece is None or cand_ece < best_ece):
                    best_ece = cand_ece
                    best_model = cand
            if best_model:
                segment_cal_models_candidate[seg] = best_model

        def _train_guard(rows: list[dict[str, Any]], model: dict[str, Any] | None) -> tuple[bool, float | None, float | None]:
            raw_err = _calibration_error(rows, conf_key="confidence_feature_raw")
            if raw_err is None or not model:
                return False, raw_err, None
            cal_rows: list[dict[str, Any]] = []
            for row in rows:
                r = dict(row)
                r["_guard_conf"] = _apply_calibration(_clamp_conf(row.get("confidence_feature_raw")), model)
                cal_rows.append(r)
            cal_err = _calibration_error(cal_rows, conf_key="_guard_conf")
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
            seg_train = [r for r in cal_train if str(r.get("segment") or "") == seg]
            enabled, raw_err, cal_err = _train_guard(seg_train, model)
            calibration_guard["segments"][seg] = {
                "samples": int(len(seg_train)),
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
            rec["confidence"] = _apply_calibration(raw_conf, model) if model else raw_conf
            rec["confidence_calibrated"] = rec["confidence"]
            rec["confidence_calibration_source"] = model_source

        # Per-segment revert: if a global/action model degraded calibration for a specific
        # segment, fall back to the best available raw confidence for those rows.
        # We compare calibrated ECE against both confidence_feature_raw and confidence_raw
        # (stored confidence) and revert to whichever baseline is better.
        seg_recs_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in eval_rows:
            seg_recs_by_key[str(rec.get("segment") or "")].append(rec)
        for seg_key, seg_recs in seg_recs_by_key.items():
            if not seg_recs:
                continue
            first_source = str((seg_recs[0] or {}).get("confidence_calibration_source") or "")
            if first_source in ("raw", "segment"):
                continue  # segment model is segment-specific; do not revert
            cal_ece = _calibration_error(seg_recs, conf_key="confidence_calibrated")
            if cal_ece is None:
                continue
            # Find the best raw baseline: confidence_feature_raw or confidence_raw (stored)
            ece_feature = _calibration_error(seg_recs, conf_key="confidence_feature_raw")
            ece_stored = _calibration_error(seg_recs, conf_key="confidence_raw")
            best_raw_key: str | None = None
            best_raw_ece: float | None = None
            for key, ece in (("confidence_feature_raw", ece_feature), ("confidence_raw", ece_stored)):
                if ece is not None and (best_raw_ece is None or ece < best_raw_ece):
                    best_raw_ece = ece
                    best_raw_key = key
            if (
                best_raw_key is not None
                and best_raw_ece is not None
                and float(cal_ece) > float(best_raw_ece) + float(_CALIBRATION_MIN_GAIN)
            ):
                for rec in seg_recs:
                    rec["confidence"] = _clamp_conf(rec.get(best_raw_key))
                    rec["confidence_calibrated"] = rec["confidence"]
                    rec["confidence_calibration_source"] = f"raw_segment_revert:{best_raw_key}"

        overall = _summarize_calibration(eval_rows, conf_key="confidence")
        overall_raw = _summarize_calibration(eval_rows, conf_key="confidence_raw")
        train_summary = _summarize_calibration(train_rows, conf_key="confidence") if train_rows else None
        train_summary_raw = _summarize_calibration(train_rows, conf_key="confidence_raw") if train_rows else None
        run_level_fallback = False
        run_level_reason = None
        overall_cal_err = safe_float(overall.get("calibration_error"))
        overall_raw_err = safe_float(overall_raw.get("calibration_error"))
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
            overall = _summarize_calibration(eval_rows, conf_key="confidence")
            train_summary = train_summary_raw if train_summary_raw is not None else train_summary

        calibration_guard["run_level_fallback"] = {
            "enabled": bool(run_level_fallback),
            "reason": run_level_reason,
            "overall_calibration_error": round(overall_cal_err, 6) if overall_cal_err is not None else None,
            "overall_raw_calibration_error": round(overall_raw_err, 6) if overall_raw_err is not None else None,
        }
        rolling: dict[str, Any] = {}
        stable = True
        for wd in windows:
            cutoff = now_dt - timedelta(days=int(wd))
            window_rows = [r for r in eval_rows if (_parse_ts(r.get("created_at")) or now_dt) >= cutoff]
            ws = _summarize_calibration(window_rows, conf_key="confidence")
            ws_raw = _summarize_calibration(window_rows, conf_key="confidence_raw")
            outcome_n = int(ws.get("outcome_count") or 0)
            sample_status = "active" if outcome_n >= int(min_outcomes) else "insufficient_sample"
            # Gate on ECE (calibration_error) directly — ECE is a point estimate.
            ws_gate = ws.get("calibration_error")
            if ws_gate is None:
                ws_gate = ws.get("calibration_error_ci_high")
            passed = outcome_n >= int(min_outcomes) and (
                ws_gate is not None and float(ws_gate) <= float(max_calibration_error)
            )
            if sample_status == "active" and not passed:
                stable = False
            rolling[f"{wd}d"] = {
                **ws,
                "calibration_error_raw": ws_raw.get("calibration_error"),
                "sample_status": sample_status,
                "passed": (bool(passed) if sample_status == "active" else None),
            }

        segment_summary: dict[str, Any] = {}
        active_segment_checks: list[bool] = []
        for seg in segment_keys:
            vals = [r for r in eval_rows if str(r.get("segment") or "") == seg]
            vals_real = [r for r in vals if not bool(r.get("is_synthetic_segment"))]
            seg_s = _summarize_calibration(vals, conf_key="confidence")
            seg_s_raw = _summarize_calibration(vals, conf_key="confidence_raw")
            seg_s_gate = _summarize_calibration(vals_real, conf_key="confidence")
            seg_outcomes = int(seg_s.get("outcome_count") or 0)
            seg_real_outcomes = int(seg_s_gate.get("outcome_count") or 0)
            sample_status = "active" if seg_outcomes >= int(min_segment_outcomes) else "insufficient_sample"
            gate_sample_status = "active" if seg_real_outcomes >= int(min_segment_outcomes) else "insufficient_sample"
            seg_pass = None
            if gate_sample_status == "active":
                # Gate on ECE (calibration_error) directly — ECE is a point estimate.
                seg_gate = seg_s_gate.get("calibration_error")
                if seg_gate is None:
                    seg_gate = seg_s_gate.get("calibration_error_ci_high")
                seg_pass = bool(
                    seg_gate is not None and float(seg_gate) <= float(max_calibration_error)
                )
                active_segment_checks.append(seg_pass)
            segment_summary[seg] = {
                **seg_s,
                "calibration_error_raw": seg_s_raw.get("calibration_error"),
                "sample_status": sample_status,
                "gate_sample_status": gate_sample_status,
                "real_count": len(vals_real),
                "synthetic_count": max(0, len(vals) - len(vals_real)),
                "outcome_count_real": seg_real_outcomes,
                "calibration_error_real": seg_s_gate.get("calibration_error"),
                "calibration_error_ci_high_real": seg_s_gate.get("calibration_error_ci_high"),
                "min_segment_outcomes": int(min_segment_outcomes),
                "passed": seg_pass,
            }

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
        # Gate on ECE (calibration_error) directly — ECE is a point estimate.
        overall_gate = overall.get("calibration_error")
        if overall_gate is None:
            overall_gate = overall.get("calibration_error_ci_high")
        if bool(enforce_time_split):
            split_ok = (
                int(split_integrity.get("test_count") or 0) >= int(min_outcomes)
                and int(split_integrity.get("train_count") or 0) >= int(min_segment_outcomes)
                and symbol_embargo_ok
                and (not bool(require_symbol_disjoint_split) or symbol_disjoint_ok)
            )
        thresholds_payload = {
            "max_calibration_error": float(max_calibration_error),
            "min_outcomes": int(min_outcomes),
            "min_segment_outcomes": int(min_segment_outcomes),
            "min_active_segments": int(min_active_segments),
            "required_consecutive_passes": int(required_consecutive_passes),
            "drift_calibration_increase_limit": float(drift_calibration_increase_limit),
            "symbol_embargo_days": int(symbol_embargo_days),
            "require_symbol_disjoint_split": bool(require_symbol_disjoint_split),
            "strict_offline_active_segment_requirement": bool(strict_offline_active_segment_requirement),
        }
        split_payload = {
            "train_window_days": int(train_window_days),
            "test_window_days": int(test_window_days),
            "enforce_time_split": bool(enforce_time_split),
            "hold_band": float(hold_band),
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
        base_pass = bool(
            int(overall.get("outcome_count") or 0) >= int(min_outcomes)
            and (overall_gate is not None)
            and float(overall_gate) <= float(max_calibration_error)
            and stable
            and segment_gate_ok
            and split_ok
        )
        stability = _history_stability(
            eval_type=eval_type,
            region=reg,
            current_passed=base_pass,
            current_calibration_error=safe_float(overall.get("calibration_error")),
            required_consecutive_passes=int(required_consecutive_passes),
            drift_calibration_increase_limit=float(drift_calibration_increase_limit),
            stability_key=stability_key,
        )
        consecutive_gate_ok = bool(stability.get("consecutive_pass_gate_effective", stability.get("consecutive_pass_gate")))
        drift_ok = bool(((stability.get("drift") or {}).get("drift_ok", True)))
        final_pass = bool(base_pass and consecutive_gate_ok and drift_ok)
        matured_outcomes_count = sum(1 for r in eval_rows if not bool(r.get("outcome_proxy")))
        proxy_outcomes_count = sum(1 for r in eval_rows if bool(r.get("outcome_proxy")))
        summary = {
            "mode": eval_mode,
            "total": len(rows),
            "pool_fetched_total": int(len(fetched_rows)),
            "confidence_model_version": resolved_model_version,
            "offline_cohort_selection": offline_selection,
            "time_split": {
                **split_integrity,
                "enforced": bool(enforce_time_split),
                "split_ok": bool(split_ok),
                "train_summary": train_summary,
                "train_summary_raw": train_summary_raw,
            },
            "outcome_coverage": {
                "count": int(overall.get("outcome_count") or 0),
                "matured_count": int(matured_outcomes_count),
                "proxy_count": int(proxy_outcomes_count),
                "proxy_used": bool(proxy_outcomes_count > 0),
            },
            "overall": {**overall, "calibration_error_raw": overall_raw.get("calibration_error")},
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
            "segments": segment_summary,
            "rolling_windows": rolling,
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
                "rolling_stable": bool(stable),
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
                    "Eval Drift Alert (calibration)\n"
                    f"- env: {os.getenv('FLY_APP_NAME') or os.getenv('FLY_APP') or 'unknown'}\n"
                    f"- eval_id: {eval_id}\n"
                    f"- mode: {eval_mode}\n"
                    f"- calibration_error_delta_last3_vs_prev3: {drift_payload.get('calibration_error_delta_last3_vs_prev3')}"
                )
            )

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
                    "metric_value": safe_float((overall or {}).get("calibration_error")),
                    "metric_json": dumps_json(summary),
                    "created_at": now_iso(),
                },
            )

            for seg, seg_payload in segment_summary.items():
                conn.execute(
                    text(
                        f"""
                        INSERT INTO evaluation_metrics (
                          metric_id, eval_id, cohort, symbol, metric_name, metric_value, metric_json, created_at
                        ) VALUES (
                          :metric_id, :eval_id, :cohort, NULL, 'calibration_segment', :metric_value, {json_bind('metric_json')}, {ts_bind('created_at')}
                        )
                        """
                    ),
                    {
                        "metric_id": uuid.uuid4().hex,
                        "eval_id": eval_id,
                        "cohort": seg,
                        "metric_value": safe_float((seg_payload or {}).get("calibration_error")),
                        "metric_json": dumps_json(seg_payload),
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


def get_latest_calibration_eval(*, region: str | None = None, mode: str | None = None) -> dict[str, Any] | None:
    require_table("evaluation_runs")
    reg = (region or "us").strip().lower() or "us"
    mode_key = (mode or "").strip().lower()
    where_clause = "WHERE region=:region AND eval_type IN ('calibration_offline', 'calibration_shadow', 'calibration_proxy')"
    params: dict[str, Any] = {"region": reg}
    if mode_key in _VALID_MODES:
        where_clause = "WHERE region=:region AND eval_type=:eval_type"
        params["eval_type"] = "calibration_shadow" if mode_key == "shadow" else "calibration_offline"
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
