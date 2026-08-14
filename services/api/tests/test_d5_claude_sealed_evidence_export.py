from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import pytest

from app.fund_policy import d5_sealed_evidence_export as d5
from scripts import export_d5_claude_sealed_evidence as runner


pytestmark = pytest.mark.unit


def _position(index: int, model: str, book: str) -> dict:
    return {
        "id": index,
        "anchor_date": "2026-08-01",
        "model_version": model,
        "book_type": book,
        "symbol": f"S{index}",
        "region": "us",
        "weight": 0.25,
        "sector": None,
        "realized_365d": None,
        "scored_at": None,
        "created_at": datetime(2026, 8, 1, tzinfo=timezone.utc),
    }


def _bundle():
    positions = [
        _position(index, model, book)
        for index, (model, book) in enumerate(d5.BOOK_PAIRS, start=1)
    ]
    positions = d5.validate_positions(positions)
    seals = []
    marks = []
    for index, (model, book) in enumerate(d5.BOOK_PAIRS, start=1):
        group = [row for row in positions if (row["model_version"], row["book_type"]) == (model, book)]
        seals.append({
            "ledger": "paper_book",
            "anchor_date": "2026-08-01",
            "model_version": model,
            "scope": book,
            "committed_digest": d5.book_digest(group),
            "n_rows": 1,
            "committed_at": datetime(2026, 8, 1, tzinfo=timezone.utc),
            "universe_id": None,
            "universe_sha": None,
            "readout_rule": None,
        })
        marks.append({
            "id": index,
            "model_version": model,
            "book_type": book,
            "anchor_date": "2026-08-01",
            "mark_date": "2026-08-14",
            "region": "us",
            "book_return": 0.01,
            "benchmark_return": None,
            "active_return": None,
            "n_positions": 1,
            "n_priced": 1,
            "priced_weight": 1.0,
            "created_at": datetime(2026, 8, 14, tzinfo=timezone.utc),
        })
    qv = [{
        "model_version": model,
        "region": "us",
        "ym": "2026-07",
        "net_return": 0.001,
        "created_at": datetime(2026, 8, 1, tzinfo=timezone.utc),
    } for model in d5.QV_SERIES_MODELS]
    return positions, d5.validate_seals(seals), d5.validate_marks(marks), d5.validate_qv_series(qv)


def test_fixed_bundle_validates_and_binds_every_seal() -> None:
    positions, seals, marks, qv = _bundle()
    d5.validate_relationships(positions, seals, marks)
    assert len(qv) == len(d5.QV_SERIES_MODELS)
    assert d5.canonical_jsonl_bytes(positions).endswith(b"\n")


def test_scope_escape_and_seal_drift_fail_closed() -> None:
    with pytest.raises(ValueError, match="allowlist"):
        d5.validate_positions([_position(1, "merger:v1", "merger_arb")])
    positions, seals, marks, _ = _bundle()
    seals[0]["committed_digest"] = "0" * 64
    with pytest.raises(ValueError, match="digest differs"):
        d5.validate_relationships(positions, seals, marks)


def test_public_receipt_contains_only_metadata_and_hashes() -> None:
    private = {
        "database_transaction_rolled_back": True,
        "database_writes": False,
        "historical_rerun": False,
        "outcome_calculation": False,
        "transaction": {
            "isolation": "repeatable read",
            "read_only": "on",
            "timezone": "UTC",
            "snapshot_identity_sha256": "a" * 64,
            "database_identity_sha256": "b" * 64,
        },
        "extracts": {
            "sealed_positions": {
                "sha256": "c" * 64,
                "row_count": 4,
                "group_counts": {"macro_revision:v1|macro_revision": 1},
                "fields": list(d5.POSITION_FIELDS),
            }
        },
    }
    receipt = d5.public_receipt(private, b"private")
    encoded = json.dumps(receipt, sort_keys=True)
    assert receipt["contains_economic_values"] is False
    assert receipt["private_values_published"] is False
    assert "symbol" not in encoded and "weight" not in encoded and "net_return" not in encoded
    assert receipt["database_writes"] is False


def test_queries_are_fixed_read_only_selects() -> None:
    mutation_tokens = (" insert ", " update ", " delete ", " alter ", " create ", " drop ")
    for query in runner.QUERIES.values():
        normalized = " " + " ".join(query.casefold().split()) + " "
        assert normalized.lstrip().startswith("select ")
        assert not any(token in normalized for token in mutation_tokens)
    assert "merger_arb" not in "\n".join(runner.QUERIES.values())
    assert hashlib.sha256(runner.POSITION_QUERY.encode()).hexdigest() == (
        "7a57f1050cc5c215c035be0b776df65ec890fb9f452abb707f50ed7c57f22c20"
    )


def _private_receipt(rows: dict[str, list[dict]]) -> tuple[dict, dict[str, bytes]]:
    payloads = {name: d5.canonical_jsonl_bytes(value) for name, value in rows.items()}
    extracts = {
        name: runner._extract_metadata(name, rows[name], payloads[name])
        for name in sorted(rows)
    }
    query_hashes = {
        name: d5.sha256_bytes(query.encode("utf-8"))
        for name, query in sorted(runner.QUERIES.items())
    }
    private = {
        "schema_version": "1.0",
        "artifact": "d5_claude_sealed_evidence_v1_private_receipt",
        "as_of_date": "2026-08-14",
        "queries": query_hashes,
        "extracts": extracts,
        "transaction": {
            "isolation": "repeatable read",
            "read_only": "on",
            "timezone": "UTC",
            "snapshot_identity_sha256": "a" * 64,
            "database_identity_sha256": runner.EXPECTED_DATABASE_IDENTITY_SHA256,
        },
        "contains_private_economic_values": True,
        "database_transaction_rolled_back": True,
        "database_writes": False,
        "provider_calls": False,
        "historical_rerun": False,
        "outcome_calculation": False,
    }
    files = {runner.PRIVATE_FILES[name]: payload for name, payload in payloads.items()}
    files["private-receipt.json"] = d5.canonical_json_bytes(private) + b"\n"
    return private, files


def test_private_receipt_rejects_false_provenance_claims() -> None:
    positions, seals, marks, qv = _bundle()
    private, _ = _private_receipt({
        "sealed_positions": positions,
        "seal_commitments": seals,
        "daily_marks": marks,
        "qv_factor_series": qv,
    })
    private["historical_rerun"] = True
    with pytest.raises(ValueError, match="historical_rerun"):
        d5.validate_private_receipt(
            private,
            expected_database_identity_sha256=runner.EXPECTED_DATABASE_IDENTITY_SHA256,
            expected_query_hashes=private["queries"],
        )


def test_existing_private_bundle_rejects_fabricated_group_counts(
    tmp_path, monkeypatch
) -> None:
    positions, seals, marks, qv = _bundle()
    private, files = _private_receipt({
        "sealed_positions": positions,
        "seal_commitments": seals,
        "daily_marks": marks,
        "qv_factor_series": qv,
    })
    private["extracts"]["sealed_positions"]["group_counts"] = {"fabricated": 999999}
    files["private-receipt.json"] = d5.canonical_json_bytes(private) + b"\n"
    private_root = tmp_path / "private"
    private_root.mkdir(mode=0o700)
    for filename, payload in files.items():
        (private_root / filename).write_bytes(payload)
    monkeypatch.setattr(runner, "PRIVATE_ROOT", private_root)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "public.json")

    with pytest.raises(ValueError, match="metadata differs"):
        runner._finish_from_private()


def test_existing_private_bundle_replays_to_identical_public_receipt(
    tmp_path, monkeypatch
) -> None:
    positions, seals, marks, qv = _bundle()
    _, files = _private_receipt({
        "sealed_positions": positions,
        "seal_commitments": seals,
        "daily_marks": marks,
        "qv_factor_series": qv,
    })
    private_root = tmp_path / "private"
    private_root.mkdir(mode=0o700)
    for filename, payload in files.items():
        (private_root / filename).write_bytes(payload)
    public_path = tmp_path / "public.json"
    monkeypatch.setattr(runner, "PRIVATE_ROOT", private_root)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", public_path)

    first = runner._finish_from_private()
    first_bytes = public_path.read_bytes()
    second = runner._finish_from_private()

    assert first == second
    assert public_path.read_bytes() == first_bytes
    assert first["private_values_published"] is False
