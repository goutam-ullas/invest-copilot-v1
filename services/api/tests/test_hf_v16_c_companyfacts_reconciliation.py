from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


pytestmark = pytest.mark.unit
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/run_hf_v16_c_companyfacts_reconciliation.py"
SPEC = importlib.util.spec_from_file_location("run_hf_v16_c_companyfacts_reconciliation", SCRIPT)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_exact_concept_precedes_matching_alias():
    rows = [
        {"concept": "CustomEarningsPerShareDilutive", "unit": "USD/shares", "val": 2.5},
        {"concept": "EarningsPerShareDiluted", "unit": "USD/shares", "val": 2.5},
    ]
    status, selected = runner._classify(2.5, rows)
    assert status == "EXACT_CONCEPT_VALUE_MATCH"
    assert selected["concept"] == "EarningsPerShareDiluted"


def test_alias_requires_diluted_eps_name_unit_and_value():
    rows = [
        {"concept": "EarningsPerShareBasic", "unit": "USD/shares", "val": 2.5},
        {"concept": "CustomEarningsPerShareDilutive", "unit": "USD", "val": 2.5},
        {"concept": "CustomEarningsPerShareDilutive", "unit": "USD/shares", "val": 2.5},
    ]
    status, selected = runner._classify(2.5, rows)
    assert status == "ALIAS_CONCEPT_VALUE_MATCH"
    assert selected is rows[2]


def test_missing_and_mismatch_classifications_are_distinct():
    assert runner._classify(1.0, []) == ("ACCESSION_PERIOD_NOT_PRESENT", None)
    rows = [{"concept": "Revenue", "unit": "USD", "val": 1.0}]
    assert runner._classify(1.0, rows) == (
        "ACCESSION_PERIOD_PRESENT_NO_DILUTED_EPS", None
    )
    eps = [{"concept": "EarningsPerShareDiluted", "unit": "USD/shares", "val": 9.0}]
    status, selected = runner._classify(1.0, eps)
    assert status == "ACCESSION_PERIOD_PRESENT_EPS_VALUE_MISMATCH"
    assert selected is eps[0]


def test_payload_cik_and_entity_are_required():
    runner._validate_payload_cik({"cik": 34088, "entityName": "Exxon Mobil"}, "0000034088")
    with pytest.raises(ValueError, match="issuer identity"):
        runner._validate_payload_cik({"cik": 2115436, "entityName": "Exxon Mobil"}, "0000034088")
    with pytest.raises(ValueError, match="issuer identity"):
        runner._validate_payload_cik({"cik": 34088, "entityName": ""}, "0000034088")


def test_panel_manifest_binds_names_sizes_and_bytes(tmp_path):
    (tmp_path / "b.parquet").write_bytes(b"two")
    (tmp_path / "a.parquet").write_bytes(b"one")
    rows, digest = runner._panel_manifest(tmp_path)
    assert [row["path"] for row in rows] == ["a.parquet", "b.parquet"]
    assert digest == runner.hashlib.sha256(
        runner.json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    (tmp_path / "a.parquet").write_bytes(b"changed")
    assert runner._panel_manifest(tmp_path)[1] != digest


def test_xom_merges_historical_and_successor_ciks_once():
    assert runner._ciks_for_symbol("XOM", "0002115436") == (
        "0000034088", "0002115436"
    )
    assert runner._ciks_for_symbol("AAPL", "0000320193") == ("0000320193",)


def test_only_historical_xom_cache_miss_may_fetch():
    runner._assert_corrective_fetch_authorized("XOM", "0000034088")
    with pytest.raises(RuntimeError, match="forbids"):
        runner._assert_corrective_fetch_authorized("AAPL", "0000320193")
    with pytest.raises(RuntimeError, match="forbids"):
        runner._assert_corrective_fetch_authorized("XOM", "0002115436")
