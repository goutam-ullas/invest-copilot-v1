"""The shelf: mixes you tried and want back.

Exploring means building a dozen things and wanting three of them again.
Without somewhere to put them the loop runs exactly once — you commit one
mix and every alternative you weighed vanishes, which makes "come back and
reconsider" impossible and makes the commitment feel heavier than it is.

Saving is cheap, reversible, and carries no meaning. Committing is the
step that means something, and it happens elsewhere.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_shelf:v1"

MAX_SAVED = 24


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return None


def save_mix(
    user_id: str,
    label: str,
    weights: dict[str, float],
    note: str | None = None,
    plan_id: int | None = None,
    from_preset: str | None = None,
) -> dict:
    """Put a mix on the shelf. Always returns {"ok": bool, ...}."""
    try:
        cleaned = {k: float(v) for k, v in (weights or {}).items() if float(v) > 1e-6}
        if not cleaned:
            return {"ok": False, "error": "no_weights"}
        total = sum(cleaned.values())
        if abs(total - 1.0) > 1e-3:
            return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(total, 6)}
        name = (label or "").strip() or "Untitled mix"

        eng = get_engine()
        with eng.connect() as conn:
            count = conn.execute(
                text("SELECT COUNT(*) FROM lab_mix WHERE user_id = :u AND archived_at IS NULL"),
                {"u": user_id},
            ).scalar() or 0
            if count >= MAX_SAVED:
                return {
                    "ok": False, "error": "shelf_full", "limit": MAX_SAVED,
                    "detail": "Remove one before saving another.",
                }
            conn.execute(
                text(
                    "INSERT INTO lab_mix (user_id, plan_id, label, weights_json, note, "
                    "from_preset, created_at) VALUES (:u, :p, :l, :w, :n, :fp, :ts)"
                ),
                {
                    "u": user_id, "p": plan_id, "l": name[:80],
                    "w": json.dumps(cleaned, sort_keys=True),
                    "n": (note or "").strip()[:500] or None,
                    "fp": from_preset, "ts": _now(),
                },
            )
            conn.commit()
        return list_mixes(user_id)
    except Exception as exc:
        log.exception("save_mix failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def list_mixes(user_id: str) -> dict:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, label, weights_json, note, from_preset, created_at "
                    "FROM lab_mix WHERE user_id = :u AND archived_at IS NULL "
                    "ORDER BY id DESC"
                ),
                {"u": user_id},
            ).fetchall()
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "limit": MAX_SAVED,
            "mixes": [
                {
                    "id": r._mapping["id"],
                    "label": r._mapping["label"],
                    "weights": _loads(r._mapping["weights_json"]) or {},
                    "note": r._mapping["note"],
                    "from_preset": r._mapping["from_preset"],
                    "created_at": str(r._mapping["created_at"]),
                }
                for r in rows
            ],
        }
    except Exception as exc:
        log.exception("list_mixes failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def remove_mix(user_id: str, mix_id: int) -> dict:
    """Archive rather than delete: a mix you took off the shelf may have been
    the one you were comparing against."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text("UPDATE lab_mix SET archived_at = :ts WHERE id = :i AND user_id = :u"),
                {"ts": _now(), "i": mix_id, "u": user_id},
            )
            conn.commit()
        return list_mixes(user_id)
    except Exception as exc:
        log.exception("remove_mix failed: %s", exc)
        return {"ok": False, "error": str(exc)}
