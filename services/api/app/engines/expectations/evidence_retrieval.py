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
import unicodedata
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
# Final distilled snippet count (module default). The effective count is
# resolved via _resolve_top_n() so a deploy can MODESTLY widen the pack breadth
# through XE_EVIDENCE_RETRIEVAL_TOP_N without a code change; the default is 10
# so ship-dark width is unchanged.
_DEFAULT_TOP_N = 10
# Hard ceiling on the resolved top-N so a mis-set env can't blow the pack size
# (and thus the LLM-seat token cost) unbounded. Widening is meant to be MODEST.
_MAX_TOP_N = 20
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
#
# The patterns are anchored on ASCII, so text is NFKC-normalized + zero-width-
# stripped BEFORE it reaches them (folds fullwidth ＄ → $, kills ZWSP-spliced
# numbers). Kept broadly in sync with quant_briefing._LEAK_PATTERNS.
_PRICE_LINE_PATTERNS = [
    re.compile(r"\$\s?\d"),                                   # $12, $ 12
    re.compile(r"[€£¥]\s?\d"),                                # €182.50, £300, ¥1,208
    re.compile(r"\bUSD\s?\d", re.I),                          # "USD 300"
    re.compile(r"\d[\d,\.]*\s?USD\b", re.I),                  # "300 USD"
    re.compile(r"\bprice target\b", re.I),
    re.compile(r"\bpt\b\s*[:=]?\s*\$?\d", re.I),              # "PT $250" / "PT: 250"
    re.compile(r"\bfair value\b", re.I),
    re.compile(r"\btarget price\b", re.I),
    re.compile(r"\btarget of\b\s*[\$€£¥]?\s*\d", re.I),
    re.compile(r"\bobjective\b\s*(?:of|to)\s*[\$€£¥]?\s*\d", re.I),
    re.compile(r"\bobjective\b", re.I),
    re.compile(r"\b(?:worth|valued at)\b\s*[\$€£¥]?\s*\d", re.I),
    re.compile(r"\b(?:over|under)weight\b", re.I),
    re.compile(r"\b(?:sector|market)[\s-]?perform\b", re.I),
    re.compile(r"\b(?:buy|sell|hold)\s+rating\b", re.I),
    re.compile(r"\brating(?:s)?\s*[:=]", re.I),
    re.compile(r"\bupgrade[ds]?\s+to\b", re.I),
    re.compile(r"\bdowngrade[ds]?\s+to\b", re.I),
    re.compile(r"\breiterat(?:e|es|ed|ing)\b", re.I),
    re.compile(r"\b(?:cut|raised|lowered|moved)\s+to\s+(?:neutral|buy|sell|hold|overweight|underweight|outperform|underperform)\b", re.I),
    re.compile(r"\bturned\s+(?:positive|negative|bullish|bearish)\b", re.I),
    re.compile(r"\b(?:POSITIVE|NEGATIVE|NEUTRAL)\b"),         # ALL-CAPS verdict enum
    # A lowercase stance is only a leak in analyst-stance CONTEXT ("the desk
    # stays neutral", "prior verdict was positive") — a bare "positive" in
    # fundamental narrative ("growth was positive") is blind-safe, so we
    # context-anchor rather than blanket-scrub it.
    re.compile(
        r"\b(?:verdict|stance|rated|desk|analysts?|remains?|stays?|stayed|"
        r"turned|reiterat\w*|call)\b[^.?!]{0,40}?\b(?:positive|negative|neutral|bullish|bearish)\b",
        re.I),
    re.compile(r"\btrades?\s+at\b", re.I),
    re.compile(r"\bpriced\s+at\b\s*[\$€£¥]?\s*\d", re.I),
    re.compile(r"\bchanged\s+hands\b", re.I),
    re.compile(r"\bclos(?:e|es|ed|ing)\b\s+(?:at|around|near)\b(?:\s+\w+){0,3}?\s*[\$€£¥]?\s*\d", re.I),
    re.compile(r"\b(?:hits?|lifts?|climbs?\s+to|rises?\s+to|falls?\s+to)\b\s*[\$€£¥]?\s*\d", re.I),
    re.compile(r"\d[\d,\.]*\s*%\s*(?:higher|lower|upside|downside|appreciation|gain|return)\b", re.I),
    re.compile(r"\b(?:up|down)side\b", re.I),
    re.compile(r"\bshare price\b", re.I),
    re.compile(r"\bstock (?:rose|fell|jumped|dropped|gained|slid|surged|plunged|climbed|sank|rallied|tumbled|soared|dipped)\b", re.I),
    re.compile(r"\d+(?:\.\d+)?\s*x\s+(?:earnings|ebitda|sales|revenue|fcf)\b", re.I),  # "25x earnings"
    re.compile(r"\b\d+(?:\.\d+)?\s*x\b.{0,40}\beps\b", re.I),  # "18x FY26 EPS"
    re.compile(r"\beps\s+of\b\s*[\$€£¥]?\s*\d", re.I),
    re.compile(r"\bmarket cap\b", re.I),
]

# Zero-width + BOM chars a leaker could splice into a number to break a regex.
_ZERO_WIDTH_RE = re.compile("[​‌‍﻿]")
# A number token for the spot-proximity redactor (optional currency prefix).
_NUMBER_TOKEN_RE = re.compile(r"[\$€£¥]?\s?\d[\d,]*(?:\.\d+)?")


def _normalize_text(s: str) -> str:
    """NFKC-normalize + strip zero-width chars so ASCII-anchored patterns catch
    fullwidth/ZWSP evasions. Never raises."""
    if not s:
        return ""
    try:
        return _ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFKC", s))
    except Exception:
        return s


def _parse_number(tok: str) -> float | None:
    """Parse a matched number token → float (strip $ € £ ¥ USD, commas)."""
    if not tok:
        return None
    cleaned = re.sub(r"[\$€£¥,\s]", "", tok)
    cleaned = re.sub(r"(?i)usd", "", cleaned)
    if not cleaned or cleaned in (".", "-"):
        return None
    try:
        return float(cleaned)
    except (TypeError, ValueError):
        return None


def _redact_near_spot(text_in: str, spot: float | None, band: float) -> str:
    """Redact any numeric token within ±band of `spot` (catches bare decimals,
    comma numbers, FX prices, multiple-implied prices — they all resolve to a
    number near spot). No-op when spot is unavailable. Over-redaction is safe.
    Never raises."""
    if not text_in or not spot or spot <= 0:
        return text_in or ""
    try:
        lo = spot * (1.0 - band)
        hi = spot * (1.0 + band)

        def _sub(m: "re.Match[str]") -> str:
            val = _parse_number(m.group(0))
            if val is not None and lo <= val <= hi:
                return "[redacted]"
            return m.group(0)

        return _NUMBER_TOKEN_RE.sub(_sub, text_in)
    except Exception:
        return text_in


def _pack_spot_band() -> float:
    """Fractional ±band for the spot-proximity redactor. Default 0.30."""
    try:
        v = float(getattr(settings, "XE_PACK_SPOT_BAND", 0.30) or 0.30)
        return v if v > 0 else 0.30
    except (TypeError, ValueError):
        return 0.30


def _resolve_top_n(requested: int) -> int:
    """Resolve the effective distilled-snippet count.

    When the caller passes the module default (`_DEFAULT_TOP_N`), honour the
    env-configurable `XE_EVIDENCE_RETRIEVAL_TOP_N` (Track-B1 breadth knob) so a
    deploy can MODESTLY widen the pack without a code change. An explicit
    non-default `requested` (e.g. a test or a caller that already threaded a
    specific value) wins over the env. Clamped to [1, _MAX_TOP_N] so a mis-set
    env can neither zero out the pack nor blow LLM-seat token cost unbounded.

    SAFETY: this only changes HOW MANY snippets are distilled — every snippet
    still flows through _scrub_snippet (+ spot-proximity redaction) here and
    quant_briefing._blind_pack_lint in build_pack before any seat sees it. A
    wider pack cannot bypass the price-blindness firewall.
    """
    try:
        req = int(requested)
    except (TypeError, ValueError):
        req = _DEFAULT_TOP_N
    if req != _DEFAULT_TOP_N:
        eff = req
    else:
        try:
            eff = int(getattr(settings, "XE_EVIDENCE_RETRIEVAL_TOP_N", _DEFAULT_TOP_N))
        except (TypeError, ValueError):
            eff = _DEFAULT_TOP_N
    return max(1, min(eff, _MAX_TOP_N))


# ── Co-occurrence leak detection (keyword + a price number, NOT adjacent) ────
# The adjacency-anchored patterns above miss a price target when the keyword and
# number have words between them ("PT bumped to 450"). For the UNAMBIGUOUS
# price-specific keywords we flag on CO-OCCURRENCE (keyword + a plain price-like
# number in the same sentence). Kept in sync with quant_briefing.
_COOCCUR_KEYWORDS = [
    ("cooc_price_target", re.compile(r"\bprice\s+targets?\b", re.I)),
    ("cooc_pt", re.compile(r"\bPT\b")),
    ("cooc_objective", re.compile(r"\bobjective\b", re.I)),
    ("cooc_fair_value", re.compile(r"\bfair\s+value\b", re.I)),
    ("cooc_intrinsic_value", re.compile(r"\bintrinsic\s+value\b", re.I)),
    ("cooc_worth_share", re.compile(r"\bworth\b.{0,30}?\b(?:a|per)\s+share\b", re.I)),
    ("cooc_per_share", re.compile(r"\bper\s+share\b|\ba\s+share\b|\bapiece\b", re.I)),
    ("cooc_changed_hands", re.compile(r"\bchanged\s+hands\b", re.I)),
    ("cooc_price_verb", re.compile(
        r"\b(?:closes?|closed|settled|quoted|fetch(?:es)?|reaching|reaches)\b", re.I)),
    ("cooc_target_verb", re.compile(
        r"\btargets?\b.{0,20}?\b(?:at|to|of|set|raised|bumped|lifted|cut)\b"
        r"|\b(?:set|raised|bumped|lifted|cut)\b.{0,20}?\btargets?\b", re.I)),
]
_PRICE_NUM_CANDIDATE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def _has_price_number(s: str) -> bool:
    """True if `s` has a plain price-like number that is NOT a bare percentage
    and NOT a lone 4-digit year."""
    for m in _PRICE_NUM_CANDIDATE.finditer(s):
        if s[m.end():m.end() + 1] == "%":
            continue
        if _YEAR_RE.fullmatch(m.group(0)):
            continue
        return True
    return False


def _price_cooccurrence_leak(s: str) -> str | None:
    """Return the co-occurrence keyword name if `s` pairs an unambiguous
    price-specific keyword with a price-like number; else None."""
    if not _has_price_number(s):
        return None
    for name, pat in _COOCCUR_KEYWORDS:
        if pat.search(s):
            return name
    return None


def _is_price_leaky_line(line: str) -> bool:
    return (any(p.search(line) for p in _PRICE_LINE_PATTERNS)
            or _price_cooccurrence_leak(line) is not None)


def _scrub_snippet(text_in: str, spot: float | None = None,
                   band: float | None = None) -> str:
    """Drop price-leaky lines/sentences from a raw snippet, then redact any
    number near `spot`. Conservative — prefer dropping a borderline line over
    letting a number through. NFKC-normalizes first so fullwidth/ZWSP evasions
    are folded before the ASCII patterns run."""
    if not text_in:
        return ""
    norm = _normalize_text(text_in)
    # Split on both newlines and sentence boundaries so a leaky clause inside
    # a paragraph is dropped, not just a whole line.
    chunks = re.split(r"(?<=[.!?])\s+|\n+", norm)
    kept = [c.strip() for c in chunks if c.strip() and not _is_price_leaky_line(c)]
    out = " ".join(kept).strip()
    # Spot-proximity catch-all: redact bare numbers near spot that the pattern
    # set never named (247.83, 1,208, a multiple-implied price).
    if spot:
        out = _redact_near_spot(out, spot, band if band is not None else _pack_spot_band())
    return out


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


# ── Retrieval determinism (Stage B) ─────────────────────────────────────────
# Haiku query-gen is non-deterministic: the SAME (symbol, as_of) yields
# DIFFERENT queries → different snippets → a different pack content_hash on
# every run, which breaks the immutable pack store's dedup + any replay /
# perturbation-harness reproducibility. We make it reproducible by CACHING the
# resolved queries keyed by a deterministic hash of (symbol, as_of, sector,
# sorted-surfaces): the first call for a given key generates + persists them,
# every later call reuses them. Two tiers — a process-local memo (cheap, always
# on) in front of an optional persistent table (evidence_query_cache) for
# cross-process reproducibility. Both degrade silently to a fresh gen on any
# failure, and the deterministic fallback set is itself already reproducible.
import hashlib as _hashlib

# process-local memo: {input_hash: [queries]}
_QUERY_MEMO: dict[str, list[str]] = {}


def _query_input_hash(symbol: str, as_of_key: str, sector: str | None,
                      surfaces: list[str]) -> str:
    """Deterministic key over the inputs that determine the query set. Same
    inputs → same key → same cached queries → same snippets → same
    content_hash."""
    blob = "|".join([
        (symbol or "").upper(),
        as_of_key or "now",
        (sector or "").lower(),
        ",".join(sorted(str(s) for s in (surfaces or []))[:20]),
    ])
    return _hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def _cache_read_queries(conn, input_hash: str) -> list[str] | None:
    """Read cached queries from evidence_query_cache. Savepoint-isolated so a
    missing table can't poison a shared Postgres transaction. None on miss."""
    if conn is None:
        return None
    try:
        with conn.begin_nested():
            row = conn.execute(
                text("SELECT queries_json FROM evidence_query_cache "
                     "WHERE input_hash = :h"),
                {"h": input_hash},
            ).fetchone()
    except Exception as e:
        log.debug("evidence_query_cache read(%s) miss/err: %s", input_hash, e)
        return None
    if not row or row[0] is None:
        return None
    raw = row[0]
    try:
        qs = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return None
    if isinstance(qs, list):
        return [str(q)[:80] for q in qs if str(q).strip()]
    return None


def _cache_write_queries(conn, input_hash: str, symbol: str, as_of_key: str,
                         queries: list[str]) -> None:
    """Persist queries to evidence_query_cache (best-effort, idempotent), and
    ACTUALLY COMMIT so the row survives for cross-process reproducibility.

    The caller's `conn` is typically a READ connection (retrieve_evidence /
    build_pack open it read-only and close it WITHOUT committing), so a write on
    it — even inside a savepoint — is rolled back when that connection closes,
    leaving the cache permanently empty (the whole point of the determinism fix
    is defeated). So we ALWAYS write on our OWN short-lived connection with an
    explicit commit, independent of the caller's transaction. Dialect-branched
    jsonb bind. Never raises."""
    if not queries:
        return
    try:
        eng = get_engine()
    except Exception as e:
        log.debug("evidence_query_cache write(%s) no engine: %s", input_hash, e)
        return
    try:
        with eng.connect() as wconn:
            is_sqlite = wconn.engine.dialect.name == "sqlite"
            qj_ph = ":qj" if is_sqlite else "CAST(:qj AS jsonb)"
            conflict = ("ON CONFLICT(input_hash) DO NOTHING" if is_sqlite
                        else "ON CONFLICT (input_hash) DO NOTHING")
            with wconn.begin():  # explicit transaction → committed on exit
                wconn.execute(text(
                    f"INSERT INTO evidence_query_cache "
                    f"(input_hash, symbol, as_of_key, queries_json) "
                    f"VALUES (:h, :s, :ak, {qj_ph}) {conflict}"
                ), {"h": input_hash, "s": symbol.upper(), "ak": as_of_key,
                    "qj": json.dumps(queries[:8], default=str)})
    except Exception as e:
        log.debug("evidence_query_cache write(%s) skip: %s", input_hash, e)


def _gen_queries(symbol: str, sector: str | None,
                 available_surfaces: list[str], *,
                 as_of_key: str = "now", conn: Any = None) -> list[str]:
    """Return retrieval queries for `symbol` — DETERMINISTIC per (symbol,
    as_of, sector, surfaces). Single Haiku completion (no tool loop) on a cache
    miss, then cached (process memo + persistent table); the fallback set on any
    failure or when disabled. Same inputs always yield the same queries."""
    if not getattr(settings, "XE_EVIDENCE_RETRIEVAL_ENABLED", False):
        return list(_FALLBACK_QUERIES)

    surfaces = list(available_surfaces or [])
    ihash = _query_input_hash(symbol, as_of_key, sector, surfaces)

    # 1. process-local memo (cheap, always on).
    memo = _QUERY_MEMO.get(ihash)
    if memo is not None:
        return list(memo)
    # 2. persistent cache (cross-process reproducibility).
    cached = _cache_read_queries(conn, ihash)
    if cached:
        _QUERY_MEMO[ihash] = cached
        return list(cached)

    # 3. miss → single Haiku completion, then persist.
    try:
        from ...integrations.openai_llm import complete_json
        surfaces_str = ", ".join(surfaces[:20]) or "SEC filings, news"
        user = (
            f"Company sector: {sector or 'Unknown'}.\n"
            f"Available evidence surfaces: {surfaces_str}.\n"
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
        result = out or list(_FALLBACK_QUERIES)
    except Exception as e:
        log.debug("evidence_retrieval query-gen(%s) failed: %s", symbol, e)
        result = list(_FALLBACK_QUERIES)

    # Cache the RESOLVED set (even the fallback — reproducible either way).
    _QUERY_MEMO[ihash] = result
    _cache_write_queries(conn, ihash, symbol, as_of_key, result)
    return list(result)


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
    # Resolve the effective snippet count: the env breadth knob applies only when
    # the caller left top_n at the module default (ship-dark = 10). Clamped.
    top_n = _resolve_top_n(top_n)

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
        # Spot for the proximity redactor (best-effort, savepoint-isolated so a
        # missing price table can't poison a shared connection on Postgres).
        spot = _fetch_spot_safe(conn, sym, region)
        band = _pack_spot_band()

        # Pull candidates (each pull swallows its own errors → [] on failure).
        doc_cands = _pull_doc_candidates(conn, sym, as_of_dt)
        news_cands = _pull_news_candidates(conn, sym, as_of_dt)
        candidates = doc_cands + news_cands
        if not candidates:
            return {**empty, "queries": list(_FALLBACK_QUERIES)}

        # Stage 1 — query generation (Haiku or fallback), DETERMINISTIC per
        # (symbol, as_of, sector, surfaces) via the query cache. Sector is
        # looked up cheaply; a failure just yields None (fallback queries still
        # work). The as_of_key pins the cache to the anchor so a PIT replay and
        # a live run don't collide.
        sector = _lookup_sector(conn, sym)
        surfaces = sorted({c["section"] for c in candidates if c.get("section")})
        queries = _gen_queries(sym, sector, surfaces,
                               as_of_key=(as_of_iso or "now"), conn=conn)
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
            scrubbed = _scrub_snippet(window, spot=spot, band=band)
            if len(scrubbed) < 40:
                continue  # too little survives scrubbing → skip
            import hashlib
            dedup_key = hashlib.sha256(scrubbed[:200].encode("utf-8", "ignore")).hexdigest()[:16]
            if dedup_key in seen_hashes:
                continue
            seen_hashes.add(dedup_key)
            pub = c.get("published_at")
            pub_str = (_to_dt(pub).strftime("%Y-%m-%d") if _to_dt(pub) else None)
            # The TITLE goes through the SAME normalize + scrub + redact path as
            # the body — a headline is a prime price-leak surface ("Apple hits
            # 250", "Analyst lifts objective to 400").
            title_clean = _scrub_snippet((c.get("title") or "")[:200],
                                         spot=spot, band=band)
            snippets.append({
                "id": dedup_key,
                "source": c["source"],
                "section": c.get("section", ""),
                "published_at": pub_str,
                "title": title_clean[:160],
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


def _fetch_spot_safe(conn, symbol: str, region: str) -> float | None:
    """Best-effort spot for the proximity redactor. Reuses the inversion
    engine's _fetch_spot (market_price_daily latest close → screen_results
    price), savepoint-isolated so a query that errors on a missing table can't
    poison a shared Postgres transaction (on PG a caught Python exception does
    NOT un-abort the txn — only a savepoint rollback does). None on any
    failure. Never raises."""
    try:
        from .expectations_inversion import _fetch_spot
    except Exception as e:
        log.debug("evidence_retrieval spot import(%s): %s", symbol, e)
        return None
    try:
        with conn.begin_nested():
            return _fetch_spot(conn, symbol, region)
    except Exception as e:
        # A savepoint failure (e.g. no active txn to nest under) — retry without
        # nesting; _fetch_spot swallows its own read errors.
        log.debug("evidence_retrieval spot savepoint(%s): %s", symbol, e)
        try:
            return _fetch_spot(conn, symbol, region)
        except Exception:
            return None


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
