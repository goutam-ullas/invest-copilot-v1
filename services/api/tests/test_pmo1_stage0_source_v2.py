import json
import os
from pathlib import Path

import pytest

from app.fund_policy import pmo1_feature_stage0_v1 as features
from app.fund_policy import pmo1_stage0_source_v2 as source


def _line(**overrides):
    item = {
        "observation_date": "2020-01-01", "realtime_start": "2020-01-02",
        "realtime_end": "2020-02-01", "value": "100",
    }
    item.update(overrides)
    return json.dumps(item, sort_keys=True, separators=(",", ":")).encode() + b"\n"


def test_parse_stream_produces_normalizable_rows_and_skips_missing():
    raw = _line() + _line(
        observation_date="2020-02-01", realtime_start="2020-02-02",
        realtime_end="2020-03-01", value=".",
    )
    rows = source._parse_stream(raw, "INDPRO")
    assert len(rows) == 1
    normalized = features.normalize_rows(rows)
    assert normalized[0].value == 100


def test_parse_stream_rejects_schema_order_and_inverted_ranges():
    with pytest.raises(features.PMO1FeatureError, match="schema"):
        source._parse_stream(b'{"value":"1"}\n', "INDPRO")
    with pytest.raises(features.PMO1FeatureError, match="range"):
        source._parse_stream(_line(realtime_start="2020-03-01", realtime_end="2020-02-01"), "INDPRO")
    raw = _line(observation_date="2020-02-01") + _line(observation_date="2020-01-01")
    with pytest.raises(features.PMO1FeatureError, match="order"):
        source._parse_stream(raw, "INDPRO")


def test_production_bindings_are_exact():
    assert source.PRIVATE_MANIFEST_SHA256 == "2eff85634109118fd009246fb1ee6c498279c4cb6e9916826af8b8c355c91447"
    assert source.TERMINAL_REVIEW_SHA256 == "898c48fb5369a570c229cdb927f810279386a9afed3546ca7aa32ea87c1f3fb5"


def test_bound_reader_rejects_symlink_mode_hash_size_and_path_replacement(tmp_path, monkeypatch):
    path = tmp_path / "evidence.json"
    path.write_bytes(b"evidence\n")
    path.chmod(0o600)
    digest = source.hashlib.sha256(b"evidence\n").hexdigest()
    assert source._read_bound_regular_file(
        path, expected_mode=0o600, max_bytes=9,
        expected_size=9, expected_sha256=digest,
    ) == b"evidence\n"
    path.chmod(0o644)
    with pytest.raises(features.PMO1FeatureError, match="identity"):
        source._read_bound_regular_file(path, expected_mode=0o600, max_bytes=9)
    path.chmod(0o600)
    with pytest.raises(features.PMO1FeatureError, match="evidence"):
        source._read_bound_regular_file(path, expected_mode=0o600, max_bytes=9, expected_sha256="0" * 64)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(features.PMO1FeatureError, match="open"):
        source._read_bound_regular_file(link, expected_mode=0o600, max_bytes=9)

    real_stat = source.os.stat
    monkeypatch.setattr(source.os, "stat", lambda *args, **kwargs: os.stat_result((0,) * 10))
    with pytest.raises(features.PMO1FeatureError, match="evidence"):
        source._read_bound_regular_file(path, expected_mode=0o600, max_bytes=9)
    monkeypatch.setattr(source.os, "stat", real_stat)


def test_load_production_rows_authenticates_all_supplied_artifacts(tmp_path, monkeypatch):
    private_root = tmp_path / "private"
    private_root.mkdir(mode=0o700)
    summaries = []
    review_series = {}
    for series_id in source.SERIES:
        raw = _line()
        path = private_root / f"{series_id}.jsonl"
        path.write_bytes(raw)
        path.chmod(0o600)
        digest = source.hashlib.sha256(raw).hexdigest()
        summaries.append({
            "series_id": series_id, "materialization_bytes": len(raw),
            "materialization_sha256": digest, "duplicate_pass_match": True,
            "interval_row_count": 1,
        })
        review_series[series_id] = {"bytes": len(raw), "rows": 1, "sha256": digest}
    manifest_raw = features.canonical_bytes({"series": summaries})
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(manifest_raw)
    manifest_path.chmod(0o600)
    review_raw = features.canonical_bytes({
        "private_manifest_sha256": source.hashlib.sha256(manifest_raw).hexdigest(),
        "series": review_series,
        "verdict": "pass_as_immutable_input_to_separately_reviewed_freshness_gated_stage0_consumer",
    })
    review_path = tmp_path / "review.json"
    review_path.write_bytes(review_raw)
    review_path.chmod(0o644)
    monkeypatch.setattr(source, "PRIVATE_MANIFEST_SHA256", source.hashlib.sha256(manifest_raw).hexdigest())
    monkeypatch.setattr(source, "TERMINAL_REVIEW_SHA256", source.hashlib.sha256(review_raw).hexdigest())
    rows = source.load_production_rows(private_root, manifest_path, review_path)
    assert [row.series_id for row in rows] == list(source.SERIES)

    (private_root / "INDPRO.jsonl").write_bytes(_line(value="101"))
    with pytest.raises(features.PMO1FeatureError, match="identity|evidence"):
        source.load_production_rows(private_root, manifest_path, review_path)
