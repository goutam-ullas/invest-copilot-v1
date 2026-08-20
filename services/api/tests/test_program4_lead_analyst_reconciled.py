from datetime import datetime, timezone

from app.fund_policy import program4_lead_analyst_reconciled as reconciled


def row(view="NEUTRAL", conviction=55):
    run_ts = datetime(2026, 8, 19, 15, tzinfo=timezone.utc)
    return {
        "id": 40000, "run_ts": run_ts,
        "created_at": datetime(2026, 8, 19, 15, 5, tzinfo=timezone.utc),
        "symbol": "MSFT", "region": "us", "view": view,
        "conviction": conviction, "model_version": reconciled.MODEL_VERSION,
        "screener_run_ts": datetime(2026, 8, 19, 14, tzinfo=timezone.utc),
        "evidence_ids": [1, 2], "permaticker": 123,
        "price_snapshot": {"price": 100, "source": "test", "asof_ts": run_ts.isoformat()},
        "checklist_json": {"server_reconciled": True},
    }


def test_successor_accepts_all_views_but_only_directional_views_can_express():
    neutral_expression, neutral = reconciled.classify_reconciled_row(row())
    assert neutral_expression == "no_action"
    assert neutral["paper_expression_eligible"] is False
    positive_expression, positive = reconciled.classify_reconciled_row(row("POSITIVE", 75))
    assert positive_expression == "small_pick"
    assert positive["paper_expression_eligible"] is True
    assert positive["source_model_version"] == reconciled.MODEL_VERSION
    assert positive["source_architecture_id"] == reconciled.ARCHITECTURE_ID


def test_successor_rejects_legacy_model_identity():
    record = reconciled.build_record(
        {**row(), "model_version": "lead_analyst:v1"},
        declaration_sha256="a" * 64, previous_record_sha256=None,
    )
    assert record["status"] == "REJECTED_OBSERVATION"
    assert record["reason"] == "model_version_ineligible"
