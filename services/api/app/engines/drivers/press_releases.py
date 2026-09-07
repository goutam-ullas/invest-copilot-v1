"""Earnings press releases from EDGAR: 8-K item 2.02, exhibit 99.1 (decision 3).

Free, official, and the one document every US filer publishes each quarter
with its headline KPIs. The submissions feed lists a company's filings with
their items; an 8-K whose items include 2.02 (Results of Operations) carries
the release as exhibit 99.1. The filing index names the exhibit; we fetch it,
strip the HTML to text, and cache it in `driver_source_docs` so the extractor
reads from the cache and never refetches.

EDGAR asks for a descriptive User-Agent and no more than ~10 requests/s; the
existing `sec_gov` client carries the header, and this module sleeps between
requests.
"""
from __future__ import annotations

import html
import json
import logging
import re
import time
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

SOURCE = "edgar_8k_ex99"
_SLEEP = 0.25
_MAX_CHARS = 120_000


def _strip_html(raw: str) -> str:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h[1-6]>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", " | ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = s.replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def _is_ex99(item: dict) -> bool:
    name = str(item.get("name") or "").lower()
    if not name.endswith((".htm", ".html")):
        return False
    return bool(re.search(r"ex[-_]?99|exhibit99|99\.?1", name))


def exhibit_by_type(index_html: str, ex_type: str) -> str | None:
    """The document filename whose Type column starts with `ex_type` on an EDGAR
    filing-index page. Rows look like: <td>1</td><td>PRESS RELEASE</td>
    <td><a href="/Archives/.../q2fy27pr.htm">q2fy27pr.htm</a></td><td>EX-99.1</td>."""
    for row in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", index_html or ""):
        cells = [re.sub(r"<[^>]+>", " ", c).strip() for c in re.findall(r"(?is)<td[^>]*>(.*?)</td>", row)]
        if not cells or not any(c.upper().startswith(ex_type.upper()) for c in cells):
            continue
        m = re.search(r'href="[^"]*/([^/"]+\.html?)"', row, re.I)
        if m:
            return m.group(1)
    return None


def list_earnings_8ks(symbol: str, max_n: int = 8, *, submissions=None) -> list[dict]:
    """The company's recent 8-Ks whose items include 2.02, newest first:
    [{accession, filed, primary, items, cik}]. `submissions` is injectable."""
    from ...integrations.sec_gov import fetch_company_submissions, ticker_to_cik
    cik = ticker_to_cik(symbol)
    if not cik:
        return []
    data = submissions if submissions is not None else fetch_company_submissions(cik)
    recent = (data.get("filings") or {}).get("recent") or {}
    out = []
    for form, acc, doc, filed, items in zip(recent.get("form", []), recent.get("accessionNumber", []),
                                            recent.get("primaryDocument", []), recent.get("filingDate", []),
                                            recent.get("items", []) or [""] * len(recent.get("form", []))):
        if form != "8-K" or "2.02" not in str(items or ""):
            continue
        out.append({"accession": acc, "accession_nodash": acc.replace("-", ""), "filed": filed,
                    "primary": doc, "items": items, "cik": str(int(cik))})
        if len(out) >= max_n:
            break
    return out


# Material 8-Ks: the items that change a read without a print. 2.02 (results)
# is the earnings path above; 9.01 alone is an exhibit list. NVIDIA's Hugging
# Face agreement was an 8.01; its SB Energy campus a 1.01/2.03.
MATERIAL_ITEMS = {"1.01", "1.02", "2.01", "2.03", "2.05", "2.06", "5.02", "7.01", "8.01"}
MATERIAL_SOURCE = "edgar_8k_material"


def list_material_8ks(symbol: str, max_n: int = 12, *, since: str | None = None, submissions=None) -> list[dict]:
    """The company's recent non-earnings 8-Ks with a material item, newest
    first: [{accession, filed, primary, items, cik}]. `since` (YYYY-MM-DD)
    bounds the look-back; `submissions` is injectable."""
    from ...integrations.sec_gov import fetch_company_submissions, ticker_to_cik
    cik = ticker_to_cik(symbol)
    if not cik:
        return []
    data = submissions if submissions is not None else fetch_company_submissions(cik)
    recent = (data.get("filings") or {}).get("recent") or {}
    out = []
    for form, acc, doc, filed, items in zip(recent.get("form", []), recent.get("accessionNumber", []),
                                            recent.get("primaryDocument", []), recent.get("filingDate", []),
                                            recent.get("items", []) or [""] * len(recent.get("form", []))):
        if form != "8-K":
            continue
        if since and str(filed) < since:
            continue
        found = {t.strip() for t in str(items or "").split(",") if t.strip()}
        if "2.02" in found or not (found & MATERIAL_ITEMS):
            continue
        out.append({"accession": acc, "accession_nodash": acc.replace("-", ""), "filed": filed,
                    "primary": doc, "items": ",".join(sorted(found)), "cik": str(int(cik))})
        if len(out) >= max_n:
            break
    return out


def fetch_8k_body(filing: dict, *, get=None) -> dict | None:
    """The 8-K's own text (its items), plus the EX-99.1 press release when one
    is attached. `get(url) -> str` is injectable."""
    from ...integrations.sec_gov import ARCHIVES_BASE, download_filing_html
    get = get or download_filing_html
    base = f"{ARCHIVES_BASE}/{filing['cik']}/{filing['accession_nodash']}"
    url = f"{base}/{filing['primary']}"
    try:
        raw = get(url)
    except Exception as e:
        log.warning("edgar 8-K %s: %s", filing.get("accession"), e)
        return None
    txt = _strip_html(raw)
    i = txt.find("Item ")
    body = txt[i:] if i >= 0 else txt
    j = body.find("SIGNATURE")
    if j > 200:
        body = body[:j]
    parts = [body.strip()[:_MAX_CHARS]]
    try:
        ex = fetch_exhibit_99(filing, get=get)
    except Exception:
        ex = None
    if ex and ex.get("content"):
        parts.append("EXHIBIT 99.1\n" + ex["content"][: max(0, _MAX_CHARS - len(parts[0]))])
    content = "\n\n".join(parts)
    if len(content) < 200:
        return None
    return {"symbol": None, "source": MATERIAL_SOURCE, "source_ref": filing["accession"], "published_at": filing["filed"],
            "url": url, "title": f"8-K items {filing.get('items') or ''} filed {filing['filed']}", "content": content}


def refresh_material_8ks(symbol: str, conn, region: str = "us", max_n: int = 12, *, since_days: int = 400,
                         submissions=None, get=None) -> dict[str, Any]:
    """Fetch and cache the material 8-Ks not already cached. Never raises.
    Zero LLM spend; a few EDGAR requests per new filing."""
    from datetime import date, timedelta
    sym = symbol.upper()
    try:
        since = (date.today() - timedelta(days=since_days)).isoformat()
        have = {d["source_ref"] for d in cached_docs(conn, sym, source=MATERIAL_SOURCE, region=region, limit=100)}
        filings = list_material_8ks(sym, max_n=max_n, since=since, submissions=submissions)
        fetched = []
        for f in filings:
            if f["accession"] in have:
                continue
            time.sleep(_SLEEP)
            d = fetch_8k_body(f, get=get)
            if d:
                d["symbol"] = sym
                fetched.append(d)
        n = cache_docs(conn, sym, fetched, region) if fetched else 0
        return {"ok": True, "symbol": sym, "listed": len(filings), "already_cached": len(have & {f["accession"] for f in filings}),
                "fetched": len(fetched), "cached": n}
    except Exception as e:
        log.warning("refresh_material_8ks(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}


def fetch_exhibit_99(filing: dict, *, get=None) -> dict | None:
    """The EX-99.1 text for one filing, or None. `get(url) -> str` is injectable."""
    from ...integrations.sec_gov import ARCHIVES_BASE, download_filing_html
    get = get or download_filing_html
    base = f"{ARCHIVES_BASE}/{filing['cik']}/{filing['accession_nodash']}"
    try:
        idx = json.loads(get(f"{base}/index.json"))
    except Exception as e:
        log.warning("edgar index %s: %s", filing.get("accession"), e)
        return None
    items = (idx.get("directory") or {}).get("item") or []
    # The filing index PAGE carries the exhibit TYPE per document (EX-99.1);
    # filenames do not always say so (NVDA's is q2fy27pr.htm). Prefer the type.
    name = None
    try:
        time.sleep(_SLEEP)
        page = get(f"{base}/{filing['accession']}-index.html")
        name = exhibit_by_type(page, "EX-99.1") or exhibit_by_type(page, "EX-99")
    except Exception as e:
        log.debug("edgar index page %s: %s", filing.get("accession"), e)
    if not name:
        ex = [i for i in items if _is_ex99(i)]
        if not ex:
            return None
        ex.sort(key=lambda i: str(i.get("name")))
        name = ex[0]["name"]
    time.sleep(_SLEEP)
    try:
        raw = get(f"{base}/{name}")
    except Exception as e:
        log.warning("edgar exhibit %s/%s: %s", filing.get("accession"), name, e)
        return None
    txt = _strip_html(raw)[:_MAX_CHARS]
    if len(txt) < 500:
        return None
    return {"symbol": None, "source": SOURCE, "source_ref": filing["accession"], "published_at": filing["filed"],
            "url": f"{base}/{name}", "title": f"8-K exhibit 99.1 filed {filing['filed']}", "content": txt}


def cache_docs(conn, symbol: str, docs: list[dict], region: str = "us") -> int:
    n = 0
    for d in docs:
        try:
            with conn.begin_nested():
                if conn.engine.dialect.name == "sqlite":
                    sql = """INSERT OR IGNORE INTO driver_source_docs (symbol, region, source, source_ref, published_at, url, title, content)
                             VALUES (:symbol, :region, :source, :source_ref, :published_at, :url, :title, :content)"""
                else:
                    sql = """INSERT INTO driver_source_docs (symbol, region, source, source_ref, published_at, url, title, content)
                             VALUES (:symbol, :region, :source, :source_ref, :published_at, :url, :title, :content)
                             ON CONFLICT (symbol, region, source, source_ref) DO NOTHING"""
                conn.execute(text(sql), {"symbol": symbol.upper(), "region": region, "source": d["source"],
                                         "source_ref": d["source_ref"], "published_at": d.get("published_at"),
                                         "url": d.get("url"), "title": d.get("title"), "content": d["content"]})
            n += 1
        except Exception as e:
            log.warning("cache_docs %s/%s: %s", symbol, d.get("source_ref"), e)
    conn.commit()
    return n


def cached_docs(conn, symbol: str, source: str = SOURCE, region: str = "us", limit: int = 12) -> list[dict]:
    rows = conn.execute(text("""
        SELECT source, source_ref, published_at, url, title, content FROM driver_source_docs
        WHERE symbol = :s AND region = :r AND source = :src ORDER BY published_at DESC LIMIT :n"""),
        {"s": symbol.upper(), "r": region, "src": source, "n": limit}).fetchall()
    return [{"source": r[0], "source_ref": r[1], "published_at": r[2], "url": r[3], "title": r[4], "content": r[5]}
            for r in rows]


def refresh_press_releases(symbol: str, conn, region: str = "us", max_n: int = 8, *, submissions=None, get=None) -> dict[str, Any]:
    """Fetch and cache the last `max_n` earnings releases not already cached.
    Never raises. Zero LLM spend; a handful of EDGAR requests."""
    sym = symbol.upper()
    try:
        have = {d["source_ref"] for d in cached_docs(conn, sym, region=region, limit=50)}
        filings = list_earnings_8ks(sym, max_n=max_n, submissions=submissions)
        fetched = []
        for f in filings:
            if f["accession"] in have:
                continue
            time.sleep(_SLEEP)
            d = fetch_exhibit_99(f, get=get)
            if d:
                d["symbol"] = sym
                fetched.append(d)
        n = cache_docs(conn, sym, fetched, region) if fetched else 0
        return {"ok": True, "symbol": sym, "listed": len(filings), "already_cached": len(have & {f["accession"] for f in filings}),
                "fetched": len(fetched), "cached": n}
    except Exception as e:
        log.warning("refresh_press_releases(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}
