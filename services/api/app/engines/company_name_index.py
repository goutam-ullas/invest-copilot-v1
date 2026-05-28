from __future__ import annotations

"""
Company-name → ticker reverse index (S4 — used by short_seller_engine and
other engines that need to resolve company names in unstructured text).

Sources of truth, in order of trust:
  1. `symbol_entity_map.company_name` — curated company names for our
     active+watching coverage (built by entity_resolution pipeline).
  2. `symbol_entity_map.wikipedia_title` — alternative name commonly used
     by short-seller titles (Hindenburg writes "Carvana", Wikipedia title
     is "Carvana Co.").
  3. SEC `company_tickers.json` — fall back to SEC's full universe map.
     Useful for non-coverage tickers that nonetheless appear in reports.

Caches the merged map in-process for the lifetime of the worker. The
universe is ~25K entries / ~2 MB — small enough that loading once per
process is fine.

Matching strategy:
  - Exact (lowercased, trimmed) — high precision
  - Fuzzy via difflib.SequenceMatcher ratio >= 0.85 — catches
    brand-vs-legal-name mismatches ("Roblox" → "Roblox Corporation")

Public API:
  match_companies_in_text(text_blob, known_symbols=None) -> set[str]
      Returns the set of resolved ticker symbols in the text blob. The
      `known_symbols` filter, when provided, restricts the output to
      that set (e.g. our coverage universe).
"""

import difflib
import logging
import os
import re
from typing import Iterable

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# In-process cache (process-lifetime; cheap to rebuild on worker restart).
_INDEX: dict[str, str] | None = None  # normalized_name → TICKER
_INDEX_NAMES_LIST: list[str] | None = None  # for difflib
# Reverse token index: token → set of normalized names containing it. Used
# to efficiently find index keys whose token set is a subset of the
# candidate chunk's tokens (catches "Apple" inside "We're short Apple
# and Nikola" without scanning all 25K keys).
_TOKEN_INDEX: dict[str, set[str]] | None = None

# Stopwords / very-common short-seller-prose tokens that must NOT serve as
# the sole basis for a company-name match. "Apple" in "Apple chart shows
# weakness" is fine, but we don't want "stock" or "report" to match a
# company whose normalized name happens to contain those tokens.
_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "have", "has", "had", "do", "does", "did", "this", "that", "these",
    "those", "we", "our", "us", "i", "you", "they", "them",
    "we're", "we've", "i'm",
    "short", "long", "buy", "sell", "hold", "underperform",
    "thesis", "report", "case", "study", "note", "research",
    "company", "stock", "shares", "ticker", "symbol",
    "vs", "versus", "against", "over",
})

# Tunables.
S4_FUZZY_THRESHOLD = float(os.getenv("S4_FUZZY_THRESHOLD", "0.85"))
S4_FUZZY_MAX_CANDIDATES = int(os.getenv("S4_FUZZY_MAX_CANDIDATES", "5"))

# Strip these corporate suffixes for matching; they vary across sources
# (Carvana / Carvana Co. / Carvana Co / Carvana Inc) and we want a single
# canonical key.
_SUFFIX_RE = re.compile(
    r"\b("
    r"Inc|Incorporated|Corp|Corporation|Co|Company|Ltd|Limited|"
    r"plc|PLC|N\.?V\.?|S\.?A\.?|A/?S|"
    r"Holdings?|Group|Trust|Fund|"
    r"Therapeutics|Pharmaceuticals?|Pharma|Biopharma|Sciences?|Biotech"
    r")\.?\b",
    re.IGNORECASE,
)
_PARENS_RE = re.compile(r"\([^)]*\)")


def _tokenize(s: str) -> list[str]:
    """Lowercase, strip punctuation, drop stopwords + sub-3-char tokens.
    Returns the list of content tokens (order-preserving, with dupes)."""
    if not s:
        return []
    raw = re.sub(r"[^\w\s]", " ", s.lower())
    return [t for t in raw.split() if t and len(t) >= 3 and t not in _STOPWORDS]


def _normalize(name: str) -> str:
    """Lowercase, strip parenthetical content, strip corporate suffixes,
    collapse whitespace + punctuation. Returns a normalized key."""
    if not name:
        return ""
    s = _PARENS_RE.sub(" ", name)
    s = _SUFFIX_RE.sub(" ", s)
    s = re.sub(r"[,\.\-/&]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def _build_index() -> dict[str, str]:
    """Build the normalized-name → ticker map from (a) symbol_entity_map and
    (b) SEC company_tickers.json. Idempotent + cheap; called once per
    process via the cache check in `_get_index`."""
    out: dict[str, str] = {}
    # Source 1+2: symbol_entity_map (company_name + wikipedia_title)
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, company_name, wikipedia_title
                FROM symbol_entity_map
                WHERE symbol IS NOT NULL
            """)).fetchall()
        for r in rows:
            sym = (r[0] or "").strip().upper()
            if not sym:
                continue
            for col in (1, 2):
                name = (r[col] or "").strip() if r[col] else ""
                if not name:
                    continue
                key = _normalize(name)
                # First write wins so curated `company_name` takes
                # precedence over `wikipedia_title`.
                if key and key not in out:
                    out[key] = sym
    except Exception as e:
        log.debug("company_name_index: symbol_entity_map load failed: %s", e)

    # Source 3: SEC company_tickers.json — wide net for non-coverage names.
    try:
        from ..integrations.edgar_13d import _load_cik_ticker_map
        # _load_cik_ticker_map is keyed by CIK → ticker, but the source
        # JSON has `title` too. Re-load via that route.
        import requests
        ua = {"User-Agent": "dawo-research/1.0 contact@example.com"}
        r = requests.get(
            "https://www.sec.gov/files/company_tickers.json",
            headers=ua, timeout=15,
        )
        if r.status_code == 200:
            data = r.json() or {}
            for v in data.values():
                if not isinstance(v, dict):
                    continue
                tic = v.get("ticker")
                title = v.get("title")
                if not (tic and title):
                    continue
                key = _normalize(title)
                if key and key not in out:
                    out[key] = str(tic).upper()
    except Exception as e:
        log.debug("company_name_index: SEC tickers map load failed: %s", e)

    log.info("company_name_index built: %d entries", len(out))
    return out


def _build_token_index(index: dict[str, str]) -> dict[str, set[str]]:
    """Reverse-token index: each content token → set of normalized names
    containing it. Used by `match_companies_in_text` to find candidate
    keys without scanning the whole index per chunk."""
    out: dict[str, set[str]] = {}
    for key in index:
        for tok in _tokenize(key):
            out.setdefault(tok, set()).add(key)
    return out


def _get_index() -> tuple[dict[str, str], dict[str, set[str]]]:
    global _INDEX, _INDEX_NAMES_LIST, _TOKEN_INDEX
    if _INDEX is None:
        _INDEX = _build_index()
        _INDEX_NAMES_LIST = list(_INDEX.keys())
        _TOKEN_INDEX = _build_token_index(_INDEX)
    return _INDEX, (_TOKEN_INDEX or {})


def _reset_index_for_tests() -> None:
    """Test-only — reset the module cache between fixtures."""
    global _INDEX, _INDEX_NAMES_LIST, _TOKEN_INDEX
    _INDEX = None
    _INDEX_NAMES_LIST = None
    _TOKEN_INDEX = None


def match_companies_in_text(
    text_blob: str,
    *,
    known_symbols: Iterable[str] | None = None,
    fuzzy: bool = True,
) -> set[str]:
    """Resolve company-name mentions in `text_blob` to tickers.

    Strategy (in order, first match wins per chunk):
      1. Exact normalized match against the index.
      2. Token-subset match in BOTH directions:
         (a) ALL key-tokens ⊆ chunk-tokens → "Apple Inc." matches inside
             "We're short Apple and Nikola: both fraudsters."
         (b) ALL chunk-tokens ⊆ key-tokens → "Super Micro" matches the
             index entry "Super Micro Computer".
      3. Fuzzy (difflib) fallback for the remaining chunks.

    Returns a set of ticker symbols. Filters to `known_symbols` when
    provided (typical use: pass the active+watching coverage universe).
    """
    if not text_blob:
        return set()
    index, token_index = _get_index()
    if not index:
        return set()
    known_set: set[str] | None = (
        {s.upper() for s in known_symbols} if known_symbols else None
    )

    def _in_known(tic: str) -> bool:
        return known_set is None or tic in known_set

    # Candidate substrings — split on common boundary punctuation.
    candidates: list[str] = []
    for chunk in re.split(r"[:\-—,\.\(\)\[\]\n\r;|/]+", text_blob):
        c = chunk.strip()
        if not c:
            continue
        if len(c) > 240:
            continue
        candidates.append(c)

    out: set[str] = set()
    for cand in candidates:
        c_tokens = _tokenize(cand)
        if not c_tokens:
            continue
        c_token_set = set(c_tokens)

        # 1) Exact normalized match
        c_key = _normalize(cand)
        if c_key:
            tic = index.get(c_key)
            if tic and _in_known(tic):
                out.add(tic)
                continue

        # 2) Token-subset match via the reverse token index. For each
        #    chunk token that appears in the index, candidate keys are the
        #    keys containing that token. We then verify either direction
        #    of subset.
        matched_via_subset = False
        candidate_keys: set[str] = set()
        for tok in c_token_set:
            for key in token_index.get(tok, ()):
                candidate_keys.add(key)
                if len(candidate_keys) > 200:
                    break
        for key in candidate_keys:
            tic = index.get(key)
            if not tic or not _in_known(tic):
                continue
            k_tokens = set(_tokenize(key))
            if not k_tokens:
                continue
            # 2a) all key tokens present in the chunk (company name sits
            #     inside a longer phrase). Require key to have at least
            #     one "distinctive" token (len >=4) so single common
            #     short tokens don't pull arbitrary tickers in.
            if k_tokens <= c_token_set and any(len(t) >= 4 for t in k_tokens):
                out.add(tic)
                matched_via_subset = True
                continue
            # 2b) all chunk tokens are a subset of the key. The candidate
            #     is shorter than the index name — e.g. "Super Micro" vs
            #     "Super Micro Computer". Require the chunk to have at
            #     least one distinctive token, same reason.
            if c_token_set <= k_tokens and any(len(t) >= 4 for t in c_token_set):
                out.add(tic)
                matched_via_subset = True

        if matched_via_subset:
            continue

        # 3) Fuzzy fallback. Bounded to S4_FUZZY_MAX_CANDIDATES results
        #    to keep cost down. Only run on candidates that didn't hit
        #    subset matching.
        if not fuzzy or not c_key:
            continue
        names_list = _INDEX_NAMES_LIST or list(index.keys())
        matches = difflib.get_close_matches(
            c_key, names_list,
            n=S4_FUZZY_MAX_CANDIDATES, cutoff=S4_FUZZY_THRESHOLD,
        )
        for m in matches:
            tic = index.get(m)
            if tic and _in_known(tic):
                out.add(tic)
    return out
