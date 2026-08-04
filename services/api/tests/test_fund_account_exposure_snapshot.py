from __future__ import annotations

import csv
import hashlib
import json

import pytest

from app.fund_policy.account_exposure_snapshot import (
    build_account_exposure_snapshot,
    calculate_adv_eur,
    calculate_return_beta,
)


def _csv(path, fields, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _content_hash(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _enrichment(tmp_path, profile, beta, adv):
    evidence = tmp_path / "enrichment.json"
    evidence.write_text(json.dumps({
        "owner_profile_id": "owner",
        "as_of_date": "2026-08-03",
        "profile_mapping": profile,
        "beta_mapping": beta,
        "adv_eur_mapping": adv,
    }) + "\n")
    return evidence, {
        "as_of_date": "2026-08-03",
        "raw_evidence_hash": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        "profile_mapping_hash": _content_hash(profile),
        "beta_mapping_hash": _content_hash(beta),
        "adv_mapping_hash": _content_hash(adv),
    }


def _fixture(tmp_path):
    positions = tmp_path / "positions.csv"
    nav = tmp_path / "nav.csv"
    _csv(positions, [
        "accountid", "reportdate", "symbol", "conid", "isin", "assetclass", "quantity",
        "positionvalue", "fxratetobase",
    ], [
        {"accountid": "A1", "reportdate": "20260803", "symbol": "AAA", "conid": "1", "isin": "US1", "assetclass": "STK", "quantity": "2", "positionvalue": "60", "fxratetobase": "1"},
        {"accountid": "A1", "reportdate": "20260803", "symbol": "AAA", "conid": "1", "isin": "US1", "assetclass": "STK", "quantity": "1", "positionvalue": "40", "fxratetobase": "1"},
    ])
    _csv(nav, ["reportdate", "cash", "stock", "interestaccruals", "dividendaccruals", "total"], [
        {"reportdate": "20260803", "cash": "20", "stock": "100", "interestaccruals": "1", "dividendaccruals": "2", "total": "123"},
    ])
    lineage = tmp_path / "lineage.json"
    lineage.write_text(json.dumps({
        "owner_profile_id": "owner",
        "files": [
            {"section": "open_positions_lots", "sha256": hashlib.sha256(positions.read_bytes()).hexdigest()},
            {"section": "nav_summary", "sha256": hashlib.sha256(nav.read_bytes()).hexdigest()},
        ],
    }))
    truth = tmp_path / "truth.json"
    truth.write_text(json.dumps({
        "artifact": {"owner_profile_id": "owner"},
        "stage_assessment": {"signed_reconciliation": True},
        "broker_evidence": {"summary": {"sections": {
            "open_positions_lots": {"sha256": hashlib.sha256(positions.read_bytes()).hexdigest()},
            "nav_summary": {"sha256": hashlib.sha256(nav.read_bytes()).hexdigest()},
        }}},
    }))
    completion = tmp_path / "completion.json"
    completion.write_text(json.dumps({
        "owner_profile_id": "owner",
        "status": "passed_owner_signed",
        "bound_artifacts": {"signed_account_truth": {
            "sha256": hashlib.sha256(truth.read_bytes()).hexdigest(),
        }},
    }))
    scope = tmp_path / "scope.json"
    provider = tmp_path / "provider.json"
    provider.write_text(json.dumps({"native_account_numbers": ["A1"]}))
    scope.write_text(json.dumps({
        "owner_profile_id": "owner",
        "accepted_by_profile_id": "owner",
        "economic_account_count": 1,
        "account_ids": ["A1"],
        "provider_evidence_sha256": hashlib.sha256(provider.read_bytes()).hexdigest(),
    }))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "owner_profile_id": "owner",
        "expected_account_count": 1,
        "account_scope_evidence": {
            "owner_confirmation_sha256": hashlib.sha256(scope.read_bytes()).hexdigest(),
            "provider_sha256": hashlib.sha256(provider.read_bytes()).hexdigest(),
        },
    }))
    config = {
        "schema_version": "1.0", "owner_profile_id": "owner", "policy_currency": "EUR",
        "asset_class_sleeves": {"STK": "individual_public_equity"},
        "sector_primary_factors": {"Information Technology": "technology_equity", "default": "global_equity"},
        "cash_sleeve": "cash", "accrual_sleeve": "accruals",
        "liquidity": {"maximum_participation_rate": 0.1},
    }
    return positions, nav, lineage, truth, completion, scope, manifest, provider, config


def test_snapshot_reconciles_lots_and_keeps_holdings_private(tmp_path):
    positions, nav, lineage, truth, completion, scope, manifest, provider, config = _fixture(tmp_path)
    profile = {"AAA": {"sector": "Information Technology"}}
    beta = {"AAA": {"beta": 1.2, "source": "test"}}
    adv = {"AAA": 1000.0}
    enrichment_path, enrichment = _enrichment(tmp_path, profile, beta, adv)
    package = build_account_exposure_snapshot(
        positions_path=positions, nav_path=nav, normalization_lineage_path=lineage,
        signed_account_truth_path=truth, sleeve_config=config,
        signed_stage1_completion_path=completion,
        account_scope_confirmation_path=scope,
        intake_manifest_path=manifest, provider_scope_path=provider,
        profile_by_symbol=profile, beta_by_symbol=beta, adv_eur_by_symbol=adv,
        enrichment_evidence_path=enrichment_path,
        enrichment_lineage=enrichment, owner_profile_id="owner",
    )

    private = package["private_snapshot"]
    public = package["public_summary"]
    assert private["positions"][0]["value_eur"] == 100
    assert private["positions"][0]["primary_scenario_factor"] == "technology_equity"
    assert private["positions"][0]["days_at_max_participation"] == pytest.approx(1.0)
    assert private["sleeve_values_eur"]["cash"] == 20
    assert private["sleeve_values_eur"]["accruals"] == 3
    assert public["nav_reconciled"] is True
    assert public["as_of_date"] == "2026-08-03"
    assert public["mapping_complete"] is True
    assert "positions" not in public
    assert "symbol" not in json.dumps(public)
    assert "account_scope_hash" not in public


def test_snapshot_fails_closed_on_unbound_source(tmp_path):
    positions, nav, lineage, truth, completion, scope, manifest, provider, config = _fixture(tmp_path)
    positions.write_text(positions.read_text() + "\n")
    enrichment_path, enrichment = _enrichment(tmp_path, {}, {}, {})
    with pytest.raises(ValueError, match="invalid or unbound"):
        build_account_exposure_snapshot(
            positions_path=positions, nav_path=nav, normalization_lineage_path=lineage,
            signed_account_truth_path=truth, sleeve_config=config,
            signed_stage1_completion_path=completion,
            account_scope_confirmation_path=scope,
            intake_manifest_path=manifest, provider_scope_path=provider,
            profile_by_symbol={}, beta_by_symbol={}, adv_eur_by_symbol={},
            enrichment_evidence_path=enrichment_path, enrichment_lineage=enrichment,
            owner_profile_id="owner",
        )


def test_snapshot_withholds_completion_when_enrichment_is_missing(tmp_path):
    positions, nav, lineage, truth, completion, scope, manifest, provider, config = _fixture(tmp_path)
    enrichment_path, enrichment = _enrichment(tmp_path, {}, {}, {})
    package = build_account_exposure_snapshot(
        positions_path=positions, nav_path=nav, normalization_lineage_path=lineage,
        signed_account_truth_path=truth, sleeve_config=config,
        signed_stage1_completion_path=completion,
        account_scope_confirmation_path=scope,
        intake_manifest_path=manifest, provider_scope_path=provider,
        profile_by_symbol={}, beta_by_symbol={}, adv_eur_by_symbol={},
        enrichment_evidence_path=enrichment_path, enrichment_lineage=enrichment,
        owner_profile_id="owner",
    )
    summary = package["public_summary"]
    assert summary["mapping_complete"] is False
    assert summary["blocker_categories"] == ["missing_adv", "missing_beta", "missing_sector"]


def test_snapshot_rejects_unknown_asset_class(tmp_path):
    positions, nav, lineage, truth, completion, scope, manifest, provider, config = _fixture(tmp_path)
    enrichment_path, enrichment = _enrichment(tmp_path, {}, {}, {})
    rows = list(csv.DictReader(positions.open()))
    rows[0]["assetclass"] = "OPT"
    _csv(positions, rows[0].keys(), rows)
    payload = json.loads(lineage.read_text())
    payload["files"][0]["sha256"] = hashlib.sha256(positions.read_bytes()).hexdigest()
    lineage.write_text(json.dumps(payload))
    payload = json.loads(truth.read_text())
    payload["broker_evidence"]["summary"]["sections"]["open_positions_lots"]["sha256"] = hashlib.sha256(positions.read_bytes()).hexdigest()
    truth.write_text(json.dumps(payload))
    payload = json.loads(completion.read_text())
    payload["bound_artifacts"]["signed_account_truth"]["sha256"] = hashlib.sha256(
        truth.read_bytes()
    ).hexdigest()
    completion.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="asset-class mapping"):
        build_account_exposure_snapshot(
            positions_path=positions, nav_path=nav, normalization_lineage_path=lineage,
            signed_account_truth_path=truth, sleeve_config=config,
            signed_stage1_completion_path=completion,
            account_scope_confirmation_path=scope,
            intake_manifest_path=manifest, provider_scope_path=provider,
            profile_by_symbol={}, beta_by_symbol={}, adv_eur_by_symbol={},
            enrichment_evidence_path=enrichment_path, enrichment_lineage=enrichment,
            owner_profile_id="owner",
        )


def test_aligned_return_beta_does_not_fill_missing_dates():
    asset = {f"2026-01-{day:02d}": 100.0 + day for day in range(1, 8)}
    benchmark = {f"2026-01-{day:02d}": 200.0 + 2 * day for day in range(1, 8)}
    benchmark.pop("2026-01-04")
    result = calculate_return_beta(asset, benchmark, minimum_observations=5)

    assert result is not None
    assert result["n_obs"] == 5
    assert result["beta"] == pytest.approx(1.0, rel=0.05)


def test_return_beta_withholds_short_or_flat_benchmark_history():
    assert calculate_return_beta(
        {"2026-01-01": 100, "2026-01-02": 101},
        {"2026-01-01": 100, "2026-01-02": 101},
        minimum_observations=2,
    ) is None


def test_adv_requires_the_full_configured_session_count():
    assert calculate_adv_eur(
        [100.0] * 19,
        [0.9],
        required_observations=20,
    ) is None
    assert calculate_adv_eur(
        [100.0] * 20,
        [0.9],
        required_observations=20,
    ) == pytest.approx(90.0)
    assert calculate_return_beta(
        {"2026-01-01": 100, "2026-01-02": 101, "2026-01-03": 102},
        {"2026-01-01": 100, "2026-01-02": 100, "2026-01-03": 100},
        minimum_observations=2,
    ) is None


def test_snapshot_rejects_enrichment_evidence_for_different_mappings(tmp_path):
    positions, nav, lineage, truth, completion, scope, manifest, provider, config = _fixture(tmp_path)
    profile = {"AAA": {"sector": "Information Technology"}}
    beta = {"AAA": {"beta": 1.2, "source": "test"}}
    adv = {"AAA": 1000.0}
    enrichment_path, enrichment = _enrichment(tmp_path, {}, {}, {})
    enrichment["profile_mapping_hash"] = _content_hash(profile)
    enrichment["beta_mapping_hash"] = _content_hash(beta)
    enrichment["adv_mapping_hash"] = _content_hash(adv)

    with pytest.raises(ValueError, match="enrichment lineage"):
        build_account_exposure_snapshot(
            positions_path=positions,
            nav_path=nav,
            normalization_lineage_path=lineage,
            signed_account_truth_path=truth,
            signed_stage1_completion_path=completion,
            account_scope_confirmation_path=scope,
            intake_manifest_path=manifest,
            provider_scope_path=provider,
            sleeve_config=config,
            profile_by_symbol=profile,
            beta_by_symbol=beta,
            adv_eur_by_symbol=adv,
            enrichment_evidence_path=enrichment_path,
            enrichment_lineage=enrichment,
            owner_profile_id="owner",
        )
