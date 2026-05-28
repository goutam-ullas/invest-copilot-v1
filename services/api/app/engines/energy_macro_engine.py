from __future__ import annotations

"""Energy macro engine (Tier B3.b — INDEPENDENT cohort data for energy names).

Combines three free public sources into a single weekly-refresh signal:
  - Baker Hughes North America rig count (upstream activity indicator)
  - EIA weekly petroleum status report (crude stocks, production, imports,
    gasoline stocks)
  - OPEC press releases (production decisions / MOMR cadence)

The signal is GLOBAL — not per-symbol — but is sector-gated at the briefing
layer: only energy-sector symbols see the `### ENERGY MARKET CONDITIONS`
block. One row per (region, run_ts); the LA briefing reads the most-recent
row.

For energy names (XOM/CVX/OXY/COP/PSX/EOG/SLB/HAL/etc.) the macro panel is
the largest catalyst path: an EIA crude-stocks draw of 5+M barrels or an
OPEC+ production cut moves spot WTI 3-5% which moves the whole cohort 1-3%
the same session. Surfacing the latest deterministic prints removes one
class of "agent invents a number" failure mode.

Default OFF (ENERGY_MACRO_ENGINE_ENABLED) until the three feeds are
validated end-to-end against live data. All entry points return
{"ok": bool} / dict | None and never raise.
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ENERGY_MACRO_ENGINE_ENABLED = os.getenv(
    "ENERGY_MACRO_ENGINE_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Sector substrings (case-insensitive) that gate the briefing block. Same
# pattern as clinical_trials_engine but matching energy names instead of
# pharma. We deliberately use sector strings rather than a hardcoded symbol
# list so the engine self-extends as the universe grows.
_ENERGY_SECTORS = (
    "energy",
    "oil",
    "gas",
    "petroleum",
    "refining",
    "exploration",
    "drilling",
    "midstream",
    "upstream",
    "downstream",
)

# How long a cached row stays "fresh enough" for the LA briefing — beyond
# this the block is suppressed (stale weekly data is worse than no data).
_FRESHNESS_DAYS = int(os.getenv("ENERGY_MACRO_FRESHNESS_DAYS", "14"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_energy_sector(sector: str | None) -> bool:
    """Public — also used by the briefing layer to gate block emission."""
    s = (sector or "").lower()
    return any(k in s for k in _ENERGY_SECTORS)


def _fmt_int(n: int | float | None) -> str:
    if n is None:
        return "n/a"
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return str(n)


def _fmt_signed(n: int | float | None) -> str:
    if n is None:
        return "n/a"
    try:
        v = float(n)
        return f"{v:+,.0f}" if abs(v) >= 10 else f"{v:+.1f}"
    except (TypeError, ValueError):
        return str(n)


def _build_summary(
    rig: dict | None,
    eia: dict | None,
    opec: dict | None,
) -> str:
    """One-line LA-prompt summary. Empty when no source returned data."""
    bits: list[str] = []
    if rig and rig.get("rig_count") is not None:
        rc = rig["rig_count"]
        delta_str = ""
        d = rig.get("delta")
        if d is not None:
            delta_str = f" ({_fmt_signed(d)} wow)"
        bits.append(f"NA rigs {_fmt_int(rc)}{delta_str}")
    if eia:
        cs = (eia.get("crude_stocks") or {})
        if cs.get("delta") is not None:
            # EIA crude stocks units = thousand barrels; convert delta to
            # million barrels for readability ("crude stocks -2.4M bbl").
            mb = cs["delta"] / 1000.0
            bits.append(f"crude stocks {mb:+.1f}M bbl wow")
    if opec and opec.get("kind"):
        kind = opec["kind"]
        headline = (opec.get("headline") or "")[:120]
        if kind == "production_decision":
            bits.append(f"OPEC+ {headline.lower()}")
        elif kind == "market_report":
            bits.append("OPEC+ MOMR released")
        # general kind contributes nothing — too noisy for a one-liner
    return "; ".join(bits) if bits else ""


def compute_energy_macro_signal(region: str = "us") -> dict | None:
    """Pull all three sources, compose the signal dict. No DB write. Returns
    None when every source fails (a partial result with at least one source
    returns a valid dict)."""
    if not ENERGY_MACRO_ENGINE_ENABLED:
        return None

    # ── Baker Hughes (rig count) ──
    # v2 — try the direct BH scrape first; if it fails (timeouts / bot
    # protection have made this brittle), fall through to the FRED-mirror
    # path which returns a proxy Industrial Production drilling index.
    # Either source feeds the same downstream shape.
    rig: dict | None = None
    rig_delta: int | None = None
    rig_prev: int | None = None
    try:
        from ..integrations.baker_hughes import fetch_latest_us_rig_count
        rig_raw = fetch_latest_us_rig_count()
        if not rig_raw:
            try:
                from ..integrations.fred_energy import fetch_rig_count_via_fred
                rig_raw = fetch_rig_count_via_fred()
            except Exception as e:
                log.debug("energy_macro fred rig fallback failed: %s", e)
        if rig_raw:
            # Try to read the most-recent prior row to compute weekly delta.
            try:
                eng = get_engine()
                with eng.connect() as conn:
                    prior = conn.execute(text(
                        "SELECT rig_count_na FROM energy_macro_signals "
                        "WHERE region = :r AND rig_count_na IS NOT NULL "
                        "ORDER BY run_ts DESC LIMIT 1"
                    ), {"r": region}).fetchone()
                if prior:
                    rig_prev = int(prior[0]) if prior[0] is not None else None
                    rig_delta = (rig_raw.get("rig_count") or 0) - (rig_prev or 0) \
                        if rig_prev is not None else None
            except Exception as e:
                log.debug("energy_macro rig delta lookup failed: %s", e)
            rig = {
                "rig_count": rig_raw.get("rig_count"),
                "prev_value": rig_prev,
                "delta": rig_delta,
                "as_of": rig_raw.get("as_of"),
                "source_url": rig_raw.get("source_url"),
            }
    except Exception as e:
        log.warning("energy_macro baker_hughes failed: %s", e)

    # ── EIA (weekly petroleum) ──
    # v2 — try EIA's direct API first; if EIA_API_KEY is missing OR every
    # series fails, fall through to the FRED mirror (which carries the same
    # weekly EIA series under stable IDs). One FRED key covers what
    # previously required two.
    eia: dict | None = None
    try:
        from ..integrations.eia import fetch_weekly_petroleum_status
        eia = fetch_weekly_petroleum_status()
        if not eia:
            try:
                from ..integrations.fred_energy import fetch_weekly_petroleum_via_fred
                eia = fetch_weekly_petroleum_via_fred()
            except Exception as e:
                log.debug("energy_macro fred petroleum fallback failed: %s", e)
    except Exception as e:
        log.warning("energy_macro eia failed: %s", e)

    # ── OPEC (latest press release) ──
    opec: dict | None = None
    try:
        from ..integrations.opec import fetch_latest_opec_release
        opec = fetch_latest_opec_release()
    except Exception as e:
        log.warning("energy_macro opec failed: %s", e)

    if not rig and not eia and not opec:
        return None

    summary = _build_summary(rig, eia, opec)
    sources: list[str] = []
    if rig: sources.append("baker_hughes")
    if eia: sources.append("eia")
    if opec: sources.append("opec")

    return {
        "region": region,
        "rig": rig,
        "eia": eia,
        "opec": opec,
        "summary": summary,
        "sources": sources,
        "model_version": "energy_macro:v1",
    }


def run_energy_macro_refresh(region: str = "us") -> dict:
    """Batch entry point — refresh the single global row per region. Sector
    gating happens downstream at the briefing layer; the engine itself runs
    irrespective of which symbols are being analyzed."""
    if not ENERGY_MACRO_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    sig = compute_energy_macro_signal(region=region)
    if not sig:
        return {"ok": True, "skipped": True, "reason": "no_data_returned"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            rig = sig.get("rig") or {}
            eia = sig.get("eia") or {}
            opec = sig.get("opec") or {}
            conn.execute(text("""
                INSERT INTO energy_macro_signals
                  (region, as_of,
                   rig_count_na, rig_count_na_prev, rig_count_na_delta,
                   rig_count_as_of, rig_count_source_url,
                   eia_series, eia_as_of, eia_source_url,
                   opec_release, opec_as_of, opec_source_url,
                   summary, sources, model_version, run_ts)
                VALUES (:region, :as_of,
                        :rig, :rig_prev, :rig_delta,
                        :rig_as_of, :rig_url,
                        :eia, :eia_as_of, :eia_url,
                        :opec, :opec_as_of, :opec_url,
                        :summary, :sources, :model_version, :ts)
            """), {
                "region": region,
                "as_of": (
                    rig.get("as_of")
                    or eia.get("as_of")
                    or (opec.get("date") if opec else None)
                ),
                "rig": rig.get("rig_count"),
                "rig_prev": rig.get("prev_value"),
                "rig_delta": rig.get("delta"),
                "rig_as_of": rig.get("as_of"),
                "rig_url": rig.get("source_url"),
                "eia": json.dumps({k: v for k, v in eia.items()
                                   if k not in ("as_of", "source_url")}) if eia else None,
                "eia_as_of": eia.get("as_of") if eia else None,
                "eia_url": eia.get("source_url") if eia else None,
                "opec": json.dumps(opec) if opec else None,
                "opec_as_of": opec.get("date") if opec else None,
                "opec_url": opec.get("source_url") if opec else None,
                "summary": sig.get("summary"),
                "sources": json.dumps(sig.get("sources") or []),
                "model_version": sig.get("model_version"),
                "ts": _now_iso(),
            })
            conn.commit()
        return {
            "ok": True,
            "written": 1,
            "sources": sig.get("sources"),
            "summary": sig.get("summary"),
        }
    except Exception as e:
        log.exception("run_energy_macro_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_energy_macro_signal(region: str = "us") -> dict | None:
    """Read the latest cached energy macro signal. Returns None when the row
    is older than _FRESHNESS_DAYS (stale weekly data is worse than no data
    for a briefing block). None-safe.

    Shape mirrors compute_energy_macro_signal() with the addition of
    `as_of` for the row itself.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM energy_macro_signals "
                "WHERE region = :r "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"r": region}).fetchone()
        if not row:
            return None
        m = dict(row._mapping)

        # Freshness check
        ts = m.get("run_ts")
        if ts is not None:
            try:
                if isinstance(ts, str):
                    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                else:
                    dt = ts
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                age_days = (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0
                if age_days > _FRESHNESS_DAYS:
                    return None
            except Exception:
                pass

        def _maybe_parse(v: Any) -> Any:
            if v is None or isinstance(v, (dict, list)):
                return v
            try:
                return json.loads(v)
            except Exception:
                return v

        eia = _maybe_parse(m.get("eia_series")) or {}
        if isinstance(eia, dict) and m.get("eia_as_of"):
            eia = dict(eia)
            eia.setdefault("as_of", m.get("eia_as_of"))
            eia.setdefault("source_url", m.get("eia_source_url"))

        return {
            "region": m.get("region"),
            "summary": m.get("summary"),
            "rig": {
                "rig_count": m.get("rig_count_na"),
                "prev_value": m.get("rig_count_na_prev"),
                "delta": m.get("rig_count_na_delta"),
                "as_of": str(m.get("rig_count_as_of") or "")[:10] or None,
                "source_url": m.get("rig_count_source_url"),
            } if m.get("rig_count_na") is not None else None,
            "eia": eia if eia else None,
            "opec": _maybe_parse(m.get("opec_release")) if m.get("opec_release") else None,
            "sources": _maybe_parse(m.get("sources")) or [],
            "as_of": m.get("run_ts").isoformat()
                if hasattr(m.get("run_ts"), "isoformat") else str(m.get("run_ts")),
        }
    except Exception as e:
        log.warning("fetch_energy_macro_signal failed: %s", e)
        return None
