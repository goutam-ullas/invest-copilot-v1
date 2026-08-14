from __future__ import annotations

import hashlib
import json
import pathlib
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DatabaseError

from app.fund_policy.fred_vintages import FredVintageObservation, ingest_fred_vintages
from app.fund_policy.macro_vintage_manifest import (
    ARCHIVE_CLASS,
    build_vintage_manifest,
    persist_vintage_manifest,
    resolve_row_source_registry_hash,
    validate_archived_registry_definition,
    verify_stored_vintage_manifest,
    verify_vintage_manifest,
)
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import (
    upgrade as ensure_vintage_schema,
)
from app.migrations.versions.v20260806_0248_macro_vintage_manifests import (
    upgrade as ensure_manifest_schema,
)


REGISTRY_HASH = "a" * 64
ARCHIVED_REGISTRY_FILE_SHA256 = (
    "76338c1357c3b9a2965cff691947bf95f7dad4acc1d01be301774d6442ddc2d4"
)


@pytest.fixture
def engine():
    value = create_engine("sqlite:///:memory:")
    with value.begin() as conn:
        ensure_vintage_schema(conn)
    return value


def _insert_rows(
    conn,
    *,
    reverse=False,
    registry_hash=REGISTRY_HASH,
    research_profile_id="research_v1",
):
    rows = [
        {
            "series": "CPI", "date": "2025-01-01", "available": "2025-02-01T00:00:00+00:00",
            "retrieved": "2026-08-01T12:00:00+00:00", "revision": "CPI:2025-01:first",
            "value": 100.0, "payload": "1" * 64,
        },
        {
            "series": "GDP", "date": "2025-01-01", "available": "2025-03-01T00:00:00+00:00",
            "retrieved": "2026-08-02T12:00:00+00:00", "revision": "GDP:2025-01:first",
            "value": 200.50, "payload": "2" * 64,
        },
    ]
    if reverse:
        rows.reverse()
    conn.execute(text("""
        INSERT INTO fund_macro_source_vintages
          (research_profile_id,source_registry_hash,source_id,series_id,observation_date,
           available_at,retrieved_at,release_id,revision_id,value,source_payload_hash)
        VALUES (:profile,:registry,'fred_alfred',:series,:date,:available,:retrieved,
                'release',:revision,:value,:payload)
    """), [
        {**row, "registry": registry_hash, "profile": research_profile_id}
        for row in rows
    ])


def _build(conn):
    return build_vintage_manifest(
        conn,
        research_profile_id="research_v1",
        source_registry_hash=REGISTRY_HASH,
        source_id="fred_alfred",
        retrieval_batch_id="normalized-baseline:2026-08-06",
        as_of="2026-08-06",
    )


def test_manifest_hash_is_canonical_and_binds_scope_batch_coverage_and_rows():
    first_engine = create_engine("sqlite:///:memory:")
    second_engine = create_engine("sqlite:///:memory:")
    manifests = []
    for candidate, reverse in ((first_engine, False), (second_engine, True)):
        with candidate.begin() as conn:
            ensure_vintage_schema(conn)
            _insert_rows(conn, reverse=reverse)
            manifests.append(_build(conn))
    assert manifests[0] == manifests[1]
    manifest = manifests[0]
    assert manifest["archive_class"] == ARCHIVE_CLASS
    assert manifest["raw_provider_payloads_retained"] is False
    assert "raw provider response payloads are not retained" in manifest["retention_disclosure"]
    assert manifest["source_registry_hash"] == REGISTRY_HASH
    assert manifest["source_id"] == "fred_alfred"
    assert manifest["series_ids"] == ["CPI", "GDP"]
    assert manifest["retrieval_batch"]["batch_id"] == "normalized-baseline:2026-08-06"
    assert manifest["retrieval_batch"]["retrieval_timestamp_count"] == 2
    assert manifest["coverage"]["series"]["CPI"]["row_count"] == 1
    assert manifest["row_count"] == 2
    assert len(manifest["dataset_hash"]) == len(manifest["manifest_hash"]) == 64


def test_preview_and_live_verification_do_not_apply_schema(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
    with engine.connect() as conn:
        manifest = _build(conn)
        result = verify_vintage_manifest(conn, manifest)
        tables = set(inspect(conn).get_table_names())
    assert result["verified"] is True
    assert "fund_macro_vintage_manifests" not in tables


def test_apply_is_explicit_idempotent_and_stored_manifest_verifies(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        ensure_manifest_schema(conn)
        manifest = _build(conn)
        first = persist_vintage_manifest(conn, manifest)
        second = persist_vintage_manifest(conn, manifest)
        count = conn.execute(text("SELECT count(*) FROM fund_macro_vintage_manifests")).scalar_one()
    assert first["applied"] is True
    assert second["applied"] is False and second["already_present"] is True
    assert count == 1
    with engine.connect() as conn:
        assert verify_stored_vintage_manifest(conn, manifest["manifest_hash"])["verified"] is True


def test_live_row_tamper_and_scope_growth_invalidate_manifest(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        manifest = _build(conn)
        conn.execute(text("UPDATE fund_macro_source_vintages SET value=999 WHERE series_id='CPI'"))
        tampered = verify_vintage_manifest(conn, manifest)
    assert tampered["verified"] is False
    assert tampered["reason"] == "live_rows_do_not_match_manifest"


def test_manifest_rejects_mixed_registry_and_missing_requested_series(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        conn.execute(text(
            "UPDATE fund_macro_source_vintages SET source_registry_hash=:hash WHERE series_id='GDP'"
        ), {"hash": "b" * 64})
        with pytest.raises(ValueError, match="source registry"):
            _build(conn)
        with pytest.raises(ValueError, match="ambiguous registry lineage"):
            resolve_row_source_registry_hash(
                conn,
                research_profile_id="research_v1",
                source_id="fred_alfred",
            )
        with pytest.raises(ValueError, match="coverage is incomplete"):
            build_vintage_manifest(
                conn, research_profile_id="research_v1", source_registry_hash=REGISTRY_HASH,
                source_id="fred_alfred", retrieval_batch_id="batch", as_of="2026-08-06",
                series_ids=["CPI", "MISSING"],
            )


def test_registry_hash_is_resolved_from_archived_rows_not_current_config(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        assert resolve_row_source_registry_hash(
            conn,
            research_profile_id="research_v1",
            source_id="fred_alfred",
        ) == REGISTRY_HASH


def test_registry_hash_resolution_is_scoped_to_requested_series(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        conn.execute(text(
            "UPDATE fund_macro_source_vintages SET source_registry_hash=:hash "
            "WHERE series_id='GDP'"
        ), {"hash": "b" * 64})
        assert resolve_row_source_registry_hash(
            conn,
            research_profile_id="research_v1",
            source_id="fred_alfred",
            series_ids=["CPI"],
        ) == REGISTRY_HASH
        assert resolve_row_source_registry_hash(
            conn,
            research_profile_id="research_v1",
            source_id="fred_alfred",
            series_ids=["GDP"],
        ) == "b" * 64
        with pytest.raises(ValueError, match="ambiguous registry lineage"):
            resolve_row_source_registry_hash(
                conn,
                research_profile_id="research_v1",
                source_id="fred_alfred",
                series_ids=["CPI", "GDP"],
            )


def test_supplied_archived_registry_definition_validates_and_is_bound():
    path = (
        pathlib.Path(__file__).parents[1]
        / "config/fund_research/source_registries/account_independent_v1-f6b0d170.json"
    )
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ARCHIVED_REGISTRY_FILE_SHA256
    definition = json.loads(raw)
    binding = validate_archived_registry_definition(
        definition,
        archive_file_sha256=ARCHIVED_REGISTRY_FILE_SHA256,
        research_profile_id="account_independent_v1",
        source_registry_hash=definition["source_registry_hash"],
        source_id="fred_alfred",
    )
    assert binding["archive_file_sha256"] == ARCHIVED_REGISTRY_FILE_SHA256
    assert binding["definition"]["source_registry"] == definition["source_registry"]


def test_manifest_binds_and_reverifies_archived_registry_definition(engine):
    registry = [{"id": "fred_alfred", "provider": "Federal Reserve Bank"}]
    registry_hash = hashlib.sha256(json.dumps(
        registry, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")).hexdigest()
    definition = {
        "schema_version": "1.0",
        "artifact": "fund_research_source_registry_archive",
        "research_profile_id": "research_v1",
        "source_registry_hash": registry_hash,
        "source_registry": registry,
        "controls": {
            "historical_definition_only": True,
            "current_source_registry_claimed": False,
        },
    }
    archive_file_sha256 = hashlib.sha256(
        json.dumps(
            definition, ensure_ascii=True, separators=(",", ":"), sort_keys=True
        ).encode("ascii") + b"\n"
    ).hexdigest()
    with engine.begin() as conn:
        _insert_rows(conn, registry_hash=registry_hash)
        manifest = build_vintage_manifest(
            conn,
            research_profile_id="research_v1",
            source_registry_hash=registry_hash,
            source_id="fred_alfred",
            retrieval_batch_id="archived-registry-batch",
            as_of="2026-08-06",
            archived_registry_definition=definition,
            archived_registry_file_sha256=archive_file_sha256,
        )
        assert manifest["source_registry_definition"]["definition"] == definition
        assert manifest["raw_provider_payloads_retained"] is False
        assert verify_vintage_manifest(conn, manifest)["verified"] is True


def test_archived_registry_definition_rejects_unproven_file_hash():
    registry = [{"id": "fred_alfred"}]
    registry_hash = hashlib.sha256(json.dumps(
        registry, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("ascii")).hexdigest()
    definition = {
        "artifact": "fund_research_source_registry_archive",
        "research_profile_id": "research_v1",
        "source_registry_hash": registry_hash,
        "source_registry": registry,
        "controls": {
            "historical_definition_only": True,
            "current_source_registry_claimed": False,
        },
    }
    with pytest.raises(ValueError, match="does not match canonical definition"):
        validate_archived_registry_definition(
            definition, archive_file_sha256="c" * 64,
            research_profile_id="research_v1", source_registry_hash=registry_hash,
            source_id="fred_alfred",
        )


def test_archived_registry_definition_rejects_wrong_or_missing_lineage(engine):
    definition = {
        "schema_version": "1.0",
        "artifact": "fund_research_source_registry_archive",
        "research_profile_id": "research_v1",
        "source_registry_hash": "b" * 64,
        "source_registry": [{"id": "fred_alfred"}],
        "controls": {
            "historical_definition_only": True,
            "current_source_registry_claimed": False,
        },
    }
    archive_file_sha256 = hashlib.sha256(
        json.dumps(
            definition, ensure_ascii=True, separators=(",", ":"), sort_keys=True
        ).encode("ascii") + b"\n"
    ).hexdigest()
    with engine.begin() as conn:
        _insert_rows(conn)
        with pytest.raises(ValueError, match="supplied together"):
            build_vintage_manifest(
                conn, research_profile_id="research_v1", source_registry_hash=REGISTRY_HASH,
                source_id="fred_alfred", retrieval_batch_id="batch", as_of="2026-08-06",
                archived_registry_definition=definition,
            )
        with pytest.raises(ValueError, match="does not match archived row lineage"):
            build_vintage_manifest(
                conn, research_profile_id="research_v1", source_registry_hash=REGISTRY_HASH,
                source_id="fred_alfred", retrieval_batch_id="batch", as_of="2026-08-06",
                archived_registry_definition=definition,
                archived_registry_file_sha256=archive_file_sha256,
            )


class _FredClient:
    def __init__(self, value):
        self.value = value

    def release_id(self, _series_id):
        return "fred_release:10"

    def initial_releases(self, series_id):
        return [FredVintageObservation(
            series_id, "2025-01-01", "2025-02-12T00:00:00+00:00", self.value
        )]

    def revisions(self, series_id):
        return self.initial_releases(series_id)


def test_fred_identical_duplicate_is_noop_but_conflicting_content_fails(engine):
    kwargs = {
        "research_profile_id": "research_v1",
        "source_registry_hash": REGISTRY_HASH,
        "series_ids": ["CPIAUCSL"],
        "retrieved_at": datetime(2026, 8, 4, tzinfo=timezone.utc),
    }
    with engine.begin() as conn:
        first = ingest_fred_vintages(conn, client=_FredClient(319.086), **kwargs)
    with engine.begin() as conn:
        second = ingest_fred_vintages(
            conn, client=_FredClient(319.086),
            **{**kwargs, "retrieved_at": datetime(2026, 8, 5, tzinfo=timezone.utc)},
        )
        row = conn.execute(text(
            "SELECT value,retrieved_at FROM fund_macro_source_vintages"
        )).one()
    assert float(row.value) == pytest.approx(319.086)
    assert str(row.retrieved_at).startswith("2026-08-04")
    assert first["attempted_rows"] == first["inserted_rows"] == 1
    assert second["attempted_rows"] == 1
    assert second["inserted_rows"] == 0
    with pytest.raises(ValueError, match="conflicting duplicate"):
        with engine.begin() as conn:
            ingest_fred_vintages(conn, client=_FredClient(318.0), **kwargs)
    with engine.connect() as conn:
        assert float(conn.execute(text(
            "SELECT value FROM fund_macro_source_vintages"
        )).scalar_one()) == pytest.approx(319.086)


class _ConflictingResponseClient(_FredClient):
    def initial_releases(self, series_id):
        return [
            FredVintageObservation(
                series_id, "2025-01-01", "2025-02-12T00:00:00+00:00", 319.086
            ),
            FredVintageObservation(
                series_id, "2025-01-01", "2025-02-12T00:00:00+00:00", 318.0
            ),
        ]


def test_fred_conflicting_duplicate_in_one_response_is_atomic(engine):
    with engine.begin() as conn:
        with pytest.raises(ValueError, match="conflicting duplicate"):
            ingest_fred_vintages(
                conn,
                client=_ConflictingResponseClient(0),
                research_profile_id="research_v1",
                source_registry_hash=REGISTRY_HASH,
                series_ids=["CPIAUCSL"],
            )
        assert conn.execute(text(
            "SELECT count(*) FROM fund_macro_source_vintages"
        )).scalar_one() == 0


def test_same_batch_id_cannot_be_resealed_with_different_scope(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        ensure_manifest_schema(conn)
        full = _build(conn)
        persist_vintage_manifest(conn, full)
        narrower = build_vintage_manifest(
            conn, research_profile_id="research_v1", source_registry_hash=REGISTRY_HASH,
            source_id="fred_alfred", retrieval_batch_id="normalized-baseline:2026-08-06",
            as_of="2026-08-06", series_ids=["CPI"],
        )
        with pytest.raises(ValueError, match="already sealed"):
            persist_vintage_manifest(conn, narrower)


def test_sealed_manifest_is_append_only_at_database_boundary(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        ensure_manifest_schema(conn)
        manifest = _build(conn)
        persist_vintage_manifest(conn, manifest)
    with pytest.raises(DatabaseError, match="immutable"):
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE fund_macro_vintage_manifests SET status='changed'"
            ))
    with pytest.raises(DatabaseError, match="immutable"):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM fund_macro_vintage_manifests"))


def test_source_vintages_are_append_only_after_manifest_migration(engine):
    with engine.begin() as conn:
        _insert_rows(conn)
        ensure_manifest_schema(conn)
    with pytest.raises(DatabaseError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE fund_macro_source_vintages SET value=999 WHERE series_id='CPI'"
            ))
    with pytest.raises(DatabaseError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM fund_macro_source_vintages WHERE series_id='CPI'"))
    with engine.connect() as conn:
        assert conn.execute(text(
            "SELECT count(*) FROM fund_macro_source_vintages"
        )).scalar_one() == 2
