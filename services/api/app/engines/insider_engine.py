# app/engines/insider_engine.py
from __future__ import annotations

import json
import logging
import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import text

from ..db import get_engine
from ..integrations.sec_gov import ticker_to_cik, SEC_HEADERS

log = logging.getLogger(__name__)

# Tunables
INSIDER_ENGINE_ENABLED = os.getenv("INSIDER_ENGINE_ENABLED", "1").lower() in ("1", "true", "yes")
INSIDER_DEPTH_ENABLED = os.getenv("INSIDER_DEPTH_ENABLED", "1").lower() in ("1", "true", "yes")
INSIDER_LOOKBACK_DAYS = int(os.getenv("INSIDER_LOOKBACK_DAYS", "180"))
INSIDER_CLUSTER_WINDOW_DAYS = int(os.getenv("INSIDER_CLUSTER_WINDOW_DAYS", "14"))
INSIDER_CLUSTER_MIN_BUYERS = int(os.getenv("INSIDER_CLUSTER_MIN_BUYERS", "3"))

# SEC pacing — 0.25s minimum between requests per SEC fair-access policy
_SEC_SLEEP = 0.25

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"

# Headers for data.sec.gov (data channel uses same User-Agent)
_DATA_HEADERS = {
    "User-Agent": SEC_HEADERS["User-Agent"],
    "Accept-Encoding": "gzip, deflate",
}


# ---------------------------------------------------------------------------
# Low-level HTTP helpers (separated for easy monkeypatching in tests)
# ---------------------------------------------------------------------------

def _fetch_submission_json(cik: str) -> dict:
    """Fetch CIK submissions JSON from data.sec.gov."""
    url = SUBMISSIONS_URL.format(cik=cik)
    time.sleep(_SEC_SLEEP)
    r = requests.get(url, headers=_DATA_HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()


def _fetch_form4_xml(cik: str, accession_nodash: str, primary_doc: str) -> str:
    """Fetch Form 4 XML document from SEC archives.

    NOTE: `primaryDocument` in the submissions JSON is the XSL-RENDERED path (e.g. 'xslF345X06/form4.xml'),
    which serves human-readable HTML — not parseable as XML. The RAW XML is the same basename at the accession
    root ('form4.xml'), so strip an 'xsl...' rendering prefix to get the machine-readable document."""
    doc = primary_doc
    if "/" in doc and doc.split("/")[0].lower().startswith("xsl"):
        doc = doc.split("/")[-1]
    url = f"{ARCHIVES_BASE}/{int(cik)}/{accession_nodash}/{doc}"
    time.sleep(_SEC_SLEEP)
    r = requests.get(url, headers=_DATA_HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


# ---------------------------------------------------------------------------
# CIK lookup
# ---------------------------------------------------------------------------

def _get_cik(symbol: str) -> str | None:
    """Return zero-padded 10-digit CIK for symbol, or None if not found."""
    try:
        return ticker_to_cik(symbol)
    except Exception as e:
        log.warning("_get_cik(%s) failed: %s", symbol, e)
        return None


# ---------------------------------------------------------------------------
# Form 4 XML parsing
# ---------------------------------------------------------------------------

def _parse_form4_xml(xml_content: str) -> list[dict]:
    """
    Pure function. Parse Form 4 XML and return list of transaction dicts.
    Extracts nonDerivativeTransaction elements only.
    Returns [] on parse errors.
    """
    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as e:
        log.warning("Form 4 XML parse error: %s", e)
        return []

    ns = ""
    # Strip namespace prefix if present
    tag = root.tag
    if tag.startswith("{"):
        ns = tag[: tag.index("}") + 1]

    def find(elem, path: str):
        return elem.find(ns + path)

    def findtext(elem, path: str, default: str = "") -> str:
        parts = path.split("/")
        cur = elem
        for p in parts:
            cur = cur.find(ns + p) if cur is not None else None
        return (cur.text or "").strip() if cur is not None else default

    # Issuer / filer metadata
    issuer_name = findtext(root, "issuer/issuerName")
    owner_name = findtext(root, "reportingOwner/reportingOwnerId/rptOwnerName")

    # Relationship flags
    rel = find(root, "reportingOwner/reportingOwnerRelationship")
    is_officer = findtext(rel, "isOfficer") == "1" if rel is not None else False
    is_director = findtext(rel, "isDirector") == "1" if rel is not None else False
    is_ten_pct = findtext(rel, "isTenPercentOwner") == "1" if rel is not None else False

    if is_officer:
        filer_role = "officer"
    elif is_director:
        filer_role = "director"
    elif is_ten_pct:
        filer_role = "10pct_owner"
    else:
        filer_role = "other"

    transactions = []
    for txn in root.findall(ns + "nonDerivativeTable/" + ns + "nonDerivativeTransaction"):
        try:
            txn_date = findtext(txn, "transactionDate/value")
            shares_str = findtext(txn, "transactionAmounts/transactionShares/value")
            price_str = findtext(txn, "transactionAmounts/transactionPricePerShare/value")
            code_str = findtext(txn, "transactionAmounts/transactionAcquiredDisposedCode/value")

            shares = float(shares_str) if shares_str else None
            price = float(price_str) if price_str else None
            value_usd = (shares * price) if (shares is not None and price is not None) else None

            # Map A/D code to P/S
            if code_str == "A":
                txn_type = "P"
            elif code_str == "D":
                txn_type = "S"
            else:
                txn_type = code_str or "?"

            transactions.append({
                "filer_name": owner_name,
                "filer_role": filer_role,
                "transaction_date": txn_date,
                "transaction_type": txn_type,
                "shares": shares,
                "price_per_share": price,
                "value_usd": value_usd,
            })
        except Exception as e:
            log.debug("Form 4 transaction parse error: %s", e)
            continue

    return transactions


# ---------------------------------------------------------------------------
# Form 4 fetch for a symbol
# ---------------------------------------------------------------------------

def fetch_form4_filings(
    symbol: str,
    cik: str,
    lookback_days: int = 180,
) -> list[dict]:
    """
    Fetch recent Form 4 filings for symbol/CIK from SEC EDGAR.
    Returns list of transaction dicts matching insider_transactions schema.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).date().isoformat()

    try:
        data = _fetch_submission_json(cik)
    except Exception as e:
        log.warning("fetch_form4_filings(%s) submission fetch failed: %s", symbol, e)
        return []

    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    accession_numbers = recent.get("accessionNumber", [])
    primary_docs = recent.get("primaryDocument", [])
    filing_dates = recent.get("filingDate", [])

    transactions: list[dict] = []

    for form, acc, doc, filed in zip(forms, accession_numbers, primary_docs, filing_dates):
        if form != "4":
            continue
        if filed < cutoff:
            # Submissions are in reverse chronological order; stop when too old
            break

        accession_nodash = acc.replace("-", "")

        try:
            xml_text = _fetch_form4_xml(cik, accession_nodash, doc)
        except Exception as e:
            log.debug("fetch_form4_filings(%s) XML fetch failed acc=%s: %s", symbol, acc, e)
            continue

        txns = _parse_form4_xml(xml_text)
        for t in txns:
            t.update({
                "symbol": symbol,
                "cik": cik,
                "filed_at": filed,
                "accession_number": acc,
                "form_type": "4",
            })
        transactions.extend(txns)

    return transactions


# ---------------------------------------------------------------------------
# 13F institutional ownership (best-effort)
# ---------------------------------------------------------------------------

def fetch_13f_holders(symbol: str, cik: str) -> list[dict]:
    """
    Best-effort fetch of recent 13F institutional holders mentioning this symbol.
    Uses EDGAR full-text search. Returns [] if unavailable — 13F is supplementary.

    NOTE: EDGAR does not offer a "who holds this stock" API directly. This
    searches for 13F-HR filings that mention the ticker in their content.
    Results are approximate and may miss or duplicate entries.
    """
    try:
        ninety_days_ago = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()
        url = (
            "https://efts.sec.gov/LATEST/search-index"
            f"?q=%22{symbol}%22&forms=13F-HR"
            f"&dateRange=custom&startdt={ninety_days_ago}"
        )
        time.sleep(_SEC_SLEEP)
        r = requests.get(url, headers=_DATA_HEADERS, timeout=20)
        if r.status_code != 200:
            return []

        data = r.json()
        hits = data.get("hits", {}).get("hits", [])

        results = []
        for hit in hits[:20]:
            src = hit.get("_source", {})
            results.append({
                "institution_name": src.get("entity_name") or src.get("display_names", [""])[0],
                "institution_cik": src.get("file_num", ""),
                "shares": None,
                "period_date": src.get("period_of_report", ""),
                "filing_date": src.get("file_date", ""),
            })
        return results
    except Exception as e:
        log.debug("fetch_13f_holders(%s) failed: %s", symbol, e)
        return []


# ---------------------------------------------------------------------------
# Signal aggregation
# ---------------------------------------------------------------------------

def compute_insider_signal(symbol: str, conn) -> dict:
    """
    Aggregate insider_transactions rows into a signal dict.
    Reads from DB, never raises.
    """
    cutoff_90 = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()
    cutoff_180 = (datetime.now(timezone.utc) - timedelta(days=180)).date().isoformat()

    def _agg(cutoff: str) -> dict:
        rows = conn.execute(
            text("""
                SELECT transaction_type, filer_role, value_usd, shares
                FROM insider_transactions
                WHERE symbol = :sym
                  AND transaction_date >= :cutoff
                  AND transaction_date IS NOT NULL
            """),
            {"sym": symbol, "cutoff": cutoff},
        ).fetchall()
        net_buy_usd = 0.0
        exec_buy = exec_sell = dir_buy = 0
        for r in rows:
            txn_type = (r.transaction_type or "").upper()
            role = (r.filer_role or "").lower()
            val = float(r.value_usd or 0)
            if txn_type == "P":
                net_buy_usd += val
                if role == "officer":
                    exec_buy += 1
                elif role == "director":
                    dir_buy += 1
            elif txn_type == "S":
                net_buy_usd -= val
                if role == "officer":
                    exec_sell += 1
        return {
            "net_buy_usd": net_buy_usd,
            "exec_buy": exec_buy,
            "exec_sell": exec_sell,
            "dir_buy": dir_buy,
        }

    agg90 = _agg(cutoff_90)
    agg180 = _agg(cutoff_180)

    result = {
        "net_buy_90d_usd": agg90["net_buy_usd"],
        "net_buy_180d_usd": agg180["net_buy_usd"],
        "exec_buy_count": agg90["exec_buy"],
        "exec_sell_count": agg90["exec_sell"],
        "director_buy_count": agg90["dir_buy"],
        "major_holder_entry": False,
        "major_holder_exit": False,
    }

    # Phase 4 depth signals
    if INSIDER_DEPTH_ENABLED:
        depth = compute_insider_depth(symbol, conn)
        result.update(depth)

    return result


def compute_insider_depth(symbol: str, conn) -> dict:
    """
    Compute Phase 4 depth signals: cluster buys, trade size context, buy/sell ratio.
    Returns dict with cluster_buy_flag, cluster_buy_count, avg_buy_value, etc.
    """
    depth: dict = {}
    try:
        cutoff_90 = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()

        # --- Cluster buy detection ---
        # Find unique filer_names that bought within CLUSTER_WINDOW_DAYS of each other
        buys = conn.execute(text("""
            SELECT DISTINCT filer_name, transaction_date
            FROM insider_transactions
            WHERE symbol = :sym
              AND transaction_type = 'P'
              AND transaction_date >= :cutoff
            ORDER BY transaction_date DESC
        """), {"sym": symbol, "cutoff": cutoff_90}).fetchall()

        cluster_count = 0
        cluster_window = INSIDER_CLUSTER_WINDOW_DAYS
        if len(buys) >= 2:
            # Group by windows: check if N+ unique filers bought within window
            from collections import defaultdict
            filer_dates: dict[str, str] = {}
            for b in buys:
                name = str(b[0])
                date_str = str(b[1])[:10]
                if name not in filer_dates:
                    filer_dates[name] = date_str

            # Check all pairs of filers for proximity
            filers = list(filer_dates.items())
            if len(filers) >= INSIDER_CLUSTER_MIN_BUYERS:
                dates_parsed = []
                for name, d in filers:
                    try:
                        dates_parsed.append(datetime.strptime(d, "%Y-%m-%d"))
                    except (ValueError, TypeError):
                        pass
                if dates_parsed:
                    dates_parsed.sort()
                    # Sliding window: count max unique buyers within window
                    max_in_window = 1
                    for i in range(len(dates_parsed)):
                        count_in_window = 1
                        for j in range(i + 1, len(dates_parsed)):
                            if (dates_parsed[j] - dates_parsed[i]).days <= cluster_window:
                                count_in_window += 1
                            else:
                                break
                        max_in_window = max(max_in_window, count_in_window)
                    cluster_count = max_in_window

        depth["cluster_buy_flag"] = cluster_count >= INSIDER_CLUSTER_MIN_BUYERS
        depth["cluster_buy_count"] = cluster_count
        depth["cluster_buy_window_days"] = cluster_window if depth["cluster_buy_flag"] else None

        # --- Trade size context ---
        buy_values = conn.execute(text("""
            SELECT value_usd FROM insider_transactions
            WHERE symbol = :sym AND transaction_type = 'P'
              AND transaction_date >= :cutoff AND value_usd IS NOT NULL AND value_usd > 0
        """), {"sym": symbol, "cutoff": cutoff_90}).fetchall()

        sell_values = conn.execute(text("""
            SELECT value_usd FROM insider_transactions
            WHERE symbol = :sym AND transaction_type = 'S'
              AND transaction_date >= :cutoff AND value_usd IS NOT NULL AND value_usd > 0
        """), {"sym": symbol, "cutoff": cutoff_90}).fetchall()

        buy_vals = [float(r[0]) for r in buy_values]
        sell_vals = [float(r[0]) for r in sell_values]

        depth["avg_buy_value_usd"] = round(sum(buy_vals) / len(buy_vals), 2) if buy_vals else None
        depth["max_buy_value_usd"] = round(max(buy_vals), 2) if buy_vals else None

        # Buy/sell ratio by value
        total_buy = sum(buy_vals)
        total_sell = sum(sell_vals)
        if total_sell > 0:
            depth["buy_sell_ratio"] = round(total_buy / total_sell, 3)
        elif total_buy > 0:
            depth["buy_sell_ratio"] = 999.0  # all buying, no selling
        else:
            depth["buy_sell_ratio"] = None

    except Exception as e:
        log.debug("compute_insider_depth(%s) failed: %s", symbol, e)

    return depth


def fetch_short_interest_for_signal(symbol: str) -> dict:
    """Fetch short interest from market_data and return fields for insider_signals."""
    result: dict = {"short_interest_pct": None, "short_interest_trend": None}
    if not INSIDER_DEPTH_ENABLED:
        return result
    try:
        from ..data.market_data import fetch_short_interest_signal
        si = fetch_short_interest_signal(symbol, "us")
        if si:
            result["short_interest_pct"] = si.get("short_interest_pct")
            result["short_interest_trend"] = si.get("trend")
    except Exception as e:
        log.debug("fetch_short_interest_for_signal(%s) failed: %s", symbol, e)
    return result


# ---------------------------------------------------------------------------
# DB upsert helpers
# ---------------------------------------------------------------------------

def _upsert_transactions(conn, transactions: list[dict]) -> int:
    """Upsert raw Form 4 transactions. Returns count inserted."""
    inserted = 0
    for t in transactions:
        try:
            conn.execute(
                text("""
                    INSERT INTO insider_transactions
                        (symbol, cik, filer_name, filer_role, transaction_date,
                         transaction_type, shares, price_per_share, value_usd,
                         form_type, filed_at, accession_number)
                    VALUES
                        (:symbol, :cik, :filer_name, :filer_role, :transaction_date,
                         :transaction_type, :shares, :price_per_share, :value_usd,
                         :form_type, :filed_at, :accession_number)
                    ON CONFLICT(symbol, accession_number, filer_name, transaction_date)
                    DO NOTHING
                """),
                {
                    "symbol": t.get("symbol"),
                    "cik": t.get("cik"),
                    "filer_name": t.get("filer_name"),
                    "filer_role": t.get("filer_role"),
                    "transaction_date": t.get("transaction_date"),
                    "transaction_type": t.get("transaction_type"),
                    "shares": t.get("shares"),
                    "price_per_share": t.get("price_per_share"),
                    "value_usd": t.get("value_usd"),
                    "form_type": t.get("form_type", "4"),
                    "filed_at": t.get("filed_at"),
                    "accession_number": t.get("accession_number"),
                },
            )
            inserted += 1
        except Exception as e:
            log.debug("_upsert_transactions row failed: %s", e)
    return inserted


def _upsert_signal(conn, symbol: str, region: str, signal: dict, run_ts: str) -> None:
    """Upsert aggregated insider signal row."""
    conn.execute(
        text("""
            INSERT INTO insider_signals
                (symbol, region, run_ts, net_buy_90d_usd, net_buy_180d_usd,
                 exec_buy_count, exec_sell_count, director_buy_count,
                 major_holder_entry, major_holder_exit, signals_json,
                 cluster_buy_flag, cluster_buy_count, cluster_buy_window_days,
                 avg_buy_value_usd, max_buy_value_usd, buy_sell_ratio,
                 short_interest_pct, short_interest_trend)
            VALUES
                (:symbol, :region, :run_ts, :net_buy_90d_usd, :net_buy_180d_usd,
                 :exec_buy_count, :exec_sell_count, :director_buy_count,
                 :major_holder_entry, :major_holder_exit, :signals_json,
                 :cluster_buy_flag, :cluster_buy_count, :cluster_buy_window_days,
                 :avg_buy_value_usd, :max_buy_value_usd, :buy_sell_ratio,
                 :short_interest_pct, :short_interest_trend)
            ON CONFLICT(symbol, run_ts) DO UPDATE SET
                net_buy_90d_usd    = excluded.net_buy_90d_usd,
                net_buy_180d_usd   = excluded.net_buy_180d_usd,
                exec_buy_count     = excluded.exec_buy_count,
                exec_sell_count    = excluded.exec_sell_count,
                director_buy_count = excluded.director_buy_count,
                major_holder_entry = excluded.major_holder_entry,
                major_holder_exit  = excluded.major_holder_exit,
                signals_json       = excluded.signals_json,
                cluster_buy_flag   = excluded.cluster_buy_flag,
                cluster_buy_count  = excluded.cluster_buy_count,
                cluster_buy_window_days = excluded.cluster_buy_window_days,
                avg_buy_value_usd  = excluded.avg_buy_value_usd,
                max_buy_value_usd  = excluded.max_buy_value_usd,
                buy_sell_ratio     = excluded.buy_sell_ratio,
                short_interest_pct = excluded.short_interest_pct,
                short_interest_trend = excluded.short_interest_trend
        """),
        {
            "symbol": symbol,
            "region": region,
            "run_ts": run_ts,
            "net_buy_90d_usd": signal.get("net_buy_90d_usd"),
            "net_buy_180d_usd": signal.get("net_buy_180d_usd"),
            "exec_buy_count": signal.get("exec_buy_count"),
            "exec_sell_count": signal.get("exec_sell_count"),
            "director_buy_count": signal.get("director_buy_count"),
            "major_holder_entry": bool(signal.get("major_holder_entry")),
            "major_holder_exit": bool(signal.get("major_holder_exit")),
            "signals_json": json.dumps(signal),
            # Phase Q (2026-05) — was `1 if … else 0` which produces an
            # int. The column is BOOLEAN (per migration v20260329_0066),
            # so Postgres raises DatatypeMismatch. Cast to bool to match
            # the column type — same pattern as the major_holder_entry /
            # major_holder_exit lines above.
            "cluster_buy_flag": bool(signal.get("cluster_buy_flag")),
            "cluster_buy_count": signal.get("cluster_buy_count"),
            "cluster_buy_window_days": signal.get("cluster_buy_window_days"),
            "avg_buy_value_usd": signal.get("avg_buy_value_usd"),
            "max_buy_value_usd": signal.get("max_buy_value_usd"),
            "buy_sell_ratio": signal.get("buy_sell_ratio"),
            "short_interest_pct": signal.get("short_interest_pct"),
            "short_interest_trend": signal.get("short_interest_trend"),
        },
    )


# ---------------------------------------------------------------------------
# Public batch entry point
# ---------------------------------------------------------------------------

def run_insider_refresh(symbols: list[str], region: str = "us") -> dict:
    """
    Batch entry point. Fetch Form 4 filings for each symbol and compute signals.
    Returns {"ok": bool, "count": N, "errors": M}. Never raises.
    """
    if not INSIDER_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    eng = get_engine()
    success = 0
    errors = 0
    run_ts = datetime.now(timezone.utc).isoformat()

    for symbol in symbols:
        try:
            cik = _get_cik(symbol)
            if not cik:
                log.debug("run_insider_refresh: no CIK for %s, skipping", symbol)
                continue

            transactions = fetch_form4_filings(
                symbol=symbol,
                cik=cik,
                lookback_days=INSIDER_LOOKBACK_DAYS,
            )

            with eng.connect() as conn:
                if transactions:
                    _upsert_transactions(conn, transactions)

                signal = compute_insider_signal(symbol, conn)

                # Phase 4: merge short interest data
                if INSIDER_DEPTH_ENABLED:
                    try:
                        si = fetch_short_interest_for_signal(symbol)
                        signal.update(si)
                    except Exception as e:
                        log.debug("short interest fetch failed for %s: %s", symbol, e)

                _upsert_signal(conn, symbol, region, signal, run_ts)
                conn.commit()
                # Track freshness
                try:
                    from .symbol_priority import mark_refreshed
                    mark_refreshed(symbol, "insider", region)
                except Exception:
                    pass

            success += 1
            log.debug("run_insider_refresh: %s done txns=%d", symbol, len(transactions))

        except Exception as e:
            log.warning("run_insider_refresh(%s) failed: %s", symbol, e)
            errors += 1

    return {"ok": True, "count": success, "errors": errors}


# ---------------------------------------------------------------------------
# Per-symbol fetch for analyst integration
# ---------------------------------------------------------------------------

def fetch_insider_signals(symbol: str) -> dict | None:
    """
    Return the latest insider_signals row for symbol.
    Returns None if no data. Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT symbol, region, run_ts,
                           net_buy_90d_usd, net_buy_180d_usd,
                           exec_buy_count, exec_sell_count,
                           director_buy_count, major_holder_entry,
                           major_holder_exit, signals_json,
                           cluster_buy_flag, cluster_buy_count,
                           cluster_buy_window_days,
                           avg_buy_value_usd, max_buy_value_usd,
                           buy_sell_ratio, short_interest_pct,
                           short_interest_trend
                    FROM insider_signals
                    WHERE symbol = :sym
                    ORDER BY run_ts DESC
                    LIMIT 1
                """),
                {"sym": symbol},
            ).fetchone()
        if row is None:
            return None
        return dict(row._mapping)
    except Exception as e:
        log.warning("fetch_insider_signals(%s) failed: %s", symbol, e)
        return None
