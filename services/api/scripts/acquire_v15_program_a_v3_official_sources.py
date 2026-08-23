#!/usr/bin/env python3
"""Acquire official ECB and Bundesbank inputs for Program A V3 source resolution."""

from __future__ import annotations

import csv
import base64
import hashlib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from urllib.parse import urljoin, urlparse

import requests


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_official_linker_reconstruction import (  # noqa: E402
    deduplicate_quotes,
    month_end_rows,
    parse_bundesbank_workbook,
    quote_to_dict,
    reconstruct_daily_benchmark,
)


OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
OUTPUT = OWNER_ROOT / "v15-program-a-v3-official-sources-v1"
RECEIPT = ROOT / "docs/fund/v15-program-a-v3-official-source-acquisition-receipt-v1-2026-08-21.json"
BUNDESBANK_SEARCH = "https://www.bundesbank.de/action/en/810710/bbksearch?pageNumString={page}&query=%2A"

CURVE_MATURITIES = ("3M", "1Y", "2Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y")
ECB_SOURCES = {
    **{
        f"ecb-aaa-spot-{maturity.lower()}.csv":
        f"https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_{maturity}?startPeriod=2004-09-01&format=csvdata&includeHistory=true"
        for maturity in CURVE_MATURITIES
    },
    "ecb-ciss-established.csv": "https://data-api.ecb.europa.eu/service/data/CISS/D.U2.Z0Z.4F.EC.SS_CI.IDX?startPeriod=1999-01-01&format=csvdata&includeHistory=true",
    "ecb-ciss-new.csv": "https://data-api.ecb.europa.eu/service/data/CISS/D.U2.Z0Z.4F.EC.SS_CIN.IDX?startPeriod=1999-01-01&format=csvdata",
    "ecb-sovciss-new.csv": "https://data-api.ecb.europa.eu/service/data/CISS/D.U2.Z0Z.4F.EC.SOV_EWN.IDX?startPeriod=2000-01-01&format=csvdata",
}


class _XlsxLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        href = dict(attrs).get("href") or ""
        if href.lower().endswith(".xlsx"):
            self.links.append(urljoin("https://www.bundesbank.de", href))


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def archive_year_month(name: str) -> str:
    match = re.search(r"(\d{4})-(\d{2})", name)
    if not match:
        raise ValueError(f"archive name lacks year-month: {name}")
    return f"{match.group(1)}-{match.group(2)}"


def solve_enodia(session: requests.Session, response: requests.Response) -> None:
    match = re.search(r'window\.chl = "([^"]+)"', response.text)
    if not match:
        raise RuntimeError("Bundesbank verification response lacks challenge")
    envelope = match.group(1)
    payload = json.loads(base64.b64decode(envelope.split(".", 1)[0]))
    content = payload.get("content") or {}
    if content.get("provider") != "pow" or not content.get("challenge"):
        raise RuntimeError("Bundesbank verification is not the bounded proof-of-work form")
    challenge = str(content["challenge"])
    solution = 0
    while not hashlib.sha256(f"{challenge}{solution}".encode()).hexdigest().startswith("0000"):
        solution += 1
    parsed = urlparse(response.url)
    verify_url = f"{parsed.scheme}://{parsed.netloc}/.enodia/verify"
    verification = session.post(
        verify_url,
        data=f"{solution}-{envelope}",
        timeout=(20, 60),
        headers={"User-Agent": "invest-copilot-owner-research/1.0"},
    )
    verification.raise_for_status()
    token = verification.text.strip()
    if not token:
        raise RuntimeError("Bundesbank verification returned no token")
    session.cookies.set("enodia", token, domain=parsed.hostname, path="/")


def fetch(
    session: requests.Session, url: str, *, timeout: int = 240, attempts: int = 4
) -> bytes:
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            response = session.get(
                url,
                timeout=(20, timeout),
                headers={"User-Agent": "invest-copilot-owner-research/1.0"},
            )
            if response.status_code == 400 and "/.enodia/challenge" in response.url:
                solve_enodia(session, response)
                continue
            response.raise_for_status()
            if not response.content:
                raise ValueError(f"empty response: {url}")
            return response.content
        except (requests.RequestException, ValueError) as error:
            last_error = error
            if attempt + 1 < attempts:
                time.sleep(2**attempt)
    raise RuntimeError(f"official source failed after {attempts} attempts: {url}") from last_error


def csv_sanity(body: bytes) -> dict[str, object]:
    rows = list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
    valid = [row for row in rows if row.get("OBS_VALUE") not in (None, "", ".")]
    values = [float(row["OBS_VALUE"]) for row in valid]
    valid_from = [row["VALID_FROM"] for row in valid if row.get("VALID_FROM")]
    return {
        "observations": len(valid),
        "first": [[row["TIME_PERIOD"], row["OBS_VALUE"]] for row in valid[:3]],
        "last": [[row["TIME_PERIOD"], row["OBS_VALUE"]] for row in valid[-3:]],
        "minimum": min(values),
        "maximum": max(values),
        "negative": sum(value < 0 for value in values),
        "zero": sum(value == 0 for value in values),
        "positive": sum(value > 0 for value in values),
        "unit": valid[0].get("UNIT"),
        "earliest_valid_from": min(valid_from) if valid_from else None,
        "latest_valid_from": max(valid_from) if valid_from else None,
    }


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise ValueError(f"no rows for {path.name}")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def numeric_sanity(rows: list[dict[str, object]], field: str) -> dict[str, object]:
    values = [float(row[field]) for row in rows]
    return {
        "observations": len(rows),
        "first": rows[:3],
        "last": rows[-3:],
        "minimum": min(values),
        "maximum": max(values),
        "negative": sum(value < 0 for value in values),
        "zero": sum(value == 0 for value in values),
        "positive": sum(value > 0 for value in values),
        "unit": "percent_per_annum",
    }


def read_csv_rows(path: Path) -> list[dict[str, object]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def verify_existing_output(receipt: dict[str, object]) -> list[dict[str, object]]:
    archive_manifest_path = OUTPUT / "bundesbank-archive-manifest.json"
    if sha256(archive_manifest_path.read_bytes()) != receipt["bundesbank"]["archive_manifest_sha256"]:
        raise ValueError("archive manifest does not match acquisition receipt")
    archive_manifest = json.loads(archive_manifest_path.read_text())
    for item in archive_manifest:
        archive_path = OUTPUT / "bundesbank-archive" / str(item["file"])
        if sha256(archive_path.read_bytes()) != item["sha256"]:
            raise ValueError(f"archive hash mismatch: {item['file']}")
    for name, metadata in receipt["ecb"]["sources"].items():
        if sha256((OUTPUT / "ecb" / name).read_bytes()) != metadata["sha256"]:
            raise ValueError(f"ECB artifact hash mismatch: {name}")
    for name, metadata in receipt["bundesbank"]["derived_artifacts"].items():
        if sha256((OUTPUT / name).read_bytes()) != metadata["sha256"]:
            raise ValueError(f"derived artifact hash mismatch: {name}")
    return archive_manifest


def reconstruct_existing_output(receipt: dict[str, object]) -> None:
    archive_manifest = verify_existing_output(receipt)
    all_quotes = []
    for item in archive_manifest:
        body = (OUTPUT / "bundesbank-archive" / str(item["file"])).read_bytes()
        all_quotes.extend(
            parse_bundesbank_workbook(
                body, expected_year_month=archive_year_month(str(item["file"]))
            )
        )
    all_quotes, exact_duplicates_removed = deduplicate_quotes(all_quotes)
    raw_rows = [quote_to_dict(quote) for quote in all_quotes]
    daily = reconstruct_daily_benchmark(all_quotes)
    monthly = month_end_rows(daily)
    temp_root = Path(tempfile.mkdtemp(prefix="reconstruct-", dir=OUTPUT))
    try:
        write_csv(temp_root / "bundesbank-bond-quotes.csv", raw_rows)
        write_csv(temp_root / "bundesbank-linker-benchmark-daily.csv", daily)
        write_csv(temp_root / "bundesbank-linker-benchmark-monthly.csv", monthly)
        for path in temp_root.iterdir():
            path.chmod(0o600)
            os.replace(path, OUTPUT / path.name)
    finally:
        temp_root.rmdir()
    ecb_payloads = {
        name: (OUTPUT / "ecb" / name).read_bytes() for name in ECB_SOURCES
    }
    publish_receipt(
        ecb_payloads=ecb_payloads,
        archive_manifest=archive_manifest,
        raw_rows=raw_rows,
        daily=daily,
        monthly=monthly,
        exact_duplicates_removed=exact_duplicates_removed,
    )


def publish_receipt(
    *,
    ecb_payloads: dict[str, bytes],
    archive_manifest: list[dict[str, object]],
    raw_rows: list[dict[str, object]],
    daily: list[dict[str, object]],
    monthly: list[dict[str, object]],
    exact_duplicates_removed: int = 0,
) -> None:
    receipt = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_v3_official_source_acquisition_receipt_v1",
        "status": "COMPLETE",
        "ecb": {
            "sources": {
                name: {"url": ECB_SOURCES[name], "sha256": sha256(body), "bytes": len(body), "content_sanity": csv_sanity(body)}
                for name, body in ecb_payloads.items()
            }
        },
        "bundesbank": {
            "archive_workbooks": len(archive_manifest),
            "archive_manifest_sha256": sha256((OUTPUT / "bundesbank-archive-manifest.json").read_bytes()),
            "raw_quotes": len(raw_rows),
            "exact_duplicates_removed": exact_duplicates_removed,
            "inflation_linked_quotes": sum(str(row["inflation_linked"]).lower() in {"true", "1"} for row in raw_rows),
            "daily_benchmark": numeric_sanity(daily, "real_yield_percent"),
            "monthly_benchmark": numeric_sanity(monthly, "derived_breakeven_percent"),
            "selection_rule": "5-15 years remaining; nearest 10 years; then largest issue; then ISIN. Same-day German nominal yields linearly interpolated around linker maturity.",
            "derived_artifacts": {
                name: {
                    "sha256": sha256((OUTPUT / name).read_bytes()),
                    "bytes": (OUTPUT / name).stat().st_size,
                }
                for name in (
                    "bundesbank-bond-quotes.csv",
                    "bundesbank-linker-benchmark-daily.csv",
                    "bundesbank-linker-benchmark-monthly.csv",
                )
            },
        },
        "evidence_boundaries": {
            "ecb_curve": "dated market/model observations; revision availability retained when supplied",
            "ecb_stress": "publication and backcast limits require separate PIT admission",
            "bundesbank": "dated official security-level market observations; benchmark reconstruction requires semantic and switch review",
            "aft_files_present": False,
        },
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")


def main() -> int:
    if RECEIPT.exists():
        if not OUTPUT.exists():
            raise FileNotFoundError("receipt exists but private acquisition output is missing")
        published = json.loads(RECEIPT.read_text())
        if "--reconstruct-existing" in sys.argv[1:]:
            reconstruct_existing_output(published)
            print(json.dumps({"status": "RECONSTRUCTED_EXISTING_ARCHIVES"}, sort_keys=True))
            return 0
        archive_manifest = verify_existing_output(published)
        print(json.dumps({"status": "VERIFIED_EXISTING_OUTPUT", "workbooks": len(archive_manifest)}, sort_keys=True))
        return 0
    if OUTPUT.exists():
        ecb_payloads = {
            name: (OUTPUT / "ecb" / name).read_bytes() for name in ECB_SOURCES
        }
        archive_manifest = json.loads(
            (OUTPUT / "bundesbank-archive-manifest.json").read_text()
        )
        for item in archive_manifest:
            archive_path = OUTPUT / "bundesbank-archive" / str(item["file"])
            if sha256(archive_path.read_bytes()) != item["sha256"]:
                raise ValueError(f"archive hash mismatch: {item['file']}")
        raw_rows = read_csv_rows(OUTPUT / "bundesbank-bond-quotes.csv")
        daily = read_csv_rows(OUTPUT / "bundesbank-linker-benchmark-daily.csv")
        monthly = read_csv_rows(OUTPUT / "bundesbank-linker-benchmark-monthly.csv")
        publish_receipt(
            ecb_payloads=ecb_payloads,
            archive_manifest=archive_manifest,
            raw_rows=raw_rows,
            daily=daily,
            monthly=monthly,
        )
        print(json.dumps({"status": "COMPLETE_FROM_EXISTING_OUTPUT", "workbooks": len(archive_manifest), "monthly_rows": len(monthly)}, sort_keys=True))
        return 0
    session = requests.Session()
    temp_root = Path(tempfile.mkdtemp(prefix="v15-program-a-v3-", dir=OWNER_ROOT))
    try:
        ecb_root = temp_root / "ecb"
        archive_root = temp_root / "bundesbank-archive"
        ecb_root.mkdir(mode=0o700)
        archive_root.mkdir(mode=0o700)

        ecb_payloads = {}
        for name, url in ECB_SOURCES.items():
            print(f"acquiring ECB {name}", flush=True)
            ecb_payloads[name] = fetch(session, url)
        for name, body in ecb_payloads.items():
            (ecb_root / name).write_bytes(body)

        archive_urls: set[str] = set()
        for page in range(38):
            parser = _XlsxLinks()
            parser.feed(fetch(session, BUNDESBANK_SEARCH.format(page=page)).decode("utf-8"))
            archive_urls.update(parser.links)
        if len(archive_urls) < 180:
            raise ValueError(f"Bundesbank archive unexpectedly short: {len(archive_urls)}")

        print(f"acquiring {len(archive_urls)} Bundesbank workbooks", flush=True)
        archive_payloads = {}
        for index, url in enumerate(sorted(archive_urls), start=1):
            archive_payloads[url] = fetch(session, url)
            if index % 25 == 0:
                print(f"acquired {index}/{len(archive_urls)} Bundesbank workbooks", flush=True)
        archive_manifest = []
        all_quotes = []
        for url, body in sorted(archive_payloads.items()):
            name = url.rsplit("/", 1)[-1]
            (archive_root / name).write_bytes(body)
            quotes = parse_bundesbank_workbook(
                body, expected_year_month=archive_year_month(name)
            )
            if not quotes:
                raise ValueError(f"Bundesbank workbook has no parsable quotes: {name}")
            all_quotes.extend(quotes)
            archive_manifest.append(
                {"url": url, "file": name, "sha256": sha256(body), "bytes": len(body), "quotes": len(quotes)}
            )

        all_quotes, exact_duplicates_removed = deduplicate_quotes(all_quotes)
        raw_rows = [quote_to_dict(quote) for quote in all_quotes]
        raw_rows.sort(key=lambda row: (str(row["observation_date"]), str(row["isin"])))
        daily = reconstruct_daily_benchmark(all_quotes)
        monthly = month_end_rows(daily)
        write_csv(temp_root / "bundesbank-bond-quotes.csv", raw_rows)
        write_csv(temp_root / "bundesbank-linker-benchmark-daily.csv", daily)
        write_csv(temp_root / "bundesbank-linker-benchmark-monthly.csv", monthly)
        (temp_root / "bundesbank-archive-manifest.json").write_text(
            json.dumps(archive_manifest, indent=2, sort_keys=True) + "\n"
        )

        for path in temp_root.rglob("*"):
            if path.is_file():
                path.chmod(0o600)
        os.replace(temp_root, OUTPUT)
        temp_root = OUTPUT

        publish_receipt(
            ecb_payloads=ecb_payloads,
            archive_manifest=archive_manifest,
            raw_rows=raw_rows,
            daily=daily,
            monthly=monthly,
            exact_duplicates_removed=exact_duplicates_removed,
        )
        print(json.dumps({"status": "COMPLETE", "workbooks": len(archive_manifest), "monthly_rows": len(monthly)}, sort_keys=True))
    except Exception:
        if temp_root.exists() and temp_root != OUTPUT:
            shutil.rmtree(temp_root)
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
