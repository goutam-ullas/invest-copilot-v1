# app/engines/symbol_events.py
"""
Symbol timeline events — dated annotations for the price chart.

Aggregates *already-persisted* events for a single symbol over a lookback
window, drawn ONLY from existing tables (no fabrication, no LLM calls):

  - earnings_actuals      → reported earnings + beat/miss + EPS surprise
  - estimate_revisions    → forward-EPS revisions up/down (with dates)
  - sell_side_ratings     → consensus price-target raises/cuts (diff of
                            consecutive snapshots within the window)
  - company_docs          → SEC filings (10-K / 10-Q / 8-K …) by published_at
  - news_events (+link)   → material/severe classified news + regulatory
                            actions (PDUFA/FDA), symbol-scoped via
                            news_event_symbol_link

Each event is a flat dict:

    {
      "date": "YYYY-MM-DD",
      "type": "earnings" | "rating" | "filing" | "news" | "regulatory",
      "title": str,                 # short factual summary, no causation
      "description": str | None,    # concise factual detail
      "impact_direction": "up" | "down" | "neutral" | "unknown",
      "source": str,                # originating table, for provenance
    }

Descriptions are short factual summaries (an earnings beat figure, a
filing form, a news headline) — never reproduced article text and never
an inferred "X caused the move" claim.

Follows the engine contract: never raises; returns {"ok": bool, ...}.
Gated by SYMBOL_EVENTS_ENABLED (defaults safe-on).
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Tunables — env-driven, safe defaults, never crash if unset.
SYMBOL_EVENTS_ENABLED = os.getenv("SYMBOL_EVENTS_ENABLED", "1").lower() in ("1", "true", "yes")
# Hard cap on total events returned (newest kept first when truncating).
SYMBOL_EVENTS_MAX = int(os.getenv("SYMBOL_EVENTS_MAX", "300"))
# Material-news is the highest-volume source; cap it separately so it can't
# crowd out the rarer (and usually more decision-relevant) corporate events.
SYMBOL_EVENTS_NEWS_MAX = int(os.getenv("SYMBOL_EVENTS_NEWS_MAX", "40"))
# Which news→symbol relevance tiers to surface on the chart. The link table
# tags each article as `direct` (actually about this company), `adjacent`, or
# `sector_wide`. Default to direct-only so a chart marker is always genuinely
# about the symbol — not a sector/peer article (e.g. an Intuit headline on AAPL).
SYMBOL_EVENTS_NEWS_RELEVANCE = {
    x.strip().lower() for x in os.getenv("SYMBOL_EVENTS_NEWS_RELEVANCE", "direct").split(",") if x.strip()
}
# Even within the `direct` tier the classifier over-tags peers (e.g. an Intel
# or Berkshire headline linked to AAPL). As a second guard, require the headline
# to actually NAME the company (or its ticker). Degrades gracefully: when no
# company name is on file we don't filter (can't reliably match).
SYMBOL_EVENTS_NEWS_REQUIRE_NAME = os.getenv("SYMBOL_EVENTS_NEWS_REQUIRE_NAME", "1").lower() in ("1", "true", "yes")
# Generic corporate / industry words that are NOT distinctive enough to match on
# their own (so "First Solar" doesn't match every headline containing "first").
_NAME_STOPWORDS = {
    "inc", "incorporated", "corp", "corporation", "company", "co", "ltd", "limited",
    "plc", "holdings", "holding", "group", "the", "and", "technologies", "technology",
    "systems", "solutions", "international", "industries", "industry", "common", "stock",
    "class", "american", "united", "national", "global", "general", "first", "new",
    "resources", "materials", "energy", "financial", "capital", "partners", "motors",
    "electric", "pharmaceuticals", "pharma", "therapeutics", "bio", "biosciences",
    "services", "products", "enterprises", "communications", "networks", "digital",
}


def _company_match_tokens(conn, sym: str, region: str) -> set[str]:
    """Lowercased strings whose presence in a headline signals it is genuinely
    about `sym`: the ticker + the distinctive token(s) of the company name.
    Returns just {ticker} (→ no effective name filter) when no name is on file."""
    import re
    name = ""
    try:
        tbl = "universe_india" if region == "in" else "universe_us"
        row = conn.execute(text(f"SELECT name FROM {tbl} WHERE symbol = :s LIMIT 1"), {"s": sym}).fetchone()
        name = str(row[0]) if row and row[0] else ""
    except Exception:
        name = ""
    toks = {sym.lower()}
    lead = name.split(" - ")[0]  # drop "- Common Stock" / share-class tail
    for w in re.sub(r"[^A-Za-z0-9 ]", " ", lead).split():
        wl = w.lower()
        if len(wl) >= 4 and wl not in _NAME_STOPWORDS:
            toks.add(wl)
    return toks
# Minimum % move in consensus price target to count as a rating "event".
SYMBOL_EVENTS_PT_CHANGE_PCT = float(os.getenv("SYMBOL_EVENTS_PT_CHANGE_PCT", "8.0"))
# Backfilled consensus snapshots (synthetic monthly fills) wobble because each
# samples a different/incomplete analyst panel — comparing them manufactures
# spurious "price target raised/cut" markers. Exclude them from PT-change event
# detection by default; only genuine live consensus prints drive markers.
SYMBOL_EVENTS_PT_SKIP_BACKFILL = os.getenv("SYMBOL_EVENTS_PT_SKIP_BACKFILL", "1").lower() in ("1", "true", "yes")

# SEC forms we surface as "filing" markers. company_docs also stores
# narrative section rows (risk_factors, mdna, …) under doc_type — we only
# want the actual filing forms, not internal section slices.
_FILING_FORMS = {
    "10-K", "10-Q", "8-K", "10-K/A", "10-Q/A", "8-K/A",
    "20-F", "40-F", "6-K", "S-1", "S-3", "424B", "424B5", "DEF 14A", "DEFA14A",
}

# Plain-English names for SEC form types — users don't know what a "10-Q" is.
_FILING_FRIENDLY = {
    "10-K": "Annual financial report", "10-K/A": "Annual financial report (amended)",
    "10-Q": "Quarterly financial report", "10-Q/A": "Quarterly financial report (amended)",
    "8-K": "Company announcement", "8-K/A": "Company announcement (amended)",
    "20-F": "Annual financial report", "40-F": "Annual financial report",
    "6-K": "Interim financial update", "S-1": "IPO registration",
    "S-3": "Securities registration", "424B": "Securities offering",
    "424B5": "Securities offering", "DEF 14A": "Proxy statement (shareholder vote)",
    "DEFA14A": "Proxy statement (shareholder vote)",
}


def _friendly_form(form: str) -> str:
    return _FILING_FRIENDLY.get(form, "Regulatory filing")

# news_events.event_type values that we relabel as a regulatory marker
# instead of generic news. Substring match (case-insensitive).
_REGULATORY_HINTS = ("pdufa", "fda", "regulatory", "approval", "clinical", "ftc", "antitrust", "doj")


def _date10(v) -> str | None:
    """Coerce a TEXT/timestamptz/datetime value to a 'YYYY-MM-DD' string."""
    if v is None:
        return None
    s = str(v)
    if len(s) >= 10:
        return s[:10]
    return s or None


def _start_date(lookback_days: int) -> str:
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, lookback_days))
    return cutoff.strftime("%Y-%m-%d")


def fetch_symbol_events(
    symbol: str,
    region: str = "us",
    lookback_days: int = 1850,
    window: str | None = None,
    news_max: int | None = None,
) -> dict:
    """
    Assemble dated events for `symbol` over the lookback window.

    Returns {"ok": True, "symbol", "window", "count", "events": [...]} on
    success (events sorted ascending by date), or {"ok": False, "error": ...}
    on hard failure. Each sub-source is independently try/excepted so one
    bad table never sinks the whole response. Never raises.
    """
    if not SYMBOL_EVENTS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled",
                "symbol": symbol, "window": window, "count": 0, "events": []}

    sym = (symbol or "").strip().upper()
    reg = (region or "us").strip().lower()
    if not sym:
        return {"ok": True, "symbol": sym, "window": window, "count": 0, "events": []}

    start = _start_date(lookback_days)
    events: list[dict] = []

    try:
        eng = get_engine()
        # Each sub-source runs on its OWN connection. On Postgres a failing
        # query aborts the whole transaction ("InFailedSqlTransaction"), so a
        # single shared connection would let the FIRST bad query silently sink
        # every later source. Per-source connections isolate failures: a source
        # whose table/column is absent simply contributes nothing while the
        # rest still return their events.
        sources = (
            ("earnings", lambda c: _earnings_events(c, sym, start)),
            ("estimate_revision", lambda c: _estimate_revision_events(c, sym, start)),
            ("rating_target", lambda c: _rating_target_events(c, sym, reg, start)),
            ("filing", lambda c: _filing_events(c, sym, start)),
            ("news", lambda c: _news_events(c, sym, start, reg, news_max=news_max)),
        )
        for name, fn in sources:
            try:
                with eng.connect() as conn:
                    events.extend(fn(conn))
            except Exception as e:
                log.warning("symbol_events: source %s failed for %s: %s", name, sym, e)
    except Exception as e:
        log.exception("fetch_symbol_events(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e), "symbol": sym,
                "window": window, "count": 0, "events": []}

    # Sort ascending by date (stable secondary on type for determinism).
    events.sort(key=lambda e: (e.get("date") or "", e.get("type") or ""))

    # Global cap — keep the *newest* events when truncating (they're most
    # likely inside the user's visible window) and log what was dropped so
    # a silent truncation never reads as full coverage.
    if len(events) > SYMBOL_EVENTS_MAX:
        dropped = len(events) - SYMBOL_EVENTS_MAX
        events = events[-SYMBOL_EVENTS_MAX:]
        log.info("symbol_events(%s): capped at %d, dropped %d older events",
                 sym, SYMBOL_EVENTS_MAX, dropped)

    return {"ok": True, "symbol": sym, "window": window,
            "count": len(events), "events": events}


# ---------------------------------------------------------------------------
# Per-source builders. Each returns a list[dict]; each is defensively
# wrapped so a missing table / schema drift degrades to [] not an exception.
# ---------------------------------------------------------------------------

def _earnings_events(conn, sym: str, start: str) -> list[dict]:
    """earnings_actuals → one marker per reported quarter."""
    try:
        # On Postgres `reported_at` is timestamptz and `period_end` is date —
        # a bare COALESCE of the two raises a datatype-mismatch error, so cast
        # the timestamp to date first. SQLite stores both as TEXT (no cast).
        is_sqlite = conn.engine.dialect.name == "sqlite"
        date_expr = ("COALESCE(reported_at, period_end)" if is_sqlite
                     else "COALESCE(reported_at::date, period_end::date)")
        rows = conn.execute(text(f"""
            SELECT period_end, actual_eps, estimated_eps, surprise_pct,
                   surprise_dir, reported_at
            FROM earnings_actuals
            WHERE symbol = :sym
              AND {date_expr} >= :start
            ORDER BY {date_expr} ASC
        """), {"sym": sym, "start": start}).fetchall()
    except Exception as e:
        log.warning("symbol_events: earnings_actuals query failed for %s: %s", sym, e)
        return []

    out: list[dict] = []
    for r in rows:
        m = r._mapping
        # reported_at is the actual report date; period_end is the fiscal
        # quarter-end (~weeks earlier). When reported_at is missing we fall back
        # to quarter-end, but flag it so the chart-narrative attribution path
        # won't use a wrong-dated marker to "explain" a move (the real reaction
        # is carried by the correctly-dated 10-Q filing event).
        reported = _date10(m.get("reported_at"))
        date = reported or _date10(m.get("period_end"))
        if not date:
            continue
        sd = (m.get("surprise_dir") or "").lower()
        spct = m.get("surprise_pct")
        actual = m.get("actual_eps")
        est = m.get("estimated_eps")
        if sd == "beat" or (isinstance(spct, (int, float)) and spct > 1):
            impact, title = "up", "Earnings beat expectations"
        elif sd == "miss" or (isinstance(spct, (int, float)) and spct < -1):
            impact, title = "down", "Earnings missed expectations"
        else:
            impact, title = "neutral", "Quarterly earnings reported"
        desc_bits = []
        if isinstance(actual, (int, float)):
            if isinstance(est, (int, float)) and est not in (0, None):
                desc_bits.append(f"Earnings per share ${actual:.2f} vs ${est:.2f} expected")
            else:
                desc_bits.append(f"Earnings per share ${actual:.2f}")
        if isinstance(spct, (int, float)):
            desc_bits.append(f"({spct:+.1f}% vs forecast)")
        out.append({
            "date": date,
            "type": "earnings",
            "title": title,
            "description": " ".join(desc_bits) or None,
            "impact_direction": impact,
            "source": "earnings_actuals",
            "_date_estimated": reported is None,
        })
    return out


def _estimate_revision_events(conn, sym: str, start: str) -> list[dict]:
    """estimate_revisions → forward-EPS revision markers."""
    try:
        rows = conn.execute(text("""
            SELECT revision_date, period_end, eps_est_before, eps_est_after,
                   revision_pct, direction
            FROM estimate_revisions
            WHERE symbol = :sym AND revision_date >= :start
            ORDER BY revision_date ASC
        """), {"sym": sym, "start": start}).fetchall()
    except Exception as e:
        log.warning("symbol_events: estimate_revisions query failed for %s: %s", sym, e)
        return []

    out: list[dict] = []
    for r in rows:
        m = r._mapping
        date = _date10(m.get("revision_date"))
        if not date:
            continue
        direction = (m.get("direction") or "").lower()
        pct = m.get("revision_pct")
        before = m.get("eps_est_before")
        after = m.get("eps_est_after")
        if direction == "up" or (isinstance(pct, (int, float)) and pct > 0):
            impact, word = "up", "raised"
        elif direction == "down" or (isinstance(pct, (int, float)) and pct < 0):
            impact, word = "down", "lowered"
        else:
            impact, word = "neutral", "revised"
        period = _date10(m.get("period_end"))
        title = f"Analysts {word} their earnings forecast"
        desc_bits = []
        if isinstance(before, (int, float)) and isinstance(after, (int, float)):
            desc_bits.append(f"Earnings-per-share forecast ${before:.2f} → ${after:.2f}")
        if isinstance(pct, (int, float)):
            desc_bits.append(f"({pct:+.1f}%)")
        out.append({
            "date": date,
            "type": "rating",
            "title": title,
            "description": " ".join(desc_bits) or None,
            "impact_direction": impact,
            "source": "estimate_revisions",
        })
    return out


def _rating_target_events(conn, sym: str, reg: str, start: str) -> list[dict]:
    """
    sell_side_ratings snapshots → emit a marker whenever the consensus
    price target moves >= SYMBOL_EVENTS_PT_CHANGE_PCT between consecutive
    snapshots inside the window. Snapshots are point-in-time aggregates,
    so the *change* is the event (not each snapshot).
    """
    try:
        rows = conn.execute(text("""
            SELECT run_ts, target_mean, target_high, target_low, source
            FROM sell_side_ratings
            WHERE symbol = :sym AND region = :reg AND run_ts >= :start
            ORDER BY run_ts ASC
        """), {"sym": sym, "reg": reg, "start": start}).fetchall()
    except Exception as e:
        log.warning("symbol_events: sell_side_ratings query failed for %s: %s", sym, e)
        return []

    from .consensus_engine import _consensus_target_degenerate

    # Drop synthetic backfill snapshots so PT-change markers reflect only real
    # consensus prints, not snapshot-to-snapshot panel noise (dialect-safe
    # Python filter rather than ILIKE).
    seq = list(rows)
    if SYMBOL_EVENTS_PT_SKIP_BACKFILL:
        seq = [r for r in seq if "backfill" not in str(r._mapping.get("source") or "").lower()]

    out: list[dict] = []
    prev: float | None = None
    threshold = SYMBOL_EVENTS_PT_CHANGE_PCT / 100.0
    for r in seq:
        m = r._mapping
        tm = m.get("target_mean")
        if not isinstance(tm, (int, float)) or tm <= 0:
            continue
        # Skip a degenerate (zero-dispersion, e.g. $735/$735/$735) FMP triad so a
        # corrupt snapshot never fabricates a "price target moved" marker against
        # its real neighbours. No analyst counts in this query → n=None, which
        # flags any identical mean==high==low triad.
        if _consensus_target_degenerate(tm, m.get("target_high"), m.get("target_low"), None):
            continue
        if prev is not None and prev > 0:
            change = (tm - prev) / prev
            if abs(change) >= threshold:
                date = _date10(m.get("run_ts"))
                if date:
                    raised = change > 0
                    out.append({
                        "date": date,
                        "type": "rating",
                        "title": f"Analysts {'raised' if raised else 'cut'} their price target to ${tm:.0f}",
                        "description": f"Average analyst price target ${prev:.0f} → ${tm:.0f} ({change * 100:+.0f}%)",
                        "impact_direction": "up" if raised else "down",
                        "source": "sell_side_ratings",
                    })
        prev = float(tm)
    return out


def _filing_events(conn, sym: str, start: str) -> list[dict]:
    """company_docs → SEC filing markers (one per form per published date)."""
    try:
        rows = conn.execute(text("""
            SELECT doc_type, published_at, title
            FROM company_docs
            WHERE symbol = :sym AND published_at >= :start
            ORDER BY published_at ASC
        """), {"sym": sym, "start": start}).fetchall()
    except Exception as e:
        log.warning("symbol_events: company_docs query failed for %s: %s", sym, e)
        return []

    out: list[dict] = []
    seen: set[tuple[str, str]] = set()  # dedupe (form, date) across chunk rows
    for r in rows:
        m = r._mapping
        form = (m.get("doc_type") or "").strip().upper()
        if form not in _FILING_FORMS:
            continue
        date = _date10(m.get("published_at"))
        if not date:
            continue
        key = (form, date)
        if key in seen:
            continue
        seen.add(key)
        # Plain-English form name. The raw company_docs.title is internal
        # jargon (accession numbers, "Item 2 MD&A (backfilled)") — drop it.
        friendly = _friendly_form(form)
        out.append({
            "date": date,
            "type": "filing",
            "title": friendly,
            "description": f"Filed with the SEC ({form}).",
            "impact_direction": "neutral",
            "source": "company_docs",
        })
    return out


# Strong, unambiguous price-movement verbs in financial-news headlines. Used to
# set impact_direction so the chart-narrative directional gate can reject a
# headline whose sentiment contradicts the move (the "+8.8% ← 'Why RDDT Is
# Nosediving'" clickbait case). Deliberately tight — ambiguous verbs (fall/drop/
# gain/slide) are excluded so we don't misread non-price headlines; those stay
# "unknown" and the gate falls back to the price-reaction sign.
_HEADLINE_UP_RE = re.compile(
    r"\b(soar\w*|surg\w*|jump\w*|rall\w*|rocket\w*|skyrocket\w*|spike[sd]?|spiking)\b", re.I)
_HEADLINE_DOWN_RE = re.compile(
    r"\b(nosediv\w*|plunge\w*|plunging|tumbl\w*|sink\w*|crash\w*|plummet\w*|"
    r"slump\w*|crater\w*|tank[sed]?|tanking|dive[sd]?|diving)\b", re.I)


def _headline_direction(headline: str) -> str:
    """Directional sentiment of a news headline: 'up' | 'down' | 'unknown'.
    Only returns up/down on a clear, unconflicted price-movement verb."""
    if not headline:
        return "unknown"
    up = bool(_HEADLINE_UP_RE.search(headline))
    down = bool(_HEADLINE_DOWN_RE.search(headline))
    if up and not down:
        return "up"
    if down and not up:
        return "down"
    return "unknown"  # none, or conflicting → defer to the price-reaction sign


# Price-RECAP headlines describe the stock's own move ("Lululemon Shares Rally
# After Hours…", "Why Reddit Stock Is Nosediving") — they report the move, they
# don't cause it. Attributing a move to one is circular ("+9.6% driven by: [the
# stock rallied]"), so they're barred from EXPLAINING moves (the marker still
# renders). Requires the subject to be the stock/shares (so "Revenue Jumps 78%"
# — a real catalyst — is NOT flagged).
_PRICE_RECAP_VERB = (
    r"(?:rall|soar|surg|jump|plung|tumbl|sink|san[kg]|sunk|crash|plummet|slump|"
    r"crater|tank|dove|div|slid|slide|drop|fell|fall|ros|rose|rise|risen|climb|"
    r"gain|spik|pop|nosediv|rebound|rocket|skyrocket|sag|wobbl|crater)\w*"
)
_PRICE_RECAP_RE = re.compile(
    # "Shares/Stock … rally"  OR  "Why <X> Stock …"
    r"\b(?:shares?|stock)\b[^.!?]{0,30}?\b" + _PRICE_RECAP_VERB
    + r"|^\s*why\b[^.!?]{0,55}?\b(?:stock|shares?)\b",
    re.I,
)


def _is_price_recap(headline: str) -> bool:
    """True when the headline merely narrates the stock's own price action."""
    return bool(headline and _PRICE_RECAP_RE.search(headline))


def _news_events(conn, sym: str, start: str, region: str = "us",
                 news_max: int | None = None) -> list[dict]:
    """
    news_event_symbol_link → news_events → news_articles_raw.

    Material classified news, symbol-scoped. event_type that looks
    regulatory (PDUFA/FDA/antitrust …) is relabeled type="regulatory".
    Capped at `news_max` (default SYMBOL_EVENTS_NEWS_MAX), severity-then-
    recency ordered. The chart-narrative attribution path passes a high
    `news_max` so older in-window catalysts aren't truncated by newer
    high-severity events (which would leave real moves looking catalyst-less).
    """
    # Restrict to the configured relevance tiers (default direct-only) so the
    # chart never shows a sector/peer article as if it were about this symbol.
    rels = SYMBOL_EVENTS_NEWS_RELEVANCE or {"direct"}
    rel_ph = ", ".join(f":rel{i}" for i in range(len(rels)))
    params = {"sym": sym, "start": start}
    params.update({f"rel{i}": r for i, r in enumerate(sorted(rels))})
    try:
        rows = conn.execute(text(f"""
            SELECT a.published_at AS published_at,
                   a.headline     AS headline,
                   a.source       AS source,
                   a.url          AS url,
                   e.event_type   AS event_type,
                   e.severity     AS severity
            FROM news_event_symbol_link l
            JOIN news_events e ON e.article_id = l.article_id
            JOIN news_articles_raw a ON a.id = l.article_id
            WHERE l.symbol = :sym
              AND LOWER(COALESCE(l.relevance, 'direct')) IN ({rel_ph})
              AND e.is_material = 1
              AND COALESCE(e.severity, '') <> 'low'
              AND a.published_at >= :start
            ORDER BY a.published_at ASC
        """), params).fetchall()
    except Exception as e:
        log.warning("symbol_events: news join failed for %s: %s", sym, e)
        return []

    # Headline-must-name-the-company guard (only when we have a real name token).
    name_toks: set[str] = set()
    if SYMBOL_EVENTS_NEWS_REQUIRE_NAME:
        toks = _company_match_tokens(conn, sym, region)
        if toks - {sym.lower()}:        # at least one distinctive name token present
            name_toks = toks

    from .news_sources._textutil import strip_html
    _sev_rank = {"critical": 3, "high": 2, "medium": 1}
    built: list[tuple[int, dict]] = []
    for r in rows:
        m = r._mapping
        date = _date10(m.get("published_at"))
        headline = strip_html(m.get("headline"))
        if not date or not headline:
            continue
        if name_toks and not any(t in headline.lower() for t in name_toks):
            continue  # direct-tagged but the headline isn't about this company
        etype = (m.get("event_type") or "").lower()
        severity = (m.get("severity") or "").lower()
        is_reg = any(h in etype for h in _REGULATORY_HINTS)
        # Plain-English attribution: the publisher only. The headline (title)
        # already says what happened; internal tags (event_type enum, severity)
        # are not shown to the user.
        publisher = str(m.get("source") or "").strip()
        desc_bits = []
        if is_reg:
            desc_bits.append("Regulatory news")
        if publisher:
            desc_bits.append(f"via {publisher}")
        built.append((
            _sev_rank.get(severity, 0),
            {
                "date": date,
                "type": "regulatory" if is_reg else "news",
                "title": headline[:160],
                "description": " · ".join(desc_bits) or None,
                "impact_direction": _headline_direction(headline),
                "_price_recap": _is_price_recap(headline),
                "source": "news",
                "url": (m.get("url") or None),
            },
        ))

    # Cap: keep the most severe, then most recent.
    cap = int(news_max) if news_max else SYMBOL_EVENTS_NEWS_MAX
    if len(built) > cap:
        built.sort(key=lambda t: (t[0], t[1]["date"]), reverse=True)
        kept = built[:cap]
        log.info("symbol_events(%s): news capped at %d, dropped %d",
                 sym, cap, len(built) - cap)
    else:
        kept = built
    return [ev for _, ev in kept]
