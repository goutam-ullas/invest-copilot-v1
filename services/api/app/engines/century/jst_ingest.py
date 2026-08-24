"""Ingest the Jorda-Schularick-Taylor macrohistory returns into the warehouse.

The distinction this module exists to settle is between *permission* and
*possession*. The licence question was answered elsewhere; what was missing
was that the deep history had never been landed in a queryable form. The
frontier results lived as computed JSON artifacts, which means they could
be displayed and could not be re-derived, extended, or argued with.

Four things are computed here rather than stored raw, and each is a place
where getting it wrong would be invisible downstream.

**Inflation from a CPI level.** JST publishes a CPI index, not a rate. The
year-over-year change is only meaningful across consecutive years, so a gap
in the index breaks the chain and the inflation for the year after a gap is
left null rather than spanning it. A silently-spanned gap would show up as
one enormous inflation year and would quietly poison every real return
computed from it.

**Real returns paired at the source.** Deflating happens here, against the
same country's own inflation for the same year, so a caller can never pair
a Dutch nominal return with American inflation.

**Bills are a rate, not a total return.** JST's bill series is the annual
short rate. For a portfolio that rolls bills this is the return, which is
why it is admitted at all — but the difference is recorded in
`asset_return_series.caveat` rather than left for a reader to assume.

**Zero parsed rows is a failure, not an empty success.** A source file that
moves or changes shape produces an empty parse, and an empty parse that
returns ``ok`` writes nothing while reporting success.
"""

from __future__ import annotations

import csv
import logging
import os
from pathlib import Path

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "century_jst_ingest:v1"

SOURCE = "jorda-schularick-taylor-macrohistory"
SOURCE_VINTAGE = "R6"

# Where the normalized extract lives. Kept out of the repo: it is licensed
# source data, not code.
DEFAULT_CSV = (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
    "/d4-source-data/jst-d4-normalized.csv"
)

# CSV column -> asset class stored. Inflation is derived, not read.
_COLUMN_CLASS = {
    "eq_tr": "equity",
    "bond_tr": "bond_long",
    "bill_rate": "bill",
}

SERIES_DEFINITIONS = [
    {
        "asset_class": "equity",
        "display_name": "Equity",
        "definition": (
            "Broad domestic equity total return, capital gain plus dividends, "
            "annual, nominal, in local currency."
        ),
        "is_total_return": 1,
        "caveat": None,
    },
    {
        "asset_class": "bond_long",
        "display_name": "Long government bond",
        "definition": (
            "Long-dated central government bond total return, coupon plus price "
            "change, annual, nominal, in local currency."
        ),
        "is_total_return": 1,
        "caveat": None,
    },
    {
        "asset_class": "bill",
        "display_name": "Short government bill",
        "definition": "Annual short-term government bill rate, nominal, local currency.",
        "is_total_return": 0,
        "caveat": (
            "This is a rate, not a measured total return. It equals the return of a "
            "portfolio that rolls bills continuously, which is how it is used here, "
            "but it is not a traded price series."
        ),
    },
    {
        "asset_class": "inflation",
        "display_name": "Consumer price inflation",
        "definition": (
            "Year-over-year change in the consumer price index. Derived from the "
            "published index level; null across any gap in that index."
        ),
        "is_total_return": 0,
        "caveat": "Not an asset. Stored alongside so real returns are reproducible.",
    },
]

# Absent from this source, and named so the absence cannot be mistaken for a
# lookup failure by anything reading coverage.
NOT_IN_SOURCE = ("gold", "real_estate", "corporate_credit")


def _resolve_csv_path() -> Path | None:
    configured = os.getenv("CENTURY_JST_CSV")
    if configured:
        p = Path(configured)
        return p if p.exists() else None
    # Walk up looking for the repo root, so this works from a worktree.
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / DEFAULT_CSV
        if candidate.exists():
            return candidate
    return None


def _to_float(raw: str) -> float | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return None if value != value else value  # reject NaN


def parse_rows(csv_path: Path) -> list[dict]:
    """Parse the extract into observation rows. Returns [] on any failure."""
    try:
        with csv_path.open(newline="") as fh:
            raw = list(csv.DictReader(fh))
    except Exception as exc:
        log.warning("century ingest: cannot read %s: %s", csv_path, exc)
        return []

    # Group by country so inflation can be chained within a country only.
    by_country: dict[str, list[dict]] = {}
    for row in raw:
        iso = (row.get("iso") or "").strip().upper()
        year_raw = (row.get("year") or "").strip()
        if not iso or not year_raw.isdigit():
            continue
        by_country.setdefault(iso, []).append(row)

    out: list[dict] = []
    for iso, rows in by_country.items():
        rows.sort(key=lambda r: int(r["year"]))
        prev_year: int | None = None
        prev_cpi: float | None = None

        for row in rows:
            year = int(row["year"])
            cpi = _to_float(row.get("cpi", ""))

            inflation: float | None = None
            if (
                cpi is not None
                and prev_cpi is not None
                and prev_cpi > 0
                and prev_year == year - 1
            ):
                inflation = cpi / prev_cpi - 1.0

            for column, asset_class in _COLUMN_CLASS.items():
                nominal = _to_float(row.get(column, ""))
                if nominal is None:
                    continue
                real = None
                if inflation is not None and inflation > -1.0:
                    real = (1.0 + nominal) / (1.0 + inflation) - 1.0
                out.append({
                    "country_iso": iso,
                    "year": year,
                    "asset_class": asset_class,
                    "nominal_return": nominal,
                    "real_return": real,
                })

            if inflation is not None:
                out.append({
                    "country_iso": iso,
                    "year": year,
                    "asset_class": "inflation",
                    "nominal_return": inflation,
                    "real_return": None,
                })

            if cpi is not None:
                prev_cpi = cpi
                prev_year = year

    return out


def _persist_series_definitions(conn) -> None:
    for spec in SERIES_DEFINITIONS:
        existing = conn.execute(
            text("SELECT id FROM asset_return_series WHERE asset_class = :ac"),
            {"ac": spec["asset_class"]},
        ).first()
        if existing:
            conn.execute(
                text(
                    "UPDATE asset_return_series SET display_name = :dn, "
                    "definition = :df, is_total_return = :tr, caveat = :cv "
                    "WHERE asset_class = :ac"
                ),
                {
                    "ac": spec["asset_class"], "dn": spec["display_name"],
                    "df": spec["definition"], "tr": spec["is_total_return"],
                    "cv": spec["caveat"],
                },
            )
        else:
            conn.execute(
                text(
                    "INSERT INTO asset_return_series "
                    "(asset_class, display_name, definition, is_total_return, caveat) "
                    "VALUES (:ac, :dn, :df, :tr, :cv)"
                ),
                {
                    "ac": spec["asset_class"], "dn": spec["display_name"],
                    "df": spec["definition"], "tr": spec["is_total_return"],
                    "cv": spec["caveat"],
                },
            )


def run_ingest(csv_path: str | None = None) -> dict:
    """Load the deep history. Always returns {"ok": bool, ...}; never raises."""
    try:
        path = Path(csv_path) if csv_path else _resolve_csv_path()
        if path is None or not path.exists():
            return {
                "ok": False,
                "error": "source_not_found",
                "detail": (
                    "JST extract not present. Set CENTURY_JST_CSV to its path. "
                    "This is licensed source data and is not committed."
                ),
            }

        rows = parse_rows(path)
        if not rows:
            # A clean read that yields nothing means the file changed shape.
            return {"ok": False, "error": "no_rows_parsed", "source": str(path)}

        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        written = 0
        with eng.connect() as conn:
            _persist_series_definitions(conn)

            if is_sqlite:
                stmt = text(
                    "INSERT INTO asset_return_annual "
                    "(country_iso, year, asset_class, nominal_return, real_return, "
                    " source, source_vintage) "
                    "VALUES (:c, :y, :ac, :nom, :real, :src, :vin) "
                    "ON CONFLICT(country_iso, year, asset_class, source_vintage) "
                    "DO UPDATE SET nominal_return = excluded.nominal_return, "
                    "real_return = excluded.real_return"
                )
            else:
                stmt = text(
                    "INSERT INTO asset_return_annual "
                    "(country_iso, year, asset_class, nominal_return, real_return, "
                    " source, source_vintage) "
                    "VALUES (:c, :y, :ac, :nom, :real, :src, :vin) "
                    "ON CONFLICT (country_iso, year, asset_class, source_vintage) "
                    "DO UPDATE SET nominal_return = EXCLUDED.nominal_return, "
                    "real_return = EXCLUDED.real_return"
                )

            for row in rows:
                conn.execute(stmt, {
                    "c": row["country_iso"], "y": row["year"],
                    "ac": row["asset_class"], "nom": row["nominal_return"],
                    "real": row["real_return"],
                    "src": SOURCE, "vin": SOURCE_VINTAGE,
                })
                written += 1
            conn.commit()

        years = [r["year"] for r in rows]
        return {
            "ok": True,
            "rows_written": written,
            "countries": len({r["country_iso"] for r in rows}),
            "year_min": min(years),
            "year_max": max(years),
            "source": SOURCE,
            "source_vintage": SOURCE_VINTAGE,
            "absent_from_source": list(NOT_IN_SOURCE),
        }
    except Exception as exc:
        log.exception("century ingest failed: %s", exc)
        return {"ok": False, "error": str(exc)}
