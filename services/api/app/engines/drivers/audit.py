"""The read audit: deterministic checks over a consultation read, run on every
consult, stored per structure version, shown on the model card as the read's
known weaknesses (2026-09-13, after the UBER assessment).

Every check here is one a program can run from what the read already holds.
None calls a model. The findings are honest to the reader ("the largest line's
trend starts two quarters behind the filings on file") and route to a fix:
a stale source refreshes, a shock window narrows, a kernel gap is bridged, a
draft goes to the seat. The integrity gate turns hard contradictions into a
blocked read; ordinary weaknesses remain visible findings. A model-read critic
pass, when it exists, reads this first and argues only about what these checks
cannot see.

Codes (closed vocabulary, so patterns across names can be counted):
  stale_print      a priced growth line's trend starts behind the newest reported period
  street_gap       the at-trend revenue path differs from consensus by more than the band
  broken_shock     a sensitivity shock drawn from a history that spans a regime break
  kernel_gap       the price sits far from the read while the operating path is near the street
                   (then reconciled to margin/rate/multiple/input explanations)
  unreviewed       the structure serving the read is a draft no person has reviewed
  collapsed        a decomposition the author wrote was removed for lack of a print
  unpriceable      a driver the read cannot price
  thin_prints      fewer than half the drivers have four quarterly prints with provenance
  churn            more than three structure versions stored inside a week
  kernel_inputs    a kernel input the filings contradict: the cash tax rate, the share count's drift
  provider_conflict two providers disagree materially on the driver print the read is using
  usefulness_*     the read is mathematically clean but not yet decision-useful
"""
from __future__ import annotations

import json
import logging
import os
import re
import statistics as st
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from . import validity as DV

log = logging.getLogger(__name__)

STREET_BAND = 0.10                 # at-trend revenue vs consensus, either of the next two fiscal years
KERNEL_GAP = 0.15                  # at-trend price vs spot
BASELINE_SPOT_BAND = 0.15           # the model baseline is close enough to spot to explain a read gap
MARGIN_EXPLANATION_PP = 0.02        # margin delta large enough to explain as a real expectation
WACC_EXPLANATION_BAND = 0.03        # required WACC within 300 bps of the kernel is a plausible market bridge
MULTIPLE_EXPLANATION_RATIO = 0.50   # required exit multiple within +/-50% of the kernel is a plausible bridge
FORECAST_BIAS_MIN_SAMPLE = 5        # resolved ledger rows before bias affects read readiness
FORECAST_BIAS_GROWTH_THRESHOLD = 0.04
FORECAST_BIAS_RATIO_THRESHOLD = 0.02
STALE_QUARTERS = 2
CURRENT_MATERIAL_DRIVER_QUARTERS = 1


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS = _int_env("DRIVER_READ_MAX_PRINT_AGE_DAYS", 135)
MAX_COMPANY_FACT_AGE_DAYS = _int_env("DRIVER_READ_MAX_COMPANY_FACT_AGE_DAYS", MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS)
_REVENUE_CONCEPTS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "Revenue",
)
SHOCK_RECENT_N = 12                # quarters in the "recent" window for the shock check
CHURN_VERSIONS_PER_WEEK = 3
PRICE_SOLVE_TOLERANCE = 0.02        # solved driver should reproduce spot within 2%
MATERIAL_DIRECTION_TOLERANCE = 0.005  # ignore tiny clamp/noise inversions in sensitivity runs
RATIO_UPPER_BOUND = 1.0             # margins / cost ratios / tax rates are fractions
DOMINANT_SENSITIVITY_SHARE = 0.60
MATERIAL_SENSITIVITY_SHARE = 0.05
MATERIAL_SENSITIVITY_SPAN = 0.05
USEFULNESS_TOP_DRIVER_SHARE = 0.35
DEFECT_MEDIUM_CODES = {"collapsed", "stale_print", "thin_prints", "broken_shock", "unpriceable"}
ANALYTICAL_BRIDGE_CODES = {"kernel_gap", "street_gap"}


def _q(conn, sql: str, **p) -> list:
    try:
        return conn.execute(text(sql), p).fetchall()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.debug("audit query: %s", e)
        return []


def _newest_reported_period(conn, symbol: str) -> str | None:
    candidates: list[str] = []
    rows = _q(conn, "SELECT MAX(period_end) FROM company_facts WHERE symbol = :s AND concept IN ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', 'RevenueFromContractWithCustomerIncludingAssessedTax', 'SalesRevenueNet', 'Revenue')", s=symbol)
    v = rows[0][0] if rows and rows[0] else None
    if v:
        candidates.append(str(v)[:10])
    rows = _q(conn, """
        SELECT MAX(period_end) FROM driver_kpi_observations
        WHERE symbol = :s
          AND source = 'fmp_statement'
          AND driver_id IN ('revenue_growth', 'total_growth', 'sales_growth', 'gross_margin', 'opex_ratio', 'operating_margin')
    """, s=symbol)
    v = rows[0][0] if rows and rows[0] else None
    if v:
        candidates.append(str(v)[:10])
    return max(candidates) if candidates else None


def _quarters_between(a: str, b: str) -> int | None:
    try:
        da, db = date.fromisoformat(a[:10]), date.fromisoformat(b[:10])
    except Exception:
        return None
    return int(round((db - da).days / 91.0))


def _age_days(period_end: str | None, as_of: date | None = None) -> int | None:
    try:
        pe = date.fromisoformat(str(period_end or "")[:10])
    except Exception:
        return None
    today = as_of or datetime.now(timezone.utc).date()
    return (today - pe).days


def _consensus_by_fy(conn, symbol: str, region: str) -> dict[str, dict]:
    """{period_end: {"revenue": ..., "eps": ..., "n": ...}} newest fetch per fiscal year (portable, no DISTINCT ON)."""
    rows = _q(conn, """SELECT period_end, rev_est_mean, eps_est_mean, num_analysts, fetched_at FROM consensus_estimates
                       WHERE symbol = :s AND region = :r AND (period_type IS NULL OR period_type = 'annual') ORDER BY period_end, fetched_at""",
              s=symbol, r=region)
    out: dict[str, dict] = {}
    for pe, rev, eps, n, _ts in rows:
        if pe:
            out[str(pe)[:10]] = {"revenue": rev, "eps": eps, "n": n}
    return out


def _scale_consensus_to_model_currency(conn, symbol: str, cons: dict[str, dict],
                                       model_revenue: float | None) -> tuple[dict[str, dict], str | None]:
    if not cons or not model_revenue or model_revenue <= 0:
        return cons, None
    first_key = next((k for k in sorted(cons) if cons[k].get("revenue")), None)
    if not first_key:
        return cons, None
    first_est = float(cons[first_key]["revenue"])
    if first_est <= float(model_revenue) * 5.0:
        return cons, None
    concept_list = ", ".join(f"'{c}'" for c in _REVENUE_CONCEPTS)
    rows = _q(conn, f"""
        SELECT period_end, unit, value
        FROM company_facts
        WHERE symbol = :s
          AND concept IN ({concept_list})
          AND unit IS NOT NULL
          AND value IS NOT NULL
          AND value > 0
        ORDER BY period_end DESC
    """, s=symbol.upper())
    by_period: dict[str, dict[str, float]] = {}
    for pe, unit, value in rows:
        key = str(pe)[:10]
        by_period.setdefault(key, {})
        u = str(unit or "").upper()
        if u not in by_period[key]:
            by_period[key][u] = float(value)
    for pe in sorted(by_period, reverse=True):
        units = by_period[pe]
        usd = units.get("USD")
        locals_ = [(u, v) for u, v in units.items() if u != "USD" and v > 0]
        if not usd or not locals_:
            continue
        unit, local = max(locals_, key=lambda kv: kv[1])
        ratio = usd / local
        scaled_first = first_est * ratio
        if 0.001 <= ratio <= 1.0 and float(model_revenue) * 0.2 <= scaled_first <= float(model_revenue) * 5.0:
            scaled = {k: {**v, "revenue": (float(v["revenue"]) * ratio if v.get("revenue") else v.get("revenue"))}
                      for k, v in cons.items()}
            return scaled, f"converted {unit} consensus revenue to USD using {pe} company-reported revenue bridge"
    return cons, None


def _at_trend_revenue_path(read: dict, years: int = 2) -> list[float] | None:
    """Revenue for the next `years` fiscal years with every driver on its trend:
    the segment weights times each segment's growth expression over the drivers'
    trend paths, compounded from the newest reported revenue."""
    from .model import evaluate
    hist = ((read.get("price") or {}).get("stamp") or {}).get("hist") or {}
    base = hist.get("latest_revenue")
    segs = (read.get("structure") or {}).get("segments") or []
    drivers = read.get("drivers") or {}
    if not base or not segs:
        return None
    out, rev = [], float(base)
    for t in range(years):
        g_total, w_total = 0.0, 0.0
        for seg in segs:
            w = float(seg.get("weight") or 0.0)
            env = {}
            for d in seg.get("drivers") or []:
                path = ((drivers.get(d["id"]) or {}).get("trend") or {}).get("path") or []
                if len(path) > t and path[t] is not None:
                    env[d["id"]] = float(path[t])
            try:
                g = evaluate(seg.get("growth_expr") or "", env)
            except Exception:
                g = None
            if g is None:
                return None
            g_total += w * g
            w_total += w
        if w_total <= 0:
            return None
        rev *= 1.0 + g_total / w_total if w_total < 0.99 else 1.0 + g_total
        out.append(rev)
    return out


def _bridge(read: dict) -> dict | None:
    """The prior against the read, in the two figures that carry a DCF: the
    five-year revenue growth and the year-five margin. Descriptive; the kernel
    itself is not re-run here."""
    price = read.get("price") or {}
    stamp = price.get("stamp") or {}
    base = stamp.get("baseline") or {}
    prior_price, at_trend, spot = price.get("model_baseline"), price.get("at_trend"), price.get("spot")
    path5 = _at_trend_revenue_path(read, years=5)
    hist = stamp.get("hist") or {}
    rev0 = hist.get("latest_revenue")
    cagr5 = (path5[-1] / float(rev0)) ** (1 / 5) - 1.0 if path5 and rev0 else None
    mb = price.get("margin_bridge") or {}
    if mb.get("kernel_y5") is not None:
        m5, m_word = mb["kernel_y5"], "EBITDA margin (bridged from " + str(mb.get("label") or "the stated margin") + ")"
    else:
        om = ((read.get("drivers") or {}).get("operating_margin") or {}).get("trend") or {}
        m5, m_word = ((om.get("path") or [None] * 5)[4] if om.get("path") else None), "operating margin"
    out = {"prior_price": prior_price, "at_trend_price": at_trend, "spot": spot,
           "prior_revenue_cagr": base.get("revenue_cagr"), "at_trend_revenue_cagr_5y": round(cagr5, 4) if cagr5 is not None else None,
           "prior_margin_y5": base.get("ebitda_margin_y5"), "at_trend_margin_y5": round(float(m5), 4) if m5 is not None else None,
           "at_trend_margin_word": m_word}
    if prior_price and at_trend and base.get("revenue_cagr") is not None and cagr5 is not None:
        out["text"] = (f"The market-anchored prior prices ${prior_price:,.0f} on a {base['revenue_cagr']:.0%} revenue growth rate"
                       + (f" and a {base['ebitda_margin_y5']:.0%} EBITDA margin by year five" if base.get("ebitda_margin_y5") is not None else "")
                       + f"; at trend the read runs {cagr5:.0%} a year over five years"
                       + (f" with a {float(m5):.0%} {m_word} by year five" if m5 is not None else "")
                       + f" and prices ${at_trend:,.0f}.")
    return out


def _margin_like(did: str, row: dict) -> bool:
    blob = " ".join(str(x or "").lower() for x in (did, row.get("label"), row.get("kind")))
    return _ratio_like(did, row) and any(w in blob for w in ("margin", "take rate", "monetization", "spread"))


def _first_path_value(row: dict, idx: int = 0) -> float | None:
    path = ((row.get("trend") or {}).get("path") or [])
    if not path:
        return None
    i = min(idx, len(path) - 1)
    return _num(path[i])


def _kernel_input_mismatches(ki: dict | None) -> list[dict[str, Any]]:
    if not isinstance(ki, dict):
        return []
    out: list[dict[str, Any]] = []
    ct, kt = ki.get("cash_tax_rate"), ki.get("kernel_tax_rate")
    if ct is not None and kt is not None and abs(float(ct) - float(kt)) > 0.08:
        out.append({"input": "cash_tax_rate", "filed": round(float(ct), 4), "kernel": round(float(kt), 4),
                    "delta": round(float(kt) - float(ct), 4)})
    sc, kd = ki.get("share_count_annual_change"), ki.get("kernel_dilution_annual")
    if sc is not None and kd is not None and abs(float(sc) - float(kd)) > 0.02:
        out.append({"input": "share_count_annual_change", "filed": round(float(sc), 4), "kernel": round(float(kd), 4),
                    "delta": round(float(kd) - float(sc), 4)})
    return out


def _kernel_reconciliation(read: dict, bridge: dict | None, kernel_inputs: dict | None = None) -> dict[str, Any]:
    """Explain a price gap before escalating it.

    Spot is not treated as truth. The test is narrower: when revenue is near the
    street, can the non-revenue gap be explained by explicit margin, discount
    rate, terminal multiple, or filing-checkable kernel inputs?
    """
    price = read.get("price") or {}
    spot, at_trend = _num(price.get("spot")), _num(price.get("at_trend"))
    out: dict[str, Any] = {
        "spot": spot,
        "at_trend_price": at_trend,
        "classification": "not_applicable",
        "explanations": [],
        "needs_operator": False,
    }
    if not spot or not at_trend:
        out.update({"classification": "missing_price_context", "needs_operator": True})
        return out
    gap = at_trend / spot - 1.0
    out["gap"] = round(gap, 4)
    out["spot_vs_at_trend"] = round(spot / at_trend - 1.0, 4)
    if abs(gap) <= KERNEL_GAP:
        out["classification"] = "within_band"
        return out

    explanations: list[dict[str, Any]] = []
    prior_price = _num((bridge or {}).get("prior_price")) or _num(price.get("model_baseline"))
    prior_margin = _num((bridge or {}).get("prior_margin_y5"))
    at_margin = _num((bridge or {}).get("at_trend_margin_y5"))
    if prior_price is not None:
        out["model_baseline_price"] = prior_price
        out["model_baseline_vs_spot"] = round(prior_price / spot - 1.0, 4)
    if prior_price and abs(prior_price / spot - 1.0) <= BASELINE_SPOT_BAND and prior_margin is not None and at_margin is not None:
        margin_delta = prior_margin - at_margin
        if abs(margin_delta) >= MARGIN_EXPLANATION_PP:
            explanations.append({
                "kind": "margin_expectation",
                "basis": "model_baseline_near_spot",
                "baseline_margin_y5": round(prior_margin, 4),
                "at_trend_margin_y5": round(at_margin, 4),
                "delta_pp": round(margin_delta * 100.0, 2),
                "text": (
                    f"model baseline is within {BASELINE_SPOT_BAND:.0%} of spot and uses a "
                    f"{prior_margin:.1%} year-five margin versus {at_margin:.1%} at trend"
                ),
            })

    for did, row in (read.get("drivers") or {}).items():
        if not _margin_like(did, row):
            continue
        pi = row.get("price_implied") or {}
        need, price_at = _num(pi.get("value")), _num(pi.get("price_at"))
        trend = _first_path_value(row)
        if need is None or trend is None or not (0.0 <= need <= 1.0):
            continue
        if price_at is not None and abs(price_at / spot - 1.0) > PRICE_SOLVE_TOLERANCE:
            continue
        if abs(need - trend) >= MARGIN_EXPLANATION_PP:
            explanations.append({
                "kind": "margin_expectation",
                "basis": "driver_price_implied",
                "driver_id": did,
                "label": row.get("label") or did,
                "needed": round(need, 4),
                "trend": round(trend, 4),
                "delta_pp": round((need - trend) * 100.0, 2),
                "text": f"{row.get('label') or did} needs {need:.1%} versus {trend:.1%} at trend",
            })

    lv = price.get("levers") or {}
    dr = lv.get("discount_rate") or {}
    w, wk = _num(dr.get("value")), _num(dr.get("kernel"))
    w_edge, w_edge_price = _num(dr.get("edge")), _num(dr.get("price_at_edge"))
    if w is not None and wk is not None:
        out["required_discount_rate"] = {"value": round(w, 4), "kernel": round(wk, 4), "delta_bps": round((w - wk) * 10000)}
        if 0.03 <= w <= 0.25 and abs(w - wk) <= WACC_EXPLANATION_BAND:
            explanations.append({
                "kind": "discount_rate",
                "needed": round(w, 4),
                "kernel": round(wk, 4),
                "delta_bps": round((w - wk) * 10000),
                "text": f"discount rate bridge is {w:.1%} versus the kernel's {wk:.1%}",
            })
        elif 0.03 <= w <= 0.25:
            explanations.append({
                "kind": "market_valuation_premium",
                "basis": "discount_rate",
                "needed": round(w, 4),
                "kernel": round(wk, 4),
                "delta_bps": round((w - wk) * 10000),
                "outside_calibrated_band": True,
                "text": f"market-implied discount rate is {w:.1%} versus the kernel's {wk:.1%}",
            })
    elif w_edge is not None and w_edge_price is not None:
        out["required_discount_rate"] = {
            "value": None,
            "edge": round(w_edge, 4),
            "price_at_edge": round(w_edge_price, 2),
            "kernel": round(wk, 4) if wk is not None else None,
        }
        if abs(w_edge_price / spot - 1.0) > PRICE_SOLVE_TOLERANCE:
            explanations.append({
                "kind": "market_valuation_premium",
                "basis": "discount_rate_out_of_range",
                "edge": round(w_edge, 4),
                "price_at_edge": round(w_edge_price, 2),
                "kernel": round(wk, 4) if wk is not None else None,
                "outside_calibrated_band": True,
                "text": f"even the discount-rate edge of {w_edge:.1%} prices the trend case at ${w_edge_price:,.0f} versus spot ${spot:,.0f}",
            })
    em = lv.get("exit_multiple") or {}
    m, mk = _num(em.get("value")), _num(em.get("kernel"))
    m_edge, m_edge_price = _num(em.get("edge")), _num(em.get("price_at_edge"))
    if m is not None and mk is not None and mk > 0:
        out["required_exit_multiple"] = {"value": round(m, 2), "kernel": round(mk, 2), "ratio": round(m / mk, 3)}
        if 5.0 <= m <= 30.0 and abs(m / mk - 1.0) <= MULTIPLE_EXPLANATION_RATIO:
            explanations.append({
                "kind": "terminal_multiple",
                "needed": round(m, 2),
                "kernel": round(mk, 2),
                "ratio": round(m / mk, 3),
                "text": f"terminal multiple bridge is {m:.1f}x versus the kernel's {mk:.1f}x",
            })
        elif 5.0 <= m <= 30.0:
            explanations.append({
                "kind": "market_valuation_premium",
                "basis": "terminal_multiple",
                "needed": round(m, 2),
                "kernel": round(mk, 2),
                "ratio": round(m / mk, 3),
                "outside_calibrated_band": True,
                "text": f"market-implied terminal multiple is {m:.1f}x versus the kernel's {mk:.1f}x",
            })
    elif m_edge is not None and m_edge_price is not None:
        out["required_exit_multiple"] = {
            "value": None,
            "edge": round(m_edge, 2),
            "price_at_edge": round(m_edge_price, 2),
            "kernel": round(mk, 2) if mk is not None else None,
        }
        if abs(m_edge_price / spot - 1.0) > PRICE_SOLVE_TOLERANCE:
            explanations.append({
                "kind": "market_valuation_premium",
                "basis": "terminal_multiple_out_of_range",
                "edge": round(m_edge, 2),
                "price_at_edge": round(m_edge_price, 2),
                "kernel": round(mk, 2) if mk is not None else None,
                "outside_calibrated_band": True,
                "text": f"even the terminal-multiple edge of {m_edge:.1f}x prices the trend case at ${m_edge_price:,.0f} versus spot ${spot:,.0f}",
            })

    mismatches = _kernel_input_mismatches(kernel_inputs)
    if mismatches:
        out["kernel_input_mismatches"] = mismatches

    out["explanations"] = explanations[:6]
    if explanations:
        order = {"margin_expectation": 0, "discount_rate": 1, "terminal_multiple": 2, "market_valuation_premium": 3}
        primary = sorted(explanations, key=lambda x: order.get(str(x.get("kind")), 9))[0]
        out["classification"] = {
            "margin_expectation": "explained_by_margin_expectations",
            "discount_rate": "explained_by_discount_rate",
            "terminal_multiple": "explained_by_terminal_multiple",
            "market_valuation_premium": "explained_by_market_valuation_premium",
        }.get(str(primary.get("kind")), "explained_by_non_revenue_bridge")
        out["primary_explanation"] = primary
        out["needs_operator"] = False
    elif mismatches:
        out["classification"] = "kernel_input_mismatch"
        out["needs_operator"] = True
    else:
        out["classification"] = "unexplained_after_reconciliation"
        out["needs_operator"] = True
    return out


def _kernel_inputs(conn, read: dict) -> dict | None:
    """Two kernel inputs the filings can check (register 73): the cash tax rate
    the company actually paid over its last three fiscal years against the rate
    the kernel applies, and the share count's annual change against the
    kernel's dilution. Descriptive; the kernel is not changed here."""
    sym = str(read.get("symbol") or "").upper()
    base = ((read.get("price") or {}).get("stamp") or {}).get("baseline") or {}
    out: dict[str, Any] = {}
    rows = _q(conn, """SELECT concept, period_end, MAX(value) FROM company_facts WHERE symbol = :s AND fp = 'FY'
                       AND concept IN ('IncomeTaxesPaidNet', 'IncomeTaxesPaid', 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
                                       'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments',
                                       'CommonStockSharesOutstanding', 'WeightedAverageNumberOfDilutedSharesOutstanding')
                       GROUP BY concept, period_end ORDER BY period_end DESC""", s=sym)
    paid: dict[str, float] = {}
    pretax: dict[str, float] = {}
    period_shares: dict[str, float] = {}
    diluted_shares: dict[str, float] = {}
    for concept, pe, v in rows:
        pe = str(pe)[:10]
        if v is None:
            continue
        if concept in ("IncomeTaxesPaidNet", "IncomeTaxesPaid"):
            paid.setdefault(pe, float(v))
        elif concept.startswith("IncomeLossFromContinuingOperationsBeforeIncomeTaxes"):
            pretax[pe] = float(v)
        elif concept == "CommonStockSharesOutstanding":
            period_shares[pe] = float(v)
        elif concept == "WeightedAverageNumberOfDilutedSharesOutstanding":
            diluted_shares[pe] = float(v)
    years = sorted(set(paid) & set(pretax), reverse=True)[:3]
    rates = [paid[y] / pretax[y] for y in years if pretax[y] > 0]
    if rates:
        out["cash_tax_rate"] = round(st.median(rates), 4)
        out["cash_tax_years"] = years
        out["kernel_tax_rate"] = base.get("effective_tax_rate")
    try:
        from ..forward_model import _filed_share_drift
        series = sorted(period_shares.items(), reverse=True)
        share_drift = _filed_share_drift(series) if len(series) >= 3 else None
        if share_drift is None:
            series = sorted(diluted_shares.items(), reverse=True)
            share_drift = _filed_share_drift(series)
        if share_drift is not None and series:
            out["share_count_annual_change"] = round(float(share_drift), 4)
            out["share_count_years"] = [series[min(3, len(series)) - 1][0], series[0][0]]
            out["kernel_dilution_annual"] = base.get("share_dilution_annual")
    except Exception:
        pass
    return out or None


def _recent_sd(obs: list[dict], n: int = SHOCK_RECENT_N) -> float | None:
    vals = [float(o["value"]) for o in obs if o.get("value") is not None]
    vals = vals[-n:]
    return st.pstdev(vals) if len(vals) >= 4 else None


def _num(v: Any) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        return f if f == f and f not in (float("inf"), float("-inf")) else None
    except (TypeError, ValueError):
        return None


def _driver_direction(driver_id: str, row: dict) -> int:
    """Expected local price direction when the driver level rises."""
    kind = str(row.get("kind") or "").lower()
    label = str(row.get("label") or driver_id).lower()
    if kind == "cost" or any(w in label for w in ("expense", "cost", "tax rate", "dilution")):
        return -1
    return 1


def _ratio_like(driver_id: str, row: dict) -> bool:
    if (row.get("unit") or "") != "ratio":
        return False
    kind = str(row.get("kind") or "").lower()
    label = str(row.get("label") or driver_id).lower()
    return kind in {"margin", "cost", "rate"} or any(w in label for w in ("margin", "rate", "expense", "cost"))


def _sensitivity_shares(sensitivities: list[dict]) -> dict[str, float]:
    spans = [(s.get("driver_id"), _num(s.get("span_pct")) or 0.0) for s in sensitivities if s.get("driver_id")]
    total = sum(v for _, v in spans if v > 0)
    if total <= 0:
        return {}
    return {str(did): max(0.0, span) / total for did, span in spans if did}


def _sensitivity_spans(sensitivities: list[dict]) -> dict[str, float]:
    return {
        str(s.get("driver_id")): max(0.0, _num(s.get("span_pct")) or 0.0)
        for s in sensitivities
        if s.get("driver_id")
    }


def _material_driver(row: dict, share: float = 0.0, span: float = 0.0) -> bool:
    pi = row.get("price_implied") or {}
    priced = _num(pi.get("value")) is not None or _num(pi.get("price_at")) is not None
    return bool(priced or share >= MATERIAL_SENSITIVITY_SHARE or float(span or 0.0) >= MATERIAL_SENSITIVITY_SPAN)


def _freshness_material_driver(share: float = 0.0, span: float = 0.0) -> bool:
    return float(share or 0.0) >= MATERIAL_SENSITIVITY_SHARE or float(span or 0.0) >= MATERIAL_SENSITIVITY_SPAN


def _has_evidence_for_driver(read: dict, driver_id: str) -> bool:
    evidence = (read.get("evidence") or {}).get(driver_id) or {}
    row_evidence = (((read.get("drivers") or {}).get(driver_id) or {}).get("evidence_implied") or {})
    for e in (evidence, row_evidence):
        if not isinstance(e, dict):
            continue
        if e.get("n") or e.get("for") or e.get("against") or e.get("claims") or e.get("lean"):
            return True
    return False


def _dominant_sensitivity_context(read: dict, driver_id: str | None, share: float) -> dict[str, Any]:
    """A concentrated read is acceptable only when the concentration is visible.

    The point of the gate is not to reject every single-driver story. It is to
    reject a single-driver story that hides the dependency from the reader.
    """
    did = str(driver_id or "")
    sentence_driver = (((read.get("expectations") or {}).get("sentence") or {}).get("parts") or {}).get("driver_id")
    fragile_hit = any((f or {}).get("driver_id") == did for f in (read.get("fragile") or []) if isinstance(f, dict))
    watch_hit = any((w or {}).get("driver_id") == did for w in (read.get("watches") or []) if isinstance(w, dict))
    evidence_hit = _has_evidence_for_driver(read, did)
    explained_by = []
    if sentence_driver == did:
        explained_by.append("price_needs_sentence")
    if fragile_hit:
        explained_by.append("fragile_surface")
    if watch_hit:
        explained_by.append("watch_list")
    if evidence_hit:
        explained_by.append("evidence_tags")
    return {
        "driver_id": did or None,
        "share": round(float(share), 4),
        "explained": bool(explained_by),
        "explained_by": explained_by,
    }


def _case_driver_ids(value: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            if k in {"driver_id", "id"} and isinstance(v, str) and v:
                out.add(v)
            else:
                out.update(_case_driver_ids(v))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item:
                out.add(item)
            else:
                out.update(_case_driver_ids(item))
    return out


def _case_mentions_driver(read: dict, driver_id: str) -> bool:
    case = read.get("case") or {}
    if not isinstance(case, dict):
        return False
    if driver_id in _case_driver_ids(case):
        return True
    row = (read.get("drivers") or {}).get(driver_id) or {}
    label = str(row.get("label") or "").strip().lower()
    needles = [driver_id.lower()]
    if label:
        needles.append(label)
    try:
        blob = json.dumps(case, default=str).lower()
    except Exception:
        blob = str(case).lower()
    return any(n and n in blob for n in needles)


def _norm_driver_text(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()
    return re.sub(r"\s+", " ", text)


def _driver_summary_aliases(read: dict, driver_id: str) -> set[str]:
    """Human labels that should count as naming a price-needs driver.

    The summary sentence sometimes describes the mathematically correct surface
    ("every growth line") rather than repeating the internal id
    (`total_growth`). Keep this deterministic and narrow: broad aliases are
    admitted only for total/revenue growth carriers.
    """
    did = str(driver_id or "")
    aliases = {_norm_driver_text(did), _norm_driver_text(did.replace("_", " "))}
    row = (read.get("drivers") or {}).get(did) or {}
    label = str(row.get("label") or "").strip()
    if label:
        aliases.add(_norm_driver_text(label))
        for suffix in (" revenue growth", " revenue", " growth"):
            if label.lower().endswith(suffix):
                aliases.add(_norm_driver_text(label[: -len(suffix)]))

    structure = read.get("structure") or {}
    for seg in structure.get("segments") or []:
        sid = str(seg.get("id") or "")
        seg_label = str(seg.get("label") or sid).strip()
        carrier = f"{sid}_growth" if sid else ""
        owns_driver = did == carrier or any(str(d.get("id") or "") == did for d in (seg.get("drivers") or []))
        if not owns_driver:
            continue
        aliases.add(_norm_driver_text(seg_label))
        aliases.add(_norm_driver_text(f"{seg_label} revenue"))
        aliases.add(_norm_driver_text(f"{seg_label} growth"))

    clean = {a for a in aliases if len(a) >= 3}
    totalish = did in {"total_growth", "revenue_growth", "sales_growth"} or clean & {
        "revenue", "revenue growth", "total revenue", "total revenue growth", "sales", "sales growth"
    }
    if totalish:
        clean.update({
            "revenue",
            "revenue growth",
            "total revenue",
            "total revenue growth",
            "every growth line",
            "all growth lines",
            "common growth",
        })
    return clean


def _price_needs_summary_mentions_driver(read: dict, driver_id: str) -> bool:
    sentence = ((read.get("expectations") or {}).get("sentence") or {})
    if not isinstance(sentence, dict):
        return False
    parts = sentence.get("parts") or {}
    if isinstance(parts, dict) and str(parts.get("driver_id") or "") == driver_id:
        return True
    if str(sentence.get("driver_id") or "") == driver_id:
        return True
    text = " ".join(
        str(sentence.get(k) or "")
        for k in ("text", "headline", "body", "summary")
    )
    text_norm = _norm_driver_text(text)
    if not text_norm:
        return False
    return any(alias and alias in text_norm for alias in _driver_summary_aliases(read, driver_id))


def _has_scenario_surface_for_driver(read: dict, driver_id: str) -> bool:
    row = (read.get("drivers") or {}).get(driver_id) or {}
    pi = row.get("price_implied") or {}
    if _num(pi.get("value")) is not None and (
        _num(pi.get("price_at")) is not None
        or _num(pi.get("price_down")) is not None
        or _num(pi.get("price_up")) is not None
    ):
        return True
    vp = (read.get("variant_perception") or {}).get(driver_id) or {}
    if isinstance(vp, dict) and any(_num(vp.get(k)) is not None for k in ("price_implied", "trend", "delta")):
        return True
    for s in read.get("sensitivities") or []:
        if not isinstance(s, dict) or str(s.get("driver_id") or "") != driver_id:
            continue
        if any(_num(s.get(k)) is not None for k in ("price_down", "price_up", "price_at")):
            return True
    return False


def _case_quality(read: dict, top_driver_id: str | None = None) -> dict[str, Any]:
    case = read.get("case") or {}
    if not isinstance(case, dict) or not case:
        return {
            "has_case": False,
            "stale": False,
            "has_bear": False,
            "has_bull": False,
            "has_variant": False,
            "mentions_top_driver": False,
            "driver_ids": [],
        }
    driver_ids = sorted(_case_driver_ids(case))
    has_bear = bool(case.get("bear_weighting") or case.get("bear_mechanism") or case.get("bear_drivers"))
    has_bull = bool(case.get("bull_weighting") or case.get("bull_mechanism") or case.get("bull_drivers"))
    has_variant = bool(case.get("variant_perception") or case.get("street_where_we_differ") or case.get("street_driving_assumption"))
    mentions_top = bool(top_driver_id and _case_mentions_driver(read, top_driver_id))
    return {
        "has_case": True,
        "stale": bool(case.get("stale")),
        "has_bear": has_bear,
        "has_bull": has_bull,
        "has_variant": has_variant,
        "mentions_top_driver": mentions_top,
        "driver_ids": driver_ids[:12],
    }


def _decision_surface_context(read: dict, driver_id: str, share: float) -> dict[str, Any]:
    base = _dominant_sensitivity_context(read, driver_id, share)
    did = str(driver_id or "")
    row = (read.get("drivers") or {}).get(did) or {}
    validity = row.get("issuer_driver_validity") or DV.driver_validity(did, row)
    price_needs_required = bool(validity.get("price_needs_allowed"))
    display_allowed = bool(validity.get("display_allowed"))
    sentence_driver = (((read.get("expectations") or {}).get("sentence") or {}).get("parts") or {}).get("driver_id")
    fragile_hit = any((f or {}).get("driver_id") == did for f in (read.get("fragile") or []) if isinstance(f, dict))
    watch_hit = any((w or {}).get("driver_id") == did for w in (read.get("watches") or []) if isinstance(w, dict))
    evidence_hit = _has_evidence_for_driver(read, did)
    case_hit = _case_mentions_driver(read, did)
    summary_hit = _price_needs_summary_mentions_driver(read, did)
    scenario_hit = _has_scenario_surface_for_driver(read, did)
    explained_by = list(base.get("explained_by") or [])
    if case_hit:
        explained_by.append("two_sided_case")
    non_price_decision_surface = bool(
        not price_needs_required
        and display_allowed
        and scenario_hit
        and (case_hit or evidence_hit or watch_hit)
    )
    if non_price_decision_surface:
        explained_by.append("sensitivity_scenario")
    front = sentence_driver == did or fragile_hit or summary_hit or non_price_decision_surface
    support = evidence_hit or watch_hit or case_hit
    return {
        **base,
        "explained": bool(front and support),
        "explained_by": explained_by,
        "front_surface": bool(front),
        "support_surface": bool(support),
        "price_needs_summary": bool(summary_hit),
        "price_needs_summary_required": price_needs_required,
        "evidence": bool(evidence_hit),
        "scenario": bool(scenario_hit),
        "watch": bool(watch_hit),
        "case": bool(case_hit),
    }


def _analysis_usefulness_gate(read: dict, sensitivity_shares: dict[str, float] | None = None) -> dict[str, Any]:
    """Decision-usefulness checks for reads that already satisfy hard math.

    This gate is deliberately deterministic. It does not ask a model whether a
    read feels useful; it checks whether the load-bearing valuation driver is
    visible in the surfaces an investor actually uses: the headline sentence,
    fragility map, evidence, watch list, and two-sided case.
    """
    checks: dict[str, Any] = {"evaluated": False}
    warnings: list[dict[str, Any]] = []
    structure = read.get("structure") or {}
    if structure.get("status") != "active":
        checks["reason"] = "inactive_structure"
        return {"status": "pass", "warnings": warnings, "checks": checks}

    shares = sensitivity_shares or _sensitivity_shares(read.get("sensitivities") or [])
    if not shares:
        checks.update({"evaluated": True, "reason": "no_sensitivity_spans"})
        warnings.append(_gate_item(
            "usefulness_missing_sensitivity_map",
            "The active read has no valuation sensitivity map, so it cannot identify the load-bearing assumption.",
            root_cause="missing_or_unmeasured_sensitivity_surface",
            repair="rerun sensitivity measurement and rebuild the read around the largest measured price driver",
        ))
        return {"status": "degraded", "warnings": warnings, "checks": checks}

    top_id, top_share = max(shares.items(), key=lambda kv: kv[1])
    top_id = str(top_id)
    top_share = float(top_share or 0.0)
    checks.update({"evaluated": True, "top_driver_id": top_id, "top_driver_share": round(top_share, 4)})
    case_quality = _case_quality(read, top_id)
    if case_quality.get("has_case"):
        checks["case_quality"] = case_quality
        if case_quality.get("stale"):
            warnings.append(_gate_item(
                "usefulness_stale_case",
                "The active read is using a case written for an older driver pack.",
                driver_id=top_id,
                root_cause="stale_driver_case_cache",
                repair="regenerate the case from the current read pack",
            ))
    if top_share < USEFULNESS_TOP_DRIVER_SHARE:
        checks["reason"] = "no_driver_carries_enough_sensitivity_for_usefulness_gate"
        return {"status": "degraded" if warnings else "pass", "warnings": warnings, "checks": checks}

    row = (read.get("drivers") or {}).get(top_id) or {}
    label = row.get("label") or top_id
    surface = _decision_surface_context(read, top_id, top_share)
    checks["top_decision_driver"] = surface
    checks["case_quality"] = case_quality

    if not surface.get("front_surface"):
        warnings.append(_gate_item(
            "usefulness_top_driver_hidden",
            f"{label}: the largest valuation sensitivity is not prominent in the price-needs sentence or fragility map.",
            driver_id=top_id,
            root_cause="top_sensitivity_driver_not_prominent",
            repair="rebuild the read so the price-needs sentence or fragility map names the largest measured valuation driver",
        ))
    elif not surface.get("support_surface"):
        warnings.append(_gate_item(
            "usefulness_top_driver_unsupported",
            f"{label}: the largest valuation sensitivity is prominent, but not tied to evidence, watches, or the two-sided case.",
            driver_id=top_id,
            root_cause="top_sensitivity_driver_lacks_decision_support",
            repair="attach tagged evidence, a watch condition, or bull/bear case support to the largest valuation driver",
        ))

    if surface.get("price_needs_summary_required", True) and not surface.get("price_needs_summary"):
        warnings.append(_gate_item(
            "usefulness_missing_price_needs_summary",
            f"{label}: the read does not tie the price-needs summary to the largest valuation driver.",
            driver_id=top_id,
            root_cause="price_needs_summary_not_bound_to_top_driver",
            repair="rebuild the price-needs sentence so it names the top valuation driver and the model-implied assumption",
        ))

    if not surface.get("evidence"):
        warnings.append(_gate_item(
            "usefulness_missing_evidence",
            f"{label}: the largest valuation driver has no tagged evidence in the read.",
            driver_id=top_id,
            root_cause="top_sensitivity_driver_lacks_tagged_evidence",
            repair="rebuild evidence tagging for the top valuation driver before publishing the read",
        ))

    if not surface.get("scenario"):
        warnings.append(_gate_item(
            "usefulness_missing_scenario",
            f"{label}: the read does not expose a scenario or reprice surface for the largest valuation driver.",
            driver_id=top_id,
            root_cause="top_sensitivity_driver_not_repriceable_for_user",
            repair="rerun the price-implied solve and sensitivity surface for the top valuation driver",
        ))

    if not surface.get("watch"):
        warnings.append(_gate_item(
            "usefulness_missing_watch",
            f"{label}: the read does not give a next-print watch for the largest valuation driver.",
            driver_id=top_id,
            root_cause="no_next_print_watch_for_top_driver",
            repair="generate a watch condition that says which observable would confirm or break the top driver assumption",
        ))

    if not case_quality.get("has_case"):
        warnings.append(_gate_item(
            "usefulness_missing_case",
            "The active read has no cached two-sided case, so it cannot explain the bear and bull weightings behind the numbers.",
            driver_id=top_id,
            root_cause="missing_or_stale_driver_case",
            repair="generate or refresh the driver case cache from the current read pack",
        ))
    elif case_quality.get("stale") and not any(w.get("code") == "usefulness_stale_case" for w in warnings):
        warnings.append(_gate_item(
            "usefulness_stale_case",
            "The active read is using a case written for an older driver pack.",
            driver_id=top_id,
            root_cause="stale_driver_case_cache",
            repair="regenerate the case from the current read pack",
        ))
    elif not (case_quality.get("has_bear") and case_quality.get("has_bull")):
        warnings.append(_gate_item(
            "usefulness_unbalanced_case",
            "The active read's case is missing either the bear or bull weighting.",
            driver_id=top_id,
            root_cause="case_not_two_sided",
            repair="regenerate the case with explicit bear and bull driver weightings from the current read pack",
        ))
    elif top_share >= DOMINANT_SENSITIVITY_SHARE and not case_quality.get("mentions_top_driver"):
        warnings.append(_gate_item(
            "usefulness_case_misses_top_driver",
            f"{label}: the two-sided case does not reference the dominant valuation driver.",
            driver_id=top_id,
            root_cause="case_not_tied_to_top_sensitivity_driver",
            repair="regenerate the case so the bear and bull weightings explicitly discuss the dominant driver",
        ))

    return {
        "status": "degraded" if warnings else "pass",
        "warnings": warnings,
        "checks": checks,
    }


def _street_reconciliation(read: dict, worst: dict[str, Any]) -> dict[str, Any]:
    """Classify an operating path that differs from consensus revenue.

    A variant read can sit away from consensus and still be investor-ready when
    the read carries the street total and exposes which driver bridge creates
    the variant. What is not acceptable is an unexplained gap.
    """
    price = read.get("price") or {}
    st = price.get("street_total") or {}
    st_path = [v for v in (st.get("path") or []) if v is not None]
    common = price.get("needs_common_growth_delta") or {}
    variant = {
        str(k): v for k, v in (read.get("variant_perception") or {}).items()
        if isinstance(v, dict) and _num(v.get("delta")) is not None
    }
    sent_driver = (((read.get("expectations") or {}).get("sentence") or {}).get("parts") or {}).get("driver_id")
    drivers = read.get("drivers") or {}
    priced = [
        did for did, row in drivers.items()
        if _num(((row or {}).get("price_implied") or {}).get("value")) is not None
    ]
    bridge_available = bool(st_path) and bool(variant or _num(common.get("value")) is not None or sent_driver or priced)
    top_variant = None
    if variant:
        did, row = max(variant.items(), key=lambda kv: abs(float(kv[1].get("delta") or 0.0)))
        top_variant = {"driver_id": did, "delta": round(float(row.get("delta") or 0.0), 4)}
    return {
        "classification": "variant_bridge_available" if bridge_available else "unexplained",
        "fy": worst.get("fy"),
        "diff": worst.get("diff"),
        "street_total_available": bool(st_path),
        "common_growth_delta": _num(common.get("value")),
        "sentence_driver_id": sent_driver,
        "priced_driver_count": len(priced),
        "variant_driver_count": len(variant),
        "top_variant": top_variant,
        "explained": bridge_available,
    }


def _segment_carrier_context(structure: dict, drivers: dict, segment_id: str) -> dict[str, Any]:
    carrier = f"{segment_id}_growth"
    seg = next((s for s in (structure.get("segments") or []) if s.get("id") == segment_id), {}) or {}
    dids = [d.get("id") for d in (seg.get("drivers") or []) if isinstance(d, dict)]
    row = drivers.get(carrier) or {}
    reported = row.get("reported") or {}
    trend = row.get("trend") or {}
    intentional = dids == [carrier] and reported.get("value") is not None and not trend.get("unpriceable")
    return {
        "segment": segment_id,
        "carrier": carrier,
        "intentional": bool(intentional),
        "driver_ids": dids,
        "reported_period_end": str(reported.get("period_end"))[:10] if reported.get("period_end") else None,
        "n_observations": reported.get("n_observations"),
        "basis": trend.get("basis") or reported.get("basis"),
    }


def _polish_grade(flags: list[dict], gate: dict[str, Any], checks: dict[str, Any]) -> dict[str, Any]:
    """Product-read polish, separate from the hard integrity gate.

    pass      arithmetic/accounting gate is clear
    polished  no high flags and no user-facing defect mediums
    showcase  polished, with intentional carrier and bridge gaps explained
    """
    high = [f for f in flags if isinstance(f, dict) and f.get("severity") == "high"]
    medium = [f for f in flags if isinstance(f, dict) and f.get("severity") == "medium"]
    defect_medium = [f for f in medium if f.get("code") in DEFECT_MEDIUM_CODES or f.get("code") not in ANALYTICAL_BRIDGE_CODES]
    unresolved_bridges: list[str] = []
    sr = checks.get("street_reconciliation")
    if isinstance(sr, dict) and not sr.get("explained"):
        unresolved_bridges.append("street")
    # Kernel reconciliation is computed on every read, but it is only a polish
    # blocker when the audit has localized the issue to the non-revenue bridge.
    # If the operating path is intentionally away from Street and the Street
    # bridge is explained, the raw kernel gap is not the gap the read owes.
    if any(isinstance(f, dict) and f.get("code") == "kernel_gap" for f in medium + high):
        kr = checks.get("kernel_reconciliation")
        if isinstance(kr, dict) and kr.get("needs_operator"):
            unresolved_bridges.append("kernel")
    carriers = checks.get("segment_carriers") or []
    unintentional_carriers = [
        c.get("segment") for c in carriers
        if isinstance(c, dict) and not c.get("intentional")
    ]
    grade = "blocked"
    reasons: list[str] = []
    if gate.get("status") != "pass":
        reasons.append(f"integrity_gate_{gate.get('status') or 'unknown'}")
    elif high:
        grade = "passed"
        reasons.extend(sorted({str(f.get("code")) for f in high}))
    elif defect_medium:
        grade = "passed"
        reasons.extend(sorted({str(f.get("code")) for f in defect_medium}))
    elif unresolved_bridges or unintentional_carriers:
        grade = "polished"
        reasons.extend([f"unresolved_{x}_bridge" for x in unresolved_bridges])
        reasons.extend([f"unintentional_carrier:{x}" for x in unintentional_carriers if x])
    else:
        grade = "showcase"
    return {
        "grade": grade,
        "reasons": reasons,
        "defect_medium_count": len(defect_medium),
        "analytical_bridge_count": len([f for f in medium if f.get("code") in ANALYTICAL_BRIDGE_CODES]),
    }


def _gate_item(code: str, text: str, *, driver_id: str | None = None,
               root_cause: str | None = None, repair: str | None = None) -> dict[str, Any]:
    return {k: v for k, v in {"code": code, "text": text, "driver_id": driver_id,
                              "root_cause": root_cause, "repair": repair}.items() if v is not None}


def _add_gate_warning(gate: dict[str, Any], item: dict[str, Any]) -> None:
    warnings = gate.setdefault("warnings", [])
    key = (item.get("code"), item.get("driver_id"), item.get("text"))
    if not any((w.get("code"), w.get("driver_id"), w.get("text")) == key for w in warnings if isinstance(w, dict)):
        warnings.append(item)


def _sync_gate_status(gate: dict[str, Any]) -> None:
    gate["status"] = "blocked" if gate.get("blockers") else ("degraded" if gate.get("warnings") else "pass")


def _reported_matches_observation(reported: dict, obs: dict) -> bool:
    if str(reported.get("period_end") or "")[:10] != str(obs.get("period_end") or "")[:10]:
        return False
    if str(reported.get("source") or "") and str(reported.get("source") or "") != str(obs.get("source") or ""):
        return False
    if str(reported.get("cadence") or "") and str(reported.get("cadence") or "") != str(obs.get("cadence") or ""):
        return False
    rv = _num(reported.get("value"))
    ov = _num(obs.get("value"))
    if rv is None or ov is None:
        return rv is None and ov is None
    return abs(rv - ov) <= max(1e-9, abs(rv) * 1e-6)


def _displayed_observation_findings(read: dict, observations: dict[str, list[dict]] | None,
                                   sensitivity_shares: dict[str, float],
                                   sensitivity_spans: dict[str, float] | None = None) -> dict[str, Any]:
    """Re-check the exact reported rows shown in the read against their source quote.

    Values.py should suppress bad rows before they reach the UI. This audit pass
    is the independent integrity gate so future selector changes cannot silently
    reintroduce wrong-topic observations.
    """
    if not observations:
        return {"checked": 0, "invalid": [], "suppressed": []}
    try:
        from .repair import _bad_observation_reason
    except Exception as e:
        return {"checked": 0, "invalid": [], "suppressed": [], "error": str(e)[:120]}

    invalid: list[dict[str, Any]] = []
    suppressed: list[dict[str, Any]] = []
    spans = sensitivity_spans or {}
    checked = 0
    for did, row in (read.get("drivers") or {}).items():
        reported = row.get("reported") or {}
        for item in reported.get("skipped_invalid_observations") or []:
            if isinstance(item, dict):
                suppressed.append({**item, "driver_id": did, "label": row.get("label") or did})
        if reported.get("value") is None:
            if reported.get("validation_status") == "no_valid_observations":
                invalid.append({
                    "driver_id": did,
                    "label": row.get("label") or did,
                    "reason": "no_valid_observations",
                    "material": _material_driver(row, sensitivity_shares.get(did, 0.0), spans.get(did, 0.0)),
                    "source": None,
                    "period_end": None,
                    "suppressed": reported.get("skipped_invalid_observations") or [],
                })
            continue
        candidates = [o for o in observations.get(did) or [] if _reported_matches_observation(reported, o)]
        if not candidates:
            continue
        checked += 1
        reasons = []
        for obs in candidates:
            reason = _bad_observation_reason(row, _num(obs.get("value")), obs.get("unit") or row.get("unit"),
                                             obs.get("source"), obs.get("quote"))
            if not reason:
                reasons = []
                break
            reasons.append((obs, reason))
        for obs, reason in reasons[:1]:
            invalid.append({
                "driver_id": did,
                "label": row.get("label") or did,
                "reason": reason,
                "material": _material_driver(row, sensitivity_shares.get(did, 0.0), spans.get(did, 0.0)),
                "period_end": obs.get("period_end"),
                "cadence": obs.get("cadence"),
                "source": obs.get("source"),
                "source_ref": obs.get("source_ref"),
                "value": obs.get("value"),
            })
    suppressed.sort(key=lambda x: str(x.get("period_end") or "")[:10], reverse=True)
    reason_counts: dict[str, int] = {}
    for item in suppressed:
        reason = str(item.get("reason") or "unknown")
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
    return {"checked": checked, "invalid": invalid, "suppressed": suppressed[:20],
            "suppressed_reason_counts": dict(sorted(reason_counts.items()))}


def _driver_observation_diagnostics(conn, symbol: str, region: str) -> dict[str, dict[str, Any]]:
    rows = _q(conn, """SELECT driver_id, period_end, cadence, source, source_ref
                       FROM driver_kpi_observations
                       WHERE symbol = :s AND region = :r
                       ORDER BY driver_id, period_end""", s=symbol.upper(), r=region)
    out: dict[str, dict[str, Any]] = {}
    for did, pe, cad, src, ref in rows:
        d = out.setdefault(str(did), {"n_observations": 0, "sources": set(), "latest_sources": set(), "latest_refs": []})
        d["n_observations"] += 1
        d["sources"].add(str(src))
        pe_s = str(pe)[:10] if pe else None
        if not pe_s:
            continue
        if not d.get("latest_period") or pe_s > d["latest_period"]:
            d["latest_period"] = pe_s
            d["latest_cadence"] = cad
            d["latest_sources"] = {str(src)}
            d["latest_refs"] = [str(ref)] if ref else []
        elif pe_s == d.get("latest_period"):
            d["latest_sources"].add(str(src))
            if ref:
                d["latest_refs"].append(str(ref))
    for d in out.values():
        d["sources"] = sorted(d.get("sources") or [])
        d["latest_sources"] = sorted(d.get("latest_sources") or [])
        d["latest_refs"] = sorted(set(d.get("latest_refs") or []))[:5]
    return out


def _freshness_root_cause(diag: dict[str, Any], row: dict) -> str:
    latest_sources = set(diag.get("latest_sources") or [])
    history_source = str(row.get("history_source") or "")
    if not diag:
        return "missing_driver_observations"
    reported = row.get("reported") or {}
    reported_period = str(reported.get("period_end") or "")[:10]
    latest_period = str(diag.get("latest_period") or "")[:10]
    for item in reported.get("skipped_invalid_observations") or []:
        pe = str((item or {}).get("period_end") or "")[:10]
        if pe and latest_period and pe >= latest_period and (not reported_period or pe > reported_period):
            return "validator_rejected_current_candidates"
    if "company_segments" in latest_sources or history_source == "company_segments":
        return "segment_refresh_or_quarterly_segment_mapping_gap"
    if latest_sources & {"filing", "press_release", "transcript"}:
        return "document_extraction_or_admission_gap_after_latest_filing"
    if latest_sources & {"xbrl"}:
        return "statement_fact_refresh_or_driver_mapping_gap"
    return "driver_observation_lag"


def _forecast_bias_threshold(row: dict) -> float:
    return FORECAST_BIAS_RATIO_THRESHOLD if (row.get("unit") or "") == "ratio" else FORECAST_BIAS_GROWTH_THRESHOLD


def _forecast_calibration_applied(row: dict) -> dict[str, Any] | None:
    trend = row.get("trend") if isinstance(row, dict) else None
    cal = (trend or {}).get("forecast_calibration") if isinstance(trend, dict) else None
    if not isinstance(cal, dict):
        return None
    try:
        applied = abs(float(cal.get("applied") or 0.0))
    except (TypeError, ValueError):
        applied = 0.0
    return cal if applied > 1e-9 else None


def _forecast_calibration_for_driver(
    conn,
    symbol: str,
    region: str,
    driver_id: str,
    unit: str,
) -> dict[str, Any] | None:
    from . import forecast_ledger as FL

    calibration = FL.trend_calibration_for_driver(
        conn,
        symbol,
        region,
        driver_id,
        min_sample=FORECAST_BIAS_MIN_SAMPLE,
        unit=unit,
    )
    return calibration if FL.calibration_is_plausible(calibration, unit) else None


def _provider_conflicts_for_symbol(conn, symbol: str, region: str) -> list[dict[str, Any]]:
    try:
        from . import forecast_ledger as FL

        report = FL.provider_integrity_report(conn, region=region, symbols=[symbol], conflict_limit=120)
        return [c for c in (report.get("conflicts") or []) if isinstance(c, dict)]
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.debug("provider integrity report failed for %s: %s", symbol, e)
        return []


def _analysis_integrity_gate(read: dict) -> dict[str, Any]:
    """Hard invariants for showing an investor-grade read.

    These are not caution labels. A blocker means the arithmetic or accounting
    contradicts itself and the read should be held for repair.
    """
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    price = read.get("price") or {}
    spot = _num(price.get("spot"))
    try:
        DV.annotate_read(read)
    except Exception as e:
        checks["issuer_driver_validity_error"] = str(e)[:120]
    drivers = read.get("drivers") or {}
    sensitivities = read.get("sensitivities") or []
    sensitivity_shares = _sensitivity_shares(sensitivities)
    sensitivity_spans = _sensitivity_spans(sensitivities)
    validity_by_driver: dict[str, dict[str, Any]] = {}
    for did, row in drivers.items():
        if str(did).startswith("__") or not isinstance(row, dict):
            continue
        meta = row.get("issuer_driver_validity") or DV.driver_validity(str(did), row)
        row["issuer_driver_validity"] = meta
        validity_by_driver[str(did)] = meta
    checks["issuer_driver_validity"] = validity_by_driver

    def _invalid_driver_item(code: str, did: str, surface: str, *, price_surface: bool = True) -> dict[str, Any]:
        row = drivers.get(did) or {}
        meta = validity_by_driver.get(did) or DV.driver_validity(did, row)
        label = row.get("label") or did
        required = "a dated issuer print and observation lineage" if price_surface else "a dated issuer print"
        return _gate_item(
            code,
            f"{label}: {surface} references a driver that lacks {required}.",
            driver_id=did,
            root_cause=str(meta.get("root_cause") or "issuer_driver_invalid"),
            repair=str(meta.get("repair") or f"remove {label} from {surface} until the driver has issuer-valid source lineage"),
        )

    identity = (read.get("structure") or {}).get("identity") or {}
    if identity.get("ok") is False:
        blockers.append(_gate_item(
            "accounting_identity_failed",
            "The segment layer does not reconcile to reported revenue closely enough to publish the read.",
            root_cause="segment_taxonomy_or_partition_mismatch",
            repair="collapse to the finest revenue partition that reconciles, or fall back to total revenue until the segment layer is clean",
        ))

    taxonomy = (read.get("structure") or {}).get("taxonomy_admission")
    if isinstance(taxonomy, dict):
        checks["taxonomy_admission"] = taxonomy
        if taxonomy.get("status") != "pass":
            rejected = taxonomy.get("blockers") or [{
                "root_cause": "taxonomy_admission_not_pass",
                "repair": "rerun issuer-driver taxonomy admission and repair before publishing the read",
            }]
            for item in rejected:
                if not isinstance(item, dict):
                    continue
                did = str(item.get("driver_id") or "")
                row = drivers.get(did) or {}
                label = row.get("label") or did or item.get("segment") or "Driver taxonomy"
                blockers.append(_gate_item(
                    "issuer_driver_taxonomy_blocked",
                    f"{label}: the structure tried to price a driver that is not born from a reported issuer line or stated operating KPI.",
                    driver_id=did or None,
                    root_cause=str(item.get("root_cause") or "driver_not_born_from_issuer_source"),
                    repair=str(item.get("repair") or "collapse to the issuer-reported segment growth line, attach a verified product-line share, or demote the theme to evidence"),
                ))
    else:
        checks["taxonomy_admission"] = {
            "status": "missing",
            "root_cause": "structure_authored_before_taxonomy_gate",
            "repair": "reauthor or repair the structure so every priced driver carries taxonomy admission status",
        }

    try:
        from . import coherence as COH
        for finding in COH.findings_for_structure(str(read.get("symbol") or ""), read.get("structure") or {}):
            warnings.append(_gate_item(
                "read_rationale_stale_or_contradictory",
                "The investor-facing rationale is stale or contradicts the active driver structure.",
                root_cause=finding.get("root_cause") or "rationale_does_not_match_active_structure",
                repair=finding.get("repair") or "rewrite rationale from the active structure",
            ))
            checks.setdefault("read_rationale_coherence", []).append(finding)
    except Exception as e:
        checks["read_rationale_coherence_error"] = str(e)[:120]

    for did, row in drivers.items():
        meta = validity_by_driver.get(str(did)) or {}
        admission = row.get("analysis_admission") or {}
        admission_status = admission.get("status") if isinstance(admission, dict) else admission
        material = _material_driver(row, sensitivity_shares.get(str(did), 0.0), sensitivity_spans.get(str(did), 0.0))
        if admission_status == "admitted" and not meta.get("price_needs_allowed"):
            blockers.append(_invalid_driver_item(
                "issuer_driver_invalid_admitted",
                str(did),
                "the admitted price-needs table",
            ))
        if material and not meta.get("display_allowed"):
            blockers.append(_invalid_driver_item(
                "issuer_driver_missing_print_material",
                str(did),
                "the material driver table",
                price_surface=False,
            ))

        pi = row.get("price_implied") or {}
        price_at = _num(pi.get("price_at"))
        if spot and price_at is not None and abs(price_at / spot - 1.0) > PRICE_SOLVE_TOLERANCE:
            blockers.append(_gate_item(
                "math_price_implied_miss",
                f"{row.get('label') or did}: the solved price-needed value prices at ${price_at:,.2f}, not today's ${spot:,.2f}.",
                driver_id=did,
                root_cause="solver_reproduction_mismatch",
                repair="rerun the solve after structural repairs; if it persists, remove the driver from the published price-needs read",
            ))

        if _ratio_like(did, row):
            vals = [
                ("reported", _num((row.get("reported") or {}).get("value"))),
                ("trend", _num(((row.get("trend") or {}).get("path") or [None])[0])),
                ("price needs", _num(pi.get("value"))),
            ]
            for source, value in vals:
                if value is not None and value > RATIO_UPPER_BOUND:
                    blockers.append(_gate_item(
                        "accounting_ratio_out_of_bounds",
                        f"{row.get('label') or did}: {source} is {value:.1%}, above the maximum possible 100% ratio.",
                        driver_id=did,
                        root_cause="ratio_observation_or_basis_mismatch",
                        repair="drop the contaminated ratio driver and use filed operating margin until the source denominator is fixed",
                    ))

        if material and not row.get("definition"):
            warnings.append(_gate_item(
                "material_definition_missing",
                f"{row.get('label') or did}: the read needs a source-basis definition before this material driver is shown as investor-ready.",
                driver_id=did,
                root_cause="missing_driver_denominator",
                repair="attach a denominator/basis definition to the driver row",
            ))

    expectations = read.get("expectations") or {}
    sentence = expectations.get("sentence") or {}
    sentence_parts = sentence.get("parts") or {}
    sentence_driver = str(sentence_parts.get("driver_id") or sentence.get("driver_id") or "")
    if sentence_driver:
        meta = validity_by_driver.get(sentence_driver)
        if not meta:
            blockers.append(_gate_item(
                "issuer_driver_unknown_headline",
                f"The headline sentence references {sentence_driver}, which is not in the active driver table.",
                driver_id=sentence_driver,
                root_cause="headline_driver_not_in_table",
                repair="rebuild expectations from the active driver table before publishing the read",
            ))
        elif not meta.get("headline_allowed"):
            blockers.append(_invalid_driver_item(
                "issuer_driver_invalid_headline",
                sentence_driver,
                "the headline sentence",
            ))

    path_driver = str(((expectations.get("path") or {}).get("driver_id")) or "")
    if path_driver and not (validity_by_driver.get(path_driver) or {}).get("price_needs_allowed"):
        blockers.append(_invalid_driver_item(
            "issuer_driver_invalid_path",
            path_driver,
            "the price-needs path",
        ))

    for row in expectations.get("ruler") or []:
        if not isinstance(row, dict):
            continue
        did = str(row.get("driver_id") or "")
        if not did:
            continue
        priced = _num(row.get("price_needs")) is not None
        admitted = str(row.get("analysis_admission") or "") == "admitted"
        if (priced or admitted) and not (validity_by_driver.get(did) or {}).get("price_needs_allowed"):
            blockers.append(_invalid_driver_item(
                "issuer_driver_invalid_ruler",
                did,
                "the price-needs ruler",
            ))

    for did in sorted(_case_driver_ids(read.get("case") or {})):
        if did in validity_by_driver and not validity_by_driver[did].get("case_allowed"):
            blockers.append(_invalid_driver_item(
                "issuer_driver_invalid_case_reference",
                did,
                "the bull/bear case",
                price_surface=False,
            ))

    for item in read.get("fragile") or []:
        if not isinstance(item, dict):
            continue
        did = str(item.get("driver_id") or "")
        if did and did in validity_by_driver and not validity_by_driver[did].get("price_needs_allowed"):
            blockers.append(_invalid_driver_item(
                "issuer_driver_invalid_fragility",
                did,
                "the fragile-assumption surface",
            ))

    sens_by_driver = {s.get("driver_id"): s for s in sensitivities if s.get("driver_id")}
    for did, s in sens_by_driver.items():
        row = drivers.get(did) or {}
        up, down = _num(s.get("price_up")), _num(s.get("price_down"))
        if up is None or down is None or abs(up - down) < 1e-9:
            continue
        ref_price = _num(price.get("at_trend")) or _num(price.get("spot"))
        if ref_price and abs(up - down) / ref_price <= MATERIAL_DIRECTION_TOLERANCE:
            continue
        direction = _driver_direction(did, row)
        share = sensitivity_shares.get(did, 0.0)
        raw_span = _num(s.get("span_pct")) or 0.0
        def _direction_item(text: str, repair: str) -> dict[str, Any]:
            return _gate_item(
                "math_direction_inverted",
                text,
                driver_id=did,
                root_cause="driver_sign_or_expression_mismatch",
                repair=repair,
            )
        inverted_item = None
        if direction > 0 and up < down:
            inverted_item = _direction_item(
                f"{row.get('label') or did}: raising the driver lowers the model price in the sensitivity run.",
                "rewrite the structure expression so margin-like drivers increase the priced margin",
            )
        elif direction < 0 and up > down:
            inverted_item = _direction_item(
                f"{row.get('label') or did}: raising a cost-like driver increases the model price in the sensitivity run.",
                "rewrite the structure expression so cost-like drivers reduce the priced margin",
            )
        if inverted_item and raw_span >= MATERIAL_SENSITIVITY_SHARE:
            blockers.append(inverted_item)
        elif inverted_item:
            checks.setdefault("immaterial_direction_inversions", []).append({
                "driver_id": did,
                "label": row.get("label") or did,
                "sensitivity_share": round(share, 4),
                "span_pct": round(raw_span, 4),
                "price_up": up,
                "price_down": down,
                "text": inverted_item["text"],
            })

    spans = [(s.get("driver_id"), _num(s.get("span_pct")) or 0.0) for s in sensitivities]
    total_span = sum(v for _, v in spans if v > 0)
    if total_span > 0:
        top_id, top_span = max(spans, key=lambda kv: kv[1])
        share = top_span / total_span if total_span else 0.0
        checks["dominant_sensitivity_share"] = round(share, 4)
        if share >= DOMINANT_SENSITIVITY_SHARE:
            row = drivers.get(top_id) or {}
            context = _dominant_sensitivity_context(read, str(top_id), share)
            checks["dominant_sensitivity"] = context
            if not context.get("explained"):
                warnings.append(_gate_item(
                    "fragile_single_driver",
                    f"{row.get('label') or top_id}: one driver carries {share:.0%} of measured valuation sensitivity.",
                    driver_id=top_id,
                    root_cause="sensitivity_concentration",
                    repair="make the dominant dependency explicit in the read narrative and watch list",
                ))

    status = "blocked" if blockers else ("degraded" if warnings else "pass")
    return {
        "status": status,
        "blockers": blockers,
        "warnings": warnings,
        "checks": checks,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def audit(read: dict, conn, region: str = "us", *, observations: dict[str, list[dict]] | None = None) -> dict[str, Any]:
    """The checks. Returns flags plus an integrity gate. Never raises."""
    flags: list[dict] = []
    checks: dict[str, Any] = {}
    gate = {"status": "pass", "blockers": [], "warnings": [], "checks": {}, "checked_at": datetime.now(timezone.utc).isoformat()}
    sym = str(read.get("symbol") or "").upper()
    drivers = read.get("drivers") or {}
    structure = read.get("structure") or {}
    price = read.get("price") or {}
    try:
        gate = _analysis_integrity_gate(read)
        sensitivity_shares = _sensitivity_shares(read.get("sensitivities") or [])
        sensitivity_spans = _sensitivity_spans(read.get("sensitivities") or [])
        usefulness = _analysis_usefulness_gate(read, sensitivity_shares)
        gate.setdefault("checks", {})["analysis_usefulness"] = usefulness.get("checks") or {}
        checks["analysis_usefulness"] = usefulness.get("checks") or {}
        for w in usefulness.get("warnings") or []:
            _add_gate_warning(gate, w)
        displayed_obs = _displayed_observation_findings(read, observations, sensitivity_shares, sensitivity_spans)
        gate.setdefault("checks", {})["displayed_observation_validation"] = displayed_obs
        checks["displayed_observation_validation"] = displayed_obs
        for finding in displayed_obs.get("invalid") or []:
            item = _gate_item(
                "invalid_displayed_observation",
                (
                    f"{finding.get('label') or finding.get('driver_id')}: the reported row is not supported by "
                    "a source quote specific to that driver."
                    if finding.get("source")
                    else f"{finding.get('label') or finding.get('driver_id')}: all candidate source rows failed observation validation."
                ),
                driver_id=finding.get("driver_id"),
                root_cause=str(finding.get("reason") or "observation_quote_failed_driver_validation"),
                repair="quarantine the invalid observation rows, refresh the source pipeline for this driver, and publish only a row whose quote states the driver and value",
            )
            if finding.get("source"):
                gate.setdefault("blockers", []).append(item)
            elif finding.get("material"):
                _add_gate_warning(gate, item)
        # 1. freshness -------------------------------------------------------
        newest = _newest_reported_period(conn, sym)
        checks["newest_reported_period"] = newest
        as_of = datetime.now(timezone.utc).date()
        obs_diag = _driver_observation_diagnostics(conn, sym, region) if newest else {}
        if newest:
            newest_age = _age_days(newest, as_of)
            checks["newest_reported_period_age_days"] = newest_age
            if newest_age is not None and newest_age > MAX_COMPANY_FACT_AGE_DAYS:
                _add_gate_warning(gate, _gate_item(
                    "stale_symbol_financials",
                    (
                        f"The newest company revenue print on file is {newest}, {newest_age} days old; "
                        "the read cannot prove it is using current filings."
                    ),
                    root_cause="company_fact_refresh_or_non_us_statement_coverage_gap",
                    repair="refresh FMP statements, filings, segments, transcripts, and company facts before publishing any read for this symbol",
                ))
            for did, d in drivers.items():
                pe = (d.get("reported") or {}).get("period_end")
                if not pe:
                    continue
                q = _quarters_between(str(pe), newest)
                age = _age_days(str(pe), as_of)
                material = _freshness_material_driver(sensitivity_shares.get(did, 0.0), sensitivity_spans.get(did, 0.0))
                threshold = CURRENT_MATERIAL_DRIVER_QUARTERS if material else STALE_QUARTERS
                quarter_stale = q is not None and q >= threshold
                age_stale = age is not None and age > MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS
                if quarter_stale or age_stale:
                    diag = dict(obs_diag.get(did) or {})
                    diag.update({
                        "driver_id": did,
                        "label": d.get("label") or did,
                        "latest_driver_period": str(pe)[:10],
                        "newest_reported_period": newest,
                        "quarters_behind": q,
                        "driver_print_age_days": age,
                        "max_driver_print_age_days": MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS,
                        "freshness_threshold_quarters": threshold,
                        "root_cause": _freshness_root_cause(diag, d),
                        "material": material,
                        "sensitivity_share": round(sensitivity_shares.get(did, 0.0), 4),
                    })
                    checks.setdefault("driver_freshness", []).append(diag)
                    if quarter_stale and q is not None:
                        lag_text = f"{q} quarters behind the newest reported period ({newest})"
                    else:
                        lag_text = f"{age} days old"
                    flags.append({"code": "stale_print", "severity": "high" if material else "low", "driver_id": did,
                                  "text": f"{d.get('label') or did}: the trend starts from a print for {str(pe)[:10]}, {lag_text}."})
                    if material and quarter_stale:
                        _add_gate_warning(gate, _gate_item(
                            "stale_material_driver",
                            f"{d.get('label') or did}: this material driver is {q} quarters behind the newest reported period.",
                            driver_id=did,
                            root_cause=diag["root_cause"],
                            repair="refresh statement, segment, filing, transcript, and press-release KPI observations once; if still stale, route the missing-source diagnosis to the operator",
                        ))
                    elif age_stale:
                        _add_gate_warning(gate, _gate_item(
                            "stale_displayed_driver",
                            f"{d.get('label') or did}: the displayed print is {age} days old, above the {MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS}-day freshness window.",
                            driver_id=did,
                            root_cause=diag["root_cause"],
                            repair="refresh statement, segment, filing, transcript, and press-release KPI observations; if still stale, route the missing-source diagnosis to the operator",
                        ))
        # 1b. calibration feedback -------------------------------------------
        for did, d in drivers.items():
            # The calibration bias is an additive rate and is only comparable
            # for rate-like drivers. Absolute-unit errors (revenue, users,
            # dollars, etc.) must not be formatted or gated as percentages.
            if str(d.get("unit") or "").lower() not in {"pct", "ratio"}:
                continue
            share = sensitivity_shares.get(did, 0.0)
            material = _material_driver(d, share, sensitivity_spans.get(did, 0.0))
            cal = _forecast_calibration_for_driver(
                conn,
                sym,
                region,
                str(did),
                str(d.get("unit") or "").lower(),
            )
            if not cal:
                continue
            threshold = _forecast_bias_threshold(d)
            if abs(float(cal.get("bias") or 0.0)) < threshold:
                continue
            direction = "under-forecasted" if float(cal["bias"]) > 0 else "over-forecasted"
            cal = {
                **cal,
                "label": d.get("label") or did,
                "threshold": threshold,
                "material": material,
                "sensitivity_share": round(share, 4),
                "direction": direction,
            }
            applied = _forecast_calibration_applied(d)
            if applied:
                cal["applied_to_current_trend"] = True
                cal["applied"] = applied.get("applied")
                cal["applied_scope"] = applied.get("scope")
            checks.setdefault("forecast_calibration", []).append(cal)
            flags.append({
                "code": "forecast_bias",
                "severity": "low" if applied else ("medium" if material else "low"),
                "driver_id": did,
                "text": (
                    f"{d.get('label') or did}: prior trend forecasts {direction} actual prints "
                    f"by {abs(float(cal['bias'])):.1%} on average across {cal['n']} resolved observations."
                    + (" The current trend path already applies the calibration correction." if applied else "")
                ),
            })
            if material and not applied:
                _add_gate_warning(gate, _gate_item(
                    "forecast_calibration_bias",
                    f"{d.get('label') or did}: resolved forecast history shows a {direction} trend bias of {abs(float(cal['bias'])):.1%}.",
                    driver_id=did,
                    root_cause="resolved_forecast_error_bias",
                    repair="recalibrate the driver's trend/fade prior or source mapping, then rerun the read baseline",
                ))
        # 1c. provider contradictions ----------------------------------------
        provider_conflicts = _provider_conflicts_for_symbol(conn, sym, region)
        for conflict in provider_conflicts:
            did = str(conflict.get("driver_id") or "")
            row = drivers.get(did) or {}
            reported = row.get("reported") or {}
            reported_pe = str((reported.get("period_end") or ""))[:10]
            conflict_pe = str(conflict.get("period_end") or "")[:10]
            if not did or not row or not reported_pe or conflict_pe != reported_pe:
                continue
            reported_cadence = str(reported.get("cadence") or "").lower()
            conflict_cadence = str(conflict.get("cadence") or "").lower()
            if reported_cadence and conflict_cadence and reported_cadence != conflict_cadence:
                continue
            reported_source = str(reported.get("source") or "").lower()
            conflict_sources = {str(s or "").lower() for s in (conflict.get("sources") or [])}
            if reported_source and reported_source not in conflict_sources and reported_source in {"xbrl", "company_segments"}:
                continue
            share = sensitivity_shares.get(did, 0.0)
            material = _material_driver(row, share, sensitivity_spans.get(did, 0.0))
            detail = {
                **conflict,
                "label": row.get("label") or did,
                "material": material,
                "sensitivity_share": round(share, 4),
            }
            checks.setdefault("provider_integrity", []).append(detail)
            flags.append({
                "code": "provider_conflict",
                "severity": "high" if material else "medium",
                "driver_id": did,
                "text": (
                    f"{row.get('label') or did}: providers disagree on the {conflict_pe} print "
                    f"by {float(conflict.get('spread') or 0.0):.1%}."
                ),
            })
            if material:
                _add_gate_warning(gate, _gate_item(
                    "provider_contradiction",
                    f"{row.get('label') or did}: provider values disagree materially on the print used by the read.",
                    driver_id=did,
                    root_cause="provider_data_disagreement",
                    repair="reconcile FMP, filings/segments, transcript, and XBRL observations; publish only the admitted source and quarantine the conflicting row",
                ))
        # 2. the street --------------------------------------------------------
        cons = _consensus_by_fy(conn, sym, region)
        path = _at_trend_revenue_path(read, years=2)
        hist = (price.get("stamp") or {}).get("hist") or {}
        checks["at_trend_revenue"] = path
        if path and cons and hist.get("latest_revenue"):
            cons, scale_basis = _scale_consensus_to_model_currency(conn, sym, cons, float(hist.get("latest_revenue") or 0))
            if scale_basis:
                checks["street_revenue_scale_basis"] = scale_basis
            # the fiscal years after the newest reported year, in order
            fys = sorted(k for k in cons if cons[k].get("revenue"))
            latest_fy_end = None
            rows = _q(conn, "SELECT MAX(period_end) FROM company_facts WHERE symbol = :s AND fp = 'FY' AND concept IN ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax')", s=sym)
            latest_fy_end = str(rows[0][0])[:10] if rows and rows[0] and rows[0][0] else None
            future = [k for k in fys if not latest_fy_end or k > latest_fy_end][:2]
            comp = []
            for i, k in enumerate(future):
                if i < len(path) and cons[k]["revenue"]:
                    diff = path[i] / float(cons[k]["revenue"]) - 1.0
                    comp.append({"fy": k, "at_trend": round(path[i]), "street": cons[k]["revenue"], "diff": round(diff, 4), "n": cons[k].get("n")})
            checks["street"] = comp
            worst = max(comp, key=lambda x: abs(x["diff"])) if comp else None
            if worst and abs(worst["diff"]) > STREET_BAND:
                direction = "below" if worst["diff"] < 0 else "above"
                street_recon = _street_reconciliation(read, worst)
                checks["street_reconciliation"] = street_recon
                if not street_recon.get("explained"):
                    flags.append({"code": "street_gap", "severity": "medium",
                                  "text": f"At trend the model's revenue for {worst['fy'][:4]} is {worst['diff']:+.0%} against the street's {worst['street'] / 1e9:.1f}bn ({worst['n']} analysts)."})
                    _add_gate_warning(gate, _gate_item(
                        "street_gap_unexplained",
                        f"The at-trend revenue path is {abs(worst['diff']):.0%} {direction} the street for {worst['fy'][:4]}.",
                        root_cause="operating_path_consensus_reconciliation_gap",
                        repair="reconcile driver trend assumptions to consensus revenue, or explicitly mark the read as a variant view with the diverging driver bridge",
                    ))
        # 3. the shock -----------------------------------------------------------
        obs = observations or {}
        for s in read.get("sensitivities") or []:
            did = s.get("driver_id")
            d = drivers.get(did) or {}
            size = s.get("shock_size")
            if size is None or "sd of" not in str(s.get("shock_basis") or ""):
                continue
            recent = _recent_sd(obs.get(did) or [])
            broken = (recent is not None and recent > 0 and float(size) > 2.5 * recent) or ((d.get("unit") == "ratio") and float(size) > 0.15)
            if broken:
                flags.append({"code": "broken_shock", "severity": "medium", "driver_id": did,
                              "text": f"{d.get('label') or did}: the shock is {float(size) * 100:.0f} points from the whole history"
                                      + (f", against {recent * 100:.0f} over the last {SHOCK_RECENT_N} prints" if recent is not None else "")
                                      + "; the history spans a regime break."})
        # 4. the kernel ----------------------------------------------------------
        ki = _kernel_inputs(conn, sym and read) if sym else None
        spot, at_trend = price.get("spot"), price.get("at_trend")
        if spot and at_trend:
            gap = at_trend / spot - 1.0
            checks["kernel_gap"] = round(gap, 4)
            street_ok = bool(checks.get("street")) and all(abs(x["diff"]) <= STREET_BAND for x in checks["street"])
            bridge = _bridge(read)
            checks["bridge"] = bridge
            recon = _kernel_reconciliation(read, bridge, ki)
            checks["kernel_reconciliation"] = recon
            if abs(gap) > KERNEL_GAP and street_ok:
                explained = not recon.get("needs_operator")
                if not explained:
                    flags.append({"code": "kernel_gap", "severity": "high",
                                  "text": (
                                      f"At trend the model prices {gap:+.0%} against today's price while its revenue path sits within {STREET_BAND:.0%} of the street; "
                                      "the non-revenue valuation bridge remains unexplained."
                                      + (f" {bridge['text']}" if bridge and bridge.get("text") else "")
                                  )})
                    _add_gate_warning(gate, _gate_item(
                        "kernel_gap_unexplained",
                        f"At trend the model prices {gap:+.0%} against today's price while revenue is near consensus, and the margin/rate/multiple bridge did not explain it.",
                        root_cause=str(recon.get("classification") or "unexplained_after_reconciliation"),
                        repair="complete the non-revenue bridge: margin path, WACC, terminal multiple, cash conversion, tax, dilution, capex, and NWC until the price gap is explained or closed",
                    ))
            elif abs(gap) > KERNEL_GAP and not checks.get("street"):
                explained = not recon.get("needs_operator")
                if not explained:
                    flags.append({"code": "kernel_gap", "severity": "medium",
                                  "text": f"At trend the model prices {gap:+.0%} against today's price; no street path is on file to say whether the gap is operating or kernel."})
                    _add_gate_warning(gate, _gate_item(
                        "kernel_gap_unexplained",
                        f"At trend the model prices {gap:+.0%} against today's price, but no street path is on file to localize the gap.",
                        root_cause="valuation_kernel_gap_without_consensus_bridge",
                        repair="load a street revenue path, then rerun the kernel bridge before marking the read investor-ready",
                    ))
        # 4b. kernel inputs the filings can check (register 73) ---------------------
        if ki:
            checks["kernel_inputs"] = ki
            kernel_mismatches = _kernel_input_mismatches(ki)
            ct, kt = ki.get("cash_tax_rate"), ki.get("kernel_tax_rate")
            if ct is not None and kt is not None and abs(float(ct) - float(kt)) > 0.08:
                flags.append({"code": "kernel_inputs", "severity": "medium",
                              "text": f"The kernel taxes cash flows at {float(kt):.0%}; over its last {len(ki.get('cash_tax_years') or [])} fiscal years the company paid {float(ct):.0%} of pre-tax income in cash tax."})
            sc, kd = ki.get("share_count_annual_change"), ki.get("kernel_dilution_annual")
            if sc is not None and kd is not None and abs(float(sc) - float(kd)) > 0.02:
                flags.append({"code": "kernel_inputs", "severity": "low",
                              "text": f"The kernel's share count moves {float(kd):+.1%} a year; the filed share count moved {float(sc):+.1%} a year over {ki.get('share_count_years', ['', ''])[0][:4]} to {ki.get('share_count_years', ['', ''])[1][:4]}."})
            if kernel_mismatches:
                _add_gate_warning(gate, _gate_item(
                    "kernel_inputs_reconciliation_required",
                    "Filing-checked valuation kernel inputs differ materially from the read's tax or dilution assumptions.",
                    root_cause="filing_checked_kernel_input_mismatch",
                    repair="reconcile cash tax, dilution, share-count, margin bridge, cash conversion, capex, and NWC assumptions before marking the read investor-ready",
                ))
        # 5. the structure -------------------------------------------------------
        if structure.get("status") == "draft" and not structure.get("reviewed_by"):
            flags.append({"code": "unreviewed", "severity": "low", "text": f"Structure v{structure.get('version')} is a draft no person has reviewed."})
        active_segment_ids = {str(seg.get("id")) for seg in (structure.get("segments") or []) if isinstance(seg, dict) and seg.get("id")}
        for seg in structure.get("collapsed") or []:
            if str(seg) not in active_segment_ids:
                checks.setdefault("stale_collapsed_segments", []).append(str(seg))
                continue
            carrier_context = _segment_carrier_context(structure, drivers, str(seg))
            checks.setdefault("segment_carriers", []).append(carrier_context)
            if not carrier_context.get("intentional"):
                flags.append({"code": "collapsed", "severity": "medium", "driver_id": f"{seg}_growth",
                              "text": f"{seg}: the author's decomposition was removed for lack of a print; the segment is carried by its revenue growth alone."})
        for did, d in drivers.items():
            if (d.get("trend") or {}).get("unpriceable"):
                flags.append({"code": "unpriceable", "severity": "low", "driver_id": did, "text": f"{d.get('label') or did} is unpriceable until observed."})
        cov = read.get("coverage") or {}
        if cov.get("n_drivers") and cov.get("n_meeting") is not None and cov["n_meeting"] * 2 < cov["n_drivers"]:
            flags.append({"code": "thin_prints", "severity": "medium",
                          "text": f"Only {cov['n_meeting']} of {cov['n_drivers']} drivers have enough provenanced history (four quarterly prints or three audited annual observations)."})
        week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        rows = _q(conn, "SELECT COUNT(*) FROM company_driver_models WHERE symbol = :s AND region = :r AND created_at >= :w", s=sym, r=region, w=week_ago)
        n_week = int(rows[0][0]) if rows and rows[0] else 0
        checks["versions_this_week"] = n_week
        if n_week > CHURN_VERSIONS_PER_WEEK:
            flags.append({"code": "churn", "severity": "low", "text": f"{n_week} structure versions stored this week."})
    except Exception as e:
        log.warning("audit(%s): %s", sym, e)
        checks["error"] = str(e)[:120]
        gate = {**gate, "status": "blocked", "blockers": (gate.get("blockers") or []) + [_gate_item("integrity_gate_failed", "The integrity gate itself failed while checking the read.")]}
    _sync_gate_status(gate)
    checks["analysis_integrity"] = gate.get("checks") or {}
    for b in gate.get("blockers") or []:
        flags.append({"code": b.get("code"), "severity": "high", "driver_id": b.get("driver_id"), "text": b.get("text")})
    for w in gate.get("warnings") or []:
        flags.append({"code": w.get("code"), "severity": "medium", "driver_id": w.get("driver_id"), "text": w.get("text")})
    order = {"high": 0, "medium": 1, "low": 2}
    flags.sort(key=lambda f: (order.get(f["severity"], 3), f["code"]))
    polish = _polish_grade(flags, gate, checks)
    checks["polish"] = polish
    return {"flags": flags, "n_high": sum(1 for f in flags if f["severity"] == "high"),
            "n_medium": sum(1 for f in flags if f["severity"] == "medium"), "checks": checks,
            "gate": gate, "polish": polish, "audited_at": datetime.now(timezone.utc).isoformat()}


def persist(conn, symbol: str, region: str, structure_version: int, result: dict) -> bool:
    """One row per (symbol, region, version, day); the newest audit for a version replaces the day's."""
    try:
        day = result.get("audited_at", "")[:10] or date.today().isoformat()
        checks = dict(result.get("checks") or {})
        if result.get("gate") is not None:
            checks["integrity_gate"] = result.get("gate")
        if result.get("repair") is not None:
            checks["integrity_repair"] = result.get("repair")
        if result.get("operator_message") is not None:
            checks["operator_message"] = result.get("operator_message")
        p = {"s": symbol.upper(), "r": region, "v": int(structure_version), "d": day, "nh": result.get("n_high", 0), "nm": result.get("n_medium", 0),
             "f": json.dumps(result.get("flags") or [], default=str), "c": json.dumps(checks, default=str), "at": result.get("audited_at")}
        with conn.begin_nested():
            if conn.engine.dialect.name == "sqlite":
                conn.execute(text("""INSERT OR REPLACE INTO driver_read_audits (symbol, region, structure_version, audit_day, n_high, n_medium, flags_json, checks_json, audited_at)
                                     VALUES (:s, :r, :v, :d, :nh, :nm, :f, :c, :at)"""), p)
            else:
                conn.execute(text("""INSERT INTO driver_read_audits (symbol, region, structure_version, audit_day, n_high, n_medium, flags_json, checks_json, audited_at)
                                     VALUES (:s, :r, :v, :d, :nh, :nm, :f, :c, :at)
                                     ON CONFLICT (symbol, region, structure_version, audit_day) DO UPDATE SET
                                       n_high = EXCLUDED.n_high, n_medium = EXCLUDED.n_medium, flags_json = EXCLUDED.flags_json,
                                       checks_json = EXCLUDED.checks_json, audited_at = EXCLUDED.audited_at"""), p)
        conn.commit()
        return True
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("audit persist %s: %s", symbol, e)
        return False


def patterns(conn, region: str = "us", *, days: int = 7, min_names: int = 3) -> list[dict]:
    """Codes that appear on `min_names` or more names in the window: the
    register's automatic engineering items."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = _q(conn, "SELECT symbol, flags_json FROM driver_read_audits WHERE region = :r AND audited_at >= :w", r=region, w=since)
    by_code: dict[str, set] = {}
    for sym, fj in rows:
        try:
            flags = json.loads(fj) if isinstance(fj, str) else (fj or [])
        except Exception:
            continue
        for f in flags:
            by_code.setdefault(f.get("code"), set()).add(sym)
    return sorted([{"code": c, "names": sorted(s), "n": len(s)} for c, s in by_code.items() if len(s) >= min_names], key=lambda x: -x["n"])
