"""Theme cascade graph traversal helper (Phase 5).

Read-only utilities consumed by Phase 6 (top_down_briefing) and any
future read paths that need "which themes touch industry X" or "which
industries does theme Y touch."

Always returns a list (possibly empty) — never raises.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def themes_touching_industry(
    industry: str,
    *,
    conn=None,
    max_hop: int = 3,
    min_magnitude: float = 0.0,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return themes whose impact graph touches the given industry,
    ranked by hop_distance ascending then magnitude descending.

    Each returned entry shape:
      {
        theme_slug, theme_name, theme_description, maturity,
        time_horizon_months, confidence,
        hop_distance, direction, magnitude, rationale, as_of_date
      }
    """
    if conn is None:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as c:
            return _query_themes_touching(c, industry, max_hop, min_magnitude, limit)
    return _query_themes_touching(conn, industry, max_hop, min_magnitude, limit)


def _query_themes_touching(conn, industry: str, max_hop: int,
                           min_magnitude: float, limit: int) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(text(f"""
            SELECT tc.theme_slug, tc.theme_name, tc.theme_description,
                   tc.maturity, tc.time_horizon_months, tc.confidence,
                   tii.hop_distance, tii.direction, tii.magnitude,
                   tii.rationale, tc.as_of_date
            FROM theme_industry_impact tii
            JOIN theme_cascade tc
              ON tc.as_of_date = tii.as_of_date
             AND tc.theme_slug = tii.theme_slug
            JOIN (
              SELECT theme_slug, MAX(as_of_date) AS max_dt
              FROM theme_cascade
              GROUP BY theme_slug
            ) latest
              ON latest.theme_slug = tc.theme_slug
             AND latest.max_dt = tc.as_of_date
            WHERE tii.industry = :ind
              AND tii.hop_distance <= :max_hop
              AND tii.magnitude >= :min_mag
            ORDER BY tii.hop_distance ASC, tii.magnitude DESC
            LIMIT {int(limit)}
        """), {"ind": industry, "max_hop": int(max_hop), "min_mag": float(min_magnitude)}).fetchall()
    except Exception as e:
        log.debug("themes_touching_industry(%s) failed: %s", industry, e)
        return []

    return [
        {
            "theme_slug": r[0],
            "theme_name": r[1],
            "theme_description": r[2],
            "maturity": r[3],
            "time_horizon_months": r[4],
            "confidence": float(r[5]) if r[5] is not None else None,
            "hop_distance": r[6],
            "direction": r[7],
            "magnitude": float(r[8]) if r[8] is not None else None,
            "rationale": r[9],
            "as_of_date": r[10],
        }
        for r in rows
    ]


def industries_touched_by_theme(
    theme_slug: str,
    *,
    conn=None,
    max_hop: int = 3,
) -> list[dict[str, Any]]:
    """All industries the theme touches at any hop. Returns [] on miss."""
    if conn is None:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as c:
            return _query_industries_for_theme(c, theme_slug, max_hop)
    return _query_industries_for_theme(conn, theme_slug, max_hop)


def _query_industries_for_theme(conn, theme_slug: str, max_hop: int) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(text("""
            SELECT industry, hop_distance, direction, magnitude, rationale
            FROM theme_industry_impact
            WHERE theme_slug = :slug
              AND hop_distance <= :max_hop
              AND as_of_date = (
                SELECT MAX(as_of_date) FROM theme_industry_impact
                WHERE theme_slug = :slug
              )
            ORDER BY hop_distance ASC, magnitude DESC
        """), {"slug": theme_slug, "max_hop": int(max_hop)}).fetchall()
    except Exception as e:
        log.debug("industries_touched_by_theme(%s) failed: %s", theme_slug, e)
        return []
    return [
        {
            "industry": r[0],
            "hop_distance": r[1],
            "direction": r[2],
            "magnitude": float(r[3]) if r[3] is not None else None,
            "rationale": r[4],
        }
        for r in rows
    ]
