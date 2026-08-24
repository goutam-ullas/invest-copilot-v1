"""Two more legs for the century layer, and a correction.

The century view shipped with three legs — equity, long bond, bill — on
the stated grounds that no gold or commodity series reaches back to 1870.
Checked against what is actually on disk, that was wrong for one and
overstated for the other.

**Commodities reach back to 1877.** AQR's *Commodities for the Long Run*
(Levine, Ooi, Richardson and Sasseville, FAJ 2018) publishes monthly
returns for an equal-weight commodity futures portfolio from February 1877.
The file was downloaded during the fund research and never ingested.

**Gold reaches back to 1971, not 1870 and not 1960.** The World Bank
commodity series carries a monthly gold price from 1960, but the decade
before 1971 is not an investable return: the dollar was *defined* as a
weight of gold under Bretton Woods, so the price barely moved by
construction, and private ownership was illegal for Americans from 1933
until 1974. Ingesting from 1960 would put a near-zero-volatility asset in
the table that nobody could have held.

Both need care to become total returns:

**AQR publishes excess returns.** Excess of cash. Adding them to a
portfolio as though they were total returns understates the sleeve by the
entire short rate — which across the 1980s is several percent a year
compounding. They are re-based onto the US bill series from the same
table, and the approximation involved is stated rather than buried: the
monthly excesses are compounded to an annual figure and then applied over
the annual bill rate, which is not identical to compounding monthly totals
and is close enough to be honest about.

**Gold has no yield**, so its price change is its total return, and that
part needs no adjustment at all.

Both series are global rather than per-country, so they are stored against
``WLD``. Callers that need a country's equity alongside them have to know
to look in both places, which `century.returns` now does.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "century_extend:v1"

GLOBAL_COUNTRY = "WLD"

AQR_SOURCE = "aqr-commodities-for-the-long-run"
AQR_VINTAGE = "FAJ2018"
AQR_FILE = (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
    "/d4-extended-sources-v1/aqr_commodities/commodities-long-run-monthly.xlsx"
)
AQR_SHEET = "Commodities for the Long Run"
AQR_HEADER_ROW = 11
AQR_EXCESS_COL = 1  # "Excess return of equal-weight commodities portfolio"

GOLD_SOURCE = "world-bank-commodity-markets"
GOLD_VINTAGE = "CMO-monthly"
GOLD_FILE = (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
    "/d4-extended-sources-v1/world_bank_gold/CMO-Historical-Data-Monthly.xlsx"
)
GOLD_SHEET = "Monthly Prices"

# Before this, the gold price was a policy setting rather than a market.
GOLD_FIRST_YEAR = 1971
GOLD_PEG_NOTE = (
    "Gold begins in 1971. The World Bank price runs from 1960, but under "
    "Bretton Woods the dollar was defined as a weight of gold, so the price "
    "was a policy setting rather than a market — and Americans could not "
    "legally hold it between 1933 and 1974."
)

AQR_EXCESS_NOTE = (
    "AQR publishes excess returns over cash. These are re-based onto the US "
    "bill series to become total returns: compounding the monthly excesses to "
    "an annual figure and applying it over that year's bill rate. That is not "
    "identical to compounding monthly total returns, and the difference is "
    "second-order next to omitting the short rate entirely."
)

# Months with fewer observations than this cannot make a year.
MIN_MONTHS_IN_YEAR = 10


def _repo_root() -> Path:
    configured = os.getenv("FUND_DOCS_ROOT")
    if configured:
        return Path(configured)
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "docs" / "fund").is_dir():
            return parent
    return here.parents[4]


def _load_sheet(relative: str, sheet: str):
    path = _repo_root() / relative
    if not path.exists():
        return None, f"missing:{relative}"
    try:
        import openpyxl
    except ImportError:
        return None, "openpyxl_not_installed"
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        return wb[sheet], None
    except Exception as exc:
        return None, f"unreadable:{exc}"


def _us_bill_rates(conn) -> dict[int, float]:
    rows = conn.execute(text(
        "SELECT year, nominal_return FROM asset_return_annual "
        "WHERE country_iso = 'USA' AND asset_class = 'bill' AND nominal_return IS NOT NULL"
    )).fetchall()
    return {int(r._mapping["year"]): float(r._mapping["nominal_return"]) for r in rows}


def _us_inflation(conn) -> dict[int, float]:
    rows = conn.execute(text(
        "SELECT year, nominal_return FROM asset_return_annual "
        "WHERE country_iso = 'USA' AND asset_class = 'inflation' AND nominal_return IS NOT NULL"
    )).fetchall()
    return {int(r._mapping["year"]): float(r._mapping["nominal_return"]) for r in rows}


def parse_commodities() -> tuple[dict[int, float], str | None]:
    """Annual compounded *excess* returns, by year."""
    ws, err = _load_sheet(AQR_FILE, AQR_SHEET)
    if ws is None:
        return {}, err

    by_year: dict[int, list[float]] = {}
    for row in ws.iter_rows(min_row=AQR_HEADER_ROW + 1, max_col=AQR_EXCESS_COL + 1, values_only=True):
        stamp, value = row[0], row[AQR_EXCESS_COL]
        if stamp is None or value is None:
            continue
        year = getattr(stamp, "year", None)
        if year is None:
            text_stamp = str(stamp)[:4]
            year = int(text_stamp) if text_stamp.isdigit() else None
        if year is None:
            continue
        try:
            by_year.setdefault(int(year), []).append(float(value))
        except (TypeError, ValueError):
            continue

    annual: dict[int, float] = {}
    for year, months in by_year.items():
        # A part-year cannot be an annual return.
        if len(months) < MIN_MONTHS_IN_YEAR:
            continue
        growth = 1.0
        for m in months:
            growth *= (1.0 + m)
        annual[year] = growth - 1.0
    return annual, None


def parse_gold() -> tuple[dict[int, float], str | None]:
    """Annual price returns from the December-to-December gold price."""
    ws, err = _load_sheet(GOLD_FILE, GOLD_SHEET)
    if ws is None:
        return {}, err

    rows = list(ws.iter_rows(min_row=1, max_row=8, values_only=True))
    gold_col = None
    header_row = None
    for index, row in enumerate(rows):
        for col, cell in enumerate(row or []):
            if isinstance(cell, str) and cell.strip().lower() == "gold":
                gold_col, header_row = col, index + 1
                break
        if gold_col is not None:
            break
    if gold_col is None:
        return {}, "gold_column_not_found"

    monthly: dict[str, float] = {}
    for row in ws.iter_rows(min_row=header_row + 2, values_only=True):
        stamp = row[0]
        if not stamp or gold_col >= len(row):
            continue
        value = row[gold_col]
        if value in (None, "", ".."):
            continue
        label = str(stamp).strip()
        if "M" not in label:
            continue
        year_part, _, month_part = label.partition("M")
        if not (year_part.isdigit() and month_part.isdigit()):
            continue
        try:
            monthly[f"{int(year_part):04d}-{int(month_part):02d}"] = float(value)
        except (TypeError, ValueError):
            continue

    # Year-end to year-end, so a year needs both ends present.
    decembers = {
        int(key[:4]): price for key, price in monthly.items() if key.endswith("-12")
    }
    annual: dict[int, float] = {}
    for year in sorted(decembers):
        prev = decembers.get(year - 1)
        if prev and prev > 0 and year >= GOLD_FIRST_YEAR:
            annual[year] = decembers[year] / prev - 1.0
    return annual, None


def run_extend() -> dict:
    """Land both legs. Always returns {"ok": bool, ...}; never raises."""
    try:
        commodities, commodity_err = parse_commodities()
        gold, gold_err = parse_gold()
        if not commodities and not gold:
            return {
                "ok": False, "error": "no_series_parsed",
                "commodities_error": commodity_err, "gold_error": gold_err,
            }

        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        conflict = (
            "ON CONFLICT(country_iso, year, asset_class, source_vintage) DO UPDATE SET "
            "nominal_return = excluded.nominal_return, real_return = excluded.real_return"
            if is_sqlite else
            "ON CONFLICT (country_iso, year, asset_class, source_vintage) DO UPDATE SET "
            "nominal_return = EXCLUDED.nominal_return, real_return = EXCLUDED.real_return"
        )

        written = {"commodities": 0, "gold": 0}
        skipped_no_bill = 0
        with eng.connect() as conn:
            bills = _us_bill_rates(conn)
            inflation = _us_inflation(conn)

            def _insert(asset_class: str, year: int, nominal: float, source: str, vintage: str):
                infl = inflation.get(year)
                real = (1.0 + nominal) / (1.0 + infl) - 1.0 if infl is not None and infl > -1 else None
                conn.execute(
                    text(
                        "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                        "nominal_return, real_return, source, source_vintage) "
                        f"VALUES (:c, :y, :ac, :n, :r, :s, :v) {conflict}"
                    ),
                    {
                        "c": GLOBAL_COUNTRY, "y": year, "ac": asset_class,
                        "n": nominal, "r": real, "s": source, "v": vintage,
                    },
                )

            for year, excess in sorted(commodities.items()):
                bill = bills.get(year)
                if bill is None:
                    # Without the short rate these cannot become total returns,
                    # and an excess return in a total-return column is a silent
                    # understatement of the whole sleeve.
                    skipped_no_bill += 1
                    continue
                total = (1.0 + excess) * (1.0 + bill) - 1.0
                _insert("commodities", year, total, AQR_SOURCE, AQR_VINTAGE)
                written["commodities"] += 1

            for year, ret in sorted(gold.items()):
                _insert("gold", year, ret, GOLD_SOURCE, GOLD_VINTAGE)
                written["gold"] += 1

            conn.commit()

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "written": written,
            "commodities_span": (
                [min(commodities), max(commodities)] if commodities else None
            ),
            "gold_span": [min(gold), max(gold)] if gold else None,
            "skipped_commodity_years_without_bill_rate": skipped_no_bill,
            "notes": [AQR_EXCESS_NOTE, GOLD_PEG_NOTE],
        }
    except Exception as exc:
        log.exception("run_extend failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# --- Regional equity ----------------------------------------------------------
#
# The lab collapses every equity flavour into one century leg. That was a choice
# rather than a limit: JST already carries equity per country for eighteen of
# them, so US, developed-ex-US and a global blend are all derivable. Blends are
# materialised as pseudo-country rows so nothing downstream needs special cases.
#
# Equal-weight across the countries that have data that year, which is a stated
# convention rather than the only one. Cap-weighting would be better and there
# is no century market-cap series to do it with; GDP weighting would import a
# different dataset's revisions into an equity number. Equal weight is the
# choice that adds no outside data.

BLEND_COUNTRY = {"EXUS": "developed markets outside the United States", "GLB": "all covered developed markets"}
BLEND_SOURCE = "jorda-schularick-taylor-macrohistory"
BLEND_VINTAGE = "R6-equalweight"

# JST covers developed markets only. Anything that is not one of these has no
# century equivalent, and saying so beats folding it in silently.
NOT_IN_JST = (
    "JST covers eighteen developed markets. Emerging-market equity and any "
    "size or style split have no century series here, so a mix holding them "
    "is approximated by developed-market equity for this horizon."
)

# The blend needs enough countries to be a blend rather than a proxy for one.
MIN_COUNTRIES_IN_BLEND = 6


def build_regional_equity() -> dict:
    """Materialise EXUS and GLB equity as equal-weight annual blends."""
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        conflict = (
            "ON CONFLICT(country_iso, year, asset_class, source_vintage) DO UPDATE SET "
            "nominal_return = excluded.nominal_return, real_return = excluded.real_return"
            if is_sqlite else
            "ON CONFLICT (country_iso, year, asset_class, source_vintage) DO UPDATE SET "
            "nominal_return = EXCLUDED.nominal_return, real_return = EXCLUDED.real_return"
        )

        written = {"EXUS": 0, "GLB": 0}
        thin_years = 0
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT country_iso, year, nominal_return, real_return "
                "FROM asset_return_annual WHERE asset_class = 'equity' "
                "AND country_iso NOT IN ('WLD', 'EXUS', 'GLB') "
                "AND nominal_return IS NOT NULL"
            )).fetchall()

            by_year: dict[int, list[tuple[str, float, float | None]]] = {}
            for r in rows:
                m = r._mapping
                by_year.setdefault(int(m["year"]), []).append((
                    m["country_iso"], float(m["nominal_return"]),
                    float(m["real_return"]) if m["real_return"] is not None else None,
                ))

            for year, entries in sorted(by_year.items()):
                for blend, members in (
                    ("EXUS", [e for e in entries if e[0] != "USA"]),
                    ("GLB", entries),
                ):
                    if len(members) < MIN_COUNTRIES_IN_BLEND:
                        thin_years += 1
                        continue
                    nominal = sum(e[1] for e in members) / len(members)
                    reals = [e[2] for e in members if e[2] is not None]
                    real = sum(reals) / len(reals) if len(reals) >= MIN_COUNTRIES_IN_BLEND else None
                    conn.execute(
                        text(
                            "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                            "nominal_return, real_return, source, source_vintage) "
                            f"VALUES (:c, :y, 'equity', :n, :r, :s, :v) {conflict}"
                        ),
                        {
                            "c": blend, "y": year, "n": nominal, "r": real,
                            "s": BLEND_SOURCE, "v": BLEND_VINTAGE,
                        },
                    )
                    written[blend] += 1
            conn.commit()

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "written": written,
            "years_too_thin_to_blend": thin_years,
            "convention": (
                "Equal weight across the countries with data that year. Cap "
                "weighting would be better and there is no century market-cap "
                "series; GDP weighting would import another dataset's revisions "
                "into an equity number."
            ),
            "not_covered": NOT_IN_JST,
        }
    except Exception as exc:
        log.exception("build_regional_equity failed: %s", exc)
        return {"ok": False, "error": str(exc)}
