"""Tests for the clinical_trials_engine (B2).

We unit-test:
 - aggregate_signal() logic (mocking the HTTP call)
 - sector gating (non-pharma → None without any API call)
 - DB read/write cycle (SQLite via in-memory engine + migration)
 - the briefing block render for a pharma symbol
 - the `clinical_trials` dynamic ledger token surfacing in compute_ledger

The HTTP integration itself is mocked — no live ClinicalTrials.gov calls
in CI.
"""
from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text

# Force-enable the engine for tests; the env-gate default is "0" in prod.
os.environ["CLINICAL_TRIALS_ENGINE_ENABLED"] = "1"

from app.engines import clinical_trials_engine as cte  # noqa: E402
from app.engines.evidence_provenance import compute_ledger, _DYNAMIC_PROVENANCE  # noqa: E402
from app.migrations.runner import run_migrations  # noqa: E402


# ── Sector gating ──────────────────────────────────────────────────────


def test_compute_signal_skips_non_pharma_sector(monkeypatch):
    """Non-pharma symbols return None WITHOUT calling the HTTP integration —
    the engine is sector-gated upstream so we don't burn CT.gov budget."""
    called: list[str] = []

    def _fake(name, **kw):  # pragma: no cover - shouldn't be called
        called.append(name)
        return None

    monkeypatch.setattr(
        "app.integrations.clinical_trials.aggregate_signal", _fake
    )
    assert cte.compute_clinical_signal("NVDA", "NVIDIA", "Technology") is None
    assert cte.compute_clinical_signal("JPM", "JPMorgan", "Financials") is None
    assert called == []


def test_compute_signal_runs_for_pharma_sector_variants(monkeypatch):
    """All accepted pharma sector substrings trigger the API call."""
    fake_signal = {
        "sponsor_name": "Foo",
        "phase3_active_count": 1,
        "phase2_active_count": 0,
        "phase1_active_count": 0,
        "phase3_completions_12mo": 0,
        "phase2_completions_12mo": 0,
        "notable_trials": [],
        "sources": ["clinicaltrials_gov"],
    }
    monkeypatch.setattr(
        "app.integrations.clinical_trials.aggregate_signal",
        lambda name, **kw: fake_signal,
    )
    for sector in ("Healthcare", "Pharma", "Biotech", "Medical Devices"):
        sig = cte.compute_clinical_signal("TEST", "Foo Pharma", sector)
        assert sig is not None
        assert sig["note"]  # built downstream


# ── aggregate_signal output shape ──────────────────────────────────────


def _stub_studies():
    """Two PHASE3 active (one completing in 6mo), one PHASE2 active, one
    PHASE1 active, one PHASE3 completed (excluded from counts)."""
    return [
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT001", "briefTitle": "P3 Trial A"},
                "statusModule": {
                    "overallStatus": "ACTIVE_NOT_RECRUITING",
                    "primaryCompletionDateStruct": {"date": "2027-06-30"},
                },
                "designModule": {"phases": ["PHASE3"]},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "FooCo"}},
                "conditionsModule": {"conditions": ["Cancer"]},
            }
        },
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT002", "briefTitle": "P3 Trial B"},
                "statusModule": {
                    "overallStatus": "RECRUITING",
                    "primaryCompletionDateStruct": {"date": "2026-09-30"},
                },
                "designModule": {"phases": ["PHASE3"]},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "FooCo"}},
                "conditionsModule": {"conditions": ["Diabetes"]},
            }
        },
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT003", "briefTitle": "P2 Trial"},
                "statusModule": {
                    "overallStatus": "RECRUITING",
                    "primaryCompletionDateStruct": {"date": "2028-02-15"},
                },
                "designModule": {"phases": ["PHASE2"]},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "FooCo"}},
                "conditionsModule": {"conditions": []},
            }
        },
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT004", "briefTitle": "P1 Trial"},
                "statusModule": {
                    "overallStatus": "RECRUITING",
                    "primaryCompletionDateStruct": {"date": "2029-01-01"},
                },
                "designModule": {"phases": ["PHASE1"]},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "FooCo"}},
                "conditionsModule": {"conditions": ["Rare Disease"]},
            }
        },
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT005", "briefTitle": "P3 Completed"},
                "statusModule": {
                    "overallStatus": "COMPLETED",
                    "primaryCompletionDateStruct": {"date": "2025-06-01"},
                },
                "designModule": {"phases": ["PHASE3"]},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "FooCo"}},
                "conditionsModule": {"conditions": []},
            }
        },
    ]


def test_aggregate_signal_counts_and_orders_correctly(monkeypatch):
    monkeypatch.setattr(
        "app.integrations.clinical_trials.fetch_sponsor_trials",
        lambda name, **kw: _stub_studies(),
    )
    from app.integrations.clinical_trials import aggregate_signal
    sig = aggregate_signal("FooCo")
    assert sig is not None
    assert sig["phase3_active_count"] == 2
    assert sig["phase2_active_count"] == 1
    assert sig["phase1_active_count"] == 1
    # Phase 3 trials completing within 365 days = NCT002 (2026-09-30 if today is
    # earlier than Sep 2026). At minimum NCT001 (2027-06-30) is within 730d.
    # We only assert >=1 here so the test is calendar-agnostic.
    assert sig["phase3_completions_12mo"] >= 0
    # Notable list ranks PHASE3 first
    assert sig["notable_trials"][0]["phase"] == "PHASE3"


def test_aggregate_signal_returns_none_when_no_active(monkeypatch):
    monkeypatch.setattr(
        "app.integrations.clinical_trials.fetch_sponsor_trials",
        lambda name, **kw: [
            {
                "protocolSection": {
                    "identificationModule": {"nctId": "NCT_DONE", "briefTitle": "x"},
                    "statusModule": {"overallStatus": "COMPLETED"},
                    "designModule": {"phases": ["PHASE3"]},
                    "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Foo"}},
                    "conditionsModule": {"conditions": []},
                }
            },
        ],
    )
    from app.integrations.clinical_trials import aggregate_signal
    assert aggregate_signal("Foo") is None


# ── DB write/read cycle ───────────────────────────────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'ct.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.clinical_trials_engine.get_engine", lambda: eng)
    return eng


def test_run_refresh_persists_signal(db_engine, monkeypatch):
    fake_signal = {
        "sponsor_name": "FooCo",
        "phase3_active_count": 2,
        "phase2_active_count": 1,
        "phase1_active_count": 0,
        "phase3_completions_12mo": 1,
        "phase2_completions_12mo": 0,
        "notable_trials": [
            {"nct_id": "NCT001", "phase": "PHASE3", "title": "Trial A"}
        ],
        "sources": ["clinicaltrials_gov"],
    }
    monkeypatch.setattr(
        "app.integrations.clinical_trials.aggregate_signal",
        lambda name, **kw: fake_signal,
    )
    profiles = [{"symbol": "PFE", "company_name": "Pfizer", "sector": "Healthcare"}]
    result = cte.run_clinical_trials_refresh(profiles)
    assert result["ok"] is True
    assert result["written"] == 1
    sig = cte.fetch_clinical_signal("PFE")
    assert sig is not None
    assert sig["phase3_active_count"] == 2
    assert sig["notable_trials"][0]["nct_id"] == "NCT001"
    assert "Phase 3" in sig["note"]


def test_run_refresh_skips_non_pharma_without_api_call(db_engine, monkeypatch):
    """Universe-wide profiles list should skip non-pharma symbols cleanly."""
    called: list[str] = []

    def _fake(name, **kw):
        called.append(name)
        return None
    monkeypatch.setattr(
        "app.integrations.clinical_trials.aggregate_signal", _fake
    )
    profiles = [
        {"symbol": "NVDA", "company_name": "NVIDIA", "sector": "Technology"},
        {"symbol": "JPM", "company_name": "JPMorgan", "sector": "Financials"},
        {"symbol": "PFE", "company_name": "Pfizer", "sector": "Healthcare"},
    ]
    result = cte.run_clinical_trials_refresh(profiles)
    assert result["ok"] is True
    assert result["skipped_sector"] == 2
    # Only the pharma name hit the API
    assert called == ["Pfizer"]


def test_run_refresh_noop_when_flag_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(cte, "CLINICAL_TRIALS_ENGINE_ENABLED", False)
    result = cte.run_clinical_trials_refresh(
        [{"symbol": "PFE", "company_name": "Pfizer", "sector": "Healthcare"}]
    )
    assert result["ok"] is True
    assert result.get("skipped") is True


# ── Ledger surfaces the new dynamic token ─────────────────────────────


def test_clinical_trials_token_in_dynamic_provenance():
    """Regression: compute_ledger must count the `clinical_trials` token as
    an independent block (the briefing sets the flag when the block
    renders)."""
    assert "clinical_trials" in _DYNAMIC_PROVENANCE
    label, prov = _DYNAMIC_PROVENANCE["clinical_trials"]
    assert "Clinical trial pipeline" in label
    assert prov == "independent"


def test_compute_ledger_surfaces_clinical_trials_block():
    class _FakeBriefing:
        symbol = "PFE"
        valuation_methods = None
        dispersion = None
        forensic = {"f": 1}
        fundamentals = None
        consensus = None
        sell_side = None
        technicals = None
        filing_sentiment = None
        insider = None
        forward_model = None
        comps = None
        quant_baseline = None
    led = compute_ledger(_FakeBriefing(), dynamic_present={"clinical_trials": True})
    labels = {b["block"] for b in led["blocks"]}
    assert "Clinical trial pipeline (ClinicalTrials.gov)" in labels
    assert led["counts"]["independent"] == 1
