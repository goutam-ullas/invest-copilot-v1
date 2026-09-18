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
from collections import Counter
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy import text

from .read_ledger import TOLERANCE, _next_print

log = logging.getLogger(__name__)

DEFAULT_QUALITY_BASELINE_SYMBOLS = ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMZN", "AVGO", "UBER"]


def _num(v: Any) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        return f if f == f and f not in (float("inf"), float("-inf")) else None
    except (TypeError, ValueError):
        return None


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
) -> dict[str, Any] | None:
    """Resolved trend-forecast performance for one driver.

    Same-symbol history is the strongest evidence. If that is still too thin,
    fall back to the same driver id across symbols. Rows are already resolved,
    so this is a point-in-time calibration signal, not a look-ahead estimate.
    """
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
    scopes = [
        ("symbol_driver", base_sql + " AND symbol = :s", {"s": str(symbol or "").upper(), "r": region, "d": driver_id}),
        ("driver_global", base_sql, {"r": region, "d": driver_id}),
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
        return {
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
    return None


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


def build_quality_baseline(reads: list[dict[str, Any]], *, scope: str, region: str = "us") -> dict[str, Any]:
    """Summarize a batch of UI-equivalent reads into a repeatable baseline."""
    rows: list[dict[str, Any]] = []
    for read in reads:
        audit = read.get("audit") or {}
        gate = audit.get("gate") or {}
        polish = audit.get("polish") or ((audit.get("checks") or {}).get("polish") or {})
        flags = audit.get("flags") or []
        attention = _operator_attention(read, region)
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
        })
    attention_rows = [r["operator_attention"] for r in rows if isinstance(r.get("operator_attention"), dict)]
    task_rows = [
        t
        for attention in attention_rows
        for t in (attention.get("operator_tasks") or [])
        if isinstance(t, dict)
    ]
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
        if persist:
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
