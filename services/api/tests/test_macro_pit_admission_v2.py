from __future__ import annotations

import json

import pytest

from app.fund_policy import macro_pit_admission_v2 as core
from scripts import run_macro_pit_admission_v2 as runner


def _metadata(rows: list[dict[str, str]]) -> bytes:
    complete = []
    for row in rows:
        complete.append({
            "frequency_short": "M", "last_updated": "2026-08-08 00:00:00-05",
            "observation_end": "2026-08-08", "observation_start": "1947-01-01",
            "popularity": 90, "seasonal_adjustment_short": "SA", "title": "Synthetic metadata",
            "units_short": "Index", **row,
        })
    payload = {"realtime_start": "1972-07-21", "realtime_end": "2026-08-08", "seriess": complete}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")


def _output(*, extra: dict[str, object] | None = None) -> bytes:
    payload: dict[str, object] = {
        "count": 1,
        "file_type": "json",
        "limit": 100000,
        "observation_end": "2020-01-01",
        "observation_start": "2020-01-01",
        "observations": [{
            "date": "2020-01-01", "realtime_end": "9999-12-31",
            "realtime_start": "2020-02-01", "value": "100",
        }],
        "offset": 0,
        "order_by": "observation_date",
        "output_type": 1,
        "realtime_end": "2026-08-08",
        "realtime_start": "1972-07-21",
        "sort_order": "asc",
        "units": "lin",
    }
    if extra:
        payload.update(extra)
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")


def test_historical_metadata_definition_chain_is_admitted() -> None:
    rows = [
        {
            "id": "CPIAUCSL", "frequency": "Monthly", "units": "Index 1967=100",
            "seasonal_adjustment": "Seasonally Adjusted",
            "realtime_start": "1972-07-21", "realtime_end": "1988-02-25",
        },
        {
            "id": "CPIAUCSL", "frequency": "Monthly", "units": "Index 1982-1984=100",
            "seasonal_adjustment": "Seasonally Adjusted",
            "realtime_start": "1988-02-26", "realtime_end": "2026-08-08",
        },
    ]
    core.parse_metadata_payload(_metadata(rows), "CPIAUCSL")


def test_metadata_rejects_unapproved_definition_and_overlapping_intervals() -> None:
    base = {
        "id": "CPIAUCSL", "frequency": "Monthly", "units": "Index 1967=100",
        "seasonal_adjustment": "Seasonally Adjusted",
        "realtime_start": "1972-07-21", "realtime_end": "1988-02-25",
    }
    with pytest.raises(core.SourceAdmissionError, match="contract"):
        core.parse_metadata_payload(_metadata([{**base, "units": "Dollars"}]), "CPIAUCSL")
    with pytest.raises(core.SourceAdmissionError, match="overlap"):
        core.parse_metadata_payload(_metadata([base, {**base, "realtime_start": "1988-02-25"}]), "CPIAUCSL")


def test_output_parser_accepts_historical_envelope_and_checks_bounds() -> None:
    parsed = core.parse_output_type_1(_output())
    assert len(parsed) == 1 and parsed[0].raw_value == "100"
    with pytest.raises(core.SourceAdmissionError, match="outside"):
        core.parse_output_type_1(_output(extra={"observation_start": "2019-01-01", "observation_end": "2019-12-31"}))
    with pytest.raises(core.SourceAdmissionError, match="interval"):
        core.parse_output_type_1(_output(extra={"realtime_start": "2026-08-09"}))


def test_contract_remains_research_only() -> None:
    assert core.CONTRACT_CHAIN[-1][1] == "d8c5e929e050c1937d54385c54ea39fbd14dd347559a07c035958165a5ccadf7"
    assert all(value is False for value in core.AUTHORITY_CLOSURE.values())
    inputs = (("bound-input", "a" * 64),)
    successor = core.canonical_run_identity(implementation_sha256="b" * 64, tests_sha256="c" * 64, inputs=inputs)
    predecessor = __import__(
        "app.fund_policy.macro_pit_admission_v1", fromlist=["canonical_run_identity"]
    ).canonical_run_identity(implementation_sha256="b" * 64, tests_sha256="c" * 64, inputs=inputs)
    assert successor != predecessor


def test_pass_neutralization_matches_only_the_bound_pass_component() -> None:
    assert core._pass_neutral_name("synthetic.pass-1.DGS10.output.json") == "synthetic.pass-N.DGS10.output.json"
    assert core._pass_neutral_name("synthetic.pass-2.DGS10.output.json") == "synthetic.pass-N.DGS10.output.json"
    assert core._pass_neutral_name("synthetic.pass-1x.DGS10.output.json") == "synthetic.pass-1x.DGS10.output.json"


def test_runner_binds_inherited_behavior_and_configures_successor_namespace(monkeypatch: pytest.MonkeyPatch) -> None:
    implementation, tests_sha, files = runner.implementation_binding()
    assert len(implementation) == 64 and len(tests_sha) == 64
    assert {
        "services/api/app/fund_policy/macro_pit_admission_v1.py",
        "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py",
        "services/api/scripts/run_macro_pit_admission_v1.py",
    }.issubset(files)
    governed = (
        "core", "LOCK_PATH", "TEMP_DIRECTORY", "FINAL_DIRECTORY", "PUBLIC_RECEIPT",
        "implementation_binding", "_require_implementation_review", "_state", "_receipt",
    )
    originals = {name: getattr(runner.base, name) for name in governed}
    try:
        runner.configure_successor()
        assert runner.base.core is core
        assert runner.base.LOCK_PATH.name == "macro-pit-admission-v2.run-state.json"
        assert runner.base.TEMP_DIRECTORY.name == ".macro-pit-admission-v2.tmp"
        assert runner.base.FINAL_DIRECTORY.name == "macro-pit-admission-v2"
        assert runner.base.PUBLIC_RECEIPT.name == "macro-pit-feature-admission-v2-public-terminal-receipt-2026-08-11.json"
    finally:
        for name, value in originals.items():
            monkeypatch.setattr(runner.base, name, value)


def test_exact_review_activation_and_successor_receipt(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    _implementation, _tests_sha, files = runner.implementation_binding()
    review = {
        "artifact": "macro_pit_feature_admission_v2_implementation_independent_review",
        "schema_version": "2.0",
        "terminal_contract_sha256": core.CONTRACT_CHAIN[-1][1],
        "contract_review_sha256": core.CONTRACT_REVIEW[1],
        "reviewed_files": {path: files[path] for path in sorted(files)},
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "findings": [],
        "verdict": "pass",
    }
    review_path = tmp_path / "review.json"
    review_path.write_bytes(core.canonical_bytes(review))
    monkeypatch.setattr(runner, "IMPLEMENTATION_REVIEW_PATH", review_path)
    assert runner.require_implementation_review(files) == core.sha256_bytes(review_path.read_bytes())
    review["verdict"] = "fail"
    review_path.write_bytes(core.canonical_bytes(review))
    with pytest.raises(runner.base.MacroPITRunnerError, match="activation"):
        runner.require_implementation_review(files)

    receipt = runner._receipt(
        status="failed", run_identity="run", implementation_sha256="a" * 64,
        tests_sha256="b" * 64, implementation_review_sha256="c" * 64,
    )
    assert receipt["artifact"] == "macro_pit_feature_admission_v2_public_terminal_receipt"
    assert receipt["predecessor_public_receipt_sha256"] == "65f8dbd3dd73be74ebaffc79f33b7d1eed011fee5b747b0f958a2cc272e99278"
