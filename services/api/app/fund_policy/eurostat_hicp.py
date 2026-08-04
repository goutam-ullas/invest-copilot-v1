"""Acquire Eurostat Netherlands HICP first-published data for governed gap recovery."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Mapping

import requests


EUROSTAT_FPD_URL = (
    "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
    "prc_hicp_fpd?lang=en&freq=M&unit=I15&coicop18=TOTAL&release=FIN&geo=NL&"
    "sinceTimePeriod=2020-03&untilTimePeriod=2025-01"
)
EUROSTAT_CURRENT_URL = (
    "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
    "prc_hicp_midx?lang=en&freq=M&unit=I15&coicop=CP00&geo=NL&"
    "sinceTimePeriod=2020-03&untilTimePeriod=2025-01"
)
RECOVERY_RELEASE_DATES = {
    "2020-03": "2020-04-17",
    "2020-04": "2020-05-20",
    "2020-05": "2020-06-17",
    "2020-06": "2020-07-17",
    "2024-01": "2024-02-22",
    "2024-07": "2024-08-20",
    "2025-01": "2025-02-24",
}
RELEASE_DATE_EVIDENCE = {
    "methodology": "https://ec.europa.eu/eurostat/cache/metadata/en/prc_hicp_esms.htm",
    "2020-03": "https://ec.europa.eu/eurostat/documents/2995521/10294628/2-17042020-AP-EN.pdf/3229e469-7748-a31e-c3e8-60949cea7641",
    "2020-04": "https://ec.europa.eu/eurostat/documents/2995521/10294852/2-20052020-AP-EN.pdf",
    "2020-05": "https://ec.europa.eu/eurostat/web/products-euro-indicators/-/2-17062020-ap",
    "2020-06": "https://ec.europa.eu/eurostat/documents/2995521/11107828/2-17072020-AP-EN.pdf/9b5bd6a9-3002-7a65-197a-e046f030c600",
    "2024-01": "https://ec.europa.eu/eurostat/web/products-euro-indicators/w/2-22022024-ap",
    "2024-07": "https://ec.europa.eu/eurostat/web/products-euro-indicators/w/2-20082024-ap",
    "2025-01": "https://ec.europa.eu/eurostat/web/products-euro-indicators/w/2-24022025-ap",
}
RELEASE_DATE_EVIDENCE_SHA256 = {
    "methodology": "cc5f8cfea4d303f866fc4314f3eba82f017bba7975cc228e8bab04a15cef5dd2",
    "2020-03": "4ffe5030aeeb5c7fdfcd8bd07f670b52fd6f3a97505e12b691a00df8fa8f6e22",
    "2020-04": "9df1400eba2d046bfbc8f19264c1179f1e8254aaea005e6e087c623382e558bb",
    "2020-05": "3cdf387a5ade5b75ff235775e42e95722e9bcd451672c496b10ed654872161bb",
    "2020-06": "4d97864702ec73a0e3ca0b9027936c1599b2a902e080f27a87412f59c4017165",
    "2024-01": "ea25e34c4e94fff93354850606f20decc452ff4762ba4678468a8cf04f62c0fe",
    "2024-07": "7d7050064acfa16a854f5ef20d6b1b7d0b6776d6be7d175897a7cb019a036c2b",
    "2025-01": "e89c0668577e36ca17f6ea4b2aed26fcb067a4d78b0c4999e834e7a09925c0c5",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_singleton_cube(
    payload: Mapping[str, Any], *, expected_ids: list[str], expected: Mapping[str, str]
) -> tuple[Mapping[str, int], Mapping[str, Any]]:
    if payload.get("class") != "dataset" or payload.get("source") != "ESTAT":
        raise ValueError("Eurostat dataset identity mismatch")
    if payload.get("id") != expected_ids:
        raise ValueError("Eurostat dimension identity mismatch")
    size = payload.get("size")
    if not isinstance(size, list) or len(size) != len(expected_ids):
        raise ValueError("Eurostat cube size metadata is invalid")
    dimensions = payload.get("dimension") or {}
    for offset, (key, category) in enumerate(expected.items()):
        indexes = ((dimensions.get(key) or {}).get("category") or {}).get("index") or {}
        if size[offset] != 1 or indexes != {category: 0}:
            raise ValueError(f"Eurostat singleton category mismatch: {key}")
    time_index = ((dimensions.get("time") or {}).get("category") or {}).get("index") or {}
    if size[-1] != len(time_index) or set(time_index.values()) != set(range(size[-1])):
        raise ValueError("Eurostat time dimension is not contiguous")
    values = payload.get("value") or {}
    if not isinstance(values, Mapping):
        raise ValueError("Eurostat values are invalid")
    return time_index, values


def fetch_eurostat_fpd(timeout: int = 30) -> bytes:
    response = requests.get(EUROSTAT_FPD_URL, timeout=timeout)
    response.raise_for_status()
    if not response.content or len(response.content) > 5_000_000:
        raise ValueError("Eurostat FPD response is empty or oversized")
    return response.content


def fetch_eurostat_current(timeout: int = 30) -> bytes:
    response = requests.get(EUROSTAT_CURRENT_URL, timeout=timeout)
    response.raise_for_status()
    if not response.content or len(response.content) > 5_000_000:
        raise ValueError("Eurostat current HICP response is empty or oversized")
    return response.content


def fetch_release_date_evidence(timeout: int = 30) -> dict[str, bytes]:
    evidence: dict[str, bytes] = {}
    for key, url in RELEASE_DATE_EVIDENCE.items():
        response = requests.get(url, timeout=timeout)
        response.raise_for_status()
        raw = response.content
        if not raw or len(raw) > 2_000_000:
            raise ValueError(f"Eurostat release evidence is empty or oversized: {key}")
        if hashlib.sha256(raw).hexdigest() != RELEASE_DATE_EVIDENCE_SHA256[key]:
            raise ValueError(f"Eurostat release evidence changed and requires review: {key}")
        evidence[key] = raw
    return evidence


def parse_eurostat_fpd(raw: bytes) -> list[dict[str, Any]]:
    payload = json.loads(raw)
    expected = {"freq": "M", "unit": "I15", "coicop18": "TOTAL", "release": "FIN", "geo": "NL"}
    time_index, values = _validate_singleton_cube(
        payload,
        expected_ids=["freq", "unit", "coicop18", "release", "geo", "time"],
        expected=expected,
    )
    raw_hash = hashlib.sha256(raw).hexdigest()
    rows = []
    for month, published_at in RECOVERY_RELEASE_DATES.items():
        position = time_index.get(month)
        value = values.get(str(position)) if position is not None else None
        if value is None or not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError(f"Eurostat FPD missing governed month: {month}")
        rows.append({
            "observation_month": month,
            "value": float(value),
            "release_date": published_at,
            "available_at": published_at + "T23:59:59+00:00",
            "release_date_evidence": RELEASE_DATE_EVIDENCE[month],
            "release_date_evidence_sha256": RELEASE_DATE_EVIDENCE_SHA256[month],
            "source_payload_hash": raw_hash,
            "source_vintage": "eurostat:prc_hicp_fpd:FIN:I15:NL:TOTAL",
        })
    return rows


def add_eurostat_current_snapshot(
    rows: list[dict[str, Any]], raw: bytes, *, retrieved_at: str
) -> list[dict[str, Any]]:
    payload = json.loads(raw)
    expected = {"freq": "M", "unit": "I15", "coicop": "CP00", "geo": "NL"}
    time_index, values = _validate_singleton_cube(
        payload,
        expected_ids=["freq", "unit", "coicop", "geo", "time"],
        expected=expected,
    )
    raw_hash = hashlib.sha256(raw).hexdigest()
    enriched = []
    for row in rows:
        month = row["observation_month"]
        position = time_index.get(month)
        value = values.get(str(position)) if position is not None else None
        if value is None or not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError(f"Eurostat current HICP missing governed month: {month}")
        enriched.append({
            **row,
            "revised_value": float(value),
            "revised_available_at": retrieved_at,
            "revised_source_payload_hash": raw_hash,
            "revised_source_vintage": "eurostat:prc_hicp_midx:current_snapshot:I15:NL:CP00",
        })
    return enriched


def write_private_eurostat_fpd(
    private_root: Path, raw: bytes, current_raw: bytes, rows: list[Mapping[str, Any]],
    *, retrieved_at: str, owner_profile_id: str, measurement_profile_id: str,
    release_date_evidence: Mapping[str, bytes] | None = None,
) -> dict[str, Any]:
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw_path = private_root / "eurostat-prc-hicp-fpd-nl-raw.json"
    current_raw_path = private_root / "eurostat-prc-hicp-midx-nl-current-raw.json"
    rows_path = private_root / "eurostat-prc-hicp-fpd-nl-recoveries.csv"
    raw_path.write_bytes(raw)
    current_raw_path.write_bytes(current_raw)
    with rows_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    os.chmod(raw_path, 0o600)
    os.chmod(current_raw_path, 0o600)
    os.chmod(rows_path, 0o600)
    evidence_files = []
    if release_date_evidence is not None:
        if set(release_date_evidence) != set(RELEASE_DATE_EVIDENCE):
            raise ValueError("complete Eurostat release-date evidence set required")
        for key, evidence_raw in release_date_evidence.items():
            digest = hashlib.sha256(evidence_raw).hexdigest()
            if digest != RELEASE_DATE_EVIDENCE_SHA256[key]:
                raise ValueError(f"Eurostat release evidence hash mismatch: {key}")
            evidence_path = private_root / f"release-date-evidence-{key}.bin"
            evidence_path.write_bytes(evidence_raw)
            os.chmod(evidence_path, 0o600)
            evidence_files.append({
                "key": key,
                "path": evidence_path.name,
                "url": RELEASE_DATE_EVIDENCE[key],
                "sha256": digest,
            })
    lineage = {
        "schema_version": "1.0",
        "artifact": "eurostat_nl_hicp_first_published_gap_recovery",
        "owner_profile_id": owner_profile_id,
        "measurement_profile_id": measurement_profile_id,
        "retrieved_at": retrieved_at,
        "source_url": EUROSTAT_FPD_URL,
        "current_source_url": EUROSTAT_CURRENT_URL,
        "dataset": "prc_hicp_fpd",
        "dimensions": {"freq": "M", "unit": "I15", "coicop18": "TOTAL", "release": "FIN", "geo": "NL"},
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "current_raw_sha256": hashlib.sha256(current_raw).hexdigest(),
        "normalized_sha256": hashlib.sha256(rows_path.read_bytes()).hexdigest(),
        "recovered_months": [row["observation_month"] for row in rows],
        "release_date_evidence": RELEASE_DATE_EVIDENCE,
        "release_date_evidence_sha256": RELEASE_DATE_EVIDENCE_SHA256,
        "release_date_evidence_retrieved_at": "2026-08-04",
        "release_date_evidence_files": sorted(evidence_files, key=lambda item: item["key"]),
        "release_calendar_sha256": hashlib.sha256(json.dumps(
            {
                "dates": RECOVERY_RELEASE_DATES,
                "evidence": RELEASE_DATE_EVIDENCE,
                "evidence_sha256": RELEASE_DATE_EVIDENCE_SHA256,
            },
            sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest(),
        "controls": {
            "first_published_dataset": True,
            "retrieval_time_used_as_publication_time": False,
            "database_mutation_performed": False,
            "capital_deployment_authorized": False,
        },
    }
    lineage_path = private_root / "eurostat-prc-hicp-fpd-nl-lineage.json"
    lineage_path.write_text(json.dumps(lineage, indent=2, sort_keys=True) + "\n")
    os.chmod(lineage_path, 0o600)
    return lineage


def load_verified_eurostat_recoveries(
    lineage_path: Path, *, owner_profile_id: str, measurement_profile_id: str,
    expected_lineage_sha256: str,
) -> list[dict[str, str]]:
    if len(expected_lineage_sha256) != 64 or any(
        char not in "0123456789abcdef" for char in expected_lineage_sha256
    ):
        raise ValueError("expected Eurostat lineage SHA-256 is invalid")
    if _sha256(lineage_path) != expected_lineage_sha256:
        raise ValueError("Eurostat private lineage hash mismatch")
    lineage = json.loads(lineage_path.read_text())
    if (
        lineage.get("artifact") != "eurostat_nl_hicp_first_published_gap_recovery"
        or lineage.get("owner_profile_id") != owner_profile_id
        or lineage.get("measurement_profile_id") != measurement_profile_id
        or lineage.get("source_url") != EUROSTAT_FPD_URL
        or lineage.get("current_source_url") != EUROSTAT_CURRENT_URL
        or lineage.get("release_date_evidence") != RELEASE_DATE_EVIDENCE
        or lineage.get("release_date_evidence_sha256") != RELEASE_DATE_EVIDENCE_SHA256
    ):
        raise ValueError("Eurostat lineage governance binding mismatch")
    expected_calendar_hash = hashlib.sha256(json.dumps(
        {
            "dates": RECOVERY_RELEASE_DATES,
            "evidence": RELEASE_DATE_EVIDENCE,
            "evidence_sha256": RELEASE_DATE_EVIDENCE_SHA256,
        },
        sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    if lineage.get("release_calendar_sha256") != expected_calendar_hash:
        raise ValueError("Eurostat release calendar lineage mismatch")

    evidence_files = lineage.get("release_date_evidence_files")
    if not isinstance(evidence_files, list) or {
        str(item.get("key")) for item in evidence_files if isinstance(item, Mapping)
    } != set(RELEASE_DATE_EVIDENCE):
        raise ValueError("Eurostat release evidence archive is incomplete")
    for item in evidence_files:
        evidence_path = lineage_path.parent / str(item["path"])
        key = str(item["key"])
        if (
            not evidence_path.is_file()
            or item.get("url") != RELEASE_DATE_EVIDENCE[key]
            or item.get("sha256") != RELEASE_DATE_EVIDENCE_SHA256[key]
            or _sha256(evidence_path) != RELEASE_DATE_EVIDENCE_SHA256[key]
        ):
            raise ValueError(f"Eurostat archived release evidence mismatch: {key}")

    root = lineage_path.parent
    raw_path = root / "eurostat-prc-hicp-fpd-nl-raw.json"
    current_path = root / "eurostat-prc-hicp-midx-nl-current-raw.json"
    rows_path = root / "eurostat-prc-hicp-fpd-nl-recoveries.csv"
    expected_hashes = {
        raw_path: lineage.get("raw_sha256"),
        current_path: lineage.get("current_raw_sha256"),
        rows_path: lineage.get("normalized_sha256"),
    }
    if any(not path.is_file() or _sha256(path) != expected for path, expected in expected_hashes.items()):
        raise ValueError("Eurostat evidence file hash mismatch")

    expected_rows = add_eurostat_current_snapshot(
        parse_eurostat_fpd(raw_path.read_bytes()), current_path.read_bytes(),
        retrieved_at=str(lineage["retrieved_at"]),
    )
    with rows_path.open(encoding="utf-8", newline="") as handle:
        actual_rows = list(csv.DictReader(handle))
    canonical_expected = [{key: str(value) for key, value in row.items()} for row in expected_rows]
    if actual_rows != canonical_expected:
        raise ValueError("Eurostat normalized rows do not match authenticated raw evidence")
    return actual_rows
