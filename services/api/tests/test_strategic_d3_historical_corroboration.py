from __future__ import annotations

import csv
import hashlib
import json
from datetime import date, timedelta

import pytest

from app.fund_policy import strategic_d3_historical_corroboration as corroboration
from app.fund_policy.strategic_d3_historical_corroboration import (
    build_historical_corroboration,
)


def _write_fixture(tmp_path, instrument_id="example"):
    start = date(2025, 1, 1)
    series = {}
    for name in ("ADJUSTED_LAST", "ASK", "BID"):
        path = tmp_path / f"{instrument_id}-{name.lower()}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=("date", "open", "high", "low", "close", "volume")
            )
            writer.writeheader()
            for index in range(252):
                value = 100 + index * 0.1
                writer.writerow({
                    "date": (start + timedelta(days=index)).strftime("%Y%m%d"),
                    "open": value, "high": value, "low": value,
                    "close": value, "volume": 1_000 + index,
                })
        series[name] = {
            "path": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "row_count": 252,
            "first_date": start.strftime("%Y%m%d"),
            "last_date": (start + timedelta(days=251)).strftime("%Y%m%d"),
        }
    manifest = {
        "instrument": {
            "instrument_id": instrument_id, "symbol": "EX", "currency": "EUR",
        },
        "series": series,
        "controls": {"orders_created": False, "trades_authorized": False},
    }
    (tmp_path / f"{instrument_id}-lineage.json").write_text(json.dumps(manifest))


def _bind_acquisition_summary(tmp_path, monkeypatch, instrument_id="example"):
    manifest_path = tmp_path / f"{instrument_id}-lineage.json"
    summary = {"instruments": [{
        "instrument_id": instrument_id,
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    }]}
    path = tmp_path / "acquisition.json"
    path.write_text(json.dumps(summary))
    monkeypatch.setattr(corroboration, "ACQUISITION_SUMMARY_REFERENCE", path.name)
    monkeypatch.setattr(
        corroboration, "ACQUISITION_SUMMARY_SHA256",
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )


def test_builds_descriptive_non_gating_aggregate(tmp_path, monkeypatch):
    _write_fixture(tmp_path)
    _bind_acquisition_summary(tmp_path, monkeypatch)
    result = build_historical_corroboration(
        tmp_path, tmp_path, ["example"], as_of_date="2026-08-14",
    )
    item = result["instruments"][0]
    assert item["adjusted_last_coverage"]["row_count"] == 252
    assert item["recent_252_session_context"]["positive_volume_sessions"] == 252
    context = item["recent_252_session_context"]
    assert context["adjusted_close_volume_proxy_eur_p10"] > 0
    assert context["annualized_log_return_volatility_pct"] == pytest.approx(0.092, abs=0.001)
    assert all(value is False for key, value in result["controls"].items() if key != "descriptive_only")
    assert result["controls"]["descriptive_only"] is True


def test_rejects_tampering_and_currency(tmp_path, monkeypatch):
    _write_fixture(tmp_path)
    _bind_acquisition_summary(tmp_path, monkeypatch)
    path = tmp_path / "example-adjusted_last.csv"
    path.write_text(path.read_text() + "\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["example"], as_of_date="2026-08-14",
        )

    tmp_path = tmp_path / "currency"
    tmp_path.mkdir()
    _write_fixture(tmp_path)
    manifest_path = tmp_path / "example-lineage.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["instrument"]["currency"] = "USD"
    manifest_path.write_text(json.dumps(manifest))
    _bind_acquisition_summary(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="not eligible"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["example"], as_of_date="2026-08-14",
        )


def test_rejects_path_escape_and_duplicate_ids(tmp_path, monkeypatch):
    _write_fixture(tmp_path)
    manifest_path = tmp_path / "example-lineage.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["series"]["BID"]["path"] = "../outside.csv"
    manifest_path.write_text(json.dumps(manifest))
    _bind_acquisition_summary(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="basename"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["example"], as_of_date="2026-08-14",
        )
    with pytest.raises(ValueError, match="unique"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["example", "example"], as_of_date="2026-08-14",
        )
    with pytest.raises(ValueError, match="unique"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["../example"], as_of_date="2026-08-14",
        )


def test_reconciles_bid_and_ask_coverage_to_manifest(tmp_path, monkeypatch):
    _write_fixture(tmp_path)
    manifest_path = tmp_path / "example-lineage.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["series"]["ASK"]["row_count"] = 251
    manifest_path.write_text(json.dumps(manifest))
    _bind_acquisition_summary(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="ASK history does not match"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["example"], as_of_date="2026-08-14",
        )


def test_rejects_coordinated_manifest_and_csv_mutation(tmp_path, monkeypatch):
    _write_fixture(tmp_path)
    _bind_acquisition_summary(tmp_path, monkeypatch)
    csv_path = tmp_path / "example-adjusted_last.csv"
    csv_path.write_text(csv_path.read_text().replace("100.0,100.0", "101.0,101.0", 1))
    manifest_path = tmp_path / "example-lineage.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["series"]["ADJUSTED_LAST"]["sha256"] = hashlib.sha256(
        csv_path.read_bytes()
    ).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="manifest hash mismatch"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["example"], as_of_date="2026-08-14",
        )


def test_rejects_terminal_date_after_as_of(tmp_path, monkeypatch):
    _write_fixture(tmp_path)
    _bind_acquisition_summary(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="extends beyond"):
        build_historical_corroboration(
            tmp_path, tmp_path, ["example"], as_of_date="2025-01-01",
        )
