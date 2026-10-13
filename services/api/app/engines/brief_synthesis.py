"""brief_synthesis — the Analyst's Note: a Sonnet-authored weekly perspective.

Reads the portfolio's already-computed signals (Lead Analyst verdicts with
variant perception + bull/bear, thesis health, the day's insights, candidate
opportunities, and the macro + geopolitical backdrop) and authors ONE
narrative analyst note per user per ISO week — a written perspective
(headline → market take → portfolio read → single-stock notes → idea pitch
→ what to watch), NOT an enumerated feed of flags.

One author, one object, two renderers: the Portfolio update attaches it as
``brief['narrative']`` (morning_brief) and the weekly email reads the SAME
persisted row. Modeled on ``geopolitics_engine.refresh_geopolitics`` —
assemble context → ONE ``_call_claude`` → validate/normalize → persist →
safe fallback. Engine contract: returns ``{"ok": bool, ...}``, never raises.

Guardrails (enforced in the prompt AND a post-filter): research-not-advice
(no buy/sell orders, no price-targets-as-orders), cite only facts present in
the assembled context (no free web, no fabrication), lead with the so-what,
no gamification.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine
from app.engines.expectations import read_pref

log = logging.getLogger(__name__)

# --- Tunables (safe defaults; ship dark) -----------------------------------
BRIEF_SYNTHESIS_ENABLED = os.getenv("BRIEF_SYNTHESIS_ENABLED", "0").lower() in ("1", "true", "yes")
BRIEF_SYNTHESIS_MODEL = os.getenv("BRIEF_SYNTHESIS_MODEL", "claude-sonnet-4-6")
BRIEF_SYNTHESIS_TOP_HOLDINGS = int(os.getenv("BRIEF_SYNTHESIS_TOP_HOLDINGS", "5"))
BRIEF_SYNTHESIS_CACHE_TTL = int(os.getenv("BRIEF_SYNTHESIS_CACHE_TTL", "14400"))  # 4h
# Weekly email = a true week-in-review (vs reusing the latest daily note).
# Default on; env-disable reverts to the reuse-latest-daily behavior.
WEEKLY_REVIEW_ENABLED = os.getenv("WEEKLY_REVIEW_ENABLED", "1").lower() in ("1", "true", "yes")
WEEKLY_REVIEW_LOOKBACK_DAYS = int(os.getenv("WEEKLY_REVIEW_LOOKBACK_DAYS", "7"))

# In-process per-user/week cache: {(user_id, period_start): (note_dict, ts)}
_note_cache: dict[tuple[str, str], tuple[dict, float]] = {}
# Separate per-user/iso-week cache for the weekly review.
_week_note_cache: dict[tuple[str, str], tuple[dict, float]] = {}
# Market-wide (shared, no per-user) cache for the no-holdings market-only note.
_market_note_cache: dict[tuple[str, str], tuple[dict, float]] = {}

# Fire-and-forget authoring guard so the request path never blocks on the
# ~30s Sonnet call and we don't spawn duplicate authors for one user.
_inflight: set[str] = set()
_inflight_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Prompt + schema
# ---------------------------------------------------------------------------

ANALYST_VOICE_PROMPT = (
    "You are Dawo, a sharp, plain-spoken equity analyst writing a private "
    "WEEKLY PORTFOLIO PERSPECTIVE for ONE investor about THEIR OWN portfolio. "
    "Lead with the single thread that matters for the coming week, take a clear "
    "view, explain the SO-WHAT, and make it genuinely useful in a wealth review. "
    "The perspective must remain honest and useful for the full week — not read "
    "like a transient morning-news recap or a checklist of flags.\n\n"
    "VOICE\n"
    "- Open with the one thread that matters for THIS portfolio this week; everything "
    "ties back to their holdings.\n"
    "- Be specific and opinionated. Name tickers. Connect dots ACROSS holdings "
    "(a pattern the reader can't see from a list of separate cards).\n"
    "- Surface the variant view — what the consensus is missing — when the data "
    "supports it. That is the most interesting part of any note.\n"
    "- When recent news materially bears on a holding, weave in the actual "
    "development (name it) and whether the coverage skews bullish or bearish — "
    "but only news present in the context, and weight credible sources over PR.\n"
    "- For 'market_news', read the TOP MARKET NEWS list and pick the 3 stories "
    "that most move the BROAD market (macro/Fed/rates/policy/sector). Give each a "
    "sharp one-line analysis of what it means — the read a market strategist "
    "would lead the morning with. Pick from the list only; never invent a story.\n"
    "- Plain English. If you use a term of art, define it in three words. No "
    "filler, no hedging-to-neutral, no greetings, no sign-off.\n"
    "- Avoid undated phrases such as 'today', 'again', 'in a few days', or 'just "
    "happened'. Name a date or evidence period when recency matters.\n"
    "- Every claim must trace to a fact in the CONTEXT below. Use ONLY numbers and "
    "events present in the context. Never invent a figure, a date, or an event.\n\n"
    "HARD RULES (a violation makes the note unusable)\n"
    "- This is RESEARCH, not advice. NEVER tell the reader to buy, sell, short, "
    "add, trim, or exit. NEVER state a price target as an instruction. You MAY "
    "say a thesis is 'under pressure', 'playing out', or that you'd 'lean into / "
    "be cautious on' a view — framed as analysis, not an order.\n"
    "- No gamification: no streaks, no 'check back daily', no celebrating a green "
    "day. Daily P&L is context, never the point.\n"
    "- If a section has no real signal in the context, return it empty rather than "
    "padding with generic filler.\n\n"
    "Return the structured JSON note. Each field is described in the schema."
)

# Flat schema_hint (see openai_llm._schema_hint_to_tool): arrays whose hint
# contains "{...}" become array-of-object; all top-level fields are required.
NOTE_SCHEMA: dict = {
    "headline": (
        "string — a punchy 6-12 word subject-line summary of the single most "
        "important thing for this portfolio this week (e.g. \"Margin pressure is the "
        "week's thread — three names to watch\"). No ticker soup, no 'update'."
    ),
    "market_take": (
        "string — the lede, 1-2 sentences (~45 words max): the one thing that "
        "matters for THIS portfolio this week, threading the macro/geopolitical "
        "backdrop with the dominant cross-holding theme. Plain English, no greeting."
    ),
    "market_news": (
        "list of {headline, analysis} objects — the 3 news stories MOST impacting "
        "the BROAD stock market right now (favor macro / Fed / rates / policy / "
        "sector-wide; include a single company only if its move genuinely moves "
        "the market). headline = the story in your own words (~10 words); analysis "
        "= your 1-2 sentence insight on what it means for markets, and flag "
        "portfolio relevance only when direct. Use ONLY items from the TOP MARKET "
        "NEWS list in the context — never invent a story. Empty list if none."
    ),
    "portfolio_read": (
        "string — 2-3 sentences of thesis-level synthesis ACROSS holdings: the "
        "dominant pattern (name the tickers) AND the offsetting strength. The "
        "connective insight a category-grouped feed cannot give. Cite only facts "
        "in the context."
    ),
    "stock_notes": (
        "list of {symbol, body} objects — 2 to 4 notes on the holdings with the "
        "most material change. Each body is 1-2 sentences that BLEND what "
        "consensus misses (variant perception) + the latest triggering signal + "
        "the decision frame (what it means / the next test). Not a price target, "
        "not an order."
    ),
    "idea_pitch": (
        "object {symbol, body} — the single most compelling NOT-held idea as a "
        "one-sentence pitch (why now + how it fits the portfolio). Use an empty "
        "object {} if nothing is compelling. Research framing, never 'buy'."
    ),
    "watch_items": (
        "list of {symbol, body} objects — 2 to 3 forward catalysts. Each body "
        "names the decision window AND what would change the view (the falsifier). "
        "Forward judgment, not a bare date."
    ),
}

# Weekly-review framing. Prepended to the UNCHANGED ANALYST_VOICE_PROMPT so the
# voice/tone stay identical to the daily note — only the TIME WINDOW and the
# per-field meaning are reframed from "today" to "the past week".
WEEKLY_REVIEW_PREAMBLE = (
    "THIS IS A WEEKLY REVIEW, not a daily note. Synthesize the PAST WEEK for "
    "this portfolio and look to the WEEK AHEAD — do not write as if it were a "
    "single trading day. Reframe the fields accordingly:\n"
    "- headline: the one thread that defined the investor's WEEK.\n"
    "- market_take: the week's lede — how the week unfolded for THIS portfolio.\n"
    "- portfolio_read: what SHIFTED across holdings this week (the verdict/"
    "conviction moves + the week's movers), not a one-day snapshot.\n"
    "- stock_notes: the 2-4 holdings with the most CHANGE over the week (a "
    "verdict change, a big weekly move, or an earnings report) — what changed "
    "and what it means now.\n"
    "- watch_items: what's ON DECK NEXT WEEK (earnings, catalysts) and the "
    "decision/falsifier for each.\n"
    "- market_news: the week's defining macro/market stories (from the list).\n"
    "Everything still ties to their holdings; cite only facts in the context.\n\n"
)

# Market-only framing (no-holdings users). Prepended to the UNCHANGED
# ANALYST_VOICE_PROMPT — same voice; the reader just has no portfolio yet, so
# the note is about the BROAD MARKET and portfolio-specific fields stay empty.
MARKET_ONLY_PREAMBLE = (
    "THIS READER HAS NO PORTFOLIO YET — write a MARKET-ONLY note about the broad "
    "market, NOT about any holdings. Author ONLY these fields; leave every "
    "portfolio-specific field EMPTY:\n"
    "- headline: the one thing that matters in the market this week (6-12 words).\n"
    "- market_take: the lede — the single most important market thread for the "
    "week (macro / Fed / rates / sector rotation), 1-2 sentences. "
    "This is the market read, not a portfolio read.\n"
    "- market_news: the 3 stories MOST moving the market, each with a sharp "
    "one-line read. Use the TOP MARKET NEWS list only; never invent a story.\n"
    "- watch_items: 0-3 forward MARKET catalysts (Fed meeting, CPI, jobs report) "
    "with the decision window — market-level, no holdings.\n"
    "- portfolio_read: EMPTY string. stock_notes: EMPTY list. idea_pitch: {}.\n"
    "Cite only facts in the CONTEXT below.\n\n"
)


# Advice-verb tripwire — a safety net behind the prompt ban. Matches explicit
# order language; analysis verbs ('lean into', 'under pressure') pass.
_ADVICE_PATTERNS = [
    r"\byou should (buy|sell|short|add|trim|exit|dump|sell off)\b",
    r"\b(we|i) recommend (buying|selling|shorting|adding|trimming|exiting)\b",
    r"\b(buy|sell|short|dump) (it|now|the stock|shares|more|your)\b",
    r"\b(buy|sell) (this|that) (stock|name|now)\b",
    r"\b(exit|close|dump|offload) your (position|stake|shares)\b",
    r"\bprice target (of|:)\s*\$?\d",
    r"\b(set|place) a (stop|limit)\b",
]
_ADVICE_RE = re.compile("|".join(_ADVICE_PATTERNS), re.IGNORECASE)


def _contains_advice(text_val: str) -> bool:
    return bool(text_val) and bool(_ADVICE_RE.search(text_val))


def _json_loads_safe(val):
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

def narrative_period_start(asof: date | None = None) -> str:
    """Return the Monday UTC date that owns the weekly portfolio narrative."""
    current = asof or datetime.now(timezone.utc).date()
    return (current - timedelta(days=current.weekday())).isoformat()


def narrative_period_end(period_start: str | None = None) -> str:
    start = date.fromisoformat(period_start or narrative_period_start())
    return (start + timedelta(days=6)).isoformat()


def _with_period_metadata(note: dict, period_start: str | None = None) -> dict:
    start = period_start or narrative_period_start()
    note["cadence"] = "weekly"
    note["period_start"] = start
    note["period_end"] = narrative_period_end(start)
    return note


def _cache_get(user_id: str) -> dict | None:
    key = (user_id, narrative_period_start())
    entry = _note_cache.get(key)
    if entry is None:
        return None
    note, ts = entry
    if time.time() - ts > BRIEF_SYNTHESIS_CACHE_TTL:
        _note_cache.pop(key, None)
        return None
    return note


def _cache_set(user_id: str, note: dict) -> None:
    _note_cache[(user_id, narrative_period_start())] = (note, time.time())


# ---------------------------------------------------------------------------
# Context assembly (deterministic; reuses existing accessors)
# ---------------------------------------------------------------------------

def _held_symbols(conn, user_id: str) -> list[str]:
    rows = conn.execute(text(
        "SELECT DISTINCT symbol FROM portfolio_positions "
        "WHERE (user_id = :uid OR user_id IS NULL) AND COALESCE(qty, 0) > 0"
    ), {"uid": user_id}).fetchall()
    return [str(r[0]).upper() for r in rows if r[0]]


def _select_focus_symbols(thesis: list[dict], movers: list[dict],
                          insights: list[dict], held: list[str]) -> list[str]:
    """Pick the holdings with the most material change for deep notes.

    Priority: threatened/watch theses → high-urgency insight symbols → biggest
    movers. Deduped, capped at BRIEF_SYNTHESIS_TOP_HOLDINGS.
    """
    held_set = set(held)
    ordered: list[str] = []

    def _add(sym: str | None):
        if not sym:
            return
        s = str(sym).upper()
        if s in held_set and s not in ordered:
            ordered.append(s)

    for t in thesis:
        if t.get("status") in ("threatened", "watch"):
            _add(t.get("symbol"))
    for ins in insights:
        if str(ins.get("urgency", "")).lower() == "high":
            _add(ins.get("symbol"))
    for m in sorted(movers, key=lambda x: abs(x.get("change_pct", 0) or 0), reverse=True):
        _add(m.get("symbol"))
    # Backfill with any remaining holding so a quiet portfolio still gets notes.
    for s in held:
        _add(s)
    return ordered[:BRIEF_SYNTHESIS_TOP_HOLDINGS]


def _assemble_note_context(user_id: str) -> tuple[str, dict] | None:
    """Build the LLM context string + meta. Returns None if no positions.

    Reuses already-built accessors; computes no new signals. Each block
    degrades gracefully — a missing source just omits its section.
    """
    # Lazy imports avoid an import cycle (morning_brief imports this module).
    from .morning_brief import _build_portfolio_recap, _build_calendar
    from .thesis_health import compute_thesis_health
    from .advisor_insights import fetch_todays_insights

    eng = get_engine()
    with eng.connect() as conn:
        recap = _build_portfolio_recap(conn, user_id)
        if not recap or recap.get("position_count", 0) == 0:
            return None
        held = _held_symbols(conn, user_id)
        calendar = _build_calendar(conn, held)

    thesis = compute_thesis_health(user_id, held) or []
    try:
        insights = fetch_todays_insights(user_id) or []
    except Exception:
        insights = []

    # Macro + geopolitical backdrop (shared across users; cheap reads).
    macro = geo = None
    try:
        from .macro_regime import get_latest_regime
        macro = get_latest_regime()
    except Exception:
        pass
    try:
        from .geopolitics_engine import get_latest_geopolitics
        geo = get_latest_geopolitics()
    except Exception:
        pass

    # Candidate (non-held) ideas for the pitch.
    opps: list[dict] = []
    try:
        from .opportunities import get_unified_opportunities
        res = get_unified_opportunities(user_id, limit=8)
        opps = [o for o in (res.get("opportunities") or []) if not o.get("held")][:6]
    except Exception:
        pass

    focus = _select_focus_symbols(thesis, recap.get("top_movers", []), insights, held)

    # Rich per-holding research digests (the richest single-stock-note input).
    digests: list[str] = []
    try:
        from .advisor import build_symbol_context_block
        for sym in focus:
            try:
                block = build_symbol_context_block(sym, is_pro=True)
                if block:
                    digests.append(block.strip())
            except Exception:
                continue
    except Exception:
        pass

    # Recent news on the focus holdings — the previously-dark asset. News is
    # fully ingested (credibility-tiered, sentiment-aggregated) but was never
    # surfaced in the brief; render_news_block gives the LLM "what's actually
    # being written" so the market take + single-stock notes can reference it.
    news_blocks: list[str] = []
    try:
        from .news_summarizer import render_news_block
        for sym in focus:
            try:
                nb = render_news_block(sym, lookback_days=14, top_n=3)
            except Exception:
                nb = None
            if nb:
                news_blocks.append(f"### {sym}\n{nb.strip()[:1600]}")
    except Exception:
        pass

    # Market-wide news pool — the top stories moving the broad market, for the
    # note's "top market news" pick (not symbol-scoped, unlike news_blocks).
    market_news_block = None
    try:
        from .news_summarizer import render_market_news_block
        market_news_block = render_market_news_block(lookback_days=2, limit=18)
    except Exception:
        market_news_block = None

    # Map symbol → top insight id (for evidence_refs on the rendered note).
    insight_by_symbol: dict[str, int] = {}
    for ins in insights:
        sym = str(ins.get("symbol") or "").upper()
        if sym and sym not in insight_by_symbol and ins.get("id") is not None:
            try:
                insight_by_symbol[sym] = int(ins["id"])
            except Exception:
                pass

    # ---- Render the context string ----
    parts: list[str] = []
    parts.append("## PORTFOLIO SNAPSHOT")
    _mc = recap.get("market_context") or {}
    _closed = _mc.get("is_market_open") is False
    parts.append(
        f"Value ${recap.get('total_value', 0):,.0f} · day {recap.get('day_change_pct', 0):+.1f}% "
        f"vs SPY {recap.get('spy_change_pct', 0):+.1f}% · {recap.get('position_count', 0)} positions · "
        f"holdings: {', '.join(held) if held else 'none'}"
    )
    if _closed:
        # Market closed: the figures above are last-close values, not live moves.
        # Tell the author so the prose never frames a stale figure as "today's".
        parts.append(
            f"NOTE: the US market is closed ({_mc.get('market_status', 'closed')}); the figures "
            f"above are as of the last close ({_mc.get('last_trading_date', 'n/a')}). Frame them as "
            "the last session / the week so far — never as today's move."
        )
    movers = recap.get("top_movers") or []
    if movers:
        parts.append(("Recent movers (last close): " if _closed else "Today's movers: ") + ", ".join(
            f"{m['symbol']} {m['change_pct']:+.1f}%" for m in movers[:6]
        ))

    # Structured broad-market read (index, breadth, sector rotation, VIX) — the
    # same cached snapshot the Today "The market" section renders, so the LLM
    # lede threads real rotation/breadth, not just regime + geopolitics.
    snap = None
    try:
        from .market_snapshot import build_market_snapshot
        snap = build_market_snapshot()
        if not snap.get("available"):
            snap = None
    except Exception:
        snap = None

    if macro or geo or snap:
        parts.append("\n## MARKET BACKDROP")
        if macro:
            sig = ", ".join(str(s) for s in (macro.get("active_signals") or [])[:4])
            parts.append(
                f"Regime: {macro.get('regime', 'n/a')} · recession-prob "
                f"{macro.get('recession_prob')} · rate trend {macro.get('rate_trend', 'n/a')}"
                + (f" · signals: {sig}" if sig else "")
            )
        if snap:
            idx = snap.get("index") or {}
            if idx:
                parts.append(("Index (last close): " if _closed else "Index today: ") + ", ".join(f"{s} {v['change_pct']:+.1f}%" for s, v in idx.items()))
            b = snap.get("breadth") or {}
            if b.get("read"):
                parts.append("Breadth: " + str(b["read"]))
            rot = snap.get("rotation")
            if rot and (rot.get("leading") or rot.get("lagging")):
                parts.append(
                    f"Sector rotation — leading: {', '.join(rot.get('leading') or [])}; "
                    f"lagging: {', '.join(rot.get('lagging') or [])}"
                )
            v = snap.get("vix")
            if v and v.get("band"):
                parts.append(f"VIX {v.get('value')} ({v.get('band')})")
        if geo and geo.get("stress_score") is not None:
            themes = ", ".join(
                t.get("theme", "") for t in (geo.get("active_themes") or [])[:3] if isinstance(t, dict)
            )
            parts.append(
                f"Geopolitical stress: {geo.get('stress_score')}/100"
                + (f" · themes: {themes}" if themes else "")
            )

    if market_news_block:
        parts.append("\n" + market_news_block)

    if thesis:
        parts.append("\n## THESIS HEALTH (per holding)")
        for t in thesis:
            cd = t.get("conviction_delta")
            cd_str = f" · conviction Δ{cd:+d}" if isinstance(cd, int) and cd else ""
            reasons = t.get("reasons") or ([t["reason"]] if t.get("reason") else [])
            why = "; ".join(str(r) for r in reasons[:3])
            parts.append(f"- {t.get('symbol')} [{t.get('status')}]{cd_str}: {why}")

    if insights:
        parts.append("\n## TODAY'S EVENTS (signals fired for the portfolio)")
        for ins in insights[:14]:
            sym = ins.get("symbol") or "—"
            detail = (ins.get("detail") or "").strip()
            line = f"- [{ins.get('urgency', 'normal')}] {sym} {ins.get('type', '')}: {ins.get('headline', '')}"
            if detail:
                line += f" — {detail[:180]}"
            parts.append(line)

    if digests:
        parts.append("\n## DEEP RESEARCH DIGESTS (Dawo's verdict, scenarios, variant view per focus holding)")
        for d in digests:
            parts.append(d[:2400])

    if news_blocks:
        parts.append("\n## RECENT NEWS ON YOUR HOLDINGS (credibility-tiered, sentiment-aggregated; last 14 days)")
        parts.extend(news_blocks)

    if opps:
        parts.append("\n## CANDIDATE IDEAS (NOT currently held — for the idea pitch only)")
        for o in opps:
            bits = [str(o.get("symbol"))]
            if o.get("view"):
                bits.append(str(o["view"]))
            if o.get("conviction") is not None:
                bits.append(f"conv {o['conviction']}")
            if o.get("upside_pct") is not None:
                bits.append(f"upside {o['upside_pct']}%")
            head = " · ".join(bits)
            extra = o.get("why_now") or o.get("variant_perception") or o.get("thesis") or o.get("channel_reason") or ""
            parts.append(f"- {head}: {str(extra)[:200]}")

    parts.append(
        f"\n## YOUR TASK\nWrite the portfolio perspective for the week "
        f"{narrative_period_start()} through {narrative_period_end()} as the structured JSON note. "
        "Lead with the single thread that can remain useful throughout that week. "
        "Synthesize across holdings, and use dates or evidence periods when recency matters. "
        "Cite only the facts above. Research, not advice."
    )

    context = "\n".join(parts)
    meta = {
        "held": held,
        "insight_by_symbol": insight_by_symbol,
        "focus": focus,
        "calendar": calendar,
        "n_thesis": len(thesis),
        "n_insights": len(insights),
    }
    return context, meta


# ---------------------------------------------------------------------------
# Normalize + guardrail post-filter
# ---------------------------------------------------------------------------

def _clean_str(val, limit: int) -> str:
    return str(val or "").strip()[:limit]


def _normalize_note(raw: dict | None, meta: dict) -> dict | None:
    """Validate, clamp, and run the advice-verb post-filter. Returns the note
    dict or None (→ caller falls back to the deterministic brief)."""
    if not isinstance(raw, dict):
        return None

    headline = _clean_str(raw.get("headline"), 160)
    market_take = _clean_str(raw.get("market_take"), 600)
    portfolio_read = _clean_str(raw.get("portfolio_read"), 900)

    # The lede is the floor — without it there is no note.
    if not market_take and not portfolio_read:
        return None

    insight_by_symbol = meta.get("insight_by_symbol", {})

    def _ref(sym: str | None) -> list[dict]:
        s = str(sym or "").upper()
        if not s:
            return []
        return [{"symbol": s, "insight_id": insight_by_symbol.get(s)}]

    # Top market news — the 3 broad-market stories + Dawo's analysis.
    market_news: list[dict] = []
    for m in (raw.get("market_news") or []):
        if not isinstance(m, dict):
            continue
        headline_m = _clean_str(m.get("headline"), 200)
        analysis = _clean_str(m.get("analysis"), 500)
        if not headline_m or not analysis:
            continue
        if _contains_advice(analysis):
            continue
        market_news.append({"headline": headline_m, "analysis": analysis})
        if len(market_news) >= 3:
            break

    # Stock notes — drop malformed/empty + any that trip the advice filter.
    stock_notes: list[dict] = []
    for n in (raw.get("stock_notes") or []):
        if not isinstance(n, dict):
            continue
        sym = _clean_str(n.get("symbol"), 12).upper()
        body = _clean_str(n.get("body"), 600)
        if not body:
            continue
        if _contains_advice(body):
            log.warning("brief_synthesis: dropped stock_note for advice language (%s)", sym)
            continue
        stock_notes.append({"symbol": sym, "body": body, "evidence_refs": _ref(sym)})
        if len(stock_notes) >= 4:
            break

    # Idea pitch (0-1).
    idea_pitch = None
    ip = raw.get("idea_pitch")
    if isinstance(ip, dict):
        sym = _clean_str(ip.get("symbol"), 12).upper()
        body = _clean_str(ip.get("body"), 600)
        if body and not _contains_advice(body):
            idea_pitch = {"symbol": sym, "body": body}

    # Watch items.
    watch_items: list[dict] = []
    for w in (raw.get("watch_items") or []):
        if not isinstance(w, dict):
            continue
        body = _clean_str(w.get("body"), 500)
        if not body or _contains_advice(body):
            continue
        watch_items.append({"symbol": _clean_str(w.get("symbol"), 12).upper() or None, "body": body})
        if len(watch_items) >= 3:
            break

    # The lede sections are core; if they smuggle advice, neutralize by logging
    # (we cannot drop the whole note on one verb) and keep — the prompt ban is
    # the primary control and the structured evidence stays visible below.
    if _contains_advice(market_take) or _contains_advice(portfolio_read):
        log.warning("brief_synthesis: advice language in lede sections (kept, flagged)")

    return {
        "headline": headline or (market_take[:120] if market_take else "Your portfolio brief"),
        "market_take": market_take,
        "market_news": market_news,
        "portfolio_read": portfolio_read,
        "stock_notes": stock_notes,
        "idea_pitch": idea_pitch,
        "watch_items": watch_items,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_version": BRIEF_SYNTHESIS_MODEL,
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist_note(user_id: str, note: dict, evidence_refs: list[dict]) -> None:
    """Upsert the current week's note. Best-effort; never raises."""
    try:
        eng = get_engine()
        asof = narrative_period_start()
        is_pg = eng.dialect.name != "sqlite"
        sections = {k: note.get(k) for k in
                    ("headline", "market_take", "market_news", "portfolio_read",
                     "stock_notes", "idea_pitch", "watch_items")}
        params = {
            "uid": user_id, "asof": asof,
            "sections": json.dumps(sections),
            "refs": json.dumps(evidence_refs),
            "mv": note.get("model_version", BRIEF_SYNTHESIS_MODEL),
        }
        with eng.connect() as conn:
            if is_pg:
                conn.execute(text("""
                    INSERT INTO daily_brief_synthesis
                      (user_id, asof_date, sections, evidence_refs, model_version)
                    VALUES (:uid, :asof, CAST(:sections AS jsonb), CAST(:refs AS jsonb), :mv)
                    ON CONFLICT (user_id, asof_date) DO UPDATE SET
                      sections = EXCLUDED.sections,
                      evidence_refs = EXCLUDED.evidence_refs,
                      model_version = EXCLUDED.model_version,
                      generated_at = now()
                """), params)
            else:
                conn.execute(text("""
                    INSERT INTO daily_brief_synthesis
                      (user_id, asof_date, sections, evidence_refs, model_version)
                    VALUES (:uid, :asof, :sections, :refs, :mv)
                    ON CONFLICT(user_id, asof_date) DO UPDATE SET
                      sections = excluded.sections,
                      evidence_refs = excluded.evidence_refs,
                      model_version = excluded.model_version
                """), params)
            conn.commit()
    except Exception as e:
        log.warning("brief_synthesis: persist failed (non-blocking): %s", e)


def get_persisted_note(user_id: str, asof_date: str | None = None) -> dict | None:
    """Read a persisted note (most recent, or for a weekly period start). For the
    email renderer + audit. Returns the note dict (sections + evidence_refs +
    generated_at) or None."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if asof_date:
                row = conn.execute(text(
                    "SELECT sections, evidence_refs, asof_date, generated_at FROM daily_brief_synthesis "
                    "WHERE user_id = :uid AND asof_date = :asof LIMIT 1"
                ), {"uid": user_id, "asof": asof_date}).fetchone()
            else:
                row = conn.execute(text(
                    "SELECT sections, evidence_refs, asof_date, generated_at FROM daily_brief_synthesis "
                    "WHERE user_id = :uid ORDER BY asof_date DESC LIMIT 1"
                ), {"uid": user_id}).fetchone()
        if not row:
            return None
        sections = _json_loads_safe(row[0]) or {}
        if not isinstance(sections, dict):
            return None
        sections["generated_at"] = str(row[3]) if row[3] is not None else None
        return _with_period_metadata(sections, str(row[2]))
    except Exception as e:
        log.debug("get_persisted_note failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def generate_analyst_note(user_id: str) -> dict:
    """Author this week's portfolio perspective for a user. Returns
    ``{"ok": True, "narrative": {...}}`` or ``{"ok": False, "reason": ...}``.
    Never raises — callers fall back to the deterministic brief on ok=False.
    """
    if not BRIEF_SYNTHESIS_ENABLED:
        return {"ok": False, "reason": "feature_disabled"}
    if not user_id:
        return {"ok": False, "reason": "no_user"}

    cached = _cache_get(user_id)
    if cached:
        return {"ok": True, "narrative": cached, "cached": True}

    # The in-process cache can disappear on deploy or expire mid-week. The
    # persisted period row is the cadence authority: never spend another model
    # call or silently change the user's narrative inside the same week.
    persisted = get_persisted_note(user_id, asof_date=narrative_period_start())
    if persisted:
        _cache_set(user_id, persisted)
        return {"ok": True, "narrative": persisted, "cached": True, "persisted": True}

    try:
        assembled = _assemble_note_context(user_id)
        if assembled is None:
            return {"ok": False, "reason": "no_positions"}
        context, meta = assembled

        try:
            from ..integrations.openai_llm import complete_json
            raw = complete_json(
                "brief_synthesis",
                system=ANALYST_VOICE_PROMPT,
                user=context,
                schema_hint=NOTE_SCHEMA,
                model=BRIEF_SYNTHESIS_MODEL,
            )
        except Exception as e:
            log.warning("brief_synthesis: LLM call failed: %s", e)
            return {"ok": False, "reason": f"llm_error:{e}"}

        note = _normalize_note(raw, meta)
        if note is None:
            return {"ok": False, "reason": "invalid_response_schema"}

        _with_period_metadata(note)

        evidence_refs = [r for n in note["stock_notes"] for r in n.get("evidence_refs", [])]
        _persist_note(user_id, note, evidence_refs)
        _cache_set(user_id, note)
        log.info(
            "brief_synthesis: note for %s — %d stock notes, %d watch items, idea=%s",
            user_id, len(note["stock_notes"]), len(note["watch_items"]),
            bool(note.get("idea_pitch")),
        )
        return {"ok": True, "narrative": note}
    except Exception as e:
        log.exception("brief_synthesis: generate_analyst_note failed: %s", e)
        return {"ok": False, "reason": str(e)}


def ensure_note_async(user_id: str) -> None:
    """Author this week's note in a background daemon thread (fire-and-forget).

    Authoring is ~30s (assembly + Sonnet), far too slow for the request path,
    so callers attach the PERSISTED note (fast) and call this to warm the next
    fetch. Guarded so one user never spawns duplicate authors; the persisted
    row is the cross-process handoff.
    """
    if not BRIEF_SYNTHESIS_ENABLED or not user_id:
        return
    with _inflight_lock:
        if user_id in _inflight:
            return
        _inflight.add(user_id)

    def _run():
        try:
            generate_analyst_note(user_id)
        except Exception as e:
            log.warning("brief_synthesis: async author failed for %s: %s", user_id, e)
        finally:
            with _inflight_lock:
                _inflight.discard(user_id)

    try:
        threading.Thread(target=_run, daemon=True, name=f"brief-note-{user_id[:8]}").start()
    except Exception as e:
        log.warning("brief_synthesis: could not start async author: %s", e)
        with _inflight_lock:
            _inflight.discard(user_id)


# ---------------------------------------------------------------------------
# Market-only note — for no-holdings users. Same voice; the broad-market read
# with no portfolio. Market-wide cached (shared across users); cache-only, no
# persistence (it's identical for everyone with no holdings).
# ---------------------------------------------------------------------------

def _market_note_get(region: str) -> dict | None:
    key = (region, narrative_period_start())
    entry = _market_note_cache.get(key)
    if entry is None:
        return None
    note, ts = entry
    if time.time() - ts > BRIEF_SYNTHESIS_CACHE_TTL:
        _market_note_cache.pop(key, None)
        return None
    return note


def _assemble_market_only_context(region: str = "us") -> str:
    """Market-only LLM context: macro/geo backdrop + the structured market
    snapshot + the top market-news pool. NO portfolio — mirrors the MARKET
    BACKDROP + market-news blocks of _assemble_note_context."""
    parts: list[str] = ["## BROAD MARKET (the reader has no portfolio yet)"]

    macro = geo = snap = None
    try:
        from .macro_regime import get_latest_regime
        macro = get_latest_regime()
    except Exception:
        pass
    try:
        from .geopolitics_engine import get_latest_geopolitics
        geo = get_latest_geopolitics()
    except Exception:
        pass
    try:
        from .market_snapshot import build_market_snapshot
        snap = build_market_snapshot(region=region)
        if not snap.get("available"):
            snap = None
    except Exception:
        snap = None

    if macro:
        sig = ", ".join(str(s) for s in (macro.get("active_signals") or [])[:4])
        parts.append(
            f"Regime: {macro.get('regime', 'n/a')} · recession-prob "
            f"{macro.get('recession_prob')} · rate trend {macro.get('rate_trend', 'n/a')}"
            + (f" · signals: {sig}" if sig else "")
        )
    if snap:
        idx = snap.get("index") or {}
        if idx:
            parts.append("Index today: " + ", ".join(f"{s} {v['change_pct']:+.1f}%" for s, v in idx.items()))
        b = snap.get("breadth") or {}
        if b.get("read"):
            parts.append("Breadth: " + str(b["read"]))
        rot = snap.get("rotation")
        if rot and (rot.get("leading") or rot.get("lagging")):
            parts.append(
                f"Sector rotation — leading: {', '.join(rot.get('leading') or [])}; "
                f"lagging: {', '.join(rot.get('lagging') or [])}"
            )
        v = snap.get("vix")
        if v and v.get("band"):
            parts.append(f"VIX {v.get('value')} ({v.get('band')})")
        nm = snap.get("notable_moves") or []
        if nm:
            parts.append("Notable moves: " + ", ".join(
                f"{m.get('symbol')} {m.get('change_pct', 0):+.1f}%" for m in nm[:6]
            ))
    if geo and geo.get("stress_score") is not None:
        themes = ", ".join(
            t.get("theme", "") for t in (geo.get("active_themes") or [])[:3] if isinstance(t, dict)
        )
        parts.append(
            f"Geopolitical stress: {geo.get('stress_score')}/100"
            + (f" · themes: {themes}" if themes else "")
        )

    try:
        from .news_summarizer import render_market_news_block
        mnb = render_market_news_block(lookback_days=2, limit=18)
        if mnb:
            parts.append("\n" + mnb)
    except Exception:
        pass

    parts.append(
        "\n## YOUR TASK\nWrite this week's MARKET perspective as the structured JSON note — "
        "a durable broad-market read for the week. Market-only; "
        "no portfolio. Cite only the facts above. Research, not advice."
    )
    return "\n".join(parts)


def generate_market_only_note(region: str = "us") -> dict:
    """Author the no-holdings MARKET note (market_take + market_news + watch).
    Market-wide cached; never raises. Returns {ok, narrative} or {ok: False}."""
    if not BRIEF_SYNTHESIS_ENABLED:
        return {"ok": False, "reason": "feature_disabled"}
    cached = _market_note_get(region)
    if cached:
        return {"ok": True, "narrative": cached, "cached": True}
    try:
        context = _assemble_market_only_context(region)
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "brief_synthesis",
            system=ANALYST_VOICE_PROMPT + "\n\n" + MARKET_ONLY_PREAMBLE,
            user=context,
            schema_hint=NOTE_SCHEMA,
            model=BRIEF_SYNTHESIS_MODEL,
        )
        note = _normalize_note(raw, {})
        if note is None:
            return {"ok": False, "reason": "invalid_response_schema"}
        _with_period_metadata(note)
        _market_note_cache[(region, narrative_period_start())] = (note, time.time())
        log.info("brief_synthesis: market-only note authored (region=%s)", region)
        return {"ok": True, "narrative": note}
    except Exception as e:
        log.warning("brief_synthesis: market-only note failed: %s", e)
        return {"ok": False, "reason": str(e)}


def get_cached_market_note(region: str = "us") -> dict | None:
    """Non-blocking read of the cached market-only note (None if cold)."""
    return _market_note_get(region)


def ensure_market_note_async(region: str = "us") -> None:
    """Warm the shared market-only note in the background (fire-and-forget),
    so the request path never blocks on the Sonnet call."""
    if not BRIEF_SYNTHESIS_ENABLED:
        return
    key = f"__market__:{region}"
    with _inflight_lock:
        if key in _inflight:
            return
        _inflight.add(key)

    def _run():
        try:
            generate_market_only_note(region)
        except Exception as e:
            log.warning("brief_synthesis: async market note failed: %s", e)
        finally:
            with _inflight_lock:
                _inflight.discard(key)

    try:
        threading.Thread(target=_run, daemon=True, name="brief-market-note").start()
    except Exception as e:
        log.warning("brief_synthesis: could not start market note author: %s", e)
        with _inflight_lock:
            _inflight.discard(key)


# ---------------------------------------------------------------------------
# Weekly review — a true week-in-review for the Monday email. Reuses the daily
# voice prompt + schema + renderer verbatim (per founder: keep the voice as-is);
# only the CONTEXT window (trailing 7 days + week ahead) and a framing preamble
# differ. No persistence in v1 (email-only, consumed once at send).
# ---------------------------------------------------------------------------

def _week_cache_get(user_id: str) -> dict | None:
    iso = date.today().isocalendar()
    key = (user_id, f"{iso[0]}-W{iso[1]:02d}")
    entry = _week_note_cache.get(key)
    if entry is None:
        return None
    note, ts = entry
    if time.time() - ts > BRIEF_SYNTHESIS_CACHE_TTL:
        _week_note_cache.pop(key, None)
        return None
    return note


def _week_cache_set(user_id: str, note: dict) -> None:
    iso = date.today().isocalendar()
    _week_note_cache[(user_id, f"{iso[0]}-W{iso[1]:02d}")] = (note, time.time())


def _week_movers(conn, held: list[str], cutoff_str: str) -> list[dict]:
    """Per-holding % change over the trailing window (latest close vs the close
    on/just-before the cutoff). Sorted by absolute move. Best-effort; skips
    symbols without two price points."""
    out: list[dict] = []
    for sym in held:
        try:
            latest = conn.execute(text(
                "SELECT close FROM market_price_daily WHERE symbol = :s "
                "AND close IS NOT NULL ORDER BY ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
            prior = conn.execute(text(
                "SELECT close FROM market_price_daily WHERE symbol = :s "
                "AND close IS NOT NULL AND ts <= :cut ORDER BY ts DESC LIMIT 1"
            ), {"s": sym, "cut": cutoff_str}).fetchone()
            if not latest or not prior or not latest[0] or not prior[0]:
                continue
            lc, pc = float(latest[0]), float(prior[0])
            if pc <= 0:
                continue
            out.append({"symbol": sym, "change_pct": round((lc - pc) / pc * 100.0, 1)})
        except Exception:
            continue
    out.sort(key=lambda m: abs(m["change_pct"]), reverse=True)
    return out


def _week_verdict_changes(conn, held: list[str], cutoff_str: str) -> list[dict]:
    """Per-holding verdict/conviction move over the window: the latest Lead
    Analyst row vs the most recent row on/before the cutoff. Reports symbols
    whose view changed or conviction moved materially (|Δ| >= 5)."""
    out: list[dict] = []
    for sym in held:
        try:
            now_row = conn.execute(text(
                "SELECT view, conviction FROM analyst_research "
                f"WHERE symbol = :s AND {read_pref.mv_filter()} "
                f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
            then_row = conn.execute(text(
                "SELECT view, conviction FROM analyst_research "
                f"WHERE symbol = :s AND {read_pref.mv_filter()} "
                f"AND run_ts <= :cut ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
            ), {"s": sym, "cut": cutoff_str}).fetchone()
            if not now_row or not then_row:
                continue
            v_now, c_now = now_row[0], now_row[1]
            v_then, c_then = then_row[0], then_row[1]
            view_changed = v_now and v_then and str(v_now) != str(v_then)
            conv_delta = None
            if c_now is not None and c_then is not None:
                conv_delta = round(float(c_now) - float(c_then), 0)
            if view_changed or (conv_delta is not None and abs(conv_delta) >= 5):
                out.append({
                    "symbol": sym,
                    "view_now": str(v_now) if v_now else None,
                    "view_prior": str(v_then) if v_then else None,
                    "conviction_now": c_now,
                    "conviction_delta": conv_delta,
                })
        except Exception:
            continue
    return out


def _week_reported(conn, held: list[str], cutoff_str: str) -> list[dict]:
    """Holdings that reported earnings within the window (with beat/miss)."""
    out: list[dict] = []
    for sym in held:
        try:
            # Filter on reported_at (the announcement date), NOT period_end —
            # period_end is the fiscal-quarter-end and would systematically miss
            # a quarter reported weeks after it closed.
            row = conn.execute(text(
                "SELECT actual_eps, estimated_eps, surprise_pct, surprise_dir, period_end "
                "FROM earnings_actuals WHERE symbol = :s AND reported_at >= :cut "
                "ORDER BY reported_at DESC LIMIT 1"
            ), {"s": sym, "cut": cutoff_str}).fetchone()
            if not row:
                continue
            out.append({
                "symbol": sym,
                "actual_eps": row[0], "estimated_eps": row[1],
                "surprise_pct": row[2], "surprise_dir": row[3],
            })
        except Exception:
            continue
    return out


def _assemble_week_context(user_id: str) -> tuple[str, dict] | None:
    """Week-windowed context for the weekly review. Mirrors
    _assemble_note_context's reuse pattern but over a trailing 7 days + the week
    ahead. Returns (context_string, meta) or None if no positions."""
    from .morning_brief import _build_portfolio_recap, _build_calendar
    from .thesis_health import compute_thesis_health

    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=WEEKLY_REVIEW_LOOKBACK_DAYS)).strftime("%Y-%m-%d")

    eng = get_engine()
    with eng.connect() as conn:
        recap = _build_portfolio_recap(conn, user_id)
        if not recap or recap.get("position_count", 0) == 0:
            return None
        held = _held_symbols(conn, user_id)
        movers = _week_movers(conn, held, cutoff)
        verdict_changes = _week_verdict_changes(conn, held, cutoff)
        reported = _week_reported(conn, held, cutoff)
        calendar = _build_calendar(conn, held)

    thesis = compute_thesis_health(user_id, held) or []

    macro = geo = snap = None
    try:
        from .macro_regime import get_latest_regime
        macro = get_latest_regime()
    except Exception:
        pass
    try:
        from .geopolitics_engine import get_latest_geopolitics
        geo = get_latest_geopolitics()
    except Exception:
        pass
    try:
        from .market_snapshot import build_market_snapshot
        snap = build_market_snapshot()
        if not snap.get("available"):
            snap = None
    except Exception:
        snap = None

    market_news_block = None
    try:
        from .news_summarizer import render_market_news_block
        market_news_block = render_market_news_block(lookback_days=WEEKLY_REVIEW_LOOKBACK_DAYS, limit=18)
    except Exception:
        market_news_block = None

    # Focus = symbols with the most week-change (verdict changes + big movers).
    focus: list[str] = []
    for vc in verdict_changes:
        if vc["symbol"] not in focus:
            focus.append(vc["symbol"])
    for m in movers:
        if m["symbol"] not in focus and len(focus) < BRIEF_SYNTHESIS_TOP_HOLDINGS:
            focus.append(m["symbol"])
    focus = focus[:BRIEF_SYNTHESIS_TOP_HOLDINGS]

    digests: list[str] = []
    try:
        from .advisor import build_symbol_context_block
        for sym in focus:
            try:
                block = build_symbol_context_block(sym, is_pro=True)
                if block:
                    digests.append(block.strip())
            except Exception:
                continue
    except Exception:
        pass

    opps: list[dict] = []
    try:
        from .opportunities import get_unified_opportunities
        res = get_unified_opportunities(user_id, limit=8)
        opps = [o for o in (res.get("opportunities") or []) if not o.get("held")][:6]
    except Exception:
        pass

    # ---- Render the context string ----
    parts: list[str] = ["## PORTFOLIO (this week)"]
    parts.append(
        f"Value ${recap.get('total_value', 0):,.0f} · {recap.get('position_count', 0)} positions · "
        f"holdings: {', '.join(held) if held else 'none'}"
    )
    if movers:
        parts.append("\n## THIS WEEK'S MOVERS (~7d % change)")
        parts.append(", ".join(f"{m['symbol']} {m['change_pct']:+.1f}%" for m in movers[:8]))
    if verdict_changes:
        parts.append("\n## DAWO VERDICT / CONVICTION CHANGES THIS WEEK")
        for vc in verdict_changes:
            bits = [vc["symbol"]]
            if vc.get("view_prior") and vc.get("view_now") and vc["view_prior"] != vc["view_now"]:
                bits.append(f"{vc['view_prior']} → {vc['view_now']}")
            elif vc.get("view_now"):
                bits.append(str(vc["view_now"]))
            if vc.get("conviction_delta") is not None:
                bits.append(f"conviction {vc['conviction_delta']:+.0f} (now {vc.get('conviction_now')})")
            parts.append("- " + " · ".join(str(b) for b in bits))
    if thesis:
        parts.append("\n## THESIS HEALTH (current)")
        for t in thesis[:8]:
            sym = t.get("symbol")
            status = t.get("status") or t.get("band")
            reason = t.get("reason") or t.get("summary") or ""
            parts.append(f"- {sym}: {status} — {str(reason)[:160]}")
    if reported:
        parts.append("\n## REPORTED THIS WEEK")
        for r in reported:
            d = r.get("surprise_dir") or ""
            sp = r.get("surprise_pct")
            sp_s = f" ({sp:+.1f}% vs est)" if isinstance(sp, (int, float)) else ""
            parts.append(f"- {r['symbol']}: {d}{sp_s}")
    if calendar:
        parts.append("\n## ON DECK NEXT WEEK (earnings / catalysts)")
        for e in calendar[:8]:
            parts.append(f"- {e.get('symbol')} {e.get('date') or e.get('report_date') or ''}".rstrip())
    if macro or geo or snap:
        parts.append("\n## MARKET BACKDROP (the week)")
        if snap and snap.get("headline"):
            parts.append(str(snap["headline"]))
        if macro:
            sig = ", ".join(str(s) for s in (macro.get("active_signals") or [])[:4])
            if macro.get("regime"):
                parts.append(f"Regime: {macro.get('regime')}" + (f" — {sig}" if sig else ""))
        if geo and geo.get("summary"):
            parts.append(str(geo["summary"])[:300])
    if market_news_block:
        parts.append("\n## TOP MARKET NEWS (this week)")
        parts.append(market_news_block.strip()[:3000])
    if digests:
        parts.append("\n## RESEARCH DIGESTS — your most-changed holdings")
        parts.extend(d[:1800] for d in digests)
    if opps:
        parts.append("\n## CANDIDATE IDEAS (NOT held — for the idea pitch only)")
        for o in opps:
            bits = [str(o.get("symbol"))]
            if o.get("view"):
                bits.append(str(o["view"]))
            if o.get("upside_pct") is not None:
                bits.append(f"upside {o['upside_pct']}%")
            extra = o.get("why_now") or o.get("variant_perception") or o.get("thesis") or ""
            parts.append(f"- {' · '.join(bits)}: {str(extra)[:200]}")

    parts.append(
        "\n## YOUR TASK\nWrite this investor's WEEKLY review as the structured JSON note "
        "(see the WEEKLY framing above). Lead with the week's defining thread, synthesize "
        "what changed across holdings, and point to the week ahead. Cite only the facts above. "
        "Research, not advice."
    )

    context = "\n".join(parts)
    meta = {
        "held": held,
        "insight_by_symbol": {},  # weekly notes don't carry today's-insight refs
        "focus": focus,
        "calendar": calendar,
        "n_changes": len(verdict_changes),
        "n_movers": len(movers),
    }
    return context, meta


def generate_weekly_review(user_id: str) -> dict:
    """Author a true week-in-review for the weekly email. Same voice + schema +
    renderer as the daily note (per founder), week-windowed context. NOT
    persisted (email-only). Returns ``{"ok": True, "narrative": {...}}`` or
    ``{"ok": False, "reason": ...}``. Never raises — the caller falls back to
    the latest daily note."""
    if not (BRIEF_SYNTHESIS_ENABLED and WEEKLY_REVIEW_ENABLED):
        return {"ok": False, "reason": "feature_disabled"}
    if not user_id:
        return {"ok": False, "reason": "no_user"}

    cached = _week_cache_get(user_id)
    if cached:
        return {"ok": True, "narrative": cached, "cached": True}

    try:
        assembled = _assemble_week_context(user_id)
        if assembled is None:
            return {"ok": False, "reason": "no_positions"}
        context, meta = assembled
        try:
            from ..integrations.openai_llm import complete_json
            raw = complete_json(
                "brief_synthesis",
                system=ANALYST_VOICE_PROMPT + "\n\n" + WEEKLY_REVIEW_PREAMBLE,
                user=context,
                schema_hint=NOTE_SCHEMA,
                model=BRIEF_SYNTHESIS_MODEL,
            )
        except Exception as e:
            log.warning("brief_synthesis: weekly LLM call failed: %s", e)
            return {"ok": False, "reason": f"llm_error:{e}"}

        note = _normalize_note(raw, meta)
        if note is None:
            return {"ok": False, "reason": "invalid_response_schema"}
        note["is_weekly"] = True
        _week_cache_set(user_id, note)
        log.info("brief_synthesis: weekly review for %s — %d stock notes, %d watch items",
                 user_id, len(note.get("stock_notes", [])), len(note.get("watch_items", [])))
        return {"ok": True, "narrative": note}
    except Exception as e:
        log.exception("brief_synthesis: generate_weekly_review failed: %s", e)
        return {"ok": False, "reason": str(e)}
