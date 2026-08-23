"""AMFI mutual fund universe and NAV history.

AMFI (the Association of Mutual Funds in India) publishes the whole Indian
mutual fund universe and its daily NAVs as a public semicolon-delimited dump.
That feed is what makes the PFIC calculator buildable now: unlike the century
evidence behind the research library, this data carries no licence wall.

Feed shape — the file is not a flat CSV. It interleaves data rows with two
kinds of unmarked context line:

    Scheme Code;ISIN Div Payout/ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date
                                            <- blank
    Open Ended Schemes(Equity Scheme - Large Cap Fund)   <- scheme type
    Aditya Birla Sun Life Mutual Fund                    <- AMC name
    119551;INF209KA12Z1;INF209KA13Z9;ABSL Frontline Equity - Growth;487.21;22-Aug-2026

A line with semicolons is data; a line without them re-sets the AMC or scheme
type applying to everything that follows. Parsing therefore has to be stateful,
which is why :func:`parse_nav_dump` is a pure function kept separate from the
network — every format oddity is testable against a fixture without a request.

NAV is sometimes ``N.A.`` for a scheme that exists but has not priced. Those
rows register the scheme and contribute no NAV.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime

import requests
from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

AMFI_INGEST_ENABLED = os.getenv("AMFI_INGEST_ENABLED", "1").lower() in ("1", "true", "yes")
AMFI_NAV_ALL_URL = os.getenv(
    "AMFI_NAV_ALL_URL", "https://www.amfiindia.com/spages/NAVAll.txt"
)
AMFI_NAV_HISTORY_URL = os.getenv(
    "AMFI_NAV_HISTORY_URL",
    "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx",
)
AMFI_HTTP_TIMEOUT = int(os.getenv("AMFI_HTTP_TIMEOUT", "120"))
# AMFI's history endpoint rejects very wide ranges; callers should chunk.
AMFI_HISTORY_MAX_DAYS = int(os.getenv("AMFI_HISTORY_MAX_DAYS", "90"))

_ENGINE_VERSION = "amfi_nav:v1"
_NA_VALUES = {"", "n.a.", "na", "n/a", "-", "null", "none"}
_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


# ---------------------------------------------------------------- parsing


def slugify_scheme(scheme_name: str, scheme_code: str) -> str:
    """URL slug for a scheme's public page.

    The scheme code is appended unconditionally rather than only on collision.
    AMFI names are not unique — the same fund appears as Direct/Regular and
    Growth/IDCW variants with near-identical strings — so a deterministic
    suffix avoids both collisions and the need to renumber slugs later, which
    would break already-indexed URLs.
    """
    base = _SLUG_STRIP.sub("-", (scheme_name or "").lower()).strip("-")
    base = base[:120].strip("-")
    return f"{base}-{scheme_code}" if base else str(scheme_code)


def _parse_nav(raw: str) -> float | None:
    value = (raw or "").strip()
    if value.lower() in _NA_VALUES:
        return None
    try:
        parsed = float(value.replace(",", ""))
    except ValueError:
        return None
    # A non-positive NAV is a feed defect, not a price.
    return parsed if parsed > 0 else None


def _parse_date(raw: str) -> date | None:
    value = (raw or "").strip()
    if not value:
        return None
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def parse_nav_dump(payload: str) -> list[dict]:
    """Parse an AMFI dump into scheme rows. Pure; never raises.

    Returns one dict per data line, carrying the AMC and scheme type that were
    in force at that point in the file. Rows whose scheme code or name is
    missing are dropped; rows with an unparseable NAV are kept with ``nav=None``
    so the scheme is still registered.
    """
    rows: list[dict] = []
    if not payload:
        return rows

    current_amc: str | None = None
    current_type: str | None = None

    for line in payload.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        if ";" not in stripped:
            # A context line. Scheme-type headers carry a parenthesised
            # classification; anything else is the AMC name.
            if "(" in stripped and stripped.endswith(")"):
                current_type = stripped
            elif stripped.lower().startswith("scheme code"):
                continue
            else:
                current_amc = stripped
            continue

        parts = [p.strip() for p in stripped.split(";")]
        if len(parts) < 6:
            continue
        if parts[0].lower().startswith("scheme code"):
            continue  # the column header

        scheme_code, isin_growth, isin_reinvest, scheme_name, nav_raw, date_raw = parts[:6]
        if not scheme_code or not scheme_name:
            continue
        if not scheme_code.isdigit():
            continue

        rows.append(
            {
                "scheme_code": scheme_code,
                "scheme_name": scheme_name,
                "slug": slugify_scheme(scheme_name, scheme_code),
                "amc_name": current_amc,
                "scheme_type": current_type,
                "isin_growth": isin_growth or None,
                "isin_reinvest": isin_reinvest or None,
                "nav": _parse_nav(nav_raw),
                "nav_date": _parse_date(date_raw),
            }
        )

    return rows


# ---------------------------------------------------------------- fetching


def _fetch(url: str, params: dict | None = None) -> str | None:
    """Fetch a dump. Returns None on any failure; never raises."""
    try:
        response = requests.get(
            url,
            params=params,
            timeout=AMFI_HTTP_TIMEOUT,
            headers={"User-Agent": "dawo-amfi-ingest/1.0"},
        )
        response.raise_for_status()
        return response.text
    except Exception as exc:
        log.warning("amfi fetch failed (%s params=%s): %s", url, params, exc)
        return None


# ---------------------------------------------------------------- persistence


def _persist(conn, rows: list[dict]) -> tuple[int, int]:
    """Upsert schemes and NAVs. Returns (schemes_written, navs_written)."""
    schemes = 0
    navs = 0

    for row in rows:
        conn.execute(
            text(
                """
                INSERT INTO amfi_scheme
                    (scheme_code, scheme_name, slug, amc_name, scheme_type,
                     isin_growth, isin_reinvest)
                VALUES
                    (:scheme_code, :scheme_name, :slug, :amc_name, :scheme_type,
                     :isin_growth, :isin_reinvest)
                ON CONFLICT (scheme_code) DO UPDATE SET
                    scheme_name   = excluded.scheme_name,
                    slug          = excluded.slug,
                    amc_name      = COALESCE(excluded.amc_name, amfi_scheme.amc_name),
                    scheme_type   = COALESCE(excluded.scheme_type, amfi_scheme.scheme_type),
                    isin_growth   = COALESCE(excluded.isin_growth, amfi_scheme.isin_growth),
                    isin_reinvest = COALESCE(excluded.isin_reinvest, amfi_scheme.isin_reinvest)
                """
            ),
            {k: row[k] for k in (
                "scheme_code", "scheme_name", "slug", "amc_name",
                "scheme_type", "isin_growth", "isin_reinvest",
            )},
        )
        schemes += 1

        if row["nav"] is None or row["nav_date"] is None:
            continue

        conn.execute(
            text(
                """
                INSERT INTO amfi_nav_daily (scheme_code, nav_date, nav)
                VALUES (:scheme_code, :nav_date, :nav)
                ON CONFLICT (scheme_code, nav_date) DO UPDATE SET
                    nav = excluded.nav
                """
            ),
            {
                "scheme_code": row["scheme_code"],
                "nav_date": row["nav_date"].isoformat(),
                "nav": row["nav"],
            },
        )
        navs += 1

    return schemes, navs


def _refresh_scheme_date_bounds(conn) -> None:
    """Recompute first/last NAV date per scheme so callers can see coverage."""
    conn.execute(
        text(
            """
            UPDATE amfi_scheme SET
                first_nav_date = (
                    SELECT MIN(nav_date) FROM amfi_nav_daily n
                    WHERE n.scheme_code = amfi_scheme.scheme_code
                ),
                last_nav_date = (
                    SELECT MAX(nav_date) FROM amfi_nav_daily n
                    WHERE n.scheme_code = amfi_scheme.scheme_code
                )
            """
        )
    )


# ---------------------------------------------------------------- entry points


def refresh_scheme_list(payload: str | None = None) -> dict:
    """Ingest the daily NAVAll dump. Always returns {"ok": bool, ...}.

    ``payload`` is injectable so tests and replays never touch the network.
    """
    if not AMFI_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        raw = payload if payload is not None else _fetch(AMFI_NAV_ALL_URL)
        if not raw:
            return {"ok": False, "error": "empty_payload"}

        rows = parse_nav_dump(raw)
        if not rows:
            # A well-formed fetch that parses to nothing means the feed shape
            # changed. Surfacing it as a failure is the point — a silent zero
            # would look like a quiet day.
            return {"ok": False, "error": "no_rows_parsed", "bytes": len(raw)}

        eng = get_engine()
        with eng.connect() as conn:
            schemes, navs = _persist(conn, rows)
            _refresh_scheme_date_bounds(conn)
            conn.commit()

        return {
            "ok": True,
            "engine_version": _ENGINE_VERSION,
            "rows_parsed": len(rows),
            "schemes_written": schemes,
            "navs_written": navs,
        }
    except Exception as exc:
        log.exception("refresh_scheme_list failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def backfill_nav_history(
    start: date,
    end: date,
    payload: str | None = None,
) -> dict:
    """Ingest historical NAVs for a date window. Never raises.

    AMFI's history endpoint rejects wide ranges, so windows longer than
    ``AMFI_HISTORY_MAX_DAYS`` are refused here rather than failing opaquely at
    the far end. Callers chunk; see ``scripts/backfill_amfi_nav.py``.
    """
    if not AMFI_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    if end < start:
        return {"ok": False, "error": "end_before_start"}
    span_days = (end - start).days
    if span_days > AMFI_HISTORY_MAX_DAYS:
        return {
            "ok": False,
            "error": "window_too_wide",
            "span_days": span_days,
            "max_days": AMFI_HISTORY_MAX_DAYS,
        }

    try:
        raw = payload
        if raw is None:
            raw = _fetch(
                AMFI_NAV_HISTORY_URL,
                params={
                    "frmdt": start.strftime("%d-%b-%Y"),
                    "todt": end.strftime("%d-%b-%Y"),
                },
            )
        if not raw:
            return {"ok": False, "error": "empty_payload"}

        rows = parse_nav_dump(raw)
        if not rows:
            return {"ok": False, "error": "no_rows_parsed", "bytes": len(raw)}

        eng = get_engine()
        with eng.connect() as conn:
            schemes, navs = _persist(conn, rows)
            _refresh_scheme_date_bounds(conn)
            conn.commit()

        return {
            "ok": True,
            "engine_version": _ENGINE_VERSION,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "rows_parsed": len(rows),
            "schemes_written": schemes,
            "navs_written": navs,
        }
    except Exception as exc:
        log.exception("backfill_nav_history failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------- reads


def fetch_scheme(scheme_code: str) -> dict | None:
    """One scheme's metadata. Returns None on failure or absence."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT * FROM amfi_scheme WHERE scheme_code = :code"),
                {"code": str(scheme_code)},
            ).fetchone()
        return dict(row._mapping) if row else None
    except Exception as exc:
        log.warning("fetch_scheme(%s) failed: %s", scheme_code, exc)
        return None


def fetch_nav_series(
    scheme_code: str,
    start: date | None = None,
    end: date | None = None,
) -> list[dict]:
    """NAV history for a scheme, oldest first. Returns [] on failure."""
    try:
        clauses = ["scheme_code = :code"]
        params: dict = {"code": str(scheme_code)}
        if start is not None:
            clauses.append("nav_date >= :start")
            params["start"] = start.isoformat()
        if end is not None:
            clauses.append("nav_date <= :end")
            params["end"] = end.isoformat()

        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT nav_date, nav FROM amfi_nav_daily "
                    f"WHERE {' AND '.join(clauses)} ORDER BY nav_date ASC"
                ),
                params,
            ).fetchall()
        return [{"nav_date": r[0], "nav": float(r[1])} for r in rows]
    except Exception as exc:
        log.warning("fetch_nav_series(%s) failed: %s", scheme_code, exc)
        return []


def list_scheme_slugs(limit: int = 45_000) -> list[str]:
    """Indexable scheme slugs, alphabetical. Returns [] on failure.

    Only schemes that actually have a NAV are listed: a page for a scheme we
    cannot price wastes a crawl and disappoints a visitor.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT slug FROM amfi_scheme "
                    "WHERE slug IS NOT NULL AND last_nav_date IS NOT NULL "
                    "ORDER BY scheme_name ASC LIMIT :limit"
                ),
                {"limit": max(1, int(limit))},
            ).fetchall()
        return [r[0] for r in rows]
    except Exception as exc:
        log.warning("list_scheme_slugs failed: %s", exc)
        return []


def fetch_scheme_by_slug(slug: str) -> dict | None:
    """One scheme by its URL slug. Returns None on failure or absence.

    Backs the per-scheme public pages. Their titles are the acquisition
    surface, so the displayed name must be the real one from AMFI rather than
    a reconstruction from the slug: a slug cannot tell you that "hdfc" is an
    acronym and "top" is not.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT scheme_code, scheme_name, slug, amc_name, scheme_category "
                    "FROM amfi_scheme WHERE slug = :slug"
                ),
                {"slug": (slug or "").strip().lower()},
            ).fetchone()
        return dict(row._mapping) if row else None
    except Exception as exc:
        log.warning("fetch_scheme_by_slug(%r) failed: %s", slug, exc)
        return None


def search_schemes(query: str, limit: int = 20) -> list[dict]:
    """Scheme search for the public calculator. Returns [] on failure."""
    term = (query or "").strip()
    if len(term) < 2:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT scheme_code, scheme_name, slug, amc_name, last_nav_date
                    FROM amfi_scheme
                    WHERE LOWER(scheme_name) LIKE :pattern
                    ORDER BY LENGTH(scheme_name) ASC, scheme_name ASC
                    LIMIT :limit
                    """
                ),
                {"pattern": f"%{term.lower()}%", "limit": max(1, min(int(limit), 50))},
            ).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as exc:
        log.warning("search_schemes(%r) failed: %s", query, exc)
        return []
