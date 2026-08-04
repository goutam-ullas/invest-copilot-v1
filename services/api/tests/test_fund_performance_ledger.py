from __future__ import annotations

import csv
import hashlib
import json
from datetime import date

import pytest

from app.fund_policy.performance_ledger import build_performance_ledgers, xirr


def _write_csv(path, fieldnames, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def test_xirr_solves_dated_cash_flows():
    result = xirr([(date(2025, 1, 1), -100), (date(2026, 1, 1), 110)])
    assert result == pytest.approx(0.10, abs=1e-10)


def test_private_ledger_reconciles_nav_flows_and_daily_twr(tmp_path):
    normalized = tmp_path / "normalized"
    normalized.mkdir()
    nav_rows = [
        {"reportdate": (date(2025, 1, 1).toordinal() + day), "total": 100 + day}
        for day in range(367)
    ]
    for row in nav_rows:
        row["reportdate"] = date.fromordinal(row["reportdate"]).strftime("%Y%m%d")
    _write_csv(normalized / "nav.csv", ["reportdate", "total"], nav_rows)
    _write_csv(normalized / "fx.csv", ["datetime", "fromcurrency", "tocurrency", "rate"], [])
    compounded = 1.0
    for day in range(1, 367):
        prior, current = 100 + day - 1, 100 + day
        flow = 10 if day == 1 else 0
        compounded *= current / (prior + flow)
    raw_root = tmp_path / "ibkr-flex"
    raw_root.mkdir()
    raw_path = raw_root / "source.xml"
    raw_path.write_text(
        f'<FlexQueryResponse><ChangeInNAV currency="EUR" fromDate="20250102" '
        f'toDate="20260102" twr="{(compounded - 1) * 100}" /></FlexQueryResponse>'
    )
    normalized_lineage = {
        "owner_profile_id": "owner", "normalization_complete": True,
        "stage1_acceptance_complete": True,
        "sources": [{"sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest()}],
        "source_manifest_sha256": "f" * 64,
        "files": [
            {"section": "nav_summary", "path": "nav.csv", "sha256": hashlib.sha256((normalized / "nav.csv").read_bytes()).hexdigest()},
            {"section": "fx_rates", "path": "fx.csv", "sha256": hashlib.sha256((normalized / "fx.csv").read_bytes()).hexdigest()},
        ],
    }
    (normalized / "lineage.json").write_text(json.dumps(normalized_lineage))
    activity = tmp_path / "activity.csv"
    _write_csv(activity, ["event_date", "event_category", "currency", "cash_amount", "commission"], [
        {"event_date": "20250102", "event_category": "capital_flow", "currency": "EUR", "cash_amount": "10", "commission": ""},
    ])
    activity_lineage = tmp_path / "activity-lineage.json"
    activity_lineage.write_text(json.dumps({
        "owner_profile_id": "owner", "ledger_sha256": hashlib.sha256(activity.read_bytes()).hexdigest()
    }))
    benchmark = tmp_path / "benchmark.csv"
    _write_csv(benchmark, ["date", "value"], [
        {"date": date.fromordinal(date(2025, 1, 1).toordinal() + day).isoformat(), "value": 100 + day}
        for day in range(367)
    ])
    benchmark_lineage = tmp_path / "benchmark-lineage.json"
    benchmark_lineage.write_text(json.dumps({
        "instrument_id": "global-equity-spdr-acwi-imi-acc",
        "normalized_sha256": hashlib.sha256(benchmark.read_bytes()).hexdigest(),
        "controls": {"candidate_admitted": False},
    }))
    signed = tmp_path / "signed.json"
    signed.write_text(json.dumps({
        "artifact": {"owner_profile_id": "owner"},
        "stage_assessment": {"complete": True, "signed_reconciliation": True},
        "broker_evidence": {"summary": {"sections": {"nav_summary": {
            "sha256": hashlib.sha256((normalized / "nav.csv").read_bytes()).hexdigest()
        }, "fx_rates": {
            "sha256": hashlib.sha256((normalized / "fx.csv").read_bytes()).hexdigest()
        }}}},
        "activity_position_roll": {"dependencies": {
            "canonical_ledger_sha256": hashlib.sha256(activity.read_bytes()).hexdigest()
        }},
    }))
    completion = tmp_path / "completion.json"
    completion.write_text(json.dumps({
        "owner_profile_id": "owner", "status": "passed_owner_signed",
        "bound_artifacts": {"signed_account_truth": {
            "sha256": hashlib.sha256(signed.read_bytes()).hexdigest()
        }},
    }))
    source_binding = tmp_path / "source-binding.json"
    source_binding.write_text(json.dumps({
        "owner_profile_id": "owner",
        "status": "bound_to_owner_signed_stage1_completion",
        "normalization_lineage_sha256": hashlib.sha256(
            (normalized / "lineage.json").read_bytes()
        ).hexdigest(),
        "source_manifest_sha256": "f" * 64,
        "raw_sources": [{
            "requested_start": "None", "requested_end": "None",
            "sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
        }],
        "stage1_signed_completion_sha256": hashlib.sha256(completion.read_bytes()).hexdigest(),
        "signed_account_truth_sha256": hashlib.sha256(signed.read_bytes()).hexdigest(),
    }))
    source_binding_acceptance = tmp_path / "source-binding-acceptance.json"
    source_binding_acceptance.write_text(json.dumps({
        "artifact": "stage2_performance_source_binding_owner_acceptance",
        "owner_profile_id": "owner",
        "decision": "accepted_for_stage2_research_measurement",
        "accepted_source_binding": {
            "reference": "source-binding.json",
            "sha256": hashlib.sha256(source_binding.read_bytes()).hexdigest(),
        },
        "controls": {
            "research_measurement_authorized": True,
            "canonical_database_publication_authorized": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }))

    result = build_performance_ledgers(
        normalized_root=normalized, normalized_lineage_path=normalized / "lineage.json",
        activity_ledger_path=activity, activity_lineage_path=activity_lineage,
        benchmark_path=benchmark, benchmark_lineage_path=benchmark_lineage,
        signed_account_truth_path=signed,
        signed_stage1_completion_path=completion,
        source_binding_path=source_binding,
        source_binding_acceptance_path=source_binding_acceptance,
        owner_profile_id="owner",
    )

    assert result["flow_rows"][1]["amount"] == 10.0
    assert result["performance_rows"][1]["twr"] == pytest.approx(101 / 110 - 1)
    assert result["flow_rows"][0]["mwr_investor_cash_flow"] == -100
    assert result["flow_rows"][1]["mwr_investor_cash_flow"] == -10
    assert result["measurement_scope"]["since_inception_complete"] is False
    assert result["performance_rows"][-1]["mwr"] > 0
    assert result["source_lineage"]["source_binding_owner_acceptance_sha256"] == hashlib.sha256(
        source_binding_acceptance.read_bytes()
    ).hexdigest()

    valid_acceptance = json.loads(source_binding_acceptance.read_text())
    invalid_acceptance = json.loads(json.dumps(valid_acceptance))
    invalid_acceptance["accepted_source_binding"]["sha256"] = "0" * 64
    source_binding_acceptance.write_text(json.dumps(invalid_acceptance))
    with pytest.raises(ValueError, match="source lineage is invalid or unbound"):
        build_performance_ledgers(
            normalized_root=normalized,
            normalized_lineage_path=normalized / "lineage.json",
            activity_ledger_path=activity,
            activity_lineage_path=activity_lineage,
            benchmark_path=benchmark,
            benchmark_lineage_path=benchmark_lineage,
            signed_account_truth_path=signed,
            signed_stage1_completion_path=completion,
            source_binding_path=source_binding,
            source_binding_acceptance_path=source_binding_acceptance,
            owner_profile_id="owner",
        )

    for control in (
        "canonical_database_publication_authorized",
        "capital_deployment_authorized",
        "orders_authorized",
        "trades_authorized",
    ):
        unsafe_acceptance = json.loads(json.dumps(valid_acceptance))
        unsafe_acceptance["controls"][control] = True
        source_binding_acceptance.write_text(json.dumps(unsafe_acceptance))
        with pytest.raises(ValueError, match="source lineage is invalid or unbound"):
            build_performance_ledgers(
                normalized_root=normalized,
                normalized_lineage_path=normalized / "lineage.json",
                activity_ledger_path=activity,
                activity_lineage_path=activity_lineage,
                benchmark_path=benchmark,
                benchmark_lineage_path=benchmark_lineage,
                signed_account_truth_path=signed,
                signed_stage1_completion_path=completion,
                source_binding_path=source_binding,
                source_binding_acceptance_path=source_binding_acceptance,
                owner_profile_id="owner",
            )

    disabled_research = json.loads(json.dumps(valid_acceptance))
    disabled_research["controls"]["research_measurement_authorized"] = False
    source_binding_acceptance.write_text(json.dumps(disabled_research))
    with pytest.raises(ValueError, match="source lineage is invalid or unbound"):
        build_performance_ledgers(
            normalized_root=normalized,
            normalized_lineage_path=normalized / "lineage.json",
            activity_ledger_path=activity,
            activity_lineage_path=activity_lineage,
            benchmark_path=benchmark,
            benchmark_lineage_path=benchmark_lineage,
            signed_account_truth_path=signed,
            signed_stage1_completion_path=completion,
            source_binding_path=source_binding,
            source_binding_acceptance_path=source_binding_acceptance,
            owner_profile_id="owner",
        )

    wrong_reference = json.loads(json.dumps(valid_acceptance))
    wrong_reference["accepted_source_binding"]["reference"] = "wrong-binding.json"
    source_binding_acceptance.write_text(json.dumps(wrong_reference))
    with pytest.raises(ValueError, match="source lineage is invalid or unbound"):
        build_performance_ledgers(
            normalized_root=normalized,
            normalized_lineage_path=normalized / "lineage.json",
            activity_ledger_path=activity,
            activity_lineage_path=activity_lineage,
            benchmark_path=benchmark,
            benchmark_lineage_path=benchmark_lineage,
            signed_account_truth_path=signed,
            signed_stage1_completion_path=completion,
            source_binding_path=source_binding,
            source_binding_acceptance_path=source_binding_acceptance,
            owner_profile_id="owner",
        )

    for field, value in (
        ("artifact", "wrong_artifact"),
        ("owner_profile_id", "wrong_owner"),
        ("decision", "not_accepted"),
    ):
        malformed_acceptance = json.loads(json.dumps(valid_acceptance))
        malformed_acceptance[field] = value
        source_binding_acceptance.write_text(json.dumps(malformed_acceptance))
        with pytest.raises(ValueError, match="source lineage is invalid or unbound"):
            build_performance_ledgers(
                normalized_root=normalized,
                normalized_lineage_path=normalized / "lineage.json",
                activity_ledger_path=activity,
                activity_lineage_path=activity_lineage,
                benchmark_path=benchmark,
                benchmark_lineage_path=benchmark_lineage,
                signed_account_truth_path=signed,
                signed_stage1_completion_path=completion,
                source_binding_path=source_binding,
                source_binding_acceptance_path=source_binding_acceptance,
                owner_profile_id="owner",
            )


def test_xirr_rejects_one_sided_cash_flows():
    with pytest.raises(ValueError, match="positive and negative"):
        xirr([(date(2025, 1, 1), -100), (date(2026, 1, 1), -10)])


def test_xirr_rejects_multiple_roots():
    with pytest.raises(ValueError, match="multiple economic roots"):
        xirr([
            (date(2025, 1, 1), -100),
            (date(2026, 1, 1), 230),
            (date(2027, 1, 1), -132),
        ])
