from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_current_history_snapshot as candidate
from app.fund_policy import dexuseu_current_history_snapshot_review as review


SNAPSHOT = "2026-08-08"


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _series_payload(*, include_notes: bool = True) -> bytes:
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
    }
    if include_notes:
        record["notes"] = "Reference metadata."
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "seriess": [record],
    }, separators=(",", ":")).encode()


def _observations_payload(*, observation_end: str, date_value: str) -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "observation_start": "1999-01-04",
        "observation_end": observation_end,
        "units": "lin",
        "output_type": 1,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "count": 1,
        "offset": 0,
        "limit": 100000,
        "observations": [{
            "realtime_start": SNAPSHOT,
            "realtime_end": SNAPSHOT,
            "date": date_value,
            "value": "1.2",
        }],
    }, separators=(",", ":")).encode()


def _config(tmp_path: Path) -> candidate.SnapshotConfig:
    return candidate.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_root=tmp_path / ".fund-account-truth" / "owner_one",
        snapshot_date=SNAPSHOT,
        retrieval_batch_id="dexuseu-current-20260808-v1",
        retrieved_at="2026-08-08T10:30:00Z",
    )


def test_repository_review_validates_with_retrieval_rejected() -> None:
    assert review.load_and_validate_review() == {
        "valid": True,
        "retrieval_execution_accepted": False,
        "downstream_use_accepted": False,
        "open_P1_findings": 3,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def test_exact_reviewed_package_hashes_are_bound() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_future_post_snapshot_observation_attack_is_reproduced() -> None:
    result = candidate.validate_observations(
        _observations_payload(observation_end="2026-08-10", date_value="2026-08-10"),
        snapshot_date=SNAPSHOT,
    )
    assert result["eligible_observation_dates"] == ("2026-08-10",)


def test_documented_optional_notes_omission_is_rejected() -> None:
    with pytest.raises(ValueError, match="keys differ"):
        candidate.validate_series_metadata(
            _series_payload(include_notes=False), snapshot_date=SNAPSHOT
        )


def test_predictable_tmp_symlink_archive_escape_is_reproduced(tmp_path: Path) -> None:
    config = _config(tmp_path)
    version = (
        config.private_truth_root
        / "market-data/dexuseu-current-history"
        / config.retrieval_batch_id
    )
    version.mkdir(parents=True, mode=0o700)
    victim = tmp_path / "outside-owner-root.bin"
    victim.write_bytes(b"original")
    temporary = version / "raw-source-package.json.tmp"
    temporary.symlink_to(victim)

    result = candidate.seal_supplied_responses(
        config,
        metadata_response_bytes=_series_payload(),
        observations_response_bytes=_observations_payload(
            observation_end="2026-08-07", date_value="1999-01-04"
        ),
    )

    archive = config.private_truth_root / result["raw_archive"]["private_relative_path"]
    assert archive.is_symlink()
    assert archive.resolve() == victim.resolve()
    assert b"fund_raw_source_archive_package" in victim.read_bytes()


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="retrieval_accepted"), "identity"),
        (lambda p: p["bindings"].pop("snapshot_tests"), "bindings"),
        (lambda p: p["severity_counts"].update(P1=0), "severity counts"),
        (lambda p: p["findings"][0].update(severity="P3"), "findings"),
        (lambda p: p["attack_evidence"].update(future_observation_after_snapshot_accepted=False), "attack evidence"),
        (lambda p: p["verdict"].update(provider_retrieval_execution_accepted=True), "verdict"),
        (lambda p: p["required_successor_controls"].update(new_independent_review_required=False), "successor controls"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_material_review_rebindings_fail(mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    with pytest.raises(ValueError, match=message):
        review.validate_review(payload)


def test_review_artifact_is_ascii_and_reviewed_files_remain_exact() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert _payload()["review_boundary"]["provider_values_retrieved"] is False
    assert _payload()["review_boundary"]["reviewed_files_edited"] is False
