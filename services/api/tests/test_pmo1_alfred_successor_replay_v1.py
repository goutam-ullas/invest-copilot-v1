from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app.fund_policy import pmo1_alfred_successor_replay_v1 as replay
from app.fund_policy.alfred_successor_reconstruction_v4 import (
    PrivateStagingStore,
    SuccessorReconstructionError,
)


def _write_unit(
    root: Path, pass_name: str, series: str, vintages: tuple[str, ...],
    start: str, end: str, observations: list[dict[str, str]], *, suffix: str = "",
) -> None:
    identity = json.dumps({
        "pass": pass_name, "series": series, "output_type": 1,
        "vintages": list(vintages), "observation_start": start, "observation_end": end,
    }, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    unit = f"{pass_name}.{series}.output-1.{hashlib.sha256(identity).hexdigest()[:24]}"
    params = {
        "series_id": series, "observation_start": start, "observation_end": end,
        "units": "lin", "sort_order": "asc", "output_type": 1,
        "vintage_dates": ",".join(vintages), "limit": 100000, "offset": 0,
        "file_type": "json",
    }
    url = f"https://api.stlouisfed.org/fred/series/observations?{urlencode(sorted(params.items()))}"
    body = replay.canonical_bytes({
        "realtime_start": vintages[0], "realtime_end": vintages[-1],
        "observation_start": start, "observation_end": end,
        "units": "lin", "output_type": 1, "file_type": "json", "order_by": "observation_date",
        "sort_order": "asc", "count": len(observations), "offset": 0,
        "limit": 100000, "observations": observations,
    })
    if suffix:
        name = f"{unit}.json.attempt-1.http-502.deadbeef0000.error"
        metadata = {"status_code": 502, "content_sha256": hashlib.sha256(body).hexdigest()}
    else:
        name = f"{unit}.json"
        metadata = {"status_code": 200, "content_sha256": hashlib.sha256(body).hexdigest()}
    PrivateStagingStore(root / pass_name).write_once(name, body, {
        "logical_name": name, "canonical_url": url, "retrieved_at": "2026-08-08T00:00:00+00:00",
        "content_type": "application/json", "response_metadata": metadata,
    })


def _observation(day: str, start: str, end: str, value: str) -> dict[str, str]:
    return {"date": day, "realtime_start": start, "realtime_end": end, "value": value}


def test_duplicate_pair_replays_exact_non_dgs_universe(tmp_path: Path):
    start = date(2024, 1, 1)
    vintages = tuple((start + timedelta(days=index)).isoformat() for index in range(501))
    chunks = (vintages[:500], vintages[499:])
    for pass_name in replay.PASS_NAMES:
        for chunk in chunks:
            _write_unit(
                tmp_path, pass_name, "CPIAUCSL", chunk, "1947-01-01", chunk[-1],
                [_observation("2024-06-01", chunk[0], chunk[-1], "321.5")],
            )
    result = replay.replay_duplicate_pair(tmp_path, "CPIAUCSL")
    assert result["duplicate_interval_history_match"] is True
    assert result["vintage_date_count"] == 501
    assert result["interval_row_count"] == 2
    assert "rows" in result


def test_inventory_rejects_tampered_response(tmp_path: Path):
    for pass_name in replay.PASS_NAMES:
        _write_unit(
            tmp_path, pass_name, "INDPRO", ("2026-01-01",), "1919-01-01", "2026-08-08",
            [_observation("2026-06-01", "2026-01-01", "2026-08-08", "100")],
        )
    response = next((tmp_path / replay.PASS_NAMES[0]).glob("*.response"))
    response.write_bytes(response.read_bytes() + b" ")
    with pytest.raises(SuccessorReconstructionError, match="binding differs"):
        replay.inspect_staging_universe(tmp_path, replay.PASS_NAMES[0], "INDPRO")


def test_offline_client_refuses_missing_unit(tmp_path: Path):
    directory = tmp_path / replay.PASS_NAMES[0]
    directory.mkdir(mode=0o700)
    client = replay.OfflineStagingClient(PrivateStagingStore(directory))
    with pytest.raises(SuccessorReconstructionError, match="missing staged unit"):
        client.request_json("series/observations", {
            "series_id": "INDPRO", "observation_start": "2026-01-01",
            "observation_end": "2026-01-01", "units": "lin", "sort_order": "asc",
            "output_type": 1, "vintage_dates": "2026-01-01", "limit": 100000, "offset": 0,
        }, "missing.json")


def test_error_inventory_rejects_nonretryable_status(tmp_path: Path):
    pass_name = replay.PASS_NAMES[0]
    _write_unit(
        tmp_path, pass_name, "DGS10", ("2026-01-01",), "1962-01-02", "2026-08-08",
        [_observation("2026-01-01", "2026-01-01", "2026-08-08", "4")],
    )
    _write_unit(
        tmp_path, pass_name, "DGS10", ("2025-01-01",), "1962-01-02", "2026-08-08",
        [], suffix="error",
    )
    sidecar = next((tmp_path / pass_name).glob("*.error.json"))
    payload = json.loads(sidecar.read_bytes())
    payload["response_metadata"]["status_code"] = 404
    sidecar.write_bytes(replay.canonical_bytes(payload))
    with pytest.raises(SuccessorReconstructionError, match="retryable error binding"):
        replay.inspect_staging_universe(tmp_path, pass_name, "DGS10")
