"""KPI observations with provenance (driver-model plan, Phase 2).

Every row in `driver_kpi_observations` is a number the company reported, with
where it was reported and, for anything a model read, the sentence it came
from. Three sources, in order of trust:

  xbrl               standard margin/growth drivers derived from `company_facts`,
                     quarterly (three-month frames; Q4 = FY minus Q1..Q3) and annual
  company_segments   segment revenue growth per fiscal year for the structure's
                     segment drivers
  transcript         disclosed operating KPIs (units, ASP, seats, ARPU, GMV,
                     backlog ...) read from the earnings call by a small model,
                     admitted ONLY when the quoted sentence is verbatim in the
                     transcript and contains the number. No quote, no row.

The facts table needs care: Q2 and Q3 carry both a three-month and a
year-to-date value under the same period_end, and its `fy` column is the
FILING's fiscal year (a 10-K carries prior-year comparatives), so quarters are
identified by XBRL frame (CY2025Q2 = one quarter, CY2025 = one year) and a
transcript's period is the last fiscal period that ended before the call.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime, timedelta
from typing import Any
import copy

from sqlalchemy import text

from . import model as M
from .store import latest_structure

log = logging.getLogger(__name__)

EXTRACT_MODEL = os.getenv("DRIVER_KPI_EXTRACT_MODEL", "claude-haiku-4-5")
TRANSCRIPT_QUARTERS = int(os.getenv("DRIVER_KPI_TRANSCRIPT_QUARTERS", "8"))
TRANSCRIPT_MAX_CHARS = int(os.getenv("DRIVER_KPI_TRANSCRIPT_MAX_CHARS", "90000"))
# How long after a period end a document may still be reporting on it. A release comes
# 20-45 days after the quarter, a 10-K within 60; at 120 the June release of a March-quarter
# company mapped onto March and the March release then overwrote it.
PERIOD_SLACK_DAYS = int(os.getenv("DRIVER_KPI_PERIOD_SLACK_DAYS", "100"))

_QFRAME = re.compile(r"^CY\d{4}Q[1-4]$")
_YFRAME = re.compile(r"^CY\d{4}$")

# The standard drivers the XBRL source can derive. Authored ids that match
# these names get observations for free; company-specific ids do not.
XBRL_DERIVED: dict[str, tuple[Any, str | None]] = {
    "revenue_growth":   ("revenue", None),
    "total_growth":     ("revenue", None),
    "sales_growth":     ("revenue", None),
    "gross_margin":     ("gross_profit", "revenue"),
    "gaap_gross_margin": ("gross_profit", "revenue"),
    "opex_ratio":       ("operating_expenses", "revenue"),
    "operating_margin": ("operating_income", "revenue"),
    "gaap_operating_margin": ("operating_income", "revenue"),
    # The margin a company steers by, derived from the same facts it reconciles
    # in its release (register 76, 2026-09-13). A tuple numerator is a sum: the
    # first key is required, the rest add where the filer tags them.
    "non_gaap_operating_margin": (("operating_income", "sbc", "amortization", "restructuring"), "revenue"),
    "adjusted_ebitda_margin":    (("operating_income", "d_and_a", "sbc", "restructuring"), "revenue"),
    "ebitda_margin":             (("operating_income", "d_and_a"), "revenue"),
    "sbc_ratio":                 ("sbc", "revenue"),
    "d_and_a_ratio":             ("d_and_a", "revenue"),
    "intangibles_amortization_ratio": ("amortization", "revenue"),
    "restructuring_ratio":       ("restructuring", "revenue"),
}
_CONCEPTS = {
    # us-gaap first, then the ifrs-full names a 20-F filer carries (fix plan, step 5)
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "Revenue"],
    "gross_profit": ["GrossProfit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
    "operating_expenses": ["OperatingExpenses", "CostsAndExpenses", "OperatingExpense"],
    "operating_income": ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "amortization": ["AmortizationOfIntangibleAssets"],
    "restructuring": ["RestructuringCharges"],
    "depreciation": ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                     "DepreciationAmortizationAndAccretion", "DepreciationAndAmortization", "Depreciation"],
}


def _gross_profit_series_from_cost(symbol: str, conn) -> dict[str, dict[str, dict]]:
    """Gross profit fallback for filers that tag revenue and cost of revenue
    but not gross profit. NVIDIA's Q2 FY27 filing is one such case."""
    rev = xbrl_series(symbol, conn, "revenue")
    cost = xbrl_series(symbol, conn, "cost_of_revenue")
    out: dict[str, dict[str, dict]] = {"annual": {}, "quarterly": {}}
    for cadence in ("annual", "quarterly"):
        for pe, r in rev[cadence].items():
            c = cost[cadence].get(pe)
            if not c:
                continue
            g = dict(r)
            g["value"] = float(r["value"]) - float(c["value"])
            g["concept"] = f"{r['concept']}-{c['concept']}"
            g["_composite"] = True
            if r.get("derived") or c.get("derived"):
                g["derived"] = "revenue minus cost of revenue"
            out[cadence][pe] = g
    return out


def _operating_expenses_series_from_gross_profit(symbol: str, conn) -> dict[str, dict[str, dict]]:
    """Operating expense fallback when the filer tags gross profit and
    operating income but not operating expenses directly (common in IFRS 20-Fs)."""
    gp = xbrl_series(symbol, conn, "gross_profit")
    oi = xbrl_series(symbol, conn, "operating_income")
    out: dict[str, dict[str, dict]] = {"annual": {}, "quarterly": {}}
    for cadence in ("annual", "quarterly"):
        for pe, g in gp[cadence].items():
            o = oi[cadence].get(pe)
            if not o:
                continue
            row = dict(g)
            row["value"] = float(g["value"]) - float(o["value"])
            row["concept"] = f"{g['concept']}-{o['concept']}"
            row["_composite"] = True
            if g.get("derived") or o.get("derived"):
                row["derived"] = "gross profit minus operating income"
            out[cadence][pe] = row
    return out


# ---------------------------------------------------------------------------
# XBRL series
# ---------------------------------------------------------------------------
def _facts(symbol: str, conn, concepts: list[str]) -> list[dict]:
    rows = conn.execute(text("""
        SELECT concept, period_end, fp, frame, value, form, accn, filed, unit
        FROM company_facts
        WHERE symbol = :s AND concept = ANY(CAST(:c AS text[])) AND value IS NOT NULL
        ORDER BY period_end, filed DESC
    """) if conn.engine.dialect.name != "sqlite" else text("""
        SELECT concept, period_end, fp, frame, value, form, accn, filed, unit
        FROM company_facts
        WHERE symbol = :s AND concept IN ({}) AND value IS NOT NULL
        ORDER BY period_end, filed DESC
    """.format(", ".join(f"'{c}'" for c in concepts))),
        {"s": symbol, "c": concepts} if conn.engine.dialect.name != "sqlite" else {"s": symbol}).fetchall()
    out = []
    for r in rows:
        out.append({"concept": r[0], "period_end": str(r[1])[:10], "fp": r[2], "frame": r[3],
                    "value": float(r[4]), "form": r[5], "accn": r[6],
                    "filed": str(r[7])[:10] if r[7] else None, "unit": r[8]})
    # first concept with rows wins (the list encodes tag preference)
    for c in concepts:
        sub = [x for x in out if x["concept"] == c]
        if sub:
            units = {str(x.get("unit") or "") for x in sub if x.get("unit")}
            if len(units) <= 1:
                return sub
            preferred = "USD" if "USD" in units else sorted(units)[0]
            return [x for x in sub if str(x.get("unit") or "") == preferred]
    return []


def xbrl_series(symbol: str, conn, key: str, concepts: list[str] | None = None) -> dict[str, dict[str, dict]]:
    """{"annual": {period_end: fact}, "quarterly": {period_end: fact}} for a
    concept group, three-month quarters only, Q4 derived from FY - Q1..Q3
    when the filer reports no Q4 frame. Latest filing wins per period."""
    facts = _facts(symbol, conn, concepts or _CONCEPTS[key])
    annual: dict[str, dict] = {}
    quarterly: dict[str, dict] = {}
    ytd: dict[str, dict] = {}
    for f in facts:
        pe, fr, fp = f["period_end"], f.get("frame") or "", f.get("fp")
        if fp == "FY" or _YFRAME.match(fr):
            annual.setdefault(pe, f)
        elif _QFRAME.match(fr):
            quarterly.setdefault(pe, f)
        elif fp in ("Q1", "Q2", "Q3"):
            ytd.setdefault(pe, f)          # no frame: may be YTD or 3-month; resolved below
    # A Q1 without a frame is a three-month value by definition. For Q2/Q3
    # without a frame, the SMALLER of the values seen for that period is the
    # three-month one; if only one value exists it is ambiguous and skipped.
    seen: dict[str, list[dict]] = {}
    for f in facts:
        if f.get("fp") in ("Q1", "Q2", "Q3") and not f.get("frame"):
            seen.setdefault(f["period_end"], []).append(f)
    for pe, fs in seen.items():
        if pe in quarterly:
            continue
        if fs[0]["fp"] == "Q1":
            quarterly[pe] = fs[0]
        elif len({round(x["value"]) for x in fs}) >= 2:
            quarterly[pe] = min(fs, key=lambda x: x["value"])
    # Q4 = FY - (Q1 + Q2 + Q3) within the fiscal year ending at that FY period
    for fy_pe, fy_fact in annual.items():
        if fy_pe in quarterly:
            continue
        fy_end = date.fromisoformat(fy_pe)
        prior = [q for q in quarterly if 0 < (fy_end - date.fromisoformat(q)).days <= 300]
        if len(prior) >= 3:
            prior = sorted(prior)[-3:]
            q4 = fy_fact["value"] - sum(quarterly[q]["value"] for q in prior)
            quarterly[fy_pe] = dict(fy_fact, value=q4, derived="FY minus Q1..Q3")
    return {"annual": annual, "quarterly": quarterly}


def financial_statement_series(symbol: str, conn, key: str) -> dict[str, dict[str, dict]]:
    if key == "gross_profit":
        direct = xbrl_series(symbol, conn, key)
        fallback = _gross_profit_series_from_cost(symbol, conn)
        return {
            cadence: {**fallback.get(cadence, {}), **direct.get(cadence, {})}
            for cadence in ("annual", "quarterly")
        }
    if key == "operating_expenses":
        direct = xbrl_series(symbol, conn, key)
        fallback = _operating_expenses_series_from_gross_profit(symbol, conn)
        return {
            cadence: {**fallback.get(cadence, {}), **direct.get(cadence, {})}
            for cadence in ("annual", "quarterly")
        }
    return xbrl_series(symbol, conn, key)


def _yoy(series: dict[str, dict], months: int) -> dict[str, tuple[float, dict, dict]]:
    """{period_end: (growth, this, prior)} against the period one year earlier."""
    out = {}
    keys = sorted(series)
    for pe in keys:
        d = date.fromisoformat(pe)
        prior = [k for k in keys if 330 <= (d - date.fromisoformat(k)).days <= 400]
        if prior and series[prior[-1]]["value"]:
            p = series[prior[-1]]
            out[pe] = (series[pe]["value"] / p["value"] - 1.0, series[pe], p)
    return out


def d_and_a_series(symbol: str, conn) -> dict[str, dict[str, dict]]:
    """Depreciation and amortization together, per period. The D&A concepts are
    merged per period in priority order (a filer may tag the combined line in
    its 10-Qs and only bare `Depreciation` in the 10-K, or the reverse), and
    where the period's concept is bare `Depreciation` the separately tagged
    amortization of acquired intangibles is added, so the EBITDA the kernel
    prices is the cash one (AVGO: 12.6% of revenue in VMware amortization)."""
    per = [xbrl_series(symbol, conn, "depreciation", concepts=[c]) for c in _CONCEPTS["depreciation"]]
    am = xbrl_series(symbol, conn, "amortization")
    out: dict[str, dict[str, dict]] = {}
    for cadence in ("annual", "quarterly"):
        out[cadence] = {}
        periods = set()
        for sr in per:
            periods |= set(sr[cadence])
        for pe in periods:
            f = next((sr[cadence][pe] for sr in per if pe in sr[cadence]), None)
            if not f:
                continue
            g = dict(f)
            a = am[cadence].get(pe)
            if f["concept"] == "Depreciation" and a:
                g["value"] = float(f["value"]) + float(a["value"])
                g["concept"] = f"{f['concept']}+{a['concept']}"
            out[cadence][pe] = g
    return out


ADDBACK_KEYS = ("d_and_a", "amortization", "sbc", "restructuring")


def reconciliation_ratios(symbol: str, conn, period_end: str | None = None, cache: dict | None = None) -> dict[str, Any]:
    """The reconciliation items as ratios of revenue for one period: each item
    from that quarter when the filer tags it three-monthly, else from the last
    fiscal year ending at or before the period (stock compensation is a
    year-to-date cash-flow line for most filers, so its quarter is rarely
    stated). period_end None = the newest quarter with revenue. The same
    ratios build a stated margin from its GAAP base and bridge it back, so the
    two cancel exactly (register 76)."""
    cache = cache if cache is not None else {}
    def series(key: str) -> dict:
        if key not in cache:
            cache[key] = d_and_a_series(symbol, conn) if key == "d_and_a" else financial_statement_series(symbol, conn, key)
        return cache[key]
    rev = series("revenue")
    out: dict[str, Any] = {k: 0.0 for k in ADDBACK_KEYS}
    out.update({"period_end": None, "source": {}})
    if period_end is None:
        qs = [pe for pe in rev["quarterly"] if rev["quarterly"][pe]["value"]]
        period_end = max(qs) if qs else (max(rev["annual"]) if rev["annual"] else None)
    if not period_end:
        return out
    out["period_end"] = period_end
    fys = sorted(pe for pe in rev["annual"] if pe <= period_end and rev["annual"][pe]["value"])
    fy = fys[-1] if fys else (max(rev["annual"]) if rev["annual"] else None)
    rq = (rev["quarterly"].get(period_end) or {}).get("value")
    for k in ADDBACK_KEYS:
        sq = series(k)["quarterly"].get(period_end)
        if sq and rq:
            out[k] = round(abs(float(sq["value"])) / float(rq), 5)
            out["source"][k] = f"{sq['concept']} for the quarter"
            continue
        sa = series(k)["annual"].get(fy) if fy else None
        ra = (rev["annual"].get(fy) or {}).get("value") if fy else None
        if sa and ra:
            out[k] = round(abs(float(sa["value"])) / float(ra), 5)
            out["source"][k] = f"{sa['concept']} at FY{str(fy)[:4]}"
        else:
            out["source"][k] = "not tagged; zero"
    return out


def _composite_series(symbol: str, conn, keys: tuple, cache: dict) -> dict[str, dict[str, dict]]:
    """Sum of concept groups per period: the first key is required, the rest
    add where the filer reports them (a company with no restructuring line
    has zero restructuring, not a missing margin)."""
    def series(key: str) -> dict:
        if key not in cache:
            cache[key] = d_and_a_series(symbol, conn) if key == "d_and_a" else xbrl_series(symbol, conn, key)
        return cache[key]
    base = series(keys[0])
    out: dict[str, dict[str, dict]] = {}
    for cadence in ("annual", "quarterly"):
        out[cadence] = {}
        for pe, f in base[cadence].items():
            g = dict(f)
            parts = [f"{f['concept']} {f['value']:,.0f}"]
            for k in keys[1:]:
                x = series(k)[cadence].get(pe)
                if x:
                    g["value"] = float(g["value"]) + abs(float(x["value"]))
                    parts.append(f"+ {x['concept']} {abs(float(x['value'])):,.0f}")
            g["concept"] = " ".join(parts) if len(parts) > 1 else f["concept"]
            g["_composite"] = len(parts) > 1
            out[cadence][pe] = g
    return out


def xbrl_observations(symbol: str, conn, driver_ids: set[str]) -> list[dict]:
    """Observations for the standard XBRL-derived drivers present in `driver_ids`."""
    rows: list[dict] = []
    wanted = [d for d in driver_ids if d in XBRL_DERIVED]
    if not wanted:
        return rows
    cache: dict[str, dict] = {}
    def series(key) -> dict:
        if isinstance(key, tuple):
            ck = "+".join(key)
            if ck not in cache:
                cache[ck] = _composite_series(symbol, conn, key, cache)
            return cache[ck]
        if key not in cache:
            cache[key] = d_and_a_series(symbol, conn) if key == "d_and_a" else financial_statement_series(symbol, conn, key)
        return cache[key]
    for did in wanted:
        num_key, den_key = XBRL_DERIVED[did]
        for cadence in ("annual", "quarterly"):
            num = series(num_key)[cadence]
            if den_key is None:                       # a growth rate
                for pe, (g, this, prior) in _yoy(num, 12 if cadence == "annual" else 3).items():
                    rows.append(_obs(symbol, did, pe, g, "pct", "xbrl",
                                     f"{this['concept']}:{this.get('accn') or this.get('form')}",
                                     f"{this['concept']} {this['value']:,.0f} vs {prior['value']:,.0f} a year earlier"
                                     + (" (derived: FY minus Q1..Q3)" if this.get("derived") else ""),
                                     this.get("filed"), cadence))
            elif isinstance(num_key, tuple) and cadence == "quarterly":
                # a stated margin for the quarter: the GAAP base for the quarter plus
                # the add-backs as ratios (the quarter's where tagged, else the last FY's)
                base = series(num_key[0])[cadence]
                den = series(den_key)[cadence]
                for pe, f in base.items():
                    d = den.get(pe)
                    if not (d and d["value"]):
                        continue
                    rr = reconciliation_ratios(symbol, conn, pe, cache)
                    adds = [k for k in num_key[1:] if k in ADDBACK_KEYS]
                    val = f["value"] / d["value"] + sum(float(rr.get(k) or 0.0) for k in adds)
                    parts = "; ".join(f"{k.replace('_', ' ')} {float(rr.get(k) or 0.0):.1%} of revenue ({rr['source'].get(k)})" for k in adds)
                    rows.append(_obs(symbol, did, pe, val, "ratio", "xbrl", f"{f['concept']}/{d['concept']}:{f.get('accn') or f.get('form')}",
                                     f"{f['concept']} {f['value']:,.0f} / {d['concept']} {d['value']:,.0f} + {parts}"
                                     + (" (derived: FY minus Q1..Q3)" if f.get("derived") or d.get("derived") else ""),
                                     f.get("filed"), cadence))
            else:
                den = series(den_key)[cadence]
                for pe, f in num.items():
                    d = den.get(pe)
                    if d and d["value"]:
                        rows.append(_obs(symbol, did, pe, f["value"] / d["value"], "ratio", "xbrl",
                                         f"{f['concept']}/{d['concept']}:{f.get('accn') or f.get('form')}",
                                         f"{f['concept']} {f['value']:,.0f} / {d['concept']} {d['value']:,.0f}"
                                         + (" (derived: FY minus Q1..Q3)" if f.get("derived") or d.get("derived") else ""),
                                         f.get("filed"), cadence))
    return rows


def _stmt_num(row: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        try:
            value = row.get(key)
            if value is None:
                continue
            value = float(value)
            if value == value:
                return value
        except (TypeError, ValueError):
            continue
    return None


def _stmt_period(row: dict[str, Any]) -> str | None:
    value = str(row.get("date") or row.get("period_end") or "").strip()
    return value[:10] if value else None


def _stmt_quote(label: str, row: dict[str, Any], *parts: str) -> str:
    currency = str(row.get("reportedCurrency") or row.get("currency") or "").strip()
    ccy = f" {currency}" if currency else ""
    return f"Financial Modeling Prep income statement{ccy}: {label}; " + "; ".join(parts)


def _fmp_statement_observations_from_rows(
    symbol: str,
    driver_ids: set[str],
    *,
    annual_rows: list[dict[str, Any]] | None = None,
    quarterly_rows: list[dict[str, Any]] | None = None,
) -> list[dict]:
    """Statement-derived observations from FMP income statements.

    This is the deterministic fallback for non-US names, or for any issuer whose
    current 10-Q/20-F facts lag the investor-read freshness window. Ratios and
    growth rates are dimensionless, so they are safe across reported currencies
    as long as each comparison uses the same FMP statement feed.
    """
    wanted = {d for d in driver_ids if d in XBRL_DERIVED}
    if not wanted:
        return []
    rows_by_cadence = {
        "annual": list(annual_rows or []),
        "quarterly": list(quarterly_rows or []),
    }
    out: list[dict] = []
    for cadence, raw_rows in rows_by_cadence.items():
        series: dict[str, dict[str, Any]] = {}
        for row in raw_rows:
            pe = _stmt_period(row)
            revenue = _stmt_num(row, "revenue")
            if not pe or not revenue or revenue <= 0:
                continue
            gross_profit = _stmt_num(row, "grossProfit")
            if gross_profit is None:
                cost = _stmt_num(row, "costOfRevenue", "costAndExpenses")
                gross_profit = revenue - cost if cost is not None else None
            operating_income = _stmt_num(row, "operatingIncome")
            operating_expenses = _stmt_num(row, "operatingExpenses")
            if operating_expenses is None and gross_profit is not None and operating_income is not None:
                operating_expenses = gross_profit - operating_income
            series[pe] = {
                "row": row,
                "revenue": revenue,
                "gross_profit": gross_profit,
                "operating_income": operating_income,
                "operating_expenses": operating_expenses,
                "ebitda": _stmt_num(row, "ebitda"),
                "d_and_a": _stmt_num(row, "depreciationAndAmortization"),
                "filed": str(row.get("filingDate") or row.get("acceptedDate") or "")[:10] or None,
            }
        if not series:
            continue
        if wanted & {"revenue_growth", "total_growth", "sales_growth"}:
            rev_series = {pe: {"value": item["revenue"], "row": item["row"], "filed": item.get("filed")}
                          for pe, item in series.items()}
            for pe, (growth, this, prior) in _yoy(rev_series, 12 if cadence == "annual" else 3).items():
                for did in wanted & {"revenue_growth", "total_growth", "sales_growth"}:
                    out.append(_obs(
                        symbol.upper(),
                        did,
                        pe,
                        growth,
                        "pct",
                        "fmp_statement",
                        f"fmp_income_statement:{pe}",
                        _stmt_quote("revenue growth", this["row"],
                                    f"revenue {this['value']:,.0f} vs {prior['value']:,.0f} a year earlier"),
                        this.get("filed"),
                        cadence,
                    ))
        for pe, item in series.items():
            row = item["row"]
            revenue = item["revenue"]
            ratio_specs = {
                "gross_margin": ("gross profit margin", item.get("gross_profit")),
                "opex_ratio": ("operating expense ratio", item.get("operating_expenses")),
                "operating_margin": ("operating margin", item.get("operating_income")),
                "adjusted_ebitda_margin": ("EBITDA margin", item.get("ebitda")),
                "ebitda_margin": ("EBITDA margin", item.get("ebitda")),
                "d_and_a_ratio": ("depreciation and amortization ratio", item.get("d_and_a")),
            }
            for did, (label, numerator) in ratio_specs.items():
                if did not in wanted or numerator is None:
                    continue
                out.append(_obs(
                    symbol.upper(),
                    did,
                    pe,
                    float(numerator) / float(revenue),
                    "ratio",
                    "fmp_statement",
                    f"fmp_income_statement:{pe}",
                    _stmt_quote(label, row, f"{label.split(' ratio')[0]} {float(numerator):,.0f} / revenue {revenue:,.0f}"),
                    item.get("filed"),
                    cadence,
                ))
    return out


def fmp_statement_observations(symbol: str, driver_ids: set[str], *,
                               annual_rows: list[dict[str, Any]] | None = None,
                               quarterly_rows: list[dict[str, Any]] | None = None) -> tuple[list[dict], dict[str, Any]]:
    """Fetch and convert FMP income statements into driver observations."""
    try:
        from ...integrations import fmp as fmp_client
    except Exception as e:
        return [], {"ok": False, "error": str(e)[:160]}
    stats: dict[str, Any] = {"ok": True, "provider": "Financial Modeling Prep"}
    if annual_rows is None:
        annual_rows = fmp_client.get_income_statements(symbol, period="annual", limit=8) or []
        err = fmp_client.last_error()
        stats["annual"] = {"rows": len(annual_rows), **({"error": err} if err and not annual_rows else {})}
    else:
        stats["annual"] = {"rows": len(annual_rows)}
    if quarterly_rows is None:
        quarterly_rows = fmp_client.get_income_statements(symbol, period="quarter", limit=16) or []
        err = fmp_client.last_error()
        stats["quarterly"] = {"rows": len(quarterly_rows), **({"error": err} if err and not quarterly_rows else {})}
    else:
        stats["quarterly"] = {"rows": len(quarterly_rows)}
    rows = _fmp_statement_observations_from_rows(symbol, driver_ids, annual_rows=annual_rows, quarterly_rows=quarterly_rows)
    stats["observations"] = len(rows)
    if not rows and any((stats.get(k) or {}).get("error") for k in ("annual", "quarterly")):
        stats["ok"] = False
    return rows, stats


def _obs(symbol, driver_id, period_end, value, unit, source, source_ref, quote, dated_at, cadence,
         extraction_model=None) -> dict:
    return {"symbol": symbol, "driver_id": driver_id, "period_end": period_end, "value": float(value),
            "unit": unit, "source": source, "source_ref": source_ref, "quote": quote, "dated_at": dated_at,
            "cadence": cadence, "extraction_model": extraction_model}


# ---------------------------------------------------------------------------
# Segment growth (annual)
# ---------------------------------------------------------------------------
def segment_observations(symbol: str, conn, structure: dict) -> list[dict]:
    layer = M.segment_layer_from_data(symbol, conn)
    growth = M.reported_segment_growth(layer)
    sr = layer.get("segment_revenue_by_fy") or {}
    # Every segment's own revenue growth is kept, driver or not: a decomposed
    # segment (volume x price) needs it for the identity that derives the
    # factor nobody states (register 71).
    ids = {d["id"] for d in M.all_drivers(structure)} | {f"{sg.get('id')}_growth" for sg in structure.get("segments") or [] if sg.get("id")}
    rows = []
    fys = sorted(sr)
    for did, series in growth.items():
        if did not in ids:
            continue
        sid = did[:-len("_growth")]
        for fy, g in series.items():
            i = fys.index(fy)
            prev = sr[fys[i - 1]].get(sid) if i > 0 else None
            rows.append(_obs(symbol, did, fy, g, "pct", "company_segments", f"company_segments:{fy}",
                             f"segment revenue {sr[fy].get(sid):,.0f} vs {prev:,.0f} in the prior fiscal year",
                             fy, "annual"))
    return rows


def _canon_segment_name(value: str) -> str:
    try:
        return M._canon_seg(value)  # noqa: SLF001 - driver repair needs the same segment matching rules.
    except Exception:
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(value or "").lower())).strip()


def _strip_revenue_suffix(label: str) -> str:
    out = str(label or "").strip()
    for suffix in (" revenue growth", " revenue", " growth"):
        if out.lower().endswith(suffix):
            out = out[: -len(suffix)]
            break
    return out.strip()


_MONEY_RE = re.compile(r"\$?\s*\(?\s*([+-]?\d[\d,]*(?:\.\d+)?)\s*\)?\s*(billion|bn|million|m|thousand|k)?", re.I)


def _money_amounts(text_value: str) -> list[float]:
    out: list[float] = []
    for raw, scale in _MONEY_RE.findall(str(text_value or "")):
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        scale_l = str(scale or "").lower()
        if scale_l in {"billion", "bn"}:
            value *= 1e9
        elif scale_l in {"million", "m"}:
            value *= 1e6
        elif scale_l in {"thousand", "k"}:
            value *= 1e3
        out.append(value)
    return out


def _table_money_amounts_after_derived_prefix(quote: str) -> list[float]:
    """Money cells from the source fragment of a deterministic derived quote.

    Deterministic quotes are written as:
      derived: <driver> revenue <current> vs <prior> a year earlier. <source row>

    The first sentence is the parser's own computation.  The source row after
    it is what tells us whether the row was a simple current/prior pair or an
    ambiguous multi-period table row.
    """
    q = str(quote or "")
    if q.lower().startswith("derived:") and ". " in q:
        q = q.split(". ", 1)[1]
    return _money_amounts(q)


def _money_amounts_after_phrase(text_value: str, phrases: list[str]) -> list[float]:
    haystack = str(text_value or "")
    hay_l = haystack.lower()
    best_pos = -1
    for phrase in phrases:
        p = str(phrase or "").strip().lower()
        if len(p) < 3:
            continue
        pos = hay_l.rfind(p)
        if pos > best_pos:
            best_pos = pos
    if best_pos < 0:
        return []
    return _money_amounts(haystack[best_pos:])


def _current_money_amount(text_value: str) -> float | None:
    text_s = str(text_value or "")
    preferred = re.search(
        r"\b(?:to|was|were|of)\s+\$?\s*\(?\s*([+-]?\d[\d,]*(?:\.\d+)?)\s*\)?\s*(billion|bn|million|m|thousand|k)?",
        text_s,
        re.I,
    )
    if preferred:
        values = _money_amounts(" ".join(g for g in preferred.groups() if g))
        return values[0] if values else None
    values = _money_amounts(text_s)
    return values[0] if values else None


def _revenue_table_context(context: str) -> bool:
    rev_pos = max(context.rfind("revenue"), context.rfind("revenues"), context.rfind("net sales"))
    if rev_pos < 0:
        return False
    blockers = (
        context.rfind("operating income"),
        context.rfind("operating results"),
        context.rfind("gross bookings"),
    )
    return rev_pos > max(blockers)


def _segment_margin_alias(label: str, driver_id: str) -> str:
    text_v = str(label or driver_id).strip()
    patterns = (
        "segment operating income margin",
        "operating income margin",
        "operating margin",
        "segment margin",
        "margin",
    )
    low = text_v.lower()
    for pat in patterns:
        if low.endswith(pat):
            text_v = text_v[: -len(pat)].strip()
            break
    return re.sub(r"\s+", " ", text_v.replace("_", " ")).strip()


def _line_matches_alias(line_norm: str, alias: str) -> bool:
    alias_norm = _norm(alias)
    if not alias_norm:
        return False
    if alias_norm in line_norm:
        return True
    words = [w for w in alias_norm.split() if len(w) > 2 and w not in _GENERIC]
    return bool(words) and all(w in line_norm for w in words)


def _segment_growth_driver_aliases(structure: dict, targets: set[str] | None = None) -> dict[str, set[str]]:
    wanted = set(targets or [])
    out: dict[str, set[str]] = {}
    for seg in structure.get("segments") or []:
        sid = str(seg.get("id") or "")
        carrier = f"{sid}_growth" if sid else ""
        seg_label = str(seg.get("label") or sid).strip()
        for d in seg.get("drivers") or []:
            did = str(d.get("id") or "")
            if not did or (wanted and did not in wanted):
                continue
            source = str(d.get("history_source") or "")
            is_segment_growth = (
                source == "company_segments"
                or did == carrier
                or str(d.get("segment") or "") == sid
                or (sid and (seg.get("growth_expr") or "").strip() == did)
            )
            if not is_segment_growth:
                continue
            label = str(d.get("label") or did).strip()
            aliases = {
                _canon_segment_name(seg_label),
                _canon_segment_name(label),
                _canon_segment_name(_strip_revenue_suffix(label)),
                _canon_segment_name(sid.replace("_", " ")),
                _canon_segment_name(did.removesuffix("_growth").replace("_", " ")),
            }
            out[did] = {a for a in aliases if a}
    return out


def quarterly_segment_observations(symbol: str, conn, structure: dict, *,
                                   driver_ids: set[str] | None = None) -> list[dict]:
    """YoY quarterly growth for company-segment revenue carriers.

    FMP's product segmentation endpoint provides quarterly segment revenue
    levels for many large filers (AAPL, MSFT, NVDA...). The older segment layer
    used annual FY rows only, which left product-line drivers stale even when
    the quarterly product table was available. This converts those source
    levels into the same audited `driver_kpi_observations` shape.
    """
    aliases_by_driver = _segment_growth_driver_aliases(structure, driver_ids)
    if not aliases_by_driver:
        return []
    canon_to_driver: dict[str, str] = {}
    for did, aliases in aliases_by_driver.items():
        for alias in aliases:
            canon_to_driver.setdefault(alias, did)
    try:
        rows = conn.execute(text("""
            SELECT segment_name, period_end, revenue, fy, fp, source
            FROM company_segments
            WHERE symbol = :s AND revenue IS NOT NULL
              AND segment_name NOT LIKE 'geo:%'
              AND segment_name NOT LIKE 'info:%'
            ORDER BY period_end
        """), {"s": symbol.upper()}).fetchall()
    except Exception as e:
        conn.rollback()
        log.debug("quarterly_segment_observations(%s): %s", symbol, e)
        return []

    by_driver: dict[str, dict[str, dict[str, Any]]] = {did: {} for did in aliases_by_driver}
    for name, period_end, revenue, fy, fp, source in rows:
        if str(fp or "").upper() == "FY":
            continue
        did = canon_to_driver.get(_canon_segment_name(str(name or "")))
        if not did:
            continue
        pe = str(period_end)[:10] if period_end else ""
        if not pe:
            continue
        by_driver.setdefault(did, {})[pe] = {
            "value": float(revenue),
            "name": str(name or ""),
            "source": str(source or "company_segments"),
            "fy": fy,
            "fp": fp,
        }

    out: list[dict] = []
    for did, series in by_driver.items():
        for pe, (growth, this, prior) in _yoy(series, 3).items():
            out.append(_obs(
                symbol.upper(),
                did,
                pe,
                growth,
                "pct",
                "company_segments",
                f"company_segments:{pe}",
                f"{this.get('name') or did} revenue {this['value']:,.0f} vs {prior['value']:,.0f} a year earlier",
                pe,
                "quarterly",
            ))
    return out


def _refresh_fmp_segment_rows(symbol: str, conn) -> dict[str, Any]:
    """Fetch quarterly + annual segment levels into `company_segments`.

    This is deterministic source acquisition used by the integrity repair path;
    it spends FMP calls, not model credits.
    """
    try:
        from ...integrations import fmp as fmp_client
        from ..segment_engine import _upsert_rows
    except Exception as e:
        return {"ok": False, "error": str(e)[:160]}
    sym = symbol.upper()
    is_sqlite = conn.engine.dialect.name == "sqlite"
    out: dict[str, Any] = {"ok": True, "provider": "Financial Modeling Prep", "periods": {}, "written": 0}
    for period in ("quarterly", "annual"):
        data = fmp_client.get_revenue_segmentation(sym, period=period) or []
        err = fmp_client.last_error()
        wrote = _upsert_rows(conn, sym, data, prefix="", is_sqlite=is_sqlite) if data else 0
        out["periods"][period] = {
            "rows": len(data),
            "written": wrote,
            **({"error": err} if err and not data else {}),
        }
        out["written"] += wrote
    try:
        conn.commit()
    except Exception:
        pass
    if out["written"] <= 0 and any((p.get("error") for p in out["periods"].values())):
        out["ok"] = False
    return out


# ---------------------------------------------------------------------------
# Transcripts (the only model call in this module)
# ---------------------------------------------------------------------------
EXTRACT_SYSTEM = """You read a company document (an earnings-call transcript, an earnings release, or a filing's
management discussion) and report the operating figures the company STATED for a fixed list of
drivers. You are a copyist, not an analyst.

For every figure you report:
- driver_id: one id from the list. If a driver is not stated with a number, do not report it.
- value: the number as management stated it, in the driver's unit. A growth rate of 22% is 0.22.
  A margin of 74.6% is 0.746. A count is the count. A dollar level is the number as printed, in the
  document's own unit (a table in millions stays in millions). Never compute, average or infer.
- period: which period the figure describes -- "quarter" (the quarter just reported),
  "year" (the FULL fiscal year just reported; "from a year ago" is a comparison, not a year period),
  "guidance" (a forward figure) or "other".
- comparison: what a growth rate is measured against -- "year_over_year" (vs the same period a
  year earlier), "sequential" (vs the prior quarter), or "none" for a level such as a margin or count.
- quote: the ONE sentence from the document, copied exactly, that contains this figure.
Report at most 20 figures. If nothing qualifies, return an empty list."""

EXTRACT_SCHEMA = {"observations": [{"driver_id": "id from the list", "value": "number",
                                    "period": "quarter|year|guidance|other",
                                    "comparison": "year_over_year|sequential|none",
                                    "quote": "one verbatim sentence containing the figure"}]}


def _norm(s: str) -> str:
    """Whitespace- and punctuation-insensitive: a sentence read out of a table
    loses its cell separators when the model copies it, and that is not a
    fabrication. Digits, letters, '%', '.' and '$' survive; the rest collapses."""
    t = str(s or "").lower().replace("\xa0", " ")
    # A period survives only inside a number ($16.7, 74.6%): a sentence-final
    # period the model adds where the source has a comma or a closing quote
    # ("...quarter-over-quarter," said Hock Tan) must not fail the check.
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    # A dollar sign is a cell of its own in a release table ("Gross Bookings: |
    # Delivery | $ | 21,734"); the copyist's row drops it. It is not evidence
    # either way, so it does not survive (register 71, 2026-09-13).
    t = re.sub(r"[^a-z0-9%.]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


_NUM_RE = re.compile(r"^\s*(?:up|down|increase(?:d)? of|decrease(?:d)? of|approximately|about|~)?\s*([+-]?\$?[\d,]*\.?\d+)\s*(%|percent|bn|billion|m|million|k|thousand|x)?\s*$", re.I)


def coerce_number(value: Any, unit: str) -> float | None:
    """A number the model returned as text: '22%' -> 0.22 (pct/ratio),
    '$15.2 billion' -> 15.2e9, '1,234' -> 1234. None when it is not a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = _NUM_RE.match(str(value or ""))
    if not m:
        return None
    try:
        n = float(m.group(1).replace("$", "").replace(",", ""))
    except ValueError:
        return None
    suf = (m.group(2) or "").lower()
    if suf in ("%", "percent"):
        return n / 100.0
    if suf in ("bn", "billion"):
        return n * 1e9
    if suf in ("m", "million"):
        return n * 1e6
    if suf in ("k", "thousand"):
        return n * 1e3
    if unit in ("pct", "ratio") and abs(n) > 5:
        return n / 100.0          # '22' for a rate means 22%
    return n


def _number_tokens(value: float, unit: str) -> list[str]:
    """Strings that would appear in a sentence stating `value`: 0.22 pct ->
    '22%', '22 percent', '22.0'; 0.746 -> '74.6'; 1200000 -> '1.2 million' ..."""
    toks: list[str] = []
    if unit in ("pct", "ratio"):
        p = abs(value) * 100.0
        for fmt in (f"{p:.0f}", f"{p:.1f}", f"{p:.2f}"):
            toks += [fmt + "%", fmt + " percent", fmt + " %", fmt + " percentage points"]
            if "." in fmt and not fmt.endswith(".0") and not fmt.endswith(".00"):
                toks.append(fmt)
        # No bare integer: "9" inside "$9.3 billion" once admitted a 9 % margin
        # the copyist had computed from an operating-income sentence.
    else:
        v = abs(value)
        for scale, word in ((1e9, "billion"), (1e6, "million"), (1e3, "thousand"), (1.0, "")):
            if v >= scale:
                n = v / scale
                for fmt in (f"{n:.0f}", f"{n:.1f}", f"{n:.2f}"):
                    toks.append(fmt + (" " + word if word else ""))
                    toks.append(fmt)
                break
        toks.append(f"{v:,.0f}")
    return [t.lower() for t in toks]


# What a sentence must mention to be about a driver of that KIND. The verbatim
# guard proves the number exists; this proves it measures the right quantity.
# "Google Cloud revenues increased 34%" is a true sentence with a real number
# and says nothing about revenue per customer.
KIND_TOKENS = {
    "volume": ("unit", "units", "shipment", "shipments", "subscriber", "subscribers", "customer", "customers", "seat", "seats",
               "user", "users", "dap", "dau", "mau", "member", "members", "volume", "volumes", "gmv", "deliveries", "wafer",
               "wafers", "installed base", "capacity", "orders", "backlog", "production", "footprint", "stores", "accounts",
               "members", "impressions", "engagement", "traffic", "paid"),
    "price": ("price", "prices", "pricing", "asp", "arpu", "arpa", "per user", "per seat", "per customer", "per unit",
              "per member", "per subscriber", "per impression", "rate", "rates", "yield", "take rate", "monetization",
              "realized", "realised", "mix"),
    "mix": ("mix", "share", "penetration", "attach", "proportion", "percent of", "% of", "unit"),
}
_GENERIC = {"growth", "revenue", "revenues", "change", "rate", "ratio", "margin", "the", "and", "of", "in", "per",
            "total", "net", "annual", "quarterly", "year", "operating", "gross"}


def _states_the_quantity(driver: dict, quote_norm: str) -> bool:
    kind = str(driver.get("kind") or "").lower()
    if "m365" in quote_norm:
        quote_norm = f"{quote_norm} microsoft 365"
    # The company's own name for the metric proves the quantity: "Mobility Gross
    # Bookings grew 18%" is a volume sentence for a gross-bookings driver even
    # though it names no units (register 69, 2026-09-13).
    stated = str(driver.get("stated_as") or "").lower()
    if stated:
        phrase = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%$.]+", " ", stated)).strip()
        toks = [w for w in phrase.split() if len(w) > 2 and w not in _GENERIC]
        # the name as a phrase ("mobility revenue margin"), or, when two or more of
        # its words are distinctive, those words in any order ("Gross Bookings: Mobility")
        if phrase and phrase in quote_norm:
            return True
        if len(toks) >= 2 and all(w in quote_norm for w in toks):
            return True
        if len(toks) == 1 and toks[0] in quote_norm:
            return True
        if toks:
            return False
    if kind == "level" and driver.get("_twin_of"):
        # a segment's dollar level: the row or sentence must name the segment (register 75)
        seg = str(driver.get("label") or "").replace(" revenue, the dollar level", "")
        seg_norm = _norm(seg)
        toks = [w for w in seg_norm.split() if len(w) > 2 and w not in _GENERIC]
        return bool(seg_norm) and (seg_norm in quote_norm or (bool(toks) and all(w in quote_norm for w in toks)))
    if kind in KIND_TOKENS:
        return any(t in quote_norm for t in KIND_TOKENS[kind])
    # growth / rate / cost drivers: a content word from the label must appear
    words = [w for w in re.split(r"[^a-z0-9]+", str(driver.get("label") or driver.get("id") or "").lower())
             if len(w) > 2 and w not in _GENERIC]
    if not words:
        return True
    if len(words) == 1:
        return words[0] in quote_norm
    return all(w in quote_norm for w in words)


_NEGATIVE_GROWTH = re.compile(r"\b(decreased|declined|down|fell|dropped|lower)\b", re.I)


def _normalize_directional_growth_value(driver: dict, value: float, quote: str) -> float:
    unit = driver.get("unit") or "pct"
    kind = str(driver.get("kind") or "growth").lower()
    if unit != "pct" or kind != "growth":
        return value
    if value > 0 and _NEGATIVE_GROWTH.search(quote):
        return -abs(value)
    return value


_SEQUENTIAL = re.compile(r"\b(sequential(ly)?|quarter[- ]over[- ]quarter|q/q|qoq|from the (prior|previous|preceding) quarter|"
                         r"(compared|versus|vs\.?) (to |with )?(the )?(prior|previous|preceding) quarter)\b", re.I)
_YOY = re.compile(r"\b(year[- ]over[- ]year|y/y|yoy|from a year ago|year[- ]ago|prior[- ]year|last year|same (period|quarter)|"
                  r"(compared|versus|vs\.?) (to |with )?(the )?(same|prior[- ]year|year[- ]ago|first|second|third|fourth) (quarter|period)|"
                  r"(first|second|third|fourth) quarter (of )?(fiscal )?20\d\d|full[- ]year|fiscal (year|20\d\d)|annual)\b", re.I)


def validate_extraction(item: dict, transcript: str, drivers: dict[str, dict]) -> tuple[bool, str]:
    """Admission for one reported figure. Returns (ok, reason)."""
    did = str(item.get("driver_id") or "")
    if did not in drivers:
        return False, f"driver {did!r} not in the vocabulary"
    value = coerce_number(item.get("value"), drivers[did].get("unit") or "pct")
    if value is None:
        return False, "value is not a number"
    quote = str(item.get("quote") or "").strip()
    if len(quote) < 12:
        return False, "no quote"
    if _norm(quote) not in _norm(transcript):
        return False, "quote is not verbatim in the transcript"
    unit = drivers[did].get("unit") or "pct"
    value = _normalize_directional_growth_value(drivers[did], value, quote)
    item["value"] = value
    q = _norm(quote)
    if not any(re.search(r"(?<![\d.])" + re.escape(_norm(t) or t) + r"(?![\d])", q) for t in _number_tokens(value, unit)):
        return False, "the quoted sentence does not contain the reported number"
    # (a2) a sentence that states the figure twice, reported and constant currency,
    # gives the reported one: the first percentage. "+16% YoY or +17% YoY constant
    # currency" is 16%, not 17% (register 71).
    if unit == "pct" and "constant currency" in q:
        pcts = re.findall(r"([+-]?\d+(?:\.\d+)?)\s*%", quote)
        if len(pcts) >= 2:
            try:
                first = float(pcts[0]) / 100.0
            except ValueError:
                first = None
            if first is not None and abs(abs(value) - abs(first)) > 0.0005:
                return False, "the constant-currency figure, not the reported one"
    if unit == "pct" and "constant currency" not in q:
        pcts = re.findall(r"([+-]?\d+(?:\.\d+)?)\s*%", quote)
        period = str(item.get("period") or "quarter").lower()
        if len(pcts) >= 2 and period in {"quarter", "year"}:
            try:
                stated_period_rate = float(pcts[0 if period == "quarter" else -1]) / 100.0
            except ValueError:
                stated_period_rate = None
            if stated_period_rate is not None and abs(abs(value) - abs(stated_period_rate)) > 0.0005:
                if str(item.get("comparison") or "").lower() == "sequential" or _SEQUENTIAL.search(quote):
                    return False, "the quoted row contains multiple periods including a sequential rate; not the stated year-over-year period rate"
                return False, "the quoted row contains multiple periods; not the stated period's rate"
    # (b) a forward figure is not a print, whatever period the copyist labelled it
    if re.search(r"\b(expect|expects|expected|guidance|outlook|anticipate|anticipates|forecast|will be)\b", quote, re.I):
        return False, "guidance, not a reported figure"
    # (c) a company-wide driver may not take a sentence about one segment
    if not drivers[did].get("segment"):
        labels = [l for l in (drivers[did].get("_segment_labels") or []) if l]
        head = q[:60]
        if any(_norm(l) and _norm(l) in head for l in labels):
            return False, "the sentence names a segment; this driver is company-wide"
    if unit in ("pct", "ratio") and abs(value) > 5:
        return False, "a rate above 500% is not a fraction"
    # (d) a growth driver is a year-over-year rate: "up 5% from the prior quarter" is not it
    if unit == "pct" and (drivers[did].get("kind") or "growth") != "rate":
        comparison = str(item.get("comparison") or "").lower()
        if comparison == "sequential" or (_SEQUENTIAL.search(quote) and not _YOY.search(quote)):
            return False, "a sequential (quarter-over-quarter) figure, not the year-over-year rate"
    if not _states_the_quantity(drivers[did], q):
        kind = drivers[did].get("kind") or "this"
        return False, f"the sentence does not state a {kind} quantity for this driver"
    return True, "ok"


def deterministic_release_observations(symbol: str, drivers: dict[str, dict], transcript: str, *,
                                       period_end: str, doc: dict, source: str,
                                       model: str | None = None) -> list[dict]:
    """No-model pass for the common release bullet:
    "<metric> revenue ... up/down N% from a year ago".

    This catches renamed platform lines such as NVIDIA's "Edge Computing
    revenue" when the sentence is explicit and the model extractor is too
    conservative about the table around it.
    """
    rows: list[dict] = []
    try:
        doc_date = date.fromisoformat(str(doc.get("date") or "")[:10])
    except Exception:
        doc_date = None
    lines = [ln.strip(" •\t|") for ln in str(transcript or "").splitlines()]

    # Segment operating-margin lines often state sales and operating income in
    # neighboring bullets, not the computed margin. The arithmetic is mechanical
    # and keeps the source quote visible, so the read should not depend on an LLM
    # happening to compute the ratio.
    for did, d in drivers.items():
        if (d.get("unit") or "") != "ratio":
            continue
        blob = f"{did} {d.get('label') or ''}".lower()
        if "operating income margin" not in blob and "operating margin" not in blob:
            continue
        alias = _segment_margin_alias(str(d.get("label") or ""), did)
        if len(alias) < 2:
            continue
        sales_line = None
        income_line = None
        sales_value = None
        income_value = None
        for line in lines:
            if not line:
                continue
            q = _norm(line)
            if not _line_matches_alias(q, alias):
                continue
            if sales_value is None and re.search(r"\b(segment sales|net sales|revenue|revenues)\b", line, re.I):
                sales_value = _current_money_amount(line)
                sales_line = line
            if income_value is None and re.search(r"\b(segment operating income|operating income|income from operations)\b", line, re.I):
                income_value = _current_money_amount(line)
                income_line = line
            if sales_value is not None and income_value is not None:
                break
        if sales_value and income_value is not None:
            quote = (
                f"derived: {alias} operating income {income_value:,.0f} / "
                f"{alias} sales {sales_value:,.0f}. {sales_line} | {income_line}"
            )
            rows.append(_obs(symbol, did, period_end, income_value / sales_value, "ratio", source, str(doc.get("ref")),
                             quote[:600], doc_date.isoformat() if doc_date else None, "quarterly",
                             model or "deterministic_release"))

    for did, d in drivers.items():
        if d.get("_twin_of"):
            continue
        if (d.get("unit") or "pct") != "pct" or str(d.get("kind") or "growth").lower() != "growth":
            continue
        phrases = [
            str(d.get("stated_as") or "").strip(),
            str(d.get("label") or "").replace(" growth", "").strip(),
            str(d.get("label") or "").replace(" net sales growth", "").replace(" growth", "").strip(),
            str(d.get("_segment_label") or "").strip(),
        ]
        phrases = [p for p in phrases if len(p) >= 4]
        for idx, line in enumerate(lines):
            if not line or re.search(r"\b(expect|expected|outlook|guidance|forecast|will be)\b", line, re.I):
                continue
            candidate = line
            if idx + 1 < len(lines) and not re.search(r"%|from a year ago", candidate, re.I):
                candidate = f"{candidate} {lines[idx + 1]}"
            q = _norm(candidate)
            if not any(_norm(p) and _norm(p) in q for p in phrases):
                continue
            context = "\n".join(lines[max(0, idx - 10):idx + 1]).lower()
            in_revenue_table = _revenue_table_context(context)
            if in_revenue_table and "%" in candidate:
                pcts = re.findall(r"([+-]?\d+(?:\.\d+)?)\s*(?:\|\s*)?%", candidate)
                if pcts:
                    rows.append(_obs(symbol, did, period_end, float(pcts[0]) / 100.0, "pct", source, str(doc.get("ref")),
                                     candidate[:600], doc_date.isoformat() if doc_date else None, "quarterly",
                                     model or "deterministic_release"))
                    break
            if in_revenue_table and "|" in candidate:
                values = [v for v in _money_amounts(candidate) if not (1900 <= v <= 2100)]
                if len(values) > 2 and 1 <= values[0] <= 31:
                    values = values[1:]
                # If a revenue table gives both quarter and year-to-date columns
                # without an explicit growth percentage, the parser cannot infer
                # which pair is the current-period pair from the row alone.
                if len(values) > 2:
                    local_values = [
                        v for v in _money_amounts_after_phrase(candidate, phrases)
                        if not (1900 <= v <= 2100)
                    ]
                    if len(local_values) == 2:
                        values = local_values
                    else:
                        continue
                if len(values) >= 2 and values[0] > 0 and values[1] > 0:
                    prior, current = values[0], values[1]
                    rows.append(_obs(symbol, did, period_end, current / prior - 1.0, "pct", source, str(doc.get("ref")),
                                     f"derived: {phrases[0] if phrases else did} revenue {current:,.0f} vs {prior:,.0f} a year earlier. {candidate[:500]}",
                                     doc_date.isoformat() if doc_date else None, "quarterly",
                                     model or "deterministic_release"))
                    break
            m = re.search(
                r"\b(up|increase(?:d)?|grew|growth of|down|decrease(?:d)?|decline(?:d)?)\b"
                r"[^%\n]{0,120}?([+-]?\d+(?:\.\d+)?)\s*%\s+from a year ago",
                candidate,
                re.I,
            )
            if not m:
                continue
            val = float(m.group(2)) / 100.0
            if m.group(1).lower().startswith(("down", "decreas", "declin")):
                val = -abs(val)
            rows.append(_obs(symbol, did, period_end, val, "pct", source, str(doc.get("ref")),
                             candidate[:600], doc_date.isoformat() if doc_date else None, "quarterly",
                             model or "deterministic_release"))
            break
    return rows


def _fiscal_period_before(symbol: str, conn, call_date: date) -> str | None:
    """The last fiscal period (quarter or year) that ended before the call,
    within PERIOD_SLACK_DAYS: the period the call reports on. When the facts
    table is behind (a release precedes its 10-Q by weeks; the loader may be
    a quarter or two behind), the period is extrapolated on the company's own
    calendar: month-end quarters stay month-ends, 52/53-week quarters step
    91 days."""
    try:
        # Duration concepts only: the cover page's shares-outstanding fact is an
        # INSTANT dated the filing's cover date and once mapped a 10-Q to
        # "2026-04-17" -- a date that is nobody's quarter.
        rows = conn.execute(text("""
            SELECT DISTINCT period_end FROM company_facts
            WHERE symbol = :s AND fp IN ('Q1', 'Q2', 'Q3', 'FY') AND period_end < :d
              AND concept IN ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', 'SalesRevenueNet',
                              'OperatingIncomeLoss', 'NetIncomeLoss', 'GrossProfit', 'CostOfRevenue')
            ORDER BY period_end DESC LIMIT 3"""), {"s": symbol, "d": call_date.isoformat()}).fetchall()
    except Exception:
        conn.rollback()
        return None
    for r in rows:
        pe = date.fromisoformat(str(r[0])[:10])
        if (call_date - pe).days <= PERIOD_SLACK_DAYS:
            return pe.isoformat()
    if not rows:
        return None
    nxt = date.fromisoformat(str(rows[0][0])[:10])
    for _ in range(2):                      # two quarters of extrapolation; beyond that is a guess
        nxt = _next_quarter_end(nxt)
        gap = (call_date - nxt).days
        if 0 < gap <= PERIOD_SLACK_DAYS:
            return nxt.isoformat()
        if gap <= 0:
            break
    return None


def _next_quarter_end(pe: date) -> date:
    """One quarter on from a period end, on the company's calendar."""
    import calendar
    if pe.day == calendar.monthrange(pe.year, pe.month)[1]:
        m = pe.month + 3
        y = pe.year + (m - 1) // 12
        m = (m - 1) % 12 + 1
        return date(y, m, calendar.monthrange(y, m)[1])
    return pe + timedelta(days=91)


def _transcript_quarters(symbol: str, conn, n: int) -> list[tuple[int, int]]:
    """(year, quarter) for the calls we already have signals for -- the ones
    the pipeline decided mattered -- newest first."""
    try:
        rows = conn.execute(text("""
            SELECT DISTINCT quarter_label FROM earnings_transcript_signals
            WHERE symbol = :s ORDER BY quarter_label DESC LIMIT :n"""), {"s": symbol, "n": n}).fetchall()
    except Exception:
        conn.rollback()
        return []
    out = []
    for (ql,) in rows:
        m = re.match(r"^(\d{4})Q([1-4])$", str(ql or ""))
        if m:
            out.append((int(m.group(1)), int(m.group(2))))
    return out


def extract_from_documents(symbol: str, conn, structure: dict, docs: list[dict], *, source: str,
                           model: str | None = None, call=None) -> tuple[list[dict], dict]:
    """The extractor over any documents: [{content, date, ref, label}]. One
    model call per document; every reported figure passes `validate_extraction`
    or is counted with its reason. `call(system, user, schema, model)` is
    injectable for tests."""
    seg_label_by_id = {s.get("id"): (s.get("label") or s.get("id")) for s in structure.get("segments") or []}
    seg_labels = list(seg_label_by_id.values()) + ["services", "products"]
    # The vocabulary: the model-read drivers, plus each segment's own revenue
    # growth carrier. A release states segment revenue every quarter while the
    # segment table (FMP) is annual; without this the largest line's trend
    # started two quarters behind the filings on file (UBER, register 71).
    drivers = {d["id"]: dict(d, _segment_labels=seg_labels, _segment_label=seg_label_by_id.get(d.get("segment"))) for d in M.all_drivers(structure)
               if d.get("history_source") in ("transcript", "press_release", "filing", "none", None)
               or (d.get("history_source") == "company_segments" and d.get("segment") and d["id"] == f"{d['segment']}_growth")}
    for seg in structure.get("segments") or []:
        cid = f"{seg.get('id')}_growth"
        has_own_growth_driver = any(
            d.get("segment") == seg.get("id")
            and (d.get("unit") or "pct") == "pct"
            and str(d.get("kind") or "growth").lower() == "growth"
            and (seg.get("growth_expr") or "") == d.get("id")
            for d in (seg.get("drivers") or [])
        )
        if has_own_growth_driver:
            continue
        if seg.get("id") and cid not in drivers:                  # a decomposed segment's own revenue growth, for the identity
            drivers[cid] = {"id": cid, "label": f"{seg.get('label') or seg['id']} revenue growth", "unit": "pct", "kind": "growth",
                            "history_source": "company_segments", "segment": seg["id"], "_segment_labels": seg_labels,
                            "_segment_label": seg.get("label") or seg["id"]}
    # Register 75: a release that states segment revenue as a dollar LEVEL in a
    # table (AAPL, AMZN, AVGO, GOOGL, NVDA) states no growth for the copyist to
    # quote. Each carrier gets a level twin in the vocabulary; two admitted
    # levels a year apart give the growth, with both sentences as provenance.
    for cid, d in list(drivers.items()):
        if d.get("kind") == "growth" and d.get("segment") and cid == f"{d['segment']}_growth":
            seg_label = str(d.get("label") or cid).replace(" revenue growth", "").replace(" growth", "")
            drivers[cid + "__level"] = {"id": cid + "__level", "label": f"{seg_label} revenue, the dollar level", "unit": "usd", "kind": "level",
                                        "history_source": "press_release", "segment": d["segment"], "_segment_labels": seg_labels, "_twin_of": cid}
    stats = {"calls": 0, "reported": 0, "admitted": 0, "rejected": {}, "documents": [], "errors": []}
    if not drivers or not docs:
        return [], stats
    if call is None:
        from ...integrations.openai_llm import complete_json

        def call(system: str, user: str, schema: dict[str, Any], model: str) -> dict[str, Any]:
            return complete_json("driver_kpi_extraction", system, user, schema, model=model)
    mdl = model or EXTRACT_MODEL
    listing = "\n".join(f"- {d['id']}: {d.get('label') or d['id']} (unit {d.get('unit') or 'pct'}, {d.get('kind') or ''})"
                        for d in drivers.values())
    rows: list[dict] = []
    levels: dict[str, dict[str, dict[str, dict]]] = {}
    deterministic_seen: set[tuple[str, str, str]] = set()
    for doc in docs:
        txt = str(doc.get("content") or "")
        if len(txt) < 500:
            continue
        try:
            doc_date = date.fromisoformat(str(doc.get("date") or "")[:10])
        except Exception:
            doc_date = None
        period_end = _fiscal_period_before(symbol, conn, doc_date) if doc_date else None
        if not period_end:
            stats["rejected"]["no fiscal period for the document date"] = stats["rejected"].get("no fiscal period for the document date", 0) + 1
            continue
        stats["documents"].append(doc.get("ref"))
        deterministic = deterministic_release_observations(symbol, drivers, txt, period_end=period_end,
                                                           doc=doc, source=source, model=mdl)
        deterministic_keys = {(r["driver_id"], r["period_end"], r["cadence"]) for r in deterministic}
        deterministic_seen.update(deterministic_keys)
        if deterministic:
            rows.extend(deterministic)
            stats["admitted"] += len(deterministic)
            stats["deterministic_admitted"] = stats.get("deterministic_admitted", 0) + len(deterministic)
        try:
            out = call(EXTRACT_SYSTEM, f"DRIVERS:\n{listing}\n\nDOCUMENT ({symbol}, {doc.get('label') or source}):\n"
                       + txt[:TRANSCRIPT_MAX_CHARS], EXTRACT_SCHEMA, mdl) or {}
            stats["calls"] += 1
        except Exception as e:
            stats.setdefault("errors", []).append({
                "source": source,
                "ref": str(doc.get("ref") or "")[:120],
                "provider": "Anthropic" if "anthropic" in str(e).lower() or "claude" in mdl.lower() else "LLM",
                "model": mdl,
                "message": str(e)[:500],
            })
            log.warning("extraction %s %s: %s", symbol, doc.get("ref"), e)
            continue
        if not isinstance(out, dict):
            stats["rejected"]["malformed model output"] = stats["rejected"].get("malformed model output", 0) + 1
            continue
        items = out.get("observations") or []
        if not isinstance(items, list):
            items = []
        for item in items[:20]:
            stats["reported"] += 1
            if not isinstance(item, dict):
                stats["rejected"]["malformed item"] = stats["rejected"].get("malformed item", 0) + 1
                continue
            ok, why = validate_extraction(item, txt, drivers)
            if not ok:
                stats["rejected"][why] = stats["rejected"].get(why, 0) + 1
                continue
            period = str(item.get("period") or "quarter")
            if period == "guidance":
                stats["rejected"]["guidance, not a reported figure"] = stats["rejected"].get("guidance, not a reported figure", 0) + 1
                continue
            did = item["driver_id"]
            cadence = "annual" if period == "year" else "quarterly"
            if (did, period_end, cadence) in deterministic_keys:
                stats["rejected"]["already captured deterministically"] = stats["rejected"].get("already captured deterministically", 0) + 1
                continue
            twin = drivers[did].get("_twin_of")
            if twin:
                levels.setdefault(twin, {}).setdefault(cadence, {})[period_end] = {
                    "value": float(item["value"]), "ref": str(doc.get("ref")), "quote": str(item["quote"]).strip()[:280],
                    "dated_at": doc_date.isoformat() if doc_date else None}
                stats["levels"] = stats.get("levels", 0) + 1
                continue
            if _is_change_of_a_level(drivers[did]) and str(item.get("comparison") or "").lower() == "none":
                # A stated LEVEL (a take rate of 31.2%) for a driver that is the CHANGE in
                # that level: keep the level, derive the year-on-year change below.
                levels.setdefault(did, {}).setdefault(cadence, {})[period_end] = {
                    "value": float(item["value"]), "ref": str(doc.get("ref")), "quote": str(item["quote"]).strip()[:280],
                    "dated_at": doc_date.isoformat() if doc_date else None}
                stats["levels"] = stats.get("levels", 0) + 1
                continue
            rows.append(_obs(symbol, did, period_end, float(item["value"]), drivers[did].get("unit") or "pct",
                             source, str(doc.get("ref")), str(item["quote"]).strip()[:600],
                             doc_date.isoformat() if doc_date else None, cadence, mdl))
            stats["admitted"] += 1
    # Register 69: a marketplace's take rate is stated as a level each quarter;
    # the driver is its proportional change against a year earlier, with both
    # sentences as the print's provenance.
    for did, by_cadence in levels.items():
        for cadence, series in by_cadence.items():
            for pe, (g, this, prior) in _yoy(series, 12 if cadence == "annual" else 3).items():
                if (did, pe, cadence) in deterministic_seen:
                    stats["rejected"]["already captured deterministically"] = stats["rejected"].get("already captured deterministically", 0) + 1
                    continue
                # two levels quoted in different units (a table in millions, a sentence in billions) are not a growth
                ratio = this["value"] / prior["value"] if prior["value"] else None
                if ratio is None or ratio > 4.0 or ratio < 0.1:
                    stats["rejected"]["the two levels are not in the same unit"] = stats["rejected"].get("the two levels are not in the same unit", 0) + 1
                    continue
                rows.append(_obs(symbol, did, pe, g, "pct", source, this["ref"],
                                 f"{this['quote']} | a year earlier: {prior['quote']}"[:600], this["dated_at"], cadence, mdl))
                stats["admitted"] += 1
                stats["derived_changes"] = stats.get("derived_changes", 0) + 1
    return rows, stats


def _is_change_of_a_level(driver: dict) -> bool:
    """A pct driver named as the change in a stated ratio (a take rate, a margin)."""
    did = str(driver.get("id") or "")
    return (driver.get("unit") or "pct") == "pct" and str(driver.get("kind") or "").lower() in ("price", "rate") \
        and (did.endswith("_change") or did.endswith("_delta"))


def transcript_observations(symbol: str, conn, structure: dict, *, quarters: int = TRANSCRIPT_QUARTERS,
                            model: str | None = None, fetch=None, call=None) -> tuple[list[dict], dict]:
    """Transcripts via the provider (`fetch(symbol, year, quarter)`), for the
    calls the pipeline already has signals for. FMP Ultimate is the default
    provider; API Ninjas is only an optional fallback."""
    provider_last_error = None
    if fetch is None:
        from ...providers import transcripts as _transcripts
        fetch = _transcripts.get_earnings_transcript  # type: ignore
        provider_last_error = _transcripts.last_error
    docs = []
    fetch_errors: list[dict[str, Any]] = []
    for year, q in _transcript_quarters(symbol, conn, quarters):
        try:
            t = fetch(symbol, year, q) or {}
        except Exception as e:
            log.warning("transcript fetch %s %sQ%s: %s", symbol, year, q, e)
            fetch_errors.append({"provider": "transcript_provider", "source": "transcript", "period": f"{year}Q{q}", "message": str(e)[:500]})
            t = {}
        if not t and provider_last_error is not None:
            err = provider_last_error()
            if err:
                fetch_errors.append({**err, "source": "transcript", "period": f"{year}Q{q}"})
        if len(str(t.get("transcript") or "")) >= 500:
            provider = str(t.get("provider") or "transcript").lower().replace("financial modeling prep", "fmp").replace(" ", "_")
            source_ref = str(t.get("source_ref") or f"{provider}:{year}Q{q}")
            docs.append({"content": t.get("transcript"), "date": t.get("date"), "ref": source_ref,
                         "label": f"earnings call transcript, fiscal {year} Q{q}"})
    rows, stats = extract_from_documents(symbol, conn, structure, docs, source="transcript", model=model, call=call)
    if fetch_errors:
        stats.setdefault("errors", []).extend(fetch_errors[:12])
    return rows, stats


def press_release_observations(symbol: str, conn, structure: dict, *, model: str | None = None, call=None,
                               region: str = "us") -> tuple[list[dict], dict]:
    """Earnings releases (8-K exhibit 99.1) from the raw-document cache."""
    from .press_releases import cached_docs
    docs = [{"content": d["content"], "date": d.get("published_at"), "ref": d["source_ref"],
             "label": f"earnings press release filed {d.get('published_at')}"}
            for d in cached_docs(conn, symbol, region=region)]
    return extract_from_documents(symbol, conn, structure, docs, source="press_release", model=model, call=call)


def _latest_periods(conn, symbol: str, region: str, driver_ids: set[str]) -> dict[str, str | None]:
    if not driver_ids:
        return {}
    params = {f"d{i}": d for i, d in enumerate(sorted(driver_ids))}
    in_clause = ", ".join(f":d{i}" for i in range(len(params)))
    rows = conn.execute(text(f"""
        SELECT driver_id, MAX(period_end) FROM driver_kpi_observations
        WHERE symbol = :s AND region = :r AND driver_id IN ({in_clause})
        GROUP BY driver_id
    """), {"s": symbol.upper(), "r": region, **params}).fetchall()
    out = {d: None for d in driver_ids}
    for did, pe in rows:
        out[str(did)] = str(pe)[:10] if pe else None
    return out


def _reported_quarter_periods(conn, symbol: str, newest: str | None = None) -> list[str]:
    rows = conn.execute(text("""
        SELECT DISTINCT period_end FROM company_facts
        WHERE symbol = :s AND fp IN ('Q1', 'Q2', 'Q3', 'FY')
          AND concept IN ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax',
                          'RevenueFromContractWithCustomerIncludingAssessedTax', 'SalesRevenueNet', 'Revenue')
        ORDER BY period_end
    """), {"s": symbol.upper()}).fetchall()
    periods = [str(r[0])[:10] for r in rows if r[0]]
    if newest:
        periods = [p for p in periods if p <= str(newest)[:10]]
    return periods


def _prior_year_period(period: str, periods: list[str]) -> str | None:
    try:
        d = date.fromisoformat(str(period)[:10])
    except Exception:
        return None
    prior = [p for p in periods if 330 <= (d - date.fromisoformat(p)).days <= 400]
    return prior[-1] if prior else None


def _target_periods_for_driver_docs(conn, symbol: str, region: str, driver_ids: set[str],
                                    newest: str | None) -> set[str]:
    periods = _reported_quarter_periods(conn, symbol, newest)
    latest = _latest_periods(conn, symbol, region, driver_ids)
    targets: set[str] = set()
    for pe in latest.values():
        if not pe:
            targets.update(periods[-4:])
            continue
        for p in periods:
            if p > pe:
                targets.add(p)
                prior = _prior_year_period(p, periods)
                if prior:
                    targets.add(prior)
    return targets


def _docs_for_periods(symbol: str, conn, docs: list[dict], target_periods: set[str] | None) -> list[dict]:
    if not target_periods:
        return docs
    out = []
    for doc in docs:
        try:
            doc_date = date.fromisoformat(str(doc.get("date") or doc.get("published_at") or "")[:10])
        except Exception:
            continue
        pe = _fiscal_period_before(symbol, conn, doc_date)
        if pe in target_periods:
            out.append(doc)
    return out


def _target_structure(structure: dict, driver_ids: set[str]) -> dict:
    """Keep only the vocabulary needed for a scoped document extraction."""
    st = copy.deepcopy(structure or {})
    selected_segments = []
    for seg in st.get("segments") or []:
        sid = str(seg.get("id") or "")
        carrier = f"{sid}_growth" if sid else ""
        keep = carrier in driver_ids or any((d.get("id") in driver_ids) for d in (seg.get("drivers") or []))
        if not keep:
            continue
        seg = copy.deepcopy(seg)
        kept = [d for d in (seg.get("drivers") or []) if d.get("id") in driver_ids]
        if carrier in driver_ids and not any(d.get("id") == carrier for d in kept):
            kept.append({"id": carrier, "label": f"{seg.get('label') or sid} revenue growth", "unit": "pct",
                         "kind": "growth", "history_source": "company_segments", "segment": sid})
        for d in kept:
            if d.get("id") == carrier and not d.get("segment"):
                d["segment"] = sid
        seg["drivers"] = kept
        selected_segments.append(seg)
    st["segments"] = selected_segments
    st["margin_drivers"] = [d for d in (st.get("margin_drivers") or []) if d.get("id") in driver_ids]
    return st


def _driver_ids_in_structure(structure: dict | None) -> set[str]:
    if not structure:
        return set()
    return {str(d.get("id")) for d in M.all_drivers(structure) if d.get("id")}


def _document_structure(conn, symbol: str, region: str, serving_structure: dict,
                        targets: set[str] | None = None) -> dict:
    """Structure used as the document-extraction vocabulary.

    The model-authored structure is richer for decompositions, but an active
    integrity repair may introduce a current reporting-line driver before the
    next Claude authoring pass. In that case, the serving structure is the
    source of truth for the targeted driver vocabulary.
    """
    authored = authored_structure(conn, symbol, region)
    if not authored:
        return serving_structure
    if targets and not set(targets).issubset(_driver_ids_in_structure(authored)):
        return serving_structure
    return authored


def _replace_source_for_drivers(conn, symbol: str, region: str, source: str, driver_ids: set[str],
                                periods: set[str] | None = None) -> None:
    if not driver_ids:
        return
    params = {f"d{i}": d for i, d in enumerate(sorted(driver_ids))}
    in_clause = ", ".join(f":d{i}" for i in range(len(params)))
    period_clause = ""
    if periods is not None:
        clean_periods = sorted({str(p)[:10] for p in periods if p})
        if not clean_periods:
            return
        period_params = {f"p{i}": p for i, p in enumerate(clean_periods)}
        period_clause = " AND period_end IN (" + ", ".join(f":p{i}" for i in range(len(period_params))) + ")"
        params.update(period_params)
    try:
        conn.execute(text(f"""DELETE FROM driver_kpi_observations
                              WHERE symbol = :s AND region = :r AND source = :src
                                AND driver_id IN ({in_clause}){period_clause}"""),
                     {"s": symbol.upper(), "r": region, "src": source, **params})
        conn.commit()
    except Exception as e:
        conn.rollback()
        log.warning("_replace_source_for_drivers(%s, %s): %s", symbol, source, e)


def targeted_refresh_driver_kpis(symbol: str, region: str = "us", *, driver_ids: list[str] | set[str],
                                 conn=None, model: str | None = None, call=None,
                                 releases: bool = True, filings: bool = True, transcripts: bool = True,
                                 events: bool = False, require_current_period: bool = False) -> dict[str, Any]:
    """Refresh only the sources needed by stale material drivers.

    The sequence is intentionally cheap-to-expensive: deterministic statement and
    segment rows first, then cached/recent releases, then filings, then
    transcript fetches only if the earlier source did not make the target
    drivers current.
    """
    sym = symbol.upper()
    targets = {str(d) for d in (driver_ids or []) if d}
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = latest_structure(conn, sym, region)
        if not row:
            return {"ok": False, "reason": "no structure", "symbol": sym}
        structure = row["structure"]
        doc_structure = _target_structure(_document_structure(conn, sym, region, structure, targets), targets)
        ids = {d["id"] for d in M.all_drivers(structure) if d.get("id") in targets}
        out: dict[str, Any] = {"ok": True, "symbol": sym, "structure_version": row["version"],
                               "drivers": sorted(targets), "strategy": "targeted"}
        if ids:
            out["xbrl"] = persist(conn, xbrl_observations(sym, conn, ids), region)
            fmp_rows, fmp_stats = fmp_statement_observations(sym, ids)
            out["fmp_statement"] = persist(conn, fmp_rows, region)
            out["fmp_statement_stats"] = fmp_stats
        if require_current_period:
            out["company_segments_fetch"] = _refresh_fmp_segment_rows(sym, conn)
        segment_rows = segment_observations(sym, conn, structure)
        segment_rows.extend(quarterly_segment_observations(sym, conn, structure, driver_ids=targets))
        out["company_segments"] = persist(conn, segment_rows, region)

        from .audit import STALE_QUARTERS, _newest_reported_period, _quarters_between
        newest = _newest_reported_period(conn, sym)
        target_periods = _target_periods_for_driver_docs(conn, sym, region, targets, newest)
        if require_current_period and newest:
            periods_for_prior = _reported_quarter_periods(conn, sym, newest)
            target_periods.add(str(newest)[:10])
            prior = _prior_year_period(str(newest)[:10], periods_for_prior)
            if prior:
                target_periods.add(prior)
        out["target_periods"] = sorted(target_periods)

        def unresolved() -> set[str]:
            latest = _latest_periods(conn, sym, region, targets)
            stale: set[str] = set()
            for d in targets:
                pe = latest.get(d)
                q = _quarters_between(pe, newest) if pe and newest else None
                threshold = 1 if require_current_period else STALE_QUARTERS
                if q is None or q >= threshold:
                    stale.add(d)
            return stale

        remaining = unresolved()
        if releases and (remaining or require_current_period):
            try:
                from .press_releases import refresh_press_releases, cached_docs
                out["press_release_fetch"] = refresh_press_releases(sym, conn, region)
                docs = [{"content": d["content"], "date": d.get("published_at"), "ref": d["source_ref"],
                         "label": f"earnings press release filed {d.get('published_at')}"}
                        for d in cached_docs(conn, sym, region=region)]
                docs = _docs_for_periods(sym, conn, docs, target_periods)
                out["press_release_docs"] = len(docs)
                p, pstats = extract_from_documents(sym, conn, doc_structure, docs, source="press_release",
                                                    model=model, call=call)
                _replace_source_for_drivers(conn, sym, region, "press_release", targets, target_periods)
                out["press_release"] = persist(conn, p, region)
                out["press_release_stats"] = pstats
            except Exception as e:
                conn.rollback()
                out["press_release"] = {"ok": False, "error": str(e)[:200]}
            remaining = unresolved()

        if filings and remaining:
            docs = _docs_for_periods(sym, conn, filing_documents(sym, conn), target_periods)
            out["filing_docs"] = len(docs)
            f, fstats = extract_from_documents(sym, conn, doc_structure, docs, source="filing", model=model, call=call)
            _replace_source_for_drivers(conn, sym, region, "filing", targets, target_periods)
            out["filing"] = persist(conn, f, region)
            out["filing_stats"] = fstats
            remaining = unresolved()

        if transcripts and remaining:
            t, tstats = transcript_observations(sym, conn, doc_structure, model=model, call=call)
            if tstats.get("calls"):
                _replace_source_for_drivers(conn, sym, region, "transcript", targets, target_periods)
            out["transcript"] = persist(conn, [r for r in t if r.get("driver_id") in targets], region)
            out["transcript_stats"] = tstats
            remaining = unresolved()

        try:
            dv = [r for r in derived_observations(sym, conn, doc_structure, region) if r.get("driver_id") in targets]
            _replace_source_for_drivers(conn, sym, region, "derived", targets, target_periods)
            out["derived"] = persist(conn, dv, region)
        except Exception as e:
            conn.rollback()
            out["derived"] = {"error": str(e)[:120]}

        out["remaining_stale"] = sorted(unresolved())
        out["coverage"] = coverage(sym, conn, region)
        if events:
            out["events"] = {"skipped": True, "reason": "targeted_kpi_refresh"}
        return out
    except Exception as e:
        log.exception("targeted_refresh_driver_kpis(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200], "strategy": "targeted"}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


FILING_DOCS = int(os.getenv("DRIVER_KPI_FILING_DOCS", "8"))
_MDNA_MARK = re.compile(r"results of operations|management.s discussion", re.I)


def filing_documents(symbol: str, conn, *, limit: int = FILING_DOCS) -> list[dict]:
    """The 10-K and 10-Q text already ingested (company_docs holds each filing
    as chunks): the chunks of one accession that read as management's
    discussion, joined into one document, newest filings first."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    acc_expr = ("COALESCE(json_extract(metadata_json, '$.accession_no'), doc_hash, CAST(id AS TEXT))" if is_sqlite
                else "COALESCE(metadata_json->>'accession_no', doc_hash, id::text)")
    try:
        rows = conn.execute(text(f"""
            SELECT doc_type, published_at, content, {acc_expr} AS acc, chunk_index
            FROM company_docs WHERE symbol = :s AND doc_type IN ('10-K', '10-Q', '20-F') AND content IS NOT NULL
            ORDER BY published_at DESC, chunk_index ASC"""), {"s": symbol.upper()}).fetchall()
    except Exception as e:
        conn.rollback()
        log.debug("filing_documents(%s): %s", symbol, e)
        return []
    by_acc: dict[str, dict] = {}
    for doc_type, published, content, acc, idx in rows:
        d = by_acc.setdefault(acc, {"doc_type": doc_type, "date": str(published)[:10] if published else None, "parts": [], "all": []})
        d["all"].append(content or "")
        if _MDNA_MARK.search(content or ""):
            d["parts"].append(content or "")
    out = []
    for acc, d in list(by_acc.items())[:limit]:
        body = "\n\n".join(d["parts"] or d["all"])
        if len(body) < 500:
            continue
        out.append({"content": body[:TRANSCRIPT_MAX_CHARS], "date": d["date"], "ref": f"{d['doc_type']}:{acc}",
                    "label": f"{d['doc_type']} management discussion filed {d['date']}"})
    return out


def filing_observations(symbol: str, conn, structure: dict, *, model: str | None = None, call=None) -> tuple[list[dict], dict]:
    """KPIs stated in the filings' own text (Item 7 / Part I Item 2), the
    source that costs no vendor call."""
    docs = filing_documents(symbol, conn)
    return extract_from_documents(symbol, conn, structure, docs, source="filing", model=model, call=call)


# ---------------------------------------------------------------------------
# Persist + refresh + coverage
# ---------------------------------------------------------------------------
def persist(conn, rows: list[dict], region: str = "us") -> int:
    n = 0
    for r in rows:
        try:
            if conn.engine.dialect.name == "sqlite":
                sql = """INSERT OR REPLACE INTO driver_kpi_observations
                         (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote, dated_at, extraction_model)
                         VALUES (:symbol, :region, :driver_id, :period_end, :cadence, :value, :unit, :source, :source_ref, :quote, :dated_at, :extraction_model)"""
            else:
                sql = """INSERT INTO driver_kpi_observations
                         (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote, dated_at, extraction_model)
                         VALUES (:symbol, :region, :driver_id, :period_end, :cadence, :value, :unit, :source, :source_ref, :quote, :dated_at, :extraction_model)
                         ON CONFLICT (symbol, region, driver_id, period_end, source, cadence) DO UPDATE SET
                           value = EXCLUDED.value, unit = EXCLUDED.unit, source_ref = EXCLUDED.source_ref,
                           quote = EXCLUDED.quote, dated_at = EXCLUDED.dated_at, extraction_model = EXCLUDED.extraction_model"""
            with conn.begin_nested():          # a savepoint: one bad row does not roll back the batch
                conn.execute(text(sql), {**{k: r.get(k) for k in ("symbol", "driver_id", "period_end", "value", "unit",
                                                                     "source", "source_ref", "quote", "dated_at", "extraction_model")},
                                        "cadence": r.get("cadence") or "quarterly", "region": region})
            n += 1
        except Exception as e:
            log.warning("persist observation %s/%s@%s: %s", r.get("symbol"), r.get("driver_id"), r.get("period_end"), e)
    conn.commit()
    return n


def refresh_driver_kpis(symbol: str, region: str = "us", *, conn=None, transcripts: bool = True,
                        model: str | None = None, filings: bool = True, releases: bool = True,
                        events: bool = True) -> dict[str, Any]:
    """Every source for the structure that serves. Never raises."""
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = latest_structure(conn, sym, region)
        if not row:
            return {"ok": False, "reason": "no structure"}
        structure = row["structure"]
        # Documents are read against the AUTHORED structure: the observability
        # collapse removes the very drivers (units, ASP, seats) a filing might
        # state, and reading only the collapsed one would find nothing to observe.
        doc_structure = _document_structure(conn, sym, region, structure)
        ids = {d["id"] for d in M.all_drivers(structure)} | {d["id"] for d in M.all_drivers(doc_structure)}
        out: dict[str, Any] = {"ok": True, "symbol": sym, "structure_version": row["version"]}
        x = xbrl_observations(sym, conn, ids)
        out["xbrl"] = persist(conn, x, region)
        fmp_rows, fmp_stats = fmp_statement_observations(sym, ids)
        out["fmp_statement"] = persist(conn, fmp_rows, region)
        out["fmp_statement_stats"] = fmp_stats
        s = segment_observations(sym, conn, structure)
        out["company_segments"] = persist(conn, s, region)
        if releases:
            try:
                from .press_releases import refresh_press_releases
                out["press_release_fetch"] = refresh_press_releases(sym, conn, region)
            except Exception as e:
                out["press_release_fetch"] = {"ok": False, "error": str(e)[:120]}
            # Model-read sources are re-read in full from the cached documents, so
            # the previous run's rows are REPLACED: a figure the admission now
            # rejects must not survive from a run before the rule existed.
            p, pstats = press_release_observations(sym, conn, doc_structure, model=model, region=region)
            _replace_source(conn, sym, region, "press_release")
            out["press_release"] = persist(conn, p, region)
            out["press_release_stats"] = pstats
        # The identity-derived factor (register 71), after every stated source has
        # been read: it depends on the segment and volume prints of this run.
        try:
            dv = derived_observations(sym, conn, doc_structure, region)
            _replace_source(conn, sym, region, "derived")
            out["derived"] = persist(conn, dv, region)
        except Exception as e:
            out["derived"] = {"error": str(e)[:120]}
        if events:
            # Material 8-Ks: no observations (nothing printed), but the claims the
            # filing makes, for Seam B and the occasion.
            try:
                from .press_releases import refresh_material_8ks
                from .filing_events import extract_filing_events
                out["material_8k_fetch"] = refresh_material_8ks(sym, conn, region)
                out["filing_events"] = extract_filing_events(sym, conn, region, model=model)
                from .cross_entity import refresh_cross_entity
                out["cross_entity"] = refresh_cross_entity(sym, conn, region, model=model)
            except Exception as e:
                out["filing_events"] = {"ok": False, "error": str(e)[:120]}
        if transcripts:
            t, stats = transcript_observations(sym, conn, doc_structure, model=model)
            if stats.get("calls"):
                _replace_source(conn, sym, region, "transcript")
            out["transcript"] = persist(conn, t, region)
            out["transcript_stats"] = stats
        if filings:
            f, fstats = filing_observations(sym, conn, doc_structure, model=model)
            if fstats.get("calls"):
                _replace_source(conn, sym, region, "filing")
            out["filing"] = persist(conn, f, region)
            out["filing_stats"] = fstats
        out["coverage"] = coverage(sym, conn, region)
        # New prints score the read ledger's pending claims for this name.
        try:
            from .read_ledger import score_reads
            out['reads_scored'] = score_reads(conn, sym, region)
        except Exception as e:
            log.warning('refresh_driver_kpis(%s): read ledger scoring failed: %s', sym, e)
            conn.rollback()
        return out
    except Exception as e:
        log.exception("refresh_driver_kpis(%s): %s", sym, e)
        return {"ok": False, "error": str(e)}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def refresh_statement_inputs(symbol: str, region: str = "us") -> dict[str, Any]:
    """The two statement tables the driver model reads, refreshed on demand:
    XBRL company facts from EDGAR (the docloader's facts channel, otherwise
    scheduled only) and the FMP segment table. Cheap, no model call; the
    facts fetch is one EDGAR request. Never raises."""
    from datetime import datetime, timezone
    sym = symbol.upper()
    out: dict[str, Any] = {"symbol": sym}
    try:
        from ..docloader import _extract_fact_rows_for_symbol, insert_company_facts
        rows = _extract_fact_rows_for_symbol(sym, target_run_ts=datetime.now(timezone.utc))
        ins, dup = insert_company_facts(facts=rows) if rows else (0, 0)
        out["facts"] = {"rows": len(rows), "inserted": ins, "duplicates": dup}
    except Exception as e:
        log.warning("refresh_statement_inputs(%s) facts: %s", sym, e)
        out["facts"] = {"error": str(e)[:120]}
    try:
        from ..segment_engine import refresh_segments
        r = refresh_segments([sym], region) or {}
        out["segments"] = {k: r.get(k) for k in ("ok", "count", "no_data", "errors", "skipped")}
    except Exception as e:
        log.warning("refresh_statement_inputs(%s) segments: %s", sym, e)
        out["segments"] = {"error": str(e)[:120]}
    try:
        from ...db import get_engine
        with get_engine().connect() as conn:
            row = latest_structure(conn, sym, region)
            ids = {d["id"] for d in M.all_drivers((row or {}).get("structure") or {})}
            fmp_rows, fmp_stats = fmp_statement_observations(sym, ids)
            out["fmp_statement"] = {"observations": persist(conn, fmp_rows, region), **fmp_stats}
    except Exception as e:
        log.warning("refresh_statement_inputs(%s) fmp_statement: %s", sym, e)
        out["fmp_statement"] = {"error": str(e)[:120]}
    return out


def authored_structure(conn, symbol: str, region: str = "us") -> dict | None:
    """The newest model-authored version (draft, active or rejected), whatever
    serves: the structure whose decompositions documents can be read against."""
    try:
        row = conn.execute(text("""
            SELECT structure_json FROM company_driver_models
            WHERE symbol = :s AND region = :r AND authored_by LIKE 'claude%'
            ORDER BY version DESC LIMIT 1"""), {"s": symbol.upper(), "r": region}).fetchone()
    except Exception:
        conn.rollback()
        return None
    if not row:
        return None
    import json as _json
    v = row[0]
    return _json.loads(v) if isinstance(v, str) else v


def derived_observations(symbol: str, conn, structure: dict, region: str = "us") -> list[dict]:
    """The identity gives the factor nobody states (register 71, 2026-09-13).
    For a segment written as a volume x price product whose price factor has no
    print of its own, the price factor's change follows from the segment's
    revenue growth and the volume's growth at the same period and cadence:
        (1 + g_segment) / (1 + g_volume) - 1
    Both prints are named as the provenance. Source "derived"; replaced whole
    on every refresh so a withdrawn print withdraws what it derived."""
    from .values import observations as _obs_by_driver
    from .model import evaluate
    obs = _obs_by_driver(symbol, conn, region)
    rows: list[dict] = []
    for seg in structure.get("segments") or []:
        ds = seg.get("drivers") or []
        if len(ds) != 2:
            continue
        kinds = {d.get("kind") for d in ds}
        vol = next((d for d in ds if d.get("kind") in ("volume", "mix")), None)
        prc = next((d for d in ds if d.get("kind") in ("price", "rate")), None)
        if not vol or not prc or not (kinds & {"volume", "mix"}) or not (kinds & {"price", "rate"}):
            continue
        expr = seg.get("growth_expr") or ""
        try:
            g1 = evaluate(expr, {vol["id"]: 0.1, prc["id"]: 0.1}); g2 = evaluate(expr, {vol["id"]: 0.2, prc["id"]: 0.2})
        except Exception:
            continue
        if g1 is None or g2 is None or abs(g2 - 2.0 * g1) < 1e-6:
            continue                                            # not a product; the share rule owns it
        direct = [o for o in obs.get(prc["id"], []) if o.get("source") != "derived"]
        if direct:
            continue                                            # the company states it; nothing to derive
        seg_obs = {(o["period_end"], o.get("cadence")): o for o in obs.get(f"{seg['id']}_growth", []) if o.get("source") != "derived"}
        for v in obs.get(vol["id"], []):
            if v.get("source") == "derived":
                continue
            key = (v["period_end"], v.get("cadence"))
            g = seg_obs.get(key)
            if not g or (1.0 + float(v["value"])) == 0:
                continue
            change = (1.0 + float(g["value"])) / (1.0 + float(v["value"])) - 1.0
            rows.append(_obs(symbol, prc["id"], v["period_end"], round(change, 6), "pct", "derived",
                             f"identity:{seg['id']}:{v['period_end']}",
                             f"identity: {seg.get('label') or seg['id']} revenue growth {float(g['value']):+.1%} ({g.get('source')}) "
                             f"against {vol.get('label') or vol['id']} {float(v['value']):+.1%} ({v.get('source')})",
                             None, v.get("cadence") or "quarterly", None))
    return rows


def _replace_source(conn, symbol: str, region: str, source: str) -> None:
    try:
        conn.execute(text("DELETE FROM driver_kpi_observations WHERE symbol = :s AND region = :r AND source = :src"),
                     {"s": symbol.upper(), "r": region, "src": source})
        conn.commit()
    except Exception as e:
        conn.rollback()
        log.warning("_replace_source(%s, %s): %s", symbol, source, e)


def coverage(symbol: str, conn, region: str = "us") -> dict[str, Any]:
    """The Phase 2 gate, per driver.

    Quarterly operating KPIs earn the strongest coverage signal. Annual audited
    statement/segment histories also count when quarterly rows are structurally
    unavailable (common for 20-F filers and statement-derived margin ratios).
    """
    row = latest_structure(conn, symbol.upper(), region)
    if not row:
        return {"drivers": {}, "share_with_4_quarterly": None}
    driver_meta = {d["id"]: d for d in M.all_drivers(row["structure"])}
    ids = list(driver_meta)
    rows = conn.execute(text("""
        SELECT driver_id, period_end, source, cadence, (source_ref IS NOT NULL AND quote IS NOT NULL) AS prov
        FROM driver_kpi_observations WHERE symbol = :s AND region = :r ORDER BY driver_id, period_end"""),
        {"s": symbol.upper(), "r": region}).fetchall()
    by: dict[str, list] = {}
    for did, pe, src, cad, prov in rows:
        by.setdefault(did, []).append((str(pe)[:10], src, cad, bool(prov)))
    out = {}
    ok_n = 0
    for did in ids:
        obs = by.get(did, [])
        quarterly = len({p for p, _, cad, _ in obs if cad == "quarterly"})
        annual_authoritative_rows = [
            (p, src, prov)
            for p, src, cad, prov in obs
            if cad == "annual" and src in {"xbrl", "company_segments"}
        ]
        annual_authoritative = len({p for p, _, _ in annual_authoritative_rows})
        sources = sorted({s for _, s, _, _ in obs})
        prov = all(p for _, _, _, p in obs) if obs else False
        quarterly_prov = all(p for _, _, cad, p in obs if cad == "quarterly") if quarterly else False
        annual_prov = all(p for _, _, p in annual_authoritative_rows) if annual_authoritative else False
        meets_quarterly = quarterly >= 4 and quarterly_prov
        meets_annual = annual_authoritative >= 3 and annual_prov
        meets = meets_quarterly or meets_annual
        ok_n += int(meets)
        out[did] = {"n": len(obs), "quarterly": quarterly, "annual_authoritative": annual_authoritative,
                    "sources": sources, "provenance": prov, "meets_gate": meets,
                    "meets_basis": "quarterly" if meets_quarterly else ("annual_audited" if meets_annual else None),
                    "history_source": driver_meta.get(did, {}).get("history_source")}
    return {"drivers": out, "n_drivers": len(ids), "n_meeting": ok_n,
            "share_with_4_quarterly": (ok_n / len(ids)) if ids else None}
