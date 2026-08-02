# app/evals/edgar_event_crawl.py
"""4A — the EDGAR form-index crawler, generalised. One engine, many event types.

WHY. `merger_crawl` is already a general, resumable crawler wearing merger-specific clothes: quarterly
`master.idx` enumeration → form filter → CIK→ticker resolution against Sharadar (survivorship-free) →
bounded-window Haiku extraction → PIT event table → a resume log. Everything except **five** things is
form-agnostic, and writing three more copies of it to reach SPAC trust arb, odd-lot tenders and rights
offerings would be three more places for the next defect to live.

The five things that actually differ, and therefore the whole of `EventSpec`:

    forms          which EDGAR form types to enumerate
    keywords       what to centre the bounded extraction window on
    schema/prompt  what to ask the model for
    dedupe_window  how long filings from one CIK collapse into one event (0 = no collapse)
    writer         where the extracted row lands

**THE COST DISCIPLINE IS IN THE ENGINE, NOT THE SPEC**, so a new event type cannot accidentally lose it:

* `EXTRACT_MAX_CHARS` caps the text sent to the model at 8,000 characters *regardless of filing size*.
  This matters most for exactly the filings this generalisation exists to reach — a SPAC 424B4 runs to
  hundreds of pages, and an uncapped window would be the entire cost of the project.
* The **price pre-filter runs before any LLM call**: a filing whose target has no survivorship-free
  price history is logged and skipped without spending a token. In the merger crawl that filter
  rejected 2,524 of 8,153 filings — 31% of the spend, avoided.
* The resume log makes a re-run free for anything already processed.

Measured on the merger crawl: ~2,400 input + 250 output tokens per filing on Haiku 4.5 ≈ **$0.0037**,
so its 8,153 filings ≈ **$30**.

    from .edgar_event_crawl import EventSpec, crawl
    crawl(MY_SPEC, start_year=2010, end_year=2026)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger(__name__)

# Shared with merger_crawl — the generic knobs live here so every event type inherits the same
# politeness and cost ceilings.
FETCH_SLEEP = 0.15               # SEC politeness (10 req/s cap)
DOC_MAX_BYTES = 1_200_000        # cap the full-submission fetch
EXTRACT_MAX_CHARS = 8000         # HARD cap on text sent to the model, whatever the filing's size
HAIKU_MODEL = "claude-haiku-4-5"


@dataclass
class EventSpec:
    """Everything that distinguishes one EDGAR event type from another. Nothing else should differ.

    `name` is used for the resume-log table (`<name>_crawl_log`) and in logs, so it must be stable —
    changing it orphans the resume history and silently re-pays for every filing already processed.
    """
    name: str
    forms: set                                   # EDGAR form types to enumerate
    keywords: tuple                              # centres for the bounded extraction window
    schema: dict                                 # field -> description, passed to call_openai_json
    system_prompt: str
    writer: Callable                             # (conn, filing, terms) -> str status
    dedupe_window_days: int = 0                  # 0 = every filing is its own event
    is_relevant: Callable | None = None          # (terms) -> bool; None = accept anything extracted
    require_price_history: bool = True           # the pre-LLM filter that saved 31% of the merger spend
    # A CHEAP, DETERMINISTIC filter on the index row, applied BEFORE any model call. The merger crawl
    # has one already (does the target have survivorship-free prices?) which rejected 31% of filings
    # for free. SPAC needs a different one for the same reason: 424B4 is the form for EVERY
    # prospectus, not just blank-check IPOs, so without a filter two-thirds of the spend classifies
    # secondary offerings. Measured on 2021: 1,360 424B4s -> 450 name-matching SPACs, 910 calls
    # avoided. None = no filter.
    name_prefilter: Callable | None = None       # (filing_row) -> bool
    model: str = HAIKU_MODEL
    extra_ensure: Callable | None = None         # (conn) -> None, to create the target table
    notes: str = field(default="")


def log_table(spec: EventSpec) -> str:
    """`<name>_crawl_log`. merger_crawl keeps its historical `merger_crawl_log` by being named 'merger'."""
    return f"{spec.name}_crawl_log"


def ensure_log(conn, spec: EventSpec) -> None:
    from sqlalchemy import text
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    t = log_table(spec)
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS {t} (
          accession  TEXT PRIMARY KEY,
          target_cik TEXT,
          form       TEXT,
          status     TEXT,
          created_at {ts} DEFAULT {now}
        )"""))
    conn.commit()


def covered(conn, spec: EventSpec) -> set:
    """Accessions already processed. This is what makes a re-run free rather than a second bill."""
    from sqlalchemy import text
    try:
        return {r[0] for r in conn.execute(text(f"SELECT accession FROM {log_table(spec)}")).fetchall()}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return set()


def log_filing(conn, spec: EventSpec, accession: str, cik: str, form: str, status: str) -> None:
    from sqlalchemy import text
    t = log_table(spec)
    is_sqlite = conn.engine.dialect.name == "sqlite"
    sql = (f"INSERT OR REPLACE INTO {t}(accession,target_cik,form,status) VALUES(:a,:c,:f,:s)"
           if is_sqlite else
           f"INSERT INTO {t}(accession,target_cik,form,status) VALUES(:a,:c,:f,:s) "
           "ON CONFLICT (accession) DO UPDATE SET status=EXCLUDED.status")
    try:
        conn.execute(text(sql), {"a": accession, "c": cik, "f": form, "s": status})
    except Exception as e:  # noqa: BLE001
        log.debug("log_filing failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass


def extraction_window(raw_txt: str, keywords, *, max_chars: int = EXTRACT_MAX_CHARS) -> str:
    """Bounded text for the model — the cost ceiling, and the reason a 300-page 424B4 is affordable.

    Lifted unchanged from `merger_crawl._extraction_window` except that the keywords are a parameter.
    Skips the SGML header, takes the cover/summary plus small windows around the first few keyword
    hits found by `str.find` on the RAW text, and strips tags only on those ~10KB of slices — never on
    the full 1MB submission, which was the CPU bottleneck under the throttled worker.
    """
    import re
    _TAG = re.compile(r"<[^>]+>")
    _WS = re.compile(r"\s+")
    h = raw_txt.find("</SEC-HEADER>")
    body = raw_txt[h + 13:] if h != -1 else raw_txt
    low = body.lower()
    slices = [body[:3500]]
    used = 3500
    seen = set()
    for kw in keywords:
        pos = 0
        for _ in range(4):
            i = low.find(kw, pos)
            if i == -1 or used >= max_chars:
                break
            s = max(0, i - 450)
            if s not in seen:
                slices.append(body[s:i + 450])
                seen.add(s)
                used += 900
            pos = i + 1
        if used >= max_chars:
            break
    txt = _WS.sub(" ", _TAG.sub(" ", " ... ".join(slices)))
    return txt[:max_chars]


def extract(raw_txt: str, spec: EventSpec) -> dict | None:
    """Model-extract this spec's fields from filing text. Returns the dict or None. Never raises."""
    from app.integrations.openai_llm import call_openai_json
    window = extraction_window(raw_txt, spec.keywords)
    if len(window) < 200:
        return None
    try:
        return call_openai_json(spec.system_prompt, window, spec.schema,
                                use_case="haiku_triage", model=spec.model)
    except Exception as e:  # noqa: BLE001
        log.debug("%s extract failed: %s", spec.name, e)
        return None


def as_bool(v) -> bool:
    """The model returns booleans as the STRINGS 'true'/'false', and 'false' is truthy in Python."""
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("true", "1", "yes")


def clean(v):
    """Normalise placeholder strings ('<UNKNOWN>', 'null', '') to None."""
    if v is None:
        return None
    s = str(v).strip()
    return None if (not s or s.lower() in ("<unknown>", "unknown", "null", "n/a", "none")) else s


FULL_INDEX = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/master.idx"
ARCHIVES = "https://www.sec.gov/Archives/"


def index_filings(year: int, q: int, forms, *, headers=None) -> list[dict]:
    """Filings of the wanted `forms` in one quarter's master.idx. [] on any failure. Never raises.

    FORMS ARE A PARAMETER, and that is the whole point of moving this here. The merger crawl's version
    hardcoded `if form not in WANT_FORMS`, so a SPAC 424B4 could never appear in its output no matter
    what spec asked for it — the generalisation would have looked complete and silently enumerated
    nothing. Caught by a validation run that printed its candidate count instead of assuming one.
    """
    import time as _t
    import requests as _rq
    from .merger_crawl import SEC_HEADERS as _H
    url = FULL_INDEX.format(year=year, q=q)
    want = {str(f).strip().upper() for f in forms}
    try:
        _t.sleep(FETCH_SLEEP)
        r = _rq.get(url, headers=headers or _H, timeout=45)
        if r.status_code != 200:
            return []
        lines = r.text.splitlines()
    except Exception as e:  # noqa: BLE001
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
        if form.strip().upper() not in want:
            continue
        acc = fn.rsplit("/", 1)[-1].replace(".txt", "")
        out.append({"cik": cik.strip().zfill(10), "company": company.strip(), "form": form.strip(),
                    "date": dt.strip(), "accession": acc, "txt_url": ARCHIVES + fn.strip()})
    return out


def crawl(spec: EventSpec, *, start_year: int, end_year: int, skip_covered: bool = True,
          limit: int | None = None, progress_every: int = 25) -> dict:
    """Enumerate -> pre-filter -> extract -> write, for any EventSpec. Resumable. Never raises.

    THE ORDER OF THE FILTERS IS THE COST MODEL. Everything cheap runs before anything paid:

        1. form filter (in the index read)     free
        2. `name_prefilter`                    free      -- 910 calls avoided in 2021 for SPAC
        3. `covered` (the resume log)          free      -- a re-run costs nothing
        4. `require_price_history`             one query -- 31% of the merger crawl, never paid
        5. fetch + model call                  PAID

    Reordering these silently multiplies the bill, which is why they live in the engine rather than
    in each spec.
    """
    import time
    from . import merger_crawl as mc          # index reader deps + the price pre-filter
    from ..db import get_engine

    eng = get_engine()
    st = {"quarters": 0, "enumerated": 0, "after_name_filter": 0, "skipped_covered": 0,
          "skipped_no_price": 0, "fetch_failed": 0, "extract_failed": 0, "written": 0,
          "by_status": {}}
    try:
        with eng.connect() as conn:
            ensure_log(conn, spec)
            if spec.extra_ensure:
                spec.extra_ensure(conn)
            done = covered(conn, spec) if skip_covered else set()
            name_idx = mc.load_sharadar_name_index(conn) if spec.require_price_history else {}

        filings = []
        for y in range(start_year, end_year + 1):
            for q in (1, 2, 3, 4):
                filings.extend(index_filings(y, q, spec.forms))
                st["quarters"] += 1
        st["enumerated"] = len(filings)

        if spec.name_prefilter:
            filings = [f for f in filings if spec.name_prefilter(f)]
        st["after_name_filter"] = len(filings)

        filings.sort(key=lambda f: f.get("date") or "")
        if limit:
            filings = filings[:limit]

        for i, f in enumerate(filings):
            acc = f.get("accession")
            if acc in done:
                st["skipped_covered"] += 1
                continue
            if spec.require_price_history:
                with eng.connect() as conn:
                    if not mc._sharadar_has_prices(conn, name_idx, f["company"], f["date"]):
                        st["skipped_no_price"] += 1
                        log_filing(conn, spec, acc, f.get("cik"), f.get("form"), "no_price")
                        conn.commit()
                        continue
            raw = mc._fetch_text(f["txt_url"])
            if not raw:
                st["fetch_failed"] += 1
                with eng.connect() as conn:
                    log_filing(conn, spec, acc, f.get("cik"), f.get("form"), "fetch_failed")
                    conn.commit()
                continue
            terms = extract(raw, spec)
            with eng.connect() as conn:
                if not terms:
                    st["extract_failed"] += 1
                    log_filing(conn, spec, acc, f.get("cik"), f.get("form"), "extract_failed")
                    conn.commit()
                    continue
                try:
                    status = spec.writer(conn, f, terms) or "written"
                except Exception as e:  # noqa: BLE001
                    log.warning("%s writer failed on %s: %s", spec.name, acc, e)
                    status = "write_failed"
                st["by_status"][status] = st["by_status"].get(status, 0) + 1
                if status == "written":
                    st["written"] += 1
                log_filing(conn, spec, acc, f.get("cik"), f.get("form"), status)
                conn.commit()
            time.sleep(FETCH_SLEEP)
            if progress_every and (i + 1) % progress_every == 0:
                log.info("%s crawl %d/%d written=%d", spec.name, i + 1, len(filings), st["written"])
                print(f"  [{i+1}/{len(filings)}] written={st['written']} "
                      f"statuses={st['by_status']}", flush=True)
    except Exception as e:  # noqa: BLE001
        log.warning("%s crawl failed: %s", spec.name, e)
        st["error"] = str(e)[:300]
    st["est_cost_usd"] = round(sum(st["by_status"].values()) * 0.0037, 4)
    return st
