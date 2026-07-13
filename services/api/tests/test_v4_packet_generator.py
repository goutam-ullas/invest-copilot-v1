import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import research_artifacts
from app.evals import model_scorecard as ms
from app.evals import rank_ic_iterate as ri
from app.evals import v4_packet_generator as gen
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'v4gen.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        ri.ensure_cache_tables(conn)
    return eng


def _seed_overlap_cell(eng):
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO xe_iter_context
              (symbol, region, anchor, spot, realized_180d, realized_365d,
               inversion_json, prior_growth_json, built_at)
            VALUES
              ('NVDA', 'us', '2024-01-02', 100.0, 0.18, 0.28,
               :inv, :prior, '2024-01-02')
        """), {
            "inv": json.dumps({"sector": "Information Technology"}),
            "prior": json.dumps({"sector": "Information Technology"}),
        })
        conn.execute(text("""
            INSERT INTO xe_iter_analyst
              (symbol, region, anchor, contract_hash, seat_output_json,
               proxy_scalar, collected_at)
            VALUES
              ('NVDA', 'us', '2024-01-02', :hash, :payload, 4.0,
               '2024-01-02')
        """), {
            "hash": ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH,
            "payload": json.dumps({
                "seats": [
                    {"seat_id": "a1", "seat_kind": "llm", "notches": [
                        {"driver": "revenue", "delta_sigma": 2.0}]},
                    {"seat_id": "a2", "seat_kind": "llm", "notches": [
                        {"driver": "margin", "delta_sigma": 2.0}]},
                ]
            }),
        })
        conn.execute(text("""
            INSERT INTO sell_side_ratings
              (symbol, region, target_low, target_mean, target_high, source,
               run_ts)
            VALUES
              ('NVDA', 'us', 110.0, 125.0, 150.0, 'unit', '2023-12-15')
        """))
        conn.execute(text("""
            INSERT INTO company_segments
              (symbol, period_end, segment_name, revenue, source)
            VALUES
              ('NVDA', '2023-12-31', 'Compute and Networking', 80.0, 'unit'),
              ('NVDA', '2023-12-31', 'Gaming', 20.0, 'unit')
        """))
        research_artifacts.upsert_research_artifact(
            conn,
            artifact_type="macro_brief",
            scope_key="desk",
            vintage_date="2024-01-02",
            brief={"state": "neutral", "channel_pressure": {"duration": 0.2}},
        )
        research_artifacts.upsert_research_artifact(
            conn,
            artifact_type="industry_brief",
            scope_key="Software & Cloud Infrastructure",
            vintage_date="2024-01-02",
            brief={"cycle": "ai_capex_up"},
        )


def test_build_packet_uses_street_center_and_pod_delta():
    packet = gen.build_packet(
        symbol="NVDA",
        anchor="2024-01-02",
        horizon=365,
        spot=100.0,
        sector="Information Technology",
        sell_side={
            "target_low": 110.0,
            "target_mean": 125.0,
            "target_high": 150.0,
            "source": "unit",
            "run_ts": "2023-12-15",
        },
        pod={
            "contract_hash": "pod",
            "proxy_scalar": 4.0,
        },
        substrate={
            "version": "shared_research_substrate:test",
            "as_of": "2024-01-02",
            "combined_gate": 0.0,
            "artifact_inputs": {"artifact_ids": [1, 2]},
        },
    )

    assert packet is not None
    assert packet["symbol"] == "NVDA"
    assert packet["street_implied"]["horizon_scaled_quantiles"]["p50"] == 125.0
    assert packet["dawo_delta"]["strength"] > 0
    base = next(s for s in packet["scenarios"] if s["name"] == "base")
    assert base["price"] > 125.0
    assert packet["substrate_vintages"]["artifact_ids"] == [1, 2]
    assert packet["drivers"]["revenue_cagr"]["dawo_delta"] > 0


def test_rank_tilt_bridge_adds_bounded_cross_sectional_tilt():
    common = {
        "symbol": "NVDA",
        "anchor": "2024-01-02",
        "horizon": 365,
        "spot": 100.0,
        "sector": "Information Technology",
        "sell_side": {
            "target_low": 110.0,
            "target_mean": 125.0,
            "target_high": 150.0,
            "source": "unit",
            "run_ts": "2023-12-15",
        },
        "pod": {
            "contract_hash": "pod",
            "proxy_scalar": 0.0,
        },
        "substrate": {
            "version": "shared_research_substrate:test",
            "as_of": "2024-01-02",
            "combined_gate": 0.0,
            "artifact_inputs": {"artifact_ids": [1, 2]},
        },
    }

    base = gen.build_packet(**common)
    tilted = gen.build_packet(
        **common,
        bridge_mode=gen.BRIDGE_SECTOR_RANK_TILT,
        global_rank_center=1.0,
        sector_rank_center=1.0,
        rank_blend=1.0,
        rank_tilt_return=0.10,
    )

    assert base is not None
    assert tilted is not None
    base_price = next(s for s in base["scenarios"] if s["name"] == "base")["price"]
    tilted_price = next(s for s in tilted["scenarios"] if s["name"] == "base")["price"]
    assert tilted_price > base_price
    assert tilted["dawo_delta"]["bridge"] == gen.BRIDGE_SECTOR_RANK_TILT
    assert tilted["dawo_delta"]["rank_blend"] == 1.0
    assert tilted["dawo_delta"]["return_delta"] == pytest.approx(0.10)


def test_packet_center_shift_and_width_are_audited_in_scenarios():
    common = {
        "symbol": "NVDA",
        "anchor": "2024-01-02",
        "horizon": 180,
        "spot": 100.0,
        "sector": "Information Technology",
        "sell_side": {
            "target_low": 90.0,
            "target_mean": 110.0,
            "target_high": 130.0,
            "source": "unit",
            "run_ts": "2023-12-15",
        },
        "pod": {"contract_hash": "pod", "proxy_scalar": 0.0},
        "substrate": {},
    }

    base = gen.build_packet(**common)
    calibrated = gen.build_packet(
        **common,
        center_shift_return=-0.02,
        width_mult=1.50,
    )

    assert base is not None
    assert calibrated is not None
    base_prices = [s["price"] for s in base["scenarios"]]
    calibrated_prices = [s["price"] for s in calibrated["scenarios"]]
    assert calibrated_prices[1] < base_prices[1]
    assert calibrated_prices[2] - calibrated_prices[0] > base_prices[2] - base_prices[0]
    assert calibrated["dawo_delta"]["center_shift_return"] == pytest.approx(-0.02)
    assert calibrated["dawo_delta"]["width_mult"] == pytest.approx(1.50)


def test_rank_specs_supports_configurable_weights_and_tilt():
    inputs = [
        {"symbol": "A", "sector": "Tech", "pod": {"proxy_scalar": -1.0}, "substrate": {}},
        {"symbol": "B", "sector": "Tech", "pod": {"proxy_scalar": 1.0}, "substrate": {}},
        {"symbol": "C", "sector": "Health", "pod": {"proxy_scalar": 0.0}, "substrate": {}},
    ]

    got = gen._rank_specs(
        inputs,
        horizon=180,
        global_weight=0.50,
        sector_weight=0.50,
        tilt_180=0.12,
        tilt_365=0.10,
    )

    assert got["B"]["rank_blend"] > got["A"]["rank_blend"]
    assert got["B"]["rank_tilt_return"] == pytest.approx(
        got["B"]["rank_blend"] * 0.12)
    assert got["B"]["rank_global_weight"] == pytest.approx(0.50)
    assert got["B"]["rank_sector_weight"] == pytest.approx(0.50)


def test_run_journals_v4_packets_and_scorecard_rows(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed_overlap_cell(eng)
    monkeypatch.setattr(gen, "get_engine", lambda: eng)

    dry = gen.run(
        symbols=["NVDA"],
        anchors=["2024-01-02"],
        horizons=[180, 365],
        dry_run=True,
    )
    assert dry["totals"]["packets"] == 2
    assert dry["totals"]["written"] == 2
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM forecast_ledger")).scalar() == 0

    wrote = gen.run(
        symbols=["NVDA"],
        anchors=["2024-01-02"],
        horizons=[180, 365],
        dry_run=False,
    )
    assert wrote["totals"]["packets"] == 2
    assert wrote["totals"]["written"] == 2

    again = gen.run(
        symbols=["NVDA"],
        anchors=["2024-01-02"],
        horizons=[180, 365],
        dry_run=False,
    )
    assert again["totals"]["written"] == 0

    with eng.connect() as conn:
        packets = conn.execute(text(
            "SELECT COUNT(*) FROM v4_assumption_packets")).scalar()
        ledger_rows = [dict(r) for r in conn.execute(text("""
            SELECT symbol, region, run_ts, model_version, object_type,
                   payload_json, horizon_days, spot_at_publish
              FROM forecast_ledger
             WHERE model_version=:mv
             ORDER BY horizon_days
        """), {"mv": gen.MODEL_VERSION}).mappings().all()]

    assert packets == 2
    assert len(ledger_rows) == 2
    payload = json.loads(ledger_rows[0]["payload_json"])
    assert payload["basis"] == "v4_assumption_priced_target"
    assert payload["packet_hash"]

    context = {
        ("NVDA", "2024-01-02"): {
            "realized_180d": 0.18,
            "realized_365d": 0.28,
            "spot": 100.0,
            "sector": "Information Technology",
        }
    }
    score_rows = ms._canonical_rows(
        ledger_rows, context, include_source_notch=False)
    score_rows.extend(ms._canonical_sell_side_target_rows([{
        "symbol": "NVDA",
        "anchor": "2024-01-02",
        "target_low": 110.0,
        "target_mean": 125.0,
        "target_high": 150.0,
        "source": "unit",
    }], context, horizons=[180, 365]))
    res = ms.score_rows(score_rows)

    assert gen.MODEL_VERSION in res["by_horizon"]["180"]["models"]
    assert gen.MODEL_VERSION in res[
        "street_overlap_price_target_scorecard"]["180"]["models"]
