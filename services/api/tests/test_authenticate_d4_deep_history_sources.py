from __future__ import annotations

import hashlib
import json
import zipfile
from copy import deepcopy
from pathlib import Path

import pandas as pd
import pytest

from scripts.authenticate_d4_deep_history_sources import (
    EXPECTED_REQUEST_URLS,
    normalize_french,
    normalize_jst,
    validate_acquisition_receipt,
)


def test_jst_normalization_is_sorted_and_preserves_missing_values(tmp_path: Path):
    source = tmp_path / "jst.dta"
    pd.DataFrame({
        "iso": ["USA", "GBR"], "year": [1927, 1926],
        "eq_tr": [0.1, 0.2], "bond_tr": [0.01, None],
        "bill_rate": [2.0, 1.0], "cpi": [100.0, 90.0],
    }).to_stata(source, write_index=False)
    normalized, metadata = normalize_jst(source)
    assert normalized.decode().splitlines()[1].startswith("GBR,1926")
    assert metadata["countries"] == 2
    assert metadata["coverage"]["bond_tr"]["rows"] == 1


def _french_zip(path: Path, row: str):
    payload = f"preamble\n\n,Mkt-RF,SMB,HML,RF\n{row}\n\nAnnual Factors:\n"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("factors.csv", payload.encode("latin-1"))


def test_french_normalization_requires_rf_and_constructs_total(tmp_path: Path):
    source = tmp_path / "french.zip"
    _french_zip(source, "192607,2.00,0.00,0.00,0.25")
    normalized, metadata = normalize_french(source)
    assert normalized.decode().splitlines()[1].startswith("1926-07,0.02,0.0025,0.0225")
    assert metadata["rows"] == 1


def test_french_normalization_rejects_missing_rf(tmp_path: Path):
    source = tmp_path / "french.zip"
    _french_zip(source, "192607,2.00,0.00,0.00,-99.99")
    with pytest.raises(ValueError, match="missing"):
        normalize_french(source)


def test_french_normalization_rejects_nonconsecutive_months(tmp_path: Path):
    source = tmp_path / "french.zip"
    payload = (
        "preamble\n\n,Mkt-RF,SMB,HML,RF\n"
        "192607,2.00,0.00,0.00,0.25\n"
        "192609,1.00,0.00,0.00,0.20\n\nAnnual Factors:\n"
    )
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("factors.csv", payload.encode("latin-1"))
    with pytest.raises(ValueError, match="consecutive"):
        normalize_french(source)


def _acquisition_fixture(tmp_path: Path):
    paths = {
        "jst": tmp_path / "JSTdatasetR6.dta",
        "ken_french": tmp_path / "F-F_Research_Data_Factors_CSV.zip",
    }
    paths["jst"].write_bytes(b"jst-source")
    paths["ken_french"].write_bytes(b"french-source")
    sources = {}
    for source_id, path in paths.items():
        sources[source_id] = {
            "requested_url": EXPECTED_REQUEST_URLS[source_id],
            "final_url": EXPECTED_REQUEST_URLS[source_id],
            "http_status": 200,
            "retrieved_at": "2026-08-14T18:00:00+00:00",
            "tls_verified": True,
            "etag": None,
            "last_modified": None,
            "response_date": None,
            "content_type": None,
            "content_length_header": str(path.stat().st_size),
            "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "official_provider_checksum_captured": None,
        }
    return paths, {
        "schema_version": "1.0",
        "artifact": "d4_deep_history_transport_acquisition_receipt",
        "provenance_level": "provider_URL_TLS_transport_checksum_not_captured",
        "sources": sources,
        "controls": {
            "portfolio_outcomes_computed": False,
            "allocation_authorized": False,
            "deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def test_acquisition_receipt_accepts_exact_transport_contract(tmp_path: Path):
    paths, receipt = _acquisition_fixture(tmp_path)
    assert set(validate_acquisition_receipt(json.dumps(receipt).encode(), paths)) == {
        "jst", "ken_french",
    }


@pytest.mark.parametrize("mutation", (
    lambda body: body["sources"].pop("jst"),
    lambda body: body["sources"]["jst"].__setitem__("requested_url", "https://example.com"),
    lambda body: body["sources"]["jst"].__setitem__("final_url", "http://example.com"),
    lambda body: body["sources"]["jst"].__setitem__("bytes", 1),
    lambda body: body["sources"]["jst"].__setitem__("sha256", "0" * 64),
    lambda body: body["controls"].__setitem__("trades_authorized", True),
))
def test_acquisition_receipt_rejects_transport_and_authority_mutations(tmp_path: Path, mutation):
    paths, receipt = _acquisition_fixture(tmp_path)
    mutated = deepcopy(receipt)
    mutation(mutated)
    with pytest.raises(ValueError):
        validate_acquisition_receipt(json.dumps(mutated).encode(), paths)
