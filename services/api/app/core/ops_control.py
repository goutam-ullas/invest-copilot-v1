from __future__ import annotations

from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..migrations import has_table

DEFAULT_OPS_CONFIG: dict[str, Any] = {
    "stale_screener_minutes": 90,
    "stale_docloader_minutes": 180,
    "durable_global_timeout_minutes": None,
    "durable_docloader_timeout_minutes": None,
    "durable_analyst_pipeline_timeout_minutes": None,
}


def _to_int_or_none(v: Any) -> int | None:
    if v is None:
        return None
    try:
        iv = int(v)
        return iv
    except Exception:
        return None


def get_ops_control_config() -> dict[str, Any]:
    if not has_table("ops_control_config"):
        return dict(DEFAULT_OPS_CONFIG)

    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT
                  stale_screener_minutes,
                  stale_docloader_minutes,
                  durable_global_timeout_minutes,
                  durable_docloader_timeout_minutes,
                  durable_analyst_pipeline_timeout_minutes,
                  updated_at
                FROM ops_control_config
                WHERE id = 1
                """
            )
        ).mappings().first()

    out = dict(DEFAULT_OPS_CONFIG)
    if not row:
        return out

    out.update(
        {
            "stale_screener_minutes": _to_int_or_none(row.get("stale_screener_minutes")) or DEFAULT_OPS_CONFIG["stale_screener_minutes"],
            "stale_docloader_minutes": _to_int_or_none(row.get("stale_docloader_minutes")) or DEFAULT_OPS_CONFIG["stale_docloader_minutes"],
            "durable_global_timeout_minutes": _to_int_or_none(row.get("durable_global_timeout_minutes")),
            "durable_docloader_timeout_minutes": _to_int_or_none(row.get("durable_docloader_timeout_minutes")),
            "durable_analyst_pipeline_timeout_minutes": _to_int_or_none(row.get("durable_analyst_pipeline_timeout_minutes")),
            "updated_at": row.get("updated_at"),
        }
    )
    return out


def set_ops_control_config(patch: dict[str, Any]) -> dict[str, Any]:
    if not has_table("ops_control_config"):
        raise RuntimeError("ops_control_config table not found. Run migrations first.")

    current = get_ops_control_config()
    merged = dict(current)

    for k in [
        "stale_screener_minutes",
        "stale_docloader_minutes",
        "durable_global_timeout_minutes",
        "durable_docloader_timeout_minutes",
        "durable_analyst_pipeline_timeout_minutes",
    ]:
        if k in patch:
            merged[k] = _to_int_or_none(patch.get(k))

    if merged.get("stale_screener_minutes") is None or int(merged["stale_screener_minutes"]) <= 0:
        merged["stale_screener_minutes"] = int(DEFAULT_OPS_CONFIG["stale_screener_minutes"])
    if merged.get("stale_docloader_minutes") is None or int(merged["stale_docloader_minutes"]) <= 0:
        merged["stale_docloader_minutes"] = int(DEFAULT_OPS_CONFIG["stale_docloader_minutes"])

    with get_engine().begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO ops_control_config (
                  id,
                  stale_screener_minutes,
                  stale_docloader_minutes,
                  durable_global_timeout_minutes,
                  durable_docloader_timeout_minutes,
                  durable_analyst_pipeline_timeout_minutes,
                  updated_at
                )
                VALUES (
                  1,
                  :stale_screener_minutes,
                  :stale_docloader_minutes,
                  :durable_global_timeout_minutes,
                  :durable_docloader_timeout_minutes,
                  :durable_analyst_pipeline_timeout_minutes,
                  now()
                )
                ON CONFLICT (id) DO UPDATE
                SET stale_screener_minutes = EXCLUDED.stale_screener_minutes,
                    stale_docloader_minutes = EXCLUDED.stale_docloader_minutes,
                    durable_global_timeout_minutes = EXCLUDED.durable_global_timeout_minutes,
                    durable_docloader_timeout_minutes = EXCLUDED.durable_docloader_timeout_minutes,
                    durable_analyst_pipeline_timeout_minutes = EXCLUDED.durable_analyst_pipeline_timeout_minutes,
                    updated_at = now()
                RETURNING
                  stale_screener_minutes,
                  stale_docloader_minutes,
                  durable_global_timeout_minutes,
                  durable_docloader_timeout_minutes,
                  durable_analyst_pipeline_timeout_minutes,
                  updated_at
                """
            ),
            {
                "stale_screener_minutes": int(merged["stale_screener_minutes"]),
                "stale_docloader_minutes": int(merged["stale_docloader_minutes"]),
                "durable_global_timeout_minutes": merged.get("durable_global_timeout_minutes"),
                "durable_docloader_timeout_minutes": merged.get("durable_docloader_timeout_minutes"),
                "durable_analyst_pipeline_timeout_minutes": merged.get("durable_analyst_pipeline_timeout_minutes"),
            },
        ).mappings().first()

    out = dict(DEFAULT_OPS_CONFIG)
    if row:
        out.update(dict(row))
    return out

