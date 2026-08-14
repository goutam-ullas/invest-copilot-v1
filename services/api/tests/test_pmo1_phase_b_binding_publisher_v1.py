from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.fund_policy import pmo1_phase_b_binding_publisher_v1 as publisher


def hashes() -> dict[str, str]:
    return {path: f"{index + 1:064x}" for index, path in enumerate(publisher.PUBLISHER_IMPLEMENTATION_PATHS)}


def identity() -> publisher.PublicationIdentity:
    return publisher.PublicationIdentity("a" * 64, hashes(), "b" * 64)


def layout(root: Path) -> publisher.PublicationLayout:
    state = root / "state"
    private = root / "private"
    public = root / "public"
    for path in (state, private, public):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return publisher.PublicationLayout(
        state, private / ".binding.json.pending", private / "binding.json",
        public / ".receipt.json.pending", public / "receipt.json",
        public / ".failure.json.pending", public / "failure.json",
    )


def machine(root: Path, fault=None) -> publisher.BindingPublisher:
    return publisher.BindingPublisher(layout(root), identity(), filesystem=publisher.DescriptorFS(fault))


def request_value() -> dict[str, object]:
    return {
        "artifact": "PMO1_phase_B_binding_v1_publication_owner_decision_request",
        "authority_requested": publisher.AUTHORITY,
        "binding_sha256": publisher.BINDING_SHA256,
        "publisher_implementation_hashes": hashes(),
        "publisher_implementation_review_sha256": "b" * 64,
        "schema_version": "1.0",
        "status": "owner_decision_required",
    }


def acceptance_value(request_raw: bytes) -> dict[str, object]:
    return {
        "artifact": "PMO1_phase_B_binding_v1_publication_owner_acceptance",
        "authority": publisher.AUTHORITY,
        "publication_request_sha256": publisher.sha256(request_raw),
        "publisher_implementation_hashes": hashes(),
        "publisher_implementation_review_sha256": "b" * 64,
        "schema_version": "1.0",
        "status": "accepted_for_exactly_one_binding_publication",
    }


def test_compiled_binding_is_exact_and_closed() -> None:
    assert publisher.sha256(publisher.BINDING_BYTES) == publisher.BINDING_SHA256
    value = publisher.parse_canonical(publisher.BINDING_BYTES)
    assert value == publisher.BINDING_VALUE
    assert set(value["implementation_hashes"]) == set(publisher.BINDING_IMPLEMENTATION_HASHES)  # type: ignore[index]


@pytest.mark.parametrize("mutation", ["extra", "missing", "wrong_hash", "wrong_authority", "wrong_status"])
def test_request_and_acceptance_fail_closed(mutation: str) -> None:
    request = request_value()
    if mutation == "extra":
        request["extra"] = 1
    elif mutation == "missing":
        request.pop("status")
    elif mutation == "wrong_hash":
        request["binding_sha256"] = "0" * 64
    elif mutation == "wrong_authority":
        request["authority_requested"] = {**publisher.AUTHORITY, "trades": True}
    else:
        request["status"] = "accepted"
    with pytest.raises(publisher.BindingPublisherError):
        publisher.validate_publication_request(request, hashes(), "b" * 64)

    good_request = publisher.canonical_json(request_value())
    acceptance = acceptance_value(good_request)
    if mutation == "extra":
        acceptance["extra"] = 1
    elif mutation == "missing":
        acceptance.pop("status")
    elif mutation == "wrong_hash":
        acceptance["publication_request_sha256"] = "0" * 64
    elif mutation == "wrong_authority":
        acceptance["authority"] = {**publisher.AUTHORITY, "allocation": True}
    else:
        acceptance["status"] = "accepted"
    with pytest.raises(publisher.BindingPublisherError):
        publisher.validate_acceptance(
            acceptance, request_bytes=good_request, publisher_hashes=hashes(), review_sha256="b" * 64,
        )


def test_request_acceptance_relationship_passes_exactly() -> None:
    request = request_value()
    raw = publisher.canonical_json(request)
    publisher.validate_publication_request(request, hashes(), "b" * 64)
    publisher.validate_acceptance(
        acceptance_value(raw), request_bytes=raw, publisher_hashes=hashes(), review_sha256="b" * 64,
    )


@pytest.mark.parametrize("bad", [{}, {"wrong": "a" * 64}, None, True])
def test_publisher_hash_schema_is_closed(bad: object) -> None:
    with pytest.raises(publisher.BindingPublisherError):
        publisher.validate_publisher_hashes(bad)


def test_pure_implementation_byte_binding_detects_deletion_mutation_and_replay() -> None:
    raw = {path: f"file-{index}".encode() for index, path in enumerate(publisher.PUBLISHER_IMPLEMENTATION_PATHS)}
    expected = {path: publisher.sha256(value) for path, value in raw.items()}
    publisher.validate_publisher_implementation_bytes(raw, expected)
    deleted = dict(raw)
    deleted.pop(next(iter(deleted)))
    with pytest.raises(publisher.BindingPublisherError, match="family"):
        publisher.validate_publisher_implementation_bytes(deleted, expected)
    changed = dict(raw)
    changed[next(iter(changed))] += b"-old-replay"
    with pytest.raises(publisher.BindingPublisherError, match="hash"):
        publisher.validate_publisher_implementation_bytes(changed, expected)


def test_runtime_provenance_validator_is_value_only_and_fail_closed(monkeypatch) -> None:
    receipt = publisher.canonical_json({"runtime_identity": {"python": "synthetic"}})
    review = publisher.canonical_json({"clean_review": True, "kind": "runtime"})
    successor = publisher.canonical_json({"clean_review": True, "kind": "successor"})
    synthetic = {
        "runtime_identity_field_sha256": publisher.sha256(publisher.canonical_json({"python": "synthetic"})),
        "runtime_receipt_sha256": publisher.sha256(receipt),
        "runtime_review_sha256": publisher.sha256(review),
        "successor_implementation_review_sha256": publisher.sha256(successor),
    }
    monkeypatch.setattr(publisher, "RUNTIME_PROVENANCE_HASHES", synthetic)
    publisher.validate_runtime_provenance(receipt, review, successor)
    with pytest.raises(publisher.BindingPublisherError, match="receipt"):
        publisher.validate_runtime_provenance(receipt + b"x", review, successor)


def test_canonical_parser_rejects_duplicate_unknown_encoding_and_nonfinite() -> None:
    for raw in (b'{"a":1,"a":1}\n', b'{"b":1,"a":2}\n', b'{"a":1}\r\n', b'{"a":1}\n\n'):
        with pytest.raises(publisher.BindingPublisherError):
            publisher.parse_canonical(raw)
    with pytest.raises(publisher.BindingPublisherError):
        publisher.canonical_json({"value": float("nan")})


def test_attempt_identity_is_deterministic_and_acceptance_bound() -> None:
    expected = publisher.sha256(
        f"PMO1B_BINDING_PUBLISH_V1|{publisher.BINDING_SHA256}|{'a' * 64}".encode("ascii")
    )
    assert identity().attempt_id == expected
    assert publisher.publication_attempt_id("c" * 64) != expected


def test_failure_precedence_all_pairs_and_three_way() -> None:
    faults = [
        ("AUTHORITY_MISMATCH", "PRECONDITION"),
        ("IMPLEMENTATION_MISMATCH", "PRECONDITION"),
        ("RUNTIME_MISMATCH", "PROVENANCE"),
        ("PROVENANCE_MISMATCH", "PROVENANCE"),
        ("BINDING_MISMATCH", "BINDING_PUBLICATION"),
        ("OUTPUT_COLLISION", "PRECONDITION"),
        ("STATE_MISMATCH", "RECOVERY"),
        ("PUBLICATION_FAILURE", "STATE_PUBLICATION"),
        ("PUBLICATION_FAILURE", "BINDING_PUBLICATION"),
        ("PUBLICATION_FAILURE", "RECEIPT_PUBLICATION"),
        ("PUBLICATION_FAILURE", "RECOVERY"),
    ]
    key = lambda item: (publisher.STAGES.index(item[1]), publisher.ERROR_CLASSES.index(item[0]))
    for left in faults:
        for right in faults:
            assert publisher.select_failure((right, left)) == min({left, right}, key=key)
    assert publisher.select_failure((faults[8], faults[2], faults[5])) == faults[5]
    assert publisher.select_failure((faults[0],), committed_predecessor_mismatch=True) == ("STATE_MISMATCH", "RECOVERY")


def test_failure_mapping_rejects_inconsistent_pair() -> None:
    with pytest.raises(publisher.BindingPublisherError):
        publisher.select_failure((("RUNTIME_MISMATCH", "PRECONDITION"),))


@pytest.mark.parametrize("stage", ["PRECONDITION", "PROVENANCE"])
def test_publication_failure_rejects_prohibited_stages_everywhere(stage: str) -> None:
    pair = ("PUBLICATION_FAILURE", stage)
    with pytest.raises(publisher.BindingPublisherError, match="publication failure stage"):
        publisher.select_failure((pair,))
    with pytest.raises(publisher.BindingPublisherError, match="publication failure stage"):
        publisher.select_failure((("RUNTIME_MISMATCH", "PROVENANCE"), pair))
    with pytest.raises(publisher.BindingPublisherError, match="publication failure stage"):
        publisher.failure_receipt(identity(), *pair)
    invalid = {
        **publisher.failure_receipt(identity(), "PUBLICATION_FAILURE", "RECOVERY"),
        "failed_stage": stage,
        "error_message_sha256": publisher.sha256(f"PUBLICATION_FAILURE:{stage}".encode("ascii")),
    }
    with pytest.raises(publisher.BindingPublisherError, match="publication failure stage"):
        publisher.validate_failure(invalid, identity())


def test_full_synthetic_publication_and_terminal_verify(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.start()
    assert current.recover() == "PUBLIC_COMPLETE"
    assert current.recover() == "PUBLIC_COMPLETE"
    assert current.fs.read(current.layout.binding_final, 0o600) == publisher.BINDING_BYTES
    receipt = publisher.parse_canonical(current.fs.read(current.layout.receipt_final, 0o644))
    publisher.validate_success(receipt, identity())
    assert receipt["active_weight"] == 0  # type: ignore[index]
    assert not any(key in json.dumps(receipt) for key in ("returns", "signals", "targets", "probabilities", "costs"))


def test_failure_publication_is_redacted_and_terminal(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.start()
    assert current.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),)) == "PUBLIC_FAILED"
    assert current.recover() == "PUBLIC_FAILED"
    failure = publisher.parse_canonical(current.fs.read(current.layout.failure_final, 0o644))
    publisher.validate_failure(failure, identity())
    assert set(failure) == {
        "active_weight", "artifact", "attempt_id", "authority", "error_class",
        "error_message_sha256", "failed_stage", "publication_acceptance_sha256",
        "schema_version", "status",
    }


def test_state_schema_unknown_missing_type_and_cross_hash_fail(tmp_path: Path) -> None:
    current = machine(tmp_path)
    raw = current.start()
    value = publisher.parse_canonical(raw)
    for mutate in (
        lambda item: item.update(extra=1),
        lambda item: item.pop("state"),
        lambda item: item.update(ordinal=0),
        lambda item: item["output_hashes"].update(binding_sha256="0" * 64),
    ):
        changed = json.loads(json.dumps(value))
        mutate(changed)
        with pytest.raises(publisher.BindingPublisherError):
            publisher.validate_state(changed, ordinal="000", identity=identity(), predecessor_path=None, predecessor_raw=None)


def test_every_ordinal_output_cross_equality_is_closed(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.start()
    current.recover()
    for ordinal in ("010", "020", "030", "040"):
        raw = current.layout.state_final(ordinal).read_bytes()
        value = publisher.parse_canonical(raw)
        output = value["output_hashes"]  # type: ignore[index]
        key = next(iter(output))
        output[key] = output[key] + 1 if key.endswith("_bytes") else "0" * 64
        previous = None if ordinal == "000" else {
            "010": "000", "020": "010", "030": "020", "040": "030",
        }[ordinal]
        previous_raw = current.layout.state_final(previous).read_bytes() if previous else None
        with pytest.raises(publisher.BindingPublisherError, match="output binding"):
            publisher.validate_state(
                value, ordinal=ordinal, identity=identity(),
                predecessor_path=None if previous is None else current.layout.state_identifier(previous),
                predecessor_raw=previous_raw,
            )


def test_modes_are_exact_despite_umask(tmp_path: Path) -> None:
    old = os.umask(0)
    try:
        current = machine(tmp_path)
        current.start()
        current.recover()
    finally:
        os.umask(old)
    assert stat_mode(current.layout.binding_final) == 0o600
    assert stat_mode(current.layout.receipt_final) == 0o644
    assert all(stat_mode(current.layout.state_final(item)) == 0o600 for item in publisher.SUCCESS_ORDINALS)


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def test_component_symlink_is_rejected(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    fs = publisher.DescriptorFS()
    with pytest.raises(OSError):
        fs.exists(alias / "value.json")


def test_final_symlink_and_wrong_mode_are_rejected(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.layout.binding_final.symlink_to(current.layout.state_root)
    with pytest.raises((OSError, publisher.BindingPublisherError)):
        current.fs.read(current.layout.binding_final, 0o600)
    current.layout.binding_final.unlink()
    current.layout.binding_final.write_bytes(publisher.BINDING_BYTES)
    current.layout.binding_final.chmod(0o644)
    with pytest.raises(publisher.BindingPublisherError, match="mode"):
        current.fs.read(current.layout.binding_final, 0o600)


@pytest.mark.parametrize("prefix_length", [0, 1, 17, len(publisher.BINDING_BYTES) - 1])
def test_exact_proper_prefix_pending_is_repaired(tmp_path: Path, prefix_length: int) -> None:
    current = machine(tmp_path)
    current.start()
    current.layout.binding_pending.write_bytes(publisher.BINDING_BYTES[:prefix_length])
    current.layout.binding_pending.chmod(0o600)
    assert current.recover() == "PUBLIC_COMPLETE"


@pytest.mark.parametrize("payload", [b"x", b"{}\n", publisher.BINDING_BYTES + b"x"])
def test_divergent_or_overlong_pending_conflicts(tmp_path: Path, payload: bytes) -> None:
    current = machine(tmp_path)
    current.start()
    current.layout.binding_pending.write_bytes(payload)
    current.layout.binding_pending.chmod(0o600)
    with pytest.raises(publisher.BindingPublisherError, match="conflict"):
        current.recover()


def test_committed_state_deletion_never_reopens_attempt(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.start()
    current.recover()
    current.layout.receipt_final.unlink()
    with pytest.raises(publisher.BindingPublisherError):
        current.recover()
    with pytest.raises(publisher.BindingPublisherError, match="collision"):
        current.start()


def test_predecessor_tamper_fails_before_uncommitted_output(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.start()
    current.recover()
    state010 = current.layout.state_final("010")
    value = publisher.parse_canonical(state010.read_bytes())
    value["predecessor_sha256"] = "0" * 64  # type: ignore[index]
    state010.write_bytes(publisher.canonical_json(value))
    state010.chmod(0o600)
    with pytest.raises(publisher.BindingPublisherError, match="predecessor"):
        current.recover()


def test_alternate_state_spelling_is_not_part_of_layout(tmp_path: Path) -> None:
    current = machine(tmp_path)
    expected = {path.name for path in current.layout.all_paths()}
    assert "pmo1-phase-b-binding-v1.state-0.json" not in expected
    assert ".pmo1-phase-b-binding-v1.state-000.pending.json" not in expected
    assert len(expected) == 18


def test_production_paths_are_exact_literals() -> None:
    layout_value = publisher.PRODUCTION_LAYOUT
    assert layout_value.state_identifier("000") == (
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
        "pmo1-phase-b-binding-v1.state-000.json"
    )
    assert str(layout_value.state_final("000")) == (
        "${PROJECT_ROOT}"
        "pilot_project_owner_personal_fund/pmo1-phase-b-binding-v1.state-000.json"
    )


def test_every_success_edge_serializes_exact_v17_relative_predecessor(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.start()
    current.recover()
    for ordinal, predecessor in (("010", "000"), ("020", "010"), ("030", "020"), ("040", "030")):
        value = publisher.parse_canonical(current.layout.state_final(ordinal).read_bytes())
        assert value["predecessor_path"] == current.layout.state_identifier(predecessor)  # type: ignore[index]
        assert not str(value["predecessor_path"]).startswith("/")  # type: ignore[index]


@pytest.mark.parametrize("predecessor", ["000", "010", "020", "030"])
def test_every_failure_edge_serializes_exact_v17_relative_predecessor(tmp_path: Path, predecessor: str) -> None:
    current = machine(tmp_path)
    current.start()
    while current._read_states()[-1][0] != predecessor:
        states = current._read_states()
        highest = states[-1][0]
        if highest == "000":
            current.fs.ensure_pending(current.layout.binding_pending, publisher.BINDING_BYTES, 0o600, "binding")
            state010 = current._state_raw("010", {
                "binding_pending_bytes": len(publisher.BINDING_BYTES),
                "binding_pending_sha256": publisher.BINDING_SHA256,
            }, ("000", states[-1][1]))
            current._publish_state("010", state010)
        elif highest == "010":
            current.fs.promote(current.layout.binding_pending, current.layout.binding_final, publisher.BINDING_BYTES, 0o600, "binding")
            state020 = current._state_raw("020", {
                "binding_bytes": len(publisher.BINDING_BYTES), "binding_sha256": publisher.BINDING_SHA256,
            }, ("010", states[-1][1]))
            current._publish_state("020", state020)
        elif highest == "020":
            receipt = publisher.canonical_json(publisher.success_receipt(identity()))
            current.fs.ensure_pending(current.layout.receipt_pending, receipt, 0o644, "receipt")
            state030 = current._state_raw("030", {
                "public_receipt_pending_bytes": len(receipt),
                "public_receipt_pending_sha256": publisher.sha256(receipt),
            }, ("020", states[-1][1]), publisher.success_receipt(identity()))
            current._publish_state("030", state030)
    current.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),))
    value = publisher.parse_canonical(current.layout.state_final("900").read_bytes())
    assert value["predecessor_path"] == current.layout.state_identifier(predecessor)  # type: ignore[index]


@pytest.mark.parametrize(
    "alternate",
    [
        "${PROJECT_ROOT}",
        "./services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-v1.state-000.json",
        "services/api/../api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-v1.state-000.json",
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund//pmo1-phase-b-binding-v1.state-000.json",
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-v1.state-0.json",
    ],
)
def test_predecessor_rejects_absolute_dot_and_alternate_spellings(tmp_path: Path, alternate: str) -> None:
    current = machine(tmp_path)
    state000 = current.start()
    value = publisher.state_value(
        "010", identity(),
        {"binding_pending_bytes": len(publisher.BINDING_BYTES), "binding_pending_sha256": publisher.BINDING_SHA256},
        alternate, publisher.sha256(state000), None,
    )
    with pytest.raises(publisher.BindingPublisherError, match="predecessor"):
        publisher.validate_state(
            value, ordinal="010", identity=identity(),
            predecessor_path=current.layout.state_identifier("000"), predecessor_raw=state000,
        )
    with pytest.raises(publisher.BindingPublisherError, match="literal"):
        publisher.validate_state(
            value, ordinal="010", identity=identity(),
            predecessor_path=alternate, predecessor_raw=state000,
        )


def test_terminal_receipts_reject_recursive_unknown_keys() -> None:
    success = publisher.success_receipt(identity())
    success["runtime_provenance_hashes"] = {**publisher.RUNTIME_PROVENANCE_HASHES, "extra": "0" * 64}
    with pytest.raises(publisher.BindingPublisherError):
        publisher.validate_success(success, identity())
    failure = publisher.failure_receipt(identity(), "RUNTIME_MISMATCH", "PROVENANCE")
    failure["authority"] = {**publisher.AUTHORITY, "extra": False}
    with pytest.raises(publisher.BindingPublisherError):
        publisher.validate_failure(failure, identity())


@pytest.mark.parametrize(
    "point",
    [
        "after_state_000_create", "after_state_000_write", "after_state_000_fsync",
        "after_state_000_parent_fsync", "after_state_000_link",
    ],
)
def test_state000_fault_boundaries_are_recoverable_without_double_attempt(tmp_path: Path, point: str) -> None:
    def fault(observed: str) -> None:
        if observed == point:
            raise publisher.PublicationFault(point)

    current = machine(tmp_path, fault)
    with pytest.raises(publisher.PublicationFault):
        current.start()
    clean = machine(tmp_path)
    if clean.fs.exists(clean.layout.state_final("000")):
        assert clean.recover() == "PUBLIC_COMPLETE"
    else:
        clean.start()
        assert clean.recover() == "PUBLIC_COMPLETE"


@pytest.mark.parametrize("label", ["binding", "state_010", "state_020", "receipt", "state_030", "state_040"])
@pytest.mark.parametrize("boundary", ["create", "write", "fsync", "parent_fsync", "link", "final_parent_fsync", "unlink", "pending_parent_fsync"])
def test_post_consumption_publication_boundaries_recover(tmp_path: Path, label: str, boundary: str) -> None:
    point = f"after_{label}_{boundary}"
    fired = False

    def fault(observed: str) -> None:
        nonlocal fired
        if observed == point and not fired:
            fired = True
            raise publisher.PublicationFault(point)

    current = machine(tmp_path, fault)
    current.start()
    try:
        current.recover()
    except publisher.PublicationFault:
        pass
    if not fired:
        pytest.skip("boundary is not applicable to this publication operation")
    assert machine(tmp_path).recover() == "PUBLIC_COMPLETE"


@pytest.mark.parametrize("label", ["failure", "state_900"])
@pytest.mark.parametrize("boundary", ["create", "write", "fsync", "parent_fsync", "link", "final_parent_fsync", "unlink", "pending_parent_fsync"])
def test_failure_publication_boundaries_recover_to_state900(tmp_path: Path, label: str, boundary: str) -> None:
    point = f"after_{label}_{boundary}"
    fired = False

    def fault(observed: str) -> None:
        nonlocal fired
        if observed == point and not fired:
            fired = True
            raise publisher.PublicationFault(point)

    current = machine(tmp_path, fault)
    current.start()
    try:
        current.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),))
    except publisher.PublicationFault:
        pass
    if not fired:
        pytest.skip("boundary is not applicable to this publication operation")
    assert machine(tmp_path).recover() == "PUBLIC_FAILED"


LEGAL_FAILURE_PAIRS = tuple(
    (error_class, stage)
    for error_class in publisher.ERROR_CLASSES
    for stage in publisher.STAGES
    if (
        (error_class == "PUBLICATION_FAILURE" and stage in publisher.PUBLICATION_FAILURE_STAGES)
        or (error_class != "PUBLICATION_FAILURE" and publisher.CLASS_STAGE[error_class] == stage)
    )
)
LEGAL_FAILURE_BYTES = tuple(
    publisher.canonical_json(publisher.failure_receipt(identity(), error_class, stage))
    for error_class, stage in LEGAL_FAILURE_PAIRS
)


def _shortest_unique_failure_prefix(candidate: bytes) -> bytes:
    for length in range(1, len(candidate)):
        prefix = candidate[:length]
        if tuple(item for item in LEGAL_FAILURE_BYTES if item.startswith(prefix)) == (candidate,):
            return prefix
    raise AssertionError("legal failure receipt has no unique proper prefix")


AMBIGUOUS_FAILURE_PREFIXES = tuple(dict.fromkeys(
    prefix
    for candidate in LEGAL_FAILURE_BYTES
    for prefix in (_shortest_unique_failure_prefix(candidate)[:-1],)
    if prefix and sum(item.startswith(prefix) for item in LEGAL_FAILURE_BYTES) > 1
))


def _write_artifact(path: Path, raw: bytes, mode: int = 0o644) -> None:
    path.write_bytes(raw)
    path.chmod(mode)


@pytest.mark.parametrize("candidate", LEGAL_FAILURE_BYTES)
def test_unique_failure_prefix_returns_candidate_and_recovers_exact_receipt(
    tmp_path: Path, candidate: bytes,
) -> None:
    current = machine(tmp_path)
    current.start()
    prefix = _shortest_unique_failure_prefix(candidate)
    _write_artifact(current.layout.failure_pending, prefix)
    states = current._read_states()
    assert current._validate_failure_residue(states) == (candidate,)
    assert current.recover() == "PUBLIC_FAILED"
    assert current.layout.failure_final.read_bytes() == candidate


@pytest.mark.parametrize("pair", LEGAL_FAILURE_PAIRS)
def test_forced_short_failure_write_recovers_every_legal_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pair: tuple[str, str],
) -> None:
    current = machine(tmp_path)
    current.start()
    candidate = publisher.canonical_json(publisher.failure_receipt(identity(), *pair))
    write_limit = len(_shortest_unique_failure_prefix(candidate))
    real_write = publisher.os.write

    def short_write(descriptor: int, raw: bytes) -> int:
        return real_write(descriptor, raw[:write_limit])

    fired = False

    def fault(point: str) -> None:
        nonlocal fired
        if point == "after_failure_write" and not fired:
            fired = True
            raise publisher.PublicationFault(point)

    current.fs.fault = fault
    monkeypatch.setattr(publisher.os, "write", short_write)
    with pytest.raises(publisher.PublicationFault):
        current.publish_failure((pair,))
    assert fired
    assert current.layout.failure_pending.read_bytes() == _shortest_unique_failure_prefix(candidate)
    assert machine(tmp_path).recover() == "PUBLIC_FAILED"
    assert current.layout.failure_final.read_bytes() == candidate


@pytest.mark.parametrize("prefix", AMBIGUOUS_FAILURE_PREFIXES)
def test_ambiguous_nonempty_failure_prefix_fails_closed(tmp_path: Path, prefix: bytes) -> None:
    current = machine(tmp_path)
    current.start()
    _write_artifact(current.layout.failure_pending, prefix)
    with pytest.raises(publisher.BindingPublisherError, match="conflict: prefix is ambiguous"):
        current.recover()


def test_empty_failure_prefix_uses_exact_recovery_failure(tmp_path: Path) -> None:
    current = machine(tmp_path)
    current.start()
    _write_artifact(current.layout.failure_pending, b"")
    assert current.recover() == "PUBLIC_FAILED"
    expected = publisher.canonical_json(
        publisher.failure_receipt(identity(), "PUBLICATION_FAILURE", "RECOVERY")
    )
    assert current.layout.failure_final.read_bytes() == expected


@pytest.mark.parametrize("candidate", LEGAL_FAILURE_BYTES)
def test_complete_failure_pending_recovers_every_legal_receipt(tmp_path: Path, candidate: bytes) -> None:
    current = machine(tmp_path)
    current.start()
    _write_artifact(current.layout.failure_pending, candidate)
    assert current.recover() == "PUBLIC_FAILED"
    assert current.layout.failure_final.read_bytes() == candidate


@pytest.mark.parametrize("candidate", LEGAL_FAILURE_BYTES)
def test_matching_pending_and_final_failure_receipts_recover(tmp_path: Path, candidate: bytes) -> None:
    current = machine(tmp_path)
    current.start()
    _write_artifact(current.layout.failure_pending, candidate)
    _write_artifact(current.layout.failure_final, candidate)
    assert current.recover() == "PUBLIC_FAILED"
    assert not current.layout.failure_pending.exists()
    assert current.layout.failure_final.read_bytes() == candidate


@pytest.mark.parametrize(
    ("pending", "final"),
    tuple(
        (pending, final)
        for pending in LEGAL_FAILURE_BYTES
        for final in LEGAL_FAILURE_BYTES
        if pending != final
    ),
)
def test_divergent_pending_and_final_failure_receipts_fail_closed(
    tmp_path: Path, pending: bytes, final: bytes,
) -> None:
    current = machine(tmp_path)
    current.start()
    _write_artifact(current.layout.failure_pending, pending)
    _write_artifact(current.layout.failure_final, final)
    with pytest.raises(publisher.BindingPublisherError, match="topology differ"):
        current.recover()


@pytest.mark.parametrize("candidate", LEGAL_FAILURE_BYTES)
def test_unique_partial_pending_cannot_coexist_with_final(tmp_path: Path, candidate: bytes) -> None:
    current = machine(tmp_path)
    current.start()
    _write_artifact(current.layout.failure_pending, _shortest_unique_failure_prefix(candidate))
    _write_artifact(current.layout.failure_final, candidate)
    with pytest.raises(publisher.BindingPublisherError, match="topology differ"):
        current.recover()


BOUNDARY_LABELS = (
    "state_000", "binding", "state_010", "state_020", "receipt",
    "state_030", "state_040", "failure", "state_900",
)
PARENT_BOUNDARIES = (
    "create", "write", "fsync", "parent_fsync", "link",
    "final_parent_fsync", "unlink", "pending_parent_fsync",
)


def _label_parent(current: publisher.BindingPublisher, label: str) -> Path:
    if label.startswith("state_"):
        return current.layout.state_root
    if label == "binding":
        return current.layout.binding_final.parent
    return current.layout.receipt_final.parent


@pytest.mark.parametrize("label", BOUNDARY_LABELS)
@pytest.mark.parametrize("boundary", PARENT_BOUNDARIES)
def test_parent_rename_replacement_is_detected_at_every_publication_boundary(
    tmp_path: Path, label: str, boundary: str,
) -> None:
    point = f"before_{label}_{boundary}"
    fired = False
    renamed: Path | None = None

    def fault(observed: str) -> None:
        nonlocal fired, renamed
        if observed != point or fired:
            return
        fired = True
        parent = _label_parent(current, label)
        renamed = parent.with_name(parent.name + "-renamed")
        parent.rename(renamed)
        parent.mkdir(mode=0o700)

    current = machine(tmp_path, fault)
    operation = current.publish_failure if label in {"failure", "state_900"} else current.recover
    if label != "state_000":
        current.start()
    with pytest.raises(publisher.BindingPublisherError, match="parent|directory|identity|pathname"):
        if label == "state_000":
            current.start()
        elif label in {"failure", "state_900"}:
            operation((("RUNTIME_MISMATCH", "PROVENANCE"),))
        else:
            operation()
    if not fired:
        pytest.skip("boundary is not applicable to this publication operation")
    assert renamed is not None
    if boundary == "link":
        final_name = {
            "binding": current.layout.binding_final.name,
            "receipt": current.layout.receipt_final.name,
            "failure": current.layout.failure_final.name,
        }.get(label, f"pmo1-phase-b-binding-v1.{label.replace('_', '-')}.json")
        assert not (renamed / final_name).exists()


def test_cross_parent_substitution_is_rejected_before_link(tmp_path: Path) -> None:
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    pending = left / ".value.pending"
    final = right / "value"
    fs = publisher.DescriptorFS()
    fs.bind_paths((pending, final))
    fs.ensure_pending(pending, b"value\n", 0o600, "cross")
    with pytest.raises(publisher.BindingPublisherError, match="cross-parent"):
        fs.promote(pending, final, b"value\n", 0o600, "cross")
    assert not final.exists()


PENDING_IDS = ("state000", "state010", "state020", "state030", "state040", "state900", "binding", "receipt", "failure")
RESIDUE_MUTATIONS = ("divergent", "overlong", "wrong_mode", "alternate_canonical")


def _pending_path(current: publisher.BindingPublisher, pending_id: str) -> Path:
    if pending_id.startswith("state"):
        return current.layout.state_pending(pending_id.removeprefix("state"))
    return getattr(current.layout, f"{pending_id}_pending")


def _terminal_expected(current: publisher.BindingPublisher, pending_id: str, failed: bool) -> tuple[bytes, int] | None:
    if pending_id.startswith("state"):
        ordinal = pending_id.removeprefix("state")
        final = current.layout.state_final(ordinal)
        return (final.read_bytes(), 0o600) if final.exists() else None
    if pending_id == "binding":
        return publisher.BINDING_BYTES, 0o600
    if pending_id == "receipt":
        return (current.layout.receipt_final.read_bytes(), 0o644) if current.layout.receipt_final.exists() else None
    if pending_id == "failure":
        return (current.layout.failure_final.read_bytes(), 0o644) if failed else None
    raise AssertionError(pending_id)


def _inject_residue(path: Path, contract: tuple[bytes, int] | None, mutation: str) -> None:
    expected, mode = contract if contract is not None else (b"", 0o600)
    if mutation == "divergent":
        raw, observed_mode = b"divergent\n", mode
    elif mutation == "overlong":
        raw, observed_mode = expected + b"x", mode
    elif mutation == "wrong_mode":
        raw, observed_mode = expected[: max(0, len(expected) // 2)], 0o644 if mode == 0o600 else 0o600
    else:
        raw, observed_mode = publisher.canonical_json({"alternate": True}), mode
    path.write_bytes(raw)
    path.chmod(observed_mode)


@pytest.mark.parametrize("pending_id", PENDING_IDS)
@pytest.mark.parametrize("mutation", RESIDUE_MUTATIONS)
def test_state040_rejects_every_invalid_governed_pending_residue(
    tmp_path: Path, pending_id: str, mutation: str,
) -> None:
    current = machine(tmp_path)
    current.start()
    assert current.recover() == "PUBLIC_COMPLETE"
    contract = _terminal_expected(current, pending_id, False)
    _inject_residue(_pending_path(current, pending_id), contract, mutation)
    with pytest.raises(publisher.BindingPublisherError):
        current.recover()


@pytest.mark.parametrize("pending_id", PENDING_IDS)
@pytest.mark.parametrize("mutation", RESIDUE_MUTATIONS)
def test_state900_rejects_every_invalid_governed_pending_residue(
    tmp_path: Path, pending_id: str, mutation: str,
) -> None:
    current = machine(tmp_path)
    current.start()
    assert current.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),)) == "PUBLIC_FAILED"
    contract = _terminal_expected(current, pending_id, True)
    _inject_residue(_pending_path(current, pending_id), contract, mutation)
    with pytest.raises(publisher.BindingPublisherError):
        current.recover()


ALLOWED_TERMINAL_PREFIX_CASES = (
    *((False, item) for item in ("state000", "state010", "state020", "state030", "state040", "binding", "receipt")),
    *((True, item) for item in ("state000", "state900", "binding", "failure")),
)


@pytest.mark.parametrize("failed,pending_id", ALLOWED_TERMINAL_PREFIX_CASES)
def test_terminal_recovery_accepts_only_exact_contract_prefix_residue(
    tmp_path: Path, pending_id: str, failed: bool,
) -> None:
    current = machine(tmp_path)
    current.start()
    if failed:
        current.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),))
    else:
        current.recover()
    contract = _terminal_expected(current, pending_id, failed)
    assert contract is not None
    expected, mode = contract
    path = _pending_path(current, pending_id)
    path.write_bytes(expected[: len(expected) // 2])
    path.chmod(mode)
    assert current.recover() == ("PUBLIC_FAILED" if failed else "PUBLIC_COMPLETE")


FINAL_MUTATIONS = ("canonical_opposite", "divergent", "wrong_mode", "symlink", "deleted", "extra_final")


def _replace_with_symlink(path: Path, target: Path) -> None:
    path.unlink(missing_ok=True)
    path.symlink_to(target)


@pytest.mark.parametrize("mutation", FINAL_MUTATIONS)
def test_state040_final_artifact_presence_absence_matrix(tmp_path: Path, mutation: str) -> None:
    current = machine(tmp_path)
    current.start()
    assert current.recover() == "PUBLIC_COMPLETE"
    if mutation == "canonical_opposite":
        raw = publisher.canonical_json(
            publisher.failure_receipt(identity(), "RUNTIME_MISMATCH", "PROVENANCE")
        )
        current.layout.failure_final.write_bytes(raw)
        current.layout.failure_final.chmod(0o644)
    elif mutation == "divergent":
        current.layout.failure_final.write_bytes(b"divergent\n")
        current.layout.failure_final.chmod(0o644)
    elif mutation == "wrong_mode":
        current.layout.failure_final.write_bytes(b"failure\n")
        current.layout.failure_final.chmod(0o600)
    elif mutation == "symlink":
        _replace_with_symlink(current.layout.failure_final, current.layout.receipt_final)
    elif mutation == "deleted":
        current.layout.receipt_final.unlink()
    else:
        state030 = current.layout.state_final("030").read_bytes()
        failure_value = publisher.state_value(
            "900", identity(),
            {
                "failure_receipt_bytes": 1,
                "failure_receipt_sha256": publisher.sha256(b"x"),
            },
            current.layout.state_identifier("030"), publisher.sha256(state030),
            publisher.failure_receipt(identity(), "RUNTIME_MISMATCH", "PROVENANCE"),
        )
        current.layout.state_final("900").write_bytes(publisher.canonical_json(failure_value))
        current.layout.state_final("900").chmod(0o600)
    with pytest.raises(publisher.BindingPublisherError):
        current.recover()


@pytest.mark.parametrize("mutation", FINAL_MUTATIONS)
def test_state900_final_artifact_presence_absence_matrix(tmp_path: Path, mutation: str) -> None:
    current = machine(tmp_path)
    state000 = current.start()
    assert current.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),)) == "PUBLIC_FAILED"
    if mutation == "canonical_opposite":
        current.layout.receipt_final.write_bytes(publisher.canonical_json(publisher.success_receipt(identity())))
        current.layout.receipt_final.chmod(0o644)
    elif mutation == "divergent":
        current.layout.receipt_final.write_bytes(b"divergent\n")
        current.layout.receipt_final.chmod(0o644)
    elif mutation == "wrong_mode":
        current.layout.receipt_final.write_bytes(b"receipt\n")
        current.layout.receipt_final.chmod(0o600)
    elif mutation == "symlink":
        _replace_with_symlink(current.layout.receipt_final, current.layout.failure_final)
    elif mutation == "deleted":
        current.layout.failure_final.unlink()
    else:
        state010 = current._state_raw("010", {
            "binding_pending_bytes": len(publisher.BINDING_BYTES),
            "binding_pending_sha256": publisher.BINDING_SHA256,
        }, ("000", state000))
        current.layout.state_final("010").write_bytes(state010)
        current.layout.state_final("010").chmod(0o600)
        current.layout.binding_final.write_bytes(publisher.BINDING_BYTES)
        current.layout.binding_final.chmod(0o600)
    with pytest.raises(publisher.BindingPublisherError):
        current.recover()


REQUIRED_FINAL_CASES = (
    ("success", "state"), ("success", "binding"), ("success", "receipt"),
    ("failure", "state"), ("failure", "receipt"),
)


@pytest.mark.parametrize("terminal,path_kind", REQUIRED_FINAL_CASES)
def test_required_terminal_finals_reject_divergent_wrong_mode_symlink_and_deletion(
    tmp_path: Path, terminal: str, path_kind: str,
) -> None:
    current = machine(tmp_path)
    current.start()
    if terminal == "success":
        current.recover()
        paths = {
            "state": current.layout.state_final("000"),
            "binding": current.layout.binding_final,
            "receipt": current.layout.receipt_final,
        }
    else:
        current.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),))
        paths = {
            "state": current.layout.state_final("000"),
            "receipt": current.layout.failure_final,
        }
    path = paths[path_kind]
    original = path.read_bytes()
    original_mode = path.stat().st_mode & 0o777
    for mutation in ("divergent", "wrong_mode", "symlink", "deleted"):
        if path.exists() or path.is_symlink():
            path.unlink()
        if mutation == "divergent":
            path.write_bytes(original + b"x")
            path.chmod(original_mode)
        elif mutation == "wrong_mode":
            path.write_bytes(original)
            path.chmod(0o644 if original_mode == 0o600 else 0o600)
        elif mutation == "symlink":
            path.symlink_to(current.layout.state_root)
        with pytest.raises((publisher.BindingPublisherError, OSError)):
            current.recover()
        if path.exists() or path.is_symlink():
            path.unlink()
        path.write_bytes(original)
        path.chmod(original_mode)


NONTERMINAL_ORDINALS = ("FRESH", "000", "010", "020", "030")
GOVERNED_ARTIFACT_IDS = (
    *(f"state_{ordinal}_final" for ordinal in publisher.STATE_NAMES),
    *(f"state_{ordinal}_pending" for ordinal in publisher.STATE_NAMES),
    "binding_pending", "binding_final", "receipt_pending", "receipt_final",
    "failure_pending", "failure_final",
)
TOPOLOGY_MUTATIONS = ("divergent", "alternate", "wrong_mode", "symlink")


def _artifact_path(current: publisher.BindingPublisher, artifact_id: str) -> Path:
    if artifact_id.startswith("state_"):
        _prefix, ordinal, kind = artifact_id.split("_")
        return current.layout.state_final(ordinal) if kind == "final" else current.layout.state_pending(ordinal)
    return getattr(current.layout, artifact_id)


def _advance_exact_ordinal(current: publisher.BindingPublisher, ordinal: str) -> None:
    if ordinal == "FRESH":
        return
    current.start()
    if ordinal == "000":
        return
    states = current._read_states()
    current.fs.ensure_pending(current.layout.binding_pending, publisher.BINDING_BYTES, 0o600, "binding")
    state010 = current._state_raw("010", {
        "binding_pending_bytes": len(publisher.BINDING_BYTES),
        "binding_pending_sha256": publisher.BINDING_SHA256,
    }, ("000", states[-1][1]))
    current._publish_state("010", state010)
    if ordinal == "010":
        return
    current.fs.promote(current.layout.binding_pending, current.layout.binding_final, publisher.BINDING_BYTES, 0o600, "binding")
    states = current._read_states()
    state020 = current._state_raw("020", {
        "binding_bytes": len(publisher.BINDING_BYTES), "binding_sha256": publisher.BINDING_SHA256,
    }, ("010", states[-1][1]))
    current._publish_state("020", state020)
    if ordinal == "020":
        return
    receipt = publisher.canonical_json(publisher.success_receipt(identity()))
    current.fs.ensure_pending(current.layout.receipt_pending, receipt, 0o644, "receipt")
    states = current._read_states()
    state030 = current._state_raw("030", {
        "public_receipt_pending_bytes": len(receipt),
        "public_receipt_pending_sha256": publisher.sha256(receipt),
    }, ("020", states[-1][1]), publisher.success_receipt(identity()))
    current._publish_state("030", state030)


def _canonical_artifacts(root: Path) -> tuple[dict[str, bytes], dict[str, int]]:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    success_root = root / "success-reference"
    success_root.mkdir(mode=0o700)
    success = machine(success_root)
    _advance_exact_ordinal(success, "030")
    success.recover()
    failure_root = root / "failure-reference"
    failure_root.mkdir(mode=0o700)
    failure = machine(failure_root)
    failure.start()
    failure.publish_failure((("RUNTIME_MISMATCH", "PROVENANCE"),))
    raw: dict[str, bytes] = {}
    modes: dict[str, int] = {}
    for artifact_id in GOVERNED_ARTIFACT_IDS:
        success_path = _artifact_path(success, artifact_id)
        failure_path = _artifact_path(failure, artifact_id)
        source = success_path if success_path.exists() else failure_path
        if source.exists():
            raw[artifact_id] = source.read_bytes()
            modes[artifact_id] = source.stat().st_mode & 0o777
    raw["binding_pending"] = publisher.BINDING_BYTES
    modes["binding_pending"] = 0o600
    raw["receipt_pending"] = publisher.canonical_json(publisher.success_receipt(identity()))
    modes["receipt_pending"] = 0o644
    raw["failure_pending"] = failure.layout.failure_final.read_bytes()
    modes["failure_pending"] = 0o644
    for ordinal in publisher.STATE_NAMES:
        final_id, pending_id = f"state_{ordinal}_final", f"state_{ordinal}_pending"
        if final_id in raw:
            raw[pending_id] = raw[final_id]
            modes[pending_id] = 0o600
    return raw, modes


REACHABLE_SINGLE_ARTIFACTS = {
    "FRESH": {"state_000_final", "state_000_pending"},
    "000": {"state_000_final", "state_000_pending", "binding_pending", "failure_pending", "failure_final"},
    "010": {
        "state_000_final", "state_010_final", "state_000_pending", "state_010_pending",
        "binding_pending", "binding_final", "failure_pending", "failure_final",
    },
    "020": {
        "state_000_final", "state_010_final", "state_020_final",
        "state_000_pending", "state_010_pending", "state_020_pending",
        "binding_final", "receipt_pending", "failure_pending", "failure_final",
    },
    "030": {
        "state_000_final", "state_010_final", "state_020_final", "state_030_final",
        "state_000_pending", "state_010_pending", "state_020_pending", "state_030_pending",
        "binding_final", "receipt_pending", "receipt_final", "failure_pending", "failure_final",
    },
}


@pytest.mark.parametrize("ordinal", NONTERMINAL_ORDINALS)
@pytest.mark.parametrize("artifact_id", GOVERNED_ARTIFACT_IDS)
def test_full_ordinal_by_artifact_canonical_presence_matrix(
    tmp_path: Path, ordinal: str, artifact_id: str,
) -> None:
    canonical, modes = _canonical_artifacts(tmp_path / "reference")
    current = machine(tmp_path / "subject")
    _advance_exact_ordinal(current, ordinal)
    path = _artifact_path(current, artifact_id)
    if not path.exists():
        path.write_bytes(canonical[artifact_id])
        path.chmod(modes[artifact_id])
    if artifact_id in REACHABLE_SINGLE_ARTIFACTS[ordinal]:
        current.recover()
    else:
        with pytest.raises((publisher.BindingPublisherError, OSError)):
            current.recover()


@pytest.mark.parametrize("ordinal", NONTERMINAL_ORDINALS)
@pytest.mark.parametrize("artifact_id", GOVERNED_ARTIFACT_IDS)
@pytest.mark.parametrize("mutation", TOPOLOGY_MUTATIONS)
def test_full_ordinal_by_artifact_invalid_mutation_matrix(
    tmp_path: Path, ordinal: str, artifact_id: str, mutation: str,
) -> None:
    canonical, modes = _canonical_artifacts(tmp_path / "reference")
    current = machine(tmp_path / "subject")
    _advance_exact_ordinal(current, ordinal)
    path = _artifact_path(current, artifact_id)
    path.unlink(missing_ok=True)
    expected = canonical[artifact_id]
    mode = modes[artifact_id]
    if mutation == "divergent":
        path.write_bytes(expected + b"x")
        path.chmod(mode)
    elif mutation == "alternate":
        path.write_bytes(publisher.canonical_json({"alternate": artifact_id}))
        path.chmod(mode)
    elif mutation == "wrong_mode":
        path.write_bytes(expected)
        path.chmod(0o644 if mode == 0o600 else 0o600)
    else:
        path.symlink_to(current.layout.state_root)
    with pytest.raises((publisher.BindingPublisherError, OSError)):
        current.recover()


@pytest.mark.parametrize("ordinal", ("010", "020", "030"))
def test_nonterminal_required_final_deletion_is_predecessor_inconsistent(tmp_path: Path, ordinal: str) -> None:
    current = machine(tmp_path)
    _advance_exact_ordinal(current, ordinal)
    current.layout.state_final("000").unlink()
    with pytest.raises(publisher.BindingPublisherError):
        current.recover()
