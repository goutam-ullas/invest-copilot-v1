# app/engines/api_key_engine.py
"""Per-user API keys for programmatic / MCP access (a Pro perk).

Keys are `dwo_` + 32 random url-safe bytes. Only the SHA-256 hash is stored
(SHA-256 is correct here — keys are high-entropy random tokens, not low-entropy
human passwords, so bcrypt's slow-hash brute-force protection buys nothing and
would break the O(1) hash-equality lookup). The plaintext is returned ONCE at
creation and is never re-derivable. Engine contract: {ok}/dict|None, never raises.
"""
from __future__ import annotations

import hashlib
import logging
import os
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

KEY_PREFIX = os.getenv("API_KEY_PREFIX", "dwo_")
MAX_ACTIVE_KEYS = int(os.getenv("API_KEY_MAX_ACTIVE", "5"))


def _hash(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_key(user_id: str, name: str | None = None) -> dict:
    """Mint a key. Returns {ok, key_id, plaintext, prefix, name}. plaintext is
    SHOWN ONCE and never persisted (only its SHA-256 hash is stored)."""
    if not user_id:
        return {"ok": False, "error": "no_user_id"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            active = conn.execute(text(
                "SELECT COUNT(*) FROM user_api_keys WHERE user_id = :u AND revoked_at IS NULL"
            ), {"u": user_id}).scalar() or 0
        if active >= MAX_ACTIVE_KEYS:
            return {"ok": False, "error": "key_limit_reached", "limit": MAX_ACTIVE_KEYS}
        plaintext = KEY_PREFIX + secrets.token_urlsafe(32)
        key_id = uuid.uuid4().hex
        display_prefix = plaintext[:12]
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO user_api_keys (id, user_id, key_hash, prefix, name, created_at) "
                "VALUES (:id, :uid, :h, :p, :n, :now)"
            ), {"id": key_id, "uid": user_id, "h": _hash(plaintext), "p": display_prefix,
                "n": (name or "API key")[:80], "now": _now()})
        return {"ok": True, "key_id": key_id, "plaintext": plaintext, "prefix": display_prefix, "name": name or "API key"}
    except Exception as e:
        log.exception("create_key failed: %s", e)
        return {"ok": False, "error": "create_failed"}


def verify_key(plaintext: str) -> str | None:
    """Resolve a plaintext key → user_id (or None if unknown/revoked). Bumps
    last_used_at (fire-and-forget). Cheap prefix check before any DB hit."""
    try:
        if not plaintext or not plaintext.startswith(KEY_PREFIX):
            return None
        h = _hash(plaintext.strip())
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT id, user_id FROM user_api_keys WHERE key_hash = :h AND revoked_at IS NULL LIMIT 1"
            ), {"h": h}).fetchone()
        if not row:
            return None
        try:
            with eng.begin() as c2:
                c2.execute(text("UPDATE user_api_keys SET last_used_at = :now WHERE id = :id"),
                           {"now": _now(), "id": row._mapping["id"]})
        except Exception:
            pass  # last_used bump is non-critical
        return str(row._mapping["user_id"])
    except Exception as e:
        log.warning("verify_key failed: %s", e)
        return None


def list_keys(user_id: str) -> dict:
    """Masked list (no hashes/plaintext) for the settings UI."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, prefix, name, created_at, last_used_at, revoked_at "
                "FROM user_api_keys WHERE user_id = :u ORDER BY created_at DESC"
            ), {"u": user_id}).mappings().all()
        return {"ok": True, "keys": [
            {"key_id": r["id"], "prefix": r["prefix"], "name": r["name"],
             "created_at": str(r["created_at"]) if r["created_at"] else None,
             "last_used_at": str(r["last_used_at"]) if r["last_used_at"] else None,
             "revoked": r["revoked_at"] is not None}
            for r in rows
        ]}
    except Exception as e:
        log.warning("list_keys failed: %s", e)
        return {"ok": False, "error": "list_failed", "keys": []}


def revoke_key(user_id: str, key_id: str) -> dict:
    """Soft-revoke, scoped to the owner (can't revoke another user's key)."""
    try:
        eng = get_engine()
        with eng.begin() as conn:
            res = conn.execute(text(
                "UPDATE user_api_keys SET revoked_at = :now "
                "WHERE id = :id AND user_id = :u AND revoked_at IS NULL"
            ), {"now": _now(), "id": key_id, "u": user_id})
        return {"ok": True, "revoked": (res.rowcount or 0) > 0}
    except Exception as e:
        log.exception("revoke_key failed: %s", e)
        return {"ok": False, "error": "revoke_failed"}
