from __future__ import annotations

import json

from scripts.replay_alfred_v3_successor_v4 import replay_rows


def _row(name, payload):
    raw = json.dumps(payload, sort_keys=True).encode()
    import hashlib

    return {
        "logical_payload_name": name,
        "payload_sha256": hashlib.sha256(raw).hexdigest(),
        "response_bytes": raw,
    }


def test_value_blind_replay_counts_structure_without_values():
    rows = []
    for pass_number in (1, 2):
        rows.extend(
            [
                _row(f"pass-{pass_number}.BAA10Y.series.json", {"seriess": [{}]}),
                _row(f"pass-{pass_number}.BAA10Y.release.json", {"releases": [{}]}),
                _row(
                    f"pass-{pass_number}.BAA10Y.vintage-dates.offset-00000000.json",
                    {"count": 1, "vintage_dates": ["2025-01-01"]},
                ),
                _row(
                    f"pass-{pass_number}.BAA10Y.output-1.chunk-0000.offset-00000000.json",
                    {"count": 1, "observations": [{"date": "2024-01-01", "value": "SECRET"}]},
                ),
                _row(
                    f"pass-{pass_number}.BAA10Y.output-3.chunk-0000.offset-00000000.json",
                    {"count": 4, "observations": []},
                ),
            ]
        )
    result = replay_rows(rows)
    baa = result["series"][0]
    assert result["economic_values_inspected_or_emitted"] is False
    assert result["all_normalized_requests_have_exact_two_pass_match"] is True
    assert baa["zero_sparse_rows_with_positive_count"] == 2
    assert baa["all_required_predecessor_classes_reusable"] is True
    assert "SECRET" not in json.dumps(result)
