"""The operating metrics a company actually states (fix plan, step 1).

Seam A named drivers the companies never disclose (iPhone units, data-center
shipments, query volume) and missed the ones they state every quarter (paid
clicks and cost per click, ad impressions and price per ad, commercial seats,
AI semiconductor revenue). The remedy is to show the author what is stated
before it names anything: one Haiku pass per cached earnings release lists
every operating metric given with a number, the lists are merged by name,
and the author may decompose a segment only through a stated metric or the
segment's own revenue growth.

Deterministic apart from the listing call; cached per release document so a
name is read once.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

LIST_MODEL = os.getenv("DRIVER_STATED_KPI_MODEL", "claude-haiku-4-5")
MAX_RELEASES = int(os.getenv("DRIVER_STATED_KPI_RELEASES", "8"))   # a full fiscal year of quarters plus the year before

SYSTEM = """You read one earnings release and list every OPERATING metric the company states with a number.
Operating metrics are business quantities: units, subscribers, seats, daily active people, impressions,
average price per unit or per ad, take rate, backlog, GMV, paid clicks, cost per click, revenue of a named
product line or end market (e.g. "AI semiconductor revenue"), a margin the company itself names.
Exclude: consolidated revenue, net income, EPS, cash flow, share counts, dividends, buybacks, guidance ranges.
For each metric: a short canonical name as the company uses it, the unit the number is given in
('pct' for a growth rate or percentage, 'count' for a level, 'usd' for a dollar amount, 'ratio' for a margin
or share), the segment or product it belongs to if any, and the ONE sentence that states it, copied exactly.
List at most 25. If none, return an empty list."""

SCHEMA = {"metrics": [{"name": "canonical metric name as the company uses it", "unit": "pct|count|usd|ratio",
                       "segment": "segment or product it belongs to, or empty", "sentence": "one verbatim sentence"}]}


_PERIOD_PREFIX = re.compile(r"^(?:(?:q[1-4]|fy\s?\d{2,4}|fiscal\s+\d{4}|full[- ]year|first|second|third|fourth|quarter|"
                            r"annual|yoy|year[- ]over[- ]year)\s*)+", re.I)
_PERIOD_SUFFIX = re.compile(r"\s+(?:q[1-4]\s*(?:fy)?\s*\d{0,4}|fy\s?\d{2,4}|\d{4}|yoy|year[- ]over[- ]year)$", re.I)


def _key(name: str) -> str:
    """Merge key: the metric name without its period ('Q3 AI semiconductor
    revenue', 'FY26 Data Center revenue' and 'Data Center revenue' are one
    metric stated in three periods)."""
    t = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()
    t = _PERIOD_PREFIX.sub("", t).strip()
    t = _PERIOD_SUFFIX.sub("", t).strip()
    return t


def list_for_document(content: str, label: str, *, model: str | None = None, call=None) -> list[dict]:
    if call is None:
        from ...integrations.openai_llm import _call_claude as call  # type: ignore
    try:
        out = call(SYSTEM, f"RELEASE ({label}):\n{content[:60000]}", SCHEMA, model or LIST_MODEL) or {}
    except Exception as e:
        log.warning("stated_kpis: %s", e)
        return []
    items = []
    for m in (out.get("metrics") or [])[:25]:
        if not isinstance(m, dict) or not str(m.get("name") or "").strip():
            continue
        sentence = str(m.get("sentence") or "").strip()
        if sentence and _norm(sentence) not in _norm(content):
            continue                     # a metric the release does not state is not stated
        items.append({"name": str(m["name"]).strip()[:80], "unit": str(m.get("unit") or "pct").strip().lower()[:8],
                      "segment": (str(m.get("segment") or "").strip()[:80] or None), "sentence": sentence[:300]})
    return items


def _norm(s: str) -> str:
    t = str(s or "").lower().replace("\xa0", " ")
    t = re.sub(r"[^a-z0-9%$.]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def cached(conn, symbol: str, region: str = "us") -> dict[str, dict] | None:
    try:
        row = conn.execute(text("SELECT kpis_json, n_releases, computed_at FROM driver_stated_kpis WHERE symbol = :s AND region = :r"),
                           {"s": symbol.upper(), "r": region}).fetchone()
    except Exception:
        conn.rollback()
        return None
    if not row:
        return None
    v = row[0]
    return json.loads(v) if isinstance(v, str) else v


def stated_kpis(symbol: str, conn, region: str = "us", *, model: str | None = None, call=None,
                refresh: bool = False) -> dict[str, dict]:
    """name -> {name, unit, segment, n_releases_stated, example}. Merged across
    the newest MAX_RELEASES cached releases. Served from the cache unless
    refresh; empty when no release is cached."""
    sym = symbol.upper()
    from .press_releases import cached_docs
    if not refresh:
        hit = cached(conn, sym, region)
        if hit is not None:
            if hit:
                return hit
            # An empty list cached before any release was on file is not a
            # finding, it is an absence; once releases exist, list them.
            # Register 70 (UBER, 2026-09-13): the list ran before the eight
            # releases arrived, cached {} and the structure was authored blind.
            if not cached_docs(conn, sym, region=region, limit=1):
                return hit
    docs = cached_docs(conn, sym, region=region, limit=MAX_RELEASES)
    merged: dict[str, dict] = {}
    for d in docs:
        dated = str(d.get("published_at") or "")[:10]
        seen_in_doc: set[str] = set()
        for m in list_for_document(d["content"], f"{sym} release {dated}", model=model, call=call):
            k = _key(m["name"])
            if not k:
                continue
            e = merged.setdefault(k, {"name": m["name"], "unit": m["unit"], "segment": m.get("segment"),
                                      "n_releases_stated": 0, "example": m["sentence"], "examples": []})
            if k not in seen_in_doc:
                e["n_releases_stated"] += 1
                seen_in_doc.add(k)
            if m["unit"] == "usd" and e["unit"] != "usd":
                e["unit"] = "usd"              # a dollar level is the stronger statement of the same metric
            e["examples"].append({"date": dated, "sentence": m["sentence"], "name": m["name"], "unit": m["unit"]})
    try:
        p = {"s": sym, "r": region, "k": json.dumps(merged, default=str), "n": len(docs), "now": datetime.now(timezone.utc).isoformat()}
        with conn.begin_nested():
            conn.execute(text("DELETE FROM driver_stated_kpis WHERE symbol = :s AND region = :r"), p)
            conn.execute(text("INSERT INTO driver_stated_kpis (symbol, region, kpis_json, n_releases, computed_at) VALUES (:s, :r, :k, :n, :now)"), p)
        conn.commit()
    except Exception as e:
        conn.rollback()
        log.debug("stated_kpis(%s): cache write: %s", sym, e)
    return merged


def text_for_author(kpis: dict[str, dict]) -> str:
    if not kpis:
        return "(no earnings release on file; decompose nothing -- one growth driver per segment)"
    rows = sorted(kpis.values(), key=lambda e: (-e.get("n_releases_stated", 0), e["name"]))
    return "\n".join(f"  - {e['name']} ({e['unit']}{'; ' + e['segment'] if e.get('segment') else ''}; stated in "
                     f"{e.get('n_releases_stated', 0)} of the last releases) e.g. \"{(e.get('example') or '')[:140]}\"" for e in rows)


def matches_stated(driver: dict, kpis: dict[str, dict]) -> str | None:
    """The stated metric a driver corresponds to, or None. Deterministic.

    Name overlap is on content tokens with two rules learned on the first
    rebuild: (1) a generic top line ("total revenue", "net sales") matches
    nothing -- with stop-words removed it matched every driver containing
    "revenue"; (2) at least two content tokens must be shared unless the
    stated name is a single token the driver carries. And the units must be
    compatible: a growth driver ('pct') can be observed from a stated rate,
    dollar level or count (two prints give a growth), but a level driver
    ('ratio' -- a mix, a share, a margin) needs a stated ratio."""
    if not kpis:
        return None
    lab = _key(driver.get("label") or "")
    did = _key((driver.get("id") or "").replace("_", " "))
    toks_l = set(lab.split()) - _STOP
    toks_i = set(did.split()) - _STOP
    unit = driver.get("unit") or "pct"
    best, best_score, best_shared, best_full = None, 0.0, 0, 0
    for k, e in kpis.items():
        if k in _GENERIC:
            continue
        su = str(e.get("unit") or "pct").lower()
        if unit == "ratio" and su != "ratio":
            continue
        toks_k = set(k.split()) - _STOP
        if not toks_k:
            continue
        # generic tokens ("revenue", "margin") are not evidence of a match
        shared_set = max(toks_k & toks_l, toks_k & toks_i, key=len) - _GENERIC_TOKENS
        shared = len(shared_set)
        if shared < 2 and not (len(toks_k - _GENERIC_TOKENS) == 1 and shared == 1 and min((len(t) for t in shared_set), default=0) >= 3):
            continue
        score = shared / max(1, len(toks_k - _GENERIC_TOKENS))
        # more words shared beats a higher ratio: "AI semiconductor revenue" over "semiconductor revenue";
        # on a tie, the key whose WHOLE name the driver carries wins: "mobility revenue margin" over
        # "mobility revenue" for a revenue-margin driver (register 69, 2026-09-13)
        full = len(max(toks_k & (toks_l | {"margin"} if "margin" in lab else toks_l), toks_k & toks_i, key=len))
        if (shared, score, full) > (best_shared, best_score, best_full):
            best, best_score, best_shared, best_full = k, score, shared, full
    return best if best_score >= 0.6 else None


_STOP = {"growth", "rate", "of", "the", "and", "per", "in", "a", "total", "change", "yoy", "year", "over", "q1", "q2", "q3", "q4",
         "fy24", "fy25", "fy26", "fy27", "2024", "2025", "2026", "guidance"}
_GENERIC = {"revenue", "total revenue", "net sales", "total net sales", "revenues", "net revenue", "total revenues", "sales",
            "operating income", "net income", "gross margin", "operating margin"}
_GENERIC_TOKENS = {"revenue", "revenues", "sales", "income", "margin", "net", "total", "results", "guidance", "business", "segment", "annual"}
