"""
portfolio_research_signals — Phase 7.41.

A shared helper that extracts the Phase 7.5+ research payload into a
compact structure portfolio-level tools (monte_carlo, stress_test,
estimate_momentum) can consume.

Previously every portfolio tool used only historical prices + sector
labels — none of them read `analyst_research.checklist_json`. This
module bridges that gap: one query, one normalized shape, reused by
every tool that wants forward-looking research context.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Iterable

from sqlalchemy import text

from ..db import get_engine
from .expectations import read_pref

log = logging.getLogger(__name__)


@dataclass
class ResearchSignal:
    """Per-holding research snapshot for portfolio-level tools.

    Every field is optional — the callers check `has_research` or
    individual fields before using them. Missing fields mean "no
    research available; tool should fall back to historical defaults."
    """
    symbol: str
    has_research: bool = False

    # View + conviction
    view: str | None = None  # POSITIVE / NEUTRAL / NEGATIVE
    conviction: int | None = None

    # Scenario-weighted forward return (annualized, decimal — e.g. 0.18 = +18%/yr).
    # Computed as sum(p_i × (scenario_price_i / current_price - 1)) / horizon_years,
    # horizon normalized to 12 months.
    scenario_expected_return_annual: float | None = None

    # Per-scenario returns (relative to current_price).
    bear_return: float | None = None
    base_return: float | None = None
    bull_return: float | None = None
    bear_probability: float | None = None
    base_probability: float | None = None
    bull_probability: float | None = None

    # Catalyst text (short labels, for stress-test shock narratives)
    bear_catalyst: str | None = None
    base_catalyst: str | None = None
    bull_catalyst: str | None = None

    # Caveat severity — drives the stress-test amplifier. A portfolio
    # position with 2× HIGH caveats deserves a >1× shock multiplier in
    # adverse scenarios.
    caveat_high_count: int = 0
    caveat_medium_count: int = 0

    # Agent-implied EPS (from per_scenario_assumptions.base) for
    # comparison with Street consensus in estimate_momentum.
    agent_base_eps: float | None = None
    agent_base_forward_pe: float | None = None

    # Sector (used by stress-test sector multipliers).
    sector: str | None = None

    # Current / expected price (for sanity checks in tool output).
    current_price: float | None = None
    expected_price: float | None = None


def _as_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
        if f != f:  # NaN
            return None
        return f
    except (TypeError, ValueError):
        return None


def _as_int(v: Any) -> int | None:
    f = _as_float(v)
    return int(f) if f is not None else None


def _count_caveats(caveats: Any) -> tuple[int, int]:
    """Return (high_count, medium_count). Handles both dict and string caveats."""
    high = 0
    medium = 0
    if not isinstance(caveats, list):
        return (high, medium)
    for c in caveats:
        if isinstance(c, dict):
            sev = str(c.get("severity") or "").upper().strip()
            if sev == "HIGH":
                high += 1
            elif sev == "MEDIUM":
                medium += 1
        # String caveats have no severity — count as medium (conservative).
        elif isinstance(c, str) and c.strip():
            medium += 1
    return (high, medium)


def _scenario_price(
    name: str,
    scenarios_dict: dict[str, Any] | None,
    per_scenario_blended_prices: dict[str, Any] | None,
) -> float | None:
    """Extract the scenario price for {bear,base,bull} from whichever storage
    shape is populated. Phase 7.5+ research persists scenario prices in
    `per_scenario_blended_prices.{bear,base,bull}` as direct floats; some
    legacy rows use `scenarios.{bear,base,bull}.price`.
    """
    if isinstance(per_scenario_blended_prices, dict):
        v = _as_float(per_scenario_blended_prices.get(name))
        if v is not None and v > 0:
            return v
    if isinstance(scenarios_dict, dict):
        s = scenarios_dict.get(name)
        if isinstance(s, dict):
            v = _as_float(s.get("price"))
            if v is not None and v > 0:
                return v
        elif isinstance(s, (int, float)):
            v = float(s)
            if v > 0:
                return v
    return None


def _compute_scenario_expected_return(
    scenarios: dict[str, Any] | None,
    per_scenario_blended_prices: dict[str, Any] | None,
    probs: dict[str, Any] | None,
    current_price: float | None,
    horizon_months: float = 12.0,
) -> tuple[float | None, float | None, float | None, float | None]:
    """Derive (expected_annualized, bear_ret, base_ret, bull_ret) from scenario
    prices + probabilities. Returns None when data is incomplete.

    Accepts both storage shapes — Phase 7.5+'s flat
    `per_scenario_blended_prices.{bear,base,bull}` (floats) and the
    legacy `scenarios.{bear,base,bull}.price` (nested dicts).

    Annualization assumes the scenarios are a 12-month view; if the
    research horizon is actually 6mo or 18mo, we ANNUALIZE to 12mo —
    that's the convention the research card targets already.
    """
    if not current_price or current_price <= 0:
        return (None, None, None, None)
    if not isinstance(scenarios, dict) and not isinstance(per_scenario_blended_prices, dict):
        return (None, None, None, None)

    def _ret(name: str) -> float | None:
        price = _scenario_price(name, scenarios, per_scenario_blended_prices)
        if price is None:
            return None
        return (price / current_price) - 1.0

    bear_r = _ret("bear")
    base_r = _ret("base")
    bull_r = _ret("bull")

    if not isinstance(probs, dict):
        # Default 25/50/25 split when probabilities are missing.
        p_bear, p_base, p_bull = 0.25, 0.50, 0.25
    else:
        p_bear = _as_float(probs.get("bear") or probs.get("p_bear")) or 0.25
        p_base = _as_float(probs.get("base") or probs.get("p_base")) or 0.50
        p_bull = _as_float(probs.get("bull") or probs.get("p_bull")) or 0.25
        s = p_bear + p_base + p_bull
        if s > 0 and abs(s - 1.0) > 0.02:
            # Renormalize if the three don't sum to 1.
            p_bear /= s
            p_base /= s
            p_bull /= s

    # Weighted expected return. Skip scenarios with missing data.
    weighted = 0.0
    total_weight = 0.0
    for r, w in ((bear_r, p_bear), (base_r, p_base), (bull_r, p_bull)):
        if r is not None:
            weighted += r * w
            total_weight += w
    if total_weight <= 0:
        expected_ret_horizon = None
    else:
        # Scale up to horizon; the weighted number is the already-weighted
        # return across scenarios that had data.
        expected_ret_horizon = weighted / total_weight * (p_bear + p_base + p_bull)
        # Annualize: (1+r)^(12/horizon_months) - 1 when r > -1
        try:
            if expected_ret_horizon > -1:
                annual_ret = (1.0 + expected_ret_horizon) ** (12.0 / horizon_months) - 1.0
            else:
                annual_ret = expected_ret_horizon
        except (OverflowError, ValueError):
            annual_ret = expected_ret_horizon
        # Cap at +/- 200% annual to prevent a single stale row from
        # blowing up downstream Monte Carlo drift. Extreme cases
        # likely mean stale prices vs updated scenarios.
        annual_ret = max(-0.95, min(2.0, annual_ret))
        return (annual_ret, bear_r, base_r, bull_r)

    return (None, bear_r, base_r, bull_r)


def fetch_research_signals(symbols: Iterable[str]) -> dict[str, ResearchSignal]:
    """Batch-load research signals for a list of symbols.

    Returns {UPPER_SYMBOL: ResearchSignal}. Symbols with no research
    row get a minimal signal with `has_research=False` so callers can
    iterate uniformly.
    """
    syms = [str(s).strip().upper() for s in symbols if s]
    if not syms:
        return {}

    # De-dup while preserving order
    seen: set[str] = set()
    dedup: list[str] = []
    for s in syms:
        if s not in seen:
            seen.add(s)
            dedup.append(s)

    out: dict[str, ResearchSignal] = {s: ResearchSignal(symbol=s, has_research=False) for s in dedup}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            placeholders = ", ".join(f":s{i}" for i in range(len(dedup)))
            params = {f"s{i}": s for i, s in enumerate(dedup)}
            sql = f"""
                SELECT DISTINCT ON (symbol)
                       symbol, view, conviction, target_range,
                       price_snapshot, checklist_json
                FROM analyst_research
                WHERE UPPER(symbol) IN ({placeholders})
                  -- Ship-dark guard: exclude ONLY the ship-dark
                  -- expectations_engine:v1 compat rows from enrich_holdings'
                  -- research-signals fallback (closes the leak if a compat row ever
                  -- lands before the deliberate cutover). A DENYLIST, not an
                  -- allowlist: keep lead_analyst:v1 + etf_verdict_* + demo/NULL/legacy
                  -- (an allowlist would hide live ETF-verdict + demo signals this
                  -- reader serves today).
                  AND {read_pref.denylist_filter()}
                ORDER BY symbol, {read_pref.mv_prefer_order()}run_ts DESC
            """
            rows = conn.execute(text(sql), params).mappings().all()
    except Exception as exc:
        log.warning("fetch_research_signals: query failed: %s", exc)
        return out

    for row in rows:
        sym = str(row["symbol"] or "").upper().strip()
        if not sym or sym not in out:
            continue
        sig = ResearchSignal(symbol=sym, has_research=True)

        # View + conviction
        sig.view = (str(row.get("view") or "").upper() or None)
        sig.conviction = _as_int(row.get("conviction"))

        # Target range
        tr = row.get("target_range")
        if isinstance(tr, str):
            try:
                tr = json.loads(tr)
            except Exception:
                tr = None
        if isinstance(tr, dict):
            sig.expected_price = _as_float(tr.get("expected") or tr.get("target_base"))

        # Price snapshot
        ps = row.get("price_snapshot")
        if isinstance(ps, str):
            try:
                ps = json.loads(ps)
            except Exception:
                ps = None
        if isinstance(ps, dict):
            sig.current_price = _as_float(ps.get("price"))

        # Checklist json — the big research payload
        ck = row.get("checklist_json")
        if isinstance(ck, str):
            try:
                ck = json.loads(ck)
            except Exception:
                ck = None
        if not isinstance(ck, dict):
            ck = {}

        sig.sector = str(ck.get("sector") or "") or None

        # Scenarios (bear / base / bull). Phase 7.5+ stores prices as
        # `per_scenario_blended_prices.{name}` floats; legacy rows have
        # `scenarios.{name}.price` dicts. Helper accepts both.
        scenarios = ck.get("scenarios") if isinstance(ck.get("scenarios"), dict) else None
        blended_prices = (
            ck.get("per_scenario_blended_prices")
            if isinstance(ck.get("per_scenario_blended_prices"), dict)
            else None
        )
        probs = ck.get("scenario_probabilities") if isinstance(ck.get("scenario_probabilities"), dict) else None

        # Use current_price from snapshot; fall back to scenarios.base
        # when snapshot is missing (rare).
        cp = sig.current_price
        if cp is None:
            cp = _scenario_price("base", scenarios, blended_prices)
            # ^ this isn't actually the current price if we lack a snapshot;
            # it's the base scenario price. Leave it as a rough fallback
            # only when nothing else is available — returns will be 0
            # under this fallback which is a reasonable "unknown" default.
            if cp is not None:
                # Mark it to differentiate: still treat as best-effort.
                pass

        annual_ret, bear_r, base_r, bull_r = _compute_scenario_expected_return(
            scenarios, blended_prices, probs, cp
        )
        sig.scenario_expected_return_annual = annual_ret
        sig.bear_return = bear_r
        sig.base_return = base_r
        sig.bull_return = bull_r

        if isinstance(probs, dict):
            sig.bear_probability = _as_float(probs.get("bear") or probs.get("p_bear"))
            sig.base_probability = _as_float(probs.get("base") or probs.get("p_base"))
            sig.bull_probability = _as_float(probs.get("bull") or probs.get("p_bull"))

        # Per-scenario catalyst text
        per_scen = ck.get("per_scenario_assumptions")
        if isinstance(per_scen, dict):
            for name in ("bear", "base", "bull"):
                bundle = per_scen.get(name)
                if isinstance(bundle, dict):
                    cat = bundle.get("catalyst")
                    if isinstance(cat, str) and cat.strip():
                        setattr(sig, f"{name}_catalyst", cat.strip())
            # Agent's base-case forward P/E (if authored custom)
            base_bundle = per_scen.get("base")
            if isinstance(base_bundle, dict):
                fp = base_bundle.get("forward_pe")
                if isinstance(fp, dict):
                    mult = _as_float(fp.get("multiple") or fp.get("pe"))
                    sig.agent_base_forward_pe = mult
                    # Agent's implied base EPS = base_price / forward_pe_multiple.
                    # Use the actual scenario base price (not cp * (1+base_r))
                    # so we don't lose accuracy on an already-derived return.
                    base_price = _scenario_price("base", scenarios, blended_prices)
                    if mult and mult > 0 and base_price is not None and base_price > 0:
                        sig.agent_base_eps = base_price / mult

        # Caveats (severity counts)
        high_c, med_c = _count_caveats(ck.get("caveats"))
        sig.caveat_high_count = high_c
        sig.caveat_medium_count = med_c

        out[sym] = sig

    return out


def research_stress_amplifier(signal: ResearchSignal) -> float:
    """Shock-amplifier factor for a stress-test scenario.

    >1.0 ⇒ amplify adverse shocks because the holding has HIGH-severity
    caveats, LOW conviction, or a wide bear_return. 1.0 ⇒ no amplification.

    Range clamped to [1.0, 1.6] so a single holding with three HIGH
    caveats doesn't push its shock past -100%.
    """
    if not signal.has_research:
        return 1.0
    amp = 1.0
    amp += 0.15 * min(signal.caveat_high_count, 3)
    amp += 0.05 * min(signal.caveat_medium_count, 3)
    # LOW conviction adds a touch more uncertainty.
    if signal.conviction is not None and signal.conviction < 50:
        amp += 0.10
    # A wide bear return signals a heavy downside case already.
    if signal.bear_return is not None and signal.bear_return < -0.25:
        amp += 0.10
    return max(1.0, min(1.6, amp))
