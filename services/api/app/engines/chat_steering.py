"""chat_steering — mid-stream steering back-channel (Part A2, 2026-06-29).

A user can redirect a running agentic chat analysis. The frontend POSTs the
steer text to `/advisor/steer/{stream_id}`; this engine queues it. The agentic
loop drains unprocessed signals for its stream between iterations and folds them
into the conversation as a user turn (soft-steer). All functions return plain
values and never raise.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def queue_steer(user_id: str, stream_session_id: str, signal_text: str,
                signal_type: str = "message") -> dict:
    """Queue a steering signal for a running stream. Returns {ok, queued}."""
    if not user_id or not stream_session_id:
        return {"ok": False, "error": "missing_user_or_stream"}
    text_val = (signal_text or "").strip()
    if not text_val:
        return {"ok": False, "error": "empty_signal"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO chat_steering_signals "
                    "(user_id, stream_session_id, signal_type, signal_text, created_at) "
                    "VALUES (:u, :s, :t, :txt, :now)"
                ),
                {"u": user_id, "s": stream_session_id, "t": signal_type,
                 "txt": text_val[:2000], "now": _now_iso()},
            )
            conn.commit()
        return {"ok": True, "queued": True}
    except Exception as e:
        log.warning("queue_steer(%s,%s) failed: %s", user_id, stream_session_id, e)
        return {"ok": False, "error": str(e)}


def drain_steer(user_id: str, stream_session_id: str) -> list[str]:
    """Return + mark-processed all pending steer texts for a stream, oldest
    first. Returns [] on none/error. Never raises."""
    if not user_id or not stream_session_id:
        return []
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, signal_text FROM chat_steering_signals "
                    "WHERE user_id = :u AND stream_session_id = :s AND processed_at IS NULL "
                    "ORDER BY id ASC"
                ),
                {"u": user_id, "s": stream_session_id},
            ).fetchall()
            if not rows:
                return []
            texts = [r._mapping["signal_text"] for r in rows if r._mapping["signal_text"]]
            # mark processed (small N per stream; a per-id update is plenty)
            for r in rows:
                conn.execute(
                    text("UPDATE chat_steering_signals SET processed_at = :now WHERE id = :id"),
                    {"now": now, "id": r._mapping["id"]},
                )
            conn.commit()
        return texts
    except Exception as e:
        log.warning("drain_steer(%s,%s) failed: %s", user_id, stream_session_id, e)
        return []
