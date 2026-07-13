"""Phase 7.14b — Point-in-time backtest engine (deterministic methods only).

Replays DCF (and optionally peer comps) as-of historical anchor dates using
only data filed/priced at or before the anchor. No LLM, no full Lead Analyst
loop — just the deterministic valuation math with PIT-filtered inputs.

Outputs rows to `pit_backtest_runs`:
  (anchor_date, symbol, region, method, entry_price, implied_price,
   realized_90d_return, realized_180d_return, realized_365d_return)

Composite PK `(anchor_date, symbol, region, method)` → batch reruns are
idempotent.

Consumed by the `/engines/ops/pit-backtest/recent` aggregator route which
feeds Section 2a of the founder dashboard.

## PIT feasibility (per audit on 2026-04-20)

| Method | Earliest anchor | Notes |
|---|---|---|
| DCF | 2021-04 | Limited by market_price_daily range. `company_facts.filed` is PIT-safe. |
| Peer (comps) | 2026-03-01 | `comps_analysis.run_ts` history starts 2026-03. Earlier anchors skip. |
| Forward P/E | 2026-03-23 | Needs consensus_estimates.fetched_at history. |
| PEG | 2026-03-23 | Same as Forward P/E. |
| Reverse DCF | 2026-03-23 | Needs consensus growth at anchor. |
| Consensus PT | N/A | sell_side_ratings has only 5 days of history. |

This module ships DCF + Peer today; other methods get added as their
supporting history accrues.
"""
from __future__ import annotations

import ast
import copy
import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.forward_model import (
    _extract_historical,
    _project_scenario,
    WACC_RISK_FREE,
    WACC_ERP,
)

log = logging.getLogger(__name__)

# Conservative flat WACC for PIT DCF (don't try to reconstruct historical beta).
# WACC_RISK_FREE + beta(1.0) × WACC_ERP + 1.0% market risk premium.
_PIT_DCF_WACC = WACC_RISK_FREE + 1.0 * WACC_ERP + 0.01


def _price_at_or_before(conn, symbol: str, anchor_date: str) -> float | None:
    """Return the closing price on or before anchor_date for `symbol`."""
    try:
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts <= :anchor
            ORDER BY ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if row and row[0]:
            return float(row[0])
    except Exception as e:
        log.debug("_price_at_or_before(%s, %s) failed: %s", symbol, anchor_date, e)
    return None


def _price_at_or_after(conn, symbol: str, target_date: str) -> float | None:
    """Return the earliest close on or after target_date for `symbol`."""
    try:
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts >= :target
            ORDER BY ts ASC LIMIT 1
        """), {"sym": symbol.upper(), "target": target_date}).fetchone()
        if row and row[0]:
            return float(row[0])
    except Exception as e:
        log.debug("_price_at_or_after(%s, %s) failed: %s", symbol, target_date, e)
    return None


def compute_dcf_pit(symbol: str, anchor_date: str, conn) -> float | None:
    """Compute DCF-implied equity price per share as-of `anchor_date`.

    Uses `_extract_historical(symbol, conn, anchor_date=anchor_date)` to read
    only company_facts filed at or before the anchor, then `_project_scenario`
    (pure function, no DB) for the base scenario.

    Returns None when historical data is insufficient (<3 years of pre-anchor
    filings) or projection fails.
    """
    try:
        hist = _extract_historical(symbol, conn, anchor_date=anchor_date)
    except Exception as e:
        log.debug("compute_dcf_pit(%s, %s): _extract_historical failed: %s",
                  symbol, anchor_date, e)
        return None
    if not hist:
        return None

    try:
        sc = _project_scenario(
            historical=hist,
            scenario="base",
            consensus_anchor=None,  # don't use NTM consensus — would leak future
            wacc=_PIT_DCF_WACC,
            assumptions=None,
            wacc_curve_bps=None,
        )
        price = sc.get("implied_price")
        if price is None or not isinstance(price, (int, float)):
            return None
        if price <= 0 or price > 1e6:  # sanity — reject degenerate outputs
            return None
        return float(price)
    except Exception as e:
        log.debug("compute_dcf_pit(%s, %s): project failed: %s",
                  symbol, anchor_date, e)
        return None


def compute_peer_pit(symbol: str, anchor_date: str, conn) -> float | None:
    """Return the regression_implied_value from the closest comps_analysis row
    with run_ts <= anchor_date. Returns None if no historical comps run exists
    before the anchor (pre-2026-03-01 anchors will typically return None).
    """
    try:
        row = conn.execute(text("""
            SELECT regression_implied_value
            FROM comps_analysis
            WHERE symbol = :sym AND run_ts <= :anchor
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if row and row[0] is not None:
            v = float(row[0])
            if v > 0 and v < 1e6:
                return v
    except Exception as e:
        log.debug("compute_peer_pit(%s, %s) failed: %s", symbol, anchor_date, e)
    return None


def _parse_multiples_blob(raw: Any) -> dict | None:
    """`comps_analysis.peer_median_multiples` is JSONB on Postgres but
    sometimes round-trips through a Python repr (single quotes) on SQLite
    fixtures. Tolerate both forms.
    """
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            try:
                v = ast.literal_eval(raw)
                return v if isinstance(v, dict) else None
            except Exception:
                return None
    return None


def compute_forward_pe_pit(symbol: str, anchor_date: str, conn) -> float | None:
    """Forward-P/E implied price = next-period EPS estimate × peer-median forward P/E.

    Inputs (both PIT-filtered):
      • `consensus_estimates.eps_est_mean` for the nearest forward `period_end`
        with `fetched_at <= anchor_date`. Picking the closest forward period
        anchors the multiple to a real "NTM" estimate available at that date.
      • `comps_analysis.peer_median_multiples.pe` for the most recent
        `run_ts <= anchor_date`. The peer-median P/E is the cross-sectional
        anchor that this method uses INSTEAD of the subject's own DCF.

    Returns None when either input is missing or out of sane bounds. PIT
    anchors before 2026-03-23 (consensus_estimates history) typically skip.
    """
    try:
        eps_row = conn.execute(text("""
            SELECT eps_est_mean
            FROM consensus_estimates
            WHERE symbol = :sym
              AND fetched_at <= :anchor
              AND eps_est_mean IS NOT NULL
              AND eps_est_mean > 0
              AND period_end >= :anchor
            ORDER BY period_end ASC, fetched_at DESC
            LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if not eps_row or not eps_row[0]:
            return None
        eps = float(eps_row[0])

        pe_row = conn.execute(text("""
            SELECT peer_median_multiples
            FROM comps_analysis
            WHERE symbol = :sym AND run_ts <= :anchor
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        multiples = _parse_multiples_blob(pe_row[0] if pe_row else None) or {}
        pe_mult = multiples.get("pe")
        if pe_mult is None:
            return None
        pe_mult = float(pe_mult)
        if pe_mult <= 0 or pe_mult > 200:
            return None

        price = eps * pe_mult
        if price <= 0 or price > 1e6:
            return None
        return price
    except Exception as e:
        log.debug("compute_forward_pe_pit(%s, %s) failed: %s", symbol, anchor_date, e)
        return None


def compute_peer_multiples_pit(symbol: str, anchor_date: str, conn) -> float | None:
    """EV/EBITDA-implied price = peer-median EV/EBITDA × subject EBITDA TTM,
    bridged to equity per share via PIT shares + net debt.

    Distinct from `compute_peer_pit` (which reads the precomputed
    `regression_implied_value`). This variant mirrors the LA Phase 7.6
    `peer_multiples` method: deterministic application of a peer multiple to
    the subject's actual financial.

    Inputs (PIT-filtered):
      • Peer median EV/EBITDA from `comps_analysis.peer_median_multiples.ev_ebitda`
      • Subject EBITDA TTM derived from `_extract_historical(anchor_date)`
        (latest_revenue × ebitda_margin_latest)
      • Net debt = total_debt − cash; shares = shares_outstanding
    """
    try:
        pe_row = conn.execute(text("""
            SELECT peer_median_multiples
            FROM comps_analysis
            WHERE symbol = :sym AND run_ts <= :anchor
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        multiples = _parse_multiples_blob(pe_row[0] if pe_row else None) or {}
        ev_ebitda = multiples.get("ev_ebitda")
        if ev_ebitda is None:
            return None
        ev_ebitda = float(ev_ebitda)
        if ev_ebitda <= 0 or ev_ebitda > 100:
            return None

        hist = _extract_historical(symbol, conn, anchor_date=anchor_date)
        if not hist:
            return None
        rev = hist.get("latest_revenue")
        margin = hist.get("ebitda_margin_latest")
        shares = hist.get("shares_outstanding")
        if not rev or not margin or not shares or shares <= 0:
            return None

        ebitda_ttm = float(rev) * float(margin)
        if ebitda_ttm <= 0:
            return None

        net_debt = float(hist.get("total_debt") or 0) - float(hist.get("cash_and_equivalents") or 0)
        ev = ev_ebitda * ebitda_ttm
        equity = ev - net_debt
        if equity <= 0:
            return None
        price = equity / float(shares)
        if price <= 0 or price > 1e6:
            return None
        return price
    except Exception as e:
        log.debug("compute_peer_multiples_pit(%s, %s) failed: %s", symbol, anchor_date, e)
        return None


def compute_consensus_pt_pit(symbol: str, anchor_date: str, conn) -> float | None:
    """PIT sell-side consensus price target.

    `sell_side_ratings.run_ts` history started ~2026-04-25 — ~99% of the
    historical anchor grid (Oct 2024 → mid-Apr 2026) returns None. Coverage
    grows automatically as new run_ts entries accrue. No backfill.
    """
    try:
        row = conn.execute(text("""
            SELECT target_mean FROM sell_side_ratings
            WHERE symbol = :sym AND run_ts <= :anchor
              AND target_mean IS NOT NULL AND target_mean > 0
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if not row or not row[0]:
            return None
        v = float(row[0])
        if v <= 0 or v > 1e6:
            return None
        return v
    except Exception as e:
        log.debug("compute_consensus_pt_pit(%s, %s) failed: %s", symbol, anchor_date, e)
        return None


def run_anchor(
    anchor_date: str,
    symbols: list[str],
    region: str = "us",
    conn=None,
) -> dict[str, int]:
    """Compute PIT method prices + forward returns for `symbols` at `anchor_date`.

    Writes rows to `pit_backtest_runs` idempotently (composite PK upsert).
    Returns counters for what succeeded / was skipped.
    """
    now_utc = datetime.now(timezone.utc)
    eng = None
    if conn is None:
        eng = get_engine()
        conn = eng.connect()

    try:
        anchor_dt = datetime.fromisoformat(anchor_date).replace(tzinfo=timezone.utc)
    except ValueError:
        return {"skipped": len(symbols), "reason": "bad_anchor_date"}

    # Forward-return target dates (string form for SQL)
    def _plus(days: int) -> str:
        from datetime import timedelta
        return (anchor_dt.replace(tzinfo=timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")

    stats: dict[str, int] = {
        "attempted": 0,
        "dcf_written": 0,
        "peer_written": 0,
        "forward_pe_written": 0,
        "peer_multiples_written": 0,
        "consensus_pt_written": 0,
        "no_entry_price": 0,
    }
    dialect = conn.engine.dialect.name if hasattr(conn, "engine") else "postgresql"

    def _upsert(sym: str, method: str, entry_price: float | None,
                implied_price: float | None, r90: float | None,
                r180: float | None, r365: float | None) -> None:
        params = {
            "ad": anchor_date, "sym": sym.upper(), "region": region,
            "method": method, "ep": entry_price, "ip": implied_price,
            "r90": r90, "r180": r180, "r365": r365,
            "ca": now_utc.isoformat(),
        }
        if dialect == "postgresql":
            conn.execute(text("""
                INSERT INTO pit_backtest_runs
                  (anchor_date, symbol, region, method, entry_price, implied_price,
                   realized_90d_return, realized_180d_return, realized_365d_return,
                   computed_at)
                VALUES (:ad, :sym, :region, :method, :ep, :ip, :r90, :r180, :r365, :ca)
                ON CONFLICT (anchor_date, symbol, region, method) DO UPDATE SET
                  entry_price = EXCLUDED.entry_price,
                  implied_price = EXCLUDED.implied_price,
                  realized_90d_return = EXCLUDED.realized_90d_return,
                  realized_180d_return = EXCLUDED.realized_180d_return,
                  realized_365d_return = EXCLUDED.realized_365d_return,
                  computed_at = EXCLUDED.computed_at
            """), params)
        else:
            conn.execute(text("""
                INSERT OR REPLACE INTO pit_backtest_runs
                  (anchor_date, symbol, region, method, entry_price, implied_price,
                   realized_90d_return, realized_180d_return, realized_365d_return,
                   computed_at)
                VALUES (:ad, :sym, :region, :method, :ep, :ip, :r90, :r180, :r365, :ca)
            """), params)

    for sym in symbols:
        stats["attempted"] += 1
        entry_price = _price_at_or_before(conn, sym, anchor_date)
        if entry_price is None or entry_price <= 0:
            stats["no_entry_price"] += 1
            continue

        # Realized returns — only fill if market data exists at target date
        def _ret(days: int) -> float | None:
            p = _price_at_or_after(conn, sym, _plus(days))
            if p is None or p <= 0:
                return None
            # Anti-look-ahead: if target_date > now - 1d, skip (not matured)
            from datetime import timedelta
            target_dt = anchor_dt + timedelta(days=days)
            if target_dt > now_utc - timedelta(days=1):
                return None
            return (p - entry_price) / entry_price

        r90 = _ret(90)
        r180 = _ret(180)
        r365 = _ret(365)

        # DCF
        dcf_price = compute_dcf_pit(sym, anchor_date, conn)
        if dcf_price is not None:
            _upsert(sym, "dcf", entry_price, dcf_price, r90, r180, r365)
            stats["dcf_written"] += 1

        # Peer regression (only fires for anchors ≥ 2026-03-01 with comps_analysis history)
        peer_price = compute_peer_pit(sym, anchor_date, conn)
        if peer_price is not None:
            _upsert(sym, "peer", entry_price, peer_price, r90, r180, r365)
            stats["peer_written"] += 1

        # Forward P/E — typically fires for anchors ≥ 2026-03-23 (consensus_estimates history)
        fwd_pe_price = compute_forward_pe_pit(sym, anchor_date, conn)
        if fwd_pe_price is not None:
            _upsert(sym, "forward_pe", entry_price, fwd_pe_price, r90, r180, r365)
            stats["forward_pe_written"] += 1

        # Peer multiples (peer-EV/EBITDA × subject EBITDA TTM) — fires when comps + filings available
        peer_mult_price = compute_peer_multiples_pit(sym, anchor_date, conn)
        if peer_mult_price is not None:
            _upsert(sym, "peer_multiples", entry_price, peer_mult_price, r90, r180, r365)
            stats["peer_multiples_written"] += 1

        # Consensus PT — typically fires only for anchors ≥ 2026-04-25 (sell_side_ratings history)
        consensus_pt_price = compute_consensus_pt_pit(sym, anchor_date, conn)
        if consensus_pt_price is not None:
            _upsert(sym, "consensus_pt", entry_price, consensus_pt_price, r90, r180, r365)
            stats["consensus_pt_written"] += 1

    try:
        conn.commit()
    except Exception:
        pass

    if eng is not None:
        try:
            conn.close()
        except Exception:
            pass

    return stats


# ===========================================================================
# ENGINE mode — anchored blind-PIT replay of the Expectations Engine (PR-5.2)
# ===========================================================================
#
# run_engine_pit replays the FULL expectations engine (prior_assembler →
# grader seats → aggregator → calibration) as-of a historical anchor with
# PIT-safe inputs, and records an EXPLICIT LEAKAGE ACCOUNTING alongside the
# distribution. It is the honest substrate the regression suite scores: it never
# claims a clean point-in-time when a read leaked — it records exactly how
# contaminated the replay is (leakage_score ∈ [0,1]).
#
# The CLEAN default is run_llm=False (deterministic grader seats only → zero LLM
# contamination). The LLM path is allowed but records llm_cutoff_ok (whether the
# seat model's declared training cutoff predates the anchor); when it doesn't, the
# leakage_score is dominated by the LLM contamination, honestly.

_PIT_ENGINE_MODEL_VERSION = "expectations_engine:v1"
_PIT_ENGINE_HORIZON = 365

# Seats reading current-only sources — counted as leaked in a PIT replay when
# they actually contributed a non-abstaining vote (they have no as_of filter).
_PIT_CURRENT_ONLY_SEATS = ("options_implied", "seat_scenario_prior")


def _pit_engine_enabled() -> bool:
    try:
        from ..core.config import settings
        return bool(getattr(settings, "XE_PIT_ENGINE_ENABLED", False))
    except Exception:
        import os
        return os.getenv("XE_PIT_ENGINE_ENABLED", "0").lower() in ("1", "true", "yes")


def _pit_asof_calibration_enabled() -> bool:
    """E0.1 — whether the PIT replay consumes the AS-OF interval-calibration map
    (re-fit from only pre-anchor resolutions) instead of the live, mutated-in-
    place interval_calibration_maps table. Default ON: with today's fully-cold
    table the as-of map == the cold-start map, so replays are byte-identical;
    once maps mature the as-of path is the PIT-correct one. XE_PIT_ASOF_CALIBRATION=0
    restores the old (leaky, detection-only) behavior."""
    import os
    return os.getenv("XE_PIT_ASOF_CALIBRATION", "1").lower() in ("1", "true", "yes")


def _pit_llm_cutoff_ok(anchor_date: str) -> bool:
    """Whether a configured LLM-seat training cutoff predates the anchor (so the
    LLM could not have memorized post-anchor facts). XE_PIT_LLM_CUTOFF is a
    YYYY-MM-DD; unset → False (unknown = assume contaminated, honestly)."""
    import os
    cutoff = os.getenv("XE_PIT_LLM_CUTOFF", "").strip()
    if not cutoff:
        return False
    try:
        # CLEAN ⟺ the model's training cutoff is at/before the anchor, so it could
        # not have memorized any post-anchor fact. (Earlier this was inverted —
        # `anchor_date <= cutoff` — which marked anchors AFTER the cutoff, the
        # genuinely-clean forward case, as contaminated; it only escaped notice
        # because the first blind test anchored exactly AT the cutoff, where both
        # directions agree by equality.)
        return cutoff <= anchor_date  # lexical YYYY-MM-DD compare is correct
    except Exception:
        return False


def _matured_ret(conn, symbol: str, region: str, anchor_dt: datetime,
                 entry_price: float, days: int) -> float | None:
    """Realized return from the anchor price to the close on/after anchor+days.
    Returns None while the window is unmatured (anti-look-ahead) or price is
    missing."""
    from datetime import timedelta
    target_dt = anchor_dt + timedelta(days=days)
    now_utc = datetime.now(timezone.utc)
    if target_dt > now_utc - timedelta(days=1):
        return None
    p = _price_at_or_after(conn, symbol, target_dt.strftime("%Y-%m-%d"))
    if p is None or p <= 0 or entry_price <= 0:
        return None
    return (p - entry_price) / entry_price


def _scale_nested_float(root: dict, path: tuple[str, ...], mult: float) -> bool:
    cur = root
    for key in path[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            return False
        cur = nxt
    key = path[-1]
    try:
        value = cur.get(key)
        if value is None:
            return False
        cur[key] = float(value) * float(mult)
        return True
    except (TypeError, ValueError):
        return False


def _apply_premc_prior_width_overrides(
    prior: dict, overrides: dict | None
) -> tuple[dict, dict]:
    """Eval-only input-band calibration for the deterministic MC bridge.

    This runs before forecast_aggregator.aggregate(), so the changed fields are
    consumed as actual prior/posterior input uncertainty by the MC kernel rather
    than being applied as a cosmetic output quantile squeeze.
    """
    if not overrides:
        return prior, {}
    out = copy.deepcopy(prior)
    prov: dict[str, Any] = {"kind": "premc_input_width", "applied": {}}

    driver_mult = overrides.get("driver_sigma_mult")
    if driver_mult is not None:
        try:
            m = max(0.0, float(driver_mult))
        except (TypeError, ValueError):
            m = 1.0
        applied = []
        for path in (
            ("params", "growth_y1", "sd"),
            ("params", "growth_2_5", "sd"),
            ("params", "margin", "mstar_sd"),
            ("params", "terminal", "g_sd"),
        ):
            if _scale_nested_float(out, path, m):
                applied.append(".".join(path))
        prov["applied"]["driver_sigma_mult"] = {"mult": m, "paths": applied}

    exit_mult = overrides.get("terminal_exit_multiple_sd_mult")
    if exit_mult is None:
        exit_mult = overrides.get("exit_multiple_sd_mult")
    if exit_mult is not None:
        try:
            m = max(0.0, float(exit_mult))
        except (TypeError, ValueError):
            m = 1.0
        applied = _scale_nested_float(out, ("params", "terminal", "exit_multiple_sd"), m)
        prov["applied"]["terminal_exit_multiple_sd_mult"] = {
            "mult": m, "applied": bool(applied)}

    return out, prov


def _apply_premc_seat_width_overrides(
    seats_res: dict, overrides: dict | None
) -> tuple[dict, dict]:
    """Eval-only scaling of authored seat deltas before aggregation."""
    if not overrides or overrides.get("seat_delta_mult") is None:
        return seats_res, {}
    try:
        mult = float(overrides.get("seat_delta_mult"))
    except (TypeError, ValueError):
        mult = 1.0
    out = copy.deepcopy(seats_res)
    n_scaled = 0
    for seat in out.get("seats") or []:
        for notch in seat.get("notches") or []:
            try:
                notch["delta_sigma"] = float(notch.get("delta_sigma") or 0) * mult
                n_scaled += 1
            except (TypeError, ValueError):
                continue
    return out, {
        "kind": "premc_seat_delta",
        "applied": {"seat_delta_mult": mult, "n_notches_scaled": n_scaled},
    }


def run_engine_pit(symbol: str, anchor_date: str, region: str = "us", *,
                   conn=None, run_llm: bool = False, seed: int = 12345,
                   persist: bool | None = None,
                   asof_calibration: bool | None = None,
                   seat_impl: str = "notch",
                   seats_override: dict | None = None,
                   horizon_days_override: int | None = None,
                   premc_width_overrides: dict | None = None) -> dict:
    """Anchored blind-PIT replay of the Expectations Engine for one symbol.

    Returns {ok, symbol, anchor_date, invertible, abstained, reason,
             spot_at_anchor, fair_value{p10,p50,p90}, upside_pct,
             p_beat_sector_pct, leakage_score, llm_cutoff_ok, leakage_report,
             realized_90d/180d/365d, ...}. Never raises.

    run_llm=False (default) = the PIT-CLEAN deterministic-seat replay. The prior
    is inversion-anchored to the ANCHOR price (not today's) and the two dated
    deterministic seats read only data ≤ anchor; the reads that cannot be
    anchor-filtered (guidance track record, base-rate cohort snapshot, WACC
    beta/rates, idio-vol) are recorded in leakage_report, never hidden.

    seats_override: HARNESS-ONLY escape hatch (used by kernel_confirm.py). When
    provided, the ENTIRE seat-building branch (both seat_impl=="analyst_v3" and
    the default forecast_seats.run_seats_for_symbol call) is skipped — seats_res
    is set to this dict directly and every downstream step (aggregation,
    calibration, de-bias, realized, persistence) runs UNCHANGED. This makes it
    possible to inject previously-collected (cached) seat outputs — e.g. an LLM
    analyst seat pulled from a prior run — through the REAL aggregator + kernel
    with ZERO new LLM calls in this function. `run_llm` is NOT altered by this
    path; pass it explicitly to control leakage accounting (llm_cutoff_ok) —
    when the injected seats genuinely came from an LLM, callers should still
    pass run_llm=True even though no LLM call happens HERE. Default None →
    zero behavior change vs today.

    horizon_days_override: HARNESS-ONLY. When set, prices fair_value/upside_pct
    at THIS horizon instead of the module default _PIT_ENGINE_HORIZON (365) —
    both the aggregator's `horizon_days` and the interval-calibration map
    lookup (`load_map`/`load_map_asof`) use it. Lets a caller re-price the SAME
    seats_override at a different horizon (e.g. 180d) with zero new LLM calls —
    only the deterministic kernel re-runs. Default None → identical to today
    (uses _PIT_ENGINE_HORIZON everywhere it always did).

    premc_width_overrides: HARNESS-ONLY. Optional default-off input-band
    calibration applied BEFORE aggregation/MC. Supported keys:
    `driver_sigma_mult`, `terminal_exit_multiple_sd_mult`, `seat_delta_mult`.
    This exists to test narrower input distributions without changing the live
    pricing path or applying an output-only quantile squeeze."""
    from datetime import timezone as _tz
    from ..engines.expectations import prior_assembler, forecast_seats
    from ..engines.expectations import forecast_aggregator, interval_calibration as ic
    from ..engines.expectations import expectations_pipeline as xp

    sym = (symbol or "").strip().upper()
    result: dict[str, Any] = {
        "ok": True, "symbol": sym, "anchor_date": anchor_date, "region": region,
        "run_llm": bool(run_llm), "seed": seed, "model_version": _PIT_ENGINE_MODEL_VERSION,
        "invertible": False, "abstained": False, "reason": None,
        "spot_at_anchor": None, "fair_value": None, "upside_pct": None,
        "p_beat_sector_pct": None, "leakage_score": None,
        "llm_cutoff_ok": (True if not run_llm else _pit_llm_cutoff_ok(anchor_date)),
        "leakage_report": None,
        "realized_90d_return": None, "realized_180d_return": None,
        "realized_365d_return": None,
    }
    if not sym:
        return {**result, "ok": False, "reason": "no_symbol"}
    try:
        anchor_dt = datetime.fromisoformat(anchor_date).replace(tzinfo=_tz.utc)
    except ValueError:
        return {**result, "ok": False, "reason": "bad_anchor_date"}

    horizon = (int(horizon_days_override) if horizon_days_override is not None
               else _PIT_ENGINE_HORIZON)
    if horizon_days_override is not None:
        result["horizon_days"] = horizon

    owns = conn is None
    if owns:
        conn = get_engine().connect()
    try:
        pd = prior_assembler.build_distribution(
            sym, region, conn=conn, seed=seed, anchor_date=anchor_date,
            anchor_pit=True)
        prior = (pd or {}).get("prior") or {}
        prior, _premc_prior_prov = _apply_premc_prior_width_overrides(
            prior, premc_width_overrides)
        leak = prior.get("leakage_report") or {"anchored": [], "leaked": []}
        result["leakage_report"] = leak
        spot = (pd or {}).get("spot") or prior.get("spot")
        result["spot_at_anchor"] = spot
        sector = (pd or {}).get("sector") or prior.get("sector")

        if not pd or not pd.get("invertible") or not prior.get("invertible"):
            # a valid PIT outcome (bank routing → abstain, sparse data)
            result["abstained"] = True
            result["reason"] = (pd or {}).get("reason", "prior_not_invertible")
            result["leakage_score"] = _pit_leakage_score(leak, [], run_llm,
                                                          result["llm_cutoff_ok"])
            _pit_realized(conn, sym, region, anchor_dt, spot, result)
            _maybe_persist_pit(conn, result, persist)
            return result

        if seats_override is not None:
            # HARNESS-ONLY: skip seat-building entirely, use injected seats.
            # Zero new LLM calls happen in this function on this path.
            seats_res = seats_override
        elif seat_impl == "analyst_v3":
            # HARNESS-ONLY inversion-informed analyst pod (Sprint-1 E1.1 screen).
            # Imported LAZILY so the default "notch" path has ZERO import-time
            # effect from this branch. Same return shape as run_seats_for_symbol.
            from . import analyst_seat_v3
            seats_res = analyst_seat_v3.run_analyst_pod(
                sym, region, conn=conn, as_of=anchor_date, run_llm=run_llm,
                seed=seed)
        else:
            seats_res = forecast_seats.run_seats_for_symbol(
                sym, region, conn=conn, as_of=anchor_date, run_llm=run_llm)
        seats_res, _premc_seat_prov = _apply_premc_seat_width_overrides(
            seats_res, premc_width_overrides)
        seats = seats_res.get("seats") or []
        if _premc_prior_prov or _premc_seat_prov:
            result["premc_width_overrides"] = {
                "requested": premc_width_overrides or {},
                "prior": _premc_prior_prov,
                "seats": _premc_seat_prov,
            }
        # how many claim-cited notches the LLM evidence layer actually applied —
        # 0 means the correction channel was inert (no claims to cite / run_llm
        # off), which the regression suite uses to scope claim-dependent asserts.
        result["n_llm_notches"] = sum(
            len(s.get("notches") or []) for s in seats
            if s.get("seat_kind") == "llm" and not s.get("abstained"))

        agg = forecast_aggregator.aggregate(
            sym, region, prior, seats, conn=conn,
            horizon_days=horizon, n=None, seed=seed)
        if not agg.get("ok") or not agg.get("invertible"):
            result["abstained"] = True
            result["reason"] = agg.get("reason", "aggregate_failed")
            result["leakage_score"] = _pit_leakage_score(leak, seats, run_llm,
                                                          result["llm_cutoff_ok"])
            _pit_realized(conn, sym, region, anchor_dt, spot, result)
            _maybe_persist_pit(conn, result, persist)
            return result

        # calibration + width control — same TRANSFORMS as the live pipeline so
        # the PIT output shape matches production exactly. The MAP feeding them
        # is, by default, the PIT-correct AS-OF map (E0.1): re-fit from ONLY
        # resolutions resolved strictly before the anchor, never read from the
        # mutated-in-place interval_calibration_maps table. With a fully-cold
        # table (today) the as-of map == the cold-start map, so output is
        # byte-identical to the old load_map path.
        use_asof_cal = (_pit_asof_calibration_enabled()
                        if asof_calibration is None else bool(asof_calibration))
        result["asof_calibration"] = use_asof_cal
        if use_asof_cal:
            cal_map = ic.load_map_asof(sector, horizon, conn=conn,
                                       as_of=anchor_date, region=region)
        else:
            cal_map = ic.load_map(sector, horizon, conn=conn)

        # PIT-honesty (review finding #2): the interval calibration map + the
        # aggregator's per-cell skill weights are learned from resolutions
        # accumulated up to TODAY (and the map is mutated by the coverage
        # autopilot from post-anchor coverage), so a MATURE map / non-empty skill
        # table contaminates the anchored replay. Record them ONLY when mature —
        # a cold-start map (fixed widen_mult, no isotonic bins, bypassed
        # logit-shrink) + empty cell-skill (equal weights) carry NO post-anchor
        # information, so labeling them leaked would itself be dishonest.
        # E0.1: on the as-of path a MATURE map is fit from strictly-pre-anchor
        # resolutions → it is now an ANCHORED input, not a leak; the leak flag
        # only fires when the live (post-anchor-mutated) map is in use.
        # cell_skill_weights remain unanchored either way — keep flagging them.
        extra_leaked = []
        extra_anchored = []
        if cal_map and not cal_map.get("is_cold_start", True):
            if use_asof_cal:
                extra_anchored.append("interval_calibration_map")
            else:
                extra_leaked.append("interval_calibration_map")
        if agg.get("used_skill_weights"):
            extra_leaked.append("cell_skill_weights")
        if extra_leaked or extra_anchored:
            leak = {"anchored": list((leak or {}).get("anchored") or []) + extra_anchored,
                    "leaked": list((leak or {}).get("leaked") or []) + extra_leaked,
                    "consensus_available": (leak or {}).get("consensus_available")}
            result["leakage_report"] = leak

        raw_q = (agg.get("fair_value") or {}).get("quantiles") or {}
        widened_q = ic.widen_quantiles(raw_q, cal_map=cal_map)
        widened_q = xp._winsor_final_quantiles(widened_q, spot)
        # CONVERGENCE κ (A1) — the LAST re-centering of the published fair value,
        # applied at the SAME final-quantile site as the live pipeline (after
        # winsor, downstream of all source de-bias) so the backtest scores the
        # exact published quantiles. Default κ=1.0 → identity (byte-identical).
        _kappa_prov: dict = {}
        widened_q = xp._apply_convergence_kappa(widened_q, spot, _kappa_prov)
        if _kappa_prov.get("fv_convergence"):
            result["fv_convergence"] = _kappa_prov["fv_convergence"]
        # GAP CAP (roadmap D interim) — per-name adaptive κ that clamps ONLY the
        # extreme gaps, applied at the SAME site as the live pipeline (after κ,
        # before width) so the backtest scores the exact published quantiles.
        # Default XE_FV_GAP_CAP unset/"0" → disabled (byte-identical).
        _gap_cap_prov: dict = {}
        widened_q = xp._apply_gap_cap(widened_q, spot, _gap_cap_prov)
        if _gap_cap_prov.get("fv_gap_cap"):
            result["fv_gap_cap"] = _gap_cap_prov["fv_gap_cap"]
        # WIDTH SCALE (B) — the LAST spread adjustment, applied at the SAME site
        # as the live pipeline (right after κ) so the backtest scores the exact
        # published quantiles. Default scale=1.0 → identity (byte-identical).
        _width_prov: dict = {}
        widened_q = xp._apply_width_scale(widened_q, spot, _width_prov)
        if _width_prov.get("fv_width_scale"):
            result["fv_width_scale"] = _width_prov["fv_width_scale"]
        baseline_p = xp._baseline_p_beat(seats)
        raw_p_beat = xp._p_beat_sector(widened_q, spot, agg.get("p_exceed"))
        cal = ic.calibrate_probability(raw_p_beat, baseline_p=baseline_p,
                                       cal_map=cal_map)
        p_beat_pct = round(float(cal["calibrated"]) * 100.0, 1)
        p50 = widened_q.get("p50")
        upside = round(p50 / spot - 1.0, 4) if (p50 and spot and spot > 0) else None

        result["invertible"] = True
        result["fair_value"] = {"p10": widened_q.get("p10"), "p50": p50,
                                "p90": widened_q.get("p90")}
        result["upside_pct"] = upside
        result["p_beat_sector_pct"] = p_beat_pct
        result["n_seats_used"] = agg.get("n_seats_used")
        result["leakage_score"] = _pit_leakage_score(leak, seats, run_llm,
                                                      result["llm_cutoff_ok"])
        _pit_realized(conn, sym, region, anchor_dt, spot, result)
        _maybe_persist_pit(conn, result, persist)
        return result
    except Exception as e:
        log.warning("run_engine_pit(%s @ %s) failed: %s", sym, anchor_date, e)
        return {**result, "ok": False, "reason": f"error:{e}"}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _pit_realized(conn, sym, region, anchor_dt, spot, result: dict) -> None:
    if not spot or spot <= 0:
        return
    result["realized_90d_return"] = _matured_ret(conn, sym, region, anchor_dt, spot, 90)
    result["realized_180d_return"] = _matured_ret(conn, sym, region, anchor_dt, spot, 180)
    result["realized_365d_return"] = _matured_ret(conn, sym, region, anchor_dt, spot, 365)


def _pit_leakage_score(leak: dict, seats: list, run_llm: bool,
                       llm_cutoff_ok: bool) -> float:
    """Fraction of the engine's inputs that could NOT be anchor-filtered
    (0 = fully clean PIT, 1 = fully contaminated). Deterministic reads: the
    ratio of leaked vs anchored sources + any non-abstaining current-only seat.
    LLM path: if the seat model's cutoff does not predate the anchor, the LLM
    contamination dominates → floored at 0.75."""
    anchored = list((leak or {}).get("anchored") or [])
    leaked = list((leak or {}).get("leaked") or [])
    for s in (seats or []):
        if s.get("seat_id") in _PIT_CURRENT_ONLY_SEATS and not s.get("abstained"):
            leaked.append(f"seat:{s.get('seat_id')}")
    total = len(anchored) + len(leaked)
    base = (len(leaked) / total) if total else 1.0
    if run_llm and not llm_cutoff_ok:
        return round(min(1.0, max(base, 0.75)), 3)
    return round(base, 3)


def _maybe_persist_pit(conn, result: dict, persist: bool | None) -> None:
    """Upsert one pit_engine_runs row. Gated by XE_PIT_ENGINE_ENABLED unless
    persist is explicitly True/False. Savepoint-wrapped; bool-safe binds. Never
    raises."""
    do = _pit_engine_enabled() if persist is None else bool(persist)
    if not do:
        return
    is_sqlite = conn.engine.dialect.name == "sqlite"
    lr_ph = ":lr" if is_sqlite else "CAST(:lr AS jsonb)"
    fv = result.get("fair_value") or {}
    reasons = result.get("reason")
    params = {
        "ad": result["anchor_date"], "sym": result["symbol"],
        "reg": result.get("region", "us"), "mv": _PIT_ENGINE_MODEL_VERSION,
        "seed": result.get("seed"),
        "rl": bool(result.get("run_llm")),
        "inv": bool(result.get("invertible")),
        "ab": bool(result.get("abstained")),
        "ar": (str(reasons)[:200] if reasons else None),
        "spot": result.get("spot_at_anchor"),
        "p10": fv.get("p10"), "p50": fv.get("p50"), "p90": fv.get("p90"),
        "up": result.get("upside_pct"), "pb": result.get("p_beat_sector_pct"),
        "ls": result.get("leakage_score"),
        "co": bool(result.get("llm_cutoff_ok")),
        "lr": json.dumps(result.get("leakage_report") or {}, default=str),
        "r90": result.get("realized_90d_return"),
        "r180": result.get("realized_180d_return"),
        "r365": result.get("realized_365d_return"),
        "ca": datetime.now(timezone.utc).isoformat(),
    }
    try:
        with conn.begin_nested():
            if is_sqlite:
                conn.execute(text(f"""
                    INSERT INTO pit_engine_runs
                      (anchor_date, symbol, region, model_version, seed, run_llm,
                       invertible, abstained, abstain_reasons, spot_at_anchor,
                       fv_p10, fv_p50, fv_p90, upside_pct, p_beat_sector_pct,
                       leakage_score, llm_cutoff_ok, leakage_report_json,
                       realized_90d_return, realized_180d_return,
                       realized_365d_return, computed_at)
                    VALUES (:ad, :sym, :reg, :mv, :seed, :rl, :inv, :ab, :ar,
                            :spot, :p10, :p50, :p90, :up, :pb, :ls, :co, {lr_ph},
                            :r90, :r180, :r365, :ca)
                    ON CONFLICT(anchor_date, symbol, region, model_version, run_llm)
                    DO UPDATE SET
                      seed=excluded.seed, invertible=excluded.invertible,
                      abstained=excluded.abstained,
                      abstain_reasons=excluded.abstain_reasons,
                      spot_at_anchor=excluded.spot_at_anchor,
                      fv_p10=excluded.fv_p10, fv_p50=excluded.fv_p50,
                      fv_p90=excluded.fv_p90, upside_pct=excluded.upside_pct,
                      p_beat_sector_pct=excluded.p_beat_sector_pct,
                      leakage_score=excluded.leakage_score,
                      llm_cutoff_ok=excluded.llm_cutoff_ok,
                      leakage_report_json=excluded.leakage_report_json,
                      realized_90d_return=excluded.realized_90d_return,
                      realized_180d_return=excluded.realized_180d_return,
                      realized_365d_return=excluded.realized_365d_return,
                      computed_at=excluded.computed_at
                """), params)
            else:
                conn.execute(text(f"""
                    INSERT INTO pit_engine_runs
                      (anchor_date, symbol, region, model_version, seed, run_llm,
                       invertible, abstained, abstain_reasons, spot_at_anchor,
                       fv_p10, fv_p50, fv_p90, upside_pct, p_beat_sector_pct,
                       leakage_score, llm_cutoff_ok, leakage_report_json,
                       realized_90d_return, realized_180d_return,
                       realized_365d_return, computed_at)
                    VALUES (:ad, :sym, :reg, :mv, :seed, :rl, :inv, :ab, :ar,
                            :spot, :p10, :p50, :p90, :up, :pb, :ls, :co, {lr_ph},
                            :r90, :r180, :r365, :ca)
                    ON CONFLICT (anchor_date, symbol, region, model_version, run_llm)
                    DO UPDATE SET
                      seed=EXCLUDED.seed, invertible=EXCLUDED.invertible,
                      abstained=EXCLUDED.abstained,
                      abstain_reasons=EXCLUDED.abstain_reasons,
                      spot_at_anchor=EXCLUDED.spot_at_anchor,
                      fv_p10=EXCLUDED.fv_p10, fv_p50=EXCLUDED.fv_p50,
                      fv_p90=EXCLUDED.fv_p90, upside_pct=EXCLUDED.upside_pct,
                      p_beat_sector_pct=EXCLUDED.p_beat_sector_pct,
                      leakage_score=EXCLUDED.leakage_score,
                      llm_cutoff_ok=EXCLUDED.llm_cutoff_ok,
                      leakage_report_json=EXCLUDED.leakage_report_json,
                      realized_90d_return=EXCLUDED.realized_90d_return,
                      realized_180d_return=EXCLUDED.realized_180d_return,
                      realized_365d_return=EXCLUDED.realized_365d_return,
                      computed_at=EXCLUDED.computed_at
                """), params)
        try:
            conn.commit()
        except Exception:
            pass
    except Exception as e:
        log.warning("_maybe_persist_pit(%s) failed: %s", result.get("symbol"), e)
