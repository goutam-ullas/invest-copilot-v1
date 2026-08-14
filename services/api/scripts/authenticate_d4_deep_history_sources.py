"""Authenticate and normalize D4 deep-history sources without portfolio outcomes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import pathlib
import zipfile
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlparse

import pandas as pd


JST_COLUMNS = ("iso", "year", "eq_tr", "bond_tr", "bill_rate", "cpi")
EXPECTED_REQUEST_URLS = {
    "jst": "https://www.macrohistory.net/app/download/9834512469/JSTdatasetR6.dta",
    "ken_french": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip",
}
ACQUISITION_SOURCE_KEYS = {
    "requested_url", "final_url", "http_status", "retrieved_at", "tls_verified",
    "etag", "last_modified", "response_date", "content_type",
    "content_length_header", "bytes", "sha256",
    "official_provider_checksum_captured",
}


def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_csv(header: tuple[str, ...], rows: list[tuple[object, ...]]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    return stream.getvalue().encode("ascii")


def _number(value: object) -> str:
    if pd.isna(value):
        return ""
    return format(float(value), ".17g")


def validate_acquisition_receipt(
    acquisition_bytes: bytes, source_paths: dict[str, pathlib.Path],
) -> dict[str, dict[str, object]]:
    acquisition = json.loads(acquisition_bytes)
    if (
        not isinstance(acquisition, dict)
        or set(acquisition) != {
            "schema_version", "artifact", "provenance_level", "sources", "controls",
        }
        or acquisition.get("schema_version") != "1.0"
        or acquisition.get("artifact")
        != "d4_deep_history_transport_acquisition_receipt"
        or acquisition.get("provenance_level")
        != "provider_URL_TLS_transport_checksum_not_captured"
    ):
        raise ValueError("valid D4 transport acquisition receipt required")
    acquired = acquisition.get("sources") or {}
    controls = acquisition.get("controls") or {}
    if (
        set(acquired) != set(EXPECTED_REQUEST_URLS)
        or set(source_paths) != set(EXPECTED_REQUEST_URLS)
        or controls != {
            "portfolio_outcomes_computed": False,
            "allocation_authorized": False,
            "deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        }
    ):
        raise ValueError("D4 acquisition receipt source or authority schema is invalid")
    for source_id, expected_url in EXPECTED_REQUEST_URLS.items():
        item = acquired.get(source_id)
        if not isinstance(item, dict) or set(item) != ACQUISITION_SOURCE_KEYS:
            raise ValueError("D4 acquisition receipt source schema is invalid")
        try:
            retrieved = datetime.fromisoformat(item["retrieved_at"])
        except (TypeError, ValueError) as exc:
            raise ValueError("D4 acquisition timestamp is invalid") from exc
        if any((
            retrieved.tzinfo is None,
            item["requested_url"] != expected_url,
            urlparse(str(item["final_url"])).scheme != "https",
            item["http_status"] != 200,
            item["tls_verified"] is not True,
            item["official_provider_checksum_captured"] is not None,
            item["bytes"] != source_paths[source_id].stat().st_size,
            item["sha256"] != _sha(source_paths[source_id]),
        )):
            raise ValueError("D4 acquisition receipt transport semantics are invalid")
    return acquired


def normalize_jst(source: pathlib.Path) -> tuple[bytes, dict[str, object]]:
    frame = pd.read_stata(source, convert_categoricals=False)
    if not set(JST_COLUMNS).issubset(frame.columns):
        raise ValueError("JST source lacks a required D4 column")
    selected = frame[list(JST_COLUMNS)].copy()
    if selected.duplicated(["iso", "year"]).any():
        raise ValueError("JST source contains duplicate country-years")
    selected = selected.sort_values(["iso", "year"], kind="mergesort")
    rows = [
        (
            str(row.iso), str(int(row.year)), _number(row.eq_tr),
            _number(row.bond_tr), _number(row.bill_rate), _number(row.cpi),
        )
        for row in selected.itertuples(index=False)
    ]
    coverage = {}
    for series in JST_COLUMNS[2:]:
        present = selected.dropna(subset=[series])
        coverage[series] = {
            "rows": int(len(present)),
            "countries": int(present["iso"].nunique()),
            "first_year": int(present["year"].min()),
            "last_year": int(present["year"].max()),
        }
    return _canonical_csv(JST_COLUMNS, rows), {
        "rows": int(len(selected)),
        "countries": int(selected["iso"].nunique()),
        "first_year": int(selected["year"].min()),
        "last_year": int(selected["year"].max()),
        "coverage": coverage,
    }


def normalize_french(source: pathlib.Path) -> tuple[bytes, dict[str, object]]:
    with zipfile.ZipFile(source) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError("Ken French archive must contain exactly one CSV")
        inner_name = names[0]
        inner = archive.read(inner_name)
    rows: list[tuple[object, ...]] = []
    started = False
    for raw in inner.decode("latin-1").splitlines():
        cells = [cell.strip() for cell in raw.split(",")]
        if not started:
            started = cells[:4] == ["", "Mkt-RF", "SMB", "HML"] and len(cells) >= 5 and cells[4] == "RF"
            continue
        token = cells[0] if cells else ""
        if len(token) != 6 or not token.isdigit():
            break
        if len(cells) < 5 or cells[1] in {"-99.99", "-999"} or cells[4] in {"-99.99", "-999"}:
            raise ValueError("Ken French monthly Mkt-RF or RF is missing")
        market_excess = Decimal(cells[1]) / Decimal(100)
        risk_free = Decimal(cells[4]) / Decimal(100)
        rows.append((
            f"{token[:4]}-{token[4:]}", format(market_excess.normalize(), "f"),
            format(risk_free.normalize(), "f"),
            format((market_excess + risk_free).normalize(), "f"),
        ))
    if not rows or len({row[0] for row in rows}) != len(rows):
        raise ValueError("Ken French monthly series is empty or duplicated")
    previous: tuple[int, int] | None = None
    for token, *_ in rows:
        year, month = (int(part) for part in str(token).split("-"))
        if not 1 <= month <= 12:
            raise ValueError("Ken French monthly series has an invalid month")
        if previous is not None:
            expected = (previous[0] + 1, 1) if previous[1] == 12 else (previous[0], previous[1] + 1)
            if (year, month) != expected:
                raise ValueError("Ken French monthly series is not consecutive")
        previous = (year, month)
    return _canonical_csv(("month", "mkt_rf", "rf", "market_total_return"), rows), {
        "archive_member": inner_name,
        "archive_member_sha256": hashlib.sha256(inner).hexdigest(),
        "rows": len(rows),
        "first_month": rows[0][0],
        "last_month": rows[-1][0],
        "missing_required_values": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=pathlib.Path, required=True)
    parser.add_argument("--receipt", type=pathlib.Path, required=True)
    parser.add_argument("--acquisition-receipt", type=pathlib.Path, required=True)
    args = parser.parse_args()
    root = args.source_root.resolve()
    jst_source = root / "JSTdatasetR6.dta"
    french_source = root / "F-F_Research_Data_Factors_CSV.zip"
    if not jst_source.is_file() or not french_source.is_file():
        raise FileNotFoundError("both exact D4 source files are required")
    acquisition_bytes = args.acquisition_receipt.read_bytes()
    source_paths = {"jst": jst_source, "ken_french": french_source}
    acquired = validate_acquisition_receipt(acquisition_bytes, source_paths)
    jst_bytes, jst_meta = normalize_jst(jst_source)
    french_bytes, french_meta = normalize_french(french_source)
    normalized = {
        "jst": root / "jst-d4-normalized.csv",
        "ken_french": root / "ken-french-d4-normalized.csv",
    }
    normalized["jst"].write_bytes(jst_bytes)
    normalized["ken_french"].write_bytes(french_bytes)
    for path in normalized.values():
        os.chmod(path, 0o600)
    receipt = {
        "schema_version": "1.0",
        "artifact": "d4_deep_history_source_authentication_receipt",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "transport_acquisition_receipt_sha256": hashlib.sha256(acquisition_bytes).hexdigest(),
        "transport_provenance": "provider_URL_TLS_transport_checksum_not_captured",
        "evidence_grade": "non_PIT_discovery_and_stress_only",
        "sources": {
            "jst": {
                "release": "JSTdatasetR6",
                "url": acquired["jst"]["final_url"],
                "retrieved_at": acquired["jst"]["retrieved_at"],
                "license": "CC BY-NC-SA 4.0; internal noncommercial research",
                "source_sha256": _sha(jst_source),
                "source_bytes": jst_source.stat().st_size,
                "normalized_sha256": _sha(normalized["jst"]),
                **jst_meta,
            },
            "ken_french": {
                "release_note": "archive reports CRSP database vintage in its preamble",
                "url": acquired["ken_french"]["final_url"],
                "retrieved_at": acquired["ken_french"]["retrieved_at"],
                "license": "research source; usage subject to provider terms",
                "source_sha256": _sha(french_source),
                "source_bytes": french_source.stat().st_size,
                "normalized_sha256": _sha(normalized["ken_french"]),
                **french_meta,
            },
        },
        "controls": {
            "portfolio_outcomes_computed": False,
            "candidate_comparison_performed": False,
            "alpha_claim_authorized": False,
            "allocation_authorized": False,
            "deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    args.receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
