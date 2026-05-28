"""Tests for the energy_macro_engine (B3.b).

Unit-tests:
 - Sector gating (non-energy → block omitted; energy variants → block rendered)
 - compute_energy_macro_signal composition from the three integration stubs
 - run_energy_macro_refresh DB write/read cycle
 - Freshness staleness filter in fetch_energy_macro_signal
 - Weekly delta computation from prior row
 - Summary builder formatting
 - Dynamic ledger token surfacing in compute_ledger
 - Header-rule match in build_briefing_ledger

The three integrations (baker_hughes / eia / opec) are monkey-patched.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

# Force-enable the engine for tests; the env-gate default is "0" in prod.
os.environ["ENERGY_MACRO_ENGINE_ENABLED"] = "1"

from app.engines import energy_macro_engine as eme  # noqa: E402
from app.engines.evidence_provenance import (  # noqa: E402
    _DYNAMIC_PROVENANCE,
    build_briefing_ledger,
    compute_ledger,
)
from app.migrations.runner import run_migrations  # noqa: E402


# ── Sector gating ──────────────────────────────────────────────────────


def test_is_energy_sector_variants():
    for sec in (
        "Energy", "energy", "Oil & Gas",
        "Integrated Oil & Gas", "Oil & Gas Exploration & Production",
        "Oil, Gas & Consumable Fuels", "Refining & Marketing",
        "Midstream", "Drilling Services",
    ):
        assert eme.is_energy_sector(sec) is True, sec


def test_is_energy_sector_negatives():
    for sec in (
        "Technology", "Financials", "Healthcare", "Industrials",
        "Consumer Discretionary", None, "",
    ):
        assert eme.is_energy_sector(sec) is False, sec


# ── compute_energy_macro_signal composition ────────────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'em.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.energy_macro_engine.get_engine", lambda: eng)
    return eng


def _patch_all(monkeypatch, *, rig=None, eia=None, opec=None):
    monkeypatch.setattr(
        "app.integrations.baker_hughes.fetch_latest_us_rig_count",
        lambda: rig,
    )
    monkeypatch.setattr(
        "app.integrations.eia.fetch_weekly_petroleum_status",
        lambda: eia,
    )
    monkeypatch.setattr(
        "app.integrations.opec.fetch_latest_opec_release",
        lambda: opec,
    )


def test_compute_returns_none_when_all_sources_fail(db_engine, monkeypatch):
    _patch_all(monkeypatch, rig=None, eia=None, opec=None)
    assert eme.compute_energy_macro_signal() is None


def test_compute_partial_eia_only(db_engine, monkeypatch):
    eia = {
        "crude_stocks": {
            "value": 425000, "prev_value": 427400, "delta": -2400,
            "units": "thousand barrels", "as_of": "2026-05-23",
        },
        "as_of": "2026-05-23",
        "source_url": "https://www.eia.gov/petroleum/supply/weekly/",
    }
    _patch_all(monkeypatch, eia=eia)
    sig = eme.compute_energy_macro_signal()
    assert sig is not None
    assert sig["rig"] is None
    assert sig["opec"] is None
    assert sig["eia"] == eia
    assert sig["sources"] == ["eia"]
    assert "crude stocks -2.4M bbl wow" in sig["summary"]


def test_compute_full_panel(db_engine, monkeypatch):
    rig = {"rig_count": 612, "as_of": "2026-05-23",
           "source_url": "https://rigcount.bakerhughes.com/na-rig-count"}
    eia = {
        "crude_stocks": {"value": 425000, "prev_value": 427400,
                         "delta": -2400, "units": "thousand barrels",
                         "as_of": "2026-05-23"},
        "as_of": "2026-05-23",
        "source_url": "https://www.eia.gov/petroleum/supply/weekly/",
    }
    opec = {
        "headline": "OPEC+ extends voluntary production cuts through 2026Q4",
        "date": "2026-05-25", "url": "https://www.opec.org/...",
        "kind": "production_decision",
        "source_url": "https://www.opec.org/opec_web/en/rss/202.htm",
    }
    _patch_all(monkeypatch, rig=rig, eia=eia, opec=opec)
    sig = eme.compute_energy_macro_signal()
    assert sig is not None
    assert sig["sources"] == ["baker_hughes", "eia", "opec"]
    assert "NA rigs 612" in sig["summary"]
    assert "crude stocks -2.4M bbl" in sig["summary"]
    assert "opec+ opec+ extends voluntary production cuts" in sig["summary"].lower()


# ── run_energy_macro_refresh persistence ───────────────────────────────


def test_run_refresh_persists_and_fetch_round_trip(db_engine, monkeypatch):
    rig = {"rig_count": 612, "as_of": "2026-05-23",
           "source_url": "https://rigcount.bakerhughes.com/na-rig-count"}
    eia = {
        "crude_stocks": {"value": 425000, "prev_value": 427400,
                         "delta": -2400, "units": "thousand barrels",
                         "as_of": "2026-05-23"},
        "as_of": "2026-05-23",
        "source_url": "https://www.eia.gov/petroleum/supply/weekly/",
    }
    opec = {
        "headline": "OPEC+ holds production targets",
        "date": "2026-05-25", "url": "https://www.opec.org/...",
        "kind": "production_decision",
        "source_url": "https://www.opec.org/opec_web/en/rss/202.htm",
    }
    _patch_all(monkeypatch, rig=rig, eia=eia, opec=opec)
    result = eme.run_energy_macro_refresh(region="us")
    assert result["ok"] is True
    assert result["written"] == 1

    sig = eme.fetch_energy_macro_signal(region="us")
    assert sig is not None
    assert sig["region"] == "us"
    assert sig["rig"]["rig_count"] == 612
    assert sig["rig"]["delta"] is None  # no prior row yet → no delta
    assert sig["eia"]["crude_stocks"]["value"] == 425000
    assert sig["opec"]["kind"] == "production_decision"
    assert "baker_hughes" in sig["sources"]


def test_run_refresh_computes_rig_delta_from_prior_row(db_engine, monkeypatch):
    # First fill: rig=610
    _patch_all(
        monkeypatch,
        rig={"rig_count": 610, "as_of": "2026-05-16", "source_url": "x"},
    )
    eme.run_energy_macro_refresh(region="us")
    # Second fill: rig=613 → delta should be +3
    _patch_all(
        monkeypatch,
        rig={"rig_count": 613, "as_of": "2026-05-23", "source_url": "x"},
    )
    eme.run_energy_macro_refresh(region="us")
    sig = eme.fetch_energy_macro_signal(region="us")
    assert sig["rig"]["rig_count"] == 613
    assert sig["rig"]["prev_value"] == 610
    assert sig["rig"]["delta"] == 3


def test_run_refresh_noop_when_flag_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(eme, "ENERGY_MACRO_ENGINE_ENABLED", False)
    result = eme.run_energy_macro_refresh(region="us")
    assert result["ok"] is True
    assert result.get("skipped") is True
    assert result.get("reason") == "feature_disabled"


def test_run_refresh_returns_no_data_when_all_sources_fail(db_engine, monkeypatch):
    _patch_all(monkeypatch)
    result = eme.run_energy_macro_refresh(region="us")
    assert result["ok"] is True
    assert result.get("skipped") is True
    assert result.get("reason") == "no_data_returned"


# ── Freshness staleness filter ─────────────────────────────────────────


def test_fetch_returns_none_when_stale(db_engine, monkeypatch):
    _patch_all(
        monkeypatch,
        rig={"rig_count": 600, "as_of": "2026-01-10", "source_url": "x"},
    )
    eme.run_energy_macro_refresh(region="us")
    # Manually backdate the row beyond the freshness window
    with db_engine.connect() as conn:
        stale_ts = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        conn.execute(
            text("UPDATE energy_macro_signals SET run_ts = :ts"),
            {"ts": stale_ts},
        )
        conn.commit()
    sig = eme.fetch_energy_macro_signal(region="us")
    assert sig is None  # stale → suppressed


# ── Provenance / ledger ───────────────────────────────────────────────


def test_dynamic_provenance_carries_energy_macro_token():
    assert "energy_macro" in _DYNAMIC_PROVENANCE
    label, prov = _DYNAMIC_PROVENANCE["energy_macro"]
    assert "Energy macro panel" in label
    assert prov == "independent"


def test_compute_ledger_counts_energy_macro_as_independent():
    class _FakeBriefing:
        symbol = "XOM"
        valuation_methods = None
        dispersion = None
        forensic = None
        fundamentals = None
        consensus = None
        sell_side = None
        technicals = None
        filing_sentiment = None
        insider = None
        forward_model = None
        comps = None
        quant_baseline = None
    led = compute_ledger(_FakeBriefing(), dynamic_present={"energy_macro": True})
    labels = {b["block"] for b in led["blocks"]}
    assert "Energy macro panel (Baker Hughes / EIA / OPEC)" in labels
    assert led["counts"]["independent"] == 1


def test_header_rule_detects_energy_market_conditions():
    txt = (
        "### ENERGY MARKET CONDITIONS (Baker Hughes + EIA + OPEC, as of 2026-05-23)\n"
        "  NA rigs 612; crude stocks -2.4M bbl wow\n"
    )
    led = build_briefing_ledger(txt)
    labels = [b["block"] for b in led]
    assert "Energy macro panel (Baker Hughes / EIA / OPEC)" in labels
