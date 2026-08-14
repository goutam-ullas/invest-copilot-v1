from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import json

import pytest

from app.fund_policy import macro_pit_admission_v1 as core
from scripts import run_macro_pit_admission_v1 as runner


def _row(observation: str, value: str, *, start: str = "2026-07-15", end: str = "9999-12-31") -> dict[str, str]:
    return {"realtime_start": start, "realtime_end": end, "date": observation, "value": value}


def _output(rows: list[dict[str, str]]) -> bytes:
    return json.dumps(
        {
            "count": len(rows), "file_type": "json", "limit": 100000,
            "observations": rows, "offset": 0, "order_by": "observation_date",
            "output_type": 1, "sort_order": "asc", "units": "lin",
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")


def _sidecar(name: str, url: str, body: bytes) -> bytes:
    return json.dumps(
        {
            "logical_payload_name": name,
            "canonical_url": url,
            "retrieved_at": "2026-08-08T00:00:00+00:00",
            "response_metadata": {
                "status_code": 200,
                "headers": {"content-encoding": "identity"},
                "content_sha256": core.sha256_bytes(body),
            },
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")


def _synthetic_plan() -> tuple[core.LineagePlan, dict[str, bytes]]:
    bindings: list[core.PayloadBinding] = []
    files: dict[str, bytes] = {}
    for series, metadata in core.SOURCE_CONTRACT.items():
        metadata_body = json.dumps({"seriess": [{"id": series, **metadata}]}, sort_keys=True, separators=(",", ":")).encode("ascii")
        output_body = _output([_row("2026-07-30", "2.5")])
        for pass_number in (1, 2):
            for class_id, suffix, body, url in (
                (
                    "metadata", "series", metadata_body,
                    f"https://api.stlouisfed.org/fred/series?series_id={series}&file_type=json&"
                    "realtime_start=1776-07-04&realtime_end=2026-08-08",
                ),
                (
                    "output_type_1",
                    "output-1",
                    output_body,
                    "https://api.stlouisfed.org/fred/series/observations?"
                    f"series_id={series}&observation_start=1776-07-04&units=lin&sort_order=asc&"
                    "observation_end=2026-08-08&output_type=1&realtime_start=1776-07-04&"
                    "realtime_end=2026-08-08&limit=100000&offset=0&file_type=json",
                ),
            ):
                name = f"synthetic.pass-{pass_number}.{series}.{suffix}.json"
                sidecar_name = name + ".metadata.json"
                sidecar = _sidecar(name, url, body)
                files[name] = body
                files[sidecar_name] = sidecar
                bindings.append(
                    core.PayloadBinding(
                        series, pass_number, class_id, name, core.sha256_bytes(body),
                        len(body), sidecar_name, core.sha256_bytes(sidecar),
                    )
                )
    return core.synthetic_lineage_plan(bindings), files


def _month_sequence() -> list[date]:
    result = []
    year, month = 2025, 6
    for _ in range(14):
        result.append(date(year, month, 1))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return result


def _admitted_observations() -> dict[str, tuple[core.RawObservation, ...]]:
    open_end = date.max
    start = date(2026, 7, 15)
    monthly = tuple(
        core.RawObservation(start, open_end, month, str(100 + index))
        for index, month in enumerate(_month_sequence())
    )
    return {
        "BAMLH0A0HYM2": (core.RawObservation(date(2026, 7, 29), open_end, date(2026, 7, 30), "4.25"),),
        "CPIAUCSL": monthly,
        "DGS10": (core.RawObservation(date(2026, 7, 29), open_end, date(2026, 7, 30), "4.1"),),
        "INDPRO": monthly,
        "T10YIE": (core.RawObservation(date(2026, 7, 29), open_end, date(2026, 7, 30), "2.3"),),
    }


def test_contract_bindings_and_authority_are_closed() -> None:
    assert core.CONTRACT_CHAIN[-1][1] == "8c604ee8b42eecad0cf270c170483fc7bca0a7bf99a6fe65a5c0552d0a8f904e"
    assert core.CONTRACT_REVIEW[1] == "f640ff2fb57f97081eb2d40ccce90e12ac755458a47293f97a8b47953261500f"
    assert len(core.forecast_origins()) == 227
    assert all(value is False for value in core.AUTHORITY_CLOSURE.values())


def test_decimal_grammar_rounding_and_bounds() -> None:
    assert core.parse_decimal("-0.000000000000") == 0
    assert core.canonical_decimal(Decimal("1.2345678901225")) == "1.234567890122"
    assert core.canonical_decimal(Decimal("1.2345678901235")) == "1.234567890124"
    for value in (" 1", "1 ", "+1", "01", "1e2", "1000001", ".1"):
        with pytest.raises(core.FeatureEvaluationError):
            core.parse_decimal(value)


def test_output_type_1_parser_enforces_exact_schema_dates_and_intervals() -> None:
    parsed = core.parse_output_type_1(_output([_row("2026-07-30", ".")]))
    assert parsed[0].raw_value == "." and parsed[0].realtime_end == date.max
    bad = json.loads(_output([_row("2026-07-30", "1")]))
    bad["count"] = 2
    with pytest.raises(core.SourceAdmissionError, match="metadata"):
        core.parse_output_type_1(json.dumps(bad).encode())
    with pytest.raises(core.SourceAdmissionError, match="inverted"):
        core.parse_output_type_1(_output([_row("2026-07-30", "1", start="2026-08-01", end="2026-07-31")]))
    with pytest.raises(core.SourceAdmissionError, match="only for realtime_end"):
        core.parse_output_type_1(_output([_row("9999-12-31", "1")]))
    with pytest.raises(core.SourceAdmissionError, match="only for realtime_end"):
        core.parse_output_type_1(_output([_row("2026-07-30", "1", start="9999-12-31")]))


def test_synthetic_lineage_validates_hashes_sidecars_metadata_and_pass_equality() -> None:
    plan, files = _synthetic_plan()
    states, observations = core.consume_lineage(plan, files.__getitem__)
    assert set(states.values()) == {"ADMITTED_PIT_SOURCE"}
    assert all(len(rows) == 1 for rows in observations.values())
    corrupted = dict(files)
    first = plan.bindings[0].logical_name
    corrupted[first] += b" "
    with pytest.raises(core.LineageValidationError, match="hash"):
        core.consume_lineage(plan, corrupted.__getitem__)


def test_pass_sidecars_may_differ_while_each_remains_hash_bound() -> None:
    plan, files = _synthetic_plan()
    pass_one = next(item for item in plan.bindings if item.pass_number == 1)
    pass_two = next(
        item for item in plan.bindings
        if item.pass_number == 2 and item.class_id == pass_one.class_id and item.series_id == pass_one.series_id
    )
    assert pass_one.body_sha256 == pass_two.body_sha256
    assert pass_one.sidecar_sha256 != pass_two.sidecar_sha256
    states, _ = core.consume_lineage(plan, files.__getitem__)
    assert states[pass_one.series_id] == "ADMITTED_PIT_SOURCE"


def test_metadata_mismatch_rejects_only_dependent_source_without_values() -> None:
    plan, files = _synthetic_plan()
    target = next(item for item in plan.bindings if item.series_id == "INDPRO" and item.pass_number == 1 and item.class_id == "metadata")
    body = json.dumps({"seriess": [{"id": "INDPRO", "frequency": "Quarterly", "units": "Index 2017=100", "seasonal_adjustment": "Seasonally Adjusted"}]}, sort_keys=True, separators=(",", ":")).encode()
    files[target.logical_name] = body
    # Rebind this explicitly synthetic plan so the test reaches metadata admission.
    replacement = []
    for item in plan.bindings:
        if item.series_id == "INDPRO" and item.class_id == "metadata":
            pass_body = body
            sidecar = _sidecar(
                item.logical_name,
                "https://api.stlouisfed.org/fred/series?series_id=INDPRO&file_type=json&"
                "realtime_start=1776-07-04&realtime_end=2026-08-08",
                pass_body,
            )
            files[item.logical_name] = pass_body
            files[item.sidecar_name] = sidecar
            replacement.append(core.PayloadBinding(item.series_id, item.pass_number, item.class_id, item.logical_name, core.sha256_bytes(pass_body), len(pass_body), item.sidecar_name, core.sha256_bytes(sidecar)))
        else:
            replacement.append(item)
    states, _rows = core.consume_lineage(core.synthetic_lineage_plan(replacement), files.__getitem__)
    assert states["INDPRO"] == "REJECTED_SOURCE"


def test_four_feature_formulas_and_value_blind_public_summary() -> None:
    states = {series: "ADMITTED_PIT_SOURCE" for series in core.SOURCE_CONTRACT}
    panel = core.evaluate_panel(states, _admitted_observations())
    final = {row["feature_id"]: row for row in panel if row["origin"] == "2026-07-31"}
    assert set(row["status"] for row in final.values()) == {"AVAILABLE"}
    assert final["credit_spreads"]["value_or_null"] == "4.25"
    assert final["real_yield"]["value_or_null"] == "1.8"
    expected = Decimal(100) * ((Decimal(113) / Decimal(101) - 1) - (Decimal(112) / Decimal(100) - 1))
    assert final["growth"]["value_or_null"] == core.canonical_decimal(expected)
    summary = core.public_ledger_summary(panel, states)
    assert summary["all_four_available_origin_count"] == 1
    assert summary["panel_eligibility"] is False
    assert "value_or_null" not in json.dumps(summary)


def test_source_rejection_closes_every_dependent_origin_and_panel() -> None:
    states = {series: "ADMITTED_PIT_SOURCE" for series in core.SOURCE_CONTRACT}
    states["T10YIE"] = "REJECTED_SOURCE"
    panel = core.evaluate_panel(states, _admitted_observations())
    real = [row for row in panel if row["feature_id"] == "real_yield"]
    assert len(real) == 227 and {row["abstain_reason_or_null"] for row in real} == {"source_rejected"}
    assert core.public_ledger_summary(panel, states)["panel_eligibility"] is False


def test_future_malformed_value_is_filtered_before_parsing_but_cutoff_crossing_fails() -> None:
    states = {series: "ADMITTED_PIT_SOURCE" for series in core.SOURCE_CONTRACT}
    observations = _admitted_observations()
    observations["BAMLH0A0HYM2"] += (
        core.RawObservation(date(2099, 1, 1), date.max, date(2099, 1, 1), "malformed"),
    )
    core.evaluate_panel(states, observations)
    observations["BAMLH0A0HYM2"] += (
        core.RawObservation(date(2026, 7, 29), date.max, date(2026, 7, 29), "malformed"),
    )
    with pytest.raises(core.FeatureEvaluationError, match="grammar"):
        core.evaluate_panel(states, observations)


def test_realtime_end_crossing_changes_availability() -> None:
    states = {series: "ADMITTED_PIT_SOURCE" for series in core.SOURCE_CONTRACT}
    observations = _admitted_observations()
    observations["BAMLH0A0HYM2"] = (
        core.RawObservation(date(2026, 7, 29), date(2026, 7, 30), date(2026, 7, 30), "4.25"),
    )
    panel = core.evaluate_panel(states, observations)
    final = next(row for row in panel if row["origin"] == "2026-07-31" and row["feature_id"] == "credit_spreads")
    assert final["status"] == "ABSTAIN"
    observations["BAMLH0A0HYM2"] = (
        core.RawObservation(date(2026, 7, 29), date(2026, 7, 31), date(2026, 7, 30), "4.25"),
    )
    panel = core.evaluate_panel(states, observations)
    final = next(row for row in panel if row["origin"] == "2026-07-31" and row["feature_id"] == "credit_spreads")
    assert final["status"] == "AVAILABLE"


def test_coverage_gates_are_conjunctive() -> None:
    panel = []
    for origin in core.forecast_origins():
        for feature in core.FEATURE_SOURCES:
            panel.append({"origin": origin.isoformat(), "feature_id": feature, "status": "AVAILABLE"})
    states = {series: "ADMITTED_PIT_SOURCE" for series in core.SOURCE_CONTRACT}
    summary = core.public_ledger_summary(panel, states)
    assert summary["all_four_available_origin_count"] == 227
    assert summary["maximum_consecutive_incomplete_origins"] == 0
    assert summary["panel_eligibility"] is True
    states["CPIAUCSL"] = "REJECTED_SOURCE"
    assert core.public_ledger_summary(panel, states)["panel_eligibility"] is False


def test_canonical_run_identity_binds_full_ordered_chain_and_inputs() -> None:
    inputs = (("a", "1" * 64), ("b", "2" * 64))
    first = core.canonical_run_identity(implementation_sha256="3" * 64, tests_sha256="4" * 64, inputs=inputs)
    assert first == core.canonical_run_identity(implementation_sha256="3" * 64, tests_sha256="4" * 64, inputs=inputs)
    with pytest.raises(core.MacroPITAdmissionError, match="order"):
        core.canonical_run_identity(implementation_sha256="3" * 64, tests_sha256="4" * 64, inputs=tuple(reversed(inputs)))


def test_fresh_runner_stops_at_review_gate_before_private_bundle_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_verify_governance", lambda: None)
    monkeypatch.setattr(runner, "implementation_binding", lambda: ("1" * 64, "2" * 64, {}))
    monkeypatch.setattr(runner, "_require_implementation_review", lambda _files: (_ for _ in ()).throw(runner.MacroPITRunnerError("review blocked")))

    class NeverRead:
        def read_bytes(self) -> bytes:
            raise AssertionError("private bundle was read")

    monkeypatch.setattr(runner, "PRIVATE_BUNDLE", NeverRead())
    with pytest.raises(runner.MacroPITRunnerError, match="review blocked"):
        runner.fresh_run()


def test_run_state_compare_and_swap_is_forward_only(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    lock = tmp_path / "state.json"
    monkeypatch.setattr(runner, "LOCK_PATH", lock)
    prior = core.canonical_bytes({"state": "started"})
    runner._write_exclusive(lock, prior)
    replacement = {"state": "private_complete"}
    updated = runner._cas_state(prior, replacement)
    assert updated == core.canonical_bytes(replacement)
    with pytest.raises(runner.MacroPITRunnerError, match="predecessor"):
        runner._cas_state(prior, {"state": "failed"})


def test_receipt_is_removed_when_terminal_state_transition_fails(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    receipt = tmp_path / "receipt.json"
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", receipt)
    monkeypatch.setattr(runner, "_fsync_directory", lambda _path: None)
    monkeypatch.setattr(
        runner,
        "_cas_state",
        lambda _prior, _completed: (_ for _ in ()).throw(runner.MacroPITRunnerError("transition failed")),
    )
    with pytest.raises(runner.MacroPITRunnerError, match="transition failed"):
        runner._publish_receipt_and_complete(b"{}\n", b"prior", {"state": "public_complete"})
    assert not receipt.exists()


def test_materialized_tree_preflight_binds_manifest_receipt_review_and_modes(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    plan, files = _synthetic_plan()
    source = tmp_path / "source"
    source.mkdir(mode=0o700)
    manifest_files = []
    for binding in plan.bindings:
        for name, digest, kind in (
            (binding.logical_name, binding.body_sha256, "payload"),
            (binding.sidecar_name, binding.sidecar_sha256, "sidecar"),
        ):
            path = source / name
            path.write_bytes(files[name])
            path.chmod(0o600)
            manifest_files.append({"kind": kind, "logical_name": name, "sha256": digest, "bytes": len(files[name])})
    manifest = {
        "artifact": "macro_pit_archive_materialization_private_manifest",
        "schema_version": "1.0",
        "package_sha256": runner.V3_PACKAGE_SHA256,
        "package_manifest_sha256": runner.V3_MANIFEST_SHA256,
        "files": sorted(manifest_files, key=lambda item: item["logical_name"]),
        "authority": {},
    }
    manifest_raw = core.canonical_bytes(manifest)
    (source / "materialization-manifest.json").write_bytes(manifest_raw)
    (source / "materialization-manifest.json").chmod(0o600)
    receipt_path, review_path = tmp_path / "receipt.json", tmp_path / "review.json"
    receipt = {
        "artifact": "macro_pit_archive_materialization_public_receipt",
        "status": "COMPLETED",
        "package_sha256": runner.V3_PACKAGE_SHA256,
        "package_manifest_sha256": runner.V3_MANIFEST_SHA256,
        "private_manifest_sha256": core.sha256_bytes(manifest_raw),
    }
    reviewed = {
        "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py": runner._hash_file(runner.ROOT / "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py"),
        "services/api/scripts/materialize_macro_pit_archive_v1.py": runner._hash_file(runner.ROOT / "services/api/scripts/materialize_macro_pit_archive_v1.py"),
        "services/api/tests/test_macro_pit_archive_materializer_v1.py": runner._hash_file(runner.ROOT / "services/api/tests/test_macro_pit_archive_materializer_v1.py"),
    }
    helpers = {
        "services/api/app/fund_policy/alfred_v4_failure_diagnostic.py": runner._hash_file(runner.ROOT / "services/api/app/fund_policy/alfred_v4_failure_diagnostic.py"),
        "services/api/app/fund_policy/macro_pit_admission_v1.py": runner._hash_file(runner.ROOT / "services/api/app/fund_policy/macro_pit_admission_v1.py"),
        "services/api/app/fund_policy/raw_source_archive.py": runner._hash_file(runner.ROOT / "services/api/app/fund_policy/raw_source_archive.py"),
    }
    review = {
        "artifact": "macro_pit_archive_materializer_v1_implementation_independent_review",
        "schema_version": "1.0",
        "reviewed_files": reviewed,
        "imported_helpers": helpers,
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "findings": [],
        "verdict": "pass",
    }
    receipt_path.write_bytes(core.canonical_bytes(receipt))
    review_path.write_bytes(core.canonical_bytes(review))
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    all_hashes = {**reviewed, **helpers}
    monkeypatch.setattr(
        runner,
        "_hash_file",
        lambda path: next(digest for name, digest in all_hashes.items() if str(path).endswith(name)),
    )
    monkeypatch.setattr(runner, "SOURCE_ROOT", source)
    monkeypatch.setattr(runner, "MATERIALIZATION_MANIFEST", source / "materialization-manifest.json")
    monkeypatch.setattr(runner, "MATERIALIZATION_RECEIPT", receipt_path)
    monkeypatch.setattr(runner, "MATERIALIZATION_REVIEW", review_path)
    bound = runner._preflight_materialized_tree(plan)
    assert len(bound.input_hashes) == len(plan.input_hashes) + 3
    (source / plan.bindings[0].logical_name).chmod(0o644)
    with pytest.raises(runner.MacroPITRunnerError, match="metadata differs"):
        runner._preflight_materialized_tree(plan)


def test_existing_exact_receipt_completes_state_without_rewrite(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    receipt = tmp_path / "receipt.json"
    receipt.write_bytes(b"exact\n")
    observed = []
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", receipt)
    monkeypatch.setattr(runner, "_cas_state", lambda prior, state: observed.append((prior, state)))
    runner._complete_existing_receipt(b"exact\n", b"private", {"state": "public_complete"})
    assert observed == [(b"private", {"state": "public_complete"})]
    receipt.write_bytes(b"different\n")
    with pytest.raises(runner.MacroPITRunnerError, match="differs"):
        runner._complete_existing_receipt(b"exact\n", b"private", {"state": "public_complete"})
