"""Pure parsing and benchmark construction for Bundesbank bond archives."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from io import BytesIO
import re
from typing import Iterable

from openpyxl import load_workbook


@dataclass(frozen=True)
class BondQuote:
    observation_date: date
    isin: str
    coupon_percent: float
    description: str
    maturity_date: date
    issue_volume_eur_bn: float
    clean_price: float
    yield_percent: float
    dirty_price: float | None
    inflation_linked: bool

    @property
    def residual_years(self) -> float:
        return (self.maturity_date - self.observation_date).days / 365.25


def _date_from_sheet(sheet) -> date:
    # Actual quote sheets are date-named. Reference sheets may contain dates in
    # their cells and must never be interpreted as contemporaneous quote sheets.
    match = re.fullmatch(r"\s*(\d{2})\.(\d{2})\.(\d{2,4})\s*", str(sheet.title))
    if not match and str(sheet.title).strip().casefold() == "renditetabelle":
        for row in sheet.iter_rows(
            min_row=1, max_row=min(4, sheet.max_row), values_only=True
        ):
            for value in row:
                if value is not None:
                    match = re.search(
                        r"\b(\d{2})\.(\d{2})\.(\d{2,4})\b", str(value)
                    )
                    if match:
                        break
            if match:
                break
    if not match:
        raise ValueError(f"workbook sheet is not a quote sheet: {sheet.title}")
    day, month, raw_year = map(int, match.groups())
    year = raw_year + 2000 if raw_year < 100 else raw_year
    return date(year, month, day)


def _as_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for pattern in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
            try:
                return datetime.strptime(value.strip(), pattern).date()
            except ValueError:
                continue
    return None


def _as_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _economically_valid_quote(quote: BondQuote) -> bool:
    """Reject clearly malformed archive cells before they enter research evidence."""
    return (
        date(1900, 1, 1) <= quote.observation_date <= date(2100, 12, 31)
        and quote.maturity_date > quote.observation_date
        and quote.residual_years <= 100.0
        and -5.0 <= quote.coupon_percent <= 25.0
        and 0.0 < quote.issue_volume_eur_bn <= 1_000.0
        and 0.0 < quote.clean_price <= 500.0
        and -20.0 <= quote.yield_percent <= 30.0
        and (quote.dirty_price is None or 0.0 < quote.dirty_price <= 500.0)
    )


def parse_bundesbank_workbook(
    body: bytes, *, expected_year_month: str | None = None
) -> list[BondQuote]:
    workbook = load_workbook(BytesIO(body), read_only=True, data_only=True)
    quotes: list[BondQuote] = []
    for sheet in workbook.worksheets:
        try:
            observation_date = _date_from_sheet(sheet)
        except ValueError:
            # Some archives carry calculation/reference tabs alongside dated quotes.
            continue
        if (
            expected_year_month is not None
            and observation_date.strftime("%Y-%m") != expected_year_month
        ):
            # Archives occasionally contain a mistitled date sheet from another
            # month. Its values belong to the archive month, not the title date.
            continue
        for row in sheet.iter_rows(values_only=True):
            values = list(row)
            if not values:
                continue
            if isinstance(values[0], str) and re.fullmatch(r"DE\d{10}", values[0]):
                isin = values[0]
                indexes = (1, 2, 3, 5, 6, 7, 8)
            elif (
                len(values) >= 12
                and values[0] == "DE000"
                and isinstance(values[1], int)
                and isinstance(values[2], (str, int))
            ):
                isin = f"{values[0]}{values[1]:06d}{values[2]}"
                indexes = (3, 4, 5, 7, 8, 9, 11)
            else:
                continue
            coupon_i, description_i, maturity_i, volume_i, price_i, yield_i, dirty_i = indexes
            maturity = _as_date(values[maturity_i])
            coupon = _as_float(values[coupon_i])
            volume = _as_float(values[volume_i])
            clean_price = _as_float(values[price_i])
            quoted_yield = _as_float(values[yield_i])
            dirty_price = _as_float(values[dirty_i])
            description = str(values[description_i] or "").strip()
            if None in (maturity, coupon, volume, clean_price, quoted_yield):
                continue
            linked = "I/L" in description.upper() or "INDEX." in description.upper()
            quote = BondQuote(
                    observation_date=observation_date,
                    isin=isin,
                    coupon_percent=float(coupon),
                    description=description,
                    maturity_date=maturity,
                    issue_volume_eur_bn=float(volume),
                    clean_price=float(clean_price),
                    yield_percent=float(quoted_yield),
                    dirty_price=dirty_price,
                    inflation_linked=linked,
                )
            if _economically_valid_quote(quote):
                quotes.append(quote)
    return quotes


def deduplicate_quotes(quotes: Iterable[BondQuote]) -> tuple[list[BondQuote], int]:
    """Remove exact duplicates and reject conflicting date/ISIN observations."""
    unique: dict[tuple[date, str], BondQuote] = {}
    duplicate_count = 0
    for quote in quotes:
        key = (quote.observation_date, quote.isin)
        prior = unique.get(key)
        if prior is None:
            unique[key] = quote
        elif prior == quote:
            duplicate_count += 1
        else:
            raise ValueError(
                "conflicting Bundesbank quote for "
                f"{quote.observation_date.isoformat()} {quote.isin}"
            )
    return sorted(unique.values(), key=lambda item: (item.observation_date, item.isin)), duplicate_count


def reconstruct_daily_benchmark(
    quotes: Iterable[BondQuote], *, target_years: float = 10.0,
    minimum_linker_years: float = 5.0, maximum_linker_years: float = 15.0,
) -> list[dict[str, object]]:
    by_date: dict[date, list[BondQuote]] = {}
    for quote in quotes:
        by_date.setdefault(quote.observation_date, []).append(quote)
    results: list[dict[str, object]] = []
    for observation_date, day_quotes in sorted(by_date.items()):
        linkers = [
            quote for quote in day_quotes
            if quote.inflation_linked
            and minimum_linker_years <= quote.residual_years <= maximum_linker_years
        ]
        if not linkers:
            continue
        linker = min(
            linkers,
            key=lambda quote: (
                abs(quote.residual_years - target_years),
                -quote.issue_volume_eur_bn,
                quote.isin,
            ),
        )
        nominals = sorted(
            (quote for quote in day_quotes if not quote.inflation_linked),
            key=lambda quote: quote.residual_years,
        )
        lower = [quote for quote in nominals if quote.residual_years <= linker.residual_years]
        upper = [quote for quote in nominals if quote.residual_years >= linker.residual_years]
        if not lower or not upper:
            continue
        left, right = lower[-1], upper[0]
        if left.isin == right.isin:
            nominal_yield = left.yield_percent
        else:
            span = right.residual_years - left.residual_years
            if span <= 0:
                continue
            weight = (linker.residual_years - left.residual_years) / span
            nominal_yield = left.yield_percent + weight * (
                right.yield_percent - left.yield_percent
            )
        results.append(
            {
                "observation_date": observation_date.isoformat(),
                "linker_isin": linker.isin,
                "linker_description": linker.description,
                "linker_maturity": linker.maturity_date.isoformat(),
                "linker_residual_years": linker.residual_years,
                "linker_issue_volume_eur_bn": linker.issue_volume_eur_bn,
                "real_yield_percent": linker.yield_percent,
                "nominal_left_isin": left.isin,
                "nominal_left_years": left.residual_years,
                "nominal_right_isin": right.isin,
                "nominal_right_years": right.residual_years,
                "matched_nominal_yield_percent": nominal_yield,
                "derived_breakeven_percent": nominal_yield - linker.yield_percent,
            }
        )
    return results


def month_end_rows(rows: Iterable[dict[str, object]]) -> list[dict[str, object]]:
    latest: dict[str, dict[str, object]] = {}
    for row in rows:
        month = str(row["observation_date"])[:7]
        if month not in latest or str(row["observation_date"]) > str(
            latest[month]["observation_date"]
        ):
            latest[month] = row
    return [latest[key] for key in sorted(latest)]


def quote_to_dict(quote: BondQuote) -> dict[str, object]:
    row = asdict(quote)
    row["observation_date"] = quote.observation_date.isoformat()
    row["maturity_date"] = quote.maturity_date.isoformat()
    row["residual_years"] = quote.residual_years
    return row


__all__ = (
    "BondQuote",
    "deduplicate_quotes",
    "month_end_rows",
    "parse_bundesbank_workbook",
    "quote_to_dict",
    "reconstruct_daily_benchmark",
)
