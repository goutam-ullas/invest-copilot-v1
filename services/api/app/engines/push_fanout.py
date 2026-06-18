# app/engines/push_fanout.py
"""Push-notification fanout (web-push + Expo) — SHIPPED DARK.

Stores device tokens (migration v20260618_0187) and can fan material-event
notifications out to a phone/browser. Gated by PUSH_FANOUT_ENABLED (default 0):
until it's flipped AND creds are set (VAPID_* for web, Expo needs none beyond
the device token), send_push/fanout_pending no-op. Heavy deps (pywebpush) are
lazy-imported only when actually sending, so the dark build needs no new
packages. Engine contract: dicts/bools out, never raises.

Cap/scope is enforced UPSTREAM by engagement_notifier (≤2 involuntary
material-event notifications/user/week, held/watched scoping); this layer only
delivers what's already been vetted + queued.
"""
from __future__ import annotations

import json
import logging
import os

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PUSH_FANOUT_ENABLED = os.getenv("PUSH_FANOUT_ENABLED", "0").lower() in ("1", "true", "yes")
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:contact@example.com")
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
_VALID_PLATFORMS = ("web", "expo")


# ── Token registry ────────────────────────────────────────────────────────────

def register_token(user_id: str, platform: str, token: str) -> bool:
    """Upsert a device token (re-registering refreshes last_seen + un-revokes).
    Never raises."""
    uid = (user_id or "").strip()
    plat = (platform or "").strip().lower()
    tok = (token or "").strip()
    if not uid or not tok or plat not in _VALID_PLATFORMS:
        return False
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        with eng.connect() as conn:
            try:
                with conn.begin_nested():
                    conn.execute(text(f"""
                        INSERT INTO user_push_tokens (user_id, platform, token, created_at, last_seen_at)
                        VALUES (:uid, :plat, :tok, {now_expr}, {now_expr})
                    """), {"uid": uid, "plat": plat, "tok": tok})
            except Exception:
                conn.execute(text(f"""
                    UPDATE user_push_tokens
                    SET platform = :plat, last_seen_at = {now_expr}, revoked_at = NULL
                    WHERE user_id = :uid AND token = :tok
                """), {"uid": uid, "plat": plat, "tok": tok})
            conn.commit()
        return True
    except Exception as e:
        log.warning("register_token(%s) failed: %s", uid, e)
        return False


def list_tokens(user_id: str) -> list[dict]:
    uid = (user_id or "").strip()
    if not uid:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT platform, token FROM user_push_tokens "
                "WHERE user_id = :uid AND revoked_at IS NULL"
            ), {"uid": uid}).fetchall()
        return [{"platform": r[0], "token": r[1]} for r in rows]
    except Exception as e:
        log.warning("list_tokens(%s) failed: %s", uid, e)
        return []


def revoke_token(user_id: str, token: str) -> bool:
    uid = (user_id or "").strip()
    tok = (token or "").strip()
    if not uid or not tok:
        return False
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        with eng.connect() as conn:
            conn.execute(text(
                f"UPDATE user_push_tokens SET revoked_at = {now_expr} "
                "WHERE user_id = :uid AND token = :tok"
            ), {"uid": uid, "tok": tok})
            conn.commit()
        return True
    except Exception as e:
        log.warning("revoke_token(%s) failed: %s", uid, e)
        return False


# ── Delivery (lazy deps; no-op without creds) ──────────────────────────────────

def _send_expo(token: str, payload: dict) -> bool:
    """Expo push is a plain HTTPS POST — only needs `requests` (already a dep)."""
    try:
        import requests
        body = {
            "to": token,
            "title": payload.get("title") or "Dawo",
            "body": payload.get("body") or "",
            "data": {"url": payload.get("url") or ""},
        }
        r = requests.post(EXPO_PUSH_URL, json=body, timeout=10)
        return r.status_code < 400
    except Exception as e:
        log.warning("expo push failed: %s", e)
        return False


def _send_web(token: str, payload: dict) -> bool:
    """Web push via VAPID — lazy-imports pywebpush; no-op if absent / unconfigured.
    `token` is the JSON-encoded PushSubscription."""
    if not (VAPID_PRIVATE_KEY and VAPID_PUBLIC_KEY):
        return False
    try:
        from pywebpush import webpush  # lazy — not required for the dark build
        sub = json.loads(token)
        webpush(
            subscription_info=sub,
            data=json.dumps({
                "title": payload.get("title") or "Dawo",
                "body": payload.get("body") or "",
                "url": payload.get("url") or "",
            }),
            vapid_private_key=VAPID_PRIVATE_KEY,
            vapid_claims={"sub": VAPID_SUBJECT},
        )
        return True
    except Exception as e:
        log.warning("web push failed: %s", e)
        return False


def send_push(user_id: str, payload: dict) -> dict:
    """Deliver one notification to all of a user's registered devices. Gated by
    PUSH_FANOUT_ENABLED; never raises. Returns {ok, sent, total, skipped?}."""
    if not PUSH_FANOUT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "fanout_disabled", "sent": 0}
    tokens = list_tokens(user_id)
    if not tokens:
        return {"ok": True, "sent": 0, "total": 0}
    sent = 0
    for t in tokens:
        ok = _send_expo(t["token"], payload) if t["platform"] == "expo" else _send_web(t["token"], payload)
        if ok:
            sent += 1
    return {"ok": True, "sent": sent, "total": len(tokens)}


def fanout_pending(limit: int = 200) -> dict:
    """Deliver queued, not-yet-pushed notifications (the engagement-notifier
    already vetted + capped them) and stamp delivered_push_at. Gated; the
    enable-time hook calls this from the notification loop / a worker job."""
    if not PUSH_FANOUT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "fanout_disabled", "sent": 0}
    sent = 0
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, user_id, kind, payload_json FROM user_notifications "
                "WHERE delivered_push_at IS NULL AND dismissed_at IS NULL "
                "ORDER BY created_at DESC LIMIT :lim"
            ), {"lim": int(limit)}).fetchall()
            for nid, uid, kind, payload_json in rows:
                try:
                    payload = json.loads(payload_json) if isinstance(payload_json, str) else (payload_json or {})
                except Exception:
                    payload = {}
                msg = {
                    "title": payload.get("headline") or "Dawo",
                    "body": payload.get("body") or "",
                    "url": (f"/#symbol/{payload.get('symbol')}" if payload.get("symbol") else "/#updates"),
                }
                res = send_push(str(uid), msg)
                if res.get("sent"):
                    sent += 1
                # Stamp regardless, so a user with no devices isn't retried forever.
                conn.execute(text(
                    f"UPDATE user_notifications SET delivered_push_at = {now_expr} WHERE id = :id"
                ), {"id": nid})
            conn.commit()
        return {"ok": True, "sent": sent, "processed": len(rows)}
    except Exception as e:
        log.exception("fanout_pending failed: %s", e)
        return {"ok": False, "error": str(e)}
