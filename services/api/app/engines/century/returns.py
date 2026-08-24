"""Read access to the deep history.

Everything downstream goes through here so that two properties hold
everywhere rather than in each caller. First, a series is never silently
substituted: asking for a country or class that was never ingested returns
nothing rather than the nearest available thing. Second, real and nominal
are never mixed in one computation, because a portfolio half-deflated is
worse than either.
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

INVESTABLE_CLASSES = ("equity", "bond_long", "bill")
BASES = ("real", "nominal")


def _column_for(basis: str) -> str:
    if basis not in BASES:
        raise ValueError(f"basis must be one of {BASES}, got {basis!r}")
    return "real_return" if basis == "real" else "nominal_return"


def available_countries() -> list[dict]:
    """Countries with at least one investable series. Returns [] on failure."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT country_iso, MIN(year) AS year_min, MAX(year) AS year_max, "
                "COUNT(*) AS observations "
                "FROM asset_return_annual WHERE asset_class <> 'inflation' "
                "GROUP BY country_iso ORDER BY country_iso"
            )).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as exc:
        log.warning("available_countries failed: %s", exc)
        return []


def series_definitions() -> list[dict]:
    """What each series means, including the caveats. Returns [] on failure."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT asset_class, display_name, definition, is_total_return, caveat "
                "FROM asset_return_series ORDER BY asset_class"
            )).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as exc:
        log.warning("series_definitions failed: %s", exc)
        return []


def get_series(country: str, asset_class: str, basis: str = "real") -> dict[int, float]:
    """Year -> return for one country and class. Returns {} when absent."""
    try:
        column = _column_for(basis)
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    f"SELECT year, {column} AS value FROM asset_return_annual "
                    "WHERE country_iso = :c AND asset_class = :ac "
                    f"AND {column} IS NOT NULL ORDER BY year"
                ),
                {"c": country.upper(), "ac": asset_class},
            ).fetchall()
        return {int(r._mapping["year"]): float(r._mapping["value"]) for r in rows}
    except Exception as exc:
        log.warning("get_series(%s, %s) failed: %s", country, asset_class, exc)
        return {}


def coverage(country: str, asset_classes: list[str], basis: str = "real") -> dict:
    """Which years have *every* requested class present.

    The intersection is the honest denominator for a mixed portfolio: a mix
    cannot be evaluated in a year where one of its legs is missing, and
    quietly dropping that leg for those years would change the portfolio
    being measured without saying so.
    """
    try:
        series = {ac: get_series(country, ac, basis) for ac in asset_classes}
        missing = [ac for ac, s in series.items() if not s]
        if missing:
            return {
                "ok": False, "error": "series_unavailable",
                "missing_classes": missing, "country": country.upper(),
            }
        common = set(series[asset_classes[0]])
        for ac in asset_classes[1:]:
            common &= set(series[ac])
        years = sorted(common)
        if not years:
            return {"ok": False, "error": "no_overlapping_years", "country": country.upper()}
        # Contiguity matters: a gap means the wealth path is spliced.
        gaps = [
            {"after": years[i], "before": years[i + 1]}
            for i in range(len(years) - 1)
            if years[i + 1] != years[i] + 1
        ]
        return {
            "ok": True, "country": country.upper(), "basis": basis,
            "years": years, "year_min": years[0], "year_max": years[-1],
            "observations": len(years), "gaps": gaps,
        }
    except Exception as exc:
        log.warning("coverage failed: %s", exc)
        return {"ok": False, "error": str(exc)}
