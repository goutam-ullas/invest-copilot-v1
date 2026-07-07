# app/engines/expectations/forecast_resolver.py
"""Nightly forecast resolution — scores matured forecast_ledger rows.

For every unresolved row whose resolve_at has elapsed (plus an early pass
over fundamental paths as earnings print), computes the proper score(s) for
its object_type, writes forecast_scores (with the analytic frozen-baseline
comparison computed from the SAME row's publish-time snapshot — no joins,
no lookahead), stamps resolved_at, and refreshes source_scoreboard.

Object types → metrics:
  price_quantiles       pinball, crps (both spot-normalized), coverage_hit
  rel_return_quintiles  rps
  event_prob            brier (mean across events)
  fundamental_path      pinball (mean across printed quarters, |actual|-normalized;
                        metric "eps" vs actual_eps, metric "revenue" vs
                        revenue_actual — E0.3)
  trigger               brier on fired/expired (price_cross kind only in Phase 0)

Flag-gated (XE_FORECAST_RESOLUTION_ENABLED, default off). Never raises.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from . import baselines, common, scoring

log = logging.getLogger(__name__)

# Realized prices older than this vs the resolution date don't count
# (delisted / dropped-coverage guard — mirrors pit_harvest's liveness rule).
MAX_PRICE_STALENESS_DAYS = 14


def _flag_enabled() -> bool:
    return os.getenv("XE_FORECAST_RESOLUTION_ENABLED", "0").lower() in ("1", "true", "yes")


def _abandon_days() -> int:
    """Rows still unscorable this long after resolve_at are abandoned —
    marked resolved with no scores — so permanently-dead rows (delisted /
    dropped-coverage symbols) drain from the ORDER BY resolve_at ASC scan
    window instead of starving all newer forecasts out of the LIMIT."""
    try:
        return max(1, int(os.getenv("XE_RESOLVER_ABANDON_DAYS", "30")))
    except (TypeError, ValueError):
        return 30


def _loads(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            out = json.loads(raw)
            return out if isinstance(out, dict) else {}
        except Exception:
            return {}
    return {}


# ---------------------------------------------------------------------------
# Per-object-type scoring
# ---------------------------------------------------------------------------

def _score_price_quantiles(conn, row: dict) -> list[dict] | None:
    realized = common.px_on_or_before(
        conn, row["symbol"], row["region"], row["resolve_at"],
        max_stale_days=MAX_PRICE_STALENESS_DAYS,
    )
    if realized is None:
        return None  # not scorable yet (price gap) — leave unresolved
    payload = _loads(row["payload_json"])
    quantiles = payload.get("quantiles") or {}
    spot = row.get("spot_at_publish")
    scale = float(spot) if spot else None

    snap = _loads(row.get("consensus_snapshot_json"))
    cons_q = None
    naive_q = None
    if scale:
        cons_payload = baselines.build_consensus_quantiles(
            scale, snap.get("target_mean"), int(row["horizon_days"]))
        cons_q = (cons_payload or {}).get("quantiles")
        naive_payload = baselines.build_naive_quantiles(
            scale, row.get("idio_vol_at_publish"), int(row["horizon_days"]))
        naive_q = (naive_payload or {}).get("quantiles")

    out = []
    for metric, fn in (("pinball", scoring.pinball_loss),
                       ("crps", scoring.crps_from_quantiles)):
        val = fn(realized, quantiles, scale=scale)
        if val is None:
            continue
        out.append({
            "metric": metric, "value": val,
            "baseline_consensus": fn(realized, cons_q, scale=scale) if cons_q else None,
            "baseline_naive": fn(realized, naive_q, scale=scale) if naive_q else None,
        })
    cov = scoring.coverage_hit(realized, quantiles)
    if cov is not None:
        out.append({
            "metric": "coverage_hit", "value": cov,
            "baseline_consensus": scoring.coverage_hit(realized, cons_q) if cons_q else None,
            "baseline_naive": scoring.coverage_hit(realized, naive_q) if naive_q else None,
        })
    return out


def _score_rel_return_quintiles(conn, row: dict) -> list[dict] | None:
    payload = _loads(row["payload_json"])
    probs = payload.get("probs")
    if not isinstance(probs, list) or len(probs) < 2:
        return []  # malformed — resolve with no score rather than retry forever
    benchmark = str(payload.get("benchmark") or "SPY")
    sym_ret = common.window_return(
        conn, row["symbol"], row["region"], row["run_ts"], row["resolve_at"],
        max_stale_days=MAX_PRICE_STALENESS_DAYS)
    bench_ret = common.window_return(
        conn, benchmark, row["region"], row["run_ts"], row["resolve_at"],
        max_stale_days=MAX_PRICE_STALENESS_DAYS)
    if sym_ret is None or bench_ret is None:
        return None
    excess = sym_ret - bench_ret
    breakpoints = payload.get("breakpoints") or scoring.DEFAULT_QUINTILE_BREAKPOINTS
    idx = scoring.quintile_index(excess, breakpoints)
    val = scoring.rps(probs, idx)
    if val is None:
        return []
    uniform = scoring.rps([1.0 / len(probs)] * len(probs), idx)
    return [{"metric": "rps", "value": val, "baseline_uniform": uniform}]


def _score_event_prob(conn, row: dict) -> list[dict] | None:
    payload = _loads(row["payload_json"])
    events = payload.get("events")
    if not isinstance(events, list) or not events:
        return []
    spot = row.get("spot_at_publish")
    realized_px = common.px_on_or_before(
        conn, row["symbol"], row["region"], row["resolve_at"],
        max_stale_days=MAX_PRICE_STALENESS_DAYS)
    if realized_px is None or not spot or float(spot) <= 0:
        return None
    realized_return = realized_px / float(spot) - 1.0

    briers = []
    uniform_briers = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        outcome = scoring.event_outcome(ev, realized_return)
        if outcome is None:
            continue
        b = scoring.brier(ev.get("p"), outcome)
        if b is None:
            continue
        briers.append(b)
        uniform_briers.append(scoring.brier(0.5, outcome))
    if not briers:
        return []
    return [{
        "metric": "brier",
        "value": sum(briers) / len(briers),
        "baseline_uniform": sum(uniform_briers) / len(uniform_briers),
    }]


def _score_trigger(conn, row: dict) -> list[dict] | None:
    payload = _loads(row["payload_json"])
    kind = str(payload.get("kind") or "").strip().lower()
    if kind != "price_cross":
        # Non-price triggers are not machine-resolvable in Phase 0; resolve
        # without a score so they don't clog the queue.
        log.info("forecast_resolver: unresolvable trigger kind=%s ledger_id=%s",
                 kind, row.get("id"))
        return []
    try:
        threshold = float(payload["threshold"])
    except (KeyError, TypeError, ValueError):
        return []
    direction = str(payload.get("direction") or "above").strip().lower()
    closes = common.daily_closes(conn, row["symbol"], row["region"],
                                 row["run_ts"], row["resolve_at"])
    if not closes:
        return None
    if direction == "below":
        fired = any(c < threshold for _, c in closes)
    else:
        fired = any(c > threshold for _, c in closes)
    b = scoring.brier(payload.get("p"), fired)
    if b is None:
        return []
    return [{"metric": "brier", "value": b,
             "baseline_uniform": scoring.brier(0.5, fired)}]


# Max |days| between a forecasted quarter's period_end and a snapshotted
# consensus period_end for them to count as the SAME fiscal period.
_FUNDAMENTAL_PERIOD_TOLERANCE_DAYS = 45


def _consensus_eps_for_period(snap: dict, period_end: str) -> float | None:
    """The snapshotted consensus EPS for the fiscal period matching
    `period_end` (±45d), or None. Never returns a neighboring quarter's
    estimate — a quarter with no matching consensus period is scored vs
    realized only."""
    periods = snap.get("eps_forward_periods")
    if not isinstance(periods, list):
        # legacy single-period snapshot shape
        if snap.get("eps_period_end") is not None:
            periods = [{"period_end": snap.get("eps_period_end"),
                        "eps_est_mean": snap.get("eps_est_mean")}]
        else:
            return None
    try:
        target = datetime.fromisoformat(str(period_end)[:10])
    except ValueError:
        return None
    best_eps = None
    best_gap = None
    for p in periods:
        if not isinstance(p, dict) or p.get("eps_est_mean") is None:
            continue
        try:
            pe = datetime.fromisoformat(str(p.get("period_end"))[:10])
        except (TypeError, ValueError):
            continue
        gap = abs((pe - target).days)
        if gap <= _FUNDAMENTAL_PERIOD_TOLERANCE_DAYS and (best_gap is None or gap < best_gap):
            best_gap = gap
            best_eps = float(p["eps_est_mean"])
    return best_eps


def _consensus_rev_for_period(snap: dict, period_end: str) -> float | None:
    """E0.3 — the snapshotted consensus REVENUE for the fiscal period matching
    `period_end` (±45d), or None. Mirrors _consensus_eps_for_period (which stays
    byte-identical) reading `rev_est_mean` from the same eps_forward_periods
    vintages. Never returns a neighboring quarter's estimate."""
    periods = snap.get("eps_forward_periods")
    if not isinstance(periods, list):
        # legacy single-period snapshot shape
        if snap.get("eps_period_end") is not None and snap.get("rev_est_mean") is not None:
            periods = [{"period_end": snap.get("eps_period_end"),
                        "rev_est_mean": snap.get("rev_est_mean")}]
        else:
            return None
    try:
        target = datetime.fromisoformat(str(period_end)[:10])
    except ValueError:
        return None
    best_rev = None
    best_gap = None
    for p in periods:
        if not isinstance(p, dict) or p.get("rev_est_mean") is None:
            continue
        try:
            pe = datetime.fromisoformat(str(p.get("period_end"))[:10])
        except (TypeError, ValueError):
            continue
        gap = abs((pe - target).days)
        if gap <= _FUNDAMENTAL_PERIOD_TOLERANCE_DAYS and (best_gap is None or gap < best_gap):
            best_gap = gap
            best_rev = float(p["rev_est_mean"])
    return best_rev


def _score_fundamental_path(conn, row: dict, now: datetime) -> list[dict] | None:
    """Score quarters that have printed. Returns None (leave unresolved) while
    quarters are still pending and resolve_at hasn't elapsed. Each quarter's
    consensus comparison joins to ITS OWN snapshotted fiscal period (±45d);
    unmatched quarters score vs realized only.

    Metrics: "eps" (default, byte-identical to Phase 0) scores vs
    earnings_actuals.actual_eps with the publish-time snapshot's per-period
    eps_est_mean as the consensus baseline. "revenue" (E0.3) mirrors it vs
    earnings_actuals.revenue_actual; its consensus baseline prefers the
    publish-time snapshot's per-period rev_est_mean (the same frozen-vintage
    discipline as EPS — no lookahead), falling back to the report-date-frozen
    earnings_actuals.revenue_estimated vintage (mig 0222) when the snapshot has
    no matching period. Both scale pinball by max(|actual|, 0.01)."""
    payload = _loads(row["payload_json"])
    quarters = payload.get("quarters")
    if not isinstance(quarters, list) or not quarters:
        return []
    metric_name = str(payload.get("metric") or "eps").strip().lower()
    if metric_name not in ("eps", "revenue"):
        return []  # only EPS/revenue paths are resolvable from earnings_actuals

    losses: list[float] = []
    cons_losses: list[float] = []
    pending = 0
    snap = _loads(row.get("consensus_snapshot_json"))
    for q in quarters:
        if not isinstance(q, dict):
            continue
        period_end = str(q.get("period_end") or "")[:10]
        if not period_end:
            continue
        vintage_rev_baseline: float | None = None
        try:
            if metric_name == "revenue":
                arow = conn.execute(text(
                    "SELECT revenue_actual, revenue_estimated FROM earnings_actuals "
                    "WHERE symbol = :s AND period_end LIKE :pe || '%' "
                    "  AND revenue_actual IS NOT NULL "
                    "ORDER BY period_end DESC LIMIT 1"
                ), {"s": row["symbol"].upper(), "pe": period_end}).fetchone()
                if arow is not None and arow[1] is not None:
                    vintage_rev_baseline = float(arow[1])
            else:
                arow = conn.execute(text(
                    "SELECT actual_eps FROM earnings_actuals "
                    "WHERE symbol = :s AND period_end LIKE :pe || '%' "
                    "  AND actual_eps IS NOT NULL "
                    "ORDER BY period_end DESC LIMIT 1"
                ), {"s": row["symbol"].upper(), "pe": period_end}).fetchone()
        except Exception as e:
            log.debug("fundamental_path actuals lookup failed: %s", e)
            arow = None
        if not arow:
            pending += 1
            continue
        actual = float(arow[0])
        scale = max(abs(actual), 0.01)
        loss = scoring.pinball_loss(actual, q, scale=scale)
        if loss is not None:
            losses.append(loss)
        if metric_name == "revenue":
            cons_point = _consensus_rev_for_period(snap, period_end)
            if cons_point is None:
                cons_point = vintage_rev_baseline
        else:
            cons_point = _consensus_eps_for_period(snap, period_end)
        if cons_point is not None:
            # point forecast → pinball at the median only
            cons = scoring.pinball_loss(actual, {"p50": cons_point}, scale=scale)
            if cons is not None:
                cons_losses.append(cons)

    resolve_dt = common._to_dt(row["resolve_at"])
    horizon_elapsed = bool(resolve_dt and resolve_dt <= now)
    if pending and not horizon_elapsed:
        return None  # wait for more prints
    if not losses:
        return [] if horizon_elapsed else None
    out = {"metric": "pinball", "value": sum(losses) / len(losses)}
    if cons_losses:
        out["baseline_consensus"] = sum(cons_losses) / len(cons_losses)
    return [out]


_DISPATCH = {
    "price_quantiles": _score_price_quantiles,
    "rel_return_quintiles": _score_rel_return_quintiles,
    "event_prob": _score_event_prob,
    "trigger": _score_trigger,
}


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

def _write_scores(conn, ledger_id: int, scores: list[dict], now: datetime) -> int:
    written = 0
    for s in scores:
        try:
            res = conn.execute(text("""
                INSERT INTO forecast_scores
                  (ledger_id, metric, value, baseline_uniform,
                   baseline_consensus, baseline_naive, resolved_at)
                VALUES (:lid, :m, :v, :bu, :bc, :bn, :ra)
                ON CONFLICT DO NOTHING
            """), {
                "lid": int(ledger_id), "m": s["metric"], "v": s.get("value"),
                "bu": s.get("baseline_uniform"), "bc": s.get("baseline_consensus"),
                "bn": s.get("baseline_naive"), "ra": now.isoformat(),
            })
            written += int(getattr(res, "rowcount", 0) or 0)
        except Exception as e:
            log.warning("forecast_scores insert failed ledger_id=%s: %s", ledger_id, e)
    return written


def _mark_resolved(conn, ledger_id: int, now: datetime) -> None:
    conn.execute(text(
        "UPDATE forecast_ledger SET resolved_at = :now WHERE id = :id"
    ), {"now": now.isoformat(), "id": int(ledger_id)})


def _should_abandon(row: dict, now: datetime) -> bool:
    resolve_dt = common._to_dt(row.get("resolve_at"))
    if resolve_dt is None:
        return False
    return (now - resolve_dt).days > _abandon_days()


def _abandon_row(conn, row: dict, now: datetime, reason: str) -> None:
    """Resolve a permanently-unscorable row with NO scores, flagging the
    payload so the abandonment is auditable. Keeps the scan window clear."""
    payload = _loads(row.get("payload_json"))
    payload["abandoned"] = True
    payload["reason"] = reason
    conn.execute(text(
        "UPDATE forecast_ledger SET resolved_at = :now, payload_json = :pj "
        "WHERE id = :id"
    ), {"now": now.isoformat(), "pj": json.dumps(payload, default=str),
        "id": int(row["id"])})


_LEDGER_COLS = ("id, symbol, region, run_ts, model_version, object_type, "
                "payload_json, horizon_days, resolve_at, consensus_snapshot_json, "
                "spot_at_publish, idio_vol_at_publish")


def run_forecast_resolution(region: str = "us", limit: int = 500) -> dict[str, Any]:
    """Score matured ledger rows + printed fundamental paths. Idempotent."""
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    now = datetime.now(timezone.utc)
    resolved = scores_written = deferred = abandoned = 0
    try:
        eng = common.get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                f"SELECT {_LEDGER_COLS} FROM forecast_ledger "
                "WHERE region = :r AND resolved_at IS NULL AND resolve_at <= :now "
                "  AND object_type != 'fundamental_path' "
                "ORDER BY resolve_at ASC LIMIT :lim"
            ), {"r": region, "now": now.isoformat(), "lim": int(limit)}).mappings().all()

            for row in rows:
                handler = _DISPATCH.get(str(row["object_type"]))
                if handler is None:
                    log.warning("forecast_resolver: unknown object_type=%s id=%s",
                                row["object_type"], row["id"])
                    _mark_resolved(conn, row["id"], now)
                    resolved += 1
                    continue
                scores = handler(conn, dict(row))
                if scores is None:
                    if _should_abandon(dict(row), now):
                        # Permanently unscorable (delisted / dropped coverage)
                        # — resolve with no score so it drains from the scan.
                        _abandon_row(conn, dict(row), now,
                                     "unscorable_past_abandon_window")
                        abandoned += 1
                        continue
                    deferred += 1  # not scorable yet (price gap) — retry next run
                    continue
                scores_written += _write_scores(conn, row["id"], scores, now)
                _mark_resolved(conn, row["id"], now)
                resolved += 1

            # Early pass: fundamental paths resolve as earnings print, well
            # before their nominal horizon (the calibration flywheel).
            frows = conn.execute(text(
                f"SELECT {_LEDGER_COLS} FROM forecast_ledger "
                "WHERE region = :r AND resolved_at IS NULL "
                "  AND object_type = 'fundamental_path' "
                "ORDER BY resolve_at ASC LIMIT 200"
            ), {"r": region}).mappings().all()
            for row in frows:
                scores = _score_fundamental_path(conn, dict(row), now)
                if scores is None:
                    deferred += 1
                    continue
                scores_written += _write_scores(conn, row["id"], scores, now)
                _mark_resolved(conn, row["id"], now)
                resolved += 1

            _refresh_scoreboard(conn, now)
            conn.commit()
        if abandoned:
            log.info("forecast_resolver: abandoned %d permanently-unscorable rows "
                     "(> %dd past resolve_at)", abandoned, _abandon_days())
        return {"ok": True, "resolved": resolved, "scores_written": scores_written,
                "deferred": deferred, "abandoned": abandoned}
    except Exception as e:
        log.exception("run_forecast_resolution failed: %s", e)
        return {"ok": False, "error": str(e)}


def _refresh_scoreboard(conn, now: datetime) -> None:
    """Aggregate mean score per (source, horizon, metric) → source_scoreboard.
    Sector granularity arrives with the base-rate cohorts in Phase 1;
    Phase 0 aggregates at sector='ALL'."""
    # fundamental_path rows are excluded: their horizon_days drifts daily
    # (recomputed against a fixed resolve date) which fragments buckets, and
    # their |actual|-normalized pinball is incommensurable with spot-normalized
    # price pinball. Fundamental skill feeds the cell-skill machinery instead;
    # an object_type-aware scoreboard is the proper future home.
    rows = conn.execute(text("""
        SELECT fl.model_version, fl.horizon_days, fs.metric,
               COUNT(*) AS n, AVG(fs.value) AS avg_score
        FROM forecast_scores fs
        JOIN forecast_ledger fl ON fl.id = fs.ledger_id
        WHERE fs.value IS NOT NULL
          AND fl.object_type <> 'fundamental_path'
        GROUP BY fl.model_version, fl.horizon_days, fs.metric
    """)).fetchall()
    for mv, hz, metric, n, avg_score in rows:
        conn.execute(text("""
            INSERT INTO source_scoreboard
              (source_id, sector, horizon_days, metric, n_resolved, score, updated_at)
            VALUES (:sid, 'ALL', :hz, :m, :n, :s, :now)
            ON CONFLICT (source_id, sector, horizon_days, metric)
            DO UPDATE SET n_resolved = excluded.n_resolved,
                          score = excluded.score,
                          updated_at = excluded.updated_at
        """), {"sid": mv, "hz": int(hz), "m": metric, "n": int(n),
               "s": float(avg_score) if avg_score is not None else None,
               "now": now.isoformat()})


def run_nightly_ledger_cycle(region: str = "us") -> dict[str, Any]:
    """One nightly cycle: publish baselines for the coverage universe, sweep
    any new incumbent LA verdicts into the ledger, then resolve + score.
    Each stage is independently flag-gated and failure-isolated."""
    summary: dict[str, Any] = {"ok": True}

    try:
        from ..coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region=region)
    except Exception as e:
        log.warning("nightly_ledger_cycle: coverage symbols unavailable: %s", e)
        symbols = []
    summary["baselines"] = baselines.publish_baselines(symbols, region=region)

    try:
        from .incumbent_adapter import run_incumbent_sweep
        summary["incumbent"] = run_incumbent_sweep(region=region)
    except ImportError:
        summary["incumbent"] = {"ok": True, "skipped": True, "reason": "adapter_not_installed"}
    except Exception as e:
        log.warning("nightly_ledger_cycle: incumbent sweep failed: %s", e)
        summary["incumbent"] = {"ok": False, "error": str(e)}

    summary["resolution"] = run_forecast_resolution(region=region)
    summary["ok"] = all(
        bool(v.get("ok", True)) for v in summary.values() if isinstance(v, dict)
    )
    return summary
