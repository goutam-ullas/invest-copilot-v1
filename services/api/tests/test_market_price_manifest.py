from __future__ import annotations

import copy
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DatabaseError

from app.fund_policy.market_price_manifest import (
    ADJUSTMENT_BASIS,
    ARCHIVE_CLASS,
    COVERAGE_EXPECTATIONS,
    POSTGRES_INSERT_CHUNK_SIZE,
    REQUIRED_SYMBOLS,
    _insert_snapshot_rows,
    bind_normalized_extract,
    build_market_price_manifest,
    build_market_price_package,
    build_request_contract,
    canonical_package_bytes,
    content_hash,
    extract_yfinance_rows,
    load_market_price_package,
    persist_market_price_manifest,
    validate_fixed_coverage,
    verify_market_price_manifest,
    verify_stored_market_price_manifest,
    write_private_market_price_package,
)
from app.migrations.versions.v20260806_0249_fund_market_price_manifests import (
    dialect_types,
    upgrade,
)


AS_OF = "2026-08-04"
ARCHIVED_AT = datetime(2026, 8, 6, 12, tzinfo=timezone.utc)
CODE_HASH = "a" * 64
INCEPTIONS = {
    "SPY": "1993-01-29",
    "XLK": "1998-12-22",
    "USO": "2006-04-10",
}


def _valid_base_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for symbol in REQUIRED_SYMBOLS:
        for offset, value in enumerate(pd.bdate_range(INCEPTIONS[symbol], AS_OF)):
            rows.append({
                "provider_id": "yfinance",
                "provider_symbol": symbol,
                "symbol": symbol,
                "region": "us",
                "observation_date": value.date().isoformat(),
                "currency": "USD",
                "close_tr": 100 + offset / 1000,
                "adjustment_basis": ADJUSTMENT_BASIS,
            })
    return rows


@pytest.fixture(scope="module")
def sealed_rows():
    rows, extract_hash = bind_normalized_extract(
        _valid_base_rows(), archive_retrieved_at=ARCHIVED_AT
    )
    return rows, extract_hash


def _manifest(rows, batch="batch-1"):
    return build_market_price_manifest(
        rows,
        research_profile_id="research-owner-1",
        retrieval_batch_id=batch,
        request_contract=build_request_contract(as_of=AS_OF),
        provider_package_version="1.4.0",
        code_hash=CODE_HASH,
    )


@pytest.fixture
def sqlite_engine():
    value = create_engine("sqlite:///:memory:")
    with value.begin() as conn:
        upgrade(conn)
    return value


def test_manifest_binds_fixed_coverage_archive_time_and_zero_authority(sealed_rows):
    rows, extract_hash = sealed_rows
    manifest = _manifest(rows)
    assert manifest["archive_class"] == ARCHIVE_CLASS
    assert manifest["normalized_provider_extract_hash"] == extract_hash
    assert manifest["historical_known_by_timestamp"] is None
    assert manifest["historical_pit_authority"] is False
    assert manifest["raw_provider_response_payloads_retained"] is False
    assert manifest["authority"]["historical_pit_authority"] is False
    assert manifest["authority"]["deployable_weight"] == 0
    assert manifest["coverage"]["contract"] == COVERAGE_EXPECTATIONS
    assert all(
        item["monthly_continuity_complete"] is True
        and item["terminal_lag_calendar_days"] <= 7
        for item in manifest["coverage"]["symbols"].values()
    )
    assert "available_at" not in rows[0]
    assert "source_payload_hash" not in rows[0]
    assert rows[0]["archive_retrieved_at"].startswith("2026-08-06")


def test_archive_retrieval_cannot_predate_as_of_or_latest_observation():
    rows, _ = bind_normalized_extract(
        _valid_base_rows(),
        archive_retrieved_at=datetime(1990, 1, 1, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError, match="archive_retrieved_at must be on or after"):
        _manifest(rows)


@pytest.mark.parametrize("failure", ["inception", "daily", "month", "terminal"])
def test_fixed_coverage_fails_closed_for_every_required_dimension(sealed_rows, failure):
    rows = [dict(row) for row in sealed_rows[0]]
    if failure == "inception":
        rows = [
            row for row in rows
            if row["symbol"] != "SPY" or row["observation_date"] >= "1993-02-08"
        ]
        match = "inception"
    elif failure == "daily":
        rows = [
            row for index, row in enumerate(rows)
            if row["symbol"] != "SPY" or index % 3 == 0
        ]
        match = "insufficient daily rows"
    elif failure == "month":
        rows = [
            row for row in rows
            if row["symbol"] != "XLK" or not row["observation_date"].startswith("2015-06")
        ]
        match = "monthly continuity"
    else:
        rows = [
            row for row in rows
            if row["symbol"] != "USO" or row["observation_date"] <= "2026-07-24"
        ]
        match = "terminal observation lag"
    with pytest.raises(ValueError, match=match):
        validate_fixed_coverage(rows, as_of_date=AS_OF)


def test_request_contract_is_fixed_and_rejects_bool_int_bypass(sealed_rows):
    contract = build_request_contract(as_of=AS_OF)
    assert contract["start"] == "1993-01-01"
    with pytest.raises(ValueError, match="fixed market extract start"):
        build_request_contract(start="1998-01-01", as_of=AS_OF)
    with pytest.raises(ValueError, match="auto_adjust"):
        build_market_price_manifest(
            sealed_rows[0], research_profile_id="r", retrieval_batch_id="b",
            request_contract={**contract, "auto_adjust": 1},
            provider_package_version="1.4.0", code_hash=CODE_HASH,
        )


def test_rows_reject_known_by_fields_cross_provider_and_hash_tamper(sealed_rows):
    mixed = _valid_base_rows()
    mixed[0]["provider_id"] = "fmp"
    with pytest.raises(ValueError, match="cross-provider"):
        bind_normalized_extract(mixed, archive_retrieved_at=ARCHIVED_AT)

    rows = [dict(row) for row in sealed_rows[0]]
    rows[0]["available_at"] = "1993-01-29T23:59:59Z"
    with pytest.raises(ValueError, match="forbidden historical-known-by"):
        _manifest(rows)

    rows = [dict(row) for row in sealed_rows[0]]
    rows[0]["close_tr"] = "999"
    with pytest.raises(ValueError, match="extract hash"):
        _manifest(rows)


def test_fresh_extraction_uses_exact_calls_and_no_column_fallback():
    calls = []

    def download(symbol, **kwargs):
        calls.append((symbol, kwargs))
        start = INCEPTIONS[symbol]
        return pd.DataFrame(
            {"Close": range(100, 100 + len(pd.bdate_range(start, AS_OF)))},
            index=pd.bdate_range(start, AS_OF),
        )

    rows, _ = extract_yfinance_rows(
        build_request_contract(as_of=AS_OF),
        archive_retrieved_at=ARCHIVED_AT,
        downloader=download,
    )
    assert [item[0] for item in calls] == list(REQUIRED_SYMBOLS)
    assert all(item[1] == {
        "start": "1993-01-01",
        "end": "2026-08-05",
        "interval": "1d",
        "auto_adjust": True,
        "actions": False,
        "progress": False,
        "threads": False,
    } for item in calls)
    assert len(rows) > 20_000

    columns = pd.MultiIndex.from_tuples([("Close", "OTHER")])
    with pytest.raises(ValueError, match="no exact SPY column"):
        extract_yfinance_rows(
            build_request_contract(as_of=AS_OF),
            archive_retrieved_at=ARCHIVED_AT,
            downloader=lambda *_args, **_kwargs: pd.DataFrame(
                [[100.0]], columns=columns, index=pd.to_datetime([AS_OF])
            ),
        )


def test_preview_package_is_private_canonical_bound_and_reloads(sealed_rows, tmp_path):
    rows = sealed_rows[0]
    manifest = _manifest(rows)
    package = build_market_price_package(manifest, rows)
    binding = write_private_market_price_package(package, directory=tmp_path)
    path = Path(binding["package_path"])
    assert path.exists()
    assert path.name.endswith(f"-{binding['package_file_sha256']}.json")
    assert path.stat().st_mode & 0o777 == 0o600
    loaded, loaded_binding = load_market_price_package(
        path, expected_manifest_hash=manifest["manifest_hash"]
    )
    assert loaded == package
    assert loaded_binding == binding
    hash_basis = {
        key: value for key, value in package.items() if key != "package_payload_hash"
    }
    assert package["package_payload_hash"] == content_hash(hash_basis)
    assert set(package) == {
        "schema_version", "artifact", "package_version", "package_payload_hash",
        "manifest", "rows",
    }


def test_package_rejects_wrong_expected_hash_noncanonical_or_tampered_bytes(sealed_rows, tmp_path):
    manifest = _manifest(sealed_rows[0])
    binding = write_private_market_price_package(
        build_market_price_package(manifest, sealed_rows[0]), directory=tmp_path
    )
    path = Path(binding["package_path"])
    with pytest.raises(ValueError, match="expected manifest"):
        load_market_price_package(path, expected_manifest_hash="b" * 64)

    package = json.loads(path.read_bytes())
    noncanonical = json.dumps(package, indent=2).encode() + b"\n"
    bad = tmp_path / path.name
    bad.write_bytes(noncanonical)
    with pytest.raises(ValueError, match="file SHA-256"):
        load_market_price_package(bad, expected_manifest_hash=manifest["manifest_hash"])


def test_package_rejects_external_authority_and_filename_only_rename(sealed_rows, tmp_path):
    manifest = _manifest(sealed_rows[0])
    package = build_market_price_package(manifest, sealed_rows[0])

    malicious = {**package, "trade_authority": True}
    raw = canonical_package_bytes(malicious)
    raw_hash = hashlib.sha256(raw).hexdigest()
    malicious_path = tmp_path / (
        f"fund-market-price-{manifest['manifest_hash']}-{raw_hash}.json"
    )
    malicious_path.write_bytes(raw)
    with pytest.raises(ValueError, match="authority/outcome field outside manifest"):
        load_market_price_package(
            malicious_path, expected_manifest_hash=manifest["manifest_hash"]
        )

    nested = copy.deepcopy(package)
    nested["rows"][0]["metadata"] = {"trade_authority": True}
    nested_raw = canonical_package_bytes(nested)
    nested_hash = hashlib.sha256(nested_raw).hexdigest()
    nested_path = tmp_path / (
        f"fund-market-price-{manifest['manifest_hash']}-{nested_hash}.json"
    )
    nested_path.write_bytes(nested_raw)
    with pytest.raises(ValueError, match="authority/outcome field outside manifest"):
        load_market_price_package(
            nested_path, expected_manifest_hash=manifest["manifest_hash"]
        )

    binding = write_private_market_price_package(package, directory=tmp_path)
    original = Path(binding["package_path"])
    renamed = tmp_path / f"fund-market-price-{'b' * 64}-{binding['package_file_sha256']}.json"
    renamed.write_bytes(original.read_bytes())
    with pytest.raises(ValueError, match="filename manifest hash"):
        load_market_price_package(renamed, expected_manifest_hash=manifest["manifest_hash"])


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("schema_version", "2.0", "schema_version"),
        ("package_version", "fund-market-price-package:v999", "package version"),
    ],
)
def test_package_requires_exact_schema_and_package_versions(
    sealed_rows, tmp_path, field, value, message
):
    manifest = _manifest(sealed_rows[0])
    package = build_market_price_package(manifest, sealed_rows[0])
    package[field] = value
    basis = {key: item for key, item in package.items() if key != "package_payload_hash"}
    package["package_payload_hash"] = content_hash(basis)
    raw = canonical_package_bytes(package)
    file_hash = hashlib.sha256(raw).hexdigest()
    path = tmp_path / f"fund-market-price-{manifest['manifest_hash']}-{file_hash}.json"
    path.write_bytes(raw)
    with pytest.raises(ValueError, match=message):
        load_market_price_package(path, expected_manifest_hash=manifest["manifest_hash"])


def test_postgresql_snapshot_insert_is_bounded_multi_row_not_per_row():
    class _Dialect:
        name = "postgresql"

    class _Engine:
        dialect = _Dialect()

    class _Connection:
        engine = _Engine()

        def __init__(self):
            self.calls = []

        def execute(self, statement, params):
            self.calls.append((str(statement), params))

    payload = []
    for index in range(POSTGRES_INSERT_CHUNK_SIZE * 2 + 1):
        payload.append({
            "manifest_hash": "a" * 64,
            "row_hash": f"{index:064x}",
            "symbol": "SPY",
            "provider_symbol": "SPY",
            "provider_id": "yfinance",
            "region": "us",
            "observation_date": "2026-08-04",
            "archive_retrieved_at": "2026-08-06T00:00:00+00:00",
            "currency": "USD",
            "close_tr": "100",
            "adjustment_basis": ADJUSTMENT_BASIS,
            "normalized_extract_hash": "b" * 64,
        })
    connection = _Connection()
    _insert_snapshot_rows(connection, payload)
    assert len(connection.calls) == 3
    assert [len(params) // 12 for _, params in connection.calls] == [500, 500, 1]
    assert all(statement.count("),(") <= 499 for statement, _ in connection.calls)


def test_sqlite_apply_replay_verify_booleans_triggers_and_rollback(sqlite_engine, sealed_rows):
    rows = sealed_rows[0]
    manifest = _manifest(rows)
    with sqlite_engine.begin() as conn:
        first = persist_market_price_manifest(conn, manifest, rows)
        second = persist_market_price_manifest(conn, manifest, rows)
        flags = conn.execute(text(
            "SELECT raw_provider_response_payloads_retained,historical_pit_authority "
            "FROM fund_market_price_manifests"
        )).one()
    assert first["applied"] is True
    assert second["applied"] is False and second["already_present"] is True
    assert tuple(flags) in ((False, False), (0, 0))
    with sqlite_engine.connect() as conn:
        assert verify_stored_market_price_manifest(conn, manifest["manifest_hash"])["verified"]
    with pytest.raises(DatabaseError, match="immutable"):
        with sqlite_engine.begin() as conn:
            conn.execute(text("UPDATE fund_market_price_manifests SET row_count=9"))
    with pytest.raises(DatabaseError, match="append-only"):
        with sqlite_engine.begin() as conn:
            conn.execute(text("DELETE FROM fund_market_price_snapshot_rows"))

    second_manifest = _manifest(rows, batch="batch-rollback")
    with pytest.raises(RuntimeError):
        with sqlite_engine.begin() as conn:
            persist_market_price_manifest(conn, second_manifest, rows)
            raise RuntimeError("force rollback")
    with sqlite_engine.connect() as conn:
        assert conn.execute(text(
            "SELECT count(*) FROM fund_market_price_manifests"
        )).scalar_one() == 1


def test_idempotent_replay_refuses_corrupt_stored_rows(sqlite_engine, sealed_rows):
    rows = sealed_rows[0]
    manifest = _manifest(rows)
    with sqlite_engine.begin() as conn:
        persist_market_price_manifest(conn, manifest, rows)
        conn.execute(text("DROP TRIGGER trg_fund_market_price_snapshot_rows_no_update"))
        conn.execute(text(
            "UPDATE fund_market_price_snapshot_rows SET close_tr='999' "
            "WHERE symbol='SPY' AND observation_date='1993-01-29'"
        ))
    with pytest.raises(ValueError, match="invalid stored market rows"):
        with sqlite_engine.begin() as conn:
            persist_market_price_manifest(conn, manifest, rows)


def test_cli_apply_consumes_package_without_provider_call(
    sqlite_engine, sealed_rows, tmp_path, monkeypatch, capsys
):
    from app import db
    from scripts import seal_fund_market_prices as cli

    manifest = _manifest(sealed_rows[0])
    binding = write_private_market_price_package(
        build_market_price_package(manifest, sealed_rows[0]), directory=tmp_path
    )
    monkeypatch.setattr(db, "get_engine", lambda: sqlite_engine)
    monkeypatch.setattr(
        cli,
        "extract_yfinance_rows",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("provider called")),
    )
    assert cli.main([
        "apply",
        "--package", binding["package_path"],
        "--expected-manifest-hash", manifest["manifest_hash"],
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["provider_call_performed"] is False
    assert result["package_binding"] == binding


def test_cli_selects_public_schema_for_postgresql():
    from types import SimpleNamespace

    from scripts import seal_fund_market_prices as cli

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


def test_cli_preview_writes_bound_private_package(sealed_rows, tmp_path, monkeypatch, capsys):
    from scripts import seal_fund_market_prices as cli

    rows, extract_hash = sealed_rows
    monkeypatch.setattr(
        cli, "extract_yfinance_rows", lambda *_args, **_kwargs: (rows, extract_hash)
    )
    monkeypatch.setattr(cli, "version", lambda _package: "1.4.0")
    assert cli.main([
        "preview",
        "--research-profile-id", "research-owner-1",
        "--retrieval-batch-id", "preview-batch",
        "--as-of", AS_OF,
        "--package-dir", str(tmp_path),
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    binding = result["package_binding"]
    assert result["provider_call_performed"] is True
    assert result["database_write_performed"] is False
    assert Path(binding["package_path"]).exists()
    assert Path(binding["package_path"]).name.endswith(
        f"-{binding['package_file_sha256']}.json"
    )


def test_migration_boolean_types_cover_sqlite_and_postgresql():
    assert dialect_types("sqlite")["boolean"] == "INTEGER"
    assert dialect_types("sqlite")["false"] == "0"
    assert dialect_types("postgresql")["boolean"] == "BOOLEAN"
    assert dialect_types("postgresql")["false"] == "FALSE"


@pytest.mark.skipif(
    not os.getenv("FUND_MARKET_PRICE_TEST_POSTGRES_URL"),
    reason="set FUND_MARKET_PRICE_TEST_POSTGRES_URL to a disposable PostgreSQL database",
)
def test_postgresql_jsonb_boolean_rollback_triggers_and_replay(sealed_rows):
    engine = create_engine(os.environ["FUND_MARKET_PRICE_TEST_POSTGRES_URL"])
    schema = f"fund_market_price_test_{uuid.uuid4().hex}"
    rows = sealed_rows[0]
    manifest = _manifest(rows)
    try:
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        with engine.begin() as conn:
            conn.execute(text(f'SET search_path TO "{schema}"'))
            upgrade(conn)
            first = persist_market_price_manifest(conn, manifest, rows)
            replay = persist_market_price_manifest(conn, manifest, rows)
            types = dict(conn.execute(text("""
                SELECT column_name,data_type FROM information_schema.columns
                WHERE table_schema=:schema AND table_name='fund_market_price_manifests'
                  AND column_name IN ('manifest_json','historical_pit_authority')
            """), {"schema": schema}).all())
            flags = conn.execute(text(
                "SELECT raw_provider_response_payloads_retained,historical_pit_authority "
                "FROM fund_market_price_manifests"
            )).one()
        assert first["applied"] is True
        assert replay["already_present"] is True
        assert types == {"historical_pit_authority": "boolean", "manifest_json": "jsonb"}
        assert tuple(flags) == (False, False)

        rollback_manifest = _manifest(rows, batch="postgres-rollback")
        with pytest.raises(RuntimeError):
            with engine.begin() as conn:
                conn.execute(text(f'SET search_path TO "{schema}"'))
                persist_market_price_manifest(conn, rollback_manifest, rows)
                raise RuntimeError("force rollback")
        with engine.connect() as conn:
            conn.execute(text(f'SET search_path TO "{schema}"'))
            assert conn.execute(text(
                "SELECT count(*) FROM fund_market_price_manifests"
            )).scalar_one() == 1

        with pytest.raises(DatabaseError, match="immutable"):
            with engine.begin() as conn:
                conn.execute(text(f'SET search_path TO "{schema}"'))
                conn.execute(text("UPDATE fund_market_price_manifests SET row_count=9"))
    finally:
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
