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
# Tunables
# ---------------------------------------------------------------------------
FORWARD_MODEL_ENABLED = os.getenv("FORWARD_MODEL_ENABLED", "1").lower() in ("1", "true", "yes")
WACC_RISK_FREE = float(os.getenv("WACC_RISK_FREE", "0.042"))
WACC_ERP = float(os.getenv("WACC_ERP", "0.055"))
WACC_TERMINAL_GROWTH_BASE = float(os.getenv("WACC_TERMINAL_GROWTH_BASE", "0.025"))

_DEFAULT_TAX_RATE = 0.21


# ---------------------------------------------------------------------------
# Institutional valuation v2 — additive, env-gated. Every flag defaults OFF so
# the engine is bit-identical until flipped (enables clean A/B). The kernel
# functions read these as the DEFAULT when their explicit bool param is None,
# so the golden-symbol regression harness can force a behavior on/off in a
# single process without touching env. DCF_INSTITUTIONAL_V2_ENABLED is an
# OR-convenience master switch; keep the granular flags for bisection.
# ---------------------------------------------------------------------------
def _v2_flag(name: str) -> bool:
    if os.getenv(name, "").lower() in ("1", "true", "yes"):
        return True
    return os.getenv("DCF_INSTITUTIONAL_V2_ENABLED", "").lower() in ("1", "true", "yes")


DCF_AFTER_TAX_WACC_ENABLED = _v2_flag("DCF_AFTER_TAX_WACC_ENABLED")
DCF_REINVESTMENT_ROIC_ENABLED = _v2_flag("DCF_REINVESTMENT_ROIC_ENABLED")
DCF_REINVESTMENT_ROIC_SCALE_ENABLED = _v2_flag("DCF_REINVESTMENT_ROIC_SCALE_ENABLED")
DCF_GROWTH_PATH_V2_ENABLED = _v2_flag("DCF_GROWTH_PATH_V2_ENABLED")
DCF_MIDYEAR_DISCOUNTING_ENABLED = _v2_flag("DCF_MIDYEAR_DISCOUNTING_ENABLED")
DCF_NORMALIZED_TERMINAL_MARGIN_ENABLED = _v2_flag("DCF_NORMALIZED_TERMINAL_MARGIN_ENABLED")
DCF_SECTOR_EXIT_MULTIPLE_ENABLED = _v2_flag("DCF_SECTOR_EXIT_MULTIPLE_ENABLED")

# Kernel inputs the filings can check (driver-model register 73, 2026-09-14).
# Each OFF by default; each replaces one input with the filer's own record:
#   DCF_CASH_TAX_RATE            the cash tax rate paid (median of the last three
#                                fiscal years) instead of the book effective rate
#   DCF_FILED_DILUTION           the diluted share count's yearly drift (median of
#                                the last steps, split steps skipped) instead of the
#                                last single year's change
#   DCF_MARGIN_CEILING_FROM_HISTORY  the EBITDA-margin ceiling at the filer's own
#                                best year plus five points (floor 60%, cap 85%)
#                                instead of a flat 60% for every name
def _own_flag(name: str, *, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).lower() in ("1", "true", "yes")


DCF_CASH_TAX_RATE_ENABLED = _own_flag("DCF_CASH_TAX_RATE", default=True)
DCF_FILED_DILUTION_ENABLED = _own_flag("DCF_FILED_DILUTION", default=True)
DCF_MARGIN_CEILING_FROM_HISTORY_ENABLED = _own_flag("DCF_MARGIN_CEILING_FROM_HISTORY")
_MARGIN_CEILING_DEFAULT = 0.60

# Reverse-DCF premium-attribution channels. NOT part of DCF_INSTITUTIONAL_V2 —
# these change the implied-growth BAR that value gaps are measured against, so
# they carry their own switches and default OFF (off → the previous solve,
# bit-for-bit). See `_reverse_dcf`.
REVERSE_DCF_BUYBACK_ENABLED = os.getenv(
    "REVERSE_DCF_BUYBACK_ENABLED", "0").lower() in ("1", "true", "yes")
REVERSE_DCF_EXIT_MULTIPLE_ENABLED = os.getenv(
    "REVERSE_DCF_EXIT_MULTIPLE_ENABLED", "0").lower() in ("1", "true", "yes")


# Phase 3A — sector mid-cycle EV/EBITDA defaults for the exit-multiple FALLBACK,
# used only when the calibrator hasn't supplied a peer-median multiple AND
# DCF_SECTOR_EXIT_MULTIPLE_ENABLED is on. Replaces the sector-agnostic 18x/14x.
#
# Utility-safety revision (2026-06-13): Utilities 11→14 and Real Estate 16→18.
# The 11x utility default was calibrated for riskier/global utilities; for
# high-quality US regulated utilities (SO, DUK), which trade ~12–14x EV/EBITDA,
# 11x combined with their structural leverage drove implied equity toward $0 in
# the golden-symbol harness. 14x is the conservative top of the regulated band
# and matches the long-accepted v1 mature anchor. REITs carry heavy D&A and
# trade richer on EV/EBITDA, so 16→18 is still conservative.
_SECTOR_EXIT_EV_EBITDA: dict[str, float] = {
    "Technology": 18.0, "Information Technology": 18.0,
    "Communication Services": 14.0,
    "Health Care": 15.0, "Healthcare": 15.0,
    "Consumer Discretionary": 13.0, "Consumer Cyclical": 13.0,
    "Consumer Staples": 13.0, "Consumer Defensive": 13.0,
    "Industrials": 12.0,
    "Materials": 9.0, "Basic Materials": 9.0,
    "Energy": 7.0,
    "Financial Services": 11.0, "Financials": 11.0,
    "Utilities": 14.0,
    "Real Estate": 18.0,
}
_SECTOR_EXIT_DEFAULT = 13.0

# Capital-intensive regulated sectors earn a structurally low ROIC on a huge
# rate/asset base by design — it's a regulatory feature, not a quality flag —
# so the ROIC<5% exit-multiple penalty below must NOT apply to them.
_REGULATED_EXIT_SECTORS = {"Utilities", "Real Estate"}


def _sector_exit_multiple(sector: str | None, roic: float | None, is_high_growth: bool) -> float:
    """Sector mid-cycle EV/EBITDA + ROIC quality tilt + growth premium, clamped."""
    s = sector.strip() if sector else None
    base = _SECTOR_EXIT_EV_EBITDA.get(s, _SECTOR_EXIT_DEFAULT) if s else _SECTOR_EXIT_DEFAULT
    regulated = bool(s and s in _REGULATED_EXIT_SECTORS)
    if roic is not None:
        if roic > 0.30:
            base += 3.0
        elif roic > 0.20:
            base += 1.5
        elif roic < 0.05 and not regulated:
            # Low ROIC is a quality penalty for normal businesses, but for
            # regulated utilities/REITs it's structural — don't dock them.
            base -= 2.0
    if is_high_growth:
        base += 2.0  # growth premium
    return _clamp(base, 6.0, 28.0)


# Equity-value sanity guard (utility-safety, 2026-06-13): the minimum share of
# enterprise value that implied equity must represent before we trust the
# EV→equity bridge for a levered name. Below this, a modest EV change amplifies
# into an implausibly small (or zero) equity value, so we floor + flag instead
# of emitting a misleading ~$0 target. See _project_scenario.
_EQUITY_FLOOR_FRAC = float(os.getenv("DCF_EQUITY_FLOOR_FRAC", "0.10"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_utc() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _load_symbol_assumptions(
    symbol: str, region: str = "us", conn=None
) -> dict | None:
    """Load per-symbol calibrated assumptions, or None if absent.

    Thin re-export of `assumption_calibrator.load_symbol_assumptions`.
    Kept here so consumers (analyst_tools._handle_run_custom_dcf,
    build_forward_model below) can source the row without needing to import
    the calibrator module directly. Circular-import safe — delegates lazily.
    """
    try:
        from .assumption_calibrator import load_symbol_assumptions
        return load_symbol_assumptions(symbol, region=region, conn=conn)
    except Exception as e:
        log.debug("_load_symbol_assumptions(%s) failed: %s", symbol, e)
        return None


def _safe_div(num: float | None, denom: float | None) -> float | None:
    if num is None or denom is None or denom == 0:
        return None
    return num / denom


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _exit_mult_scale() -> float:
    """Multiplicative scale on the sector mid-cycle EV/EBITDA exit multiple used
    for the expectations-engine spine terminal value (tv_exit).

    The static sector mid-cycle multiples (SECTOR_EXIT_EV_EBITDA) sit ABOVE where
    most names actually trade, so "exit at sector midcycle" is a built-in multiple
    EXPANSION for the majority of symbols → a systematic BULLISH bias baked into
    the published fair value. This knob lets the 3-way tuner calibrate the exit
    multiple down to an unbiased level at the source (rather than post-hoc).

    Read at CALL time (XE pattern). Default "1.0" → tv_exit unchanged → the whole
    spine is byte-identical. Non-numeric/blank → 1.0. Clamped to a sane
    [0.2, 1.5] envelope. Applied ONLY inside run_dcf_distribution's tv_exit
    (via exit_mult_draw) — never to the shared _sector_exit_multiple() (which the
    live LA run_dcf path and the prior assembler also consume)."""
    try:
        s = float(os.getenv("XE_FV_EXIT_MULT_SCALE", "1.0"))
        if s != s:  # NaN (e.g. the literal "nan") — _clamp would leak it as 1.5
            return 1.0
        return _clamp(s, 0.2, 1.5)
    except Exception:
        return 1.0


_COMMITTED_SCALES_PATH = os.path.join(os.path.dirname(__file__), "expectations", "exit_mult_scales.json")
_committed_scales_cache: dict[str, float] | None = None


def _committed_exit_mult_scales() -> dict[str, float]:
    """The per-sector scales committed in the repo, keyed by canonical sector
    and clamped like the env path. Produced by `scripts/fit_exit_mult_scales.py`
    and stored beside its provenance in `expectations/exit_mult_scales.json`,
    so the numbers that set every published valuation are versioned with the
    code that reads them, not in a Fly secret. Cached per process; an empty
    or unreadable file means no scaling (1.0 everywhere). Never raises."""
    global _committed_scales_cache
    if _committed_scales_cache is not None:
        return dict(_committed_scales_cache)
    out: dict[str, float] = {}
    try:
        import json as _json
        with open(_COMMITTED_SCALES_PATH, "r", encoding="utf-8") as fh:
            data = _json.load(fh) or {}
        from .expectations.sector_taxonomy import normalize_sector
        for key, val in (data.get("fitted_scales") or {}).items():
            try:
                v = float(val)
                if v != v:
                    continue
                canon = normalize_sector(str(key))
                if canon:
                    out[canon] = _clamp(v, 0.2, 1.5)
            except Exception:
                continue
    except Exception as e:
        log.warning("committed exit-mult scales unreadable (%s); no scaling", e)
        out = {}
    _committed_scales_cache = out
    return dict(out)


def _parse_exit_mult_scale_by_sector() -> dict[str, float]:
    """Parse XE_FV_EXIT_MULT_SCALE_BY_SECTOR into a {canonical sector → clamped
    scale} map.

    Format: comma-separated "Sector:scale" pairs, e.g.
      "Technology:0.6,Energy:0.9,Financials:0.7"
    Sector keys are normalized to the canonical taxonomy label
    (sector_taxonomy.normalize_sector) so vendor variants ("Information
    Technology", "Financial Services", …) resolve to the same bucket. Each scale
    is clamped to the same [0.2, 1.5] envelope as the global knob.

    Tolerant: surrounding whitespace, blank/empty pairs, missing colon, and
    NaN/garbage numeric values are all skipped (that entry simply doesn't appear
    in the map → the caller falls back to the global scale). Never raises.

    Read at CALL time (XE pattern). Unset/blank → {} → every sector falls back
    to _exit_mult_scale() (which itself defaults 1.0 → byte-identical)."""
    raw = os.getenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "") or ""
    out: dict[str, float] = {}
    if not raw.strip():
        # Unset -> the fit committed in the repo (Phase 0, 2026-09-05). The env
        # var remains the override for a rollback or an experiment.
        return _committed_exit_mult_scales()
    if raw.strip().lower() in ("none", "off"):
        # Explicit sentinel: no sector scaling in force (the scales_off control).
        return out
    try:
        from .expectations.sector_taxonomy import normalize_sector
    except Exception:
        return out
    for pair in raw.split(","):
        pair = pair.strip()
        if not pair or ":" not in pair:
            continue
        key_raw, _, val_raw = pair.partition(":")
        key_raw = key_raw.strip()
        val_raw = val_raw.strip()
        if not key_raw or not val_raw:
            continue
        try:
            v = float(val_raw)
        except Exception:
            continue
        if v != v:  # NaN → skip (would leak through _clamp)
            continue
        try:
            canon = normalize_sector(key_raw)
        except Exception:
            continue
        if not canon:
            continue
        out[canon] = _clamp(v, 0.2, 1.5)
    return out


def _exit_mult_scale_for_sector(sector: str | None) -> float:
    """Per-sector tv_exit calibration scale.

    ── THE FIT, committed 2026-09-05 (driver-model plan, Phase 0) ─────────────
    The values live in `expectations/exit_mult_scales.json` beside this reader,
    produced by `scripts/fit_exit_mult_scales.py` (median objective per sector,
    rank-independence guard). Until 2026-09-05 they lived ONLY as a Fly env var
    fitted 2026-07-06 against a +50pp BULLISH state; by 2026-07-31 the
    cross-section read -27.7% and by 2026-09-05 the published median was
    -40.0% (91% of names below spot). A constant fitted to a transient state,
    with no mechanism tying it to anything durable, kept compounding.

    Mechanism first, residual constants last. Before fitting, the prod secret
    XE_WACC_ERP=0.055 was removed: it pinned the ERP to a historical premium
    ~150bps x beta above the rate `_compute_wacc` resolves on its own (live
    10y, HY-OAS ERP floored at 4%, per-symbol beta). With the override gone and
    every scale at 1.0 the median was -18.2% (Technology -19.5%, Industrials
    -21.9%, Consumer Defensive -24.4%, Basic Materials -19.3%; Healthcare,
    Utilities, Communication Services within +/-5%; Energy +34.3%).

    Fitted on 79 names (run_llm=False, network-free): Basic Materials 1.5,
    Communication Services 1.2, Consumer Cyclical 1.2, Consumer Defensive 1.5,
    Energy 0.35, Healthcare 1.0, Industrials 1.5, Technology 1.5; Utilities
    left at 1.0 (n=4). Pooled median -18.2% -> -1.6%. Spearman rho against the
    Street's targets -0.200 -> -0.180 (the guard forbids a rise > 0.05).

    CAVEATS, stated so the next reader does not have to rediscover them:
      * Four sectors sit ON the 1.5 ceiling and Energy near the floor. The
        instrument is at its limits -- quality sectors still carry model-side
        bias the terminal multiple cannot absorb. A per-sector constant is a
        residual, not a mechanism.
      * Single snapshot: the same fragility as the 2026-07-06 fit. Mitigated
        only by the fit being committed and re-runnable, and by the scales_off
        variant (`_exit_mult_scale_override`) that keeps running beside it as
        the outcome arbiter.
      * rho is NEGATIVE: our gaps anti-correlate with the Street. Unchanged.
    The level was previously recorded as "disputed, not known wrong" (CAPE at
    the 99th percentile). The user settled the target: an UNBIASED level,
    with rank independence as the guard, because a second opinion may agree
    with the market but must not disagree by design.
    ── end note ──────────────────────────────────────────────────────────────


    One global XE_FV_EXIT_MULT_SCALE forces a SINGLE de-bias scale across every
    sector, so a scale that unbiases the blended fair value drives the most
    over-valued sectors (e.g. Tech) to an implausibly low exit multiple. This
    helper lets the tuner calibrate each sector independently:

      * If XE_FV_EXIT_MULT_SCALE_BY_SECTOR has an entry for the (normalized)
        sector → return that sector's clamped scale.
      * ELSE → fall back to the existing global _exit_mult_scale().

    When the per-sector map is unset AND the global is unset, this returns 1.0
    (byte-identical to the pre-per-sector spine). Applied ONLY inside
    run_dcf_distribution's tv_exit (spine-only), never to the shared
    _sector_exit_multiple() consumed by the live LA path. Never raises."""
    try:
        by_sector = _parse_exit_mult_scale_by_sector()
        if by_sector and sector:
            from .expectations.sector_taxonomy import normalize_sector
            canon = normalize_sector(sector)
            if canon in by_sector:
                return by_sector[canon]
    except Exception:
        pass
    return _exit_mult_scale()


def _safe_execute(conn, sql: str, params: dict | None = None):
    """Execute a query inside a SAVEPOINT so failures don't poison the transaction.

    PostgreSQL aborts the entire transaction when a query fails (e.g. missing
    table/column).  Wrapping in begin_nested() (SAVEPOINT) isolates the failure
    so subsequent queries on the same connection still work.
    Returns the result proxy, or raises the original exception after rolling
    back only the savepoint.
    """
    nested = conn.begin_nested()
    try:
        result = conn.execute(text(sql), params or {})
        nested.commit()
        return result
    except Exception:
        nested.rollback()
        raise


def _json_loads_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Historical extraction
# ---------------------------------------------------------------------------

# Concept aliases used in company_facts
_CONCEPT_MAP = {
    "revenue": [
        "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet", "SalesRevenueGoodsNet",
        # Phase 7.9b (2026-05-17) — bank-specific top-line. Many banks
        # (WFC, BAC, USB, regional banks) don't tag the generic
        # `Revenues` concept; their consolidated top line is the
        # net-of-interest-expense aggregate (NII + non-interest income).
        # Tier-2 priority: only fires when none of the standard concepts
        # have FY rows for the symbol.
        "RevenuesNetOfInterestExpense",
        "InterestAndDividendIncomeOperating",
        # 2026-07-30 — Tier-3 IFRS top line for 20-F filers. `company_facts`
        # stores the taxonomy alongside the concept, and SEC's companyfacts
        # payload for a foreign private issuer is tagged `ifrs-full`, whose
        # revenue concepts are named differently from us-gaap. Measured on
        # prod: 15 symbols (AZN, INFY, GFS, BEPC, BIPC, NEXA, LEGN, ENLT,
        # AGRO, AU, MMYT, AG, AEM, BLDP, GRRR) carry >= 5 distinct USD FY
        # revenue years under these two tags and ZERO under the seven above,
        # so they were silently unpriceable.
        #
        # Only the two IFRS *total* revenue tags are listed. The component
        # tags (`RevenueFromSaleOfGoods`, `RevenueFromRenderingOfServices`)
        # are deliberately NOT here: a filer that tags a component but not
        # the total would otherwise be admitted on a partial top line, which
        # is worse than abstaining. `Revenue` precedes
        # `RevenueFromContractsWithCustomers` because IFRS 15 contract
        # revenue excludes interest/lease/other revenue, so it undershoots
        # the total where a filer tags both (e.g. AZN tags both).
        #
        # Strictly additive: `_fetch_concept` is first-match-wins and these
        # sit LAST, so they only fire when all seven us-gaap tags are empty.
        # Verified on prod by calling `_fetch_concept` with and without these
        # two, over all 72 `ru:v1` CORE names (a superset of the 47 sealed
        # `mu:v1` names): every revenue series is byte-identical. None of the
        # 15 newly-priceable symbols is in either universe, so neither frozen
        # membership nor `ru:v1`'s hash moves.
        #
        # Currency safety is already handled upstream: `_fetch_concept`
        # filters `unit IN ('USD','shares','pure')`, so local-currency-only
        # filers (NVO reports DKK, RACE reports EUR) return no rows and
        # abstain rather than contaminating a USD-denominated DCF.
        "Revenue",
        "RevenueFromContractsWithCustomers",
    ],
    "operating_income": [
        # Tier 1 — OI when the filer tags it (most S&P tech/consumer/retail)
        "OperatingIncomeLoss",
        # Phase 7.9a — Tier 2 EBT proxy. Pharma / banks / energy / some
        # industrials don't tag OperatingIncomeLoss at all — they only
        # publish EBT (pre-tax income from continuing ops). For
        # non-financials, `_extract_historical` adds back `InterestExpense`
        # to recover EBIT; for financials (sector=="Financial Services"),
        # interest expense IS the cost of funds so we use EBT directly as
        # the operating profitability metric. Verified present for
        # PFE $7.5B, JNJ $32.6B, JPM $72.6B, XOM $41.3B, BAC $37.7B, WFC $25.2B.
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
        # Tier 3 — last-resort variants when both OI and EBT are absent.
        # These are after-tax so undershoot; only used on very sparse filers.
        "IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest",
        "IncomeLossFromContinuingOperations",
    ],
    "net_income": [
        "NetIncomeLoss",
    ],
    "cfo": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsForCapitalImprovements",
    ],
    "d_and_a": [
        # Phase 7.8c — priority order: most-inclusive concepts first so we
        # pick up amortization-of-intangibles where companies report it as
        # part of a combined line. _fetch_concept uses first-match-wins, so
        # the inclusive lines dominate. Prior list had only
        # DepreciationDepletionAndAmortization + Depreciation — leaving WMT
        # (which tags `DepreciationAmortizationAndAccretionNet`) silently
        # at D&A=0, which dropped their EBITDA margin to operating-margin-
        # equivalent (~4.2% vs real ~7%). Same undershoot hit mature pharma
        # where the primary tag is a mid-spec variant:
        #   PFE/JNJ have `DepreciationDepletionAndAmortization` (covered)
        #   WMT has `DepreciationAmortizationAndAccretionNet` (was missing)
        #   many mid-caps use `DepreciationAndAmortization` (was missing)
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAmortizationAndAccretion",
        "DepreciationAndAmortization",
        "Depreciation",
    ],
    "total_assets": [
        "Assets",
    ],
    "total_debt": [
        "LongTermDebt", "LongTermDebtNoncurrent",
        "DebtCurrent", "LongTermDebtAndCapitalLeaseObligations",
    ],
    "cash_and_equivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    ],
    "shares_outstanding": [
        "CommonStockSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasic",
    ],
    "diluted_shares": [
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingDiluted",
    ],
    "income_tax_expense": [
        "IncomeTaxExpenseBenefit",
    ],
    "income_taxes_paid": [
        "IncomeTaxesPaidNet",
        "IncomeTaxesPaid",
    ],
    "income_before_tax": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
        # AMZN and UBER tag the equity-method variant (register 73)
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "current_assets": [
        "AssetsCurrent",
    ],
    "current_liabilities": [
        "LiabilitiesCurrent",
    ],
    # Short-term debt — needed to strip FINANCING out of working capital. Ordered
    # most-specific first; _fetch_concept is first-match-wins, so a company using
    # DebtCurrent must not be matched on a broader tag first.
    "short_term_debt": [
        "DebtCurrent",
        "ShortTermBorrowings",
        "LongTermDebtCurrent",
        "OtherShortTermBorrowings",
    ],
    "stockholders_equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
}


def _fetch_concept(
    symbol: str,
    conn,
    concepts: list[str],
    fp: str = "FY",
    limit: int = 6,
    anchor_date: str | None = None,
    prefer_freshest: bool = False,
) -> list[tuple[str, float]]:
    """Fetch (period_end, value) pairs for the first matching concept, annual FY only.

    `prefer_freshest` (default False -> unchanged first-match-wins) picks the
    concept whose series runs latest instead of the first one with any rows.

    Opt-in rather than the default because the concept ORDER encodes priority,
    not just alternatives: the operating-income list is tiered by meaning (a
    true `OperatingIncomeLoss` ahead of an EBT proxy), and `_which_concept_matched`
    reads that order to decide whether the interest add-back fires. A fresher
    EBT is not a better operating income.

    Revenue is the opposite case — its concepts are alternative TAGS for the
    same quantity, and ASC 606 moved many filers from `Revenues` to
    `RevenueFromContractWithCustomer*` mid-history. First-match-wins then reads
    the abandoned tag forever: CMCSA's DCF was built on revenue ending
    2023-12-31 while 2025-12-31 sat in the same table under the newer tag.

    Returns at most `limit` rows, newest first, with **one row per fiscal period**.

    Phase 7.14b — when `anchor_date` is provided, restrict to filings where
    `filed <= anchor_date` for point-in-time backtest queries. `filed IS NULL`
    rows are excluded from PIT results (can't prove they were visible).

    Vintage de-duplication: `company_facts` is append-only and stores each fiscal
    period 2-3 times (the original filing plus comparatives restated in later
    filings). A plain `LIMIT n` therefore returns *repeated* period_ends, and the
    callers treat consecutive rows as consecutive years — so a 6-row fetch could
    cover two fiscal years and be annualised over a fake five-year span. The
    duplicates also inject 0%-growth steps that understate `rev_std_dev` and
    double-count periods in the margin average. We over-fetch, order by
    (period_end DESC, filed DESC) preferring rows whose vintage is known, and keep
    the latest-filed value per period. Mirrors the audited eval-layer
    implementation (`app/evals/v4_fundamental_anchor_validation._fact_series`).

    period_end is normalised to `YYYY-MM-DD` so series for different concepts can
    be joined by key (callers do `oi_values.get(pe)` against the revenue series);
    without normalisation a date and a timestamp for the same period would miss.
    """
    sym = symbol.upper()
    anchor_clause = " AND filed IS NOT NULL AND filed <= :anchor" if anchor_date else ""
    # Vintage-aware ordering first; fall back to period-only ordering for schemas
    # without a `filed` column (some legacy/test databases). The de-duplication
    # below is the load-bearing part and applies either way — only the choice of
    # *which* vintage wins depends on `filed`.
    order_variants = (
        "period_end DESC, (filed IS NULL) ASC, filed DESC",
        "period_end DESC",
    )
    candidates: list[list[tuple[str, float]]] = []
    for concept in concepts:
        for order_by in order_variants:
            try:
                # Over-fetch: the surplus is consumed by same-period vintages.
                params: dict = {"sym": sym, "concept": concept, "fp": fp,
                                "lim": max(1, limit) * 4}
                if anchor_date:
                    params["anchor"] = anchor_date
                rows = _safe_execute(conn, f"""
                    SELECT period_end, value FROM company_facts
                    WHERE symbol = :sym AND concept = :concept AND fp = :fp
                      AND unit IN ('USD', 'shares', 'pure')
                      AND value IS NOT NULL
                      {anchor_clause}
                    ORDER BY {order_by}
                    LIMIT :lim
                """, params).fetchall()
            except Exception as e:
                log.debug("_fetch_concept(%s, %s) order=%r failed: %s",
                          sym, concept, order_by, e)
                continue  # try the next ordering, then the next concept

            if not rows:
                break  # concept has no rows at all; ordering won't change that
            # rows are period_end DESC, then known-vintage first, then filed DESC
            # -> the first row seen per period is the latest-filed value.
            seen: set[str] = set()
            out: list[tuple[str, float]] = []
            for r in rows:
                pe = str(r[0])[:10]
                if pe in seen:
                    continue
                seen.add(pe)
                out.append((pe, float(r[1])))
                if len(out) >= limit:
                    break
            if out:
                if not prefer_freshest:
                    return out
                candidates.append(out)
            break
    if candidates:
        # Latest period wins; ties keep the earlier (higher-priority) concept.
        return max(candidates, key=lambda rows: rows[0][0])
    return []


def _da_with_amortization(sym: str, conn, anchor_date: str | None = None) -> list[tuple[str, float]]:
    """D&A for the EBITDA margin. A filer that tags only bare `Depreciation`
    (AVGO, MSFT) carries its amortization of acquired intangibles in a separate
    concept; AVGO's is 12.6% of revenue (VMware), a non-cash charge the kernel
    was pricing as cash (2026-09-13, register 76). When the resolved D&A concept
    is the bare one, `AmortizationOfIntangibleAssets` is added per period."""
    da_series = _fetch_concept(sym, conn, _CONCEPT_MAP["d_and_a"], anchor_date=anchor_date)
    try:
        matched = _which_concept_matched(sym, conn, _CONCEPT_MAP["d_and_a"], anchor_date=anchor_date)
        if matched != "Depreciation" or not da_series:
            return da_series
        am = dict(_fetch_concept(sym, conn, ["AmortizationOfIntangibleAssets"], anchor_date=anchor_date))
        if not am:
            return da_series
        return [(pe, v + float(am.get(pe) or 0.0)) for pe, v in da_series]
    except Exception:
        return da_series


def _cash_tax_rate(paid_series: list[tuple[str, float]], ebt_series: list[tuple[str, float]], years: int = 3) -> float | None:
    """The cash tax rate the filer actually paid: the median over the last
    `years` fiscal years of income taxes paid over pre-tax income, years with
    a loss skipped. None when fewer than two years can be read. Bounded to
    2%..45% so a refund year or a one-off settlement is not the rate."""
    paid = {pe: abs(float(v)) for pe, v in (paid_series or []) if v is not None}
    ebt = {pe: float(v) for pe, v in (ebt_series or []) if v is not None}
    common = sorted(set(paid) & set(ebt), reverse=True)[:years]
    rates = [paid[pe] / ebt[pe] for pe in common if ebt[pe] > 0]
    if len(rates) < 2:
        return None
    rates.sort()
    mid = rates[len(rates) // 2] if len(rates) % 2 else 0.5 * (rates[len(rates) // 2 - 1] + rates[len(rates) // 2])
    return _clamp(mid, 0.02, 0.45)


def _filed_share_drift(diluted_series: list[tuple[str, float]], max_steps: int = 3) -> float | None:
    """The diluted share count's yearly drift: the median of the last yearly
    steps, a step beyond 40% either way skipped as a split the facts never
    restated (NVDA and AVGO 10:1 in 2024). None with fewer than one usable step."""
    ser = [(pe, float(v)) for pe, v in (diluted_series or []) if v]
    steps = []
    for (pe_n, v_n), (pe_o, v_o) in zip(ser, ser[1:]):
        if v_o > 0:
            chg = v_n / v_o - 1.0
            if abs(chg) <= 0.40:
                steps.append(chg)
        if len(steps) >= max_steps:
            break
    if not steps:
        return None
    steps.sort()
    n = len(steps)
    return steps[n // 2] if n % 2 else 0.5 * (steps[n // 2 - 1] + steps[n // 2])


def _margin_ceiling(historical: dict) -> float:
    """The EBITDA-margin ceiling for the projection: a flat 60% (the old rule),
    or, when DCF_MARGIN_CEILING_FROM_HISTORY is on, the filer's own best year
    plus five points, never below 60% nor above 85%."""
    if not DCF_MARGIN_CEILING_FROM_HISTORY_ENABLED:
        return _MARGIN_CEILING_DEFAULT
    m = historical.get("ebitda_margin_max")
    try:
        return _clamp(max(_MARGIN_CEILING_DEFAULT, float(m) + 0.05), _MARGIN_CEILING_DEFAULT, 0.85) if m is not None else _MARGIN_CEILING_DEFAULT
    except (TypeError, ValueError):
        return _MARGIN_CEILING_DEFAULT


def _which_concept_matched(
    symbol: str,
    conn,
    concepts: list[str],
    fp: str = "FY",
    anchor_date: str | None = None,
) -> str | None:
    """Phase 7.9a — return the first concept in the priority list that has
    FY rows for the symbol, or None if nothing matches. Used by
    `_extract_historical` to detect when the OI fallback resolved to an
    EBT concept (Tier 2) vs. the primary `OperatingIncomeLoss` tag, so the
    interest-expense add-back logic knows whether to fire.

    Phase 7.14b — honours anchor_date for point-in-time backtest queries.
    """
    sym = symbol.upper()
    anchor_clause = " AND filed IS NOT NULL AND filed <= :anchor" if anchor_date else ""
    for concept in concepts:
        try:
            params: dict = {"sym": sym, "concept": concept, "fp": fp}
            if anchor_date:
                params["anchor"] = anchor_date
            row = _safe_execute(conn, f"""
                SELECT 1 FROM company_facts
                WHERE symbol = :sym AND concept = :concept AND fp = :fp
                  AND unit IN ('USD', 'shares', 'pure')
                  AND value IS NOT NULL
                  {anchor_clause}
                LIMIT 1
            """, params).fetchone()
            if row:
                return concept
        except Exception:
            continue
    return None


# Phase 7.9a — concepts treated as EBT (pre-tax income) fallbacks in the
# operating_income priority list. When _extract_historical resolves to one
# of these (instead of OperatingIncomeLoss), it adds back InterestExpense
# for non-financials to recover an EBIT proxy.
_OI_EBT_FALLBACK_CONCEPTS: set[str] = {
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
}


def _lookup_sector(symbol: str, conn) -> str | None:
    """Phase 7.9a — pull sector from screen_results for the EBT add-back
    logic. Financials (banks / insurance) treat interest expense as
    operating cost-of-funds; non-financials should add it back to recover
    EBIT from EBT."""
    try:
        row = _safe_execute(conn, """
            SELECT sector FROM screen_results
            WHERE symbol = :sym
            ORDER BY run_ts DESC LIMIT 1
        """, {"sym": symbol.upper()}).fetchone()
        if row and row[0]:
            return str(row[0])
    except Exception:
        pass
    return None


def _cagr(start: float, end: float, years: int) -> float | None:
    if years <= 0 or start <= 0 or end <= 0:
        return None
    return (end / start) ** (1.0 / years) - 1.0


def _has_any_company_facts(sym: str, conn) -> bool:
    try:
        row = _safe_execute(conn, "SELECT 1 FROM company_facts WHERE symbol = :sym LIMIT 1", {"sym": sym.upper()}).fetchone()
        return bool(row)
    except Exception:
        return False


def _extract_historical_from_fmp(symbol: str, conn) -> dict | None:
    """Fallback for truncated company_facts copies.

    FMP Ultimate's standardized statements are used only after the SEC/XBRL path
    cannot find three annual revenue years but the database clearly has a partial
    facts ingest for the symbol. That keeps synthetic empty DBs from making live
    calls while repairing ADRs such as TSM whose stored facts are truncated.
    """
    sym = symbol.upper()
    try:
        from ..integrations import fmp
        inc = fmp.get_income_statements(sym, limit=6) or []
        bal = fmp.get_balance_sheet_statements(sym, limit=6) or []
        cf = fmp.get_cash_flow_statements(sym, limit=6) or []
    except Exception as e:
        log.debug("_extract_historical_from_fmp(%s): %s", sym, e)
        return None
    by_bal = {str(r.get("date") or r.get("calendarYear") or "")[:10]: r for r in bal if isinstance(r, dict)}
    by_cf = {str(r.get("date") or r.get("calendarYear") or "")[:10]: r for r in cf if isinstance(r, dict)}

    def num(row: dict | None, *keys: str) -> float | None:
        if not isinstance(row, dict):
            return None
        for k in keys:
            v = row.get(k)
            if v is None:
                continue
            try:
                f = float(v)
                if f == f:
                    return f
            except (TypeError, ValueError):
                continue
        return None

    rows: list[dict] = []
    for r in inc:
        if not isinstance(r, dict):
            continue
        pe = str(r.get("date") or r.get("fiscalDateEnding") or r.get("calendarYear") or "")[:10]
        if not pe:
            continue
        rev = num(r, "revenue", "reportedRevenue")
        if not rev or rev <= 0:
            continue
        b = by_bal.get(pe) or by_bal.get(str(r.get("calendarYear") or ""))
        c = by_cf.get(pe) or by_cf.get(str(r.get("calendarYear") or ""))
        oi = num(r, "operatingIncome", "operatingIncomeLoss")
        da = num(c, "depreciationAndAmortization", "depreciationAndAmortizationExpense") or num(r, "depreciationAndAmortization")
        ebitda = num(r, "ebitda")
        if ebitda is None and oi is not None:
            ebitda = oi + abs(da or 0.0)
        rows.append({
            "period_end": pe,
            "revenue": rev,
            "ebitda": ebitda,
            "operating_income": oi,
            "da": abs(da) if da is not None else None,
            "capex": abs(num(c, "capitalExpenditure", "capitalExpenditures") or 0.0),
            "shares": num(r, "weightedAverageShsOutDil", "weightedAverageShsOut"),
            "tax": abs(num(r, "incomeTaxExpense", "taxProvision") or 0.0),
            "ebt": num(r, "incomeBeforeTax", "incomeBeforeTaxExpense"),
            "cash_tax": abs(num(c, "incomeTaxesPaid", "cashPaidForIncomeTaxes") or 0.0),
            "current_assets": num(b, "totalCurrentAssets"),
            "current_liabilities": num(b, "totalCurrentLiabilities"),
            "total_assets": num(b, "totalAssets"),
            "equity": num(b, "totalStockholdersEquity", "totalEquity", "totalEquityGrossMinorityInterest"),
            "debt": num(b, "totalDebt") or ((num(b, "shortTermDebt") or 0.0) + (num(b, "longTermDebt") or 0.0)),
            "cash": num(b, "cashAndCashEquivalents", "cashAndShortTermInvestments") or 0.0,
        })
    rows = sorted(rows, key=lambda r: r["period_end"], reverse=True)[:5]
    if len(rows) < 3:
        return None
    oldest = list(reversed(rows))
    rev_values = [float(r["revenue"]) for r in oldest]
    n_years = len(rev_values) - 1
    rev_cagr = _cagr(rev_values[0], rev_values[-1], n_years)
    growth = [(rev_values[i] - rev_values[i - 1]) / rev_values[i - 1] for i in range(1, len(rev_values)) if rev_values[i - 1] > 0]
    rev_std_dev = ((sum((g - sum(growth) / len(growth)) ** 2 for g in growth) / len(growth)) ** 0.5) if len(growth) >= 2 else 0.05
    margins = [float(r["ebitda"]) / float(r["revenue"]) for r in oldest if r.get("ebitda") is not None and r.get("revenue")]
    if len(margins) >= 3:
        weights = [1.0] * len(margins)
        weights[-1] = 3.0
        weights[-2] = 2.0
        ebitda_margin_avg = sum(m * w for m, w in zip(margins, weights)) / sum(weights)
    elif margins:
        ebitda_margin_avg = sum(margins) / len(margins)
    else:
        ebitda_margin_avg = None
    capex_pcts = [float(r["capex"]) / float(r["revenue"]) for r in oldest if r.get("capex") and r.get("revenue")]
    latest = rows[0]
    prior = rows[1] if len(rows) > 1 else None
    tax_rate = _DEFAULT_TAX_RATE
    if latest.get("ebt"):
        t = float(latest.get("tax") or 0.0) / abs(float(latest["ebt"]))
        if 0 < t < 0.60:
            tax_rate = t
    cash_tax_rate = None
    cash_tax_rates = []
    for r in rows[:3]:
        if r.get("ebt") and abs(float(r["ebt"])) > 0 and r.get("cash_tax") is not None:
            rate = float(r["cash_tax"]) / abs(float(r["ebt"]))
            if 0.02 <= rate <= 0.45:
                cash_tax_rates.append(rate)
    if len(cash_tax_rates) >= 2:
        cash_tax_rates.sort()
        cash_tax_rate = cash_tax_rates[len(cash_tax_rates) // 2]
    nwc_delta_pct = 0.02
    if prior and latest.get("current_assets") is not None and latest.get("current_liabilities") is not None \
            and prior.get("current_assets") is not None and prior.get("current_liabilities") is not None:
        nwc_now = float(latest["current_assets"]) - float(latest["current_liabilities"])
        nwc_prev = float(prior["current_assets"]) - float(prior["current_liabilities"])
        nwc_delta_pct = _clamp((nwc_now - nwc_prev) / float(latest["revenue"]), -0.05, 0.10)
    share_growth_annual = 0.0
    if prior and latest.get("shares") and prior.get("shares"):
        share_growth_annual = _clamp(float(latest["shares"]) / float(prior["shares"]) - 1.0, -0.05, 0.10)
    shares_outstanding = latest.get("shares")
    if not shares_outstanding:
        try:
            sr = _safe_execute(conn, """
                SELECT price, market_cap FROM screen_results
                WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1
            """, {"sym": sym}).fetchone()
            if sr and sr[0] and sr[1] and float(sr[0]) > 0:
                shares_outstanding = float(sr[1]) / float(sr[0])
        except Exception:
            shares_outstanding = None
    invested_capital = None
    if latest.get("equity") is not None:
        invested_capital = float(latest["equity"]) + float(latest.get("debt") or 0.0) - float(latest.get("cash") or 0.0)
    elif latest.get("total_assets") is not None and latest.get("current_liabilities") is not None:
        invested_capital = float(latest["total_assets"]) - float(latest["current_liabilities"])
    hist_roic = None
    if invested_capital and invested_capital > 0 and margins:
        da_latest = float(latest.get("da") or 0.0)
        ebit_latest = margins[-1] * float(latest["revenue"]) - da_latest
        hist_roic = _clamp((ebit_latest * (1.0 - tax_rate)) / invested_capital, -1.0, 2.0)
    return {
        "latest_revenue": float(latest["revenue"]),
        "rev_cagr_5y": rev_cagr,
        "ebitda_margin_avg": ebitda_margin_avg,
        "ebitda_margin_std_dev": ((sum((m - sum(margins) / len(margins)) ** 2 for m in margins) / len(margins)) ** 0.5) if len(margins) >= 2 else None,
        "ebitda_margin_latest": margins[-1] if margins else None,
        "ebitda_margin_trend": (margins[-1] - margins[0]) if len(margins) >= 2 else 0.0,
        "oi_source_concept": "fmp:operatingIncome",
        "oi_tier": "fmp_statement_fallback",
        "oi_ebt_add_back_fired": False,
        "capex_pct_rev_avg": sum(capex_pcts) / len(capex_pcts) if capex_pcts else 0.04,
        "nwc_delta_approx": nwc_delta_pct,
        "hist_roic": hist_roic,
        "invested_capital": invested_capital,
        "da_pct_rev": (float(latest.get("da") or 0.0) / float(latest["revenue"])) if latest.get("da") is not None else None,
        "sector": _lookup_sector(sym, conn),
        "effective_tax_rate": cash_tax_rate if (DCF_CASH_TAX_RATE_ENABLED and cash_tax_rate is not None) else tax_rate,
        "book_tax_rate": tax_rate,
        "cash_tax_rate": cash_tax_rate,
        "share_growth_annual": share_growth_annual,
        "filed_share_drift": share_growth_annual,
        "ebitda_margin_max": max(margins) if margins else None,
        "rev_std_dev": rev_std_dev,
        "shares_outstanding": shares_outstanding,
        "total_debt": float(latest.get("debt") or 0.0),
        "cash_and_equivalents": float(latest.get("cash") or 0.0),
        "years_available": n_years + 1,
        "data_quality": "fmp_statement_fallback",
    }


def _extract_historical(symbol: str, conn, anchor_date: str | None = None) -> dict | None:
    """
    Extract up to 5 most recent annual FY data points from company_facts.
    Returns None if fewer than 3 years of revenue data.

    Phase 7.14b — when `anchor_date` is provided, restricts to filings
    where `filed <= anchor_date` for point-in-time backtest queries.
    """
    sym = symbol.upper()

    # Revenue tags are same-meaning alternates and filers migrated between them,
    # so read whichever runs latest rather than whichever appears first.
    rev_series = _fetch_concept(sym, conn, _CONCEPT_MAP["revenue"],
                                anchor_date=anchor_date, prefer_freshest=True)
    if len(rev_series) < 3:
        if not rev_series and not anchor_date and _has_any_company_facts(sym, conn):
            fmp_hist = _extract_historical_from_fmp(sym, conn)
            if fmp_hist:
                return fmp_hist
        return None

    # Reverse to oldest-first for CAGR computation
    rev_series = list(reversed(rev_series[:5]))
    rev_values = [v for _, v in rev_series]
    n_years = len(rev_values) - 1
    rev_cagr = _cagr(rev_values[0], rev_values[-1], n_years)
    rev_growth_rates = []
    for i in range(1, len(rev_values)):
        if rev_values[i - 1] > 0:
            rev_growth_rates.append((rev_values[i] - rev_values[i - 1]) / rev_values[i - 1])
    rev_std_dev = float(
        (sum((g - sum(rev_growth_rates) / len(rev_growth_rates)) ** 2 for g in rev_growth_rates) / len(rev_growth_rates)) ** 0.5
    ) if len(rev_growth_rates) >= 2 else 0.05

    # Operating income + D&A → EBITDA
    oi_series = _fetch_concept(sym, conn, _CONCEPT_MAP["operating_income"], anchor_date=anchor_date)
    da_series = _da_with_amortization(sym, conn, anchor_date=anchor_date)
    oi_values = {pe: v for pe, v in oi_series}
    da_values = {pe: v for pe, v in da_series}

    # Phase 7.9a — detect whether the OI fetch resolved to an EBT fallback
    # (pharma / banks / energy filers that don't tag OperatingIncomeLoss).
    # When it does, we need to add back `InterestExpense` for non-financials
    # to recover EBIT from EBT. Financials (banks / insurance) treat
    # interest expense as operating cost of funds, so we leave their EBT
    # unchanged.
    resolved_oi = _which_concept_matched(sym, conn, _CONCEPT_MAP["operating_income"], anchor_date=anchor_date)
    _oi_is_ebt = resolved_oi in _OI_EBT_FALLBACK_CONCEPTS
    _interest_expense_values: dict[str, float] = {}
    _ebt_add_back_fired = False
    if _oi_is_ebt:
        sector = _lookup_sector(sym, conn)
        if sector != "Financial Services":
            ie_series = _fetch_concept(sym, conn, ["InterestExpense"], anchor_date=anchor_date)
            _interest_expense_values = {pe: v for pe, v in ie_series}
            _ebt_add_back_fired = bool(_interest_expense_values)

    ebitda_margins: list[float] = []
    for pe, rev in rev_series:
        oi = oi_values.get(pe)
        da = da_values.get(pe)
        if oi is not None and rev > 0:
            # EBT → EBIT add-back for non-financials where the resolved
            # OI concept is actually pre-tax income (not operating income).
            if _ebt_add_back_fired:
                ie = _interest_expense_values.get(pe) or 0.0
                oi = oi + ie
            ebitda = oi + (da or 0.0)
            ebitda_margins.append(ebitda / rev)

    # Recency-weighted margin: weight recent years 2x to handle profitability
    # inflections (e.g. UBER went from -20% to +15% margin in 3 years).
    # Simple average penalises companies that recently turned profitable.
    #
    # Phase 7.8c — when `ebitda_margins` is empty (usually because
    # `OperatingIncomeLoss` is untagged for this filer, e.g. PFE + JNJ
    # which use pharma-specific OI tags), return None rather than the
    # prior hardcoded 0.15 default. Returning None lets the calibrator
    # cleanly fall through to the next source (SEC XBRL facts lookup,
    # then Finnhub). The old 0.15 default silently anchored every
    # under-ingested name to a fake 15% EBITDA margin which is the
    # wrong answer for most mature companies.
    if len(ebitda_margins) >= 3:
        # ebitda_margins is oldest-first (matches rev_series)
        weights = [1.0] * len(ebitda_margins)
        weights[-1] = 3.0   # most recent year: 3x weight
        weights[-2] = 2.0   # second most recent: 2x weight
        total_w = sum(weights)
        ebitda_margin_avg = sum(m * w for m, w in zip(ebitda_margins, weights)) / total_w
    elif ebitda_margins:
        ebitda_margin_avg = sum(ebitda_margins) / len(ebitda_margins)
    else:
        ebitda_margin_avg = None
    ebitda_margin_trend = (ebitda_margins[-1] - ebitda_margins[0]) if len(ebitda_margins) >= 2 else 0.0
    # Dispersion of the company's OWN margin, alongside the revenue-growth
    # dispersion computed above. A sensitivity shock sized to one standard
    # deviation of the thing being shocked is defensible; a flat 10% of it is
    # only arbitrary in a way that happens to look tidy. None when there is not
    # enough history to have a spread — absent, never a made-up default.
    ebitda_margin_std_dev = (
        (sum((m - (sum(ebitda_margins) / len(ebitda_margins))) ** 2
             for m in ebitda_margins) / len(ebitda_margins)) ** 0.5
        if len(ebitda_margins) >= 2 else None
    )
    # Track latest margin separately for scenario starting point; None when no data.
    ebitda_margin_latest = ebitda_margins[-1] if ebitda_margins else None

    # Capex intensity
    capex_series = _fetch_concept(sym, conn, _CONCEPT_MAP["capex"], anchor_date=anchor_date)
    capex_values = {pe: abs(v) for pe, v in capex_series}  # capex is often negative in XBRL
    capex_pcts: list[float] = []
    for pe, rev in rev_series:
        cx = capex_values.get(pe)
        if cx is not None and rev > 0:
            capex_pcts.append(cx / rev)
    capex_pct_rev_avg = sum(capex_pcts) / len(capex_pcts) if capex_pcts else 0.04

    # Shares outstanding (most recent) — cross-validated against market data
    shares_series = _fetch_concept(sym, conn, _CONCEPT_MAP["shares_outstanding"], anchor_date=anchor_date)
    shares_outstanding = shares_series[0][1] if shares_series else None

    # P0: Cross-validate XBRL shares against implied shares (market_cap / price)
    # XBRL units can be in raw shares or thousands/millions, and the concept
    # CommonStockSharesOutstanding sometimes includes preferred shares.
    if shares_outstanding and conn:
        try:
            sr = _safe_execute(conn, """
                SELECT price, market_cap FROM screen_results
                WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1
            """, {"sym": sym}).fetchone()
            if sr and sr[0] and sr[1] and float(sr[0]) > 0:
                implied_shares = float(sr[1]) / float(sr[0])
                if implied_shares > 0:
                    ratio = shares_outstanding / implied_shares
                    if ratio > 3 or ratio < 0.33:
                        # Most mismatches are a power-of-ten UNITS error in the
                        # XBRL value (concept reported in thousands/millions, or
                        # the scale/decimals attribute wasn't applied — e.g. MCD
                        # 713 vs 834M). Snap the XBRL count to the nearest power
                        # of ten that matches implied; that recovers the true,
                        # full-precision share count instead of discarding it.
                        # Only fall back to implied when it's NOT a clean units
                        # error (genuine concept mismatch, e.g. multi-class).
                        import math
                        k = round(math.log10(implied_shares / shares_outstanding))
                        scaled = shares_outstanding * (10 ** k)
                        if 0.5 < (scaled / implied_shares) < 2.0:
                            log.debug(
                                "%s: rescaled XBRL shares %.0f -> %.0f (1e%+d units fix; implied %.0f)",
                                sym, shares_outstanding, scaled, k, implied_shares,
                            )
                            shares_outstanding = scaled
                        else:
                            log.debug(
                                "%s: XBRL shares (%.0f) vs implied (%.0f) ratio=%.2f — using implied",
                                sym, shares_outstanding, implied_shares, ratio,
                            )
                            shares_outstanding = implied_shares
        except Exception:
            pass
    # Fallback: some filers (notably certain tech names) don't tag a shares
    # concept in XBRL at all → shares_outstanding stays None and the per-share
    # bridge in _project_scenario collapses to null (breaking live DCF recalc /
    # sensitivity / build_forward_model). Derive shares from market data
    # (market_cap / price) so the valuation still resolves.
    elif not shares_outstanding and conn:
        try:
            sr = _safe_execute(conn, """
                SELECT price, market_cap FROM screen_results
                WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1
            """, {"sym": sym}).fetchone()
            if sr and sr[0] and sr[1] and float(sr[0]) > 0:
                implied_shares = float(sr[1]) / float(sr[0])
                if implied_shares > 0:
                    log.debug(
                        "%s: XBRL shares concept missing — using market-implied %.0f",
                        sym, implied_shares,
                    )
                    shares_outstanding = implied_shares
        except Exception:
            pass
    # Absolute ceiling: >50B shares is almost certainly a unit error
    if shares_outstanding and shares_outstanding > 50e9:
        log.warning("%s: shares %.0f > 50B — likely unit error, dividing by 1000", sym, shares_outstanding)
        shares_outstanding /= 1000

    # Net debt: total_debt - cash (for EV → equity bridge)
    debt_series = _fetch_concept(sym, conn, _CONCEPT_MAP["total_debt"], anchor_date=anchor_date)
    total_debt = debt_series[0][1] if debt_series else 0
    cash_series = _fetch_concept(sym, conn, _CONCEPT_MAP["cash_and_equivalents"], anchor_date=anchor_date)
    cash = cash_series[0][1] if cash_series else 0

    # Latest revenue
    latest_revenue = rev_values[-1]
    latest_pe = rev_series[-1][0]

    # --- Effective tax rate from actual filings ---
    tax_series = _fetch_concept(sym, conn, _CONCEPT_MAP["income_tax_expense"], anchor_date=anchor_date)
    ebt_series = _fetch_concept(sym, conn, _CONCEPT_MAP["income_before_tax"], anchor_date=anchor_date)
    effective_tax_rate = _DEFAULT_TAX_RATE  # fallback
    if tax_series and ebt_series:
        tax_val = tax_series[0][1]
        ebt_val = ebt_series[0][1]
        if ebt_val and abs(ebt_val) > 0:
            computed_rate = abs(tax_val) / abs(ebt_val)
            if 0.0 < computed_rate < 0.60:  # sanity: 0-60%
                effective_tax_rate = computed_rate
    book_tax_rate = effective_tax_rate
    cash_tax_rate = _cash_tax_rate(_fetch_concept(sym, conn, _CONCEPT_MAP["income_taxes_paid"], anchor_date=anchor_date), ebt_series)
    if DCF_CASH_TAX_RATE_ENABLED and cash_tax_rate is not None:
        effective_tax_rate = cash_tax_rate

    # --- Actual NWC delta from balance sheet ---
    ca_series = _fetch_concept(sym, conn, _CONCEPT_MAP["current_assets"], anchor_date=anchor_date)
    cl_series = _fetch_concept(sym, conn, _CONCEPT_MAP["current_liabilities"], anchor_date=anchor_date)
    # --- Phase 0 fix B: OPERATING working capital, not the balance-sheet subtotal
    # `AssetsCurrent - LiabilitiesCurrent` is not working capital. It includes CASH
    # (an investing balance, not an operating one) and SHORT-TERM DEBT (financing).
    # So a company accumulating cash, or paying down revolver debt, shows rising
    # "NWC" — and this feeds the projection as a PERMANENT per-year FCF drag on a
    # business that did nothing of the kind.
    #
    # MEASURED across ru:v2: 24.2% of 99 names sit at exactly 0.100 — the clamp
    # ceiling — and 38.4% exceed the inversion's own 0.05 clamp. A quarter of the
    # universe pinned to a bound is a defect signature, not a distribution.
    #
    # Operating NWC = (CurrentAssets - Cash) - (CurrentLiabilities - ShortTermDebt).
    # Short-term debt is optional: absent, only cash is stripped, which is still
    # strictly closer than the raw subtotal.
    #
    # ALSO fixed: a ONE-YEAR delta was used as the permanent rate, so a single
    # working-capital swing became the perpetual reinvestment assumption. Now the
    # MEDIAN of available year-over-year deltas — robust to one-off swings without
    # coupling reinvestment to growth (that is the separate reinvestment-identity
    # change, deliberately not bundled here so each stays attributable).
    #
    # Default OFF -> byte-identical.
    invested_capital: float | None = None  # hoisted: see UnboundLocalError note
    nwc_delta_pct = 0.02  # default conservative
    _nwc_fix = os.getenv("XE_NWC_OPERATING_ONLY", "0").lower() in ("1", "true", "yes")
    if _nwc_fix and latest_revenue > 0:
        cash_series = _fetch_concept(sym, conn, _CONCEPT_MAP["cash_and_equivalents"],
                                     anchor_date=anchor_date)
        std_series = _fetch_concept(sym, conn, _CONCEPT_MAP["short_term_debt"],
                                    anchor_date=anchor_date)
        _cash = {pe: v for pe, v in (cash_series or [])}
        _std = {pe: v for pe, v in (std_series or [])}

        def _op_nwc(idx):
            pe, ca = ca_series[idx]
            cl = dict(cl_series).get(pe)
            if cl is None:
                return None
            return (ca - _cash.get(pe, 0.0)) - (cl - _std.get(pe, 0.0))

        deltas = []
        for i in range(min(len(ca_series), 5) - 1):
            a, b = _op_nwc(i), _op_nwc(i + 1)
            if a is not None and b is not None:
                deltas.append((a - b) / latest_revenue)
        if deltas:
            deltas.sort()
            mid = deltas[len(deltas) // 2] if len(deltas) % 2 else \
                (deltas[len(deltas) // 2 - 1] + deltas[len(deltas) // 2]) / 2.0
            nwc_delta_pct = _clamp(mid, -0.05, 0.10)
        elif len(ca_series) >= 2 and len(cl_series) >= 2:
            nwc_delta_pct = _clamp(
                ((ca_series[0][1] - cl_series[0][1])
                 - (ca_series[1][1] - cl_series[1][1])) / latest_revenue, -0.05, 0.10)
    elif len(ca_series) >= 2 and len(cl_series) >= 2 and latest_revenue > 0:
        nwc_now = ca_series[0][1] - cl_series[0][1]
        nwc_prev = ca_series[1][1] - cl_series[1][1]
        delta_nwc = nwc_now - nwc_prev
        nwc_delta_pct = _clamp(delta_nwc / latest_revenue, -0.05, 0.10)

    # --- Share dilution trend (annual growth in diluted shares) ---
    diluted_series = _fetch_concept(sym, conn, _CONCEPT_MAP["diluted_shares"], anchor_date=anchor_date)
    share_growth_annual = 0.0  # default: no dilution
    if len(diluted_series) >= 2:
        latest_shares = diluted_series[0][1]
        prior_shares = diluted_series[1][1]
        if prior_shares > 0:
            share_growth_annual = _clamp(
                (latest_shares / prior_shares) - 1.0, -0.05, 0.10
            )
    # the drift of the period-end share count first (issuance net of buybacks); the
    # weighted diluted count steps when a loss-maker turns profitable (UBER 2023: the
    # anti-dilutive instruments enter the count), which is accounting, not issuance
    _so_series = _fetch_concept(sym, conn, _CONCEPT_MAP["shares_outstanding"], anchor_date=anchor_date)
    filed_share_drift = _filed_share_drift(_so_series) if len(_so_series) >= 3 else None
    if filed_share_drift is None:
        filed_share_drift = _filed_share_drift(diluted_series)
    if DCF_FILED_DILUTION_ENABLED and filed_share_drift is not None:
        share_growth_annual = _clamp(filed_share_drift, -0.05, 0.10)

    # --- Historical ROIC + D&A intensity (Phase 1B — reinvestment ↔ growth) ---
    # NOPAT = EBIT·(1−tax), EBIT = EBITDA(latest) − D&A(latest) using the
    # add-back-corrected latest EBITDA margin. Invested capital = book equity +
    # total debt − cash (Damodaran); fallback total_assets − current_liabilities.
    # Lets _project_scenario check whether assumed growth is fundable at the
    # historical ROIC (g ≈ ROIC × reinvestment rate). None when inputs are sparse.
    da_latest = da_values.get(latest_pe)
    da_pct_rev = (abs(da_latest) / latest_revenue) if (da_latest is not None and latest_revenue > 0) else None
    hist_roic: float | None = None
    if ebitda_margin_latest is not None and latest_revenue > 0:
        ebit_latest = ebitda_margin_latest * latest_revenue - (abs(da_latest) if da_latest is not None else 0.0)
        nopat_latest = ebit_latest * (1.0 - effective_tax_rate)
        eq_series = _fetch_concept(sym, conn, _CONCEPT_MAP["stockholders_equity"], anchor_date=anchor_date)
        book_equity = eq_series[0][1] if eq_series else None
        ta_series = _fetch_concept(sym, conn, _CONCEPT_MAP["total_assets"], anchor_date=anchor_date)
        total_assets_latest = ta_series[0][1] if ta_series else None
        cl_latest = cl_series[0][1] if cl_series else None
        if book_equity is not None:
            invested_capital = float(book_equity) + float(total_debt or 0) - float(cash or 0)
        elif total_assets_latest is not None and cl_latest is not None:
            invested_capital = float(total_assets_latest) - float(cl_latest)
        if invested_capital is not None and invested_capital > 0:
            hist_roic = _clamp(nopat_latest / invested_capital, -1.0, 2.0)

    return {
        "latest_revenue": latest_revenue,
        "rev_cagr_5y": rev_cagr,
        "ebitda_margin_avg": ebitda_margin_avg,
        "ebitda_margin_std_dev": ebitda_margin_std_dev,
        "ebitda_margin_latest": ebitda_margin_latest,
        "ebitda_margin_trend": ebitda_margin_trend,
        # Phase 7.9a — provenance of the operating income value. Set to
        # the actual resolved concept string (e.g. "OperatingIncomeLoss"
        # when filer tagged it, or the EBT fallback for pharma/banks/
        # energy). Downstream consumers (calibrator) can log which tier
        # fired for each symbol.
        "oi_source_concept": resolved_oi,
        "oi_tier": (
            "primary" if resolved_oi == "OperatingIncomeLoss"
            else "ebt_fallback" if resolved_oi in _OI_EBT_FALLBACK_CONCEPTS
            else "netincome_fallback" if resolved_oi
            else None
        ),
        "oi_ebt_add_back_fired": _ebt_add_back_fired,
        "capex_pct_rev_avg": capex_pct_rev_avg,
        "nwc_delta_approx": nwc_delta_pct,
        "hist_roic": hist_roic,
        # Exported for the reinvestment identity: growth costs CAPITAL, and
        # sales-to-capital (revenue / invested capital) is the conversion. It was
        # already computed here for hist_roic and simply never surfaced.
        "invested_capital": invested_capital,
        "da_pct_rev": da_pct_rev,
        "sector": _lookup_sector(sym, conn),
        "effective_tax_rate": effective_tax_rate,
        "book_tax_rate": book_tax_rate,
        "cash_tax_rate": cash_tax_rate,
        "share_growth_annual": share_growth_annual,
        "filed_share_drift": filed_share_drift,
        "ebitda_margin_max": (max(ebitda_margins) if ebitda_margins else None),
        "rev_std_dev": rev_std_dev,
        "shares_outstanding": shares_outstanding,
        "total_debt": total_debt,
        "cash_and_equivalents": cash,
        "years_available": n_years + 1,
        "data_quality": "full" if n_years >= 4 else "partial",
    }


# ---------------------------------------------------------------------------
# WACC
# ---------------------------------------------------------------------------

def _beta_from_db(symbol: str, conn) -> float | None:
    """
    Fetch beta from multiple sources in priority order:
    1. symbol_enrichment (FMP profile beta — regression-based, most accurate)
    2. screen_results beta column (screener-computed)
    3. screen_universe vol_1y proxy (vol / market_vol — least accurate)
    """
    sym = symbol.upper()

    # 1. FMP profile beta (regression-based, gold standard)
    try:
        row = _safe_execute(conn, """
            SELECT beta FROM symbol_enrichment
            WHERE symbol = :sym AND beta IS NOT NULL
            LIMIT 1
        """, {"sym": sym}).fetchone()
        if row and row[0] is not None:
            beta = float(row[0])
            if 0.1 < beta < 5.0:  # sanity check
                return _clamp(beta, 0.4, 2.0)
    except Exception:
        pass

    # 2. Screener beta
    try:
        row = _safe_execute(conn, """
            SELECT beta FROM screen_results
            WHERE symbol = :sym AND beta IS NOT NULL
            ORDER BY run_ts DESC LIMIT 1
        """, {"sym": sym}).fetchone()
        if row and row[0] is not None:
            beta = float(row[0])
            if 0.1 < beta < 5.0:
                return _clamp(beta, 0.4, 2.0)
    except Exception:
        pass

    # 3. Volatility proxy (least accurate — cap at 1.8 to prevent WACC blow-up)
    try:
        row = _safe_execute(conn, """
            SELECT vol_1y FROM screen_universe
            WHERE symbol = :sym
            LIMIT 1
        """, {"sym": sym}).fetchone()
        if row and row[0] is not None:
            vol = float(row[0])
            beta = vol / 0.18
            return _clamp(beta, 0.4, 1.8)  # tighter cap than regression beta
    except Exception as e:
        log.debug("_beta_from_db(%s) failed: %s", sym, e)
    return None


def _compute_wacc(
    symbol: str,
    conn,
    market_cap: float,
    assumptions: dict | None = None,
    historical: dict | None = None,
    after_tax_wacc: bool | None = None,
) -> dict:
    """Compute WACC for `symbol`.

    `assumptions` is an optional per-symbol calibrated row (see
    `assumption_calibrator.load_symbol_assumptions`). When present, any of
    `wacc_risk_free`, `wacc_beta`, or `wacc_cost_of_debt` can override the
    corresponding default. Unknown/missing keys fall back to module globals
    / DB-derived beta so the existing behaviour is bit-identical when
    `assumptions` is None.

    Phase 1A — capital-structure-weighted after-tax WACC. When
    `after_tax_wacc` (default: the DCF_AFTER_TAX_WACC_ENABLED flag) is on AND
    `historical` carries debt, the discount rate becomes
    `(E/V)·Re + (D/V)·Rd·(1−tax)` instead of cost-of-equity alone, so unlevered
    FCFF isn't discounted at a levered equity rate (which systematically
    undervalues debt-bearing names). Gross debt weighting (D = max(total_debt,0))
    avoids a negative weight on net-cash names. Default OFF → `wacc` equals the
    prior cost-of-equity value exactly; the extra return keys are additive.
    """
    a = assumptions or {}
    h = historical or {}
    if after_tax_wacc is None:
        after_tax_wacc = DCF_AFTER_TAX_WACC_ENABLED

    risk_free = a.get("wacc_risk_free") if a.get("wacc_risk_free") is not None else WACC_RISK_FREE
    # Damodaran-aligned daily-computed implied ERP. Falls back to the
    # WACC_ERP module constant when the equity_risk_premium table is empty
    # (boot/first-deploy) or stale (>14d). See audit at
    # ~/Desktop/dawo-dcf-vs-damodaran.md and the equity_risk_premium engine.
    try:
        from .equity_risk_premium import get_erp_with_fallback
        erp = get_erp_with_fallback(region="us")
    except Exception:
        erp = WACC_ERP

    # 2026-05-18 — Macro overlay (region-aware as of PR 1 global coverage).
    # Looks up the symbol's country → picks the regional RFR + ERP series
    # → reads the live value from macro_panel. US is the fallback for
    # unmapped countries so non-US ADRs / OTC tickers don't regress.
    # Only fires when MACRO_OVERLAY_ENABLED is on AND the caller didn't
    # supply an explicit `wacc_risk_free` (which still wins).
    try:
        from ..core.config import settings as _settings
        if _settings.MACRO_OVERLAY_ENABLED and a.get("wacc_risk_free") is None:
            from .macro_panel import (
                get_latest_panel,
                rfr_indicator_for_region,
                erp_indicator_for_region,
            )
            # Resolve the symbol's country. Best-effort — failure falls
            # back to US.
            country = None
            try:
                from .symbol_enrichment import get_enriched_symbols
                enr = get_enriched_symbols([symbol]) or {}
                country = (enr.get(symbol) or {}).get("country")
            except Exception:
                country = None
            panel = get_latest_panel(conn)
            rfr_key = rfr_indicator_for_region(country)
            erp_key = erp_indicator_for_region(country)
            live_rfr = panel.get(rfr_key)
            # Bond yields stored as % (e.g. 4.47, 3.85). Relaxed band so
            # JGB (low) and EM yields (high) fit; clamp downstream.
            if live_rfr is not None and 0.1 < float(live_rfr) < 12.0:
                risk_free = float(live_rfr) / 100.0
            hy_oas = panel.get(erp_key)
            # ERP ≈ 3% base + HY-OAS / 4 (empirical proxy: tighter spreads
            # → lower ERP, widening spreads → higher ERP). Clamp 4–10%.
            if hy_oas is not None and 0.5 < float(hy_oas) < 15.0:
                erp = max(0.04, min(0.10, 0.03 + float(hy_oas) / 4.0 / 100.0))
    except Exception:
        pass  # fall through to env-driven defaults

    # T2 (2026-07-05 PIT leakage fix): explicit ERP override via
    # `assumptions["wacc_erp"]` — set ONLY by the anchored backtest path
    # (expectations prior_assembler reads an as-of equity_risk_premium row).
    # Calibrated live assumption rows never carry this key, so the live path
    # is byte-identical when absent. Applied AFTER the macro overlay so an
    # anchored ERP always wins over any current-data source.
    if a.get("wacc_erp") is not None:
        try:
            erp = float(a["wacc_erp"])
        except (TypeError, ValueError):
            pass

    # Prefer the calibrated beta when present; otherwise prefer the live
    # Damodaran-style regression β from symbol_beta table (audit fix #3),
    # then the legacy DB-derived volatility proxy, then 1.0.
    beta = a.get("wacc_beta")
    if beta is None:
        try:
            from .symbol_beta import latest_levered_beta
            beta = latest_levered_beta(symbol, region="us", max_age_days=45)
        except Exception:
            beta = None
    if beta is None:
        beta = _beta_from_db(symbol, conn) or 1.0

    if market_cap < 2e9:
        size_premium = 0.015
    elif market_cap < 10e9:
        size_premium = 0.0075
    else:
        size_premium = 0.0

    cost_of_equity = risk_free + beta * erp + size_premium

    # Phase 1A — capital-structure-weighted after-tax WACC (gated, default OFF).
    # Flag-off path keeps wacc == cost-of-equity, bit-identical to before.
    wacc_method = "cost_of_equity"
    cost_of_debt_used: float | None = None
    debt_weight = 0.0
    equity_weight = 1.0
    wacc = cost_of_equity
    if after_tax_wacc and market_cap and market_cap > 0:
        debt = max(float(h.get("total_debt") or 0.0), 0.0)  # gross debt → no negative weight (net-cash)
        if debt > 0:
            equity = float(market_cap)
            v = equity + debt
            # Cost of debt: calibrated → sector spread + rf → rf + 200 bps.
            rd = a.get("wacc_cost_of_debt")
            if rd is None:
                try:
                    from .assumption_calibrator import _sector_cost_of_debt
                    rd = _sector_cost_of_debt(_lookup_sector(symbol, conn)) + risk_free
                except Exception:
                    rd = None
            if rd is None:
                rd = risk_free + 0.02
            rd = _clamp(float(rd), risk_free, 0.15)  # debt can't cost < rf or be absurd
            tax = h.get("effective_tax_rate")
            tax = _clamp(float(tax) if tax is not None else _DEFAULT_TAX_RATE, 0.0, 0.60)
            equity_weight = equity / v
            debt_weight = debt / v
            wacc = equity_weight * cost_of_equity + debt_weight * rd * (1.0 - tax)
            wacc_method = "after_tax"
            cost_of_debt_used = rd

    # Utility-safety (2026-06-13): on the after-tax (levered) path, drop the
    # floor from 7%→6%. A low-beta, debt-heavy regulated name (utility/REIT)
    # legitimately discounts below 7%, and the prior 0.07 clamp erased the very
    # after-tax benefit meant to re-rate these names up (SO/DUK raw WACC ~5.9%
    # was being clamped to 7%). The cost-of-equity path keeps the 0.07 floor, so
    # the flag-off behaviour is bit-identical.
    _wacc_floor = 0.06 if after_tax_wacc else 0.07
    wacc = _clamp(wacc, _wacc_floor, 0.15)  # cap held at 0.15

    return {
        "wacc": wacc,
        "cost_of_equity": round(cost_of_equity, 6),
        "wacc_method": wacc_method,
        "beta": beta,
        "risk_free": risk_free,
        "erp": erp,
        "size_premium": size_premium,
        "cost_of_debt": a.get("wacc_cost_of_debt"),  # None when uncalibrated
        "cost_of_debt_used": cost_of_debt_used,
        "debt_weight": round(debt_weight, 4),
        "equity_weight": round(equity_weight, 4),
    }


# ---------------------------------------------------------------------------
# Scenario projection
# ---------------------------------------------------------------------------

# Growth caps, lifted to module scope (2026-09-01) so a caller can NAME the
# bound a sensitivity ran into rather than inferring one from a price that
# did not move. Values unchanged; `_project_scenario` still reads these.
GROWTH_CAPS = {
    "bull": (-0.05, 0.55),   # Bull: up to 55% (NVDA grew 126%)
    "base": (-0.10, 0.40),   # Base: up to 40% (AMD grew 43%)
    # Phase 7.3: floor tightened from -0.25 to -0.12. The old -25% floor
    # modeled a near-bankruptcy scenario (5-year revenue collapse of
    # ~76%), which is structurally wrong for most coverage. The
    # calibrator's evidence-based `growth_bear` now floors at -0.10;
    # we leave 2pp headroom here for explicit agent overrides.
    "bear": (-0.12, 0.20),
}


def _project_scenario(
    historical: dict,
    scenario: str,
    consensus_anchor: dict | None,
    wacc: float,
    assumptions: dict | None = None,
    wacc_curve_bps: list[int] | None = None,
    risk_free: float | None = None,
    margin_curve_bps: list[int] | None = None,
    reinvest_roic: bool | None = None,
    reinvest_scale: bool | None = None,
    growth_path: list[float] | None = None,
    margin_path: list[float] | None = None,
    growth_path_v2: bool | None = None,
    midyear: bool | None = None,
    normalized_terminal_margin: bool | None = None,
    sector_exit_multiple: bool | None = None,
    *,
    return_projection: bool = False,
) -> dict:
    """
    Pure function. Projects 5-year DCF for one scenario.
    Returns full scenario dict matching the schema or raises ValueError.

    `assumptions` is an optional per-symbol calibrated row (see
    `assumption_calibrator`). When present, recognised keys override the
    scenario's defaults:
      - `growth_base` / `growth_bull` / `growth_bear` → sets `rev_cagr`
        directly for the matching scenario, bypassing the hist-vs-consensus
        blend
      - `margin_y5`    → anchors terminal margin (linear interp from start)
      - `exit_multiple` → replaces the 18×/14× high-growth-vs-mature default
      - `terminal_growth` → replaces the tiered Gordon-growth default
    Unrecognised keys are ignored. When `assumptions` is None the function
    is bit-identical to its pre-calibration behaviour.

    Phase 6.1e — WACC term structure: `wacc_curve_bps` is an optional per-year
    risk premium in basis points applied on top of the base `wacc` parameter
    (which may itself already include a flat scalar premium). Length must be
    >= n_years; shorter curves are padded with the final value, longer curves
    are truncated. Each entry is clamped to [-300, +300] bps. The terminal
    discount uses the curve's final year value. When None, behavior is
    bit-identical to the pre-Phase-6.1e implementation.
    """
    a = assumptions or {}
    # Phase 1B — reinvestment ↔ growth (ROIC). reinvest_roic gates the
    # consistency FLAG (no IV change); reinvest_scale gates growth-scaled
    # reinvestment (changes FCF). Both default to their module flags so the
    # harness can A/B in one process. ROIC: calibrated roic_target, else the
    # filing-derived hist_roic. D&A intensity falls back to capex intensity.
    if reinvest_roic is None:
        reinvest_roic = DCF_REINVESTMENT_ROIC_ENABLED
    if reinvest_scale is None:
        reinvest_scale = DCF_REINVESTMENT_ROIC_SCALE_ENABLED
    # Phase 2 — growth-path v2 (per-year array honored + continuous fade from
    # year 1 + smooth horizon), mid-year discounting, normalized terminal margin.
    if growth_path_v2 is None:
        growth_path_v2 = DCF_GROWTH_PATH_V2_ENABLED
    if midyear is None:
        midyear = DCF_MIDYEAR_DISCOUNTING_ENABLED
    if normalized_terminal_margin is None:
        normalized_terminal_margin = DCF_NORMALIZED_TERMINAL_MARGIN_ENABLED
    if sector_exit_multiple is None:
        sector_exit_multiple = DCF_SECTOR_EXIT_MULTIPLE_ENABLED
    _roic = a.get("roic_target")
    if _roic is None:
        _roic = historical.get("hist_roic")
    _roic = float(_roic) if _roic is not None else None
    hist_cagr = historical.get("rev_cagr_5y") or 0.05
    std_dev = historical.get("rev_std_dev") or 0.05
    margin_avg = historical.get("ebitda_margin_avg") or 0.15
    margin_latest = historical.get("ebitda_margin_latest") or margin_avg
    margin_trend = historical.get("ebitda_margin_trend") or 0.0
    # User/calibrator overrides take precedence over the historical defaults
    # (full-numeric DCF editability). Each falls through to history when absent,
    # so flag-off / no-override behavior is bit-identical. Explicit None checks
    # (not `or`) so a deliberate 0 — e.g. tax_rate=0 — is honored.
    capex_pct = a["capex_pct"] if a.get("capex_pct") is not None else (historical.get("capex_pct_rev_avg") or 0.04)
    nwc_pct = a["nwc_pct"] if a.get("nwc_pct") is not None else (historical.get("nwc_delta_approx") or 0.02)
    tax_rate = a["tax_rate"] if a.get("tax_rate") is not None else (historical.get("effective_tax_rate") or _DEFAULT_TAX_RATE)
    share_growth = historical.get("share_growth_annual") or 0.0
    rev0 = historical.get("latest_revenue") or 1.0
    shares = a["diluted_shares"] if a.get("diluted_shares") is not None else historical.get("shares_outstanding")
    # A user-supplied diluted share count is the as-is terminal count — do not
    # re-inflate it by projected dilution (that compounding is for the historical
    # base count only).
    if a.get("diluted_shares") is not None:
        share_growth = 0.0

    # Use latest margin as starting point if materially different from average.
    # This handles companies with profitability inflections (e.g. high-growth
    # that recently turned profitable) — the average drags in loss years.
    # For mature companies where latest ≈ avg, this makes no difference.
    margin_base = max(margin_latest, margin_avg) if margin_trend > 0.02 else margin_avg

    # Consensus NTM growth anchor
    ntm_rev_est = (consensus_anchor or {}).get("ntm_rev_est")
    consensus_cagr: float | None = None
    if ntm_rev_est and rev0 > 0:
        consensus_cagr = max(-0.10, min(0.40, ntm_rev_est / rev0 - 1.0))

    # Effective base growth rate for this company (scenario-independent).
    # Used for terminal growth tiering and projection horizon — these reflect
    # the company's structural growth profile, not the scenario assumption.
    effective_base_cagr = consensus_cagr if consensus_cagr is not None else hist_cagr * 0.9
    effective_base_cagr = _clamp(effective_base_cagr, -0.10, 0.40)

    # Scenario-specific overrides
    if scenario == "base":
        rev_cagr = effective_base_cagr
        # Calibrated margin anchor — when the calibrator has written both
        # `margin_start` and `margin_y5`, solve for the implied per-year
        # delta. Applies only to the base scenario; bull/bear keep their
        # archetype deltas (+/-100 bps/yr) because those encode the scenario's
        # operating assumption, not a calibrated projection.
        _cal_margin_start = a.get("margin_start")
        _cal_margin_y5 = a.get("margin_y5")
        if _cal_margin_start is not None and _cal_margin_y5 is not None:
            margin_base = float(_cal_margin_start)
            # Linear interp to the calibrated y5 target; clamped in the
            # projection loop by the bear_margin_floor / 0.60 ceiling.
            margin_delta_per_yr = (float(_cal_margin_y5) - float(_cal_margin_start)) / 5.0
            margin_delta_per_yr = _clamp(margin_delta_per_yr, -0.02, 0.02)
        elif margin_trend > 0.03:
            # Allow margin expansion when trend is materially positive.
            # Captures companies like UBER where margins are expanding rapidly.
            margin_delta_per_yr = min(margin_trend * 0.3, 0.01)  # ~100bps/yr max
        else:
            margin_delta_per_yr = 0.0
        margin_start = margin_base
    elif scenario == "bull":
        # Bull uses the higher of historical + upside or consensus + upside
        # to avoid bull < base when consensus is materially above historical.
        bull_from_hist = hist_cagr + std_dev
        bull_from_consensus = (consensus_cagr + std_dev * 0.5) if consensus_cagr is not None else -1
        rev_cagr = max(bull_from_hist, bull_from_consensus)
        margin_delta_per_yr = 0.01  # +100bps/yr
        # Bull starts with +100bps margin advantage (better execution/mix)
        margin_start = margin_base + 0.01
    elif scenario == "bear":
        rev_cagr = max(hist_cagr - std_dev, -0.05)
        margin_delta_per_yr = -0.01  # -100bps/yr archetype
        # Bear starts at weighted avg minus 100bps (competitive pressure/execution risk)
        margin_start = margin_avg - 0.01
        # Phase 7.3: calibrated margin_y5_bear overrides the archetype's
        # blanket -100 bps/yr with a sector-calibrated 5-year end margin.
        # When present, start from margin_latest (not the 5y average) so
        # companies with recently-expanded margins don't get penalised by
        # reverting to older, lower numbers. Interpolate to margin_y5_bear.
        _cal_margin_y5_bear = a.get("margin_y5_bear")
        if _cal_margin_y5_bear is not None:
            try:
                _tgt = float(_cal_margin_y5_bear)
                # Bear's starting margin = latest margin minus a 100 bps
                # "first-year compression" that reflects the immediate hit
                # from the bear scenario playing out. Floor at _tgt so we
                # don't START below the calibrated 5-year bear end margin.
                margin_start = max(margin_latest - 0.01, _tgt)
                margin_delta_per_yr = (_tgt - margin_start) / 5.0
                # Bear must compress (never expand) — clamp to [-0.03, 0].
                margin_delta_per_yr = _clamp(margin_delta_per_yr, -0.03, 0.0)
            except (TypeError, ValueError):
                pass
    else:
        raise ValueError(f"Unknown scenario: {scenario}")

    # Calibrated growth override — when the assumption_calibrator has written
    # a per-symbol row, use it verbatim for the matching scenario. Still
    # clamped by _GROWTH_CAPS below to keep out of physically impossible
    # territory (the calibrator already clamps tighter than these caps, so
    # this is belt-and-braces only).
    _calibrated_g = None
    if scenario == "base":
        _calibrated_g = a.get("growth_base")
    elif scenario == "bull":
        _calibrated_g = a.get("growth_bull")
    elif scenario == "bear":
        _calibrated_g = a.get("growth_bear")
    if _calibrated_g is not None:
        rev_cagr = float(_calibrated_g)

    # Cap growth rates to sane ranges — scenario-dependent caps
    # Bull can go higher to differentiate from base for high-growth companies
    _GROWTH_CAPS = GROWTH_CAPS
    _lo, _hi = _GROWTH_CAPS.get(scenario, (-0.10, 0.40))
    rev_cagr = _clamp(rev_cagr, _lo, _hi)

    # --- Tiered terminal growth ---
    # Uses the effective base CAGR (same for all scenarios) because terminal
    # growth represents the long-term steady state — all scenarios converge
    # to the same terminal growth regardless of near-term assumptions.
    if a.get("terminal_growth") is not None:
        # Calibrated override — clamped to [0, 0.05] to keep Gordon Growth
        # from exploding under optimistic inputs.
        tg = _clamp(float(a["terminal_growth"]), 0.0, 0.05)
    elif effective_base_cagr > 0.20:
        tg = 0.045   # High growth → 4.5% terminal (below nominal GDP ~5%)
    elif effective_base_cagr > 0.10:
        tg = 0.035   # Moderate growth → 3.5%
    elif effective_base_cagr > 0.0:
        tg = 0.025   # Stable → 2.5% (GDP-like)
    else:
        tg = 0.015   # Declining → 1.5%

    # --- Determine projection horizon ---
    # High-growth companies need a longer explicit forecast to capture
    # the high-growth phase before it fades to terminal rate. 5 years is
    # too short — most of the value is in the terminal, which overly
    # penalises companies that haven't yet reached steady-state margins.
    is_high_growth = effective_base_cagr > 0.15
    if growth_path_v2:
        # Smooth horizon: 5y at/below 10% growth, gliding to 10y at high growth —
        # removes the hard 5/10 cliff at 15%. (is_high_growth still drives the
        # terminal-value blend + exit-multiple default below.)
        n_years = int(round(_clamp(5.0 + 50.0 * max(0.0, effective_base_cagr - 0.10), 5.0, 10.0)))
    else:
        n_years = 10 if is_high_growth else 5

    # Floor on terminal margin: even in bear case, at-scale businesses maintain
    # some minimum margin. This prevents nonsensical negative FCF → negative
    # equity for companies with structurally positive unit economics.
    # FCF = EBITDA*(1-tax) - capex - NWC.  For FCF ≥ 0:
    #   margin ≥ (capex + nwc) / (1 - tax)  + small buffer
    # Bear floor: max(5%, (capex+nwc)/(1-tax) + 2%) — must cover reinvestment after tax.
    if scenario == "bear":
        reinvestment_floor = (capex_pct + nwc_pct) / max(1.0 - tax_rate, 0.5) + 0.02
        bear_margin_floor = max(0.05, reinvestment_floor)
    else:
        bear_margin_floor = 0.01
    margin_ceiling = _margin_ceiling(historical)

    # Phase 6.1e — normalise the WACC curve to [n_years] entries, clamped
    # to [-300, +300] bps. None → no per-year adjustment (premium=0 for all
    # years), which is bit-identical to the pre-curve behaviour.
    def _wacc_at(t: int) -> float:
        """Return the discount rate to apply at year t (1-indexed)."""
        if not wacc_curve_bps:
            return wacc
        idx = min(t - 1, len(wacc_curve_bps) - 1)
        try:
            bps = float(wacc_curve_bps[idx])
        except (TypeError, ValueError):
            bps = 0.0
        bps = max(-300.0, min(300.0, bps))
        return wacc + bps / 10000.0

    def _growth_at(t: int) -> float:
        """Revenue growth for year t. v2: honor an explicit per-year array, else
        glide continuously from rev_cagr (yr1) toward terminal tg across the
        horizon. Legacy: flat, with the high-growth yr6-10 linear fade."""
        if growth_path and t <= len(growth_path):
            try:
                return float(growth_path[t - 1])
            except (TypeError, ValueError):
                pass
        if growth_path_v2:
            if n_years <= 1:
                return rev_cagr
            frac = (t - 1) / (n_years - 1)  # 0 at yr1 → 1 at yrN
            return rev_cagr * (1.0 - frac) + tg * frac
        if is_high_growth and t > 5:
            fade = (t - 5) / 5  # 0.2 … 1.0
            return rev_cagr * (1 - fade) + tg * fade
        return rev_cagr

    def _disc_exp(t: float) -> float:
        """Discount exponent — mid-year convention (t−0.5) when enabled."""
        return (t - 0.5) if midyear else t

    # N-year FCF projection (5yr for mature, 10yr for high-growth)
    fcf_list: list[float] = []
    pv_fcfs = 0.0
    # Per-year rows for the full-model spreadsheet export — populated ONLY when
    # return_projection=True. The flag-off path is byte-identical (this list
    # stays empty and the `_projection` key is never added to the result).
    _proj_years: list[dict] = []
    revenue_t = rev0
    margin_t = margin_start

    # D5 (2026-05-21) — Transient-shock margin curve. Optional per-year
    # margin override in basis points. When set, year-t margin is the
    # baseline trajectory PLUS curve[t-1] bps. Length < n_years is
    # padded with 0 (NOT the final value, since the curve represents a
    # *transient* shock by default — values implicitly decay back to
    # the baseline trajectory once the curve runs out). Each entry is
    # clamped to ±1000 bps for safety.
    def _margin_curve_bps(t_year: int) -> float:
        if not margin_curve_bps:
            return 0.0
        idx = t_year - 1
        if idx >= len(margin_curve_bps):
            return 0.0  # past the curve, no adjustment
        try:
            bps = float(margin_curve_bps[idx])
        except Exception:
            return 0.0
        return max(-1000.0, min(1000.0, bps))

    for t in range(1, n_years + 1):
        growth_t = _growth_at(t)
        revenue_t = revenue_t * (1.0 + growth_t)
        # Absolute per-year margin override (margin_path) takes precedence over
        # the baseline trajectory; else advance the trajectory as before.
        if margin_path and t <= len(margin_path) and margin_path[t - 1] is not None:
            margin_t = float(margin_path[t - 1])
        else:
            margin_t = margin_t + margin_delta_per_yr
        # Apply transient-shock curve on top of the baseline trajectory.
        margin_t = margin_t + _margin_curve_bps(t) / 10000.0
        margin_t = _clamp(margin_t, bear_margin_floor, margin_ceiling)
        ebitda_t = revenue_t * margin_t
        if reinvest_scale and _roic and _roic > 0:
            # Phase 1B tier 2 — reinvestment sized to fund growth_t at ROIC:
            # b = g/ROIC of NOPAT (Damodaran), floored at maintenance capex and
            # capped at 200% of NOPAT so a hyper-growth assumption can't blow up.
            _da = historical.get("da_pct_rev")
            _da = _da if _da is not None else capex_pct
            nopat_t = max((ebitda_t - revenue_t * _da) * (1.0 - tax_rate), 0.0)
            reinvest_rate_t = _clamp(growth_t / _roic, 0.0, 2.0)
            reinvestment_t = max(nopat_t * reinvest_rate_t, revenue_t * capex_pct)
            fcf_t = ebitda_t * (1.0 - tax_rate) - reinvestment_t
            _reinv_t = reinvestment_t
        else:
            capex_t = revenue_t * capex_pct
            nwc_delta_t = revenue_t * nwc_pct
            fcf_t = ebitda_t * (1.0 - tax_rate) - capex_t - nwc_delta_t
            _reinv_t = capex_t + nwc_delta_t
        fcf_list.append(fcf_t)
        pv_fcfs += fcf_t / ((1.0 + _wacc_at(t)) ** _disc_exp(t))
        if return_projection:
            _wt = _wacc_at(t)
            _disc = (1.0 + _wt) ** _disc_exp(t)
            _proj_years.append({
                "year": t,
                "growth": round(growth_t, 4),
                "revenue": round(revenue_t, 0),
                "margin": round(margin_t, 4),
                "ebitda": round(ebitda_t, 0),
                "reinvestment": round(_reinv_t, 0),
                "fcf": round(fcf_t, 0),
                "wacc": round(_wt, 4),
                "discount_factor": round(1.0 / _disc, 4),
                "pv_fcf": round(fcf_t / _disc, 0),
            })

    yearN_fcf = fcf_list[-1] if fcf_list else 0.0
    year1_revenue = rev0 * (1.0 + rev_cagr)
    year5_revenue = rev0 * ((1.0 + rev_cagr) ** 5)
    yearN_revenue = revenue_t  # final year revenue (year 5 or 10)
    # Track actual (clamped) margin at final year and year 1
    actual_margin_y5 = margin_t  # margin_t is the clamped value from the last loop iteration
    actual_margin_y1 = _clamp(margin_start + margin_delta_per_yr, bear_margin_floor, margin_ceiling)

    # Dilution-adjusted shares at terminal year
    diluted_shares = shares * ((1.0 + share_growth) ** n_years) if shares and shares > 0 else shares

    # --- Terminal value: blend Gordon Growth + Exit Multiple ---
    # Gordon Growth: perpetuity model
    # Phase 6.1e — terminal Gordon math uses the year-N premium-adjusted WACC
    # (premiums for tail-year risks affect both the discount AND the
    # capitalisation rate). Falls back to base wacc when no curve provided.
    wacc_terminal = _wacc_at(n_years)
    # Phase 2D — normalized terminal margin: decouple the perpetuity from a
    # transient year-N trajectory margin. Recompute the year-N FCF (Gordon leg)
    # off a normalized long-run margin (calibrated terminal_margin, else the
    # historical average) at steady-state reinvestment. Flag-off → margin_t.
    terminal_margin_eff = margin_t
    if normalized_terminal_margin:
        _nm = a.get("terminal_margin")
        if _nm is not None:
            _norm_margin = float(_nm)
        elif effective_base_cagr <= 0.10:
            # Utility-safety (2026-06-13): for a mature/stable franchise
            # (utility, staple, low-growth compounder) the latest realised
            # margin is a durable long-run level. Anchoring the perpetuity to
            # the recency-weighted historical AVERAGE structurally
            # under-normalises names whose margin stepped up permanently — e.g.
            # a regulated utility post rate-base growth (DUK 5y-avg ~44% vs
            # stable ~51%) — which collapsed the Gordon leg and, on a highly
            # levered balance sheet, drove implied equity to ~$0. Use the higher
            # of average and latest as the normalized margin.
            _norm_margin = max(margin_avg, margin_latest)
        else:
            # High-growth: today's margin is more likely a transient peak that
            # competition / scale erodes — mean-revert to the through-cycle
            # average (the case the normalization was originally built for).
            _norm_margin = margin_avg
        terminal_margin_eff = _clamp(_norm_margin, bear_margin_floor, margin_ceiling)
        yearN_fcf = (yearN_revenue * terminal_margin_eff) * (1.0 - tax_rate) \
            - yearN_revenue * (capex_pct + nwc_pct)
    # Damodaran-aligned terminal-growth cap (audit fix #2): perpetual growth
    # cannot exceed the long-run nominal-economy proxy (10y UST). Without
    # this guard, a hot calibrator can produce terminal values that imply
    # the asset grows faster than the economy forever — single biggest
    # source of DCF over-valuation. The wacc <= tg division-zero guard
    # below remains as a final safety net.
    tg_requested = tg
    risk_free_cap = risk_free if risk_free is not None else WACC_RISK_FREE
    tg_eff = min(tg, risk_free_cap)
    if tg_eff != tg:
        log.info(
            "forward_model: terminal_growth capped at rf %.4f (requested %.4f) for %s",
            risk_free_cap, tg, scenario,
        )
    if wacc_terminal <= tg_eff:
        tg_eff = wacc_terminal - 0.01  # prevent division by zero
    tv_gordon = yearN_fcf * (1.0 + tg_eff) / (wacc_terminal - tg_eff)

    # Exit multiple: EV/EBITDA-based terminal value
    # Mature companies trade ~10-14x EBITDA; high-growth ~14-20x
    ebitda_yearN = yearN_revenue * terminal_margin_eff
    if a.get("exit_multiple") is not None:
        # Calibrated peer-median multiple (clamped to a sane envelope so a
        # single bad peer doesn't blow up TV).
        exit_multiple = _clamp(float(a["exit_multiple"]), 5.0, 30.0)
    elif sector_exit_multiple:
        # Phase 3A — sector mid-cycle EV/EBITDA + ROIC quality tilt fallback
        # (only when uncalibrated), replacing the sector-agnostic 18x/14x.
        exit_multiple = _sector_exit_multiple(historical.get("sector"), _roic, is_high_growth)
    elif is_high_growth:
        exit_multiple = 18.0  # Growth trades 18-25x; was 16x
    else:
        exit_multiple = 14.0  # S&P median ~14x; was 12x
    tv_exit = ebitda_yearN * exit_multiple

    # Blend: high-growth companies lean on exit multiple (market prices growth
    # better than Gordon perpetuity); mature companies split evenly.
    if is_high_growth:
        terminal_value = tv_gordon * 0.3 + tv_exit * 0.7
    else:
        terminal_value = tv_gordon * 0.5 + tv_exit * 0.5

    # Phase 6.1e — discount the terminal value at the year-N premium-adjusted
    # WACC (consistent with the Gordon-rate adjustment above).
    pv_terminal = terminal_value / ((1.0 + wacc_terminal) ** _disc_exp(n_years))

    intrinsic_ev = pv_fcfs + pv_terminal

    # Subtract net debt to get equity value (EV - net_debt = equity).
    # A direct net_debt override bypasses the total_debt − cash computation
    # (full-numeric DCF editability); else fall through to the historical bridge.
    total_debt = historical.get("total_debt") or 0
    cash = historical.get("cash_and_equivalents") or historical.get("cash") or 0
    net_debt = float(a["net_debt"]) if a.get("net_debt") is not None else (total_debt - cash)
    intrinsic_equity = intrinsic_ev - net_debt

    # Use diluted shares for implied price (accounts for SBC, options, convertibles)
    price_shares = diluted_shares if diluted_shares and diluted_shares > 0 else shares
    implied_price: float | None = None
    levered_equity_unstable = False
    if price_shares and price_shares > 0:
        implied_price = intrinsic_equity / price_shares
        # Equity-value sanity guard (utility-safety, 2026-06-13). Gated to the
        # value-changing v2 levers so the flag-off path is bit-identical. For a
        # highly levered name, equity = EV − net_debt is a thin, error-amplifying
        # sliver of EV: a modest EV change (a tighter exit multiple, a
        # normalized terminal margin) can drive implied equity toward zero even
        # when the business is plainly solvent. Rather than emit a misleading
        # ~$0 target, floor the per-share value at that thin equity slice of EV
        # and flag low confidence for downstream readers.
        _v2_value_levers = bool(
            sector_exit_multiple or normalized_terminal_margin
            or growth_path_v2 or reinvest_scale
        )
        if (_v2_value_levers and net_debt > 0 and intrinsic_ev > 0
                and intrinsic_equity < _EQUITY_FLOOR_FRAC * intrinsic_ev):
            levered_equity_unstable = True
            _floor_price = (_EQUITY_FLOOR_FRAC * intrinsic_ev) / price_shares
            if _floor_price > implied_price:
                implied_price = _floor_price
        # Sanity: floor at $0 — negative implied prices are not meaningful.
        # A negative equity value means the company can't cover its debt in this
        # scenario, which is a valid bear case finding, but -$X per share is not
        # a useful price target. Floor at $0.01 (penny stock).
        if implied_price < 0:
            implied_price = 0.01

    # Phase 1B tier 1 — reinvestment ↔ growth consistency flag (no IV change).
    # Surfaces whether the assumed growth is fundable at the historical ROIC:
    # sustainable g* = ROIC × (reinvestment / NOPAT). If the assumed growth
    # materially exceeds g*, the model is implicitly assuming "free" growth.
    reinvestment_consistency = None
    if reinvest_roic:
        if _roic and _roic > 0:
            _da = historical.get("da_pct_rev")
            _da = _da if _da is not None else capex_pct
            ebit_margin = max(margin_start - _da, 0.01)
            nopat_margin = ebit_margin * (1.0 - tax_rate)
            assumed_reinvest_rate = (capex_pct + nwc_pct) / nopat_margin if nopat_margin > 0 else None
            implied_g = (_roic * assumed_reinvest_rate) if assumed_reinvest_rate is not None else None
            required_reinvest_rate = rev_cagr / _roic
            if implied_g is not None and rev_cagr > implied_g + 0.03:
                _flag = "growth_exceeds_reinvestment"
            elif (assumed_reinvest_rate is not None and rev_cagr > 0.0
                  and assumed_reinvest_rate > required_reinvest_rate * 1.5):
                _flag = "over_reinvesting"
            else:
                _flag = "consistent"
            reinvestment_consistency = {
                "hist_roic": round(_roic, 4),
                "assumed_growth": round(rev_cagr, 4),
                "assumed_reinvest_rate": round(assumed_reinvest_rate, 4) if assumed_reinvest_rate is not None else None,
                "required_reinvest_rate": round(required_reinvest_rate, 4),
                "growth_implied_by_assumed_reinvest": round(implied_g, 4) if implied_g is not None else None,
                "flag": _flag,
            }
        else:
            reinvestment_consistency = {"hist_roic": None, "flag": "unknown"}

    result = {
        "revenue_cagr": round(rev_cagr, 4),
        "reinvestment_consistency": reinvestment_consistency,
        "year1_revenue": round(year1_revenue, 0),
        "year5_revenue": round(year5_revenue, 0),
        "ebitda_margin_y1": round(actual_margin_y1, 4),
        "ebitda_margin_y5": round(actual_margin_y5, 4),
        "capex_pct_revenue": round(capex_pct, 4),
        "nwc_delta_pct_revenue": round(nwc_pct, 4),
        "effective_tax_rate": round(tax_rate, 4),
        "share_dilution_annual": round(share_growth, 4),
        "margin_ceiling": round(margin_ceiling, 4),
        "year5_fcf": round(yearN_fcf, 0),
        "terminal_value": round(terminal_value, 0),
        "terminal_growth": round(tg_eff, 4),
        "terminal_growth_requested": round(tg_requested, 4),
        "terminal_growth_capped_at_rf": tg_eff != tg_requested,
        "projection_years": n_years,
        "tv_gordon": round(tv_gordon, 0),
        "tv_exit_multiple": round(tv_exit, 0),
        "exit_multiple_used": exit_multiple,
        "present_value_fcfs": round(pv_fcfs, 0),
        "intrinsic_value": round(intrinsic_equity, 0),
        "implied_price": round(implied_price, 2) if implied_price is not None else None,
        "levered_equity_unstable": levered_equity_unstable,
    }
    # Full-model export: attach the granular table the spreadsheet needs.
    # Additive — only present when the caller opts in; flag-off result is
    # byte-identical to the pre-change return.
    if return_projection:
        result["_projection"] = {
            "years": _proj_years,
            "terminal": {
                "wacc_terminal": round(wacc_terminal, 4),
                "terminal_growth": round(tg_eff, 4),
                "terminal_margin": round(terminal_margin_eff, 4),
                "yearN_fcf": round(yearN_fcf, 0),
                "tv_gordon": round(tv_gordon, 0),
                "tv_exit_multiple": round(tv_exit, 0),
                "exit_multiple": exit_multiple,
                "tv_weight_gordon": 0.3 if is_high_growth else 0.5,
                "tv_weight_exit": 0.7 if is_high_growth else 0.5,
                "terminal_value": round(terminal_value, 0),
                "pv_terminal": round(pv_terminal, 0),
            },
            "bridge": {
                "pv_fcfs": round(pv_fcfs, 0),
                "pv_terminal": round(pv_terminal, 0),
                "intrinsic_ev": round(intrinsic_ev, 0),
                "net_debt": round(net_debt, 0),
                "intrinsic_equity": round(intrinsic_equity, 0),
                "diluted_shares": round(price_shares, 0) if price_shares else None,
                "implied_price": round(implied_price, 2) if implied_price is not None else None,
            },
        }
    return result


# ---------------------------------------------------------------------------
# Sensitivity table
# ---------------------------------------------------------------------------

def _sensitivity_table(
    base_scenario: dict,
    wacc_base: float,
    tg_base: float,
    shares: float | None,
) -> list[list]:
    """
    5×3 matrix: rows = WACC ± [100, 50, 0, -50, -100] bps,
    cols = TG [0.01, 0.02, 0.03].
    Returns implied price at each cell (or None if shares unavailable).
    """
    wacc_offsets = [0.01, 0.005, 0.0, -0.005, -0.01]  # +100, +50, 0, -50, -100 bps
    tg_values = [0.01, 0.02, 0.03]

    year5_fcf = base_scenario.get("year5_fcf") or 0.0
    pv_fcfs = base_scenario.get("present_value_fcfs") or 0.0

    table: list[list] = []
    for w_offset in wacc_offsets:
        row_vals: list = []
        w = _clamp(wacc_base + w_offset, 0.05, 0.25)
        for tg in tg_values:
            if w <= tg:
                row_vals.append(None)
                continue
            tv = year5_fcf * (1.0 + tg) / (w - tg)
            pv_tv = tv / ((1.0 + w) ** 5)
            iv = pv_fcfs + pv_tv
            price = round(iv / shares, 2) if shares and shares > 0 else None
            row_vals.append(price)
        table.append(row_vals)

    return table


# ---------------------------------------------------------------------------
# Reverse DCF: implied growth from current price
# ---------------------------------------------------------------------------

def _reverse_dcf(
    historical: dict,
    wacc: float,
    current_price: float,
    midyear: bool | None = None,
) -> dict | None:
    """
    Back out the revenue growth rate implied by the current market price.
    Uses bisection to find the growth rate g such that implied_price(g) ≈ current_price.

    `midyear` (default: DCF_MIDYEAR_DISCOUNTING_ENABLED) keeps the implied-growth
    discounting consistent with the forward model's headline DCF.
    """
    if midyear is None:
        midyear = DCF_MIDYEAR_DISCOUNTING_ENABLED
    _de = (lambda t: t - 0.5) if midyear else (lambda t: t)
    shares = historical.get("shares_outstanding")
    if not shares or shares <= 0 or current_price <= 0:
        return None

    rev0 = historical.get("latest_revenue") or 0
    if rev0 <= 0:
        return None

    margin_avg = historical.get("ebitda_margin_avg") or 0.15
    capex_pct = historical.get("capex_pct_rev_avg") or 0.04
    nwc_pct = historical.get("nwc_delta_approx") or 0.02
    tax_rate = historical.get("effective_tax_rate") or _DEFAULT_TAX_RATE
    total_debt = historical.get("total_debt") or 0
    cash = historical.get("cash_and_equivalents") or 0
    net_debt = total_debt - cash
    tg = WACC_TERMINAL_GROWTH_BASE

    # --- Premium-attribution channels (2026-08-26) -------------------------
    # Without these, this solve has exactly ONE lever for the market's
    # valuation premium — `g` — because share count is fixed, the terminal is
    # pure Gordon at a module constant, and margin is flat. So a premium name's
    # entire multiple lands in revenue growth: the audited MSFT run implied
    # 29.1%/yr for five years against ~12-14% realistic.
    #
    # The forward DCF in this same file already models both channels; the
    # reverse DCF simply never used them. This mirrors it rather than
    # inventing anything — same `_sector_exit_multiple`, same terminal-share
    # bridge, same blend weights (see _project_scenario).
    #
    # Equivalent fixes were built and prod-validated for the *other* reverse
    # DCF (app/evals/expectations_inversion.py) under XE_INVERSION_*. Those
    # flags do not reach this code path; these are its own.
    #
    # Both default OFF → byte-identical to the previous solve.
    share_growth = historical.get("share_growth_annual") or 0.0
    if not REVERSE_DCF_BUYBACK_ENABLED:
        share_growth = 0.0
    # Terminal shares after H years of drift. Buybacks (share_growth < 0)
    # accrete per-share value that previously had nowhere to go but `g`.
    terminal_shares = shares * ((1.0 + share_growth) ** 5) if shares > 0 else shares

    # is_high_growth is FROZEN from HISTORICAL growth, never from the solved
    # `g`. Deriving it from `g` would flip the blend weight mid-solve and put a
    # step discontinuity in a function the bisection assumes is monotonic.
    # (Same lesson recorded when the XE kernel was repaired.)
    hist_cagr = historical.get("rev_cagr_5y") or 0.05
    is_high_growth = hist_cagr > 0.15
    exit_multiple = None
    if REVERSE_DCF_EXIT_MULTIPLE_ENABLED:
        exit_multiple = _sector_exit_multiple(
            historical.get("sector"), historical.get("hist_roic"), is_high_growth,
        )
    tv_gordon_w = 0.3 if is_high_growth else 0.5

    def _implied_price_at_growth(g: float) -> float:
        """Compute implied price for a given constant revenue growth rate."""
        rev = rev0
        pv_fcfs = 0.0
        last_fcf = 0.0
        last_ebitda = 0.0
        for t in range(1, 6):
            rev = rev * (1.0 + g)
            ebitda = rev * margin_avg
            fcf = ebitda * (1.0 - tax_rate) - rev * capex_pct - rev * nwc_pct
            pv_fcfs += fcf / ((1.0 + wacc) ** _de(t))
            last_fcf = fcf
            last_ebitda = ebitda
        tg_eff = min(tg, wacc - 0.01)
        tv = last_fcf * (1.0 + tg_eff) / (wacc - tg_eff)
        if exit_multiple is not None:
            # Blend Gordon with an EV/EBITDA exit, exactly as _project_scenario
            # does: a quality name's richer terminal multiple gets somewhere to
            # live other than `g`.
            tv = tv * tv_gordon_w + (last_ebitda * exit_multiple) * (1.0 - tv_gordon_w)
        pv_tv = tv / ((1.0 + wacc) ** _de(5))
        equity = pv_fcfs + pv_tv - net_debt
        return equity / terminal_shares if terminal_shares > 0 else 0.0

    # Bisection: find g in [-0.20, 0.50] where implied_price ≈ current_price
    lo, hi = -0.20, 0.50
    for _ in range(50):
        mid = (lo + hi) / 2.0
        ip = _implied_price_at_growth(mid)
        if ip < current_price:
            lo = mid
        else:
            hi = mid
        if abs(hi - lo) < 0.0001:
            break

    implied_growth = (lo + hi) / 2.0
    implied_price_check = _implied_price_at_growth(implied_growth)

    return {
        "implied_revenue_cagr": round(implied_growth, 4),
        "implied_price_check": round(implied_price_check, 2),
        "current_price": current_price,
        "interpretation": _interpret_implied_growth(implied_growth, historical),
    }


def _interpret_implied_growth(implied_g: float, historical: dict) -> str:
    """Human-readable interpretation of the implied growth rate."""
    hist_g = historical.get("rev_cagr_5y") or 0.05
    if implied_g > hist_g * 1.5:
        return "Market prices in significantly faster growth than history — high expectations"
    elif implied_g > hist_g * 1.1:
        return "Market expects modest acceleration beyond historical growth"
    elif implied_g > hist_g * 0.7:
        return "Market expectation roughly in line with historical growth"
    elif implied_g > 0:
        return "Market expects deceleration from historical growth — modest expectations"
    else:
        return "Market prices in revenue decline — very bearish embedded expectations"


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def build_forward_model(
    symbol: str,
    user_id: str | None,
    conn,
) -> dict | None:
    """
    Build full forward model for one symbol using an open connection.
    Returns the model dict ready for upsert, or None if data is insufficient.
    """
    sym = symbol.upper()

    historical = _extract_historical(sym, conn)
    if historical is None:
        log.info("build_forward_model(%s): insufficient historical data", sym)
        return None

    # Market cap from screen_results
    market_cap: float = 1e10  # default large-cap
    price: float | None = None
    try:
        row = _safe_execute(conn, """
            SELECT market_cap, price FROM screen_results
            WHERE symbol = :sym
            ORDER BY run_ts DESC LIMIT 1
        """, {"sym": sym}).fetchone()
        if row:
            if row[0] is not None:
                market_cap = float(row[0])
            if row[1] is not None:
                price = float(row[1])
    except Exception as e:
        log.debug("build_forward_model(%s): screen_results fetch failed: %s", sym, e)

    # Load per-symbol calibrated assumptions (Level 1). Returns None when
    # the calibrator hasn't been run or the flag is off — the DCF then
    # uses module defaults exactly as before.
    calibrated = _load_symbol_assumptions(sym, region="us", conn=conn)

    wacc_info = _compute_wacc(sym, conn, market_cap, assumptions=calibrated, historical=historical)
    wacc = wacc_info["wacc"]

    # Consensus anchor (optional)
    consensus_anchor: dict | None = None
    try:
        from .consensus_engine import fetch_consensus_signals
        consensus_anchor = fetch_consensus_signals(sym)
    except Exception as e:
        log.debug("build_forward_model(%s): consensus fetch failed: %s", sym, e)

    shares = historical.get("shares_outstanding")

    # Project 3 scenarios
    scenarios: dict[str, dict] = {}
    for sc in ("bull", "base", "bear"):
        try:
            scenarios[sc] = _project_scenario(
                historical, sc, consensus_anchor, wacc, assumptions=calibrated,
                risk_free=wacc_info.get("risk_free"),
            )
        except Exception as e:
            log.warning("build_forward_model(%s): scenario %s failed: %s", sym, sc, e)
            scenarios[sc] = {}

    base_sc = scenarios.get("base", {})
    bull_sc = scenarios.get("bull", {})
    bear_sc = scenarios.get("bear", {})

    # Intrinsic value summary
    base_price = base_sc.get("implied_price")
    bull_price = bull_sc.get("implied_price")
    bear_price = bear_sc.get("implied_price")

    upside_base = None
    upside_bull = None
    upside_bear = None
    if price and price > 0:
        if base_price is not None:
            upside_base = round((base_price - price) / price, 4)
        if bull_price is not None:
            upside_bull = round((bull_price - price) / price, 4)
        if bear_price is not None:
            upside_bear = round((bear_price - price) / price, 4)

    intrinsic_value_json = {
        "base_iv": base_price,
        "bull_iv": bull_price,
        "bear_iv": bear_price,
        "upside_base": upside_base,
        "upside_bull": upside_bull,
        "upside_bear": upside_bear,
    }

    # Sensitivity table
    sensitivity: list[list] = []
    try:
        base_tg = base_sc.get("terminal_growth", WACC_TERMINAL_GROWTH_BASE)
        sensitivity = _sensitivity_table(base_sc, wacc, base_tg, shares)
    except Exception as e:
        log.warning("build_forward_model(%s): sensitivity table failed: %s", sym, e)

    # Reverse DCF: what growth rate does the current price imply?
    reverse_dcf: dict | None = None
    if price and price > 0:
        try:
            reverse_dcf = _reverse_dcf(historical, wacc, price)
        except Exception as e:
            log.debug("build_forward_model(%s): reverse DCF failed: %s", sym, e)

    assumptions_json = {
        "rev_cagr_5y": historical.get("rev_cagr_5y"),
        "ebitda_margin_avg": historical.get("ebitda_margin_avg"),
        "ebitda_margin_latest": historical.get("ebitda_margin_latest"),
        "ebitda_margin_trend": historical.get("ebitda_margin_trend"),
        "capex_pct_rev_avg": historical.get("capex_pct_rev_avg"),
        "nwc_delta_approx": historical.get("nwc_delta_approx"),
        "effective_tax_rate": historical.get("effective_tax_rate"),
        "share_growth_annual": historical.get("share_growth_annual"),
        "rev_std_dev": historical.get("rev_std_dev"),
        "years_available": historical.get("years_available"),
        "consensus_ntm_rev": (consensus_anchor or {}).get("ntm_rev_est"),
    }

    data_quality = historical.get("data_quality", "partial")
    data_notes = f"{historical.get('years_available', 0)} years of annual data"

    return {
        "symbol": sym,
        "user_id": user_id,
        "region": "us",
        "run_ts": _now_utc(),
        "wacc": wacc_info["wacc"],
        "beta": wacc_info["beta"],
        "risk_free_rate": wacc_info["risk_free"],
        "erp": wacc_info["erp"],
        "size_premium": wacc_info["size_premium"],
        "scenario_json": json.dumps(scenarios),
        "assumptions_json": json.dumps(assumptions_json),
        "intrinsic_value_json": json.dumps(intrinsic_value_json),
        "sensitivity_json": json.dumps(sensitivity),
        "reverse_dcf_json": json.dumps(reverse_dcf) if reverse_dcf else None,
        "model_version": "v2",
        "data_quality": data_quality,
        "data_notes": data_notes,
    }


# ---------------------------------------------------------------------------
# Batch entry point
# ---------------------------------------------------------------------------

def run_forward_model(symbols: list[str], region: str = "us") -> dict:
    """
    Batch: build and upsert forward models for all supplied symbols.
    Typically called with active_coverage symbols.
    Returns {"ok": bool, "count": int, ...}.  Never raises.
    """
    if not FORWARD_MODEL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    symbols = symbols or []
    if not symbols:
        return {"ok": True, "count": 0}
    try:
        eng = get_engine()
        count = 0
        errors = 0
        with eng.connect() as conn:
            for sym in symbols:
                try:
                    model = build_forward_model(sym, user_id=None, conn=conn)
                    if model is None:
                        log.info("run_forward_model: skipping %s (insufficient data)", sym)
                        continue
                    # Remove old model before inserting new one
                    conn.execute(text(
                        "DELETE FROM forward_models WHERE symbol = :sym"
                    ), {"sym": sym})
                    is_sqlite = conn.engine.dialect.name == "sqlite"
                    if is_sqlite:
                        conn.execute(text("""
                            INSERT INTO forward_models
                              (symbol, user_id, region, run_ts, wacc, beta, risk_free_rate, erp,
                               size_premium, scenario_json, assumptions_json, intrinsic_value_json,
                               sensitivity_json, reverse_dcf_json, model_version, data_quality, data_notes)
                            VALUES
                              (:symbol, :user_id, :region, :run_ts, :wacc, :beta, :risk_free_rate,
                               :erp, :size_premium, :scenario_json, :assumptions_json,
                               :intrinsic_value_json, :sensitivity_json, :reverse_dcf_json,
                               :model_version, :data_quality, :data_notes)
                        """), model)
                    else:
                        conn.execute(text("""
                            INSERT INTO forward_models
                              (symbol, user_id, region, run_ts, wacc, beta, risk_free_rate, erp,
                               size_premium, scenario_json, assumptions_json, intrinsic_value_json,
                               sensitivity_json, reverse_dcf_json, model_version, data_quality, data_notes)
                            VALUES
                              (:symbol, :user_id, :region, :run_ts, :wacc, :beta, :risk_free_rate,
                               :erp, :size_premium, CAST(:scenario_json AS JSONB),
                               CAST(:assumptions_json AS JSONB), CAST(:intrinsic_value_json AS JSONB),
                               CAST(:sensitivity_json AS JSONB), CAST(:reverse_dcf_json AS JSONB),
                               :model_version, :data_quality, :data_notes)
                        """), model)
                    count += 1
                    # Track freshness
                    try:
                        from .symbol_priority import mark_refreshed
                        mark_refreshed(sym, "forward_model", region)
                    except Exception:
                        pass
                except Exception as e:
                    log.warning("run_forward_model: %s failed: %s", sym, e)
                    errors += 1
                    conn.rollback()  # reset aborted transaction so next symbol can run
            conn.commit()
        return {"ok": True, "count": count, "errors": errors}
    except Exception as e:
        log.exception("run_forward_model failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Per-symbol fetch for analyst integration
# ---------------------------------------------------------------------------

def fetch_forward_model(symbol: str) -> dict | None:
    """
    Return latest forward_models row for symbol, or None on missing/error.
    Deserializes JSON columns before returning.
    Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT symbol, user_id, region, run_ts, wacc, beta, risk_free_rate, erp,
                       size_premium, scenario_json, assumptions_json, intrinsic_value_json,
                       sensitivity_json, reverse_dcf_json, model_version, data_quality,
                       data_notes, created_at
                FROM forward_models
                WHERE symbol = :sym
                ORDER BY run_ts DESC
                LIMIT 1
            """), {"sym": sym}).fetchone()
        if row is None:
            return None
        result = dict(row._mapping)
        for col in ("scenario_json", "assumptions_json", "intrinsic_value_json",
                     "sensitivity_json", "reverse_dcf_json"):
            result[col] = _json_loads_safe(result.get(col))
        return result
    except Exception as e:
        log.warning("fetch_forward_model(%s) failed: %s", sym, e)
        return None


# ===========================================================================
# Expectations Engine Phase 2 (PR-2.2) — prior-only Monte-Carlo DCF spine.
#
# ADDITIVE ONLY. These functions are new leaves — nothing above calls them, so
# the live Lead Analyst DCF path is byte-identical. They consume the structured
# prior object emitted by
# app/engines/expectations/prior_assembler.assemble_prior() and turn it into a
# fair-value + expected-return DISTRIBUTION (quantiles) via seeded, correlated
# Monte-Carlo through the same 10-year projection kernel the inversion uses
# (mid-year discounting, Gordon terminal capped at min(rf, WACC−100bps)).
#
# Determinism: every draw is pulled from an explicit random.Random(seed)
# instance threaded through the call — NEVER the global RNG. Same seed →
# identical quantiles (asserted in the golden tests).
# ===========================================================================

# Projection window for the prior-only spine (matches the inversion's _N_EXPLICIT).
_XE_N_EXPLICIT = 10
def _xe_project_price(
    *, rev0: float, margin_start: float, g_y1: float, g_path: list[float],
    mstar: float, ramp_T: float, capex: float, nwc: float, tax: float,
    net_debt: float, shares: float, wacc: float, g_term: float, rf: float,
    midyear: bool, exit_multiple: float = 14.0, is_high_growth: bool = False,
) -> float:
    """Pure 10-year FCFF DCF → per-share fair value for ONE Monte-Carlo draw.

    Growth: year-1 = g_y1, years 2..N follow the supplied `g_path` (already the
    cohort direct-r fade + deterministic glide, one entry per year 2..N).
    Margin: glides linearly from `margin_start` to `mstar` over `ramp_T` years,
    then holds. Terminal: a BLEND of Gordon growth (capped at min(rf, wacc−1%))
    and a bounded EV/EBITDA exit multiple — mirroring the live LA DCF so the
    (wacc−g) denominator can't blow the terminal value (and the whole
    distribution) up. Mirrors the inversion's `implied_price` conventions."""
    if shares <= 0 or rev0 <= 0:
        return 0.0
    rev = rev0
    pv = 0.0
    last_fcf = 0.0
    last_ebitda = 0.0
    ramp = max(1.0, float(ramp_T))
    for t in range(1, _XE_N_EXPLICIT + 1):
        if t == 1:
            g_t = g_y1
        else:
            # g_path holds years 2..N (index t-2). Pad with the last value.
            idx = t - 2
            g_t = g_path[idx] if 0 <= idx < len(g_path) else (g_path[-1] if g_path else g_term)
        rev = rev * (1.0 + g_t)
        margin = margin_start + (mstar - margin_start) * min(1.0, t / ramp)
        ebitda = rev * margin
        fcf = ebitda * (1.0 - tax) - rev * capex - rev * nwc
        disc_t = (t - 0.5) if midyear else t
        pv += fcf / ((1.0 + wacc) ** disc_t)
        last_fcf = fcf
        last_ebitda = ebitda
    # Terminal — blend Gordon growth + a bounded EV/EBITDA exit multiple. The
    # Gordon leg alone is ill-conditioned: a low-WACC draw drives (wacc−tg)
    # toward the 1% floor and the terminal multiple toward ~100×, blowing out
    # the fair-value spread. The bounded exit leg (6–28× EBITDA) caps that.
    tg = min(g_term, rf, wacc - 0.01)
    if wacc <= tg:
        tg = wacc - 0.01
    tv_gordon = last_fcf * (1.0 + tg) / (wacc - tg)
    tv_exit = last_ebitda * exit_multiple
    tv = (0.3 * tv_gordon + 0.7 * tv_exit) if is_high_growth \
        else (0.5 * tv_gordon + 0.5 * tv_exit)
    disc_N = (_XE_N_EXPLICIT - 0.5) if midyear else _XE_N_EXPLICIT
    pv += tv / ((1.0 + wacc) ** disc_N)
    equity = pv - net_debt
    return equity / shares if shares > 0 else 0.0


def _xe_quantiles(sorted_vals: list[float], levels=(0.10, 0.25, 0.50, 0.75, 0.90)) -> dict:
    """Type-7 (linear-interpolation) empirical quantiles from a SORTED sample."""
    out: dict[str, float] = {}
    n = len(sorted_vals)
    if n == 0:
        return out
    for q in levels:
        if n == 1:
            out[f"p{int(round(q * 100))}"] = sorted_vals[0]
            continue
        pos = q * (n - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, n - 1)
        frac = pos - lo
        out[f"p{int(round(q * 100))}"] = sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac
    return out


def run_dcf_distribution(prior: dict, *, n: int = 2000, seed: int = 12345,
                         return_draws: bool = False) -> dict:
    """Monte-Carlo the assembled prior through the DCF kernel → a fair-value
    DISTRIBUTION (quantiles p10/p25/p50/p75/p90 + mean + the raw sample).

    Draws are CORRELATED: a single systematic factor drives year-1 growth and
    the terminal margin together (good macro/execution lifts both), so the
    joint fair-value spread reflects the real growth×margin co-movement rather
    than treating them as independent. WACC is perturbed independently on ERP
    (±50 bps) and beta (±0.15) as the prior specifies. The RNG is a private
    random.Random(seed) — same seed → identical output.

    Consumes the prior object from prior_assembler.assemble_prior(). Returns a
    dict; never raises. Abstains (invertible=False passthrough) for sectors the
    prior marked not-invertible.

    `return_draws` (additive, default False → byte-identical to the prior
    contract): when True, ALSO return `draw_records` — one dict per MC draw in
    DRAW ORDER (not sorted), each `{fv, g_y1, g25, mstar, wacc, g_term}`. This is
    the per-draw driver vector the Phase-4 scenario clusterer needs for
    dominant-driver attribution; it is deterministic under the seed, so a
    scenario pass re-runs this on the aggregator's posterior prior and reproduces
    the exact same draws. Existing callers pass no flag and get no draw_records
    (zero extra allocation)."""
    import random as _random

    try:
        if not isinstance(prior, dict) or not prior.get("ok"):
            return {"ok": False, "reason": "bad_prior"}
        if not prior.get("invertible", False):
            # pass the abstention through unchanged so the ledger records WHY
            return {
                "ok": True, "invertible": False,
                "reason": prior.get("reason", "not_invertible"),
                "symbol": prior.get("symbol"), "sector": prior.get("sector"),
            }
        ctx = prior.get("ctx") or {}
        params = prior.get("params") or {}
        rev0 = float(ctx.get("rev0") or 0.0)
        shares = float(ctx.get("shares") or 0.0)
        if rev0 <= 0 or shares <= 0:
            return {"ok": True, "invertible": False, "reason": "insufficient_ctx",
                    "symbol": prior.get("symbol")}

        margin_start = float(ctx.get("margin_start") or 0.15)
        capex = float(ctx.get("capex") or 0.04)
        nwc = float(ctx.get("nwc") or 0.02)
        tax = float(ctx.get("tax") or _DEFAULT_TAX_RATE)
        net_debt = float(ctx.get("net_debt") or 0.0)
        midyear = bool(ctx.get("midyear", DCF_MIDYEAR_DISCOUNTING_ENABLED))

        # Winsorize each fair-value draw to a WIDE spot-relative band. The DCF is
        # nonlinearly sensitive at the tails: a thin-margin × levered name (e.g. a
        # retailer with ~6% margin + large net debt) collapses to ~$0 equity in a
        # low-margin draw, and a low-WACC/high-growth draw produces absurd upside.
        # Neither degenerate tail is an honest 10-yr intrinsic value — they only
        # inflate the p90/p10 width (WMT hit 42000×). The band is deliberately WIDE
        # (0.2×–6× spot by default) so it does NOT anchor the central estimate to
        # spot — a name can still be worth 0.2×–6× its price — it only trims the
        # degenerate outliers. Disabled when spot is unknown (keep the $0.01 floor).
        spot = float(ctx.get("spot") or 0.0)
        try:
            _fv_lo = max(0.0, float(os.getenv("XE_FV_CLAMP_LO", "0.2")))
            _fv_hi = max(1.0, float(os.getenv("XE_FV_CLAMP_HI", "6.0")))
        except Exception:
            _fv_lo, _fv_hi = 0.2, 6.0

        gy1 = params.get("growth_y1") or {}
        g25 = params.get("growth_2_5") or {}
        mp = params.get("margin") or {}
        tp = params.get("terminal") or {}
        wp = params.get("wacc") or {}

        gy1_mean = float(gy1.get("mean", 0.05))
        gy1_sd = max(1e-4, float(gy1.get("sd", 0.05)))
        # years 2..5 cohort conditional mean/sd + the direct-r fade shape.
        g25_mean = float(g25.get("mean", gy1_mean * 0.7))
        g25_sd = max(1e-4, float(g25.get("sd", 0.06)))
        fade_r = float(g25.get("r_direct", 0.0))  # DIRECT persistence, never compounded
        # deterministic glide targets for years 6..N (toward terminal)
        glide = prior.get("glide") or {}
        glide_target = float(glide.get("target", tp.get("g_mean", 0.03)))

        mstar_mean = float(mp.get("mstar_mean", margin_start))
        mstar_sd = max(1e-4, float(mp.get("mstar_sd", 0.05)))
        op_beta = float(mp.get("op_leverage_beta", 0.0))
        ramp_T = float(mp.get("ramp_years", 5.0))

        tg_mean = float(tp.get("g_mean", 0.025))
        tg_sd = max(0.0, float(tp.get("g_sd", 0.005)))
        rf = float(wp.get("rf", WACC_RISK_FREE))
        tg_cap = float(tp.get("cap", rf))  # Gordon-capped at rf (never > rf)
        # bounded EV/EBITDA exit multiple for the terminal blend (caps the Gordon
        # (wacc-tg) blow-up); drawn per iteration around the sector base.
        exit_mult_base = float(tp.get("exit_multiple", 14.0))
        exit_mult_sd = max(0.0, float(tp.get("exit_multiple_sd", 0.0)))
        is_high_growth = bool(tp.get("is_high_growth", False))
        # tv_exit-ONLY calibration knob. Scales the sector mid-cycle exit
        # multiple down to an unbiased level to correct the built-in
        # multiple-EXPANSION bias. PER-SECTOR (XE_FV_EXIT_MULT_SCALE_BY_SECTOR)
        # when a scale is mapped for this symbol's sector, else falls back to the
        # GLOBAL XE_FV_EXIT_MULT_SCALE. The sector is threaded via tp["_sector"]
        # (set by the prior assembler where the sector is known), falling back to
        # the prior-level "sector" field. Default (both unset) → 1.0 →
        # exit_mult_base*1.0 == exit_mult_base exactly (IEEE) → tv_exit and the
        # whole distribution byte-identical. Applied here (spine-only), NOT inside
        # the shared _sector_exit_multiple() (live LA path untouched).
        _exit_sector = tp.get("_sector") or prior.get("sector")
        exit_mult_scale = _exit_mult_scale_for_sector(_exit_sector)
        # VARIANT OVERRIDE, carried on the prior rather than read from the
        # environment. The ten per-sector scales carry ~12pp of a ~36pp level bias
        # and their derivation exists nowhere in the repo (see the provenance note
        # on `_exit_mult_scale_for_sector`). Arguing about whether they should be
        # 1.0 is not resolvable by inspection, so the alternative is a `scales_off`
        # variant run beside the published one and arbitrated by outcomes.
        #
        # It travels on `prior["params"]["terminal"]` on purpose. An env flip is a
        # PROCESS-WIDE switch: it cannot produce both variants in one run, it
        # changes the live product read as a side effect, and nothing in a stored
        # row would say which setting produced it. A per-prior field is copied by
        # `_apply_posterior_to_prior`'s deepcopy, so it reaches the aggregator's
        # second pass without a second parameter to forget to thread.
        #
        # None (the default everywhere) → this branch never fires → byte-identical.
        _scale_override = tp.get("_exit_mult_scale_override")
        if _scale_override is not None:
            try:
                exit_mult_scale = float(_scale_override)
            except (TypeError, ValueError):
                pass
        exit_mult_base = exit_mult_base * exit_mult_scale

        # wacc_base is the kept _compute_wacc output (already includes the size
        # premium); the per-draw WACC perturbs around it, so no separate
        # size_premium term is needed here.
        wacc_base = float(wp.get("base") or ctx.get("wacc") or 0.09)
        beta = float(wp.get("beta", 1.0))
        erp = float(wp.get("erp", WACC_ERP))

        rng = _random.Random(int(seed))
        # correlation of the systematic factor into year-1 growth (rho_g) and
        # terminal margin (rho_m); the residual is idiosyncratic.
        rho_g = 0.80
        rho_m = 0.55

        fvs: list[float] = []
        draw_records: list[dict] | None = [] if return_draws else None
        n = max(1, int(n))
        for _ in range(n):
            z_sys = rng.gauss(0.0, 1.0)          # shared systematic factor
            z_g = rng.gauss(0.0, 1.0)            # idiosyncratic growth
            z_m = rng.gauss(0.0, 1.0)            # idiosyncratic margin
            z_erp = rng.gauss(0.0, 1.0)
            z_beta = rng.gauss(0.0, 1.0)
            z_tg = rng.gauss(0.0, 1.0)
            z_exit = rng.gauss(0.0, 1.0)   # exit-multiple dispersion (independent)

            # correlated draws (systematic + idiosyncratic, unit variance)
            eps_g = rho_g * z_sys + math.sqrt(max(0.0, 1.0 - rho_g ** 2)) * z_g
            eps_m = rho_m * z_sys + math.sqrt(max(0.0, 1.0 - rho_m ** 2)) * z_m

            g_y1 = gy1_mean + gy1_sd * eps_g
            g_y1 = _clamp(g_y1, -0.35, 0.80)

            # years 2..5: cohort conditional level. The DIRECT persistence r
            # controls how much of the year-1 growth INNOVATION carries into
            # years 2-5 (Mauboussin: the shift persists at r_direct); an
            # independent innovation supplies the rest of the dispersion so the
            # band width stays ~g25_sd regardless of r. For growth, r ≈ 0 so
            # years 2-5 regress hard to the cohort mean — the whole point of the
            # direct-r fade (never a compounded 1-yr r).
            g25_indep = rng.gauss(0.0, 1.0)
            eps_25 = fade_r * eps_g + math.sqrt(max(0.0, 1.0 - fade_r ** 2)) * g25_indep
            g25_draw = g25_mean + g25_sd * eps_25
            g25_draw = _clamp(g25_draw, -0.30, 0.60)

            # margin: op-leverage couples terminal margin to the growth shock,
            # plus its own dispersion.
            mstar = mstar_mean + op_beta * (g_y1 - gy1_mean) + mstar_sd * eps_m
            mstar = _clamp(mstar, 0.01, 0.60)

            tg = tg_mean + tg_sd * z_tg
            # Gordon-capped at rf; cap is the hard ceiling (drop the -0.02 floor
            # below it in a negative-rf regime so the floor can't win over cap).
            tg = _clamp(min(tg, tg_cap), min(-0.02, tg_cap), tg_cap)

            # WACC perturbation: ±50 bps ERP (≈ ±0.005 at 1σ), ±0.15 beta —
            # applied as a first-order CAPM DELTA on the kept _compute_wacc base,
            # so any non-CAPM component of the base (debt blend / size premium) is
            # preserved rather than silently discarded by a CAPM-only rebuild.
            erp_draw = erp + 0.005 * z_erp
            beta_draw = _clamp(beta + 0.15 * z_beta, 0.2, 3.0)
            wacc_draw = wacc_base + (beta_draw - beta) * max(0.0, erp) + beta * (erp_draw - erp)
            wacc_draw = _clamp(wacc_draw, 0.05, 0.20)
            g_term_draw = min(tg, wacc_draw - 0.01)

            # build the years-2..N growth path: years 2..5 at g25_draw, years
            # 6..N glide linearly toward glide_target.
            g_path: list[float] = []
            for yr in range(2, _XE_N_EXPLICIT + 1):
                if yr <= 5:
                    g_path.append(g25_draw)
                else:
                    frac = (yr - 5) / max(1, (_XE_N_EXPLICIT - 5))
                    g_path.append(g25_draw * (1.0 - frac) + glide_target * frac)

            exit_mult_draw = _clamp(exit_mult_base * (1.0 + exit_mult_sd * z_exit), 5.0, 30.0)
            fv = _xe_project_price(
                rev0=rev0, margin_start=margin_start, g_y1=g_y1, g_path=g_path,
                mstar=mstar, ramp_T=ramp_T, capex=capex, nwc=nwc, tax=tax,
                net_debt=net_debt, shares=shares, wacc=wacc_draw,
                g_term=g_term_draw, rf=rf, midyear=midyear,
                exit_multiple=exit_mult_draw, is_high_growth=is_high_growth,
            )
            # winsorize to the wide spot-relative band (trims degenerate tails),
            # then floor at $0.01 — negative equity is a valid finding but not a price
            if spot > 0.0:
                fv = _clamp(fv, spot * _fv_lo, spot * _fv_hi)
            fv_final = max(0.01, fv)
            fvs.append(fv_final)
            if draw_records is not None:
                # per-draw driver vector paired with the FINAL (winsorized+floored)
                # fair value — so a scenario slice attributes to the same drivers
                # that produced the published quantiles. g25 is the years-2-5
                # growth level; g_term the (Gordon-capped) terminal growth.
                draw_records.append({
                    "fv": fv_final, "g_y1": g_y1, "g25": g25_draw,
                    "mstar": mstar, "wacc": wacc_draw, "g_term": g_term_draw,
                })

        fvs_sorted = sorted(fvs)
        q = _xe_quantiles(fvs_sorted)
        mean_fv = sum(fvs) / len(fvs)
        out = {
            "ok": True,
            "invertible": True,
            "symbol": prior.get("symbol"),
            "sector": prior.get("sector"),
            "n_draws": n,
            "seed": int(seed),
            "quantiles": q,
            "mean": mean_fv,
            "samples": fvs_sorted,   # ascending; callers can subsample for storage
        }
        if draw_records is not None:
            out["draw_records"] = draw_records
        # Provenance for the tv_exit calibration — only when the knob is engaged,
        # so the default (scale == 1.0) output is byte-identical to the prior
        # contract. Records the applied scale + the resulting scaled sector exit
        # multiple base that fed tv_exit.
        if exit_mult_scale != 1.0:
            out["exit_mult_scale"] = exit_mult_scale
            out["exit_multiple_base_scaled"] = exit_mult_base
            # record the sector the scale was resolved for (per-sector map) —
            # only when a non-1.0 scale actually fired, so the default output
            # carries no _sector provenance leak.
            if _exit_sector:
                out["exit_mult_scale_sector"] = _exit_sector
        return out
    except Exception as e:  # never raise
        log.warning("run_dcf_distribution failed for %s: %s",
                    (prior or {}).get("symbol"), e)
        return {"ok": False, "error": str(e), "symbol": (prior or {}).get("symbol")}


def decompose_expected_return(prior: dict, fv_p50: float | None = None,
                              horizon_years: float = 5.0) -> dict:
    """Decompose the prior-only expected TOTAL return into three additive legs:

      carry        — shareholder yield (dividends + net buybacks), annual, from
                     forensic_signals; the cash return you collect while holding.
      fundamental  — annualized growth of intrinsic value driven by the
                     revenue-growth × margin path (earnings-power compounding).
      rerating     — convergence of the current multiple toward the symbol's OWN
                     through-cycle multiple, FRONT-LOADED (most of the reversion
                     happens early), annualized over the horizon.

    All three are simple annual rates that sum to the prior-only expected
    return. Rerating is bounded and front-loaded so a rich/cheap starting
    multiple doesn't imply an implausible perpetual tailwind. Returns a dict;
    never raises. Multiple history is the symbol's own (mean-reversion to self,
    not to a peer median — that keeps it a within-name signal, not a bet on the
    sector)."""
    try:
        if not isinstance(prior, dict) or not prior.get("invertible", False):
            return {"ok": True, "invertible": False,
                    "reason": (prior or {}).get("reason", "not_invertible")}
        params = prior.get("params") or {}
        ctx = prior.get("ctx") or {}
        carry = prior.get("carry") or {}

        # --- carry: shareholder yield (annual) ---
        carry_rate = float(carry.get("shareholder_yield")) if carry.get("shareholder_yield") is not None else 0.0
        carry_rate = _clamp(carry_rate, -0.10, 0.15)

        # --- fundamental: annualized intrinsic-value growth from the path ---
        # Approximate with the blended 5y revenue CAGR the prior implies, scaled
        # by an operating-leverage factor so margin expansion adds and margin
        # compression subtracts (earnings grow faster/slower than revenue).
        gy1 = float((params.get("growth_y1") or {}).get("mean", 0.05))
        g25 = float((params.get("growth_2_5") or {}).get("mean", gy1 * 0.7))
        # 5y blended revenue growth: year1 + 4y at the cohort conditional level
        rev_growth_5y = ((1.0 + gy1) * ((1.0 + g25) ** 4)) ** (1.0 / 5.0) - 1.0
        mp = params.get("margin") or {}
        margin_start = float(ctx.get("margin_start") or 0.15)
        mstar = float(mp.get("mstar_mean", margin_start))
        # margin drift over the horizon adds to fundamental growth (op leverage)
        margin_ratio = (mstar / margin_start) if margin_start > 0 else 1.0
        margin_annual = (margin_ratio ** (1.0 / max(1.0, horizon_years))) - 1.0
        fundamental = _clamp(rev_growth_5y + margin_annual, -0.30, 0.60)

        # --- rerating: front-loaded convergence to the own through-cycle multiple ---
        rer = prior.get("rerating") or {}
        cur_mult = rer.get("current_multiple")
        own_mult = rer.get("own_through_cycle_multiple")
        rerating = 0.0
        if cur_mult and own_mult and float(cur_mult) > 0 and float(own_mult) > 0:
            total_rerate = float(own_mult) / float(cur_mult) - 1.0
            # Front-load: assume ~60% of the gap closes over the horizon, and
            # annualize THAT (not the full gap) so the tail years don't imply a
            # perpetual re-rating. Bounded to a sane annual band.
            closed = 0.60 * total_rerate
            rerating = (1.0 + closed) ** (1.0 / max(1.0, horizon_years)) - 1.0
            rerating = _clamp(rerating, -0.15, 0.15)

        # Round each leg, then define the total as the SUM OF THE ROUNDED LEGS so
        # the published decomposition always ties out exactly (carry + fundamental
        # + rerating == expected_return) — no display drift from rounding the sum
        # of unrounded legs separately.
        carry_r = round(carry_rate, 4)
        fundamental_r = round(fundamental, 4)
        rerating_r = round(rerating, 4)
        out = {
            "ok": True,
            "invertible": True,
            "symbol": prior.get("symbol"),
            "horizon_years": horizon_years,
            "carry": carry_r,
            "fundamental": fundamental_r,
            "rerating": rerating_r,
            "expected_return": round(carry_r + fundamental_r + rerating_r, 4),
        }
        # If a fair-value p50 is supplied, also express the total gap-implied
        # return (fv/spot − 1) annualized for cross-check (not one of the legs).
        spot = ctx.get("spot")
        if fv_p50 and spot and float(spot) > 0:
            gap = float(fv_p50) / float(spot) - 1.0
            out["fv_gap_total"] = round(gap, 4)
            out["fv_gap_annualized"] = round(
                (1.0 + gap) ** (1.0 / max(1.0, horizon_years)) - 1.0, 4)
        return out
    except Exception as e:  # never raise
        log.warning("decompose_expected_return failed for %s: %s",
                    (prior or {}).get("symbol"), e)
        return {"ok": False, "error": str(e), "symbol": (prior or {}).get("symbol")}
