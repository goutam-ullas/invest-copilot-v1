# app/engines/macro_scenario_tilt.py
"""Macro Research Desk — Track A1: regime-conditional scenario tilt.

Makes the macro substrate genuinely DRIVE the Lead Analyst's bottom-up
bull/base/bear scenario odds (rather than decorate them in prose).

This is a STANDALONE, substrate-fed tilt applied **post-finalize** to the
verdict's `scenario_probabilities`, behind its OWN flag
(`MACRO_SCENARIO_TILT_ENABLED`, default off / ship-dark). It is independent
of the shelved `assumptions_researcher` (whose `_apply_macro_tilt` is bundled
inside the gated `ASSUMPTIONS_RESEARCHER_ENABLED=0` path and is nowcast-driven,
so it never fires while `recproba` ≈ 0.44%).

Design (deterministic, no LLM):
  Start from the LA's authored {bull, base, bear}. Compute an additive net
  tilt from four signal families, moderate by sector elasticity, clamp to
  ±0.12, shift base↔bear (or base↔bull) and renormalise to sum 1.0.

  1. Forward recession base rate (the key signal) — the conditions-met fix:
     ONLY apply the base rate whose CONDITION IS CURRENTLY MET (e.g. only the
     curve-inversion base rate if t10y2y < 0 NOW; only the LEI base rate if
     lei_yoy < -2 NOW; only the HY base rate if HY OAS > 5 NOW). Scale by how
     far the met base rate exceeds the unconditional recession base rate.
     This fixes the eval gap where the view leaned on a 53% inverted-curve
     base rate while the curve was +31bps.
  2. Regime-conditional sector outcome (0c) — the symbol's sector's 12m
     forward return in the CURRENT regime; bottom tercile → bear, top → bull.
  3. House view (0d) — sector in favored_exposures.avoid → bear, lean_into →
     bull, scaled by confidence.
  4. Live stress signals (secondary, market-wide) — VIX>25, and policy
     uncertainty (EPU) only when GENUINELY elevated → tiny bear nudge. NOTE:
     `panel["gpr_index"]` is FRED `USEPUINDXD` (Baker-Bloom-Davis Economic
     Policy Uncertainty), NOT Caldara-Iacoviello geopolitical-risk GPR (the
     panel kept the legacy key name after the 2026-05-18 source switch). EPU
     routinely sits 100–300, so the old `>150` cutoff fired on nearly every
     name as a flat per-name floor; it is now relative-to-trailing + a small
     weight so it can never dominate the discriminating sector/view signals.

Never raises. Returns the unchanged probs with applied=False on any miss.
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

# ── Tunables (env, safe defaults) ──────────────────────────────────────

# Net shift cap (slightly tighter than the old ±0.15 tilt).
TILT_CLAMP = float(os.getenv("MACRO_SCENARIO_TILT_CLAMP", "0.12"))

# Per-signal magnitudes (absolute pp on the bull/bear axis, pre-elasticity).
# Recession base-rate gap is scaled, the rest are fixed bands.
_BASE_RATE_GAP_SCALE = float(os.getenv("MACRO_TILT_BASE_RATE_SCALE", "0.30"))
_OUTCOME_TERCILE_MAX = float(os.getenv("MACRO_TILT_OUTCOME_MAX", "0.06"))
_HOUSE_VIEW_MAX = float(os.getenv("MACRO_TILT_HOUSE_VIEW_MAX", "0.05"))
_VIX_BEAR = float(os.getenv("MACRO_TILT_VIX_BEAR", "0.02"))
# Economic Policy Uncertainty (EPU = FRED USEPUINDXD, the series behind the
# legacy `gpr_index` panel key) — a small, market-wide nudge, NOT a per-name
# headline. Weight cut to ≤0.01 (was 0.02) so it can never out-vote the
# discriminating sector-outcome / house-view / conditions-met base-rate
# signals. See `_epu_tilt` for the elevated-band rule.
_EPU_BEAR = float(os.getenv("MACRO_TILT_EPU_BEAR", "0.01"))
# Relative trigger: EPU must run this far above its own trailing baseline
# (90d) before it counts as genuinely elevated (vs routine 100–300 noise).
_EPU_ELEVATED_RATIO = float(os.getenv("MACRO_TILT_EPU_ELEVATED_RATIO", "1.40"))
# Absolute-cutoff fallback when no trailing history is available — EPU only
# spends ~the top decile of its history above this, so it is a defensible
# "genuinely elevated" floor (the old 150 was ~the median).
_EPU_ELEVATED_ABS = float(os.getenv("MACRO_TILT_EPU_ELEVATED_ABS", "300"))

# Floor on any single scenario after the shift (avoids degenerate 0% legs).
_SCENARIO_FLOOR = float(os.getenv("MACRO_TILT_SCENARIO_FLOOR", "0.05"))

# House-view confidence → multiplier.
_CONFIDENCE_MULT = {"low": 0.4, "med": 0.7, "medium": 0.7, "high": 1.0}

# The 12m forward horizon is the core base-rate / outcome horizon.
_OUTCOME_HORIZON = 12


def _sector_elasticity(sector: str | None) -> float:
    """Macro-tilt multiplier for a GICS sector (cyclicals 1.0 … defensives 0.3,
    0.7 unknown). Imported from macro_regime (the un-gated home of the map) so
    we don't import from the shelved assumptions_researcher path."""
    try:
        from .macro_regime import sector_elasticity as _se
        return _se(sector)
    except Exception:
        return 0.7


# ── A2 integration: per-name macro-sensitivity → elasticity blend ──────

# How much the name's OWN macro sensitivity (vs a sector/universe norm) is
# allowed to scale the sector elasticity. The blended multiplier is bounded to
# [1-SPAN, 1+SPAN] so a high-sensitivity name tilts modestly MORE and a
# low-sensitivity name modestly LESS — never a sign flip, never a runaway.
_SENS_ELASTICITY_SPAN = float(os.getenv("MACRO_TILT_SENS_SPAN", "0.40"))
# Reference total |rate_beta|+|credit_beta| that maps to a neutral (1.0)
# multiplier — roughly the cross-universe norm for a mid-beta name. A name far
# above this is "more macro-sensitive than typical"; far below, less.
_SENS_REF_TOTAL = float(os.getenv("MACRO_TILT_SENS_REF", "0.030"))
# Minimum regression fit before we trust the betas to modulate magnitude.
_SENS_MIN_R2 = float(os.getenv("MACRO_TILT_SENS_MIN_R2", "0.05"))


def _sensitivity_elasticity_mult(symbol: str, region: str) -> tuple[float, dict | None]:
    """Per-name magnitude multiplier from A2 macro sensitivities.

    Uses the name's OWN rate + credit betas (the two with a clean directional
    macro meaning) relative to a universe-norm reference. Returns a multiplier
    in [1-SPAN, 1+SPAN] (neutral 1.0) and the sensitivity row (for provenance).
    Falls back to (1.0, None) — i.e. NO change, current behavior — whenever
    there is no usable sensitivity data, so SECTOR_ELASTICITY stays the driver.

    This only scales MAGNITUDE; the sign of every signal is untouched.
    """
    try:
        from .macro_sensitivity import get_macro_sensitivity
        sens = get_macro_sensitivity(symbol, region)
    except Exception:
        sens = None
    if not sens:
        return 1.0, None
    r2 = _f(sens.get("r2"))
    rate_b = _f(sens.get("rate_beta"))
    credit_b = _f(sens.get("credit_beta"))
    if r2 is None or r2 < _SENS_MIN_R2 or rate_b is None or credit_b is None:
        return 1.0, sens
    total = abs(rate_b) + abs(credit_b)
    if _SENS_REF_TOTAL <= 0:
        return 1.0, sens
    # Ratio>1 → more sensitive than the norm; <1 → less. Map deviation onto the
    # bounded span via a clamped linear blend.
    ratio = total / _SENS_REF_TOTAL
    dev = max(-1.0, min(1.0, ratio - 1.0))
    mult = 1.0 + (_SENS_ELASTICITY_SPAN * dev)
    return mult, sens


def _f(v) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        if f != f:  # NaN
            return None
        return f
    except (TypeError, ValueError):
        return None


def _normalize_sector(sector: str | None) -> str | None:
    """Canonicalise a couple of common GICS aliases so the 0c sector-outcome
    lookup (bucket = GICS name) and house-view matching line up."""
    if not sector:
        return None
    s = sector.strip()
    aliases = {
        "Technology": "Information Technology",
        "Healthcare": "Health Care",
    }
    return aliases.get(s, s)


# ── Signal 1: forward recession base rate (conditions-met) ─────────────


def _recession_base_rate_tilt(panel: dict) -> tuple[float, list[str]]:
    """Bear tilt from the forward recession base rate — but ONLY for the
    condition(s) currently MET in the live panel. Scaled by how far the met
    base rate exceeds the unconditional recession base rate.

    Returns (bear_pp, signals[]). bear_pp >= 0.
    """
    from .macro_history import fetch_base_rate

    # Unconditional recession base rate = the warning-signal hit-rate floor.
    # We approximate the unconditional rate as the min of the available
    # warning-signal hit rates (a conservative reference), defaulting to a
    # historical ~0.16 (12m recession incidence) when none resolve.
    unconditional = 0.16
    try:
        floors = []
        for cond in (
            "warning_signal_hit_rate:curve_inverted",
            "warning_signal_hit_rate:lei_negative",
            "warning_signal_hit_rate:hy_widening",
        ):
            br = fetch_base_rate(cond)
            p = _f((br or {}).get("prob"))
            if p is not None:
                floors.append(p)
        if floors:
            unconditional = min(floors)
    except Exception:
        pass

    t10y2y = _f(panel.get("t10y2y"))
    lei_yoy = _f(panel.get("lei_yoy"))
    hy = _f(panel.get("bamlh0a0hym2"))

    # (condition_key, currently_met, short_label)
    candidates: list[tuple[str, bool, str]] = [
        ("curve_inverted_3m->recession_12m", t10y2y is not None and t10y2y < 0, "curve inverted"),
        ("lei_yoy_below_neg2->recession_12m", lei_yoy is not None and lei_yoy < -2.0, "LEI YoY < -2%"),
        ("hy_oas_above_5->recession_12m", hy is not None and hy > 5.0, "HY OAS > 5%"),
    ]

    best_excess = 0.0
    signals: list[str] = []
    for cond, met, label in candidates:
        if not met:
            continue
        try:
            br = fetch_base_rate(cond)
        except Exception:
            br = None
        p = _f((br or {}).get("prob"))
        if p is None:
            continue
        excess = p - unconditional
        if excess > 0:
            signals.append(f"{label}: P(recession 12m)={p:.0%} (+{excess:.0%} vs base)")
            if excess > best_excess:
                best_excess = excess

    # Scale the strongest met-condition excess into a bear pp.
    bear_pp = best_excess * _BASE_RATE_GAP_SCALE
    return bear_pp, signals


# ── Signal 2: regime-conditional sector outcome (0c) ───────────────────


def _sector_outcome_tilt(regime: str | None, sector: str | None) -> tuple[float, list[str]]:
    """Bear/bull tilt from the symbol sector's 12m forward return in the
    CURRENT regime vs the cross-sector distribution for that regime.
    Bottom tercile → bear; top tercile → bull. Magnitude ∝ gap.

    Returns (signed_pp, signals[]). Positive = bear, negative = bull.
    """
    if not regime or not sector:
        return 0.0, []
    from .macro_regime_outcomes import get_regime_outcomes

    try:
        rows = get_regime_outcomes(regime, dimension="sector")
    except Exception:
        rows = None
    if not rows:
        return 0.0, []

    # Filter to the core 12m horizon.
    cells = [
        r for r in rows
        if r.get("horizon_months") == _OUTCOME_HORIZON and r.get("fwd_return_mean") is not None
    ]
    if len(cells) < 3:
        return 0.0, []

    returns = sorted(_f(r["fwd_return_mean"]) for r in cells if _f(r["fwd_return_mean"]) is not None)
    if len(returns) < 3:
        return 0.0, []

    # This sector's cell.
    mine = next((r for r in cells if r.get("bucket") == sector), None)
    if mine is None:
        return 0.0, []
    my_ret = _f(mine.get("fwd_return_mean"))
    if my_ret is None:
        return 0.0, []

    n = len(returns)
    lo = returns[max(0, n // 3 - 1)]            # ~bottom tercile boundary
    hi = returns[min(n - 1, (2 * n) // 3)]      # ~top tercile boundary
    mn, mx = returns[0], returns[-1]
    span = (mx - mn) or 1e-9

    if my_ret <= lo:
        # Bottom tercile → bear. Gap from the lo boundary, normalised by span.
        gap = (lo - my_ret) / span
        pp = min(_OUTCOME_TERCILE_MAX, _OUTCOME_TERCILE_MAX * (0.5 + gap))
        return pp, [f"{sector} bottom-tercile in {regime} (12m fwd {my_ret:+.0%})"]
    if my_ret >= hi:
        gap = (my_ret - hi) / span
        pp = min(_OUTCOME_TERCILE_MAX, _OUTCOME_TERCILE_MAX * (0.5 + gap))
        return -pp, [f"{sector} top-tercile in {regime} (12m fwd {my_ret:+.0%})"]
    return 0.0, []


# ── Signal 3: house view (0d) ──────────────────────────────────────────


def _house_view_tilt(sector: str | None, region: str) -> tuple[float, list[str]]:
    """Bear/bull tilt from the Dawo Macro View's favored_exposures, scaled by
    the view's confidence. Sector in `avoid` → bear; in `lean_into` → bull.

    Matching is substring-insensitive (the view's exposures are free text like
    "Utilities" / "high-quality defensives") so we test both directions.

    Returns (signed_pp, signals[]). Positive = bear, negative = bull.
    """
    if not sector:
        return 0.0, []
    from .macro_view import get_macro_view

    try:
        view = get_macro_view(region) or {}
    except Exception:
        return 0.0, []
    fe = view.get("favored_exposures") or {}
    if not isinstance(fe, dict):
        return 0.0, []
    lean_into = [str(x) for x in (fe.get("lean_into") or [])]
    avoid = [str(x) for x in (fe.get("avoid") or [])]

    conf = str(view.get("confidence") or "med").lower()
    mult = _CONFIDENCE_MULT.get(conf, 0.7)

    sec_l = sector.lower()

    def _hit(items: list[str]) -> bool:
        for it in items:
            il = it.lower()
            if sec_l in il or il in sec_l:
                return True
        return False

    avoid_hit = _hit(avoid)
    lean_hit = _hit(lean_into)

    # If both somehow hit, prefer the explicit avoid (downside protection).
    if avoid_hit:
        return _HOUSE_VIEW_MAX * mult, [f"house view: avoid {sector} (conf={conf})"]
    if lean_hit:
        return -_HOUSE_VIEW_MAX * mult, [f"house view: lean into {sector} (conf={conf})"]
    return 0.0, []


# ── Signal 4: live stress (secondary) ──────────────────────────────────


def _epu_elevated(epu: float) -> bool:
    """Is policy uncertainty (EPU) GENUINELY elevated right now?

    EPU (FRED USEPUINDXD) routinely sits 100–300, so a flat absolute cutoff
    (the old `>150`) fires on most days and turns this into a near-universal
    per-name floor. Instead we judge EPU relative to its OWN recent trailing
    level: elevated = running ≥`_EPU_ELEVATED_RATIO`× its 90d baseline. When
    no trailing history is available, fall back to a high absolute cutoff
    (`_EPU_ELEVATED_ABS` ≈ top-decile) rather than the old median-ish 150.
    """
    try:
        from .macro_panel import get_trend
        tr = get_trend("gpr_index", lookback_days=90)
    except Exception:
        tr = None
    baseline = _f((tr or {}).get("prior"))
    if baseline is not None and baseline > 0:
        return epu >= baseline * _EPU_ELEVATED_RATIO
    # No trailing baseline → absolute high-cutoff fallback only.
    return epu >= _EPU_ELEVATED_ABS


def _stress_tilt(panel: dict) -> tuple[float, list[str]]:
    """Small, MARKET-WIDE bear nudge from live cross-asset stress.

    Two inputs, both deliberately tiny so they modify rather than headline the
    per-name tilt:
      • VIX>25 — realised-vol risk-off.
      • Policy uncertainty (EPU, `panel["gpr_index"]` = FRED USEPUINDXD), but
        ONLY when genuinely elevated vs its own trailing baseline (see
        `_epu_elevated`) — never the old flat `>150` floor that fired on
        nearly every name.
    """
    bear = 0.0
    signals: list[str] = []
    vix = _f(panel.get("vixcls"))
    if vix is not None and vix > 25:
        bear += _VIX_BEAR
        signals.append(f"VIX {vix:.0f}")
    epu = _f(panel.get("gpr_index"))  # legacy key; series is EPU, not GPR
    if epu is not None and _epu_elevated(epu):
        bear += _EPU_BEAR
        signals.append(f"policy uncertainty (EPU) elevated {epu:.0f}")
    return bear, signals


# ── Public entry point ─────────────────────────────────────────────────


def compute_macro_scenario_tilt(
    scenario_probs: dict | None,
    symbol: str,
    sector: str | None,
    region: str = "us",
) -> dict:
    """Tilt the LA's authored bull/base/bear scenario odds by the macro
    substrate. Deterministic. Never raises.

    Returns:
      {
        "tilted": {bull, base, bear},   # renormalised to 1.0
        "delta_bear_pp": float,         # post.bear - pre.bear, in pp
        "rationale": str,               # one-line summary
        "signals": [str, ...],          # the signals that fired
        "applied": bool,                # False → tilted == input, no change
      }
    """
    # Default no-op shape (returned unchanged on any degenerate input / error).
    def _noop(probs: dict | None) -> dict:
        safe = probs if isinstance(probs, dict) else {}
        return {
            "tilted": {
                "bull": safe.get("bull"),
                "base": safe.get("base"),
                "bear": safe.get("bear"),
            },
            "delta_bear_pp": 0.0,
            "rationale": "",
            "signals": [],
            "applied": False,
        }

    try:
        if not isinstance(scenario_probs, dict):
            return _noop(scenario_probs)

        bull = _f(scenario_probs.get("bull"))
        base = _f(scenario_probs.get("base"))
        bear = _f(scenario_probs.get("bear"))
        if bull is None or base is None or bear is None:
            return _noop(scenario_probs)

        total = bull + base + bear
        if total <= 0:
            return _noop(scenario_probs)
        # Normalise the input first so the tilt math is on a clean simplex.
        bull, base, bear = bull / total, base / total, bear / total

        sector_c = _normalize_sector(sector)
        base_elasticity = _sector_elasticity(sector_c)

        # A2: blend the name's OWN macro sensitivity into the elasticity
        # (magnitude only, never sign). Falls back to the sector elasticity
        # unchanged when there is no sensitivity data.
        sens_mult, sens_row = _sensitivity_elasticity_mult(symbol, region)
        elasticity = base_elasticity * sens_mult

        # Live macro substrate.
        try:
            from .macro_panel import get_latest_panel
            panel = get_latest_panel() or {}
        except Exception:
            panel = {}
        try:
            from .macro_regime import get_latest_regime
            regime_row = get_latest_regime() or {}
        except Exception:
            regime_row = {}
        regime = regime_row.get("regime")

        # Net signed pp: positive = toward bear, negative = toward bull.
        net = 0.0
        signals: list[str] = []

        # 1) Forward recession base rate (conditions-met). Bear-only.
        try:
            br_pp, br_sig = _recession_base_rate_tilt(panel)
            net += br_pp
            signals.extend(br_sig)
        except Exception as e:
            log.debug("macro_scenario_tilt: base-rate signal failed: %s", e)

        # 2) Regime-conditional sector outcome (0c). Signed.
        try:
            out_pp, out_sig = _sector_outcome_tilt(regime, sector_c)
            net += out_pp
            signals.extend(out_sig)
        except Exception as e:
            log.debug("macro_scenario_tilt: sector-outcome signal failed: %s", e)

        # 3) House view (0d). Signed.
        try:
            hv_pp, hv_sig = _house_view_tilt(sector_c, region)
            net += hv_pp
            signals.extend(hv_sig)
        except Exception as e:
            log.debug("macro_scenario_tilt: house-view signal failed: %s", e)

        # 4) Live stress (secondary). Bear-only.
        try:
            st_pp, st_sig = _stress_tilt(panel)
            net += st_pp
            signals.extend(st_sig)
        except Exception as e:
            log.debug("macro_scenario_tilt: stress signal failed: %s", e)

        # A2 provenance: note when the name's own sensitivity meaningfully
        # scaled the magnitude (sign untouched).
        if sens_row is not None and abs(sens_mult - 1.0) >= 0.05:
            rate_b = _f(sens_row.get("rate_beta"))
            credit_b = _f(sens_row.get("credit_beta"))
            lean = "more" if sens_mult > 1.0 else "less"
            signals.append(
                f"macro-sensitivity {lean} ({sens_mult:.2f}×; rate β="
                f"{rate_b:+.3f}, credit β={credit_b:+.3f})"
            )

        # Moderate by sector elasticity (cyclicals move more, defensives less),
        # already blended with the name's own A2 sensitivity above.
        net *= elasticity

        # Clamp the net shift.
        net = max(-TILT_CLAMP, min(TILT_CLAMP, net))

        if abs(net) < 1e-4:
            res = _noop({"bull": bull, "base": base, "bear": bear})
            return res

        # Apply: shift weight between base and the directional tail.
        if net > 0:
            # Toward bear: pull from base into bear.
            shift = min(net, max(0.0, base - _SCENARIO_FLOOR))
            new_base = base - shift
            new_bear = bear + shift
            new_bull = bull
        else:
            # Toward bull: pull from base into bull.
            shift = min(-net, max(0.0, base - _SCENARIO_FLOOR))
            new_base = base - shift
            new_bull = bull + shift
            new_bear = bear

        s = new_bull + new_base + new_bear
        if s <= 0:
            return _noop({"bull": bull, "base": base, "bear": bear})
        t_bull = new_bull / s
        t_base = new_base / s
        t_bear = new_bear / s

        delta_bear_pp = round((t_bear - bear) * 100, 1)

        direction = "bear" if net > 0 else "bull"
        regime_lbl = regime or "unknown regime"
        beta_lbl = (
            "high-beta cyclical" if elasticity >= 0.9
            else "defensive" if elasticity <= 0.4
            else "mid-beta"
        )
        rationale = (
            f"{regime_lbl}: {abs(delta_bear_pp):.0f}pp {direction} tilt for a "
            f"{beta_lbl} {sector_c or 'name'}"
        )
        if signals:
            rationale += " — " + "; ".join(signals[:3])

        out = {
            "tilted": {
                "bull": round(t_bull, 4),
                "base": round(t_base, 4),
                "bear": round(t_bear, 4),
            },
            "delta_bear_pp": delta_bear_pp,
            "rationale": rationale[:600],
            "signals": signals,
            "applied": True,
        }
        # A2 provenance: record the per-name sensitivity that shaped magnitude.
        if sens_row is not None:
            out["sensitivity"] = {
                "rate_beta": _f(sens_row.get("rate_beta")),
                "fx_beta": _f(sens_row.get("fx_beta")),
                "credit_beta": _f(sens_row.get("credit_beta")),
                "r2": _f(sens_row.get("r2")),
                "elasticity_mult": round(sens_mult, 3),
            }
        return out
    except Exception as e:
        log.warning("compute_macro_scenario_tilt(%s) failed: %s", symbol, e)
        return _noop(scenario_probs)
