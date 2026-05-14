from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone
from statistics import median
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Tunables — all from env vars with safe defaults
COMPS_ENABLED = os.getenv("COMPS_ENABLED", "1").lower() in ("1", "true", "yes")
COMPS_MAX_PEERS = int(os.getenv("COMPS_MAX_PEERS", "12"))
COMPS_MIN_PEERS = int(os.getenv("COMPS_MIN_PEERS", "4"))


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _safe_float(v: Any) -> float | None:
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _json_dumps(v: Any) -> str:
    return json.dumps(v, default=str)


def _json_loads(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# LTM Financial Computation
# ---------------------------------------------------------------------------

def _get_ltm_financials(symbol: str, conn) -> dict | None:
    """
    Derive LTM (Last Twelve Months) financials from company_facts table.
    Returns a dict of ltm values or None if revenue data is unavailable.
    """
    def _fetch_concept(concept: str, prefer_annual: bool = False) -> float | None:
        """Sum of 4 most recent quarterly values, or latest annual if no quarterly."""
        # Try quarterly first (fp in Q1-Q4)
        rows = conn.execute(text("""
            SELECT value, period_end, fp, form
            FROM company_facts
            WHERE symbol = :sym
              AND concept = :concept
              AND fp IN ('Q1','Q2','Q3','Q4')
              AND value IS NOT NULL
            ORDER BY period_end DESC
            LIMIT 4
        """), {"sym": symbol, "concept": concept}).fetchall()

        if rows and len(rows) >= 2 and not prefer_annual:
            vals = []
            for r in rows:
                m = r._mapping
                v = _safe_float(m.get("value"))
                if v is not None:
                    vals.append(v)
            if vals:
                return sum(vals)

        # Fall back to annual
        row = conn.execute(text("""
            SELECT value FROM company_facts
            WHERE symbol = :sym
              AND concept = :concept
              AND fp = 'FY'
              AND value IS NOT NULL
            ORDER BY period_end DESC
            LIMIT 1
        """), {"sym": symbol, "concept": concept}).fetchone()
        if row:
            return _safe_float(row._mapping["value"])
        return None

    def _fetch_latest(concept: str) -> float | None:
        """Fetch the most recent single value (for balance sheet items)."""
        row = conn.execute(text("""
            SELECT value FROM company_facts
            WHERE symbol = :sym
              AND concept = :concept
              AND value IS NOT NULL
            ORDER BY period_end DESC
            LIMIT 1
        """), {"sym": symbol, "concept": concept}).fetchone()
        if row:
            return _safe_float(row._mapping["value"])
        return None

    ltm_revenue = _fetch_concept("Revenues") or _fetch_concept("RevenueFromContractWithCustomerExcludingAssessedTax")
    if not ltm_revenue:
        return None

    ltm_op_income = _fetch_concept("OperatingIncomeLoss")
    ltm_da = _fetch_concept("DepreciationDepletionAndAmortization")
    ltm_ebitda = None
    if ltm_op_income is not None:
        ltm_ebitda = ltm_op_income + (ltm_da or 0.0)

    ltm_ni = _fetch_concept("NetIncomeLoss")
    ltm_cfo = _fetch_concept("NetCashProvidedByUsedInOperatingActivities")
    ltm_capex = _fetch_concept("PaymentsToAcquirePropertyPlantAndEquipment")
    ltm_fcf = None
    if ltm_cfo is not None and ltm_capex is not None:
        ltm_fcf = ltm_cfo - ltm_capex

    lt_debt = _fetch_latest("LongTermDebt") or 0.0
    st_debt = _fetch_latest("ShortTermBorrowings") or 0.0
    cash = _fetch_latest("CashAndCashEquivalentsAtCarryingValue") or 0.0
    net_debt = lt_debt + st_debt - cash

    shares = _fetch_latest("CommonStockSharesOutstanding")

    return {
        "ltm_revenue": ltm_revenue,
        "ltm_ebitda": ltm_ebitda,
        "ltm_ni": ltm_ni,
        "ltm_fcf": ltm_fcf,
        "net_debt": net_debt,
        "shares": shares,
    }


# ---------------------------------------------------------------------------
# Multiples Computation
# ---------------------------------------------------------------------------

def _compute_multiples(symbol: str, ltm: dict, price: float, conn) -> dict:
    """
    Compute LTM and NTM multiples. Fetches NTM from consensus_estimates if available.
    """
    shares = ltm.get("shares")
    if not shares or shares <= 0:
        shares = None

    market_cap = (price * shares) if shares else None
    net_debt = ltm.get("net_debt", 0.0) or 0.0
    ev = (market_cap + net_debt) if market_cap is not None else None

    ltm_rev = ltm.get("ltm_revenue")
    ltm_ebitda = ltm.get("ltm_ebitda")
    ltm_ni = ltm.get("ltm_ni")
    ltm_fcf = ltm.get("ltm_fcf")

    ev_revenue = None
    if ev and ltm_rev and ltm_rev > 0:
        ev_revenue = ev / ltm_rev

    ev_ebitda = None
    if ev and ltm_ebitda and ltm_ebitda > 0:
        ev_ebitda = ev / ltm_ebitda

    pe = None
    if shares and ltm_ni and ltm_ni > 0:
        eps = ltm_ni / shares
        if eps > 0:
            pe = price / eps

    p_fcf = None
    if shares and ltm_fcf and ltm_fcf > 0:
        fcf_per_share = ltm_fcf / shares
        if fcf_per_share > 0:
            p_fcf = price / fcf_per_share

    ntm_pe = None
    ntm_ev_revenue = None

    try:
        row = conn.execute(text("""
            SELECT eps_est_mean, rev_est_mean FROM consensus_estimates
            WHERE symbol = :sym
            ORDER BY fetched_at DESC LIMIT 1
        """), {"sym": symbol}).fetchone()
        if row:
            m = row._mapping
            ntm_eps = _safe_float(m.get("eps_est_mean"))
            ntm_rev = _safe_float(m.get("rev_est_mean"))
            if ntm_eps and ntm_eps > 0:
                ntm_pe = price / ntm_eps
            if ev and ntm_rev and ntm_rev > 0:
                ntm_ev_revenue = ev / ntm_rev
    except Exception:
        conn.rollback()  # reset aborted transaction before swallowing error

    return {
        "ev_revenue": ev_revenue,
        "ev_ebitda": ev_ebitda,
        "pe": pe,
        "p_fcf": p_fcf,
        "ntm_pe": ntm_pe,
        "ntm_ev_revenue": ntm_ev_revenue,
        "market_cap": market_cap,
        "ev": ev,
    }


# ---------------------------------------------------------------------------
# Peer Group Selection
# ---------------------------------------------------------------------------

def _query_sector_candidates(
    conn,
    sector: str,
    symbol: str,
    subject_mktcap: float | None,
    cap_low_mult: float,
    cap_high_mult: float,
    limit: int,
) -> list[str]:
    """One pass of the sector/cap-band candidate query."""
    if subject_mktcap and subject_mktcap > 0 and cap_low_mult > 0:
        rows = conn.execute(text("""
            SELECT symbol, MAX(score_total) AS max_score
            FROM screen_results
            WHERE sector = :sector
              AND symbol != :sym
              AND market_cap BETWEEN :low AND :high
            GROUP BY symbol
            ORDER BY max_score DESC NULLS LAST
            LIMIT :limit
        """), {
            "sector": sector, "sym": symbol,
            "low": subject_mktcap * cap_low_mult,
            "high": subject_mktcap * cap_high_mult,
            "limit": limit,
        }).fetchall()
    else:
        # No market cap band — just sector match
        rows = conn.execute(text("""
            SELECT symbol, MAX(score_total) AS max_score
            FROM screen_results
            WHERE sector = :sector
              AND symbol != :sym
            GROUP BY symbol
            ORDER BY max_score DESC NULLS LAST
            LIMIT :limit
        """), {"sector": sector, "sym": symbol, "limit": limit}).fetchall()
    return [str(r._mapping["symbol"]) for r in rows if r._mapping.get("symbol")]


def build_peer_group(symbol: str, conn, max_peers: int = COMPS_MAX_PEERS) -> list[str]:
    """Build a peer group: same sector, similar market cap, prefer symbols
    with company_facts revenue data.

    Phase 7.6 \u2014 retry ladder when the initial 0.4\u00d7\u20132.5\u00d7 cap band
    returns too few peers (common for bulge-bracket banks like JPM, where
    the cap band is structurally sparse). Widen progressively:

      Attempt 1: 0.4\u00d7\u20132.5\u00d7 cap band (original default)
      Attempt 2: 0.2\u00d7\u20135.0\u00d7 cap band (wider, catches adjacent tiers)
      Attempt 3: no cap band, sector-only (last resort)

    Returns the peer list. Callers can infer that the cap band was
    widened by comparing the returned count to the strict-band count \u2014
    we don't surface the attempt level from this helper to keep the
    signature stable.
    """
    row = conn.execute(text("""
        SELECT sector, market_cap FROM screen_results
        WHERE symbol = :sym
        ORDER BY score_total DESC NULLS LAST LIMIT 1
    """), {"sym": symbol}).fetchone()
    if not row:
        return []

    m = row._mapping
    sector = m.get("sector")
    subject_mktcap = _safe_float(m.get("market_cap"))

    if not sector:
        return []

    # Attempt 1: strict cap band
    candidates = _query_sector_candidates(
        conn, sector, symbol, subject_mktcap, 0.4, 2.5, max_peers * 3
    )

    # Attempt 2: widen to 0.2\u00d7\u20135.0\u00d7 if under min_peers
    if len(candidates) < COMPS_MIN_PEERS:
        widened = _query_sector_candidates(
            conn, sector, symbol, subject_mktcap, 0.2, 5.0, max_peers * 3
        )
        # Merge uniquely, preserving order (strict band first)
        seen = set(candidates)
        for cand in widened:
            if cand not in seen:
                candidates.append(cand)
                seen.add(cand)

    # Attempt 3: drop cap band, sector-only, if still under min_peers
    if len(candidates) < COMPS_MIN_PEERS:
        sector_only = _query_sector_candidates(
            conn, sector, symbol, subject_mktcap, 0.0, 0.0, max_peers * 3
        )
        seen = set(candidates)
        for cand in sector_only:
            if cand not in seen:
                candidates.append(cand)
                seen.add(cand)

    if not candidates:
        return []

    # Prefer candidates with revenue data in company_facts
    has_data: list[str] = []
    no_data: list[str] = []
    for cand in candidates:
        chk = conn.execute(text("""
            SELECT 1 FROM company_facts
            WHERE symbol = :sym
              AND concept IN ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax')
            LIMIT 1
        """), {"sym": cand}).fetchone()
        if chk:
            has_data.append(cand)
        else:
            no_data.append(cand)
        if len(has_data) >= max_peers:
            break

    peers = (has_data + no_data)[:max_peers]
    return peers


# ---------------------------------------------------------------------------
# Relative Value
# ---------------------------------------------------------------------------

def compute_relative_value(
    subject_multiples: dict,
    peer_multiples_list: list[dict],
) -> dict:
    """
    Compute peer median for each multiple and the subject's premium/discount.
    Returns composite_premium_pct and per-multiple breakdown.
    """
    keys = ["ev_revenue", "ev_ebitda", "pe", "p_fcf"]
    by_multiple: dict[str, float | None] = {}
    premiums: list[float] = []

    for k in keys:
        subj_val = _safe_float(subject_multiples.get(k))
        peer_vals = [_safe_float(p.get(k)) for p in peer_multiples_list]
        peer_vals = [v for v in peer_vals if v is not None and v > 0]

        if not peer_vals or subj_val is None or subj_val <= 0:
            by_multiple[k] = None
            continue

        peer_med = median(peer_vals)
        if peer_med == 0:
            by_multiple[k] = None
            continue

        pct = (subj_val - peer_med) / abs(peer_med)
        by_multiple[k] = round(pct, 4)
        premiums.append(pct)

    composite = round(sum(premiums) / len(premiums), 4) if premiums else None

    return {
        "composite_premium_pct": composite,
        "by_multiple": by_multiple,
    }


# ---------------------------------------------------------------------------
# Cross-Sectional Regression
# ---------------------------------------------------------------------------

def cross_sectional_regression(peer_data: list[dict]) -> dict | None:
    """
    Fit: log(EV/Revenue) = a + b * rev_cagr_3y + c * ebitda_margin
    Requires >= COMPS_MIN_PEERS data points.
    Returns {"coefficients": [a, b, c], "r2": float} or None.
    """
    valid = []
    for p in peer_data:
        ev_rev = _safe_float(p.get("ev_revenue"))
        growth = _safe_float(p.get("rev_cagr_3y"))
        margin = _safe_float(p.get("ebitda_margin"))
        if ev_rev and ev_rev > 0 and growth is not None and margin is not None:
            valid.append((math.log(ev_rev), growth, margin))

    if len(valid) < COMPS_MIN_PEERS:
        return None

    try:
        import numpy as np  # type: ignore
        n = len(valid)
        Y = np.array([v[0] for v in valid], dtype=float)
        X = np.ones((n, 3), dtype=float)
        for i, (_, g, m) in enumerate(valid):
            X[i, 1] = g
            X[i, 2] = m

        coeffs, residuals, rank, sv = np.linalg.lstsq(X, Y, rcond=None)
        y_pred = X @ coeffs
        ss_res = float(np.sum((Y - y_pred) ** 2))
        ss_tot = float(np.sum((Y - np.mean(Y)) ** 2))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

        return {
            "coefficients": [float(c) for c in coeffs],
            "r2": round(r2, 4),
        }
    except Exception as e:
        log.warning("cross_sectional_regression failed: %s", e)
        return None


def implied_value_from_regression(
    symbol: str,
    coefficients: list[float],
    growth: float,
    margin: float,
    ltm_revenue: float,
    shares: float,
    net_debt: float = 0.0,
) -> float | None:
    """
    Given regression coefficients [a, b, c], compute:
      log_ev_rev = a + b*growth + c*margin
      implied_ev = exp(log_ev_rev) * ltm_revenue
      implied_price = (implied_ev - net_debt) / shares
    """
    try:
        a, b, c = coefficients[0], coefficients[1], coefficients[2]
        log_ev_rev = a + b * growth + c * margin
        implied_ev = math.exp(log_ev_rev) * ltm_revenue
        if shares <= 0:
            return None
        implied_price = (implied_ev - net_debt) / shares
        return implied_price if implied_price > 0 else None
    except Exception as e:
        log.warning("implied_value_from_regression(%s) failed: %s", symbol, e)
        return None


# ---------------------------------------------------------------------------
# Valuation Band
# ---------------------------------------------------------------------------

def _valuation_band(composite_premium_pct: float | None) -> str:
    if composite_premium_pct is None:
        return "unknown"
    if composite_premium_pct > 0.40:
        return "very_rich"
    if composite_premium_pct > 0.20:
        return "rich"
    if composite_premium_pct < -0.20:
        return "cheap"
    return "fair"


def _build_summary(symbol: str, band: str, relative_value_pct: float | None, peer_count: int) -> str:
    if relative_value_pct is None:
        return f"{symbol} valuation vs {peer_count} peers: insufficient data."
    pct_str = f"{relative_value_pct * 100:+.1f}%"
    band_desc = {"cheap": "below", "fair": "in line with", "rich": "above", "very_rich": "well above", "unknown": "vs"}.get(band, "vs")
    return f"{symbol} trades {pct_str} {band_desc} peer median across {peer_count} comparable companies."


# ---------------------------------------------------------------------------
# Main Engine Entry Points
# ---------------------------------------------------------------------------

def run_comps_engine(symbols: list[str], region: str = "us") -> dict:
    """
    Batch compute comps for all symbols. Returns {"ok": bool, "count": int, "errors": int}.
    Never raises to caller.
    """
    if not COMPS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    if not symbols:
        return {"ok": True, "count": 0, "errors": 0}

    try:
        eng = get_engine()
        count = 0
        errors = 0
        run_ts = datetime.now(timezone.utc).isoformat()

        with eng.connect() as conn:
            # Load screen_universe data for regression (growth + margin)
            universe_map: dict[str, dict] = {}
            try:
                rows = conn.execute(text("""
                    SELECT symbol, rev_cagr_3y, ebitda_margin
                    FROM screen_universe
                    WHERE symbol IN ({})
                """.format(",".join(f"'{s}'" for s in symbols)))).fetchall()
                for r in rows:
                    m = r._mapping
                    universe_map[str(m["symbol"])] = {
                        "rev_cagr_3y": _safe_float(m.get("rev_cagr_3y")),
                        "ebitda_margin": _safe_float(m.get("ebitda_margin")),
                    }
            except Exception:
                conn.rollback()  # reset aborted transaction so subsequent queries can run

            for symbol in symbols:
                try:
                    # Get latest price
                    price_row = conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym AND region = :reg
                        ORDER BY ts DESC LIMIT 1
                    """), {"sym": symbol, "reg": region}).fetchone()
                    price = _safe_float(price_row._mapping.get("close")) if price_row else None
                    if not price:
                        log.debug("comps_engine: no price for %s, skipping", symbol)
                        continue

                    # LTM financials
                    ltm = _get_ltm_financials(symbol, conn)
                    if not ltm:
                        log.debug("comps_engine: no LTM financials for %s, skipping", symbol)
                        continue

                    # Peer group
                    peers = build_peer_group(symbol, conn, max_peers=COMPS_MAX_PEERS)

                    # Subject multiples
                    subject_mults = _compute_multiples(symbol, ltm, price, conn)

                    # Peer multiples
                    peer_mults_list: list[dict] = []
                    peer_regression_data: list[dict] = []

                    for peer in peers:
                        p_price_row = conn.execute(text("""
                            SELECT close FROM market_price_daily
                            WHERE symbol = :sym AND region = :reg
                            ORDER BY ts DESC LIMIT 1
                        """), {"sym": peer, "reg": region}).fetchone()
                        p_price = _safe_float(p_price_row._mapping.get("close")) if p_price_row else None
                        if not p_price:
                            continue

                        p_ltm = _get_ltm_financials(peer, conn)
                        if not p_ltm:
                            continue

                        p_mults = _compute_multiples(peer, p_ltm, p_price, conn)
                        peer_mults_list.append({**p_mults, "symbol": peer})

                        u = universe_map.get(peer, {})
                        peer_regression_data.append({
                            "symbol": peer,
                            "ev_revenue": p_mults.get("ev_revenue"),
                            "rev_cagr_3y": u.get("rev_cagr_3y"),
                            "ebitda_margin": u.get("ebitda_margin"),
                        })

                    peer_count = len(peer_mults_list)
                    peer_median_mults: dict[str, float | None] = {}
                    # Phase Q8e (2026-05-15) — three-part defense for the
                    # peer median:
                    #   1. Hard caps drop egregious outliers (pe>100, etc.)
                    #      caused by tiny eps_est_mean → P/E of 1000×.
                    #   2. Per-peer fallback from `pe` → `ntm_pe` so we
                    #      don't median against a single populated peer
                    #      when 3 of 4 have NULL trailing P/E. (Discovered
                    #      on KO 2026-05-14: only COST had `pe` populated,
                    #      so "peer median P/E" was literally COST's P/E.)
                    #   3. Require n>=3 valid peers; otherwise return None.
                    #      A single data point isn't a credible "median".
                    #      The Tier B gate gracefully no-ops when median
                    #      is None.
                    # Percentile winsorization was tried first but fails on
                    # small samples where the outlier IS the 90th pctile.
                    _PEER_MULTIPLE_CAPS = {
                        "pe": 100.0,
                        "ev_revenue": 50.0,
                        "ev_ebitda": 80.0,
                        "p_fcf": 100.0,
                    }
                    # Fallback chain per multiple. For P/E, try forward
                    # P/E as backup since both are comparable for slow-
                    # growth staples. For EV/Revenue try the forward
                    # variant. Others have no good forward backup.
                    _PEER_FALLBACK_KEYS = {
                        "pe": "ntm_pe",
                        "ev_revenue": "ntm_ev_revenue",
                    }
                    _MIN_PEERS_FOR_MEDIAN = 3
                    for k in ["ev_revenue", "ev_ebitda", "pe", "p_fcf"]:
                        # Build vals: prefer the canonical key, fall back
                        # to forward-looking variant when the canonical is
                        # missing for that peer.
                        fallback_key = _PEER_FALLBACK_KEYS.get(k)
                        vals: list[float] = []
                        for p in peer_mults_list:
                            v = _safe_float(p.get(k))
                            if v is None and fallback_key:
                                v = _safe_float(p.get(fallback_key))
                            if v is not None and v > 0:
                                vals.append(v)
                        # Drop egregious outliers BEFORE the median.
                        _cap = _PEER_MULTIPLE_CAPS.get(k)
                        if _cap is not None:
                            vals = [v for v in vals if v < _cap]
                        # Require n>=3 for a credible median; below that
                        # the "median" is just an individual peer's number.
                        if len(vals) >= _MIN_PEERS_FOR_MEDIAN:
                            peer_median_mults[k] = round(median(vals), 4)
                        else:
                            peer_median_mults[k] = None

                    # Relative value
                    rel_val = compute_relative_value(subject_mults, peer_mults_list)
                    composite_premium = rel_val.get("composite_premium_pct")

                    # Regression
                    regression = cross_sectional_regression(peer_regression_data)
                    regression_implied = None
                    regression_r2 = None

                    if regression:
                        regression_r2 = regression.get("r2")
                        subj_u = universe_map.get(symbol, {})
                        growth = subj_u.get("rev_cagr_3y")
                        margin = subj_u.get("ebitda_margin")
                        shares = ltm.get("shares")
                        ltm_rev = ltm.get("ltm_revenue")
                        net_debt = ltm.get("net_debt", 0.0) or 0.0
                        if growth is not None and margin is not None and shares and ltm_rev:
                            regression_implied = implied_value_from_regression(
                                symbol,
                                regression["coefficients"],
                                growth,
                                margin,
                                ltm_rev,
                                shares,
                                net_debt,
                            )

                    band = _valuation_band(composite_premium)
                    summary = _build_summary(symbol, band, composite_premium, peer_count)

                    # Upsert
                    is_sqlite = conn.engine.dialect.name == "sqlite"
                    peer_symbols_json = _json_dumps([p.get("symbol") for p in peer_mults_list])
                    peer_mults_json = _json_dumps({p.get("symbol"): {k: v for k, v in p.items() if k != "symbol"} for p in peer_mults_list})
                    subject_mults_json = _json_dumps(subject_mults)
                    peer_median_json = _json_dumps(peer_median_mults)

                    if is_sqlite:
                        conn.execute(text("""
                            INSERT INTO comps_analysis
                              (symbol, region, run_ts, peer_symbols, peer_count,
                               peer_multiples, subject_multiples, peer_median_multiples,
                               relative_value_pct, regression_implied_value, regression_r2,
                               valuation_band, summary)
                            VALUES
                              (:sym, :reg, :ts, :peer_syms, :pc,
                               :pm, :sm, :pmm,
                               :rv, :riv, :rr2,
                               :vb, :summary)
                        """), {
                            "sym": symbol, "reg": region, "ts": run_ts,
                            "peer_syms": peer_symbols_json, "pc": peer_count,
                            "pm": peer_mults_json, "sm": subject_mults_json,
                            "pmm": peer_median_json,
                            "rv": composite_premium,
                            "riv": regression_implied, "rr2": regression_r2,
                            "vb": band, "summary": summary,
                        })
                    else:
                        conn.execute(text("""
                            INSERT INTO comps_analysis
                              (symbol, region, run_ts, peer_symbols, peer_count,
                               peer_multiples, subject_multiples, peer_median_multiples,
                               relative_value_pct, regression_implied_value, regression_r2,
                               valuation_band, summary)
                            VALUES
                              (:sym, :reg, CAST(:ts AS TIMESTAMPTZ), CAST(:peer_syms AS JSONB), :pc,
                               CAST(:pm AS JSONB), CAST(:sm AS JSONB), CAST(:pmm AS JSONB),
                               :rv, :riv, :rr2,
                               :vb, :summary)
                        """), {
                            "sym": symbol, "reg": region, "ts": run_ts,
                            "peer_syms": peer_symbols_json, "pc": peer_count,
                            "pm": peer_mults_json, "sm": subject_mults_json,
                            "pmm": peer_median_json,
                            "rv": composite_premium,
                            "riv": regression_implied, "rr2": regression_r2,
                            "vb": band, "summary": summary,
                        })

                    count += 1
                    # Track freshness
                    try:
                        from .symbol_priority import mark_refreshed
                        mark_refreshed(symbol, "comps", region)
                    except Exception:
                        pass

                except Exception as e:
                    log.warning("comps_engine: failed for %s: %s", symbol, e)
                    errors += 1
                    conn.rollback()  # reset aborted transaction so next symbol can run

            conn.commit()

        return {"ok": True, "count": count, "errors": errors}

    except Exception as e:
        log.exception("run_comps_engine failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_comps(symbol: str) -> dict | None:
    """
    Return latest comps_analysis row for symbol, or None.
    Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM comps_analysis
                WHERE symbol = :sym
                ORDER BY run_ts DESC LIMIT 1
            """), {"sym": symbol}).fetchone()
        if not row:
            return None
        result = dict(row._mapping)
        # Parse JSON fields
        for k in ("peer_symbols", "peer_multiples", "subject_multiples", "peer_median_multiples"):
            result[k] = _json_loads(result.get(k))
        return result
    except Exception as e:
        log.warning("fetch_comps(%s) failed: %s", symbol, e)
        return None
