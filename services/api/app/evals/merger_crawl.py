# app/evals/merger_crawl.py
"""SEC-EDGAR merger crawl — build the PIT deal database that gates the merger-arb pod (`merger_pod.py`).

The 2026-07-27 feasibility spike proved the family orthogonal (clean cash book corr_to_SPY 0.033) but could only
find 20 recent cash deals in `news_events` — no 2008/2020 break-tail, untestable. This crawl builds the deep 2001+
deal database it needs, all $0 (EDGAR is free; sharadar already licensed for prices).

DESIGN (deterministic enumeration + a cheap Haiku terms-extract, mirroring the spike's $0.74 pass):
  1. ENUMERATE — the quarterly `full-index/{YYYY}/QTR{q}/master.idx` (pipe-delimited, one flat file per quarter, no
     rate/pagination limits) filtered to the merger-proxy forms: PREM14A (preliminary merger proxy — earliest terms
     disclosure, so deals that later BREAK are in the set), DEFM14A (definitive merger proxy), SC 14D9 (target's
     tender-offer recommendation, filed early). EDGAR full-text/index covers 2001+.
  2. RESOLVE + FILTER — filer CIK -> ticker (SEC company_tickers map), keep only targets that exist in
     sharadar_tickers (i.e. have survivorship-free prices). DEDUPE to ONE deal per (target, ~announce window):
     PREM14A + DEFM14A for the same deal collapse to the earliest filing.
  3. EXTRACT — fetch the earliest filing's text, Haiku-extract {is_cash, acquirer, per-share offer, consideration
     type, agreement date} from a bounded window around the consideration language. Cheap (one call per DEAL, not
     per filing).
  4. WRITE — upsert into `merger_arb_deals` (owned by merger_pod). Outcome (status / close_or_break_date) is filled
     DETERMINISTICALLY afterward by `merger_pod.resolve_outcomes` from sharadar delisting + price convergence — no
     extra crawl.

RESUMABLE (SEC-rate-limited, hours over 2001+): every processed accession is logged in `merger_crawl_log`; a re-run
with --skip-covered skips them, so the crawl can be chunked / restarted. Runs DETACHED on the Fly worker (co-located
with Neon). Reads/writes prod data; NEVER trades or moves money.

    python -m app.evals.merger_crawl smoke                         # 1 recent quarter, ~few deals, prints (1 Haiku)
    python -m app.evals.merger_crawl crawl --year 2020             # one year -> merger_arb_deals
    python -m app.evals.merger_crawl crawl --start-year 2001 --end-year 2026 --skip-covered   # full (detached)
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import time
from datetime import date, datetime, timedelta

import requests
from sqlalchemy import text

from app.integrations.sec_gov import SEC_HEADERS, cik_to_ticker
from .merger_pod import ensure_deals_table

log = logging.getLogger(__name__)

FULL_INDEX = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/master.idx"
ARCHIVES = "https://www.sec.gov/Archives/"
WANT_FORMS = {"PREM14A", "DEFM14A", "SC 14D9"}
SAME_DEAL_WINDOW_DAYS = 365      # filings of one CIK within this window collapse to a single deal (earliest)
ANNOUNCE_MAX_LEAD_DAYS = 220     # a Haiku-extracted agreement date this far before the filing is plausible; else clamp
FETCH_SLEEP = 0.15               # SEC politeness (10 req/s cap)
DOC_MAX_BYTES = 1_200_000        # cap the full-submission fetch (cover/summary + consideration language is early)
EXTRACT_MAX_CHARS = 8000         # bounded text sent to Haiku
HAIKU_MODEL = "claude-haiku-4-5"

# ---- 4A: this module is now the generalised crawler's FIRST CALLER ------------------------------
# The generic machinery (bounded window, coercions, resume log) lives in `edgar_event_crawl` and is
# used from there rather than duplicated here. The spec below is the whole of what makes this crawl
# "merger" rather than any other event type. `name="merger"` is load-bearing: it resolves the resume
# log to the EXISTING `merger_crawl_log`, so the 8,153 filings already processed stay covered and a
# re-run does not silently re-pay ~$30.
def _merger_spec():
    from . import edgar_event_crawl as _gen
    return _gen.EventSpec(
        name="merger",
        forms=WANT_FORMS,
        keywords=_KW_LITERALS,
        schema=_SCHEMA,
        system_prompt=("You extract merger-and-acquisition deal terms from SEC filing text. Return "
                       "ONLY the requested fields. Be precise about the per-share CASH price and "
                       "whether consideration is cash, stock, or mixed. If the filing is not about "
                       "the filer being acquired, set is_merger false."),
        writer=lambda conn, filing, terms: "written",
        dedupe_window_days=SAME_DEAL_WINDOW_DAYS,
        require_price_history=True,
        notes="the original crawl; 5,335 deals over 2000-2026",
    )


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
# literal keywords for a CHEAP str.find scan (regex over 1MB+ under the throttled worker CPU is the bottleneck)
_KW_LITERALS = ("per share", "in cash", "merger consideration", "$")


# ---------------------------------------------------------------------------
# resumability log (self-bootstrapping)
# ---------------------------------------------------------------------------

def _ensure_log(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS merger_crawl_log (
          accession   TEXT PRIMARY KEY,
          target_cik  TEXT,
          form        TEXT,
          status      TEXT,
          created_at  {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.commit()


def _covered(conn) -> set:
    try:
        return {r[0] for r in conn.execute(text("SELECT accession FROM merger_crawl_log")).fetchall()}
    except Exception:
        conn.rollback()
        return set()


def _log(conn, accession: str, cik: str, form: str, status: str) -> None:
    try:
        conn.execute(text(
            "INSERT INTO merger_crawl_log (accession, target_cik, form, status) VALUES (:a,:c,:f,:s) "
            "ON CONFLICT (accession) DO UPDATE SET status=:s"),
            {"a": accession, "c": cik, "f": form, "s": status})
    except Exception:
        conn.rollback()
        try:
            conn.execute(text("INSERT OR REPLACE INTO merger_crawl_log (accession, target_cik, form, status) "
                              "VALUES (:a,:c,:f,:s)"), {"a": accession, "c": cik, "f": form, "s": status})
        except Exception:
            conn.rollback()


# ---------------------------------------------------------------------------
# enumerate: quarterly master.idx -> merger-proxy filings
# ---------------------------------------------------------------------------

def _quarters(start_year: int, end_year: int):
    for y in range(start_year, end_year + 1):
        for q in (1, 2, 3, 4):
            yield y, q


def index_filings(year: int, q: int) -> list[dict]:
    """Merger-proxy filings in one quarter's master.idx: [{cik, company, form, date, accession, txt_url}]. []
    on any failure (e.g. a future quarter). Deterministic. Never raises."""
    url = FULL_INDEX.format(year=year, q=q)
    try:
        time.sleep(FETCH_SLEEP)
        r = requests.get(url, headers=SEC_HEADERS, timeout=45)
        if r.status_code != 200:
            return []
        lines = r.text.splitlines()
    except Exception as e:
        log.warning("index %s Q%s failed: %s", year, q, e)
        return []
    start = 0
    for i, ln in enumerate(lines):
        if ln.strip() and set(ln.strip()) == {"-"}:
            start = i + 1
            break
    out = []
    for ln in lines[start:]:
        parts = ln.split("|")
        if len(parts) != 5:
            continue
        cik, company, form, dt, fn = parts
        if form.strip() not in WANT_FORMS:
            continue
        acc = fn.rsplit("/", 1)[-1].replace(".txt", "")
        out.append({"cik": cik.strip().zfill(10), "company": company.strip(), "form": form.strip(),
                    "date": dt.strip(), "accession": acc, "txt_url": ARCHIVES + fn.strip()})
    return out


def _dedupe_to_deals(filings: list[dict]) -> list[dict]:
    """One deal per (CIK, ~announce window): sort a CIK's filings by date, start a new deal when the gap from the
    prior filing exceeds SAME_DEAL_WINDOW_DAYS. The deal is represented by its EARLIEST filing (closest to the
    announcement / earliest public terms). Returns the earliest-filing dicts."""
    by_cik: dict = {}
    for f in filings:
        by_cik.setdefault(f["cik"], []).append(f)
    deals = []
    for cik, fs in by_cik.items():
        fs.sort(key=lambda x: x["date"])
        cur = None
        last_dt = None
        for f in fs:
            try:
                d = date.fromisoformat(f["date"])
            except Exception:
                continue
            if cur is None or (last_dt and (d - last_dt).days > SAME_DEAL_WINDOW_DAYS):
                cur = f
                deals.append(cur)
            last_dt = d
    return deals


# ---------------------------------------------------------------------------
# extract: fetch the filing, Haiku-extract terms
# ---------------------------------------------------------------------------

def _fetch_text(url: str) -> str | None:
    try:
        time.sleep(FETCH_SLEEP)
        r = requests.get(url, headers=SEC_HEADERS, timeout=60, stream=True)
        if r.status_code != 200:
            return None
        raw = r.raw.read(DOC_MAX_BYTES, decode_content=True) or b""
        return raw.decode("utf-8", "ignore")
    except Exception as e:
        log.debug("fetch_text failed %s: %s", url, e)
        return None


def _extraction_window(raw_txt: str) -> str:
    """Bounded text for Haiku. DELEGATES to `edgar_event_crawl.extraction_window` (4A) — the slicing
    logic now has one implementation shared with every other event type, and the byte-for-byte
    equivalence of this call is asserted in `tests/test_edgar_event_crawl.py`."""
    from . import edgar_event_crawl as _gen
    return _gen.extraction_window(raw_txt, _KW_LITERALS, max_chars=EXTRACT_MAX_CHARS)


_SCHEMA = {
    "is_merger": "true if this filing is about the filer being acquired / merged (a real M&A deal); false otherwise",
    "target_name": "the company being acquired (the target)",
    "target_ticker": "the target's stock trading symbol / ticker as stated in the filing (e.g. the Nasdaq/NYSE "
                     "symbol its common stock trades under); null if not stated",
    "acquirer": "the acquiring company or financial sponsor; null if unclear",
    "offer_price_per_share": "the per-share CASH consideration to target holders, as a plain number (e.g. 25.0); "
                             "null if all-stock or not stated",
    "consideration_type": "one of exactly: cash, stock, mixed",
    "agreement_date": "the merger agreement / announcement date as YYYY-MM-DD; null if not stated",
}


def _as_bool(v) -> bool:
    """Haiku returns booleans as the STRINGS 'true'/'false' — 'false' is truthy in Python. Delegates
    to the shared coercion so a new event type cannot re-acquire this bug independently."""
    from . import edgar_event_crawl as _gen
    return _gen.as_bool(v)


def _clean(v):
    """Normalize Haiku's placeholder strings to None. Delegates to the shared coercion."""
    from . import edgar_event_crawl as _gen
    return _gen.clean(v)


def extract_terms(raw_txt: str, *, model: str = HAIKU_MODEL) -> dict | None:
    """Haiku-extract deal terms from the filing text. Returns the parsed dict or None on failure. Never raises."""
    from app.integrations.openai_llm import call_openai_json
    window = _extraction_window(raw_txt)
    if len(window) < 200:
        return None
    system = ("You extract merger-and-acquisition deal terms from SEC filing text. Return ONLY the requested "
              "fields. Be precise about the per-share CASH price and whether consideration is cash, stock, or "
              "mixed. If the filing is not about the filer being acquired, set is_merger false.")
    try:
        return call_openai_json(system, window, _SCHEMA, use_case="haiku_triage", model=model)
    except Exception as e:
        log.debug("extract_terms LLM failed: %s", e)
        return None


def _coerce_price(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if v > 0 else None
    m = re.search(r"\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group()) if m else None


def _bounded_announce(agreement_date, filing_date: str) -> str:
    """PIT-safe announce date: use the extracted agreement date only if it lands in [filing - lead, filing];
    otherwise fall back to the filing date (the terms are provably public by the filing date)."""
    try:
        fd = date.fromisoformat(filing_date)
    except Exception:
        return filing_date
    if agreement_date:
        try:
            ad = date.fromisoformat(str(agreement_date)[:10])
            if fd - timedelta(days=ANNOUNCE_MAX_LEAD_DAYS) <= ad <= fd:
                return ad.isoformat()
        except Exception:
            pass
    return fd.isoformat()


# ---------------------------------------------------------------------------
# write
# ---------------------------------------------------------------------------

_NAME_SUFFIX = re.compile(
    r"\b(INC|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|LLC|LP|PLC|HOLDINGS|HOLDING|GROUP|THE|CLASS|COMMON|"
    r"STOCK|NEW|COM|SA|NV|AG|ADR|ADS|TRUST|PARTNERS|ENTERPRISES|INTERNATIONAL|INDUSTRIES)\b")


def _norm_name(s: str) -> str:
    """Normalize a registrant name for cross-source matching: drop state/backslash suffixes ('\\VA\\', '/FL'),
    corp-form tokens, and punctuation. 'AMCOMP INC /FL' -> 'AMCOMP'; 'BEA SYSTEMS INC' -> 'BEA SYSTEMS'."""
    s = str(s).upper()
    s = re.sub(r"\\[^\\]*\\", " ", s)          # \VA\
    s = re.sub(r"/[A-Z]{2}/?", " ", s)          # /FL or /DE/
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = _NAME_SUFFIX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def load_sharadar_name_index(conn) -> dict:
    """{normalized_name: [(ticker, firstpricedate, lastpricedate)]} over ALL sharadar_tickers (survivorship-free,
    17k rows — trivial to hold). The reliable, delisted-inclusive target resolver: EDGAR's registrant name matches
    Sharadar's name almost exactly, and ticker reuse (CPS vs CPS1) is disambiguated by the price-near-announce
    check. Never raises."""
    idx: dict = {}
    try:
        rows = conn.execute(text(
            "SELECT ticker, name, CAST(firstpricedate AS text), CAST(lastpricedate AS text) "
            "FROM sharadar_tickers WHERE name IS NOT NULL AND ticker IS NOT NULL")).fetchall()
    except Exception:
        conn.rollback()
        return idx
    for tkr, name, fpd, lpd in rows:
        idx.setdefault(_norm_name(name), []).append((tkr, fpd, lpd))
    return idx


def resolve_target(conn, name_idx: dict, company: str, announce_date: str, *, extra=()) -> tuple[str | None, float | None]:
    """(sharadar_ticker, entry_price) for a target: normalized-name match against Sharadar (survivorship-free),
    disambiguated by a survivorship-free price within +/-75d of `announce_date`. Falls back to `extra` candidate
    tickers (Haiku's guess / SEC map) only if the name match yields nothing. None if untradeable. Never raises."""
    cands: list[str] = [t for (t, _f, _l) in name_idx.get(_norm_name(company), [])]
    for e in extra:
        e = (e or "").upper().strip().lstrip("$")
        if e and re.fullmatch(r"[A-Z][A-Z.\-]{0,6}", e) and e not in cands:
            cands.append(e)
    best, best_px, best_gap = None, None, 1e18
    for t in cands:
        px = _sharadar_price_near(conn, t, announce_date)
        if px is None:
            continue
        # prefer the candidate whose last price date sits AFTER announce (the target that actually delists post-deal)
        r = conn.execute(text("SELECT CAST(MAX(date) AS text) FROM sharadar_sep WHERE ticker=:t"), {"t": t}).fetchone()
        try:
            gap = abs((date.fromisoformat(str(r[0])[:10]) - date.fromisoformat(announce_date)).days) if r and r[0] else 1e17
        except Exception:
            gap = 1e17
        if gap < best_gap:
            best, best_px, best_gap = t, px, gap
    return best, best_px


def _sharadar_has_prices(conn, name_idx: dict, company: str, filing_date: str, extra=()) -> bool:
    """Cheap PRE-FILTER (before spending a Haiku call): does any name/ticker candidate have a price in a wide window
    around the filing? Skips untradeable filings without extraction. Never raises."""
    cands = [t for (t, _f, _l) in name_idx.get(_norm_name(company), [])]
    cands += [(e or "").upper().strip().lstrip("$") for e in extra if e]
    try:
        lo = (date.fromisoformat(filing_date) - timedelta(days=365)).isoformat()
        hi = (date.fromisoformat(filing_date) + timedelta(days=120)).isoformat()
    except Exception:
        return bool(cands)
    for t in cands:
        if not t:
            continue
        try:
            r = conn.execute(text("SELECT 1 FROM sharadar_sep WHERE ticker=:t AND date BETWEEN :lo AND :hi "
                                  "AND closeunadj>0 LIMIT 1"), {"t": t, "lo": lo, "hi": hi}).fetchone()
            if r:
                return True
        except Exception:
            conn.rollback()
    return False


def _sharadar_price_near(conn, ticker: str, announce_date: str, *, window_days: int = 75) -> float | None:
    """The target's raw close within +/- window_days of `announce_date` in sharadar_sep (survivorship-free, so a
    since-delisted target is still here). This is the SURVIVORSHIP-SAFE identity check: SEC's company_tickers.json
    is current-only and drops every completed (delisted) target, so we resolve the target from the filing text and
    confirm it here. None if no price in the window (wrong/reused ticker or an untradeable target -> drop). Never
    raises."""
    if not ticker:
        return None
    try:
        lo = (date.fromisoformat(announce_date) - timedelta(days=window_days)).isoformat()
        hi = (date.fromisoformat(announce_date) + timedelta(days=window_days)).isoformat()
        r = conn.execute(text(
            "SELECT closeunadj FROM sharadar_sep WHERE ticker=:t AND date BETWEEN :lo AND :hi AND closeunadj>0 "
            "ORDER BY ABS(julianday(date)-julianday(:a)) LIMIT 1"
            if conn.engine.dialect.name == "sqlite" else
            "SELECT closeunadj FROM sharadar_sep WHERE ticker=:t AND date BETWEEN :lo AND :hi AND closeunadj>0 "
            "ORDER BY ABS(date - CAST(:a AS date)) LIMIT 1"),
            {"t": ticker, "lo": lo, "hi": hi, "a": announce_date}).fetchone()
        return float(r[0]) if r else None
    except Exception:
        conn.rollback()
        return None


def _upsert_deal(conn, deal: dict) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    conn.execute(text("DELETE FROM merger_arb_deals WHERE target_symbol=:t AND announce_date=:a AND "
                      "(acquirer=:q OR (acquirer IS NULL AND :q IS NULL))"),
                 {"t": deal["target_symbol"], "a": deal["announce_date"], "q": deal.get("acquirer")})
    conn.execute(text(
        "INSERT INTO merger_arb_deals (target_symbol, target_cik, acquirer, announce_date, filing_date, "
        "offer_price, deal_type, source_form, source_accession, region) "
        "VALUES (:t,:cik,:q,:a,:fd,:o,:dt,:form,:acc,'us')"),
        {"t": deal["target_symbol"], "cik": deal.get("target_cik"), "q": deal.get("acquirer"),
         "a": deal["announce_date"], "fd": deal.get("filing_date"), "o": deal.get("offer_price"),
         "dt": deal.get("deal_type"), "form": deal.get("source_form"), "acc": deal.get("source_accession")})


def crawl(*, start_year: int, end_year: int, skip_covered: bool = True, resolve: bool = True,
          progress: str = "/tmp/merger_crawl.progress", limit: int | None = None) -> dict:
    """Full crawl over [start_year, end_year]: enumerate -> dedupe -> extract -> write. Resumable via
    merger_crawl_log. Fills outcomes at the end via merger_pod.resolve_outcomes. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    from . import merger_pod as mp

    eng = get_engine()
    stats = {"quarters": 0, "filings": 0, "deals_seen": 0, "extracted": 0, "cash": 0, "written": 0,
             "skipped_no_ticker": 0, "skipped_covered": 0, "skipped_not_merger": 0}
    with eng.connect() as conn:
        ensure_deals_table(conn)
        _ensure_log(conn)
        covered = _covered(conn) if skip_covered else set()
        name_idx = load_sharadar_name_index(conn)          # survivorship-free target resolver (in-memory)
    log.info("merger_crawl: sharadar name index = %d distinct normalized names", len(name_idx))

    # enumerate ALL wanted filings first, then dedupe to deals across the whole span
    all_filings: list[dict] = []
    for y, q in _quarters(start_year, end_year):
        fs = index_filings(y, q)
        all_filings.extend(fs)
        stats["quarters"] += 1
        stats["filings"] += len(fs)
    deals = _dedupe_to_deals(all_filings)
    stats["deals_seen"] = len(deals)
    deals.sort(key=lambda d: d["date"])
    if limit:
        deals = deals[:limit]

    for i, f in enumerate(deals):
        acc = f["accession"]
        if acc in covered:
            stats["skipped_covered"] += 1
            continue
        # PRE-FILTER (no LLM): does this target have survivorship-free prices at all? Skips untradeable filings
        # before spending a Haiku call. Target identity = normalized-name match against Sharadar (delisted-inclusive),
        # NOT SEC's current-only ticker map (which drops every completed/delisted target).
        with eng.connect() as conn:
            if not _sharadar_has_prices(conn, name_idx, f["company"], f["date"]):
                stats["skipped_no_ticker"] += 1
                _log(conn, acc, f["cik"], f["form"], "no_price")
                conn.commit()
                continue
        raw = _fetch_text(f["txt_url"])
        terms = extract_terms(raw) if raw else None
        with eng.connect() as conn:
            if not terms or not _as_bool(terms.get("is_merger")):
                stats["skipped_not_merger"] += 1
                _log(conn, acc, f["cik"], f["form"], "not_merger")
                conn.commit()
                continue
            stats["extracted"] += 1
            announce = _bounded_announce(terms.get("agreement_date"), f["date"])
            # resolve to the exact Sharadar ticker (survivorship-free), disambiguated by price near announce;
            # Haiku's ticker guess + the SEC map are only tertiary fallbacks (both unreliable for old/delisted names).
            ticker, entry_px = resolve_target(conn, name_idx, f["company"], announce,
                                              extra=(terms.get("target_ticker"), cik_to_ticker(f["cik"])))
            if ticker is None:                       # no survivorship-free price near announce -> untradeable/mismatch
                stats["skipped_no_ticker"] += 1
                _log(conn, acc, f["cik"], f["form"], "no_price")
                conn.commit()
                continue
            ctype = (terms.get("consideration_type") or "").lower().strip()
            if ctype not in ("cash", "stock", "mixed"):
                ctype = "cash" if terms.get("offer_price_per_share") else None
            price = _coerce_price(terms.get("offer_price_per_share"))
            if ctype == "cash":
                stats["cash"] += 1
            deal = {
                "target_symbol": ticker, "target_cik": f["cik"],
                "acquirer": _clean(terms.get("acquirer")),
                "announce_date": announce,
                "filing_date": f["date"], "offer_price": price, "deal_type": ctype,
                "source_form": f["form"], "source_accession": acc,
            }
            try:
                _upsert_deal(conn, deal)
                _log(conn, acc, f["cik"], f["form"], "written")
                conn.commit()
                stats["written"] += 1
            except Exception as e:
                conn.rollback()
                log.warning("write %s failed: %s", ticker, e)
        if (i + 1) % 25 == 0:
            try:
                open(progress, "w").write(json.dumps({"i": i + 1, "n": len(deals), **stats}))
            except Exception:
                pass
            log.info("merger_crawl progress %d/%d %s", i + 1, len(deals), stats)

    if resolve:
        try:
            stats["resolve"] = mp.resolve_outcomes()
        except Exception as e:
            stats["resolve"] = {"ok": False, "error": str(e)}
    stats["ok"] = True
    return stats


def smoke() -> dict:
    """Tiny end-to-end validation: one recent quarter, first ~3 deals, real fetch + real Haiku extract. Prints the
    extracted deals (does not require them to be written)."""
    from . import book_backtest as bb
    bb._ensure_env()
    y = date.today().year
    q = max(1, (date.today().month - 4) // 3 + 1)
    fs = index_filings(y - 1, 3)                       # a definitely-complete past quarter
    deals = _dedupe_to_deals(fs)[:3]
    out = []
    for f in deals:
        ticker = cik_to_ticker(f["cik"])
        raw = _fetch_text(f["txt_url"])
        terms = extract_terms(raw) if raw else None
        out.append({"cik": f["cik"], "company": f["company"], "form": f["form"], "date": f["date"],
                    "ticker": ticker, "terms": terms,
                    "announce": _bounded_announce((terms or {}).get("agreement_date"), f["date"]) if terms else None})
    return {"ok": True, "quarter": f"{y-1}Q3", "n_index": len(fs), "sampled": out}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser(description="SEC-EDGAR merger crawl -> merger_arb_deals")
    ap.add_argument("mode", nargs="?", default="smoke", choices=["smoke", "crawl"])
    ap.add_argument("--year", type=int)
    ap.add_argument("--start-year", type=int, default=2001)
    ap.add_argument("--end-year", type=int, default=date.today().year)
    ap.add_argument("--skip-covered", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--no-resolve", action="store_true")
    args = ap.parse_args()
    if args.mode == "smoke":
        print(json.dumps(smoke(), indent=2, default=str))
    else:
        sy = args.year or args.start_year
        ey = args.year or args.end_year
        print(json.dumps(crawl(start_year=sy, end_year=ey, skip_covered=args.skip_covered,
                               resolve=not args.no_resolve, limit=args.limit), indent=2, default=str))
