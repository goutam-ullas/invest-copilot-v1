# app/engines/institutional_engine.py
from __future__ import annotations

"""
13F-HR institutional ownership engine.

SEC EDGAR offers no "who holds stock X" API, so we reverse it from the
largest institutional filers: for each curated large 13F filer CIK we pull
its latest 13F-HR information table (every holding the filer reports), match
each line to our coverage symbols by CUSIP, and aggregate per held symbol
(top holders, total institutional shares/value, QoQ net flow).

This is the FREE, accurate alternative to FMP's paywalled
`institutional-holder` endpoint and the noisy EDGAR full-text search in
`insider_engine.fetch_13f_holders` (which returns funds that merely *mention*
a ticker, with no share counts). Persists into `institutional_ownership`.

Returns {"ok": bool, ...} from the batch entry point and dict|None from the
per-symbol fetch. Never raises to the caller.
"""

import json
import logging
import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests
from sqlalchemy import text

from ..db import get_engine
from ..integrations.sec_gov import SEC_HEADERS

log = logging.getLogger(__name__)

# Tunables
INSTITUTIONAL_ENGINE_ENABLED = os.getenv(
    "INSTITUTIONAL_ENGINE_ENABLED", "1"
).lower() in ("1", "true", "yes")
INSTITUTIONAL_TOP_N = int(os.getenv("INSTITUTIONAL_TOP_N", "10"))
# Number of trailing 13F-HR filings to parse per filer. 2 enables QoQ change.
INSTITUTIONAL_LOOKBACK_FILINGS = int(os.getenv("INSTITUTIONAL_LOOKBACK_FILINGS", "2"))

# SEC pacing — ≥0.25s between requests per SEC fair-access policy.
_SEC_SLEEP = 0.25

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"

_DATA_HEADERS = {
    "User-Agent": SEC_HEADERS["User-Agent"],
    "Accept-Encoding": "gzip, deflate",
}

# ---------------------------------------------------------------------------
# Curated large 13F filers (CIK → display name), zero-padded 10-digit.
# These are the institutions whose holdings dominate mega/large-cap ownership.
# A wrong/unknown CIK degrades gracefully (no 13F filings found → skipped),
# so the list errs on the side of inclusion. Vanguard / BlackRock / State
# Street alone cover the top-3 holders of virtually every S&P 500 name.
# ---------------------------------------------------------------------------
LARGE_13F_FILERS: dict[str, str] = {
    "0000102909": "Vanguard Group Inc",
    # BlackRock restructured its 13F filings: the legacy CIK 0001364742
    # ("BlackRock Finance, Inc.") stopped filing combined 13F-HRs after
    # 2024-06-30. The current combined 13F-HR filer is CIK 0002012383.
    "0002012383": "BlackRock, Inc.",
    "0000093751": "State Street Corp",
    "0000315066": "FMR LLC (Fidelity)",
    "0001214717": "Geode Capital Management",
    "0001067983": "Berkshire Hathaway",
    "0001113169": "T. Rowe Price Associates",
    "0000902219": "Wellington Management Group",
    "0000354204": "Dimensional Fund Advisors",
    "0000019617": "JPMorgan Chase & Co",
    "0000895421": "Morgan Stanley",
    "0000886982": "Goldman Sachs Group",
    "0000070858": "Bank of America Corp",
    "0000073124": "Northern Trust Corp",
    "0001390777": "Bank of New York Mellon",
    "0000316709": "Charles Schwab Investment Mgmt",
    "0000914208": "Invesco Ltd",
    "0000038777": "Franklin Resources",
    "0001262519": "Norges Bank",
    "0001056188": "Capital World Investors",
    "0001535602": "Capital International Investors",
    "0001535601": "Capital Research Global Investors",
    "0001067632": "Legal & General Group",
    "0001029160": "Wells Fargo & Co",
    "0001029795": "AllianceBernstein LP",
    "0000820027": "TIAA / Nuveen",
    "0000937797": "Eaton Vance Management",
    "0001633917": "Two Sigma Investments",
    "0001056903": "Renaissance Technologies",
    "0001423053": "Citadel Advisors",
    "0001167557": "Susquehanna International Group",
    "0001603466": "Millennium Management",
    "0001179392": "AQR Capital Management",
    "0000846222": "Soros Fund Management",
}

# ---------------------------------------------------------------------------
# symbol → CUSIP (9-char). CUSIP is the reliable join key into the 13F info
# table — SEC's company_tickers.json maps ticker↔CIK only, NOT ticker↔CUSIP.
# Curated for active coverage + marquee names to start; extend as coverage
# grows. Symbols absent from this map are skipped (no fuzzy name match in V1).
# ---------------------------------------------------------------------------
SYMBOL_CUSIP: dict[str, str] = {
    "AAPL": "037833100",
    "NVDA": "67066G104",
    "MSFT": "594918104",
    "AMZN": "023135106",
    "GOOGL": "02079K305",
    "GOOG": "02079K107",
    "META": "30303M102",
    "TSLA": "88160R101",
    "AVGO": "11135F101",
    "BRK.B": "084670702",
    "JPM": "46625H100",
    "V": "92826C839",
    "MA": "57636Q104",
    "UNH": "91324P102",
    "JNJ": "478160104",
    "WMT": "931142103",
    "PG": "742718109",
    "HD": "437076102",
    "KO": "191216100",
    "PEP": "713448108",
    "COST": "22160K105",
    "BAC": "060505104",
    "CVX": "166764100",
    "XOM": "30231G102",
    "ABBV": "00287Y109",
    "MRK": "58933Y105",
    "PFE": "717081103",
    "BMY": "110122108",
    "CSCO": "17275R102",
    "AMD": "007903107",
    "MU": "595112103",
    "INTC": "458140100",
    "QCOM": "747525103",
    "TXN": "882508104",
    "ORCL": "68389X105",
    "CRM": "79466L302",
    "ADBE": "00724F101",
    "NFLX": "64110L106",
    "DIS": "254687106",
    "UBER": "90353T100",
    "GS": "38141G104",
    "DAL": "247361702",
    "ISRG": "46120E602",
    "CAT": "149123101",
}
# Build reverse lookup once at import.
CUSIP_SYMBOL: dict[str, str] = {c: s for s, c in SYMBOL_CUSIP.items()}

# 13F information-table XML namespace varies; we strip it dynamically.


# ---------------------------------------------------------------------------
# Low-level HTTP helpers (isolated for monkeypatching in tests)
# ---------------------------------------------------------------------------

def _fetch_json(url: str) -> dict:
    time.sleep(_SEC_SLEEP)
    r = requests.get(url, headers=_DATA_HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()


def _fetch_text(url: str) -> str:
    time.sleep(_SEC_SLEEP)
    r = requests.get(url, headers=_DATA_HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


# ---------------------------------------------------------------------------
# EDGAR navigation
# ---------------------------------------------------------------------------

def _latest_13f_filings(cik: str, n: int) -> list[dict]:
    """Return up to n most-recent 13F-HR filings for a filer CIK, newest first.

    Each item: {accession (no dashes), period_date, filing_date}.
    Returns [] on any failure.
    """
    try:
        data = _fetch_json(SUBMISSIONS_URL.format(cik=cik))
    except Exception as e:
        log.debug("_latest_13f_filings(%s) submissions fetch failed: %s", cik, e)
        return []

    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    accessions = recent.get("accessionNumber", [])
    filing_dates = recent.get("filingDate", [])
    report_dates = recent.get("reportDate", [])

    out: list[dict] = []
    for form, acc, filed, period in zip(forms, accessions, filing_dates, report_dates):
        if form != "13F-HR":
            continue
        out.append({
            "accession": acc.replace("-", ""),
            "filing_date": filed,
            "period_date": period,
        })
        if len(out) >= n:
            break
    return out


def _find_info_table_url(cik: str, accession_nodash: str) -> str | None:
    """Locate the information-table XML within a 13F filing directory.

    The cover page is `primary_doc.xml`; the holdings live in a separate XML
    whose name varies (form13fInfoTable.xml, infotable.xml, <random>.xml). We
    list the directory and pick the first non-cover-page XML.
    """
    base = f"{ARCHIVES_BASE}/{int(cik)}/{accession_nodash}"
    try:
        index = _fetch_json(f"{base}/index.json")
    except Exception as e:
        log.debug("_find_info_table_url(%s/%s) index fetch failed: %s", cik, accession_nodash, e)
        return None

    items = (index.get("directory") or {}).get("item") or []
    xml_files = [
        it.get("name", "")
        for it in items
        if it.get("name", "").lower().endswith(".xml")
    ]
    if not xml_files:
        return None

    # Prefer obvious info-table names; otherwise first non-cover XML.
    def _rank(name: str) -> int:
        low = name.lower()
        if low == "primary_doc.xml":
            return 99
        if "infotable" in low or "form13f" in low or "table" in low:
            return 0
        return 1

    xml_files.sort(key=_rank)
    chosen = xml_files[0]
    if chosen.lower() == "primary_doc.xml":
        return None  # only the cover page present — no holdings
    return f"{base}/{chosen}"


# ---------------------------------------------------------------------------
# Information-table XML parsing (pure function)
# ---------------------------------------------------------------------------

def _parse_info_table(xml_content: str) -> list[dict]:
    """Parse a 13F information-table XML into a list of holding dicts.

    Each holding: {name_of_issuer, cusip, value_usd, shares, put_call}.
    Excludes option (put/call) positions — we want long share holdings only.
    `value` in post-2023 filings is in whole dollars. Returns [] on parse error.
    """
    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as e:
        log.debug("info table XML parse error: %s", e)
        return []

    # Strip namespace prefix if present (varies across filers / years).
    def _local(tag: str) -> str:
        return tag.split("}", 1)[1] if "}" in tag else tag

    holdings: list[dict] = []
    for el in root.iter():
        if _local(el.tag) != "infoTable":
            continue
        rec: dict = {}
        for child in el:
            name = _local(child.tag)
            if name == "shrsOrPrnAmt":
                for gc in child:
                    if _local(gc.tag) == "sshPrnamt":
                        rec["_shares_raw"] = (gc.text or "").strip()
                    elif _local(gc.tag) == "sshPrnamtType":
                        rec["_shares_type"] = (gc.text or "").strip()
            else:
                rec[name] = (child.text or "").strip()

        cusip = (rec.get("cusip") or "").strip().upper()
        if not cusip:
            continue
        put_call = (rec.get("putCall") or "").strip()
        shares_type = (rec.get("_shares_type") or "SH").strip().upper()

        def _to_float(s: str | None) -> float | None:
            if not s:
                return None
            try:
                return float(s.replace(",", ""))
            except (ValueError, AttributeError):
                return None

        holdings.append({
            "name_of_issuer": rec.get("nameOfIssuer") or "",
            "cusip": cusip,
            "value_usd": _to_float(rec.get("value")),
            "shares": _to_float(rec.get("_shares_raw")),
            "shares_type": shares_type,
            "put_call": put_call,
        })
    return holdings


def _index_holdings_by_cusip(holdings: list[dict], target_cusips: set[str]) -> dict[str, dict]:
    """Collapse a filer's info-table rows to one entry per target CUSIP.

    Filters to long share positions (no put/call, type SH) and sums shares /
    value across duplicate lines (filers sometimes split a position across
    multiple rows by investment discretion). Keys are 9-char CUSIPs.
    """
    out: dict[str, dict] = {}
    for h in holdings:
        cusip = h.get("cusip", "")
        if cusip not in target_cusips:
            continue
        if h.get("put_call"):
            continue  # option position, not a share holding
        if (h.get("shares_type") or "SH") != "SH":
            continue
        shares = h.get("shares") or 0.0
        value = h.get("value_usd") or 0.0
        if cusip not in out:
            out[cusip] = {
                "cusip": cusip,
                "name_of_issuer": h.get("name_of_issuer", ""),
                "shares": 0.0,
                "value_usd": 0.0,
            }
        out[cusip]["shares"] += shares
        out[cusip]["value_usd"] += value
    return out


# ---------------------------------------------------------------------------
# Per-filer collection
# ---------------------------------------------------------------------------

def _collect_filer_holdings(cik: str, target_cusips: set[str]) -> dict:
    """Fetch a filer's latest (and prior) 13F-HR and return target-CUSIP holdings.

    Returns {
        "period_date": str, "filing_date": str,
        "current": {cusip: {shares, value_usd, name_of_issuer}},
        "prior":   {cusip: {shares, ...}} | {},
    } or {} if no usable filing.
    """
    filings = _latest_13f_filings(cik, max(1, INSTITUTIONAL_LOOKBACK_FILINGS))
    if not filings:
        return {}

    parsed: list[dict] = []
    for f in filings:
        url = _find_info_table_url(cik, f["accession"])
        if not url:
            continue
        try:
            xml_text = _fetch_text(url)
        except Exception as e:
            log.debug("_collect_filer_holdings(%s) info table fetch failed: %s", cik, e)
            continue
        holdings = _index_holdings_by_cusip(_parse_info_table(xml_text), target_cusips)
        parsed.append({**f, "holdings": holdings})

    if not parsed:
        return {}

    current = parsed[0]
    prior = parsed[1] if len(parsed) > 1 else None
    return {
        "period_date": current.get("period_date"),
        "filing_date": current.get("filing_date"),
        "current": current.get("holdings", {}),
        "prior": (prior or {}).get("holdings", {}),
    }


# ---------------------------------------------------------------------------
# DB upsert
# ---------------------------------------------------------------------------

def _upsert_ownership(conn, rows: list[dict]) -> int:
    """Upsert institutional_ownership rows. Returns count attempted."""
    n = 0
    for r in rows:
        try:
            conn.execute(
                text("""
                    INSERT INTO institutional_ownership
                        (symbol, period_date, institution_name, institution_cik,
                         shares, pct_outstanding, change_shares, change_pct, filing_date)
                    VALUES
                        (:symbol, :period_date, :institution_name, :institution_cik,
                         :shares, :pct_outstanding, :change_shares, :change_pct, :filing_date)
                    ON CONFLICT(symbol, period_date, institution_cik) DO UPDATE SET
                        institution_name = excluded.institution_name,
                        shares           = excluded.shares,
                        pct_outstanding  = excluded.pct_outstanding,
                        change_shares    = excluded.change_shares,
                        change_pct       = excluded.change_pct,
                        filing_date      = excluded.filing_date
                """),
                r,
            )
            n += 1
        except Exception as e:
            log.debug("_upsert_ownership row failed (%s/%s): %s",
                      r.get("symbol"), r.get("institution_cik"), e)
    return n


# ---------------------------------------------------------------------------
# Public batch entry point
# ---------------------------------------------------------------------------

def run_institutional_refresh(symbols: list[str], region: str = "us") -> dict:
    """Batch entry point. Populate institutional_ownership for `symbols` by
    parsing the latest 13F-HR of each curated large filer. Never raises.

    Loops over FILERS (not symbols): each filer's single info-table fetch
    covers every target symbol at once, so cost is ~O(filers), not O(symbols).
    """
    if not INSTITUTIONAL_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    target_cusips = {
        SYMBOL_CUSIP[s.upper()]
        for s in symbols
        if s.upper() in SYMBOL_CUSIP
    }
    if not target_cusips:
        return {"ok": True, "count": 0, "reason": "no_mapped_cusips"}

    eng = get_engine()
    rows: list[dict] = []
    filers_with_data = 0
    errors = 0

    for cik, inst_name in LARGE_13F_FILERS.items():
        try:
            collected = _collect_filer_holdings(cik, target_cusips)
            if not collected or not collected.get("current"):
                continue
            filers_with_data += 1
            period_date = collected.get("period_date")
            filing_date = collected.get("filing_date")
            prior = collected.get("prior") or {}

            for cusip, cur in collected["current"].items():
                symbol = CUSIP_SYMBOL.get(cusip)
                if not symbol:
                    continue
                shares = cur.get("shares")
                change_shares = None
                change_pct = None
                if cusip in prior:
                    prior_shares = prior[cusip].get("shares")
                    if prior_shares is not None and shares is not None:
                        change_shares = shares - prior_shares
                        if prior_shares > 0:
                            change_pct = change_shares / prior_shares
                elif prior:
                    # Filer had a prior 13F but didn't hold this name → new buy.
                    change_shares = shares
                    change_pct = None

                rows.append({
                    "symbol": symbol,
                    "period_date": period_date,
                    "institution_name": inst_name,
                    "institution_cik": cik,
                    "shares": shares,
                    "pct_outstanding": None,  # shares-outstanding join deferred to V2
                    "change_shares": change_shares,
                    "change_pct": change_pct,
                    "filing_date": filing_date,
                })
        except Exception as e:
            log.warning("run_institutional_refresh: filer %s (%s) failed: %s", cik, inst_name, e)
            errors += 1

    if not rows:
        return {"ok": True, "count": 0, "filers_with_data": filers_with_data,
                "errors": errors, "reason": "no_holdings_matched"}

    persisted = 0
    try:
        with eng.connect() as conn:
            persisted = _upsert_ownership(conn, rows)
            conn.commit()
        # Mark freshness per affected symbol.
        affected = {r["symbol"] for r in rows}
        try:
            from .symbol_priority import mark_refreshed
            for sym in affected:
                mark_refreshed(sym, "institutional", region)
        except Exception:
            pass
    except Exception as e:
        log.warning("run_institutional_refresh persistence failed: %s", e)
        return {"ok": False, "error": str(e), "rows": len(rows)}

    return {
        "ok": True,
        "count": persisted,
        "rows": len(rows),
        "filers_with_data": filers_with_data,
        "symbols": len({r["symbol"] for r in rows}),
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Per-symbol fetch for analyst / quant briefing integration
# ---------------------------------------------------------------------------

def fetch_institutional_signal(symbol: str) -> dict | None:
    """Aggregate the latest-period institutional_ownership rows for `symbol`.

    Returns {
        as_of, filing_date, holder_count, total_shares,
        net_change_shares, net_change_pct,  # QoQ across reporting holders
        top_holders: [{institution_name, shares, change_shares, change_pct}],
    } or None if no data. Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Each institution files on its own lag (Vanguard Q4, State
            # Street Q1, etc.), so take each institution's MOST RECENT row
            # rather than filtering to one global period — otherwise we'd
            # drop every holder not on the single freshest period.
            rows = conn.execute(
                text("""
                    SELECT t.institution_name, t.institution_cik, t.shares,
                           t.change_shares, t.change_pct, t.period_date, t.filing_date
                    FROM institutional_ownership t
                    JOIN (
                        SELECT institution_cik, MAX(period_date) AS mp
                        FROM institutional_ownership
                        WHERE symbol = :sym
                        GROUP BY institution_cik
                    ) m
                      ON t.institution_cik = m.institution_cik
                     AND t.period_date = m.mp
                    WHERE t.symbol = :sym
                """),
                {"sym": symbol},
            ).fetchall()
    except Exception as e:
        log.warning("fetch_institutional_signal(%s) failed: %s", symbol, e)
        return None

    if not rows:
        return None

    holders = [dict(r._mapping) for r in rows]
    holders = [h for h in holders if (h.get("shares") or 0) > 0]
    if not holders:
        return None

    total_shares = sum(h.get("shares") or 0.0 for h in holders)
    net_change_shares = sum(
        h.get("change_shares") or 0.0 for h in holders if h.get("change_shares") is not None
    )
    has_changes = any(h.get("change_shares") is not None for h in holders)

    holders.sort(key=lambda h: h.get("shares") or 0.0, reverse=True)
    top = holders[: INSTITUTIONAL_TOP_N]

    # as_of = freshest reporting period across holders; filing_date from the
    # same (latest-period) row so the briefing's "as of" is internally consistent.
    as_of = max((h.get("period_date") for h in holders if h.get("period_date")), default=None)
    filing_date = None
    for h in holders:
        if h.get("period_date") == as_of and h.get("filing_date"):
            filing_date = h["filing_date"]
            break

    prior_total = total_shares - net_change_shares
    net_change_pct = (net_change_shares / prior_total) if (has_changes and prior_total > 0) else None

    return {
        "as_of": as_of,
        "filing_date": filing_date,
        "holder_count": len(holders),
        "total_shares": total_shares,
        "net_change_shares": net_change_shares if has_changes else None,
        "net_change_pct": net_change_pct,
        "top_holders": [
            {
                "institution_name": h.get("institution_name"),
                "institution_cik": h.get("institution_cik"),
                "shares": h.get("shares"),
                "change_shares": h.get("change_shares"),
                "change_pct": h.get("change_pct"),
            }
            for h in top
        ],
    }
