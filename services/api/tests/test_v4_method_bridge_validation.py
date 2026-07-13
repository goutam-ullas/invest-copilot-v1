import json

import pytest
from sqlalchemy import create_engine, text

from app.evals import rank_ic_iterate as ri
from app.evals import v4_assumption_valuation as v4
from app.evals import v4_method_bridge_validation as mb
from app.evals import v4_sota_analyst_packets as sota
from app.evals import v4_sota_hybrid_validation as hybrid
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'method_bridge.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        ri.ensure_cache_tables(conn)
    return eng


def _insert_ledger(conn, *, model, symbol, anchor, horizon, spot, q):
    conn.execute(text("""
        INSERT INTO forecast_ledger
          (symbol, region, run_ts, model_version, object_type, payload_json,
           horizon_days, resolve_at, spot_at_publish)
        VALUES
          (:symbol, 'us', :anchor, :model, 'price_quantiles', :payload,
           :horizon, :resolve_at, :spot)
    """), {
        "symbol": symbol,
        "anchor": anchor,
        "model": model,
        "payload": json.dumps({"quantiles": q}),
        "horizon": horizon,
        "resolve_at": anchor,
        "spot": spot,
    })


def _packet(symbol: str, anchor: str, horizon: int, realized: float, seat_bias: float):
    spot = 100.0
    comps_center = spot * (1.0 + realized + seat_bias)
    dcf_center = spot * (1.0 + 0.5 * realized + seat_bias)
    return {
        "symbol": symbol,
        "anchor": anchor,
        "horizon_days": horizon,
        "drivers": {
            "revenue_cagr": {"base": realized + seat_bias},
            "eps_cagr": {"base": realized + seat_bias},
        },
        "method_weights": {"dcf": 0.5, "comps": 0.5},
        "scenarios": [
            {
                "name": "bear",
                "probability": 0.20,
                "price": 90.0,
                "price_by_method": {"dcf": dcf_center - 8.0, "comps": comps_center - 10.0},
            },
            {
                "name": "base",
                "probability": 0.60,
                "price": 100.0,
                "price_by_method": {"dcf": dcf_center, "comps": comps_center},
            },
            {
                "name": "bull",
                "probability": 0.20,
                "price": 110.0,
                "price_by_method": {"dcf": dcf_center + 12.0, "comps": comps_center + 14.0},
            },
        ],
        "substrate_vintages": {"macro": "unit"},
        "evidence_refs": [{"source": "unit"}],
        "street_implied": {"target_mean": 110.0},
    }


def _seed(eng):
    anchors = ["2022-01-03", "2023-01-03"]
    symbols = ["A", "B", "C", "D"]
    horizons = [180, 365]
    with eng.begin() as conn:
        for anchor_idx, anchor in enumerate(anchors):
            for sym_idx, symbol in enumerate(symbols):
                realized = 0.02 * sym_idx + 0.01 * anchor_idx
                conn.execute(text("""
                    INSERT INTO xe_iter_context
                      (symbol, region, anchor, spot, realized_180d, realized_365d,
                       inversion_json, prior_growth_json, built_at)
                    VALUES
                      (:symbol, 'us', :anchor, 100.0, :r180, :r365,
                       :inv, :prior, :anchor)
                """), {
                    "symbol": symbol,
                    "anchor": anchor,
                    "r180": realized,
                    "r365": realized + 0.04,
                    "inv": json.dumps({"sector": "Tech"}),
                    "prior": json.dumps({"sector": "Tech"}),
                })
                conn.execute(text("""
                    INSERT INTO sell_side_ratings
                      (symbol, region, target_low, target_mean, target_high,
                       source, run_ts)
                    VALUES
                      (:symbol, 'us', 90.0, 110.0, 130.0, 'unit', :anchor)
                """), {"symbol": symbol, "anchor": anchor})
                for horizon in horizons:
                    cal_center = 100.0 + sym_idx
                    for _alias, model in hybrid.SOURCE_MODELS.items():
                        _insert_ledger(
                            conn,
                            model=model,
                            symbol=symbol,
                            anchor=anchor,
                            horizon=horizon,
                            spot=100.0,
                            q={"p10": cal_center - 8.0, "p50": cal_center, "p90": cal_center + 8.0},
                        )
                    for model, bias in (
                        (sota.MODEL_VERSION_A1, 0.00),
                        (sota.MODEL_VERSION_A2, -0.005),
                    ):
                        packet = _packet(symbol, anchor, horizon, realized, bias)
                        priced = v4.price_assumption_packet(packet, spot=100.0)
                        v4.upsert_assumption_packet(
                            conn,
                            packet=packet,
                            priced=priced,
                            model_version=model,
                            source_model_version="unit",
                        )


def test_method_quantiles_prefer_price_by_method():
    packet = _packet("A", "2022-01-03", 365, 0.10, 0.0)
    got = mb._method_quantiles(
        packet_row={"packet_json": packet, "packet_hash": "hash"},
        spot=100.0,
        policy="comps_only",
    )

    assert got is not None
    assert got["quantiles"]["p50"] == pytest.approx(110.0)
    assert got["coverage"] == 1.0
    assert got["method_weights"] == {"comps": 1.0}


def test_run_scores_method_bridge_candidates(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed(eng)
    monkeypatch.setattr(mb, "get_engine", lambda: eng)

    candidates = [
        mb.default_candidates()[0],
        mb.MethodBridgeCandidate(
            "a1_comps_test",
            "a1",
            "comps_only",
            1.0,
            "method",
            1.0,
            1.0,
            "method",
            1.0,
        ),
    ]
    got = mb.run(
        anchors=["2022-01-03", "2023-01-03"],
        horizons=[180, 365],
        candidates=candidates,
        write_best=True,
        dry_run=True,
    )

    assert got["ok"] is True
    assert got["packet_counts"]["a1"] == 16
    assert got["candidate_rows"]["a1_comps_test"] == 16
    assert got["best_fixed"]["name"]
    assert got["write"]["dry_run"] is True
    assert "crps" in got["loo"]
