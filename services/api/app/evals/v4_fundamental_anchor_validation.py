# app/evals/v4_fundamental_anchor_validation.py
"""Validate V4 bridges that use PIT fundamental valuation anchors.

Historical `comps_analysis` does not cover the 2022-2025 V4 backtest panel, so
this module builds an honest point-in-time peer-multiple anchor from
`company_facts` + `market_price_daily` instead:

* filed fundamentals only (`filed <= anchor`)
* anchor-date market prices only (`ts <= anchor`)
* sector peer medians when enough peers exist, otherwise global peer medians

It then tests whether those deterministic anchors improve the already-cached
SOTA analyst packet price distributions. No LLM calls are made.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import model_scorecard as scorecard
from . import pit_backtest
from . import v4_assumption_valuation as v4
from . import v4_sota_hybrid_validation as hybrid


DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)
VALIDATION_PREFIX = "v4_fundamental_anchor_validation"
DEFAULT_WRITE_MODEL = "assumption_priced_targets_v4_fundamental_anchor:v1"

REVENUE_CONCEPTS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
)
OPERATING_INCOME_CONCEPTS = (
    "OperatingIncomeLoss",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
    "NetIncomeLoss",
)
DA_CONCEPTS = (
    "DepreciationDepletionAndAmortization",
    "DepreciationAmortizationAndAccretionNet",
    "DepreciationAmortizationAndAccretion",
    "DepreciationAndAmortization",
    "Depreciation",
)
DEBT_CONCEPTS = (
    "LongTermDebt",
    "LongTermDebtNoncurrent",
    "DebtCurrent",
    "LongTermDebtAndCapitalLeaseObligations",
)
CASH_CONCEPTS = (
    "CashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "Cash",
)
SHARES_CONCEPTS = (
    "CommonStockSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingDiluted",
)


@dataclass(frozen=True)
class FundamentalCandidate:
    name: str
    sota_source: str
    fundamental_source: str
    sota_weight_180: float
    fundamental_weight_180: float
    width_source_180: str
    width_mult_180: float
    sota_weight_365: float
    fundamental_weight_365: float
    width_source_365: str
    width_mult_365: float

    def sota_weight(self, horizon: int) -> float:
        return self.sota_weight_180 if int(horizon) <= 180 else self.sota_weight_365

    def fundamental_weight(self, horizon: int) -> float:
        return self.fundamental_weight_180 if int(horizon) <= 180 else self.fundamental_weight_365

    def width_source(self, horizon: int) -> str:
        return self.width_source_180 if int(horizon) <= 180 else self.width_source_365

    def width_mult(self, horizon: int) -> float:
        return self.width_mult_180 if int(horizon) <= 180 else self.width_mult_365


def _csv(value: str | None, default: tuple[str, ...] = ()) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _int_csv(value: str | None, default: tuple[int, ...]) -> list[int]:
    return [int(x) for x in _csv(value)] if value else list(default)


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _json_load(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return None


def _median(values: list[float]) -> float | None:
    vals = [v for v in values if math.isfinite(v) and v > 0]
    return statistics.median(vals) if vals else None


def _scale_price_to_horizon(spot: float, fair_value: float | None, horizon: int) -> float | None:
    fv = _safe_float(fair_value)
    if fv is None or spot <= 0:
        return None
    implied = fv / spot - 1.0
    return max(0.01 * spot, spot * (1.0 + implied * int(horizon) / 365.0))


def _sane_anchor_price(spot: float, price: float | None) -> float | None:
    p = _safe_float(price)
    if p is None or spot <= 0:
        return None
    ratio = p / float(spot)
    if ratio < 0.05 or ratio > 5.0:
        return None
    return p


def _fact_series(conn, *, symbol: str, concepts: tuple[str, ...],
                 anchor: str, fp: str = "FY", limit: int = 6) -> list[tuple[str, float]]:
    for concept in concepts:
        try:
            # Fetch extra rows ordered by (period_end DESC, filed DESC) then dedup to
            # the LATEST-FILED value per period_end. company_facts stores each fiscal
            # period 2-3x (original + comparatives from later filings); without this
            # dedup, `LIMIT n` returns duplicate period_ends -> corrupted CAGR/growth
            # (e.g. a 2y change annualized over a fake 5y span). Portable (no DISTINCT ON).
            rows = conn.execute(text("""
                SELECT period_end, value
                  FROM company_facts
                 WHERE symbol=:symbol
                   AND concept=:concept
                   AND fp=:fp
                   AND unit IN ('USD', 'shares', 'pure')
                   AND value IS NOT NULL
                   AND filed IS NOT NULL
                   AND filed <= :anchor
                 ORDER BY period_end DESC, filed DESC
                 LIMIT :limit
            """), {
                "symbol": symbol.upper(),
                "concept": concept,
                "fp": fp,
                "anchor": anchor,
                "limit": limit * 4,
            }).fetchall()
        except Exception:
            rows = []
        if rows:
            seen: set = set()
            out: list[tuple[str, float]] = []
            for row in rows:                       # rows are period_end DESC, filed DESC
                pe = str(row[0])[:10]
                if pe in seen:
                    continue
                seen.add(pe)
                out.append((pe, float(row[1])))    # first per period_end = latest-filed
                if len(out) >= limit:
                    break
            return out
    return []


def _latest_value(conn, *, symbol: str, concepts: tuple[str, ...], anchor: str) -> float | None:
    series = _fact_series(conn, symbol=symbol, concepts=concepts, anchor=anchor)
    return series[0][1] if series else None


def _fundamental_snapshot(
    conn,
    *,
    symbol: str,
    anchor: str,
    sector: str | None,
) -> dict[str, Any] | None:
    spot = pit_backtest._price_at_or_before(conn, symbol, anchor)
    if spot is None or spot <= 0:
        return None
    revenue_series = _fact_series(conn, symbol=symbol, concepts=REVENUE_CONCEPTS, anchor=anchor)
    if not revenue_series:
        return None
    revenue = revenue_series[0][1]
    if revenue <= 0:
        return None
    oi_by_period = dict(_fact_series(
        conn, symbol=symbol, concepts=OPERATING_INCOME_CONCEPTS, anchor=anchor))
    da_by_period = dict(_fact_series(
        conn, symbol=symbol, concepts=DA_CONCEPTS, anchor=anchor))
    latest_period = revenue_series[0][0]
    operating_income = oi_by_period.get(latest_period)
    da = da_by_period.get(latest_period) or 0.0
    ebitda = None
    if operating_income is not None:
        ebitda = float(operating_income) + abs(float(da))
    shares = _latest_value(conn, symbol=symbol, concepts=SHARES_CONCEPTS, anchor=anchor)
    if shares is None or shares <= 0:
        return None
    # Some XBRL facts arrive scaled in millions despite unit="shares". Without
    # PIT market-cap history we cannot cross-validate like the live forward
    # model, so use a conservative large-cap guard for this backtest universe.
    if 0 < shares < 1_000_000:
        shares *= 1_000_000.0
    if shares > 50e9:
        shares /= 1000.0
    cash = _latest_value(conn, symbol=symbol, concepts=CASH_CONCEPTS, anchor=anchor) or 0.0
    debt = _latest_value(conn, symbol=symbol, concepts=DEBT_CONCEPTS, anchor=anchor) or 0.0
    market_cap = float(spot) * float(shares)
    net_debt = float(debt) - float(cash)
    enterprise_value = market_cap + net_debt
    ev_sales = enterprise_value / revenue if revenue > 0 and enterprise_value > 0 else None
    ev_ebitda = (
        enterprise_value / ebitda
        if ebitda is not None and ebitda > 0 and enterprise_value > 0 else None
    )
    return {
        "symbol": symbol.upper(),
        "anchor": str(anchor)[:10],
        "sector": sector or "Unknown",
        "spot": float(spot),
        "revenue": float(revenue),
        "ebitda": float(ebitda) if ebitda is not None else None,
        "shares": float(shares),
        "cash": float(cash),
        "debt": float(debt),
        "net_debt": net_debt,
        "market_cap": market_cap,
        "enterprise_value": enterprise_value,
        "ev_sales": ev_sales,
        "ev_ebitda": ev_ebitda,
    }


def _peer_median(exposures: list[dict[str, Any]], *,
                 subject: str, sector: str, key: str) -> tuple[float | None, str, int]:
    sector_vals = [
        float(row[key]) for row in exposures
        if (
            row.get("symbol") != subject
            and row.get("sector") == sector
            and _safe_float(row.get(key)) is not None
            and 0 < float(row[key]) < 200
        )
    ]
    if len(sector_vals) >= 3:
        return _median(sector_vals), "sector", len(sector_vals)
    global_vals = [
        float(row[key]) for row in exposures
        if (
            row.get("symbol") != subject
            and _safe_float(row.get(key)) is not None
            and 0 < float(row[key]) < 200
        )
    ]
    return _median(global_vals), "global", len(global_vals)


def _build_fundamental_anchors(
    conn,
    *,
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    context: dict[tuple[str, str], dict[str, Any]],
    anchors: list[str],
) -> dict[tuple[str, str], dict[str, Any]]:
    keys = sorted({(key[0], key[1]) for rows in sources.values() for key in rows})
    snapshots: dict[tuple[str, str], dict[str, Any]] = {}
    by_anchor: dict[str, list[dict[str, Any]]] = {anchor: [] for anchor in anchors}
    for symbol, anchor in keys:
        sector = (context.get((symbol, anchor)) or {}).get("sector")
        snap = _fundamental_snapshot(
            conn, symbol=symbol, anchor=anchor, sector=sector)
        if snap:
            snapshots[(symbol, anchor)] = snap
            by_anchor.setdefault(anchor, []).append(snap)

    out: dict[tuple[str, str], dict[str, Any]] = {}
    for (symbol, anchor), snap in snapshots.items():
        peers = by_anchor.get(anchor) or []
        ev_sales, ev_sales_scope, ev_sales_n = _peer_median(
            peers, subject=symbol, sector=str(snap.get("sector")), key="ev_sales")
        ev_ebitda, ev_ebitda_scope, ev_ebitda_n = _peer_median(
            peers, subject=symbol, sector=str(snap.get("sector")), key="ev_ebitda")
        prices: dict[str, float] = {}
        if ev_sales is not None:
            equity = ev_sales * float(snap["revenue"]) - float(snap["net_debt"])
            price = _sane_anchor_price(float(snap["spot"]), equity / float(snap["shares"])) if equity > 0 else None
            if price is not None:
                prices["ev_sales"] = price
        if ev_ebitda is not None and snap.get("ebitda"):
            equity = ev_ebitda * float(snap["ebitda"]) - float(snap["net_debt"])
            price = _sane_anchor_price(float(snap["spot"]), equity / float(snap["shares"])) if equity > 0 else None
            if price is not None:
                prices["ev_ebitda"] = price
        dcf_price = pit_backtest.compute_dcf_pit(symbol, anchor, conn)
        dcf_price = _sane_anchor_price(float(snap["spot"]), dcf_price)
        if dcf_price is not None:
            prices["dcf"] = dcf_price
        comps_vals = [v for k, v in prices.items() if k in {"ev_sales", "ev_ebitda"} and v > 0]
        if comps_vals:
            prices["fundamental_comps"] = sum(comps_vals) / len(comps_vals)
        blend_vals = [v for k, v in prices.items() if k in {"fundamental_comps", "dcf"} and v > 0]
        if blend_vals:
            prices["fundamental_blend"] = sum(blend_vals) / len(blend_vals)
        out[(symbol, anchor)] = {
            **snap,
            "prices": prices,
            "peer_medians": {
                "ev_sales": ev_sales,
                "ev_sales_scope": ev_sales_scope,
                "ev_sales_n": ev_sales_n,
                "ev_ebitda": ev_ebitda,
                "ev_ebitda_scope": ev_ebitda_scope,
                "ev_ebitda_n": ev_ebitda_n,
            },
        }
    return out


def _fundamental_quantiles(
    anchor: dict[str, Any] | None,
    *,
    source: str,
    spot: float,
    horizon: int,
) -> dict[str, float] | None:
    prices = (anchor or {}).get("prices") or {}
    fair = _safe_float(prices.get(source))
    if fair is None:
        return None
    center = _scale_price_to_horizon(float(spot), fair, int(horizon))
    if center is None:
        return None
    width = max(0.08 * float(spot), abs(center - float(spot)) * 0.45)
    return {
        "p10": max(0.01 * float(spot), center - width),
        "p50": center,
        "p90": max(center + 0.01, center + width),
    }


def default_candidates() -> list[FundamentalCandidate]:
    out = [
        FundamentalCandidate(
            "calibrated_passthrough",
            "a1",
            "fundamental_blend",
            0.0,
            0.0,
            "calibrated",
            1.0,
            0.0,
            0.0,
            "calibrated",
            1.0,
        )
    ]
    seen = {out[0].name}
    for source in ("a1", "blend"):
        for fundamental_source in ("fundamental_comps", "dcf", "fundamental_blend"):
            for sota_weight in (0.50, 0.75, 1.0):
                for fund_weight in (0.25, 0.50):
                    for width_source in ("calibrated", "sota", "fundamental"):
                        name = (
                            f"{source}_{fundamental_source}_sw{sota_weight:.2f}"
                            f"_fw{fund_weight:.2f}_w{width_source}"
                        )
                        if name in seen:
                            continue
                        seen.add(name)
                        out.append(FundamentalCandidate(
                            name,
                            source,
                            fundamental_source,
                            sota_weight,
                            fund_weight,
                            width_source,
                            1.0,
                            sota_weight,
                            fund_weight,
                            width_source,
                            1.0,
                        ))
    for source in ("a1", "blend"):
        for fundamental_source in ("fundamental_comps", "fundamental_blend"):
            name = f"only365_{source}_{fundamental_source}_sw1.00_fw0.50"
            if name in seen:
                continue
            seen.add(name)
            out.append(FundamentalCandidate(
                name,
                source,
                fundamental_source,
                0.0,
                0.0,
                "calibrated",
                1.0,
                1.0,
                0.50,
                "sota",
                1.0,
            ))
    return out


def _model_version(name: str) -> str:
    return f"{VALIDATION_PREFIX}:{name}"


def _candidate_rows(
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    anchors_by_cell: dict[tuple[str, str], dict[str, Any]],
    *,
    candidate: FundamentalCandidate,
    region: str,
    model_version: str | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cal_rows = sources.get("calibrated") or {}
    version = model_version or _model_version(candidate.name)
    for key, cal_row in sorted(cal_rows.items()):
        symbol, anchor, horizon = key
        cal_q = hybrid._q(cal_row)
        sota_q = hybrid._q((sources.get(candidate.sota_source) or {}).get(key))
        if not cal_q or not sota_q:
            continue
        fund_q = _fundamental_quantiles(
            anchors_by_cell.get((symbol, anchor)),
            source=candidate.fundamental_source,
            spot=float(cal_row.get("spot_at_publish") or 0.0),
            horizon=int(horizon),
        )
        if not fund_q and candidate.fundamental_weight(horizon) > 0:
            continue
        if not fund_q:
            fund_q = cal_q

        cal_p50 = _safe_float(cal_q.get("p50"))
        sota_p50 = _safe_float(sota_q.get("p50"))
        fund_p50 = _safe_float(fund_q.get("p50"))
        if None in (cal_p50, sota_p50, fund_p50):
            continue
        p50 = (
            float(cal_p50)
            + candidate.sota_weight(horizon) * (float(sota_p50) - float(cal_p50))
            + candidate.fundamental_weight(horizon) * (float(fund_p50) - float(cal_p50))
        )
        width_source = candidate.width_source(horizon)
        width_q = cal_q if width_source == "calibrated" else sota_q if width_source == "sota" else fund_q
        w_p10 = _safe_float(width_q.get("p10"))
        w_p50 = _safe_float(width_q.get("p50"))
        w_p90 = _safe_float(width_q.get("p90"))
        if None in (w_p10, w_p50, w_p90):
            continue
        left = max(0.01, float(w_p50) - float(w_p10))
        right = max(0.01, float(w_p90) - float(w_p50))
        wm = max(0.05, candidate.width_mult(horizon))
        quantiles = {
            "p10": max(0.01, p50 - wm * left),
            "p50": p50,
            "p90": max(p50 + 0.01, p50 + wm * right),
        }
        fund_anchor = anchors_by_cell.get((symbol, anchor)) or {}
        payload = {
            "quantiles": quantiles,
            "basis": "v4_fundamental_anchor_bridge",
            "model_version": version,
            "candidate": asdict(candidate),
            "source_models": {
                "calibrated": hybrid.CALIBRATED_MODEL,
                "sota": hybrid.SOURCE_MODELS.get(candidate.sota_source),
            },
            "source_quantiles": cal_q,
            "sota_quantiles": sota_q,
            "fundamental_quantiles": fund_q,
            "fundamental_anchor": {
                "source": candidate.fundamental_source,
                "prices": fund_anchor.get("prices") or {},
                "peer_medians": fund_anchor.get("peer_medians") or {},
                "sector": fund_anchor.get("sector"),
            },
            "ship_dark": True,
            "does_not_affect_price": True,
        }
        rows.append({
            "symbol": symbol,
            "region": region,
            "run_ts": anchor,
            "model_version": version,
            "object_type": v4.OBJECT_TYPE,
            "payload_json": payload,
            "horizon_days": int(horizon),
            "spot_at_publish": cal_row.get("spot_at_publish"),
        })
    return rows


def _write_rows(conn, rows: list[dict[str, Any]], *, model_version: str) -> dict[str, Any]:
    out = {"rows": len(rows), "written": 0, "skipped": 0}
    for row in rows:
        payload = _json_load(row.get("payload_json")) or {}
        payload["model_version"] = model_version
        wrote = common.insert_ledger_row(
            conn,
            symbol=str(row.get("symbol")).upper(),
            region=str(row.get("region") or DEFAULT_REGION),
            run_ts=row.get("run_ts"),
            model_version=model_version,
            object_type=v4.OBJECT_TYPE,
            payload=payload,
            horizon_days=int(row.get("horizon_days") or 0),
            resolve_at=None,
            consensus_snapshot_json=None,
            spot_at_publish=_safe_float(row.get("spot_at_publish")),
        )
        if wrote:
            out["written"] += 1
        else:
            out["skipped"] += 1
    return out


def run(
    *,
    anchors: list[str],
    horizons: list[int],
    region: str = DEFAULT_REGION,
    candidates: list[FundamentalCandidate] | None = None,
    write_candidate: str | None = None,
    write_best: bool = False,
    write_model_version: str = DEFAULT_WRITE_MODEL,
    dry_run: bool = True,
) -> dict[str, Any]:
    candidates = candidates or default_candidates()
    with get_engine().connect() as conn:
        sources = hybrid._load_source_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        symbols = hybrid._symbols_from_sources(sources)
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side_rows = hybrid._load_sell_side_rows(
            conn, symbols=symbols, anchors=anchors, region=region)
        fundamental_anchors = _build_fundamental_anchors(
            conn, sources=sources, context=context, anchors=anchors)

    candidate_rows = {
        c.name: _candidate_rows(
            sources, fundamental_anchors, candidate=c, region=region)
        for c in candidates
    }
    candidate_metric_rows = {
        name: hybrid._candidate_metric_rows(rows, context=context)
        for name, rows in candidate_rows.items()
    }
    fixed = hybrid._fixed_from_metric_rows(candidate_metric_rows, horizons=horizons)
    best = hybrid._best_fixed(fixed)
    loo = {
        objective: hybrid._loo(
            candidates=candidates,  # type: ignore[arg-type]
            candidate_rows=candidate_rows,
            candidate_metric_rows=candidate_metric_rows,
            context=context,
            sell_side_rows=sell_side_rows,
            anchors=anchors,
            horizons=horizons,
            objective=objective,
        )
        for objective in ("crps", "p50", "rank")
    }

    selected_name = write_candidate or (best.get("name") if write_best else None)
    write_result = None
    if selected_name:
        selected_rows = [
            {**row, "model_version": write_model_version}
            for row in (candidate_rows.get(selected_name) or [])
        ]
        if dry_run:
            write_result = {
                "dry_run": True,
                "candidate": selected_name,
                "model_version": write_model_version,
                "rows": len(selected_rows),
                "written": len(selected_rows),
                "skipped": 0,
            }
        else:
            with get_engine().begin() as conn:
                write_result = {
                    "dry_run": False,
                    "candidate": selected_name,
                    "model_version": write_model_version,
                    **_write_rows(conn, selected_rows, model_version=write_model_version),
                }
    coverage = {
        "fundamental_anchor_cells": len(fundamental_anchors),
        "fundamental_comps_cells": sum(
            1 for row in fundamental_anchors.values()
            if (row.get("prices") or {}).get("fundamental_comps") is not None
        ),
        "dcf_cells": sum(
            1 for row in fundamental_anchors.values()
            if (row.get("prices") or {}).get("dcf") is not None
        ),
        "fundamental_blend_cells": sum(
            1 for row in fundamental_anchors.values()
            if (row.get("prices") or {}).get("fundamental_blend") is not None
        ),
    }
    return {
        "ok": True,
        "version": "v4_fundamental_anchor_validation:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "source_counts": {k: len(v) for k, v in sources.items()},
        "coverage": coverage,
        "n_candidates": len(candidates),
        "candidate_rows": {k: len(v) for k, v in candidate_rows.items()},
        "best_fixed": best,
        "fixed": fixed,
        "loo": loo,
        "write": write_result,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--write-candidate", default=None)
    ap.add_argument("--write-best", action="store_true")
    ap.add_argument("--write-model-version", default=DEFAULT_WRITE_MODEL)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    res = run(
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        region=args.region,
        write_candidate=args.write_candidate,
        write_best=args.write_best,
        write_model_version=args.write_model_version,
        dry_run=not args.yes,
    )
    text_out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(text_out + "\n")
    print(text_out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
