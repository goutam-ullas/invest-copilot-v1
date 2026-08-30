# app/engines/expectations/expectations_inversion.py
"""Expectations inversion — the expectations-first spine (Phase 1, PR-1.3).

Extends forward_model._reverse_dcf from a single-growth bisection to a
multi-driver solve over (g0, fade λ, steady-state margin m*, margin-ramp
horizon T) that reproduces spot within ±1%, REGULARIZED toward the cohort
base-rate prior — i.e. "the most historically plausible expectations
consistent with the price". Price enters once, as the question.

Mechanism:
  - The CAPM WACC chain (_compute_wacc) is held FIXED — we invert the growth /
    margin expectations, not the discount rate.
  - Drivers are pulled toward their base-rate cohort priors by minimizing the
    Mahalanobis distance to the prior mean subject to implied_price ≈ spot.
    Weakly-identified drivers (fade rate, ramp horizon — wide priors) absorb
    most of the price-matching deviation; the level drivers (g0, m*) move
    least, so the solution stays historically plausible.
  - Sector routing: banks / REITs / insurance are NOT FCF-invertible (the JPM
    +229% garbage-DCF failure). They return {"invertible": False} with the
    appropriate framework, never a bogus number.
  - The dual diagnostic holds growth at consensus and solves the WACC (hence
    the implied ERP) that reproduces spot — "what risk premium is the market
    demanding if consensus growth is right".

Reuses forward_model._extract_historical (anchor_date-aware) + the share-count
cross-validation / equity-floor guards. Pure Python, zero LLM, never raises.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import text

from ...db import get_engine  # noqa: F401 — re-exported for test monkeypatching
from . import base_rate_engine as bre

log = logging.getLogger(__name__)

MODEL_VERSION = "expectations_inversion:v1"

# Explicit projection window (years) — terminal value after this.
_N_EXPLICIT = 10
# Solve tolerance: reproduce spot within ±1%.
_PRICE_TOL = float(os.getenv("XE_INVERSION_PRICE_TOL", "0.01"))
# Cap tolerance: when spot lies just BEYOND the reachable driver range, the g0
# fallback clamps at a bound and reproduces spot only to within this wider band.
# That is still a meaningful directional read ("implied growth is at least the
# model ceiling"), so we keep it invertible but flagged. Misses beyond this are
# genuinely un-invertible (the driver space cannot speak to the price).
_CAP_TOL = float(os.getenv("XE_INVERSION_CAP_TOL", "0.05"))
_MAX_NEWTON_ITERS = 60

# --- Buyback / dilution per-share accretion (fix: reverse-DCF implied-growth
# inflation) -----------------------------------------------------------------
# The inversion prices per-share value, but the base kernel held the share count
# FIXED across the projection. A company retiring ~3%/yr of its float (AAPL) —
# or any net-buyback name — delivers per-share accretion the fixed-share
# FCFF-per-current-share model cannot express, so the solver was forced to jam
# the ENTIRE valuation premium into revenue growth g0 → a structurally inflated
# implied_5y_cagr (AAPL 23.5% vs 8.7% trailing). This mirrors the production
# forward_model DCF, which already drifts the share count over the projection
# horizon (forward_model.py:1357 — diluted_shares = shares*(1+share_growth)**n).
# Positive share_growth (dilution) is captured symmetrically.
#
# Default OFF → implied_price is byte-identical to the sealed kernel, so the R1
# forward-ledger af⊕logit seat (which ranks cross-sectionally, where a
# level bias cancels) is untouched. Enable on the per-symbol / absolute-level
# read paths where the inflated bar is the problem.
XE_INVERSION_BUYBACK_ENABLED = os.getenv(
    "XE_INVERSION_BUYBACK_ENABLED", "0").lower() in ("1", "true", "yes")
# Years of trailing share-count drift to apply. Defaults to the explicit
# projection window (mirrors production's n_years terminal-share bridge).
_SHARE_DRIFT_HORIZON = float(os.getenv("XE_INVERSION_BUYBACK_HORIZON", str(_N_EXPLICIT)))

# --- Exit-multiple terminal value (fix #2: the margin/multiple channel) -------
# The base kernel's terminal value is PURE Gordon growth at g_term (~2.5% capped
# at wacc-1%), which structurally UNDERSTATES the terminal value of a
# quality/durability-premium name — pure Gordon at 2.5% implies only ~13x
# terminal EBITDA, so the market's richer terminal multiple had nowhere to go
# but g0. This mirrors the production forward_model, whose terminal value BLENDS
# Gordon growth with a sector/ROIC/growth-tiered EV/EBITDA exit multiple
# (forward_model.py:1359-1433). An exit multiple is a real market-priced
# quantity, not an arbitrary regularizer knob, so the premium attributes to a
# durable multiple instead of implausible revenue growth.
#
# Independent + composable with the buyback flag; default OFF → the terminal
# leg (hence implied_price) is byte-identical to the sealed kernel.
XE_INVERSION_EXIT_MULTIPLE_ENABLED = os.getenv(
    "XE_INVERSION_EXIT_MULTIPLE_ENABLED", "0").lower() in ("1", "true", "yes")
# Gordon-leg weight for the terminal blend (exit-multiple leg = 1 − this).
# Fixed per-symbol at ctx-build time (from cohort growth, not the solved g0) so
# implied_price has no growth-threshold kink that would break Newton convergence.
_TV_GORDON_WEIGHT_HIGH_GROWTH = float(os.getenv("XE_INVERSION_TV_GORDON_W_HG", "0.3"))
_TV_GORDON_WEIGHT_MATURE = float(os.getenv("XE_INVERSION_TV_GORDON_W_MATURE", "0.5"))

# --- Quality / duration exit-multiple premium (fix #2b: the terminal-multiple ---
# MAGNITUDE lever, for the staple residual fix #3's discount-rate channel can't
# close). The prod validation showed KO/PG-type defensive names still print a 19%+
# implied CAGR after the buyback + exit-multiple + WACC channels, because the
# SECTOR-DEFAULT exit multiple (Consumer Staples 13x) sits well BELOW the ~18-20x
# EV/EBITDA these durable, bond-like franchises actually and persistently trade at.
# When the terminal multiple is too low, the solver makes up the missing terminal
# value with implausible revenue growth. So (gated) we lift the exit multiple by a
# bounded quality/duration premium — but ONLY for defensive/bond-proxy sectors,
# where the sector default is demonstrably below the durable trading multiple.
# Growth sectors (Technology 18x etc.) already carry a generous base, so they are
# deliberately EXCLUDED to avoid over-deflating mature-tech names (CSCO/TXN), whose
# residual is an FCF-conversion issue, not a terminal-multiple one. Composes on top
# of fix #2 (requires the exit-multiple channel on). Default OFF → premium 1.0 →
# byte-identical.
# The (growth, margin) frontier, computed from the SAME solve as the point so
# the two cannot disagree. Measured 2026-08-28 across ru:v2 under the
# production kernel: 77 of 122 names produce one, median CAGR span 17.1pp,
# 97% above 5pp and none below 2pp. UPS publishes a point of 4.3% out of a
# -7.1%..28.2% range — the tie-break between growth and margin is decided by
# which prior happens to be tighter, and publishing one side of it as a fact
# is a misrepresentation rather than a simplification.
XE_IMPLIED_FRONTIER_ENABLED = os.getenv(
    "XE_IMPLIED_FRONTIER_ENABLED", "1").lower() in ("1", "true", "yes")

XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED = os.getenv(
    "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED", "0").lower() in ("1", "true", "yes")

# --- Fix D: terminal-margin headroom -----------------------------------------
# The last structural place a valuation premium cannot go.
#
# `mstar` (terminal margin) is priored on the CURRENT margin with sd 0.05-0.06, so
# a company credibly expected to expand margins has no channel to express it and
# the premium is forced into revenue `g0`. Since sectors differ systematically in
# margin trajectory, that misattribution is sector-shaped — which is what
# criterion (b) measures.
#
# WHY THIS WIDENS THE PRIOR RATHER THAN SHIFTING IT. Shifting `mstar_mu` would
# assert "this company will expand margins by X pp" — a forecast this kernel has
# no business making. The defect is an over-TIGHT prior, so the fix is to loosen
# it where tightness is unwarranted and let the price decide. Widening is the
# weaker claim and it is symmetric: it lets the solver move margin down as easily
# as up.
#
# WHAT THE THREE FAILED CHANNELS TAUGHT, encoded as constraints:
#   #2b was gated to {Consumer Staples, Consumer Defensive, Utilities} -> this is
#       NOT sector-gated.
#   #3  had a beta leg that is zero for any beta >= 1 -> this has NO beta leg and
#       does not exclude growth or high-vol names.
#   C   was not gated, but RAISED the bar most where it was already highest.
#       Raising terminal margin lowers required growth, so this moves the bar DOWN,
#       and it moves it most where the evidence is strongest — the growth and
#       quality names carrying the top of the dispersion.
#
# Both legs must fire: a DEMONSTRATED margin trend (latest vs average, not a
# forecast) AND revenue growth. Neither alone widens anything.
XE_INVERSION_MARGIN_HEADROOM_ENABLED = os.getenv(
    "XE_INVERSION_MARGIN_HEADROOM_ENABLED", "0").lower() in ("1", "true", "yes")
# 2pp of demonstrated expansion counts as one unit of headroom.
_MHEAD_TREND_REF = float(os.getenv("XE_INVERSION_MHEAD_TREND_REF", "0.02"))
# Growth weight saturates at 10% trailing revenue CAGR.
_MHEAD_GROWTH_REF = float(os.getenv("XE_INVERSION_MHEAD_GROWTH_REF", "0.10"))
_MHEAD_MIN_GROWTH = float(os.getenv("XE_INVERSION_MHEAD_MIN_GROWTH", "0.03"))
# A widened prior must not become NO prior.
_MHEAD_MAX_MULT = float(os.getenv("XE_INVERSION_MHEAD_MAX_MULT", "2.5"))


def margin_expansion_headroom(historical: dict) -> float:
    """Multiplier on the terminal-margin prior SD. 1.0 = unchanged.

    Returns > 1.0 only when a company has BOTH demonstrated margin expansion
    (latest EBITDA margin above its own multi-year average) AND revenue growth
    above `_MHEAD_MIN_GROWTH`. Deliberately sector-blind and beta-blind.

    Never raises; missing inputs return 1.0, so absence of evidence leaves the
    prior exactly as it was.
    """
    try:
        lat = historical.get("ebitda_margin_latest")
        avg = historical.get("ebitda_margin_avg")
        g = historical.get("rev_cagr_5y")
        if lat is None or avg is None or g is None:
            return 1.0
        trend = float(lat) - float(avg)
        growth = float(g)
        if trend <= 0.0 or growth <= _MHEAD_MIN_GROWTH:
            return 1.0
        headroom = trend / _MHEAD_TREND_REF
        growth_w = min(1.0, growth / _MHEAD_GROWTH_REF)
        return 1.0 + min(_MHEAD_MAX_MULT - 1.0, headroom * growth_w)
    except (TypeError, ValueError):
        return 1.0

_QEXIT_MAX_PREMIUM = float(os.getenv("XE_INVERSION_QEXIT_MAX_PREMIUM", "0.45"))
_QEXIT_BASE_PREMIUM = float(os.getenv("XE_INVERSION_QEXIT_BASE_PREMIUM", "0.25"))
_QEXIT_HIGH_ROIC_BONUS = float(os.getenv("XE_INVERSION_QEXIT_HIGH_ROIC_BONUS", "0.15"))
# Durable-demand / bond-proxy sectors whose sector-default exit multiple sits
# below their persistent trading multiple (match forward_model sector strings).
_QEXIT_DEFENSIVE_SECTORS = {
    "Consumer Staples", "Consumer Defensive", "Utilities",
}

# --- Quality / bond-proxy discount-rate compression (fix #3: the WACC/ERP -----
# channel, for the mature-low-growth-PREMIUM residual the buyback + exit-multiple
# channels leave behind — KO/CSCO-type names still print a 20%+ implied CAGR).
# Those names carry a valuation premium priced as a LOW required return (they are
# defensive, bond-like cash streams), not high growth. CAPM already lowers WACC
# via a low beta, but the empirical security-market-line is TOO FLAT — low-beta
# names earn lower forward returns than CAPM predicts (Frazzini-Pedersen "Betting
# Against Beta"; the low-vol anomaly), i.e. the market applies an EVEN LOWER
# discount rate than single-factor CAPM. With WACC held fixed at the CAPM value,
# that extra premium has nowhere to go but g0 → inflated implied growth.
#
# So (gated) we apply a BOUNDED, deterministic discount-rate compression BEFORE
# the growth solve, scaled by defensiveness (low beta + defensive sector) and
# gated to genuinely mature/quality names — never a free WACC solve (that would
# make the inversion under-determined: infinitely many (g, wacc) price one spot).
# The gate keys off beta ≥ 1 and trailing growth, so GROWTH and CYCLICAL names
# (AMZN, NVDA, semis) get ZERO compression and are untouched. Default OFF →
# wacc is unchanged → implied_price byte-identical to the sealed kernel.
XE_INVERSION_QUALITY_WACC_ENABLED = os.getenv(
    "XE_INVERSION_QUALITY_WACC_ENABLED", "0").lower() in ("1", "true", "yes")
# bps of compression per 1.0 of (1 − beta); beta 0.6 → 0.4·scale.
_QWACC_BETA_SCALE = float(os.getenv("XE_INVERSION_QWACC_BETA_SCALE", "0.02"))
# flat extra compression for a canonically defensive/bond-proxy sector.
_QWACC_SECTOR_BONUS = float(os.getenv("XE_INVERSION_QWACC_SECTOR_BONUS", "0.005"))
# hard cap on total compression, and an absolute WACC floor (keeps a healthy
# wacc − g_term spread so the Gordon terminal stays well-defined).
_QWACC_MAX_BPS = float(os.getenv("XE_INVERSION_QWACC_MAX_BPS", "0.015"))
_QWACC_WACC_FLOOR = float(os.getenv("XE_INVERSION_QWACC_FLOOR", "0.06"))
# Canonically defensive / bond-proxy sectors (match forward_model sector strings).
_DEFENSIVE_SECTORS = {
    "Consumer Staples", "Consumer Defensive", "Utilities",
}

# --- Phase 0 fix A: margin_start must be the CURRENT margin ------------------
# `margin_now` reads `ebitda_margin_avg`, a 5-FY RECENCY-WEIGHTED AVERAGE, and
# feeds it to `_Ctx(margin_start=...)` — the year-0 margin a projection ramps
# FROM. A trailing average is not a starting point. forward_model already computes
# `ebitda_margin_latest` and its own comment says it exists "for scenario starting
# point"; the inversion simply reads the wrong key.
#
# MEASURED across ru:v2 (n=91): the average understates the current margin for
# 76.9% of names — median -2.70pp, p90 -19.58pp, >5pp for 42.9%. AVGO 37.6% vs
# 56.2%; NVDA 54.1% vs 76.1%. Starting a projection ~19pp below where the company
# actually is digs a hole that the solver then fills with revenue growth, which is
# a large part of the "over-attribution" this work set out to explain.
#
# BOTH USES MOVE TOGETHER, and that is load-bearing. `margin_now` also anchors the
# terminal prior (`mstar_mu = margin_now + cohort_delta`). Fixing only the start
# would have AVGO begin at 56.2% and ramp DOWN to ~37.6% — a large modelled margin
# collapse that would demand MORE growth, not less, making the defect worse. The
# cohort prior is a CHANGE in margin, so it belongs on top of where the company
# actually is.
#
# Default OFF → byte-identical to the sealed kernel. Gate it on, measure against
# docs/forecasting/artifacts/xe_inversion_baseline_pre_phase0.json, then decide.
XE_INVERSION_MARGIN_START_LATEST = os.getenv(
    "XE_INVERSION_MARGIN_START_LATEST", "0").lower() in ("1", "true", "yes")


def _margin_now(historical: dict) -> float:
    """The margin a projection starts FROM.

    Returns the latest observed margin when the fix is enabled, else the legacy
    trailing average. Falls back through avg -> 0.15 so a missing latest can never
    make this raise or return None.
    """
    latest = historical.get("ebitda_margin_latest")
    avg = historical.get("ebitda_margin_avg")
    if XE_INVERSION_MARGIN_START_LATEST and latest is not None:
        try:
            v = float(latest)
            # A single loss-making or blowout year should not become the whole
            # projection's starting point; fall back rather than propagate an
            # obviously unusable value.
            if -0.50 < v < 0.90:
                return v
        except (TypeError, ValueError):
            pass
    if avg is not None:
        return float(avg)
    return float(latest) if latest is not None else 0.15


# --- Phase 0 fix C: GROWTH MUST COST CAPITAL ---------------------------------
# `implied_price` computes
#     fcf = ebitda*(1-tax) - rev*capex - rev*nwc
# where `capex` and `nwc` are FIXED RATIOS OF REVENUE, decoupled from the growth
# path g_t. Faster growth therefore raises revenue, EBITDA and FCF while costing
# no incremental capital — growth is very nearly FREE in the objective. A solver
# offered free growth will buy it, however well calibrated the priors are, which
# is why neither input repair (fixes A and B, each ~0.6pp at the median) touched
# the tail.
#
# This is an ACCOUNTING IDENTITY, not a fitted regularity: to grow revenue you
# must add capital, and the conversion is sales-to-capital. It therefore cannot
# encode a view the way a tuned prior can — the distinction that matters after a
# fitted constant went ~78pp wrong here.
#
# ANTI-DOUBLE-COUNT, which is the whole difficulty. The existing `rev*capex` term
# uses the HISTORICAL capex ratio, and for a company that grew, that ratio already
# contains growth capex. Simply adding a growth term on top would charge it twice
# and crush every growing name — a "fix" that overshoots is indistinguishable from
# a bias. So when this is enabled the reinvestment is DECOMPOSED rather than added
# to:
#     maintenance  = rev_t * (D&A % of revenue)      <- replaces the blended ratio
#     growth capital = max(0, rev_t - rev_(t-1)) / sales_to_capital
# D&A is the standard maintenance-capex proxy and growth capital is the increment,
# so the two are disjoint by construction. Falls back to the legacy blended ratio
# whenever D&A or invested capital is missing — never a partial application that
# charges growth without crediting maintenance.
#
# Default OFF -> byte-identical to the sealed kernel.
XE_INVERSION_GROWTH_REINVESTMENT = os.getenv(
    "XE_INVERSION_GROWTH_REINVESTMENT", "0").lower() in ("1", "true", "yes")
# Sales-to-capital sanity band. Outside it the invested-capital figure is not
# usable (negative equity, financials, data gaps) and the legacy path is kept.
_S2C_LO, _S2C_HI = 0.2, 12.0
# Reinvestment ceiling as a fraction of NOPAT. Section 2.4 of the design program
# mandated a cap "so the identity cannot make growth impossible"; omitting it made
# the price function non-monotone and negative, and cost 31.3% of panel
# invertibility. A firm cannot reinvest more than it earns indefinitely.
_REINVEST_MAX_FRAC = float(os.getenv("XE_INVERSION_REINVEST_MAX_FRAC", "0.80"))


# Driver bounds (g0, fade λ, steady-state margin m*, margin-ramp horizon T).
# `mstar` here is the GLOBAL FALLBACK only — see `terminal_margin_band`.
_BOUNDS = {
    "g0": (-0.15, 0.60),
    "lam": (0.02, 1.20),
    "mstar": (0.02, 0.60),
    "T": (1.0, float(_N_EXPLICIT)),
}
_DRIVER_ORDER = ("g0", "lam", "mstar", "T")

# --- The terminal-margin band, expressed in the units the rest of this engine
# --- reasons in ---------------------------------------------------------------
#
# `mstar` was bounded by a GLOBAL (0.02, 0.60) while the growth leg was scored
# against a per-company reference class (`rev_cagr` cohort priors). 60% is
# absurd for a retailer and unremarkable for a semiconductor company, so the
# bound asserted nothing about either — and the asymmetry was not cosmetic:
#
#   * NVDA solves to a 56.2% terminal margin, so every upward offset in the
#     frontier grid clipped the 60% ceiling. Two grid points survived against a
#     minimum of three, `implied_frontier` returned None, and the symbol was
#     served with a percentile and a required path but no frontier, no
#     scenarios and no falsifiers — for exactly the name where "can margin go
#     higher" is the live question.
#   * bear/base/bull carried identical falsifiers, because the three positions
#     differ by MARGIN and nothing tested the margin leg.
#
# The reference class was already there and already read by `feasibility.assess`:
# `margin_delta` at the 5y horizon, 1,641 cohorts, n up to 2,424. The band is
# its p5..p95 range laid on top of where the company actually is today, so a
# terminal margin is in-band exactly when the change it implies is something a
# business of this kind has been observed to do.
#
# ANCHORED, not sector-gated. The cohort for these names resolves at the `size`
# level more often than at sector×size, so the semis-vs-retailer distinction is
# carried by `margin_now + delta` — the CHANGE is the cohort statement, the
# LEVEL is the company's own — not by the cohort key. That is the same
# construction `_driver_priors` already uses for `mstar_mu`.
XE_MSTAR_COHORT_BAND_ENABLED = os.getenv(
    "XE_MSTAR_COHORT_BAND_ENABLED", "1").lower() in ("1", "true", "yes")
_MSTAR_BAND_P_LO = float(os.getenv("XE_MSTAR_BAND_P_LO", "0.05"))
_MSTAR_BAND_P_HI = float(os.getenv("XE_MSTAR_BAND_P_HI", "0.95"))
_MSTAR_BAND_HORIZON = 5
# Absolute guards the cohort cannot override. The floor keeps the kernel's own
# arithmetic valid (a terminal margin at or below zero inverts the sign of the
# price/growth relation the solve assumes is monotone); the ceiling is a
# nonsense guard, not an economic claim.
_MSTAR_ABS_LO = float(os.getenv("XE_MSTAR_ABS_LO", "0.02"))
_MSTAR_ABS_HI = float(os.getenv("XE_MSTAR_ABS_HI", "0.95"))
# A degenerate cohort must not collapse the band onto the point solution: that
# would reproduce the "a point with extra words" failure `_MIN_POINTS` exists to
# refuse, one layer further down where nothing is watching.
_MSTAR_MIN_SPAN = float(os.getenv("XE_MSTAR_MIN_SPAN", "0.10"))


def terminal_margin_band(margin_now: float | None, cohort: dict | None,
                         conn=None) -> dict:
    """The terminal margins reachable for THIS company's reference class.

    `{lo, hi, basis, delta_lo, delta_hi, p_lo, p_hi, quantiles, cohort_level, n}`.
    `basis` is `"cohort"` or `"global"`; a caller that cares whether the band is
    a measurement or a fallback reads that field rather than inferring it from
    the numbers. Never raises — anything missing returns the global band, which
    is what every caller got before this existed.
    """
    glob = {"lo": _BOUNDS["mstar"][0], "hi": _BOUNDS["mstar"][1],
            "basis": "global", "delta_lo": None, "delta_hi": None,
            "p_lo": None, "p_hi": None, "quantiles": None,
            "cohort_level": None, "n": None, "margin_now": margin_now}
    if not XE_MSTAR_COHORT_BAND_ENABLED or margin_now is None:
        return glob
    try:
        m = float(margin_now)
        if not (_MSTAR_ABS_LO <= m <= _MSTAR_ABS_HI):
            return glob
        prior = bre.get_prior(cohort, "margin_delta", _MSTAR_BAND_HORIZON, conn=conn)
        if not prior:
            return glob
        q = prior.get("quantiles")
        d_lo = bre.value_at_percentile(_MSTAR_BAND_P_LO, q)
        d_hi = bre.value_at_percentile(_MSTAR_BAND_P_HI, q)
        if d_lo is None or d_hi is None or not (d_hi > d_lo):
            return glob
        # The band must CONTAIN today's margin. A cohort whose whole forward
        # distribution sits on one side of zero would otherwise hand the solver
        # a box that excludes the company's actual starting point, and the
        # first thing the solve does is clamp the prior mean into it.
        lo = max(_MSTAR_ABS_LO, min(m + float(d_lo), m))
        hi = min(_MSTAR_ABS_HI, max(m + float(d_hi), m))
        if hi - lo < _MSTAR_MIN_SPAN:
            half = _MSTAR_MIN_SPAN / 2.0
            lo = max(_MSTAR_ABS_LO, m - half)
            hi = min(_MSTAR_ABS_HI, m + half)
        if not (hi > lo):
            return glob
        return {"lo": lo, "hi": hi, "basis": "cohort",
                "delta_lo": float(d_lo), "delta_hi": float(d_hi),
                "p_lo": _MSTAR_BAND_P_LO, "p_hi": _MSTAR_BAND_P_HI,
                "quantiles": q, "cohort_level": prior.get("cohort_level"),
                "n": prior.get("n"), "margin_now": m}
    except Exception as e:
        log.debug("terminal_margin_band failed: %s", e)
        return glob


def driver_bounds(band: dict | None = None) -> dict:
    """`_BOUNDS` with `mstar` replaced by `band`. None → the global bounds."""
    if not band or band.get("lo") is None or band.get("hi") is None:
        return dict(_BOUNDS)
    b = dict(_BOUNDS)
    b["mstar"] = (float(band["lo"]), float(band["hi"]))
    return b

# One notch = 0.25σ. Mirrors forecast_aggregator._NOTCH_SIGMA — the seats and
# the inversion have to denominate a judgement in the same unit or a notch means
# two different things depending on which surface consumed it.
_NOTCH_SIGMA = 0.25


# ---------------------------------------------------------------------------
# Forward projection (pure) — mirrors the _reverse_dcf / _project_scenario
# conventions: mid-year discounting, net-debt bridge, terminal Gordon growth
# capped at WACC-100bps.
# ---------------------------------------------------------------------------

class _Ctx:
    """Frozen per-symbol projection context (everything except the 4 drivers)."""
    __slots__ = ("s2c", "maint_pct", "rev0", "margin_start", "capex", "nwc", "tax", "net_debt",
                 "shares", "wacc", "g_term", "midyear", "share_growth",
                 "exit_multiple", "tv_gordon_weight")

    def __init__(self, *, s2c=None, maint_pct=None, rev0, margin_start, capex, nwc, tax, net_debt,
                 shares, wacc, g_term, midyear, share_growth=0.0,
                 exit_multiple=None, tv_gordon_weight=1.0):
        self.rev0 = rev0
        self.s2c = s2c              # revenue / invested capital; None -> legacy path
        self.maint_pct = maint_pct  # D&A as a share of revenue (maintenance proxy)
        self.margin_start = margin_start
        self.capex = capex
        self.nwc = nwc
        self.tax = tax
        self.net_debt = net_debt
        self.shares = shares
        self.wacc = wacc
        self.g_term = g_term
        self.midyear = midyear
        # Annual net share-count drift (negative = buyback, positive = dilution).
        # 0.0 → fixed share count → byte-identical to the pre-fix kernel.
        self.share_growth = share_growth
        # Terminal EV/EBITDA exit multiple. None → pure Gordon terminal (the
        # sealed kernel); a float blends Gordon (weight tv_gordon_weight) with
        # the exit-multiple leg.
        self.exit_multiple = exit_multiple
        self.tv_gordon_weight = tv_gordon_weight


def _disc_exp(t: int, midyear: bool) -> float:
    return (t - 0.5) if midyear else t


def implied_price(drivers: dict[str, float], ctx: _Ctx) -> float:
    """Implied per-share price for a driver vector. Growth fades exponentially
    from g0 toward the terminal growth at rate λ; EBITDA margin glides linearly
    from the current margin to m* over T years then holds."""
    return _project(drivers, ctx, collect=False)[0]


def required_path(drivers: dict[str, float], ctx: _Ctx) -> list[dict]:
    """The year-by-year revenue and margin the driver vector requires.

    The path is the whole point of the inversion and the kernel already walks it
    -- it was computed and thrown away, leaving the briefing able to say "the
    price implies 15.2% growth" but not "revenue has to reach $520bn at a 31.4%
    margin by FY30", and leaving no way to ask how far a printed quarter has
    moved the remaining requirement.

    Shares `_project` with `implied_price` rather than re-walking the recurrence,
    so the published path cannot drift from the priced one.
    """
    return _project(drivers, ctx, collect=True)[1]


def _project(drivers: dict[str, float], ctx: _Ctx, *,
             collect: bool = False) -> tuple[float, list[dict]]:
    """Shared projection. Returns (price, path). `collect=False` allocates no
    list -- this is the Newton solve's inner loop and runs thousands of times
    per symbol."""
    g0 = drivers["g0"]
    lam = max(1e-4, drivers["lam"])
    mstar = drivers["mstar"]
    T = max(1.0, drivers["T"])
    rev = ctx.rev0
    pv = 0.0
    last_fcf = 0.0
    rows: list[dict] = []
    for t in range(1, _N_EXPLICIT + 1):
        g_t = ctx.g_term + (g0 - ctx.g_term) * math.exp(-lam * (t - 1))
        rev_prev = rev
        rev = rev * (1.0 + g_t)
        margin = ctx.margin_start + (mstar - ctx.margin_start) * min(1.0, t / T)
        ebitda = rev * margin
        # Reinvestment. Legacy: a fixed share of revenue, so growth is free.
        # With the identity on: maintenance (D&A proxy) + growth capital
        # (delta-revenue / sales-to-capital), which are disjoint, so growth is
        # charged exactly once.
        nopat_proxy = ebitda * (1.0 - ctx.tax)
        if (XE_INVERSION_GROWTH_REINVESTMENT and ctx.s2c and ctx.maint_pct is not None
                and _S2C_LO <= ctx.s2c <= _S2C_HI):
            reinvest = rev * ctx.maint_pct + max(0.0, rev - rev_prev) / ctx.s2c
            # CAP, mandated by economic-constraints-program-v1 section 2.4 ("so the
            # identity cannot make growth impossible") and NOT implemented in the
            # first version. Without it `implied_price` becomes HUMP-SHAPED in g0 and
            # goes negative: measured, ADI's maximum reachable price at ANY growth
            # rate was ~56 against a spot of 162, so the solve was genuinely
            # ill-posed and 238 of 736 panel cells stopped inverting (-31.3%).
            # A firm cannot reinvest more than it earns indefinitely; beyond this it
            # is raising capital, which the equity-value kernel does not model.
            reinvest = min(reinvest, max(0.0, nopat_proxy) * _REINVEST_MAX_FRAC)
        else:
            reinvest = rev * ctx.capex
        fcf = nopat_proxy - reinvest - rev * ctx.nwc
        pv += fcf / ((1.0 + ctx.wacc) ** _disc_exp(t, ctx.midyear))
        last_fcf = fcf
        if collect:
            rows.append({
                "year": t,
                "revenue": rev,
                "revenue_growth": g_t,
                "ebitda_margin": margin,
                "ebitda": ebitda,
                "reinvestment": reinvest,
                "fcf": fcf,
            })
    tg = min(ctx.g_term, ctx.wacc - 0.01)
    # TERMINAL FCF must carry the TERMINAL growth charge, not year 5's.
    #
    # The first version capitalised `last_fcf` at ~11-13x while that cash flow still
    # bore the year-5 GROWTH capital charge — capitalising a transitional burden
    # into perpetuity. Measured as ~70% of the price gap that made ADI uninvertible.
    # In perpetuity the firm grows at g_term, so it reinvests to fund g_term:
    # Damodaran's reinvestment rate = g / ROIC, expressed here through the same
    # sales-to-capital conversion the explicit period uses.
    if (XE_INVERSION_GROWTH_REINVESTMENT and ctx.s2c and ctx.maint_pct is not None
            and _S2C_LO <= ctx.s2c <= _S2C_HI):
        _nopat_n = rev * margin * (1.0 - ctx.tax)
        _term_reinvest = rev * ctx.maint_pct + (rev * max(0.0, tg)) / ctx.s2c
        _term_reinvest = min(_term_reinvest, max(0.0, _nopat_n) * _REINVEST_MAX_FRAC)
        terminal_fcf = _nopat_n - _term_reinvest - rev * ctx.nwc
    else:
        terminal_fcf = last_fcf
    tv_gordon = terminal_fcf * (1.0 + tg) / (ctx.wacc - tg)
    if ctx.exit_multiple is not None:
        # Blend Gordon growth with a terminal EV/EBITDA exit multiple, mirroring
        # the production forward_model. `rev` and `margin` hold their year-N
        # values after the loop; ebitda_N = rev_N · margin_N (the same operating
        # base the FCF used), consistent with forward_model.ebitda_yearN.
        ebitda_n = rev * margin
        tv_exit = ebitda_n * ctx.exit_multiple
        w = ctx.tv_gordon_weight
        tv = w * tv_gordon + (1.0 - w) * tv_exit
    else:
        tv = tv_gordon
    pv += tv / ((1.0 + ctx.wacc) ** _disc_exp(_N_EXPLICIT, ctx.midyear))
    equity = pv - ctx.net_debt
    # Per-share bridge. When share_growth != 0 the float drifts over the horizon
    # (buyback → shrinks → per-share accretion; dilution → grows), mirroring the
    # production forward_model terminal-share bridge. share_growth == 0.0 leaves
    # eff_shares == ctx.shares, so the pre-fix per-share value is unchanged.
    eff_shares = ctx.shares
    if ctx.share_growth:
        eff_shares = ctx.shares * ((1.0 + ctx.share_growth) ** _SHARE_DRIFT_HORIZON)
    price = equity / eff_shares if eff_shares > 0 else 0.0
    return price, rows


def _implied_5y_cagr(drivers: dict[str, float], ctx: _Ctx) -> float:
    """The revenue CAGR implied by the solved growth path over 5 years."""
    g0 = drivers["g0"]
    lam = max(1e-4, drivers["lam"])
    rev = ctx.rev0
    for t in range(1, 6):
        g_t = ctx.g_term + (g0 - ctx.g_term) * math.exp(-lam * (t - 1))
        rev *= (1.0 + g_t)
    return (rev / ctx.rev0) ** (1.0 / 5.0) - 1.0 if ctx.rev0 > 0 else 0.0


def kernel_config(sector: str | None = None, *, apply_fix: bool = True) -> dict:
    """The live kernel configuration, as a plain dict."""
    return {
        "apply_fix": apply_fix,
        "channels": {
            "buyback": XE_INVERSION_BUYBACK_ENABLED,
            "exit_multiple": XE_INVERSION_EXIT_MULTIPLE_ENABLED,
            "quality_exit_premium": XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED,
            "margin_headroom": XE_INVERSION_MARGIN_HEADROOM_ENABLED,
        },
        # The terminal-margin band POLICY (the per-symbol band itself is on the
        # result, not here — this dict is per-sector). Digested, because turning
        # it on moves the solve for every name: a kernel_id that did not record
        # it would let a cohort-banded row and a globally-banded row claim the
        # same kernel, which is the one thing kernel_id exists to make
        # impossible.
        "mstar_band": {
            "cohort_relative": XE_MSTAR_COHORT_BAND_ENABLED,
            "p_lo": _MSTAR_BAND_P_LO,
            "p_hi": _MSTAR_BAND_P_HI,
        },
        "exit_mult_scale_global": os.getenv("XE_FV_EXIT_MULT_SCALE", "1.0"),
        "exit_mult_scale_sector": _exit_scale_for(sector),
        # The DCF v2 family. These were NOT in the digest, so two runs could
        # share a kernel_id and price differently -- which is the one thing
        # kernel_id exists to make impossible. Measured: with
        # DCF_AFTER_TAX_WACC_ENABLED off, AVGO's WACC is a flat 0.1158; on, it
        # is 0.11364510753203218, and every driver downstream of it moves.
        "dcf_v2": {k: os.getenv(k, "0") for k in (
            "DCF_AFTER_TAX_WACC_ENABLED",
            "DCF_GROWTH_PATH_V2_ENABLED",
            "DCF_MIDYEAR_DISCOUNTING_ENABLED",
            "DCF_NORMALIZED_TERMINAL_MARGIN_ENABLED",
            "DCF_REINVESTMENT_ROIC_ENABLED",
            "DCF_REINVESTMENT_ROIC_SCALE_ENABLED",
            "DCF_SECTOR_EXIT_MULTIPLE_ENABLED",
        )},
    }


def kernel_id(sector: str | None = None, *, apply_fix: bool = True) -> str:
    """A short stable digest of the kernel that priced a row.

    Measured, the implied 5y CAGR for MSFT is 31.2% with every channel off and
    19.3% under the production configuration -- roughly 70x the sensitivity to
    price. A stored result without the kernel that produced it is therefore not
    interpretable, and two runs can both report `apply_fix=True` and price
    completely differently. Any persisted expectations artifact carries this.
    """
    import hashlib
    import json as _json
    blob = _json.dumps(kernel_config(sector, apply_fix=apply_fix), sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _clampd(name: str, v: float, bounds: dict | None = None) -> float:
    """Clamp driver `name` into its box. `bounds` defaults to the global
    `_BOUNDS` so every caller that does not opt in is byte-identical — the
    sealed-kernel callers in `evals.assumption_formation` among them."""
    lo, hi = (bounds or _BOUNDS)[name]
    return max(lo, min(hi, v))


def exit_multiple_ctx_params(historical: dict, sector: str | None) -> tuple[float | None, float]:
    """(exit_multiple, tv_gordon_weight) for the terminal blend, or (None, 1.0)
    when the exit-multiple channel is disabled → pure-Gordon (sealed) terminal.

    Reuses the production forward_model sector/ROIC/growth-tiered EV/EBITDA
    multiple. High-growth vs mature is decided from the COHORT/historical growth
    (not the solved g0) so the multiple + blend weight are frozen per symbol and
    implied_price stays kink-free for the Newton solve."""
    if not XE_INVERSION_EXIT_MULTIPLE_ENABLED:
        return None, 1.0
    try:
        from ..forward_model import _sector_exit_multiple
    except Exception:
        return None, 1.0
    roic = historical.get("hist_roic")
    is_high_growth = (historical.get("rev_cagr_5y") or 0.0) > 0.15
    exit_mult = _sector_exit_multiple(sector, roic, is_high_growth)
    exit_mult *= quality_exit_premium(historical, sector, roic, is_high_growth)
    w = _TV_GORDON_WEIGHT_HIGH_GROWTH if is_high_growth else _TV_GORDON_WEIGHT_MATURE
    return exit_mult, w


def quality_exit_premium(historical: dict, sector: str | None, roic: float | None,
                         is_high_growth: bool) -> float:
    """Multiplier (≥ 1.0) on the terminal exit multiple for durable, defensive,
    low-growth franchises (fix #2b), or 1.0 when disabled / not applicable.

    Targets the staple residual: a Consumer-Staples name's sector-default 13x
    EV/EBITDA sits below the ~18-20x it persistently trades at, so the solver
    inflates growth to reach the price. Lifts the terminal toward that durable
    multiple. GATED to mature (trailing growth < 12%), quality (ROIC > 0.12),
    DEFENSIVE-sector names only — growth / cyclical / already-generous-multiple
    (tech) names get 1.0, so AMZN/NVDA and mature-tech (CSCO/TXN) are untouched.
    Bounded by _QEXIT_MAX_PREMIUM. Requires the exit-multiple channel to be on
    (it modifies that channel's multiple)."""
    if not XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED or is_high_growth:
        return 1.0
    g = historical.get("rev_cagr_5y")
    if g is None or g >= 0.12 or roic is None or roic <= 0.12:
        return 1.0
    if (sector or "").strip() not in _QEXIT_DEFENSIVE_SECTORS:
        return 1.0
    prem = _QEXIT_BASE_PREMIUM
    if roic > 0.25:
        prem += _QEXIT_HIGH_ROIC_BONUS
    return 1.0 + min(prem, _QEXIT_MAX_PREMIUM)


def quality_wacc_compression(beta: float | None, sector: str | None,
                             historical: dict) -> float:
    """Bond-proxy / low-vol discount-rate compression (decimal, e.g. 0.013 =
    130bps), or 0.0 when the channel is disabled or the name doesn't qualify.

    Rationale (fix #3): a mature, defensive, low-beta name trades at a premium
    priced as a LOW required return, not high growth. CAPM's security-market-line
    is empirically too flat (Frazzini-Pedersen betting-against-beta), so the
    market applies an even lower discount rate than single-factor CAPM — a
    premium that, with WACC held fixed, the solver is forced to dump into g0.

    Compression = beta leg [(1−β)⁺ · scale] + a flat defensive-sector bonus,
    capped at _QWACC_MAX_BPS. GATED to genuinely mature/quality names (trailing
    growth < 10% AND positive ROIC) so a low-beta junk name earns nothing; and
    the (1−β)⁺ beta leg is 0 for any β ≥ 1, so GROWTH / CYCLICAL names (AMZN,
    NVDA, semis) get zero compression and are preserved. Never RAISES wacc — it
    is a one-sided premium, applied to the discount rate before the growth solve
    (never a free wacc solve, which would make the inversion under-determined)."""
    if not XE_INVERSION_QUALITY_WACC_ENABLED:
        return 0.0
    g = historical.get("rev_cagr_5y")
    roic = historical.get("hist_roic")
    # maturity/quality gate — the bond-proxy premium only applies to durable,
    # slow-growing, positively-earning names.
    if g is None or g >= 0.10 or roic is None or roic <= 0.10:
        return 0.0
    b = beta if beta is not None else 1.0
    beta_comp = max(0.0, 1.0 - b) * _QWACC_BETA_SCALE
    sect = (sector or "").strip()
    sector_comp = _QWACC_SECTOR_BONUS if sect in _DEFENSIVE_SECTORS else 0.0
    return min(beta_comp + sector_comp, _QWACC_MAX_BPS)


# ---------------------------------------------------------------------------
# Solvers
# ---------------------------------------------------------------------------

def _bisect_g0(ctx: _Ctx, spot: float, base: dict[str, float]) -> tuple[dict, float]:
    """Robust fallback: bisect year-1 growth (holding λ, m*, T at prior) so the
    price matches spot. Always returns SOME implied vector."""
    lo, hi = _BOUNDS["g0"]
    d = dict(base)

    def price_at(g0: float) -> float:
        d["g0"] = g0
        return implied_price(d, ctx)

    p_lo, p_hi = price_at(lo), price_at(hi)
    # price is increasing in g0; clamp to the reachable range
    if spot <= p_lo:
        d["g0"] = lo
        return d, price_at(lo)
    if spot >= p_hi:
        d["g0"] = hi
        return d, price_at(hi)
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if price_at(mid) < spot:
            lo = mid
        else:
            hi = mid
        if abs(hi - lo) < 1e-5:
            break
    d["g0"] = (lo + hi) / 2.0
    return d, price_at(d["g0"])


def _solve_regularized(ctx: _Ctx, spot: float, mu: dict[str, float],
                       sigma: dict[str, float],
                       bounds: dict | None = None) -> tuple[dict, float, str]:
    """Newton-KKT solve of  min ½Σ((x−μ)/σ)²  s.t. implied_price(x)=spot.

    Closed-form KKT step per iteration (linear-constraint approximation, J by
    finite differences): x_i = μ_i + ν·σ_i²·J_i, with
    ν = (r − Σ J_i(μ_i − x_i)) / Σ σ_i² J_i². Distributes the price-matching
    deviation across drivers ∝ prior variance × sensitivity — Mahalanobis-
    closest to the prior. Falls back to g0-bisection if it doesn't converge."""
    x = {k: _clampd(k, mu[k], bounds) for k in _DRIVER_ORDER}
    c0 = implied_price(x, ctx)
    if spot > 0 and abs(c0 - spot) <= _PRICE_TOL * spot:
        return x, c0, "prior_reproduces_spot"

    for _ in range(_MAX_NEWTON_ITERS):
        c = implied_price(x, ctx)
        r = spot - c
        if spot > 0 and abs(r) <= _PRICE_TOL * spot:
            return x, c, "newton_kkt"
        # finite-difference gradient
        J: dict[str, float] = {}
        for k in _DRIVER_ORDER:
            step = max(1e-4, abs(x[k]) * 1e-3)
            xp = dict(x)
            xp[k] = x[k] + step
            J[k] = (implied_price(xp, ctx) - c) / step
        denom = sum((sigma[k] ** 2) * (J[k] ** 2) for k in _DRIVER_ORDER)
        if denom <= 1e-12:
            break
        # KKT target: the Mahalanobis-closest-to-μ point on the constraint
        # linearized around x. Correct closed form — but jumping the FULL way
        # to it each iteration re-anchors to μ and oscillates under the DCF
        # nonlinearity (the g0-bisection collapse in the high-growth regime).
        # Backtrack the step length α toward the target, keeping only a move
        # that reduces |price−spot|, so the multi-driver solve actually
        # converges instead of degrading to growth-only.
        num = r - sum(J[k] * (mu[k] - x[k]) for k in _DRIVER_ORDER)
        nu = num / denom
        target = {k: _clampd(k, mu[k] + nu * (sigma[k] ** 2) * J[k], bounds)
                  for k in _DRIVER_ORDER}
        cur_err = abs(r)
        stepped = None
        alpha = 1.0
        for _bt in range(8):
            trial = {k: _clampd(k, x[k] + alpha * (target[k] - x[k]), bounds)
                     for k in _DRIVER_ORDER}
            if abs(spot - implied_price(trial, ctx)) < cur_err:
                stepped = trial
                break
            alpha *= 0.5
        if stepped is None:
            break
        moved = sum(abs(stepped[k] - x[k]) for k in _DRIVER_ORDER)
        x = stepped
        if moved < 1e-7:
            break

    c = implied_price(x, ctx)
    if spot > 0 and abs(c - spot) <= _PRICE_TOL * spot:
        return x, c, "newton_kkt"
    # didn't converge — robust 1-D fallback on g0
    xb, cb = _bisect_g0(ctx, spot, {k: mu[k] for k in _DRIVER_ORDER})
    return xb, cb, "g0_bisection"


def _dual_implied_wacc(ctx: _Ctx, spot: float, base: dict[str, float],
                       g0_consensus: float) -> float | None:
    """Hold growth at consensus (g0_consensus) and bisect WACC to reproduce
    spot → the market-implied discount rate."""
    lo, hi = max(0.03, ctx.g_term + 0.005), 0.30
    d = dict(base)
    d["g0"] = _clampd("g0", g0_consensus)

    def price_at(w: float) -> float:
        c2 = _Ctx(rev0=ctx.rev0, margin_start=ctx.margin_start, capex=ctx.capex,
                  nwc=ctx.nwc, tax=ctx.tax, net_debt=ctx.net_debt,
                  shares=ctx.shares, wacc=w, g_term=min(ctx.g_term, w - 0.01),
                  midyear=ctx.midyear, share_growth=ctx.share_growth,
                  exit_multiple=ctx.exit_multiple,
                  tv_gordon_weight=ctx.tv_gordon_weight)
        return implied_price(d, c2)

    p_lo, p_hi = price_at(lo), price_at(hi)  # price decreasing in wacc
    if spot >= p_lo or spot <= p_hi:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if price_at(mid) > spot:
            lo = mid
        else:
            hi = mid
        if abs(hi - lo) < 1e-5:
            break
    return (lo + hi) / 2.0


# ---------------------------------------------------------------------------
# Priors from the base-rate cohort
# ---------------------------------------------------------------------------

def _driver_priors(historical: dict, cohort: dict | None, conn,
                   apply_fix: bool = False,
                   bounds: dict | None = None) -> tuple[dict, dict]:
    """Prior mean μ and SD σ for each driver from the base-rate cohort, with
    conservative historical / default fallbacks. Weakly-identified shape
    drivers (λ, T) get wide priors so the regularizer moves them first."""
    hist_g = historical.get("rev_cagr_5y")
    margin_now = _margin_now(historical)

    # g0 prior: 1y forward-CAGR cohort mean, else trailing growth.
    g_prior = bre.get_prior(cohort, "rev_cagr", 1, conn=conn)
    if g_prior and g_prior.get("mean") is not None:
        g0_mu = float(g_prior["mean"])
        g0_sd = float(g_prior.get("sd") or 0.06)
    else:
        g0_mu = float(hist_g) if hist_g is not None else 0.05
        g0_sd = 0.08
    g0_mu = _clampd("g0", g0_mu)

    # m* prior: current margin + expected 5y margin delta.
    md_prior = bre.get_prior(cohort, "margin_delta", 5, conn=conn)
    if md_prior and md_prior.get("mean") is not None:
        mstar_mu = float(margin_now) + float(md_prior["mean"])
        mstar_sd = float(md_prior.get("sd") or 0.05)
    else:
        mstar_mu = float(margin_now)
        mstar_sd = 0.06
    # Into the company's OWN band, not a global one. `mstar_mu` is
    # `margin_now + cohort mean delta` and the band is `margin_now + cohort
    # p5..p95`, so this clamp is a no-op wherever the cohort is well-behaved and
    # bites only where the mean sits outside its own tails.
    mstar_mu = _clampd("mstar", mstar_mu, bounds)

    # Fix D: loosen the terminal-margin prior where expansion is DEMONSTRATED, so
    # a premium can land in margin instead of being forced into g0. Default OFF →
    # multiplier is exactly 1.0 and this line is a no-op.
    # TWO-KEY, like every other channel: apply_fix AND the env flag. Gating on the
    # env flag alone would make this a one-key channel that a globally-set flag
    # could push into the sealed R1 seat, which is hazard 1 in the prereg.
    if apply_fix and XE_INVERSION_MARGIN_HEADROOM_ENABLED:
        mstar_sd = mstar_sd * margin_expansion_headroom(historical)

    mu = {"g0": g0_mu, "lam": 0.25, "mstar": mstar_mu, "T": 5.0}
    sigma = {"g0": max(0.02, g0_sd), "lam": 0.25, "mstar": max(0.02, mstar_sd), "T": 3.0}
    return mu, sigma


# ---------------------------------------------------------------------------
# Spot + sector helpers
# ---------------------------------------------------------------------------

def _fetch_spot(conn, symbol: str, region: str,
                anchor_date: str | None = None) -> float | None:
    """Latest close for `symbol`. When `anchor_date` is given (the PR-5.2 PIT
    path), returns the close ON OR BEFORE the anchor — so a point-in-time
    inversion inverts against the price the market showed AT the anchor, not
    today's (the load-bearing anti-leakage property of the anchored blind-PIT).
    Live callers pass anchor_date=None → current spot, byte-identical to before.
    The screener fallback is DISABLED in the anchor path (it has no PIT filter,
    so it would leak a post-anchor price)."""
    sym = symbol.upper()
    if anchor_date is not None:
        # PIT: price on/before the anchor only. No screener fallback (not PIT-safe).
        try:
            from .common import px_on_or_before
            return px_on_or_before(conn, sym, region, anchor_date)
        except Exception:
            return None
    try:
        row = conn.execute(text(
            "SELECT close FROM market_price_daily WHERE symbol = :s AND region = :r "
            "ORDER BY ts DESC LIMIT 1"
        ), {"s": sym, "r": region}).fetchone()
        if row and row[0] and float(row[0]) > 0:
            return float(row[0])
    except Exception:
        pass
    try:
        row = conn.execute(text(
            "SELECT price FROM screen_results WHERE symbol = :s AND price IS NOT NULL "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"s": sym}).fetchone()
        if row and row[0] and float(row[0]) > 0:
            return float(row[0])
    except Exception:
        pass
    return None


def _sector_not_invertible(sector: str | None) -> tuple[bool, list[str]]:
    """True + recommended methods when the sector's FCF DCF is invalid
    (banks / REITs / insurance) — reuses the LA's sector routing."""
    try:
        from ..analyst_tools import _SECTOR_DCF_SKIP, _get_sector_methods
        if sector and sector in _SECTOR_DCF_SKIP:
            return True, _get_sector_methods(sector)
        # also catch fuzzy sector strings
        s = (sector or "").lower()
        if any(k in s for k in ("bank", "financial", "insurance", "reit", "real estate", "mortgage")):
            return True, _get_sector_methods(sector or "")
    except Exception:
        pass
    return False, []


def _frontier_from_solve(ctx, spot, drivers: dict, margin_now, point_cagr,
                         margin_band: dict | None = None):
    """The (growth, margin) pairs consistent with this price.

    Built from the solved ctx and drivers rather than by re-deriving a kernel,
    so the frontier and the point solution are guaranteed to describe the same
    model. Costs about six bisections on top of the solve. Never raises: a
    missing frontier leaves the point solution exactly as it was.
    """
    if not XE_IMPLIED_FRONTIER_ENABLED:
        return None
    try:
        from .implied_frontier import implied_frontier
        return implied_frontier(
            {"ctx": ctx, "spot": spot, "market_drivers": dict(drivers),
             "margin_start": margin_now, "margin_band": margin_band},
            point_cagr=point_cagr)
    except Exception as e:
        log.warning("implied_frontier unavailable: %s", e)
        return None


def _exit_scale_for(sector: str | None) -> float | None:
    """The per-sector terminal-multiple scale actually in force, for the
    self-describing `kernel_config`. These live only as a Fly env var — see the
    provenance note on `forward_model._exit_mult_scale_for_sector`."""
    try:
        from ..forward_model import _exit_mult_scale_for_sector
        return _exit_mult_scale_for_sector(sector)
    except Exception:
        return None


def _consensus_ntm_growth(historical: dict, conn=None, region: str = "us",
                          as_of: str | None = None) -> float | None:
    """De-biased consensus NTM revenue growth for the dual WACC diagnostic. When
    `as_of` (the PR-5.2 PIT anchor) is given, reads the PIT-safe consensus
    snapshot (estimates fetched ≤ anchor) so the anchored inversion path takes NO
    current-date consensus — keeping the leakage_report's "inversion=anchored"
    claim honest. Live path (as_of=None) is unchanged."""
    sym = (historical.get("_symbol") or "").upper()
    rev0 = historical.get("latest_revenue")
    if not rev0 or rev0 <= 0:
        return None
    try:
        if as_of is not None and conn is not None:
            from .common import consensus_snapshot
            snap = consensus_snapshot(conn, sym, region, as_of=as_of) or {}
            ntm = snap.get("rev_est_mean")
            if ntm:
                return max(-0.10, min(0.60, float(ntm) / rev0 - 1.0))
            return None
        from ..consensus_engine import fetch_consensus_signals
        sig = fetch_consensus_signals(sym) or {}
        ntm = sig.get("ntm_rev_est")
        if ntm:
            return max(-0.10, min(0.60, ntm / rev0 - 1.0))
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def invert_expectations(symbol: str, region: str = "us", conn=None,
                        anchor_date: str | None = None,
                        persist: bool = False, apply_fix: bool = False,
                        spot_override: float | None = None,
                        prior_notches: dict[str, float] | None = None) -> dict:
    """Invert the market price into an implied forward-driver vector, scored
    against base-rate cohorts. Returns a rich dict (see below); never raises.

    Not-invertible outcomes carry `invertible=False` + `reason` (sector routing
    or sparse data) instead of a garbage number.

    `apply_fix` (default False → byte-identical to the sealed kernel) is the
    per-call-site opt-in for the implied-growth-inflation channels (buyback,
    exit-multiple, bond-proxy WACC, exit-premium). It is False by default so the
    sealed R1 forward-ledger seat + every eval caller stay byte-identical WITHOUT
    each having to opt out — only the user-facing read paths (the Brief) pass
    True. Even with True, WHICH channels fire is still governed by the
    XE_INVERSION_* env flags (all default OFF), so enabling is a two-key turn:
    the read-path opt-in AND the env flag.
    """
    own_conn = False
    if conn is None:
        try:
            conn = get_engine().connect()
            own_conn = True
        except Exception as e:
            return {"ok": False, "error": f"no_engine: {e}", "symbol": symbol}
    try:
        return _invert(symbol.upper(), region, conn, anchor_date, persist,
                       apply_fix=apply_fix, spot_override=spot_override,
                       prior_notches=prior_notches)
    except Exception as e:
        log.exception("invert_expectations(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e), "symbol": symbol.upper()}
    finally:
        if own_conn:
            try:
                conn.close()
            except Exception:
                pass


def _clean_live_spot_override(value, *, pit: bool = False) -> float | None:
    """Return a finite positive live override; PIT and invalid values fail closed."""
    if pit or value is None:
        return None
    try:
        spot = float(value)
    except (TypeError, ValueError):
        return None
    return spot if spot > 0 and math.isfinite(spot) else None


def _invert(sym: str, region: str, conn, anchor_date: str | None,
            persist: bool, apply_fix: bool = False,
            spot_override: float | None = None,
            prior_notches: dict[str, float] | None = None) -> dict:
    from ..forward_model import (
        _extract_historical, _compute_wacc, WACC_TERMINAL_GROWTH_BASE,
        _DEFAULT_TAX_RATE, DCF_MIDYEAR_DISCOUNTING_ENABLED,
    )

    now = datetime.now(timezone.utc)
    historical = _extract_historical(sym, conn, anchor_date=anchor_date)
    if historical is None:
        return _not_invertible(sym, region, now, None, None, "insufficient_history",
                               conn, persist)
    historical["_symbol"] = sym
    sector = historical.get("sector")

    # sector routing — banks / REITs / insurance are not FCF-invertible
    skip, methods = _sector_not_invertible(sector)
    if skip:
        res = _not_invertible(sym, region, now, None, sector,
                              "sector_not_fcf_invertible", conn, persist)
        res["sector_methods"] = methods
        return res

    # A caller-bound live quote may replace stale stored spot for a non-persisting
    # evaluation. PIT runs never accept an override because that would bypass the
    # anchor-date contract.
    spot = _clean_live_spot_override(spot_override, pit=anchor_date is not None)
    spot_override_used = spot is not None
    if spot is None:
        spot = _fetch_spot(conn, sym, region, anchor_date=anchor_date)
    shares = historical.get("shares_outstanding")
    rev0 = historical.get("latest_revenue")
    if not spot or not shares or shares <= 0 or not rev0 or rev0 <= 0:
        return _not_invertible(sym, region, now, spot, sector,
                               "insufficient_data", conn, persist)

    # WACC held fixed (kept CAPM chain)
    market_cap = spot * shares
    wacc_info = _compute_wacc(sym, conn, market_cap, historical=historical)
    wacc = wacc_info["wacc"]
    # Fix #3: bond-proxy / low-vol discount-rate compression (gated OFF → 0.0 →
    # wacc unchanged → byte-identical). Compress before the growth solve so a
    # defensive premium attributes to a lower required return, not inflated g0.
    # `apply_fix` is the per-call-site opt-in (read paths True, seat/eval False).
    _qwacc_comp = (quality_wacc_compression(wacc_info.get("beta"), sector, historical)
                   if apply_fix else 0.0)
    if _qwacc_comp:
        wacc = max(wacc - _qwacc_comp, _QWACC_WACC_FLOOR)

    margin_now = _margin_now(historical)
    g_term = min(WACC_TERMINAL_GROWTH_BASE, wacc - 0.01)

    # Clamp the FCF-drag inputs to base-rate-plausible steady-state ranges.
    # _extract_historical can return noise (e.g. KO's nwc_delta_approx=0.10, a
    # 10%-of-revenue perpetual working-capital drag that halves FCF and forces
    # an absurd implied growth). We do NOT touch the shared forward_model
    # extractor (it feeds the live LA DCF); we guard the inversion's own inputs.
    capex_in = historical.get("capex_pct_rev_avg")
    capex_in = 0.04 if capex_in is None else max(0.0, min(0.18, capex_in))
    nwc_in = historical.get("nwc_delta_approx")
    nwc_in = 0.02 if nwc_in is None else max(-0.04, min(0.05, nwc_in))
    # Net share drift (buyback/dilution) — only when enabled, else 0.0 keeps the
    # per-share bridge identical to the sealed kernel. share_growth_annual is
    # already clamped to [-0.05, 0.10] upstream in _extract_historical.
    share_growth_in = (
        (historical.get("share_growth_annual") or 0.0)
        if (apply_fix and XE_INVERSION_BUYBACK_ENABLED) else 0.0
    )
    exit_mult_in, tv_gordon_w_in = (
        exit_multiple_ctx_params(historical, sector) if apply_fix else (None, 1.0)
    )
    ctx = _Ctx(
        rev0=rev0,
        margin_start=margin_now,
        s2c=((float(historical["latest_revenue"]) / float(historical["invested_capital"]))
             if (historical.get("invested_capital") or 0) > 0
             and (historical.get("latest_revenue") or 0) > 0 else None),
        maint_pct=historical.get("da_pct_rev"),
        capex=capex_in,
        nwc=nwc_in,
        tax=historical.get("effective_tax_rate") or _DEFAULT_TAX_RATE,
        net_debt=(historical.get("total_debt") or 0) - (historical.get("cash_and_equivalents") or 0),
        shares=shares,
        wacc=wacc,
        g_term=g_term,
        midyear=DCF_MIDYEAR_DISCOUNTING_ENABLED,
        share_growth=share_growth_in,
        exit_multiple=exit_mult_in,
        tv_gordon_weight=tv_gordon_w_in,
    )

    # cohort + priors
    breakpoints = bre.load_breakpoints(conn)
    cohort = bre.assign_cohort(historical, breakpoints)
    cohort_key = None
    if cohort:
        cohort_key = bre.build_cohort_key(
            cohort.get("sector"), cohort.get("size_decile"),
            cohort.get("growth_quintile"))
    # The terminal-margin box, from this company's reference class. Computed
    # BEFORE the priors because `_driver_priors` clamps `mstar_mu` into it.
    margin_band = terminal_margin_band(margin_now, cohort, conn)
    bounds = driver_bounds(margin_band)
    mu, sigma = _driver_priors(historical, cohort, conn, apply_fix=apply_fix,
                               bounds=bounds)

    # FCF-invertibility guard: the inversion assumes implied_price is
    # monotonically INCREASING in g0. For pre-profit / structurally-negative-FCF
    # names this fails (more growth on negative unit economics lowers PV), so the
    # g0 fallback would clamp to an absurd boundary vector. Route these to
    # not-invertible (same posture as banks/REITs) rather than emit a garbage
    # implied path.
    _g_lo, _g_hi = bounds["g0"]
    _probe = {"g0": mu["g0"], "lam": mu["lam"], "mstar": mu["mstar"], "T": mu["T"]}
    _p_lo = implied_price({**_probe, "g0": _g_lo}, ctx)
    _p_hi = implied_price({**_probe, "g0": _g_hi}, ctx)
    if margin_now <= 0 or not (_p_hi > _p_lo):
        res = _not_invertible(sym, region, now, spot, sector,
                              "non_fcf_invertible_fundamentals", conn, persist)
        res["flags"] = {"pre_profit_or_negative_fcf": True}
        return res

    # equity-floor guard (mirrors _project_scenario): if net debt swamps a
    # plausible EV, the FCF→equity bridge is unstable — flag but still solve.
    levered_unstable = False
    if ctx.net_debt > 0 and market_cap > 0 and ctx.net_debt > 3.0 * market_cap:
        levered_unstable = True

    # PRIOR NOTCHES — the only channel by which a judgement reaches this solve.
    #
    # The price identifies a manifold; the prior identifies a point on it. A
    # notch moves the point by shifting the prior it is regularized toward, in
    # 0.25σ units (mirroring forecast_seats/forecast_aggregator), and then the
    # SAME solve runs against the SAME spot. So the result is still a member of
    # the price-consistent set by construction -- a judgement can choose which
    # member, never invent one off the curve, and never move the curve.
    #
    # None (the default) leaves mu untouched and the kernel byte-identical.
    notches_applied: dict[str, float] = {}
    if prior_notches:
        for drv, n in prior_notches.items():
            if drv not in _DRIVER_ORDER:
                continue
            try:
                shift = float(n) * _NOTCH_SIGMA * float(sigma[drv])
            except (TypeError, ValueError, KeyError):
                continue
            if not shift:
                continue
            mu[drv] = _clampd(drv, mu[drv] + shift, bounds)
            notches_applied[drv] = float(n)

    drivers, price_check, method = _solve_regularized(ctx, spot, mu, sigma, bounds)
    residual = (price_check - spot) / spot if spot > 0 else None
    converged = bool(residual is not None and abs(residual) <= _PRICE_TOL)

    # A g0-bisection result that misses tolerance means spot lies OUTSIDE the
    # reachable price range, so g0 is pinned at a bound (ceiling → the price
    # demands more growth than the model's max; floor → less than the min). That
    # is a meaningful directional read within a wider band, but NOT precise.
    at_bound = method == "g0_bisection" and (
        abs(drivers["g0"] - bounds["g0"][1]) < 1e-6
        or abs(drivers["g0"] - bounds["g0"][0]) < 1e-6)
    capped = (not converged and at_bound and residual is not None
              and abs(residual) <= _CAP_TOL)
    bound_side = None
    if capped:
        bound_side = "ceiling" if drivers["g0"] >= bounds["g0"][1] - 1e-6 else "floor"

    # Convergence gate (finding #1): a solve that reproduces spot neither within
    # ±_PRICE_TOL nor as a bounded cap is NOT a valid read — return
    # not-invertible with the residual rather than serving a plausible-looking
    # but non-reproducing percentile to the LA.
    if not converged and not capped:
        res = _not_invertible(sym, region, now, spot, sector,
                              "solve_did_not_converge", conn, persist)
        res["solve_residual"] = residual
        res["solve_method"] = method
        return res

    # Only the growth path (g0 → implied 5y CAGR) is jointly solved in BOTH
    # methods; the margin/fade/horizon drivers are genuinely market-implied
    # only when the multi-driver Newton-KKT solve converged. When the robust
    # g0-bisection fallback fired, λ/m*/T are the frozen cohort prior, not an
    # implied quantity — the renderer suppresses margin lines in that case.
    multi_driver = method == "newton_kkt"

    implied_5y = _implied_5y_cagr(drivers, ctx)

    # per-driver cohort percentiles
    per_driver: dict[str, Any] = {}
    gd_pct = None
    if cohort is not None:
        sd5 = bre.score_driver(implied_5y, cohort, "rev_cagr", 5, conn=conn)
        if sd5:
            gd_pct = sd5.get("percentile")
            per_driver["growth_5y"] = sd5
        sg0 = bre.score_driver(drivers["g0"], cohort, "rev_cagr", 1, conn=conn)
        if sg0:
            per_driver["g0"] = sg0
        # margin_delta is only a market-implied quantity when m* was jointly
        # solved (newton_kkt). Under the g0-bisection fallback m* is the frozen
        # prior — surfacing its percentile would mislabel the prior as implied.
        if multi_driver:
            sm = bre.score_driver(drivers["mstar"] - margin_now, cohort, "margin_delta", 5, conn=conn)
            if sm:
                per_driver["margin_delta_5y"] = sm

    # dual diagnostic — implied WACC / ERP given consensus growth. In the PIT
    # path the consensus read is anchor-filtered (as_of) so no current-date data
    # enters the anchored inversion.
    implied_wacc_dual = implied_erp_dual = None
    g_cons = _consensus_ntm_growth(historical, conn=conn, region=region,
                                   as_of=anchor_date)
    if g_cons is None:
        g_cons = mu["g0"]
    w_dual = _dual_implied_wacc(ctx, spot, {k: drivers[k] for k in _DRIVER_ORDER}, g_cons)
    if w_dual is not None:
        implied_wacc_dual = w_dual
        beta = wacc_info.get("beta")
        rf = wacc_info.get("risk_free")
        size_p = wacc_info.get("size_premium") or 0.0
        if beta and beta > 0.05 and rf is not None:
            implied_erp_dual = (w_dual - rf - size_p) / beta

    interp = _interpret(gd_pct, implied_5y, historical, bound_side=bound_side)

    result = {
        "ok": True,
        "symbol": sym,
        "region": region,
        "invertible": True,
        "run_ts": now.isoformat(),
        "spot": spot,
        "spot_source": "caller_bound_override" if spot_override_used else "stored_market_data",
        "wacc": wacc,
        "sector": sector,
        "cohort_key": cohort_key,
        "implied": {
            "g0": drivers["g0"],
            "fade_lambda": drivers["lam"],
            "terminal_margin": drivers["mstar"],
            "fade_horizon": drivers["T"],
            "implied_5y_cagr": implied_5y,
            "margin_start": margin_now,
        },
        "frontier": _frontier_from_solve(ctx, spot, drivers, margin_now, implied_5y,
                                         margin_band=margin_band),
        # The band that bounded this solve, carried with the result. A stored
        # inversion whose box is not recorded is not interpretable — the same
        # reason `kernel_id` exists.
        "margin_band": margin_band,
        # The year-by-year requirement the price carries. A rate ("15.2% for five
        # years") cannot be checked against a printed quarter; a path can, which
        # is what makes the falsifier proportionate — one miss updates the rate
        # still required over the REMAINING horizon rather than refuting a
        # five-year claim outright.
        "required_path": [
            {"year": r["year"],
             "revenue": round(r["revenue"], 2),
             "revenue_growth": round(r["revenue_growth"], 6),
             "ebitda_margin": round(r["ebitda_margin"], 6)}
            for r in required_path(drivers, ctx)
        ],
        "growth_durability_pct": gd_pct,
        "per_driver_percentiles": per_driver,
        # Which notches actually moved the prior. Empty dict = the prior-only
        # point, which is the naive seat every judged point is scored against.
        "prior_notches_applied": notches_applied,
        # The assign_cohort() dict this result was scored against. Exposed so a
        # caller can ask the INVERSE question -- "what is the most this cohort
        # has done" -- without re-deriving the cohort and risking a different
        # assignment than the published percentiles used.
        "cohort": cohort,
        "solve": {
            "method": method,
            "residual": residual,
            "price_check": price_check,
            "converged": converged,
            "multi_driver": multi_driver,
            "capped_at_bound": capped,
            "bound_side": bound_side,
        },
        # Which kernel produced this. Every channel is an independent env gate
        # and the terminal-multiple scales live only as prod env vars, so two
        # runs can both say "apply_fix=True" and price completely differently.
        # Reading a result without its configuration is how a local measurement
        # gets mistaken for production behaviour: measured all-channels-off, the
        # implied 5y CAGR for MSFT is 31.2%; under the configuration prod
        # actually runs it is 19.3%. Same symbol, same code, same day.
        # The digest of the block below. Without it a persisted row cannot say
        # which kernel priced it, and the freshness guard cannot tell "same
        # kernel" from "unknown kernel" -- it would recompute on every read
        # forever, because the row it just wrote is as unidentifiable as the one
        # it replaced.
        "kernel_id": kernel_id(sector),
        "kernel_config": {
            "apply_fix": apply_fix,
            "channels": {
                "buyback": XE_INVERSION_BUYBACK_ENABLED,
                "exit_multiple": XE_INVERSION_EXIT_MULTIPLE_ENABLED,
                "quality_exit_premium": XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED,
                "margin_headroom": XE_INVERSION_MARGIN_HEADROOM_ENABLED,
            },
            "exit_mult_scale_global": os.getenv("XE_FV_EXIT_MULT_SCALE", "1.0"),
            "exit_mult_scale_sector": _exit_scale_for(sector),
        },
        "dual": {
            "consensus_growth": g_cons,
            "implied_wacc": implied_wacc_dual,
            "implied_erp": implied_erp_dual,
        },
        "flags": {
            "levered_equity_unstable": levered_unstable,
            "no_cohort": cohort is None,
        },
        "interpretation": interp,
    }
    if persist:
        _persist(conn, result)
    return result


def _interpret(gd_pct: float | None, implied_5y: float, historical: dict,
               bound_side: str | None = None) -> str:
    # When the growth driver is pinned at a model bound the price demanded even
    # more (ceiling) or even less (floor) than the model can express, so the
    # implied read is a one-sided bound, not a point estimate.
    if bound_side == "ceiling":
        return (f"Market prices AT LEAST a top-of-model growth-durability path "
                f"(implied 5y rev CAGR ≥ {implied_5y*100:.1f}%, growth pinned at "
                f"the model ceiling) — the price demands more growth than the "
                f"cohort has historically sustained.")
    if bound_side == "floor":
        return (f"Market prices AT MOST a bottom-of-model growth path "
                f"(implied 5y rev CAGR ≤ {implied_5y*100:.1f}%, growth pinned at "
                f"the model floor) — a deeply pessimistic embedded expectation.")
    if gd_pct is not None:
        pctile = int(round(gd_pct * 100))
        if gd_pct >= 0.90:
            return (f"Market prices a p{pctile} growth-durability path "
                    f"(implied 5y rev CAGR {implied_5y*100:.1f}%) — a demanding, "
                    f"rarely-achieved expectation vs the cohort.")
        if gd_pct >= 0.65:
            return (f"Market prices an above-cohort growth path (p{pctile}, "
                    f"implied 5y CAGR {implied_5y*100:.1f}%).")
        if gd_pct <= 0.10:
            return (f"Market prices a p{pctile} path (implied 5y CAGR "
                    f"{implied_5y*100:.1f}%) — pessimistic vs the cohort; a "
                    f"bearish embedded expectation.")
        return (f"Market prices a roughly cohort-median growth path (p{pctile}, "
                f"implied 5y CAGR {implied_5y*100:.1f}%).")
    hist_g = historical.get("rev_cagr_5y")
    if hist_g is not None and implied_5y > hist_g * 1.3:
        return (f"Implied 5y rev CAGR {implied_5y*100:.1f}% exceeds trailing "
                f"{hist_g*100:.1f}% — market expects acceleration (no cohort prior).")
    return f"Implied 5y rev CAGR {implied_5y*100:.1f}% (no cohort base rate available)."


def _not_invertible(sym: str, region: str, now, spot, sector, reason: str,
                    conn, persist: bool) -> dict:
    res = {
        "ok": True, "symbol": sym, "region": region, "invertible": False,
        "reason": reason, "run_ts": now.isoformat(), "spot": spot,
        "sector": sector,
    }
    if persist:
        _persist(conn, res)
    return res


def _persist(conn, result: dict) -> bool:
    imp = result.get("implied") or {}
    solve = result.get("solve") or {}
    dual = result.get("dual") or {}
    params = {
        "sym": result["symbol"], "reg": result.get("region", "us"),
        "rts": result["run_ts"], "spot": result.get("spot"),
        "wacc": result.get("wacc"),
        # bool, not int — invertible is BOOLEAN on Postgres (int would fail the
        # insert; only reached under XE_IMPLIED_BRIEF persist path)
        "inv": bool(result.get("invertible")),
        "reason": result.get("reason"),
        "g0": imp.get("g0"), "lam": imp.get("fade_lambda"),
        "mstar": imp.get("terminal_margin"), "T": imp.get("fade_horizon"),
        "c5": imp.get("implied_5y_cagr"),
        "gd": result.get("growth_durability_pct"),
        "resid": solve.get("residual"), "method": solve.get("method"),
        "ck": result.get("cohort_key"),
        "wd": dual.get("implied_wacc"), "ed": dual.get("implied_erp"),
        "pj": json.dumps(result, default=str),
    }
    try:
        conn.execute(text(
            "DELETE FROM implied_expectations WHERE symbol = :sym AND region = :reg "
            "AND run_ts = :rts"
        ), {"sym": params["sym"], "reg": params["reg"], "rts": params["rts"]})
        conn.execute(text("""
            INSERT INTO implied_expectations
              (symbol, region, run_ts, spot, wacc, invertible, reason,
               implied_g0, implied_fade_lambda, implied_terminal_margin,
               implied_fade_horizon, implied_5y_cagr, growth_durability_pct,
               solve_residual, solve_method, cohort_key, implied_wacc_dual,
               implied_erp_dual, payload_json)
            VALUES
              (:sym, :reg, :rts, :spot, :wacc, :inv, :reason, :g0, :lam, :mstar,
               :T, :c5, :gd, :resid, :method, :ck, :wd, :ed, :pj)
        """), params)
        conn.commit()
        return True
    except Exception as e:
        log.warning("_persist implied_expectations(%s) failed: %s", result.get("symbol"), e)
        return False


# How far spot may drift before a persisted inversion stops describing today.
_IMPLIED_SPOT_TOL = float(os.getenv("XE_IMPLIED_SPOT_TOL", "0.02"))


def fetch_latest_implied(symbol: str, region: str = "us") -> dict | None:
    """The persisted inversion, RECOMPUTED when it no longer describes today.

    This is rendered under the heading "what the current price is pricing in",
    so serving a row solved against a different price or a different kernel is
    not a stale cache -- it is a false statement. Two things make that easy to
    miss: kernel configuration moves the implied growth rate roughly 70x more
    than price does, and rows written before `kernel_id` existed carry None,
    which reads as "no problem" rather than "unknown kernel". All three rows in
    production today are in exactly that state.

    RECOMPUTE, DO NOT REJECT. The repo already has the scar: an earlier
    freshness guard rejected the row and fell through to a path that served a
    STALER price than the one it rejected. Returning None here would blank the
    briefing block; recomputing costs one deterministic solve.

    Never raises -- on any failure the persisted row is returned, because a row
    with a caveat beats no row at all.
    """
    payload = None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT payload_json FROM implied_expectations "
                "WHERE symbol = :s AND region = :r ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
            if row and row[0]:
                payload = json.loads(row[0]) if isinstance(row[0], str) else row[0]
            if payload is None:
                return None

            live_kernel = kernel_id(payload.get("sector"))
            stored_kernel = payload.get("kernel_id")
            stored_spot = payload.get("spot")
            live_spot = _fetch_spot(conn, symbol.upper(), region)

            reason = None
            if not stored_kernel:
                reason = "row predates kernel_id — kernel unknown"
            elif stored_kernel != live_kernel:
                reason = f"kernel moved {stored_kernel} -> {live_kernel}"
            elif (stored_spot and live_spot
                  and abs(live_spot - stored_spot) / stored_spot > _IMPLIED_SPOT_TOL):
                reason = f"spot moved {stored_spot} -> {live_spot}"
            if reason is None:
                return payload

            log.info("fetch_latest_implied(%s): recomputing — %s", symbol, reason)
            fresh = _invert(symbol.upper(), region, conn, None, False,
                            apply_fix=True)
            if fresh.get("ok"):
                fresh["_recomputed_reason"] = reason
                return fresh
    except Exception as e:
        log.debug("fetch_latest_implied(%s) failed: %s", symbol, e)
    return payload
