# app/engines/expectations/expectations_monitors.py
"""Expectations Engine Phase 5 (PR-5.3) — the nightly integrity MONITORS.

Four guards that run against the ship-dark engine ledger and CERTIFY the burn-in
(they turn "eyeball the distributions nightly" into an automated alarm):

  (a) ANCHOR ALARM — the distribution of |p50 − spot| across published names.
      The redesign exists to escape a spot-anchored, mean-reversion-biased
      valuation. If the engine's published fair values start drifting
      SYSTEMATICALLY away from spot in one direction (a signed bias) or the
      average gap blows up, mean-reversion is creeping back in — alert. (An
      individual base-rate variant gap is EXPECTED and healthy; the alarm is for
      a SYSTEMATIC drift, not a single name.)

  (b) ENTROPY FLOOR — alert on COLLAPSED distributions. A published fair-value
      band that has collapsed to near-zero width (p90/p10 ≈ 1 — false precision),
      a driver p_exceed pinned to 0/1 at cold-start (the engine is supposed to be
      UNDERconfident day one), or a cross-sectional P(beat sector) that is the
      same for every name (the engine says nothing) are all degeneracies the
      published output must never silently exhibit.

  (c) COVERAGE AUTOPILOT — track the realized P10–P90 coverage from resolved
      forecast_scores and, if it drifts outside the 75–85% target band, adjust
      interval_calibration_maps.widen_mult toward the target (widen if coverage
      is too low, narrow — never below 1.0 — if too high). The READ pass always
      runs + reports; the WRITE (which changes published interval widths) is
      gated behind XE_COVERAGE_AUTOPILOT_ENABLED and needs a mature resolved-n,
      so it is a deliberate no-op during the burn-in (nothing resolves at the
      365-day horizon in two weeks) — wired for the live-maturation phase.

  (d) SEAT CALIBRATION — per-seat (or per-model) instrumentation so a NEW seat
      can be adjudicated on the ledger, watching CALIBRATION not just point
      accuracy. Two layers:
        · PROCESS (works NOW, pre-resolution) — per seat_id over the recent
          window, from forecast_seat_outputs: abstention rate, mean |notch|, and
          OUTLIER rate (how often the seat is the most extreme vote on a driver
          vs the per-driver seat median). Surfaces a systematically aggressive /
          contrarian seat BEFORE any outcome resolves — the useful part today.
        · OUTCOME (DORMANT until 365d outcomes resolve, wired like the coverage
          autopilot's `insufficient_resolved`) — per seat_id, reliability
          (stated exceed probability vs realized up-move) + a Brier score,
          joining forecast_seat_outputs to resolved forecast_ledger. Returns
          n_resolved + a clean `insufficient_resolved` under a floor. An
          OVERCONFIDENCE alert fires when a mature seat's realized reliability is
          materially worse than its stated confidence.

Engine contract: every entry point returns {"ok": bool, ...}; never raises. The
monitors are READ-ONLY over the ledger; the only writes are the optional monitor
snapshot (XE_MONITORS_ENABLED) + the coverage-autopilot widen_mult adjustment
(XE_COVERAGE_AUTOPILOT_ENABLED) — both savepoint-wrapped, bool-safe binds.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine
from . import common

log = logging.getLogger(__name__)

MODEL_VERSION = "expectations_engine:v1"
_HORIZON_DAYS = 365
_OBJECT_TYPE = "price_quantiles"


# ── Flags ────────────────────────────────────────────────────────────────────

def _monitors_enabled() -> bool:
    return os.getenv("XE_MONITORS_ENABLED", "0").lower() in ("1", "true", "yes")


def _autopilot_write_enabled() -> bool:
    return os.getenv("XE_COVERAGE_AUTOPILOT_ENABLED", "0").lower() in ("1", "true", "yes")


def _envf(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _envi(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Read the recent published engine distributions (latest per symbol)
# ---------------------------------------------------------------------------

def _recent_distributions(conn, region: str, lookback_days: int) -> list[dict]:
    """Latest published engine distribution per symbol within the lookback window.
    Dedupe (latest run_ts per symbol) in Python so the query is dialect-agnostic
    (no DISTINCT ON). Savepoint-wrapped — a missing table can't poison the txn.
    Returns [] on any error."""
    since = common._day_start(datetime.now(timezone.utc) - timedelta(days=lookback_days))
    rows: list[Any] = []
    try:
        with conn.begin_nested():
            rows = conn.execute(text(
                "SELECT symbol, run_ts, spot, sector, fv_p10, fv_p50, fv_p90, "
                "       payload_json, invertible, prior_json "
                "FROM forecast_distributions "
                "WHERE model_version = :mv AND region = :reg AND run_ts >= :since "
                "ORDER BY symbol ASC, run_ts DESC"
            ), {"mv": MODEL_VERSION, "reg": region, "since": since}).fetchall()
    except Exception as e:
        log.debug("_recent_distributions read failed: %s", e)
        return []

    def _pj(v: Any) -> dict:
        if isinstance(v, str):
            try:
                return json.loads(v)
            except json.JSONDecodeError:
                return {}
        return v if isinstance(v, dict) else {}

    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        sym = r[0]
        if sym in seen:   # first per symbol = latest (run_ts DESC)
            continue
        seen.add(sym)
        out.append({
            "symbol": sym, "run_ts": r[1], "spot": r[2], "sector": r[3],
            "p10": r[4], "p50": r[5], "p90": r[6],
            "payload": _pj(r[7]),
            "invertible": bool(r[8]) if r[8] is not None else True,
            # The pipeline writes p_exceed / posteriors into prior_json (NOT
            # payload_json) — the entropy floor reads p_exceed from here.
            "prior": _pj(r[9]),
        })
    return out


def _fnum(v: Any) -> float | None:
    try:
        f = float(v)
        return f if f == f else None   # reject NaN
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# (a) ANCHOR ALARM
# ---------------------------------------------------------------------------

def run_anchor_alarm(conn, *, region: str = "us", lookback_days: int = 14) -> dict:
    """Distribution of the signed fair-value gap (p50/spot − 1) across published
    names. Alert on a SYSTEMATIC drift: a large mean signed gap (directional
    bias) or a large mean absolute gap (fair values drifting far from spot on
    average). Never raises."""
    max_mean_abs = _envf("XE_MON_ANCHOR_MAX_MEAN_ABS", 0.40)
    max_bias = _envf("XE_MON_ANCHOR_MAX_BIAS", 0.20)
    extreme_thresh = _envf("XE_MON_ANCHOR_EXTREME", 0.60)
    min_n = _envi("XE_MON_ANCHOR_MIN_N", 5)

    dists = _recent_distributions(conn, region, lookback_days)
    signed: list[float] = []
    extreme_syms: list[str] = []
    for d in dists:
        spot = _fnum(d.get("spot"))
        p50 = _fnum(d.get("p50"))
        if not spot or spot <= 0 or p50 is None or p50 <= 0:
            continue
        gap = p50 / spot - 1.0
        signed.append(gap)
        if abs(gap) > extreme_thresh:
            extreme_syms.append(d["symbol"])

    n = len(signed)
    report: dict[str, Any] = {
        "ok": True, "monitor": "anchor_alarm", "n": n,
        "lookback_days": lookback_days, "alert": False, "alert_reasons": [],
        "thresholds": {"max_mean_abs": max_mean_abs, "max_bias": max_bias,
                       "extreme": extreme_thresh, "min_n": min_n},
    }
    if n < min_n:
        report["reason"] = "insufficient_published"
        return report

    abs_gaps = sorted(abs(g) for g in signed)
    mean_abs = sum(abs_gaps) / n
    median_abs = abs_gaps[n // 2]
    p90_abs = abs_gaps[min(n - 1, int(round(0.9 * (n - 1))))]
    mean_signed = sum(signed) / n
    frac_extreme = len(extreme_syms) / n

    report.update({
        "mean_abs_gap": round(mean_abs, 4),
        "median_abs_gap": round(median_abs, 4),
        "p90_abs_gap": round(p90_abs, 4),
        "mean_signed_gap": round(mean_signed, 4),
        "frac_extreme": round(frac_extreme, 4),
        "extreme_symbols": extreme_syms[:25],
    })
    reasons: list[str] = []
    if abs(mean_signed) > max_bias:
        reasons.append(
            f"systematic_bias: mean signed gap {mean_signed:+.1%} "
            f"(|·| > {max_bias:.0%}) — {'under' if mean_signed > 0 else 'over'}"
            "pricing bias across names (mean-reversion creeping back)")
    if mean_abs > max_mean_abs:
        reasons.append(
            f"anchor_drift: mean |p50−spot| {mean_abs:.1%} > {max_mean_abs:.0%}")
    report["alert"] = bool(reasons)
    report["alert_reasons"] = reasons
    return report


# ---------------------------------------------------------------------------
# (b) ENTROPY FLOOR
# ---------------------------------------------------------------------------

def _binary_entropy(p: float) -> float:
    """Shannon entropy of a Bernoulli(p) in bits. 0 at p∈{0,1}, 1 at p=0.5."""
    if p <= 0.0 or p >= 1.0:
        return 0.0
    return -(p * math.log2(p) + (1 - p) * math.log2(1 - p))


def run_entropy_floor(conn, *, region: str = "us", lookback_days: int = 14) -> dict:
    """Alert on collapsed / degenerate published distributions:
      - fair-value band collapsed (p90/p10 below the floor → false precision),
      - a driver p_exceed pinned to 0/1 at cold-start (should be underconfident),
      - the cross-sectional P(beat sector) collapsed (same for every name).
    Never raises."""
    min_width = _envf("XE_MON_ENTROPY_MIN_WIDTH", 1.10)     # p90/p10 floor
    pin_lo = _envf("XE_MON_PEXCEED_PIN_LO", 0.05)
    pin_hi = _envf("XE_MON_PEXCEED_PIN_HI", 0.95)
    max_frac = _envf("XE_MON_ENTROPY_MAX_FRAC", 0.15)
    min_pbeat_std = _envf("XE_MON_MIN_PBEAT_STD", 2.0)      # percentage points
    min_n = _envi("XE_MON_ENTROPY_MIN_N", 5)

    dists = _recent_distributions(conn, region, lookback_days)
    widths: list[float] = []
    collapsed_syms: list[str] = []
    pinned_syms: list[str] = []
    pbeats: list[float] = []
    n_scored = 0
    for d in dists:
        p10, p90 = _fnum(d.get("p10")), _fnum(d.get("p90"))
        if p10 and p10 > 0 and p90 and p90 > 0:
            n_scored += 1
            width = p90 / p10
            widths.append(width)
            if width < min_width:
                collapsed_syms.append(d["symbol"])
        # p_exceed lives in prior_json (where the pipeline writes it); fall back
        # to payload for older / test-shaped rows.
        pex = (d.get("prior") or {}).get("p_exceed")
        if not isinstance(pex, dict) or not pex:
            pex = (d.get("payload") or {}).get("p_exceed")
        if isinstance(pex, dict) and pex:
            vals = [_fnum(v) for v in pex.values()]
            vals = [v for v in vals if v is not None]
            if vals and all((v <= pin_lo or v >= pin_hi) for v in vals):
                pinned_syms.append(d["symbol"])
        pb = _fnum((d.get("payload") or {}).get("p_beat_sector_pct"))
        if pb is not None:
            pbeats.append(pb)

    report: dict[str, Any] = {
        "ok": True, "monitor": "entropy_floor", "n": n_scored,
        "lookback_days": lookback_days, "alert": False, "alert_reasons": [],
        "thresholds": {"min_width": min_width, "max_frac": max_frac,
                       "pin_lo": pin_lo, "pin_hi": pin_hi,
                       "min_pbeat_std": min_pbeat_std, "min_n": min_n},
    }
    if n_scored < min_n:
        report["reason"] = "insufficient_published"
        return report

    frac_collapsed = len(collapsed_syms) / n_scored
    frac_pinned = len(pinned_syms) / n_scored
    widths_sorted = sorted(widths)
    report.update({
        "frac_collapsed_width": round(frac_collapsed, 4),
        "frac_pinned_pexceed": round(frac_pinned, 4),
        "min_width": round(widths_sorted[0], 3) if widths_sorted else None,
        "median_width": round(widths_sorted[len(widths_sorted) // 2], 3) if widths_sorted else None,
        "collapsed_symbols": collapsed_syms[:25],
        "pinned_symbols": pinned_syms[:25],
    })
    # cross-sectional P(beat) spread (engine saying the same thing everywhere)
    pbeat_std = None
    if len(pbeats) >= min_n:
        mu = sum(pbeats) / len(pbeats)
        pbeat_std = (sum((x - mu) ** 2 for x in pbeats) / len(pbeats)) ** 0.5
        report["pbeat_mean"] = round(mu, 2)
        report["pbeat_std"] = round(pbeat_std, 3)

    reasons: list[str] = []
    if frac_collapsed > max_frac:
        reasons.append(
            f"collapsed_fv_band: {frac_collapsed:.0%} of names have p90/p10 < "
            f"{min_width} (false precision)")
    if frac_pinned > max_frac:
        reasons.append(
            f"pinned_pexceed: {frac_pinned:.0%} of names have every driver "
            f"p_exceed pinned to 0/1 (over-confident at cold-start)")
    if pbeat_std is not None and pbeat_std < min_pbeat_std:
        reasons.append(
            f"pbeat_collapsed: cross-name P(beat sector) std {pbeat_std:.2f}pp < "
            f"{min_pbeat_std}pp (engine undifferentiated across names)")
    report["alert"] = bool(reasons)
    report["alert_reasons"] = reasons
    return report


# ---------------------------------------------------------------------------
# (c) COVERAGE AUTOPILOT
# ---------------------------------------------------------------------------

def _current_widen_mult(conn, sector: str) -> tuple[float, bool]:
    """(widen_mult, row_exists) for the (object, sector, horizon) calibration
    cell. Falls back to the cold-start default with row_exists=False."""
    from . import interval_calibration as ic
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT widen_mult FROM interval_calibration_maps "
                "WHERE object_type = :ot AND sector = :sec AND horizon_days = :hz"
            ), {"ot": _OBJECT_TYPE, "sec": sector, "hz": _HORIZON_DAYS}).fetchone()
        if row and row[0] is not None:
            return float(row[0]), True
    except Exception as e:
        log.debug("_current_widen_mult failed: %s", e)
    return ic._cold_start_widen_mult(), False


def _write_widen_mult(conn, sector: str, new_mult: float, n_resolved: int) -> bool:
    """Upsert interval_calibration_maps.widen_mult for the (object, sector,
    horizon) cell WITHOUT disturbing the isotonic map / logit_shrink. Preserves
    an existing row's other columns; creates a cold-start-shaped row otherwise.
    Savepoint-wrapped; bool-safe. Returns True on write."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    try:
        with conn.begin_nested():
            res = conn.execute(text(
                "UPDATE interval_calibration_maps "
                "SET widen_mult = :wm, n_resolved = :n, updated_at = "
                + ("CURRENT_TIMESTAMP" if is_sqlite else "now()") +
                " WHERE object_type = :ot AND sector = :sec AND horizon_days = :hz"
            ), {"wm": float(new_mult), "n": int(n_resolved), "ot": _OBJECT_TYPE,
                "sec": sector, "hz": _HORIZON_DAYS})
            if int(getattr(res, "rowcount", 0) or 0) == 0:
                # no existing row → insert a cold-start-shaped row with the tuned
                # widen_mult (isotonic empty, logit-shrink cold-start default).
                from . import interval_calibration as ic
                conn.execute(text(f"""
                    INSERT INTO interval_calibration_maps
                      (object_type, sector, horizon_days, n_resolved,
                       isotonic_json, widen_mult, logit_shrink, is_cold_start)
                    VALUES
                      (:ot, :sec, :hz, :n, {':iso' if is_sqlite else 'CAST(:iso AS jsonb)'},
                       :wm, :ls, :cold)
                """), {"ot": _OBJECT_TYPE, "sec": sector, "hz": _HORIZON_DAYS,
                       "n": int(n_resolved), "iso": json.dumps([]),
                       "wm": float(new_mult), "ls": ic._cold_start_logit_shrink(),
                       "cold": True})
        return True
    except Exception as e:
        log.warning("_write_widen_mult(%s) failed: %s", sector, e)
        return False


def run_coverage_autopilot(conn, *, region: str = "us",
                           write: bool | None = None) -> dict:
    """Read the realized P10–P90 coverage from resolved forecast_scores for the
    engine (pooled 'ALL' cell), compare to the 75–85% target, and — when the
    WRITE path is enabled and n is mature — nudge interval_calibration_maps.
    widen_mult toward the target. The read pass always reports the recommendation.
    Never raises.

    Note: nothing resolves at the 365-day horizon during a 2-week burn-in, so
    `n_resolved` is 0 and this reports `insufficient_resolved` (a correct no-op)
    until live outcomes accrue."""
    lo_target = _envf("XE_MON_COVERAGE_LO", 0.75)
    hi_target = _envf("XE_MON_COVERAGE_HI", 0.85)
    min_n = _envi("XE_MON_COVERAGE_MIN_N", 30)
    up_step = _envf("XE_MON_COVERAGE_UP_STEP", 1.10)     # widen if too low
    down_step = _envf("XE_MON_COVERAGE_DOWN_STEP", 0.95)  # narrow if too high
    mult_cap = _envf("XE_MON_COVERAGE_MULT_CAP", 2.5)
    do_write = _autopilot_write_enabled() if write is None else bool(write)

    report: dict[str, Any] = {
        "ok": True, "monitor": "coverage_autopilot", "sector": "ALL",
        "alert": False, "alert_reasons": [], "wrote": False,
        "write_enabled": do_write,
        "thresholds": {"lo": lo_target, "hi": hi_target, "min_n": min_n,
                       "up_step": up_step, "down_step": down_step,
                       "mult_cap": mult_cap},
    }

    hits: list[float] = []
    try:
        with conn.begin_nested():
            rows = conn.execute(text(
                "SELECT fs.value FROM forecast_scores fs "
                "JOIN forecast_ledger fl ON fl.id = fs.ledger_id "
                "WHERE fs.metric = 'coverage_hit' "
                "  AND fl.model_version = :mv AND fl.object_type = :ot "
                "  AND fl.horizon_days = :hz AND fl.region = :reg "
                "  AND fs.value IS NOT NULL"
            ), {"mv": MODEL_VERSION, "ot": _OBJECT_TYPE, "hz": _HORIZON_DAYS,
                "reg": region}).fetchall()
        hits = [float(r[0]) for r in rows if r[0] is not None]
    except Exception as e:
        log.debug("run_coverage_autopilot read failed: %s", e)
        report["reason"] = "read_failed"
        return report

    n = len(hits)
    cur_mult, row_exists = _current_widen_mult(conn, "ALL")
    report.update({"n_resolved": n, "current_widen_mult": round(cur_mult, 4),
                   "cell_row_exists": row_exists})
    if n < min_n:
        report["reason"] = "insufficient_resolved"
        report["note"] = ("no adjustment — nothing resolves at the 365d horizon "
                          "during burn-in; wired for live maturation")
        return report

    coverage = sum(hits) / n
    report["realized_coverage"] = round(coverage, 4)

    new_mult = cur_mult
    if coverage < lo_target:
        new_mult = min(mult_cap, cur_mult * up_step)      # too narrow → widen
        action = "widen"
    elif coverage > hi_target:
        new_mult = max(1.0, cur_mult * down_step)          # too wide → narrow
        action = "narrow"
    else:
        action = "in_band"
    report["recommended_widen_mult"] = round(new_mult, 4)
    report["action"] = action

    if action != "in_band":
        report["alert"] = True
        report["alert_reasons"] = [
            f"coverage_drift: realized P10-P90 coverage {coverage:.0%} outside "
            f"[{lo_target:.0%}, {hi_target:.0%}] → {action} widen_mult "
            f"{cur_mult:.3f}→{new_mult:.3f}"]
        if do_write and abs(new_mult - cur_mult) > 1e-6:
            report["wrote"] = _write_widen_mult(conn, "ALL", new_mult, n)
    return report


# ---------------------------------------------------------------------------
# (d) SEAT CALIBRATION + PROCESS INSTRUMENTATION
# ---------------------------------------------------------------------------

def _recent_seat_outputs(conn, region: str, lookback_days: int) -> list[dict]:
    """Read forecast_seat_outputs rows within the lookback window. Each row is one
    grader seat's PRICE-BLIND verdict on one (symbol, run_ts) evidence pack:
    driver `notches` (int 0.25σ counts) + per-driver `p_exceed` probs, plus the
    `abstained` flag. Savepoint-wrapped; returns [] on any error or an empty /
    absent table (XE_SEATS_ENABLED may be off → no rows). Never raises."""
    since = common._day_start(datetime.now(timezone.utc) - timedelta(days=lookback_days))
    rows: list[Any] = []
    try:
        with conn.begin_nested():
            rows = conn.execute(text(
                "SELECT symbol, region, run_ts, seat_id, notches_json, "
                "       p_exceed_json, abstained "
                "FROM forecast_seat_outputs "
                "WHERE region = :reg AND run_ts >= :since "
                "ORDER BY symbol ASC, run_ts DESC"
            ), {"reg": region, "since": since}).fetchall()
    except Exception as e:
        log.debug("_recent_seat_outputs read failed: %s", e)
        return []

    def _pj(v: Any, default):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except json.JSONDecodeError:
                return default
        if isinstance(v, (list, dict)):
            return v
        return default

    out: list[dict] = []
    for r in rows:
        out.append({
            "symbol": r[0], "region": r[1], "run_ts": r[2], "seat_id": r[3],
            "notches": _pj(r[4], []), "p_exceed": _pj(r[5], {}),
            "abstained": bool(r[6]) if r[6] is not None else False,
        })
    return out


def _notch_magnitudes(notches: Any) -> list[float]:
    """|delta_sigma| for each notch in a seat's notches_json (list of
    {driver, delta_sigma, ...}). Robust to malformed rows."""
    out: list[float] = []
    if not isinstance(notches, list):
        return out
    for n in notches:
        if not isinstance(n, dict):
            continue
        ds = _fnum(n.get("delta_sigma"))
        if ds is not None:
            out.append(abs(ds))
    return out


def _seat_mean_pexceed(pex: Any) -> float | None:
    """Mean of a seat's per-driver p_exceed probabilities (the seat's aggregate
    stated exceed confidence). None if empty/malformed."""
    if not isinstance(pex, dict) or not pex:
        return None
    vals = [_fnum(v) for v in pex.values()]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return sum(vals) / len(vals)


def run_seat_calibration(conn, *, region: str = "us", lookback_days: int = 14) -> dict:
    """Per-seat process instrumentation (works pre-resolution) + outcome
    reliability (dormant until the 365d horizon resolves). Read-only. Never
    raises.

    PROCESS (A) — from forecast_seat_outputs over the window, per seat_id:
      abstention_rate, mean_abs_notch, outlier_rate (how often the seat casts the
      single most-extreme |notch| on a (symbol, run_ts, driver) vs the seat
      median for that driver-instance). Surfaces a systematically aggressive /
      contrarian seat before any outcome resolves.

    OUTCOME (B) — join usable seat rows to RESOLVED price_quantiles ledger rows on
      (symbol, region, run_ts); realized 'up' = realized price > spot_at_publish.
      Per seat: reliability (mean stated exceed prob vs realized up-rate) + Brier.
      Returns n_resolved; below the floor a per-seat 'insufficient_resolved'.

    ALERT (C) — a mature seat whose realized up-rate is materially worse than its
      stated mean exceed confidence is flagged overconfident."""
    min_outputs = _envi("XE_MON_SEAT_MIN_OUTPUTS", 5)
    outlier_alert_frac = _envf("XE_MON_SEAT_OUTLIER_FRAC", 0.60)
    min_resolved = _envi("XE_MON_SEAT_MIN_RESOLVED", 20)
    overconf_gap = _envf("XE_MON_SEAT_OVERCONF_GAP", 0.20)

    seats = _recent_seat_outputs(conn, region, lookback_days)
    report: dict[str, Any] = {
        "ok": True, "monitor": "seat_calibration", "region": region,
        "lookback_days": lookback_days, "alert": False, "alert_reasons": [],
        "per_seat": {}, "n": 0,
        "thresholds": {"min_outputs": min_outputs,
                       "outlier_frac": outlier_alert_frac,
                       "min_resolved": min_resolved,
                       "overconf_gap": overconf_gap},
    }
    if not seats:
        report["note"] = "no_seat_outputs"  # XE_SEATS_ENABLED likely off
        return report

    # ── PROCESS (A) — accumulate per-seat process stats + per driver-instance
    #    extremeness. A "driver-instance" = one (symbol, run_ts, driver): the set
    #    of seats that graded the same driver on the same pack.
    per_seat: dict[str, dict] = {}
    # {(symbol, run_ts, driver): [(seat_id, |notch|), ...]}
    instances: dict[tuple, list[tuple[str, float]]] = {}

    for s in seats:
        sid = s["seat_id"]
        st = per_seat.setdefault(sid, {
            "n_outputs": 0, "n_abstained": 0,
            "_notch_mags": [], "_outlier_hits": 0, "_outlier_eligible": 0,
        })
        st["n_outputs"] += 1
        if s["abstained"]:
            st["n_abstained"] += 1
            continue  # abstained seats cast no notches — skip magnitude/outlier
        # per-driver notch magnitude → feed both the seat's mean|notch| and the
        # driver-instance extremeness map
        by_driver: dict[str, float] = {}
        if isinstance(s["notches"], list):
            for nch in s["notches"]:
                if not isinstance(nch, dict):
                    continue
                drv = nch.get("driver")
                ds = _fnum(nch.get("delta_sigma"))
                if drv is None or ds is None:
                    continue
                mag = abs(ds)
                st["_notch_mags"].append(mag)
                # keep the max |notch| this seat placed on this driver
                if drv not in by_driver or mag > by_driver[drv]:
                    by_driver[drv] = mag
        for drv, mag in by_driver.items():
            key = (s["symbol"], s["run_ts"], drv)
            instances.setdefault(key, []).append((sid, mag))

    # outlier rate: for each driver-instance graded by ≥2 seats, the seat with the
    # strictly-max |notch| (unique max only) is the extreme vote → outlier hit.
    for key, votes in instances.items():
        if len(votes) < 2:
            continue
        mags = [m for _, m in votes]
        mx = max(mags)
        extreme = [sid for sid, m in votes if m >= mx - 1e-9]
        for sid, _ in votes:
            per_seat[sid]["_outlier_eligible"] += 1
        if len(extreme) == 1:  # a UNIQUE most-extreme vote
            per_seat[extreme[0]]["_outlier_hits"] += 1

    # ── OUTCOME (B) — resolved price_quantiles ledger rows in the window, keyed by
    #    (symbol, run_ts) → realized up-move. Dormant during burn-in (0 resolved).
    resolved_up: dict[tuple, bool] = {}
    n_resolved_total = 0
    try:
        with conn.begin_nested():
            lrows = conn.execute(text(
                "SELECT fl.symbol, fl.run_ts, fl.spot_at_publish, fl.resolve_at, "
                "       fl.region "
                "FROM forecast_ledger fl "
                "WHERE fl.model_version = :mv AND fl.object_type = :ot "
                "  AND fl.horizon_days = :hz AND fl.region = :reg "
                "  AND fl.resolved_at IS NOT NULL "
                "  AND fl.spot_at_publish IS NOT NULL"
            ), {"mv": MODEL_VERSION, "ot": _OBJECT_TYPE, "hz": _HORIZON_DAYS,
                "reg": region}).fetchall()
        for lr in lrows:
            sym, rts, spot, resolve_at, reg = lr[0], lr[1], lr[2], lr[3], lr[4]
            sp = _fnum(spot)
            if not sp or sp <= 0:
                continue
            realized = common.px_on_or_before(conn, sym, reg, resolve_at)
            rp = _fnum(realized)
            if rp is None:
                continue
            resolved_up[(sym, rts)] = rp > sp
            n_resolved_total += 1
    except Exception as e:
        log.debug("run_seat_calibration outcome read failed: %s", e)

    # per-seat reliability: mean stated exceed prob vs realized up-rate, on the
    # subset of the seat's usable outputs whose (symbol, run_ts) resolved.
    seat_outcomes: dict[str, dict] = {}
    for s in seats:
        if s["abstained"]:
            continue
        key = (s["symbol"], s["run_ts"])
        if key not in resolved_up:
            continue
        p = _seat_mean_pexceed(s["p_exceed"])
        if p is None:
            continue
        up = 1.0 if resolved_up[key] else 0.0
        so = seat_outcomes.setdefault(s["seat_id"],
                                      {"n": 0, "sum_p": 0.0, "sum_up": 0.0,
                                       "sum_brier": 0.0})
        so["n"] += 1
        so["sum_p"] += p
        so["sum_up"] += up
        so["sum_brier"] += (p - up) ** 2

    # ── assemble per-seat report + alerts
    reasons: list[str] = []
    for sid, st in per_seat.items():
        n_out = st["n_outputs"]
        abst_rate = (st["n_abstained"] / n_out) if n_out else None
        mags = st["_notch_mags"]
        mean_abs_notch = (sum(mags) / len(mags)) if mags else 0.0
        elig = st["_outlier_eligible"]
        outlier_rate = (st["_outlier_hits"] / elig) if elig else None
        entry: dict[str, Any] = {
            "n_outputs": n_out,
            "abstention_rate": round(abst_rate, 4) if abst_rate is not None else None,
            "mean_abs_notch": round(mean_abs_notch, 4),
            "outlier_rate": round(outlier_rate, 4) if outlier_rate is not None else None,
            "outlier_eligible": elig,
        }

        # OUTCOME layer (dormant until resolved)
        so = seat_outcomes.get(sid)
        n_res = so["n"] if so else 0
        if n_res < min_resolved:
            entry["outcome"] = "insufficient_resolved"
            entry["n_resolved"] = n_res
        else:
            stated = so["sum_p"] / n_res
            realized = so["sum_up"] / n_res
            brier = so["sum_brier"] / n_res
            entry["n_resolved"] = n_res
            entry["stated_confidence"] = round(stated, 4)
            entry["realized_reliability"] = round(realized, 4)
            entry["brier"] = round(brier, 4)
            entry["calibration_gap"] = round(stated - realized, 4)
            # OVERCONFIDENCE (C): stated exceed prob materially exceeds realized
            if n_out >= min_outputs and (stated - realized) > overconf_gap:
                reasons.append(
                    f"seat_overconfident[{sid}]: stated exceed {stated:.0%} vs "
                    f"realized up {realized:.0%} (gap {stated - realized:+.0%} > "
                    f"{overconf_gap:.0%}, n={n_res})")

        # PROCESS alert: a seat that is the unique-extreme vote most of the time
        if (n_out >= min_outputs and outlier_rate is not None
                and elig >= min_outputs and outlier_rate > outlier_alert_frac):
            reasons.append(
                f"seat_outlier[{sid}]: most-extreme driver vote {outlier_rate:.0%} "
                f"of the time (> {outlier_alert_frac:.0%}, n={elig}) — "
                "systematically aggressive/contrarian")

        report["per_seat"][sid] = entry

    report["n"] = sum(v["n_outputs"] for v in report["per_seat"].values())
    report["n_seats"] = len(report["per_seat"])
    report["n_resolved_ledger"] = n_resolved_total
    if n_resolved_total < min_resolved:
        report["outcome_note"] = "insufficient_resolved"
    report["alert"] = bool(reasons)
    report["alert_reasons"] = reasons
    return report


# ---------------------------------------------------------------------------
# Persistence + orchestration
# ---------------------------------------------------------------------------

def _persist_monitor_run(conn, report: dict) -> bool:
    """Write one expectations_monitor_runs snapshot. Savepoint-wrapped; bool-safe.
    Returns True on write. Never raises."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    rj_ph = ":rj" if is_sqlite else "CAST(:rj AS jsonb)"
    params = {
        "rts": datetime.now(timezone.utc).isoformat(),
        "mon": report.get("monitor", "unknown"),
        "mv": MODEL_VERSION, "reg": report.get("region", "us"),
        "hz": _HORIZON_DAYS,
        "n": int(report.get("n") or report.get("n_resolved") or 0),
        "alert": bool(report.get("alert", False)),
        "rj": json.dumps(report, default=str),
    }
    try:
        with conn.begin_nested():
            conn.execute(text(f"""
                INSERT INTO expectations_monitor_runs
                  (run_ts, monitor, model_version, region, horizon_days, n,
                   alert, report_json)
                VALUES (:rts, :mon, :mv, :reg, :hz, :n, :alert, {rj_ph})
            """), params)
        return True
    except Exception as e:
        log.warning("_persist_monitor_run(%s) failed: %s", report.get("monitor"), e)
        return False


def run_all_monitors(region: str = "us", *, conn=None, lookback_days: int = 14,
                     persist: bool | None = None) -> dict:
    """Run all four monitors, optionally persist a snapshot per monitor, and
    return the combined report. `persist` defaults to XE_MONITORS_ENABLED (the
    cron path); pass persist=False for a read-only manual run. Never raises.

    Watch `snapshots_written` vs 4 — a silent 0 with the flag on is the Postgres
    write-failure signature."""
    do_persist = _monitors_enabled() if persist is None else bool(persist)
    result: dict[str, Any] = {"ok": True, "region": region, "persist": do_persist,
                              "monitors": {}, "alerts": [], "snapshots_written": 0}
    own = conn is None
    try:
        if own:
            conn = get_engine().connect()
    except Exception as e:
        log.warning("run_all_monitors connect failed: %s", e)
        return {"ok": False, "error": str(e)}
    try:
        monitors = [
            ("anchor_alarm", lambda: run_anchor_alarm(conn, region=region, lookback_days=lookback_days)),
            ("entropy_floor", lambda: run_entropy_floor(conn, region=region, lookback_days=lookback_days)),
            ("coverage_autopilot", lambda: run_coverage_autopilot(conn, region=region)),
            ("seat_calibration", lambda: run_seat_calibration(conn, region=region, lookback_days=lookback_days)),
        ]
        written = 0
        for name, fn in monitors:
            try:
                rep = fn()
            except Exception as e:
                log.warning("run_all_monitors %s failed: %s", name, e)
                rep = {"ok": False, "monitor": name, "error": str(e), "alert": False}
            rep.setdefault("region", region)
            result["monitors"][name] = rep
            if rep.get("alert"):
                result["alerts"].append({"monitor": name,
                                         "reasons": rep.get("alert_reasons")})
            if do_persist:
                if _persist_monitor_run(conn, rep):
                    written += 1
        if do_persist:
            try:
                conn.commit()
            except Exception:
                pass
        result["snapshots_written"] = written
        result["n_alerts"] = len(result["alerts"])
        return result
    except Exception as e:
        log.exception("run_all_monitors failed: %s", e)
        return {"ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
