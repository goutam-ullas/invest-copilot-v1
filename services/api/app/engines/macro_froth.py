"""Macro composite FROTH / BUBBLE score — the desk's regime-aware mania gauge.

A single CAPE print says "expensive"; it does NOT say "bubble-like conditions are
broad". This engine builds a COMPOSITE 0–100 froth score so the Macro Desk can
read overvaluation/mania across several independent dimensions at once. Each
available sub-signal is mapped to a comparable 0–100 reading (its own historical
PERCENTILE), then weighted into one score with a band + the firing drivers.

It is RESEARCH-FRAMED: it identifies *conditions* ("froth is at an extreme"),
never predicts a crash and never gives advice.

Sub-signals (real data; coverage reported honestly — a dimension we can't source
is DEFERRED, never stubbed as a neutral 50):

  1. VALUATION (core)   — CAPE percentile + ERP percentile (INVERTED: a low ERP =
                          thin compensation for risk = frothy). Reuses Phase-0b's
                          `macro_valuation_anchors` (already carries percentile_now).
  2. COMPLACENCY        — VIX percentile (INVERTED: a low VIX = complacency = frothy)
                          + HY-OAS percentile (INVERTED: a compressed credit spread =
                          frothy). Long FRED history fetched + percentiled here.
  3. BREADTH/CONC.      — leadership narrowness (narrow breadth = frothy). Reuses
                          `market_breadth.compute_breadth` (% of the liquid universe
                          in a 12m uptrend); skipped + reported if unavailable.
  4. LEVERAGE (b/e)     — a market/corporate leverage percentile (FRED nonfinancial
                          corporate debt as % of GDP). Deferred + reported if the
                          series is unreachable.
  5. ISSUANCE (b/e)     — IPO / equity-issuance frenzy. The local `ipo_calendar` is a
                          rolling ±90d window with no clean multi-year monthly count
                          to percentile against, so issuance is DEFERRED + reported
                          (the seam stays here for a future clean source).

`run_macro_froth(region)` is the batch entry (idempotent per region+asof_date);
`get_froth_score(region)` reads the latest. Both never raise. numpy-only.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime
from typing import Any

import numpy as np
from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ── Feature flag (desk convention: default "1") ────────────────────────
MACRO_FROTH_ENABLED = os.getenv("MACRO_FROTH_ENABLED", "1").lower() in (
    "1", "true", "yes",
)

# FRED series used for the complacency + leverage dimensions.
_FRED_VIX = "VIXCLS"          # CBOE VIX (daily) — INVERTED (low = frothy)
_FRED_HY_OAS = "BAMLH0A0HYM2"  # ICE BofA US HY OAS (daily) — INVERTED (tight = frothy)
# Nonfinancial corporate business debt as a % of GDP — a clean, deep market-leverage
# proxy (FINRA margin debt is not cleanly on FRED). Best-effort: deferred if empty.
_FRED_CORP_LEVERAGE = os.getenv("MACRO_FROTH_LEVERAGE_SERIES", "NCBDBIQ027S")

# History depth — long enough that the percentile means something. FRED ignores a
# start it has no data before, so a generous floor is safe.
_FRED_START = os.getenv("MACRO_FROTH_FRED_START", "1990-01-01")

# Band thresholds on the composite 0–100 score.
_BAND_CALM_MAX = float(os.getenv("MACRO_FROTH_BAND_CALM_MAX", "40"))
_BAND_ELEVATED_MAX = float(os.getenv("MACRO_FROTH_BAND_ELEVATED_MAX", "70"))

# Base weights per dimension. Valuation + complacency are the most defensible and
# best-covered → weighted highest. Weights are RENORMALIZED over whichever
# dimensions are actually available (a deferred dimension contributes nothing — it
# is NOT stubbed as a neutral 50).
_BASE_WEIGHTS: dict[str, float] = {
    "valuation": 0.35,
    "complacency": 0.30,
    "breadth": 0.15,
    "leverage": 0.12,
    "issuance": 0.08,
}


# ── Distribution helper (numpy-only) ───────────────────────────────────


def _percentile_rank(values: list[float], x: float) -> float | None:
    """Percentile rank of x within `values` (fraction ≤ x), as a 0–100 number.

    Mirrors `macro_valuation_anchors._percentile_of` so a CAPE percentile computed
    there and a VIX percentile computed here are on the same footing.
    """
    if not values:
        return None
    arr = np.asarray(values, dtype="float64")
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return None
    below = float(np.count_nonzero(arr <= x))
    return round(100.0 * below / arr.size, 2)


# ── FRED history → current percentile ──────────────────────────────────


def _fred_api_key() -> str | None:
    return (
        settings.FRED_API_KEY
        if hasattr(settings, "FRED_API_KEY")
        else os.getenv("FRED_API_KEY")
    )


def _fred_percentile(series_id: str, api_key: str | None) -> dict | None:
    """Fetch a FRED series' full history → {current, percentile, sample_n, asof}.

    `percentile` is the current (latest) value's percentile rank vs its own
    history. Returns None on any failure (deferred upstream — never stubbed).
    """
    try:
        from .macro_sources import fred_client
    except Exception as e:
        log.warning("macro_froth: fred_client unavailable: %s", e)
        return None
    try:
        resp = fred_client.fetch_series(
            series_id, start_date=_FRED_START, api_key=api_key
        )
    except Exception as e:
        log.info("macro_froth: FRED %s raised: %s", series_id, e)
        return None
    if not resp.get("ok"):
        log.info("macro_froth: FRED %s failed: %s", series_id, resp.get("reason"))
        return None
    obs = resp.get("observations") or []
    pairs: list[tuple[str, float]] = []
    for ob in obs:
        try:
            d = str(ob["date"])
            v = float(ob["value"])
        except Exception:
            continue
        if v == v:  # not NaN
            pairs.append((d, v))
    if not pairs:
        return None
    pairs.sort(key=lambda p: p[0])
    vals = [v for _d, v in pairs]
    cur_date, cur = pairs[-1]
    pct = _percentile_rank(vals, cur)
    if pct is None:
        return None
    return {
        "current": round(float(cur), 4),
        "percentile": pct,
        "sample_n": len(vals),
        "asof": cur_date,
    }


# ── Per-dimension sub-score builders ───────────────────────────────────
#
# Each returns either a sub-score dict {score, percentile, detail, ...} (score on
# 0–100 where HIGHER = frothier) or None when the dimension can't be sourced
# (→ deferred). "Inverted" dimensions map a LOW reading to a HIGH froth score via
# `100 - percentile`.


def _valuation_subscore(region: str) -> dict | None:
    """CAPE percentile (direct) + ERP percentile (inverted). Reuses Phase-0b."""
    try:
        from .macro_valuation_anchors import get_valuation_anchor
    except Exception as e:
        log.debug("macro_froth: valuation anchors unavailable: %s", e)
        return None

    parts: list[dict] = []

    # CAPE — high percentile = expensive = frothy (DIRECT).
    cape = get_valuation_anchor("cape", region=region)
    if cape and cape.get("percentile_now") is not None:
        parts.append({
            "name": "cape",
            "score": round(float(cape["percentile_now"]), 2),
            "percentile": round(float(cape["percentile_now"]), 2),
            "inverted": False,
            "value": cape.get("current_value"),
        })

    # ERP — LOW ERP (thin risk premium) = frothy → INVERT the percentile.
    erp = None
    try:
        from .macro_regime import get_latest_regime
        regime_label = (get_latest_regime() or {}).get("regime")
    except Exception:
        regime_label = None
    if regime_label:
        erp = get_valuation_anchor("erp", regime=regime_label, region=region)
    if erp is None:
        erp = get_valuation_anchor("erp", region=region)
    if erp and erp.get("percentile_now") is not None:
        inv = round(100.0 - float(erp["percentile_now"]), 2)
        parts.append({
            "name": "erp",
            "score": inv,
            "percentile": round(float(erp["percentile_now"]), 2),
            "inverted": True,
            "value": erp.get("current_value"),
        })

    if not parts:
        return None
    score = round(float(np.mean([p["score"] for p in parts])), 2)
    return {
        "dimension": "valuation",
        "score": score,
        "percentile": score,
        "parts": parts,
        "detail": " + ".join(
            f"{p['name'].upper()} {p['percentile']:.0f}th pctile"
            + ("(inv)" if p["inverted"] else "")
            for p in parts
        ),
    }


def _complacency_subscore(api_key: str | None) -> dict | None:
    """VIX percentile (inverted) + HY-OAS percentile (inverted).

    INVERSION (the crux): a LOW VIX and a COMPRESSED (low) HY-OAS are the frothy
    extremes, so each maps to froth via `100 - percentile`.
    """
    parts: list[dict] = []

    vix = _fred_percentile(_FRED_VIX, api_key)
    if vix:
        inv = round(100.0 - vix["percentile"], 2)
        parts.append({
            "name": "vix",
            "score": inv,
            "percentile": vix["percentile"],
            "inverted": True,
            "value": vix["current"],
        })

    hy = _fred_percentile(_FRED_HY_OAS, api_key)
    if hy:
        inv = round(100.0 - hy["percentile"], 2)
        parts.append({
            "name": "hy_oas",
            "score": inv,
            "percentile": hy["percentile"],
            "inverted": True,
            "value": hy["current"],
        })

    if not parts:
        return None
    score = round(float(np.mean([p["score"] for p in parts])), 2)
    return {
        "dimension": "complacency",
        "score": score,
        "percentile": score,
        "parts": parts,
        "detail": " + ".join(
            f"{p['name'].upper()} {p['percentile']:.0f}th pctile (compressed→frothy)"
            for p in parts
        ),
    }


def _breadth_subscore() -> dict | None:
    """Leadership narrowness. `compute_breadth` gives % of the liquid universe in a
    12m uptrend; NARROW breadth (few names leading) = frothy → invert that %."""
    try:
        from .market_breadth import compute_breadth
        from ..db import get_engine
    except Exception as e:
        log.debug("macro_froth: market_breadth unavailable: %s", e)
        return None
    try:
        with get_engine().connect() as conn:
            b = compute_breadth(conn)
    except Exception as e:
        log.debug("macro_froth: compute_breadth failed: %s", e)
        return None
    if not b or not b.get("available"):
        return None
    pct_pos = b.get("pct_positive_mom_12m")
    if pct_pos is None:
        return None
    # pct_pos is "% of names in a 12m uptrend". A high pct_pos = BROAD participation
    # = NOT frothy. Narrow leadership (low pct_pos) = frothy. So froth = 100 - pct_pos.
    score = round(100.0 - float(pct_pos), 2)
    return {
        "dimension": "breadth",
        "score": max(0.0, min(100.0, score)),
        "percentile": round(float(pct_pos), 2),
        "parts": [{
            "name": "breadth_12m",
            "score": score,
            "pct_positive_mom_12m": round(float(pct_pos), 2),
            "inverted": True,
        }],
        "detail": (
            f"{pct_pos:.0f}% of the liquid universe in a 12m uptrend "
            f"({b.get('read') or ('narrow' if pct_pos < 40 else 'broad')})"
        ),
    }


def _leverage_subscore(api_key: str | None) -> dict | None:
    """Best-effort market/corporate leverage percentile (FRED nonfinancial
    corporate debt / GDP). High leverage = frothy (DIRECT). Deferred if empty."""
    lev = _fred_percentile(_FRED_CORP_LEVERAGE, api_key)
    if not lev:
        return None
    score = round(float(lev["percentile"]), 2)
    return {
        "dimension": "leverage",
        "score": score,
        "percentile": score,
        "parts": [{
            "name": "corp_debt_gdp",
            "score": score,
            "percentile": score,
            "inverted": False,
            "value": lev["current"],
        }],
        "detail": (
            f"corp debt/GDP {lev['current']:.1f} — {score:.0f}th pctile vs history"
        ),
    }


def _issuance_subscore() -> dict | None:
    """IPO / equity-issuance frenzy.

    DEFERRED: the local `ipo_calendar` is a rolling ±90-day FMP window — there is no
    clean multi-year monthly issuance-count series to percentile a current reading
    against, and reconstructing one is neither clean nor reliable. Per the spec we
    DEFER + report rather than stub a fake reading. The seam stays here so a future
    clean source (a deep monthly IPO-proceeds/count series) drops in by returning a
    real sub-score.
    """
    return None


# ── Composite ──────────────────────────────────────────────────────────


def _band_for(score: float) -> str:
    if score < _BAND_CALM_MAX:
        return "calm"
    if score <= _BAND_ELEVATED_MAX:
        return "elevated"
    return "extreme"


def _compose(subs: dict[str, dict | None]) -> dict:
    """Weighted composite over the AVAILABLE sub-scores.

    Deferred dimensions (None) are excluded from the weighting entirely — the base
    weights are renormalized over whichever dimensions produced a real reading, so a
    missing dimension neither drags the score toward 50 nor toward 0. Returns
    {froth_score, band, drivers, components, covered, deferred}.
    """
    covered: list[str] = [d for d, s in subs.items() if s is not None]
    deferred: list[str] = [d for d, s in subs.items() if s is None]

    components: dict[str, Any] = {}
    for dim, sub in subs.items():
        if sub is None:
            components[dim] = {
                "available": False,
                "deferred": True,
                "weight": _BASE_WEIGHTS.get(dim),
            }
        else:
            components[dim] = {
                "available": True,
                "deferred": False,
                "score": sub["score"],
                "base_weight": _BASE_WEIGHTS.get(dim),
                "detail": sub.get("detail"),
                "parts": sub.get("parts"),
            }

    if not covered:
        return {
            "froth_score": None,
            "band": None,
            "drivers": [],
            "components": components,
            "covered": [],
            "deferred": deferred,
        }

    # Renormalize the base weights over the covered dimensions only.
    raw = {d: _BASE_WEIGHTS.get(d, 0.0) for d in covered}
    total_w = sum(raw.values()) or 1.0
    eff_w = {d: raw[d] / total_w for d in covered}

    froth = 0.0
    drivers: list[dict] = []
    for d in covered:
        sub = subs[d]
        contrib = round(eff_w[d] * float(sub["score"]), 2)
        froth += contrib
        components[d]["eff_weight"] = round(eff_w[d], 4)
        components[d]["contribution"] = contrib
        drivers.append({
            "dimension": d,
            "score": round(float(sub["score"]), 2),
            "eff_weight": round(eff_w[d], 4),
            "contribution": contrib,
            "detail": sub.get("detail"),
        })

    froth = round(max(0.0, min(100.0, froth)), 2)
    drivers.sort(key=lambda x: x["contribution"], reverse=True)

    return {
        "froth_score": froth,
        "band": _band_for(froth),
        "drivers": drivers,
        "components": components,
        "covered": covered,
        "deferred": deferred,
    }


# ── Persistence (idempotent upsert per region+asof_date) ───────────────


def _persist(conn, region: str, asof: str, result: dict) -> None:
    reg = region.lower()
    drivers_json = json.dumps(result.get("drivers") or [])
    components_json = json.dumps(result.get("components") or {})
    is_sqlite = conn.engine.dialect.name == "sqlite"

    # Upsert keyed on (region, asof_date) for idempotency.
    if is_sqlite:
        sql = """
            INSERT INTO macro_froth
              (region, asof_date, froth_score, band, drivers, components)
            VALUES (:region, :asof, :score, :band, :drivers, :components)
            ON CONFLICT (region, asof_date) DO UPDATE SET
              froth_score = excluded.froth_score,
              band        = excluded.band,
              drivers     = excluded.drivers,
              components  = excluded.components
        """
    else:
        sql = """
            INSERT INTO macro_froth
              (region, asof_date, froth_score, band, drivers, components)
            VALUES (:region, :asof, :score, :band,
                    CAST(:drivers AS JSONB), CAST(:components AS JSONB))
            ON CONFLICT (region, asof_date) DO UPDATE SET
              froth_score = EXCLUDED.froth_score,
              band        = EXCLUDED.band,
              drivers     = EXCLUDED.drivers,
              components  = EXCLUDED.components
        """
    conn.execute(text(sql), {
        "region": reg,
        "asof": asof,
        "score": result.get("froth_score"),
        "band": result.get("band"),
        "drivers": drivers_json,
        "components": components_json,
    })


# ── Public batch entry ─────────────────────────────────────────────────


def run_macro_froth(region: str = "us") -> dict:
    """Batch entry. Builds the composite froth/bubble score for `region` from
    whichever sub-signals are reachable, then persists it idempotently keyed on
    (region, today's asof_date).

    Returns {ok, froth_score, band, covered, deferred}. Never raises. No-ops
    gracefully ({ok: True, skipped: True}) when the flag is off, and returns
    {ok: False, ...} (without persisting) when NO dimension is reachable.
    """
    if not MACRO_FROTH_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        api_key = _fred_api_key()

        subs: dict[str, dict | None] = {
            "valuation": _safe_sub(_valuation_subscore, region),
            "complacency": _safe_sub(_complacency_subscore, api_key),
            "breadth": _safe_sub(_breadth_subscore),
            "leverage": _safe_sub(_leverage_subscore, api_key),
            "issuance": _safe_sub(_issuance_subscore),
        }

        result = _compose(subs)

        if not result.get("covered"):
            log.warning("macro_froth: no dimension reachable — skipping persist")
            return {
                "ok": False,
                "reason": "no_dimension",
                "covered": [],
                "deferred": result.get("deferred"),
            }

        asof = date.today().isoformat()
        from ..db import get_engine
        with get_engine().connect() as conn:
            _persist(conn, region, asof, result)
            try:
                conn.commit()
            except Exception:
                pass

        log.info(
            "macro_froth: %s — score=%s band=%s covered=%s deferred=%s",
            region, result.get("froth_score"), result.get("band"),
            result.get("covered"), result.get("deferred"),
        )
        return {
            "ok": True,
            "froth_score": result.get("froth_score"),
            "band": result.get("band"),
            "covered": result.get("covered"),
            "deferred": result.get("deferred"),
        }
    except Exception as e:
        log.exception("macro_froth: run failed: %s", e)
        return {"ok": False, "error": str(e)}


def _safe_sub(fn, *args) -> dict | None:
    """Run a sub-score builder, swallowing any failure into a deferred (None)."""
    try:
        return fn(*args)
    except Exception as e:
        log.debug("macro_froth: sub-score %s failed: %s", getattr(fn, "__name__", fn), e)
        return None


# ── Per-read helper (dict | None, never raise) ─────────────────────────


def get_froth_score(region: str = "us") -> dict | None:
    """Read the latest persisted froth score for `region`.

    Returns
      {region, asof_date, froth_score, band, drivers, components}
    or None on miss / error.
    """
    try:
        from ..db import get_engine
        with get_engine().connect() as conn:
            row = conn.execute(text("""
                SELECT region, asof_date, froth_score, band, drivers, components
                FROM macro_froth
                WHERE region = :r
                ORDER BY asof_date DESC, id DESC
                LIMIT 1
            """), {"r": region.lower()}).fetchone()
        if not row:
            return None
        return {
            "region": row[0],
            "asof_date": row[1],
            "froth_score": float(row[2]) if row[2] is not None else None,
            "band": row[3],
            "drivers": _json_loads(row[4]) or [],
            "components": _json_loads(row[5]) or {},
        }
    except Exception as e:
        log.debug("get_froth_score(%s) failed: %s", region, e)
        return None


def _json_loads(val):
    """JSONB columns come back as dict/list on PG, as a TEXT string on SQLite."""
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None
