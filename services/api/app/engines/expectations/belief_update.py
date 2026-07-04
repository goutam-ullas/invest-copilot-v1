# app/engines/expectations/belief_update.py
"""Expectations Engine Phase 4 (PR-4.3) — SCOPED BELIEF UPDATES.

Between full engine runs, react to events cheaply and proportionately:

  MAJOR event  (earnings print / fired scenario trigger / new 10-K/10-Q)
      → a FULL run_symbol re-run (the whole 9-seat ensemble). Only a real
        fundamental reset justifies the full spend.

  MINOR event  (small price move / non-severe news / a rating nudge)
      → ONE bounded, LOGGED delta — never a full re-run. Two flavors:
          * a pure PRICE move is DETERMINISTIC: the fundamentals didn't change,
            so the fair-value distribution is unchanged; only the upside / P(beat
            sector) shift because spot moved. No LLM.
          * a NEWS/guidance nudge is ONE bounded Haiku call proposing a single
            driver notch delta (capped ±XE_BELIEF_MAX_NOTCHES), applied on top of
            the deterministic prior spine and re-priced through the MC. No seats,
            no narrator — a fraction of a full run's cost.

Every decision — including `full_rerun` and `noop` — is written to belief_updates
so the GJP-style frequent-small-update cadence and the cost saving are auditable.

This is Philip Tetlock's GJP lesson operationalized: many small, bounded updates
beat occasional large ones — and it slashes cost. Ship-dark behind
XE_BELIEF_UPDATE_ENABLED (default 0). Engine contract: returns {"ok": bool,...};
never raises.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine
from . import common

log = logging.getLogger(__name__)

MODEL_VERSION = "expectations_engine:v1"

# Event → classification. MAJOR resets the whole belief; MINOR gets a scoped delta.
_MAJOR_EVENTS = {"earnings", "trigger_fired", "new_filing", "10-K", "10-Q"}
_MINOR_EVENTS = {"price_move", "news", "rating", "guidance", "estimate_revision"}

# The drivers a scoped news delta may nudge (mirror the aggregator DRIVERS).
_DRIVERS = ("growth_y1", "growth_2_5", "margin", "terminal")
# param path for each driver in the prior object (mean, sd) keys.
_DRIVER_PARAM = {
    "growth_y1": ("growth_y1", "mean", "sd"),
    "growth_2_5": ("growth_2_5", "mean", "sd"),
    "margin": ("margin", "mstar_mean", "mstar_sd"),
    "terminal": ("terminal", "g_mean", "g_sd"),
}
_NOTCH_SIGMA = 0.25


def _enabled() -> bool:
    return os.getenv("XE_BELIEF_UPDATE_ENABLED", "0").lower() in ("1", "true", "yes")


def _model() -> str:
    return os.getenv("XE_BELIEF_UPDATE_MODEL", "claude-haiku-4-5-20251001")


def _max_notches() -> int:
    try:
        return max(1, int(os.getenv("XE_BELIEF_MAX_NOTCHES", "2")))
    except ValueError:
        return 2


def classify_event(event_type: str, *, magnitude: float | None = None) -> str:
    """Classify an event as 'major' (→ full re-run) or 'minor' (→ scoped delta).
    A price move ≥ the full-rerun threshold (default 15%) is escalated to major —
    a large gap is a regime signal, not a nudge. Never raises."""
    et = (event_type or "").strip().lower()
    if et in _MAJOR_EVENTS:
        return "major"
    if et == "price_move" and magnitude is not None:
        try:
            if abs(float(magnitude)) >= float(os.getenv("XE_BELIEF_MAJOR_PRICE_MOVE", "0.15")):
                return "major"
        except (TypeError, ValueError):
            pass
    if et in _MINOR_EVENTS:
        return "minor"
    # unknown event types default to minor (bounded, cheap, logged)
    return "minor"


# ---------------------------------------------------------------------------
# Reads: the last published distribution for a symbol
# ---------------------------------------------------------------------------

def _latest_distribution(conn, symbol: str, region: str) -> dict | None:
    """The freshest expectations-engine forecast_distributions row (p50 + spot +
    quantiles). Savepoint-wrapped. Returns None on miss."""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT run_ts, spot, fv_p10, fv_p50, fv_p90 "
                "FROM forecast_distributions "
                "WHERE symbol = :s AND region = :r AND model_version = :mv "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region, "mv": MODEL_VERSION}).fetchone()
        if not row:
            return None
        return {"run_ts": row[0], "spot": row[1], "p10": row[2],
                "p50": row[3], "p90": row[4]}
    except Exception as e:
        log.debug("_latest_distribution(%s) miss: %s", symbol, e)
        return None


def _current_spot(conn, symbol: str, region: str) -> float | None:
    """Latest close for the symbol. Savepoint-wrapped. None on miss."""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT close FROM market_price_daily "
                "WHERE symbol = :s AND region = :r "
                "ORDER BY ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
        if row and row[0]:
            return float(row[0])
    except Exception as e:
        log.debug("_current_spot(%s) miss: %s", symbol, e)
    return None


# ---------------------------------------------------------------------------
# The bounded delta call (Haiku) — proposes ONE driver notch shift
# ---------------------------------------------------------------------------

_DELTA_SCHEMA: dict[str, Any] = {
    "driver": "one of: growth_y1, growth_2_5, margin, terminal — the single "
              "driver this news most affects, or 'none' if it changes no "
              "fundamental driver",
    "direction": "one of: up, down, none — the direction of the change",
    "magnitude_notches": "integer 0 to 2 — how many 0.25-sigma notches to shift "
                         "the driver (0 = no material change; 2 = a clear, "
                         "material change). Be conservative.",
    "rationale": "one short sentence, no numbers, naming the driver and why",
}

_DELTA_SYSTEM = (
    "You are updating ONE fundamental driver of a company valuation in response "
    "to a small piece of news, between full analyses. Propose at most a small, "
    "bounded nudge to a SINGLE driver. Do NOT restate the whole thesis. Do NOT "
    "output any price, target, or valuation number. If the news is immaterial to "
    "the long-run drivers, return driver='none', direction='none', "
    "magnitude_notches=0. Be conservative: most news does not move a driver."
)


def _bounded_delta(symbol: str, event_text: str, model: str) -> dict:
    """One Haiku call → a bounded {driver, direction, magnitude_notches,
    rationale}. Validator clamps magnitude to [0, max_notches] and driver to the
    known set; anything else → a no-op delta. Never raises."""
    out = {"driver": "none", "direction": "none", "notches": 0, "rationale": "",
           "model": model}
    try:
        from ...integrations.openai_llm import complete_json
        raw = complete_json(
            "expectations_belief_update",
            system=_DELTA_SYSTEM,
            user=f"SYMBOL: {symbol}\nNEWS: {event_text}\n\nPropose the bounded "
                 "single-driver nudge.",
            schema_hint=_DELTA_SCHEMA,
            model=model,
        )
    except Exception as e:
        log.warning("_bounded_delta(%s) LLM failed: %s", symbol, e)
        return out
    if not isinstance(raw, dict):
        return out
    driver = str(raw.get("driver") or "none").strip()
    direction = str(raw.get("direction") or "none").strip().lower()
    try:
        mag = int(raw.get("magnitude_notches") or 0)
    except (TypeError, ValueError):
        mag = 0
    mag = max(0, min(_max_notches(), mag))  # bounded — the load-bearing clamp
    if driver not in _DRIVERS or direction not in ("up", "down") or mag == 0:
        return out
    signed = mag if direction == "up" else -mag
    out.update({"driver": driver, "direction": direction, "notches": signed,
                "rationale": str(raw.get("rationale") or "")[:300]})
    return out


# ---------------------------------------------------------------------------
# Apply a scoped delta → a re-priced fair value (deterministic MC, no seats)
# ---------------------------------------------------------------------------

def _reprice_with_delta(conn, symbol: str, region: str, delta: dict,
                        seed: int) -> dict | None:
    """Re-derive the deterministic prior spine (no LLM), nudge ONE driver mean by
    the bounded notch delta, and re-run the MC DCF for a fresh p50. Returns
    {p50, prev_p50, prior_p50} or None on any failure (caller degrades to
    logging the decision without a repriced number)."""
    try:
        from . import prior_assembler
        from ..forward_model import run_dcf_distribution
        pd = prior_assembler.build_distribution(symbol, region, conn=conn, seed=seed)
        if not pd.get("ok") or not pd.get("invertible"):
            return None
        prior = pd.get("prior")
        prior_p50 = ((pd.get("fair_value") or {}).get("quantiles") or {}).get("p50")
        drv = delta.get("driver")
        notches = delta.get("notches") or 0
        if drv not in _DRIVER_PARAM or not notches:
            return {"p50": prior_p50, "prior_p50": prior_p50}
        pkey, mean_k, sd_k = _DRIVER_PARAM[drv]
        params = (prior.get("params") or {})
        pblock = params.get(pkey) or {}
        mean = pblock.get(mean_k)
        sd = pblock.get(sd_k)
        if mean is None or sd is None:
            return {"p50": prior_p50, "prior_p50": prior_p50}
        # bounded shift: notches × 0.25σ × sd (same units as the aggregator)
        pblock[mean_k] = float(mean) + float(notches) * _NOTCH_SIGMA * float(sd)
        params[pkey] = pblock
        prior["params"] = params
        dist = run_dcf_distribution(prior, seed=seed)
        new_p50 = (dist.get("quantiles") or {}).get("p50") if dist.get("ok") else None
        return {"p50": new_p50, "prior_p50": prior_p50}
    except Exception as e:
        log.warning("_reprice_with_delta(%s) failed: %s", symbol, e)
        return None


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _log_update(conn, row: dict) -> bool:
    """Append one belief_updates audit row. Savepoint-wrapped; bools/None safe.
    Returns True on write. Never raises."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ph = ":payload" if is_sqlite else "CAST(:payload AS jsonb)"
    params = {
        "sym": row.get("symbol"), "reg": row.get("region", "us"),
        "rts": row.get("run_ts"), "mv": MODEL_VERSION,
        "et": row.get("event_type"), "cls": row.get("classification"),
        "act": row.get("action"), "drv": row.get("driver"),
        "dn": row.get("delta_notches"), "pp": row.get("prev_p50"),
        "np": row.get("new_p50"), "spot": row.get("spot"),
        "rat": row.get("rationale"), "mid": row.get("model_id"),
        "payload": json.dumps(row.get("payload") or {}, default=str),
    }
    try:
        with conn.begin_nested():
            conn.execute(text(f"""
                INSERT INTO belief_updates
                  (symbol, region, run_ts, model_version, event_type,
                   classification, action, driver, delta_notches, prev_p50,
                   new_p50, spot, rationale, model_id, payload_json)
                VALUES
                  (:sym, :reg, :rts, :mv, :et, :cls, :act, :drv, :dn, :pp, :np,
                   :spot, :rat, :mid, {ph})
            """), params)
        return True
    except Exception as e:
        log.warning("_log_update(%s) failed: %s", row.get("symbol"), e)
        return False


# ---------------------------------------------------------------------------
# Public API — the event router
# ---------------------------------------------------------------------------

def handle_event(symbol: str, event: dict, *, region: str = "us", conn=None,
                 run_llm: bool = True, seed: int = 12345,
                 persist: bool = True) -> dict:
    """Route one event to a scoped delta or a full re-run.

    event = {"type": str, "magnitude": float|None, "text": str|None}

    Returns {ok, action, classification, ...}. `action` ∈ {full_rerun,
    scoped_delta, noop}. For 'full_rerun' the CALLER runs run_symbol (this
    function does not, to keep the cost/decoupling explicit). Never raises."""
    now = datetime.now(timezone.utc)
    sym = (symbol or "").strip().upper()
    et = str((event or {}).get("type") or "").strip().lower()
    magnitude = (event or {}).get("magnitude")
    event_text = str((event or {}).get("text") or "").strip()

    result: dict[str, Any] = {
        "ok": True, "symbol": sym, "region": region, "event_type": et,
        "action": "noop", "classification": None,
    }
    if not sym or not et:
        return {**result, "ok": False, "reason": "bad_event"}
    if not _enabled():
        return {**result, "skipped": True, "reason": "feature_disabled"}

    cls = classify_event(et, magnitude=magnitude)
    result["classification"] = cls

    owns = conn is None
    if owns:
        try:
            conn = get_engine().connect()
        except Exception as e:
            return {**result, "ok": False, "reason": f"no_engine: {e}"}
    try:
        latest = _latest_distribution(conn, sym, region)
        prev_p50 = (latest or {}).get("p50")

        # MAJOR → signal a full re-run (the caller runs run_symbol).
        if cls == "major":
            result["action"] = "full_rerun"
            result["should_rerun"] = True
            row = {"symbol": sym, "region": region, "run_ts": now.isoformat(),
                   "event_type": et, "classification": cls, "action": "full_rerun",
                   "prev_p50": prev_p50, "spot": (latest or {}).get("spot"),
                   "rationale": "major event → full re-run",
                   "payload": {"event": event}}
            if persist:
                _persist(conn, row)
            return result

        # MINOR price move → deterministic re-anchor (no LLM, no re-derivation).
        if et == "price_move":
            new_spot = _current_spot(conn, sym, region) or (latest or {}).get("spot")
            upside = None
            if prev_p50 and new_spot and new_spot > 0:
                upside = round(prev_p50 / new_spot - 1.0, 4)
            result["action"] = "scoped_delta"
            result["driver"] = None
            result["delta_notches"] = 0
            result["new_p50"] = prev_p50   # fair value UNCHANGED — only spot moved
            result["spot"] = new_spot
            result["upside_pct"] = upside
            row = {"symbol": sym, "region": region, "run_ts": now.isoformat(),
                   "event_type": et, "classification": cls, "action": "scoped_delta",
                   "driver": None, "delta_notches": 0, "prev_p50": prev_p50,
                   "new_p50": prev_p50, "spot": new_spot,
                   "rationale": "price re-anchor (fundamentals unchanged)",
                   "payload": {"event": event, "upside_pct": upside}}
            if persist:
                _persist(conn, row)
            return result

        # MINOR news/guidance/rating → ONE bounded, logged delta call.
        delta = {"driver": "none", "notches": 0, "rationale": "", "model": None}
        if run_llm and event_text:
            delta = _bounded_delta(sym, event_text, _model())
        repriced = _reprice_with_delta(conn, sym, region, delta, seed) if delta.get("notches") else None
        new_p50 = (repriced or {}).get("p50", prev_p50)
        result["action"] = "scoped_delta"
        result["driver"] = delta.get("driver") if delta.get("notches") else None
        result["delta_notches"] = delta.get("notches") or 0
        result["new_p50"] = new_p50
        result["prev_p50"] = prev_p50
        result["rationale"] = delta.get("rationale")
        row = {"symbol": sym, "region": region, "run_ts": now.isoformat(),
               "event_type": et, "classification": cls, "action": "scoped_delta",
               "driver": result["driver"], "delta_notches": result["delta_notches"],
               "prev_p50": prev_p50, "new_p50": new_p50,
               "spot": (latest or {}).get("spot"),
               "rationale": delta.get("rationale"), "model_id": delta.get("model"),
               "payload": {"event": event, "repriced": repriced}}
        if persist:
            _persist(conn, row)
        return result
    except Exception as e:
        log.warning("handle_event(%s) failed: %s", sym, e)
        return {**result, "ok": False, "error": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _persist(conn, row: dict) -> None:
    """Commit one audit row on the caller's connection (own commit, savepoint-safe)."""
    try:
        _log_update(conn, row)
        conn.commit()
    except Exception as e:
        log.debug("_persist belief_update(%s) commit miss: %s", row.get("symbol"), e)
