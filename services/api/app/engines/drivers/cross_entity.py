"""Cross-entity claims: what the customers and suppliers say (non-filing
inputs, tier 1, 2026-09-08).

For NVIDIA's data-center line the strongest evidence outside its own filings
is what its customers commit to in theirs: capex and capex guidance, purchase
obligations, remaining performance obligations, capacity landed, statements
of demand with a figure. Those are prints with sentences, dated, in documents
the release, material-8-K and 10-Q paths already cache. This module reads a
counterparty's documents once (a copyist, the same guards as the 8-K read),
stores the claims by counterparty, and `claim_typer` joins them to each
supplier that lists that counterparty, so Seam B tags them to the supplier's
drivers and the evidence column names the customer. The pairs are seeded by
hand; the same rule as everywhere: no number here reaches the arithmetic.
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

EXTRACT_MODEL = os.getenv("DRIVER_XE_EXTRACT_MODEL", "claude-haiku-4-5")
MAX_CHARS = int(os.getenv("DRIVER_XE_MAX_CHARS", "45000"))
KINDS = ("capex", "commitment", "backlog", "capacity", "demand")
DIRECTIONS = ("up", "down", "flat", "none")

# supplier -> {counterparty: {"hint": the supplier's segment the counterparty's
# spend bears on, "role": a canonical relationship}}. Seeded by hand for the names
# with a driver structure; the gated supply-chain engine can propose more.
PAIRS: dict[str, dict[str, dict]] = {
    "NVDA": {"MSFT": {"hint": "Data Center", "role": "customer"}, "GOOGL": {"hint": "Data Center", "role": "customer"},
             "META": {"hint": "Data Center", "role": "customer"}, "AMZN": {"hint": "Data Center", "role": "customer"},
             "ORCL": {"hint": "Data Center", "role": "customer"}},
    "AVGO": {"GOOGL": {"hint": "Semiconductor Solutions", "role": "customer"}, "META": {"hint": "Semiconductor Solutions", "role": "customer"},
             "AAPL": {"hint": "Semiconductor Solutions", "role": "customer"}, "MSFT": {"hint": "Semiconductor Solutions", "role": "customer"}},
}

SYSTEM = """You read one document a company filed or published (an earnings release, an 8-K, or the MD&A of a 10-Q/10-K)
and copy out what it states about the company's OWN spending and commitments on computing infrastructure. You are a copyist.
Report at most 8 items, each a distinct statement, with:
- kind: capex (capital expenditure level or guidance), commitment (purchase obligations, leases or contracts for data
  centers, servers, chips), backlog (remaining performance obligations, contracted backlog), capacity (data-center or
  accelerator capacity added, sold out, constrained), demand (customer demand for AI or cloud stated with a figure).
- title: short. description: one or two sentences using ONLY figures that appear in the document.
- direction: up | down | flat | none -- the direction the figure moved or is guided, as the document states it.
- is_guidance: true if the statement is about a future period (expects, plans, guidance, outlook).
- quote: ONE sentence copied exactly from the document that states it.
Never compute, average or infer. If nothing qualifies, return an empty list."""

SCHEMA = {"items": [{"kind": "capex|commitment|backlog|capacity|demand", "title": "short title",
                     "description": "one or two sentences, verbatim figures only", "direction": "up|down|flat|none",
                     "is_guidance": "true|false", "quote": "one verbatim sentence"}]}

_GUIDANCE = re.compile(r"\b(expect|expects|expected|guidance|outlook|anticipate|anticipates|forecast|plan to|plans to|will be|intend)\b", re.I)


# A category a filer names instead of a customer ("hyperscalers", "cloud
# service providers", "foundry partners") resolves to its public members.
CATEGORY_MEMBERS: dict[str, list[str]] = {
    "hyperscaler": ["MSFT", "GOOGL", "AMZN", "META", "ORCL"],
    "cloud service provider": ["MSFT", "GOOGL", "AMZN", "ORCL"],
    "cloud provider": ["MSFT", "GOOGL", "AMZN", "ORCL"],
    "foundry": ["TSM"],
    "memory supplier": ["MU"],
    "contract manufacturer": ["FLEX", "JBL"],
}
_SUFFIX = ("inc", "incorporated", "corp", "corporation", "co", "company", "plc", "ltd", "limited", "llc", "holdings", "group", "the")


def _canonical_role(relation: str | None, *, reverse: bool = False) -> str:
    """Keep relationship labels honest instead of treating every unknown edge
    as a supplier. Only customer/supplier edges are directional enough to
    invert when the relationship was found in the other company's filing."""
    value = str(relation or "").strip().lower().replace("-", "_").replace(" ", "_")
    if any(token in value for token in ("customer", "buyer", "client")):
        role = "customer"
    elif any(token in value for token in ("supplier", "vendor", "foundry", "manufacturer")):
        role = "supplier"
    elif any(token in value for token in ("distributor", "reseller")):
        role = "distributor"
    elif any(token in value for token in ("platform", "marketplace")):
        role = "platform"
    elif "partner" in value:
        role = "partner"
    elif any(token in value for token in ("peer", "competitor")):
        role = "peer"
    else:
        role = "related_company"
    if reverse and role in ("customer", "supplier"):
        return "supplier" if role == "customer" else "customer"
    return role


def _clean_name(name: str) -> str:
    import re as _re
    words = [w for w in _re.findall(r"[a-z0-9&]+", (name or "").lower()) if w not in _SUFFIX]
    return " ".join(words)


def _resolve_name(conn, name: str) -> str | None:
    """A named counterparty to a ticker through the company profiles, by a
    conservative prefix match on the cleaned name; None when ambiguous."""
    key = _clean_name(name)
    if len(key) < 4:
        return None
    try:
        rows = conn.execute(text("SELECT symbol, name FROM company_profiles WHERE lower(name) LIKE :p || '%' LIMIT 5"),
                            {"p": key.split(" ")[0]}).fetchall()
    except Exception:
        conn.rollback()
        return None
    hits = [r[0] for r in rows if _clean_name(r[1]).startswith(key) or key.startswith(_clean_name(r[1]))]
    return hits[0] if len(hits) == 1 else None


def counterparties_from_filings(conn, supplier: str) -> dict[str, dict]:
    """Pairs the filings give: the supply-chain edges (customers and suppliers
    the 10-K names), named ones resolved to tickers, categories to members,
    plus the reverse direction: any filer that names this company."""
    sup = supplier.upper()
    out: dict[str, dict] = {}
    try:
        rows = conn.execute(text("SELECT counterparty_name, relation_type, counterparty_symbol FROM supply_chain_edges WHERE symbol = :s"),
                            {"s": sup}).fetchall()
    except Exception:
        conn.rollback()
        rows = []
    for name, rel, sym in rows:
        role = _canonical_role(rel)
        low = str(name or "").lower()
        members = [m for cat, m in CATEGORY_MEMBERS.items() if cat in low]
        tickers = [t for ms in members for t in ms]
        if not tickers:
            t = (sym or "").strip().upper() or _resolve_name(conn, str(name or ""))
            tickers = [t] if t else []
        for t in tickers:
            if t and t != sup:
                out.setdefault(t, {"hint": None, "role": role, "via": f"edge: {name}"})
    # the reverse direction: filers whose own 10-K names this company
    try:
        me = conn.execute(text("SELECT name FROM company_profiles WHERE symbol = :s LIMIT 1"), {"s": sup}).scalar()
    except Exception:
        conn.rollback()
        me = None
    if me:
        key = _clean_name(me).split(" ")[0]
        if len(key) >= 4:
            try:
                rows = conn.execute(text("SELECT symbol, relation_type FROM supply_chain_edges WHERE lower(counterparty_name) LIKE '%' || :k || '%' AND symbol <> :s"),
                                    {"k": key, "s": sup}).fetchall()
            except Exception:
                conn.rollback()
                rows = []
            for sym, rel in rows:
                role = _canonical_role(rel, reverse=True)
                out.setdefault(str(sym).upper(), {"hint": None, "role": role, "via": "named in their filing"})
    return out


def counterparties_of(supplier: str, conn=None) -> dict[str, dict]:
    """The hand-seeded pairs override; the filings supply the rest when a
    connection is given."""
    sup = supplier.upper()
    out: dict[str, dict] = {}
    if conn is not None:
        try:
            out.update(counterparties_from_filings(conn, sup))
        except Exception as e:
            log.debug("counterparties_from_filings(%s): %s", sup, e)
    for cp, meta in PAIRS.get(sup, {}).items():
        out[cp] = {**out.get(cp, {}), **meta, "via": "seeded"}
    return out


def _documents(conn, counterparty: str, region: str = "us", *, limit_each: int = 10) -> list[dict]:
    """The counterparty's documents on file: releases, material 8-Ks, and the
    MD&A sections of 10-Q/10-K. [{source, source_ref, published_at, url, title, content}]"""
    from .press_releases import MATERIAL_SOURCE, SOURCE, cached_docs
    out = []
    for src, label in ((SOURCE, "press_release"), (MATERIAL_SOURCE, "8k")):
        for d in cached_docs(conn, counterparty, source=src, region=region, limit=limit_each):
            out.append({"source": label, "source_ref": d["source_ref"], "published_at": str(d.get("published_at") or "")[:10],
                        "url": d.get("url"), "title": d.get("title"), "content": d.get("content") or ""})
    try:
        rows = conn.execute(text("""SELECT doc_type, title, content, published_at, url FROM company_docs
                                    WHERE symbol = :s AND doc_type IN ('10-Q', '10-K') AND title ILIKE '%MD&A%'
                                    ORDER BY published_at DESC LIMIT :n"""), {"s": counterparty.upper(), "n": limit_each}).fetchall()
    except Exception:
        conn.rollback()
        rows = []
    for dt, title, content, pub, url in rows:
        m = re.search(r"(\d{10}-\d{2}-\d{6})", str(title or ""))
        out.append({"source": "10q" if dt == "10-Q" else "10k", "source_ref": (m.group(1) if m else str(title)[:60]) + "|mda",
                    "published_at": str(pub or "")[:10], "url": url, "title": title, "content": content or ""})
    return out


def _norm(s: str) -> str:
    t = str(s or "").lower().replace("\xa0", " ")
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    t = re.sub(r"[^a-z0-9%$.]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _figure_in(n: str, nd: str) -> bool:
    n = n.rstrip(".,").replace(",", "")
    return not n or re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d.])", nd.replace(",", "")) is not None


def validate_item(item: dict, doc: str) -> tuple[bool, str]:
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
    for n in re.findall(r"\d[\d,]*\.?\d*", title + " " + desc):
        if not _figure_in(n, nd):
            return False, f"figure {n.rstrip('.,')} is not in the document"
    quote = str(item.get("quote") or "").strip()
    if len(quote) < 12:
        return False, "no quote"
    if _norm(quote) not in nd:
        return False, "quote is not verbatim in the document"
    return True, "ok"


def extract_from_doc(counterparty: str, doc: dict, *, model: str | None = None, call=None) -> dict | None:
    if call is None:
        from ...integrations.openai_llm import _call_claude as call  # type: ignore
    content = str(doc.get("content") or "")[:MAX_CHARS]
    if len(content) < 300:
        return None
    try:
        out = call(SYSTEM, f"COMPANY: {counterparty}\nDOCUMENT: {doc.get('title') or doc.get('source')} ({doc.get('published_at')})\n\n{content}",
                   SCHEMA, model or EXTRACT_MODEL) or {}
    except Exception as e:
        log.warning("cross-entity extraction %s %s: %s", counterparty, doc.get("source_ref"), e)
        return {"items": [], "rejected": {}, "_failed": True, "errors": [{
            "source": "cross_entity",
            "provider": "Anthropic" if "anthropic" in str(e).lower() or "claude" in (model or EXTRACT_MODEL).lower() else "LLM",
            "model": model or EXTRACT_MODEL,
            "ref": str(doc.get("source_ref") or "")[:120],
            "message": str(e)[:500],
        }]}
    items, rejected = [], {}
    for item in ((out or {}).get("items") or [])[:8]:
        ok, why = validate_item(item, content)
        if not ok:
            rejected[why] = rejected.get(why, 0) + 1
            continue
        quote = str(item.get("quote") or "").strip()
        desc = str(item.get("description") or "").strip()
        is_g = str(item.get("is_guidance") or "").strip().lower() in ("true", "1", "yes") or bool(_GUIDANCE.search(quote))
        d = str(item.get("direction") or "none").strip().lower()
        items.append({"kind": str(item["kind"]).strip().lower(), "title": str(item["title"]).strip()[:160], "description": desc[:500],
                      "quote": quote[:400], "direction": d if d in DIRECTIONS else "none",
                      "quantified": bool(re.search(r"\d", title_desc := (str(item.get("title") or "") + " " + desc))), "is_guidance": is_g})
    return {"items": items, "rejected": rejected}


def extract_counterparty(counterparty: str, conn, region: str = "us", *, model: str | None = None, call=None) -> dict[str, Any]:
    """Read every document of the counterparty not yet read. One model call
    per new document; a document with nothing in it is remembered as read."""
    cp = counterparty.upper()
    stats: dict[str, Any] = {"counterparty": cp, "calls": 0, "documents": 0, "claims": 0, "rejected": {}, "errors": []}
    try:
        have = {r[0] for r in conn.execute(text("SELECT DISTINCT source_ref FROM driver_cross_entity_claims WHERE counterparty = :c AND region = :r"),
                                           {"c": cp, "r": region}).fetchall()}
    except Exception as e:
        conn.rollback()
        return {**stats, "ok": False, "error": str(e)[:120]}
    for d in _documents(conn, cp, region):
        if d["source_ref"] in have:
            continue
        r = extract_from_doc(cp, d, model=model, call=call)
        stats["calls"] += 1
        if r is None:
            continue
        if r.get("_failed"):
            stats.setdefault("errors", []).extend(r.get("errors") or [])
            continue
        rows = r["items"] or [{"kind": "none", "title": "__read__", "description": "", "quote": "", "direction": "none", "quantified": False, "is_guidance": False}]
        try:
            with conn.begin_nested():
                for it in rows:
                    conn.execute(text("""INSERT INTO driver_cross_entity_claims (counterparty, region, source, source_ref, filed, url, kind, title, description, quote, direction, quantified, is_guidance, model, extracted_at)
                                         VALUES (:c, :r, :s, :ref, :f, :u, :k, :t, :d, :q, :dir, :qn, :g, :m, :now)"""),
                                 {"c": cp, "r": region, "s": d["source"], "ref": d["source_ref"], "f": d["published_at"] or None, "u": d.get("url"),
                                  "k": it["kind"], "t": it["title"], "d": it["description"], "q": it["quote"], "dir": it["direction"],
                                  "qn": bool(it["quantified"]), "g": bool(it["is_guidance"]), "m": model or EXTRACT_MODEL,
                                  "now": datetime.now(timezone.utc).isoformat()})
            conn.commit()
            stats["documents"] += 1
            stats["claims"] += len(r["items"])
            for k, v in (r.get("rejected") or {}).items():
                stats["rejected"][k] = stats["rejected"].get(k, 0) + v
        except Exception as e:
            conn.rollback()
            log.warning("cross-entity persist %s/%s: %s", cp, d.get("source_ref"), e)
    stats["ok"] = True
    return stats


def claims_of(conn, counterparty: str, region: str = "us", *, limit: int = 60) -> list[dict]:
    try:
        rows = conn.execute(text("""SELECT source, source_ref, filed, url, kind, title, description, quote, direction, quantified, is_guidance
                                    FROM driver_cross_entity_claims WHERE counterparty = :c AND region = :r AND kind <> 'none'
                                    ORDER BY filed DESC, id DESC LIMIT :n"""), {"c": counterparty.upper(), "r": region, "n": limit}).fetchall()
    except Exception:
        conn.rollback()
        return []
    return [{"source": r[0], "source_ref": r[1], "filed": r[2], "url": r[3], "kind": r[4], "title": r[5], "description": r[6],
             "quote": r[7], "direction": r[8], "quantified": bool(r[9]), "is_guidance": bool(r[10])} for r in rows]


def refresh_cross_entity(supplier: str, conn, region: str = "us", *, model: str | None = None, call=None) -> dict[str, Any]:
    """For a supplier with pairs: make sure each counterparty's documents are
    cached (releases and material 8-Ks; the 10-Q MD&A comes from the loader),
    then read the unread ones. Never raises."""
    sup = supplier.upper()
    pairs = counterparties_of(sup, conn)
    if not pairs:
        return {"ok": True, "supplier": sup, "counterparties": 0}
    from .press_releases import refresh_material_8ks, refresh_press_releases
    out: dict[str, Any] = {"ok": True, "supplier": sup, "counterparties": len(pairs), "read": {}, "skipped": []}
    for cp, meta in pairs.items():
        # Seeded and category pairs earn a fetch; a pair resolved from a
        # noisy edge (a named partner the 10-K mentions once) is read only
        # if its documents are already on file, so an edge like "Reddit" as
        # a supplier does not cost a fetch and a model read.
        seeded = meta.get("via") == "seeded" or str(meta.get("via") or "").startswith("edge:") and any(
            cat in str(meta.get("via") or "").lower() for cat in CATEGORY_MEMBERS)
        if not seeded and not _documents(conn, cp, region, limit_each=1):
            out["skipped"].append(cp)
            continue
        if seeded:
            try:
                refresh_press_releases(cp, conn, region)
                refresh_material_8ks(cp, conn, region)
            except Exception as e:
                log.debug("cross-entity docs %s: %s", cp, e)
        st = extract_counterparty(cp, conn, region, model=model, call=call)
        out["read"][cp] = {k: st.get(k) for k in ("calls", "documents", "claims")}
    return out
