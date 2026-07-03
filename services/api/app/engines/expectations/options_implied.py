# app/engines/expectations/options_implied.py
"""Expectations Engine Phase 3 (PR-3.3) — the options-implied deterministic seat.

Derives a PRICE-BLIND directional/uncertainty signal from the already-ingested
Polygon options chain (via market_data.fetch_options_flow_signal + the raw
snapshot). This is a DETERMINISTIC grader seat: it emits the same
notches / p_exceed schema as the LLM seats — driver notches in 0.25σ units +
per-driver p_exceed probabilities — WITHOUT any LLM and WITHOUT ever expressing
a dollar value.

What the options market tells us that is blind-safe:
  - an implied MOVE (near-term ATM implied vol, annualized → a relative %
    expected move) — a pure uncertainty signal, no price
  - a directional SKEW (put vs call unusual-premium tilt + put/call volume
    ratio) — bullish/bearish lean, no price

We map:
  - skew → a small directional notch on growth_y1 (near-term expectations tilt)
    and a matching p_exceed shift. Options flow is a WEAK, near-dated signal, so
    the notch is capped low (Tier-C-equivalent, |Δσ| ≤ 1 quarter-notch) and only
    fires on a decisive tilt.
  - implied move → widens uncertainty: it does NOT move a mean (never a mean
    shift), it only lowers confidence — expressed as a p_exceed pulled toward
    0.50 (less directional conviction when the market prices a big move).

ABSTAINS cleanly when there is no options chain (fetch_options_flow_signal
returns None) — the seat contributes nothing rather than a fabricated notch.

Engine contract: returns a dict, never raises. US-equity only (Polygon options
coverage); non-US → abstain.
"""
from __future__ import annotations

import logging
import math
from typing import Any

log = logging.getLogger(__name__)

SEAT_ID = "options_implied"
SEAT_KIND = "deterministic"

# One "notch" = 0.25σ. Options flow is a weak near-dated signal → cap its
# growth_y1 directional notch at ±1 notch (0.25σ), Tier-C-equivalent.
_MAX_FLOW_NOTCH = 1
# Decisiveness gates: only tilt when the flow is clearly one-sided.
_PC_BULLISH = 0.80   # put/call volume ratio below this = call-heavy
_PC_BEARISH = 1.25   # above this = put-heavy
# p_exceed base for a fired directional tilt (before implied-move damping).
_P_TILT = 0.58
# Implied-move damping: a large expected move pulls p_exceed toward 0.50.
_IMPLIED_MOVE_REF = 0.08   # ~8% near-term implied move = a "normal" reference
# ATM-moneyness window (fraction of spot) when spot is known.
_ATM_MONEYNESS = 0.15
# When spot is UNKNOWN we can't compute moneyness, so we fall back to the N
# most-liquid contracts. get_options_snapshot returns contracts already sorted
# by descending day volume, so the head of the list IS the most-liquid set —
# which for a listed name is dominated by near-the-money strikes. This bounds
# the deep-OTM skew that would inflate the ATM-IV proxy if we averaged ALL
# contracts.
_MAX_NO_SPOT_CONTRACTS = 12


def _annualized_atm_iv(contracts: list[dict], spot: float | None) -> float | None:
    """Best-effort near-the-money implied vol from the raw snapshot. Polygon's
    v3 options snapshot exposes a top-level `implied_volatility` per contract.

    - When `spot` is KNOWN: average the IV of contracts within ±15% moneyness of
      spot (a true near-ATM set).
    - When `spot` is UNKNOWN: we can't compute moneyness, so we average the IV of
      the N most-liquid contracts. The input is already sorted by descending day
      volume (get_options_snapshot), and the most-liquid strikes for a listed
      name cluster near the money — this bounds the deep-OTM skew that averaging
      ALL contracts would introduce.

    None when unavailable."""
    if not contracts:
        return None

    def _iv_of(c: dict) -> float | None:
        if not isinstance(c, dict):
            return None
        iv = c.get("implied_volatility")
        if iv is None:
            greeks = c.get("greeks") or {}
            iv = greeks.get("implied_volatility") if isinstance(greeks, dict) else None
        try:
            ivf = float(iv)
        except (TypeError, ValueError):
            return None
        return ivf if 0.0 < ivf < 5.0 else None  # sane IV band

    ivs: list[float] = []
    if spot and spot > 0:
        # Near-ATM by moneyness.
        for c in contracts:
            ivf = _iv_of(c)
            if ivf is None:
                continue
            strike = (c.get("details") or {}).get("strike_price")
            if strike is None:
                continue
            try:
                if abs(float(strike) - spot) / spot <= _ATM_MONEYNESS:
                    ivs.append(ivf)
            except (TypeError, ValueError):
                continue
    else:
        # No spot → the N most-liquid contracts (already volume-sorted desc).
        for c in contracts:
            ivf = _iv_of(c)
            if ivf is None:
                continue
            ivs.append(ivf)
            if len(ivs) >= _MAX_NO_SPOT_CONTRACTS:
                break

    if not ivs:
        return None
    return sum(ivs) / len(ivs)


def _implied_move_from_iv(atm_iv: float | None, days: int = 30) -> float | None:
    """Relative expected move over `days` from an annualized ATM IV:
    move ≈ IV × sqrt(days/365). Blind-safe (a %, never a price)."""
    if atm_iv is None or atm_iv <= 0:
        return None
    return atm_iv * math.sqrt(max(1, days) / 365.0)


def _skew_score(flow: dict) -> float | None:
    """Directional tilt ∈ [-1, +1] from unusual-premium direction + put/call
    volume ratio. Positive = bullish. None when neither signal is decisive."""
    label = str(flow.get("label") or "").lower()
    pc = flow.get("put_call_volume_ratio")
    votes: list[float] = []
    # unusual-premium label
    if label == "bullish_flow":
        votes.append(1.0)
    elif label == "bearish_flow":
        votes.append(-1.0)
    # put/call volume ratio (only when decisive)
    if pc is not None:
        try:
            pcf = float(pc)
            if pcf <= _PC_BULLISH:
                votes.append(1.0)
            elif pcf >= _PC_BEARISH:
                votes.append(-1.0)
        except (TypeError, ValueError):
            pass
    if not votes:
        return None
    return sum(votes) / len(votes)


def compute_options_implied_seat(
    symbol: str, region: str = "us", *, spot: float | None = None,
) -> dict:
    """The deterministic options-implied seat. Emits the shared seat schema
    (notches / p_exceed) or a clean abstain when there is no chain.

    NOTE: `spot` is used ONLY to select near-the-money contracts for the IV
    average — it never enters the OUTPUT (the seat emits no price). Passing it
    is optional; without it the IV average uses the most-liquid contracts.

    Returns the seat-output dict (see forecast_seats._empty_seat_output shape):
      {ok, seat_id, seat_kind, abstained, abstain_reason,
       notches: [...], p_exceed: {...}, fundamental_path: [], falsifiers: [...]}
    Never raises.
    """
    sym = (symbol or "").strip().upper()
    out = {
        "ok": True, "seat_id": SEAT_ID, "seat_kind": SEAT_KIND,
        "model_id": None, "abstained": False, "abstain_reason": None,
        "notches": [], "p_exceed": {}, "fundamental_path": [], "falsifiers": [],
    }
    if not sym:
        return {**out, "abstained": True, "abstain_reason": "no_symbol"}
    if region and region.lower() not in ("us", ""):
        return {**out, "abstained": True, "abstain_reason": "non_us_no_options"}

    # 1. Directional / uncertainty signals from the flow snapshot.
    try:
        from ...data.market_data import fetch_options_flow_signal
        flow = fetch_options_flow_signal(sym, region=region)
    except Exception as e:
        log.debug("options_implied(%s) flow fetch failed: %s", sym, e)
        flow = None
    if not isinstance(flow, dict):
        return {**out, "abstained": True, "abstain_reason": "no_options_chain"}

    # 2. Implied MOVE (uncertainty) from the raw snapshot IV, best-effort.
    atm_iv = None
    try:
        from ...integrations import polygon
        contracts = polygon.get_options_snapshot(sym, limit=250, expiry_within_days=45)
        atm_iv = _annualized_atm_iv(contracts, spot)
    except Exception as e:
        log.debug("options_implied(%s) IV fetch failed: %s", sym, e)
    implied_move = _implied_move_from_iv(atm_iv, days=30)

    skew = _skew_score(flow)

    # 3. Map → notches + p_exceed. Only growth_y1 (near-dated) is touched.
    notches: list[dict] = []
    p_exceed: dict[str, float] = {}

    if skew is not None and abs(skew) >= 0.5:
        direction = "up" if skew > 0 else "down"
        mag = int(round(abs(skew) * _MAX_FLOW_NOTCH))
        mag = max(1, min(_MAX_FLOW_NOTCH, mag))
        delta = mag if direction == "up" else -mag
        notches.append({
            "driver": "growth_y1",
            "delta_sigma": delta,          # in 0.25σ notch units
            "direction": direction,
            "cited_claim_ids": [],          # deterministic seat cites no claim
            "rationale": f"options flow tilt {skew:+.2f}",
        })
        # p_exceed: directional, damped toward 0.50 by a large implied move.
        p = _P_TILT if direction == "up" else (1.0 - _P_TILT)
        if implied_move is not None and implied_move > 0:
            # bigger move → less conviction → pull toward 0.50
            damp = _IMPLIED_MOVE_REF / (_IMPLIED_MOVE_REF + implied_move)
            p = 0.50 + (p - 0.50) * damp
        p_exceed["growth_y1"] = round(p, 2)
    elif implied_move is not None:
        # No decisive direction but we DO have an uncertainty read: emit a
        # neutral p_exceed at 0.50 for growth_y1 (a low-conviction "no edge"
        # vote) so the aggregator can widen rather than tighten.
        p_exceed["growth_y1"] = 0.50

    if not notches and not p_exceed:
        return {**out, "abstained": True, "abstain_reason": "no_decisive_signal"}

    out["notches"] = notches
    out["p_exceed"] = p_exceed
    out["_diag"] = {
        "skew": skew, "implied_move_30d": implied_move,
        "atm_iv": atm_iv, "flow_label": flow.get("label"),
        "put_call_volume_ratio": flow.get("put_call_volume_ratio"),
    }
    return out
