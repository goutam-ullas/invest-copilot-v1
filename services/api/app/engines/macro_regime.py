"""Macro regime classifier — deterministic ruleset over macro_panel.

Once `macro_panel` is fresh, this engine classifies the current
state of the macro cycle into one of four regimes:

  • expansion   — broad-based growth, stable rates, low credit stress
  • late_cycle  — curve inverted OR LEI rolling over while unemployment
                  is rising; pre-recession warning band
  • recession   — recession_prob > 40% OR (LEI YoY < -2% AND credit
                  stress acute)
  • recovery    — emerging from contraction (rising ISM, narrowing
                  credit spreads after a recession period)

Output is persisted to `macro_regime` daily and consumed by the
LA prompt's MACRO CONTEXT block + assumptions_researcher's scenario-
probability tilts.

Also exposes a per-regime × sector "implication" table — short
sell-side-style phrases the LA can cite when authoring thesis prose.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


# ── Regime ruleset ────────────────────────────────────────────────────


def classify_growth_inflation(panel: dict[str, Any]) -> dict[str, Any]:
    """Classify the portfolio-relevant growth/inflation quadrant.

    The existing cycle label answers "where are we in the business cycle?".
    This second axis answers "is nominal pressure rising or falling?".
    Direction is the primary signal and the current level is confirmation.
    Missing, stale, or directionless observations cannot vote. Confidence is
    the product of coverage, freshness, and agreement rather than a count of
    populated values.
    """
    growth_observations: dict[str, dict[str, Any]] = {}
    inflation_observations: dict[str, dict[str, Any]] = {}

    metadata = panel.get("_indicator_meta") or {}

    def _observe(
        target: dict[str, dict[str, Any]], key: str, value: float | None,
        *, positive: float, negative: float,
    ) -> None:
        if value is None:
            return
        v = float(value)
        meta = dict(metadata.get(key) or {})
        level_score = 1 if v > positive else -1 if v < negative else 0
        direction = meta.get("direction")
        direction_score = 1 if direction == "rising" else -1 if direction == "falling" else 0
        acceleration_direction = meta.get("acceleration_direction") or "insufficient_data"
        acceleration_score = (
            1 if acceleration_direction == "accelerating"
            else -1 if acceleration_direction == "decelerating"
            else 0 if acceleration_direction == "stable"
            else None
        )
        usable = bool(meta.get("fresh")) and direction in {"rising", "falling", "stable"}
        composite = 0.65 * direction_score + 0.35 * level_score if usable else None
        if composite and acceleration_score is not None:
            adjusted = composite + 0.05 * acceleration_score
            # Acceleration confirms or tempers the primary result. It cannot
            # reverse the sign established by current level and direction.
            composite = max(0.01, adjusted) if composite > 0 else min(-0.01, adjusted)
            composite = max(-1.0, min(1.0, composite))
        signal = (
            "positive" if composite is not None and composite >= 0.15
            else "negative" if composite is not None and composite <= -0.15
            else "neutral" if composite is not None
            else "unresolved"
        )
        target[key] = {
            "value": v,
            "level_score": level_score,
            "direction": direction or "insufficient_data",
            "direction_score": direction_score if usable else None,
            "acceleration": meta.get("acceleration"),
            "acceleration_direction": acceleration_direction,
            "acceleration_score": acceleration_score,
            "composite_score": round(composite, 4) if composite is not None else None,
            "signal": signal,
            "usable": usable,
            "asof_date": meta.get("asof_date"),
            "observation_date": meta.get("observation_date") or meta.get("asof_date"),
            "available_at": meta.get("available_at"),
            "retrieved_at": meta.get("retrieved_at"),
            "source": meta.get("source"),
            "series_id": meta.get("series_id"),
            "release_id": meta.get("release_id"),
            "revision_id": meta.get("revision_id"),
            "source_payload_hash": meta.get("source_payload_hash"),
            "source_registry_hash": meta.get("source_registry_hash"),
            "age_days": meta.get("age_days"),
            "max_age_days": meta.get("max_age_days"),
            "fresh": bool(meta.get("fresh")),
            "freshness_score": float(meta.get("freshness_score") or 0.0),
        }

    # All thresholds are deliberately broad state boundaries, not forecasts.
    _observe(growth_observations, "gdpnow", panel.get("gdpnow"), positive=0.5, negative=-0.5)
    _observe(growth_observations, "lei_yoy", panel.get("lei_yoy"), positive=0.5, negative=-0.5)
    _observe(growth_observations, "payems_mom", panel.get("payems_mom"), positive=50.0, negative=-50.0)
    _observe(growth_observations, "retail_yoy", panel.get("retail_yoy"), positive=1.0, negative=-1.0)

    _observe(inflation_observations, "cpi_yoy", panel.get("cpi_yoy"), positive=3.0, negative=2.0)
    _observe(inflation_observations, "core_cpi_yoy", panel.get("core_cpi_yoy"), positive=3.0, negative=2.0)
    _observe(inflation_observations, "pce_yoy", panel.get("pce_yoy"), positive=3.0, negative=2.0)
    _observe(inflation_observations, "t5yifr", panel.get("t5yifr"), positive=2.75, negative=2.0)

    def _dimension(rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
        usable = [row for row in rows.values() if row["usable"]]
        coverage = len(usable) / 4.0
        freshness = sum(row["freshness_score"] for row in usable) / len(usable) if usable else 0.0
        signs = [row["signal"] for row in usable]
        agreement = max((signs.count(label) for label in {"positive", "negative", "neutral"}), default=0)
        agreement = agreement / len(signs) if signs else 0.0
        score = sum(row["composite_score"] for row in usable) / len(usable) if usable else None
        resolved = len(usable) >= 2 and coverage >= 0.5
        confidence = coverage * freshness * agreement if resolved else 0.0
        return {
            "score": score,
            "resolved": resolved,
            "coverage": coverage,
            "freshness": freshness,
            "agreement": agreement,
            "confidence": confidence,
        }

    growth = _dimension(growth_observations)
    inflation = _dimension(inflation_observations)
    growth_score = growth["score"]
    inflation_score = inflation["score"]

    def _level(rows: dict[str, dict[str, Any]], labels: tuple[str, str, str]) -> str:
        fresh = [row for row in rows.values() if row["fresh"]]
        if len(fresh) < 2 or len(fresh) / 4.0 < 0.5:
            return "insufficient_data"
        score = sum(row["level_score"] for row in fresh) / len(fresh)
        return labels[0] if score >= 0.25 else labels[1] if score <= -0.25 else labels[2]

    def _direction(rows: dict[str, dict[str, Any]]) -> str:
        usable = [row for row in rows.values() if row["usable"]]
        if len(usable) < 2 or len(usable) / 4.0 < 0.5:
            return "insufficient_data"
        score = sum(row["direction_score"] for row in usable) / len(usable)
        if score >= 0.25:
            return "rising"
        if score <= -0.25:
            return "falling"
        return "stable" if all(row["direction"] == "stable" for row in usable) else "mixed"

    growth_level = _level(growth_observations, ("strong", "weak", "mixed"))
    inflation_level = _level(inflation_observations, ("high", "low", "near_target"))
    growth_direction = _direction(growth_observations)
    inflation_direction = _direction(inflation_observations)

    if not growth["resolved"]:
        growth_state = "insufficient_data"
    elif growth_score >= 0.25:
        growth_state = "expansion"
    elif growth_score <= -0.25:
        growth_state = "contraction"
    else:
        growth_state = "mixed"

    if not inflation["resolved"]:
        inflation_state = "insufficient_data"
    elif inflation_score >= 0.25:
        inflation_state = "high"
    elif inflation_score <= -0.25:
        inflation_state = "low"
    else:
        inflation_state = "stable"

    quadrant = {
        ("expansion", "low"): "goldilocks",
        ("expansion", "high"): "reflation",
        ("contraction", "high"): "stagflation",
        ("contraction", "low"): "recession_disinflation",
    }.get((growth_state, inflation_state), "mixed")

    confidence = (growth["confidence"] + inflation["confidence"]) / 2.0
    unresolved = []
    if not growth["resolved"]:
        unresolved.append("growth")
    if not inflation["resolved"]:
        unresolved.append("inflation")
    evidence_dates = [
        row["asof_date"] for row in (*growth_observations.values(), *inflation_observations.values())
        if row.get("asof_date")
    ]
    source_registry_hashes = {
        row["source_registry_hash"]
        for row in (*growth_observations.values(), *inflation_observations.values())
        if row.get("source_registry_hash")
    }

    return {
        "growth_state": growth_state,
        "inflation_state": inflation_state,
        "growth_level": growth_level,
        "growth_direction": growth_direction,
        "inflation_level": inflation_level,
        "inflation_direction": inflation_direction,
        "state_semantics": {
            "growth_state": "direction-led composite of growth direction and level",
            "inflation_state": "direction-led inflation pressure; not the inflation level",
        },
        "growth_inflation_regime": quadrant,
        "growth_score": round(growth_score, 4) if growth_score is not None else None,
        "inflation_score": round(inflation_score, 4) if inflation_score is not None else None,
        "confidence": round(confidence, 4),
        "confidence_components": {
            "growth": {key: round(value, 4) for key, value in growth.items() if key not in {"score", "resolved"}},
            "inflation": {key: round(value, 4) for key, value in inflation.items() if key not in {"score", "resolved"}},
        },
        "evidence_asof_date": max(evidence_dates) if evidence_dates else panel.get("_evidence_asof_date"),
        "source_registry_hash": next(iter(source_registry_hashes)) if len(source_registry_hashes) == 1 else None,
        "observations": {"growth": growth_observations, "inflation": inflation_observations},
        "unresolved_dimensions": unresolved,
    }


def classify_regime(panel: dict[str, Any]) -> dict:
    """Apply the deterministic regime ruleset to a panel snapshot.

    `panel` is the dict returned by `macro_panel.get_latest_panel`.
    Returns:
      {
        regime: 'expansion' | 'late_cycle' | 'recession' | 'recovery',
        recession_prob: float (0..100),
        expansion_score: float (0..100),
        rate_trend: 'rising' | 'falling' | 'stable',
        active_signals: list[str],
      }
    Sparse panels return ``insufficient_data``; absence of negative signals is
    not evidence of expansion.
    """
    signals: list[str] = []
    dimensions = classify_growth_inflation(panel)

    indicator_meta = panel.get("_indicator_meta") or {}

    def fresh_value(indicator: str) -> Any:
        value = panel.get(indicator)
        meta = indicator_meta.get(indicator)
        return (
            value
            if value is not None and isinstance(meta, dict) and meta.get("fresh") is True
            else None
        )

    # Stale or unproven cycle observations cannot vote.
    recession_prob = fresh_value("recproba")  # NY Fed recession prob (%)
    t10y2y = fresh_value("t10y2y")  # spread in % units
    lei_yoy = fresh_value("lei_yoy")  # YoY % change
    hy_oas = fresh_value("bamlh0a0hym2")  # high-yield credit OAS (%)
    vix = fresh_value("vixcls")
    unrate = fresh_value("unrate")
    ism_mfg = fresh_value("ism_mfg")

    # Signal flags (used both for regime + for the LA prompt).
    if t10y2y is not None and float(t10y2y) < 0:
        signals.append("curve_inverted")
    if lei_yoy is not None and float(lei_yoy) < 0:
        signals.append("lei_negative")
    if hy_oas is not None and float(hy_oas) > 4.5:
        signals.append("hy_widening")
    if vix is not None and float(vix) > 25:
        signals.append("vix_elevated")
    if recession_prob is not None and float(recession_prob) > 30:
        signals.append("recession_prob_high")
    if unrate is not None and float(unrate) > 5:
        signals.append("unemployment_elevated")

    resolved_cycle_inputs = sum(
        value is not None
        for value in (recession_prob, t10y2y, lei_yoy, hy_oas, vix, unrate, ism_mfg)
    )

    # Regime decision tree (most-severe wins).
    regime: str
    core_dimensions_resolved = all(
        dimensions[field] != "insufficient_data"
        for field in ("growth_state", "inflation_state")
    ) and float(dimensions.get("confidence") or 0.0) > 0
    if resolved_cycle_inputs < 3 or not core_dimensions_resolved:
        regime = "insufficient_data"
    elif (recession_prob is not None and float(recession_prob) > 40) or (
        lei_yoy is not None and float(lei_yoy) < -2 and hy_oas is not None and float(hy_oas) > 5
    ):
        regime = "recession"
    elif "curve_inverted" in signals and "lei_negative" in signals:
        regime = "late_cycle"
    elif "curve_inverted" in signals or "lei_negative" in signals or "hy_widening" in signals:
        regime = "late_cycle"
    elif ism_mfg is not None and "lei_negative" not in signals and hy_oas is not None and float(hy_oas) < 3:
        regime = "expansion"
    elif (
        (ism_mfg is not None and float(ism_mfg) >= 50)
        or (
            lei_yoy is not None and float(lei_yoy) >= 0
            and t10y2y is not None and float(t10y2y) >= 0
            and hy_oas is not None and float(hy_oas) < 4.5
        )
    ):
        regime = "expansion"
    else:
        regime = "insufficient_data"

    # Rate trend from 10Y direction.
    rate_trend = panel.get("_dgs10_trend") or "stable"  # set by caller if available

    # Expansion score — composite 0..100.
    # Higher = healthier expansion. Each "active signal" subtracts ~12.
    expansion_score = (
        max(0, min(100, 100 - 12 * len(signals)))
        if regime != "insufficient_data" else None
    )

    return {
        "regime": regime,
        "recession_prob": float(recession_prob) if recession_prob is not None else None,
        "expansion_score": expansion_score,
        "rate_trend": rate_trend,
        "active_signals": signals,
        "growth_state": dimensions["growth_state"],
        "inflation_state": dimensions["inflation_state"],
        "growth_level": dimensions["growth_level"],
        "growth_direction": dimensions["growth_direction"],
        "inflation_level": dimensions["inflation_level"],
        "inflation_direction": dimensions["inflation_direction"],
        "growth_inflation_regime": dimensions["growth_inflation_regime"],
        "regime_confidence": dimensions["confidence"],
        "regime_dimensions": dimensions,
    }


def classify_regional_regime(region: str, panel: dict[str, float] | None = None) -> dict:
    """4-state regime classification for EU / JP / CN using regional macro data.

    Falls back to 'expansion' when insufficient data. Same output shape as
    ``classify_regime`` so consumers treat all regions uniformly.
    """
    if panel is None:
        from .macro_panel import get_latest_panel
        panel = get_latest_panel()

    region = region.upper()
    signals: list[str] = []

    if region == "EU":
        gdp = panel.get("eu_gdp_yoy")
        cpi = panel.get("eu_cpi_yoy")
        unr = panel.get("eu_unrate")
        hy = panel.get("eu_hy_oas")
        rate_10y = panel.get("de_10y_monthly")
        inputs = (gdp, cpi, unr, hy, rate_10y)

        if gdp is not None and float(gdp) < 0:
            signals.append("gdp_contracting")
        if cpi is not None and float(cpi) > 4:
            signals.append("inflation_elevated")
        if unr is not None and float(unr) > 8:
            signals.append("unemployment_elevated")
        if hy is not None and float(hy) > 4.5:
            signals.append("hy_widening")
    elif region == "JP":
        gdp = panel.get("jp_gdp_yoy")
        cpi = panel.get("jp_cpi_yoy")
        unr = panel.get("jp_unrate")
        rate_10y = panel.get("jp_10y_monthly")
        inputs = (gdp, cpi, unr, rate_10y)

        if gdp is not None and float(gdp) < 0:
            signals.append("gdp_contracting")
        if cpi is not None and float(cpi) > 3:
            signals.append("inflation_elevated")
        if unr is not None and float(unr) > 3.5:
            signals.append("unemployment_elevated")
    elif region == "CN":
        cpi = panel.get("cn_cpi_yoy")
        pmi = panel.get("cn_pmi")
        inputs = (cpi, pmi)

        if pmi is not None and float(pmi) < 50:
            signals.append("pmi_contraction")
        if cpi is not None and float(cpi) < 0:
            signals.append("deflation_risk")
        if cpi is not None and float(cpi) > 5:
            signals.append("inflation_elevated")
    else:
        return {
            "region": region,
            "regime": "insufficient_data",
            "expansion_score": None,
            "active_signals": [],
        }

    # No regional series populated yet → say so, rather than reporting a
    # confident "expansion / 100" (which would read as maximally healthy for a
    # region we simply have no data on).
    if not any(v is not None for v in inputs):
        return {
            "region": region,
            "regime": "insufficient_data",
            "expansion_score": None,
            "active_signals": [],
        }

    n = len(signals)
    if n >= 3:
        regime = "recession"
    elif n >= 2:
        regime = "late_cycle"
    elif n == 1 and "gdp_contracting" in signals:
        regime = "late_cycle"
    elif n == 1:
        regime = "expansion"
    else:
        regime = "expansion"

    return {
        "region": region,
        "regime": regime,
        "expansion_score": max(0, min(100, 100 - 20 * n)),
        "active_signals": signals,
    }


# ── Persistence ───────────────────────────────────────────────────────


def refresh_macro_regime(conn=None) -> dict:
    """Read the latest panel, classify, persist one row in macro_regime.
    Idempotent on the latest evidence date — re-running a classification
    updates the row in place. Returns the classification dict."""
    owns_conn = conn is None
    if owns_conn:
        try:
            from ..db import get_engine
            conn = get_engine().connect()
        except Exception as e:
            log.warning("macro_regime: db unavailable: %s", e)
            return {}
    try:
        from .macro_panel import get_latest_panel, get_trend

        panel = get_latest_panel(conn, include_metadata=True)
        if not panel:
            log.warning("macro_regime: panel empty, skipping")
            return {}

        # Augment with the 10Y rate trend so the classifier can label it.
        try:
            trend = get_trend("dgs10", lookback_days=90, conn=conn)
            if trend:
                panel = dict(panel)
                panel["_dgs10_trend"] = trend.get("direction") or "stable"
        except Exception:
            pass

        result = classify_regime(panel)
        if not result:
            return {}

        is_pg = conn.engine.dialect.name != "sqlite"
        asof = result.get("regime_dimensions", {}).get("evidence_asof_date")
        if not asof:
            log.warning("macro_regime: no evidence vintage, skipping persistence")
            return {}
        result["asof_date"] = asof
        params = {
            "asof": asof,
            "regime": result["regime"],
            "rp": result.get("recession_prob"),
            "es": result.get("expansion_score"),
            "rt": result.get("rate_trend"),
            "sig": json.dumps(result.get("active_signals") or []),
            "gs": result.get("growth_state"),
            "is": result.get("inflation_state"),
            "rc": result.get("regime_confidence"),
            "dims": json.dumps(result.get("regime_dimensions") or {}),
        }
        if is_pg:
            conn.execute(text("""
                INSERT INTO macro_regime
                  (asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals,
                   growth_state, inflation_state, regime_confidence, regime_dimensions)
                VALUES (:asof, :regime, :rp, :es, :rt, CAST(:sig AS jsonb),
                        :gs, :is, :rc, CAST(:dims AS jsonb))
                ON CONFLICT (asof_date)
                DO UPDATE SET
                  regime = EXCLUDED.regime,
                  recession_prob = EXCLUDED.recession_prob,
                  expansion_score = EXCLUDED.expansion_score,
                  rate_trend = EXCLUDED.rate_trend,
                  active_signals = EXCLUDED.active_signals,
                  growth_state = EXCLUDED.growth_state,
                  inflation_state = EXCLUDED.inflation_state,
                  regime_confidence = EXCLUDED.regime_confidence,
                  regime_dimensions = EXCLUDED.regime_dimensions,
                  generated_at = now()
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO macro_regime
                  (asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals,
                   growth_state, inflation_state, regime_confidence, regime_dimensions)
                VALUES (:asof, :regime, :rp, :es, :rt, :sig, :gs, :is, :rc, :dims)
                ON CONFLICT(asof_date)
                DO UPDATE SET
                  regime = excluded.regime,
                  recession_prob = excluded.recession_prob,
                  expansion_score = excluded.expansion_score,
                  rate_trend = excluded.rate_trend,
                  active_signals = excluded.active_signals,
                  growth_state = excluded.growth_state,
                  inflation_state = excluded.inflation_state,
                  regime_confidence = excluded.regime_confidence,
                  regime_dimensions = excluded.regime_dimensions
            """), params)
        try:
            conn.commit()
        except Exception:
            pass
        log.info(
            "macro_regime: %s · signals=%s · recession_prob=%s",
            result["regime"],
            ",".join(result.get("active_signals") or []),
            result.get("recession_prob"),
        )
        return result
    except Exception as e:
        log.exception("macro_regime: refresh failed: %s", e)
        return {}
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def get_latest_regime(conn=None) -> dict | None:
    """Read the latest classification. Returns None on empty / error."""
    owns_conn = conn is None
    if owns_conn:
        try:
            from ..db import get_engine
            conn = get_engine().connect()
        except Exception:
            return None
    try:
        try:
            row = conn.execute(text("""
                SELECT asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals,
                       growth_state, inflation_state, regime_confidence, regime_dimensions
                FROM macro_regime
                ORDER BY asof_date DESC
                LIMIT 1
            """)).fetchone()
            extended = True
        except Exception:
            # Older local databases may not have run the additive migration.
            # Preserve the old read shape until the next migration run.
            row = conn.execute(text("""
                SELECT asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals
                FROM macro_regime
                ORDER BY asof_date DESC
                LIMIT 1
            """)).fetchone()
            extended = False
        if not row:
            return None
        signals = row[5]
        if isinstance(signals, str):
            try:
                signals = json.loads(signals)
            except Exception:
                signals = []
        dimensions = row[9] if extended else None
        if isinstance(dimensions, str):
            try:
                dimensions = json.loads(dimensions)
            except Exception:
                dimensions = None
        return {
            "asof_date": row[0],
            "regime": row[1],
            "recession_prob": float(row[2]) if row[2] is not None else None,
            "expansion_score": float(row[3]) if row[3] is not None else None,
            "rate_trend": row[4],
            "active_signals": signals or [],
            "growth_state": row[6] if extended else None,
            "inflation_state": row[7] if extended else None,
            "growth_level": (dimensions or {}).get("growth_level")
            if isinstance(dimensions, dict) else None,
            "growth_direction": (dimensions or {}).get("growth_direction")
            if isinstance(dimensions, dict) else None,
            "inflation_level": (dimensions or {}).get("inflation_level")
            if isinstance(dimensions, dict) else None,
            "inflation_direction": (dimensions or {}).get("inflation_direction")
            if isinstance(dimensions, dict) else None,
            "growth_inflation_regime": (dimensions or {}).get("growth_inflation_regime")
            if isinstance(dimensions, dict) else None,
            "regime_confidence": float(row[8]) if extended and row[8] is not None else None,
            "regime_dimensions": dimensions or {},
        }
    except Exception as e:
        log.debug("get_latest_regime failed: %s", e)
        return None
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ── Sector elasticity for scenario tilts ──────────────────────────────


# GICS sector → elasticity multiplier applied to all macro-driven
# bull/bear probability tilts. Cyclicals get the full hit, defensives
# get a fraction. Used by assumptions_researcher._apply_macro_tilt.
SECTOR_ELASTICITY: dict[str, float] = {
    "Industrials": 1.0,
    "Materials": 1.0,
    "Consumer Discretionary": 1.0,
    "Financials": 0.7,
    "Communication Services": 0.7,
    "Energy": 0.7,
    "Information Technology": 0.5,
    "Technology": 0.5,
    "Health Care": 0.5,
    "Healthcare": 0.5,
    "Real Estate": 0.5,
    "Consumer Staples": 0.3,
    "Utilities": 0.3,
}


def sector_elasticity(sector: str | None) -> float:
    """Return the macro-tilt multiplier for a GICS sector. Default 0.7
    when the sector is unknown (mid-band — neither full-cyclical nor
    defensive)."""
    if not sector:
        return 0.7
    return SECTOR_ELASTICITY.get(sector, 0.7)


# ── Regime × sector implication phrases ───────────────────────────────


# Short sell-side-style "implication" strings the LA prompt can cite.
# 4 regimes × 4 sector groups = 16 phrases. Hand-authored so the LA
# doesn't have to synthesise generic macro-cliché.
IMPLICATIONS: dict[str, dict[str, str]] = {
    "expansion": {
        "cyclical":   "Cycle tailwinds support volume growth; watch for margin compression as input costs rise.",
        "defensive":  "Defensives underperform in expansions; thesis must rest on company-specific drivers (pricing, share gains) rather than macro.",
        "financial":  "Steepening curves + benign credit support NIM; loan growth typically lags activity by 2 quarters.",
        "tech_growth":"Risk appetite intact; valuation discipline matters more than usual as multiples expand.",
    },
    "late_cycle": {
        "cyclical":   "Demand sensitivity to slowing PMI is the main bear risk; multiples typically compress 2 quarters before earnings revisions.",
        "defensive":  "Defensive rotation begins late-cycle; relative outperformance likely as cyclicals derate.",
        "financial":  "Credit spread widening leads earnings revisions for capital-markets-exposed names; watch loan-loss provisioning.",
        "tech_growth":"Long-duration multiples vulnerable to rate volatility; FCF-generative names hold up better than story stocks.",
    },
    "recession": {
        "cyclical":   "Earnings cuts already underway; bear case is severity + duration. Inventory + capex deferrals usually mark the trough.",
        "defensive":  "Defensives historically outperform in recessions; relative thesis is strong. Watch for dividend cuts only in over-levered names.",
        "financial":  "Bank earnings face credit losses + curve flattening; capital ratios + reserve coverage are the key bear/bull divides.",
        "tech_growth":"Recession multiples for unprofitable growth are punishing; profitable software/internet names with pricing power are bear-resilient.",
    },
    "recovery": {
        "cyclical":   "Operating leverage works powerfully off cycle trough; consensus typically underestimates the snap-back in EPS.",
        "defensive":  "Defensives lag in early recovery; thesis needs explicit re-rating catalyst (M&A, capital return, segment growth).",
        "financial":  "Steepening curves + improving credit support both sides of the balance sheet; loan demand inflects with confidence.",
        "tech_growth":"Risk-on rotation back to growth typically lasts 2-4 quarters; multiples re-expand before fundamentals fully recover.",
    },
}


def _sector_to_group(sector: str | None) -> str:
    """Map a GICS sector to one of the four implication groups."""
    if not sector:
        return "cyclical"
    s = sector.lower()
    if "industrial" in s or "material" in s or "consumer discretionary" in s or "energy" in s:
        return "cyclical"
    if "staples" in s or "utilit" in s or "real estate" in s or "health" in s:
        return "defensive"
    if "financ" in s:
        return "financial"
    if "tech" in s or "communication" in s or "information" in s:
        return "tech_growth"
    return "cyclical"


def get_implication(regime: str, sector: str | None) -> str:
    """Return the implication phrase for a regime × sector pair."""
    group = _sector_to_group(sector)
    return (IMPLICATIONS.get(regime) or {}).get(group, "")
