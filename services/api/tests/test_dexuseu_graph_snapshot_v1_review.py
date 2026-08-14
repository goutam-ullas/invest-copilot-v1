from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_graph_snapshot_v1 as candidate
from app.fund_policy import dexuseu_graph_snapshot_v1_review as review


RAW = b"observation_date,DEXUSEU\n1999-01-04,1.1\n"


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _private_tree(tmp_path: Path) -> tuple[Path, Path]:
    base = tmp_path / ".fund-account-truth"
    base.mkdir(mode=0o700)
    owner = base / "owner_one"
    owner.mkdir(mode=0o700)
    market = owner / "market-data"
    market.mkdir(mode=0o700)
    product = market / "dexuseu-graph-v1"
    product.mkdir(mode=0o700)
    return base, product


def test_repository_review_validates_with_retrieval_rejected() -> None:
    assert review.load_and_validate_review() == {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "owner_acceptance_creation_accepted": False,
        "downstream_use_accepted": False,
        "open_P1_findings": 4,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def test_exact_reviewed_package_hashes_are_bound() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_one_row_partial_history_is_accepted_as_complete() -> None:
    assert candidate.parse_official_csv(RAW) == {
        "eligible_dates": ("1999-01-04",),
        "eligible_count": 1,
        "missing_count": 0,
        "first_eligible_date": "1999-01-04",
        "last_eligible_date": "1999-01-04",
    }


def test_validated_batch_id_can_escape_product_directory(tmp_path: Path) -> None:
    base, product = _private_tree(tmp_path)
    anchor = product / "dexuseu-graph-20260731-anchor"
    anchor.mkdir(mode=0o700)
    config = candidate.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_base=base.resolve(),
        retrieval_batch_id="dexuseu-graph-20260731-anchor/../../escaped",
    )
    config.validate()
    candidate._seal(config, RAW, {"source_url": candidate.SOURCE_URL})
    escaped = base / "owner_one" / "market-data" / "escaped"
    assert escaped.is_dir()
    assert escaped.parent == product.parent
    assert escaped.name not in {path.name for path in product.iterdir()}
    assert (escaped / "COMMIT.json").is_file()


def test_selective_review_loader_accepts_fabricated_review(tmp_path: Path) -> None:
    for relative in (
        candidate.CONTRACT_PATH.relative_to(candidate.REPO_ROOT),
        candidate.IMPLEMENTATION_PATH.relative_to(candidate.REPO_ROOT),
        candidate.TESTS_PATH.relative_to(candidate.REPO_ROOT),
    ):
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(candidate.REPO_ROOT / relative, destination)
    bindings = {}
    for key, relative in {
        "contract": candidate.CONTRACT_PATH.relative_to(candidate.REPO_ROOT),
        "implementation": candidate.IMPLEMENTATION_PATH.relative_to(candidate.REPO_ROOT),
        "tests": candidate.TESTS_PATH.relative_to(candidate.REPO_ROOT),
    }.items():
        bindings[key] = {"sha256": hashlib.sha256((tmp_path / relative).read_bytes()).hexdigest()}
    fake = {
        "artifact": "stage3_dexuseu_graph_snapshot_v1_independent_review",
        "verdict": {
            "provider_retrieval_execution_accepted": True,
            "downstream_date_use_accepted": False,
        },
        "bindings": bindings,
    }
    review_path = tmp_path / candidate.REVIEW_PATH.relative_to(candidate.REPO_ROOT)
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_text(json.dumps(fake), encoding="ascii")

    preflight = candidate.owner_acceptance_preflight("owner_one", repo_root=tmp_path)
    assert preflight["decision"].startswith("accept_one_credential_free_provider_retrieval")
    assert preflight["package_sha256s"]["independent_review"] == hashlib.sha256(
        review_path.read_bytes()
    ).hexdigest()


def test_stored_attestation_can_be_rebound_with_updated_commit(tmp_path: Path) -> None:
    base, _ = _private_tree(tmp_path)
    config = candidate.SnapshotConfig(
        "owner_one", base.resolve(), "dexuseu-graph-20260731-v1"
    )
    candidate._seal(config, RAW, {"source_url": candidate.SOURCE_URL})
    batch = (
        base
        / "owner_one"
        / "market-data"
        / "dexuseu-graph-v1"
        / config.retrieval_batch_id
    )
    attestation_path = batch / "attestation.json"
    commit_path = batch / "COMMIT.json"
    attestation = json.loads(attestation_path.read_bytes())
    attestation["eligible_observation_count"] = 999
    attestation["FX_values_outward"] = True
    changed = candidate._canonical_bytes(attestation) + b"\n"
    attestation_path.write_bytes(changed)
    commit = json.loads(commit_path.read_bytes())
    commit["attestation_sha256"] = hashlib.sha256(changed).hexdigest()
    commit_path.write_bytes(candidate._canonical_bytes(commit) + b"\n")

    assert json.loads(attestation_path.read_bytes())["FX_values_outward"] is True
    assert json.loads(commit_path.read_bytes())["attestation_sha256"] == hashlib.sha256(
        attestation_path.read_bytes()
    ).hexdigest()
    assert not hasattr(candidate, "verify_snapshot")


def test_failed_write_leaves_partial_staging_payload(tmp_path: Path, monkeypatch) -> None:
    base, product = _private_tree(tmp_path)
    config = candidate.SnapshotConfig(
        "owner_one", base.resolve(), "dexuseu-graph-20260731-v1"
    )
    original = candidate._write_file
    calls = 0

    def interrupted(directory_fd: int, name: str, payload: bytes) -> None:
        nonlocal calls
        calls += 1
        original(directory_fd, name, payload)
        if calls == 1:
            raise OSError("synthetic interruption")

    monkeypatch.setattr(candidate, "_write_file", interrupted)
    with pytest.raises(OSError, match="synthetic interruption"):
        candidate._seal(config, RAW, {"source_url": candidate.SOURCE_URL})
    stages = list(product.glob("txn-*"))
    assert len(stages) == 1
    assert len(list(stages[0].glob("raw-*.csv"))) == 1


class _Headers:
    def get_content_type(self) -> str:
        return "application/octet-stream"


class _SyntheticResponse:
    status = 200
    headers = _Headers()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def geturl(self) -> str:
        return candidate.SOURCE_URL

    def read(self, _size: int) -> bytes:
        return RAW


class _SyntheticOpener:
    def open(self, _request, timeout: int):
        assert timeout == 60
        return _SyntheticResponse()


def test_generic_octet_stream_is_accepted_despite_contract(monkeypatch) -> None:
    monkeypatch.setattr(candidate, "build_opener", lambda *_handlers: _SyntheticOpener())
    payload, transport = candidate._fetch_official_csv()
    assert payload == RAW
    assert transport["content_type"] == "application/octet-stream"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="retrieval_accepted"), "identity"),
        (lambda p: p["bindings"].pop("tests"), "binding registry"),
        (lambda p: p["severity_counts"].update(P1=0), "severity counts"),
        (lambda p: p["findings"][0].update(severity="P3"), "findings"),
        (lambda p: p["findings"][0].update(finding="weakened"), "finding semantics"),
        (lambda p: p["review_boundary"].update(live_GET_response_body_accessed=True), "boundary"),
        (lambda p: p["official_endpoint_assessment"].update(native_daily_linear_current_snapshot_semantics_are_not_explicitly_attested=False), "endpoint assessment"),
        (lambda p: p["positive_controls"].update(all_declared_operational_authority_is_false=False), "positive controls"),
        (lambda p: p["verdict"].update(provider_retrieval_execution_accepted=True), "verdict"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_material_review_rebindings_fail(mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    with pytest.raises(ValueError, match=message):
        review.validate_review(payload)


def test_review_is_ascii_and_records_no_live_GET_or_values() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    boundary = _payload()["review_boundary"]
    assert boundary["reviewed_files_edited"] is False
    assert boundary["live_GET_request_performed"] is False
    assert boundary["live_GET_response_body_accessed"] is False
    assert boundary["live_observation_or_FX_values_accessed"] is False
    assert not any(_payload()["preserved_authority"].values())
