"""Per-symbol scenario probability baseline (Phase 1, 2026-05-22).

Replaces the universal `{bull: 0.25, base: 0.50, bear: 0.25}` prior — which
collapsed every symbol to nearly the same scenario distribution regardless
of factor exposure, volatility, or revision momentum — with a deterministic
*per-symbol* baseline computed from signals already in our DB:

    center_score      ∈ [-1, +1]   directional bias: bull-leaning vs bear
        ← screen_scores (momentum, growth, quality)
        ← consensus.revision_momentum_90d
        ← transcripts.guidance_trajectory pattern (durable_raise / cut)
        ← market_data.options_flow_signal label

    uncertainty_score ∈ [0, 1]     distribution width: thin vs fat tails
        ← consensus.sell_side_dispersion = (high-low)/mean
        ← screen_scores.vol_1y (realized vol)
        ← symbol_enrichment.beta
        ← consensus.eps_estimate_dispersion (when available)

Then map (center, uncertainty) → {bull, base, bear} preserving sum=1.

The existing researcher narrative tilt + macro overlay + event overlay
continue to layer on TOP of this baseline (still bounded ±15pp each).

Engine pattern: returns `dict | None`; never raises. Falls back to the
caller's flat prior when minimum factor data is unavailable (new IPOs,
ETFs, OTC names).
"""
from __future__ import annotations

import logging
import math
import os
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables — env-overridable for ops experimentation; defaults are picked
# so that signal saturation hits the documented ±30pp center / ±20pp tail
# bounds described in the plan.
# ---------------------------------------------------------------------------

# Pre-tanh amplification of the summed center contributions. Real
# factor-derived center sums are modest (sd ~0.12, |raw| rarely > 0.5),
# so without amplification tanh stays in its near-linear regime and the
# resulting probabilities cluster near 25/50/25. 2026-05-22 calibration:
# raised from implicit 1.0 → 1.5 so factor differentiation translates into
# a real cross-sectional spread (universe stddev(p_bull) 0.032 → ~0.086,
# target >= 0.08). center = tanh(raw * _CENTER_RAW_SCALE).
_CENTER_RAW_SCALE = float(os.getenv("SCENARIO_PRIOR_CENTER_RAW_SCALE", "1.5"))

# Center weights (signed contribution to [-1, +1])
_W_MOMENTUM   = float(os.getenv("SCENARIO_PRIOR_W_MOMENTUM",   "0.30"))
_W_GROWTH     = float(os.getenv("SCENARIO_PRIOR_W_GROWTH",     "0.20"))
_W_QUALITY    = float(os.getenv("SCENARIO_PRIOR_W_QUALITY",    "0.15"))
_W_REVISION   = float(os.getenv("SCENARIO_PRIOR_W_REVISION",   "0.15"))
_W_GUIDANCE   = float(os.getenv("SCENARIO_PRIOR_W_GUIDANCE",   "0.10"))
_W_FLOW       = float(os.getenv("SCENARIO_PRIOR_W_FLOW",       "0.10"))
# Phase 2 — risk-reversal (25Δ call IV minus 25Δ put IV) signed by IV
# points. +4 IV points → +1.0 contribution; −4 IV points → −1.0.
_W_RR_SKEW    = float(os.getenv("SCENARIO_PRIOR_W_RR_SKEW",    "0.10"))

# Uncertainty weights (positive, summed → clipped to [0, 1]).
# 2026-05-23 rebalance: vol up (0.30→0.45), dispersion down (0.35→0.20).
# Realized/implied vol is the true price-distribution-width signal; sell-side
# dispersion is noisier and was MAXING OUT for mega-caps with wide analyst PT
# ranges (e.g. MSFT $415-680), over-fattening low-realized-vol names (SO, a
# regulated utility, came out at 0.36 base). Letting vol dominate keeps
# genuinely-stable names tight while volatile names (TSLA/MU/MRNA) stay fat.
_W_DISPERSION = float(os.getenv("SCENARIO_PRIOR_W_DISPERSION", "0.20"))
_W_VOL        = float(os.getenv("SCENARIO_PRIOR_W_VOL",        "0.45"))
_W_BETA       = float(os.getenv("SCENARIO_PRIOR_W_BETA",       "0.20"))
_W_EPS_DISP   = float(os.getenv("SCENARIO_PRIOR_W_EPS_DISP",   "0.15"))

# Phase 2 — IV-surface anchors. When LA_USE_IV_SURFACE=1 we PREFER
# forward-looking ATM IV over backward-looking realized vol_1y for the
# uncertainty axis. Below-lo / above-hi clamped to [0, 1] just like
# the other normalised features.
_IV_ANCHOR_LOW    = float(os.getenv("SCENARIO_PRIOR_IV_LOW",  "0.20"))
_IV_ANCHOR_HIGH   = float(os.getenv("SCENARIO_PRIOR_IV_HIGH", "0.80"))

# Risk-reversal IV-point threshold for the ±1.0 saturation of the
# signed-bull/bear feature.
_RR_SATURATE_AT   = float(os.getenv("SCENARIO_PRIOR_RR_SATURATE", "0.04"))

# Max headroom on the two latent axes when mapping back to (bull, base, bear).
# 2026-05-22 calibration (backtest over 499-symbol universe): raised from
# 0.30/0.20 → 0.65/0.45 so the deterministic prior produces a real spread
# (stddev(p_bull) ~0.086 vs the old 0.032). With center=+1 + uncertainty=0,
# p_bull = 0.25 + 0.325 = 0.575; with center=0 + uncertainty=+1, each tail =
# 0.25 + 0.225 = 0.475. Real extremes are gentler (center maxes ~0.45 post-
# scale → max p_bull ~0.60). The base floor in _map_to_probabilities keeps
# p_base >= 0.05 under any combination.
# 2026-05-23: dialed back from 0.65/0.45 → 0.55/0.30. The original aggressive
# multipliers were needed to hit stddev>=0.08 when the uncertainty signal was
# muddied by dispersion noise. With the vol-dominant rebalance the signal is
# cleaner, so gentler multipliers now reach the same spread (full-universe
# stddev(p_bull)=0.088) without over-fattening — min/max p_bull ~0.14/0.57.
_MAX_CENTER_SHIFT_PP = float(os.getenv("SCENARIO_PRIOR_MAX_CENTER_PP", "0.55"))
_MAX_TAIL_WIDEN_PP   = float(os.getenv("SCENARIO_PRIOR_MAX_TAIL_PP",   "0.30"))

# Normalization anchors — used to map raw values (z-scores, dispersion %)
# into [-1,+1] or [0,1]. Beta gets explicit anchors because it lives in
# (~0.4, 2.5) absolute range, not normalised.
_BETA_ANCHOR_LOW  = float(os.getenv("SCENARIO_PRIOR_BETA_ANCHOR_LOW",  "0.8"))
_BETA_ANCHOR_HIGH = float(os.getenv("SCENARIO_PRIOR_BETA_ANCHOR_HIGH", "2.0"))

# Dispersion thresholds (fraction). 0.10 = 10% range/mean is normal. 2026-05-23:
# HIGH widened 0.40→0.60 — mega-cap analyst PT ranges routinely hit 40-60%
# (wide AI/macro disagreement, not price risk), so the old 0.40 cap maxed them
# out. 0.60 reserves "max dispersion" for genuinely extreme spreads.
_DISP_ANCHOR_LOW  = float(os.getenv("SCENARIO_PRIOR_DISP_ANCHOR_LOW",  "0.10"))
_DISP_ANCHOR_HIGH = float(os.getenv("SCENARIO_PRIOR_DISP_ANCHOR_HIGH", "0.60"))

# Realized vol thresholds (annualized fraction; 0.20 = 20% vol).
_VOL_ANCHOR_LOW   = float(os.getenv("SCENARIO_PRIOR_VOL_ANCHOR_LOW",   "0.20"))
_VOL_ANCHOR_HIGH  = float(os.getenv("SCENARIO_PRIOR_VOL_ANCHOR_HIGH",  "0.60"))

# Revision momentum is already a normalized percent; we clip to ±2σ to
# avoid extreme single-event domination.
_REVISION_CLIP_PCT = float(os.getenv("SCENARIO_PRIOR_REVISION_CLIP_PCT", "10.0"))


def _normalize_z(value: float | None, mean: float = 0.0, std: float = 1.0) -> float | None:
    """Standard z-score normalize. Returns None on missing/non-finite."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or std <= 0:
        return None
    z = (v - mean) / std
    return max(-3.0, min(3.0, z)) / 3.0  # bound to [-1, +1] at ±3σ


def _normalize_to_unit(value: float | None, lo: float, hi: float) -> float | None:
    """Linear-clip into [0, 1]. lo→0, hi→1, beyond clipped."""
    if value is None or hi <= lo:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    u = (v - lo) / (hi - lo)
    return max(0.0, min(1.0, u))


def _guidance_pattern_to_score(pattern: str | None) -> float | None:
    """durable_raise → +1, durable_cut → -1, mixed/insufficient/None → None."""
    if not pattern:
        return None
    p = str(pattern).lower().strip()
    if p == "durable_raise":
        return 1.0
    if p == "durable_cut":
        return -1.0
    return 0.0  # mixed → neutral (still a signal that we have data)


def _flow_label_to_score(label: str | None) -> float | None:
    """bullish_flow → +1, bearish_flow → -1, neutral/None → None."""
    if not label:
        return None
    p = str(label).lower().strip()
    if "bull" in p:
        return 1.0
    if "bear" in p:
        return -1.0
    if "neutral" in p:
        return 0.0
    return None


# ---------------------------------------------------------------------------
# Data fetchers — each returns the freshest row's value or None.
# Best-effort: any DB hiccup short-circuits to None and the symbol falls
# back to the flat prior. Never raises.
# ---------------------------------------------------------------------------

def _fetch_screen_scores(conn, symbol: str) -> dict[str, float | None]:
    """Pull factor scores + realized vol from latest screen_scores row."""
    try:
        row = conn.execute(text("""
            SELECT score_momentum, score_growth, score_quality, score_value,
                   score_risk, vol_1y, mom_12m
            FROM screen_scores
            WHERE symbol = :s AND region = 'us'
            ORDER BY run_ts DESC NULLS LAST
            LIMIT 1
        """), {"s": symbol}).fetchone()
    except Exception as e:
        log.debug("scenario_prior screen_scores read failed for %s: %s", symbol, e)
        return {}
    if not row:
        return {}
    cols = ["score_momentum", "score_growth", "score_quality", "score_value",
            "score_risk", "vol_1y", "mom_12m"]
    return {c: row[i] for i, c in enumerate(cols)}


def _fetch_consensus_signals_safe(symbol: str) -> dict[str, Any]:
    """Wrap fetch_consensus_signals in graceful degradation."""
    try:
        from .consensus_engine import fetch_consensus_signals
        sig = fetch_consensus_signals(symbol)
        return sig or {}
    except Exception as e:
        log.debug("scenario_prior consensus fetch failed for %s: %s", symbol, e)
        return {}


def _fetch_enrichment_safe(symbol: str) -> dict[str, Any]:
    """Pull beta + sector from symbol_enrichment cache."""
    try:
        from .symbol_enrichment import get_enriched_symbols
        enr = get_enriched_symbols([symbol]) or {}
        return enr.get(symbol) or {}
    except Exception as e:
        log.debug("scenario_prior enrichment fetch failed for %s: %s", symbol, e)
        return {}


def _fetch_guidance_pattern_safe(symbol: str) -> str | None:
    try:
        from .transcript_extraction import get_guidance_trajectory
        traj = get_guidance_trajectory(symbol) or {}
        return traj.get("pattern")
    except Exception as e:
        log.debug("scenario_prior guidance fetch failed for %s: %s", symbol, e)
        return None


def _fetch_options_flow_safe(symbol: str) -> str | None:
    try:
        from ..data.market_data import fetch_options_flow_signal
        flow = fetch_options_flow_signal(symbol) or {}
        return flow.get("label") or flow.get("signal")
    except Exception as e:
        log.debug("scenario_prior options flow fetch failed for %s: %s", symbol, e)
        return None


def _iv_surface_enabled() -> bool:
    """Phase 2 — LA_USE_IV_SURFACE gates whether IV-surface signals are
    used. Default off until smoke-validated."""
    return os.getenv("LA_USE_IV_SURFACE", "0").lower() in ("1", "true", "yes")


def _fetch_iv_signal_safe(symbol: str, current_price: float | None = None) -> dict[str, Any]:
    """Pull the IV surface signal (ATM IV per tenor + 25Δ risk reversal).
    Wrapped in graceful degradation. Returns {} on any failure."""
    if not _iv_surface_enabled():
        return {}
    try:
        from .iv_surface import fetch_iv_signal
        sig = fetch_iv_signal(symbol, current_price=current_price)
        return sig or {}
    except Exception as e:
        log.debug("scenario_prior IV signal fetch failed for %s: %s", symbol, e)
        return {}


# ---------------------------------------------------------------------------
# Composers
# ---------------------------------------------------------------------------

def _compose_center_score(
    *,
    score_momentum: float | None,
    score_growth: float | None,
    score_quality: float | None,
    revision_momentum_pct: float | None,
    guidance_pattern: str | None,
    options_flow_label: str | None,
    risk_reversal_25d: float | None = None,
) -> tuple[float, dict[str, float], list[str]]:
    """Build the signed center score [-1, +1] from inputs.

    Returns (center, contributions_by_feature, feature_notes). Features
    with None inputs contribute 0 but are noted in the rationale.
    """
    contributions: dict[str, float] = {}
    notes: list[str] = []

    # score_momentum etc. from screener are already z-scaled within sector
    # (per screener.py docstring); treat as ~N(0, 1) and bound to [-1, +1].
    mom = _normalize_z(score_momentum)
    if mom is not None:
        c = _W_MOMENTUM * mom
        contributions["momentum"] = c
        notes.append(f"momentum z={score_momentum:+.2f} → {c:+.3f}")

    gro = _normalize_z(score_growth)
    if gro is not None:
        c = _W_GROWTH * gro
        contributions["growth"] = c
        notes.append(f"growth z={score_growth:+.2f} → {c:+.3f}")

    qua = _normalize_z(score_quality)
    if qua is not None:
        c = _W_QUALITY * qua
        contributions["quality"] = c
        notes.append(f"quality z={score_quality:+.2f} → {c:+.3f}")

    # revision_momentum is a percent (e.g. +5.0 means estimates rose 5%);
    # clip to ±_REVISION_CLIP_PCT then map to [-1, +1].
    if revision_momentum_pct is not None:
        rv = max(-_REVISION_CLIP_PCT, min(_REVISION_CLIP_PCT, float(revision_momentum_pct)))
        rv_unit = rv / _REVISION_CLIP_PCT
        c = _W_REVISION * rv_unit
        contributions["revision"] = c
        notes.append(f"revision_90d={revision_momentum_pct:+.1f}% → {c:+.3f}")

    gs = _guidance_pattern_to_score(guidance_pattern)
    if gs is not None:
        c = _W_GUIDANCE * gs
        contributions["guidance"] = c
        notes.append(f"guidance={guidance_pattern} → {c:+.3f}")

    fs = _flow_label_to_score(options_flow_label)
    if fs is not None:
        c = _W_FLOW * fs
        contributions["flow"] = c
        notes.append(f"flow={options_flow_label} → {c:+.3f}")

    # Phase 2 — 25Δ risk-reversal skew. Positive RR (calls more
    # expensive than puts) = market is pricing upside more dearly →
    # bullish skew → positive contribution. Saturates at ±_RR_SATURATE_AT.
    if risk_reversal_25d is not None:
        try:
            rr = float(risk_reversal_25d)
            rr_unit = max(-1.0, min(1.0, rr / _RR_SATURATE_AT))
            c = _W_RR_SKEW * rr_unit
            contributions["rr_skew"] = c
            notes.append(f"25Δ RR={rr:+.3f} → {c:+.3f}")
        except (TypeError, ValueError):
            pass

    raw = sum(contributions.values())
    # Amplify the raw sum (_CENTER_RAW_SCALE) before the tanh bound. Real
    # factor sums are small, so without this the tanh stays near-linear and
    # the probabilities barely move off 25/50/25. tanh still caps the
    # worst-case extremes from saturating linearly.
    center = math.tanh(raw * _CENTER_RAW_SCALE)
    return center, contributions, notes


def _compose_uncertainty_score(
    *,
    sell_side_dispersion: float | None,
    realized_vol: float | None,
    beta: float | None,
    eps_dispersion: float | None,
    iv_30d: float | None = None,
    iv_90d: float | None = None,
) -> tuple[float, dict[str, float], list[str]]:
    """Build the unsigned uncertainty score [0, 1].

    Phase 2 — when forward-looking ATM IV is supplied, it REPLACES the
    backward-looking realized_vol contribution (same weight, sharper
    signal). When IV is missing, we fall back to realized_vol so
    coverage of names without options markets isn't lost.

    Returns (uncertainty, contributions_by_feature, feature_notes).
    """
    contributions: dict[str, float] = {}
    notes: list[str] = []

    disp = _normalize_to_unit(sell_side_dispersion, _DISP_ANCHOR_LOW, _DISP_ANCHOR_HIGH)
    if disp is not None:
        c = _W_DISPERSION * disp
        contributions["dispersion"] = c
        notes.append(f"PT_dispersion={sell_side_dispersion:.3f} → {c:+.3f}")

    # Prefer 30d IV; fall back to 90d IV; fall back to realized vol.
    iv_for_score: float | None = None
    iv_label: str = ""
    if iv_30d is not None:
        iv_for_score, iv_label = iv_30d, "iv_30d"
    elif iv_90d is not None:
        iv_for_score, iv_label = iv_90d, "iv_90d"

    if iv_for_score is not None:
        iv_unit = _normalize_to_unit(iv_for_score, _IV_ANCHOR_LOW, _IV_ANCHOR_HIGH)
        if iv_unit is not None:
            c = _W_VOL * iv_unit
            contributions["iv"] = c
            notes.append(f"{iv_label}={iv_for_score:.3f} → {c:+.3f}")
    else:
        vol = _normalize_to_unit(realized_vol, _VOL_ANCHOR_LOW, _VOL_ANCHOR_HIGH)
        if vol is not None:
            c = _W_VOL * vol
            contributions["vol"] = c
            notes.append(f"vol_1y={realized_vol:.3f} → {c:+.3f}")

    bta = _normalize_to_unit(beta, _BETA_ANCHOR_LOW, _BETA_ANCHOR_HIGH)
    if bta is not None:
        c = _W_BETA * bta
        contributions["beta"] = c
        notes.append(f"beta={beta:.2f} → {c:+.3f}")

    ed = _normalize_to_unit(eps_dispersion, _DISP_ANCHOR_LOW, _DISP_ANCHOR_HIGH)
    if ed is not None:
        c = _W_EPS_DISP * ed
        contributions["eps_dispersion"] = c
        notes.append(f"eps_dispersion={eps_dispersion:.3f} → {c:+.3f}")

    raw = sum(contributions.values())
    uncertainty = max(0.0, min(1.0, raw))
    return uncertainty, contributions, notes


def _map_to_probabilities(center: float, uncertainty: float) -> tuple[float, float, float]:
    """Map (center, uncertainty) → (bull, base, bear) with sum=1.

    center ∈ [-1, +1]: + shifts mass to bull, - to bear (split evenly).
    uncertainty ∈ [0, 1]: shifts mass from base to TAILS (both bull AND
        bear gain equally).

    bear is clamped to ≥0.01 to avoid degenerate zero-tail distributions.
    """
    mass_shift = center * _MAX_CENTER_SHIFT_PP        # max ±0.55
    mass_tails = uncertainty * _MAX_TAIL_WIDEN_PP     # max +0.30

    p_bull = 0.25 + (mass_shift / 2.0) + (mass_tails / 2.0)
    p_bear = 0.25 - (mass_shift / 2.0) + (mass_tails / 2.0)
    # Clamp to safe range
    p_bull = max(0.01, min(0.85, p_bull))
    p_bear = max(0.01, min(0.85, p_bear))
    p_base = 1.0 - p_bull - p_bear
    if p_base < 0.05:
        # squeeze tails proportionally to keep base ≥ 5%
        spare = 0.05 - p_base
        ratio_bull = p_bull / (p_bull + p_bear) if (p_bull + p_bear) > 0 else 0.5
        p_bull -= spare * ratio_bull
        p_bear -= spare * (1.0 - ratio_bull)
        p_base = 1.0 - p_bull - p_bear
    return p_bull, p_base, p_bear


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_per_symbol_prior(
    symbol: str,
    *,
    conn=None,
) -> dict[str, Any] | None:
    """Return the per-symbol scenario probability baseline + rationale.

    Args:
        symbol: ticker (case-normalized to upper).
        conn:   optional SQLAlchemy connection. When provided we'll use it
                for the screen_scores read; otherwise we open a short-lived
                read connection.

    Returns:
        dict {
            "bull": float, "base": float, "bear": float,  # sum to ~1.0
            "center_score": float ∈ [-1, +1],
            "uncertainty_score": float ∈ [0, 1],
            "feature_contributions": {feature: contribution_signed_value},
            "rationale": "human-readable breakdown",
            "source": "per_symbol_prior_v1",
            "features_available": int,    # how many of the 10 features fired
        }
        or None when fewer than 2 features could be computed (caller falls
        back to the universal 25/50/25 prior).
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    # 1. Pull data (parallel-friendly but kept sequential for clarity)
    if conn is not None:
        scores = _fetch_screen_scores(conn, sym)
    else:
        try:
            from ..db import get_engine
            with get_engine().connect() as _conn:
                scores = _fetch_screen_scores(_conn, sym)
        except Exception as e:
            log.debug("scenario_prior: opening db conn failed for %s: %s", sym, e)
            scores = {}

    consensus = _fetch_consensus_signals_safe(sym)
    enrichment = _fetch_enrichment_safe(sym)
    guidance_pattern = _fetch_guidance_pattern_safe(sym)
    flow_label = _fetch_options_flow_safe(sym)
    # Phase 2 — IV-surface signal (no-op when LA_USE_IV_SURFACE is off
    # or when the symbol has no listed options chain).
    iv_signal = _fetch_iv_signal_safe(sym, current_price=enrichment.get("price"))

    # 2. Compose center
    center, center_contribs, center_notes = _compose_center_score(
        score_momentum=scores.get("score_momentum"),
        score_growth=scores.get("score_growth"),
        score_quality=scores.get("score_quality"),
        revision_momentum_pct=consensus.get("revision_momentum_90d"),
        guidance_pattern=guidance_pattern,
        options_flow_label=flow_label,
        risk_reversal_25d=iv_signal.get("risk_reversal_25d"),
    )

    # 3. Compose uncertainty
    # eps dispersion is derived from FMP consensus high/low when present;
    # consensus_engine emits sell_side_dispersion already, but not EPS
    # dispersion separately. Skip the EPS feature for now; can be added
    # in a later pass once a clean field exists.
    uncertainty, unc_contribs, unc_notes = _compose_uncertainty_score(
        sell_side_dispersion=consensus.get("sell_side_dispersion"),
        realized_vol=scores.get("vol_1y"),
        beta=enrichment.get("beta"),
        eps_dispersion=None,
        iv_30d=iv_signal.get("atm_iv_30d"),
        iv_90d=iv_signal.get("atm_iv_90d"),
    )

    features_fired = len(center_contribs) + len(unc_contribs)
    if features_fired < 2:
        # Almost no data — let caller fall back to flat prior.
        log.debug(
            "scenario_prior: only %d features available for %s; falling back",
            features_fired, sym,
        )
        return None

    p_bull, p_base, p_bear = _map_to_probabilities(center, uncertainty)

    rationale_parts: list[str] = []
    if center_notes:
        rationale_parts.append("center: " + "; ".join(center_notes))
    if unc_notes:
        rationale_parts.append("uncertainty: " + "; ".join(unc_notes))
    rationale_parts.append(
        f"=> center={center:+.2f} uncertainty={uncertainty:.2f} "
        f"=> bull={p_bull:.2f}/base={p_base:.2f}/bear={p_bear:.2f}"
    )

    return {
        "bull": round(p_bull, 4),
        "base": round(p_base, 4),
        "bear": round(p_bear, 4),
        "center_score": round(center, 4),
        "uncertainty_score": round(uncertainty, 4),
        "feature_contributions": {
            **{f"center.{k}": round(v, 4) for k, v in center_contribs.items()},
            **{f"uncertainty.{k}": round(v, 4) for k, v in unc_contribs.items()},
        },
        # `rationale` keeps the deterministic math trail (audit/debug). The
        # frontend suppresses it; `rationale_plain` is the user-facing sentence.
        "rationale": " | ".join(rationale_parts)[:1200],
        "rationale_plain": _plain_prior_rationale(center, uncertainty, center_contribs, unc_contribs),
        "source": "per_symbol_prior_v1",
        "features_available": features_fired,
    }


# Friendly names for the prior's internal feature keys, so the plain-English
# rationale reads like a sentence instead of "momentum z=-0.33".
_FEATURE_NAMES = {
    "momentum": "price momentum",
    "growth": "revenue growth",
    "quality": "quality",
    "value": "valuation",
    "guidance": "management guidance",
    "revision": "estimate revisions",
    "consensus": "analyst consensus",
    "PT_dispersion": "analyst disagreement",
    "pt_dispersion": "analyst disagreement",
    "vol_1y": "price volatility",
    "short_interest": "short interest",
    "beta": "market sensitivity",
}


def _plain_prior_rationale(
    center: float,
    uncertainty: float,
    center_contribs: dict,
    unc_contribs: dict,
) -> str:
    """One plain-English sentence: which way the base rate leans, the main
    drivers, and how wide the uncertainty is. Deterministic; never raises."""
    def _name(k: str) -> str:
        return _FEATURE_NAMES.get(k, str(k).replace("_", " "))

    # Direction + top 2 center drivers by magnitude.
    if center > 0.1:
        lean = "leans bullish"
    elif center < -0.1:
        lean = "leans bearish"
    else:
        lean = "is roughly balanced"
    drivers = sorted((center_contribs or {}).items(), key=lambda kv: abs(kv[1]), reverse=True)
    top = [_name(k) for k, v in drivers[:2] if abs(v) >= 0.02]
    driver_clause = ""
    if top:
        driver_clause = " — driven mainly by " + (" and ".join(top))

    # Uncertainty width.
    if uncertainty >= 0.55:
        unc_clause = ", with high uncertainty widening both the bull and bear tails"
    elif uncertainty >= 0.3:
        unc_clause = ", with moderate uncertainty"
    else:
        unc_clause = ""

    return f"The historical base rate {lean}{driver_clause}{unc_clause}."


# ── Phase 4: evidence-defended probability trail (prior + bounded tilt) ──────

def build_probability_trail(
    prior: dict | None,
    final: dict | None,
    *,
    tilt_evidence_present: bool = False,
) -> dict | None:
    """Build the audit trail for scenario probabilities: the deterministic
    evidence-based prior, the analyst's final weights, the per-bucket tilt, and
    advisory flags. ADVISORY-ONLY — never clamps or blocks (the LA_PROB_TILT_GATE
    enforcement is a separate, forward-only step). Returns None when `final` is
    unusable. Never raises.

    `prior` / `final`: dicts with bull/base/bear in [0,1]. `tilt_evidence_present`
    is the corroboration signal (does the verdict cite independent evidence that
    could justify deviating from the base rate?).
    """
    if not isinstance(final, dict):
        return None
    try:
        fin = {k: float(final.get(k)) for k in ("bull", "base", "bear")}
    except (TypeError, ValueError):
        return None
    try:
        cap = float(os.getenv("LA_PROB_TILT_CAP", "0.15"))
    except (TypeError, ValueError):
        cap = 0.15
    out: dict[str, Any] = {
        "final": {k: round(v, 4) for k, v in fin.items()},
        "cap_pct": cap,
        "tilt_evidence_present": bool(tilt_evidence_present),
    }
    if isinstance(prior, dict) and all(
        isinstance(prior.get(k), (int, float)) for k in ("bull", "base", "bear")
    ):
        pri = {k: float(prior[k]) for k in ("bull", "base", "bear")}
        tilt = {k: round(fin[k] - pri[k], 4) for k in ("bull", "base", "bear")}
        max_tilt = max(abs(v) for v in tilt.values())
        flags: list[str] = []
        if max_tilt > 0.05 and not tilt_evidence_present:
            flags.append(
                "Probabilities deviate from the evidence-based base rate without "
                "independent corroborating evidence cited."
            )
        if max_tilt > cap:
            flags.append(
                f"Probability tilt {max_tilt:.0%} exceeds the {cap:.0%} guidance cap."
            )
        out.update({
            "prior": {k: round(v, 4) for k, v in pri.items()},
            "tilt": tilt,
            "max_tilt_pct": round(max_tilt, 4),
            "within_cap": max_tilt <= cap,
            "flags": flags,
            "status": "review" if flags else "consistent",
        })
    else:
        out["status"] = "no_prior"
        out["flags"] = []
    return out
