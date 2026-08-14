from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts.extract_pre_inception_proxy_evidence import read_database_url

from app.fund_policy.pre_inception_proxy_evidence import (
    ECB_SERIES,
    MARKET_SYMBOLS,
    canonical_csv_bytes,
    publish_private_directory,
    validate_macro_rows,
    validate_market_rows,
    write_once,
)


def test_market_validation_is_sorted_and_fail_closed() -> None:
    rows = [
        {"symbol": symbol, "ts": "2007-08-31", "close_tr": Decimal("100.5"), "source": "YFINANCE", "source_row_count": 2}
        for symbol in reversed(MARKET_SYMBOLS)
    ]
    result = validate_market_rows(rows)
    assert [row["symbol"] for row in result] == list(MARKET_SYMBOLS)
    assert b"100.5" in canonical_csv_bytes(result, ("symbol", "ts", "close_tr", "source", "source_row_count"))
    assert all(row["source_row_count"] == 2 for row in result)
    with pytest.raises(ValueError, match="duplicate"):
        validate_market_rows(rows + [rows[0]])


def _macro_row(series: str, registry: str = "r" * 64) -> dict[str, object]:
    return {
        "research_profile_id": "account_independent_v1",
        "source_registry_hash": registry,
        "source_id": "ecb_data_portal",
        "series_id": series,
        "observation_date": "2007-08-31",
        "available_at": "2007-09-01T00:00:00+00:00",
        "retrieved_at": "2026-08-04T00:00:00+00:00",
        "release_id": "release",
        "revision_id": "revision",
        "value": Decimal("4.25"),
        "source_payload_hash": "p" * 64,
    }


def test_macro_validation_requires_all_series_and_one_registry_each() -> None:
    rows = [_macro_row(series) for series in ECB_SERIES]
    assert len(validate_macro_rows(rows)) == 3
    with pytest.raises(ValueError, match="every required"):
        validate_macro_rows(rows[:-1])
    with pytest.raises(ValueError, match="one source registry"):
        validate_macro_rows(rows + [{**rows[0], "revision_id": "revision-2", "source_registry_hash": "x" * 64}])


def test_atomic_outputs_are_one_shot_and_private_bundle_is_complete(tmp_path: Path) -> None:
    target = tmp_path / "receipt.json"
    write_once(target, b"complete")
    assert target.read_bytes() == b"complete"
    with pytest.raises(FileExistsError):
        write_once(target, b"different")
    bundle = tmp_path / "private" / "evidence-v1"
    publish_private_directory(bundle, {"a.csv": b"a", "receipt.json": b"r"})
    assert sorted(path.name for path in bundle.iterdir()) == ["a.csv", "receipt.json"]
    with pytest.raises(FileExistsError):
        publish_private_directory(bundle, {"a.csv": b"different"})


def test_database_url_is_upgraded_to_authenticated_tls(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("NEON_CONN_STR='postgresql://u:contact@example.com/db?sslmode=require'\n")
    import scripts.extract_pre_inception_proxy_evidence as runner

    expected = runner.EXPECTED_DATABASE_HOST_SHA256
    runner.EXPECTED_DATABASE_HOST_SHA256 = __import__("hashlib").sha256(b"ep-hidden.neon.tech").hexdigest()
    try:
        parsed = urlsplit(read_database_url(env))
        assert parse_qs(parsed.query)["sslmode"] == ["verify-full"]
        assert parse_qs(parsed.query)["sslrootcert"] == ["system"]
    finally:
        runner.EXPECTED_DATABASE_HOST_SHA256 = expected


def test_database_url_rejects_unbound_host(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("NEON_CONN_STR=postgresql://u:contact@example.com/db?sslmode=verify-full\n")
    with pytest.raises(ValueError, match="boundary"):
        read_database_url(env)
