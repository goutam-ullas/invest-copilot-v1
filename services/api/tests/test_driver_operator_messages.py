"""Owner-only integrity messages for blocked reads."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import operator_messages as OM
from app.engines.drivers.consultation import _public_audit


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def _audit() -> dict:
    return {
        "flags": [{"code": "math_price_implied_miss", "severity": "high", "text": "x"}],
        "n_high": 1,
        "n_medium": 0,
        "audited_at": "2026-09-15T10:00:00+00:00",
        "gate": {
            "status": "blocked",
            "checked_at": "2026-09-15T10:00:00+00:00",
            "blockers": [{
                "code": "math_price_implied_miss",
                "driver_id": "operating_margin",
                "text": "Operating margin: the solved price-needed value prices at $371.74, not today's $218.29.",
                "root_cause": "solver_reproduction_mismatch",
                "repair": "rerun the solve after structural repairs",
            }],
        },
        "repair": {
            "ok": True,
            "changed": False,
            "actions": [],
            "unfixed": [{
                "code": "math_price_implied_miss",
                "driver_id": "operating_margin",
                "repair_status": "rerun_after_structural_repairs",
            }],
        },
    }


def _degraded_audit() -> dict:
    return {
        "flags": [{"code": "kernel_gap", "severity": "high", "text": "x"}],
        "n_high": 1,
        "n_medium": 1,
        "audited_at": "2026-09-15T10:00:00+00:00",
        "gate": {
            "status": "degraded",
            "checked_at": "2026-09-15T10:00:00+00:00",
            "warnings": [{
                "code": "kernel_gap_unexplained",
                "text": "At trend the model prices -40% against today's price while revenue is near consensus.",
                "root_cause": "valuation_kernel_discounting_or_cash_conversion_gap",
                "repair": "bridge WACC, terminal multiple, cash conversion, tax, dilution, and margin bridge inputs",
            }],
        },
        "repair": {
            "ok": True,
            "changed": False,
            "actions": [{
                "kind": "refresh_driver_kpis",
                "after": {
                    "filing_stats": {"errors": [{
                        "provider": "Anthropic",
                        "source": "filing",
                        "message": "Error code: 400 - Your credit balance is too low to access the Anthropic API.",
                    }]},
                    "transcript_stats": {"errors": [{
                        "provider": "Financial Modeling Prep",
                        "source": "transcript",
                        "status_code": 402,
                        "endpoint": "earning-call-transcript",
                        "message": "Premium Query Parameter; FMP Ultimate transcript access required.",
                    }]},
                },
            }],
            "unfixed": [{
                "code": "kernel_gap_unexplained",
                "repair_status": "kernel_reconciliation_required",
            }],
        },
    }


def _calibration_bias_audit() -> dict:
    return {
        "flags": [{"code": "forecast_bias", "severity": "medium", "text": "x"}],
        "n_high": 0,
        "n_medium": 1,
        "audited_at": "2026-09-17T10:00:00+00:00",
        "gate": {
            "status": "degraded",
            "checked_at": "2026-09-17T10:00:00+00:00",
            "warnings": [{
                "code": "forecast_calibration_bias",
                "driver_id": "mobility_growth",
                "text": "Mobility revenue: resolved forecast history shows an under-forecasted trend bias of 8.0%.",
                "root_cause": "resolved_forecast_error_bias",
                "repair": "recalibrate the driver's trend/fade prior or source mapping",
            }],
        },
        "repair": {
            "ok": True,
            "changed": False,
            "actions": [],
            "unfixed": [{
                "code": "forecast_calibration_bias",
                "driver_id": "mobility_growth",
                "repair_status": "calibration_rebuild_required",
            }],
        },
    }


def _usefulness_audit() -> dict:
    return {
        "flags": [{"code": "usefulness_missing_watch", "severity": "medium", "text": "x"}],
        "n_high": 0,
        "n_medium": 1,
        "audited_at": "2026-09-18T10:00:00+00:00",
        "gate": {
            "status": "degraded",
            "checked_at": "2026-09-18T10:00:00+00:00",
            "warnings": [
                {
                    "code": "usefulness_missing_watch",
                    "driver_id": "mobility_growth",
                    "text": "Mobility revenue: the read does not give a next-print watch.",
                    "root_cause": "no_next_print_watch_for_top_driver",
                    "repair": "generate a watch condition",
                },
                {
                    "code": "usefulness_missing_case",
                    "driver_id": "mobility_growth",
                    "text": "The active read has no cached two-sided case.",
                    "root_cause": "missing_or_stale_driver_case",
                    "repair": "generate or refresh the driver case cache",
                },
                {
                    "code": "usefulness_top_driver_hidden",
                    "driver_id": "mobility_growth",
                    "text": "Mobility revenue: the largest valuation sensitivity is not prominent.",
                    "root_cause": "top_sensitivity_driver_not_prominent",
                    "repair": "rebuild the price-needs sentence or fragility map",
                },
            ],
        },
        "repair": {
            "ok": True,
            "changed": False,
            "actions": [],
            "unfixed": [
                {"code": "usefulness_missing_watch", "driver_id": "mobility_growth", "repair_status": "watch_template_rebuild_required"},
                {"code": "usefulness_missing_case", "driver_id": "mobility_growth", "repair_status": "case_rebuild_required"},
                {"code": "usefulness_top_driver_hidden", "driver_id": "mobility_growth", "repair_status": "decision_surface_rebuild_required"},
            ],
        },
    }


def test_unresolved_integrity_failure_creates_deduped_owner_message(db_engine, monkeypatch):
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_slack", lambda payload, gate, repair, dedup_key: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)
    with db_engine.connect() as conn:
        first = OM.record(conn, "NVDA", "us", 12, _audit())
        second = OM.record(conn, "NVDA", "us", 12, _audit())
        rows = conn.execute(text("SELECT status, message, payload_json, repair_json FROM driver_integrity_messages")).fetchall()

    assert first and first["ok"] is True and first["created"] is True
    assert second and second["ok"] is True and second["created"] is False
    assert len(rows) == 1
    status, message, payload_json, repair_json = rows[0]
    payload = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
    repair = json.loads(repair_json) if isinstance(repair_json, str) else repair_json
    assert status == "manual_repair_required"
    assert "NVDA read held by integrity gate" in message
    assert payload["dedup_key"] == first["dedup_key"]
    assert repair["unfixed"][0]["repair_status"] == "rerun_after_structural_repairs"


def test_degraded_readiness_failure_creates_owner_message(db_engine, monkeypatch):
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_slack", lambda payload, gate, repair, dedup_key: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)
    with db_engine.connect() as conn:
        out = OM.record(conn, "UBER", "us", 5, _degraded_audit())
        row = conn.execute(text("SELECT status, severity, message, payload_json FROM driver_integrity_messages")).fetchone()

    assert out and out["ok"] is True and out["status"] == "manual_repair_required"
    status, severity, message, payload_json = row
    payload = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
    assert status == "manual_repair_required"
    assert severity == "high"
    assert "UBER read needs investor-readiness repair" in message
    assert payload["gate_status"] == "degraded"
    assert payload["codes"] == ["kernel_gap_unexplained"]
    tasks = payload["operator_tasks"]
    assert any(t["provider"] == "Anthropic" and "Top up" in t["action"] for t in tasks)
    assert any(t["provider"] == "Financial Modeling Prep" and "FMP Ultimate transcript" in t["action"] for t in tasks)
    assert any(t["provider"] == "Dawo valuation kernel" for t in tasks)


def test_calibration_bias_creates_calibration_operator_task(db_engine, monkeypatch):
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_slack", lambda payload, gate, repair, dedup_key: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)
    with db_engine.connect() as conn:
        out = OM.record(conn, "UBER", "us", 6, _calibration_bias_audit())
        row = conn.execute(text("SELECT status, payload_json FROM driver_integrity_messages")).fetchone()

    assert out and out["ok"] is True and out["status"] == "manual_repair_required"
    status, payload_json = row
    payload = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
    assert status == "manual_repair_required"
    assert payload["codes"] == ["forecast_calibration_bias"]
    assert any(t["provider"] == "Dawo calibration loop" for t in payload["operator_tasks"])


def test_usefulness_failures_create_actionable_operator_tasks(db_engine, monkeypatch):
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_slack", lambda payload, gate, repair, dedup_key: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)
    with db_engine.connect() as conn:
        out = OM.record(conn, "UBER", "us", 8, _usefulness_audit())
        row = conn.execute(text("SELECT status, severity, payload_json FROM driver_integrity_messages")).fetchone()

    assert out and out["ok"] is True and out["status"] == "manual_repair_required"
    status, severity, payload_json = row
    payload = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
    assert status == "manual_repair_required"
    assert severity == "medium"
    providers = {t["provider"] for t in payload["operator_tasks"]}
    assert {"Dawo watch engine", "Dawo case engine", "Dawo read composer"} <= providers


def test_new_symbol_diagnosis_resolves_superseded_open_message(db_engine, monkeypatch):
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_slack", lambda payload, gate, repair, dedup_key: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)
    with db_engine.connect() as conn:
        first = OM.record(conn, "UBER", "us", 5, _degraded_audit())
        second = OM.record(conn, "UBER", "us", 6, _calibration_bias_audit())
        rows = conn.execute(text("""
            SELECT dedup_key, resolved_at
            FROM driver_integrity_messages
            WHERE symbol = 'UBER'
            ORDER BY created_at
        """)).fetchall()

    assert first and second and first["dedup_key"] != second["dedup_key"]
    assert len(rows) == 2
    assert rows[0][1] is not None
    assert rows[1][1] is None


def test_owner_message_posts_to_slack_before_email_fallback(db_engine, monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://example.invalid/slack")
    slack_calls: list[dict] = []
    email_calls: list[dict] = []

    class _Resp:
        def raise_for_status(self):
            return None

    def fake_post(url, json=None, timeout=None):  # noqa: ANN001
        slack_calls.append({"url": url, "json": json, "timeout": timeout})
        return _Resp()

    monkeypatch.setattr(OM.requests, "post", fake_post)
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: email_calls.append({"payload": payload}) or True)
    with db_engine.connect() as conn:
        out = OM.record(conn, "NVDA", "us", 12, _audit())
        row = conn.execute(text("SELECT notified_slack_at, notified_email_at FROM driver_integrity_messages")).fetchone()

    assert out and out["notified"]["slack"] is True
    assert out["notified"]["email"] is False
    assert slack_calls and slack_calls[0]["url"] == "https://example.invalid/slack"
    assert "Dawo integrity repair needs attention" in slack_calls[0]["json"]["text"]
    blocks = slack_calls[0]["json"]["blocks"]
    action_elements = [
        element
        for block in blocks
        if block.get("type") == "actions"
        for element in block.get("elements", [])
    ]
    labels = {element["text"]["text"] for element in action_elements}
    payloads = [json.loads(element["value"]) for element in action_elements]
    assert "Repair completed - retry gate" in labels
    assert "Show current status" in labels
    assert {p["action"] for p in payloads} == {"retry_after_human_fix", "show_status"}
    assert all(element["action_id"].startswith("dawo_operator_action_") for element in action_elements)
    assert len({element["action_id"] for element in action_elements}) == len(action_elements)
    assert row[0] is not None and row[1] is None
    assert email_calls == []


def test_slack_includes_specific_operator_tasks(db_engine, monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://example.invalid/slack")
    slack_calls: list[dict] = []

    class _Resp:
        def raise_for_status(self):
            return None

    monkeypatch.setattr(OM.requests, "post", lambda url, json=None, timeout=None: slack_calls.append({"json": json}) or _Resp())
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)
    with db_engine.connect() as conn:
        OM.record(conn, "UBER", "us", 5, _degraded_audit())

    text = slack_calls[0]["json"]["text"]
    assert "operator task" in text
    assert "Anthropic" in text and "Top up Anthropic API credits" in text
    assert "Financial Modeling Prep" in text and "FMP Ultimate transcript" in text
    action_elements = [
        element
        for block in slack_calls[0]["json"]["blocks"]
        if block.get("type") == "actions"
        for element in block.get("elements", [])
    ]
    labels = {element["text"]["text"] for element in action_elements}
    values = [json.loads(element["value"]) for element in action_elements]
    assert "Anthropic fixed - retry extraction" in labels
    assert "FMP fixed - rerun transcript refresh" in labels
    assert any(v.get("provider") == "Anthropic" and v.get("fix_type") == "anthropic_extraction_restored" for v in values)
    assert any(v.get("provider") == "Financial Modeling Prep" and v.get("fix_type") == "fmp_transcript_access_restored" for v in values)


def test_fmp_task_requires_fmp_provider_error_not_source_refs_or_driver_words():
    repair = {
        "ok": True,
        "actions": [{
            "kind": "refresh_driver_kpis",
            "after": {
                "transcript_stats": {
                    "errors": [{
                        "provider": "Anthropic",
                        "source": "transcript",
                        "ref": "fmp:2026Q1",
                        "message": "Error code: 400 - Your credit balance is too low to access the Anthropic API.",
                    }],
                    "documents": ["fmp:2026Q1"],
                },
            },
        }],
        "unfixed": [{
            "code": "stale_material_driver",
            "driver_id": "subscription_services_growth",
            "repair_status": "observation_refresh_attempted_recheck_required",
        }],
    }
    tasks = OM._operator_tasks(repair, repair["unfixed"])

    assert any(t["provider"] == "Anthropic" for t in tasks)
    assert not any(t["provider"] == "Financial Modeling Prep" for t in tasks)


def test_anthropic_case_generation_failure_names_case_model_knob():
    repair = {
        "ok": True,
        "changed": False,
        "actions": [{
            "kind": "refresh_driver_case",
            "after": {
                "ok": False,
                "reason": "llm_unavailable",
                "provider": "Anthropic",
                "provider_key": "anthropic",
                "repair_status": "anthropic_credits_required",
                "error": "Error code: 400 - Your credit balance is too low to access the Anthropic API.",
            },
        }],
        "unfixed": [{
            "code": "usefulness_missing_case",
            "driver_id": "adjusted_ebitda_margin",
            "repair_status": "anthropic_credits_required",
        }],
    }
    tasks = OM._operator_tasks(repair, repair["unfixed"])

    assert any(
        t["provider"] == "Anthropic"
        and "XE_CASE_V2_MODEL" in t["action"]
        and t["source"] == "driver case generation"
        for t in tasks
    )


def test_public_audit_strips_operator_only_repair_detail():
    public = _public_audit(_audit())
    blocker = public["gate"]["blockers"][0]
    assert "repair" not in public
    assert "operator_message" not in public
    assert "root_cause" not in blocker
    assert "repair" not in blocker
    assert blocker["text"].startswith("Operating margin")
