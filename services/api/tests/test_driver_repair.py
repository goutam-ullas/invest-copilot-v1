"""Integrity repair: gate blockers should be turned into deterministic fixes
when the root cause is structural."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.engines.drivers import repair as R
from app.engines.drivers.store import latest_structure, store_structure


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def _structure(margin_expr: str = "0 - adjusted_ebitda_margin") -> dict:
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
        "margin_expr": margin_expr,
        "margin_basis": "adjusted_ebitda_margin",
        "constants": {},
    }


def _blocked(code: str, did: str) -> dict:
    return {"audit": {"gate": {"status": "blocked", "blockers": [{"code": code, "driver_id": did, "text": "blocked"}]}}}


def test_repair_rewrites_inverted_margin_expression(db_engine):
    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure(), status="draft", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _blocked("math_direction_inverted", "adjusted_ebitda_margin"), conn)
        cur = latest_structure(conn, "UBER", "us")

    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "rewrite_margin_expr"
    assert cur["version"] == 2
    assert cur["structure"]["margin_expr"] == "adjusted_ebitda_margin"
    assert cur["structure"]["margin_drivers"][0]["kind"] == "rate"


def test_repair_replaces_invalid_margin_ratio_with_operating_margin(db_engine):
    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure("adjusted_ebitda_margin"), status="draft", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _blocked("accounting_ratio_out_of_bounds", "adjusted_ebitda_margin"), conn)
        cur = latest_structure(conn, "UBER", "us")

    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "replace_invalid_margin_with_operating_margin"
    assert cur["structure"]["margin_expr"] == "operating_margin"
    assert cur["structure"]["margin_basis"] == "operating_margin"
    assert cur["structure"]["margin_drivers"][0]["id"] == "operating_margin"
