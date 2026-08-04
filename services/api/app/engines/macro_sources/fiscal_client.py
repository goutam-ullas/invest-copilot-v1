# app/engines/macro_sources/fiscal_client.py
"""US fiscal + who-buys-the-bonds ingest (Dalio-engine Phase 0).

All keyless, all free:
- Treasury FiscalData API: monthly interest expense, debt to the penny
- TreasuryDirect auction API: bid-to-cover + bidder-class take-down shares,
  aggregated monthly per security class (the demand read; high primary-dealer
  take-down = weak end-investor demand)
- NY Fed Markets API: SOMA holdings summary (weekly, 2003+)
- FRED keyless CSV mirrors: MTS deficit/receipts/outlays, foreign holdings of
  federal debt (FDHBFIN), Fed/ECB/BOJ balance sheets

Persistence: `macro_country_series` via the shared scoped upsert in bis_client
(`_persist_series` semantics: per-(region, source, series_id) delete+reinsert).
Every row carries `published_at` = observation date + documented publication lag.
"""
from __future__ import annotations

import csv
import io
import logging
import os
from collections import defaultdict
from datetime import date as date_cls
from datetime import datetime, timedelta

import requests
from sqlalchemy import text

from ...db import get_engine
from .bis_client import MACRO_COUNTRY_INGEST_ENABLED, _persist_series

log = logging.getLogger(__name__)

FISCALDATA_BASE = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
TREASURYDIRECT_BASE = "https://www.treasurydirect.gov/TA_WS"
NYFED_BASE = "https://markets.newyorkfed.org/api"
FREDGRAPH_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"

FISCAL_REQUEST_TIMEOUT = float(os.getenv("FISCAL_REQUEST_TIMEOUT", "60.0"))
AUCTION_LOOKBACK_DAYS = int(os.getenv("MACRO_AUCTION_LOOKBACK_DAYS", "9125"))  # ~25y

# FRED keyless mirrors: (fred_series, our_series_id, region, lag_days)
_FRED_MIRRORS: tuple[tuple[str, str, str, int], ...] = (
    ("MTSDS133FMS", "mts_deficit_usd_mn", "us", 12),      # monthly surplus/deficit ($mn)
    ("MTSR133FMS", "mts_receipts_usd_mn", "us", 12),
    ("MTSO133FMS", "mts_outlays_usd_mn", "us", 12),
    ("FDHBFIN", "foreign_holdings_usd_bn", "us", 75),      # foreign holders of federal debt ($bn, quarterly)
    ("WALCL", "cb_balance_sheet_usd_mn", "us", 2),         # Fed total assets ($mn, weekly)
    ("ECBASSETSW", "cb_balance_sheet_usd_mn", "ea", 7),    # ECB total assets ($mn, weekly)
    ("JPNASSETS", "cb_balance_sheet_100mn_jpy", "jp", 14), # BOJ total assets (100mn JPY, monthly)
    ("GFDEGDQ188S", "govt_debt_pgdp", "us", 90),           # federal debt / GDP (quarterly, %)
)


def _fetch_fredgraph(series_id: str) -> list[tuple[str, float]]:
    """Keyless FRED CSV (the factor_panel pattern). Never raises."""
    try:
        resp = requests.get(f"{FREDGRAPH_CSV}?id={series_id}", timeout=FISCAL_REQUEST_TIMEOUT)
        resp.raise_for_status()
        out: list[tuple[str, float]] = []
        for row in csv.DictReader(io.StringIO(resp.text)):
            d = (row.get("observation_date") or row.get("DATE") or "").strip()
            raw = (row.get(series_id) or "").strip()
            if not d or raw in ("", "."):
                continue
            try:
                out.append((d, float(raw)))
            except ValueError:
                continue
        return out
    except Exception as e:
        log.warning("fiscal_client: fredgraph %s failed: %s", series_id, e)
        return []


def _fetch_fiscaldata(endpoint: str, *, fields: str | None = None, page_size: int = 10000) -> list[dict]:
    """Paginated FiscalData pull. Never raises."""
    rows: list[dict] = []
    page = 1
    try:
        while True:
            params = {"page[size]": str(page_size), "page[number]": str(page), "sort": "record_date"}
            if fields:
                params["fields"] = fields
            resp = requests.get(f"{FISCALDATA_BASE}{endpoint}", params=params, timeout=FISCAL_REQUEST_TIMEOUT)
            resp.raise_for_status()
            body = resp.json()
            batch = body.get("data") or []
            rows.extend(batch)
            meta = body.get("meta") or {}
            total_pages = int(meta.get("total-pages") or 1)
            if page >= total_pages or not batch:
                break
            page += 1
        return rows
    except Exception as e:
        log.warning("fiscal_client: fiscaldata %s page %s failed: %s", endpoint, page, e)
        return rows


def _to_month_series(dated: dict[str, float]) -> dict[str, float]:
    """Keep the last observation per calendar month, keyed by that date."""
    by_month: dict[str, tuple[str, float]] = {}
    for d, v in sorted(dated.items()):
        by_month[d[:7]] = (d, v)
    return {d: v for d, v in by_month.values()}


def collect_interest_expense() -> dict[str, float]:
    """Total monthly interest expense (sum over categories), $."""
    rows = _fetch_fiscaldata(
        "/v2/accounting/od/interest_expense",
        fields="record_date,month_expense_amt",
    )
    monthly: dict[str, float] = defaultdict(float)
    for r in rows:
        d = (r.get("record_date") or "").strip()
        try:
            monthly[d] += float(r.get("month_expense_amt") or 0.0)
        except (TypeError, ValueError):
            continue
    return dict(monthly)


def collect_debt_outstanding() -> dict[str, float]:
    """Total public debt outstanding, month-end, $."""
    rows = _fetch_fiscaldata(
        "/v2/accounting/od/debt_to_penny",
        fields="record_date,tot_pub_debt_out_amt",
    )
    dated: dict[str, float] = {}
    for r in rows:
        d = (r.get("record_date") or "").strip()
        try:
            dated[d] = float(r.get("tot_pub_debt_out_amt") or 0.0)
        except (TypeError, ValueError):
            continue
    return _to_month_series(dated)


_AUCTION_CLASSES = {"Bill": "bills", "Note": "notes", "Bond": "bonds", "TIPS": "tips", "FRN": "frn"}


def collect_auction_aggregates(lookback_days: int | None = None) -> dict[str, dict[str, float]]:
    """Monthly mean bid-to-cover + bidder-class shares per security class.

    Returns {series_id: {month_end_date: value}}. Shares are computed on
    competitive accepted amounts: indirect (end-investor proxy), primary dealer
    (residual take-down = weak-demand flag).
    """
    # securities/search with only type= returns FULL per-type history (Notes to
    # 1979). The auctioned?days= endpoint silently caps at ~5y — do not use it
    # for backfill. lookback_days trims client-side (0/None = keep everything).
    days = lookback_days if lookback_days is not None else AUCTION_LOOKBACK_DAYS
    min_date = (datetime.now().date() - timedelta(days=days)).isoformat() if days else "1900-01-01"
    acc: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for td_type, cls in _AUCTION_CLASSES.items():
        try:
            resp = requests.get(
                f"{TREASURYDIRECT_BASE}/securities/search",
                params={"type": td_type, "format": "json"},
                timeout=FISCAL_REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            auctions = resp.json() or []
        except Exception as e:
            log.warning("fiscal_client: treasurydirect %s failed: %s", td_type, e)
            continue
        for a in auctions:
            d = str(a.get("auctionDate") or "")[:10]
            if not d or d < min_date:
                continue
            month = d[:7]

            def _f(key: str) -> float | None:
                raw = a.get(key)
                if raw in (None, ""):
                    return None
                try:
                    return float(raw)
                except (TypeError, ValueError):
                    return None

            btc = _f("bidToCoverRatio")
            if btc is not None and btc > 0:
                acc[f"auction_btc_{cls}"][month].append(btc)
            indirect = _f("indirectBidderAccepted")
            direct = _f("directBidderAccepted")
            dealer = _f("primaryDealerAccepted")
            if None not in (indirect, direct, dealer):
                comp_total = indirect + direct + dealer
                if comp_total > 0:
                    acc[f"auction_indirect_share_{cls}"][month].append(indirect / comp_total)
                    acc[f"auction_dealer_share_{cls}"][month].append(dealer / comp_total)

    out: dict[str, dict[str, float]] = {}
    for series_id, months in acc.items():
        dated: dict[str, float] = {}
        for month, values in months.items():
            year, mon = int(month[:4]), int(month[5:7])
            nxt = date_cls(year + (1 if mon == 12 else 0), 1 if mon == 12 else mon + 1, 1)
            month_end = (nxt - timedelta(days=1)).isoformat()
            dated[month_end] = sum(values) / len(values)
        out[series_id] = dated
    return out


def collect_soma_summary() -> dict[str, dict[str, float]]:
    """NY Fed SOMA holdings summary (weekly, 2003+). Returns {series_id: {date: value}}."""
    try:
        resp = requests.get(f"{NYFED_BASE}/soma/summary.json", timeout=FISCAL_REQUEST_TIMEOUT)
        resp.raise_for_status()
        entries = ((resp.json() or {}).get("soma") or {}).get("summary") or []
    except Exception as e:
        log.warning("fiscal_client: soma summary failed: %s", e)
        return {}
    fields = {"total": "soma_total_usd", "notesbonds": "soma_notesbonds_usd", "bills": "soma_bills_usd", "mbs": "soma_mbs_usd"}
    out: dict[str, dict[str, float]] = {sid: {} for sid in fields.values()}
    for e in entries:
        d = str(e.get("asOfDate") or "")[:10]
        if not d:
            continue
        for key, sid in fields.items():
            raw = e.get(key)
            if raw in (None, ""):
                continue
            try:
                out[sid][d] = float(raw)
            except (TypeError, ValueError):
                continue
    return out


def run_fiscal_ingest() -> dict:
    """Batch entry point. Never raises."""
    if not MACRO_COUNTRY_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written: dict[str, int] = {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            def _write(source: str, series_id: str, region: str, lag_days: int, dated: dict[str, float], ref: str) -> None:
                obs = [{"ref_area": region.upper(), "period": d, "value": v} for d, v in dated.items()]
                # _persist_series maps ref_area via lowercase; pass region directly
                n = _persist_series(conn, source=source, series_id=series_id, lag_days=lag_days, obs=obs, source_ref=ref)
                written[f"{region}:{series_id}"] = n

            _write("fiscaldata", "interest_expense_usd", "us", 12, collect_interest_expense(), "fiscaldata:interest_expense")
            _write("fiscaldata", "debt_outstanding_usd", "us", 2, collect_debt_outstanding(), "fiscaldata:debt_to_penny")
            for series_id, dated in collect_auction_aggregates().items():
                _write("treasurydirect", series_id, "us", 1, dated, "treasurydirect:auctioned")
            for series_id, dated in collect_soma_summary().items():
                _write("nyfed", series_id, "us", 2, dated, "nyfed:soma_summary")
            for fred_id, series_id, region, lag in _FRED_MIRRORS:
                dated = dict(_fetch_fredgraph(fred_id))
                _write("fred", series_id, region, lag, dated, f"fred_csv:{fred_id}")
            conn.commit()
        return {"ok": True, "rows_written": sum(written.values()), "series": written}
    except Exception as e:
        log.exception("fiscal_client: run_fiscal_ingest failed: %s", e)
        return {"ok": False, "error": str(e), "series": written}
