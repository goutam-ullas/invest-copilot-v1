"""Sealed forecast ledger for driver reads.

The older driver_read_ledger records one public claim: what today's price needs
from a driver, scored against the next print. This module records the broader
measurement surface behind a read: trend forecasts, consensus benchmarks, and
price-requirement claims with source/evidence/audit context. Rows are append-
only and idempotent per symbol/day/version/driver/source/horizon.
"""
from __future__ import annotations

import hashlib
import json
import logging
import statistics as st
from collections import Counter
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy import text

from .read_ledger import TOLERANCE, _next_print

log = logging.getLogger(__name__)

DEFAULT_QUALITY_BASELINE_SYMBOLS = ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMZN", "AVGO", "UBER"]
CALIBRATION_MAX_ABS_BIAS = {"pct": 5.0, "ratio": 1.0}


def _num(v: Any) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        return f if f == f and f not in (float("inf"), float("-inf")) else None
    except (TypeError, ValueError):
        return None


def calibration_is_plausible(calibration: dict[str, Any] | None, unit: str | None) -> bool:
    """Reject rate calibration produced by stale or mismatched unit history."""
    normalized = str(unit or "").lower()
    limit = CALIBRATION_MAX_ABS_BIAS.get(normalized)
    bias = _num((calibration or {}).get("bias"))
    mae = _num((calibration or {}).get("mae"))
    if limit is None or bias is None or mae is None:
        return False
    return abs(bias) <= limit and abs(mae) <= limit


def _json_expr(conn, name: str) -> str:
    return f":{name}" if conn.engine.dialect.name == "sqlite" else f"CAST(:{name} AS JSONB)"


def _dump(value: Any) -> str:
    return json.dumps(value if value is not None else None, sort_keys=True, default=str)


def _load(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


def _digest(payload: dict[str, Any]) -> str:
    material = {
        k: payload.get(k)
        for k in (
            "symbol",
            "region",
            "issued_on",
            "surface",
            "structure_version",
            "driver_id",
            "forecast_type",
            "source",
            "horizon_idx",
            "value",
            "unit",
            "resolve_after_period",
        )
    }
    if material.get("value") is not None:
        material["value"] = round(float(material["value"]), 8)
    return hashlib.sha256(_dump(material).encode()).hexdigest()


def _driver_audit(audit: dict[str, Any] | None, driver_id: str) -> dict[str, Any]:
    if not isinstance(audit, dict):
        return {}
    flags = [
        {k: f.get(k) for k in ("code", "severity", "text") if f.get(k) is not None}
        for f in (audit.get("flags") or [])
        if isinstance(f, dict) and (f.get("driver_id") in (None, driver_id))
    ]
    gate = audit.get("gate") or {}
    blockers = [
        {k: b.get(k) for k in ("code", "text", "root_cause", "repair") if b.get(k) is not None}
        for b in (gate.get("blockers") or [])
        if isinstance(b, dict) and (b.get("driver_id") in (None, driver_id))
    ]
    warnings = [
        {k: w.get(k) for k in ("code", "text", "root_cause", "repair") if w.get(k) is not None}
        for w in (gate.get("warnings") or [])
        if isinstance(w, dict) and (w.get("driver_id") in (None, driver_id))
    ]
    polish = audit.get("polish") or ((audit.get("checks") or {}).get("polish") or {})
    return {
        "gate": gate.get("status"),
        "polish": polish.get("grade"),
        "flags": flags[:8],
        "blockers": blockers[:4],
        "warnings": warnings[:6],
    }


def _evidence_summary(evidence: dict[str, Any] | None, row: dict[str, Any]) -> dict[str, Any]:
    ev = evidence if isinstance(evidence, dict) else {}
    row_ev = row.get("evidence_implied") if isinstance(row, dict) else {}
    if not isinstance(row_ev, dict):
        row_ev = {}
    claims = ev.get("claims") or []
    claim_refs = []
    for c in claims[:10]:
        if not isinstance(c, dict):
            continue
        claim_refs.append({
            k: c.get(k)
            for k in ("claim_id", "source", "tier", "polarity")
            if c.get(k) is not None
        })
    return {
        "lean": ev.get("lean") or row_ev.get("lean"),
        "basis": ev.get("basis") or row_ev.get("basis"),
        "for": ev.get("for") or row_ev.get("for"),
        "against": ev.get("against") or row_ev.get("against"),
        "unclear": ev.get("unclear"),
        "n": len(claims) if claims else row_ev.get("n"),
        "claims": claim_refs,
    }


def _sensitivity_share(read: dict[str, Any], driver_id: str) -> float | None:
    spans = [
        (str(s.get("driver_id")), _num(s.get("span_pct")) or 0.0)
        for s in (read.get("sensitivities") or [])
        if isinstance(s, dict) and s.get("driver_id")
    ]
    total = sum(v for _, v in spans if v > 0)
    if total <= 0:
        return None
    for did, span in spans:
        if did == driver_id:
            return round(max(0.0, span) / total, 6)
    return 0.0


def _status_for_source(source: str, audit: dict[str, Any] | None) -> str:
    if source == "consensus":
        return "benchmark"
    gate = (audit or {}).get("gate") or {}
    return "blocked" if gate.get("status") == "blocked" else "pending"


def _rows_from_read(
    read: dict[str, Any],
    region: str,
    *,
    issued_on: str,
    issued_at: str,
    surface: str,
) -> Iterable[dict[str, Any]]:
    sym = str(read.get("symbol") or "").upper()
    version = ((read.get("structure") or {}).get("version"))
    evidence = read.get("evidence") or {}
    audit = read.get("audit") or {}
    drivers = read.get("drivers") or {}
    for did, row in drivers.items():
        if not isinstance(row, dict) or str(did).startswith("__"):
            continue
        reported = row.get("reported") or {}
        resolve_after_period = str(reported.get("period_end"))[:10] if reported.get("period_end") else None
        comparator = {
            "reported": _num(reported.get("value")),
            "reported_period": resolve_after_period,
            "sensitivity_share": _sensitivity_share(read, str(did)),
            "price_needs": _num((row.get("price_implied") or {}).get("value")),
            "trend_y1": _num(((row.get("trend") or {}).get("path") or [None])[0]),
        }
        base = {
            "symbol": sym,
            "region": region,
            "issued_on": issued_on,
            "issued_at": issued_at,
            "surface": surface,
            "structure_version": version,
            "driver_id": str(did),
            "driver_label": row.get("label") or str(did),
            "unit": row.get("unit"),
            "metric_kind": row.get("kind"),
            "resolve_after_period": resolve_after_period,
            "comparator_json": comparator,
            "evidence_json": _evidence_summary(evidence.get(did), row),
            "audit_json": _driver_audit(audit, str(did)),
        }
        for source, forecast_type, status in (
            ("trend", "driver_trend_forecast", _status_for_source("trend", audit)),
            ("consensus", "consensus_benchmark", "benchmark"),
        ):
            block = row.get(source) or {}
            for idx, value in enumerate(block.get("path") or [], start=1):
                val = _num(value)
                if val is None:
                    continue
                payload = {
                    **base,
                    "forecast_type": forecast_type,
                    "source": source,
                    "horizon_idx": idx,
                    "horizon_label": f"year_{idx}",
                    "value": val,
                    "basis_json": {k: v for k, v in block.items() if k != "path"},
                    "resolution_rule": (
                        "resolve against the next admitted driver print after the read's latest observed period"
                        if idx == 1 else "resolve when a same-horizon driver actual is available"
                    ),
                    "status": status,
                }
                payload["digest"] = _digest(payload)
                yield payload
        pi = row.get("price_implied") or {}
        val = _num(pi.get("value"))
        if val is not None:
            payload = {
                **base,
                "forecast_type": "price_requirement",
                "source": "price_implied",
                "horizon_idx": 1,
                "horizon_label": "next_print_requirement",
                "value": val,
                "basis_json": {k: v for k, v in pi.items() if k != "value"},
                "resolution_rule": "next admitted driver print lands above, below, or at the rate today's price required",
                "status": _status_for_source("price_implied", audit),
            }
            payload["digest"] = _digest(payload)
            yield payload


def record_read_forecasts(
    conn,
    read: dict[str, Any],
    region: str = "us",
    *,
    surface: str = "driver_consultation",
    issued_on: str | None = None,
) -> int:
    """Seal forecast rows for a read. Never mutates existing claim columns."""
    if not isinstance(read, dict) or not read.get("ok"):
        return 0
    day = issued_on or date.today().isoformat()
    ts = datetime.now(timezone.utc).isoformat()
    rows = list(_rows_from_read(read, region, issued_on=day, issued_at=ts, surface=surface))
    if not rows:
        return 0
    js = {name: _json_expr(conn, name) for name in ("cmp", "basis", "evidence", "audit")}
    if conn.engine.dialect.name == "sqlite":
        sql = f"""
            INSERT OR IGNORE INTO analysis_forecast_ledger (
              symbol, region, issued_on, issued_at, surface, structure_version, driver_id, driver_label,
              forecast_type, source, horizon_idx, horizon_label, value, lower_value, upper_value, confidence,
              unit, metric_kind, comparator_json, basis_json, evidence_json, audit_json, resolution_rule,
              resolve_after_period, status, digest
            ) VALUES (
              :symbol, :region, :issued_on, :issued_at, :surface, :structure_version, :driver_id, :driver_label,
              :forecast_type, :source, :horizon_idx, :horizon_label, :value, :lower_value, :upper_value, :confidence,
              :unit, :metric_kind, {js['cmp']}, {js['basis']}, {js['evidence']}, {js['audit']}, :resolution_rule,
              :resolve_after_period, :status, :digest
            )
        """
    else:
        sql = f"""
            INSERT INTO analysis_forecast_ledger (
              symbol, region, issued_on, issued_at, surface, structure_version, driver_id, driver_label,
              forecast_type, source, horizon_idx, horizon_label, value, lower_value, upper_value, confidence,
              unit, metric_kind, comparator_json, basis_json, evidence_json, audit_json, resolution_rule,
              resolve_after_period, status, digest
            ) VALUES (
              :symbol, :region, :issued_on, :issued_at, :surface, :structure_version, :driver_id, :driver_label,
              :forecast_type, :source, :horizon_idx, :horizon_label, :value, :lower_value, :upper_value, :confidence,
              :unit, :metric_kind, {js['cmp']}, {js['basis']}, {js['evidence']}, {js['audit']}, :resolution_rule,
              :resolve_after_period, :status, :digest
            )
            ON CONFLICT (symbol, region, issued_on, structure_version, driver_id, forecast_type, source, horizon_idx)
            DO NOTHING
        """
    n = 0
    for row in rows:
        params = {
            **row,
            "structure_version": int(row["structure_version"]) if row.get("structure_version") is not None else None,
            "lower_value": row.get("lower_value"),
            "upper_value": row.get("upper_value"),
            "confidence": row.get("confidence"),
            "cmp": _dump(row.get("comparator_json")),
            "basis": _dump(row.get("basis_json")),
            "evidence": _dump(row.get("evidence_json")),
            "audit": _dump(row.get("audit_json")),
        }
        try:
            with conn.begin_nested():
                res = conn.execute(text(sql), params)
            n += int(getattr(res, "rowcount", 0) or 0)
        except Exception as e:
            log.warning("analysis forecast ledger row failed %s/%s: %s", row.get("symbol"), row.get("driver_id"), e)
            try:
                conn.rollback()
            except Exception:
                pass
    if n:
        conn.commit()
    return n


def score_symbol_forecasts(conn, symbol: str, region: str = "us") -> int:
    """Resolve pending one-period driver forecasts once a newer driver print exists."""
    from . import values as V

    sym = symbol.upper()
    try:
        rows = conn.execute(text("""
            SELECT id, driver_id, forecast_type, value, resolve_after_period
            FROM analysis_forecast_ledger
            WHERE symbol = :s AND region = :r AND status = 'pending' AND horizon_idx = 1
              AND forecast_type IN ('driver_trend_forecast', 'price_requirement')
        """), {"s": sym, "r": region}).fetchall()
    except Exception:
        conn.rollback()
        return 0
    if not rows:
        return 0
    obs = V.observations(sym, conn, region)
    n = 0
    for rid, did, forecast_type, value, period in rows:
        nxt = _next_print(obs.get(str(did)) or [], str(period)[:10] if period else None)
        actual = _num((nxt or {}).get("value"))
        pred = _num(value)
        if nxt is None or actual is None or pred is None:
            continue
        err = actual - pred
        outcome = "above" if err > TOLERANCE else "below" if err < -TOLERANCE else "at"
        direction_score = None
        if str(forecast_type) == "driver_trend_forecast":
            direction_score = 1.0 if outcome == "at" else 0.0
        try:
            with conn.begin_nested():
                conn.execute(text("""
                    UPDATE analysis_forecast_ledger
                    SET status = 'resolved', outcome = :o, actual_value = :a, actual_period = :p,
                        actual_source = :src, error_value = :e, abs_error = :ae,
                        direction_score = :ds, resolved_at = :ts
                    WHERE id = :id AND status = 'pending'
                """), {
                    "o": outcome,
                    "a": actual,
                    "p": str(nxt.get("period_end"))[:10],
                    "src": nxt.get("source"),
                    "e": round(err, 8),
                    "ae": round(abs(err), 8),
                    "ds": direction_score,
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "id": rid,
                })
            n += 1
        except Exception as e:
            log.warning("score analysis forecast %s/%s: %s", sym, did, e)
            conn.rollback()
    if n:
        conn.commit()
    return n


def score_pending_forecasts(
    conn=None,
    *,
    region: str = "us",
    symbols: list[str] | None = None,
    limit_symbols: int | None = None,
) -> dict[str, Any]:
    """Resolve all currently checkable one-period forecasts.

    The consultation path scores the symbol it just touched. This sweep closes
    the operational gap: when new KPI observations arrive overnight, old
    forecasts mature even if nobody opens the symbol page that day.
    """
    owns = conn is None
    if owns:
        from app.db import get_engine
        conn = get_engine().connect()
    try:
        if symbols is None:
            rows = conn.execute(text("""
                SELECT DISTINCT symbol
                FROM analysis_forecast_ledger
                WHERE region = :r AND status = 'pending' AND horizon_idx = 1
                  AND forecast_type IN ('driver_trend_forecast', 'price_requirement')
                ORDER BY symbol
            """), {"r": region}).fetchall()
            selected = [str(r[0]).upper() for r in rows if r[0]]
        else:
            selected = sorted({str(s or "").strip().upper() for s in symbols if str(s or "").strip()})
        if limit_symbols is not None and limit_symbols > 0:
            selected = selected[: int(limit_symbols)]
        by_symbol: dict[str, int] = {}
        total = 0
        for sym in selected:
            n = score_symbol_forecasts(conn, sym, region)
            if n:
                by_symbol[sym] = n
                total += n
        return {
            "ok": True,
            "region": region,
            "symbols_checked": len(selected),
            "resolved": total,
            "by_symbol": by_symbol,
            "ledger": ledger_counts(conn, region),
        }
    except Exception as e:
        log.warning("score pending analysis forecasts failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
        return {"ok": False, "error": str(e)[:200]}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _round(v: Any, places: int = 4) -> float | None:
    n = _num(v)
    return round(n, places) if n is not None else None


def _rate(num: int, den: int) -> float | None:
    return round(float(num) / float(den), 4) if den else None


def accuracy_report(conn, *, region: str = "us", min_sample: int = 5, driver_limit: int = 12) -> dict[str, Any]:
    """Summarize resolved driver-read forecasts for calibration review."""
    try:
        headline_rows = conn.execute(text("""
            SELECT forecast_type, source, COUNT(*) AS n,
                   AVG(abs_error) AS mae,
                   AVG(error_value) AS bias,
                   SUM(CASE WHEN outcome = 'above' THEN 1 ELSE 0 END) AS n_above,
                   SUM(CASE WHEN outcome = 'below' THEN 1 ELSE 0 END) AS n_below,
                   SUM(CASE WHEN outcome = 'at' THEN 1 ELSE 0 END) AS n_at
            FROM analysis_forecast_ledger
            WHERE region = :r AND status = 'resolved'
            GROUP BY forecast_type, source
            ORDER BY forecast_type, source
        """), {"r": region}).fetchall()
        by_forecast: list[dict[str, Any]] = []
        resolved_total = 0
        for ftype, source, n, mae, bias, above, below, at in headline_rows:
            count = int(n or 0)
            resolved_total += count
            by_forecast.append({
                "forecast_type": ftype,
                "source": source,
                "n": count,
                "sufficient_sample": count >= min_sample,
                "mae": _round(mae),
                "bias": _round(bias),
                "above_rate": _rate(int(above or 0), count),
                "below_rate": _rate(int(below or 0), count),
                "at_rate": _rate(int(at or 0), count),
            })

        driver_rows = conn.execute(text("""
            SELECT driver_id, MAX(driver_label) AS label, forecast_type, source,
                   COUNT(*) AS n, AVG(abs_error) AS mae, AVG(error_value) AS bias,
                   SUM(CASE WHEN outcome = 'above' THEN 1 ELSE 0 END) AS n_above,
                   SUM(CASE WHEN outcome = 'below' THEN 1 ELSE 0 END) AS n_below
            FROM analysis_forecast_ledger
            WHERE region = :r AND status = 'resolved'
            GROUP BY driver_id, forecast_type, source
            HAVING COUNT(*) >= :min_sample
            ORDER BY AVG(abs_error) DESC, COUNT(*) DESC
            LIMIT :lim
        """), {"r": region, "min_sample": int(min_sample), "lim": int(driver_limit)}).fetchall()
        drivers = [{
            "driver_id": did,
            "label": label or did,
            "forecast_type": ftype,
            "source": source,
            "n": int(n or 0),
            "mae": _round(mae),
            "bias": _round(bias),
            "above_rate": _rate(int(above or 0), int(n or 0)),
            "below_rate": _rate(int(below or 0), int(n or 0)),
        } for did, label, ftype, source, n, mae, bias, above, below in driver_rows]

        return {
            "ok": True,
            "region": region,
            "min_sample": int(min_sample),
            "resolved": resolved_total,
            "by_forecast": by_forecast,
            "largest_driver_errors": drivers,
        }
    except Exception as e:
        log.warning("analysis forecast accuracy report failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
        return {"ok": False, "error": str(e)[:200]}


def trend_calibration_for_driver(
    conn,
    symbol: str,
    region: str,
    driver_id: str,
    *,
    min_sample: int = 5,
    unit: str | None = None,
) -> dict[str, Any] | None:
    """Resolved trend-forecast performance for one driver.

    Same-symbol history is the strongest evidence. If that is still too thin,
    fall back to the same driver id across symbols. Rows are already resolved,
    so this is a point-in-time calibration signal, not a look-ahead estimate.
    """
    normalized_unit = str(unit or "").lower() or None
    base_sql = """
        SELECT COUNT(*) AS n,
               AVG(error_value) AS bias,
               AVG(abs_error) AS mae,
               SUM(CASE WHEN outcome = 'above' THEN 1 ELSE 0 END) AS n_above,
               SUM(CASE WHEN outcome = 'below' THEN 1 ELSE 0 END) AS n_below,
               MIN(resolved_at) AS first_resolved_at,
               MAX(resolved_at) AS last_resolved_at
        FROM analysis_forecast_ledger
        WHERE region = :r
          AND status = 'resolved'
          AND forecast_type = 'driver_trend_forecast'
          AND source = 'trend'
          AND driver_id = :d
          AND error_value IS NOT NULL
          AND abs_error IS NOT NULL
    """
    if normalized_unit:
        base_sql += " AND LOWER(COALESCE(unit, '')) = :u"
    common_params = {"r": region, "d": driver_id}
    if normalized_unit:
        common_params["u"] = normalized_unit
    scopes = [
        (
            "symbol_driver",
            base_sql + " AND symbol = :s AND surface <> 'driver_history_replay'",
            {**common_params, "s": str(symbol or "").upper()},
        ),
        ("driver_global", base_sql + " AND surface <> 'driver_history_replay'", common_params),
        (
            "symbol_driver_replay",
            base_sql + " AND symbol = :s AND surface = 'driver_history_replay'",
            {**common_params, "s": str(symbol or "").upper()},
        ),
        ("driver_global_replay", base_sql + " AND surface = 'driver_history_replay'", common_params),
    ]
    for scope, sql, params in scopes:
        try:
            row = conn.execute(text(sql), params).fetchone()
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            log.debug("trend calibration query failed for %s/%s: %s", symbol, driver_id, e)
            return None
        if not row:
            continue
        n, bias, mae, above, below, first_resolved, last_resolved = row
        count = int(n or 0)
        if count < int(min_sample):
            continue
        calibration = {
            "driver_id": driver_id,
            "scope": scope,
            "n": count,
            "bias": round(float(bias or 0.0), 4),
            "mae": round(float(mae or 0.0), 4),
            "above_rate": round(float(above or 0) / count, 4) if count else None,
            "below_rate": round(float(below or 0) / count, 4) if count else None,
            "first_resolved_at": str(first_resolved) if first_resolved else None,
            "last_resolved_at": str(last_resolved) if last_resolved else None,
        }
        if normalized_unit and not calibration_is_plausible(calibration, normalized_unit):
            continue
        return calibration
    return None


def _date_key(value: Any) -> str | None:
    if not value:
        return None
    try:
        return str(value)[:10]
    except Exception:
        return None


def _within_date_window(value: str | None, start: str | None, end: str | None) -> bool:
    if not value:
        return False
    if start and value < start[:10]:
        return False
    if end and value > end[:10]:
        return False
    return True


def _median(values: list[float]) -> float | None:
    clean = [float(v) for v in values if _num(v) is not None]
    return float(st.median(clean)) if clean else None


def _clamp_replay_value(value: float, *, unit: str | None, driver_id: str) -> float:
    label = driver_id.lower()
    if unit == "ratio" or any(w in label for w in ("margin", "rate", "take_rate", "tax")):
        return max(0.0, min(1.0, value))
    if unit == "pct":
        return max(-0.95, min(3.0, value))
    return value


def _replay_forecast(prior: list[dict[str, Any]], *, unit: str | None, driver_id: str) -> float | None:
    if not prior:
        return None
    vals = [_num(p.get("value")) for p in prior]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    last = float(vals[-1])
    deltas = [float(b) - float(a) for a, b in zip(vals, vals[1:])]
    delta = _median(deltas[-3:]) if len(deltas) >= 2 else 0.0
    return round(_clamp_replay_value(last + float(delta or 0.0), unit=unit, driver_id=driver_id), 8)


def _driver_history_series(
    conn,
    *,
    region: str,
    symbols: list[str] | None = None,
) -> dict[tuple[str, str, str], list[dict[str, Any]]]:
    """Aggregate KPI observations into one admitted value per period.

    Multiple providers can carry the same driver/period. The replay harness
    keeps their provenance and uses the median value as the actual so provider
    disagreement remains visible without letting one duplicate source dominate.
    """
    try:
        rows = conn.execute(text("""
            SELECT symbol, driver_id, period_end, cadence, value, unit, source, source_ref
            FROM driver_kpi_observations
            WHERE region = :r
            ORDER BY symbol, driver_id, cadence, period_end, source
        """), {"r": region}).fetchall()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("driver history replay query failed: %s", e)
        return {}
    allowed = {str(s or "").upper() for s in (symbols or []) if str(s or "").strip()}
    buckets: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for sym, did, pe, cadence, value, unit, source, source_ref in rows:
        sym_u = str(sym or "").upper()
        if allowed and sym_u not in allowed:
            continue
        pe_s = _date_key(pe)
        val = _num(value)
        if not sym_u or not did or not pe_s or val is None:
            continue
        key = (sym_u, str(did), str(cadence or "quarterly"), pe_s)
        b = buckets.setdefault(key, {
            "symbol": sym_u,
            "driver_id": str(did),
            "cadence": str(cadence or "quarterly"),
            "period_end": pe_s,
            "values": [],
            "unit": unit,
            "sources": set(),
            "source_refs": set(),
        })
        b["values"].append(float(val))
        if unit and not b.get("unit"):
            b["unit"] = unit
        if source:
            b["sources"].add(str(source))
        if source_ref:
            b["source_refs"].add(str(source_ref))
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for (_sym, _did, _cad, _pe), b in buckets.items():
        val = _median(b["values"])
        if val is None:
            continue
        grouped.setdefault((b["symbol"], b["driver_id"], b["cadence"]), []).append({
            "symbol": b["symbol"],
            "driver_id": b["driver_id"],
            "cadence": b["cadence"],
            "period_end": b["period_end"],
            "value": round(float(val), 8),
            "unit": b.get("unit"),
            "sources": sorted(b.get("sources") or []),
            "source_refs": sorted(b.get("source_refs") or [])[:6],
            "provider_value_count": len(b.get("values") or []),
        })
    for series in grouped.values():
        series.sort(key=lambda r: str(r.get("period_end") or ""))
    return grouped


def _replay_rows(
    conn,
    *,
    region: str = "us",
    symbols: list[str] | None = None,
    min_prior: int = 4,
    from_date: str | None = None,
    to_date: str | None = None,
    max_rows: int | None = None,
) -> list[dict[str, Any]]:
    grouped = _driver_history_series(conn, region=region, symbols=symbols)
    rows: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc).isoformat()
    for (_sym, _did, _cad), series in sorted(grouped.items()):
        if len(series) <= int(min_prior):
            continue
        for idx in range(int(min_prior) - 1, len(series) - 1):
            prior = series[: idx + 1]
            last = prior[-1]
            actual = series[idx + 1]
            actual_period = _date_key(actual.get("period_end"))
            if not _within_date_window(actual_period, from_date, to_date):
                continue
            pred = _replay_forecast(prior, unit=last.get("unit"), driver_id=str(last.get("driver_id") or ""))
            actual_value = _num(actual.get("value"))
            if pred is None or actual_value is None:
                continue
            err = round(float(actual_value) - float(pred), 8)
            outcome = "above" if err > TOLERANCE else "below" if err < -TOLERANCE else "at"
            payload = {
                "symbol": str(last["symbol"]).upper(),
                "region": region,
                "issued_on": str(last["period_end"])[:10],
                "issued_at": now,
                "surface": "driver_history_replay",
                "structure_version": None,
                "driver_id": str(last["driver_id"]),
                "driver_label": str(last["driver_id"]).replace("_", " ").title(),
                "forecast_type": "driver_trend_forecast",
                "source": "trend",
                "horizon_idx": 1,
                "horizon_label": "next_print_replay",
                "value": pred,
                "lower_value": None,
                "upper_value": None,
                "confidence": None,
                "unit": last.get("unit"),
                "metric_kind": None,
                "comparator_json": {
                    "replay": True,
                    "cadence": last.get("cadence"),
                    "prior_period": last.get("period_end"),
                    "actual_period": actual_period,
                    "prior_value": last.get("value"),
                    "actual_value": actual_value,
                    "prior_sources": last.get("sources") or [],
                    "actual_sources": actual.get("sources") or [],
                },
                "basis_json": {
                    "method": "rolling_driver_history_replay",
                    "min_prior": int(min_prior),
                    "prior_periods": [p.get("period_end") for p in prior[-6:]],
                    "training_observations": len(prior),
                    "description": "Forecast next KPI print from prior driver history only; used for calibration/backtest power, not as a user-visible read.",
                },
                "evidence_json": {},
                "audit_json": {"gate": "replay", "polish": "not_user_facing"},
                "resolution_rule": "historical replay: compare the prior-only forecast to the next admitted KPI print",
                "resolve_after_period": str(last["period_end"])[:10],
                "status": "resolved",
                "outcome": outcome,
                "actual_value": round(float(actual_value), 8),
                "actual_period": actual_period,
                "actual_source": ",".join(actual.get("sources") or [])[:200],
                "error_value": err,
                "abs_error": round(abs(err), 8),
                "direction_score": 1.0 if outcome == "at" else 0.0,
                "resolved_at": now,
            }
            payload["digest"] = _digest(payload)
            rows.append(payload)
            if max_rows is not None and max_rows > 0 and len(rows) >= int(max_rows):
                return rows
    return rows


def _insert_replay_rows(conn, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    js = {name: _json_expr(conn, name) for name in ("cmp", "basis", "evidence", "audit")}
    if conn.engine.dialect.name == "sqlite":
        sql = f"""
            INSERT OR IGNORE INTO analysis_forecast_ledger (
              symbol, region, issued_on, issued_at, surface, structure_version, driver_id, driver_label,
              forecast_type, source, horizon_idx, horizon_label, value, lower_value, upper_value, confidence,
              unit, metric_kind, comparator_json, basis_json, evidence_json, audit_json, resolution_rule,
              resolve_after_period, status, outcome, actual_value, actual_period, actual_source,
              error_value, abs_error, direction_score, resolved_at, digest
            ) VALUES (
              :symbol, :region, :issued_on, :issued_at, :surface, :structure_version, :driver_id, :driver_label,
              :forecast_type, :source, :horizon_idx, :horizon_label, :value, :lower_value, :upper_value, :confidence,
              :unit, :metric_kind, {js['cmp']}, {js['basis']}, {js['evidence']}, {js['audit']}, :resolution_rule,
              :resolve_after_period, :status, :outcome, :actual_value, :actual_period, :actual_source,
              :error_value, :abs_error, :direction_score, :resolved_at, :digest
            )
        """
    else:
        sql = f"""
            INSERT INTO analysis_forecast_ledger (
              symbol, region, issued_on, issued_at, surface, structure_version, driver_id, driver_label,
              forecast_type, source, horizon_idx, horizon_label, value, lower_value, upper_value, confidence,
              unit, metric_kind, comparator_json, basis_json, evidence_json, audit_json, resolution_rule,
              resolve_after_period, status, outcome, actual_value, actual_period, actual_source,
              error_value, abs_error, direction_score, resolved_at, digest
            ) VALUES (
              :symbol, :region, :issued_on, :issued_at, :surface, :structure_version, :driver_id, :driver_label,
              :forecast_type, :source, :horizon_idx, :horizon_label, :value, :lower_value, :upper_value, :confidence,
              :unit, :metric_kind, {js['cmp']}, {js['basis']}, {js['evidence']}, {js['audit']}, :resolution_rule,
              :resolve_after_period, :status, :outcome, :actual_value, :actual_period, :actual_source,
              :error_value, :abs_error, :direction_score, :resolved_at, :digest
            )
            ON CONFLICT (digest) DO NOTHING
        """
    inserted = 0
    for row in rows:
        params = {
            **row,
            "cmp": _dump(row.get("comparator_json")),
            "basis": _dump(row.get("basis_json")),
            "evidence": _dump(row.get("evidence_json")),
            "audit": _dump(row.get("audit_json")),
        }
        try:
            with conn.begin_nested():
                res = conn.execute(text(sql), params)
            inserted += int(getattr(res, "rowcount", 0) or 0)
        except Exception as e:
            log.warning("analysis replay row failed %s/%s/%s: %s", row.get("symbol"), row.get("driver_id"), row.get("issued_on"), e)
            try:
                conn.rollback()
            except Exception:
                pass
    if inserted:
        conn.commit()
    return inserted


def run_historical_replay(
    conn,
    *,
    region: str = "us",
    symbols: list[str] | None = None,
    min_prior: int = 4,
    from_date: str | None = None,
    to_date: str | None = None,
    max_rows: int | None = 5000,
    persist: bool = False,
    accuracy_min_sample: int = 5,
) -> dict[str, Any]:
    """Backtest driver trend forecasts from historical KPI observations.

    This is the fast feedback loop for the analysis integrity gate. It creates
    resolved, explicitly replay-marked trend rows from observations that were
    already in the database, so calibration can learn from the driver history
    instead of waiting quarters for today-only rows to mature.
    """
    selected = sorted({str(s or "").strip().upper() for s in (symbols or []) if str(s or "").strip()}) or None
    rows = _replay_rows(
        conn,
        region=region,
        symbols=selected,
        min_prior=min_prior,
        from_date=from_date,
        to_date=to_date,
        max_rows=max_rows,
    )
    by_symbol = Counter(r["symbol"] for r in rows)
    by_driver = Counter(r["driver_id"] for r in rows)
    inserted = _insert_replay_rows(conn, rows) if persist else 0
    report = accuracy_report(conn, region=region, min_sample=accuracy_min_sample) if persist else None
    return {
        "ok": True,
        "region": region,
        "symbols": selected or sorted(by_symbol.keys()),
        "generated": len(rows),
        "inserted": inserted,
        "persisted": bool(persist),
        "from_date": from_date,
        "to_date": to_date,
        "min_prior": int(min_prior),
        "by_symbol": dict(sorted(by_symbol.items())),
        "top_drivers": dict(by_driver.most_common(12)),
        "ledger": ledger_counts(conn, region) if persist else None,
        "accuracy": report,
    }


def provider_integrity_report(
    conn,
    *,
    region: str = "us",
    symbols: list[str] | None = None,
    conflict_abs_threshold: float = 0.005,
    conflict_rel_threshold: float = 0.05,
    conflict_limit: int = 80,
) -> dict[str, Any]:
    """Detect cross-provider contradictions in driver KPI observations."""
    grouped = _driver_history_series(conn, region=region, symbols=symbols)
    conflicts: list[dict[str, Any]] = []
    source_counts: dict[tuple[str, str], set[str]] = {}
    period_counts = 0
    provider_counts: Counter[str] = Counter()
    for (sym, did, _cad), series in grouped.items():
        for row in series:
            sources = set(row.get("sources") or [])
            source_counts.setdefault((sym, did), set()).update(sources)
            provider_counts.update(sources)
            period_counts += 1
    # Re-read raw rows for exact same-period provider disagreement.
    try:
        raw = conn.execute(text("""
            SELECT symbol, driver_id, period_end, cadence, value, unit, source, source_ref
            FROM driver_kpi_observations
            WHERE region = :r
            ORDER BY symbol, driver_id, period_end, source
        """), {"r": region}).fetchall()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        return {"ok": False, "error": str(e)[:200]}
    allowed = {str(s or "").upper() for s in (symbols or []) if str(s or "").strip()}
    buckets: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for sym, did, pe, cadence, value, unit, source, source_ref in raw:
        sym_u = str(sym or "").upper()
        if allowed and sym_u not in allowed:
            continue
        val = _num(value)
        pe_s = _date_key(pe)
        if val is None or not pe_s or not did or not source:
            continue
        buckets.setdefault((sym_u, str(did), str(cadence or "quarterly"), pe_s), []).append({
            "value": float(val),
            "unit": unit,
            "source": str(source),
            "source_ref": str(source_ref) if source_ref else None,
        })
    for (sym, did, cadence, pe), rows in buckets.items():
        by_source: dict[str, list[float]] = {}
        refs: dict[str, str] = {}
        unit = None
        for row in rows:
            by_source.setdefault(row["source"], []).append(row["value"])
            if row.get("source_ref"):
                refs[row["source"]] = str(row["source_ref"])
            unit = unit or row.get("unit")
        if len(by_source) < 2:
            continue
        values = {src: _median(vals) for src, vals in by_source.items()}
        clean = {src: float(v) for src, v in values.items() if v is not None}
        if len(clean) < 2:
            continue
        lo_src, lo = min(clean.items(), key=lambda kv: kv[1])
        hi_src, hi = max(clean.items(), key=lambda kv: kv[1])
        center = _median(list(clean.values())) or 0.0
        tolerance = max(float(conflict_abs_threshold), abs(float(center)) * float(conflict_rel_threshold))
        spread = hi - lo
        if spread <= tolerance:
            continue
        conflicts.append({
            "symbol": sym,
            "driver_id": did,
            "period_end": pe,
            "cadence": cadence,
            "unit": unit,
            "low": {"source": lo_src, "value": round(lo, 8), "source_ref": refs.get(lo_src)},
            "high": {"source": hi_src, "value": round(hi, 8), "source_ref": refs.get(hi_src)},
            "spread": round(spread, 8),
            "tolerance": round(tolerance, 8),
            "sources": sorted(clean.keys()),
        })
    conflicts.sort(key=lambda c: (str(c["symbol"]), str(c["driver_id"]), str(c["period_end"])), reverse=True)
    single = [(s, d) for (s, d), srcs in source_counts.items() if len(srcs) <= 1]
    multi = [(s, d) for (s, d), srcs in source_counts.items() if len(srcs) > 1]
    return {
        "ok": not conflicts,
        "region": region,
        "symbols": sorted({s for s, _d in source_counts} | ({str(s).upper() for s in symbols} if symbols else set())),
        "driver_periods": period_counts,
        "driver_count": len(source_counts),
        "single_source_driver_count": len(single),
        "multi_source_driver_count": len(multi),
        "provider_counts": dict(sorted(provider_counts.items())),
        "conflict_count": len(conflicts),
        "conflict_symbols": sorted({c["symbol"] for c in conflicts}),
        "conflicts": conflicts[: int(conflict_limit)],
    }


def operator_health_report(
    conn,
    *,
    region: str = "us",
    scope: str = "demo_portfolio",
    symbols: list[str] | None = None,
    min_sample: int = 5,
) -> dict[str, Any]:
    """Internal owner view: degraded reads, repair messages, calibration, providers."""
    latest_baseline = None
    try:
        row = conn.execute(text("""
            SELECT run_id, generated_at, report_json
            FROM analysis_quality_baselines
            WHERE scope = :scope AND region = :region
            ORDER BY generated_at DESC
            LIMIT 1
        """), {"scope": scope, "region": region}).fetchone()
        if row:
            latest_baseline = _load(row[2], {}) or {}
            latest_baseline.setdefault("run_id", row[0])
            latest_baseline.setdefault("generated_at", str(row[1]) if row[1] else None)
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        latest_baseline = {"ok": False, "error": str(e)[:200]}

    selected = sorted({str(s or "").strip().upper() for s in (symbols or []) if str(s or "").strip()})
    if not selected and isinstance(latest_baseline, dict):
        selected = [str(s).upper() for s in (latest_baseline.get("symbols") or []) if s]

    open_messages: list[dict[str, Any]] = []
    try:
        msg_rows = conn.execute(text("""
            SELECT symbol, status, severity, message, payload_json, updated_at, notified_slack_at, dedup_key
            FROM driver_integrity_messages
            WHERE region = :region AND resolved_at IS NULL
            ORDER BY updated_at DESC
            LIMIT 50
        """), {"region": region}).fetchall()
        for sym, status, severity, message, payload_json, updated_at, slack_at, dedup in msg_rows:
            payload = _load(payload_json, {}) or {}
            if selected and str(sym).upper() not in selected:
                continue
            open_messages.append({
                "symbol": str(sym).upper(),
                "status": status,
                "severity": severity,
                "message": message,
                "codes": payload.get("codes") or [],
                "driver_ids": payload.get("driver_ids") or [],
                "repair_statuses": payload.get("repair_statuses") or [],
                "operator_tasks": payload.get("operator_tasks") or [],
                "updated_at": str(updated_at) if updated_at else None,
                "notified_slack_at": str(slack_at) if slack_at else None,
                "dedup_key": dedup,
            })
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        open_messages = [{"error": str(e)[:200]}]

    degraded = []
    if isinstance(latest_baseline, dict):
        for row in latest_baseline.get("rows") or []:
            if not isinstance(row, dict):
                continue
            if row.get("gate") != "pass" or row.get("polish") not in {"showcase", "polished"}:
                degraded.append({
                    "symbol": row.get("symbol"),
                    "gate": row.get("gate"),
                    "polish": row.get("polish"),
                    "warnings": row.get("warnings") or [],
                    "blockers": row.get("blockers") or [],
                    "operator_attention": row.get("operator_attention"),
                })

    return {
        "ok": True,
        "region": region,
        "scope": scope,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "symbols": selected,
        "latest_baseline": latest_baseline,
        "degraded": degraded,
        "open_messages": open_messages,
        "ledger": ledger_counts(conn, region),
        "accuracy": accuracy_report(conn, region=region, min_sample=min_sample),
        "provider_integrity": provider_integrity_report(conn, region=region, symbols=selected or None),
    }


def _counter(items: Iterable[Any]) -> dict[str, int]:
    return dict(sorted(Counter(str(x) for x in items if x is not None).items()))


def _operator_attention(read: dict[str, Any], region: str) -> dict[str, Any]:
    """Pure preview of owner-only repair/operator status for baseline rollups."""
    audit = read.get("audit") if isinstance(read, dict) else None
    if not isinstance(audit, dict):
        return {}
    symbol = str(read.get("symbol") or "").upper()
    version_raw = ((read.get("structure") or {}).get("version"))
    try:
        version = int(version_raw)
    except (TypeError, ValueError):
        return {}
    try:
        from . import operator_messages as OM

        built = OM._build(symbol, region, version, audit)  # pure: no DB write, no fanout
    except Exception as e:
        log.debug("operator attention preview failed for %s: %s", symbol, e)
        return {}
    if not built:
        return {}
    payload = built.get("payload") or {}
    tasks = [
        {
            "provider": t.get("provider"),
            "action": t.get("action"),
            "severity": t.get("severity"),
            "source": t.get("source"),
        }
        for t in (payload.get("operator_tasks") or [])
        if isinstance(t, dict)
    ]
    return {
        "status": payload.get("status"),
        "severity": payload.get("severity"),
        "gate_status": payload.get("gate_status"),
        "codes": payload.get("codes") or [],
        "driver_ids": payload.get("driver_ids") or [],
        "repair_statuses": payload.get("repair_statuses") or [],
        "operator_tasks": tasks,
        "dedup_key": payload.get("dedup_key"),
    }


def _analysis_usefulness_summary(audit: dict[str, Any]) -> dict[str, Any]:
    gate = audit.get("gate") or {}
    checks = audit.get("checks") or {}
    useful = checks.get("analysis_usefulness") or {}
    warning_codes = [
        str(w.get("code"))
        for w in (gate.get("warnings") or [])
        if isinstance(w, dict) and str(w.get("code") or "").startswith("usefulness_")
    ]
    top = useful.get("top_decision_driver") or {}
    return {
        "evaluated": bool(useful.get("evaluated")),
        "status": "degraded" if warning_codes else ("pass" if useful.get("evaluated") else "not_evaluated"),
        "warning_codes": warning_codes,
        "top_driver_id": useful.get("top_driver_id"),
        "top_driver_share": useful.get("top_driver_share"),
        "top_driver_visible": bool(top.get("front_surface")) if top else False,
        "top_driver_supported": bool(top.get("support_surface")) if top else False,
        "top_driver_evidenced": bool(top.get("evidence")) if top else False,
        "top_driver_scenario": bool(top.get("scenario")) if top else False,
        "top_driver_watch": bool(top.get("watch")) if top else False,
        "top_driver_case": bool(top.get("case")) if top else False,
        "top_driver_price_needs_summary": bool(top.get("price_needs_summary")) if top else False,
    }


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def build_quality_baseline(reads: list[dict[str, Any]], *, scope: str, region: str = "us") -> dict[str, Any]:
    """Summarize a batch of UI-equivalent reads into a repeatable baseline."""
    rows: list[dict[str, Any]] = []
    for read in reads:
        audit = read.get("audit") or {}
        gate = audit.get("gate") or {}
        polish = audit.get("polish") or ((audit.get("checks") or {}).get("polish") or {})
        flags = audit.get("flags") or []
        attention = _operator_attention(read, region)
        usefulness = _analysis_usefulness_summary(audit)
        rows.append({
            "symbol": read.get("symbol"),
            "ok": bool(read.get("ok")),
            "version": ((read.get("structure") or {}).get("version")),
            "gate": gate.get("status") or ("missing" if read.get("ok") else "failed"),
            "polish": polish.get("grade") or "unknown",
            "blockers": [b.get("code") for b in (gate.get("blockers") or []) if isinstance(b, dict)],
            "warnings": [w.get("code") for w in (gate.get("warnings") or []) if isinstance(w, dict)],
            "high_flags": [f.get("code") for f in flags if isinstance(f, dict) and f.get("severity") == "high"],
            "medium_flags": [f.get("code") for f in flags if isinstance(f, dict) and f.get("severity") == "medium"],
            "coverage": (read.get("coverage") or {}).get("share_with_4_quarterly"),
            "operator_attention": attention or None,
            "usefulness": usefulness,
        })
    attention_rows = [r["operator_attention"] for r in rows if isinstance(r.get("operator_attention"), dict)]
    task_rows = [
        t
        for attention in attention_rows
        for t in (attention.get("operator_tasks") or [])
        if isinstance(t, dict)
    ]
    useful_rows = [r.get("usefulness") or {} for r in rows]
    evaluated_useful = [u for u in useful_rows if u.get("evaluated")]
    evaluated_n = len(evaluated_useful)
    metrics = {
        "symbols": len(rows),
        "ok": sum(1 for r in rows if r["ok"]),
        "failed": sum(1 for r in rows if not r["ok"]),
        "gate": _counter(r["gate"] for r in rows),
        "polish": _counter(r["polish"] for r in rows),
        "blockers": _counter(c for r in rows for c in r["blockers"]),
        "warnings": _counter(c for r in rows for c in r["warnings"]),
        "high_flags": _counter(c for r in rows for c in r["high_flags"]),
        "medium_flags": _counter(c for r in rows for c in r["medium_flags"]),
        "operator_attention": {
            "symbols": len(attention_rows),
            "status": _counter(a.get("status") for a in attention_rows),
            "severity": _counter(a.get("severity") for a in attention_rows),
            "repair_statuses": _counter(s for a in attention_rows for s in (a.get("repair_statuses") or [])),
            "task_providers": _counter(t.get("provider") for t in task_rows),
            "task_sources": _counter(t.get("source") for t in task_rows),
        },
        "analysis_usefulness": {
            "evaluated": evaluated_n,
            "status": _counter(u.get("status") for u in useful_rows),
            "warning_codes": _counter(c for u in useful_rows for c in (u.get("warning_codes") or [])),
            "top_driver_visible_rate": _rate(sum(1 for u in evaluated_useful if u.get("top_driver_visible")), evaluated_n),
            "top_driver_supported_rate": _rate(sum(1 for u in evaluated_useful if u.get("top_driver_supported")), evaluated_n),
            "top_driver_evidenced_rate": _rate(sum(1 for u in evaluated_useful if u.get("top_driver_evidenced")), evaluated_n),
            "top_driver_scenario_rate": _rate(sum(1 for u in evaluated_useful if u.get("top_driver_scenario")), evaluated_n),
            "top_driver_watch_rate": _rate(sum(1 for u in evaluated_useful if u.get("top_driver_watch")), evaluated_n),
            "top_driver_case_rate": _rate(sum(1 for u in evaluated_useful if u.get("top_driver_case")), evaluated_n),
            "top_driver_price_needs_summary_rate": _rate(sum(1 for u in evaluated_useful if u.get("top_driver_price_needs_summary")), evaluated_n),
        },
    }
    return {
        "ok": metrics["failed"] == 0 and metrics["gate"].get("blocked", 0) == 0,
        "scope": scope,
        "region": region,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "symbols": [str(r.get("symbol") or "").upper() for r in rows],
        "metrics": metrics,
        "rows": rows,
    }


def persist_quality_baseline(conn, baseline: dict[str, Any]) -> str | None:
    """Persist a baseline snapshot and return its run id."""
    try:
        generated = baseline.get("generated_at") or datetime.now(timezone.utc).isoformat()
        scope = str(baseline.get("scope") or "ad_hoc")
        region = str(baseline.get("region") or "us")
        run_id = hashlib.sha256(_dump({
            "scope": scope,
            "region": region,
            "generated_at": generated,
            "symbols": baseline.get("symbols") or [],
            "metrics": baseline.get("metrics") or {},
        }).encode()).hexdigest()[:20]
        js = {name: _json_expr(conn, name) for name in ("symbols", "metrics", "report")}
        if conn.engine.dialect.name == "sqlite":
            sql = f"""INSERT OR IGNORE INTO analysis_quality_baselines
                      (run_id, scope, region, generated_at, symbols_json, metrics_json, report_json)
                      VALUES (:run_id, :scope, :region, :generated_at, {js['symbols']}, {js['metrics']}, {js['report']})"""
        else:
            sql = f"""INSERT INTO analysis_quality_baselines
                      (run_id, scope, region, generated_at, symbols_json, metrics_json, report_json)
                      VALUES (:run_id, :scope, :region, :generated_at, {js['symbols']}, {js['metrics']}, {js['report']})
                      ON CONFLICT (run_id) DO NOTHING"""
        with conn.begin_nested():
            conn.execute(text(sql), {
                "run_id": run_id,
                "scope": scope,
                "region": region,
                "generated_at": generated,
                "symbols": _dump(baseline.get("symbols") or []),
                "metrics": _dump(baseline.get("metrics") or {}),
                "report": _dump(baseline),
            })
        conn.commit()
        return run_id
    except Exception as e:
        log.warning("persist quality baseline failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def run_quality_baseline(
    symbols: list[str] | None = None,
    *,
    region: str = "us",
    scope: str = "demo_portfolio",
    include_tsm: bool = False,
    persist: bool = True,
) -> dict[str, Any]:
    """Run the UI-equivalent read baseline and persist the snapshot.

    This is the operational wrapper behind both the manual script and the
    scheduler. Keeping it here prevents the baseline from becoming a one-off
    script that looks trustworthy but never runs.
    """
    from app.db import get_engine
    from app.engines.drivers.consultation import consult

    selected = [str(s or "").strip().upper() for s in (symbols or DEFAULT_QUALITY_BASELINE_SYMBOLS)]
    selected = [s for s in selected if s]
    if include_tsm and "TSM" not in selected:
        selected.append("TSM")

    reads: list[dict[str, Any]] = []
    with get_engine().connect() as conn:
        for sym in selected:
            try:
                read = consult(sym, region, conn=conn, persist=persist, _sanitize_audit=False)
                reads.append(read if isinstance(read, dict) else {"symbol": sym, "ok": False})
            except Exception as e:
                try:
                    conn.rollback()
                except Exception:
                    pass
                reads.append({"symbol": sym, "ok": False, "error": str(e)[:200]})
        baseline = build_quality_baseline(reads, scope=scope, region=region)
        baseline["ledger"] = ledger_counts(conn, region)
        baseline["provider_integrity"] = provider_integrity_report(conn, region=region, symbols=selected)
        if persist:
            try:
                from . import operator_messages as OM

                for row in baseline.get("rows") or []:
                    if not isinstance(row, dict):
                        continue
                    sym = str(row.get("symbol") or "").upper()
                    if sym and row.get("gate") == "pass" and not row.get("operator_attention"):
                        OM.resolve_symbol_messages(conn, sym, region)
            except Exception as e:
                log.warning("quality baseline operator-message resolution failed: %s", e)
                try:
                    conn.rollback()
                except Exception:
                    pass
            baseline["run_id"] = persist_quality_baseline(conn, baseline)
    return baseline


def ledger_counts(conn, region: str = "us") -> dict[str, Any]:
    try:
        rows = conn.execute(text("""
            SELECT status, forecast_type, COUNT(*)
            FROM analysis_forecast_ledger
            WHERE region = :r
            GROUP BY status, forecast_type
        """), {"r": region}).fetchall()
    except Exception:
        conn.rollback()
        return {"ok": False}
    by_status: Counter[str] = Counter()
    by_type: Counter[str] = Counter()
    for status, ftype, n in rows:
        by_status[str(status)] += int(n)
        by_type[str(ftype)] += int(n)
    return {"ok": True, "by_status": dict(sorted(by_status.items())), "by_type": dict(sorted(by_type.items()))}
