"""Pure reconstruction helpers for T1 point-in-time market features."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import date, datetime
from html.parser import HTMLParser
from io import BytesIO
from typing import Any, Iterable, Mapping

from openpyxl import load_workbook


def _date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        try:
            return datetime.strptime(raw, "%m/%d/%Y").date()
        except ValueError as exc:
            raise ValueError(f"invalid date: {value}") from exc


def _number(value: Any, *, positive: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError("boolean is not numeric evidence")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid numeric evidence") from exc
    if not math.isfinite(result) or (positive and result <= 0):
        raise ValueError("nonfinite or out-of-range numeric evidence")
    return result


def parse_fmp_prices(raw: bytes, symbol: str) -> dict[date, float]:
    payload = json.loads(raw)
    if not isinstance(payload, list) or not payload:
        raise ValueError("price payload must be a nonempty list")
    result: dict[date, float] = {}
    for row in payload:
        if not isinstance(row, Mapping) or str(row.get("symbol")) != symbol:
            raise ValueError("price row symbol or shape differs")
        day = _date(row.get("date"))
        close = _number(row.get("close"), positive=True)
        if day in result and result[day] != close:
            raise ValueError("conflicting duplicate close")
        result[day] = close
    return result


def parse_fmp_splits(raw: bytes, symbol: str) -> dict[date, float]:
    payload = json.loads(raw)
    if not isinstance(payload, list):
        raise ValueError("split payload must be a list")
    result: dict[date, float] = {}
    for row in payload:
        if not isinstance(row, Mapping):
            raise ValueError("split row shape differs")
        row_symbol = row.get("symbol")
        if row_symbol is not None and str(row_symbol) != symbol:
            raise ValueError("split row symbol differs")
        day = _date(row.get("date"))
        factor = _number(row.get("numerator"), positive=True) / _number(
            row.get("denominator"), positive=True
        )
        if day in result and result[day] != factor:
            raise ValueError("conflicting duplicate split")
        result[day] = factor
    return result


def parse_dbc_distributions(raw: bytes) -> dict[date, float]:
    payload = json.loads(raw)
    rows = payload.get("distributions") if isinstance(payload, Mapping) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("DBC distribution payload is empty")
    return _distribution_map(
        (_date(row.get("exDate")), _number(row.get("distributionAmountPerUnit")))
        for row in rows if isinstance(row, Mapping)
    )


class _DistributionProps(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.props: list[str] = []

    def handle_starttag(self, _tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("componentkey") == "DistributionV3" and values.get("componentprops"):
            self.props.append(str(values["componentprops"]))


def parse_efa_distributions(raw: bytes) -> dict[date, float]:
    parser = _DistributionProps()
    parser.feed(raw.decode("utf-8"))
    if len(parser.props) != 1:
        raise ValueError("EFA distribution component is ambiguous")
    payload = json.loads(parser.props[0])
    columns = {item.get("name"): item for item in payload.get("distributionTableData", [])}
    dates = columns.get("exDate", {}).get("formattedValue")
    values = columns.get("totalDistribution", {}).get("formattedValue")
    if not isinstance(dates, list) or not isinstance(values, list) or len(dates) != len(values):
        raise ValueError("EFA distribution columns are incomplete")
    return _distribution_map(
        (date.fromisoformat(f"{int(raw_day):08d}"[:4] + "-" + f"{int(raw_day):08d}"[4:6] + "-" + f"{int(raw_day):08d}"[6:]), _number(raw_value))
        for raw_day, raw_value in zip(columns["exDate"]["value"], values, strict=True)
    )


def parse_spy_distributions(raw: bytes) -> dict[date, float]:
    workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    sheet = workbook["dividend"]
    rows = sheet.iter_rows(values_only=True)
    header = [str(value).strip() if value is not None else "" for value in next(rows)]
    required = (
        "TICKER", "EX-DATE", "DIVIDEND ($)",
        "SHORT TERM CAPITAL GAIN ($)", "LONG TERM CAPITAL GAIN ($)",
    )
    positions = {name: header.index(name) for name in required}
    values: list[tuple[date, float]] = []
    for row in rows:
        if str(row[positions["TICKER"]] or "").strip() != "SPY":
            continue
        components = [
            row[positions["DIVIDEND ($)"]],
            row[positions["SHORT TERM CAPITAL GAIN ($)"]],
            row[positions["LONG TERM CAPITAL GAIN ($)"]],
        ]
        if all(value in (None, "") for value in components):
            continue
        amount = sum(_number(value) for value in components if value not in (None, ""))
        values.append((_date(row[positions["EX-DATE"]]), amount))
    if not values:
        raise ValueError("SPY distributions are absent")
    return _distribution_map(values)


def _distribution_map(values: Iterable[tuple[date, float]]) -> dict[date, float]:
    result: defaultdict[date, float] = defaultdict(float)
    for day, amount in values:
        if amount < 0:
            raise ValueError("negative distribution")
        result[day] += amount
    return dict(sorted(result.items()))


def build_total_return_levels(
    prices: Mapping[date, float],
    distributions: Mapping[date, float],
    splits: Mapping[date, float],
) -> dict[date, float]:
    days = sorted(prices)
    if len(days) < 2:
        raise ValueError("price history is too short")
    unbound = [day for day in splits if days[0] <= day <= days[-1] and day not in prices]
    if unbound:
        raise ValueError("in-window split lacks an exact close")
    unbound_distributions = [
        day for day in distributions
        if days[0] <= day <= days[-1] and (day not in prices or day == days[0])
    ]
    if unbound_distributions:
        raise ValueError("in-window distribution lacks a usable exact close")
    levels = {days[0]: 1.0}
    previous = _number(prices[days[0]], positive=True)
    level = 1.0
    for day in days[1:]:
        close = _number(prices[day], positive=True)
        factor = _number(splits.get(day, 1.0), positive=True)
        cash = _number(distributions.get(day, 0.0))
        gross = (close * factor + cash) / previous
        if not math.isfinite(gross) or gross <= 0:
            raise ValueError("invalid reconstructed gross return")
        level *= gross
        levels[day] = level
        previous = close
    return levels


def monthly_eur_levels(
    usd_levels: Mapping[date, float], fx_usd_per_eur: Mapping[date, float]
) -> dict[str, dict[str, Any]]:
    shared = sorted(set(usd_levels) & set(fx_usd_per_eur))
    grouped: dict[str, list[date]] = defaultdict(list)
    for day in shared:
        grouped[day.strftime("%Y-%m")].append(day)
    result = {}
    for month, days in sorted(grouped.items()):
        day = days[-1]
        result[month] = {
            "source_date": day.isoformat(),
            "eur_total_return_level": _number(usd_levels[day], positive=True)
            / _number(fx_usd_per_eur[day], positive=True),
        }
    return result


def common_monthly_eur_levels(
    usd_levels: Mapping[str, Mapping[date, float]],
    fx_usd_per_eur: Mapping[date, float],
) -> dict[str, dict[str, dict[str, Any]]]:
    if not usd_levels:
        raise ValueError("core asset levels are empty")
    shared = set(fx_usd_per_eur)
    for levels in usd_levels.values():
        shared &= set(levels)
    grouped: dict[str, list[date]] = defaultdict(list)
    for day in sorted(shared):
        grouped[day.strftime("%Y-%m")].append(day)
    if not grouped:
        raise ValueError("core assets and FX have no shared monthly dates")
    result = {symbol: {} for symbol in usd_levels}
    for month, days in sorted(grouped.items()):
        day = days[-1]
        fx = _number(fx_usd_per_eur[day], positive=True)
        for symbol, levels in usd_levels.items():
            result[symbol][month] = {
                "source_date": day.isoformat(),
                "eur_total_return_level": _number(levels[day], positive=True) / fx,
            }
    return result


def six_month_returns(monthly: Mapping[str, Mapping[str, Any]]) -> dict[str, float]:
    result = {}
    for month, row in sorted(monthly.items()):
        year, number = map(int, month.split("-"))
        prior_number = number - 6
        prior_year = year
        while prior_number <= 0:
            prior_number += 12
            prior_year -= 1
        prior = f"{prior_year:04d}-{prior_number:02d}"
        if prior in monthly:
            result[month] = (
                _number(row["eur_total_return_level"], positive=True)
                / _number(monthly[prior]["eur_total_return_level"], positive=True)
                - 1.0
            )
    return result
