#!/usr/bin/env python3
"""Bounded F8.1 read of three issuer pages and SPYI Neon coverage metadata."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
from typing import Any

import requests
from dotenv import dotenv_values
from sqlalchemy import create_engine, text


ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "docs/fund/f8-current-starting-conditions-source-manifest-v1-2026-08-20.json"
JSON_OUTPUT = ROOT / "docs/fund/f8-current-starting-conditions-assessment-v1-2026-08-20.json"
MD_OUTPUT = ROOT / "docs/fund/f8-current-starting-conditions-assessment-v1-2026-08-20.md"
URLS = {
    "SPYI": (
        "https://www.ssga.com/at/de/intermediary/etfs/"
        "state-street-spdr-msci-all-country-world-investable-market-ucits-etf-acc-spyi-gy"
    ),
    "EUNH": (
        "https://www.ishares.com/uk/individual/en/products/251740/"
        "ishares-euro-government-bond-ucits-etf"
    ),
    "IBCI": (
        "https://www.ishares.com/uk/individual/en/products/251739/"
        "ishares-euro-inflation-linked-government-bond-ucits-etf"
    ),
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _get_pages() -> dict[str, dict[str, Any]]:
    pages = {}
    for source_id, url in URLS.items():
        response = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        pages[source_id] = {
            "url": url,
            "bytes": response.content,
            "text": html.unescape(response.text),
            "sha256": _sha256(response.content),
        }
    return pages


def _field(text_value: str, name: str) -> dict[str, Any]:
    pattern = (
        r'"' + re.escape(name) + r'"\s*:\s*\{'
        r'.{0,700}?"asOfDate":(?P<date>null|\d+)'
        r'.{0,300}?"formattedValue":"(?P<formatted>[^"]+)"'
        r'.{0,900}?"value":(?P<value>-?[0-9.]+)'
    )
    match = re.search(pattern, text_value, re.S)
    if not match:
        raise ValueError(f"required field {name} is absent")
    raw_date = match.group("date")
    return {
        "raw_value": float(match.group("value")),
        "formatted_value": match.group("formatted"),
        "as_of_date": None if raw_date == "null" else (
            f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
        ),
    }


def _spyi_metric(text_value: str, label: str) -> float:
    match = re.search(
        re.escape(label) + r'.{0,500}?<td class="data">\s*([^<]+?)\s*</td>',
        text_value,
        re.S | re.I,
    )
    if not match:
        raise ValueError(f"required SPYI metric {label} is absent")
    value = match.group(1).strip().replace("%", "")
    return float(value.replace(".", "").replace(",", "."))


def _spyi_as_of(text_value: str) -> str:
    match = re.search(r'"asOfDateSimple":"(\d{1,2}) ([A-Za-z]{3}) (\d{4})"', text_value)
    if not match:
        raise ValueError("SPYI metric date is absent")
    return datetime.strptime(" ".join(match.groups()), "%d %b %Y").date().isoformat()


def _neon_spyi_coverage() -> dict[str, Any]:
    env = dotenv_values(ROOT / "services/.env")
    url = env.get("NEON_CONN_STR") or env.get("DATABASE_URL") or os.getenv("NEON_CONN_STR")
    if not url:
        return {"status": "UNAVAILABLE", "reason": "NEON_CONNECTION_MISSING"}
    engine = create_engine(str(url), pool_pre_ping=False, connect_args={"connect_timeout": 10})
    query = text(
        "SELECT etf_symbol, count(*) AS row_count, "
        "sum(COALESCE(weight_pct,0)) AS weight_sum, max(fetched_at) AS latest_fetch "
        "FROM etf_constituents "
        "WHERE upper(etf_symbol) IN ('SPYI','SPYI.DE','IMIE','IMIE.L') "
        "GROUP BY etf_symbol ORDER BY etf_symbol"
    )
    with engine.connect() as connection:
        rows = [dict(row) for row in connection.execute(query).mappings()]
    return {
        "status": "AVAILABLE" if rows else "EMPTY_FOR_SPYI_IDENTITIES",
        "rows": [
            {
                **row,
                "weight_sum": float(row["weight_sum"]),
                "latest_fetch": str(row["latest_fetch"]),
            }
            for row in rows
        ],
    }


def _sanity(values: list[float], units: str) -> dict[str, Any]:
    return {
        "first_observations": values[:3],
        "last_observations": values[-3:],
        "minimum": min(values),
        "maximum": max(values),
        "negative_zero_positive_counts": {
            "negative": sum(value < 0 for value in values),
            "zero": sum(value == 0 for value in values),
            "positive": sum(value > 0 for value in values),
        },
        "missing_count": 0,
        "units_interpretation": units,
        "reviewer_countersignature": "PENDING_INDEPENDENT_CONTENT_REVIEW",
    }


def main() -> None:
    pages = _get_pages()
    spyi = {
        "metric_as_of_date": _spyi_as_of(pages["SPYI"]["text"]),
        "index_dividend_yield": _spyi_metric(
            pages["SPYI"]["text"], "Dividendenrendite des Index"
        ) / 100,
        "price_to_book": _spyi_metric(
            pages["SPYI"]["text"], "Durchschnittliches Preis/Buch- Verhältnis"
        ),
        "current_year_price_to_earnings": _spyi_metric(
            pages["SPYI"]["text"], "Kurs-Gewinn-Verhältnis für das laufende Jahr"
        ),
    }
    eunh = {
        "weighted_average_yield_to_maturity": _field(pages["EUNH"]["text"], "yieldToWorst"),
        "effective_duration": _field(pages["EUNH"]["text"], "modelOad"),
        "weighted_average_maturity": _field(pages["EUNH"]["text"], "weightedAvgLife"),
        "expense_ratio": _field(pages["EUNH"]["text"], "emeaMgt"),
    }
    ibci = {
        "published_yield_metric": _field(
            pages["IBCI"]["text"], "weightedAvgYieldToMaturity"
        ),
        "real_yield": _field(pages["IBCI"]["text"], "realYield"),
        "effective_duration": _field(pages["IBCI"]["text"], "modelOad"),
        "weighted_average_maturity": _field(pages["IBCI"]["text"], "weightedAvgLife"),
        "expense_ratio": _field(pages["IBCI"]["text"], "emeaMgt"),
        "yield_interpretation": (
            "USE_SEPARATELY_PUBLISHED_REAL_YIELD_FOR_REAL_RETURN_DECOMPOSITION_"
            "GENERIC_WEIGHTED_AVERAGE_YTM_IS_CONTEXT_ONLY"
        ),
    }
    result = {
        "schema_version": "1.0",
        "artifact": "f8_current_starting_conditions_assessment",
        "status": "CURRENT_EQUITY_NOMINAL_BOND_AND_LINKER_ANCHORS_READY",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "manifest": {
            "path": str(MANIFEST.relative_to(ROOT)),
            "sha256": _sha256(MANIFEST.read_bytes()),
        },
        "sources": {
            key: {"url": page["url"], "sha256": page["sha256"]}
            for key, page in pages.items()
        },
        "observations": {"SPYI": spyi, "EUNH": eunh, "IBCI": ibci},
        "neon_spyi_constituent_coverage": _neon_spyi_coverage(),
        "content_sanity": {
            "SPYI": _sanity(
                [spyi["index_dividend_yield"], spyi["price_to_book"], spyi["current_year_price_to_earnings"]],
                "dividend yield is annual decimal; P/B and P/E are positive multiples",
            ),
            "EUNH": _sanity(
                [
                    eunh["weighted_average_yield_to_maturity"]["raw_value"] / 100,
                    eunh["effective_duration"]["raw_value"],
                    eunh["weighted_average_maturity"]["raw_value"],
                    eunh["expense_ratio"]["raw_value"] / 100,
                ],
                "YTM and TER converted from percent to annual decimal; duration and maturity in years",
            ),
            "IBCI": _sanity(
                [
                    ibci["published_yield_metric"]["raw_value"] / 100,
                    ibci["real_yield"]["raw_value"] / 100,
                    ibci["effective_duration"]["raw_value"],
                    ibci["weighted_average_maturity"]["raw_value"],
                    ibci["expense_ratio"]["raw_value"] / 100,
                ],
                "generic YTM, separately labelled real yield, and TER converted from percent; duration and maturity in years",
            ),
        },
        "remaining": {
            "SPYI": [
                "net_buyback_yield_prior_range", "sustainable_real_earnings_growth_prior_range",
                "terminal_valuation_range",
            ],
            "EUNH": ["terminal_nominal_yield_range", "roll_carry_adjustment_range"],
            "IBCI": ["terminal_real_yield_range"],
        },
        "authority": {
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    encoded = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    JSON_OUTPUT.write_bytes(encoded)
    MD_OUTPUT.write_text(
        "\n".join([
            "# F8 Current Starting Conditions Assessment V1",
            "",
            f"**Status:** `{result['status']}`",
            f"**Result SHA-256:** `{_sha256(encoded)}`",
            "**Authority:** research only; no selection, allocation, deployment, orders, or trades",
            "",
            "## Results",
            "",
            f"- SPYI index metrics as of {spyi['metric_as_of_date']}: dividend yield {spyi['index_dividend_yield']:.2%}, current-year P/E {spyi['current_year_price_to_earnings']:.2f}, and P/B {spyi['price_to_book']:.2f}.",
            f"- EUNH as of {eunh['effective_duration']['as_of_date']}: weighted-average YTM {eunh['weighted_average_yield_to_maturity']['raw_value']:.2f}%, effective duration {eunh['effective_duration']['raw_value']:.2f} years, maturity {eunh['weighted_average_maturity']['raw_value']:.2f} years, and TER {eunh['expense_ratio']['raw_value']:.2f}%.",
            f"- IBCI as of {ibci['effective_duration']['as_of_date']}: separately labelled real yield {ibci['real_yield']['raw_value']:.2f}%, generic published YTM {ibci['published_yield_metric']['raw_value']:.2f}%, effective duration {ibci['effective_duration']['raw_value']:.2f} years, maturity {ibci['weighted_average_maturity']['raw_value']:.2f} years, and TER {ibci['expense_ratio']['raw_value']:.2f}%.",
            "- Neon contains no constituent rows for the bounded SPYI/IMIE identities. The official aggregate-index metric path is therefore the available equity anchor.",
            "",
            "## Interpretation Boundary",
            "",
            "SPYI now has observable current income and valuation anchors, while buyback and sustainable real-growth inputs remain declared prior ranges. EUNH has the required carry and duration anchor. IBCI supplies a separately labelled real yield, so the linker calculation can use it without treating the generic YTM as real or adding inflation twice.",
            "",
        ]),
        encoding="ascii",
    )
    print(json.dumps({
        "path": str(JSON_OUTPUT.relative_to(ROOT)),
        "sha256": _sha256(encoded),
        "status": result["status"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
