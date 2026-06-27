# app/engines/macro_fit.py
"""Macro Research Desk — Track A3: per-symbol "macro fit" regime read.

Makes Track A's macro layer VISIBLE on the Brief: a one-line, RESEARCH-FRAMED
read of how the current regime fits a given stock — e.g.

    "A regime tailwind — Information Technology has historically returned +18%
     over the next 12m in expansion regimes (the strongest sector), and Dawo's
     house view leans into it."

This is the user-facing, INFORMATIONAL sibling of A1's scenario tilt
(`macro_scenario_tilt.py`). The tilt nudges the odds; the FIT read is shown
regardless of whether we tilt — it tells the user how the macro backdrop sits
against the name they're looking at.

Design (deterministic, NO LLM, never raises):
  Reuse the SAME substrate A1 reads:
    • macro_regime.get_latest_regime()            → current regime
    • macro_regime_outcomes.get_regime_outcomes() → 0c: the sector's historical
      12m forward return in THIS regime + where it ranks across sectors
    • macro_view.get_macro_view()                 → 0d: favored_exposures
      (lean_into / avoid), confidence, headline
    • symbol_enrichment.get_enriched_symbols()    → the symbol's GICS sector

  Label logic:
    • 0c rank: top-tercile sector → tailwind vote; bottom-tercile → headwind vote
    • 0d house view: sector ∈ lean_into → tailwind vote; ∈ avoid → headwind vote
    • agree (both tailwind / both headwind, or one votes + the other neutral) →
      that label; CONFLICT (one tailwind + one headwind) or both neutral →
      'neutral'.

CRITICAL FRAMING — RESEARCH, NOT ADVICE. The line is an ASSESSMENT / READ of the
regime fit, NEVER an instruction. "Energy faces a regime headwind — historically
the weakest sector in this regime", NOT "avoid Energy". The 0d view stores
lean_into/avoid internally; the user-facing copy stays assessment-framed.

We lead with the DURABLE signal (regime + sector-in-regime outcome + house view)
and deliberately keep transient cross-asset stress (policy uncertainty / VIX)
OUT of the per-name headline — policy uncertainty in particular (EPU = FRED
USEPUINDXD, the series behind the panel's legacy `gpr_index` key; NOT
Caldara-Iacoviello geopolitical-risk GPR) is an undiscriminating, market-wide
signal, so surfacing a per-name "policy-uncertainty" floor would be noise, not
a fit read.

Returns None when there is no sector or no substrate, so the frontend renders
nothing.
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

# ── Tunables (env, safe defaults) ──────────────────────────────────────

# Core forward horizon for the 0c sector-in-regime outcome.
_OUTCOME_HORIZON = int(os.getenv("MACRO_FIT_OUTCOME_HORIZON", "12"))

# Minimum number of sector cells before a tercile read is trustworthy.
_MIN_SECTOR_CELLS = int(os.getenv("MACRO_FIT_MIN_SECTOR_CELLS", "3"))


# ── Small helpers ──────────────────────────────────────────────────────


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
    """Canonicalise common GICS aliases so the 0c sector-outcome lookup
    (bucket == GICS name) and house-view matching line up. Mirrors
    macro_scenario_tilt._normalize_sector."""
    if not sector:
        return None
    s = str(sector).strip()
    if not s:
        return None
    aliases = {
        "Technology": "Information Technology",
        "Healthcare": "Health Care",
    }
    return aliases.get(s, s)


def _ret_fmt(v) -> str:
    """A 0c forward-return (decimal) → a percent string (+18%)."""
    f = _f(v)
    if f is None:
        return "n/a"
    return f"{f * 100:+.0f}%"


def _regime_label(regime: str | None) -> str:
    """Human-readable regime phrase ('expansion regimes', 'late-cycle regimes')."""
    if not regime:
        return "the current regime"
    r = str(regime).replace("_", "-")
    return f"{r} regimes"


def _resolve_sector(symbol: str, region: str) -> str | None:
    """Best-effort GICS sector for the symbol via the centralized enrichment
    layer (company_profiles / screen_results / static GICS map). None on miss."""
    try:
        from .symbol_enrichment import get_enriched_symbols
        enr = get_enriched_symbols([symbol], region=region) or {}
        row = enr.get(symbol.upper()) or {}
        return row.get("sector")
    except Exception as e:
        log.debug("macro_fit: sector resolve failed for %s: %s", symbol, e)
        return None


# ── Signal 1: 0c sector-in-regime tercile read ─────────────────────────


def _sector_outcome_read(regime: str | None, sector: str | None) -> dict | None:
    """The symbol's sector's 12m forward return in THIS regime + its rank across
    sectors. Returns:
        {vote: 'tailwind'|'headwind'|None, my_ret: float, rank: 'top'|'bottom'|'mid',
         best_bucket, best_ret, worst_bucket, worst_ret, n}
    or None when there's no usable 0c data for the sector.
    """
    if not regime or not sector:
        return None
    try:
        from .macro_regime_outcomes import get_regime_outcomes
        rows = get_regime_outcomes(regime, dimension="sector", region="us")
    except Exception as e:
        log.debug("macro_fit: 0c read failed: %s", e)
        rows = None
    if not rows:
        return None

    cells = [
        r for r in rows
        if r.get("horizon_months") == _OUTCOME_HORIZON
        and _f(r.get("fwd_return_mean")) is not None
    ]
    if len(cells) < _MIN_SECTOR_CELLS:
        return None

    ranked = sorted(cells, key=lambda r: _f(r.get("fwd_return_mean")), reverse=True)
    n = len(ranked)
    best = ranked[0]
    worst = ranked[-1]

    mine = next((r for r in cells if r.get("bucket") == sector), None)
    if mine is None:
        # We can still surface context (best/worst) but with no own-sector read.
        return {
            "vote": None,
            "my_ret": None,
            "rank": "unknown",
            "best_bucket": best.get("bucket"),
            "best_ret": _f(best.get("fwd_return_mean")),
            "worst_bucket": worst.get("bucket"),
            "worst_ret": _f(worst.get("fwd_return_mean")),
            "n": n,
        }
    my_ret = _f(mine.get("fwd_return_mean"))

    # Tercile boundaries by position in the ranked list.
    top_cut = max(0, (n // 3) - 1)          # index boundary for top tercile
    bot_cut = min(n - 1, n - (n // 3))      # index boundary for bottom tercile
    my_idx = next((i for i, r in enumerate(ranked) if r.get("bucket") == sector), None)

    rank = "mid"
    vote: str | None = None
    if my_idx is not None:
        if my_idx <= top_cut:
            rank, vote = "top", "tailwind"
        elif my_idx >= bot_cut:
            rank, vote = "bottom", "headwind"

    return {
        "vote": vote,
        "my_ret": my_ret,
        "rank": rank,
        "is_best": mine.get("bucket") == best.get("bucket"),
        "is_worst": mine.get("bucket") == worst.get("bucket"),
        "best_bucket": best.get("bucket"),
        "best_ret": _f(best.get("fwd_return_mean")),
        "worst_bucket": worst.get("bucket"),
        "worst_ret": _f(worst.get("fwd_return_mean")),
        "n": n,
    }


# ── Signal 2: 0d house view membership ─────────────────────────────────


def _house_view_read(sector: str | None, region: str) -> dict | None:
    """Whether the symbol's sector is in the house view's lean_into / avoid set,
    plus the view's confidence. Substring-insensitive (exposures are free text
    like 'high-quality defensives'), mirrors macro_scenario_tilt._house_view_tilt.

    Returns {vote: 'tailwind'|'headwind'|None, confidence: str} or None.
    """
    if not sector:
        return None
    try:
        from .macro_view import get_macro_view
        view = get_macro_view(region) or {}
    except Exception as e:
        log.debug("macro_fit: 0d read failed: %s", e)
        return None
    if not view:
        return None

    fe = view.get("favored_exposures") or {}
    if not isinstance(fe, dict):
        fe = {}
    lean_into = [str(x) for x in (fe.get("lean_into") or [])]
    avoid = [str(x) for x in (fe.get("avoid") or [])]
    conf = str(view.get("confidence") or "med").lower()

    sec_l = sector.lower()

    def _hit(items: list[str]) -> bool:
        for it in items:
            il = it.lower()
            if sec_l and (sec_l in il or il in sec_l):
                return True
        return False

    avoid_hit = _hit(avoid)
    lean_hit = _hit(lean_into)

    vote: str | None = None
    if avoid_hit:
        vote = "headwind"      # explicit avoid wins if both somehow match
    elif lean_hit:
        vote = "tailwind"

    return {"vote": vote, "confidence": conf}


# ── Signal 3 (A2): per-name macro sensitivity attribute ────────────────

# Thresholds for calling a beta "notable" — set so only genuinely sensitive
# names earn the clause (a weak |beta| reads as just market noise).
_RATE_NOTABLE = float(os.getenv("MACRO_FIT_RATE_NOTABLE", "0.020"))    # |Δreturn|/Δ10Y
_CREDIT_NOTABLE = float(os.getenv("MACRO_FIT_CREDIT_NOTABLE", "0.020"))  # |Δreturn|/ΔHY OAS
_FX_NOTABLE = float(os.getenv("MACRO_FIT_FX_NOTABLE", "0.50"))         # |Δreturn|/USD %ret
_SENS_MIN_R2 = float(os.getenv("MACRO_FIT_SENS_MIN_R2", "0.05"))


def _sensitivity_clause(symbol: str, region: str) -> str | None:
    """A short, RESEARCH-FRAMED ATTRIBUTE describing the name's OWN macro
    exposure from A2 betas — e.g. "a rate-sensitive, long-duration name",
    "credit-sensitive", "USD-sensitive". An attribute, never advice.

    Picks the single most pronounced exposure (so the line stays short). Returns
    None when there is no sensitivity data, the fit is too weak (r2 < min), or no
    beta clears its notable threshold — graceful no-op."""
    try:
        from .macro_sensitivity import get_macro_sensitivity
        sens = get_macro_sensitivity(symbol, region)
    except Exception:
        sens = None
    if not sens:
        return None
    r2 = _f(sens.get("r2"))
    if r2 is None or r2 < _SENS_MIN_R2:
        return None
    rate_b = _f(sens.get("rate_beta"))
    credit_b = _f(sens.get("credit_beta"))
    fx_b = _f(sens.get("fx_beta"))

    # Rank candidate exposures by how far each clears its notable threshold.
    candidates: list[tuple[float, str]] = []
    # Rate: NEGATIVE rate_beta = hurt by rising rates = long-duration.
    if rate_b is not None and abs(rate_b) >= _RATE_NOTABLE:
        score = abs(rate_b) / _RATE_NOTABLE
        if rate_b < 0:
            candidates.append((score, "a rate-sensitive, long-duration name"))
        else:
            candidates.append((score, "a name that has tended to benefit from rising rates"))
    # Credit: NEGATIVE credit_beta = hurt by widening spreads = credit-sensitive.
    if credit_b is not None and abs(credit_b) >= _CREDIT_NOTABLE and credit_b < 0:
        score = abs(credit_b) / _CREDIT_NOTABLE
        candidates.append((score, "a credit-sensitive name"))
    # FX: read on magnitude (sign less directionally clean).
    if fx_b is not None and abs(fx_b) >= _FX_NOTABLE:
        score = abs(fx_b) / _FX_NOTABLE
        candidates.append((score, "a USD-sensitive name"))

    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


# ── Copy assembly (assessment-framed; NO imperative verbs) ─────────────


_HEADLINES = {
    "tailwind": "A regime tailwind",
    "headwind": "A regime headwind",
    "neutral": "Macro-neutral",
}


def _build_detail(
    label: str,
    regime: str | None,
    sector: str,
    outcome: dict | None,
    house: dict | None,
    sensitivity_clause: str | None = None,
) -> str:
    """One grounded, assessment-framed sentence citing the real 0c figure +
    the regime + (where present) the house-view stance + (A2) the name's own
    macro-sensitivity attribute. Never imperative."""
    regime_phrase = _regime_label(regime)
    bits: list[str] = []

    if outcome and outcome.get("my_ret") is not None:
        ret = _ret_fmt(outcome.get("my_ret"))
        if outcome.get("is_best"):
            superlative = " — the strongest sector"
        elif outcome.get("is_worst"):
            superlative = " — the weakest sector"
        elif outcome.get("rank") == "top":
            superlative = " — among the strongest sectors"
        elif outcome.get("rank") == "bottom":
            superlative = " — among the weakest sectors"
        else:
            superlative = ""
        bits.append(
            f"{sector} has historically returned {ret} over the next "
            f"{_OUTCOME_HORIZON}m in {regime_phrase}{superlative}"
        )
    elif outcome and outcome.get("best_bucket"):
        # No own-sector cell, but we can still cite the regime's extremes.
        bits.append(
            f"in {regime_phrase}, {outcome.get('best_bucket')} has historically led "
            f"({_ret_fmt(outcome.get('best_ret'))} over {_OUTCOME_HORIZON}m) and "
            f"{outcome.get('worst_bucket')} lagged ({_ret_fmt(outcome.get('worst_ret'))})"
        )

    # House-view stance — assessment-framed ("the house view leans into / is
    # cautious on"), never an order.
    if house and house.get("vote") == "tailwind":
        bits.append("Dawo's house view leans into it")
    elif house and house.get("vote") == "headwind":
        bits.append("Dawo's house view is cautious on it")

    if not bits:
        # Truly neutral with thin substrate — keep it honest, no fabrication.
        base = (
            f"{sector} sits mid-pack against the {(_regime_label(regime))[:-1]} "
            f"backdrop — no decisive regime read either way"
        )
        if sensitivity_clause:
            # Even with a thin regime read we can still note the name's own
            # macro exposure (an attribute, not advice).
            return f"{base}, though it screens as {sensitivity_clause}."
        return base + "."

    sentence = "; ".join(bits)
    # Capitalize first letter.
    sentence = sentence[0].upper() + sentence[1:]
    # A2: append the name's own macro-sensitivity ATTRIBUTE as a short trailing
    # clause (assessment-framed, never imperative). Kept brief so the line
    # doesn't bloat.
    if sensitivity_clause:
        sentence += f" — it also screens as {sensitivity_clause}"
    if not sentence.endswith("."):
        sentence += "."
    return sentence


def _build_signals(outcome: dict | None, house: dict | None, regime: str | None) -> list[str]:
    """Compact provenance list (for tooltips / debugging). Assessment-framed."""
    sig: list[str] = []
    if regime:
        sig.append(f"regime: {regime}")
    if outcome and outcome.get("my_ret") is not None:
        sig.append(
            f"sector 0c: {_ret_fmt(outcome.get('my_ret'))} over {_OUTCOME_HORIZON}m "
            f"({outcome.get('rank')}-tercile, n={outcome.get('n')})"
        )
    if house and house.get("vote"):
        stance = "leans into" if house["vote"] == "tailwind" else "cautious on"
        sig.append(f"house view {stance} (conf={house.get('confidence')})")
    return sig


# ── Public entry point ─────────────────────────────────────────────────


def compute_macro_fit(
    symbol: str,
    sector: str | None = None,
    region: str = "us",
) -> dict | None:
    """Per-symbol macro-fit read: how the current regime sits against this stock.

    Deterministic, RESEARCH-FRAMED, never raises. Returns:
      {
        "label": 'tailwind' | 'headwind' | 'neutral',
        "headline": str,    # assessment-framed phrase ("A regime tailwind")
        "detail": str,      # one grounded sentence citing the real 0c figure
        "regime": str,      # the current regime
        "sector": str,
        "signals": [str],   # compact provenance
      }
    or None when there is no sector or no usable substrate (→ frontend renders
    nothing).
    """
    try:
        sym = (symbol or "").strip().upper()
        if not sym:
            return None

        sector_c = _normalize_sector(sector) or _normalize_sector(
            _resolve_sector(sym, region)
        )
        if not sector_c:
            return None

        # Current regime (the anchor everything conditions on).
        try:
            from .macro_regime import get_latest_regime
            regime_row = get_latest_regime() or {}
        except Exception as e:
            log.debug("macro_fit: regime read failed: %s", e)
            regime_row = {}
        regime = regime_row.get("regime")

        outcome = _sector_outcome_read(regime, sector_c)
        house = _house_view_read(sector_c, region)

        # Need at least ONE substrate signal to say anything.
        if outcome is None and house is None:
            return None

        # ── Combine the two votes into a label ──
        o_vote = (outcome or {}).get("vote")
        h_vote = (house or {}).get("vote")
        votes = [v for v in (o_vote, h_vote) if v]

        if not votes:
            label = "neutral"
        elif all(v == "tailwind" for v in votes):
            label = "tailwind"
        elif all(v == "headwind" for v in votes):
            label = "headwind"
        else:
            # Conflict (one tailwind + one headwind) → neutral.
            label = "neutral"

        # A2: the name's OWN macro-sensitivity attribute (graceful None on no data).
        sens_clause = _sensitivity_clause(sym, region)

        headline = _HEADLINES[label]
        detail = _build_detail(label, regime, sector_c, outcome, house, sens_clause)
        signals = _build_signals(outcome, house, regime)
        if sens_clause:
            signals.append(f"sensitivity: {sens_clause}")

        return {
            "label": label,
            "headline": headline,
            "detail": detail,
            "regime": regime,
            "sector": sector_c,
            "signals": signals,
        }
    except Exception as e:
        log.warning("compute_macro_fit(%s) failed: %s", symbol, e)
        return None
