"""digest_email — daily Updates digest email (2026-05-18, C3).

Picks the top 3 unviewed, non-dismissed insights for each opt-in user and
sends a compact HTML digest via Resend. Skips users whose top picks have
all been viewed (suppression rule: if you already saw it in-app, you don't
get an email about it).

Flow:
1. `pick_top_insights_for_digest(user_id, limit=3)` reads
   user_advisor_insights, applies the same urgency × type-priority ordering
   the in-app feed uses, filters viewed_at IS NULL.
2. `render_digest_html(insights)` builds a compact HTML body.
3. `send_user_digest(user_id, email)` ties them together + calls
   email_sender._send.
4. `job_send_daily_digest` (in workers/scheduler.py) iterates active opt-in
   users at 12:00 UTC.

Env flags:
- DIGEST_EMAIL_ENABLED — kill switch (default "0", flip to "1" to send live)
- APP_BASE_URL — already used by email_sender; CTA deep-links to
  {APP_BASE_URL}/#updates

Reuses `email_sender._send` for delivery (List-Unsubscribe header,
CAN-SPAM footer, opt-out check all already wired).
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine
from . import email_sender
from .email_sender import APP_BASE_URL, _send, _email_footer, is_email_opted_out

log = logging.getLogger(__name__)

DIGEST_EMAIL_ENABLED = os.getenv("DIGEST_EMAIL_ENABLED", "0").lower() in ("1", "true", "yes")
DIGEST_LIMIT = int(os.getenv("DIGEST_EMAIL_LIMIT", "3"))
DIGEST_SEND_PACING_MS = int(os.getenv("DIGEST_EMAIL_PACING_MS", "200"))

# Same priority order as advisor_insights._build_insights so the digest
# matches what the user would see in the Updates feed.
_URGENCY_RANK = {"high": 0, "normal": 1, "low": 2}
_TYPE_PRIORITY = {
    "forensic_flag": 0, "big_price_move": 1, "earnings_beat_miss": 2,
    "rating_change": 10, "estimate_revision": 11, "material_event": 12,
    "thesis_updated": 13, "conviction_change": 14, "portfolio_pulse": 15,
    "news_sentiment": 20, "earnings_upcoming": 21, "market_context": 22,
    "goal_behind": 23, "goal_on_track": 24, "action_reminder": 25,
    "portfolio_all_clear": 26,
}


def pick_top_insights_for_digest(user_id: str, limit: int = DIGEST_LIMIT) -> list[dict]:
    """Return up to `limit` unviewed insights for the user, sorted by priority.

    Source: today's `user_advisor_insights` rows where dismissed=false and
    viewed_at IS NULL. Sorted by urgency then type priority.
    """
    eng = get_engine()
    # Weekly digest → look back 7 days so a Monday email captures the week.
    since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    is_sqlite = eng.dialect.name == "sqlite"
    dismissed_expr = "dismissed = 0" if is_sqlite else "dismissed = false"
    try:
        with eng.connect() as conn:
            rows = conn.execute(text(
                f"""
                SELECT id, type, symbol, headline, detail, urgency, data_json
                FROM user_advisor_insights
                WHERE user_id = :uid
                  AND insight_date >= :since
                  AND {dismissed_expr}
                  AND viewed_at IS NULL
                """
            ), {"uid": user_id, "since": since}).all()
    except Exception as exc:
        log.warning("digest_email: pick query failed for %s: %s", user_id, exc)
        return []

    items: list[dict] = []
    for r in rows:
        d = dict(r._mapping)
        if isinstance(d.get("data_json"), str):
            try:
                d["data_json"] = json.loads(d["data_json"])
            except Exception:
                d["data_json"] = {}
        items.append(d)

    items.sort(key=lambda i: (
        _URGENCY_RANK.get(str(i.get("urgency", "normal")), 1),
        _TYPE_PRIORITY.get(str(i.get("type", "")), 99),
    ))
    # Dedup so the "N updates" are N DISTINCT things: keep only the top-ranked
    # insight per symbol (portfolio-level / symbol-less items are keyed by type
    # so unrelated ones aren't collapsed). Prevents e.g. "NVDA forensic flag" ×3.
    seen: set[str] = set()
    deduped: list[dict] = []
    for i in items:
        key = str(i.get("symbol") or "").upper() or f"_type:{i.get('type')}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(i)
    return deduped[:limit]


def _esc(s) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _render_narrative_html(n: dict) -> str:
    """Render the Analyst's Note as prose HTML for the email body — the same
    object the Today surface renders, here as a written note (lede →
    portfolio read → what stands out → worth a look → what we're watching).
    """
    label = ('<div style="font-size:0.7rem;font-weight:700;letter-spacing:0.08em;'
             'text-transform:uppercase;color:#8899a6;margin:18px 0 8px;">{}</div>')
    p_lead = '<p style="font-size:1rem;font-weight:600;color:#e8eaed;line-height:1.5;margin:0 0 12px;">{}</p>'
    p_body = '<p style="font-size:0.9rem;color:#b8c0c8;line-height:1.6;margin:0 0 10px;">{}</p>'
    sym = '<span style="font-weight:700;color:#e8eaed;">{} </span>'
    parts: list[str] = []
    if n.get("market_take"):
        parts.append(p_lead.format(_esc(n["market_take"])))
    market_news = n.get("market_news") or []
    if market_news:
        parts.append(label.format("What&#39;s moving markets"))
        for m in market_news:
            head = _esc(m.get("headline"))
            parts.append(p_body.format(f"{sym.format(head)}{_esc(m.get('analysis'))}"))
    if n.get("portfolio_read"):
        parts.append(p_body.format(_esc(n["portfolio_read"])))
    stock_notes = n.get("stock_notes") or []
    if stock_notes:
        parts.append(label.format("What stands out"))
        for s in stock_notes:
            pill = sym.format(_esc(s.get("symbol"))) if s.get("symbol") else ""
            parts.append(p_body.format(pill + _esc(s.get("body"))))
    pitch = n.get("idea_pitch")
    if pitch and pitch.get("body"):
        parts.append(label.format("Worth a look"))
        pill = sym.format(_esc(pitch.get("symbol"))) if pitch.get("symbol") else ""
        parts.append(p_body.format(pill + _esc(pitch.get("body"))))
    watch = n.get("watch_items") or []
    if watch:
        parts.append(label.format("What we&#39;re watching"))
        for w in watch:
            pill = sym.format(_esc(w.get("symbol"))) if w.get("symbol") else ""
            parts.append(p_body.format(pill + _esc(w.get("body"))))
    return f'<div style="padding:4px 16px 8px;">{"".join(parts)}</div>'


def render_digest_html(insights: list[dict], updates_url: str, narrative: dict | None = None) -> str:
    """Render the digest body.

    When `narrative` (the Analyst's Note) is present the email leads with the
    written note and the top-N insights become an "Also flagged" appendix
    below it. Without a narrative it falls back to the original compact list.
    """
    rows: list[str] = []
    for ins in insights:
        symbol = (ins.get("symbol") or "").strip()
        sym_pill = (
            f'<span style="display:inline-block;padding:2px 8px;margin-right:8px;'
            f'background:rgba(26,143,212,0.12);border:1px solid rgba(26,143,212,0.3);'
            f'color:#1A8FD4;border-radius:6px;font-size:0.78rem;font-weight:600;'
            f'letter-spacing:0.04em;">{symbol}</span>'
            if symbol else ""
        )
        urgency = str(ins.get("urgency", "normal"))
        urgency_color = "#ef4444" if urgency == "high" else "#8899a6"
        urgency_dot = (
            f'<span style="display:inline-block;width:8px;height:8px;border-radius:50%;'
            f'background:{urgency_color};margin-right:8px;"></span>'
        )
        headline = (ins.get("headline") or "").strip()
        detail = (ins.get("detail") or "").strip()
        if len(detail) > 250:
            detail = detail[:247] + "…"
        rows.append(
            f"""
            <tr><td style="padding:14px 16px;border-bottom:1px solid rgba(255,255,255,0.06);">
              <div style="margin-bottom:6px;">{urgency_dot}{sym_pill}
                <span style="font-weight:600;color:#e8eaed;">{headline}</span>
              </div>
              <div style="font-size:0.86rem;color:#8899a6;line-height:1.5;">{detail}</div>
            </td></tr>
            """
        )

    if narrative:
        kicker = "Dawo · Your brief"
        title = _esc(narrative.get("headline") or "Your portfolio brief")
        narrative_html = _render_narrative_html(narrative)
        # Insight rows (if any) become the evidence appendix below the note.
        appendix = (
            f"""
            <div style="font-size:0.7rem;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#8899a6;padding:8px 16px 0;">Also flagged</div>
            <table cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;margin-top:4px;">
              {''.join(rows)}
            </table>
            """
            if rows else ""
        )
        content = f"{narrative_html}{appendix}"
    else:
        kicker = "Dawo · Today"
        title = f"{len(insights)} update{'s' if len(insights) != 1 else ''} worth a look"
        content = f"""
        <table cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;margin-top:8px;">
          {''.join(rows)}
        </table>
        """

    body = f"""
    <div style="background:#0a0b0d;color:#e8eaed;padding:24px 16px;font-family:-apple-system,'Segoe UI',sans-serif;">
      <div style="max-width:560px;margin:0 auto;background:#12141a;border:1px solid rgba(255,255,255,0.08);border-radius:12px;overflow:hidden;">
        <div style="padding:20px 16px 8px;">
          <div style="font-size:0.7rem;font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:#1A8FD4;">{kicker}</div>
          <h1 style="margin:6px 0 0;font-size:1.25rem;font-weight:700;color:#e8eaed;">
            {title}
          </h1>
        </div>
        {content}
        <div style="padding:20px 16px;text-align:center;">
          <a href="{updates_url}" style="display:inline-block;background:#1A8FD4;color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:600;font-size:0.86rem;">
            See your full brief →
          </a>
        </div>
        <div style="padding:0 16px 16px;text-align:center;">
          <div style="font-size:0.72rem;color:#8899a6;line-height:1.5;">
            Research output · not personalized investment advice. Outputs depend on the data and assumptions visible to you.
          </div>
        </div>
      </div>
    </div>
    """
    return body


def send_user_digest(user_id: str, email: str) -> dict:
    """Send a digest email to a single user. Returns {ok, sent, count}."""
    if not DIGEST_EMAIL_ENABLED:
        return {"ok": True, "sent": False, "reason": "feature_disabled"}
    if not email:
        return {"ok": True, "sent": False, "reason": "no_email"}
    if is_email_opted_out(email):
        return {"ok": True, "sent": False, "reason": "opted_out"}
    insights = pick_top_insights_for_digest(user_id)

    # The Analyst's Note — when synthesis is on, lead the email with the same
    # written note the Today surface shows (reuse the persisted row; author one
    # if none exists yet). Same object, two renderers.
    narrative = None
    try:
        from .brief_synthesis import (BRIEF_SYNTHESIS_ENABLED,
                                       generate_analyst_note, get_persisted_note)
        if BRIEF_SYNTHESIS_ENABLED:
            narrative = get_persisted_note(user_id)
            if not narrative:
                res = generate_analyst_note(user_id)
                narrative = res.get("narrative") if res.get("ok") else None
    except Exception as e:
        log.warning("digest_email: narrative fetch failed (non-blocking): %s", e)
        narrative = None

    if not insights and not narrative:
        # Suppression rule: nothing material AND no note → no email.
        return {"ok": True, "sent": False, "reason": "no_fresh_insights"}

    updates_url = f"{APP_BASE_URL}/#updates"
    if narrative and narrative.get("headline"):
        subject = f"Dawo · {narrative['headline']}"
    else:
        subject = f"Dawo · {len(insights)} update{'s' if len(insights) != 1 else ''} worth looking at"
    body = render_digest_html(insights, updates_url, narrative=narrative)
    iso_week = datetime.now(timezone.utc).strftime("%G-W%V")
    sent_ok = _send(email, subject, body, email_type="digest", dedup_key=f"digest:{iso_week}")
    return {"ok": True, "sent": sent_ok, "count": len(insights), "had_narrative": bool(narrative)}


def sync_user_emails(per_page: int = 1000, max_pages: int = 50) -> dict:
    """Backfill app_users.email from Supabase auth (the source of truth).

    app_users rows are created from portfolio_positions with a NULL email
    ("filled on next login via JWT") and most never get one — so the digest's
    `au.email IS NOT NULL` filter excludes ~95% of real users. Pull emails from
    the Supabase Admin API and populate app_users.email where missing.

    app_users.id == the Supabase auth user id. Best-effort; never raises.
    """
    url = (settings.SUPABASE_URL or "").rstrip("/")
    key = settings.SUPABASE_SERVICE_ROLE_KEY
    if not url or not key:
        return {"ok": False, "reason": "supabase_admin_not_configured"}
    import requests
    headers = {"Authorization": f"Bearer {key}", "apikey": key}
    seen, updated = 0, 0
    try:
        eng = get_engine()
        for page in range(1, max_pages + 1):
            resp = requests.get(
                f"{url}/auth/v1/admin/users", headers=headers,
                params={"page": page, "per_page": per_page}, timeout=20,
            )
            if resp.status_code != 200:
                log.warning("sync_user_emails: admin/users HTTP %s: %s", resp.status_code, resp.text[:200])
                break
            data = resp.json()
            users = data.get("users", []) if isinstance(data, dict) else (data or [])
            if not users:
                break
            with eng.connect() as conn:
                for u in users:
                    uid = u.get("id")
                    em = (u.get("email") or "").strip()
                    seen += 1
                    if not uid or not em:
                        continue
                    res = conn.execute(text(
                        "UPDATE app_users SET email = :em "
                        "WHERE CAST(id AS TEXT) = :uid AND (email IS NULL OR email = '')"
                    ), {"em": em, "uid": str(uid)})
                    updated += (res.rowcount or 0)
                conn.commit()
            if len(users) < per_page:
                break
        log.info("sync_user_emails: seen=%d updated=%d", seen, updated)
        return {"ok": True, "seen": seen, "updated": updated}
    except Exception as e:
        log.warning("sync_user_emails failed (non-blocking): %s", e)
        return {"ok": False, "error": str(e)}


def _record_batch_run(status: str, *, eligible: int = 0, sent: int = 0,
                      skipped: int = 0, failed: int = 0, error: str | None = None) -> None:
    """Persist a per-run sentinel to email_log so the digest batch's outcome is
    queryable (an empty email_log otherwise can't tell 'quiet' from 'crashed' —
    which is exactly how the uuid=text join bug sat undetected). Best-effort;
    never raises into the batch."""
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc).isoformat()
        dk = f"run:{datetime.now(timezone.utc).strftime('%G-W%V')}"
        with eng.connect() as conn:
            try:
                conn.execute(text(
                    "INSERT INTO email_log (email_lower, dedup_key, email_type, status, created_at) "
                    "VALUES ('__digest_batch__', :dk, 'digest_batch', :st, :now)"
                ), {"dk": dk, "st": status, "now": now})
            except Exception:
                conn.rollback()
                conn.execute(text(
                    "UPDATE email_log SET status = :st, created_at = :now "
                    "WHERE email_lower = '__digest_batch__' AND dedup_key = :dk"
                ), {"dk": dk, "st": status, "now": now})
            conn.commit()
        log.info("digest_email: batch recorded — status=%s eligible=%d sent=%d skipped=%d failed=%d%s",
                 status, eligible, sent, skipped, failed, f" error={error}" if error else "")
    except Exception as e:
        log.warning("digest_email: _record_batch_run failed (non-blocking): %s", e)


def run_daily_digest_batch() -> dict:
    """Iterate opt-in active users and send the digest. Returns summary."""
    if not DIGEST_EMAIL_ENABLED:
        log.info("digest_email: DIGEST_EMAIL_ENABLED=0 — skipping batch")
        return {"ok": True, "sent": 0, "skipped": True}
    # Refresh emails from Supabase auth first so newly-onboarded users (whose
    # app_users.email is NULL until a login happens to write it) are reachable.
    try:
        sync_user_emails()
    except Exception as e:
        log.warning("digest_email: pre-batch email sync failed (non-blocking): %s", e)
    eng = get_engine()
    sent = 0
    skipped = 0
    failed = 0
    try:
        with eng.connect() as conn:
            # Active users (hold ≥1 position) with an email, who haven't opted
            # out of the digest. digest_opt_in defaults TRUE; the global
            # email_optout still hard-gates every send in _send().
            # NOTE (2026-06-14): app_users.id is uuid, portfolio_positions.user_id
            # is text — CAST so the join doesn't raise `operator uuid = text`
            # (that error silently zeroed every batch). Demo users have no email
            # so the email filter already excludes them.
            true_val = "1" if eng.dialect.name == "sqlite" else "TRUE"
            rows = conn.execute(text(f"""
                SELECT DISTINCT pp.user_id, au.email
                FROM portfolio_positions pp
                JOIN app_users au ON CAST(au.id AS TEXT) = pp.user_id
                WHERE pp.qty > 0
                  AND au.email IS NOT NULL
                  AND (au.digest_opt_in IS NULL OR au.digest_opt_in = {true_val})
                LIMIT 500
            """)).fetchall()
    except Exception as exc:
        log.exception("digest_email: batch query failed: %s", exc)
        _record_batch_run("failed", error=str(exc)[:300])
        return {"ok": False, "error": str(exc)}

    for r in rows:
        uid = str(r[0])
        email = str(r[1] or "")
        try:
            result = send_user_digest(uid, email)
            if result.get("sent"):
                sent += 1
            else:
                skipped += 1
            # Respect Resend rate limits with a small pacing pause
            if DIGEST_SEND_PACING_MS > 0:
                time.sleep(DIGEST_SEND_PACING_MS / 1000.0)
        except Exception as exc:
            log.warning("digest_email: send failed for %s: %s", uid, exc)
            failed += 1
    log.info("digest_email: batch done — eligible=%d sent=%d skipped=%d failed=%d", len(rows), sent, skipped, failed)
    _record_batch_run("ok", eligible=len(rows), sent=sent, skipped=skipped, failed=failed)
    return {"ok": True, "eligible": len(rows), "sent": sent, "skipped": skipped, "failed": failed}
