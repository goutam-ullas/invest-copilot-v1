from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.fund_policy.fred_vintages import (
    FredVintageClient,
    FredVintageObservation,
    ingest_fred_vintages,
    parse_initial_release_observations,
    parse_revision_observations,
    summarize_fred_vintages,
)
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import upgrade


def test_parse_revision_observations_normalizes_initial_release_and_revision():
    parsed = parse_revision_observations("CPIAUCSL", [{
        "date": "2025-01-01",
        "CPIAUCSL_20250212": "319.086",
        "CPIAUCSL_20260213": "318.961",
        "CPIAUCSL_bad": "100",
    }])
    assert [(row.available_at, row.value) for row in parsed] == [
        ("2025-02-12T00:00:00+00:00", 319.086),
        ("2026-02-13T00:00:00+00:00", 318.961),
    ]


def test_parse_initial_release_observations_uses_realtime_start():
    parsed = parse_initial_release_observations("DGS10", [{
        "realtime_start": "2025-01-03",
        "realtime_end": "9999-12-31",
        "date": "2025-01-02",
        "value": "4.57",
    }])
    assert parsed == [FredVintageObservation(
        "DGS10", "2025-01-02", "2025-01-03T00:00:00+00:00", 4.57
    )]


def test_client_requires_key_and_bounds_chunk_size():
    with pytest.raises(ValueError, match="FRED_API_KEY"):
        FredVintageClient("")
    with pytest.raises(ValueError, match="chunk_size"):
        FredVintageClient("x" * 32, vintage_chunk_size=0)


class _ErrorResponse:
    status_code = 403


class _ErrorSession:
    def get(self, *_args, **_kwargs):
        return _ErrorResponse()


class _TimeoutSession:
    def get(self, *_args, **_kwargs):
        import requests

        raise requests.ReadTimeout("secret-bearing request timed out")


def test_http_errors_do_not_expose_api_key():
    key = "sensitive-key-that-must-not-escape"
    client = FredVintageClient(key, session=_ErrorSession())
    with pytest.raises(RuntimeError) as error:
        client.vintage_dates("CPIAUCSL")
    assert key not in str(error.value)


def test_transport_errors_are_retried_and_sanitized():
    key = "sensitive-key-that-must-not-escape"
    client = FredVintageClient(key, session=_TimeoutSession(), max_attempts=1)
    with pytest.raises(RuntimeError) as error:
        client.vintage_dates("CPIAUCSL")
    assert key not in str(error.value)
    assert "after 1 attempts" in str(error.value)


class _FixtureClient:
    def release_id(self, series_id: str) -> str:
        return "fred_release:10"

    def revisions(self, series_id: str) -> list[FredVintageObservation]:
        return [
            FredVintageObservation(series_id, "2025-01-01", "2025-02-12T00:00:00+00:00", 319.086),
            FredVintageObservation(series_id, "2025-01-01", "2026-02-13T00:00:00+00:00", 318.961),
        ]

    def initial_releases(self, series_id: str) -> list[FredVintageObservation]:
        return self.revisions(series_id)[:1]


def test_ingestion_is_idempotent_and_preserves_revision_lineage():
    engine = create_engine("sqlite:///:memory:")
    retrieved_at = datetime(2026, 8, 4, tzinfo=timezone.utc)
    with engine.begin() as conn:
        upgrade(conn)
        first = ingest_fred_vintages(
            conn,
            client=_FixtureClient(),
            research_profile_id="research_v1",
            source_registry_hash="registry-hash",
            series_ids=["CPIAUCSL"],
            retrieved_at=retrieved_at,
            include_revisions=True,
        )
        second = ingest_fred_vintages(
            conn,
            client=_FixtureClient(),
            research_profile_id="research_v1",
            source_registry_hash="registry-hash",
            series_ids=["CPIAUCSL"],
            retrieved_at=retrieved_at,
            include_revisions=True,
        )
        rows = conn.execute(text("""
            SELECT observation_date, available_at, release_id, revision_id,
                   value, source_payload_hash
            FROM fund_macro_source_vintages ORDER BY available_at
        """)).mappings().all()

    assert first["vintage_rows"] == 2
    assert second["vintage_rows"] == 0
    assert second["attempted_rows"] == 2
    assert second["inserted_rows"] == 0
    assert first["observation_mode"] == "all_revisions"
    assert len(rows) == 2
    assert rows[0]["release_id"] == "fred_release:10"
    assert rows[0]["revision_id"].endswith("2025-02-12")
    assert rows[0]["source_payload_hash"] != rows[1]["source_payload_hash"]

    with engine.connect() as conn:
        summary = summarize_fred_vintages(conn, research_profile_id="research_v1")
    assert summary["series_count"] == 1
    assert summary["vintage_rows"] == 2
    assert summary["series"]["CPIAUCSL"]["observation_count"] == 1
    assert summary["series"]["CPIAUCSL"]["revision_rows"] == 1
    assert len(summary["content_hash"]) == 64
