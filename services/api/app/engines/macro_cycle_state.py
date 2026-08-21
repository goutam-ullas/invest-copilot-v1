# app/engines/macro_cycle_state.py
"""Dalio-engine Phase 1: per-country cycle STATE vectors (us/ea/jp/gb/cn).

Five deterministic sub-modules, each an explicit template with named inputs:
  1. STDC   — 6-phase short-term debt-cycle state machine (template: GDP gap /
              slack, inflation vs target, credit growth, policy direction,
              curve slope, activity momentum)
  2. LTDC   — long-term debt-cycle gauges (Δ3y credit/GDP vs the +20pp bubble
              marker, Hamilton-projection credit gap — NEVER an HP filter,
              DSR own-history z, policy distance-to-zero)
  3. MP     — MP1/MP2/MP3 monetary-regime ladder (rate floor -> QE -> deficit
              monetization; MP3 requires measured CB absorption of issuance)
  4. FISCAL — debt dynamics identity Δd = pd + (r−g)/(1+g)·d₋₁ + sfa and
              Dalio's ratios (interest/revenue, debt/revenue, deficit vs 3%)
  5. EXTERNAL — reserve-currency share trends (COFER), foreign holdings of
              debt, auction-demand deterioration

EPISTEMIC CONTRACT: every output row is a STATE VARIABLE. Cycle-timing is
structurally unvalidatable as alpha under the house gates (~11 independent
cycles since 1950); these states may ONLY be consumed as descriptive context,
pre-declared covariates/strata, or diversifier/hedge-book conditioning — never
as a standalone trading signal. Provenance carries this classification.

Data: `macro_country_series` (availability-filtered current snapshots via
published_at <= as_of; not historical PIT), `macro_fred_series` (daily market
series, same-day publication). All fetches degrade gracefully —
a missing input lowers `confidence` and is listed in provenance, never raises.
"""
from __future__ import annotations

import json
import hashlib
import logging
import os
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from sqlalchemy import text

from ..db import get_engine
from .macro_sources.fiscal_client import FISCAL_GROUP_SOURCES, FISCAL_MIRROR_SERIES

log = logging.getLogger(__name__)

MACRO_CYCLE_STATE_ENABLED = os.getenv("MACRO_CYCLE_STATE_ENABLED", "1").lower() in ("1", "true", "yes")

REGIONS: tuple[str, ...] = ("us", "ea", "jp", "gb", "cn")
CLASSIFICATION = "state_variable — not validated as a signal"
ENGINE_VERSION = "macro_cycle_state:current-state-research:v5"
_N_MODULES = 7  # stdc, ltdc, mp, fiscal, external, expectations, actors
MAX_CURRENT_ANCHOR_AGE_DAYS = 7
_MODEL_DEPENDENCIES = (
    "macro_cycle_state.py",
    "macro_surprises.py",
    "macro_sources/bis_client.py",
    "macro_sources/country_indicators.py",
    "macro_sources/expectations_client.py",
    "macro_sources/fiscal_client.py",
    "macro_sources/imf_client.py",
)

_INFLATION_TARGET = {"us": 2.0, "ea": 2.0, "jp": 2.0, "gb": 2.0, "cn": 3.0}
_REGION_CCY = {"us": "usd", "ea": "eur", "jp": "jpy", "gb": "gbp", "cn": "cny"}
_SERIES_SOURCES = {
    "cpi_yoy": "bis", "policy_rate": "bis", "tc_private_pgdp": "bis",
    "tc_govt_pgdp": "bis", "dsr_private": "bis", "credit_gap_bis": "bis",
    "unemployment": "fred", "gdp_real": "fred", "gdp_potential": "fred",
    "gdp_nominal": "fred", "capacity_util": "fred", "rate_10y": "fred",
    "cb_balance_sheet_usd_mn": "fred", "cb_balance_sheet_100mn_jpy": "fred",
    "mts_deficit_usd_mn": "fred", "mts_receipts_usd_mn": "fred",
    "foreign_holdings_usd_bn": "fred", "interest_expense_usd": "fiscaldata",
    "debt_outstanding_usd": "fiscaldata", "soma_total_usd": "nyfed",
    "auction_dealer_share_notes": "treasurydirect",
}
_SERIES_MAX_AGE_DAYS = {
    "cpi_yoy": 75, "policy_rate": 75, "unemployment": 90,
    "gdp_real": 240, "gdp_potential": 240, "gdp_nominal": 240,
    "capacity_util": 75, "rate_10y": 75,
    "tc_private_pgdp": 300, "tc_govt_pgdp": 300, "dsr_private": 300,
    "credit_gap_bis": 300, "cb_balance_sheet_usd_mn": 75,
    "cb_balance_sheet_100mn_jpy": 90, "mts_deficit_usd_mn": 75,
    "mts_receipts_usd_mn": 75, "interest_expense_usd": 75,
    "debt_outstanding_usd": 45, "soma_total_usd": 45,
    "foreign_holdings_usd_bn": 300, "auction_dealer_share_notes": 75,
    "auction_btc_notes": 75, "auction_btc_bonds": 75,
    "auction_dealer_share_bonds": 75,
    "auction_indirect_share_notes": 75, "auction_indirect_share_bonds": 75,
}
_SEALED_COUNTRY_INDICATOR_SERIES = {
    "unemployment", "gdp_real", "gdp_potential", "gdp_nominal",
    "capacity_util", "core_pce_index", "rate_10y",
}

# Seal groups and which rows each governs. 'fred' rows are split between
# country_indicators and the fiscal mirrors by series_id (disjoint by
# construction). 'expectations' governs macro_expectations (a different table —
# see _group_actual_rows), sealed by expectations_client.run_weo_ingest.
_SEAL_GROUPS: tuple[str, ...] = ("bis", "country_indicators", "fiscal", "imf_cofer", "expectations")


def _group_row_predicate(group: str):
    if group == "bis":
        return lambda src, sid: src == "bis"
    if group == "country_indicators":
        return lambda src, sid: src == "fred" and sid in _SEALED_COUNTRY_INDICATOR_SERIES
    if group == "fiscal":
        return lambda src, sid: src in FISCAL_GROUP_SOURCES or (src == "fred" and sid in FISCAL_MIRROR_SERIES)
    if group == "imf_cofer":
        return lambda src, sid: src == "imf_cofer"
    raise ValueError(f"unknown seal group: {group}")


def _module_seal_requirements(region: str) -> dict[str, set[str]]:
    """Which verified seal groups each assembled sub-module needs per region."""
    return {
        # b/s series exist only for us/ea/jp (fiscal-group mirrors); gb/cn MP
        # runs on sealed BIS policy alone (indeterminate at the floor).
        "mp": {"bis", "fiscal"} if region in ("us", "ea", "jp") else {"bis"},
        "fiscal": {"fiscal"} if region == "us" else {"bis", "country_indicators"},
        "external": {"imf_cofer"} | ({"fiscal"} if region == "us" else set()),
        "expectations": {"expectations", "bis"},
        # Actor data (auctions/SOMA/foreign) is the fiscal group; us-only.
        "actors": {"fiscal"},
    }

# Template asset-map priors per STDC phase (How the Economic Machine Works).
# PRIORS ONLY — never validated as signals; surfaced for research context.
# JST panel calibration (result-dalio-template-validation-v1): the templates'
# DIRECTIONAL claims validated (credit run-up, equity underperformance, output
# contraction); the SEVERITY claims (−50% equities, lost-decade recoveries,
# debt/GDP rising through the bust) hold only in the depression TAIL — the
# median systemic crisis recovers in ~2 years and mildly deleverages.
_PHASE_ASSET_PRIORS = {
    "early_cycle": "template prior: equities best; inflation hedges/commodities worst",
    "mid_cycle": "template prior: moderate equity gains; rates becalmed",
    "late_cycle": "template prior: inflation hedges best; equities last advance",
    "tightening": "template prior: equities fall before the economy turns",
    "recession_tight": "template prior: equities/commodities fall; policy not yet easing",
    "recession_easing": "template prior: equities rise before the economy turns up",
}


# --------------------------------------------------------------------------- #
# Series access (PIT)                                                         #
# --------------------------------------------------------------------------- #
def _country_series(conn, region: str, series_id: str, as_of: str, source: str | None = None) -> list[tuple[str, float]]:
    """Ascending [(date, value)] from macro_country_series with published_at <= as_of."""
    try:
        governed_source = source or _SERIES_SOURCES.get(series_id)
        if not governed_source and not series_id.startswith("cofer_share_"):
            log.warning("cycle_state: no governed provider for %s", series_id)
            return []
        governed_source = governed_source or "imf_cofer"
        rows = conn.execute(
            text(
                f"""
                SELECT date, value FROM macro_country_series
                WHERE region=:r AND series_id=:sid AND value IS NOT NULL
                  AND published_at <= :asof AND source=:src
                ORDER BY date
                """
            ),
            {"r": region, "sid": series_id, "asof": as_of, "src": governed_source},
        ).fetchall()
        series = [(str(r[0])[:10], float(r[1])) for r in rows]
        if series:
            maximum_age = 300 if series_id.startswith("cofer_share_") else _SERIES_MAX_AGE_DAYS[series_id]
            # Age off the newest REALIZED observation, not the newest row. A
            # projection series (gdp_potential, release-dated from ALFRED since
            # 2026-08-21) legitimately carries rows dated years into the future,
            # and measuring staleness against those would peg the age at a
            # negative number forever — the guard would never fire again even if
            # the ingest died. For a backward-looking series every row already
            # satisfies date <= as_of, so this is a no-op there.
            realized = [d for d, _ in series if d <= as_of[:10]]
            if not realized:
                return []
            if (date_cls.fromisoformat(as_of) - date_cls.fromisoformat(realized[-1])).days > maximum_age:
                return []
        return series
    except Exception as e:
        log.warning("cycle_state: _country_series(%s,%s) failed: %s", region, series_id, e)
        return []


def _fred_series(conn, series_id: str, as_of: str, region: str = "us") -> list[tuple[str, float]]:
    """Daily market series from macro_fred_series (same-day publication assumed)."""
    try:
        rows = conn.execute(
            text(
                """
                SELECT date, value FROM macro_fred_series
                WHERE region=:r AND series_id=:sid AND value IS NOT NULL AND date <= :asof
                ORDER BY date
                """
            ),
            {"r": region, "sid": series_id, "asof": as_of},
        ).fetchall()
        series = [(str(r[0])[:10], float(r[1])) for r in rows]
        if series and (date_cls.fromisoformat(as_of) - date_cls.fromisoformat(series[-1][0])).days > 14:
            return []
        return series
    except Exception as e:
        log.warning("cycle_state: _fred_series(%s) failed: %s", series_id, e)
        return []


# --------------------------------------------------------------------------- #
# Math utilities                                                              #
# --------------------------------------------------------------------------- #
def _latest(series: list[tuple[str, float]]) -> tuple[str, float] | None:
    return series[-1] if series else None


def _value_asof_offset(series: list[tuple[str, float]], months_back: int) -> float | None:
    """Value in the exact calendar month at the governed month offset."""
    if not series:
        return None
    last_d = date_cls.fromisoformat(series[-1][0])
    month_index = last_d.year * 12 + last_d.month - 1 - months_back
    target_year, target_month = divmod(month_index, 12)
    target_key = f"{target_year:04d}-{target_month + 1:02d}"
    by_month = {observed_at[:7]: value for observed_at, value in series}
    return by_month.get(target_key)


def _trailing_complete_months(series: list[tuple[str, float]], count: int) -> list[tuple[str, float]]:
    by_month = {observed_at[:7]: (observed_at, value) for observed_at, value in series}
    if not by_month:
        return []
    latest = date_cls.fromisoformat(series[-1][0])
    required = []
    for offset in range(count - 1, -1, -1):
        index = latest.year * 12 + latest.month - 1 - offset
        year, month = divmod(index, 12)
        key = f"{year:04d}-{month + 1:02d}"
        if key not in by_month:
            return []
        required.append(by_month[key])
    return required


def _shared_trailing_complete_months(
    series_by_name: dict[str, list[tuple[str, float]]], count: int
) -> dict[str, list[tuple[str, float]]]:
    if not series_by_name or any(not series for series in series_by_name.values()):
        return {}
    by_name_month = {
        name: {observed_at[:7]: (observed_at, value) for observed_at, value in series}
        for name, series in series_by_name.items()
    }
    common_months = set.intersection(*(set(values) for values in by_name_month.values()))
    if not common_months:
        return {}
    latest_key = max(common_months)
    latest = date_cls.fromisoformat(f"{latest_key}-01")
    required_keys = []
    for offset in range(count - 1, -1, -1):
        index = latest.year * 12 + latest.month - 1 - offset
        year, month = divmod(index, 12)
        required_keys.append(f"{year:04d}-{month + 1:02d}")
    if any(key not in common_months for key in required_keys):
        return {}
    return {
        name: [months[key] for key in required_keys]
        for name, months in by_name_month.items()
    }


def _utc_today() -> date_cls:
    return datetime.now(timezone.utc).date()


def _validate_current_anchor(as_of: str) -> date_cls:
    anchor = date_cls.fromisoformat(as_of)
    today = _utc_today()
    if anchor > today or (today - anchor).days > MAX_CURRENT_ANCHOR_AGE_DAYS:
        raise ValueError("macro cycle state supports current anchors only; historical PIT is not authorized")
    return anchor


def _delta(series: list[tuple[str, float]], months_back: int) -> float | None:
    cur = _latest(series)
    prev = _value_asof_offset(series, months_back)
    if cur is None or prev is None:
        return None
    return cur[1] - prev


def _yoy_pct(series: list[tuple[str, float]]) -> float | None:
    cur = _latest(series)
    prev = _value_asof_offset(series, 12)
    if cur is None or prev is None or prev == 0:
        return None
    return (cur[1] / prev - 1.0) * 100.0


def _pctile(series_values: list[float], value: float) -> float | None:
    if len(series_values) < 20:
        return None
    arr = np.asarray(series_values, dtype=float)
    return float((arr <= value).mean() * 100.0)


def _zscore(series_values: list[float], value: float, min_n: int = 20) -> float | None:
    if len(series_values) < min_n:
        return None
    arr = np.asarray(series_values, dtype=float)
    sd = float(arr.std())
    if sd <= 0:
        return None
    return float((value - arr.mean()) / sd)


def hamilton_gap(series: list[tuple[str, float]], h: int = 8, lags: int = 4, min_obs: int = 40) -> dict | None:
    """One-sided Hamilton (2018) projection gap for a QUARTERLY-ish series.

    Regress y_t on [1, y_{t-h}, ..., y_{t-h-lags+1}] using all data <= as_of
    (the series is already PIT-truncated), predict y at the end point, and
    return the residual — the real-time-safe replacement for the HP filter
    (whose one-sided end-point drift is disqualifying; Edge-Meisenzahl, Fed
    IFDP 1307, Hamilton 2018).
    """
    vals = [v for _, v in series if np.isfinite(v)]
    n = len(vals)
    if n < max(min_obs, h + lags + 8):
        return None
    y = np.asarray(vals, dtype=float)
    rows_x, rows_y = [], []
    for t in range(h + lags - 1, n):
        rows_x.append([1.0] + [y[t - h - j] for j in range(lags)])
        rows_y.append(y[t])
    X = np.asarray(rows_x)
    Y = np.asarray(rows_y)
    try:
        beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    except Exception:
        return None
    resid = Y - X @ beta
    gap_now = float(resid[-1])
    sd = float(resid.std()) or None
    return {
        "gap": gap_now,
        "gap_z": (gap_now / sd) if sd else None,
        "gap_pctile": _pctile(list(resid), gap_now),
        "n_obs": n,
        "method": "hamilton_projection(h=%d,lags=%d)" % (h, lags),
    }


# --------------------------------------------------------------------------- #
# 1. STDC phase machine                                                       #
# --------------------------------------------------------------------------- #
def compute_stdc(conn, region: str, as_of: str) -> dict:
    sig: dict = {}
    inputs_used: dict[str, str] = {}

    def _track(name: str, series: list[tuple[str, float]]) -> list[tuple[str, float]]:
        if series:
            inputs_used[name] = series[-1][0]
        return series

    cpi = _track("cpi_yoy", _country_series(conn, region, "cpi_yoy", as_of))
    policy = _track("policy_rate", _country_series(conn, region, "policy_rate", as_of))
    credit = _track("tc_private_pgdp", _country_series(conn, region, "tc_private_pgdp", as_of))
    unemp = _track("unemployment", _country_series(conn, region, "unemployment", as_of))
    gdp_real = _track("gdp_real", _country_series(conn, region, "gdp_real", as_of))

    # All assembled-state inputs stay on manifest-sealed macro_country_series.
    if region == "us":
        gdp_pot = _track("gdp_potential", _country_series(conn, region, "gdp_potential", as_of))
        long_rate = _track("rate_10y", _country_series(conn, region, "rate_10y", as_of))
        capacity = _track("capacity_util", _country_series(conn, region, "capacity_util", as_of))
        if capacity:
            sig["capacity_util"] = _latest(capacity)[1]
    else:
        gdp_pot = []
        long_rate = _track("rate_10y", _country_series(conn, region, "rate_10y", as_of))
        capacity = []

    # --- slack -------------------------------------------------------------
    gdp_gap = None
    if region == "us" and gdp_real and gdp_pot:
        pot = {d[:7]: v for d, v in gdp_pot}
        matched = [(d, v / pot[d[:7]] - 1.0) for d, v in gdp_real if d[:7] in pot and pot[d[:7]]]
        if matched:
            gdp_gap = round(matched[-1][1] * 100.0, 2)
    elif gdp_real:
        hg = hamilton_gap([(d, float(np.log(v))) for d, v in gdp_real if v > 0], h=8, min_obs=40)
        if hg:
            gdp_gap = round(hg["gap"] * 100.0, 2)  # log-gap in %
    sig["gdp_gap_pct"] = gdp_gap

    unemp_now = _latest(unemp)[1] if unemp else None
    unemp_d6 = _delta(unemp, 6)
    unemp_vs_5y = None
    if unemp and len(unemp) >= 24:
        window = [v for d, v in unemp[-60:]]
        unemp_vs_5y = round(unemp_now - float(np.median(window)), 2)
    sig.update({"unemployment": unemp_now, "unemp_delta_6m": unemp_d6, "unemp_vs_5y_median": unemp_vs_5y})

    slack = None
    if gdp_gap is not None:
        slack = "high" if gdp_gap < -1.5 else ("low" if gdp_gap > 0.5 else "moderate")
    elif unemp_vs_5y is not None:
        slack = "high" if unemp_vs_5y > 0.5 else ("low" if unemp_vs_5y < -0.3 else "moderate")
    sig["slack"] = slack

    # --- inflation ---------------------------------------------------------
    target = _INFLATION_TARGET.get(region, 2.0)
    cpi_now = _latest(cpi)[1] if cpi else None
    cpi_d6 = _delta(cpi, 6)
    sig.update(
        {
            "cpi_yoy": cpi_now,
            "cpi_delta_6m": cpi_d6,
            "inflation_target": target,
            "inflation_hot": (cpi_now is not None and cpi_now > target + 0.5),
            "inflation_rising": (cpi_d6 is not None and cpi_d6 > 0.3),
        }
    )

    # --- credit ------------------------------------------------------------
    credit_d4q = _delta(credit, 12)
    sig["credit_pgdp_delta_1y"] = credit_d4q
    sig["credit_strong"] = credit_d4q is not None and credit_d4q > 2.0
    sig["credit_contracting"] = credit_d4q is not None and credit_d4q < -1.0

    # --- policy + curve ----------------------------------------------------
    policy_now = _latest(policy)[1] if policy else None
    policy_d6 = _delta(policy, 6)
    real_policy = (policy_now - cpi_now) if (policy_now is not None and cpi_now is not None) else None
    curve = None
    if long_rate and policy_now is not None:
        curve = round(_latest(long_rate)[1] - policy_now, 2)
    sig.update(
        {
            "policy_rate": policy_now,
            "policy_delta_6m": policy_d6,
            "real_policy_rate": real_policy,
            "curve_10y_minus_policy": curve,
            "tightening": policy_d6 is not None and policy_d6 > 0.20,
            "easing": policy_d6 is not None and policy_d6 < -0.20,
            "curve_inverted": curve is not None and curve < 0.0,
            "curve_flat": curve is not None and curve < 0.5,
        }
    )

    # --- activity momentum -------------------------------------------------
    gdp_yoy = _yoy_pct(gdp_real)
    gdp_yoy_prev = None
    if gdp_real and len(gdp_real) > 8:
        prev_series = gdp_real[:-2]
        gdp_yoy_prev = _yoy_pct(prev_series)
    growth_improving = gdp_yoy is not None and gdp_yoy_prev is not None and gdp_yoy > gdp_yoy_prev
    sahm_rising = unemp_d6 is not None and unemp_d6 > 0.35
    contracting = (gdp_yoy is not None and gdp_yoy < 0.3) or sahm_rising
    sig.update({"gdp_yoy_pct": gdp_yoy, "growth_improving": growth_improving, "activity_contracting": contracting})

    # --- classifier (priority-ordered; the SEQUENCE is the template) --------
    phase = None
    if contracting and sig["easing"]:
        phase = "recession_easing"
    elif contracting:
        phase = "recession_tight"
    elif sig["tightening"] and (sig["inflation_hot"] or sig["curve_flat"]):
        phase = "tightening"
    elif slack == "low" and (sig["inflation_hot"] or sig["inflation_rising"]):
        phase = "late_cycle"
    elif slack == "high" and (sig["easing"] or (real_policy is not None and real_policy < 0)) and (
        growth_improving or (unemp_d6 is not None and unemp_d6 < 0)
    ):
        phase = "early_cycle"
    elif slack is not None and cpi_now is not None and policy_now is not None:
        phase = "mid_cycle"

    core_inputs = ("cpi_yoy", "policy_rate")
    coverage = [
        slack is not None,
        cpi_now is not None,
        policy_now is not None,
        credit_d4q is not None,
        curve is not None,
        gdp_yoy is not None,
    ]
    confidence = round(sum(coverage) / len(coverage), 2)
    if any(inputs_used.get(k) is None for k in core_inputs):
        confidence = min(confidence, 0.4)
    evidence_complete = (
        phase is not None
        and slack is not None
        and cpi_now is not None
        and policy_now is not None
        and sum(coverage) >= 4
    )
    if not evidence_complete:
        phase = None
        confidence = 0.0

    return {
        "phase": phase,
        "signals": sig,
        "asset_prior": _PHASE_ASSET_PRIORS.get(phase or "", None),
        "confidence": confidence,
        "evidence_complete": evidence_complete,
        "inputs_used": inputs_used,
    }


# --------------------------------------------------------------------------- #
# 2. LTDC gauges                                                              #
# --------------------------------------------------------------------------- #
def compute_ltdc(conn, region: str, as_of: str) -> dict:
    out: dict = {}
    credit = _country_series(conn, region, "tc_private_pgdp", as_of)
    govt = _country_series(conn, region, "tc_govt_pgdp", as_of)
    dsr = _country_series(conn, region, "dsr_private", as_of)
    bis_gap = _country_series(conn, region, "credit_gap_bis", as_of)
    policy = _country_series(conn, region, "policy_rate", as_of)

    if credit:
        cur = _latest(credit)[1]
        out["credit_private_pgdp"] = cur
        out["credit_pctile_own_history"] = _pctile([v for _, v in credit], cur)
        d3y = _delta(credit, 36)
        out["credit_pgdp_delta_3y"] = d3y
        # Big Debt Crises archetype: debt +20-25pp of GDP over ~3 years = bubble
        # pace. JST calibration: this is an EXTREME-TAIL threshold — the panel
        # mean run-up into the 88 historical crises is ~+8pp/3y.
        out["bubble_pace_flag"] = d3y is not None and d3y >= 20.0
        hg = hamilton_gap(credit)
        out["credit_gap_hamilton"] = hg
    if govt:
        out["credit_govt_pgdp"] = _latest(govt)[1]
        if credit:
            out["credit_total_pgdp"] = round(out["credit_private_pgdp"] + out["credit_govt_pgdp"], 1)
    if bis_gap:
        out["credit_gap_bis_official"] = _latest(bis_gap)[1]
    if dsr:
        cur = _latest(dsr)[1]
        out["dsr_private"] = cur
        out["dsr_z_own_history"] = _zscore([v for _, v in dsr], cur)
        out["dsr_delta_2y"] = _delta(dsr, 24)
    if policy:
        out["policy_rate"] = _latest(policy)[1]
        out["policy_room_to_zero"] = out["policy_rate"]

    # Descriptive 0-100 composite (percentile mean over available dims)
    dims: list[float] = []
    if out.get("credit_pctile_own_history") is not None:
        dims.append(out["credit_pctile_own_history"])
    hg = out.get("credit_gap_hamilton")
    if hg and hg.get("gap_pctile") is not None:
        dims.append(hg["gap_pctile"])
    if out.get("dsr_z_own_history") is not None:
        dims.append(float(np.clip(50 + 25 * out["dsr_z_own_history"], 0, 100)))
    if out.get("policy_rate") is not None:
        # less room to cut = later in the long cycle
        dims.append(float(np.clip(100 - out["policy_rate"] * 12.5, 0, 100)))
    out["ltdc_composite_0_100"] = round(float(np.mean(dims)), 1) if dims else None
    out["dims_covered"] = len(dims)
    out["evidence_complete"] = len(dims) >= 2

    # ewi_hedge:v1 FORWARD MONITOR (result-ewi-hedge-sizing-v1: INCONCLUSIVE —
    # monitor only, NOT a wired weight). Declared bands over the engine's own
    # gap-z / DSR-z: pressure < -0.5 -> 0.5x, > +0.5 -> 1.5x, else 1.0x.
    pressure_components = []
    hg_now = out.get("credit_gap_hamilton")
    if hg_now and hg_now.get("gap_z") is not None:
        pressure_components.append(hg_now["gap_z"])
    if out.get("dsr_z_own_history") is not None:
        pressure_components.append(out["dsr_z_own_history"])
    if pressure_components:
        pressure = float(np.mean(pressure_components))
        out["ewi_hedge_pressure_monitor"] = round(pressure, 2)
        out["ewi_hedge_multiplier_monitor"] = 0.5 if pressure < -0.5 else (1.5 if pressure > 0.5 else 1.0)
        out["ewi_hedge_monitor_status"] = "monitor_only_not_wired (prereg-ewi-hedge-sizing-v1)"
    return out


# --------------------------------------------------------------------------- #
# 3. MP1/2/3 ladder                                                           #
# --------------------------------------------------------------------------- #
def compute_mp_regime(conn, region: str, as_of: str) -> dict:
    out: dict = {}
    policy = _country_series(conn, region, "policy_rate", as_of)
    bs = _country_series(conn, region, "cb_balance_sheet_usd_mn", as_of) or _country_series(
        conn, region, "cb_balance_sheet_100mn_jpy", as_of
    )
    policy_now = _latest(policy)[1] if policy else None
    bs_yoy = _yoy_pct(bs)
    out.update({"policy_rate": policy_now, "cb_bs_yoy_pct": bs_yoy})

    at_floor = policy_now is not None and policy_now <= 0.75
    qe_active = at_floor and bs_yoy is not None and bs_yoy > -2.0
    out.update({"rate_at_floor": at_floor, "qe_active": qe_active, "mp1_room": policy_now is not None and policy_now > 1.0})

    # MP3: QE-era + wartime-scale deficit + CB absorbing a large share of new
    # issuance (Dalio's coordination test). Absorption is US-computable only.
    deficit_gdp = None
    absorption = None
    if region == "us":
        deficit = _country_series(conn, region, "mts_deficit_usd_mn", as_of)
        gdp_nom = _country_series(conn, region, "gdp_nominal", as_of)
        soma = _country_series(conn, region, "soma_total_usd", as_of)
        debt = _country_series(conn, region, "debt_outstanding_usd", as_of)
        deficit_ttm = _trailing_complete_months(deficit, 12)
        if deficit_ttm and gdp_nom:
            ttm = -sum(v for _, v in deficit_ttm)  # MTS: deficit months are negative
            deficit_gdp = round(ttm / (_latest(gdp_nom)[1] * 1000.0) * 100.0, 2)  # GDP $bn -> $mn
        if soma and debt:
            d_soma = _delta(soma, 12)
            d_debt = _delta(debt, 12)
            if d_soma is not None and d_debt and d_debt > 0:
                absorption = round(d_soma / d_debt * 100.0, 1)
    out.update({"deficit_gdp_ttm_pct": deficit_gdp, "cb_absorption_of_new_debt_pct": absorption})

    if qe_active and deficit_gdp is not None and deficit_gdp >= 8.0 and absorption is not None and absorption >= 35.0:
        regime = "mp3"
    elif qe_active:
        regime = "mp2"
    elif at_floor and bs_yoy is None:
        # ZLB with an unobservable balance sheet (gb/cn): MP2-vs-MP1 is
        # indeterminate — refuse to label rather than mislabel QE eras as MP1.
        regime = None
    elif policy_now is not None:
        regime = "mp1"
    else:
        regime = None
    if regime == "mp2" and region != "us" and bs_yoy is not None and bs_yoy > 15.0:
        out["mp3_possible_unmeasured"] = True  # absorption not computable outside US
    out["regime"] = regime
    out["evidence_complete"] = regime is not None and policy_now is not None
    return out


# --------------------------------------------------------------------------- #
# 4. Fiscal monitor                                                           #
# --------------------------------------------------------------------------- #
def compute_fiscal(conn, region: str, as_of: str) -> dict:
    out: dict = {}
    if region == "us":
        receipts = _country_series(conn, region, "mts_receipts_usd_mn", as_of)
        interest = _country_series(conn, region, "interest_expense_usd", as_of)
        deficit = _country_series(conn, region, "mts_deficit_usd_mn", as_of)
        debt = _country_series(conn, region, "debt_outstanding_usd", as_of)
        gdp_nom = _country_series(conn, region, "gdp_nominal", as_of)
        common_ttm = _shared_trailing_complete_months(
            {"receipts": receipts, "interest": interest, "deficit": deficit}, 12
        )
        receipts_ttm = common_ttm.get("receipts", [])
        interest_ttm = common_ttm.get("interest", [])
        deficit_ttm = common_ttm.get("deficit", [])
        if receipts_ttm:
            out["revenue_ttm_usd_bn"] = round(sum(v for _, v in receipts_ttm) / 1000.0, 0)
        if interest_ttm:
            out["interest_ttm_usd_bn"] = round(sum(v for _, v in interest_ttm) / 1e9, 0)
        if deficit_ttm:
            out["deficit_ttm_usd_bn"] = round(-sum(v for _, v in deficit_ttm) / 1000.0, 0)
        if debt:
            out["debt_usd_bn"] = round(_latest(debt)[1] / 1e9, 0)
        gdp_bn = _latest(gdp_nom)[1] if gdp_nom else None
        if gdp_bn:
            out["gdp_usd_bn"] = round(gdp_bn, 0)
        # Dalio's ratios
        rev = out.get("revenue_ttm_usd_bn")
        if rev:
            if out.get("interest_ttm_usd_bn") is not None:
                out["interest_over_revenue_pct"] = round(out["interest_ttm_usd_bn"] / rev * 100.0, 1)
            if out.get("debt_usd_bn") is not None:
                out["debt_over_revenue_x"] = round(out["debt_usd_bn"] / rev, 1)
        if gdp_bn and out.get("deficit_ttm_usd_bn") is not None:
            out["deficit_gdp_pct"] = round(out["deficit_ttm_usd_bn"] / gdp_bn * 100.0, 2)
            out["deficit_vs_3pct_solution"] = round(out["deficit_gdp_pct"] - 3.0, 2)
        # r vs g + identity decomposition (annual, latest)
        if debt and out.get("interest_ttm_usd_bn") is not None:
            debt_prev = _value_asof_offset(debt, 12)
            if debt_prev:
                r_eff = out["interest_ttm_usd_bn"] * 1e9 / debt_prev
                out["r_effective_pct"] = round(r_eff * 100.0, 2)
        g_nom = _yoy_pct(gdp_nom)
        out["g_nominal_pct"] = round(g_nom, 2) if g_nom is not None else None
        if out.get("r_effective_pct") is not None and g_nom is not None:
            out["r_minus_g_pp"] = round(out["r_effective_pct"] - g_nom, 2)
        if debt and gdp_bn and g_nom is not None:
            debt_prev = _value_asof_offset(debt, 12)
            gdp_prev = _value_asof_offset(gdp_nom, 12)
            if debt_prev and gdp_prev:
                d_now = _latest(debt)[1] / 1e9 / gdp_bn
                d_prev = debt_prev / 1e9 / gdp_prev
                g = g_nom / 100.0
                r = (out.get("r_effective_pct") or 0.0) / 100.0
                interest_component = (r - g) / (1.0 + g) * d_prev
                primary = (out.get("deficit_ttm_usd_bn") or 0.0) / gdp_bn - (out.get("interest_ttm_usd_bn") or 0.0) / gdp_bn
                out["debt_dynamics"] = {
                    "d_gdp_now_pct": round(d_now * 100.0, 1),
                    "d_gdp_prev_pct": round(d_prev * 100.0, 1),
                    "delta_d_pp": round((d_now - d_prev) * 100.0, 2),
                    "primary_deficit_pp": round(primary * 100.0, 2),
                    "r_minus_g_component_pp": round(interest_component * 100.0, 2),
                    "stock_flow_residual_pp": round((d_now - d_prev - primary - interest_component) * 100.0, 2),
                }
    else:
        govt = _country_series(conn, region, "tc_govt_pgdp", as_of)
        rate10 = _country_series(conn, region, "rate_10y", as_of)
        gdp_nom = _country_series(conn, region, "gdp_nominal", as_of)
        if govt:
            out["debt_gdp_pct"] = _latest(govt)[1]
            out["debt_gdp_delta_1y_pp"] = _delta(govt, 12)
            out["debt_gdp_delta_5y_pp"] = _delta(govt, 60)
        g_nom = _yoy_pct(gdp_nom)
        out["g_nominal_pct"] = round(g_nom, 2) if g_nom is not None else None
        if rate10:
            out["r_proxy_10y_pct"] = _latest(rate10)[1]
            if g_nom is not None:
                out["r_minus_g_pp"] = round(out["r_proxy_10y_pct"] - g_nom, 2)
                if out.get("debt_gdp_pct") is not None:
                    g = g_nom / 100.0
                    out["debt_drift_pp_per_yr"] = round(
                        (out["r_proxy_10y_pct"] / 100.0 - g) / (1.0 + g) * out["debt_gdp_pct"], 2
                    )
        out["coverage"] = "partial (no revenue/interest data outside US)"
    out["evidence_complete"] = (
        out.get("deficit_gdp_pct") is not None
        and out.get("interest_over_revenue_pct") is not None
        if region == "us"
        else out.get("debt_gdp_pct") is not None and out.get("r_minus_g_pp") is not None
    )
    return out


# --------------------------------------------------------------------------- #
# 5. External / reserve monitor                                               #
# --------------------------------------------------------------------------- #
def compute_external(conn, region: str, as_of: str) -> dict:
    out: dict = {}
    ccy = _REGION_CCY.get(region)
    if ccy:
        share = _country_series(conn, "world", f"cofer_share_{ccy}", as_of)
        if share:
            out["reserve_share_pct"] = _latest(share)[1]
            out["reserve_share_delta_1y_pp"] = _delta(share, 12)
            out["reserve_share_delta_5y_pp"] = _delta(share, 60)
    if region == "us":
        foreign = _country_series(conn, region, "foreign_holdings_usd_bn", as_of)
        debt = _country_series(conn, region, "debt_outstanding_usd", as_of)
        if foreign and debt:
            f_now = _latest(foreign)[1]
            d_now = _latest(debt)[1] / 1e9
            out["foreign_share_of_debt_pct"] = round(f_now / d_now * 100.0, 1)
            f_prev = _value_asof_offset(foreign, 60)
            d_prev = _value_asof_offset(debt, 60)
            if f_prev and d_prev:
                out["foreign_share_delta_5y_pp"] = round(
                    out["foreign_share_of_debt_pct"] - f_prev / (d_prev / 1e9) * 100.0, 1
                )
        dealer = _country_series(conn, region, "auction_dealer_share_notes", as_of)
        if dealer and len(dealer) >= 15:
            recent = float(np.mean([v for _, v in dealer[-3:]]))
            base = float(np.mean([v for _, v in dealer[-15:-3]]))
            out["auction_dealer_share_notes_recent"] = round(recent, 3)
            out["auction_dealer_share_trend"] = round(recent - base, 3)
            out["auction_demand_weakening"] = (recent - base) > 0.03
    out["evidence_complete"] = any(
        key in out
        for key in ("reserve_share_pct", "foreign_share_of_debt_pct", "auction_demand_weakening")
    )
    return out


# --------------------------------------------------------------------------- #
# 6. Expectations read (what's discounted — Phase 5.3)                        #
# --------------------------------------------------------------------------- #
def compute_expectations_read(conn, region: str, as_of: str) -> dict:
    """Discounted path + revision + variant objects from the vintage-PIT WEO
    panel (seal group 'expectations'). Never raises."""
    from .macro_surprises import _path_at_vintage, _vintages, engine_vs_consensus, expectation_revision

    out: dict = {}
    year_now = int(as_of[:4])
    try:
        vs = _vintages(conn, region, "gdp_growth", as_of)
        if vs:
            vintage = vs[-1]
            out["vintage"] = vintage
            out["vintage_staleness_days"] = (
                date_cls.fromisoformat(as_of) - date_cls.fromisoformat(vintage)
            ).days
            path = _path_at_vintage(conn, region, "gdp_growth", vintage)
            out["discounted_gdp_growth"] = {
                "current_year": path.get(year_now),
                "next_year": path.get(year_now + 1),
            }
            cpi_path = _path_at_vintage(conn, region, "cpi_inflation", vintage)
            out["discounted_cpi_inflation"] = {
                "current_year": cpi_path.get(year_now),
                "next_year": cpi_path.get(year_now + 1),
            }
        for subject in ("gdp_growth", "cpi_inflation"):
            rev = expectation_revision(conn, region, subject, as_of)
            if rev:
                out[f"revision_{subject}"] = {
                    "vintage": rev["vintage"],
                    "next_year_revision_pp": rev["next_year_revision_pp"],
                    "current_year_revision_pp": rev["revisions_pp"].get(year_now),
                }
        evc = engine_vs_consensus(conn, region, as_of)
        if evc.get("cpi_inflation"):
            out["engine_vs_consensus_cpi"] = evc["cpi_inflation"]
    except Exception as e:
        log.warning("cycle_state: expectations_read(%s) failed: %s", region, e)
    out["evidence_complete"] = (
        out.get("vintage") is not None and (out.get("vintage_staleness_days") or 999) <= 400
    )
    return out


# --------------------------------------------------------------------------- #
# 7. Actor monitor — who buys the bonds (Phase 4)                             #
# --------------------------------------------------------------------------- #
def compute_actors(conn, region: str, as_of: str) -> dict:
    """Auction demand / SOMA absorption / foreign-holdings actor states (US)
    plus the forward-only Fedspeak tone read. Never raises.

    Fedspeak is SUPPLEMENTARY: policy_statements accrues at classification
    time (forward-only by construction) but sits OUTSIDE the manifest-seal
    system — flagged on the output, never part of evidence_complete.
    """
    out: dict = {}
    if region != "us":
        out["coverage"] = "us_only"
        out["evidence_complete"] = False
        return out

    # --- auction demand ----------------------------------------------------
    auction: dict = {}
    for cls in ("notes", "bonds"):
        btc = _country_series(conn, region, f"auction_btc_{cls}", as_of, source="treasurydirect")
        if btc and len(btc) >= 24:
            cur = btc[-1][1]
            auction[f"btc_{cls}"] = cur
            auction[f"btc_{cls}_z"] = _zscore([v for _, v in btc[:-1]], cur)
            recent = float(np.mean([v for _, v in btc[-3:]]))
            base = float(np.mean([v for _, v in btc[-12:-3]]))
            auction[f"btc_{cls}_trend"] = round(recent - base, 3)
        dealer = _country_series(conn, region, f"auction_dealer_share_{cls}", as_of, source="treasurydirect")
        if dealer and len(dealer) >= 15:
            recent = float(np.mean([v for _, v in dealer[-3:]]))
            base = float(np.mean([v for _, v in dealer[-15:-3]]))
            auction[f"dealer_share_{cls}"] = round(recent, 3)
            auction[f"dealer_share_{cls}_trend"] = round(recent - base, 3)
        indirect = _country_series(conn, region, f"auction_indirect_share_{cls}", as_of, source="treasurydirect")
        if indirect and len(indirect) >= 15:
            recent = float(np.mean([v for _, v in indirect[-3:]]))
            base = float(np.mean([v for _, v in indirect[-15:-3]]))
            auction[f"indirect_share_{cls}_trend"] = round(recent - base, 3)
    if auction:
        # high dealer take-down = weak end-investor demand (JFE 2024)
        auction["demand_weakening"] = any(
            auction.get(f"dealer_share_{c}_trend", 0.0) > 0.03 for c in ("notes", "bonds")
        )
        out["auction"] = auction

    # --- SOMA absorption ---------------------------------------------------
    soma = _country_series(conn, region, "soma_total_usd", as_of, source="nyfed")
    debt = _country_series(conn, region, "debt_outstanding_usd", as_of, source="fiscaldata")
    if soma and debt:
        s = {}
        d_soma, d_debt = _delta(soma, 12), _delta(debt, 12)
        if d_soma is not None and d_debt and d_debt > 0:
            s["absorption_of_new_debt_pct"] = round(d_soma / d_debt * 100.0, 1)
        s["soma_share_of_debt_pct"] = round(_latest(soma)[1] / _latest(debt)[1] * 100.0, 1)
        out["soma"] = s

    # --- foreign holdings --------------------------------------------------
    foreign = _country_series(conn, region, "foreign_holdings_usd_bn", as_of)
    if foreign and debt:
        f = {"share_of_debt_pct": round(_latest(foreign)[1] / (_latest(debt)[1] / 1e9) * 100.0, 1)}
        f_prev, d_prev = _value_asof_offset(foreign, 60), _value_asof_offset(debt, 60)
        if f_prev and d_prev:
            f["share_delta_5y_pp"] = round(f["share_of_debt_pct"] - f_prev / (d_prev / 1e9) * 100.0, 1)
        out["foreign"] = f

    # --- Fedspeak (supplementary, forward-only, unsealed) -------------------
    try:
        rows = conn.execute(
            text(
                "SELECT hawkish_dovish_score, classified_at FROM policy_statements "
                "WHERE region='us' AND hawkish_dovish_score IS NOT NULL AND classified_at<=:asof "
                "ORDER BY classified_at DESC LIMIT 60"
            ),
            {"asof": as_of},
        ).fetchall()
        recent = [float(s) for s, ts in rows if str(ts)[:10] >= (
            (date_cls.fromisoformat(as_of) - timedelta(days=90)).isoformat())]
        prior = [float(s) for s, ts in rows if str(ts)[:10] < (
            (date_cls.fromisoformat(as_of) - timedelta(days=90)).isoformat())]
        if recent:
            fs = {"n_90d": len(recent), "mean_score_90d": round(float(np.mean(recent)), 3),
                  "supplementary_unsealed": True}
            if len(prior) >= 3:
                fs["shift_vs_prior_90d"] = round(float(np.mean(recent)) - float(np.mean(prior)), 3)
            out["fedspeak"] = fs
    except Exception as e:
        log.warning("cycle_state: fedspeak read failed: %s", e)

    out["evidence_complete"] = "auction" in out and "soma" in out
    return out


# --------------------------------------------------------------------------- #
# Assembly + persistence                                                      #
# --------------------------------------------------------------------------- #
def _input_manifest_hash(conn, region: str, as_of: str, verified_groups: set[str] | None = None) -> str:
    verified_groups = verified_groups or set()
    all_country_rows = conn.execute(
        text(
            "SELECT region, source, series_id, date, value, published_at, source_ref "
            "FROM macro_country_series WHERE region IN (:region, 'world') "
            "AND published_at<=:asof ORDER BY region, source, series_id, date"
        ),
        {"region": region, "asof": as_of},
    ).fetchall()
    fiscal_pred = _group_row_predicate("fiscal")
    country_rows = [
        row for row in all_country_rows
        if row[1] == "bis"
        or (row[1] == "fred" and row[2] in _SEALED_COUNTRY_INDICATOR_SERIES)
        or ("fiscal" in verified_groups and fiscal_pred(row[1], row[2]))
        or ("imf_cofer" in verified_groups and row[1] == "imf_cofer")
    ]
    if "expectations" in verified_groups:
        country_rows = country_rows + [
            tuple(r.values()) for r in _group_actual_rows(conn, "expectations", region)
        ]
    seal_rows = conn.execute(
        text(
            "SELECT source_group, asof_date, manifest_hash, covered_regions_json, manifest_json, status "
            "FROM macro_ingest_seal "
            "WHERE asof_date<=:asof ORDER BY source_group, asof_date, id"
        ),
        {"asof": as_of},
    ).fetchall()
    payload = {
        "country_rows": [list(row) for row in country_rows],
        "ingest_seals": [list(row) for row in seal_rows],
    }
    return hashlib.sha256(
        json.dumps(payload, default=str, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _model_package_hash() -> str:
    root = Path(__file__).parent
    digest = hashlib.sha256()
    for relative in _MODEL_DEPENDENCIES:
        path = root / relative
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _group_actual_rows(conn, group: str, check_region: str) -> list[dict]:
    """The live table slice a group's seal manifest must match, normalized.

    'expectations' governs macro_expectations (aliased to the shared manifest
    row shape by its sealing client); every other group governs its
    macro_country_series slice via _group_row_predicate.
    """
    if group == "expectations":
        rows = conn.execute(
            text(
                "SELECT region, 'imf_weo' AS source, subject AS series_id, target_period AS date, "
                "value, vintage_date AS published_at, 'dbnomics:IMF/WEO' AS source_ref "
                "FROM macro_expectations WHERE source='imf_weo' AND region=:region "
                "ORDER BY region, subject, target_period, vintage_date"
            ),
            {"region": check_region},
        ).mappings().all()
        return [
            {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in dict(row).items()}
            for row in rows
        ]
    predicate = _group_row_predicate(group)
    rows = conn.execute(
        text(
            "SELECT region, source, series_id, date, value, published_at, source_ref "
            "FROM macro_country_series WHERE region=:region "
            "ORDER BY region, source, series_id, date"
        ),
        {"region": check_region},
    ).mappings().all()
    return [
        {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in dict(row).items()}
        for row in rows
        if predicate(row["source"], row["series_id"])
    ]


def _verify_group_seal(conn, group: str, as_of: str, region: str) -> str | None:
    """Verify the latest seal for one source group against the live table.

    Returns the manifest hash when the seal is fresh (<= MAX_CURRENT_ANCHOR_AGE
    days old), hash-intact, covers the region, and the persisted rows in the
    group's slice for that region are byte-identical to the sealed manifest.
    Returns None otherwise (including any tamper/drift). Never raises.
    """
    check_region = "world" if group == "imf_cofer" else region
    try:
        rows = conn.execute(
            text(
                "SELECT source_group, asof_date, manifest_hash, covered_regions_json, manifest_json, status "
                "FROM macro_ingest_seal "
                "WHERE source_group=:grp AND asof_date<=:asof "
                "ORDER BY asof_date DESC, id DESC LIMIT 1"
            ),
            {"grp": group, "asof": as_of},
        ).fetchall()
        if not rows:
            return None
        source_group, seal_date, manifest_hash, covered_raw, manifest_raw, status = rows[0]
        anchor = date_cls.fromisoformat(as_of)
        observed = date_cls.fromisoformat(str(seal_date)[:10])
        covered = json.loads(covered_raw) if isinstance(covered_raw, str) else covered_raw
        manifest = json.loads(manifest_raw) if isinstance(manifest_raw, str) else manifest_raw
        payload = {
            "source_group": source_group,
            "asof_date": str(seal_date)[:10],
            "manifest": manifest,
        }
        computed_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if (
            status != "passed"
            or not 0 <= (anchor - observed).days <= MAX_CURRENT_ANCHOR_AGE_DAYS
            or computed_hash != manifest_hash
            or not isinstance(covered, list)
            or check_region not in covered
            or not isinstance(manifest, dict)
            or manifest.get("covered_regions") != covered
            or not isinstance(manifest.get("rows"), list)
        ):
            return None
        expected_rows = [row for row in manifest["rows"] if row.get("region") == check_region]
        if not expected_rows:
            return None
        actual_rows = _group_actual_rows(conn, group, check_region)
        if actual_rows != expected_rows:
            return None
        return str(manifest_hash)
    except Exception as e:
        log.warning("cycle_state: seal verification %s/%s failed: %s", group, region, e)
        return None


def _verified_seal_groups(conn, as_of: str, region: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for group in _SEAL_GROUPS:
        h = _verify_group_seal(conn, group, as_of, region)
        if h:
            out[group] = h
    return out


def _require_fresh_ingest_seals(conn, as_of: str, region: str) -> dict[str, str]:
    latest = {
        group: h
        for group, h in _verified_seal_groups(conn, as_of, region).items()
        if group in ("bis", "country_indicators")
    }
    if set(latest) != {"bis", "country_indicators"}:
        raise ValueError("fresh successful macro ingest seals are required")
    return latest


def compute_cycle_state(region: str, as_of: str | None = None, conn=None) -> dict:
    """Compute (and optionally persist via run_cycle_state) one region's state."""
    as_of = as_of or datetime.now(timezone.utc).date().isoformat()
    _validate_current_anchor(as_of)
    if region not in REGIONS:
        raise ValueError(f"unsupported macro cycle region: {region}")
    own_conn = conn is None
    eng = get_engine() if own_conn else None
    conn = eng.connect() if own_conn else conn
    try:
        verified_groups = set(_verified_seal_groups(conn, region=region, as_of=as_of))
        requirements = _module_seal_requirements(region)

        parts: dict[str, dict | None] = {}
        for name, fn in (
            ("stdc", compute_stdc),
            ("ltdc", compute_ltdc),
        ):
            try:
                parts[name] = fn(conn, region, as_of)
            except Exception as e:
                log.warning("cycle_state: %s(%s) failed: %s", name, region, e)
                parts[name] = None
        for name, fn in (
            ("mp", compute_mp_regime),
            ("fiscal", compute_fiscal),
            ("external", compute_external),
            ("expectations", compute_expectations_read),
            ("actors", compute_actors),
        ):
            missing = sorted(requirements[name] - verified_groups)
            if missing:
                parts[name] = {
                    "evidence_complete": False,
                    "withheld": "source_ingest_manifest_seal_required",
                    "missing_seals": missing,
                }
                continue
            try:
                parts[name] = fn(conn, region, as_of)
            except Exception as e:
                log.warning("cycle_state: %s(%s) failed: %s", name, region, e)
                parts[name] = None

        stdc = parts.get("stdc") or {}
        sub_ok = sum(
            1 for part in parts.values()
            if isinstance(part, dict) and part.get("evidence_complete") is True
        )
        module_completeness = round(sub_ok / float(_N_MODULES), 2)
        data_completeness = round(
            (stdc.get("confidence") or 0.0) * 0.6 + module_completeness * 0.4,
            2,
        )
        withheld_modules = sorted(
            name for name, part in parts.items()
            if isinstance(part, dict) and part.get("withheld")
        )
        caveats = [
            "current-state research only; current-vintage histories are not authorized for historical PIT use",
        ]
        if withheld_modules:
            caveats.append(
                "withheld until their source groups have fresh atomic manifest seals: "
                + ", ".join(withheld_modules)
            )
        if region == "us":
            caveats.append("gdp_potential uses current-vintage CBO projections (revises ~2x/yr)")
        if region == "ea":
            caveats.append("unemployment unavailable (FRED OECD mirror frozen 2023) — slack from Hamilton GDP gap")
        if region == "cn":
            caveats.append("no 10y rate / unemployment; annual World Bank GDP — low-confidence state")

        state = {
            "region": region,
            "asof_date": as_of,
            "stdc_phase": stdc.get("phase"),
            "stdc_json": stdc,
            "ltdc_json": parts.get("ltdc"),
            "mp_regime": (parts.get("mp") or {}).get("regime"),
            "mp_json": parts.get("mp"),
            "fiscal_json": parts.get("fiscal"),
            "external_json": parts.get("external"),
            "expectations_json": parts.get("expectations"),
            "actors_json": parts.get("actors"),
            # Compatibility alias. This is evidence coverage, not predictive
            # confidence or agreement among independent regime models.
            "confidence": data_completeness,
            "data_completeness": data_completeness,
            "module_completeness": module_completeness,
            "regime_agreement": None,
            "forecast_calibration": {
                "status": "separate_forward_monitor_not_yet_eligible",
                "source": "macro_prob_claims:v1",
            },
            "provenance_json": {
                "classification": CLASSIFICATION,
                "as_of": as_of,
                "caveats": caveats,
                "inputs_used": stdc.get("inputs_used"),
                "engine": ENGINE_VERSION,
                "model_dependencies": list(_MODEL_DEPENDENCIES),
                "historical_backtest_authorized": False,
                "confidence_semantics": {
                    "confidence": "deprecated_alias_for_data_completeness",
                    "data_completeness": "input_and_module_evidence_coverage_only",
                    "regime_agreement": "unavailable_until_independent_classifier_validation",
                    "forecast_calibration": "reported_only_by_macro_prob_claims_after_readout_floor",
                },
                "state_quality": {
                    "data_completeness": data_completeness,
                    "module_completeness": module_completeness,
                    "regime_agreement": None,
                    "forecast_calibration_status": "separate_forward_monitor_not_yet_eligible",
                },
                "verified_seal_groups": sorted(verified_groups),
            },
            "model_version": ENGINE_VERSION,
            "model_content_hash": _model_package_hash(),
            "input_manifest_hash": _input_manifest_hash(conn, region, as_of, verified_groups),
            "governance_status": "research_candidate_unaccepted",
            "generated_at": f"{_utc_today().isoformat()}T00:00:00+00:00",
        }
        state["content_hash"] = hashlib.sha256(
            json.dumps(state, default=str, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return state
    finally:
        if own_conn:
            conn.close()


def _persist_state(conn, state: dict) -> None:
    conn.execute(
        text(
            """
            INSERT INTO macro_cycle_state
              (region, asof_date, stdc_phase, stdc_json, ltdc_json, mp_regime,
               mp_json, fiscal_json, external_json, expectations_json, actors_json, confidence, provenance_json,
               model_version, model_content_hash, input_manifest_hash, governance_status,
               content_hash, generated_at)
            VALUES (:region, :asof_date, :stdc_phase, :stdc_json, :ltdc_json, :mp_regime,
                    :mp_json, :fiscal_json, :external_json, :expectations_json, :actors_json, :confidence, :provenance_json,
                    :model_version, :model_content_hash, :input_manifest_hash, :governance_status,
                    :content_hash, :generated_at)
            ON CONFLICT(content_hash) DO NOTHING
            """
        ),
        {
            "region": state["region"],
            "asof_date": state["asof_date"],
            "stdc_phase": state["stdc_phase"],
            "stdc_json": json.dumps(state["stdc_json"], default=str),
            "ltdc_json": json.dumps(state["ltdc_json"], default=str),
            "mp_regime": state["mp_regime"],
            "mp_json": json.dumps(state["mp_json"], default=str),
            "fiscal_json": json.dumps(state["fiscal_json"], default=str),
            "external_json": json.dumps(state["external_json"], default=str),
            "expectations_json": json.dumps(state["expectations_json"], default=str),
            "actors_json": json.dumps(state["actors_json"], default=str),
            "confidence": state["confidence"],
            "provenance_json": json.dumps(state["provenance_json"], default=str),
            "model_version": state["model_version"],
            "model_content_hash": state["model_content_hash"],
            "input_manifest_hash": state["input_manifest_hash"],
            "governance_status": state["governance_status"],
            "content_hash": state["content_hash"],
            "generated_at": state["generated_at"],
        },
    )


def run_cycle_state(regions: tuple[str, ...] = REGIONS, as_of: str | None = None) -> dict:
    """Batch entry point. Always returns {"ok": bool, ...}. Never raises."""
    if not MACRO_CYCLE_STATE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    results: dict[str, str | None] = {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for region in regions:
                _require_fresh_ingest_seals(conn, as_of or _utc_today().isoformat(), region)
                state = compute_cycle_state(region, as_of=as_of, conn=conn)
                _persist_state(conn, state)
                results[region] = state["stdc_phase"]
            conn.commit()
        return {"ok": True, "count": len(results), "phases": results}
    except Exception as e:
        log.exception("cycle_state: run failed: %s", e)
        return {"ok": False, "error": str(e), "phases": results}


def fetch_cycle_state(region: str, *, include_unaccepted: bool = False) -> dict | None:
    """Latest fresh state, withholding unaccepted research rows by default."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            governance_clause = "" if include_unaccepted else "AND governance_status='accepted'"
            row = conn.execute(
                text(
                    "SELECT * FROM macro_cycle_state WHERE region=:r "
                    f"{governance_clause} "
                    "ORDER BY asof_date DESC, generated_at DESC LIMIT 1"
                ),
                {"r": region},
            ).fetchone()
        if not row:
            return None
        d = dict(row._mapping)
        anchor = date_cls.fromisoformat(str(d["asof_date"])[:10])
        generated = datetime.fromisoformat(str(d["generated_at"]).replace("Z", "+00:00")).date()
        today = _utc_today()
        if (
            anchor > today
            or generated > today
            or (today - anchor).days > MAX_CURRENT_ANCHOR_AGE_DAYS
            or (today - generated).days > MAX_CURRENT_ANCHOR_AGE_DAYS
        ):
            return None
        for key in ("stdc_json", "ltdc_json", "mp_json", "fiscal_json", "external_json", "expectations_json", "actors_json", "provenance_json"):
            if isinstance(d.get(key), str):
                try:
                    d[key] = json.loads(d[key])
                except Exception:
                    pass
        return d
    except Exception as e:
        log.warning("cycle_state: fetch(%s) failed: %s", region, e)
        return None
