from __future__ import annotations

import json
import hashlib
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app.fund_policy import pmo1_alfred_snapshot_v1 as snapshot
from app.fund_policy.alfred_successor_reconstruction_v4 import SuccessorReconstructionError


def test_expected_counts_are_bound_to_accepted_provenance():
    assert snapshot.EXPECTED_VINTAGE_COUNTS == {
        "BAMLH0A0HYM2": 787, "CPIAUCSL": 667, "DGS10": 5083,
        "INDPRO": 1221, "T10YIE": 3099,
    }
    assert snapshot.PROVENANCE_BUNDLE_SHA256 == "7b4042a0cd2949a78ad4a41a3aaadb72d3d8aa1a8151369ca49131a62a23c2aa"


def test_provenance_bundle_hash_is_not_self_attested(tmp_path: Path):
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps({"series_evidence": []}))
    with pytest.raises(SuccessorReconstructionError, match="bundle hash"):
        snapshot._accepted_vintage_counts(path)


def test_descriptor_bound_reader_rejects_symlink(tmp_path: Path):
    target = tmp_path / "target"
    target.write_text("x")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(SuccessorReconstructionError, match="opened safely"):
        snapshot._read_bound(link, 100, materialize=True)


def test_canonical_snapshot_bytes_are_stable():
    assert snapshot.canonical_bytes({"b": 2, "a": 1}) == b'{"a":1,"b":2}\n'


def _write_pair(root: Path, pass_name: str, series: str, vintages: tuple[str, ...]):
    start, end = "2000-01-01", vintages[-1]
    unit = snapshot.acquisition._unit_id(pass_name, series, 1, vintages, start, end)
    params = {
        "file_type": "json", "limit": 100000, "observation_end": end,
        "observation_start": start, "offset": 0, "output_type": 1,
        "series_id": series, "sort_order": "asc", "units": "lin",
        "vintage_dates": ",".join(vintages),
    }
    url = f"https://api.stlouisfed.org/fred/series/observations?{urlencode(sorted(params.items()))}"
    body = b'{"opaque":"economic-values-not-parsed"}\n'
    digest = hashlib.sha256(body).hexdigest()
    directory = root / pass_name
    directory.mkdir(mode=0o700, exist_ok=True)
    response = directory / f"{unit}.json.response"
    response.write_bytes(body)
    sidecar = response.with_suffix(".json")
    sidecar.write_bytes(snapshot.canonical_bytes({
        "canonical_url": url, "logical_name": f"{unit}.json",
        "response_sha256": digest, "retrieved_at": "2026-08-08T00:00:00+00:00",
        "content_type": "application/json",
        "response_metadata": {"status_code": 200, "content_sha256": digest},
    }))


def test_build_snapshot_seals_exact_synthetic_duplicate(monkeypatch, tmp_path: Path):
    series = "TEST1"
    monkeypatch.setattr(snapshot, "SERIES", (series,))
    monkeypatch.setattr(snapshot, "EXPECTED_VINTAGE_COUNTS", {series: 2})
    monkeypatch.setattr(snapshot, "EXPECTED_SUCCESS_COUNTS", {series: 1})
    monkeypatch.setattr(snapshot, "_accepted_vintage_counts", lambda _path: {series: 2})
    vintages = ("2020-01-01", "2020-01-02")
    for pass_name in snapshot.PASSES:
        _write_pair(tmp_path, pass_name, series, vintages)
    result = snapshot.build_snapshot(tmp_path, tmp_path / "unused")
    assert len(result["files"]) == 4
    assert result["accepted_vintage_counts"] == {series: 2}
    assert all(item["all_artifacts_sealed"] for item in result["series_evidence"])


def test_build_snapshot_rejects_orphan_sidecar(monkeypatch, tmp_path: Path):
    series = "TEST1"
    monkeypatch.setattr(snapshot, "SERIES", (series,))
    monkeypatch.setattr(snapshot, "EXPECTED_VINTAGE_COUNTS", {series: 1})
    monkeypatch.setattr(snapshot, "EXPECTED_SUCCESS_COUNTS", {series: 1})
    monkeypatch.setattr(snapshot, "_accepted_vintage_counts", lambda _path: {series: 1})
    for pass_name in snapshot.PASSES:
        _write_pair(tmp_path, pass_name, series, ("2020-01-01",))
    (tmp_path / snapshot.PASSES[0] / f"{snapshot.PASSES[0]}.{series}.output-1.orphan.json").write_text("{}")
    with pytest.raises(SuccessorReconstructionError, match="universe differs"):
        snapshot.build_snapshot(tmp_path, tmp_path / "unused")


def test_build_snapshot_rejects_dates_after_acquisition_cutoff(monkeypatch, tmp_path: Path):
    series = "TEST1"
    monkeypatch.setattr(snapshot, "SERIES", (series,))
    monkeypatch.setattr(snapshot, "EXPECTED_VINTAGE_COUNTS", {series: 1})
    monkeypatch.setattr(snapshot, "EXPECTED_SUCCESS_COUNTS", {series: 1})
    monkeypatch.setattr(snapshot, "_accepted_vintage_counts", lambda _path: {series: 1})
    for pass_name in snapshot.PASSES:
        _write_pair(tmp_path, pass_name, series, ("2026-08-09",))
    with pytest.raises(SuccessorReconstructionError, match="vintage grammar"):
        snapshot.build_snapshot(tmp_path, tmp_path / "unused")
