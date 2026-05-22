"""Tests for Phase 2 IV-surface signal extraction.

Covers:
  - _days_to_expiry parsing + past-dated rejection
  - _split_by_type_and_tenor buckets contracts correctly + drops missing IV
  - _pick_atm_contract picks the strike closest to spot
  - _pick_delta_target_contract picks the contract closest to target delta
  - _atm_iv averages call+put IV when both available; fallback to single side
  - _risk_reversal_25d returns IV(call25Δ) − IV(put25Δ)
  - _classify_skew → "bullish" / "bearish" / "neutral"
  - extract_iv_signal_from_contracts end-to-end:
      * Both tenors populated → atm_iv_30d + atm_iv_90d + term_slope + RR
      * Spot derived from underlying_asset.price when current_price=None
      * Returns None when no IV-bearing contracts present
      * Returns None when spot unavailable
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.engines.iv_surface import (
    _atm_iv,
    _classify_skew,
    _days_to_expiry,
    _pick_atm_contract,
    _pick_delta_target_contract,
    _risk_reversal_25d,
    _split_by_type_and_tenor,
    extract_iv_signal_from_contracts,
)


# ---------------------------------------------------------------------------
# Tenor parsing
# ---------------------------------------------------------------------------

def test_days_to_expiry_today():
    today = date(2026, 5, 22)
    assert _days_to_expiry("2026-06-21", today=today) == 30


def test_days_to_expiry_past_returns_none():
    today = date(2026, 5, 22)
    assert _days_to_expiry("2026-05-01", today=today) is None


def test_days_to_expiry_garbage_returns_none():
    assert _days_to_expiry("not-a-date") is None
    assert _days_to_expiry(None) is None


# ---------------------------------------------------------------------------
# Bucketing
# ---------------------------------------------------------------------------

def _contract(*, ctype, strike, exp, iv, delta=None, vol=100, oi=500):
    return {
        "details": {
            "contract_type": ctype,
            "strike_price": strike,
            "expiration_date": exp,
        },
        "implied_volatility": iv,
        "greeks": {"delta": delta} if delta is not None else {},
        "day": {"volume": vol, "vwap": 1.5},
        "open_interest": oi,
        "underlying_asset": {"price": 200.0},
    }


def test_split_groups_by_type_and_tenor():
    today = date(2026, 5, 22)
    contracts = [
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=0.30),  # 30d call
        _contract(ctype="put",  strike=200, exp="2026-06-21", iv=0.32),  # 30d put
        _contract(ctype="call", strike=200, exp="2026-08-22", iv=0.34),  # 92d call → 90d bucket
        _contract(ctype="put",  strike=200, exp="2026-08-22", iv=0.36),  # 92d put → 90d bucket
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=None),  # missing IV — dropped
    ]
    out = _split_by_type_and_tenor(contracts, today=today)
    assert len(out["call"]["30d"]) == 1
    assert len(out["put"]["30d"]) == 1
    assert len(out["call"]["90d"]) == 1
    assert len(out["put"]["90d"]) == 1


def test_split_excludes_contracts_outside_tenor_bands():
    today = date(2026, 5, 22)
    contracts = [
        _contract(ctype="call", strike=200, exp="2026-05-30", iv=0.30),  # 8d → neither band
        _contract(ctype="call", strike=200, exp="2026-11-21", iv=0.30),  # 183d → neither band
    ]
    out = _split_by_type_and_tenor(contracts, today=today)
    assert sum(len(b) for tk in out.values() for b in tk.values()) == 0


# ---------------------------------------------------------------------------
# ATM / Δ picking
# ---------------------------------------------------------------------------

def test_pick_atm_closest_strike():
    contracts = [
        _contract(ctype="call", strike=190, exp="2026-06-21", iv=0.30),
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=0.28),  # closest to spot 199
        _contract(ctype="call", strike=210, exp="2026-06-21", iv=0.32),
    ]
    picked = _pick_atm_contract(contracts, spot=199.0)
    assert picked["details"]["strike_price"] == 200


def test_pick_delta_target():
    contracts = [
        _contract(ctype="call", strike=210, exp="2026-06-21", iv=0.30, delta=0.15),
        _contract(ctype="call", strike=205, exp="2026-06-21", iv=0.32, delta=0.27),  # closest to +0.25
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=0.34, delta=0.45),
    ]
    picked = _pick_delta_target_contract(contracts, target_delta=0.25)
    assert picked["details"]["strike_price"] == 205


# ---------------------------------------------------------------------------
# ATM IV + Risk reversal
# ---------------------------------------------------------------------------

def test_atm_iv_averages_call_and_put():
    calls = [_contract(ctype="call", strike=200, exp="2026-06-21", iv=0.30)]
    puts = [_contract(ctype="put", strike=200, exp="2026-06-21", iv=0.34)]
    atm = _atm_iv(calls, puts, spot=200.0)
    assert atm == pytest.approx(0.32, abs=1e-6)


def test_atm_iv_single_side_when_only_one_available():
    calls = [_contract(ctype="call", strike=200, exp="2026-06-21", iv=0.30)]
    atm = _atm_iv(calls, [], spot=200.0)
    assert atm == 0.30


def test_atm_iv_returns_none_when_empty():
    assert _atm_iv([], [], spot=200.0) is None


def test_risk_reversal():
    calls = [_contract(ctype="call", strike=205, exp="2026-06-21", iv=0.30, delta=0.25)]
    puts  = [_contract(ctype="put",  strike=195, exp="2026-06-21", iv=0.36, delta=-0.25)]
    rr = _risk_reversal_25d(calls, puts)
    # 0.30 − 0.36 = −0.06 → bear skew (put more expensive than call)
    assert rr == pytest.approx(-0.06, abs=1e-6)


def test_risk_reversal_none_when_no_deltas():
    calls = [_contract(ctype="call", strike=205, exp="2026-06-21", iv=0.30)]  # no delta
    puts  = [_contract(ctype="put",  strike=195, exp="2026-06-21", iv=0.36)]
    assert _risk_reversal_25d(calls, puts) is None


# ---------------------------------------------------------------------------
# Skew classification
# ---------------------------------------------------------------------------

def test_classify_skew_bands():
    assert _classify_skew(0.00) == "neutral"
    assert _classify_skew(0.01) == "neutral"   # within neutral band (≤ 0.02)
    assert _classify_skew(0.03) == "neutral"   # between bands → still neutral
    assert _classify_skew(0.05) == "bullish"
    assert _classify_skew(-0.05) == "bearish"
    assert _classify_skew(None) == "unknown"


# ---------------------------------------------------------------------------
# End-to-end extract
# ---------------------------------------------------------------------------

def test_extract_full_signal_both_tenors():
    today = date(2026, 5, 22)
    # 30d strip
    contracts_30 = [
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=0.30, delta=0.50),  # ATM
        _contract(ctype="put",  strike=200, exp="2026-06-21", iv=0.32, delta=-0.50),
        _contract(ctype="call", strike=210, exp="2026-06-21", iv=0.28, delta=0.25),  # 25Δ call
        _contract(ctype="put",  strike=190, exp="2026-06-21", iv=0.34, delta=-0.25),  # 25Δ put
    ]
    # 90d strip
    contracts_90 = [
        _contract(ctype="call", strike=200, exp="2026-08-22", iv=0.34, delta=0.50),
        _contract(ctype="put",  strike=200, exp="2026-08-22", iv=0.36, delta=-0.50),
    ]
    sig = extract_iv_signal_from_contracts(
        contracts_30 + contracts_90,
        current_price=200.0,
        today=today,
    )
    assert sig is not None
    assert sig["atm_iv_30d"] == pytest.approx(0.31, abs=1e-3)  # avg of 0.30 and 0.32
    assert sig["atm_iv_90d"] == pytest.approx(0.35, abs=1e-3)
    assert sig["term_structure_slope"] == pytest.approx(0.04, abs=1e-3)
    assert sig["risk_reversal_25d"] == pytest.approx(0.28 - 0.34, abs=1e-3)  # −0.06
    assert sig["skew_label"] == "bearish"
    assert sig["current_price_used"] == 200.0
    assert sig["source"] == "polygon_options_snapshot"


def test_extract_derives_spot_from_underlying_asset():
    today = date(2026, 5, 22)
    contracts = [
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=0.30, delta=0.50),
    ]
    # underlying_asset.price is on every contract in the helper
    sig = extract_iv_signal_from_contracts(contracts, current_price=None, today=today)
    assert sig is not None
    assert sig["current_price_used"] == 200.0  # from contract's underlying_asset


def test_extract_returns_none_when_no_iv_data():
    today = date(2026, 5, 22)
    contracts = [
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=None),
        _contract(ctype="put",  strike=200, exp="2026-06-21", iv=None),
    ]
    sig = extract_iv_signal_from_contracts(contracts, current_price=200.0, today=today)
    assert sig is None


def test_extract_returns_none_when_no_spot_available():
    today = date(2026, 5, 22)
    contracts = [
        {
            "details": {"contract_type": "call", "strike_price": 200, "expiration_date": "2026-06-21"},
            "implied_volatility": 0.30,
        }
    ]
    sig = extract_iv_signal_from_contracts(contracts, current_price=None, today=today)
    # No underlying_asset.price either → cannot determine spot
    assert sig is None


def test_extract_partial_signal_one_tenor_missing():
    today = date(2026, 5, 22)
    # Only 30d contracts; 90d is empty
    contracts = [
        _contract(ctype="call", strike=200, exp="2026-06-21", iv=0.30, delta=0.50),
        _contract(ctype="put",  strike=200, exp="2026-06-21", iv=0.32, delta=-0.50),
    ]
    sig = extract_iv_signal_from_contracts(contracts, current_price=200.0, today=today)
    assert sig is not None
    assert sig["atm_iv_30d"] is not None
    assert sig["atm_iv_90d"] is None
    assert sig["term_structure_slope"] is None  # can't compute without both
