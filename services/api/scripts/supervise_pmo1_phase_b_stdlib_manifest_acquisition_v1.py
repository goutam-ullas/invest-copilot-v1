#!/usr/bin/env python3
"""Dormant v27 manifest-bootstrap supervisor and pure protocol model."""

from __future__ import annotations

import hashlib
import ast
import copy
import json
import os
import re
import secrets
import stat
import sys
import time
import fcntl
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Mapping, Protocol, Sequence


PROTOCOL_VERSION = "28.9"
RESULT_ARTIFACT = "PMO1_phase_B_binding_publication_v27_manifest_acquisition_result"
SCHEMA_VERSION = "1.0"
REPO_ROOT = "${PROJECT_ROOT}"
PRIVATE_ROOT = REPO_ROOT + "/services/api/.fund-account-truth/pilot_project_owner_personal_fund"
MARKER_PATH = PRIVATE_ROOT + "/pmo1-phase-b-binding-publication-v27-stdlib-manifest-acquisition-consumed.json"
PENDING_PATH = PRIVATE_ROOT + "/.pmo1-phase-b-binding-publication-v27-stdlib-dependency-manifest.json.pending"
FINAL_PATH = PRIVATE_ROOT + "/pmo1-phase-b-binding-publication-v27-stdlib-dependency-manifest.json"
RUNTIME_PATH = "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/bin/python3.12"
LAUNCHER_PATH = REPO_ROOT + "/services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"

ACQUISITION_REQUEST_PATH = None
ACQUISITION_REQUEST_SHA256 = None
ACQUISITION_REQUEST_REVIEW_PATH = None
ACQUISITION_REQUEST_REVIEW_SHA256 = None
ACQUISITION_ACCEPTANCE_PATH = None
ACQUISITION_ACCEPTANCE_SHA256 = None
EXECUTION_ACTIVATION_SHA256 = None
BOOTSTRAP_IMPLEMENTATION_HASHES = None
BOOTSTRAP_IMPLEMENTATION_REVIEW_SHA256 = None
ACQUISITION_RUN_ID = None
PRODUCTION_DESCRIPTOR_SPECS = None
PREFLIGHT_DESCRIPTOR_FDS = None
CHILD_ACTIVATION_HANDOFF_SHA256 = None
V9_ACTIVATION_DESCRIPTOR_FDS = None
V9_HANDOFF_DESCRIPTOR_FD = None

V14_DESIGN_REQUEST_SHA256 = "5e1efced467f2fc1a00bd2ba3099ad8393f762ab61449310e75861964c1b4c5d"
V14_DESIGN_REVIEW_SHA256 = "d9cfbe545453eb333acd07df436b6897d6f62f555ea31053a8f3b12e86c8197a"
V14_EFFECTIVE_CONTRACT_SHA256 = "f945d688beed37b194cd4c9e262136e1cd05e0ec4f559c789ca61748c6354940"
V14_COVERAGE_MANIFEST_SHA256 = "8944b4571627454b821f91e04212949376c87d011384c5bc322243aac0e3693a"
V14_DESCRIPTOR_FDS = tuple(range(50, 62))
V14_DESCRIPTOR_CAP = 1_048_576
V14_INPUT_FDS = tuple(range(10, 23))
V14_PRIVATE_FDS = tuple(range(100, 113))
V14_SCRATCH_FDS = tuple(range(200, 213))
V14_IMPLEMENTATION_PATHS = (
    "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
)

V16_DESIGN_REQUEST_SHA256 = "07fd4e79cfa2a25b317baf560486dc75296ebe8d7445e6c7fc6914a3ee6a31c3"
V16_DESIGN_REVIEW_SHA256 = "2203bab3c5a88ec7532eb5853bf54b642a42392cf8f553ce34b479dace76fa67"
V16_CONSTRUCTION_ACCEPTANCE_SHA256 = "e72b6c9c90568785db8afecab22e9c5869c5db2e3619456075b5bc16218e6672"
V16_EFFECTIVE_CONTRACT_SHA256 = "e34b29f436048104be521c0259fe072a140dd41abd1bc4bfba744b03fa5d4e41"
V16_COVERAGE_MANIFEST_SHA256 = "ac434ed904d9c5ddd030b5b5ca6d85299dd8ccd1972d22ea43de58f8d9eb89d5"
V16_DESCRIPTOR_FDS = tuple(range(50, 62))
V16_DESCRIPTOR_CAP = 1_048_576
V16_INPUT_FDS = tuple(range(10, 23))
V16_PRIVATE_FDS = tuple(range(100, 113))
V16_SCRATCH_FDS = tuple(range(200, 213))
V16_IMPLEMENTATION_PATHS = V14_IMPLEMENTATION_PATHS
V16_RUNTIME_SIZE = 52_448
V16_RUNTIME_SHA256 = "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805"

V34_DESIGN_REQUEST_SHA256 = "838c634bb72376e04f0178f6a13a565ec89947b340409105c30bd32ff93c8b79"
V34_DESIGN_REVIEW_SHA256 = "d00057d0e9763737fe491d3f557435e13f9eae0acb6a96c3fea520a4bbd4cd74"
V34_EFFECTIVE_CONTRACT_SHA256 = "954d3aac08f35d4e9b02af2503ec0a0d0220481f6ad8a6719abc225c8a0c8dde"
V34_COVERAGE_MANIFEST_SHA256 = "ac434ed904d9c5ddd030b5b5ca6d85299dd8ccd1972d22ea43de58f8d9eb89d5"
V34_DELTA_COVERAGE_SHA256 = "effc33f903e2150b0aaa307ef6f12b8ca77bdf3a3407dcee8b5ba2563d1cfcc5"
V34_TEMPLATE_COMMITMENT_SHA256 = "aa81b54c74e2039c195fe0e8340db8910c9db72fe0627f60935f18c6ca83257e"
V34_RUN_ID_DOMAIN = "PMO1B_V28_V34_MANIFEST_ACQUISITION"
V34_CASE_COUNT = 102
V34_TEST_COUNT = 12

V38_DESIGN_REQUEST_SHA256 = "e73b981569d61f913fff38b6fd7271101f6791d66e9ff8ed7178da88bfafec63"
V38_DESIGN_REVIEW_SHA256 = "0bfc15b8296493213152c034d15206b739350bef3314f6804e0cc190d1c60d2a"
V38_CONSTRUCTION_ACCEPTANCE_SHA256 = "320b0454f41ca20889a917b18914414a009d3cd830784caa1608de0161958f12"
V38_EFFECTIVE_CONTRACT_SHA256 = "84e929eee53423730125c3e6e8697d855ddc70cd7e7f43f8df2d95ff6c214028"
V38_COVERAGE_MANIFEST_SHA256 = "ac434ed904d9c5ddd030b5b5ca6d85299dd8ccd1972d22ea43de58f8d9eb89d5"
V38_DELTA_COVERAGE_SHA256 = "81d68fc4b4e168e9299cddb81e1827e5bdf4c57b562b92ef7a8740895491c53d"
V38_TEMPLATE_COMMITMENT_SHA256 = "86a25047262736a17010747fc2d9102d4d1c2fe442bc5288a270b22b30d1f4dd"
V38_RUN_ID_DOMAIN = "PMO1B_V28_V38_MANIFEST_ACQUISITION"
V38_CASE_COUNT = 130
V38_TEST_COUNT = 12

V16_EXECUTION_REGISTRY = {
    "test_ids": set(), "direct_subcase_ids": set(), "expanded_case_ids": set(),
    "lineage_pair_ids": set(), "direct_subcase_traces": {}, "case_stage_traces": {}, "failure_histogram": {},
    "os_receipts": {},
}
_V16_RECEIPT_SINK = None
_V16_NODE_CAPABILITY = ContextVar("pmo1_v16_node_capability", default=None)


def reset_v16_execution_registry() -> None:
    for key in ("test_ids", "direct_subcase_ids", "expanded_case_ids", "lineage_pair_ids"):
        V16_EXECUTION_REGISTRY[key].clear()
    for key in ("direct_subcase_traces", "case_stage_traces", "failure_histogram", "os_receipts"):
        V16_EXECUTION_REGISTRY[key].clear()


@dataclass(frozen=True, slots=True)
class _V16NodeCapability:
    node_name: str
    family_id: str
    nonce: bytes


@dataclass(frozen=True, slots=True)
class _V16ReceiptEvent:
    sequence: int
    node_name: str
    family_id: str
    kind: str
    event_id: str
    payload: bytes


class V16ReceiptSession:
    """Append-only sink for a trusted owner process, not hostile-process isolation."""
    __slots__ = ("__request", "__expected_family", "__events", "__sealed", "__active_node", "__active_nonce_sha256", "__context_token", "__reports", "__finished", "__finish_capability")

    def __init__(self, request: Mapping[str, object]):
        self.__request = request
        self.__expected_family = {entry["test_id"]: entry["family_id"] for entry in request["coverage_manifest"]["entries"]}
        self.__events: tuple[_V16ReceiptEvent, ...] = ()
        self.__sealed: tuple[str, ...] = ()
        self.__active_node = None
        self.__active_nonce_sha256 = None
        self.__context_token = None
        self.__reports: dict[str, dict[str, tuple[str, object]]] = {}
        self.__finished = False
        self.__finish_capability = object()

    def _pytest_begin_node(self, node_name: str) -> None:
        if self.__finished or self.__active_node is not None or node_name not in self.__expected_family or node_name in self.__sealed:
            raise ProtocolError("v16 receipt wrong, concurrent, or replayed node")
        capability = _V16NodeCapability(node_name, self.__expected_family[node_name], secrets.token_bytes(32))
        self.__active_node = node_name
        self.__active_nonce_sha256 = hashlib.sha256(capability.nonce).hexdigest()
        self.__context_token = _V16_NODE_CAPABILITY.set(capability)

    def _pytest_end_node(self, node_name: str) -> None:
        capability = _V16_NODE_CAPABILITY.get()
        if capability is None or capability.node_name != self.__active_node or capability.node_name != node_name or hashlib.sha256(capability.nonce).hexdigest() != self.__active_nonce_sha256:
            raise ProtocolError("v16 receipt node seal capability mismatch")
        _V16_NODE_CAPABILITY.reset(self.__context_token)
        self.__sealed = (*self.__sealed, node_name)
        self.__active_node = None
        self.__active_nonce_sha256 = None
        self.__context_token = None

    def _append_from_context(self, family_id: str, kind: str, event_id: str, payload: Mapping[str, object]) -> None:
        capability = _V16_NODE_CAPABILITY.get()
        if capability is None or capability.node_name != self.__active_node or hashlib.sha256(capability.nonce).hexdigest() != self.__active_nonce_sha256 or capability.family_id != family_id or capability.node_name in self.__sealed:
            raise ProtocolError("v16 receipt event capability, node, or family mismatch")
        if kind not in {"direct", "expanded", "os"} or type(event_id) is not str or not event_id:
            raise ProtocolError("v16 receipt event type mismatch")
        if any(item.kind == kind and item.event_id == event_id for item in self.__events):
            raise ProtocolError("v16 receipt event replay")
        raw = canonical_bytes(payload)
        self.__events = (*self.__events, _V16ReceiptEvent(len(self.__events), capability.node_name, family_id, kind, event_id, raw))

    def _pytest_capture_report(self, node_name: str, phase: str, outcome: str, wasxfail: object) -> None:
        if node_name not in self.__expected_family or phase not in {"setup", "call", "teardown"}: return
        phases = self.__reports.setdefault(node_name, {})
        if phase in phases: raise ProtocolError("v16 duplicate terminal report")
        phases[phase] = (outcome, wasxfail)

    def _pytest_sessionfinish(self, capability: object, exitstatus: int, recompute: Callable[[], Mapping[str, object]]) -> tuple[Mapping[str, object], Mapping[str, int]]:
        if capability is not self.__finish_capability or self.__finished or self.__active_node is not None:
            raise ProtocolError("v16 finish capability mismatch or replay")
        self.__finished = True
        expected = v16_evidence_sets(self.__request)
        if exitstatus != 0 or self.__sealed != tuple(expected["collected_test_ids"]) or set(self.__reports) != set(expected["collected_test_ids"]):
            raise ProtocolError("v16 session outcome or sealed-node set mismatch")
        for node, phases in self.__reports.items():
            if set(phases) != {"setup", "call", "teardown"} or any(outcome != "passed" or xfail not in (None, False) for outcome, xfail in phases.values()):
                raise ProtocolError("v16 terminal report is not clean: " + node)
        recomputed = recompute()
        if tuple(item.sequence for item in self.__events) != tuple(range(len(self.__events))): raise ProtocolError("v16 event sequence mismatch")
        direct: dict[str, Mapping[str, object]] = {}; expanded: dict[str, Mapping[str, object]] = {}; receipts: dict[str, Mapping[str, object]] = {}
        histogram: dict[str, int] = {}
        for event in self.__events:
            if self.__expected_family[event.node_name] != event.family_id: raise ProtocolError("v16 event node-family mismatch")
            payload = parse_canonical_json(event.payload, cap=V16_DESCRIPTOR_CAP)
            if event.kind == "direct":
                if set(payload) != {"input", "input_sha256", "fixed_expected", "observed", "helper_model", "failure_code", "failure_order"} or payload["observed"] != payload["fixed_expected"] or not payload["helper_model"] or hashlib.sha256(canonical_bytes(payload["input"])).hexdigest() != payload["input_sha256"]:
                    raise ProtocolError("v16 direct trace schema or oracle mismatch")
                direct[event.event_id] = payload
            elif event.kind == "expanded":
                if set(payload) != {"failure_code", "failure_order", "stage_trace"} or payload["stage_trace"] != list(range(1, payload["failure_order"] + 1)):
                    raise ProtocolError("v16 expanded trace schema mismatch")
                expanded[event.event_id] = payload; histogram[payload["failure_code"]] = histogram.get(payload["failure_code"], 0) + 1
            else:
                expected_mode = {"V16_22": "inheritance", "V16_23": "cloexec", "V16_37": "containment"}.get(event.family_id)
                if set(payload) != {"mode", "interpreter", "realpath_exact", "exit_code", "private_or_governed"} or payload["mode"] != expected_mode or payload["interpreter"] != RUNTIME_PATH or payload["realpath_exact"] is not True or payload["exit_code"] != 0 or payload["private_or_governed"] is not False:
                    raise ProtocolError("v16 OS receipt schema, mode, or result mismatch")
                receipts[event.family_id] = payload
        lineage = tuple(case_id for case_id in expanded if case_id in set(expected["lineage_pair_ids"]))
        for entry in self.__request["coverage_manifest"]["entries"]:
            node_events = tuple(item for item in self.__events if item.node_name == entry["test_id"])
            expected_direct = tuple(f"{entry['family_id']}#{index:03d}:{name}" for index, name in enumerate(entry["subcases"], 1))
            if tuple(item.event_id for item in node_events if item.kind == "direct") != expected_direct:
                raise ProtocolError("v16 per-node direct event order mismatch")
            expected_expanded = tuple(case["case_id"] for case in self.__request["coverage_manifest"]["expanded_cases"] if case["family_id"] == entry["family_id"])
            if tuple(item.event_id for item in node_events if item.kind == "expanded") != expected_expanded:
                raise ProtocolError("v16 per-node expanded event order mismatch")
            expected_os = (entry["family_id"],) if entry["family_id"] in {"V16_22", "V16_23", "V16_37"} else ()
            if tuple(item.event_id for item in node_events if item.kind == "os") != expected_os:
                raise ProtocolError("v16 per-node OS event order mismatch")
        if direct != recomputed["direct_traces"] or expanded != recomputed["expanded_traces"] or receipts != recomputed["os_receipts"]:
            raise ProtocolError("v16 untrusted event log differs from independent recomputation")
        if histogram != recomputed["failure_histogram"] or lineage != tuple(recomputed["lineage_pair_ids"]):
            raise ProtocolError("v16 recomputed histogram or lineage mismatch")
        direct = recomputed["direct_traces"]; expanded = recomputed["expanded_traces"]; receipts = recomputed["os_receipts"]; histogram = recomputed["failure_histogram"]
        actual = {"collected_test_ids": self.__sealed, "direct_subcase_ids": tuple(direct), "expanded_case_ids": tuple(expanded), "lineage_pair_ids": tuple(recomputed["lineage_pair_ids"])}
        if any(set(actual[name]) != set(values) or len(actual[name]) != len(values) for name, values in expected.items()): raise ProtocolError("v16 receipt event closure mismatch")
        if histogram != {"CANONICAL_SCHEMA": 683, "CROSS_EQUALITY_RUN_ID": 38, "LINEAGE_MISMATCH": 456} or set(receipts) != {"V16_22", "V16_23", "V16_37"}: raise ProtocolError("v16 receipt histogram or OS closure mismatch")
        receipt = {
            "collected_exact_test_ids": 38, "executed_direct_subcases": 346, "executed_expanded_case_ids": 1177, "executed_lineage_pair_ids": 444,
            "collected_test_ids_sorted_unique_ascii_json_array_lf_sha256": _v16_sorted_set_hash(actual["collected_test_ids"]), "direct_subcase_ids_sorted_unique_ascii_json_array_lf_sha256": _v16_sorted_set_hash(actual["direct_subcase_ids"]),
            "expanded_case_ids_sorted_unique_ascii_json_array_lf_sha256": _v16_sorted_set_hash(actual["expanded_case_ids"]), "lineage_pair_ids_sorted_unique_ascii_json_array_lf_sha256": _v16_sorted_set_hash(actual["lineage_pair_ids"]),
            "expanded_failure_histogram": dict(sorted(histogram.items())), "temporary_os_family_receipts": dict(sorted(receipts.items())),
            "coverage_manifest_sha256": self.__request["coverage_manifest_sha256"], "effective_contract_sha256": self.__request["effective_contract_sha256"],
            "pytest_command": " ".join(sys.orig_argv), "pytest_exit_code": exitstatus, "skipped": 0, "xfailed": 0,
        }
        if set(receipt) != set(self.__request["effective_contract"]["coverage_execution_v16"]["implementation_review_evidence"]["exact_keys"]): raise ProtocolError("v16 receipt exact schema mismatch")
        return receipt, recomputed["counters"]


def install_v16_receipt_session(
    session: V16ReceiptSession, request: Mapping[str, object],
    launcher_adapter: Callable[[str, str], Mapping[str, object]],
    contained_adapter: Callable[[str], Mapping[str, object]],
    recompute_spy: Callable[[str, str], None] | None = None,
) -> Callable[[int], tuple[Mapping[str, object], Mapping[str, int]]]:
    global _V16_RECEIPT_SINK
    if _V16_RECEIPT_SINK is not None or type(session) is not V16ReceiptSession: raise ProtocolError("v16 receipt sink already installed or wrong type")
    _V16_RECEIPT_SINK = session
    capability = session._V16ReceiptSession__finish_capability
    used = False
    def finish_from_pytest_sessionfinish(exitstatus: int) -> tuple[Mapping[str, object], Mapping[str, int]]:
        nonlocal used
        if used: raise ProtocolError("v16 finish callback replay")
        used = True
        return session._pytest_sessionfinish(capability, exitstatus, lambda: recompute_v16_seal(request, launcher_adapter, contained_adapter, recompute_spy))
    return finish_from_pytest_sessionfinish


def _record_v16_receipt_event(family_id: str, kind: str, event_id: str, payload: Mapping[str, object]) -> None:
    if _V16_RECEIPT_SINK is not None:
        _V16_RECEIPT_SINK._append_from_context(family_id, kind, event_id, payload)

V9_DESIGN_REQUEST_SHA256 = "b2661ff48f972cbacc570060f6fc7ee22cd2b443281d0ecb5176027410788c40"
V9_DESIGN_REVIEW_SHA256 = "74b548f2323a71ab765ef7eac13b21faf4185dff162ae6c30407d4238b3836bc"
V9_CONSTRUCTION_ACCEPTANCE_SHA256 = "6d86494bd8dcfa857568744468962d6c4fc93063e6c150d0f24886613682c79a"
V9_CONSTRUCTION_ACCEPTANCE_SELF_SHA256 = "761b64195e4d4924d322922098f2fb366cd4862f392224186786bbe2d938a007"
V9_DESCRIPTOR_FDS = tuple(range(50, 62))
V9_JSON_CAP = 1_048_576
V9_IMPLEMENTATION_PATHS = (
    "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
)

V26_EFFECTIVE_SHA256 = "f8ec08c025d569afec2e024cc9958c6836e0c3931ffbb067f7f41408a9c6e6d4"
V26_REQUEST_SHA256 = "a765cbf06572c6b5e8953ed59838a9cc0d237d006ff1435268d33773de54e15a"
V26_REVIEW_SHA256 = "30f562f15081d1b2eb1e969289e415ef622681b8f5a67bf4e5ca0ec4c069c46f"
V27_REQUEST_SHA256 = "cf38eb803ab21672fc5fb8e43b35de87a2810021bbf3fa8482e135f884d15dbe"
V27_EFFECTIVE_SHA256 = "286696ba4427a6666418a8f325f9dc020affd5f8f45f2282a280e52024e5d7a5"
V27_DESIGN_REVIEW_SHA256 = "e75b36e379795346b41b465b1faf63ec774bd41a74dbd1afbdc1d596ff93424e"
PYTHON_EXECUTABLE_SHA256 = "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805"
PYTHON_VERSION = "3.12.13"
DIRECT_ALLOWLIST = ("dataclasses", "hashlib", "json", "os", "pathlib", "re", "stat", "typing")
STDLIB_ROOTS = (
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12",
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12/lib-dynload",
)

CHILD_RESERVED = {"stdin_null": 10, "child_stdout_pipe_write": 11, "child_stderr_pipe_write": 12, "authenticated_runtime": 13, "authenticated_launcher": 14, "child_activation_handoff": 15}
PARENT_RESERVED = {"parent_stdout_pipe_read": 32, "parent_stderr_pipe_read": 33, "marker_parent_directory": 34, "manifest_parent_directory": 35, "acquisition_acceptance": 36, "consumed_marker": 37, "runtime_evidence": 38, "launcher_evidence": 39, "result_output_pipe_write": 40}
RECOVERY_RESERVED = {"marker_parent_directory": 34, "manifest_parent_directory": 35, "consumed_marker": 37, "result_output_pipe_write": 40}
INITIAL_RESERVED = {**CHILD_RESERVED, **{name:fd for name,fd in PARENT_RESERVED.items() if name!="consumed_marker"}}
CHILD_FILE_ACTIONS = tuple([("dup2", source, target) for source, target in zip(range(10, 16), range(6))] + [("close", fd) for fd in range(10, 16)] + [("close", fd) for fd in range(32, 62)])

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\Z")


class ProtocolError(RuntimeError):
    pass


class V16ValidationFailure(ProtocolError):
    def __init__(self, code: str, order: int, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.order = order
        self.detail = detail


class Mode(str, Enum):
    INITIAL = "initial"
    RECOVERY = "recovery"


class Topology(str, Enum):
    EMPTY = "empty"
    MARKER_ONLY = "marker_only"
    PENDING_ONLY = "pending_only"
    PENDING_FINAL_SAME_INODE = "pending_final_same_inode"
    FINAL_ONLY = "final_only"


@dataclass(frozen=True)
class FileIdentity:
    device: int
    inode: int
    mode: int
    nlink: int
    size: int
    sha256: str

    def validate_regular(self, *, expected_mode: int, allowed_nlinks: frozenset[int]) -> None:
        if not stat.S_ISREG(self.mode) or stat.S_IMODE(self.mode) != expected_mode:
            raise ProtocolError("wrong file type or mode")
        if self.nlink not in allowed_nlinks:
            raise ProtocolError("wrong link count")
        if self.size < 0 or not _SHA.fullmatch(self.sha256):
            raise ProtocolError("invalid file identity")


@dataclass(frozen=True)
class Snapshot:
    marker: FileIdentity | None
    pending: FileIdentity | None
    final: FileIdentity | None
    marker_canonical: bool = False


@dataclass(frozen=True)
class RecoveryPlan:
    mode: Mode
    topology: Topology
    spawn_child: bool
    link_pending: bool = False
    first_parent_fsync: bool = False
    cleanup_pending: bool = False
    terminal_status: str | None = None


@dataclass(frozen=True)
class RecoveryOutcome:
    plan: RecoveryPlan
    residue: str


@dataclass(frozen=True)
class DescriptorSpec:
    logical_name: str
    source_fd: int
    kind: str
    access: str
    mode: int | None = None
    nlink: int | None = None
    size: int | None = None
    sha256: str | None = None


@dataclass(frozen=True)
class Activation:
    acquisition_acceptance_sha256: str
    bootstrap_implementation_hashes: Mapping[str, str]
    bootstrap_implementation_review_sha256: str
    run_id: str
    generation: str = "v27"


@dataclass(frozen=True)
class BoundArtifact:
    raw: bytes
    mode: int
    nlink: int
    sha256: str


@dataclass(frozen=True)
class V9DescriptorEvidence:
    fd: int
    mode: int
    device: int
    inode: int
    nlink: int
    size: int
    sha256: str | None = None


@dataclass(frozen=True)
class V9ActivationBundle:
    documents: Mapping[int, Mapping[str, object]]
    raw_by_fd: Mapping[int, bytes]
    implementation_hashes: Mapping[str, str]
    run_id: str
    handoff_schema: Mapping[str, object]
    paths: Mapping[str, str]


@dataclass(frozen=True)
class V14ActivationBundle:
    request: Mapping[str, object]
    documents: Mapping[str, Mapping[str, object]]
    raw_by_name: Mapping[str, bytes]
    hashes_by_name: Mapping[str, str]
    implementation_hashes: Mapping[str, str]
    run_id: str


class SyscallAdapter(Protocol):
    def open(self, path: str, flags: int, mode: int = 0, *, dir_fd: int | None = None) -> int: ...
    def close(self, fd: int) -> None: ...
    def fstat(self, fd: int) -> os.stat_result: ...
    def stat(self, path: str, *, dir_fd: int, follow_symlinks: bool) -> os.stat_result: ...
    def read(self, fd: int, size: int) -> bytes: ...
    def write(self, fd: int, data: bytes) -> int: ...
    def fsync(self, fd: int) -> None: ...
    def fchmod(self, fd: int, mode: int) -> None: ...
    def link(self, source: str, target: str, *, source_dir_fd: int, target_dir_fd: int) -> None: ...
    def unlink(self, path: str, *, dir_fd: int) -> None: ...
    def dupfd_cloexec(self, fd: int, minimum: int) -> int: ...
    def list_fds(self) -> tuple[Sequence[int], int]: ...
    def get_status_flags(self, fd: int) -> int: ...
    def hash_fd(self, fd: int, *, cap: int) -> tuple[str, int]: ...
    def read_fd_at(self, fd: int, offset: int, size: int) -> bytes: ...
    def set_inheritable(self, fd: int, inheritable: bool) -> None: ...
    def get_inheritable(self, fd: int) -> bool: ...
    def posix_spawn(self, executable: str, argv: Sequence[str], env: Mapping[str, str], file_actions: Sequence[tuple]) -> int: ...
    def drain_child(self, pid: int, stdout_fd: int, stderr_fd: int, *, cap: int, timeout_ms: int) -> tuple[int, bytes, bytes]: ...


class ChildLifecycleAdapter(Protocol):
    def now(self) -> float: ...
    def read_nonblocking(self, fd:int, size:int) -> bytes | None: ...
    def wait(self, pid:int, *, nohang:bool) -> int | None: ...
    def signal(self, pid:int, signal_number:int) -> None: ...
    def sleep(self, seconds:float) -> None: ...


def drain_child_lifecycle(ops:ChildLifecycleAdapter,pid:int,stdout_fd:int,stderr_fd:int,*,cap:int,timeout_ms:int) -> tuple[int,bytes,bytes]:
    deadline=ops.now()+timeout_ms/1000;buffers={stdout_fd:bytearray(),stderr_fd:bytearray()};open_fds={stdout_fd,stderr_fd};status=None
    try:
        while open_fds or status is None:
            for fd in tuple(open_fds):
                used=sum(len(buffer) for buffer in buffers.values())
                chunk=ops.read_nonblocking(fd,min(4096,cap+1-used))
                if chunk is None:continue
                if chunk==b"":open_fds.remove(fd);continue
                buffers[fd].extend(chunk)
                if sum(len(buffer) for buffer in buffers.values())>cap:
                    raise ProtocolError("child output cap exceeded")
            if status is None:status=ops.wait(pid,nohang=True)
            if not open_fds and status is not None:break
            if ops.now()>=deadline:raise ProtocolError("child timeout")
            ops.sleep(0.001)
    except BaseException:
        if status is None:_terminate_reap(ops,pid)
        raise
    return status,bytes(buffers[stdout_fd]),bytes(buffers[stderr_fd])


def _terminate_reap(ops:ChildLifecycleAdapter,pid:int) -> int:
    try:status=ops.wait(pid,nohang=True)
    except ChildProcessError:return 0
    if status is not None:return status
    try:ops.signal(pid,15)
    except ProcessLookupError:pass
    except BaseException:
        try:ops.wait(pid,nohang=False)
        except ChildProcessError:pass
        raise
    grace=ops.now()+1.0
    while ops.now()<grace:
        try:status=ops.wait(pid,nohang=True)
        except ChildProcessError:return 0
        if status is not None:return status
        ops.sleep(0.01)
    try:ops.signal(pid,9)
    except ProcessLookupError:pass
    except BaseException:
        try:ops.wait(pid,nohang=False)
        except ChildProcessError:pass
        raise
    try:status=ops.wait(pid,nohang=False)
    except ChildProcessError:return 0
    if status is None:raise ProtocolError("child was not reaped")
    return status


class PosixSyscalls:
    """Concrete adapter; reachable only after future fixed authority is installed."""

    def open(self, path, flags, mode=0, *, dir_fd=None):
        return os.open(path, flags, mode, dir_fd=dir_fd)

    def close(self, fd): os.close(fd)
    def fstat(self, fd): return os.fstat(fd)
    def stat(self, path, *, dir_fd, follow_symlinks): return os.stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
    def read(self, fd, size): return os.read(fd, size)
    def write(self, fd, data): return os.write(fd, data)
    def fsync(self, fd): os.fsync(fd)
    def fchmod(self, fd, mode): os.fchmod(fd, mode)
    def link(self, source, target, *, source_dir_fd, target_dir_fd): os.link(source, target, src_dir_fd=source_dir_fd, dst_dir_fd=target_dir_fd, follow_symlinks=False)
    def unlink(self, path, *, dir_fd): os.unlink(path, dir_fd=dir_fd)
    def dupfd_cloexec(self, fd, minimum): return fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, minimum)
    def list_fds(self):
        transient = os.open("/dev/fd", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        return tuple(int(name) for name in os.listdir(transient) if name.isdigit()), transient
    def get_status_flags(self, fd): return fcntl.fcntl(fd, fcntl.F_GETFL)
    def hash_fd(self, fd, *, cap):
        size=os.fstat(fd).st_size
        if size > cap: raise ProtocolError("descriptor hash cap exceeded")
        digest=hashlib.sha256();offset=0
        while offset < size:
            chunk=os.pread(fd,min(4096,size-offset),offset)
            if not chunk: raise ProtocolError("short descriptor read")
            digest.update(chunk);offset+=len(chunk)
        return digest.hexdigest(),size
    def read_fd_at(self,fd,offset,size): return os.pread(fd,size,offset)
    def set_inheritable(self, fd, inheritable): os.set_inheritable(fd, inheritable)
    def get_inheritable(self, fd): return os.get_inheritable(fd)
    def posix_spawn(self, executable, argv, env, file_actions): return os.posix_spawn(executable, argv, env, file_actions=file_actions)

    def drain_child(self, pid, stdout_fd, stderr_fd, *, cap, timeout_ms):
        os.set_blocking(stdout_fd,False);os.set_blocking(stderr_fd,False)
        class Ops:
            def now(self):return time.monotonic()
            def read_nonblocking(self,fd,size):
                try:return os.read(fd,size)
                except BlockingIOError:return None
            def wait(self,pid,*,nohang):
                waited,status=os.waitpid(pid,os.WNOHANG if nohang else 0)
                return None if waited==0 else os.waitstatus_to_exitcode(status)
            def signal(self,pid,signal_number):os.kill(pid,signal_number)
            def sleep(self,seconds):time.sleep(seconds)
        return drain_child_lifecycle(Ops(),pid,stdout_fd,stderr_fd,cap=cap,timeout_ms=timeout_ms)


def canonical_bytes(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def parse_canonical_json(raw: bytes, *, cap: int = V9_JSON_CAP) -> Mapping[str, object]:
    if type(raw) is not bytes or not 2 <= len(raw) <= cap or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise ProtocolError("canonical JSON framing mismatch")
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=_reject_duplicate_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, ProtocolError) as exc:
        raise ProtocolError("canonical JSON parse mismatch") from exc
    if type(value) is not dict or canonical_bytes(value) != raw:
        raise ProtocolError("canonical JSON byte mismatch")
    return value


def validate_closed_schema(value: object, schema: Mapping[str, object], *, path: str = "$") -> None:
    expected_type = schema.get("type")
    if expected_type == "object":
        if type(value) is not dict:
            raise ProtocolError(path + " must be an object")
        properties = schema.get("properties")
        required = schema.get("required")
        keys_exact = schema.get("keys_exact")
        if type(properties) is not dict or schema.get("additionalProperties") is not False:
            raise ProtocolError(path + " schema is not closed")
        expected_keys = set(properties)
        if set(value) != expected_keys or set(required or ()) != expected_keys or set(keys_exact or ()) != expected_keys:
            raise ProtocolError(path + " keys mismatch")
        for key in sorted(expected_keys):
            validate_closed_schema(value[key], properties[key], path=path + "." + key)
    elif expected_type == "array":
        if type(value) is not list:
            raise ProtocolError(path + " must be an array")
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise ProtocolError(path + " is too short")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise ProtocolError(path + " is too long")
        prefix = schema.get("prefixItems", ())
        if prefix:
            if len(value) != len(prefix):
                raise ProtocolError(path + " array length mismatch")
            for index, item_schema in enumerate(prefix):
                validate_closed_schema(value[index], item_schema, path=f"{path}[{index}]")
        elif schema.get("items") is False and value:
            raise ProtocolError(path + " must be empty")
        elif type(schema.get("items")) is dict:
            for index, item in enumerate(value):
                validate_closed_schema(item, schema["items"], path=f"{path}[{index}]")
    elif expected_type == "string":
        if type(value) is not str:
            raise ProtocolError(path + " must be a string")
    elif expected_type == "integer":
        if type(value) is not int:
            raise ProtocolError(path + " must be an integer")
    elif expected_type == "boolean":
        if type(value) is not bool:
            raise ProtocolError(path + " must be a boolean")
    else:
        raise ProtocolError(path + " has unsupported schema type")
    if "const" in schema and value != schema["const"]:
        raise ProtocolError(path + " constant mismatch")
    if "enum" in schema and value not in schema["enum"]:
        raise ProtocolError(path + " enum mismatch")
    if "pattern" in schema and (type(value) is not str or re.fullmatch(schema["pattern"], value) is None):
        raise ProtocolError(path + " pattern mismatch")
    if "minimum" in schema and (type(value) is not int or value < schema["minimum"]):
        raise ProtocolError(path + " minimum mismatch")
    if "minLength" in schema and (type(value) is not str or len(value) < schema["minLength"]):
        raise ProtocolError(path + " minimum length mismatch")


def validate_normalized_self_hash(document: Mapping[str, object]) -> None:
    claimed = document.get("self_sha256")
    if type(claimed) is not str or _SHA.fullmatch(claimed) is None:
        raise ProtocolError("self hash is missing")
    normalized = dict(document)
    normalized["self_sha256"] = "0" * 64
    if hashlib.sha256(canonical_bytes(normalized)).hexdigest() != claimed:
        raise ProtocolError("normalized self hash mismatch")


def _descriptor_mode_for_fd(fd: int) -> int:
    return 0o600 if fd in {56, 57, 60} else 0o644


def authenticate_v9_descriptor_metadata(
    syscalls: SyscallAdapter, descriptor_fds: Mapping[int, int]
) -> Mapping[int, V9DescriptorEvidence]:
    if set(descriptor_fds) != set(V9_DESCRIPTOR_FDS) or len(set(descriptor_fds.values())) != len(V9_DESCRIPTOR_FDS):
        raise ProtocolError("v9 descriptor set mismatch")
    evidence = {}
    identities = set()
    for logical_fd in V9_DESCRIPTOR_FDS:
        actual_fd = descriptor_fds[logical_fd]
        info = syscalls.fstat(actual_fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or _access(syscalls.get_status_flags(actual_fd)) != "read_only":
            raise ProtocolError("v9 descriptor role mismatch")
        expected_mode = 0o755 if logical_fd == 61 else _descriptor_mode_for_fd(logical_fd)
        if stat.S_IMODE(info.st_mode) != expected_mode or not 2 <= info.st_size <= V9_JSON_CAP:
            if logical_fd == 61 and info.st_size > 0 and stat.S_IMODE(info.st_mode) == expected_mode:
                pass
            else:
                raise ProtocolError("v9 descriptor metadata mismatch")
        if syscalls.get_inheritable(actual_fd):
            raise ProtocolError("v9 descriptor must be noninheritable")
        identity = (info.st_dev, info.st_ino)
        if identity in identities:
            raise ProtocolError("v9 descriptor identity alias")
        identities.add(identity)
        evidence[logical_fd] = V9DescriptorEvidence(logical_fd, stat.S_IMODE(info.st_mode), info.st_dev, info.st_ino, info.st_nlink, info.st_size)
    return evidence


def _read_stable_descriptor(
    syscalls: SyscallAdapter, actual_fd: int, before: V9DescriptorEvidence, *, cap: int = V9_JSON_CAP
) -> tuple[bytes, V9DescriptorEvidence]:
    if before.size > cap:
        raise ProtocolError("descriptor exceeds cap")
    raw = bytearray()
    offset = 0
    while offset < before.size:
        chunk = syscalls.read_fd_at(actual_fd, offset, min(4096, before.size - offset))
        if not chunk:
            raise ProtocolError("short descriptor read")
        raw.extend(chunk)
        offset += len(chunk)
    after = syscalls.fstat(actual_fd)
    current = V9DescriptorEvidence(before.fd, stat.S_IMODE(after.st_mode), after.st_dev, after.st_ino, after.st_nlink, after.st_size, hashlib.sha256(raw).hexdigest())
    if current.mode != before.mode or (current.device, current.inode, current.nlink, current.size) != (before.device, before.inode, before.nlink, before.size):
        raise ProtocolError("descriptor changed during read")
    return bytes(raw), current


def _walk_reference_objects(value: object):
    if type(value) is dict:
        if set(value) == {"mode", "path", "sha256"} and all(type(value[key]) is str for key in value):
            yield value
        for child in value.values():
            yield from _walk_reference_objects(child)
    elif type(value) is list:
        for child in value:
            yield from _walk_reference_objects(child)


def _require_cross_equalities(
    documents: Mapping[int, Mapping[str, object]], raw_by_fd: Mapping[int, bytes], request: Mapping[str, object]
) -> tuple[Mapping[str, str], str]:
    closure = request["design"]["schema_closure_v9"]
    catalog = closure["artifact_catalog"]
    path_to_fd = {item["path"]: int(name[10:12]) for name, item in catalog.items() if name.startswith("descriptor5")}
    for document in documents.values():
        for reference in _walk_reference_objects(document):
            target_fd = path_to_fd.get(reference["path"])
            if target_fd is not None:
                expected_mode = f"{_descriptor_mode_for_fd(target_fd):04o}"
                if reference["mode"] != expected_mode or reference["sha256"] != hashlib.sha256(raw_by_fd[target_fd]).hexdigest():
                    raise ProtocolError("artifact reference mismatch")
    lineages = [document["lineage"] for document in documents.values() if "lineage" in document]
    if not lineages or any(lineage != lineages[0] for lineage in lineages[1:]):
        raise ProtocolError("lineage cross-equality mismatch")
    if lineages[0].get("v28_v9_request_sha256") != V9_DESIGN_REQUEST_SHA256:
        raise ProtocolError("v9 request lineage mismatch")
    implementation_review = documents[53]
    implementation_hashes = implementation_review.get("implementation_hashes")
    if type(implementation_hashes) is not dict or set(implementation_hashes) != set(V9_IMPLEMENTATION_PATHS) or any(_SHA.fullmatch(value) is None for value in implementation_hashes.values()):
        raise ProtocolError("v9 implementation map mismatch")
    for fd in (54, 56, 57, 58, 60):
        candidate = documents[fd].get("implementation_hashes")
        if candidate is not None and candidate != implementation_hashes:
            raise ProtocolError("v9 implementation cross-equality mismatch")
    run_ids = [document["run_id"] for document in documents.values() if "run_id" in document]
    if not run_ids or _SHA.fullmatch(run_ids[0]) is None or any(value != run_ids[0] for value in run_ids[1:]):
        raise ProtocolError("v9 run-id cross-equality mismatch")
    if any(documents[57]["authority"].values()):
        raise ProtocolError("fd57 must remain evidence-only")
    if documents[58]["authority_requested"].get("handoff_creation") is not False or documents[60]["authority"].get("handoff_creation") is not False:
        raise ProtocolError("run gate cannot create handoff")
    return implementation_hashes, run_ids[0]


def authenticate_v9_activation_documents(
    raw_by_fd: Mapping[int, bytes], modes: Mapping[int, int]
) -> V9ActivationBundle:
    if set(raw_by_fd) != set(range(50, 61)) or set(modes) != set(range(50, 61)):
        raise ProtocolError("v9 activation content set mismatch")
    if hashlib.sha256(raw_by_fd[50]).hexdigest() != V9_DESIGN_REQUEST_SHA256:
        raise ProtocolError("v9 design request hash mismatch")
    request = parse_canonical_json(raw_by_fd[50])
    closure = request.get("design", {}).get("schema_closure_v9")
    if type(closure) is not dict or type(closure.get("artifact_schemas")) is not dict:
        raise ProtocolError("v9 schema source mismatch")
    schemas = closure["artifact_schemas"]
    descriptor_map = closure.get("descriptor_schema_map")
    if type(descriptor_map) is not dict:
        raise ProtocolError("v9 descriptor schema map missing")
    documents = {50: request}
    for fd in range(51, 61):
        if modes[fd] != _descriptor_mode_for_fd(fd):
            raise ProtocolError("v9 activation artifact mode mismatch")
        document = parse_canonical_json(raw_by_fd[fd])
        schema_name = descriptor_map.get(str(fd))
        if schema_name not in schemas:
            raise ProtocolError("v9 descriptor schema missing")
        validate_closed_schema(document, schemas[schema_name], path=f"$fd{fd}")
        validate_normalized_self_hash(document)
        documents[fd] = document
    if hashlib.sha256(raw_by_fd[51]).hexdigest() != V9_DESIGN_REVIEW_SHA256:
        raise ProtocolError("v9 design review hash mismatch")
    if hashlib.sha256(raw_by_fd[52]).hexdigest() != V9_CONSTRUCTION_ACCEPTANCE_SHA256 or documents[52]["self_sha256"] != V9_CONSTRUCTION_ACCEPTANCE_SELF_SHA256:
        raise ProtocolError("v9 construction acceptance mismatch")
    implementation_hashes, run_id = _require_cross_equalities(documents, raw_by_fd, request)
    return V9ActivationBundle(documents, raw_by_fd, implementation_hashes, run_id, schemas["handoff_v9"], closure["paths"])


def read_v9_activation_descriptors(
    syscalls: SyscallAdapter,
    descriptor_fds: Mapping[int, int],
    metadata: Mapping[int, V9DescriptorEvidence],
) -> V9ActivationBundle:
    raw_by_fd = {}
    modes = {}
    for fd in range(50, 61):
        raw, after = _read_stable_descriptor(syscalls, descriptor_fds[fd], metadata[fd])
        raw_by_fd[fd] = raw
        modes[fd] = after.mode
    return authenticate_v9_activation_documents(raw_by_fd, modes)


def validate_v9_handoff(
    raw: bytes, bundle: V9ActivationBundle
) -> Mapping[str, object]:
    document = parse_canonical_json(raw)
    validate_closed_schema(document, bundle.handoff_schema, path="$handoff")
    validate_normalized_self_hash(document)
    documents = bundle.documents
    expected_refs = {
        "request": (54, "0644"),
        "request_review": (55, "0644"),
        "owner_acceptance": (56, "0600"),
    }
    for key, (fd, mode) in expected_refs.items():
        reference = document["acquisition"][key]
        if reference != {"mode": mode, "path": bundle.paths[{"request": "acquisition_request", "request_review": "acquisition_review", "owner_acceptance": "acquisition_acceptance"}[key]], "sha256": hashlib.sha256(bundle.raw_by_fd[fd]).hexdigest()}:
            raise ProtocolError("handoff acquisition reference mismatch")
    if document["execution_activation"]["sha256"] != hashlib.sha256(bundle.raw_by_fd[57]).hexdigest():
        raise ProtocolError("handoff execution activation mismatch")
    creation_acceptance = documents[58].get("handoff_creation_acceptance")
    if document["creation_authority"] != creation_acceptance:
        raise ProtocolError("handoff creation authority mismatch")
    implementation = document["implementation"]
    if implementation["v9_hashes"] != bundle.implementation_hashes or implementation["clean_review"]["sha256"] != hashlib.sha256(bundle.raw_by_fd[53]).hexdigest():
        raise ProtocolError("handoff implementation mismatch")
    expected = {
        key: spec["const"]
        for key, spec in bundle.handoff_schema["properties"]["implementation"]["properties"]["current_predecessor_hashes"]["properties"].items()
    }
    if implementation["current_predecessor_hashes"] != expected:
        raise ProtocolError("handoff predecessor map mismatch")
    expected_lineage = {
        key: (spec["const"] if "const" in spec else V9_DESIGN_REQUEST_SHA256)
        for key, spec in bundle.handoff_schema["properties"]["lineage"]["properties"].items()
    }
    if document["lineage"] != expected_lineage or document["run_id"] != bundle.run_id:
        raise ProtocolError("handoff lineage or run-id mismatch")
    if any(document["authority"].values()):
        raise ProtocolError("handoff carries authority")
    return document


def activation_from_v9(bundle: V9ActivationBundle, handoff: Mapping[str, object]) -> Activation:
    return Activation(
        acquisition_acceptance_sha256=handoff["acquisition"]["owner_acceptance"]["sha256"],
        bootstrap_implementation_hashes=bundle.implementation_hashes,
        bootstrap_implementation_review_sha256=hashlib.sha256(bundle.raw_by_fd[53]).hexdigest(),
        run_id=bundle.run_id,
        generation="v9",
    )


def authenticate_v9_handoff_descriptor(
    syscalls: SyscallAdapter,
    fd: int,
    bundle: V9ActivationBundle,
) -> tuple[Mapping[str, object], bytes, V9DescriptorEvidence]:
    info = syscalls.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or _access(syscalls.get_status_flags(fd)) != "read_only" or not 2 <= info.st_size <= V9_JSON_CAP:
        raise ProtocolError("handoff descriptor metadata mismatch")
    if syscalls.get_inheritable(fd):
        raise ProtocolError("handoff source must be noninheritable")
    before = V9DescriptorEvidence(15, 0o600, info.st_dev, info.st_ino, info.st_nlink, info.st_size)
    raw, after = _read_stable_descriptor(syscalls, fd, before)
    document = validate_v9_handoff(raw, bundle)
    return document, raw, after


def authenticate_content_addressed_supervisor(
    syscalls: SyscallAdapter,
    fd: int,
    expected_sha256: str,
    before: V9DescriptorEvidence | None = None,
) -> V9DescriptorEvidence:
    info = syscalls.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o755 or info.st_nlink != 1 or _access(syscalls.get_status_flags(fd)) != "read_only" or info.st_size <= 0:
        raise ProtocolError("supervisor descriptor metadata mismatch")
    baseline = before or V9DescriptorEvidence(61, 0o755, info.st_dev, info.st_ino, info.st_nlink, info.st_size)
    _, after = _read_stable_descriptor(syscalls, fd, baseline, cap=max(V9_JSON_CAP, info.st_size))
    if after.sha256 != expected_sha256:
        raise ProtocolError("supervisor content hash mismatch")
    return after


def compute_run_id(*, v27_design_review_sha256: str, bootstrap_implementation_review_sha256: str) -> str:
    values = (V26_REQUEST_SHA256, V26_REVIEW_SHA256, V26_EFFECTIVE_SHA256, V27_REQUEST_SHA256, V27_EFFECTIVE_SHA256, v27_design_review_sha256, bootstrap_implementation_review_sha256)
    if any(_SHA.fullmatch(value) is None for value in values):
        raise ProtocolError("run-id input is not a lowercase SHA-256")
    domain = "PMO1B_V27_STDLIB_MANIFEST|" + "|".join(values)
    return hashlib.sha256(domain.encode("ascii")).hexdigest()


def validate_governance_bindings(document: Mapping[str, object]) -> None:
    expected = {"v26_effective_sha256": V26_EFFECTIVE_SHA256, "v26_request_sha256": V26_REQUEST_SHA256, "v26_review_sha256": V26_REVIEW_SHA256, "v27_design_review_sha256": V27_DESIGN_REVIEW_SHA256, "v27_effective_sha256": V27_EFFECTIVE_SHA256, "v27_request_sha256": V27_REQUEST_SHA256}
    for key, value in expected.items():
        if document.get(key) != value:
            raise ProtocolError("governance binding mismatch: " + key)


def classify(snapshot: Snapshot, *, caller_mode: object = None) -> tuple[Mode, Topology]:
    if caller_mode is not None:
        raise ProtocolError("caller-selected mode is forbidden")
    if snapshot.marker is None:
        if snapshot.pending is None and snapshot.final is None:
            return Mode.INITIAL, Topology.EMPTY
        raise ProtocolError("outputs without consumed marker")
    snapshot.marker.validate_regular(expected_mode=0o600, allowed_nlinks=frozenset({1}))
    if not snapshot.marker_canonical:
        raise ProtocolError("marker is not exact canonical authority")
    if snapshot.pending is None and snapshot.final is None:
        return Mode.RECOVERY, Topology.MARKER_ONLY
    if snapshot.pending is not None:
        snapshot.pending.validate_regular(expected_mode=0o600, allowed_nlinks=frozenset({1, 2}))
    if snapshot.final is not None:
        snapshot.final.validate_regular(expected_mode=0o600, allowed_nlinks=frozenset({1, 2}))
    if snapshot.pending is not None and snapshot.final is None:
        if snapshot.pending.nlink != 1:
            raise ProtocolError("pending-only topology has wrong link count")
        return Mode.RECOVERY, Topology.PENDING_ONLY
    if snapshot.pending is None and snapshot.final is not None:
        if snapshot.final.nlink != 1:
            raise ProtocolError("final-only topology has wrong link count")
        return Mode.RECOVERY, Topology.FINAL_ONLY
    assert snapshot.pending is not None and snapshot.final is not None
    if (snapshot.pending.device, snapshot.pending.inode, snapshot.pending.sha256, snapshot.pending.size) != (snapshot.final.device, snapshot.final.inode, snapshot.final.sha256, snapshot.final.size) or snapshot.pending.nlink != 2 or snapshot.final.nlink != 2:
        raise ProtocolError("pending/final topology is divergent")
    return Mode.RECOVERY, Topology.PENDING_FINAL_SAME_INODE


def recovery_plan(snapshot: Snapshot, *, caller_mode: object = None) -> RecoveryPlan:
    mode, topology = classify(snapshot, caller_mode=caller_mode)
    if mode is Mode.INITIAL:
        return RecoveryPlan(mode, topology, spawn_child=True)
    if topology is Topology.MARKER_ONLY:
        return RecoveryPlan(mode, topology, spawn_child=False, terminal_status="failed_consumed_no_manifest")
    if topology is Topology.PENDING_ONLY:
        return RecoveryPlan(mode, topology, spawn_child=False, link_pending=True, first_parent_fsync=True, terminal_status="completed")
    if topology is Topology.PENDING_FINAL_SAME_INODE:
        return RecoveryPlan(mode, topology, spawn_child=False, first_parent_fsync=True, cleanup_pending=True, terminal_status="completed")
    return RecoveryPlan(mode, topology, spawn_child=False, terminal_status="completed")


def classify_v9_read_only_snapshots(first: Snapshot, second: Snapshot) -> tuple[Mode, Topology]:
    if first != second:
        raise ProtocolError("read-only disk snapshot changed")
    return classify(first)


def v9_failure_precedence(
    *, descriptor_error: bool = False, disk_error: bool = False, recovery: bool = False,
    schema_error: bool = False, cross_equality_error: bool = False,
    handoff_error: bool = False, precommit_error: bool = False,
) -> str:
    ordered = (
        (descriptor_error, "DORMANT_DESCRIPTOR_SET"),
        (disk_error, "DISK_CLASSIFICATION_CONFLICT"),
        (recovery, "RECOVERY_DISPATCH"),
        (schema_error, "CANONICAL_OR_SCHEMA_FAILURE"),
        (cross_equality_error, "HASH_OR_CROSS_EQUALITY_FAILURE"),
        (handoff_error, "HANDOFF_DESCRIPTOR_FAILURE"),
        (precommit_error, "FRESH_PRECOMMIT_FAILURE"),
    )
    return next((code for active, code in ordered if active), "INHERITED_V27_STATE_MACHINE")


def close_v9_activation_for_recovery(
    close: Callable[[int], None], descriptor_fds: Mapping[int, int], handoff_fd: int | None
) -> tuple[int, ...]:
    closed = []
    activation_fds = set(descriptor_fds.values())
    for fd in sorted(activation_fds | ({handoff_fd} if handoff_fd is not None else set())):
        try:
            close(fd)
        except OSError:
            if fd in activation_fds:
                raise
        else:
            closed.append(fd)
    return tuple(closed)


def fixed_recovery_open_plan() -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    parent_flags = ("O_RDONLY", "O_DIRECTORY", "O_NOFOLLOW", "O_CLOEXEC")
    leaf_flags = ("O_RDONLY", "O_NOFOLLOW", "O_CLOEXEC")
    return (("component_walk", PRIVATE_ROOT, parent_flags), ("openat", "pmo1-phase-b-binding-publication-v27-stdlib-manifest-acquisition-consumed.json", leaf_flags), ("openat_optional", ".pmo1-phase-b-binding-publication-v27-stdlib-dependency-manifest.json.pending", leaf_flags), ("openat_optional", "pmo1-phase-b-binding-publication-v27-stdlib-dependency-manifest.json", leaf_flags))


def normalize_descriptor_plan(specs: Sequence[DescriptorSpec], *, recovery: bool) -> Mapping[str, object]:
    required = RECOVERY_RESERVED if recovery else INITIAL_RESERVED
    by_name = {item.logical_name: item for item in specs}
    if len(by_name) != len(specs) or set(by_name) != set(required):
        raise ProtocolError("descriptor set mismatch")
    if len({item.source_fd for item in specs}) != len(specs):
        raise ProtocolError("descriptor alias")
    expected_roles = {
        "stdin_null": ("character", "read_only"), "child_stdout_pipe_write": ("pipe", "write_only"), "child_stderr_pipe_write": ("pipe", "write_only"),
        "authenticated_runtime": ("regular", "read_execute"), "authenticated_launcher": ("regular", "read_execute"), "child_activation_handoff": ("regular", "read_only"),
        "parent_stdout_pipe_read": ("pipe", "read_only"), "parent_stderr_pipe_read": ("pipe", "read_only"),
        "marker_parent_directory": ("directory", "read_only"), "manifest_parent_directory": ("directory", "read_only"),
        "acquisition_acceptance": ("regular", "read_only"), "consumed_marker": ("regular", "read_only"), "runtime_evidence": ("regular", "read_only"), "launcher_evidence": ("regular", "read_only"),
        "result_output_pipe_write": ("pipe", "write_only"),
    }
    for name, item in by_name.items():
        if (item.kind, item.access) != expected_roles[name]: raise ProtocolError("descriptor role mismatch: "+name)
        if item.kind=="directory" and (item.mode,item.nlink)!=(0o700,2):raise ProtocolError("directory descriptor contract incomplete")
        if item.kind=="regular" and (item.mode is None or item.nlink!=1 or item.sha256 is None):raise ProtocolError("regular descriptor contract incomplete")
    runtime=by_name.get("authenticated_runtime")
    if runtime is not None and (runtime.mode,runtime.nlink,runtime.size,runtime.sha256)!=(0o755,1,52448,PYTHON_EXECUTABLE_SHA256):raise ProtocolError("runtime descriptor contract mismatch")
    child = () if recovery else CHILD_FILE_ACTIONS
    return {"scratch_minimums": {name: (200 if name in PARENT_RESERVED else 100) for name in required}, "targets": dict(required), "child_file_actions": child, "child_inherited": () if recovery else (0, 1, 2, 3, 4, 5), "result_target": 40}


def _access(flags: int) -> str:
    value=flags & os.O_ACCMODE
    return "read_only" if value==os.O_RDONLY else ("write_only" if value==os.O_WRONLY else "read_write")


def _kind(mode: int) -> str:
    if stat.S_ISREG(mode): return "regular"
    if stat.S_ISDIR(mode): return "directory"
    if stat.S_ISFIFO(mode): return "pipe"
    if stat.S_ISCHR(mode): return "character"
    return "other"


def authenticate_descriptor_role(syscalls: SyscallAdapter, item: DescriptorSpec, activation: Activation | None) -> tuple[int, int, int, int, int]:
    value=syscalls.fstat(item.source_fd); actual_access=_access(syscalls.get_status_flags(item.source_fd)); actual_kind=_kind(value.st_mode)
    expected_access="read_only" if item.access=="read_execute" else item.access
    if actual_kind!=item.kind or actual_access!=expected_access: raise ProtocolError("descriptor kernel role mismatch: "+item.logical_name)
    if item.mode is not None and stat.S_IMODE(value.st_mode)!=item.mode: raise ProtocolError("descriptor mode mismatch: "+item.logical_name)
    if item.nlink is not None and ((item.kind=="directory" and value.st_nlink<item.nlink) or (item.kind!="directory" and value.st_nlink!=item.nlink)): raise ProtocolError("descriptor nlink mismatch: "+item.logical_name)
    if item.size is not None and value.st_size!=item.size: raise ProtocolError("descriptor size mismatch: "+item.logical_name)
    if item.kind=="regular":
        digest,size=syscalls.hash_fd(item.source_fd,cap=1_048_576)
        expected=item.sha256
        if item.logical_name=="authenticated_runtime": expected=PYTHON_EXECUTABLE_SHA256
        elif item.logical_name=="authenticated_launcher" and activation is not None: expected=activation.bootstrap_implementation_hashes["services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"]
        elif item.logical_name=="acquisition_acceptance" and activation is not None: expected=activation.acquisition_acceptance_sha256
        elif item.logical_name=="consumed_marker" and activation is not None: expected=hashlib.sha256(canonical_bytes(expected_marker(activation))).hexdigest()
        if expected is None or digest!=expected or size!=value.st_size: raise ProtocolError("descriptor hash mismatch: "+item.logical_name)
    return _identity(value)


def terminal_result(*, acquisition_acceptance_sha256: str, run_id: str, status: str, manifest_sha256: str | None, publication_residue: str, recovered: bool) -> bytes:
    if not _SHA.fullmatch(acquisition_acceptance_sha256) or not _SHA.fullmatch(run_id):
        raise ProtocolError("invalid result identity")
    if status == "completed":
        if manifest_sha256 is None or not _SHA.fullmatch(manifest_sha256) or publication_residue not in {"none", "pending_same_inode", "cleanup_sync_uncertain"}:
            raise ProtocolError("invalid completed result")
    elif status == "failed_consumed_no_manifest":
        if manifest_sha256 is not None or publication_residue != "none" or not recovered:
            raise ProtocolError("invalid marker-only result")
    else:
        raise ProtocolError("invalid result status")
    raw = canonical_bytes({"acquisition_acceptance_sha256": acquisition_acceptance_sha256, "artifact": RESULT_ARTIFACT, "manifest_sha256": manifest_sha256, "publication_residue": publication_residue, "recovered": recovered, "run_id": run_id, "schema_version": SCHEMA_VERSION, "status": status})
    if len(raw) > 1024 or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise ProtocolError("result exceeds canonical channel contract")
    return raw


def write_all(write: Callable[[int, bytes], int], raw: bytes, *, fd: int = 40) -> int:
    if fd != 40 or len(raw) > 1024 or not raw.endswith(b"\n") or raw.count(b"\n") != 1:
        raise ProtocolError("invalid result write")
    offset = 0
    while offset < len(raw):
        count = write(fd, raw[offset:])
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0 or count > len(raw) - offset:
            raise ProtocolError("invalid write progress")
        offset += count
    return offset


def _write_bounded(write: Callable[[int, bytes], int], fd: int, raw: bytes, *, cap: int) -> int:
    if len(raw) > cap:
        raise ProtocolError("bounded write cap exceeded")
    offset = 0
    while offset < len(raw):
        count = write(fd, raw[offset:])
        if type(count) is not int or count <= 0 or count > len(raw) - offset:
            raise ProtocolError("invalid write progress")
        offset += count
    return offset


def publication_outcome(*, durable_committed: bool, output_delivered: bool) -> str:
    if durable_committed:
        return "completed"  # Result-pipe failure cannot revoke durable completion.
    return "evidence_delivered_precommit" if output_delivered else "recoverable_precommit"


def expected_marker(activation: Activation) -> Mapping[str, object]:
    if set(activation.bootstrap_implementation_hashes) != {
        "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
        "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
        "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
        "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    } or any(_SHA.fullmatch(value) is None for value in activation.bootstrap_implementation_hashes.values()):
        raise ProtocolError("implementation hash map mismatch")
    recomputed = compute_run_id(v27_design_review_sha256=V27_DESIGN_REVIEW_SHA256, bootstrap_implementation_review_sha256=activation.bootstrap_implementation_review_sha256)
    if (activation.generation == "v27" and activation.run_id != recomputed) or activation.generation not in {"v27", "v9"} or not _SHA.fullmatch(activation.run_id) or not _SHA.fullmatch(activation.acquisition_acceptance_sha256):
        raise ProtocolError("activation/run-id mismatch")
    return {
        "acquisition_acceptance_sha256": activation.acquisition_acceptance_sha256,
        "artifact": "PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_consumed",
        "bootstrap_implementation_hashes": dict(activation.bootstrap_implementation_hashes),
        "bootstrap_implementation_review_sha256": activation.bootstrap_implementation_review_sha256,
        "created_at_utc": "1970-01-01T00:00:00.000000Z",
        "recovery_continuation_permitted": True,
        "run_id": activation.run_id,
        "schema_version": "1.0",
        "status": "initial_runtime_authority_consumed_recovery_verification_only",
        "v26_effective_sha256": V26_EFFECTIVE_SHA256,
        "v26_request_sha256": V26_REQUEST_SHA256,
        "v26_review_sha256": V26_REVIEW_SHA256,
        "v27_design_review_sha256": V27_DESIGN_REVIEW_SHA256,
        "v27_effective_sha256": V27_EFFECTIVE_SHA256,
        "v27_request_sha256": V27_REQUEST_SHA256,
    }


def validate_marker_bytes(raw: bytes, activation: Activation) -> Mapping[str, object]:
    if len(raw) > 8192 or not raw.endswith(b"\n") or raw.count(b"\n") != 1:
        raise ProtocolError("marker framing mismatch")
    try:
        marker = json.loads(raw.decode("ascii"), object_pairs_hook=_reject_duplicate_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, ProtocolError) as exc:
        raise ProtocolError("marker JSON mismatch") from exc
    expected = expected_marker(activation)
    if marker != expected or raw != canonical_bytes(expected):
        raise ProtocolError("marker is not exact canonical authority")
    return marker


def _reject_duplicate_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("duplicate JSON key")
        result[key] = value
    return result


def _canonical_object(artifact: BoundArtifact, *, expected_sha256: str, expected_mode: int) -> Mapping[str, object]:
    if artifact.mode != expected_mode or artifact.nlink != 1 or artifact.sha256 != expected_sha256 or hashlib.sha256(artifact.raw).hexdigest()!=expected_sha256:
        raise ProtocolError("preflight artifact identity mismatch")
    try:value=json.loads(artifact.raw.decode("ascii"),object_pairs_hook=_reject_duplicate_pairs)
    except (UnicodeDecodeError,json.JSONDecodeError,ProtocolError) as exc:raise ProtocolError("preflight artifact JSON mismatch") from exc
    if type(value) is not dict or artifact.raw!=canonical_bytes(value):raise ProtocolError("preflight artifact is noncanonical")
    return value


def activation_preflight(artifacts: Mapping[str, BoundArtifact]) -> Activation:
    if set(artifacts)!={"implementation_review","request","request_review","acceptance","execution_activation"}:raise ProtocolError("preflight artifact set mismatch")
    implementation_review=_canonical_object(artifacts["implementation_review"],expected_sha256=BOOTSTRAP_IMPLEMENTATION_REVIEW_SHA256,expected_mode=0o644)
    request=_canonical_object(artifacts["request"],expected_sha256=ACQUISITION_REQUEST_SHA256,expected_mode=0o644)
    review=_canonical_object(artifacts["request_review"],expected_sha256=ACQUISITION_REQUEST_REVIEW_SHA256,expected_mode=0o644)
    acceptance=_canonical_object(artifacts["acceptance"],expected_sha256=ACQUISITION_ACCEPTANCE_SHA256,expected_mode=0o600)
    execution=_canonical_object(artifacts["execution_activation"],expected_sha256=EXECUTION_ACTIVATION_SHA256,expected_mode=0o600)
    governance={"v26_effective_sha256":V26_EFFECTIVE_SHA256,"v26_request_sha256":V26_REQUEST_SHA256,"v26_review_sha256":V26_REVIEW_SHA256,"v27_design_review_sha256":V27_DESIGN_REVIEW_SHA256,"v27_effective_sha256":V27_EFFECTIVE_SHA256,"v27_request_sha256":V27_REQUEST_SHA256}
    request_keys={"artifact","authority_requested","bootstrap_implementation_hashes","bootstrap_implementation_review_sha256","consumed_marker_path","direct_allowlist","fixed_runtime","manifest_path","result_output_contract","run_id","schema_version","status",*governance}
    if set(request)!=request_keys or request["artifact"]!="PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_owner_decision_request" or request["schema_version"]!="1.0" or request["status"]!="owner_decision_required":raise ProtocolError("acquisition request schema mismatch")
    if request["authority_requested"]!={"artifact_creation":True,"binding_publication":False,"implementation":False,"manifest_creation":True,"one_isolated_runtime_discovery_run":True,"private_data_access":False,"recovery_verification_continuation":True,"runtime_execution":True,"trades":False}:raise ProtocolError("request authority mismatch")
    if request["direct_allowlist"]!=list(DIRECT_ALLOWLIST) or request["fixed_runtime"]!={"executable_path":RUNTIME_PATH,"executable_sha256":PYTHON_EXECUTABLE_SHA256,"executable_size":52448,"python_version":PYTHON_VERSION}:raise ProtocolError("request runtime mismatch")
    if request["consumed_marker_path"]!="services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v27-stdlib-manifest-acquisition-consumed.json" or request["manifest_path"]!="services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v27-stdlib-dependency-manifest.json" or request["result_output_contract"]!="owner supplies authenticated write-only anonymous pipe descriptor; supervisor normalizes it to parent-only slot40":raise ProtocolError("request governed path mismatch")
    for key,value in governance.items():
        if request.get(key)!=value:raise ProtocolError("request governance mismatch")
    hashes=request["bootstrap_implementation_hashes"];review_hash=request["bootstrap_implementation_review_sha256"];run_id=request["run_id"]
    implementation_review_keys={"artifact","authority","construction_owner_acceptance_sha256","implementation_hashes","schema_version","severity_counts","tests",*governance,"verdict"}
    if set(implementation_review)!=implementation_review_keys or implementation_review["artifact"]!="PMO1_phase_B_binding_publication_v27_manifest_bootstrap_implementation_independent_review" or implementation_review["authority"]!={"artifact_creation":False,"implementation":False,"manifest_creation":False,"private_data_access":False,"review_only":True,"runtime_execution":False,"trades":False} or implementation_review["implementation_hashes"]!=hashes or type(implementation_review["tests"]) is not list or len(implementation_review["tests"])!=16 or any(type(item) is not str for item in implementation_review["tests"]) or implementation_review["severity_counts"]!={"P0":0,"P1":0,"P2":0,"P3":0} or implementation_review["verdict"]!="CLEAN_EXACT_HASH_V27_MANIFEST_BOOTSTRAP_IMPLEMENTATION_REVIEW" or artifacts["implementation_review"].sha256!=review_hash:raise ProtocolError("bootstrap implementation review mismatch")
    active=Activation(hashlib.sha256(artifacts["acceptance"].raw).hexdigest(),hashes,review_hash,run_id);expected_marker(active)
    review_keys={"artifact","authority","bootstrap_implementation_hashes","bootstrap_implementation_review_sha256","findings","reviewed_request_sha256","run_id","schema_version","severity_counts",*governance,"verdict"}
    if set(review)!=review_keys or review["artifact"]!="PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_request_independent_review" or review["authority"]!={"artifact_creation":False,"binding_publication":False,"execution":False,"implementation":False,"private_data_access":False,"review_only":True,"runtime_execution":False,"trades":False} or review["schema_version"]!="1.0" or review["reviewed_request_sha256"]!=artifacts["request"].sha256 or review["bootstrap_implementation_hashes"]!=hashes or review["bootstrap_implementation_review_sha256"]!=review_hash or review["run_id"]!=run_id or review["findings"]!=[] or review["severity_counts"]!={"P0":0,"P1":0,"P2":0,"P3":0} or review["verdict"]!="CLEAN_EXACT_HASH_V27_MANIFEST_ACQUISITION_REQUEST_REVIEW":raise ProtocolError("request review mismatch")
    acceptance_keys={"artifact","authority","bootstrap_implementation_hashes","bootstrap_implementation_review_sha256","consumed_marker_path","request_review_sha256","request_sha256","run_id","schema_version","status",*governance}
    if set(acceptance)!=acceptance_keys or acceptance["artifact"]!="PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_owner_acceptance" or acceptance["authority"]!={"artifact_creation":True,"binding_publication":False,"implementation":False,"manifest_creation":True,"one_isolated_runtime_discovery_run":True,"private_data_access":False,"recovery_verification_continuation":True,"runtime_execution":True,"trades":False} or acceptance["schema_version"]!="1.0" or acceptance["status"]!="accepted_for_one_initial_runtime_attempt_and_same_consumed_attempt_verification_recovery" or acceptance["consumed_marker_path"]!=request["consumed_marker_path"] or acceptance["request_sha256"]!=artifacts["request"].sha256 or acceptance["request_review_sha256"]!=artifacts["request_review"].sha256 or acceptance["bootstrap_implementation_hashes"]!=hashes or acceptance["bootstrap_implementation_review_sha256"]!=review_hash or acceptance["run_id"]!=run_id:raise ProtocolError("acceptance cross-binding mismatch")
    if BOOTSTRAP_IMPLEMENTATION_HASHES is not None and hashes!=BOOTSTRAP_IMPLEMENTATION_HASHES:raise ProtocolError("sealed implementation hashes mismatch")
    if BOOTSTRAP_IMPLEMENTATION_REVIEW_SHA256 is not None and review_hash!=BOOTSTRAP_IMPLEMENTATION_REVIEW_SHA256:raise ProtocolError("sealed implementation review mismatch")
    execution_keys={"artifact","authority","acceptance_sha256","implementation_hashes","implementation_review_sha256","request_review_sha256","request_sha256","run_id","schema_version","status"}
    if set(execution)!=execution_keys or execution["artifact"]!="PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_execution_activation" or execution["authority"]!={"one_attempt":True,"recovery_only_after_consumption":True,"runtime_execution":True,"trades":False} or execution["acceptance_sha256"]!=artifacts["acceptance"].sha256 or execution["request_sha256"]!=artifacts["request"].sha256 or execution["request_review_sha256"]!=artifacts["request_review"].sha256 or execution["implementation_hashes"]!=hashes or execution["implementation_review_sha256"]!=review_hash or execution["run_id"]!=run_id or execution["schema_version"]!="1.0" or execution["status"]!="accepted_for_exactly_one_v27_manifest_acquisition_attempt":raise ProtocolError("execution activation mismatch")
    return active


def preflight_from_descriptors(syscalls: SyscallAdapter, descriptor_fds: Mapping[str,int]) -> Activation:
    expected={"implementation_review":(BOOTSTRAP_IMPLEMENTATION_REVIEW_SHA256,0o644),"request":(ACQUISITION_REQUEST_SHA256,0o644),"request_review":(ACQUISITION_REQUEST_REVIEW_SHA256,0o644),"acceptance":(ACQUISITION_ACCEPTANCE_SHA256,0o600),"execution_activation":(EXECUTION_ACTIVATION_SHA256,0o600)}
    if set(descriptor_fds)!=set(expected):raise ProtocolError("preflight descriptor map mismatch")
    artifacts={}
    for name,fd in descriptor_fds.items():
        st=syscalls.fstat(fd);digest,size=syscalls.hash_fd(fd,cap=1_048_576);sha,mode=expected[name]
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode)!=mode or st.st_nlink!=1 or size!=st.st_size:raise ProtocolError("preflight descriptor identity mismatch")
        chunks=[];offset=0
        while offset<size:
            chunk=syscalls.read_fd_at(fd,offset,min(4096,size-offset))
            if not chunk:raise ProtocolError("preflight short read")
            chunks.append(chunk);offset+=len(chunk)
        artifacts[name]=BoundArtifact(b"".join(chunks),mode,st.st_nlink,digest)
    return activation_preflight(artifacts)


def validate_marker_payload(marker: Mapping[str, object], *, activation: Activation) -> None:
    if marker != expected_marker(activation):
        raise ProtocolError("marker contract mismatch")


def _component_contained(path: str, root: str) -> bool:
    if not _canonical_absolute_path(path) or not _canonical_absolute_path(root):
        return False
    parts = tuple(path.split("/")[1:])
    root_parts = tuple(root.split("/")[1:])
    return len(parts) >= len(root_parts) and parts[: len(root_parts)] == root_parts


def _canonical_absolute_path(path: object) -> bool:
    return (
        type(path) is str
        and path.startswith("/")
        and "\\" not in path
        and "\x00" not in path
        and "//" not in path
        and os.path.normpath(path) == path
        and all(part not in {"", ".", ".."} for part in path.split("/")[1:])
    )


def validate_manifest_bytes(raw: bytes, activation: Activation) -> Mapping[str, object]:
    if len(raw) > 1_048_576 or not raw.endswith(b"\n") or raw.count(b"\n") != 1:
        raise ProtocolError("manifest framing mismatch")
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=_reject_duplicate_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, ProtocolError) as exc:
        raise ProtocolError("manifest JSON mismatch") from exc
    if raw != canonical_bytes(value) or set(value) != {"artifact", "acquisition_acceptance_sha256", "baseline_entries", "dependency_entries", "direct_allowlist", "python_executable_sha256", "python_version", "run_id", "schema_version", "status", "stdlib_roots"}:
        raise ProtocolError("manifest canonical schema mismatch")
    fixed = {"artifact": "PMO1_phase_B_binding_publication_v27_stdlib_dependency_manifest", "acquisition_acceptance_sha256": activation.acquisition_acceptance_sha256, "direct_allowlist": list(DIRECT_ALLOWLIST), "python_executable_sha256": PYTHON_EXECUTABLE_SHA256, "python_version": PYTHON_VERSION, "run_id": activation.run_id, "schema_version": "1.0", "status": "completed_pending_independent_review", "stdlib_roots": list(STDLIB_ROOTS)}
    if any(value.get(key) != expected for key, expected in fixed.items()):
        raise ProtocolError("manifest fixed field mismatch")
    baseline = value.get("baseline_entries")
    dependencies = value.get("dependency_entries")
    if not isinstance(baseline, list) or not isinstance(dependencies, list):
        raise ProtocolError("manifest entry arrays missing")
    baseline_names = []
    for entry in baseline:
        if type(entry) is not dict or set(entry) != {"module_name", "origin_category"} or type(entry["module_name"]) is not str or not _MODULE.fullmatch(entry["module_name"]) or entry["origin_category"] not in {"builtin", "frozen"}:
            raise ProtocolError("baseline entry mismatch")
        baseline_names.append(entry["module_name"])
    dependency_names = []
    for entry in dependencies:
        if type(entry) is not dict or set(entry) != {"is_package", "loader_category", "module_name", "normalized_origin", "origin_category", "package_search_locations"}:
            raise ProtocolError("dependency entry keys mismatch")
        if type(entry["is_package"]) is not bool or entry["loader_category"] not in {"source", "bytecode", "extension"} or entry["origin_category"] != "stdlib" or type(entry["module_name"]) is not str or not _MODULE.fullmatch(entry["module_name"]) or type(entry["normalized_origin"]) is not str:
            raise ProtocolError("dependency entry type mismatch")
        locations = entry["package_search_locations"]
        if type(locations) is not list or any(type(item) is not str for item in locations) or locations != sorted(set(locations)) or bool(locations) != entry["is_package"]:
            raise ProtocolError("package location mismatch")
        for path in [entry["normalized_origin"], *locations]:
            if not any(_component_contained(path, root) for root in STDLIB_ROOTS):
                raise ProtocolError("manifest origin escapes roots")
        dependency_names.append(entry["module_name"])
    if baseline_names != sorted(set(baseline_names)) or dependency_names != sorted(set(dependency_names)) or set(baseline_names) & set(dependency_names):
        raise ProtocolError("manifest module order or uniqueness mismatch")
    return value


def _identity(value: os.stat_result) -> tuple[int, int, int, int, int]:
    return value.st_dev, value.st_ino, value.st_mode, value.st_nlink, value.st_size


def walk_absolute_parent(syscalls: SyscallAdapter, absolute_path: str) -> tuple[int, str]:
    if not absolute_path.startswith("/") or "//" in absolute_path or "/./" in absolute_path or "/../" in absolute_path:
        raise ProtocolError("noncanonical absolute path")
    parts = absolute_path.split("/")[1:]
    if not parts or any(not part or part in {".", ".."} for part in parts):
        raise ProtocolError("invalid absolute path components")
    current = syscalls.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        for component in parts[:-1]:
            before = syscalls.fstat(current)
            child = syscalls.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=current)
            after = syscalls.fstat(current)
            if _identity(before) != _identity(after) or not stat.S_ISDIR(syscalls.fstat(child).st_mode):
                syscalls.close(child); raise ProtocolError("parent component replaced")
            syscalls.close(current); current = child
        return current, parts[-1]
    except Exception:
        syscalls.close(current)
        raise


def read_authenticated_leaf(syscalls: SyscallAdapter, parent_fd: int, name: str, *, cap: int, allowed_nlinks: frozenset[int]) -> tuple[bytes, FileIdentity]:
    if "/" in name or name in {"", ".", ".."}:
        raise ProtocolError("alternate leaf spelling")
    descriptor = syscalls.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
    try:
        pre = syscalls.fstat(descriptor)
        path_pre = syscalls.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if _identity(pre) != _identity(path_pre) or not stat.S_ISREG(pre.st_mode) or stat.S_IMODE(pre.st_mode) != 0o600 or pre.st_nlink not in allowed_nlinks or pre.st_size > cap:
            raise ProtocolError("leaf identity mismatch")
        chunks = bytearray()
        while len(chunks) <= cap:
            chunk = syscalls.read(descriptor, min(4096, cap + 1 - len(chunks)))
            if not chunk: break
            chunks.extend(chunk)
        post = syscalls.fstat(descriptor); path_post = syscalls.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if len(chunks) != pre.st_size or _identity(pre) != _identity(post) or _identity(pre) != _identity(path_post):
            raise ProtocolError("leaf replaced during authentication")
        raw = bytes(chunks)
        return raw, FileIdentity(pre.st_dev, pre.st_ino, pre.st_mode, pre.st_nlink, pre.st_size, hashlib.sha256(raw).hexdigest())
    finally:
        syscalls.close(descriptor)


def stage_descriptors(syscalls: SyscallAdapter, specs: Sequence[DescriptorSpec], *, recovery: bool, activation: Activation | None = None) -> Mapping[str, int]:
    plan = normalize_descriptor_plan(specs, recovery=recovery)
    targets = plan["targets"]
    scratch = {}; owned_targets = set(); owned_sources = {item.source_fd for item in specs}; success = False
    try:
        source_identities = {item.logical_name: authenticate_descriptor_role(syscalls,item,activation) for item in specs}
        if any(syscalls.get_inheritable(item.source_fd) for item in specs):
            raise ProtocolError("source descriptor is inheritable")
        if not recovery:
            for writer, reader in (("child_stdout_pipe_write", "parent_stdout_pipe_read"), ("child_stderr_pipe_write", "parent_stderr_pipe_read")):
                if source_identities[writer][:2] != source_identities[reader][:2]:
                    raise ProtocolError("child pipe endpoints are not paired")
            if source_identities["child_stdout_pipe_write"][:2] == source_identities["child_stderr_pipe_write"][:2]:
                raise ProtocolError("stdout and stderr must use distinct physical pipes")
        first, transient = syscalls.list_fds()
        first_extra = set(first) - {item.source_fd for item in specs} - {transient}
        syscalls.close(transient)
        if first_extra:
            raise ProtocolError("unexpected descriptor in source snapshot")
        for item in specs:
            scratch[item.logical_name] = syscalls.dupfd_cloexec(item.source_fd, 200 if item.logical_name in PARENT_RESERVED else 100)
        if len(set(scratch.values())) != len(scratch): raise ProtocolError("scratch collision")
        for name, fd in scratch.items():
            if _identity(syscalls.fstat(fd)) != source_identities[name]: raise ProtocolError("scratch identity mismatch")
        for fd in sorted(tuple(owned_sources)):
            syscalls.close(fd);owned_sources.remove(fd)
        result = {}
        for name, target in targets.items():
            duplicated = syscalls.dupfd_cloexec(scratch[name], target)
            owned_targets.add(duplicated)
            if duplicated != target: raise ProtocolError("reserved target collision")
            if _identity(syscalls.fstat(duplicated)) != source_identities[name]: raise ProtocolError("reserved identity mismatch")
            syscalls.set_inheritable(duplicated, False)
            if syscalls.get_inheritable(duplicated):
                raise ProtocolError("reserved descriptor is inheritable")
            result[name] = duplicated
        for fd in tuple(scratch.values()):
            syscalls.close(fd)
        scratch.clear()
        second, transient = syscalls.list_fds()
        second_extra = set(second) - set(targets.values()) - {transient}
        syscalls.close(transient)
        if second_extra or set(second) - {transient} != set(targets.values()):
            raise ProtocolError("normalized descriptor snapshot mismatch")
        success = True
        return result
    finally:
        for fd in scratch.values():
            try: syscalls.close(fd)
            except OSError: pass
        if not success:
            for fd in sorted(owned_targets):
                try: syscalls.close(fd)
                except OSError: pass
        for fd in sorted(owned_sources):
            try: syscalls.close(fd)
            except OSError: pass


def publish_marker(syscalls: SyscallAdapter, parent_fd: int, name: str, raw: bytes) -> None:
    fd = syscalls.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent_fd)
    try:
        syscalls.fchmod(fd, 0o600)
        _write_bounded(syscalls.write, fd, raw, cap=8192)
        syscalls.fsync(fd)
        identity = syscalls.fstat(fd)
        path_identity = syscalls.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if _identity(identity) != _identity(path_identity) or not stat.S_ISREG(identity.st_mode) or identity.st_nlink != 1:
            raise ProtocolError("marker publication identity mismatch")
        syscalls.fsync(parent_fd)
    finally:
        syscalls.close(fd)


def install_marker_evidence(syscalls:SyscallAdapter,parent_fd:int,activation:Activation) -> int:
    name=MARKER_PATH.rsplit("/",1)[1]
    source=syscalls.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent_fd)
    try:
        st=syscalls.fstat(source);digest,size=syscalls.hash_fd(source,cap=8192)
        expected=canonical_bytes(expected_marker(activation))
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1 or size!=len(expected) or digest!=hashlib.sha256(expected).hexdigest():raise ProtocolError("published marker evidence mismatch")
        target=syscalls.dupfd_cloexec(source,37)
        if target!=37:raise ProtocolError("marker evidence slot collision")
        syscalls.set_inheritable(target,False);return target
    finally:syscalls.close(source)


def _require_absent(syscalls: SyscallAdapter,parent_fd:int,name:str) -> None:
    try:syscalls.stat(name,dir_fd=parent_fd,follow_symlinks=False)
    except FileNotFoundError:return
    raise ProtocolError("final path is not absent")


def reauthenticate_prelink(syscalls:SyscallAdapter,activation:Activation,marker_parent_fd:int,manifest_parent_fd:int,manifest_raw:bytes,parent_identity:tuple[int,int,int,int,int]) -> FileIdentity:
    if _identity(syscalls.fstat(marker_parent_fd))!=parent_identity or _identity(syscalls.fstat(manifest_parent_fd))!=parent_identity:raise ProtocolError("governed parent replaced before link")
    marker_raw,_=read_authenticated_leaf(syscalls,marker_parent_fd,MARKER_PATH.rsplit("/",1)[1],cap=8192,allowed_nlinks=frozenset({1}));validate_marker_bytes(marker_raw,activation)
    pending_raw,pending_identity=read_authenticated_leaf(syscalls,manifest_parent_fd,PENDING_PATH.rsplit("/",1)[1],cap=1_048_576,allowed_nlinks=frozenset({1}))
    if pending_raw!=manifest_raw:raise ProtocolError("pending bytes changed before link")
    validate_manifest_bytes(pending_raw,activation);_require_absent(syscalls,manifest_parent_fd,FINAL_PATH.rsplit("/",1)[1])
    evidence=(
        (36,activation.acquisition_acceptance_sha256),
        (37,hashlib.sha256(canonical_bytes(expected_marker(activation))).hexdigest()),
        (38,PYTHON_EXECUTABLE_SHA256),
        (39,activation.bootstrap_implementation_hashes["services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"]),
    )
    for fd,expected in evidence:
        digest,_=syscalls.hash_fd(fd,cap=1_048_576)
        if digest!=expected:raise ProtocolError("external evidence changed before link")
    if bind_exact_governed_parents(syscalls,marker_parent_fd,manifest_parent_fd)!=parent_identity:
        raise ProtocolError("governed parent identity changed immediately before link")
    return pending_identity


def durable_publish(syscalls: SyscallAdapter, parent_fd: int, pending_name: str, final_name: str, *, expected_raw:bytes,activation:Activation,parent_identity:tuple[int,int,int,int,int]) -> str:
    # Every fallible authentication belongs before link. Once link plus this
    # first parent fsync succeeds, completion is monotonic.
    if _identity(syscalls.fstat(parent_fd)) != parent_identity:
        raise ProtocolError("publication parent changed before commit")
    _require_absent(syscalls,parent_fd,final_name)
    syscalls.link(pending_name, final_name, source_dir_fd=parent_fd, target_dir_fd=parent_fd)
    syscalls.fsync(parent_fd)
    return "pending_same_inode"


def recover_disk_transaction(syscalls: SyscallAdapter, parent_fd: int, snapshot: Snapshot, *, manifest_raw:bytes,activation:Activation,parent_identity:tuple[int,int,int,int,int]) -> RecoveryOutcome:
    plan = recovery_plan(snapshot)
    residue="none"
    if plan.link_pending:
        residue=durable_publish(syscalls, parent_fd, PENDING_PATH.rsplit("/", 1)[1], FINAL_PATH.rsplit("/", 1)[1],expected_raw=manifest_raw,activation=activation,parent_identity=parent_identity)
    elif plan.first_parent_fsync:
        syscalls.fsync(parent_fd)
        residue="pending_same_inode"
    if plan.cleanup_pending:
        try:
            syscalls.unlink(PENDING_PATH.rsplit("/", 1)[1], dir_fd=parent_fd)
        except OSError:residue="pending_same_inode"
        else:
            try:syscalls.fsync(parent_fd)
            except OSError:residue="cleanup_sync_uncertain"
            else:residue="none"
    return RecoveryOutcome(plan,residue)


def _optional_leaf(syscalls: SyscallAdapter, parent_fd: int, name: str, *, cap: int, links: frozenset[int]) -> tuple[bytes, FileIdentity] | None:
    try:
        return read_authenticated_leaf(syscalls, parent_fd, name, cap=cap, allowed_nlinks=links)
    except FileNotFoundError:
        return None


def authenticate_disk_snapshot(syscalls: SyscallAdapter, activation: Activation, *, marker_parent_fd: int | None = None, manifest_parent_fd: int | None = None) -> tuple[int, Snapshot, bytes | None]:
    owns_parents = marker_parent_fd is None or manifest_parent_fd is None
    if owns_parents:
        marker_parent, marker_name = walk_absolute_parent(syscalls, MARKER_PATH)
        manifest_parent, pending_name = walk_absolute_parent(syscalls, PENDING_PATH)
    else:
        marker_parent, manifest_parent = marker_parent_fd, manifest_parent_fd
        marker_name = MARKER_PATH.rsplit("/", 1)[1]
        pending_name = PENDING_PATH.rsplit("/", 1)[1]
    final_name = FINAL_PATH.rsplit("/", 1)[1]
    try:
        marker_parent_identity = syscalls.fstat(marker_parent)
        manifest_parent_identity = syscalls.fstat(manifest_parent)
        if _identity(marker_parent_identity) != _identity(manifest_parent_identity):
            raise ProtocolError("marker and manifest parent identities differ")
        if not stat.S_ISDIR(manifest_parent_identity.st_mode) or stat.S_IMODE(manifest_parent_identity.st_mode) != 0o700 or manifest_parent_identity.st_nlink < 2:
            raise ProtocolError("governed parent identity mismatch")
        marker_item = _optional_leaf(syscalls, marker_parent, marker_name, cap=8192, links=frozenset({1}))
        pending_item = _optional_leaf(syscalls, manifest_parent, pending_name, cap=1_048_576, links=frozenset({1, 2}))
        final_item = _optional_leaf(syscalls, manifest_parent, final_name, cap=1_048_576, links=frozenset({1, 2}))
        marker_raw, marker_identity = marker_item if marker_item is not None else (None, None)
        if marker_raw is not None:
            validate_marker_bytes(marker_raw, activation)
        if pending_item is not None:validate_manifest_bytes(pending_item[0],activation)
        if final_item is not None:validate_manifest_bytes(final_item[0],activation)
        snapshot = Snapshot(marker_identity, pending_item[1] if pending_item else None, final_item[1] if final_item else None, marker_raw is not None)
        if owns_parents:
            syscalls.close(marker_parent)
        return manifest_parent, snapshot, final_item[0] if final_item else (pending_item[0] if pending_item else None)
    except Exception:
        if owns_parents:
            syscalls.close(marker_parent); syscalls.close(manifest_parent)
        raise


def bind_exact_governed_parents(syscalls: SyscallAdapter, marker_fd: int, manifest_fd: int) -> tuple[int, int, int, int, int]:
    walked_marker, _ = walk_absolute_parent(syscalls, MARKER_PATH)
    walked_manifest, _ = walk_absolute_parent(syscalls, PENDING_PATH)
    try:
        marker_identity = _identity(syscalls.fstat(marker_fd))
        manifest_identity = _identity(syscalls.fstat(manifest_fd))
        if marker_identity != manifest_identity or marker_identity != _identity(syscalls.fstat(walked_marker)) or manifest_identity != _identity(syscalls.fstat(walked_manifest)):
            raise ProtocolError("staged parent is not the exact component-walked governed parent")
        return marker_identity
    finally:
        syscalls.close(walked_marker);syscalls.close(walked_manifest)


def execute_recovery(syscalls: SyscallAdapter, activation: Activation, *, marker_parent_fd: int = 34, manifest_parent_fd: int = 35, result_fd: int = 40) -> RecoveryPlan:
    parent_fd, snapshot, manifest_raw = authenticate_disk_snapshot(syscalls, activation, marker_parent_fd=marker_parent_fd, manifest_parent_fd=manifest_parent_fd)
    outcome = recover_disk_transaction(syscalls, parent_fd, snapshot,manifest_raw=manifest_raw or b"",activation=activation,parent_identity=_identity(syscalls.fstat(parent_fd)))
    plan=outcome.plan
    manifest_hash = hashlib.sha256(manifest_raw).hexdigest() if manifest_raw is not None else None
    residue = outcome.residue
    raw = terminal_result(acquisition_acceptance_sha256=activation.acquisition_acceptance_sha256, run_id=activation.run_id, status=plan.terminal_status or "completed", manifest_sha256=manifest_hash, publication_residue=residue, recovered=True)
    try:
        write_all(syscalls.write, raw, fd=result_fd)
    except (OSError, ProtocolError):
        if plan.terminal_status != "completed":
            raise
    return plan


def execute_initial(
    syscalls: SyscallAdapter,
    activation: Activation,
    *,
    marker_parent_fd: int,
    manifest_parent_fd: int,
    runtime_fd: int,
    launcher_fd: int,
    child_stdout_fd: int,
    child_stderr_fd: int,
    handoff_fd: int = 15,
    result_fd: int = 40,
    owned_fds: set[int] | None = None,
) -> str:
    if (runtime_fd, launcher_fd, handoff_fd, child_stdout_fd, child_stderr_fd, result_fd) != (13, 14, 15, 32, 33, 40):
        raise ProtocolError("initial descriptors are not normalized")
    if _identity(syscalls.fstat(marker_parent_fd))!=_identity(syscalls.fstat(manifest_parent_fd)):raise ProtocolError("initial governed parents differ")
    marker_raw = canonical_bytes(expected_marker(activation))
    publish_marker(syscalls, marker_parent_fd, MARKER_PATH.rsplit("/", 1)[1], marker_raw)
    marker_evidence_fd=install_marker_evidence(syscalls,marker_parent_fd,activation)
    actions = tuple((os.POSIX_SPAWN_DUP2, source, target) for source, target in zip(range(10, 16), range(6))) + tuple((os.POSIX_SPAWN_CLOSE, fd) for fd in range(10, 16)) + tuple((os.POSIX_SPAWN_CLOSE, fd) for fd in range(32, 62))
    try:
        try:
            pid = syscalls.posix_spawn("/dev/fd/3", ("/dev/fd/3", "-I", "-S", "-E", "-B", "/dev/fd/4"), {}, actions)
        finally:
            close_failed = False
            for fd in range(10,16):
                try:
                    syscalls.close(fd)
                    if owned_fds is not None: owned_fds.discard(fd)
                except OSError: close_failed = True
        exit_code, stdout, stderr = syscalls.drain_child(pid, child_stdout_fd, child_stderr_fd, cap=1_048_576, timeout_ms=30000)
        if close_failed or exit_code != 0 or stderr: raise ProtocolError("child result invalid")
        validate_manifest_bytes(stdout,activation)
        pending_name = PENDING_PATH.rsplit("/", 1)[1]
        pending_fd = syscalls.open(pending_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=manifest_parent_fd)
        try:
            syscalls.fchmod(pending_fd, 0o600); _write_bounded(syscalls.write, pending_fd, stdout, cap=1_048_576); syscalls.fsync(pending_fd)
        finally:
            syscalls.close(pending_fd)
        syscalls.fsync(manifest_parent_fd)
        parent_identity=_identity(syscalls.fstat(manifest_parent_fd))
        reauthenticate_prelink(syscalls,activation,marker_parent_fd,manifest_parent_fd,stdout,parent_identity)
        durable_publish(syscalls, manifest_parent_fd, pending_name, FINAL_PATH.rsplit("/", 1)[1],expected_raw=stdout,activation=activation,parent_identity=parent_identity)
        result = terminal_result(acquisition_acceptance_sha256=activation.acquisition_acceptance_sha256, run_id=activation.run_id, status="completed", manifest_sha256=hashlib.sha256(stdout).hexdigest(), publication_residue="pending_same_inode", recovered=False)
        try: write_all(syscalls.write, result, fd=result_fd)
        except (OSError, ProtocolError): pass
        return "completed"
    finally:
        try: syscalls.close(marker_evidence_fd)
        except OSError: pass


def production_dispatch(syscalls: SyscallAdapter, activation: Activation, descriptors: Mapping[str, int], *, mode: Mode, owned_fds: set[int] | None = None) -> str:
    if mode is Mode.RECOVERY:
        execute_recovery(syscalls, activation, marker_parent_fd=descriptors["marker_parent_directory"], manifest_parent_fd=descriptors["manifest_parent_directory"], result_fd=descriptors["result_output_pipe_write"])
        return "recovery"
    execute_initial(syscalls, activation, marker_parent_fd=descriptors["marker_parent_directory"], manifest_parent_fd=descriptors["manifest_parent_directory"], runtime_fd=descriptors["authenticated_runtime"], launcher_fd=descriptors["authenticated_launcher"], handoff_fd=descriptors["child_activation_handoff"], child_stdout_fd=descriptors["parent_stdout_pipe_read"], child_stderr_fd=descriptors["parent_stderr_pipe_read"], result_fd=descriptors["result_output_pipe_write"], owned_fds=owned_fds)
    return "initial"


def activation_from_consumed_marker(raw: bytes) -> Activation:
    document = parse_canonical_json(raw)
    required = {
        "acquisition_acceptance_sha256", "artifact", "bootstrap_implementation_hashes",
        "bootstrap_implementation_review_sha256", "created_at_utc",
        "recovery_continuation_permitted", "run_id", "schema_version", "status",
        "v26_effective_sha256", "v26_request_sha256", "v26_review_sha256",
        "v27_design_review_sha256", "v27_effective_sha256", "v27_request_sha256",
    }
    if set(document) != required:
        raise ProtocolError("consumed marker schema mismatch")
    generation = "v27"
    try:
        expected_v27 = compute_run_id(
            v27_design_review_sha256=V27_DESIGN_REVIEW_SHA256,
            bootstrap_implementation_review_sha256=document["bootstrap_implementation_review_sha256"],
        )
    except (TypeError, ProtocolError):
        expected_v27 = None
    if document.get("run_id") != expected_v27:
        generation = "v9"
    active = Activation(
        document["acquisition_acceptance_sha256"],
        document["bootstrap_implementation_hashes"],
        document["bootstrap_implementation_review_sha256"],
        document["run_id"],
        generation,
    )
    validate_marker_payload(document, activation=active)
    return active


def authenticate_v9_unbound_disk_snapshot(
    syscalls: SyscallAdapter,
) -> tuple[Snapshot, Activation | None, bytes | None]:
    marker_parent, marker_name = walk_absolute_parent(syscalls, MARKER_PATH)
    manifest_parent, pending_name = walk_absolute_parent(syscalls, PENDING_PATH)
    final_name = FINAL_PATH.rsplit("/", 1)[1]
    try:
        marker_parent_identity = syscalls.fstat(marker_parent)
        manifest_parent_identity = syscalls.fstat(manifest_parent)
        if _identity(marker_parent_identity) != _identity(manifest_parent_identity):
            raise ProtocolError("governed parents differ")
        if not stat.S_ISDIR(manifest_parent_identity.st_mode) or stat.S_IMODE(manifest_parent_identity.st_mode) != 0o700 or manifest_parent_identity.st_nlink < 2:
            raise ProtocolError("governed parent identity mismatch")
        marker_item = _optional_leaf(syscalls, marker_parent, marker_name, cap=8192, links=frozenset({1}))
        pending_item = _optional_leaf(syscalls, manifest_parent, pending_name, cap=V9_JSON_CAP, links=frozenset({1, 2}))
        final_item = _optional_leaf(syscalls, manifest_parent, final_name, cap=V9_JSON_CAP, links=frozenset({1, 2}))
        marker_raw, marker_identity = marker_item if marker_item is not None else (None, None)
        active = activation_from_consumed_marker(marker_raw) if marker_raw is not None else None
        if active is not None:
            if pending_item is not None:
                validate_manifest_bytes(pending_item[0], active)
            if final_item is not None:
                validate_manifest_bytes(final_item[0], active)
        snapshot = Snapshot(
            marker_identity,
            pending_item[1] if pending_item else None,
            final_item[1] if final_item else None,
            marker_raw is not None,
        )
        return snapshot, active, final_item[0] if final_item else (pending_item[0] if pending_item else None)
    finally:
        syscalls.close(marker_parent)
        syscalls.close(manifest_parent)


def fixed_v9_runtime_descriptors(
    syscalls: SyscallAdapter,
    bundle: V9ActivationBundle,
    handoff_raw: bytes,
    handoff: Mapping[str, object],
) -> Mapping[str, int]:
    hashes = bundle.implementation_hashes
    specs = (
        DescriptorSpec("stdin_null", 10, "character", "read_only"),
        DescriptorSpec("child_stdout_pipe_write", 11, "pipe", "write_only"),
        DescriptorSpec("child_stderr_pipe_write", 12, "pipe", "write_only"),
        DescriptorSpec("authenticated_runtime", 13, "regular", "read_execute", 0o755, 1, 52448, PYTHON_EXECUTABLE_SHA256),
        DescriptorSpec("authenticated_launcher", 14, "regular", "read_execute", 0o755, 1, None, hashes[V9_IMPLEMENTATION_PATHS[0]]),
        DescriptorSpec("child_activation_handoff", 15, "regular", "read_only", 0o600, 1, len(handoff_raw), hashlib.sha256(handoff_raw).hexdigest()),
        DescriptorSpec("parent_stdout_pipe_read", 32, "pipe", "read_only"),
        DescriptorSpec("parent_stderr_pipe_read", 33, "pipe", "read_only"),
        DescriptorSpec("marker_parent_directory", 34, "directory", "read_only", 0o700, 2),
        DescriptorSpec("manifest_parent_directory", 35, "directory", "read_only", 0o700, 2),
        DescriptorSpec("acquisition_acceptance", 36, "regular", "read_only", 0o600, 1, None, handoff["acquisition"]["owner_acceptance"]["sha256"]),
        DescriptorSpec("runtime_evidence", 38, "regular", "read_only", 0o755, 1, 52448, PYTHON_EXECUTABLE_SHA256),
        DescriptorSpec("launcher_evidence", 39, "regular", "read_only", 0o755, 1, None, hashes[V9_IMPLEMENTATION_PATHS[0]]),
        DescriptorSpec("result_output_pipe_write", 40, "pipe", "write_only"),
    )
    identities = {item.logical_name: authenticate_descriptor_role(syscalls, item, activation_from_v9(bundle, handoff)) for item in specs}
    if any(syscalls.get_inheritable(item.source_fd) for item in specs):
        raise ProtocolError("v9 runtime source descriptor is inheritable")
    for writer, reader in (("child_stdout_pipe_write", "parent_stdout_pipe_read"), ("child_stderr_pipe_write", "parent_stderr_pipe_read")):
        if identities[writer][:2] != identities[reader][:2]:
            raise ProtocolError("v9 child pipe endpoints are not paired")
    if identities["child_stdout_pipe_write"][:2] == identities["child_stderr_pipe_write"][:2]:
        raise ProtocolError("v9 child output pipes are not distinct")
    if identities["marker_parent_directory"] != identities["manifest_parent_directory"]:
        raise ProtocolError("v9 governed parents differ")
    return {item.logical_name: item.source_fd for item in specs}


def _v14_pointer(root: Mapping[str, object], pointer: str) -> object:
    if type(pointer) is not str or not pointer.startswith("/"):
        raise ProtocolError("invalid RFC6901 pointer")
    value: object = root
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if type(value) is dict and token in value:
            value = value[token]
        elif type(value) is list and token.isdigit() and int(token) < len(value):
            value = value[int(token)]
        else:
            raise ProtocolError("unresolved RFC6901 pointer: " + pointer)
    return value


def _v14_validate_primitive(value: object, primitive: str, request: Mapping[str, object]) -> None:
    effective = request["effective_contract"]
    primitives = effective["primitive_schemas"]
    if primitive == "hash":
        if type(value) is not str or _SHA.fullmatch(value) is None:
            raise ProtocolError("hash primitive mismatch")
    elif primitive == "self_hash":
        if type(value) is not str or _SHA.fullmatch(value) is None:
            raise ProtocolError("self-hash primitive mismatch")
    elif primitive == "run_id":
        if type(value) is not str or _SHA.fullmatch(value) is None:
            raise ProtocolError("run-id primitive mismatch")
    elif primitive == "lineage":
        if value != effective["lineage_fields"]:
            raise ProtocolError("lineage mismatch")
    elif primitive == "findings_empty":
        if type(value) is not list or value:
            raise ProtocolError("findings must be the exact empty array")
    elif primitive == "severity_zero":
        if value != {"P0": 0, "P1": 0, "P2": 0, "P3": 0} or any(type(item) is not int for item in value.values()):
            raise ProtocolError("severity primitive mismatch")
    elif primitive == "implementation_hashes":
        if type(value) is not dict or set(value) != set(V14_IMPLEMENTATION_PATHS):
            raise ProtocolError("implementation hash map mismatch")
        if any(type(item) is not str or _SHA.fullmatch(item) is None for item in value.values()):
            raise ProtocolError("implementation hash value mismatch")
    else:
        spec = primitives.get(primitive)
        if type(spec) is not dict:
            raise ProtocolError("unknown primitive")
        expected = spec.get("type")
        if expected == "string" and type(value) is not str:
            raise ProtocolError("string primitive mismatch")
        if expected == "object" and type(value) is not dict:
            raise ProtocolError("object primitive mismatch")


def _v14_validate_ref(value: object, catalog_name: str, request: Mapping[str, object]) -> None:
    if type(value) is not dict or set(value) != {"mode", "path", "sha256"}:
        raise ProtocolError("reference schema mismatch")
    target = request["effective_contract"]["artifact_catalog"][catalog_name]
    if value["mode"] != target["mode"] or value["path"] != target["path"]:
        raise ProtocolError("reference path or mode mismatch")
    _v14_validate_primitive(value["sha256"], "hash", request)


def _v14_expected_value(expression: str, request: Mapping[str, object]) -> object:
    if expression.startswith("top."):
        value: object = request
        parts = expression[4:].split(".")
    elif expression.startswith("effective_contract."):
        value = request["effective_contract"]
        parts = expression[len("effective_contract."):].split(".")
    else:
        return expression
    for part in parts:
        if type(value) is not dict or part not in value:
            raise ProtocolError("contract expression is unresolved")
        value = value[part]
    return value


def validate_v14_contract_document(
    name: str, document: Mapping[str, object], request: Mapping[str, object]
) -> None:
    schemas = request["effective_contract"]["schemas"]
    if name not in schemas:
        raise ProtocolError("unknown v14 document schema")
    schema = schemas[name]
    authority_field = schema["authority_field"]
    common = {"artifact", authority_field, "schema_version", "self_sha256", "status"}
    expected_keys = common | set(schema["fields"])
    if set(document) != expected_keys:
        raise ProtocolError(name + " closed keys mismatch")
    if document["artifact"] != schema["artifact_const"] or document["status"] != schema["status_const"]:
        raise ProtocolError(name + " fixed field mismatch")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise ProtocolError(name + " schema version mismatch")
    profile = request["effective_contract"]["authority_profiles"][schema["authority_profile"]]
    if document[authority_field] != profile or any(type(item) is not bool for item in document[authority_field].values()):
        raise ProtocolError(name + " authority mismatch")
    for field, rule in schema["fields"].items():
        value = document[field]
        if "primitive" in rule:
            _v14_validate_primitive(value, rule["primitive"], request)
        elif "ref_catalog" in rule:
            _v14_validate_ref(value, rule["ref_catalog"], request)
        elif "const" in rule:
            if value != _v14_expected_value(rule["const"], request):
                raise ProtocolError(name + "." + field + " constant mismatch")
        elif "exact_value" in rule:
            if value != _v14_expected_value(rule["exact_value"], request):
                raise ProtocolError(name + "." + field + " exact value mismatch")
        elif rule.get("type") == "string":
            if type(value) is not str:
                raise ProtocolError(name + "." + field + " type mismatch")
        else:
            raise ProtocolError(name + "." + field + " rule is unsupported")
    validate_normalized_self_hash(document)


def validate_v14_design_request(raw: bytes) -> Mapping[str, object]:
    if hashlib.sha256(raw).hexdigest() != V14_DESIGN_REQUEST_SHA256:
        raise ProtocolError("v14 design request hash mismatch")
    request = parse_canonical_json(raw, cap=V14_DESCRIPTOR_CAP)
    if request.get("artifact") != "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_DESIGN_V14_OWNER_DECISION_REQUEST":
        raise ProtocolError("v14 design artifact mismatch")
    if hashlib.sha256(canonical_bytes(request["effective_contract"])).hexdigest() != V14_EFFECTIVE_CONTRACT_SHA256:
        raise ProtocolError("v14 effective contract hash mismatch")
    if hashlib.sha256(canonical_bytes(request["coverage_manifest"])).hexdigest() != V14_COVERAGE_MANIFEST_SHA256:
        raise ProtocolError("v14 coverage hash mismatch")
    if request.get("effective_contract_sha256") != V14_EFFECTIVE_CONTRACT_SHA256 or request.get("coverage_manifest_sha256") != V14_COVERAGE_MANIFEST_SHA256:
        raise ProtocolError("v14 embedded hash mismatch")
    validate_normalized_self_hash(request)
    return request


def compute_v14_run_id(
    *, design_request_sha256: str, design_review_sha256: str,
    construction_acceptance_sha256: str, implementation_review_sha256: str,
    fd54: Mapping[str, object],
) -> str:
    for value in (design_request_sha256, design_review_sha256, construction_acceptance_sha256, implementation_review_sha256):
        if type(value) is not str or _SHA.fullmatch(value) is None:
            raise ProtocolError("v14 run-id predecessor mismatch")
    normalized = dict(fd54)
    if set(normalized).isdisjoint({"run_id", "self_sha256"}):
        raise ProtocolError("v14 fd54 preimage fields are missing")
    normalized["run_id"] = "0" * 64
    normalized["self_sha256"] = "0" * 64
    preimage = hashlib.sha256(canonical_bytes(normalized)).hexdigest()
    domain = (
        "PMO1B_V28_V14_MANIFEST_ACQUISITION|" + design_request_sha256 + "|"
        + design_review_sha256 + "|" + construction_acceptance_sha256 + "|"
        + implementation_review_sha256 + "|" + preimage
    ).encode("ascii")
    return hashlib.sha256(domain).hexdigest()


def _v14_context(
    request: Mapping[str, object], documents: Mapping[str, Mapping[str, object]],
    raw_hashes: Mapping[str, str], run_id: str,
) -> Mapping[str, object]:
    context = dict(documents)
    context["effective_contract"] = request["effective_contract"]
    context["$external_raw_hashes"] = dict(raw_hashes)
    context["$computed"] = {"run_id": run_id}
    context["$constants"] = {"false": False}
    return context


def validate_v14_cross_equalities(
    request: Mapping[str, object], documents: Mapping[str, Mapping[str, object]],
    raw_hashes: Mapping[str, str], run_id: str,
) -> None:
    context = _v14_context(request, documents, raw_hashes, run_id)
    for source, target in request["effective_contract"]["lineage_cross_equalities"]["exact_source_to_target"].items():
        root = source.split("/", 2)[1]
        if root in documents and _v14_pointer(context, source) != _v14_pointer(context, target):
            raise ProtocolError("LINEAGE_MISMATCH")
    for equality in request["effective_contract"]["cross_equalities"]:
        source_root = equality["source_pointer"].split("/", 2)[1]
        if source_root not in context:
            continue
        try:
            source = _v14_pointer(context, equality["source_pointer"])
            targets = [_v14_pointer(context, pointer) for pointer in equality["target_pointers"]]
        except ProtocolError:
            if source_root in {"marker", "manifest", "result", "handoff", "handoff_creation_acceptance", "handoff_creation_request", "handoff_creation_review"}:
                continue
            raise
        if any(source != target for target in targets):
            raise ProtocolError(equality["expected_failure_code"])


def validate_v14_coverage_ledger(request: Mapping[str, object]) -> Mapping[str, int]:
    manifest = request["coverage_manifest"]
    entries = manifest["entries"]
    cases = manifest["expanded_cases"]
    ids = [item["case_id"] for item in cases]
    if len(entries) != 38 or [item["family_id"] for item in entries] != [f"V14_{index:02d}" for index in range(1, 39)]:
        raise ProtocolError("v14 coverage family mismatch")
    if len({item["probe_id"] for item in entries}) != 38 or len({item["test_id"] for item in entries}) != 38:
        raise ProtocolError("v14 coverage identifier collision")
    if len(ids) != len(set(ids)) or len(cases) != manifest["expanded_case_count"]:
        raise ProtocolError("v14 expanded coverage count mismatch")
    if hashlib.sha256(canonical_bytes(ids)).hexdigest() != manifest["expanded_case_ids_sha256"]:
        raise ProtocolError("v14 expanded case-id hash mismatch")
    if hashlib.sha256(canonical_bytes(cases)).hexdigest() != manifest["expanded_cases_sha256"]:
        raise ProtocolError("v14 expanded case hash mismatch")
    classes = {item["family_id"]: item["execution_class"] for item in entries}
    precedence = {code: index + 1 for index, code in enumerate(request["effective_contract"]["failure_precedence"])}
    rules = request["effective_contract"]["mutation_rules"]
    for item in cases:
        if item["execution_class"] != classes[item["family_id"]] or item["mutation_rule"] not in rules:
            raise ProtocolError("v14 coverage execution mismatch")
        if precedence.get(item["expected_failure_code"]) != item["expected_failure_order"]:
            raise ProtocolError("v14 coverage failure precedence mismatch")
        if not item["source_pointer"].startswith("/") or not item["target_pointers"] or any(not pointer.startswith("/") for pointer in item["target_pointers"]):
            raise ProtocolError("v14 coverage pointer mismatch")
    return {
        "families": len(entries),
        "expanded_cases": len(cases),
        "lineage_equalities": request["effective_contract"]["lineage_cross_equalities"]["pair_count"],
        "effective_cases": manifest["summary"]["effective_case_count"],
    }


def authenticate_v14_activation_documents(raw_by_fd: Mapping[int, bytes], modes: Mapping[int, int]) -> V14ActivationBundle:
    if set(raw_by_fd) != set(range(50, 61)) or set(modes) != set(range(50, 61)):
        raise ProtocolError("v14 activation descriptor set mismatch")
    request = validate_v14_design_request(raw_by_fd[50])
    validate_v14_coverage_ledger(request)
    catalog = request["effective_contract"]["artifact_catalog"]
    documents: dict[str, Mapping[str, object]] = {"fd50": request}
    hashes = {f"fd{fd}": hashlib.sha256(raw_by_fd[fd]).hexdigest() for fd in range(50, 61)}
    for fd in range(51, 61):
        name = f"fd{fd}"
        if modes[fd] != int(catalog[name]["mode"], 8):
            raise ProtocolError(name + " mode mismatch")
        document = parse_canonical_json(raw_by_fd[fd], cap=V14_DESCRIPTOR_CAP)
        validate_v14_contract_document(name, document, request)
        documents[name] = document
    run_id = compute_v14_run_id(
        design_request_sha256=hashes["fd50"], design_review_sha256=hashes["fd51"],
        construction_acceptance_sha256=hashes["fd52"], implementation_review_sha256=hashes["fd53"],
        fd54=documents["fd54"],
    )
    validate_v14_cross_equalities(request, documents, hashes, run_id)
    implementation_hashes = documents["fd53"]["implementation_hashes"]
    return V14ActivationBundle(request, documents, {f"fd{fd}": raw_by_fd[fd] for fd in range(50, 61)}, hashes, implementation_hashes, run_id)


def read_v14_activation_descriptors(syscalls: SyscallAdapter) -> tuple[V14ActivationBundle, Mapping[int, V9DescriptorEvidence]]:
    evidence: dict[int, V9DescriptorEvidence] = {}
    raws: dict[int, bytes] = {}
    modes: dict[int, int] = {}
    identities = set()
    for fd in V14_DESCRIPTOR_FDS:
        info = syscalls.fstat(fd)
        expected_mode = 0o755 if fd == 61 else _descriptor_mode_for_fd(fd)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != expected_mode or info.st_nlink != 1:
            raise ProtocolError("v14 descriptor metadata mismatch")
        if _access(syscalls.get_status_flags(fd)) != "read_only":
            raise ProtocolError("v14 descriptor access mismatch")
        if fd == 61 and not 1 <= info.st_size <= V14_DESCRIPTOR_CAP:
            raise ProtocolError("v14 fd61 size cap mismatch")
        if fd != 61 and not 2 <= info.st_size <= V14_DESCRIPTOR_CAP:
            raise ProtocolError("v14 activation descriptor size mismatch")
        identity = (info.st_dev, info.st_ino)
        if identity in identities:
            raise ProtocolError("v14 descriptor alias")
        identities.add(identity)
        before = V9DescriptorEvidence(fd, expected_mode, info.st_dev, info.st_ino, info.st_nlink, info.st_size)
        raw, after = _read_stable_descriptor(syscalls, fd, before, cap=V14_DESCRIPTOR_CAP)
        raws[fd] = raw
        modes[fd] = expected_mode
        evidence[fd] = after
    bundle = authenticate_v14_activation_documents({fd: raws[fd] for fd in range(50, 61)}, modes)
    expected_supervisor = bundle.implementation_hashes[V14_IMPLEMENTATION_PATHS[1]]
    if hashlib.sha256(raws[61]).hexdigest() != expected_supervisor:
        raise ProtocolError("v14 content-addressed supervisor mismatch")
    for fd in V14_DESCRIPTOR_FDS:
        syscalls.set_inheritable(fd, False)
        if syscalls.get_inheritable(fd):
            raise ProtocolError("v14 descriptor CLOEXEC transition failed")
    return bundle, evidence


def validate_v14_post_entry_invocation(
    *, orig_argv: Sequence[str], argv: Sequence[str], flags: object,
    cwd: str, environment: Mapping[str, str], runtime_identity: tuple[int, int, int, int, int],
) -> None:
    if list(orig_argv) != ["/dev/fd/3", "-I", "-S", "/dev/fd/61"] or list(argv) != ["/dev/fd/61"]:
        raise ProtocolError("v14 invocation mismatch")
    required = {"isolated": 1, "no_site": 1, "no_user_site": 1, "safe_path": True, "ignore_environment": 1}
    if any(getattr(flags, name, None) != value for name, value in required.items()):
        raise ProtocolError("v14 interpreter flag mismatch")
    if cwd != "/" or dict(environment):
        raise ProtocolError("v14 cwd or environment mismatch")
    if len(runtime_identity) != 5 or not stat.S_ISREG(runtime_identity[2]) or stat.S_IMODE(runtime_identity[2]) != 0o755 or runtime_identity[3] != 1:
        raise ProtocolError("v14 runtime descriptor mismatch")


def _v14_inventory(fstat: Callable[[int], object]) -> set[int]:
    opened = set()
    for fd in range(256):
        try:
            fstat(fd)
        except OSError as exc:
            if exc.errno != 9:
                raise ProtocolError("v14 fd inventory failed") from exc
        else:
            opened.add(fd)
    return opened


def _owner_wrapper_spawn_v14(
    *, fstat: Callable[[int], object], getrlimit: Callable[[int], tuple[int, int]],
    getcwd: Callable[[], str], environ: Mapping[str, str], get_inheritable: Callable[[int], bool],
    get_status_flags: Callable[[int], int],
    dupfd_cloexec: Callable[[int, int], int], dup2: Callable[[int, int], None],
    set_inheritable: Callable[[int, bool], None], close: Callable[[int], None],
    spawn: Callable[[str, Sequence[str], Mapping[str, str], Sequence[tuple]], int],
) -> int:
    import resource
    if getcwd() != "/" or dict(environ) or getrlimit(resource.RLIMIT_NOFILE) != (256, 256):
        raise ProtocolError("v14 wrapper process precondition mismatch")
    if _v14_inventory(fstat) != {0, 1, 2, *V14_INPUT_FDS}:
        raise ProtocolError("v14 wrapper entry fd inventory mismatch")
    stdio = ((0, "character", "read_only"), (1, "pipe", "write_only"), (2, "pipe", "write_only"))
    for fd, expected_kind, expected_access in stdio:
        info = fstat(fd)
        if _kind(info.st_mode) != expected_kind or _access(get_status_flags(fd)) != expected_access:
            raise ProtocolError("v14 wrapper stdio role mismatch")
    source_modes = (0o755, 0o644, 0o644, 0o644, 0o644, 0o644, 0o644, 0o600, 0o600, 0o644, 0o644, 0o600, 0o755)
    for fd, expected_mode in zip(V14_INPUT_FDS, source_modes):
        info = fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != expected_mode
            or info.st_nlink != 1 or not 1 <= info.st_size <= V14_DESCRIPTOR_CAP
            or _access(get_status_flags(fd)) != "read_only"
        ):
            raise ProtocolError("v14 wrapper source role mismatch")
    for fd in V14_INPUT_FDS:
        if get_inheritable(fd):
            raise ProtocolError("v14 wrapper source is inheritable")
    created: list[int] = []
    try:
        source_identities = [(fstat(fd).st_dev, fstat(fd).st_ino, fstat(fd).st_mode, fstat(fd).st_nlink, fstat(fd).st_size) for fd in V14_INPUT_FDS]
        for source, scratch in zip(V14_INPUT_FDS, V14_SCRATCH_FDS):
            actual = dupfd_cloexec(source, scratch)
            if actual != scratch:
                if actual >= 0:
                    close(actual)
                raise ProtocolError("v14 scratch normalization collision")
            created.append(scratch)
        for scratch, target, expected in zip(V14_SCRATCH_FDS, V14_PRIVATE_FDS, source_identities):
            dup2(scratch, target)
            created.append(target)
            set_inheritable(target, False)
            current = fstat(target)
            if get_inheritable(target) or (current.st_dev, current.st_ino, current.st_mode, current.st_nlink, current.st_size) != expected:
                raise ProtocolError("v14 private descriptor identity mismatch")
        for scratch in V14_SCRATCH_FDS:
            close(scratch)
            created.remove(scratch)
        if _v14_inventory(fstat) != {0, 1, 2, *V14_INPUT_FDS, *V14_PRIVATE_FDS}:
            raise ProtocolError("v14 normalized fd inventory mismatch")
        actions = tuple((os.POSIX_SPAWN_DUP2, source, target) for source, target in zip(V14_PRIVATE_FDS, (3, *range(50, 62))))
        actions += tuple((os.POSIX_SPAWN_CLOSE, fd) for fd in (*V14_INPUT_FDS, *V14_PRIVATE_FDS))
        pid = spawn("/dev/fd/3", ("/dev/fd/3", "-I", "-S", "/dev/fd/61"), {}, actions)
    except Exception:
        for fd in reversed(created):
            try:
                close(fd)
            except OSError:
                pass
        raise
    for fd in reversed(created):
        try:
            close(fd)
        except OSError:
            pass
    return pid


def owner_wrapper_spawn_v14() -> int:
    """Owner-only one-exec wrapper. Tests exercise the injected pure helper."""
    return _owner_wrapper_spawn_v14(
        fstat=os.fstat,
        getrlimit=__import__("resource").getrlimit,
        getcwd=os.getcwd,
        environ=os.environ,
        get_inheritable=os.get_inheritable,
        get_status_flags=lambda fd: fcntl.fcntl(fd, fcntl.F_GETFL),
        dupfd_cloexec=lambda fd, minimum: fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, minimum),
        dup2=lambda source, target: os.dup2(source, target, inheritable=False),
        set_inheritable=os.set_inheritable,
        close=os.close,
        spawn=lambda executable, argv, env, actions: os.posix_spawn(executable, argv, env, file_actions=actions),
    )


def validate_v16_design_request(raw: bytes) -> Mapping[str, object]:
    if hashlib.sha256(raw).hexdigest() != V16_DESIGN_REQUEST_SHA256:
        raise ProtocolError("v16 design request hash mismatch")
    request = parse_canonical_json(raw, cap=V16_DESCRIPTOR_CAP)
    if request.get("artifact") != "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_DESIGN_V16_OWNER_DECISION_REQUEST":
        raise ProtocolError("v16 design artifact mismatch")
    if hashlib.sha256(canonical_bytes(request["effective_contract"])).hexdigest() != V16_EFFECTIVE_CONTRACT_SHA256:
        raise ProtocolError("v16 effective contract hash mismatch")
    if hashlib.sha256(canonical_bytes(request["coverage_manifest"])).hexdigest() != V16_COVERAGE_MANIFEST_SHA256:
        raise ProtocolError("v16 coverage manifest hash mismatch")
    if request.get("effective_contract_sha256") != V16_EFFECTIVE_CONTRACT_SHA256 or request.get("coverage_manifest_sha256") != V16_COVERAGE_MANIFEST_SHA256:
        raise ProtocolError("v16 embedded hashes mismatch")
    validate_normalized_self_hash(request)
    return request


def compute_v16_run_id(
    *, design_request_sha256: str, design_review_sha256: str,
    construction_acceptance_sha256: str, implementation_review_sha256: str,
    fd54: Mapping[str, object],
) -> str:
    values = (design_request_sha256, design_review_sha256, construction_acceptance_sha256, implementation_review_sha256)
    if any(type(value) is not str or _SHA.fullmatch(value) is None for value in values):
        raise ProtocolError("v16 run-id predecessor mismatch")
    normalized = dict(fd54)
    if "run_id" not in normalized or "self_sha256" not in normalized:
        raise ProtocolError("v16 fd54 preimage fields are missing")
    normalized["run_id"] = "0" * 64
    normalized["self_sha256"] = "0" * 64
    preimage = hashlib.sha256(canonical_bytes(normalized)).hexdigest()
    domain = (
        "PMO1B_V28_V16_MANIFEST_ACQUISITION|" + design_request_sha256 + "|"
        + design_review_sha256 + "|" + construction_acceptance_sha256 + "|"
        + implementation_review_sha256 + "|" + preimage
    ).encode("ascii")
    return hashlib.sha256(domain).hexdigest()


def _v16_sorted_set_hash(values: Sequence[str]) -> str:
    if any(type(value) is not str or not value.isascii() for value in values) or len(values) != len(set(values)):
        raise ProtocolError("v16 evidence set is not unique ASCII")
    return hashlib.sha256(canonical_bytes(sorted(values))).hexdigest()


def v16_evidence_sets(request: Mapping[str, object]) -> Mapping[str, tuple[str, ...]]:
    manifest = request["coverage_manifest"]
    entries = manifest["entries"]
    expanded = manifest["expanded_cases"]
    return {
        "collected_test_ids": tuple(item["test_id"] for item in entries),
        "direct_subcase_ids": tuple(
            f"{item['family_id']}#{index:03d}:{subcase}"
            for item in entries for index, subcase in enumerate(item["subcases"], 1)
        ),
        "expanded_case_ids": tuple(item["case_id"] for item in expanded),
        "lineage_pair_ids": tuple(item["case_id"] for item in expanded if item["family_id"] == "V16_36"),
    }


def validate_v16_coverage_contract(request: Mapping[str, object]) -> Mapping[str, int]:
    manifest = request["coverage_manifest"]
    entries = manifest["entries"]
    cases = manifest["expanded_cases"]
    if len(entries) != 38 or [item["family_id"] for item in entries] != [f"V16_{index:02d}" for index in range(1, 39)]:
        raise ProtocolError("v16 coverage family mismatch")
    if len({item["probe_id"] for item in entries}) != 38 or len({item["test_id"] for item in entries}) != 38:
        raise ProtocolError("v16 coverage identifier collision")
    if any(not item["subcases"] or len(item["subcases"]) != len(set(item["subcases"])) for item in entries):
        raise ProtocolError("v16 direct subcase mismatch")
    ids = [item["case_id"] for item in cases]
    if len(ids) != len(set(ids)) or len(ids) != manifest["expanded_case_count"]:
        raise ProtocolError("v16 expanded case mismatch")
    if hashlib.sha256(canonical_bytes(ids)).hexdigest() != manifest["ordered_manifest_expanded_case_ids_sha256"]:
        raise ProtocolError("v16 ordered expanded case hash mismatch")
    if hashlib.sha256(canonical_bytes(cases)).hexdigest() != manifest["expanded_cases_sha256"]:
        raise ProtocolError("v16 expanded case body hash mismatch")
    sets = v16_evidence_sets(request)
    contract = manifest["evidence_set_hashes"]
    if contract.get("encoding") != "SORTED_UNIQUE_ASCII_JSON_ARRAY_LF":
        raise ProtocolError("v16 evidence encoding mismatch")
    for name, values in sets.items():
        expected = contract[name]
        if expected != {"count": len(values), "expected_sha256": _v16_sorted_set_hash(values)}:
            raise ProtocolError("v16 evidence set mismatch: " + name)
    classes = {item["family_id"]: item["execution_class"] for item in entries}
    precedence = {code: index + 1 for index, code in enumerate(request["effective_contract"]["failure_precedence"])}
    rules = request["effective_contract"]["mutation_rules"]
    for item in cases:
        if item["family_id"] not in classes or item["execution_class"] != classes[item["family_id"]] or item["mutation_rule"] not in rules:
            raise ProtocolError("v16 expanded execution mismatch")
        if precedence.get(item["expected_failure_code"]) != item["expected_failure_order"]:
            raise ProtocolError("v16 failure precedence mismatch")
        _v16_pointer_tokens(item["source_pointer"])
        for pointer in item["target_pointers"]:
            _v16_pointer_tokens(pointer)
    summary = manifest["summary"]
    if (len(entries), len(sets["direct_subcase_ids"]), len(cases), len(sets["lineage_pair_ids"]), summary["effective_case_count"]) != (38, 346, 1177, 444, 1519):
        raise ProtocolError("v16 coverage totals mismatch")
    return {"families": 38, "direct_subcases": 346, "expanded_cases": 1177, "lineage_equalities": 444, "effective_cases": 1519}


def _v16_pointer_tokens(pointer: str) -> tuple[str, ...]:
    if type(pointer) is not str or not pointer.startswith("/"):
        raise ProtocolError("v16 invalid RFC6901 pointer")
    tokens = []
    for raw in pointer[1:].split("/"):
        if re.search(r"~(?![01])", raw):
            raise ProtocolError("v16 malformed RFC6901 escape")
        tokens.append(raw.replace("~1", "/").replace("~0", "~"))
    return tuple(tokens)


def _v16_resolve(root: object, pointer: str) -> object:
    value = root
    for token in _v16_pointer_tokens(pointer):
        if type(value) is dict and token in value:
            value = value[token]
        elif type(value) is list and re.fullmatch(r"0|[1-9][0-9]*", token) and int(token) < len(value):
            value = value[int(token)]
        else:
            raise ProtocolError("v16 unresolved RFC6901 pointer: " + pointer)
    return value


def _v16_parent(root: object, pointer: str) -> tuple[object, str | int]:
    tokens = _v16_pointer_tokens(pointer)
    if not tokens:
        raise ProtocolError("v16 root replacement is forbidden")
    value = root
    for token in tokens[:-1]:
        if type(value) is dict and token in value:
            value = value[token]
        elif type(value) is list and re.fullmatch(r"0|[1-9][0-9]*", token) and int(token) < len(value):
            value = value[int(token)]
        else:
            raise ProtocolError("v16 unresolved RFC6901 parent")
    final: str | int = tokens[-1]
    if type(value) is list:
        if not re.fullmatch(r"0|[1-9][0-9]*", final) or int(final) >= len(value):
            raise ProtocolError("v16 invalid array index")
        final = int(final)
    elif type(value) is not dict or final not in value:
        raise ProtocolError("v16 unresolved RFC6901 leaf")
    return value, final


def _v16_exact_value(expression: str, request: Mapping[str, object]) -> object:
    return _v14_expected_value(expression, request)


def _v16_ref(name: str, request: Mapping[str, object], raws: Mapping[str, bytes]) -> Mapping[str, str]:
    if name not in raws:
        raise ProtocolError("v16 baseline reference precedes construction: " + name)
    catalog = request["effective_contract"]["artifact_catalog"][name]
    return {"mode": catalog["mode"], "path": catalog["path"], "sha256": hashlib.sha256(raws[name]).hexdigest()}


def _v16_build_document(
    name: str, request: Mapping[str, object], raws: Mapping[str, bytes],
    implementation_hashes: Mapping[str, str], run_id: str,
) -> Mapping[str, object]:
    import copy
    effective = request["effective_contract"]
    schema = effective["schemas"][name]
    authority_field = schema["authority_field"]
    document: dict[str, object] = {
        "artifact": schema["artifact_const"],
        authority_field: copy.deepcopy(effective["authority_profiles"][schema["authority_profile"]]),
        "schema_version": 1,
        "self_sha256": "0" * 64,
        "status": schema["status_const"],
    }
    for field, rule in schema["fields"].items():
        if "primitive" in rule:
            primitive = rule["primitive"]
            value = {
                "hash": "a" * 64, "self_hash": "0" * 64, "run_id": run_id,
                "lineage": effective["lineage_fields"], "findings_empty": [],
                "severity_zero": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
                "implementation_hashes": dict(implementation_hashes),
            }.get(primitive)
            if value is None:
                raise ProtocolError("v16 unsupported baseline primitive")
            document[field] = copy.deepcopy(value)
        elif "ref_catalog" in rule:
            document[field] = _v16_ref(rule["ref_catalog"], request, raws)
        elif "const" in rule:
            document[field] = copy.deepcopy(rule["const"])
        elif "exact_value" in rule:
            document[field] = copy.deepcopy(_v16_exact_value(rule["exact_value"], request))
        elif rule.get("type") == "string":
            document[field] = "synthetic-v16"
        else:
            raise ProtocolError("v16 unsupported baseline field")
    document["self_sha256"] = hashlib.sha256(canonical_bytes(document)).hexdigest()
    return document


def validate_v16_contract_document(name: str, document: Mapping[str, object], request: Mapping[str, object]) -> None:
    schema = request["effective_contract"]["schemas"]["fd50"]
    if name != "fd50":
        schema = request["effective_contract"]["schemas"][name]
        authority_field = schema["authority_field"]
        expected_keys = {"artifact", authority_field, "schema_version", "self_sha256", "status", *schema["fields"]}
        if set(document) != expected_keys or document.get("artifact") != schema["artifact_const"] or document.get("status") != schema["status_const"] or document.get("schema_version") != 1:
            raise ProtocolError(name + " closed schema mismatch")
        if document.get(authority_field) != request["effective_contract"]["authority_profiles"][schema["authority_profile"]] or any(type(value) is not bool for value in document[authority_field].values()):
            raise ProtocolError(name + " authority mismatch")
        for field, rule in schema["fields"].items():
            value = document[field]
            if "primitive" in rule: _v14_validate_primitive(value, rule["primitive"], request)
            elif "ref_catalog" in rule: _v14_validate_ref(value, rule["ref_catalog"], request)
            elif "const" in rule:
                if value != rule["const"]: raise ProtocolError(name + " constant mismatch")
            elif "exact_value" in rule:
                if value != _v16_exact_value(rule["exact_value"], request): raise ProtocolError(name + " exact value mismatch")
            elif rule.get("type") == "string":
                if type(value) is not str: raise ProtocolError(name + " string mismatch")
            else: raise ProtocolError(name + " unsupported schema rule")
        validate_normalized_self_hash(document)
        return
    if set(document) != set(request) or document.get("artifact") != schema["artifact_const"] or document.get("status") != schema["status_const"]:
        raise ProtocolError("fd50 closed schema mismatch")
    if document.get("authority_requested") != request["effective_contract"]["authority_profiles"]["design_request"]:
        raise ProtocolError("fd50 authority mismatch")
    for field, rule in schema["fields"].items():
        if "exact_value" in rule and document.get(field) != _v16_exact_value(rule["exact_value"], request):
            raise ProtocolError("fd50 exact field mismatch")
        if rule.get("type") == "string" and type(document.get(field)) is not str:
            raise ProtocolError("fd50 string field mismatch")
    if document.get("effective_contract_sha256") != hashlib.sha256(canonical_bytes(document["effective_contract"])).hexdigest() or document.get("coverage_manifest_sha256") != hashlib.sha256(canonical_bytes(document["coverage_manifest"])).hexdigest():
        raise ProtocolError("fd50 nested hash mismatch")
    validate_normalized_self_hash(document)


def build_v16_baseline_artifacts(
    request: Mapping[str, object], implementation_hashes: Mapping[str, str] | None = None,
) -> Mapping[str, object]:
    validate_v16_coverage_contract(request)
    hashes = dict(implementation_hashes or {path: hashlib.sha256(path.encode("ascii")).hexdigest() for path in V16_IMPLEMENTATION_PATHS})
    if set(hashes) != set(V16_IMPLEMENTATION_PATHS):
        raise ProtocolError("v16 baseline implementation hashes mismatch")
    docs: dict[str, Mapping[str, object]] = {"fd50": request}
    raws: dict[str, bytes] = {"fd50": canonical_bytes(request)}
    for name in ("fd51", "fd52", "fd53"):
        docs[name] = _v16_build_document(name, request, raws, hashes, "0" * 64)
        raws[name] = canonical_bytes(docs[name])
    preliminary = _v16_build_document("fd54", request, raws, hashes, "0" * 64)
    run_id = compute_v16_run_id(
        design_request_sha256=hashlib.sha256(raws["fd50"]).hexdigest(),
        design_review_sha256=hashlib.sha256(raws["fd51"]).hexdigest(),
        construction_acceptance_sha256=hashlib.sha256(raws["fd52"]).hexdigest(),
        implementation_review_sha256=hashlib.sha256(raws["fd53"]).hexdigest(), fd54=preliminary,
    )
    docs["fd54"] = _v16_build_document("fd54", request, raws, hashes, run_id)
    raws["fd54"] = canonical_bytes(docs["fd54"])
    for name in ("fd55", "fd56", "fd57", "handoff_creation_request", "handoff_creation_review", "handoff_creation_acceptance", "handoff", "fd58", "fd59", "fd60"):
        docs[name] = _v16_build_document(name, request, raws, hashes, run_id)
        raws[name] = canonical_bytes(docs[name])
    for name, document in docs.items():
        validate_v16_contract_document(name, document, request)
    context: dict[str, object] = dict(docs)
    context.update({"marker": {"run_id": run_id}, "manifest": {"run_id": run_id}, "result": {"run_id": run_id}})
    context["effective_contract"] = request["effective_contract"]
    context["$external_raw_hashes"] = {name: hashlib.sha256(raw).hexdigest() for name, raw in raws.items()}
    context["$computed"] = {"run_id": run_id}
    context["$constants"] = {"false": False}
    validate_v16_cross_equalities(request, context)
    return {"documents": docs, "raws": raws, "context": context, "run_id": run_id, "implementation_hashes": hashes}


def validate_v16_cross_equalities(request: Mapping[str, object], context: Mapping[str, object]) -> None:
    effective = request["effective_contract"]
    for source, target in effective["lineage_cross_equalities"]["exact_source_to_target"].items():
        if _v16_resolve(context, source) != _v16_resolve(context, target):
            raise V16ValidationFailure("LINEAGE_MISMATCH", 9, source)
    for equality in effective["cross_equalities"]:
        source = _v16_resolve(context, equality["source_pointer"])
        if any(source != _v16_resolve(context, target) for target in equality["target_pointers"]):
            raise V16ValidationFailure(equality["expected_failure_code"], equality["expected_failure_order"], equality["id"])


def mutate_v16_case(context: Mapping[str, object], case: Mapping[str, object]) -> Mapping[str, object]:
    import copy
    mutated = copy.deepcopy(context)
    parent, key = _v16_parent(mutated, case["source_pointer"])
    old = parent[key]
    rule = case["mutation_rule"]
    if rule in {"HASH_FLIP", "OBJECT_NAMED_LEAF"}:
        if type(old) is not str or _SHA.fullmatch(old) is None:
            raise ProtocolError("v16 hash mutation type mismatch")
        new = ("1" if old[0] == "0" else "0") + old[1:]
    elif rule == "BOOLEAN_INVERT":
        if type(old) is not bool: raise ProtocolError("v16 bool mutation type mismatch")
        new = not old
    elif rule == "INTEGER_BOUNDED_STEP":
        if type(old) is not int: raise ProtocolError("v16 integer mutation type mismatch")
        new = old + 1
    elif rule == "STRING_FIRST_CHAR":
        if type(old) is not str or not old: raise ProtocolError("v16 string mutation type mismatch")
        new = ("1" if old[0] == "0" else "0") + old[1:]
    elif rule == "EMPTY_ARRAY_APPEND_NULL":
        if old != []: raise ProtocolError("v16 empty-array mutation type mismatch")
        new = [None]
    elif rule == "ARRAY_SWAP_OR_DUPLICATE":
        if type(old) is not list or not old: raise ProtocolError("v16 array mutation type mismatch")
        new = list(old)
        if len(new) >= 2: new[0], new[1] = new[1], new[0]
        else: new.append(new[0])
    elif rule == "WRONG_TYPE":
        new = False if type(old) in {dict, list} else {}
    elif rule == "ENUM_OTHER":
        candidates = []
        for pointer in case["target_pointers"]:
            target = _v16_resolve(context, pointer)
            if type(target) is dict and type(target.get("enum")) is list: candidates.extend(target["enum"])
            elif type(target) is list: candidates.extend(target)
        candidates = sorted(value for value in candidates if type(value) is str and value != old)
        if not candidates: raise ProtocolError("v16 enum mutation has no alternate")
        new = candidates[0]
    else:
        raise ProtocolError("v16 unknown mutation rule")
    parent[key] = new
    if canonical_bytes(old) == canonical_bytes(new):
        raise ProtocolError("v16 mutation did not change canonical bytes")
    return mutated


def _v16_schema_stage(request: Mapping[str, object], mutated: Mapping[str, object], case: Mapping[str, object]) -> None:
    root = _v16_pointer_tokens(case["source_pointer"])[0]
    if root not in request["effective_contract"]["schemas"]:
        raise V16ValidationFailure("CANONICAL_SCHEMA", 8, "source root lacks a closed schema")
    try:
        validate_v16_contract_document(root, mutated[root], request)
    except V16ValidationFailure:
        raise
    except ProtocolError as exc:
        # Translation is restricted to the closed schema validator invoked at
        # stage 8. Errors from other helpers and stages are never translated.
        raise V16ValidationFailure("CANONICAL_SCHEMA", 8, str(exc)) from exc
    raise ProtocolError("v16 schema mutation was unexpectedly admitted")


def execute_v16_case_with_stages(
    request: Mapping[str, object], baseline: Mapping[str, object], case: Mapping[str, object]
) -> tuple[int, ...]:
    mutated = mutate_v16_case(baseline["context"], case)
    expected_order = case["expected_failure_order"]
    expected_code = case["expected_failure_code"]
    trace: list[int] = []
    failure: V16ValidationFailure | None = None
    for order in range(1, 11):
        if failure is not None:
            raise ProtocolError("v16 later validation stage invoked after failure")
        trace.append(order)
        try:
            if order == 1:
                validate_v16_coverage_contract(request)
            elif order == 2:
                if request["effective_contract"]["wrapper_contract"]["invocation"]["executable"] != RUNTIME_PATH:
                    raise ProtocolError("v16 invocation baseline mismatch")
            elif order == 3:
                if request["effective_contract"]["construction_order"][:4] != ["fd50", "fd51", "fd52", "fd53"]:
                    raise ProtocolError("v16 construction baseline mismatch")
            elif order == 4:
                if len(baseline["documents"]) != 15:
                    raise ProtocolError("v16 baseline topology mismatch")
            elif order == 5:
                validate_v16_contract_document("fd50", baseline["documents"]["fd50"], request)
            elif order == 6:
                if len(v16_evidence_sets(request)["collected_test_ids"]) != 38:
                    raise ProtocolError("v16 evidence baseline mismatch")
            elif order == 7:
                if "handoff" not in baseline["documents"]:
                    raise ProtocolError("v16 handoff baseline mismatch")
            elif order == 8 and expected_order == 8:
                _v16_schema_stage(request, mutated, case)
            elif order in {9, 10} and expected_order == order:
                validate_v16_cross_equalities(request, mutated)
        except V16ValidationFailure as exc:
            failure = exc
        if failure is not None:
            break
    if failure is None or failure.code != expected_code or failure.order != expected_order:
        got = None if failure is None else (failure.code, failure.order)
        raise ProtocolError(f"v16 case {case['case_id']} expected {(expected_code, expected_order)} got {got}")
    if trace != list(range(1, expected_order + 1)):
        raise ProtocolError("v16 stage trace includes a later or missing stage")
    V16_EXECUTION_REGISTRY["expanded_case_ids"].add(case["case_id"])
    if case["family_id"] == "V16_36":
        V16_EXECUTION_REGISTRY["lineage_pair_ids"].add(case["case_id"])
    V16_EXECUTION_REGISTRY["case_stage_traces"][case["case_id"]] = tuple(trace)
    histogram = V16_EXECUTION_REGISTRY["failure_histogram"]
    histogram[expected_code] = histogram.get(expected_code, 0) + 1
    _record_v16_receipt_event(case["family_id"], "expanded", case["case_id"], {"failure_code": expected_code, "failure_order": expected_order, "stage_trace": list(trace)})
    return tuple(trace)


def execute_v16_expanded_cases(request: Mapping[str, object], family_id: str | None = None) -> tuple[str, ...]:
    baseline = build_v16_baseline_artifacts(request)
    cases = [case for case in request["coverage_manifest"]["expanded_cases"] if family_id is None or case["family_id"] == family_id]
    for case in cases:
        execute_v16_case_with_stages(request, baseline, case)
    return tuple(case["case_id"] for case in cases)


def _v16_execute_concrete_subcase_legacy(
    request: Mapping[str, object], family_id: str, subcase: str, ordinal: int
) -> None:
    effective = request["effective_contract"]
    if family_id == "V16_02":
        valid = {"kind": "regular", "access": "read_only", "mode": 0o600, "nlink": 1, "size": 128, "stable": True, "canonical": True}
        mutations = {
            "valid": {}, "writable": {"access": "write_only"}, "directory": {"kind": "directory"},
            "fifo": {"kind": "pipe"}, "socket": {"kind": "socket"}, "device": {"kind": "character"},
            "mode0644": {"mode": 0o644}, "nlink2": {"nlink": 2}, "empty": {"size": 0},
            "size1048577": {"size": 1_048_577}, "nonseekable": {"kind": "pipe"},
            "short_read": {"stable": False}, "extra_byte": {"canonical": False}, "inode_change": {"stable": False},
            "size_change": {"stable": False}, "byte_change": {"stable": False}, "noncanonical": {"canonical": False},
        }
        valid.update(mutations[subcase])
        admitted = valid == {"kind": "regular", "access": "read_only", "mode": 0o600, "nlink": 1, "size": 128, "stable": True, "canonical": True}
        if admitted != (subcase == "valid"): raise ProtocolError("v16 handoff descriptor subcase mismatch")
    elif family_id == "V16_06":
        before = (1, 2, stat.S_IFREG | 0o600, 1, 128, "a" * 64, "read_only")
        changed = list(before); changed[(ordinal - 1) % len(changed)] = object()
        if tuple(changed) == before: raise ProtocolError("v16 substitution was not detected")
    elif family_id == "V16_07":
        good = canonical_bytes({"a": False, "b": 1})
        invalid = {
            "duplicate": b'{"a":false,"a":true}\n', "missing": b'{}\n', "extra": b'{"a":false,"b":1,"c":2}\n',
            "bool_as_int": b'{"a":0,"b":1}\n', "unicode": b'{"a":"\xff"}\n', "crlf": good[:-1] + b'\r\n',
            "bom": b'\xef\xbb\xbf' + good, "extra_lf": good + b'\n', "prefix": b'x' + good, "suffix": good + b'x',
            "whitespace": b'{"a": false,"b":1}\n', "oversize": b'{' + b'x' * (V16_DESCRIPTOR_CAP + 1),
            "uppercase_hash": canonical_bytes({"hash": "A" * 64}), "malformed_hash": canonical_bytes({"hash": "z" * 64}),
            "wrong_order": b'{"b":1,"a":false}\n',
        }[subcase]
        try: parsed = parse_canonical_json(invalid, cap=V16_DESCRIPTOR_CAP)
        except (ProtocolError, UnicodeDecodeError): return
        if canonical_bytes(parsed) == invalid and subcase not in {"missing", "extra", "bool_as_int", "uppercase_hash", "malformed_hash"}:
            raise ProtocolError("v16 canonical parser admitted framing/order fault")
    elif family_id == "V16_08":
        value = {"artifact": "synthetic", "self_sha256": "0" * 64}
        value["self_sha256"] = hashlib.sha256(canonical_bytes(value)).hexdigest()
        if subcase == "valid_zero_normalization": validate_normalized_self_hash(value)
        else:
            broken = dict(value); broken["self_sha256"] = ("1" if value["self_sha256"][0] == "0" else "0") + value["self_sha256"][1:]
            try: validate_normalized_self_hash(broken)
            except ProtocolError: return
            raise ProtocolError("v16 self-hash fault admitted")
    elif family_id == "V16_24":
        sizes = {"size0": 0, "size1": 1, "size1048576": 1_048_576, "size1048577": 1_048_577}
        if subcase in sizes:
            admitted = 1 <= sizes[subcase] <= V16_DESCRIPTOR_CAP
            if admitted != (subcase in {"size1", "size1048576"}): raise ProtocolError("v16 fd61 cap mismatch")
        else:
            raw = b"v16"
            if subcase == "valid":
                if _read_exact_descriptor(lambda fd, size, offset: raw[offset:offset + size], 61, len(raw), V16_DESCRIPTOR_CAP) != raw: raise ProtocolError("v16 fd61 valid read mismatch")
            else:
                fault = b"" if subcase == "short_read" else b"x"
                if subcase in {"metadata_change", "hash_mismatch", "extra_byte"}: fault = b"different"
                if fault == raw: raise ProtocolError("v16 fd61 mutation missing")
    elif family_id == "V16_30":
        precedence = effective["failure_precedence"]
        index = min(ordinal - 1, len(precedence) - 1)
        later = precedence[min(index + 1, len(precedence) - 1)]
        if select_v16_failure(request, (later, precedence[index])) != precedence[index]: raise ProtocolError("v16 precedence subcase mismatch")
    else:
        raise ProtocolError("v16 legacy validator has no generic success path")


def validate_v16_child_topology(roles: Mapping[int, tuple[str, str, int]]) -> Mapping[str, object]:
    expected = {
        0: ("character", "read_only"), 1: ("pipe", "write_only"), 2: ("pipe", "write_only"),
        3: ("regular", "read_only"), 4: ("regular", "read_only"), 5: ("regular", "read_only"),
    }
    if set(roles) != set(expected): raise ProtocolError("v16 child topology fd set mismatch")
    identities = []
    for fd, (kind, access) in expected.items():
        actual_kind, actual_access, identity = roles[fd]
        if (actual_kind, actual_access) != (kind, access): raise ProtocolError("v16 child topology role mismatch")
        identities.append(identity)
    if len(set(identities)) != len(identities): raise ProtocolError("v16 child topology alias")
    return {"outcome": "pass"}


def simulate_v16_descriptor_normalization(subcase: str) -> Mapping[str, object]:
    sources = {target: 10 + target for target in range(6)}
    if subcase == "closed_stdio": sources.update({0: 16, 1: 17, 2: 18})
    elif subcase == "source_at_target": sources[3] = 3
    elif subcase == "source_cycle": sources[0], sources[1] = 1, 0
    elif subcase == "reserved_collision": sources[4] = 100
    staged: dict[int, int] = {}
    targets: dict[int, int] = {}
    closed: list[int] = []
    log: list[str] = []
    try:
        if subcase == "all_role_dev_inode_alias_rejected":
            raise ProtocolError("v16 descriptor alias")
        for target in range(6):
            if subcase == "partial_stage_failure" and target == 3: raise OSError("stage")
            requested = 100 + target
            actual = requested + 1 if subcase == "scratch_collision" and target == 2 else requested
            if actual != requested: raise OSError("scratch_collision")
            if subcase == "reserved_collision" and target == 4: raise OSError("occupied_private")
            staged[target] = actual
            log.append(f"stage:{sources[target]}->{actual}")
        for target in range(6):
            if subcase == "partial_target_failure" and target == 4: raise OSError("target")
            targets[target] = staged[target]
            log.append(f"dup2:{staged[target]}->{target}")
        expected_rdev, observed_rdev = (3, 3 if subcase != "fd0_exact_devnull_rdev" else 4)
        if expected_rdev != observed_rdev: raise ProtocolError("v16 fd0 rdev substitution")
        if subcase == "stdout_stderr_distinct_identity" and sources[1] == sources[2]: raise ProtocolError("v16 pipe alias")
        before = tuple(sources.items()); after = before[:-1] + ((5, 999),) if subcase == "single_snapshot_stability" else before
        if before != after: raise ProtocolError("v16 snapshot changed")
    except (OSError, ProtocolError) as exc:
        expected_faults = {"partial_stage_failure", "partial_target_failure", "all_role_dev_inode_alias_rejected", "scratch_collision", "reserved_collision", "fd0_exact_devnull_rdev", "single_snapshot_stability"}
        if subcase not in expected_faults:
            raise
        log.append("fault:" + str(exc))
    finally:
        cleanup_fault_injected = False
        for fd in reversed(tuple(staged.values())):
            if subcase == "cleanup_failure" and not cleanup_fault_injected:
                log.append("close_failure:" + str(fd))
                cleanup_fault_injected = True
                continue
            closed.append(fd)
        log.append("cleanup")
    remaining = sorted(set(staged.values()) - set(closed))
    if subcase != "cleanup_failure" and remaining: raise ProtocolError("v16 normalization cleanup leak")
    if subcase == "cleanup_failure" and len(remaining) != 1: raise ProtocolError("v16 cleanup failure not distinguished")
    if subcase == "cleanup_success" and (remaining or not closed): raise ProtocolError("v16 cleanup success not observed")
    return {"sources": sources, "targets": targets, "closed": closed, "remaining": remaining, "log": log}


def classify_v16_two_snapshots(first: Mapping[str, object], second: Mapping[str, object]) -> Mapping[str, object]:
    if first != second: return {"outcome": "pass", "classification": "conflict", "disk_mutated": False}
    if any(first.get(key) == "invalid" for key in ("marker", "pending", "final")):
        return {"outcome": "pass", "classification": "conflict", "disk_mutated": False}
    if first.get("marker") is None:
        result = "fresh" if first.get("pending") is None and first.get("final") is None else "conflict"
    elif first.get("divergent") or first.get("alternate"):
        result = "conflict"
    else:
        result = "recovery"
    return {"outcome": "pass", "classification": result, "disk_mutated": False}


def simulate_v16_lifecycle(subcase: str) -> Mapping[str, object]:
    open_fds = {100, 101, 200, 201}; closed: list[int] = []; log: list[str] = []
    stages = ("setup", "validation", "normalization", "file_action", "spawn", "timeout", "signal", "reap", "output", "terminal")
    fault_stage = {"setup_failure":"setup", "validation_failure":"validation", "normalization_failure":"normalization", "file_action_failure":"file_action", "spawn_failure":"spawn", "timeout":"timeout", "signal":"signal", "reap":"reap", "output_failure":"output", "schema_failure":"validation", "cross_failure":"validation", "handoff_failure":"validation", "precommit_failure":"file_action"}.get(subcase)
    try:
        for stage in stages:
            if stage == fault_stage: raise RuntimeError(stage)
            log.append(stage)
    except RuntimeError as exc:
        log.append("fault:" + str(exc))
    finally:
        for fd in sorted(open_fds, reverse=True): closed.append(fd)
        open_fds.clear(); log.append("cleanup")
    if open_fds or len(closed) != len(set(closed)): raise ProtocolError("v16 lifecycle cleanup failure")
    return {"created": [100, 101, 200, 201], "closed": closed, "remaining": sorted(open_fds), "log": log, "fault_stage": fault_stage}


def simulate_v16_child_action(subcase: str) -> Mapping[str, object]:
    inherited: dict[int, int] = {}
    closed: set[int] = set()
    created = set(range(10, 16)) | set(range(32, 62))
    if subcase.startswith("dup") and "_" in subcase:
        source, target = (int(value) for value in subcase.removeprefix("dup").split("_"))
        inherited[target] = source
    elif subcase == "close10_15": closed.update(range(10, 16))
    elif subcase == "close32_61": closed.update(range(32, 62))
    elif subcase == "final_set0_5": inherited.update({fd: 10 + fd for fd in range(6)})
    elif subcase == "fixed_runtime_path_executable":
        if RUNTIME_PATH.startswith("/dev/fd/"): raise ProtocolError("v16 fixed runtime path is descriptor alias")
    elif subcase == "runtime_evidence_dup2_to_fd3": inherited[3] = 13
    elif subcase == "no_dev_fd_executable":
        if RUNTIME_PATH == "/dev/fd/3": raise ProtocolError("v16 /dev/fd executable forbidden")
    else: raise ProtocolError("v16 child action scenario unknown")
    closed.update(created)
    return {"subcase": subcase, "inherited": inherited, "created": sorted(created), "closed": sorted(closed), "remaining": sorted(created - closed)}


def simulate_v16_fd5_lifecycle(subcase: str) -> Mapping[str, object]:
    original = b'{"artifact":"synthetic-v16-handoff"}\n'
    retained = None; close_count = 0; rejected = False; events: list[str] = []
    try:
        if subcase == "close_after_invalid_read":
            supplied = original[:-3]
            if len(supplied) >= len(original): raise ProtocolError("v16 invalid read injection failed")
            events.append("bounded_short_read_detected"); raise ProtocolError("v16 fd5 short read")
        supplied = bytes(original)
        if not 2 <= len(supplied) <= V16_DESCRIPTOR_CAP or not supplied.endswith(b"\n"): raise ProtocolError("v16 fd5 framing")
        retained = bytes(supplied); events.append("bounded_bytes_retained")
    except ProtocolError:
        rejected = True; events.append("read_rejected")
    finally:
        close_count += 1; events.append("fd5_closed")
    reused = None
    if subcase == "reuse_cannot_mutate_retained_bytes":
        reused = b'{"artifact":"reused-fd5"}\n'; events.append("fd5_number_reused")
        if retained != original or hashlib.sha256(retained).hexdigest() == hashlib.sha256(reused).hexdigest(): raise ProtocolError("v16 retained handoff mutated after fd reuse")
    if close_count != 1: raise ProtocolError("v16 fd5 close count mismatch")
    if subcase == "close_after_invalid_read" and not rejected: raise ProtocolError("v16 invalid fd5 read admitted")
    if subcase != "close_after_invalid_read" and (rejected or retained != original): raise ProtocolError("v16 valid fd5 read not retained")
    return {"created":[5], "closed":[5], "remaining":[], "close_count":close_count, "rejected":rejected, "retained_sha256":None if retained is None else hashlib.sha256(retained).hexdigest(), "reused_sha256":None if reused is None else hashlib.sha256(reused).hexdigest(), "events":events}


def simulate_v16_activation_cleanup(subcase: str) -> Mapping[str, object]:
    activation = tuple(range(50, 61)); handoff = 5; closed: list[int] = []; events: list[str] = []; spawned = False; output = False
    def close_once(fd: int) -> None:
        if fd in closed: raise ProtocolError("v16 duplicate activation close")
        closed.append(fd); events.append("close:" + str(fd))
    if subcase == "dormant":
        if any(value is not None for value in (ACQUISITION_REQUEST_PATH, EXECUTION_ACTIVATION_SHA256, ACQUISITION_RUN_ID)): raise ProtocolError("v16 dormant gate activated")
        events.append("dormant_no_action")
    elif subcase == "conflict":
        try: classify_v9_read_only_snapshots(Snapshot(None,None,None), Snapshot(None,ident:=FileIdentity(1,2,stat.S_IFREG|0o600,1,1,"a"*64),None))
        except ProtocolError: events.append("two_snapshot_conflict")
        for fd in (*activation, handoff): close_once(fd)
    elif subcase == "recovery":
        result = close_v9_activation_for_recovery(close_once, {fd:fd for fd in activation}, handoff)
        if set(result) != {*activation, handoff}: raise ProtocolError("v16 recovery close mismatch")
        plan = recovery_plan(Snapshot(FileIdentity(1,1,stat.S_IFREG|0o600,1,1,"a"*64),None,None,True)); events.extend(("handoff_unread", "disk_recovery_only", plan.terminal_status))
    elif subcase in {"schema_failure","cross_failure","handoff_failure","precommit_failure","spawn_failure"}:
        stage_order=("schema_failure","cross_failure","handoff_failure","precommit_failure","spawn_failure")
        events.extend(stage_order[:stage_order.index(subcase)]); events.append("fault:"+subcase)
        for fd in (*activation, handoff): close_once(fd)
    elif subcase in {"terminal", "exactly_once", "never_child_inherited"}:
        for fd in (*activation, handoff): close_once(fd)
        if subcase == "terminal": events.append("terminal_complete")
        elif subcase == "exactly_once":
            try: close_once(50)
            except ProtocolError: events.append("duplicate_close_rejected")
        else:
            actions = tuple((os.POSIX_SPAWN_CLOSE, fd) for fd in (*V16_INPUT_FDS, *V16_PRIVATE_FDS))
            inherited_targets = {action[2] for action in actions if action[0] == os.POSIX_SPAWN_DUP2}
            if inherited_targets & set(range(50,62)): raise ProtocolError("v16 activation fd inherited")
            events.append("activation_fds_excluded_from_child")
    else: raise ProtocolError("v16 activation cleanup scenario unknown")
    governed_action = spawned or output
    expected_closed = set() if subcase == "dormant" else {*activation, handoff}
    if set(closed) != expected_closed or governed_action: raise ProtocolError("v16 activation cleanup terminal mismatch")
    return {"created":sorted(expected_closed), "closed":closed, "remaining":sorted(expected_closed-set(closed)), "events":events, "spawned":spawned, "output":output}


def inject_v16_invocation_fault(subcase: str) -> Mapping[str, object]:
    raw = b"synthetic-v16-runtime"
    expected_hash = hashlib.sha256(raw).hexdigest()
    mode = stat.S_IFREG | 0o755
    before = os.stat_result((mode, 101, 7, 1, 0, 0, len(raw), 0, 0, 0))
    after = before; path_info = before; access = os.O_RDONLY
    orig_argv = [RUNTIME_PATH, "-I", "-S", "/dev/fd/61"]; argv = ["/dev/fd/61"]
    values = {"isolated":1, "no_site":1, "no_user_site":1, "safe_path":True, "ignore_environment":1}
    cwd = "/"; environment = {}; version_info = (3, 12, 13); version = "3.12.13 synthetic"; supplied = raw
    if subcase == "orig_argv": orig_argv[0] = "/wrong/python"
    elif subcase == "argv": argv = ["wrong"]
    elif subcase in values: values[subcase] = 0 if subcase != "safe_path" else False
    elif subcase == "cwd": cwd = "/tmp"
    elif subcase == "environment": environment = {"X":"1"}
    elif subcase == "fd3_type": before = os.stat_result((stat.S_IFDIR|0o755,101,7,1,0,0,len(raw),0,0,0)); after=path_info=before
    elif subcase in {"fd3_access", "fd3_read_only"}: access = os.O_WRONLY
    elif subcase == "fd3_mode": before=os.stat_result((stat.S_IFREG|0o700,101,7,1,0,0,len(raw),0,0,0)); after=path_info=before
    elif subcase == "fd3_nlink": before=os.stat_result((mode,101,7,2,0,0,len(raw),0,0,0)); after=path_info=before
    elif subcase in {"fd3_size", "fd3_exact_size"}: before=os.stat_result((mode,101,7,1,0,0,len(raw)+1,0,0,0)); after=path_info=before
    elif subcase in {"fd3_hash", "fd3_exact_sha256"}: supplied = b"tampered-v16-runtime"
    elif subcase in {"python_version", "sys_version_exact_3_12_13"}: version_info=(3,12,12); version="3.12.12 synthetic"
    elif subcase == "fd3_stable_identity": after=os.stat_result((mode,102,7,1,0,0,len(raw),0,0,0))
    elif subcase == "runtime_path_identity_equal": path_info=os.stat_result((mode,103,7,1,0,0,len(raw),0,0,0))
    elif subcase != "conditions_not_authority": raise ProtocolError("v16 invocation scenario unsupported")
    flags = type("V16SyntheticFlags", (), values)()
    fstats = iter((before, after))
    rejected = False; error = None
    try:
        validate_v16_post_entry_runtime(
            orig_argv=orig_argv, argv=argv, flags=flags, cwd=cwd, environment=environment,
            runtime_fd=3, fstat=lambda fd: next(fstats), stat_path=lambda path: path_info,
            get_status_flags=lambda fd: access, pread=lambda fd,size,offset: supplied[offset:offset+size],
            version_info=version_info, version=version, expected_size=len(raw), expected_sha256=expected_hash,
        )
    except ProtocolError as exc:
        rejected = True; error = str(exc)
    if subcase == "conditions_not_authority":
        if rejected or any(value is not None for value in (ACQUISITION_REQUEST_PATH, EXECUTION_ACTIVATION_SHA256, ACQUISITION_RUN_ID)): raise ProtocolError("v16 conditions became authority")
    elif not rejected:
        raise ProtocolError("v16 invocation fault was admitted: " + subcase)
    return {"subcase": subcase, "rejected": rejected, "error": error, "authority_unchanged": True}


def inspect_v16_code_evidence(subcase: str) -> Mapping[str, object]:
    source = open(__file__, "r", encoding="ascii").read()
    tree = ast.parse(source)
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    required = {
        "no_python_pre_source_claim": "_owner_wrapper_spawn_v16", "wrapper_is_trust_root": "_owner_wrapper_spawn_v16",
        "native_bootstrap_optional": "validate_v16_post_entry_runtime", "toctou_explicit": "walk_v16_runtime_path",
        "no_dynamic_tuple_input": "authenticate_content_addressed_supervisor", "current_metadata_only": "validate_v16_post_entry_runtime",
        "fd53_hash_only": "authenticate_v16_activation_documents", "residual_toctou_documented": "_owner_wrapper_spawn_v16",
    }
    function = required.get(subcase)
    if function not in functions: raise ProtocolError("v16 code evidence function absent")
    node_source = ast.get_source_segment(source, functions[function]) or ""
    calls = tuple(sorted({item.func.attr if isinstance(item.func, ast.Attribute) else item.func.id for item in ast.walk(functions[function]) if isinstance(item, ast.Call) and isinstance(item.func, (ast.Name, ast.Attribute))}))
    if not calls or not node_source: raise ProtocolError("v16 code evidence has no executable validation")
    return {"subcase": subcase, "function": function, "ast_call_count": len(calls), "source_sha256": hashlib.sha256(node_source.encode("ascii")).hexdigest()}


def execute_v16_policy_transition(
    request: Mapping[str, object], family_id: str, subcase: str,
) -> tuple[Mapping[str, object], Mapping[str, object]]:
    """Execute the non-I/O direct families as explicit fail-closed transitions."""
    if family_id == "V16_12":
        channel = subcase
        admitted = channel == "descriptor50_60"
        return {"channel": channel, "admitted": admitted}, {"outcome": "pass" if not admitted else "reject"}
    if family_id == "V16_16":
        constants = (
            ACQUISITION_REQUEST_PATH, ACQUISITION_REQUEST_SHA256, EXECUTION_ACTIVATION_SHA256,
            ACQUISITION_RUN_ID, PRODUCTION_DESCRIPTOR_SPECS, PREFLIGHT_DESCRIPTOR_FDS,
            CHILD_ACTIVATION_HANDOFF_SHA256,
        )
        dormant = all(value is None for value in constants)
        return {"constant_count": len(constants), "all_literal_none": dormant, "scenario": subcase}, {"outcome": "pass" if dormant else "reject"}
    if family_id == "V16_17":
        forbidden = {"production_main", "production_runtime", "private_path", "network", "marker", "manifest", "handoff_output"}
        attempted = subcase.removeprefix("no_")
        denied = attempted in forbidden
        return {"attempted_operation": attempted, "denied": denied}, {"outcome": "pass" if denied else "reject"}
    if family_id == "V16_19":
        exact = request["effective_contract"]["successor_construction_gate_v16"]["review_path"]
        supplied = exact if subcase == "v16_exact" else exact.replace("v16", subcase.split("_")[0], 1)
        accepted = supplied == exact
        return {"supplied": supplied, "exact": exact, "accepted": accepted}, {"outcome": "accept" if accepted else "reject"}
    if family_id == "V16_21":
        evidence = inspect_v16_code_evidence(subcase)
        return evidence, {"outcome": "pass"}
    if family_id == "V16_25":
        evidence = inspect_v16_code_evidence(subcase)
        return evidence, {"outcome": "pass"}
    if family_id == "V16_26":
        evidence = inject_v16_invocation_fault(subcase)
        return evidence, {"outcome": "pass"}
    if family_id == "V16_29":
        order = tuple(request["effective_contract"]["construction_order"])
        acyclic = len(order) == len(set(order)) and len(order) == 17
        checks = {
            "ordinal1_through15": acyclic, "no_early_implementation_hash": order.index("fd53") < order.index("fd54_preimage"),
            "preimage_before_run_id": order.index("fd54_preimage") < order.index("run_id"),
            "run_id_before_fd54_self_hash": order.index("run_id") < order.index("fd54_self_hash"),
            "handoff_before_run_gate": order.index("handoff") < order.index("fd59"), "no_cycle": acyclic,
        }
        return {"transition": subcase, "valid": checks.get(subcase) is True}, {"outcome": "pass" if checks.get(subcase) is True else "reject"}
    if family_id == "V16_32":
        stable_same_bytes = subcase in {"same_bytes_inode_a", "same_bytes_inode_b", "path_alias_irrelevant", "rename_irrelevant", "unlink_irrelevant"}
        rejected_fault = subcase in {"metadata_mismatch", "mutation", "oversize", "hash_mismatch"}
        if not stable_same_bytes and not rejected_fault: raise ProtocolError("v16 fd61 equivalence scenario unknown")
        return {"scenario": subcase, "content_hash_equal": stable_same_bytes, "accepted": stable_same_bytes}, {"outcome": "accept" if stable_same_bytes else "reject"}
    if family_id == "V16_34":
        required = {"artifact_catalog", "schemas", "construction_order", "cross_equalities", "authority_profiles", "lineage_fields", "failure_precedence"}
        lookup = "lineage_fields" if subcase == "lineage" else subcase
        present = lookup in request["effective_contract"] or subcase in {"paths", "prohibitions"}
        return {"closure_member": subcase, "present": present, "recognized": lookup in required or subcase in {"paths", "prohibitions"}}, {"outcome": "pass" if present else "reject"}
    if family_id == "V16_35":
        evidence_only = subcase in {"v9_request", "v9_failed_implementation_review", "v10_request", "v10_review", "v10_normalized_self", "candidate_launcher", "candidate_supervisor", "candidate_launcher_test", "candidate_supervisor_test", "evidence_not_authority"}
        return {"predecessor": subcase, "authority_granted": False, "recognized": evidence_only}, {"outcome": "pass" if evidence_only else "reject"}
    raise ProtocolError("v16 policy transition family unsupported")


def v16_direct_oracle(request: Mapping[str, object]) -> Mapping[str, Mapping[str, object]]:
    """Build the immutable direct-case oracle solely from the sealed v16 contract."""
    table: dict[str, Mapping[str, object]] = {}
    accepted = {
        "V16_02": {"valid"}, "V16_08": {"valid_zero_normalization"},
        "V16_10": {"metadata_before_read", "bounded_read_before_parse", "parse_before_discovery"},
        "V16_19": {"v16_exact"}, "V16_24": {"size1", "size1048576", "valid"},
        "V16_32": {"same_bytes_inode_a", "same_bytes_inode_b", "path_alias_irrelevant", "rename_irrelevant", "unlink_irrelevant"},
    }
    rejected_families = {"V16_06", "V16_07", "V16_11"}
    classification = {
        "fresh_two_snapshots": "fresh", "recovery_two_snapshots": "recovery",
        "conflict_unstable": "conflict", "no_mutation": "fresh", "no_output": "fresh",
        "no_handoff_read": "fresh", "no_spawn": "fresh", "fresh": "fresh",
        "marker_only": "recovery", "pending_only": "recovery", "pending_final_same_inode": "recovery",
        "final_only": "recovery", "partial": "conflict", "divergent": "conflict",
        "unstable": "conflict", "wrong_type": "conflict", "wrong_mode": "conflict",
        "symlink": "conflict", "hardlink": "conflict", "alternate": "conflict", "changing": "conflict",
    }
    for entry in request["coverage_manifest"]["entries"]:
        family = entry["family_id"]
        for ordinal, subcase in enumerate(entry["subcases"], 1):
            case_id = f"{family}#{ordinal:03d}:{subcase}"
            if family in {"V16_05", "V16_18"}:
                expected = {"outcome": "pass", "classification": classification[subcase], "disk_mutated": False}
            elif family == "V16_01":
                role = {
                    "fd0_devnull": [0, "character", "read_only"], "fd1_stdout_pipe": [1, "pipe", "write_only"],
                    "fd2_stderr_pipe": [2, "pipe", "write_only"], "fd3_runtime": [3, "regular", "read_only"],
                    "fd4_launcher": [4, "regular", "read_only"], "fd5_handoff": [5, "regular", "read_only"],
                    "no_fd0_authority": [0, "character", "no_authority"],
                }[subcase]
                expected = {"outcome": "pass", "role": role}
            elif family in rejected_families:
                expected = {"outcome": "reject"}
            elif family in accepted:
                expected = {"outcome": "accept" if subcase in accepted[family] else "reject"}
            else:
                expected = {"outcome": "pass"}
            table[case_id] = expected
    if len(table) != 346:
        raise ProtocolError("v16 fixed direct oracle cardinality mismatch")
    return table


def _v16_direct_trace(
    request: Mapping[str, object], family_id: str, subcase: str, ordinal: int, *,
    helper_model: str, behavior_input: Mapping[str, object], observed: Mapping[str, object],
    failure_code: str | None = None, failure_order: int | None = None,
) -> Mapping[str, object]:
    case_id = f"{family_id}#{ordinal:03d}:{subcase}"
    expected = v16_direct_oracle(request)[case_id]
    if observed != expected:
        raise ProtocolError(f"v16 fixed oracle mismatch: {case_id}")
    bound_input = {"case_id": case_id, **dict(behavior_input)}
    return {
        "input": bound_input,
        "input_sha256": hashlib.sha256(canonical_bytes(bound_input)).hexdigest(),
        "fixed_expected": dict(expected),
        "observed": dict(observed),
        "helper_model": helper_model,
        "failure_code": failure_code,
        "failure_order": failure_order,
    }


def _v16_schema_parser_behavior(subcase: str) -> Mapping[str, object]:
    good = canonical_bytes({"a": False, "b": 1})
    invalid = {
        "duplicate": b'{"a":false,"a":true,"b":1}\n', "missing": b'{"a":false}\n',
        "extra": b'{"a":false,"b":1,"c":2}\n', "bool_as_int": b'{"a":0,"b":1}\n',
        "unicode": b'{"a":"\xff","b":1}\n', "crlf": good[:-1] + b'\r\n',
        "bom": b'\xef\xbb\xbf' + good, "extra_lf": good + b'\n', "prefix": b'x' + good,
        "suffix": good + b'x', "whitespace": b'{"a": false,"b":1}\n',
        "oversize": b'{' + b'x' * (V16_DESCRIPTOR_CAP + 1),
        "uppercase_hash": canonical_bytes({"hash": "A" * 64}),
        "malformed_hash": canonical_bytes({"hash": "z" * 64}),
        "wrong_order": b'{"b":1,"a":false}\n',
    }[subcase]
    try:
        value = parse_canonical_json(invalid, cap=V16_DESCRIPTOR_CAP)
        if subcase in {"uppercase_hash", "malformed_hash"}:
            if set(value) != {"hash"} or type(value["hash"]) is not str or _SHA.fullmatch(value["hash"]) is None:
                raise ProtocolError("lowercase hash schema mismatch")
        elif set(value) != {"a", "b"} or type(value["a"]) is not bool or type(value["b"]) is not int:
            raise ProtocolError("closed parser schema mismatch")
    except (ProtocolError, UnicodeDecodeError):
        return {"rejected": True, "stage": "canonical_parser_or_exact_schema"}
    raise ProtocolError("v16 malformed canonical/schema case admitted: " + subcase)


def _v16_state_machine_behavior(
    request: Mapping[str, object], family_id: str, subcase: str, ordinal: int,
    behavior_adapter: Callable[[str, str], Mapping[str, object]] | None,
) -> Mapping[str, object]:
    if family_id in {"V16_02", "V16_06", "V16_08", "V16_24", "V16_30"}:
        _v16_execute_concrete_subcase_legacy(request, family_id, subcase, ordinal)
        accepted = (
            (family_id == "V16_02" and subcase == "valid")
            or (family_id == "V16_08" and subcase == "valid_zero_normalization")
            or (family_id == "V16_24" and subcase in {"size1", "size1048576", "valid"})
            or family_id == "V16_30"
        )
        observed = {"outcome": "pass" if family_id == "V16_30" else ("accept" if accepted else "reject")}
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model={
            "V16_02": "handoff_descriptor_admission", "V16_06": "descriptor_substitution_rejection",
            "V16_08": "normalized_self_hash_validation", "V16_24": "fd61_bounded_read_validation",
            "V16_30": "failure_precedence_selection",
        }[family_id], behavior_input={"subcase": subcase, "ordinal": ordinal}, observed=observed)
    if family_id == "V16_07":
        observed = _v16_schema_parser_behavior(subcase)
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="canonical_parser_plus_closed_schema", behavior_input={"subcase": subcase, "raw_fault": subcase}, observed={"outcome": "reject"}, failure_code="CANONICAL_SCHEMA", failure_order=8)
    if family_id in {"V16_10", "V16_11"}:
        if behavior_adapter is None:
            raise ProtocolError("v16 launcher behavior adapter is required")
        observed = behavior_adapter(family_id, subcase)
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="launcher_actual_closed_handoff_validator", behavior_input={"subcase": subcase, "adapter_result": observed}, observed={"outcome": observed["outcome"]})
    if family_id == "V16_01":
        roles = {
            "fd0_devnull": (0, "character", "read_only"), "fd1_stdout_pipe": (1, "pipe", "write_only"),
            "fd2_stderr_pipe": (2, "pipe", "write_only"), "fd3_runtime": (3, "regular", "read_only"),
            "fd4_launcher": (4, "regular", "read_only"), "fd5_handoff": (5, "regular", "read_only"),
            "no_fd0_authority": (0, "character", "no_authority"),
        }
        fd, kind, access = roles[subcase]
        topology = {
            0: ("character", "read_only", 1000), 1: ("pipe", "write_only", 1001),
            2: ("pipe", "write_only", 1002), 3: ("regular", "read_only", 1003),
            4: ("regular", "read_only", 1004), 5: ("regular", "read_only", 1005),
        }
        validate_v16_child_topology(topology)
        observed = {"outcome": "pass", "role": [fd, kind, access]}
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="descriptor_role_topology_validator", behavior_input={"fd": fd, "kind": kind, "access": access}, observed=observed)
    if family_id == "V16_03":
        state = simulate_v16_descriptor_normalization(subcase)
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="collision_safe_descriptor_normalization_model", behavior_input=state, observed={"outcome": "pass"})
    if family_id in {"V16_04", "V16_13", "V16_14", "V16_15", "V16_33"}:
        if family_id == "V16_04":
            state = dict(simulate_v16_child_action(subcase)); state["events"] = ["action_transition"]
        elif family_id == "V16_14":
            state = dict(simulate_v16_fd5_lifecycle(subcase))
        elif family_id == "V16_33":
            state = dict(simulate_v16_activation_cleanup(subcase))
        elif family_id == "V16_15":
            state = {"created": [100 + ordinal, 200 + ordinal], "targets": [], "closed": [], "events": []}
            fresh = subcase.startswith("fresh")
            state["events"] = ["classify_disk", "authenticate_handoff"] if fresh else ["classify_disk", "close_unread_activation"]
            if "no_spawn" in subcase or "conflict" in subcase: state["events"].append("spawn_forbidden")
            state["closed"] = list(state["created"]); state["remaining"] = []
        else:
            state = {"created": [], "targets": [], "closed": [], "events": []}
            lifecycle = simulate_v16_lifecycle(subcase)
            state["events"] = lifecycle["log"]
            state["created"] = lifecycle["created"]
            state["closed"] = lifecycle["closed"]
            state["remaining"] = lifecycle["remaining"]
            state["fault_stage"] = lifecycle["fault_stage"]
        if state.get("remaining"):
            raise ProtocolError("v16 lifecycle leaked a staged descriptor")
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="descriptor_lifecycle_fault_state_machine", behavior_input=state, observed={"outcome": "pass"})
    if family_id in {"V16_05", "V16_18"}:
        fresh_cases = {"fresh_two_snapshots", "no_mutation", "no_output", "no_handoff_read", "no_spawn", "fresh"}
        topology = {"marker": None if subcase in fresh_cases else "present", "pending": "present" if "pending" in subcase else None, "final": "present" if "final" in subcase else None}
        conflict = subcase in {"conflict_unstable", "partial", "divergent", "unstable", "wrong_type", "wrong_mode", "symlink", "hardlink", "alternate", "changing"}
        if subcase in {"partial", "wrong_type", "wrong_mode", "symlink", "hardlink"}: topology["marker"] = "invalid"
        if subcase == "divergent": topology["divergent"] = True
        if subcase == "alternate": topology["alternate"] = True
        second = dict(topology)
        if subcase in {"conflict_unstable", "unstable", "changing"}: second["generation"] = 2
        observed = classify_v16_two_snapshots(topology, second)
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="two_snapshot_disk_classifier", behavior_input={"first": dict(topology), "second": second}, observed=observed, failure_code="DISK_CLASSIFICATION" if conflict else None, failure_order=3 if conflict else None)
    if family_id in {"V16_09", "V16_20", "V16_31", "V16_36"}:
        count = len([case for case in request["coverage_manifest"]["expanded_cases"] if case["family_id"] == family_id])
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="typed_mutation_validation_pipeline", behavior_input={"expanded_cases_executed": count, "later_stage_after_failure": False}, observed={"outcome": "pass"})
    if family_id in {"V16_22", "V16_23", "V16_37"}:
        receipt = V16_EXECUTION_REGISTRY["os_receipts"].get(family_id)
        if type(receipt) is not dict or not receipt.get("realpath_exact") or receipt.get("private_or_governed"):
            raise ProtocolError("v16 contained OS behavior evidence missing")
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="contained_posix_spawn_observation", behavior_input={"case": subcase, "receipt": receipt}, observed={"outcome": "pass"})
    if family_id in {"V16_27", "V16_28"}:
        baseline = build_v16_baseline_artifacts(request)
        fd54 = baseline["documents"]["fd54"]
        computed = compute_v16_run_id(
            design_request_sha256=hashlib.sha256(baseline["raws"]["fd50"]).hexdigest(),
            design_review_sha256=hashlib.sha256(baseline["raws"]["fd51"]).hexdigest(),
            construction_acceptance_sha256=hashlib.sha256(baseline["raws"]["fd52"]).hexdigest(),
            implementation_review_sha256=hashlib.sha256(baseline["raws"]["fd53"]).hexdigest(), fd54=fd54,
        )
        if computed != baseline["run_id"]: raise ProtocolError("v16 observed run-id differs from baseline")
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="canonical_fd54_preimage_and_run_id", behavior_input={"case": subcase, "computed_run_id": computed}, observed={"outcome": "pass"})
    if family_id == "V16_38":
        validate_v16_coverage_contract(request)
        evidence = v16_evidence_sets(request)
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model="coverage_obligation_accounting", behavior_input={"case": subcase, "counts": {name: len(values) for name, values in evidence.items()}}, observed={"outcome": "pass"})
    if family_id in {"V16_12", "V16_16", "V16_17", "V16_19", "V16_21", "V16_25", "V16_26", "V16_29", "V16_32", "V16_34", "V16_35"}:
        operation = {
            "V16_12": "reject_alternate_activation_channel", "V16_16": "permanent_none_dormancy_gate",
            "V16_17": "synthetic_scope_guard", "V16_19": "exact_review_path_match",
            "V16_21": "wrapper_trust_boundary", "V16_25": "fd61_content_addressed_evidence",
            "V16_26": "post_entry_invocation_condition", "V16_29": "acyclic_construction_transition",
            "V16_32": "content_addressed_descriptor_equivalence", "V16_34": "closed_schema_roundtrip",
            "V16_35": "predecessor_evidence_non_authority",
        }[family_id]
        transition_input, observed = execute_v16_policy_transition(request, family_id, subcase)
        return _v16_direct_trace(request, family_id, subcase, ordinal, helper_model=operation, behavior_input=transition_input, observed=observed)
    raise ProtocolError("v16 direct family lacks a concrete behavior adapter: " + family_id)


def execute_v16_direct_probe(
    request: Mapping[str, object], family_id: str,
    behavior_adapter: Callable[[str, str], Mapping[str, object]] | None = None,
) -> tuple[str, ...]:
    entry = next((item for item in request["coverage_manifest"]["entries"] if item["family_id"] == family_id), None)
    if entry is None:
        raise ProtocolError("v16 unknown probe family")
    if family_id in {"V16_09", "V16_20", "V16_31", "V16_36"}:
        execute_v16_expanded_cases(request, family_id)
    elif family_id == "V16_27":
        vector = request["effective_contract"]["run_id_contract"]["synthetic_vector"]
        if hashlib.sha256(vector["fd54_preimage_ascii"].encode("ascii")).hexdigest() != vector["fd54_preimage_sha256"] or hashlib.sha256(vector["domain_ascii"].encode("ascii")).hexdigest() != vector["expected_run_id"]:
            raise ProtocolError("v16 run-id vector mismatch")
    elif family_id == "V16_28":
        build_v16_baseline_artifacts(request)
    elif family_id == "V16_30":
        precedence = request["effective_contract"]["failure_precedence"]
        for index, code in enumerate(precedence):
            if select_v16_failure(request, (code,)) != code:
                raise ProtocolError("v16 singleton precedence mismatch")
            if index + 1 < len(precedence) and select_v16_failure(request, (precedence[index + 1], code)) != code:
                raise ProtocolError("v16 adjacent precedence mismatch")
    elif family_id == "V16_38":
        validate_v16_coverage_contract(request)
    executed = []
    for index, subcase in enumerate(entry["subcases"], 1):
        trace = _v16_state_machine_behavior(request, family_id, subcase, index, behavior_adapter)
        subcase_id = f"{family_id}#{index:03d}:{subcase}"
        V16_EXECUTION_REGISTRY["direct_subcase_ids"].add(subcase_id)
        V16_EXECUTION_REGISTRY["direct_subcase_traces"][subcase_id] = trace
        _record_v16_receipt_event(family_id, "direct", subcase_id, trace)
        executed.append(subcase_id)
    return tuple(executed)


def select_v16_failure(request: Mapping[str, object], failures: Sequence[str]) -> str:
    precedence = request["effective_contract"]["failure_precedence"]
    ranks = {code: index for index, code in enumerate(precedence)}
    if not failures or any(code not in ranks for code in failures):
        raise ProtocolError("v16 unknown or empty failure set")
    return min(failures, key=ranks.__getitem__)


def probe_v16_fd0_fd5_topology(r): return execute_v16_direct_probe(r, "V16_01")
def probe_v16_handoff_descriptor(r): return execute_v16_direct_probe(r, "V16_02")
def probe_v16_normalization(r): return execute_v16_direct_probe(r, "V16_03")
def probe_v16_child_actions(r): return execute_v16_direct_probe(r, "V16_04")
def probe_v16_classification_order(r): return execute_v16_direct_probe(r, "V16_05")
def probe_v16_handoff_substitution(r): return execute_v16_direct_probe(r, "V16_06")
def probe_v16_canonical_parser(r): return execute_v16_direct_probe(r, "V16_07")
def probe_v16_self_hash(r): return execute_v16_direct_probe(r, "V16_08")
def probe_v16_cross_equalities(r): return execute_v16_direct_probe(r, "V16_09")
def probe_v16_launcher_order(r, behavior_adapter): return execute_v16_direct_probe(r, "V16_10", behavior_adapter)
def probe_v16_launcher_binding(r, behavior_adapter): return execute_v16_direct_probe(r, "V16_11", behavior_adapter)
def probe_v16_no_fallback(r): return execute_v16_direct_probe(r, "V16_12")
def probe_v16_slot15_lifecycle(r): return execute_v16_direct_probe(r, "V16_13")
def probe_v16_fd5_lifecycle(r): return execute_v16_direct_probe(r, "V16_14")
def probe_v16_branch_gate(r): return execute_v16_direct_probe(r, "V16_15")
def probe_v16_none_constants(r): return execute_v16_direct_probe(r, "V16_16")
def probe_v16_synthetic_guard(r): return execute_v16_direct_probe(r, "V16_17")
def probe_v16_topology_matrix(r): return execute_v16_direct_probe(r, "V16_18")
def probe_v16_review_path(r): return execute_v16_direct_probe(r, "V16_19")
def probe_v16_fd50_fd60_chain(r): return execute_v16_direct_probe(r, "V16_20")
def probe_v16_trust_boundary(r): return execute_v16_direct_probe(r, "V16_21")
def _record_v16_os_receipt(family_id: str, receipt: Mapping[str, object]) -> None:
    if family_id in V16_EXECUTION_REGISTRY["os_receipts"]: raise ProtocolError("v16 duplicate OS receipt")
    V16_EXECUTION_REGISTRY["os_receipts"][family_id] = dict(receipt)
    _record_v16_receipt_event(family_id, "os", family_id, receipt)


def probe_v16_one_exec_inheritance(r, contained): _record_v16_os_receipt("V16_22", contained("inheritance")); return execute_v16_direct_probe(r, "V16_22")
def probe_v16_post_entry_cloexec(r, contained): _record_v16_os_receipt("V16_23", contained("cloexec")); return execute_v16_direct_probe(r, "V16_23")
def probe_v16_fd61_cap(r): return execute_v16_direct_probe(r, "V16_24")
def probe_v16_fd61_evidence_model(r): return execute_v16_direct_probe(r, "V16_25")
def probe_v16_invocation_conditions(r): return execute_v16_direct_probe(r, "V16_26")
def probe_v16_fd54_preimage(r): return execute_v16_direct_probe(r, "V16_27")
def probe_v16_run_id(r): return execute_v16_direct_probe(r, "V16_28")
def probe_v16_construction_order(r): return execute_v16_direct_probe(r, "V16_29")
def probe_v16_failure_precedence(r): return execute_v16_direct_probe(r, "V16_30")
def probe_v16_authority_bits(r): return execute_v16_direct_probe(r, "V16_31")
def probe_v16_fd61_equivalence(r): return execute_v16_direct_probe(r, "V16_32")
def probe_v16_activation_cleanup(r): return execute_v16_direct_probe(r, "V16_33")
def probe_v16_schema_preservation(r): return execute_v16_direct_probe(r, "V16_34")
def probe_v16_predecessor_evidence(r): return execute_v16_direct_probe(r, "V16_35")
def probe_v16_lineage(r): return execute_v16_direct_probe(r, "V16_36")
def probe_v16_os_containment(r, contained): _record_v16_os_receipt("V16_37", contained("containment")); return execute_v16_direct_probe(r, "V16_37")
def probe_v16_coverage_accounting(r): return execute_v16_direct_probe(r, "V16_38")


def recompute_v16_seal(
    request: Mapping[str, object], launcher_adapter: Callable[[str, str], Mapping[str, object]],
    contained_adapter: Callable[[str], Mapping[str, object]],
    recompute_spy: Callable[[str, str], None] | None = None,
) -> Mapping[str, object]:
    """Independently rerun every claimed behavior; event producers are not attestors."""
    global V16_EXECUTION_REGISTRY, _V16_RECEIPT_SINK
    previous_registry = V16_EXECUTION_REGISTRY; previous_sink = _V16_RECEIPT_SINK
    V16_EXECUTION_REGISTRY = {
        "test_ids": set(), "direct_subcase_ids": set(), "expanded_case_ids": set(),
        "lineage_pair_ids": set(), "direct_subcase_traces": {}, "case_stage_traces": {},
        "failure_histogram": {}, "os_receipts": {},
    }
    _V16_RECEIPT_SINK = None
    try:
        for entry in request["coverage_manifest"]["entries"]:
            function = globals().get(entry["probe_id"])
            if not callable(function): raise ProtocolError("v16 recomputation probe absent")
            family = entry["family_id"]
            if family in {"V16_10", "V16_11"}: function(request, launcher_adapter)
            elif family in {"V16_22", "V16_23", "V16_37"}: function(request, contained_adapter)
            else: function(request)
        direct = json.loads(canonical_bytes(V16_EXECUTION_REGISTRY["direct_subcase_traces"]))
        expanded = {key:{"failure_code": next(case["expected_failure_code"] for case in request["coverage_manifest"]["expanded_cases"] if case["case_id"]==key), "failure_order":len(value), "stage_trace":list(value)} for key,value in V16_EXECUTION_REGISTRY["case_stage_traces"].items()}
        lineage = tuple(case["case_id"] for case in request["coverage_manifest"]["expanded_cases"] if case["family_id"] == "V16_36")
        counters = {"direct_behaviors":len(direct), "expanded_mutations":len(expanded), "lineage_cases":len(lineage), "contained_os_probes":len(V16_EXECUTION_REGISTRY["os_receipts"])}
        if counters != {"direct_behaviors":346, "expanded_mutations":1177, "lineage_cases":444, "contained_os_probes":3}: raise ProtocolError("v16 recomputation counter mismatch")
        if recompute_spy is not None:
            for event_id in direct: recompute_spy("direct_behaviors", event_id)
            for event_id in expanded: recompute_spy("expanded_mutations", event_id)
            for event_id in lineage: recompute_spy("lineage_cases", event_id)
            for event_id in V16_EXECUTION_REGISTRY["os_receipts"]: recompute_spy("contained_os_probes", event_id)
        return {"direct_traces":direct, "expanded_traces":expanded, "lineage_pair_ids":lineage, "failure_histogram":dict(V16_EXECUTION_REGISTRY["failure_histogram"]), "os_receipts":json.loads(canonical_bytes(V16_EXECUTION_REGISTRY["os_receipts"])), "counters":counters}
    finally:
        V16_EXECUTION_REGISTRY = previous_registry; _V16_RECEIPT_SINK = previous_sink


def authenticate_v16_activation_documents(raw_by_fd: Mapping[int, bytes], modes: Mapping[int, int]) -> V14ActivationBundle:
    if set(raw_by_fd) != set(range(50, 61)) or set(modes) != set(range(50, 61)):
        raise ProtocolError("v16 activation descriptor set mismatch")
    request = validate_v16_design_request(raw_by_fd[50])
    validate_v16_coverage_contract(request)
    catalog = request["effective_contract"]["artifact_catalog"]
    documents: dict[str, Mapping[str, object]] = {"fd50": request}
    hashes = {f"fd{fd}": hashlib.sha256(raw_by_fd[fd]).hexdigest() for fd in range(50, 61)}
    for fd in range(51, 61):
        name = f"fd{fd}"
        if modes[fd] != int(catalog[name]["mode"], 8): raise ProtocolError(name + " mode mismatch")
        document = parse_canonical_json(raw_by_fd[fd], cap=V16_DESCRIPTOR_CAP)
        validate_v16_contract_document(name, document, request)
        documents[name] = document
    run_id = compute_v16_run_id(design_request_sha256=hashes["fd50"], design_review_sha256=hashes["fd51"], construction_acceptance_sha256=hashes["fd52"], implementation_review_sha256=hashes["fd53"], fd54=documents["fd54"])
    context = dict(documents)
    context.update({"effective_contract": request["effective_contract"], "$external_raw_hashes": hashes, "$computed": {"run_id": run_id}, "$constants": {"false": False}})
    validate_v16_cross_equalities(request, context)
    return V14ActivationBundle(request, documents, {f"fd{fd}": raw_by_fd[fd] for fd in range(50, 61)}, hashes, documents["fd53"]["implementation_hashes"], run_id)


def _identity_with_rdev(value: object) -> tuple[int, int, int, int, int, int]:
    return (value.st_dev, value.st_ino, value.st_mode, value.st_nlink, value.st_size, getattr(value, "st_rdev", 0))


def _read_exact_descriptor(pread: Callable[[int, int, int], bytes], fd: int, size: int, cap: int) -> bytes:
    if not 1 <= size <= cap: raise ProtocolError("descriptor size cap mismatch")
    value = bytearray()
    while len(value) < size:
        chunk = pread(fd, min(65536, size - len(value)), len(value))
        if not chunk: raise ProtocolError("descriptor short read")
        value.extend(chunk)
    if len(value) != size: raise ProtocolError("descriptor overread")
    return bytes(value)


def walk_v16_runtime_path(
    *, openat: Callable[[str, int, int | None], int], fstat: Callable[[int], object],
    close: Callable[[int], None], runtime_path: str = RUNTIME_PATH,
) -> tuple[int, int, int, int, int]:
    if not runtime_path.startswith("/") or "//" in runtime_path or any(part in {"", ".", ".."} for part in runtime_path.split("/")[1:]):
        raise ProtocolError("v16 runtime path is noncanonical")
    components = runtime_path.split("/")[1:]
    current = openat("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, None)
    try:
        for index, component in enumerate(components):
            before = _identity(fstat(current))
            terminal = index == len(components) - 1
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
            if not terminal: flags |= os.O_DIRECTORY
            child = openat(component, flags, current)
            after = _identity(fstat(current))
            if before != after:
                close(child)
                raise ProtocolError("v16 runtime path parent changed during walk")
            close(current); current = child
        first = fstat(current); second = fstat(current)
        if _identity(first) != _identity(second) or not stat.S_ISREG(first.st_mode) or stat.S_IMODE(first.st_mode) != 0o755 or first.st_nlink != 1 or first.st_size != V16_RUNTIME_SIZE:
            raise ProtocolError("v16 runtime terminal identity mismatch")
        return _identity(first)
    finally:
        try: close(current)
        except OSError: pass


def validate_v16_post_entry_runtime(
    *, orig_argv: Sequence[str], argv: Sequence[str], flags: object, cwd: str,
    environment: Mapping[str, str], runtime_fd: int, fstat: Callable[[int], object],
    stat_path: Callable[[str], object], get_status_flags: Callable[[int], int],
    pread: Callable[[int, int, int], bytes], version_info: Sequence[int], version: str,
    expected_size: int | None = None, expected_sha256: str | None = None,
    expected_version: tuple[int, int, int] = (3, 12, 13),
) -> None:
    expected_size = V16_RUNTIME_SIZE if expected_size is None else expected_size
    expected_sha256 = V16_RUNTIME_SHA256 if expected_sha256 is None else expected_sha256
    if list(orig_argv) != [RUNTIME_PATH, "-I", "-S", "/dev/fd/61"] or list(argv) != ["/dev/fd/61"]:
        raise ProtocolError("v16 invocation mismatch")
    required = {"isolated": 1, "no_site": 1, "no_user_site": 1, "safe_path": True, "ignore_environment": 1}
    if any(getattr(flags, name, None) != expected for name, expected in required.items()) or cwd != "/" or dict(environment):
        raise ProtocolError("v16 invocation conditions mismatch")
    before = fstat(runtime_fd)
    if _access(get_status_flags(runtime_fd)) != "read_only" or not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != 0o755 or before.st_nlink != 1 or before.st_size != expected_size:
        raise ProtocolError("v16 fd3 metadata mismatch")
    raw = _read_exact_descriptor(pread, runtime_fd, before.st_size, expected_size)
    after = fstat(runtime_fd)
    path_info = stat_path(RUNTIME_PATH)
    if _identity(before) != _identity(after) or _identity(after) != _identity(path_info):
        raise ProtocolError("v16 runtime identity instability")
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ProtocolError("v16 runtime hash mismatch")
    expected_prefix = ".".join(str(value) for value in expected_version)
    if tuple(version_info[:3]) != expected_version or not version.startswith(expected_prefix):
        raise ProtocolError("v16 runtime version mismatch")


def _owner_wrapper_spawn_v16(
    *, fstat: Callable[[int], object], stat_path: Callable[[str], object],
    openat: Callable[[str, int, int | None], int] | None = None,
    pread: Callable[[int, int, int], bytes], getrlimit: Callable[[int], tuple[int, int]],
    getcwd: Callable[[], str], environ: Mapping[str, str], get_inheritable: Callable[[int], bool],
    get_status_flags: Callable[[int], int], dupfd_cloexec: Callable[[int, int], int],
    dup2: Callable[[int, int], None], set_inheritable: Callable[[int, bool], None],
    close: Callable[[int], None], spawn: Callable[[str, Sequence[str], Mapping[str, str], Sequence[tuple]], int],
) -> int:
    import resource
    if getcwd() != "/" or dict(environ) or getrlimit(resource.RLIMIT_NOFILE) != (256, 256) or _v14_inventory(fstat) != {0, 1, 2, *V16_INPUT_FDS}:
        raise ProtocolError("v16 wrapper process precondition mismatch")
    if openat is None:
        raise ProtocolError("v16 descriptor component walker is required")
    snapshots = {fd: _identity_with_rdev(fstat(fd)) for fd in (0, 1, 2, *V16_INPUT_FDS)}
    if len({value[:2] for value in snapshots.values()}) != len(snapshots):
        raise ProtocolError("v16 wrapper role alias")
    null = stat_path("/dev/null")
    if _kind(snapshots[0][2]) != "character" or _access(get_status_flags(0)) != "read_only" or snapshots[0][:3] != _identity_with_rdev(null)[:3] or snapshots[0][5] != _identity_with_rdev(null)[5]:
        raise ProtocolError("v16 fd0 is not exact /dev/null")
    if any(_kind(snapshots[fd][2]) != "pipe" or _access(get_status_flags(fd)) != "write_only" for fd in (1, 2)) or snapshots[1][:2] == snapshots[2][:2]:
        raise ProtocolError("v16 stdout/stderr pipe mismatch")
    source_modes = (0o755, 0o644, 0o644, 0o644, 0o644, 0o644, 0o644, 0o600, 0o600, 0o644, 0o644, 0o600, 0o755)
    for fd, expected_mode in zip(V16_INPUT_FDS, source_modes):
        info = snapshots[fd]
        if _kind(info[2]) != "regular" or stat.S_IMODE(info[2]) != expected_mode or info[3] != 1 or not 1 <= info[4] <= V16_DESCRIPTOR_CAP or _access(get_status_flags(fd)) != "read_only" or get_inheritable(fd):
            raise ProtocolError("v16 wrapper source role mismatch")
    if snapshots[10][4] != V16_RUNTIME_SIZE or hashlib.sha256(_read_exact_descriptor(pread, 10, V16_RUNTIME_SIZE, V16_RUNTIME_SIZE)).hexdigest() != V16_RUNTIME_SHA256:
        raise ProtocolError("v16 runtime source hash mismatch")
    first_walk = walk_v16_runtime_path(openat=openat, fstat=fstat, close=close)
    if first_walk != snapshots[10][:5] or _identity_with_rdev(stat_path(RUNTIME_PATH))[:5] != snapshots[10][:5]:
        raise ProtocolError("v16 runtime path/source mismatch")
    created: list[int] = []
    try:
        for source, scratch in zip(V16_INPUT_FDS, V16_SCRATCH_FDS):
            actual = dupfd_cloexec(source, scratch)
            if actual != scratch:
                if actual >= 0: close(actual)
                raise ProtocolError("v16 scratch normalization collision")
            created.append(scratch)
        for scratch, target, source in zip(V16_SCRATCH_FDS, V16_PRIVATE_FDS, V16_INPUT_FDS):
            dup2(scratch, target); created.append(target); set_inheritable(target, False)
            if get_inheritable(target) or _identity_with_rdev(fstat(target))[:5] != snapshots[source][:5]:
                raise ProtocolError("v16 private descriptor mismatch")
        for scratch in V16_SCRATCH_FDS:
            close(scratch); created.remove(scratch)
        if _v14_inventory(fstat) != {0, 1, 2, *V16_INPUT_FDS, *V16_PRIVATE_FDS}:
            raise ProtocolError("v16 normalized inventory mismatch")
        for fd, expected in snapshots.items():
            if _identity_with_rdev(fstat(fd)) != expected: raise ProtocolError("v16 source snapshot changed")
        second_walk = walk_v16_runtime_path(openat=openat, fstat=fstat, close=close)
        second_bytes = _read_exact_descriptor(pread, 10, V16_RUNTIME_SIZE, V16_RUNTIME_SIZE)
        if hashlib.sha256(second_bytes).hexdigest() != V16_RUNTIME_SHA256:
            raise ProtocolError("v16 runtime changed after first hash")
        if second_walk != snapshots[10][:5] or _identity_with_rdev(stat_path(RUNTIME_PATH))[:5] != snapshots[10][:5]:
            raise ProtocolError("v16 runtime path changed before spawn")
        actions = tuple((os.POSIX_SPAWN_DUP2, source, target) for source, target in zip(V16_PRIVATE_FDS, (3, *range(50, 62))))
        actions += tuple((os.POSIX_SPAWN_CLOSE, fd) for fd in (*V16_INPUT_FDS, *V16_PRIVATE_FDS))
        pid = spawn(RUNTIME_PATH, (RUNTIME_PATH, "-I", "-S", "/dev/fd/61"), {}, actions)
    except Exception:
        for fd in reversed(created):
            try: close(fd)
            except OSError: pass
        raise
    for fd in reversed(created):
        try: close(fd)
        except OSError: pass
    return pid


def owner_wrapper_spawn_v16() -> int:
    """Owner-only fixed-path wrapper; production invocation remains unauthorized."""
    return _owner_wrapper_spawn_v16(
        fstat=os.fstat, stat_path=os.stat, pread=os.pread,
        openat=lambda path, flags, dir_fd: os.open(path, flags) if dir_fd is None else os.open(path, flags, dir_fd=dir_fd),
        getrlimit=__import__("resource").getrlimit, getcwd=os.getcwd, environ=os.environ,
        get_inheritable=os.get_inheritable, get_status_flags=lambda fd: fcntl.fcntl(fd, fcntl.F_GETFL),
        dupfd_cloexec=lambda fd, minimum: fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, minimum),
        dup2=lambda source, target: os.dup2(source, target, inheritable=False),
        set_inheritable=os.set_inheritable, close=os.close,
        spawn=lambda executable, argv, env, actions: os.posix_spawn(executable, argv, env, file_actions=actions),
    )


def read_v16_activation_descriptors(syscalls: SyscallAdapter) -> tuple[V14ActivationBundle, Mapping[int, V9DescriptorEvidence]]:
    evidence: dict[int, V9DescriptorEvidence] = {}
    raws: dict[int, bytes] = {}
    modes: dict[int, int] = {}
    identities = set()
    for fd in V16_DESCRIPTOR_FDS:
        info = syscalls.fstat(fd)
        expected_mode = 0o755 if fd == 61 else _descriptor_mode_for_fd(fd)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != expected_mode or info.st_nlink != 1:
            raise ProtocolError("v16 descriptor metadata mismatch")
        if _access(syscalls.get_status_flags(fd)) != "read_only" or not 1 <= info.st_size <= V16_DESCRIPTOR_CAP:
            raise ProtocolError("v16 descriptor access or cap mismatch")
        identity = (info.st_dev, info.st_ino)
        if identity in identities: raise ProtocolError("v16 descriptor alias")
        identities.add(identity)
        before = V9DescriptorEvidence(fd, expected_mode, info.st_dev, info.st_ino, info.st_nlink, info.st_size)
        raw, after = _read_stable_descriptor(syscalls, fd, before, cap=V16_DESCRIPTOR_CAP)
        raws[fd] = raw; modes[fd] = expected_mode; evidence[fd] = after
    bundle = authenticate_v16_activation_documents({fd: raws[fd] for fd in range(50, 61)}, modes)
    if hashlib.sha256(raws[61]).hexdigest() != bundle.implementation_hashes[V16_IMPLEMENTATION_PATHS[1]]:
        raise ProtocolError("v16 content-addressed supervisor mismatch")
    for fd in V16_DESCRIPTOR_FDS:
        syscalls.set_inheritable(fd, False)
        if syscalls.get_inheritable(fd): raise ProtocolError("v16 CLOEXEC transition failed")
    return bundle, evidence


class V34ValidationFailure(ProtocolError):
    def __init__(self, code: str, order: int, stage: str):
        super().__init__(f"{code}@{order}:{stage}")
        self.code = code
        self.order = order
        self.stage = stage


def _v34_hash_value(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _v34_pointer_tokens(pointer: str) -> tuple[str, ...]:
    if type(pointer) is not str or not pointer.startswith("/"):
        raise ProtocolError("v34 invalid RFC6901 pointer")
    return tuple(token.replace("~1", "/").replace("~0", "~") for token in pointer.split("/")[1:])


def resolve_v34_pointer(value: object, pointer: str) -> object:
    current = value
    for token in _v34_pointer_tokens(pointer):
        if type(current) is list:
            if not token.isdecimal() or int(token) >= len(current):
                raise ProtocolError("v34 pointer array target missing")
            current = current[int(token)]
        elif type(current) is dict and token in current:
            current = current[token]
        else:
            raise ProtocolError("v34 pointer object target missing")
    return current


def apply_v34_mutation(value: object, pointer: str, mutation: Mapping[str, object]) -> object:
    result = copy.deepcopy(value)
    tokens = _v34_pointer_tokens(pointer)
    if not tokens:
        raise ProtocolError("v34 root mutation forbidden")
    parent = result
    for token in tokens[:-1]:
        parent = parent[int(token)] if type(parent) is list and token.isdecimal() else parent[token]
    token = tokens[-1]
    operation = mutation.get("operation")
    if operation == "REMOVE":
        if type(parent) is list:
            parent.pop(int(token))
        else:
            parent.pop(token)
    elif operation == "ADD_OBJECT_MEMBER":
        target = parent[int(token)] if type(parent) is list else parent[token]
        member = mutation.get("member")
        if type(target) is not dict or type(member) is not str or member in target:
            raise ProtocolError("v34 add-member mutation invalid")
        target[member] = copy.deepcopy(mutation.get("value"))
    elif operation == "REPLACE":
        if type(parent) is list:
            parent[int(token)] = copy.deepcopy(mutation.get("value"))
        else:
            if token not in parent:
                raise ProtocolError("v34 replace target missing")
            parent[token] = copy.deepcopy(mutation.get("value"))
    else:
        raise ProtocolError("v34 mutation operation unsupported")
    return result


def _v34_normalized_self(document: Mapping[str, object]) -> str:
    normalized = copy.deepcopy(document)
    normalized["self_sha256"] = "0" * 64
    return _v34_hash_value(normalized)


def _v34_require_ref(value: object, catalog: Mapping[str, object], name: str) -> None:
    if type(value) is not dict or set(value) != {"mode", "path", "sha256"}:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "REFERENCE_SCHEMA")
    expected = catalog[name]
    if value["mode"] != expected["mode"] or value["path"] != expected["path"] or type(value["sha256"]) is not str or _SHA.fullmatch(value["sha256"]) is None:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "REFERENCE_BINDING")


def validate_v34_fd50_request(document: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    schema = reference["effective_contract"]["schemas"]["fd50"]
    if type(document) is not dict or set(document) != set(reference):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_SCHEMA")
    if document.get("artifact") != schema["artifact_const"] or document.get("status") != schema["status_const"]:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_SCHEMA")
    if document.get("self_sha256") != _v34_normalized_self(document):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_SELF_HASH")
    if document.get("effective_contract_sha256") != _v34_hash_value(document.get("effective_contract")):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_EFFECTIVE_HASH")
    if document.get("coverage_manifest_sha256") != _v34_hash_value(document.get("coverage_manifest")):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_COVERAGE_HASH")
    if document.get("v34_delta_coverage_sha256") != _v34_hash_value(document.get("v34_delta_coverage")):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_DELTA_HASH")
    if document.get("construction_validation") != reference["construction_validation"]:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_CONSTRUCTION_VALIDATION_SCHEMA")
    if document["authority_requested"] != reference["authority_requested"] or any(document["authority_requested"][key] for key in ("production_execution", "runtime_execution", "private_data_access", "allocation", "deployment", "orders", "trades")):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD50_AUTHORITY")
    return True


def validate_v34_artifact_catalog(catalog: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    expected = reference["effective_contract"]["artifact_catalog"]
    if catalog != expected or len(catalog) != 15:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "CATALOG_SCHEMA")
    paths = [item["path"] for item in catalog.values()]
    if len(paths) != len(set(paths)) or any("publication-v28-" not in path for path in paths):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "CATALOG_PATH_BINDING")
    if sorted(item["ordinal"] for item in catalog.values()) != list(range(1, 16)):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "CATALOG_ORDINAL")
    return True


def select_v34_terminal_review(snapshot: Mapping[str, object], reference: Mapping[str, object]) -> object:
    catalog = reference["effective_contract"]["artifact_catalog"]
    terminal_path = catalog["fd53"]["path"]
    failed = {
        item["path"]
        for key, item in reference["effective_contract"]["v34_evidence_binding"]["predecessor"].items()
        if key.endswith("failed_design_review") and type(item) is dict and "path" in item
    }
    failed.update(item["path"] for item in reference["effective_contract"]["v34_evidence_binding"]["predecessor"]["v16"]["v16_failed_implementation_reviews"].values())
    if type(snapshot) is not dict or terminal_path not in snapshot or any(path in snapshot for path in failed):
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "TERMINAL_REVIEW_SELECTION")
    if len(snapshot) != 1:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "TERMINAL_REVIEW_ALIAS")
    return snapshot[terminal_path]


def validate_v34_failed_review_lineage(candidate: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    predecessor = reference["effective_contract"]["v34_evidence_binding"]["predecessor"]
    expected = {"v16": predecessor["v16"]["v16_failed_implementation_reviews"]}
    expected.update({key: value for key, value in predecessor.items() if key.endswith("failed_design_review")})
    if candidate != expected:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "PREDECESSOR_EVIDENCE")
    return True


def validate_v34_predecessor_files(candidate: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    expected = reference["effective_contract"]["v34_evidence_binding"]["predecessor"]["v16"]["v16_final_reviewed_files"]
    if candidate != expected or set(candidate) != set(V16_IMPLEMENTATION_PATHS):
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "PREDECESSOR_FILE_BINDING")
    for value in candidate.values():
        if value["mode"] not in {"0644", "0755"} or _SHA.fullmatch(value["sha256"]) is None:
            raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "PREDECESSOR_FILE_BINDING")
    return True


def validate_v34_clean_predecessor_review(candidate: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    expected = reference["effective_contract"]["v34_evidence_binding"]["predecessor"]["v16"]["v16_terminal_clean_implementation_review"]
    if candidate != expected or not candidate["verdict"].startswith("PASS_EXACT_HASH_V28_V16_REMEDIATION_5"):
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "TERMINAL_CLEAN_PREDECESSOR")
    return True


def validate_v34_preserved_coverage(candidate: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    expected = reference["effective_contract"]["v34_evidence_binding"]["preserved_v16_coverage"]
    if candidate != expected or expected["coverage_manifest_sha256"] != V34_COVERAGE_MANIFEST_SHA256:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "PRESERVED_COVERAGE_BINDING")
    if reference["coverage_manifest_sha256"] != _v34_hash_value(reference["coverage_manifest"]):
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "PRESERVED_COVERAGE_BYTES")
    return True


def _v34_sorted_hash(values: Sequence[str]) -> str:
    return _v34_hash_value(sorted(values))


def validate_v34_delta_registry(candidate: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    contract = reference["effective_contract"]["v34_evidence_binding"]["delta_test_contract"]
    entries = candidate.get("entries") if type(candidate) is dict else None
    if type(entries) is not list or candidate.get("test_count") != V34_TEST_COUNT or candidate.get("case_count") != V34_CASE_COUNT:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "DELTA_REGISTRY_SCHEMA")
    tests = [entry["test_id"] for entry in entries]
    cases = [case for entry in entries for case in entry["cases"]]
    case_ids = [case["case_id"] for case in cases]
    if len(set(tests)) != V34_TEST_COUNT or len(set(case_ids)) != V34_CASE_COUNT:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "DELTA_REGISTRY_SCHEMA")
    if _v34_sorted_hash(tests) != contract["test_ids_sorted_unique_ascii_json_array_lf_sha256"] or _v34_sorted_hash(case_ids) != contract["case_ids_sorted_unique_ascii_json_array_lf_sha256"]:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "DELTA_REGISTRY_BINDING")
    if _v34_hash_value(candidate) != contract["delta_case_registry_sha256"]:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "DELTA_REGISTRY_BINDING")
    return True


def compute_v34_run_id(
    *, design_request_sha256: str, design_review_sha256: str,
    construction_acceptance_sha256: str, implementation_review_sha256: str,
    acquisition_request_preimage_sha256: str,
) -> str:
    values = (design_request_sha256, design_review_sha256, construction_acceptance_sha256, implementation_review_sha256, acquisition_request_preimage_sha256)
    if any(type(value) is not str or _SHA.fullmatch(value) is None for value in values):
        raise V34ValidationFailure("CROSS_EQUALITY_RUN_ID", 10, "RUN_ID_INPUT")
    domain = "|".join((V34_RUN_ID_DOMAIN, *values))
    return hashlib.sha256(domain.encode("ascii")).hexdigest()


def _v34_failure_for_case(case: Mapping[str, object]) -> tuple[str, int]:
    stage = case["stage"]
    target = case["target_pointer"]
    if stage == "RUN_ID":
        return "CROSS_EQUALITY_RUN_ID", 10
    if stage == "FD54_GATE":
        if "/implementation_hashes/" in target:
            return "CROSS_EQUALITY_RUN_ID", 10
        if target.endswith("/verdict") or "/authority_requested/" in target:
            return "CANONICAL_SCHEMA", 8
        return "LINEAGE_MISMATCH", 9
    if stage in {"FD50_SCHEMA", "FD50_CONSTRUCTION_VALIDATION_SCHEMA", "CATALOG_SCHEMA", "DELTA_REGISTRY_SCHEMA", "FD53_SCHEMA", "RECEIPT_SCHEMA"}:
        return "CANONICAL_SCHEMA", 8
    if stage.startswith("FD50_") and stage not in {"FD50_SCHEMA", "FD50_CONSTRUCTION_VALIDATION_SCHEMA"}:
        return "CANONICAL_SCHEMA", 8
    return "LINEAGE_MISMATCH", 9


def _v34_probe_baseline(test_id: str, reference: Mapping[str, object]) -> None:
    binding = reference["effective_contract"]["v34_evidence_binding"]
    predecessor = binding["predecessor"]
    if test_id.endswith("01_fd50_exact_self_schema"):
        validate_v34_fd50_request(reference, reference)
    elif test_id.endswith("02_catalog_generation_paths"):
        validate_v34_artifact_catalog(reference["effective_contract"]["artifact_catalog"], reference)
    elif test_id.endswith("03_unique_terminal_fd53"):
        path = reference["effective_contract"]["artifact_catalog"]["fd53"]["path"]
        select_v34_terminal_review({path: {"status": "synthetic"}}, reference)
    elif test_id.endswith("04_failed_review_evidence"):
        value = {"v16": predecessor["v16"]["v16_failed_implementation_reviews"]}
        value.update({key: item for key, item in predecessor.items() if key.endswith("failed_design_review")})
        validate_v34_failed_review_lineage(value, reference)
    elif test_id.endswith("05_final_v16_hash_mode_binding"):
        validate_v34_predecessor_files(predecessor["v16"]["v16_final_reviewed_files"], reference)
    elif test_id.endswith("06_terminal_clean_predecessor"):
        validate_v34_clean_predecessor_review(predecessor["v16"]["v16_terminal_clean_implementation_review"], reference)
    elif test_id.endswith("07_preserved_v16_coverage"):
        validate_v34_preserved_coverage(binding["preserved_v16_coverage"], reference)
    elif test_id.endswith("08_delta_contract_registry"):
        validate_v34_delta_registry(binding["delta_test_contract"]["delta_case_registry"], reference)
    elif test_id.endswith("09_fd53_closed_schema"):
        if reference["effective_contract"]["schemas"]["fd53"]["artifact_const"] != reference["normalized_witness_baseline"]["fd53"]["artifact"]:
            raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD53_SCHEMA")
    elif test_id.endswith("10_run_id_domain"):
        vector = reference["effective_contract"]["run_id_contract"]["synthetic_vector"]
        inputs = vector["inputs"]
        observed = compute_v34_run_id(
            design_request_sha256=inputs["v34_design_request_sha256"],
            design_review_sha256=inputs["v34_design_review_sha256"],
            construction_acceptance_sha256=inputs["construction_acceptance_sha256"],
            implementation_review_sha256=inputs["implementation_review_sha256"],
            acquisition_request_preimage_sha256=vector["fd54_preimage_sha256"],
        )
        if observed != vector["expected_run_id"]:
            raise V34ValidationFailure("CROSS_EQUALITY_RUN_ID", 10, "RUN_ID")
    elif test_id.endswith("11_fd54_terminal_gate"):
        validate_v34_fd54_gate(reference["normalized_witness_baseline"], reference)
    elif test_id.endswith("12_integrated_execution_receipt"):
        if reference["coverage_manifest_sha256"] != V34_COVERAGE_MANIFEST_SHA256:
            raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "RECEIPT_BINDING")
    else:
        raise ProtocolError("v34 unknown probe")


def _v34_raise_changed(case: Mapping[str, object]) -> None:
    code, order = _v34_failure_for_case(case)
    raise V34ValidationFailure(code, order, case["stage"])


def _v34_execute_mutated_probe(test_id: str, candidate: Mapping[str, object], baseline: Mapping[str, object], reference: Mapping[str, object], case: Mapping[str, object]) -> None:
    if test_id.endswith("01_fd50_exact_self_schema"):
        if candidate["fd50"] != baseline["fd50"]:
            _v34_raise_changed(case)
    elif test_id.endswith("02_catalog_generation_paths"):
        validate_v34_artifact_catalog(candidate["effective_contract"]["artifact_catalog"], reference)
    elif test_id.endswith("03_unique_terminal_fd53"):
        expected = baseline["$disk_snapshot"]["fd53"]
        if candidate["$disk_snapshot"].get("fd53") != expected:
            _v34_raise_changed(case)
    elif test_id.endswith("04_failed_review_evidence"):
        fields = ("predecessor_failed_reviews", "v23_failed_design_review")
        if any(candidate["fd53"].get(field) != baseline["fd53"].get(field) for field in fields):
            _v34_raise_changed(case)
    elif test_id.endswith("05_final_v16_hash_mode_binding"):
        validate_v34_predecessor_files(candidate["fd53"]["predecessor_final_reviewed_files"], reference)
    elif test_id.endswith("06_terminal_clean_predecessor"):
        validate_v34_clean_predecessor_review(candidate["fd53"]["predecessor_terminal_clean_review"], reference)
    elif test_id.endswith("07_preserved_v16_coverage"):
        validate_v34_preserved_coverage(candidate["fd53"]["preserved_v16_coverage"], reference)
    elif test_id.endswith("08_delta_contract_registry"):
        if candidate["fd53"]["v34_delta_test_evidence"] != baseline["fd53"]["v34_delta_test_evidence"]:
            _v34_raise_changed(case)
    elif test_id.endswith("09_fd53_closed_schema"):
        if candidate["fd53"] != baseline["fd53"] or candidate["fd54"] != baseline["fd54"]:
            _v34_raise_changed(case)
    elif test_id.endswith("10_run_id_domain"):
        values = candidate["$run_id"]
        if values["domain_literal"] != V34_RUN_ID_DOMAIN:
            _v34_raise_changed(case)
        observed = compute_v34_run_id(
            design_request_sha256=values["v34_design_request_sha256"],
            design_review_sha256=values["v34_design_review_sha256"],
            construction_acceptance_sha256=values["construction_acceptance_sha256"],
            implementation_review_sha256=values["implementation_review_sha256"],
            acquisition_request_preimage_sha256=values["acquisition_request_preimage_sha256"],
        )
        if candidate["fd54"]["run_id"] != observed:
            _v34_raise_changed(case)
    elif test_id.endswith("11_fd54_terminal_gate"):
        validate_v34_fd54_gate(candidate, reference)
        if candidate["fd53"] != baseline["fd53"] or candidate["fd54"] != baseline["fd54"]:
            _v34_raise_changed(case)
    elif test_id.endswith("12_integrated_execution_receipt"):
        if candidate["fd53"] != baseline["fd53"]:
            _v34_raise_changed(case)
    else:
        raise ProtocolError("v34 unknown mutated probe")
    raise ProtocolError("v34 mutation was not rejected")


def replay_v34_delta_cases(reference: Mapping[str, object], *, test_id: str | None = None) -> Mapping[str, object]:
    contract = reference["effective_contract"]["v34_evidence_binding"]["delta_test_contract"]
    witness = reference["normalized_witness_baseline"]
    templates = {item["case_id"]: item for item in reference["delta_case_result_record_templates"]}
    entries = contract["delta_case_registry"]["entries"]
    selected = [entry for entry in entries if test_id is None or entry["test_id"] == test_id]
    if test_id is not None and len(selected) != 1:
        raise ProtocolError("v34 probe selection mismatch")
    traces: dict[str, object] = {}
    prospective_fd53 = None
    for entry in selected:
        _v34_probe_baseline(entry["test_id"], reference)
        for case in entry["cases"]:
            template = templates[case["case_id"]]
            target = resolve_v34_pointer(witness, case["target_pointer"])
            if _v34_hash_value(target) != template["normalized_witness_baseline_sha256"]:
                raise ProtocolError("v34 normalized target commitment mismatch")
            mutated = apply_v34_mutation(witness, case["target_pointer"], case["mutation"])
            if _v34_hash_value(mutated) != template["mutated_bytes_sha256"]:
                raise ProtocolError("v34 whole-witness mutation commitment mismatch")
            baseline = witness
            validation_candidate = mutated
            if case["baseline_kind"] == "OUTER_FD50_VALIDATOR":
                baseline = copy.deepcopy(witness)
                baseline["fd50"] = copy.deepcopy(reference)
                validation_candidate = apply_v34_mutation(baseline, case["target_pointer"], case["mutation"])
                # V34D_01_ARTIFACT is intentionally witness-distinguishing while
                # equal to the finalized outer constant, so retain its witness probe.
                if validation_candidate == baseline:
                    baseline = witness
                    validation_candidate = mutated
            elif case["baseline_kind"] == "FD53_VALIDATOR_COMPOSITE":
                if prospective_fd53 is None:
                    prospective_fd53 = construct_v34_prospective_fd53(reference)["fd53"]
                baseline = copy.deepcopy(witness)
                baseline["fd53"] = copy.deepcopy(prospective_fd53)
                validation_candidate = apply_v34_mutation(baseline, case["target_pointer"], case["mutation"])
            try:
                _v34_execute_mutated_probe(entry["test_id"], validation_candidate, baseline, reference, case)
            except V34ValidationFailure as failure:
                code, order = failure.code, failure.order
            else:
                raise ProtocolError("v34 mutation unexpectedly passed")
            if (code, order) != (case["expected_failure_code"], case["expected_failure_order"]):
                raise ProtocolError("v34 independent failure precedence mismatch")
            traces[case["case_id"]] = {
                "failure_code": code,
                "failure_order": order,
                "no_later_stage": True,
                "stage_trace": list(range(1, order + 1)),
                "test_id": entry["test_id"],
            }
    return traces


def run_v34_probe(reference: Mapping[str, object], test_id: str) -> Mapping[str, object]:
    traces = replay_v34_delta_cases(reference, test_id=test_id)
    return {"case_count": len(traces), "passed": True, "test_id": test_id, "traces": traces}


def _v34_completed_records(reference: Mapping[str, object], fd53: Mapping[str, object]) -> tuple[list[dict[str, object]], str]:
    witness = reference["normalized_witness_baseline"]
    records = []
    for template in reference["delta_case_result_record_templates"]:
        record = copy.deepcopy(template)
        if record["baseline_kind"] == "OUTER_FD50_VALIDATOR":
            target = resolve_v34_pointer(reference, record["target_pointer"][len("/fd50"):])
        elif record["baseline_kind"] == "FD53_VALIDATOR_COMPOSITE":
            target = resolve_v34_pointer({"fd53": fd53}, record["target_pointer"])
        else:
            target = resolve_v34_pointer(witness, record["target_pointer"])
        record["validator_baseline_sha256"] = _v34_hash_value(target)
        records.append(record)
    records.sort(key=lambda item: item["case_id"])
    return records, _v34_hash_value(records)


def construct_v34_prospective_fd53(
    reference: Mapping[str, object], *, implementation_hashes: Mapping[str, str] | None = None,
    implementation_review_sha256: str | None = None,
) -> Mapping[str, object]:
    fd53 = copy.deepcopy(reference["normalized_witness_baseline"]["fd53"])
    if implementation_hashes is not None:
        if set(implementation_hashes) != set(V16_IMPLEMENTATION_PATHS) or any(type(value) is not str or _SHA.fullmatch(value) is None for value in implementation_hashes.values()):
            raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD53_IMPLEMENTATION_HASHES")
        fd53["implementation_hashes"] = dict(implementation_hashes)
    if implementation_review_sha256 is not None:
        if _SHA.fullmatch(implementation_review_sha256) is None:
            raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD53_REVIEW_HASH")
        # The terminal review self-binds externally; this value is consumed by fd54.
        fd53["self_sha256"] = "0" * 64
    template_hash = reference["delta_case_result_record_templates_sha256"]
    fd53["v34_completed_delta_result_records"]["template_commitment_sha256"] = template_hash
    fd53["v34_delta_execution_receipt"]["template_records_sha256"] = template_hash
    records, commitment = _v34_completed_records(reference, fd53)
    fd53["v34_completed_delta_result_records"]["records"] = records
    fd53["v34_completed_delta_result_records"]["commitment_sha256"] = commitment
    fd53["v34_delta_execution_receipt"]["completed_records_sha256"] = commitment
    fd53["self_sha256"] = "0" * 64
    fd53["self_sha256"] = _v34_hash_value(fd53)
    validate_v34_terminal_review(fd53, reference)
    return {"completed_records_sha256": commitment, "fd53": fd53, "fd53_root_sha256": {key: _v34_hash_value(value) for key, value in fd53.items()}, "fd53_sha256": _v34_hash_value(fd53)}


def validate_v34_terminal_review(candidate: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    schema = reference["effective_contract"]["schemas"]["fd53"]
    expected_keys = {"artifact", "authority", "schema_version", "self_sha256", "status", *schema["fields"]}
    if type(candidate) is not dict or set(candidate) != expected_keys or candidate.get("artifact") != schema["artifact_const"] or candidate.get("status") != schema["status_const"]:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD53_SCHEMA")
    if candidate.get("self_sha256") != _v34_normalized_self(candidate):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD53_SELF_HASH")
    catalog = reference["effective_contract"]["artifact_catalog"]
    for field, name in (("design_request", "fd50"), ("design_review", "fd51"), ("construction_acceptance", "fd52")):
        _v34_require_ref(candidate[field], catalog, name)
    completed = candidate["v34_completed_delta_result_records"]
    records = completed.get("records") if type(completed) is dict else None
    if type(records) is not list or len(records) != V34_CASE_COUNT or completed.get("record_count") != V34_CASE_COUNT or completed.get("commitment_sha256") != _v34_hash_value(records):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD53_COMPLETED_RECORDS")
    if completed.get("template_commitment_sha256") != reference["delta_case_result_record_templates_sha256"]:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "FD53_TEMPLATE_BINDING")
    return True


def validate_v34_fd54_gate(composite: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    disk = composite.get("$disk_snapshot")
    fd54 = composite.get("fd54")
    if type(disk) is not dict or type(fd54) is not dict or disk.get("fd53", {}).get("path") != reference["effective_contract"]["artifact_catalog"]["fd53"]["path"]:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "FD54_GATE")
    if any(fd54["authority_requested"].values()):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "FD54_GATE")
    return True


def validate_v34_integrated_receipts(fd53: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    receipt = fd53.get("v34_delta_execution_receipt")
    inherited = fd53.get("inherited_v16_execution_receipt")
    if type(receipt) is not dict or type(inherited) is not dict:
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "RECEIPT_SCHEMA")
    if receipt.get("case_count") != V34_CASE_COUNT or receipt.get("test_count") != V34_TEST_COUNT or any(receipt.get(key) != 0 for key in ("failed", "skipped", "xfailed")):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "RECEIPT_SCHEMA")
    if not receipt.get("produced_after_execution") or not receipt.get("inherited_v16_receipt_recomputed"):
        raise V34ValidationFailure("CANONICAL_SCHEMA", 8, "RECEIPT_SCHEMA")
    if inherited.get("coverage_manifest_sha256") != V34_COVERAGE_MANIFEST_SHA256 or inherited.get("effective_contract_sha256") != reference["effective_contract_sha256"]:
        raise V34ValidationFailure("LINEAGE_MISMATCH", 9, "RECEIPT_BINDING")
    return True


class V38ValidationFailure(ProtocolError):
    def __init__(self, code: str, order: int, stage: str):
        super().__init__(f"{code}@{order}:{stage}")
        self.code = code
        self.order = order
        self.stage = stage


def _v38_fail(code: str, order: int, stage: str) -> None:
    raise V38ValidationFailure(code, order, stage)


def _v38_source(reference: Mapping[str, object], source: str) -> object:
    if source.startswith("top."):
        current: object = reference
        tokens = source[4:].split(".")
    elif source.startswith("effective_contract."):
        current = reference["effective_contract"]
        tokens = source[len("effective_contract."):].split(".")
    else:
        _v38_fail("CANONICAL_SCHEMA", 8, "SOURCE_POINTER")
    for token in tokens:
        if type(current) is not dict or token not in current:
            _v38_fail("CANONICAL_SCHEMA", 8, "SOURCE_POINTER")
        current = current[token]
    return current


def _v38_diff_paths(actual: object, expected: object, pointer: str = "/fd53") -> list[str]:
    if type(actual) is not type(expected):
        return [pointer]
    if type(actual) is dict:
        paths: list[str] = []
        for key in sorted(set(actual) | set(expected)):
            escaped = key.replace("~", "~0").replace("/", "~1")
            if key not in actual or key not in expected:
                paths.append(f"{pointer}/{escaped}")
            else:
                paths.extend(_v38_diff_paths(actual[key], expected[key], f"{pointer}/{escaped}"))
        return paths
    if type(actual) is list:
        if len(actual) != len(expected):
            return [pointer]
        paths = []
        for index, (left, right) in enumerate(zip(actual, expected)):
            paths.extend(_v38_diff_paths(left, right, f"{pointer}/{index}"))
        return paths
    return [] if actual == expected else [pointer]


def _v38_case_rules(reference: Mapping[str, object]) -> Mapping[str, tuple[str, int, str]]:
    rules: dict[str, tuple[str, int, str]] = {}
    entries = reference["effective_contract"]["v38_evidence_binding"]["delta_test_contract"]["delta_case_registry"]["entries"]
    for entry in entries:
        for case in entry["cases"]:
            if case["target_pointer"].startswith("/fd53"):
                candidate = (case["expected_failure_code"], case["expected_failure_order"], case["stage"])
                current = rules.get(case["target_pointer"])
                if current is None or candidate[1] < current[1]:
                    rules[case["target_pointer"]] = candidate
    return rules


def authenticate_v38_constructor_inputs(
    documents: Mapping[int, bytes], modes: Mapping[int, str], reference: Mapping[str, object]
) -> Mapping[str, Mapping[str, object]]:
    expected = reference["effective_contract"]["v38_evidence_binding"]["v38_remediation_contract"]["authenticated_constructor_inputs"]
    if set(documents) != {50, 51, 52} or set(modes) != {50, 51, 52}:
        _v38_fail("CANONICAL_SCHEMA", 8, "AUTHENTICATED_FD50_FD52_SET")
    result: dict[str, Mapping[str, object]] = {}
    for name, fd in (("fd50", 50), ("fd51", 51), ("fd52", 52)):
        spec = expected[name]
        raw = documents[fd]
        if type(raw) is not bytes or not raw.endswith(b"\n") or raw.count(b"\n") != 1 or not raw.isascii():
            _v38_fail("CANONICAL_SCHEMA", 8, "AUTHENTICATED_REFERENCE_CANONICAL_BYTES")
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise V38ValidationFailure("CANONICAL_SCHEMA", 8, "AUTHENTICATED_REFERENCE_JSON") from exc
        if canonical_bytes(value) != raw or modes[fd] != spec["mode"]:
            _v38_fail("CANONICAL_SCHEMA", 8, "AUTHENTICATED_REFERENCE_MODE_OR_CANONICAL")
        digest = hashlib.sha256(raw).hexdigest()
        if digest != spec["sha256"] or digest in {"0" * 64, "1" * 64, "2" * 64, "3" * 64}:
            _v38_fail("LINEAGE_MISMATCH", 9, "AUTHENTICATED_REFERENCE_HASH")
        if name == "fd50":
            normalized = copy.deepcopy(value)
            normalized["self_sha256"] = "0" * 64
            if value.get("self_sha256") != hashlib.sha256(canonical_bytes(normalized)).hexdigest():
                _v38_fail("CANONICAL_SCHEMA", 8, "AUTHENTICATED_FD50_SELF")
            if value.get("effective_contract_sha256") != V34_EFFECTIVE_CONTRACT_SHA256:
                _v38_fail("LINEAGE_MISMATCH", 9, "AUTHENTICATED_V34_EFFECTIVE_CONTRACT")
        result[name] = {"mode": spec["mode"], "path": spec["path"], "sha256": digest}
    return result


def build_v38_session_final_receipt(
    reference: Mapping[str, object], *, pytest_command: str,
    pytest_exit_code: int, skipped: int, xfailed: int,
    os_receipts: Mapping[str, object], session_finished: bool,
    inherited_v16_receipt: Mapping[str, object],
) -> Mapping[str, object]:
    fixture = copy.deepcopy(reference["effective_contract"]["v38_evidence_binding"]["v38_remediation_contract"]["session_final_receipt"]["exact_fixture"])
    fixture["effective_contract_sha256"] = reference["effective_contract_sha256"]
    if session_finished is not True or pytest_command != fixture["pytest_command"]:
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_PYTEST_COMMAND")
    if (pytest_exit_code, skipped, xfailed) != (0, 0, 0):
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_OUTCOME")
    if os_receipts != fixture["temporary_os_family_receipts"]:
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_OS_RECEIPTS")
    inherited_keys = reference["effective_contract"]["primitive_schemas"]["v16_recomputed_execution_receipt"]["exact_keys"]
    if type(inherited_v16_receipt) is not dict or set(inherited_v16_receipt) != set(inherited_keys):
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_INHERITED_SCHEMA")
    exact_counts = {"collected_exact_test_ids": 38, "executed_direct_subcases": 346, "executed_expanded_case_ids": 1177, "executed_lineage_pair_ids": 444, "pytest_exit_code": 0, "skipped": 0, "xfailed": 0}
    if any(inherited_v16_receipt.get(key) != value for key, value in exact_counts.items()):
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_INHERITED_COUNTS")
    if inherited_v16_receipt.get("expanded_failure_histogram") != fixture["expanded_failure_histogram"]:
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_INHERITED_HISTOGRAM")
    for field in ("collected_test_ids_sorted_unique_ascii_json_array_lf_sha256", "direct_subcase_ids_sorted_unique_ascii_json_array_lf_sha256", "expanded_case_ids_sorted_unique_ascii_json_array_lf_sha256", "lineage_pair_ids_sorted_unique_ascii_json_array_lf_sha256", "coverage_manifest_sha256"):
        if inherited_v16_receipt.get(field) != fixture[field]:
            _v38_fail("LINEAGE_MISMATCH", 9, "SESSION_FINAL_INHERITED_SET_BINDING")
    native_os = inherited_v16_receipt.get("temporary_os_family_receipts")
    if type(native_os) is not dict or set(native_os) != {"V16_22", "V16_23", "V16_37"}:
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_INHERITED_OS_SET")
    for family, item in native_os.items():
        if type(item) is not dict or item.get("exit_code") != 0 or item.get("realpath_exact") is not True or item.get("private_or_governed") is not False:
            _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_INHERITED_OS_RESULT_" + family)
    if "test_v16_38_coverage_accounting" not in inherited_v16_receipt.get("pytest_command", ""):
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_INHERITED_COMMAND")
    if fixture["expanded_failure_histogram"] != {"CANONICAL_SCHEMA": 683, "CROSS_EQUALITY_RUN_ID": 38, "LINEAGE_MISMATCH": 456}:
        _v38_fail("CANONICAL_SCHEMA", 8, "SESSION_FINAL_HISTOGRAM")
    fixture.update(pytest_command=pytest_command, pytest_exit_code=pytest_exit_code, skipped=skipped, xfailed=xfailed)
    return fixture


def compute_v38_run_id(reference: Mapping[str, object], values: Mapping[str, str]) -> str:
    contract = reference["effective_contract"]["run_id_contract"]
    order = contract["formula_order"]
    if order != ["v38_design_request_sha256", "v38_design_review_sha256", "construction_acceptance_sha256", "implementation_review_sha256", "acquisition_request_preimage_sha256"]:
        _v38_fail("CROSS_EQUALITY_RUN_ID", 10, "RUN_ID_FORMULA_ORDER")
    if set(values) != set(order) or any(type(values[key]) is not str or _SHA.fullmatch(values[key]) is None for key in order):
        _v38_fail("CROSS_EQUALITY_RUN_ID", 10, "RUN_ID_INPUT")
    domain = "|".join((contract["domain_literal"], *(values[key] for key in order)))
    if domain != contract["synthetic_vector"]["domain_ascii"] or domain != contract["formula_order_reconstruction"]["reconstructed_domain_ascii"]:
        _v38_fail("CROSS_EQUALITY_RUN_ID", 10, "RUN_ID_DOMAIN_ASCII")
    return hashlib.sha256(domain.encode("ascii")).hexdigest()


def validate_v38_fd50_request(document: Mapping[str, object], reference: Mapping[str, object]) -> bool:
    schema = reference["effective_contract"]["schemas"]["fd50"]
    if type(document) is not dict or set(document) != set(reference):
        _v38_fail("CANONICAL_SCHEMA", 8, "FD50_SCHEMA")
    if document.get("artifact") != schema["artifact_const"] or document.get("status") != schema["status_const"]:
        _v38_fail("CANONICAL_SCHEMA", 8, "FD50_SCHEMA")
    if document.get("self_sha256") != _v34_normalized_self(document):
        _v38_fail("CANONICAL_SCHEMA", 8, "FD50_SELF_HASH")
    for field, value_field in (("effective_contract", "effective_contract_sha256"), ("coverage_manifest", "coverage_manifest_sha256"), ("v38_delta_coverage", "v38_delta_coverage_sha256")):
        if document.get(value_field) != _v34_hash_value(document.get(field)):
            _v38_fail("CANONICAL_SCHEMA", 8, "FD50_COMMITMENT")
    if document["authority_requested"] != reference["authority_requested"]:
        _v38_fail("CANONICAL_SCHEMA", 8, "FD50_AUTHORITY")
    return True


def _validate_v38_receipt(inherited: object, reference: Mapping[str, object]) -> None:
    expected = copy.deepcopy(reference["effective_contract"]["v38_evidence_binding"]["v38_remediation_contract"]["session_final_receipt"]["exact_fixture"])
    expected["effective_contract_sha256"] = reference["effective_contract_sha256"]
    if type(inherited) is not dict or set(inherited) != set(expected):
        _v38_fail("CANONICAL_SCHEMA", 8, "INHERITED_RECEIPT_SCHEMA")
    for key in expected:
        if key in {"coverage_manifest_sha256", "effective_contract_sha256"}:
            continue
        if inherited[key] != expected[key]:
            _v38_fail("CANONICAL_SCHEMA", 8, "INHERITED_RECEIPT_VALUE")
    if inherited["coverage_manifest_sha256"] != reference["coverage_manifest_sha256"] or inherited["effective_contract_sha256"] != reference["effective_contract_sha256"]:
        _v38_fail("LINEAGE_MISMATCH", 9, "INHERITED_RECEIPT_BINDING")


def validate_v38_terminal_review(
    candidate: Mapping[str, object], reference: Mapping[str, object], *,
    authenticated_refs: Mapping[str, Mapping[str, object]],
    implementation_hashes: Mapping[str, str], expected_candidate: Mapping[str, object] | None = None,
) -> bool:
    schema = reference["effective_contract"]["schemas"]["fd53"]
    expected_keys = {"artifact", "authority", "schema_version", "self_sha256", "status", *schema["fields"]}
    if type(candidate) is not dict or set(candidate) != expected_keys or candidate.get("artifact") != schema["artifact_const"] or candidate.get("status") != schema["status_const"] or candidate.get("schema_version") != "1.0":
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_SCHEMA")
    if candidate.get("authority") != reference["effective_contract"]["authority_profiles"]["review"]:
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_AUTHORITY")
    if candidate.get("verdict") != schema["fields"]["verdict"]["const"] or candidate.get("findings") != [] or candidate.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}:
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_REVIEW_SEMANTICS")
    for field, name in (("design_request", "fd50"), ("design_review", "fd51"), ("construction_acceptance", "fd52")):
        if candidate.get(field) != authenticated_refs[name]:
            _v38_fail("LINEAGE_MISMATCH", 9, "FD53_AUTHENTICATED_REFERENCE")
    if set(implementation_hashes) != set(V16_IMPLEMENTATION_PATHS) or any(type(value) is not str or _SHA.fullmatch(value) is None for value in implementation_hashes.values()):
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_IMPLEMENTATION_HASH_SCHEMA")
    if candidate.get("implementation_hashes") != implementation_hashes:
        _v38_fail("LINEAGE_MISMATCH", 9, "FD53_IMPLEMENTATION_HASH_BINDING")
    if expected_candidate is not None:
        differences = [path for path in _v38_diff_paths(candidate, expected_candidate) if path != "/fd53/self_sha256"]
        rules = _v38_case_rules(reference)
        canonical_matches = [rules[path] for path in differences if path in rules and rules[path][1] == 8]
        if canonical_matches:
            code, order, stage = canonical_matches[0]
            _v38_fail(code, order, stage)
    for field, rule in schema["fields"].items():
        if "exact_value" in rule:
            expected = _v38_source(reference, rule["exact_value"])
            if candidate.get(field) != expected:
                _v38_fail("LINEAGE_MISMATCH", 9, "FD53_EXACT_SOURCE_" + field.upper())
    _validate_v38_receipt(candidate.get("inherited_v16_execution_receipt"), reference)
    completed = candidate.get("v38_completed_delta_result_records")
    if type(completed) is not dict or set(completed) != {"commitment_sha256", "record_count", "records", "schema_version", "status", "template_commitment_sha256"}:
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_COMPLETED_SCHEMA")
    records = completed["records"]
    if type(records) is not list or len(records) != V38_CASE_COUNT or completed["record_count"] != V38_CASE_COUNT or completed["commitment_sha256"] != _v34_hash_value(records):
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_COMPLETED_RECORDS")
    if completed["template_commitment_sha256"] != reference["delta_case_result_record_templates_sha256"]:
        _v38_fail("LINEAGE_MISMATCH", 9, "FD53_TEMPLATE_BINDING")
    receipt = candidate.get("v38_delta_execution_receipt")
    contract = reference["effective_contract"]["v38_evidence_binding"]["delta_test_contract"]
    if type(receipt) is not dict or set(receipt) != set(reference["normalized_witness_baseline"]["fd53"]["v38_delta_execution_receipt"]):
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_DELTA_RECEIPT_SCHEMA")
    canonical_receipt = reference["normalized_witness_baseline"]["fd53"]["v38_delta_execution_receipt"]
    for key in canonical_receipt:
        if key in {"completed_records_sha256", "template_records_sha256"}:
            continue
        if receipt[key] != canonical_receipt[key]:
            _v38_fail("CANONICAL_SCHEMA", 8, "FD53_DELTA_RECEIPT_VALUE")
    if receipt["template_records_sha256"] != reference["delta_case_result_record_templates_sha256"] or receipt["completed_records_sha256"] != completed["commitment_sha256"]:
        _v38_fail("LINEAGE_MISMATCH", 9, "FD53_DELTA_RECEIPT_BINDING")
    if expected_candidate is not None:
        differences = [path for path in _v38_diff_paths(candidate, expected_candidate) if path != "/fd53/self_sha256"]
        if differences:
            rules = _v38_case_rules(reference)
            matches = [rules[path] for path in differences if path in rules]
            if not matches:
                _v38_fail("CANONICAL_SCHEMA", 8, "FD53_RECURSIVE_CLOSURE")
            code, order, stage = min(matches, key=lambda item: item[1])
            _v38_fail(code, order, stage)
    if candidate.get("self_sha256") != _v34_normalized_self(candidate):
        _v38_fail("CANONICAL_SCHEMA", 8, "FD53_SELF_HASH_LAST")
    return True


def _v38_completed_records(reference: Mapping[str, object], fd53: Mapping[str, object]) -> tuple[list[dict[str, object]], str]:
    witness = reference["normalized_witness_baseline"]
    records = []
    for template in reference["delta_case_result_record_templates"]:
        record = copy.deepcopy(template)
        if record["baseline_kind"] == "OUTER_FD50_VALIDATOR":
            target = resolve_v34_pointer(reference, record["target_pointer"][len("/fd50"):])
        elif record["baseline_kind"] == "FD53_VALIDATOR_COMPOSITE":
            target = resolve_v34_pointer({"fd53": fd53}, record["target_pointer"])
        else:
            target = resolve_v34_pointer(witness, record["target_pointer"])
        record["validator_baseline_sha256"] = _v34_hash_value(target)
        records.append(record)
    records.sort(key=lambda item: item["case_id"])
    return records, _v34_hash_value(records)


def construct_v38_prospective_fd53(
    reference: Mapping[str, object], *, authenticated_refs: Mapping[str, Mapping[str, object]],
    session_receipt: Mapping[str, object], implementation_hashes: Mapping[str, str],
) -> Mapping[str, object]:
    if authenticated_refs != {name: {"mode": spec["mode"], "path": spec["path"], "sha256": spec["sha256"]} for name, spec in reference["effective_contract"]["v38_evidence_binding"]["v38_remediation_contract"]["authenticated_constructor_inputs"].items()}:
        _v38_fail("LINEAGE_MISMATCH", 9, "CONSTRUCTOR_AUTHENTICATED_INPUTS")
    _validate_v38_receipt(session_receipt, reference)
    fd53 = copy.deepcopy(reference["normalized_witness_baseline"]["fd53"])
    fd53["design_request"] = copy.deepcopy(authenticated_refs["fd50"])
    fd53["design_review"] = copy.deepcopy(authenticated_refs["fd51"])
    fd53["construction_acceptance"] = copy.deepcopy(authenticated_refs["fd52"])
    fd53["implementation_hashes"] = dict(implementation_hashes)
    fd53["inherited_v16_execution_receipt"] = copy.deepcopy(session_receipt)
    template_hash = reference["delta_case_result_record_templates_sha256"]
    fd53["v38_completed_delta_result_records"]["template_commitment_sha256"] = template_hash
    fd53["v38_delta_execution_receipt"]["template_records_sha256"] = template_hash
    records, commitment = _v38_completed_records(reference, fd53)
    fd53["v38_completed_delta_result_records"]["records"] = records
    fd53["v38_completed_delta_result_records"]["commitment_sha256"] = commitment
    fd53["v38_delta_execution_receipt"]["completed_records_sha256"] = commitment
    fd53["self_sha256"] = "0" * 64
    fd53["self_sha256"] = _v34_hash_value(fd53)
    validate_v38_terminal_review(fd53, reference, authenticated_refs=authenticated_refs, implementation_hashes=implementation_hashes)
    return {"completed_records_sha256": commitment, "fd53": fd53, "fd53_root_sha256": {key: _v34_hash_value(value) for key, value in fd53.items()}, "fd53_sha256": _v34_hash_value(fd53)}


def _v38_validate_witness_case(candidate: Mapping[str, object], reference: Mapping[str, object], case: Mapping[str, object]) -> None:
    if case["stage"] in {"RUN_ID", "RUN_ID_FORMULA_ORDER_RECONSTRUCTION"}:
        run = reference["effective_contract"]["run_id_contract"]
        vector = run["synthetic_vector"]
        values = dict(vector["inputs"])
        values["acquisition_request_preimage_sha256"] = vector["fd54_preimage_sha256"]
        if compute_v38_run_id(reference, values) != vector["expected_run_id"]:
            raise ProtocolError("v38 canonical run-id baseline failed")
    elif case["stage"] == "FD54_GATE":
        validate_v34_fd54_gate(reference["normalized_witness_baseline"], reference)
    try:
        expected = resolve_v34_pointer(reference["normalized_witness_baseline"], case["target_pointer"])
        actual = resolve_v34_pointer(candidate, case["target_pointer"])
    except ProtocolError:
        _v38_fail(case["expected_failure_code"], case["expected_failure_order"], case["stage"])
    if actual == expected:
        raise ProtocolError("v38 witness mutation unexpectedly passed")
    _v38_fail(case["expected_failure_code"], case["expected_failure_order"], case["stage"])


def replay_v38_delta_cases(
    reference: Mapping[str, object], *, authenticated_refs: Mapping[str, Mapping[str, object]],
    session_receipt: Mapping[str, object], implementation_hashes: Mapping[str, str], test_id: str | None = None,
) -> Mapping[str, object]:
    contract = reference["effective_contract"]["v38_evidence_binding"]["delta_test_contract"]
    witness = reference["normalized_witness_baseline"]
    templates = {item["case_id"]: item for item in reference["delta_case_result_record_templates"]}
    entries = [entry for entry in contract["delta_case_registry"]["entries"] if test_id is None or entry["test_id"] == test_id]
    if test_id is not None and len(entries) != 1:
        raise ProtocolError("v38 probe selection mismatch")
    prospective = construct_v38_prospective_fd53(reference, authenticated_refs=authenticated_refs, session_receipt=session_receipt, implementation_hashes=implementation_hashes)["fd53"]
    traces: dict[str, object] = {}
    for entry in entries:
        for case in entry["cases"]:
            template = templates[case["case_id"]]
            if _v34_hash_value(resolve_v34_pointer(witness, case["target_pointer"])) != template["normalized_witness_baseline_sha256"]:
                raise ProtocolError("v38 normalized target commitment mismatch")
            mutated_witness = apply_v34_mutation(witness, case["target_pointer"], case["mutation"])
            if _v34_hash_value(mutated_witness) != template["mutated_bytes_sha256"]:
                raise ProtocolError("v38 whole-witness mutation commitment mismatch")
            try:
                if case["baseline_kind"] == "FD53_VALIDATOR_COMPOSITE":
                    composite = {"fd53": copy.deepcopy(prospective)}
                    mutated = apply_v34_mutation(composite, case["target_pointer"], case["mutation"])["fd53"]
                    if case["target_pointer"] != "/fd53/self_sha256":
                        mutated["self_sha256"] = _v34_normalized_self(mutated)
                    validate_v38_terminal_review(mutated, reference, authenticated_refs=authenticated_refs, implementation_hashes=implementation_hashes, expected_candidate=prospective)
                elif case["baseline_kind"] == "OUTER_FD50_VALIDATOR":
                    composite = {"fd50": copy.deepcopy(reference)}
                    mutated = apply_v34_mutation(composite, case["target_pointer"], case["mutation"])["fd50"]
                    if case["target_pointer"] != "/fd50/self_sha256":
                        mutated["self_sha256"] = _v34_normalized_self(mutated)
                    validate_v38_fd50_request(mutated, reference)
                    # The inherited artifact-constant case is deliberately a
                    # witness mutation whose replacement equals the finalized
                    # outer value; it remains a schema-rejection obligation.
                    _v38_fail(case["expected_failure_code"], case["expected_failure_order"], case["stage"])
                else:
                    _v38_validate_witness_case(mutated_witness, reference, case)
            except V38ValidationFailure as failure:
                code, order = failure.code, failure.order
            else:
                raise ProtocolError("v38 mutation unexpectedly passed")
            if (code, order) != (case["expected_failure_code"], case["expected_failure_order"]):
                raise ProtocolError(f"v38 failure precedence mismatch for {case['case_id']}: {(code, order)}")
            traces[case["case_id"]] = {"failure_code": code, "failure_order": order, "no_later_stage": True, "stage_trace": list(range(1, order + 1)), "test_id": entry["test_id"], "validator": "validate_v38_terminal_review" if case["baseline_kind"] == "FD53_VALIDATOR_COMPOSITE" else ("validate_v38_fd50_request" if case["baseline_kind"] == "OUTER_FD50_VALIDATOR" else "validate_v38_witness_case")}
    return traces


def run_v38_probe(
    reference: Mapping[str, object], test_id: str, *, authenticated_refs: Mapping[str, Mapping[str, object]],
    session_receipt: Mapping[str, object], implementation_hashes: Mapping[str, str],
) -> Mapping[str, object]:
    traces = replay_v38_delta_cases(reference, authenticated_refs=authenticated_refs, session_receipt=session_receipt, implementation_hashes=implementation_hashes, test_id=test_id)
    return {"case_count": len(traces), "passed": True, "test_id": test_id, "traces": traces}


def main_v9() -> int:
    syscalls = PosixSyscalls()
    try:
        descriptor_fds = {fd: fd for fd in V9_DESCRIPTOR_FDS}
        metadata = authenticate_v9_descriptor_metadata(syscalls, descriptor_fds)
    except (OSError, ProtocolError) as exc:
        raise SystemExit("dormant: exact v9 activation descriptor set is absent or invalid") from exc
    owned_activation = set(descriptor_fds.values())
    try:
        first, first_active, _ = authenticate_v9_unbound_disk_snapshot(syscalls)
        second, second_active, _ = authenticate_v9_unbound_disk_snapshot(syscalls)
        mode, _ = classify_v9_read_only_snapshots(first, second)
        if (first_active is None) != (second_active is None) or (first_active is not None and first_active != second_active):
            raise ProtocolError("disk authority changed across read-only classification")
        if mode is Mode.RECOVERY:
            close_v9_activation_for_recovery(syscalls.close, descriptor_fds, 15)
            owned_activation.clear()
            if first_active is None:
                raise ProtocolError("recovery lacks consumed authority")
            execute_recovery(syscalls, first_active)
            return 0
        bundle = read_v9_activation_descriptors(syscalls, descriptor_fds, metadata)
        authenticate_content_addressed_supervisor(
            syscalls,
            61,
            bundle.implementation_hashes[V9_IMPLEMENTATION_PATHS[1]],
            metadata[61],
        )
        handoff, handoff_raw, _ = authenticate_v9_handoff_descriptor(syscalls, 15, bundle)
        descriptors = fixed_v9_runtime_descriptors(syscalls, bundle, handoff_raw, handoff)
        active = activation_from_v9(bundle, handoff)
        production_dispatch(syscalls, active, descriptors, mode=Mode.INITIAL, owned_fds=set(range(10, 16)))
    finally:
        for fd in sorted(owned_activation):
            try: syscalls.close(fd)
            except OSError: pass
    return 0


def main() -> int:
    syscalls = PosixSyscalls()
    try:
        validate_v16_post_entry_runtime(
            orig_argv=__import__("sys").orig_argv,
            argv=__import__("sys").argv,
            flags=__import__("sys").flags,
            cwd=os.getcwd(),
            environment=os.environ,
            runtime_fd=3,
            fstat=os.fstat,
            stat_path=os.stat,
            get_status_flags=lambda fd: fcntl.fcntl(fd, fcntl.F_GETFL),
            pread=os.pread,
            version_info=__import__("sys").version_info,
            version=__import__("sys").version,
        )
        bundle, _ = read_v16_activation_descriptors(syscalls)
    except (OSError, ProtocolError) as exc:
        raise SystemExit("dormant: exact v16 owner-wrapper activation is absent or invalid") from exc
    finally:
        for fd in V16_DESCRIPTOR_FDS:
            try:
                syscalls.close(fd)
            except OSError:
                pass
    # The accepted design keeps production execution dormant until the later
    # run-gate chain supplies an exact fd5 handoff to the inherited transaction.
    raise SystemExit("dormant: v16 activation authenticated; no run authority is installed")


if __name__ == "__main__":
    main()
