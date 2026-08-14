from __future__ import annotations

import copy
import json
import stat
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_graph_snapshot_v1 as policy


RAW = (
    b"observation_date,DEXUSEU\n"
    b"1999-01-04,1.1812\n"
    b"1999-01-05,.\n"
    b"1999-01-06,1.1744\n"
)


def test_contract_is_credential_free_and_zero_authority():
    payload = policy.load_contract()
    assert payload["source"]["credential_required"] is False
    assert payload["source"]["redirects_permitted"] is False
    assert payload["authority"] == policy.AUTHORITY
    assert not any(payload["authority"].values())


def test_parse_returns_dates_and_counts_only():
    result = policy.parse_official_csv(RAW)
    assert result == {
        "eligible_dates": ("1999-01-04", "1999-01-06"),
        "eligible_count": 2,
        "missing_count": 1,
        "first_eligible_date": "1999-01-04",
        "last_eligible_date": "1999-01-06",
    }
    assert "1.1812" not in repr(result)


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "abc", " 1.2"])
def test_invalid_values_fail(value):
    raw = f"observation_date,DEXUSEU\n1999-01-04,{value}\n".encode()
    with pytest.raises(ValueError, match="value"):
        policy.parse_official_csv(raw)


def test_future_duplicate_and_out_of_order_dates_fail():
    with pytest.raises(ValueError, match="after frozen end"):
        policy.parse_official_csv(b"observation_date,DEXUSEU\n2026-08-03,1.1\n")
    with pytest.raises(ValueError, match="duplicated"):
        policy.parse_official_csv(
            b"observation_date,DEXUSEU\n1999-01-04,1.1\n1999-01-04,1.2\n"
        )
    with pytest.raises(ValueError, match="duplicated"):
        policy.parse_official_csv(
            b"observation_date,DEXUSEU\n1999-01-05,1.1\n1999-01-04,1.2\n"
        )


def test_exact_header_and_byte_limit_are_enforced():
    with pytest.raises(ValueError, match="header"):
        policy.parse_official_csv(b"DATE,DEXUSEU\n1999-01-04,1.1\n")
    with pytest.raises(ValueError, match="bytes"):
        policy.parse_official_csv(b"x" * (policy.MAX_BYTES + 1))


def _config(tmp_path: Path) -> policy.SnapshotConfig:
    base = tmp_path / ".fund-account-truth"
    base.mkdir(mode=0o700)
    return policy.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_base=base.resolve(),
        retrieval_batch_id="dexuseu-graph-20260731-v1",
    )


def test_private_seal_is_content_addressed_atomic_and_zero_authority(tmp_path):
    config = _config(tmp_path)
    result = policy._seal(config, RAW, {
        "source_url": policy.SOURCE_URL,
        "HTTP_status": 200,
        "content_type": "text/csv",
        "retrieved_at": "2026-08-08T12:00:00.000000Z",
        "TLS_context": "test_verified_context",
    })
    batch = config.private_truth_base / config.owner_profile_id / "market-data" / "dexuseu-graph-v1" / config.retrieval_batch_id
    files = sorted(path.name for path in batch.iterdir())
    assert files == [
        "COMMIT.json", "attestation.json", "eligible-observation-dates.csv",
        f"raw-{result['raw_payload_sha256']}.csv",
    ]
    for path in batch.iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(batch.stat().st_mode) == 0o700
    attestation = json.loads((batch / "attestation.json").read_text())
    assert attestation["FX_values_outward"] is False
    assert not any(attestation["authority"].values())
    assert "1.1812" not in repr(result)
    with pytest.raises(FileExistsError):
        policy._seal(config, RAW, attestation["transport"])


def test_symlink_owner_directory_is_rejected(tmp_path):
    config = _config(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (config.private_truth_base / config.owner_profile_id).symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        policy._seal(config, RAW, {"source_url": policy.SOURCE_URL})
    assert not list(outside.iterdir())


def test_execute_is_closed_without_final_review_and_exact_owner_acceptance(tmp_path):
    config = _config(tmp_path)
    with pytest.raises((FileNotFoundError, PermissionError)):
        policy.execute(config, repo_root=tmp_path)


def test_owner_preflight_requires_an_accepted_exact_review(tmp_path):
    with pytest.raises((FileNotFoundError, PermissionError)):
        policy.owner_acceptance_preflight("owner_one", repo_root=tmp_path)


def test_config_rejects_public_path_and_unfrozen_batch(tmp_path):
    config = _config(tmp_path)
    public = copy.copy(config)
    object.__setattr__(public, "private_truth_base", (tmp_path / "public").resolve())
    with pytest.raises(ValueError, match="private_truth_base"):
        public.validate()
    wrong = copy.copy(config)
    object.__setattr__(wrong, "retrieval_batch_id", "dexuseu-graph-20260808-v1")
    with pytest.raises(ValueError, match="frozen"):
        wrong.validate()
