"""risk_validity_engine — news-confirmed supersession overlay for D6 V2.

D6 V1 ships a per-item `freshness_score` derived from filing date alone
— a useful proxy. V2 layers a news-grounded validation verdict on top:
for every open filing risk (and opportunity), does any recent news flow
materially supersede, partially resolve, or leave it unchanged?

The LA briefing then reads BOTH signals; effective_weight becomes:
    effective_weight = freshness_score (V1) × overlay_weight (V2)

where overlay_weight is:
    1.0  → still_operative or unknown (V1 freshness governs alone)
    0.3  → partially_resolved
    0.1  → superseded

Engine pattern: returns {"ok": bool, ...}, never raises. Best-effort
Haiku call per (symbol × risk); on LLM failure we record `unknown`
with weight=1.0 (graceful degradation — V1 freshness still applies).

Cost model (Haiku 3.5 / 4.5):
    active_coverage  ~20  × ~5 risks × 4×/day  → ~$3/mo
    watching         ~500 × ~5 risks × weekly  → ~$10/mo
    cold             ~900 × ~5 risks × monthly → ~$5/mo
                                       TOTAL ≈ ~$18/mo
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

def _risk_validity_enabled() -> bool:
    """Re-read at call time so tests can monkeypatch the flag per-case
    (module-load-time constants get cached for the process lifetime)."""
    return os.getenv("RISK_VALIDITY_ENABLED", "0") == "1"


# Kept for back-compat imports — but DO NOT branch on this value at
# call time; use `_risk_validity_enabled()` instead.
RISK_VALIDITY_ENABLED = _risk_validity_enabled()
RISK_VALIDITY_MODEL = os.getenv("RISK_VALIDITY_MODEL", "claude-haiku-4-5")
RISK_VALIDITY_NEWS_LOOKBACK_DAYS = int(
    os.getenv("RISK_VALIDITY_NEWS_LOOKBACK_DAYS", "90")
)
RISK_VALIDITY_MAX_ITEMS_PER_SYMBOL = int(
    os.getenv("RISK_VALIDITY_MAX_ITEMS_PER_SYMBOL", "12")
)
RISK_VALIDITY_MAX_NEWS_FOR_PROMPT = int(
    os.getenv("RISK_VALIDITY_MAX_NEWS_FOR_PROMPT", "20")
)

# Tier → next_due offset (in hours)
_TIER_OFFSETS_HOURS: dict[str, int] = {
    "active_coverage": 24,         # daily-ish (4×/day cron sweeps eligible rows)
    "watching":        7 * 24,     # weekly
    "cold":            30 * 24,    # monthly
}

# Status → overlay_weight
_STATUS_WEIGHTS: dict[str, float] = {
    "still_operative":      1.0,
    "unknown":              1.0,
    "partially_resolved":   0.3,
    "superseded":           0.1,
}

_VALID_STATUSES = set(_STATUS_WEIGHTS.keys())

_RISK_CATEGORIES = [
    "technology_risk",
    "regulatory_risk",
    "competitive_risk",
    "supply_chain_risk",
    "macro_risk",
    "operational_risk",
]

_OPPORTUNITY_CATEGORIES = [
    "technology_opportunity",
    "regulatory_tailwind",
    "market_expansion",
    "demand_tailwind",
    "competitive_advantage",
]


_SYSTEM_PROMPT = """You are an investment analyst validating whether a stock's
previously-identified risk (or opportunity) is still operative given recent
news flow.

For each item you classify into one of four statuses:

  superseded         → news confirms the risk/opportunity has resolved or
                       been removed (e.g. tariff relief announced, regulatory
                       decision in favor, M&A target acquired, drug approval
                       received). The LA should weight this item at ~0.1×.

  partially_resolved → news partially addresses but doesn't eliminate the
                       item (e.g. tariffs reduced but not removed, investigation
                       narrowed but ongoing, partial guidance raise that doesn't
                       confirm the full opportunity). LA weight ~0.3×.

  still_operative    → news doesn't materially affect the item (or relevant
                       news is absent). The base case — LA weight 1.0×.

  unknown            → genuinely insufficient signal to classify; rare. LA
                       weight 1.0× (treated identically to still_operative).

For each item also return:
  - confidence_0_to_1: your self-rated confidence (0=guess, 1=clear evidence)
  - reasoning: ONE sentence ≤30 words citing the news evidence
  - supporting_news_ids: array of news article IDs that drove the verdict
                         (empty when no relevant news)

Bias guardrails:
  - Do NOT default to "superseded" without a clear, dated news event
    confirming the resolution.
  - Generic "market is up" or "analyst raised PT" headlines are NOT
    supersession evidence.
  - When in doubt, say "still_operative".
  - Aggregate sentiment is NOT supersession; only material event news is."""


def _stable_item_id(item_kind: str, category: str, title: str) -> str:
    """Stable hash to dedupe items across refresh runs."""
    return f"{item_kind}/{category}/{title}"[:400]


def _ensure_t1_coverage(symbol: str, lookback_days: int) -> int:
    """T1-news-coverage upgrade (2026-05-21) — if the symbol has <3 T1
    (reuters/bloomberg/ap/wsj/ft/cnbc/nyt) articles in the lookback
    window, run a GDELT per-symbol fanout against the T1 domain whitelist
    to backfill. GDELT is free and indexes T1 publishers globally.

    Returns the count of newly-written articles (0 when threshold met)."""
    if os.getenv("RISK_VALIDITY_T1_FANOUT", "1") != "1":
        return 0
    try:
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        from sqlalchemy import text as _text
        from ..db import get_engine as _ge

        eng = _ge()
        with eng.connect() as conn:
            since_iso = (_dt.now(_tz.utc) - _td(days=lookback_days)).isoformat()
            t1_count = conn.execute(_text("""
                SELECT count(*) FROM news_articles_raw
                WHERE published_at >= :since
                  AND related_symbols_hint LIKE :pat
                  AND publisher_domain IN
                    ('reuters.com','bloomberg.com','apnews.com',
                     'wsj.com','ft.com','nytimes.com','cnbc.com',
                     'marketwatch.com','economist.com')
            """), {"since": since_iso, "pat": f"%{symbol}%"}).scalar() or 0
        if t1_count >= 3:
            return 0
        log.info(
            "risk_validity: %s has only %d T1 articles in last %dd — running GDELT T1 fanout",
            symbol, t1_count, lookback_days,
        )
        from .news_sources import gdelt_client, google_news_rss
        from .news_ingestion import _persist_with_conn as _persist

        total_written = 0

        # Source 1: GDELT per-symbol fanout (bulk crawl, all T1 domains)
        try:
            res = gdelt_client.fetch_gdelt_for_symbol(symbol, max_records=100)
            rows = res.get("rows") if isinstance(res, dict) else None
            if rows:
                eng = _ge()
                with eng.connect() as conn:
                    r = _persist(rows, conn)
                total_written += int((r or {}).get("written") or 0)
        except Exception as e:
            log.debug("_ensure_t1_coverage GDELT phase failed for %s: %s", symbol, e)

        # Source 2: Google News RSS per (symbol × domain) — complementary
        # surface because search-engine ranking finds different articles
        # than GDELT's crawl. Per-domain max_per_domain=30 keeps the
        # request count modest.
        try:
            res = google_news_rss.fetch_google_news_for_symbol(
                symbol, max_per_domain=30
            )
            rows = res.get("rows") if isinstance(res, dict) else None
            if rows:
                eng = _ge()
                with eng.connect() as conn:
                    r = _persist(rows, conn)
                total_written += int((r or {}).get("written") or 0)
        except Exception as e:
            log.debug("_ensure_t1_coverage Google News phase failed for %s: %s", symbol, e)

        return total_written
    except Exception as e:
        log.debug("_ensure_t1_coverage(%s) skipped: %s", symbol, e)
        return 0


def _gather_news(
    conn,
    symbol: str,
    lookback_days: int,
    min_tier: int = 3,
) -> list[dict[str, Any]]:
    """Pull recent news for symbol (T1–T3 by default — skip Tier-4 PR wires
    + retail opinion which carry high noise / low supersession signal).

    Before reading, opportunistically backfill T1 coverage via GDELT
    per-symbol fanout when the symbol's T1 article count is below the
    threshold — closes the gap that left the AAPL Feb-2026 tariff
    resolution invisible to the supersession classifier.
    """
    backfilled = _ensure_t1_coverage(symbol, lookback_days)
    if backfilled:
        log.info("risk_validity: T1 backfill added %d rows for %s", backfilled, symbol)
    try:
        from .news_summarizer import get_recent_news
    except Exception as e:
        log.warning("risk_validity: news_summarizer import failed: %s", e)
        return []

    articles = get_recent_news(
        symbol, lookback_days=lookback_days, include_pr_wires=False, limit=200
    )
    # Filter to T1+T2+T3 (drop T4) by default.
    return [a for a in articles if a.get("credibility_tier", 4) <= min_tier]


def _render_news_for_prompt(news: list[dict[str, Any]], limit: int) -> str:
    """Compact text rendering of news articles for Haiku context."""
    if not news:
        return "(no news in lookback window)"
    lines: list[str] = []
    for a in news[:limit]:
        nid = a.get("id")
        pub_at = a.get("published_at") or "?"
        source = a.get("source") or "?"
        tier = a.get("credibility_tier") or "?"
        hl = (a.get("headline") or "")[:200]
        lines.append(f"  [{nid}] {pub_at} | T{tier} {source}: {hl}")
    return "\n".join(lines)


def _gather_items_for_symbol(symbol: str) -> list[dict[str, Any]]:
    """Pull (item_kind, category, title, body, filing_as_of, accession_no)
    for the symbol's latest risk + opportunity rows. Capped at
    RISK_VALIDITY_MAX_ITEMS_PER_SYMBOL — we evaluate the most-material
    items per category."""
    items: list[dict[str, Any]] = []
    try:
        from .risk_factors_engine import get_latest_risks
        risks = get_latest_risks(symbol) or {}
        as_of = risks.get("as_of")
        accession = risks.get("accession_no")
        for cat in _RISK_CATEGORIES:
            for entry in (risks.get(cat) or [])[:5]:
                if not isinstance(entry, dict):
                    continue
                title = (entry.get("title") or "").strip()
                desc = (entry.get("description") or "").strip()
                if not (title and desc):
                    continue
                items.append({
                    "item_kind": "risk",
                    "category": cat,
                    "title": title,
                    "body": desc[:600],
                    "filing_as_of": as_of,
                    "accession_no": accession,
                })
    except Exception as e:
        log.debug("risk_validity: risks fetch failed for %s: %s", symbol, e)

    try:
        from .opportunities_engine import get_latest_opportunities
        opps = get_latest_opportunities(symbol) or {}
        as_of = opps.get("as_of")
        accession = opps.get("accession_no")
        for cat in _OPPORTUNITY_CATEGORIES:
            for entry in (opps.get(cat) or [])[:5]:
                if not isinstance(entry, dict):
                    continue
                title = (entry.get("title") or "").strip()
                desc = (entry.get("description") or "").strip()
                if not (title and desc):
                    continue
                items.append({
                    "item_kind": "opportunity",
                    "category": cat,
                    "title": title,
                    "body": desc[:600],
                    "filing_as_of": as_of,
                    "accession_no": accession,
                })
    except Exception as e:
        log.debug("risk_validity: opportunities fetch failed for %s: %s", symbol, e)

    return items[:RISK_VALIDITY_MAX_ITEMS_PER_SYMBOL]


def _call_haiku(symbol: str, items: list[dict[str, Any]], news: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Send the (symbol, items, news) tuple to Haiku and parse the per-item
    verdicts. Returns one verdict dict per input item. On failure, returns
    a list of all-unknown verdicts (graceful degradation)."""
    rendered_news = _render_news_for_prompt(news, RISK_VALIDITY_MAX_NEWS_FOR_PROMPT)
    today = datetime.now(timezone.utc).date().isoformat()

    item_block_lines: list[str] = []
    for idx, it in enumerate(items, start=1):
        item_block_lines.append(
            f"[#{idx}] kind={it['item_kind']} category={it['category']} "
            f"filed_as_of={it.get('filing_as_of') or '?'}\n"
            f"     title: {it['title']}\n"
            f"     body:  {it['body']}"
        )
    items_text = "\n".join(item_block_lines)

    user = (
        f"Symbol: {symbol}\n"
        f"Today: {today}\n\n"
        f"Items to classify ({len(items)}):\n{items_text}\n\n"
        f"Recent news (last {RISK_VALIDITY_NEWS_LOOKBACK_DAYS} days, "
        f"investment-grade + semi-pro sources only):\n{rendered_news}\n\n"
        f"For EACH item return one object in the `verdicts` array, in the\n"
        f"same order as the items above. Use the integer index #1, #2, ...\n"
        f"as `item_index`. Return `verdicts: [{{item_index, status, "
        f"confidence_0_to_1, reasoning, supporting_news_ids[]}}]`."
    )

    schema_hint = {
        "verdicts": (
            "list of {item_index (int), "
            "status (still_operative|superseded|partially_resolved|unknown), "
            "confidence_0_to_1 (float 0-1), "
            "reasoning (string under 30 words), "
            "supporting_news_ids (list of integer article IDs from the news block)}"
        )
    }

    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "risk_validity",
            system=_SYSTEM_PROMPT,
            user=user,
            schema_hint=schema_hint,
            model=RISK_VALIDITY_MODEL,
        )
    except Exception as e:
        log.warning("risk_validity: Haiku call failed for %s: %s", symbol, e)
        return [
            {
                "status": "unknown",
                "confidence_0_to_1": 0.0,
                "reasoning": f"haiku_error:{e}"[:200],
                "supporting_news_ids": [],
            }
            for _ in items
        ]

    verdicts_raw = raw.get("verdicts") if isinstance(raw, dict) else None
    if not isinstance(verdicts_raw, list):
        return [
            {"status": "unknown", "confidence_0_to_1": 0.0,
             "reasoning": "haiku_malformed_response", "supporting_news_ids": []}
            for _ in items
        ]

    # Map back by item_index → original position
    by_index: dict[int, dict[str, Any]] = {}
    for v in verdicts_raw:
        if not isinstance(v, dict):
            continue
        try:
            idx = int(v.get("item_index"))
        except (TypeError, ValueError):
            continue
        by_index[idx] = v

    out: list[dict[str, Any]] = []
    for i, _ in enumerate(items, start=1):
        v = by_index.get(i, {})
        status = str(v.get("status") or "unknown").strip().lower()
        if status not in _VALID_STATUSES:
            status = "unknown"
        try:
            conf = float(v.get("confidence_0_to_1") or 0.0)
            conf = max(0.0, min(1.0, conf))
        except (TypeError, ValueError):
            conf = 0.0
        reasoning = str(v.get("reasoning") or "").strip()[:400]
        ids_raw = v.get("supporting_news_ids") or []
        if not isinstance(ids_raw, list):
            ids_raw = []
        ids: list[int] = []
        for x in ids_raw:
            try:
                ids.append(int(x))
            except (TypeError, ValueError):
                pass
        out.append({
            "status": status,
            "confidence_0_to_1": conf,
            "reasoning": reasoning,
            "supporting_news_ids": ids[:10],
        })
    return out


def _upsert_overlay_row(
    conn,
    *,
    symbol: str,
    item_kind: str,
    category: str,
    title: str,
    filing_as_of: Any,
    accession_no: str | None,
    verdict: dict[str, Any],
    tier: str,
    next_due: datetime,
) -> None:
    """Insert or update one overlay row. Uses the UNIQUE (symbol, item_kind,
    category, title, filing_as_of) constraint."""
    status = verdict.get("status") or "unknown"
    overlay_weight = _STATUS_WEIGHTS.get(status, 1.0)
    reasoning = verdict.get("reasoning") or ""
    news_ids = json.dumps(verdict.get("supporting_news_ids") or [])

    is_sqlite = conn.engine.dialect.name == "sqlite"
    now = datetime.now(timezone.utc)

    payload = {
        "symbol": symbol.strip().upper(),
        "item_kind": item_kind,
        "category": category,
        "title": title[:400],
        "filing_as_of": filing_as_of,
        "accession_no": accession_no,
        "status": status,
        "confidence": verdict.get("confidence_0_to_1"),
        "overlay_weight": overlay_weight,
        "supersession_reason": reasoning[:2000],
        "news_ids_json": news_ids,
        "now": now,
        "next_due": next_due,
        "tier": tier,
        "model": RISK_VALIDITY_MODEL,
    }

    if is_sqlite:
        conn.execute(text("""
            INSERT INTO risk_validity_overlay
              (symbol, item_kind, risk_category, risk_title, filing_as_of,
               accession_no, status, confidence, overlay_weight,
               supersession_reason, news_article_ids, last_validated_at,
               next_due, refresh_tier, haiku_model)
            VALUES
              (:symbol, :item_kind, :category, :title, :filing_as_of,
               :accession_no, :status, :confidence, :overlay_weight,
               :supersession_reason, :news_ids_json, :now,
               :next_due, :tier, :model)
            ON CONFLICT (symbol, item_kind, risk_category, risk_title, filing_as_of)
            DO UPDATE SET
               status = excluded.status,
               confidence = excluded.confidence,
               overlay_weight = excluded.overlay_weight,
               supersession_reason = excluded.supersession_reason,
               news_article_ids = excluded.news_article_ids,
               last_validated_at = excluded.last_validated_at,
               next_due = excluded.next_due,
               refresh_tier = excluded.refresh_tier,
               haiku_model = excluded.haiku_model
        """), payload)
    else:
        conn.execute(text("""
            INSERT INTO risk_validity_overlay
              (symbol, item_kind, risk_category, risk_title, filing_as_of,
               accession_no, status, confidence, overlay_weight,
               supersession_reason, news_article_ids, last_validated_at,
               next_due, refresh_tier, haiku_model)
            VALUES
              (:symbol, :item_kind, :category, :title, :filing_as_of,
               :accession_no, :status, :confidence, :overlay_weight,
               :supersession_reason, CAST(:news_ids_json AS jsonb), :now,
               :next_due, :tier, :model)
            ON CONFLICT (symbol, item_kind, risk_category, risk_title, filing_as_of)
            DO UPDATE SET
               status = EXCLUDED.status,
               confidence = EXCLUDED.confidence,
               overlay_weight = EXCLUDED.overlay_weight,
               supersession_reason = EXCLUDED.supersession_reason,
               news_article_ids = EXCLUDED.news_article_ids,
               last_validated_at = EXCLUDED.last_validated_at,
               next_due = EXCLUDED.next_due,
               refresh_tier = EXCLUDED.refresh_tier,
               haiku_model = EXCLUDED.haiku_model
        """), payload)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def refresh_symbol(
    symbol: str,
    *,
    force: bool = False,
    tier: str = "watching",
) -> dict[str, Any]:
    """One-shot validation pass for a symbol's filing risks + opportunities.

    Args:
        symbol: ticker to refresh
        force: when True, refresh even if next_due hasn't elapsed
        tier:  scheduling tier ('active_coverage' | 'watching' | 'cold');
               controls next_due offset

    Returns:
        {"ok": bool, "symbol": str, "items_evaluated": int,
         "rows_persisted": int, "status_counts": {...}, "reason": str?}
    """
    sym = (symbol or "").strip().upper()
    if not _risk_validity_enabled():
        return {"ok": True, "symbol": sym, "skipped": True, "reason": "flag_off"}

    items = _gather_items_for_symbol(sym)
    if not items:
        return {
            "ok": True, "symbol": sym, "items_evaluated": 0,
            "rows_persisted": 0, "reason": "no_items",
        }

    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            news = _gather_news(conn, sym, RISK_VALIDITY_NEWS_LOOKBACK_DAYS)
    except Exception as e:
        log.warning("risk_validity: news fetch failed for %s: %s", sym, e)
        news = []

    verdicts = _call_haiku(sym, items, news)

    # Compute next_due once per refresh
    offset_h = _TIER_OFFSETS_HOURS.get(tier, 7 * 24)
    next_due = datetime.now(timezone.utc) + timedelta(hours=offset_h)

    persisted = 0
    status_counts: dict[str, int] = {}
    try:
        eng = get_engine()
        with eng.begin() as conn:
            for it, v in zip(items, verdicts):
                try:
                    _upsert_overlay_row(
                        conn,
                        symbol=sym,
                        item_kind=it["item_kind"],
                        category=it["category"],
                        title=it["title"],
                        filing_as_of=it.get("filing_as_of"),
                        accession_no=it.get("accession_no"),
                        verdict=v,
                        tier=tier,
                        next_due=next_due,
                    )
                    persisted += 1
                    status_counts[v["status"]] = status_counts.get(v["status"], 0) + 1
                except Exception as ie:
                    log.warning(
                        "risk_validity: upsert failed for %s/%s/%s: %s",
                        sym, it["category"], it["title"][:40], ie,
                    )
    except Exception as e:
        log.warning("risk_validity: persist phase failed for %s: %s", sym, e)

    return {
        "ok": True,
        "symbol": sym,
        "items_evaluated": len(items),
        "rows_persisted": persisted,
        "status_counts": status_counts,
        "news_articles_seen": len(news),
        "tier": tier,
        "model": RISK_VALIDITY_MODEL,
    }


def get_overlay(symbol: str) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Read all overlay rows for a symbol, keyed by
    (item_kind, risk_category, risk_title). Used by analyst_tools to join
    overlay verdicts onto per-item dicts. Returns empty dict on read
    failure — engine pattern never raises.

    Cached on the connection caller's side (per-LA-run); this helper does
    a fresh read each call so callers can cache if they want."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return {}
    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT item_kind, risk_category, risk_title, status,
                       overlay_weight, supersession_reason, confidence,
                       last_validated_at
                FROM risk_validity_overlay
                WHERE symbol = :sym
                ORDER BY last_validated_at DESC
            """), {"sym": sym}).fetchall()
    except Exception as e:
        log.debug("get_overlay(%s) read failed: %s", sym, e)
        return {}

    out: dict[tuple[str, str, str], dict[str, Any]] = {}
    for r in rows:
        key = (str(r[0] or ""), str(r[1] or ""), str(r[2] or ""))
        # First (most-recent) entry per key wins.
        if key in out:
            continue
        out[key] = {
            "item_kind": r[0],
            "category": r[1],
            "title": r[2],
            "status": r[3],
            "overlay_weight": float(r[4]) if r[4] is not None else 1.0,
            "supersession_reason": r[5],
            "confidence": float(r[6]) if r[6] is not None else None,
            "last_validated_at": (
                r[7].isoformat() if hasattr(r[7], "isoformat") else str(r[7] or "")
            ),
        }
    return out


def _eligible_symbols_for_tier(conn, tier: str, limit: int) -> list[str]:
    """Return symbols whose overlay rows are due for refresh (or never
    refreshed) at the given tier. Universe selection:
      - active_coverage: pull from coverage_universe.tier='active_coverage'
      - watching:        coverage_universe.tier='watching'
      - cold:            everything else in coverage_universe (or any
                         symbol that has risks but no overlay)
    """
    now = datetime.now(timezone.utc)
    try:
        if tier in ("active_coverage", "watching"):
            rows = conn.execute(text("""
                SELECT cu.symbol
                FROM coverage_universe cu
                WHERE cu.tier = :tier
                  AND cu.removed_at IS NULL
                  AND NOT EXISTS (
                    SELECT 1 FROM risk_validity_overlay rvo
                    WHERE rvo.symbol = cu.symbol
                      AND rvo.next_due > :now
                  )
                ORDER BY cu.symbol
                LIMIT :lim
            """), {"tier": tier, "now": now, "lim": int(limit)}).fetchall()
        else:
            # cold tier — pull any symbol with risks but no recent overlay
            rows = conn.execute(text("""
                SELECT DISTINCT frf.symbol
                FROM filing_risk_factors frf
                LEFT JOIN risk_validity_overlay rvo
                  ON rvo.symbol = frf.symbol
                WHERE rvo.next_due IS NULL OR rvo.next_due <= :now
                ORDER BY frf.symbol
                LIMIT :lim
            """), {"now": now, "lim": int(limit)}).fetchall()
        return [r[0] for r in rows if r and r[0]]
    except Exception as e:
        log.warning("risk_validity: eligible-symbol lookup failed (%s): %s", tier, e)
        return []


def run_validity_refresh_batch(
    tier: str = "watching",
    *,
    limit: int = 200,
    pace_seconds: float = 0.0,
) -> dict[str, Any]:
    """Scheduler entry. Pulls eligible symbols at the given tier and
    refreshes each. Pacing optional — Haiku is fast + low-cost so we
    don't usually need to throttle."""
    if not _risk_validity_enabled():
        return {"ok": True, "skipped": True, "reason": "flag_off"}

    import time
    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            symbols = _eligible_symbols_for_tier(conn, tier, limit)
    except Exception as e:
        log.warning("risk_validity batch: pull symbols failed: %s", e)
        return {"ok": False, "tier": tier, "error": str(e)}

    log.info("risk_validity batch tier=%s symbols=%d", tier, len(symbols))
    stats = {"scanned": 0, "ok": 0, "no_items": 0, "errors": 0,
             "items_evaluated": 0, "rows_persisted": 0,
             "status_counts": {}}
    for sym in symbols:
        stats["scanned"] += 1
        r = refresh_symbol(sym, tier=tier)
        if not r.get("ok"):
            stats["errors"] += 1
            continue
        if r.get("reason") == "no_items":
            stats["no_items"] += 1
            continue
        stats["ok"] += 1
        stats["items_evaluated"] += int(r.get("items_evaluated") or 0)
        stats["rows_persisted"] += int(r.get("rows_persisted") or 0)
        for k, v in (r.get("status_counts") or {}).items():
            stats["status_counts"][k] = stats["status_counts"].get(k, 0) + int(v or 0)
        if pace_seconds:
            time.sleep(pace_seconds)
    log.info("risk_validity batch tier=%s done: %s", tier, stats)
    return {"ok": True, "tier": tier, **stats}
