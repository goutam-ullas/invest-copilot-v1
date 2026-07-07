# app/engines/expectations/interval_calibration.py
"""Expectations Engine Phase 3 (PR-3.4) — interval calibration.

Two calibration operations applied to the aggregated distribution before it is
published, both DELIBERATELY UNDERCONFIDENT at cold-start and MATURING LIVE as
the forecast_ledger accrues resolved outcomes:

  1. PROBABILITY CALIBRATION (isotonic map).
     A raw model probability (e.g. P(beat sector) → conviction) is mapped through
     an isotonic (monotone) calibration map lifted from eval_calibration's SHRUNK
     bins (the same shrinkage-toward-prior bin machinery already proven for the
     recommendation-confidence eval). COLD-START (no resolved outcomes yet): the
     raw probability is LOGIT-SHRUNK toward the scenario_prior baseline by
     ~0.65 — i.e. we keep only ~35% of the model's distance from the baseline,
     deliberately UNDERCONFIDENT day one. As bins mature the isotonic map
     replaces the shrink.

  2. INTERVAL WIDENING.
     The fair-value p10↔p90 band is WIDENED by a multiplier around p50. COLD-START
     multiplier = 1.4× (deliberately wide). The coverage autopilot (Phase 5.3)
     will drive this toward the value that yields 75-85% empirical P10-P90
     coverage; until then it stays 1.4×.

Neither operation NARROWS at cold-start — both only ADD uncertainty. This is the
"calibration matures live" posture: publish underconfident numbers, let the
ledger earn the right to sharpen them.

Reads interval_calibration_maps (mig 0216) when present; otherwise the cold-start
constants apply. Never raises; pure functions + safe reads.
"""
from __future__ import annotations

import json
import logging
import math
import os
from typing import Any

from sqlalchemy import text

from ...db import get_engine
from . import base_rate_engine as bre

log = logging.getLogger(__name__)

# ── Cold-start constants (the deliberately-underconfident defaults) ─────────

def _cold_start_logit_shrink() -> float:
    """Fraction of the model's logit-distance from the baseline to KEEP at
    cold-start. 0.65 keeps ~65% and shrinks the rest toward the baseline — wait,
    the spec says "logit-shrink ~0.65 toward the scenario_prior baseline": we
    KEEP 0.65 of the distance and pull 0.35 toward baseline. (An underconfident
    map: |calibrated logit| < |raw logit|.)"""
    try:
        return _clamp(float(os.getenv("XE_CAL_LOGIT_SHRINK", "0.65")), 0.0, 1.0)
    except Exception:
        return 0.65


def _cold_start_widen_mult() -> float:
    """Cold-start interval-widening multiplier on the p10↔p90 half-band around
    p50. 1.4 = deliberately wide (matures toward the coverage-autopilot target)."""
    try:
        return max(1.0, float(os.getenv("XE_CAL_WIDEN_MULT", "1.4")))
    except Exception:
        return 1.4


def _mature_widen_mult() -> float:
    """The widening multiplier written for a MATURE map — relaxed from the
    cold-start 1.4× toward ~1.1× as a starting point once the isotonic bins carry
    the calibration. The coverage autopilot (Phase 5.3) tunes it from here toward
    the 75-85% P10-P90 coverage target. Never below 1.0 (never narrows)."""
    try:
        return max(1.0, float(os.getenv("XE_CAL_MATURE_WIDEN_MULT", "1.1")))
    except Exception:
        return 1.1


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _logit(p: float) -> float:
    p = _clamp(p, 1e-4, 1.0 - 1e-4)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-_clamp(x, -50.0, 50.0)))


# ---------------------------------------------------------------------------
# Load the (possibly absent) calibration map for a cell
# ---------------------------------------------------------------------------

def load_map(sector: str | None, horizon_days: int = 365,
             object_type: str = "price_quantiles", conn=None) -> dict:
    """Return the calibration map for a (object, sector, horizon) cell:
      {is_cold_start, widen_mult, logit_shrink, isotonic: [...], n_resolved}
    When no row exists → the cold-start defaults (widen 1.4, shrink 0.65, no
    isotonic bins). Falls back sector→'ALL'. Never raises."""
    cold = {
        "is_cold_start": True,
        "widen_mult": _cold_start_widen_mult(),
        "logit_shrink": _cold_start_logit_shrink(),
        "isotonic": [],
        "n_resolved": 0,
    }
    sec = bre.norm_sector(sector) if sector else "ALL"
    own = conn is None
    if own:
        try:
            conn = get_engine().connect()
        except Exception:
            return cold
    try:
        row = None
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT isotonic_json, widen_mult, logit_shrink, n_resolved, "
                "       is_cold_start, sector "
                "FROM interval_calibration_maps "
                "WHERE object_type = :ot AND horizon_days = :hz "
                "  AND sector IN (:sec, 'ALL') "
                "ORDER BY CASE WHEN sector = :sec THEN 0 ELSE 1 END LIMIT 1"
            ), {"ot": object_type, "hz": int(horizon_days), "sec": sec}).fetchone()
        if not row:
            return cold
        iso = row[0]
        if isinstance(iso, str):
            try:
                iso = json.loads(iso)
            except json.JSONDecodeError:
                iso = []
        n_res = int(row[3] or 0)
        return {
            "is_cold_start": bool(row[4]) if row[4] is not None else (n_res == 0),
            "widen_mult": float(row[1]) if row[1] is not None else _cold_start_widen_mult(),
            "logit_shrink": float(row[2]) if row[2] is not None else _cold_start_logit_shrink(),
            "isotonic": iso if isinstance(iso, list) else [],
            "n_resolved": n_res,
        }
    except Exception as e:
        log.debug("load_map(%s) failed: %s", sector, e)
        return cold
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# PIT as-of map (E0.1) — re-fit the calibration map from ONLY resolutions
# resolved strictly before an anchor, so a historical replay never consumes
# post-anchor calibration state (the interval_calibration_maps table is
# MUTATED in place over time by seed_from_eval_calibration + the coverage
# autopilot — reading it in a PIT replay is a width leak once maps mature).
# ---------------------------------------------------------------------------

# The engine's own ledger rows are the resolution substrate for the as-of
# refit (mirrors expectations_monitors.MODEL_VERSION / the coverage autopilot).
_ASOF_MODEL_VERSION = "expectations_engine:v1"


def _asof_max_price_staleness_days() -> int:
    """Delisted/dropped-coverage guard for the as-of realized-price reads —
    mirrors forecast_resolver.MAX_PRICE_STALENESS_DAYS (14)."""
    try:
        return max(1, int(os.getenv("XE_CAL_ASOF_MAX_STALE_DAYS", "14")))
    except (TypeError, ValueError):
        return 14


def _fit_isotonic_map(rows: list[dict], *, conf_key: str = "confidence",
                      outcome_key: str = "outcome_success") -> dict | None:
    """The SHARED map-fitting machinery (refactor-extracted from
    seed_from_eval_calibration so the PIT as-of loader reuses the exact same
    math). Fits eval_calibration's shrunk-bin isotonic map from resolved
    (confidence, outcome) rows.

    Returns {"iso_bins": [...], "n_samples": int, "is_cold": bool} — or None
    when the fitter itself is unavailable (import failure). A fit failure or a
    below-minimum sample (<20) yields is_cold=True with empty bins, exactly as
    the seeder always behaved. Never raises."""
    try:
        from ..eval_calibration import _fit_bin_calibration
    except Exception as e:
        log.debug("_fit_isotonic_map import failed: %s", e)
        return None
    fit = None
    try:
        fit = _fit_bin_calibration(rows or [], conf_key=conf_key,
                                   outcome_key=outcome_key)
    except Exception as e:
        log.debug("_fit_isotonic_map fit failed: %s", e)
        fit = None
    n_samples = int((fit or {}).get("samples") or 0)
    is_cold = fit is None or n_samples < 20
    iso_bins: list[dict] = []
    if fit and isinstance(fit.get("bins"), list):
        for b in fit["bins"]:
            if b.get("calibrated") is not None:
                iso_bins.append({"lo": b.get("lo"), "hi": b.get("hi"),
                                 "calibrated": b.get("calibrated")})
    return {"iso_bins": iso_bins, "n_samples": n_samples, "is_cold": is_cold}


def _map_from_fit(fit_res: dict | None) -> dict:
    """Build a load_map-shaped map dict from a _fit_isotonic_map result, using
    the SAME mature/cold widen+shrink selection seed_from_eval_calibration
    persists (mature → relaxed widen + bypassed shrink; cold → the
    deliberately-underconfident cold-start defaults)."""
    if fit_res is None or fit_res.get("is_cold", True):
        return {
            "is_cold_start": True,
            "widen_mult": _cold_start_widen_mult(),
            "logit_shrink": _cold_start_logit_shrink(),
            "isotonic": [],
            "n_resolved": int((fit_res or {}).get("n_samples") or 0),
        }
    return {
        "is_cold_start": False,
        "widen_mult": _mature_widen_mult(),
        "logit_shrink": 1.0,  # trust the isotonic map (shrink bypassed anyway)
        "isotonic": list(fit_res.get("iso_bins") or []),
        "n_resolved": int(fit_res.get("n_samples") or 0),
    }


def _asof_resolution_pairs(conn, *, horizon_days: int, object_type: str,
                           as_of: str, region: str = "us",
                           model_version: str = _ASOF_MODEL_VERSION,
                           ) -> tuple[int, list[dict]]:
    """(n_resolution_rows, fit_rows) from the engine's OWN resolved ledger rows
    with fs.resolved_at strictly before `as_of` — the PIT-correct resolution set.

    One resolution row per resolved ledger row (anchored on the coverage_hit
    score, the same row-count definition the coverage autopilot uses). Each fit
    row carries the (confidence, outcome_success) pair the seeder's fitter
    consumes: confidence = the published p_beat_sector_pct (a 0–100 PERCENT in
    the ledger payload → converted to a 0–1 fraction here), outcome_success =
    realized up-move at resolve (realized close > spot_at_publish — the same
    outcome proxy expectations_monitors.run_seat_calibration uses). Price reads
    are at resolve_at < as_of, so they are pre-anchor by construction.

    Savepoint-wrapped; returns (0, []) on any error. Never raises."""
    from . import common

    rows: list = []
    try:
        with conn.begin_nested():
            rows = conn.execute(text(
                "SELECT fl.symbol, fl.region, fl.resolve_at, "
                "       fl.spot_at_publish, fl.payload_json "
                "FROM forecast_scores fs "
                "JOIN forecast_ledger fl ON fl.id = fs.ledger_id "
                "WHERE fs.metric = 'coverage_hit' "
                "  AND fs.resolved_at IS NOT NULL AND fs.resolved_at < :asof "
                "  AND fl.model_version = :mv AND fl.object_type = :ot "
                "  AND fl.horizon_days = :hz AND fl.region = :reg"
            ), {"asof": str(as_of), "mv": model_version, "ot": object_type,
                "hz": int(horizon_days), "reg": region}).fetchall()
    except Exception as e:
        log.debug("_asof_resolution_pairs read failed: %s", e)
        return 0, []

    stale_days = _asof_max_price_staleness_days()
    pairs: list[dict] = []
    for r in rows:
        sym, reg, resolve_at, spot, payload_raw = r[0], r[1], r[2], r[3], r[4]
        try:
            spot_f = float(spot) if spot is not None else None
        except (TypeError, ValueError):
            spot_f = None
        if not spot_f or spot_f <= 0:
            continue
        payload = payload_raw
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = {}
        if not isinstance(payload, dict):
            payload = {}
        # UNIT CONTRACT: p_beat_sector_pct is a 0–100 PERCENT in the ledger
        # payload; the fitter's confidence is a 0–1 FRACTION.
        pb = payload.get("p_beat_sector_pct")
        try:
            conf = float(pb) / 100.0
        except (TypeError, ValueError):
            continue
        if conf < 0.0 or conf > 1.0:
            continue
        realized = None
        try:
            with conn.begin_nested():
                realized = common.px_on_or_before(
                    conn, sym, reg or region, resolve_at,
                    max_stale_days=stale_days)
        except Exception:
            realized = None
        if realized is None:
            continue
        pairs.append({"confidence": conf,
                      "outcome_success": bool(realized > spot_f)})
    return len(rows), pairs


def load_map_asof(sector: str | None, horizon_days: int = 365,
                  object_type: str = "price_quantiles", conn=None,
                  as_of: str | None = None, region: str = "us",
                  model_version: str = _ASOF_MODEL_VERSION) -> dict:
    """PIT-safe variant of load_map for anchored replays (E0.1): RE-FIT the
    calibration map from ONLY resolutions resolved strictly before `as_of`,
    through the SAME fitting machinery the mature seeder path uses
    (_fit_isotonic_map + _map_from_fit). Never reads the (mutated-in-place)
    interval_calibration_maps table.

    Zero pre-anchor resolutions → the cold-start map, identical object shape to
    load_map's cold-start (today's fully-cold world replays byte-identically).

    Notes:
      - resolutions are pooled across sectors ('ALL' granularity), exactly like
        the coverage autopilot / source_scoreboard — forecast_ledger carries no
        sector column yet; `sector` is accepted for signature parity with
        load_map and for when per-sector resolutions land.
      - the path-dependent coverage-autopilot widen_mult nudges are NOT
        replayed (there is no as-of history of them to replay); the as-of map is
        what a seeder refit at `as_of` would have produced — mature maps get the
        seeder's mature widen (XE_CAL_MATURE_WIDEN_MULT), cold maps the
        cold-start widen. Never raises."""
    cold = {
        "is_cold_start": True,
        "widen_mult": _cold_start_widen_mult(),
        "logit_shrink": _cold_start_logit_shrink(),
        "isotonic": [],
        "n_resolved": 0,
    }
    if not as_of:
        # no anchor → this is not a PIT read; behave like the live loader.
        return load_map(sector, horizon_days, object_type=object_type, conn=conn)
    own = conn is None
    if own:
        try:
            conn = get_engine().connect()
        except Exception:
            return cold
    try:
        n_rows, pairs = _asof_resolution_pairs(
            conn, horizon_days=horizon_days, object_type=object_type,
            as_of=as_of, region=region, model_version=model_version)
        if n_rows == 0:
            return cold
        return _map_from_fit(_fit_isotonic_map(pairs))
    except Exception as e:
        log.debug("load_map_asof(%s, as_of=%s) failed: %s", sector, as_of, e)
        return cold
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 1. Probability calibration
# ---------------------------------------------------------------------------

def _apply_isotonic(p: float, bins: list[dict]) -> float | None:
    """Map p through an isotonic bin table (list of {lo, hi, calibrated}),
    mirroring eval_calibration._apply_calibration's bin path. None when no bin
    covers p (caller falls back to the logit-shrink)."""
    if not bins:
        return None
    nearest: list[tuple[float, float]] = []
    for b in bins:
        try:
            lo = float(b.get("lo"))
            hi = float(b.get("hi"))
        except (TypeError, ValueError):
            continue
        cv = b.get("calibrated")
        if cv is not None:
            try:
                nearest.append(((lo + hi) / 2.0, float(cv)))
            except (TypeError, ValueError):
                pass
        if lo <= p < hi and cv is not None:
            try:
                return _clamp(float(cv), 0.0, 1.0)
            except (TypeError, ValueError):
                return None
    if nearest:
        _, best = min(nearest, key=lambda x: abs(x[0] - p))
        return _clamp(best, 0.0, 1.0)
    return None


def calibrate_probability(raw_p: float, *, baseline_p: float = 0.5,
                          cal_map: dict | None = None) -> dict:
    """Calibrate a raw model probability.

      - If the map carries mature isotonic bins → map through them.
      - Else (cold-start) → LOGIT-SHRINK toward the baseline: keep only
        `logit_shrink` of the raw logit-distance from the baseline. This makes
        the published probability deliberately UNDERCONFIDENT (closer to the
        scenario_prior baseline) day one.

    Returns {calibrated, raw, baseline, method, is_cold_start}. Never raises."""
    m = cal_map or {}
    raw_p = _clamp(float(raw_p), 0.0, 1.0)
    base = _clamp(float(baseline_p), 0.0, 1.0)
    bins = m.get("isotonic") or []
    if bins and not m.get("is_cold_start", True):
        iso = _apply_isotonic(raw_p, bins)
        if iso is not None:
            return {"calibrated": round(iso, 4), "raw": round(raw_p, 4),
                    "baseline": round(base, 4), "method": "isotonic",
                    "is_cold_start": False}
    # cold-start logit shrink toward the baseline
    keep = m.get("logit_shrink", _cold_start_logit_shrink())
    try:
        keep = _clamp(float(keep), 0.0, 1.0)
    except (TypeError, ValueError):
        keep = _cold_start_logit_shrink()
    lr = _logit(raw_p)
    lb = _logit(base)
    lc = lb + keep * (lr - lb)
    cal = _sigmoid(lc)
    return {"calibrated": round(cal, 4), "raw": round(raw_p, 4),
            "baseline": round(base, 4), "method": "logit_shrink",
            "is_cold_start": True, "logit_shrink": keep}


# ---------------------------------------------------------------------------
# 2. Interval widening
# ---------------------------------------------------------------------------

def widen_quantiles(quantiles: dict, *, widen_mult: float | None = None,
                    cal_map: dict | None = None) -> dict:
    """Widen the p10↔p90 (and p25↔p75) band around p50 by `widen_mult` (>=1.0).
    Never narrows (mult clamped to >=1.0). p50 is FIXED (widening is symmetric in
    log-return space around the median so a positive fair value stays positive).
    Returns a NEW quantile dict; leaves p50 unchanged. Never raises."""
    q = dict(quantiles or {})
    p50 = q.get("p50")
    if p50 is None or p50 <= 0:
        return q
    mult = widen_mult
    if mult is None:
        mult = (cal_map or {}).get("widen_mult", _cold_start_widen_mult())
    try:
        mult = max(1.0, float(mult))
    except (TypeError, ValueError):
        mult = _cold_start_widen_mult()
    if abs(mult - 1.0) < 1e-9:
        return q
    out = dict(q)
    # widen multiplicatively around p50 in RATIO space so a p10=0.5×p50 becomes
    # 0.5^mult × p50 — keeps the band positive and scale-appropriate.
    for k in ("p10", "p25", "p75", "p90"):
        v = q.get(k)
        if v is None or v <= 0:
            continue
        ratio = v / p50
        widened = p50 * (ratio ** mult)
        out[k] = round(max(0.01, widened), 4)
    out["p50"] = p50
    # enforce monotonicity defensively — read the LIVE `out` value of the
    # predecessor (not a pre-mutation snapshot), so a cascading inversion (two
    # adjacent quantiles both out of order after the max(0.01, …) floor) is
    # corrected transitively rather than restoring a value below its already-
    # fixed predecessor.
    order = [k for k in ("p10", "p25", "p50", "p75", "p90") if out.get(k) is not None]
    for i in range(1, len(order)):
        prev_v = out[order[i - 1]]
        if out[order[i]] < prev_v:
            out[order[i]] = prev_v
    return out


# ---------------------------------------------------------------------------
# Seed the calibration map from eval_calibration's shrunk bins (feedback refit)
# ---------------------------------------------------------------------------

def seed_from_eval_calibration(rows: list[dict], *, sector: str = "ALL",
                               horizon_days: int = 365,
                               object_type: str = "price_quantiles",
                               conf_key: str = "confidence",
                               outcome_key: str = "outcome_success",
                               conn=None) -> dict:
    """Fit an isotonic probability map from resolved (confidence, outcome) rows
    using eval_calibration's SHRUNK-bin fitter, and upsert it into
    interval_calibration_maps. This is the LIVE-MATURATION path — called by the
    monthly feedback refit once the ledger has resolved outcomes. Returns
    {ok, written, n, is_cold_start}. Never raises.

    Until this runs with real resolved rows, load_map returns the cold-start
    defaults (underconfident). Below the fitter's minimum sample the map is left
    cold (is_cold_start=True) so the logit-shrink keeps applying."""
    out = {"ok": True, "written": False, "n": len(rows or []),
           "is_cold_start": True}
    # the SHARED fitting machinery (also used by the PIT as-of loader)
    fit_res = _fit_isotonic_map(rows or [], conf_key=conf_key,
                                outcome_key=outcome_key)
    if fit_res is None:
        # fitter unavailable (import failure) — same early return as before
        return out
    n_samples = fit_res["n_samples"]
    is_cold = fit_res["is_cold"]
    iso_bins: list[dict] = fit_res["iso_bins"]

    own = conn is None
    if own:
        try:
            conn = get_engine().connect()
        except Exception:
            return out
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        iso_ph = ":iso" if is_sqlite else "CAST(:iso AS jsonb)"
        # A MATURE map should NOT keep binding the cold-start 1.4× widening / 0.65
        # logit-shrink forever (Angle-A bug: the band would over-widen
        # indefinitely). Once mature, the isotonic bins carry the probability
        # calibration (logit-shrink is bypassed in calibrate_probability), and the
        # widening relaxes toward 1.0 — the coverage autopilot (Phase 5.3) then
        # tunes widen_mult to the 75-85% coverage target from here. Until mature,
        # the cold-start values apply.
        _m = _map_from_fit(fit_res)  # single source of the mature/cold selection
        widen_mult = _m["widen_mult"]
        logit_shrink = _m["logit_shrink"]
        params = {
            "ot": object_type, "sec": sector, "hz": int(horizon_days),
            "iso": json.dumps(iso_bins, default=str),
            "wm": widen_mult,
            "ls": logit_shrink,
            "n": n_samples,
            "cold": bool(is_cold),
        }
        with conn.begin_nested():
            # upsert on the unique cell key
            conn.execute(text(
                "DELETE FROM interval_calibration_maps "
                "WHERE object_type = :ot AND sector = :sec AND horizon_days = :hz"
            ), {"ot": object_type, "sec": sector, "hz": int(horizon_days)})
            conn.execute(text(f"""
                INSERT INTO interval_calibration_maps
                  (object_type, sector, horizon_days, n_resolved, isotonic_json,
                   widen_mult, logit_shrink, is_cold_start)
                VALUES
                  (:ot, :sec, :hz, :n, {iso_ph}, :wm, :ls, :cold)
            """), params)
        if own:
            conn.commit()
        out["written"] = True
        out["is_cold_start"] = bool(is_cold)
    except Exception as e:
        log.warning("seed_from_eval_calibration upsert failed: %s", e)
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return out
