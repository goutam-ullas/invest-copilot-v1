from __future__ import annotations

import copy
import hashlib
import json
import stat
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_current_history_snapshot as policy


SNAPSHOT = "2026-08-08"


def _series_payload(**updates) -> bytes:
    record = {
        "id": "DEXUSEU",
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "title": "U.S. Dollars to Euro Spot Exchange Rate",
        "observation_start": "1999-01-04",
        "observation_end": "2026-08-07",
        "frequency": "Daily",
        "frequency_short": "D",
        "units": "U.S. Dollars to One Euro",
        "units_short": "U.S. $ to  1 Euro",
        "seasonal_adjustment": "Not Seasonally Adjusted",
        "seasonal_adjustment_short": "NSA",
        "last_updated": "2026-08-07 15:22:01-05",
        "popularity": 78,
        "notes": "Reference metadata.",
    }
    record.update(updates)
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "seriess": [record],
    }, separators=(",", ":")).encode()


def _observations_payload(records=None, **updates) -> bytes:
    if records is None:
        records = [
            {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": "1.1812"},
            {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-05", "value": "."},
            {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-06", "value": "1.1744"},
        ]
    payload = {
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "observation_start": "1999-01-04",
        "observation_end": "2026-08-07",
        "units": "lin",
        "output_type": 1,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "count": len(records),
        "offset": 0,
        "limit": 100000,
        "observations": records,
    }
    payload.update(updates)
    return json.dumps(payload, separators=(",", ":")).encode()


def _config(tmp_path: Path, owner: str = "owner_one") -> policy.SnapshotConfig:
    return policy.SnapshotConfig(
        owner_profile_id=owner,
        private_truth_root=tmp_path / ".fund-account-truth" / owner,
        snapshot_date=SNAPSHOT,
        retrieval_batch_id="dexuseu-current-20260808-v1",
        retrieved_at="2026-08-08T10:30:00Z",
    )


def test_repository_contract_is_strict_reusable_and_zero_authority():
    contract = policy.load_and_validate_contract()
    assert contract["owner_configuration"]["reusable_across_owners"] is True
    assert contract["owner_configuration"]["pilot_owner_or_private_path_hard_coded"] is False
    assert contract["request_contract"]["provider_retrieval_implemented_by_this_package"] is False
    assert contract["source_scope"]["historical_PIT_authority"] is False
    assert contract["source_scope"]["macro_feature_authority"] is False
    assert contract["authority"] == policy.AUTHORITY
    assert not any(contract["authority"].values())


def test_any_contract_byte_change_fails_exact_preregistration_binding(tmp_path):
    changed = tmp_path / "changed.json"
    payload = policy.DEFAULT_CONTRACT_PATH.read_bytes().replace(
        b'"current_state": "closed"', b'"current_state": "open"'
    )
    changed.write_bytes(payload)
    with pytest.raises(ValueError, match="exact bytes differ"):
        policy.load_and_validate_contract(changed)


def test_request_metadata_is_deterministic_explicit_and_secret_free():
    first = policy.build_request_metadata(SNAPSHOT)
    second = policy.build_request_metadata(SNAPSHOT)
    assert first == second
    encoded = json.dumps(first).lower()
    assert "api_key" not in encoded
    assert "apikey" not in encoded
    assert "token" not in encoded
    assert "realtime_start=2026-08-08" in first["observations_public_url"]
    assert "observation_start=1999-01-04" in first["observations_public_url"]
    assert first["credential_present"] is False


@pytest.mark.parametrize(
    "updates",
    [
        {"id": "DEXUSUK"},
        {"frequency": "Monthly"},
        {"frequency_short": "M"},
        {"units": "Euro to U.S. Dollars"},
        {"units_short": "Euro to U.S. $"},
        {"observation_start": "2014-03-10"},
    ],
)
def test_series_identity_units_frequency_and_start_are_strict(updates):
    with pytest.raises(ValueError, match="identity, units, frequency, or start"):
        policy.validate_series_metadata(_series_payload(**updates), snapshot_date=SNAPSHOT)


def test_observation_validation_returns_dates_and_counts_only():
    result = policy.validate_observations(_observations_payload(), snapshot_date=SNAPSHOT)
    assert result == {
        "eligible_observation_dates": ("1999-01-04", "1999-01-06"),
        "eligible_observation_count": 2,
        "missing_observation_count": 1,
        "first_eligible_observation_date": "1999-01-04",
        "last_eligible_observation_date": "1999-01-06",
        "reported_observation_count": 3,
    }
    assert "1.1812" not in repr(result)


@pytest.mark.parametrize("bad_value", ["0", "-1", "NaN", "Infinity", " 1.2", 1.2, "abc"])
def test_nonpositive_nonfinite_or_nonstrict_values_fail(bad_value):
    records = [{
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "date": "1999-01-04",
        "value": bad_value,
    }]
    with pytest.raises(ValueError, match="value"):
        policy.validate_observations(_observations_payload(records), snapshot_date=SNAPSHOT)


def test_duplicate_and_out_of_order_dates_fail():
    duplicate = [
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": "1.2"},
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": "."},
    ]
    with pytest.raises(ValueError, match="duplicate"):
        policy.validate_observations(_observations_payload(duplicate), snapshot_date=SNAPSHOT)
    reversed_rows = [
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-06", "value": "1.2"},
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-05", "value": "1.2"},
    ]
    with pytest.raises(ValueError, match="ascending"):
        policy.validate_observations(_observations_payload(reversed_rows), snapshot_date=SNAPSHOT)


def test_duplicate_json_keys_unknown_fields_wrong_count_and_pagination_fail():
    duplicate_key = b'{"realtime_start":"2026-08-08","realtime_start":"2026-08-08"}'
    with pytest.raises(ValueError, match="duplicate JSON key"):
        policy.validate_observations(duplicate_key, snapshot_date=SNAPSHOT)
    with pytest.raises(ValueError, match="keys differ"):
        policy.validate_observations(_observations_payload(extra="field"), snapshot_date=SNAPSHOT)
    with pytest.raises(ValueError, match="count"):
        policy.validate_observations(_observations_payload(count=99), snapshot_date=SNAPSHOT)
    with pytest.raises(ValueError, match="paginated"):
        policy.validate_observations(_observations_payload(limit=1), snapshot_date=SNAPSHOT)


def test_snapshot_date_is_bound_in_both_responses():
    payload = json.loads(_observations_payload())
    payload["realtime_end"] = "2026-08-07"
    with pytest.raises(ValueError, match="snapshot date"):
        policy.validate_observations(json.dumps(payload).encode(), snapshot_date=SNAPSHOT)


def test_owner_config_rejects_public_or_cross_owner_storage(tmp_path):
    bad = policy.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_root=tmp_path / "public" / "owner_one",
        snapshot_date=SNAPSHOT,
        retrieval_batch_id="batch",
        retrieved_at="2026-08-08T00:00:00Z",
    )
    with pytest.raises(ValueError, match=".fund-account-truth"):
        bad.validate()
    mismatch = copy.copy(_config(tmp_path))
    object.__setattr__(mismatch, "private_truth_root", tmp_path / ".fund-account-truth" / "other")
    with pytest.raises(ValueError, match="configured owner"):
        mismatch.validate()


def test_sealing_uses_exact_raw_bytes_secure_storage_and_date_only_attestation(tmp_path):
    metadata = _series_payload()
    observations = _observations_payload()
    config = _config(tmp_path)
    result = policy.seal_supplied_responses(
        config,
        metadata_response_bytes=metadata,
        observations_response_bytes=observations,
    )
    root = config.private_truth_root.resolve()
    archive = root / result["raw_archive"]["private_relative_path"]
    dates = root / result["date_payload"]["private_relative_path"]
    assert archive.exists() and dates.exists()
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert stat.S_IMODE(dates.stat().st_mode) == 0o600
    assert stat.S_IMODE(archive.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE(root.parent.stat().st_mode) == 0o700
    assert result["raw_archive"]["payload_sha256s"] == {
        "DEXUSEU-series-metadata": hashlib.sha256(metadata).hexdigest(),
        "DEXUSEU-current-observations": hashlib.sha256(observations).hexdigest(),
    }
    assert dates.read_bytes() == b"observation_date\r\n1999-01-04\r\n1999-01-06\r\n"
    assert result["FX_values_outward"] is False
    assert result["raw_response_bytes_outward"] is False
    assert result["historical_vintage_claim"] is False
    assert result["validated_series_identity_units_frequency_and_start"] is True
    assert result["authority"] == policy.AUTHORITY
    assert not any(result["authority"].values())
    outward = repr(result)
    assert "1.1812" not in outward and "1.1744" not in outward


def test_changed_response_byte_changes_archive_lineage(tmp_path):
    first = policy.seal_supplied_responses(
        _config(tmp_path, "owner_one"),
        metadata_response_bytes=_series_payload(),
        observations_response_bytes=_observations_payload(),
    )
    changed = json.loads(_observations_payload())
    changed["observations"][0]["value"] = "1.1813"
    second = policy.seal_supplied_responses(
        _config(tmp_path, "owner_two"),
        metadata_response_bytes=_series_payload(),
        observations_response_bytes=json.dumps(changed, separators=(",", ":")).encode(),
    )
    assert first["raw_archive"]["manifest_hash"] != second["raw_archive"]["manifest_hash"]
    assert first["eligible_observation_dates"] == second["eligible_observation_dates"]


def test_same_version_cannot_be_overwritten_with_changed_bytes(tmp_path):
    config = _config(tmp_path)
    policy.seal_supplied_responses(
        config,
        metadata_response_bytes=_series_payload(),
        observations_response_bytes=_observations_payload(),
    )
    changed = json.loads(_observations_payload())
    changed["observations"][0]["value"] = "1.1813"
    with pytest.raises(ValueError, match="already contains different bytes"):
        policy.seal_supplied_responses(
            config,
            metadata_response_bytes=_series_payload(),
            observations_response_bytes=json.dumps(changed, separators=(",", ":")).encode(),
        )


def test_non_json_content_type_fails_before_private_write(tmp_path):
    with pytest.raises(ValueError, match="application/json"):
        policy.seal_supplied_responses(
            _config(tmp_path),
            metadata_response_bytes=_series_payload(),
            observations_response_bytes=_observations_payload(),
            observations_content_type="text/csv",
        )
    assert not _config(tmp_path).private_truth_root.exists()


def test_module_exposes_no_provider_retrieval_client():
    source = Path(policy.__file__).read_text()
    prohibited = ("import requests", "import httpx", "urlopen(", "requests.get(", "httpx.get(")
    assert not any(token in source for token in prohibited)
