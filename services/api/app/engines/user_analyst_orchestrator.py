from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone
import uuid
from typing import Any

log = logging.getLogger(__name__)

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table, require_table
from .recommendation_gate import run_recommendation_gate
from .research_factory_store import (
    dumps_json,
    json_bind,
    loads_json,
    normalize_region,
    now_iso,
    safe_float,
    ts_bind,
)
from .shared_symbol_packet import list_latest_shared_packets
from .user_strategy_agent import get_user_strategy

CONFIDENCE_MODEL_VERSION = "deterministic_action_v2"
_NOVELTY_LOOKBACK_DAYS = 45
_MIN_NOVEL_IDEA_RATIO = 0.35
_DEFAULT_ACTION_CONFIDENCE_PRIORS: dict[str, dict[str, float]] = {
    "BUY": {"prior": 0.54, "samples": 0.0},
    "HOLD": {"prior": 0.56, "samples": 0.0},
    "SELL": {"prior": 0.53, "samples": 0.0},
}


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    txt = str(value).strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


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


def _extract_target_value(payload: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        v = safe_float(payload.get(key))
        if v is not None and v > 0:
            return float(v)
    return None


def _normalize_target_packet(
    *,
    valuation: dict[str, Any],
    entry_price: float | None,
    upside_pct: float,
) -> dict[str, Any]:
    raw_target = valuation.get("target_range") if isinstance(valuation.get("target_range"), dict) else {}
    target = dict(raw_target) if isinstance(raw_target, dict) else {}
    low = _extract_target_value(target, ("low", "bear", "downside", "min"))
    mid = _extract_target_value(
        target,
        ("mid", "target", "target_price", "fair_value", "base", "base_case", "price", "value"),
    )
    high = _extract_target_value(target, ("high", "bull", "upside", "max"))

    if mid is None:
        mid = _extract_target_value(
            valuation,
            ("target", "target_price", "fair_value", "base_value", "intrinsic_value", "value"),
        )
    if mid is None and entry_price is not None and entry_price > 0:
        mid = float(entry_price) * (1.0 + float(upside_pct))
    if mid is None and low is not None and high is not None:
        mid = (float(low) + float(high)) / 2.0
    if mid is None:
        return {}

    spread = max(0.05, min(0.45, abs(float(upside_pct)) * 0.8 + 0.08))
    if low is None:
        low = float(mid) * (1.0 - spread)
    if high is None:
        high = float(mid) * (1.0 + spread)
    if low > high:
        low, high = high, low
    mid = max(float(low), min(float(high), float(mid)))

    out = {
        "low": round(float(low), 4),
        "mid": round(float(mid), 4),
        "high": round(float(high), 4),
    }
    if entry_price is not None and entry_price > 0:
        out["entry_price"] = round(float(entry_price), 4)
        out["upside_pct"] = round((float(mid) / float(entry_price)) - 1.0, 6)
    else:
        out["upside_pct"] = round(float(upside_pct), 6)
    return out


def _has_target_packet(target_json: Any) -> bool:
    tgt = _json_obj(target_json)
    if not tgt:
        return False
    mid = _target_mid(tgt)
    if mid is not None and mid > 0:
        return True
    low = safe_float(tgt.get("low"))
    high = safe_float(tgt.get("high"))
    return bool(low is not None and high is not None and low > 0 and high > 0)


def _dedupe_evidence_refs(refs: list[dict[str, Any]], *, max_items: int = 16) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        source_id = str(ref.get("source_id") or "").strip()
        source_kind = str(ref.get("source_kind") or "").strip() or "unknown"
        if not source_id:
            continue
        key = f"{source_id}::{source_kind}"
        if key in seen:
            continue
        seen.add(key)
        out.append({"source_id": source_id, "source_kind": source_kind})
        if len(out) >= int(max_items):
            break
    return out


def _normalize_evidence_refs(packet: dict[str, Any]) -> list[dict[str, Any]]:
    refs = packet.get("source_refs_json") if isinstance(packet.get("source_refs_json"), list) else []
    out = _dedupe_evidence_refs([r for r in refs if isinstance(r, dict)], max_items=24)
    if len(out) >= 2:
        return out

    symbol = str(packet.get("symbol") or "").upper().strip() or "UNKNOWN"
    packet_id = str(packet.get("packet_id") or "").strip() or f"shared_packet:{symbol}"
    version = int(safe_float(packet.get("version"), 1) or 1)
    out.extend(
        _dedupe_evidence_refs(
            [
                {"source_id": f"{packet_id}:v{version}", "source_kind": "internal_packet"},
                {"source_id": "shared_symbol_packets", "source_kind": "internal_packet"},
            ],
            max_items=24,
        )
    )

    fallbacks: list[dict[str, Any]] = []
    for domain_name, key in (
        ("fundamentals", "fundamentals_json"),
        ("valuation", "valuation_json"),
        ("industry", "industry_json"),
        ("management", "management_json"),
        ("news", "news_json"),
        ("risk", "risk_json"),
    ):
        payload = packet.get(key) if isinstance(packet.get(key), dict) else {}
        if payload:
            fallbacks.append({"source_id": f"{domain_name}:{symbol}", "source_kind": "internal_packet"})
    if fallbacks:
        out.extend(_dedupe_evidence_refs(fallbacks, max_items=24))
    return _dedupe_evidence_refs(out, max_items=24)


def _load_action_confidence_priors(*, region: str, model_version: str) -> dict[str, dict[str, float]]:
    priors: dict[str, dict[str, float]] = {k: dict(v) for k, v in _DEFAULT_ACTION_CONFIDENCE_PRIORS.items()}
    priors["__global__"] = {"prior": 0.59, "samples": 0.0}
    if not has_table("evaluation_runs"):
        return priors

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT summary_json
                FROM evaluation_runs
                WHERE region=:region
                  AND status='complete'
                  AND eval_type IN ('recommendation_backtest_shadow', 'recommendation_backtest_offline')
                  AND summary_json IS NOT NULL
                ORDER BY COALESCE(completed_at, created_at) DESC
                LIMIT 24
                """
            ),
            {"region": region},
        ).mappings().all()

    def _merge_payload(summary: dict[str, Any]) -> None:
        if not isinstance(summary, dict):
            return
        if str(summary.get("confidence_model_version") or "").strip() not in {"", model_version}:
            return
        models = summary.get("calibration_models") if isinstance(summary.get("calibration_models"), dict) else {}
        actions = models.get("actions") if isinstance(models.get("actions"), dict) else {}
        global_model = models.get("global") if isinstance(models.get("global"), dict) else {}
        global_prior = safe_float(global_model.get("prior"))
        global_samples = safe_float(global_model.get("samples"), 0.0) or 0.0
        if global_prior is not None:
            priors["__global__"] = {"prior": float(global_prior), "samples": float(global_samples)}
        for action in ("BUY", "HOLD", "SELL"):
            model = actions.get(action) if isinstance(actions.get(action), dict) else {}
            prior = safe_float(model.get("prior"))
            if prior is None:
                continue
            samples = safe_float(model.get("samples"), 0.0) or 0.0
            priors[action] = {"prior": float(prior), "samples": float(samples)}

    for row in rows:
        summary = loads_json(row.get("summary_json"), default={})
        if isinstance(summary, dict):
            _merge_payload(summary)
            # First matching payload is most recent.
            if str(summary.get("confidence_model_version") or "").strip() == model_version:
                break
    return priors


def _load_symbol_action_confidence_priors(
    *,
    region: str,
    symbols: list[str],
    decision_ts: datetime,
    lookback_days: int = 730,
) -> dict[str, dict[str, float]]:
    if not has_table("evaluation_outcomes_pit"):
        return {}
    syms = sorted({str(s or "").upper().strip() for s in symbols if str(s or "").strip()})
    if not syms:
        return {}
    reg = normalize_region(region)
    start_ts = decision_ts - timedelta(days=max(30, int(lookback_days)))
    out: dict[str, dict[str, float]] = {}
    with get_engine().connect() as conn:
        for i in range(0, len(syms), 250):
            chunk = syms[i : i + 250]
            binds = ", ".join(f":sym_{j}" for j in range(len(chunk)))
            rows = conn.execute(
                text(
                    f"""
                    SELECT symbol, action,
                           AVG(CASE WHEN outcome_success THEN 1.0 ELSE 0.0 END) AS prior,
                           COUNT(*) AS samples
                    FROM evaluation_outcomes_pit
                    WHERE region=:region
                      AND outcome_matured = TRUE
                      AND COALESCE(outcome_proxy, FALSE) = FALSE
                      AND created_at >= :start_ts
                      AND created_at < :decision_ts
                      AND symbol IN ({binds})
                    GROUP BY symbol, action
                    """
                ),
                {
                    "region": reg,
                    "start_ts": start_ts,
                    "decision_ts": decision_ts,
                    **{f"sym_{j}": sym for j, sym in enumerate(chunk)},
                },
            ).mappings().all()
            for row in rows:
                sym = str(row.get("symbol") or "").upper().strip()
                act = _action_bucket(row.get("action"))
                prior = safe_float(row.get("prior"))
                samples = safe_float(row.get("samples"), 0.0) or 0.0
                if not sym or prior is None or samples <= 0:
                    continue
                out[f"{sym}|{act}"] = {"prior": float(prior), "samples": float(samples)}
    return out


def _apply_action_prior_confidence(*, action: str, conf: float, priors: dict[str, dict[str, float]]) -> float:
    act = _action_bucket(action)
    action_prior = priors.get(act) if isinstance(priors.get(act), dict) else {}
    global_prior = priors.get("__global__") if isinstance(priors.get("__global__"), dict) else {}
    prior = safe_float(action_prior.get("prior"))
    samples = safe_float(action_prior.get("samples"), 0.0) or 0.0
    if prior is None:
        prior = safe_float(global_prior.get("prior"))
        samples = safe_float(global_prior.get("samples"), 0.0) or 0.0
    if prior is None:
        return _clamp_conf(conf)
    # Keep priors as a stabilizer, not a dominant confidence driver.
    blend = min(0.25, 0.04 + (float(samples) / (float(samples) + 300.0)) * 0.21)
    mixed = ((1.0 - blend) * _clamp_conf(conf)) + (blend * _clamp_conf(prior))
    return _clamp_conf(mixed)


def _apply_symbol_action_prior_confidence(
    *,
    symbol: str,
    action: str,
    conf: float,
    priors: dict[str, dict[str, float]],
) -> float:
    key = f"{str(symbol or '').upper().strip()}|{_action_bucket(action)}"
    payload = priors.get(key) if isinstance(priors.get(key), dict) else {}
    prior = safe_float(payload.get("prior"))
    samples = safe_float(payload.get("samples"), 0.0) or 0.0
    if prior is None or samples <= 0:
        return _clamp_conf(conf)
    # Symbol-action priors should be tempered to avoid confidence spikes.
    blend = min(0.30, 0.06 + (float(samples) / (float(samples) + 80.0)) * 0.24)
    mixed = ((1.0 - blend) * _clamp_conf(conf)) + (blend * _clamp_conf(prior))
    return _clamp_conf(mixed)


def _policy_confidence_cap(
    *,
    policy: dict[str, Any],
    action: str,
    quality: float,
    freshness: float,
    evidence_count: int,
) -> float:
    rp = str(policy.get("risk_profile") or "moderate").strip().lower()
    try:
        horizon_years = int(policy.get("horizon_years")) if policy.get("horizon_years") is not None else 7
    except Exception:
        horizon_years = 7

    if horizon_years <= 1:
        cap = 0.64
    elif horizon_years <= 2:
        cap = 0.67
    elif horizon_years <= 3:
        cap = 0.70
    else:
        cap = 0.74

    if rp == "aggressive":
        cap -= 0.02
    elif rp == "conservative":
        cap += 0.02

    act = _action_bucket(action)
    if act == "BUY":
        cap -= 0.03
    elif act == "SELL":
        cap -= 0.01

    if float(quality) < 60.0:
        cap -= 0.04
    if float(freshness) < 60.0:
        cap -= 0.04
    if int(evidence_count) < 2:
        cap -= 0.05

    return max(0.55, min(0.78, cap))


def _recommendation_contract_issues(row: dict[str, Any], *, min_evidence_refs: int) -> list[str]:
    reasons: list[str] = []
    refs = row.get("evidence_refs_json") if isinstance(row.get("evidence_refs_json"), list) else []
    if len(refs) < int(min_evidence_refs):
        reasons.append("insufficient_evidence")
    if not _has_target_packet(row.get("target_json")):
        reasons.append("missing_target_packet")
    conf = _clamp_conf(row.get("confidence"))
    if conf < 0.56:
        reasons.append("low_confidence")
    return reasons


def _risk_penalty(risk_json: Any) -> float:
    obj = _json_obj(risk_json)
    # Phase 9 Fix K: analyst-derived financial quality signals.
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
    # Phase 9 Fix M: beat acceleration leading indicator.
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


def _entry_price_from_valuation(valuation: dict[str, Any]) -> float | None:
    for key in ("current_price", "price", "spot", "last_price", "px"):
        v = safe_float(valuation.get(key))
        if v is not None and v > 0:
            return float(v)
    return None


def _latest_price_by_symbol(*, region: str, symbols: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    syms = sorted({str(s or "").upper().strip() for s in symbols if str(s or "").strip()})
    if not syms:
        return out

    if not has_table("market_price_daily"):
        return out

    with get_engine().connect() as conn:
        for i in range(0, len(syms), 200):
            chunk = syms[i : i + 200]
            binds = ", ".join(f":sym_{j}" for j in range(len(chunk)))
            params: dict[str, Any] = {"region": region}
            for j, sym in enumerate(chunk):
                params[f"sym_{j}"] = sym
            rows = conn.execute(
                text(
                    f"""
                    SELECT p.symbol, p.close
                    FROM market_price_daily p
                    JOIN (
                      SELECT symbol, MAX(ts) AS max_ts
                      FROM market_price_daily
                      WHERE region=:region AND symbol IN ({binds})
                      GROUP BY symbol
                    ) latest
                      ON latest.symbol = p.symbol AND latest.max_ts = p.ts
                    WHERE p.region=:region
                    """
                ),
                params,
            ).mappings().all()
            for row in rows:
                sym = str(row.get("symbol") or "").upper().strip()
                px = safe_float(row.get("close"))
                if sym and px is not None and px > 0:
                    out[sym] = float(px)
    return out


def _recent_user_symbols(
    *,
    user_id: str,
    region: str,
    asof_ts: datetime,
    lookback_days: int = _NOVELTY_LOOKBACK_DAYS,
) -> set[str]:
    if not has_table("user_recommendations"):
        return set()
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    end_ts = asof_ts
    start_ts = asof_ts - timedelta(days=max(1, int(lookback_days)))
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT DISTINCT symbol
                FROM user_recommendations
                WHERE user_id=:user_id
                  AND region=:region
                  AND created_at >= :start_ts
                  AND created_at < :end_ts
                """
            ),
            {
                "user_id": uid,
                "region": reg,
                "start_ts": start_ts,
                "end_ts": end_ts,
            },
        ).mappings().all()
    return {str(r.get("symbol") or "").upper().strip() for r in rows if str(r.get("symbol") or "").strip()}


def _list_shared_packets_asof(*, region: str, asof_ts: datetime, limit: int) -> list[dict[str, Any]]:
    lim = max(1, min(int(limit), 5000))
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT *
                FROM (
                  SELECT sp.*,
                         ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY asof_ts DESC) AS rn
                  FROM shared_symbol_packets sp
                  WHERE sp.region=:region AND sp.asof_ts <= :asof_ts
                ) ranked
                WHERE rn=1
                ORDER BY quality_score DESC NULLS LAST, asof_ts DESC, symbol ASC
                LIMIT :lim
                """
            ),
            {"region": region, "asof_ts": asof_ts.isoformat(), "lim": lim},
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for row in rows:
        rec = dict(row)
        rec["fundamentals_json"] = loads_json(rec.get("fundamentals_json"), default={})
        rec["valuation_json"] = loads_json(rec.get("valuation_json"), default={})
        rec["industry_json"] = loads_json(rec.get("industry_json"), default={})
        rec["management_json"] = loads_json(rec.get("management_json"), default={})
        rec["news_json"] = loads_json(rec.get("news_json"), default={})
        rec["risk_json"] = loads_json(rec.get("risk_json"), default={})
        rec["source_refs_json"] = loads_json(rec.get("source_refs_json"), default=[])
        out.append(rec)
    return out


def _fetch_analyst_signals_batch(*, region: str, symbols: list[str]) -> dict[str, dict[str, str]]:
    """Return {symbol: {accrual_signal, coverage_signal, beat_accel_label}} from the latest analyst run.

    Keys are only present when the signal is available; falls back to empty dict per symbol.
    Safe to call even if analyst_rankings table doesn't exist.
    """
    if not symbols or not has_table("analyst_rankings"):
        return {}
    syms = [s.upper().strip() for s in symbols if str(s or "").strip()]
    if not syms:
        return {}
    out: dict[str, dict[str, str]] = {}
    try:
        binds = ", ".join(f":s{i}" for i in range(len(syms)))
        sql = f"""
            SELECT symbol, checklist_json
            FROM analyst_rankings
            WHERE region=:region AND symbol IN ({binds})
            ORDER BY run_ts DESC
        """
        params: dict[str, Any] = {"region": region}
        for i, s in enumerate(syms):
            params[f"s{i}"] = s
        with get_engine().connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()
        seen: set[str] = set()
        for row in rows:
            sym = str(row.get("symbol") or "").upper().strip()
            if not sym or sym in seen:
                continue
            seen.add(sym)
            checklist = loads_json(row.get("checklist_json"), default={})
            merged = (checklist.get("signals_merged") or {}) if isinstance(checklist, dict) else {}
            rec: dict[str, str] = {}
            _accrual_lbl = str(((merged.get("earnings_accrual_signal") or {}).get("label") or "")).strip()
            if _accrual_lbl:
                rec["accrual_signal"] = _accrual_lbl
            _cov_lbl = str(((merged.get("interest_coverage_signal") or {}).get("label") or "")).strip()
            if _cov_lbl:
                rec["coverage_signal"] = _cov_lbl
            _ba_lbl = str(((merged.get("beat_acceleration_signal") or {}).get("label") or "")).strip()
            if _ba_lbl:
                rec["beat_accel_label"] = _ba_lbl
            out[sym] = rec
    except Exception:
        pass
    return out


def _infer_objective_tags(text_blob: str | None) -> list[str]:
    txt = str(text_blob or "").lower()
    tags: list[str] = []
    rules: list[tuple[str, tuple[str, ...]]] = [
        ("income", ("income", "dividend", "yield", "cash flow income", "monthly income")),
        ("growth", ("growth", "compound", "compounding", "outperform", "expansion", "high return")),
        ("value", ("value", "undervalued", "cheap", "margin of safety", "discount")),
        ("quality", ("quality", "durable", "moat", "profitability", "cash flow durability")),
        ("momentum", ("momentum", "trend", "breakout", "catalyst", "near term")),
        ("defensive", ("capital preservation", "downside", "low volatility", "stability", "preserve capital")),
    ]
    for tag, keys in rules:
        if any(k in txt for k in keys):
            tags.append(tag)
    if not tags:
        tags.append("balanced")
    return tags[:4]


def _policy_defaults(policy: dict[str, Any] | None) -> dict[str, Any]:
    p = dict(policy or {})
    ips = p.get("ips_json") if isinstance(p.get("ips_json"), dict) else {}
    ips_profile = ips.get("investment_policy_statement") if isinstance(ips.get("investment_policy_statement"), dict) else {}
    constraints = ips.get("portfolio_constraints") if isinstance(ips.get("portfolio_constraints"), dict) else {}
    prefs = ips.get("research_preferences") if isinstance(ips.get("research_preferences"), dict) else {}
    goals_json = p.get("goals_json") if isinstance(p.get("goals_json"), dict) else {}

    risk_profile = str(p.get("risk_profile") or ips_profile.get("risk_profile") or "moderate").lower()
    max_position = safe_float(constraints.get("max_position_size"), 0.12) or 0.12
    min_holdings = int(constraints.get("min_holdings") or 10)
    evidence_min = int((prefs.get("evidence_min_sources") if isinstance(prefs, dict) else 2) or 2)
    valuation_margin = safe_float(prefs.get("valuation_margin_of_safety"), 0.12) or 0.12
    objective = str(ips_profile.get("objective") or goals_json.get("objective") or "Risk-adjusted long-term growth")
    goals_blob = " ".join(
        [
            objective,
            str(goals_json.get("objective") or ""),
            str(goals_json.get("text") or ""),
        ]
    )
    objective_tags = [str(x).strip().lower() for x in (prefs.get("objective_tags") or []) if str(x).strip()] if isinstance(prefs, dict) else []
    if not objective_tags:
        objective_tags = _infer_objective_tags(goals_blob)
    horizon_years = int(p.get("horizon_years") or ips_profile.get("horizon_years") or 7)
    liquidity_need = str(p.get("liquidity_need") or ips_profile.get("liquidity_need") or "medium").lower()

    return {
        "risk_profile": risk_profile,
        "max_position_size": max(0.02, min(0.25, max_position)),
        "min_holdings": max(5, min(60, min_holdings)),
        "evidence_min_sources": max(1, min(6, evidence_min)),
        "objective": objective,
        "objective_tags": objective_tags,
        "horizon_years": max(1, min(40, horizon_years)),
        "liquidity_need": liquidity_need,
        "valuation_margin_of_safety": max(0.02, min(0.4, valuation_margin)),
    }


def _component_weights(policy: dict[str, Any]) -> dict[str, float]:
    rp = str(policy.get("risk_profile") or "moderate").lower()
    tags = {str(x).strip().lower() for x in (policy.get("objective_tags") or []) if str(x).strip()}
    if not tags:
        tags = {"balanced"}

    # Base weights before normalization.
    w = {
        "quality": 0.30,
        "freshness": 0.12,
        "management": 0.16,
        "event": 0.08,
        "upside": 0.24,
        "risk": 0.10,
    }

    if "growth" in tags:
        w["upside"] += 0.12
        w["event"] += 0.06
        w["risk"] -= 0.06
    if "value" in tags:
        w["upside"] += 0.10
        w["quality"] -= 0.04
    if "quality" in tags:
        w["quality"] += 0.10
        w["management"] += 0.05
    if "defensive" in tags:
        w["risk"] += 0.14
        w["quality"] += 0.04
        w["upside"] -= 0.10
        w["event"] -= 0.04
    if "momentum" in tags:
        w["event"] += 0.16
        w["freshness"] += 0.08
        w["upside"] += 0.04
        w["quality"] -= 0.06
    if "income" in tags:
        w["risk"] += 0.08
        w["management"] += 0.04
        w["event"] -= 0.04

    if rp == "conservative":
        w["risk"] += 0.12
        w["quality"] += 0.06
        w["upside"] -= 0.10
        w["event"] -= 0.04
    elif rp == "aggressive":
        w["upside"] += 0.12
        w["event"] += 0.06
        w["risk"] -= 0.08

    # Clamp and normalize.
    for k in w:
        w[k] = max(0.02, min(0.55, float(w[k])))
    total = sum(w.values()) or 1.0
    return {k: float(v) / total for k, v in w.items()}


def _score_packet(packet: dict[str, Any], policy: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    valuation = packet.get("valuation_json") if isinstance(packet.get("valuation_json"), dict) else {}
    risk = packet.get("risk_json") if isinstance(packet.get("risk_json"), dict) else {}
    industry = packet.get("industry_json") if isinstance(packet.get("industry_json"), dict) else {}
    management = packet.get("management_json") if isinstance(packet.get("management_json"), dict) else {}
    news = packet.get("news_json") if isinstance(packet.get("news_json"), dict) else {}

    quality = safe_float(packet.get("quality_score"), 50.0) or 50.0
    freshness = safe_float(packet.get("freshness_score"), 40.0) or 40.0
    upside = safe_float(valuation.get("upside_pct"), 0.0) or 0.0
    fragility = str(risk.get("fragility") or "medium").lower()
    risk_score = safe_float(risk.get("risk_score"), 50.0) or 50.0
    liquidity_bucket = str(risk.get("liquidity_bucket") or "unknown").lower()
    mgmt = safe_float(management.get("management_score"), 50.0) or 50.0
    event_score = safe_float(news.get("event_score"), 45.0) or 45.0

    upside_score = max(0.0, min(100.0, 50.0 + max(-40.0, min(40.0, upside * 100.0))))
    risk_safety_score = max(0.0, min(100.0, 100.0 - risk_score))
    w = _component_weights(policy)

    fit = 0.0
    fit += quality * w["quality"]
    fit += freshness * w["freshness"]
    fit += mgmt * w["management"]
    fit += event_score * w["event"]
    fit += upside_score * w["upside"]
    fit += risk_safety_score * w["risk"]

    if fragility == "low":
        fit += 8.0
    elif fragility == "high":
        fit -= 10.0

    stance = str(industry.get("stance") or "mixed").lower()
    if stance == "positive":
        fit += 4.0
    elif stance == "negative":
        fit -= 4.0

    # Risk-profile overlays
    rp = str(policy.get("risk_profile") or "moderate")
    if rp == "conservative":
        if fragility == "high":
            fit -= 12.0
        fit += min(7.0, (100.0 - (safe_float(risk.get("risk_score"), 50.0) or 50.0)) * 0.12)
    elif rp == "aggressive":
        fit += max(0.0, upside * 100.0 * 0.12)

    reasons: list[str] = []
    excludes: list[str] = []
    if upside > 0.15:
        reasons.append("attractive_upside")
    if quality >= 65:
        reasons.append("strong_packet_quality")
    if freshness >= 70:
        reasons.append("fresh_research")
    if mgmt >= 65:
        reasons.append("strong_management_signal")
    if fragility == "low":
        reasons.append("low_fragility")

    if fragility == "high" and rp == "conservative":
        excludes.append("fragility_above_policy")
    if freshness < 35:
        excludes.append("stale_research_packet")
    if quality < 40:
        excludes.append("low_packet_quality")

    # Objective overlays
    objective_tags = {str(x).strip().lower() for x in (policy.get("objective_tags") or []) if str(x).strip()}
    if not objective_tags:
        objective_tags = {"balanced"}
    margin = float(policy.get("valuation_margin_of_safety") or 0.12)

    if "growth" in objective_tags:
        growth_bonus = max(0.0, min(14.0, upside * 100.0 * 0.30))
        fit += growth_bonus
        fit += max(0.0, event_score - 50.0) * 0.14
        if growth_bonus >= 2.0:
            reasons.append("goal_growth_alignment")

    if "value" in objective_tags:
        valuation_gap = (upside - margin) * 100.0
        fit += max(-12.0, min(16.0, valuation_gap * 0.35))
        if upside >= margin:
            reasons.append("goal_value_alignment")
        elif upside < 0:
            excludes.append("insufficient_margin_of_safety")

    if "quality" in objective_tags:
        fit += max(-6.0, min(10.0, (quality - 55.0) * 0.14))
        fit += max(-4.0, min(8.0, (mgmt - 55.0) * 0.10))
        if quality >= 70 and mgmt >= 65:
            reasons.append("goal_quality_alignment")

    if "momentum" in objective_tags:
        fit += max(-6.0, min(14.0, (event_score - 50.0) * 0.22))
        if freshness < 50:
            fit -= 3.0
            excludes.append("momentum_signal_not_fresh")
        elif event_score >= 60:
            reasons.append("goal_momentum_alignment")

    if "defensive" in objective_tags or rp == "conservative":
        fit += max(-10.0, min(14.0, (60.0 - risk_score) * 0.24))
        if fragility == "high":
            fit -= 10.0
        if risk_score <= 45:
            reasons.append("goal_capital_preservation_alignment")

    if "income" in objective_tags:
        fit += max(-6.0, min(8.0, (58.0 - risk_score) * 0.14))
        if fragility == "low":
            reasons.append("goal_income_stability_alignment")
        elif fragility == "high":
            excludes.append("income_stability_risk")

    horizon_years = int(policy.get("horizon_years") or 7)
    if horizon_years <= 3:
        fit += max(-5.0, min(7.0, (event_score - 48.0) * 0.14))
        if freshness < 45:
            excludes.append("short_horizon_requires_fresher_signals")
    elif horizon_years >= 10:
        fit += max(-5.0, min(7.0, (quality - 55.0) * 0.10))
        fit += max(-4.0, min(6.0, (mgmt - 55.0) * 0.08))

    liquidity_need = str(policy.get("liquidity_need") or "medium").lower()
    if liquidity_need == "high" and liquidity_bucket == "low":
        fit -= 12.0
        excludes.append("liquidity_below_goal")
    elif liquidity_need in {"high", "medium"} and liquidity_bucket == "high":
        reasons.append("liquidity_matches_goal")

    # De-duplicate while preserving order.
    reasons = list(dict.fromkeys([r for r in reasons if r]))
    excludes = list(dict.fromkeys([r for r in excludes if r]))
    fit = max(0.0, min(100.0, fit))

    return fit, reasons, excludes


def _build_action(
    *,
    fit: float,
    upside_pct: float,
    fragility: str,
    risk_score: float,
    freshness: float,
    objective_tags: list[str] | set[str] | tuple[str, ...] | None = None,
) -> str:
    frag = (fragility or "medium").lower()
    tags = {str(x).strip().lower() for x in (objective_tags or []) if str(x).strip()}
    defensive_bias = bool(tags.intersection({"defensive", "income", "capital preservation"}))
    aggressive_bias = bool(tags.intersection({"growth", "momentum"}))

    if (
        frag == "high"
        and (safe_float(risk_score, 50.0) or 50.0) >= (58.0 if aggressive_bias else 54.0)
        and upside_pct <= 0.10
    ):
        return "SELL"
    if upside_pct <= -0.06:
        return "SELL"
    if fit <= (42.0 if aggressive_bias else 46.0) and (safe_float(risk_score, 50.0) or 50.0) >= 60.0:
        return "SELL"
    if freshness < 35 and upside_pct <= 0.0 and fit < 55:
        return "SELL"

    buy_fit = 62.0 if aggressive_bias else 74.0
    buy_upside = 0.03 if aggressive_bias else 0.10
    if fit >= buy_fit and upside_pct >= buy_upside and frag != "high":
        return "BUY"
    if fit >= (70.0 if aggressive_bias else 78.0) and upside_pct >= 0.02 and frag in {"low", "medium"} and freshness >= 48:
        return "BUY"
    if aggressive_bias and fit >= 58.0 and upside_pct >= 0.015 and frag == "low":
        return "BUY"
    if aggressive_bias and upside_pct <= -0.03 and (safe_float(risk_score, 50.0) or 50.0) >= 56.0:
        return "SELL"
    if aggressive_bias:
        rs = safe_float(risk_score, 50.0) or 50.0
        if rs >= 62.0 and frag != "low":
            return "SELL"
        if upside_pct >= 0.0 and fit >= 52.0:
            return "BUY"
    if defensive_bias and fit < 52 and (safe_float(risk_score, 50.0) or 50.0) >= 56:
        return "SELL"
    return "HOLD"


def _rebalance_actions_for_policy(
    *,
    scored: list[dict[str, Any]],
    policy: dict[str, Any],
) -> None:
    if not scored:
        return
    tags = {str(x).strip().lower() for x in (policy.get("objective_tags") or []) if str(x).strip()}
    rp = str(policy.get("risk_profile") or "moderate").lower()
    if rp == "aggressive" or tags.intersection({"growth", "momentum"}):
        min_buy_ratio = 0.35
    elif rp == "conservative" or tags.intersection({"defensive", "income"}):
        min_buy_ratio = 0.10
    else:
        min_buy_ratio = 0.22
    min_buy_count = max(1, int(round(len(scored) * min_buy_ratio)))

    buy_count = sum(1 for r in scored if _action_bucket(r.get("action")) == "BUY")
    if buy_count < min_buy_count:
        needed = min_buy_count - buy_count
        promote_pool = [
            r
            for r in scored
            if _action_bucket(r.get("action")) == "HOLD"
            and (safe_float(r.get("fit_score"), 0.0) or 0.0) >= 75.0
            and safe_float(_json_obj(r.get("target_json")).get("upside_pct")) is not None
            and (safe_float(_json_obj(r.get("target_json")).get("upside_pct"), 0.0) or 0.0) >= 0.10
            and str((_json_obj(r.get("risk_json")).get("fragility") or "medium")).lower() == "low"
        ]
        promote_pool.sort(key=lambda x: (safe_float(x.get("fit_score"), 0.0) or 0.0), reverse=True)
        for row in promote_pool:
            if needed <= 0:
                break
            row["action"] = "BUY"
            row["fit_reasons"] = list(dict.fromkeys([*(row.get("fit_reasons") or []), "action_promoted_for_policy"]))
            needed -= 1

    if rp == "conservative" or tags.intersection({"defensive", "income"}):
        demote_pool = [
            r
            for r in scored
            if _action_bucket(r.get("action")) == "HOLD"
            and (
                (safe_float(r.get("fit_score"), 0.0) or 0.0) < 45.0
                or (safe_float(_json_obj(r.get("risk_json")).get("risk_score"), 50.0) or 50.0) >= 62.0
            )
        ]
        demote_pool.sort(key=lambda x: (safe_float(x.get("fit_score"), 0.0) or 0.0))
        sell_quota = max(1, int(round(len(scored) * 0.08)))
        current_sell = sum(1 for r in scored if _action_bucket(r.get("action")) == "SELL")
        to_flip = max(0, sell_quota - current_sell)
        for row in demote_pool:
            if to_flip <= 0:
                break
            row["action"] = "SELL"
            row["excluded_reasons"] = list(dict.fromkeys([*(row.get("excluded_reasons") or []), "risk_not_aligned"]))
            to_flip -= 1


def _select_recommendations_with_action_balance(
    *,
    scored: list[dict[str, Any]],
    rec_limit: int,
    policy: dict[str, Any],
    recent_symbols: set[str] | None = None,
) -> list[dict[str, Any]]:
    if not scored or rec_limit <= 0:
        return []
    ordered = list(scored)
    eligible = [row for row in ordered if not bool(row.get("blocked"))]
    pool = eligible if eligible else ordered

    tags = {str(x).strip().lower() for x in (policy.get("objective_tags") or []) if str(x).strip()}
    rp = str(policy.get("risk_profile") or "moderate").strip().lower()
    buy_ratio = 0.35
    sell_ratio = 0.15
    if rp == "conservative" or tags.intersection({"defensive", "income"}):
        buy_ratio = 0.20
        sell_ratio = 0.20
    elif rp == "aggressive" or tags.intersection({"growth", "momentum"}):
        buy_ratio = 0.45
        sell_ratio = 0.15

    buy_target = max(1, int(round(rec_limit * buy_ratio)))
    sell_target = max(0, int(round(rec_limit * sell_ratio)))
    hold_target = max(0, rec_limit - buy_target - sell_target)

    pools: dict[str, list[dict[str, Any]]] = {"BUY": [], "HOLD": [], "SELL": []}
    for row in pool:
        pools[_action_bucket(row.get("action"))].append(row)

    recent = {str(s or "").upper().strip() for s in (recent_symbols or set()) if str(s or "").strip()}
    picks: list[dict[str, Any]] = []
    picked_symbols: set[str] = set()
    novel_count = 0
    novel_target = max(1, int(round(rec_limit * float(_MIN_NOVEL_IDEA_RATIO))))

    def _take(action: str, target: int) -> None:
        if target <= 0:
            return
        nonlocal novel_count
        pool_rows = pools.get(action, [])
        # First pass: prioritize symbols not recently recommended.
        for prefer_novel in (True, False):
            if target <= 0:
                break
            for row in pool_rows:
                if len(picks) >= rec_limit or target <= 0:
                    break
                sym = str(row.get("symbol") or "").upper()
                if not sym or sym in picked_symbols:
                    continue
                is_novel = sym not in recent
                if prefer_novel and (not is_novel):
                    continue
                if (not prefer_novel) and (novel_count < novel_target) and (not is_novel):
                    # While we are below target novelty, continue to prefer unseen symbols.
                    continue
                picks.append(row)
                picked_symbols.add(sym)
                if is_novel:
                    novel_count += 1
                target -= 1

    _take("BUY", buy_target)
    _take("HOLD", hold_target)
    _take("SELL", sell_target)

    if len(picks) < rec_limit:
        for prefer_novel in (True, False):
            if len(picks) >= rec_limit:
                break
            for row in ordered:
                sym = str(row.get("symbol") or "").upper()
                if not sym or sym in picked_symbols:
                    continue
                is_novel = sym not in recent
                if prefer_novel and (not is_novel):
                    continue
                if (not prefer_novel) and (novel_count < novel_target) and (not is_novel):
                    continue
                picks.append(row)
                picked_symbols.add(sym)
                if is_novel:
                    novel_count += 1
                if len(picks) >= rec_limit:
                    break
    return picks[:rec_limit]


def run_user_analyst(
    *,
    user_id: str | None,
    region: str | None = None,
    candidate_limit: int = 120,
    recommendation_limit: int = 12,
    run_gate: bool = True,
    asof_ts: str | datetime | None = None,
    created_at_override: str | datetime | None = None,
    run_id_override: str | None = None,
    confidence_model_version: str | None = None,
) -> dict[str, Any]:
    require_table("user_candidate_sets")
    require_table("user_recommendations")

    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    run_id = str(run_id_override or "").strip() or uuid.uuid4().hex
    created_dt = _parse_dt(created_at_override) if created_at_override is not None else None
    now = (created_dt or datetime.now(timezone.utc)).isoformat()
    model_version = str(confidence_model_version or CONFIDENCE_MODEL_VERSION).strip() or CONFIDENCE_MODEL_VERSION

    policy_row = get_user_strategy(user_id=uid, region=reg)
    policy = _policy_defaults(policy_row)

    # Load a broader packet universe than the final candidate list so policy changes
    # can materially reshape rankings for the same user.
    candidate_target = max(20, int(candidate_limit))
    packet_limit = max(600, min(5000, candidate_target * 10))
    asof_dt = _parse_dt(asof_ts)
    packets: list[dict[str, Any]]
    if asof_dt is None:
        from app.engines.user_rankings import get_user_analysis_symbols as _get_user_syms
        from app.core.config import settings as _cfg
        _user_syms = _get_user_syms(uid, region=reg, top_n=_cfg.USER_RANKINGS_TOP_N)
        # Portfolio-aware: ensure held symbols are always analyzed
        if _cfg.PORTFOLIO_AWARE_ANALYST_ENABLED:
            try:
                from .portfolio_rebalance import get_user_portfolio_symbols as _get_port_syms
                _port_syms = _get_port_syms(uid, region=reg)
                if _port_syms:
                    _user_syms = list(dict.fromkeys(_port_syms + (_user_syms or [])))
            except Exception as _pex:
                log.debug("portfolio symbol merge failed: %s", _pex)
        packets = list_latest_shared_packets(
            region=reg,
            limit=packet_limit,
            symbols=_user_syms if _user_syms else None,
        )
    else:
        packets = _list_shared_packets_asof(region=reg, asof_ts=asof_dt, limit=packet_limit)
        if not packets:
            packets = list_latest_shared_packets(region=reg, limit=packet_limit)
    if not packets:
        return {
            "ok": False,
            "error": "no_shared_symbol_packets",
            "run_id": run_id,
            "user_id": uid,
            "region": reg,
        }

    latest_price_map = _latest_price_by_symbol(
        region=reg,
        symbols=[str(p.get("symbol") or "").upper().strip() for p in packets],
    )
    min_evidence_refs = max(1, int(policy.get("evidence_min_sources") or 2))
    action_priors = _load_action_confidence_priors(region=reg, model_version=model_version)
    decision_ts = created_dt or datetime.now(timezone.utc)
    symbol_action_priors = _load_symbol_action_confidence_priors(
        region=reg,
        symbols=[str(p.get("symbol") or "").upper().strip() for p in packets],
        decision_ts=decision_ts,
    )
    # Phase 9: batch-fetch analyst signals (beat_accel, accrual, coverage) to enrich risk_json.
    _analyst_signals_map = _fetch_analyst_signals_batch(
        region=reg,
        symbols=[str(p.get("symbol") or "").upper().strip() for p in packets],
    )

    scored: list[dict[str, Any]] = []
    for packet in packets:
        sym = str(packet.get("symbol") or "").upper().strip()
        if not sym:
            continue

        fit, reasons, excludes = _score_packet(packet, policy)
        valuation = packet.get("valuation_json") if isinstance(packet.get("valuation_json"), dict) else {}
        risk = packet.get("risk_json") if isinstance(packet.get("risk_json"), dict) else {}
        industry = packet.get("industry_json") if isinstance(packet.get("industry_json"), dict) else {}
        management = packet.get("management_json") if isinstance(packet.get("management_json"), dict) else {}
        news = packet.get("news_json") if isinstance(packet.get("news_json"), dict) else {}

        upside = safe_float(valuation.get("upside_pct"), 0.0) or 0.0
        fragility = str(risk.get("fragility") or "medium")
        risk_score = safe_float(risk.get("risk_score"), 50.0) or 50.0

        quality = safe_float(packet.get("quality_score"), 50.0) or 50.0
        freshness = safe_float(packet.get("freshness_score"), 40.0) or 40.0
        evidence_refs = _normalize_evidence_refs(packet)
        action = _build_action(
            fit=fit,
            upside_pct=upside,
            fragility=fragility,
            risk_score=risk_score,
            freshness=freshness,
            objective_tags=policy.get("objective_tags"),
        )
        base_conf = max(0.05, min(0.95, (fit / 100.0) * 0.55 + (quality / 100.0) * 0.25 + (freshness / 100.0) * 0.20))
        position_size_pct = min(
            float(policy.get("max_position_size") or 0.12),
            max(0.01, round(((fit / 100.0) * float(policy.get("max_position_size") or 0.12)), 4)),
        )
        risk_json: dict[str, Any] = {
            "fragility": fragility,
            "risk_score": risk.get("risk_score"),
            "max_drawdown": risk.get("max_drawdown"),
            "liquidity_bucket": risk.get("liquidity_bucket"),
        }
        # Phase 9 Fix K/M: enrich with analyst financial quality signals when available.
        _asig = _analyst_signals_map.get(sym, {})
        if _asig.get("accrual_signal"):
            risk_json["accrual_signal"] = _asig["accrual_signal"]
        if _asig.get("coverage_signal"):
            risk_json["coverage_signal"] = _asig["coverage_signal"]
        if _asig.get("beat_accel_label"):
            risk_json["beat_accel_label"] = _asig["beat_accel_label"]
        entry_price = latest_price_map.get(sym)
        if entry_price is None:
            entry_price = _entry_price_from_valuation(valuation)
        target_json = _normalize_target_packet(
            valuation=valuation,
            entry_price=entry_price,
            upside_pct=upside,
        )
        thesis = str((packet.get("fundamentals_json") or {}).get("summary") or "").strip()
        if not thesis:
            thesis = str(valuation.get("summary") or industry.get("summary") or management.get("summary") or news.get("summary") or "").strip()
        confidence = _feature_confidence(
            row={
                "data_quality_score": quality,
                "freshness_score": freshness,
                "position_size_pct": position_size_pct,
                "target_json": target_json,
                "risk_json": risk_json,
                "status": "draft",
                "beat_accel_label": _asig.get("beat_accel_label", ""),
            },
            action=action,
            base_conf=base_conf,
            entry_price=entry_price,
        )
        confidence = _apply_action_prior_confidence(
            action=action,
            conf=confidence,
            priors=action_priors,
        )
        confidence = _apply_symbol_action_prior_confidence(
            symbol=sym,
            action=action,
            conf=confidence,
            priors=symbol_action_priors,
        )
        objective_tags = {str(x).strip().lower() for x in (policy.get("objective_tags") or []) if str(x).strip()}
        if (
            str(policy.get("risk_profile") or "").lower() == "aggressive"
            or objective_tags.intersection({"growth", "momentum"})
        ):
            if action == "BUY":
                confidence -= 0.02
            elif action == "HOLD":
                confidence -= 0.03
        confidence = 0.5 + ((float(confidence) - 0.5) * 0.62)
        confidence = min(
            confidence,
            _policy_confidence_cap(
                policy=policy,
                action=action,
                quality=quality,
                freshness=freshness,
                evidence_count=len(evidence_refs),
            ),
        )
        confidence = _clamp_conf(confidence)

        row = {
            "symbol": sym,
            "fit_score": fit,
            "fit_reasons": reasons,
            "excluded_reasons": excludes,
            "action": action,
            "confidence": confidence,
            "position_size_pct": position_size_pct,
            "target_json": target_json,
            "risk_json": risk_json,
            "thesis": thesis[:1200],
            "why_now": str(news.get("why_now") or "")[:700] or None,
            "industry_context_json": {
                "sector": industry.get("sector"),
                "industry": industry.get("industry"),
                "stance": industry.get("stance"),
                "summary": industry.get("summary"),
            },
            "management_context_json": {
                "management_score": management.get("management_score"),
                "governance_risks": management.get("governance_risks"),
                "capital_allocation_notes": management.get("capital_allocation_notes"),
            },
            "key_risks_json": risk.get("red_flags") if isinstance(risk.get("red_flags"), list) else [],
            "falsifiers_json": (
                [{"type": "price_break", "condition": "thesis_invalidated_if_drawdown_gt_25pct"}]
                if str(action) == "BUY"
                else []
            ),
            "triggers_json": news.get("triggers") if isinstance(news.get("triggers"), list) else [],
            "evidence_refs_json": evidence_refs,
            "evidence_count": len(evidence_refs),
            "data_quality_score": quality,
            "freshness_score": freshness,
            "status": "draft",
            "confidence_model_version": model_version,
            "blocked": any(
                x in {"fragility_above_policy", "liquidity_below_goal", "insufficient_margin_of_safety"}
                for x in excludes
            )
            and str(action).upper() != "SELL",
        }
        row["contract_issues"] = _recommendation_contract_issues(row, min_evidence_refs=min_evidence_refs)
        row["contract_valid"] = len(row["contract_issues"]) == 0
        scored.append(row)

    scored.sort(key=lambda x: (float(x.get("fit_score") or 0.0), float(x.get("confidence") or 0.0)), reverse=True)

    # Keep candidate set bounded while preserving policy-ranked ordering.
    scored = scored[:candidate_target]
    _rebalance_actions_for_policy(scored=scored, policy=policy)
    for row in scored:
        # Re-check contract after action rebalance changed confidence/action.
        row["contract_issues"] = _recommendation_contract_issues(row, min_evidence_refs=min_evidence_refs)
        row["contract_valid"] = len(row["contract_issues"]) == 0

    rec_limit = max(1, min(int(recommendation_limit), len(scored)))
    current_created_dt = created_dt or datetime.now(timezone.utc)
    recent_symbols = _recent_user_symbols(
        user_id=uid,
        region=reg,
        asof_ts=current_created_dt,
        lookback_days=_NOVELTY_LOOKBACK_DAYS,
    )
    selected_seed = _select_recommendations_with_action_balance(
        scored=scored,
        rec_limit=rec_limit,
        policy=policy,
        recent_symbols=recent_symbols,
    )
    selected: list[dict[str, Any]] = []
    selected_symbols: set[str] = set()
    contract_drop_reasons: dict[str, int] = {}
    for row in selected_seed:
        issues = list(row.get("contract_issues") or [])
        if issues:
            for reason in issues:
                contract_drop_reasons[reason] = int(contract_drop_reasons.get(reason) or 0) + 1
            continue
        sym = str(row.get("symbol") or "").upper()
        if not sym or sym in selected_symbols:
            continue
        selected.append(row)
        selected_symbols.add(sym)
    if len(selected) < rec_limit:
        for row in scored:
            if not bool(row.get("contract_valid")):
                continue
            sym = str(row.get("symbol") or "").upper()
            if not sym or sym in selected_symbols:
                continue
            selected.append(row)
            selected_symbols.add(sym)
            if len(selected) >= rec_limit:
                break

    # Phase 6B: apply risk-budget position sizing to final recommendations
    _rb_enabled = os.getenv("RISK_BUDGET_ENABLED", "1").lower() in ("1", "true", "yes")
    if _rb_enabled and selected:
        try:
            from .risk_budget import size_position
            with get_engine().connect() as _rb_conn:
                for rec in selected:
                    _sym = str(rec.get("symbol") or "").upper().strip()
                    _quality = float(rec.get("quality_score") or rec.get("fit_score") or 60.0)
                    _conviction_int = max(1, min(100, int(_quality)))
                    try:
                        _sizing = size_position(
                            symbol=_sym,
                            conviction=_conviction_int,
                            portfolio_state={},
                            conn=_rb_conn,
                        )
                        rec["position_size_pct"] = _sizing["recommended_pct"]
                        rec["size_rationale"] = _sizing["rationale"]
                    except Exception as _e:
                        log.warning("size_position failed for %s: %s", _sym, _e)
        except Exception as _e:
            log.warning("risk_budget phase skipped: %s", _e)

    # Portfolio-aware: annotate recommendations with current portfolio weights
    if os.getenv("PORTFOLIO_AWARE_ANALYST_ENABLED", "1").lower() in ("1", "true", "yes"):
        try:
            from .portfolio_rebalance import annotate_with_portfolio_weights
            annotate_with_portfolio_weights(scored, uid, reg)
        except Exception as _pex:
            log.debug("portfolio annotation failed: %s", _pex)

    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                DELETE FROM user_candidate_sets
                WHERE run_id=:run_id AND user_id=:user_id AND region=:region
                """
            ),
            {"run_id": run_id, "user_id": uid, "region": reg},
        )
        conn.execute(
            text(
                """
                DELETE FROM user_recommendations
                WHERE run_id=:run_id AND user_id=:user_id AND region=:region
                """
            ),
            {"run_id": run_id, "user_id": uid, "region": reg},
        )
        for row in scored:
            conn.execute(
                text(
                    f"""
                    INSERT INTO user_candidate_sets (
                      candidate_id, run_id, user_id, region, symbol,
                      fit_score, fit_reasons_json, excluded_reasons_json, created_at
                    ) VALUES (
                      :candidate_id, :run_id, :user_id, :region, :symbol,
                      :fit_score, {json_bind('fit_reasons_json')}, {json_bind('excluded_reasons_json')}, {ts_bind('created_at')}
                    )
                    ON CONFLICT (run_id, user_id, region, symbol) DO UPDATE SET
                      fit_score = EXCLUDED.fit_score,
                      fit_reasons_json = EXCLUDED.fit_reasons_json,
                      excluded_reasons_json = EXCLUDED.excluded_reasons_json,
                      created_at = EXCLUDED.created_at
                    """
                ),
                {
                    "candidate_id": uuid.uuid4().hex,
                    "run_id": run_id,
                    "user_id": uid,
                    "region": reg,
                    "symbol": row["symbol"],
                    "fit_score": row["fit_score"],
                    "fit_reasons_json": dumps_json(row["fit_reasons"]),
                    "excluded_reasons_json": dumps_json(row["excluded_reasons"]),
                    "created_at": now,
                },
            )

        for row in selected:
            conn.execute(
                text(
                    f"""
                    INSERT INTO user_recommendations (
                      recommendation_id, run_id, user_id, region, symbol, action,
                      confidence, position_size_pct, target_json, risk_json,
                      thesis, why_now, industry_context_json, management_context_json,
                      key_risks_json, falsifiers_json, triggers_json, evidence_refs_json,
                      data_quality_score, freshness_score, confidence_model_version, status, created_at, updated_at
                    ) VALUES (
                      :recommendation_id, :run_id, :user_id, :region, :symbol, :action,
                      :confidence, :position_size_pct, {json_bind('target_json')}, {json_bind('risk_json')},
                      :thesis, :why_now, {json_bind('industry_context_json')}, {json_bind('management_context_json')},
                      {json_bind('key_risks_json')}, {json_bind('falsifiers_json')}, {json_bind('triggers_json')}, {json_bind('evidence_refs_json')},
                      :data_quality_score, :freshness_score, :confidence_model_version, :status, {ts_bind('created_at')}, {ts_bind('updated_at')}
                    )
                    ON CONFLICT (run_id, user_id, region, symbol) DO UPDATE SET
                      action = EXCLUDED.action,
                      confidence = EXCLUDED.confidence,
                      position_size_pct = EXCLUDED.position_size_pct,
                      target_json = EXCLUDED.target_json,
                      risk_json = EXCLUDED.risk_json,
                      thesis = EXCLUDED.thesis,
                      why_now = EXCLUDED.why_now,
                      industry_context_json = EXCLUDED.industry_context_json,
                      management_context_json = EXCLUDED.management_context_json,
                      key_risks_json = EXCLUDED.key_risks_json,
                      falsifiers_json = EXCLUDED.falsifiers_json,
                      triggers_json = EXCLUDED.triggers_json,
                      evidence_refs_json = EXCLUDED.evidence_refs_json,
                      data_quality_score = EXCLUDED.data_quality_score,
                      freshness_score = EXCLUDED.freshness_score,
                      confidence_model_version = EXCLUDED.confidence_model_version,
                      status = EXCLUDED.status,
                      updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "recommendation_id": uuid.uuid4().hex,
                    "run_id": run_id,
                    "user_id": uid,
                    "region": reg,
                    "symbol": row["symbol"],
                    "action": row["action"],
                    "confidence": row["confidence"],
                    "position_size_pct": row["position_size_pct"],
                    "target_json": dumps_json(row["target_json"]),
                    "risk_json": dumps_json(row["risk_json"]),
                    "thesis": row["thesis"],
                    "why_now": row["why_now"],
                    "industry_context_json": dumps_json(row["industry_context_json"]),
                    "management_context_json": dumps_json(row["management_context_json"]),
                    "key_risks_json": dumps_json(row["key_risks_json"]),
                    "falsifiers_json": dumps_json(row["falsifiers_json"]),
                    "triggers_json": dumps_json(row["triggers_json"]),
                    "evidence_refs_json": dumps_json(row["evidence_refs_json"]),
                    "data_quality_score": row["data_quality_score"],
                    "freshness_score": row["freshness_score"],
                    "confidence_model_version": model_version,
                    "status": row["status"],
                    "created_at": now,
                    "updated_at": now,
                },
            )

    gate_out = None
    if run_gate:
        gate_out = run_recommendation_gate(
            run_id=run_id,
            user_id=uid,
            region=reg,
            min_evidence_refs=min_evidence_refs,
        )

    action_counts: dict[str, int] = {}
    for row in selected:
        a = _action_bucket(row.get("action"))
        action_counts[a] = int(action_counts.get(a) or 0) + 1

    return {
        "ok": True,
        "run_id": run_id,
        "user_id": uid,
        "region": reg,
        "policy": policy,
        "candidate_count": len(scored),
        "recommendation_count": len(selected),
        "recommendation_contract": {
            "min_evidence_refs": min_evidence_refs,
            "valid_candidates": sum(1 for row in scored if bool(row.get("contract_valid"))),
            "dropped_from_seed": sum(contract_drop_reasons.values()),
            "drop_reasons": contract_drop_reasons,
        },
        "action_mix": action_counts,
        "confidence_priors": action_priors,
        "confidence_model_version": model_version,
        "asof_ts": asof_dt.isoformat() if asof_dt else None,
        "gate": gate_out,
    }


def run_user_recommendations_history_backfill(
    *,
    region: str | None = None,
    user_ids: list[str] | None = None,
    days: int = 240,
    day_step: int = 2,
    candidate_limit: int = 120,
    recommendation_limit: int = 12,
    run_gate: bool = True,
    confidence_model_version: str | None = None,
) -> dict[str, Any]:
    require_table("user_investment_policy")
    require_table("shared_symbol_packets")
    require_table("user_recommendations")

    reg = normalize_region(region)
    days_n = max(30, min(int(days), 730))
    step_n = max(1, min(int(day_step), 14))
    model_version = str(confidence_model_version or CONFIDENCE_MODEL_VERSION).strip() or CONFIDENCE_MODEL_VERSION

    explicit_users = [normalize_user_id(u) for u in (user_ids or []) if str(u or "").strip()]
    with get_engine().connect() as conn:
        if explicit_users:
            binds = ", ".join(f":uid_{i}" for i in range(len(explicit_users)))
            params: dict[str, Any] = {"region": reg}
            for i, uid in enumerate(explicit_users):
                params[f"uid_{i}"] = uid
            rows = conn.execute(
                text(
                    f"""
                    SELECT DISTINCT user_id
                    FROM user_investment_policy
                    WHERE region=:region AND user_id IN ({binds})
                    ORDER BY user_id ASC
                    """
                ),
                params,
            ).mappings().all()
        else:
            rows = conn.execute(
                text(
                    """
                    SELECT DISTINCT user_id
                    FROM user_investment_policy
                    WHERE region=:region
                    ORDER BY user_id ASC
                    """
                ),
                {"region": reg},
            ).mappings().all()
        users = [normalize_user_id(r.get("user_id")) for r in rows if str(r.get("user_id") or "").strip()]
        packet_rows = conn.execute(
            text(
                """
                SELECT DISTINCT DATE(asof_ts) AS d
                FROM shared_symbol_packets
                WHERE region=:region
                ORDER BY d ASC
                """
            ),
            {"region": reg},
        ).mappings().all()

    packet_dates: list[date] = []
    for row in packet_rows:
        raw = row.get("d")
        if raw is None:
            continue
        if isinstance(raw, date):
            packet_dates.append(raw)
            continue
        dt = _parse_dt(raw)
        if dt is not None:
            packet_dates.append(dt.date())
            continue
        txt = str(raw).strip()
        if len(txt) >= 10:
            try:
                packet_dates.append(date.fromisoformat(txt[:10]))
            except Exception:
                continue
    if not users:
        return {"ok": False, "error": "no_users_for_backfill", "region": reg}
    if not packet_dates:
        return {"ok": False, "error": "no_shared_packets_for_backfill", "region": reg}

    packet_dates_sorted = sorted(packet_dates)
    earliest_packet_day = packet_dates_sorted[0]

    end_day = datetime.now(timezone.utc).date() - timedelta(days=2)
    requested_start_day = end_day - timedelta(days=days_n)
    # Guard against temporal leakage: never replay days earlier than first packet date.
    start_day = max(requested_start_day, earliest_packet_day)
    if start_day > end_day:
        return {
            "ok": False,
            "error": "no_replay_window_after_packet_history_guard",
            "region": reg,
            "requested_start_day": requested_start_day.isoformat(),
            "effective_start_day": start_day.isoformat(),
            "earliest_packet_day": earliest_packet_day.isoformat(),
        }

    replay_days: list[date] = []
    cursor = start_day
    while cursor <= end_day:
        replay_days.append(cursor)
        cursor += timedelta(days=step_n)
    if replay_days and replay_days[-1] != end_day:
        replay_days.append(end_day)
    skipped_days_before_packet_history = max(0, (start_day - requested_start_day).days)

    def _resolve_packet_day(d: date) -> date:
        candidate = None
        for pd in packet_dates_sorted:
            if pd <= d:
                candidate = pd
            else:
                break
        return candidate or earliest_packet_day

    runs_created = 0
    recs_created = 0
    failures: list[dict[str, Any]] = []
    for d in replay_days:
        packet_day = _resolve_packet_day(d)
        asof_dt = datetime(packet_day.year, packet_day.month, packet_day.day, 20, 0, tzinfo=timezone.utc)
        created_dt = datetime(d.year, d.month, d.day, 15, 30, tzinfo=timezone.utc)
        for uid in users:
            run_id = f"replay_{uid[:24]}_{d.strftime('%Y%m%d')}"
            try:
                out = run_user_analyst(
                    user_id=uid,
                    region=reg,
                    candidate_limit=candidate_limit,
                    recommendation_limit=recommendation_limit,
                    run_gate=run_gate,
                    asof_ts=asof_dt,
                    created_at_override=created_dt,
                    run_id_override=run_id,
                    confidence_model_version=model_version,
                )
            except Exception as exc:  # noqa: BLE001
                failures.append(
                    {
                        "user_id": uid,
                        "day": d.isoformat(),
                        "error": str(exc)[:240] or "run_user_analyst_exception",
                    }
                )
                continue
            if not bool(out.get("ok")):
                failures.append(
                    {
                        "user_id": uid,
                        "day": d.isoformat(),
                        "error": out.get("error") or "unknown_error",
                    }
                )
                continue
            runs_created += 1
            recs_created += int(out.get("recommendation_count") or 0)

    return {
        "ok": len(failures) == 0,
        "region": reg,
        "users": len(users),
        "replay_days": len(replay_days),
        "requested_start_day": requested_start_day.isoformat(),
        "effective_start_day": start_day.isoformat(),
        "earliest_packet_day": earliest_packet_day.isoformat(),
        "skipped_days_before_packet_history": int(skipped_days_before_packet_history),
        "runs_created": runs_created,
        "recommendations_created": recs_created,
        "confidence_model_version": model_version,
        "failures": failures[:50],
    }


def get_latest_user_analyst_meta(*, user_id: str | None, region: str | None = None) -> dict[str, Any] | None:
    require_table("user_recommendations")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)

    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT run_id, user_id, region,
                       MAX(created_at) AS created_at,
                       COUNT(*) AS recommendation_count,
                       AVG(confidence) AS avg_confidence,
                       AVG(freshness_score) AS avg_freshness
                FROM user_recommendations
                WHERE user_id=:user_id AND region=:region
                GROUP BY run_id, user_id, region
                ORDER BY MAX(created_at) DESC
                LIMIT 1
                """
            ),
            {"user_id": uid, "region": reg},
        ).mappings().first()
    return dict(row) if row else None


def get_latest_user_recommendations(
    *,
    user_id: str | None,
    region: str | None = None,
    limit: int = 20,
    status: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    require_table("user_recommendations")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    lim = max(1, min(int(limit), 100))

    where = ["user_id=:user_id", "region=:region"]
    params: dict[str, Any] = {"user_id": uid, "region": reg, "lim": lim}
    if status:
        where.append("status=:status")
        params["status"] = str(status)

    requested_run_id = str(run_id or "").strip()
    _where = " AND ".join(where)
    # Prefer the latest analyst run (why_now IS NOT NULL) over short-book-only runs.
    analyst_run_sql = f"SELECT run_id FROM user_recommendations WHERE {_where} AND why_now IS NOT NULL ORDER BY created_at DESC LIMIT 1"
    fallback_run_sql = f"SELECT run_id FROM user_recommendations WHERE {_where} ORDER BY created_at DESC LIMIT 1"
    with get_engine().connect() as conn:
        resolved_run_id = requested_run_id
        if not resolved_run_id:
            latest = conn.execute(text(analyst_run_sql), params).mappings().first()
            if not latest:
                latest = conn.execute(text(fallback_run_sql), params).mappings().first()
            if latest:
                resolved_run_id = str(latest.get("run_id") or "")
        if not resolved_run_id:
            return {"count": 0, "run_id": None, "results": [], "user_id": uid, "region": reg}

        rows = conn.execute(
            text(
                """
                SELECT *
                FROM user_recommendations
                WHERE user_id=:user_id AND region=:region AND run_id=:run_id
                ORDER BY confidence DESC NULLS LAST, symbol ASC
                LIMIT :lim
                """
            ),
            {"user_id": uid, "region": reg, "run_id": resolved_run_id, "lim": lim},
        ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        rec = dict(r)
        for key, default in (
            ("target_json", {}),
            ("risk_json", {}),
            ("industry_context_json", {}),
            ("management_context_json", {}),
            ("key_risks_json", []),
            ("falsifiers_json", []),
            ("triggers_json", []),
            ("evidence_refs_json", []),
        ):
            rec[key] = loads_json(rec.get(key), default=default)
        out.append(rec)

    return {
        "count": len(out),
        "run_id": resolved_run_id,
        "requested_run_id": requested_run_id or None,
        "results": out,
        "user_id": uid,
        "region": reg,
    }


def get_latest_user_candidates(
    *,
    user_id: str | None,
    region: str | None = None,
    run_id: str | None = None,
    limit: int = 60,
) -> dict[str, Any]:
    require_table("user_candidate_sets")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    lim = max(1, min(int(limit), 200))
    req_run = str(run_id or "").strip()

    with get_engine().connect() as conn:
        resolved_run_id = req_run
        if not resolved_run_id:
            latest = conn.execute(
                text(
                    """
                    SELECT run_id
                    FROM user_candidate_sets
                    WHERE user_id=:user_id AND region=:region
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"user_id": uid, "region": reg},
            ).mappings().first()
            if not latest:
                return {"count": 0, "run_id": None, "results": [], "user_id": uid, "region": reg}
            resolved_run_id = str(latest.get("run_id") or "")

        rows = conn.execute(
            text(
                """
                SELECT *
                FROM user_candidate_sets
                WHERE user_id=:user_id AND region=:region AND run_id=:run_id
                ORDER BY fit_score DESC NULLS LAST, symbol ASC
                LIMIT :lim
                """
            ),
            {"user_id": uid, "region": reg, "run_id": resolved_run_id, "lim": lim},
        ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        rec = dict(r)
        rec["fit_reasons_json"] = loads_json(rec.get("fit_reasons_json"), default=[])
        rec["excluded_reasons_json"] = loads_json(rec.get("excluded_reasons_json"), default=[])
        out.append(rec)
    return {
        "count": len(out),
        "run_id": resolved_run_id,
        "results": out,
        "user_id": uid,
        "region": reg,
    }
