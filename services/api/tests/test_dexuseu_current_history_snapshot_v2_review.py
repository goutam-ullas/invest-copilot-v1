from __future__ import annotations

import base64
import copy
import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.fund_policy import dexuseu_current_history_snapshot_v2 as candidate
from app.fund_policy import dexuseu_current_history_snapshot_v2_review as review


SNAPSHOT = "2026-08-08"


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _series(*, note: str = "Official notes.") -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "seriess": [{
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
            "notes": note,
        }],
    }, separators=(",", ":")).encode()


def _release(*, link: str = "https://www.federalreserve.gov/releases/h10/") -> bytes:
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "releases": [{
            "id": 17,
            "realtime_start": SNAPSHOT,
            "realtime_end": SNAPSHOT,
            "name": "H.10 Foreign Exchange Rates",
            "press_release": True,
            "link": link,
            "notes": "Official release notes.",
        }],
    }, separators=(",", ":")).encode()


def _observations() -> bytes:
    records = [
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "1999-01-04", "value": "1.1812"},
        {"realtime_start": SNAPSHOT, "realtime_end": SNAPSHOT, "date": "2026-08-07", "value": "1.1642"},
    ]
    return json.dumps({
        "realtime_start": SNAPSHOT,
        "realtime_end": SNAPSHOT,
        "observation_start": "1999-01-04",
        "observation_end": SNAPSHOT,
        "units": "lin",
        "output_type": 1,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "count": len(records),
        "offset": 0,
        "limit": 100000,
        "observations": records,
    }, separators=(",", ":")).encode()


class SyntheticTransport:
    test_transport = True

    def __init__(self, *, note: str = "Official notes.", second: int = 0):
        self.note = note
        self.second = second

    def fetch(self, request, credential):
        bodies = {
            "series_metadata": _series(note=self.note),
            "series_release": _release(),
            "observations": _observations(),
        }
        exchange = candidate.make_test_exchange(
            request, bodies[request.endpoint_id], snapshot_date=SNAPSHOT
        )
        if not self.second:
            return exchange
        receipt = dict(exchange.receipt)
        timestamp = f"{SNAPSHOT}T12:00:{self.second:02d}.000000Z"
        receipt["request_started_at"] = timestamp
        receipt["response_completed_at"] = timestamp
        return replace(exchange, receipt=receipt)


def _config(tmp_path: Path) -> candidate.SnapshotConfig:
    return candidate.SnapshotConfig(
        owner_profile_id="owner_one",
        private_truth_base=(tmp_path / ".fund-account-truth").absolute(),
        snapshot_date=SNAPSHOT,
        retrieval_batch_id="dexuseu-current-20260808-v2",
        transport_mode="test_injected",
    )


def _run(tmp_path: Path, *, transport=None, credential: str = "testsecret"):
    return candidate.retrieve_and_publish(
        _config(tmp_path),
        credential=credential,
        transport=transport or SyntheticTransport(),
    )


def test_repository_review_validates_with_retrieval_rejected() -> None:
    assert review.load_and_validate_review() == {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "live_FRED_compatibility_accepted": False,
        "downstream_use_accepted": False,
        "open_P1_findings": 4,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def test_exact_reviewed_package_and_runtime_dependency_hashes_are_bound() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_live_documented_h10_http_link_is_rejected() -> None:
    with pytest.raises(ValueError, match="release identity"):
        candidate.validate_release(
            _release(link="http://www.federalreserve.gov/releases/h10/"), SNAPSHOT
        )


def test_forged_caller_selected_review_passes_authorization(monkeypatch, tmp_path: Path) -> None:
    forged = {
        "artifact": "stage3_dexuseu_current_history_snapshot_v2_independent_review",
        "bindings": {"v2_contract": {"sha256": candidate.CONTRACT_FILE_SHA256}},
        "verdict": {"provider_retrieval_execution_accepted": True},
    }
    path = tmp_path / "forged-review.json"
    path.write_text(json.dumps(forged), encoding="ascii")
    monkeypatch.setattr(candidate, "REPO_ROOT", tmp_path)
    authorization = candidate.RetrievalAuthorization(
        owner_profile_id="owner_one",
        independent_review_path=path,
        independent_review_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        owner_approved=True,
    )
    authorization.validate(_config(tmp_path))
    assert "v2_implementation" not in forged["bindings"]
    assert "v2_tests" not in forged["bindings"]


def test_fresh_receipt_timestamps_break_same_batch_retry(tmp_path: Path) -> None:
    first = _run(tmp_path, transport=SyntheticTransport(second=1))
    assert first["status"] == "transaction_committed_downstream_authority_closed"
    with pytest.raises(ValueError, match="different committed transaction"):
        _run(tmp_path, transport=SyntheticTransport(second=2))


def test_percent_encoded_credential_echo_enters_raw_archive(tmp_path: Path) -> None:
    credential = "secret+token"
    encoded = "secret%2Btoken"
    result = _run(
        tmp_path,
        transport=SyntheticTransport(note=encoded),
        credential=credential,
    )
    committed = _config(tmp_path).private_truth_base / result["committed_relative_directory"]
    package = json.loads((committed / "raw-source-package.json").read_bytes())
    raw_payloads = [
        base64.b64decode(item["response_base64"])
        for item in package["payloads"]
        if item["logical_payload_name"] == "series_metadata-exact-wire-response"
    ]
    assert len(raw_payloads) == 1
    assert encoded.encode() in raw_payloads[0]
    assert credential.encode() not in raw_payloads[0]


def test_receipt_validator_accepts_unapproved_tls_labels() -> None:
    request = candidate.build_requests(SNAPSHOT)[0]
    exchange = candidate.make_test_exchange(request, _series(), snapshot_date=SNAPSHOT)
    receipt = dict(exchange.receipt)
    receipt["tls"] = {
        **receipt["tls"],
        "tls_version": "SSLv3",
        "cipher": "NULL",
        "peer_certificate_sha256": "0" * 64,
    }
    accepted = candidate._validate_receipt(
        request, replace(exchange, receipt=receipt), SNAPSHOT
    )
    assert accepted["tls"]["tls_version"] == "SSLv3"
    assert accepted["tls"]["cipher"] == "NULL"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="retrieval_accepted"), "identity"),
        (lambda p: p["bindings"].pop("v2_tests"), "binding registry"),
        (lambda p: p["severity_counts"].update(P1=0), "severity counts"),
        (lambda p: p["findings"][0].update(severity="P3"), "findings"),
        (lambda p: p["review_boundary"].update(live_observation_or_FX_values_accessed=True), "boundary"),
        (lambda p: p["live_FRED_compatibility"].update(live_release_response_passes_v2_validator=True), "live compatibility"),
        (lambda p: p["attack_evidence"].update(forged_caller_selected_review_can_pass_RetrievalAuthorization_validate=False), "attack evidence"),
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


def test_review_is_ascii_and_no_live_values_were_accessed() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    boundary = _payload()["review_boundary"]
    assert boundary["live_observation_endpoint_accessed"] is False
    assert boundary["live_observation_or_FX_values_accessed"] is False
    assert boundary["reviewed_v2_files_edited"] is False
