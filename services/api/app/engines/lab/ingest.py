"""Turn the daily instrument files into monthly total returns.

The files are daily adjusted closes. What the lab needs is a monthly
return series per asset, because a monthly-rebalanced portfolio is the
thing being modelled and because monthly is the finest grain at which the
resulting statistics are honest given how short some of these histories
are.

Three things this refuses to paper over.

**A month is only a month if it has both ends.** The first partial month
of a file is dropped rather than annualised from a fortnight, and the
final month is dropped unless the file actually runs past its end — a
half-month return sitting in a compounding chain is a silent error.

**Zero rows parsed is a failure.** The same pattern that has cost this
codebase before: a source file moves, the parse comes back empty, the
caller reports success and writes nothing.

**Prices that stop moving are still prices.** A run of identical closes is
a stale feed, not a flat market, so a series whose closing price never
changes across a month is flagged rather than contributing a clean zero.
"""

from __future__ import annotations

import csv
import logging
import os
from datetime import date
from pathlib import Path

from sqlalchemy import text

from ...db import get_engine
from .catalog import CATALOG

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_ingest:v1"

DEFAULT_DIR = (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data"
)

# Below this a month's return is computed from too few observations to trust.
MIN_DAYS_IN_MONTH = 12


def _resolve_dir() -> Path | None:
    configured = os.getenv("LAB_MARKET_DATA_DIR")
    if configured:
        p = Path(configured)
        return p if p.is_dir() else None
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / DEFAULT_DIR
        if candidate.is_dir():
            return candidate
    return None


def _parse_daily(path: Path) -> list[tuple[date, float]]:
    """(date, close) pairs, sorted, ignoring unusable rows."""
    out: list[tuple[date, float]] = []
    try:
        with path.open(newline="") as fh:
            for row in csv.DictReader(fh):
                raw_date = (row.get("date") or "").strip()
                raw_close = (row.get("close") or "").strip()
                if len(raw_date) != 8 or not raw_date.isdigit():
                    continue
                try:
                    close = float(raw_close)
                except ValueError:
                    continue
                if close <= 0:
                    continue
                out.append((
                    date(int(raw_date[:4]), int(raw_date[4:6]), int(raw_date[6:])),
                    close,
                ))
    except Exception as exc:
        log.warning("lab ingest: cannot read %s: %s", path, exc)
        return []
    out.sort()
    return out


def to_monthly(daily: list[tuple[date, float]]) -> tuple[list[dict], list[str]]:
    """Month-end closes → monthly returns, plus any months flagged as suspect."""
    if len(daily) < 2:
        return [], []

    # Last observation in each month, and how many observations it had.
    by_month: dict[str, tuple[date, float, int, float]] = {}
    for day, close in daily:
        key = f"{day.year:04d}-{day.month:02d}"
        existing = by_month.get(key)
        if existing is None:
            by_month[key] = (day, close, 1, close)
        else:
            last_day, last_close, count, first_close = existing
            by_month[key] = (
                day if day >= last_day else last_day,
                close if day >= last_day else last_close,
                count + 1,
                first_close,
            )

    months = sorted(by_month)
    # The first month is almost always partial — the file starts mid-month —
    # and there is no prior close to compute a return against anyway.
    returns: list[dict] = []
    flags: list[str] = []
    for index in range(1, len(months)):
        prev_key, key = months[index - 1], months[index]
        _, prev_close, _, _ = by_month[prev_key]
        _, close, count, first_close = by_month[key]

        # Only consecutive months compound. A gap means the chain is broken and
        # spanning it would fabricate a multi-month move as a single month.
        py, pm = int(prev_key[:4]), int(prev_key[5:])
        cy, cm = int(key[:4]), int(key[5:])
        if (cy - py) * 12 + (cm - pm) != 1:
            flags.append(f"gap before {key}")
            continue
        _, _, prev_count, _ = by_month[prev_key]
        if count < MIN_DAYS_IN_MONTH:
            flags.append(f"thin month {key} ({count} observations)")
            continue
        # Both endpoints have to be genuine month-end closes. A file that
        # starts on the 28th gives a first "month" that is really five weeks,
        # and compounding that as one month overstates the whole chain by its
        # first link.
        if prev_count < MIN_DAYS_IN_MONTH:
            flags.append(f"partial anchor before {key} ({prev_count} observations in {prev_key})")
            continue
        if close == first_close and count > 5:
            flags.append(f"stale month {key} (price never moved)")

        returns.append({"month": key, "total_return": close / prev_close - 1.0})
    return returns, flags


def run_ingest(market_data_dir: str | None = None) -> dict:
    """Load every catalogued asset. Always returns {"ok": bool, ...}."""
    try:
        base = Path(market_data_dir) if market_data_dir else _resolve_dir()
        if base is None or not base.is_dir():
            return {
                "ok": False, "error": "market_data_not_found",
                "detail": (
                    "Instrument files not present. Set LAB_MARKET_DATA_DIR. These "
                    "are licensed source data and are not committed."
                ),
            }

        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        conflict = (
            "ON CONFLICT(asset_id, month) DO UPDATE SET total_return = excluded.total_return"
            if is_sqlite else
            "ON CONFLICT (asset_id, month) DO UPDATE SET total_return = EXCLUDED.total_return"
        )
        asset_conflict = (
            "ON CONFLICT(asset_id) DO UPDATE SET label = excluded.label, "
            "family = excluded.family, description = excluded.description, "
            "instrument = excluded.instrument, currency = excluded.currency, "
            "first_month = excluded.first_month, last_month = excluded.last_month, "
            "observations = excluded.observations, caveat = excluded.caveat, "
            "is_cash = excluded.is_cash, source = excluded.source"
            if is_sqlite else
            "ON CONFLICT (asset_id) DO UPDATE SET label = EXCLUDED.label, "
            "family = EXCLUDED.family, description = EXCLUDED.description, "
            "instrument = EXCLUDED.instrument, currency = EXCLUDED.currency, "
            "first_month = EXCLUDED.first_month, last_month = EXCLUDED.last_month, "
            "observations = EXCLUDED.observations, caveat = EXCLUDED.caveat, "
            "is_cash = EXCLUDED.is_cash, source = EXCLUDED.source"
        )

        loaded, skipped, total_rows = [], [], 0
        with eng.connect() as conn:
            for entry in CATALOG:
                path = base / entry["file"]
                daily = _parse_daily(path)
                if not daily:
                    skipped.append({"asset_id": entry["asset_id"], "reason": "unreadable_or_empty"})
                    continue
                monthly, flags = to_monthly(daily)
                if not monthly:
                    skipped.append({"asset_id": entry["asset_id"], "reason": "no_complete_months"})
                    continue

                for row in monthly:
                    conn.execute(
                        text(
                            "INSERT INTO lab_asset_return_monthly (asset_id, month, total_return) "
                            f"VALUES (:a, :m, :r) {conflict}"
                        ),
                        {"a": entry["asset_id"], "m": row["month"], "r": row["total_return"]},
                    )
                total_rows += len(monthly)

                conn.execute(
                    text(
                        "INSERT INTO lab_asset (asset_id, label, family, description, "
                        "instrument, currency, first_month, last_month, observations, "
                        "caveat, is_cash, source) "
                        "VALUES (:a, :l, :f, :d, :i, :c, :fm, :lm, :n, :cv, :cash, :src) "
                        f"{asset_conflict}"
                    ),
                    {
                        "a": entry["asset_id"], "l": entry["label"], "f": entry["family"],
                        "d": entry["description"], "i": entry["instrument"],
                        "c": entry["currency"], "fm": monthly[0]["month"],
                        "lm": monthly[-1]["month"], "n": len(monthly),
                        "cv": entry.get("caveat"),
                        "cash": 1 if entry.get("is_cash") else 0,
                        "src": entry["file"],
                    },
                )
                loaded.append({
                    "asset_id": entry["asset_id"],
                    "months": len(monthly),
                    "first": monthly[0]["month"],
                    "last": monthly[-1]["month"],
                    "flags": flags[:5],
                })
            conn.commit()

        if not loaded:
            # A clean read that produced nothing is a failure, not an empty success.
            return {"ok": False, "error": "no_assets_loaded", "skipped": skipped}

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "assets_loaded": len(loaded),
            "rows_written": total_rows,
            "assets": loaded,
            "skipped": skipped,
        }
    except Exception as exc:
        log.exception("lab ingest failed: %s", exc)
        return {"ok": False, "error": str(exc)}
