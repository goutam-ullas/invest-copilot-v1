# app/engines/expectations/baselines.py
"""Versioned, immutable baseline forecasters for the forecast ledger.

Four frozen baselines (PR-0.2). Each writes its own forecast_ledger rows so
it is scored by the exact same resolver as every real engine — the "vs the
Street" comparison then runs continuously for free:

  baseline:uniform:v1    know-nothing 0.2-uniform sector-relative quintiles
  baseline:consensus:v1  price quantiles implied by the sell-side PT mean
                         ± the historical sell-side error SD (frozen prior)
  baseline:naive:v1      random-walk: p50 = spot, band = idio-vol × √horizon
  baseline:revmom:v1     uniform quintiles tilted by 90d EPS revision momentum

IMMUTABILITY RULE: the constants below are part of each baseline's version
string. Changing any of them requires bumping the corresponding :vN — never
edit in place, or historical scores stop being comparable.

Flag-gated (XE_BASELINES_ENABLED, default off). Entry point returns
{"ok": bool, ...} and never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from . import common
from . import scoring

log = logging.getLogger(__name__)

MV_UNIFORM = "baseline:uniform:v1"
MV_CONSENSUS = "baseline:consensus:v1"
MV_NAIVE = "baseline:naive:v1"
MV_REVMOM = "baseline:revmom:v1"

# Frozen v1 constants (see IMMUTABILITY RULE above).
# Sell-side 12m price-target MAE runs 39–45% with +15pp optimism bias
# (Bradshaw et al.); σ=0.35 is the conservative error-SD prior used to dress
# the PT mean into a distribution.
CONSENSUS_PT_SIGMA_12M = 0.35
# Max probability shift applied to the top/bottom quintile by the
# revision-momentum tilt.
REVMOM_MAX_SHIFT = 0.08
# Revision momentum → shift scaling (tilt of ±50% eps change maxes the shift).
REVMOM_SHIFT_GAIN = 0.16

# horizon_days is CALENDAR days everywhere in the ledger (see common.py's
# UNITS CONVENTION). 12 months = 365 calendar days ≈ 252 trading days.
_TRADING_DAYS_12M = 252
_CALENDAR_DAYS_12M = 365.0


def _flag_enabled() -> bool:
    return os.getenv("XE_BASELINES_ENABLED", "0").lower() in ("1", "true", "yes")


def _horizons() -> list[int]:
    # Calendar-day publish horizons: quarter / half / year.
    raw = os.getenv("XE_BASELINE_HORIZONS", "91,182,365")
    out = []
    for tok in raw.split(","):
        try:
            v = int(tok.strip())
        except ValueError:
            continue
        if v > 0:
            out.append(v)
    return out or [91, 182, 365]


# ---------------------------------------------------------------------------
# Payload constructors (pure — reused by the resolver for the analytic
# baseline-comparison columns)
# ---------------------------------------------------------------------------

def build_uniform_quintiles(benchmark: str = "SPY") -> dict[str, Any]:
    return {
        "probs": [0.2, 0.2, 0.2, 0.2, 0.2],
        "benchmark": benchmark,
        "breakpoints": list(scoring.DEFAULT_QUINTILE_BREAKPOINTS),
    }


def build_consensus_quantiles(spot: float, target_mean: float,
                              horizon_days: int) -> dict[str, Any] | None:
    """PT mean interpolated to the horizon, dressed with the frozen error SD.

    The sell-side PT is a 12-month forecast; horizon_days is CALENDAR days,
    so both the drift and the error SD scale by horizon_days/365."""
    if not spot or spot <= 0 or not target_mean or target_mean <= 0:
        return None
    frac = float(horizon_days) / _CALENDAR_DAYS_12M
    mu_ret = (target_mean / spot - 1.0) * frac
    sigma_ret = CONSENSUS_PT_SIGMA_12M * (frac ** 0.5)
    q = scoring.normal_quantiles(spot * (1.0 + mu_ret), spot * sigma_ret)
    return {"quantiles": q, "basis": "sell_side_pt_mean",
            "pt_mean": target_mean, "sigma_12m": CONSENSUS_PT_SIGMA_12M}


def build_naive_quantiles(spot: float, idio_vol_daily: float | None,
                          horizon_days: int) -> dict[str, Any] | None:
    """Random walk centered on spot with an idio-vol band. Falls back to a
    25% annualized vol prior when the symbol's own vol is unavailable."""
    if not spot or spot <= 0:
        return None
    iv = idio_vol_daily if (idio_vol_daily and idio_vol_daily > 0) else 0.25 / (_TRADING_DAYS_12M ** 0.5)
    # calendar horizon → trading days (×252/365): daily vol compounds over
    # trading days, while horizon_days is calendar days per the convention.
    trading_days = max(1.0, float(horizon_days) * _TRADING_DAYS_12M / _CALENDAR_DAYS_12M)
    sigma_ret = iv * (trading_days ** 0.5)
    q = scoring.normal_quantiles(spot, spot * sigma_ret)
    return {"quantiles": q, "basis": "random_walk_idio_vol",
            "idio_vol_daily": iv}


def build_revmom_quintiles(momentum: float, benchmark: str = "SPY") -> dict[str, Any]:
    """Uniform quintiles with mass shifted toward the momentum direction."""
    shift = max(-REVMOM_MAX_SHIFT, min(REVMOM_MAX_SHIFT, float(momentum) * REVMOM_SHIFT_GAIN))
    probs = [0.2 - shift, 0.2 - shift / 2.0, 0.2, 0.2 + shift / 2.0, 0.2 + shift]
    total = sum(probs)
    probs = [max(0.01, p) / total for p in probs]
    # renormalize after the floor
    total = sum(probs)
    probs = [p / total for p in probs]
    return {
        "probs": probs,
        "benchmark": benchmark,
        "breakpoints": list(scoring.DEFAULT_QUINTILE_BREAKPOINTS),
        "revision_momentum_90d": float(momentum),
    }


# ---------------------------------------------------------------------------
# Publication
# ---------------------------------------------------------------------------

def publish_baselines(symbols: list[str], region: str = "us",
                      horizons: list[int] | None = None) -> dict[str, Any]:
    """Write today's baseline forecast rows for `symbols` × horizons.

    Idempotent per (symbol, baseline, object_type, horizon, day) — re-running
    the same day writes nothing new. Never raises.
    """
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    hzs = horizons or _horizons()
    now = datetime.now(timezone.utc)
    written = 0
    skipped = 0
    try:
        eng = common.get_engine()
        with eng.connect() as conn:
            for raw_sym in symbols:
                sym = (raw_sym or "").strip().upper()
                if not sym:
                    continue
                spot = common.px_on_or_before(conn, sym, region, now, max_stale_days=10)
                if not spot:
                    skipped += 1
                    continue
                iv = common.idio_vol_daily(conn, sym, region, now)
                snap = common.consensus_snapshot(conn, sym, region, now)
                momentum = common.revision_momentum_90d(conn, sym, region, now)

                for hz in hzs:
                    resolve_at = now + timedelta(days=hz)
                    plans: list[tuple[str, str, dict | None]] = [
                        (MV_UNIFORM, "rel_return_quintiles", build_uniform_quintiles()),
                        (MV_CONSENSUS, "price_quantiles",
                         build_consensus_quantiles(spot, (snap or {}).get("target_mean"), hz)),
                        (MV_NAIVE, "price_quantiles", build_naive_quantiles(spot, iv, hz)),
                        (MV_REVMOM, "rel_return_quintiles",
                         build_revmom_quintiles(momentum) if momentum is not None else None),
                    ]
                    for mv, object_type, payload in plans:
                        if payload is None:
                            continue
                        if common.ledger_row_exists(
                            conn, symbol=sym, region=region, model_version=mv,
                            object_type=object_type, horizon_days=hz, since=now,
                        ):
                            continue
                        if common.insert_ledger_row(
                            conn, symbol=sym, region=region, run_ts=now,
                            model_version=mv, object_type=object_type,
                            payload=payload, horizon_days=hz, resolve_at=resolve_at,
                            consensus_snapshot_json=snap or None,
                            spot_at_publish=spot, idio_vol_at_publish=iv,
                        ):
                            written += 1
            conn.commit()
        return {"ok": True, "symbols": len(symbols), "rows_written": written,
                "symbols_skipped_no_price": skipped, "horizons": hzs}
    except Exception as e:
        log.exception("publish_baselines failed: %s", e)
        return {"ok": False, "error": str(e)}
