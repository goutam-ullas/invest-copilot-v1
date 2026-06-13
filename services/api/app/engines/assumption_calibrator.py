"""Per-company DCF assumption calibrator.

Level 1 of the assumption-calibration plan. Deterministic (no LLM) engine
that converts each symbol's revealed fundamentals + peer comps into a row
of `symbol_assumptions`, replacing the module-level globals that
`forward_model.py` has historically used for every company.

The values this engine produces are *starting points*. Levels 2–4 layer on
top:
  • L2: run-time overrides (Lead Analyst agent can bump a value mid-run)
  • L3: Haiku pre-flight agent pre-populates overrides from transcripts
  • L4: quarterly bias corrections derived from realised vs. predicted

Contract: never raises. Per-symbol failures are counted, not escalated.
Gated by ASSUMPTION_CALIBRATOR_ENABLED so rollout is reversible.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Feature flag
# ---------------------------------------------------------------------------
ASSUMPTION_CALIBRATOR_ENABLED = os.getenv(
    "ASSUMPTION_CALIBRATOR_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Level-4 feedback loop — when on, apply (sector, dimension) bias corrections
# before writing the row. Safe to leave off for Level 1; only read the table
# if it exists.
CALIBRATION_FEEDBACK_ENABLED = os.getenv(
    "CALIBRATION_FEEDBACK_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Phase 3B — source the cost-of-debt risk-free base from the live 10y (macro
# panel) instead of the hardcoded 0.042, so the after-tax WACC (Phase 1A) isn't
# anchored to a stale rate. Default off → 0.042, bit-identical to before.
CALIBRATOR_LIVE_RISK_FREE_ENABLED = os.getenv(
    "CALIBRATOR_LIVE_RISK_FREE_ENABLED", "0"
).lower() in ("1", "true", "yes")


def _calibrator_rfr_base() -> float:
    """Risk-free base for the cost-of-debt calc. Live 10y when enabled, else the
    historical 0.042 default; falls back to 0.042 on any lookup failure."""
    if not CALIBRATOR_LIVE_RISK_FREE_ENABLED:
        return 0.042
    try:
        from .macro_panel import get_latest_panel, rfr_indicator_for_region
        panel = get_latest_panel()
        rfr = panel.get(rfr_indicator_for_region(None))  # None → US 10y default
        if rfr is not None and 0.1 < float(rfr) < 12.0:
            return float(rfr) / 100.0
    except Exception:
        pass
    return 0.042

# ---------------------------------------------------------------------------
# Sector cost-of-debt spreads (above the risk-free rate)
# Rough calibration from aggregate corporate-bond indexes. Keeps this engine
# deterministic and self-contained. Can swap to a live FMP bond-yield feed
# in a future PR without changing the engine's public contract.
# ---------------------------------------------------------------------------
_SECTOR_COD_SPREAD = {
    "Technology": 0.010,
    "Information Technology": 0.010,
    "Communication Services": 0.012,
    "Consumer Discretionary": 0.015,
    "Consumer Staples": 0.012,
    "Health Care": 0.012,
    "Healthcare": 0.012,
    "Industrials": 0.015,
    "Materials": 0.018,
    "Energy": 0.022,
    "Utilities": 0.015,
    "Real Estate": 0.020,
    "Financials": 0.015,
    "Financial Services": 0.015,
}
_SECTOR_COD_DEFAULT = 0.018  # ~180 bps over risk-free for unmapped sectors

# ---------------------------------------------------------------------------
# Sector-default equity betas
# Rough broad-market calibration — used only when `symbol_enrichment.beta` is
# missing for a symbol. Without this fallback, `wacc_beta` is written NULL,
# which in turn poisons the Level-3 researcher prompt (`beta=None` echoed
# verbatim) and forces the Haiku packet to either emit nulls or hallucinate.
# We pick sector-typical market betas; they are intentionally conservative
# (1.0-centered, narrow spread) so the fallback does not move valuations a
# lot — its purpose is to replace an absent signal, not to dominate one that
# exists.
# ---------------------------------------------------------------------------
_SECTOR_BETA_DEFAULT = {
    "Technology": 1.25,
    "Information Technology": 1.25,
    "Communication Services": 1.10,
    "Consumer Discretionary": 1.15,
    "Consumer Staples": 0.70,
    "Health Care": 0.95,
    "Healthcare": 0.95,
    "Industrials": 1.05,
    "Materials": 1.15,
    "Energy": 1.30,
    "Utilities": 0.55,
    "Real Estate": 0.95,
    "Financials": 1.20,
    "Financial Services": 1.20,
}
_SECTOR_BETA_FALLBACK = 1.0  # market-neutral for unmapped sectors

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _safe_float(val: Any) -> float | None:
    try:
        if val is None:
            return None
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _sector_cost_of_debt(sector: str | None) -> float:
    """Sector-level spread over risk-free that we'll add to the risk-free
    rate to estimate pre-tax cost of debt."""
    if not sector:
        return _SECTOR_COD_DEFAULT
    return _SECTOR_COD_SPREAD.get(sector.strip(), _SECTOR_COD_DEFAULT)


def _sector_beta_default(sector: str | None) -> float:
    """Sector-typical equity beta for when per-symbol enrichment has none.
    Values are hand-set from broad-market observation; the point isn't
    precision, it's to keep `wacc_beta` populated so downstream WACC + the
    Level-3 researcher prompt don't have to reason about nulls."""
    if not sector:
        return _SECTOR_BETA_FALLBACK
    return _SECTOR_BETA_DEFAULT.get(sector.strip(), _SECTOR_BETA_FALLBACK)


def _sector_mean_reversion(sector: str | None, rev_cagr_3y: float | None) -> float:
    """Blend the company's 3y revenue CAGR toward a sector-typical long-run
    rate. Light-touch: we want the calibrator to nudge outliers, not flatten
    them. Returns a growth rate (decimal) suitable as one input to the
    weighted `growth_base` formula.

    Sector medians are hand-set from rough long-run nominal revenue growth
    benchmarks; they do NOT drive the base case on their own — they're one
    of three weighted inputs (historical, consensus, sector reversion).
    """
    sector_medians = {
        "Technology": 0.12,
        "Information Technology": 0.12,
        "Communication Services": 0.06,
        "Consumer Discretionary": 0.06,
        "Consumer Staples": 0.04,
        "Health Care": 0.07,
        "Healthcare": 0.07,
        "Industrials": 0.05,
        "Materials": 0.04,
        "Energy": 0.03,
        "Utilities": 0.03,
        "Real Estate": 0.04,
        "Financials": 0.05,
        "Financial Services": 0.05,
    }
    median = sector_medians.get((sector or "").strip(), 0.05)
    # Pull toward median only 30% of the way — keep the company's idiosyncrasy.
    if rev_cagr_3y is None:
        return median
    return 0.7 * rev_cagr_3y + 0.3 * median


# ---------------------------------------------------------------------------
# Phase 7.3 — Evidence-based bear calibration
# ---------------------------------------------------------------------------
# Replaces the old `growth_bear = growth_base * 0.3` (floored at 0.0). That
# formula made bear "slower growth," not a real downturn — could never model
# revenue decline. Phase 7.3 triangulates per symbol from historical minima,
# sector templates, and a recession delta.

# Deep-bear CAGR floor per sector — the worst sustained multi-year window
# the sector has historically produced (e.g., Financials 2008 ≈ -12%,
# Energy in commodity troughs ≈ -25%, Utilities rarely contract). Hand-set
# from public history; intentionally conservative so it acts as a floor
# when a specific symbol lacks sufficient history. Sector names match the
# strings in `symbol_enrichment.sector` (both Yahoo Finance variants).
_SECTOR_BEAR_CAGR_FLOOR: dict[str, float] = {
    "Technology":              -0.15,
    "Information Technology":  -0.15,
    "Communication Services":  -0.10,
    "Consumer Discretionary":  -0.15,
    "Consumer Staples":        -0.03,
    "Energy":                  -0.25,
    "Financial Services":      -0.12,
    "Financials":              -0.12,
    "Health Care":             -0.05,
    "Healthcare":              -0.05,
    "Industrials":             -0.08,
    "Materials":               -0.15,
    "Basic Materials":         -0.15,
    "Real Estate":             -0.10,
    "Utilities":               -0.03,
    "_default":                -0.08,
}

# Deep-bear 5-year EBITDA margin compression per sector, in basis points.
# Applied as a delta subtracted from base `margin_y5` to derive
# `margin_y5_bear`. Wider swings in commodity / cyclical sectors.
_SECTOR_BEAR_MARGIN_DELTA_BPS: dict[str, int] = {
    "Technology":              -400,
    "Information Technology":  -400,
    "Communication Services":  -300,
    "Consumer Discretionary":  -400,
    "Consumer Staples":        -150,
    "Energy":                  -800,
    "Financial Services":      -500,
    "Financials":              -500,
    "Health Care":             -200,
    "Healthcare":              -200,
    "Industrials":             -300,
    "Materials":               -500,
    "Basic Materials":         -500,
    "Real Estate":             -300,
    "Utilities":               -100,
    "_default":                -300,
}


def _compute_hist_min_yoy(symbol: str, conn) -> float | None:
    """Minimum observed YoY revenue growth over the most recent FY history.

    Reads the last 6 annual revenue rows from `company_facts` (reuses the
    same concept cascade as forward_model._fetch_concept for Revenues) and
    returns min(yoy_rate_i). None when < 2 years of data.

    This is the "worst observed" floor for bear calibration — if a company
    has never seen revenue decline (e.g. UBER post-IPO), this returns its
    weakest positive year. Combined with sector template and recession
    delta in `_calibrated_growth_bear`, it prevents over-optimistic bears
    for symbols with short histories.
    """
    try:
        from .forward_model import _CONCEPT_MAP
    except Exception:
        return None
    concepts = _CONCEPT_MAP.get("revenue") or ["Revenues"]
    is_sqlite = conn.engine.dialect.name == "sqlite" if hasattr(conn, "engine") else False
    try:
        if is_sqlite:
            # SQLite — IN clause with parameter expansion
            placeholders = ", ".join(f":c{i}" for i in range(len(concepts)))
            sql = (
                "SELECT period_end, value FROM company_facts "
                f"WHERE symbol = :sym AND concept IN ({placeholders}) "
                "AND fp = 'FY' AND unit IN ('USD') AND value > 0 "
                "ORDER BY period_end DESC LIMIT 6"
            )
            params = {"sym": symbol.upper()}
            for i, c in enumerate(concepts):
                params[f"c{i}"] = c
        else:
            # Postgres — ANY() with array
            sql = (
                "SELECT period_end, value FROM company_facts "
                "WHERE symbol = :sym AND concept = ANY(:concepts) "
                "AND fp = 'FY' AND unit IN ('USD') AND value > 0 "
                "ORDER BY period_end DESC LIMIT 6"
            )
            params = {"sym": symbol.upper(), "concepts": list(concepts)}
        rows = conn.execute(text(sql), params).fetchall()
    except Exception as exc:
        log.debug("assumption_calibrator: hist_min_yoy query failed for %s: %s", symbol, exc)
        return None
    if len(rows) < 2:
        return None
    # rows come newest-first; reverse for chronological YoY
    revs: list[float] = []
    for r in rows:
        try:
            v = float(r[1]) if not hasattr(r, "value") else float(r.value)
        except Exception:
            continue
        if v > 0:
            revs.append(v)
    revs.reverse()
    yoys: list[float] = []
    for i in range(1, len(revs)):
        if revs[i - 1] > 0:
            yoys.append(revs[i] / revs[i - 1] - 1.0)
    if not yoys:
        return None
    return min(yoys)


def _calibrated_growth_bear(
    growth_base: float,
    hist_min_yoy: float | None,
    sector_template: float | None,
) -> tuple[float, str]:
    """Evidence-based bear growth. Returns (value, provenance_label).

    Triangulation: each candidate is a defensible bear floor. Take the
    least-negative (most defensible) and clamp so bear is always worse
    than base but never catastrophic.
      - `hist_min_yoy - 0.02`: the worst year observed, minus a 2% buffer
      - `sector_template`: deep-bear floor for the sector
      - `growth_base - 0.15`: "base minus 15pp recession delta" (always a candidate)
    Hard clamp to [-0.10, growth_base * 0.6].
    """
    candidates: list[tuple[float, str]] = []
    candidates.append((growth_base - 0.15, "recession_delta"))
    if hist_min_yoy is not None:
        candidates.append((float(hist_min_yoy) - 0.02, "historical_min"))
    if sector_template is not None:
        candidates.append((float(sector_template), "sector_template"))
    # Pick the LEAST NEGATIVE (max value) — the most defensible bear.
    picked_val, picked_label = max(candidates, key=lambda t: t[0])
    # Clamp: bear must be strictly worse than base (ceiling at base * 0.6)
    # and never catastrophic (floor at -0.10).
    ceiling = growth_base * 0.6
    floored = max(picked_val, -0.10)
    if floored > ceiling:
        return (ceiling, "base_capped")
    if picked_val < -0.10:
        # Hard floor fired — the underlying candidate was more severe than
        # -10% but we clamp. Record that this is the floor, not the raw signal.
        return (-0.10, "hard_floor")
    return (floored, picked_label)


def _calibrated_margin_y5_bear(
    margin_y5_base: float,
    sector_delta_bps: int,
) -> float:
    """Bear-case 5-year EBITDA margin. Applies a sector-specific delta in
    basis points to the base-case `margin_y5`, with a floor at 2% so a
    bear doesn't imply operating losses for companies with positive unit
    economics."""
    delta = float(sector_delta_bps) / 10000.0  # bps → decimal
    return max(float(margin_y5_base) + delta, 0.02)


# ---------------------------------------------------------------------------
# Input gathering (no new API calls — all from local DB / engines)
# ---------------------------------------------------------------------------


def _gather_inputs(symbol: str, region: str, conn) -> dict:
    """Pull everything the calibrator needs for one symbol. Never raises:
    missing sources leave fields as None and lower the final `confidence`."""
    out: dict[str, Any] = {
        "sector": None,
        "beta_enrich": None,
        # F1: regression β from `symbol_beta` (Damodaran-style 2y weekly returns).
        # Calibrator prefers this over FMP profile β when fresh.
        "regression_beta": None,
        "ebitda_margin": None,
        "rev_cagr_3y": None,
        "roe": None,
        "peer_ev_ebitda": None,
        "peer_pe": None,
        "peer_ev_revenue": None,
        "consensus_rev_growth": None,
        "latest_revenue": None,
        "margin_trend": None,
        # Phase 7.3: worst observed YoY revenue growth — bear calibration signal.
        "hist_min_yoy": None,
    }

    # 0. F1 — regression β (audit fix #3). Read latest_levered_beta upstream
    # of the FMP profile β so the calibrator picks up the regression-based
    # signal automatically when it's fresh. Without this, the calibrator
    # silently shadows audit fix #3 with a stale FMP profile β.
    try:
        from .symbol_beta import latest_levered_beta
        out["regression_beta"] = latest_levered_beta(symbol, max_age_days=45)
    except Exception as e:
        log.debug("assumption_calibrator: regression_beta lookup failed for %s: %s", symbol, e)

    # 1. Symbol enrichment — canonical per-symbol metadata
    try:
        from .symbol_enrichment import get_enriched_symbols
        enr = (get_enriched_symbols([symbol], region=region) or {}).get(symbol.upper(), {})
        out["sector"] = enr.get("sector")
        out["beta_enrich"] = _safe_float(enr.get("beta"))
        out["ebitda_margin"] = _safe_float(enr.get("ebitda_margin"))
        out["rev_cagr_3y"] = _safe_float(enr.get("rev_cagr_3y"))
        out["roe"] = _safe_float(enr.get("roe"))
    except Exception as e:
        log.debug("assumption_calibrator: enrichment failed for %s: %s", symbol, e)

    # 2. Peer comps — median multiples for exit-multiple calibration
    try:
        from .comps_engine import fetch_comps
        comps = fetch_comps(symbol) or {}
        pmm = comps.get("peer_median_multiples") or {}
        if isinstance(pmm, dict):
            out["peer_ev_ebitda"] = _safe_float(pmm.get("ev_ebitda"))
            out["peer_pe"] = _safe_float(pmm.get("pe") or pmm.get("pe_fwd"))
            out["peer_ev_revenue"] = _safe_float(pmm.get("ev_revenue"))
    except Exception as e:
        log.debug("assumption_calibrator: comps failed for %s: %s", symbol, e)

    # 3. Consensus — derive near-term revenue growth from ntm_rev vs. latest_rev
    try:
        from .consensus_engine import fetch_consensus_signals
        cons = fetch_consensus_signals(symbol) or {}
        ntm_rev = _safe_float(cons.get("ntm_rev_est"))
        # We'll finish the growth calc once we have latest_revenue from historical.
        out["_ntm_rev_est"] = ntm_rev
    except Exception as e:
        log.debug("assumption_calibrator: consensus failed for %s: %s", symbol, e)

    # 4. Historical from forward_model's extractor — gives latest_revenue +
    #    ebitda margin trend. Reuse rather than replicate the concept parsing.
    try:
        from .forward_model import _extract_historical
        hist = _extract_historical(symbol.upper(), conn) or {}
        out["latest_revenue"] = _safe_float(hist.get("latest_revenue"))
        out["margin_trend"] = _safe_float(hist.get("ebitda_margin_trend"))
        # Phase 7.8c — PREFER historical over enrichment when historical has
        # data. Historical comes from authoritative XBRL filings (company
        # operating income + D&A from 10-K); enrichment often carries a
        # stale Finnhub `operatingMarginTTM` mislabelled as ebitda_margin,
        # systematically understating by D&A (~3-10pp). Multiple Opus
        # smoke caveats called this out (PFE 15.4%, WMT 4.2%, TSLA 4.6%
        # were all Finnhub-op-margin leaking through enrichment). After
        # Phase 7.8c, historical returns None (not 0.15) when data is
        # missing, so `or` fallback to enrichment is clean.
        hist_margin = _safe_float(
            hist.get("ebitda_margin_latest") or hist.get("ebitda_margin_avg")
        )
        if hist_margin is not None:
            out["ebitda_margin"] = hist_margin
            out["_margin_source"] = "xbrl_historical"
        # If historical had nothing (e.g. PFE/JNJ with untagged OI), keep
        # whatever enrichment provided from step 1.
        # Prefer historical rev CAGR if enrichment didn't have one.
        if out["rev_cagr_3y"] is None:
            out["rev_cagr_3y"] = _safe_float(hist.get("rev_cagr_5y"))
    except Exception as e:
        log.debug("assumption_calibrator: historical failed for %s: %s", symbol, e)

    # 4b. Phase 7.3 — minimum observed YoY revenue growth. Separate query
    #     because _extract_historical returns the AVERAGE CAGR, not the per-year
    #     series. This is the "worst year" floor used by _calibrated_growth_bear.
    try:
        out["hist_min_yoy"] = _compute_hist_min_yoy(symbol, conn)
    except Exception as e:
        log.debug("assumption_calibrator: hist_min_yoy failed for %s: %s", symbol, e)

    # Finish consensus growth calc (now that latest_revenue is known)
    ntm_rev = out.pop("_ntm_rev_est", None)
    rev0 = out.get("latest_revenue")
    if ntm_rev and rev0 and rev0 > 0:
        g = ntm_rev / rev0 - 1.0
        out["consensus_rev_growth"] = _clamp(g, -0.20, 0.60)

    # 4.5. SEC EDGAR XBRL fallback — US filers only. Runs before Finnhub
    #     because SEC is the authoritative source for US-listed companies
    #     (tagged line items direct from 10-K filings). ADRs/foreign issuers
    #     are not in SEC's ticker→CIK map, so get_xbrl_fundamentals returns
    #     None and we fall through to Finnhub unchanged.
    if out["rev_cagr_3y"] is None or out["ebitda_margin"] is None:
        try:
            from ..integrations import sec_gov
            sec_data = sec_gov.get_xbrl_fundamentals(symbol) or {}
            if out["rev_cagr_3y"] is None and sec_data.get("rev_cagr_3y") is not None:
                out["rev_cagr_3y"] = float(sec_data["rev_cagr_3y"])
                out["_rev_cagr_source"] = "sec_xbrl"
            if out["ebitda_margin"] is None and sec_data.get("ebitda_margin") is not None:
                out["ebitda_margin"] = float(sec_data["ebitda_margin"])
                out["_margin_source"] = "sec_xbrl"
        except Exception as e:
            log.debug("assumption_calibrator: SEC XBRL fallback for %s: %s", symbol, e)

    # 5. Finnhub basic-financials fallback — fills rev_cagr and margin when
    #    the primary sources (enrichment, SEC XBRL) have nothing. Audited
    #    backward-looking data, more trustworthy than LLM estimates.
    if out["rev_cagr_3y"] is None or out["ebitda_margin"] is None:
        try:
            from ..integrations import finnhub as fh_client
            fb = fh_client.get_basic_financials(symbol) or {}
            if out["rev_cagr_3y"] is None:
                # Finnhub returns percentages (e.g. 13.38 for 13.38%)
                rg = _safe_float(fb.get("revenueGrowth3Y"))
                if rg is None:
                    rg = _safe_float(fb.get("revenueGrowth5Y"))
                if rg is not None:
                    out["rev_cagr_3y"] = rg / 100.0  # Convert from pct to decimal
                    out["_rev_cagr_source"] = "finnhub_fallback"
            if out["ebitda_margin"] is None:
                # operatingMarginTTM is EBIT-based; close enough for calibrator
                om = _safe_float(fb.get("operatingMarginTTM"))
                if om is None:
                    om = _safe_float(fb.get("operatingMarginAnnual"))
                if om is not None:
                    out["ebitda_margin"] = om / 100.0  # Convert from pct to decimal
                    out["_margin_source"] = "finnhub_fallback"
        except Exception as e:
            log.debug("assumption_calibrator: finnhub fallback for %s: %s", symbol, e)

    # 6. L3 researcher packet as tertiary fallback — only used when both
    #    primary sources and Finnhub have nothing. Lower confidence since
    #    this is an LLM-derived estimate, not audited data.
    if out["rev_cagr_3y"] is None:
        try:
            from .assumptions_researcher import _build_packet_validator
            row = conn.execute(text(
                "SELECT research_packet_json FROM symbol_assumptions "
                "WHERE symbol = :sym AND region = :reg "
                "  AND research_packet_json IS NOT NULL"
            ), {"sym": symbol.upper(), "reg": region}).fetchone()
            if row and row[0]:
                import json as _json
                pkt = _json.loads(row[0]) if isinstance(row[0], str) else row[0]
                g_base = (pkt.get("growth") or {}).get("base")
                if g_base is not None and isinstance(g_base, (int, float)):
                    out["rev_cagr_3y"] = float(g_base)
                    out["_rev_cagr_source"] = "researcher_fallback"
        except Exception as e:
            log.debug("assumption_calibrator: researcher fallback for %s: %s", symbol, e)

    return out


# ---------------------------------------------------------------------------
# Deterministic scoring
# ---------------------------------------------------------------------------


def _compute_assumptions(
    inputs: dict,
    bias_corrections: dict[tuple[str, str], float] | None = None,
) -> tuple[dict, dict, float]:
    """Turn raw inputs into a full assumption row + provenance. Returns
    (values, provenance, confidence). Every field falls back to a sane
    default (or None) when the input is missing — the caller is responsible
    for merging with module-level globals at consume time.

    `bias_corrections` is the Level-4 hook: when CALIBRATION_FEEDBACK_ENABLED
    and the caller supplies corrections, we subtract the sector/dimension
    bias from the raw calibrator output before clipping + rounding. Caller
    is expected to no-op if the flag is off — this function trusts what it's
    given and only records "bias_adjusted" in provenance when a correction
    actually fires.
    """

    prov: dict[str, str] = {}
    values: dict[str, Any] = {}
    availability: list[float] = []  # per-input availability (0 or 1), averaged into `confidence`

    sector = inputs.get("sector")
    rev_cagr_3y = inputs.get("rev_cagr_3y")
    consensus_g = inputs.get("consensus_rev_growth")
    rev_cagr_source = inputs.get("_rev_cagr_source")  # "sec_xbrl" | "finnhub_fallback" | "researcher_fallback"
    margin_source = inputs.get("_margin_source")       # "sec_xbrl" | "finnhub_fallback"

    # ── Growth: blended base case from 3 inputs ──────────────────────────
    # 0.5·historical + 0.3·consensus + 0.2·sector reversion
    # Fallback when any component is missing: re-weight remaining inputs.
    hist_w = 0.5 if rev_cagr_3y is not None else 0.0
    cons_w = 0.3 if consensus_g is not None else 0.0
    sect_g = _sector_mean_reversion(sector, rev_cagr_3y)
    sect_w = 0.2  # always available (sector default exists)
    total_w = hist_w + cons_w + sect_w

    if total_w > 0 and (hist_w > 0 or cons_w > 0):
        g_raw = (
            hist_w * (rev_cagr_3y or 0.0)
            + cons_w * (consensus_g or 0.0)
            + sect_w * sect_g
        ) / total_w

        # F4 — consensus-blended growth for re-rating compounders.
        # Stable compounders (COST, KO, PG, JNJ class) where consensus has
        # been raised above trailing 5y systematically get understated by
        # the default 0.5/0.3/0.2 trio (sector pulls toward median, trailing
        # toward old regime). When consensus exceeds trailing by >2pp, the
        # blend should be ~50/50 between trailing and consensus; that
        # captures the re-rating without throwing away historical anchor.
        # Conservative consensus (delta < 2pp) leaves the original blend
        # alone — avoids downward drag from cautious analyst forecasts.
        if (rev_cagr_3y is not None
                and consensus_g is not None
                and consensus_g - rev_cagr_3y > 0.02):
            g_raw = 0.5 * rev_cagr_3y + 0.5 * consensus_g

        # Level 4: subtract sector bias if available. Positive bias means
        # the calibrator has been overestimating — so growth_base_final =
        # raw - bias. The _aggregate_bias helper already clamps bias to
        # ±10pp, so this won't swing wildly.
        bias_applied = False
        if bias_corrections and sector:
            bias = bias_corrections.get((sector, "growth_base"))
            if bias is not None:
                g_raw = g_raw - bias
                bias_applied = True

        growth_base = _clamp(g_raw, 0.02, 0.45)  # Floor at 2% (can't go negative base case in calibrator)
        if bias_applied:
            prov["growth_base"] = "bias_adjusted"
        elif rev_cagr_source:
            prov["growth_base"] = rev_cagr_source  # "sec_xbrl" | "finnhub_fallback" | "researcher_fallback"
        else:
            prov["growth_base"] = "calibrator"
        # Confidence tiered by source fidelity:
        # - researcher_fallback (LLM estimate): 0.4
        # - finnhub_fallback (pre-computed, unaudited): 0.5
        # - sec_xbrl (tagged from 10-K filings, FY endpoints only): 0.85
        # - primary (enrichment + historical): 1.0 or 0.6 per existing logic
        if rev_cagr_source == "researcher_fallback":
            availability.append(0.4)
        elif rev_cagr_source == "finnhub_fallback":
            availability.append(0.5)
        elif rev_cagr_source == "sec_xbrl":
            availability.append(0.85)
        else:
            availability.append(1.0 if (hist_w + cons_w) >= 0.5 else 0.6)
    else:
        growth_base = None
        prov["growth_base"] = "default"
        availability.append(0.0)

    if growth_base is not None:
        growth_bull = _clamp(growth_base * 1.4, 0.05, 0.60)
        prov["growth_bull"] = "calibrator"

        # Phase 7.3: evidence-based bear calibration (flag-gated).
        # Legacy formula (`growth_base * 0.3` floored at 0.0) could never
        # model revenue decline. New path triangulates from historical min,
        # sector template, and recession delta.
        if os.getenv("LA_CALIBRATOR_BEAR_V2", "0").lower() in ("1", "true", "yes"):
            hist_min = inputs.get("hist_min_yoy")
            sector_key = (sector or "").strip()
            sector_template = _SECTOR_BEAR_CAGR_FLOOR.get(sector_key)
            if sector_template is None:
                sector_template = _SECTOR_BEAR_CAGR_FLOOR["_default"]
            growth_bear, bear_prov_label = _calibrated_growth_bear(
                growth_base=growth_base,
                hist_min_yoy=hist_min,
                sector_template=sector_template,
            )
            prov["growth_bear"] = bear_prov_label  # "historical_min" / "sector_template" / "recession_delta" / "hard_floor" / "base_capped"
        else:
            growth_bear = _clamp(growth_base * 0.3, 0.0, 0.40)
            prov["growth_bear"] = "calibrator"
    else:
        growth_bull = None
        growth_bear = None
        prov["growth_bull"] = "default"
        prov["growth_bear"] = "default"

    values["growth_base"] = round(growth_base, 4) if growth_base is not None else None
    values["growth_bull"] = round(growth_bull, 4) if growth_bull is not None else None
    values["growth_bear"] = round(growth_bear, 4) if growth_bear is not None else None

    # ── Margin trajectory ───────────────────────────────────────────────
    margin_latest = inputs.get("ebitda_margin")
    margin_trend = inputs.get("margin_trend") or 0.0
    if margin_latest is not None:
        # Cap margin trend application — abnormal recent years shouldn't
        # extrapolate forever. +/- 100bps/yr is the envelope already used by
        # _project_scenario, so mirror it here.
        trend_per_yr = _clamp(margin_trend * 0.3, -0.01, 0.01)
        # Sector-level margin ceiling (latest + 300 bps). This is intentionally
        # simple — a real ceiling would peer-benchmark; good enough for Level 1.
        margin_ceiling = margin_latest + 0.03
        margin_y5_raw = margin_latest + trend_per_yr * 5
        margin_y5 = _clamp(margin_y5_raw, -0.10, margin_ceiling)
        values["margin_start"] = round(margin_latest, 4)
        values["margin_y5"] = round(margin_y5, 4)
        prov["margin_start"] = margin_source or "calibrator"
        prov["margin_y5"] = margin_source or "calibrator"
        # Same confidence tiering as growth: SEC XBRL (audited filings) >>
        # Finnhub (pre-computed, EBIT-not-EBITDA). Primary stays at 1.0.
        if margin_source == "finnhub_fallback":
            availability.append(0.5)
        elif margin_source == "sec_xbrl":
            availability.append(0.85)
        else:
            availability.append(1.0)

        # Phase 7.3 — bear-case 5-year margin (flag-gated).
        # Sector-level compression delta replaces the archetype's
        # blanket -100 bps/yr. Flag-off skips; forward_model falls
        # back to its archetype.
        if os.getenv("LA_CALIBRATOR_BEAR_V2", "0").lower() in ("1", "true", "yes"):
            sector_key = (sector or "").strip()
            delta_bps = _SECTOR_BEAR_MARGIN_DELTA_BPS.get(sector_key)
            if delta_bps is None:
                delta_bps = _SECTOR_BEAR_MARGIN_DELTA_BPS["_default"]
            margin_y5_bear = _calibrated_margin_y5_bear(
                margin_y5_base=margin_y5,
                sector_delta_bps=delta_bps,
            )
            values["margin_y5_bear"] = round(margin_y5_bear, 4)
            prov["margin_y5_bear"] = "sector_template"
        else:
            values["margin_y5_bear"] = None
            prov["margin_y5_bear"] = "default"
    else:
        values["margin_start"] = None
        values["margin_y5"] = None
        values["margin_y5_bear"] = None
        prov["margin_start"] = "default"
        prov["margin_y5"] = "default"
        prov["margin_y5_bear"] = "default"
        availability.append(0.0)

    # ── Exit multiple from peer median EV/EBITDA ────────────────────────
    peer_ev_ebitda = inputs.get("peer_ev_ebitda")
    if peer_ev_ebitda is not None and 3.0 <= peer_ev_ebitda <= 50.0:
        # Clamp to a sane envelope: sub-3× or 50×+ signals data quality issues.
        values["exit_multiple"] = round(peer_ev_ebitda, 2)
        prov["exit_multiple"] = "calibrator"
        availability.append(1.0)
    else:
        values["exit_multiple"] = None
        prov["exit_multiple"] = "default"
        availability.append(0.0)

    # ── Terminal growth: tier by the company's structural growth profile ─
    # Matches the existing forward_model tiers so on/off is a clean swap.
    if growth_base is not None:
        if growth_base > 0.20:
            tg = 0.045
        elif growth_base > 0.10:
            tg = 0.035
        elif growth_base > 0.03:
            tg = 0.025
        else:
            tg = 0.015
        values["terminal_growth"] = round(tg, 4)
        prov["terminal_growth"] = "calibrator"
    else:
        values["terminal_growth"] = None
        prov["terminal_growth"] = "default"

    # ── WACC inputs ─────────────────────────────────────────────────────
    # Risk-free: still the module default — a Level-1 calibrator shouldn't
    # invent a macro rate per symbol. We ALLOW per-symbol override here so
    # Level 3's researcher can push a different rate if it chooses.
    values["wacc_risk_free"] = None  # forward_model reads its module global
    prov["wacc_risk_free"] = "default"

    # F1 — β resolver chain: regression > FMP profile > sector default.
    # `latest_levered_beta` returns None when the regression row is missing
    # or stale beyond 45d; in that case fall through to the prior FMP/sector
    # path. Provenance flips so an audit on `symbol_assumptions` can see
    # which path ran without needing to re-derive it.
    reg_beta = inputs.get("regression_beta")
    if reg_beta is not None:
        values["wacc_beta"] = round(_clamp(reg_beta, 0.3, 2.5), 3)
        prov["wacc_beta"] = "regression"
        availability.append(1.0)
    elif inputs.get("beta_enrich") is not None:
        values["wacc_beta"] = round(_clamp(inputs["beta_enrich"], 0.3, 2.5), 3)
        prov["wacc_beta"] = "calibrator_fmp"
        availability.append(1.0)
    else:
        # Fall through to a sector-typical beta rather than leaving wacc_beta
        # NULL. Null propagates into the Level-3 researcher prompt (echoed as
        # `beta=None`) and makes the Haiku packet either reject or hallucinate.
        sector_beta = _sector_beta_default(sector)
        values["wacc_beta"] = round(_clamp(sector_beta, 0.3, 2.5), 3)
        prov["wacc_beta"] = "sector_default"
        # Lower availability weight — a sector default is weaker evidence than
        # a real per-symbol beta, so `confidence` should reflect the gap.
        availability.append(0.3)

    # Cost of debt: sector spread + risk-free default. Flows into a weighted-
    # average cost of capital calc downstream — not used by today's WACC
    # formula, but available once we fold debt weighting in.
    cod = _sector_cost_of_debt(sector) + _calibrator_rfr_base()  # live 10y when enabled, else 0.042
    values["wacc_cost_of_debt"] = round(cod, 4)
    prov["wacc_cost_of_debt"] = "calibrator"

    # ── Confidence ──────────────────────────────────────────────────────
    confidence = (sum(availability) / len(availability)) if availability else 0.0
    # Level-4 bias correction (if any) was already applied inline above
    # on growth_base. Other dimensions will hook in the same way as new
    # signals come online.

    return values, prov, round(confidence, 3)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _upsert_row(
    conn,
    symbol: str,
    region: str,
    values: dict,
    prov: dict,
    confidence: float,
    is_sqlite: bool,
) -> None:
    """Upsert into symbol_assumptions AND append to symbol_assumptions_history."""
    prov_json = json.dumps(prov)

    params = {
        "sym": symbol.upper(),
        "reg": region,
        "gb": values.get("growth_base"),
        "gbull": values.get("growth_bull"),
        "gbear": values.get("growth_bear"),
        "ms": values.get("margin_start"),
        "my5": values.get("margin_y5"),
        "my5_bear": values.get("margin_y5_bear"),  # Phase 7.3
        "em": values.get("exit_multiple"),
        "tg": values.get("terminal_growth"),
        "wrf": values.get("wacc_risk_free"),
        "wb": values.get("wacc_beta"),
        "wcod": values.get("wacc_cost_of_debt"),
        "conf": confidence,
        "prov": prov_json,
    }

    if is_sqlite:
        # SQLite 3.24+ supports ON CONFLICT DO UPDATE. updated_at uses
        # CURRENT_TIMESTAMP in both branches.
        conn.execute(text("""
            INSERT INTO symbol_assumptions
              (symbol, region, growth_base, growth_bull, growth_bear,
               margin_start, margin_y5, margin_y5_bear, exit_multiple, terminal_growth,
               wacc_risk_free, wacc_beta, wacc_cost_of_debt,
               confidence, source_provenance, updated_at)
            VALUES
              (:sym, :reg, :gb, :gbull, :gbear,
               :ms, :my5, :my5_bear, :em, :tg,
               :wrf, :wb, :wcod,
               :conf, :prov, CURRENT_TIMESTAMP)
            ON CONFLICT (symbol, region) DO UPDATE SET
              growth_base = excluded.growth_base,
              growth_bull = excluded.growth_bull,
              growth_bear = excluded.growth_bear,
              margin_start = excluded.margin_start,
              margin_y5 = excluded.margin_y5,
              margin_y5_bear = excluded.margin_y5_bear,
              exit_multiple = excluded.exit_multiple,
              terminal_growth = excluded.terminal_growth,
              wacc_risk_free = excluded.wacc_risk_free,
              wacc_beta = excluded.wacc_beta,
              wacc_cost_of_debt = excluded.wacc_cost_of_debt,
              confidence = excluded.confidence,
              source_provenance = excluded.source_provenance,
              updated_at = CURRENT_TIMESTAMP
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO symbol_assumptions
              (symbol, region, growth_base, growth_bull, growth_bear,
               margin_start, margin_y5, margin_y5_bear, exit_multiple, terminal_growth,
               wacc_risk_free, wacc_beta, wacc_cost_of_debt,
               confidence, source_provenance, updated_at)
            VALUES
              (:sym, :reg, :gb, :gbull, :gbear,
               :ms, :my5, :my5_bear, :em, :tg,
               :wrf, :wb, :wcod,
               :conf, CAST(:prov AS JSONB), now())
            ON CONFLICT (symbol, region) DO UPDATE SET
              growth_base = EXCLUDED.growth_base,
              growth_bull = EXCLUDED.growth_bull,
              growth_bear = EXCLUDED.growth_bear,
              margin_start = EXCLUDED.margin_start,
              margin_y5 = EXCLUDED.margin_y5,
              margin_y5_bear = EXCLUDED.margin_y5_bear,
              exit_multiple = EXCLUDED.exit_multiple,
              terminal_growth = EXCLUDED.terminal_growth,
              wacc_risk_free = EXCLUDED.wacc_risk_free,
              wacc_beta = EXCLUDED.wacc_beta,
              wacc_cost_of_debt = EXCLUDED.wacc_cost_of_debt,
              confidence = EXCLUDED.confidence,
              source_provenance = EXCLUDED.source_provenance,
              updated_at = now()
        """), params)

    # Append to history. One row per calibration run is cheap; feedback-loop
    # regressions (Level 4) need the time series.
    if is_sqlite:
        conn.execute(text("""
            INSERT INTO symbol_assumptions_history
              (symbol, region, snapshot_ts, growth_base, growth_bull, growth_bear,
               margin_start, margin_y5, margin_y5_bear, exit_multiple, terminal_growth,
               wacc_risk_free, wacc_beta, wacc_cost_of_debt,
               confidence, source_provenance)
            VALUES
              (:sym, :reg, CURRENT_TIMESTAMP, :gb, :gbull, :gbear,
               :ms, :my5, :my5_bear, :em, :tg,
               :wrf, :wb, :wcod,
               :conf, :prov)
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO symbol_assumptions_history
              (symbol, region, snapshot_ts, growth_base, growth_bull, growth_bear,
               margin_start, margin_y5, margin_y5_bear, exit_multiple, terminal_growth,
               wacc_risk_free, wacc_beta, wacc_cost_of_debt,
               confidence, source_provenance)
            VALUES
              (:sym, :reg, now(), :gb, :gbull, :gbear,
               :ms, :my5, :my5_bear, :em, :tg,
               :wrf, :wb, :wcod,
               :conf, CAST(:prov AS JSONB))
        """), params)


# ---------------------------------------------------------------------------
# Public single-symbol API — used by tests and ad-hoc callers
# ---------------------------------------------------------------------------


def _maybe_load_bias_corrections(conn) -> dict[tuple[str, str], float]:
    """Thin wrapper around the Level-4 bias table. Returns an empty map
    when the flag is off or the table isn't there — the caller-agnostic
    way to keep the Level-1 hot path unchanged when Level 4 hasn't been
    enabled yet."""
    if not CALIBRATION_FEEDBACK_ENABLED:
        return {}
    try:
        from .assumption_calibration_feedback import load_bias_corrections
        return load_bias_corrections(conn=conn) or {}
    except Exception as e:
        log.debug("_maybe_load_bias_corrections failed: %s", e)
        return {}


def calibrate_symbol(symbol: str, region: str = "us", conn=None) -> dict | None:
    """Calibrate one symbol. Returns the row dict (with provenance +
    confidence) or None if no inputs were available. Does NOT persist —
    call from `run_assumption_calibration` for batch persistence, or use
    `calibrate_and_persist` for one-off writes."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    owns_conn = False
    if conn is None:
        eng = get_engine()
        conn = eng.connect()
        owns_conn = True

    try:
        inputs = _gather_inputs(sym, region, conn)
        bias = _maybe_load_bias_corrections(conn)
        values, prov, conf = _compute_assumptions(inputs, bias_corrections=bias)
    finally:
        if owns_conn:
            conn.close()

    # If literally every "real" signal fell back to default, skip. Note:
    # `wacc_beta` is intentionally omitted from this guard — it now always
    # carries a sector-default value, so including it would defeat the
    # purpose (no row would ever be skipped even when all primary signals
    # are missing). We gate on growth/margin/exit-multiple, the three
    # dimensions that actually require real-world inputs.
    if all(v is None for v in (
        values.get("growth_base"), values.get("margin_start"),
        values.get("exit_multiple"),
    )):
        return None

    return {
        **values,
        "symbol": sym,
        "region": region,
        "confidence": conf,
        "source_provenance": prov,
    }


def calibrate_and_persist(symbol: str, region: str = "us") -> dict | None:
    """Calibrate + write in a single short-lived connection. For one-offs."""
    eng = get_engine()
    with eng.connect() as conn:
        inputs = _gather_inputs(symbol.strip().upper(), region, conn)
        bias = _maybe_load_bias_corrections(conn)
        values, prov, conf = _compute_assumptions(inputs, bias_corrections=bias)

        if all(v is None for v in (
            values.get("growth_base"), values.get("margin_start"),
            values.get("exit_multiple"),
        )):
            return None

        is_sqlite = conn.engine.dialect.name == "sqlite"
        _upsert_row(conn, symbol, region, values, prov, conf, is_sqlite)
        conn.commit()

        return {
            **values,
            "symbol": symbol.strip().upper(),
            "region": region,
            "confidence": conf,
            "source_provenance": prov,
        }


# ---------------------------------------------------------------------------
# Public batch entry point
# ---------------------------------------------------------------------------


def run_assumption_calibration(symbols: list[str], region: str = "us") -> dict:
    """
    Batch calibrate a list of symbols. Follows the forensic_signals/
    consensus_engine template: returns {"ok": bool, "count": int, "errors": int}.
    Never raises.

    Gated by ASSUMPTION_CALIBRATOR_ENABLED. When the flag is off, returns
    {ok: true, skipped: true} without touching the DB so scheduler runs
    during rollout are a no-op.
    """
    if not ASSUMPTION_CALIBRATOR_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    if not symbols:
        return {"ok": True, "count": 0, "errors": 0}

    count = 0
    errors = 0

    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"

        # Load bias corrections ONCE for the batch — they're a small
        # sector→float map, no reason to re-read per symbol.
        bias_corrections: dict[tuple[str, str], float] = {}
        if CALIBRATION_FEEDBACK_ENABLED:
            try:
                from .assumption_calibration_feedback import load_bias_corrections
                bias_corrections = load_bias_corrections() or {}
            except Exception as e:
                log.debug("run_assumption_calibration: bias load failed: %s", e)

        for symbol in symbols:
            sym = (symbol or "").strip().upper()
            if not sym:
                continue
            try:
                with eng.connect() as conn:
                    inputs = _gather_inputs(sym, region, conn)
                    values, prov, conf = _compute_assumptions(
                        inputs, bias_corrections=bias_corrections
                    )

                    # Skip symbols with zero usable inputs — writing a row of
                    # all nulls would pollute the table. `wacc_beta` is
                    # excluded from this guard because it now always falls
                    # through to a sector default (see _sector_beta_default).
                    if all(v is None for v in (
                        values.get("growth_base"), values.get("margin_start"),
                        values.get("exit_multiple"),
                    )):
                        continue

                    _upsert_row(conn, sym, region, values, prov, conf, is_sqlite)
                    conn.commit()

                count += 1

                # Freshness tracking — same pattern as forensic_signals.
                try:
                    from .symbol_priority import mark_refreshed
                    mark_refreshed(sym, "assumptions", region)
                except Exception:
                    pass

            except Exception as e:
                log.warning(
                    "assumption_calibrator: error processing %s: %s", sym, e
                )
                errors += 1

        return {"ok": True, "count": count, "errors": errors}

    except Exception as e:
        log.exception("run_assumption_calibration failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Lookup helper — used by forward_model + analyst_tools
# ---------------------------------------------------------------------------


def load_symbol_assumptions(
    symbol: str, region: str = "us", conn=None
) -> dict | None:
    """Return the latest `symbol_assumptions` row for (symbol, region), or
    None if the calibrator hasn't run yet for this symbol. Never raises.

    This is the read-side counterpart used by `forward_model._load_symbol_assumptions`
    and `analyst_tools._handle_run_custom_dcf`. Putting it here keeps the
    read/write shape symmetric in one place.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    owns_conn = False
    if conn is None:
        try:
            eng = get_engine()
            conn = eng.connect()
            owns_conn = True
        except Exception:
            return None

    try:
        # Phase 7.3 added `margin_y5_bear`. Use a defensive SELECT that
        # survives older schemas (before migration 0108): try the new
        # shape first, fall back on error.
        try:
            row = conn.execute(text("""
                SELECT growth_base, growth_bull, growth_bear,
                       margin_start, margin_y5,
                       exit_multiple, terminal_growth,
                       wacc_risk_free, wacc_beta, wacc_cost_of_debt,
                       confidence, source_provenance, margin_y5_bear
                FROM symbol_assumptions
                WHERE symbol = :sym AND region = :reg
            """), {"sym": sym, "reg": region}).fetchone()
            _has_bear_margin = True
        except Exception:
            row = conn.execute(text("""
                SELECT growth_base, growth_bull, growth_bear,
                       margin_start, margin_y5,
                       exit_multiple, terminal_growth,
                       wacc_risk_free, wacc_beta, wacc_cost_of_debt,
                       confidence, source_provenance
                FROM symbol_assumptions
                WHERE symbol = :sym AND region = :reg
            """), {"sym": sym, "reg": region}).fetchone()
            _has_bear_margin = False
    except Exception as e:
        log.debug("load_symbol_assumptions(%s) failed: %s", sym, e)
        if owns_conn:
            try:
                conn.close()
            except Exception:
                pass
        return None

    if owns_conn:
        try:
            conn.close()
        except Exception:
            pass

    if row is None:
        return None

    # Parse provenance JSON if stored as string (sqlite TEXT path)
    prov_raw = row[11]
    if isinstance(prov_raw, str):
        try:
            prov = json.loads(prov_raw)
        except Exception:
            prov = {}
    else:
        prov = prov_raw or {}

    out = {
        "growth_base": row[0],
        "growth_bull": row[1],
        "growth_bear": row[2],
        "margin_start": row[3],
        "margin_y5": row[4],
        "exit_multiple": row[5],
        "terminal_growth": row[6],
        "wacc_risk_free": row[7],
        "wacc_beta": row[8],
        "wacc_cost_of_debt": row[9],
        "confidence": row[10],
        "source_provenance": prov,
    }
    if _has_bear_margin and len(row) > 12:
        out["margin_y5_bear"] = row[12]
    return out
