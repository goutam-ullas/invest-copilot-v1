from __future__ import annotations

import inspect
import json

import pytest

import scripts.activate_authenticated_wheel_prerun_hash_only_v6 as activation
from scripts.run_authenticated_wheel_prerun_inventory_v6 import OwnedOutputRoot, ProvisioningError


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


class GovernanceReader:
    def __init__(self, review):
        self.review = review
        self.paths = []

    def read(self, path, expected_sha256=None):
        self.paths.append((path, expected_sha256))
        if path == activation.IMPLEMENTATION_REVIEW_PATH:
            return canonical(self.review)
        return b"bound"


def clean_review(source_sha256):
    return {
        "artifact": "fund_authenticated_wheel_inventory_prerun_hash_only_v6_implementation_independent_review",
        "owner_acceptance": {
            "path": activation.OWNER_ACCEPTANCE_PATH,
            "sha256": activation.OWNER_ACCEPTANCE_SHA256,
        },
        "reviewed_files": {
            activation.ACTIVATION_PATH: source_sha256,
            activation.ACTIVATION_TEST_PATH: activation.ACTIVATION_TEST_SHA256,
            activation.HARNESS_PATH: activation.HARNESS_SHA256,
            activation.HARNESS_TEST_PATH: activation.HARNESS_TEST_SHA256,
        },
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    }


def install_clean_gate(monkeypatch, events):
    source_sha256 = "a" * 64
    governance = GovernanceReader(clean_review(source_sha256))
    monkeypatch.setattr(activation, "_current_source_sha256", lambda: source_sha256)
    monkeypatch.setattr(activation, "ExactBindingReader", lambda: governance)
    monkeypatch.setattr(
        activation,
        "OsAnchoredProvisioner",
        lambda: events.append("construct_provisioner") or type(
            "Provisioner",
            (),
            {"provision": lambda self: events.append("provision") or OwnedOutputRoot(99, True, True)},
        )(),
    )
    monkeypatch.setattr(activation, "OsExactExecutableReader", lambda: events.append("construct_reader") or object())
    monkeypatch.setattr(activation, "OsOwnedRootDurableFacade", lambda root: events.append("construct_durable") or object())
    monkeypatch.setattr(
        activation,
        "execute_hash_only_once",
        lambda binding, reader, durable: events.append("execute") or (b"evidence", b"receipt"),
    )
    monkeypatch.setattr(activation.os, "close", lambda descriptor: events.append(("close", descriptor)))
    return governance


def test_clean_exact_gate_precedes_provision_and_target_capabilities(monkeypatch):
    events = []
    governance = install_clean_gate(monkeypatch, events)
    assert activation.activate_once() == (b"evidence", b"receipt")
    assert governance.paths[-1][0] == activation.IMPLEMENTATION_REVIEW_PATH
    assert events == [
        "construct_provisioner",
        "provision",
        "construct_reader",
        "construct_durable",
        "execute",
        ("close", 99),
    ]


@pytest.mark.parametrize("mutation", [
    lambda value: value.update(verdict="fail"),
    lambda value: value["severity_counts"].update(P1=1),
    lambda value: value["reviewed_files"].update({activation.HARNESS_PATH: "b" * 64}),
    lambda value: value["owner_acceptance"].update(sha256="c" * 64),
])
def test_bad_review_fails_before_provisioner(monkeypatch, mutation):
    source_sha256 = "a" * 64
    review = clean_review(source_sha256)
    mutation(review)
    monkeypatch.setattr(activation, "_current_source_sha256", lambda: source_sha256)
    monkeypatch.setattr(activation, "ExactBindingReader", lambda: GovernanceReader(review))
    monkeypatch.setattr(activation, "OsAnchoredProvisioner", lambda: pytest.fail("provisioner constructed"))
    with pytest.raises(activation.ActivationReviewError):
        activation.activate_once()


def test_provision_failure_never_constructs_target_reader(monkeypatch):
    events = []
    governance = GovernanceReader(clean_review("a" * 64))
    monkeypatch.setattr(activation, "_current_source_sha256", lambda: "a" * 64)
    monkeypatch.setattr(activation, "ExactBindingReader", lambda: governance)
    monkeypatch.setattr(
        activation,
        "OsAnchoredProvisioner",
        lambda: type("Provisioner", (), {"provision": lambda self: (_ for _ in ()).throw(ProvisioningError("synthetic"))})(),
    )
    monkeypatch.setattr(activation, "OsExactExecutableReader", lambda: events.append("reader"))
    with pytest.raises(ProvisioningError):
        activation.activate_once()
    assert events == []


def test_activation_has_no_caller_controlled_surface():
    assert not inspect.signature(activation.activate_once).parameters
    assert not inspect.signature(activation.main).parameters
    source = open(activation.__file__, encoding="ascii").read()
    assert "subprocess" not in source
    assert "RuntimeExecutor" not in source
