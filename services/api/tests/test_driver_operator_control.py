from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import operator_control as OC


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def test_operator_baseline_command_audits_action(db_engine, monkeypatch):
    from app.engines.drivers import forecast_ledger as FL

    monkeypatch.setattr(OC, "get_engine", lambda: db_engine)
    monkeypatch.setattr(FL, "run_quality_baseline", lambda symbols, region, scope, include_tsm, persist: {
        "ok": True,
        "scope": scope,
        "symbols": list(symbols) + (["TSM"] if include_tsm else []),
        "run_id": "run-1",
        "metrics": {"gate": {"pass": 2}, "polish": {"passed": 2}, "operator_attention": {"symbols": 0}},
    })

    out = OC.run_quality_baseline("UBER,TSM", actor={"user_id": "U1"}, command_text="baseline UBER,TSM")

    with db_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT source, action, actor_user_id, command_text, target, status, result_json
            FROM driver_operator_actions
        """)).fetchone()

    result = json.loads(row[6]) if isinstance(row[6], str) else row[6]
    assert out["status"] == "baseline_complete"
    assert row[:6] == ("slack", "baseline", "U1", "baseline UBER,TSM", "UBER,TSM", "baseline_complete")
    assert result["run_id"] == "run-1"


def test_retry_dedup_resolves_symbol_before_retry(db_engine, monkeypatch):
    monkeypatch.setattr(OC, "get_engine", lambda: db_engine)
    captured: dict = {}

    def fake_retry_symbol(symbol, **kwargs):  # noqa: ANN001
        captured.update({"symbol": symbol, **kwargs})
        return {"ok": True, "status": "repaired", "symbol": symbol}

    monkeypatch.setattr(OC, "retry_symbol", fake_retry_symbol)
    payload = {"codes": ["usefulness_missing_case"]}
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO driver_integrity_messages
              (symbol, region, structure_version, status, severity, dedup_key, message, payload_json)
            VALUES
              ('UBER', 'us', 12, 'manual_repair_required', 'medium', 'driver-integrity:test',
               'msg', :payload)
        """), {"payload": json.dumps(payload)})
        conn.commit()

    out = OC.retry_dedup("driver-integrity:test", actor={"user_id": "U1"}, command_text="retry driver-integrity:test")

    assert out["ok"] is True
    assert captured["symbol"] == "UBER"
    assert captured["dedup_key"] == "driver-integrity:test"
    assert captured["command_text"] == "retry driver-integrity:test"


def test_slack_action_specs_are_context_specific_and_parseable():
    payload = {
        "symbol": "UBER",
        "region": "us",
        "dedup_key": "driver-integrity:test",
        "codes": ["usefulness_missing_case", "stale_material_driver"],
        "repair_statuses": ["case_rebuild_required"],
        "driver_ids": ["mobility_growth"],
        "operator_tasks": [
            {
                "provider": "Anthropic",
                "action": "Top up Anthropic API credits or switch DRIVER_KPI_EXTRACT_MODEL to a funded provider.",
                "source": "filing/press-release/cross-entity extraction",
            },
            {
                "provider": "Dawo case engine",
                "action": "Refresh the cached two-sided case.",
                "source": "driver case cache",
            },
        ],
    }

    specs = OC.slack_action_specs(payload)

    labels = [s["label"] for s in specs]
    assert labels == [
        "Anthropic fixed - retry extraction",
        "Case rebuilt - recheck read",
        "Show current status",
    ]
    assert specs[0]["style"] == "primary"
    assert specs[0]["action_id"] != specs[1]["action_id"]
    assert all(s["action_id"].startswith("dawo_operator_action_") for s in specs)
    assert specs[0]["value"]["provider"] == "Anthropic"
    assert specs[0]["value"]["fix_type"] == "anthropic_extraction_restored"
    assert OC.command_from_action_payload(specs[0]["value"]) == "retry driver-integrity:test"
    assert OC.command_from_action_payload(specs[-1]["value"]) == "status driver-integrity:test"


def test_slack_action_parser_keeps_old_buttons_working():
    assert OC.command_from_slack_action({
        "action_id": "dawo_retry_repair",
        "value": "driver-integrity:old",
    }) == "retry driver-integrity:old"
