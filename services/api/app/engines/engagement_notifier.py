"""engagement_notifier — the single guard-railed chokepoint that turns
detected material events into user-facing notifications.

Trust-based engagement (2026-06-14). Dawo detects material events
(earnings, ≥10% moves, new filings, estimate revisions, rating changes,
news) every hour, but historically re-analysed silently and never told
the user. This module is the ONE place that decides whether an event is
worth interrupting a user for — so the policy (who, how often, how
framed) is auditable in a single file rather than scattered across the
triggers/scheduler/delivery code.

Design principles (all enforced here, not downstream):
  - **Your world only.** A user is notified about a symbol only if they
    HOLD it (portfolio_positions) or WATCH it (watchlist_items). Never
    universe-wide.
  - **Rare by construction.** Hard cap of `EVENT_NOTIFY_MAX_PER_WEEK`
    involuntary notifications per user per rolling 7 days. Many weeks
    will be zero — that is the correct, healthy outcome.
  - **No double-tap.** Per-symbol dedup window (`EVENT_NOTIFY_DEDUP_HOURS`)
    so an ongoing move doesn't re-notify.
  - **Thesis-aware prioritisation.** When more symbols trigger than the
    weekly budget allows, the ones whose thesis is already `threatened`
    or on `watch` (via `thesis_health.compute_thesis_health`) win the
    slots — the highest-signal events surface first.
  - **Signal, not noise.** Bodies are information-only: no prices, no
    %/$ figures, no ▲▼, no urgency words, no buy/sell. Each carries a
    `no_action_needed` flag the UI can surface.

Ships dark behind `EVENT_NOTIFY_ENABLED` (default off) so volume can be
dogfooded before any user sees it. Engine pattern: returns
`{"ok": bool, ...}`, never raises.
"""

from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import bindparam, text

from ..db import get_engine
from . import notifications as _notif

log = logging.getLogger(__name__)

# ── Tunables (env, safe defaults; default OFF) ────────────────────────
EVENT_NOTIFY_ENABLED = os.getenv("EVENT_NOTIFY_ENABLED", "0").lower() in ("1", "true", "yes")
EVENT_NOTIFY_MAX_PER_WEEK = int(os.getenv("EVENT_NOTIFY_MAX_PER_WEEK", "2"))
EVENT_NOTIFY_DEDUP_HOURS = int(os.getenv("EVENT_NOTIFY_DEDUP_HOURS", "48"))

MATERIAL_KIND = "material_event"

# Event-type → plain-English phrase (no prices, no direction, no advice).
_EVENT_PHRASE = {
    "earnings": "reported earnings",
    "new_filing": "filed a new SEC report",
    "rating_change": "had an analyst rating change",
    "estimate_revision": "had estimate revisions",
    "price_move": "moved sharply",
    "news_event": "is in the news",
}
# Short noun for the headline.
_EVENT_NOUN = {
    "earnings": "Earnings",
    "new_filing": "New filing",
    "rating_change": "Rating change",
    "estimate_revision": "Estimate revision",
    "price_move": "Big move",
    "news_event": "In the news",
}
# Display priority when a symbol triggers several event types at once
# (most thesis-moving first).
_EVENT_ORDER = ["earnings", "new_filing", "rating_change", "estimate_revision", "price_move", "news_event"]

# thesis_health status → notification priority (lower = surfaces first)
# and whether the user likely needs to act.
_STATUS_RANK = {"threatened": 0, "watch": 1, "on_track": 2, "playing_out": 2}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _phrase_for(events: set[str]) -> str:
    """Join up to two event phrases into one neutral clause."""
    ordered = [e for e in _EVENT_ORDER if e in events]
    phrases = [_EVENT_PHRASE[e] for e in ordered[:2] if e in _EVENT_PHRASE]
    if not phrases:
        return "had a material update"
    if len(phrases) == 1:
        return phrases[0]
    return f"{phrases[0]} and {phrases[1]}"


def _headline(symbol: str, events: set[str]) -> str:
    ordered = [e for e in _EVENT_ORDER if e in events]
    noun = _EVENT_NOUN.get(ordered[0], "Update") if ordered else "Update"
    return f"{symbol} — {noun}"


def _body(symbol: str, events: set[str], status: str | None) -> str:
    """Honest, advice-free framing. The event already fired; the verdict
    may not have been re-run yet (cost-gated), so we say 're-checking',
    never 'buy/sell' and never a price."""
    phrase = _phrase_for(events)
    if status == "threatened":
        return (
            f"{symbol} {phrase}. Dawo had already flagged this thesis as at risk "
            f"— worth a review."
        )
    if status == "watch":
        return f"{symbol} {phrase}. Dawo is watching this thesis — worth a look."
    # on_track / playing_out / unknown → neutral re-check framing.
    return (
        f"{symbol} {phrase} — Dawo is re-checking your thesis. It looked on track "
        f"as of the last review."
    )


def _build_payload(symbol: str, events: set[str], status: str | None) -> dict:
    return {
        "symbol": symbol,
        "events": [e for e in _EVENT_ORDER if e in events],
        "thesis_status": status,
        "headline": _headline(symbol, events),
        "body": _body(symbol, events, status),
        "action_hint": "Review research",
        # on_track/playing_out → nothing to do; the UI surfaces this so a
        # heads-up never reads as a call to trade.
        "no_action_needed": status in (None, "on_track", "playing_out"),
    }


def _symbols_from_triggers(triggers: dict) -> dict[str, set[str]]:
    """Flatten {event_type: [symbols]} → {symbol: {event_types}}."""
    sym_events: dict[str, set[str]] = defaultdict(set)
    for etype, syms in (triggers or {}).items():
        if not syms:
            continue
        for s in syms:
            if s:
                sym_events[str(s).strip().upper()].add(etype)
    return sym_events


def _filter_ipos(symbols: list[str], region: str) -> list[str]:
    """Exclude active IPOs — they're handled by the IPO analyst and would
    be noise here (mirrors reanalysis_triggers' own IPO exclusion)."""
    try:
        from .analysis_eligibility import _is_ipo_symbol
        return [s for s in symbols if not _is_ipo_symbol(s, region)]
    except Exception as e:
        log.debug("engagement_notifier: IPO filter skipped: %s", e)
        return symbols


def _users_for_symbols(conn, symbols: list[str], region: str) -> dict[str, set[str]]:
    """Map each triggered symbol to the users who hold or watch it.

    Returns {user_id: {symbols}}. Cross-dialect via an expanding bindparam.
    """
    user_syms: dict[str, set[str]] = defaultdict(set)
    if not symbols:
        return user_syms

    # Holdings (account-based; no region column).
    try:
        stmt = text(
            "SELECT DISTINCT user_id, symbol FROM portfolio_positions "
            "WHERE symbol IN :syms AND user_id IS NOT NULL AND COALESCE(qty, 0) <> 0"
        ).bindparams(bindparam("syms", expanding=True))
        for uid, sym in conn.execute(stmt, {"syms": symbols}).fetchall():
            if uid:
                user_syms[str(uid)].add(str(sym).upper())
    except Exception as e:
        log.warning("engagement_notifier: holdings lookup failed: %s", e)

    # Watchlist (region-scoped).
    try:
        stmt = text(
            "SELECT DISTINCT user_id, symbol FROM watchlist_items "
            "WHERE symbol IN :syms AND region = :reg AND user_id IS NOT NULL"
        ).bindparams(bindparam("syms", expanding=True))
        for uid, sym in conn.execute(stmt, {"syms": symbols, "reg": region}).fetchall():
            if uid:
                user_syms[str(uid)].add(str(sym).upper())
    except Exception as e:
        log.debug("engagement_notifier: watchlist lookup failed: %s", e)

    # 2026-07-30 — demo sessions hold the seeded sample portfolio, so without
    # this every triggered symbol fanned out to hundreds of ephemeral UUIDs
    # that no person will ever read a notification for.
    try:
        from ..core.demo_users import is_demo_user
        for uid in [u for u in user_syms if is_demo_user(u)]:
            user_syms.pop(uid, None)
    except Exception as e:
        log.debug("engagement_notifier: demo filter skipped: %s", e)

    return user_syms


def _recent_material(conn, user_id: str) -> tuple[int, dict[str, datetime]]:
    """Return (count in last 7d, {symbol: most_recent_ts within dedup window}).

    One read powers both the weekly cap and the per-symbol dedup.
    """
    week_cut = (_now() - timedelta(days=7)).isoformat()
    rows = conn.execute(
        text(
            "SELECT payload_json, created_at FROM user_notifications "
            "WHERE user_id = :uid AND kind = :kind "
            "AND dismissed_at IS NULL AND created_at >= :cut "
            "ORDER BY created_at DESC"
        ),
        {"uid": user_id, "kind": MATERIAL_KIND, "cut": week_cut},
    ).fetchall()

    week_count = len(rows)
    dedup_cut = _now() - timedelta(hours=EVENT_NOTIFY_DEDUP_HOURS)
    recent_syms: dict[str, datetime] = {}
    for payload_raw, created_at in rows:
        ts = _parse_ts(created_at)
        if ts is None or ts < dedup_cut:
            continue
        sym = _payload_symbol(payload_raw)
        if sym and sym not in recent_syms:
            recent_syms[sym] = ts
    return week_count, recent_syms


def _payload_symbol(payload_raw) -> str | None:
    if not payload_raw:
        return None
    try:
        p = json.loads(payload_raw) if isinstance(payload_raw, str) else payload_raw
        if isinstance(p, dict):
            s = p.get("symbol")
            return str(s).upper() if s else None
    except Exception:
        return None
    return None


def _parse_ts(v) -> datetime | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def maybe_notify_material_events(triggers: dict, region: str = "us") -> dict:
    """Fan detected material events out to the users who hold/watch the
    affected symbols, within the trust guardrails.

    `triggers` is reanalysis_triggers' `{event_type: [symbols]}` map.
    Returns {"ok": bool, "notified": int, "users": int}. Never raises.
    """
    if not EVENT_NOTIFY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "disabled"}

    try:
        sym_events = _symbols_from_triggers(triggers)
        if not sym_events:
            return {"ok": True, "notified": 0, "users": 0}

        symbols = _filter_ipos(sorted(sym_events.keys()), region)
        if not symbols:
            return {"ok": True, "notified": 0, "users": 0}

        eng = get_engine()
        with eng.connect() as conn:
            user_syms = _users_for_symbols(conn, symbols, region)
            if not user_syms:
                return {"ok": True, "notified": 0, "users": 0}

            notified = 0
            for user_id, held in user_syms.items():
                try:
                    n = _notify_one_user(conn, user_id, held, sym_events)
                    notified += n
                except Exception as e:
                    log.warning("engagement_notifier: user %s failed: %s", user_id, e)

        log.info(
            "engagement_notifier: notified=%d across %d users (cap=%d/wk)",
            notified, len(user_syms), EVENT_NOTIFY_MAX_PER_WEEK,
        )
        return {"ok": True, "notified": notified, "users": len(user_syms)}
    except Exception as e:
        log.exception("engagement_notifier.maybe_notify_material_events failed: %s", e)
        return {"ok": False, "error": str(e)}


def _notify_one_user(conn, user_id: str, held: set[str], sym_events: dict[str, set[str]]) -> int:
    """Decide + emit notifications for one user. Returns count emitted."""
    week_count, recent_syms = _recent_material(conn, user_id)
    slots = EVENT_NOTIFY_MAX_PER_WEEK - week_count
    if slots <= 0:
        return 0  # at the weekly cap — stay quiet.

    # Drop symbols we've already notified about inside the dedup window.
    fresh = sorted(s for s in held if s not in recent_syms)
    if not fresh:
        return 0

    # Thesis-aware prioritisation: threatened/watch theses surface first.
    status_by_sym: dict[str, str | None] = {}
    try:
        from .thesis_health import compute_thesis_health
        for h in compute_thesis_health(user_id, fresh):
            sym = str(h.get("symbol", "")).upper()
            if sym:
                status_by_sym[sym] = h.get("status")
    except Exception as e:
        log.debug("engagement_notifier: thesis_health unavailable: %s", e)

    def _rank(sym: str) -> tuple:
        status = status_by_sym.get(sym)
        # (thesis priority, earliest event type index, symbol) → deterministic.
        ev_idx = min(
            (_EVENT_ORDER.index(e) for e in sym_events.get(sym, set()) if e in _EVENT_ORDER),
            default=len(_EVENT_ORDER),
        )
        return (_STATUS_RANK.get(status, 2), ev_idx, sym)

    chosen = sorted(fresh, key=_rank)[:slots]

    emitted = 0
    for sym in chosen:
        payload = _build_payload(sym, sym_events.get(sym, set()), status_by_sym.get(sym))
        res = _notif.enqueue(user_id, MATERIAL_KIND, payload)
        if res.get("ok") and not res.get("skipped"):
            emitted += 1
    return emitted
