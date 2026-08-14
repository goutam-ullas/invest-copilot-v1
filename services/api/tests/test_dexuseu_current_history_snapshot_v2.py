from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import replace
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_current_history_snapshot_v2 as policy


SNAPSHOT = "2026-08-08"
SECRET = "test-secret-never-archive"


def _series(*, notes: bool = True, observation_end: str = "2026-08-07", **updates) -> bytes:
    record = {
        "id": "DEXUSEU",
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "title": "U.S. Dollars to Euro Spot Exchange Rate",
        "observation_start": "1999-01-04",
        "observation_end": observation_end,
        "frequency": "Daily",
        "frequency_short": "D",
        "units": "U.S. Dollars to One Euro",
        "units_short": "U.S. $ to  1 Euro",
        "seasonal_adjustment": "Not Seasonally Adjusted",
        "seasonal_adjustment_short": "NSA",
        "last_updated": "2026-08-07 15:22:01-05",
        "popularity": 78,
    }
    if notes:
        record["notes"] = "Official series notes."
    record.update(updates)
    return json.dumps(
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "seriess": [record]},
        separators=(",", ":"),
    ).encode()


def _release(*, notes: bool = True, **updates) -> bytes:
    record = {
        "id": 17,
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "name": "H.10 Foreign Exchange Rates",
        "press_release": True,
        "link": "https://www.federalreserve.gov/releases/h10/",
    }
    if notes:
        record["notes"] = "Official release notes."
    record.update(updates)
    return json.dumps(
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "releases": [record]},
        separators=(",", ":"),
    ).encode()


def _observations(
    *,
    observation_end: str = SNAPSHOT,
    records: list[dict] | None = None,
    **updates,
) -> bytes:
    if records is None:
        records = [
            {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": "1.1812"},
            {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-05", "value": "."},
            {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "2026-08-07", "value": "1.1642"},
        ]
    payload = {
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "observation_start": "1999-01-04",
        "observation_end": observation_end,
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


class FakeTransport:
    test_transport = True

    def __init__(self, bodies: dict[str, bytes] | None = None):
        self.bodies = bodies or {
            "series_metadata": _series(),
            "series_release": _release(),
            "observations": _observations(),
        }
        self.credentials: list[str] = []

    def fetch(self, request, credential):
        self.credentials.append(credential)
        return policy.make_test_exchange(
            request,
            self.bodies[request.endpoint_id],
            snapshot_date=SNAPSHOT,
        )


class MutatingReceiptTransport(FakeTransport):
    def fetch(self, request, credential):
        exchange = super().fetch(request, credential)
        receipt = dict(exchange.receipt)
        receipt["exact_wire_response_sha256"] = "0" * 64
        return replace(exchange, receipt=receipt)


def _config(tmp_path: Path, *, mode: str = "test_injected") -> policy.SnapshotConfig:
    return policy.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_base=(tmp_path / ".fund-account-truth").absolute(),
        snapshot_date=SNAPSHOT,
        retrieval_batch_id="dexuseu-current-20260808-v2",
        transport_mode=mode,
    )


def _run(tmp_path: Path, transport: FakeTransport | None = None):
    return policy.retrieve_and_publish(
        _config(tmp_path),
        credential=SECRET,
        transport=transport or FakeTransport(),
    )


def test_exact_contract_and_v1_review_binding_validate():
    contract = policy.load_and_validate_contract()
    binding = contract["bindings"]["v1_independent_review"]
    assert binding["sha256"] == policy.V1_REVIEW_SHA256
    assert hashlib.sha256(policy.V1_REVIEW_PATH.read_bytes()).hexdigest() == binding["sha256"]
    assert contract["authority"] == policy.AUTHORITY
    assert not any(contract["authority"].values())


def test_any_v2_contract_byte_change_fails_exact_binding(tmp_path):
    changed = tmp_path / "changed-v2.json"
    changed.write_bytes(
        policy.DEFAULT_CONTRACT_PATH.read_bytes().replace(
            b'"trades_authorized": false', b'"trades_authorized": true'
        )
    )
    with pytest.raises(ValueError, match="exact bytes differ"):
        policy.load_and_validate_contract(changed)


def test_all_relied_on_request_parameters_are_explicit_and_secret_free():
    requests = {request.endpoint_id: request for request in policy.build_requests(SNAPSHOT)}
    assert set(requests) == {"series_metadata", "series_release", "observations"}
    observations = dict(requests["observations"].public_parameters)
    assert observations == {
        "file_type": "json",
        "limit": "100000",
        "observation_end": SNAPSHOT,
        "observation_start": "1999-01-04",
        "offset": "0",
        "order_by": "observation_date",
        "output_type": "1",
        "realtime_end": SNAPSHOT,
        "realtime_start": SNAPSHOT,
        "series_id": "DEXUSEU",
        "sort_order": "asc",
        "units": "lin",
    }
    serialized = b"".join(request.public_request_bytes for request in requests.values())
    assert b"api_key" not in serialized.lower() and SECRET.encode() not in serialized


def test_production_rejects_injected_transport_and_requires_future_review(tmp_path):
    config = _config(tmp_path, mode="production_https")
    with pytest.raises(ValueError, match="prohibits injected"):
        policy.retrieve_and_publish(config, credential=SECRET, transport=FakeTransport())
    with pytest.raises(ValueError, match="accepted review and owner authorization"):
        policy.retrieve_and_publish(config, credential=SECRET)


def test_test_mode_requires_explicitly_marked_transport(tmp_path):
    class Unmarked:
        def fetch(self, request, credential):  # pragma: no cover
            raise AssertionError

    with pytest.raises(ValueError, match="explicitly marked"):
        policy.retrieve_and_publish(_config(tmp_path), credential=SECRET, transport=Unmarked())


def test_optional_notes_are_permitted_but_unknown_keys_fail():
    assert policy.validate_series(_series(notes=False), SNAPSHOT)["observation_end"] == "2026-08-07"
    policy.validate_release(_release(notes=False), SNAPSHOT)
    with pytest.raises(ValueError, match="keys differ"):
        policy.validate_series(_series(unknown="x"), SNAPSHOT)
    with pytest.raises(ValueError, match="keys differ"):
        policy.validate_release(_release(unknown="x"), SNAPSHOT)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (_series(id="OTHER"), "series identity"),
        (_series(title="Other"), "series identity"),
        (_series(units="Euro"), "series identity"),
        (_series(seasonal_adjustment="SA"), "series identity"),
    ],
)
def test_exact_series_identity_is_enforced(payload, message):
    with pytest.raises(ValueError, match=message):
        policy.validate_series(payload, SNAPSHOT)


@pytest.mark.parametrize("updates", [{"id": 18}, {"name": "Other"}, {"press_release": False}, {"link": "https://example.com"}])
def test_exact_release_identity_is_enforced(updates):
    with pytest.raises(ValueError, match="release identity"):
        policy.validate_release(_release(**updates), SNAPSHOT)


def test_post_snapshot_metadata_end_observation_end_and_date_all_fail():
    with pytest.raises(ValueError, match="series observation_end"):
        policy.validate_series(_series(observation_end="2026-08-09"), SNAPSHOT)
    with pytest.raises(ValueError, match="observations observation_end"):
        policy.validate_observations(_observations(observation_end="2026-08-09"), SNAPSHOT, "2026-08-09")
    future = [{"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "2026-08-09", "value": "1.2"}]
    with pytest.raises(ValueError, match="frozen snapshot range"):
        policy.validate_observations(
            _observations(observation_end=SNAPSHOT, records=future), SNAPSHOT, SNAPSHOT
        )


def test_series_and_observation_ranges_are_cross_bound():
    truncated = [
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": "1.2"}
    ]
    with pytest.raises(ValueError, match="cross-bound"):
        policy.validate_observations(_observations(records=truncated), SNAPSHOT, "2026-08-07")


def test_duplicate_dates_unknown_fields_and_invalid_values_fail():
    duplicate = [
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "2026-08-07", "value": "1.2"},
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "2026-08-07", "value": "1.3"},
    ]
    with pytest.raises(ValueError, match="duplicate"):
        policy.validate_observations(_observations(records=duplicate), SNAPSHOT, "2026-08-07")
    unknown = [{
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "date": "2026-08-07",
        "value": "1.2",
        "unknown": True,
    }]
    with pytest.raises(ValueError, match="keys differ"):
        policy.validate_observations(_observations(records=unknown), SNAPSHOT, "2026-08-07")
    for value in ("0", "-1", "NaN", "Infinity", " 1.2", 1.2):
        invalid = [{
            "realtime_start": SNAPSHOT,
            "realtime_end": SNAPSHOT,
            "date": "2026-08-07",
            "value": value,
        }]
        with pytest.raises(ValueError, match="value"):
            policy.validate_observations(
                _observations(records=invalid), SNAPSHOT, "2026-08-07"
            )


def test_receipt_tampering_fails_before_publication(tmp_path):
    with pytest.raises(ValueError, match="exact exchange"):
        _run(tmp_path, MutatingReceiptTransport())
    assert not _config(tmp_path).private_truth_base.exists()


def test_provider_cannot_echo_secret_into_archive(tmp_path):
    transport = FakeTransport({
        "series_metadata": _series(notes=True).replace(b"Official series notes.", SECRET.encode()),
        "series_release": _release(),
        "observations": _observations(),
    })
    with pytest.raises(ValueError, match="echoed secret"):
        _run(tmp_path, transport)
    assert not _config(tmp_path).private_truth_base.exists()


def test_transaction_publishes_all_files_atomically_and_no_secret(tmp_path):
    transport = FakeTransport()
    result = _run(tmp_path, transport)
    assert transport.credentials == [SECRET, SECRET, SECRET]
    committed = _config(tmp_path).private_truth_base / result["committed_relative_directory"]
    assert set(path.name for path in committed.iterdir()) == {
        "raw-source-package.json",
        "eligible-observation-dates.csv",
        "date-only-attestation.json",
        "COMMIT.json",
    }
    assert not committed.is_symlink()
    for path in committed.iterdir():
        assert not path.is_symlink()
        assert stat.S_ISREG(path.stat().st_mode)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert SECRET.encode() not in path.read_bytes()
    assert stat.S_IMODE(committed.stat().st_mode) == 0o700
    marker = json.loads((committed / "COMMIT.json").read_bytes())
    assert marker["commit_hash"] == result["commit_hash"]
    assert result["eligible_observation_dates"] == ("1999-01-04", "2026-08-07")
    assert result["eligible_observation_count"] == 2
    assert result["missing_observation_count"] == 1
    assert result["values_or_raw_bytes_outward"] is False
    assert not any(result["authority"].values())


def test_same_transaction_is_idempotent_but_changed_bytes_fail_closed(tmp_path):
    first = _run(tmp_path)
    second = _run(tmp_path)
    assert first["commit_hash"] == second["commit_hash"]
    changed = json.loads(_observations())
    changed["observations"][0]["value"] = "1.1813"
    transport = FakeTransport({
        "series_metadata": _series(),
        "series_release": _release(),
        "observations": json.dumps(changed, separators=(",", ":")).encode(),
    })
    with pytest.raises(ValueError, match="different committed transaction"):
        _run(tmp_path, transport)


def test_idempotent_replay_rehashes_every_committed_file(tmp_path):
    first = _run(tmp_path)
    committed = _config(tmp_path).private_truth_base / first["committed_relative_directory"]
    dates = committed / "eligible-observation-dates.csv"
    dates.write_bytes(dates.read_bytes() + b"tampered\r\n")
    with pytest.raises(ValueError, match="different committed transaction"):
        _run(tmp_path)


def test_owner_symlink_cannot_escape_private_base(tmp_path):
    base = tmp_path / ".fund-account-truth"
    outside = tmp_path / "outside"
    base.mkdir(mode=0o700)
    outside.mkdir()
    (base / "owner_one").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        _run(tmp_path)
    assert list(outside.iterdir()) == []


def test_predictable_stage_symlink_is_never_followed(tmp_path, monkeypatch):
    config = _config(tmp_path)
    product = (
        config.private_truth_base
        / config.owner_profile_id
        / "market-data"
        / "dexuseu-current-history-v2"
    )
    product.mkdir(parents=True, mode=0o700)
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"unchanged")
    (product / "txn-fixed").symlink_to(outside)
    monkeypatch.setattr(policy.secrets, "token_hex", lambda _size: "fixed")
    with pytest.raises(FileExistsError):
        _run(tmp_path)
    assert outside.read_bytes() == b"unchanged"


def test_preexisting_final_symlink_cannot_redirect_publication(tmp_path):
    config = _config(tmp_path)
    product = (
        config.private_truth_base
        / config.owner_profile_id
        / "market-data"
        / "dexuseu-current-history-v2"
    )
    outside = tmp_path / "outside"
    product.mkdir(parents=True, mode=0o700)
    outside.mkdir()
    (product / config.retrieval_batch_id).symlink_to(outside, target_is_directory=True)
    with pytest.raises((OSError, ValueError)):
        _run(tmp_path)
    assert list(outside.iterdir()) == []


def test_rename_failure_leaves_no_authoritative_partial_commit(tmp_path, monkeypatch):
    original = policy.os.rename

    def fail_publish(src, dst, **kwargs):
        if str(src).startswith("txn-"):
            raise OSError("simulated crash before publish")
        return original(src, dst, **kwargs)

    monkeypatch.setattr(policy.os, "rename", fail_publish)
    with pytest.raises(OSError, match="simulated crash"):
        _run(tmp_path)
    product = (
        _config(tmp_path).private_truth_base
        / "owner_one/market-data/dexuseu-current-history-v2"
    )
    assert product.exists()
    assert not (product / "dexuseu-current-20260808-v2").exists()
    assert not any(path.name.startswith("txn-") for path in product.iterdir())


def test_descriptor_safe_recovery_removes_only_old_unpublished_stages(tmp_path):
    config = _config(tmp_path)
    product = (
        config.private_truth_base
        / config.owner_profile_id
        / "market-data"
        / "dexuseu-current-history-v2"
    )
    old_stage = product / ("txn-" + "a" * 32)
    fresh_stage = product / ("txn-" + "b" * 32)
    old_stage.mkdir(parents=True, mode=0o700)
    fresh_stage.mkdir(mode=0o700)
    (old_stage / "partial.bin").write_bytes(b"partial")
    os.utime(old_stage, (1000, 1000))
    os.utime(fresh_stage, (9500, 9500))
    assert policy.recover_incomplete_transactions(
        config, minimum_age_seconds=3600, now_epoch=10_000
    ) == 1
    assert not old_stage.exists()
    assert fresh_stage.is_dir()


def test_resource_bounds_and_duplicate_json_keys_fail():
    with pytest.raises(ValueError, match="bounded exact bytes"):
        policy.validate_series(b"x" * (policy.MAX_BODY_BYTES + 1), SNAPSHOT)
    duplicate = b'{"realtime_start":"2026-08-08","realtime_start":"2026-08-08"}'
    with pytest.raises(ValueError, match="duplicate JSON key"):
        policy.validate_series(duplicate, SNAPSHOT)


def test_source_has_no_caller_supplied_byte_sealing_entry_point():
    source = Path(policy.__file__).read_text(encoding="ascii")
    assert "seal_supplied_responses" not in source
    assert "metadata_response_bytes" not in source
    assert "observations_response_bytes" not in source
