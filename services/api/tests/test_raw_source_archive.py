from __future__ import annotations

import copy
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DatabaseError

from app.fund_policy.raw_source_archive import (
    AUTHORITY,
    build_raw_source_manifest,
    build_raw_source_package,
    bytes_hash,
    canonical_archive_entry,
    canonical_bytes,
    canonicalize_url,
    content_hash,
    load_raw_source_package,
    persist_raw_source_archive,
    verify_raw_source_manifest,
    verify_raw_source_package,
    verify_stored_raw_source_archive,
    write_raw_source_package,
)
from app.migrations.runner import MIGRATIONS
from app.migrations.versions.v20260806_0250_fund_raw_source_archives import (
    dialect_types,
    upgrade,
)


RETRIEVED_AT = datetime(2026, 8, 6, 12, tzinfo=timezone.utc)


def _entry(
    name: str,
    payload: bytes = b'{"value":1}\n',
    *,
    batch: str = "batch-20260806-1",
    profile: str = "pilot_project_owner_personal_fund",
    source: str = "fred_alfred",
    url: str = "https://api.stlouisfed.org/fred/series/observations",
    retrieved_at: datetime = RETRIEVED_AT,
    content_type: str = "application/json; charset=utf-8",
) -> dict:
    return canonical_archive_entry(
        payload,
        source_id=source,
        canonical_url=url,
        retrieved_at=retrieved_at,
        content_type=content_type,
        logical_payload_name=name,
        retrieval_batch_id=batch,
        research_profile_id=profile,
    )


@pytest.fixture
def entries() -> list[dict]:
    return [
        _entry("gdp-vintages", b"\x00first\xff"),
        _entry("receipts-vintages", b"second\r\n"),
    ]


@pytest.fixture
def sqlite_engine():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
    return engine


def test_migration_is_registered_and_uses_native_binary_types() -> None:
    # Look the migration up by revision rather than taking MIGRATIONS[-1]:
    # position in the list is not the invariant under test, and asserting on it
    # makes this fail every time any unrelated migration is appended.
    by_revision = {m.revision: m for m in MIGRATIONS}
    migration = by_revision.get("20260806_0250")
    assert migration is not None, "fund_raw_source_archives migration is not registered"
    assert migration.down_revision == "20260806_0249"
    assert migration.module.endswith("v20260806_0250_fund_raw_source_archives")
    assert dialect_types("sqlite")["bytes"] == "BLOB"
    assert dialect_types("postgresql")["bytes"] == "BYTEA"
    assert dialect_types("sqlite")["boolean"] == "INTEGER"
    assert dialect_types("postgresql")["boolean"] == "BOOLEAN"


def test_sqlite_migration_creates_exact_archive_tables(sqlite_engine) -> None:
    inspector = inspect(sqlite_engine)
    assert {
        "fund_raw_source_archive_manifests",
        "fund_raw_source_archive_payloads",
    }.issubset(inspector.get_table_names())
    columns = {
        column["name"]: str(column["type"]).upper()
        for column in inspector.get_columns("fund_raw_source_archive_payloads")
    }
    assert "BLOB" in columns["response_bytes"]


def test_exact_response_bytes_hash_length_and_metadata_are_bound(entries) -> None:
    entry = entries[0]
    assert entry["response_bytes"] == b"\x00first\xff"
    assert entry["content_length"] == 7
    assert entry["payload_sha256"] == hashlib.sha256(b"\x00first\xff").hexdigest()
    assert entry["canonical_url"].startswith("https://")
    assert entry["retrieved_at"] == "2026-08-06T12:00:00.000000Z"
    assert bytes_hash(entry["response_bytes"]) == entry["payload_sha256"]


def test_declared_hash_and_length_mismatches_fail() -> None:
    with pytest.raises(ValueError, match="content length"):
        canonical_archive_entry(
            b"abc",
            source_id="source",
            canonical_url="https://example.com/data",
            retrieved_at=RETRIEVED_AT,
            content_type="application/octet-stream",
            logical_payload_name="payload",
            retrieval_batch_id="batch",
            research_profile_id="profile",
            declared_content_length=2,
        )
    with pytest.raises(ValueError, match="payload hash"):
        canonical_archive_entry(
            b"abc",
            source_id="source",
            canonical_url="https://example.com/data",
            retrieved_at=RETRIEVED_AT,
            content_type="application/octet-stream",
            logical_payload_name="payload",
            retrieval_batch_id="batch",
            research_profile_id="profile",
            declared_payload_sha256="0" * 64,
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/data",
        "https://example.com/data?api_key=secret",
        "https://example.com/data?key=secret",
        "https://example.com/data?sig=secret",
        "https://example.com/data?signature=secret",
        "https://example.com/data?X-Amz-Signature=secret",
        "https://example.com/data?X-Amz-Credential=secret",
        "https://example.com/data?access-token=secret",
        "https://example.com/data?apikey=secret",
        "https://example.com/data?apiKey=secret",
        "https://example.com/data?accesskey=secret",
        "https://example.com/data?clientsecret=secret",
        "https://example.com/data?authToken=secret",
        "https://user:contact@example.com/data",
        "https://example.com/data#fragment",
        "https://example.com:bad/data",
        "not-a-url",
    ],
)
def test_malformed_non_https_or_secret_bearing_urls_fail(url) -> None:
    with pytest.raises(ValueError):
        canonicalize_url(url)


def test_safe_query_parameters_are_retained_in_canonical_order() -> None:
    assert canonicalize_url(
        "https://EXAMPLE.com:443/data?series_id=GDP&file_type=json"
    ) == "https://example.com/data?file_type=json&series_id=GDP"


@pytest.mark.parametrize(
    "mutation",
    [
        {"declared_content_length": True},
        {"declared_content_length": math.nan},
        {"retrieved_at": "2026-08-06T12:00:00"},
        {"retrieved_at": math.inf},
        {"content_type": "application/json\nX-Secret: value"},
        {"logical_payload_name": "../../payload"},
        {"source_id": "bad source"},
    ],
)
def test_invalid_or_non_finite_metadata_fails(mutation) -> None:
    arguments = {
        "source_id": "source",
        "canonical_url": "https://example.com/data",
        "retrieved_at": RETRIEVED_AT,
        "content_type": "application/json",
        "logical_payload_name": "payload",
        "retrieval_batch_id": "batch",
        "research_profile_id": "profile",
    }
    arguments.update(mutation)
    with pytest.raises(ValueError):
        canonical_archive_entry(b"abc", **arguments)


def test_manifest_order_and_hash_are_canonical_and_zero_authority(entries) -> None:
    forward = build_raw_source_manifest(entries)
    reverse = build_raw_source_manifest(reversed(entries))
    assert forward == reverse
    assert forward["manifest_hash"] == content_hash({
        key: value for key, value in forward.items() if key != "manifest_hash"
    })
    assert [item["logical_payload_name"] for item in forward["payloads"]] == [
        "gdp-vintages",
        "receipts-vintages",
    ]
    assert forward["historical_pit_authority"] is False
    assert forward["authority"] == AUTHORITY
    assert not any(forward["authority"].values())
    assert "response_bytes" not in json.dumps(forward)
    assert "api_key" not in json.dumps(forward).lower()


def test_duplicate_batch_name_and_cross_batch_manifest_are_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        build_raw_source_manifest([_entry("same", b"a"), _entry("same", b"b")])
    with pytest.raises(ValueError, match="exactly one batch"):
        build_raw_source_manifest([_entry("one", batch="a"), _entry("two", batch="b")])


def test_manifest_tamper_and_authority_escalation_are_rejected(entries) -> None:
    manifest = build_raw_source_manifest(entries)
    tampered = copy.deepcopy(manifest)
    tampered["payloads"][0]["content_length"] += 1
    assert verify_raw_source_manifest(tampered, entries)["verified"] is False

    escalated = copy.deepcopy(manifest)
    escalated["authority"]["historical_pit_authority"] = True
    escalated_without_hash = {key: value for key, value in escalated.items() if key != "manifest_hash"}
    escalated["manifest_hash"] = content_hash(escalated_without_hash)
    result = verify_raw_source_manifest(escalated, entries)
    assert result == {"verified": False, "reason": "authority_mismatch"}


def test_package_round_trip_binds_complete_wrapper_and_exact_bytes(entries, tmp_path) -> None:
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    wrapper = {key: value for key, value in package.items() if key != "package_payload_hash"}
    assert package["package_payload_hash"] == content_hash(wrapper)
    binding = write_raw_source_package(package, tmp_path / "archive.package.json")
    loaded_manifest, loaded_entries, loaded_binding = load_raw_source_package(
        Path(binding["package_path"]), expected_manifest_hash=manifest["manifest_hash"]
    )
    assert loaded_manifest == manifest
    assert [item["response_bytes"] for item in loaded_entries] == [
        b"\x00first\xff",
        b"second\r\n",
    ]
    assert loaded_binding == binding


def test_package_byte_and_metadata_tampering_are_rejected(entries, tmp_path) -> None:
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    tampered = copy.deepcopy(package)
    tampered["payloads"][0]["response_base64"] = "YWJj"
    with pytest.raises(ValueError, match="package payload hash"):
        verify_raw_source_package(tampered)

    path = tmp_path / "archive.json"
    binding = write_raw_source_package(package, path)
    path.write_bytes(path.read_bytes().replace(
        package["package_payload_hash"].encode("ascii"), b"0" * 64, 1
    ))
    with pytest.raises(ValueError):
        load_raw_source_package(path, expected_manifest_hash=binding["manifest_hash"])


def test_sqlite_apply_idempotent_replay_verify_and_exact_bytes(sqlite_engine, entries) -> None:
    manifest = build_raw_source_manifest(entries)
    with sqlite_engine.begin() as conn:
        first = persist_raw_source_archive(conn, manifest, entries)
        replay = persist_raw_source_archive(conn, manifest, entries)
        stored_bytes = conn.execute(text("""
            SELECT response_bytes FROM fund_raw_source_archive_payloads
            WHERE logical_payload_name='gdp-vintages'
        """)).scalar_one()
        flags = conn.execute(text("""
            SELECT historical_pit_authority FROM fund_raw_source_archive_manifests
        """)).scalar_one()
    assert first["applied"] is True
    assert replay["applied"] is False and replay["already_present"] is True
    assert stored_bytes == b"\x00first\xff"
    assert flags in (False, 0)
    with sqlite_engine.connect() as conn:
        assert verify_stored_raw_source_archive(conn, manifest["manifest_hash"])["verified"]


def test_conflicting_batch_replay_is_rejected(sqlite_engine, entries) -> None:
    manifest = build_raw_source_manifest(entries)
    conflict_entries = [_entry("gdp-vintages", b"different")]
    conflict_manifest = build_raw_source_manifest(conflict_entries)
    with sqlite_engine.begin() as conn:
        persist_raw_source_archive(conn, manifest, entries)
    with pytest.raises(ValueError, match="conflicting content"):
        with sqlite_engine.begin() as conn:
            persist_raw_source_archive(conn, conflict_manifest, conflict_entries)


def test_append_only_triggers_reject_update_and_delete(sqlite_engine, entries) -> None:
    manifest = build_raw_source_manifest(entries)
    with sqlite_engine.begin() as conn:
        persist_raw_source_archive(conn, manifest, entries)
    with pytest.raises(DatabaseError, match="immutable"):
        with sqlite_engine.begin() as conn:
            conn.execute(text("UPDATE fund_raw_source_archive_manifests SET payload_count=9"))
    with pytest.raises(DatabaseError, match="immutable"):
        with sqlite_engine.begin() as conn:
            conn.execute(text("DELETE FROM fund_raw_source_archive_payloads"))


def test_insert_guard_rejects_extra_and_orphan_payloads(sqlite_engine, entries) -> None:
    manifest = build_raw_source_manifest(entries)
    with sqlite_engine.begin() as conn:
        persist_raw_source_archive(conn, manifest, entries)
    with pytest.raises(DatabaseError, match="extra or orphan"):
        with sqlite_engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO fund_raw_source_archive_payloads
                  (archive_entry_hash,manifest_hash,retrieval_batch_id,research_profile_id,
                   logical_payload_name,source_id,canonical_url,retrieved_at,content_type,
                   content_length,payload_sha256,response_bytes)
                SELECT :entry,manifest_hash,retrieval_batch_id,research_profile_id,
                       'extra-payload',source_id,canonical_url,retrieved_at,content_type,
                       content_length,payload_sha256,response_bytes
                FROM fund_raw_source_archive_payloads LIMIT 1
            """), {"entry": "e" * 64})
    with pytest.raises(DatabaseError, match="extra or orphan"):
        with sqlite_engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO fund_raw_source_archive_payloads
                  (archive_entry_hash,manifest_hash,retrieval_batch_id,research_profile_id,
                   logical_payload_name,source_id,canonical_url,retrieved_at,content_type,
                   content_length,payload_sha256,response_bytes)
                VALUES
                  (:entry,:manifest,'orphan-batch','profile','orphan-payload','source',
                   'https://example.com/data','2026-08-06T00:00:00Z','application/json',
                   2,:payload,X'7b7d')
            """), {
                "entry": "f" * 64,
                "manifest": "0" * 64,
                "payload": "a" * 64,
            })


def test_stored_byte_tamper_breaks_verification_and_idempotent_replay(sqlite_engine, entries) -> None:
    manifest = build_raw_source_manifest(entries)
    with sqlite_engine.begin() as conn:
        persist_raw_source_archive(conn, manifest, entries)
        conn.execute(text("DROP TRIGGER trg_fund_raw_source_archive_payloads_no_update"))
        conn.execute(text("""
            UPDATE fund_raw_source_archive_payloads SET response_bytes=X'74616D7065726564'
            WHERE logical_payload_name='gdp-vintages'
        """))
    with sqlite_engine.connect() as conn:
        result = verify_stored_raw_source_archive(conn, manifest["manifest_hash"])
    assert result["verified"] is False
    with pytest.raises(ValueError, match="invalid stored archive"):
        with sqlite_engine.begin() as conn:
            persist_raw_source_archive(conn, manifest, entries)


def test_transaction_rollback_is_atomic(sqlite_engine, entries) -> None:
    manifest = build_raw_source_manifest(entries)
    with pytest.raises(RuntimeError):
        with sqlite_engine.begin() as conn:
            persist_raw_source_archive(conn, manifest, entries)
            raise RuntimeError("force rollback")
    with sqlite_engine.connect() as conn:
        assert conn.execute(text(
            "SELECT count(*) FROM fund_raw_source_archive_manifests"
        )).scalar_one() == 0
        assert conn.execute(text(
            "SELECT count(*) FROM fund_raw_source_archive_payloads"
        )).scalar_one() == 0


def test_cli_preview_has_no_network_package_or_database_side_effects(
    tmp_path, monkeypatch, capsys
) -> None:
    from scripts import archive_fund_source_payloads as cli

    plan = tmp_path / "requests.json"
    plan.write_text(json.dumps([{
        "source_id": "fred_alfred",
        "logical_payload_name": "gdp-vintages",
        "canonical_url": "https://api.stlouisfed.org/fred/series/observations",
    }]), encoding="utf-8")
    monkeypatch.setattr(
        cli,
        "download_exact_entries",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("network called")),
    )
    monkeypatch.setattr(
        cli,
        "_ensure_env",
        lambda: (_ for _ in ()).throw(AssertionError("database initialized")),
    )
    assert cli.main([
        "preview",
        "--request-plan", str(plan),
        "--retrieval-batch-id", "batch-preview",
        "--research-profile-id", "profile-preview",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["provider_call_performed"] is False
    assert result["package_write_performed"] is False
    assert result["database_write_performed"] is False


def test_cli_download_then_explicit_apply_never_downloads_during_apply(
    sqlite_engine, tmp_path, monkeypatch, capsys
) -> None:
    from app import db
    from scripts import archive_fund_source_payloads as cli

    plan = tmp_path / "requests.json"
    plan.write_text(json.dumps([{
        "source_id": "fred_alfred",
        "logical_payload_name": "gdp-vintages",
        "canonical_url": "https://api.stlouisfed.org/fred/series/observations",
    }]), encoding="utf-8")
    package_path = tmp_path / "archive.package.json"

    class Response:
        headers = {"Content-Type": "application/json", "Content-Length": "3"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def geturl(self):
            return "https://api.stlouisfed.org/fred/series/observations"

        def read(self):
            return b"raw"

    monkeypatch.setattr(cli, "_open_without_redirects", lambda: lambda _request: Response())
    assert cli.main([
        "download",
        "--request-plan", str(plan),
        "--retrieval-batch-id", "batch-download",
        "--research-profile-id", "profile-download",
        "--package-out", str(package_path),
    ]) == 0
    downloaded = json.loads(capsys.readouterr().out)
    assert downloaded["database_write_performed"] is False
    assert package_path.exists()

    monkeypatch.setattr(db, "get_engine", lambda: sqlite_engine)
    monkeypatch.setattr(
        cli,
        "download_exact_entries",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("provider called on apply")),
    )
    assert cli.main([
        "apply",
        "--package", str(package_path),
        "--expected-manifest-hash", downloaded["manifest"]["manifest_hash"],
    ]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["provider_call_performed"] is False
    assert applied["persistence"]["applied"] is True

    assert cli.main([
        "verify",
        "--manifest-hash", downloaded["manifest"]["manifest_hash"],
    ]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["database_write_performed"] is False
    assert verified["verification"]["verified"] is True


def test_default_downloader_disables_redirect_following() -> None:
    from scripts.archive_fund_source_payloads import _RejectRedirects

    handler = _RejectRedirects()
    assert handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example/") is None


def test_postgresql_schema_selector_is_dialect_specific() -> None:
    from scripts import archive_fund_source_payloads as cli

    statements = []
    conn = SimpleNamespace(
        engine=SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
        execute=lambda statement: statements.append(str(statement)),
    )
    cli._select_public_schema(conn)
    assert statements == ["SET LOCAL search_path TO public"]
    statements.clear()
    conn.engine.dialect.name = "sqlite"
    cli._select_public_schema(conn)
    assert statements == []


def test_canonical_json_rejects_non_finite_and_secret_keys() -> None:
    with pytest.raises(ValueError, match="non-finite"):
        canonical_bytes({"value": math.inf})
    with pytest.raises(ValueError, match="secret-bearing"):
        canonical_bytes({"api_token": "redacted-or-not"})
