from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.market_data_reconciliation import (
    asynchronous_quote_bar_diagnostics,
    instrument_governance,
    reconcile_returns,
    safe_child,
    safe_subdirectory,
    ten_year_history_met,
    validate_private_inputs,
    write_private_diagnostics,
)


def _write_csv(path: Path, rows: list[dict[str, object]]) -> str:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=tuple(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_reconciliation_uses_common_date_intervals_and_reports_lags():
    issuer = [
        {"date": "2026-08-01", "value": "100"},
        {"date": "2026-08-02", "value": "101"},
        {"date": "2026-08-03", "value": "99.99"},
        {"date": "2026-08-04", "value": "101.9898"},
    ]
    ibkr = [
        {"date": "20260801", "close": "50"},
        {"date": "20260802", "close": "50.5"},
        {"date": "20260803", "close": "49.995"},
        {"date": "20260804", "close": "50.9949"},
    ]
    result, rows = reconcile_returns(issuer, ibkr)
    assert result["common_return_intervals"] == 3
    assert result["same_interval_return_correlation"] == pytest.approx(1)
    assert result["horizon_diagnostics"]["one_common_interval"]["return_correlation"] == pytest.approx(1)
    assert result["p95_absolute_residual_bps"] == pytest.approx(0)
    assert len(rows) == 3


def test_spread_diagnostics_excludes_crossed_quotes_and_profiles_recent_data():
    bids = [
        {"date": "20260801", "close": "99"},
        {"date": "20260802", "close": "101"},
        {"date": "20260803", "close": "100"},
    ]
    asks = [
        {"date": "20260801", "close": "101"},
        {"date": "20260802", "close": "100"},
        {"date": "20260803", "close": "102"},
    ]
    result, rows = asynchronous_quote_bar_diagnostics(bids, asks)
    assert result["paired_quote_observations"] == 3
    assert result["negative_signed_gap_observations_retained"] == 1
    assert result["execution_gate_eligible"] is False
    assert result["recent_up_to_252_observations"]["observation_count"] == 3
    assert len(rows) == 3


def test_input_validation_fails_closed_on_hash_or_identity_mismatch(tmp_path):
    market = tmp_path / "market"
    issuer = tmp_path / "issuer"
    market.mkdir()
    issuer.mkdir()
    series = {}
    for name in ("adjusted_last", "bid", "ask"):
        path = market / f"fund-{name}.csv"
        digest = _write_csv(path, [{"date": "20260801", "close": 100}])
        series[name.upper()] = {"path": path.name, "sha256": digest}
    expected = {
        "instrument_id": "fund", "sleeve": "global_equity", "isin": "IE00B3YLTY66",
        "con_id": 123, "symbol": "SPYI", "local_symbol": "SPYI",
        "security_type": "STK", "exchange": "SMART", "primary_exchange": "IBIS2",
        "trading_class": "ETF", "currency": "EUR",
    }
    market_lineage_path = market / "fund-lineage.json"
    market_lineage_path.write_text(json.dumps({
        "instrument": expected,
        "series": series,
    }))
    issuer_path = issuer / "fund-policy-eur.csv"
    issuer_digest = _write_csv(issuer_path, [{"date": "2026-08-01", "value": 100}])
    (issuer / "fund-policy-lineage.json").write_text(json.dumps({
        "instrument_id": "fund", "policy_currency": "EUR", "normalized_sha256": issuer_digest,
    }))
    acquisition = {
        "manifest_sha256": hashlib.sha256(market_lineage_path.read_bytes()).hexdigest(),
        **{name: {"sha256": item["sha256"]} for name, item in series.items()},
    }
    validate_private_inputs(
        market, issuer, instrument_id="fund", expected_instrument=expected,
        acquisition_instrument=acquisition, issuer_preflight_sha256=issuer_digest,
    )
    issuer_path.write_text("tampered")
    with pytest.raises(ValueError, match="lineage mismatch"):
        validate_private_inputs(
            market, issuer, instrument_id="fund", expected_instrument=expected,
            acquisition_instrument=acquisition, issuer_preflight_sha256=issuer_digest,
        )


def test_private_paths_reject_traversal(tmp_path):
    with pytest.raises(ValueError, match="unsafe"):
        safe_child(tmp_path, "../another-owner")
    with pytest.raises(ValueError, match="unsafe"):
        safe_child(tmp_path, "/tmp/another-owner")
    outside = tmp_path / "outside"
    outside.mkdir()
    owner = tmp_path / "owner"
    owner.mkdir()
    (owner / "market-data").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        safe_subdirectory(owner, "market-data")


def test_managed_futures_quarantine_is_explicit_and_history_based():
    assert ten_year_history_met("20160808", "20260805", 2500) is True
    assert ten_year_history_met("20250417", "20260805", 298) is False
    governance = instrument_governance(
        sleeve="managed_futures", history_met=False,
        managed_futures_decision_record_bound=True,
        managed_futures_evidence_chain_current=False,
    )
    assert governance["disposition"] == "paper_only_zero_deployable_weight"
    assert governance["deployable_weight"] == 0
    assert governance["managed_futures_decision_record_bound"] is True
    assert governance["managed_futures_evidence_chain_current"] is False
    assert governance["governance_basis"] == "conservative_zero_weight_pending_owner_evidence_refresh"
    assert ten_year_history_met("20140228", "20240229", 2500) is True


def test_committed_summary_keeps_all_governance_gates_open():
    repo_root = Path(__file__).resolve().parents[3]
    summary = json.loads((
        repo_root / "docs/fund/stage2-ibkr-issuer-reconciliation-2026-08-05.json"
    ).read_text())
    assert summary["interpretation"]["economic_continuity_gate_resolved"] is False
    assert summary["interpretation"]["reconciliation_admission_gate_remains_open"] is True
    assert summary["controls"]["committed_summary_contains_derived_private_statistics"] is True
    assert all(
        item["asynchronous_quote_bar_close_proxy"]["execution_gate_eligible"] is False
        for item in summary["instruments"]
    )
    managed = [
        item for item in summary["instruments"]
        if item["governance"]["disposition"] == "paper_only_zero_deployable_weight"
    ]
    assert len(managed) == 2
    assert all(
        item["governance"]["minimum_ten_year_instrument_history_met"] is False
        for item in managed
    )
    for key, reference in summary["evidence_bindings"].items():
        if not key.endswith("_reference"):
            continue
        digest_key = key.removesuffix("_reference") + "_sha256"
        assert hashlib.sha256((repo_root / reference).read_bytes()).hexdigest() == summary[
            "evidence_bindings"
        ][digest_key]
    assert hashlib.sha256((
        repo_root / "services/api/app/fund_policy/market_data_reconciliation.py"
    ).read_bytes()).hexdigest() == summary["implementation_lineage"][
        "reconciliation_module_sha256"
    ]
    assert hashlib.sha256((
        repo_root / "services/api/scripts/build_fund_market_data_reconciliation.py"
    ).read_bytes()).hexdigest() == summary["implementation_lineage"][
        "builder_script_sha256"
    ]


def test_private_writer_keeps_observations_out_of_manifest(tmp_path):
    manifest = write_private_diagnostics(
        tmp_path, instrument_id="fund", reconciliation={"correlation": 1},
        reconciliation_rows=[{"date": "2026-08-01", "residual_bps": "0"}],
        quote_bar_proxy={"median_bps": 2},
        quote_bar_rows=[{"date": "2026-08-01", "asynchronous_gap_bps": "2"}],
        input_hashes={"source": "a" * 64},
        governance={"disposition": "diagnostic_only_reconciliation_gate_open"},
    )
    assert manifest["controls"]["contains_raw_private_rows"] is False
    assert manifest["controls"]["contains_derived_private_statistics"] is True
    assert "2026-08-01" not in json.dumps(manifest)
    assert (tmp_path / "fund-reconciliation.csv").stat().st_mode & 0o777 == 0o600
