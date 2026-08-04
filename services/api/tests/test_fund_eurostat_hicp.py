from __future__ import annotations

import json
import hashlib
from types import SimpleNamespace

import pytest
from app.fund_policy import eurostat_hicp as hicp

from app.fund_policy.eurostat_hicp import (
    RECOVERY_RELEASE_DATES,
    add_eurostat_current_snapshot,
    load_verified_eurostat_recoveries,
    parse_eurostat_fpd,
    write_private_eurostat_fpd,
)
from scripts.build_fund_nl_hicp_vintages import load_reviewed_hicp_overrides


def _payload(*, current: bool = False):
    months = list(RECOVERY_RELEASE_DATES)
    ids = ["freq", "unit", "coicop", "geo", "time"] if current else [
        "freq", "unit", "coicop18", "release", "geo", "time"
    ]
    dimension = {
        "freq": {"category": {"index": {"M": 0}}},
        "unit": {"category": {"index": {"I15": 0}}},
        "geo": {"category": {"index": {"NL": 0}}},
        "time": {"category": {"index": dict(zip(months, range(len(months))))}},
    }
    if current:
        dimension["coicop"] = {"category": {"index": {"CP00": 0}}}
    else:
        dimension["coicop18"] = {"category": {"index": {"TOTAL": 0}}}
        dimension["release"] = {"category": {"index": {"FIN": 0}}}
    return {
        "class": "dataset", "source": "ESTAT", "id": ids,
        "size": [1] * (len(ids) - 1) + [len(months)],
        "dimension": dimension,
        "value": {str(index): 100 + index for index in range(len(months))},
    }


def test_eurostat_first_published_parser_recovers_governed_months():
    months = list(RECOVERY_RELEASE_DATES)
    payload = _payload()
    rows = parse_eurostat_fpd(json.dumps(payload).encode())

    assert [row["observation_month"] for row in rows] == months
    assert rows[-1]["release_date"] == RECOVERY_RELEASE_DATES[months[-1]]
    assert rows[-1]["available_at"].endswith("T23:59:59+00:00")
    assert all(row["source_vintage"].endswith("FIN:I15:NL:TOTAL") for row in rows)


def test_current_snapshot_is_kept_separate_from_first_published_values():
    months = list(RECOVERY_RELEASE_DATES)
    first = [{
        "observation_month": month, "value": 100.0,
        "available_at": "2025-01-01T00:00:00+00:00",
        "source_payload_hash": "a", "source_vintage": "first",
    } for month in months]
    payload = _payload(current=True)
    payload["value"] = {str(index): 101 + index for index in range(len(months))}
    rows = add_eurostat_current_snapshot(
        first, json.dumps(payload).encode(), retrieved_at="2026-08-04T00:00:00+00:00"
    )

    assert rows[0]["value"] == 100.0
    assert rows[0]["revised_value"] == 101.0


def test_parser_rejects_non_singleton_filtered_dimension():
    payload = _payload()
    payload["size"][0] = 2
    payload["dimension"]["freq"]["category"]["index"]["Q"] = 1
    with pytest.raises(ValueError, match="singleton category"):
        parse_eurostat_fpd(json.dumps(payload).encode())


def test_verified_loader_reparses_and_authenticates_evidence(tmp_path, monkeypatch):
    release_evidence = {
        key: f"official evidence {key}".encode() for key in hicp.RELEASE_DATE_EVIDENCE
    }
    monkeypatch.setattr(hicp, "RELEASE_DATE_EVIDENCE_SHA256", {
        key: hashlib.sha256(raw).hexdigest() for key, raw in release_evidence.items()
    })
    raw = json.dumps(_payload()).encode()
    current_raw = json.dumps(_payload(current=True)).encode()
    retrieved_at = "2026-08-04T00:00:00+00:00"
    rows = add_eurostat_current_snapshot(
        parse_eurostat_fpd(raw), current_raw, retrieved_at=retrieved_at
    )
    private_root = (
        tmp_path / "services/api/.fund-account-truth/owner/inflation-vintages"
    )
    write_private_eurostat_fpd(
        private_root, raw, current_raw, rows, retrieved_at=retrieved_at,
        owner_profile_id="owner", measurement_profile_id="measurement",
        release_date_evidence=release_evidence,
    )
    lineage_path = private_root / "eurostat-prc-hicp-fpd-nl-lineage.json"
    digest = hashlib.sha256(lineage_path.read_bytes()).hexdigest()

    verified = load_verified_eurostat_recoveries(
        lineage_path, owner_profile_id="owner", measurement_profile_id="measurement",
        expected_lineage_sha256=digest,
    )
    assert len(verified) == len(RECOVERY_RELEASE_DATES)

    artifact = {
        "owner_profile_id": "owner",
        "measurement_profile_id": "measurement",
        "eurostat_fpd_lineage": {
            "private_reference": str(lineage_path.relative_to(tmp_path)),
            "sha256": digest,
        },
    }
    artifact_path = tmp_path / "docs/hicp.json"
    artifact_path.parent.mkdir()
    artifact_path.write_text(json.dumps(artifact))
    profile = SimpleNamespace(
        profile_id="measurement", owner_profile_id="owner",
        payload={"hurdles": {"inflation": {
            "reviewed_vintage_artifact_reference": "docs/hicp.json",
            "reviewed_vintage_artifact_sha256": hashlib.sha256(
                artifact_path.read_bytes()
            ).hexdigest(),
        }}},
    )
    owner = SimpleNamespace(profile_id="owner")
    assert len(load_reviewed_hicp_overrides(profile, owner, tmp_path)) == len(
        RECOVERY_RELEASE_DATES
    )

    bad_profile = SimpleNamespace(
        **{**profile.__dict__, "payload": {"hurdles": {"inflation": {
            **profile.payload["hurdles"]["inflation"],
            "reviewed_vintage_artifact_sha256": "0" * 64,
        }}}}
    )
    with pytest.raises(ValueError, match="trust anchor mismatch"):
        load_reviewed_hicp_overrides(bad_profile, owner, tmp_path)

    artifact["owner_profile_id"] = "other"
    artifact_path.write_text(json.dumps(artifact))
    profile.payload["hurdles"]["inflation"]["reviewed_vintage_artifact_sha256"] = (
        hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    )
    with pytest.raises(ValueError, match="owner or measurement binding mismatch"):
        load_reviewed_hicp_overrides(profile, owner, tmp_path)

    artifact["owner_profile_id"] = "owner"
    artifact["eurostat_fpd_lineage"]["private_reference"] = "outside/lineage.json"
    artifact_path.write_text(json.dumps(artifact))
    profile.payload["hurdles"]["inflation"]["reviewed_vintage_artifact_sha256"] = (
        hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    )
    with pytest.raises(ValueError, match="outside owner scope"):
        load_reviewed_hicp_overrides(profile, owner, tmp_path)

    rows_path = private_root / "eurostat-prc-hicp-fpd-nl-recoveries.csv"
    rows_path.write_text(rows_path.read_text().replace("100.0", "999.0", 1))
    with pytest.raises(ValueError, match="evidence file hash mismatch"):
        load_verified_eurostat_recoveries(
            lineage_path, owner_profile_id="owner",
            measurement_profile_id="measurement",
            expected_lineage_sha256=digest,
        )
