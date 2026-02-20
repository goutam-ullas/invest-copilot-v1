from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine
from ...migrations import require_table
from ...core.user_scope import normalize_user_id


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_region(region: str | None) -> str:
    r = (region or "us").strip().lower()
    return "india" if r in {"india", "in"} else "us"


def ensure_table() -> None:
    require_table("analyst_user_profiles")


def default_profile() -> dict[str, Any]:
    return {
        "screener_methodology": "balanced",
        "valuation_methodology": "blended",
        "methodology_visibility": "standard",
        "risk_profile": None,
        "source": "default",
    }


def get_profile(*, user_id: str | None, region: str | None) -> dict[str, Any]:
    ensure_table()
    uid = normalize_user_id(user_id)
    reg = _normalize_region(region)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_user_profiles
                WHERE user_id = :uid AND region = :region
                LIMIT 1
                """
            ),
            {"uid": uid, "region": reg},
        ).mappings().first()
    base = default_profile()
    if row:
        base.update({k: v for k, v in dict(row).items() if v is not None})
    base["user_id"] = uid
    base["region"] = reg
    return base


def upsert_profile(
    *,
    user_id: str | None,
    region: str | None,
    screener_methodology: str | None = None,
    valuation_methodology: str | None = None,
    methodology_visibility: str | None = None,
    risk_profile: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    ensure_table()
    uid = normalize_user_id(user_id)
    reg = _normalize_region(region)
    current = get_profile(user_id=uid, region=reg)
    next_profile = {
        "user_id": uid,
        "region": reg,
        "screener_methodology": (screener_methodology or current.get("screener_methodology") or "balanced"),
        "valuation_methodology": (valuation_methodology or current.get("valuation_methodology") or "blended"),
        "methodology_visibility": (methodology_visibility or current.get("methodology_visibility") or "standard"),
        "risk_profile": risk_profile if risk_profile is not None else current.get("risk_profile"),
        "source": source or current.get("source") or "manual",
        "updated_at": _now_iso(),
    }
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO analyst_user_profiles (
                  user_id, region, screener_methodology, valuation_methodology,
                  methodology_visibility, risk_profile, source, updated_at
                )
                VALUES (
                  :user_id, :region, :screener_methodology, :valuation_methodology,
                  :methodology_visibility, :risk_profile, :source, :updated_at
                )
                ON CONFLICT (user_id, region) DO UPDATE SET
                  screener_methodology = EXCLUDED.screener_methodology,
                  valuation_methodology = EXCLUDED.valuation_methodology,
                  methodology_visibility = EXCLUDED.methodology_visibility,
                  risk_profile = EXCLUDED.risk_profile,
                  source = EXCLUDED.source,
                  updated_at = EXCLUDED.updated_at
                """
            ),
            next_profile,
        )
    return next_profile
