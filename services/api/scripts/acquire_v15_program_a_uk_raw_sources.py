#!/usr/bin/env python3
"""Acquire and census Program A UK raw-price sources without forecast scoring."""

from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urljoin
import zipfile

import pandas as pd
import requests


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_uk_raw_source import (  # noqa: E402
    nonoverlapping_quarter_origins,
    numeric_sanity,
    validate_header_cells,
)


BGS_URL = "https://www.macs.hw.ac.uk/~andrewc/gilts/BGSExcel.zip"
DMO_PAGE = "https://www.dmo.gov.uk/data/gilt-market/historical-prices-and-yields/"
OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
OUTPUT = OWNER_ROOT / "v15-program-a-uk-raw-sources-v1"
RECEIPT = ROOT / "docs/fund/v15-program-a-uk-raw-source-acquisition-receipt-v1-2026-08-22.json"
EXPECTED_BGS_PREFIXES = ("BGSPrices", "BGSDetails", "BGSAmounts", "BGSIndices")


class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def fetch(session: requests.Session, url: str) -> bytes:
    response = session.get(
        url,
        timeout=(20, 240),
        headers={"User-Agent": "invest-copilot-owner-research/1.0"},
    )
    response.raise_for_status()
    if not response.content:
        raise ValueError(f"empty source: {url}")
    return response.content


def dated_numeric_rows(frame: pd.DataFrame, column: int) -> list[tuple[object, float]]:
    rows = []
    for raw_date, raw_value in zip(frame.iloc[2:, 1], frame.iloc[2:, column]):
        when = pd.to_datetime(raw_date, errors="coerce")
        value = pd.to_numeric(raw_value, errors="coerce")
        if pd.notna(when) and pd.notna(value):
            rows.append((when.date(), float(value)))
    return rows


def bgs_indices_sanity(body: bytes) -> tuple[dict[str, object], dict[str, object]]:
    frame = pd.read_excel(io.BytesIO(body), sheet_name="BGSIndices1975Onwards", header=None)
    expected = {
        (0, 5): "Gilts",
        (0, 15): "Index",
        (1, 21): "All stocks",
        (0, 31): "xd adj ytd",
        (1, 37): "All stocks",
        (0, 39): "TRI",
        (1, 45): "All stocks",
        (0, 47): "Yield",
        (1, 53): "All stocks",
        (0, 117): "Index-linked",
        (0, 125): "Index",
        (1, 129): "All stocks",
        (0, 137): "xd adj ytd",
        (1, 141): "All stocks",
        (0, 143): "TRI",
        (1, 147): "All stocks",
        (0, 156): "0% inflation",
        (0, 157): "Yield",
        (1, 161): "All stocks",
        (0, 195): "Bank Base Rate",
        (1, 195): "Rate",
        (1, 196): "TRI",
    }
    validate_header_cells(
        {(row, column): frame.iat[row, column] for row, column in expected}, expected
    )
    specs = {
        "nominal_price_index_all": (21, "index"),
        "nominal_ex_dividend_adjustment_ytd_all": (37, "index_points"),
        "nominal_total_return_index_all": (45, "index"),
        "nominal_yield_all": (53, "percent_per_annum"),
        "linker_price_index_all": (129, "index"),
        "linker_ex_dividend_adjustment_ytd_all": (141, "index_points"),
        "linker_total_return_index_all": (147, "index"),
        "linker_zero_inflation_yield_all": (161, "percent_per_annum"),
        "cash_rate": (195, "percent_per_annum"),
        "cash_total_return_index": (196, "index"),
    }
    rows = {name: dated_numeric_rows(frame, column) for name, (column, _) in specs.items()}
    sanity = {
        name: numeric_sanity(values, unit=specs[name][1]) for name, values in rows.items()
    }

    published_dates = set(when for when, _ in rows["nominal_total_return_index_all"])
    published_dates &= set(when for when, _ in rows["linker_total_return_index_all"])
    published_dates &= set(when for when, _ in rows["cash_total_return_index"])
    raw_dates = set(when for when, _ in rows["nominal_price_index_all"])
    raw_dates &= set(when for when, _ in rows["linker_price_index_all"])
    raw_dates &= set(when for when, _ in rows["cash_total_return_index"])
    geometry = {
        "published_tri_quarters_before_warmup": len(nonoverlapping_quarter_origins(published_dates)),
        "published_tri_quarters_after_20_quarter_warmup": len(
            nonoverlapping_quarter_origins(published_dates, warmup_quarters=20)
        ),
        "raw_price_reconstruction_quarters_before_warmup": len(
            nonoverlapping_quarter_origins(raw_dates)
        ),
        "raw_price_reconstruction_quarters_after_20_quarter_warmup": len(
            nonoverlapping_quarter_origins(raw_dates, warmup_quarters=20)
        ),
        "raw_price_reconstruction_is_complete": False,
        "reason": "Pre-November-1998 total returns require coupon, accrued-interest and linker-indexation reconstruction from security-level records.",
    }
    return sanity, geometry


def details_sanity(body: bytes) -> dict[str, object]:
    output: dict[str, object] = {}
    for sheet, header_row in (("Details", 4), ("IL Details", 3)):
        frame = pd.read_excel(io.BytesIO(body), sheet_name=sheet, header=header_row)
        frame = frame[pd.to_numeric(frame["Sequence"], errors="coerce").notna()].copy()
        fields = [
            "Sequence",
            "ISIN Code",
            "%",
            "Issue date",
            "Latest redemption date",
            "Frequency",
            "First coupon",
        ]
        if sheet == "IL Details":
            fields.extend(["Indexing lag", "Base RPI"])
        output[sheet] = {
            "records": len(frame),
            "field_nonmissing": {
                field: int(frame[field].notna().sum()) for field in fields if field in frame
            },
        }
    return output


def dmo_urls(page: bytes) -> list[str]:
    parser = Links()
    parser.feed(page.decode("utf-8", errors="replace"))
    candidates = []
    for href in parser.links:
        url = urljoin(DMO_PAGE, href)
        match = re.search(r"/(19\d{2}|20\d{2})-gilt-reference-prices\.xls$", url)
        if match and 1996 <= int(match.group(1)) <= 2017:
            candidates.append(url)
    urls = sorted(set(candidates))
    if len(urls) != 22:
        raise ValueError(f"expected 22 DMO annual files, found {len(urls)}")
    return urls


def dmo_workbook_sanity(body: bytes) -> dict[str, object]:
    frame = pd.read_excel(io.BytesIO(body), header=4)
    required = {
        "Gilt Name",
        "ISIN Code",
        "Redemption Date",
        "Close of Business Date",
        "Clean Price\n(£)",
        "Dirty Price\n(£)",
    }
    if not required.issubset(frame.columns):
        raise ValueError(f"DMO fields differ: {sorted(set(required) - set(frame.columns))}")
    frame = frame[pd.to_datetime(frame["Close of Business Date"], errors="coerce").notna()]
    clean = pd.to_numeric(frame["Clean Price\n(£)"], errors="coerce").dropna()
    names = frame["Gilt Name"].astype(str)
    return {
        "rows": len(frame),
        "first_date": pd.to_datetime(frame["Close of Business Date"]).min().date().isoformat(),
        "last_date": pd.to_datetime(frame["Close of Business Date"]).max().date().isoformat(),
        "unique_isins": int(frame["ISIN Code"].nunique()),
        "index_linked_rows": int(names.str.contains("Index-linked", case=False).sum()),
        "clean_price_minimum": float(clean.min()),
        "clean_price_maximum": float(clean.max()),
    }


def main() -> None:
    if OUTPUT.exists() or RECEIPT.exists():
        raise FileExistsError("governed raw-source output or receipt already exists")
    session = requests.Session()
    bgs_zip = fetch(session, BGS_URL)
    archive = zipfile.ZipFile(io.BytesIO(bgs_zip))
    members = [name for name in archive.namelist() if name.lower().endswith(".xlsx")]
    selected: dict[str, tuple[str, bytes]] = {}
    for prefix in EXPECTED_BGS_PREFIXES:
        matches = [name for name in members if Path(name).name.startswith(prefix)]
        if len(matches) != 1:
            raise ValueError(f"expected one {prefix} workbook, found {matches}")
        selected[prefix] = (Path(matches[0]).name, archive.read(matches[0]))

    page = fetch(session, DMO_PAGE)
    urls = dmo_urls(page)
    dmo_payloads = [(url, fetch(session, url)) for url in urls]

    indices_sanity, geometry = bgs_indices_sanity(selected["BGSIndices"][1])
    detail_sanity = details_sanity(selected["BGSDetails"][1])
    dmo_sanity = [
        {"file": Path(url).name, "sha256": sha256(body), "bytes": len(body), **dmo_workbook_sanity(body)}
        for url, body in dmo_payloads
    ]

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix="uk-raw-", dir=OUTPUT.parent))
    try:
        (temp / "dmo").mkdir()
        (temp / "BGSExcel.zip").write_bytes(bgs_zip)
        for _, (name, body) in selected.items():
            (temp / name).write_bytes(body)
        for url, body in dmo_payloads:
            (temp / "dmo" / Path(url).name).write_bytes(body)
        for path in temp.rglob("*"):
            path.chmod(0o700 if path.is_dir() else 0o600)
        os.replace(temp, OUTPUT)
    except Exception:
        if temp.exists() and not any(temp.iterdir()):
            temp.rmdir()
        raise

    receipt = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_uk_raw_source_acquisition_receipt_v1",
        "status": "SOURCE_CENSUS_COMPLETE_RECONSTRUCTION_PENDING",
        "authority": {
            "forecast_construction": False,
            "outcome_scoring": False,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
        "bgs": {
            "url": BGS_URL,
            "zip_sha256": sha256(bgs_zip),
            "zip_bytes": len(bgs_zip),
            "workbooks": {
                prefix: {"file": name, "sha256": sha256(body), "bytes": len(body)}
                for prefix, (name, body) in selected.items()
            },
            "indices_content_sanity": indices_sanity,
            "details_content_sanity": detail_sanity,
            "geometry": geometry,
        },
        "dmo": {
            "page": DMO_PAGE,
            "page_sha256": sha256(page),
            "annual_files": dmo_sanity,
            "file_count": len(dmo_sanity),
            "total_rows": sum(int(item["rows"]) for item in dmo_sanity),
            "total_index_linked_rows": sum(int(item["index_linked_rows"]) for item in dmo_sanity),
        },
        "private_output": str(OUTPUT.relative_to(ROOT)),
        "next_gate": "Implement and independently review security-level coupon, accrued-interest and linker-indexation reconstruction; then reconcile reconstructed month-end prices and returns against DMO and published post-1998 total-return indices before freezing eligible quarters.",
    }
    with RECEIPT.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    RECEIPT.chmod(0o644)
    print(json.dumps({"receipt": str(RECEIPT), "status": receipt["status"], "geometry": geometry}, sort_keys=True))


if __name__ == "__main__":
    main()
