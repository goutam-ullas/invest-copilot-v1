"""
Proactive advisor insights engine (Sprint 2 — B13).

Generates 2-3 daily push insights per user, triggered by:
- Earnings in ≤3 days for held positions
- Thesis version update for a held position
- Forensic flag raised on a held position
- Conviction change > 10 points since last run

Insights are stored in user_advisor_insights and served via GET /advisor/insights.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ADVISOR_PROACTIVE_INSIGHTS_ENABLED = os.getenv("ADVISOR_PROACTIVE_INSIGHTS_ENABLED", "1").lower() in (
    "1",
    "true",
    "yes",
)
INSIGHTS_CACHE_TTL = int(os.getenv("INSIGHTS_CACHE_TTL", "300"))  # 5 minutes
INSIGHTS_BACKGROUND_BUILD = os.getenv("INSIGHTS_BACKGROUND_BUILD", "1").lower() in ("1", "true", "yes")

# Process-level TTL cache: user_id → (timestamp, insights_list)
_INSIGHTS_CACHE: dict[str, tuple[float, list[dict]]] = {}
_BUILDING: set[str] = set()  # users currently being built in background


def generate_proactive_insights(user_id: str) -> dict:
    """
    Generate up to 3 proactive insights for a user and persist them.

    Returns {"ok": bool, "count": int}.  Never raises.
    """
    if not ADVISOR_PROACTIVE_INSIGHTS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        eng = get_engine()
        insights = _build_insights(eng, user_id)
        if insights:
            _persist_insights(eng, user_id, insights)
        return {"ok": True, "count": len(insights)}
    except Exception as exc:
        log.exception("generate_proactive_insights failed for %s: %s", user_id, exc)
        return {"ok": False, "error": str(exc)}


def _trigger_background_build(user_id: str) -> None:
    """Trigger a background thread to build and persist insights."""
    if not INSIGHTS_BACKGROUND_BUILD:
        return
    if user_id in _BUILDING:
        return
    _BUILDING.add(user_id)

    def _build():
        try:
            result = generate_proactive_insights(user_id)
            if result.get("ok") and result.get("count", 0) > 0:
                # Refresh cache with freshly built insights
                eng = get_engine()
                fresh = _fetch_from_db(eng, user_id)
                if fresh:
                    _INSIGHTS_CACHE[user_id] = (time.monotonic(), fresh)
        except Exception as exc:
            log.warning("background insight build failed for %s: %s", user_id, exc)
        finally:
            _BUILDING.discard(user_id)

    threading.Thread(target=_build, daemon=True).start()


def _fetch_from_db(eng, user_id: str) -> list[dict]:
    """Fetch today's persisted insights from DB. Returns list or empty."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    is_sqlite = eng.dialect.name == "sqlite"
    dismissed_expr = "dismissed = 0" if is_sqlite else "dismissed = false"
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT id, type, symbol, headline, detail, action, urgency,
                       data_json, created_at
                FROM user_advisor_insights
                WHERE user_id = :user_id
                  AND insight_date = :today
                  AND {dismissed_expr}
                ORDER BY id ASC
                LIMIT 5
                """
            ),
            {"user_id": user_id, "today": today},
        ).all()
    out = []
    for r in rows:
        d = dict(r._mapping)
        if d.get("data_json"):
            try:
                d["data_json"] = json.loads(d["data_json"])
            except Exception:
                pass
        # Surface action_type from data_json for frontend routing
        if isinstance(d.get("data_json"), dict) and "action_type" in d["data_json"]:
            d["action_type"] = d["data_json"]["action_type"]
        out.append(d)
    return out


def fetch_todays_insights(user_id: str) -> list[dict]:
    """
    Return today's non-dismissed insights for a user.  Never raises.
    Uses process-level TTL cache + background build to avoid slow live generation.
    """
    try:
        # Check process cache first
        cached = _INSIGHTS_CACHE.get(user_id)
        if cached:
            ts, insights = cached
            if time.monotonic() - ts < INSIGHTS_CACHE_TTL and insights:
                return insights

        eng = get_engine()
        out = _fetch_from_db(eng, user_id)

        # If no persisted insights, trigger background build and return empty
        # (next request will get cached results once build completes)
        if not out:
            _trigger_background_build(user_id)
            # Return cached stale data if available, otherwise empty
            if cached and cached[1]:
                return cached[1]
            return []

        # Supplement persisted insights with live news if missing
        has_news = any(o.get("type") == "news_sentiment" for o in out)
        if not has_news and len(out) < 5:
            try:
                news = _news_headline_insights(eng, user_id)
                out.extend(news[:5 - len(out)])
            except Exception:
                pass

        # Update cache
        _INSIGHTS_CACHE[user_id] = (time.monotonic(), out)
        return out
    except Exception as exc:
        log.warning("fetch_todays_insights failed for %s: %s", user_id, exc)
        return []


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _build_insights(eng, user_id: str) -> list[dict]:
    """Build up to 5 insights from live data. Portfolio pulse comes first."""
    insights: list[dict] = []

    # Portfolio-level pulse (highest priority — appears first)
    try:
        insights.extend(_portfolio_pulse_insights(user_id))
    except Exception as exc:
        log.warning("portfolio pulse insight build failed: %s", exc)

    # Goal progress (right after pulse)
    try:
        insights.extend(_goal_progress_insights(user_id))
    except Exception as exc:
        log.warning("goal progress insight build failed: %s", exc)

    try:
        insights.extend(_earnings_insights(eng, user_id))
    except Exception as exc:
        log.warning("earnings insight build failed: %s", exc)

    try:
        insights.extend(_thesis_update_insights(eng, user_id))
    except Exception as exc:
        log.warning("thesis insight build failed: %s", exc)

    try:
        insights.extend(_forensic_flag_insights(eng, user_id))
    except Exception as exc:
        log.warning("forensic insight build failed: %s", exc)

    try:
        insights.extend(_conviction_change_insights(eng, user_id))
    except Exception as exc:
        log.warning("conviction insight build failed: %s", exc)

    # News sentiment (Layer 2-3 — max 2 items)
    try:
        insights.extend(_news_headline_insights(eng, user_id))
    except Exception as exc:
        log.warning("news headline insight build failed: %s", exc)

    # Market context (Layer 3 — max 2 items)
    try:
        insights.extend(_market_context_insights(user_id))
    except Exception as exc:
        log.warning("market context insight build failed: %s", exc)

    # Pending action reminders
    try:
        insights.extend(_pending_action_reminders(eng, user_id))
    except Exception as exc:
        log.warning("pending action reminder build failed: %s", exc)

    # Deduplicate by symbol+type, keep highest urgency first
    seen: set[tuple[str, str]] = set()
    deduped: list[dict] = []
    for ins in insights:
        key = (str(ins.get("symbol") or ""), ins.get("type", ""))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(ins)

    return deduped[:5]


def _portfolio_pulse_insights(user_id: str) -> list[dict]:
    """
    Generate portfolio-level pulse insights.
    Most days: 'Nothing needs attention.' High-urgency items surface when present.
    """
    try:
        from .portfolio_review import generate_portfolio_review
        result = generate_portfolio_review(user_id)
        if not result.get("ok") or not result.get("review"):
            return []

        review = result["review"]
        attention_items = review.get("attention_items", [])
        act_now_items = [i for i in attention_items if i.get("urgency") == "act_now"]

        if act_now_items:
            # Urgent items exist
            top_item = act_now_items[0]
            count = len(act_now_items)
            headline = (
                f"Your portfolio has {count} item{'s' if count > 1 else ''} needing attention"
            )
            detail = top_item.get("title", "Review your portfolio for details.")
            if count > 1:
                detail += f" (and {count - 1} more)"
            return [{
                "type": "portfolio_pulse",
                "symbol": None,
                "headline": headline,
                "detail": detail,
                "action": "What needs attention in my portfolio?",
                "action_type": "navigate_chat",
                "urgency": "high",
                "data_json": {"action_type": "navigate_chat"},
            }]
        elif attention_items:
            # Items exist but none are urgent — no CTA needed
            count = len(attention_items)
            return [{
                "type": "portfolio_pulse",
                "symbol": None,
                "headline": f"Portfolio has {count} item{'s' if count > 1 else ''} to monitor — no action needed now",
                "detail": "Everything is within normal range. We'll alert you if anything changes.",
                "action": None,
                "action_type": None,
                "urgency": "normal",
            }]
        else:
            # All clear
            return [{
                "type": "portfolio_all_clear",
                "symbol": None,
                "headline": "Your portfolio looks stable. Nothing needs attention today.",
                "detail": "No concentration issues, no forensic flags, no significant drift.",
                "action": None,
                "action_type": None,
                "urgency": "normal",
            }]

    except Exception as exc:
        log.warning("portfolio pulse insights failed: %s", exc)
        return []


def _goal_progress_insights(user_id: str) -> list[dict]:
    """
    Generate insights about investment goal progress.
    Behind goals surface as high urgency; on-track goals get a summary.
    """
    try:
        from .investment_goals import compute_goal_progress
        progress = compute_goal_progress(user_id)
        if not progress:
            return []

        behind = [g for g in progress if not g.get("on_track") and g.get("shortfall_pct", 0) > 0 and g.get("target_amount", 0) > 0]
        on_track = [g for g in progress if g.get("on_track")]

        insights: list[dict] = []

        if behind:
            top = behind[0]
            shortfall = top.get("shortfall_pct", 0)
            monthly_needed = top.get("monthly_needed", 0)
            count = len(behind)
            headline = (
                f"{top['name']}: behind target by {shortfall:.0f}%"
                if count == 1
                else f"{count} goals are behind target"
            )
            detail = (
                f"You'd need ~${monthly_needed:,.0f}/mo to reach your "
                f"${top['target_amount']:,.0f} target on time."
            )
            if count > 1:
                detail += f" ({count - 1} other goal{'s' if count > 2 else ''} also behind)"
            insights.append({
                "type": "goal_behind",
                "symbol": None,
                "headline": headline,
                "detail": detail,
                "action": None,
                "action_type": None,
                "urgency": "high",
            })
        elif on_track:
            top = on_track[0]
            pct = top.get("pct_progress", 0)
            insights.append({
                "type": "goal_on_track",
                "symbol": None,
                "headline": f"{top['name']}: {pct:.0f}% of target — on track",
                "detail": f"At your current pace, you're projected to reach ${top['target_amount']:,.0f}.",
                "action": None,
                "urgency": "normal",
            })

        return insights

    except Exception as exc:
        log.warning("goal progress insights failed: %s", exc)
        return []


def _earnings_insights(eng, user_id: str) -> list[dict]:
    """Upcoming earnings in ≤3 days for held positions."""
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT e.symbol, e.report_date
                FROM earnings_calendar e
                JOIN portfolio_positions p ON p.symbol = e.symbol AND p.user_id = :uid
                WHERE e.report_date::date >= CURRENT_DATE
                  AND e.report_date::date <= CURRENT_DATE + interval '3 days'
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY e.report_date ASC
                LIMIT 3
                """
            ),
            {"uid": user_id},
        ).all()

    insights = []
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        rdate = d.get("report_date", "")
        insights.append(
            {
                "type": "earnings_upcoming",
                "symbol": sym,
                "headline": f"{sym} reports earnings on {rdate}",
                "detail": (
                    f"{sym} earnings are coming up. Watch for guidance updates "
                    "and any revisions to forward estimates — these are the key "
                    "thesis checkpoints."
                ),
                "action": sym,
                "action_type": "open_research",
                "urgency": "high",
                "data_json": {"action_type": "open_research"},
            }
        )
    return insights


def _thesis_update_insights(eng, user_id: str) -> list[dict]:
    """Thesis updated in the last 24 hours for held positions."""
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT t.symbol, t.view, t.conviction, t.created_at
                FROM thesis_versions t
                JOIN portfolio_positions p ON p.symbol = t.symbol AND p.user_id = :uid
                WHERE t.user_id = :uid
                  AND t.created_at >= (now() - interval '1 day')
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY t.created_at DESC
                LIMIT 3
                """
            ),
            {"uid": user_id},
        ).all()

    insights = []
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        view = str(d.get("view") or "NEUTRAL")
        conviction = d.get("conviction") or 0
        insights.append(
            {
                "type": "thesis_updated",
                "symbol": sym,
                "headline": f"{sym} thesis updated — {view} at {conviction}% conviction",
                "detail": (
                    f"The analyst thesis for {sym} was refreshed. "
                    f"Current view: {view} with {conviction}% conviction. "
                    "Open the stock panel to see what changed."
                ),
                "action": sym,
                "action_type": "open_research",
                "urgency": "normal",
                "data_json": {"action_type": "open_research"},
            }
        )
    return insights


def _forensic_flag_insights(eng, user_id: str) -> list[dict]:
    """Forensic flags raised in the last 7 days for held positions."""
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT f.symbol, f.beneish_m, f.piotroski_f, f.interpretation
                FROM forensic_signals f
                JOIN portfolio_positions p ON p.symbol = f.symbol AND p.user_id = :uid
                WHERE f.beneish_flag = true
                  AND f.run_ts >= (now() - interval '7 days')
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY f.run_ts DESC
                LIMIT 3
                """
            ),
            {"uid": user_id},
        ).all()

    insights = []
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        interp = d.get("interpretation") or "Potential earnings quality risk detected."
        insights.append(
            {
                "type": "forensic_flag",
                "symbol": sym,
                "headline": f"Accounting risk flag raised for {sym}",
                "detail": (
                    f"The Beneish M-score for {sym} crossed the manipulation risk threshold. "
                    f"{interp} This doesn't mean fraud — but warrants closer scrutiny of "
                    "accruals and cash flow vs reported earnings."
                ),
                "action": sym,
                "action_type": "open_research",
                "urgency": "high",
                "data_json": {"action_type": "open_research"},
            }
        )
    return insights


def _conviction_change_insights(eng, user_id: str) -> list[dict]:
    """Analyst conviction changed > 10 points since yesterday for held positions."""
    with eng.connect() as conn:
        # Compare today's conviction with the prior run for the same symbol
        rows = conn.execute(
            text(
                """
                SELECT a.symbol, a.conviction, a.analyst_view,
                       LAG(a.conviction) OVER (
                           PARTITION BY a.symbol ORDER BY a.run_ts ASC
                       ) AS prior_conviction
                FROM analyst_rankings a
                JOIN portfolio_positions p ON p.symbol = a.symbol AND p.user_id = :uid
                WHERE a.run_ts >= (now() - interval '2 days')
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY a.run_ts DESC
                """
            ),
            {"uid": user_id},
        ).all()

    insights = []
    seen: set[str] = set()
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        if sym in seen:
            continue
        conv = d.get("conviction")
        prior = d.get("prior_conviction")
        if conv is None or prior is None:
            continue
        delta = int(conv) - int(prior)
        if abs(delta) < 10:
            continue
        seen.add(sym)
        direction = "raised" if delta > 0 else "lowered"
        insights.append(
            {
                "type": "conviction_change",
                "symbol": sym,
                "headline": f"{sym} conviction {direction} to {conv}%",
                "detail": (
                    f"The analyst conviction for {sym} moved {delta:+d} points to {conv}%. "
                    "Open the stock panel to see what drove the change."
                ),
                "action": sym,
                "action_type": "open_research",
                "urgency": "normal" if abs(delta) < 20 else "high",
                "data_json": {"action_type": "open_research"},
            }
        )
        if len(insights) >= 2:
            break
    return insights


def _summarize_news_for_holding(symbol: str, headlines: list[str], sentiment_label: str) -> str:
    """Use Haiku to produce a 1-2 sentence summary of news impact on a holding."""
    if not headlines:
        return f"Recent news coverage for {symbol}."
    try:
        import anthropic
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return headlines[0]
        client = anthropic.Anthropic(api_key=api_key, timeout=5.0)
        prompt = (
            f"The user holds {symbol} in their portfolio. "
            f"Recent news sentiment is {sentiment_label}. Headlines:\n"
            + "\n".join(f"- {h}" for h in headlines[:3])
            + f"\n\nIn 1-2 sentences, explain what this news means for someone holding {symbol}. "
            "Be specific and direct. No hedging."
        )
        response = client.messages.create(
            model="claude-haiku-4-5-20250315",
            max_tokens=120,
            messages=[{"role": "user", "content": prompt}],
        )
        text_out = response.content[0].text.strip() if response.content else ""
        return text_out or headlines[0]
    except Exception as exc:
        log.debug("_summarize_news_for_holding(%s) LLM failed: %s", symbol, exc)
        return headlines[0]


def _news_headline_insights(eng, user_id: str) -> list[dict]:
    """Surface 2-3 significant news items for portfolio holdings via Polygon."""
    from ..data import market_data
    from ..integrations import polygon

    with eng.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT symbol FROM portfolio_positions "
                "WHERE user_id = :uid AND COALESCE(qty, 0) <> 0 "
                "ORDER BY COALESCE(mkt_value, 0) DESC LIMIT 10"
            ),
            {"uid": user_id},
        ).all()
    symbols = [dict(r._mapping)["symbol"] for r in rows]

    insights: list[dict] = []
    for sym in symbols:
        signal = market_data.fetch_news_sentiment_signal(sym)

        # If no sentiment signal, try getting raw headlines from Polygon directly
        if not signal:
            try:
                articles = polygon.get_ticker_news(sym, limit=3, lookback_days=7)
                if articles:
                    headlines = [a.get("title", "") for a in articles if a.get("title")]
                    detail = _summarize_news_for_holding(sym, headlines, "mixed")
                    insights.append({
                        "type": "news_sentiment",
                        "symbol": sym,
                        "headline": f"{sym}: Recent news coverage",
                        "detail": detail,
                        "action": sym,
                        "action_type": "open_research",
                        "urgency": "normal",
                        "data_json": {"label": "mixed", "articles": len(articles), "action_type": "open_research"},
                    })
                    if len(insights) >= 2:
                        break
            except Exception:
                pass
            continue

        if signal.get("label") == "neutral":
            continue
        if signal.get("articles_with_sentiment", 0) < 1:
            continue

        articles = polygon.get_ticker_news(sym, limit=3, lookback_days=7)
        headlines = [a.get("title", "") for a in articles if a.get("title")] if articles else []

        label = signal["label"]
        count = signal["total_articles"]
        urgency = "high" if label == "negative_news" else "normal"
        detail = _summarize_news_for_holding(sym, headlines, label) if headlines else (
            f"Recent news coverage is {'negative' if label == 'negative_news' else 'positive'} for {sym}"
        )

        insights.append({
            "type": "news_sentiment",
            "symbol": sym,
            "headline": f"{sym}: {'Negative' if label == 'negative_news' else 'Positive'} news trend ({count} articles)",
            "detail": detail,
            "action": sym,
            "action_type": "open_research",
            "urgency": urgency,
            "data_json": {"label": label, "articles": count, "confidence": signal.get("confidence"), "action_type": "open_research"},
        })
        if len(insights) >= 2:
            break
    return insights


def _market_context_insights(user_id: str) -> list[dict]:
    """Generate market context insights from the market_context engine."""
    try:
        from .market_context import compute_market_context
        result = compute_market_context(user_id)
        if not result.get("ok"):
            return []
        return result.get("insights", [])
    except Exception as exc:
        log.warning("market context insights failed: %s", exc)
        return []


def _pending_action_reminders(eng, user_id: str) -> list[dict]:
    """Generate reminder insight if user has pending actions older than 3 days."""
    insights: list[dict] = []
    try:
        is_sqlite = eng.dialect.name == "sqlite"
        if is_sqlite:
            age_filter = "created_at <= datetime('now', '-3 days')"
        else:
            age_filter = "created_at <= now() - interval '3 days'"

        with eng.connect() as conn:
            row = conn.execute(
                text(f"""
                    SELECT COUNT(*) AS cnt
                    FROM action_items
                    WHERE user_id = :uid
                      AND status = 'pending'
                      AND {age_filter}
                """),
                {"uid": user_id},
            ).first()
        count = int(row[0]) if row else 0  # type: ignore[index]
        if count > 0:
            insights.append({
                "type": "action_reminder",
                "symbol": None,
                "headline": f"You have {count} pending action{'s' if count > 1 else ''} from your last review",
                "detail": (
                    f"{count} recommended action{'s' if count > 1 else ''} "
                    f"{'have' if count > 1 else 'has'} been waiting for more than 3 days. "
                    "Open your action queue to act on or dismiss them."
                ),
                "action": "Show my pending actions",
                "action_type": "navigate_chat",
                "urgency": "normal" if count <= 2 else "high",
                "data_json": {"action_type": "navigate_chat"},
            })
    except Exception as exc:
        log.warning("_pending_action_reminders failed for %s: %s", user_id, exc)
    return insights


def _persist_insights(eng, user_id: str, insights: list[dict]) -> None:
    """Insert insights into user_advisor_insights, skip duplicates."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    is_sqlite = eng.dialect.name == "sqlite"
    dismissed_default = "0" if is_sqlite else "false"

    with eng.begin() as conn:
        for ins in insights:
            data_json = json.dumps(ins.get("data_json") or {})
            conn.execute(
                text(
                    f"""
                    INSERT INTO user_advisor_insights
                      (user_id, insight_date, type, symbol, headline, detail,
                       action, urgency, dismissed, data_json)
                    VALUES
                      (:user_id, :insight_date, :type, :symbol, :headline, :detail,
                       :action, :urgency, {dismissed_default}, :data_json)
                    """
                ),
                {
                    "user_id": user_id,
                    "insight_date": today,
                    "type": ins.get("type", "general"),
                    "symbol": ins.get("symbol"),
                    "headline": ins.get("headline", ""),
                    "detail": ins.get("detail"),
                    "action": ins.get("action"),
                    "urgency": ins.get("urgency", "normal"),
                    "data_json": data_json,
                },
            )
