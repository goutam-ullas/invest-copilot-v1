"""Material 8-Ks in the read (2026-09-07).

NVIDIA's agreement to acquire Hugging Face reached EDGAR as an 8-K item 8.01
and the read never saw it: the release fetcher takes only item 2.02 and the
filings loader only 10-K/10-Q. This module reads the material 8-Ks the
company files, has a small model copy out the headline and the claims each
makes (a copyist: verbatim figures only, and every number is checked
against the document), and stores one row per filing. `claim_typer` then
types those claims like any other source, so Seam B tags them to drivers and
the evidence column carries them; the consultation names the newest as the
occasion. No number here reaches the arithmetic: an agreement that has not
closed changes no print.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

EXTRACT_MODEL = os.getenv("DRIVER_8K_EXTRACT_MODEL", "claude-haiku-4-5")
MAX_CHARS = int(os.getenv("DRIVER_8K_MAX_CHARS", "40000"))
KINDS = ("opportunity", "risk", "commitment", "event")

SYSTEM = """You read one 8-K current report a company filed with the SEC and report what it says. You are a copyist, not an analyst.
Return:
- headline: ONE sentence, at most 160 characters, stating the event as a fact with its figures as the filing gives them
  (e.g. "Agreement to acquire Hugging Face for about $11.9 billion, expected to close in the first half of 2027").
- claims: at most 6 items, each a distinct thing the filing states that could bear on the company's revenue lines, margins,
  capacity or commitments. For each: title (short), description (one or two sentences using ONLY figures that appear in the
  filing), kind (opportunity | risk | commitment | event), segment_affected (the segment or product line it concerns, or empty),
  quote (ONE sentence copied exactly from the filing that supports it).
Never compute, average or infer a figure. If the filing is routine (an exhibit list, a routine officer change with no business
effect, a shelf registration), return the headline and an empty claims list."""

SCHEMA = {"headline": "one sentence, at most 160 characters",
          "claims": [{"title": "short title", "description": "one or two sentences, verbatim figures only",
                      "kind": "opportunity|risk|commitment|event", "segment_affected": "segment or product line, or empty",
                      "quote": "one verbatim sentence from the filing"}]}


def _numbers(s: str) -> list[str]:
    return re.findall(r"\d[\d,]*\.?\d*", s or "")


def _figure_in(n: str, nd: str) -> bool:
    """The figure as a whole token in the normalised filing: "20" is not in
    "2026", and "1.0" is not "10"."""
    n = n.rstrip(".,").replace(",", "")
    if not n:
        return True
    return re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d.])", nd.replace(",", "")) is not None


def _norm(s: str) -> str:
    t = str(s or "").lower().replace("\xa0", " ")
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    t = re.sub(r"[^a-z0-9%$.]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def validate_claim(item: dict, doc: str) -> tuple[bool, str]:
    """Every figure in the claim must be in the filing; the quote must be
    verbatim; the kind must be one of ours."""
    if not isinstance(item, dict):
        return False, "malformed"
    title = str(item.get("title") or "").strip()
    desc = str(item.get("description") or "").strip()
    if len(title) < 4:
        return False, "no title"
    kind = str(item.get("kind") or "").strip().lower()
    if kind not in KINDS:
        return False, f"kind {kind!r} not one of {KINDS}"
    nd = _norm(doc)
    for n in _numbers(title + " " + desc):
        if not _figure_in(n, nd):
            return False, f"figure {n.rstrip('.,')} is not in the filing"
    quote = str(item.get("quote") or "").strip()
    if quote and _norm(quote) not in nd:
        return False, "quote is not verbatim in the filing"
    return True, "ok"


def extract_from_doc(symbol: str, doc: dict, *, model: str | None = None, call=None) -> dict | None:
    """One model call for one filing. Returns {headline, claims, rejected} or
    None when the call fails."""
    if call is None:
        from ...integrations.openai_llm import _call_claude as call  # type: ignore
    content = str(doc.get("content") or "")[:MAX_CHARS]
    if len(content) < 200:
        return None
    try:
        out = call(SYSTEM, f"COMPANY: {symbol}\nFILED: {doc.get('published_at')}\n{doc.get('title') or ''}\n\n{content}",
                   SCHEMA, model or EXTRACT_MODEL) or {}
    except Exception as e:
        log.warning("8-K extraction %s %s: %s", symbol, doc.get("source_ref"), e)
        return None
    if not isinstance(out, dict):
        return None
    headline = str(out.get("headline") or "").strip()[:200]
    if headline and any(not _figure_in(n, _norm(content)) for n in _numbers(headline)):
        headline = ""                      # a headline with a figure the filing does not carry is not a headline
    claims, rejected = [], {}
    for item in (out.get("claims") or [])[:6]:
        ok, why = validate_claim(item, content)
        if not ok:
            rejected[why] = rejected.get(why, 0) + 1
            continue
        claims.append({"title": str(item["title"]).strip()[:160], "description": str(item.get("description") or "").strip()[:500],
                       "kind": str(item["kind"]).strip().lower(), "segment_affected": (str(item.get("segment_affected") or "").strip()[:80] or None),
                       "quote": str(item.get("quote") or "").strip()[:400]})
    return {"headline": headline, "claims": claims, "rejected": rejected}


def extract_filing_events(symbol: str, conn, region: str = "us", *, model: str | None = None, call=None) -> dict[str, Any]:
    """Read every cached material 8-K without an event row. One model call per
    new filing; nothing for the ones already read. Never raises."""
    from .press_releases import MATERIAL_SOURCE, cached_docs
    sym = symbol.upper()
    stats: dict[str, Any] = {"calls": 0, "filings": 0, "claims": 0, "rejected": {}}
    try:
        docs = cached_docs(conn, sym, source=MATERIAL_SOURCE, region=region, limit=50)
        have = {r[0] for r in conn.execute(text("SELECT accession FROM driver_filing_events WHERE symbol = :s AND region = :r"),
                                           {"s": sym, "r": region}).fetchall()}
    except Exception as e:
        conn.rollback()
        return {**stats, "ok": False, "error": str(e)[:120]}
    for d in docs:
        if d["source_ref"] in have:
            continue
        r = extract_from_doc(sym, d, model=model, call=call)
        stats["calls"] += 1
        if r is None:
            continue
        items = ""
        m = re.search(r"8-K items ([\d.,]+)", str(d.get("title") or ""))
        if m:
            items = m.group(1)
        try:
            with conn.begin_nested():
                conn.execute(text("""INSERT INTO driver_filing_events (symbol, region, accession, filed, items, url, headline, claims_json, model, extracted_at)
                                     VALUES (:s, :r, :a, :f, :i, :u, :h, :c, :m, :now)"""),
                             {"s": sym, "r": region, "a": d["source_ref"], "f": str(d.get("published_at") or "")[:10], "i": items,
                              "u": d.get("url"), "h": r["headline"] or None, "c": json.dumps(r["claims"]), "m": model or EXTRACT_MODEL,
                              "now": datetime.now(timezone.utc).isoformat()})
            conn.commit()
            stats["filings"] += 1
            stats["claims"] += len(r["claims"])
            for k, v in (r.get("rejected") or {}).items():
                stats["rejected"][k] = stats["rejected"].get(k, 0) + v
        except Exception as e:
            conn.rollback()
            log.warning("filing event persist %s/%s: %s", sym, d.get("source_ref"), e)
    stats["ok"] = True
    return stats


def filing_events(conn, symbol: str, region: str = "us", *, limit: int = 20) -> list[dict]:
    """The stored events, newest first: [{accession, filed, items, url, headline, claims}]."""
    try:
        rows = conn.execute(text("""SELECT accession, filed, items, url, headline, claims_json FROM driver_filing_events
                                    WHERE symbol = :s AND region = :r ORDER BY filed DESC LIMIT :n"""),
                            {"s": symbol.upper(), "r": region, "n": limit}).fetchall()
    except Exception:
        conn.rollback()
        return []
    out = []
    for a, f, i, u, h, cj in rows:
        claims = json.loads(cj) if isinstance(cj, str) else (cj or [])
        out.append({"accession": a, "filed": f, "items": i, "url": u, "headline": h, "claims": claims})
    return out


def recent_occasion(conn, symbol: str, region: str = "us", *, days: int = 14) -> dict | None:
    """The newest material filing within `days`, as the consultation's
    occasion: what happened, dated, with no view attached."""
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    for e in filing_events(conn, symbol, region, limit=5):
        # a filing the copyist found nothing in (an exhibit list, a routine
        # notice) is not an occasion, whatever headline it wrote
        if e.get("filed") and e["filed"] >= cutoff and e.get("headline") and e.get("claims"):
            try:
                when = date.fromisoformat(e["filed"]).strftime("%B %-d")
            except Exception:
                when = e["filed"]
            n = len(e.get("claims") or [])
            return {"kind": "filing", "id": e["accession"],
                    "headline": f"{when}: {e['headline'].rstrip('.')}.",
                    "detail": (f"An 8-K (items {e['items']}). " if e.get("items") else "An 8-K. ")
                              + (f"{n} claim{'s' if n != 1 else ''} from it sit in the evidence column, tagged to the drivers they bear on. " if n else "")
                              + "It changes no print, so the arithmetic is unchanged; the evidence is."}
    return None
