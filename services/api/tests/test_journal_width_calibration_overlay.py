from __future__ import annotations

import json

from sqlalchemy import create_engine, text

from app.evals import journal_width_calibration_overlay as jw
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    run_migrations(engine=eng)
    return eng


def test_payload_marks_width_overlay_ship_dark():
    payload = jw._payload(
        source_q={"p10": 80, "p50": 100, "p90": 140},
        calibrated_q={"p10": 85, "p50": 100, "p90": 130},
        horizon=365,
        width_mult=0.75,
        source_contract_hash="notch_hash",
        source_model_version="kernel_confirm:notch_layer",
    )

    assert payload["quantiles"]["p50"] == 100
    assert payload["calibration"]["kind"] == "width_only"
    assert payload["calibration"]["width_mult"] == 0.75
    assert payload["ship_dark"] is True
    assert payload["does_not_affect_price"] is True
    assert payload["source_contract_hash"] == "notch_hash"


def test_default_symbols_arg_does_not_join_csv_characters():
    arg = jw._default_symbols_arg()

    assert "AAPL" in arg
    assert "AMAT" in arg
    assert "A,A,P,L" not in arg


def test_journal_width_overlay_writes_price_quantiles_rows(
        tmp_path, monkeypatch):
    eng = _engine(tmp_path)

    monkeypatch.setattr(jw, "get_engine", lambda: eng)
    monkeypatch.setattr(
        "app.evals.rank_ic_iterate.ensure_cache_tables",
        lambda conn: None)

    def fake_notch_result(conn, *, sym, anchor, region, horizon):
        return {
            "fair_value": {"p10": 80.0, "p50": 100.0, "p90": 140.0},
            "spot_at_anchor": 100.0,
        }

    monkeypatch.setattr(jw, "_notch_result", fake_notch_result)

    res = jw.run(
        symbols=["AAA"],
        anchors=["2024-01-02"],
        horizons=[365],
        dry_run=False,
    )

    assert res["totals"]["written"] == 1
    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT model_version, object_type, horizon_days, payload_json,
                   spot_at_publish
              FROM forecast_ledger
        """)).mappings().one()
    payload = json.loads(row["payload_json"])

    assert row["model_version"] == jw.MODEL_VERSION
    assert row["object_type"] == jw.OBJECT_TYPE
    assert int(row["horizon_days"]) == 365
    assert row["spot_at_publish"] == 100.0
    assert payload["quantiles"] == {"p10": 85.0, "p50": 100.0, "p90": 130.0}
    assert payload["ship_dark"] is True
