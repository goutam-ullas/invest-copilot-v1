from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import create_engine, text

from app.engines.expectations import llm_rank_overlay as overlay
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    run_migrations(engine=eng)
    return eng


def test_rank_percentiles_average_ties_and_sector_scope():
    rows = overlay.attach_rank_percentiles([
        {"symbol": "AAA", "sector": "Tech", "raw_proxy": 1.0},
        {"symbol": "BBB", "sector": "Tech", "raw_proxy": 3.0},
        {"symbol": "CCC", "sector": "Energy", "raw_proxy": 3.0},
        {"symbol": "DDD", "sector": "Energy", "raw_proxy": -1.0},
    ])

    by_symbol = {r["symbol"]: r for r in rows}
    assert by_symbol["DDD"]["rank_percentile"] == 0.0
    assert by_symbol["AAA"]["rank_percentile"] == 1 / 3
    assert by_symbol["BBB"]["rank_percentile"] == 5 / 6
    assert by_symbol["CCC"]["rank_percentile"] == 5 / 6
    assert by_symbol["AAA"]["sector_rank_percentile"] == 0.0
    assert by_symbol["BBB"]["sector_rank_percentile"] == 1.0
    assert by_symbol["DDD"]["sector_rank_percentile"] == 0.0
    assert by_symbol["CCC"]["sector_rank_percentile"] == 1.0


def test_journal_rank_overlays_writes_ship_dark_rows_idempotently(tmp_path):
    eng = _engine(tmp_path)
    run_ts = datetime(2024, 1, 2, tzinfo=timezone.utc)
    rows = [
        {
            "symbol": "AAA",
            "region": "us",
            "sector": "Tech",
            "raw_proxy": 2.0,
            "spot": 10.0,
            "anchor": "2024-01-02",
            "source_contract_hash": "abc123",
            "source_seat_id": "analyst_proxy",
        },
        {
            "symbol": "BBB",
            "region": "us",
            "sector": "Energy",
            "raw_proxy": -1.0,
            "spot": 20.0,
            "anchor": "2024-01-02",
            "source_contract_hash": "abc123",
            "source_seat_id": "analyst_proxy",
        },
    ]

    with eng.begin() as conn:
        first = overlay.journal_rank_overlays(
            conn, rows, run_ts=run_ts, horizon_days=180
        )
        second = overlay.journal_rank_overlays(
            conn, rows, run_ts=run_ts, horizon_days=180
        )

    assert first["written"] == 2
    assert first["skipped"] == 0
    assert second["written"] == 0
    assert second["skipped"] == 2

    with eng.connect() as conn:
        persisted = conn.execute(text("""
            SELECT symbol, model_version, object_type, horizon_days,
                   payload_json, spot_at_publish
              FROM forecast_ledger
             ORDER BY symbol
        """)).mappings().all()

    assert len(persisted) == 2
    assert persisted[0]["model_version"] == overlay.RAW_PROXY_MODEL_VERSION
    assert persisted[0]["object_type"] == overlay.OBJECT_TYPE
    assert int(persisted[0]["horizon_days"]) == 180
    payload = json.loads(persisted[0]["payload_json"])
    assert payload["ship_dark"] is True
    assert payload["does_not_affect_price"] is True
    assert payload["overlay_family"] == "analyst_proxy"
    assert payload["source_contract_hash"] == "abc123"
    assert payload["rank_percentile"] == 1.0
    assert persisted[0]["spot_at_publish"] == 10.0


def test_journal_rank_overlays_supports_distinct_pod_identity(tmp_path):
    eng = _engine(tmp_path)
    row = {
        "symbol": "AAA",
        "region": "us",
        "sector": "Tech",
        "raw_proxy": 2.0,
        "spot": 10.0,
        "anchor": "2024-01-02",
        "source_contract_hash": "pod_hash",
        "source_seat_id": "analyst_pod_substrate_proxy",
    }

    with eng.begin() as conn:
        res = overlay.journal_rank_overlays(
            conn,
            [row],
            run_ts="2024-01-02",
            horizon_days=365,
            model_version=overlay.POD_SUBSTRATE_PROXY_MODEL_VERSION,
            overlay_family="analyst_pod_substrate_proxy",
            signal_name="pod_substrate_proxy",
        )

    assert res["written"] == 1
    with eng.connect() as conn:
        persisted = conn.execute(text("""
            SELECT model_version, payload_json
              FROM forecast_ledger
        """)).mappings().one()
    payload = json.loads(persisted["payload_json"])

    assert persisted["model_version"] == overlay.POD_SUBSTRATE_PROXY_MODEL_VERSION
    assert payload["overlay_family"] == "analyst_pod_substrate_proxy"
    assert payload["signal_name"] == "pod_substrate_proxy"
    assert payload["source_seat_id"] == "analyst_pod_substrate_proxy"
