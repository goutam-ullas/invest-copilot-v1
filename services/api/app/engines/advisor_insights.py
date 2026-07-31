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
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import read_pref

log = logging.getLogger(__name__)

ADVISOR_PROACTIVE_INSIGHTS_ENABLED = os.getenv("ADVISOR_PROACTIVE_INSIGHTS_ENABLED", "1").lower() in (
    "1",
    "true",
    "yes",
)
INSIGHTS_CACHE_TTL = int(os.getenv("INSIGHTS_CACHE_TTL", "300"))  # 5 minutes
INSIGHTS_BACKGROUND_BUILD = os.getenv("INSIGHTS_BACKGROUND_BUILD", "1").lower() in ("1", "true", "yes")

# Cross-day re-emission cooldown. A persistent *state* condition (e.g. a still-true
# accounting flag, an unchanged view) used to write a fresh row every single run —
# the same NVDA "Accounting risk flag raised" appeared once per day, so the 7-day
# feed/digest showed it 5-7 times. We suppress an identical (type, symbol, headline)
# insight if one was already persisted within this window. Genuine *events* carry
# distinct headlines (different numbers/dates) so they still surface each occurrence.
INSIGHT_REEMIT_COOLDOWN_DAYS = int(os.getenv("INSIGHT_REEMIT_COOLDOWN_DAYS", "7"))
# Ephemeral, regenerated-fresh types (filtered out of the feed) keep the original
# same-day dedup only — a new day's pulse/all-clear must still write.
_EPHEMERAL_INSIGHT_TYPES = {"portfolio_pulse", "portfolio_all_clear", "target_change"}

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
    """Fetch today's persisted insights from DB. Returns list or empty.

    2026-05-18 — `portfolio_pulse` + `portfolio_all_clear` are filtered
    here as a read-side belt-and-suspenders so existing persisted rows
    from before the emitter was disabled don't keep appearing.
    """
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
                  AND type NOT IN ('portfolio_pulse', 'portfolio_all_clear', 'target_change')
                ORDER BY id ASC
                LIMIT 50
                """
            ),
            {"user_id": user_id, "today": today},
        ).all()
    # 2026-05-18 — read-time dedupe on (type, symbol). Catches existing
    # duplicates from before the persistence-time dedupe shipped (old
    # rows stay in the DB but only the earliest copy of each tuple is
    # returned). New rows already converge via `_persist_insights`.
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for r in rows:
        d = dict(r._mapping)
        key = (str(d.get("type") or ""), str(d.get("symbol") or ""))
        if key in seen:
            continue
        seen.add(key)
        if d.get("data_json"):
            try:
                d["data_json"] = json.loads(d["data_json"])
            except Exception:
                pass
        # Surface action_type from data_json for frontend routing
        if isinstance(d.get("data_json"), dict) and "action_type" in d["data_json"]:
            d["action_type"] = d["data_json"]["action_type"]
        out.append(d)
        if len(out) >= 12:
            break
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
        if not has_news and len(out) < 12:
            try:
                news = _news_headline_insights(eng, user_id)
                out.extend(news[:12 - len(out)])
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
    """Build up to 12 insights from live data.

    2026-05-18 (Updates rebuild iteration 2) — `_portfolio_pulse_insights`
    no longer emits. The "Your portfolio needs attention" item is now
    covered by the Analysis screen's Findings section; surfacing it
    here too cluttered the Updates feed with content the user could
    already see one click away.
    """
    insights: list[dict] = []

    # Goal progress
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

    # 2026-05-18 — five new event-driven signal sources (richer asset).
    # Each gated by data presence; they only emit when the underlying
    # tables have qualifying rows.
    try:
        insights.extend(_earnings_actuals_insights(eng, user_id))
    except Exception as exc:
        log.warning("earnings_actuals insight build failed: %s", exc)

    try:
        insights.extend(_rating_change_insights(eng, user_id))
    except Exception as exc:
        log.warning("rating_change insight build failed: %s", exc)

    try:
        insights.extend(_consensus_shifted_insights(eng, user_id))
    except Exception as exc:
        log.warning("consensus_shifted insight build failed: %s", exc)

    try:
        insights.extend(_estimate_revision_insights(eng, user_id))
    except Exception as exc:
        log.warning("estimate_revision insight build failed: %s", exc)

    try:
        insights.extend(_material_event_insights(eng, user_id))
    except Exception as exc:
        log.warning("material_event insight build failed: %s", exc)

    try:
        insights.extend(_big_price_move_insights(eng, user_id))
    except Exception as exc:
        log.warning("big_price_move insight build failed: %s", exc)

    # 2026-05-18 (Commit A) — Lead Analyst output deltas. view_change
    # surfaces when our own model flips POSITIVE↔NEUTRAL↔NEGATIVE on a
    # held name. Gated on data presence.
    #
    # 2026-05-19 — `target_change` emitter retired: target moves alone
    # weren't directional enough to consistently warrant a feed slot
    # (they often correlate with view_change which already fires), and
    # the dollar-target framing felt prescriptive next to the rest of
    # the research-toned feed. The `_target_change_insights` function
    # remains in the file as dead code so the read-side filter (in
    # `_fetch_from_db` + `/insights/feed`) is the single source of
    # truth on what surfaces.
    try:
        insights.extend(_view_change_insights(eng, user_id))
    except Exception as exc:
        log.warning("view_change insight build failed: %s", exc)

    # 2026-05-18 (Commit B) — Tier A symbol-layer additions.
    try:
        insights.extend(_insider_transaction_insights(eng, user_id))
    except Exception as exc:
        log.warning("insider_transaction insight build failed: %s", exc)

    try:
        insights.extend(_filing_dropped_insights(eng, user_id))
    except Exception as exc:
        log.warning("filing_dropped insight build failed: %s", exc)

    try:
        insights.extend(_catalyst_window_insights(eng, user_id))
    except Exception as exc:
        log.warning("catalyst_window insight build failed: %s", exc)

    try:
        insights.extend(_variant_perception_changed_insights(eng, user_id))
    except Exception as exc:
        log.warning("variant_perception_changed insight build failed: %s", exc)

    # 2026-05-18 (Commit C) — Tier B portfolio-layer additions.
    try:
        insights.extend(_portfolio_milestone_insights(eng, user_id))
    except Exception as exc:
        log.warning("portfolio_milestone insight build failed: %s", exc)

    try:
        insights.extend(_goal_milestone_hit_insights(eng, user_id))
    except Exception as exc:
        log.warning("goal_milestone_hit insight build failed: %s", exc)

    try:
        insights.extend(_concentration_drift_insights(eng, user_id))
    except Exception as exc:
        log.warning("concentration_drift insight build failed: %s", exc)

    # 2026-05-18 (Commit D) — Tier C macro + lightweight pack.
    try:
        insights.extend(_macro_regime_change_insights(eng, user_id))
    except Exception as exc:
        log.warning("macro_regime_change insight build failed: %s", exc)

    try:
        insights.extend(_sector_move_insights(eng, user_id))
    except Exception as exc:
        log.warning("sector_move insight build failed: %s", exc)

    try:
        insights.extend(_fifty_two_week_extreme_insights(eng, user_id))
    except Exception as exc:
        log.warning("fifty_two_week_extreme insight build failed: %s", exc)

    try:
        insights.extend(_splits_corp_action_insights(eng, user_id))
    except Exception as exc:
        log.warning("splits_corp_action insight build failed: %s", exc)

    # Apply per-user reaction-driven type weights (downweight types this
    # user has reacted "not_useful" on).
    try:
        weights = _per_user_type_weights(eng, user_id)
        if weights:
            for ins in insights:
                w = weights.get(ins.get("type", ""), 1.0)
                if w < 1.0:
                    ins["_weight_multiplier"] = w
    except Exception:
        pass  # weights are best-effort

    # Deduplicate by (symbol, type), keep highest urgency first within
    # each (symbol, type) bucket — but allow multiple types per symbol.
    seen: set[tuple[str, str]] = set()
    deduped: list[dict] = []
    # Sort by urgency rank first so when we dedupe we keep the highest-
    # urgency emitter per (symbol, type) — also feeds the final cap order.
    _URGENCY_RANK = {"high": 0, "normal": 1, "low": 2}
    _TYPE_PRIORITY = {
        # Tier 1 — urgent / high-signal
        "forensic_flag": 0,
        "big_price_move": 1,
        "earnings_beat_miss": 2,
        "portfolio_milestone": 3,
        "macro_regime_change": 4,
        # Tier 2 — material updates (LA-output deltas first, then sell-side)
        "view_change": 8,
        # consensus_shifted = 3-month sell-side migration (higher-signal
        # than rating_change's 2-day window).
        "consensus_shifted": 9,
        # target_change retired 2026-05-19 — kept out of priority map.
        "rating_change": 10,
        "estimate_revision": 11,
        "material_event": 12,
        "thesis_updated": 13,
        "conviction_change": 14,
        "filing_dropped": 15,
        "catalyst_window": 16,
        "variant_perception_changed": 17,
        "insider_transaction": 18,
        "sector_move": 19,
        # Tier 3 — context / cadence
        "news_sentiment": 20,
        "earnings_upcoming": 21,
        "market_context": 22,
        "goal_behind": 23,
        "goal_on_track": 24,
        "goal_milestone_hit": 25,
        "action_reminder": 26,
        "fifty_two_week_extreme": 27,
        "short_interest_change": 28,
        "splits_corp_action": 29,
        "concentration_drift": 30,
        "portfolio_pulse": 31,
        "portfolio_all_clear": 32,
    }
    def _sort_key(ins: dict) -> tuple[int, int, float]:
        type_pri = _TYPE_PRIORITY.get(ins.get("type", ""), 99)
        urg_rank = _URGENCY_RANK.get(ins.get("urgency", "normal"), 1)
        weight = float(ins.get("_weight_multiplier", 1.0))
        # Lower sort value = higher priority. weight<1.0 demotes.
        return (urg_rank, type_pri, -weight)
    insights.sort(key=_sort_key)
    for ins in insights:
        ins.pop("_weight_multiplier", None)
        key = (str(ins.get("symbol") or ""), ins.get("type", ""))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(ins)

    # Cap raised from 5 → 12 (2026-05-18 — richer asset).
    return deduped[:12]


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
                    f"An accounting-quality check on {sym} (the Beneish M-score) flagged a "
                    f"possible earnings-manipulation risk. {interp} This doesn't mean fraud — "
                    "but it's worth a closer look at how the reported earnings compare to actual cash flow."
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


# News-insight v2 (2026-06-30): drop the misleading binary sentiment label +
# the article-count metadata, sentence-boundary-trim the summary, and skip the
# insight rather than fall back to a raw (often unrelated) headline. Flag-gated
# so the old behavior is a one-secret rollback.
NEWS_INSIGHT_V2_ENABLED = os.getenv("NEWS_INSIGHT_V2_ENABLED", "1").lower() in ("1", "true", "yes")


def _trim_to_sentence(s: str, limit: int = 240) -> str:
    """Trim to the last sentence terminator under `limit` (else the last word),
    so an email summary never ends mid-word with an ellipsis."""
    s = (s or "").strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    for term in (". ", "! ", "? "):
        idx = cut.rfind(term)
        if idx >= limit * 0.5:
            return cut[: idx + 1].strip()
    idx = cut.rfind(" ")
    return (cut[:idx] if idx > 0 else cut).rstrip(" ,;:") + "…"


def _summarize_news_for_holding(symbol: str, headlines: list[str], sentiment_label: str) -> str | None:
    """Use Haiku to produce a 1-2 sentence summary of news impact on a holding.

    Returns None when no real per-holding summary can be produced. Under
    NEWS_INSIGHT_V2_ENABLED the caller skips the insight on None instead of
    emitting a raw headline (which is often about a *different* company)."""
    if not headlines:
        return None if NEWS_INSIGHT_V2_ENABLED else f"Recent news coverage for {symbol}."
    _raw_fallback = None if NEWS_INSIGHT_V2_ENABLED else headlines[0]
    try:
        import anthropic
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return _raw_fallback
        client = anthropic.Anthropic(api_key=api_key, timeout=5.0)
        prompt = (
            f"The user holds {symbol} in their portfolio. "
            f"Recent news sentiment is {sentiment_label}. Headlines:\n"
            + "\n".join(f"- {h}" for h in headlines[:3])
            + f"\n\nIn 1-2 sentences, explain what this news means for someone holding {symbol}. "
            "Be specific and direct. No hedging. End on a complete sentence."
        )
        response = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
        )
        # extract_text scans for the TEXT block: a 5-series model can return a
        # ThinkingBlock first, and content[0].text raises AttributeError on it.
        from ..integrations.anthropic_text import extract_text
        text_out = (extract_text(response) or "").strip()
        if not text_out:
            return _raw_fallback
        return _trim_to_sentence(text_out)
    except Exception as exc:
        log.debug("_summarize_news_for_holding(%s) LLM failed: %s", symbol, exc)
        return _raw_fallback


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
                    # v2: no real per-holding takeaway → skip (don't emit a raw,
                    # possibly-unrelated headline as if it were analysis).
                    if detail is None and NEWS_INSIGHT_V2_ENABLED:
                        continue
                    insights.append({
                        "type": "news_sentiment",
                        "symbol": sym,
                        "headline": ("News worth a look" if NEWS_INSIGHT_V2_ENABLED
                                     else f"{sym}: Recent news coverage"),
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
            None if NEWS_INSIGHT_V2_ENABLED else
            f"Recent news coverage is {'negative' if label == 'negative_news' else 'positive'} for {sym}"
        )
        # v2: skip when there's no real takeaway rather than emit a bare label.
        if detail is None and NEWS_INSIGHT_V2_ENABLED:
            continue

        # v2 headline: lead with the ticker pill + a neutral "worth a look"; the
        # analytical takeaway lives in `detail`. The old binary "Positive/Negative
        # news trend (N articles)" mislabeled contrarian coverage and surfaced
        # article-count metadata instead of substance. Urgency (the red dot) still
        # tracks negative_news internally without making a text claim.
        if NEWS_INSIGHT_V2_ENABLED:
            headline = "News worth a look"
        else:
            headline = f"{sym}: {'Negative' if label == 'negative_news' else 'Positive'} news trend ({count} articles)"

        insights.append({
            "type": "news_sentiment",
            "symbol": sym,
            "headline": headline,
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


# ---------------------------------------------------------------------------
# New signal-source emitters (2026-05-18) — richer asset for Updates rebuild
# ---------------------------------------------------------------------------

def _earnings_actuals_insights(eng, user_id: str) -> list[dict]:
    """Surface recent earnings beats / misses on held positions.

    Looks at the last 7 days of `earnings_actuals` with a known surprise_pct;
    prioritizes |surprise| >= 10%. One insight per symbol, max 3.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    interval_clause = (
        "ea.reported_at >= datetime('now', '-7 days')"
        if is_sqlite
        else "ea.reported_at >= now() - interval '7 days'"
    )
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT ea.symbol, ea.actual_eps, ea.estimated_eps,
                       ea.surprise_pct, ea.surprise_dir, ea.reported_at
                FROM earnings_actuals ea
                JOIN portfolio_positions p ON p.symbol = ea.symbol AND p.user_id = :uid
                WHERE {interval_clause}
                  AND ea.surprise_pct IS NOT NULL
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY ABS(ea.surprise_pct) DESC, ea.reported_at DESC
                LIMIT 3
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        spct = float(d.get("surprise_pct") or 0)
        is_beat = spct > 0
        is_big = abs(spct) >= 10.0
        actual = d.get("actual_eps")
        estimated = d.get("estimated_eps")
        verb = "beat" if is_beat else "missed"
        eps_str = ""
        if actual is not None and estimated is not None:
            try:
                eps_str = f" Actual ${float(actual):.2f} vs consensus ${float(estimated):.2f}."
            except Exception:
                eps_str = ""
        out.append({
            "type": "earnings_beat_miss",
            "symbol": sym,
            "headline": f"{sym} {verb} consensus by {abs(spct):.1f}%",
            "detail": (
                f"{sym} reported earnings that {verb} the consensus estimate by "
                f"{abs(spct):.1f}%.{eps_str} Read the call notes and the analyst "
                "thesis update — surprise prints are when the assumptions get "
                "tested."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "high" if is_big else "normal",
            "data_json": {
                "action_type": "open_research",
                "surprise_pct": spct,
                "direction": "beat" if is_beat else "miss",
            },
        })
    return out


def _rating_change_insights(eng, user_id: str) -> list[dict]:
    """Compare today's sell_side_ratings to prior-day per symbol.

    Surfaces a rating shift (consensus_rating Δ ≥ 0.3 on a 1–5 scale) OR a
    target_mean Δ > 5% on held positions. Max 3 insights.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    interval_now = "datetime('now', '-2 days')" if is_sqlite else "now() - interval '2 days'"
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT s.symbol, s.consensus_rating, s.target_mean,
                       s.target_high, s.target_low, s.run_ts,
                       LAG(s.consensus_rating) OVER (PARTITION BY s.symbol ORDER BY s.run_ts ASC) AS prior_rating,
                       LAG(s.target_mean) OVER (PARTITION BY s.symbol ORDER BY s.run_ts ASC) AS prior_target,
                       LAG(s.target_high) OVER (PARTITION BY s.symbol ORDER BY s.run_ts ASC) AS prior_target_high,
                       LAG(s.target_low) OVER (PARTITION BY s.symbol ORDER BY s.run_ts ASC) AS prior_target_low
                FROM sell_side_ratings s
                JOIN portfolio_positions p ON p.symbol = s.symbol AND p.user_id = :uid
                WHERE s.run_ts >= {interval_now}
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY s.symbol, s.run_ts DESC
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        if sym in seen:
            continue
        cur_rating = d.get("consensus_rating")
        prior_rating = d.get("prior_rating")
        cur_target = d.get("target_mean")
        prior_target = d.get("prior_target")
        # Suppress a degenerate (zero-dispersion, e.g. $735/$735/$735) FMP triad
        # on either end of the comparison so a corrupt snapshot can't fabricate a
        # "price target moved" insight for a held name. No counts in this query →
        # n=None, which flags any identical mean==high==low triad. The rating
        # delta on the same row is independent and stays intact.
        from .consensus_engine import _consensus_target_degenerate
        if _consensus_target_degenerate(cur_target, d.get("target_high"), d.get("target_low"), None):
            cur_target = None
        if _consensus_target_degenerate(prior_target, d.get("prior_target_high"), d.get("prior_target_low"), None):
            prior_target = None

        rating_delta = None
        if cur_rating is not None and prior_rating is not None:
            try:
                rating_delta = float(cur_rating) - float(prior_rating)
            except Exception:
                rating_delta = None
        target_pct = None
        if cur_target and prior_target:
            try:
                target_pct = (float(cur_target) - float(prior_target)) / float(prior_target) * 100.0
            except Exception:
                target_pct = None

        triggered = False
        if rating_delta is not None and abs(rating_delta) >= 0.3:
            triggered = True
        if target_pct is not None and abs(target_pct) >= 5.0:
            triggered = True
        if not triggered:
            continue
        seen.add(sym)

        bits: list[str] = []
        if rating_delta is not None and abs(rating_delta) >= 0.3:
            direction = "more bullish" if rating_delta < 0 else "more bearish"  # rating scale 1=buy..5=sell
            bits.append(f"consensus rating shifted {direction} ({rating_delta:+.1f})")
        if target_pct is not None and abs(target_pct) >= 5.0:
            bits.append(f"average price target moved {target_pct:+.1f}%")

        headline = f"{sym}: sell-side {' and '.join(bits)}"
        detail = (
            f"The street's view on {sym} shifted in the last day. "
            f"{(' '.join(bits) + '.').capitalize()} "
            "Open the research card to see what's driving the revision."
        )
        out.append({
            "type": "rating_change",
            "symbol": sym,
            "headline": headline[:160],
            "detail": detail,
            "action": sym,
            "action_type": "open_research",
            "urgency": "high" if (target_pct or 0) > 10 or abs(rating_delta or 0) >= 0.6 else "normal",
            "data_json": {
                "action_type": "open_research",
                "rating_delta": rating_delta,
                "target_pct": target_pct,
            },
        })
        if len(out) >= 3:
            break
    return out


def _consensus_shifted_insights(eng, user_id: str) -> list[dict]:
    """3-month sell-side migration on held positions.

    Distinct from `_rating_change` (which fires on a 2-day window): this
    one watches the slower-moving secular shift. Triggers when buy-side
    share (strong_buy + buy) / total has moved ≥ 15 percentage points in
    either direction over the last 90 days. Urgency=high when the
    consensus_rating bucket label changed (crossed 1.5/2.5/3.5/4.5
    threshold); normal otherwise.
    """
    is_sqlite = eng.dialect.name == "sqlite"

    def _bucket_label(rating: float | None) -> str:
        if rating is None:
            return ""
        if rating >= 4.5:
            return "Strong Buy"
        if rating >= 3.5:
            return "Buy"
        if rating >= 2.5:
            return "Hold"
        if rating >= 1.5:
            return "Sell"
        return "Strong Sell"

    out: list[dict] = []
    with eng.connect() as conn:
        # Get held symbols.
        held = conn.execute(
            text(
                "SELECT DISTINCT symbol FROM portfolio_positions "
                "WHERE user_id = :uid AND COALESCE(qty, 0) <> 0"
            ),
            {"uid": user_id},
        ).fetchall()
        held_syms = [r[0] for r in held if r and r[0]]
        if not held_syms:
            return out

        # For each held symbol, pull nearest-to-(now) and
        # nearest-to-(now - 90d) sell_side_ratings rows.
        for sym in held_syms:
            try:
                if is_sqlite:
                    sql = """
                        SELECT buy_count, hold_count, sell_count,
                               strong_buy_count, strong_sell_count,
                               consensus_rating, run_ts,
                               ABS(julianday(run_ts) - julianday(:target)) AS day_offset
                        FROM sell_side_ratings
                        WHERE UPPER(symbol) = UPPER(:sym)
                          AND run_ts IS NOT NULL
                        ORDER BY day_offset ASC LIMIT 1
                    """
                    now_t = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                    past_t = (datetime.now(tz=timezone.utc) - timedelta(days=90)).strftime("%Y-%m-%d %H:%M:%S")
                else:
                    sql = """
                        SELECT buy_count, hold_count, sell_count,
                               strong_buy_count, strong_sell_count,
                               consensus_rating, run_ts,
                               ABS(EXTRACT(EPOCH FROM (run_ts - :target)) / 86400.0) AS day_offset
                        FROM sell_side_ratings
                        WHERE UPPER(symbol) = UPPER(:sym)
                          AND run_ts IS NOT NULL
                        ORDER BY day_offset ASC LIMIT 1
                    """
                    now_t = datetime.now(tz=timezone.utc)
                    past_t = datetime.now(tz=timezone.utc) - timedelta(days=90)

                cur = conn.execute(text(sql), {"sym": sym, "target": now_t}).mappings().first()
                past = conn.execute(text(sql), {"sym": sym, "target": past_t}).mappings().first()
                if not cur or not past:
                    continue

                # Skip if the "past" row is actually the same recent row
                # (sparse history — nothing 90 days ago).
                cur_offset = float(cur.get("day_offset") or 0)
                past_offset = float(past.get("day_offset") or 0)
                # The past snapshot must be at least 60 days old to count
                # as a 3-month signal; otherwise we have no real prior.
                if past_offset > 30:
                    # past slot couldn't find a row within 30 days of the
                    # 90d target → likely sparse history; skip.
                    continue

                def _total(row) -> int:
                    return (
                        int(row.get("strong_buy_count") or 0)
                        + int(row.get("buy_count") or 0)
                        + int(row.get("hold_count") or 0)
                        + int(row.get("sell_count") or 0)
                        + int(row.get("strong_sell_count") or 0)
                    )

                def _buy_share(row) -> float | None:
                    total = _total(row)
                    if total < 5:
                        return None
                    buy = int(row.get("strong_buy_count") or 0) + int(row.get("buy_count") or 0)
                    return buy / total

                cur_share = _buy_share(cur)
                past_share = _buy_share(past)
                if cur_share is None or past_share is None:
                    continue

                delta_pp = (cur_share - past_share) * 100.0  # percentage points
                if abs(delta_pp) < 15.0:
                    continue

                cur_label = _bucket_label(float(cur.get("consensus_rating")) if cur.get("consensus_rating") is not None else None)
                past_label = _bucket_label(float(past.get("consensus_rating")) if past.get("consensus_rating") is not None else None)
                label_changed = bool(cur_label and past_label and cur_label != past_label)
                urgency = "high" if label_changed else "normal"
                direction = "bullish" if delta_pp > 0 else "bearish"

                # Count migration for the detail line.
                buy_count_cur = int(cur.get("strong_buy_count") or 0) + int(cur.get("buy_count") or 0)
                buy_count_past = int(past.get("strong_buy_count") or 0) + int(past.get("buy_count") or 0)
                total_cur = _total(cur)

                headline = f"{sym}: sell-side mix shifted {direction} over 3 months"
                detail_bits = [
                    f"Buy/Strong Buy: {buy_count_past} → {buy_count_cur} of {total_cur} analysts ({delta_pp:+.0f}pp).",
                ]
                if label_changed:
                    detail_bits.append(f"Consensus moved from {past_label.upper()} to {cur_label.upper()}.")
                detail_bits.append("Open the research card to see what the street is debating.")
                detail = " ".join(detail_bits)

                out.append({
                    "type": "consensus_shifted",
                    "symbol": sym,
                    "headline": headline[:160],
                    "detail": detail,
                    "action": sym,
                    "action_type": "open_research",
                    "urgency": urgency,
                    "data_json": {
                        "action_type": "open_research",
                        "delta_pp": delta_pp,
                        "buy_share_current": cur_share,
                        "buy_share_3mo_ago": past_share,
                        "consensus_label_current": cur_label,
                        "consensus_label_3mo_ago": past_label,
                    },
                })
            except Exception as e:
                log.debug("_consensus_shifted_insights(%s): %s", sym, e)
                continue
    return out


def _estimate_revision_insights(eng, user_id: str) -> list[dict]:
    """Surface EPS estimate revisions ≥ 5% in the last 24h on held positions."""
    is_sqlite = eng.dialect.name == "sqlite"
    if is_sqlite:
        date_filter = "er.revision_date >= date('now', '-1 day')"
    else:
        date_filter = "er.revision_date::date >= CURRENT_DATE - interval '1 day'"
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT er.symbol, er.period_end, er.revision_pct, er.direction,
                       er.eps_est_before, er.eps_est_after
                FROM estimate_revisions er
                JOIN portfolio_positions p ON p.symbol = er.symbol AND p.user_id = :uid
                WHERE {date_filter}
                  AND er.revision_pct IS NOT NULL
                  AND ABS(er.revision_pct) >= 5.0
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY ABS(er.revision_pct) DESC
                LIMIT 3
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        pct = float(d.get("revision_pct") or 0)
        direction_raw = (d.get("direction") or "").lower()
        verb = "raised" if pct > 0 or direction_raw in {"up", "raise"} else "cut"
        out.append({
            "type": "estimate_revision",
            "symbol": sym,
            "headline": f"Analysts {verb} {sym} EPS estimates by {abs(pct):.1f}%",
            "detail": (
                f"Sell-side analysts revised their {sym} EPS estimate by {pct:+.1f}% "
                f"for period {d.get('period_end','')}. Revision direction is "
                "historically the single strongest forward signal — review what the "
                "latest research note implies for the thesis."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "high" if abs(pct) >= 10.0 else "normal",
            "data_json": {"action_type": "open_research", "revision_pct": pct},
        })
    return out


def _material_event_insights(eng, user_id: str) -> list[dict]:
    """Surface classified material news events on held positions in last 24h.

    Reads `news_events` (is_material, severity ∈ {high, critical}) joined with
    `news_event_symbol_link` for symbol fanout. Severity is text in the
    classifier output.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    if is_sqlite:
        ts_filter = "ne.classified_at >= datetime('now', '-1 day')"
    else:
        ts_filter = "ne.classified_at >= now() - interval '1 day'"
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT DISTINCT ne.article_id, ne.event_type, ne.severity,
                       ne.rationale, nel.symbol, nel.relevance,
                       CASE LOWER(COALESCE(ne.severity, ''))
                         WHEN 'critical' THEN 0
                         WHEN 'high' THEN 1
                         ELSE 2
                       END AS sev_rank
                FROM news_events ne
                JOIN news_event_symbol_link nel ON nel.article_id = ne.article_id
                JOIN portfolio_positions p ON p.symbol = nel.symbol AND p.user_id = :uid
                WHERE ne.is_material = 1
                  AND LOWER(COALESCE(ne.severity, '')) IN ('high', 'critical')
                  AND {ts_filter}
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY sev_rank, ne.article_id DESC
                LIMIT 3
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    seen_sym: set[str] = set()
    for r in rows:
        d = dict(r._mapping)
        sym = d.get("symbol", "")
        if sym in seen_sym:
            continue
        seen_sym.add(sym)
        event_type = (d.get("event_type") or "event").replace("_", " ")
        severity = (d.get("severity") or "").lower()
        rationale = (d.get("rationale") or "").strip()
        rationale_short = rationale[:240] + ("…" if len(rationale) > 240 else "")
        headline_event = event_type.capitalize()
        out.append({
            "type": "material_event",
            "symbol": sym,
            "headline": f"{sym}: {headline_event} flagged",
            "detail": (
                f"News classifier flagged a {severity} material {event_type} event "
                f"affecting {sym}. {rationale_short}"
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "high" if severity == "critical" else "normal",
            "data_json": {
                "action_type": "open_research",
                "event_type": d.get("event_type"),
                "severity": severity,
                "article_id": d.get("article_id"),
            },
        })
    return out


def _big_price_move_insights(eng, user_id: str) -> list[dict]:
    """Surface holdings with >10% single-day price move (up or down).

    Uses the most recent `market_price_intraday` (or daily close fallback)
    vs the prior session's close. Max 3 insights, sorted by |Δ| descending.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    with eng.connect() as conn:
        # 1) get user holdings
        sym_rows = conn.execute(
            text(
                "SELECT symbol FROM portfolio_positions "
                "WHERE user_id = :uid AND COALESCE(qty, 0) <> 0 "
                "ORDER BY COALESCE(mkt_value, 0) DESC LIMIT 25"
            ),
            {"uid": user_id},
        ).all()
        symbols = [str(dict(r._mapping)["symbol"]).upper() for r in sym_rows]
        if not symbols:
            return []

        # 2) for each symbol fetch latest intraday price + the most recent
        #    prior daily close. Then compute pct change.
        moves: list[tuple[str, float, float, float]] = []
        for sym in symbols:
            try:
                latest = conn.execute(
                    text(
                        "SELECT price FROM market_price_intraday "
                        "WHERE symbol = :sym ORDER BY ts DESC LIMIT 1"
                    ),
                    {"sym": sym},
                ).first()
                latest_price = float(latest[0]) if latest and latest[0] is not None else None
            except Exception:
                latest_price = None
            if latest_price is None:
                continue
            try:
                # Most recent daily close prior to today (use 1d lookback)
                if is_sqlite:
                    prev_close_q = (
                        "SELECT close FROM market_price_daily "
                        "WHERE symbol = :sym AND ts < datetime('now', 'start of day') "
                        "ORDER BY ts DESC LIMIT 1"
                    )
                else:
                    prev_close_q = (
                        "SELECT close FROM market_price_daily "
                        "WHERE symbol = :sym AND ts::date < CURRENT_DATE "
                        "ORDER BY ts DESC LIMIT 1"
                    )
                prev = conn.execute(text(prev_close_q), {"sym": sym}).first()
                prev_close = float(prev[0]) if prev and prev[0] is not None else None
            except Exception:
                prev_close = None
            if not prev_close or prev_close <= 0:
                continue
            pct = (latest_price - prev_close) / prev_close * 100.0
            if abs(pct) >= 10.0:
                moves.append((sym, pct, latest_price, prev_close))

    moves.sort(key=lambda t: -abs(t[1]))
    out: list[dict] = []
    for sym, pct, latest_price, prev_close in moves[:3]:
        direction = "up" if pct > 0 else "down"
        out.append({
            "type": "big_price_move",
            "symbol": sym,
            "headline": f"{sym} {direction} {abs(pct):.1f}% today",
            "detail": (
                f"{sym} is trading at ${latest_price:.2f} vs the prior close of "
                f"${prev_close:.2f} — a {pct:+.1f}% single-session move. "
                "Open the research card to see what's driving it."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "high",
            "data_json": {
                "action_type": "open_research",
                "pct_change": pct,
                "latest_price": latest_price,
                "prior_close": prev_close,
            },
        })
    return out


# ---------------------------------------------------------------------------
# Per-user reaction-driven type weighting (2026-05-18 — C2 hook)
# ---------------------------------------------------------------------------

def _per_user_type_weights(eng, user_id: str) -> dict[str, float]:
    """Return a multiplier per insight type reflecting this user's reactions.

    When more than half of viewed insights of a type carried a `not_useful`
    reaction in the trailing 14 days, halve that type's weight for the next
    generation. Best-effort; returns empty dict on any failure.

    Reads from columns added in migration v20260518_0139_insight_tracking
    (viewed_at, reaction). If those columns don't exist yet, returns empty.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    if is_sqlite:
        ts_filter = "created_at >= datetime('now', '-14 days')"
    else:
        ts_filter = "created_at >= now() - interval '14 days'"
    try:
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT type,
                           COUNT(*) AS viewed,
                           SUM(CASE WHEN reaction = 'not_useful' THEN 1 ELSE 0 END) AS negs
                    FROM user_advisor_insights
                    WHERE user_id = :uid
                      AND viewed_at IS NOT NULL
                      AND {ts_filter}
                    GROUP BY type
                    """
                ),
                {"uid": user_id},
            ).all()
    except Exception:
        return {}
    weights: dict[str, float] = {}
    for r in rows:
        d = dict(r._mapping)
        viewed = int(d.get("viewed") or 0)
        negs = int(d.get("negs") or 0)
        if viewed >= 3 and negs / max(viewed, 1) > 0.5:
            weights[str(d.get("type") or "")] = 0.5
    return weights


# ---------------------------------------------------------------------------
# Lead Analyst output deltas (Commit A — 2026-05-18)
# ---------------------------------------------------------------------------

def _view_change_insights(eng, user_id: str) -> list[dict]:
    """Surface LA `view` flips on held positions (last 14 days).

    Compares consecutive analyst_research rows per symbol where
    model_version='lead_analyst:v1' and the view string differs. Urgency:
    POSITIVE↔NEGATIVE flips → high; moves through NEUTRAL → normal.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    ts_filter = (
        "ar.run_ts >= datetime('now', '-14 days')"
        if is_sqlite
        else "ar.run_ts >= now() - interval '14 days'"
    )
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT ar.symbol, ar.view, ar.run_ts,
                       LAG(ar.view) OVER (PARTITION BY ar.symbol ORDER BY ar.run_ts ASC) AS prior_view
                FROM analyst_research ar
                JOIN portfolio_positions p ON p.symbol = ar.symbol AND p.user_id = :uid
                WHERE ar.{read_pref.mv_filter()}
                  AND {ts_filter}
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY ar.symbol, ar.run_ts DESC
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        d = dict(r._mapping)
        sym = str(d.get("symbol", "") or "")
        if sym in seen:
            continue
        cur = str(d.get("view") or "").upper().strip()
        prior = str(d.get("prior_view") or "").upper().strip()
        if not cur or not prior or cur == prior:
            continue
        seen.add(sym)
        is_dramatic = (
            (cur == "POSITIVE" and prior == "NEGATIVE")
            or (cur == "NEGATIVE" and prior == "POSITIVE")
        )
        # Translate to research vocabulary (matches the Path C rename).
        _LABEL = {"POSITIVE": "Undervalued", "NEUTRAL": "Fair value", "NEGATIVE": "Overvalued"}
        new_label = _LABEL.get(cur, cur.capitalize())
        prior_label = _LABEL.get(prior, prior.capitalize())
        out.append({
            "type": "view_change",
            "symbol": sym,
            "headline": f"{sym}: view changed to {new_label}",
            "detail": (
                f"Dawo's analysis on {sym} moved from {prior_label} to {new_label} "
                "on the latest run. Open the research card to see what shifted "
                "in the thesis."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "high" if is_dramatic else "normal",
            "data_json": {
                "action_type": "open_research",
                "view_from": prior,
                "view_to": cur,
            },
        })
        if len(out) >= 3:
            break
    return out


def _target_change_insights(eng, user_id: str) -> list[dict]:
    """Surface LA base-case price target moves ≥8% (last 14 days).

    Compares CAST(target_range->>'target_base' AS FLOAT) across consecutive
    analyst_research runs per held symbol. Trigger at |Δ%| ≥ 8%; urgency
    high at ≥ 15%.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    if is_sqlite:
        # SQLite: target_range is TEXT/JSON; parse in Python after the query.
        ts_filter = "ar.run_ts >= datetime('now', '-14 days')"
        target_expr = "ar.target_range"  # raw text, parsed in Python
    else:
        ts_filter = "ar.run_ts >= now() - interval '14 days'"
        target_expr = "CAST(ar.target_range->>'target_base' AS FLOAT)"

    with eng.connect() as conn:
        if is_sqlite:
            # Two-step: pull raw rows, parse in Python, then compute LAG.
            rows = conn.execute(
                text(
                    f"""
                    SELECT ar.symbol, ar.target_range, ar.run_ts
                    FROM analyst_research ar
                    JOIN portfolio_positions p ON p.symbol = ar.symbol AND p.user_id = :uid
                    WHERE ar.{read_pref.mv_filter()}
                      AND {ts_filter}
                      AND COALESCE(p.qty, 0) <> 0
                      AND ar.target_range IS NOT NULL
                    ORDER BY ar.symbol, ar.run_ts ASC
                    """
                ),
                {"uid": user_id},
            ).all()
        else:
            rows = conn.execute(
                text(
                    f"""
                    SELECT ar.symbol,
                           {target_expr} AS cur_target,
                           LAG({target_expr}) OVER (PARTITION BY ar.symbol ORDER BY ar.run_ts ASC) AS prior_target,
                           ar.run_ts
                    FROM analyst_research ar
                    JOIN portfolio_positions p ON p.symbol = ar.symbol AND p.user_id = :uid
                    WHERE ar.{read_pref.mv_filter()}
                      AND {ts_filter}
                      AND COALESCE(p.qty, 0) <> 0
                      AND ar.target_range IS NOT NULL
                    ORDER BY ar.symbol, ar.run_ts DESC
                    """
                ),
                {"uid": user_id},
            ).all()

    # Build (cur, prior) pairs per symbol.
    out: list[dict] = []
    if is_sqlite:
        # Walk rows in ASC order grouping by symbol; keep the LAST (cur)
        # and SECOND-TO-LAST (prior).
        latest_per_sym: dict[str, tuple[float, float | None]] = {}
        for r in rows:
            d = dict(r._mapping)
            sym = str(d.get("symbol", "") or "")
            raw = d.get("target_range")
            try:
                if isinstance(raw, str) and raw:
                    parsed = json.loads(raw)
                elif isinstance(raw, dict):
                    parsed = raw
                else:
                    continue
                cur_t = float(parsed.get("target_base") or 0)
                if cur_t <= 0:
                    continue
            except Exception:
                continue
            prior_t = latest_per_sym.get(sym, (None, None))[0]
            latest_per_sym[sym] = (cur_t, prior_t)
        items = [(sym, cur, prior) for sym, (cur, prior) in latest_per_sym.items() if prior]
    else:
        items = []
        seen: set[str] = set()
        for r in rows:
            d = dict(r._mapping)
            sym = str(d.get("symbol", "") or "")
            if sym in seen:
                continue
            seen.add(sym)
            cur_t = d.get("cur_target")
            prior_t = d.get("prior_target")
            if cur_t is None or prior_t is None:
                continue
            try:
                items.append((sym, float(cur_t), float(prior_t)))
            except Exception:
                continue

    for sym, cur_t, prior_t in items:
        if not prior_t or prior_t <= 0:
            continue
        pct = (cur_t - prior_t) / prior_t * 100.0
        if abs(pct) < 8.0:
            continue
        verb = "raised" if pct > 0 else "cut"
        urgency = "high" if abs(pct) >= 15.0 else "normal"
        out.append({
            "type": "target_change",
            "symbol": sym,
            "headline": f"{sym}: base target {verb} to ${cur_t:.0f} ({pct:+.1f}%)",
            "detail": (
                f"Dawo's base-case price target for {sym} moved from "
                f"${prior_t:.2f} to ${cur_t:.2f} ({pct:+.1f}%) on the latest "
                "analysis run. Open the research card to see what changed in "
                "the scenario model."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": urgency,
            "data_json": {
                "action_type": "open_research",
                "target_from": prior_t,
                "target_to": cur_t,
                "pct_change": pct,
            },
        })
    # Cap at 3, sort by |Δ| descending for prioritization within the type.
    out.sort(key=lambda x: -abs(float(x.get("data_json", {}).get("pct_change", 0))))
    return out[:3]


# ---------------------------------------------------------------------------
# Symbol-layer additions (Commit B — 2026-05-18)
# ---------------------------------------------------------------------------

def _insider_transaction_insights(eng, user_id: str) -> list[dict]:
    """Surface material insider buying/selling on held positions (7d window)."""
    is_sqlite = eng.dialect.name == "sqlite"
    ts_filter = (
        "i.run_ts >= datetime('now', '-7 days')"
        if is_sqlite
        else "i.run_ts >= now() - interval '7 days'"
    )
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT i.symbol, i.net_buy_90d_usd, i.exec_buy_count,
                       i.exec_sell_count, i.director_buy_count
                FROM insider_signals i
                JOIN portfolio_positions p ON p.symbol = i.symbol AND p.user_id = :uid
                WHERE {ts_filter}
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY ABS(COALESCE(i.net_buy_90d_usd, 0)) DESC
                LIMIT 5
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    for r in rows:
        d = dict(r._mapping)
        sym = str(d.get("symbol", "") or "")
        net_usd = float(d.get("net_buy_90d_usd") or 0)
        # Floor: $500K net flow over 90d. Also surface when >=2 distinct
        # execs/directors are on one side.
        exec_buys = int(d.get("exec_buy_count") or 0)
        exec_sells = int(d.get("exec_sell_count") or 0)
        director_buys = int(d.get("director_buy_count") or 0)
        # Decide direction
        buy_side = exec_buys + director_buys
        sell_side = exec_sells
        triggered = (
            abs(net_usd) >= 500_000
            or buy_side >= 2
            or sell_side >= 2
        )
        if not triggered:
            continue
        is_buying = net_usd > 0 or buy_side > sell_side
        direction = "bought" if is_buying else "sold"
        usd_disp = (
            f"${abs(net_usd) / 1_000_000:.1f}M"
            if abs(net_usd) >= 1_000_000
            else f"${abs(net_usd) / 1_000:.0f}K"
        )
        actor_count = buy_side if is_buying else sell_side
        urgency = "high" if (actor_count >= 3 or abs(net_usd) >= 2_000_000) else "normal"
        out.append({
            "type": "insider_transaction",
            "symbol": sym,
            "headline": f"{sym}: insiders net {direction} {usd_disp} in last 90 days",
            "detail": (
                f"Insider transactions on {sym} totaled a net {direction} of "
                f"{usd_disp} over the trailing 90 days "
                f"({exec_buys} exec buys, {exec_sells} exec sells, "
                f"{director_buys} director buys). Insider activity is a forward "
                "signal — open the research card to see the breakdown."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": urgency,
            "data_json": {
                "action_type": "open_research",
                "net_usd": net_usd,
                "exec_buys": exec_buys,
                "exec_sells": exec_sells,
                "director_buys": director_buys,
            },
        })
        if len(out) >= 3:
            break
    return out


def _filing_dropped_insights(eng, user_id: str) -> list[dict]:
    """Surface freshly-classified SEC filings on held positions (24h window)."""
    is_sqlite = eng.dialect.name == "sqlite"
    ts_filter = (
        "fs.analyzed_at >= datetime('now', '-1 day')"
        if is_sqlite
        else "fs.analyzed_at >= now() - interval '1 day'"
    )
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT fs.symbol, fs.doc_type, fs.management_tone,
                       fs.guidance_direction, fs.sentiment_score
                FROM filing_sentiment fs
                JOIN portfolio_positions p ON p.symbol = fs.symbol AND p.user_id = :uid
                WHERE {ts_filter}
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY fs.analyzed_at DESC
                LIMIT 5
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        d = dict(r._mapping)
        sym = str(d.get("symbol", "") or "")
        if sym in seen:
            continue
        seen.add(sym)
        doc_type = str(d.get("doc_type") or "filing").strip() or "filing"
        tone = (str(d.get("management_tone") or "").strip() or "").lower()
        guidance = (str(d.get("guidance_direction") or "").strip() or "").lower()
        try:
            sent_score = float(d.get("sentiment_score") or 0)
        except Exception:
            sent_score = 0.0
        # Urgency: high when sentiment is markedly negative OR guidance lowered.
        urgency = "high" if (sent_score < -0.3 or guidance in ("lower", "lowered", "down", "cut")) else "normal"

        # Plain-English filing label, e.g. "annual report (10-K)".
        _dt = doc_type.upper().replace(" ", "")
        _doc_label = {
            "10-K": "annual report", "10K": "annual report",
            "10-Q": "quarterly report", "10Q": "quarterly report",
            "8-K": "material-event report", "8K": "material-event report",
        }.get(_dt)
        doc_phrase = f"{_doc_label} ({doc_type})" if _doc_label else f"{doc_type} filing"

        # A plain read of management's tone + guidance — no engine names, no raw
        # enums ("not_given" etc.). Drop the clause entirely when there's nothing
        # meaningful to say.
        clauses: list[str] = []
        if tone:
            tone_word = {
                "positive": "upbeat", "optimistic": "upbeat", "confident": "upbeat",
                "negative": "cautious", "cautious": "cautious", "pessimistic": "cautious",
                "neutral": "measured", "mixed": "mixed",
            }.get(tone, tone)
            clauses.append(f"management's tone reads {tone_word}")
        _g = {
            "raised": "guidance was raised", "raise": "guidance was raised", "up": "guidance was raised",
            "lowered": "guidance was cut", "lower": "guidance was cut", "down": "guidance was cut", "cut": "guidance was cut",
            "maintained": "guidance held steady", "reaffirmed": "guidance held steady", "held": "guidance held steady",
        }.get(guidance)
        if _g:
            clauses.append(_g)
        if clauses:
            read = " " + clauses[0][0].upper() + clauses[0][1:]
            read += (", and " + clauses[1] + ".") if len(clauses) > 1 else "."
        else:
            read = ""

        out.append({
            "type": "filing_dropped",
            "symbol": sym,
            "headline": f"{sym} filed a new {doc_type}",
            "detail": (
                f"{sym} just filed a new {doc_phrase}.{read} "
                "Open the research card for Dawo's read on what it means for your thesis."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": urgency,
            "data_json": {
                "action_type": "open_research",
                "doc_type": doc_type,
                "sentiment_score": sent_score,
                "guidance": guidance,
            },
        })
        if len(out) >= 3:
            break
    return out


def _catalyst_window_insights(eng, user_id: str) -> list[dict]:
    """Surface named catalysts in 0-7 day window from analyst_research.

    Excludes earnings catalysts — those are covered by the dedicated
    `earnings_upcoming` emitter which reads `earnings_calendar` directly.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    ts_filter = (
        "ar.run_ts >= datetime('now', '-14 days')"
        if is_sqlite
        else "ar.run_ts >= now() - interval '14 days'"
    )
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT ar.symbol, ar.checklist_json, ar.run_ts
                FROM analyst_research ar
                JOIN portfolio_positions p ON p.symbol = ar.symbol AND p.user_id = :uid
                WHERE ar.{read_pref.mv_filter()}
                  AND {ts_filter}
                  AND COALESCE(p.qty, 0) <> 0
                  AND ar.checklist_json IS NOT NULL
                ORDER BY ar.symbol, {read_pref.mv_prefer_order()}ar.run_ts DESC
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        d = dict(r._mapping)
        sym = str(d.get("symbol", "") or "")
        if sym in seen:
            continue
        raw = d.get("checklist_json")
        try:
            ck = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except Exception:
            continue
        if not isinstance(ck, dict):
            continue
        ttc_raw = ck.get("time_to_catalyst_days")
        try:
            ttc = int(ttc_raw) if ttc_raw is not None else None
        except Exception:
            ttc = None
        title = str(ck.get("next_catalyst_title") or "").strip()
        if ttc is None or ttc < 0 or ttc > 7 or not title:
            continue
        # Skip earnings catalysts (already covered).
        if "earning" in title.lower():
            continue
        seen.add(sym)
        urgency = "high" if ttc <= 2 else "normal"
        day_word = "today" if ttc == 0 else (f"in {ttc} day" if ttc == 1 else f"in {ttc} days")
        out.append({
            "type": "catalyst_window",
            "symbol": sym,
            "headline": f"{sym}: {title} {day_word}",
            "detail": (
                f"Dawo's analysis on {sym} flags an upcoming catalyst: "
                f"{title} ({day_word}). Watch for guidance updates or "
                "filings tied to this event."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": urgency,
            "data_json": {
                "action_type": "open_research",
                "catalyst_title": title,
                "days_until": ttc,
            },
        })
        if len(out) >= 3:
            break
    return out


def _variant_perception_changed_insights(eng, user_id: str) -> list[dict]:
    """Surface meaningful changes in the LA's variant_perception narrative.

    Compares the variant_perception text on the two most recent LA runs per
    held symbol. Uses a simple character-overlap heuristic (Jaccard on
    word-set) to decide when the text has changed meaningfully.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    ts_filter = (
        "ar.run_ts >= datetime('now', '-30 days')"
        if is_sqlite
        else "ar.run_ts >= now() - interval '30 days'"
    )
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT ar.symbol, ar.checklist_json, ar.run_ts
                FROM analyst_research ar
                JOIN portfolio_positions p ON p.symbol = ar.symbol AND p.user_id = :uid
                WHERE ar.{read_pref.mv_filter()}
                  AND {ts_filter}
                  AND COALESCE(p.qty, 0) <> 0
                  AND ar.checklist_json IS NOT NULL
                ORDER BY ar.symbol, ar.run_ts DESC
                """
            ),
            {"uid": user_id},
        ).all()

    # Group two most recent variants per symbol.
    per_sym: dict[str, list[str]] = {}
    for r in rows:
        d = dict(r._mapping)
        sym = str(d.get("symbol", "") or "")
        raw = d.get("checklist_json")
        try:
            ck = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except Exception:
            continue
        vp = str(ck.get("variant_perception") or "").strip()
        if not vp:
            continue
        per_sym.setdefault(sym, []).append(vp)

    def _changed(a: str, b: str) -> bool:
        """Word-Jaccard < 0.4 => meaningful change."""
        wa = {w for w in a.lower().split() if len(w) > 3}
        wb = {w for w in b.lower().split() if len(w) > 3}
        if not wa or not wb:
            return False
        inter = len(wa & wb)
        union = len(wa | wb)
        return union > 0 and (inter / union) < 0.4

    out: list[dict] = []
    for sym, variants in per_sym.items():
        if len(variants) < 2:
            continue
        cur, prior = variants[0], variants[1]
        if not _changed(cur, prior):
            continue
        preview = cur[:200] + ("…" if len(cur) > 200 else "")
        out.append({
            "type": "variant_perception_changed",
            "symbol": sym,
            "headline": f"{sym}: Dawo's variant view changed",
            "detail": (
                f"The variant-perception narrative on {sym} shifted between "
                f"LA runs. New framing: \"{preview}\""
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "normal",
            "data_json": {"action_type": "open_research"},
        })
        if len(out) >= 3:
            break
    return out


# ---------------------------------------------------------------------------
# Portfolio-layer additions (Commit C — 2026-05-18)
# ---------------------------------------------------------------------------

def _portfolio_value_series(eng, user_id: str, days: int = 90) -> list[tuple[str, float]]:
    """Compute a rolling daily portfolio value series for the user.

    Returns a list of (date_iso, total_value) tuples, oldest first. Uses
    current portfolio_positions × market_price_daily close. Best-effort —
    if pricing data is missing for a symbol on a given day, that symbol's
    contribution is held flat from the prior close.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    date_filter = (
        f"mpd.ts >= datetime('now', '-{days} days')"
        if is_sqlite
        else f"mpd.ts >= now() - interval '{days} days'"
    )
    with eng.connect() as conn:
        pos_rows = conn.execute(
            text(
                "SELECT symbol, COALESCE(qty, 0) AS qty "
                "FROM portfolio_positions WHERE user_id = :uid AND qty > 0"
            ),
            {"uid": user_id},
        ).all()
        symbols = [(str(r._mapping["symbol"]), float(r._mapping["qty"])) for r in pos_rows]
        if not symbols:
            return []
        # Pull (symbol, date, close) rows for the watched symbols.
        in_clause = ",".join(":s_" + str(i) for i in range(len(symbols)))
        params: dict = {"uid": user_id}
        for i, (sym, _) in enumerate(symbols):
            params[f"s_{i}"] = sym
        date_col = "DATE(mpd.ts)" if is_sqlite else "mpd.ts::date"
        rows = conn.execute(
            text(
                f"SELECT mpd.symbol, {date_col} AS d, mpd.close "
                f"FROM market_price_daily mpd "
                f"WHERE mpd.symbol IN ({in_clause}) AND {date_filter} "
                "ORDER BY d ASC"
            ),
            params,
        ).all()

    # Build per-symbol close series, then aggregate to portfolio value per day.
    per_sym_close: dict[str, dict[str, float]] = {}
    all_dates: set[str] = set()
    for r in rows:
        d = dict(r._mapping)
        sym = str(d["symbol"])
        date = str(d["d"])
        try:
            close = float(d["close"])
        except Exception:
            continue
        per_sym_close.setdefault(sym, {})[date] = close
        all_dates.add(date)
    if not all_dates:
        return []
    sorted_dates = sorted(all_dates)
    series: list[tuple[str, float]] = []
    last_close: dict[str, float] = {}
    for date in sorted_dates:
        total = 0.0
        for sym, qty in symbols:
            close = per_sym_close.get(sym, {}).get(date) or last_close.get(sym)
            if close is None:
                continue
            last_close[sym] = close
            total += qty * close
        if total > 0:
            series.append((date, total))
    return series


def _portfolio_milestone_insights(eng, user_id: str) -> list[dict]:
    """Surface portfolio-level milestone events (one per day).

    Three sub-cases ranked: new 90-day high (ATH proxy) > drawdown ≥5%
    from 90-day high > weekly beat/lag vs SPY.
    """
    series = _portfolio_value_series(eng, user_id, days=90)
    if len(series) < 5:
        return []  # not enough history to evaluate
    today_value = series[-1][1]
    prior_values = [v for _, v in series[:-1]]
    if not prior_values:
        return []
    prior_max = max(prior_values)
    prior_min = min(prior_values)

    # Case 1 — new ATH (today's value > 90-day prior max by ≥ 1%)
    if today_value > prior_max * 1.01:
        delta_pct = (today_value / prior_max - 1) * 100
        return [{
            "type": "portfolio_milestone",
            "symbol": None,
            "headline": f"Portfolio at a new high (${today_value:,.0f})",
            "detail": (
                f"Your portfolio just crossed ${today_value:,.0f}, "
                f"{delta_pct:+.1f}% above its prior 90-day high. "
                "Worth checking whether your top contributors are at "
                "fair value or starting to look stretched."
            ),
            "action": "What's driving my portfolio at this level?",
            "action_type": "navigate_chat",
            "urgency": "normal",
            "data_json": {
                "action_type": "navigate_chat",
                "milestone": "new_high",
                "today_value": today_value,
                "prior_max": prior_max,
            },
        }]

    # Case 2 — drawdown ≥5% from 90-day high
    dd_pct = (today_value / prior_max - 1) * 100  # negative if drawdown
    if dd_pct <= -5.0:
        return [{
            "type": "portfolio_milestone",
            "symbol": None,
            "headline": f"Portfolio {abs(dd_pct):.1f}% off recent high",
            "detail": (
                f"Your portfolio is now ${today_value:,.0f}, {abs(dd_pct):.1f}% "
                f"below its 90-day high of ${prior_max:,.0f}. Open the "
                "stress-test panel to see which holdings are driving the "
                "drawdown and how it compares to the S&P over the same window."
            ),
            "action": "Why is my portfolio down?",
            "action_type": "navigate_chat",
            "urgency": "high",
            "data_json": {
                "action_type": "navigate_chat",
                "milestone": "drawdown",
                "drawdown_pct": dd_pct,
                "today_value": today_value,
                "prior_max": prior_max,
            },
        }]

    # Case 3 — weekly beat/lag vs SPY (7-day return)
    # Need a SPY series; fall back to nothing if SPY pricing missing.
    is_sqlite = eng.dialect.name == "sqlite"
    spy_filter = (
        "mpd.ts >= datetime('now', '-8 days')"
        if is_sqlite
        else "mpd.ts >= now() - interval '8 days'"
    )
    date_col = "DATE(mpd.ts)" if is_sqlite else "mpd.ts::date"
    with eng.connect() as conn:
        spy_rows = conn.execute(
            text(
                f"SELECT {date_col} AS d, close FROM market_price_daily mpd "
                f"WHERE mpd.symbol = 'SPY' AND {spy_filter} ORDER BY d ASC"
            )
        ).all()
    if len(spy_rows) < 2:
        return []
    spy_start = float(dict(spy_rows[0]._mapping)["close"])
    spy_end = float(dict(spy_rows[-1]._mapping)["close"])
    if spy_start <= 0:
        return []
    spy_ret = (spy_end / spy_start - 1) * 100
    # Portfolio 7-day return
    weekly_series = [v for _, v in series[-8:]]
    if len(weekly_series) < 2 or weekly_series[0] <= 0:
        return []
    port_ret = (weekly_series[-1] / weekly_series[0] - 1) * 100
    diff = port_ret - spy_ret
    if abs(diff) < 1.5:
        return []  # not material enough for a weekly milestone
    verb = "outperformed" if diff > 0 else "lagged"
    return [{
        "type": "portfolio_milestone",
        "symbol": None,
        "headline": f"Your portfolio {verb} the S&P by {abs(diff):.1f}% this week",
        "detail": (
            f"Over the last week your portfolio returned {port_ret:+.1f}% "
            f"vs SPY's {spy_ret:+.1f}%. That's a {diff:+.1f}% gap — "
            "open the Performance section to see which holdings drove it."
        ),
        "action": "Which holdings drove this week's performance?",
        "action_type": "navigate_chat",
        "urgency": "normal",
        "data_json": {
            "action_type": "navigate_chat",
            "milestone": "weekly_perf",
            "portfolio_return": port_ret,
            "spy_return": spy_ret,
            "diff": diff,
        },
    }]


def _goal_milestone_hit_insights(eng, user_id: str) -> list[dict]:
    """Surface goal-progress threshold crossings (25%, 50%, 75%, 100%).

    Reads compute_goal_progress and fires when the user has crossed a
    threshold for the first time since the last persisted goal_milestone_hit
    insight (data_json tracks the last threshold per goal).
    """
    try:
        from .investment_goals import compute_goal_progress
        progress = compute_goal_progress(user_id)
    except Exception as exc:
        log.debug("compute_goal_progress failed: %s", exc)
        return []
    if not progress:
        return []

    is_sqlite = eng.dialect.name == "sqlite"
    # Look back 30 days for any prior milestone insights to avoid re-firing
    # on the same threshold.
    ts_filter = (
        "created_at >= datetime('now', '-30 days')"
        if is_sqlite
        else "created_at >= now() - interval '30 days'"
    )
    with eng.connect() as conn:
        prior_rows = conn.execute(
            text(
                f"SELECT data_json FROM user_advisor_insights "
                f"WHERE user_id = :uid AND type = 'goal_milestone_hit' AND {ts_filter}"
            ),
            {"uid": user_id},
        ).all()
    prior_thresholds: dict[str, int] = {}
    for r in prior_rows:
        raw = dict(r._mapping).get("data_json")
        if isinstance(raw, str):
            try:
                d = json.loads(raw)
            except Exception:
                continue
        elif isinstance(raw, dict):
            d = raw
        else:
            continue
        gname = str(d.get("goal_name") or "")
        thr = int(d.get("threshold") or 0)
        if gname and thr > prior_thresholds.get(gname, 0):
            prior_thresholds[gname] = thr

    THRESHOLDS = [100, 75, 50, 25]
    out: list[dict] = []
    for g in progress:
        name = str(g.get("name") or "").strip() or "your goal"
        try:
            pct = float(g.get("pct_progress") or 0)
        except Exception:
            continue
        if pct <= 0:
            continue
        # Find the highest threshold the user has now crossed
        crossed = None
        for t in THRESHOLDS:
            if pct >= t:
                crossed = t
                break
        if crossed is None:
            continue
        # Only fire if user hasn't already received an insight at this
        # threshold for this goal.
        if prior_thresholds.get(name, 0) >= crossed:
            continue
        if crossed == 100:
            headline = f"{name}: target reached 🎉"
            detail = (
                f"You've hit 100% of the {name} target. Now's a good moment "
                "to revisit whether to stretch the goal or shift focus."
            )
        else:
            headline = f"{name}: {crossed}% of target reached"
            detail = (
                f"You've crossed the {crossed}% mark on {name} (currently at "
                f"{pct:.0f}%). Keep the contribution cadence steady to stay "
                "on track."
            )
        out.append({
            "type": "goal_milestone_hit",
            "symbol": None,
            "headline": headline,
            "detail": detail,
            "action": None,
            "action_type": None,
            "urgency": "normal",
            "data_json": {
                "goal_name": name,
                "threshold": crossed,
                "pct_progress": pct,
            },
        })
        if len(out) >= 3:
            break
    return out


def _concentration_drift_insights(eng, user_id: str) -> list[dict]:
    """Surface day-over-day concentration drift on held positions ≥2pp.

    Reads portfolio_xray.compute_portfolio_xray (which caches) for today's
    effective top holdings. Compares against yesterday's snapshot stored
    in the same xray cache table. Fires when a held symbol's effective
    weight moved ≥ 2 percentage points up or down due to price action
    alone.

    Implementation note: rather than building a new snapshot table, we
    leverage market_price_daily to recompute "weight as of yesterday"
    using the same qtys and yesterday's closes. Simpler and avoids state.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    with eng.connect() as conn:
        pos_rows = conn.execute(
            text(
                "SELECT symbol, COALESCE(qty, 0) AS qty "
                "FROM portfolio_positions WHERE user_id = :uid AND qty > 0"
            ),
            {"uid": user_id},
        ).all()
        positions = [(str(r._mapping["symbol"]), float(r._mapping["qty"])) for r in pos_rows]
        if len(positions) < 2:
            return []
        symbols = [s for s, _ in positions]
        in_clause = ",".join(":s_" + str(i) for i in range(len(symbols)))
        params: dict = {}
        for i, s in enumerate(symbols):
            params[f"s_{i}"] = s
        date_col = "DATE(mpd.ts)" if is_sqlite else "mpd.ts::date"
        date_filter = (
            "mpd.ts >= datetime('now', '-7 days')"
            if is_sqlite
            else "mpd.ts >= now() - interval '7 days'"
        )
        rows = conn.execute(
            text(
                f"SELECT mpd.symbol, {date_col} AS d, mpd.close "
                f"FROM market_price_daily mpd "
                f"WHERE mpd.symbol IN ({in_clause}) AND {date_filter} "
                "ORDER BY d DESC"
            ),
            params,
        ).all()

    # Build {symbol: (today_close, prior_close)}
    per_sym: dict[str, list[float]] = {}
    for r in rows:
        d = dict(r._mapping)
        sym = str(d["symbol"])
        try:
            close = float(d["close"])
        except Exception:
            continue
        per_sym.setdefault(sym, []).append(close)

    # Today + yesterday values
    today_total = 0.0
    yesterday_total = 0.0
    today_vals: dict[str, float] = {}
    yesterday_vals: dict[str, float] = {}
    for sym, qty in positions:
        closes = per_sym.get(sym, [])
        if len(closes) < 2:
            continue
        today_vals[sym] = qty * closes[0]
        yesterday_vals[sym] = qty * closes[1]
        today_total += today_vals[sym]
        yesterday_total += yesterday_vals[sym]

    if today_total <= 0 or yesterday_total <= 0:
        return []

    out: list[dict] = []
    drifts: list[tuple[str, float, float, float]] = []  # (sym, today_pct, yesterday_pct, delta_pp)
    for sym in today_vals:
        if sym not in yesterday_vals:
            continue
        today_pct = (today_vals[sym] / today_total) * 100
        yest_pct = (yesterday_vals[sym] / yesterday_total) * 100
        delta_pp = today_pct - yest_pct
        if abs(delta_pp) >= 2.0:
            drifts.append((sym, today_pct, yest_pct, delta_pp))

    drifts.sort(key=lambda t: -abs(t[3]))
    for sym, today_pct, yest_pct, delta_pp in drifts[:2]:
        direction = "grew" if delta_pp > 0 else "shrank"
        out.append({
            "type": "concentration_drift",
            "symbol": sym,
            "headline": (
                f"{sym} weight {direction} to {today_pct:.1f}% "
                f"(was {yest_pct:.1f}%)"
            ),
            "detail": (
                f"{sym}'s share of your portfolio moved {delta_pp:+.1f} "
                "percentage points day-over-day via price action alone — "
                "no trade required. Worth knowing if you're tracking a "
                "concentration ceiling."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "normal",
            "data_json": {
                "action_type": "open_research",
                "today_pct": today_pct,
                "yesterday_pct": yest_pct,
                "delta_pp": delta_pp,
            },
        })
    return out


# ---------------------------------------------------------------------------
# Macro + lightweight pack (Commit D — 2026-05-18)
# ---------------------------------------------------------------------------

_SECTOR_ETF: dict[str, str] = {
    "Technology": "XLK",
    "Healthcare": "XLV",
    "Financial Services": "XLF",
    "Consumer Cyclical": "XLY",
    "Consumer Defensive": "XLP",
    "Industrials": "XLI",
    "Energy": "XLE",
    "Utilities": "XLU",
    "Real Estate": "XLRE",
    "Basic Materials": "XLB",
    "Communication Services": "XLC",
}


def _macro_regime_change_insights(eng, user_id: str) -> list[dict]:
    """Surface macro_regime classification flips (today vs prior persisted).

    Compares the two most-recent rows in macro_regime. Fires only when the
    user has any portfolio_positions (so non-holders don't get macro spam).
    """
    is_sqlite = eng.dialect.name == "sqlite"
    with eng.connect() as conn:
        # Gate on user actually having a portfolio.
        pos = conn.execute(
            text(
                "SELECT 1 FROM portfolio_positions WHERE user_id = :uid AND qty > 0 LIMIT 1"
            ),
            {"uid": user_id},
        ).first()
        if not pos:
            return []
        rows = conn.execute(
            text(
                "SELECT asof_date, regime FROM macro_regime "
                "ORDER BY asof_date DESC LIMIT 2"
            )
        ).all()
    if len(rows) < 2:
        return []
    cur = dict(rows[0]._mapping)
    prev = dict(rows[1]._mapping)
    cur_regime = str(cur.get("regime") or "").strip()
    prev_regime = str(prev.get("regime") or "").strip()
    if not cur_regime or not prev_regime or cur_regime == prev_regime:
        return []
    cur_date = str(cur.get("asof_date") or "")
    return [{
        "type": "macro_regime_change",
        "symbol": None,
        "headline": f"Macro regime shifted to {cur_regime}",
        "detail": (
            f"As of {cur_date} the macro classifier moved the regime from "
            f"{prev_regime} → {cur_regime}. This affects which positions in "
            "your portfolio are running with vs against the tide — open the "
            "macro panel for the underlying indicators."
        ),
        "action": "Explain the new macro regime",
        "action_type": "navigate_chat",
        "urgency": "high",
        "data_json": {
            "action_type": "navigate_chat",
            "regime_from": prev_regime,
            "regime_to": cur_regime,
        },
    }]


def _sector_move_insights(eng, user_id: str) -> list[dict]:
    """Surface ≥2% moves on a sector ETF where the user is overweight (≥5pp).

    Sector overweight is computed from current positions' sector tags
    (joined to whatever sector metadata is available on portfolio_positions
    or its enrichment view). Sector daily return uses XLK/XLF/etc. close
    yesterday vs close two days ago in market_price_daily.
    """
    is_sqlite = eng.dialect.name == "sqlite"
    # Approximate S&P 500 sector weights (matches the AnalysisTerminal map).
    SP500_SECTORS: dict[str, float] = {
        "Technology": 32, "Healthcare": 12, "Financial Services": 13,
        "Consumer Cyclical": 10, "Communication Services": 9, "Industrials": 8,
        "Consumer Defensive": 6, "Energy": 4, "Utilities": 2,
        "Real Estate": 2, "Basic Materials": 2,
    }
    # Pull user sector weights via portfolio_xray (cached). Skip if any error.
    try:
        from .portfolio_xray import compute_portfolio_xray
        xray = compute_portfolio_xray(user_id, region="us")
    except Exception as exc:
        log.debug("sector_move: xray fetch failed: %s", exc)
        return []
    sector_weights = (xray or {}).get("sector_weights") or {}
    if not sector_weights:
        return []
    # Identify overweighted sectors (≥ 5pp above S&P weight).
    overweights: list[tuple[str, float]] = []
    for sector, weight in sector_weights.items():
        try:
            w = float(weight)
        except Exception:
            continue
        sp = float(SP500_SECTORS.get(sector, 0))
        if w - sp >= 5.0:
            overweights.append((sector, w - sp))
    if not overweights:
        return []
    overweights.sort(key=lambda t: -t[1])

    # For each overweight sector, look up the sector ETF's daily move.
    is_sqlite = eng.dialect.name == "sqlite"
    date_filter = (
        "mpd.ts >= datetime('now', '-7 days')"
        if is_sqlite
        else "mpd.ts >= now() - interval '7 days'"
    )
    out: list[dict] = []
    with eng.connect() as conn:
        for sector, overweight_pp in overweights[:5]:
            etf = _SECTOR_ETF.get(sector)
            if not etf:
                continue
            rows = conn.execute(
                text(
                    f"SELECT close FROM market_price_daily mpd "
                    f"WHERE mpd.symbol = :sym AND {date_filter} "
                    "ORDER BY ts DESC LIMIT 2"
                ),
                {"sym": etf},
            ).all()
            if len(rows) < 2:
                continue
            try:
                cur_close = float(dict(rows[0]._mapping)["close"])
                prev_close = float(dict(rows[1]._mapping)["close"])
            except Exception:
                continue
            if prev_close <= 0:
                continue
            pct = (cur_close - prev_close) / prev_close * 100.0
            if abs(pct) < 2.0:
                continue
            urgency = "high" if abs(pct) >= 4.0 else "normal"
            direction = "up" if pct > 0 else "down"
            out.append({
                "type": "sector_move",
                "symbol": etf,
                "headline": (
                    f"{sector} sector {direction} {abs(pct):.1f}% today — "
                    f"you're +{overweight_pp:.0f}pp overweight"
                ),
                "detail": (
                    f"{etf} ({sector}) closed at ${cur_close:.2f} vs "
                    f"${prev_close:.2f} the prior session ({pct:+.1f}%). "
                    f"Your portfolio is {overweight_pp:.0f} percentage points "
                    f"above the S&P weight in {sector}, so this move shows "
                    "up amplified in your performance today."
                ),
                "action": etf,
                "action_type": "open_research",
                "urgency": urgency,
                "data_json": {
                    "action_type": "open_research",
                    "sector": sector,
                    "etf": etf,
                    "pct_change": pct,
                    "overweight_pp": overweight_pp,
                },
            })
            if len(out) >= 2:
                break
    return out


def _fifty_two_week_extreme_insights(eng, user_id: str) -> list[dict]:
    """Surface held positions touching a new 52-week high/low (within 0.5%)."""
    is_sqlite = eng.dialect.name == "sqlite"
    with eng.connect() as conn:
        sym_rows = conn.execute(
            text(
                "SELECT symbol FROM portfolio_positions "
                "WHERE user_id = :uid AND qty > 0 "
                "ORDER BY COALESCE(mkt_value, 0) DESC LIMIT 25"
            ),
            {"uid": user_id},
        ).all()
        symbols = [str(dict(r._mapping)["symbol"]) for r in sym_rows]
        if not symbols:
            return []

        out: list[dict] = []
        for sym in symbols:
            # Fetch last 365 days of daily closes.
            date_filter = (
                "ts >= datetime('now', '-365 days')"
                if is_sqlite
                else "ts >= now() - interval '365 days'"
            )
            rows = conn.execute(
                text(
                    f"SELECT close FROM market_price_daily "
                    f"WHERE symbol = :sym AND {date_filter} "
                    "ORDER BY ts ASC"
                ),
                {"sym": sym},
            ).all()
            closes = []
            for r in rows:
                try:
                    closes.append(float(dict(r._mapping)["close"]))
                except Exception:
                    pass
            if len(closes) < 60:
                continue  # not enough history
            today_close = closes[-1]
            hi = max(closes[:-1]) if len(closes) > 1 else None
            lo = min(closes[:-1]) if len(closes) > 1 else None
            if hi and today_close >= hi * 0.995 and today_close > hi:
                out.append({
                    "type": "fifty_two_week_extreme",
                    "symbol": sym,
                    "headline": f"{sym}: new 52-week high",
                    "detail": (
                        f"{sym} closed at ${today_close:.2f}, above its prior "
                        f"52-week high of ${hi:.2f}. New-high prints often "
                        "coincide with momentum + earnings revisions — worth "
                        "checking whether the run is supported by fundamentals."
                    ),
                    "action": sym,
                    "action_type": "open_research",
                    "urgency": "normal",
                    "data_json": {
                        "action_type": "open_research",
                        "extreme": "high",
                        "close": today_close,
                        "prior_extreme": hi,
                    },
                })
            elif lo and today_close <= lo * 1.005 and today_close < lo:
                out.append({
                    "type": "fifty_two_week_extreme",
                    "symbol": sym,
                    "headline": f"{sym}: new 52-week low",
                    "detail": (
                        f"{sym} closed at ${today_close:.2f}, below its prior "
                        f"52-week low of ${lo:.2f}. New-low prints warrant "
                        "rechecking the thesis — open the research card to "
                        "see what the LA's analysis flags."
                    ),
                    "action": sym,
                    "action_type": "open_research",
                    "urgency": "normal",
                    "data_json": {
                        "action_type": "open_research",
                        "extreme": "low",
                        "close": today_close,
                        "prior_extreme": lo,
                    },
                })
            if len(out) >= 3:
                break
        return out


def _splits_corp_action_insights(eng, user_id: str) -> list[dict]:
    """Surface upcoming or recent stock splits on held positions (+/- 7d)."""
    is_sqlite = eng.dialect.name == "sqlite"
    if is_sqlite:
        date_filter = (
            "s.ex_date BETWEEN date('now', '-1 day') AND date('now', '+7 days')"
        )
    else:
        date_filter = (
            "s.ex_date BETWEEN CURRENT_DATE - interval '1 day' "
            "AND CURRENT_DATE + interval '7 days'"
        )
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT s.symbol, s.ex_date, s.numerator, s.denominator
                FROM stock_splits s
                JOIN portfolio_positions p ON p.symbol = s.symbol AND p.user_id = :uid
                WHERE {date_filter}
                  AND COALESCE(p.qty, 0) <> 0
                ORDER BY s.ex_date ASC
                LIMIT 3
                """
            ),
            {"uid": user_id},
        ).all()

    out: list[dict] = []
    for r in rows:
        d = dict(r._mapping)
        sym = str(d.get("symbol", "") or "")
        ex_date = str(d.get("ex_date") or "")
        num = int(d.get("numerator") or 1)
        den = int(d.get("denominator") or 1)
        ratio = f"{num}-for-{den}"
        out.append({
            "type": "splits_corp_action",
            "symbol": sym,
            "headline": f"{sym}: {ratio} split effective {ex_date}",
            "detail": (
                f"A {ratio} stock split for {sym} is effective {ex_date}. "
                "Position quantity and cost basis adjust automatically once "
                "the split clears."
            ),
            "action": sym,
            "action_type": "open_research",
            "urgency": "normal",
            "data_json": {
                "action_type": "open_research",
                "ratio": ratio,
                "ex_date": ex_date,
            },
        })
    return out


def _persist_insights(eng, user_id: str, insights: list[dict]) -> None:
    """Persist insights into user_advisor_insights, deduping on (user_id,
    insight_date, type, symbol).

    The intraday refresh job runs 3x daily and re-builds up to 12 insights
    per user per run. Without dedupe each run blindly appended a fresh
    row for every emitted item — by end-of-day a user could see 3-4
    copies of the same earnings beat / news event / accounting flag
    cluttering the feed. This pre-checks existing rows for today and
    only INSERTs tuples that don't already exist.

    A symbol-less insight (NULL symbol) is keyed on (user_id, date, type)
    alone — at most one of each portfolio-wide type per day.
    """
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    cooldown_since = (now - timedelta(days=INSIGHT_REEMIT_COOLDOWN_DAYS)).strftime("%Y-%m-%d")
    is_sqlite = eng.dialect.name == "sqlite"
    dismissed_default = "0" if is_sqlite else "false"

    with eng.begin() as conn:
        # Same-day (type, symbol) tuples — the original per-run dedup. One
        # round-trip + N inserts.
        today_rows = conn.execute(
            text(
                "SELECT type, COALESCE(symbol, '') AS sym FROM user_advisor_insights "
                "WHERE user_id = :user_id AND insight_date = :insight_date"
            ),
            {"user_id": user_id, "insight_date": today},
        ).all()
        existing_today: set[tuple[str, str]] = {
            (str(r._mapping["type"]), str(r._mapping["sym"] or ""))
            for r in today_rows
        }

        # Cross-day cooldown — identical (type, symbol, headline) within the
        # window. Stops a still-true state insight from re-emitting a fresh row
        # every day and flooding the 7-day feed/digest.
        window_rows = conn.execute(
            text(
                "SELECT type, COALESCE(symbol, '') AS sym, COALESCE(headline, '') AS hl "
                "FROM user_advisor_insights "
                "WHERE user_id = :user_id AND insight_date >= :since"
            ),
            {"user_id": user_id, "since": cooldown_since},
        ).all()
        existing_window: set[tuple[str, str, str]] = {
            (str(r._mapping["type"]), str(r._mapping["sym"] or ""), str(r._mapping["hl"] or ""))
            for r in window_rows
        }

        for ins in insights:
            t = str(ins.get("type", "general"))
            sym = str(ins.get("symbol") or "")
            hl = str(ins.get("headline") or "")
            if (t, sym) in existing_today:
                continue  # already persisted today; skip the duplicate
            if t not in _EPHEMERAL_INSIGHT_TYPES and (t, sym, hl) in existing_window:
                continue  # identical insight emitted within the cooldown window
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
                    "type": t,
                    "symbol": ins.get("symbol"),
                    "headline": ins.get("headline", ""),
                    "detail": ins.get("detail"),
                    "action": ins.get("action"),
                    "urgency": ins.get("urgency", "normal"),
                    "data_json": data_json,
                },
            )
            existing_today.add((t, sym))
            existing_window.add((t, sym, hl))
