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
from datetime import date
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


# ── Regime ruleset ────────────────────────────────────────────────────


def classify_regime(panel: dict[str, float]) -> dict:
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
    Graceful when the panel is sparse — defaults to 'expansion' if no
    signals trip.
    """
    signals: list[str] = []

    # Pull metrics with safe defaults.
    recession_prob = panel.get("recproba")  # NY Fed recession prob (%)
    t10y2y = panel.get("t10y2y")  # spread in % units
    lei_yoy = panel.get("lei_yoy")  # YoY % change
    hy_oas = panel.get("bamlh0a0hym2")  # high-yield credit OAS (%)
    vix = panel.get("vixcls")
    unrate = panel.get("unrate")
    ism_mfg = panel.get("ism_mfg")  # placeholder; series may need swap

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

    # Regime decision tree (most-severe wins).
    regime: str
    if (recession_prob is not None and float(recession_prob) > 40) or (
        lei_yoy is not None and float(lei_yoy) < -2 and hy_oas is not None and float(hy_oas) > 5
    ):
        regime = "recession"
    elif "curve_inverted" in signals and "lei_negative" in signals:
        regime = "late_cycle"
    elif "curve_inverted" in signals or "lei_negative" in signals or "hy_widening" in signals:
        regime = "late_cycle"
    elif ism_mfg is not None and "lei_negative" not in signals and hy_oas is not None and float(hy_oas) < 3:
        regime = "expansion"
    else:
        regime = "expansion"

    # Rate trend from 10Y direction.
    rate_trend = panel.get("_dgs10_trend") or "stable"  # set by caller if available

    # Expansion score — composite 0..100.
    # Higher = healthier expansion. Each "active signal" subtracts ~12.
    expansion_score = max(0, min(100, 100 - 12 * len(signals)))

    return {
        "regime": regime,
        "recession_prob": float(recession_prob) if recession_prob is not None else None,
        "expansion_score": expansion_score,
        "rate_trend": rate_trend,
        "active_signals": signals,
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
    Idempotent on (asof_date) — re-running today's classification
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

        panel = get_latest_panel(conn)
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
        asof = date.today().isoformat()
        params = {
            "asof": asof,
            "regime": result["regime"],
            "rp": result.get("recession_prob"),
            "es": result.get("expansion_score"),
            "rt": result.get("rate_trend"),
            "sig": json.dumps(result.get("active_signals") or []),
        }
        if is_pg:
            conn.execute(text("""
                INSERT INTO macro_regime
                  (asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals)
                VALUES (:asof, :regime, :rp, :es, :rt, CAST(:sig AS jsonb))
                ON CONFLICT (asof_date)
                DO UPDATE SET
                  regime = EXCLUDED.regime,
                  recession_prob = EXCLUDED.recession_prob,
                  expansion_score = EXCLUDED.expansion_score,
                  rate_trend = EXCLUDED.rate_trend,
                  active_signals = EXCLUDED.active_signals,
                  generated_at = now()
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO macro_regime
                  (asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals)
                VALUES (:asof, :regime, :rp, :es, :rt, :sig)
                ON CONFLICT(asof_date)
                DO UPDATE SET
                  regime = excluded.regime,
                  recession_prob = excluded.recession_prob,
                  expansion_score = excluded.expansion_score,
                  rate_trend = excluded.rate_trend,
                  active_signals = excluded.active_signals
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
        row = conn.execute(text("""
            SELECT asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals
            FROM macro_regime
            ORDER BY asof_date DESC
            LIMIT 1
        """)).fetchone()
        if not row:
            return None
        signals = row[5]
        if isinstance(signals, str):
            try:
                signals = json.loads(signals)
            except Exception:
                signals = []
        return {
            "asof_date": row[0],
            "regime": row[1],
            "recession_prob": float(row[2]) if row[2] is not None else None,
            "expansion_score": float(row[3]) if row[3] is not None else None,
            "rate_trend": row[4],
            "active_signals": signals or [],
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
