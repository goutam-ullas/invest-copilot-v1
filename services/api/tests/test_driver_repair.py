"""Integrity repair: gate blockers should be turned into deterministic fixes
when the root cause is structural."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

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


def _degraded_warning(code: str, did: str = "total_growth") -> dict:
    return {
        "ok": True,
        "symbol": "UBER",
        "structure": {"version": 1, "status": "active"},
        "price": {"spot": 100.0, "at_trend": 95.0},
        "drivers": {
            "total_growth": {
                "label": "Revenue growth",
                "unit": "pct",
                "kind": "growth",
                "reported": {"period_end": "2026-06-30", "value": 0.10},
                "trend": {"path": [0.10]},
                "price_implied": {"value": 0.14, "price_at": 100.0},
            }
        },
        "sensitivities": [{"driver_id": "total_growth", "span_pct": 0.6}],
        "evidence": {"total_growth": {"n": 1, "for": 1}},
        "fragile": [{"driver_id": "total_growth"}],
        "variant_perception": {"total_growth": {"price_implied": 0.14, "trend": 0.10, "delta": 0.04}},
        "audit": {"gate": {"status": "degraded", "warnings": [{
            "code": code,
            "driver_id": did,
            "text": "warning",
            "root_cause": "test",
        }]}}
    }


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


def test_repair_creates_driver_specific_watch_for_usefulness_gap(db_engine):
    from app.engines.drivers import watches as W

    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure("adjusted_ebitda_margin"), status="active", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _degraded_warning("usefulness_missing_watch"), conn)
        row = conn.execute(text("""
            SELECT driver_id, label, conditions_json, created_by
            FROM driver_watches
            WHERE symbol = 'UBER' AND region = 'us'
        """)).fetchone()
        conn.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, value, unit, source, source_ref)
            VALUES
              ('UBER', 'us', 'total_growth', '2026-06-30', 0.16, 'pct', 'company_segments', 'test')
        """))
        evaluated = W.evaluate(conn, {
            "id": 1,
            "symbol": "UBER",
            "driver_id": row[0],
            "label": row[1],
            "conditions": json.loads(row[2]) if isinstance(row[2], str) else row[2],
        })

    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "ensure_driver_watch"
    assert row[0] == "total_growth"
    assert row[1] == "Next Revenue growth print"
    conds = json.loads(row[2]) if isinstance(row[2], str) else row[2]
    assert conds[0]["kind"] == "driver_print"
    assert row[3] == "usefulness_repair"
    assert evaluated["conditions"][0]["last_print"]["period"] == "2026-06-30"


def test_repair_refreshes_case_cache_for_usefulness_gap_without_llm(db_engine, monkeypatch):
    from app.engines.drivers import case as C

    def fake_generate(pack, model=None):  # noqa: ANN001
        raise AssertionError("case repair should not spend model credits")

    monkeypatch.setattr(C, "generate", fake_generate)
    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure("adjusted_ebitda_margin"), status="active", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _degraded_warning("usefulness_missing_case"), conn)
        stored = conn.execute(text("SELECT payload FROM driver_cases WHERE symbol = 'UBER' AND region = 'us'")).scalar()

    payload = json.loads(stored) if isinstance(stored, str) else stored
    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "refresh_driver_case"
    assert out["actions"][0]["after"]["ok"] is True
    assert out["actions"][0]["after"]["deterministic"] is True
    assert payload["model"] == "deterministic_case_bridge"
    assert payload["bear_drivers"] == ["total_growth"]


def test_case_credit_diagnosis_still_names_anthropic():
    out = R._llm_provider_diagnosis({
        "ok": False,
        "reason": "llm_unavailable",
        "error": "Error code: 400 - Your credit balance is too low to access the Anthropic API.",
    })

    assert out["provider"] == "Anthropic"
    assert out["repair_status"] == "anthropic_credits_required"


def test_repair_quarantines_invalid_provider_observation_rows(db_engine):
    driver_id = "server_products_and_cloud_services_growth"
    st = _structure("adjusted_ebitda_margin")
    st["segments"][0]["drivers"][0].update({
        "id": driver_id,
        "label": "Server products and cloud services revenue growth",
        "stated_as": "server products and cloud services revenue growth",
        "history_source": "press_release",
    })
    st["segments"][0]["growth_expr"] = driver_id
    read = _degraded_warning("provider_contradiction", driver_id)
    with db_engine.connect() as conn:
        store_structure(conn, "MSFT", "us", st, status="active", identity={"ok": True}, authored_by="test")
        conn.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, value, unit, source, source_ref, quote)
            VALUES
              ('MSFT', 'us', :driver_id, '2026-06-30', 0.18, 'pct', 'press_release', 'bad',
               'Revenue increased $50.1 billion or 18% driven by growth in Microsoft Cloud.'),
              ('MSFT', 'us', :driver_id, '2026-06-30', 0.31, 'pct', 'filing', 'good',
               'Server products and cloud services revenue increased $31.0 billion or 31% driven by Azure and other cloud services.')
        """), {"driver_id": driver_id})
        out = R.repair_read("MSFT", "us", read, conn)
        rows = conn.execute(text("""
            SELECT source_ref
            FROM driver_kpi_observations
            WHERE symbol = 'MSFT' AND region = 'us' AND driver_id = :driver_id
            ORDER BY source_ref
        """), {"driver_id": driver_id}).fetchall()

    assert out["ok"] is True and out["changed"] is True
    action = next(a for a in out["actions"] if a["kind"] == "quarantine_invalid_provider_observations")
    assert action["after"]["deleted"] == 1
    assert [r[0] for r in rows] == ["good"]


def test_provider_quarantine_rejects_total_revenue_number_before_driver_label():
    driver = {
        "id": "more_personal_computing_growth",
        "label": "More Personal Computing revenue growth",
        "unit": "pct",
        "kind": "growth",
    }
    quote = (
        "Revenue increased $50.1 billion or 18% driven by growth in Microsoft Cloud. "
        "More Personal Computing revenue decreased $2.9 billion or 3%."
    )

    assert R._bad_observation_reason(driver, 0.18, "pct", "filing", quote) == "reported_number_not_local_to_driver"


def test_provider_quarantine_rejects_margin_quote_as_revenue_growth():
    driver = {
        "id": "infrastructure_software_growth",
        "label": "Infrastructure software revenue growth",
        "unit": "pct",
        "kind": "growth",
    }
    quote = "Infrastructure Software gross margin was 69% of revenue for the fiscal quarter."

    assert R._bad_observation_reason(driver, 0.69, "pct", "filing", quote) == "quote_states_margin_not_revenue_growth"
