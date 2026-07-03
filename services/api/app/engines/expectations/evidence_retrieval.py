# app/engines/expectations/evidence_retrieval.py
"""Expectations Engine Phase 3 (PR-3.1) — dated-snippet evidence retrieval.

Given a symbol, this module produces a small set (~10) of DATED evidence
snippets drawn from the company's own SEC filing text (`company_docs`) and
recent news (`news_articles_raw` + classified `news_events`). Each snippet
carries its own `published_at` date so a later PIT/anchor filter can keep
only pre-anchor evidence, and so the blind-pack grader seats can reason
about recency.

Two-stage design:

  1. Haiku query-gen (single completion, NO tool loop) — the model is given
     ONLY the symbol + sector + a list of the section/headline surfaces
     available (never any price, target, rating, or verdict) and asked for a
     handful of focused retrieval queries. This is optional: gated by
     `XE_EVIDENCE_RETRIEVAL_ENABLED` and degrades to a deterministic default
     query set on any failure or when the flag is off.

  2. Deterministic retrieval + rank + distill — pull candidate rows from
     `company_docs` / news filtered to `published_at <= as_of` (anchor-aware),
     score each candidate by query-term overlap × recency × source-credibility,
     take the top-N, and cut a bounded snippet from each. Pure Python; no LLM.

Anti-leakage: the retrieved snippets are RAW disclosure/news text; the blind
pack linter (quant_briefing._blind_pack_lint) is applied to them by the
caller before they enter a blind pack, and this module additionally strips a
conservative set of price-like lines from each snippet (defence in depth).

Returns a dict, NEVER raises. Degrades to `{"ok": True, "snippets": []}` on
any failure (missing table, no API key, LLM error, empty data).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ...core.config import settings
from ...db import get_engine
from .common import _to_dt, _day_end

log = logging.getLogger(__name__)

# How many candidate rows to pull from each source before ranking.
_MAX_DOC_CANDIDATES = 60
_MAX_NEWS_CANDIDATES = 80
# Final distilled snippet count.
_DEFAULT_TOP_N = 10
# Per-snippet character budget (bounded so the pack stays compact + hashable).
_SNIPPET_CHARS = 600
# Minimum filing-section length to be a retrieval candidate — filters junk /
# fragment rows without excluding a genuinely short but real section or news
# item (the extraction engines gate at 2000-3000 for a full 10-K section, but
# a distillable evidence snippet can come from a much shorter surface).
_MIN_DOC_CONTENT_CHARS = 200
# Filing sections worth distilling — the forward-looking, evidence-dense ones.
_DOC_SECTIONS = (
    "ITEM_1A_RISK_FACTORS",
    "ITEM_7_MDA",
    "ITEM_2_MDA_10Q",
    "ITEM_1_BUSINESS",
)

# Source-credibility weights for ranking (news). Filing text is always the
# highest-credibility surface (company-attested), so it gets a fixed high base.
_DOC_CREDIBILITY = 1.0
_NEWS_CREDIBILITY = 0.55
# PR-wire / press-release sources are down-weighted (promotional).
_PRWIRE_HINTS = ("pr newswire", "prnewswire", "business wire", "businesswire",
                 "globe newswire", "globenewswire", "accesswire", "pr-wire")

# Deterministic fallback query set — used when Haiku query-gen is off or fails.
_FALLBACK_QUERIES = (
    "revenue growth demand outlook",
    "margin cost pricing",
    "competition market share",
    "regulatory risk litigation",
    "guidance capital allocation",
    "product segment expansion",
)

# ── Anti-leakage snippet scrubber (defence-in-depth) ────────────────────────
# Kept deliberately conservative: strip any LINE that carries a price-like
# token so a raw filing/news snippet can't smuggle a number the grader could
# anchor on. The authoritative firewall is quant_briefing._blind_pack_lint;
# this is a local pre-filter so retrieval never emits an obviously leaky line.
_PRICE_LINE_PATTERNS = [
    re.compile(r"\$\s?\d"),                                   # $12, $ 12
    re.compile(r"\bprice target\b", re.I),
    re.compile(r"\bpt\b\s*[:=]?\s*\$?\d", re.I),              # "PT $250" / "PT: 250"
    re.compile(r"\bfair value\b", re.I),
    re.compile(r"\btarget price\b", re.I),
    re.compile(r"\b(?:over|under)weight\b", re.I),
    re.compile(r"\b(?:buy|sell|hold)\s+rating\b", re.I),
    re.compile(r"\brating(?:s)?\s*[:=]", re.I),
    re.compile(r"\bupgrade[ds]?\s+to\b", re.I),
    re.compile(r"\bdowngrade[ds]?\s+to\b", re.I),
    re.compile(r"\btrades?\s+at\b.*\d", re.I),
    re.compile(r"\bshare price\b", re.I),
    re.compile(r"\bstock (?:rose|fell|jumped|dropped|gained|slid|surged|plunged)\b", re.I),
    re.compile(r"\d+\s*x\s+(?:earnings|ebitda|sales|revenue|fcf)\b", re.I),  # "25x earnings"
    re.compile(r"\bmarket cap\b", re.I),
]


def _is_price_leaky_line(line: str) -> bool:
    return any(p.search(line) for p in _PRICE_LINE_PATTERNS)


def _scrub_snippet(text_in: str) -> str:
    """Drop price-leaky lines/sentences from a raw snippet. Conservative —
    prefer dropping a borderline line over letting a number through."""
    if not text_in:
        return ""
    # Split on both newlines and sentence boundaries so a leaky clause inside
    # a paragraph is dropped, not just a whole line.
    chunks = re.split(r"(?<=[.!?])\s+|\n+", text_in)
    kept = [c.strip() for c in chunks if c.strip() and not _is_price_leaky_line(c)]
    return " ".join(kept).strip()


# ---------------------------------------------------------------------------
# Stage 1 — Haiku query generation (single-shot, optional, degrade-to-default)
# ---------------------------------------------------------------------------

_QUERY_SYSTEM = """You generate short keyword search queries used to retrieve
forward-looking EVIDENCE about a public company from its SEC filings and
recent news. You are given ONLY the company's ticker, sector, and the list of
document surfaces available — deliberately NO price, no valuation, no analyst
rating, no verdict. Do not ask for or infer any of those.

Return 4-8 focused retrieval queries. Each query is 2-5 keywords targeting a
distinct evidence axis relevant to the company's future fundamentals:
demand/growth drivers, margins/costs, competition, regulation, capital
allocation, segment/product dynamics, secular risks or tailwinds. Prefer
concrete nouns over generic words. Do NOT include the ticker in the queries.
Do NOT include any dollar amount, price, multiple, or rating term."""

_QUERY_SCHEMA = {
    "queries": "list of 4-8 short keyword strings (2-5 words each), no prices/ratings/tickers",
}


def _gen_queries(symbol: str, sector: str | None,
                 available_surfaces: list[str]) -> list[str]:
    """Ask Haiku for retrieval queries. Single completion, no tool loop.
    Returns the deterministic fallback set on any failure or when disabled."""
    if not getattr(settings, "XE_EVIDENCE_RETRIEVAL_ENABLED", False):
        return list(_FALLBACK_QUERIES)
    try:
        from ...integrations.openai_llm import complete_json
        surfaces = ", ".join(available_surfaces[:20]) or "SEC filings, news"
        user = (
            f"Company sector: {sector or 'Unknown'}.\n"
            f"Available evidence surfaces: {surfaces}.\n"
            "Generate the retrieval queries."
        )
        raw = complete_json(
            "xe_evidence_retrieval",
            system=_QUERY_SYSTEM,
            user=user,
            schema_hint=_QUERY_SCHEMA,
            model=getattr(settings, "XE_EVIDENCE_RETRIEVAL_MODEL", "claude-haiku-4-5"),
        )
        qs = raw.get("queries") if isinstance(raw, dict) else None
        if isinstance(qs, str):
            try:
                qs = json.loads(qs)
            except json.JSONDecodeError:
                qs = [qs]
        out: list[str] = []
        for q in (qs or []):
            s = str(q or "").strip()
            # Reject any query that smuggled a price/rating token.
            if s and not _is_price_leaky_line(s):
                out.append(s[:80])
        out = out[:8]
        return out or list(_FALLBACK_QUERIES)
    except Exception as e:
        log.debug("evidence_retrieval query-gen(%s) failed: %s", symbol, e)
        return list(_FALLBACK_QUERIES)


# ---------------------------------------------------------------------------
# Stage 2 — deterministic candidate pull + rank + distill
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]{2,}")


def _tokenize(s: str) -> set[str]:
    return {w.lower() for w in _WORD_RE.findall(s or "")}


def _aware(dt: datetime | None) -> datetime | None:
    """Normalize to a tz-aware (UTC) datetime. common._to_dt returns NAIVE for a
    date-only string like '2026-01-15' (its tz-add only fires on datetime
    inputs), which would blow up subtraction against a tz-aware as_of. Force
    UTC so all arithmetic is homogeneous."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _recency_weight(published_at: Any, as_of_dt: datetime) -> float:
    """1.0 for same-day, decaying to ~0.2 at 3 years. Undated → 0.3."""
    pd = _aware(_to_dt(published_at))
    if pd is None:
        return 0.3
    age_days = max((as_of_dt - pd).days, 0)
    # Half-life ~365 days, floored.
    return max(0.2, 0.5 ** (age_days / 365.0))


def _best_window(content: str, query_tokens: set[str]) -> str:
    """Pick the most query-relevant ~_SNIPPET_CHARS window of `content`.
    Deterministic: slides in fixed steps, scores by token overlap, ties
    broken by earliest position."""
    if not content:
        return ""
    if len(content) <= _SNIPPET_CHARS:
        return content.strip()
    step = _SNIPPET_CHARS // 2
    best_score = -1
    best_start = 0
    for start in range(0, max(len(content) - _SNIPPET_CHARS + 1, 1), step):
        window = content[start:start + _SNIPPET_CHARS]
        score = len(_tokenize(window) & query_tokens)
        if score > best_score:
            best_score = score
            best_start = start
    # Snap to a whitespace boundary so we don't cut mid-word.
    snippet = content[best_start:best_start + _SNIPPET_CHARS]
    return snippet.strip()


def _pull_doc_candidates(conn, symbol: str, as_of_dt: datetime) -> list[dict[str, Any]]:
    """Candidate filing snippets from company_docs (anchor-filtered)."""
    try:
        rows = conn.execute(text(f"""
            SELECT section, content, published_at, title, source
            FROM company_docs
            WHERE symbol = :s
              AND section IN :secs
              AND content IS NOT NULL
              AND LENGTH(content) > :minlen
              AND (published_at IS NULL OR published_at <= :cutoff)
            ORDER BY published_at DESC NULLS LAST
            LIMIT :lim
        """.replace(":secs", "(" + ",".join(f"'{s}'" for s in _DOC_SECTIONS) + ")")),
            {"s": symbol.upper(), "cutoff": _day_end(as_of_dt),
             "lim": _MAX_DOC_CANDIDATES, "minlen": _MIN_DOC_CONTENT_CHARS},
        ).fetchall()
    except Exception as e:
        log.debug("evidence_retrieval doc pull(%s) failed: %s", symbol, e)
        return []
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append({
            "source": "company_docs",
            "section": str(r[0] or ""),
            "content": str(r[1] or ""),
            "published_at": r[2],
            "title": str(r[3] or ""),
            "credibility": _DOC_CREDIBILITY,
        })
    return out


def _pull_news_candidates(conn, symbol: str, as_of_dt: datetime) -> list[dict[str, Any]]:
    """Candidate news snippets, joined to any classified material event so the
    rationale/event_type enriches the text. Anchor-filtered on published_at."""
    # Try the enriched join first (news_events); fall back to raw articles.
    rows: list[Any] = []
    try:
        rows = conn.execute(text("""
            SELECT a.published_at, a.headline, a.body_excerpt, a.source,
                   e.event_type, e.rationale
            FROM news_event_symbol_link l
            JOIN news_events e ON e.article_id = l.article_id
            JOIN news_articles_raw a ON a.id = l.article_id
            WHERE l.symbol = :s
              AND a.published_at <= :cutoff
            ORDER BY a.published_at DESC
            LIMIT :lim
        """), {"s": symbol.upper(), "cutoff": _day_end(as_of_dt),
               "lim": _MAX_NEWS_CANDIDATES}).fetchall()
    except Exception as e:
        log.debug("evidence_retrieval news-events pull(%s) failed: %s", symbol, e)
        rows = []

    if not rows:
        # Fallback: raw articles keyed by the symbol hint.
        try:
            rows = conn.execute(text("""
                SELECT published_at, headline, body_excerpt, source, NULL, NULL
                FROM news_articles_raw
                WHERE (related_symbols_hint = :s
                       OR related_symbols_hint LIKE :like_mid
                       OR related_symbols_hint LIKE :like_start
                       OR related_symbols_hint LIKE :like_end)
                  AND published_at <= :cutoff
                ORDER BY published_at DESC
                LIMIT :lim
            """), {"s": symbol.upper(),
                   "like_mid": f"%,{symbol.upper()},%",
                   "like_start": f"{symbol.upper()},%",
                   "like_end": f"%,{symbol.upper()}",
                   "cutoff": _day_end(as_of_dt),
                   "lim": _MAX_NEWS_CANDIDATES}).fetchall()
        except Exception as e:
            log.debug("evidence_retrieval news-raw pull(%s) failed: %s", symbol, e)
            rows = []

    out: list[dict[str, Any]] = []
    for r in rows:
        headline = str(r[1] or "")
        body = str(r[2] or "")
        et = str(r[4] or "") if len(r) > 4 else ""
        rationale = str(r[5] or "") if len(r) > 5 else ""
        source = str(r[3] or "")
        cred = _NEWS_CREDIBILITY
        low_src = source.lower()
        if any(h in low_src for h in _PRWIRE_HINTS):
            cred *= 0.5
        # Compose the retrievable text: headline + rationale + body.
        parts = [p for p in (headline, rationale, body) if p]
        content = " — ".join(parts)
        out.append({
            "source": "news",
            "section": et or "news",
            "content": content,
            "published_at": r[0],
            "title": headline,
            "credibility": cred,
        })
    return out


def retrieve_evidence(
    symbol: str,
    region: str = "us",
    *,
    as_of: Any = None,
    top_n: int = _DEFAULT_TOP_N,
    conn: Any = None,
) -> dict[str, Any]:
    """Retrieve + rank + distill ~`top_n` DATED evidence snippets for `symbol`.

    Anchor-aware: when `as_of` is provided, only evidence with
    `published_at <= as_of` is eligible (PIT-safe; Phase 5.2 blind-PIT needs
    this — wired now even though nothing passes it yet). `as_of=None` means
    "now".

    Returns:
        {
          "ok": bool,
          "symbol": str,
          "as_of": str | None,
          "queries": [str, ...],          # the retrieval queries used
          "snippets": [                    # ranked, distilled, price-scrubbed
            {"id": str, "source": "company_docs"|"news", "section": str,
             "published_at": str|None, "title": str, "text": str, "score": float},
            ...
          ],
          "n": int,
        }

    Never raises. Degrades to an empty snippet list on any failure.
    """
    sym = (symbol or "").strip().upper()
    as_of_dt = _aware(_to_dt(as_of)) or datetime.now(timezone.utc)
    as_of_iso = as_of_dt.isoformat() if as_of is not None else None

    empty = {"ok": True, "symbol": sym, "as_of": as_of_iso,
             "queries": [], "snippets": [], "n": 0}
    if not sym:
        return empty

    owns_conn = conn is None
    try:
        if owns_conn:
            eng = get_engine()
            conn = eng.connect()
    except Exception as e:
        log.debug("evidence_retrieval(%s) connect failed: %s", sym, e)
        return empty

    try:
        # Pull candidates (each pull swallows its own errors → [] on failure).
        doc_cands = _pull_doc_candidates(conn, sym, as_of_dt)
        news_cands = _pull_news_candidates(conn, sym, as_of_dt)
        candidates = doc_cands + news_cands
        if not candidates:
            return {**empty, "queries": list(_FALLBACK_QUERIES)}

        # Stage 1 — query generation (Haiku or fallback). Sector is looked up
        # cheaply; a failure just yields None (fallback queries still work).
        sector = _lookup_sector(conn, sym)
        surfaces = sorted({c["section"] for c in candidates if c.get("section")})
        queries = _gen_queries(sym, sector, surfaces)
        query_tokens = set()
        for q in queries:
            query_tokens |= _tokenize(q)

        # Stage 2 — rank each candidate by overlap × recency × credibility.
        ranked: list[tuple[float, dict[str, Any]]] = []
        for c in candidates:
            content = c["content"]
            overlap = len(_tokenize(content) & query_tokens)
            # Normalize overlap softly so long docs don't dominate purely by size.
            overlap_score = overlap / (1.0 + overlap) if overlap else 0.0
            rec = _recency_weight(c.get("published_at"), as_of_dt)
            score = (0.15 + overlap_score) * rec * c["credibility"]
            ranked.append((score, c))
        # Deterministic ordering: score desc, then recency desc, then section.
        ranked.sort(
            key=lambda t: (
                round(t[0], 6),
                _aware(_to_dt(t[1].get("published_at"))) or datetime.min.replace(tzinfo=timezone.utc),
                t[1].get("section", ""),
            ),
            reverse=True,
        )

        snippets: list[dict[str, Any]] = []
        seen_hashes: set[str] = set()
        for score, c in ranked:
            if len(snippets) >= int(top_n):
                break
            window = _best_window(c["content"], query_tokens)
            scrubbed = _scrub_snippet(window)
            if len(scrubbed) < 40:
                continue  # too little survives scrubbing → skip
            import hashlib
            dedup_key = hashlib.sha256(scrubbed[:200].encode("utf-8", "ignore")).hexdigest()[:16]
            if dedup_key in seen_hashes:
                continue
            seen_hashes.add(dedup_key)
            pub = c.get("published_at")
            pub_str = (_to_dt(pub).strftime("%Y-%m-%d") if _to_dt(pub) else None)
            snippets.append({
                "id": dedup_key,
                "source": c["source"],
                "section": c.get("section", ""),
                "published_at": pub_str,
                "title": (c.get("title") or "")[:160],
                "text": scrubbed[:_SNIPPET_CHARS],
                "score": round(float(score), 4),
            })

        return {
            "ok": True,
            "symbol": sym,
            "as_of": as_of_iso,
            "queries": queries,
            "snippets": snippets,
            "n": len(snippets),
        }
    except Exception as e:
        log.warning("evidence_retrieval(%s) failed: %s", sym, e)
        return empty
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _lookup_sector(conn, symbol: str) -> str | None:
    """Cheap sector lookup for query-gen context. None on any failure."""
    for tbl, col in (("company_profiles", "sector"),
                     ("screen_results", "sector")):
        try:
            row = conn.execute(
                text(f"SELECT {col} FROM {tbl} WHERE symbol = :s "
                     f"AND {col} IS NOT NULL LIMIT 1"),
                {"s": symbol.upper()},
            ).fetchone()
            if row and row[0]:
                return str(row[0])
        except Exception:
            continue
    return None
