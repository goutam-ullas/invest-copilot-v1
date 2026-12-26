#!/usr/bin/env python3
"""Dormant exact-path consumer for the authenticated PMO1 Phase B runner."""

import sys
from dataclasses import asdict, dataclass
from typing import Mapping

sys.path.insert(0, "${PROJECT_ROOT}/services/api")

from app.fund_policy import pmo1_phase_b_runner_v1 as runner


@dataclass(frozen=True)
class ReviewedExecutionBindings:
    execution_authorization_sha256: str
    prefix_panel_sha256: str
    prefix_manifest_sha256: str
    implementation_hashes: Mapping[str, str]
    created_at_utc: str


# A later exact-hash execution review must replace all three values together.
EXECUTION_AUTHORIZATION_SHA256: str | None = None
REVIEWED_BINDINGS_SHA256: str | None = None
REVIEWED_EXECUTION_BINDINGS: ReviewedExecutionBindings | None = None


def bindings_sha256(bindings: ReviewedExecutionBindings) -> str:
    return runner.sha256(runner.canonical_bytes(asdict(bindings)))


def execute_reviewed(bindings: ReviewedExecutionBindings) -> bytes:
    if (EXECUTION_AUTHORIZATION_SHA256 is None or REVIEWED_BINDINGS_SHA256 is None
            or REVIEWED_EXECUTION_BINDINGS is None):
        raise runner.PMO1PhaseBRunnerError("PMO1 Phase B historical execution is not authorized")
    if bindings != REVIEWED_EXECUTION_BINDINGS or bindings.execution_authorization_sha256 != EXECUTION_AUTHORIZATION_SHA256:
        raise runner.PMO1PhaseBRunnerError("reviewed execution bindings differ")
    if bindings_sha256(bindings) != REVIEWED_BINDINGS_SHA256:
        raise runner.PMO1PhaseBRunnerError("reviewed execution binding hash differs")
    layout = runner.RunnerLayout(runner.RUNNER_PRIVATE_ROOT, runner.RUNNER_STATE_ROOT, runner.RUNNER_PUBLIC_ROOT)
    consumer = runner.AuthenticatedRunner(
        layout,
        required_authorization_sha256=EXECUTION_AUTHORIZATION_SHA256,
        prefix_panel_sha256=bindings.prefix_panel_sha256,
        prefix_manifest_sha256=bindings.prefix_manifest_sha256,
        implementation_hashes=bindings.implementation_hashes,
        runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc=bindings.created_at_utc,
    )
    return consumer.launch(
        EXECUTION_AUTHORIZATION_SHA256,
        prefix_panel_factory=lambda: runner.read_bound_production_input(
            runner.PREFIX_PANEL_PATH, expected_path=runner.PREFIX_PANEL_PATH,
            expected_sha256=bindings.prefix_panel_sha256),
        prefix_manifest_factory=lambda: runner.read_bound_production_input(
            runner.PREFIX_MANIFEST_PATH, expected_path=runner.PREFIX_MANIFEST_PATH,
            expected_sha256=bindings.prefix_manifest_sha256),
        forecast_factory=lambda: runner.read_bound_production_input(
            runner.FORECAST_PANEL_PATH, expected_path=runner.FORECAST_PANEL_PATH,
            expected_sha256=runner.FORECAST_SHA256),
        lineage_factory=lambda: runner.read_bound_production_input(
            runner.LINEAGE_DOCUMENT_PATH, expected_path=runner.LINEAGE_DOCUMENT_PATH,
            expected_sha256=runner.LINEAGE_SHA256),
    )


def main() -> int:
    if (EXECUTION_AUTHORIZATION_SHA256 is None or REVIEWED_BINDINGS_SHA256 is None
            or REVIEWED_EXECUTION_BINDINGS is None):
        print("PMO1 Phase B historical execution is not authorized", file=sys.stderr)
        return 77
    execute_reviewed(REVIEWED_EXECUTION_BINDINGS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
