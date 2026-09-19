from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine

from app.engines.drivers import audit as A
from app.engines.drivers import coherence as COH
from app.engines.drivers import repair as R
from app.engines.drivers.store import latest_structure, store_structure


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def _uber_structure() -> dict:
    return {
        "archetype": "marketplace",
        "segments": [{
            "id": "total",
            "label": "Total",
            "weight": 1.0,
            "drivers": [{"id": "total_growth", "label": "Revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
            "growth_expr": "total_growth",
        }],
        "margin_drivers": [{"id": "adjusted_ebitda_margin", "label": "Adjusted EBITDA margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
        "margin_expr": "adjusted_ebitda_margin",
        "margin_basis": "adjusted_ebitda_margin",
        "constants": {},
        "rationale": "Margin is the GAAP operating margin from XBRL rather than the Adjusted EBITDA margin the company reports.",
    }


def _nvda_structure() -> dict:
    return {
        "archetype": "semiconductor",
        "segments": [
            {
                "id": "data_center",
                "label": "Data Center",
                "weight": 0.9,
                "drivers": [{"id": "data_center_growth", "label": "Data Center revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
                "growth_expr": "data_center_growth",
            },
            {
                "id": "edge_computing",
                "label": "Edge Computing",
                "weight": 0.1,
                "drivers": [{"id": "edge_computing_growth", "label": "Edge Computing revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
                "growth_expr": "edge_computing_growth",
            },
        ],
        "margin_drivers": [{"id": "gross_margin", "label": "GAAP Gross Margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
        "margin_expr": "gross_margin",
        "margin_basis": "operating_margin",
        "constants": {},
        "rationale": "Review: updated. Gaming revenue, Graphics revenue and Automotive revenue are immaterial. Written for an earlier read of this name.",
    }


def test_coherence_rewrites_uber_margin_basis_contradiction():
    repaired, findings = COH.repair_structure_rationale("UBER", _uber_structure())

    assert {f["code"] for f in findings} >= {"read_rationale_margin_basis_mismatch"}
    assert "Adjusted EBITDA margin" in repaired["rationale"]
    assert "GAAP operating margin from XBRL" not in repaired["rationale"]


def test_coherence_rewrites_nvda_stale_taxonomy_and_repair_history():
    repaired, findings = COH.repair_structure_rationale("NVDA", _nvda_structure())

    assert {f["code"] for f in findings} >= {
        "read_rationale_stale_driver_taxonomy",
        "read_rationale_contains_repair_history",
    }
    text = repaired["rationale"].lower()
    assert "data center" in text and "edge computing" in text
    assert "gaming revenue" not in text
    assert "written for an earlier read" not in text


def test_integrity_gate_flags_stale_investor_rationale():
    st = _uber_structure()
    read = {
        "ok": True,
        "symbol": "UBER",
        "structure": {"status": "active", "version": 1, "identity": {"ok": True}, **st},
        "drivers": {},
        "sensitivities": [],
        "price": {"spot": 100.0},
    }

    gate = A._analysis_integrity_gate(read)

    assert gate["status"] == "degraded"
    assert any(w["code"] == "read_rationale_stale_or_contradictory" for w in gate["warnings"])
    assert gate["checks"]["read_rationale_coherence"][0]["root_cause"].startswith("rationale_names_gaap")


def test_repair_persists_clean_active_rationale(db_engine):
    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _uber_structure(), status="active", identity={"ok": True}, authored_by="test")
        read = {
            "ok": True,
            "symbol": "UBER",
            "audit": {"gate": {"status": "degraded", "warnings": [{
                "code": "read_rationale_stale_or_contradictory",
                "root_cause": "rationale_names_gaap_operating_margin_while_structure_uses_adjusted_ebitda_margin",
                "repair": "rewrite rationale to name Adjusted EBITDA margin as the active margin basis",
            }]}},
        }
        out = R.repair_read("UBER", "us", read, conn)
        cur = latest_structure(conn, "UBER", "us")

    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "rewrite_structure_rationale"
    assert cur["status"] == "active"
    assert "Adjusted EBITDA margin" in cur["structure"]["rationale"]
    assert "Integrity repair:" not in cur["structure"]["rationale"]
    assert "GAAP operating margin from XBRL" not in cur["structure"]["rationale"]


def test_public_payload_sanitizes_stale_cached_rationale():
    from app.engines.drivers import public_read as PR

    stale = {"ok": True, "symbol": "NVDA", "structure": {"version": 1, "status": "active", **_nvda_structure()}}

    payload = PR._payload(json.loads(json.dumps(stale)))

    assert payload["public"] is True
    assert "Data Center" in payload["structure"]["rationale"]
    assert "Gaming revenue" not in payload["structure"]["rationale"]
