"""IV-surface signal extraction from Polygon options snapshots.

Phase 2 (2026-05-22) of the scenario probability calibration. The
options market encodes professional traders' actual distribution over
future prices via implied vol + skew, which is more reliable than the
backward-looking realized vol we use today. This module extracts three
forward-looking signals from the SAME Polygon snapshot endpoint that
`market_data.fetch_options_flow_signal` already calls (no new data dep):

  atm_iv_30d              forward-looking 30-day vol (annualized)
  atm_iv_90d              forward-looking 90-day vol (annualized)
  term_structure_slope    iv_90d − iv_30d (positive = contango, negative = backwardation)
  risk_reversal_25d       IV(25Δ call) − IV(25Δ put) at ~30d
                          (positive = bull skew, negative = bear skew / crash insurance)
  skew_label              "bullish" | "bearish" | "neutral" based on |RR| threshold

Pure-extraction layer keeps the math testable with synthetic contract
dicts. The thin `fetch_iv_signal` wrapper hits Polygon at call time.

Engine pattern: returns `dict | None`, never raises. Returns None on
missing data (API key absent, no contracts, no Greeks/IV in response,
underlying price unavailable).
"""
from __future__ import annotations

import logging
import math
from datetime import date as _date
from typing import Any

log = logging.getLogger(__name__)

# Tenor-bucket boundaries (days to expiry)
_TENOR_30D_BAND = (15, 50)    # accept 15-50 days for "30d"
_TENOR_90D_BAND = (60, 120)   # accept 60-120 days for "90d"

# Risk-reversal classification: |RR| in IV units (fraction, not %)
_RR_NEUTRAL_BAND = 0.02   # |RR| ≤ 2 IV points → neutral
_RR_SKEW_THRESHOLD = 0.04 # |RR| ≥ 4 IV points → strong skew

# Delta target for risk-reversal calculation
_RR_DELTA_TARGET = 0.25


def _days_to_expiry(expiration_date: str | None, today: _date | None = None) -> int | None:
    """Parse YYYY-MM-DD expiration → days from today. Returns None on
    parse failure or past-dated contracts."""
    if not expiration_date:
        return None
    today = today or _date.today()
    try:
        exp = _date.fromisoformat(str(expiration_date)[:10])
    except (TypeError, ValueError):
        return None
    days = (exp - today).days
    return days if days >= 0 else None


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _split_by_type_and_tenor(
    contracts: list[dict[str, Any]],
    today: _date | None = None,
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Bucket contracts by contract_type and tenor band. Returns a dict like:
    {
        "call": {"30d": [...], "90d": [...]},
        "put":  {"30d": [...], "90d": [...]},
    }
    Each contract is augmented with `_dte` (days to expiry) for downstream
    ATM/Δ-target picking. Contracts missing IV or Greeks are excluded.
    """
    out: dict[str, dict[str, list[dict[str, Any]]]] = {
        "call": {"30d": [], "90d": []},
        "put":  {"30d": [], "90d": []},
    }
    for c in contracts or []:
        if not isinstance(c, dict):
            continue
        details = c.get("details") or {}
        ctype = str(details.get("contract_type") or "").lower()
        if ctype not in ("call", "put"):
            continue
        iv = _safe_float(c.get("implied_volatility"))
        if iv is None or iv <= 0:
            continue  # need IV to be useful
        dte = _days_to_expiry(details.get("expiration_date"), today=today)
        if dte is None:
            continue
        c_aug = dict(c)
        c_aug["_dte"] = dte
        if _TENOR_30D_BAND[0] <= dte <= _TENOR_30D_BAND[1]:
            out[ctype]["30d"].append(c_aug)
        if _TENOR_90D_BAND[0] <= dte <= _TENOR_90D_BAND[1]:
            out[ctype]["90d"].append(c_aug)
    return out


def _pick_atm_contract(
    contracts: list[dict[str, Any]],
    *,
    spot: float,
) -> dict[str, Any] | None:
    """Pick the single contract with strike closest to spot. Used to
    extract ATM IV. Returns None when no contracts have a usable strike."""
    best = None
    best_diff = math.inf
    for c in contracts:
        strike = _safe_float((c.get("details") or {}).get("strike_price"))
        if strike is None or strike <= 0:
            continue
        diff = abs(strike - spot)
        if diff < best_diff:
            best = c
            best_diff = diff
    return best


def _pick_delta_target_contract(
    contracts: list[dict[str, Any]],
    *,
    target_delta: float,
) -> dict[str, Any] | None:
    """Pick the contract whose Greeks.delta is closest to target_delta.
    For calls target is +0.25; for puts target is -0.25.
    Returns None when no contracts have a usable delta."""
    best = None
    best_diff = math.inf
    for c in contracts:
        greeks = c.get("greeks") or {}
        delta = _safe_float(greeks.get("delta"))
        if delta is None:
            continue
        diff = abs(delta - target_delta)
        if diff < best_diff:
            best = c
            best_diff = diff
    return best


def _atm_iv(call_list: list[dict[str, Any]], put_list: list[dict[str, Any]], spot: float) -> float | None:
    """Compute ATM IV at this tenor by averaging IV of the call + put with
    strike closest to spot. Returns None when neither side has a usable
    contract."""
    call_atm = _pick_atm_contract(call_list, spot=spot)
    put_atm = _pick_atm_contract(put_list, spot=spot)
    iv_call = _safe_float((call_atm or {}).get("implied_volatility"))
    iv_put = _safe_float((put_atm or {}).get("implied_volatility"))
    candidates = [v for v in (iv_call, iv_put) if v is not None and v > 0]
    if not candidates:
        return None
    return sum(candidates) / len(candidates)


def _risk_reversal_25d(call_list: list[dict[str, Any]], put_list: list[dict[str, Any]]) -> float | None:
    """25-delta risk reversal at ~30d: IV(25Δ call) − IV(25Δ put).
    Positive → bull skew (calls more expensive); negative → bear skew
    (puts more expensive; crash insurance dominates)."""
    call_25 = _pick_delta_target_contract(call_list, target_delta=+_RR_DELTA_TARGET)
    put_25 = _pick_delta_target_contract(put_list, target_delta=-_RR_DELTA_TARGET)
    iv_call = _safe_float((call_25 or {}).get("implied_volatility"))
    iv_put = _safe_float((put_25 or {}).get("implied_volatility"))
    if iv_call is None or iv_put is None:
        return None
    return iv_call - iv_put


def _classify_skew(rr: float | None) -> str:
    """Map a risk-reversal value to a human-readable skew label.

    |RR| ≤ 2 IV points → neutral
    RR ≥ +4 IV points  → bullish
    RR ≤ −4 IV points  → bearish
    Else (between 2 and 4) → mild (neutral for now)
    """
    if rr is None:
        return "unknown"
    if abs(rr) <= _RR_NEUTRAL_BAND:
        return "neutral"
    if rr >= _RR_SKEW_THRESHOLD:
        return "bullish"
    if rr <= -_RR_SKEW_THRESHOLD:
        return "bearish"
    return "neutral"


def extract_iv_signal_from_contracts(
    contracts: list[dict[str, Any]],
    *,
    current_price: float | None = None,
    today: _date | None = None,
) -> dict[str, Any] | None:
    """Pure-function IV extraction from already-fetched Polygon contracts.

    Inputs:
        contracts: list[dict] as returned by polygon.get_options_snapshot
        current_price: spot price; if None, derived from contracts'
                       underlying_asset.price field (Polygon supplies this).
        today: optional reference date for tenor calculations (testing).

    Returns the IV signal dict, or None when neither 30d nor 90d ATM IV
    could be computed (no IV-bearing contracts in the snapshot).
    """
    if not contracts:
        return None

    # Derive spot from first contract's underlying_asset if not supplied.
    if current_price is None:
        for c in contracts:
            ua = (c or {}).get("underlying_asset") or {}
            p = _safe_float(ua.get("price"))
            if p is not None and p > 0:
                current_price = p
                break

    spot = _safe_float(current_price)
    if spot is None or spot <= 0:
        return None

    buckets = _split_by_type_and_tenor(contracts, today=today)
    atm_iv_30 = _atm_iv(buckets["call"]["30d"], buckets["put"]["30d"], spot)
    atm_iv_90 = _atm_iv(buckets["call"]["90d"], buckets["put"]["90d"], spot)
    rr_25 = _risk_reversal_25d(buckets["call"]["30d"], buckets["put"]["30d"])

    if atm_iv_30 is None and atm_iv_90 is None:
        return None

    term_slope: float | None = None
    if atm_iv_30 is not None and atm_iv_90 is not None:
        term_slope = atm_iv_90 - atm_iv_30

    # Quality-of-fit: how many call/put pairs were available
    n_calls_30 = len(buckets["call"]["30d"])
    n_puts_30 = len(buckets["put"]["30d"])
    n_calls_90 = len(buckets["call"]["90d"])
    n_puts_90 = len(buckets["put"]["90d"])

    return {
        "atm_iv_30d": round(atm_iv_30, 4) if atm_iv_30 is not None else None,
        "atm_iv_90d": round(atm_iv_90, 4) if atm_iv_90 is not None else None,
        "term_structure_slope": round(term_slope, 4) if term_slope is not None else None,
        "risk_reversal_25d": round(rr_25, 4) if rr_25 is not None else None,
        "skew_label": _classify_skew(rr_25),
        "current_price_used": round(spot, 4),
        "contracts_30d": {"calls": n_calls_30, "puts": n_puts_30},
        "contracts_90d": {"calls": n_calls_90, "puts": n_puts_90},
        "source": "polygon_options_snapshot",
    }


def fetch_iv_signal(
    symbol: str,
    *,
    current_price: float | None = None,
) -> dict[str, Any] | None:
    """Network-fetch wrapper. Pulls the Polygon snapshot for `symbol`
    and pipes it through `extract_iv_signal_from_contracts`. Returns
    None on any failure (missing API key, no contracts, no IV-bearing
    fields).
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        from ..integrations import polygon
        contracts = polygon.get_options_snapshot(sym, limit=250, expiry_within_days=120)
    except Exception as e:
        log.debug("fetch_iv_signal(%s) snapshot fetch failed: %s", sym, e)
        return None
    if not contracts:
        return None

    # current_price defaults to the contract's underlying_asset.price
    # which Polygon supplies on every snapshot row — no separate lookup
    # needed. Callers that already have a price can pass it through to
    # skip the per-contract scan.
    try:
        return extract_iv_signal_from_contracts(
            contracts, current_price=current_price,
        )
    except Exception as e:
        log.debug("fetch_iv_signal(%s) extraction failed: %s", sym, e)
        return None
